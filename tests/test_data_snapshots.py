"""数据迁移与备份的行为测试，标记始终留在测试替身里。"""
from datetime import datetime
import os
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

    def test_weekly_backup_restores_database_without_copying_files(self):
        from vigil.data_snapshots import DATABASE, MANIFEST, preview_backup, restore_backup, scheduled_backup

        clip = self.source / 'clipboard' / 'fixture.png'
        clip.parent.mkdir()
        clip.write_bytes(b'clipboard')
        self.storage.add_clipboard_item('image', '', 'clipboard/fixture.png')
        note = self.storage.add_note(title='测试笔记', body='恢复正文')
        recording = self.source / 'records' / 'clip.mp4'
        recording.parent.mkdir()
        recording.write_bytes(b'video')
        self.storage.add_capture(recording.name, str(recording), 5, 1000)
        tmp = self.source / 'tmp'
        tmp.mkdir()
        (tmp / 'unfinished.part').write_bytes(b'partial')
        backup = scheduled_backup(self.storage)
        self.assertEqual({p.name for p in backup.iterdir()}, {DATABASE, MANIFEST})
        self.assertIsNone(scheduled_backup(self.storage))

        preview = preview_backup(self.storage, backup.name)
        self.assertTrue(preview['can_restore'])
        self.assertTrue(preview['database_only'])
        result = restore_backup(self.storage, backup.name, str(self.target))
        self.assertTrue(result['database_only'])
        self.assertEqual({p.name for p in self.target.iterdir()}, {DATABASE})
        copied = Storage(str(self.target / DATABASE))
        try:
            self.assertEqual(copied.get_note(note['uid'])['body'], '恢复正文')
            self.assertEqual(Path(copied.get_capture(recording.name)['path']), self.target / 'records' / recording.name)
        finally:
            copied.close()

    def test_weekly_backup_replaces_history_only_after_success(self):
        from vigil.data_snapshots import list_backups, scheduled_backup

        with patch('vigil.data_snapshots.datetime') as clock:
            clock.now.return_value = datetime(2026, 1, 1)
            old_backup = scheduled_backup(self.storage)
            clock.now.return_value = datetime(2026, 1, 8)
            os.utime(old_backup, (1, 1))
            with patch.object(self.storage, 'backup_to', side_effect=OSError('写入失败')):
                with self.assertRaises(OSError):
                    scheduled_backup(self.storage)
            self.assertEqual([row['id'] for row in list_backups(self.storage)], [old_backup.name])

            new_backup = scheduled_backup(self.storage, keep=1)

        self.assertEqual([row['id'] for row in list_backups(self.storage)], [new_backup.name])
        self.assertFalse(old_backup.exists())

    def test_backup_preview_and_restore_rejects_corrupt_file(self):
        from vigil.data_snapshots import SnapshotError, _write_snapshot, preview_backup, restore_backup

        recording = self.source / 'records' / 'clip.mp4'
        recording.parent.mkdir()
        recording.write_bytes(b'video')
        self.storage.add_capture(recording.name, str(recording), 5, 1000)
        backup = self.source / 'backups' / 'vigil-20260101-000000'
        _write_snapshot(self.storage, backup, is_move=False)
        preview = preview_backup(self.storage, backup.name)
        self.assertTrue(preview['can_restore'])
        self.assertFalse(preview['database_only'])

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
        from vigil.data_snapshots import _write_snapshot, restore_backup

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
        backup = self.source / 'backups' / 'vigil-20260101-000000'
        _write_snapshot(self.storage, backup, is_move=False)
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
