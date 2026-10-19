"""屏幕录制：DXGI 桌面复制（ddagrab）优先 → H.264 MP4，分段落盘 + 秒级收尾。

- monitors()：EnumDisplayMonitors 枚举（物理像素，虚拟桌面坐标体系，
  与截图遮罩一致；gdigrab 实测按物理像素采样）
- vigil/tools/record_capture.py：采集源/编码器探测与 ffmpeg 参数组装（纯函数）
- start/stop：状态机 idle → selecting(区域) → countdown(倒计时) → recording
- 悬浮条：tkinter 无边框置顶小窗（倒计时/计时/停止/取消），线程内自洽
- pick_region()：微信式亮区框选（复用截图遮罩的视觉语言），确认后回调

长录制的三条硬要求（都是这轮的设计约束，别再改回去）：
① 分段写盘（默认 5 分钟一段，碎片化 MP4）——进程被杀最多丢当前段；
② ffmpeg 意外退出自动续段重启，并在状态里留痕（不许静默变短）；
③ 收尾只做 concat + 视频流 copy，不重编码——一小时的录像也是秒级。

录制与截图 OCR 互不持锁，但同一时刻全局只允许一个录制任务（_record_lock）。
"""
from __future__ import annotations

import io
import logging
import os
import queue
import re
import subprocess
import threading
import time

from .tools import record_capture as cap
from .tools.ocr_tools import _ensure_dpi_aware, _virtual_origin

log = logging.getLogger("vigil.record")

_SNIP_FONT = "Microsoft YaHei UI"
_BORDER = "#2e7cf6"
# 采集进程意外退出的自动重启上限（超过就说明不是偶发，别死磕）
_MAX_RESTARTS = 3
# 磁盘守卫：剩余空间不够再录 60 秒，或不足 300MB，就优雅收尾保住已有内容
_MIN_FREE_SEC = 60
_MIN_FREE_BYTES = 300 * 1024 * 1024
_DISK_CHECK_SEC = 15


class RecordError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


# ============================ 显示器枚举 ============================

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
                        "w": r.right - r.left, "h": r.bottom - r.top})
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


def monitor_previews(max_w: int = 480) -> list[dict]:
    """每个显示器截一张缩略图（JPEG base64），供录制页屏幕列表展示。"""
    import base64
    from PIL import ImageGrab
    out = []
    for m in monitors():
        try:
            img = ImageGrab.grab(bbox=(m["x"], m["y"], m["x"] + m["w"], m["y"] + m["h"]),
                                 all_screens=True)
            w, h = img.size
            scale = min(1.0, max_w / max(w, 1))
            if scale < 1.0:
                img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))))
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=80)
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
    except Exception:
        pass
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
            out.append(item)
        except Exception:
            pass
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
    except Exception:
        pass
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
    except Exception:
        pass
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
                           ready: threading.Event, grabber=None) -> None:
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
            try:
                stdin_w.write(data)
                stdin_w.flush()
            except (BrokenPipeError, OSError, ValueError):
                break             # ffmpeg 已退出（正常停止或失败）
    finally:
        ready.set()
        try:
            stdin_w.close()
        except Exception:
            pass
        if grabber is None and hasattr(g, "close"):
            g.close()
        log.info("窗口采集线程退出")



# 录制边框宽：屏上画 B px 红框提示。描边/悬浮条走 WDA_EXCLUDEFROMCAPTURE，
# 用户可见、成片不含；因此采集不再几何内缩，可录满显示器原生分辨率（2K/4K）。
REC_BORDER = 4
REC_INSET = 0   # 历史：曾为挡红框内缩 B+2；WDA 排除后保留常量兼容旧测试/调用

# Win10 2004+：系统截图 / gdigrab / 多数录屏 API 都不采集带此亲和的窗口。
# 实测 gdigrab 会采走 WS_EX_LAYERED（CAPTUREBLT），只有 WDA 能把悬浮条挡在成片外。
WDA_EXCLUDEFROMCAPTURE = 0x00000011


def _real_hwnd(widget) -> int:
    """Tk 的 overrideredirect Toplevel：winfo_id 是 TkChild，要沿
    GetParent 链上到 TkTopLevel 才是能设 exstyle / affinity 的真窗口。"""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        h = int(widget.winfo_id())
        top = h
        while h:
            top = h
            h = user32.GetParent(h)
        return int(top)
    except Exception:
        return 0


def _exclude_from_capture(widget_or_hwnd) -> bool:
    """让窗口对录屏/截图不可见（用户仍看得见）。失败返回 False。"""
    try:
        import ctypes
        if isinstance(widget_or_hwnd, int):
            hwnd = widget_or_hwnd
        else:
            hwnd = _real_hwnd(widget_or_hwnd)
        if not hwnd:
            return False
        ok = ctypes.windll.user32.SetWindowDisplayAffinity(
            ctypes.c_void_p(hwnd), WDA_EXCLUDEFROMCAPTURE)
        return bool(ok)
    except Exception as e:
        log.debug("SetWindowDisplayAffinity 失败：%s", e)
        return False


# ============================ 参数组装（纯函数） ============================

def build_ffmpeg_cmd(ffmpeg: str, out_path: str, *, x: int = 0, y: int = 0,
                     w: int = 0, h: int = 0, fps: int = 30,
                     window_hwnd: int | None = None,
                     capture_size: tuple | None = None,
                     src: dict | None = None, encoder: str = "libx264",
                     quality: str = "balanced", segment_sec: int = 0,
                     start_number: int = 0) -> list[str]:
    """录制命令组装——真正的组装在 record_capture，这里只做新旧两套入参的映射。

    老调用（x/y/w/h + window_hwnd/capture_size）保持兼容：单文件、libx264。
    新链路传 src + encoder + quality + segment_sec（分段 + 硬件编码器）。

    引擎取舍更新（2026-10 实测，别再照旧注释回退）：
    - ddagrab（DXGI 桌面复制）升为主路径：静止桌面不产帧的老毛病出在
      dup_frames 的默认值上，现版本默认 true，实测 6 秒满 179 帧、时长正确；
      同场景 gdigrab 只有 168 帧（28fps，掉帧）。
    - 硬件编码器**必须探测**：本机 RTX 2060 的驱动只提供 NVENC API 13.0，
      ffmpeg 9 要求 13.1，直接不可用；探测不过就用 libx264。
    - 窗口模式仍走 PrintWindow 管道（要能跟住被移动的窗口），取不到尺寸时
      回落 gdigrab hwnd（GPU 合成窗口会黑，但总比录不到强）。"""
    if src is None:
        if window_hwnd and capture_size:
            src = cap.pipe_source(capture_size[0], capture_size[1])
        elif window_hwnd:
            src = cap.hwnd_source(window_hwnd)
        else:
            src = cap.gdigrab_source(x, y, w, h)
    return cap.build_record_cmd(ffmpeg, out_path, src, fps=fps, encoder=encoder,
                                quality=quality, segment_sec=segment_sec,
                                start_number=start_number)


_probe_cache: dict = {"key": "", "dda_map": {}, "encoders": {}}


def _dda_map(ffmpeg: str) -> dict[int, int]:
    """显示器索引 → DDA 输出号。进程内缓存，屏幕布局变了才重探。"""
    ms = monitors()
    key = ffmpeg + "|" + ";".join(
        f"{m['x']},{m['y']},{m['w']}x{m['h']}" for m in ms)
    if _probe_cache["key"] != key:
        try:
            _probe_cache["dda_map"] = cap.probe_dda_map(ffmpeg, ms)
        except Exception:
            log.warning("桌面复制探测异常，本轮录制走 gdigrab", exc_info=True)
            _probe_cache["dda_map"] = {}
        _probe_cache["key"] = key
    return _probe_cache["dda_map"]


def _pick_encoder(ffmpeg: str, src: dict, prefer: str, fps: int,
                  quality: str, block: bool = True) -> str:
    """编码器探测缓存：同一（偏好, 源类型, 画质, 帧率）只探一次（每个候选 1 秒）。

    block=False 时**绝不等探测**：拿不到缓存就先用 libx264 开录，同时把探测
    丢到后台线程——探测三个硬件候选要 3 秒，卡在开录前就是把用户开头 3 秒
    录丢了（长录制改造首先不能丢内容）。用户显式点名硬件编码器时（block=True）
    才同步等，那是他选的，等一秒也要照办。"""
    key = (prefer, src["kind"], quality, fps)
    cached = _probe_cache["encoders"].get(key)
    if cached:
        return cached
    if not block:
        threading.Thread(target=_pick_encoder,
                         args=(ffmpeg, src, prefer, fps, quality),
                         name="vigil-enc-probe", daemon=True).start()
        return "libx264"
    try:
        _probe_cache["encoders"][key] = cap.pick_encoder(
            ffmpeg, src, prefer, fps, quality)
    except Exception:
        log.warning("编码器探测异常，用 libx264", exc_info=True)
        _probe_cache["encoders"][key] = "libx264"
    return _probe_cache["encoders"][key]


def warm_capture_probe(ffmpeg: str) -> None:
    """录制页加载时预热探测：显示器映射 + 自动档编码器，都缓存起来。"""
    if not ffmpeg:
        return

    def _warm():
        try:
            _dda_map(ffmpeg)
            # 只预热默认档：硬件支持与否与画质参数无关，三档都探一遍是白烧 CPU
            _pick_encoder(ffmpeg, cap.gdigrab_source(0, 0, 640, 360),
                          "auto", 30, "balanced")
        except Exception:
            log.info("采集能力预热失败（录制时再按需探测）", exc_info=True)

    threading.Thread(target=_warm, name="vigil-cap-warm", daemon=True).start()


def capture_info(ffmpeg: str) -> dict:
    """录制页要显示的采集能力（探测结果进程内缓存，不重复花钱）。

    只报「这台机器有什么」，不报「这次用了什么」——后者在 status().pipeline。"""
    if not ffmpeg:
        return {"ffmpeg": False, "ddagrab": [], "encoders": ["libx264"]}
    try:
        mapped = _dda_map(ffmpeg)
    except Exception:
        log.warning("采集能力探测失败，界面按无桌面复制显示", exc_info=True)
        mapped = {}
    try:
        hw = cap.built_in_encoders(ffmpeg)
    except Exception:
        log.warning("编码器清单读取失败", exc_info=True)
        hw = []
    return {"ffmpeg": True,
            "ddagrab_monitors": sorted(mapped),
            "ddagrab_available": bool(mapped),
            "encoders": ["libx264"] + hw}


def _pipeline_for(ffmpeg: str, meta: dict, rect: tuple, capture_size) -> dict:
    """这一录的采集源 / 编码器 / 分段秒数。探测失败一律降级，绝不录不了。"""
    mode = str(meta.get("mode") or "screen")
    engine = str(meta.get("engine") or "auto")
    quality = str(meta.get("quality") or "balanced")
    prefer = str(meta.get("encoder") or "auto")
    fps = int(meta.get("fps") or 30)
    try:
        seg_sec = int(meta.get("segment_sec") or cap.DEFAULT_SEGMENT_SEC)
    except (TypeError, ValueError):
        seg_sec = cap.DEFAULT_SEGMENT_SEC
    if seg_sec and seg_sec < cap.MIN_SEGMENT_SEC:
        seg_sec = cap.MIN_SEGMENT_SEC
    if mode == "window":
        src = (cap.pipe_source(capture_size[0], capture_size[1])
               if capture_size else cap.hwnd_source(int(meta.get("window_hwnd") or 0)))
    else:
        src = cap.pick_source(mode, rect, monitors(),
                              {} if engine == "gdigrab" else _dda_map(ffmpeg),
                              engine=engine)
    encoder = _pick_encoder(ffmpeg, src, prefer, fps, quality,
                            block=(prefer != "auto"))
    info = {"source": src["kind"], "output_idx": src.get("output_idx"),
            "encoder": encoder, "quality": quality, "segment_sec": seg_sec,
            "fps": fps}
    log.info("采集链：%s", info)
    return {"src": src, "encoder": encoder, "quality": quality,
            "segment_sec": seg_sec, "info": info}


def speaker_loopback() -> tuple | None:
    """默认输出设备的 WASAPI loopback 采样参数 (rate, channels)。

    未安装 pyaudiowpatch 或枚举失败返回 None。"""
    try:
        import pyaudiowpatch as pyaudio
    except ImportError:
        return None
    try:
        p = pyaudio.PyAudio()
        try:
            wasapi = p.get_host_api_info_by_type(pyaudio.paWASAPI)
            default_out = p.get_device_info_by_index(wasapi["defaultOutputDevice"])
            dev = None
            for lb in p.get_loopback_device_info_generator():
                if default_out["name"] in lb["name"]:
                    dev = lb
                    break
            if dev is None:
                for lb in p.get_loopback_device_info_generator():
                    dev = lb
                    break
            if dev is None:
                return None
            return int(dev["defaultSampleRate"]), max(1, int(dev["maxInputChannels"]))
        finally:
            p.terminate()
    except Exception as e:
        log.warning("loopback 枚举失败：%s", e)
        return None


def speaker_available() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("pyaudiowpatch") is not None
    except Exception:
        return False


def _audio_wav_writer(spec: dict, abort: threading.Event):
    """音频录制线程：系统声音（WASAPI loopback）或麦克风 → WAV 文件。

    与视频分开录，停止后由 worker 混流合成——避免实时注入 ffmpeg 的
    UDP/listen/时钟拼接全套复杂度。ready 在流打开后置位；
    spec["first_ts"] = 首帧写入的墙钟时刻（音视频起始对齐的依据）。"""
    path, kind = spec["path"], spec["kind"]
    import wave
    try:
        import pyaudiowpatch as pyaudio
    except ImportError:
        log.warning("pyaudiowpatch 未安装，%s 不录制", kind)
        spec["ready"].set()
        return
    p = pyaudio.PyAudio()
    wf = None
    stream = None
    try:
        if kind == "speaker":
            wasapi = p.get_host_api_info_by_type(pyaudio.paWASAPI)
            default_out = p.get_device_info_by_index(wasapi["defaultOutputDevice"])
            dev = None
            for lb in p.get_loopback_device_info_generator():
                if default_out["name"] in lb["name"]:
                    dev = lb
                    break
            if dev is None:
                for lb in p.get_loopback_device_info_generator():
                    dev = lb
                    break
        else:
            dev = p.get_default_input_device_info()
        if dev is None:
            log.warning("未找到%s设备，%s 不录制", "loopback" if kind == "speaker" else "输入",
                        kind)
            spec["ready"].set()
            return
        rate = int(dev["defaultSampleRate"])
        ch = max(1, int(dev["maxInputChannels"]))
        wf = wave.open(path, "wb")
        wf.setnchannels(ch)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        stream = p.open(format=pyaudio.paInt16, channels=ch, rate=rate,
                        input=True, input_device_index=int(dev["index"]),
                        frames_per_buffer=1024)
        silence_stream = None
        if kind == "speaker":
            # 蓝牙等端点在静音时会休眠，loopback 一个包都不产（read 永久
            # 阻塞，已实翻车）。全程向默认输出喂静音，强制端点保持活跃——
            # WASAPI 共享模式混音，不影响用户正在听的内容
            out_idx = int(wasapi["defaultOutputDevice"])   # 默认输出设备索引
            try:
                silence_stream = p.open(
                    format=pyaudio.paInt16, channels=ch, rate=rate,
                    output=True, output_device_index=out_idx,
                    frames_per_buffer=1024)

                def _feed_silence():
                    zeros = bytes(1024 * ch * 2)
                    while not abort.is_set():
                        try:
                            silence_stream.write(zeros)
                        except Exception:
                            break

                threading.Thread(target=_feed_silence,
                                 name="vigil-record-silence", daemon=True).start()
            except Exception as e:
                log.warning("静音馈入流打开失败（蓝牙设备静音期可能录不到）：%s", e)
        spec["first_ts"] = None   # 首帧成功读取时打点
        spec["ready"].set()
        log.info("%s 采集：%s（%dHz %dch → %s）",
                 "系统声音" if kind == "speaker" else "麦克风",
                 dev["name"], rate, ch, os.path.basename(path))
        first = True
        n_frames = 0
        while not abort.is_set():
            data = stream.read(4096, exception_on_overflow=False)
            if first:
                spec["first_ts"] = time.time()   # 音频时间轴原点
                first = False
            n_frames += len(data) // (2 * ch)
            wf.writeframes(data)
        # 仪表：实录帧数 vs 墙钟应录帧数——差值 = 溢出丢帧（音画漂移来源）
        expect = int((time.time() - spec.get("first_ts", time.time())) * rate)
        log.info("%s 录音收尾：实录 %d 帧，墙钟应录 %d 帧，差 %d（%.2f%%）",
                 "系统声音" if kind == "speaker" else "麦克风",
                 n_frames, expect, expect - n_frames,
                 100 * (expect - n_frames) / max(1, expect))
    except Exception:
        log.exception("%s 采集线程异常", kind)
    finally:
        spec["ready"].set()
        for closer in ((lambda: stream and stream.close()),
                       (lambda: wf and wf.close()),
                       (lambda: p.terminate())):
            try:
                closer()
            except Exception:
                pass


def mic_devices(ffmpeg: str) -> list[str]:
    """dshow 音频设备名列表（解析失败返回空）。"""
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
            capture_output=True, timeout=20,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        raw = (proc.stderr or b"") + (proc.stdout or b"")
        text = raw.decode("gbk", "replace")
        audio = text.split("DirectShow audio devices", 1)
        if len(audio) < 2:
            return []
        names = re.findall(r'"([^"]+)"', audio[1])
        return [n for n in names if not n.startswith("@")]
    except Exception as e:
        log.warning("麦克风设备枚举失败：%s", e)
        return []


# ---------- 点击高亮：录制时实时画在注解层上 ----------
#
# 以前只记事件、收尾用 ffmpeg overlay 烧进成片，代价是**整条视频重编码**
# （长录像要等几分钟）。现在采集走桌面复制合成后的画面，注解层（色键窗口）
# 本来就会被录进去——按键气泡就是这么进的成片，点击高亮同理，直接实时画，
# 收尾永远只做 concat + 流拷贝。见 _record_ui_thread 的 _show_click_ring。


_record_lock = threading.RLock()
_st: dict = {"state": "idle", "proc": None, "out_path": "", "started_at": 0,
             "abort": None, "ui_q": None, "ui_thread": None, "meta": {},
             "tmp_path": "", "errlog": None, "errlog_path": None,
             "last_check": None,
             # 长录制守护用：段目录、下一段序号、重启次数、是否收到停止请求
             "seg_dir": "", "seg_next": 0, "restarts": 0, "stopping": False,
             "pipeline": {}, "note": ""}
_storage = None


def bind_storage(storage) -> None:
    """api 装配时注入存储句柄（录制结束异步落历史）。"""
    global _storage
    _storage = storage


def status() -> dict:
    with _record_lock:
        st = _st["state"]
        out = {"state": st, "elapsed_ms": 0,
               "output": _st["out_path"] if st in ("recording", "finalizing") else "",
               "mode": (_st.get("meta") or {}).get("mode", ""),
               "check": _st.get("last_check"),
               # 采集链与守护状态：用户要能看见「现在用的是哪条链、断过没有」，
               # 不许出问题时只能靠猜
               "pipeline": _st.get("pipeline") or {},
               "segments": len(_st.get("seg_dir") and
                               cap.list_segments(_st["seg_dir"]) or []),
               "restarts": int(_st.get("restarts") or 0),
               "note": _st.get("note") or ""}
        if st == "countdown":
            out["countdown_left_ms"] = max(
                0, int((_st["countdown_until"] - time.time()) * 1000))
        elif st == "recording" and _st["started_at"]:
            out["elapsed_ms"] = int((time.time() - _st["started_at"]) * 1000)
        return out


def _validate_rect(rect: dict) -> tuple[int, int, int, int]:
    try:
        x, y, w, h = int(rect["x"]), int(rect["y"]), int(rect["w"]), int(rect["h"])
    except Exception as e:
        raise RecordError("区域参数不完整") from e
    d = desktop_rect()
    if w < 32 or h < 32:
        raise RecordError("区域太小（至少 32×32）")
    # 夹到虚拟桌面内
    x = max(d["x"], min(x, d["x"] + d["w"] - 32))
    y = max(d["y"], min(y, d["y"] + d["h"] - 32))
    w = min(w, d["x"] + d["w"] - x)
    h = min(h, d["y"] + d["h"] - y)
    return x, y, w, h


def _resolve_rect(cfg: dict) -> tuple[int, int, int, int]:
    """mode=screen 按 monitor 索引取屏（None=整个虚拟桌面）；region 用给定框；
    window 用目标窗口当前矩形（倒计时数字/特效定位用，采集由 gdigrab 跟踪）。"""
    if cfg.get("mode") == "window":
        hwnd = int(cfg.get("window_hwnd") or 0)
        r = window_rect(hwnd)
        return r["x"], r["y"], r["w"], r["h"]
    if cfg.get("mode") == "region":
        region = cfg.get("region")
        if not region:
            raise RecordError("缺少区域坐标")
        return _validate_rect({"x": region[0], "y": region[1],
                               "w": region[2], "h": region[3]})
    idx = cfg.get("monitor")
    if idx is None or int(idx) < 0:
        d = desktop_rect()
        return d["x"], d["y"], d["w"], d["h"]
    ms = monitors()
    if not ms:
        raise RecordError("无法枚举显示器")
    if int(idx) >= len(ms):
        raise RecordError(f"显示器 {idx} 不存在（共 {len(ms)} 块）")
    m = ms[int(idx)]
    return m["x"], m["y"], m["w"], m["h"]


def _output_path(output_dir: str) -> str:
    import datetime
    d = output_dir or _default_records_dir()
    os.makedirs(d, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(d, f"daymark-rec-{ts}.mp4")
    i = 2
    while os.path.exists(path):
        path = os.path.join(d, f"daymark-rec-{ts}-{i}.mp4")
        i += 1
    return path


def start_record(cfg: dict, ffmpeg: str) -> dict:
    """开始录制。mode=region 且未带 region 时先弹框选遮罩（返回 selecting）。"""
    with _record_lock:
        if _st["state"] != "idle":
            raise RecordError("已有录制任务进行中", 409)
        if not ffmpeg:
            raise RecordError("未找到 FFmpeg：请到「视频处理」页一键安装")
        fps = int(cfg.get("fps") or 30)
        if fps not in (15, 24, 25, 30, 60):
            fps = 30
        delay = max(0, min(30, int(cfg.get("delay") or 0)))
        mic = bool(cfg.get("mic"))
        mic_device = str(cfg.get("mic_device") or "").strip()
        if mic and not mic_device:
            devs = mic_devices(ffmpeg)
            if not devs:
                raise RecordError("未枚举到麦克风设备（dshow）")
            mic_device = devs[0]
        speaker = bool(cfg.get("speaker"))
        if speaker and not speaker_available():
            raise RecordError("扬声器采集组件未安装：录制页勾选「扬声器」会自动安装")
        window_hwnd = int(cfg.get("window_hwnd") or 0)
        if str(cfg.get("mode") or "") == "window":
            import ctypes
            if not window_hwnd or not ctypes.windll.user32.IsWindow(
                    ctypes.c_void_p(window_hwnd)):
                raise RecordError("目标窗口已关闭，请重新选择窗口")
        meta = {"mode": str(cfg.get("mode") or "screen"), "fps": fps,
                "delay": delay, "mic": mic, "mic_device": mic_device,
                "window_hwnd": window_hwnd,
                "speaker": speaker,
                "show_cursor": bool(cfg.get("show_cursor", True)),
                "show_click": bool(cfg.get("show_click", True)),
                "show_keys": bool(cfg.get("show_keys", True)),
                "engine": str(cfg.get("engine") or "auto"),
                "encoder": str(cfg.get("encoder") or "auto"),
                "quality": str(cfg.get("quality") or "balanced"),
                "segment_sec": int(cfg.get("segment_sec") or
                                   cap.DEFAULT_SEGMENT_SEC),
                "output_dir": str(cfg.get("output_dir") or "")}
        _st["meta"] = meta
        _st["ffmpeg"] = ffmpeg

        if meta["mode"] == "region" and not cfg.get("region"):
            # 先弹框选遮罩，确认后由 _pick_region_flow 继续
            _st["state"] = "selecting"
            _st["abort"] = threading.Event()
            threading.Thread(target=_pick_region_flow, name="vigil-record-pick",
                             daemon=True).start()
            return {"ok": True, "state": "selecting"}

        return _begin_countdown(_resolve_rect(cfg), delay)


# ============================ 区域框选（微信式亮区） ============================

_pick_lock = threading.Lock()
_MIN_REGION = 32


def pick_region(timeout: float = 180,
                abort: threading.Event | None = None) -> tuple[int, int, int, int] | None:
    """全屏压暗 + 亮区框选。返回 (x, y, w, h) 虚拟桌面物理坐标；取消/超时返回 None。

    视觉语言与截图遮罩一致：压暗底图、亮区、蓝框、尺寸标签、深色操作条。
    确认：操作条「开始录制」/ 回车 / 双击；取消：Esc / 右键 / 「取消」。
    与录制 UI 同款收尾纪律：只在本线程 quit → destroy → 清引用 → GC。"""
    if not _pick_lock.acquire(blocking=False):
        log.info("区域框选已在进行中")
        return None
    try:
        return _pick_region_overlay(timeout=timeout, abort=abort)
    except Exception:
        log.exception("区域框选失败")
        return None
    finally:
        try:
            _pick_lock.release()
        except RuntimeError:
            pass


def _pick_region_overlay(timeout: float,
                         abort: threading.Event | None) -> tuple[int, int, int, int] | None:
    import tkinter as tk
    from PIL import ImageEnhance, ImageGrab, ImageTk

    _ensure_dpi_aware()
    full = ImageGrab.grab(all_screens=True)
    vx, vy = _virtual_origin()
    vw, vh = full.size
    dim = ImageEnhance.Brightness(full).enhance(0.45)

    out: dict = {"rect": None}
    st = {"sel": None, "mode": None, "anchor": None}

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{vw}x{vh}+{vx}+{vy}")
    root.configure(bg="black")
    _exclude_from_capture(root)
    canvas = tk.Canvas(root, width=vw, height=vh, bg="black",
                       highlightthickness=0, bd=0, cursor="crosshair")
    canvas.pack(fill="both", expand=True)
    dim_ph = ImageTk.PhotoImage(dim, master=root)
    canvas.create_image(0, 0, image=dim_ph, anchor="nw")
    bright = canvas.create_image(0, 0, anchor="nw", state="hidden")
    bright_ph = {"img": None}
    border = canvas.create_rectangle(0, 0, 0, 0, outline=_BORDER, width=2,
                                     state="hidden")
    size_t = canvas.create_text(0, 0, text="", fill="#ffffff",
                                font=(_SNIP_FONT, 11, "bold"), anchor="nw",
                                state="hidden")
    hint = canvas.create_text(
        vw // 2, 36, text="拖动框选录制区域 · 回车确认 · Esc 取消",
        fill="#ffffff", font=(_SNIP_FONT, 13, "bold"))

    # 操作条：画布元素（与截图工具条同语言），带命中表
    tb = {"items": [], "btns": [], "key": None}

    def _finish(rect):
        out["rect"] = rect
        try:
            root.quit()
        except Exception:
            pass

    def layout_toolbar():
        s = st["sel"]
        key = (s["x"], s["y"], s["w"], s["h"]) if s else None
        if key == tb["key"] and tb["items"]:
            return
        for it in tb["items"]:
            canvas.delete(it)
        tb.update(items=[], btns=[], key=key)
        if not s:
            return
        pad, gap, btn_w, btn_h = 12, 8, 88, 34
        spec = [("开始录制", "done"), ("取消", "cancel")]
        tb_w = pad * 2 + btn_w * 2 + gap
        tx = min(max(8, s["x"] + s["w"] - tb_w), max(8, vw - tb_w - 8))
        ty = s["y"] + s["h"] + 10
        if ty + btn_h > vh - 8:
            ty = s["y"] - btn_h - 10
        ty = max(8, ty)
        bg = canvas.create_polygon(
            tx, ty + 8, tx + 8, ty, tx + tb_w - 8, ty, tx + tb_w, ty + 8,
            tx + tb_w, ty + btn_h - 8, tx + tb_w - 8, ty + btn_h,
            tx + 8, ty + btn_h, tx, ty + btn_h - 8,
            fill="#1d2129", outline="#3a3f4b", smooth=True, width=1)
        tb["items"].append(bg)
        x = tx + pad
        for label, act in spec:
            primary = act == "done"
            if primary:
                oid = canvas.create_rectangle(
                    x, ty + 5, x + btn_w, ty + btn_h - 5,
                    fill=_BORDER, outline="")
                tb["items"].append(oid)
            tid = canvas.create_text(
                x + btn_w / 2, ty + btn_h / 2, text=label,
                fill="#ffffff", font=(_SNIP_FONT, 10, "bold"))
            tb["items"].append(tid)
            tb["btns"].append((x, x + btn_w, ty, ty + btn_h, act))
            x += btn_w + gap

    def update_selection():
        s = st["sel"]
        if not s or s["w"] < 1 or s["h"] < 1:
            canvas.itemconfig(bright, state="hidden")
            canvas.itemconfig(border, state="hidden")
            canvas.itemconfig(size_t, state="hidden")
            layout_toolbar()
            return
        crop = full.crop((s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"]))
        bright_ph["img"] = ImageTk.PhotoImage(crop, master=root)
        canvas.itemconfig(bright, image=bright_ph["img"], state="normal")
        canvas.coords(bright, s["x"], s["y"])
        canvas.coords(border, s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"])
        canvas.itemconfig(border, state="normal")
        canvas.itemconfig(size_t, text=f"{s['w']} × {s['h']}", state="normal")
        canvas.coords(size_t, s["x"] + 6, max(4, s["y"] - 24))
        layout_toolbar()

    def norm_sel(x0, y0, x1, y1):
        x, y = min(x0, x1), min(y0, y1)
        w, h = abs(x1 - x0), abs(y1 - y0)
        x = max(0, min(x, vw - 1))
        y = max(0, min(y, vh - 1))
        w = min(w, vw - x)
        h = min(h, vh - y)
        return {"x": int(x), "y": int(y), "w": int(w), "h": int(h)}

    def hit_toolbar(x, y):
        for x0, x1, y0, y1, act in tb["btns"]:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return act
        return None

    def confirm():
        s = st["sel"]
        if not s or s["w"] < _MIN_REGION or s["h"] < _MIN_REGION:
            return
        _finish((vx + s["x"], vy + s["y"], s["w"], s["h"]))

    def on_press(e):
        act = hit_toolbar(e.x, e.y)
        if act == "done":
            confirm()
            return
        if act == "cancel":
            _finish(None)
            return
        s = st["sel"]
        if s and s["x"] <= e.x <= s["x"] + s["w"] and s["y"] <= e.y <= s["y"] + s["h"]:
            st["mode"] = "move"
            st["anchor"] = (e.x, e.y, s["x"], s["y"])
        else:
            st["mode"] = "new"
            st["anchor"] = (e.x, e.y)
            st["sel"] = {"x": e.x, "y": e.y, "w": 0, "h": 0}

    def on_drag(e):
        if not st["mode"] or not st["anchor"]:
            return
        if st["mode"] == "new":
            ax, ay = st["anchor"]
            st["sel"] = norm_sel(ax, ay, e.x, e.y)
        elif st["mode"] == "move":
            ax, ay, sx, sy = st["anchor"]
            s = st["sel"]
            if not s:
                return
            st["sel"] = norm_sel(sx + (e.x - ax), sy + (e.y - ay),
                                 sx + (e.x - ax) + s["w"], sy + (e.y - ay) + s["h"])
        update_selection()

    def on_release(_e):
        st["mode"] = None
        s = st["sel"]
        if s and (s["w"] < _MIN_REGION or s["h"] < _MIN_REGION):
            st["sel"] = None
            update_selection()

    def on_cancel(_e=None):
        _finish(None)

    def on_confirm_key(_e=None):
        confirm()

    def on_dbl(_e=None):
        confirm()

    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)
    canvas.bind("<Button-3>", on_cancel)
    canvas.bind("<Double-Button-1>", on_dbl)
    root.bind("<Escape>", on_cancel)
    root.bind("<Return>", on_confirm_key)

    started = time.time()

    def tick():
        if abort is not None and abort.is_set():
            _finish(None)
            return
        if time.time() - started >= float(timeout):
            log.info("区域框选超时")
            _finish(None)
            return
        root.after(100, tick)

    root.after(50, lambda: (root.lift(), root.focus_force()))
    root.after(100, tick)
    result_rect = None
    try:
        root.mainloop()
        result_rect = out["rect"]
    finally:
        try:
            root.destroy()
        except Exception:
            pass
        # 与录制 UI 同款保险：本线程切断全部 Tk/闭包引用后 GC。
        # 残留给其它线程回收 → Tcl_AsyncDelete → 进程 abort。
        root = canvas = None
        dim_ph = None
        bright_ph["img"] = None
        border = size_t = hint = bright = None
        st.clear()
        tb["items"] = []
        tb["btns"] = []
        tb["key"] = None
        out.clear()
        try:
            del _finish, layout_toolbar, update_selection, norm_sel, hit_toolbar, \
                confirm, on_press, on_drag, on_release, on_cancel, \
                on_confirm_key, on_dbl, tick
        except NameError:
            pass
        import gc as _gc
        _gc.collect()
    return result_rect


def _pick_region_flow():
    abort = _st.get("abort")
    try:
        rect = pick_region(timeout=180, abort=abort)
    except Exception:
        log.exception("区域选择失败")
        rect = None
    with _record_lock:
        if _st["state"] != "selecting":
            return
        if not rect:
            _st["state"] = "idle"
            return
        try:
            _begin_countdown(rect, int((_st.get("meta") or {}).get("delay") or 0))
        except RecordError as e:
            log.warning("区域录制启动失败：%s", e.message)
            _st["state"] = "idle"


def _seg_dir_of(out_path: str, segment_sec: int) -> str:
    return os.path.dirname(cap.segment_pattern(out_path, segment_sec))


def _launch_capture(ffmpeg: str, out_path: str, meta: dict, pipeline: dict,
                    seg_start: int, errlog) -> subprocess.Popen:
    """起一个采集进程；分段模式下从 seg_start 号接着写。"""
    cmd = build_ffmpeg_cmd(ffmpeg, out_path, src=pipeline["src"],
                           encoder=pipeline["encoder"],
                           quality=pipeline["quality"],
                           fps=int(meta.get("fps") or 30),
                           segment_sec=pipeline["segment_sec"],
                           start_number=seg_start)
    log.debug("采集命令：%s", subprocess.list2cmdline(cmd))
    return subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errlog,
        creationflags=0x08000000 if os.name == "nt" else 0)


def _start_cap_thread(pipeline: dict, meta: dict, proc, st) -> None:
    """窗口模式：Python 抓帧线程按墙钟喂 BGRA 帧（PrintWindow 能跟住移动窗口）。"""
    if pipeline["src"]["kind"] != "pipe":
        return
    st["video_pipe"] = True
    st["cap_stop"] = threading.Event()
    hwnd = int(meta.get("window_hwnd") or 0)
    st["cap_thread"] = threading.Thread(
        target=_window_capture_thread,
        args=(hwnd, pipeline["src"]["w"], pipeline["src"]["h"],
              int(meta.get("fps") or 30), proc.stdin, st["cap_stop"],
              threading.Event()),
        name="vigil-rec-cap", daemon=True)
    st["cap_thread"].start()


def _disk_watch(out_path: str, meta: dict, pipeline: dict,
                stop_ev: threading.Event, low_ev: threading.Event) -> None:
    """磁盘守卫：剩余空间撑不到下一秒就提前收尾，别把成片写成半个坏文件。"""
    fps = int(meta.get("fps") or 30)
    while not stop_ev.wait(_DISK_CHECK_SEC):
        free = cap.free_bytes(out_path)
        sec = cap.seconds_until_full_disk(pipeline["src"], fps,
                                          pipeline["quality"], out_path)
        if free >= _MIN_FREE_BYTES and sec >= _MIN_FREE_SEC:
            continue
        log.warning("磁盘空间不足（剩余 %.1f MB，约够录 %.0f 秒），主动收尾",
                    free / 1048576, sec)
        low_ev.set()
        return


def _graceful_stop(proc, st) -> None:
    """优雅收尾：管道输入下 'q' 只是像素字节，要关 stdin；其余发 'q'。"""
    try:
        if st.get("video_pipe"):
            proc.stdin.close()
        else:
            proc.stdin.write(b"q")
            proc.stdin.flush()
        proc.wait(timeout=10)
    except Exception:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                log.warning("采集进程 terminate 也失败，已 kill", exc_info=True)


def _content_ready(out_path: str, st, seg_sec: int) -> bool:
    """有没有可交付的内容：分段看段数，单文件看大小。"""
    if seg_sec:
        return bool(cap.list_segments(st.get("seg_dir") or ""))
    return os.path.exists(out_path) and os.path.getsize(out_path) > 1024


def _run_capture(ffmpeg: str, out_path: str, meta: dict, pipeline: dict,
                 errlog, st) -> tuple[float, int, str]:
    """采集主循环：跑完返回 (t0, 录制毫秒, 需要告诉用户的说明)。

    两条长录制保障都在这里：
    ① 进程意外退出（驱动抽风、DDA 被别的程序抢走、OOM）→ 自动重启接着录，
       段号往后排；重启上限内都不算失败，但说明会挂到状态上（不许静默变短）；
    ② 磁盘不足 → 守卫线程置标记，这里主动收尾保已有内容。"""
    t0 = time.time()
    st["started_at"] = t0
    restarts = 0
    note = ""
    stop_ev = threading.Event()
    low_ev = threading.Event()
    guard = threading.Thread(target=_disk_watch,
                             args=(out_path, meta, pipeline, stop_ev, low_ev),
                             name="vigil-record-disk", daemon=True)
    guard.start()
    proc = st["proc"]
    try:
        while True:
            code = proc.wait()
            if st.get("stopping") or st.get("discard"):
                break
            if low_ev.is_set():
                note = "磁盘空间不足，已提前收尾保存"
                break
            if restarts >= _MAX_RESTARTS:
                note = f"采集进程反复退出（已重试 {restarts} 次），已保存此前内容"
                log.error("采集进程反复退出，停止重试：退出码 %s", code)
                break
            restarts += 1
            st["restarts"] = restarts
            # 当场就把话挂到状态上：用户正在录，"刚才断过一次"不能等收尾才说
            note = f"采集中断过 {restarts} 次，已自动续录"
            st["note"] = note
            log.warning("采集进程意外退出（码 %s），第 %d 次自动续录", code, restarts)
            seg_start = len(cap.list_segments(st.get("seg_dir") or ""))
            try:
                proc = _launch_capture(ffmpeg, out_path, meta, pipeline,
                                       seg_start, errlog)
                st["proc"] = proc
                _start_cap_thread(pipeline, meta, proc, st)
            except OSError:
                log.exception("采集进程重启失败，按已录内容收尾")
                break
    finally:
        stop_ev.set()
    duration = int((time.time() - t0) * 1000)
    return t0, duration, note


def _collect_wavs(st, t0: float, vdur: float) -> list[dict]:
    """量出各路 WAV 的开头偏移与漂移倍率（收尾对齐用）。"""
    import wave as _wave
    out: list[dict] = []
    for spec in st.get("wav_specs") or []:
        path = spec["path"]
        if not (os.path.exists(path) and os.path.getsize(path) > 44):
            log.warning("音轨缺失或为空，成片将不带这一路：%s", path)
            continue
        first_ts = spec.get("first_ts") or (t0 - 0.001)
        offset = round(max(0.0, t0 - first_ts), 3)     # >0：音频比视频早开始
        try:
            with _wave.open(path, "rb") as w:
                wdur = w.getnframes() / max(1, w.getframerate())
        except Exception:
            log.warning("WAV 头读不了，跳过漂移校正：%s", path, exc_info=True)
            wdur = 0.0
        tempo = 1.0
        content = wdur - offset
        if content > 0.5 and vdur > 0.5:
            tempo = max(0.25, min(4.0, content / max(0.1, vdur)))
        out.append({"path": path, "offset": offset, "tempo": tempo})
    return out


def _finalize_record(ffmpeg: str, out_path: str, st, meta: dict, t0: float,
                     duration: int, pipeline: dict) -> bool:
    """段文件 + WAV → 成品：**视频流 copy，不重编码**，一小时的录像也是秒级。

    点击高亮/按键气泡改到录制过程中实时画在注解层上（见 _record_ui_thread），
    以前收尾 overlay 要整条重编码，长录像等几分钟——那条路已经删了。"""
    seg_sec = int(pipeline.get("segment_sec") or 0)
    segments: list[str] = []
    dropped: list[str] = []
    if seg_sec:
        # 逐段探一次时长：被 kill 的那一段往往连 fragment 头都没写完，
        # 留着它 concat 会整体失败（实测），必须当场挑出去
        for seg in cap.list_segments(st.get("seg_dir") or _seg_dir_of(out_path, seg_sec)):
            dur_ms = _probe_duration_ms(ffmpeg, seg)
            if dur_ms > 100:
                segments.append(seg)
            else:
                dropped.append(seg)
    for spec in st.get("wav_specs") or []:
        try:
            spec["thread"].join(3)      # WAV 关掉才有正确头
        except Exception:
            log.warning("音频线程未在 3 秒内退出，继续收尾", exc_info=True)
    cap_thread = st.get("cap_thread")
    if cap_thread is not None:
        if st.get("cap_stop"):
            st["cap_stop"].set()
        cap_thread.join(2)
    if dropped:
        log.warning("中断导致 %d 段不可用（已跳过）：%s",
                    len(dropped), [os.path.basename(p) for p in dropped])
        with _record_lock:
            st["note"] = (f"中断丢了 {len(dropped)} 段（约 "
                          f"{len(dropped) * int(seg_sec)} 秒内），其余已保存")
    # 视频总时长：分段就逐段累加（也是漂移校正的分母），单文件直接探
    if segments:
        vdur = sum(_probe_duration_ms(ffmpeg, s) for s in segments) / 1000.0
    else:
        vdur = _probe_duration_ms(ffmpeg, out_path) / 1000.0
    wavs = _collect_wavs(st, t0, vdur)
    tmp_out = out_path + ".mux"
    if segments:
        list_path = os.path.join(st.get("seg_dir") or os.path.dirname(out_path),
                                 "concat.txt")
        with open(list_path, "w", encoding="utf-8") as fh:
            fh.write(cap.concat_list_text(segments))
        cmd = cap.build_finalize_cmd(ffmpeg, list_path, tmp_out, wavs,
                                     duration_sec=vdur)
    else:
        cmd = cap.build_finalize_cmd(ffmpeg, out_path, tmp_out, wavs,
                                     concat=False, duration_sec=vdur)
    log.info("收尾合成：%d 段 / %d 路音频，视频流 copy（不重编码）",
             len(segments) or 1, len(wavs))
    rem = subprocess.run(cmd, capture_output=True, timeout=600,
                         creationflags=0x08000000 if os.name == "nt" else 0)
    if rem.returncode == 0 and os.path.exists(tmp_out):
        os.replace(tmp_out, out_path)
        for wv in wavs:
            try:
                os.remove(wv["path"])
            except OSError:
                log.warning("临时 WAV 清理失败：%s", wv["path"], exc_info=True)
        _remove_seg_dir(st.get("seg_dir") or "")
        return True
    log.warning("收尾合成失败（%s）：%s", rem.returncode,
                (rem.stderr or b"").decode("gbk", "replace")[:300])
    if segments:
        # 合成失败也不能丢内容：挑**最大**那段直接当成品交还给用户
        # （丢帧/重启后段大小差很多，第一段往往不是最长的那段）
        biggest = max(segments, key=lambda p: os.path.getsize(p))
        try:
            os.replace(biggest, out_path)
            _remove_seg_dir(st.get("seg_dir") or "")
            with _record_lock:
                st["note"] = "分段合并失败，已保留其中最长的一段"
            return True
        except OSError:
            log.exception("段文件转存成品失败：%s", biggest)
    return False


def _remove_seg_dir(seg_dir: str) -> None:
    """成品写成就清掉段目录——留着就是双份磁盘占用，用户看得见。"""
    if not seg_dir or not os.path.isdir(seg_dir):
        return
    try:
        import shutil
        shutil.rmtree(seg_dir, ignore_errors=False)
    except OSError:
        log.warning("段目录清理失败（不影响成品）：%s", seg_dir, exc_info=True)


def _begin_countdown(rect: tuple[int, int, int, int], delay: int) -> dict:
    """持锁调用。起唯一 UI 线程（倒计时遮罩 + 悬浮条 + 操作注解层共用一个
    Tcl 解释器），到点拉起 ffmpeg。"""
    meta = _st["meta"]
    out_path = _output_path(meta.get("output_dir"))
    deadline = time.time() + delay
    _st.update({"out_path": out_path, "rect": rect, "state": "countdown",
                "countdown_until": deadline, "discard": False,
                "abort": threading.Event()})
    # 等上一轮 UI 线程完全退出（含线程内 gc）：两个 Tcl 解释器重叠会 abort
    prev_ui = _st.get("ui_thread")
    if prev_ui is not None and prev_ui.is_alive() and prev_ui is not threading.current_thread():
        prev_ui.join(timeout=2.0)
    cmd_q: queue.Queue = queue.Queue()
    _st["ui_q"] = cmd_q
    abort = _st["abort"]
    ui_t = threading.Thread(target=_record_ui_thread, args=(cmd_q, abort),
                            name="vigil-record-ui", daemon=True)
    _st["ui_thread"] = ui_t
    ui_t.start()
    cmd_q.put({"cmd": "countdown", "rect": rect, "deadline": deadline,
               "meta": meta})
    # 音频随倒计时并行录制到 WAV（pyaudio 初始化 2~3s，倒计时正好盖住）；
    # 停止后 worker 将视频与 WAV 混流成成品
    wav_specs = []
    for kind, want in (("speaker", meta.get("speaker")),
                       ("mic", meta.get("mic"))):
        if not want:
            continue
        spec = {"kind": kind, "first_ts": None}
        spec["path"] = os.path.join(os.path.dirname(out_path),
                                    f"daymark-rec-audio-{kind}.wav")
        spec["ready"] = threading.Event()
        spec["thread"] = threading.Thread(target=_audio_wav_writer,
                                          args=(spec, abort),
                                          name=f"vigil-record-audio-{kind}",
                                          daemon=True)
        wav_specs.append(spec)
    for spec in wav_specs:
        spec["thread"].start()
    for spec in wav_specs:
        spec["ready"].wait(3)   # 预热等待（init 慢也不阻塞视频启动）
    _st["wav_specs"] = wav_specs

    def worker():
        st = _st
        try:
            # 倒计时（可被取消打断）；UI 线程按 deadline 走字
            while time.time() < deadline:
                if abort.is_set():
                    break
                time.sleep(0.1)
            if abort.is_set():
                _cleanup_temp_files(out_path, st.get("wav_specs"),
                                    st.get("errlog_path"))
                with _record_lock:
                    st["state"] = "idle"
                cmd_q.put({"cmd": "close"})
                return
            # 先收全屏遮罩再起采集，避免录进去一两帧遮罩
            cmd_q.put({"cmd": "hide-mask"})
            if delay > 0:
                time.sleep(0.35)
                if abort.is_set():
                    _cleanup_temp_files(out_path, st.get("wav_specs"),
                                        st.get("errlog_path"))
                    with _record_lock:
                        st["state"] = "idle"
                    cmd_q.put({"cmd": "close"})
                    return
            # 拉起 ffmpeg（音频 WAV 已在倒计时期间并行录制）。
            # 描边/悬浮条走 WDA_EXCLUDEFROMCAPTURE，采集整框原生分辨率（2K/4K 不缩水）
            ffmpeg = st.get("ffmpeg")
            meta = st["meta"] or {}
            x, y, w, h = st["rect"]
            hwnd = int(meta.get("window_hwnd") or 0)
            capture_size = None
            video_origin = (x, y)
            if hwnd:
                try:
                    capture_size = _window_capture_size(hwnd)
                    eb = _dwm_frame_bounds(hwnd)
                    if eb:
                        video_origin = (eb[0], eb[1])   # 成片 (0,0) 的屏幕坐标
                    log.info("窗口模式：PrintWindow 管道采集 %dx%d", *capture_size)
                except Exception as e:
                    log.warning("取窗口尺寸失败（%s），回落 gdigrab hwnd", e)
            pipeline = _pipeline_for(ffmpeg, meta, st["rect"], capture_size)
            seg_sec = int(pipeline["segment_sec"] or 0)
            with _record_lock:
                st["pipeline"] = pipeline["info"]
                st["seg_dir"] = _seg_dir_of(out_path, seg_sec) if seg_sec else ""
                st["seg_next"] = 0
                st["restarts"] = 0
                st["note"] = ""
                st["stopping"] = False
            if seg_sec:
                os.makedirs(st["seg_dir"], exist_ok=True)
            errlog_path = _ffmpeg_errlog_path(out_path)
            errlog = open(errlog_path, "w", encoding="utf-8")
            auds = [s2 for s2 in st.get("wav_specs") or [] if s2["ready"].is_set()]
            log.info("开始录制：%dx%d @%d,%d → %s（音频 %s 路，采集链 %s）",
                     w, h, x, y, out_path, len(auds), pipeline["info"])
            proc = _launch_capture(ffmpeg, out_path, meta, pipeline, 0, errlog)
            with _record_lock:
                st["proc"] = proc
                st["errlog"] = errlog
                st["errlog_path"] = errlog_path
                st["state"] = "recording"
                _start_cap_thread(pipeline, meta, proc, st)
            # UI：撤遮罩、条转计时，并按设置叠操作注解层（同一解释器）
            cmd_q.put({"cmd": "recording", "meta": meta,
                       "rect": (x, y, w, h), "origin": video_origin})
            t0, duration, note = _run_capture(ffmpeg, out_path, meta, pipeline,
                                              errlog, st)
            with _record_lock:
                st["note"] = note
            # stop_record 会与这里并发清状态：时长/落库判断只用本地值，
            # started_at 被清零不能当"没录过"
            discard = bool(st.get("discard"))
            ok = _content_ready(out_path, st, seg_sec)
            log.info("收尾：内容就绪=%s discard=%s", ok, discard)
            if ok and not discard:
                ok = _finalize_record(ffmpeg, out_path, st, meta, t0, duration,
                                      pipeline)
            elif discard:
                errlog = st.get("errlog")
                if errlog:
                    try:
                        errlog.close()
                    except Exception:
                        pass
                    st["errlog"] = None
                _cleanup_temp_files(out_path, st.get("wav_specs"),
                                    st.get("errlog_path"))
                st["errlog_path"] = None
            log.info("收尾完成：ok=%s", ok)
            errlog = st.get("errlog")
            if errlog:
                try:
                    errlog.close()
                except Exception:
                    pass
                st["errlog"] = None
            with _record_lock:
                st["state"], st["proc"] = "idle", None
                st["started_at"] = 0
            # 成功保存 → 立刻自动打开所在目录（不等产物校验：校验要解码
            # 整条片子，长录像会拖十几秒，目录早开早见文件）
            if ok and not discard:
                reveal_in_explorer(out_path)
            # 产物校验：视频帧数/音轨——有声音没画面的事故必须当场暴露
            check = None
            if ok and not discard:
                check = _validate_output(ffmpeg, out_path)
                if check.get("ok"):
                    log.info("录制校验通过：%s（%d 帧）",
                             out_path, check.get("video_frames", 0))
                    # 成功则不留 ffmpeg 日志（在 logs/，也不污染录像目录）
                    elp = st.get("errlog_path")
                    if elp and os.path.exists(elp):
                        try:
                            os.remove(elp)
                        except OSError:
                            pass
                    st["errlog_path"] = None
                else:
                    log.warning("录制产物异常：%s（stderr 日志 %s）",
                                check, st.get("errlog_path"))
                with _record_lock:
                    st["last_check"] = check
            cmd_q.put({"cmd": "close"})
            if ok and not discard:
                if _storage is not None:
                    try:
                        _storage.add_capture(
                            os.path.basename(out_path), out_path,
                            os.path.getsize(out_path), duration,
                            (st["meta"] or {}).get("mode") or "screen")
                    except Exception:
                        log.exception("录制历史落库失败")
                    log.info("录制完成：%s（%s）", out_path, f"{duration/1000:.1f}s")
        except Exception:
            log.exception("录制线程异常")
            with _record_lock:
                st["state"] = "idle"
            cmd_q.put({"cmd": "close"})

    threading.Thread(target=worker, name="vigil-record", daemon=True).start()
    return {"ok": True, "state": "countdown", "delay": delay}


def _probe_duration_ms(ffmpeg: str, path: str) -> int:
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", path],
            capture_output=True, timeout=30,
            creationflags=0x08000000 if os.name == "nt" else 0)
        m = re.search(r"Duration: (\d+):(\d+):(\d+)\.(\d+)",
                      proc.stderr.decode("gbk", "replace"))
        if m:
            h, mi, sec, cs = m.groups()
            return (int(h) * 3600 + int(mi) * 60 + int(sec)) * 1000 + int(cs) * 10
    except Exception:
        pass
    return 0


def _validate_output(ffmpeg: str, out_path: str) -> dict:
    """停止后校验产物：视频轨/音轨/视频帧数。有声音没画面的事故
    （GDI 抓屏时基错乱那回）必须在录完当场暴露，而不是用户播放时才发现。"""
    import re as _re
    try:
        probe = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", out_path],
            capture_output=True, timeout=30,
            creationflags=0x08000000 if os.name == "nt" else 0)
        info = probe.stderr.decode("gbk", "replace")
        has_video = "Video:" in info
        has_audio = "Audio:" in info
        m_dur = _re.search(r"Duration: (\d+):(\d+):(\d+)\.(\d+)", info)
        duration_ms = 0
        if m_dur:
            h, mi, sec, cs = m_dur.groups()
            duration_ms = (int(h) * 3600 + int(mi) * 60 + int(sec)) * 1000                 + int(cs) * 10
        frames = 0
        if has_video:
            dec = subprocess.run(
                [ffmpeg, "-hide_banner", "-i", out_path,
                 "-map", "0:v", "-f", "null", "-"],
                capture_output=True, timeout=60,
                creationflags=0x08000000 if os.name == "nt" else 0)
            m = _re.search(r"frame=\s*(\d+)", dec.stderr.decode("gbk", "replace"))
            frames = int(m.group(1)) if m else 0
        return {"has_video": has_video, "has_audio": has_audio,
                "video_frames": frames, "duration_ms": duration_ms,
                "ok": has_video and frames > 0}
    except Exception as e:
        return {"has_video": False, "has_audio": False, "video_frames": 0,
                "duration_ms": 0, "ok": False, "error": str(e)}


def _ffmpeg_errlog_path(out_path: str) -> str:
    """ffmpeg stderr 日志落在数据目录 logs/，绝不写进录像目录。"""
    name = os.path.splitext(os.path.basename(out_path))[0] + ".ffmpeg.log"
    try:
        if _storage is not None:
            base = os.path.join(os.path.dirname(_storage.path), "logs")
        else:
            base = os.path.join(
                os.environ.get("VIGIL_DATA_DIR",
                               os.path.join(os.path.expanduser("~"), ".vigil")),
                "logs")
        os.makedirs(base, exist_ok=True)
        return os.path.join(base, name)
    except Exception:
        import tempfile
        return os.path.join(tempfile.gettempdir(), name)


def _cleanup_temp_files(out_path: str, wav_specs=None, errlog_path=None) -> None:
    """删除录制中间产物：mp4/mux/段目录/历史 ffmpeg.log/WAV。路径不存在则忽略。"""
    if not out_path:
        return
    paths = [out_path, out_path + ".mux", out_path + ".ffmpeg.log"]
    if errlog_path:
        paths.append(errlog_path)
    for pth in paths:
        try:
            if pth and os.path.exists(pth):
                os.remove(pth)
        except OSError:
            log.warning("中间产物删除失败：%s", pth, exc_info=True)
    # 段目录名只由成品文件名推出（.seg-<stem>/），不必知道分段秒数
    stem = os.path.splitext(os.path.basename(out_path))[0]
    _remove_seg_dir(os.path.join(os.path.dirname(out_path), f".seg-{stem}"))
    for s in wav_specs or []:
        pth = s.get("path") if isinstance(s, dict) else str(s or "")
        try:
            if pth and os.path.exists(pth):
                os.remove(pth)
        except OSError:
            log.warning("临时 WAV 删除失败：%s", pth, exc_info=True)


def reveal_in_explorer(path: str) -> bool:
    """在资源管理器中打开 path 所在目录并选中该文件（Windows）。

    录制成功保存后自动调用（页面录制与热键录制都走这条），也供
    /api/record/reveal 复用。失败只记日志返回 False，绝不影响录制收尾。"""
    if not path or not os.path.exists(path):
        return False
    if os.name != "nt":
        return False
    try:
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)],
                         creationflags=0x08000000)
        return True
    except Exception:
        log.warning("打开所在目录失败：%s", path, exc_info=True)
        return False


def stop_record(discard: bool = False) -> dict:
    """停止/取消。recording 状态：向 stdin 发 'q' 让 ffmpeg 优雅收尾写 mp4
    尾帧——纯视频管线（音频已分离为 WAV）下 'q' 可靠；失效再 kill 兜底。

    discard 语义：countdown/selecting 阶段 = 放弃启动；recording 阶段 =
    丢弃已录内容（kill 进程并删文件）。"""
    with _record_lock:
        st = _st
        state = st["state"]
        if state == "idle":
            return {"ok": True, "state": "idle"}
        if state == "finalizing":
            # 混流收尾中，忽略再次停止，避免删掉半成品
            return {"ok": True, "state": "finalizing"}
        st["discard"] = discard
        if st.get("abort"):
            st["abort"].set()
        proc = st.get("proc")
        out_path = st.get("out_path") or ""
        if state == "recording" and proc is not None:
            # 先立 stopping 标记：worker 的重启守护靠它区分「用户停」与
            # 「进程抽风」，漏了就会在停止后又被拉起一段
            st["stopping"] = True
            if discard:
                try:
                    proc.kill()
                except Exception:
                    log.warning("丢弃时 kill 采集进程失败", exc_info=True)
            else:
                _graceful_stop(proc, st)
        st["proc"] = None
        if discard or state != "recording":
            st["state"] = "idle"
            st["started_at"] = 0
            if st.get("ui_q"):
                st["ui_q"].put({"cmd": "close"})
            # 取消/丢弃，或尚未真正开录（倒计时/框选）→ 清中间产物
            _cleanup_temp_files(out_path, st.get("wav_specs"),
                                st.get("errlog_path"))
            st["errlog_path"] = None
            log.info("录制%s", "已取消" if discard else "已放弃启动")
            return {"ok": True, "state": "idle", "file": ""}
        # 正在录制且保留：进入混流收尾，由 worker 完成后再 idle
        # （过早 idle 会让前端以为成品已就绪，音轨还没混上）
        st["state"] = "finalizing"
        if st.get("ui_q"):
            st["ui_q"].put({"cmd": "close"})
        log.info("录制已停止，正在混流收尾")
        return {"ok": True, "state": "finalizing", "file": out_path}


def _default_records_dir() -> str:
    """默认保存目录 = 数据目录 records/。storage 未绑定时才走 env/~ 兜底。"""
    if _storage is not None:
        try:
            return os.path.join(os.path.dirname(_storage.path), "records")
        except Exception:
            pass
    return os.path.join(
        os.environ.get("VIGIL_DATA_DIR", os.path.join(os.path.expanduser("~"), ".vigil")),
        "records")


def hotkey_cfg() -> dict:
    """热键启动参数 = 设置里的 record 域（含保存目录）+ 页面上次的临时覆盖。"""
    from .settings_contract import record_view
    base = record_view(_storage.get_setting("record", {})) if _storage is not None else {}
    cfg = {
        "mode": base.get("mode") or "screen",
        "monitor": base.get("monitor"),
        "window_hwnd": base.get("window_hwnd") or 0,
        "fps": base.get("fps") or 30,
        "delay": base.get("delay") or 0,
        "mic": bool(base.get("mic")),
        "mic_device": base.get("mic_device") or "",
        "speaker": bool(base.get("speaker")),
        "show_cursor": base.get("show_cursor", True),
        "show_click": base.get("show_click", True),
        "show_keys": base.get("show_keys", True),
        "engine": base.get("engine") or "auto",
        "encoder": base.get("encoder") or "auto",
        "quality": base.get("quality") or "balanced",
        "segment_sec": base.get("segment_sec") or cap.DEFAULT_SEGMENT_SEC,
        "output_dir": base.get("output_dir") or _default_records_dir(),
    }
    cfg.update({k: v for k, v in _last_cfg.items() if v not in (None, "", 0)})
    if cfg.get("mode") == "region":
        cfg.pop("region", None)   # 热键触发时重新框选
    return cfg


class RecordHotkey:
    """热键适配器：开始（设置里的参数，区域模式弹框选）/ 再按停止。"""

    def show(self):
        if _st["state"] == "idle":
            cfg = hotkey_cfg()
            from .tools import video_tools
            try:
                ffmpeg = video_tools.find_ffmpeg()
            except Exception as e:
                log.warning("录制热键：FFmpeg 未就绪 %s", e)
                return
            try:
                start_record(cfg, ffmpeg)
            except RecordError as e:
                log.warning("录制热键：%s", e.message)
        else:
            # 录制中 = 停止并保存；倒计时/框选 = 放弃启动（否则会残留 WAV）
            stop_record(discard=_st["state"] != "recording")


_last_cfg: dict = {}


def remember_last_cfg(cfg: dict) -> None:
    """页面每次开始录制时同步一份，热键直接复用。"""
    global _last_cfg
    _last_cfg = {k: v for k, v in (cfg or {}).items() if k != "region"}


# ============================ 录制 UI（唯一 Tk 线程） ============================
#
# 崩溃教训（tcl86t.dll abort，事件查看器实锤）：悬浮条/倒计时遮罩/操作注解层
# 曾各自开线程建独立 Tcl 解释器——Tk 对象被其它线程 GC 回收时触发
# Tcl_AsyncDelete → Tcl_Panic → 整个进程 abort。现在一次录制只起一个 UI
# 线程：一个 Tk root 挂遮罩窗体 + 悬浮条/注解层两个 Toplevel，全部 Tk 对象
# 只在此线程创建与销毁；worker/stop 只通过 cmd 队列指挥，绝不触碰 Tk。

_VK_NAMES = {
    0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x10: "Shift", 0x11: "Ctrl",
    0x12: "Alt", 0x13: "Pause", 0x14: "Caps", 0x1B: "Esc", 0x20: "Space",
    0x21: "PgUp", 0x22: "PgDn", 0x23: "End", 0x24: "Home",
    0x25: "←", 0x26: "↑", 0x27: "→", 0x28: "↓",
    0x2D: "Ins", 0x2E: "Del", 0x5B: "Win", 0x5C: "Win",
    0x6A: "×", 0x6B: "+", 0x6D: "-", 0x6E: ".", 0x6F: "/",
    0x90: "NumLock", 0x91: "Scroll",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
    0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
}
for _i in range(10):
    _VK_NAMES[0x30 + _i] = chr(0x30 + _i)
    _VK_NAMES[0x60 + _i] = f"Num{_i}"
for _i in range(26):
    _VK_NAMES[0x41 + _i] = chr(0x41 + _i)
for _i in range(12):
    _VK_NAMES[0x70 + _i] = f"F{_i + 1}"

_VK_MOD_ORDER = [(0x11, "Ctrl"), (0x10, "Shift"), (0x12, "Alt"), (0x5B, "Win"), (0x5C, "Win")]


# ---------- 悬浮层几何（纯函数） ----------
#
# **坐标系约定**（2026-10 踩坑，别搞混）：
#   * `rect`（录制区域）是 **Win32 屏幕坐标**：原点 = 主屏左上角，副屏在主屏
#     左/上时该轴为负（`_resolve_rect` / `desktop_rect` / `monitors` 都按此口径）。
#   * Toplevel 的 `wm geometry()` **也吃屏幕坐标** → 直接用 rect，**不要**再减
#     虚拟原点 vx/vy。多减一次会整体平移出去：副屏在主屏左侧时 vx=-1920，
#     红框被推到 x=1920..3840、控制条到 x=3636，而虚拟桌面只到 x=1920 →
#     窗口 `IsWindowVisible` 仍为 True，**屏幕上却什么都看不见**（2026-10 反馈：
#     "录屏时没有红框和停止按钮"）。
#   * 只有 `place()`（父窗口**相对**坐标）才需要减 vx/vy 折算——遮罩 root/act
#     自己就在屏幕 (vx,vy)，子控件用相对坐标（见 `num.place` / `key_label.place`）。

def _border_geometry(rect: tuple[int, int, int, int]) -> str:
    """红框窗口的 geometry 串：与录制区域同尺寸同位置（屏幕坐标）。"""
    return f"{rect[2]}x{rect[3]}+{rect[0]}+{rect[1]}"


def _bar_screen_pos(rect: tuple[int, int, int, int],
                    bar_w: int, bar_h: int) -> tuple[int, int]:
    """控制条左上角的**屏幕坐标**：贴录制区域右上角外侧，并夹进虚拟桌面。

    夹取只为兜底：小区域贴着屏幕左/上边缘时，条会算到屏幕外，夹回来保证
    用户始终看得到「计时 + 停止」。
    """
    d = desktop_rect()
    left, top = d["x"] + 8, d["y"] + 8
    bx = rect[0] + rect[2] - bar_w - 14
    by = max(top, rect[1] - bar_h - 12)
    bx = min(max(bx, left), max(left, d["x"] + d["w"] - bar_w - 8))
    return bx, by


def _record_ui_thread(cmd_q: queue.Queue, abort: threading.Event):
    """录制全部 UI 的唯一线程。cmd：countdown / hide-mask / recording / close。

    录制状态 = 录制区域四周的红色描边（呼吸动画）+ 小控制条（计时/停止/
    取消）。描边/悬浮条/倒计时遮罩都走 WDA_EXCLUDEFROMCAPTURE——用户看得见、
    成片里没有（layered 挡不住 gdigrab 的 CAPTUREBLT，已实测）。
    操作注解层刻意不 exclude，要录进画面。"""
    import ctypes
    import tkinter as tk
    from ctypes import wintypes

    _ensure_dpi_aware()
    user32 = ctypes.windll.user32
    vx, vy = _virtual_origin()
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)

    st = {"phase": "idle", "deadline": 0.0, "t0": 0.0,
          "meta": None, "rect": None, "hwnd": 0}
    blink = {"on": 0}
    ks = {"down": set(), "shown_at": 0.0}
    last_btn = {0x01: False, 0x02: False}

    # ---- 主窗：倒计时遮罩（录制中隐藏；也不进成片） ----
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{vw}x{vh}+{vx}+{vy}")
    root.configure(bg="black")
    root.withdraw()
    _exclude_from_capture(root)
    num = tk.Label(root, text="", bg="black", fg="#ffffff",
                   font=(_SNIP_FONT, 180, "bold"))

    # ---- 录制描边：贴录制区域四周的红框（Frame 拼边；WDA 排除后不进成片） ----
    border = tk.Toplevel(root)
    border.overrideredirect(True)
    border.attributes("-topmost", True)
    # 色键透明：窗口背景与 transparentcolor 同色，中间区域完全透明；
    # 四条红 Frame 铺边。geometry 必须一次带 WxH（只给 +x+y 时窗口
    # 尺寸未定义，place 的相对定位失效 → 整窗被红填满，已实翻车）
    border.attributes("-transparentcolor", "#010203")
    border.configure(bg="#010203")
    border.withdraw()
    _bf = [tk.Frame(border, bg="#e5484d", highlightthickness=0) for _ in range(4)]

    def _place_border(w, h):
        """四个 Frame 拼四周红框（canvas+transparentcolor 实测渲染异常）。"""
        B, w, h = REC_BORDER, max(32, int(w)), max(32, int(h))
        _bf[0].place(x=0, y=0, relwidth=1, height=B)               # 上
        _bf[1].place(x=0, rely=1, y=-B, relwidth=1, height=B)      # 下
        _bf[2].place(x=0, y=0, width=B, relheight=1)               # 左
        _bf[3].place(x=w - B, y=0, width=B, relheight=1)           # 右

    # ---- 控制条：红点计时 + 停止（不可录、可拖动） ----
    bar = tk.Toplevel(root)
    bar.overrideredirect(True)
    bar.attributes("-topmost", True)
    bar.configure(bg="#1d2129")
    BW, BH = 190, 40
    bar.withdraw()
    label = tk.Label(bar, text="", bg="#1d2129", fg="#e8eaed",
                     font=(_SNIP_FONT, 12, "bold"))
    label.place(x=34, y=8)
    dot = tk.Canvas(bar, width=14, height=14, bg="#1d2129", highlightthickness=0)
    dot.place(x=12, y=13)
    dot_item = dot.create_oval(2, 2, 12, 12, fill="#e5484d", outline="")
    stop_btn = tk.Button(bar, text="停止", command=lambda: stop_record(False),
                         relief="flat", cursor="hand2", bg="#e5484d",
                         fg="#ffffff", activebackground="#c93a3f",
                         activeforeground="#ffffff",
                         font=(_SNIP_FONT, 9, "bold"), padx=8, bd=0)
    stop_btn.place(x=BW - 58, y=9)
    drag = {"x": 0, "y": 0}

    def start_drag(e):
        drag["x"], drag["y"] = e.x, e.y

    def do_drag(e):
        bar.geometry(f"+{bar.winfo_x() + e.x - drag['x']}"
                     f"+{bar.winfo_y() + e.y - drag['y']}")
    for _w in (bar, label):
        _w.bind("<Button-1>", start_drag)
        _w.bind("<B1-Motion>", do_drag)

    def _toplevel_hwnd(_w):
        """Tk 的 overrideredirect Toplevel：winfo_id 是 TkChild，要沿
        GetParent 链上到 TkTopLevel 才是能设 exstyle 的真窗口。"""
        try:
            h = _w.winfo_id()
            top = h
            while h:
                top = h
                h = user32.GetParent(h)
            return top
        except Exception:
            return None

    def _layered(_w):
        """WS_EX_LAYERED + WDA_EXCLUDEFROMCAPTURE：用户可见、录屏不采集。

        layered 单独不够——gdigrab 的 CAPTUREBLT 会把分层窗口采进画面（实测）；
        WDA_EXCLUDEFROMCAPTURE 才能把悬浮条/描边挡在成片外。"""
        hwnd = _toplevel_hwnd(_w)
        if not hwnd:
            return
        try:
            style = user32.GetWindowLongW(hwnd, -20)
            user32.SetWindowLongW(hwnd, -20, style | 0x00080000)
        except Exception:
            pass
        _exclude_from_capture(hwnd)

    def _clickthrough(_w):
        hwnd = _toplevel_hwnd(_w)
        if not hwnd:
            return
        try:
            style = user32.GetWindowLongW(hwnd, -20)
            user32.SetWindowLongW(hwnd, -20,
                                  style | 0x00080000 | 0x00000020)
        except Exception:
            pass
        _exclude_from_capture(hwnd)

    def _mouse_passthrough(_w):
        """只加 WS_EX_TRANSPARENT（点击穿透），**不加** WDA 排除采集。

        注解层要能被录进画面，但环/气泡正好压在用户要点的东西上时，
        不能替用户吃掉那一笔点击。"""
        hwnd = _toplevel_hwnd(_w)
        if not hwnd:
            return
        try:
            style = user32.GetWindowLongW(hwnd, -20)
            user32.SetWindowLongW(hwnd, -20, style | 0x00080000 | 0x00000020)
        except Exception:
            log.warning("注解层设置点击穿透失败", exc_info=True)

    def _place_bar(rect):
        # 屏幕坐标直接用（见模块内「坐标系约定」）——曾经多减一次虚拟原点，
        # 副屏在主屏左侧时把控制条推到屏幕外，用户看不到计时与停止按钮。
        bx, by = _bar_screen_pos(rect, BW, BH)
        bar.geometry(f"{BW}x{BH}+{bx}+{by}")

    # ---- 操作注解层（recording 且开启时；不加 LAYERED，会被录进画面） ----
    act = tk.Toplevel(root)
    act.overrideredirect(True)
    act.attributes("-topmost", True)
    act.geometry(f"{vw}x{vh}+{vx}+{vy}")
    key_bg = "#010203"
    act.configure(bg=key_bg)
    act.attributes("-transparentcolor", key_bg)
    act.withdraw()
    canvas = tk.Canvas(act, width=vw, height=vh, bg=key_bg, highlightthickness=0)
    canvas.pack()
    # 不画常驻鼠标圈；点击高亮 / 按键气泡按需出现
    key_label = tk.Label(act, text="", bg="#1d2129", fg="#ffffff",
                         font=(_SNIP_FONT, 16, "bold"), padx=16, pady=8)


    pt = wintypes.POINT()
    # 修饰键集合：第二段普通键要排除它们，避免 "Alt + Alt"
    _MOD_VKS = {vk for vk, _ in _VK_MOD_ORDER} | {0x5B, 0x5C}

    def _hide_key_label():
        try:
            key_label.place_forget()
        except Exception:
            pass
        key_label.config(text="")
        ks["shown_at"] = 0.0

    _FX_RADII = (12, 20, 29)          # 三帧扩散半径（px，物理像素）
    _FX_STEP_MS = 110                 # 每帧停留：总共约 0.33s，跟手又不糊

    def _show_click_ring(cx: int, cy: int) -> None:
        """点击高亮：在注解层上画一圈扩散环，三帧后消失。

        画在这里就会被录进画面（色键层是被合成进桌面的），所以收尾不需要
        再整条重编码贴光斑——那是长录像等几分钟的根源。"""
        ring = canvas.create_oval(cx - _FX_RADII[0], cy - _FX_RADII[0],
                                  cx + _FX_RADII[0], cy + _FX_RADII[0],
                                  outline="#ffe08a", width=4)
        dot = canvas.create_oval(cx - 5, cy - 5, cx + 5, cy + 5,
                                 fill="#f5c343", outline="")

        def step(i):
            if i >= len(_FX_RADII):
                for it in (ring, dot):
                    try:
                        canvas.delete(it)
                    except tk.TclError:
                        return      # 层已随录制结束销毁
                return
            r = _FX_RADII[i]
            try:
                canvas.coords(ring, cx - r, cy - r, cx + r, cy + r)
                canvas.itemconfig(ring, width=max(1, 4 - i))
            except tk.TclError:
                return
            act.after(_FX_STEP_MS, lambda: step(i + 1))
        step(0)

    def poll_action():
        """操作注解：点击高亮 + 按键气泡，都画在注解层上（会被录进成片）。

        - 点击环按**画面坐标**判定在不在录制范围内，按**屏幕坐标**画在
          注解层上（注解层铺满虚拟桌面，原点 vx,vy）——窗口模式下光标移出
          窗口就不该出现环；
        - 按键气泡只在有键按下时出现，松开后短暂停留再隐藏（不留空白框）。"""
        meta = st["meta"] or {}
        rect = st["rect"] or (0, 0, vw, vh)
        if meta.get("show_click"):
            for vk in (0x01, 0x02):
                down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                if down and not last_btn[vk]:
                    user32.GetCursorPos(ctypes.byref(pt))
                    t_rel = time.time() - st.get("t0") if st.get("t0") else -1.0
                    ox, oy = st.get("video_origin") or (rect[0], rect[1])
                    x, y = pt.x - ox, pt.y - oy
                    # 视频已开始、且光标落在录制画面内（环半径留余量）
                    if -0.05 <= t_rel and -30 <= x <= rect[2] + 30 \
                            and -30 <= y <= rect[3] + 30:
                        log.debug("点击环：屏幕(%d,%d) 画面(%d,%d) 层内(%d,%d)",
                                  pt.x, pt.y, x, y, pt.x - vx, pt.y - vy)
                        _show_click_ring(pt.x - vx, pt.y - vy)
                    else:
                        log.debug("点击未画环：t_rel=%.2f 画面坐标=(%d,%d) 画面=%dx%d",
                                  t_rel, x, y, rect[2], rect[3])
                last_btn[vk] = down
        if meta.get("show_keys"):
            down_now = {vk for vk in _VK_NAMES
                        if user32.GetAsyncKeyState(vk) & 0x8000}
            if down_now != ks["down"]:
                ks["down"] = set(down_now)
                ks["shown_at"] = time.time()
                if not ks["down"]:
                    # 全部松开：短暂停留后隐藏，避免闪烁
                    pass
                else:
                    parts = [name for vk, name in _VK_MOD_ORDER if vk in ks["down"]]
                    parts += [_VK_NAMES[vk] for vk in sorted(ks["down"])
                              if vk not in _MOD_VKS]
                    key_label.config(text=" + ".join(parts))
                    # 这里减 vx 是**对的**：place() 用父窗口（act 遮罩，已在
                    # 屏幕原点 vx,vy）的相对坐标，rect 是屏幕坐标，故要折算。
                    # 别照抄到 Toplevel 的 geometry() 上——那里是屏幕坐标（见 _place_bar）。
                    key_label.place(x=(rect[0] - vx + rect[2] / 2),
                                    y=vh - 96, anchor="center")
            elif (not ks["down"]) and ks["shown_at"] and \
                    time.time() - ks["shown_at"] > 0.8:
                # 无键按下且停留够久 → 收掉气泡（不留空白框）
                _hide_key_label()

    def cleanup_and_quit():
        # 只 quit 退出 mainloop；destroy/清引用放在线程栈上做。
        # 在 after 回调里直接 destroy 会边执行边拆 Tcl 命令，且闭包残留的
        # 控件引用会让 Tk 解释器拖到其它线程 GC → Tcl_AsyncDelete abort。
        try:
            root.quit()
        except Exception:
            pass

    user32.GetKeyState.restype = ctypes.c_short
    f10 = {"down": False}

    def tick():
        if abort.is_set():
            cleanup_and_quit()
            return
        try:
            while True:
                msg = cmd_q.get_nowait()
                cmd = msg["cmd"]
                if cmd == "countdown":
                    st.update({"phase": "countdown",
                               "deadline": msg["deadline"],
                               "meta": msg["meta"], "rect": msg["rect"]})
                    st["hwnd"] = int((msg["meta"] or {}).get("window_hwnd") or 0)
                    rect = msg["rect"]
                    # 同 key_label：place() 相对 root 遮罩（已在 vx,vy），故减 vx/vy 折算
                    num.place(x=rect[0] - vx + rect[2] / 2,
                              y=rect[1] - vy + rect[3] / 2, anchor="center")
                    root.deiconify()
                    root.attributes("-alpha", 0.42)
                    # 遮罩只做视觉提示：鼠标必须能点到底下的软件——
                    # 倒计时期间用户要切窗口/点选录制对象
                    _clickthrough(root)
                    _place_bar(rect)
                    bar.deiconify()
                    _layered(bar)
                elif cmd == "hide-mask":
                    root.withdraw()
                elif cmd == "recording":
                    st.update({"phase": "rec", "t0": time.time(),
                               "meta": msg["meta"], "rect": msg["rect"],
                               "video_origin": msg.get("origin")})
                    st["hwnd"] = int((msg["meta"] or {}).get("window_hwnd") or 0)
                    rect = msg["rect"]
                    if not st["hwnd"]:
                        # 红框画在区域外圈；WDA_EXCLUDEFROMCAPTURE 保证不进成片。
                        # 屏幕坐标直接用，别减 vx/vy（见「坐标系约定」）。
                        border.geometry(_border_geometry(rect))
                        _place_border(rect[2], rect[3])
                        border.deiconify()
                        border.update_idletasks()
                        _clickthrough(border)
                    _place_bar(rect)
                    label.config(text="00:00", fg="#e8eaed")
                    meta = msg["meta"]
                    if meta.get("show_click") or meta.get("show_keys"):
                        # 按键气泡/点击高亮按需出现，这里不再预置空白框
                        act.deiconify()
                        # 注解层要录进画面：刻意不加 WDA 排除采集；
                        # 但必须点击穿透，否则环/气泡压住的地方用户点不动
                        _mouse_passthrough(act)
                elif cmd == "close":
                    cleanup_and_quit()
                    return
        except queue.Empty:
            pass
        now = time.time()
        if st["phase"] in ("countdown", "rec"):
            down = bool(user32.GetKeyState(0x79) & 0x8000)   # VK_F10
            if down and not f10["down"]:
                if st["phase"] == "rec":
                    stop_record(False)
                else:
                    abort.set()
            f10["down"] = down
        if st["phase"] == "countdown" and st["deadline"]:
            left = st["deadline"] - now
            num.config(text=str(max(1, int(left) + 1)))
            label.config(text=f"{max(1, int(left) + 1)}s 后开始", fg="#f5b609")
        elif st["phase"] == "rec":
            el = int(now - st["t0"])
            label.config(text=f"{el // 60:02d}:{el % 60:02d}")
            blink["on"] += 1
            on = (blink["on"] // 18) % 2       # ~0.6s 呼吸（33ms tick）
            dot.itemconfig(dot_item, fill="#e5484d" if on else "#7f1d1d")
            if act.state() == "normal":
                poll_action()
        root.after(33, tick)

    root.after(80, tick)
    try:
        root.mainloop()
    finally:
        # 关键保险：在创建线程内销毁并清掉全部 Tk 引用，就地 GC 后再退出。
        # 任何残留给其它线程的控件/解释器引用，GC 时都会
        # Tcl_AsyncDelete（wrong thread）→ Tcl_Panic → abort 进程（已实翻车）。
        # 闭包通过单元格看到这些局部变量，置 None 即切断闭包侧引用。
        try:
            root.destroy()   # 会递归销毁 border/bar/act 及子控件
        except Exception:
            pass
        root = bar = act = border = canvas = None
        num = label = key_label = dot = None
        _bf = None
        stop_btn = None
        dot_item = None
        # 嵌套函数本身引用上述单元格；先丢掉控件再 GC，确保 dealloc 落在本线程
        import gc as _gc
        _gc.collect()
