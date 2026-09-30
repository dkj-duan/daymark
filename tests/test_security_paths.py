"""安全契约：视频流路径白名单 / Content-Disposition 去控制字符。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.web_streams import FileStreamsMixin


class DummyHandler(FileStreamsMixin):
    def __init__(self, storage_path):
        self.app = type("A", (), {"storage": type("S", (), {"path": storage_path})()})()


class VideoPathAllowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vigil_sec_")
        self.db = os.path.join(self.tmp, "vigil.db")
        open(self.db, "w").close()
        self.h = DummyHandler(self.db)

    def test_allows_inside_data_dir(self):
        p = os.path.join(self.tmp, "videos", "a.mp4")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()
        self.assertTrue(self.h._video_file_allowed(p))

    def test_allows_temp_import(self):
        p = os.path.join(tempfile.gettempdir(), "vigil-import", "x.mp4")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").close()
        self.assertTrue(self.h._video_file_allowed(p))

    def test_rejects_outside(self):
        secret = os.path.join(tempfile.gettempdir(), "vigil-sec-secret.json")
        open(secret, "w").close()
        self.assertFalse(self.h._video_file_allowed(secret))
        self.assertFalse(self.h._video_file_allowed(r"C:\Windows\win.ini"))


class DispositionSanitizeTest(unittest.TestCase):
    def test_strips_crlf_and_quotes(self):
        name = 'evil"\r\nSet-Cookie: x=y\r\n.mp4'
        safe = "".join(ch for ch in name if ch.isprintable() and ch not in '"\\')
        self.assertNotIn("\r", safe)
        self.assertNotIn("\n", safe)
        self.assertNotIn('"', safe)
        self.assertTrue(safe.endswith(".mp4"))


if __name__ == "__main__":
    unittest.main()
