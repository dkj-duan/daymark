"""本地候选识别与不可逆遮挡。"""
import unittest
import inspect
from PIL import Image, ImageColor
from vigil.tools.snip_sensitive import sensitive_rows, confirmation_position, REDACTION_FILL, REDACTION_EDGE
from vigil.tools.ocr_tools import _render_annotations


class SensitiveTest(unittest.TestCase):
    def test_confirmation_is_part_of_overlay_and_has_actions(self):
        """全屏 Tk 多窗口 Z 序无法无头复现；锁住卡片接线与确认/取消入口。"""
        from vigil.tools.ocr_tools import SnipTool
        source = inspect.getsource(SnipTool._snip_overlay)
        section = source.split('def confirm_sensitive_boxes', 1)[1].split('scan = ', 1)[0]
        self.assertIn('canvas.create_window(', section)
        self.assertNotIn('tk.Toplevel(', section)
        self.assertIn('text="全部遮挡"', section)
        self.assertIn('text="取消"', section)
        self.assertIn('st["sensitive_confirm"] = complete', section)

    def test_confirmation_prefers_space_outside_selection(self):
        selection = {'x': 400, 'y': 700, 'w': 300, 'h': 100}
        x, y = confirmation_position(selection, (1000, 900), (400, 140))
        self.assertGreaterEqual(x, 0)
        self.assertLessEqual(x + 400, 1000)
        self.assertLessEqual(y + 140, selection['y'])

    def test_confirmation_below_when_selection_near_top(self):
        selection = {'x': 400, 'y': 10, 'w': 300, 'h': 100}
        _, y = confirmation_position(selection, (1000, 900), (400, 140))
        self.assertGreaterEqual(y, 110)

    def test_detects_full_lines_without_invalid_ip(self):
        rows = [{'text': '联系 a@example.com', 'box': (0, 0, 80, 20)},
                {'text': '电话 13812345678', 'box': (0, 20, 80, 40)},
                {'text': 'IP 192.168.1.1', 'box': (0, 40, 80, 60)},
                {'text': 'version 999.999.1.1', 'box': (0, 60, 80, 80)}]
        self.assertEqual(sensitive_rows(rows), [r['box'] for r in rows[:3]])

    def test_redaction_covers_even_existing_annotations(self):
        base = Image.new('RGB', (80, 50), 'white')
        annots = [{'type': 'redact', 'x0': 10, 'y0': 10, 'x1': 30, 'y1': 30},
                  {'type': 'rect', 'x0': 10, 'y0': 10, 'x1': 30, 'y1': 30, 'color': '#ff0000'}]
        result = _render_annotations(base, annots, 0, 0)
        self.assertEqual(result.getpixel((10, 10)), ImageColor.getrgb(REDACTION_EDGE))
        self.assertEqual(result.getpixel((20, 20)), ImageColor.getrgb(REDACTION_FILL))
        self.assertEqual(result.getpixel((40, 40)), (255, 255, 255))

    def test_redaction_accounts_for_selection_origin(self):
        image = Image.new('RGB', (30, 30), 'white')
        result = _render_annotations(image, [
            {'type': 'redact', 'x0': 105, 'y0': 205, 'x1': 115, 'y1': 215}
        ], 100, 200)
        self.assertEqual(result.getpixel((5, 5)), ImageColor.getrgb(REDACTION_EDGE))
        self.assertEqual(result.getpixel((14, 14)), ImageColor.getrgb(REDACTION_EDGE))
        self.assertEqual(result.getpixel((15, 15)), (255, 255, 255))

    def test_redaction_does_not_reveal_original_pixels(self):
        area = {'type': 'redact', 'x0': 5, 'y0': 5, 'x1': 25, 'y1': 25}
        outputs = [_render_annotations(Image.new('RGB', (30, 30), color), [area], 0, 0)
                   for color in ('white', '#f329ce')]
        self.assertEqual(outputs[0].crop((5, 5, 25, 25)).tobytes(),
                         outputs[1].crop((5, 5, 25, 25)).tobytes())

    def test_identity_candidate(self):
        row = {'text': '号码 11010519491231002X', 'box': (4, 4, 200, 20)}
        self.assertEqual(sensitive_rows([row]), [row['box']])
