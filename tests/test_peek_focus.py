"""预览小窗的激活、原生控件聚焦和页面就绪可能发生在不同线程。"""
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

from vigil import peek
from vigil.desktop import peek_window as pw


class PeekFocusTest(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(peek, "_dismiss_cb", None))
        stack.enter_context(patch.dict(peek._OWN_HWND, hwnd=None))
        stack.enter_context(patch.dict(peek.CURRENT, path="clip.wav", paths=["clip.wav"]))
        stack.enter_context(patch.object(pw.time, "sleep"))
        self.foreground = stack.enter_context(patch.object(pw.win32, "_foreground_hwnd", return_value=42))
        self.popup = pw.PeekPopup("http://localhost", SimpleNamespace(path="/preview"), Mock(), Mock())
        self.addCleanup(self.popup.dismiss)
        self.win = self.popup._win = Mock()
        self.win.native.InvokeRequired = False
        self.win.native.IsDisposed = False
        self.win.native.Visible = True
        self.win.events.loaded.wait.return_value = True
        self.win.evaluate_js.return_value = True

    def test_routes_focus_to_webview_on_ui_thread_without_selecting_an_input(self):
        native = self.win.native
        native.InvokeRequired = True
        native.Invoke.side_effect = lambda action: action()
        with patch.dict("sys.modules", System=SimpleNamespace(Action=lambda action: action)):
            self.popup._focus_preview(self.win, 42)
        native.Invoke.assert_called_once()
        native.webview.Focus.assert_called_once()
        self.win.evaluate_js.assert_called_once_with("document.hasFocus()")
        self.assertEqual(peek._OWN_HWND["hwnd"], 42)

    def test_retries_when_foreground_window_has_no_keyboard_focus(self):
        self.win.evaluate_js.side_effect = [False, False, True]
        self.popup._focus_preview(self.win, 42)
        self.assertEqual(self.win.native.webview.Focus.call_count, 3)

    def test_focus_failure_does_not_start_a_permanent_retry_loop(self):
        self.win.evaluate_js.return_value = False
        self.popup._focus_preview(self.win, 42)
        self.assertEqual(self.win.native.webview.Focus.call_count, 4)

    def test_stops_when_user_switches_away_during_navigation(self):
        def switch(timeout):
            self.foreground.return_value = 77
            return True
        self.win.events.loaded.wait.side_effect = switch
        self.popup._focus_preview(self.win, 42)
        self.win.native.webview.Focus.assert_called_once()
        self.win.evaluate_js.assert_not_called()

    def test_ignores_replaced_window_and_clears_handle_on_close(self):
        self.popup._focus_preview(self.win, 42)
        self.assertTrue(self.popup.dismiss())
        self.popup._win = Mock()
        self.popup._focus_preview(self.win, 42)
        self.assertIsNone(peek._OWN_HWND["hwnd"])
        self.win.native.webview.Focus.assert_called_once()

    def test_repeat_same_file_restores_focus_without_restarting_media(self):
        with patch.object(peek, "selected_files", return_value=["clip.wav"]), \
                patch.object(pw.win32, "window_hwnd", return_value=42), \
                patch.object(pw.win32, "_steal_foreground", return_value=True) as activate:
            self.popup.show()
        activate.assert_called_once_with(42)
        self.win.native.webview.Focus.assert_called_once()
        self.win.destroy.assert_not_called()
        self.popup._force_topmost.assert_not_called()

    def test_dismisses_on_blur_and_outside_click(self):
        import threading
        import time as _time

        real_wait = threading.Event().wait
        self.popup.BLUR_POLL_SEC = 0.005
        self.popup.BLUR_GRACE_SEC = 0.02
        fg_state = {"hwnd": 42}
        with patch.object(pw.win32, "_foreground_hwnd", side_effect=lambda: fg_state["hwnd"]), \
                patch.object(pw.win32, "_is_same_or_owned_hwnd", side_effect=lambda fg, own: fg == own), \
                patch.object(pw.win32, "_any_mouse_button_down", return_value=False):
            self.popup._focus_preview(self.win, 42)
            real_wait(0.04)
            self.win.destroy.assert_not_called()
            fg_state["hwnd"] = 99
            deadline = _time.monotonic() + 1.0
            while _time.monotonic() < deadline and not self.win.destroy.called:
                real_wait(0.01)
            self.win.destroy.assert_called_once()

    def test_dismisses_on_outside_click_even_without_focus_and_ignores_inside_click(self):
        import threading
        import time as _time

        real_wait = threading.Event().wait
        self.popup.BLUR_POLL_SEC = 0.005
        self.popup.BLUR_GRACE_SEC = 0.02
        click = {"down": False, "pos": (250, 250)}
        with patch.object(pw.win32, "_foreground_hwnd", return_value=999), \
                patch.object(pw.win32, "_is_same_or_owned_hwnd", return_value=False), \
                patch.object(pw.win32, "_any_mouse_button_down", side_effect=lambda: click["down"]), \
                patch.object(pw.win32, "_cursor_pos", side_effect=lambda: click["pos"]), \
                patch.object(pw.win32, "_window_rect", return_value=(100, 100, 500, 500)):
            self.popup._focus_preview(self.win, 42)
            real_wait(0.04)
            click["down"] = True
            real_wait(0.03)
            self.win.destroy.assert_not_called()
            click["down"] = False
            real_wait(0.02)
            click["pos"] = (10, 10)
            click["down"] = True
            deadline = _time.monotonic() + 1.0
            while _time.monotonic() < deadline and not self.win.destroy.called:
                real_wait(0.01)
            self.win.destroy.assert_called_once()
