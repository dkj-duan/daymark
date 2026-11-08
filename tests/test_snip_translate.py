"""原位翻译的分段对应与图片渲染回归。"""
import inspect
import unittest
from unittest import mock

from PIL import Image, ImageChops, ImageDraw
from vigil.tools import snip_translate


class InlineTranslationTest(unittest.TestCase):
    def test_rejects_missing_or_duplicate_ids(self):
        self.assertEqual(snip_translate.parse_translations('[{"id": 0, "text": "你好"}]', 1), ['你好'])
        self.assertEqual(snip_translate.parse_translations('```json\n[{"id":0,"text":"好"}]\n```', 1), ['好'])
        for value in ('[]', '[{"id":0,"text":"a"},{"id":0,"text":"b"}]', '[{"id":1,"text":"a"}]'):
            with self.assertRaises(ValueError):
                snip_translate.parse_translations(value, 1)

    def test_render_preserves_outside_and_rejects_overflow(self):
        image = Image.new('RGB', (180, 60), 'white')
        boxes = [{'box': (10, 10, 160, 40), 'text': 'Hello'}]
        result, overflow = snip_translate.render_translation(image, boxes, ['你好'])
        self.assertEqual(result.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(overflow, [])
        _, overflow = snip_translate.render_translation(image, boxes, ['字' * 500])
        self.assertEqual(overflow, [0])

    def test_coordinate_conversion_clamps(self):
        rows = [[[[1, 2], [90, 2], [90, 20], [1, 20]], 'hello', .9]]
        self.assertEqual(snip_translate.ocr_rows(rows, (80, 30))[0]['box'], (1, 2, 80, 20))

    def test_scan_glow_is_local_and_moves_across_image(self):
        glow = snip_translate.scan_glow((300, 80))
        self.assertLess(glow.width, 300)
        self.assertEqual(glow.height, 80)
        self.assertEqual(glow.getpixel((0, 40))[3], 0)
        self.assertGreater(glow.getpixel((glow.width // 2, 40))[3], 0)
        position = snip_translate.scan_position
        self.assertEqual(position(300, glow.width, 0), 0)
        self.assertEqual(position(300, glow.width, 2), 300 - glow.width)
        self.assertEqual(position(300, glow.width, 4), 0)

    def test_translation_can_use_empty_space_without_overwriting_next_row(self):
        image = Image.new('RGB', (260, 65), 'white')
        rows = [{'box': (8, 8, 50, 22), 'text': '壁纸'},
                {'box': (8, 37, 100, 51), 'text': '设置'}]
        result, overflow = snip_translate.render_translation(image, rows, ['Wallpaper settings', 'Settings'])
        self.assertEqual(overflow, [])
        self.assertIsNotNone(ImageChops.difference(result, image).crop((51, 8, 200, 37)).getbbox())
        self.assertEqual(snip_translate._layout_bounds(rows[0], rows, image.size), (8, 8, 260, 37))

    def test_link_underlines_removed_and_text_does_not_fill_blank_height(self):
        image = Image.new('RGB', (400, 150), (20, 61, 126))
        draw = ImageDraw.Draw(image)
        draw.line((20, 35, 200, 35), fill='white', width=1)
        rows = [{'box': (20, 20, 201, 34), 'text': 'Original title'},
                {'box': (20, 50, 280, 64), 'text': 'Original description'}]
        result, overflow = snip_translate.render_translation(image, rows, ['标题', '说明文字'])
        self.assertEqual(overflow, [])
        self.assertEqual(result.getpixel((180, 35)), (20, 61, 126))
        self.assertEqual(result.crop((0, 75, 400, 150)).tobytes(), image.crop((0, 75, 400, 150)).tobytes())

    def test_estimates_colored_text_and_background(self):
        image = Image.new('RGB', (120, 50), (238, 244, 255))
        ImageDraw.Draw(image).rectangle((22, 15, 45, 27), fill=(40, 100, 210))
        style = snip_translate.sample_style(image, (20, 14, 80, 30))
        self.assertEqual(style['background'], (238, 244, 255))
        self.assertEqual(style['color'], (40, 100, 210))

    def test_color_falls_back_when_no_visible_ink(self):
        image = Image.new('RGB', (30, 30), (25, 25, 25))
        style = snip_translate.sample_style(image, (5, 5, 25, 20))
        self.assertEqual(style['color'], (245, 245, 245))

    def test_short_label_stays_single_line_and_does_not_spill_into_next_row(self):
        image = Image.new('RGB', (220, 70), 'white')
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((8, 8, 52, 28), radius=8, fill=(235, 243, 255))
        draw.rectangle((14, 14, 42, 21), fill=(35, 100, 210))
        rows = [{'box': (14, 13, 43, 23), 'text': 'Island'},
                {'box': (60, 11, 180, 26), 'text': 'Some description'},
                {'box': (14, 43, 43, 53), 'text': 'Island'},
                {'box': (60, 41, 180, 56), 'text': 'Another description'}]
        result, overflow = snip_translate.render_translation(
            image, rows, ['灵动岛', '说明内容', '灵动岛', '下一行说明'])
        self.assertEqual(overflow, [])
        self.assertEqual(result.crop((8, 29, 52, 40)).tobytes(),
                         image.crop((8, 29, 52, 40)).tobytes())
        self.assertEqual(result.getpixel((55, 18)), image.getpixel((55, 18)))

    def test_overlong_label_preserves_original_instead_of_wrapping(self):
        image = Image.new('RGB', (200, 60), 'white')
        rows = [{'box': (10, 10, 38, 22), 'text': 'Tag'},
                {'box': (48, 10, 180, 22), 'text': 'Body'}]
        _, overflow = snip_translate.render_translation(image, rows, ['很长很长很长的标签', '正文'])
        self.assertIn(0, overflow)

    def test_aligned_body_rows_share_font_size_without_merging_title_or_labels(self):
        rows = [
            {'box': (80, 5, 280, 33), 'text': 'Title'},
            {'box': (80, 45, 260, 59), 'text': 'First row'},
            {'box': (81, 80, 260, 96), 'text': 'Second row'},
            {'box': (79, 115, 260, 128), 'text': 'Third row'},
            {'box': (10, 46, 35, 56), 'text': 'Tag'},
        ]
        heights = snip_translate._consistent_text_heights(rows)
        self.assertEqual(heights[1:4], [14, 14, 14])
        self.assertEqual(heights[0], 28)
        self.assertEqual(heights[4], 10)

    def test_render_uses_shared_body_font_limit(self):
        rows = [{'box': (30, 10, 200, 24), 'text': 'First'},
                {'box': (30, 45, 200, 61), 'text': 'Second'},
                {'box': (30, 80, 200, 93), 'text': 'Third'}]
        with mock.patch.object(snip_translate, '_fit', wraps=snip_translate._fit) as fit:
            _, overflow = snip_translate.render_translation(
                Image.new('RGB', (260, 125), 'white'), rows, ['第一行', '第二行', '第三行'])
        self.assertEqual(overflow, [])
        self.assertEqual([call.args[4] for call in fit.call_args_list], [17, 17, 17])

    def test_inline_completion_does_not_open_result_panel(self):
        """截图 Tk 需要真实显示器；锁住后台结果接线避免重新弹出结果窗。"""
        from vigil.tools import ocr_tools
        source = inspect.getsource(ocr_tools.SnipTool._snip_overlay)
        body = source.split('def do_inline_translate():', 1)[1].split('def do_ocr():', 1)[0]
        self.assertNotIn('show_ocr_panel(', body)


if __name__ == '__main__':
    unittest.main()
