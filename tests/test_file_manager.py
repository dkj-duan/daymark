"""文件管理后端的契约：列目录 / 写操作 / 拒写闸 / 回收站 / 预览读取。

安全相关的行为钉死在这里：
- 结构拒写区（盘根 / 系统目录 / 回收站）与凭据区 / 数据目录根不许写；
- 删除默认走回收站，网络位置整单拦下等确认，绝不静默永久删；
- 重名自动加「 (2)」后缀，绝不覆盖任何现有文件。
"""
import bz2
import gzip
import io
import lzma
import os
import sys
import tarfile
import tempfile
import unittest
import zipfile
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api, ApiError
from vigil.api.files import FilesApiMixin
from vigil.storage import Storage
from vigil.tools import file_manager as FM
from vigil.web_streams import FileStreamsMixin

_SYS_DRIVE = os.environ.get("SystemDrive", "C:")


def _write(path, text, encoding="utf-8"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding=encoding) as f:
        f.write(text)
    return path


def _make_docx(path, texts=("第一段", "第二段")):
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
           "<w:body>"
           + "".join(f"<w:p><w:r><w:t>{t}</w:t></w:r></w:p>" for t in texts)
           + "</w:body></w:document>")
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("word/document.xml", xml)
    return path


class PathValidationTest(unittest.TestCase):
    def test_relative_path_rejected(self):
        with self.assertRaises(FM.FileManagerError) as ctx:
            FM.clean_path("some/relative")
        self.assertEqual(ctx.exception.status, 400)

    def test_empty_path_rejected(self):
        with self.assertRaises(FM.FileManagerError):
            FM.clean_path("   ")

    def test_missing_dir_and_file_404(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(FM.FileManagerError) as ctx:
                FM.resolve_dir(os.path.join(d, "nope"))
            self.assertEqual(ctx.exception.status, 404)
            with self.assertRaises(FM.FileManagerError) as ctx:
                FM.resolve_file(os.path.join(d, "nope.txt"))
            self.assertEqual(ctx.exception.status, 404)


class NameValidationTest(unittest.TestCase):
    def test_valid_names(self):
        for name in ("新建文件夹", "a b.txt", "无扩展名", "report-2026.final.md"):
            self.assertEqual(FM.validate_name(name), name)

    def test_invalid_chars(self):
        for bad in ("a<b", "a>b", 'a"b', "a|b", "a?b", "a*b", "a/b", "a\\b", "a:b"):
            with self.assertRaises(FM.FileManagerError):
                FM.validate_name(bad)

    def test_reserved_and_trailing(self):
        for bad in ("con", "CON.txt", "com1", "nul", "", "name.", "x" * 300):
            with self.assertRaises(FM.FileManagerError):
                FM.validate_name(bad)

    def test_surrounding_whitespace_trimmed(self):
        self.assertEqual(FM.validate_name("  name "), "name")


class RefuseReasonTest(unittest.TestCase):
    def test_drive_root_refused(self):
        self.assertIn("盘符根", FM.refuse_reason(_SYS_DRIVE + "\\"))

    def test_system_dirs_refused(self):
        for p in (f"{_SYS_DRIVE}\\Windows",
                  f"{_SYS_DRIVE}\\Windows\\System32\\notepad.exe",
                  f"{_SYS_DRIVE}\\Program Files\\app",
                  f"{_SYS_DRIVE}\\ProgramData",
                  f"{_SYS_DRIVE}\\$Recycle.Bin"):
            self.assertNotEqual(FM.refuse_reason(p), "", p)

    def test_similar_name_not_flagged(self):
        self.assertEqual(FM.refuse_reason(f"{_SYS_DRIVE}\\WindowsOld"), "")
        self.assertEqual(FM.refuse_reason(f"{_SYS_DRIVE}\\MyProgram Files"), "")

    def test_normal_dir_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(FM.refuse_reason(d), "")

    def test_short_name_cannot_bypass_system_dirs(self):
        """8.3 短名（C:\\PROGRA~1）不许绕过结构拒写区：判定前必须展开长路径。"""
        for p in (f"{_SYS_DRIVE}\\PROGRA~1\\x", f"{_SYS_DRIVE}\\PROGRA~2\\x",
                  f"{_SYS_DRIVE}\\PROGRA~3\\x",
                  f"{_SYS_DRIVE}\\$RECYC~1.BIN\\x", f"{_SYS_DRIVE}\\SYSTEMV~1\\x"):
            self.assertNotEqual(FM.refuse_reason(p), "", p)

    def test_short_name_user_dirs_not_flagged(self):
        """短名兜底不许误伤普通用户目录（词干不指向系统目录的照旧可写）。"""
        for p in (f"{_SYS_DRIVE}\\MYDATA~1\\x", f"{_SYS_DRIVE}\\PROJE~1\\x",
                  f"{_SYS_DRIVE}\\w~1\\x"):
            self.assertEqual(FM.refuse_reason(p), "", p)

    @unittest.skipUnless(os.name == "nt", "8.3 短名仅 Windows")
    def test_expand_long_path_resolves_existing_short_name(self):
        """真实存在的短名展开成长名（不存在的尾段原样保留——预检先于建文件）。"""
        import ctypes
        with tempfile.TemporaryDirectory() as d:
            long_dir = os.path.join(d, "长目录名测试")
            os.makedirs(long_dir, exist_ok=True)
            buf = ctypes.create_unicode_buffer(520)
            n = ctypes.windll.kernel32.GetShortPathNameW(long_dir, buf, 520)
            if not n or buf.value == long_dir:
                self.skipTest("该卷未启用 8.3 短名")
            expanded = FM.expand_long_path(os.path.join(buf.value, "还不存在.txt"))
            self.assertNotIn("~", expanded)
            self.assertTrue(expanded.endswith("还不存在.txt"))


class ListDirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        os.makedirs(os.path.join(self.root, "sub1"))
        os.makedirs(os.path.join(self.root, "sub2"))
        _write(os.path.join(self.root, "a.txt"), "hello")
        _write(os.path.join(self.root, "B.md"), "x")

    def tearDown(self):
        self._tmp.cleanup()

    def test_entries_shape_and_sort(self):
        data = FM.list_dir(self.root)
        names = [e["name"] for e in data["entries"]]
        self.assertEqual(names, ["sub1", "sub2", "a.txt", "B.md"])
        by_name = {e["name"]: e for e in data["entries"]}
        self.assertTrue(by_name["sub1"]["is_dir"])
        self.assertIsNone(by_name["sub1"]["size"])
        self.assertEqual(by_name["a.txt"]["size"], 5)
        self.assertEqual(by_name["a.txt"]["ext"], ".txt")
        self.assertFalse(by_name["a.txt"]["hidden"])
        self.assertEqual(data["truncated"], 0)

    def test_parent_edge(self):
        data = FM.list_dir(self.root)
        self.assertEqual(data["parent"], os.path.dirname(os.path.abspath(self.root)))

    def test_truncated_reported(self):
        with mock.patch.object(FM, "MAX_LIST_ENTRIES", 2):
            data = FM.list_dir(self.root)
        self.assertEqual(len(data["entries"]), 2)
        self.assertEqual(data["truncated"], 2)

    def test_missing_and_relative(self):
        with self.assertRaises(FM.FileManagerError):
            FM.list_dir(os.path.join(self.root, "nope"))
        with self.assertRaises(FM.FileManagerError):
            FM.list_dir("relative/dir")

    @unittest.skipUnless(os.name == "nt", "隐藏属性仅 Windows")
    def test_hidden_flag(self):
        import ctypes
        p = os.path.join(self.root, "hidden.txt")
        _write(p, "s")
        ctypes.windll.kernel32.SetFileAttributesW(p, 0x2)
        entries = {e["name"]: e for e in FM.list_dir(self.root)["entries"]}
        self.assertTrue(entries["hidden.txt"]["hidden"])


class TextPreviewTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_utf8(self):
        p = _write(os.path.join(self.root, "c.txt"), "你好，世界")
        out = FM.read_text_preview(p)
        self.assertEqual(out["text"], "你好，世界")
        self.assertTrue(out["encoding"].startswith("utf-8"))
        self.assertFalse(out["truncated"])

    def test_gbk(self):
        p = os.path.join(self.root, "gbk.txt")
        with open(p, "wb") as f:
            f.write("你好世界".encode("gbk"))
        self.assertEqual(FM.read_text_preview(p)["text"], "你好世界")

    def test_utf16_bom(self):
        p = os.path.join(self.root, "u16.txt")
        with open(p, "wb") as f:
            f.write("hello".encode("utf-16"))
        out = FM.read_text_preview(p)
        self.assertEqual(out["text"], "hello")
        self.assertEqual(out["encoding"], "utf-16")

    def test_binary_sniff(self):
        # 类型是文本（.txt）、内容带 NUL → 按二进制拒绝，不吐乱码
        p = os.path.join(self.root, "bin.txt")
        with open(p, "wb") as f:
            f.write(b"\x00\x01\x02binary")
        with self.assertRaises(FM.FileManagerError) as ctx:
            FM.read_text_preview(p)
        self.assertIn("二进制", ctx.exception.message)

    def test_truncated(self):
        p = _write(os.path.join(self.root, "long.txt"), "x" * 100)
        with mock.patch.object(FM, "TEXT_MAX_BYTES", 8):
            out = FM.read_text_preview(p)
        self.assertTrue(out["truncated"])
        self.assertEqual(len(out["text"]), 8)

    def test_markdown_kind(self):
        p = _write(os.path.join(self.root, "a.md"), "# 标题")
        self.assertEqual(FM.read_text_preview(p)["kind"], "markdown")

    def test_dotfile_and_noext(self):
        p = _write(os.path.join(self.root, ".env"), "A=1")
        self.assertEqual(FM.read_text_preview(p)["text"], "A=1")
        q = _write(os.path.join(self.root, "Dockerfile"), "FROM python:3")
        self.assertEqual(FM.read_text_preview(q)["kind"], "text")

    def test_unsupported_kind(self):
        p = os.path.join(self.root, "x.bin")
        with open(p, "wb") as f:
            f.write(b"abc")
        with self.assertRaises(FM.FileManagerError):
            FM.read_text_preview(p)


    def test_window_utf_boundaries_and_tail(self):
        for encoding in ("utf-8", "utf-16"):
            path = _write(os.path.join(self.root, "app.log"), "测试数据" * 100 + "结束", encoding)
            with mock.patch.object(FM, "TEXT_MAX_BYTES", 31):
                first = FM.read_text_preview(path)
                last = FM.read_text_preview(path, tail=True)
            self.assertTrue(first["truncated"] and last["truncated"])
            self.assertTrue(first["text"].startswith("测试"))
            self.assertTrue(last["text"].endswith("结束"))
            self.assertNotIn("\ufffd", first["text"] + last["text"])


class RasterPreviewTest(unittest.TestCase):
    def test_tiff_uses_first_frame_and_bounds_dimensions(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow 不可用")
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "scan.tiff")
            with Image.new("RGB", (3200, 400), "red") as first, Image.new("RGB", (32, 32)) as last:
                first.save(path, save_all=True, append_images=[last])
            with Image.open(io.BytesIO(FM.preview_data.image_preview(path))) as output:
                self.assertEqual(output.format, "PNG")
                self.assertEqual(output.size, (2560, 320))
                self.assertEqual(output.getpixel((0, 0)), (255, 0, 0))

    def test_image_over_byte_limit_is_rejected_before_decode(self):
        with mock.patch.object(os.path, "getsize", return_value=129 * 1024 * 1024):
            with self.assertRaisesRegex(ValueError, "128 MB"):
                FM.preview_data.image_preview("large.tif")

    def test_pdf_zoom_respects_long_edge_and_area_limits(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest("PyMuPDF 不可用")
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "wide.pdf")
            with pymupdf.open() as doc:
                doc.new_page(width=10000, height=100)
                doc.new_page(width=6000, height=6000)
                doc.save(path)
            for page in (1, 2):
                data, count = FM.render_pdf_page(path, page=page, zoom=3)
                self.assertEqual(count, 2)
                width, height = (int.from_bytes(data[i:i + 4], "big") for i in (16, 20))
                self.assertLessEqual(max(width, height), 8192)
                self.assertLessEqual((width - 1) * (height - 1), 8000000)


class OfficePreviewTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_docx_extract(self):
        p = _make_docx(os.path.join(self.root, "a.docx"))
        out = FM.read_text_preview(p)
        self.assertEqual(out["kind"], "office")
        self.assertIn("第一段", out["text"])
        self.assertIn("第二段", out["text"])
        self.assertTrue(out["note"])

    def test_broken_docx(self):
        p = _write(os.path.join(self.root, "bad.docx"), "not a zip")
        with self.assertRaises(FM.FileManagerError) as ctx:
            FM.read_text_preview(p)
        self.assertEqual(ctx.exception.status, 400)

    def test_compressed_document_budget_checked_before_render(self):
        path = os.path.join(self.root, "dense.docx")
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("word/document.xml", " " * (4 * 1024 * 1024 + 1))
        FM.check_office_budget(path)
        with self.assertRaisesRegex(FM.FileManagerError, "复杂文档"):
            FM.check_office_budget(path, rich=True)

    def test_oversize_docx(self):
        p = _make_docx(os.path.join(self.root, "big.docx"))
        with mock.patch.object(FM, "OFFICE_MAX_BYTES", 1):
            with self.assertRaises(FM.FileManagerError) as ctx:
                FM.read_text_preview(p)
        self.assertIn("超过", ctx.exception.message)


class ZipListTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_list_and_truncate(self):
        p = os.path.join(self.root, "a.zip")
        with zipfile.ZipFile(p, "w") as zf:
            zf.writestr("a.txt", "hello")
            zf.writestr("dir/b.txt", "world")
        out = FM.list_zip(p)
        self.assertEqual(out["format"], "ZIP")
        self.assertEqual(out["total"], 2)
        self.assertEqual(out["truncated"], 0)
        names = {e["name"] for e in out["entries"]}
        self.assertEqual(names, {"a.txt", "dir/b.txt"})
        with mock.patch.object(FM, "ZIP_ENTRY_MAX", 1):
            out = FM.list_zip(p)
        self.assertEqual(out["truncated"], 1)

    def test_bad_zip(self):
        p = _write(os.path.join(self.root, "bad.zip"), "nope")
        with self.assertRaises(FM.FileManagerError):
            FM.list_zip(p)

    def test_tar_and_dir(self):
        p = os.path.join(self.root, "a.tar")
        with tarfile.open(p, "w") as tf:
            data = b"hello"
            info = tarfile.TarInfo("a.txt")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
            folder = tarfile.TarInfo("dir/")
            folder.type = tarfile.DIRTYPE
            tf.addfile(folder)
        out = FM.list_archive(p)
        self.assertEqual(out["format"], "TAR")
        self.assertEqual(out["total"], 2)
        by_name = {e["name"]: e for e in out["entries"]}
        self.assertTrue(by_name["dir/"]["is_dir"])
        self.assertEqual(by_name["a.txt"]["size"], 5)

    def test_tar_gz_format(self):
        p = os.path.join(self.root, "a.tar.gz")
        with tarfile.open(p, "w:gz") as tf:
            data = b"x"
            info = tarfile.TarInfo("x.txt")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        self.assertEqual(FM.kind_of(p), "archive")
        out = FM.list_archive(p)
        self.assertEqual(out["format"], "TAR.GZ")
        self.assertEqual([e["name"] for e in out["entries"]], ["x.txt"])

    def test_single_gzip(self):
        p = os.path.join(self.root, "note.txt.gz")
        with gzip.open(p, "wb") as f:
            f.write(b"hello")
        out = FM.list_archive(p)
        self.assertEqual(out["format"], "GZ")
        self.assertEqual(out["entries"][0]["name"], "note.txt")
        self.assertEqual(out["entries"][0]["size"], 5)

    def test_single_bz2_and_xz(self):
        p = os.path.join(self.root, "note.txt.bz2")
        with bz2.open(p, "wb") as f:
            f.write(b"hello")
        out = FM.list_archive(p)
        self.assertEqual(out["format"], "BZ2")
        self.assertEqual(out["entries"][0]["name"], "note.txt")
        q = os.path.join(self.root, "note.txt.xz")
        with lzma.open(q, "wb") as f:
            f.write(b"hello")
        self.assertEqual(FM.list_archive(q)["format"], "XZ")

    def test_bad_single_compressed(self):
        p = _write(os.path.join(self.root, "bad.bz2"), "nope")
        with self.assertRaises(FM.FileManagerError):
            FM.list_archive(p)
        q = _write(os.path.join(self.root, "bad.xz"), "nope")
        with self.assertRaises(FM.FileManagerError):
            FM.list_archive(q)

    def test_bad_tar(self):
        p = _write(os.path.join(self.root, "bad.tar"), "nope")
        with self.assertRaises(FM.FileManagerError) as ctx:
            FM.list_archive(p)
        self.assertEqual(ctx.exception.status, 400)


class TablePreviewTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_csv_grid(self):
        p = _write(os.path.join(self.root, "a.csv"),
                   'name,age\n"王, 小",30\n')
        out = FM.read_table_preview(p)
        self.assertEqual(out["delimiter"], ",")
        sheet = out["sheets"][0]
        self.assertEqual(sheet["name"], "CSV")
        self.assertEqual(sheet["total_rows"], 2)
        self.assertEqual(sheet["rows"][1]["cells"], ["王, 小", "30"])

    def test_tsv_detected(self):
        p = _write(os.path.join(self.root, "a.tsv"), "a\tb\n1\t2\n")
        out = FM.read_table_preview(p)
        self.assertEqual(out["delimiter"], "\t")
        self.assertEqual(out["sheets"][0]["name"], "TSV")

    def test_truncate_rows_and_cols(self):
        p = _write(os.path.join(self.root, "a.csv"), "a,b,c\n1,2,3\n4,5,6\n")
        with mock.patch.object(FM, "TABLE_PREVIEW_ROWS", 2), \
                mock.patch.object(FM, "TABLE_PREVIEW_COLS", 2):
            out = FM.read_table_preview(p)
        sheet = out["sheets"][0]
        self.assertTrue(sheet["truncated"])
        self.assertEqual(sheet["total_rows"], 3)
        self.assertEqual(len(sheet["rows"]), 2)
        self.assertEqual(sheet["rows"][0]["cells"], ["a", "b"])
        self.assertEqual(sheet["cols"], 2)

    def test_empty_and_gbk(self):
        p = _write(os.path.join(self.root, "empty.csv"), "")
        sheet = FM.read_table_preview(p)["sheets"][0]
        self.assertEqual(sheet["total_rows"], 0)
        self.assertFalse(sheet["truncated"])
        g = os.path.join(self.root, "gbk.csv")
        with open(g, "wb") as f:
            f.write("姓名,年龄\n张三,30\n".encode("gbk"))
        self.assertEqual(FM.read_table_preview(g)["sheets"][0]["total_rows"], 2)

    def test_json_lines_union_headers_and_nested_values(self):
        p = _write(os.path.join(self.root, "samples.ndjson"),
                   '{"编号":1234,"属性":[1,2]}\n\n{"编号":456,"备注":"合格"}\n')
        sheet = FM.read_table_preview(p, sample=True)["sheets"][0]
        self.assertEqual(sheet["rows"][0]["cells"], ["编号", "属性", "备注"])
        self.assertEqual(sheet["rows"][1]["cells"], ["1234", "[1, 2]", ""])
        self.assertEqual(sheet["rows"][2]["cells"], ["456", "", "合格"])
        self.assertFalse(sheet["partial"])

    def test_preview_sample_never_requires_full_csv(self):
        p = _write(os.path.join(self.root, "big.csv"), "a,b\n1,2\n3,4\n5,6\n")
        with mock.patch.object(FM.preview_data, "TABLE_SAMPLE", 10):
            sheet = FM.read_table_preview(p, sample=True)["sheets"][0]
        self.assertTrue(sheet["partial"])
        self.assertEqual(len(sheet["rows"]), 2)
        self.assertEqual(sheet["rows"][1]["cells"], ["1", "2"])

    def test_binary_and_oversize(self):
        p = os.path.join(self.root, "bin.csv")
        with open(p, "wb") as f:
            f.write(b"\x00\x01binary")
        with self.assertRaises(FM.FileManagerError):
            FM.read_table_preview(p)
        q = _write(os.path.join(self.root, "big.csv"), "a,b\n")
        with mock.patch.object(FM, "TABLE_MAX_BYTES", 1):
            with self.assertRaises(FM.FileManagerError) as ctx:
                FM.read_table_preview(q)
        self.assertIn("超过", ctx.exception.message)


class MkdirRenameTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_mkdir_and_conflict_suffix(self):
        out = FM.mkdir(self.root, "资料")
        self.assertTrue(os.path.isdir(out["path"]))
        out2 = FM.mkdir(self.root, "资料")
        self.assertTrue(out2["name"].startswith("资料 ("))
        self.assertTrue(os.path.isdir(out2["path"]))

    def test_rename(self):
        src = _write(os.path.join(self.root, "old.txt"), "x")
        out = FM.rename(src, "new.txt")
        self.assertTrue(out["renamed"])
        self.assertFalse(os.path.exists(src))
        self.assertTrue(os.path.exists(os.path.join(self.root, "new.txt")))

    def test_rename_conflict_suffix(self):
        _write(os.path.join(self.root, "a.txt"), "1")
        src = _write(os.path.join(self.root, "b.txt"), "2")
        out = FM.rename(src, "a.txt")
        self.assertTrue(out["name"].startswith("a ("))
        with open(out["path"], encoding="utf-8") as f:
            self.assertEqual(f.read(), "2")   # 原文件没被覆盖

    def test_rename_case_only(self):
        src = _write(os.path.join(self.root, "abc.txt"), "x")
        out = FM.rename(src, "ABC.TXT")
        self.assertTrue(out["renamed"])
        self.assertTrue(out["path"].endswith("ABC.TXT"))

    def test_rename_same_name_noop(self):
        src = _write(os.path.join(self.root, "same.txt"), "x")
        out = FM.rename(src, "same.txt")
        self.assertFalse(out["renamed"])
        self.assertTrue(os.path.exists(src))

    def test_rename_appends_original_ext_when_missing(self):
        """没填后缀自动补回原后缀（防手滑改丢）；显式后缀则尊重；原文件无后缀不硬造。"""
        src = _write(os.path.join(self.root, "old.txt"), "x")
        out = FM.rename(src, "new")                    # 没写后缀 → 自动补 .txt
        self.assertEqual(out["name"], "new.txt")
        out = FM.rename(out["path"], "final.md")       # 显式给了后缀 → 尊重用户
        self.assertEqual(out["name"], "final.md")
        src2 = _write(os.path.join(self.root, "Makefile"), "x")
        out2 = FM.rename(src2, "Makefile2")            # 原本就没后缀：不硬造
        self.assertEqual(out2["name"], "Makefile2")
        # 补出来的名字照常走冲突去重
        _write(os.path.join(self.root, "clash.txt"), "1")
        src3 = _write(os.path.join(self.root, "other.txt"), "2")
        out3 = FM.rename(src3, "clash")
        self.assertEqual(out3["name"], "clash (2).txt")

    def test_rename_missing_ext_keeps_validation(self):
        """补后缀不能把原本非法的名字洗成合法：空名 / 尾点照旧报错。"""
        src = _write(os.path.join(self.root, "keep.txt"), "x")
        with self.assertRaises(FM.FileManagerError):
            FM.rename(src, "")
        with self.assertRaises(FM.FileManagerError):
            FM.rename(src, "dot.")
        self.assertTrue(os.path.exists(src))


class CopyMoveTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.dst = os.path.join(self.root, "dst")
        os.makedirs(self.dst)

    def tearDown(self):
        self._tmp.cleanup()

    def test_copy_file_and_conflict(self):
        src = _write(os.path.join(self.root, "a.txt"), "42")
        out = FM.copy_items([src], self.dst)
        self.assertTrue(out["results"][0]["ok"])
        dest = out["results"][0]["dest"]
        with open(dest, encoding="utf-8") as f:
            self.assertEqual(f.read(), "42")
        out2 = FM.copy_items([src], self.dst)
        self.assertIn(" (2)", os.path.basename(out2["results"][0]["dest"]))

    def test_copy_dir(self):
        src_dir = os.path.join(self.root, "pkg")
        _write(os.path.join(src_dir, "inner.txt"), "x")
        out = FM.copy_items([src_dir], self.dst)
        self.assertTrue(out["results"][0]["ok"])
        self.assertTrue(os.path.isfile(
            os.path.join(out["results"][0]["dest"], "inner.txt")))

    def test_copy_dir_into_itself_rejected(self):
        src_dir = os.path.join(self.root, "pkg")
        os.makedirs(os.path.join(src_dir, "sub"))
        out = FM.copy_items([src_dir], src_dir)
        self.assertFalse(out["results"][0]["ok"])
        self.assertIn("自己", out["results"][0]["error"])

    def test_copy_drive_root_rejected(self):
        out = FM.copy_items([_SYS_DRIVE + "\\"], self.dst)
        self.assertFalse(out["results"][0]["ok"])
        self.assertIn("整盘", out["results"][0]["error"])

    def test_move_file(self):
        src = _write(os.path.join(self.root, "m.txt"), "x")
        out = FM.move_items([src], self.dst)
        self.assertTrue(out["results"][0]["ok"])
        self.assertFalse(os.path.exists(src))
        self.assertTrue(os.path.exists(os.path.join(self.dst, "m.txt")))

    def test_move_dir_into_itself_rejected(self):
        src_dir = os.path.join(self.root, "pkg2")
        os.makedirs(os.path.join(src_dir, "sub"))
        out = FM.move_items([src_dir], os.path.join(src_dir, "sub"))
        self.assertFalse(out["results"][0]["ok"])


class DeleteItemsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def test_permanent_delete_file_and_dir(self):
        f = _write(os.path.join(self.root, "a.txt"), "x")
        d = os.path.join(self.root, "pkg")
        _write(os.path.join(d, "inner.txt"), "y")
        out = FM.delete_items([f, d], permanent=True)
        self.assertEqual(len(out["deleted"]), 2)
        self.assertEqual(out["failed"], [])
        self.assertFalse(os.path.exists(f))
        self.assertFalse(os.path.exists(d))

    def test_missing_path_raises(self):
        with self.assertRaises(FM.FileManagerError) as ctx:
            FM.delete_items([os.path.join(self.root, "nope")])
        self.assertEqual(ctx.exception.status, 404)

    def test_structural_refuse_blocks_whole_request(self):
        f = _write(os.path.join(self.root, "a.txt"), "x")
        with self.assertRaises(FM.FileManagerError) as ctx:
            FM.delete_items([f, f"{_SYS_DRIVE}\\Windows\\notepad.exe"])
        self.assertEqual(ctx.exception.status, 403)
        self.assertTrue(os.path.exists(f))      # 整单拒绝，什么都不删

    def test_default_goes_through_recycle(self):
        f = _write(os.path.join(self.root, "r.txt"), "x")
        with mock.patch.object(FM, "_recycle",
                               side_effect=lambda p: os.remove(p)) as fake:
            out = FM.delete_items([f])
        fake.assert_called_once_with(f)
        self.assertEqual(out["deleted"], [f])

    def test_unrecyclable_blocks_until_confirmed(self):
        f = _write(os.path.join(self.root, "net.txt"), "x")
        with mock.patch.object(FM, "_recycle_unavailable_reason",
                               return_value="网络位置不支持回收站"):
            out = FM.delete_items([f])
        self.assertEqual(out["deleted"], [])
        self.assertEqual(len(out["blocked"]), 1)
        self.assertTrue(os.path.exists(f))      # 未确认前一项都不删
        with mock.patch.object(FM, "_recycle",
                               side_effect=AssertionError("确认永久删除后不应再走回收站")):
            out = FM.delete_items([f], permanent=True)
        self.assertEqual(len(out["deleted"]), 1)
        self.assertFalse(os.path.exists(f))

    @unittest.skipUnless(os.name == "nt", "回收站仅 Windows")
    def test_recycle_smoke(self):
        """真回一次回收站：验证 SHFILEOPSTRUCTW 的接线真的把文件移走。
        （文件会进入系统回收站，属测试残留，可手动清空。）"""
        f = _write(os.path.join(self.root, "recycle-smoke.txt"), "x")
        FM._recycle(f)
        self.assertFalse(os.path.exists(f))

    def test_recycle_flags_want_nuke_warning(self):
        """FOF_WANTNUKEWARNING(0x2000) 必须在：回收站满/超配额时 shell 会直接
        销毁文件，而 NOCONFIRMATION 会吞掉「是否永久删除」的警告（2026-10 缺陷）。"""
        self.assertTrue(FM._RECYCLE_FLAGS & 0x2000, "缺 FOF_WANTNUKEWARNING")
        self.assertTrue(FM._RECYCLE_FLAGS & 0x40, "缺 FOF_ALLOWUNDO")
        self.assertTrue(FM._RECYCLE_FLAGS & 0x10, "缺 FOF_NOCONFIRMATION")

    def test_cancelled_recycle_reported_not_silent(self):
        """用户在 nuke 警告上点「否」→ 报「已取消」、文件原样留下，绝不假装成功。"""
        f = _write(os.path.join(self.root, "keep.txt"), "x")
        with mock.patch.object(FM, "_recycle",
                               side_effect=FM.FileManagerError(
                                   400, "回收站操作被取消（未删除）")):
            out = FM.delete_items([f])
        self.assertEqual(out["deleted"], [])
        self.assertEqual(len(out["failed"]), 1)
        self.assertIn("取消", out["failed"][0]["error"])
        self.assertTrue(os.path.exists(f))


class ApiGateTest(unittest.TestCase):
    """api 层的组合闸：结构拒写区 + 凭据区 + 数据目录根。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name
        self.api = FilesApiMixin()
        self.api.storage = SimpleNamespace(path=os.path.join(self.root, "vigil.db"))

    def tearDown(self):
        self._tmp.cleanup()

    def test_system_dir_blocked(self):
        with self.assertRaises(ApiError) as ctx:
            self.api._reject_write(f"{_SYS_DRIVE}\\Windows\\x")
        self.assertEqual(ctx.exception.status, 403)

    def test_credential_zone_blocked(self):
        with self.assertRaises(ApiError) as ctx:
            self.api._reject_write(os.path.join(self.root, ".ssh", "id_rsa"))
        self.assertIn("凭据区", ctx.exception.message)

    def test_data_dir_root_blocked(self):
        with self.assertRaises(ApiError):
            self.api._reject_write(os.path.abspath(self.root))

    @unittest.skipUnless(os.name == "nt", "8.3 短名仅 Windows")
    def test_data_dir_root_short_name_blocked(self):
        """数据目录根的 8.3 短名形态也要拦（_is_data_dir_root 与 refuse_reason 同口径：
        两侧都过长路径展开）。"""
        import ctypes
        root = os.path.abspath(self.root)
        buf = ctypes.create_unicode_buffer(520)
        n = ctypes.windll.kernel32.GetShortPathNameW(root, buf, 520)
        if not n or buf.value == root:
            self.skipTest("该卷未启用 8.3 短名")
        with self.assertRaises(ApiError) as ctx:
            self.api._reject_write(buf.value)
        self.assertEqual(ctx.exception.status, 403)

    def test_normal_paths_pass(self):
        self.api._reject_write(os.path.join(self.root, "sub", "a.txt"))
        self.api._reject_write(os.path.join(self.root, "note.md"))


class ReadGateTest(unittest.TestCase):
    def tearDown(self):
        with FileStreamsMixin._fm_dirs_lock:
            FileStreamsMixin._fm_dirs.clear()

    def test_browsed_dir_allows_children_only(self):
        with tempfile.TemporaryDirectory() as d1, tempfile.TemporaryDirectory() as d2:
            f1 = _write(os.path.join(d1, "sub", "a.txt"), "x")
            f2 = _write(os.path.join(d2, "b.txt"), "y")
            FileStreamsMixin.allow_fm_dir(d1)
            self.assertTrue(FileStreamsMixin.files_read_allowed(f1, ""))
            self.assertTrue(FileStreamsMixin.fm_dir_allowed(os.path.join(d1, "sub", "deep.txt")))
            self.assertFalse(FileStreamsMixin.fm_dir_allowed(f2))
            self.assertFalse(FileStreamsMixin.files_read_allowed(f2, ""))

    def test_data_dir_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            f = _write(os.path.join(d, "x.txt"), "x")
            self.assertTrue(FileStreamsMixin.files_read_allowed(f, d))


class BatchRenameTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self._tmp.cleanup()

    def _entries(self, *names):
        out = []
        for n in names:
            p = _write(os.path.join(self.root, n), "x")
            st = os.stat(p)
            out.append({"path": p, "name": n, "mtime": int(st.st_mtime * 1000)})
        return out

    def test_template_numbering_keeps_ext(self):
        rows = FM.plan_renames(self._entries("a.txt", "b.txt"),
                               {"mode": "template", "template": "{name}_{n}",
                                "start": 1, "pad": 2})["rows"]
        self.assertEqual([r["new"] for r in rows], ["a_01.txt", "b_02.txt"])

    def test_replace_mode_and_regex(self):
        rows = FM.plan_renames(self._entries("报告A.txt"),
                               {"mode": "replace", "find": "报告", "replace": "总结"})["rows"]
        self.assertEqual(rows[0]["new"], "总结A.txt")
        rows = FM.plan_renames(self._entries("img001.png", "img002.png"),
                               {"mode": "replace", "find": r"img(\d+)",
                                "replace": r"\1", "use_regex": True})["rows"]
        self.assertEqual([r["new"] for r in rows], ["001.png", "002.png"])

    def test_conflict_gets_suffix_and_preview_matches_apply(self):
        _write(os.path.join(self.root, "taken.txt"), "old")
        rows = FM.plan_renames(self._entries("x.txt"),
                               {"mode": "template", "template": "taken"})["rows"]
        self.assertEqual(rows[0]["new"], "taken (2).txt")
        out = FM.rename(rows[0]["path"], rows[0]["new"])     # 应用端同口径
        self.assertEqual(out["name"], "taken (2).txt")

    def test_duplicate_targets_within_batch(self):
        rows = FM.plan_renames(self._entries("a.txt", "b.txt"),
                               {"mode": "template", "template": "same"})["rows"]
        self.assertEqual(rows[0]["new"], "same.txt")
        self.assertEqual(rows[1]["new"], "same (2).txt")

    def test_unchanged_flagged_and_case_only_ok(self):
        e = self._entries("keep.txt")
        rows = FM.plan_renames(e, {"mode": "template", "template": "{name}"})["rows"]
        self.assertTrue(rows[0].get("unchanged"))
        rows = FM.plan_renames(e, {"mode": "replace", "find": "keep",
                                   "replace": "KEEP"})["rows"]
        self.assertEqual(rows[0]["new"], "KEEP.txt")
        self.assertNotIn("adjusted", rows[0])   # 仅大小写变化不算冲突

    def test_invalid_name_reported_per_row(self):
        rows = FM.plan_renames(self._entries("a.txt"),
                               {"mode": "replace", "find": "a", "replace": "a<b"})["rows"]
        self.assertTrue(rows[0]["error"])
        self.assertEqual(rows[0]["new"], "")

    def test_bad_regex_reported_per_row(self):
        """非法正则是行级输入错误（400 文案），不许穿透成 500。"""
        rows = FM.plan_renames(self._entries("a.txt"),
                               {"mode": "replace", "find": "[bad(", "replace": "x",
                                "use_regex": True})["rows"]
        self.assertTrue(rows[0]["error"])
        self.assertIn("正则", rows[0]["error"])
        self.assertEqual(rows[0]["new"], "")

    def test_template_ext_token_preview_matches_apply(self):
        """report{ext} 模板：预览名必须就是最终落盘名（补后缀规则两端同一份实现，
        预览 reporttxt、实改 reporttxt.txt 的分叉不许再出现）。"""
        e = self._entries("a.txt")
        rows = FM.plan_renames(e, {"mode": "template",
                                   "template": "report{ext}"})["rows"]
        self.assertEqual(rows[0]["new"], "reporttxt.txt")
        out = FM.rename(e[0]["path"], rows[0]["new"])
        self.assertEqual(out["name"], rows[0]["new"], "预览与实改必须一致")

class BatchRenameApiTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.api = Api(self.storage, None, None)
        self._tmp = tempfile.TemporaryDirectory()
        self.root = self._tmp.name

    def tearDown(self):
        self.storage.close()
        self._tmp.cleanup()

    def test_plan_then_apply(self):
        a = _write(os.path.join(self.root, "一.txt"), "1")
        b = _write(os.path.join(self.root, "二.txt"), "2")
        status, plan = self.api.handle("POST", "/api/files/rename-plan", {},
                                       {"paths": [a, b],
                                        "rule": {"mode": "template",
                                                 "template": "第{n}_{name}"}})
        self.assertEqual(status, 200)
        self.assertEqual([r["new"] for r in plan["rows"]],
                         ["第01_一.txt", "第02_二.txt"])

        items = [{"path": r["path"], "name": r["new"]} for r in plan["rows"]]
        status, out = self.api.handle("POST", "/api/files/rename-apply", {},
                                      {"items": items})
        self.assertEqual(status, 200)
        self.assertEqual(out["renamed"], 2)
        self.assertTrue(os.path.exists(os.path.join(self.root, "第01_一.txt")))
        self.assertFalse(os.path.exists(a))

    def test_apply_preflight_blocks_whole_batch(self):
        """混进一个拒写路径：整单不改名、报 403（两阶段，与移动/删除同口径——
        预检先行，绝不「前面的项已改名才炸」留半截改名）。"""
        a = _write(os.path.join(self.root, "一.txt"), "1")
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/files/rename-apply", {}, {"items": [
                {"path": a, "name": "改过.txt"},
                {"path": f"{_SYS_DRIVE}\\Windows\\renameme.txt", "name": "x.txt"}]})
        self.assertEqual(ctx.exception.status, 403)
        self.assertTrue(os.path.exists(a))
        self.assertFalse(os.path.exists(os.path.join(self.root, "改过.txt")))

    def test_removed_rename_ai_endpoint_is_unavailable(self):
        f = _write(os.path.join(self.root, "x.txt"), "x")
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/files/rename-ai", {}, {"paths": [f]})
        self.assertEqual(ctx.exception.status, 404)


class KindAndMimeTest(unittest.TestCase):
    def test_kind_registry(self):
        self.assertEqual(FM.kind_of("a.png"), "image")
        self.assertEqual(FM.kind_of("a.MP4"), "video")
        self.assertEqual(FM.kind_of("a.mp3"), "audio")
        self.assertEqual(FM.kind_of("a.md"), "markdown")
        self.assertEqual(FM.kind_of("a.docx"), "office")
        self.assertEqual(FM.kind_of("a.pdf"), "pdf")
        self.assertEqual(FM.kind_of("a.zip"), "archive")
        self.assertEqual(FM.kind_of("a.tar.gz"), "archive")
        self.assertEqual(FM.kind_of("a.7z"), "archive")
        self.assertEqual(FM.kind_of("a.csv"), "table")
        self.assertEqual(FM.kind_of("a.tsv"), "table")
        self.assertEqual(FM.kind_of("a.py"), "text")
        self.assertEqual(FM.kind_of("a.ts"), "text")   # TypeScript 归代码
        self.assertEqual(FM.kind_of("a.kt"), "text")
        self.assertEqual(FM.kind_of("a.srt"), "text")
        self.assertEqual(FM.kind_of("a.weird"), "unknown")

    def test_text_by_basename(self):
        # splitext 对纯点文件/无扩展名文件给空扩展：靠 basename 白名单认
        self.assertEqual(FM.kind_of("Dockerfile"), "text")
        self.assertEqual(FM.kind_of("Makefile"), "text")
        self.assertEqual(FM.kind_of("LICENSE"), "text")
        self.assertEqual(FM.kind_of("README"), "text")
        self.assertEqual(FM.kind_of(".env"), "text")
        self.assertEqual(FM.kind_of(".env.local"), "text")
        self.assertEqual(FM.kind_of(".gitignore"), "text")
        self.assertEqual(FM.kind_of("ffmpeg"), "unknown")   # 无扩展名的二进制不猜

    def test_mime_for(self):
        self.assertEqual(FM.mime_for("a.jpg"), "image/jpeg")
        self.assertEqual(FM.mime_for("a.pdf"), "application/pdf")
        self.assertTrue(FM.mime_for("a.ts").startswith("text/plain"))
        self.assertEqual(FM.mime_for("a.zip"), "application/zip")
        self.assertEqual(FM.mime_for("a.tar.gz"), "application/gzip")
        self.assertEqual(FM.mime_for("a.csv"), "text/csv; charset=utf-8")
        self.assertTrue(FM.mime_for("Dockerfile").startswith("text/plain"))
        self.assertEqual(FM.mime_for("a.weird"), "application/octet-stream")

    def test_info_for_dir_and_file(self):
        with tempfile.TemporaryDirectory() as d:
            info = FM.path_info(d)
            self.assertEqual(info["kind"], "dir")
            f = _write(os.path.join(d, "x.png"), "x")
            info = FM.path_info(f)
            self.assertEqual(info["kind"], "image")
            self.assertEqual(info["size"], 1)

    def test_drives_and_quick_smoke(self):
        drives = FM.list_drives()
        self.assertTrue(len(drives) >= 1)
        self.assertIn("path", drives[0])
        self.assertIsInstance(FM.quick_roots(), list)

    def test_touch_file_and_dedup(self):
        with tempfile.TemporaryDirectory() as d:
            r1 = FM.touch_file(d, "note.md", "# hi")
            r2 = FM.touch_file(d, "note.md", "second")
            self.assertEqual(r1["name"], "note.md")
            self.assertEqual(r2["name"], "note (2).md")
            with open(r1["path"], "r", encoding="utf-8") as f:
                self.assertEqual(f.read(), "# hi")

    def test_extract_archive_safe_and_blocks_zipslip(self):
        import zipfile
        with tempfile.TemporaryDirectory() as d:
            good_zip = os.path.join(d, "pack.zip")
            with zipfile.ZipFile(good_zip, "w") as zf:
                zf.writestr("sub/hello.txt", "world")
            res = FM.extract_archive(good_zip, mode="subfolder")
            self.assertEqual(res["count"], 1)
            self.assertTrue(os.path.isfile(os.path.join(res["dest"], "sub", "hello.txt")))

            bad_zip = os.path.join(d, "evil.zip")
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("../escape.txt", "boom")
            with self.assertRaises(FM.FileManagerError):
                FM.extract_archive(bad_zip, mode="subfolder")

            # 逐项写闸回调应被调用，且能阻断敏感子路径
            seen = []
            def _guard(p):
                seen.append(p)
                if "blocked" in p:
                    raise FM.FileManagerError(403, "blocked")
            blk_zip = os.path.join(d, "blk.zip")
            with zipfile.ZipFile(blk_zip, "w") as zf:
                zf.writestr("blocked/x.txt", "no")
            with self.assertRaises(FM.FileManagerError):
                FM.extract_archive(blk_zip, mode="here", check_dest=_guard)
            self.assertTrue(any("blocked" in p for p in seen))


class ClipboardPackTest(unittest.TestCase):
    """DROPFILES 打包是纯函数——ctypes 落剪贴板的半程没法单测（会动真剪贴板）。"""

    def test_header_and_wide_payload(self):
        import struct
        data = FM._pack_dropfiles([r"D:\a\b.txt", r"D:\中文\方案.docx"])
        p_files, x, y, fnc, fwide = struct.unpack_from("<IiiII", data, 0)
        self.assertEqual(p_files, 20)          # 数据区从第 20 字节开始
        self.assertEqual((x, y), (0, 0))
        self.assertEqual(fnc, 0)
        self.assertEqual(fwide, 1)             # 宽字符（中文路径必须）
        body = data[20:].decode("utf-16-le")
        self.assertEqual(body, "D:\\a\\b.txt\0D:\\中文\\方案.docx\0\0")

    def test_single_path_double_null(self):
        data = FM._pack_dropfiles([r"D:\x.png"])
        self.assertTrue(data[20:].decode("utf-16-le").endswith("\0\0"))

    def test_clear_on_unix_degrades(self):
        with mock.patch.object(FM.os, "name", "posix"):
            self.assertEqual(FM.clear_file_clipboard(), {"ok": True})
            self.assertEqual(FM.get_file_clipboard(), {"files": [], "effect": "copy"})
            with self.assertRaises(FM.FileManagerError):
                FM.set_file_clipboard([r"D:\x"])


if __name__ == "__main__":
    unittest.main()
