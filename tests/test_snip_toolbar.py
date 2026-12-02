"""截图工具条渲染契约：布局命中盒、状态图差异与 DPI 缩放。

不真截屏、不建 Tk 窗口——只验证 PIL 纯函数。旧版工具条由 Tk 原语硬画，
图标锯齿且无法做阴影/圆角；现在统一走 snip_toolbar.build。
"""
import importlib.util
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HAS_PIL = importlib.util.find_spec("PIL") is not None
if HAS_PIL:
    from vigil.tools import snip_toolbar as T

TOOLS = ["rect", "ellipse", "arrow", "pen", "mosaic", "text"]
COLORS = ["#ffffff", "#9aa0a6", "#e5484d", "#f5b609",
          "#22c55e", "#3b82f6", "#1f2328", "#f472b6"]
ACTIONS = ["undo", "pin", "ocr", "save"]
SIZES = [("小", 14), ("中", 18), ("大", 26)]


def _build(**kw):
    return T.build(TOOLS, COLORS, ACTIONS, scale=1.0, **kw)


@unittest.skipUnless(HAS_PIL, "需要 Pillow")
class ToolbarLayoutTest(unittest.TestCase):
    def test_toolbar_avoids_small_selection_near_bottom(self):
        sel = {"x": 500, "y": 900, "w": 250, "h": 70}
        x, y = T.toolbar_position(sel, (600, 50), (1000, 1000), 8, 10)
        self.assertEqual((x, y), (150, 840))
        self.assertLessEqual(y + 50, sel["y"])

    def test_toolbar_prefers_below_and_full_screen_falls_back(self):
        self.assertEqual(T.toolbar_position(
            {"x": 400, "y": 200, "w": 300, "h": 100}, (400, 50), (1000, 800), 8, 10), (300, 310))
        self.assertEqual(T.toolbar_position(
            {"x": 0, "y": 0, "w": 1000, "h": 800}, (400, 50), (1000, 800), 8, 10), (592, 742))

    def test_buttons_cover_all_actions(self):
        tb = _build(selected_tool="rect", selected_color="#e5484d",
                    undo_enabled=False)
        acts = [b["act"] for b in tb["buttons"]]
        self.assertIn("close", acts)
        self.assertIn("done", acts)
        for act in TOOLS + ACTIONS:
            self.assertIn(act, acts)
        self.assertEqual(len([a for a in acts if a.startswith("chip:")]), 8)

    def test_text_context_adds_size_buttons(self):
        tb = T.build(TOOLS, COLORS, ACTIONS, scale=1.0, context="text",
                     text_sizes=SIZES, text_size=18)
        acts = [b["act"] for b in tb["buttons"]]
        for _label, value in SIZES:
            self.assertIn(f"size:{value}", acts)
        self.assertEqual(len([a for a in acts if a.startswith("chip:")]), 8)

    def test_width_context_adds_width_buttons(self):
        tb = T.build(TOOLS, COLORS, ACTIONS, scale=1.0, context="width",
                     text_sizes=[("2", 2), ("3", 3), ("6", 6)], text_size=3)
        acts = [b["act"] for b in tb["buttons"]]
        for _label, value in [("2", 2), ("3", 3), ("6", 6)]:
            self.assertIn(f"width:{value}", acts)
        self.assertEqual(len([a for a in acts if a.startswith("chip:")]), 8)

    def test_brush_context_hides_color_chips(self):
        tb = T.build(TOOLS, COLORS, ACTIONS, scale=1.0, context="brush",
                     text_sizes=[("16", 16), ("28", 28)], text_size=28)
        acts = [b["act"] for b in tb["buttons"]]
        self.assertIn("brush:28", acts)
        self.assertEqual(len([a for a in acts if a.startswith("chip:")]), 0)

    def test_width_and_brush_use_size_dots_not_numbers(self):
        """线宽/笔刷档位用圆点大小表达，不再画数字；文字档仍画小/中/大。"""
        labels = []
        orig = T._text_center
        T._text_center = lambda *args, **kw: labels.append(args[1])
        try:
            T.build(TOOLS, COLORS, ACTIONS, scale=1.0, context="width",
                    text_sizes=[("2", 2), ("3", 3), ("6", 6)], text_size=3)
            T.build(TOOLS, COLORS, ACTIONS, scale=1.0, context="brush",
                    text_sizes=[("16", 16), ("28", 28)], text_size=28)
            T.build(TOOLS, COLORS, ACTIONS, scale=1.0, context="text",
                    text_sizes=SIZES, text_size=18)
        finally:
            T._text_center = orig
        self.assertEqual(labels, ["小", "中", "大"])

    def test_size_dot_radius_grows_and_fits_button(self):
        widths = [T._size_dot_radius("width", v) for v in (2, 3, 4, 6)]
        brushes = [T._size_dot_radius("brush", v) for v in (16, 28, 40)]
        self.assertEqual(widths, sorted(widths))
        self.assertEqual(brushes, sorted(brushes))
        self.assertLess(widths[0], widths[-1])
        self.assertLess(brushes[0], brushes[-1])
        self.assertLessEqual(max(widths + brushes) * 2, T.SIZE_H - 4)

    def test_buttons_inside_and_not_overlapping(self):
        tb = _build()
        self.assertGreater(tb["w"], 0)
        self.assertGreater(tb["h"], T.TB_H)   # 双行：主条 + 上下文面板
        for b in tb["buttons"]:
            self.assertGreaterEqual(b["x"], 0)
            self.assertGreaterEqual(b["y"], 0)
            self.assertLessEqual(b["x"] + b["w"], tb["w"])
            self.assertLessEqual(b["y"] + b["h"], tb["h"])
        boxes = tb["buttons"]
        for i, a in enumerate(boxes):
            for b in boxes[i + 1:]:
                overlap_x = min(a["x"] + a["w"], b["x"] + b["w"]) > max(a["x"], b["x"])
                overlap_y = min(a["y"] + a["h"], b["y"] + b["h"]) > max(a["y"], b["y"])
                self.assertFalse(overlap_x and overlap_y,
                                 f"命中盒重叠：{a['act']} / {b['act']}")

    def test_image_has_shadow_margin(self):
        tb = _build()
        self.assertEqual(tb["image"].mode, "RGBA")
        self.assertEqual(tb["image"].size,
                         (tb["w"] + tb["pad"] * 2, tb["h"] + tb["pad"] * 2))

    def test_state_changes_pixels(self):
        idle = _build()
        hover = _build(hover="pin", undo_enabled=True)
        selected = _build(selected_tool="text", selected_color="#f5b609")
        self.assertNotEqual(idle["image"].tobytes(), hover["image"].tobytes())
        self.assertNotEqual(idle["image"].tobytes(), selected["image"].tobytes())

    def test_hover_reuses_background_without_leaving_highlight(self):
        def render(hover):
            return T.build(TOOLS, COLORS, ACTIONS, scale=2.0,
                           context="none", hover=hover)

        T._panel_background.cache_clear()
        self.addCleanup(T._panel_background.cache_clear)
        with patch.object(T.ImageFilter, "GaussianBlur",
                          wraps=T.ImageFilter.GaussianBlur) as blur:
            idle = render(None)
            hovered = render("pin")
            restored = render(None)
            self.assertEqual(blur.call_count, 1)
        self.assertNotEqual(idle["image"].tobytes(), hovered["image"].tobytes())
        self.assertEqual(idle["image"].tobytes(), restored["image"].tobytes())
        self.assertEqual(idle["buttons"], restored["buttons"])

    def test_long_capture_caption_keeps_action_hitboxes_stable(self):
        caption = T.build(('scroll',), (), ('save',), context='none',
                          caption='长截图 · 向下滚动')
        warning = T.build(('scroll',), (), ('save',), context='none',
                          caption='最新画面未拼接\n再次点完成导出已拼接部分')
        self.assertEqual(caption['h'], T.TB_H)
        self.assertEqual(caption['buttons'], warning['buttons'])
        self.assertEqual([button['act'] for button in warning['buttons']],
                         ['scroll', 'save', 'close', 'done'])
        self.assertNotEqual(caption['image'].tobytes(), warning['image'].tobytes())

    def test_dpi_scale_is_bounded(self):
        scale = T.dpi_scale()
        self.assertGreaterEqual(scale, 1.0)
        self.assertLessEqual(scale, 2.5)

    def test_bundled_material_icon_font(self):
        # 工具条图标来自随包的 Material Symbols 子集，字体/许可证缺一不可
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        font_path = os.path.join(root, "frontend", "public", "fonts", "snip-icons.ttf")
        license_path = os.path.join(
            root, "frontend", "public", "fonts", "LICENSE-material-symbols.txt")
        self.assertTrue(os.path.isfile(font_path), font_path)
        self.assertGreater(os.path.getsize(font_path), 1000)
        self.assertTrue(os.path.isfile(license_path), license_path)
        font = T._icon_font(36)
        self.assertIsNotNone(font)
        self.assertTrue(
            str(getattr(font, "path", "")).replace("\\", "/")
            .endswith("fonts/snip-icons.ttf"))

    def test_tooltip_renders(self):
        img = T.render_tooltip("识字", 1.0)
        self.assertGreater(img.width, 1)
        self.assertGreater(img.height, 1)
        self.assertEqual(img.mode, "RGBA")

    def test_glyph_ink_is_optically_normalized(self):
        """图标墨迹按最长边归一，避免同一字号下看起来大小不一。"""
        s = 36
        for act, code in T._ICON_GLYPHS.items():
            ink = T._glyph_ink(code, s)
            self.assertIsNotNone(ink, act)
            ratio = T._ICON_INK_RATIOS.get(code, T._ICON_INK_RATIO)
            self.assertAlmostEqual(max(ink.size), s * ratio, delta=1.0, msg=act)
            self.assertIs(T._glyph_ink(code, s), ink, "同尺寸应命中缓存")

    def test_glyph_is_drawn_centered_on_ink(self):
        from PIL import Image, ImageDraw
        size = 80
        for act, code in T._ICON_GLYPHS.items():
            img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            drawn = T._draw_glyph(ImageDraw.Draw(img), code, size / 2, size / 2,
                                  36, (20, 20, 20, 255))
            self.assertTrue(drawn, act)
            box = img.getbbox()
            self.assertIsNotNone(box, act)
            self.assertLessEqual(abs((box[0] + box[2]) / 2 - size / 2), 1.0, act)
            self.assertLessEqual(abs((box[1] + box[3]) / 2 - size / 2), 1.0, act)


class ToolbarContractTest(unittest.TestCase):
    def test_ocr_uses_pil_renderer(self):
        import inspect
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        self.assertIn("snip_toolbar.build", src)
        self.assertIn("snip_toolbar.render_tooltip", src)

    def test_colors_are_per_tool_not_shared(self):
        """文字/箭头等工具各自记颜色：不许再引入单一 st["color"] 状态。"""
        import inspect
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        self.assertNotIn('st["color"]', src)
        self.assertIn('st["colors"]', src)
        self.assertIn("def tool_color", src)
        self.assertIn("def recolor_annot", src)

    def test_text_editor_is_inline_and_transparent(self):
        """文字直接在画布位置编辑：透明色键输入层，不弹独立白色输入框。"""
        import inspect
        from vigil.tools import ocr_tools
        src = inspect.getsource(ocr_tools)
        self.assertIn('attributes("-transparentcolor", _PN_KEY)', src)
        self.assertIn("def open_text_editor", src)
        self.assertIn("def sync_editor", src)
