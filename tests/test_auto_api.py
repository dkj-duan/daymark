"""自动化任务 API 契约。

钉住五件容易漂移的事：
- 任务的增删改查与调度校验（时间格式、星期范围）；
- 投递 header 的密钥掩码语义：输出只回 ***，留空/*** 保存时保持原值，
  显式 null 才删除（否则用户每次编辑都得重填 token）；
- 数据源预览不得吐出凭据表；
- 自动化自己的 AI 场景（ai.auto）五件套：DEFAULTS / ai_view / 保存 / 引擎读同一场景；
- 编译是后台 job：POST 拿 job_id、状态接口带分步进度、结果不落库、错误走状态。
"""
import json
import os
import pathlib
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_http import Fixture
from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class AutoApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = Fixture()
        cls.fx.start()

    @classmethod
    def tearDownClass(cls):
        cls.fx.stop()

    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.storage = Storage(self.db_path)
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        try:
            os.unlink(self.db_path)
        except OSError:
            pass

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def _create(self, **overrides):
        body = {"name": "每日开发周报", "goal": "汇总今天的开发进展",
                "schedule": {"kind": "daily", "time": "22:00"}}
        body.update(overrides)
        _, data = self.call("POST", "/api/auto/tasks/save", body)
        return data["task"]

    def test_check_reads_only_local_fetch_and_never_overwrites(self):
        # 测试数据库直接位于系统 TEMP，另建一个真实可写、未受保护的输出目录。
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder:
            path = pathlib.Path(folder) / "keep.txt"
            path.write_text("original", encoding="utf-8")
            graph = {"nodes": [
                {"id": "a", "type": "local_fetch", "params": {"source": "sqlite", "sql": "SELECT 123456789"}},
                {"id": "b", "type": "save_file", "params": {"path": str(path)}},
                {"id": "c", "type": "notify", "params": {"content_mode": "fixed", "content": "demo"}},
            ], "edges": [{"from": "a", "to": "b"}]}
            with mock.patch("vigil.auto_engine._exec_notify") as notify:
                _, result = self.call("POST", "/api/auto/check", {"graph": graph})
            notify.assert_not_called()
            self.assertTrue(result["ok"])
            self.assertEqual(path.read_text(encoding="utf-8"), "original")
            self.assertNotIn("123456789", str(result))
            self.assertEqual(self.storage.list_auto_runs(), [])

    def test_check_invalid_fields_without_network(self):
        graph = {"nodes": [{"id": "x", "type": "http_fetch", "params": {"url": "invalid"}},
                           {"id": "s", "type": "save_file", "params": {}}]}
        with mock.patch("vigil.auto_engine._exec_http") as request:
            _, result = self.call("POST", "/api/auto/check", {"graph": graph})
        request.assert_not_called()
        self.assertFalse(result["ok"])
        self.assertEqual([c["status"] for c in result["checks"]], ["failed", "failed"])

    def test_weekdays_and_indirect_cycle(self):
        a = self._create(schedule={"kind": "weekdays", "time": "18:15"})
        self.assertEqual(a["schedule"]["kind"], "weekdays")
        b = self._create(schedule={"kind": "chain", "task_id": a["id"]})
        with self.assertRaisesRegex(ApiError, "循环"):
            self._create(id=a["id"], schedule={"kind": "chain", "task_id": b["id"]})

    def test_generated_http_keeps_local_headers_only_on_same_url(self):
        for changed in (False, True):
            original = {"url": "https://example.org/a", "headers": "Authorization: local-secret"}
            base = {"nodes": [{"id": "api", "type": "http_fetch", "params": original}]}
            target = "https://example.org/b" if changed else original["url"]
            graph = {"nodes": [{"id": "api", "type": "http_fetch", "params": {"url": target}}]}
            emit = {"id": "1", "function": {"name": "emit_graph", "arguments": json.dumps(graph)}}
            with mock.patch("vigil.reports.llm_tool_turn", side_effect=[
                    ({"tool_calls": [emit]}, None), ({"content": "候选方案"}, None)]) as turn, \
                    mock.patch("vigil.settings_contract.llm_config", return_value={"api_key": "stub"}):
                _, start = self.call("POST", "/api/auto/flow-chat", {
                    "mode": "generate", "base_graph": base,
                    "messages": [{"role": "user", "content": "更新接口"}]})
                result = self._poll_compile(start["job_id"])
            self.assertNotIn("local-secret", str(turn.call_args_list))
            params = result["graph"]["nodes"][0]["params"]
            self.assertEqual(params["headers"], "" if changed else original["headers"])

    def test_chat_stream_pause_resume_and_stop(self):
        for finish in ("resume", "stop", "expire"):
            waiting = threading.Event()
            release = threading.Event()
            consumed = threading.Event()

            def packets():
                for word in ("第一段", "第二段"):
                    delta = {"choices": [{"delta": {"content": word}}]}
                    yield ("data: " + json.dumps(delta)).encode()
                    if word == "第一段":
                        waiting.set()
                        release.wait(4)
                yield b"data: [DONE]"

            @contextmanager
            def response(base, config, body, timeout):
                self.assertTrue(body["stream"])
                tool_names = [t.get("function", {}).get("name") for t in (body.get("tools") or [])]
                self.assertNotIn("emit_graph", tool_names)
                try:
                    yield packets()
                finally:
                    consumed.set()

            with mock.patch("vigil.reports._open_chat", side_effect=response) as opened, \
                    mock.patch("vigil.settings_contract.llm_config", return_value={"api_key": "stub"}):
                _, start = self.call("POST", "/api/auto/flow-chat", {
                    "mode": "discuss", "messages": [{"role": "user", "content": "建议"}]})
                self.assertTrue(waiting.wait(3))
                job = start["job_id"]
                def control(action):
                    return self.call("POST", "/api/auto/flow-chat/control",
                                     {"job_id": job, "action": action})[1]
                with mock.patch("vigil.api.auto._PAUSE_SECONDS", 0.25 if finish == "expire" else 300):
                    self.assertTrue(control("pause")["paused"])
                release.set()
                self.assertFalse(consumed.wait(0.1))
                _, state = self.call("GET", "/api/auto/compile/status", query={"job_id": [job]})
                self.assertEqual(state["draft"], "第一段")
                self.assertTrue(state["paused"])
                if finish != "expire":
                    control(finish)
                self.assertTrue(consumed.wait(2))
                result = self._poll_compile(job)
                self.assertEqual(opened.call_count, 1)
                if finish == "resume":
                    self.assertEqual(result["reply"], "第一段第二段")
                else:
                    self.assertEqual(result["status"], "cancelled")
                    if finish == "expire":
                        self.assertIn("暂停超过", result["error"])
                    self.assertFalse(result["graph"])
                    self.assertEqual(len(self.storage.auto_chat_msgs(start["session_id"])), 1)

    def test_chat_status_subscription_reports_tool_progress_without_raw_arguments(self):
        waiting, release = threading.Event(), threading.Event()
        graph = {"nodes": [{"id": "source", "type": "local_fetch",
                            "params": {"source": "sqlite", "sql": "SELECT 235711"}}]}

        def packets():
            raw = json.dumps(graph)
            for section in (raw[:-1], raw[-1:]):
                tool = {"index": 0, "function": {"arguments": section}}
                if len(section) > 1:
                    tool["function"]["name"] = "emit_graph"
                yield ("data: " + json.dumps({"choices": [{"delta": {"tool_calls": [tool]}}]})).encode()
                waiting.set()
                release.wait(3)
            yield b"data: [DONE]"

        @contextmanager
        def response(base, config, body, timeout):
            if len(body["messages"]) == 2:
                yield packets()
            else:
                yield [b'data: {"choices":[{"delta":{"content":"done"}}]}', b'data: [DONE]']

        with mock.patch("vigil.reports._open_chat", side_effect=response), \
                mock.patch("vigil.settings_contract.llm_config", return_value={"api_key": "stub"}):
            _, start = self.call("POST", "/api/auto/flow-chat", {
                "mode": "generate", "messages": [{"role": "user", "content": "生成"}]})
            self.assertTrue(waiting.wait(3))
            job = start["job_id"]
            _, state = self.call("GET", "/api/auto/compile/status", query={"job_id": [job]})
            self.assertEqual(state["state"], "building")
            self.assertGreater(state["argument_chars"], 1)
            self.assertNotIn("235711", str(state))
            release.set()
            _, update = self.call("GET", "/api/auto/compile/status",
                                  query={"job_id": [job], "since": [str(state["revision"])]})
            self.assertGreater(update["revision"], state["revision"])
            result = self._poll_compile(job)
            self.assertEqual(result["reply"], "done")
            self.assertTrue(result["graph"]["nodes"])

    def test_file_excerpt_is_transient_and_does_not_trigger_local_fetch(self):
        graph = {"nodes": [{"id": "a", "type": "local_fetch",
                            "params": {"source": "sqlite", "sql": "SELECT 1"}}]}
        emit = {"id": "1", "function": {"name": "emit_graph", "arguments": json.dumps(graph)}}
        with mock.patch("vigil.reports.llm_tool_turn", side_effect=[
                ({"tool_calls": [emit]}, None), ({"content": "检查字段"}, None)]) as model, \
                mock.patch("vigil.settings_contract.llm_config", return_value={"api_key": "stub"}), \
                mock.patch("vigil.auto_engine.execute_graph") as execute:
            _, start = self.call("POST", "/api/auto/flow-chat", {
                "mode": "generate", "messages": [{"role": "user", "content": "分析样本"}],
                "files": [{"name": "demo.csv", "text": "sample-field-777"}]})
            result = self._poll_compile(start["job_id"])
        execute.assert_not_called()
        self.assertEqual(result["status"], "done")
        self.assertIn("sample-field-777", str(model.call_args_list[0].args[0]))
        self.assertNotIn("sample-field-777", str(self.storage.auto_chat_msgs(start["session_id"])))
        self.assertNotIn("sample-field-777", str(result))

    def test_chat_rejects_invalid_attachments_before_creation(self):
        for name, text in [("../test.txt", "demo"), (".env", "demo"), ("foo.txt", "a"*6001),
                           ("a.txt", "-----BEGIN PRIVATE KEY-----"), ("test.txt", "a\0b")]:
            with self.assertRaises(ApiError):
                self.call("POST", "/api/auto/flow-chat", {
                    "messages": [{"role": "user", "content": "分析"}],
                    "files": [{"name": name, "text": text}]})
        self.assertFalse(self.storage.auto_chat_list(None))

    def test_discussion_does_not_submit_or_read(self):
        with mock.patch("vigil.reports.llm_tool_turn", return_value=(
                {"content": "方案", "tool_calls": [{"function": {"name": "emit_graph"}}]}, None)) as turn, \
                mock.patch("vigil.settings_contract.llm_config", return_value={"api_key": "stub"}), \
                mock.patch("vigil.auto_engine.execute_graph") as execute:
            _, start = self.call("POST", "/api/auto/flow-chat", {
                "mode": "discuss", "messages": [{"role": "user", "content": "先不要开始执行"}]})
            result = self._poll_compile(start["job_id"])
        self.assertEqual(result["reply"], "方案")
        tool_names = [t["function"]["name"] for t in turn.call_args.kwargs["tools"]]
        self.assertNotIn("emit_graph", tool_names)
        self.assertIn("list_git_projects", tool_names)
        execute.assert_not_called()

    # ---------- CRUD ----------

    def test_create_list_get_update_delete(self):
        task = self._create()
        self.assertTrue(task["id"])
        self.assertEqual(task["name"], "每日开发周报")
        self.assertTrue(task["enabled"])
        self.assertEqual(task["schedule"], {"kind": "daily", "time": "22:00"})

        _, data = self.call("GET", "/api/auto/tasks")
        self.assertEqual(len(data["tasks"]), 1)

        _, data = self.call("GET", f"/api/auto/tasks/{task['id']}")
        self.assertEqual(data["task"]["goal"], "汇总今天的开发进展")

        self.call("POST", "/api/auto/tasks/save",
                  {"id": task["id"], "name": "改名了", "goal": "换个目标",
                   "schedule": {"kind": "weekly", "day": 4, "time": "18:30"}})
        _, data = self.call("GET", f"/api/auto/tasks/{task['id']}")
        self.assertEqual(data["task"]["name"], "改名了")
        self.assertEqual(data["task"]["schedule"],
                         {"kind": "weekly", "day": 4, "time": "18:30"})

        self.call("POST", "/api/auto/tasks/delete", {"id": task["id"]})
        _, data = self.call("GET", "/api/auto/tasks")
        self.assertEqual(data["tasks"], [])

    def test_toggle(self):
        task = self._create()
        self.call("POST", "/api/auto/tasks/toggle",
                  {"id": task["id"], "enabled": False})
        _, data = self.call("GET", f"/api/auto/tasks/{task['id']}")
        self.assertFalse(data["task"]["enabled"])
        self.assertEqual(self.storage.list_enabled_auto_tasks(), [])

    # ---------- 立即运行 ----------

    def test_manual_run_returns_run_id(self):
        """先落 run 行再返回 id：界面拿到就能立刻轮询执行步骤。"""
        task = self._create()
        with mock.patch.object(self.scheduler, "submit_auto_run") as submit:
            _, data = self.call("POST", "/api/auto/tasks/run", {"id": task["id"]})
        self.assertTrue(data["run_id"])
        submit.assert_called_once()
        run = self.storage.get_auto_run(data["run_id"])
        self.assertEqual(run["status"], "running")
        self.assertEqual(run["trigger"], "manual")

    def test_manual_run_rejects_concurrent(self):
        task = self._create()
        self.storage.start_auto_run(task["id"], "manual")   # 已有一条在跑
        with self.assertRaises(ApiError):
            self.call("POST", "/api/auto/tasks/run", {"id": task["id"]})

    def test_manual_run_allowed_on_disabled_task(self):
        """enabled 只管定时/链式自动触发——手动「立即运行」必须照常受理。
        （停用态点运行曾既不执行又不收尾 run 行，界面就永远卡在转圈。）"""
        task = self._create()
        self.call("POST", "/api/auto/tasks/toggle",
                  {"id": task["id"], "enabled": False})
        self.assertEqual(self.storage.list_enabled_auto_tasks(), [])
        with mock.patch.object(self.scheduler, "submit_auto_run") as submit:
            _, data = self.call("POST", "/api/auto/tasks/run", {"id": task["id"]})
        submit.assert_called_once()
        self.assertEqual(data["run_id"], submit.call_args[0][1])
        self.assertEqual(submit.call_args[0][2], "manual")

    def test_name_required_but_goal_optional(self):
        """goal 只是编译用的原始需求，任务本体是 graph，所以可以为空。"""
        with self.assertRaises(ApiError):
            self.call("POST", "/api/auto/tasks/save", {"goal": "x"})
        _, data = self.call("POST", "/api/auto/tasks/save", {"name": "只有名字"})
        self.assertTrue(data["task"]["id"])
        self.assertEqual(data["task"]["goal"], "")

    def test_oversized_goal_rejected(self):
        with self.assertRaises(ApiError):
            self.call("POST", "/api/auto/tasks/save",
                      {"name": "x", "goal": "字" * 3000})

    # ---------- 节点图 ----------

    def test_save_normalizes_graph(self):
        _, data = self.call("POST", "/api/auto/tasks/save", {
            "name": "带流程", "goal": "统计待办",
            "graph": {"nodes": [{"id": "n1", "type": "local_fetch",
                                 "params": {"source": "sqlite",
                                            "sql": "SELECT 1",
                                            "max_chars": 10 ** 9}}],
                      "edges": []}})
        node = data["task"]["graph"]["nodes"][0]
        self.assertLessEqual(node["params"]["max_chars"], 200_000)   # 已夹回
        self.assertEqual(node["params"]["since"], "7d")              # 已补默认

    def test_invalid_graph_rejected(self):
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/auto/tasks/save", {
                "name": "成环", "goal": "x",
                "graph": {"nodes": [{"id": "a", "type": "ai_generate"},
                                    {"id": "b", "type": "ai_generate"}],
                          "edges": [{"from": "a", "to": "b"},
                                    {"from": "b", "to": "a"}]}})
        self.assertIn("流程不合法", str(ctx.exception))

    def test_save_rejects_dangerous_shell_command(self):
        """危险命令在落图门就被拒——图存不进去，定时任务永远跑不到它。"""
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/auto/tasks/save", {
                "name": "危险任务", "goal": "x",
                "graph": {"nodes": [{"id": "n1", "type": "shell_run",
                                     "params": {"command": "rm -rf /"}}],
                          "edges": []}})
        self.assertIn("安全策略", str(ctx.exception))

    def test_save_allows_safe_shell_command(self):
        _, data = self.call("POST", "/api/auto/tasks/save", {
            "name": "构建任务", "goal": "跑构建",
            "graph": {"nodes": [{"id": "n1", "type": "shell_run",
                                 "params": {"command": "npm run build"}}],
                      "edges": []}})
        node = data["task"]["graph"]["nodes"][0]
        self.assertEqual(node["type"], "shell_run")
        self.assertEqual(node["params"]["timeout_sec"], 30)   # 默认已补

    def test_save_script_node_and_reject_dangerous_script(self):
        _, data = self.call("POST", "/api/auto/tasks/save", {
            "name": "脚本任务", "goal": "跑脚本",
            "graph": {"nodes": [{"id": "n1", "type": "script_run",
                                 "params": {"script": "print('ok')"}}],
                      "edges": []}})
        node = data["task"]["graph"]["nodes"][0]
        self.assertEqual(node["params"]["language"], "python")
        self.assertEqual(node["params"]["max_chars"], 8000)

        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/auto/tasks/save", {
                "name": "危险脚本", "goal": "x",
                "graph": {"nodes": [{"id": "n1", "type": "script_run",
                                     "params": {"script":
                                         "import shutil; shutil.rmtree('x')"}}],
                          "edges": []}})
        self.assertIn("安全策略", str(ctx.exception))

    def test_update_without_graph_keeps_existing_flow(self):
        """只改名字/调度时不该把画布清空——这是很容易踩的坑。"""
        task = self._create(graph={"nodes": [{"id": "n1", "type": "ai_generate",
                                              "params": {"prompt": "写"}}],
                                   "edges": []})
        self.assertEqual(len(task["graph"]["nodes"]), 1)
        self.call("POST", "/api/auto/tasks/save",
                  {"id": task["id"], "name": "改了名字", "goal": task["goal"],
                   "schedule": task["schedule"]})
        _, data = self.call("GET", f"/api/auto/tasks/{task['id']}")
        self.assertEqual(data["task"]["name"], "改了名字")
        self.assertEqual(len(data["task"]["graph"]["nodes"]), 1)

    def test_node_types_endpoint(self):
        _, data = self.call("GET", "/api/auto/node_types")
        keys = {t["type"] for t in data["types"]}
        self.assertEqual(keys, {"local_fetch", "ai_generate", "condition",
                                "shell_run", "ssh_exec", "script_run", "http_fetch",
                                "save_file", "notify",
                                "create_todo", "append_note", "write_inbox",
                                "transform", "foreach"})

    def test_compile_requires_goal(self):
        with self.assertRaises(ApiError):
            self.call("POST", "/api/auto/compile", {"goal": "  "})

    def _poll_compile(self, job_id: str, timeout: float = 5.0) -> dict:
        """等编译 job 收尾（mock 下毫秒级完成，5 秒是保险丝）。"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            _, data = self.call("GET", "/api/auto/compile/status",
                                query={"job_id": [job_id]})
            if data["status"] != "running":
                return data
            time.sleep(0.05)
        self.fail("编译 job 超时未结束")

    def test_compile_returns_graph_without_saving(self):
        from tests.test_auto_engine import _emit_graph
        msg = _emit_graph([{"id": "n1", "type": "ai_generate",
                            "params": {"prompt": "写周报"}}], notes="一步到位")
        with mock.patch("vigil.reports.llm_tool_turn", return_value=(msg, None)), \
                mock.patch("vigil.settings_contract.llm_config",
                           return_value={"api_key": "sk", "model": "m"}):
            _, data = self.call("POST", "/api/auto/compile",
                                {"goal": "帮我写周报"})
            self.assertIn("job_id", data)
            status = self._poll_compile(data["job_id"])

        self.assertEqual(status["status"], "done")
        self.assertEqual(len(status["graph"]["nodes"]), 1)
        self.assertEqual(status["notes"], "一步到位")
        # 分步进度：三步都在且都 ok——界面靠它画「进度和过程」
        titles = [s["title"] for s in status["steps"]]
        self.assertTrue(any("模型" in t for t in titles), titles)
        self.assertTrue(all(s["status"] == "ok" for s in status["steps"]),
                        status["steps"])
        self.assertEqual(self.storage.list_auto_tasks(), [])   # 没落库

    def test_compile_error_surfaces_via_status(self):
        """错误不许 HTTP 400 吞掉——job 状态里带回失败步骤与原因。"""
        with mock.patch("vigil.reports.llm_tool_turn",
                        return_value=(None, "连接超时")), \
                mock.patch("vigil.settings_contract.llm_config",
                           return_value={"api_key": "sk", "model": "m"}):
            _, data = self.call("POST", "/api/auto/compile", {"goal": "写周报"})
            status = self._poll_compile(data["job_id"])
        self.assertEqual(status["status"], "error")
        self.assertIn("连接超时", status["error"])
        self.assertTrue(any(s["status"] == "failed" for s in status["steps"]),
                        status["steps"])

    def test_compile_status_unknown_job_rejected(self):
        with self.assertRaises(ApiError):
            self.call("GET", "/api/auto/compile/status",
                      query={"job_id": ["nope"]})

    def test_compile_revise_sends_base_graph(self):
        """增量改图：base_graph 进模型提示词，产物仍不落库。"""
        from tests.test_auto_engine import _emit_graph
        base = {"nodes": [{"id": "n1", "type": "local_fetch",
                           "params": {"source": "git",
                                      "path": os.path.dirname(
                                          os.path.dirname(os.path.abspath(__file__))),
                                      "since": "3650d"}}],
                "edges": []}
        msg = _emit_graph(base["nodes"] + [
            {"id": "n2", "type": "ai_generate", "params": {"prompt": "写周报"}}],
            [{"from": "n1", "to": "n2"}], notes="已补生成节点")
        seen = {}

        def fake_turn(messages, cfg, **kw):
            seen["user"] = messages[-1]["content"]
            seen["system"] = messages[0]["content"]
            return msg, None

        with mock.patch("vigil.reports.llm_tool_turn", side_effect=fake_turn), \
                mock.patch("vigil.settings_contract.llm_config",
                           return_value={"api_key": "sk", "model": "m"}):
            _, data = self.call("POST", "/api/auto/compile",
                                {"goal": "后面接一个生成周报的节点",
                                 "base_graph": base})
            status = self._poll_compile(data["job_id"])

        self.assertEqual(status["status"], "done")
        self.assertEqual(len(status["graph"]["nodes"]), 2)
        self.assertIn("当前流程图", seen["user"])
        self.assertIn("n1", seen["user"])                 # 原图进了上下文
        self.assertIn("修改器", seen["system"])           # 用的是修改器提示词

    # ---------- 节点级：AI 填参 / 单步执行 ----------

    def test_flow_chat_job_returns_reply(self):
        """对话式编排：一轮 = 一个后台 job，status 带回复；空消息 400。"""
        with mock.patch("vigil.reports.llm_tool_turn",
                        return_value=({"role": "assistant",
                                       "content": "要统计哪个项目的提交？"}, None)), \
                mock.patch("vigil.settings_contract.llm_config",
                           return_value={"api_key": "sk", "model": "m"}):
            _, data = self.call("POST", "/api/auto/flow-chat",
                                {"messages": [{"role": "user",
                                               "content": "做一份周报"}],
                                 "name": "测试"})
            status = self._poll_compile(data["job_id"])
        self.assertEqual(status["status"], "done")
        self.assertIn("哪个项目", status["reply"])
        self.assertEqual(status["graph"], {})
        with self.assertRaises(ApiError):
            self.call("POST", "/api/auto/flow-chat", {"messages": []})

    def test_flow_chat_persists_session(self):
        """会话落库：user 消息随请求进库、助手回复在 job 收尾进库；
        GET /api/auto/chat 取得回；新对话另开一段；任务删除级联清掉。"""
        task = self._create()
        good = [{"id": "n1", "type": "local_fetch",
                 "params": {"source": "sqlite", "sql": "SELECT 1"}}]
        emit = {"role": "assistant", "content": None, "tool_calls": [{
            "id": "t1", "type": "function",
            "function": {"name": "emit_graph",
                         "arguments": json.dumps({"nodes": good, "edges": []},
                                                 ensure_ascii=False)}}]}
        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=[(emit, None),
                                     ({"role": "assistant",
                                       "content": "已加上取数节点"}, None)]), \
                mock.patch("vigil.settings_contract.llm_config",
                           return_value={"api_key": "sk", "model": "m"}):
            _, start = self.call("POST", "/api/auto/flow-chat",
                                 {"messages": [{"role": "user",
                                                "content": "做个取数流程"}],
                                  "task_id": task["id"], "name": "x"})
            self.assertTrue(start["session_id"])
            status = self._poll_compile(start["job_id"])
        self.assertEqual(status["status"], "done")
        _, d = self.call("GET", "/api/auto/chat",
                         query={"task_id": [str(task["id"])]})
        self.assertEqual(d["session"]["id"], start["session_id"])
        self.assertEqual([m["role"] for m in d["messages"]], ["user", "assistant"])
        self.assertTrue(d["messages"][1]["applied"])       # 出了图
        self.assertIn("取数节点", d["messages"][1]["content"])
        # 再聊一轮（只回文本不交图也要落库），仍归同一会话
        history = ([{"role": m["role"], "content": m["content"]}
                    for m in d["messages"]]
                   + [{"role": "user", "content": "再改改"}])
        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=[({"role": "assistant",
                                       "content": "你想怎么改？"}, None),
                                     ({"role": "assistant",
                                       "content": "好吧我直接改"}, None)]), \
                mock.patch("vigil.settings_contract.llm_config",
                           return_value={"api_key": "sk", "model": "m"}):
            _, start2 = self.call("POST", "/api/auto/flow-chat",
                                  {"messages": history,
                                   "session_id": start["session_id"],
                                   "task_id": task["id"]})
            self._poll_compile(start2["job_id"])
        _, d2 = self.call("GET", "/api/auto/chat",
                          query={"task_id": [str(task["id"])]})
        self.assertEqual(len(d2["messages"]), 4)           # 同一会话续着记
        # 新对话另开一段；删任务时两段会话一起清掉
        _, nw = self.call("POST", "/api/auto/chat/new", {"task_id": task["id"]})
        self.assertNotEqual(nw["session_id"], start["session_id"])
        self.call("POST", "/api/auto/tasks/delete", {"id": task["id"]})
        _, d3 = self.call("GET", "/api/auto/chat",
                          query={"task_id": [str(task["id"])]})
        self.assertIsNone(d3["session"])
        self.assertEqual(d3["messages"], [])

    def test_chat_history_switches_sessions(self):
        """会话历史回看（2026-10 真实反馈「会话历史怎么看不到了」）：
        「新对话」留下的空段 updated_at 更大，不许当默认落点盖掉有内容的旧段；
        GET /api/auto/chats 列全部会话（条数 + 首句摘要）；
        GET /api/auto/chat 带 session_id 可精确载入，跨任务归属拒绝。"""
        task = self._create()
        s_old = self.storage.auto_chat_create(task["id"])
        self.storage.auto_chat_add(s_old, "user", "帮我做个每天跑的流程")
        self.storage.auto_chat_add(s_old, "assistant", "好的，方案如下")
        _, nw = self.call("POST", "/api/auto/chat/new", {"task_id": task["id"]})
        s_new = nw["session_id"]
        _, d = self.call("GET", "/api/auto/chat", query={"task_id": [str(task["id"])]})
        self.assertEqual(d["session"]["id"], s_old)        # 空的新段不抢落点
        self.assertEqual(len(d["messages"]), 2)
        _, ls = self.call("GET", "/api/auto/chats", query={"task_id": [str(task["id"])]})
        by = {s["id"]: s for s in ls["sessions"]}
        self.assertEqual(set(by), {s_old, s_new})
        self.assertEqual(by[s_old]["msg_count"], 2)
        self.assertEqual(by[s_new]["msg_count"], 0)
        self.assertIn("每天跑", by[s_old]["excerpt"])
        self.assertIsNone(by[s_new]["excerpt"])
        _, one = self.call("GET", "/api/auto/chat",
                           query={"task_id": [str(task["id"])],
                                  "session_id": [str(s_new)]})
        self.assertEqual(one["session"]["id"], s_new)      # 显式选空段也拿得到
        self.assertEqual(one["messages"], [])
        other = self._create(name="另一个任务")
        with self.assertRaises(ApiError):                  # 跨任务载入被拒
            self.call("GET", "/api/auto/chat",
                      query={"task_id": [str(other["id"])],
                             "session_id": [str(s_old)]})
        # 全是空会话时回落最近那条——「新对话后接着聊」的行为不变
        self.storage._execute("DELETE FROM auto_chat_msgs WHERE session_id = ?",
                              (s_old,))
        _, d2 = self.call("GET", "/api/auto/chat", query={"task_id": [str(task["id"])]})
        self.assertEqual(d2["session"]["id"], s_new)

    def test_node_generate_requires_hint(self):
        with self.assertRaises(ApiError):
            self.call("POST", "/api/auto/node-generate",
                      {"type": "script_run", "hint": "  "})

    def test_node_generate_fills_params(self):
        with mock.patch("vigil.reports.llm_call",
                        return_value=('{"command": "echo hi", '
                                      '"max_chars": 99999999, "junk": 1}', None)), \
                mock.patch("vigil.settings_contract.llm_config",
                           return_value={"api_key": "sk", "model": "m"}):
            _, data = self.call("POST", "/api/auto/node-generate", {
                "type": "shell_run", "hint": "echo hi",
                "upstream": [{"type": "local_fetch", "title": "取数",
                              "params": {"path": "F:/code/x"}}]})
        self.assertEqual(data["params"]["command"], "echo hi")
        self.assertLessEqual(data["params"]["max_chars"], 200_000)
        self.assertNotIn("junk", data["params"])

    def test_run_node_single_step_without_persisting(self):
        graph = {"nodes": [{"id": "n1", "type": "shell_run",
                            "params": {"command": "echo step-ok"}}]}
        _, data = self.call("POST", "/api/auto/run-node",
                            {"graph": graph, "target_id": "n1"})
        self.assertEqual(data["status"], "ok")
        self.assertIn("step-ok", data["output"])
        self.assertEqual(len(data["steps"]), 1)
        self.assertEqual(data["steps"][0]["status"], "ok")
        # 调试试跑不落库：执行记录里不该多行
        self.assertEqual(self.storage.list_auto_runs(), [])

    def test_run_node_rejects_unknown_target(self):
        graph = {"nodes": [{"id": "n1", "type": "shell_run",
                            "params": {"command": "echo x"}}]}
        _, data = self.call("POST", "/api/auto/run-node",
                            {"graph": graph, "target_id": "nope"})
        self.assertEqual(data["status"], "failed")
        self.assertIn("节点不存在", data["error"])

    # ---------- 孤儿 running 收尾（进程死掉后的僵尸行） ----------

    def test_interrupted_runs_closed_on_startup(self):
        """上次进程死掉留下的 running 行必须启动时收尾——否则界面永远
        「执行中」，再点「立即运行」还会 409（真实踩过）。"""
        task = self._create()
        run_id = self.storage.start_auto_run(task["id"], "manual")
        self.assertEqual(self.storage.mark_interrupted_runs(), 1)

        run = self.storage.get_auto_run(run_id)
        self.assertEqual(run["status"], "failed")
        self.assertIn("中断", run["error"])
        self.assertGreater(run["finished_at"], 0)
        # 任务状态同步收尾 + 幂等（第二次没有新孤儿）
        self.assertEqual(self.storage.get_auto_task(task["id"])["last_status"],
                         "failed")
        self.assertEqual(self.storage.mark_interrupted_runs(), 0)

    # ---------- 调度校验 ----------

    def test_schedule_validation(self):
        with self.assertRaises(ApiError):
            self._create(schedule={"kind": "hourly", "time": "09:00"})
        with self.assertRaises(ApiError):
            self._create(schedule={"kind": "daily", "time": "9:00"})
        with self.assertRaises(ApiError):
            self._create(schedule={"kind": "daily", "time": "25:00"})
        with self.assertRaises(ApiError):
            self._create(schedule={"kind": "weekly", "day": 7, "time": "09:00"})
        with self.assertRaises(ApiError):
            self._create(schedule={"kind": "interval", "hours": 0})
        with self.assertRaises(ApiError):
            self._create(schedule={"kind": "interval", "hours": 73})
        # 不传 time 时落到默认 09:00，不算错
        task = self._create(schedule={"kind": "daily"})
        self.assertEqual(task["schedule"]["time"], "09:00")
        task = self._create(schedule={"kind": "interval", "hours": 6})
        self.assertEqual(task["schedule"], {"kind": "interval", "hours": 6})

    # ---------- 投递密钥掩码 ----------

    def test_deliver_header_masked_on_read(self):
        task = self._create(deliver={
            "type": "http", "url": "https://example.com/hook", "method": "POST",
            "headers": {"X-Token": "super-secret", "X-Empty": ""}})
        self.assertEqual(task["deliver"]["headers"]["X-Token"], "***")
        self.assertNotIn("super-secret", repr(task))

    def test_deliver_header_kept_when_blank(self):
        """留空或回传 *** 表示保持原值——用户改 URL 时不必重填 token。"""
        task = self._create(deliver={
            "type": "http", "url": "https://a.example/hook", "method": "POST",
            "headers": {"X-Token": "super-secret"}})
        self.call("POST", "/api/auto/tasks/save", {
            "id": task["id"], "name": task["name"], "goal": task["goal"],
            "schedule": task["schedule"],
            "deliver": {"type": "http", "url": "https://b.example/hook",
                        "headers": {"X-Token": "***"}}})
        stored = self.storage.get_auto_task(task["id"])["deliver"]
        self.assertEqual(stored["url"], "https://b.example/hook")
        self.assertEqual(stored["headers"]["X-Token"], "super-secret")

    def test_deliver_header_explicit_null_deletes(self):
        task = self._create(deliver={
            "type": "http", "url": "https://a.example/hook",
            "headers": {"X-Token": "super-secret"}})
        self.call("POST", "/api/auto/tasks/save", {
            "id": task["id"], "name": task["name"], "goal": task["goal"],
            "schedule": task["schedule"],
            "deliver": {"headers": {"X-Token": None}}})
        stored = self.storage.get_auto_task(task["id"])["deliver"]
        self.assertEqual(stored["headers"], {})

    def test_deliver_notify_mode_sanitized(self):
        """跑完通知档位：非法值回落 failure（失败才提醒），合法值原样保留。"""
        task = self._create(deliver={"notify": "always"})
        self.assertEqual(
            self.storage.get_auto_task(task["id"])["deliver"]["notify"], "always")
        self.call("POST", "/api/auto/tasks/save", {
            "id": task["id"], "name": task["name"], "goal": task["goal"],
            "schedule": task["schedule"], "deliver": {"notify": "总是"}})
        self.assertEqual(
            self.storage.get_auto_task(task["id"])["deliver"]["notify"], "failure")

    def test_run_with_resume_marks_trigger_and_validates_owner(self):
        task = self._create(graph={"nodes": [{"id": "n1", "type": "shell_run",
                                              "params": {"command": "echo x"}}],
                                   "edges": []})
        prev = self.storage.start_auto_run(task["id"], "manual")
        self.storage.finish_auto_run(prev, "failed", steps=[], error="上次挂了")
        with mock.patch.object(self.scheduler, "submit_auto_run") as submit:
            _, data = self.call("POST", "/api/auto/tasks/run",
                                {"id": task["id"], "resume_run_id": prev})
        self.assertEqual(
            self.storage.get_auto_run(data["run_id"])["trigger"], "resume")
        self.assertEqual(submit.call_args.kwargs.get("resume_run_id"), prev)

        # 收尾本次 run，免得下面的调用先撞上 409
        self.storage.finish_auto_run(data["run_id"], "ok", steps=[])
        other = self._create(name="别的任务")
        foreign = self.storage.start_auto_run(other["id"], "manual")
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/auto/tasks/run",
                      {"id": task["id"], "resume_run_id": foreign})
        self.assertIn("不存在", str(ctx.exception))   # 归属校验（不是 409）

    # ---------- 数据源预览 ----------

    def test_chain_schedule_validation(self):
        """链式调度：必须指向上游任务，且不能引用自己或不存在/将来才建的任务。"""
        with self.assertRaises(ApiError):
            self._create(schedule={"kind": "chain"})                 # 缺 task_id
        with self.assertRaises(ApiError):
            self._create(name="x",
                         schedule={"kind": "chain", "task_id": 424242})
        other = self._create(name="上游任务")
        task = self._create(name="下游任务",
                            schedule={"kind": "chain", "task_id": other["id"]})
        self.assertEqual(task["schedule"],
                         {"kind": "chain", "task_id": other["id"]})
        with self.assertRaises(ApiError):                            # 自己引用自己
            self.call("POST", "/api/auto/tasks/save",
                      {"id": other["id"], "name": other["name"],
                       "schedule": {"kind": "chain", "task_id": other["id"]}})

    def test_tasks_payload_carries_health_stats(self):
        task = self._create()
        run_id = self.storage.start_auto_run(task["id"], "manual")
        self.storage.finish_auto_run(run_id, "ok", steps=[], output_md="x")
        _, data = self.call("GET", "/api/auto/tasks")
        stats = data["tasks"][0]["stats"]
        self.assertEqual(stats["runs"], 1)
        self.assertEqual(stats["ok_rate"], 100)
        self.assertIn("avg_ms", stats)
        self.assertIn("repairs", stats)

    def test_apply_repair_fixes_graph_params(self):
        """自愈固化：只回写带 fixed_params 标记的节点，参数照常过归一。"""
        task = self._create(graph={"nodes": [{"id": "n1",
                                              "type": "local_fetch",
                                              "params": {"source": "sqlite",
                                                         "sql": "SELECT * FROM nope"}}],
                                   "edges": []})
        run_id = self.storage.start_auto_run(task["id"], "manual")
        self.storage.save_auto_run_steps(run_id, [
            {"node_id": "n1", "title": "取数", "status": "ok",
             "fixed_params": {"source": "sqlite",
                              "sql": "SELECT title FROM todos",
                              "max_chars": 5000}}])
        _, data = self.call("POST", "/api/auto/tasks/apply-repair",
                            {"run_id": run_id})
        self.assertEqual(data["applied"], 1)
        node = data["task"]["graph"]["nodes"][0]
        self.assertEqual(node["params"]["sql"], "SELECT title FROM todos")
        self.assertLessEqual(node["params"]["max_chars"], 200_000)

        # 没有可固化内容 → 400
        run_id2 = self.storage.start_auto_run(task["id"], "manual")
        with self.assertRaises(ApiError):
            self.call("POST", "/api/auto/tasks/apply-repair",
                      {"run_id": run_id2})

    def test_apply_repair_unknown_run(self):
        with self.assertRaises(ApiError):
            self.call("POST", "/api/auto/tasks/apply-repair", {"run_id": 424242})

    def test_sources_preview_hides_credential_tables(self):
        _, data = self.call("GET", "/api/auto/sources")
        source = data["sources"][0]
        self.assertEqual(source["type"], "sqlite")
        self.assertIn("todos", source["tables"])
        self.assertNotIn("settings", source["tables"])

    # ---------- 执行记录 ----------

    def test_runs_list_and_detail(self):
        task = self._create()
        run_id = self.storage.start_auto_run(task["id"], "manual")
        self.storage.save_auto_run_steps(run_id, [
            {"title": "查询数据", "detail": "SELECT ...", "result": "5 行"}])
        self.storage.finish_auto_run(run_id, "ok", steps=[
            {"title": "查询数据", "detail": "SELECT ...", "result": "5 行"}],
            output_md="# 报告", deliver_ok=True, deliver_msg="HTTP 200")

        _, data = self.call("GET", "/api/auto/runs",
                            query={"task_id": [str(task["id"])]})
        self.assertEqual(len(data["runs"]), 1)
        self.assertEqual(data["runs"][0]["step_count"], 1)
        self.assertEqual(data["runs"][0]["steps"], [])   # 列表不带步骤正文

        _, data = self.call("GET", f"/api/auto/runs/{run_id}")
        self.assertEqual(data["run"]["steps"][0]["title"], "查询数据")
        self.assertTrue(data["run"]["deliver_ok"])
        self.assertEqual(data["run"]["output_md"], "# 报告")

    def test_delete_task_removes_runs(self):
        task = self._create()
        run_id = self.storage.start_auto_run(task["id"], "manual")
        self.call("POST", "/api/auto/tasks/delete", {"id": task["id"]})
        self.assertIsNone(self.storage.get_auto_run(run_id))

    # ---------- AI 场景（设置 → AI 设置 → 自动化 AI） ----------

    def test_auto_ai_scene_contract(self):
        """auto 场景五件套：DEFAULTS / ai_view / llm_config / 保存 / 读回。"""
        from vigil.settings_contract import DEFAULTS, ai_view, llm_config
        self.assertIn("auto", DEFAULTS["ai"])
        v = ai_view(DEFAULTS["ai"])
        self.assertEqual(v["auto"]["max_tokens"], 4000)
        self.assertEqual(v["auto"]["temperature"], -1)
        cfg = llm_config(self.storage, "auto")
        self.assertIn("api_key", cfg)
        self.assertTrue(cfg["enabled"])          # 非 report 口径：有 key 即可用

        self.call("POST", "/api/settings", {"ai": {"auto": {
            "model": "auto-model", "system_extra": "只汇总 vigil 项目",
            "temperature": 0.7, "max_tokens": 8000}}})
        _, data = self.call("GET", "/api/settings")
        scene = data["ai"]["auto"]
        self.assertEqual(scene["model"], "auto-model")
        self.assertEqual(scene["system_extra"], "只汇总 vigil 项目")
        self.assertEqual(scene["temperature"], 0.7)
        self.assertEqual(scene["max_tokens"], 8000)

    def test_auto_ai_scene_clamped_and_persistent(self):
        """越界值钳到区间；未提交的场景在保存后保持原值（不被清空）。"""
        self.call("POST", "/api/settings", {"ai": {"auto": {
            "temperature": 9.9, "max_tokens": 1, "model": "m1"}}})
        _, data = self.call("GET", "/api/settings")
        self.assertEqual(data["ai"]["auto"]["temperature"], 1.5)
        self.assertEqual(data["ai"]["auto"]["max_tokens"], 256)

        self.call("POST", "/api/settings", {"ai": {"notes": {"temperature": 0.3}}})
        _, data = self.call("GET", "/api/settings")
        self.assertEqual(data["ai"]["auto"]["model"], "m1")   # 未提交场景不丢

    def test_graph_size_limits_setting_and_gate(self):
        """节点/连线数量上限走设置（0 = 内置 30/60，硬顶 200/400）：
        保存钳制 → 读回 → graph_limits 生效 → 新图落库被拦（报错数字跟着设置）
        → 存量图在执行侧不卡（事后调小上限不该让已保存的任务跑不动）。"""
        from vigil import auto_engine
        self.assertEqual(auto_engine.graph_limits(self.storage), (30, 60))

        self.call("POST", "/api/settings", {"ai": {"auto": {
            "max_nodes": 5000, "max_edges": 9000}}})
        _, data = self.call("GET", "/api/settings")
        self.assertEqual(data["ai"]["auto"]["max_nodes"], auto_engine.HARD_MAX_NODES)
        self.assertEqual(data["ai"]["auto"]["max_edges"], auto_engine.HARD_MAX_EDGES)
        self.assertEqual(auto_engine.graph_limits(self.storage),
                         (auto_engine.HARD_MAX_NODES, auto_engine.HARD_MAX_EDGES))
        self.call("POST", "/api/settings", {"ai": {"auto": {
            "max_nodes": 80, "max_edges": 150}}})
        self.assertEqual(auto_engine.graph_limits(self.storage), (80, 150))
        self.call("POST", "/api/settings", {"ai": {"auto": {
            "max_nodes": 0, "max_edges": 0}}})
        self.assertEqual(auto_engine.graph_limits(self.storage), (30, 60))

        nodes = [{"id": f"n{i}", "type": "local_fetch",
                  "params": {"source": "sqlite", "sql": "SELECT 1"}}
                 for i in range(3)]
        graph = {"nodes": nodes, "edges": []}
        self.call("POST", "/api/settings", {"ai": {"auto": {"max_nodes": 2}}})
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/auto/tasks/save",
                      {"name": "超限图", "goal": "g", "graph": graph,
                       "schedule": {"kind": "daily", "time": "22:00"}})
        self.assertIn("不能超过 2 个", ctx.exception.message)

        # 上限 30 时存下三节点图，再调回 2：执行侧照样跑
        self.call("POST", "/api/settings", {"ai": {"auto": {"max_nodes": 30}}})
        _, saved = self.call("POST", "/api/auto/tasks/save",
                             {"name": "三个节点", "goal": "g", "graph": graph,
                              "schedule": {"kind": "daily", "time": "22:00"}})
        self.call("POST", "/api/settings", {"ai": {"auto": {"max_nodes": 2}}})
        outcome = auto_engine.execute_graph(self.storage, saved["task"]["graph"],
                                            dry_run=True)
        self.assertNotIn("不合法", str(outcome.get("error") or ""))


class AutoPagePayloadContractTest(unittest.TestCase):
    """前端 payload 的文本契约：任务级新字段必须真的发给后端。

    与 SettingsPage 的 payload 契约同一套路——漏了就是「保存后还是旧值」，
    后端测试全绿也发现不了（auto 的 deliver.notify / resume_run_id 都属这类）。
    """

    PAGE = (pathlib.Path(__file__).resolve().parent.parent
            / "frontend" / "src" / "pages" / "AutoPage.jsx")
    FEATURES = PAGE.parents[1] / "features" / "auto"

    def test_save_payload_sends_deliver_notify(self):
        src = self.PAGE.read_text(encoding="utf-8")
        self.assertIn("deliver: { notify:", src,
                      "跑完提醒档位没进保存 payload（改了保存不上）")

    def test_run_payload_sends_resume_run_id(self):
        src = self.PAGE.read_text(encoding="utf-8")
        self.assertIn("resume_run_id", src,
                      "失败续跑的 resume_run_id 没进运行 payload")

    def test_payload_sends_interval_schedule_and_base_graph(self):
        src = self.PAGE.read_text(encoding="utf-8")
        self.assertIn("interval", src,
                      "间隔调度没进前端（保存不上 interval）")
        self.assertIn("base_graph", src,
                      "增量改图的 base_graph 没进编译 payload")

    def test_payload_covers_chain_and_apply_repair(self):
        src = self.PAGE.read_text(encoding="utf-8")
        self.assertIn("chain", src,
                      "链式调度没进前端（保存不上 chain）")
        self.assertIn("apply-repair", src,
                      "自愈固化的 apply-repair 调用没进前端")
        stream = (self.FEATURES / "useFlowStream.js").read_text(encoding="utf-8")
        self.assertIn("useFlowStream(message)", src)
        self.assertIn("/api/auto/flow-chat/control", stream)
        self.assertIn("api('POST', '/api/auto/flow-chat',", stream,
                      "对话式编排的 flow-chat 调用没进前端")

    def test_payload_covers_chat_history_switching(self):
        """历史会话回看的接线：列表接口 + 按 session_id 载入，缺一旧会话就找不回。"""
        src = self.PAGE.read_text(encoding="utf-8")
        dock = (self.FEATURES / "ChatDock.jsx").read_text(encoding="utf-8")
        self.assertIn("onOpen={openChatSession}", src)
        self.assertIn("/api/auto/chats", dock,
                      "历史会话列表没接线（新对话后旧会话没入口回看）")
        self.assertIn("session_id=${sid}", src,
                      "按 session_id 载入指定会话没接线（切不回历史段）")


if __name__ == "__main__":
    unittest.main()
