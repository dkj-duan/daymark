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
        self.assertEqual([call.args[4] for call in fit.call_args_list], [14, 14, 14])

    def test_inline_completion_does_not_open_result_panel(self):
        """截图 Tk 需要真实显示器；锁住后台结果接线避免重新弹出结果窗。"""
        from vigil.tools import ocr_tools
        source = inspect.getsource(ocr_tools.SnipTool._snip_overlay)
        body = source.split('def do_inline_translate():', 1)[1].split('def do_ocr():', 1)[0]
        self.assertNotIn('show_ocr_panel(', body)
        self.assertIn('group_blocks(', body)
        self.assertIn('render_blocks(', body)

    def test_group_blocks_merges_paragraph_and_splits_bullets_and_dividers(self):
        image = Image.new('RGB', (420, 200), 'white')
        draw = ImageDraw.Draw(image)
        # 标题下方水平分割线，阻止标题与正文合并
        draw.line((10, 42, 410, 42), fill=(208, 215, 222), width=1)
        rows = [
            {'box': (10, 10, 260, 28), 'text': 'Release title'},
            {'box': (10, 50, 380, 64), 'text': 'Drag bots between folders and'},
            {'box': (10, 72, 360, 86), 'text': 'sign in directly from chat.'},
            {'box': (10, 94, 300, 108), 'text': 'Also in this release:'},
            {'box': (24, 120, 320, 134), 'text': '• Pause links in terminal'},
            {'box': (24, 146, 320, 160), 'text': '• Confirm click actions'},
        ]
        blocks = snip_translate.group_blocks(rows, image)
        self.assertEqual(len(blocks), 4)
        self.assertEqual(blocks[0]['source_text'], 'Release title')
        self.assertTrue(blocks[1]['is_paragraph'])
        self.assertEqual(blocks[1]['indices'], [1, 2, 3])
        self.assertIn('folders and sign in', blocks[1]['source_text'])
        self.assertEqual(blocks[2]['bullet'], 'glyph')
        self.assertEqual(blocks[2]['source_text'], 'Pause links in terminal')
        self.assertEqual(blocks[3]['bullet'], 'glyph')
        self.assertEqual(blocks[3]['source_text'], 'Confirm click actions')

    def test_group_blocks_respects_divider_even_when_gap_is_tight(self):
        image = Image.new('RGB', (360, 80), 'white')
        ImageDraw.Draw(image).line((10, 29, 350, 29), fill=(200, 200, 200), width=1)
        rows = [
            {'box': (10, 10, 300, 24), 'text': 'First line above divider'},
            {'box': (10, 35, 300, 49), 'text': 'Second line below divider'},
        ]
        blocks = snip_translate.group_blocks(rows, image)
        self.assertEqual(len(blocks), 2)

    def test_render_blocks_uses_uniform_style_and_preserves_divider(self):
        image = Image.new('RGB', (420, 150), 'white')
        draw = ImageDraw.Draw(image)
        draw.line((10, 42, 410, 42), fill=(208, 215, 222), width=1)
        draw.rectangle((12, 12, 200, 28), fill=(30, 30, 30))
        draw.rectangle((12, 52, 340, 66), fill=(30, 30, 30))
        draw.rectangle((12, 74, 320, 88), fill=(30, 30, 30))
        rows = [
            {'box': (10, 10, 260, 28), 'text': 'Heading'},
            {'box': (10, 50, 360, 64), 'text': 'First paragraph line'},
            {'box': (10, 72, 340, 86), 'text': 'Second paragraph line'},
        ]
        blocks = snip_translate.group_blocks(rows, image)
        result, overflow = snip_translate.render_blocks(
            image, blocks, ['标题', '第一句与第二句合并后统一字号与颜色并自然折行渲染。'])
        self.assertEqual(overflow, [])
        # 分割线未被擦除
        self.assertEqual(result.getpixel((200, 42)), (208, 215, 222))

    def test_wrap_text_keeps_english_words_and_kinsoku_punctuation(self):
        from PIL import ImageDraw
        draw = ImageDraw.Draw(Image.new('RGB', (200, 200), 'white'))
        font = snip_translate._font(14)
        lines = snip_translate._wrap_text(draw, '重新连接 WSL 主机，请稍后再试。', 120, font)
        self.assertGreaterEqual(len(lines), 2)
        for line in lines[1:]:
            self.assertNotIn(line[0], snip_translate._NO_START)
        joined = ''.join(lines)
        self.assertIn('WSL', joined)
        self.assertTrue(any('WSL' in line for line in lines))

    def test_bullet_glyph_stripped_and_not_confused_with_commit_hash(self):
        self.assertEqual(snip_translate._split_bullet('• Pause links'), ('•', 'Pause links'))
        self.assertEqual(snip_translate._split_bullet('•Pause links'), ('•', 'Pause links'))
        self.assertEqual(snip_translate._split_bullet('-2c4d638'), (None, '-2c4d638'))
        self.assertEqual(snip_translate._split_bullet('v1.4.316'), (None, 'v1.4.316'))

    def test_visual_dot_prevents_double_bullet(self):
        image = Image.new('RGB', (360, 50), 'white')
        draw = ImageDraw.Draw(image)
        # 左侧网页原生圆点 + 右侧 OCR 框里又带出了 "•"
        draw.ellipse((14, 18, 19, 23), fill=(139, 148, 158))
        rows = [{'box': (28, 13, 300, 27), 'text': '• Prompt-first agent launcher'}]
        blocks = snip_translate.group_blocks(rows, image)
        self.assertEqual(blocks[0]['bullet'], 'visual')
        self.assertEqual(blocks[0]['source_text'], 'Prompt-first agent launcher')
        with mock.patch.object(snip_translate, '_draw_bullet_dot') as draw_dot:
            _, overflow = snip_translate.render_blocks(image, blocks, ['提示优先的代理启动器'])
        self.assertEqual(overflow, [])
        draw_dot.assert_not_called()

    def test_global_font_heights_unifies_indented_bullets_without_merging_heading(self):
        rows = [
            {'box': (10, 5, 260, 29), 'text': 'Heading'},
            {'box': (10, 45, 360, 59), 'text': 'Intro paragraph'},
            {'box': (44, 80, 380, 96), 'text': 'Indented emoji bullet line'},
            {'box': (26, 120, 380, 134), 'text': 'Regular bullet line'},
            {'box': (26, 280, 380, 295), 'text': 'Far away bullet line'},
        ]
        heights = snip_translate._global_font_heights(rows)
        self.assertEqual(heights[0], 24)
        self.assertEqual(heights[1], heights[2])
        self.assertEqual(heights[1], heights[3])
        self.assertEqual(heights[1], heights[4])

    def test_dense_block_tightens_spacing_before_shrinking_font(self):
        image = Image.new('RGB', (420, 80), 'white')
        draw = ImageDraw.Draw(image)
        text = '这是一个字数较多的密集长段落，用于验证原位翻译优先收紧行距来维持和周围列表完全一致的字号。' * 2
        fit = snip_translate._fit(draw, text, 380, 62, 14, False,
                                  line_spacing_ratios=(0.24, 0.16, 0.08))
        self.assertIsNotNone(fit)
        font, wrapped, spacing, _ = fit
        self.assertGreaterEqual(font.size, 13)
        self.assertIn('\n', wrapped)

    def test_rapidocr_rows_disables_angle_cls(self):
        from vigil.tools import ocr_tools
        source = inspect.getsource(ocr_tools._rapidocr_rows)
        self.assertIn('use_cls=False', source)

    def test_first_line_indent_preserves_leading_emoji_icon(self):
        image = Image.new('RGB', (420, 70), 'white')
        draw = ImageDraw.Draw(image)
        draw.rectangle((16, 12, 30, 26), fill=(100, 140, 200))
        rows = [
            {'box': (36, 12, 380, 26), 'text': 'WSL reconnect: brings host back'},
            {'box': (16, 32, 380, 46), 'text': 'right where they left off.'},
        ]
        blocks = snip_translate.group_blocks(rows, image)
        self.assertEqual(len(blocks), 1)
        result, overflow = snip_translate.render_blocks(
            image, blocks, ['WSL 重新连接：在可用时恢复主机并从上次离开的位置继续运行。'])
        self.assertEqual(overflow, [])
        # 首行左侧 emoji 图标像素必须完好保留，不被译文覆盖
        self.assertEqual(result.getpixel((23, 19)), (100, 140, 200))

    def test_measure_ink_height_strips_ocr_box_padding(self):
        image = Image.new('RGB', (200, 50), 'white')
        draw = ImageDraw.Draw(image)
        # 模拟 RapidOCR 上下各多出 5px 留白：真实墨水高 14px，框高 24px
        draw.rectangle((20, 15, 160, 28), fill=(31, 35, 40))
        self.assertEqual(snip_translate._measure_ink_height(image, (18, 10, 162, 34)), 14)

    def test_block_bounds_stops_before_vertical_border(self):
        image = Image.new('RGB', (300, 100), 'white')
        draw = ImageDraw.Draw(image)
        draw.line((260, 0, 260, 99), fill=(208, 215, 222), width=1)
        row = {'box': (20, 20, 220, 36), 'text': 'Body line'}
        block = {'indices': [0], 'rows': [row], 'box': (20, 20, 220, 36)}
        bounds = snip_translate._block_bounds(block, [row], image.size, image, (255, 255, 255))
        self.assertLess(bounds[2], 260)

    def test_row_target_heights_keeps_heading_larger_than_body_and_full_size(self):
        image = Image.new('RGB', (400, 140), 'white')
        draw = ImageDraw.Draw(image)
        # 标题无下沉字母：墨水高 15px，补偿后应显著大于正文
        draw.rectangle((20, 12, 200, 26), fill=(31, 35, 40))
        # 正文含下沉字母：墨水高 16px
        draw.rectangle((20, 44, 340, 59), fill=(31, 35, 40))
        draw.rectangle((20, 74, 340, 89), fill=(31, 35, 40))
        draw.rectangle((20, 104, 340, 119), fill=(31, 35, 40))
        rows = [
            {'box': (18, 8, 202, 32), 'text': 'New in this release'},
            {'box': (18, 40, 342, 64), 'text': 'Drag bots quickly here'},
            {'box': (18, 70, 342, 94), 'text': 'Open pull previews now'},
            {'box': (18, 100, 342, 124), 'text': 'Keeping drafts typed up'},
        ]
        heights = snip_translate._row_target_heights(rows, image)
        self.assertGreater(heights[0], heights[1])
        self.assertEqual(heights[1], heights[2])
        self.assertEqual(heights[2], heights[3])
        self.assertGreaterEqual(heights[1], 16)


if __name__ == '__main__':
    unittest.main()
