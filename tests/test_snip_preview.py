"""截图预览像素和 Tk 上传路径，使用假图片接口检查接线。"""
import importlib.util
import threading
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

from vigil.tools import ocr_tools, snip_windows
from vigil.tools.snip_preview import SelectionPreview, dim_screen

HAS_PIL = importlib.util.find_spec("PIL") is not None


@unittest.skipUnless(HAS_PIL, "需要 Pillow")
class DimScreenTest(unittest.TestCase):
    def test_matches_original_brightness_for_all_channels(self):
        from PIL import Image, ImageEnhance

        ramp = Image.frombytes("L", (256, 1), bytes(range(256)))
        for mode in ("RGB", "RGBA"):
            with self.subTest(mode=mode):
                channels = (ramp, ramp.transpose(Image.Transpose.FLIP_LEFT_RIGHT), ramp)
                source = Image.merge(mode, channels + (ramp,) if mode == "RGBA" else channels)
                expected = ImageEnhance.Brightness(source).enhance(0.45)
                self.assertEqual(dim_screen(source).tobytes(), expected.tobytes())


class SelectionPreviewTest(unittest.TestCase):
    def setUp(self):
        self.root = Mock()
        self.source = Mock(size=(3840, 2160))
        self.image_tk = Mock()
        self.tk = Mock()
        self.preview = SelectionPreview(self.root, self.source, self.tk, self.image_tk)

    def test_large_boxes_copy_original_pixels_and_reuse_same_photo(self):
        first = (0, 0, 3700, 2100)
        second = (15, 23, 3690, 2110)
        photo = self.preview.render(first)
        copied = photo.tk.call
        copied.assert_called_once_with(photo, "copy", self.image_tk.PhotoImage.return_value,
                                     "-from", *first, "-shrink", "-compositingrule", "set")
        self.assertIs(self.preview.render(second), photo)
        copied.assert_called_with(photo, "copy", self.image_tk.PhotoImage.return_value,
                                  "-from", *second, "-shrink", "-compositingrule", "set")
        self.assertIs(self.preview.render(second), photo)
        self.assertEqual(copied.call_count, 2)
        self.image_tk.PhotoImage.assert_called_once_with(self.source, master=self.root)
        self.source.crop.assert_not_called()

    def test_small_and_out_of_bounds_boxes_preserve_pillow_crop(self):
        for box in ((10, 10, 60, 60), (-8, 0, 3840, 2160), (0, 0, 0, 0)):
            with self.subTest(box=box):
                self.preview.render(box)
                self.source.crop.assert_called_with(box)
                self.image_tk.PhotoImage.assert_called_with(
                    self.source.crop.return_value, master=self.root)
        self.tk.PhotoImage.assert_not_called()

    def test_copy_failure_falls_back_and_disables_fast_path_for_session(self):
        self.tk.TclError = RuntimeError
        photo = self.tk.PhotoImage.return_value
        photo.tk.call.side_effect = RuntimeError("copy failed")
        first = (0, 0, 3700, 2100)
        second = (15, 23, 3690, 2110)
        with self.assertLogs("vigil.ocr", level="WARNING"):
            self.preview.render(first)
        self.preview.render(second)
        self.assertEqual(photo.tk.call.call_count, 1)
        self.source.crop.assert_called_with(second)


class OverlayFirstFrameTest(unittest.TestCase):
    def setUp(self):
        self.root = Mock()
        self.root.tk.call.return_value = 18
        self.root.winfo_pointerxy.return_value = (-120, 90)
        self.canvas = Mock()
        self.source = Mock(size=(1000, 800))
        self.image_tk = Mock()
        tk = Mock()
        tk.Tk.return_value = self.root
        tk.Canvas.return_value = self.canvas
        image_grab = Mock()
        image_grab.grab.return_value = self.source
        toolbar = Mock()
        toolbar.build.return_value = {"w": 500, "h": 60, "pad": 10,
                                      "image": Mock(), "buttons": []}
        toolbar.dpi_scale.return_value = 1.0
        toolbar.toolbar_position.return_value = (50, 100)

        self.win = {"hwnd": 1, "title": "Window", "x": 40, "y": 60, "w": 100, "h": 80}
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(snip_windows, "window_candidates", return_value=[self.win]))
        stack.enter_context(patch.object(ocr_tools, "_load_snip_ui", return_value=(
            tk, Mock(), Mock(), image_grab, self.image_tk, toolbar, snip_windows)))
        stack.enter_context(patch.object(ocr_tools, "_snip_is_current", return_value=True))
        stack.enter_context(patch.object(ocr_tools, "_ensure_dpi_aware"))
        stack.enter_context(patch.object(ocr_tools, "_virtual_origin", return_value=(-200, 0)))
        stack.enter_context(patch("vigil.tools.snip_preview.dim_screen"))

    def run_overlay(self, on_mainloop):
        stop = threading.Event()

        def dispatch(_flags):
            on_mainloop()
            stop.set()
            return 1

        self.root.tk.dooneevent.side_effect = dispatch
        ocr_tools.SnipTool()._snip_overlay({"stop": stop})
        self.root.tk.dooneevent.assert_called_once()

    def test_initialization_error_destroys_unmapped_root(self):
        self.image_tk.PhotoImage.side_effect = RuntimeError("no bitmap")
        session = ocr_tools._begin_snip_session()
        with self.assertLogs("vigil.ocr", level="ERROR"):
            ocr_tools.SnipTool()._run({}, None, session)
        self.root.destroy.assert_called_once()
        self.assertTrue(session["done"].is_set())

    def test_preempt_before_first_frame_without_any_tk_callbacks(self):
        # 现场旧线程既没有首帧，也没有执行过 after 看门狗。
        stop = threading.Event()
        self.root.mainloop.side_effect = AssertionError("不能依赖 Tk 回调才能退出")

        def starved(_flags):
            stop.set()
            return 0

        self.root.tk.dooneevent.side_effect = starved
        result = ocr_tools.SnipTool()._snip_overlay({"stop": stop})
        self.assertEqual(result, {"ok": False, "cancelled": True})
        self.root.deiconify.assert_not_called()
        self.root.destroy.assert_called()

    def test_cancel_exits_even_if_both_destroy_calls_fail(self):
        def tk_call(*args):
            if args[0] == "destroy":
                raise RuntimeError("injected Tcl failure")
            return 18

        def dispatch(_flags):
            self.assertEqual(self.root.tk.dooneevent.call_count, 1)
            handlers = dict(call.args for call in self.canvas.bind.call_args_list)
            handlers["<Button-3>"]()
            return 1

        self.root.destroy.side_effect = RuntimeError("injected failure")
        self.root.winfo_exists.return_value = True
        self.root.tk.call.side_effect = tk_call
        self.root.tk.dooneevent.side_effect = dispatch
        with self.assertLogs("vigil.ocr", level="WARNING"):
            result = ocr_tools.SnipTool()._snip_overlay({"stop": threading.Event()})
        self.assertEqual(result, {"ok": False, "cancelled": True})
        self.root.tk.dooneevent.assert_called_once()

    def test_window_highlight_is_prepared_after_initial_display(self):
        def on_mainloop():
            self.source.crop.assert_not_called()
            self.root.after_idle.call_args.args[0]()
            self.root.deiconify.assert_called_once()
            self.source.crop.assert_not_called()
            self.root.after_idle.call_args.args[0]()
            self.source.crop.assert_called_once_with((40, 60, 140, 140))

        self.run_overlay(on_mainloop)

    def test_click_before_highlight_still_selects_window(self):
        def on_mainloop():
            handlers = dict(call.args for call in self.canvas.bind.call_args_list)
            click = SimpleNamespace(x=80, y=90)
            handlers["<ButtonPress-1>"](click)
            handlers["<ButtonRelease-1>"](click)
            self.source.crop.assert_called_once_with((40, 60, 140, 140))

        self.run_overlay(on_mainloop)

    def test_hover_and_click_choose_the_same_content_region(self):
        self.win["children"] = [
            {"hwnd": 2, "title": "内容区", "x": 40, "y": 100, "w": 100, "h": 40}
        ]

        def on_mainloop():
            handlers = dict(call.args for call in self.canvas.bind.call_args_list)
            handlers["<Motion>"](SimpleNamespace(x=80, y=90))
            point = SimpleNamespace(x=80, y=110)
            handlers["<Motion>"](point)
            handlers["<ButtonPress-1>"](point)
            handlers["<ButtonRelease-1>"](point)
            self.assertEqual([call.args[0] for call in self.source.crop.call_args_list],
                             [(40, 60, 140, 140), (40, 100, 140, 140), (40, 100, 140, 140)])

        self.run_overlay(on_mainloop)
