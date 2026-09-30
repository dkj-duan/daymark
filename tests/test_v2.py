"""2.0：统计回顾 / 导出 / 通知时间线 / 待办进日报 / 对话式精修。"""
import datetime
import json
import os
import re
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil import reports
from vigil.reports import (
    REFINE_PRESETS, build_daily, build_system, build_weekly,
    keeps_report_structure, llm_refine, strip_code_fence,
)
from vigil.scheduler import Scheduler
from vigil.storage import Storage


def _ms(**kw):
    return int((datetime.datetime.now() + datetime.timedelta(**kw)).timestamp() * 1000)


def _day(delta=0):
    return (datetime.date.today() + datetime.timedelta(days=delta)).strftime("%Y-%m-%d")


class StatsExportTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.notifier = Notifier(self.st)
        self.scheduler = Scheduler(self.st, self.notifier, threading.Event())
        self.api = Api(self.st, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.st.close()

    def test_stats_summary_week(self):
        today = _day()
        self.st.add_report_entry(day=today, content="写接口", title="API")
        self.st.add_report_entry(day=today, content="fix bug", title="repo",
                                 source="git", project_id=None)
        tid = self.st.add_todo("完成周报", due_at=_ms(days=1))
        self.st.toggle_todo(tid)
        status, d = self.api.handle("GET", "/api/stats", {"range": ["week"]}, {})
        self.assertEqual(status, 200)
        s = d["summary"]
        self.assertGreaterEqual(s["manual"], 1)
        self.assertGreaterEqual(s["git"], 1)
        self.assertGreaterEqual(s["todos_done"], 1)
        self.assertIsInstance(d["series"], list)
        self.assertTrue(any(x["day"] == today for x in d["series"]))
        self.assertTrue(any(t["title"] == "完成周报" for t in d["completed_todos"]))

    def test_stats_overdue_clamped_to_now(self):
        """区间末还在未来时，还没到点的待办不该被算成逾期。"""
        self.st.add_todo("今晚到期", due_at=_ms(hours=6))
        s = self.st.stats_summary(_ms(days=-1), _ms(days=6))
        self.assertEqual(s["todos_overdue"], 0)
        self.st.add_todo("昨天就该做", due_at=_ms(hours=-30))
        s = self.st.stats_summary(_ms(days=-1), _ms(days=6))
        self.assertEqual(s["todos_overdue"], 1)

    def test_home_includes_week_stats(self):
        self.st.add_report_entry(day=_day(), content="今日工作")
        status, d = self.api.handle("GET", "/api/home", {}, {})
        self.assertEqual(status, 200)
        self.assertIn("week", d)
        self.assertIn("entries", d["week"])
        self.assertIn("todos_done", d["week"])

    def test_export_json_and_md(self):
        self.st.add_todo("买牛奶", notes="全脂")
        self.st.add_report_entry(day=_day(), content="写了导出功能", title="导出")
        status, d = self.api.handle("GET", "/api/export", {"format": ["json"]}, {})
        self.assertEqual(status, 200)
        self.assertEqual(d["filename"], "daymark-export.json")
        payload = json.loads(d["content"])
        self.assertEqual(payload["app"], "daymark")
        self.assertTrue(any(t["title"] == "买牛奶" for t in payload["todos"]))
        status, d = self.api.handle("GET", "/api/export", {"format": ["md"]}, {})
        self.assertEqual(status, 200)
        self.assertIn("日迹 Daymark 数据导出", d["content"])
        self.assertIn("买牛奶", d["content"])
        with self.assertRaises(ApiError):
            self.api.handle("GET", "/api/export", {"format": ["csv"]}, {})

    def test_export_save_writes_to_folder(self):
        """桌面端导出：由后端把文件真正写进用户选定的文件夹。"""
        self.st.add_todo("买牛奶", notes="全脂")
        with tempfile.TemporaryDirectory() as d:
            status, r = self.api.handle("POST", "/api/export/save", {},
                                        {"target_dir": d, "format": "md"})
            self.assertEqual(status, 200)
            expect = f"daymark-export-{datetime.date.today().isoformat()}.md"
            self.assertEqual(os.path.basename(r["path"]), expect)
            self.assertTrue(os.path.isfile(r["path"]))
            with open(r["path"], encoding="utf-8") as f:
                self.assertIn("买牛奶", f.read())
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/export/save", {},
                            {"target_dir": os.path.join(d, "不存在"), "format": "md"})
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/export/save", {},
                            {"target_dir": tempfile.gettempdir(), "format": "csv"})

    def test_notice_timeline(self):
        mid = self.st.add_monitor("站点", "http", "http://x/", {"interval": 60})
        self.st.open_incident(mid, _ms(hours=-1), "timeout")
        self.st.save_report("weekly", _day(-1), "# 周报")
        tid = self.st.add_todo("开会", remind_at=_ms(hours=-2), due_at=_ms(hours=1))
        self.st.mark_todo_reminded(tid)
        status, d = self.api.handle("GET", "/api/notices/timeline", {"limit": ["20"]}, {})
        self.assertEqual(status, 200)
        kinds = {x["kind"] for x in d["items"]}
        self.assertIn("incident", kinds)
        self.assertIn("report", kinds)
        self.assertIn("todo", kinds)

    def test_completed_todos_in_daily_report(self):
        self.st.add_report_entry(day=_day(), content="实现 2.0")
        tid = self.st.add_todo("写测试", tags="研发")
        self.st.toggle_todo(tid)
        md = build_daily(self.st, _day())
        self.assertIn("完成待办", md)
        self.assertIn("写测试", md)

    def test_completed_todos_in_weekly_report(self):
        tid = self.st.add_todo("周会材料")
        self.st.toggle_todo(tid)
        monday = datetime.date.today() - datetime.timedelta(days=datetime.date.today().weekday())
        md = build_weekly(self.st, monday)
        self.assertIn("完成待办", md)
        self.assertIn("周会材料", md)
        self.assertIn("完成 1 项待办", md)


class RefineApiTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.notifier = Notifier(self.st)
        self.scheduler = Scheduler(self.st, self.notifier, threading.Event())
        self.api = Api(self.st, self.scheduler, self.notifier, self_port=8686)
        self.st.set_setting("report", {
            "llm": {"enabled": True, "base_url": "http://127.0.0.1:1/v1",
                    "model": "test", "api_key": "k"},
        })

    def tearDown(self):
        self.scheduler.stop()
        self.st.close()

    def test_presets_defined(self):
        for key in ("compress", "impact", "split", "polish"):
            self.assertIn(key, REFINE_PRESETS)

    def test_refine_requires_instruction(self):
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/report/refine", {},
                            {"kind": "weekly", "period": _day(-1)})

    def test_refine_without_llm_config(self):
        self.st.set_setting("report", {"llm": {"enabled": False}})
        status, d = self.api.handle(
            "POST", "/api/report/refine", {},
            {"kind": "weekly", "period": _day(), "instruction": "压缩",
             "md": "# 测试\n内容"})
        self.assertEqual(status, 200)
        self.assertFalse(d["ok"])
        self.assertIn("LLM", d["error"])

    def test_report_save_endpoint(self):
        status, d = self.api.handle(
            "POST", "/api/report/save", {},
            {"kind": "weekly", "period": _day(), "md": "# 精修后的周报\n\n完成待办 1 项"})
        self.assertEqual(status, 200)
        self.assertTrue(d["ok"])
        status, d = self.api.handle(
            "GET", "/api/report/view", {"kind": ["weekly"], "period": [_day()]}, {})
        self.assertEqual(d["md"], "# 精修后的周报\n\n完成待办 1 项")
        self.assertTrue(d["exists"])
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/report/save", {},
                            {"kind": "weekly", "period": _day(), "md": "  "})

    def test_llm_refine_network_error(self):
        md, err = llm_refine("# 报告", "压缩", {
            "enabled": True, "base_url": "http://127.0.0.1:1/v1",
            "model": "x", "api_key": "k",
        })
        self.assertIsNone(md)
        self.assertTrue(err)


class LlmPromptTest(unittest.TestCase):
    def test_strip_code_fence(self):
        self.assertEqual(strip_code_fence("```markdown\n# hi\n```"), "# hi")
        self.assertEqual(strip_code_fence("# plain"), "# plain")
        self.assertEqual(strip_code_fence("```\ntext with `code`\n```"),
                         "text with `code`")

    def test_build_system_includes_persona_and_hard_rule(self):
        sys_text = build_system("weekly", {
            "persona_role": "后端工程师",
            "persona_audience": "技术负责人",
            "persona_style": "简报体",
            "system_extra": "风险单独成节",
        })
        self.assertIn("作者角色：后端工程师", sys_text)
        self.assertIn("汇报对象：技术负责人", sys_text)
        self.assertIn("文风要求：简报体", sys_text)
        self.assertIn("风险单独成节", sys_text)
        self.assertIn("硬约束", sys_text)

    def test_build_system_test_skips_hard_rule(self):
        self.assertNotIn("硬约束", build_system("test", {}))

    def test_keeps_report_structure(self):
        tpl = "# 工作日报 · 2026-01-01\n\n## 今日工作\n- a\n"
        self.assertTrue(keeps_report_structure(
            tpl, "# 工作日报 · 2026-01-01\n\n## 今日工作\n- a polished\n"))
        self.assertFalse(keeps_report_structure(tpl, "随便写点"))
        self.assertFalse(keeps_report_structure(tpl, ""))

    def test_keeps_report_structure_rejects_glued_heading(self):
        """## 粘在上一行行尾 = 假标题：章节内容其实塌进了前一个标题，必须判失败。"""
        tpl = ("# 工作周报 · 2026-09-21 ~ 2026-09-27\n\n## 2026-09-21 周一\n- a\n\n"
               "## 2026-09-22 周二\n- b\n\n## 2026-09-23 周三\n- c\n")
        glued = ("# 工作周报 · 2026-09-21 ~ 2026-09-27\n\n"
                 "## 下周计划\n素材未提供。## 2026-09-21 周一\n- a\n"
                 "x## 2026-09-22 周二\n- b\nx## 2026-09-23 周三\n- c\n")
        self.assertFalse(keeps_report_structure(tpl, glued),
                         "行尾粘连的 ## 不该被当成保留了章节")

    def test_segmented_polish_join_keeps_heading_newlines(self):
        """分段润色拼接必须保留段间换行：粘连会让本周内容塌进 LLM 发明的标题里。"""
        parts = ["# 工作周报 · 2026-09-21 ~ 2026-09-27\n\n**概览**：25 个提交\n"]
        for i, wd in enumerate("一二三四五六日", start=21):
            body = "\n".join(
                f"- **vigil**：第{i}天的第{k}条提交记录，这里把内容写得足够长以越过分段门槛。"
                for k in range(6))
            parts.append(f"## 2026-09-{i} 周{wd}\n{body}\n")
        md = "\n".join(parts)
        self.assertGreater(len(md), 1200)
        segs = reports._split_segments(md)
        self.assertGreaterEqual(len(segs), 3)
        orig = reports.llm_call

        # 模拟模型：每段原样返回（真实 llm_call 会 strip 掉尾换行）
        reports.llm_call = lambda messages, cfg, **kw: (
            strip_code_fence(messages[1]["content"].split("【当前报告】\n", 1)[1]), None)
        cfg = {"enabled": True, "api_key": "sk", "segmented": True}
        try:
            text, err = reports.llm_polish(md, cfg, kind="weekly")
        finally:
            reports.llm_call = orig
        self.assertIsNone(err)
        bad = re.findall(r"[^\n]## \S", text)
        self.assertEqual(bad, [], "拼接后不该出现行尾粘连的 ## 标题")
        self.assertTrue(keeps_report_structure(md, text))

    def test_weekly_system_forbids_invented_sections(self):
        """prompt 要明确禁止发明「下周计划」这类模板没有的板块，并强调周总结。"""
        self.assertIn("下周计划", build_system("weekly", {}))
        self.assertIn("周总结", build_system("weekly", {}))

    def test_polish_retries_once_on_structure_fail(self):
        """首稿跑偏 → 带纠错提示重试一次；重试通过则采用。"""
        tpl = ("# 工作周报 · 2026-01-05 ~ 2026-01-11\n\n## 本周概览\n- a\n\n"
               "## 2026-01-06 周二\n- **项目**：登录接口联调完成，压测通过。\n")
        good = tpl.replace("- a", "- 概览已补齐，本周共 3 个提交推进。")
        calls = []
        orig = reports.llm_call

        def fake(messages, cfg, **kw):
            calls.append(messages[1]["content"])
            return (good, None) if len(calls) > 1 else ("完全不相干的内容", None)

        reports.llm_call = fake
        try:
            text, err = reports.llm_polish(
                tpl, {"enabled": True, "api_key": "sk"}, kind="weekly")
        finally:
            reports.llm_call = orig
        self.assertIsNone(err)
        self.assertEqual(text, good)
        self.assertEqual(len(calls), 2)
        self.assertIn("纠错", calls[1], "重试必须带上结构纠错提示")

    def test_polish_gives_up_after_double_structure_fail(self):
        """两次都跑偏 → 返回 (None, 错误)，由 generate 回落模板。"""
        tpl = "# 工作周报 · 2026-01-05\n\n## 本周概览\n- a\n"
        orig = reports.llm_call
        reports.llm_call = lambda messages, cfg, **kw: ("不相干", None)
        try:
            text, err = reports.llm_polish(
                tpl, {"enabled": True, "api_key": "sk"}, kind="weekly")
        finally:
            reports.llm_call = orig
        self.assertIsNone(text)
        self.assertTrue(err)

    def test_daily_generate_never_calls_llm(self):
        """日报固定走模板：即使 LLM 全开也一次都不该调用。"""
        st = Storage(":memory:")
        st.set_setting("report", {"llm": {
            "enabled": True, "api_key": "sk-test",
            "base_url": "https://example.invalid/v1", "model": "x"}})
        orig = reports.llm_call

        def boom(*a, **k):
            raise AssertionError("日报生成不该调用 LLM")

        reports.llm_call = boom
        try:
            res = reports.generate(st, "daily", _day())
        finally:
            reports.llm_call = orig
            st.close()
        self.assertEqual(res["source"], "template")
        self.assertIsNone(res["llm_error"])
        self.assertEqual(res["md"], res["template_md"])

    def test_settings_llm_persona_roundtrip(self):
        st = Storage(":memory:")
        notifier = Notifier(st)
        sched = Scheduler(st, notifier, threading.Event())
        api = Api(st, sched, notifier, self_port=8686)
        status, _ = api.handle("POST", "/api/settings", {}, {
            "report": {"llm": {
                "persona_role": "后端", "temperature": 0.45,
                "max_tokens": 2048, "segmented": True,
                "examples": "# 样例\n- 一条",
            }},
        })
        self.assertEqual(status, 200)
        _, d = api.handle("GET", "/api/settings", {}, {})
        llm = d["report"]["llm"]
        self.assertEqual(llm["persona_role"], "后端")
        self.assertEqual(llm["temperature"], 0.45)
        self.assertEqual(llm["max_tokens"], 2048)
        self.assertTrue(llm["segmented"])
        self.assertIn("样例", llm["examples"])
        api.handle("POST", "/api/settings", {}, {
            "report": {"llm": {"temperature": 99, "max_tokens": 1}},
        })
        _, d = api.handle("GET", "/api/settings", {}, {})
        llm = d["report"]["llm"]
        self.assertEqual(llm["temperature"], 1.5)
        self.assertEqual(llm["max_tokens"], 256)
        sched.stop()
        st.close()

    def test_generate_preview_does_not_save(self):
        st = Storage(":memory:")
        notifier = Notifier(st)
        sched = Scheduler(st, notifier, threading.Event())
        api = Api(st, sched, notifier, self_port=8686)
        monday = datetime.date.today() - datetime.timedelta(
            days=datetime.date.today().weekday())
        period = monday.isoformat()
        status, d = api.handle("POST", "/api/report/generate", {}, {
            "kind": "weekly", "period": period, "use_llm": False,
            "preview": True,
        })
        self.assertEqual(status, 200)
        self.assertTrue(d["preview"])
        self.assertIn("template_md", d)
        self.assertIsNone(st.get_report("weekly", period), "preview 不应落库")
        status, d = api.handle("POST", "/api/report/generate", {}, {
            "kind": "weekly", "period": period, "use_llm": False,
        })
        self.assertEqual(status, 200)
        self.assertIsNotNone(st.get_report("weekly", period))
        sched.stop()
        st.close()


if __name__ == "__main__":
    unittest.main()
