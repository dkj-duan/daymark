"""开发日志模块测试：存储层、API、模板草稿、提示词拼装、到点提醒。"""
import datetime
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import devlog, reports
from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler, _parse_hms
from vigil.storage import Storage


def _hhmmss(dt):
    return dt.strftime("%H:%M:%S")


def _past_time(offset=120):
    """一个肯定已过的时刻；跨零点时退回到 00:00:01。"""
    t = datetime.datetime.now() - datetime.timedelta(seconds=offset)
    return _hhmmss(t) if t.date() == datetime.date.today() else "00:00:01"


def _future_time(offset=120):
    """一个肯定未到的时刻；跨零点时退回到当天 23:59:58。"""
    now = datetime.datetime.now()
    t = now + datetime.timedelta(seconds=offset)
    return _hhmmss(t) if t.date() == now.date() else _hhmmss(now.replace(hour=23, minute=59, second=58))


class DevlogBase(unittest.TestCase):
    def setUp(self):
        self.st = Storage(os.path.join(tempfile.mkdtemp(prefix="vigil_devlog_"), "t.db"))
        self.sent = []
        base = self

        class RecordingNotifier(Notifier):
            def send_state(self, mon, event, message, duration_ms=None):
                base.sent.append((event, mon.get("name"), message))
                return [("toast", "ok")]

        self.notifier = RecordingNotifier(self.st)
        self.sched = Scheduler(self.st, self.notifier, threading.Event())
        self.api = Api(self.st, self.sched, self.notifier)
        self.today = datetime.date.today().strftime("%Y-%m-%d")

    def tearDown(self):
        self.st.close()

    def call(self, method, path, query=None, body=None):
        return self.api.handle(method, path, query or {}, body or {})


class StorageTest(DevlogBase):
    def test_list_excerpt_strips_markdown(self):
        """列表摘要与笔记卡片同口径：不该把 # / | 这类记号漏到卡片上。"""
        self.st.save_devlog(self.today, title="周一", content="# 上线\n- 打通同步\n")
        row = self.st.list_devlogs()[0]
        self.assertIn("上线", row["excerpt"])
        self.assertNotIn("#", row["excerpt"])
        self.assertNotIn("- ", row["excerpt"])

    def test_upsert_keeps_untouched_fields(self):
        first = self.st.save_devlog(self.today, title="周一", content="正文一二三", source="auto")
        self.assertEqual(first["word_count"], 5)
        second = self.st.save_devlog(self.today, content="正文一二三四五")
        self.assertEqual(second["id"], first["id"], "同一天应覆盖而不是新增")
        self.assertEqual(second["title"], "周一", "未传 title 保持原值")
        self.assertEqual(second["source"], "auto", "未传 source 保持原值")
        self.assertEqual(second["word_count"], 7)

    def test_list_and_month_marks(self):
        self.st.save_devlog(self.today, title="有内容", content="写了不少字啊")
        self.st.save_devlog("2000-01-01", title="空壳", content="   ")
        rows = self.st.list_devlogs(has_content=True)
        self.assertEqual([r["day"] for r in rows], [self.today])
        self.assertIn("写了不少", rows[0]["excerpt"])
        days = self.st.devlog_month_days(self.today[:7])
        self.assertEqual([d["day"] for d in days], [self.today])

    def test_delete(self):
        row = self.st.save_devlog(self.today, content="x")
        self.assertTrue(self.st.delete_devlog(row["id"]))
        self.assertIsNone(self.st.get_devlog(self.today))
        self.assertFalse(self.st.delete_devlog(row["id"]))

    def test_export_bundle_includes_devlogs(self):
        self.st.save_devlog(self.today, title="t", content="正文")
        self.assertEqual(len(self.st.export_bundle()["devlogs"]), 1)


class ApiTest(DevlogBase):
    def test_get_missing_day(self):
        status, data = self.call("GET", "/api/devlog", {"day": [self.today]})
        self.assertEqual(status, 200)
        self.assertIsNone(data["entry"])

    def test_save_validates_day_and_length(self):
        with self.assertRaises(ApiError) as e:
            self.call("GET", "/api/devlog", {"day": ["2026/01/01"]})
        self.assertEqual(e.exception.status, 400)
        with self.assertRaises(ApiError) as e:
            self.call("POST", "/api/devlog", body={"day": self.today, "content": "字" * 200_001})
        self.assertEqual(e.exception.status, 400)

    def test_empty_title_falls_back_to_day_title(self):
        _, r = self.call("POST", "/api/devlog", body={"day": self.today, "title": "  ", "content": "x"})
        self.assertEqual(r["entry"]["title"], devlog.day_title(self.today))

    def test_auto_requires_overwrite_when_not_empty(self):
        self.st.add_report_entry(day=self.today, content="修了个 bug", source="manual")
        status, r = self.call("POST", "/api/devlog/auto", body={"day": self.today})
        self.assertEqual(status, 200)
        self.assertIn("修了个 bug", r["md"])
        with self.assertRaises(ApiError) as e:
            self.call("POST", "/api/devlog/auto", body={"day": self.today})
        self.assertEqual(e.exception.status, 409)
        status2, _ = self.call("POST", "/api/devlog/auto",
                               body={"day": self.today, "overwrite": True})
        self.assertEqual(status2, 200)

    def test_auto_preview_does_not_save(self):
        """preview=true 先出稿不落库，template_md 供 Diff；普通生成才落库。"""
        self.st.add_report_entry(day=self.today, content="写了个接口", source="manual")
        status, r = self.call("POST", "/api/devlog/auto",
                              body={"day": self.today, "preview": True})
        self.assertEqual(status, 200)
        self.assertTrue(r["preview"])
        self.assertIn("template_md", r)
        self.assertIn("写了个接口", r["md"])
        self.assertIsNone(self.st.get_devlog(self.today), "preview 不应落库")
        status, r2 = self.call("POST", "/api/devlog/auto", body={"day": self.today})
        self.assertEqual(status, 200)
        self.assertIsNotNone(self.st.get_devlog(self.today))

    def test_month_param_validated(self):
        with self.assertRaises(ApiError):
            self.call("GET", "/api/devlog/month", {"month": ["2026-09-21"]})

    def test_global_search_includes_devlogs(self):
        self.st.save_devlog(self.today, title="重构记录页", content="把日报周报合并成记录页")
        hits = self.call("GET", "/api/search", {"q": ["记录页"]})[1]["devlogs"]
        self.assertEqual([h["day"] for h in hits], [self.today])
        self.assertEqual(hits[0]["word_count"], len("把日报周报合并成记录页"))
        # 列表接口只回摘要，不把整篇正文塞进搜索结果
        self.assertNotIn("content", hits[0])
        self.assertIn("把日报周报", hits[0]["excerpt"])

    def test_delete_route(self):
        row = self.st.save_devlog(self.today, content="x")
        self.assertEqual(self.call("DELETE", f"/api/devlog/{row['id']}")[0], 200)
        with self.assertRaises(ApiError) as e:
            self.call("DELETE", f"/api/devlog/{row['id']}")
        self.assertEqual(e.exception.status, 404)


class DraftTest(DevlogBase):
    def test_sections_and_facts(self):
        self.st.add_report_entry(day=self.today, content="修复双屏居中", source="manual")
        self.st.add_report_entry(day=self.today, content="新增日志页", source="git", title="vigil")
        tid = self.st.add_todo("补测试")
        self.st.toggle_todo(tid)
        self.st.add_todo("未完成的活", due_at=int(datetime.datetime.now().timestamp() * 1000))
        md = devlog.build_draft(self.st, self.today)
        for name in devlog.SECTIONS:
            self.assertIn(f"## {name}", md)
        self.assertIn("修复双屏居中", md)
        self.assertIn("新增日志页", md)
        self.assertIn("完成待办：补测试", md)
        self.assertIn("未完成的活", md)

    def test_overdue_and_future_todos_do_not_overlap(self):
        """进行中 = 今天到期/逾期；明日计划 = 明天及以后；同一条不该两边都出现。"""
        self.st.add_todo("今天的活", due_at=int(datetime.datetime.now().timestamp() * 1000))
        tomorrow = datetime.datetime.now() + datetime.timedelta(days=2)
        self.st.add_todo("后天的活", due_at=int(tomorrow.timestamp() * 1000))
        data = devlog.facts(self.st, self.today)
        self.assertEqual(data["进行中"], ["- 今天的活"])
        self.assertEqual(data["明日计划"], ["- 后天的活"])

    def test_empty_day_hints(self):
        md = devlog.build_draft(self.st, self.today)
        self.assertIn("今天还没有可汇总的记录", md)

    def test_incident_goes_into_risks(self):
        mid = self.st.add_monitor("本地服务", "http", "http://127.0.0.1:1/", {}, True, True)
        now = int(datetime.datetime.now().timestamp() * 1000)
        self.st.open_incident(mid, now - 120_000, "连接被拒绝")
        self.st.close_incidents(mid, now - 60_000)
        self.assertIn("连接被拒绝", devlog.build_draft(self.st, self.today))


class PromptTest(DevlogBase):
    def test_placeholders_and_hard_rule(self):
        text = devlog.build_instruction("日期 {{day}} 周{{weekday}} 章节 {{sections}}", self.today)
        self.assertIn(self.today, text)
        self.assertNotIn("{{day}}", text)
        self.assertIn("今日完成、进行中、问题与风险、明日计划", text)
        self.assertTrue(text.endswith(devlog.HARD_RULE), "硬约束必须固定追加在末尾")

    def test_blank_prompt_uses_default(self):
        self.assertIn("四段结构", devlog.build_instruction("", self.today))
        self.assertIn("四段结构", devlog.build_instruction("   ", self.today))

    def test_custom_prompt_is_respected(self):
        text = devlog.build_instruction("只要「{{sections}}」四段，别的话别说。", self.today)
        self.assertTrue(text.startswith("只要"))
        self.assertIn(devlog.HARD_RULE, text)

    def test_settings_roundtrip(self):
        status, data = self.call("GET", "/api/settings")
        cfg = data["devlog"]
        self.assertEqual(cfg["time"], "18:00:00", "默认提醒时刻为 18:00:00")
        self.assertTrue(cfg["enabled"])
        self.assertFalse(cfg["auto_generate"])
        self.assertEqual(cfg["default_prompt"], devlog.DEFAULT_PROMPT)
        self.assertEqual(cfg["hard_rule"], devlog.HARD_RULE)
        self.call("POST", "/api/settings", body={"devlog": {
            "time": "09:05:07", "auto_generate": True, "prompt": "自定义模板"}})
        after = self.call("GET", "/api/settings")[1]["devlog"]
        self.assertEqual(after["time"], "09:05:07")
        self.assertTrue(after["auto_generate"])
        self.assertEqual(after["prompt"], "自定义模板")
        # 非法时刻回落默认，不影响其他字段
        self.call("POST", "/api/settings", body={"devlog": {"time": "not-a-time"}})
        back = self.call("GET", "/api/settings")[1]["devlog"]
        self.assertEqual(back["time"], "18:00:00")
        self.assertTrue(back["auto_generate"])

    def test_parse_hms(self):
        self.assertEqual(_parse_hms("18:00:00"), (18, 0, 0))
        self.assertEqual(_parse_hms("09:05"), (9, 5, 0))
        self.assertEqual(_parse_hms("bad"), (18, 0, 0))
        self.assertEqual(_parse_hms("25:99:99"), (23, 59, 59))


class GenerateLlmTest(DevlogBase):
    def setUp(self):
        super().setUp()
        self.st.set_setting("report", {"llm": {"enabled": True, "api_key": "sk-test",
                                               "base_url": "https://x/v1", "model": "m"}})
        self.st.add_report_entry(day=self.today, content="真实的一条工作", source="manual")
        self._refine = reports.llm_refine

    def tearDown(self):
        reports.llm_refine = self._refine
        super().tearDown()

    def test_llm_result_used_when_structure_kept(self):
        seen = {}

        def fake(md, instruction, cfg, history=None, **kw):
            seen["md"], seen["instruction"] = md, instruction
            return "## 今日完成\n\n- 真实的一条工作\n\n## 进行中\n\n- 无\n\n" \
                   "## 问题与风险\n\n- 无\n\n## 明日计划\n\n- 无\n", None

        reports.llm_refine = fake
        res = devlog.generate(self.st, self.today)
        self.assertEqual(res["source"], "llm")
        self.assertIsNone(res["llm_error"])
        self.assertIn(devlog.HARD_RULE, seen["instruction"], "素材里必须带上硬约束")
        self.assertIn("真实的一条工作", seen["md"])

    def test_structure_broken_falls_back_to_template(self):
        reports.llm_refine = lambda md, ins, cfg, history=None, **kw: ("随便写点别的", None)
        res = devlog.generate(self.st, self.today)
        self.assertEqual(res["source"], "template")
        self.assertIn("四段结构", res["llm_error"])
        self.assertIn("## 今日完成", res["md"])
        self.assertIn("template_md", res, "Diff 确认需要模板原文")

    def test_structure_retry_once_with_fix_note(self):
        """首稿丢结构 → 带纠错提示重试一次，重试通过则采用。"""
        good = ("## 今日完成\n\n- 真实的一条工作\n\n## 进行中\n\n- 无\n\n"
                "## 问题与风险\n\n- 无\n\n## 明日计划\n\n- 无\n")
        seen = []

        def fake(md, instruction, cfg, history=None, **kw):
            seen.append(instruction)
            return (good, None) if len(seen) > 1 else ("随便写点别的", None)

        reports.llm_refine = fake
        res = devlog.generate(self.st, self.today)
        self.assertEqual(res["source"], "llm")
        self.assertEqual(len(seen), 2)
        self.assertIn("纠错", seen[1], "重试必须带上结构纠错提示")

    def test_llm_error_falls_back(self):
        reports.llm_refine = lambda md, ins, cfg, history=None, **kw: (None, "429 Too Many Requests")
        res = devlog.generate(self.st, self.today)
        self.assertEqual(res["source"], "template")
        self.assertEqual(res["llm_error"], "429 Too Many Requests")

    def test_use_llm_false_skips_call(self):
        def boom(*a, **k):
            raise AssertionError("use_llm=False 时不该调用模型")

        reports.llm_refine = boom
        res = devlog.generate(self.st, self.today, use_llm=False)
        self.assertEqual(res["source"], "template")


class FuzzySearchTest(DevlogBase):
    """空格分词的模糊匹配：词间 AND、词内命中任意列即可。"""

    def setUp(self):
        super().setUp()
        self.st.add_report_entry(day=self.today, content="重构记录页布局", source="manual",
                                 tags="内部评审")
        self.st.add_report_entry(day=self.today, content="开发日志的自动总结", source="manual")
        self.st.save_devlog(self.today, title="日志提示词", content="加了不得虚构的硬约束")
        self.st.save_report("weekly", self.today, "# 工作周报\n\n- 重构记录页布局")

    def days(self, q):
        return [e["content"] for e in self.st.report_entries(q=q, limit=20)]

    def test_tokens_are_anded(self):
        self.assertEqual(len(self.days("记录 布局")), 1)          # 两个词都在同一条里
        self.assertEqual(self.days("记录 不存在"), [])            # 任一词缺失就不命中
        self.assertEqual(len(self.days("记录")), 1)

    def test_matches_any_column(self):
        self.assertEqual(len(self.days("内部评审")), 1)           # 只命中标签列
        self.assertEqual(len(self.st.list_devlogs(q="虚构 硬约束")), 1)   # title/content 跨列
        self.assertEqual(len(self.st.list_reports(q="周报 布局")), 1)     # content_md

    def test_api_search_groups(self):
        data = self.call("GET", "/api/search", {"q": ["记录"]})[1]
        self.assertEqual(len(data["entries"]), 1)
        self.assertEqual(len(data["reports"]), 1)
        self.assertIn("excerpt", data["reports"][0])
        empty = self.call("GET", "/api/search", {"q": [""]})[1]
        self.assertEqual(empty["devlogs"], [])

    def test_report_list_q(self):
        data = self.call("GET", "/api/report/list", {"kind": ["weekly"], "q": ["布局"]})[1]
        self.assertEqual([r["period"] for r in data["reports"]], [self.today])
        self.assertEqual(self.call("GET", "/api/report/list",
                                   {"kind": ["weekly"], "q": ["没有这个词"]})[1]["reports"], [])


class ReminderTest(DevlogBase):
    def test_fires_once_when_day_is_empty(self):
        self.call("POST", "/api/settings", body={"devlog": {"time": _past_time()}})
        self.sched._check_devlog_reminder()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][0], "remind")
        self.assertIn(self.today, self.sent[0][1])
        self.sched._check_devlog_reminder()
        self.assertEqual(len(self.sent), 1, "同一天不该重复提醒")

    def test_silent_when_content_exists(self):
        self.call("POST", "/api/settings", body={"devlog": {"time": _past_time()}})
        self.st.save_devlog(self.today, content="已经写过了")
        self.sched._check_devlog_reminder()
        self.assertEqual(self.sent, [])

    def test_silent_before_the_time(self):
        self.call("POST", "/api/settings", body={"devlog": {"time": _future_time()}})
        self.sched._check_devlog_reminder()
        self.assertEqual(self.sent, [])
        self.assertIsNone(self.st.get_devlog(self.today), "未到点不该提前生成")

    def test_silent_when_disabled(self):
        self.call("POST", "/api/settings", body={"devlog": {"time": _past_time(), "enabled": False}})
        self.sched._check_devlog_reminder()
        self.assertEqual(self.sent, [])

    def test_auto_generate_draft_before_reminding(self):
        self.st.add_report_entry(day=self.today, content="今日实际做的事", source="manual")
        self.call("POST", "/api/settings",
                  body={"devlog": {"time": _past_time(), "auto_generate": True}})
        self.sched._check_devlog_reminder()
        row = self.st.get_devlog(self.today)
        self.assertEqual(row["source"], "auto")
        self.assertIn("今日实际做的事", row["content"])
        self.assertIn("草稿", self.sent[0][2])


if __name__ == "__main__":
    unittest.main()
