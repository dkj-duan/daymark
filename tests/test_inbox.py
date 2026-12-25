"""收件箱入箱、转换和附件寿命契约。"""
from pathlib import Path
import tempfile
import unittest

from vigil import inbox, notes
from vigil.api import Api
from vigil.storage import Storage


class InboxTest(unittest.TestCase):
    def test_delete_archived_and_processed_preserves_converted_attachment(self):
        png = b'\x89PNG\r\n\x1a\nfixture'
        archived = inbox.capture_ocr(self.storage, png, '归档')
        processed = inbox.capture_ocr(self.storage, png, '处理')
        api = Api(self.storage, None, None)
        self.addCleanup(api._media_tasks.shutdown)
        api.handle('POST', f"/api/inbox/{archived['id']}/archive", {}, {})
        target = inbox.convert(self.storage, processed['id'], 'note')['target_id']
        for row in (archived, processed):
            endpoint = f"/api/inbox/{row['id']}"
            self.assertEqual(api.handle('DELETE', endpoint, {}, {})[0], 200)
            self.assertIsNone(self.storage.get_inbox_item(row['id']))
        self.assertEqual(len(self.storage.note_attachments(target)), 1)
        self.assertEqual(notes.purge_orphans(self.storage)['count'], 0)

    def test_save_original_goes_to_image_tools_folder(self):
        folder = self.root / '图像输出'
        self.storage.set_setting('images', {'output_dir': str(folder)})
        png = b'\x89PNG\r\n\x1a\nfixture'
        row = inbox.capture_ocr(self.storage, png, '截图')
        api = Api(self.storage, None, None)
        self.addCleanup(api._media_tasks.shutdown)
        _, saved = api.handle('POST', f"/api/inbox/{row['id']}/assets/0/save", {}, {})
        path = Path(saved['path'])
        self.assertEqual(path.parent, folder.resolve())
        self.assertEqual(path.name, '截图.png')
        self.assertEqual(path.read_bytes(), png)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.storage = Storage(str(self.root / 'vigil.db'))
        self.addCleanup(self.storage.close)

    def test_convert_to_note_is_idempotent(self):
        row = inbox.capture_text(self.storage, '第一行\n反馈正文')
        self.assertEqual(row['source'], 'quick')
        self.assertEqual(inbox.convert(self.storage, row['id'], 'note'),
                         inbox.convert(self.storage, row['id'], 'note'))
        self.assertEqual(self.storage.count_notes(), 1)
        self.assertEqual(self.storage.get_inbox_item(row['id'])['state'], 'processed')

    def test_pending_clipboard_image_is_local_and_survives_cleanup(self):
        photo = self.root / 'clipboard' / 'image.png'
        photo.parent.mkdir()
        photo.write_bytes(b'\x89PNG\r\n\x1a\nfixture')
        clip_id = self.storage.add_clipboard_item('image', '', 'clipboard/image.png')
        row = inbox.capture_clipboard(self.storage, [clip_id])
        image = row['assets'][0]
        photo.unlink()
        self.storage.delete_clipboard_item(clip_id)
        self.assertEqual(notes.purge_orphans(self.storage)['count'], 0)
        self.assertFalse(self.storage.pending_upload_blobs())
        self.assertFalse(self.storage.snapshot_rows()['blobs'])

        result = inbox.convert(self.storage, row['id'], 'note')
        attached = self.storage.note_attachments(result['target_id'])
        self.assertEqual([file['sha256'] for file in attached], [image['sha256']])
        self.assertEqual(len(self.storage.pending_upload_blobs()), 1)

    def test_conversions_retain_source_link_for_text_destinations(self):
        quick = inbox.capture_text(self.storage, '稍后整理')
        self.storage.add_todo(quick['title'])
        result = inbox.convert(self.storage, quick['id'], 'todo')
        target = result['target_id']
        api = Api(self.storage, None, None)
        self.addCleanup(api._media_tasks.shutdown)
        status, payload = api.handle('GET', f'/api/todos/{target}', {}, {})
        self.assertEqual(status, 200)
        todo = payload['item']
        self.assertEqual(str(todo['id']), target)
        self.assertIn(f"#/inbox/{quick['id']}", todo['notes'])
        with self.assertRaises(ValueError):
            inbox.convert(self.storage, quick['id'], 'report')

    def test_ai_classify_uses_settings_contract_and_handles_json(self):
        from unittest.mock import patch
        from vigil.api.common import ApiError
        from vigil.notify import Notifier
        row = inbox.capture_text(self.storage, '周五前完成接口联调\n记得补齐单测')
        # 未配置 LLM 时抛出 ApiError(400)
        api = Api(self.storage, None, Notifier(self.storage))
        self.addCleanup(api._media_tasks.shutdown)
        with self.assertRaises(ApiError) as cm:
            api.handle('POST', f"/api/inbox/{row['id']}/ai-summary", {}, {})
        self.assertEqual(cm.exception.status, 400)
        self.assertIn('AI', cm.exception.message)

        # 配置后能正确解析带代码围栏的 JSON 并返回建议，同时读取 inbox 场景独立参数与附加要求
        api.handle('POST', '/api/settings', {}, {
            'ai': {
                'inbox': {
                    'temperature': 0.5,
                    'max_tokens': 1200,
                    'system_extra': '优先归入 todo',
                }
            }
        })
        captured = {}

        def fake_call(messages, cfg, **kwargs):
            captured['messages'] = messages
            captured['kwargs'] = kwargs
            return (
                '```json\n{"target": "todo", "summary": "周五前完成接口联调并补单测", '
                '"suggested_title": "完成接口联调与单测", "reason": "有明确截止时间和行动项"}\n```',
                None,
            )

        fake_cfg = {'api_key': 'sk-test', 'base_url': 'https://api.example.com/v1', 'model': 'gpt-4o-mini'}
        with patch('vigil.settings_contract.llm_config', return_value=fake_cfg), \
             patch('vigil.reports.llm_call', side_effect=fake_call):
            status, payload = api.handle('POST', f"/api/inbox/{row['id']}/ai-summary", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(payload['target'], 'todo')
        self.assertEqual(payload['suggested_title'], '完成接口联调与单测')
        self.assertEqual(payload['model'], 'gpt-4o-mini')
        self.assertEqual(captured['kwargs']['temperature'], 0.5)
        self.assertEqual(captured['kwargs']['max_tokens'], 1200)
        self.assertIn('优先归入 todo', captured['messages'][0]['content'])

        # 支持传入建议标题进行转存
        status, conv = api.handle('POST', f"/api/inbox/{row['id']}/convert", {}, {
            'target': 'todo',
            'title': '完成接口联调与单测',
        })
        self.assertEqual(status, 200)
        _, td = api.handle('GET', f"/api/todos/{conv['target_id']}", {}, {})
        self.assertEqual(td['item']['title'], '完成接口联调与单测')
