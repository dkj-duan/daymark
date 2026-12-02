"""剪贴板历史：存储 CRUD / 去重 / 过期清理 / API 路由 / 剪贴板写回（Windows）。"""
import json
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api, ApiError
from vigil.clipboard import (
    classify_files, content_hash, hdrop_bytes, write_to_clipboard, read_text,
)
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class ClipboardStorageTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")

    def tearDown(self):
        self.st.close()

    def test_add_and_get(self):
        cid = self.st.add_clipboard_item("text", "你好，剪贴板", size=18,
                                         hash=content_hash("text", "你好，剪贴板"))
        self.assertIsNotNone(cid)
        it = self.st.get_clipboard_item(cid)
        self.assertEqual(it["kind"], "text")
        self.assertEqual(it["content"], "你好，剪贴板")
        self.assertFalse(it["pinned"])

    def test_recopy_moves_existing_to_top(self):
        """重复复制同一内容不再新增，而是把原条目刷回第一位（含非相邻重复）。"""
        h_a = content_hash("text", "A")
        a = self.st.add_clipboard_item("text", "A", hash=h_a)
        time.sleep(0.002)
        b = self.st.add_clipboard_item("text", "B", hash=content_hash("text", "B"))
        time.sleep(0.002)
        self.assertIsNone(self.st.add_clipboard_item("text", "A", hash=h_a))
        self.assertEqual(self.st.count_clipboard_items(), 2)
        self.assertEqual([r["id"] for r in self.st.clipboard_items()], [a, b])

    def test_touch_refreshes_timestamp(self):
        first = self.st.add_clipboard_item("text", "first")
        time.sleep(0.002)
        self.st.add_clipboard_item("text", "second")
        time.sleep(0.002)
        t = self.st.touch_clipboard_item(first)
        rows = self.st.clipboard_items()
        self.assertEqual(rows[0]["id"], first)
        self.assertEqual(rows[0]["created_at"], t)

    def test_pinned_stays_above_recopied(self):
        """置顶是用户显式收藏，重新复制不把它挤下去。"""
        pin = self.st.add_clipboard_item("text", "pinned")
        self.st.set_clipboard_pinned(pin, True)
        other = self.st.add_clipboard_item("text", "other")
        self.st.touch_clipboard_item(other)
        self.assertEqual([r["id"] for r in self.st.clipboard_items()], [pin, other])

    def test_list_order_and_filter(self):
        self.st.add_clipboard_item("text", "apple")
        self.st.add_clipboard_item("text", "banana")
        self.st.add_clipboard_item("files", json.dumps([r"D:\v.mp4"]),
                                   text_preview="v.mp4")
        rows = self.st.clipboard_items()
        self.assertEqual([r["kind"] for r in rows], ["files", "text", "text"])
        self.assertEqual(self.st.count_clipboard_items(kind="text"), 2)
        self.assertEqual(self.st.count_clipboard_items(q="v.mp4"), 1)

    def test_pin_kept_on_purge(self):
        old = self.st.add_clipboard_item("text", "old")
        kept = self.st.add_clipboard_item("text", "keep me")
        self.st.set_clipboard_pinned(kept, True)
        far_future = (1 << 62)  # 远超任何 created_at 的时间点
        purged = self.st.purge_clipboard(far_future)
        self.assertEqual(purged, [])  # 无图片文件
        self.assertEqual(self.st.count_clipboard_items(), 1)
        self.assertEqual(self.st.get_clipboard_item(kept)["content"], "keep me")
        self.assertIsNone(self.st.get_clipboard_item(old))

    def test_delete_returns_file_and_clear_keeps_pinned(self):
        cid_img = self.st.add_clipboard_item("image", "", file="clipboard/a.png")
        cid_pin = self.st.add_clipboard_item("text", "pinned one")
        self.st.set_clipboard_pinned(cid_pin, True)
        rel = self.st.delete_clipboard_item(cid_img)
        self.assertEqual(rel, "clipboard/a.png")
        files = self.st.clear_clipboard_items(keep_pinned=True)
        self.assertEqual(files, [])
        self.assertEqual(self.st.count_clipboard_items(), 1)

    def test_files_content_roundtrip(self):
        paths = [r"D:\dir", r"D:\video file.mp4"]
        cid = self.st.add_clipboard_item(
            "files", json.dumps(paths), text_preview="a\nb.mp4", size=123)
        self.assertEqual(json.loads(self.st.get_clipboard_item(cid)["content"]), paths)

    def test_classify_image_files_regardless_of_size(self):
        """图片文件不论多大都归 image；混合复制仍归 files，视频仍归 video。"""
        self.assertEqual(classify_files(["C:/a/big.png", "D:/b/x.JPG"]), "image")
        self.assertEqual(classify_files(["C:/a/shot.webp"]), "image")
        self.assertEqual(classify_files(["C:/a/x.png", "C:/b/y.pdf"]), "files")
        self.assertEqual(classify_files(["C:/a/clip.mp4"]), "video")
        self.assertEqual(classify_files([]), "files")

    def test_path_payload_decides_writeback(self):
        """回写方式看载荷：图片文件仍按文件粘贴，截图位图才走 PNG/DIB。"""
        from vigil.clipboard import _path_payload
        item = {"kind": "image", "content": json.dumps(["C:/a/x.png"]),
                "file": "clipboard/thumb-1.png"}
        self.assertEqual(_path_payload(item), ["C:/a/x.png"])
        self.assertIsNone(_path_payload(
            {"kind": "image", "content": "", "file": "clipboard/clip_1.png"}),
            "截图条目 content 为空，不能误判成文件型")
        self.assertIsNone(_path_payload({"kind": "text", "content": "普通文本"}))

    def test_backfill_reclassifies_old_image_file_rows(self):
        """旧规则写下的"纯图片=files"行，升级后启动时重分类为 image 并重算 hash。"""
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "t.db")
        st = Storage(path)
        norm = json.dumps(["C:/pics/old.png"], ensure_ascii=False)
        st.add_clipboard_item("files", norm, text_preview="old.png",
                              size=10, hash=content_hash("files", norm.lower()))
        st.set_setting("clipboard_kind_v2", None)   # 模拟没跑过这次迁移的老库
        st.close()

        st = Storage(path)
        row = st.get_clipboard_item(st.clipboard_items()[0]["id"])
        self.assertEqual(row["kind"], "image", "纯图片行应重分类为 image")
        # hash 不对外暴露（_clipboard_row 过滤），直接查列验证是否一起重算
        h = st._db.execute("SELECT hash FROM clipboard_items WHERE id = ?",
                           (row["id"],)).fetchone()["hash"]
        self.assertEqual(h, content_hash("image", norm.lower()),
                         "hash 必须一起重算，否则同内容再复制会去重失败")
        mixed = json.dumps(["C:/a.png", "C:/b.pdf"], ensure_ascii=False)
        st.add_clipboard_item("files", mixed, text_preview="a\nb.pdf", size=1)
        st.close()

        st = Storage(path)   # 迁移标记已置位：新写入的行不再被改动
        kinds = [r["kind"] for r in st.clipboard_items()]
        self.assertIn("files", kinds, "混合复制不受回填影响")
        st.close()


class ClipboardApiTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.notifier = Notifier(self.st)
        self.scheduler = Scheduler(self.st, self.notifier, threading.Event())
        self.api = Api(self.st, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.st.close()

    def test_list_empty(self):
        status, data = self.api.handle("GET", "/api/clipboard/list", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["items"], [])
        self.assertEqual(data["total"], 0)

    def test_list_pagination_and_filter(self):
        for i in range(5):
            self.st.add_clipboard_item("text", f"item {i}")
        q = {"page": ["2"], "page_size": ["2"]}
        status, data = self.api.handle("GET", "/api/clipboard/list", q, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 5)
        self.assertEqual(len(data["items"]), 2)

    def test_pin_toggle_and_404(self):
        cid = self.st.add_clipboard_item("text", "x")
        status, data = self.api.handle("POST", f"/api/clipboard/{cid}/pin", {}, {})
        self.assertTrue(data["pinned"])
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/clipboard/99999/pin", {}, {})
        self.assertEqual(ctx.exception.status, 404)

    def test_delete_missing_is_ok(self):
        status, data = self.api.handle("DELETE", "/api/clipboard/424242", {}, {})
        self.assertEqual(status, 200)

    def test_copy_missing_404(self):
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/clipboard/88888/copy", {}, {})
        self.assertEqual(ctx.exception.status, 404)

    def test_clear_reports_count(self):
        for i in range(3):
            self.st.add_clipboard_item("text", f"c{i}")
        status, data = self.api.handle("POST", "/api/clipboard/clear", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["cleared"], 0)  # 无图片文件时 cleared 记录的是图片数
        self.assertEqual(self.st.count_clipboard_items(), 0)

    def test_merge_note_route_returns_note_uid(self):
        first = self.st.add_clipboard_item("text", "发票信息")
        second = self.st.add_clipboard_item("text", "报销记录")
        status, reply = self.api.handle("POST", "/api/clipboard/merge-note", {}, {"ids": [second, first]})
        self.assertEqual(status, 200)
        self.assertEqual(self.st.get_note(reply["uid"])["body"], "报销记录\n\n发票信息")

    def test_merge_route_rejects_invalid_records(self):
        with self.assertRaises(ApiError) as caught:
            self.api.handle("POST", "/api/clipboard/merge-note", {}, {"ids": [True]})
        self.assertEqual(caught.exception.status, 400)


class HdropTest(unittest.TestCase):
    def test_hdrop_bytes_structure(self):
        bs = chr(92)  # 反斜杠（避免源码转义歧义）
        data = hdrop_bytes(["D:" + bs + "a.txt", "D:" + bs + "b c.mp4"])
        import struct
        p_files, pt_x, pt_y, f_nc, f_wide = struct.unpack("IiiiI", data[:20])
        self.assertEqual(p_files, 20)
        self.assertEqual((pt_x, pt_y, f_nc, f_wide), (0, 0, 0, 1))
        tail = data[20:].decode("utf-16-le")
        self.assertEqual(tail,
                         "D:" + bs + "a.txt" + chr(0)
                         + "D:" + bs + "b c.mp4" + chr(0) + chr(0))


class ClassifyFilesTest(unittest.TestCase):
    def test_video_extensions(self):
        for name in ("movie.mp4", "clip.MKV", "v.webm", "a.mov", "x.rmvb", "y.m4v"):
            self.assertEqual(classify_files(["D:" + chr(92) + name]), "video", name)

    def test_non_video(self):
        for name in ("doc.docx", "song.mp3", "noext", "archive.zip"):
            self.assertEqual(classify_files(["D:" + chr(92) + name]), "files", name)

    def test_image_files_are_image(self):
        """图片文件不论大小都归 image（分类只看扩展名，不看体积）。"""
        for name in ("img.png", "shot.JPG", "pic.webp", "scan.bmp", "huge.tif"):
            self.assertEqual(classify_files(["D:" + chr(92) + name]), "image", name)

    def test_mixed_selection_is_video(self):
        paths = ["D:" + chr(92) + "readme.txt", "D:" + chr(92) + "film.mp4"]
        self.assertEqual(classify_files(paths), "video")


@unittest.skipIf(os.name != "nt", "仅 Windows")
class ClipboardRoundtripTest(unittest.TestCase):
    """真实剪贴板写回/读取（会覆盖当前剪贴板内容，请知悉）。"""

    def test_text_roundtrip(self):
        payload = "剪贴板历史 roundtrip 2026-09-19"
        ok = write_to_clipboard({"kind": "text", "content": payload}, None)
        self.assertTrue(ok)
        self.assertEqual(read_text(), payload)

    def test_files_write(self):
        tmp = os.path.join(__file__, "x-not-exist")
        paths = [tmp]
        ok = write_to_clipboard(
            {"kind": "files", "content": json.dumps(paths)}, None)
        self.assertTrue(ok)  # 只写路径，不要求文件存在

    def test_video_write_same_as_files(self):
        # 回归测试：video 必须以 CF_HDROP 格式写回（曾误入图片分支写成 PNG 格式，
        # 导致「复制成功」但粘贴不出来）
        from unittest.mock import patch
        from vigil import clipboard as cb
        paths = [os.path.join(os.path.dirname(__file__), "x-video-not-exist.mp4")]
        calls = []
        with patch.object(cb, "_set_clip_data",
                          side_effect=lambda u, k, c, fmt, data: calls.append(fmt) or True):
            with patch.object(cb, "_png_format_id", return_value=49508):
                ok = write_to_clipboard(
                    {"kind": "video", "content": json.dumps(paths)}, None)
        self.assertTrue(ok)
        self.assertEqual(calls, [cb.CF_HDROP])  # 只写 HDROP，绝不能写成 PNG

    def test_write_image_roundtrip(self):
        """write_image 写进剪贴板后能被标准读取方拿回（截图必须真进剪贴板，
        这是「截图确认不卡顿」改造后保住的核心契约）。"""
        from PIL import Image, ImageGrab
        from vigil.clipboard import write_image
        img = Image.new("RGB", (64, 48), (200, 30, 60))
        self.assertTrue(write_image(img))
        got = ImageGrab.grabclipboard()
        self.assertIsNotNone(got, "剪贴板里没有图片")
        self.assertEqual(tuple(got.size), (64, 48))

    def test_write_text_roundtrip(self):
        from vigil.clipboard import write_text
        payload = f"native clipboard write {time.time()}"
        self.assertTrue(write_text(payload))
        self.assertEqual(read_text(), payload)

    def test_image_writes_dib_and_png(self):
        # 截图进剪贴板的格式契约：CF_DIB（通用粘贴）+ 注册 "PNG"（微信/QQ/Office）
        from unittest.mock import patch
        from PIL import Image
        from vigil import clipboard as cb
        img = Image.new("RGB", (4, 2), (255, 0, 0))
        captured = {}
        with patch.object(cb, "_put_formats",
                          side_effect=lambda *pairs: captured.update(pairs=pairs) or True):
            with patch.object(cb, "_png_format_id", return_value=49508):
                self.assertTrue(cb.write_image(img))
        fmts = [f for f, _ in captured["pairs"]]
        self.assertIn(cb.CF_DIB, fmts)
        self.assertIn(49508, fmts)
        dib = dict(captured["pairs"])[cb.CF_DIB]
        self.assertEqual(dib[:4], b"\x28\x00\x00\x00")  # BITMAPINFOHEADER 40 字节

    def test_existing_png_is_reused_and_dib_keeps_pixel_order_and_padding(self):
        import io
        import struct
        from unittest.mock import patch
        from PIL import Image
        from vigil import clipboard as cb

        for mode in ("RGB", "RGBA"):
            with self.subTest(mode=mode):
                img = Image.new(mode, (5, 7), "#283c66")
                img.putpixel((4, 0), (170, 25, 65) if mode == "RGB" else (170, 25, 65, 200))
                buffer = io.BytesIO()
                img.save(buffer, format="PNG", compress_level=1)
                png = buffer.getvalue()
                with patch.object(img, "save", side_effect=AssertionError("PNG was already encoded")), \
                     patch.object(cb, "_put_formats", return_value=True) as put, \
                     patch.object(cb, "_png_format_id", return_value=49508):
                    self.assertTrue(cb.write_image(img, png=png))
                formats = dict(put.call_args.args)
                self.assertIs(formats[49508], png)
                dib = formats[cb.CF_DIB]
                if mode == "RGBA":
                    self.assertEqual(dib[40 + 6 * 20 + 4 * 4 + 3], 200)
                bmp = struct.pack("<2sIHHI", b"BM", 14 + len(dib), 0, 0, 54) + dib
                with Image.open(io.BytesIO(bmp)) as decoded:
                    self.assertEqual(decoded.convert("RGB").tobytes(), img.convert("RGB").tobytes())


@unittest.skipIf(os.name != "nt", "仅 Windows")
class ClipboardMonitorTest(unittest.TestCase):
    """端到端：监听线程捕获新复制的内容（用 PowerShell 置剪贴板绕开自身抑制）。"""

    def test_monitor_captures_text(self):
        import subprocess
        import tempfile
        import time
        from vigil.clipboard import ClipboardMonitor

        tmp = tempfile.mkdtemp()
        st = Storage(os.path.join(tmp, "vigil.db"))
        stop = threading.Event()
        mon = ClipboardMonitor(st, tmp, stop)
        self.assertTrue(mon.start())
        try:
            payload = f"monitor capture {time.time()}"
            subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"Set-Clipboard -Value '{payload}'"],
                check=True, timeout=15)
            rows = []
            for _ in range(24):  # 最多等 6 秒
                rows = st.clipboard_items()
                if rows and rows[0]["content"] == payload:
                    break
                time.sleep(0.25)
            self.assertTrue(rows, "监听未捕获到任何条目")
            self.assertEqual(rows[0]["content"], payload)
            self.assertEqual(rows[0]["kind"], "text")
        finally:
            stop.set()


if __name__ == "__main__":
    unittest.main()
