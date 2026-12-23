"""截图交互偏好与几何约束辅助的单测。"""
import math
import os
import tempfile
import unittest

from vigil.tools import snip_annot, snip_prefs


class SnipPrefsTest(unittest.TestCase):
    def test_prefs_roundtrip_and_corrupt_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "snip_prefs.json")
            self.assertEqual(snip_prefs.load_prefs(p), {})
            ok = snip_prefs.save_prefs(
                {"rect": "#ff0000", "bad": "nothex"},
                {"rect": 4, "bad": 999},
                24,
                path=p,
            )
            self.assertTrue(ok)
            loaded = snip_prefs.load_prefs(p)
            self.assertEqual(loaded["colors"], {"rect": "#ff0000"})
            self.assertEqual(loaded["strokes"], {"rect": 4})
            self.assertEqual(loaded["text_size"], 24)
            # 损坏 JSON 安全回退空字典
            with open(p, "w", encoding="utf-8") as f:
                f.write("{broken")
            self.assertEqual(snip_prefs.load_prefs(p), {})

    def test_constrain_shape_point_square_and_45deg(self):
        # 未按 Shift 原样返回
        self.assertEqual(snip_prefs.constrain_shape_point("rect", 10, 10, 60, 30, False), (60, 30))
        # 正方形锁边
        self.assertEqual(snip_prefs.constrain_shape_point("rect", 10, 10, 60, 30, True), (60, 60))
        self.assertEqual(snip_prefs.constrain_shape_point("ellipse", 10, 10, -20, 40, True), (-20, 40))
        # 箭头 45° 对齐
        ax, ay = snip_prefs.constrain_shape_point("arrow", 0, 0, 100, 10, True)
        self.assertEqual((ax, ay), (100, 0))
        ax2, ay2 = snip_prefs.constrain_shape_point("measure", 0, 0, 100, 80, True)
        self.assertEqual(ax2, ay2)
        self.assertAlmostEqual(math.hypot(ax2, ay2), math.hypot(100, 80), delta=2)

    def test_nudge_selection_clamps_to_screen(self):
        sel = {"x": 5, "y": 5, "w": 100, "h": 80}
        res = snip_prefs.nudge_selection(sel, -10, 2, 500, 400)
        self.assertIsNotNone(res)
        ns, rdx, rdy = res
        self.assertEqual((ns["x"], ns["y"]), (0, 7))
        self.assertEqual((rdx, rdy), (-5, 2))
        self.assertIsNone(snip_prefs.nudge_selection(ns, -5, 0, 500, 400))

    def test_step_pin_alpha_bounds(self):
        self.assertEqual(snip_prefs.step_pin_alpha(1.0, 2), 1.0)
        self.assertEqual(snip_prefs.step_pin_alpha(0.3, -5), snip_prefs.PIN_ALPHA_MIN)
        self.assertEqual(snip_prefs.step_pin_alpha(0.8, -1), 0.72)

    def test_multiline_text_bbox(self):
        single = snip_annot.annot_bbox({"type": "text", "x": 10, "y": 20, "text": "hello", "size": 16})
        multi = snip_annot.annot_bbox({"type": "text", "x": 10, "y": 20, "text": "hi\nhello world", "size": 16})
        self.assertGreater(multi[3] - multi[1], single[3] - single[1])
        self.assertGreater(multi[2] - multi[0], single[2] - single[0])

    def test_pin_menu_render_and_hit_test(self):
        from vigil.tools import snip_pin_menu as pm
        img, hits = pm.render_menu(alpha=0.70, hover="copy", scale=1.0, key_bg=True)
        self.assertEqual(img.mode, "RGB")
        self.assertGreater(img.width, 180)
        self.assertGreater(img.height, 180)
        copy_item = next(h for h in hits if h.get("act") == "copy")
        self.assertEqual(pm.hit_test(hits, copy_item["x"] + 10, copy_item["y"] + 10), "copy")
        alpha_item = next(h for h in hits if h.get("act") == "alpha:0.70")
        self.assertEqual(pm.hit_test(hits, alpha_item["x"] + 5, alpha_item["y"] + 5), "alpha:0.70")
        # 避边翻转
        x, y = pm.menu_position(1900, 1020, 228, 220, 1920, 1040)
        self.assertLessEqual(x + 228, 1920)
        self.assertLessEqual(y + 220, 1040)

    def test_pin_cursor_zoom_anchors_mouse_and_supports_secondary_monitor(self):
        # 指针指在左上角 20% / 30% 处：放大后该像素依然钉在 (120, 130)
        box = (100, 100, 100, 100)
        anchor = (120, 130, 0.2, 0.3)
        nx, ny, nw, nh = snip_prefs.pin_cursor_zoom_box(box, (200, 200), anchor, (0, 0, 1920, 1080))
        self.assertEqual((nx, ny, nw, nh), (80, 70, 200, 200))
        self.assertAlmostEqual((120 - nx) / nw, 0.2)
        self.assertAlmostEqual((130 - ny) / nh, 0.3)

        # 负坐标副屏（x=-1920）：缩放绝不被拽回主屏 x>=0
        sbox = (-1500, 100, 400, 300)
        sanchor = (-1300, 250, 0.5, 0.5)
        sx, sy, sw, sh = snip_prefs.pin_cursor_zoom_box(sbox, (800, 600), sanchor, (-1920, 0, 3840, 1080))
        self.assertEqual(sx, -1700)
        self.assertLess(sx, 0)

    def test_pin_opener_and_closer_hooks(self):
        import io
        from unittest.mock import patch
        from PIL import Image
        from vigil.tools import ocr_tools

        buf = io.BytesIO()
        Image.new("RGB", (64, 48), "white").save(buf, format="PNG")
        png = buf.getvalue()

        called = {}

        def fake_opener(data, orig, title, copied):
            called["size"] = orig.size
            called["title"] = title
            return {"ok": True, "w": orig.width, "h": orig.height, "clipboard": copied, "engine": "webview2"}

        def fake_closer():
            called["closed"] = True
            return 2

        with patch.object(ocr_tools, "_pin_opener", fake_opener), \
                patch.object(ocr_tools, "_pin_closer", fake_closer), \
                patch.object(ocr_tools, "pin_copy_to_clipboard", return_value=True):
            res = ocr_tools.pin_image(png, title="测试")
            self.assertEqual(res["engine"], "webview2")
            self.assertEqual(called["size"], (64, 48))
            closed = ocr_tools.close_all_pins()
            self.assertTrue(called.get("closed"))
            self.assertEqual(closed["closed"], 2)


class PinWindowLifetimeTest(unittest.TestCase):
    def test_handle_timeout_closes_hidden_pin_and_discards_image(self):
        import sys
        from types import SimpleNamespace
        from unittest.mock import MagicMock, Mock, patch

        from vigil.desktop import pin_window

        closed = MagicMock()
        closed.__iadd__.return_value = closed
        closed.is_set.return_value = False
        win = Mock()
        win.events.closed = closed
        win.destroy.side_effect = lambda: closed.__iadd__.call_args.args[0]()
        webview = SimpleNamespace(guilib=True, create_window=Mock(return_value=win))
        with patch.dict(sys.modules, {"webview": webview}), \
                patch.object(pin_window, "_pins", []), \
                patch.object(pin_window, "PIN_HANDLE_WAIT_SEC", 0), \
                patch.object(pin_window.threading, "Thread") as worker, \
                self.assertLogs("vigil.desktop.pin_window", "WARNING"):
            opener = pin_window.open_pin_window("http://127.0.0.1")
            opener(b"image", SimpleNamespace(width=80, height=80))
            api = webview.create_window.call_args.kwargs["js_api"]
            worker.call_args.kwargs["target"]()
            self.assertEqual(pin_window._pins, [])
        win.destroy.assert_called_once_with()
        self.assertEqual(api._image_snapshot(), (None, b""))
        self.assertEqual(api.get_meta()["dataUrl"], "")


if __name__ == "__main__":
    unittest.main()
