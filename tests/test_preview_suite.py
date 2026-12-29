"""全能文件预览套件单测：覆盖所有新增解析器、安全读闸、边界处理与 API 路由。"""
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile

from vigil import peek
from vigil.api import Api, ApiError
from vigil.storage import Storage
from vigil.tools import file_manager as fm
from vigil.tools import preview_data, preview_extra
from vigil.web_streams import FileStreamsMixin


class PreviewSuiteTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = self.td.name

    def tearDown(self):
        self.td.cleanup()

    def _p(self, name: str) -> str:
        return os.path.join(self.root, name)

    def test_kind_and_peek_profiles(self):
        cases = {
            "app.sqlite3": ("sqlite", "sqlite"),
            "Inter.woff2": ("font", "font"),
            "fullchain.pem": ("cert", "cert"),
            "mail.eml": ("email", "email"),
            "outlook.msg": ("email", "email"),
            "analysis.ipynb": ("notebook", "notebook"),
            "plan.dxf": ("cad", "cad"),
            "part.stl": ("model3d", "model3d"),
            "scene.glb": ("model3d", "model3d"),
            "events.parquet": ("parquet", "table"),
            "book.epub": ("pdf", "pdf"),
            "comic.cbz": ("pdf", "pdf"),
            "legacy.xls": ("office", "xlsx"),
            "sheet.ods": ("office", "xlsx"),
            "doc.odt": ("office", "docx"),
            "memo.rtf": ("office", "docx"),
            "photo.heic": ("image", "image"),
            "raw.cr2": ("image", "image"),
            "pkg.apk": ("archive", "archive"),
            "lib.whl": ("archive", "archive"),
            "bundle.rar": ("archive", "archive"),
            "sdk.chm": ("chm", "docx"),
        }
        for name, (exp_kind, exp_prof) in cases.items():
            self.assertEqual(fm.kind_of(name), exp_kind, f"kind_of({name})")
            self.assertEqual(peek.preview_profile(name), exp_prof, f"profile({name})")

    def test_sqlite_ro_preview(self):
        db = self._p("sample.sqlite")
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT, raw BLOB)")
        conn.execute("INSERT INTO users VALUES (1, 'Alice', ?)", (b"\x01\x02\x03\x04",))
        conn.execute("INSERT INTO users VALUES (2, '张三', NULL)")
        conn.execute("CREATE VIEW v_names AS SELECT name FROM users")
        conn.commit()
        conn.close()

        res = fm.read_sqlite_preview(db)
        self.assertEqual(res["table_total"], 2)
        self.assertEqual(res["active_table"], "users")
        self.assertEqual(res["tables"][0]["rows"], 2)
        sheet = res["sheets"][0]
        self.assertEqual(sheet["rows"][0]["cells"], ["id", "name", "raw"])
        self.assertEqual(sheet["rows"][1]["cells"], ["1", "Alice", "<BLOB 4 B>"])
        self.assertEqual(sheet["rows"][2]["cells"], ["2", "张三", ""])

        res_v = fm.read_sqlite_preview(db, table="v_names")
        self.assertEqual(res_v["active_table"], "v_names")
        self.assertEqual(res_v["sheets"][0]["rows"][1]["cells"], ["Alice"])

        bad = self._p("not.db")
        with open(bad, "wb") as f:
            f.write(b"NOT_SQLITE_DATA")
        with self.assertRaises(fm.FileManagerError):
            fm.read_sqlite_preview(bad)

    def test_cert_pem_and_der_preview(self):
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subj = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, "daymark.local"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Daymark Lab"),
        ])
        now = datetime.now(timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subj)
            .issuer_name(subj)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - timedelta(days=1))
            .not_valid_after(now + timedelta(days=90))
            .add_extension(
                x509.SubjectAlternativeName([x509.DNSName("daymark.local"), x509.DNSName("*.daymark.local")]),
                critical=False,
            )
            .sign(key, hashes.SHA256())
        )
        pem_path = self._p("site.pem")
        with open(pem_path, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        der_path = self._p("site.der")
        with open(der_path, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.DER))

        for path, exp_fmt in ((pem_path, "PEM"), (der_path, "DER")):
            res = fm.read_cert_preview(path)
            self.assertEqual(res["format"], exp_fmt)
            self.assertEqual(len(res["certs"]), 1)
            c0 = res["certs"][0]
            self.assertEqual(c0["subject"]["CN"], "daymark.local")
            self.assertEqual(c0["status"], "valid")
            self.assertIn("DNS:daymark.local", c0["sans"])
            self.assertTrue(c0["self_signed"])
            self.assertIn("RSA 2048", c0["key"])

    def test_eml_preview(self):
        msg = EmailMessage()
        msg["Subject"] = "周报同步"
        msg["From"] = "alice@example.com"
        msg["To"] = "bob@example.com"
        msg.set_content("纯文本正文内容")
        msg.add_alternative("<h1>HTML 正文</h1>", subtype="html")
        msg.add_attachment(b"hello", maintype="text", subtype="plain", filename="note.txt")
        eml_path = self._p("weekly.eml")
        with open(eml_path, "wb") as f:
            f.write(msg.as_bytes())

        res = fm.read_eml_preview(eml_path)
        self.assertEqual(res["format"], "EML")
        self.assertEqual(res["subject"], "周报同步")
        self.assertIn("纯文本正文内容", res["text"])
        self.assertIn("<h1>HTML 正文</h1>", res["html"])
        self.assertEqual(res["attachments"][0]["name"], "note.txt")

    def test_ipynb_preview(self):
        nb = {
            "nbformat": 4,
            "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python"}},
            "cells": [
                {"cell_type": "markdown", "source": ["# Title\n", "Desc"]},
                {
                    "cell_type": "code",
                    "execution_count": 3,
                    "source": ["print(1 + 1)"],
                    "outputs": [
                        {"output_type": "stream", "name": "stdout", "text": ["2\n"]},
                        {"output_type": "error", "ename": "ValueError", "evalue": "boom",
                         "traceback": ["\x1b[31mValueError: boom\x1b[0m"]},
                    ],
                },
            ],
        }
        p = self._p("demo.ipynb")
        with open(p, "w", encoding="utf-8") as f:
            json.dump(nb, f)
        res = fm.read_ipynb_preview(p)
        self.assertEqual(res["kernel"], "Python 3")
        self.assertEqual(len(res["cells"]), 2)
        self.assertEqual(res["cells"][1]["outputs"][0]["text"], "2\n")
        self.assertEqual(res["cells"][1]["outputs"][1]["text"], "ValueError: boom")

    def test_rtf_ods_odt_preview(self):
        rtf_path = self._p("note.rtf")
        with open(rtf_path, "wb") as f:
            f.write(rb"{\rtf1\ansi\ansicpg936{\fonttbl{\f0 SimSun;}}Hello \u26085?\u36857?\par Line2}")
        rtf_res = fm.read_text_preview(rtf_path)
        self.assertIn("Hello 日迹", rtf_res["text"])
        self.assertIn("Line2", rtf_res["text"])

        ods_path = self._p("book.ods")
        ods_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            '<office:body><office:spreadsheet>'
            '<table:table table:name="财务">'
            '<table:table-row><table:table-cell><text:p>项目</text:p></table:table-cell>'
            '<table:table-cell><text:p>金额</text:p></table:table-cell></table:table-row>'
            '<table:table-row><table:table-cell><text:p>服务器</text:p></table:table-cell>'
            '<table:table-cell><text:p>1200</text:p></table:table-cell></table:table-row>'
            '</table:table></office:spreadsheet></office:body></office:document-content>'
        )
        with zipfile.ZipFile(ods_path, "w") as zf:
            zf.writestr("content.xml", ods_xml)
        ods_res = fm.read_xlsx_preview(ods_path)
        self.assertEqual(ods_res["sheets"][0]["name"], "财务")
        self.assertEqual(ods_res["sheets"][0]["rows"][1]["cells"], ["服务器", "1200"])

        odt_path = self._p("doc.odt")
        odt_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-content xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
            '<office:body><office:text><text:h>标题一</text:h><text:p>正文段落</text:p></office:text></office:body>'
            '</office:document-content>'
        )
        with zipfile.ZipFile(odt_path, "w") as zf:
            zf.writestr("content.xml", odt_xml)
        odt_res = fm.read_text_preview(odt_path)
        self.assertIn("标题一", odt_res["text"])
        self.assertIn("正文段落", odt_res["text"])

    def test_dxf_preview(self):
        import ezdxf
        doc = ezdxf.new("R2010")
        doc.layers.add("WALLS", color=1)
        msp = doc.modelspace()
        msp.add_line((0, 0), (100, 0), dxfattribs={"layer": "WALLS"})
        msp.add_circle((50, 50), 20, dxfattribs={"layer": "0"})
        msp.add_text("Room A", dxfattribs={"height": 5, "insert": (10, 10), "layer": "WALLS"})
        dxf_path = self._p("floor.dxf")
        doc.saveas(dxf_path)

        res = fm.render_dxf_preview(dxf_path)
        self.assertEqual(res["rendered_count"], 3)
        layer_names = {l["name"] for l in res["layers"]}
        self.assertEqual(layer_names, {"WALLS", "0"})
        self.assertTrue(any(t["text"] == "Room A" for l in res["layers"] for t in l["texts"]))

    def test_archive_extensions_and_entry_peek(self):
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (8, 8), (20, 120, 220)).save(buf, "PNG")
        png_bytes = buf.getvalue()

        jar = self._p("plugin.jar")
        with zipfile.ZipFile(jar, "w") as zf:
            zf.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\n")
            zf.writestr("icon.png", png_bytes)
            zf.writestr("data.bin", b"\x00\x01\x02\x03\xff")

        listing = fm.list_archive(jar)
        self.assertEqual(listing["format"], "JAR")
        self.assertTrue(listing["can_peek"])
        self.assertEqual(listing["total"], 3)

        txt = fm.read_archive_entry(jar, "META-INF/MANIFEST.MF")
        self.assertEqual(txt["kind"], "text")
        self.assertIn("Manifest-Version", txt["text"])

        img = fm.read_archive_entry(jar, "icon.png")
        self.assertEqual(img["kind"], "image")
        self.assertTrue(img["data_url"].startswith("data:image/png;base64,"))

        bn = fm.read_archive_entry(jar, "data.bin")
        self.assertEqual(bn["kind"], "binary")
        self.assertTrue(len(bn["lines"]) >= 1)

        with self.assertRaises(fm.FileManagerError):
            fm.read_archive_entry(jar, "../secret.txt")

    def test_zip_gbk_chinese_filenames_and_entry_peek(self):
        # 构造真实的 Windows GBK（未置 UTF-8 标志位）ZIP：原始字节为 GBK，flag_bits 无 0x800
        gbk_zip = self._p("gbk_cn.zip")
        cn_name = "设备网络SDK使用手册.txt"
        raw_gbk = cn_name.encode("gbk")
        placeholder = ("A" * len(raw_gbk)).encode("ascii")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr(placeholder.decode("ascii"), "中文文档正文".encode("utf-8"))
        zip_bytes = buf.getvalue().replace(placeholder, raw_gbk)
        with open(gbk_zip, "wb") as f:
            f.write(zip_bytes)

        listing = fm.list_archive(gbk_zip)
        self.assertEqual(listing["entries"][0]["name"], cn_name)

        entry = fm.read_archive_entry(gbk_zip, cn_name)
        self.assertEqual(entry["kind"], "text")
        self.assertEqual(entry["text"], "中文文档正文")

    def test_chm_toc_and_html_inlining(self):
        chm_dir = self._p("chm_unpacked")
        os.makedirs(chm_dir)
        hhc = (
            '<UL><LI><OBJECT type="text/sitemap">'
            '<param name="Name" value="快速开始">'
            '<param name="Local" value="intro.htm">'
            '</OBJECT></UL>'
        ).encode("gb18030")
        with open(os.path.join(chm_dir, "toc.hhc"), "wb") as f:
            f.write(hhc)
        from PIL import Image
        Image.new("RGB", (4, 4), (10, 20, 30)).save(os.path.join(chm_dir, "pic.png"), "PNG")
        html_raw = '<html><head><meta charset="gb2312"></head><body><h1>设备网络SDK</h1><img src="pic.png"></body></html>'.encode("gb18030")
        with open(os.path.join(chm_dir, "intro.htm"), "wb") as f:
            f.write(html_raw)

        pages = preview_extra._parse_chm_toc(chm_dir)
        self.assertEqual(pages, [{"title": "快速开始", "path": "intro.htm"}])
        rendered = preview_extra._inline_chm_html(chm_dir, "intro.htm")
        self.assertIn("设备网络SDK", rendered)
        self.assertIn("data:image/png;base64,", rendered)

    def test_heic_raw_and_exif_preview(self):
        from PIL import Image
        import pillow_heif

        pillow_heif.register_heif_opener()
        heic_path = self._p("iphone.heic")
        im = Image.new("RGB", (64, 48), (40, 160, 90))
        im.save(heic_path, format="HEIF")

        png = preview_data.image_preview(heic_path)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        meta = fm.read_image_meta(heic_path)
        self.assertEqual((meta["width"], meta["height"]), (64, 48))

        # 合成带内嵌 JPEG 预览图的 RAW（.cr2）
        jpg_buf = io.BytesIO()
        Image.new("RGB", (160, 120), (200, 80, 40)).save(jpg_buf, "JPEG", quality=95)
        jpg_bytes = jpg_buf.getvalue()
        # 填充到 >= 8KB 模拟真实内嵌预览图
        padded_jpg = jpg_bytes[:-2] + (b"\x00" * 9000) + b"\xff\xd9"
        raw_path = self._p("shot.cr2")
        with open(raw_path, "wb") as f:
            f.write(b"II*\x00\x10\x00\x00\x00CR\x02\x00" + b"\x00" * 64 + padded_jpg)
        raw_png = preview_data.image_preview(raw_path)
        self.assertTrue(raw_png.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_dir_summary_and_binary_pe_preview(self):
        os.makedirs(self._p("sub"))
        with open(self._p("a.py"), "w", encoding="utf-8") as f:
            f.write("print(1)\n")
        with open(self._p("b.bin"), "wb") as f:
            f.write(bytes(range(256)))

        ds = fm.read_dir_summary(self.root)
        self.assertEqual(ds["dir_count"], 1)
        self.assertEqual(ds["file_count"], 2)
        self.assertTrue(len(ds["categories"]) >= 2)

        bx = fm.read_binary_preview(self._p("b.bin"), offset=0)
        self.assertEqual(bx["size"], 256)
        self.assertEqual(len(bx["lines"]), 16)
        self.assertEqual(bx["lines"][0]["addr"], "00000000")

        # 解析当前 Python 可执行文件的真实 PE 头
        if os.name == "nt" and os.path.isfile(sys.executable):
            pe_res = preview_extra.read_binary_preview(sys.executable, offset=0)
            self.assertIsNotNone(pe_res["pe"])
            self.assertIn("PE", pe_res["pe"]["format"])
            self.assertTrue(pe_res["pe"]["arch"])

    def test_cbz_paged_doc_preview(self):
        from PIL import Image
        cbz = self._p("vol1.cbz")
        buf = io.BytesIO()
        Image.new("RGB", (120, 160), (80, 90, 200)).save(buf, "PNG")
        with zipfile.ZipFile(cbz, "w") as zf:
            zf.writestr("001.png", buf.getvalue())
        png, pages = fm.render_pdf_page(cbz, page=1, zoom=1.0)
        self.assertEqual(pages, 1)
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_api_read_gate_and_routes(self):
        st = Storage(":memory:")
        api = Api(st, None, None)
        db = self._p("gate.db")
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE t (x INT)")
        conn.commit()
        conn.close()

        # 未放行目录应被 403 拒绝
        with self.assertRaises(ApiError) as ctx:
            api.handle("GET", "/api/files/sqlite", {"path": [db]}, {})
        self.assertEqual(ctx.exception.status, 403)

        # 放行后可读
        FileStreamsMixin.allow_fm_dir(self.root)
        status, data = api.handle("GET", "/api/files/sqlite", {"path": [db]}, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["active_table"], "t")

        status2, ddata = api.handle("GET", "/api/files/dir-summary", {"path": [self.root]}, {})
        self.assertEqual(status2, 200)
        self.assertEqual(ddata["file_count"], 1)

        # 测试 /api/files/archive-stage：暂存包内子目录文件并放行单文件读权限供 FmPreview 全插件读取
        sdk_zip = self._p("sdk.zip")
        with open(db, "rb") as f:
            db_bytes = f.read()
        with zipfile.ZipFile(sdk_zip, "w") as zf:
            zf.writestr("SDK/docs/readme.md", "# SDK 指南\n\nhello")
            zf.writestr("SDK/data/app.sqlite", db_bytes)

        st_stage, staged = api.handle(
            "GET", "/api/files/archive-stage",
            {"path": [sdk_zip], "entry": ["SDK/data/app.sqlite"]}, {},
        )
        self.assertEqual(st_stage, 200)
        self.assertEqual(staged["kind"], "sqlite")
        self.assertTrue(os.path.isfile(staged["path"]))
        # 暂存后的路径可直接走 /api/files/sqlite 等全套插件接口
        st_sql, sql_data = api.handle("GET", "/api/files/sqlite", {"path": [staged["path"]]}, {})
        self.assertEqual(st_sql, 200)
        self.assertEqual(sql_data["active_table"], "t")


if __name__ == "__main__":
    unittest.main()
