"""Quick Look 全局文件预览：类型判定 / 信息载荷 / CURRENT 流转 / API 契约。

选中项探测（comtypes COM）与低级键盘钩子需要真实 Explorer 焦点，无头
不可测——它们的守卫口径由实现里的注释与真实使用兜底；这里锁纯函数与
API 面。
"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import peek  # noqa: E402


class ClassifyTest(unittest.TestCase):

    def test_kinds(self):
        cases = {
            "a.png": "image", "b.JPG": "image", "c.webp": "image",
            "d.mp4": "video", "e.mkv": "video",
            "f.mp3": "audio", "g.flac": "audio",
            "h.pdf": "pdf", "i.md": "text", "j.py": "text", "k.json": "text",
            "l.docx": "office", "m.xlsx": "office",
            "n.exe": "other", "o.zip": "other", "": "other",
        }
        for name, want in cases.items():
            self.assertEqual(peek.classify(os.path.join("x", name)), want, name)

    def test_info_payload_text(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "note.md")
            with open(p, "w", encoding="utf-8") as f:
                f.write("# 标题\n正文")
            d = peek.info_payload(p)
            self.assertEqual(d["kind"], "text")
            self.assertEqual(d["name"], "note.md")
            self.assertEqual(d["ext"], ".md")
            self.assertEqual(d["text"], "# 标题\n正文")
            self.assertGreater(d["size"], 0)

    def test_info_payload_big_text_no_content(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "big.txt")
            with open(p, "wb") as f:
                f.write(b"x" * (peek._TEXT_MAX + 1))
            d = peek.info_payload(p)
            self.assertEqual(d["kind"], "text")
            self.assertNotIn("text", d)      # 超限只给元信息


class SelectedFileThreadTest(unittest.TestCase):
    """comtypes 只在 import 它的线程自动 CoInitialize：Space 触发每次都是
    新工作线程，selected_file 必须自己初始化 COM——否则 CoCreateInstance
    必炸 CO_E_NOTINITIALIZED（2026-10-25 真机：首次成功、之后全部空转的
    元凶）。断言「新线程里不抛错」；返回值不定（无头环境前台不是
    资源管理器，None 是预期）。"""

    def test_selected_file_in_fresh_thread_does_not_raise(self):
        import threading
        try:
            import comtypes  # noqa: F401
        except ImportError:
            self.skipTest("需要 comtypes")
        err = {}

        def run():
            try:
                peek.selected_file()
            except Exception as e:   # noqa: BLE001 - 测试就是要抓这个
                err["e"] = e
        t = threading.Thread(target=run)
        t.start()
        t.join()
        self.assertNotIn("e", err)


class PeekApiTest(unittest.TestCase):

    def setUp(self):
        import threading
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        from vigil.storage import Storage
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.addCleanup(self.storage.close)
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   threading.Event())
        self.addCleanup(self.scheduler.stop)
        self.api = Api(self.storage, self.scheduler, self.scheduler.notifier,
                       self_port=8686)
        self.addCleanup(peek.CURRENT.update, path="", at=0.0)

    def test_current_with_text_file(self):
        p = os.path.join(self.tmp.name, "hello.txt")
        with open(p, "w", encoding="utf-8") as f:
            f.write("你好世界")
        peek.CURRENT.update(path=p, at=1.0)
        code, d = self.api.peek_current(None, {}, {})
        self.assertEqual(code, 200)
        self.assertTrue(d["ok"])
        self.assertEqual(d["kind"], "text")
        self.assertEqual(d["text"], "你好世界")
        self.assertIn("/api/files/raw?path=", d["url"])

    def test_current_missing_target(self):
        peek.CURRENT.update(path="", at=0.0)
        code, d = self.api.peek_current(None, {}, {})
        self.assertEqual(code, 200)
        self.assertFalse(d["ok"])

    def test_current_dead_path(self):
        peek.CURRENT.update(path=os.path.join(self.tmp.name, "gone.txt"), at=1.0)
        _, d = self.api.peek_current(None, {}, {})
        self.assertFalse(d["ok"])

    def test_raw_stream_allowed_after_current(self):
        """CURRENT 命中后该文件进会话媒体白名单，/api/files/raw 可流式读取。"""
        import http.client
        from urllib.parse import quote

        from vigil.app import VigilApp, VigilServer
        p = os.path.join(self.tmp.name, "img.png")
        with open(p, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\nfake")
        peek.CURRENT.update(path=p, at=1.0)
        _, d = self.api.peek_current(None, {}, {})
        self.assertTrue(d["ok"])
        server = VigilServer(("127.0.0.1", 0), VigilApp(
            self.storage, self.scheduler, self.scheduler.notifier))
        thread = __import__("threading").Thread(target=server.serve_forever,
                                                daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/api/files/raw?path=" + quote(p))
        resp = conn.getresponse()
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.read(), b"\x89PNG\r\n\x1a\nfake")


class PeekSettingsTest(unittest.TestCase):

    def test_files_view_carries_peek_enabled(self):
        from vigil.settings_contract import files_view
        self.assertIs(files_view({}).get("peek_enabled"), True)
        self.assertIs(files_view({"peek_enabled": False})["peek_enabled"], False)
        # 文件页内联保存（只带索引键）不许把开关弄丢
        cur = files_view({"peek_enabled": False})
        cur.update({"auto_interval_min": 120})
        self.assertIs(files_view(cur)["peek_enabled"], False)


if __name__ == "__main__":
    unittest.main()
