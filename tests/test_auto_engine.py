"""自动化任务引擎的契约：编译（自然语言 → 图）与执行（图 → 结果）。

钉住四件事：

1. **编译产出的图是可执行的**——类型合法、参数齐全、坐标已排布，且**不落库**
   （必须先让人看过再保存）；
2. **执行严格按图跑**——节点顺序来自拓扑排序，上游产出原样喂给下游，
   不再由模型临场决定查什么；
3. **逐节点留痕**——每个节点一条记录（状态 / 输入 / 产出 / 耗时 / 错误），
   失败时错误必须可见，绝不静默；
4. **安全边界真的生效**——敏感路径拒读、日迹数据目录拒读写、写 SQL 被拒、
   AI 节点缺 Key 报错。
"""
import ast
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import urllib.error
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
        # 库放进独立的「数据目录」文件夹、与工作目录平级：自动化边界把
        # 库所在目录整棵拒读写（见 DataDirBoundaryTest），库直接丢 %TEMP%
        # 根会把同在 %TEMP% 下的工作目录划进禁区，正常用例全被误伤
        self.data_dir = tempfile.mkdtemp(prefix="vigil-data-")
        self.db_path = os.path.join(self.data_dir, "vigil.db")
        self.storage = Storage(self.db_path)
        self.workdir = tempfile.mkdtemp(prefix="vigil-auto-")

    def tearDown(self):
        self.storage.close()
        shutil.rmtree(self.workdir, ignore_errors=True)
        shutil.rmtree(self.data_dir, ignore_errors=True)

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
        self.assertEqual(result["status"], "cancelled")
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

    def test_python_executable_resolution(self):
        """开发机用 sys.executable；打包版 sys.executable 是 Vigil.exe——
        拿它跑 .py 会再开一个桌面端被单例锁拒绝（2026-10-15 真实事故），
        必须解析真实解释器。"""
        self.assertEqual(E._python_executable(), sys.executable)   # 非 frozen
        with mock.patch.object(E.sys, "frozen", True, create=True), \
                mock.patch.object(E.sys, "executable", r"C:\App\Vigil.exe"), \
                mock.patch.object(E.sys, "_MEIPASS", "", create=True), \
                mock.patch("vigil.auto_engine.which",
                           side_effect=lambda n: (
                               r"C:\Python311\python.exe"
                               if n == "python.exe" else None)):
            self.assertEqual(E._python_executable(),
                             r"C:\Python311\python.exe")

    def test_frozen_without_python_gives_actionable_hint(self):
        with mock.patch.object(E.sys, "frozen", True, create=True), \
                mock.patch.object(E.sys, "executable", r"C:\App\Vigil.exe"), \
                mock.patch.object(E.sys, "_MEIPASS", "", create=True), \
                mock.patch("vigil.auto_engine.which", return_value=None):
            with self.assertRaises(RuntimeError) as ctx:
                E._exec_script({"params": {"script": "print(1)"}})
        self.assertIn("Python 3", str(ctx.exception))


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


# ==================== 条件分支 ====================


class ConditionNodeTest(EngineTestBase):
    """condition 节点：AI 按标准判定，只有被选中的分支真的执行。"""

    def _graph(self):
        return {"nodes": [
            {"id": "n1", "type": "shell_run", "title": "产数据",
             "params": {"command": "echo risk-99"}},
            {"id": "nc", "type": "condition", "title": "有无风险",
             "params": {"criteria": "出现了风险"}},
            {"id": "n2", "type": "shell_run", "title": "满足分支",
             "params": {"command": "echo YES-BRANCH"}},
            {"id": "n3", "type": "shell_run", "title": "不满足分支",
             "params": {"command": "echo NO-BRANCH"}}],
            "edges": [
                {"from": "n1", "to": "nc"},
                {"from": "nc", "to": "n2", "branch": "yes"},
                {"from": "nc", "to": "n3", "branch": "no"}]}

    def _judge(self, decided: bool, reason="因为测试"):
        payload = json.dumps({"result": decided, "reason": reason},
                             ensure_ascii=False)
        return mock.patch("vigil.reports.llm_call", return_value=(payload, None))

    def _steps_of(self, run_id):
        return {s["node_id"]: s
                for s in self.storage.get_auto_run(run_id)["steps"]}

    def test_yes_branch_runs_and_no_branch_skipped(self):
        with self._judge(True, "数据里有 risk-99"), self.cfg():
            result = E.run_task(self.storage, self.make_task(self._graph()))
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertIn("YES-BRANCH", result["output_md"])
        self.assertNotIn("NO-BRANCH", result["output_md"])
        steps = self._steps_of(result["run_id"])
        self.assertEqual(steps["n2"]["status"], "ok")
        self.assertEqual(steps["n3"]["status"], "skipped")
        self.assertIn("满足", steps["nc"]["result"])
        self.assertIn("risk-99", steps["nc"]["result"])

    def test_no_branch_runs_and_yes_branch_skipped(self):
        with self._judge(False), self.cfg():
            result = E.run_task(self.storage, self.make_task(self._graph()))
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertIn("NO-BRANCH", result["output_md"])
        steps = self._steps_of(result["run_id"])
        self.assertEqual(steps["n2"]["status"], "skipped")
        self.assertEqual(steps["n3"]["status"], "ok")
        self.assertIn("不满足", steps["nc"]["result"])

    def test_condition_judgement_sees_upstream_data(self):
        seen = {}

        def fake_call(messages, cfg, **kw):
            seen["user"] = messages[-1]["content"]
            seen["system"] = messages[0]["content"]
            return json.dumps({"result": True, "reason": "ok"}), None

        with mock.patch("vigil.reports.llm_call", side_effect=fake_call), self.cfg():
            E.run_task(self.storage, self.make_task(self._graph()))
        self.assertIn("出现了风险", seen["user"])
        self.assertIn("risk-99", seen["user"])
        self.assertIn("json", seen["system"].lower())   # 结构化输出契约

    def test_condition_without_key_fails_with_hint(self):
        graph = {"nodes": [{"id": "nc", "type": "condition",
                            "params": {"criteria": "x"}}]}
        with mock.patch("vigil.settings_contract.llm_config",
                        return_value={"api_key": ""}):
            result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "failed")
        self.assertIn("AI 设置", result["error"])

    def test_condition_without_criteria_fails_loudly(self):
        graph = {"nodes": [{"id": "nc", "type": "condition", "params": {}}]}
        with self.cfg():
            result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "failed")
        self.assertIn("判断标准", result["error"])

    def test_edge_branch_preserved_and_sanitized(self):
        graph = G.normalize({"nodes": [
            {"id": "a", "type": "ai_generate", "params": {"prompt": "x"}},
            {"id": "b", "type": "ai_generate", "params": {"prompt": "y"}},
            {"id": "c", "type": "ai_generate", "params": {"prompt": "z"}}],
            "edges": [{"from": "a", "to": "b", "branch": "yes"},
                      {"from": "b", "to": "c", "branch": "weird"}]})
        edges = {e["from"]: e for e in graph["edges"]}
        self.assertEqual(edges["a"]["branch"], "yes")     # 合法分支保留
        self.assertEqual(edges["b"]["branch"], "")        # 非法值清空


# ==================== AI 自愈 ====================


class SelfHealTest(EngineTestBase):
    """节点重试耗尽后的 AI 自愈：错误+参数 → 模型改参 → 重跑一次。"""

    def test_repair_fixes_params_and_reruns(self):
        graph = {"nodes": [{"id": "n1", "type": "shell_run", "title": "坏命令",
                            "params": {"command": "exit 3", "retry": 0}}]}
        with mock.patch("vigil.reports.llm_call", return_value=(
                json.dumps({"command": "echo healed-ok"}), None)), self.cfg():
            result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertIn("healed-ok", result["output_md"])
        run = self.storage.get_auto_run(result["run_id"])
        self.assertEqual(len(run["steps"]), 1)            # 一个节点一行，不翻倍
        self.assertIn("自愈", run["steps"][0]["detail"])

    def test_repair_disabled_keeps_failure(self):
        graph = {"nodes": [{"id": "n1", "type": "shell_run",
                            "params": {"command": "exit 3", "retry": 0}}]}
        with mock.patch("vigil.reports.llm_call") as m, self.cfg():
            result = E.run_task(self.storage, self.make_task(graph),
                                allow_repair=False)
        self.assertEqual(result["status"], "failed")
        self.assertIn("退出码 3", result["error"])
        m.assert_not_called()

    def test_repair_without_key_keeps_failure(self):
        graph = {"nodes": [{"id": "n1", "type": "shell_run",
                            "params": {"command": "exit 3", "retry": 0}}]}
        result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "failed")
        self.assertIn("退出码 3", result["error"])

    def test_repair_same_params_keeps_failure(self):
        """模型认为参数没问题（原样返回）→ 不做无意义的重跑，保持原失败。"""
        graph = {"nodes": [{"id": "n1", "type": "shell_run",
                            "params": {"command": "exit 3", "retry": 0}}]}
        with mock.patch("vigil.reports.llm_call", return_value=(
                json.dumps({"command": "exit 3"}), None)), self.cfg():
            result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "failed")

    def test_repair_respects_safety_gate(self):
        """自愈不能成为绕过危险命令闸门的口子。"""
        graph = {"nodes": [{"id": "n1", "type": "shell_run",
                            "params": {"command": "exit 3", "retry": 0}}]}
        with mock.patch("vigil.reports.llm_call", return_value=(
                json.dumps({"command": "shutdown /s /t 0"}), None)), self.cfg():
            result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "failed")
        self.assertIn("退出码 3", result["error"])        # 保持原失败原因

    def test_ai_node_failure_skips_repair(self):
        """ai_generate 的失败是网络/配置问题，参数没得修——不进自愈。"""
        graph = {"nodes": [{"id": "n1", "type": "ai_generate",
                            "params": {"prompt": "x", "retry": 0}}]}
        with mock.patch("vigil.reports.llm_call",
                        return_value=(None, "网络抖动")) as m, self.cfg():
            result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "failed")
        self.assertEqual(m.call_count, 1)                 # 只有一次模型调用


# ==================== 跨次记忆 ====================


class MemoryTest(EngineTestBase):
    """ai_generate 的 memory=last：把本任务上一次成功产出注入提示词。"""

    def _graph(self, memory):
        return {"nodes": [{"id": "n1", "type": "ai_generate",
                           "params": {"prompt": "写周报", "memory": memory}}]}

    def test_last_output_injected_into_prompt(self):
        task = self.make_task(self._graph("last"))
        with self.llm("上周的周报内容"), self.cfg():
            first = E.run_task(self.storage, task)
        self.assertEqual(first["status"], "ok")
        seen = {}

        def fake_call(messages, cfg, **kw):
            seen["user"] = messages[-1]["content"]
            return "这周的周报", None

        with mock.patch("vigil.reports.llm_call", side_effect=fake_call), \
                self.cfg():
            second = E.run_task(self.storage, task)
        self.assertEqual(second["status"], "ok")
        self.assertIn("参考产出", seen["user"])
        self.assertIn("上周的周报内容", seen["user"])
        self.assertNotIn("参考产出", first["output_md"])  # 产物不受污染

    def test_memory_off_has_no_previous_output(self):
        task = self.make_task(self._graph("off"))
        with self.llm("上周的周报内容"), self.cfg():
            E.run_task(self.storage, task)
        seen = {}
        with mock.patch("vigil.reports.llm_call",
                        side_effect=lambda m, c, **k: (
                            seen.update(user=m[-1]["content"]),
                            ("x", None))[1]), self.cfg():
            E.run_task(self.storage, task)
        self.assertNotIn("参考产出", seen["user"])

    def test_memory_skips_failed_history(self):
        """上次失败没有产物——不该把空串/失败信息当「上次产出」注入。"""
        task = self.make_task(self._graph("last"))
        with mock.patch("vigil.reports.llm_call",
                        return_value=(None, "网络抖动")), self.cfg():
            E.run_task(self.storage, task)                 # 第一次失败
        seen = {}
        with mock.patch("vigil.reports.llm_call",
                        side_effect=lambda m, c, **k: (
                            seen.update(user=m[-1]["content"]),
                            ("x", None))[1]), self.cfg():
            E.run_task(self.storage, task)
        self.assertNotIn("参考产出", seen["user"])

    def test_external_memory_from_other_task(self):
        """memory=other：按名称引用另一个任务的最近一次成功产出。"""
        src_graph = {"nodes": [{"id": "n1", "type": "ai_generate",
                                "params": {"prompt": "写日报"}}]}
        src_id = self.storage.add_auto_task(
            "每日日报", "日报", graph=G.normalize(src_graph))
        with self.llm("今天的日报内容"), self.cfg():
            E.run_task(self.storage, self.storage.get_auto_task(src_id))
        seen = {}
        ref_graph = {"nodes": [{"id": "n1", "type": "ai_generate",
                                "params": {"prompt": "写周报", "memory": "other",
                                           "memory_source": "每日日报"}}]}

        def fake_call(messages, cfg, **kw):
            seen["user"] = messages[-1]["content"]
            return "周报", None

        with mock.patch("vigil.reports.llm_call", side_effect=fake_call), self.cfg():
            result = E.run_task(self.storage, self.make_task(ref_graph))
        self.assertEqual(result["status"], "ok")
        self.assertIn("参考产出", seen["user"])
        self.assertIn("今天的日报内容", seen["user"])

    def test_external_memory_missing_source_stays_silent(self):
        """来源任务不存在/没产出——节点按「不参考」跑，绝不挡流程。"""
        ref_graph = {"nodes": [{"id": "n1", "type": "ai_generate",
                                "params": {"prompt": "x", "memory": "other",
                                           "memory_source": "不存在的任务"}}]}
        with self.llm("正文"), self.cfg():
            result = E.run_task(self.storage, self.make_task(ref_graph))
        self.assertEqual(result["status"], "ok")


# ==================== 空数据跳过 ====================


class SkipEmptyTest(EngineTestBase):
    """local_fetch skip_empty=skip：取不到数据整次运行标记 skipped。"""

    def _graph(self, skip_empty):
        return {"nodes": [
            {"id": "n1", "type": "local_fetch", "title": "查空表",
             "params": {"source": "sqlite", "sql": "SELECT title FROM todos",
                        "skip_empty": skip_empty}},
            {"id": "n2", "type": "ai_generate", "params": {"prompt": "x"}}],
            "edges": [{"from": "n1", "to": "n2"}]}

    def test_empty_fetch_skips_run(self):
        with self.llm(), self.cfg():
            result = E.run_task(self.storage, self.make_task(self._graph("skip")))
        self.assertEqual(result["status"], "skipped")
        self.assertEqual(result["output_md"], "")
        steps = self.storage.get_auto_run(result["run_id"])["steps"]
        self.assertEqual([s["status"] for s in steps], ["skipped"])  # 下游没跑
        self.assertEqual(
            self.storage.list_auto_tasks()[0]["last_status"], "skipped")

    def test_empty_fetch_without_skip_still_runs(self):
        with self.llm("按无数据生成"), self.cfg():
            result = E.run_task(self.storage, self.make_task(self._graph("off")))
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["output_md"], "按无数据生成")

    def test_nonempty_fetch_not_skipped(self):
        self.storage.add_todo("有数据的一条")
        with self.llm(), self.cfg():
            result = E.run_task(self.storage, self.make_task(self._graph("skip")))
        self.assertEqual(result["status"], "ok", result["error"])

    def test_format_rows_empty_marker(self):
        self.assertEqual(E._format_rows({"columns": ["t"], "rows": []}),
                         "（查询无结果）")


# ==================== AI 查证（工具模式） ====================


class ToolsModeTest(EngineTestBase):
    """ai_generate with_tools=on：模型可调只读工具查证后再产出。"""

    def _task(self):
        return self.make_task({"nodes": [{
            "id": "n1", "type": "ai_generate",
            "params": {"prompt": "汇总待办", "with_tools": "on"}}]})

    def test_tool_loop_feeds_results_and_produces(self):
        calls = {"n": 0}
        seen = {"tool_msgs": []}

        def fake_turn(messages, cfg, **kw):
            calls["n"] += 1
            seen["tool_msgs"] = [m for m in messages if m.get("role") == "tool"]
            if calls["n"] == 1:
                return {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "t1", "type": "function",
                    "function": {"name": "query_db",
                                 "arguments": json.dumps(
                                     {"sql": "SELECT title FROM todos"})}}]}, None
            return {"role": "assistant", "content": "查证后的结论"}, None

        self.storage.add_todo("工具模式待办")
        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.run_task(self.storage, self._task())

        self.assertEqual(result["status"], "ok", result["error"])
        self.assertIn("查证后的结论", result["output_md"])
        self.assertEqual(calls["n"], 2)                # 查证一轮 + 最终产出
        # 工具结果真的回灌给了模型
        self.assertTrue(any("工具模式待办" in m["content"]
                            for m in seen["tool_msgs"]))

    def test_tool_error_feeds_back_not_crash(self):
        """工具抛错转成文字回喂模型（它据此换姿势），不炸整次生成。"""
        def fake_turn(messages, cfg, **kw):
            if not any(m.get("role") == "tool" for m in messages):
                return {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "t1", "type": "function",
                    "function": {"name": "read_file",
                                 "arguments": json.dumps({"path": "/nope/x.txt"})}}]}, None
            return {"role": "assistant", "content": "兜底结论"}, None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.run_task(self.storage, self._task())
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertIn("兜底结论", result["output_md"])

    def test_sensitive_path_refused_inside_tool(self):
        def fake_turn(messages, cfg, **kw):
            if not any(m.get("role") == "tool" for m in messages):
                return {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "t1", "type": "function",
                    "function": {"name": "read_file",
                                 "arguments": json.dumps({"path": "/root/.ssh/id_rsa"})}}]}, None
            return {"role": "assistant", "content": "结论"}, None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.run_task(self.storage, self._task())
        self.assertEqual(result["status"], "ok")
        run = self.storage.get_auto_run(result["run_id"])
        self.assertEqual(run["steps"][0]["status"], "ok")


class StructuredOutputTest(EngineTestBase):
    """output_format=json：无工具回合走 json_mode；工具回合绝不带。"""

    def test_json_format_passes_json_mode(self):
        seen = {}

        def fake_call(messages, cfg, **kw):
            seen.update(kw)
            return '{"a": 1}', None

        graph = {"nodes": [{"id": "n1", "type": "ai_generate",
                            "params": {"prompt": "x", "output_format": "json"}}]}
        with mock.patch("vigil.reports.llm_call", side_effect=fake_call), self.cfg():
            result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "ok")
        self.assertTrue(seen.get("json_mode"))
        self.assertIn('"a": 1', result["output_md"])

    def test_tools_turn_never_carries_json_mode(self):
        seen = {}

        def fake_turn(messages, cfg, **kw):
            seen.update(kw)
            return {"role": "assistant", "content": "文本"}, None

        graph = {"nodes": [{"id": "n1", "type": "ai_generate",
                            "params": {"prompt": "x", "output_format": "json",
                                       "with_tools": "on"}}]}
        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "ok")
        self.assertNotIn("json_mode", seen)            # 工具回合不带 json_mode


# ==================== HTTP 请求节点 ====================


class HttpNodeTest(EngineTestBase):
    def _task(self, params):
        return self.make_task({"nodes": [{"id": "n1", "type": "http_fetch",
                                          "params": params}]})

    def _fake_urlopen(self, code=200, body=b"hello-http"):
        resp = mock.Mock()
        resp.status = code
        resp.read = mock.Mock(return_value=body)
        cm = mock.MagicMock()
        cm.__enter__.return_value = resp
        cm.__exit__.return_value = False
        return mock.patch("vigil.auto_engine.urllib.request.urlopen",
                          return_value=cm)

    def test_get_returns_body_with_status(self):
        with self._fake_urlopen(200, b"payload-42"), self.cfg():
            result = E.run_task(self.storage, self._task({
                "method": "GET", "url": "http://example.com/x"}))
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertIn("HTTP 200", result["output_md"])
        self.assertIn("payload-42", result["output_md"])

    def test_http_error_fails_loudly_with_body(self):
        # 每次重试都要一个**新**异常实例——HTTPError 的 body 流只能读一次，
        # 共享实例会在重试时读空（错误详情丢成「请求被拒绝」）
        def fresh_error(*args, **kwargs):
            raise urllib.error.HTTPError("http://x", 500, "boom", {},
                                         io.BytesIO(b"server-down"))

        with mock.patch("vigil.auto_engine.urllib.request.urlopen",
                        side_effect=fresh_error), self.cfg():
            result = E.run_task(self.storage, self._task({
                "method": "GET", "url": "http://example.com/x"}))
        self.assertEqual(result["status"], "failed")
        self.assertIn("HTTP 500", result["error"])
        self.assertIn("server-down", result["error"])

    def test_non_http_url_rejected(self):
        with self.cfg():
            result = E.run_task(self.storage, self._task({
                "method": "GET", "url": "ftp://example.com/x"}))
        self.assertEqual(result["status"], "failed")
        self.assertIn("http", result["error"])

    def test_post_sends_body_and_parsed_headers(self):
        seen = {}

        def fake_request(url, data=None, method=None, headers=None):
            seen.update(url=url, data=data, method=method, headers=headers)
            return mock.Mock()

        with mock.patch("vigil.auto_engine.urllib.request.Request",
                        side_effect=fake_request), \
                self._fake_urlopen(200, b"ok"), self.cfg():
            result = E.run_task(self.storage, self._task({
                "method": "POST", "url": "http://example.com/api",
                "headers": "X-Token: abc\nBad-Line",
                "body": '{"k": 1}'}))
        self.assertEqual(result["status"], "ok")
        self.assertEqual(seen["method"], "POST")
        self.assertEqual(seen["headers"].get("X-Token"), "abc")   # 坏行忽略
        self.assertEqual(seen["data"], '{"k": 1}'.encode("utf-8"))

    def test_is_repairable(self):
        self.assertIn("http_fetch", E.REPAIRABLE_TYPES)

    def test_body_json_invalid_fails_before_send(self):
        """类型选 JSON 时发送前校验格式——坏请求体不该发出去。

        self.cfg() 会让 AI 自愈尝试介入，而 patch auto_engine 的 urlopen
        实际是全局 patch（同一 urllib 模块）——把 reports.llm_call 一并
        mock 掉，自愈路径确定化，才能断言「请求根本没发出去」。"""
        with self._fake_urlopen(200, b"ok") as fake_open, self.cfg(), \
                mock.patch("vigil.reports.llm_call",
                           return_value=(None, "AI 调用失败")):
            result = E.run_task(self.storage, self._task({
                "method": "POST", "url": "http://example.com/api",
                "body_type": "json", "body": '{"k": 不是JSON'}))
        self.assertEqual(result["status"], "failed")
        self.assertIn("不是合法 JSON", result["error"])
        fake_open.assert_not_called()            # 校验拦住，没发出去

    def test_body_json_sets_content_type(self):
        seen = {}

        def fake_request(url, data=None, method=None, headers=None):
            seen.update(headers=headers)
            return mock.Mock()

        with mock.patch("vigil.auto_engine.urllib.request.Request",
                        side_effect=fake_request), \
                self._fake_urlopen(200, b"ok"), self.cfg():
            E.run_task(self.storage, self._task({
                "method": "POST", "url": "http://example.com/api",
                "body_type": "json", "body": '{"k": 1}'}))
        self.assertEqual(seen["headers"].get("Content-Type"),
                         "application/json; charset=utf-8")

    def test_body_form_urlencoded(self):
        seen = {}

        def fake_request(url, data=None, method=None, headers=None):
            seen.update(data=data, headers=headers)
            return mock.Mock()

        with mock.patch("vigil.auto_engine.urllib.request.Request",
                        side_effect=fake_request), \
                self._fake_urlopen(200, b"ok"), self.cfg():
            E.run_task(self.storage, self._task({
                "method": "POST", "url": "http://example.com/api",
                "body_type": "form", "body": "name=张三\npage=2"}))
        self.assertEqual(seen["data"], "name=%E5%BC%A0%E4%B8%89&page=2".encode("utf-8"))
        self.assertEqual(seen["headers"].get("Content-Type"),
                         "application/x-www-form-urlencoded")

    def test_query_params_appended_to_url(self):
        seen = {}

        def fake_request(url, data=None, method=None, headers=None):
            seen["url"] = url
            return mock.Mock()

        with mock.patch("vigil.auto_engine.urllib.request.Request",
                        side_effect=fake_request), \
                self._fake_urlopen(200, b"ok"), self.cfg():
            E.run_task(self.storage, self._task({
                "method": "GET", "url": "http://example.com/list",
                "params": "page=2\nq=测试 值"}))
        self.assertIn("page=2", seen["url"])
        self.assertIn("q=", seen["url"])         # 值已转义，不再含空格


# ==================== 写文件节点 ====================


class SaveFileTest(EngineTestBase):
    def test_writes_upstream_output_utf8(self):
        path = os.path.join(self.workdir, "out", "note.md")
        graph = {"nodes": [
            {"id": "n1", "type": "shell_run",
             "params": {"command": "echo upstream-content"}},
            {"id": "n2", "type": "save_file",
             "params": {"path": path, "content_mode": "upstream"}}],
            "edges": [{"from": "n1", "to": "n2"}]}
        result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "ok", result["error"])
        with open(path, "rb") as handle:
            self.assertIn(b"upstream-content", handle.read())
        self.assertIn("已写入", result["output_md"])

    def test_append_mode_accumulates(self):
        path = os.path.join(self.workdir, "log.txt")

        def task():
            return self.make_task({"nodes": [
                {"id": "n1", "type": "shell_run",
                 "params": {"command": "echo line"}},
                {"id": "n2", "type": "save_file",
                 "params": {"path": path, "content_mode": "upstream",
                            "write_mode": "append"}}],
                "edges": [{"from": "n1", "to": "n2"}]})

        E.run_task(self.storage, task())
        result = E.run_task(self.storage, task())
        self.assertEqual(result["status"], "ok", result["error"])
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read().count("line"), 2)

    def test_fixed_content_written_and_sensitive_path_refused(self):
        path = os.path.join(self.workdir, "fixed.txt")
        graph = {"nodes": [{"id": "n1", "type": "save_file",
                            "params": {"path": path, "content_mode": "fixed",
                                       "content": "固定内容"}}]}
        result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "ok")
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "固定内容")

        bad = self.make_task({"nodes": [{"id": "n1", "type": "save_file",
                                         "params": {"path": "/home/u/.ssh/id_rsa",
                                                    "content_mode": "fixed",
                                                    "content": "x"}}]})
        r2 = E.run_task(self.storage, bad)
        self.assertEqual(r2["status"], "failed")
        self.assertIn("凭据", r2["error"])

    def test_empty_content_fails_loudly(self):
        graph = {"nodes": [{"id": "n1", "type": "save_file",
                            "params": {"path": os.path.join(self.workdir, "e.txt"),
                                       "content_mode": "upstream"}}]}
        result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "failed")
        self.assertIn("没有要写入的内容", result["error"])


# ==================== 数据目录边界 ====================


class DataDirBoundaryTest(EngineTestBase):
    """自动化读写要拦「日迹数据目录（根及内部）」。

    库里明文存着 LLM Key / SMTP 密码（settings_contract 的落盘注记）：
    read_file 把 vigil.db 读出去就等于把密钥拼进 ai_generate 的提示词发给
    模型厂商；save_file 能覆盖库文件、笔记附件、备份。项目工作目录/其它
    用户目录不在拒读范围——取数、写产出是自动化的正当能力，别误伤。
    """

    def data_file(self, *parts) -> str:
        path = os.path.join(self.data_dir, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("secret")
        return path

    def test_save_file_refused_inside_data_dir(self):
        target = os.path.join(self.data_dir, "notes", "x.md")
        graph = {"nodes": [{"id": "n1", "type": "save_file",
                            "params": {"path": target, "content_mode": "fixed",
                                       "content": "覆盖试试"}}]}
        result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "failed")
        self.assertIn("数据目录", result["error"])
        self.assertFalse(os.path.exists(target))

    def test_save_file_refused_on_database_file(self):
        graph = {"nodes": [{"id": "n1", "type": "save_file",
                            "params": {"path": self.db_path,
                                       "content_mode": "fixed",
                                       "content": "x"}}]}
        result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "failed")
        self.assertIn("数据目录", result["error"])

    def test_read_file_refused_inside_data_dir(self):
        secret = self.data_file("backups", "b.txt")
        task = self.make_task({"nodes": [{
            "id": "n1", "type": "local_fetch",
            "params": {"source": "file", "path": secret}}]})
        result = E.run_task(self.storage, task)
        self.assertEqual(result["status"], "failed")
        self.assertIn("数据目录", result["error"])
        self.assertNotIn("secret", result.get("output_md", ""))

    def test_readonly_tool_refused_for_database_file(self):
        out = E._dispatch_readonly_tool(self.storage, "read_file",
                                        {"path": self.db_path})
        self.assertIn("错误", out)
        self.assertIn("数据目录", out)

    def test_normal_project_dirs_still_pass(self):
        """别误伤：项目工作目录/临时目录的读写照常。"""
        path = self.write_file("ok.txt", "正常内容")
        task = self.make_task({"nodes": [{
            "id": "n1", "type": "local_fetch",
            "params": {"source": "file", "path": path}}]})
        result = E.run_task(self.storage, task)
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertIn("正常内容", result["output_md"])

        out_target = os.path.join(self.workdir, "out", "done.md")
        graph = {"nodes": [{"id": "n1", "type": "save_file",
                            "params": {"path": out_target,
                                       "content_mode": "fixed",
                                       "content": "产出"}}]}
        result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertTrue(os.path.exists(out_target))

    def test_marked_data_dir_also_guarded(self):
        """换过数据目录时（move_data_dir 是复制+打标记、重启后才切换），
        重启前新目录里已有整份备份——标记目录同样拒读。"""
        marker_dir = tempfile.mkdtemp(prefix="vigil-moved-")
        self.addCleanup(shutil.rmtree, marker_dir, True)
        secret = os.path.join(marker_dir, "vigil.db")
        with open(secret, "w", encoding="utf-8") as handle:
            handle.write("secret")
        with mock.patch("vigil.storage.read_data_dir_marker",
                        return_value=marker_dir):
            out = E._dispatch_readonly_tool(self.storage, "read_file",
                                            {"path": secret})
        self.assertIn("数据目录", out)
        self.assertNotIn("secret", out)


# ==================== 通知节点 ====================


class NotifyNodeTest(EngineTestBase):
    def test_notify_sends_via_notifier(self):
        sent = []

        class _Notifier:
            def send_state(self, mon, event, message, duration_ms=None):
                sent.append((mon, event, message))

        graph = {"nodes": [
            {"id": "n1", "type": "shell_run",
             "params": {"command": "echo hello-mid"}},
            {"id": "n2", "type": "notify",
             "params": {"title": "中途提醒", "content_mode": "upstream_digest"}}],
            "edges": [{"from": "n1", "to": "n2"}]}
        result = E.run_task(self.storage, self.make_task(graph),
                            notifier=_Notifier())
        self.assertEqual(result["status"], "ok", result["error"])
        self.assertEqual(len(sent), 1)
        mon, event, message = sent[0]
        self.assertEqual(event, "auto")
        self.assertEqual(mon["name"], "中途提醒")
        self.assertIn("hello-mid", message)
        self.assertIn("已发送通知", result["output_md"])

    def test_notify_without_notifier_leaves_trail(self):
        """调试（单步执行）不接渠道——留痕不真的打扰人。"""
        graph = {"nodes": [{"id": "n1", "type": "notify",
                            "params": {"content_mode": "fixed",
                                       "content": "纯留痕"}}]}
        result = E.run_task(self.storage, self.make_task(graph))
        self.assertEqual(result["status"], "ok")
        self.assertIn("留痕", result["output_md"])

    def test_notify_failure_is_visible(self):
        class _Boom:
            def send_state(self, *args, **kwargs):
                raise RuntimeError("渠道挂了")

        graph = {"nodes": [{"id": "n1", "type": "notify",
                            "params": {"content_mode": "fixed", "content": "x"}}]}
        result = E.run_task(self.storage, self.make_task(graph),
                            notifier=_Boom())
        self.assertEqual(result["status"], "failed")
        self.assertIn("通知发送失败", result["error"])


# ==================== 编译自检（试跑 + 自修复） ====================


class CompileSelfHealTest(EngineTestBase):
    def test_dry_run_failure_triggers_repair(self):
        """SQL 查了不存在的表 → 试跑失败 → 回喂修复器 → 修好再交付。"""
        self.storage.add_todo("待办一条")
        bad = [{"id": "n1", "type": "local_fetch",
                "params": {"source": "sqlite", "sql": "SELECT * FROM nope"}}]
        good = [{"id": "n1", "type": "local_fetch",
                 "params": {"source": "sqlite",
                            "sql": "SELECT title FROM todos"}}]
        calls = {"n": 0}

        def fake_turn(messages, cfg, **kw):
            calls["n"] += 1
            return _emit_graph(bad if calls["n"] == 1 else good), None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.compile_graph(self.storage, "查一下待办")

        self.assertEqual(result["error"], "")
        self.assertEqual(calls["n"], 2)                # 编译 + 自修复
        self.assertIn("已自动修复试跑发现的问题", result["notes"])
        self.assertEqual(result["graph"]["nodes"][0]["params"]["sql"],
                         "SELECT title FROM todos")

    def test_unrepairable_keeps_graph_with_visible_warning(self):
        """修不好图照常返回（人看人改），但试跑问题必须写在 notes 里。"""
        bad = [{"id": "n1", "type": "local_fetch",
                "params": {"source": "sqlite", "sql": "SELECT * FROM nope"}}]
        with mock.patch("vigil.reports.llm_tool_turn",
                        return_value=(_emit_graph(bad), None)), self.cfg():
            result = E.compile_graph(self.storage, "查一下")
        self.assertEqual(result["error"], "")
        self.assertIn("试跑仍未通过", result["notes"])    # 修过但仍失败
        self.assertIn("SELECT * FROM nope",
                      result["graph"]["nodes"][0]["params"]["sql"])

    def test_dry_run_skips_side_effect_nodes(self):
        """shell/脚本/AI 在自检中只占位——exit 9 若真跑会让编译失败。"""
        msg = _emit_graph([
            {"id": "n1", "type": "shell_run", "params": {"command": "exit 9"}},
            {"id": "n2", "type": "ai_generate", "params": {"prompt": "x"}}],
            [{"from": "n1", "to": "n2"}])
        with mock.patch("vigil.reports.llm_tool_turn",
                        return_value=(msg, None)), self.cfg():
            result = E.compile_graph(self.storage, "随便")
        self.assertEqual(result["error"], "")


# ==================== 对话式编排 ====================


class AutoLimitsTest(EngineTestBase):
    """自动化 AI 的超时与各道上限走「设置里调、0 = 引擎内置」（0 回落到内置值）。"""

    _CONN = {"id": "c1", "name": "t", "provider": "deepseek",
             "base_url": "https://api.deepseek.com", "model": "deepseek-chat",
             "api_key": "sk-test", "enabled": True}

    def test_limit_of_zero_means_builtin(self):
        self.assertEqual(E.limit_of({}, "tool_calls", 8), 8)
        self.assertEqual(E.limit_of(None, "tool_calls", 8), 8)
        self.assertEqual(E.limit_of({"tool_calls": 0}, "tool_calls", 8), 8)
        self.assertEqual(E.limit_of({"tool_calls": "坏值"}, "tool_calls", 8), 8)
        self.assertEqual(E.limit_of({"tool_calls": 3}, "tool_calls", 8), 3)

    def test_scene_timeout_overrides_global(self):
        """场景超时 >0 才覆盖；0 = 跟随全局，默认行为与没有这项设置时一致。"""
        self.storage.set_setting("llm", {"connections": [self._CONN],
                                         "default_id": "c1", "timeout_sec": 60})
        self.storage.set_setting("ai", {"auto": {"timeout_sec": 300}})
        cfg, _scene = E._llm_cfg(self.storage)
        self.assertEqual(cfg["timeout_sec"], 300)
        self.storage.set_setting("ai", {"auto": {"timeout_sec": 0}})
        cfg2, _s2 = E._llm_cfg(self.storage)
        self.assertEqual(cfg2["timeout_sec"], 60)

    def test_ai_tool_loop_honours_settings(self):
        """AI 查证节点的轮次/次数上限取设置值（内置是 6 轮 / 8 次）。"""
        node = {"id": "n1", "type": "ai_generate",
                "params": {"prompt": "查一下再写", "max_chars": 500}}
        calls = {"n": 0}
        seen = {"msgs": []}

        def fake_turn(messages, cfg, **kw):
            calls["n"] += 1
            seen["msgs"] = list(messages)
            return {"role": "assistant", "content": None, "tool_calls": [{
                "id": f"c{calls['n']}", "type": "function",
                "function": {"name": "query_db",
                             "arguments": '{"sql": "SELECT 1"}'}}]}, None

        with mock.patch("vigil.reports.llm_tool_turn", side_effect=fake_turn):
            with self.assertRaises(RuntimeError) as ctx:
                E._exec_ai_generate_with_tools(node, [], {}, {"tool_turns": 2,
                                                              "tool_calls": 1},
                                               self.storage, "")
        self.assertEqual(calls["n"], 2)
        self.assertIn("超过 2 轮", str(ctx.exception))
        # 「次数用尽」的提示要带上真实上限，别写死数字（用户改了设置提示要跟着变）
        self.assertTrue(any("工具调用次数（1 次）已用完" in str(m.get("content") or "")
                            for m in seen["msgs"]),
                        [m.get("content") for m in seen["msgs"]])

    def test_flow_chat_turns_come_from_settings(self):
        """对话编排的轮次上限可在设置里收紧（内置 5 轮）。"""
        seen = {"n": 0}

        def fake_turn(messages, cfg, **kw):
            seen["n"] += 1
            return {"role": "assistant", "content": None, "tool_calls": [{
                "id": f"t{seen['n']}", "type": "function",
                "function": {"name": "emit_graph",
                             "arguments": '{"nodes": []}'}}]}, None

        cfg = {"api_key": "sk-test", "base_url": "https://api.deepseek.com",
               "model": "deepseek-chat"}
        with mock.patch("vigil.reports.llm_tool_turn", side_effect=fake_turn), \
                mock.patch.object(E, "_llm_cfg",
                                  return_value=(cfg, {"flow_turns": 2})):
            res = E.flow_chat_turn(self.storage,
                                   [{"role": "user", "content": "做个流程"}])
        self.assertEqual(seen["n"], 2)
        self.assertIsNone(res["graph"])
        self.assertIn("没通过校验", res["reply"])     # 轮次用尽也要说清



class FlowChatTest(EngineTestBase):
    """flow_chat_turn：检查 → 澄清/提问 → 出图（试跑校验）→ 总结。"""

    def test_asks_question_without_tool_call(self):
        seen = {}

        def fake_turn(messages, cfg, **kw):
            seen["msgs"] = messages
            return {"role": "assistant",
                    "content": "要统计哪个项目的提交？给我仓库路径或项目名"}, None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.flow_chat_turn(self.storage, [
                {"role": "user", "content": "给我做一份周报"}])

        self.assertEqual(result["error"], "")
        self.assertIn("哪个项目", result["reply"])
        self.assertIsNone(result["graph"])             # 只回复，不动流程
        # 用户消息透传 + 编排上下文（节点类型/真实表）进了 system
        self.assertIn("给我做一份周报", seen["msgs"][1]["content"])
        self.assertTrue(any("可用节点类型" in m.get("content", "")
                            for m in seen["msgs"] if m["role"] == "system"))

    def test_commits_graph_then_summarizes(self):
        self.storage.add_todo("待办一条")
        good = [{"id": "n1", "type": "local_fetch",
                 "params": {"source": "sqlite",
                            "sql": "SELECT title FROM todos"}}]
        calls = {"n": 0}
        seen = {"tool_msgs": []}

        def fake_turn(messages, cfg, **kw):
            calls["n"] += 1
            seen["tool_msgs"] = [m for m in messages if m.get("role") == "tool"]
            if calls["n"] == 1:
                return {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "t1", "type": "function",
                    "function": {"name": "emit_graph",
                                 "arguments": json.dumps(
                                     {"nodes": good, "edges": [],
                                      "notes": "加一个取数节点"},
                                     ensure_ascii=False)}}]}, None
            return {"role": "assistant", "content": "已加一个查待办的取数节点"}, None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.flow_chat_turn(self.storage, [
                {"role": "user", "content": "统计我的待办"}])

        self.assertEqual(result["error"], "")
        self.assertEqual(calls["n"], 2)                # 提交 → 试跑通过 → 总结
        self.assertIsNotNone(result["graph"])
        self.assertEqual(len(result["graph"]["nodes"]), 1)
        self.assertIn("取数节点", result["reply"])
        self.assertTrue(any("试跑校验" in m["content"]
                            for m in seen["tool_msgs"]))

    def test_dry_failure_feeds_back_then_fixes(self):
        """试跑失败回喂：模型修正后重新提交，才允许总结。"""
        bad = [{"id": "n1", "type": "local_fetch",
                "params": {"source": "sqlite", "sql": "SELECT * FROM nope"}}]
        good = [{"id": "n1", "type": "local_fetch",
                 "params": {"source": "sqlite",
                            "sql": "SELECT title FROM todos"}}]
        calls = {"n": 0}
        seen = {"tool_msgs": []}

        def fake_turn(messages, cfg, **kw):
            calls["n"] += 1
            seen["tool_msgs"] = [m for m in messages if m.get("role") == "tool"]
            graph = bad if calls["n"] == 1 else good
            if calls["n"] == 3:
                return {"role": "assistant", "content": "已改成真实存在的表"}, None
            return {"role": "assistant", "content": None, "tool_calls": [{
                "id": f"t{calls['n']}", "type": "function",
                "function": {"name": "emit_graph",
                             "arguments": json.dumps({"nodes": graph, "edges": []},
                                                     ensure_ascii=False)}}]}, None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.flow_chat_turn(self.storage, [
                {"role": "user", "content": "查待办"}])

        self.assertEqual(result["error"], "")
        self.assertEqual(calls["n"], 3)                # 提交 → 失败回喂 → 修正 → 总结
        self.assertEqual(result["graph"]["nodes"][0]["params"]["sql"],
                         "SELECT title FROM todos")
        self.assertTrue(any("试跑失败" in m["content"]
                            for m in seen["tool_msgs"]))
        self.assertIn("已改成真实存在的表", result["reply"])

    def test_go_signal_makes_it_act(self):
        """用户明确说「开始执行」后模型只回文本 → 服务端催办一次，模型就交了图。

        （2026-10-15 实测：讨论轮它每轮都问是正常行为；执行指令才是催办的扳机。）
        """
        self.storage.add_todo("待办一条")
        nodes = [{"id": "n1", "type": "local_fetch",
                  "params": {"source": "sqlite", "sql": "SELECT title FROM todos"}}]
        seen = {"n": 0, "msgs": []}

        def fake_turn(messages, cfg, **kw):
            seen["n"] += 1
            seen["msgs"] = messages
            if seen["n"] == 1:
                return {"role": "assistant", "content": "方案确认：加一个取数节点。"}, None
            if seen["n"] == 2:
                return {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "t1", "type": "function",
                    "function": {"name": "emit_graph",
                                 "arguments": json.dumps({"nodes": nodes, "edges": []},
                                                         ensure_ascii=False)}}]}, None
            return {"role": "assistant", "content": "已加上取数节点"}, None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.flow_chat_turn(self.storage, [
                {"role": "user", "content": "统计待办"},
                {"role": "assistant", "content": "方案：加一个查待办的取数节点，可以吗？"},
                {"role": "user", "content": "可以，开始执行"}])
        self.assertEqual(seen["n"], 3)                    # 讨论 → 催办 → 交图 → 总结
        self.assertIsNotNone(result["graph"])
        self.assertTrue([m for m in seen["msgs"] if m["role"] == "user"
                         and "不要再提问" in m["content"]], "催办话术没喂给模型")

    def test_discussion_turn_never_nudges(self):
        """讨论轮（无执行指令）模型只回文本 = 正确行为，绝不催办、绝不假装交图。"""
        calls = {"n": 0}

        def fake_turn(messages, cfg, **kw):
            calls["n"] += 1
            return {"role": "assistant",
                    "content": "方案：在取数后接一个 AI 生成节点做汇总。"}, None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.flow_chat_turn(self.storage, [
                {"role": "user", "content": "统计待办"},
                {"role": "assistant", "content": "要写到哪？"},
                {"role": "user", "content": "先把方案说说看"}])
        self.assertEqual(calls["n"], 1)                   # 只聊了一轮，没催办
        self.assertIsNone(result["graph"])
        self.assertIn("方案", result["reply"])

    def test_go_signal_still_refused_reports_honestly(self):
        """执行指令下催办一次后仍只回文本：如实结束，绝不假装画布已更新。"""
        def fake_turn(messages, cfg, **kw):
            return {"role": "assistant", "content": "我还是需要你确认路径"}, None
        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.flow_chat_turn(self.storage, [
                {"role": "user", "content": "统计待办"},
                {"role": "assistant", "content": "写到哪里？"},
                {"role": "user", "content": "随便，开始执行吧"}])
        self.assertIsNone(result["graph"])
        self.assertIn("确认路径", result["reply"])

    def test_go_signal_wording(self):
        """执行信号的措辞表：常见说法都要认得，讨论措辞不能误触发。"""
        for yes in ("开始执行", "可以了，动手吧", "就这样办", "出图吧",
                    "开始编排", "按方案提交", "OK go"):
            self.assertTrue(E._is_go_signal(yes), yes)
        for no in ("先把方案说说看", "为什么这么设计", "什么是 local_fetch"):
            self.assertFalse(E._is_go_signal(no), no)

    def test_bad_emit_args_feedback_names_the_reason(self):
        """提交失败的**真因**要写进回喂与日志：以前三种失败混成一行「0 节点」，排查靠猜。"""
        seen = {"n": 0, "tool": []}

        def fake_turn(messages, cfg, **kw):
            seen["n"] += 1
            seen["tool"] = [m for m in messages if m.get("role") == "tool"]
            if seen["n"] == 1:
                return {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "t1", "type": "function",
                    "function": {"name": "emit_graph",
                                 "arguments": '{"nodes": ['}}]}, None   # 半截 JSON
            return {"role": "assistant", "content": "我再想想"}, None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.flow_chat_turn(self.storage, [{"role": "user", "content": "查待办"}])
        self.assertTrue(seen["tool"])
        self.assertIn("不是合法 JSON", seen["tool"][0]["content"])
        self.assertIsNone(result["graph"])
        self.assertTrue(result["reply"])                  # 绝不回空串让界面显示「已处理」

    def test_modify_mode_warns_about_dropped_nodes(self):
        """模型改图时漏带节点 → 回复里点名（丢了必须看得见）。"""
        self.storage.add_todo("待办一条")
        base = {"nodes": [
            {"id": "n1", "type": "local_fetch", "x": 1, "y": 1,
             "params": {"source": "sqlite", "sql": "SELECT title FROM todos"}},
            {"id": "n2", "type": "ai_generate", "x": 2, "y": 2,
             "params": {"prompt": "写点啥"}}],
            "edges": [{"from": "n1", "to": "n2"}]}

        def fake_turn(messages, cfg, **kw):
            return {"role": "assistant", "content": None, "tool_calls": [{
                "id": "t1", "type": "function",
                "function": {"name": "emit_graph",
                             "arguments": json.dumps({"nodes": [base["nodes"][0]],
                                                      "edges": []},
                                                     ensure_ascii=False)}}]}, None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            result = E.flow_chat_turn(self.storage, [{"role": "user", "content": "改一下"}],
                                      base_graph=base)
        self.assertIsNotNone(result["graph"])
        self.assertIn("少了 1 个节点", result["reply"])
        self.assertIn("n2", result["reply"])

    def test_on_progress_streams_draft_to_ui(self):
        """对话框要流式：每次 llm_tool_turn 的正文增量都得冒给 on_progress。"""
        events = []

        def fake_turn(messages, cfg, **kw):
            cb = kw.get("on_content")
            if cb:
                cb("正在检查")
                cb("正在检查流程")
            return {"role": "assistant", "content": "你想加哪一步？"}, None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            E.flow_chat_turn(self.storage, [{"role": "user", "content": "帮我加一步"}],
                             on_progress=lambda **kw: events.append(kw))
        self.assertEqual(events[0]["state"], "thinking")
        drafts = [e for e in events if e.get("state") == "drafting"]
        self.assertEqual(len(drafts), 2)
        self.assertEqual(drafts[-1]["text"], "正在检查流程")

    def test_on_progress_streams_reasoning_text(self):
        """思考过程要给界面（默认折叠展示），截断在 12000 字防爆轮询包。"""
        events = []

        def fake_turn(messages, cfg, **kw):
            rb = kw.get("on_reasoning")
            if rb:
                rb("先看一遍当前图")
                rb("先看一遍当前图，然后决定加什么节点")
            return {"role": "assistant", "content": "方案是加一个写入节点"}, None

        with mock.patch("vigil.reports.llm_tool_turn",
                        side_effect=fake_turn), self.cfg():
            E.flow_chat_turn(self.storage, [{"role": "user", "content": "加个节点"}],
                             on_progress=lambda **kw: events.append(kw))
        thinks = [e for e in events if e.get("state") == "drafting"
                  and e.get("reasoning")]
        self.assertEqual(thinks[-1]["reasoning"],
                         "先看一遍当前图，然后决定加什么节点")
        self.assertEqual(thinks[-1]["reasoning_chars"], 17)

    def test_missing_user_message_rejected(self):
        result = E.flow_chat_turn(
            self.storage, [{"role": "assistant", "content": "你好"}])
        self.assertIn("说一句", result["error"])

    def test_invalid_base_graph_surfaces(self):
        result = E.flow_chat_turn(
            self.storage, [{"role": "user", "content": "x"}],
            base_graph={"nodes": [{"id": "a", "type": "ai_generate"},
                                  {"id": "b", "type": "ai_generate"}],
                        "edges": [{"from": "a", "to": "b"},
                                  {"from": "b", "to": "a"}]})
        self.assertIn("不合法", result["error"])


class ChildConsoleGuardTest(unittest.TestCase):
    """架构守卫：自动化链里每个子进程都必须戴上 CREATE_NO_WINDOW。

    打包版是无控制台的 GUI 进程，spawn git / cmd.exe / python.exe / node.exe
    这类控制台程序时不带这个标志，Windows 会给子进程新分配一个控制台——
    用户看到的就是「定时任务到点弹黑窗」。2026-10 漏的是 git 取数节点
    （shell_run / script_run 当时都已经戴帽），所以这道闸按 spawn 点逐个钉。
    """

    _MODULES = ("auto_engine.py", "auto_executors.py", "notify.py", "scheduler.py")
    _SPAWN_FUNCS = {"run", "Popen", "call", "check_call", "check_output"}

    def _spawn_calls(self, node):
        """识别 subprocess 的 spawn 调用：`subprocess.run(...)` 与直接导入的 `run(...)`。"""
        f = node.func
        if isinstance(f, ast.Attribute):
            holder = f.value
            if isinstance(holder, ast.Name) and holder.id == "subprocess":
                return f.attr if f.attr in self._SPAWN_FUNCS else None
            return None
        if isinstance(f, ast.Name):
            return f.id if f.id in self._SPAWN_FUNCS else None
        return None

    def test_every_spawn_hides_the_console(self):
        pkg = os.path.join(ROOT, "vigil")
        offenders = []
        scanned = 0
        for fn in self._MODULES:
            path = os.path.join(pkg, fn)
            self.assertTrue(os.path.isfile(path), f"自动化链模块不见了：{path}")
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read(), filename=path)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = self._spawn_calls(node)
                if not name:
                    continue
                scanned += 1
                # 显式 creationflags，或经 **kwargs 走 deps/video_tools 那种公共参数
                covered = any(kw.arg == "creationflags" or kw.arg is None
                              for kw in node.keywords)
                if not covered:
                    offenders.append(f"{fn}:{node.lineno} subprocess.{name}()")
        self.assertGreaterEqual(scanned, 4, "扫描没命中 spawn 点，守卫已失效")
        self.assertFalse(
            offenders,
            "以下子进程调用没带 creationflags，打包版会闪黑控制台窗：\n  "
            + "\n  ".join(offenders))


class GraphSizeLimitTest(EngineTestBase):
    """节点/连线数量闸读设置（ai.auto.max_nodes/max_edges，0 = 内置 30/60）：
    提示词里的数字必须由设置算出来（写死会让模型照着旧数字自我限制），
    闸只拦「新图落库」，存量图在执行侧照常跑。"""

    def _nodes(self, n):
        return [{"id": f"n{i}", "type": "ai_generate", "params": {"prompt": "x"}}
                for i in range(n)]

    def test_compile_prompt_carries_configured_limit(self):
        captured = {}
        def spy(messages, *a, **kw):
            captured["system"] = messages[0]["content"]
            return _emit_graph(self._nodes(1)), None
        self.storage.set_setting("ai", {"auto": {"max_nodes": 120}})
        with mock.patch("vigil.reports.llm_tool_turn", side_effect=spy), self.cfg():
            E.compile_graph(self.storage, "写周报")
        self.assertIn("120", captured.get("system", ""))
        self.assertNotIn("最多 30 个节点", captured.get("system", ""))

    def test_flow_chat_prompt_carries_configured_limit(self):
        captured = {}
        def spy(messages, *a, **kw):
            captured["system"] = messages[0]["content"]
            return {"role": "assistant", "content": "好的"}, None
        self.storage.set_setting("ai", {"auto": {"max_nodes": 250}})   # 超硬顶 → 收顶
        with mock.patch("vigil.reports.llm_tool_turn", side_effect=spy), self.cfg():
            E.flow_chat_turn(self.storage, [{"role": "user", "content": "先聊聊"}],
                             name="t")
        self.assertIn(str(E.HARD_MAX_NODES), captured.get("system", ""))

    def test_compile_submit_over_limit_rejected_with_real_number(self):
        """模型交了超限的图：回执要点名真实上限，不能只说「不合法」。"""
        self.storage.set_setting("ai", {"auto": {"max_nodes": 2}})
        with self.llm_tool(_emit_graph(self._nodes(3))), self.cfg():
            result = E.compile_graph(self.storage, "长流程")
        self.assertIn("不能超过 2 个", result["error"])

    def test_run_task_executes_existing_graph_over_limit(self):
        """已保存的图在上限被调小之后照样能跑（闸在新图落库那一侧）。"""
        task = self.make_task({"nodes": self._nodes(3), "edges": []})
        self.storage.set_setting("ai", {"auto": {"max_nodes": 2}})
        with self.llm("周报正文"), self.cfg():
            out = E.run_task(self.storage, task, trigger="manual")
        self.assertNotIn("不合法", str(out.get("error") or ""))



if __name__ == "__main__":
    unittest.main()
