"""像素图测试：块数/限色/硬边放大/网格线/API 契约。"""
import importlib.util
import base64
import io
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 缺可选依赖时整文件 skip（详见 test_face_restorer 的说明）
if importlib.util.find_spec("PIL") is None:
    raise unittest.SkipTest("本机未安装 Pillow")

from PIL import Image  # noqa: E402

from vigil.tools import pixelate  # noqa: E402
from vigil.api import Api  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.storage import Storage  # noqa: E402


def _grad(w=800, h=500):
    buf = io.BytesIO()
    img = Image.new("RGB", (w, h))
    px = img.load()
    for y in range(h):
        for x in range(w):
            px[x, y] = (int(120 + 100 * x / (w - 1)),
                        int(60 + 80 * y / (h - 1)),
                        int(200 - 120 * x / (w - 1)))
    img.save(buf, "PNG")
    return buf.getvalue()


class PixelateRenderTest(unittest.TestCase):

    def test_blocks_and_output_size(self):
        n, b, m = pixelate.process(
            [("a.png", _grad(800, 500))],
            {"blocks": 64, "colors": "free", "cell": 8})[0]
        self.assertIn("像素图", n)
        im = Image.open(io.BytesIO(b))
        # 短边 500 → bh=64，bw=102
        self.assertEqual(im.size, (102 * 8, 64 * 8))
        self.assertEqual((m["bw"], m["bh"]), (102, 64))

    def test_limited_colors(self):
        n, b, m = pixelate.process(
            [("a.png", _grad())],
            {"blocks": 64, "colors": 16, "cell": 8, "grid": False})[0]
        im = Image.open(io.BytesIO(b)).convert("RGB")
        cells = {im.getpixel((x * 8 + 3, y * 8 + 3))
                 for y in range(m["bh"]) for x in range(m["bw"])}
        self.assertLessEqual(len(cells), 16)
        self.assertEqual(m["colors"], 16)

    def test_hard_edges_nearest(self):
        """NEAREST 放大：块内部应纯净无混色（同一块内像素完全一致）。"""
        n, b, _m = pixelate.process(
            [("a.png", _grad(200, 200))],
            {"blocks": 20, "colors": 8, "cell": 10, "grid": False})[0]
        im = Image.open(io.BytesIO(b)).convert("RGB")
        c00 = im.getpixel((5, 5))
        self.assertEqual(im.getpixel((2, 2)), c00)
        self.assertEqual(im.getpixel((9, 7)), c00)

    def test_grid_option(self):
        plain_n, plain_b, _m = pixelate.process(
            [("a.png", _grad(200, 200))],
            {"blocks": 20, "colors": 16, "cell": 10, "grid": False})[0]
        grid_n, grid_b, _m = pixelate.process(
            [("a.png", _grad(200, 200))],
            {"blocks": 20, "colors": 16, "cell": 10, "grid": True})[0]
        self.assertNotEqual(plain_b, grid_b)
        # 网格线画在块边界：plain 边界像素 vs grid 边界像素应更暗
        p = Image.open(io.BytesIO(plain_b)).convert("RGB").getpixel((10, 50))
        g = Image.open(io.BytesIO(grid_b)).convert("RGB").getpixel((10, 50))
        self.assertLess(sum(g), sum(p))

    def test_dither_limited_colors_only(self):
        """不限色时抖动无意义：dither 开关不改变 free 输出。"""
        a = pixelate.process([("a.png", _grad())],
                             {"blocks": 64, "colors": "free", "cell": 4,
                              "dither": True})[0][1]
        b = pixelate.process([("a.png", _grad())],
                             {"blocks": 64, "colors": "free", "cell": 4,
                              "dither": False})[0][1]
        self.assertEqual(a, b)

    def test_invalid_image(self):
        from vigil.tools.image_tools import ImageToolsError
        with self.assertRaises(ImageToolsError):
            pixelate.process([("bad.png", b"junk")], {})


class PixelateApiTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        self.tmp.cleanup()

    def test_pixelate_endpoint(self):
        buf = io.BytesIO()
        Image.new("RGB", (120, 80), (90, 120, 200)).save(buf, "PNG")
        status, d = self.api.handle("POST", "/api/images/pixelate", {}, {
            "files": [{"name": "a.png",
                       "data": base64.b64encode(buf.getvalue()).decode("ascii")}],
            "options": {"blocks": 32, "colors": 8, "cell": 10, "grid": True},
        })
        self.assertEqual(status, 200)
        self.assertTrue(d["ok"])
        self.assertEqual(len(d["results"]), 1)
        raw = base64.b64decode(d["results"][0]["data"])
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(d["results"][0]["meta"]["colors"], 8)

    def test_pixelate_endpoint_validation(self):
        with self.assertRaises(Exception):
            self.api.handle("POST", "/api/images/pixelate", {}, {"files": []})


if __name__ == "__main__":
    unittest.main()
