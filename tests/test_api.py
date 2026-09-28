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

    def test_add_entry_with_project_id(self):
        """手动日报条目应能挂到 Git 项目上（project_id 落库）。"""
        pid = self.storage.add_report_project("demo", "F:/somewhere/demo")
        status, data = self.call("POST", "/api/report/entries", {
            "content": "修复登录跳转", "title": "demo", "project_id": pid,
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["entry"]["project_id"], pid)
        self.assertEqual(data["entry"]["project_name"], "demo")

    def test_settings_report_hotkey_defaults_enabled(self):
        """未写入过 report 设置时，接口应返回与后端一致的热键默认（启用）。"""
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["report"].get("hotkey_enabled", True))
        self.assertEqual(data["report"].get("hotkey") or "ctrl+alt+d", "ctrl+alt+d")

    def test_profile_avatar_upload_and_delete(self):
        import base64
        # 1x1 PNG
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        b64 = base64.b64encode(png).decode("ascii")
        status, data = self.call("POST", "/api/profile/avatar", {"image": f"data:image/png;base64,{b64}"})
        self.assertEqual(status, 200)
        self.assertTrue(data["profile"].get("avatar"))
        self.assertIn("/api/profile/avatar.png", data["profile"].get("avatar_url", ""))
        _, settings = self.call("GET", "/api/settings")
        self.assertIn("avatar_url", settings["profile"])
        self.assertTrue(settings["profile"]["avatar_url"].startswith("/api/profile/avatar.png"))
        status, data = self.call("DELETE", "/api/profile/avatar")
        self.assertEqual(status, 200)
        self.assertFalse(data["profile"].get("avatar_url"))

    def test_avatar_large_image_converts_webp(self):
        """体积偏大的原图应落盘为 WebP（有 Pillow 时）。"""
        import base64
        import io
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow 不可用")
        # 800x800 随机像素，PNG 基本不可压，确保超过体积阈值
        im = Image.frombytes("RGB", (800, 800), os.urandom(800 * 800 * 3))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        raw = buf.getvalue()
        self.assertGreater(len(raw), 200 * 1024)
        b64 = base64.b64encode(raw).decode("ascii")
        status, data = self.call("POST", "/api/profile/avatar", {"image": b64})
        self.assertEqual(status, 200)
        self.assertEqual(data.get("format"), "webp")
        self.assertEqual(data["profile"].get("avatar"), "avatar.webp")
        path = self.api.avatar_file_path()
        with open(path, "rb") as f:
            head = f.read(12)
        self.assertEqual(head[:4], b"RIFF")
        self.assertEqual(head[8:12], b"WEBP")
        self.call("DELETE", "/api/profile/avatar")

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

    def test_search_empty_query_shape(self):
        """空查询也要回齐所有分组：前端按固定键渲染，少一个就整块崩。"""
        status, data = self.call("GET", "/api/search", query={"q": [""]})
        self.assertEqual(status, 200)
        for k in ("entries", "projects", "monitors", "ports", "todos",
                  "clips", "devlogs", "notes", "reports", "files"):
            self.assertIn(k, data)
            self.assertIsInstance(data[k], list)

    def test_downsample_keeps_all_up_buckets_up(self):
        """降采样取桶内最坏状态：全 up 的桶不能因为哨兵值被标成"缓慢"。"""
        from vigil.storage import STATUS_UP
        rows = [{"time": 1000 + i * 100, "latency": 10.0, "status": STATUS_UP, "msg": ""}
                for i in range(400)]
        points = self.api._downsample(rows, 300)
        self.assertTrue(points)
        self.assertEqual({p["s"] for p in points}, {STATUS_UP})
        self.assertLess(len(points), len(rows), "400 点应被压到 300 桶")

    def test_invalid_numeric_body_is_400_not_500(self):
        """脏参数该 400：project_id / 子任务 id 之前直接 int() 抛 ValueError → 500。"""
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/report/entries",
                      {"content": "x", "project_id": "abc"})
        self.assertEqual(ctx.exception.status, 400)
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/todos",
                      {"title": "t", "subtasks": [{"id": "abc", "title": "s"}]})
        self.assertEqual(ctx.exception.status, 400)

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
