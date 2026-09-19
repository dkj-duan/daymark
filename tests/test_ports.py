"""本机 LISTEN 端口解析与权限边界（不真杀进程）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.ports import _parse_netstat, _parse_ss, list_listening_ports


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
