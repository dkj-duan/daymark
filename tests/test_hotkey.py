"""热键格式解析：组合键 / 单键 / 双击修饰键（double-ctrl 等）。"""
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.hotkey import (
    _parse_combo, is_double_combo, double_tap_vks, valid_combo,
    FEATURES, FEATURE_MAIN, FEATURE_QUICK, FEATURE_CLIPBOARD, FEATURE_TODO,
    FEATURE_SSH,
    HotkeyListener,
)


class ParseComboTest(unittest.TestCase):
    def test_regular(self):
        mods, vk = _parse_combo("ctrl+alt+d")
        self.assertEqual(vk, ord("D"))
        self.assertNotEqual(mods, 0)
        self.assertEqual(_parse_combo("f9")[1], 0x6F + 9)
        self.assertEqual(_parse_combo("a")[1], ord("A"))

    def test_invalid(self):
        for bad in ("", "ctrl", "xyz", "f25", "double-ctrl"):
            self.assertEqual(_parse_combo(bad), (0, 0), bad)


class DoubleComboTest(unittest.TestCase):
    def test_is_double(self):
        for c in ("double-ctrl", "double-alt", "double-shift",
                  "double-win", "double_control", "DOUBLE-WIN"):
            self.assertTrue(is_double_combo(c), c)

    def test_not_double(self):
        for c in ("ctrl+alt+v", "double", "double-v", "double-ctrlx", "ddouble-ctrl", ""):
            self.assertFalse(is_double_combo(c), c)

    def test_vks_cover_left_right(self):
        vks = double_tap_vks("double-ctrl")
        self.assertIn(0xA2, vks)   # VK_LCONTROL
        self.assertIn(0xA3, vks)   # VK_RCONTROL
        self.assertEqual(double_tap_vks("double-v"), ())
        self.assertEqual(double_tap_vks("ctrl+alt+v"), ())


class ValidComboTest(unittest.TestCase):
    def test_valid(self):
        for c in ("ctrl+alt+d", "ctrl+alt+v", "f9", "a", "double-ctrl",
                  "double-alt", "double-shift", "double-win", "double_control"):
            self.assertTrue(valid_combo(c), c)

    def test_invalid(self):
        for c in ("", "xyz", "double", "double-v", "double-abc", "ctrl"):
            self.assertFalse(valid_combo(c), c)


class FeatureRegistryTest(unittest.TestCase):
    """功能热键定义：主面板 + 三个小窗 + 命令面板 + 截图/录制，默认热键彼此独立。"""

    def test_features_distinct_hotkeys(self):
        from vigil.hotkey import FEATURE_PALETTE, FEATURE_PEEK, FEATURE_RECORD, FEATURE_SEARCH
        self.assertEqual(len(FEATURES), 11)
        combos = {f.default_hotkey for f in FEATURES}
        self.assertEqual(combos, {
            "ctrl+alt+h", "ctrl+alt+d", "ctrl+alt+v", "ctrl+alt+t", "ctrl+k",
            "ctrl+shift+s", "ctrl+alt+r", "ctrl+alt+s", "ctrl+alt+i", "ctrl+alt+f",
            "space",
        })
        self.assertIs(FEATURES[0], FEATURE_MAIN)
        self.assertTrue(FEATURE_MAIN.is_main_panel)
        self.assertIsNone(FEATURE_MAIN.path)
        self.assertIs(FEATURES[1], FEATURE_QUICK)
        self.assertIs(FEATURES[2], FEATURE_CLIPBOARD)
        self.assertIs(FEATURES[3], FEATURE_TODO)
        self.assertIs(FEATURES[4], FEATURE_PALETTE)
        self.assertEqual(FEATURE_PALETTE.default_hotkey, "ctrl+k")
        self.assertIs(FEATURES[7], FEATURE_SSH)
        self.assertEqual(FEATURE_SSH.default_hotkey, "ctrl+alt+s")
        self.assertEqual(FEATURE_SSH.path, "/ssh-quick")
        self.assertIs(FEATURES[6], FEATURE_RECORD)
        self.assertEqual(FEATURE_RECORD.default_hotkey, "ctrl+alt+r")
        self.assertIsNone(FEATURE_RECORD.path)
        self.assertIs(FEATURES[9], FEATURE_SEARCH)
        self.assertEqual(FEATURE_SEARCH.path, "/search-quick")
        self.assertTrue(FEATURE_PALETTE.is_main_panel)  # 走主窗口 + 前端事件
        self.assertIs(FEATURES[10], FEATURE_PEEK)
        self.assertEqual(FEATURE_PEEK.path, "/preview?v=2")   # ?v 破 WebView2 缓存
        self.assertEqual(FEATURE_PEEK.default_hotkey, "space")
        paths = {f.path for f in FEATURES if not f.is_main_panel}
        self.assertEqual(paths, {"/quick", "/clipboard", "/todo-quick", "/ssh-quick",
                                 "/ip-quick", "/search-quick", "/preview?v=2"})

    def test_fire_without_popup_is_noop(self):
        class DummyStorage:
            def get_setting(self, key, default=None):
                return {"hotkey_enabled": False, "hotkey": "ctrl+alt+h"}

        listener = HotkeyListener(DummyStorage(), popup=None, feature=FEATURE_MAIN)
        listener.popup = None
        listener._fire()  # 不应抛异常
        self.assertEqual(listener.label, "主面板")


@unittest.skipIf(os.name != "nt", "仅 Windows")
class DoubleTapHookTest(unittest.TestCase):
    """双击钩子线程：注册/注销真实低级键盘钩子（不模拟按键）。"""

    def test_hook_lifecycle(self):
        from vigil.hotkey import _WinDoubleTapThread
        fired = []
        t = _WinDoubleTapThread("double-ctrl", lambda: fired.append(1))
        self.assertTrue(t.ok)
        self.assertTrue(t.start())
        t.stop()

    def test_invalid_combo_refuses_start(self):
        from vigil.hotkey import _WinDoubleTapThread
        t = _WinDoubleTapThread("double-v", lambda: None)
        self.assertFalse(t.ok)
        self.assertFalse(t.start())

    @staticmethod
    def _feed(t, keydown, vk, time_ms):
        """直接驱动状态机（不经过系统钩子）。"""

        class KB:
            pass

        kb = KB()
        kb.vkCode, kb.time = vk, time_ms
        w_param = t.WM_KEYDOWN if keydown else t.WM_KEYUP
        t._observe(w_param, kb)

    def test_state_machine(self):
        from vigil.hotkey import _WinDoubleTapThread
        fired = []
        t = _WinDoubleTapThread("double-ctrl", lambda: fired.append(1), window_ms=500)
        ctrl = 0xA2
        other = 0x41  # 字母 A

        # 标准双击：按下-松开-500ms 内再按下
        self._feed(t, True, ctrl, 1000)
        self._feed(t, False, ctrl, 1120)
        self._feed(t, True, ctrl, 1300)
        self.assertEqual(fired, [1])
        self.assertIsNone(t._state)

        # 超时：第二次按下太慢
        self._feed(t, True, ctrl, 5000)
        self._feed(t, False, ctrl, 5100)
        self._feed(t, True, ctrl, 5700)
        self.assertEqual(fired, [1])

        # 中间按了别的键：重置
        self._feed(t, True, ctrl, 9000)
        self._feed(t, False, ctrl, 9100)
        self._feed(t, True, other, 9200)
        self._feed(t, False, other, 9250)
        self._feed(t, True, ctrl, 9350)
        self.assertEqual(fired, [1])

        # 没松开就再按（长按连发）：不触发
        self._feed(t, True, ctrl, 20000)
        self._feed(t, True, ctrl, 20100)  # 键盘连发，无 keyup
        self._feed(t, True, ctrl, 20200)
        self.assertEqual(fired, [1])

        # 右 Ctrl（0xA3）同样算数
        self._feed(t, True, 0xA3, 30000)
        self._feed(t, False, 0xA3, 30100)
        self._feed(t, True, 0xA3, 30200)
        self.assertEqual(fired, [1, 1])

        # Shift 双击不触发（钩子只认录制的那一个修饰键），且会重置状态
        self._feed(t, True, 0xA0, 40000)
        self._feed(t, False, 0xA0, 40100)
        self._feed(t, True, 0xA0, 40200)
        self.assertEqual(fired, [1, 1])

    def test_injected_keys_do_not_trigger(self):
        """合成按键不算用户手势：抢前台的 Alt 点按 + 回粘的 Ctrl+V 都是注入的，
        不排除的话两次自身注入就会凑成「双击修饰键」把剪贴板/待办小窗自己弹出来。
        """
        from vigil.hotkey import _WinDoubleTapThread

        class KB:
            pass

        fired = []
        t = _WinDoubleTapThread("double-alt", lambda: fired.append(1), window_ms=500)
        alt = 0xA4
        injected = 0x10  # LLKHF_INJECTED
        # 两次「注入的」Alt 按下-松开-按下，本该凑成双击，但必须被忽略
        for time_ms in (1000, 1100, 1200):
            kb = KB()
            kb.vkCode = alt
            kb.time = time_ms
            kb.flags = injected
            t._observe(t.WM_KEYDOWN if time_ms in (1000, 1200) else t.WM_KEYUP, kb)
        self.assertEqual(fired, [], "注入事件不能触发双击热键")


class DoubleTapWindowTest(unittest.TestCase):
    """双击窗口＝300ms：从第一次按下算到第二次按下，超时那两下单击绝不呼出。

    真实反馈：「两次单击很长时间了，还能呼出小窗」——旧窗口 500ms 对手感太长。
    """

    def test_default_window_is_300ms(self):
        from vigil.hotkey import DOUBLE_TAP_WINDOW_MS
        self.assertEqual(DOUBLE_TAP_WINDOW_MS, 300)

    @staticmethod
    def _fires(gap_ms, window_ms=None):
        from vigil.hotkey import _WinDoubleTapThread

        class KB:
            pass

        fired = []
        kwargs = {} if window_ms is None else {"window_ms": window_ms}
        t = _WinDoubleTapThread("double-ctrl", lambda: fired.append(1), **kwargs)
        t._on_fire = lambda: fired.append(1)      # 同步化，避免线程竞态
        ctrl = 0xA2
        seq = [(True, 1000), (False, 1010), (True, 1000 + gap_ms), (False, 1010 + gap_ms)]
        for keydown, tm in seq:
            kb = KB()
            kb.vkCode, kb.time, kb.flags = ctrl, tm, 0
            t._observe(t.WM_KEYDOWN if keydown else t.WM_KEYUP, kb)
        return bool(fired)

    def test_boundary_300_fires_301_does_not(self):
        self.assertTrue(self._fires(300), "恰好 300ms 内的两下应触发")
        self.assertFalse(self._fires(301), "超过 300ms 就不能再触发")

    def test_long_gap_never_fires(self):
        for gap in (500, 800, 5000, 60000):
            self.assertFalse(self._fires(gap), f"{gap}ms 的两下单击不该呼出小窗")

    def test_short_gap_fires(self):
        for gap in (80, 150, 250):
            self.assertTrue(self._fires(gap), f"{gap}ms 的连击应触发")

    def test_wrapped_timestamp_does_not_fire(self):
        """kb.time 是 32 位系统毫秒计数（约 49.7 天回绕），差值可能为负；
        负数必须当无效，否则回绕那一下会被当成「刚刚双击」误触发。"""
        from vigil.hotkey import _WinDoubleTapThread

        class KB:
            pass

        fired = []
        t = _WinDoubleTapThread("double-ctrl", lambda: None)
        t._on_fire = lambda: fired.append(1)
        wrap = 2 ** 32
        near = wrap - 200
        seq = [(True, near), (False, near + 50), (True, 300), (False, 350)]
        for keydown, tm in seq:
            kb = KB()
            kb.vkCode, kb.time, kb.flags = 0xA2, tm, 0
            t._observe(t.WM_KEYDOWN if keydown else t.WM_KEYUP, kb)
        self.assertEqual(fired, [], "时间戳回绕不得触发双击")

    def test_frontend_recorder_window_matches_runtime(self):
        """录入端的双击窗口必须与运行时一致。

        契约测试（文本）：前端 HotkeyInput.jsx 的 DOUBLE_WINDOW_MS 若与后端
        DOUBLE_TAP_WINDOW_MS 漂移，就会出现「用慢双击录出 double-ctrl，
        运行时却按不出来」——录了等于没录。
        """
        import re
        from vigil.hotkey import DOUBLE_TAP_WINDOW_MS

        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "frontend", "src", "components", "HotkeyInput.jsx")
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        m = re.search(r"const\s+DOUBLE_WINDOW_MS\s*=\s*(\d+)", src)
        self.assertIsNotNone(m, "HotkeyInput.jsx 里找不到 DOUBLE_WINDOW_MS")
        self.assertEqual(int(m.group(1)), DOUBLE_TAP_WINDOW_MS,
                         "前端录入窗口与后端运行时窗口必须一致")


class SyntheticInputGuardTest(unittest.TestCase):
    """程序自身注入按键后，紧跟其后的热键触发要当噪声丢掉。"""

    def setUp(self):
        from vigil.desktop import win32 as dw
        self.dw = dw
        self._saved = dw._synthetic_at
        dw._synthetic_at = 0.0

    def tearDown(self):
        self.dw._synthetic_at = self._saved

    def test_idle_is_not_recent(self):
        self.assertFalse(self.dw.synthetic_input_recently())
        self.assertEqual(self.dw.synthetic_input_age_ms(), float("inf"))

    def test_just_injected_is_recent(self):
        self.dw.note_synthetic_input()
        self.assertTrue(self.dw.synthetic_input_recently())
        self.assertLess(self.dw.synthetic_input_age_ms(), 350.0)

    def test_old_injection_is_not_recent(self):
        self.dw.note_synthetic_input()
        self.dw._synthetic_at -= 10.0          # 10 秒前
        self.assertFalse(self.dw.synthetic_input_recently())

    def test_fire_skips_when_synthetic_input_is_close(self):
        """_fire 在自身注入近旁必须直接返回，不呼出窗口。"""
        from vigil.hotkey import HotkeyListener

        shown = []
        popup = type("P", (), {"show": lambda self: shown.append(1)})()
        listener = HotkeyListener(types.SimpleNamespace(), popup=popup,
                                  config_fn=lambda s: (True, "ctrl+alt+s"))
        listener._combo = "ctrl+alt+s"
        self.dw.note_synthetic_input()
        listener._fire()
        self.assertEqual(shown, [], "自身注入近旁的热键触发必须被丢弃")
        listener._fire()  # 仍然在窗口内
        self.assertEqual(shown, [])
        self.dw._synthetic_at = 0.0        # 恢复正常
        listener._fire()
        self.assertEqual(shown, [1], "正常热键必须照旧呼出")


if __name__ == "__main__":
    unittest.main()
