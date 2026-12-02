"""热键小窗「隐藏复用 + 闲置销毁」的行为契约。

为什么要测：小窗隐藏后每个都是一个常驻 WebView2 渲染器（实测 60~130MB），
靠 HIDE_TTL 超时回收；但这条链全跑在 Timer 线程里，真机只能靠任务管理器
观察，没法断言。这里用假窗口 + 缩短的 TTL 锁住：隐藏会起定时器、到点真销毁、
期间再呼出会取消回收、销毁前先从 self._win 摘掉（避免并发呼出复用正在销毁的窗口）。
"""
import sys
import time
import types
import unittest
from unittest import mock

from vigil.desktop import feature_windows as fw


class _FakeWin:
    def __init__(self):
        self.hidden = 0
        self.destroyed = 0
        self.shown = 0

    def hide(self):
        self.hidden += 1

    def destroy(self):
        self.destroyed += 1

    def show(self):
        self.shown += 1

    def evaluate_js(self, _js):
        pass


class _WindowEvent:
    def __init__(self):
        self.handlers = []
        self.is_ready = False

    def __iadd__(self, handler):
        self.handlers.append(handler)
        return self

    def is_set(self):
        return self.is_ready

    def set(self):
        self.is_ready = True
        for handler in self.handlers:
            handler()


class _Feature:
    key = "clipboard"
    path = "/clipboard"
    title = "剪贴板"
    width = 320
    height = 480
    resizable = False
    frameless = False


class _JsApiFactory:
    feature_windows = {}

    def __call__(self):
        return object()


def _wait(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


class IdleReclaimTest(unittest.TestCase):
    def setUp(self):
        self.factory = _JsApiFactory()
        self.factory.feature_windows = {}
        for patch in (
            mock.patch.object(fw, "window_hwnd", return_value=0),
            mock.patch.object(fw, "_foreground_hwnd", return_value=0),
            mock.patch.object(fw, "_restore_focus_and_paste", lambda *_: None),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def _popup(self, ttl):
        popup = fw.WebviewFeaturePopup(
            "http://127.0.0.1:1", _Feature(), self.factory, lambda _w: None)
        popup.HIDE_TTL = ttl
        return popup

    def test_idle_ttl_is_three_minutes(self):
        self.assertEqual(fw.WebviewFeaturePopup.HIDE_TTL, 180.0)

    def test_hide_arms_timer_and_reclaims(self):
        popup = self._popup(0.05)
        win = _FakeWin()
        popup._win = win
        popup._onscreen = True
        self.assertTrue(popup.hide())
        self.assertEqual(win.hidden, 1)
        self.assertTrue(_wait(lambda: win.destroyed == 1))
        self.assertIsNone(popup._win)
        self.assertFalse(popup._onscreen)

    def test_reshow_cancels_reclaim(self):
        popup = self._popup(0.05)
        win = _FakeWin()
        popup._win = win
        popup._onscreen = True
        popup.hide()
        popup.show()          # 复用路径：取消定时器
        time.sleep(0.15)
        self.assertEqual(win.destroyed, 0)
        self.assertEqual(win.shown, 1)
        self.assertIs(popup._win, win)

    def test_reclaim_skips_replaced_window(self):
        popup = self._popup(10)
        old, new = _FakeWin(), _FakeWin()
        popup._win = new
        popup._idle = object()    # 非 None 才允许回收
        popup._reclaim(old)
        self.assertEqual(old.destroyed, 0)
        self.assertIs(popup._win, new)

    def test_destroy_detaches_before_teardown(self):
        popup = self._popup(10)
        win = _FakeWin()
        win.events = types.SimpleNamespace(
            loaded=_WindowEvent(), closed=_WindowEvent(), closing=_WindowEvent())
        win.events.loaded.set()
        destroy = win.destroy

        def close_with_browser_hook():
            self.assertIsNone(popup._win)
            self.assertIsNot(win.events.closing.handlers[0](), False)
            destroy()

        win.destroy = close_with_browser_hook
        with mock.patch.dict(sys.modules, webview=types.SimpleNamespace(create_window=lambda *a, **k: win)):
            popup.show()
            popup.destroy()
        self.assertEqual(win.destroyed, 1)
        self.assertIsNone(popup._win)

    def test_init_timeout_discards_window_before_next_hotkey(self):
        popup = self._popup(10)
        popup._force_topmost = mock.Mock()
        failed, replacement = _FakeWin(), _FakeWin()
        for win in (failed, replacement):
            win.events = types.SimpleNamespace(
                loaded=_WindowEvent(), closed=_WindowEvent(), closing=_WindowEvent())
        create = mock.Mock(side_effect=[failed, replacement])
        with mock.patch.dict(sys.modules, webview=types.SimpleNamespace(create_window=create)), \
                mock.patch.object(fw.threading, "Timer") as timer:
            popup.show()
            popup.show()
            self.assertEqual(create.call_count, 1)
            popup._force_topmost.assert_not_called()
            _, expire, args = timer.call_args.args
            expire(*args)
            self.assertEqual(failed.destroyed, 1)
            self.assertIsNone(popup._win)

            popup.show()
            failed.events.loaded.set()
            failed.events.closed.set()
            popup._force_topmost.assert_not_called()
            replacement.events.loaded.set()
            popup._force_topmost.assert_called_once_with(replacement)
            _, expire, args = timer.call_args.args
            expire(*args)
            self.assertIs(popup._win, replacement)
            self.assertEqual(replacement.destroyed, 0)


if __name__ == "__main__":
    unittest.main()
