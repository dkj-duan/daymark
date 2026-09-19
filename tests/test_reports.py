"""日报/周报模块测试：存储层、git 同步、报告构建、API。"""
import datetime
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import reports
from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler, _parse_hhmm
from vigil.storage import Storage


def _git(repo, *args, date=None):
    env = dict(os.environ)
    if date:
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, env=env)
    assert r.returncode == 0, (args, r.stderr)
    return r


def _make_repo():
    repo = tempfile.mkdtemp(prefix="vigil_test_repo_")
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.email", "t@t.c")
    _git(repo, "config", "user.name", "tester")
    yesterday = (datetime.date.today() - datetime.timedelta(days=1)).strftime("%Y-%m-%dT10:00:00")
    with open(os.path.join(repo, "a.txt"), "w") as f:
        f.write("1")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "feat: 用户登录接口", date=yesterday)
    with open(os.path.join(repo, "a.txt"), "w") as f:
        f.write("2")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "fix: 修复空指针", date=yesterday)
    return repo


class StorageReportsTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")

    def test_project_crud(self):
        pid = self.st.add_report_project("官网", "F:/code/site")
        p = self.st.get_report_project(pid)
        self.assertEqual(p["name"], "官网")
        self.assertTrue(p["active"])
        self.assertEqual(p["last_sync"], 0)

        self.st.update_report_project(pid, name="官网前端", active=False)
        p = self.st.get_report_project(pid)
        self.assertEqual(p["name"], "官网前端")
        self.assertFalse(p["active"])

        self.st.update_report_project(pid, last_sync=123)
        self.assertEqual(self.st.get_report_project(pid)["last_sync"], 123)

        self.st.delete_report_project(pid)
        self.assertIsNone(self.st.get_report_project(pid))
        self.assertEqual(self.st.list_report_projects(), [])

    def test_entry_dedup_by_ref(self):
        eid1 = self.st.add_report_entry("2026-09-18", "提交A", source="git",
                                        project_id=1, ref="abc")
        self.assertIsNotNone(eid1)
        self.assertIsNone(self.st.add_report_entry("2026-09-18", "提交A重复", source="git",
                                                   project_id=1, ref="abc"))
        # 不同项目同 hash 不冲突
        self.assertIsNotNone(self.st.add_report_entry(
            "2026-09-18", "提交A", source="git", project_id=2, ref="abc"))
        # 手动条目无 ref，可任意多条
        self.assertIsNotNone(self.st.add_report_entry("2026-09-18", "手动1"))
        self.assertIsNotNone(self.st.add_report_entry("2026-09-18", "手动2"))

    def test_entry_range_query(self):
        self.st.add_report_entry("2026-09-15", "周一的工作")
        self.st.add_report_entry("2026-09-19", "周五的工作")
        rows = self.st.report_entries(start_day="2026-09-15", end_day="2026-09-19")
        self.assertEqual(len(rows), 2)
        rows = self.st.report_entries(day="2026-09-19")
        self.assertEqual([r["content"] for r in rows], ["周五的工作"])

    def test_report_upsert(self):
        self.st.save_report("daily", "2026-09-18", "v1")
        self.st.save_report("daily", "2026-09-18", "v2")  # 同 kind+period 覆盖
        self.assertEqual(self.st.get_report("daily", "2026-09-18")["content_md"], "v2")
        self.st.save_report("weekly", "2026-09-14", "周报")
        self.assertEqual(len(self.st.list_reports(kind="weekly")), 1)
        self.assertEqual(len(self.st.list_reports()), 2)


class GitSyncTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.repo = _make_repo()
        self.pid = self.st.add_report_project("测试项目", self.repo)

    def test_sync_collects_and_dedups(self):
        project = self.st.get_report_project(self.pid)
        added, err = reports.sync_project(self.st, project)
        self.assertIsNone(err)
        self.assertEqual(added, 2)
        yesterday = (datetime.date.today() - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        entries = self.st.report_entries(day=yesterday)
        contents = {e["content"] for e in entries}
        self.assertIn("feat: 用户登录接口", contents)
        self.assertIn("fix: 修复空指针", contents)
        self.assertTrue(all(e["project_name"] == "测试项目" for e in entries))

        # 再次同步：无新增（hash 去重）
        project = self.st.get_report_project(self.pid)
        added2, _ = reports.sync_project(self.st, project)
        self.assertEqual(added2, 0)

    def test_sync_invalid_path(self):
        pid = self.st.add_report_project("坏项目", tempfile.mkdtemp())  # 非 git 目录
        added, err = reports.sync_project(self.st, self.st.get_report_project(pid))
        self.assertEqual(added, 0)
        self.assertTrue(err)

    def test_first_sync_pulls_full_history(self):
        """首次同步要收集全部历史（包括很久以前的提交），而不是只回看几天。"""
        old = (datetime.date.today() - datetime.timedelta(days=60)).strftime("%Y-%m-%dT15:00:00")
        with open(os.path.join(self.repo, "old.txt"), "w") as f:
            f.write("old")
        _git(self.repo, "add", ".")
        _git(self.repo, "commit", "-m", "feat: 六十年前的老提交", date=old)
        added, err = reports.sync_project(self.st, self.st.get_report_project(self.pid))
        self.assertIsNone(err)
        self.assertEqual(added, 3)  # 老提交 + 原有两条
        old_day = (datetime.date.today() - datetime.timedelta(days=60)).strftime("%Y-%m-%d")
        contents = {e["content"] for e in self.st.report_entries(day=old_day)}
        self.assertIn("feat: 六十年前的老提交", contents)

    def test_generate_daily_and_weekly(self):
        reports.sync_project(self.st, self.st.get_report_project(self.pid))
        self.st.add_report_entry(datetime.date.today().isoformat(), "整理日报模块")
        today = datetime.date.today().isoformat()
        md = reports.build_daily(self.st, today)
        self.assertIn("工作日报", md)
        self.assertIn("整理日报模块", md)
        self.assertIn("服务运行情况", md)  # Vigil 监控概况章节

        monday = datetime.date.today() - datetime.timedelta(days=datetime.date.today().weekday())
        wmd = reports.build_weekly(self.st, monday)
        self.assertIn("工作周报", wmd)
        self.assertIn("feat: 用户登录接口", wmd)

        res = reports.generate(self.st, "weekly", monday.isoformat())
        self.assertEqual(res["source"], "template")
        self.assertEqual(self.st.get_report("weekly", monday.isoformat())["content_md"], res["md"])

    def test_md_to_html(self):
        html = reports.md_to_html("# 标题\n\n- **加粗**条目 `code`\n\n| a | b |\n| --- | --- |\n| 1 | 2 |")
        self.assertIn("标题", html)
        self.assertIn("<b>加粗</b>", html)
        self.assertIn("<table", html)
        self.assertIn("<li", html)


class ReportApiTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.notifier = Notifier(self.st)
        self.scheduler = Scheduler(self.st, self.notifier, __import__("threading").Event())
        self.api = Api(self.st, self.scheduler, self.notifier, self_port=8686)
        self.repo = _make_repo()

    def call(self, method, path, query=None, body=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_full_report_flow(self):
        s, d = self.call("POST", "/api/report/projects", body={"path": self.repo})
        self.assertEqual(s, 200)
        pid = d["project"]["id"]

        s, d = self.call("POST", f"/api/report/projects/{pid}/sync")
        self.assertEqual(d["added"], 2)

        yesterday = (datetime.date.today() - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        s, d = self.call("POST", "/api/report/entries", body={"content": "写日报测试"})
        self.assertEqual(s, 200)
        self.assertEqual(d["entry"]["source"], "manual")

        s, d = self.call("GET", "/api/report/view", query={"kind": ["daily"], "period": [yesterday]})
        self.assertIn("用户登录接口", d["md"])

        s, d = self.call("POST", "/api/report/generate", body={"kind": "daily", "period": yesterday})
        self.assertEqual(d["source"], "template")
        s, d = self.call("GET", "/api/report/view", query={"kind": ["daily"], "period": [yesterday]})
        self.assertTrue(d["exists"])

        s, d = self.call("DELETE", "/api/report/projects/999")
        self.assertEqual(s, 200)  # 删除不存在的不报错（幂等）
        with self.assertRaises(ApiError):
            self.call("POST", "/api/report/projects", body={"path": os.path.sep + "definitely" + "not" + "exist"})

    def test_settings_roundtrip_and_mask(self):
        s, d = self.call("POST", "/api/settings", body={
            "report": {"daily_time": "21:30", "weekly_day": 4,
                       "llm": {"enabled": True, "base_url": "https://x/v1",
                               "model": "m1", "api_key": "sk-secret"}}})
        s, d = self.call("GET", "/api/settings")
        r = d["report"]
        self.assertEqual(r["daily_time"], "21:30")
        self.assertEqual(r["weekly_day"], 4)
        self.assertTrue(r["llm"]["has_key"])
        self.assertEqual(r["llm"]["api_key"], "")  # 掩码

        # 留空不覆盖
        self.call("POST", "/api/settings", body={"report": {"llm": {"model": "m2", "api_key": ""}}})
        _, d = self.call("GET", "/api/settings")
        self.assertEqual(d["report"]["llm"]["model"], "m2")

        with self.assertRaises(ApiError):
            self.call("POST", "/api/settings", body={"report": {"daily_time": "坏格式"}})


class SchedulerReportTest(unittest.TestCase):
    def test_parse_hhmm(self):
        self.assertEqual(_parse_hhmm("22:05", 22, 0), (22, 5))
        self.assertEqual(_parse_hhmm("9:00", 22, 0), (9, 0))
        self.assertEqual(_parse_hhmm("bad", 22, 0), (22, 0))
        self.assertEqual(_parse_hhmm(None, 18, 30), (18, 30))
        self.assertEqual(_parse_hhmm("99:99", 22, 0), (23, 59))


if __name__ == "__main__":
    unittest.main()
