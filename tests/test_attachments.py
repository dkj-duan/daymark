"""附件队列：上传退避重试、下载校验、进度按字节、断点信息。全部走内存云。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_cloud import MemoryCloud
from vigil import notes as notes_mod
from vigil import sync as sync_mod
from vigil.cloud import CloudError
from vigil.storage import Storage, now_ms


class AttachmentQueueTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.s = Storage(os.path.join(self.d, "vigil.db"))
        self.s.set_setting("sync", {"enabled": True, "bucket": "bk",
                                    "access_key_id": "a", "access_key_secret": "b",
                                    "space_id": "sp", "image_pull_max_mb": 20})
        self.cloud = MemoryCloud()
        self.cfg = sync_mod.settings(self.s)

    def tearDown(self):
        self.s.close()

    def _note_with_file(self, data: bytes, name="f.bin"):
        n = self.s.add_note(title="n")
        blob, _ = notes_mod.ingest_bytes(self.s, data, name)
        self.assertEqual(blob["download_state"], "present")   # 本机摄取即视为已在本地
        self.s.add_attachment(n["uid"], blob["sha256"], name=name)
        return n, blob

    def test_upload_then_remote(self):
        _, blob = self._note_with_file(b"upload-me" * 100)
        res = sync_mod.process_upload_queue(self.s, self.cloud, self.cfg)
        self.assertEqual(res["uploaded"], 1)
        b = self.s.get_blob(blob["sha256"])
        self.assertEqual(b["upload_state"], "remote")
        self.assertIn(f"/files/{blob['sha256'][:2]}/", b["remote_key"])
        # 云端字节一致
        key = sync_mod.file_key(self.cfg, blob["sha256"])
        self.assertEqual(self.cloud.store[key], b"upload-me" * 100)

    def test_upload_fail_backoff_then_recover(self):
        _, blob = self._note_with_file(b"data")
        cloud = MemoryCloud(fail_next=[("resumable_upload", CloudError("超时"))])
        res = sync_mod.process_upload_queue(self.s, cloud, self.cfg)
        self.assertEqual(res["upload_failed"], 1)
        b = self.s.get_blob(blob["sha256"])
        self.assertEqual(b["upload_state"], "error")
        self.assertEqual(b["attempts"], 1)
        self.assertGreater(b["next_at"], now_ms())
        # 退避期内不再入队
        self.assertEqual(self.s.pending_upload_blobs(), [])
        # 到点后重试成功
        self.s._db.execute("UPDATE blobs SET next_at = 0")
        self.s._db.commit()
        res2 = sync_mod.process_upload_queue(self.s, self.cloud, self.cfg)
        self.assertEqual(res2["uploaded"], 1)
        self.assertEqual(self.s.get_blob(blob["sha256"])["upload_state"], "remote")

    def test_download_verifies_sha256(self):
        _, blob = self._note_with_file(b"video-bytes")
        sync_mod.process_upload_queue(self.s, self.cloud, self.cfg)
        # 模拟另一台设备：字节丢了，等待拉取
        full = notes_mod.blob_abspath(self.s, blob["rel_path"])
        os.remove(full)
        self.s.set_blob_download(blob["sha256"], "pending")
        res = sync_mod.process_download_queue(self.s, self.cloud, self.cfg)
        self.assertEqual(res["downloaded"], 1)
        self.assertEqual(self.s.get_blob(blob["sha256"])["download_state"], "present")
        with open(full, "rb") as f:
            self.assertEqual(f.read(), b"video-bytes")

    def test_download_rejects_corrupted(self):
        _, blob = self._note_with_file(b"good-bytes")
        sync_mod.process_upload_queue(self.s, self.cloud, self.cfg)
        full = notes_mod.blob_abspath(self.s, blob["rel_path"])
        os.remove(full)
        # 云端字节被篡改
        key = sync_mod.file_key(self.cfg, blob["sha256"])
        self.cloud.store[key] = b"bad-bytes!"
        self.s.set_blob_download(blob["sha256"], "requested")
        res = sync_mod.process_download_queue(self.s, self.cloud, self.cfg)
        self.assertEqual(res["download_failed"], 1)
        self.assertEqual(self.s.get_blob(blob["sha256"])["download_state"], "error")
        self.assertIn("校验", self.s.get_blob(blob["sha256"])["last_error"])
        self.assertFalse(os.path.isfile(full))     # 坏文件绝不进正式区
        self.assertEqual(os.listdir(notes_mod.tmp_dir(self.s)), [])  # .part 清掉

    def test_progress_by_bytes(self):
        _, blob = self._note_with_file(b"x" * (300 * 1024))   # 300KB
        sync_mod.process_upload_queue(self.s, self.cloud, self.cfg)
        self.assertGreater(sync_mod.get_progress()["bytes_total"], 0)

    def test_unreferenced_blob_not_uploaded(self):
        """没有任何附件引用的 blob 不占上行流量。"""
        blob, _ = notes_mod.ingest_bytes(self.s, b"orphan", "o.bin")
        res = sync_mod.process_upload_queue(self.s, self.cloud, self.cfg)
        self.assertEqual(res.get("uploaded", 0), 0)
        self.assertEqual(self.s.get_blob(blob["sha256"])["upload_state"], "local")

    def test_move_data_dir_copies_notes(self):
        """换数据目录必须把 notes/ 等子目录带上（老逻辑只迁 DB 是坑）。"""
        import json
        import urllib.request
        n, blob = self._note_with_file(b"keep-me")
        # 直接调 Api（不发 HTTP）
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        import threading
        notifier = Notifier(self.s)
        sched = Scheduler(self.s, notifier, threading.Event())
        api = Api(self.s, sched, notifier)
        target = os.path.join(self.d, "moved")
        os.makedirs(target)
        req = urllib.request.Request("http://x/api/data-dir/move", method="POST",
                                     data=json.dumps({"target": target}).encode(),
                                     headers={"Content-Type": "application/json"})
        # data-dir/move 会校验 monitor 数；直接调内部更直接
        status, d = api.move_data_dir(None, {}, {"target": target})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(d["copied"].get("notes", 0), 1)
        self.assertTrue(os.path.isfile(os.path.join(
            target, "notes", "files", blob["sha256"][:2], blob["sha256"][2:4],
            os.path.basename(blob["rel_path"]))))
        sched.stop()


if __name__ == "__main__":
    unittest.main()
