"""进程管理：解析与分页列表结构（不杀真实进程）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.process_mgr import _parse_netstat_all, list_processes


NETSTAT_SAMPLE = """
  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:8686           0.0.0.0:0              LISTENING       1000
  TCP    127.0.0.1:52344        127.0.0.1:8686         ESTABLISHED     2000
  TCP    192.168.1.5:443        110.242.68.3:54432     CLOSE_WAIT      3000
  UDP    0.0.0.0:5353           *:*                                    4000
"""


class ProcessMgrParseTest(unittest.TestCase):
    def test_parse_netstat_all(self):
        rows = _parse_netstat_all(NETSTAT_SAMPLE)
        states = {(r["pid"], r["state"], r["port"]) for r in rows}
        self.assertIn((1000, "LISTENING", 8686), states)
        self.assertIn((2000, "ESTABLISHED", 52344), states)
        self.assertIn((3000, "CLOSE_WAIT", 443), states)
        self.assertTrue(all(r["pid"] != 4000 for r in rows))

    def test_list_processes_pagination(self):
        # limit 单位是主进程（根块），子进程随父带上，总行数可大于 limit
        page = list_processes(force=True, limit=5)
        self.assertIn("rows", page)
        self.assertIn("summary", page)
        roots = [r for r in page["rows"] if r.get("depth") == 0]
        self.assertLessEqual(len(roots), 5)
        self.assertLessEqual(page["offset"], 5)
        if page["rows"]:
            r = page["rows"][0]
            for k in ("pid", "name", "mem_mb", "cpu_pct", "listen_ports", "gui", "conns"):
                self.assertIn(k, r)
            self.assertNotIn("path", r)
        s = page["summary"]
        self.assertEqual(s["count"], page["total"])
        self.assertGreaterEqual(s.get("roots", 0), len(roots))
        self.assertGreaterEqual(s["mem_mb"], 0)

    def test_cache_second_call_fast(self):
        list_processes(force=True, limit=5)
        import time
        t0 = time.time()
        list_processes(force=False, limit=5)
        self.assertLess(time.time() - t0, 0.15)


if __name__ == "__main__":
    unittest.main()
