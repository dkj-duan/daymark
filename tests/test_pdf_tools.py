"""PDF 工具集测试：真 PyMuPDF 造小文件走全流程 + API 契约 + 保存模型。

处理与保存分离：run(body, out_dir) 产物进调用方给的目录；
/api/pdfs/save 才写入数据目录。本机缺 PyMuPDF 时整文件 skip。
"""
import base64
import importlib.util
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if importlib.util.find_spec("pymupdf") is None and importlib.util.find_spec("fitz") is None:
    raise unittest.SkipTest("本机未安装 PyMuPDF")

import pymupdf  # noqa: E402

from vigil.api import Api, ApiError  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.tools.pdf_tools import (  # noqa: E402
    PdfToolsError,
    run,
)
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.storage import Storage  # noqa: E402


def _make_pdf(path: str, pages: int, text: str = "hello") -> str:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"{text} p{i + 1}")
    doc.save(path)
    doc.close()
    return path


class PdfToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = self.tmp.name
        self.out = os.path.join(self.dir, "out")
        os.makedirs(self.out)
        self.a = _make_pdf(os.path.join(self.dir, "文档A.pdf"), 2)
        self.b = _make_pdf(os.path.join(self.dir, "doc-b.pdf"), 3)

    def _out(self):
        d = os.path.join(self.dir, f"out{len(os.listdir(self.dir))}")
        os.makedirs(d, exist_ok=True)
        return d

    def test_merge_produces_file_list(self):
        res = run({"tool": "merge", "paths": [self.a, self.b]}, self._out())
        self.assertEqual(res["count"], 1)
        self.assertEqual(res["pages"], 5)
        f = res["files"][0]
        self.assertTrue(os.path.isfile(f["path"]))
        self.assertEqual(f["size"], os.path.getsize(f["path"]))
        doc = pymupdf.open(f["path"])
        self.assertEqual(doc.page_count, 5)
        doc.close()

    def test_merge_needs_two_and_rejects_dup(self):
        with self.assertRaises(PdfToolsError):
            run({"tool": "merge", "paths": [self.a]}, self._out())
        with self.assertRaises(PdfToolsError):
            run({"tool": "merge", "paths": [self.a, self.a]}, self._out())

    def test_split_range_and_each(self):
        out = self._out()
        res = run({"tool": "split", "paths": [self.b],
                   "options": {"mode": "range", "ranges": "1-2"}}, out)
        self.assertEqual(res["count"], 1)
        self.assertIn("第1-2页", res["files"][0]["name"])
        doc = pymupdf.open(res["files"][0]["path"])
        self.assertEqual(doc.page_count, 2)
        doc.close()

        out = self._out()
        res = run({"tool": "split", "paths": [self.b],
                   "options": {"mode": "each"}}, out)
        self.assertEqual(res["count"], 3)
        self.assertTrue(all(f["name"].endswith(".pdf") for f in res["files"]))

    def test_split_bad_ranges(self):
        for bad in ("0-2", "abc", "10-20", "2-1"):
            with self.assertRaises(PdfToolsError):
                run({"tool": "split", "paths": [self.b],
                     "options": {"mode": "range", "ranges": bad}}, self._out())

    def test_compress_reports_sizes(self):
        res = run({"tool": "compress", "paths": [self.a]}, self._out())
        self.assertGreater(res["before"], 0)
        self.assertGreaterEqual(res["after"], 0)
        self.assertTrue(0 <= res["ratio"] <= 100)
        self.assertTrue(os.path.isfile(res["files"][0]["path"]))

    def test_to_images_png_and_jpg(self):
        res = run({"tool": "to-images", "paths": [self.b],
                   "options": {"dpi": 96, "format": "png"}}, self._out())
        self.assertEqual(res["count"], 3)
        self.assertTrue(all(f["name"].endswith(".png") for f in res["files"]))
        self.assertTrue(all(os.path.isfile(f["path"]) for f in res["files"]))

        res = run({"tool": "to-images", "paths": [self.b],
                   "options": {"dpi": 150, "format": "jpg", "ranges": "2"}}, self._out())
        self.assertEqual(res["count"], 1)
        self.assertTrue(res["files"][0]["name"].endswith(".jpg"))

    def test_to_images_rejects_bad_dpi_and_format(self):
        with self.assertRaises(PdfToolsError):
            run({"tool": "to-images", "paths": [self.b], "options": {"dpi": 999}}, self._out())
        with self.assertRaises(PdfToolsError):
            run({"tool": "to-images", "paths": [self.b], "options": {"format": "bmp"}}, self._out())

    def test_text(self):
        res = run({"tool": "text", "paths": [self.a]}, self._out())
        self.assertEqual(res["count"], 2)
        self.assertIn("hello p1", res["pages"][0]["text"])
        res = run({"tool": "text", "paths": [self.a], "options": {"ranges": "2"}}, self._out())
        self.assertEqual(res["pages"][0]["page"], 2)

    def test_protect_then_unlock_roundtrip(self):
        res = run({"tool": "protect", "paths": [self.a],
                   "options": {"user_pwd": "1234"}}, self._out())
        enc_path = res["files"][0]["path"]
        doc = pymupdf.open(enc_path)
        self.assertTrue(doc.needs_pass)
        doc.close()

        with self.assertRaises(PdfToolsError):
            run({"tool": "unlock", "paths": [enc_path], "options": {"password": "0000"}}, self._out())
        res = run({"tool": "unlock", "paths": [enc_path], "options": {"password": "1234"}}, self._out())
        dec_path = res["files"][0]["path"]
        doc = pymupdf.open(dec_path)
        self.assertFalse(doc.needs_pass)
        self.assertEqual(doc.page_count, 2)
        doc.close()

    def test_protect_requires_pwd(self):
        with self.assertRaises(PdfToolsError):
            run({"tool": "protect", "paths": [self.a], "options": {}}, self._out())
        with self.assertRaises(PdfToolsError):
            run({"tool": "unlock", "paths": [self.a], "options": {"password": "x"}}, self._out())

    def test_pages_rotate_delete_reorder(self):
        three = _make_pdf(os.path.join(self.dir, "3p.pdf"), 3)
        # 规格为 0-based：新顺序 = [原第2页旋转90°, 原第1页]，原第3页删除
        res = run({"tool": "pages", "paths": [three],
                   "options": {"pages": [{"page": 1, "rotate": 90},
                                          {"page": 0, "rotate": 0}]}}, self._out())
        self.assertEqual(res["count"], 1)
        doc = pymupdf.open(res["files"][0]["path"])
        self.assertEqual(doc.page_count, 2)
        # 第一页来自原第 2 页且叠加 90° 旋转
        self.assertEqual(doc[0].rotation, 90)
        self.assertIn("hello p2", doc[0].get_text())
        self.assertIn("hello p1", doc[1].get_text())
        doc.close()

    def test_pages_requires_spec_and_range(self):
        three = _make_pdf(os.path.join(self.dir, "3p2.pdf"), 3)
        with self.assertRaises(PdfToolsError):
            run({"tool": "pages", "paths": [three], "options": {}}, self._out())
        with self.assertRaises(PdfToolsError):
            run({"tool": "pages", "paths": [three],
                 "options": {"pages": [{"page": 9, "rotate": 0}]}}, self._out())
        with self.assertRaises(PdfToolsError):
            run({"tool": "pages", "paths": [three],
                 "options": {"pages": [{"page": 0, "rotate": 45}]}}, self._out())

    @unittest.skipUnless(importlib.util.find_spec("pdf2docx"), "未安装 pdf2docx")
    def test_to_word(self):
        r = run({"tool": "to-word", "paths": [self.a]}, self._out())
        self.assertEqual(r["count"], 1)
        self.assertTrue(r["files"][0]["name"].endswith(".docx"))
        self.assertGreater(r["files"][0]["size"], 500)
        self.assertEqual(r["pages"], 2)

    @unittest.skipUnless(importlib.util.find_spec("pdf2docx"), "未安装 pdf2docx")
    def test_to_word_missing_component_message(self):
        """组件未装时给可执行的中文安装提示（不抛裸英文栈）。"""
        import vigil.tools.pdf_tools as pt
        original = pt.word_available
        pt.word_available = lambda: False
        try:
            with self.assertRaises(PdfToolsError) as ctx:
                run({"tool": "to-word", "paths": [self.a]}, self._out())
            self.assertIn("pdf2docx", str(ctx.exception.message))
        finally:
            pt.word_available = original

    @unittest.skipUnless(importlib.util.find_spec("pptx"), "未安装 python-pptx")
    def test_to_ppt(self):
        r = run({"tool": "to-ppt", "paths": [self.a], "options": {"dpi": 100}},
                self._out())
        self.assertEqual(r["count"], 1)
        self.assertTrue(r["files"][0]["name"].endswith(".pptx"))
        self.assertEqual(r["pages"], 2)

    def test_images_to_pdf(self):
        from PIL import Image
        img_paths = []
        for i, size in enumerate([(100, 50), (60, 60)]):
            p = os.path.join(self.dir, f"img{i}.png")
            Image.new("RGB", size, (200, 30, 30)).save(p)
            img_paths.append(p)
        res = run({"tool": "images", "paths": img_paths,
                   "options": {"dpi": 72}}, self._out())
        self.assertEqual(res["count"], 1)
        doc = pymupdf.open(res["files"][0]["path"])
        self.assertEqual(doc.page_count, 2)
        # 72 DPI 下 1px = 1pt
        self.assertAlmostEqual(doc[0].rect.width, 100, delta=0.5)
        self.assertAlmostEqual(doc[0].rect.height, 50, delta=0.5)
        doc.close()

    def test_progress_callback_fires(self):
        calls = []
        run({"tool": "merge", "paths": [self.a, self.b]}, self._out(),
            progress=calls.append)
        self.assertTrue(calls)
        self.assertAlmostEqual(calls[-1], 1.0)

    def test_page_thumbs(self):
        three = _make_pdf(os.path.join(self.dir, "th.pdf"), 3)
        out = os.path.join(self.dir, "thumbs-out")
        os.makedirs(out, exist_ok=True)
        from vigil.tools import pdf_tools
        thumbs = pdf_tools.page_thumbs(three, out)
        self.assertEqual(len(thumbs), 3)
        self.assertTrue(all(os.path.isfile(t["path"]) for t in thumbs))
        self.assertEqual([t["page"] for t in thumbs], [1, 2, 3])

    def test_input_validation(self):
        with self.assertRaises(PdfToolsError):
            run({"tool": "compress", "paths": [os.path.join(self.dir, "缺.pdf")]}, self._out())
        with self.assertRaises(PdfToolsError):
            run({"tool": "compress", "paths": [self.a.replace(".pdf", ".txt")]}, self._out())
        with self.assertRaises(PdfToolsError):
            run({"tool": "nope", "paths": [self.a]}, self._out())

    def test_split_every_groups_and_odd_even(self):
        five = _make_pdf(os.path.join(self.dir, "5p.pdf"), 5)
        res = run({"tool": "split", "paths": [five], "options": {"mode": "every", "step": 2}}, self._out())
        self.assertEqual(res["count"], 3)

        res_g = run({"tool": "split", "paths": [five], "options": {"mode": "groups", "ranges": "1-2; 3-5"}}, self._out())
        self.assertEqual(res_g["count"], 2)

        res_oe = run({"tool": "split", "paths": [five], "options": {"mode": "odd_even"}}, self._out())
        self.assertEqual(res_oe["count"], 2)
        with pymupdf.open(res_oe["files"][0]["path"]) as d:
            self.assertEqual(d.page_count, 3)

    def test_merge_bookmarks_and_normalize(self):
        res = run(
            {"tool": "merge", "paths": [self.a, self.b],
             "options": {"add_bookmarks": True, "normalize_size": "a4",
                         "ranges_map": {self.b: "1-2"}}},
            self._out(),
        )
        self.assertEqual(res["pages"], 4)
        with pymupdf.open(res["files"][0]["path"]) as d:
            self.assertEqual(d.page_count, 4)
            self.assertEqual(len(d.get_toc()), 2)

    def test_to_images_zip_and_jpg_quality(self):
        res = run({"tool": "to-images", "paths": [self.b],
                   "options": {"dpi": 96, "format": "jpg", "quality": 70, "zip": True}}, self._out())
        self.assertTrue(any(f["name"].endswith(".zip") for f in res["files"]))
        self.assertEqual(sum(1 for f in res["files"] if f["name"].endswith(".jpg")), 3)

    def test_images_to_pdf_a4_and_margin(self):
        from PIL import Image
        p = os.path.join(self.dir, "wide.png")
        Image.new("RGB", (400, 200), (20, 120, 220)).save(p)
        res = run({"tool": "images", "paths": [p],
                   "options": {"page_size": "a4", "orientation": "landscape", "margin_mm": 10}}, self._out())
        with pymupdf.open(res["files"][0]["path"]) as d:
            self.assertGreater(d[0].rect.width, d[0].rect.height)

    def test_pages_insert_blank_and_duplicate(self):
        res = run({"tool": "pages", "paths": [self.a],
                   "options": {"pages": [{"page": 0, "rotate": 0}, {"blank": True}, {"page": 0, "rotate": 90}]}},
                  self._out())
        with pymupdf.open(res["files"][0]["path"]) as d:
            self.assertEqual(d.page_count, 3)

    def test_text_export_txt_and_md(self):
        res = run({"tool": "text", "paths": [self.a], "options": {"export_format": "md"}}, self._out())
        self.assertEqual(len(res["files"]), 1)
        self.assertTrue(res["files"][0]["name"].endswith(".md"))

    def test_watermark_and_pagenum(self):
        wm = run({"tool": "watermark", "paths": [self.a],
                  "options": {"kind": "text", "text": "内部资料", "layout": "tile", "opacity": 0.2}},
                 self._out())
        self.assertEqual(wm["pages"], 2)
        with pymupdf.open(wm["files"][0]["path"]) as d:
            self.assertIn("内部资料", d[0].get_text())

        pn = run({"tool": "pagenum", "paths": [self.a],
                  "options": {"template": "第 {page} / {total} 页", "header_text": "{name}", "skip_first": True}},
                 self._out())
        self.assertEqual(pn["pages"], 1)
        with pymupdf.open(pn["files"][0]["path"]) as d:
            self.assertIn("第 2 / 2 页", d[1].get_text())

    @unittest.skipUnless(importlib.util.find_spec("openpyxl"), "未安装 openpyxl")
    def test_to_excel_extracts_table(self):
        tbl_pdf = os.path.join(self.dir, "table.pdf")
        doc = pymupdf.open()
        page = doc.new_page()
        # 画简单 2x2 表格
        for x in (50, 200, 350):
            page.draw_line((x, 50), (x, 110))
        for y in (50, 80, 110):
            page.draw_line((50, y), (350, y))
        page.insert_text((60, 70), "Name")
        page.insert_text((210, 70), "Score")
        page.insert_text((60, 100), "Alice")
        page.insert_text((210, 100), "95")
        doc.save(tbl_pdf)
        doc.close()
        res = run({"tool": "to-excel", "paths": [tbl_pdf], "options": {"sheet_mode": "per-table"}}, self._out())
        self.assertEqual(res["tables"], 1)
        self.assertTrue(res["files"][0]["name"].endswith(".xlsx"))

    def test_to_markdown(self):
        res = run({"tool": "to-md", "paths": [self.a]}, self._out())
        self.assertTrue(res["files"][0]["name"].endswith(".md"))
        self.assertIn("hello p1", res["markdown"])

    def test_inspect_pdf(self):
        from vigil.tools.pdf_tools import inspect_pdf
        info = inspect_pdf(self.b)
        self.assertEqual(info["pages"], 3)
        self.assertFalse(info["encrypted"])
        self.assertTrue(info["has_text"])

    @unittest.skipUnless(importlib.util.find_spec("rapidocr_onnxruntime"), "未安装 rapidocr")
    def test_ocr_searchable_pdf_roundtrip(self):
        img_pdf = os.path.join(self.dir, "scan.pdf")
        pix = pymupdf.open(self.a)[0].get_pixmap(matrix=pymupdf.Matrix(2, 2))
        d = pymupdf.open()
        p = d.new_page(width=pix.width, height=pix.height)
        p.insert_image(p.rect, stream=pix.tobytes("png"))
        d.save(img_pdf)
        d.close()
        res = run({"tool": "ocr", "paths": [img_pdf], "options": {"mode": "searchable", "dpi": 150}}, self._out())
        self.assertEqual(res["mode"], "searchable")
        with pymupdf.open(res["files"][0]["path"]) as out_doc:
            self.assertIn("hello", out_doc[0].get_text().lower())

    def test_redact_removes_underlying_text(self):
        p = os.path.join(self.dir, "secret.pdf")
        d = pymupdf.open()
        page = d.new_page()
        page.insert_text((72, 72), "Phone: 13812345678 Email: foo@bar.com SecretToken")
        d.save(p)
        d.close()
        res = run(
            {"tool": "redact", "paths": [p],
             "options": {"patterns": ["phone", "email"], "keywords": "SecretToken"}},
            self._out(),
        )
        self.assertGreaterEqual(res["redactions"], 3)
        with pymupdf.open(res["files"][0]["path"]) as out_doc:
            txt = out_doc[0].get_text()
            self.assertNotIn("13812345678", txt)
            self.assertNotIn("foo@bar.com", txt)
            self.assertNotIn("SecretToken", txt)

    def test_metadata_edit_and_clear(self):
        res = run(
            {"tool": "metadata", "paths": [self.a],
             "options": {"title": "测试标题", "author": "小明", "keywords": "a,b"}},
            self._out(),
        )
        with pymupdf.open(res["files"][0]["path"]) as out_doc:
            self.assertEqual(out_doc.metadata["title"], "测试标题")
            self.assertEqual(out_doc.metadata["author"], "小明")

        res2 = run(
            {"tool": "metadata", "paths": [res["files"][0]["path"]],
             "options": {"clear_all": True}},
            self._out(),
        )
        with pymupdf.open(res2["files"][0]["path"]) as out_doc:
            self.assertEqual(out_doc.metadata["title"], "")

    def test_crop_auto_and_manual(self):
        res = run({"tool": "crop", "paths": [self.a], "options": {"mode": "auto", "margin_mm": 5}}, self._out())
        self.assertEqual(res["cropped"], 2)
        with pymupdf.open(self.a) as orig, pymupdf.open(res["files"][0]["path"]) as out_doc:
            self.assertLess(out_doc[0].rect.width, orig[0].rect.width)

        res_m = run({"tool": "crop", "paths": [self.a],
                     "options": {"mode": "manual", "top_mm": 10, "bottom_mm": 10, "left_mm": 10, "right_mm": 10}},
                    self._out())
        self.assertEqual(res_m["cropped"], 2)

    def test_stamp_places_image(self):
        from PIL import Image
        seal = os.path.join(self.dir, "seal.png")
        Image.new("RGBA", (120, 120), (220, 20, 20, 200)).save(seal)
        res = run(
            {"tool": "stamp", "paths": [self.b],
             "options": {"image_path": seal, "target": "last", "pos_x": 0.8, "pos_y": 0.8}},
            self._out(),
        )
        self.assertEqual(res["pages"], 1)
        with pymupdf.open(res["files"][0]["path"]) as out_doc:
            self.assertEqual(len(out_doc[0].get_images()), 0)
            self.assertEqual(len(out_doc[-1].get_images()), 1)

    def test_watermark_underlay_option(self):
        wm = run({"tool": "watermark", "paths": [self.a],
                  "options": {"kind": "text", "text": "底层水印", "overlay": False, "layout": "center"}},
                 self._out())
        self.assertEqual(wm["pages"], 2)
        with pymupdf.open(wm["files"][0]["path"]) as d:
            self.assertIn("底层水印", d[0].get_text())


class PdfApiContractTest(unittest.TestCase):
    """路由契约：形状不漂移、参数错误 4xx、保存模型安全。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.pdf = _make_pdf(os.path.join(cls.tmp.name, "t.pdf"), 1)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def _call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_status_shape(self):
        status, data = self._call("GET", "/api/pdfs/status")
        self.assertEqual(status, 200)
        self.assertIn("available", data)
        self.assertIn("hint", data)

    def test_process_validation_errors(self):
        with self.assertRaises(ApiError):
            self._call("POST", "/api/pdfs/process", {"tool": "compress", "paths": []})
        with self.assertRaises(ApiError):
            self._call("POST", "/api/pdfs/process", {"tool": "nope", "paths": [self.pdf]})

    def _wait_job(self, job_id, timeout=15.0):
        import time as _t
        deadline = _t.time() + timeout
        while _t.time() < deadline:
            _s, data = self._call("GET", "/api/pdfs/progress",
                                  query={"job_id": [job_id]})
            if data.get("status") in ("done", "error"):
                return data
            _t.sleep(0.05)
        raise AssertionError("job timeout")

    def test_process_is_async_and_roundtrips(self):
        status, data = self._call("POST", "/api/pdfs/process",
                                  {"tool": "text", "paths": [self.pdf]})
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "queued")
        self.assertTrue(data["job_id"])
        job = self._wait_job(data["job_id"])
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"]["count"], 1)
        self.assertIn("hello p1", job["result"]["pages"][0]["text"])

    def test_process_job_error_surface(self):
        status, data = self._call("POST", "/api/pdfs/process",
                                  {"tool": "compress",
                                   "paths": [os.path.join(self.tmp.name, "缺.pdf")]})
        self.assertEqual(status, 200)
        job = self._wait_job(data["job_id"])
        self.assertEqual(job["status"], "error")
        self.assertIn("不存在", job["error"])

    def test_process_then_save_roundtrip(self):
        """处理进临时目录 → 保存写入 daymark-pdfs-日期 → 同名加序号 → 越界拒绝。
        保存显式传 target_dir 到临时目录，绝不写真实数据目录。"""
        status, data = self._call("POST", "/api/pdfs/process",
                                  {"tool": "compress", "paths": [self.pdf]})
        self.assertEqual(status, 200)
        job = self._wait_job(data["job_id"])
        self.assertEqual(job["status"], "done")
        item = job["result"]["files"][0]
        self.assertIn(os.path.join("tmp", "pdf-results"), item["path"])

        target = os.path.join(self.tmp.name, "save-here")
        status, saved = self._call("POST", "/api/pdfs/save",
                                   {"items": [item], "target_dir": target})
        self.assertEqual(status, 200)
        self.assertIn("daymark-pdfs-", saved["path"])
        self.assertTrue(saved["path"].startswith(os.path.abspath(target)))
        self.assertTrue(os.path.isfile(saved["saved"][0]["path"]))

        status, saved2 = self._call("POST", "/api/pdfs/save",
                                    {"items": [item], "target_dir": target})
        self.assertEqual(saved2["saved"][0]["name"],
                         item["name"].replace(".pdf", "-2.pdf"))

        with self.assertRaises(ApiError):
            self._call("POST", "/api/pdfs/save", {
                "items": [{"name": "x.pdf", "path": "C:/Windows/notepad.exe"}]})

    def test_output_dir_settings_roundtrip(self):
        self._call("POST", "/api/settings", {"pdfs": {"output_dir": "D:\\pdf-out"}})
        _, view = self._call("GET", "/api/settings")
        self.assertEqual(view["pdfs"]["output_dir"], "D:\\pdf-out")
        self._call("POST", "/api/settings", {"pdfs": {"output_dir": ""}})
        _, view = self._call("GET", "/api/settings")
        self.assertEqual(view["pdfs"]["output_dir"], "")


if __name__ == "__main__":
    unittest.main()
