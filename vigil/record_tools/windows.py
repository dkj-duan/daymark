"""窗口/显示器枚举与逐窗口抓取（DWM/Win32，纯探测与工具函数）。"""
from __future__ import annotations

import io
import threading
import time

from ..tools.ocr_tools import _ensure_dpi_aware, _virtual_origin
from ._base import log


def _monitor_refresh(hmonitor) -> int | None:
    """按显示器设备名读取当前刷新率，远程/虚拟显示器可能只返回 0 或 1。"""
    import ctypes
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                    ("work", wintypes.RECT), ("flags", wintypes.DWORD),
                    ("device", wintypes.WCHAR * 32)]

    info = MonitorInfo()
    info.size = ctypes.sizeof(info)
    try:
        if not ctypes.windll.user32.GetMonitorInfoW(ctypes.c_void_p(hmonitor), ctypes.byref(info)):
            return None
        gdi = ctypes.windll.gdi32
        gdi.CreateDCW.restype = wintypes.HDC
        dc = gdi.CreateDCW("DISPLAY", info.device, None, None)
        if not dc:
            return None
        try:
            hz = gdi.GetDeviceCaps(wintypes.HDC(dc), 116)  # VREFRESH
            return hz if hz > 1 else None
        finally:
            gdi.DeleteDC(wintypes.HDC(dc))
    except (AttributeError, OSError, ctypes.ArgumentError):
        log.debug("无法读取显示器刷新率", exc_info=True)
        return None


def monitors() -> list[dict]:
    """枚举所有显示器（物理像素，虚拟桌面坐标）。index 从 0 起。"""
    _ensure_dpi_aware()
    out: list[dict] = []
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        # BOOL MonitorEnumProc(HMONITOR, HDC, LPRECT, LPARAM) —— 返回值 + 4 参
        MonitorEnumProc = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.POINTER(wintypes.RECT), ctypes.c_void_p)

        def _cb(_hMonitor, _hdc, lprcMonitor, _dwData):
            r = lprcMonitor.contents
            out.append({"x": r.left, "y": r.top,
                        "w": r.right - r.left, "h": r.bottom - r.top,
                        "refresh_hz": _monitor_refresh(_hMonitor)})
            return 1

        user32.EnumDisplayMonitors(None, None, MonitorEnumProc(_cb), 0)
    except Exception as e:
        log.warning("显示器枚举失败：%s", e)
        return []
    for i, m in enumerate(out):
        m["index"] = i
        m["primary"] = (m["x"] == 0 and m["y"] == 0)
    return out


def desktop_rect() -> dict:
    """整个虚拟桌面（所有显示器拼合）。"""
    _ensure_dpi_aware()
    vx, vy = _virtual_origin()
    try:
        import ctypes
        u = ctypes.windll.user32
        w, h = u.GetSystemMetrics(78), u.GetSystemMetrics(79)
    except Exception:
        w, h = 1920, 1080
    return {"x": vx, "y": vy, "w": w, "h": h}


def monitor_previews(max_w: int = 960) -> list[dict]:
    """每个显示器截一张缩略图（JPEG base64），供录制页屏幕列表展示。"""
    import base64
    from PIL import Image, ImageGrab
    out = []
    for m in monitors():
        try:
            img = ImageGrab.grab(bbox=(m["x"], m["y"], m["x"] + m["w"], m["y"] + m["h"]),
                                 all_screens=True)
            w, h = img.size
            scale = min(1.0, max_w / max(w, 1))
            if scale < 1.0:
                img = img.resize((round(w * scale), max(1, round(h * scale))), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=88)
            m = dict(m)
            m["preview"] = base64.b64encode(buf.getvalue()).decode("ascii")
            out.append(m)
        except Exception as e:
            log.warning("屏幕 %s 预览截取失败：%s", m.get("index"), e)
            out.append(m)
    return out




def _window_icon_b64(hwnd: int) -> str:
    """窗口图标 → 32px PNG base64（任何一步失败返回空串）。"""
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        # 64 位句柄必须声明指针返回值：默认 c_int 会截断高位 → 无效句柄
        user32.SendMessageW.restype = ctypes.c_void_p
        user32.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                        ctypes.c_void_p, ctypes.c_void_p]
        user32.GetClassLongPtrW.restype = ctypes.c_void_p
        user32.GetClassLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        hicon = user32.SendMessageW(hwnd, 0x7F, 2, None)      # WM_GETICON ICON_SMALL
        if not hicon:
            hicon = user32.SendMessageW(hwnd, 0x7F, 1, None)  # ICON_BIG
        if not hicon:
            hicon = user32.GetClassLongPtrW(hwnd, -34)        # GCLP_HICONSM
        if not hicon:
            hicon = user32.GetClassLongPtrW(hwnd, -14)        # GCLP_HICON
        if not hicon:
            return ""

        class ICONINFO(ctypes.Structure):
            _fields_ = [("fIcon", wintypes.BOOL),
                        ("xHotspot", wintypes.DWORD),
                        ("yHotspot", wintypes.DWORD),
                        ("hbmMask", wintypes.HBITMAP),
                        ("hbmColor", wintypes.HBITMAP)]
        class BITMAP(ctypes.Structure):
            _fields_ = [("bmType", ctypes.c_long), ("bmWidth", ctypes.c_long),
                        ("bmHeight", ctypes.c_long),
                        ("bmWidthBytes", ctypes.c_long),
                        ("bmPlanes", ctypes.c_uint16),
                        ("bmBitsPixel", ctypes.c_uint16),
                        ("bmBits", ctypes.c_void_p)]
        ii = ICONINFO()
        user32.GetIconInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(ICONINFO)]
        if not user32.GetIconInfo(ctypes.c_void_p(hicon), ctypes.byref(ii)):
            return ""
        try:
            bm = BITMAP()
            gdi32.GetObjectW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                         ctypes.c_void_p]
            if not gdi32.GetObjectW(ii.hbmColor, ctypes.sizeof(bm), ctypes.byref(bm)):
                return ""
            w, h = int(bm.bmWidth), int(bm.bmHeight)
            if not (0 < w <= 256 and 0 < h <= 256):
                return ""
            import struct
            bmi = ctypes.create_string_buffer(40)
            struct.pack_into("IiiHHIIiiII", bmi, 0, 40, w, -h, 1, 32, 0,
                             w * 4, 0, 0, 0, 0)
            buf = ctypes.create_string_buffer(w * 4 * h)
            hdc = user32.GetDC(None)
            gdi32.GetDIBits.restype = ctypes.c_int
            gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                        ctypes.c_uint, ctypes.c_uint,
                                        ctypes.c_void_p, ctypes.c_void_p,
                                        ctypes.c_uint]
            ok = gdi32.GetDIBits(hdc, ii.hbmColor, 0, h, buf, bmi, 0)
            user32.ReleaseDC(0, hdc)
            if not ok:
                return ""
            from PIL import Image
            img = Image.frombuffer("RGBA", (w, h), buf.raw, "raw", "BGRA", 0, 1)
            img = img.resize((32, 32))
            import base64
            b = io.BytesIO()
            img.save(b, format="PNG")
            return base64.b64encode(b.getvalue()).decode("ascii")
        finally:
            gdi32.DeleteObject(ii.hbmMask)
            gdi32.DeleteObject(ii.hbmColor)
    except Exception:
        return ""


_DWMWA_CLOAKED = 14


def _is_cloaked(hwnd: int) -> bool:
    """DWM 隐藏窗口（其它虚拟桌面 / UWP 挂起）：可见性为真但不该被截/录。"""
    import ctypes
    from ctypes import wintypes
    try:
        flag = wintypes.DWORD()
        if ctypes.windll.dwmapi.DwmGetWindowAttribute(
                ctypes.c_void_p(int(hwnd)), _DWMWA_CLOAKED,
                ctypes.byref(flag), ctypes.sizeof(flag)) == 0:
            return bool(flag.value)
    except Exception as e:
        log.debug("DWM 查询窗口是否被系统隐藏失败（忽略）：%s", e)
    return False


def list_windows(with_icons: bool = True) -> list[dict]:
    """可见、未最小化、有标题的顶层窗口（录制/截图候选）。

    EnumWindows 的顺序就是 Z 序（上到下）。截图窗口快选只要矩形，传
    with_icons=False 跳过 32px 图标提取（省一次 GDI 图标读取）。
    """
    import ctypes
    _ensure_dpi_aware()
    user32 = ctypes.windll.user32
    out: list[dict] = []

    def _cb(hwnd, _l):
        try:
            if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
                return 1
            if user32.GetWindowLongW(hwnd, -20) & 0x80:   # WS_EX_TOOLWINDOW
                return 1
            if _is_cloaked(int(hwnd)):
                return 1
            n = user32.GetWindowTextLengthW(hwnd)
            if n <= 0:
                return 1
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, buf, n + 1)
            title = buf.value.strip()
            if not title:
                return 1
            item = {"hwnd": int(hwnd), "title": title[:120]}
            if with_icons:
                item["icon"] = _window_icon_b64(int(hwnd))
                bounds = _dwm_frame_bounds(int(hwnd))
                if bounds:
                    item.update(w=bounds[2] - bounds[0], h=bounds[3] - bounds[1])
            out.append(item)
        except Exception as e:
            log.debug("枚举窗口 %s 失败（跳过该窗口）：%s", hwnd, e)
        return 1

    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
    user32.EnumWindows(EnumProc(_cb), 0)
    return out


def window_rect(hwnd: int) -> dict:
    """窗口当前屏幕矩形（物理像素；取不到回落主屏尺寸）。"""
    import ctypes
    from ctypes import wintypes
    try:
        class RECT(ctypes.Structure):
            _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                        ("right", wintypes.LONG), ("bottom", wintypes.LONG)]
        rc = RECT()
        if ctypes.windll.user32.GetWindowRect(int(hwnd), ctypes.byref(rc)):
            return {"x": rc.left, "y": rc.top,
                    "w": rc.right - rc.left, "h": rc.bottom - rc.top}
    except Exception as e:
        log.debug("GetWindowRect(%s) 失败（忽略）：%s", hwnd, e)
    d = desktop_rect()
    return {"x": d["x"], "y": d["y"], "w": d["w"], "h": d["h"]}


def window_frame_rect(hwnd: int) -> dict:
    """窗口可见区域（DWM 扩展框架，去阴影）；取不到回落 window_rect。"""
    eb = _dwm_frame_bounds(int(hwnd))
    if eb is not None:
        return {"x": eb[0], "y": eb[1],
                "w": max(1, eb[2] - eb[0]), "h": max(1, eb[3] - eb[1])}
    return window_rect(hwnd)


# ---------- 窗口模式：PrintWindow 管道采集 ----------
#
# gdigrab 的 hwnd 模式走窗口 DC 的 GDI 位块传输，GPU 合成的窗口
# （Chrome / Edge / WebView2 / Electron 等）内容根本不经过窗口 DC，
# 录出来是全黑只有鼠标。PW_RENDERFULLCONTENT（Win 8.1+）让目标窗口
# 把 DWM 合成好的内容直接画进我们的位图，这类窗口能正常录到，
# 且窗口被遮挡时内容不丢。尺寸取 DWM 扩展框架边界（去掉阴影黑边）。

_PW_RENDERFULLCONTENT = 0x00000002
_DWMWA_EXTENDED_FRAME_BOUNDS = 9


def _dwm_frame_bounds(hwnd: int):
    """DWM 扩展框架边界（不含阴影的可见区域）；取不到返回 None。"""
    import ctypes
    from ctypes import wintypes
    try:
        rc = wintypes.RECT()
        dwm = ctypes.windll.dwmapi
        if dwm.DwmGetWindowAttribute(ctypes.c_void_p(hwnd),
                                     _DWMWA_EXTENDED_FRAME_BOUNDS,
                                     ctypes.byref(rc),
                                     ctypes.sizeof(rc)) == 0:
            return rc.left, rc.top, rc.right, rc.bottom
    except Exception as e:
        log.debug("DWM 查询窗口实际边界失败（忽略）：%s", e)
    return None


def _window_capture_size(hwnd: int) -> tuple:
    """窗口录制的采集尺寸 (w, h)：扩展框架边界，退化用窗口矩形。"""
    eb = _dwm_frame_bounds(hwnd)
    if eb is None:
        r = window_rect(hwnd)
        eb = (r["x"], r["y"], r["x"] + r["w"], r["y"] + r["h"])
    w, h = max(1, int(eb[2] - eb[0])), max(1, int(eb[3] - eb[1]))
    if w < 16 or h < 16:
        raise ValueError(f"窗口尺寸异常：{w}x{h}")
    return w, h


class _WindowFrameGrabber:
    """PrintWindow 抓帧器：窗口内容 → 固定尺寸 BGRA 顶朝下字节缓冲。

    录制期间窗口缩放：源区域超界截断、不足补黑（一次性日志提示）；
    窗口最小化时 grab() 返回 None，由调用方重发上一帧维持时基。"""

    def __init__(self, hwnd: int, w: int, h: int):
        import ctypes
        from ctypes import wintypes
        self._ct = ctypes
        self._wintypes = wintypes
        self.hwnd = int(hwnd)
        self.w, self.h = int(w), int(h)
        self._buf = ctypes.create_string_buffer(self.w * self.h * 4)
        self._dib_w = self._dib_h = 0
        self._bits = ctypes.c_void_p(0)
        self._hdc_win = self._hbmp = self._hdc_mem = None
        self._resized_logged = False

    def _ensure_dib(self, cw: int, ch: int):
        """DIB 跟随窗口当前尺寸（变大才重建；缩小时沿用旧的，多出的区域补黑）。"""
        if self._hdc_mem is not None and cw <= self._dib_w and ch <= self._dib_h:
            return
        gdi = self._ct.windll.gdi32
        self._close_gdi()
        class BMIH(self._ct.Structure):
            _fields_ = [("biSize", self._ct.c_uint32), ("biWidth", self._ct.c_int32),
                        ("biHeight", self._ct.c_int32), ("biPlanes", self._ct.c_uint16),
                        ("biBitCount", self._ct.c_uint16), ("biCompression", self._ct.c_uint32),
                        ("biSizeImage", self._ct.c_uint32), ("biXPelsPerMeter", self._ct.c_int32),
                        ("biYPelsPerMeter", self._ct.c_int32),
                        ("biClrUsed", self._ct.c_uint32), ("biClrImportant", self._ct.c_uint32)]
        bi = BMIH()
        bi.biSize = self._ct.sizeof(BMIH)
        bi.biWidth, bi.biHeight = cw, -ch          # 负高 = 顶朝下行序
        bi.biPlanes, bi.biBitCount = 1, 32
        self._hdc_win = self._ct.windll.user32.GetWindowDC(
            self._ct.c_void_p(self.hwnd))
        self._hdc_mem = gdi.CreateCompatibleDC(self._ct.c_void_p(self._hdc_win))
        self._bits = self._ct.c_void_p(0)
        self._hbmp = gdi.CreateDIBSection(
            self._ct.c_void_p(self._hdc_mem), self._ct.byref(bi), 0,
            self._ct.byref(self._bits), None, 0)
        if not self._hbmp or not self._bits:
            raise OSError("CreateDIBSection 失败")
        gdi.SelectObject(self._ct.c_void_p(self._hdc_mem),
                         self._ct.c_void_p(self._hbmp))
        self._dib_w, self._dib_h = cw, ch
        self._ct.memset(self._buf, 0, len(self._buf))   # 尺寸变化后整帧清黑

    def _close_gdi(self):
        u32, gdi = self._ct.windll.user32, self._ct.windll.gdi32
        if self._hdc_mem:
            gdi.DeleteDC(self._ct.c_void_p(self._hdc_mem))
            self._hdc_mem = None
        if self._hbmp:
            gdi.DeleteObject(self._ct.c_void_p(self._hbmp))
            self._hbmp = None
        if self._hdc_win:
            u32.ReleaseDC(self._ct.c_void_p(self.hwnd),
                          self._ct.c_void_p(self._hdc_win))
            self._hdc_win = None
        self._bits = self._ct.c_void_p(0)
        self._dib_w = self._dib_h = 0

    def grab(self) -> bytes | None:
        """抓一帧，返回固定 w*h*4 的 BGRA 字节；窗口无效返回 None。"""
        ct = self._ct
        u32, gdi = ct.windll.user32, ct.windll.gdi32
        if not u32.IsWindow(ct.c_void_p(self.hwnd)):
            return None
        r = window_rect(self.hwnd)
        cw, ch = max(1, int(r["w"])), max(1, int(r["h"]))
        if cw < 16 or ch < 16:
            return None
        self._ensure_dib(cw, ch)
        ok = u32.PrintWindow(ct.c_void_p(self.hwnd),
                             ct.c_void_p(self._hdc_mem),
                             _PW_RENDERFULLCONTENT)
        if not ok:
            # PrintWindow 拒绝的窗口退回 BitBlt（经典窗口仍可录）
            ok = gdi.BitBlt(ct.c_void_p(self._hdc_mem), 0, 0, cw, ch,
                            ct.c_void_p(self._hdc_win), 0, 0, 0x00CC0020)
        if not ok:
            return None
        # 源区域 = 当前扩展框架边界在窗口内的偏移；目标缓冲固定启动尺寸
        eb = _dwm_frame_bounds(self.hwnd) or (r["x"], r["y"],
                                              r["x"] + cw, r["y"] + ch)
        off_x = max(0, int(eb[0] - r["x"]))
        off_y = max(0, int(eb[1] - r["y"]))
        copy_w = min(self.w, cw - off_x)
        copy_h = min(self.h, ch - off_y)
        if copy_w <= 0 or copy_h <= 0:
            return self._buf.raw[:]      # 窗口缩到比启动尺寸还小：整帧黑
        if not self._resized_logged and (copy_w != self.w or copy_h != self.h):
            self._resized_logged = True
            log.info("窗口录制中窗口尺寸变化：%dx%d → 源 %dx%d（超出部分截断/补黑）",
                     self.w, self.h, copy_w, copy_h)
        src_stride = self._dib_w * 4
        dst_stride = self.w * 4
        bits = self._bits
        buf_addr = ct.addressof(self._buf)
        row_bytes = copy_w * 4
        if off_x == 0 and copy_w == self.w:
            ct.memmove(buf_addr, ct.c_void_p(bits.value + off_y * src_stride),
                       row_bytes * copy_h)
        else:
            for row in range(copy_h):
                ct.memmove(buf_addr + row * dst_stride,
                           ct.c_void_p(bits.value + (off_y + row) * src_stride
                                       + off_x * 4),
                           row_bytes)
        return self._buf.raw[:]

    def close(self):
        self._close_gdi()


def _window_capture_thread(hwnd: int, w: int, h: int, fps: int,
                           stdin_w, stop_event: threading.Event,
                           ready: threading.Event, grabber=None, ink=None) -> None:
    """按墙钟节奏抓帧喂 ffmpeg rawvideo 管道。

    帧数对齐墙钟（慢一拍不补帧、重新对齐），保证输出时长与真实时长
    一致——音频是按墙钟录的 WAV，混流时基全靠帧数。抓帧失败/最小化
    重发上一帧；管道断开（ffmpeg 退出）即结束。grabber 供测试注入。"""
    frame_bytes = int(w) * int(h) * 4
    black = b"\x00" * frame_bytes
    last: bytes | None = None
    g = grabber or _WindowFrameGrabber(hwnd, w, h)
    interval = 1.0 / max(1.0, float(fps))
    next_t = time.perf_counter()
    ready.set()
    try:
        while not stop_event.is_set():
            now = time.perf_counter()
            if now < next_t:
                time.sleep(min(0.02, next_t - now))
                continue
            if next_t + interval < now:
                next_t = now      # 落后超过一帧：放弃追赶，从现在重新对齐
            next_t += interval
            try:
                frame = g.grab()
            except Exception:
                log.exception("窗口抓帧异常（本帧跳过）")
                frame = None
            data = frame or last or black
            last = frame or last
            if ink is not None and ink.strokes:
                try:
                    data = ink.apply(data, w, h)
                except Exception:
                    log.exception("窗口画笔渲染失败，保留原始帧")
                    ink = None
            try:
                stdin_w.write(data)
                stdin_w.flush()
            except (BrokenPipeError, OSError, ValueError):
                break             # ffmpeg 已退出（正常停止或失败）
    finally:
        ready.set()
        try:
            stdin_w.close()
        except Exception as e:
            log.debug("关闭 ffmpeg stdin 失败（可能已退出）：%s", e)
        if grabber is None and hasattr(g, "close"):
            g.close()
        log.info("窗口采集线程退出")



# 录制边框宽：屏上画 B px 红框提示。描边/悬浮条走 WDA_EXCLUDEFROMCAPTURE，
