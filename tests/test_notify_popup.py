"""桌面提醒弹窗渠道测试：dispatch 的弹窗/Toast 兜底分支。"""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.notify import Notifier


def make_notifier(notify_settings=None):
    storage = MagicMock()
    storage.get_setting.return_value = notify_settings or {}
    storage.recent_beats.return_value = []
    storage.uptime_map.return_value = {}
    return Notifier(storage, dashboard_url="http://localhost:8686")


class DesktopPopupTest(unittest.TestCase):
    def setUp(self):
        # 不真正启动 PowerShell Toast，只记录调用
        patcher = patch.object(Notifier, "_toast", return_value="ok")
        self.mock_toast = patcher.start()
        self.addCleanup(patcher.stop)

    def test_settings_default_popup_on(self):
        """未配置时桌面弹窗默认开启，toast 兜底也默认开启。"""
        s = make_notifier().settings()
        self.assertTrue(s["desktop_popup"])
        self.assertTrue(s["toast"])

    def test_popup_success_skips_toast(self):
        """弹窗成功时不再发系统 Toast。"""
        n = make_notifier()
        n.desktop_popup = lambda title, body, link: True
        results = n.dispatch({"id": 1, "name": "x"}, "todo", "msg")
        self.assertIn(("popup", "ok"), results)
        self.mock_toast.assert_not_called()

    def test_popup_failure_falls_back_to_toast(self):
        """弹窗失败（回调返回 False）时回退系统 Toast。"""
        n = make_notifier()
        n.desktop_popup = lambda title, body, link: False
        results = n.dispatch({"id": 1, "name": "x"}, "todo", "msg")
        self.assertNotIn(("popup", "ok"), results)
        self.mock_toast.assert_called_once()

    def test_popup_raise_falls_back_to_toast(self):
        """弹窗回调抛异常时回退系统 Toast，且异常不外泄。"""
        n = make_notifier()

        def boom(title, body, link):
            raise RuntimeError("boom")

        n.desktop_popup = boom
        results = n.dispatch({"id": 1, "name": "x"}, "remind", "msg")
        self.assertNotIn(("popup", "ok"), results)
        self.mock_toast.assert_called_once()

    def test_popup_disabled_uses_toast(self):
        """开关关闭时直接走系统 Toast。"""
        n = make_notifier({"desktop_popup": False})
        called = []
        n.desktop_popup = lambda *a: called.append(a) or True
        results = n.dispatch({"id": 1, "name": "x"}, "todo", "msg")
        self.assertEqual(called, [])
        self.mock_toast.assert_called_once()
        self.assertIn(("toast", "ok"), results)

    def test_no_callback_cli_mode_uses_toast(self):
        """无回调（CLI/浏览器模式）时保持原系统 Toast 行为。"""
        n = make_notifier()
        self.assertIsNone(n.desktop_popup)
        results = n.dispatch({"id": 1, "name": "x"}, "down", "msg")
        self.mock_toast.assert_called_once()
        self.assertIn(("toast", "ok"), results)
        self.assertNotIn(("popup", "ok"), results)

    def test_both_off_sends_nothing_local(self):
        """弹窗与 Toast 都关闭时本机渠道静默，webhook 不受影响。"""
        n = make_notifier({"desktop_popup": False, "toast": False})
        n.desktop_popup = lambda *a: True
        results = n.dispatch({"id": 1, "name": "x"}, "todo", "msg")
        self.mock_toast.assert_not_called()
        self.assertNotIn(("popup", "ok"), results)
        self.assertNotIn(("toast", "ok"), results)


class DesktopPopupManagerTest(unittest.TestCase):
    def test_notify_returns_false_on_error(self):
        """GUI 不可用（webview 缺失）时 notify 返回 False，让 Notifier 回退 Toast。"""
        from vigil.desktop_popup import DesktopPopupManager

        class Holder(dict):
            pass

        m = DesktopPopupManager("http://127.0.0.1:1", Holder(), focus_main=None)
        # 强制 _spawn 抛异常模拟 pywebview 缺失/创建失败
        m._spawn = lambda *a: (_ for _ in ()).throw(RuntimeError("no webview"))
        self.assertFalse(m.notify("标题", "正文", "#/todo"))

    def test_notify_returns_true_on_success(self):
        from vigil.desktop_popup import DesktopPopupManager

        m = DesktopPopupManager("http://127.0.0.1:1", {}, focus_main=None)
        m._spawn = lambda *a: None
        self.assertTrue(m.notify("标题", "正文", ""))


if __name__ == "__main__":
    unittest.main()
