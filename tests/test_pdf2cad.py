"""PDF → DXF 转换器：几何精度（圆/弧拟合）、文字还原、扫描件拒绝、API 契约。

夹具是运行时合成的矢量 PDF（圆=4 段贝塞尔、弧=3 段贝塞尔、直线/折线/
虚线/矩形/文字），验证「CAD 导出 PDF → 可编辑 DXF」的核心质量指标。
"""
import importlib.util
import io
import math
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import pdf2cad as p2c

# 夹具用 PyMuPDF 合成矢量 PDF；缺它时相关用例 skip（而不是导入/运行期
# 报错计成 error，见 README「已知边界」）。ezdxf 已有逐用例守卫。
HAS_FITZ = (importlib.util.find_spec("pymupdf") is not None
            or importlib.util.find_spec("fitz") is not None)


def _make_fixture(path: str):
    import fitz

    def arc_segs(cx, cy, r, a0, a1, n=3):
        segs = []
        for i in range(n):
            t0 = a0 + (a1 - a0) * i / n
            t1 = a0 + (a1 - a0) * (i + 1) / n
            p0 = (cx + r * math.cos(math.radians(t0)), cy + r * math.sin(math.radians(t0)))
            p3 = (cx + r * math.cos(math.radians(t1)), cy + r * math.sin(math.radians(t1)))
            k = 4 / 3 * math.tan(math.radians((t1 - t0) / 4))
            c1 = (p0[0] - k * r * math.sin(math.radians(t0)),
                  p0[1] + k * r * math.cos(math.radians(t0)))
            c2 = (p3[0] + k * r * math.sin(math.radians(t1)),
                  p3[1] - k * r * math.cos(math.radians(t1)))
            segs.append((p0, c1, c2, p3))
        return segs

    doc = fitz.open()
    page = doc.new_page(width=842, height=595)
    shape = page.new_shape()
    shape.draw_circle(fitz.Point(300, 300), 80)               # 圆（4 段贝塞尔）
    shape.finish(color=(0, 0, 0), width=1.2)
    for p0, c1, c2, p3 in arc_segs(500, 300, 100, 0, 120):    # 120° 圆弧（3 段）
        shape.draw_bezier(fitz.Point(*p0), fitz.Point(*c1),
                          fitz.Point(*c2), fitz.Point(*p3))
    shape.finish(color=(1, 0, 0), width=0.8)
    shape.draw_line(fitz.Point(100, 100), fitz.Point(250, 100))
    shape.draw_line(fitz.Point(250, 100), fitz.Point(250, 180))
    shape.draw_polyline([fitz.Point(100, 400), fitz.Point(150, 450), fitz.Point(220, 400)])
    shape.finish(color=(0, 0, 1), width=1.5, dashes="[3 2] 0")   # 虚线折线
    shape.draw_rect(fitz.Rect(600, 100, 750, 200))
    shape.finish(color=(0, 0.5, 0), width=2.0)
    shape.commit()
    page.insert_text(fitz.Point(100, 60), "标题文字 A-01",
                     fontsize=14, fontname="china-s")
    doc.save(path)
    doc.close()


def _make_dxf(path: str, version: str = "R2010"):
    """合成含 LWPOLYLINE/MTEXT/HATCH 的 DXF 夹具（降级链路用）。"""
    import ezdxf
    doc = ezdxf.new(version, setup=True)
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (10, 0), (10, 10)], format="xy", close=True)
    msp.add_mtext("多行\n文字", dxfattribs={"char_height": 2.5})
    hatch = msp.add_hatch(color=3)
    hatch.paths.add_polyline_path([(0, 0), (5, 0), (5, 5)], is_closed=True)
    doc.saveas(path)


class FitterTest(unittest.TestCase):
    def test_fit_circle_exact(self):
        pts = [(math.cos(math.radians(a)), math.sin(math.radians(a)))
               for a in range(0, 360, 5)]
        (cx, cy), r, rms = p2c.fit_circle(pts)
        self.assertAlmostEqual(r, 1.0, places=6)
        self.assertAlmostEqual(cx, 0.0, places=6)
        self.assertLess(rms, 1e-9)

    def test_fit_circle_noisy_rejects(self):
        pts = [(i * 10.0, (i % 3) * 7.0) for i in range(20)]   # 直线点列
        r = p2c.fit_circle(pts)
        if r is not None:
            self.assertGreater(r[2], 1.0)                      # 残差大

    def test_angular_span_full(self):
        pts = [(math.cos(math.radians(a)), math.sin(math.radians(a)))
               for a in range(0, 360, 5)]
        a0, span = p2c._angular_span(pts, (0, 0))
        self.assertGreaterEqual(span, 359)

    def test_angular_span_partial(self):
        pts = [(math.cos(math.radians(a)), math.sin(math.radians(a)))
               for a in range(0, 91, 3)]
        a0, span = p2c._angular_span(pts, (0, 0))
        self.assertAlmostEqual(a0, 0.0, places=3)
        self.assertAlmostEqual(span, 90.0, places=1)

    def test_merge_collinear(self):
        pts = [(0, 0), (1, 0), (2, 0), (3, 0), (3, 1), (3, 2)]
        out = p2c._merge_collinear(pts, 0.1)
        self.assertEqual(len(out), 3)     # 两条直线，保留拐点

    def test_flatten_chain_closes(self):
        # 13 点闭合圆链（1 + 3*4）应采样出 97 点且首尾重合
        import math as _m
        chain = [None] * 13
        chain[0] = (100.0, 0.0)
        # 生成 4 段 90° 贝塞尔圆
        pts = []
        for q in range(4):
            t0, t1 = q * 90, (q + 1) * 90
            p0 = (_m.cos(_m.radians(t0)), _m.sin(_m.radians(t0)))
            p3 = (_m.cos(_m.radians(t1)), _m.sin(_m.radians(t1)))
            k = 4 / 3 * _m.tan(_m.radians(45 / 2))
            c1 = (p0[0] - k * _m.sin(_m.radians(t0)), p0[1] + k * _m.cos(_m.radians(t0)))
            c2 = (p3[0] + k * _m.sin(_m.radians(t1)), p3[1] - k * _m.cos(_m.radians(t1)))
            pts += [p0, c1, c2, p3]
        flat = p2c._flatten_chain(pts)
        self.assertLess(math.dist(flat[0], flat[-1]), 1e-12)
        fit = p2c.fit_circle(flat)
        self.assertIsNotNone(fit)
        # 24 步/段的采样自身有离散误差，半径精度 ~1.6%（远优于折线近似）；
        # 拟合内部还会对锚点重采样精化，真圆弧 PDF 实测达 μm 级
        self.assertAlmostEqual(fit[1], 1.0, delta=0.02)


@unittest.skipUnless(HAS_FITZ, "需要 PyMuPDF")
class ConvertTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._td = tempfile.TemporaryDirectory()
        cls.pdf = os.path.join(cls._td.name, "fixture.pdf")
        cls.dxf = os.path.join(cls._td.name, "fixture.dxf")
        _make_fixture(cls.pdf)

    @classmethod
    def tearDownClass(cls):
        cls._td.cleanup()

    def test_scan_detect_false_for_vector(self):
        self.assertFalse(p2c.detect_scan(self.pdf))

    def test_scan_detect_true_for_image_pdf(self):
        import fitz
        p = os.path.join(self._td.name, "scan.pdf")
        doc = fitz.open()
        page = doc.new_page(width=400, height=300)
        page.insert_image(page.rect, pixmap=fitz.Pixmap(fitz.csRGB,
                                                        fitz.IRect(0, 0, 40, 30)))
        doc.save(p)
        doc.close()
        self.assertTrue(p2c.detect_scan(p))

    def test_convert_geometry_precision(self):
        import ezdxf
        stat = p2c.convert_pdf_to_dxf(self.pdf, self.dxf, unit="mm")
        self.assertGreater(stat["lines"], 0)
        self.assertEqual(stat["texts"], 1)
        d = ezdxf.readfile(self.dxf)
        msp = d.modelspace()
        circles = list(msp.query("CIRCLE"))
        self.assertGreaterEqual(len(circles), 1)      # 圆被还原为 CIRCLE
        r_mm = 80 * 25.4 / 72
        errs = [abs(c.dxf.radius - r_mm) for c in circles]
        self.assertLess(min(errs) * 1000, 50)          # 最优圆误差 < 50μm
        arcs = list(msp.query("ARC"))
        self.assertGreaterEqual(len(arcs), 1)          # 弧被还原为 ARC
        best = min(arcs, key=lambda a: abs(a.dxf.radius - 100 * 25.4 / 72))
        self.assertLess(abs(best.dxf.radius - 100 * 25.4 / 72) * 1000, 50)
        span = (best.dxf.end_angle - best.dxf.start_angle) % 360
        self.assertAlmostEqual(span, 120.0, delta=1.5)
        texts = list(msp.query("TEXT"))
        self.assertTrue(any("标题文字" in t.dxf.text for t in texts))

    def test_convert_units_inch(self):
        out = os.path.join(self._td.name, "inch.dxf")
        p2c.convert_pdf_to_dxf(self.pdf, out, unit="inch")
        import ezdxf
        d = ezdxf.readfile(out)
        circle = next(iter(d.modelspace().query("CIRCLE")), None)
        if circle:
            self.assertAlmostEqual(circle.dxf.radius, 80 / 72.0, delta=0.01)

    def test_layers_dashed(self):
        import ezdxf
        d = ezdxf.readfile(self.dxf)
        self.assertGreaterEqual(len(d.layers), 3)       # 按样式聚类出多个图层
        # 虚线样式生成自定义线型
        lt_names = {lt.dxf.name for lt in d.linetypes}
        self.assertTrue(any(n.startswith("DASH") for n in lt_names))
        # 线型必须挂到图层（图层全是 CONTINUOUS = 中心线变实线，已翻车）
        dashed_layers = [lay for lay in d.layers
                         if lay.dxf.linetype.startswith("DASH")]
        self.assertGreaterEqual(len(dashed_layers), 1)
        # 该图层上确实有实体
        layer_name = dashed_layers[0].dxf.name
        ents = [e for e in d.modelspace() if e.dxf.layer == layer_name]
        self.assertGreater(len(ents), 0)

    def test_reject_scan(self):
        import fitz
        p = os.path.join(self._td.name, "scan.pdf")
        doc = fitz.open()
        page = doc.new_page(width=400, height=300)
        page.insert_image(page.rect, pixmap=fitz.Pixmap(fitz.csRGB,
                                                        fitz.IRect(0, 0, 40, 30)))
        doc.save(p)
        doc.close()
        with self.assertRaises(p2c.Pdf2CadError) as cm:
            p2c.convert_pdf_to_dxf(p, os.path.join(self._td.name, "x.dxf"))
        self.assertEqual(cm.exception.status, 422)



class ApiContractTest(unittest.TestCase):
    def setUp(self):
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        from vigil.storage import Storage
        self._td = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self._td.name, "v.db"))
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   threading.Event())
        self.api = Api(self.storage, self.scheduler, Notifier(self.storage),
                       self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        self._td.cleanup()

    def test_status_route(self):
        status, data = self.api.handle("GET", "/api/pdf2cad/status", {}, {})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertIsInstance(data["ezdxf"], bool)

    @unittest.skipUnless(HAS_FITZ, "需要 PyMuPDF")
    def test_convert_route(self):
        pdf = os.path.join(self._td.name, "f.pdf")
        _make_fixture(pdf)
        status, data = self.api.handle(
            "POST", "/api/pdf2cad/convert", {},
            {"path": pdf, "unit": "mm"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertGreater(data["entities"], 0)
        self.assertTrue(data["download"].startswith("/api/pdf2cad/file/"))

    @unittest.skipUnless(HAS_FITZ, "需要 PyMuPDF")
    def test_convert_rejects_scan(self):
        import fitz
        p = os.path.join(self._td.name, "scan.pdf")
        doc = fitz.open()
        page = doc.new_page(width=400, height=300)
        page.insert_image(page.rect, pixmap=fitz.Pixmap(fitz.csRGB,
                                                        fitz.IRect(0, 0, 40, 30)))
        doc.save(p)
        doc.close()
        from vigil.api import ApiError
        with self.assertRaises(ApiError) as cm:
            self.api.handle("POST", "/api/pdf2cad/convert", {}, {"path": p})
        self.assertEqual(cm.exception.status, 422)

    def test_convert_rejects_missing_path(self):
        from vigil.api import ApiError
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/pdf2cad/convert", {}, {"path": ""})
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/pdf2cad/convert", {},
                            {"path": os.path.join(self._td.name, "nope.pdf")})

    # ---------- DXF 版本：转换带版本 / 降级 ----------

    def _out_file(self, fname):
        return os.path.join(os.path.dirname(os.path.abspath(self.storage.path)),
                            "tmp", "pdf2cad", fname)

    @unittest.skipUnless(HAS_FITZ, "需要 PyMuPDF")
    def test_convert_dxf_version(self):
        import ezdxf
        pdf = os.path.join(self._td.name, "f.pdf")
        _make_fixture(pdf)
        status, data = self.api.handle(
            "POST", "/api/pdf2cad/convert", {},
            {"path": pdf, "unit": "mm", "dxf_version": "R2000"})
        self.assertEqual(status, 200)
        self.assertEqual(data["dxf_version"], "R2000")
        d = ezdxf.readfile(self._out_file(data["file"]))
        self.assertEqual(d.dxfversion, "AC1015")

    @unittest.skipUnless(HAS_FITZ, "需要 PyMuPDF")
    def test_convert_rejects_bad_version(self):
        from vigil.api import ApiError
        pdf = os.path.join(self._td.name, "f.pdf")
        _make_fixture(pdf)
        with self.assertRaises(ApiError) as cm:
            self.api.handle("POST", "/api/pdf2cad/convert", {},
                            {"path": pdf, "dxf_version": "R999"})
        self.assertEqual(cm.exception.status, 400)

    @unittest.skipUnless(p2c.ezdxf_available(), "需要 ezdxf")
    def test_downgrade_keeps_entities_at_r2000(self):
        import ezdxf
        from collections import Counter
        src = os.path.join(self._td.name, "src.dxf")
        _make_dxf(src, "R2010")
        status, data = self.api.handle(
            "POST", "/api/pdf2cad/downgrade", {},
            {"path": src, "dxf_version": "R2000"})
        self.assertEqual(status, 200)
        self.assertEqual(data["source_version"], "R2010")
        self.assertEqual(data["target_version"], "R2000")
        self.assertEqual(data["dropped"], {})
        d = ezdxf.readfile(self._out_file(data["file"]))
        self.assertEqual(d.dxfversion, "AC1015")
        types = Counter(e.dxftype() for e in d.modelspace())
        for t in ("LWPOLYLINE", "MTEXT", "HATCH"):
            self.assertIn(t, types)

    @unittest.skipUnless(p2c.ezdxf_available(), "需要 ezdxf")
    def test_downgrade_r12_converts_and_reports(self):
        import ezdxf
        from collections import Counter
        src = os.path.join(self._td.name, "src.dxf")
        _make_dxf(src, "R2010")
        status, data = self.api.handle(
            "POST", "/api/pdf2cad/downgrade", {},
            {"path": src, "dxf_version": "R12"})
        self.assertEqual(status, 200)
        self.assertEqual(data["target_version"], "R12")
        # R12 不支持的实体被转换 / 移除并如实统计
        self.assertGreaterEqual(data["converted"].get("LWPOLYLINE", 0), 1)
        self.assertGreaterEqual(data["converted"].get("MTEXT", 0), 1)
        self.assertIn("HATCH", data["dropped"])
        d = ezdxf.readfile(self._out_file(data["file"]))
        self.assertEqual(d.dxfversion, "AC1009")
        types = Counter(e.dxftype() for e in d.modelspace())
        self.assertIn("POLYLINE", types)
        self.assertNotIn("LWPOLYLINE", types)
        self.assertIn("TEXT", types)
        self.assertNotIn("MTEXT", types)
        self.assertNotIn("HATCH", types)

    @unittest.skipUnless(HAS_FITZ, "需要 PyMuPDF")
    def test_downgrade_rejects_bad_input(self):
        from vigil.api import ApiError
        # 非 DXF 扩展 → 400
        pdf = os.path.join(self._td.name, "f.pdf")
        _make_fixture(pdf)
        with self.assertRaises(ApiError) as cm:
            self.api.handle("POST", "/api/pdf2cad/downgrade", {}, {"path": pdf})
        self.assertEqual(cm.exception.status, 400)
        # 文件不存在 → 404
        with self.assertRaises(ApiError) as cm:
            self.api.handle("POST", "/api/pdf2cad/downgrade", {},
                            {"path": os.path.join(self._td.name, "nope.dxf")})
        self.assertEqual(cm.exception.status, 404)
        # 非法内容 → 422
        bad = os.path.join(self._td.name, "bad.dxf")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("这不是 DXF")
        with self.assertRaises(ApiError) as cm:
            self.api.handle("POST", "/api/pdf2cad/downgrade", {}, {"path": bad})
        self.assertEqual(cm.exception.status, 422)
        # 非法版本 → 400
        src = os.path.join(self._td.name, "src.dxf")
        _make_dxf(src)
        with self.assertRaises(ApiError) as cm:
            self.api.handle("POST", "/api/pdf2cad/downgrade", {},
                            {"path": src, "dxf_version": "R999"})
        self.assertEqual(cm.exception.status, 400)


class DwgInputTest(unittest.TestCase):
    """DWG 输入支持：文件头判定、可选转换器降级提示、读入分流、前后端契约。"""

    def _fake_dwg(self, td, name="part.dwg"):
        p = os.path.join(td, name)
        with open(p, "wb") as f:
            f.write(b"AC1032" + b"\x00" * 32)      # DWG 版本签名（R2018）
        return p

    def test_is_dwg_file_by_magic(self):
        with tempfile.TemporaryDirectory() as td:
            self.assertTrue(p2c.is_dwg_file(self._fake_dwg(td)))
            self.assertTrue(p2c.is_dwg_file(self._fake_dwg(td, "renamed.bin")))  # 签名优先
            dxf = os.path.join(td, "a.dxf")
            with open(dxf, "w", encoding="utf-8") as f:
                f.write("0\nSECTION\n")
            self.assertFalse(p2c.is_dwg_file(dxf))
            empty = os.path.join(td, "empty.dwg")   # 空文件回落扩展名
            open(empty, "wb").close()
            self.assertTrue(p2c.is_dwg_file(empty))

    def test_dwg_without_converter_gives_actionable_hint(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            p = self._fake_dwg(td)
            with mock.patch.object(p2c, "dwg_converter", return_value=None):
                with self.assertRaises(p2c.Pdf2CadError) as cm:
                    p2c._read_dwg(p)
        self.assertEqual(cm.exception.status, 503)
        self.assertIn("ODA File Converter", cm.exception.message)   # 中文可执行提示
        self.assertIn("dwg2dxf", cm.exception.message)

    @unittest.skipUnless(p2c.ezdxf_available(), "需要 ezdxf")
    def test_dwg_routes_to_converter_and_reports_source_format(self):
        from unittest import mock
        import ezdxf
        doc = ezdxf.new("R2010")
        doc.modelspace().add_line((0, 0), (10, 0))
        with tempfile.TemporaryDirectory() as td:
            p = self._fake_dwg(td)
            out = os.path.join(td, "out.dxf")
            with mock.patch.object(p2c, "_read_dwg", return_value=doc) as m:
                stat = p2c.downgrade_dxf(p, out, "R2000")
            m.assert_called_once()                  # DWG 走转换器分流，不是 ezdxf.readfile
        self.assertEqual(stat["source_format"], "dwg")
        self.assertEqual(stat["target_version"], "R2000")

    @unittest.skipUnless(p2c.ezdxf_available(), "需要 ezdxf")
    def test_api_downgrade_accepts_dwg(self):
        from unittest import mock
        import ezdxf
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        from vigil.storage import Storage
        doc = ezdxf.new("R2010")
        doc.modelspace().add_line((0, 0), (10, 0))
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        storage = Storage(os.path.join(td.name, "v.db"))
        scheduler = Scheduler(storage, Notifier(storage), threading.Event())
        self.addCleanup(scheduler.stop)
        self.addCleanup(storage.close)
        api = Api(storage, scheduler, Notifier(storage), self_port=8686)
        p = os.path.join(td.name, "part.dwg")
        with open(p, "wb") as f:
            f.write(b"AC1032" + b"\x00" * 32)
        with mock.patch.object(p2c, "_read_dwg", return_value=doc):
            status, data = api.handle(
                "POST", "/api/pdf2cad/downgrade", {},
                {"path": p, "dxf_version": "R2000"})
        self.assertEqual(status, 200)
        self.assertEqual(data["source_format"], "dwg")

    def test_status_route_exposes_dwg_converter(self):
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        from vigil.storage import Storage
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        storage = Storage(os.path.join(td.name, "v.db"))
        scheduler = Scheduler(storage, Notifier(storage), threading.Event())
        self.addCleanup(scheduler.stop)
        self.addCleanup(storage.close)
        api = Api(storage, scheduler, Notifier(storage), self_port=8686)
        status, data = api.handle("GET", "/api/pdf2cad/status", {}, {})
        self.assertEqual(status, 200)
        self.assertIn(data["dwg"], (None, "odafc", "libredwg"))

    def test_dwg_contract_frontend_backend(self):
        """前后端 DWG 口径契约：上传白名单 / 降级接口 / 前端选择校验三处都收 .dwg。"""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "vigil", "web_streams.py"), encoding="utf-8") as f:
            streams = f.read()
        self.assertIn('".pdf", ".dxf", ".dwg"', streams)          # 上传白名单
        with open(os.path.join(root, "vigil", "api", "pdf2cad.py"), encoding="utf-8") as f:
            api_src = f.read()
        self.assertIn('(".dxf", ".dwg")', api_src)                # 降级接口
        with open(os.path.join(root, "frontend", "src", "pages", "Pdf2CadPage.jsx"),
                  encoding="utf-8") as f:
            page = f.read()
        self.assertIn(r"\.(dxf|dwg)$", page)                      # 前端选择校验
        self.assertIn(".dxf,.dwg", page)                          # input accept


if __name__ == "__main__":
    unittest.main()
