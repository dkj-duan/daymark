"""checker 模块单元测试：HTTP / TCP / Ping 三种检查器。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_http import Fixture
from vigil import checker


def mon(mtype, target, **cfg):
    return {"id": 1, "name": "t", "type": mtype, "target": target,
            "config": cfg, "notify": False, "active": True}


class HttpCheckerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = Fixture()
        cls.fx.start()

    @classmethod
    def tearDownClass(cls):
        cls.fx.stop()

    def _http(self, path, **cfg):
        return checker.check(mon("http", self.fx.url(path), **cfg))

    def test_ok(self):
        r = self._http("/ok")
        self.assertTrue(r.ok)
        self.assertEqual(r.status, "up")
        self.assertGreater(r.latency_ms, 0)
        self.assertIn("200", r.message)

    def test_expected_status_mismatch(self):
        r = self._http("/ok", expected="600-601")
        self.assertFalse(r.ok)
        self.assertIn("HTTP 200", r.message)

    def test_server_error(self):
        r = self._http("/fail")
        self.assertFalse(r.ok)
        self.assertIn("500", r.message)

    def test_keyword_hit(self):
        r = self._http("/kw", keyword="expected-keyword")
        self.assertTrue(r.ok)

    def test_keyword_miss(self):
        r = self._http("/ok", keyword="no-such-word")
        self.assertFalse(r.ok)
        self.assertIn("关键词", r.message)

    def test_keyword_invert(self):
        self.assertFalse(self._http("/ok", keyword="hello", invert_keyword=True).ok)
        self.assertTrue(self._http("/ok", keyword="absent", invert_keyword=True).ok)

    def test_degraded(self):
        r = self._http("/slow", degraded_ms=100, timeout=5)
        self.assertTrue(r.ok)
        self.assertEqual(r.status, "degraded")

    def test_redirect_follow(self):
        self.assertTrue(self._http("/redirect", follow_redirects=True).ok)
        r = self._http("/redirect", follow_redirects=False)
        self.assertFalse(r.ok)
        self.assertIn("302", r.message)

    def test_redirect_loop_terminates(self):
        r = self._http("/loop", follow_redirects=True)
        self.assertFalse(r.ok)  # 有界跳数，不死循环

    def test_connection_refused(self):
        r = checker.check(mon("http", "http://127.0.0.1:1/"))
        self.assertFalse(r.ok)

    def test_timeout(self):
        r = self._http("/hang", timeout=1)
        self.assertFalse(r.ok)
        self.assertIn("超时", r.message)

    def test_parse_headers(self):
        self.assertEqual(checker.parse_headers("A: 1\nB : 2"), {"A": "1", "B": "2"})
        self.assertEqual(checker.parse_headers({"X": "y"}), {"X": "y"})
        self.assertEqual(checker.parse_headers(None), {})

    def test_parse_expected(self):
        self.assertEqual(checker._parse_expected("200-299,301"), [(200, 299), (301, 301)])
        self.assertEqual(checker._parse_expected("any"), [(100, 599)])


class TcpCheckerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = Fixture()
        cls.fx.start()

    @classmethod
    def tearDownClass(cls):
        cls.fx.stop()

    def test_tcp_ok(self):
        r = checker.check(mon("tcp", f"127.0.0.1:{self.fx.port}"))
        self.assertTrue(r.ok)
        self.assertEqual(r.status, "up")

    def test_tcp_refused(self):
        r = checker.check(mon("tcp", "127.0.0.1:1", timeout=3))
        self.assertFalse(r.ok)

    def test_tcp_bad_target(self):
        r = checker.check(mon("tcp", "no-port-here"))
        self.assertFalse(r.ok)
        self.assertIn("主机:端口", r.message)

    def test_split_host_port(self):
        self.assertEqual(checker.split_host_port("db:5432"), ("db", 5432))
        self.assertEqual(checker.split_host_port("[::1]:80"), ("::1", 80))
        with self.assertRaises(ValueError):
            checker.split_host_port("nope")


class PingCheckerTest(unittest.TestCase):
    def test_ping_loopback(self):
        r = checker.check(mon("ping", "127.0.0.1", timeout=3))
        self.assertTrue(r.ok, msg=f"ping 127.0.0.1 应该通：{r.message}")

    def test_ping_unresolvable(self):
        # .invalid 是保留域；个别网络环境/劫持 DNS 会异常解析，此时跳过而非误报
        r = checker.check(mon("ping", "no-such-host.invalid", timeout=3))
        if r.ok:
            self.skipTest("当前 DNS 可解析 .invalid，无法做不可达断言")
        self.assertFalse(r.ok)


if __name__ == "__main__":
    unittest.main()
