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
from vigil.tools import image_tools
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

    def test_text_watermark_xy_pixels(self):
        """拖拽定位：显式 x,y 像素优先于 position 预设。"""
        src = _white_png(200, 100)
        _, out = image_tools.process_one(src, "w.png", {
            "format": "png",
            "watermark": {
                "enabled": True,
                "text": {
                    "content": "X",
                    "x": 10,
                    "y": 10,
                    "opacity": 1.0,
                    "font_size": 24,
                    # 故意给错误预设，x,y 应优先
                    "position": "bottom-right",
                },
            },
        })
        im = Image.open(io.BytesIO(out)).convert("RGB")
        # (10,10) 附近应有非白像素（字形）
        region = [im.getpixel((x, y)) for x in range(8, 40) for y in range(8, 40)]
        self.assertTrue(any(p != (255, 255, 255) for p in region))
        # 右下角仍应是纯白（未按 bottom-right 画）
        self.assertEqual(im.getpixel((190, 90)), (255, 255, 255))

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

    def test_image_watermark_scale_self_original_size(self):
        """scale_self=1.0：按水印原分辨率贴入，不按主图比例缩放。"""
        src = _white_png(400, 300)
        mark = Image.new("RGBA", (50, 40), (0, 200, 0, 255))
        mb = io.BytesIO()
        mark.save(mb, format="PNG")
        _, out = image_tools.process_one(src, "w.png", {
            "format": "png",
            "watermark": {
                "enabled": True,
                "image": {
                    "data": _b64(mb.getvalue()),
                    "scale_self": 1.0,
                    "x": 10,
                    "y": 20,
                    "opacity": 1.0,
                },
            },
        })
        im = Image.open(io.BytesIO(out)).convert("RGB")
        self.assertEqual(im.size, (400, 300))
        # 原分辨率 50x40 贴在 (10,20)
        self.assertEqual(im.getpixel((10, 20)), (0, 200, 0))
        self.assertEqual(im.getpixel((59, 59)), (0, 200, 0))  # 10+49, 20+39
        # 超出 50x40 范围应是白底（未按主图 20% 拉成 80px）
        self.assertEqual(im.getpixel((60, 20)), (255, 255, 255))

    def test_safe_output_name_blocks_traversal(self):
        self.assertNotIn("..", image_tools.safe_output_name("../../etc/passwd", "png"))
        self.assertNotIn("/", image_tools.safe_output_name("a/b/c.png", "png"))
        self.assertTrue(image_tools.safe_output_name("ok.png", "jpeg").endswith(".jpg"))

    def test_crop_region(self):
        src = _png_bytes(100, 50)
        _, out = image_tools.process_one(src, "c.png", {
            "crop": {"x": 10, "y": 10, "w": 40, "h": 20},
        })
        im = Image.open(io.BytesIO(out))
        self.assertEqual(im.size, (40, 20))

    def test_crop_out_of_bounds_is_400(self):
        src = _png_bytes(20, 20)
        with self.assertRaises(image_tools.ImageToolsError) as ctx:
            image_tools.process_one(src, "c.png", {
                "crop": {"x": 10, "y": 10, "w": 50, "h": 50},
            })
        self.assertEqual(ctx.exception.status, 400)

    def test_crop_oob_via_api_is_400_not_422(self):
        """HTTP 契约：裁剪越界必须是 400，不能被 batch 收成 422。"""
        storage = Storage(":memory:")
        notifier = Notifier(storage)
        scheduler = Scheduler(storage, notifier, threading.Event())
        api = Api(storage, scheduler, notifier, self_port=8686)
        try:
            with self.assertRaises(ApiError) as ctx:
                api.handle("POST", "/api/images/process", {}, {
                    "files": [{"name": "a.png", "data": _b64(_png_bytes(20, 20))}],
                    "options": {"crop": {"x": 10, "y": 10, "w": 50, "h": 50}},
                    "delivery": "zip",
                })
            self.assertEqual(ctx.exception.status, 400)
        finally:
            scheduler.stop()
            storage.close()

    def test_merge_gap_invalid_is_400(self):
        with self.assertRaises(image_tools.ImageToolsError) as ctx:
            image_tools._merge_meta({"tool": "merge_image", "merge": {"gap": "abc"}})
        self.assertEqual(ctx.exception.status, 400)

    def test_rotate_90_swaps_wh(self):
        src = _png_bytes(40, 20)
        _, out = image_tools.process_one(src, "r.png", {"rotate": 90})
        im = Image.open(io.BytesIO(out))
        # expand=True on 90° → (20, 40)
        self.assertEqual(im.size, (20, 40))

    def test_rotate_90_is_clockwise(self):
        """正角度 = 顺时针（与 CSS/右转按钮一致）：右半红 → 下半红。"""
        im = Image.new("RGB", (40, 40), (0, 0, 255))
        for x in range(20, 40):
            for y in range(40):
                im.putpixel((x, y), (255, 0, 0))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        _, out = image_tools.process_one(buf.getvalue(), "r.png", {"rotate": 90})
        result = Image.open(io.BytesIO(out)).convert("RGB")
        w, h = result.size
        self.assertEqual((w, h), (40, 40))
        # CW 90: original right (red) → bottom
        self.assertEqual(result.getpixel((w // 2, h - 2)), (255, 0, 0))
        self.assertEqual(result.getpixel((w // 2, 1)), (0, 0, 255))

    def test_flip_horizontal_mirrors(self):
        # left red, right blue
        im = Image.new("RGB", (40, 10), (255, 0, 0))
        for x in range(20, 40):
            for y in range(10):
                im.putpixel((x, y), (0, 0, 255))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        _, out = image_tools.process_one(buf.getvalue(), "f.png", {"flip": "horizontal"})
        result = Image.open(io.BytesIO(out)).convert("RGB")
        self.assertEqual(result.getpixel((0, 5)), (0, 0, 255))
        self.assertEqual(result.getpixel((39, 5)), (255, 0, 0))

    def test_rounded_corner_transparent(self):
        src = _png_bytes(80, 80, (255, 0, 0, 255))
        _, out = image_tools.process_one(src, "r.png", {
            "rounded": {"radius": 20},
            "format": "png",
        })
        im = Image.open(io.BytesIO(out)).convert("RGBA")
        # corner pixel should be transparent-ish
        self.assertLess(im.getpixel((0, 0))[3], 200)
        # center opaque
        self.assertEqual(im.getpixel((40, 40))[3], 255)

    def test_pad_contain_letterbox(self):
        src = _png_bytes(40, 40, (10, 20, 30, 255))
        _, out = image_tools.process_one(src, "p.png", {
            "pad": {"width": 80, "height": 60, "background": "#ffffff", "fit": "contain"},
            "format": "png",
        })
        im = Image.open(io.BytesIO(out)).convert("RGB")
        self.assertEqual(im.size, (80, 60))
        # corner is white letterbox
        self.assertEqual(im.getpixel((0, 0)), (255, 255, 255))

    def test_pad_four_side_outer_margin(self):
        """contain = 四周始终留外边距：图不贴边、不上采样。"""
        # 40x40 放入 80x60：每边至少 max(2, 60//40)=2px，原尺寸可放下 → 左右20、上下10
        src = _png_bytes(40, 40, (10, 20, 30, 255))
        _, out = image_tools.process_one(src, "p.png", {
            "pad": {"width": 80, "height": 60, "background": "#ffffff", "fit": "contain"},
            "format": "png",
        })
        im = Image.open(io.BytesIO(out)).convert("RGB")
        self.assertEqual(im.size, (80, 60))
        # 四边中点都是补边背景
        self.assertEqual(im.getpixel((40, 0)), (255, 255, 255))   # 上
        self.assertEqual(im.getpixel((40, 59)), (255, 255, 255))  # 下
        self.assertEqual(im.getpixel((0, 30)), (255, 255, 255))   # 左
        self.assertEqual(im.getpixel((79, 30)), (255, 255, 255))  # 右
        # 中心是原图内容
        self.assertEqual(im.getpixel((40, 30)), (10, 20, 30))
        # 内容区 40x40：x=20..59, y=10..49
        self.assertEqual(im.getpixel((20, 10)), (10, 20, 30))
        self.assertEqual(im.getpixel((59, 49)), (10, 20, 30))

    def test_pad_oversize_keeps_margin_all_sides(self):
        """图大于画布时缩小后四边仍不贴边。"""
        # 200x300 → 100x100：每边至少 max(2, 100//40)=2px
        src = _png_bytes(200, 300, (10, 20, 30, 255))
        _, out = image_tools.process_one(src, "p.png", {
            "pad": {"width": 100, "height": 100, "background": "#ffffff", "fit": "contain"},
            "format": "png",
        })
        im = Image.open(io.BytesIO(out)).convert("RGB")
        self.assertEqual(im.size, (100, 100))
        self.assertEqual(im.getpixel((50, 0)), (255, 255, 255))
        self.assertEqual(im.getpixel((50, 99)), (255, 255, 255))
        self.assertEqual(im.getpixel((0, 50)), (255, 255, 255))
        self.assertEqual(im.getpixel((99, 50)), (255, 255, 255))
        # 中心是内容
        self.assertEqual(im.getpixel((50, 50)), (10, 20, 30))

    def test_pad_four_margins_mode(self):
        """margins 模式：原图不缩放，上下左右直接加外边距。"""
        src = _png_bytes(40, 30, (10, 20, 30, 255))
        _, out = image_tools.process_one(src, "p.png", {
            "pad": {
                "margins": {"top": 10, "bottom": 20, "left": 5, "right": 15},
                "background": "#ffffff",
            },
            "format": "png",
        })
        im = Image.open(io.BytesIO(out)).convert("RGB")
        self.assertEqual(im.size, (40 + 5 + 15, 30 + 10 + 20))  # 60 x 60
        # 四边中点是背景
        self.assertEqual(im.getpixel((30, 0)), (255, 255, 255))    # 上 10px
        self.assertEqual(im.getpixel((30, 59)), (255, 255, 255))   # 下 20px
        self.assertEqual(im.getpixel((0, 30)), (255, 255, 255))    # 左 5px
        self.assertEqual(im.getpixel((59, 30)), (255, 255, 255))   # 右 15px
        # 原图左上角在 (5,10)
        self.assertEqual(im.getpixel((5, 10)), (10, 20, 30))
        # 原图右下角在 (5+39, 10+29)=(44,39)
        self.assertEqual(im.getpixel((44, 39)), (10, 20, 30))

    def test_invalid_flip_and_rotate_is_400(self):
        with self.assertRaises(image_tools.ImageToolsError) as ctx:
            image_tools.validate_request({
                "files": [{"name": "a.png", "data": _b64(_png_bytes(8, 8))}],
                "options": {"flip": "diagonal"},
                "delivery": "zip",
            })
        self.assertEqual(ctx.exception.status, 400)
        with self.assertRaises(image_tools.ImageToolsError) as ctx:
            image_tools.validate_request({
                "files": [{"name": "a.png", "data": _b64(_png_bytes(8, 8))}],
                "options": {"rotate": "abc"},
                "delivery": "zip",
            })
        self.assertEqual(ctx.exception.status, 400)

    def test_transform_crop_rotate_flip_together(self):
        """前端「变换」一次提交 crop+rotate+flip：管线按 crop → rotate → flip。"""
        # 80x40：左红右蓝；裁左半 40x40 → 右转 90 → 水平翻转
        im = Image.new("RGB", (80, 40), (255, 0, 0))
        for x in range(40, 80):
            for y in range(40):
                im.putpixel((x, y), (0, 0, 255))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        _, out = image_tools.process_one(buf.getvalue(), "t.png", {
            "tool": "transform",
            "crop": {"x": 0, "y": 0, "w": 40, "h": 40},
            "rotate": 90,
            "flip": "horizontal",
        })
        result = Image.open(io.BytesIO(out)).convert("RGB")
        self.assertEqual(result.size, (40, 40))
        # crop 全红 → rotate CW90 仍全红；flip 不改变纯色
        self.assertEqual(result.getpixel((20, 20)), (255, 0, 0))
        self.assertEqual(result.getpixel((0, 0)), (255, 0, 0))

    def test_adjust_filters_and_alpha_preservation(self):
        """调色滤镜：亮度/灰度/反色/怀旧正确生效且保留 RGBA 透明通道。"""
        im = Image.new("RGBA", (16, 16), (200, 100, 50, 128))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        src = buf.getvalue()

        _, out_gray = image_tools.process_one(src, "g.png", {
            "adjust": {"grayscale": True},
            "format": "png",
        })
        g = Image.open(io.BytesIO(out_gray)).convert("RGBA")
        r, gr, b, a = g.getpixel((4, 4))
        self.assertEqual(r, gr)
        self.assertEqual(gr, b)
        self.assertEqual(a, 128)

        _, out_inv = image_tools.process_one(src, "i.png", {
            "adjust": {"invert": True, "brightness": 1.0},
            "format": "png",
        })
        iv = Image.open(io.BytesIO(out_inv)).convert("RGBA")
        self.assertEqual(iv.getpixel((4, 4)), (55, 155, 205, 128))

        _, out_sep = image_tools.process_one(src, "s.png", {
            "adjust": {"sepia": True},
            "format": "png",
        })
        sp = Image.open(io.BytesIO(out_sep)).convert("RGBA")
        sr, sg, sb, sa = sp.getpixel((4, 4))
        self.assertGreater(sr, sb)
        self.assertEqual(sa, 128)

    def test_preview_delivery_returns_base64_without_writing_disk(self):
        """delivery='preview' 不落盘，直接返回结果列表供链式编辑与撤销。"""
        src = _png_bytes(24, 24, (10, 100, 200, 255))
        res = image_tools.run({
            "files": [{"name": "sample.png", "data": _b64(src)}],
            "options": {"tool": "adjust", "adjust": {"grayscale": True}, "format": "png"},
            "delivery": "preview",
        })
        self.assertTrue(res["ok"])
        self.assertEqual(res["delivery"], "preview")
        self.assertEqual(res["count"], 1)
        self.assertEqual(len(res["results"]), 1)
        item = res["results"][0]
        self.assertEqual(item["name"], "sample.png")
        self.assertGreater(item["size"], 0)
        import base64
        decoded = base64.b64decode(item["data"])
        im = Image.open(io.BytesIO(decoded)).convert("RGB")
        r, g, b = im.getpixel((4, 4))
        self.assertEqual(r, g)
        self.assertEqual(g, b)


@unittest.skipUnless(HAS_PIL, "需要 Pillow")
class CutoutStrokeTest(unittest.TestCase):
    """人像抠图画笔：补充并入保留区、橡皮从 AI 识别区减去。"""

    @staticmethod
    def _rgba(w=80, h=60, alpha=255):
        import numpy as np
        arr = np.zeros((h, w, 4), np.uint8)
        arr[:, :, :3] = 10
        arr[:, :, 3] = alpha
        return arr

    def test_add_stroke_forces_keep(self):
        import numpy as np
        rgba = self._rgba(alpha=0)
        image_tools.apply_cutout_strokes(rgba, [
            {"points": [[10, 10], [30, 10]], "size": 8},
        ])
        self.assertEqual(int(rgba[10, 15, 3]), 255)
        self.assertEqual(int(rgba[10, 50, 3]), 0)

    def test_erase_stroke_clears_ai_mask(self):
        rgba = self._rgba(alpha=255)
        image_tools.apply_cutout_strokes(rgba, [
            {"points": [[20, 20], [40, 20]], "size": 10, "erase": True},
        ])
        self.assertEqual(int(rgba[20, 30, 3]), 0)
        self.assertEqual(int(rgba[20, 5, 3]), 255)

    def test_stroke_order_last_wins(self):
        import numpy as np
        rgba = self._rgba(alpha=255)
        image_tools.apply_cutout_strokes(rgba, [
            {"points": [[20, 20]], "size": 12, "erase": True},
            {"points": [[20, 20]], "size": 6},
        ])
        self.assertEqual(int(rgba[20, 20, 3]), 255)
        image_tools.apply_cutout_strokes(rgba, [
            {"points": [[20, 20]], "size": 6},
            {"points": [[20, 20]], "size": 12, "erase": True},
        ])
        self.assertEqual(int(rgba[20, 20, 3]), 0)

    def test_empty_strokes_noop(self):
        rgba = self._rgba(alpha=128)
        out = image_tools.apply_cutout_strokes(rgba, [])
        self.assertIs(out, rgba)
        self.assertEqual(int(rgba[0, 0, 3]), 128)
        out2 = image_tools.apply_cutout_strokes(rgba, None)
        self.assertIs(out2, rgba)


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

    def test_folder_exports_share_one_flat_dir(self):
        """导出不再建日期子目录：同一目标目录连续导出，同名文件自动加 -1。"""
        with tempfile.TemporaryDirectory() as td:
            body = {
                "files": self._files(_png_bytes(10, 10)),
                "options": {"format": "png"},
                "delivery": "folder",
                "target_dir": td,
            }
            status, d1 = self.call("POST", "/api/images/process", body)
            self.assertEqual(status, 200)
            status, d2 = self.call("POST", "/api/images/process", body)
            self.assertEqual(status, 200)
            self.assertEqual(os.path.abspath(d1["path"]), os.path.abspath(td))
            self.assertEqual(os.path.abspath(d2["path"]), os.path.abspath(td))
            self.assertEqual(sorted(os.listdir(td)), ["img0-1.png", "img0.png"])

    def test_folder_invalid_target(self):
        # data_dir 外且父目录不存在：不得自动创建 → 400
        bad = os.path.join(tempfile.gettempdir(), f"vigil-no-such-{os.getpid()}", "child")
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/images/process", {
                "files": self._files(_png_bytes(8, 8)),
                "delivery": "folder",
                "target_dir": bad,
            })
        self.assertEqual(ctx.exception.status, 400)

    def test_folder_default_to_data_dir_images(self):
        """留空 target_dir → 直接写入 <data_dir>/images/。"""
        with tempfile.TemporaryDirectory() as td:
            storage = Storage(os.path.join(td, "vigil.db"))
            notifier = Notifier(storage)
            scheduler = Scheduler(storage, notifier, threading.Event())
            api = Api(storage, scheduler, notifier, self_port=8686)
            try:
                status, d = api.handle("POST", "/api/images/process", {}, {
                    "files": [{"name": "a.png", "data": _b64(_png_bytes(12, 12))}],
                    "options": {"format": "png"},
                    "delivery": "folder",
                })
                self.assertEqual(status, 200)
                self.assertTrue(d["path"].startswith(os.path.join(td, "images")))
                self.assertTrue(os.path.isdir(d["path"]))
                self.assertTrue(os.listdir(d["path"]))
            finally:
                scheduler.stop()
                storage.close()

    def test_folder_creates_images_subdir_under_data_dir(self):
        """显式传入尚不存在的 <data_dir>/images 时应自动创建。"""
        with tempfile.TemporaryDirectory() as td:
            storage = Storage(os.path.join(td, "vigil.db"))
            notifier = Notifier(storage)
            scheduler = Scheduler(storage, notifier, threading.Event())
            api = Api(storage, scheduler, notifier, self_port=8686)
            images_dir = os.path.join(td, "images")
            self.assertFalse(os.path.isdir(images_dir))
            try:
                status, d = api.handle("POST", "/api/images/process", {}, {
                    "files": [{"name": "a.png", "data": _b64(_png_bytes(8, 8))}],
                    "options": {"format": "png"},
                    "delivery": "folder",
                    "target_dir": images_dir,
                })
                self.assertEqual(status, 200)
                self.assertTrue(os.path.isdir(images_dir))
                self.assertTrue(d["path"].startswith(images_dir))
            finally:
                scheduler.stop()
                storage.close()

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

    def test_merge_image_vertical(self):
        status, d = self.call("POST", "/api/images/process", {
            "files": self._files(_png_bytes(30, 20), _png_bytes(30, 40)),
            "options": {
                "tool": "merge_image",
                "merge": {"direction": "vertical", "gap": 5, "background": "#ffffff"},
                "format": "png",
            },
            "delivery": "zip",
        })
        self.assertEqual(status, 200)
        self.assertEqual(d["count"], 1)
        raw = base64.b64decode(d["zip"])
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = zf.namelist()
            self.assertEqual(len(names), 1)
            im = Image.open(io.BytesIO(zf.read(names[0])))
            self.assertEqual(im.size, (30, 20 + 40 + 5))

    def test_merge_image_horizontal_equalizes_height(self):
        """横拼等比对齐公共边：缩到同一高度，不补背景条。"""
        # 100x50 与 40x80 → 高 80：第一张变 160x80
        status, d = self.call("POST", "/api/images/process", {
            "files": self._files(_png_bytes(100, 50), _png_bytes(40, 80)),
            "options": {
                "tool": "merge_image",
                "merge": {"direction": "horizontal", "gap": 0, "background": "#ffffff"},
                "format": "png",
            },
            "delivery": "zip",
        })
        self.assertEqual(status, 200)
        raw = base64.b64decode(d["zip"])
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            im = Image.open(io.BytesIO(zf.read(zf.namelist()[0])))
            self.assertEqual(im.size, (160 + 40, 80))

    def test_merge_pdf(self):
        status, d = self.call("POST", "/api/images/process", {
            "files": self._files(_png_bytes(20, 20), _white_png(20, 30)),
            "options": {"tool": "merge_pdf", "merge": {}},
            "delivery": "zip",
        })
        self.assertEqual(status, 200)
        raw = base64.b64decode(d["zip"])
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            data = zf.read(zf.namelist()[0])
            self.assertTrue(data.startswith(b"%PDF"))
            self.assertTrue(zf.namelist()[0].endswith(".pdf"))

    def test_merge_gif(self):
        status, d = self.call("POST", "/api/images/process", {
            "files": self._files(_png_bytes(16, 16), _png_bytes(16, 16, (0, 255, 0, 255))),
            "options": {"tool": "merge_gif", "merge": {"delay_ms": 80}},
            "delivery": "zip",
        })
        self.assertEqual(status, 200)
        raw = base64.b64decode(d["zip"])
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            data = zf.read(zf.namelist()[0])
            self.assertTrue(data[:6] in (b"GIF89a", b"GIF87a"))
            im = Image.open(io.BytesIO(data))
            self.assertEqual(im.format, "GIF")

    def test_merge_gif_unifies_frame_size(self):
        """不同尺寸帧合并 GIF：统一到 max 画布，后续帧不得缩成角标小图。"""
        status, d = self.call("POST", "/api/images/process", {
            "files": self._files(
                _png_bytes(40, 30, (255, 0, 0, 255)),
                _png_bytes(80, 120, (0, 0, 255, 255)),
            ),
            "options": {"tool": "merge_gif", "merge": {"delay_ms": 50, "background": "#ffffff"}},
            "delivery": "zip",
        })
        self.assertEqual(status, 200)
        raw = base64.b64decode(d["zip"])
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            data = zf.read(zf.namelist()[0])
            im = Image.open(io.BytesIO(data))
            self.assertEqual(im.format, "GIF")
            # 逻辑屏 = max 宽 × max 高
            self.assertEqual(im.size, (80, 120))
            n = getattr(im, "n_frames", 1)
            self.assertEqual(n, 2)
            sizes = []
            for i in range(n):
                im.seek(i)
                sizes.append(im.size)
            # 每一帧都必须是同一逻辑屏尺寸
            self.assertEqual(sizes, [(80, 120), (80, 120)])


@unittest.skipUnless(HAS_PIL and image_tools.cv2_available(), "需要 Pillow + OpenCV")
class WatermarkBatchResilienceTest(unittest.TestCase):
    """坏图不许毁整批：旧照修复 / 去水印两条批处理链要把单张错误收进 failed。
    以前两个循环只捕 ImageToolsError，坏图抛 PIL.UnidentifiedImageError
    （OSError 子类）直接穿透 → 整批 500、已处理结果全丢。"""

    def test_auto_restore_bad_image_only_fails_that_row(self):
        files = [
            ("good1.png", _png_bytes(64, 48, (200, 190, 180, 255))),
            ("bad.png", b"this is not an image"),
            ("good2.png", _png_bytes(64, 48, (30, 60, 90, 255))),
        ]
        outputs, failed = image_tools.process_watermark_remove(files, {
            "auto": True, "algo": "telea", "mode": "light",
            "sensitivity": 28, "sharpen": 80, "face": False,
        })
        self.assertEqual(len(outputs), 2, f"其余图应照常产出：{failed}")
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["name"], "bad.png")   # 行级错误点名到文件
        self.assertTrue(failed[0]["error"])
        names = {n for n, _ in outputs}
        self.assertTrue(any(n.startswith("good1") for n in names))
        self.assertTrue(any(n.startswith("good2") for n in names))

    def test_inpaint_bad_image_only_fails_that_row(self):
        files = [
            ("good1.png", _png_bytes(64, 48)),
            ("bad.png", b"\x00\x01 not an image"),
            ("good2.png", _png_bytes(64, 48, (10, 200, 10, 255))),
        ]
        outputs, failed = image_tools.process_watermark_remove(files, {
            "algo": "telea",
            "areas": [{"type": "rect", "x": 8, "y": 8, "w": 20, "h": 12}],
        })
        self.assertEqual(len(outputs), 2, f"其余图应照常产出：{failed}")
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["name"], "bad.png")
        self.assertTrue(failed[0]["error"])

    def test_inpaint_first_image_unreadable_is_422(self):
        """选区坐标锚定在首图上，首图读不出来就没有坐标基准 → 整单 422
        说明白，而不是静默错位修补。"""
        files = [("bad.png", b"junk"), ("good.png", _png_bytes(64, 48))]
        with self.assertRaises(image_tools.ImageToolsError) as ctx:
            image_tools.process_watermark_remove(files, {
                "algo": "telea",
                "areas": [{"type": "rect", "x": 8, "y": 8, "w": 20, "h": 12}],
            })
        self.assertEqual(ctx.exception.status, 422)
        self.assertIn("首图", ctx.exception.message)


if __name__ == "__main__":
    unittest.main()
