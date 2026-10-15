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

    # ---------- 间隔调度（kind=interval） ----------

    def test_interval_never_run_fires_immediately(self):
        """间隔任务从未跑过：启用后第一轮检查就跑（不等某个固定时刻）。"""
        self._task(kind="interval", hours=6)
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 1)

    def test_interval_within_gap_skipped(self):
        task_id = self._task(kind="interval", hours=6)
        self.storage.mark_auto_task_run(task_id, "ok")   # last_run=现在
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 0)       # 间隔未到，绝不重入

    def test_interval_due_after_gap(self):
        task_id = self._task(kind="interval", hours=1)
        old = int((datetime.datetime.now()
                   - datetime.timedelta(hours=2)).timestamp() * 1000)
        self.storage._execute("UPDATE auto_tasks SET last_run = ? WHERE id = ?",
                              (old, task_id))
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 1)

    def test_time_scheduler_ignores_chain_kind(self):
        """链式任务没有时刻表，绝不从时间调度点燃（由 _fire_chain_tasks 负责）。"""
        self._task(kind="chain", task_id=999)
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 0)

    # ---------- 任务链（kind=chain） ----------

    def _mk(self, name, schedule=None):
        return self.storage.add_auto_task(
            name, "目标", schedule=schedule or {"kind": "daily", "time": "00:00"},
            graph={"nodes": [{"id": "n1", "type": "shell_run",
                              "params": {"command": "echo x"}}]})

    def test_chain_fires_after_upstream_ok(self):
        up = self._mk("上游任务")
        down = self._mk("下游任务", schedule={"kind": "chain", "task_id": up})
        with mock.patch("vigil.auto_engine.run_task",
                        return_value={"status": "ok"}), \
                mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._run_auto_task(up)
        self.assertEqual(submit.call_count, 1)
        args = submit.call_args.args
        self.assertEqual(args[1], down)                # 下游任务被点燃
        self.assertEqual(args[3], "chain")             # trigger=chain
        self.assertEqual(args[5], 1)                   # 深度 +1

    def test_chain_not_fired_on_failure(self):
        """失败的链不往下传——下游等上游真正成功。"""
        up = self._mk("上游任务")
        self._mk("下游任务", schedule={"kind": "chain", "task_id": up})
        with mock.patch("vigil.auto_engine.run_task",
                        return_value={"status": "failed"}), \
                mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._run_auto_task(up)
        self.assertEqual(submit.call_count, 0)

    def test_chain_depth_guard(self):
        """A→B→A 这类环：深度封顶后不再点燃，绝不互相点燃到天荒地老。"""
        up = self._mk("上游任务")
        self._mk("下游任务", schedule={"kind": "chain", "task_id": up})
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._fire_chain_tasks(
                up, depth=self.scheduler.CHAIN_DEPTH_MAX)
        self.assertEqual(submit.call_count, 0)

    def test_chain_skipped_when_downstream_busy(self):
        up = self._mk("上游任务")
        down = self._mk("下游任务", schedule={"kind": "chain", "task_id": up})
        self.scheduler._auto_inflight.add(down)
        with mock.patch("vigil.auto_engine.run_task",
                        return_value={"status": "ok"}), \
                mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._run_auto_task(up)
        self.assertEqual(submit.call_count, 0)

    def test_run_task_receives_notifier(self):
        """通知节点靠 run_task 的 notifier 线程——断开就只剩留痕。"""
        task_id = self._mk("带通知的任务")
        with mock.patch("vigil.auto_engine.run_task", return_value={"status": "ok"}) as run:
            self.scheduler._run_auto_task(task_id)
        self.assertIs(run.call_args.kwargs.get("notifier"), self.notifier)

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

    def test_run_auto_task_skips_disabled_for_schedule(self):
        """定时触发下停用不跑——但传入的 run 行必须收尾。
        留 running 的后果是前端永远转圈 + 再点「立即运行」变 409。"""
        task_id = self._task()
        self.storage.update_auto_task(task_id, enabled=False)
        run_id = self.storage.start_auto_run(task_id, "schedule")
        with mock.patch("vigil.auto_engine.run_task") as run:
            self.scheduler._run_auto_task(task_id, run_id, "schedule")
        run.assert_not_called()
        row = self.storage.get_auto_run(run_id)
        self.assertEqual(row["status"], "failed")
        self.assertIn("停用", row["error"])
        self.assertNotIn(task_id, self.scheduler._auto_inflight)

    def test_run_auto_task_allows_manual_on_disabled_task(self):
        """停用只关自动调度：用户点「立即运行」是显式意图，必须照跑。"""
        task_id = self._task()
        self.storage.update_auto_task(task_id, enabled=False)
        run_id = self.storage.start_auto_run(task_id, "manual")
        self.scheduler._auto_inflight.add(task_id)
        with mock.patch("vigil.auto_engine.run_task",
                        return_value={"status": "ok"}) as run:
            self.scheduler._run_auto_task(task_id, run_id, "manual")
        run.assert_called_once()
        self.assertEqual(run.call_args[1]["trigger"], "manual")
        self.assertNotIn(task_id, self.scheduler._auto_inflight)

    def test_run_auto_task_abandons_run_when_task_gone(self):
        """任务不在（执行前被删）同样不许把 run 行丢在半路。"""
        task_id = self._task()
        run_id = self.storage.start_auto_run(task_id, "manual")
        self.storage.delete_auto_task(task_id, delete_runs=False)
        with mock.patch("vigil.auto_engine.run_task") as run:
            self.scheduler._run_auto_task(task_id, run_id, "manual")
        run.assert_not_called()
        row = self.storage.get_auto_run(run_id)
        self.assertEqual(row["status"], "failed")
        self.assertIn("删除", row["error"])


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

    def test_success_notification_carries_output_digest(self):
        """成功通知要带产物开头一段——光看「执行成功」不知道跑出了啥。"""
        ok = {"status": "ok", "output_md": "本日新增待办 3 条，全部完成。\n详情略",
              "error": ""}
        self.scheduler._notify_auto_result(self._task("always"), ok, 900)
        self.assertIn("本日新增待办 3 条", self.sent[0][2])

    def test_skipped_notified_under_failure_mode(self):
        """skip_empty 跳过不算失败，但「等着产出却啥都没有」必须让用户知道。"""
        skipped = {"status": "skipped", "output_md": "", "error": ""}
        self.scheduler._notify_auto_result(self._task("failure"), skipped, 800)
        self.assertEqual(len(self.sent), 1)
        mon, event, message = self.sent[0]
        self.assertEqual(event, "auto")
        self.assertIn("已跳过", message)
        self.assertIn("无数据", message)


if __name__ == "__main__":
    unittest.main()