"""自动化任务引擎的契约：编译（自然语言 → 图）与执行（图 → 结果）。

钉住四件事：

1. **编译产出的图是可执行的**——类型合法、参数齐全、坐标已排布，且**不落库**
   （必须先让人看过再保存）；
2. **执行严格按图跑**——节点顺序来自拓扑排序，上游产出原样喂给下游，
   不再由模型临场决定查什么；
3. **逐节点留痕**——每个节点一条记录（状态 / 输入 / 产出 / 耗时 / 错误），
   失败时错误必须可见，绝不静默；
4. **安全边界真的生效**——敏感路径拒读、写 SQL 被拒、AI 节点缺 Key 报错。
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import auto_engine as E
from vigil import auto_graph as G
from vigil.storage import Storage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LLM_CFG = {"api_key": "sk-test", "model": "test-model", "base_url": "http://x"}


def _emit_graph(nodes, edges=None, notes="ok") -> dict:
    return {"role": "assistant", "content": None, "tool_calls": [{
        "id": "c1", "type": "function",
        "function": {"name": "emit_graph", "arguments": json.dumps(
            {"nodes": nodes, "edges": edges or [], "notes": notes},
            ensure_ascii=False)}}]}


class EngineTestBase(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.storage = Storage(self.db_path)
        self.workdir = tempfile.mkdtemp(prefix="vigil-auto-")

    def tearDown(self):
        self.storage.close()
        shutil.rmtree(self.workdir, ignore_errors=True)
        try:
            os.unlink(self.db_path)
        except OSError:
            pass

    def write_file(self, name, text):
        path = os.path.join(self.workdir, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    def make_task(self, graph):
        task_id = self.storage.add_auto_task(
            "测试任务", "目标", graph=G.normalize(graph))
        return self.storage.get_auto_task(task_id)

    def llm(self, text="AI 产出正文"):
        return mock.patch("vigil.reports.llm_call", return_value=(text, None))

    def llm_tool(self, msg):
        return mock.patch("vigil.reports.llm_tool_turn", return_value=(msg, None))

    def cfg(self):
        return mock.patch("vigil.settings_contract.llm_config",
                          return_value=dict(LLM_CFG))


# ==================== 编译 ====================


class CompileTest(EngineTestBase):
    def test_returns_layouted_executable_graph(self):
        msg = _emit_graph(
            [{"id": "n1", "type": "local_fetch",
              "params": {"source": "git", "path": ROOT, "since": "7d"}},
             {"id": "n2", "type": "ai_generate", "params": {"prompt": "写周报"}}],
            [{"from": "n1", "to": "n2"}], notes="先取提交再生成")
        with self.llm_tool(msg), self.cfg():
            result = E.compile_graph(self.storage, "帮我写周报", name="周报")

        self.assertEqual(result["error"], "")
        self.assertEqual(result["notes"], "先取提交再生成")
        graph = result["graph"]
        # 坐标由拓扑序算出来，不是让模型随便给的
        by_id = {n["id"]: n for n in graph["nodes"]}
        self.assertLess(by_id["n1"]["x"], by_id["n2"]["x"])
        # 参数已按注册表补齐
        self.assertEqual(by_id["n1"]["params"]["author"], "")
        self.assertEqual(G.topo_order(graph), ["n1", "n2"])

    def test_does_not_write_to_database(self):
        """编译只是预览——没点保存前不该产生任务。"""
        msg = _emit_graph([{"id": "n1", "type": "ai_generate",
                            "params": {"prompt": "x"}}])
        with self.llm_tool(msg), self.cfg():
            E.compile_graph(self.storage, "随便写点什么")
        self.assertEqual(self.storage.list_auto_tasks(), [])

    def test_empty_goal_rejected(self):
        result = E.compile_graph(self.storage, "   ")
        self.assertIn("描述", result["error"])

    def test_missing_key_rejected(self):
        with mock.patch("vigil.settings_contract.llm_config",
                        return_value={"api_key": ""}):
            result = E.compile_graph(self.storage, "帮我写周报")
        self.assertIn("AI 设置", result["error"])

    def test_llm_error_surfaces(self):
        with mock.patch("vigil.reports.llm_tool_turn",
                        return_value=(None, "连接超时")), self.cfg():
            result = E.compile_graph(self.storage, "帮我写周报")
        self.assertIn("连接超时", result["error"])

    def test_no_tool_call_surfaces(self):
        with mock.patch("vigil.reports.llm_tool_turn",
                        return_value=({"role": "assistant", "content": "我做不到"}, None)), \
                self.cfg():
            result = E.compile_graph(self.storage, "帮我写周报")
        self.assertIn("有效的流程", result["error"])

    def test_bad_json_arguments_surfaces(self):
        msg = {"role": "assistant", "content": None, "tool_calls": [{
            "id": "c1", "type": "function",
            "function": {"name": "emit_graph", "arguments": "{不是 JSON"}}]}
        with self.llm_tool(msg), self.cfg():
            result = E.compile_graph(self.storage, "帮我写周报")
        self.assertIn("JSON", result["error"])

    # ---------- arguments 容错（模型画蛇添足的三种真实形态） ----------

    def _args_msg(self, arguments: str) -> dict:
        return {"role": "assistant", "content": None, "tool_calls": [{
            "id": "c1", "type": "function",
            "function": {"name": "emit_graph", "arguments": arguments}}]}

    def _graph_json(self) -> str:
        return json.dumps({"nodes": [{"id": "a", "type": "ai_generate",
                                      "params": {"prompt": "写周报"}}],
                           "edges": []}, ensure_ascii=False)

    def test_trailing_junk_after_graph_tolerated(self):
        """真实失败：json.loads 报 Extra data——图本体在 2725 字符处已完整，
        模型又在后面追加了说明文字。不该整单判死。"""
        msg = self._args_msg(self._graph_json() + "，以上是编排结果，请确认")
        with self.llm_tool(msg), self.cfg():
            result = E.compile_graph(self.storage, "帮我写周报")
        self.assertEqual(result["error"], "")
        self.assertEqual(len(result["graph"]["nodes"]), 1)

    def test_duplicated_graph_json_uses_first(self):
        msg = self._args_msg(self._graph_json() + "\n" + self._graph_json())
        with self.llm_tool(msg), self.cfg():
            result = E.compile_graph(self.storage, "帮我写周报")
        self.assertEqual(result["error"], "")
        self.assertEqual(len(result["graph"]["nodes"]), 1)

    def test_code_fenced_arguments_tolerated(self):
        msg = self._args_msg("```json\n" + self._graph_json() + "\n```")
        with self.llm_tool(msg), self.cfg():
            result = E.compile_graph(self.storage, "帮我写周报")
        self.assertEqual(result["error"], "")
        self.assertEqual(len(result["graph"]["nodes"]), 1)

    def test_nodes_object_found_after_earlier_value(self):
        # 第一段是别的字段、真正的图在后面：逐段取值要能找过去
        msg = self._args_msg('{"notes": "先说了句话"} ' + self._graph_json())
        with self.llm_tool(msg), self.cfg():
            result = E.compile_graph(self.storage, "帮我写周报")
        self.assertEqual(result["error"], "")
        self.assertEqual(len(result["graph"]["nodes"]), 1)

    def test_invalid_graph_from_ai_surfaces(self):
        msg = _emit_graph([{"id": "a", "type": "ai_generate", "params": {}},
                           {"id": "b", "type": "ai_generate", "params": {}}],
                          [{"from": "a", "to": "b"}, {"from": "b", "to": "a"}])
        with self.llm_tool(msg), self.cfg():
            result = E.compile_graph(self.storage, "帮我写周报")
        self.assertIn("不合法", result["error"])


# ==================== 执行：取数节点 ====================


class FetchNodeTest(EngineTestBase):
    def test_sqlite_node_returns_rows(self):
        self.storage.add_todo("写文档")
        task = self.make_task({"nodes": [{
            "id": "n1", "type": "local_fetch", "title": "查待办",
            "params": {"source": "sqlite",
                       "sql": "SELECT title FROM todos ORDER BY id"}}]})
        result = E.run_task(self.storage, task, trigger="manual")

        self.assertEqual(result["status"], "ok")
        self.assertIn("写文档", result["output_md"])

    def test_sqlite_write_is_rejected(self):
        task = self.make_task({"nodes": [{
            "id": "n1", "type": "local_fetch",
            "params": {"source": "sqlite", "sql": "DELETE FROM todos"}}]})
        result = E.run_task(self.storage, task)

        self.assertEqual(result["status"], "failed")
        self.assertIn("拒绝", result["error"])

    def test_file_node_reads_text(self):
        path = self.write_file("notes.md", "第一行\n第二行")
        task = self.make_task({"nodes": [{
            "id": "n1", "type": "local_fetch",
            "params": {"source": "file", "path": path}}]})
        result = E.run_task(self.storage, task)

        self.assertEqual(result["status"], "ok")
        self.assertIn("第一行", result["output_md"])

    def test_missing_file_fails_loudly(self):
        task = self.make_task({"nodes": [{
            "id": "n1", "type": "local_fetch",
            "params": {"source": "file",
                       "path": os.path.join(self.workdir, "不存在.txt")}}]})
        result = E.run_task(self.storage, task)
        self.assertEqual(result["status"], "failed")
        self.assertIn("不存在", result["error"])

    def test_sensitive_path_refused(self):
        """模型可以填路径、执行又是无人值守的，所以凭据区必须硬拦。"""
        task = self.make_task({"nodes": [{
            "id": "n1", "type": "local_fetch",
            "params": {"source": "file", "path": "/home/u/.ssh/id_rsa"}}]})
        result = E.run_task(self.storage, task)
        self.assertEqual(result["status"], "failed")
        self.assertIn("凭据", result["error"])

    def test_git_node_reads_commits(self):
        task = self.make_task({"nodes": [{
            "id": "n1", "type": "local_fetch", "title": "取提交",
            "params": {"source": "git", "path": ROOT, "since": "3650d"}}]})
        result = E.run_task(self.storage, task)
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertTrue(result["output_md"].strip())

    def test_git_node_on_non_repo_fails(self):
        task = self.make_task({"nodes": [{
            "id": "n1", "type": "local_fetch",
            "params": {"source": "git", "path": self.workdir}}]})
        result = E.run_task(self.storage, task)
        self.assertEqual(result["status"], "failed")

    def test_since_notation_translated(self):
        self.assertEqual(E._since_to_git("7d"), "7 days ago")
        self.assertEqual(E._since_to_git("2w"), "2 weeks ago")
        self.assertEqual(E._since_to_git("12h"), "12 hours ago")
        self.assertEqual(E._since_to_git("2026-10-01"), "2026-10-01")
        self.assertEqual(E._since_to_git(""), "")


# ==================== 执行：链路与留痕 ====================


class RunFlowTest(EngineTestBase):
    def _chain(self):
        return {"nodes": [
            {"id": "n1", "type": "local_fetch", "title": "取提交",
             "params": {"source": "git", "path": ROOT, "since": "3650d",
                        "max_chars": 2000}},
            {"id": "n2", "type": "ai_generate", "title": "写周报",
             "params": {"prompt": "把这些提交写成周报", "max_chars": 1500}}],
            "edges": [{"from": "n1", "to": "n2"}]}

    def test_upstream_output_is_passed_to_generate(self):
        seen = {}

        def fake_call(messages, cfg, **kwargs):
            seen["user"] = messages[-1]["content"]
            return "生成的周报", None

        with mock.patch("vigil.reports.llm_call", side_effect=fake_call), self.cfg():
            result = E.run_task(self.storage, self.make_task(self._chain()))

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["output_md"], "生成的周报")
        # 上游 Git 产出确实进了提示词
        self.assertIn("上游数据", seen["user"])
        self.assertIn("把这些提交写成周报", seen["user"])
        self.assertGreater(len(seen["user"]), 120)

    def test_one_step_per_node(self):
        with self.llm("正文"), self.cfg():
            result = E.run_task(self.storage, self.make_task(self._chain()))
        run = self.storage.get_auto_run(result["run_id"])
        self.assertEqual([s["node_id"] for s in run["steps"]], ["n1", "n2"])
        self.assertEqual([s["status"] for s in run["steps"]], ["ok", "ok"])
        self.assertTrue(all(s["ms"] >= 0 for s in run["steps"]))
        # 下游节点记下了上游的产出摘要，事后能复核数据流
        self.assertTrue(run["steps"][1]["detail"])

    def test_node_failure_marks_run_failed_with_reason(self):
        graph = {"nodes": [
            {"id": "n1", "type": "local_fetch", "title": "坏节点",
             "params": {"source": "file", "path": "/nope/missing.txt"}},
            {"id": "n2", "type": "ai_generate", "title": "不该跑到",
             "params": {"prompt": "x"}}],
            "edges": [{"from": "n1", "to": "n2"}]}
        with self.llm(), self.cfg():
            result = E.run_task(self.storage, self.make_task(graph))

        self.assertEqual(result["status"], "failed")
        self.assertIn("坏节点", result["error"])
        run = self.storage.get_auto_run(result["run_id"])
        self.assertEqual(len(run["steps"]), 1)          # 下游被中止
        self.assertEqual(run["steps"][0]["status"], "failed")
        self.assertTrue(run["steps"][0]["error"])

    def test_ai_node_without_key_fails_with_hint(self):
        graph = {"nodes": [{"id": "n1", "type": "ai_generate",
                            "params": {"prompt": "写点东西"}}]}
        with mock.patch("vigil.settings_contract.llm_config",
                        return_value={"api_key": ""}):
            result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "failed")
        self.assertIn("AI 设置", result["error"])

    def test_empty_graph_fails_cleanly(self):
        task_id = self.storage.add_auto_task("空任务", "还没编排")
        task = self.storage.get_auto_task(task_id)
        result = E.run_task(self.storage, task)
        self.assertEqual(result["status"], "failed")
        self.assertIn("流程不合法", result["error"])

    def test_should_stop_aborts(self):
        with self.llm(), self.cfg():
            result = E.run_task(self.storage, self.make_task(self._chain()),
                                should_stop=lambda: True)
        self.assertEqual(result["status"], "failed")
        self.assertIn("停止", result["error"])

    def test_task_status_written_back(self):
        with self.llm(), self.cfg():
            E.run_task(self.storage, self.make_task(self._chain()))
        tasks = self.storage.list_auto_tasks()
        self.assertEqual(tasks[0]["last_status"], "ok")
        self.assertGreater(tasks[0]["last_run"], 0)

    def test_on_step_callback_fires_per_node(self):
        seen = []
        with self.llm(), self.cfg():
            E.run_task(self.storage, self.make_task(self._chain()),
                       on_step=seen.append)
        # 每个节点先落 running 再改写，回调至少覆盖到两个节点
        self.assertIn("n1", [s["node_id"] for s in seen])
        self.assertIn("n2", [s["node_id"] for s in seen])

    def test_deliver_failure_keeps_local_output(self):
        task = self.make_task(self._chain())
        self.storage.update_auto_task(task["id"], deliver={
            "type": "http", "url": "http://127.0.0.1:9/hook", "method": "POST"})
        task = self.storage.get_auto_task(task["id"])
        with self.llm("仍要留档"), self.cfg():
            result = E.run_task(self.storage, task)

        self.assertEqual(result["status"], "ok")
        self.assertFalse(result["deliver_ok"])
        self.assertIn("仍要留档",
                      self.storage.get_auto_run(result["run_id"])["output_md"])


class SceneConfigTest(EngineTestBase):
    """设置 → 自动化 AI（ai.auto）真的接到编译与生成两条调用上。

    接线断了的症状是「面板里改了没反应」——所以这里断言到调用参数级：
    llm_config 的场景名、temperature、system 提示词、max_tokens 抬高。
    """

    def test_compile_reads_auto_scene(self):
        self.storage.set_setting("ai", {"auto": {
            "temperature": 0.9, "system_extra": "只汇总 vigil 项目",
            "max_tokens": 8000}})
        msg = _emit_graph([{"id": "a", "type": "ai_generate",
                            "params": {"prompt": "写周报"}}])
        seen = {}

        def fake_turn(messages, cfg, **kw):
            seen.update(kw)
            seen["system"] = messages[0]["content"]
            return msg, None

        with mock.patch("vigil.reports.llm_tool_turn", side_effect=fake_turn), \
                mock.patch("vigil.settings_contract.llm_config",
                           return_value=dict(LLM_CFG)) as m:
            result = E.compile_graph(self.storage, "帮我写周报")

        self.assertEqual(result["error"], "")
        self.assertEqual(m.call_args.args[1], "auto")   # 不再借报告场景
        self.assertEqual(seen.get("temperature"), 0.9)  # 场景覆盖内置 0.2
        self.assertEqual(seen.get("max_tokens"), 8000)  # 只抬高 COMPILE_MAX_TOKENS
        self.assertIn("只汇总 vigil 项目", seen["system"])

    def test_compile_default_temperature_follows_builtin(self):
        msg = _emit_graph([{"id": "a", "type": "ai_generate",
                            "params": {"prompt": "写周报"}}])
        seen = {}
        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=lambda messages, cfg, **kw: (
                            seen.update(kw), (msg, None))[1]), self.cfg():
            E.compile_graph(self.storage, "帮我写周报")
        self.assertEqual(seen.get("temperature"), E.COMPILE_TEMPERATURE)

    def test_generate_node_reads_auto_scene(self):
        self.storage.set_setting("ai", {"auto": {
            "temperature": 0.8, "system_extra": "数字保留原文"}})
        graph = {"nodes": [{"id": "n1", "type": "ai_generate",
                            "params": {"prompt": "写点东西"}}]}
        seen = {}

        def fake_call(messages, cfg, **kw):
            seen.update(kw)
            seen["system"] = messages[0]["content"]
            return "正文", None

        with mock.patch("vigil.reports.llm_call", side_effect=fake_call), self.cfg():
            result = E.run_task(self.storage, self.make_task(graph))

        self.assertEqual(result["status"], "ok")
        self.assertEqual(seen.get("temperature"), 0.8)  # 场景覆盖内置 0.4
        self.assertIn("数字保留原文", seen["system"])

    def test_generate_scene_max_tokens_only_raises(self):
        # 节点 max_chars=6000 → _tokens_for=4000；场景 32000 只抬高、不压低
        self.storage.set_setting("ai", {"auto": {"max_tokens": 32000}})
        graph = {"nodes": [{"id": "n1", "type": "ai_generate",
                            "params": {"prompt": "写点东西"}}]}
        seen = {}
        with mock.patch("vigil.reports.llm_call",
                        side_effect=lambda messages, cfg, **kw: (
                            seen.update(kw), ("正文", None))[1]), self.cfg():
            E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(seen.get("max_tokens"), 32000)


class ShellRunTest(EngineTestBase):
    """shell_run 节点：真执行本机命令，危险/超时/失败都要给出可见错误。"""

    def _task(self, params):
        graph = {"nodes": [{"id": "n1", "type": "shell_run",
                             "title": "跑命令", "params": params}]}
        return self.make_task(graph)

    def test_command_runs_and_feeds_output(self):
        result = E.run_task(self.storage, self._task({"command": "echo hello-shell"}))
        self.assertEqual(result["status"], "ok")
        self.assertIn("hello-shell", result["output_md"])

    def test_nonzero_exit_fails_loudly(self):
        result = E.run_task(self.storage, self._task({"command": "exit 3"}))
        self.assertEqual(result["status"], "failed")
        self.assertIn("退出码 3", result["error"])

    def test_timeout_terminates_command(self):
        slow = ("ping -n 6 127.0.0.1" if os.name == "nt" else "sleep 5")
        result = E.run_task(
            self.storage, self._task({"command": slow, "timeout_sec": 1}))
        self.assertEqual(result["status"], "failed")
        self.assertIn("已终止", result["error"])

    def test_dangerous_command_blocked_before_run(self):
        # 绕过 normalize 直接落库（老数据/手改库的口径）：执行前的 normalize 也要拦
        task_id = self.storage.add_auto_task("危险", graph={"nodes": [
            {"id": "n1", "type": "shell_run", "params": {"command": "rm -rf /"}}]})
        result = E.run_task(self.storage, self.storage.get_auto_task(task_id))
        self.assertEqual(result["status"], "failed")
        self.assertIn("安全策略", result["error"])

    def test_exec_shell_blocks_dangerous_at_boundary(self):
        # 执行边界兜底：即使有人绕开 normalize 直接调执行器，也必须拒绝
        with self.assertRaises(RuntimeError) as ctx:
            E._exec_shell({"params": {"command": "shutdown /s /t 0"}})
        self.assertIn("拒绝执行", str(ctx.exception))

    def test_sensitive_cwd_rejected(self):
        with self.assertRaises(RuntimeError) as ctx:
            E._exec_shell({"params": {"command": "echo x", "cwd": ".ssh"}})
        self.assertIn("凭据", str(ctx.exception))

    def test_compile_prompt_documents_shell_safety(self):
        prompt = E._compile_system_prompt("表", "项目")
        self.assertIn("shell_run", prompt)
        self.assertIn("危险命令", prompt)
        self.assertIn("script_run", prompt)   # AI 要知道能生成脚本


class ScriptRunTest(EngineTestBase):
    """script_run 节点：真执行 Python/JS 脚本，危险内容与失败都要可见。"""

    def _task(self, params):
        graph = {"nodes": [{"id": "n1", "type": "script_run",
                             "title": "跑脚本", "params": params}]}
        return self.make_task(graph)

    def test_python_script_runs(self):
        result = E.run_task(self.storage, self._task({"script": "print('script-ok')"}))
        self.assertEqual(result["status"], "ok")
        self.assertIn("script-ok", result["output_md"])

    def test_nonzero_exit_fails_loudly_with_stderr(self):
        result = E.run_task(self.storage, self._task(
            {"script": "import sys\nsys.stderr.write('boom\\n')\nsys.exit(3)"}))
        self.assertEqual(result["status"], "failed")
        self.assertIn("退出码 3", result["error"])
        self.assertIn("boom", result["error"])

    def test_dangerous_script_blocked_at_boundary(self):
        # 执行边界兜底：即使绕开 normalize 直接调执行器也必须拒绝
        with self.assertRaises(RuntimeError) as ctx:
            E._exec_script({"params": {
                "script": "import shutil\nshutil.rmtree('/var/data')"}})
        self.assertIn("拒绝执行", str(ctx.exception))

    def test_javascript_script_runs(self):
        if not shutil.which("node"):
            self.skipTest("本机没有 node")
        result = E.run_task(self.storage, self._task(
            {"language": "javascript", "script": "console.log('js-ok')"}))
        self.assertEqual(result["status"], "ok")
        self.assertIn("js-ok", result["output_md"])

    def test_javascript_without_node_fails_with_hint(self):
        with mock.patch.object(E.subprocess, "run",
                               side_effect=FileNotFoundError("node")):
            with self.assertRaises(RuntimeError) as ctx:
                E._exec_script({"params": {
                    "language": "javascript", "script": "console.log(1)"}})
        self.assertIn("Node.js", str(ctx.exception))

    def test_upstream_output_fed_via_stdin(self):
        """真实卡死：命令用 [Console]::In.ReadToEnd() 等 stdin——上游产出必须
        经 stdin 喂过去（此前只喂 AI 提示词，shell/script 永远等不到）。"""
        graph = {"nodes": [
            {"id": "n1", "type": "shell_run", "title": "产数据",
             "params": {"command": "echo up-42"}},
            {"id": "n2", "type": "script_run", "title": "读stdin",
             "params": {"script":
                        "import sys\nprint('GOT ' + sys.stdin.read().strip())"}}],
            "edges": [{"from": "n1", "to": "n2"}]}
        result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertIn("GOT up-42", result["output_md"])

    def test_stdin_eof_when_no_upstream(self):
        """没有上游时 stdin 必须 DEVNULL 立即 EOF——否则 sys.stdin.read()
        这类调用会一直等（就是这次「最后一步卡住」的根因）。"""
        graph = {"nodes": [{"id": "n1", "type": "script_run", "title": "读stdin",
                             "params": {"script": "import sys\n"
                                        "print('eof=' + repr(sys.stdin.read()))"}}]}
        result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertIn("eof=''", result["output_md"])

    def test_windows_shell_forces_utf8_console(self):
        """Windows 上命令前置 chcp 65001：PowerShell 5.1 的 [Console]::In 默认按
        OEM 代码页（936）解码 UTF-8 stdin，会把「开发日志」读成「寮€鍙戞棩蹇?。"""
        seen = {}

        def fake_run(cmd, **kw):
            seen["cmd"] = cmd
            return mock.Mock(returncode=0, stdout=b"ok", stderr=b"")

        with mock.patch.object(E.subprocess, "run", side_effect=fake_run):
            E._exec_shell({"params": {"command": "echo hi"}})
        self.assertIn("echo hi", seen["cmd"])
        if os.name == "nt":
            self.assertTrue(seen["cmd"].startswith("chcp 65001"), seen["cmd"])


class ExecuteGraphTest(EngineTestBase):
    """execute_graph：单步调试（stop_at）与 AI 填参的契约。"""

    def _chain3(self):
        return G.normalize({"nodes": [
            {"id": "n1", "type": "shell_run", "title": "第一步",
             "params": {"command": "echo one"}},
            {"id": "n2", "type": "shell_run", "title": "第二步",
             "params": {"command": "echo two"}},
            {"id": "n3", "type": "shell_run", "title": "第三步",
             "params": {"command": "echo three"}}],
            "edges": [{"from": "n1", "to": "n2"},
                      {"from": "n2", "to": "n3"}]})

    def test_stop_at_runs_only_upstream_closure(self):
        out = E.execute_graph(self.storage, self._chain3(), stop_at="n2")
        self.assertEqual(out["status"], "ok")
        self.assertEqual(set(out["outputs"]), {"n1", "n2"})   # n3 不该跑
        self.assertIn("two", out["output"])                  # 产出=目标节点
        self.assertTrue(all(s["status"] == "ok" for s in out["steps"]))

    def test_stop_at_unknown_node_fails(self):
        out = E.execute_graph(self.storage, self._chain3(), stop_at="nope")
        self.assertEqual(out["status"], "failed")
        self.assertIn("节点不存在", out["error"])

    def test_node_failure_visible_in_steps(self):
        out = E.execute_graph(self.storage, G.normalize({"nodes": [
            {"id": "n1", "type": "shell_run", "title": "会失败",
             "params": {"command": "exit 3"}}]}))
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["steps"][0]["status"], "failed")
        self.assertIn("退出码 3", out["error"])

    def test_generate_node_params_missing_key(self):
        res = E.generate_node_params(self.storage, "script_run", "写个脚本")
        self.assertTrue(res.get("error"))
        self.assertEqual(res.get("params"), {})

    def test_generate_node_params_clamps_and_strips(self):
        """AI 输出越界要被 clean_params 夹住、未知键丢掉——参数进不了库就失控。"""
        fake = json.dumps({"command": "echo hi", "max_chars": 10 ** 9,
                           "evil_key": "x"}, ensure_ascii=False)
        with mock.patch("vigil.reports.llm_call",
                        return_value=(f"```json\n{fake}\n```", None)), self.cfg():
            res = E.generate_node_params(
                self.storage, "shell_run", "echo hi",
                upstream=[{"type": "local_fetch", "title": "取数",
                           "params": {"path": "F:/code/x"}}])
        self.assertNotIn("error", res)
        params = res["params"]
        self.assertEqual(params["command"], "echo hi")
        self.assertLessEqual(params["max_chars"], 200_000)   # 已夹回
        self.assertNotIn("evil_key", params)                 # 未知键已丢

    def test_generate_node_params_requires_hint(self):
        res = E.generate_node_params(self.storage, "shell_run", "   ")
        self.assertIn("一句话", res["error"])

    # ---------- 重试与失败续跑 ----------

    def test_ai_node_retries_once_by_default(self):
        """AI 节点默认重试 1 次：网络抖动不该让整条任务白跑。"""
        calls = []

        def flaky(messages, cfg, **kw):
            calls.append(1)
            if len(calls) == 1:
                return None, "网络抖动"
            return "重试后的结果", None

        graph = {"nodes": [{"id": "n1", "type": "ai_generate",
                             "params": {"prompt": "写点东西"}}]}
        with mock.patch("vigil.reports.llm_call", side_effect=flaky), self.cfg():
            result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertEqual(len(calls), 2)                # 第一次失败、第二次成功
        self.assertIn("重试后的结果", result["output_md"])
        self.assertEqual(
            self.storage.get_auto_run(result["run_id"])["steps"][0]["status"],
            "ok")

    def test_node_retry_zero_fails_fast(self):
        calls = []
        graph = {"nodes": [{"id": "n1", "type": "ai_generate",
                             "params": {"prompt": "写点东西", "retry": 0}}]}
        with mock.patch("vigil.reports.llm_call",
                        side_effect=lambda *a, **k: (
                            calls.append(1), (None, "网络抖动"))[1]), self.cfg():
            result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(len(calls), 1)                # 不重试

    def test_resume_reuses_cached_outputs(self):
        """续跑：已算过的节点直接复用产出——命令会失败（exit 9）也不该被执行。"""
        graph = G.normalize({"nodes": [
            {"id": "n1", "type": "shell_run", "title": "第一步",
             "params": {"command": "exit 9"}},
            {"id": "n2", "type": "shell_run", "title": "第二步",
             "params": {"command": "echo second"}}],
            "edges": [{"from": "n1", "to": "n2"}]})
        task = self.make_task(graph)

        prev_run = self.storage.start_auto_run(task["id"], "manual")
        self.storage.save_auto_run_outputs(prev_run, {"n1": "cached-first"})
        self.storage.finish_auto_run(prev_run, "failed", steps=[], error="上次挂了")
        self.assertEqual(self.storage.get_auto_run_outputs(prev_run),
                         {"n1": "cached-first"})

        result = E.run_task(self.storage, task, resume_run_id=prev_run)
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertIn("second", result["output_md"])
        steps = self.storage.get_auto_run(result["run_id"])["steps"]
        self.assertIn("复用", steps[0]["detail"])       # n1 走的是复用分支
        self.assertEqual(steps[0]["ms"], 0)

    def test_generate_local_fetch_sees_real_schema(self):
        """真实报错：模型瞎编 `FROM commits`（库里没这张表）——表结构与
        已配置 Git 项目必须进提示词，让 SQL/路径有真实依据。"""
        seen = {}

        def fake_call(messages, cfg, **kw):
            seen["system"] = messages[0]["content"]
            return '{"source": "sqlite", "sql": "SELECT 1", "path": ""}', None

        with mock.patch("vigil.reports.llm_call", side_effect=fake_call), self.cfg():
            res = E.generate_node_params(
                self.storage, "local_fetch", "查一下今天的记录",
                current={"source": "sqlite"})

        self.assertNotIn("error", res)
        self.assertIn("可用表", seen["system"])
        self.assertIn("todos", seen["system"])        # 真实表名进了提示词
        self.assertIn("Git 项目", seen["system"])     # 真实项目路径口径也在
        self.assertIn("绝不留空", seen["system"])      # 空路径防线写进要求
        self.assertEqual(res["params"]["sql"], "SELECT 1")


if __name__ == "__main__":
    unittest.main()
