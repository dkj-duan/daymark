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
from vigil.storage import Storage, normalize_author_filter, parse_author_filter


def _git(repo, *args, date=None, author=None):
    env = dict(os.environ)
    # 环境里可能带 GIT_AUTHOR_*，显式覆盖避免污染测试作者
    name, email = author or ("tester", "t@t.c")
    env["GIT_AUTHOR_NAME"] = name
    env["GIT_AUTHOR_EMAIL"] = email
    env["GIT_COMMITTER_NAME"] = name
    env["GIT_COMMITTER_EMAIL"] = email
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


def _commit_as(repo, name, email, msg, date=None):
    """写入一次变更并以指定作者提交（环境 GIT_AUTHOR_* 可能覆盖本地 config）。"""
    path = os.path.join(repo, f"chg_{name}_{abs(hash(msg)) % 10**8}.txt")
    with open(path, "w") as f:
        f.write(msg)
    _git(repo, "add", ".", date=date, author=(name, email))
    return _git(repo, "commit", "-m", msg, date=date, author=(name, email))


class StorageReportsTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")

    def test_project_crud(self):
        pid = self.st.add_report_project("官网", "F:/code/site", author_filter=" alice ")
        p = self.st.get_report_project(pid)
        self.assertEqual(p["name"], "官网")
        self.assertTrue(p["active"])
        self.assertEqual(p["last_sync"], 0)
        self.assertEqual(p["author_filter"], "alice")

        self.st.update_report_project(pid, name="官网前端", active=False)
        p = self.st.get_report_project(pid)
        self.assertEqual(p["name"], "官网前端")
        self.assertFalse(p["active"])
        self.assertEqual(p["author_filter"], "alice")

        self.st.update_report_project(pid, last_sync=123)
        self.assertEqual(self.st.get_report_project(pid)["last_sync"], 123)

        self.st.update_report_project(pid, author_filter="bob")
        self.assertEqual(self.st.get_report_project(pid)["author_filter"], "bob")

        self.st.update_report_project(pid, author_filter="")
        self.assertEqual(self.st.get_report_project(pid)["author_filter"], "")

        # 未传 author_filter 的字段更新不清空过滤
        self.st.update_report_project(pid, author_filter="carol")
        self.st.update_report_project(pid, name="改名")
        self.assertEqual(self.st.get_report_project(pid)["author_filter"], "carol")

        self.st.delete_report_project(pid)
        self.assertIsNone(self.st.get_report_project(pid))
        self.assertEqual(self.st.list_report_projects(), [])

    def test_author_filter_normalize_multi(self):
        self.assertEqual(normalize_author_filter(None), "")
        self.assertEqual(normalize_author_filter(""), "")
        self.assertEqual(normalize_author_filter(["alice", " bob ", "", "alice"]), "alice,bob")
        self.assertEqual(normalize_author_filter(" alice, bob ,alice "), "alice,bob")
        self.assertEqual(parse_author_filter("alice,bob"), ["alice", "bob"])
        self.assertEqual(parse_author_filter(""), [])
        pid = self.st.add_report_project("多选", "F:/x", author_filter=["a", "b", "a"])
        self.assertEqual(self.st.get_report_project(pid)["author_filter"], "a,b")
        self.st.update_report_project(pid, author_filter=["b", "c"])
        self.assertEqual(self.st.get_report_project(pid)["author_filter"], "b,c")
        self.st.update_report_project(pid, author_filter=[])
        self.assertEqual(self.st.get_report_project(pid)["author_filter"], "")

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

    def test_git_entries_sort_by_committed_at_desc(self):
        """Git 提交流：最新日期在最上；同日按提交人时间降序。"""
        pid = self.st.add_report_project("排序测试", "F:/repo")
        # 旧日期、时间较晚入库
        self.st.add_report_entry(
            "2026-09-10", "旧日期提交", source="git", project_id=pid,
            ref="old-day", committed_at=5_000_000)
        # 新日期、时间较早（同日多条时用）
        self.st.add_report_entry(
            "2026-09-20", "新日期较早提交", source="git", project_id=pid,
            ref="new-early", committed_at=8_000_000)
        self.st.add_report_entry(
            "2026-09-20", "新日期较晚提交", source="git", project_id=pid,
            ref="new-late", committed_at=9_000_000)
        rows = self.st.report_entries(source="git", order="desc")
        self.assertEqual(
            [r["content"] for r in rows],
            ["新日期较晚提交", "新日期较早提交", "旧日期提交"])
        # 升序时最旧日期在最上
        rows_asc = self.st.report_entries(source="git", order="asc")
        self.assertEqual(
            [r["content"] for r in rows_asc],
            ["旧日期提交", "新日期较早提交", "新日期较晚提交"])

    def test_projects_sorted_by_last_commit(self):
        """项目卡片按最近提交时间降序。"""
        p_old = self.st.add_report_project("旧项目", "F:/old")
        p_new = self.st.add_report_project("新项目", "F:/new")
        self.st.add_report_entry("2026-09-01", "旧提交", source="git",
                                 project_id=p_old, ref="o1", committed_at=1000)
        self.st.add_report_entry("2026-09-18", "新提交", source="git",
                                 project_id=p_new, ref="n1", committed_at=9000)
        names = [p["name"] for p in self.st.list_report_projects()]
        self.assertEqual(names, ["新项目", "旧项目"])
        self.assertEqual(self.st.list_report_projects()[0]["last_commit_at"], 9000)

    def test_report_upsert(self):
        self.st.save_report("daily", "2026-09-18", "v1")
        self.st.save_report("daily", "2026-09-18", "v2")  # 同 kind+period 覆盖
        self.assertEqual(self.st.get_report("daily", "2026-09-18")["content_md"], "v2")
        self.st.save_report("weekly", "2026-09-14", "周报")
        self.assertEqual(len(self.st.list_reports(kind="weekly")), 1)
        self.assertEqual(len(self.st.list_reports()), 2)


    def test_weekly_template_from_settings_is_used(self):
        """设置页保存的周报模板必须真正生效：调用方没人传 template 时也要读到设置。"""
        anchor = datetime.date.today()
        monday = anchor - datetime.timedelta(days=anchor.weekday())
        self.st.set_setting("report", {"weekly_template": "自定义抬头\n{{days}}\n自定义结尾"})
        md = reports.build_weekly(self.st, monday)
        self.assertIn("自定义抬头", md)
        self.assertIn("自定义结尾", md)
        self.assertNotIn("工作周报", md, "有自定义模板时不该回落内置模板")

        # 显式传参优先于设置
        md2 = reports.build_weekly(self.st, monday, template="传参优先 {{range}}")
        self.assertIn("传参优先", md2)
        self.assertNotIn("自定义抬头", md2)

        # 模板清空 → 回落内置
        self.st.set_setting("report", {"weekly_template": "   "})
        self.assertIn("工作周报", reports.build_weekly(self.st, monday))

        # 走 generate 的自动链路同样生效（调度器就是这么调的）
        self.st.set_setting("report", {"weekly_template": "生成链路 {{range}}",
                                       "llm": {"enabled": False}})
        self.assertIn("生成链路", reports.generate(self.st, "weekly", monday.isoformat())["md"])

    def test_search_treats_like_wildcards_literally(self):
        """搜 "100%" 要按字面匹配：LIKE 的通配符不转义会连带命中无关条目。"""
        day = datetime.date.today().isoformat()
        self.st.add_report_entry(day=day, content="完成度 100% 上线")
        self.st.add_report_entry(day=day, content="完成度 未知 上线")
        hits = self.st.report_entries(start_day=day, end_day=day, q="100%")
        self.assertEqual(len(hits), 1)
        self.assertIn("100%", hits[0]["content"])
        self.assertEqual(len(self.st.report_entries(start_day=day, end_day=day, q="a_b")), 0)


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

    def test_sync_skips_orca_checkpoint_commits(self):
        """Orca checkpoint 等工具自动提交不进提交记录（只录真正提交）。"""
        from vigil.reports_build import is_noise_git_commit
        self.assertTrue(is_noise_git_commit(
            "orca checkpoint ref=refs/orca/checkpoints/b5ce/turn-d60b"))
        self.assertTrue(is_noise_git_commit(
            "Merge orca checkpoint refs/orca/checkpoints/x/turn-y"))
        self.assertFalse(is_noise_git_commit("feat: 用户登录接口"))
        self.assertFalse(is_noise_git_commit("Reduce island frontend resource usage"))

        _commit_as(self.repo, "Orca", "orca@local",
                   "orca checkpoint ref=refs/orca/checkpoints/abc/turn-xyz")
        with open(os.path.join(self.repo, "real.txt"), "w") as f:
            f.write("ok")
        _commit_as(self.repo, "tester", "tester@x.com", "fix: 真提交")

        project = self.st.get_report_project(self.pid)
        added, err = reports.sync_project(self.st, project)
        self.assertIsNone(err)
        contents = {e["content"] for e in self.st.report_entries()}
        self.assertIn("fix: 真提交", contents)
        self.assertFalse(any("orca checkpoint" in c for c in contents))
        # _make_repo 2 条 + 真提交 1 条；checkpoint 不录
        git_rows = self.st.report_entries(source="git")
        self.assertEqual(len(git_rows), 3)
        self.assertEqual(added, 3)

    def test_sync_respects_author_filter(self):
        """author_filter 只收集匹配上传人的提交。"""
        _commit_as(self.repo, "alice", "alice@x.com", "feat: alice 的功能")
        with open(os.path.join(self.repo, "b.txt"), "w") as f:
            f.write("x")
        _commit_as(self.repo, "bob", "bob@x.com", "feat: bob 的功能")

        self.st.update_report_project(self.pid, author_filter="alice")
        project = self.st.get_report_project(self.pid)
        added, err = reports.sync_project(self.st, project)
        self.assertIsNone(err)
        self.assertEqual(added, 1)  # 仅 alice，不含 tester/bob
        authors = {e["author"] for e in self.st.report_entries()}
        self.assertIn("alice", authors)
        self.assertNotIn("bob", authors)
        contents = {e["content"] for e in self.st.report_entries()}
        self.assertIn("feat: alice 的功能", contents)
        self.assertNotIn("feat: bob 的功能", contents)
        self.assertNotIn("feat: 用户登录接口", contents)

        # 切换过滤 bob 并全量重扫
        self.st.update_report_project(self.pid, author_filter="bob", last_sync=0)
        project = self.st.get_report_project(self.pid)
        added, err = reports.sync_project(self.st, project)
        self.assertIsNone(err)
        self.assertEqual(added, 1)
        contents = {e["content"] for e in self.st.report_entries()}
        self.assertIn("feat: bob 的功能", contents)
        authors = {e["author"] for e in self.st.report_entries()}
        self.assertIn("bob", authors)

    def test_sync_respects_multi_author_filter(self):
        """多人过滤：选中的都收集，未选中的排除。"""
        _commit_as(self.repo, "alice", "alice@x.com", "feat: alice 的功能")
        with open(os.path.join(self.repo, "m1.txt"), "w") as f:
            f.write("m1")
        _commit_as(self.repo, "bob", "bob@x.com", "feat: bob 的功能")
        with open(os.path.join(self.repo, "m2.txt"), "w") as f:
            f.write("m2")
        _commit_as(self.repo, "carol", "carol@x.com", "feat: carol 的功能")

        self.st.update_report_project(
            self.pid, author_filter=["alice", "bob"], last_sync=0)
        project = self.st.get_report_project(self.pid)
        added, err = reports.sync_project(self.st, project)
        self.assertIsNone(err)
        self.assertEqual(added, 2)
        contents = {e["content"] for e in self.st.report_entries()}
        self.assertIn("feat: alice 的功能", contents)
        self.assertIn("feat: bob 的功能", contents)
        self.assertNotIn("feat: carol 的功能", contents)
        self.assertNotIn("feat: 用户登录接口", contents)
        authors = {e["author"] for e in self.st.report_entries()}
        self.assertNotIn("carol", authors)
        self.assertNotIn("tester", authors)

    def test_sync_author_filter_case_and_regex_safe(self):
        """过滤值大小写不敏感；含正则元字符不导致 git fatal。"""
        _commit_as(self.repo, "Dev[Core]", "dev@x.com", "feat: 带括号作者")
        with open(os.path.join(self.repo, "rx.txt"), "w") as f:
            f.write("rx")
        _commit_as(self.repo, "other", "o@x.com", "feat: 其他人")

        # 大小写与字面量 [ 都应命中 Dev[Core]
        self.st.update_report_project(
            self.pid, author_filter=["dev[core]"], last_sync=0)
        project = self.st.get_report_project(self.pid)
        added, err = reports.sync_project(self.st, project)
        self.assertIsNone(err)
        contents = {e["content"] for e in self.st.report_entries()}
        self.assertIn("feat: 带括号作者", contents)
        self.assertNotIn("feat: 其他人", contents)
        self.assertGreaterEqual(added, 1)

        # 未闭合 [ 不应让同步返回错误
        self.st.update_report_project(
            self.pid, author_filter=["[abc"], last_sync=0)
        project = self.st.get_report_project(self.pid)
        added, err = reports.sync_project(self.st, project)
        self.assertIsNone(err)

    def test_list_repo_authors_invalid_path(self):
        self.assertEqual(reports.list_repo_authors(tempfile.mkdtemp()), [])
        self.assertEqual(reports.list_repo_authors("foo\x00bar"), [])

    def test_list_repo_authors(self):
        _commit_as(self.repo, "alice", "alice@x.com", "feat: a")
        with open(os.path.join(self.repo, "c.txt"), "w") as f:
            f.write("c")
        _commit_as(self.repo, "bob", "bob@x.com", "feat: b")
        authors = reports.list_repo_authors(self.repo)
        names = {a["author"] for a in authors}
        self.assertIn("alice", names)
        self.assertIn("bob", names)
        self.assertIn("tester", names)
        self.assertTrue(all(a.get("from_repo") for a in authors))
        self.assertEqual(reports.list_repo_authors(tempfile.mkdtemp()), [])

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

        # 夹具提交固定在「昨天」，周一跑时昨天属于上一周，
        # 按提交所在周取周一，否则这条断言每周一必挂
        anchor = datetime.date.today() - datetime.timedelta(days=1)
        monday = anchor - datetime.timedelta(days=anchor.weekday())
        wmd = reports.build_weekly(self.st, monday)
        self.assertIn("工作周报", wmd)
        self.assertIn("feat: 用户登录接口", wmd)

        res = reports.generate(self.st, "weekly", monday.isoformat())
        self.assertEqual(res["source"], "template")
        self.assertEqual(self.st.get_report("weekly", monday.isoformat())["content_md"], res["md"])

    def test_generate_use_llm_false_skips_polish(self):
        """use_llm=False 时即使设置启用了 LLM 也只出模板文本。"""
        self.st.set_setting("report", {
            "llm": {"enabled": True, "api_key": "sk-test",
                    "base_url": "https://example.invalid/v1", "model": "x"},
        })
        monday = datetime.date.today() - datetime.timedelta(days=datetime.date.today().weekday())
        period = monday.isoformat()
        res = reports.generate(self.st, "weekly", period, use_llm=False)
        self.assertEqual(res["source"], "template")
        self.assertIn("工作周报", res["md"])
        # API 层透传
        ApiStorage = type(self.st)
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        import threading
        api = Api(self.st, Scheduler(self.st, Notifier(self.st), threading.Event()), Notifier(self.st))
        status, data = api.handle("POST", "/api/report/generate", {}, {
            "kind": "weekly", "period": period, "use_llm": False,
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["source"], "template")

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
        s, d = self.call("POST", "/api/report/projects",
                         body={"path": self.repo, "author_filter": ["tester", "alice"]})
        self.assertEqual(s, 200)
        pid = d["project"]["id"]
        self.assertEqual(d["project"]["author_filter"], "tester,alice")

        s, d = self.call("POST", f"/api/report/projects/{pid}/sync")
        self.assertEqual(d["added"], 2)
        self.assertEqual(d["project"]["author_filter"], "tester,alice")

        s, d = self.call("PUT", f"/api/report/projects/{pid}",
                         body={"author_filter": []})
        self.assertEqual(s, 200)
        self.assertEqual(d["project"]["author_filter"], "")

        s, d = self.call("PUT", f"/api/report/projects/{pid}",
                         body={"author_filter": "tester"})
        self.assertEqual(d["project"]["author_filter"], "tester")

        s, d = self.call("PUT", f"/api/report/projects/{pid}",
                         body={"author_filter": ["tester", "bob", "tester"]})
        self.assertEqual(d["project"]["author_filter"], "tester,bob")

        # 缺省键不改动过滤
        s, d = self.call("PUT", f"/api/report/projects/{pid}", body={"active": True})
        self.assertEqual(d["project"]["author_filter"], "tester,bob")

        s, d = self.call("GET", "/api/report/authors", query={"path": [self.repo]})
        self.assertEqual(s, 200)
        names = {a["author"] for a in d["authors"]}
        self.assertIn("tester", names)

        # 无效 path（含 NUL）不 500，仓库部分为空
        s, d = self.call("GET", "/api/report/authors", query={"path": ["foo\x00bar"]})
        self.assertEqual(s, 200)
        self.assertIsInstance(d["authors"], list)

        s, d = self.call("GET", "/api/report/authors", query={"path": [tempfile.mkdtemp()]})
        self.assertEqual(s, 200)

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
