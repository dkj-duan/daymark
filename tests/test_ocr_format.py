"""OCR AI 断句：设置、无损校验与失败回落。"""
import unittest
from unittest import mock

from vigil.ocr_format import format_ocr_result, recover_line_breaks
from vigil.settings_contract import ai_scene_settings
from vigil.storage import Storage


class OcrFormatTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(':memory:')
        self.storage.set_setting('llm', {'connections': [{'id': 'c1', 'name': 'x',
            'provider': 'openai', 'base_url': 'https://x/v1', 'api_key': 'key', 'model': 'm',
            'thinking': 'on'}], 'default_id': 'c1'})
        self.result = {'text': '第一句。第二句。', 'engine': 'rapidocr'}

    def tearDown(self):
        self.storage.close()

    def test_default_disabled_never_calls_ai(self):
        with mock.patch('vigil.reports.llm_call') as call:
            self.assertEqual(format_ocr_result(self.storage, self.result), self.result)
        call.assert_not_called()
        self.assertFalse(ai_scene_settings(self.storage, 'translate')['ocr_format'])

    def test_valid_whitespace_only_output_and_thinking_default(self):
        self.storage.set_setting('ai', {'translate': {'ocr_format': True}})
        with mock.patch('vigil.reports.llm_call', return_value=('第一句。\n第二句。', None)) as call:
            result = format_ocr_result(self.storage, self.result)
        self.assertEqual(result['text'], '第一句。\n第二句。')
        self.assertEqual(result['format_method'], 'ai')
        self.assertIs(call.call_args.args[1]['thinking'], False)

    def test_failure_and_changed_content_keep_original(self):
        self.storage.set_setting('ai', {'translate': {'ocr_format': True}})
        for response in [('第一句。错误。', None), ('', None), (None, 'timeout')]:
            with self.subTest(response=response), mock.patch('vigil.reports.llm_call', return_value=response):
                result = format_ocr_result(self.storage, self.result)
                self.assertEqual(result['text'], self.result['text'])
                self.assertIn('保留', result['format_warning'])

    def test_exception_keeps_original(self):
        self.storage.set_setting('ai', {'translate': {'ocr_format': True}})
        with mock.patch('vigil.reports.llm_call', side_effect=RuntimeError('failed')):
            result = format_ocr_result(self.storage, self.result)
        self.assertEqual(result['text'], self.result['text'])
        self.assertTrue(result['format_warning'])

    def test_minor_ai_punctuation_and_typo_cannot_change_original(self):
        source = '这是一段很长的识字内容需要分开阅读但是不应该修改任何字符也不能随意添加标点'
        proposal = source.replace('需要', '需要，\n', 1)
        recovered = recover_line_breaks(source, proposal)
        self.assertEqual(''.join(recovered.split()), source)
        self.assertIn('\n', recovered)
        proposal = source.replace('阅读', '阅渎', 1)
        self.assertEqual(''.join(recover_line_breaks(source, proposal).split()), source)

    def test_large_rewrite_rejected(self):
        self.assertIsNone(recover_line_breaks('完全不同的一段原文内容', '一段彻底改写过的句子。'))

    def test_missing_word_restored_without_losing_original(self):
        source = '这是一段很长的识字内容需要分开阅读但是不应该修改任何字符也不能随意添加标点'
        proposal = source.replace('内容', '内', 1)
        self.assertEqual(''.join(recover_line_breaks(source, proposal).split()), source)
