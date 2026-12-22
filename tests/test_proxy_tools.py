"""网络抓包工具单元测试：规则引擎 / HAR 与代码生成 / 持久化 / 真实 mitmproxy 端到端抓包与 Mock。"""
from __future__ import annotations

import http.server
import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.request

from vigil.storage import Storage
from vigil.tools import proxy_engine, proxy_har, proxy_rules, proxy_sys


def _free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])
    finally:
        s.close()


class ProxyRulesTest(unittest.TestCase):

    def test_match_modes(self):
        self.assertTrue(proxy_rules.match_url("https://api.example.com/v1/user?id=1", "*example.com/v1/*", "wildcard"))
        self.assertFalse(proxy_rules.match_url("https://api.example.com/v2/user", "*example.com/v1/*", "wildcard"))
        self.assertTrue(proxy_rules.match_url("https://api.example.com/v1/user", "v1/user", "contains"))
        self.assertTrue(proxy_rules.match_url("https://a.com/123", r"/\d+$", "regex"))
        self.assertTrue(proxy_rules.match_url("https://a.com/x", "https://a.com/x", "exact"))
        self.assertFalse(proxy_rules.match_url("https://a.com/x?1", "https://a.com/x", "exact"))

    def test_map_remote_wildcard_and_origin(self):
        r1 = proxy_rules.normalize_rule({
            "rule_type": "map_remote",
            "match_mode": "wildcard",
            "pattern": "https://prod.example.com/api/*",
            "config": {"target_url": "http://127.0.0.1:8080/api/*"},
        })
        self.assertEqual(
            proxy_rules.compute_map_remote_url("https://prod.example.com/api/orders?page=2", r1),
            "http://127.0.0.1:8080/api/orders?page=2",
        )
        r2 = proxy_rules.normalize_rule({
            "rule_type": "map_remote",
            "match_mode": "contains",
            "pattern": "prod.example.com",
            "config": {"target_url": "http://127.0.0.1:3000"},
        })
        self.assertEqual(
            proxy_rules.compute_map_remote_url("https://prod.example.com/foo/bar?a=1", r2),
            "http://127.0.0.1:3000/foo/bar?a=1",
        )

    def test_rewrite_headers_query_body(self):
        hs = [("Content-Type", "application/json"), ("X-Old", "1")]
        hs2 = proxy_rules.apply_rewrite_headers(hs, [
            {"op": "remove", "key": "x-old"},
            {"op": "set", "key": "X-Custom", "value": "hello"},
        ])
        self.assertEqual(hs2, [("Content-Type", "application/json"), ("X-Custom", "hello")])

        u2 = proxy_rules.apply_rewrite_query(
            "https://a.com/list?page=1&debug=0",
            [{"op": "set", "key": "debug", "value": "1"}, {"op": "add", "key": "env", "value": "dev"}],
        )
        self.assertIn("debug=1", u2)
        self.assertIn("env=dev", u2)

        body2, changed = proxy_rules.apply_rewrite_body(
            b'{"vip": false}', [{"find": "false", "replace": "true", "regex": False}]
        )
        self.assertTrue(changed)
        self.assertEqual(body2, b'{"vip": true}')

    def test_sysproxy_upstream_parser(self):
        snap = {"enabled": True, "server": "127.0.0.1:7890"}
        self.assertEqual(proxy_sys.parse_upstream_from_sysproxy(snap, own_port=8888), "http://127.0.0.1:7890")
        self.assertEqual(proxy_sys.parse_upstream_from_sysproxy(snap, own_port=7890), "")
        snap2 = {"enabled": True, "server": "http=127.0.0.1:8080;https=127.0.0.1:8081"}
        self.assertEqual(proxy_sys.parse_upstream_from_sysproxy(snap2, own_port=8888), "http://127.0.0.1:8081")

    def test_merge_bypass_capture_lan(self):
        existing = "*.steamchina.com;localhost;127.*;172.16.*;192.168.*;<local>"
        off = proxy_sys._merge_bypass(existing, capture_lan=False)
        self.assertIn("172.16.*", off)
        self.assertIn("192.168.*", off)
        self.assertIn("<local>", off)

        on = proxy_sys._merge_bypass(existing, capture_lan=True)
        self.assertIn("localhost", on)
        self.assertIn("127.*", on)
        self.assertIn("*.steamchina.com", on)
        self.assertNotIn("172.16.*", on)
        self.assertNotIn("192.168.*", on)
        self.assertNotIn("10.*", on)
        self.assertNotIn("<local>", on)

    def test_lan_ip_filters_clash_tun(self):
        self.assertTrue(proxy_sys._is_tun_or_link_local("198.18.0.1"))
        self.assertTrue(proxy_sys._is_tun_or_link_local("198.19.12.3"))
        self.assertTrue(proxy_sys._is_tun_or_link_local("169.254.1.2"))
        self.assertTrue(proxy_sys._is_tun_or_link_local("127.0.0.1"))
        self.assertFalse(proxy_sys._is_tun_or_link_local("172.16.10.73"))
        self.assertFalse(proxy_sys._is_tun_or_link_local("192.168.1.100"))
        ordered = sorted(["172.27.96.1", "172.16.10.73", "192.168.1.5"], key=proxy_sys._lan_ip_priority)
        self.assertEqual(ordered[0], "192.168.1.5")
        self.assertEqual(ordered[-1], "172.27.96.1")

    def test_decrypt_modes_and_host_matching(self):
        from vigil.settings_contract import proxy_view
        self.assertEqual(proxy_view({"https_decrypt": False})["decrypt_mode"], "off")
        self.assertEqual(proxy_view({"decrypt_mode": "allowlist", "allow_hosts": ["api.foo.com"]})["decrypt_mode"], "allowlist")

        with tempfile.TemporaryDirectory() as td:
            svc = proxy_engine.ProxyService(td, storage=None, self_port=55555)
            # 1) all 模式 + ignore_hosts
            svc.update_runtime_options({"decrypt_mode": "all", "ignore_hosts": ["ltyj-ai3d.com", "*.apple.com"]})
            self.assertEqual(svc.should_decrypt_tls("www.baidu.com", 443), (True, "all"))
            self.assertEqual(svc.should_decrypt_tls("ltyj-ai3d.com", 443), (False, "bypass"))
            self.assertEqual(svc.should_decrypt_tls("api.apple.com", 443), (False, "bypass"))
            self.assertEqual(svc.should_decrypt_tls("apple.com", 443), (False, "bypass"))
            self.assertEqual(svc.should_decrypt_tls("127.0.0.1", 55555), (False, "self"))

            # 2) allowlist 模式：仅解密白名单域名，其余原样透传
            svc.update_runtime_options({"decrypt_mode": "allowlist", "allow_hosts": ["*.mycorp.com", "api.demo.cn"]})
            self.assertEqual(svc.should_decrypt_tls("sub.mycorp.com", 443), (True, "allowlist"))
            self.assertEqual(svc.should_decrypt_tls("mycorp.com", 443), (True, "allowlist"))
            self.assertEqual(svc.should_decrypt_tls("api.demo.cn", 443), (True, "allowlist"))
            self.assertEqual(svc.should_decrypt_tls("www.google.com", 443), (False, "not_in_allowlist"))
            self.assertEqual(svc.should_decrypt_tls("ltyj-ai3d.com", 443), (False, "bypass"))

            # 3) off 模式：全部透传
            svc.update_runtime_options({"decrypt_mode": "off"})
            self.assertEqual(svc.should_decrypt_tls("api.demo.cn", 443), (False, "off"))


class ProxyHarAndCodeTest(unittest.TestCase):

    def test_har_roundtrip_and_code_gen(self):
        flow = {
            "id": "f1",
            "seq": 1,
            "started_at": 1700000000000,
            "duration_ms": 42.5,
            "method": "POST",
            "scheme": "https",
            "host": "api.test.local",
            "port": 443,
            "path": "/v1/login?lang=zh",
            "url": "https://api.test.local/v1/login?lang=zh",
            "http_version": "HTTP/1.1",
            "status_code": 200,
            "reason": "OK",
            "content_type": "application/json",
            "mime": "application/json",
            "req_size": 18,
            "res_size": 15,
            "state": "done",
            "error": "",
            "process": {"pid": 123, "name": "chrome.exe", "path": "", "remote": False},
            "tags": [],
            "timings": {"dns": 1, "connect": 5, "tls": 8, "send": 1, "wait": 25, "receive": 2.5, "total": 42.5},
            "request": {
                "headers": [["Content-Type", "application/json"], ["X-Token", "abc"]],
                "query": [["lang", "zh"]],
                "cookies": [],
                "content_type": "application/json",
                "body_text": '{"user": "alice"}',
                "body_base64": "",
            },
            "response": {
                "headers": [["Content-Type", "application/json"]],
                "cookies": [],
                "content_type": "application/json",
                "body_text": '{"ok": true}',
                "body_base64": "",
            },
            "ws_messages": [],
        }
        har = proxy_har.flows_to_har([flow])
        self.assertEqual(har["log"]["version"], "1.2")
        parsed = proxy_har.har_to_flows(har)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["url"], flow["url"])
        self.assertEqual(parsed[0]["status_code"], 200)
        self.assertEqual(parsed[0]["response"]["body_text"], '{"ok": true}')

        for target in ("curl", "curl_ps", "fetch", "axios", "python", "raw"):
            code = proxy_har.generate_code(flow, target=target)
            self.assertIn("api.test.local", code, target)


class ProxyStorageAndEngineTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "vigil.db")
        self.storage = Storage(self.db_path)

    def tearDown(self):
        self.storage.close()
        self.tmp.cleanup()

    def test_storage_rules_and_sessions(self):
        r = self.storage.add_proxy_rule({
            "name": "Mock 测试",
            "rule_type": "map_local",
            "match_mode": "wildcard",
            "pattern": "*/mock-me*",
            "config": {"status_code": 201, "body": '{"mocked":true}'},
        })
        self.assertTrue(r["id"] > 0)
        self.assertEqual(len(self.storage.list_proxy_rules()), 1)
        toggled = self.storage.toggle_proxy_rule(r["id"], False)
        self.assertFalse(toggled["enabled"])

        sess = self.storage.save_proxy_session("会话1", "备注", 2, '{"log":{"entries":[]}}')
        self.assertEqual(len(self.storage.list_proxy_sessions()), 1)
        self.assertTrue(self.storage.delete_proxy_session(sess["id"]))
        self.assertTrue(self.storage.delete_proxy_rule(r["id"]))

    @unittest.skipUnless(proxy_engine.mitmproxy_available(), "mitmproxy 未安装")
    def test_end_to_end_capture_mock_and_rewrite(self):
        # 起一个本地测试 HTTP 目标服
        class _EchoHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"path": self.path, "injected": self.headers.get("X-Injected", "")}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, fmt, *args):
                pass

        target_port = _free_port()
        target_srv = http.server.ThreadingHTTPServer(("127.0.0.1", target_port), _EchoHandler)
        t_srv = threading.Thread(target=target_srv.serve_forever, daemon=True)
        t_srv.start()

        # 写入一条 Mock 规则与一条 Rewrite 规则
        self.storage.add_proxy_rule({
            "name": "Mock /hello",
            "rule_type": "map_local",
            "enabled": True,
            "match_mode": "contains",
            "pattern": "/mock-hello",
            "config": {"status_code": 202, "body": '{"from":"local_mock"}'},
        })
        self.storage.add_proxy_rule({
            "name": "Rewrite /echo",
            "rule_type": "rewrite",
            "enabled": True,
            "match_mode": "contains",
            "pattern": "/echo-test",
            "config": {
                "inject_cors": True,
                "req_headers": [{"op": "set", "key": "X-Injected", "value": "daymark"}],
            },
        })

        proxy_port = _free_port()
        svc = proxy_engine.ProxyService(self.tmp.name, storage=self.storage)
        try:
            svc.start({
                "listen_host": "127.0.0.1",
                "port": proxy_port,
                "https_decrypt": False,
                "auto_sysproxy": False,
                "upstream_mode": "direct",
            })
            # 1) 测试通过发包器经代理发出真实请求 + Rewrite（连 127.0.0.1 本地联调也走代理）
            res1 = svc.send_request("GET", f"http://127.0.0.1:{target_port}/echo-test", via_proxy=True)
            self.assertTrue(res1["ok"], res1.get("error"))
            self.assertEqual(res1["status_code"], 200)
            hdrs1 = {k.lower(): v for k, v in res1["headers"]}
            self.assertEqual(hdrs1.get("access-control-allow-origin"), "*")
            data = json.loads(res1["body_text"])
            self.assertEqual(data["injected"], "daymark")

            # 2) 测试本地 Mock（不触达上游）
            res2 = svc.send_request("GET", f"http://127.0.0.1:{target_port}/mock-hello", via_proxy=True)
            self.assertTrue(res2["ok"], res2.get("error"))
            self.assertEqual(res2["status_code"], 202)
            data2 = json.loads(res2["body_text"])
            self.assertEqual(data2["from"], "local_mock")

            # 3) 验证 Flow 列表与详情已捕获
            time.sleep(0.2)
            listing = svc.list_flows(since_rev=0)
            self.assertGreaterEqual(listing["total"], 2)
            urls = [it["url"] for it in listing["items"]]
            self.assertTrue(any("/echo-test" in u for u in urls))
            self.assertTrue(any("/mock-hello" in u for u in urls))
            mock_item = next(it for it in listing["items"] if "/mock-hello" in it["url"])
            self.assertIn("mock", mock_item["tags"])
            detail = svc.get_flow(mock_item["id"])
            self.assertEqual(detail["response"]["body_text"], '{"from":"local_mock"}')
        finally:
            svc.stop()
            target_srv.shutdown()
            target_srv.server_close()


if __name__ == "__main__":
    unittest.main()
