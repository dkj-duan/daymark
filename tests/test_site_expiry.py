"""站点证书链路回归测试，仅用内存数据库和模拟 TLS 连接。"""
import ssl
import threading
import unittest
from unittest.mock import Mock, patch

from vigil import checker
from vigil.api import Api
from vigil.scheduler import Runtime, Scheduler
from vigil.storage import Storage, now_ms


DAY = 86_400_000


class ProbeTests(unittest.TestCase):
    @staticmethod
    def connection(code, location=None):
        conn = Mock()
        conn.sock.getpeercert.return_value = {"notAfter": "Jan  1 00:00:00 2035 GMT"}
        response = Mock(status=code, reason="test")
        response.read1.return_value = b""
        response.length = 0
        conn.sock.fileno.return_value = -1
        response.getheader.side_effect = lambda key: location if key == "Location" else ""

        def close_early():
            conn.sock = None
            return response

        conn.getresponse.side_effect = close_early
        return conn

    @patch("vigil.checker.http.client.HTTPSConnection")
    def test_connection_close_and_redirect(self, https):
        https.side_effect = [self.connection(302, "https://login.example.com"), self.connection(200)]
        result = checker.check_http({"target": "https://example.com:9443"})
        self.assertTrue(result.ok)
        self.assertEqual(result.info["cert"]["host"], "example.com")
        self.assertEqual(result.info["cert"]["port"], 9443)

    @patch("vigil.checker.http.client.HTTPSConnection")
    def test_certificate_validation_failure_is_attributed(self, https):
        https.return_value.request.side_effect = ssl.SSLCertVerificationError()
        result = checker.check_http({"target": "https://example.com"})
        self.assertFalse(result.ok)
        self.assertEqual(result.info, {"tls_error_host": "example.com"})
        self.assertIn("证书校验失败", result.message)

    @patch("vigil.checker.http.client.HTTPSConnection")
    def test_skip_unverified_connection(self, https):
        https.return_value = self.connection(200)
        result = checker.check_http({"target": "https://example.com", "config": {"ignore_tls": True}})
        self.assertNotIn("cert", result.info)


class ExpiryTests(unittest.TestCase):
    def setUp(self):
        self.db = Storage(":memory:")
        self.notifier = Mock()
        self.scheduler = Scheduler(self.db, self.notifier, threading.Event())
        self.api = Api(self.db, self.scheduler, self.notifier, self_port=8686)
        self.mid = self.db.add_monitor("demo", "http", "https://example.com", {"interval": 60})
        self.m = self.db.get_monitor(self.mid)
        self.scheduler.monitors[self.mid] = self.m
        self.scheduler.runtime[self.mid] = Runtime(next_run=0)
        self.t = now_ms()

    def tearDown(self):
        self.scheduler.stop()
        self.db.close()

    def monitor(self):
        return self.api.overview(None, {}, {})[1]["monitors"][0]

    def apply(self, elapsed, days=None, ok=True, host="example.com"):
        info = {} if days is None else {
            "cert": {"expire_at": self.t + days * DAY, "host": host, "port": 443, "days": days}}
        with patch("vigil.scheduler.now_ms", return_value=self.t + elapsed):
            self.scheduler.apply_result(self.m, checker.CheckResult(
                ok, "up" if ok else "down", 20, "test", info))

    def test_failure_keeps_history_until_verified(self):
        self.apply(0, 12, ok=False)
        self.assertIn("expiry", [call.args[1] for call in self.notifier.send_state.call_args_list])
        self.assertFalse(self.monitor()["cert"]["stale"])
        self.apply(10, ok=False)
        self.assertTrue(self.monitor()["cert"]["stale"])
        self.apply(20, 85)
        self.apply(30, 85)
        cert = self.monitor()["cert"]
        self.assertFalse(cert["stale"])
        self.assertEqual(cert["changed_at"], self.t + 20)
        self.assertEqual(cert["previous_expire_at"], self.t + 12 * DAY)
        self.db.prune_heartbeats(self.t + DAY)
        self.assertAlmostEqual(self.db.expiry_map(self.t + DAY)[self.mid]["days"], 84)
        self.apply(40, 87, host="other.example.com")
        self.assertNotIn("changed_at", self.monitor()["cert"])

    def test_scope_and_cleanup(self):
        self.apply(0, 12)
        self.db.update_monitor(self.mid, active=False)
        self.assertTrue(self.monitor()["cert"]["stale"])
        self.db.update_monitor(self.mid, config={"ignore_tls": True})
        self.assertNotIn("cert", self.monitor())
        self.db.update_monitor(self.mid, target="https://other.example.com")
        self.apply(10, 84)
        self.assertFalse(self.db.expiry_map(self.t))
        self.db.update_monitor(self.mid, type="domain", config={}, target="example.com")
        self.db.observe_expiry(self.db.get_monitor(self.mid), self.t, {
            "domain": {"name": "example.com", "expire_at": self.t + 24 * DAY}})
        self.assertIn("domain", self.monitor())
        self.db.delete_monitor(self.mid)
        self.assertFalse(self.db.expiry_map(self.t))

    def test_target_change_ignores_old_response(self):
        self.apply(0, 55)
        self.db.update_monitor(self.mid, target="https://new.example.com")
        self.scheduler.reload()
        self.apply(10, 2)
        self.assertEqual(self.monitor()["state"], "pending")
        self.assertNotIn("cert", self.monitor())
        self.assertFalse(self.notifier.send_state.called)
