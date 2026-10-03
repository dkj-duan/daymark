"""调度器状态机单元测试：不启动主循环，直接驱动 apply_result。"""
import datetime
import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import checker
from vigil.scheduler import Runtime, Scheduler
from vigil.storage import Storage


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def send_state(self, mon, event, message, duration_ms=None):
        self.sent.append((event, message, duration_ms))


def result(ok, status="up", latency=12.0, msg="m"):
    return checker.CheckResult(ok, status, latency, msg)


class SchedulerLogicTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = FakeNotifier()
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def add_mon(self, retries=2, notify=True):
        mid = self.storage.add_monitor("m", "http", "http://example.com/",
                                       {"interval": 60, "retries": retries}, notify=notify)
        mon = self.storage.get_monitor(mid)
        self.scheduler.monitors[mid] = mon
        self.scheduler.runtime[mid] = Runtime(next_run=0)
        return mon

    def test_retry_threshold(self):
        mon = self.add_mon(retries=2)
        mid = mon["id"]
        self.scheduler.apply_result(mon, result(False, "down", 0, "fail1"))
        self.assertEqual(self.scheduler.runtime[mid].state, "pending")  # 首检失败未达阈值，保持等待
        self.assertEqual(len(self.storage.incidents(mid)), 0)
        self.scheduler.apply_result(mon, result(False, "down", 0, "fail2"))
        self.assertEqual(self.scheduler.runtime[mid].state, "down")
        incidents = self.storage.incidents(mid)
        self.assertEqual(len(incidents), 1)
        self.assertIsNone(incidents[0]["end_time"])
        self.assertEqual([e[0] for e in self.notifier.sent], ["down"])

    def test_recovery(self):
        mon = self.add_mon(retries=1)
        mid = mon["id"]
        self.scheduler.apply_result(mon, result(False, "down", 0, "down now"))
        self.scheduler.apply_result(mon, result(True, "up", 20, "ok"))
        self.assertEqual(self.scheduler.runtime[mid].state, "up")
        inc = self.storage.incidents(mid)[0]
        self.assertIsNotNone(inc["end_time"])
        events = [e[0] for e in self.notifier.sent]
        self.assertEqual(events, ["down", "up"])
        self.assertIsNotNone(self.notifier.sent[1][2])  # 恢复通知带上故障时长

    def test_degraded_is_ok(self):
        mon = self.add_mon(retries=1)
        mid = mon["id"]
        self.scheduler.apply_result(mon, result(True, "degraded", 3000, "slow"))
        self.assertEqual(self.scheduler.runtime[mid].state, "degraded")
        self.assertEqual(self.notifier.sent, [])
        self.assertEqual(len(self.storage.incidents(mid)), 0)

    def test_no_duplicate_incident_or_notify(self):
        mon = self.add_mon(retries=1)
        mid = mon["id"]
        self.scheduler.apply_result(mon, result(False, "down", 0, "x"))
        self.scheduler.apply_result(mon, result(False, "down", 0, "y"))
        self.assertEqual(len(self.storage.incidents(mid)), 1)
        self.assertEqual([e[0] for e in self.notifier.sent], ["down"])

    def test_notify_disabled(self):
        mon = self.add_mon(retries=1, notify=False)
        self.scheduler.apply_result(mon, result(False, "down", 0, "x"))
        self.assertEqual(self.notifier.sent, [])
        self.assertEqual(self.scheduler.runtime[mon["id"]].state, "down")  # 事件照开

    def test_retries_counted_across_ok_reset(self):
        mon = self.add_mon(retries=2)
        mid = mon["id"]
        self.scheduler.apply_result(mon, result(False, "down", 0, "f1"))
        self.scheduler.apply_result(mon, result(True, "up", 10, "ok"))  # 成功清零失败计数
        self.assertEqual(self.scheduler.runtime[mid].fails, 0)
        self.scheduler.apply_result(mon, result(False, "down", 0, "f1'"))
        self.assertEqual(self.scheduler.runtime[mid].state, "up")

    def test_reload_creates_and_removes_runtime(self):
        mid = self.storage.add_monitor("a", "http", "http://a.com/", {"interval": 30})
        self.scheduler.reload()
        self.assertIn(mid, self.scheduler.runtime)
        self.storage.delete_monitor(mid)
        self.scheduler.reload()
        self.assertNotIn(mid, self.scheduler.runtime)

    def test_reload_restores_down_state_after_restart(self):
        mid = self.storage.add_monitor("a", "http", "http://a.com/", {"interval": 30, "retries": 1})
        self.storage.open_incident(mid, 12345, "重启前就挂了")
        self.scheduler.reload()
        self.assertEqual(self.scheduler.runtime[mid].state, "down")


class AutoSyncKindsTest(unittest.TestCase):
    """自动同步决策：纯查询不起线程，直接驱动 _auto_sync_kinds。"""

    SYNC_OK = {"enabled": True, "bucket": "bk", "access_key_id": "ak",
               "access_key_secret": "sk"}

    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = FakeNotifier()
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def test_off_by_default_and_without_cfg(self):
        self.assertEqual(self.scheduler._auto_sync_kinds(), [])   # 默认关
        cfg = dict(self.SYNC_OK)
        self.storage.set_setting("sync", cfg)                     # 配了但开关没开
        self.assertEqual(self.scheduler._auto_sync_kinds(), [])
        cfg["auto_sync"] = True
        cfg.pop("bucket")                                         # 开了但没配桶
        self.storage.set_setting("sync", cfg)
        self.assertEqual(self.scheduler._auto_sync_kinds(), [])

    def test_push_when_dirty_pull_by_interval(self):
        cfg = dict(self.SYNC_OK, auto_sync=True)
        self.storage.set_setting("sync", cfg)
        # 脏（新笔记）+ 从未拉过：push + pull（首次引导拉取）
        self.storage.add_note(title="待同步")
        self.assertEqual(self.scheduler._auto_sync_kinds(), ["push", "pull"])
        # 刚拉过、无改动：空
        self.storage.set_sync_state("last_pull_at", int(time.time() * 1000))
        self.storage.set_sync_state("last_push_at", 9_999_999_999_999)
        self.assertEqual(self.scheduler._auto_sync_kinds(), [])
        # 超过 auto_sync_sec：仅 pull（不脏不推）
        self.storage.set_sync_state("last_pull_at", 0)
        self.assertEqual(self.scheduler._auto_sync_kinds(), ["pull"])

    def test_push_throttle_gap(self):
        """推送节流：auto_sync_sec=60 时行为同旧 60s 防抖——30s 内攒着，61s 后放行。"""
        cfg = dict(self.SYNC_OK, auto_sync=True, auto_sync_sec=60)
        self.storage.set_setting("sync", cfg)
        self.storage.add_note(title="改动一")
        self.storage.set_sync_state("last_push_at", int(time.time() * 1000) - 30_000)
        # 30s 前刚成功推过：push 被节流（pull 的首次引导不受影响）
        kinds = self.scheduler._auto_sync_kinds()
        self.assertNotIn("push", kinds)
        self.storage.set_sync_state("last_push_at", int(time.time() * 1000) - 61_000)
        self.assertIn("push", self.scheduler._auto_sync_kinds())

    def test_push_honors_auto_sync_sec(self):
        """自动上传与拉取共用 auto_sync_sec：设 15 分钟，1 分钟前的推送戳不放行。"""
        cfg = dict(self.SYNC_OK, auto_sync=True, auto_sync_sec=900)
        self.storage.set_setting("sync", cfg)
        self.storage.add_note(title="改动一")
        self.storage.set_sync_state("last_push_at", int(time.time() * 1000) - 61_000)
        # 61s 前推过 + 间隔 15 分钟：push 攒着（旧实现这里就会推）
        self.assertNotIn("push", self.scheduler._auto_sync_kinds())
        self.storage.set_sync_state("last_push_at", int(time.time() * 1000) - 901_000)
        self.assertIn("push", self.scheduler._auto_sync_kinds())

    def test_pull_backoff_after_failed_attempt(self):
        """拉取失败也按设定间隔退避：刚尝试过（attempt 戳新鲜）不再拉。"""
        cfg = dict(self.SYNC_OK, auto_sync=True)
        self.storage.set_setting("sync", cfg)
        now = time.time() * 1000
        self.storage.set_sync_state("last_pull_attempt_at", now - 10_000)
        self.assertEqual(self.scheduler._auto_sync_kinds(), [])
        self.storage.set_sync_state("last_pull_attempt_at", now - 400_000)
        self.assertIn("pull", self.scheduler._auto_sync_kinds())


class AutoReportPeriodTest(unittest.TestCase):
    """自动周报的周期口径：上一完整周（上周一～上周日），不是"本周至今"。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.scheduler = Scheduler(self.storage, FakeNotifier(), threading.Event())

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def test_weekly_period_is_last_complete_week(self):
        today = datetime.date.today()
        self.storage.set_setting("report", {
            "weekly_day": today.weekday(),   # 今天就是生成日
            "weekly_time": "00:01",          # 时刻已过，必然触发
            "email_enabled": False,
        })
        self.scheduler._auto_generate_reports()
        last_monday = today - datetime.timedelta(days=today.weekday() + 7)
        this_monday = today - datetime.timedelta(days=today.weekday())
        self.assertIsNotNone(self.storage.get_report("weekly", last_monday.isoformat()))
        self.assertIsNone(self.storage.get_report("weekly", this_monday.isoformat()))


if __name__ == "__main__":
    unittest.main()
