"""2.0：统计回顾 / 导出 / 通知时间线 / 待办进日报 / 对话式精修。"""
import datetime
import json
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.reports import REFINE_PRESETS, build_daily, build_weekly, llm_refine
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


if __name__ == "__main__":
    unittest.main()
