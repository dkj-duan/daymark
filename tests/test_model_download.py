"""ModelDownloader 状态机的特征测试：mark_failed 兜底语义。

下载线程的 except 兜底靠 mark_failed 把状态从 downloading 捞出来——
不兜的话 wrapper 在进入 download() 之前抛错（如清单没地址）会让界面
永远停在「正在下载」且没有任何错误出口。
"""
import hashlib
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools.model_download import ModelDownloader  # noqa: E402


class MarkFailedTest(unittest.TestCase):

    def test_mark_failed_pulls_state_out_of_downloading(self):
        dl = ModelDownloader("m.onnx", [], label="测试模型")
        dl.mark_started()
        self.assertEqual(dl.state()["status"], "downloading")
        dl.mark_failed("清单里没有可用下载地址")
        st = dl.state()
        self.assertEqual(st["status"], "error")
        self.assertIn("可用下载地址", st["error"])
        self.assertEqual(st["message"], st["error"])

    def test_mark_failed_empty_message_falls_back(self):
        dl = ModelDownloader("m.onnx", [], label="测试模型")
        dl.mark_failed("   ")
        self.assertEqual(dl.state()["error"], "下载失败")

    def test_mark_started_resets_previous_error(self):
        dl = ModelDownloader("m.onnx", [], label="测试模型")
        dl.mark_failed("上一轮失败")
        dl.mark_started()
        st = dl.state()
        self.assertEqual(st["status"], "downloading")
        self.assertEqual(st["error"], "")


class _ModelHandler(BaseHTTPRequestHandler):
    payload = b"onnx-model-payload-" * 128

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/redirect308":
            self.send_response(308)
            self.send_header("Location", "/ok.onnx")
            self.end_headers()
            return
        if self.path == "/badsha.onnx":
            body = b"wrong-bytes"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/ok.onnx":
            self.send_response(200)
            self.send_header("Content-Length", str(len(self.payload)))
            self.end_headers()
            self.wfile.write(self.payload)
            return
        self.send_response(404)
        self.end_headers()


class MultiSourceFallbackTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), _ModelHandler)
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()
        cls.sha = hashlib.sha256(_ModelHandler.payload).hexdigest()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.thread.join(timeout=5)

    def test_308_redirect_is_followed(self):
        with tempfile.TemporaryDirectory() as td:
            dl = ModelDownloader("m.onnx", [], label="测试模型")
            dest = os.path.join(td, "bin", "m.onnx")
            out = dl.download(dest, url=f"{self.base}/redirect308", sha256=self.sha)
            self.assertEqual(out, dest)
            with open(dest, "rb") as f:
                self.assertEqual(f.read(), _ModelHandler.payload)

    def test_falls_back_when_first_source_fails_or_sha_mismatch(self):
        for bad in (f"{self.base}/404.onnx", f"{self.base}/badsha.onnx"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as td:
                dl = ModelDownloader(
                    "m.onnx", [], label="测试模型",
                    default_sources=[bad, f"{self.base}/ok.onnx"],
                    default_sha256=self.sha)
                dest = os.path.join(td, "m.onnx")
                dl.download(dest)
                with open(dest, "rb") as f:
                    self.assertEqual(f.read(), _ModelHandler.payload)
                self.assertEqual(dl.state()["status"], "done")

    def test_all_sources_fail_sets_error_state(self):
        with tempfile.TemporaryDirectory() as td:
            dl = ModelDownloader(
                "m.onnx", [], label="测试模型",
                default_sources=[f"{self.base}/404.onnx"],
                default_sha256=self.sha)
            dest = os.path.join(td, "m.onnx")
            with self.assertRaises(Exception):
                dl.download(dest)
            self.assertFalse(os.path.exists(dest))
            self.assertEqual(dl.state()["status"], "error")


class VisionModelsTest(unittest.TestCase):
    def test_status_and_dest_under_data_dir(self):
        from vigil.tools import vision_models
        with tempfile.TemporaryDirectory() as td, \
                mock.patch("vigil.tools.cutout.model_path",
                           side_effect=lambda d="": (
                               os.path.join(d, "bin", "u2net_human_seg.onnx")
                               if d and os.path.isfile(os.path.join(d, "bin", "u2net_human_seg.onnx"))
                               else "")):
            st = vision_models.all_status(td)
            self.assertEqual(set(st), {"lama", "cutout", "enhance", "colorize"})
            self.assertEqual(
                vision_models.dest_model_path("lama", td),
                os.path.join(td, "bin", "lama_fp32.onnx"))
            self.assertFalse(st["cutout"]["installed"])
            os.makedirs(os.path.join(td, "bin"), exist_ok=True)
            with open(os.path.join(td, "bin", "u2net_human_seg.onnx"), "wb") as f:
                f.write(b"x")
            self.assertTrue(vision_models.is_installed("cutout", td))

    def test_api_rejects_unknown_model_and_starts_known(self):
        from vigil.api.images import ImagesApiMixin
        from vigil.tools import vision_models

        class _Api(ImagesApiMixin):
            def __init__(self, path):
                class _S:
                    pass
                self.storage = _S()
                self.storage.path = path

        with tempfile.TemporaryDirectory() as td:
            api = _Api(os.path.join(td, "vigil.db"))
            with self.assertRaises(Exception):
                api.images_models_download(None, None, {"model": "nope"})

            done = threading.Event()

            def _fake_download(key, url="", sha256="", data_dir="", progress_cb=None):
                p = vision_models.dest_model_path(key, data_dir)
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "wb") as f:
                    f.write(b"x")
                vision_models._DOWNLOADERS[key]._update(status="done", percent=100, error="")
                done.set()
                return p

            with mock.patch.object(vision_models, "download_model", side_effect=_fake_download), \
                    mock.patch.object(vision_models, "is_installed", return_value=False):
                code, resp = api.images_models_download(None, None, {"model": "enhance"})
                self.assertEqual(code, 200)
                self.assertTrue(resp["started"])
                self.assertTrue(done.wait(5))

    def test_packaging_slim_and_offline_full_contract(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "vigil_desktop.spec"), encoding="utf-8") as f:
            spec = f.read()
        self.assertNotIn("_binaries.append((_ff_exe, \"bin\"))", spec)
        self.assertIn('"yunet_face.onnx"]', spec)
        self.assertIn('PACK_MODE != "slim"', spec)
        self.assertIn('PACK_MODE == "full"', spec)
        with open(os.path.join(root, "tools", "pack_interactive.py"), encoding="utf-8") as f:
            pack = f.read()
        self.assertIn("离线完整包", pack)
        self.assertIn("轻量包", pack)
        self.assertIn('return ("精简包", "slim", False)', pack)
        self.assertIn('return ("轻量包", "lite", False)', pack)


if __name__ == "__main__":
    unittest.main()
