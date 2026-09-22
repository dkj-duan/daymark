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

    # 注意：不要在这里加 move_data_dir 的测试——那个接口会把目标目录写进
    # %APPDATA%/vigil/data_location.txt 全局标记，跑一次测试就会把用户
    # 桌面端的下次启动数据目录改写成测试临时目录。


if __name__ == "__main__":
    unittest.main()


# ---------- 大图默认转 WebP（尺寸保持原图不变） ----------

try:
    import io
    from PIL import Image as _PILImage
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

_TH = 512 * 1024  # 与 WEBP_MIN_BYTES 对齐的阈值


def _png(w=1400, h=900):
    im = _PILImage.effect_noise((w, h), 64)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    data = buf.getvalue()
    return data + b"\0" * max(0, _TH + 1024 - len(data))  # 不足阈值补零越过门槛


def _jpeg():
    im = _PILImage.effect_noise((1400, 900), 64)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    data = buf.getvalue()
    return data + b"\0" * max(0, _TH + 1024 - len(data))


@unittest.skipUnless(HAS_PIL, "需要 Pillow")
class WebpConvertTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.s = Storage(os.path.join(self.d, "vigil.db"))

    def tearDown(self):
        self.s.close()

    def _blob_path(self, blob):
        return notes_mod.safe_abspath(notes_mod.data_dir_of(self.s), blob["rel_path"])

    def test_large_png_converts_keeps_dimensions(self):
        raw = _png()
        blob, created = notes_mod.ingest_bytes(self.s, raw, "照片.png")
        self.assertTrue(created)
        self.assertEqual(blob["mime"], "image/webp")
        self.assertEqual(blob["ext"], ".webp")
        self.assertLess(blob["size"], len(raw))          # 体积确实变小
        with _PILImage.open(self._blob_path(blob)) as im:
            self.assertEqual(im.size, (1400, 900))       # 尺寸像素与原图一致
            self.assertEqual(im.format, "WEBP")

    def test_large_jpeg_converts(self):
        blob, _ = notes_mod.ingest_bytes(self.s, _jpeg(), "p.jpg")
        self.assertEqual(blob["mime"], "image/webp")
        self.assertEqual(blob["ext"], ".webp")

    def test_small_png_untouched(self):
        im = _PILImage.new("RGB", (64, 64), (200, 30, 30))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        blob, _ = notes_mod.ingest_bytes(self.s, buf.getvalue(), "small.png")
        self.assertEqual(blob["mime"], "image/png")
        self.assertEqual(blob["ext"], ".png")

    def test_gif_untouched(self):
        im = _PILImage.new("P", (800, 600))
        buf = io.BytesIO()
        im.save(buf, "GIF")
        data = buf.getvalue() + b"\0" * (_TH + 1024)
        blob, _ = notes_mod.ingest_bytes(self.s, data, "ani.gif")
        self.assertEqual(blob["mime"], "image/gif")      # 动图不转，避免丢帧
        self.assertEqual(blob["ext"], ".gif")

    def test_corrupt_large_png_falls_back_to_original(self):
        raw = b"\x89PNG\r\n\x1a\n" + os.urandom(_TH + 1024)  # 头合法、身体是垃圾
        blob, _ = notes_mod.ingest_bytes(self.s, raw, "bad.png")
        self.assertEqual(blob["mime"], "image/png")      # 转换失败回退原图
        self.assertEqual(blob["ext"], ".png")
        with open(self._blob_path(blob), "rb") as f:
            self.assertEqual(f.read(), raw)              # 字节原样保留

    def test_ingest_path_converts_keeps_user_file(self):
        src = os.path.join(self.d, "src.png")
        raw = _png()
        with open(src, "wb") as f:
            f.write(raw)
        blob, _ = notes_mod.ingest_path(self.s, src, "设计稿.png")
        self.assertEqual(blob["mime"], "image/webp")     # 入库的是转换产物
        self.assertEqual(blob["ext"], ".webp")
        with open(src, "rb") as f:
            self.assertEqual(f.read(), raw)              # 用户原始文件一个字节不动
