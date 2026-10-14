"""AI 现场编排引擎的契约。

用打桩的 LLM 轮次（llm_tool_turn）驱动，钉住四件事：
- 工具调用序列完整落进 auto_runs.steps（这是现场编排唯一的事后凭据）；
- AI 调 finish 提交正文 → 状态 ok、产物落库；
- 未配 Key / AI 报错 / 未产出正文 → 状态 failed 且错误可见（不静默）；
- 投递失败不影响本地留档：产物仍在，只是 deliver_ok=False。
"""
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_http import Fixture
from vigil import auto_agent
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


def _turn(name: str, args: str, call_id: str = "c1") -> dict:
    return {"role": "assistant", "content": None, "tool_calls": [
        {"id": call_id, "type": "function",
         "function": {"name": name, "arguments": args}}]}


def _final(text: str) -> dict:
    return {"role": "assistant", "content": text}


class AutoAgentTest(unittest.TestCase):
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
        self.storage.set_setting("llm", {"connections": [
            {"id": "c1", "provider": "deepseek", "base_url": "https://api.deepseek.com",
             "model": "deepseek-chat", "api_key": "sk-test"}]})
        self.task_id = self.storage.add_auto_task(
            "每日进展", "汇总今天的开发进展",
            schedule={"kind": "daily", "time": "22:00"})
        self.task = self.storage.get_auto_task(self.task_id)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        try:
            os.unlink(self.db_path)
        except OSError:
            pass

    def _patch_turns(self, *responses):
        """按序返回预设轮次；用尽后返回一段收尾正文。"""
        queue = list(responses)

        def fake(messages, cfg, **kwargs):
            if queue:
                return queue.pop(0), None
            return _final("收尾正文"), None

        return mock.patch("vigil.reports.llm_tool_turn", side_effect=fake)

    # ---------- 正常路径 ----------

    def test_tool_calls_recorded_and_report_saved(self):
        with self._patch_turns(
                _turn("list_tables", "{}", "c1"),
                _turn("query_sql", '{"sql": "SELECT * FROM todos"}', "c2"),
                _turn("finish", '{"report_md": "# 今日进展\\n完成 3 项"}', "c3")):
            result = auto_agent.run_task(self.storage, self.task, trigger="manual")

        self.assertEqual(result["status"], "ok")
        self.assertIn("今日进展", result["output_md"])

        run = self.storage.get_auto_run(result["run_id"])
        self.assertEqual(run["status"], "ok")
        titles = [s["title"] for s in run["steps"]]
        self.assertIn("查看有哪些数据表", titles)
        self.assertIn("查询数据", titles)
        self.assertIn("生成报告", titles)
        # 查询语句本身留在步骤里，便于事后复核 AI 取了什么数
        sql_step = next(s for s in run["steps"] if s["title"] == "查询数据")
        self.assertIn("SELECT * FROM todos", sql_step["detail"])

    def test_task_last_status_written_back(self):
        with self._patch_turns(_turn("finish", '{"report_md": "# ok"}', "c1")):
            auto_agent.run_task(self.storage, self.task)
        task = self.storage.get_auto_task(self.task_id)
        self.assertEqual(task["last_status"], "ok")
        self.assertGreater(task["last_run"], 0)

    def test_rejected_sql_is_fed_back_to_ai(self):
        """写语句被拒时，拒绝理由要回到对话里，AI 才有机会改查询。"""
        seen = []

        def fake(messages, cfg, **kwargs):
            seen.append(messages)
            if len(seen) == 1:
                return _turn("query_sql", '{"sql": "DELETE FROM todos"}'), None
            return _turn("finish", '{"report_md": "# ok"}'), None

        with mock.patch("vigil.reports.llm_tool_turn", side_effect=fake):
            result = auto_agent.run_task(self.storage, self.task)

        self.assertEqual(result["status"], "ok")
        tool_msgs = [m for m in seen[-1] if m.get("role") == "tool"]
        self.assertTrue(tool_msgs)
        self.assertIn("只读", tool_msgs[0]["content"])

    def test_on_step_callback_fires(self):
        seen = []
        with self._patch_turns(_turn("finish", '{"report_md": "# ok"}', "c1")):
            auto_agent.run_task(self.storage, self.task, on_step=seen.append)
        self.assertTrue(seen)
        self.assertIn("生成报告", [s["title"] for s in seen])

    # ---------- 失败与降级 ----------

    def test_missing_key_fails_with_hint(self):
        self.storage.set_setting("llm", {"connections": []})
        result = auto_agent.run_task(self.storage, self.task)
        self.assertEqual(result["status"], "failed")
        self.assertIn("AI 设置", result["error"])
        run = self.storage.get_auto_run(result["run_id"])
        self.assertEqual(run["status"], "failed")
        self.assertEqual(self.storage.get_auto_task(self.task_id)["last_status"], "failed")

    def test_llm_error_is_recorded(self):
        with mock.patch("vigil.reports.llm_tool_turn",
                        return_value=(None, "连接超时")):
            result = auto_agent.run_task(self.storage, self.task)
        self.assertEqual(result["status"], "failed")
        self.assertIn("连接超时", result["error"])

    def test_empty_output_fails_loudly(self):
        with self._patch_turns(_final("   ")):
            result = auto_agent.run_task(self.storage, self.task)
        self.assertEqual(result["status"], "failed")
        self.assertIn("未产出", result["error"])

    def test_stop_request_respected(self):
        with self._patch_turns(_turn("list_tables", "{}", "c1")):
            result = auto_agent.run_task(
                self.storage, self.task, should_stop=lambda: True)
        self.assertEqual(result["status"], "failed")
        self.assertIn("停止", result["error"])

    # ---------- 投递 ----------

    def test_deliver_failure_keeps_local_report(self):
        self.storage.update_auto_task(self.task_id, deliver={
            "type": "http", "url": "http://127.0.0.1:9/hook", "method": "POST"})
        task = self.storage.get_auto_task(self.task_id)
        with self._patch_turns(_turn("finish", '{"report_md": "# 仍要留档"}', "c1")):
            result = auto_agent.run_task(self.storage, task)
        self.assertEqual(result["status"], "ok")           # 产物有效
        self.assertFalse(result["deliver_ok"])             # 但投递失败
        self.assertIn("仍要留档",
                      self.storage.get_auto_run(result["run_id"])["output_md"])

    def test_deliver_posts_payload(self):
        self.storage.update_auto_task(self.task_id, deliver={
            "type": "http", "url": "http://example.com/hook", "method": "POST",
            "headers": {"X-Token": "t"}})
        task = self.storage.get_auto_task(self.task_id)
        captured = {}

        class FakeResp:
            status = 200

            def read(self, _n=None):
                return b'{"ok":true}'

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        def fake_urlopen(req, timeout=None):
            captured["url"] = req.full_url
            captured["method"] = req.get_method()
            captured["token"] = req.headers.get("X-token")
            captured["body"] = req.data.decode("utf-8")
            return FakeResp()

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), \
                self._patch_turns(_turn("finish", '{"report_md": "# 报告正文"}', "c1")):
            result = auto_agent.run_task(self.storage, task)

        self.assertTrue(result["deliver_ok"])
        self.assertEqual(captured["url"], "http://example.com/hook")
        self.assertEqual(captured["method"], "POST")
        self.assertEqual(captured["token"], "t")
        self.assertIn("报告正文", captured["body"])


if __name__ == "__main__":
    unittest.main()
