"""剪贴板小窗：复制成功后关窗，焦点还给原窗口并自动发一次 Ctrl+V。"""
import os
import sys
import threading
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.desktop import (
    WebviewFeaturePopup,
    _make_js_api_class,
    _restore_focus_and_paste,
    _send_ctrl_v,
)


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


def make_feature(key="clipboard"):
    return types.SimpleNamespace(
        key=key, label="剪贴板", path="/clipboard",
        title="日迹 · 剪贴板历史", width=460, height=680, resizable=True)


def make_popup(key="clipboard", ttl=600.0):
    popup = WebviewFeaturePopup(
        "http://127.0.0.1:1/", make_feature(key), FakeApi,
        force_topmost=lambda win: None)
    popup.HIDE_TTL = ttl
    return popup


class SendCtrlVTest(unittest.TestCase):
    def test_sends_ctrl_down_v_down_v_up_ctrl_up(self):
        calls = []

        class U32:
            def keybd_event(self, *args):
                calls.append(args)

        self.assertTrue(_send_ctrl_v(u32=U32(), sleep=lambda _s: None))
        self.assertEqual([c[0] for c in calls], [0x11, 0x56, 0x56, 0x11])
        # down, down, up, up
        self.assertEqual([c[2] for c in calls], [0, 0, 0x0002, 0x0002])

    def test_keybd_event_failure_returns_false(self):
        class U32:
            def keybd_event(self, *args):
                raise OSError("boom")

        self.assertFalse(_send_ctrl_v(u32=U32(), sleep=lambda _s: None))


class RestoreFocusAndPasteTest(unittest.TestCase):
    def test_steals_focus_then_sends_paste(self):
        order = []
        ok = _restore_focus_and_paste(
            0x1234,
            steal=lambda h: order.append(("steal", h)) or True,
            send=lambda: order.append(("send",)) or True,
            sleep=lambda s: order.append(("sleep", s)),
        )
        self.assertTrue(ok)
        self.assertEqual(order[0], ("steal", 0x1234))
        self.assertEqual(order[1][0], "sleep", "焦点交还后要等一拍再发键")
        self.assertEqual(order[2], ("send",))

    def test_skips_send_when_focus_not_restored(self):
        sends = []
        ok = _restore_focus_and_paste(
            0x1234,
            steal=lambda h: False,
            send=lambda: sends.append(1) or True,
            sleep=lambda s: None,
        )
        self.assertFalse(ok, "抢不回焦点就不能盲粘，会粘进错误窗口")
        self.assertEqual(sends, [])

    def test_skips_without_hwnd(self):
        sends = []
        self.assertFalse(_restore_focus_and_paste(
            None, steal=lambda h: True, send=lambda: sends.append(1), sleep=lambda s: None))
        self.assertEqual(sends, [])


class ClipboardAutoPasteTest(unittest.TestCase):
    def test_covered_clipboard_is_raised_again_and_keeps_latest_paste_target(self):
        popup = make_popup()
        win = FakeWin()
        popup._win = win
        popup._onscreen = True
        raised = []
        popup._force_topmost = raised.append
        with patch("vigil.desktop.feature_windows._foreground_hwnd", return_value=22), \
                patch("vigil.desktop.feature_windows.window_hwnd", return_value=11):
            popup.show()
        self.assertEqual(raised, [win])
        self.assertFalse(win.hidden)
        self.assertEqual(popup._prev_hwnd, 22)
        popup.destroy()

    def test_merge_dismisses_only_when_same_popup_session_is_still_open(self):
        api_cls = _make_js_api_class(object())
        popup = make_popup()
        win = FakeWin()
        popup._win = win
        popup._onscreen = True
        popup._shown_at = 1.0
        popup._prev_hwnd = 123
        api_cls.popups = {"clipboard": popup}
        self.addCleanup(popup.destroy)

        def reopen_during_merge(*args):
            popup._shown_at = 2.0
            return True

        with patch("vigil.clipboard_merge.paste_items", side_effect=reopen_during_merge):
            self.assertEqual(api_cls().merge_clipboard([7]), {"ok": True, "dismissed": False})
        self.assertFalse(win.hidden)
        self.assertFalse(popup._pending_paste)

        pasted = threading.Event()
        targets = []

        def restore(hwnd):
            targets.append(hwnd)
            pasted.set()

        with patch("vigil.clipboard_merge.paste_items", return_value=True), \
                patch("vigil.desktop.feature_windows._restore_focus_and_paste", side_effect=restore):
            self.assertEqual(api_cls().merge_clipboard([7]), {"ok": True, "dismissed": True})
            self.assertTrue(pasted.wait(1.0))
        self.assertEqual(targets, [123])

    def test_mark_copied_only_for_clipboard_feature(self):
        cb = make_popup("clipboard")
        quick = make_popup("quick")
        cb.mark_copied()
        quick.mark_copied()
        self.assertTrue(cb._pending_paste)
        self.assertFalse(quick._pending_paste, "速记小窗不该带粘贴标记")

    def test_hide_after_copy_pastes_back_to_prev_window(self):
        popup = make_popup("clipboard")
        win = FakeWin()
        popup._win = win
        popup._prev_hwnd = 0xABCD
        popup.mark_copied()

        pasted = []
        # hide() 在 desktop_feature_windows 里定义，晚绑定查的是定义模块的全局，
        # patch 必须打在它身上（patch vigil.desktop 的 re-export 名不生效）
        import vigil.desktop.feature_windows as popup_mod
        original_restore = popup_mod._restore_focus_and_paste
        done = threading.Event()

        def fake_restore(hwnd):
            pasted.append(hwnd)
            done.set()
            return True

        popup_mod._restore_focus_and_paste = fake_restore
        try:
            self.assertTrue(popup.hide())
            self.assertTrue(done.wait(1.0), "复制关窗后要触发一次自动粘贴")
        finally:
            popup_mod._restore_focus_and_paste = original_restore

        self.assertEqual(pasted, [0xABCD])
        self.assertTrue(win.hidden)
        self.assertFalse(popup._pending_paste, "粘贴标记用完即清，避免二次粘贴")

    def test_hide_without_copy_does_not_paste(self):
        popup = make_popup("clipboard")
        win = FakeWin()
        popup._win = win
        popup._prev_hwnd = 0xABCD

        import vigil.desktop.feature_windows as popup_mod
        original = popup_mod._restore_focus_and_paste
        called = []

        def fake_restore(hwnd):
            called.append(hwnd)
            return True

        popup_mod._restore_focus_and_paste = fake_restore
        try:
            self.assertTrue(popup.hide())
            threading.Event().wait(0.05)
        finally:
            popup_mod._restore_focus_and_paste = original

        self.assertEqual(called, [], "Esc/直接关窗且没复制过，不该自动粘贴")

    def test_copy_clipboard_item_marks_popup(self):
        class Storage:
            path = os.path.join(os.path.dirname(__file__), "vigil.db")

            def get_clipboard_item(self, cid):
                return {"id": cid, "kind": "text", "content": "hi", "file": "",
                        "pinned": False, "created_at": 0}

            def touch_clipboard_item(self, cid):
                return 1

        api_cls = _make_js_api_class(Storage())
        popup = make_popup("clipboard")
        api_cls.popups = {"clipboard": popup}

        # write_to_clipboard 在无剪贴板环境会失败；打桩保证走成功分支
        import vigil.clipboard as clip_mod
        original_write = clip_mod.write_to_clipboard
        clip_mod.write_to_clipboard = lambda item, data_dir: True
        try:
            api = api_cls()
            r = api.copy_clipboard_item(7)
        finally:
            clip_mod.write_to_clipboard = original_write

        self.assertTrue(r["ok"])
        self.assertTrue(popup._pending_paste, "复制成功必须打上关窗粘贴标记")

    def test_destroy_clears_pending(self):
        popup = make_popup("clipboard")
        win = FakeWin()
        popup._win = win
        popup.mark_copied()
        popup.destroy()
        self.assertFalse(popup._pending_paste)


if __name__ == "__main__":
    unittest.main()
