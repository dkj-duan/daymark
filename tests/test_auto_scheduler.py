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
        task_id = self.storage.add_auto_task("每日任务", "目标", schedule=conf)
        # 存量任务口径：created_at 回拨到昨天，才代表「今天到点之前就已存在」。
        # 新建任务不参与补跑（见 scheduler._missed_today），今天建的任务当今天
        # 那次已错过——用「刚建好」的时间去测到点判定只会测出「不跑」。
        self._backdate(task_id, 25 * 3_600_000)
        return task_id

    def _new_task(self, **schedule):
        """刚保存的新任务（created_at=现在），测「新建不补跑」。"""
        conf = {"kind": "daily", "time": "00:00"}
        conf.update(schedule)
        return self.storage.add_auto_task("新任务", "目标", schedule=conf)

    def _backdate(self, task_id, ms: int):
        """把 created_at 往前拨，模拟「这个任务早就建好了」。"""
        t = int(datetime.datetime.now().timestamp() * 1000) - ms
        self.storage._execute("UPDATE auto_tasks SET created_at = ? WHERE id = ?",
                              (t, task_id))

    def _today_due_ms(self, hour: int, minute: int) -> int:
        """今天 HH:MM 的毫秒时间戳（用来摆「创建在到点之前 / 之后」）。"""
        due = datetime.datetime.now().replace(hour=hour, minute=minute,
                                              second=0, microsecond=0)
        return int(due.timestamp() * 1000)

    # ---------- 到点判定 ----------

    def test_weekdays_excludes_weekend(self):
        self._task(kind="weekdays")
        now = datetime.datetime.now()
        saturday = now + datetime.timedelta(days=(5 - now.weekday()) % 7)
        monday = saturday + datetime.timedelta(days=2)
        with mock.patch("vigil.scheduler.datetime.datetime") as clock, \
                mock.patch.object(self.scheduler, "_submit_auto") as submit:
            clock.now.return_value = saturday
            self.scheduler._check_auto_tasks()
            submit.assert_not_called()
            clock.now.return_value = monday
            self.scheduler._check_auto_tasks()
            submit.assert_called_once()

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

    # ---------- 新建任务不补跑 ----------

    def test_new_task_does_not_catch_up_today(self):
        """新建任务：今天的到点时刻在创建之前 → 今天不补跑，等下一个周期。

        2026-10 真实反馈：09:00 的任务下午建好，30 秒内它自己就跑了一次，
        用户以为「保存会执行」（日志里正是 `trigger=schedule`）。"""
        task_id = self._new_task()
        self.assertGreater(int(self.storage.get_auto_task(task_id)["created_at"]),
                           self._today_due_ms(0, 0))
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 0)
            # 也别把「今天已触发」打上标：否则明天正常那次会被自己挡掉
            self.assertEqual(self.scheduler._auto_fired, set())

    def test_task_created_before_due_still_catches_up(self):
        """创建在到点之前、进程到点之后才扫到（重启/休眠）→ 照旧补跑。

        这是「补跑」本身的存在理由：不补，错过的那一刻就永远丢了。"""
        task_id = self._new_task()
        self.storage._execute("UPDATE auto_tasks SET created_at = ? WHERE id = ?",
                              (self._today_due_ms(0, 0) - 60_000, task_id))
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 1)

    def test_new_weekly_task_does_not_catch_up_today(self):
        """每周任务同一口径：今天正是那一天、但时刻已过且任务是刚建的 → 不跑。"""
        today = datetime.datetime.now().weekday()
        self._new_task(kind="weekly", day=today)
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 0)

    # ---------- 间隔调度（kind=interval） ----------

    def test_new_interval_task_waits_one_interval(self):
        """间隔任务同理：从**创建时刻**起算一个完整间隔，不立刻首跑。"""
        self._new_task(kind="interval", hours=6)
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 0)

    def test_interval_never_run_fires_after_created_gap(self):
        """存量间隔任务从未跑过（last_run=0）→ 到点就补跑，别被新建口径误伤。"""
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

    # ---------- 异常收尾（僵尸 run 行） ----------

    def test_run_auto_task_engine_crash_finishes_run_row(self):
        """执行引擎中途抛异常：run 行必须收尾成 failed、错误信息可见。

        留 running 的后果：前端永远轮询转圈，再点「立即运行」被并发检查顶成
        409（api/auto.py 按最近 5 条 run 有无 running 判），任务等于锁死。
        """
        task_id = self._task()
        run_id = self.storage.start_auto_run(task_id, "manual")
        self.scheduler._auto_inflight.add(task_id)
        with mock.patch("vigil.auto_engine.run_task",
                        side_effect=RuntimeError("boom")):
            self.scheduler._run_auto_task(task_id, run_id, "manual")  # 不该抛出
        row = self.storage.get_auto_run(run_id)
        self.assertEqual(row["status"], "failed")
        self.assertIn("执行异常", row["error"])
        self.assertNotIn(task_id, self.scheduler._auto_inflight)
        # 「立即运行」的 409 判定口径（api/auto.py）：最近 5 条 run 不许有 running
        self.assertFalse(any(r["status"] == "running"
                             for r in self.storage.list_auto_runs(task_id, 5)))

    def test_engine_crash_without_run_id_sweeps_engine_created_row(self):
        """定时触发的 run 行是引擎内部新建的，异常抛出时调度器手里 run_id=None——
        按任务找最近一条 running 收尾，别把僵尸留给「立即运行」。"""
        task_id = self._task()
        run_id = self.storage.start_auto_run(task_id, "schedule")
        with mock.patch("vigil.auto_engine.run_task",
                        side_effect=RuntimeError("boom")):
            self.scheduler._run_auto_task(task_id)          # run_id=None（定时口径）
        row = self.storage.get_auto_run(run_id)
        self.assertEqual(row["status"], "failed")
        self.assertIn("执行异常", row["error"])

    def test_crash_after_run_finished_keeps_real_result(self):
        """run_task 自己收尾之后才炸（通知/链式环节）：真实结果不许被改写成 failed。"""
        task_id = self._task()
        run_id = self.storage.start_auto_run(task_id, "manual")

        def done_engine(storage, task, **kw):
            storage.finish_auto_run(run_id, "ok", output_md="干完了")
            return {"status": "ok"}

        with mock.patch("vigil.auto_engine.run_task", done_engine), \
                mock.patch.object(self.scheduler, "_notify_auto_result",
                                  side_effect=RuntimeError("notify boom")):
            self.scheduler._run_auto_task(task_id, run_id, "manual")
        self.assertEqual(self.storage.get_auto_run(run_id)["status"], "ok")

    # ---------- 入队失败收尾（_pool.submit 保护） ----------

    def test_submit_auto_run_pool_failure_cleans_up(self):
        """submit 抛错（shutdown/池满）：inflight 清掉、run 行收尾，别留锁死。"""
        task_id = self._task()
        run_id = self.storage.start_auto_run(task_id, "manual")
        with mock.patch.object(
                self.scheduler._pool, "submit",
                side_effect=RuntimeError("cannot schedule new futures after shutdown")):
            self.scheduler.submit_auto_run(task_id, run_id, "manual")
        self.assertNotIn(task_id, self.scheduler._auto_inflight)
        row = self.storage.get_auto_run(run_id)
        self.assertEqual(row["status"], "failed")
        self.assertIn("入队", row["error"])

    def test_schedule_submit_failure_retries_next_round(self):
        """定时入队失败：当天防重标要撤掉，下一轮还能再触发（不静默丢今天的这一次）。"""
        self._task()
        with mock.patch.object(self.scheduler._pool, "submit",
                               side_effect=RuntimeError("shutdown")):
            self.scheduler._check_auto_tasks()
        self.assertEqual(self.scheduler._auto_inflight, set())
        self.assertEqual(self.scheduler._auto_fired, set())
        with mock.patch.object(self.scheduler._pool, "submit") as submit:
            self.scheduler._check_auto_tasks()
            self.assertEqual(submit.call_count, 1)           # 下一轮照常入队

    def test_chain_submit_failure_cleans_up(self):
        """链式入队同口径：下游的 run 行收尾、inflight 清掉。"""
        up = self._mk("上游任务")
        down = self._mk("下游任务", schedule={"kind": "chain", "task_id": up})
        with mock.patch("vigil.auto_engine.run_task",
                        return_value={"status": "ok"}), \
                mock.patch.object(self.scheduler._pool, "submit",
                                  side_effect=RuntimeError("shutdown")):
            self.scheduler._run_auto_task(up)
        self.assertNotIn(down, self.scheduler._auto_inflight)
        rows = self.storage.list_auto_runs(down, 5)
        self.assertTrue(rows)
        self.assertEqual(rows[0]["status"], "failed")        # 链式新建的那条已收尾
        self.assertIn("入队", rows[0]["error"])


class DevlogReminderTest(unittest.TestCase):
    """开发日志到点提醒：干完活才打标、日志按结果措辞。

    以前 _devlog_fired 先打标再 generate：generate 抛异常当天就永远不会再提醒；
    「已发送」日志也写在结果判断之前，渠道全失败照样报成功。
    """

    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.storage = Storage(self.db_path)
        self.sent = []

        class _Recorder:
            def __init__(self, sent):
                self.sent = sent
                self.result = [("toast", "ok")]

            def send_state(self, mon, event, message, duration_ms=None):
                self.sent.append((event, message))
                return list(self.result)

        self.recorder = _Recorder(self.sent)
        self.scheduler = Scheduler(self.storage, self.recorder, threading.Event())
        self.storage.set_setting(
            "devlog", {"enabled": True, "time": "00:00:00", "auto_generate": True})

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        try:
            os.unlink(self.db_path)
        except OSError:
            pass

    def _today(self):
        return datetime.datetime.now().strftime("%Y-%m-%d")

    def test_generate_crash_does_not_mark_fired(self):
        """generate 抛异常当天还要能再提醒（先打标 = 抛异常就永远哑火）。"""
        with mock.patch("vigil.devlog.generate", side_effect=RuntimeError("boom")):
            self.scheduler._check_devlog_reminder()
        self.assertNotIn(self._today(), self.scheduler._devlog_fired)
        self.assertEqual(self.sent, [])

    def test_marks_only_after_delivery_and_log_by_result(self):
        """送达成功才打标；没送达的轮次绝不写「已发送」。"""
        self.recorder.result = [("toast", "失败：x")]
        with mock.patch("vigil.devlog.generate",
                        return_value={"source": "template"}):
            with self.assertLogs("vigil.scheduler", level="INFO") as cm:
                self.scheduler._check_devlog_reminder()
        self.assertNotIn(self._today(), self.scheduler._devlog_fired)
        self.assertFalse(any("已发送" in line for line in cm.output))
        self.assertTrue(any("均未成功" in line for line in cm.output))
        self.recorder.result = [("toast", "ok")]
        with mock.patch("vigil.devlog.generate",
                        return_value={"source": "template"}):
            with self.assertLogs("vigil.scheduler", level="INFO") as cm:
                self.scheduler._check_devlog_reminder()
        self.assertIn(self._today(), self.scheduler._devlog_fired)
        self.assertTrue(any("已发送" in line for line in cm.output))
        self.sent.clear()
        self.scheduler._check_devlog_reminder()   # 打了标就不再重复提醒
        self.assertEqual(self.sent, [])

    def test_no_channel_warns_and_retries(self):
        """一个渠道都没配：措辞点明没发送、不打标（与待办/倒数日同口径）。"""
        self.recorder.result = []
        with mock.patch("vigil.devlog.generate",
                        return_value={"source": "template"}):
            with self.assertLogs("vigil.scheduler", level="INFO") as cm:
                self.scheduler._check_devlog_reminder()
        self.assertNotIn(self._today(), self.scheduler._devlog_fired)
        self.assertTrue(any("没有可用通知渠道" in line for line in cm.output))
        self.assertFalse(any("已发送" in line for line in cm.output))
        self.scheduler._check_devlog_reminder()   # 下一轮还会再试
        self.assertEqual(len(self.sent), 2)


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
