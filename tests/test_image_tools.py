"""批量图片处理：管线单测 + API 路由。"""
import base64
import io
import os
import sys
import tempfile
import threading
import unittest
import zipfile
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

from vigil.api import Api, ApiError
from vigil import image_tools
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _png_bytes(w=100, h=50, color=(200, 30, 30, 255), mode="RGBA") -> bytes:
    im = Image.new(mode, (w, h), color if mode == "RGBA" else color[:3])
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def _white_png(w=80, h=40) -> bytes:
    return _png_bytes(w, h, (255, 255, 255, 255), "RGB")


@unittest.skipUnless(HAS_PIL, "需要 Pillow")
class ImageToolsPipelineTest(unittest.TestCase):
    def test_resize_longest_and_no_upscale(self):
        src = _png_bytes(100, 50)
        name, out = image_tools.process_one(src, "a.png", {
            "resize": {"mode": "longest", "value": 50, "no_upscale": True},
        })
        im = Image.open(io.BytesIO(out))
        self.assertEqual(max(im.size), 50)
        # no upscale: 10 longest → 50 request stays 10
        small = _png_bytes(10, 8)
        _, out2 = image_tools.process_one(small, "s.png", {
            "resize": {"mode": "longest", "value": 50, "no_upscale": True},
        })
        im2 = Image.open(io.BytesIO(out2))
        self.assertEqual(max(im2.size), 10)

    def test_format_png_to_jpeg(self):
        src = _png_bytes(40, 40, (10, 20, 30, 200))
        _, out = image_tools.process_one(src, "a.png", {"format": "jpeg", "quality": 80})
        im = Image.open(io.BytesIO(out))
        self.assertEqual(im.format, "JPEG")
        # transparent flattened: no alpha
        self.assertNotIn("A", im.getbands())

    def test_quality_compression(self):
        # noisy image so quality matters
        im = Image.frombytes("RGB", (120, 120), os.urandom(120 * 120 * 3))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        src = buf.getvalue()
        _, low = image_tools.process_one(src, "n.png", {"format": "jpeg", "quality": 30})
        _, high = image_tools.process_one(src, "n.png", {"format": "jpeg", "quality": 95})
        self.assertLessEqual(len(low), len(high))

    def test_strip_exif(self):
        im = Image.new("RGB", (20, 20), (1, 2, 3))
        exif = im.getexif()
        exif[271] = "DaymarkCam"  # Make
        buf = io.BytesIO()
        im.save(buf, format="JPEG", exif=exif.tobytes())
        src = buf.getvalue()
        opened = Image.open(io.BytesIO(src))
        self.assertTrue(opened.getexif())
        _, out = image_tools.process_one(src, "x.jpg", {
            "format": "jpeg", "quality": 90, "strip_exif": True,
        })
        result = Image.open(io.BytesIO(out))
        self.assertFalse(dict(result.getexif() or {}))

    def test_keep_exif_when_strip_disabled(self):
        """strip_exif=false 时应保留原 EXIF（前端开关不能是死控件）。"""
        im = Image.new("RGB", (20, 20), (1, 2, 3))
        exif = im.getexif()
        exif[271] = "DaymarkCam"
        buf = io.BytesIO()
        im.save(buf, format="JPEG", exif=exif.tobytes())
        _, out = image_tools.process_one(buf.getvalue(), "x.jpg", {
            "format": "jpeg", "quality": 90, "strip_exif": False,
        })
        result = Image.open(io.BytesIO(out))
        self.assertEqual(result.getexif().get(271), "DaymarkCam")

    def test_text_watermark_changes_pixels(self):
        src = _white_png(120, 60)
        _, out = image_tools.process_one(src, "w.png", {
            "format": "png",
            "watermark": {
                "enabled": True,
                "text": {"content": "日迹", "position": "center", "opacity": 1.0, "font_size": 20},
            },
        })
        im = Image.open(io.BytesIO(out)).convert("RGB")
        # not all pure white anymore
        pixels = list(im.getdata())
        self.assertTrue(any(p != (255, 255, 255) for p in pixels))

    def test_image_watermark_changes_corner(self):
        src = _white_png(200, 100)
        mark = Image.new("RGBA", (40, 40), (255, 0, 0, 255))
        mb = io.BytesIO()
        mark.save(mb, format="PNG")
        _, out = image_tools.process_one(src, "w.png", {
            "format": "png",
            "watermark": {
                "enabled": True,
                "image": {
                    "data": _b64(mb.getvalue()),
                    "scale": 0.2,
                    "position": "bottom-right",
                    "opacity": 1.0,
                },
            },
        })
        im = Image.open(io.BytesIO(out)).convert("RGB")
        # bottom-right area should have red-ish pixels
        w, h = im.size
        corner = [im.getpixel((x, y)) for x in range(w - 20, w) for y in range(h - 20, h)]
        self.assertTrue(any(r > 200 and g < 80 and b < 80 for r, g, b in corner))

    def test_safe_output_name_blocks_traversal(self):
        self.assertNotIn("..", image_tools.safe_output_name("../../etc/passwd", "png"))
        self.assertNotIn("/", image_tools.safe_output_name("a/b/c.png", "png"))
        self.assertTrue(image_tools.safe_output_name("ok.png", "jpeg").endswith(".jpg"))


@unittest.skipUnless(HAS_PIL, "需要 Pillow")
class ImageToolsApiTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def _files(self, *blobs):
        return [{"name": f"img{i}.png", "data": _b64(b)} for i, b in enumerate(blobs)]

    def test_zip_delivery(self):
        status, d = self.call("POST", "/api/images/process", {
            "files": self._files(_png_bytes(30, 20), _white_png(40, 40)),
            "options": {"format": "png", "quality": 90},
            "delivery": "zip",
        })
        self.assertEqual(status, 200)
        self.assertTrue(d["ok"])
        self.assertEqual(d["count"], 2)
        self.assertEqual(d["failed"], [])
        self.assertTrue(d["filename"].startswith("daymark-images-"))
        raw = base64.b64decode(d["zip"])
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            self.assertEqual(len(zf.namelist()), 2)

    def test_folder_delivery(self):
        with tempfile.TemporaryDirectory() as td:
            status, d = self.call("POST", "/api/images/process", {
                "files": self._files(_png_bytes(10, 10)),
                "options": {"format": "jpeg", "quality": 70},
                "delivery": "folder",
                "target_dir": td,
            })
            self.assertEqual(status, 200)
            self.assertEqual(d["delivery"], "folder")
            self.assertIsNone(d["zip"])
            self.assertTrue(os.path.isdir(d["path"]))
            names = os.listdir(d["path"])
            self.assertEqual(len(names), 1)
            self.assertTrue(names[0].endswith(".jpg"))
            self.assertGreater(d["saved_bytes"], 0)

    def test_folder_invalid_target(self):
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/images/process", {
                "files": self._files(_png_bytes(8, 8)),
                "delivery": "folder",
                "target_dir": os.path.join(tempfile.gettempdir(), "no-such-dir-xyz"),
            })
        self.assertEqual(ctx.exception.status, 400)

    def test_partial_failure(self):
        status, d = self.call("POST", "/api/images/process", {
            "files": [
                {"name": "good.png", "data": _b64(_png_bytes(16, 16))},
                {"name": "bad.png", "data": _b64(b"not-an-image-payload")},
            ],
            "options": {},
            "delivery": "zip",
        })
        self.assertEqual(status, 200)
        self.assertEqual(d["count"], 1)
        self.assertEqual(len(d["failed"]), 1)
        self.assertEqual(d["failed"][0]["name"], "bad.png")

    def test_all_failed_422(self):
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/images/process", {
                "files": [{"name": "x.png", "data": _b64(b"nope-not-image")}],
                "delivery": "zip",
            })
        self.assertEqual(ctx.exception.status, 422)

    def test_validation_empty_and_too_many(self):
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/images/process", {"files": [], "delivery": "zip"})
        self.assertEqual(ctx.exception.status, 400)
        many = self._files(*([_png_bytes(4, 4)] * 51))
        # avoid building 51 huge payloads — reuse same small image
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/images/process", {"files": many, "delivery": "zip"})
        self.assertEqual(ctx.exception.status, 400)

    def test_illegal_format_is_400(self):
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/images/process", {
                "files": self._files(_png_bytes(8, 8)),
                "options": {"format": "bmp"},
                "delivery": "zip",
            })
        self.assertEqual(ctx.exception.status, 400)

    def test_invalid_watermark_image_is_400(self):
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/images/process", {
                "files": self._files(_png_bytes(8, 8)),
                "options": {
                    "watermark": {
                        "enabled": True,
                        "image": {"data": _b64(b"not-an-image")},
                    },
                },
                "delivery": "zip",
            })
        self.assertEqual(ctx.exception.status, 400)

    def test_missing_pillow_503(self):
        """未装 Pillow 时明确 503（spec 测试边界 #10）。"""
        err = image_tools.ImageToolsError(503, "需要安装 Pillow 才能使用图片处理")
        with patch.object(image_tools, "require_pillow", side_effect=err):
            with self.assertRaises(ApiError) as ctx:
                self.call("POST", "/api/images/process", {
                    "files": self._files(_png_bytes(8, 8)),
                    "delivery": "zip",
                })
        self.assertEqual(ctx.exception.status, 503)

    def test_empty_files_without_pillow_is_400_not_503(self):
        """空 files 在 require_pillow 之前校验 → 400。"""
        err = image_tools.ImageToolsError(503, "需要安装 Pillow 才能使用图片处理")
        with patch.object(image_tools, "require_pillow", side_effect=err):
            with self.assertRaises(ApiError) as ctx:
                self.call("POST", "/api/images/process", {"files": [], "delivery": "zip"})
        self.assertEqual(ctx.exception.status, 400)

    def test_unknown_route(self):
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/images/nope", {})
        self.assertEqual(ctx.exception.status, 404)


if __name__ == "__main__":
    unittest.main()
