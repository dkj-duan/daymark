"""截图遮罩的事件分发。只在创建线程驱动 Tk，按需导入 _tkinter。"""
import logging
import sys
import time

log = logging.getLogger("vigil.ocr")

# 空闲时可被新会话立即唤醒。持续的空消息也必须定期让出 CPU。
_IDLE_SEC = 0.008
_BATCH_SIZE = 64
_FIRST_FRAME_SEC = 4.0
_QS_KEY_MOUSE_POST = 0x0001 | 0x0006 | 0x0008


def _wait_for_input(delay):
    """只等待本线程的新消息，超时后仍由 Python 检查停止信号和 Tk 定时器。"""
    if sys.platform != "win32":
        return False
    import ctypes
    try:
        # 不设 MWMO_INPUTAVAILABLE，旧消息滞留时不能让等待立即反复返回。
        result = ctypes.windll.user32.MsgWaitForMultipleObjectsEx(
            0, None, max(1, round(delay * 1000)), _QS_KEY_MOUSE_POST, 0)
    except (AttributeError, OSError) as exc:
        log.warning("钉图消息等待不可用，回退到定时检查：%s", exc)
        return False
    if result in (0, 258):  # WAIT_OBJECT_0 / WAIT_TIMEOUT
        return True
    log.warning("钉图消息等待返回 %s，回退到定时检查", result)
    return False


class OverlayLoop:
    """单次框选的生命周期，退出不依赖 Tk 定时器、窗口计数或全局 quit。"""

    def __init__(self):
        self.shown = False
        self.closed = False

    def run(self, root, stop, *, idle_sec=_IDLE_SEC, wake_on_input=False):
        from _tkinter import ALL_EVENTS, DONT_WAIT, IDLE_EVENTS

        deadline = time.monotonic() + _FIRST_FRAME_SEC
        dispatch = root.tk.dooneevent
        while not self.closed and not stop.is_set():
            if not self.shown and time.monotonic() >= deadline:
                log.warning("截图窗口首帧超时，结束本次操作")
                return
            # 反复创建解释器后，Windows 上 ALL_EVENTS 可能连续返回 0，
            # 但 after_idle 仍在排队。显式处理首次映射，避免等到首帧超时。
            if not self.shown:
                dispatch(IDLE_EVENTS | DONT_WAIT)
                if self.closed or stop.is_set():
                    return
            # Windows 上 Tcl_WaitForEvent 曾经持续空转，连 after/after_idle
            # 都没机会执行。每取一条消息就把控制权交还 Python 检查取消。
            drained = False
            for _ in range(_BATCH_SIZE):
                if not dispatch(ALL_EVENTS | DONT_WAIT):
                    drained = True
                    break
                if self.closed or stop.is_set():
                    return
            if self.closed or stop.is_set():
                return
            # 仅在队列排空时允许消息唤醒。满批时仍强制让出 CPU。
            if drained and wake_on_input:
                if _wait_for_input(idle_sec):
                    continue
                wake_on_input = False
            stop.wait(idle_sec)
