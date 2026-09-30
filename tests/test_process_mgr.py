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


class KillResultTest(unittest.TestCase):
    """杀进程成败以系统侧 PID 为准；不能把 taskkill 成功文案当失败。"""

    def test_kill_success_when_pid_gone(self):
        from unittest.mock import patch
        import vigil.process_mgr as pm

        calls = {"n": 0}

        def fake_alive(pid):
            calls["n"] += 1
            return calls["n"] <= 2  # 初始检查+首次轮询仍在，其后已死

        with patch.object(pm, "_pid_alive", fake_alive), \
             patch.object(pm, "_run_ex", return_value=(0, "成功: 已终止 PID 9 (属于 PID 1 子进程)。")):
            r = pm.kill_process(9)
        self.assertTrue(r["ok"])
        self.assertIn("成功", r["output"])

    def test_kill_fail_message_not_success_text(self):
        from unittest.mock import patch
        import vigil.process_mgr as pm

        with patch.object(pm, "_pid_alive", return_value=True), \
             patch.object(pm, "_run_ex", return_value=(0, "成功: 已终止 PID 9 (属于 PID 1 子进程)。")):
            with self.assertRaises(RuntimeError) as ctx:
                pm.kill_process(9)
        msg = str(ctx.exception)
        self.assertNotIn("结束进程失败：成功", msg)
        self.assertIn("仍存在", msg)


if __name__ == "__main__":
    unittest.main()
