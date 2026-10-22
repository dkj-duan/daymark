"""周期报告：周期数学、工作/个人范围、月季年分层与 API 契约。"""
import os
import tempfile
import threading
import unittest

from vigil import report_period as rp
from vigil import reports
from vigil import reports_build as rb
from vigil.api import Api
from vigil.api.common import ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.report_llm import (
    devlog_llm_config, report_kind_llm_config,
)
from vigil.settings_contract import llm_config
from vigil.storage import Storage


class PeriodMathTest(unittest.TestCase):
    def test_month_quarter_year_normalize_and_bounds(self):
        self.assertEqual(rp.normalize_period("monthly", "2026-9"), "2026-09")
        self.assertEqual(rp.period_bounds("monthly", "2026-02"),
                         ("2026-02-01", "2026-02-28"))
        self.assertEqual(rp.period_bounds("monthly", "2024-02"),
                         ("2024-02-01", "2024-02-29"))
        self.assertEqual(rp.normalize_period("quarterly", "2026-q4"), "2026-Q4")
        self.assertEqual(rp.period_bounds("quarterly", "2026-Q4"),
                         ("2026-10-01", "2026-12-31"))
        self.assertEqual(rp.period_bounds("annual", "2024"),
                         ("2024-01-01", "2024-12-31"))
        self.assertEqual(rp.shift_period("quarterly", "2026-Q4", 1), "2027-Q1")
        self.assertEqual(rp.shift_period("monthly", "2026-01", -1), "2025-12")
        self.assertEqual(rp.shift_period("annual", "2026", -1), "2025")

    def test_weekly_non_monday_is_normalized(self):
        # 2026-10-22 是周四，归一化到 10-19 周一
        self.assertEqual(rp.normalize_period("weekly", "2026-10-22"), "2026-10-19")
        self.assertEqual(rp.period_bounds("weekly", "2026-10-22"),
                         ("2026-10-19", "2026-10-25"))

    def test_sub_periods_and_labels(self):
        self.assertEqual(rp.sub_periods("quarterly", "2026-Q3"),
                         ["2026-07", "2026-08", "2026-09"])
        self.assertEqual(rp.sub_periods("annual", "2026"),
                         ["2026-Q1", "2026-Q2", "2026-Q3", "2026-Q4"])
        self.assertEqual(rp.period_label("monthly", "2026-09"), "2026 年 9 月")
        self.assertEqual(rp.period_label("quarterly", "2026-Q3"), "2026 Q3")
        self.assertEqual(rp.period_label("annual", "2026"), "2026 年")

    def test_invalid_periods_raise(self):
        for kind, value in (
                ("monthly", "2026-13"), ("monthly", "2026"),
                ("quarterly", "2026-Q5"), ("annual", "26")):
            with self.assertRaises(ValueError):
                rp.normalize_period(kind, value)


class PeriodicScopeTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.work = self.st.add_report_project("工作A", "F:/a", category="work")
        self.personal = self.st.add_report_project("个人B", "F:/b", category="personal")
        self._entry("2026-07-10", "工作A七月", "git", self.work)
        self._entry("2026-07-11", "个人B七月", "git", self.personal)
        self._entry("2026-08-05", "工作A八月", "git", self.work)
        self._entry("2026-09-10", "工作A九月", "git", self.work)
        self._entry("2026-09-12", "个人B九月", "git", self.personal)
        self.st.add_report_entry("2026-09-14", "未归属手记", source="manual")
        self.st.add_report_entry("2026-09-15", "工作项目手记", source="manual",
                                 project_id=self.work)
        self.st.add_report_entry("2026-09-16", "个人项目手记", source="manual",
                                 project_id=self.personal)

    def tearDown(self):
        self.st.close()

    def _entry(self, day, text, source, pid):
        self.st.add_report_entry(day, text, source=source, project_id=pid,
                                 committed_at=1)

    def test_auto_scope_excludes_personal_manual_scope_can_include(self):
        res = reports.generate(self.st, "monthly", "2026-09", use_llm=False)
        md = res["md"]
        self.assertIn("工作A九月", md)
        self.assertIn("未归属手记", md)
        self.assertIn("工作项目手记", md)
        self.assertNotIn("个人B九月", md)
        self.assertNotIn("个人项目手记", md)
        self.assertEqual(res["meta"]["scope"]["mode"], "work")

        custom = reports.generate(
            self.st, "monthly", "2026-09", use_llm=False,
            scope="custom", project_ids=[self.work, self.personal])
        self.assertIn("个人B九月", custom["md"])
        self.assertIn("个人项目手记", custom["md"])
        self.assertEqual(custom["meta"]["scope"]["mode"], "custom")
        self.assertEqual(custom["meta"]["scope"]["project_ids"],
                         sorted([self.work, self.personal]))

    def test_saved_meta_roundtrip(self):
        reports.generate(self.st, "monthly", "2026-09", use_llm=False)
        row = self.st.get_report("monthly", "2026-09")
        meta = rb._parse_report_meta(row["meta"])
        self.assertEqual(meta["scope"]["mode"], "work")
        self.assertEqual(meta["source"], "template")
        self.assertIn("build_source", meta)

    def test_quarterly_prefers_scope_compatible_month_reports(self):
        for period in ("2026-07", "2026-08", "2026-09"):
            reports.generate(self.st, "monthly", period, use_llm=False)
        res = reports.generate(self.st, "quarterly", "2026-Q3", use_llm=False)
        coverage = res["meta"]["coverage"]
        self.assertEqual([x["source"] for x in coverage], ["report", "report", "report"])
        self.assertEqual(res["meta"]["build_source"], "reports")
        self.assertIn("工作A七月", res["md"])

    def test_reclassified_project_forces_month_digest_fallback(self):
        # 先给八月/九月存档（此时还没有「后来改成个人」的项目）
        reports.generate(self.st, "monthly", "2026-08", use_llm=False)
        reports.generate(self.st, "monthly", "2026-09", use_llm=False)
        later = self.st.add_report_project("后来个人", "F:/c", category="work")
        self._entry("2026-07-12", "后来个人七月", "git", later)
        reports.generate(self.st, "monthly", "2026-07", use_llm=False)
        # 七月月报里含 later；现在把它改成个人项目，只有七月不再兼容
        self.st.update_report_project(later, category="personal")
        res = reports.generate(self.st, "quarterly", "2026-Q3", use_llm=False)
        cov = {x["period"]: x for x in res["meta"]["coverage"]}
        self.assertEqual(cov["2026-07"]["source"], "digest")
        self.assertEqual(cov["2026-08"]["source"], "report")
        self.assertEqual(cov["2026-09"]["source"], "report")
        self.assertIn("范围不一致", cov["2026-07"]["note"])
        # 回退摘要按当前 work 范围过滤，个人化的项目不再出现
        self.assertNotIn("后来个人七月", res["md"])


class ReportLlmConfigTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")

    def tearDown(self):
        self.st.close()

    def test_each_kind_overrides_shared_config(self):
        self.st.set_setting("report", {
            "llm": {"enabled": True, "connection_id": "base-conn",
                    "persona_role": "默认角色", "examples": "BASE"},
            "llm_by_kind": {
                "weekly": {"enabled": False, "persona_role": "周报角色"},
            },
        })
        weekly = report_kind_llm_config(self.st, "weekly")
        self.assertFalse(weekly["enabled"])
        self.assertEqual(weekly["persona_role"], "周报角色")
        self.assertEqual(weekly["connection_id"], "base-conn")
        self.assertEqual(weekly["examples"], "BASE")
        monthly = report_kind_llm_config(self.st, "monthly")
        self.assertTrue(monthly["enabled"])
        self.assertEqual(monthly["persona_role"], "默认角色")

        cfg = llm_config(self.st, "report", scene_cfg=weekly)
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["persona_role"], "周报角色")

    def test_devlog_does_not_inherit_report_examples(self):
        self.st.set_setting("report", {
            "llm": {"enabled": True, "connection_id": "base-conn",
                    "persona_role": "默认角色", "examples": "REPORT-SAMPLE"},
        })
        self.st.set_setting("devlog", {
            "examples": "DEV-SAMPLE",
            "llm": {"connection_id": "devlog-conn", "persona_role": "日志角色"},
        })
        dev = devlog_llm_config(self.st)
        self.assertEqual(dev["examples"], "")
        self.assertEqual(dev["connection_id"], "devlog-conn")
        self.assertEqual(dev["persona_role"], "日志角色")
        cfg = llm_config(self.st, "devlog", scene_cfg=dev)
        self.assertEqual(cfg["examples"], "")
        self.assertEqual(cfg["persona_role"], "日志角色")


class ReportLlmMigrationTest(unittest.TestCase):
    def test_legacy_shared_config_is_copied_once(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "vigil.db")
            st = Storage(path)
            st.set_setting("report", {
                "llm": {"enabled": True, "connection_id": "c1",
                        "persona_role": "旧角色", "examples": "OLD-SAMPLE"},
            })
            st.close()

            st = Storage(path)
            report = st.get_setting("report", {})
            self.assertTrue(report.get("llm_split_v1"))
            kinds = report.get("llm_by_kind") or {}
            self.assertEqual(set(kinds), set(rp.REPORT_KINDS))
            self.assertEqual(kinds["weekly"]["persona_role"], "旧角色")
            self.assertEqual(kinds["annual"]["examples"], "OLD-SAMPLE")
            devlog = st.get_setting("devlog", {})
            self.assertEqual(devlog["llm"]["persona_role"], "旧角色")
            self.assertEqual(devlog["examples"], "OLD-SAMPLE")
            # 用户之后独立清空周报配置，再启动不能被旧值灌回去
            kinds["weekly"] = {"enabled": False, "persona_role": ""}
            report["llm_by_kind"] = kinds
            st.set_setting("report", report)
            st.close()
            st = Storage(path)
            again = st.get_setting("report", {})
            self.assertFalse(again["llm_by_kind"]["weekly"]["enabled"])
            self.assertEqual(again["llm_by_kind"]["weekly"]["persona_role"], "")
            st.close()


class PeriodicApiTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.notifier = Notifier(self.st)
        self.scheduler = Scheduler(self.st, self.notifier, threading.Event())
        self.api = Api(self.st, self.scheduler, self.notifier, self_port=8688)
        self.work = self.st.add_report_project("工作A", "F:/a", category="work")
        self.personal = self.st.add_report_project("个人B", "F:/b", category="personal")
        self.st.add_report_entry("2026-09-10", "工作A九月", source="git",
                                 project_id=self.work, committed_at=1)
        self.st.add_report_entry("2026-09-12", "个人B九月", source="git",
                                 project_id=self.personal, committed_at=1)

    def tearDown(self):
        self.scheduler.stop()
        self.st.close()

    def call(self, method, path, query=None, body=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_project_category_api(self):
        _, d = self.call("GET", "/api/report/projects")
        by_id = {p["id"]: p for p in d["projects"]}
        self.assertEqual(by_id[self.personal]["category"], "personal")
        s, d = self.call("PUT", f"/api/report/projects/{self.work}",
                         body={"category": "personal"})
        self.assertEqual(s, 200)
        self.assertEqual(d["project"]["category"], "personal")
        with self.assertRaises(ApiError):
            self.call("PUT", f"/api/report/projects/{self.work}",
                      body={"category": "other"})
        # 只改分类时带上原路径不重新校验（旧路径可能暂时离线）
        s, d = self.call("PUT", f"/api/report/projects/{self.work}",
                         body={"path": "F:/a", "category": "work"})
        self.assertEqual(s, 200)
        # 真改路径才校验 .git
        with self.assertRaises(ApiError):
            self.call("PUT", f"/api/report/projects/{self.work}",
                      body={"path": "F:/not-a-real-repo"})

    def test_per_kind_and_devlog_ai_settings_merge(self):
        s, _ = self.call("POST", "/api/settings", body={
            "report": {"llm_by_kind": {
                "weekly": {"enabled": False, "persona_role": "周报角色"},
            }},
        })
        self.assertEqual(s, 200)
        _, d = self.call("GET", "/api/settings")
        weekly = d["report"]["llm_by_kind"]["weekly"]
        self.assertFalse(weekly["enabled"])
        self.assertEqual(weekly["persona_role"], "周报角色")
        self.assertNotIn("monthly", d["report"]["llm_by_kind"])

        s, _ = self.call("POST", "/api/settings", body={
            "devlog": {"llm": {"enabled": False, "persona_role": "日志角色"}},
        })
        self.assertEqual(s, 200)
        _, d = self.call("GET", "/api/settings")
        self.assertFalse(d["devlog"]["llm"]["enabled"])
        self.assertEqual(d["devlog"]["llm"]["persona_role"], "日志角色")
        # 日志保存不能碰周期报告
        self.assertFalse(d["report"]["llm_by_kind"]["weekly"]["enabled"])

    def test_generate_list_view_meta(self):
        s, d = self.call("POST", "/api/report/generate", body={
            "kind": "monthly", "period": "2026-09", "use_llm": False,
        })
        self.assertEqual(s, 200)
        self.assertIn("工作A九月", d["md"])
        self.assertNotIn("个人B九月", d["md"])
        self.assertEqual(d["meta"]["scope"]["mode"], "work")

        s, d = self.call("GET", "/api/report/list", query={"kind": ["monthly"]})
        self.assertEqual(s, 200)
        self.assertEqual(d["counts"]["monthly"], 1)
        self.assertEqual(d["reports"][0]["meta"]["scope"]["mode"], "work")

        s, d = self.call("GET", "/api/report/view",
                         query={"kind": ["monthly"], "period": ["2026-09"]})
        self.assertTrue(d["exists"])
        self.assertEqual(d["meta"]["scope"]["mode"], "work")
        self.assertEqual(d["label"], "2026 年 9 月")

    def test_invalid_period_is_400(self):
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/report/generate", body={
                "kind": "monthly", "period": "2026-13", "use_llm": False,
            })
        self.assertEqual(ctx.exception.status, 400)


class SchedulerPeriodicTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.scheduler = Scheduler(self.st, Notifier(self.st), threading.Event())

    def tearDown(self):
        self.scheduler.stop()
        self.st.close()

    def test_monthly_quarterly_annual_catch_up(self):
        import datetime
        today = datetime.date.today()
        current_month = rp.current_period("monthly", today)
        prev_month = rp.previous_period("monthly", current_month)
        current_quarter = rp.current_period("quarterly", today)
        prev_quarter = rp.previous_period("quarterly", current_quarter)
        current_year = rp.current_period("annual", today)
        prev_year = rp.previous_period("annual", current_year)
        # 每个周期都放一条数据，验证启动后的补跑
        for kind, period in (("monthly", prev_month), ("quarterly", prev_quarter),
                             ("annual", prev_year)):
            start, _ = rp.parse_period(kind, period)
            self.st.add_report_entry(start.strftime("%Y-%m-%d"), "补跑数据",
                                     source="manual")
        self.st.set_setting("report", {
            "monthly_enabled": True, "monthly_time": "00:00",
            "quarterly_enabled": True, "quarterly_time": "00:00",
            "annual_enabled": True, "annual_time": "00:00",
            "email_enabled": False,
        })
        self.scheduler._auto_generate_reports()
        self.assertIsNotNone(self.st.get_report("monthly", prev_month))
        self.assertIsNotNone(self.st.get_report("quarterly", prev_quarter))
        self.assertIsNotNone(self.st.get_report("annual", prev_year))

    def test_empty_periods_are_not_created(self):
        """启动补跑不能因为升级就生成一堆空月报/季报/年报。"""
        import datetime
        today = datetime.date.today()
        self.st.set_setting("report", {
            "monthly_enabled": True, "monthly_time": "00:00",
            "quarterly_enabled": True, "quarterly_time": "00:00",
            "annual_enabled": True, "annual_time": "00:00",
            "email_enabled": False,
        })
        self.scheduler._auto_generate_reports()
        self.assertIsNone(self.st.get_report(
            "monthly", rp.previous_period("monthly", rp.current_period("monthly", today))))
        self.assertIsNone(self.st.get_report(
            "quarterly", rp.previous_period("quarterly", rp.current_period("quarterly", today))))
        self.assertIsNone(self.st.get_report(
            "annual", rp.previous_period("annual", rp.current_period("annual", today))))


if __name__ == "__main__":
    unittest.main()
