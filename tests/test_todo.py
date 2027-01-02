"""待办模块单测：存储 CRUD / 视图计数 / 重复滚动 / 到期提醒 / API 全流程。"""
import datetime
import json
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage, next_repeat_due


def _day_bounds():
    now = datetime.datetime.now()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + datetime.timedelta(days=1)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def _ms(**kw):
    return int((datetime.datetime.now() + datetime.timedelta(**kw)).timestamp() * 1000)


class NextRepeatDueTest(unittest.TestCase):
    """四种重复规则的滚动计算。"""

    def _dt(self, ms):
        return datetime.datetime.fromtimestamp(ms / 1000)

    def test_daily_adds_one_day(self):
        base = _ms(days=3, hours=2)
        got = self._dt(next_repeat_due("daily", base))
        want = self._dt(base) + datetime.timedelta(days=1)
        self.assertEqual(got, want)

    def test_weekly_adds_seven_days(self):
        base = _ms(days=3)
        got = self._dt(next_repeat_due("weekly", base))
        want = self._dt(base) + datetime.timedelta(days=7)
        self.assertEqual(got, want)

    def test_weekdays_skips_weekend(self):
        # 找一个周五 10:00 作为基准
        d = datetime.datetime.now().replace(hour=10, minute=0, second=0, microsecond=0)
        while d.weekday() != 4:  # 4=周五
            d += datetime.timedelta(days=1)
        got = self._dt(next_repeat_due("weekdays", int(d.timestamp() * 1000)))
        self.assertEqual(got.weekday(), 0)          # 周一
        self.assertEqual((got - d).days, 3)         # 周五 → 周一

    def test_monthly_clamps_to_month_end(self):
        d = datetime.datetime(2026, 1, 31, 9, 30)
        got = self._dt(next_repeat_due("monthly", int(d.timestamp() * 1000)))
        self.assertEqual((got.year, got.month, got.day), (2026, 2, 28))

    def test_unknown_repeat_returns_base(self):
        base = _ms(days=1)
        self.assertEqual(next_repeat_due("", base), base)
        self.assertEqual(next_repeat_due("yearly", base), base)


class TodoStorageTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.day_start, self.day_end = _day_bounds()

    def tearDown(self):
        self.st.close()

    def test_add_get_roundtrip(self):
        tid = self.st.add_todo("写周报", notes="周五前", priority=2, tags="工作,报告",
                               due_at=_ms(days=1), remind_at=_ms(hours=1),
                               repeat="weekly",
                               subtasks=json.dumps(
                                   [{"id": 1, "title": "汇总", "done": False}],
                                   ensure_ascii=False))
        it = self.st.get_todo(tid)
        self.assertEqual(it["title"], "写周报")
        self.assertEqual(it["priority"], 2)
        self.assertEqual(it["repeat"], "weekly")
        self.assertFalse(it["done"])
        self.assertIn("汇总", it["subtasks"])

    def test_views_and_counts(self):
        self.day_start, self.day_end = _day_bounds()
        overdue = self.st.add_todo("逾期件", due_at=_ms(days=-2))
        # 截止固定在今天 23:00 前，避免跨午夜时「今天」视图不稳定
        today = self.st.add_todo("今天件", due_at=self.day_end - 3600000)
        future = self.st.add_todo("未来件", due_at=_ms(days=5))
        nodue = self.st.add_todo("无截止")
        done = self.st.add_todo("完成件")
        self.st.toggle_todo(done)

        de = self.day_end
        self.assertEqual({t["id"] for t in self.st.todos("today", day_end=de)},
                         {overdue, today})
        self.assertEqual({t["id"] for t in self.st.todos("upcoming", day_end=de)},
                         {future, nodue})
        self.assertEqual({t["id"] for t in self.st.todos("all", day_end=de)},
                         {overdue, today, future, nodue})
        self.assertEqual({t["id"] for t in self.st.todos("done", day_end=de)}, {done})
        c = self.st.todo_counts(self.day_start, self.day_end)
        self.assertEqual(c["today"], 2)      # 含逾期
        self.assertEqual(c["overdue"], 1)
        self.assertEqual(c["upcoming"], 2)   # 未来 + 无截止
        self.assertEqual(c["done"], 1)

    def test_order_pinned_then_due(self):
        late = self.st.add_todo("晚", due_at=_ms(days=3))
        early = self.st.add_todo("早", due_at=_ms(days=1))
        self.st.update_todo(late, pinned=True)
        ids = [t["id"] for t in self.st.todos("all", day_end=self.day_end)]
        self.assertEqual(ids, [late, early])

    def test_sort_modes_and_tags_summary(self):
        low_early = self.st.add_todo("低早", priority=0, due_at=_ms(days=1), tags="工作,日常")
        high_late = self.st.add_todo("高晚", priority=2, due_at=_ms(days=3), tags="工作")
        done_item = self.st.add_todo("已完成", priority=1, tags="历史")
        self.st.toggle_todo(done_item)
        by_pri = [t["id"] for t in self.st.todos("all", day_end=self.day_end, sort="priority")]
        self.assertEqual(by_pri, [high_late, low_early])
        by_due = [t["id"] for t in self.st.todos("all", day_end=self.day_end, sort="due")]
        self.assertEqual(by_due, [low_early, high_late])
        tags = {t["tag"]: t["count"] for t in self.st.todo_tags()}
        self.assertEqual(tags.get("工作"), 2)
        self.assertEqual(tags.get("日常"), 1)
        self.assertEqual(tags.get("历史"), 0)

    def test_filters(self):
        a = self.st.add_todo("买牛奶", tags="生活,采购", priority=0)
        b = self.st.add_todo("买股票", tags="采购", priority=2)
        self.assertEqual({t["id"] for t in self.st.todos(tag="采购", day_end=self.day_end)},
                         {a, b})
        self.assertEqual([t["id"] for t in self.st.todos(tag="股票", day_end=self.day_end)], [])
        self.assertEqual([t["id"] for t in self.st.todos(q="牛奶", day_end=self.day_end)], [a])
        self.assertEqual([t["id"] for t in self.st.todos(priority=2, day_end=self.day_end)], [b])

    def test_toggle_done_roundtrip(self):
        tid = self.st.add_todo("普通件")
        it = self.st.toggle_todo(tid)
        self.assertTrue(it["done"])
        self.assertIsNotNone(it["completed_at"])
        it = self.st.toggle_todo(tid)
        self.assertFalse(it["done"])
        self.assertIsNone(it["completed_at"])

    def test_toggle_repeat_rolls_forward(self):
        due = _ms(hours=-1)
        remind = _ms(hours=-3)
        tid = self.st.add_todo("每天背单词", repeat="daily", due_at=due, remind_at=remind)
        self.st.mark_todo_reminded(tid)  # 先模拟已提醒
        it = self.st.toggle_todo(tid)
        self.assertFalse(it["done"])                       # 不落定为完成
        self.assertFalse(it["reminded"])                   # 提醒标记重置
        self.assertGreater(it["due_at"], due)              # 截止滚动到未来
        self.assertEqual(it["due_at"], next_repeat_due("daily", due))
        # 提醒也必须一起滚动
        self.assertEqual(it["remind_at"], next_repeat_due("daily", remind))
        self.assertGreater(it["remind_at"], remind)

    def test_toggle_repeat_writes_todo_source_not_manual(self):
        tid = self.st.add_todo("重复写日报", repeat="daily",
                               due_at=_ms(hours=-1), notes="写周报草稿")
        self.st.toggle_todo(tid)
        day = datetime.datetime.now().strftime("%Y-%m-%d")
        entries = self.st.report_entries(day=day)
        hits = [e for e in entries if (e.get("title") or "") == "重复写日报"]
        self.assertTrue(hits, "重复任务完成应写入当日日报")
        self.assertEqual(hits[0]["source"], "todo", "不能进「我的记录」")
        # 备注同步到 content，便于日报展示
        self.assertIn("写周报草稿", hits[0].get("content") or "")

    def test_normal_toggle_does_not_duplicate_manual_entry(self):
        """普通完成只靠 todos 表进「完成待办」，不写 manual 条目。"""
        tid = self.st.add_todo("普通任务", notes="备注内容")
        self.st.toggle_todo(tid)
        day = datetime.datetime.now().strftime("%Y-%m-%d")
        entries = self.st.report_entries(day=day)
        hits = [e for e in entries if (e.get("title") or "") == "普通任务"]
        self.assertEqual(hits, [], "普通待办不应再写「我的记录」")
        done = self.st.completed_todos_between(
            int(datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000),
            int((datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
                 + datetime.timedelta(days=1)).timestamp() * 1000),
        )
        self.assertTrue(any(t["id"] == tid for t in done))
        self.assertEqual(done[0]["notes"], "备注内容")

    def test_end_repeat_stops_and_completes(self):
        tid = self.st.add_todo("停止循环", repeat="weekly", due_at=_ms(days=1), notes="最终说明")
        it = self.st.end_todo_repeat(tid)
        self.assertEqual(it["repeat"], "")
        self.assertTrue(it["done"])
        self.assertIsNotNone(it["completed_at"])
        # 进 completed_todos 即可，不写 manual
        day = datetime.datetime.now().strftime("%Y-%m-%d")
        entries = self.st.report_entries(day=day)
        hits = [e for e in entries if (e.get("title") or "") == "停止循环"]
        self.assertEqual(hits, [])
        done = self.st.completed_todos_between(
            int(datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000),
            int((datetime.datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
                 + datetime.timedelta(days=1)).timestamp() * 1000),
        )
        self.assertTrue(any(t["id"] == tid and t["notes"] == "最终说明" for t in done))

    def test_update_resets_reminded_on_time_change(self):
        tid = self.st.add_todo("提醒件", remind_at=_ms(hours=-1))
        self.st.mark_todo_reminded(tid)
        self.st.update_todo(tid, remind_at=_ms(hours=1))
        self.assertFalse(self.st.get_todo(tid)["reminded"])

    def test_delete_and_clear_done(self):
        a = self.st.add_todo("甲")
        b = self.st.add_todo("乙")
        c = self.st.add_todo("丙")
        self.st.toggle_todo(b)
        self.st.toggle_todo(c)
        self.assertTrue(self.st.delete_todo(a))
        self.assertFalse(self.st.delete_todo(a))
        self.assertEqual(self.st.clear_done_todos(), 2)
        self.assertEqual(self.st.count_todos(day_end=self.day_end), 0)

    def test_due_todo_reminders(self):
        tid = self.st.add_todo("到点件", remind_at=_ms(hours=-2))
        self.st.add_todo("未到点", remind_at=_ms(hours=2))
        due = self.st.due_todo_reminders()
        self.assertEqual([t["id"] for t in due], [tid])
        self.st.mark_todo_reminded(tid)
        self.assertEqual(self.st.due_todo_reminders(), [])

    def test_todo_notice_items(self):
        reminded = self.st.add_todo("已提醒", remind_at=_ms(hours=-1), due_at=_ms(hours=2))
        overdue = self.st.add_todo("已逾期", due_at=_ms(hours=-1))
        self.st.add_todo("未来", remind_at=_ms(hours=3), due_at=_ms(days=1))
        done = self.st.add_todo("完成的", remind_at=_ms(hours=-1), due_at=_ms(hours=-1))
        self.st.mark_todo_reminded(reminded)
        self.st.toggle_todo(done)
        items = self.st.todo_notice_items()
        self.assertEqual({t["id"] for t in items}, {reminded, overdue})

    def test_search_todos(self):
        done = self.st.add_todo("完成采购")
        open_ = self.st.add_todo("写采购申请", notes="对比三家供应商")
        self.st.toggle_todo(done)
        hits = self.st.search_todos("采购")
        # 未完成在前，已完成在后
        self.assertEqual([t["id"] for t in hits], [open_, done])
        self.assertEqual(self.st.search_todos("不存在"), [])

    def test_todo_settings_roundtrip(self):
        # 设置读写走 settings 表单键（get_settings/save_settings 已覆盖）
        self.st.set_setting("todo", {"hotkey_enabled": False, "hotkey": "ctrl+shift+t"})
        cfg = self.st.get_setting("todo", {}) or {}
        self.assertFalse(cfg.get("hotkey_enabled", True))
        self.assertEqual(cfg.get("hotkey"), "ctrl+shift+t")


class TodoApiTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.notifier = Notifier(self.st, dashboard_url="http://127.0.0.1:8686")
        self.scheduler = Scheduler(self.st, self.notifier, threading.Event())
        self.api = Api(self.st, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.st.close()

    def _create(self, **overrides):
        body = {"title": "测试待办", "tags": ["工作"], "priority": 2,
                "due_at": _ms(days=1)}
        body.update(overrides)
        return self.api.handle("POST", "/api/todos", {}, body)

    def test_create_and_list(self):
        _, day_end = _day_bounds()
        status, d = self._create(notes="备注", repeat="daily",
                                 due_at=day_end - 3600000)  # 今天 23 点前
        self.assertEqual(status, 200)
        item = d["item"]
        self.assertEqual(item["title"], "测试待办")
        self.assertEqual(item["priority"], 2)
        self.assertEqual(item["repeat"], "daily")
        self.assertEqual(item["tags"], "工作")
        status, d = self.api.handle("GET", "/api/todos", {"view": ["all"]}, {})
        self.assertEqual(status, 200)
        self.assertEqual(d["total"], 1)
        self.assertIn("counts", d)
        self.assertEqual(d["counts"]["today"], 1)

    def test_notices_include_todo_reminders(self):
        self._create(title="到点提醒", remind_at=_ms(hours=-1), due_at=_ms(hours=1))
        # 调度器扫描一次 → 标记 reminded，再进顶栏通知
        self.scheduler._check_todo_reminders()
        status, d = self.api.handle("GET", "/api/notices", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(len(d["todos"]), 1)
        self.assertEqual(d["todos"][0]["title"], "到点提醒")
        self.assertTrue(d["todos"][0]["reminded"])

    def test_todo_reminder_dispatches_channels(self):
        sent = []
        self.notifier.dispatch = lambda mon, event, message, duration_ms=None, *, local_only=False: (
            sent.append((event, mon.get("name"), message)) or [("toast", "ok")]
        )
        self._create(title="开会", remind_at=_ms(minutes=-1), due_at=_ms(hours=2))
        self.scheduler._check_todo_reminders()
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0][0], "todo")
        self.assertEqual(sent[0][1], "开会")
        self.assertIn("截止时间", sent[0][2])
        # 不重复提醒
        self.scheduler._check_todo_reminders()
        self.assertEqual(len(sent), 1)

    def test_todo_reminder_marks_only_on_delivery(self):
        """送达成功才打已提醒标记（以前无条件 mark：渠道抖一下提醒就永远丢了）。"""
        sent = []
        self.notifier.dispatch = lambda *a, **kw: (sent.append(a) or [("toast", "ok")])
        _, d = self._create(title="成功件", remind_at=_ms(minutes=-1),
                            due_at=_ms(hours=2))
        tid = d["item"]["id"]
        self.scheduler._check_todo_reminders()
        self.assertTrue(self.st.get_todo(tid)["reminded"])
        self.assertEqual(self.st.due_todo_reminders(), [])   # 打了标才不再入选
        self.scheduler._check_todo_reminders()
        self.assertEqual(len(sent), 1)                       # 只发一次

    def test_todo_reminder_not_marked_when_all_channels_fail(self):
        """全渠道失败 → 不标记、下一轮还会再发（与倒数日同一口径，失败留给下一轮）。"""
        calls = []

        def fail(mon, event, message, duration_ms=None, *, local_only=False):
            calls.append(event)
            return [("toast", "失败：x"), ("email", "失败：y")]

        self.notifier.dispatch = fail
        _, d = self._create(title="失败件", remind_at=_ms(minutes=-1),
                            due_at=_ms(hours=2))
        tid = d["item"]["id"]
        self.scheduler._check_todo_reminders()
        self.assertFalse(self.st.get_todo(tid)["reminded"])
        self.assertEqual([t["id"] for t in self.st.due_todo_reminders()], [tid])
        self.scheduler._check_todo_reminders()               # 下一轮继续重试
        self.assertEqual(len(calls), 2)
        self.assertFalse(self.st.get_todo(tid)["reminded"])

    def test_todo_and_countdown_empty_channels_same_caliber(self):
        """一个渠道都没配（results 为空）：待办与倒数日同口径——不打标、下一轮重试。

        取舍（与 scheduler._check_todo_reminders docstring 同步）：空渠道期间该条
        暂不进「系统通知」面板（面板认 reminded=1），但提醒不会丢，渠道一通立刻
        补发；空转零噪音——dispatch 无渠道直接返回空列表，不弹任何通知。
        """
        sent = []
        self.notifier.dispatch = lambda *a, **kw: (sent.append(a) or [])
        _, d = self._create(title="空渠道件", remind_at=_ms(minutes=-1),
                            due_at=_ms(hours=2))
        tid = d["item"]["id"]
        import datetime as _dt
        tomorrow = (_dt.date.today() + _dt.timedelta(days=1)).isoformat()
        cd = self.st.add_countdown("倒数件", tomorrow, kind="countdown", remind=1,
                                   remind_at="00:00")   # 任意时刻都算到点（默认 09:00 会挑时辰）
        today_iso = _dt.date.today().isoformat()
        self.scheduler._check_todo_reminders()
        self.scheduler._check_countdown_reminders()
        self.assertFalse(self.st.get_todo(tid)["reminded"])
        self.assertEqual([t["id"] for t in self.st.due_todo_reminders()], [tid])
        self.assertEqual([c["uid"] for c in
                          self.st.due_countdown_reminders(today_iso, "23:59")],
                         [cd["uid"]])                        # 倒数日同样没打标
        self.scheduler._check_todo_reminders()
        self.scheduler._check_countdown_reminders()
        self.assertEqual(len(sent), 4)                       # 下一轮两个都还会再发

    def test_toast_default_enabled(self):
        settings = self.notifier.settings()
        self.assertTrue(settings.get("toast"))
        title, body = self.notifier._compose({"name": "写周报"}, "todo", "到提醒时间了", None)
        self.assertIn("写周报", title)
        self.assertIn("待办提醒", title)
        self.assertEqual(body, "到提醒时间了")
        # 邮件模板对 todo 事件不抛 KeyError
        ctx = self.notifier._build_context({"name": "写周报"}, "todo", "到提醒时间了", None, title, body)
        self.assertIn("待办提醒", ctx["subject"])
        self.assertIn("#/todo", self.notifier._email_plain(ctx))
        html_body = self.notifier._email_html(ctx)
        self.assertIn("待办提醒", html_body)
        self.assertIn("写周报", html_body)

    def test_create_requires_title(self):
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/todos", {}, {"title": "   "})
        self.assertEqual(ctx.exception.status, 400)

    def test_create_validates_fields(self):
        with self.assertRaises(ApiError):
            self._create(priority=9)
        with self.assertRaises(ApiError):
            self._create(repeat="hourly")
        with self.assertRaises(ApiError):
            self._create(subtasks="不是数组")
        with self.assertRaises(ApiError):
            self._create(due_at="abc")

    def test_update_404(self):
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("PUT", "/api/todos/999", {}, {"title": "x"})
        self.assertEqual(ctx.exception.status, 404)

    def test_update_partial(self):
        _, d = self._create()
        tid = d["item"]["id"]
        status, d = self.api.handle("PUT", f"/api/todos/{tid}", {},
                                    {"title": "改标题", "priority": 0,
                                     "subtasks": [{"id": 1, "title": "子项", "done": True}]})
        self.assertEqual(status, 200)
        self.assertEqual(d["item"]["title"], "改标题")
        self.assertEqual(d["item"]["priority"], 0)
        subs = json.loads(d["item"]["subtasks"])
        self.assertEqual(subs, [{"id": 1, "title": "子项", "done": True}])

    def test_toggle_pin_delete_clear(self):
        _, d = self._create()
        tid = d["item"]["id"]
        _, d = self.api.handle("POST", f"/api/todos/{tid}/toggle", {}, {})
        self.assertTrue(d["item"]["done"])
        _, d = self.api.handle("GET", "/api/todos", {"view": ["done"]}, {})
        self.assertEqual(d["total"], 1)
        _, d = self.api.handle("POST", f"/api/todos/{tid}/pin", {}, {"pinned": True})
        self.assertTrue(d["item"]["pinned"])
        self.api.handle("DELETE", f"/api/todos/{tid}", {}, {})
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("DELETE", f"/api/todos/{tid}", {}, {})
        self.assertEqual(ctx.exception.status, 404)

        _, d1 = self._create(title="完1")
        _, d2 = self._create(title="完2")
        self.api.handle("POST", f"/api/todos/{d1['item']['id']}/toggle", {}, {})
        self.api.handle("POST", f"/api/todos/{d2['item']['id']}/toggle", {}, {})
        _, d = self.api.handle("POST", "/api/todos/clear-done", {}, {})
        self.assertEqual(d["removed"], 2)

    def test_todo_today_summary(self):
        import datetime
        now = datetime.datetime.now()
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = int((start + datetime.timedelta(days=1)).timestamp() * 1000)
        self._create(title="速览件", due_at=day_end - 3600000)
        s = self.st.todo_today_summary(day_end)
        self.assertEqual(s["today"], 1)
        self.assertEqual(s["overdue"], 0)
        self.assertEqual(s["next"]["title"], "速览件")


class RepeatAndDedupTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(':memory:')

    def tearDown(self):
        self.st.close()

    def test_overdue_repeat_rolls_to_future(self):
        """逾期多日后完成，下一次必须在未来，不能仍逾期。"""
        due = _ms(days=-3, hours=2)
        tid = self.st.add_todo('逾期日更', repeat='daily', due_at=due)
        it = self.st.toggle_todo(tid)
        self.assertFalse(it['done'])
        self.assertGreater(it['due_at'], _ms(hours=0), '下一次截止不能仍在过去')

    def test_repeat_entry_ref_dedup_with_null_project(self):
        """project_id 为空时同一 ref 也不能插两条（SQLite NULL 唯一索引陷阱）。"""
        day = datetime.datetime.now().strftime('%Y-%m-%d')
        self.st.add_report_entry(day=day, content='A', source='todo',
                                 title='重复', ref='todo-1-123')
        n = self.st.add_report_entry(day=day, content='A', source='todo',
                                     title='重复', ref='todo-1-123')
        self.assertIsNone(n, '同 ref 重复插入应被拒绝')
        self.assertEqual(len(self.st.report_entries(day=day)), 1)


class MonthlyRepeatDomTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")

    def tearDown(self):
        self.st.close()

    def test_monthly_keeps_target_dom(self):
        """1/31 滚到 2/28 后，下一次应能回到 3/31，而不是永久 28。"""
        import calendar
        import datetime
        from vigil.storage.util import next_repeat_due
        jan31 = int(datetime.datetime(2026, 1, 31, 9, 0).timestamp() * 1000)
        feb = next_repeat_due("monthly", jan31, dom=31)
        self.assertEqual(datetime.datetime.fromtimestamp(feb / 1000).day,
                         min(31, calendar.monthrange(2026, 2)[1]))
        mar = next_repeat_due("monthly", feb, dom=31)
        self.assertEqual(datetime.datetime.fromtimestamp(mar / 1000).month, 3)
        self.assertEqual(datetime.datetime.fromtimestamp(mar / 1000).day, 31)

    def test_toggle_persists_repeat_dom(self):
        import datetime
        due = int(datetime.datetime(2026, 1, 31, 9, 0).timestamp() * 1000)
        tid = self.st.add_todo("月末任务", repeat="monthly", due_at=due)
        self.st.toggle_todo(tid)
        row = self.st._db.execute(
            "SELECT repeat_dom FROM todos WHERE id = ?", (tid,)).fetchone()
        self.assertEqual(row["repeat_dom"], 31)


if __name__ == "__main__":
    unittest.main()
