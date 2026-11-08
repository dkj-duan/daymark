"""OCR 结果排版：合并视觉折行、按句断行、保留列表/日期/空行。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools.ocr_text import normalize_ocr_text


class NormalizeOcrTextTest(unittest.TestCase):
    def test_join_word_split_by_ocr(self):
        # 图片里的视觉断行把「删除」拆开了；合并后日期单独成行
        self.assertEqual(
            normalize_ocr_text("模型图片审核的时候删\n除、流程优化\n10-19"),
            "模型图片审核的时候删除、流程优化\n10-19")

    def test_sentences_one_per_line(self):
        self.assertEqual(
            normalize_ocr_text("第一句。第二句！第三句？最后一句"),
            "第一句。\n第二句！\n第三句？\n最后一句")

    def test_english_wrap(self):
        self.assertEqual(
            normalize_ocr_text("This is a long\nsentence. Another one! And a third"),
            "This is a long sentence.\nAnother one!\nAnd a third")

    def test_closing_quote_kept_with_sentence(self):
        self.assertEqual(
            normalize_ocr_text("他说：“你好。”然后走了。"),
            "他说：“你好。”\n然后走了。")

    def test_list_items_stay_separate(self):
        self.assertEqual(
            normalize_ocr_text("- 第一项\n- 第二项\n1. third"),
            "- 第一项\n- 第二项\n1. third")

    def test_blank_line_kept_between_paragraphs(self):
        self.assertEqual(
            normalize_ocr_text("段落一第一句。\n段落一第二句。\n\n段落二"),
            "段落一第一句。\n段落一第二句。\n\n段落二")

    def test_hyphen_and_date(self):
        self.assertEqual(normalize_ocr_text("exam-\nple text"), "example text")
        self.assertEqual(
            normalize_ocr_text("2026-10-19\n会议纪要"),
            "2026-10-19\n会议纪要")

    def test_colon_starts_new_block(self):
        self.assertEqual(
            normalize_ocr_text("注意事项：\n- 不要删除\n- 不要重命名"),
            "注意事项：\n- 不要删除\n- 不要重命名")

    def test_version_dot_is_not_sentence_end(self):
        self.assertEqual(
            normalize_ocr_text("版本 2.2.5 已发布。下一项"),
            "版本 2.2.5 已发布。\n下一项")

    def test_common_abbreviations_do_not_break_sentences_or_visual_lines(self):
        self.assertEqual(
            normalize_ocr_text('Dr. Smith lives in the U.S. today. He works here.'),
            'Dr. Smith lives in the U.S. today.\nHe works here.')
        self.assertEqual(normalize_ocr_text('Contact Dr.\nSmith today.'),
                         'Contact Dr. Smith today.')
        self.assertEqual(normalize_ocr_text('Use e.g. a notebook. Then continue.'),
                         'Use e.g. a notebook.\nThen continue.')

    def test_repeated_punctuation_and_ellipsis_stay_together(self):
        self.assertEqual(normalize_ocr_text('真的吗？！当然！然后呢……继续。'),
                         '真的吗？！\n当然！\n然后呢……\n继续。')
        self.assertEqual(normalize_ocr_text('Wait... Really?! Yes.'),
                         'Wait...\nReally?!\nYes.')

    def test_numbered_list_and_decimal_wrapped_line(self):
        self.assertEqual(normalize_ocr_text('总价为\n1.25 元。\n1. 第一项\n2. 第二项'),
                         '总价为1.25 元。\n1. 第一项\n2. 第二项')

    def test_url_query_does_not_split(self):
        self.assertEqual(normalize_ocr_text('访问 https://example.com/a?x=1;y=2 然后继续。'),
                         '访问 https://example.com/a?x=1;y=2 然后继续。')

    def test_empty(self):
        self.assertEqual(normalize_ocr_text(""), "")
        self.assertEqual(normalize_ocr_text("   \n\n"), "")
