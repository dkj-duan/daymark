"""本地视频流式预览 + 客户端中断连接（WinError 10053）不应当 500。"""
import http.client
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.app import Handler, VigilApp, VigilServer
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class ClientAbortTest(unittest.TestCase):
    def test_is_client_abort_codes(self):
        self.assertTrue(Handler._is_client_abort(ConnectionResetError()))
        self.assertTrue(Handler._is_client_abort(ConnectionAbortedError()))
        self.assertTrue(Handler._is_client_abort(BrokenPipeError()))
        win = OSError(10053, "aborted")
        win.winerror = 10053
        self.assertTrue(Handler._is_client_abort(win))
        self.assertFalse(Handler._is_client_abort(ValueError("nope")))


class VideoFileHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.vpath = os.path.join(cls.d, "clip.mp4")
        # 最小伪 mp4 头 + 若干字节（接口只看扩展名/大小/Range）
        with open(cls.vpath, "wb") as f:
            f.write(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 4096)
        cls.storage = Storage(os.path.join(cls.d, "vigil.db"))
        cls.notifier = Notifier(cls.storage)
        cls.scheduler = Scheduler(cls.storage, cls.notifier, threading.Event())
        cls.app = VigilApp(cls.storage, cls.scheduler, cls.notifier, self_port=0)
        cls.server = VigilServer(("127.0.0.1", 0), cls.app)
        cls.host, cls.port = cls.server.server_address
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.scheduler.stop()
        cls.storage.close()

    def _get(self, path, headers=None, timeout=5):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=timeout)
        conn.request("GET", path, headers=headers or {})
        r = conn.getresponse()
        data = r.read()
        status, hdrs = r.status, dict(r.getheaders())
        conn.close()
        return status, hdrs, data

    def test_record_preview_by_library_id_only(self):
        with tempfile.TemporaryDirectory() as custom:
            path = os.path.join(custom, "take.mp4")
            with open(path, "wb") as f:
                f.write(b"0123456789")
            self.storage.add_capture("take.mp4", path, 10, 1000)
            status, headers, data = self._get("/api/record/file?id=take.mp4",
                                              {"Range": "bytes=2-5"})
            self.assertEqual((status, data), (206, b"2345"))
            self.assertEqual(headers["Content-Range"], "bytes 2-5/10")
            self.assertEqual(self._get("/api/record/file?path=take.mp4")[0], 404)
        self.assertEqual(self._get("/api/record/file?id=take.mp4")[0], 404)

    def test_video_full_get(self):
        from urllib.parse import quote
        q = quote(self.vpath, safe="")
        st, h, data = self._get(f"/api/videos/file?path={q}")
        self.assertEqual(st, 200)
        self.assertEqual(h.get("Content-Type"), "video/mp4")
        self.assertEqual(h.get("Accept-Ranges"), "bytes")
        self.assertEqual(int(h.get("Content-Length")), os.path.getsize(self.vpath))
        self.assertTrue(data.startswith(b"\x00\x00\x00\x18"))

    def test_video_range_206(self):
        from urllib.parse import quote
        q = quote(self.vpath, safe="")
        st, h, data = self._get(f"/api/videos/file?path={q}",
                                headers={"Range": "bytes=0-15"})
        self.assertEqual(st, 206)
        self.assertEqual(len(data), 16)
        self.assertIn("Content-Range", h)

    def test_video_missing_404(self):
        from urllib.parse import quote
        q = quote(os.path.join(self.d, "nope.mp4"), safe="")
        st, _, data = self._get(f"/api/videos/file?path={q}")
        self.assertEqual(st, 404)
        self.assertIn(b"error", data)

    def test_video_bad_range_400(self):
        from urllib.parse import quote
        q = quote(self.vpath, safe="")
        st, _, _ = self._get(f"/api/videos/file?path={q}",
                             headers={"Range": "bytes=abc-def"})
        self.assertEqual(st, 400)


class VideoImportHttpTest(unittest.TestCase):
    """WebView2 拖放无 file.path → POST 裸字节换回本机绝对路径。"""

    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.storage = Storage(os.path.join(cls.d, "vigil.db"))
        cls.notifier = Notifier(cls.storage)
        cls.scheduler = Scheduler(cls.storage, cls.notifier, threading.Event())
        cls.app = VigilApp(cls.storage, cls.scheduler, cls.notifier, self_port=0)
        cls.server = VigilServer(("127.0.0.1", 0), cls.app)
        cls.host, cls.port = cls.server.server_address
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.scheduler.stop()
        cls.storage.close()

    def _put(self, path, data: bytes):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        conn.request("POST", path, body=data,
                     headers={"Content-Type": "application/octet-stream",
                              "Content-Length": str(len(data))})
        r = conn.getresponse()
        body = r.read()
        status = r.status
        conn.close()
        import json
        return status, json.loads(body.decode("utf-8") or "{}")

    def test_import_returns_abs_path_under_tmp(self):
        from urllib.parse import quote
        import tempfile
        payload = b"\x00\x00\x00\x18ftypmp42" + b"x" * 64
        name = quote("drop-clip.mp4", safe="")
        st, d = self._put(f"/api/videos/import?name={name}", payload)
        self.assertEqual(st, 200)
        p = d["path"]
        self.assertTrue(os.path.isabs(p))
        self.assertTrue(p.lower().endswith(".mp4"))
        # 不写入 data/videos/_import，改系统临时目录
        self.assertIn("vigil-import", p.replace("\\", "/"))
        self.assertNotIn("/videos/_import", p.replace("\\", "/").lower())
        with open(p, "rb") as f:
            self.assertEqual(f.read(), payload)

    def test_import_rejects_bad_ext(self):
        from urllib.parse import quote
        st, d = self._put(f"/api/videos/import?name={quote('x.txt', safe='')}", b"abc")
        self.assertEqual(st, 400)
        self.assertIn("error", d)

    def test_import_allows_cover_image(self):
        from urllib.parse import quote
        st, d = self._put(
            f"/api/videos/import?name={quote('cover.jpg', safe='')}",
            b"\xff\xd8\xff\xd0")
        self.assertEqual(st, 200)
        self.assertTrue(d["path"].lower().endswith(".jpg"))

    def test_import_rejects_path_traversal_name(self):
        from urllib.parse import quote
        st, d = self._put(
            f"/api/videos/import?name={quote('../evil.mp4', safe='')}", b"abc")
        # basename 后仍是 evil.mp4，应成功且落在临时导入目录
        if st == 200:
            self.assertNotIn("..", d["path"])
            self.assertIn("vigil-import", d["path"].replace("\\", "/"))
        else:
            self.assertEqual(st, 400)


if __name__ == "__main__":
    unittest.main()
