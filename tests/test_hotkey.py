"""热键格式解析：组合键 / 单键 / 双击修饰键（double-ctrl 等）。"""
import os
import sys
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
        from vigil.hotkey import FEATURE_PALETTE, FEATURE_RECORD
        self.assertEqual(len(FEATURES), 8)
        combos = {f.default_hotkey for f in FEATURES}
        self.assertEqual(combos, {
            "ctrl+alt+h", "ctrl+alt+d", "ctrl+alt+v", "ctrl+alt+t", "ctrl+k",
            "ctrl+shift+s", "ctrl+alt+r", "ctrl+alt+s",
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
        self.assertTrue(FEATURE_PALETTE.is_main_panel)  # 走主窗口 + 前端事件
        paths = {f.path for f in FEATURES if not f.is_main_panel}
        self.assertEqual(paths, {"/quick", "/clipboard", "/todo-quick", "/ssh-quick"})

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


if __name__ == "__main__":
    unittest.main()
