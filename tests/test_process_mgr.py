"""进程管理：解析与分页列表结构（不杀真实进程）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.process_mgr import _parse_netstat_all, _tree_order, list_processes


NETSTAT_SAMPLE = """
  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:8686           0.0.0.0:0              LISTENING       1000
  TCP    127.0.0.1:52344        127.0.0.1:8686         ESTABLISHED     2000
  TCP    192.168.1.5:443        110.242.68.3:54432     CLOSE_WAIT      3000
  UDP    0.0.0.0:5353           *:*                                    4000
"""


class ProcessMgrParseTest(unittest.TestCase):
    def test_tree_keeps_nested_gui_and_large_branches(self):
        import time
        from unittest.mock import patch
        rows = [dict(pid=i, parent=i-1, key=str(i), name="app", gui=True, port_count=1)
                for i in range(1, 1301)]
        with patch("vigil.process_mgr._snap", {"rows": rows, "at": time.time()}):
            result = list_processes(whole_tree=True)
            self.assertEqual(result["filtered"], 1)
            self.assertEqual(len(result["rows"]), 1300)
            self.assertEqual(result["rows"][-1]["depth"], 1299)
            self.assertEqual(result["rows"][-1]["tree_parent"], 1299)
            self.assertEqual(len(list_processes(limit=1)["rows"]), 1300)

    def test_tree_handles_cycles_orphans_and_reused_parent(self):
        rows = [dict(pid=i, parent=parent, name="app", born=born) for i, parent, born in (
            (0, 0, ""), (1, 3, ""), (2, 1, ""), (3, 2, ""), (4, 42, ""),
            (5, 5, ""), (6, 7, "10"), (7, 0, "11"),
        )]
        ordered = _tree_order(rows, "all")
        self.assertEqual(sorted(r["pid"] for r in ordered), list(range(8)))
        self.assertEqual({r["pid"] for r in ordered if not r["depth"]}, {0, 1, 4, 5, 6, 7})
        self.assertEqual(next(r["depth"] for r in ordered if r["pid"] == 3), 2)

    def test_whole_tree_ignores_root_limit_and_excludes_path(self):
        import time
        from unittest.mock import patch
        rows = [dict(pid=i, parent=0, name=str(i), path="internal", born="42") for i in range(1, 340)]
        with patch("vigil.process_mgr._snap", {"rows": rows, "at": time.time()}):
            result = list_processes(whole_tree=True, limit=4)
            self.assertEqual(len(result["rows"]), 339)
            self.assertNotIn("path", result["rows"][0])
            self.assertNotIn("born", result["rows"][0])
            self.assertIn("path", rows[0])

    def test_query_matches_child_before_paging(self):
        import time
        from unittest.mock import patch
        rows = [dict(pid=i, parent=1, name=f"proc{i}", listen_ports=[]) for i in range(1, 250)]
        rows[-1]["listen_ports"] = [31337]
        with patch("vigil.process_mgr._snap", {"rows": rows, "at": time.time()}):
            for q in ["pid:249", "PROC249", "31337"]:
                result = list_processes(q=q, limit=1)
                self.assertEqual(result["total"], 249)
                self.assertEqual(result["filtered"], 1)
                self.assertEqual(result["rows"][0]["pid"], 249)
                self.assertEqual(result["rows"][0]["depth"], 0)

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

    def test_reused_pid_refused_before_kill(self):
        from unittest.mock import patch
        import vigil.process_mgr as pm
        with patch.object(pm, "list_processes", return_value={"rows": [{"key": "9:new"}]}), \
             patch.object(pm, "_run_ex") as run:
            with self.assertRaises(ValueError):
                pm.kill_process(9, expected_key="9:old")
            run.assert_not_called()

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
