"""拼豆效果测试：色板映射语义 / 网格尺寸 / 图纸输出 / 透明底 / API 契约。"""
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

from vigil.tools import perler  # noqa: E402
from vigil.api import Api  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.storage import Storage  # noqa: E402


def _png(w=400, h=200, painter=None):
    buf = io.BytesIO()
    img = Image.new("RGB", (w, h))
    if painter:
        painter(img)
    buf.seek(0)
    img.save(buf, "PNG")
    return buf.getvalue()


def _solid_rgb(out_bytes, at):
    return Image.open(io.BytesIO(out_bytes)).convert("RGB").getpixel(at)


class PerlerRenderTest(unittest.TestCase):

    def test_solid_red_maps_to_red_family(self):
        data = _png(200, 100, lambda im: im.paste((200, 30, 30), (0, 0, 200, 100)))
        outs = perler.process([("a.png", data)],
                              {"beads": 20, "palette": "48", "board": "cream",
                               "bead_px": 20, "chart": False})
        self.assertEqual(len(outs), 1)
        name, b, meta = outs[0]
        self.assertIn("拼豆", name)
        c = _solid_rgb(b, (10, 10))   # 珠心（中孔暗色也属红系）
        self.assertGreater(c[0], c[2], f"红系应 R>B：{c}")
        self.assertEqual((meta["gw"], meta["gh"]), (40, 20))   # 短边 20 珠

    def test_gradient_maps_sides_to_red_blue(self):
        data = _png(400, 200, lambda im: [
            im.putpixel((x, y),
                        (int(220 - 180 * x / 399), 40, int(40 + 180 * x / 399)))
            for x in range(400) for y in range(200)])
        name, b, _m = perler.process(
            [("g.png", data)],
            {"beads": 40, "palette": "48", "board": "cream",
             "bead_px": 20, "chart": False})[0]
        out = Image.open(io.BytesIO(b)).convert("RGB")
        left = out.getpixel((110, 210))
        right = out.getpixel((out.width - 110, 210))
        self.assertGreater(left[0], left[2])
        self.assertGreater(right[2], right[0])

    def test_chart_output(self):
        data = _png(160, 160, lambda im: im.paste((30, 120, 220), (0, 0, 160, 160)))
        outs = perler.process([("a.png", data)],
                              {"beads": 12, "palette": "48", "board": "dark",
                               "bead_px": 24, "chart": True})
        self.assertEqual(len(outs), 2)
        chart_name, chart_bytes, chart_meta = outs[1]
        self.assertIn("图纸", chart_name)
        im = Image.open(io.BytesIO(chart_bytes))
        self.assertEqual(im.mode, "RGB")
        self.assertEqual(chart_meta["chart"], True)
        self.assertGreater(im.width, 100)

    def test_dither_adds_bead_colors_on_gradient(self):
        """误差扩散：同一渐变图，抖动后珠心取到的颜色种数应显著更多。"""
        data = _png(400, 200, lambda im: [
            im.putpixel((x, y),
                        (int(220 - 180 * x / 399), 60, int(40 + 180 * x / 399)))
            for x in range(400) for y in range(200)])

        def centers(opts):
            name, b, _m = perler.process([("g.png", data)], opts)[0]
            im = Image.open(io.BytesIO(b)).convert("RGB")
            found = set()
            for gy in range(40):
                for gx in range(80):
                    found.add(im.getpixel((gx * 20 + 10, gy * 20 + 10)))
            return found

        plain = centers({"beads": 80, "palette": "48", "board": "cream",
                         "bead_px": 20, "chart": False, "dither": False})
        dit = centers({"beads": 80, "palette": "48", "board": "cream",
                       "bead_px": 20, "chart": False, "dither": True})
        self.assertGreater(len(dit), len(plain),
                           f"抖动应混入更多珠色：{len(plain)} vs {len(dit)}")

    def test_max_colors_merges_rare(self):
        """最多用色：深底 + 一小块近白 → 限 1 色时全部并入。"""
        def painter(im):
            im.paste((30, 40, 70), (0, 0, 400, 400))
            im.paste((240, 242, 248), (0, 0, 20, 20))
        data = _png(400, 400, painter)
        _n, _b, meta = perler.process(
            [("t.png", data)],
            {"beads": 40, "palette": "48", "board": "cream",
             "bead_px": 16, "chart": False, "max_colors": 1})[0]
        self.assertEqual(meta["colors"], 1)

    def test_rare_colors_auto_merged(self):
        """零碎色（<4 颗）默认并入最近色，图例不再出现 1 颗的色号。"""
        def painter(im):
            im.paste((30, 40, 70), (0, 0, 400, 400))
            for i in range(4):     # 分散 4 个孤立白点 → 降采样后 ≤4 颗零碎色
                im.paste((250, 250, 250), (30 + i * 90, 190, 32 + i * 90, 192))
        data = _png(400, 400, painter)
        _n, _b, meta = perler.process(
            [("t.png", data)],
            {"beads": 40, "palette": "48", "board": "cream",
             "bead_px": 16, "chart": False})[0]
        self.assertLessEqual(meta["colors"], 2)

    def test_saturation_option(self):
        data = _png(200, 200, lambda im: im.paste((220, 190, 190), (0, 0, 200, 200)))
        def rg(sat):
            _n, b, _m = perler.process(
                [("p.png", data)],
                {"beads": 10, "palette": "48", "board": "cream",
                 "bead_px": 20, "chart": False, "saturation": sat})[0]
            px = Image.open(io.BytesIO(b)).convert("RGB").getpixel((110, 110))
            return px[0] - px[1]
        self.assertGreater(rg(2.2), rg(0.5))

    def test_transparent_board(self):
        data = _png(100, 100, lambda im: im.paste((0, 0, 0), (0, 0, 100, 100)))
        name, b, _m = perler.process(
            [("a.png", data)],
            {"beads": 10, "palette": "48", "board": "none",
             "bead_px": 20, "chart": False})[0]
        out = Image.open(io.BytesIO(b))
        self.assertEqual(out.mode, "RGBA")
        self.assertEqual(out.getpixel((0, 0))[3], 0)   # 角落是珠缝 → 透明

    def test_beads_clamped_by_total_budget(self):
        data = _png(2000, 2000)
        _n, _b, meta = perler.process(
            [("a.png", data)],
            {"beads": 160, "palette": "48", "board": "cream",
             "bead_px": 8, "chart": False})[0]
        self.assertLessEqual(meta["beads"], 40_000)

    def test_invalid_image_422(self):
        from vigil.tools.image_tools import ImageToolsError
        with self.assertRaises(ImageToolsError):
            perler.process([("bad.png", b"junk")], {})


class PerlerApiTest(unittest.TestCase):
    """路由契约：处理与保存分离（内联 base64 结果）。"""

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

    def _call(self, method, path, body=None):
        return self.api.handle(method, path, {}, body or {})

    def test_perler_endpoint(self):
        buf = io.BytesIO()
        Image.new("RGB", (120, 80), (180, 40, 40)).save(buf, "PNG")
        status, d = self._call("POST", "/api/images/perler", {
            "files": [{"name": "a.png",
                       "data": base64.b64encode(buf.getvalue()).decode("ascii")}],
            "options": {"beads": 20, "palette": "48", "board": "cream",
                        "bead_px": 16, "chart": True},
        })
        self.assertEqual(status, 200)
        self.assertTrue(d["ok"])
        self.assertEqual(len(d["results"]), 2)   # 效果 + 图纸
        raw = base64.b64decode(d["results"][0]["data"])
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")
        self.assertGreater(d["results"][0]["meta"]["gw"], 0)

    def test_perler_endpoint_validation(self):
        with self.assertRaises(Exception):
            self._call("POST", "/api/images/perler", {"files": []})
        with self.assertRaises(Exception):
            self._call("POST", "/api/images/perler",
                       {"files": [{"name": "a.png", "data": "!!!"}]})


if __name__ == "__main__":
    unittest.main()
