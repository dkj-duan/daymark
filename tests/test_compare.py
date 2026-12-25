"""对比引擎：文本 diff IR 与图片像素对比。"""
import importlib.util
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import compare as cmp_mod

_HAS_PIL = importlib.util.find_spec("PIL") is not None


class DiffTextTest(unittest.TestCase):
    def test_identical(self):
        r = cmp_mod.diff_text("a\nb\nc", "a\nb\nc")
        self.assertTrue(r["same"])
        self.assertEqual(r["stats"], {"added": 0, "removed": 0, "changed": 0})
        self.assertTrue(all(b["type"] == "equal" for b in r["blocks"]))

    def test_insert_and_delete(self):
        r = cmp_mod.diff_text("a\nb\nc", "a\nx\nc")
        # 一处 replace：b → x
        self.assertEqual(r["stats"]["changed"], 1)
        rep = next(b for b in r["blocks"] if b["type"] == "replace")
        self.assertEqual(rep["left"][0][1], "b")
        self.assertEqual(rep["right"][0][1], "x")

        r2 = cmp_mod.diff_text("a\nb", "a\nb\nc\nd")
        self.assertEqual(r2["stats"]["added"], 2)
        ins = next(b for b in r2["blocks"] if b["type"] == "insert")
        self.assertEqual([row[1] for row in ins["right"]], ["c", "d"])

        r3 = cmp_mod.diff_text("a\nb\nc\nd", "a\nb")
        self.assertEqual(r3["stats"]["removed"], 2)

    def test_replace_inline_char_segments_cjk(self):
        """行内字符级高亮：中文按字符切，等前缀/后缀不带标色。"""
        r = cmp_mod.diff_text("你好世界", "你好vigil")
        rep = next(b for b in r["blocks"] if b["type"] == "replace")
        _, _, a_segs = rep["left"][0]
        _, _, b_segs = rep["right"][0]
        self.assertEqual(a_segs, [["你好", "eq"], ["世界", "del"]])
        self.assertEqual(b_segs, [["你好", "eq"], ["vigil", "add"]])

    def test_replace_with_unequal_lines_degrades_to_pure_add_del(self):
        # 1 行对 2 行：difflib 给出 replace(b → x,y)，多出的行退化为纯新增（segs=None）
        r = cmp_mod.diff_text("a\nb\nc", "a\nx\ny\nc")
        rep = next(b for b in r["blocks"] if b["type"] == "replace")
        self.assertEqual(len(rep["left"]), 1)
        self.assertEqual(len(rep["right"]), 2)
        self.assertEqual(rep["left"][0][1], "b")
        self.assertEqual(rep["right"][0][1], "x")
        self.assertIsNone(rep["right"][1][2])   # 纯新增行无行内分段
        self.assertEqual(r["stats"]["changed"], 1)
        self.assertEqual(r["stats"]["added"], 1)

    def test_ignore_ws_and_case_options(self):
        r1 = cmp_mod.diff_text("Hello   World\n  foo", "hello world\nfoo",
                               ignore_ws=True, ignore_case=True)
        self.assertTrue(r1["same"])
        self.assertEqual(r1["stats"], {"added": 0, "removed": 0, "changed": 0})
        r2 = cmp_mod.diff_text("Hello   World", "Hello World", ignore_ws=True)
        self.assertTrue(r2["same"])
        r3 = cmp_mod.diff_text("Hello", "hello", ignore_case=False)
        self.assertFalse(r3["same"])

    def test_oversize_rejected(self):
        big = "x" * (cmp_mod.MAX_TEXT_CHARS + 1)
        with self.assertRaises(cmp_mod.CompareError) as ctx:
            cmp_mod.diff_text(big, "a")
        self.assertEqual(ctx.exception.status, 400)
        many = "\n".join(["x"] * (cmp_mod.MAX_TEXT_LINES + 1))
        with self.assertRaises(cmp_mod.CompareError):
            cmp_mod.diff_text(many, "a")


class ReadTextFileTest(unittest.TestCase):
    def test_utf8_and_gbk(self):
        tmp = tempfile.mkdtemp()
        try:
            u8 = os.path.join(tmp, "u8.txt")
            with open(u8, "w", encoding="utf-8") as f:
                f.write("中文内容")
            self.assertEqual(cmp_mod.read_text_file(u8), "中文内容")
            gk = os.path.join(tmp, "gbk.txt")
            with open(gk, "w", encoding="gbk") as f:
                f.write("中文内容")
            self.assertEqual(cmp_mod.read_text_file(gk), "中文内容")
            with self.assertRaises(cmp_mod.CompareError) as ctx:
                cmp_mod.read_text_file(os.path.join(tmp, "gone.txt"))
            self.assertEqual(ctx.exception.status, 400)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_peek_text_truncates_at_line_boundary(self):
        """选中即预览：与 read_text_file 同链、超限截到行边界、行数按全文报。"""
        tmp = tempfile.mkdtemp()
        try:
            small = os.path.join(tmp, "small.txt")
            with open(small, "w", encoding="utf-8", newline="") as f:
                f.write("第一行\n第二行\n第三行")
            d = cmp_mod.peek_text(small)
            self.assertEqual(d["text"], "第一行\n第二行\n第三行")
            self.assertFalse(d["truncated"])
            self.assertEqual(d["total_lines"], 3)
            self.assertEqual(d["shown_lines"], 3)

            big = os.path.join(tmp, "big.txt")
            line = "x" * 99 + "\n"          # 每行 100 字符，好算边界
            with open(big, "w", encoding="utf-8", newline="") as f:
                f.write(line * 5000)         # 50 万字符 > PEEK_MAX_CHARS
            d = cmp_mod.peek_text(big)
            self.assertTrue(d["truncated"])
            self.assertLessEqual(len(d["text"]), cmp_mod.PEEK_MAX_CHARS)
            self.assertTrue(d["text"].endswith("x"))   # 截到行边界：不带半个换行
            self.assertEqual(d["text"].count("\n"), cmp_mod.PEEK_MAX_CHARS // 100 - 1)
            # 行数口径 = 编辑器行号口径（结尾换行不算新行）
            self.assertEqual(d["total_lines"], 5000)
            self.assertEqual(d["shown_lines"], 2000)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(_HAS_PIL, "需要 Pillow")
class DiffImagesTest(unittest.TestCase):
    def _make(self, path, color, size=(60, 40)):
        from PIL import Image
        Image.new("RGB", size, color).save(path)

    def test_identical_and_diff_and_size_mismatch(self):
        import shutil
        tmp = tempfile.mkdtemp()
        try:
            a = os.path.join(tmp, "a.png")
            b = os.path.join(tmp, "b.png")
            c = os.path.join(tmp, "c.png")
            self._make(a, (255, 0, 0))
            self._make(b, (255, 0, 0))
            self._make(c, (0, 0, 255))
            base = os.path.join(tmp, "cache")

            r1 = cmp_mod.diff_images(a, b, base)
            self.assertTrue(r1["same_size"])
            self.assertTrue(r1["identical"])
            self.assertIsNone(r1["diff_url"])

            r2 = cmp_mod.diff_images(a, c, base)
            self.assertEqual(r2["changed_ratio"], 1.0)
            self.assertTrue(r2["diff_url"])
            from vigil.storage import Storage
            import sqlite3
            # diff.png 落盘且可从 URL 结构还原路径
            png = os.path.join(base, r2["diff_url"].split("/")[-2], "diff.png")
            self.assertTrue(os.path.isfile(png))
            self.assertTrue(os.path.getsize(png) > 0)

            self._make(os.path.join(tmp, "d.png"), (255, 0, 0), size=(30, 20))
            r3 = cmp_mod.diff_images(a, os.path.join(tmp, "d.png"), base)
            self.assertFalse(r3["same_size"])
            self.assertIsNone(r3["changed_ratio"])
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class DocxExtractorTest(unittest.TestCase):
    """OOXML 解析（纯标准库）：手工构造最小 docx/pptx/xlsx 夹具。"""

    def _write_zip(self, path, entries):
        import zipfile
        with zipfile.ZipFile(path, "w") as zf:
            for name, data in entries.items():
                zf.writestr(name, data)

    def test_extract_docx(self):
        import zipfile
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "a.docx")
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr("word/document.xml", (
                    '<?xml version="1.0"?><w:document '
                    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    '<w:body><w:p><w:r><w:t>第一段</w:t></w:r></w:p>'
                    '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>A1</w:t></w:r></w:p></w:tc>'
                    '<w:tc><w:p><w:r><w:t>B1</w:t></w:r></w:p></w:tc></w:tr></w:tbl>'
                    '</w:body></w:document>'))
            text = cmp_mod.extract_docx_text(p)
            self.assertIn("第一段", text)
            self.assertIn("| A1 | B1 |", text)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_extract_pptx(self):
        import zipfile
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "a.pptx")
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr("ppt/slides/slide2.xml", (
                    '<?xml version="1.0"?><p:sld '
                    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                    '<a:txBody><a:p><a:r><a:t>第二页文字</a:t></a:r></a:p></a:txBody></p:sld>'))
                zf.writestr("ppt/slides/slide1.xml", (
                    '<?xml version="1.0"?><p:sld '
                    'xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                    '<a:txBody><a:p><a:r><a:t>第一页文字</a:t></a:r></a:p></a:txBody></p:sld>'))
            text = cmp_mod.extract_pptx_text(p)
            # 按 slide 编号排序而不是字典序（slide10 应排在 slide2 后）
            self.assertLess(text.index("第一页文字"), text.index("第二页文字"))
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_extract_xlsx_stdlib(self):
        import zipfile
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "a.xlsx")
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr("xl/sharedStrings.xml", (
                    '<?xml version="1.0"?><sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                    'count="2" uniqueCount="2"><si><t>名称</t></si><si><t>苹果</t></si></sst>'))
                zf.writestr("xl/worksheets/sheet1.xml", (
                    '<?xml version="1.0"?><worksheet '
                    'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    '<sheetData>'
                    '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c></row>'
                    '<row r="2"><c r="A2"><v>1</v></c><c r="B2"><v>3.5</v></c></row>'
                    '</sheetData></worksheet>'))
            text = cmp_mod.extract_xlsx_text(p)
            self.assertIn("名称 | 苹果", text)
            self.assertIn("1 | 3.5", text)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)

    def test_unsupported_ext_message(self):
        tmp = tempfile.mkdtemp()
        try:
            p = os.path.join(tmp, "a.exe")
            with open(p, "wb") as f:
                f.write(b"MZ")
            with self.assertRaises(cmp_mod.CompareError) as ctx:
                cmp_mod.read_text_file(p)
            self.assertIn("暂不支持", ctx.exception.message)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


class CompareApiContractTest(unittest.TestCase):
    """API 契约：空内容 400 / 文件缺失 400 / 正常路径 200。"""

    @classmethod
    def setUpClass(cls):
        import threading
        import tempfile as tf
        from vigil.storage import Storage
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        from vigil.app import VigilApp
        cls.tmp = tf.mkdtemp()
        cls.storage = Storage(os.path.join(cls.tmp, "t.db"))
        cls.stop = threading.Event()
        cls.scheduler = Scheduler(cls.storage, Notifier(cls.storage), cls.stop)
        cls.api = VigilApp(cls.storage, cls.scheduler, cls.scheduler.notifier).api

    @classmethod
    def tearDownClass(cls):
        import shutil
        cls.stop.set()
        cls.scheduler.stop()
        cls.storage.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_text_both_empty_400(self):
        with self.assertRaises(Exception) as ctx:
            self.api.compare_text(None, {}, {"left": {"text": ""}, "right": {"text": ""}})
        self.assertIn("400", str(getattr(ctx.exception, "status", ctx.exception)))

    def test_image_missing_file_400(self):
        with self.assertRaises(Exception):
            self.api.compare_image(None, {}, {
                "left": {"path": os.path.join(self.tmp, "gone.png")},
                "right": {"path": os.path.join(self.tmp, "gone2.png")},
            })

    def test_image_200_response_has_full_shape(self):
        """前端契约：200 响应必须带 left/right 原图路径与全部渲染字段——
        缺任何一个，图片对比页会直接 TypeError 白屏。"""
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("需要 Pillow")
        a = os.path.join(self.tmp, "a.png")
        b = os.path.join(self.tmp, "b.png")
        Image.new("RGB", (40, 30), (200, 0, 0)).save(a)
        Image.new("RGB", (40, 30), (200, 0, 0)).save(b)
        code, d = self.api.compare_image(None, {}, {
            "left": {"path": a}, "right": {"path": b},
        })
        self.assertEqual(code, 200)
        for key in ("same_size", "size_a", "size_b", "identical",
                    "changed_ratio", "diff_url", "left", "right"):
            self.assertIn(key, d, f"响应缺少字段：{key}")
        self.assertEqual(d["left"]["path"], a)
        self.assertEqual(d["right"]["path"], b)
        self.assertTrue(d["identical"])

    def test_text_with_path_200(self):
        p = os.path.join(self.tmp, "a.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write("你好世界")
        code, d = self.api.compare_text(None, {}, {
            "left": {"path": p}, "right": {"text": "你好vigil"},
        })
        self.assertEqual(code, 200)
        self.assertFalse(d["same"])
        rep = next(b for b in d["blocks"] if b["type"] == "replace")
        self.assertEqual(rep["left"][0][2], [["你好", "eq"], ["世界", "del"]])

    def test_peek_200_and_400(self):
        """选中即预览契约：200 带 text/truncated/shown_lines/total_lines；缺路径/缺文件 400。"""
        p = os.path.join(self.tmp, "peek.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write("一行\n二行")
        code, d = self.api.compare_peek(None, {}, {"path": p})
        self.assertEqual(code, 200)
        for key in ("text", "truncated", "shown_lines", "total_lines"):
            self.assertIn(key, d, f"响应缺少字段：{key}")
        self.assertEqual(d["total_lines"], 2)
        with self.assertRaises(Exception) as ctx:
            self.api.compare_peek(None, {}, {"path": ""})
        self.assertIn("400", str(getattr(ctx.exception, "status", ctx.exception)))
        with self.assertRaises(Exception):
            self.api.compare_peek(None, {}, {"path": os.path.join(self.tmp, "gone.txt")})


class CompareFileRouteTest(unittest.TestCase):
    r"""对比缓存文件路由：名字含连字符（p1-a.png）曾因 \w+ 不含 - 全部 404。"""

    def test_regex_matches_hyphenated_names(self):
        import re
        from vigil.app import COMPARE_FILE_RE
        self.assertIsNotNone(
            COMPARE_FILE_RE.match('/api/compare/file/0123456789abcdef/p1-a.png'))
        self.assertIsNotNone(
            COMPARE_FILE_RE.match('/api/compare/file/0123456789abcdef/diff.png'))
        self.assertIsNone(
            COMPARE_FILE_RE.match('/api/compare/file/zz/../../etc/passwd.png'))


@unittest.skipUnless(_HAS_PIL and importlib.util.find_spec("fitz") is not None,
                     "需要 Pillow 与 PyMuPDF")
class PdfHttpRoundTripTest(unittest.TestCase):
    """端到端：跑真实 HTTP 服务，验证对比响应里的页面图片 URL 能取到 PNG。"""

    def test_pdf_page_images_served(self):
        import shutil
        import threading
        import urllib.request
        import json as json_mod
        from vigil.storage import Storage
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        from vigil.app import VigilApp, VigilServer

        tmp = tempfile.mkdtemp()
        import pymupdf
        a = os.path.join(tmp, "a.pdf")
        b = os.path.join(tmp, "b.pdf")
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "page one v1")
        doc.save(a)
        doc.close()
        doc = pymupdf.open()
        doc.new_page().insert_text((72, 72), "page one v2")
        doc.new_page().insert_text((72, 72), "page two")
        doc.save(b)
        doc.close()

        storage = Storage(os.path.join(tmp, "t.db"))
        stop = threading.Event()
        scheduler = Scheduler(storage, Notifier(storage), stop)
        app = VigilApp(storage, scheduler, scheduler.notifier)
        server = VigilServer(("127.0.0.1", 0), app)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            body = json_mod.dumps({
                "left": {"path": a}, "right": {"path": b},
            }).encode()
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/compare/text", data=body,
                headers={"Content-Type": "application/json"})
            d = json_mod.loads(urllib.request.urlopen(req, timeout=30).read())
            self.assertEqual(d["type"], "pdf")
            self.assertEqual(len(d["pages"]), 2)
            url = f"http://127.0.0.1:{port}{d['pages'][0]['a']}"
            img = urllib.request.urlopen(url, timeout=30)
            self.assertEqual(img.status, 200)
            self.assertEqual(img.headers.get("Content-Type"), "image/png")
            self.assertTrue(img.read(4).startswith(b"\x89PNG"))
        finally:
            stop.set()
            scheduler.stop()
            storage.close()
            server.shutdown()
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
