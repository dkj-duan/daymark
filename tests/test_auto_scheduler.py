"""自动化任务的调度契约。

到点判定与防重是这块最容易出错的地方（重复执行 = 用户被重复打扰 / 重复提交），
所以逐条钉住：到点才跑、每天只跑一次、跨重启不重跑、禁用的不跑、每周任务认星期。
"""
import datetime
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_http import Fixture
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class AutoSchedulerTest(unittest.TestCase):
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

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        try:
            os.unlink(self.db_path)
        except OSError:
            pass

    def _task(self, **schedule):
        conf = {"kind": "daily", "time": "00:00"}
        conf.update(schedule)
        return self.storage.add_auto_task("每日任务", "目标", schedule=conf)

    # ---------- 到点判定 ----------

    def test_due_task_enqueued_once(self):
        self._task()
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 1)
            # 第二轮检查：任务仍在 inflight / 已打标，不能再入队
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 1)

    def test_disabled_task_skipped(self):
        self._task()
        self.storage.update_auto_task(
            self.storage.list_auto_tasks()[0]["id"], enabled=False)
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 0)

    def test_weekly_other_weekday_skipped(self):
        other = (datetime.datetime.now().weekday() + 1) % 7
        self._task(kind="weekly", day=other)
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 0)

    def test_weekly_same_weekday_enqueued(self):
        today = datetime.datetime.now().weekday()
        self._task(kind="weekly", day=today)
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 1)

    # ---------- 防重 ----------

    def test_already_run_this_period_skipped(self):
        """last_run 落在本次到点之后 → 视为已跑过（跨重启同样生效）。"""
        task_id = self._task()
        self.storage.mark_auto_task_run(task_id, "ok")
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 0)

    def test_last_run_before_due_still_runs(self):
        """昨天跑过不影响今天——防重只认「本次到点之后」。"""
        task_id = self._task()
        yesterday = int((datetime.datetime.now()
                         - datetime.timedelta(days=1)).timestamp() * 1000)
        self.storage._execute("UPDATE auto_tasks SET last_run = ? WHERE id = ?",
                              (yesterday, task_id))
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 1)

    # ---------- 执行入口 ----------

    def test_run_auto_task_calls_agent_and_clears_inflight(self):
        task_id = self._task()
        self.scheduler._auto_inflight.add(task_id)
        with mock.patch("vigil.auto_engine.run_task",
                        return_value={"status": "ok"}) as run:
            self.scheduler._run_auto_task(task_id)
        run.assert_called_once()
        self.assertEqual(run.call_args[1]["trigger"], "schedule")
        self.assertNotIn(task_id, self.scheduler._auto_inflight)

    def test_run_auto_task_survives_agent_crash(self):
        """引擎抛异常不能把调度线程带走，inflight 也要清干净。"""
        task_id = self._task()
        self.scheduler._auto_inflight.add(task_id)
        with mock.patch("vigil.auto_engine.run_task", side_effect=RuntimeError("boom")):
            self.scheduler._run_auto_task(task_id)     # 不该抛出
        self.assertNotIn(task_id, self.scheduler._auto_inflight)

    def test_run_auto_task_skips_disabled(self):
        task_id = self._task()
        self.storage.update_auto_task(task_id, enabled=False)
        with mock.patch("vigil.auto_engine.run_task") as run:
            self.scheduler._run_auto_task(task_id)
        run.assert_not_called()


class AutoNotifyTest(unittest.TestCase):
    """跑完的结果通知（deliver.notify：never / failure（默认）/ always）。

    定时任务无人值守——成败必须推得到人，所以门控逻辑要钉死：
    默认只在失败时提醒（成功不打扰），失败通知要带原因。
    """

    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.storage = Storage(self.db_path)
        self.sent = []

        class _Recorder:
            def send_state(self, mon, event, message, duration_ms=None):
                self.calls.append((mon, event, message))
                return []

        self.recorder = _Recorder()
        self.recorder.calls = self.sent
        self.scheduler = Scheduler(self.storage, self.recorder,
                                   threading.Event())

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        try:
            os.unlink(self.db_path)
        except OSError:
            pass

    def _task(self, notify):
        return {"id": 1, "name": "流程测试", "deliver": {"notify": notify}}

    def test_default_notifies_only_on_failure(self):
        ok = {"status": "ok", "output_md": "x" * 50, "error": ""}
        self.scheduler._notify_auto_result(self._task("failure"), ok, 1200)
        self.assertEqual(self.sent, [])                       # 成功不打扰
        bad = {"status": "failed", "output_md": "", "error": "命令退出码 3：boom"}
        self.scheduler._notify_auto_result(self._task("failure"), bad, 3000)
        self.assertEqual(len(self.sent), 1)
        mon, event, message = self.sent[0]
        self.assertEqual(event, "auto")
        self.assertEqual(mon["name"], "流程测试")
        self.assertIn("执行失败", message)
        self.assertIn("命令退出码 3", message)                 # 失败带原因
        self.assertIn("3s", message)

    def test_always_and_never_modes(self):
        ok = {"status": "ok", "output_md": "y" * 20, "error": ""}
        self.scheduler._notify_auto_result(self._task("always"), ok, 500)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("执行成功", self.sent[0][2])
        self.sent.clear()
        bad = {"status": "failed", "output_md": "", "error": "x"}
        self.scheduler._notify_auto_result(self._task("never"), bad, 500)
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()