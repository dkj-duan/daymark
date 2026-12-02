"""热键呼出小窗/主面板抢前台键盘焦点：前台锁下多手段绕 + 校验重试。

背景：SetForegroundWindow 受前台锁限制，静默失败是常态——窗口弹出来了，
但打字还落在原来的程序上。_steal_foreground 用假件脚本化"前台锁"行为，
验证重试节奏、Alt 解锁敲击与输入队列借还。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.desktop import _FOCUS_INPUT_JS, _focus_page_input, _steal_foreground
from vigil.desktop.win32 import _raise_popup


class _Fn:
    """可挂 restype/argtypes 的可调用假件（真实 user32 函数才有这两个属性）。"""

    def __init__(self, fn):
        self._fn = fn
        self.restype = None
        self.argtypes = None
        self.calls = []

    def __call__(self, *args):
        self.calls.append(args)
        return self._fn(*args)


def _as_int(x):
    v = getattr(x, "value", x)
    return int(v or 0)


class FakeUser32:
    """带前台锁的 user32 假件：第 steal_ok_call 次 SetForegroundWindow 才生效。

    steal_ok_call=None 表示永远锁住（模拟高权限/全屏程序占着前台）。
    """

    def __init__(self, mine, other, steal_ok_call=1):
        self.mine, self.other = mine, other
        self.fg = other
        self.steal_ok_call = steal_ok_call
        self._fg_calls = 0
        self.GetForegroundWindow = _Fn(lambda: self.fg)
        self.GetWindowThreadProcessId = _Fn(lambda h, p: 77)
        self.AttachThreadInput = _Fn(lambda a, b, f: True)
        self.SetForegroundWindow = _Fn(self._set_fg)
        self.BringWindowToTop = _Fn(lambda h: 1)
        self.SwitchToThisWindow = _Fn(lambda h, f: None)  # 兜底手段也失败
        self.keybd_event = _Fn(lambda *a: None)

    def _set_fg(self, h):
        self._fg_calls += 1
        if self._fg_calls == self.steal_ok_call:
            self.fg = _as_int(h)
            return 1
        return 0


class FakeKernel32:
    def __init__(self):
        self.GetCurrentThreadId = _Fn(lambda: 99)  # 与 FakeUser32 的 tid=77 不同线程


class StealForegroundTest(unittest.TestCase):
    MINE, OTHER = 0x1234, 0x5678

    def _steal(self, u32, **kw):
        sleeps = []
        ok = _steal_foreground(self.MINE, u32=u32, k32=FakeKernel32(),
                               sleep=sleeps.append, **kw)
        return ok, sleeps

    def test_first_try_wins_without_keyboard_noise(self):
        u32 = FakeUser32(self.MINE, self.OTHER, steal_ok_call=1)
        ok, sleeps = self._steal(u32)
        self.assertTrue(ok)
        self.assertEqual(sleeps, [], "一次成功不该等待重试")
        self.assertEqual(u32.keybd_event.calls, [], "一次成功不该动键盘（Alt 敲击会惊动当前程序）")
        self.assertEqual(len(u32.AttachThreadInput.calls), 2,
                         "借来的输入队列必须归还（attach + detach）")

    def test_retries_and_alt_taps_when_foreground_locked(self):
        u32 = FakeUser32(self.MINE, self.OTHER, steal_ok_call=3)
        ok, sleeps = self._steal(u32)
        self.assertTrue(ok, "瞬时前台锁不该一次定胜负，要重试到抢到为止")
        self.assertEqual(len(u32.SetForegroundWindow.calls), 3)
        self.assertEqual([c[0] for c in u32.keybd_event.calls], [0x12, 0x12],
                         "前两轮不动键盘，第三轮才模拟 Alt 敲击解锁")
        self.assertEqual(len(sleeps), 2, "每轮之间短暂等待，容忍前台切换被输入系统压住")

    def test_gives_up_after_attempts(self):
        u32 = FakeUser32(self.MINE, self.OTHER, steal_ok_call=None)
        ok, sleeps = self._steal(u32, attempts=4)
        self.assertFalse(ok)
        self.assertEqual(len(u32.SetForegroundWindow.calls), 4)
        self.assertTrue(u32.SwitchToThisWindow.calls,
                        "每轮抢不到都要用 SwitchToThisWindow 兜底")
        self.assertEqual(len(sleeps), 3, "只在轮次之间等待，最后一轮失败不多睡")

    def test_already_foreground_short_circuits(self):
        u32 = FakeUser32(self.MINE, self.OTHER, steal_ok_call=None)
        u32.fg = self.MINE
        ok, sleeps = self._steal(u32)
        self.assertTrue(ok)
        self.assertEqual(u32.SetForegroundWindow.calls, [], "已在前台就不该再折腾窗口")
        self.assertEqual(sleeps, [])


class PopupTopmostTest(unittest.TestCase):
    def test_topmost_pass_does_not_activate_or_move_the_window(self):
        calls = []
        class User32:
            def SetWindowPos(self, hwnd, z_order, *args):
                calls.append((hwnd, z_order.value, args))
                return True

        import ctypes
        _raise_popup(User32(), 51)
        self.assertEqual(calls, [(51, ctypes.c_void_p(-1).value, (0, 0, 0, 0, 0x0013))])


class FakeWin:
    def __init__(self):
        self.js = []

    def evaluate_js(self, code):
        self.js.append(code)


class BoomWin:
    def evaluate_js(self, code):
        raise RuntimeError("webview 已销毁")


class FocusPageInputTest(unittest.TestCase):
    def test_nudge_targets_main_input_without_side_effects(self):
        win = FakeWin()
        _focus_page_input(win)
        self.assertEqual(len(win.js), 1)
        js = win.js[0]
        self.assertEqual(js, _FOCUS_INPUT_JS)
        self.assertIn("querySelector('textarea')", js, "速记正文是 textarea，优先聚焦它")
        self.assertIn("focus()", js)
        self.assertNotIn("vigil-reshow", js, "聚焦归聚焦，不能顺带清掉用户草稿")

    def test_never_raises(self):
        _focus_page_input(BoomWin())  # 窗口已销毁时静默降级即可


if __name__ == "__main__":
    unittest.main()
