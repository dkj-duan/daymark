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
        from vigil.notify import Notifier
        api = Api(self.storage, None, Notifier(self.storage))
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
        from vigil.notify import Notifier
        api = Api(self.storage, None, Notifier(self.storage))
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

    def test_global_chat_sqlite_persistence_import_and_search(self):
        import base64
        import io
        from PIL import Image

        from vigil.notify import Notifier
        api = Api(self.storage, None, Notifier(self.storage))
        buf = io.BytesIO()
        Image.new("RGB", (900, 600), (20, 90, 180)).save(buf, format="PNG")
        big_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        sess = {
            "id": "chat-persist-1",
            "title": "Nginx 502 复盘",
            "pinned": True,
            "createdAt": 1700000000000,
            "updatedAt": 1700000001000,
            "turns": [
                {
                    "id": "turn-1",
                    "question": "上次排查 Nginx 502 怎么解决的？",
                    "answer": "调大 proxy_read_timeout 并检查 upstream keepalive。",
                    "attachmentNames": ["err.png"],
                    "attachmentPreviews": [{"name": "err.png", "data_url": big_url, "width": 900, "height": 600}],
                    "at": 1700000001000,
                },
            ],
        }
        st_save, d_save = api.handle("POST", "/api/ai/global-chat/sessions/save", {}, {"session": sess})
        self.assertEqual(st_save, 200)
        self.assertTrue(d_save["ok"])

        st_list, d_list = api.handle("GET", "/api/ai/global-chat/sessions", {}, {})
        self.assertEqual(st_list, 200)
        self.assertEqual(len(d_list["sessions"]), 1)
        got = d_list["sessions"][0]
        self.assertEqual(got["id"], "chat-persist-1")
        self.assertTrue(got["pinned"])
        self.assertEqual(len(got["turns"][0]["attachmentPreviews"]), 1)
        self.assertTrue(got["turns"][0]["attachmentPreviews"][0]["data_url"].startswith("data:image/"))

        # 幂等迁移：重复导入已有 id 不覆盖/不重复，仅导入新会话
        st_imp, d_imp = api.handle("POST", "/api/ai/global-chat/sessions/import", {}, {
            "sessions": [
                sess,
                {
                    "id": "chat-legacy-2",
                    "title": "Redis 连接池调优",
                    "turns": [{"id": "t2", "question": "Redis 最大连接数", "answer": "建议设 500"}],
                },
            ],
        })
        self.assertEqual(st_imp, 200)
        self.assertEqual(d_imp["imported"], 1)
        self.assertEqual(len(d_imp["sessions"]), 2)

        # 全站搜索 /api/search 命中 global_chats 且空查询也含 global_chats 键
        st_empty, d_empty = api.handle("GET", "/api/search", {"q": [""]}, {})
        self.assertEqual(st_empty, 200)
        self.assertEqual(d_empty["global_chats"], [])
        st_q, d_q = api.handle("GET", "/api/search", {"q": ["proxy_read_timeout"]}, {})
        self.assertEqual(st_q, 200)
        self.assertEqual(len(d_q["global_chats"]), 1)
        self.assertEqual(d_q["global_chats"][0]["id"], "chat-persist-1")

        # 删除会话级联清理消息
        st_del, d_del = api.handle("DELETE", "/api/ai/global-chat/sessions/chat-persist-1", {}, {})
        self.assertEqual(st_del, 200)
        self.assertTrue(d_del["removed"])
        st_q2, d_q2 = api.handle("GET", "/api/search", {"q": ["proxy_read_timeout"]}, {})
        self.assertEqual(st_q2, 200)
        self.assertEqual(d_q2["global_chats"], [])

    def test_extended_copilot_tools_countdown_ssh_inspect_and_auto(self):
        # 准备倒数日、SSH 巡检记录与自动化任务
        self.storage.add_countdown(title="v2.7 正式发版", day="2027-01-15", note="回归全量测试")
        now_ms = int(time.time() * 1000)
        with self.storage._lock:
            self.storage._db.execute(
                "INSERT INTO ssh_inspect_runs (source, preset, preset_label, total, ok_count, warn_count, crit_count, err_count, elapsed_ms, summary, created_at) "
                "VALUES ('schedule', 'disk', '磁盘巡检', 3, 2, 1, 0, 0, 1200, 'prod-01 磁盘 89%', ?)",
                (now_ms,),
            )
            self.storage._db.commit()
        tid = self.storage.add_auto_task(
            name="每日巡检早报",
            goal="汇总昨日巡检异常",
            schedule={"kind": "cron", "expr": "0 9 * * *"},
            graph={"nodes": [], "edges": []},
        )

        # 1. 只读查证：倒数日 / SSH 巡检 / 自动化列表
        cd_res = global_copilot.execute_tool_call(self.storage, "query_countdowns", {"keyword": "发版"}, [], [])
        self.assertTrue(cd_res["ok"])
        self.assertEqual(cd_res["count"], 1)
        self.assertEqual(cd_res["items"][0]["title"], "v2.7 正式发版")

        ssh_res = global_copilot.execute_tool_call(self.storage, "query_ssh_inspections", {"only_issues": True}, [], [])
        self.assertTrue(ssh_res["ok"])
        self.assertEqual(ssh_res["count"], 1)
        self.assertIn("prod-01", ssh_res["items"][0]["summary"])

        auto_res = global_copilot.execute_tool_call(self.storage, "list_auto_tasks", {"keyword": "早报"}, [], [])
        self.assertTrue(auto_res["ok"])
        self.assertEqual(auto_res["count"], 1)
        self.assertEqual(auto_res["items"][0]["id"], tid)

        # 2. 写提案：新建倒数日 + 触发自动化任务（确认前均不落库/不触发）
        proposals = []
        p_cd = global_copilot.execute_tool_call(
            self.storage, "propose_create_countdown",
            {"title": "域名续费截止", "day": "2027-02-20", "repeat": "yearly", "note": "提前一周提醒"},
            proposals, [],
        )
        p_auto = global_copilot.execute_tool_call(
            self.storage, "propose_trigger_auto_task",
            {"task_id": tid, "reason": "用户要求立即重跑一次"},
            proposals, [],
        )
        self.assertTrue(p_cd["queued_for_approval"])
        self.assertTrue(p_auto["queued_for_approval"])
        self.assertEqual(len(self.storage.list_countdowns()), 1)

        submitted = []
        class _FakeSched:
            def submit_auto_run(self, task_id, run_id, trigger):
                submitted.append((task_id, run_id, trigger))

        exec_res = global_copilot.execute_approved_actions(self.storage, proposals, scheduler=_FakeSched())
        self.assertEqual(exec_res["executed"], 2)
        self.assertEqual(len(self.storage.list_countdowns()), 2)
        self.assertEqual(len(submitted), 1)
        self.assertEqual(submitted[0][0], tid)
        self.assertEqual(submitted[0][2], "manual")

    def test_screenshot_ask_ai_queue_and_toolbar_render(self):
        import base64
        import io
        from PIL import Image
        from vigil.tools import snip_pin_menu, snip_toolbar

        buf = io.BytesIO()
        Image.new("RGB", (200, 120), (40, 110, 210)).save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        from vigil.notify import Notifier
        api = Api(self.storage, None, Notifier(self.storage))
        with patch("vigil.tools.ocr_tools.ocr_image", return_value={"ok": True, "text": "HTTP 502 error"}):
            st, res = api.handle("POST", "/api/ai/ask-image", {}, {
                "name": "snip.png",
                "data_base64": b64,
                "prompt": "分析报错",
            })
        self.assertEqual(st, 200)
        self.assertEqual(res["attachment"]["kind"], "image")
        self.assertIn("502", res["attachment"]["ocr_text"])

        # 消费一次即清空
        st1, p1 = api.handle("GET", "/api/ai/pending-image", {"consume": ["1"]}, {})
        self.assertEqual(st1, 200)
        self.assertEqual(p1["item"]["id"], res["id"])
        st2, p2 = api.handle("GET", "/api/ai/pending-image", {"consume": ["1"]}, {})
        self.assertEqual(st2, 200)
        self.assertIsNone(p2["item"])

        # 工具条与钉图右键菜单均包含 ask_ai 且正常绘制
        tb = snip_toolbar.build(["rect"], ["#ef4444"], ["undo", "pin", "ocr", "ask_ai", "save"])
        self.assertTrue(any(b.get("act") == "ask_ai" for b in tb["buttons"]))
        _, _, hits = snip_pin_menu.menu_layout(1.0)
        self.assertTrue(any(h.get("act") == "ask_ai" for h in hits))

    def test_work_summary_includes_commit_content_and_round_exhaustion_still_proposes(self):
        import threading
        import datetime as dt

        today = dt.date.today().isoformat()
        self.storage.add_report_entry(today, "手动补充：联调手机伴侣笔记详情页", source="manual", title="今日速记")
        self.storage.save_devlog(today, title="今日开发日志", content="完成笔记详情页与 AI 确认卡片", source="manual")

        # 1. query_work_summary 必须直接返回提交正文、手动速记与开发日志摘要，避免模型多轮盲搜
        summary = global_copilot.execute_tool_call(self.storage, "query_work_summary", {"days": 1}, [], [])
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["recent_commits"][0]["content"], "实现只读查证与确认卡")
        self.assertEqual(len(summary["manual_entries"]), 1)
        self.assertIn("联调手机伴侣", summary["manual_entries"][0]["content"])
        self.assertIn("AI 确认卡片", summary["devlogs"][0]["excerpt"])

        # 2. 自定义 copilot_rounds 设置经 /api/settings 落库并被运行循环实时读取；
        # 即使前 N 轮全花在只读查证，收口轮也必须允许 propose_create_note 并生成正文
        from vigil.notify import Notifier
        api = Api(self.storage, None, Notifier(self.storage))
        st_cfg, _ = api.handle("POST", "/api/settings", {}, {
            "ai": {
                "notes": {"copilot_rounds": 3, "copilot_tool_calls": 10},
                "ssh": {"agent_turns": 25},
                "auto": {"tool_turns": 15, "tool_calls": 30, "flow_turns": 15},
            },
        })
        self.assertEqual(st_cfg, 200)
        st_get, got = api.handle("GET", "/api/settings", {}, {})
        self.assertEqual(st_get, 200)
        self.assertEqual(got["ai"]["notes"]["copilot_rounds"], 3)
        self.assertEqual(got["ai"]["notes"]["copilot_tool_calls"], 10)
        self.assertEqual(got["ai"]["ssh"]["agent_turns"], 25)
        self.assertEqual(got["ai"]["auto"]["tool_turns"], 15)

        calls = {"n": 0}

        class _FakeReports:
            @staticmethod
            def llm_tool_turn(messages, cfg, tools=None, on_content=None, **kwargs):
                calls["n"] += 1
                if calls["n"] <= 3:
                    return ({
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{
                            "id": f"r_{calls['n']}",
                            "type": "function",
                            "function": {"name": "query_work_summary", "arguments": '{"days": 1}'},
                        }],
                    }, None)
                if tools:
                    return ({
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{
                            "id": "final_note",
                            "type": "function",
                            "function": {
                                "name": "propose_create_note",
                                "arguments": json.dumps({
                                    "title": f"{today} 工作总结",
                                    "body": "## 今日完成\n- 实现只读查证与确认卡",
                                    "folder": "工作问题记录",
                                }, ensure_ascii=False),
                            },
                        }],
                    }, None)
                txt = "已为你整理今日工作总结并生成笔记保存确认卡，点击下方确认即可写入。"
                if on_content:
                    on_content(txt)
                return ({"role": "assistant", "content": txt, "tool_calls": []}, None)

        job = {
            "text": "",
            "reasoning": "",
            "done": False,
            "error": None,
            "stop": False,
            "touch": time.time(),
            "lock": threading.Lock(),
            "events": [],
            "activity": None,
            "meta": {"citations": [], "proposals": []},
        }
        global_copilot.run_copilot_job(
            self.storage,
            _FakeReports(),
            job,
            [{"role": "system", "content": "sys"}, {"role": "user", "content": "今天做了哪些事？帮我总结并记入笔记"}],
            {"api_key": "k", "model": "mock"},
        )
        self.assertTrue(job["done"])
        self.assertIn("确认卡", job["text"])
        self.assertEqual(len(job["meta"]["proposals"]), 1)
        self.assertEqual(job["meta"]["proposals"][0]["kind"], "create_note")


if __name__ == "__main__":
    unittest.main()
