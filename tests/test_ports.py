"""本机 LISTEN 端口解析与权限边界（不真杀进程）。"""
import os
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.ports import (
    _parse_netstat, _parse_ss, invalidate_cache, list_listening_ports, port_snapshot,
)


NETSTAT_SAMPLE = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       1000
  TCP    127.0.0.1:8686         0.0.0.0:0              LISTENING       2000
  TCP    [::]:445               [::]:0                 LISTENING       3000
  TCP    0.0.0.0:8686           0.0.0.0:0              TIME_WAIT       2000
  UDP    0.0.0.0:5353           *:*                                    4000
"""


class PortsParseTest(unittest.TestCase):
    def test_dual_stack_and_udp(self):
        text = NETSTAT_SAMPLE + """
  UDP    0.0.0.0:135       *:*       1000
  UDP    0.0.0.0:135       *:*       1000
  UDP    [fe80::1%6]:53    *:*       5678
  TCP    [::ffff:127.0.0.2]:80     [::]:0  LISTENING  22
  TCP    127.0.0.1:554     127.0.0.1:42 ESTABLISHED 2000
"""
        rows = _parse_netstat(text, include_udp=True)
        self.assertEqual(len({r["key"] for r in rows}), 7)
        self.assertEqual(len(rows), 7)
        self.assertEqual({r["proto"] for r in rows if r["port"] == 135}, {"tcp", "udp"})
        by_addr = {r["addr"]: r for r in rows}
        self.assertEqual(by_addr["fe80::1%6"]["scope"], "specific")
        self.assertEqual(by_addr["::ffff:127.0.0.2"]["scope"], "loopback")
        self.assertEqual(by_addr["::"]["family"], 6)
        self.assertEqual(by_addr["::"]["scope"], "all")

    def test_linux_udp_and_multiple_owners(self):
        text = (
            'udp UNCONN 0 0 [::1]:53 [::]:*\n'
            'tcp LISTEN 0 32 *:80 *:* users:(("nginx",pid=3,fd=7),("nginx",pid=7,fd=7))\n'
            'tcp6 0 0 :::443 :::* LISTEN 122/myapp\n'
            'udp 0 0 127.0.0.1:5353 0.0.0.0:* 12/discovery\n'
        )
        rows = _parse_ss(text, include_udp=True)
        self.assertEqual([r["pid"] for r in rows], [0, 3, 7, 122, 12])
        self.assertEqual(rows[0]["scope"], "loopback")
        self.assertEqual(rows[3]["addr"], "::")
        self.assertEqual(rows[4]["process"], "discovery")

    def test_snapshot_failure_does_not_replace_cache(self):
        self.addCleanup(invalidate_cache)
        with patch("vigil.ports._collect", side_effect=[_parse_netstat(NETSTAT_SAMPLE),
                                                      RuntimeError("offline"), []]) as collect:
            before = port_snapshot(force=True)
            with self.assertRaises(RuntimeError):
                port_snapshot(force=True)
            self.assertEqual(before, port_snapshot())
            self.assertEqual(port_snapshot(force=True)["ports"], [])
            self.assertEqual(port_snapshot()["ports"], [])
            self.assertEqual(collect.call_count, 3)

    def test_invalid_output_does_not_mean_all_ports_closed(self):
        with patch("vigil.ports.sys.platform", "win32"), patch("vigil.ports._run_ex") as run:
            for sample in [(-1, ""), (0, "unexpected error")]:
                run.return_value = sample
                with self.assertRaises(RuntimeError):
                    port_snapshot(force=True)

    @unittest.skipUnless(sys.platform == "win32", "Windows netstat")
    def test_real_loopback_same_port_appears_and_disappears(self):
        self.addCleanup(invalidate_cache)

        def protocols(port):
            return {r["proto"] for r in port_snapshot(force=True)["ports"]
                    if r["addr"] == "127.0.0.1" and r["port"] == port and r["pid"] == os.getpid()}

        with socket.socket() as tcp:
            tcp.bind(("127.0.0.1", 0))
            tcp.listen()
            port = tcp.getsockname()[1]
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
                udp.bind(tcp.getsockname())
                self.assertEqual(protocols(port), {"tcp", "udp"})
            self.assertEqual(protocols(port), {"tcp"})
        self.assertEqual(protocols(port), set())

    def test_parse_netstat_listen_only(self):
        rows = _parse_netstat(NETSTAT_SAMPLE)
        ports = {(r["addr"], r["port"], r["pid"]) for r in rows}
        self.assertIn(("0.0.0.0", 135, 1000), ports)
        self.assertIn(("127.0.0.1", 8686, 2000), ports)
        # TIME_WAIT 不应出现
        self.assertNotIn(None, {r["pid"] for r in rows})
        self.assertTrue(all(r["port"] in (135, 8686, 445) for r in rows))

    def test_parse_ss(self):
        text = (
            'LISTEN 0 128 0.0.0.0:80 users:(("nginx",pid=99,fd=6))\n'
            'LISTEN 0 511 [::]:443 users:(("node",pid=42,fd=18))\n'
        )
        rows = _parse_ss(text)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["port"], 80)
        self.assertEqual(rows[0]["process"], "nginx")

    def test_list_ports_returns_list(self):
        rows = list_listening_ports(force=True)
        self.assertIsInstance(rows, list)
        # 开发机至少应有一些 LISTEN（CI 若无则允许为空列表结构合法）
        for r in rows:
            self.assertIn("port", r)
            self.assertIn("pid", r)
            self.assertIn("key", r)


if __name__ == "__main__":
    unittest.main()
