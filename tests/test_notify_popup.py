"""桌面提醒弹窗渠道测试：dispatch 的弹窗/Toast 兜底分支、
弹窗窗口创建的不抢焦点参数。"""
import os
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.desktop.popup import DesktopPopupManager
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
        """弹窗成功时不再发系统 Toast，且事件类型透传给卡片配色。"""
        n = make_notifier()
        seen = []
        n.desktop_popup = lambda title, body, link, event=None: seen.append(event) or True
        results = n.dispatch({"id": 1, "name": "x"}, "down", "msg")
        self.assertIn(("popup", "ok"), results)
        self.assertEqual(seen, ["down"])
        self.mock_toast.assert_not_called()

    def test_popup_failure_falls_back_to_toast(self):
        """弹窗失败（回调返回 False）时回退系统 Toast。"""
        n = make_notifier()
        n.desktop_popup = lambda title, body, link, event=None: False
        results = n.dispatch({"id": 1, "name": "x"}, "todo", "msg")
        self.assertNotIn(("popup", "ok"), results)
        self.mock_toast.assert_called_once()

    def test_popup_raise_falls_back_to_toast(self):
        """弹窗回调抛异常时回退系统 Toast，且异常不外泄。"""
        n = make_notifier()

        def boom(title, body, link, event=None):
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
        from vigil.desktop.popup import DesktopPopupManager

        class Holder(dict):
            pass

        m = DesktopPopupManager("http://127.0.0.1:1", Holder(), focus_main=None)
        # 强制 _spawn 抛异常模拟 pywebview 缺失/创建失败
        m._spawn = lambda *a: (_ for _ in ()).throw(RuntimeError("no webview"))
        self.assertFalse(m.notify("标题", "正文", "#/todo"))

    def test_notify_returns_true_on_success(self):
        from vigil.desktop.popup import DesktopPopupManager

        m = DesktopPopupManager("http://127.0.0.1:1", {}, focus_main=None)
        m._spawn = lambda *a: None
        self.assertTrue(m.notify("标题", "正文", ""))


    def test_stack_layout_closes_gap_after_middle_closes(self):
        """关掉中间那张，下面的必须立刻补位——不能屏幕上留个空洞。"""
        from vigil.desktop.popup import GAP, MARGIN, stack_layout

        work = (1920, 0)
        plan = [("a", 400, 120, work), ("b", 400, 120, work), ("c", 400, 120, work)]
        ys = {i: y for i, _, y, _, _ in stack_layout(plan)}
        self.assertEqual(ys["a"], MARGIN)
        self.assertEqual(ys["b"], MARGIN + 120 + GAP)
        self.assertEqual(ys["c"], MARGIN + 2 * (120 + GAP))
        self.assertEqual(stack_layout(plan)[0][1], 1920 - 400 - MARGIN)

        after = {i: y for i, _, y, _, _ in stack_layout(plan[1:])}
        self.assertEqual(after["b"], MARGIN)
        self.assertEqual(after["c"], MARGIN + 120 + GAP)

    def test_stack_layout_skips_unmeasured_and_groups_by_monitor(self):
        from vigil.desktop.popup import GAP, MARGIN, stack_layout

        w1, w2 = (1920, 0), (1280, 100)
        out = stack_layout([("a", 400, 90, w1), ("b", 0, 0, w1), ("c", 400, 60, w2)])
        placed = {i: (x, y) for i, x, y, _, _ in out}
        self.assertNotIn("b", placed, "还没量好尺寸的先跳过，别按默认高度占位")
        self.assertEqual(placed["a"], (1920 - 400 - MARGIN, MARGIN))
        self.assertEqual(placed["c"], (1280 - 400 - MARGIN, 100 + MARGIN),
                         "另一块显示器的工作区要独立起算")

    def test_hash_target_normalizes_absolute_urls(self):
        """Notifier 给的是完整地址；赋给 location.hash 前必须只取 fragment。"""
        from vigil.desktop.popup import hash_target

        self.assertEqual(hash_target("http://127.0.0.1:8686/#/todo"), "#/todo")
        self.assertEqual(hash_target("http://127.0.0.1:8686"), "#/")
        self.assertEqual(hash_target("#/m/3"), "#/m/3")
        self.assertEqual(hash_target(""), "")

    def test_close_relayouts_remaining(self):
        from vigil.desktop.popup import DesktopPopupManager

        m = DesktopPopupManager("http://127.0.0.1:1", {}, focus_main=None)
        m._popups = [{"id": "notify-1", "win": None, "link": "", "timer": None}]
        moved = []
        m._relayout = lambda: moved.append("relayout")
        m.close("notify-1")
        self.assertEqual(moved, ["relayout"])
        self.assertEqual(m._popups, [])


class SpawnNoFocusStealTest(unittest.TestCase):
    """提醒弹窗绝不抢焦点：create_window 必须带 focus=False（签名支持时）；
    剪贴板/速记/待办等功能小窗不在本类管辖，仍按各自行为抢焦点。"""

    def _spawn_with(self, create_window):
        fake = types.SimpleNamespace(create_window=create_window)
        mgr = DesktopPopupManager("http://x", {})
        with patch.dict(sys.modules, {"webview": fake}),                 patch.object(DesktopPopupManager, "_place", lambda *a: None),                 patch("threading.Timer") as timer:
            timer.return_value = MagicMock()
            mgr._spawn("标题", "内容", "", "remind")
        return fake

    def test_create_window_gets_focus_false(self):
        """新版 pywebview（签名含 focus）：必须以 focus=False 创建。"""
        calls = {}

        def fake_create(title, url, *, width, height, focus=True, **kw):
            calls["focus"] = focus
            return MagicMock()

        self._spawn_with(fake_create)
        self.assertFalse(calls["focus"])

    def test_old_pywebview_without_focus_param(self):
        """旧版 pywebview 签名没有 focus 形参：不传该参数（TypeError 会
        让弹窗整体回退系统 Toast），防抢焦点交给 _place 的 NOACTIVATE。"""
        calls = {}

        def fake_create(title, url, **kw):
            calls["kw"] = kw
            return MagicMock()

        self._spawn_with(fake_create)
        self.assertNotIn("focus", calls["kw"])

    def test_stealth_styles_never_touch_winforms_show_in_taskbar(self):
        """禁止修改 WinForms ShowInTaskbar（会触发 RecreateHandle 导致 WebView2 0x80004004）。"""
        class StrictForm:
            InvokeRequired = False

            def __setattr__(self, name, value):
                if name == "ShowInTaskbar":
                    raise AssertionError("不得修改 WinForms ShowInTaskbar，避免销毁 WebView2 HWND")
                super().__setattr__(name, value)

        fake_win = types.SimpleNamespace(native=StrictForm())
        fake_u32 = MagicMock()
        fake_u32.GetWindowLongPtrW.return_value = 0x00040000  # WS_EX_APPWINDOW
        fake_dwm = MagicMock()

        def fake_windll(name, **kw):
            return fake_u32 if name == "user32" else fake_dwm

        with patch("ctypes.WinDLL", side_effect=fake_windll):
            DesktopPopupManager._apply_stealth_styles(fake_win, 12345)

        self.assertTrue(fake_u32.SetWindowLongPtrW.called)
        new_style = fake_u32.SetWindowLongPtrW.call_args[0][2]
        self.assertTrue(new_style & 0x00000080, "必须设置 WS_EX_TOOLWINDOW 隐藏任务栏图标")
        self.assertTrue(new_style & 0x08000000, "必须设置 WS_EX_NOACTIVATE 防止抢焦点与打断输入法")
        self.assertFalse(new_style & 0x00040000, "必须清除 WS_EX_APPWINDOW")


if __name__ == "__main__":
    unittest.main()
