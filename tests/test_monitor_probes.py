"""本地回环服务贯通监控 API、探测器、调度和故障生命周期。"""
import gzip
import os
import shutil
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from tests.fixture_http import FixtureHandler, QuietServer
from vigil import checker
from vigil.api import Api, ApiError
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class Handler(FixtureHandler):
    def do_GET(self):
        if self.path == "/health":
            return self._send(200, self.server.payload)
        if self.path == "/redirect":
            return self._redirect(self.server.destination)
        if self.path == "/capture":
            self.server.headers_received = self.headers
            return self._send(200, "ok")
        if self.path == "/drip":
            self.send_response(200)
            self.send_header("Content-Length", "25")
            self.end_headers()
            for _ in range(25):
                self.wfile.write(b"x")
                time.sleep(.1)
            return
        if self.path == "/gzip":
            data = gzip.compress(self.server.payload.encode())
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Encoding", "gzip")
            self.end_headers()
            self.wfile.write(data)
            return
        super().do_GET()


def local_server(test, context=None):
    server = QuietServer(("127.0.0.1", 0), Handler)
    if context:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    server.payload = '{"db":[{"ready":true}]}'
    server.url = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, args=(.05,), daemon=True).start()
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    return server


class ProbeTests(unittest.TestCase):
    def setUp(self):
        self.server = local_server(self)
        self.db = Storage(":memory:")
        self.notifier = Mock()
        self.scheduler = Scheduler(self.db, self.notifier, threading.Event(), max_workers=1)
        self.api = Api(self.db, self.scheduler, self.notifier, self_port=8686)
        self.payload = {"type": "http", "target": self.server.url + "/health",
                        "config": {"interval": 60, "retries": 2, "retry_interval": 5,
                                   "json_check": True, "json_path": "db.0.ready", "json_expected": "true"}}

    def tearDown(self):
        self.scheduler.stop_event.set()
        self.scheduler.stop()
        self.db.close()

    def post(self, path, body=None):
        return self.api.handle("POST", "/api/" + path, {}, body or {})[1]

    def wait_idle(self):
        deadline = time.monotonic() + 3
        while self.scheduler._inflight and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertFalse(self.scheduler._inflight)

    def create(self):
        self.mid = self.post("monitors", self.payload)["monitor"]["id"]
        self.path = f"monitors/{self.mid}"

    def probe(self):
        self.assertTrue(self.post(self.path + "/check")["started"])
        self.wait_idle()
        return self.api.overview(None, {}, {})[1]["monitors"][0]

    def test_json_dry_run_does_not_store_or_leak_response(self):
        self.assertTrue(self.post("test", self.payload)["ok"])
        for body in ['{"db":[{"ready":1}]}', '{"db":[{"ready":"private-response"}]}',
                     '{"db":[]}', 'private-response', '{"db":[{"ready":false}]}']:
            self.server.payload = body
            result = self.post("test", self.payload)
            self.assertFalse(result["ok"])
            self.assertNotIn("private-response", str(result))
        self.assertEqual(self.db.list_monitors(), [])
        self.notifier.send_state.assert_not_called()

    def test_gzip_and_oversize(self):
        self.payload["target"] = self.server.url + "/gzip"
        self.assertTrue(self.post("test", self.payload)["ok"])
        self.server.payload = " " * (checker.MAX_BODY_BYTES + 1) + self.server.payload
        self.assertIn("2 MB", self.post("test", self.payload)["message"])

    def test_total_timeout_even_if_body_keeps_arriving(self):
        result = checker.check_http({"target": self.server.url + "/drip", "config": {"timeout": .5}})
        self.assertFalse(result.ok)
        self.assertIn("超时", result.message)
        self.assertLess(result.latency_ms, 2000)

    def test_redirect_drops_private_headers(self):
        other = local_server(self)
        self.server.destination = other.url + "/capture"
        result = checker.check_http({"target": self.server.url + "/redirect",
                                    "config": {"headers": {"Cookie": "x", "Authorization": "x", "X-Key": "x"}}})
        self.assertTrue(result.ok)
        for header in ["Authorization", "Cookie", "X-Key"]:
            self.assertNotIn(header, other.headers_received)

    def test_bad_rules_rejected_before_save_and_dry_run(self):
        for kind, target, config in [
            ("tcp", "db:0", {}), ("tcp", "db:65536", {}), ("tcp", ":443", {}),
            ("tcp", "::1:80", {}), ("ping", "-t", {}), ("ping", "https://demo", {}),
            ("http", "https://", {}), ("http", "http://x:0", {}), ("http", "ftp://example.com", {}),
            ("http", "http://x", {"method": "HEAD", "json_check": True}),
            ("http", "http://x", {"expected": "200,garbage"}),
            ("http", "http://x", {"expected": "299-200"}),
            ("http", "http://x", {"json_path": "db..status", "json_expected": "true"}),
            ("http", "http://x", {"json_path": "db.ready", "json_expected": "yes"}),
        ]:
            for path in ("test", "monitors"):
                with self.subTest(target=target, config=config, path=path), self.assertRaises(ApiError):
                    self.post(path, {"type": kind, "target": target, "config": config})
        self.assertFalse(self.db.list_monitors())

    def test_real_http_incident_and_recovery_once_across_pause(self):
        self.create()
        self.assertEqual(self.probe()["state"], "up")
        self.server.payload = '{"db":[{"ready":false}]}'
        pending = self.probe()
        self.assertEqual(pending["state"], "retrying")
        self.assertLessEqual(pending["next_check"] - pending["last_check"], 5100)
        self.assertEqual(self.probe()["state"], "down")
        self.post(self.path + "/pause")
        self.assertEqual(self.probe()["state"], "paused")
        self.post(self.path + "/resume")
        self.assertEqual(self.probe()["state"], "down")
        self.server.payload = '{"db":[{"ready":true}]}'
        self.assertEqual(self.probe()["state"], "up")
        self.assertEqual(len(self.db.incidents(self.mid)), 1)
        self.assertIsNotNone(self.db.incidents(self.mid)[0]["end_time"])
        self.assertEqual([c.args[1] for c in self.notifier.send_state.call_args_list], ["down", "up"])

    def test_port_connect_vs_tls(self):
        self.payload = {"type": "tcp", "target": f"127.0.0.1:{self.server.server_port}",
                        "config": {"timeout": 1, "retries": 1}}
        self.create()
        self.assertEqual(self.probe()["state"], "up")
        self.payload["config"]["tls"] = True
        self.api.handle("PUT", "/api/" + self.path, {}, self.payload)
        result = self.probe()
        self.assertEqual(result["state"], "down")
        self.assertIn("TLS", result["message"])

    @unittest.skipUnless(shutil.which("openssl"), "本机没有 OpenSSL 测试命令")
    def test_verified_tls_port_and_rejected_untrusted(self):
        with tempfile.TemporaryDirectory() as folder:
            cert, key = (os.path.join(folder, file) for file in ["cert.pem", "key.pem"])
            subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                            "-keyout", key, "-out", cert, "-days", "2", "-subj", "/CN=localhost",
                            "-addext", "subjectAltName=IP:127.0.0.1"], check=True, capture_output=True)
            server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server_ctx.load_cert_chain(cert, key)
            secure = local_server(self, server_ctx)
            self.payload = {"type": "tcp", "target": f"127.0.0.1:{secure.server_port}",
                            "config": {"tls": True, "timeout": 2, "retries": 1}}
            self.create()
            self.assertEqual(self.probe()["tls_error_host"], "127.0.0.1")
            trusted = ssl.create_default_context(cafile=cert)
            with patch("vigil.checker.ssl.create_default_context", return_value=trusted):
                result = self.probe()
            self.assertEqual(result["state"], "up", result["message"])
            self.assertEqual(result["cert"]["port"], secure.server_port)
            self.assertFalse(result["cert"]["stale"])
            self.assertIn("expiry", [c.args[1] for c in self.notifier.send_state.call_args_list])

    def test_pause_during_inflight_discards_old_response(self):
        self.create()
        entered, release = threading.Event(), threading.Event()

        def slow(_):
            entered.set()
            release.wait(3)
            return checker.CheckResult(False, "down", 20, "old")

        with patch("vigil.checker.check", side_effect=slow):
            try:
                self.assertTrue(self.scheduler.force_check(self.mid))
                self.assertTrue(entered.wait(2))
                self.assertFalse(self.scheduler.force_check(self.mid))
                self.post(self.path + "/pause")
                self.post(self.path + "/resume")
            finally:
                release.set()
            self.wait_idle()
        self.assertFalse(self.db.recent_beats(self.mid))
        self.assertEqual(self.probe()["state"], "up")

    def test_background_worker_does_not_block_probes_and_stale_is_not_up(self):
        self.create()
        release = threading.Event()
        busy = self.scheduler._pool.submit(release.wait, 4)
        try:
            self.assertEqual(self.probe()["state"], "up")
            self.assertFalse(busy.done())
            with patch("vigil.scheduler.time.time", return_value=time.time() + 120):
                self.assertEqual(self.scheduler.get_state(self.mid)["state"], "stale")
        finally:
            release.set()
            busy.result(2)

    def test_scheduled_retry_and_slow_notifier(self):
        self.create()
        self.server.payload = '{"db":[{"ready":false}]}'
        alert, release, recovery = threading.Event(), threading.Event(), threading.Event()

        def send(mon, event, message, duration):
            if event == "down":
                alert.set()
                release.wait(5)
            elif event == "up":
                recovery.set()

        self.notifier.send_state.side_effect = send
        self.scheduler._last_cal_warm = time.time()
        with patch.object(self.scheduler, "_start_memory"):
            self.scheduler.start()
        try:
            # 正常周期 60 秒，5 秒后自动复查。慢通知不应占住唯一的探测线程。
            self.assertTrue(alert.wait(10))
            self.wait_idle()
            self.assertEqual(len(self.db.recent_beats(self.mid)), 2)
            self.server.payload = '{"db":[{"ready":true}]}'
            self.assertEqual(self.probe()["state"], "up")
            self.assertFalse(recovery.is_set())
            release.set()
            self.assertTrue(recovery.wait(2))
        finally:
            release.set()
            self.scheduler.stop_event.set()
            self.scheduler._thread.join(2)

    def test_whois_throttling_does_not_resolve_incident(self):
        self.payload = {"type": "domain", "target": "example.com", "config": {"retries": 1}}
        self.create()
        mon = self.db.get_monitor(self.mid)
        self.scheduler.apply_result(mon, checker.CheckResult(False, "down", 1, "expired"))
        self.scheduler.apply_result(mon, checker.CheckResult(True, "degraded", 1, "throttled"))
        self.assertIn(self.mid, self.db.open_incident_map())
        self.assertEqual(self.scheduler.get_state(self.mid)["state"], "down")
