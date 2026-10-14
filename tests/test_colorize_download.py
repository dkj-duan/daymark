"""应用内下载上色模型：清单解析、本地下载与落盘校验。"""
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import colorizer as cz


class ColorizeDownloadTest(unittest.TestCase):
    def test_download_model_from_file_url(self):
        """file:// 直链下载 + sha256 校验 + 落到数据目录 bin/。"""
        import hashlib
        with tempfile.TemporaryDirectory() as td:
            payload = b"fake-onnx-bytes-" + os.urandom(32)
            src = os.path.join(td, "src.onnx")
            with open(src, "wb") as f:
                f.write(payload)
            digest = hashlib.sha256(payload).hexdigest()
            data_dir = os.path.join(td, "data")
            dest = cz.dest_model_path(data_dir)
            path = cz.download_model(
                "file:///" + src.replace("\\", "/"), sha256=digest,
                data_dir=data_dir)
            self.assertEqual(path, dest)
            self.assertTrue(os.path.isfile(dest))
            with open(dest, "rb") as f:
                self.assertEqual(f.read(), payload)
            st = cz.download_state()
            self.assertEqual(st["status"], "done")
            self.assertTrue(cz.available(data_dir) or not cz._onnx_ok())
            # SOURCE 留痕
            self.assertTrue(os.path.isfile(dest + ".SOURCE.txt"))

    def test_download_sha256_mismatch_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            src = os.path.join(td, "src.onnx")
            with open(src, "wb") as f:
                f.write(b"abc")
            with self.assertRaises(ValueError):
                cz.download_model(
                    "file:///" + src.replace("\\", "/"), sha256="0" * 64,
                    data_dir=os.path.join(td, "data"))
            self.assertEqual(cz.download_state()["status"], "error")

    def test_manifest_local_json(self):
        """本地清单文件可被 fetch_manifest 解析（file://）。"""
        import json
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "m.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"url": "http://example/x.onnx",
                           "sha256": "ab", "size": 1,
                           "license": "Apache-2.0"}, f)
            m = cz.fetch_manifest("file:///" + p.replace("\\", "/"))
            self.assertEqual(m["url"], "http://example/x.onnx")
            self.assertEqual(m["license"], "Apache-2.0")


if __name__ == "__main__":
    unittest.main()
