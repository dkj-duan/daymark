"""热键小窗"隐藏复用"的状态机：不销毁 WebView2，超时才回收。"""
import threading
import time
import types
import unittest

from vigil.desktop import WebviewFeaturePopup


class FakeWin:
    def __init__(self):
        self.hidden = False
        self.shown = 0
        self.destroyed = False
        self.js = []

    def hide(self):
        self.hidden = True

    def show(self):
        self.shown += 1

    def destroy(self):
        self.destroyed = True

    def evaluate_js(self, code):
        self.js.append(code)

    events = types.SimpleNamespace(closed=None, closing=None)


class FakeApi:
    feature_windows = {}


def make_popup(ttl=600.0):
    feature = types.SimpleNamespace(key="quick", label="速记", path="/quick",
                                    title="日迹 · 速记", width=480, height=560,
                                    resizable=False)
    popup = WebviewFeaturePopup("http://127.0.0.1:1/", feature, FakeApi,
                                force_topmost=lambda win: None)
    popup.HIDE_TTL = ttl
    return popup


class FeaturePopupReuseTest(unittest.TestCase):
    def test_hide_without_window_is_noop(self):
        self.assertFalse(make_popup().hide())

    def test_show_reuses_hidden_window_and_notifies_page(self):
        popup = make_popup()
        win = FakeWin()
        popup._win = win
        popup.show()
        self.assertEqual(win.shown, 1, "复用不该新建窗口")
        self.assertTrue(any("vigil-reshow" in code for code in win.js),
                        "复用必须通知页面自己刷新，否则看到的是旧数据")
        self.assertFalse(win.hidden, "重新呼出后窗口应可见")

    def test_hide_keeps_window_alive_then_reclaims_after_ttl(self):
        popup = make_popup(ttl=0.05)
        win = FakeWin()
        popup._win = win
        self.assertTrue(popup.hide())
        self.assertTrue(win.hidden)
        self.assertFalse(win.destroyed, "刚隐藏时窗口要留着，下次呼出才快")
        time.sleep(0.3)
        self.assertTrue(win.destroyed, "超时后要把 WebView2 的内存还给系统")

    def test_reshow_cancels_pending_reclaim(self):
        popup = make_popup(ttl=0.15)
        win = FakeWin()
        popup._win = win
        popup.hide()
        popup.show()
        time.sleep(0.35)
        self.assertFalse(win.destroyed, "呼出之后不能再被上一次隐藏起的定时器销毁")

    def test_duplicate_show_right_after_show_is_ignored(self):
        """热键连发/注入会在刚呼出后又来一发「呼出」：不能真的把窗收起来。

        否则窗口「开一下就被关」，用户看到的是一块空白/近黑的窗一闪
        （真实反馈：『连接或取消时会出现黑色终端弹窗』）。
        """
        popup = make_popup()
        win = FakeWin()
        popup._win = win
        popup._onscreen = True
        popup._shown_at = time.monotonic()          # 刚刚呼出过
        popup.show()
        self.assertFalse(win.hidden, "去抖窗口内的重复呼出必须被丢弃，不许闪窗")
        self.assertTrue(popup._onscreen, "仍然在屏")

    def test_show_after_debounce_still_toggles_hide(self):
        """去抖只针对「刚呼出」；隔开足够久的再按一次仍要能收起（Quake 切换）。"""
        popup = make_popup()
        win = FakeWin()
        popup._win = win
        popup._onscreen = True
        popup._shown_at = time.monotonic() - (popup.DUP_SHOW_MS / 1000.0) - 0.5
        popup.show()
        self.assertTrue(win.hidden, "超过去抖窗口的正常再按仍应收起窗口")
        self.assertFalse(popup._onscreen)

    def test_destroy_marks_force_close_so_teardown_is_not_blocked(self):
        """退出/回收时 X 的拦截必须放行，否则窗口关不掉、进程收不了尾。"""
        popup = make_popup()
        win = FakeWin()
        popup._win = win
        popup.destroy()
        self.assertTrue(win.destroyed)
        self.assertTrue(popup._force_close)


class DismissFeatureTest(unittest.TestCase):
    def test_dismiss_hides_popup_when_available(self):
        from vigil.desktop import _make_js_api_class

        storage = types.SimpleNamespace()
        api_cls = _make_js_api_class(storage)
        popup = make_popup()
        win = FakeWin()
        popup._win = win
        api_cls.popups = {"quick": popup}
        api_cls._dismiss_feature("quick")
        self.assertTrue(win.hidden)
        self.assertFalse(win.destroyed)

    def test_dismiss_falls_back_to_destroy_without_popup(self):
        from vigil.desktop import _make_js_api_class

        api_cls = _make_js_api_class(types.SimpleNamespace())
        api_cls.popups = {}
        win = FakeWin()
        api_cls.feature_windows = {"quick": [win]}
        api_cls._dismiss_feature("quick")
        self.assertTrue(win.destroyed, "拿不到 popup 句柄时要退回真销毁")


if __name__ == "__main__":
    unittest.main()
