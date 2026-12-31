"""主窗无边框自定义标题栏：品牌写回 + 边缘缩放 + 前端接线契约。

背景：2026-11 参考「灵动岛」把原生标题栏换成页面顶栏（图标 + 日迹 Daymark +
最小化/最大化/关闭）。无边框后原生标题没了，但 native.Text 仍是任务栏/Alt+Tab
的窗口名，所以 set_caption_title 仍要写；边缘缩放靠 WM_NCHITTEST 子类
（FormBorderStyle.None 没有原生缩放边）。
"""
import inspect
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import desktop
from vigil.desktop import win32 as desktop_win32
from vigil.desktop.win32 import (
    HTBOTTOM,
    HTBOTTOMRIGHT,
    HTCLIENT,
    HTRIGHT,
    HTLEFT,
    HTTOP,
    HTTOPLEFT,
    set_caption_title,
    _nchittest_hit,
    _maximized_workarea_bounds,
)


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


class NCHitTestPureTest(unittest.TestCase):
    """WM_NCHITTEST 边缘判定是纯函数；真窗口装钩子另由真机启动验证。"""

    RECT = (100, 100, 500, 400)  # left, top, right, bottom
    BORDER = 6

    def test_edges_and_corners(self):
        r, b = self.RECT[2], self.RECT[3]
        self.assertEqual(_nchittest_hit(100, 200, self.RECT, self.BORDER), HTLEFT)
        self.assertEqual(_nchittest_hit(r, 200, self.RECT, self.BORDER), HTRIGHT)
        self.assertEqual(_nchittest_hit(300, 100, self.RECT, self.BORDER), HTTOP)
        self.assertEqual(_nchittest_hit(300, b, self.RECT, self.BORDER), HTBOTTOM)
        self.assertEqual(_nchittest_hit(100, 100, self.RECT, self.BORDER), HTTOPLEFT)
        self.assertEqual(_nchittest_hit(r, b, self.RECT, self.BORDER), HTBOTTOMRIGHT)

    def test_interior_and_maximized_are_client(self):
        self.assertEqual(_nchittest_hit(300, 250, self.RECT, self.BORDER), HTCLIENT)
        # 最大化即使贴边也不缩放（与系统标题栏一致）
        self.assertEqual(_nchittest_hit(100, 200, self.RECT, self.BORDER,
                                        maximized=True), HTCLIENT)

    def test_maximized_bounds_leave_taskbar_visible_on_any_monitor(self):
        # 工作区坐标相对显示器原点设置，兼容任务栏位于顶部和左侧副屏。
        self.assertEqual(
            _maximized_workarea_bounds(
                (-1920, 0, 0, 1080), (-1920, 0, 0, 1040)),
            ((0, 0), (1920, 1040)),
        )
        self.assertEqual(
            _maximized_workarea_bounds(
                (0, -1080, 1920, 0), (0, -1040, 1920, 0)),
            ((0, 40), (1920, 1040)),
        )

    def test_fnpointer_cast_uses_void_p_not_ssize(self):
        """回归：cast 第二参 c_ssize_t 会 TypeError（2026-11-26 真机日志）。"""
        import ctypes

        @ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_void_p)
        def _cb(_h):
            return 0

        ptr = ctypes.cast(_cb, ctypes.c_void_p)  # 必须能 cast，不抛
        self.assertIsNotNone(ptr)

    def test_resize_hook_does_not_mutate_shared_user32_argtypes(self):
        """回归：install_frameless_resize 不许改 windll.user32 全局 argtypes。

        2026-11-26 真机：给共享 GetWindowRect 设 POINTER(wintypes.RECT) 后，
        _poll 里自定义 RECT + byref 被类型检查打回
        （ArgumentError: expected LP_RECT instance…），剪贴板小窗呼出线程崩。
        钩子必须用私有 WinDLL 绑定。
        """
        src = Path(desktop_win32.__file__).read_text(encoding="utf-8")
        fn = src.split("def install_frameless_resize", 1)[1].split("\ndef ", 1)[0]
        self.assertNotIn("ctypes.windll.user32", fn,
                         "缩放钩子应使用私有 WinDLL，别碰共享 windll.user32")
        self.assertIn('ctypes.WinDLL("user32"', fn,
                      "缩放钩子应通过私有 WinDLL 绑定 user32")

    def test_resize_hook_restores_thick_frame_and_workarea_maximize(self):
        """无头环境无法验证 Win32 窗口样式；锁定缩放样式与工作区消息接线。"""
        src = Path(desktop_win32.__file__).read_text(encoding="utf-8")
        fn = src.split("def install_frameless_resize", 1)[1].split("\ndef ", 1)[0]
        style_fn = src.split("def _enable_frameless_resize_style", 1)[1] \
            .split("\ndef ", 1)[0]
        self.assertIn("thick_frame = 0x00040000", style_fn)
        self.assertIn("style | thick_frame", style_fn)
        self.assertIn("WM_GETMINMAXINFO", fn)
        self.assertIn("_apply_maximized_workarea(user32, h, lparam)", fn)

    @unittest.skipUnless(os.name == "nt", "requires Windows ctypes")
    def test_failed_resize_hook_does_not_retain_callback(self):
        import ctypes
        from unittest.mock import Mock, patch

        user32 = Mock()
        user32.GetWindowLongPtrW.side_effect = lambda hwnd, index: (
            0x00040000 if index == -16 else 12345)
        user32.SetWindowLongPtrW.return_value = None
        with patch.object(ctypes, "WinDLL", return_value=user32), \
                patch.object(desktop_win32, "_resize_procs", {}), \
                patch.object(desktop_win32, "_resize_cbs", {}), \
                self.assertLogs("vigil.desktop", "WARNING"):
            for hwnd in range(1000, 1005):
                self.assertFalse(desktop_win32.install_frameless_resize(hwnd))
            self.assertEqual(desktop_win32._resize_procs, {})
            self.assertEqual(desktop_win32._resize_cbs, {})


class MainWindowCaptionContractTest(unittest.TestCase):
    """主窗创建与标题栏接线（无头建不了真窗，锁源码契约）。

    - 创建时标题空串（防启动闪默认标题），loaded/shown 写回品牌；
    - frameless=True + easy_drag=False（拖动交给页面 jsapi，easy_drag 会整窗变拖区）；
    - shown 后装一次边缘缩放 install_frameless_resize；
    - jsapi 注入 main_win_holder，供标题栏 min/max/close/move。
    """

    def test_main_window_shows_brand_caption(self):
        src = inspect.getsource(desktop)
        self.assertIn('win_url = f"{url}/#/ssh" if external_ssh_req else url', src)
        self.assertIn('wv.create_window("", win_url', src)
        self.assertIn("win.events.loaded += _apply_caption_brand", src)
        self.assertIn("win.events.shown += _apply_caption_brand", src)
        self.assertIn("set_caption_title(win)", src)
        self.assertIn('_daymark_icon_path(("vigil.ico",))', src)
        self.assertIn('storage_path=store, icon=icon_path', src)
        self.assertIn('wv.start(gui=None, icon=icon_path)', src)

    def test_main_window_uses_native_title_bar(self):
        # 2026-12 改回原生标题栏：自定义无边框与 DPI 缩放根本冲突（pywebview
        # 的 WinForms 层管窗口，修不稳）。原生让 Windows 全权处理 DPI/贴靠/缩放。
        src = inspect.getsource(desktop)
        self.assertNotIn("frameless=True", src)
        self.assertNotIn("install_frameless_resize", src)
        self.assertIn("_JsApi.main_win_holder = win_holder", src)
        self.assertIn("set_caption_title(win)", src)


class TitleBarFrontendContractTest(unittest.TestCase):
    """前端标题栏：2026-12 起主窗用原生标题栏，TitleBar 组件不再挂载。

    组件文件保留（未删），但 App.jsx 不得再引入——契约钉住这一点，
    防止后续误加回去导致 DPI/贴靠问题复发。
    """

    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parent.parent
        cls.app = (root / "frontend" / "src" / "App.jsx").read_text(encoding="utf-8")

    def test_app_shell_has_no_titlebar(self):
        self.assertNotIn("<TitleBar", self.app)
        self.assertNotIn("TitleBar", self.app)
        self.assertIn('className="app-body"', self.app)


if __name__ == "__main__":
    unittest.main()
