"""IP 工具：DNS TXT 报文解析 / 双源公网比对 / 延迟打桩 / 路由契约。

网络全部打桩（socket / 领域函数），不打真网。
"""
import os
import struct
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import ip_tools
from vigil.api import Api
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


def _txt_response(ip: str) -> bytes:
    """构造 o-o.myaddr.l.google.com 的 TXT 响应（指针压缩 question name）。"""
    qname = b"".join(bytes([len(p)]) + p.encode()
                     for p in ip_tools._DNS_TXT_NAME.split(".")) + b"\x00"
    question = qname + struct.pack(">HH", 16, 1)
    txt = f"text = \"{ip}\"".encode()
    rdata = bytes([len(txt)]) + txt
    answer = b"\xc0\x0c" + struct.pack(">HHIH", 16, 1, 60, len(rdata)) + rdata
    return struct.pack(">HHHHHH", 0x1234, 0x8180, 1, 1, 0, 0) + question + answer


class _FakeSock:
    resp = b""

    def __init__(self, *a, **k):
        pass

    def settimeout(self, t):
        pass

    def sendto(self, *a):
        pass

    def recvfrom(self, n):
        return self.resp, ("1.1.1.1", 53)

    def close(self):
        pass


class DnsTxtTest(unittest.TestCase):
    def test_read_name_pointer(self):
        # 12 起：\x03abc\x03def\x00 占 9 字节（结束于 21），随后两字节指针
        buf = b"\x00" * 12 + b"\x03abc\x03def\x00" + b"\xc0\x0c"
        name, off = ip_tools._read_name(buf, 12)
        self.assertEqual(name, "abc.def")
        self.assertEqual(off, 21)
        # 指针：从 21 处读到 0xC00C → 跳回 12，消费 2 字节
        name2, off2 = ip_tools._read_name(buf, 21)
        self.assertEqual(name2, "abc.def")
        self.assertEqual(off2, 23)

    def test_dns_txt_parses_ip(self):
        _FakeSock.resp = _txt_response("203.0.113.7")
        with mock.patch.object(ip_tools.socket, "socket", _FakeSock):
            txt = ip_tools._dns_txt("1.1.1.1", ip_tools._DNS_TXT_NAME)
        self.assertIn("203.0.113.7", txt)
        m = ip_tools._IPV4_RE.search(txt)
        self.assertEqual(m.group(0), "203.0.113.7")

    def test_dns_txt_empty_on_timeout(self):
        class _Boom(_FakeSock):
            def recvfrom(self, n):
                raise TimeoutError("t")

        with mock.patch.object(ip_tools.socket, "socket", _Boom):
            self.assertEqual(ip_tools._dns_txt("8.8.8.8", "x"), "")


class PublicInfoTest(unittest.TestCase):
    DOM = {"ip": "39.151.124.249", "place": "中国 河南 郑州  移动"}
    FOR = {"ip": "103.151.172.34", "country": "Hong Kong", "region": "Hong Kong",
           "city": "Hong Kong", "lat": 22.28, "lon": 114.17,
           "isp": "IKUUU NETWORK LTD", "org": "", "asn": 134972}
    FOR_SAME = dict(FOR, ip="39.151.124.249")

    def test_dual_when_two_exits_differ(self):
        with mock.patch.object(ip_tools, "_from_domestic", return_value=dict(self.DOM)), \
                mock.patch.object(ip_tools, "_from_foreign", return_value=dict(self.FOR)):
            out = ip_tools.public_info()
        self.assertTrue(out["success"])
        self.assertTrue(out["dual"])
        self.assertEqual(out["domestic"]["ip"], "39.151.124.249")
        self.assertEqual(out["foreign"]["ip"], "103.151.172.34")

    def test_single_when_same_exit(self):
        with mock.patch.object(ip_tools, "_from_domestic", return_value=dict(self.DOM)), \
                mock.patch.object(ip_tools, "_from_foreign",
                                  return_value=dict(self.FOR_SAME)):
            out = ip_tools.public_info()
        self.assertTrue(out["success"])
        self.assertFalse(out["dual"])

    def test_domestic_fail_still_ok(self):
        with mock.patch.object(ip_tools, "_from_domestic",
                               side_effect=OSError("net")), \
                mock.patch.object(ip_tools, "_from_foreign", return_value=dict(self.FOR)):
            out = ip_tools.public_info()
        self.assertTrue(out["success"])
        self.assertIsNone(out["domestic"])
        self.assertFalse(out["dual"])
        self.assertEqual(out["foreign"]["ip"], "103.151.172.34")

    def test_foreign_fail_still_ok(self):
        # 回归：国外源 result 曾没包 try，单源超时会冲出去把整页打成 502
        with mock.patch.object(ip_tools, "_from_domestic",
                               return_value=dict(self.DOM)), \
                mock.patch.object(ip_tools, "_from_foreign",
                                  side_effect=TimeoutError("t")):
            out = ip_tools.public_info()
        self.assertTrue(out["success"])
        self.assertIsNone(out["foreign"])
        self.assertEqual(out["domestic"]["ip"], self.DOM["ip"])

    def test_hanging_source_cut_by_budget(self):
        def _hang(*a, **k):
            time.sleep(2)
            return None
        with mock.patch.object(ip_tools, "_from_domestic", side_effect=_hang), \
                mock.patch.object(ip_tools, "_from_foreign", side_effect=_hang), \
                mock.patch.object(ip_tools, "_PUB_SRC_BUDGET", 0.2):
            t0 = time.time()
            out = ip_tools.public_info()
        self.assertLess(time.time() - t0, 1.0)     # 到点返回，不 join 残留线程
        self.assertFalse(out["success"])

    def test_both_fail_returns_error_shape(self):
        with mock.patch.object(ip_tools, "_from_domestic",
                               side_effect=OSError("net")), \
                mock.patch.object(ip_tools, "_from_foreign", return_value=None):
            out = ip_tools.public_info()
        self.assertFalse(out["success"])
        self.assertIn("失败", out["error"])


class InfoReportTest(unittest.TestCase):
    """info_report 的降级与封顶：任一源挂掉/挂起都不拖垮整页。"""

    def test_degrades_per_block_when_sources_fail(self):
        with mock.patch.object(ip_tools, "_from_domestic",
                               side_effect=OSError("net")), \
                mock.patch.object(ip_tools, "_from_foreign",
                                  side_effect=TimeoutError("t")), \
                mock.patch.object(ip_tools, "dns_out", side_effect=OSError("udp")):
            out = ip_tools.info_report()
        self.assertTrue(out["ok"])                  # 200 形状，不整体抛
        self.assertFalse(out["public"]["success"])
        self.assertIn("失败", out["public"]["error"])
        self.assertEqual(out["dns"], [])
        self.assertIsInstance(out["local"], list)   # 内网块是本地探测，不受牵连

    def test_hanging_sources_do_not_block_report(self):
        # 模拟境外源 getaddrinfo 被黑洞挂死：整屏按 INFO_BUDGET_S 到点返回
        def _hang(*a, **k):
            time.sleep(3)
            return None
        with mock.patch.object(ip_tools, "_from_domestic", side_effect=_hang), \
                mock.patch.object(ip_tools, "_from_foreign", side_effect=_hang), \
                mock.patch.object(ip_tools, "dns_out", side_effect=_hang), \
                mock.patch.object(ip_tools, "INFO_BUDGET_S", 0.3):
            t0 = time.time()
            out = ip_tools.info_report()
        self.assertLess(time.time() - t0, 1.5)      # 绝不能拖到 20s+
        self.assertTrue(out["ok"])
        self.assertFalse(out["public"]["success"])  # 超时占位文案
        self.assertEqual(out["dns"], [])


class RaceSourcesTest(unittest.TestCase):
    """双源竞速：慢源不拖累、快源先用、偏好源 grace 内到则升级。"""

    RICH = {"ip": "1.2.3.4", "place": "中国 河南 郑州  移动"}
    BARE = {"ip": "5.6.7.8", "place": ""}

    def test_fast_fallback_used_immediately(self):
        # 慢主源（实测 16s 的那种）绝不拖累 0.1s 就回的备源
        def _slow():
            time.sleep(2)
            return dict(self.RICH)
        with mock.patch.object(ip_tools, "_dom_ipip", side_effect=_slow), \
                mock.patch.object(ip_tools, "_dom_3322",
                                  return_value=dict(self.BARE)):
            t0 = time.time()
            out = ip_tools._from_domestic()
        self.assertEqual(out["ip"], "5.6.7.8")
        self.assertLess(time.time() - t0, 1.8)       # 只等 grace 补胜窗口

    def test_preferred_wins_within_grace(self):
        # 带归属的偏好源在 grace 内到 → 升级用它
        def _slow_rich():
            time.sleep(0.3)
            return dict(self.RICH)
        with mock.patch.object(ip_tools, "_dom_ipip", side_effect=_slow_rich), \
                mock.patch.object(ip_tools, "_dom_3322",
                                  return_value=dict(self.BARE)):
            out = ip_tools._from_domestic()
        self.assertEqual(out["ip"], "1.2.3.4")

    def test_all_fail_raises(self):
        with mock.patch.object(ip_tools, "_dom_ipip", side_effect=OSError("a")), \
                mock.patch.object(ip_tools, "_dom_3322", side_effect=OSError("b")):
            with self.assertRaises(Exception):
                ip_tools._from_domestic()


class _FakeResp:
    def __init__(self, body=b""):
        self._b = body

    def read(self, n=-1):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class ProxyPathTest(unittest.TestCase):
    """探测路径语义：国内出口绕过系统代理直连，国外出口显式走系统代理。
    （回归：urllib 读注册表代理，走分流代理慢链路时 myip 16s / ipwho 24s 失败）"""

    def test_default_fetch_bypasses_system_proxy(self):
        opener = mock.Mock()
        opener.open.return_value = _FakeResp(b"ok")
        with mock.patch.object(ip_tools, "_DIRECT_OPENER", opener), \
                mock.patch.object(ip_tools.urllib.request, "urlopen",
                                  side_effect=AssertionError("不该走系统代理")):
            self.assertEqual(ip_tools._fetch_text("https://x/"), "ok")
        opener.open.assert_called_once()

    def test_domestic_direct_foreign_via_proxy(self):
        captured = []

        def _ft(url, timeout=6.0, via_proxy=False):
            captured.append((url, via_proxy))
            return "当前 IP：1.2.3.4  来自于：中国 河南 郑州  移动"

        with mock.patch.object(ip_tools, "_fetch_text", side_effect=_ft):
            ip_tools._dom_ipip()
        self.assertFalse(captured[0][1])            # 国内＝直连

        captured.clear()

        def _fj(url, timeout=6.0, via_proxy=False):
            captured.append((url, via_proxy))
            return {"status": "success", "query": "1.2.3.4", "as": "AS1 X"}

        with mock.patch.object(ip_tools, "_fetch_json", side_effect=_fj):
            ip_tools._from_ipapi()
        self.assertTrue(captured[0][1])             # 国外＝走系统代理


class LatencyTest(unittest.TestCase):
    def test_probe_latency_maps_targets(self):
        fake = iter([12, None, 88, None, 30, 45, None, 999])
        with mock.patch.object(ip_tools, "_tcp_latency",
                               side_effect=lambda h: next(fake)):
            out = ip_tools.probe_latency()
        self.assertEqual(len(out), len(ip_tools.LATENCY_TARGETS))
        self.assertEqual(out[0]["ms"], 12)
        self.assertIsNone(out[1]["ms"])
        self.assertEqual(out[0]["cat"], "境内")
        self.assertEqual(out[2]["host"], "github.com")


class IpApiTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   threading.Event())
        self.api = Api(self.storage, self.scheduler, Notifier(self.storage),
                       self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def test_routes_contract(self):
        fake_info = {"ok": True, "local": [{"ip": "192.168.1.2", "via": "主网卡"}],
                     "public": {"success": True, "ip": "1.2.3.4"},
                     "dns": [{"server": "1.1.1.1", "label": "Cloudflare DNS", "ip": "9.9.9.9"}],
                     "elapsed_ms": 10}
        with mock.patch("vigil.ip_tools.info_report", return_value=fake_info):
            status, data = self.api.handle("GET", "/api/ip/info", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["public"]["ip"], "1.2.3.4")
        with mock.patch("vigil.ip_tools.probe_latency",
                        return_value=[{"name": "百度", "cat": "境内",
                                       "host": "www.baidu.com", "ms": 30}]):
            status, data = self.api.handle("GET", "/api/ip/latency", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["targets"][0]["ms"], 30)


if __name__ == "__main__":
    unittest.main()
