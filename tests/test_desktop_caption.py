"""主窗口标题栏去品牌：原生标题文字/图标在 WinForms 层摘掉，只留系统按钮。"""
import inspect
import os
import sys
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import desktop
from vigil.desktop.win32 import hide_caption_brand


class _Native:
    def __init__(self):
        self.ShowIcon = True
        self.Text = "日迹 Daymark"
        self.InvokeRequired = False


class HideCaptionBrandTest(unittest.TestCase):
    def test_clears_caption_icon_and_text(self):
        native = _Native()
        self.assertTrue(hide_caption_brand(SimpleNamespace(native=native)))
        self.assertFalse(native.ShowIcon)
        self.assertEqual(native.Text, "")

    def test_missing_native_is_safe(self):
        self.assertFalse(hide_caption_brand(SimpleNamespace(native=None)))

    def test_winforms_error_is_logged_not_raised(self):
        class Boom(_Native):
            def __init__(self):
                self.Text = "日迹 Daymark"
                self.InvokeRequired = False

            @property
            def ShowIcon(self):
                return True

            @ShowIcon.setter
            def ShowIcon(self, value):
                raise RuntimeError("boom")

        with self.assertLogs("vigil.desktop", "WARNING") as logs:
            self.assertFalse(hide_caption_brand(SimpleNamespace(native=Boom())))
        self.assertTrue(any("标题栏品牌" in line for line in logs.output))


class MainWindowCaptionContractTest(unittest.TestCase):
    """主窗标题栏由 WinForms 原生绘制，无头测试建不了真窗；这里锁接线本身。

    创建时标题必须为空串（否则启动会闪一下品牌名），并在 loaded/shown
    两个事件上调用 hide_caption_brand 摘掉图标（含 hidden 启动的首显）。
    """

    def test_main_window_created_without_caption_brand(self):
        src = inspect.getsource(desktop)
        self.assertIn('wv.create_window("", url', src)
        self.assertIn("win.events.loaded += _strip_caption_brand", src)
        self.assertIn("win.events.shown += _strip_caption_brand", src)
        self.assertIn("hide_caption_brand(win)", src)
