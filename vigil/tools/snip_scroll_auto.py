"""长截图的自动滚动节奏和 Win32 滚轮适配。缺少 Win32 时继续使用手动滚动。"""
import ctypes
import sys

_WM_MOUSEWHEEL = 0x020A
_WHEEL_DOWN = -120
_SETTLE_MS = 280
_RECHECK_MS = 180
_MAX_UNCHANGED_OBSERVATIONS = 3


class AutoScroll:
    """一次滚动对应一轮采样，未确认重叠前不会滚动下一步。"""

    def __init__(self):
        self.is_running = False
        self._should_scroll = False
        self._has_scrolled = False
        self._unchanged = 0

    def start(self):
        self.is_running = True
        self._should_scroll = False
        self._has_scrolled = False
        self._unchanged = 0

    def pause(self):
        self.is_running = False

    def prepare_capture(self, scroll):
        if not self.is_running or not self._should_scroll:
            return 0
        scroll()
        self._should_scroll = False
        self._has_scrolled = True
        return _SETTLE_MS

    def observe(self, result):
        """返回下次采样间隔和停下时显示的提示。"""
        if not self.is_running:
            return None, None
        if result in ("error", "waiting", "limit"):
            self.pause()
            return None, None
        if result == "unchanged" and self._has_scrolled:
            self._unchanged += 1
            if self._unchanged < _MAX_UNCHANGED_OBSERVATIONS:
                return _RECHECK_MS, None
            self.pause()
            return None, "画面已停止滚动，可导出或手动继续"
        self._unchanged = 0
        self._should_scroll = True
        return 0, None


def _wheel_params(x, y):
    """WM_MOUSEWHEEL 按带符号的 16 位屏幕坐标传递位置。"""
    if not (-32768 <= x < 32768 and -32768 <= y < 32768):
        raise OSError("屏幕坐标超出滚轮支持范围")
    wparam = (_WHEEL_DOWN & 0xFFFF) << 16
    lparam = ctypes.c_int32((x & 0xFFFF) | ((y & 0xFFFF) << 16)).value
    return wparam, lparam


def bind_scroll_target(box):
    """返回发往同一原始窗口的滚轮动作，不移动鼠标、不切换焦点。"""
    if sys.platform != "win32":
        raise OSError("当前系统请使用手动滚动")
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    window_at = user32.WindowFromPoint
    window_at.argtypes = (wintypes.POINT,)
    window_at.restype = wintypes.HWND
    window_thread = user32.GetWindowThreadProcessId
    window_thread.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    window_thread.restype = wintypes.DWORD
    post_message = user32.PostMessageW
    post_message.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    post_message.restype = wintypes.BOOL

    left, top, right, bottom = box
    point = wintypes.POINT((left + right) // 2, (top + bottom) // 2)
    wparam, lparam = _wheel_params(point.x, point.y)
    hwnd = window_at(point)
    owner = window_thread(hwnd, None) if hwnd else 0
    if not owner:
        raise OSError("找不到选区下方的窗口，请手动滚动")

    def scroll():
        if window_at(point) != hwnd or window_thread(hwnd, None) != owner:
            raise OSError("选区下方的窗口已变化，请恢复窗口或手动滚动")
        if not post_message(hwnd, _WM_MOUSEWHEEL, wparam, lparam):
            raise OSError("目标窗口未接受滚动，请手动滚动")

    return scroll
