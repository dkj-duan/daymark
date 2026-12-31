"""自动化任务增强功能单元测试：Cron、Webhook、并行波次、禁用跳过、停止/超时、SSH 节点、密码库脱敏、on_change 降噪与克隆。"""
import datetime
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import auto_cron, auto_engine, auto_graph, auto_tools
from vigil.api import Api
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class AutoCronTest(unittest.TestCase):
    def test_validate_and_match(self):
        norm = auto_cron.validate_cron("*/15 9-17 * * 1-5")
        self.assertEqual(norm, "*/15 9-17 * * 1-5")
        # 2026-12-28 is Monday
        self.assertTrue(auto_cron.matches_cron("*/15 9-17 * * 1-5", datetime.datetime(2026, 12, 28, 9, 30)))
        self.assertFalse(auto_cron.matches_cron("*/15 9-17 * * 1-5", datetime.datetime(2026, 12, 28, 9, 31)))
        # 2026-12-27 is Sunday (cron 0 or 7)
        self.assertFalse(auto_cron.matches_cron("*/15 9-17 * * 1-5", datetime.datetime(2026, 12, 27, 9, 30)))
        self.assertTrue(auto_cron.matches_cron("0 10 * * 0", datetime.datetime(2026, 12, 27, 10, 0)))
        self.assertTrue(auto_cron.matches_cron("0 10 * * 7", datetime.datetime(2026, 12, 27, 10, 0)))

    def test_invalid_expr(self):
        for bad in ("", "* * *", "60 * * * *", "*/0 * * * *", "a b c d e"):
            with self.assertRaises(ValueError, msg=f"should reject {bad!r}"):
                auto_cron.validate_cron(bad)

    def test_next_runs_and_describe(self):
        base = datetime.datetime(2026, 12, 28, 8, 50)
        runs = auto_cron.next_runs("0 9 * * 1-5", count=5, start=base)
        self.assertEqual(len(runs), 5)
        self.assertEqual(runs[0], "2026-12-28 09:00")
        self.assertEqual(runs[1], "2026-12-29 09:00")
        desc = auto_cron.describe_cron_zh("0 9 * * 1-5")
        self.assertIn("工作日", desc)
        self.assertIn("09:00", desc)


class AutoEngineEnhancementTest(unittest.TestCase):
    def setUp(self):
        self.data_dir = tempfile.mkdtemp(prefix="vigil-auto-enh-")
        self.db_path = os.path.join(self.data_dir, "vigil.db")
        self.storage = Storage(self.db_path)

    def tearDown(self):
        self.storage.close()
        shutil.rmtree(self.data_dir, ignore_errors=True)

    def test_parallel_wave_execution(self):
        """同波次两个互不依赖的节点应并发执行，总耗时显著低于串行之和。"""
        graph = auto_graph.normalize({
            "nodes": [
                {"id": "a", "type": "transform", "title": "分支A", "params": {"mode": "template", "expression": "A"}},
                {"id": "b", "type": "transform", "title": "分支B", "params": {"mode": "template", "expression": "B"}},
                {"id": "c", "type": "transform", "title": "汇总", "params": {"mode": "template", "expression": "{{a.text}}+{{b.text}}"}},
            ],
            "edges": [
                {"id": "e1", "from": "a", "to": "c"},
                {"id": "e2", "from": "b", "to": "c"},
            ],
        })
        orig = auto_tools.exec_transform

        def slow_transform(params, text, outputs=None):
            if params.get("expression") in ("A", "B"):
                time.sleep(0.25)
            return orig(params, text, outputs=outputs)

        t0 = time.monotonic()
        with mock.patch("vigil.auto_tools.exec_transform", side_effect=slow_transform):
            res = auto_engine.execute_graph(self.storage, graph)
        elapsed = time.monotonic() - t0
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["output"], "A+B")
        self.assertLess(elapsed, 0.45, f"parallel wave took too long: {elapsed:.2f}s")

    def test_disabled_node_skipped_and_passthrough(self):
        graph = auto_graph.normalize({
            "nodes": [
                {"id": "n1", "type": "transform", "title": "源", "params": {"mode": "template", "expression": "hello-world"}},
                {"id": "n2", "type": "transform", "title": "跳过项", "disabled": True,
                 "params": {"mode": "template", "expression": "SHOULD_NOT_RUN"}},
                {"id": "n3", "type": "transform", "title": "下游", "params": {"mode": "template", "expression": "GOT:{{upstream}}"}},
            ],
            "edges": [
                {"id": "e1", "from": "n1", "to": "n2"},
                {"id": "e2", "from": "n2", "to": "n3"},
            ],
        })
        res = auto_engine.execute_graph(self.storage, graph)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["output"], "GOT:hello-world")
        step_n2 = next(s for s in res["steps"] if s["node_id"] == "n2")
        self.assertEqual(step_n2["status"], "skipped")

    def test_should_stop_cancels_run_and_interrupts_shell(self):
        graph = auto_graph.normalize({
            "nodes": [
                {"id": "n1", "type": "shell_run", "title": "慢命令",
                 "params": {"command": f'"{sys.executable}" -c "import time; time.sleep(10)"', "timeout_sec": 20}},
            ],
            "edges": [],
        })
        stop_ev = threading.Event()
        threading.Timer(0.25, stop_ev.set).start()
        t0 = time.monotonic()
        res = auto_engine.execute_graph(self.storage, graph, should_stop=stop_ev.is_set)
        elapsed = time.monotonic() - t0
        self.assertEqual(res["status"], "cancelled")
        self.assertLess(elapsed, 2.5)

    def test_timeout_sec_aborts_run(self):
        graph = auto_graph.normalize({
            "nodes": [
                {"id": "n1", "type": "shell_run", "title": "长耗时",
                 "params": {"command": f'"{sys.executable}" -c "import time; time.sleep(5)"', "timeout_sec": 20}},
            ],
            "edges": [],
        })
        t0 = time.monotonic()
        res = auto_engine.execute_graph(self.storage, graph, timeout_sec=1)
        elapsed = time.monotonic() - t0
        self.assertEqual(res["status"], "failed")
        self.assertIn("最大时限", res["error"])
        self.assertLess(elapsed, 3.0)

    def test_large_stdin_unread_and_large_stdout_no_deadlock(self):
        """回归测试：上游给脚本灌入 >64KB stdin，脚本不读 stdin 且 stdout 打印 >32KB，绝不死锁。"""
        graph = auto_graph.normalize({
            "nodes": [
                {"id": "n1", "type": "script_run", "title": "大产出上游",
                 "params": {"language": "python", "script": "print('A' * 50000)", "max_chars": 60000}},
                {"id": "n2", "type": "script_run", "title": "不读stdin且大输出",
                 "params": {"language": "python", "script": "print('B' * 40000)", "max_chars": 60000}},
            ],
            "edges": [{"id": "e1", "from": "n1", "to": "n2"}],
        })
        t0 = time.monotonic()
        res = auto_engine.execute_graph(self.storage, graph)
        elapsed = time.monotonic() - t0
        self.assertEqual(res["status"], "ok", res.get("error"))
        self.assertTrue(res["output"].startswith("BBBB"))
        self.assertLess(elapsed, 4.0)

    def test_vault_template_injection_and_secret_redaction(self):
        secret_val = "SuperSecretToken_99887766!"
        bag: set[str] = set()
        with mock.patch("vigil.passwords.list_entries", return_value={"items": [{"id": "v1", "title": "MyAPI"}]}), \
             mock.patch("vigil.passwords.get_entry", return_value={"id": "v1", "title": "MyAPI", "username": "alice", "password": secret_val, "url": "https://api.example.com"}):
            rendered = auto_tools.render_templates(
                "Bearer {{vault.MyAPI}} user={{vault.MyAPI.username}}",
                storage=self.storage, secret_bag=bag,
            )
        self.assertIn(secret_val, rendered)
        self.assertIn("alice", rendered)
        self.assertIn(secret_val, bag)
        masked = auto_tools.mask_secrets_with_bag(f"echo {rendered}", bag)
        self.assertNotIn(secret_val, masked)
        self.assertIn("***", masked)

    def test_ssh_exec_guard_and_mocked_execution(self):
        # 1. Dangerous command rejected at normalize
        with self.assertRaises(auto_graph.GraphInvalid):
            auto_graph.normalize({
                "nodes": [
                    {"id": "s1", "type": "ssh_exec", "title": "危险SSH",
                     "params": {"host_id": "1", "command": "rm -rf /"}},
                ],
                "edges": [],
            })
        # 2. Mocked execution succeeds with ANSI strip
        hid = self.storage.add_ssh_host("测试机", "10.0.0.5", 22, "ops", "password", "pw123")
        graph = auto_graph.normalize({
            "nodes": [
                {"id": "s1", "type": "ssh_exec", "title": "查负载",
                 "params": {"host_id": str(hid), "command": "uptime"}},
            ],
            "edges": [],
        })
        fake_chan = mock.MagicMock()
        fake_chan.recv_ready.side_effect = [True, False]
        fake_chan.recv.return_value = b"\x1b[32mload average: 0.12\x1b[0m\n"
        fake_chan.recv_stderr_ready.return_value = False
        fake_chan.exit_status_ready.return_value = True
        fake_chan.recv_exit_status.return_value = 0
        fake_stdout = mock.MagicMock(channel=fake_chan)
        fake_client = mock.MagicMock()
        fake_client.exec_command.return_value = (mock.MagicMock(), fake_stdout, mock.MagicMock())
        with mock.patch("vigil.ssh_tools.paramiko_available", return_value=True), \
             mock.patch("vigil.ssh_tools.SshSessionManager._dial_client", return_value=fake_client):
            res = auto_engine.execute_graph(self.storage, graph)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["output"], "load average: 0.12")


class AutoApiAndSchedulerEnhancementTest(unittest.TestCase):
    def setUp(self):
        self.data_dir = tempfile.mkdtemp(prefix="vigil-auto-api-")
        self.db_path = os.path.join(self.data_dir, "vigil.db")
        self.storage = Storage(self.db_path)
        self.notifier = mock.MagicMock()
        self.stop_event = threading.Event()
        self.scheduler = Scheduler(self.storage, self.notifier, self.stop_event)
        self.api = Api(self.storage, self.scheduler, self.notifier, self.stop_event)
        self.api.self_port = 18999

    def tearDown(self):
        self.stop_event.set()
        self.scheduler._pool.shutdown(wait=False)
        self.scheduler._probe_pool.shutdown(wait=False)
        self.scheduler._sync_pool.shutdown(wait=False)
        self.storage.close()
        shutil.rmtree(self.data_dir, ignore_errors=True)

    def _simple_graph(self):
        return auto_graph.normalize({
            "nodes": [
                {"id": "n1", "type": "transform", "title": "回显", "params": {"mode": "template", "expression": "ok-{{event.json.who}}"}},
            ],
            "edges": [],
        })

    def test_cron_preview_endpoint(self):
        status, data = self.api.handle("POST", "/api/auto/cron/preview", {}, {"expr": "0 9 * * 1-5"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["next_runs"]), 5)
        self.assertIn("工作日", data["desc"])

        status, bad = self.api.handle("POST", "/api/auto/cron/preview", {}, {"expr": "99 * * * *"})
        self.assertEqual(status, 200)
        self.assertFalse(bad["ok"])
        self.assertTrue(bad["error"])

    def test_clone_strips_secrets(self):
        tid = self.storage.add_auto_task(
            "原任务", "测试", graph=self._simple_graph(),
            schedule={"kind": "webhook", "token": "enc:secret"},
            deliver={"notify": "on_change", "headers": {"Authorization": "Bearer secret"}, "timeout_sec": 60},
            enabled=True,
        )
        status, res = self.api.handle("POST", f"/api/auto/tasks/{tid}/clone", {}, {})
        self.assertEqual(status, 200)
        cloned = res["task"]
        self.assertFalse(cloned["enabled"])
        self.assertIn("副本", cloned["name"])
        self.assertEqual(cloned["deliver"].get("headers"), None)
        self.assertFalse(cloned["schedule"].get("has_token"))
        self.assertNotIn("token", cloned["schedule"])

    def test_webhook_token_dpapi_and_trigger(self):
        tid = self.storage.add_auto_task("WH任务", "外部触发", graph=self._simple_graph(), enabled=True)
        status, gen = self.api.handle("POST", f"/api/auto/tasks/{tid}/webhook-token", {}, {})
        self.assertEqual(status, 200)
        self.assertTrue(gen["has_token"])
        self.assertIn("/api/auto/webhook/", gen["url"])
        raw_tok = gen["url"].rsplit("/", 1)[-1]

        # GET /api/auto/tasks must NOT expose plaintext or ciphertext token
        _, list_data = self.api.handle("GET", "/api/auto/tasks", {}, {})
        t_view = next(t for t in list_data["tasks"] if t["id"] == tid)
        self.assertTrue(t_view["schedule"].get("has_token"))
        self.assertNotIn("token", t_view["schedule"])

        # Wrong token rejected with 404
        from vigil.api.common import ApiError
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/auto/webhook/wrongtoken1234567890", {}, {})
        self.assertEqual(ctx.exception.status, 404)

        # Valid token triggers run with event payload
        with mock.patch.object(self.scheduler, "submit_auto_run") as m_submit:
            st, trig = self.api.handle("POST", f"/api/auto/webhook/{raw_tok}", {}, {"who": "ci"})
        self.assertEqual(st, 200)
        self.assertEqual(trig["task_id"], tid)
        m_submit.assert_called_once()
        self.assertEqual(m_submit.call_args.kwargs.get("event_payload"), {"who": "ci"})

    def test_on_change_notify_dedup_and_recovery(self):
        tid = self.storage.add_auto_task(
            "告警降噪任务", "测试", graph=self._simple_graph(),
            deliver={"notify": "on_change"}, enabled=True,
        )
        task = self.storage.get_auto_task(tid)
        # 1st failure -> notifies
        r1 = self.storage.start_auto_run(tid, "schedule")
        self.storage.finish_auto_run(r1, "failed", [], "", False, "", "err1")
        self.scheduler._notify_auto_result(task, {"run_id": r1, "status": "failed", "error": "err1"}, 1200)
        self.assertEqual(self.notifier.send_state.call_count, 1)

        # 2nd consecutive failure -> silenced
        r2 = self.storage.start_auto_run(tid, "schedule")
        self.storage.finish_auto_run(r2, "failed", [], "", False, "", "err2")
        self.scheduler._notify_auto_result(task, {"run_id": r2, "status": "failed", "error": "err2"}, 1200)
        self.assertEqual(self.notifier.send_state.call_count, 1)

        # Recovery ok -> notifies "已恢复正常"
        r3 = self.storage.start_auto_run(tid, "schedule")
        self.storage.finish_auto_run(r3, "ok", [], "recovered", False, "", "")
        self.scheduler._notify_auto_result(task, {"run_id": r3, "status": "ok", "output_md": "recovered"}, 1200)
        self.assertEqual(self.notifier.send_state.call_count, 2)
        self.assertIn("已恢复正常", self.notifier.send_state.call_args[0][2])

        # Steady ok -> silenced
        r4 = self.storage.start_auto_run(tid, "schedule")
        self.storage.finish_auto_run(r4, "ok", [], "still ok", False, "", "")
        self.scheduler._notify_auto_result(task, {"run_id": r4, "status": "ok", "output_md": "still ok"}, 1200)
        self.assertEqual(self.notifier.send_state.call_count, 2)

    def test_stop_stale_run_and_sources_ssh_hosts(self):
        self.storage.add_ssh_host("生产机", "10.0.0.9", 22, "root", "password", "pw", env_tag="prod")
        st, src = self.api.handle("GET", "/api/auto/sources", {}, {})
        self.assertEqual(st, 200)
        self.assertEqual(len(src["ssh_hosts"]), 1)
        self.assertEqual(src["ssh_hosts"][0]["env_tag"], "prod")

        tid = self.storage.add_auto_task("停止测试", "测试", graph=self._simple_graph())
        rid = self.storage.start_auto_run(tid, "manual")
        st, stop_res = self.api.handle("POST", f"/api/auto/runs/{rid}/stop", {}, {})
        self.assertEqual(st, 200)
        self.assertTrue(stop_res["ok"])
        self.assertEqual(self.storage.get_auto_run(rid)["status"], "cancelled")


if __name__ == "__main__":
    unittest.main()
