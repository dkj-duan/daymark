"""数据迁移与备份的行为测试，标记始终留在测试替身里。"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from vigil import memory_tools
from vigil.api.app import AppApiMixin
from vigil.storage import Storage


class DataMoveTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / 'source'
        self.source.mkdir()
        self.target = self.root / 'target'
        self.storage = Storage(str(self.source / 'vigil.db'))
        self.addCleanup(self.storage.close)
        self.api = AppApiMixin()
        self.api.storage = self.storage
        self.api.restart_callback = None

    def test_move_keeps_memory_and_rebases_managed_recordings(self):
        frame_rel = 'frames/202612/fixture.jpg'
        frame = self.source / 'memory' / frame_rel
        frame.parent.mkdir(parents=True)
        frame.write_bytes(b'frame')
        frame_id = self.storage.add_screen_frame(1, '2026-12-02', 'app', '', frame_rel, '')
        recording = self.source / 'records' / 'fixture.mp4'
        recording.parent.mkdir()
        recording.write_bytes(b'video')
        self.storage.add_capture(recording.name, str(recording), 5, 1000)
        with patch('vigil.storage.write_data_dir_marker') as marker:
            code, response = self.api.move_data_dir(None, {}, {'target': str(self.target)})
        self.assertEqual((code, response['ok']), (200, True))
        marker.assert_called_once_with(str(self.target))
        copied = Storage(str(self.target / 'vigil.db'))
        try:
            self.assertEqual(Path(memory_tools.frame_abspath(copied, frame_id)).read_bytes(), b'frame')
            self.assertEqual(Path(copied.get_capture(recording.name)['path']).read_bytes(), b'video')
            self.assertEqual(Path(copied.get_capture(recording.name)['path']).parent, self.target / 'records')
        finally:
            copied.close()

    def test_failed_copy_leaves_target_and_marker_untouched(self):
        from vigil.api.common import ApiError

        self.target.mkdir()
        with patch('vigil.storage.write_data_dir_marker') as marker, \
                patch.object(self.storage, 'backup_to', side_effect=OSError('写入失败')):
            with self.assertRaises(ApiError):
                self.api.move_data_dir(None, {}, {'target': str(self.target)})
        marker.assert_not_called()
        self.assertEqual(list(self.target.iterdir()), [])

    def test_weekly_backup_includes_images_and_ignores_runtime_data(self):
        from vigil.data_snapshots import MANIFEST, scheduled_backup

        clip = self.source / 'clipboard' / 'fixture.png'
        clip.parent.mkdir()
        clip.write_bytes(b'clipboard')
        self.storage.add_clipboard_item('image', '', 'clipboard/fixture.png')
        tmp = self.source / 'tmp'
        tmp.mkdir()
        (tmp / 'unfinished.part').write_bytes(b'partial')
        backup = scheduled_backup(self.storage)
        self.assertEqual((backup / 'clipboard' / clip.name).read_bytes(), b'clipboard')
        self.assertTrue((backup / MANIFEST).is_file())
        self.assertFalse((backup / 'tmp').exists())
        self.assertFalse((backup / 'backups').exists())
        self.assertIsNone(scheduled_backup(self.storage))

    def test_backup_preview_and_restore_rejects_corrupt_file(self):
        from vigil.data_snapshots import SnapshotError, preview_backup, restore_backup, scheduled_backup

        recording = self.source / 'records' / 'clip.mp4'
        recording.parent.mkdir()
        recording.write_bytes(b'video')
        self.storage.add_capture(recording.name, str(recording), 5, 1000)
        backup = scheduled_backup(self.storage)
        self.assertTrue(preview_backup(self.storage, backup.name)['can_restore'])

        restore_backup(self.storage, backup.name, str(self.target))
        copied = Storage(str(self.target / 'vigil.db'))
        try:
            copied_path = Path(copied.get_capture(recording.name)['path'])
            self.assertEqual(copied_path, self.target / 'records' / recording.name)
            self.assertEqual(copied_path.read_bytes(), b'video')
        finally:
            copied.close()

        (backup / 'records' / recording.name).write_bytes(b'wrong')
        check = preview_backup(self.storage, backup.name)
        self.assertFalse(check['can_restore'])
        self.assertEqual(check['problems'], ['records/clip.mp4'])
        with self.assertRaises(SnapshotError):
            restore_backup(self.storage, backup.name, str(self.root / 'invalid'))
        self.assertFalse((self.root / 'invalid').exists())

    def test_restore_relocates_media_results_and_managed_settings(self):
        from vigil.data_snapshots import restore_backup, scheduled_backup

        video_dir = self.source / 'videos'
        video_dir.mkdir()
        result = video_dir / 'result.mp4'
        result.write_bytes(b'video')
        external = str(self.root / 'external.mp4')
        self.storage.set_setting('videos', {'output_dir': str(video_dir)})
        self.storage.add_media_task('sample', 'video', 'compress',
                                    {'srcs': [str(result), external], 'target_dir': str(video_dir)},
                                    str(video_dir))
        self.storage.claim_media_task('sample')
        self.storage.finish_media_task('sample', result={'results': [{'path': str(result)}]})
        backup = scheduled_backup(self.storage)
        restore_backup(self.storage, backup.name, str(self.target))
        copied = Storage(str(self.target / 'vigil.db'))
        try:
            task = copied.get_media_task('sample')
            self.assertEqual(Path(task['path']), self.target / 'videos')
            expected = str(self.target / 'videos' / 'result.mp4')
            self.assertEqual(task['request']['srcs'], [expected, external])
            self.assertEqual(task['result']['results'][0]['path'], expected)
            self.assertEqual(Path(expected).read_bytes(), b'video')
            self.assertEqual(copied.get_setting('videos')['output_dir'], str(self.target / 'videos'))
        finally:
            copied.close()
