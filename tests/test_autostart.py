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

    def test_default_name_and_legacy_migration(self):
        from unittest import mock

        store = {autostart._LEGACY_VALUE_NAME: '"C:\\App\\Vigil.exe"'}

        class FakeKey:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        fake_winreg = mock.Mock()
        fake_winreg.HKEY_CURRENT_USER = object()
        fake_winreg.REG_SZ = 1
        fake_winreg.OpenKey.return_value = FakeKey()
        fake_winreg.CreateKey.return_value = FakeKey()

        def _query(key, name):
            if name not in store:
                raise FileNotFoundError(name)
            return (store[name], 1)

        def _set(key, name, reserved, typ, val):
            store[name] = val

        def _delete(key, name):
            if name not in store:
                raise FileNotFoundError(name)
            del store[name]

        fake_winreg.QueryValueEx.side_effect = _query
        fake_winreg.SetValueEx.side_effect = _set
        fake_winreg.DeleteValue.side_effect = _delete

        self.assertEqual(autostart._VALUE_NAME, "Daymark")
        with mock.patch.dict(sys.modules, {"winreg": fake_winreg}), \
             mock.patch.object(autostart, "supported", return_value=True):
            self.assertTrue(autostart.is_enabled())
            self.assertTrue(autostart.set_enabled(True))
            self.assertIn("Daymark", store)
            self.assertNotIn("Vigil", store)
            store["Vigil"] = '"C:\\App\\Vigil.exe"'
            self.assertTrue(autostart.set_enabled(False))
            self.assertNotIn("Daymark", store)
            self.assertNotIn("Vigil", store)


if __name__ == "__main__":
    unittest.main()
