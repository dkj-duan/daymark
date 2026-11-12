"""主窗口原生标题栏显示「日迹 Daymark」，同时保留系统窗口图标。"""
import inspect
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import desktop
from vigil.desktop.win32 import set_caption_title


class _Native:
    def __init__(self):
        self.ShowIcon = True
        self.Text = ""
        self.InvokeRequired = False


class CaptionTitleTest(unittest.TestCase):
    def test_sets_brand_and_keeps_icon(self):
        native = _Native()
        native.ShowIcon = False
        self.assertTrue(set_caption_title(SimpleNamespace(native=native)))
        self.assertTrue(native.ShowIcon)
        self.assertEqual(native.Text, "日迹 Daymark")

    def test_missing_native_is_safe(self):
        self.assertFalse(set_caption_title(SimpleNamespace(native=None)))

    def test_winforms_error_is_logged_not_raised(self):
        class Boom(_Native):
            def __init__(self):
                self.Text = ""
                self.InvokeRequired = False

            @property
            def ShowIcon(self):
                return True

            @ShowIcon.setter
            def ShowIcon(self, value):
                raise RuntimeError("boom")

        with self.assertLogs("vigil.desktop", "WARNING") as logs:
            self.assertFalse(set_caption_title(SimpleNamespace(native=Boom())))
        self.assertTrue(any("标题栏品牌" in line for line in logs.output))


class MainWindowCaptionContractTest(unittest.TestCase):
    """主窗标题栏由 WinForms 原生绘制，无头测试建不了真窗；这里锁接线本身。

    创建时标题必须为空串（否则启动会闪一下默认标题），并在 loaded/shown
    两个事件上调用 set_caption_title 写回「日迹 Daymark」（含 hidden 启动
    的首显）；两条启动路径都要传 ICO，避免窗口从宿主 EXE 提取错误的图标。
    """

    def test_main_window_shows_brand_caption(self):
        src = inspect.getsource(desktop)
        self.assertIn('wv.create_window("", url', src)
        self.assertIn("win.events.loaded += _apply_caption_brand", src)
        self.assertIn("win.events.shown += _apply_caption_brand", src)
        self.assertIn("set_caption_title(win)", src)
        self.assertIn('_daymark_icon_path(("vigil.ico",))', src)
        self.assertIn('storage_path=store, icon=icon_path', src)
        self.assertIn('wv.start(gui=None, icon=icon_path)', src)


if __name__ == "__main__":
    unittest.main()
