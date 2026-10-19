"""checker 模块单元测试：HTTP / TCP / Ping / 域名 WHOIS 检查器。"""
import datetime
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


class DomainParseTest(unittest.TestCase):
    """WHOIS 解析全是纯函数，不联网——各注册局的格式靠固定样本守住。"""

    def test_normalize_domain(self):
        self.assertEqual(checker.normalize_domain("https://www.Example.com:443/a?b=1"), "example.com")
        self.assertEqual(checker.normalize_domain("  example.com.  "), "example.com")
        self.assertEqual(checker.normalize_domain("example.com:8080"), "example.com")
        self.assertEqual(checker.normalize_domain("1.1.1.1"), "")   # IP 不走域名到期
        self.assertEqual(checker.normalize_domain("不是域名"), "")
        self.assertEqual(checker.normalize_domain(""), "")

    def test_parse_when_formats(self):
        for raw in ("2027-03-08T19:12:48Z", "2027-03-08", "08-Mar-2027",
                    "2027.03.08", "20270308", "2027-03-08 19:12:48"):
            ts = checker.parse_when(raw)
            self.assertIsNotNone(ts, msg=raw)
            self.assertEqual(datetime.datetime.fromtimestamp(ts / 1000).year, 2027, msg=raw)
        self.assertIsNone(checker.parse_when("不是日期"))

    def test_expire_field_names(self):
        """各注册局的到期字段名都要认：Verisign / CNNIC / 部分注册商。"""
        samples = [
            "Registry Expiry Date: 2027-03-08T19:12:48Z",
            "Expiration Time: 2027-03-21 22:42:05",
            "Registrar Registration Expiration Date: 2027-01-02",
            "expiry date: 2027-05-06",
        ]
        for line in samples:
            hit = checker._WHOIS_EXPIRE_RE.search(line)
            self.assertIsNotNone(hit, msg=line)
            self.assertIsNotNone(checker.parse_when(hit.group(1)), msg=line)

    def test_expire_not_confused_by_notice(self):
        """注册局的免责声明里也出现 expiration date，不能被当成字段值。"""
        text = ("NOTICE: The expiration date displayed in this record is the date the\n"
                "Registry Expiry Date: 2027-07-26T04:00:00Z\n")
        hit = checker._WHOIS_EXPIRE_RE.search(text)
        self.assertEqual(hit.group(1), "2027-07-26T04:00:00Z")

    def test_no_match_and_rate_limit(self):
        self.assertTrue(checker._WHOIS_NOMATCH_RE.search('No match for "NOPE.COM".'))
        self.assertTrue(checker._WHOIS_RATE_RE.search("WHOIS LIMIT EXCEEDED"))


if __name__ == "__main__":
    unittest.main()
