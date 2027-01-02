"""媒体任务状态回归测试。"""
import unittest
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from unittest.mock import patch

from vigil.storage import Storage
from vigil.api import Api, ApiError
from vigil.media_tasks import MediaTaskRunner, MediaWork


class PersistentMediaTaskTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(':memory:')
        self.addCleanup(self.storage.close)

    def test_queue_claim_and_terminal_update_are_single_flight(self):
        self.storage.add_media_task('task-a', 'audio', 'merge', {'srcs': ['a', 'b']}, 'output')
        self.assertTrue(self.storage.claim_media_task('task-a'))
        self.assertFalse(self.storage.claim_media_task('task-a'))
        self.assertFalse(self.storage.cancel_queued_media_task('task-a'))
        self.assertTrue(self.storage.finish_media_task('task-a', result={'count': 1}))
        self.assertFalse(self.storage.finish_media_task('task-a', error='late callback'))
        row = self.storage.get_media_task('task-a')
        self.assertEqual((row['status'], row['result'], row['request']), ('done', {'count': 1}, {'srcs': ['a', 'b']}))

    def test_queued_cancellation_and_restart_keep_request_for_retry(self):
        self.storage.add_media_task('task-a', 'video', 'trim', {'srcs': ['video']}, 'output')
        self.storage.add_media_task('task-b', 'pdf', 'merge', {'paths': ['pdf']}, 'output')
        self.assertTrue(self.storage.cancel_queued_media_task('task-a'))
        self.assertFalse(self.storage.claim_media_task('task-a'))
        self.assertTrue(self.storage.claim_media_task('task-b'))
        self.assertEqual(self.storage.interrupt_media_tasks(), 1)
        row = self.storage.get_media_task('task-b')
        self.assertEqual((row['status'], row['request']), ('interrupted', {'paths': ['pdf']}))


class MediaTaskLabelTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), '需要 Node.js 读取前端工具名称')
    def test_task_history_can_name_every_supported_tool(self):
        from vigil.paths import repo_root
        from vigil.tools import audio_tools, pdf_tools, video_tools

        source = Path(repo_root()) / 'frontend/src/features/media/toolLabels.js'
        program = ('import { MEDIA_TOOL_LABELS as labels } from ' + json.dumps(source.as_uri())
                   + '; console.log(JSON.stringify(labels));')
        raw = subprocess.check_output(['node', '--input-type=module', '-e', program], encoding='utf-8')
        labels = json.loads(raw)
        for kind, tools in (('audio', audio_tools.TOOLS), ('pdf', pdf_tools.TOOLS), ('video', video_tools.MVP_TOOLS)):
            self.assertTrue(set(tools).issubset(labels[kind]), kind)
        self.assertTrue({'export', 'merge_image', 'merge_pdf', 'merge_gif',
                         'nowm', 'object', 'restore', 'cutout', 'perler', 'pixelate'}.issubset(labels['image']))
        self.assertEqual(labels['video']['format'], '格式转换')


class MediaTaskApiTest(unittest.TestCase):
    def test_delete_only_terminal_history_and_keep_files(self):
        task_id, retry_id, running_id, queued_id = (letter * 32 for letter in 'abcd')
        source = self.root / 'keep.webm'
        source.write_bytes(b'result')
        runner = self.api._media_tasks
        runner.ensure_ready()
        for uid in (task_id, retry_id, running_id, queued_id):
            self.storage.add_media_task(uid, 'video', 'format', {'srcs': [str(source)]}, str(self.root))
        self.storage.claim_media_task(task_id)
        self.storage.finish_media_task(task_id, error='试一次')
        self.storage.claim_media_task(retry_id)
        self.storage.finish_media_task(retry_id, result={'results': [{'path': str(source)}]})
        self.storage.link_media_retry(task_id, retry_id)
        self.storage.claim_media_task(running_id)

        self.api.handle('DELETE', f'/api/media-tasks/{retry_id}', {}, {})
        self.assertIsNone(self.storage.get_media_task(retry_id))
        self.assertIsNone(self.storage.get_media_task(task_id)['retry_id'])
        self.assertEqual(source.read_bytes(), b'result')
        for uid in (running_id, queued_id):
            with self.assertRaises(ApiError) as blocked:
                self.api.handle('DELETE', f'/api/media-tasks/{uid}', {}, {})
            self.assertEqual(blocked.exception.status, 409)

        with patch('vigil.api.media_tasks.now_ms', return_value=40 * 86_400_000):
            with self.storage.transaction():
                self.storage._db.execute('UPDATE media_tasks SET finished_at = 1 WHERE id = ?', (task_id,))
            _, reply = self.api.handle('POST', '/api/media-tasks/history/clear', {}, {'days': 30})
            self.assertEqual(reply['deleted'], 1)
        self.assertIsNone(self.storage.get_media_task(task_id))
        self.assertEqual(self.storage.get_media_task(running_id)['status'], 'running')
        self.assertEqual(self.storage.get_media_task(queued_id)['status'], 'queued')

    def test_bulk_history_uses_finish_time_and_requires_scope(self):
        runner = self.api._media_tasks
        runner.ensure_ready()
        task_id = 'e' * 32
        with patch('vigil.storage.media_tasks.now_ms', return_value=1):
            self.storage.add_media_task(task_id, 'audio', 'merge', {}, str(self.root))
        self.storage.claim_media_task(task_id)
        self.storage.finish_media_task(task_id, error='刚结束')
        with patch('vigil.api.media_tasks.now_ms', return_value=40 * 86_400_000):
            _, reply = self.api.handle('POST', '/api/media-tasks/history/clear', {}, {'days': 30})
        self.assertEqual(reply['deleted'], 0)
        with self.assertRaises(ApiError):
            self.api.handle('POST', '/api/media-tasks/history/clear', {}, {})
        _, reply = self.api.handle('POST', '/api/media-tasks/history/clear', {}, {'scope': 'all'})
        self.assertEqual(reply['deleted'], 1)
        self.assertIsNone(self.storage.get_media_task(task_id))

    def test_save_result_uses_current_tool_folder_without_overwriting(self):
        for kind, settings_key, name in [('video', 'videos', '跳舞.webm'), ('pdf', 'pdfs', '文件.pdf')]:
            with self.subTest(kind=kind):
                task_id = ('a' if kind == 'video' else 'b') * 32
                source = self.root / name
                source.write_bytes(b'result')
                out = self.root / settings_key
                out.mkdir()
                (out / name).write_bytes(b'existing')
                self.storage.set_setting(settings_key, {'output_dir': str(out)})
                self.storage.add_media_task(task_id, kind, 'format', {}, str(self.root))
                self.storage.claim_media_task(task_id)
                field = 'files' if kind == 'pdf' else 'results'
                self.storage.finish_media_task(task_id, result={field: [{'path': str(source)}]})
                _, saved = self.api.handle('POST', f'/api/media-tasks/{task_id}/files/0/save', {}, {})
                target = Path(saved['path'])
                self.assertEqual(target.parent, out.resolve())
                self.assertEqual(target.read_bytes(), b'result')
                self.assertEqual((out / name).read_bytes(), b'existing')
                self.storage.set_setting(settings_key, {'output_dir': str(self.root)})
                _, existing = self.api.handle('POST', f'/api/media-tasks/{task_id}/files/0/save', {}, {})
                self.assertEqual(Path(existing['path']), source.resolve())

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.storage = Storage(str(self.root / 'vigil.db'))
        self.addCleanup(self.storage.close)
        self.api = Api(self.storage, None, None)
        self.addCleanup(self.api._media_tasks.shutdown)

    def wait_for(self, job_id, status):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            row = self.storage.get_media_task(job_id)
            if row and row['status'] == status:
                return row
            time.sleep(0.01)
        self.fail(f'{job_id} did not transition to {status}')

    def test_pdf_password_never_persisted_and_retry_accepts_replacement(self):
        body = {'tool': 'unlock', 'paths': ['sample.pdf'], 'options': {'password': 'original-secret'}}
        with patch('vigil.tools.pdf_tools.run', side_effect=[ValueError('bad password'), {'files': []}]) as run:
            _, first = self.api.handle('POST', '/api/pdfs/process', {}, body)
            failed = self.wait_for(first['job_id'], 'error')
            self.assertNotIn('original-secret', repr(failed['request']))
            retry_url = f"/api/media-tasks/{first['job_id']}/retry"
            with self.assertRaises(ApiError):
                self.api.handle('POST', retry_url, {}, {})
            _, second = self.api.handle('POST', retry_url, {}, {'password': 'replacement'})
            self.wait_for(second['job_id'], 'done')
            _, repeated = self.api.handle('POST', retry_url, {}, {})
            self.assertEqual(repeated['job_id'], second['job_id'])
            self.assertEqual(run.call_args.args[0]['options']['password'], 'replacement')
            _, listed = self.api.handle('GET', '/api/media-tasks', {}, {})
            self.assertEqual(len(listed['items']), 2)
            self.assertNotIn('replacement', repr(listed))

    def test_queued_job_is_cancellable_without_calling_its_worker(self):
        runner = MediaTaskRunner(self.storage, max_workers=1)
        self.addCleanup(runner.shutdown)
        working, release = threading.Event(), threading.Event()

        def block(progress):
            working.set()
            release.wait(3)
            progress(42)
            return {'count': 0}

        try:
            runner.submit(MediaWork('a', 'audio', 'test', {}, ''), block)
            self.assertTrue(working.wait(2))
            runner.submit(MediaWork('b', 'pdf', 'test', {}, ''), lambda _: self.fail('cancelled worker ran'))
            self.assertTrue(runner.cancel('b'))
            release.set()
            self.wait_for('a', 'done')
            self.assertEqual(self.storage.get_media_task('b')['status'], 'cancelled')
        finally:
            release.set()

    def test_list_filters_by_kind_and_rejects_invalid_kind(self):
        self.api._media_tasks.ensure_ready()
        for idx, kind in enumerate(('image', 'audio', 'video', 'pdf')):
            uid = f'{idx:032x}'
            self.storage.add_media_task(uid, kind, 'export', {}, str(self.root))
            self.storage.claim_media_task(uid)
            self.storage.finish_media_task(uid, result={'results': []})
        _, only_images = self.api.handle('GET', '/api/media-tasks', {'kind': ['image']}, {})
        self.assertEqual(only_images['total'], 1)
        self.assertEqual(only_images['items'][0]['kind'], 'image')
        with self.assertRaises(ApiError) as err:
            self.api.handle('GET', '/api/media-tasks', {'kind': ['unknown']}, {})
        self.assertEqual(err.exception.status, 400)

    def test_image_draft_effect_and_zip_and_folder_details(self):
        self.api._media_tasks.ensure_ready()
        session_dir = self.root / 'tmp' / 'image-work' / ('1' * 32)
        session_dir.mkdir(parents=True)
        ref = '2' * 32
        (session_dir / f'{ref}.source').write_bytes(b'png-bytes')
        effect_id = '3' * 32
        self.storage.add_media_task(effect_id, 'image', 'cutout', {}, str(session_dir))
        self.storage.claim_media_task(effect_id)
        self.storage.finish_media_task(effect_id, result={'results': [{'ref': ref, 'name': 'portrait.png'}]})

        _, detail = self.api.handle('GET', f'/api/media-tasks/{effect_id}', {}, {})
        self.assertEqual(detail['output_dir'], '')
        self.assertTrue(detail['can_save_all'])
        self.assertEqual(len(detail['files']), 1)
        self.assertTrue(detail['files'][0]['available'])
        self.assertFalse(detail['files'][0]['openable'])
        self.assertEqual(detail['files'][0]['name'], 'portrait.png')

        out_dir = self.root / 'saved-images'
        self.storage.set_setting('images', {'output_dir': str(out_dir)})
        _, saved_one = self.api.handle('POST', f'/api/media-tasks/{effect_id}/files/0/save', {}, {})
        self.assertEqual(Path(saved_one['path']).name, 'portrait.png')
        self.assertEqual(Path(saved_one['path']).read_bytes(), b'png-bytes')

        bulk_dir = self.root / 'bulk-save'
        _, saved_all = self.api.handle('POST', f'/api/media-tasks/{effect_id}/save', {}, {'target_dir': str(bulk_dir)})
        self.assertEqual(saved_all['saved'][0]['name'], 'portrait.png')
        self.assertEqual((bulk_dir / 'portrait.png').read_bytes(), b'png-bytes')

        # ZIP export inside tmp uses friendly download name
        zip_id = '4' * 32
        zip_file = session_dir / f'{zip_id}.zip'
        zip_file.write_bytes(b'PK-zip-bytes')
        self.storage.add_media_task(zip_id, 'image', 'export', {}, str(session_dir))
        self.storage.claim_media_task(zip_id)
        self.storage.finish_media_task(zip_id, result={'results': [{'name': 'daymark-images-2027-01-02.zip', 'path': str(zip_file)}]})
        _, saved_zip = self.api.handle('POST', f'/api/media-tasks/{zip_id}/files/0/save', {}, {})
        self.assertEqual(Path(saved_zip['path']).name, 'daymark-images-2027-01-02.zip')

        # Folder export outside tmp exposes output_dir and disables redundant save-all
        folder_id = '5' * 32
        export_dir = self.root / 'exported-folder'
        export_dir.mkdir()
        img_out = export_dir / 'photo.jpg'
        img_out.write_bytes(b'jpg-bytes')
        self.storage.add_media_task(folder_id, 'image', 'export', {}, str(export_dir))
        self.storage.claim_media_task(folder_id)
        self.storage.finish_media_task(folder_id, result={'results': [{'name': 'photo.jpg', 'path': str(img_out)}]})
        _, folder_detail = self.api.handle('GET', f'/api/media-tasks/{folder_id}', {}, {})
        self.assertEqual(Path(folder_detail['output_dir']), export_dir.resolve())
        self.assertFalse(folder_detail['can_save_all'])
        self.assertTrue(folder_detail['files'][0]['openable'])
