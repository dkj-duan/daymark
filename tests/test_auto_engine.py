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


if __name__ == "__main__":
    unittest.main()
