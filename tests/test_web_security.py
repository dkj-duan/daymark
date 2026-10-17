"""本机端口的跨站写请求防护 + 更新下载校验和绑定 + 会话有效期。"""
import http.client
import json
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import SESSION_TTL_MS, Api, ApiError
from vigil.app import VigilApp, VigilServer
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class CrossSiteTest(unittest.TestCase):
    """浏览器里任何网页都能对 127.0.0.1:端口 发 POST，写操作必须挡住跨站。"""

    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.storage = Storage(os.path.join(tempfile.mkdtemp(), "t.db"))
        cls.notifier = Notifier(cls.storage)
        cls.scheduler = Scheduler(cls.storage, cls.notifier, threading.Event())
        cls.app = VigilApp(cls.storage, cls.scheduler, cls.notifier, self_port=0)
        cls.server = VigilServer(("127.0.0.1", 0), cls.app)
        cls.host, cls.port = cls.server.server_address[0], cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.scheduler.stop()
        cls.storage.close()

    def post(self, path, body, headers=None):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=5)
        h = {"Content-Type": "application/json"}
        h.update(headers or {})
        conn.request("POST", path, json.dumps(body), h)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, data

    def test_cross_site_post_rejected(self):
        before = self.storage.count_todos(view="all")
        st, _ = self.post("/api/todos", {"title": "x"},
                          {"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st, 403)
        st, _ = self.post("/api/todos", {"title": "x"},
                          {"Origin": "http://evil.example.com"})
        self.assertEqual(st, 403)
        st, _ = self.post("/api/todos", {"title": "x"},
                          {"Referer": "http://evil.example.com/p"})
        self.assertEqual(st, 403)
        st, _ = self.post("/api/todos", {"title": "x"}, {"Origin": "null"})
        self.assertEqual(st, 403, "file:// 之类不透明来源的网页同样不许写")
        self.assertEqual(self.storage.count_todos(view="all"), before,
                         "被拒的请求不得落库")

    def test_same_origin_and_headless_post_allowed(self):
        st, _ = self.post("/api/todos", {"title": "同源"},
                          {"Origin": f"http://{self.host}:{self.port}",
                           "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(st, 200)
        st, _ = self.post("/api/todos", {"title": "命令行"})   # curl / 脚本不带这些头
        self.assertEqual(st, 200)

    def test_cross_site_get_still_works(self):
        """只收紧写操作：读接口与页面本身不能因为这道校验坏掉。"""
        conn = http.client.HTTPConnection(self.host, self.port, timeout=5)
        conn.request("GET", "/api/session", headers={"Origin": "http://evil.example.com"})
        r = conn.getresponse()
        self.assertEqual(r.status, 200)
        json.loads(r.read())
        conn.close()


class ApiHardeningTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def test_download_requires_checked_manifest(self):
        """没先检查更新（清单没落地 url+sha256）就不许下载，也不接受客户端另指地址。"""
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/update/download", {},
                            {"url": "http://evil.example/x.exe"})
        self.assertEqual(ctx.exception.status, 400)
        self.api._update_target = {"url": "http://ok.example/a.exe", "sha256": ""}
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/update/download", {}, {})
        self.api._update_target = {"url": "http://ok.example/a.exe", "sha256": "ab" * 32}
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/update/download", {},
                            {"url": "http://evil.example/b.exe"})
        self.assertEqual(ctx.exception.status, 400)

    def test_webhook_scheme_whitelist(self):
        for bad in ("file:///C:/Windows/win.ini", "gopher://127.0.0.1:1/x"):
            with self.assertRaises(ApiError) as ctx:
                self.api.handle("POST", "/api/settings", {},
                                {"notify": {"webhooks": [{"url": bad}]}})
            self.assertEqual(ctx.exception.status, 400)
        self.api.handle("POST", "/api/settings", {},
                        {"notify": {"webhooks": [{"url": "http://127.0.0.1:9/hook"}]}})
        hooks = (self.storage.get_setting("notify", {}) or {}).get("webhooks")
        self.assertEqual(hooks[0]["url"], "http://127.0.0.1:9/hook", "本机告警回调要能填")

    def test_session_sliding_expiry(self):
        from vigil.storage import now_ms
        self.api._set_password("secret")
        st, d = self.api.handle("POST", "/api/login", {}, {"password": "secret"})
        token = d["token"]
        self.assertTrue(self.api.session_touch(token))
        self.api.sessions[token] = now_ms() - SESSION_TTL_MS - 1000
        self.assertFalse(self.api.session_touch(token), "超过有效期要判失效")
        self.assertNotIn(token, self.api.sessions)


class HandlerTimeoutTest(unittest.TestCase):
    def test_socket_timeout_bounds_stalled_clients(self):
        """停滞客户端（只发一半 Content-Length 就停住）不许挂死线程：默认 None 时
        self.rfile.read(length) 会永久阻塞，ThreadingHTTPServer 一线程一请求。
        timeout 只作用于阻塞的读/写调用本身，不掐处理耗时——长轮询是服务端
        处理完才写，不受影响。"""
        from vigil.app import Handler
        self.assertEqual(Handler.timeout, 300)


class UserContentSecurityTest(unittest.TestCase):
    """用户内容同源内联 = 应用源内 XSS：.svg/.xml 顶层导航可执行脚本并 fetch
    /api/settings 外发明文 Key。契约：用户内容响应一律 nosniff + CSP sandbox，
    可执行 MIME/扩展名强制 Content-Disposition: attachment（<img src> 渲染不受
    attachment 影响，png 仍可内嵌预览）。"""

    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.tmp = tempfile.mkdtemp()
        cls.storage = Storage(os.path.join(cls.tmp, "t.db"))
        cls.notifier = Notifier(cls.storage)
        cls.scheduler = Scheduler(cls.storage, cls.notifier, threading.Event())
        cls.app = VigilApp(cls.storage, cls.scheduler, cls.notifier, self_port=0)
        cls.server = VigilServer(("127.0.0.1", 0), cls.app)
        cls.host, cls.port = cls.server.server_address[0], cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.data_dir = cls.tmp     # Storage 库所在目录 = 文件流的读放行区

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.scheduler.stop()
        cls.storage.close()

    def get(self, path):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=5)
        conn.request("GET", path)
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r, data

    def post(self, path, body):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=5)
        conn.request("POST", path, json.dumps(body),
                     {"Content-Type": "application/json"})
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, data

    def put_raw(self, path, body):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=5)
        conn.request("PUT", path, body,
                     {"Content-Type": "application/octet-stream"})
        r = conn.getresponse()
        data = r.read()
        conn.close()
        return r.status, data

    @staticmethod
    def _assert_guarded(test, resp, name):
        test.assertEqual(resp.getheader("X-Content-Type-Options"), "nosniff", name)
        test.assertEqual(resp.getheader("Content-Security-Policy"), "sandbox", name)

    def test_files_raw_svg_and_xml_forced_attachment(self):
        from urllib.parse import quote
        svg = os.path.join(self.data_dir, "evil.svg")
        with open(svg, "w", encoding="utf-8") as f:
            f.write('<svg xmlns="http://www.w3.org/2000/svg">'
                    "<script>fetch('/api/settings')</script></svg>")
        xml = os.path.join(self.data_dir, "evil.xml")
        with open(xml, "w", encoding="utf-8") as f:
            f.write('<?xml version="1.0"?><x>hi</x>')
        for p in (svg, xml):
            resp, _ = self.get("/api/files/raw?path=" + quote(p))
            self.assertEqual(resp.status, 200, p)
            self._assert_guarded(self, resp, p)
            self.assertTrue(
                (resp.getheader("Content-Disposition") or "").startswith("attachment"),
                f"{p} 必须强制 attachment")

    def test_files_raw_png_stays_inline(self):
        from urllib.parse import quote
        png = os.path.join(self.data_dir, "ok.png")
        with open(png, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n" + b"fakepng")
        resp, _ = self.get("/api/files/raw?path=" + quote(png))
        self.assertEqual(resp.status, 200)
        self.assertEqual(resp.getheader("Content-Type"), "image/png")
        self._assert_guarded(self, resp, "png")
        self.assertIsNone(resp.getheader("Content-Disposition"),
                          "图片内嵌预览不许被 attachment 打断")

    def test_video_file_xml_forced_attachment(self):
        from urllib.parse import quote
        xml = os.path.join(self.data_dir, "clip.xml")   # _VIDEO_MIME 有 .xml → text/xml
        with open(xml, "w", encoding="utf-8") as f:
            f.write("<?xml version='1.0'?><x/>")
        resp, _ = self.get("/api/videos/file?path=" + quote(xml))
        self.assertEqual(resp.status, 200)
        self._assert_guarded(self, resp, "xml")
        self.assertTrue(
            (resp.getheader("Content-Disposition") or "").startswith("attachment"))

    def test_note_attachment_svg_forced_attachment(self):
        """笔记图片附件（.svg 合法）是用户内容：顶层导航不许在其源内执行脚本。"""
        status, raw = self.post("/api/notes", {"title": "笔记", "body": ""})
        self.assertEqual(status, 200)
        uid = json.loads(raw)["note"]["uid"]
        status, raw = self.put_raw(
            f"/api/notes/file?note={uid}&name=evil.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>x</script></svg>')
        self.assertEqual(status, 200)
        sha = json.loads(raw)["blob"]["sha256"]
        resp, _ = self.get(f"/api/notes/file/{sha}")
        self.assertEqual(resp.status, 200)
        self._assert_guarded(self, resp, "note svg")
        self.assertTrue(
            (resp.getheader("Content-Disposition") or "").startswith("attachment"))

    def test_note_attachment_png_stays_inline(self):
        status, raw = self.post("/api/notes", {"title": "笔记", "body": ""})
        self.assertEqual(status, 200)
        uid = json.loads(raw)["note"]["uid"]
        status, raw = self.put_raw(
            f"/api/notes/file?note={uid}&name=p.png",
            b"\x89PNG\r\n\x1a\n" + b"fakepng")
        self.assertEqual(status, 200)
        sha = json.loads(raw)["blob"]["sha256"]
        resp, _ = self.get(f"/api/notes/file/{sha}")
        self.assertEqual(resp.status, 200)
        self._assert_guarded(self, resp, "note png")
        self.assertIsNone(resp.getheader("Content-Disposition"))


if __name__ == "__main__":
    unittest.main()
