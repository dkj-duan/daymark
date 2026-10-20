"""托盘退出的进程存活回归（2026-10 真实反馈：点了退出，进程还在）。

根因链：功能小窗的 closing 默认 cancel（隐藏复用）→ 主窗关闭时
pywebview 只有 `len(BrowserView.instances) == 0` 才 Application.Exit →
只要有任意一个小窗还活着，wv.start() 就不返回，托盘却已经停了。
所以退出路径的顺序是硬约束：先强制关小窗，再关主窗，并有硬退出兜底。
"""
import inspect
import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import desktop
from vigil.desktop.win32 import post_close


def _block(name, end):
    source = inspect.getsource(desktop)
    return source.split(f"def {name}", 1)[1].split(end, 1)[0]


class ForceExitTest(unittest.TestCase):
    def test_force_exit_timer_hard_exits(self):
        with mock.patch("os._exit") as exited:
            desktop._arm_force_exit(0.05)
            time.sleep(0.25)
        exited.assert_called_once_with(0)


class QuitOrderContractTest(unittest.TestCase):
    def test_popups_close_before_main_window(self):
        body = _block("force_close_windows", "from .popup import")
        self.assertIn("force_close_popups()", body)
        self.assertLess(body.index("force_close_popups()"),
                        body.index("w.destroy()"),
                        "必须先关小窗再关主窗：小窗的 closing 会取消整个退出")

    def test_notification_popups_close_too(self):
        body = _block("force_close_popups", "def force_close_windows")
        self.assertIn("close_all()", body,
                      "提醒卡片也是 pywebview 窗口，不关同样挡住 Application.Exit")

    def test_tray_quit_stops_tray_and_arms_watchdog(self):
        body = _block("quit_app", "tray = pystray.Icon")
        self.assertIn("force_close_windows()", body)
        self.assertIn("_arm_force_exit(", body)
        # 先撤托盘：后面即使卡住，用户也能立刻看到退出已被接受
        self.assertLess(body.index("icon.stop()"), body.index("force_close_windows()"))

    def test_update_exit_uses_same_forced_close(self):
        body = _block("_exit_for_update", "app.api.app_exit_callback = _exit_for_update")
        self.assertIn("force_close_windows()", body)
        self.assertIn("_arm_force_exit(", body)

    def test_no_tray_close_forces_popups(self):
        body = _block("on_closing", "win.events.closing")
        self.assertIn("force_close_popups()", body)
        self.assertIn("_arm_force_exit(", body)

    def test_cleanup_does_not_destroy_popups_after_gui_loop(self):
        body = _block("cleanup", "if not use_webview_gui")
        self.assertNotIn("popup.destroy()", body,
                         "GUI 消息泵退出后 Control.Invoke 会永久阻塞，小窗必须在关主窗前销毁")


class PostCloseTest(unittest.TestCase):
    def test_no_window_is_false(self):
        self.assertFalse(post_close(None))


if __name__ == "__main__":
    unittest.main()
