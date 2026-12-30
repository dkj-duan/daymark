"""WebView2 硬件加速钉图窗（pywebview 无边框置顶小窗）。

相比 Tkinter 软渲染钉图的质的飞跃：
- GPU 合成缩放：滚轮与拖拽缩放零 Pillow 重采样、零 ImageTk 闪烁；
- 原生 Win32 光标锚定 SetWindowPos + 多屏虚拟桌面支持（副屏绝不被拽飞）；
- 原生 WS_EX_LAYERED 透明合成（Ctrl+滚轮丝滑调透明度）；
- Win11 DWM 原生硬件抗锯齿圆角与投影；
- 前端纯 HTML/CSS 右键菜单（零锯齿、毛玻璃质感、复制/另存/识字/透明度/关闭）。

pywebview 不可用或 GUI 循环尚未启动时返回 None，调用方 ocr_tools 自动回退 Tk 钉图。
"""
from __future__ import annotations

import base64
import logging
import os
import threading
import time

log = logging.getLogger("vigil.desktop.pin_window")

_pins_lock = threading.Lock()
_pins: list = []

PIN_MIN_SIDE = 48
PIN_MAX_SCALE = 4.0
PIN_HANDLE_WAIT_SEC = 15


def _gui_loop_ready(webview) -> bool:
    return getattr(webview, "guilib", None) is not None


def _virtual_desktop_rect() -> tuple[int, int, int, int]:
    """返回虚拟桌面物理矩形 (vx, vy, vw, vh)，支持负坐标副屏。"""
    if os.name != "nt":
        return 0, 0, 1920, 1080
    try:
        import ctypes
        u32 = ctypes.windll.user32
        vx, vy = u32.GetSystemMetrics(76), u32.GetSystemMetrics(77)
        vw, vh = u32.GetSystemMetrics(78), u32.GetSystemMetrics(79)
        if vw > 0 and vh > 0:
            return int(vx), int(vy), int(vw), int(vh)
        return 0, 0, int(u32.GetSystemMetrics(0)), int(u32.GetSystemMetrics(1))
    except Exception:
        return 0, 0, 1920, 1080


def _apply_layered_alpha(hwnd: int, alpha: float) -> bool:
    """用原生 Win32 WS_EX_LAYERED 设置窗口整体透明度（零闪烁）。"""
    if os.name != "nt" or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        u32 = ctypes.windll.user32
        GWL_EXSTYLE = -20
        WS_EX_LAYERED = 0x00080000
        LWA_ALPHA = 0x00000002
        h = wintypes.HWND(int(hwnd))
        ex = int(u32.GetWindowLongW(h, GWL_EXSTYLE) or 0)
        if not (ex & WS_EX_LAYERED):
            u32.SetWindowLongW(h, GWL_EXSTYLE, ex | WS_EX_LAYERED)
        a_byte = max(25, min(255, int(round(float(alpha) * 255))))
        return bool(u32.SetLayeredWindowAttributes(h, 0, a_byte, LWA_ALPHA))
    except Exception:
        log.debug("设置 WebView2 钉图透明度失败", exc_info=True)
        return False


def _set_window_rect(hwnd: int, x: int, y: int, w: int, h: int) -> bool:
    """原子移动 + 缩放置顶窗口（不抢焦点、不重排 Z 序）。"""
    if os.name != "nt" or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        # SWP_NOZORDER=0x0004 | SWP_NOACTIVATE=0x0010 | SWP_NOCOPYBITS=0x0100
        return bool(ctypes.windll.user32.SetWindowPos(
            wintypes.HWND(int(hwnd)), None,
            int(x), int(y), max(1, int(w)), max(1, int(h)),
            0x0004 | 0x0010,
        ))
    except Exception:
        return False


def _round_corners(hwnd: int) -> None:
    if os.name != "nt" or not hwnd:
        return
    try:
        import ctypes
        from ctypes import wintypes
        pref = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(int(hwnd)), ctypes.c_uint(33),
            ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception as _exc:
        log.debug("忽略非致命异常（%s）", _exc)


class _PinApi:
    """钉图小窗的 JS ↔ Python 桥。"""

    def __init__(self, png: bytes, orig, title: str):
        self._png = png
        self._orig = orig
        self._title = title
        self._data_url = f"data:image/png;base64,{base64.b64encode(png).decode('ascii')}"
        self._nat_w = max(1, int(orig.width))
        self._nat_h = max(1, int(orig.height))
        self._aspect = self._nat_w / float(self._nat_h)
        self._alpha = 1.0
        self._hwnd = 0
        self._win = None
        self._box = None  # 物理像素 (x, y, w, h)
        self._zoom_anchor = None
        self._closed = False
        self._close_requested = False
        self._min_scale = max(0.05, PIN_MIN_SIDE / float(max(self._nat_w, self._nat_h)))
        self._max_scale = max(PIN_MAX_SCALE, 1.0)
        self._vrect = _virtual_desktop_rect()

    def bind_window(self, win):
        with _pins_lock:
            self._win = win
            _pins.append(self)
            win.events.closed += self._release
        if win.events.closed.is_set():
            self._release()
        elif self._close_requested:
            self.close()

    def set_position(self, hwnd: int, box: tuple[int, int, int, int]) -> bool:
        with _pins_lock:
            if self._closed:
                return False
            self._hwnd = int(hwnd)
            self._box = box
            return True

    def get_meta(self):
        bx, by, bw, bh = self._box or (0, 0, self._nat_w, self._nat_h)
        return {
            "dataUrl": self._data_url,
            "natW": self._nat_w,
            "natH": self._nat_h,
            "w": bw,
            "h": bh,
            "alpha": self._alpha,
            "title": self._title,
        }

    def begin_drag(self):
        self._zoom_anchor = None
        if self._hwnd and os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                rect = wintypes.RECT()
                if ctypes.windll.user32.GetWindowRect(wintypes.HWND(self._hwnd), ctypes.byref(rect)):
                    self._box = (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)
        return {"ok": True, "box": list(self._box or (0, 0, self._nat_w, self._nat_h))}

    def move_to(self, x, y):
        if self._closed or not self._hwnd or not self._box:
            return False
        _, _, bw, bh = self._box
        nx, ny = int(round(float(x))), int(round(float(y)))
        self._box = (nx, ny, bw, bh)
        _set_window_rect(self._hwnd, nx, ny, bw, bh)
        return True

    def resize_to(self, x, y, w, h):
        """四角缩放（物理像素，保持原图比例）。"""
        if self._closed or not self._hwnd:
            return False
        self._zoom_anchor = None
        nw = max(PIN_MIN_SIDE, int(round(float(w))))
        nh = max(PIN_MIN_SIDE, int(round(float(h))))
        nx, ny = int(round(float(x))), int(round(float(y)))
        self._box = (nx, ny, nw, nh)
        _set_window_rect(self._hwnd, nx, ny, nw, nh)
        return True

    def zoom_at(self, factor: float, screen_x: float, screen_y: float):
        """严格光标锚定缩放（物理像素 + 多屏虚拟桌面钳制，零漂移）。"""
        if self._closed or not self._hwnd or not self._box:
            return {"ok": False}
        from ..tools.snip_prefs import pin_cursor_zoom_box
        bx, by, bw, bh = self._box
        # 注意 JS 的 screenX/screenY 在高 DPI 下是 CSS 像素，用 Win32 GetCursorPos 取真实物理坐标最准！
        mx, my = float(screen_x), float(screen_y)
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                pt = wintypes.POINT()
                if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
                    mx, my = float(pt.x), float(pt.y)
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)
        prev = self._zoom_anchor
        if prev is None or abs(mx - prev[0]) > 4 or abs(my - prev[1]) > 4:
            rx = (mx - bx) / max(1.0, float(bw))
            ry = (my - by) / max(1.0, float(bh))
            if 0.0 <= rx <= 1.0 and 0.0 <= ry <= 1.0:
                self._zoom_anchor = (mx, my, rx, ry)
            else:
                self._zoom_anchor = (bx + bw / 2.0, by + bh / 2.0, 0.5, 0.5)
        cur_scale = bw / float(self._nat_w)
        target_scale = max(self._min_scale, min(self._max_scale, cur_scale * float(factor)))
        nw = max(PIN_MIN_SIDE, int(round(self._nat_w * target_scale)))
        nh = max(1, int(round(nw / self._aspect)))
        nx, ny, nw, nh = pin_cursor_zoom_box(self._box, (nw, nh), self._zoom_anchor, self._vrect)
        if (nx, ny, nw, nh) != self._box:
            self._box = (nx, ny, nw, nh)
            _set_window_rect(self._hwnd, nx, ny, nw, nh)
        return {"ok": True, "scale": round(target_scale, 3)}

    def reset_scale(self):
        """恢复 1:1 原始像素尺寸（居中于当前位置）。"""
        if self._closed or not self._hwnd or not self._box:
            return {"ok": False}
        self._zoom_anchor = None
        bx, by, bw, bh = self._box
        cx, cy = bx + bw // 2, by + bh // 2
        nw, nh = self._nat_w, self._nat_h
        vx, vy, vw, vh = self._vrect
        nx = max(vx, min(cx - nw // 2, vx + vw - min(nw, vw)))
        ny = max(vy, min(cy - nh // 2, vy + vh - min(nh, vh)))
        self._box = (nx, ny, nw, nh)
        _set_window_rect(self._hwnd, nx, ny, nw, nh)
        return {"ok": True, "scale": 1.0}

    def set_alpha(self, alpha: float):
        a = max(0.25, min(1.0, float(alpha)))
        self._alpha = round(a, 2)
        if self._hwnd:
            _apply_layered_alpha(self._hwnd, self._alpha)
        return {"ok": True, "alpha": self._alpha}

    def copy_image(self):
        orig, png = self._image_snapshot()
        from ..tools.ocr_tools import _copy_image_clipboard
        ok = orig is not None and _copy_image_clipboard(orig, png=png)
        return {"ok": bool(ok)}

    def save_image(self):
        orig, png = self._image_snapshot()
        from ..tools.ocr_tools import _save_image_file
        path = _save_image_file(orig, png=png) if orig is not None else ""
        return {"ok": bool(path), "path": path or ""}

    def run_ocr(self):
        _, png = self._image_snapshot()
        if not png:
            return {"ok": False}

        def _worker():
            from ..tools.ocr_tools import _open_result_panel, ocr_image
            try:
                r = ocr_image(png)
                txt, err = r.get("text") or "", ""
            except Exception as exc:
                txt, err = "", str(exc)
            geom = self._box or (100, 100, self._nat_w, self._nat_h)
            _open_result_panel(txt, err, {"x": geom[0], "y": geom[1], "w": geom[2], "h": geom[3], "image": png})
        threading.Thread(target=_worker, name="vigil-pin-ocr", daemon=True).start()
        return {"ok": True}

    def ask_ai(self):
        _, png = self._image_snapshot()
        if not png:
            return {"ok": False}

        def _worker():
            from ..tools.ocr_tools import ask_ai_image
            ask_ai_image(png, "钉图截图.png")

        threading.Thread(target=_worker, name="vigil-pin-ask-ai", daemon=True).start()
        return {"ok": True}

    def _image_snapshot(self):
        with _pins_lock:
            return self._orig, self._png

    def _release(self):
        with _pins_lock:
            self._closed = True
            self._win = self._orig = None
            self._hwnd = 0
            self._png = b""
            self._data_url = ""
            if self in _pins:
                _pins.remove(self)

    def close(self):
        with _pins_lock:
            if self._closed:
                return
            win = self._win
            if win is None:
                self._close_requested = True
                return
            self._closed = True
        try:
            win.destroy()
        except Exception:
            from .win32 import post_close

            if win.events.closed.is_set():
                self._release()
            elif not post_close(win):
                with _pins_lock:
                    if self._win is win:
                        self._closed = False
                log.warning("关闭 WebView2 钉图窗失败", exc_info=True)


def close_all_pin_windows() -> int:
    """关闭所有 WebView2 钉图窗，返回关闭数量。"""
    with _pins_lock:
        targets = list(_pins)
    for api in targets:
        api.close()
    return len(targets)


def open_pin_window(base_url: str, theme_getter=None):
    """返回 opener(png, orig, title, copied) -> dict | None，供 ocr_tools.set_pin_opener 注入。"""
    base = (base_url or "").rstrip("/")

    def opener(png: bytes, orig, title: str = "截图钉住", copied: bool = False):
        import webview
        if not _gui_loop_ready(webview):
            return None
        try:
            theme = "dark" if (theme_getter and theme_getter() == "dark") else "light"
        except Exception:
            theme = "light"

        api = _PinApi(png, orig, title)
        nat_w, nat_h = api._nat_w, api._nat_h
        vx, vy, vw, vh = api._vrect
        # 初始居中于光标所在显示器
        x, y = vx + max(0, (vw - nat_w) // 2), vy + max(0, (vh - nat_h) // 2)
        if os.name == "nt":
            try:
                from .win32 import cursor_work_area_logical
                wl, wt, ww, wh = cursor_work_area_logical()
                if ww > 0 and wh > 0:
                    import ctypes
                    from ctypes import wintypes
                    pt = wintypes.POINT()
                    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
                    # 初始放在鼠标附近居中（物理像素）
                    x = max(vx + 20, min(pt.x - nat_w // 2, vx + vw - min(nat_w, vw) - 20))
                    y = max(vy + 20, min(pt.y - nat_h // 2, vy + vh - min(nat_h, vh) - 20))
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)

        win = webview.create_window(
            title, f"{base}/static/pin.html?theme={theme}",
            width=max(PIN_MIN_SIDE, nat_w),
            height=max(PIN_MIN_SIDE, nat_h),
            resizable=False, frameless=True, on_top=True,
            hidden=True, js_api=api, easy_drag=False, shadow=True,
            background_color="#1f1f1f" if theme == "dark" else "#ffffff",
        )
        api.bind_window(win)

        def _place():
            from .win32 import window_hwnd
            try:
                raw = None
                for _ in range(int(PIN_HANDLE_WAIT_SEC / 0.04)):
                    if api._closed:
                        return
                    raw = window_hwnd(win)
                    if raw:
                        break
                    time.sleep(0.04)
                if not raw:
                    log.warning("钉图窗句柄 %.0fs 内未就绪，关闭隐藏窗口", PIN_HANDLE_WAIT_SEC)
                    api.close()
                    return
                box = (int(x), int(y), max(PIN_MIN_SIDE, nat_w), max(PIN_MIN_SIDE, nat_h))
                if not api.set_position(raw, box):
                    return
                _round_corners(raw)
                _set_window_rect(raw, *box)
                win.show()
                if os.name == "nt":
                    import ctypes
                    ctypes.windll.user32.SetWindowPos(
                        ctypes.c_void_p(raw), ctypes.c_void_p(-1), 0, 0, 0, 0,
                        0x0001 | 0x0002 | 0x0010,  # TOPMOST
                    )
            except Exception:
                log.exception("钉图窗摆位失败")
                api.close()

        if not api._closed:
            threading.Thread(target=_place, name="vigil-pin-place", daemon=True).start()
        return {"ok": True, "w": nat_w, "h": nat_h, "clipboard": copied, "engine": "webview2"}

    return opener
