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


if __name__ == "__main__":
    unittest.main()
