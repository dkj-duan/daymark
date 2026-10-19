"""截图工具条渲染契约：布局命中盒、状态图差异与 DPI 缩放。

不真截屏、不建 Tk 窗口——只验证 PIL 纯函数。旧版工具条由 Tk 原语硬画，
图标锯齿且无法做阴影/圆角；现在统一走 snip_toolbar.build。
"""
import importlib.util
import os
import sys
import unittest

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

    def test_dpi_scale_is_bounded(self):
        scale = T.dpi_scale()
        self.assertGreaterEqual(scale, 1.0)
        self.assertLessEqual(scale, 2.5)

    def test_tooltip_renders(self):
        img = T.render_tooltip("识字", 1.0)
        self.assertGreater(img.width, 1)
        self.assertGreater(img.height, 1)
        self.assertEqual(img.mode, "RGBA")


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
