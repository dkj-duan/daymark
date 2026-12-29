"""全局 AI 个人 Copilot 测试：只读实时查证工具 + 写操作审批提案 + 确认执行 + 工具回落。"""
import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from vigil import global_copilot
from vigil.api import Api
from vigil.storage import Storage


class GlobalCopilotTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self._tmp.name, "vigil.db")
        self.storage = Storage(self.db_path)
        self._seed()

    def tearDown(self):
        self.storage.close()
        self._tmp.cleanup()

    def _seed(self):
        now_ms = int(time.time() * 1000)
        import datetime as dt
        today = dt.date.today().isoformat()
        with self.storage._lock:
            db = self.storage._db
            db.execute(
                "INSERT INTO report_projects (id, name, path, active, created_at, updated_at) "
                "VALUES (3, '灵藤元境', 'F:/repo/lt', 1, ?, ?)", (now_ms, now_ms),
            )
            db.execute(
                "INSERT INTO report_entries (day, project_id, source, title, content, created_at) "
                "VALUES (?, 3, 'git', 'feat: 新增 Copilot 审批流', '实现只读查证与确认卡', ?)",
                (today, now_ms),
            )
            db.execute(
                "INSERT INTO todos (id, title, notes, done, priority, tags, created_at, updated_at) "
                "VALUES (21, '检查线上证书续签', '本周五前确认', 0, 2, '运维', ?, ?)",
                (now_ms, now_ms),
            )
            db.execute(
                "INSERT INTO monitors (id, name, type, target, active, created_at, updated_at) "
                "VALUES (8, '官网网关', 'http', 'https://daymark.example', 1, ?, ?)",
                (now_ms, now_ms),
            )
            db.execute(
                "INSERT INTO heartbeats (monitor_id, time, status, latency, msg) VALUES (8, ?, 1, 45.2, 'OK')",
                (now_ms,),
            )
            # 12 天后到期的证书
            expire_ms = now_ms + 12 * 86400 * 1000
            db.execute(
                "INSERT INTO monitor_expiry (monitor_id, observed_at, data) VALUES (8, ?, ?)",
                (now_ms, json.dumps({"expire_at": expire_ms, "host": "daymark.example", "port": 443})),
            )
            db.execute(
                "INSERT INTO note_groups (name, created_at) VALUES ('工作问题记录', ?)",
                (now_ms,),
            )
            db.commit()

    def test_readonly_tools(self):
        # 1. 工作进展统计
        summary = global_copilot.execute_tool_call(self.storage, "query_work_summary", {"days": 1}, [], [])
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["git_commits_count"], 1)
        self.assertEqual(summary["todos"]["high_priority_count"], 1)

        # 2. 站点监控与即将到期证书
        mon = global_copilot.execute_tool_call(
            self.storage, "check_site_monitors", {"only_issues": True, "expiry_within_days": 30}, [], [],
        )
        self.assertTrue(mon["ok"])
        self.assertEqual(len(mon["items"]), 1)
        self.assertEqual(mon["items"][0]["name"], "官网网关")
        self.assertLessEqual(mon["items"][0]["expiry_days_left"], 13)

        # 3. 端口查询（mock port_snapshot）
        fake_snap = {"at": 1, "ports": [{"proto": "tcp", "port": 8080, "addr": "127.0.0.1", "pid": 4321, "name": "java.exe"}]}
        with patch("vigil.ports.port_snapshot", return_value=fake_snap):
            p_res = global_copilot.execute_tool_call(self.storage, "check_local_ports", {"port": 8080}, [], [])
        self.assertTrue(p_res["ok"])
        self.assertEqual(p_res["matched_count"], 1)
        self.assertEqual(p_res["items"][0]["process"], "java.exe")

        # 4. 项目与笔记分组
        pg = global_copilot.execute_tool_call(self.storage, "list_projects_and_groups", {}, [], [])
        self.assertIn("工作问题记录", pg["note_folders"])
        self.assertTrue(any(p["name"] == "灵藤元境" for p in pg["projects"]))

    def test_proposals_never_write_until_approved_then_execute_safely(self):
        proposals = []
        # AI 提出创建 2 条待办 + 1 篇笔记 + 标记 #21 待办完成
        r1 = global_copilot.execute_tool_call(self.storage, "propose_create_todos", {
            "items": [
                {"title": "优化 Nginx keepalive", "priority": 2, "due_date": "2026-12-31", "project": "灵藤元境"},
                {"title": "补全压测报告", "priority": 1, "tags": "测试"},
            ],
        }, proposals, [])
        self.assertTrue(r1["queued_for_approval"])

        r2 = global_copilot.execute_tool_call(self.storage, "propose_create_note", {
            "title": "Nginx 502 复盘总结",
            "body": "## 结论\n已调整超时参数并验证通过。",
            "folder": "工作问题记录",
            "project": "灵藤元境",
        }, proposals, [])
        self.assertTrue(r2["queued_for_approval"])

        r3 = global_copilot.execute_tool_call(self.storage, "propose_complete_todos", {
            "todo_ids": [21],
        }, proposals, [])
        self.assertTrue(r3["queued_for_approval"])

        self.assertEqual(len(proposals), 4)

        # 未点击确认前，数据库绝不能被修改！
        self.assertEqual(len(self.storage.todos(view="all")), 1)
        self.assertEqual(self.storage.count_notes(view="all"), 0)
        self.assertFalse(self.storage.get_todo(21)["done"])

        # 用户勾选批准并调用 /api/ai/copilot/execute
        api = Api(self.storage, None, None)
        st, exec_res = api.handle("POST", "/api/ai/copilot/execute", {}, {"actions": proposals})
        self.assertEqual(st, 200)
        self.assertEqual(exec_res["executed"], 4)
        self.assertTrue(all(r["ok"] for r in exec_res["results"]))

        # 验证全部真实落库且项目已关联
        self.assertTrue(self.storage.get_todo(21)["done"])
        self.assertEqual(len(self.storage.todos(view="all")), 2)
        self.assertEqual(self.storage.count_notes(view="all"), 1)
        note_res = [r for r in exec_res["results"] if r["kind"] == "create_note"][0]
        self.assertTrue(note_res["href"].startswith("#/notes/"))

    def test_copilot_agent_loop_end_to_end_and_fallback(self):
        api = Api(self.storage, None, None)
        fake_cfg = {"api_key": "test-key", "base_url": "https://example.invalid", "model": "mock-model"}

        # 场景 A：第 1 轮调用 check_local_ports + propose_create_todos，第 2 轮产出中文总结
        calls = {"n": 0}

        def fake_tool_turn(messages, cfg, tools=None, on_content=None, **kwargs):
            calls["n"] += 1
            if calls["n"] == 1:
                return ({
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {"id": "c1", "type": "function", "function": {"name": "check_local_ports", "arguments": '{"port": 8080}'}},
                        {"id": "c2", "type": "function", "function": {
                            "name": "propose_create_todos",
                            "arguments": json.dumps({"items": [{"title": "排查 8080 端口占用进程", "priority": 2}]}, ensure_ascii=False),
                        }},
                    ],
                }, None)
            txt = "8080 端口当前被 `java.exe`（PID 4321）占用，已在下方为你起草待办确认卡。"
            if on_content:
                on_content(txt)
            return ({"role": "assistant", "content": txt}, None)

        fake_snap = {"at": 1, "ports": [{"proto": "tcp", "port": 8080, "addr": "127.0.0.1", "pid": 4321, "name": "java.exe"}]}
        with patch("vigil.settings_contract.llm_config", return_value=fake_cfg), \
             patch("vigil.ports.port_snapshot", return_value=fake_snap), \
             patch("vigil.reports.llm_tool_turn", side_effect=fake_tool_turn):
            st, data = api.handle("POST", "/api/ai/history-qa/ask", {}, {
                "question": "8080 端口谁占着？顺便建个待办",
                "enable_tools": True,
            })
            self.assertEqual(st, 200)
            job_id = data["job_id"]

            final = None
            for _ in range(50):
                _, res = api.handle("GET", "/api/ai/chat/result", {"job_id": [job_id]}, {})
                if res.get("done"):
                    final = res
                    break
                time.sleep(0.03)
            self.assertIsNotNone(final)
            self.assertIn("java.exe", final["text"])
            self.assertEqual(len(final["events"]), 2)
            self.assertEqual(len(final["meta"]["proposals"]), 1)

        # 场景 B：模型不支持 tools 时自动回落 llm_call_stream
        def fake_stream(messages, cfg, on_delta=None, **kwargs):
            if on_delta:
                on_delta("普通流式回落成功", "")
            return ("普通流式回落成功", "", None)

        with patch("vigil.settings_contract.llm_config", return_value=fake_cfg), \
             patch("vigil.reports.llm_tool_turn", return_value=(None, "HTTP 400: tools parameter unsupported")), \
             patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            st2, data2 = api.handle("POST", "/api/ai/history-qa/ask", {}, {
                "question": "你好",
                "enable_tools": True,
            })
            self.assertEqual(st2, 200)
            jid2 = data2["job_id"]
            final2 = None
            for _ in range(50):
                _, res = api.handle("GET", "/api/ai/chat/result", {"job_id": [jid2]}, {})
                if res.get("done"):
                    final2 = res
                    break
                time.sleep(0.03)
            self.assertEqual(final2["text"], "普通流式回落成功")


if __name__ == "__main__":
    unittest.main()
