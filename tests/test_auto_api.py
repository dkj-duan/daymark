"""自动化任务 API 契约。

钉住三件容易漂移的事：
- 任务的增删改查与调度校验（时间格式、星期范围）；
- 投递 header 的密钥掩码语义：输出只回 ***，留空/*** 保存时保持原值，
  显式 null 才删除（否则用户每次编辑都得重填 token）；
- 数据源预览不得吐出凭据表。
"""
import os
import sys
import tempfile
import threading
import unittest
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
        self.assertEqual(keys, {"local_fetch", "ai_generate"})

    def test_compile_requires_goal(self):
        with self.assertRaises(ApiError):
            self.call("POST", "/api/auto/compile", {"goal": "  "})

    def test_compile_returns_graph_without_saving(self):
        from tests.test_auto_engine import _emit_graph
        msg = _emit_graph([{"id": "n1", "type": "ai_generate",
                            "params": {"prompt": "写周报"}}], notes="一步到位")
        with mock.patch("vigil.reports.llm_tool_turn", return_value=(msg, None)), \
                mock.patch("vigil.settings_contract.llm_config",
                           return_value={"api_key": "sk", "model": "m"}):
            _, data = self.call("POST", "/api/auto/compile",
                                {"goal": "帮我写周报"})
        self.assertEqual(len(data["graph"]["nodes"]), 1)
        self.assertEqual(data["notes"], "一步到位")
        self.assertEqual(self.storage.list_auto_tasks(), [])   # 没落库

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
        # 不传 time 时落到默认 09:00，不算错
        task = self._create(schedule={"kind": "daily"})
        self.assertEqual(task["schedule"]["time"], "09:00")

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

    # ---------- 数据源预览 ----------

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


if __name__ == "__main__":
    unittest.main()
