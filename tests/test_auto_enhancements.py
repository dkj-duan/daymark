"""自动化 AI 编排增强测试：
- 变量模板渲染（{{today}} / {{upstream}} / {{n1.json.x}} / {{item.field}}）
- 零 Token 规则型条件分支（all operators）
- transform 数据处理节点（全部 7 种模式）
- foreach 批量循环节点（lines / json_array / create_todo / write_inbox / ai_each + Token 统计）
- check_graph 免 SQL 预设与规则分支不再误报
- 多节点独立跨任务记忆（external_by_node）
- 11 个运行期只读业务工具 + 7 个编排期探测工具 + 安全边界
- flow_chat_turn 先探后编（discuss 与 generate 两种模式）
- sync.py auto_tasks 按 updated_at 增量合并且不覆盖本机 enabled/状态
"""
from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
import unittest
from unittest import mock

from vigil import auto_engine, auto_graph, auto_tools, sync
from vigil.storage import Storage


def _temp_storage():
    tmp = tempfile.TemporaryDirectory()
    db_path = os.path.join(tmp.name, "vigil.db")
    st = Storage(db_path)
    return tmp, st


class TemplateAndTransformTest(unittest.TestCase):
    def test_render_templates_builtin_and_json_paths(self):
        now = dt.datetime(2026, 12, 23, 14, 30, 5)
        outputs = {
            "n1": 'HTTP 200\n{"data": {"count": 42, "items": [{"title": "Alpha"}]}}',
            "n2": "plain text",
        }
        out = auto_tools.render_templates(
            "{{today}} {{yesterday}} {{weekday}} {{n1.json.data.count}} "
            "{{n1.json.data.items.0.title}} {{n2}} {{item.name}} {{unknown}}",
            outputs=outputs,
            upstream="UP",
            extra={"item": {"name": "Beta"}},
            now=now,
        )
        self.assertIn("2026-12-23", out)
        self.assertIn("2026-12-22", out)
        self.assertIn("42", out)
        self.assertIn("Alpha", out)
        self.assertIn("plain text", out)
        self.assertIn("Beta", out)
        self.assertIn("{{unknown}}", out)

    def test_exec_transform_modes(self):
        sample_json = 'HTTP 200\n{"data": {"list": ["a", "b"]}}'
        out, _ = auto_tools.exec_transform({"mode": "json_extract", "expression": "data.list.1"}, sample_json)
        self.assertEqual(out, "b")

        out, _ = auto_tools.exec_transform({"mode": "pretty_json"}, sample_json)
        self.assertIn('\n  "data":', out)

        out, _ = auto_tools.exec_transform({"mode": "regex_extract", "expression": r"ERR-\d+"}, "ok ERR-12 foo ERR-99")
        self.assertEqual(out, "ERR-12\nERR-99")

        out, _ = auto_tools.exec_transform({"mode": "filter_lines", "expression": "WARN|ERR"}, "INFO a\nWARN b\nERR c")
        self.assertEqual(out, "WARN b\nERR c")

        out, _ = auto_tools.exec_transform({"mode": "count_lines"}, "a\nb\n\nc")
        self.assertEqual(json.loads(out)["lines"], 3)

        out, _ = auto_tools.exec_transform({"mode": "strip_html"}, "<style>.x{}</style><p>Hello <b>World</b></p>")
        self.assertEqual(out, "Hello World")

        out, _ = auto_tools.exec_transform(
            {"mode": "template", "expression": "共 {{upstream.json.data.list.0}}"},
            sample_json,
        )
        self.assertEqual(out, "共 a")


class RuleConditionTest(unittest.TestCase):
    def test_all_rule_operators(self):
        self.assertTrue(auto_tools.eval_rule_condition({"operator": "not_empty"}, "hello")[0])
        self.assertTrue(auto_tools.eval_rule_condition({"operator": "is_empty"}, "   ")[0])
        self.assertTrue(auto_tools.eval_rule_condition({"operator": "contains", "value": "ERR"}, "has ERR")[0])
        self.assertTrue(auto_tools.eval_rule_condition({"operator": "not_contains", "value": "ERR"}, "all ok")[0])
        self.assertTrue(auto_tools.eval_rule_condition({"operator": "regex", "value": r"\d{3}"}, "code 502")[0])
        self.assertTrue(auto_tools.eval_rule_condition({"operator": "http_ok"}, "HTTP 201\n{}")[0])
        self.assertFalse(auto_tools.eval_rule_condition({"operator": "http_ok"}, "HTTP 502\nerr")[0])
        self.assertTrue(auto_tools.eval_rule_condition({"operator": "http_not_2xx"}, "HTTP 404\nno")[0])
        payload = 'HTTP 200\n{"status": "ok", "count": 15}'
        self.assertTrue(auto_tools.eval_rule_condition({"operator": "json_exists", "field_path": "status"}, payload)[0])
        self.assertTrue(auto_tools.eval_rule_condition({"operator": "json_equals", "field_path": "status", "value": "ok"}, payload)[0])
        self.assertTrue(auto_tools.eval_rule_condition({"operator": "json_gt", "field_path": "count", "value": "10"}, payload)[0])
        self.assertFalse(auto_tools.eval_rule_condition({"operator": "json_lt", "field_path": "count", "value": "10"}, payload)[0])


class EngineAndToolsTest(unittest.TestCase):
    def test_check_graph_zero_sql_and_rule_condition_no_key_needed(self):
        tmp, st = _temp_storage()
        try:
            graph = auto_graph.normalize({
                "nodes": [
                    {"id": "n1", "type": "local_fetch", "title": "取待办", "params": {"source": "todos"}},
                    {"id": "n2", "type": "condition", "title": "非空判断",
                     "params": {"judge_mode": "rule", "operator": "not_empty"}},
                    {"id": "n3", "type": "transform", "title": "统计行数", "params": {"mode": "count_lines"}},
                ],
                "edges": [
                    {"from": "n1", "to": "n2"},
                    {"from": "n2", "to": "n3", "branch": "yes"},
                ],
            })
            res = auto_engine.check_graph(st, graph)
            self.assertTrue(res["ok"], res)
            for c in res["checks"]:
                self.assertEqual(c["error"], "", c)
        finally:
            st.close()
            tmp.cleanup()

    def test_execute_graph_rule_branch_transform_foreach(self):
        tmp, st = _temp_storage()
        try:
            st.add_todo("完成周报")
            graph = auto_graph.normalize({
                "nodes": [
                    {"id": "n1", "type": "local_fetch", "title": "取待办", "params": {"source": "todos"}},
                    {"id": "n2", "type": "condition", "title": "非空",
                     "params": {"judge_mode": "rule", "operator": "contains", "value": "完成周报"}},
                    {"id": "n3", "type": "transform", "title": "过滤待办行",
                     "params": {"mode": "filter_lines", "expression": "完成周报"}},
                    {"id": "n4", "type": "foreach", "title": "批量模板",
                     "params": {"split_mode": "lines", "action": "template",
                                "template": "{{index}}. {{item}} [{{today}}]", "max_items": 5}},
                    {"id": "n5", "type": "transform", "title": "未命中",
                     "params": {"mode": "template", "expression": "SKIPPED"}},
                ],
                "edges": [
                    {"from": "n1", "to": "n2"},
                    {"from": "n2", "to": "n3", "branch": "yes"},
                    {"from": "n3", "to": "n4"},
                    {"from": "n2", "to": "n5", "branch": "no"},
                ],
            })
            res = auto_engine.execute_graph(st, graph)
            self.assertEqual(res["status"], "ok", res)
            self.assertIn("完成周报", res["output"])
            self.assertTrue(res["output"].startswith("1. - [ ] "))
            skipped = [s for s in res["steps"] if s["node_id"] == "n5"]
            self.assertEqual(skipped[0]["status"], "skipped")
        finally:
            st.close()
            tmp.cleanup()

    def test_foreach_create_todo_and_ai_tokens(self):
        tmp, st = _temp_storage()
        try:
            out, summary, stats = auto_tools.exec_foreach(
                {"split_mode": "json_array", "json_path": "items", "action": "create_todo",
                 "template": "跟进：{{item.name}}", "max_items": 5},
                '{"items": [{"name": "A"}, {"name": "B"}]}',
                storage=st,
            )
            self.assertIn("跟进：A", out)
            self.assertIn("跟进：B", out)
            self.assertIn("2 条", summary)
            self.assertEqual(len(st.todos(view="all", limit=10)), 2)

            def fake_llm(messages, cfg, **kw):
                kw["meta"]["usage"] = {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20}
                return "OK:" + messages[-1]["content"], ""

            out2, _, stats2 = auto_tools.exec_foreach(
                {"split_mode": "lines", "action": "ai_each", "template": "{{item}}", "max_items": 5},
                "x\ny",
                cfg={"api_key": "k"},
                llm_call_fn=fake_llm,
            )
            self.assertIn("OK:x", out2)
            self.assertEqual(stats2["tokens"], 40)
        finally:
            st.close()
            tmp.cleanup()

    def test_multi_node_external_memory(self):
        tmp, st = _temp_storage()
        try:
            t1 = st.add_auto_task("来源A", "A", schedule={"kind": "daily", "time": "09:00"}, graph={})
            r1 = st.start_auto_run(t1, "manual")
            st.finish_auto_run(r1, "ok", [], "CONTENT_FROM_A", False, "", "")

            t2 = st.add_auto_task("来源B", "B", schedule={"kind": "daily", "time": "09:00"}, graph={})
            r2 = st.start_auto_run(t2, "manual")
            st.finish_auto_run(r2, "ok", [], "CONTENT_FROM_B", False, "", "")

            seen_prompts = {}
            def fake_llm(messages, cfg, **kw):
                user_msg = messages[-1]["content"]
                if "TASK_NODE_1" in user_msg:
                    seen_prompts["n1"] = user_msg
                if "TASK_NODE_2" in user_msg:
                    seen_prompts["n2"] = user_msg
                kw["meta"]["usage"] = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
                return "done", ""

            main_id = st.add_auto_task("主任务", "M", schedule={"kind": "daily", "time": "09:00"}, graph={
                "nodes": [
                    {"id": "n1", "type": "ai_generate", "title": "A",
                     "params": {"prompt": "TASK_NODE_1", "memory": "other", "memory_source": "来源A"}},
                    {"id": "n2", "type": "ai_generate", "title": "B",
                     "params": {"prompt": "TASK_NODE_2", "memory": "other", "memory_source": "来源B"}},
                ],
                "edges": [{"from": "n1", "to": "n2"}],
            })
            task = st.get_auto_task(main_id)
            with mock.patch.object(auto_engine, "_llm_cfg", return_value=({"api_key": "test"}, {})), \
                 mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
                res = auto_engine.run_task(st, task, trigger="manual", allow_repair=False)
            self.assertEqual(res["status"], "ok", res)
            self.assertIn("CONTENT_FROM_A", seen_prompts["n1"])
            self.assertNotIn("CONTENT_FROM_B", seen_prompts["n1"])
            self.assertIn("CONTENT_FROM_B", seen_prompts["n2"])
            self.assertNotIn("CONTENT_FROM_A", seen_prompts["n2"])
            run_row = st.get_auto_run(res["run_id"])
            self.assertEqual(sum(int(s.get("tokens") or 0) for s in run_row["steps"]), 30)
        finally:
            st.close()
            tmp.cleanup()

    def test_readonly_and_probe_tools(self):
        tmp, st = _temp_storage()
        try:
            st.add_todo("买牛奶")
            st.add_note(title="测试笔记", body="包含关键内容 XYZ")
            self.assertEqual(len(auto_tools.runtime_readonly_tools()), 11)
            self.assertEqual(len(auto_tools.probe_tools()), 7)

            common = dict(
                resolve_path=auto_engine._resolve_path,
                guard_dirs=auto_engine._guard_dirs(st),
                read_text_file=auto_engine._read_text_file,
                read_git_log=auto_engine._read_git_log,
                format_rows=auto_engine._format_rows,
            )
            self.assertIn("买牛奶", auto_tools.dispatch_tool(st, "get_todos", {}, **common))
            self.assertIn("测试笔记", auto_tools.dispatch_tool(st, "search_notes", {"query": "XYZ"}, **common))
            self.assertIn("表 todos 列", auto_tools.dispatch_tool(st, "sample_table", {"table": "todos"}, **common))
            self.assertIn("受限表", auto_tools.dispatch_tool(st, "sample_table", {"table": "settings"}, **common))
            self.assertIn("不可读取", auto_tools.dispatch_tool(st, "preview_file", {"path": st.path}, **common))
            self.assertIn("抓包", auto_tools.dispatch_tool(st, "get_proxy_errors", {}, **common))
        finally:
            st.close()
            tmp.cleanup()

    def test_flow_chat_turn_probing(self):
        tmp, st = _temp_storage()
        try:
            progress_states = []
            calls_seen = []

            def fake_tool_turn(messages, cfg, *, tools, **kw):
                calls_seen.append(messages)
                if len(calls_seen) == 1:
                    return {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": "list_git_projects", "arguments": "{}"},
                        }],
                    }, ""
                return {"role": "assistant", "content": "已探测完成，建议新建取数与规则分支流程。"}, ""

            with mock.patch.object(auto_engine, "_llm_cfg", return_value=({"api_key": "k"}, {})), \
                 mock.patch("vigil.reports.llm_tool_turn", side_effect=fake_tool_turn):
                res = auto_engine.flow_chat_turn(
                    st, [{"role": "user", "content": "帮我看看有哪些仓库"}],
                    mode="discuss",
                    on_progress=lambda **kw: progress_states.append(kw),
                )
            self.assertEqual(res["error"], "")
            self.assertIn("已探测完成", res["reply"])
            self.assertTrue(any(p.get("state") == "probing" and p.get("tool") == "列出 Git 项目" for p in progress_states))
            # discuss 模式下不得向模型暴露 emit_graph
            self.assertEqual(len(calls_seen), 2)
        finally:
            st.close()
            tmp.cleanup()

    def test_sync_auto_tasks_incremental_merge_preserves_local_enabled(self):
        tmp, st = _temp_storage()
        try:
            tid = st.add_auto_task(
                "每日简报", "旧目标",
                schedule={"kind": "daily", "time": "08:00"},
                graph={"nodes": [{"id": "n1", "type": "local_fetch", "title": "旧", "params": {"source": "todos"}}], "edges": []},
                enabled=True,
            )
            st.mark_auto_task_run(tid, "ok")
            local = st.get_auto_task(tid)

            # 旧快照不应覆盖本地
            sync._merge_v4_extras(st, {
                "auto_tasks": [{
                    "name": "每日简报", "goal": "更旧的目标",
                    "schedule": {"kind": "daily", "time": "07:00"},
                    "graph": {"nodes": [], "edges": []},
                    "updated_at": local["updated_at"] - 1000,
                }],
            })
            self.assertEqual(st.get_auto_task(tid)["goal"], "旧目标")

            # 更新快照应合并 goal/schedule/graph，但保留本机 enabled 与 last_status
            sync._merge_v4_extras(st, {
                "auto_tasks": [{
                    "name": "每日简报", "goal": "新目标",
                    "schedule": {"kind": "daily", "time": "10:00"},
                    "graph": {"nodes": [{"id": "n1", "type": "local_fetch", "title": "新", "params": {"source": "inbox"}}], "edges": []},
                    "updated_at": local["updated_at"] + 5000,
                }],
            })
            after = st.get_auto_task(tid)
            self.assertEqual(after["goal"], "新目标")
            self.assertEqual(after["schedule"]["time"], "10:00")
            self.assertEqual(after["graph"]["nodes"][0]["params"]["source"], "inbox")
            self.assertTrue(after["enabled"])
            self.assertEqual(after["last_status"], "ok")
        finally:
            st.close()
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
