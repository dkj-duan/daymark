"""开机自启动注册表读写测试（仅 Windows，用临时键值名避免污染真实配置）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import autostart

TEST_VALUE = "VigilTestAutoStart"


@unittest.skipIf(os.name != "nt", "仅 Windows")
class AutostartTest(unittest.TestCase):
    def tearDown(self):
        autostart.set_enabled(False, value_name=TEST_VALUE)

    def test_set_and_clear(self):
        self.assertTrue(autostart.set_enabled(True, value_name=TEST_VALUE))
        self.assertTrue(autostart.is_enabled(TEST_VALUE))

        self.assertTrue(autostart.set_enabled(False, value_name=TEST_VALUE))
        self.assertFalse(autostart.is_enabled(TEST_VALUE))

    def test_command_format(self):
        cmd = autostart._command()
        # 开机自启默认打开主窗口，不带 --tray
        self.assertNotIn("--tray", cmd)
        if not getattr(sys, "frozen", False):
            self.assertIn("--desktop", cmd)
        self.assertTrue(cmd.startswith('"'))

    def test_unsupported_platform_disabled(self):
        if autostart.supported():
            self.skipTest("Windows 平台")
        self.assertFalse(autostart.set_enabled(True, value_name=TEST_VALUE))


if __name__ == "__main__":
    unittest.main()
