"""小说封面：上传 → 落盘 → 换封面删旧文件 → 移除清空；URL/类型/防穿越契约。

图片本体的服务走 app.py 的流分支（GET /api/novels/<uid>/cover →
web_streams._novel_cover），这里覆盖它的两个纯函数（content-type / 扩展名判定）
与 `novel_cover_file` 的路径安全。
"""
import base64
import os
import shutil
import tempfile
import threading
import unittest

from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage

# 真图不必真：解码只认文件头，Pillow 打不开时会原样落盘（缺 Pillow 也一样）
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG_BYTES = b"\xff\xd8\xff" + b"\x00" * 64


class NovelCoverTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vigil-cover-")
        self.storage = Storage(os.path.join(self.tmp, "vigil.db"))
        self.stop = threading.Event()
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   self.stop)
        self.api = Api(self.storage, self.scheduler, Notifier(self.storage))
        _st, d = self.api.handle("POST", "/api/novels", {}, {"title": "书"})
        self.uid = d["novel"]["uid"]
        self.covers = os.path.join(self.tmp, "novels", "covers")

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _upload(self, data=PNG_BYTES, ext="png"):
        img = f"data:image/{ext};base64," + base64.b64encode(data).decode()
        return self.api.handle("POST", f"/api/novels/{self.uid}/cover", {},
                               {"image": img})

    def test_upload_sets_cover_and_writes_file(self):
        st, d = self._upload()
        self.assertEqual(st, 200)
        cover = d["novel"]["cover"]
        self.assertTrue(cover.startswith("cover-"))
        self.assertTrue(cover.endswith(".png"))
        path = os.path.join(self.covers, cover)
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(self.api.novel_cover_file(d["novel"]), path)

    def test_replace_removes_old_file(self):
        _st, d1 = self._upload()
        _st, d2 = self._upload(JPEG_BYTES, "jpeg")
        self.assertNotEqual(d1["novel"]["cover"], d2["novel"]["cover"])
        self.assertTrue(d2["novel"]["cover"].endswith(".jpg"))
        self.assertEqual(os.listdir(self.covers),
                         [d2["novel"]["cover"]])      # 旧文件不残留

    def test_delete_clears_column_and_file(self):
        self._upload()
        st, d = self.api.handle("DELETE", f"/api/novels/{self.uid}/cover", {},
                                None)
        self.assertEqual(st, 200)
        self.assertEqual(d["novel"]["cover"], "")
        self.assertEqual(os.listdir(self.covers), [])

    def test_rejects_bad_payload(self):
        cases = [
            {},                                                     # 没图
            {"image": "not-a-data-url"},                            # 解不出图
            {"image": base64.b64encode(b"hello world").decode()},   # 不是图片
        ]
        for body in cases:
            with self.assertRaises(ApiError):
                self.api.handle("POST", f"/api/novels/{self.uid}/cover", {}, body)

    def test_missing_novel_is_404(self):
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/novels/nope-nope-nope/cover", {},
                            {"image": base64.b64encode(PNG_BYTES).decode()})

    def test_cover_path_blocks_traversal(self):
        self.assertEqual(self.api.novel_cover_file({"cover": "../secret.png"}), "")
        self.assertEqual(self.api.novel_cover_file({"cover": "a/b.png"}), "")
        self.assertEqual(self.api.novel_cover_file({"cover": ".hidden"}), "")
        self.assertEqual(self.api.novel_cover_file({"cover": ""}), "")
        self.assertEqual(self.api.novel_cover_file(None), "")

    def test_cover_type_detection(self):
        from vigil.api_novels import cover_ctype_of, cover_ext_of
        self.assertEqual(cover_ctype_of(PNG_BYTES), "image/png")
        self.assertEqual(cover_ctype_of(JPEG_BYTES), "image/jpeg")
        self.assertEqual(cover_ctype_of(b"RIFF\x00\x00\x00\x00WEBPVP8 "),
                         "image/webp")
        self.assertEqual(cover_ctype_of(b"GIF89a" + b"\x00" * 8), "image/gif")
        self.assertEqual(cover_ext_of(b"hello world"), "")

    def test_cover_survives_novel_update_and_list(self):
        self._upload()
        _st, d = self.api.handle("PUT", f"/api/novels/{self.uid}", {},
                                 {"synopsis": "总纲"})
        self.assertTrue(d["novel"]["cover"])
        _st, lst = self.api.handle("GET", "/api/novels", {}, None)
        row = [n for n in lst["items"] if n["uid"] == self.uid][0]
        self.assertTrue(row["cover"])


if __name__ == "__main__":
    unittest.main()
