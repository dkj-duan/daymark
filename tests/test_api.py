"""API 层单元测试 + 一条真实的调度集成链路。"""
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_http import Fixture
from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = Fixture()
        cls.fx.start()

    @classmethod
    def tearDownClass(cls):
        cls.fx.stop()

    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_create_and_list(self):
        status, data = self.call("POST", "/api/monitors", {
            "name": "本机", "type": "http", "target": self.fx.url("/ok"),
            "config": {"interval": 30, "keyword": "hello"},
        })
        self.assertEqual(status, 200)
        m = data["monitor"]
        self.assertEqual(m["config"]["interval"], 30)
        self.assertEqual(m["config"]["keyword"], "hello")
        self.assertTrue(m["config"]["follow_redirects"])  # 默认值补全

        status, data = self.call("GET", "/api/monitors")
        self.assertEqual(len(data["monitors"]), 1)

    def test_normalize_http_scheme(self):
        _, data = self.call("POST", "/api/monitors", {"type": "http", "target": "example.com/x"})
        self.assertEqual(data["monitor"]["target"], "http://example.com/x")

    def test_normalize_errors(self):
        with self.assertRaises(ApiError):
            self.call("POST", "/api/monitors", {"type": "http", "target": ""})
        with self.assertRaises(ApiError):
            self.call("POST", "/api/monitors", {"type": "smtp", "target": "x"})
        with self.assertRaises(ApiError):
            self.call("POST", "/api/monitors", {"type": "tcp", "target": "no-port"})
        with self.assertRaises(ApiError):
            self.call("POST", "/api/monitors", {"type": "http", "target": "http://x/",
                                                "config": {"method": "BREW"}})

    def test_update_pause_resume_delete(self):
        _, data = self.call("POST", "/api/monitors", {"type": "tcp", "target": "127.0.0.1:80"})
        mid = data["monitor"]["id"]
        _, data = self.call("PUT", f"/api/monitors/{mid}",
                            {"name": "改名", "type": "tcp", "target": "127.0.0.1:443"})
        self.assertEqual(data["monitor"]["target"], "127.0.0.1:443")
        self.call("POST", f"/api/monitors/{mid}/pause")
        self.assertFalse(self.storage.get_monitor(mid)["active"])
        self.call("POST", f"/api/monitors/{mid}/resume")
        self.assertTrue(self.storage.get_monitor(mid)["active"])
        self.call("DELETE", f"/api/monitors/{mid}")
        self.assertIsNone(self.storage.get_monitor(mid))
        with self.assertRaises(ApiError):
            self.call("DELETE", f"/api/monitors/{mid}")

    def test_dry_check(self):
        status, data = self.call("POST", "/api/test",
                                 {"type": "http", "target": self.fx.url("/ok")})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])

    def test_heartbeats_endpoint(self):
        _, data = self.call("POST", "/api/monitors", {"type": "http", "target": "http://x/"})
        mid = data["monitor"]["id"]
        from vigil.storage import STATUS_UP
        now = int(time.time() * 1000)
        for i in range(5):
            self.storage.insert_heartbeat(mid, now - (5 - i) * 1000, STATUS_UP, 10.0 + i, "")
        _, hb = self.call("GET", f"/api/monitors/{mid}/heartbeats", query={"range": ["1h"]})
        self.assertEqual(hb["range"], "1h")
        self.assertEqual(len(hb["points"]), 5)
        _, beats = self.call("GET", f"/api/monitors/{mid}/beats", query={"limit": ["3"]})
        self.assertEqual(len(beats["beats"]), 3)

    def test_incidents_endpoint(self):
        _, data = self.call("POST", "/api/monitors", {"type": "http", "target": "http://x/"})
        mid = data["monitor"]["id"]
        self.storage.open_incident(mid, 1000, "boom")
        _, data = self.call("GET", "/api/incidents", query={"monitor_id": [str(mid)]})
        self.assertEqual(data["incidents"][0]["monitor_name"], "http://x/")

    def test_overview_shape(self):
        _, data = self.call("GET", "/api/overview")
        self.assertEqual(data["monitors"], [])
        self.assertEqual(data["overall"], "up")

    def test_settings_roundtrip_and_mask(self):
        # 未配置时系统通知默认开启（待办提醒与网站告警共用）
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["notify"].get("toast"))
        self.call("POST", "/api/settings", {"notify": {"toast": True}, "retention_days": 15})
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["notify"]["toast"])
        self.assertEqual(data["retention_days"], 15)
        self.call("POST", "/api/settings", {"notify": {"toast": False}})
        _, data = self.call("GET", "/api/settings")
        self.assertFalse(data["notify"]["toast"])
        # 邮箱密码：设置后读取被掩码，留空不覆盖
        self.call("POST", "/api/settings", {"notify": {"email": {"enabled": True, "password": "s3cret"}}})
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["notify"]["email"]["has_password"])
        self.assertEqual(data["notify"]["email"].get("password", ""), "")
        self.call("POST", "/api/settings", {"notify": {"email": {"password": ""}}})
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["notify"]["email"]["has_password"])  # 留空 = 保留旧密码
        # UI 密码：设置 + 校验 + 清除
        self.call("POST", "/api/settings", {"ui_password": "pw123"})
        self.assertTrue(self.api.verify_password("pw123"))
        self.assertFalse(self.api.verify_password("wrong"))
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["ui_password_set"])
        self.call("POST", "/api/settings", {"ui_password": None})
        self.assertFalse(self.api.verify_password("pw123"))

    def test_login(self):
        self.call("POST", "/api/settings", {"ui_password": "abc"})
        with self.assertRaises(ApiError) as cm:
            self.call("POST", "/api/login", {"password": "wrong"})
        self.assertEqual(cm.exception.status, 401)
        status, data = self.call("POST", "/api/login", {"password": "abc"})
        self.assertEqual(status, 200)
        self.assertIn("token", data)

    def test_unknown_route(self):
        with self.assertRaises(ApiError) as cm:
            self.call("GET", "/api/nothing")
        self.assertEqual(cm.exception.status, 404)


class IntegrationTest(unittest.TestCase):
    """起真实调度线程，验证 添加→自动检查→心跳落库 全链路。"""

    def test_full_loop(self):
        fx = Fixture()
        fx.start()
        storage = Storage(":memory:")
        stop_event = threading.Event()
        scheduler = Scheduler(storage, Notifier(storage), stop_event)
        api = Api(storage, scheduler, Notifier(storage))
        try:
            _, data = api.handle("POST", "/api/monitors", {}, {
                "name": "fixture", "type": "http", "target": fx.url("/ok"),
                "config": {"interval": 5, "retries": 1},
            })
            mid = data["monitor"]["id"]
            scheduler.start()
            deadline = time.time() + 5
            beats = []
            while time.time() < deadline:
                beats = storage.recent_beats(mid, 1)
                if beats:
                    break
                time.sleep(0.1)
            self.assertTrue(beats, "5 秒内应产生至少一次心跳")
            self.assertEqual(scheduler.get_state(mid)["state"], "up")
        finally:
            stop_event.set()
            scheduler.stop()
            storage.close()
            fx.stop()


if __name__ == "__main__":
    unittest.main()
