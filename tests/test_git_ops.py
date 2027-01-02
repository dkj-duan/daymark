"""Git 项目工作台增强能力测试：git_ops（状态 / Diff / 扫描 / AI 提示词）与 storage 扩展。"""
import datetime as dt
import os
import shutil
import subprocess
import tempfile
import unittest

from vigil import git_ops
from vigil.storage import Storage


def _git(cwd: str, *args: str):
    env = dict(os.environ)
    env.setdefault("GIT_AUTHOR_NAME", "Alice")
    env.setdefault("GIT_AUTHOR_EMAIL", "alice@example.com")
    env.setdefault("GIT_COMMITTER_NAME", "Alice")
    env.setdefault("GIT_COMMITTER_EMAIL", "alice@example.com")
    proc = subprocess.run(
        ["git", "-C", cwd, *args],
        capture_output=True, encoding="utf-8", errors="replace", env=env, timeout=15,
        creationflags=0x08000000 if os.name == "nt" else 0,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"git {args} failed: {proc.stderr}")
    return proc.stdout.strip()


class GitOpsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vigil_git_ops_")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _init_repo(self, rel: str) -> tuple[str, str]:
        repo = os.path.join(self.tmp, rel)
        os.makedirs(repo, exist_ok=True)
        _git(repo, "init")
        _git(repo, "config", "user.name", "Alice")
        _git(repo, "config", "user.email", "alice@example.com")
        p = os.path.join(repo, "hello.py")
        with open(p, "w", encoding="utf-8") as f:
            f.write("print('v1')\n")
        _git(repo, "add", "hello.py")
        _git(repo, "commit", "-m", "feat(core): 初始化项目\n\n补充多行提交正文说明")
        with open(p, "w", encoding="utf-8") as f:
            f.write("print('v1')\nprint('v2')\n")
        _git(repo, "add", "hello.py")
        _git(repo, "commit", "-m", "fix(core): 修复第二行输出")
        head = _git(repo, "rev-parse", "HEAD")
        return repo, head

    def test_classify_and_merge_detection(self):
        self.assertEqual(git_ops.classify_commit_type("feat(git): Diff 抽屉"), "feat")
        self.assertEqual(git_ops.classify_commit_type("fix: 空指针"), "fix")
        self.assertEqual(git_ops.classify_commit_type("refactor: 拆分模块"), "style")
        self.assertEqual(git_ops.classify_commit_type("docs: 更新 README"), "docs")
        self.assertEqual(git_ops.classify_commit_type("chore(ci): 升级依赖"), "chore")
        self.assertEqual(git_ops.classify_commit_type("随机杂项改动"), "other")
        self.assertTrue(git_ops.is_merge_subject("Merge branch 'main' into dev"))
        self.assertFalse(git_ops.is_merge_subject("feat: merge sort helper"))

    def test_repo_status_and_missing(self):
        repo, _ = self._init_repo("alpha")
        st = git_ops.repo_status(repo)
        self.assertTrue(st["ok"])
        self.assertEqual(st["dirty"], 0)
        self.assertTrue(bool(st["branch"]))

        # 造一个未跟踪文件和一个工作区修改
        with open(os.path.join(repo, "untracked.txt"), "w", encoding="utf-8") as f:
            f.write("hi\n")
        with open(os.path.join(repo, "hello.py"), "a", encoding="utf-8") as f:
            f.write("print('v3')\n")
        st2 = git_ops.repo_status(repo)
        self.assertEqual(st2["untracked"], 1)
        self.assertEqual(st2["unstaged"], 1)
        self.assertEqual(st2["dirty"], 2)

        missing = git_ops.repo_status(os.path.join(self.tmp, "nope"))
        self.assertFalse(missing["ok"])
        self.assertTrue(missing["missing"])

    def test_commit_detail_and_diff(self):
        repo, head = self._init_repo("beta")
        detail = git_ops.commit_detail(repo, head)
        self.assertTrue(detail["ok"])
        self.assertEqual(detail["subject"], "fix(core): 修复第二行输出")
        self.assertEqual(detail["author"], "Alice")
        self.assertEqual(detail["stats"]["files"], 1)
        self.assertEqual(detail["stats"]["added"], 1)
        self.assertEqual(detail["files"][0]["path"], "hello.py")
        self.assertIn("+print('v2')", detail["files"][0]["patch"])

        bad = git_ops.commit_detail(repo, "not-a-sha!")
        self.assertFalse(bad["ok"])

    def test_scan_repos_skips_ignored_and_marks_existing(self):
        r1, _ = self._init_repo("ws/repo-a")
        r2, _ = self._init_repo("ws/repo-b")
        os.makedirs(os.path.join(self.tmp, "ws", "node_modules", "fake", ".git"), exist_ok=True)
        found, err = git_ops.scan_repos(os.path.join(self.tmp, "ws"), existing_paths=[r1], max_depth=2)
        self.assertIsNone(err)
        by_name = {r["name"]: r for r in found}
        self.assertIn("repo-a", by_name)
        self.assertIn("repo-b", by_name)
        self.assertNotIn("fake", by_name)
        self.assertTrue(by_name["repo-a"]["exists"])
        self.assertFalse(by_name["repo-b"]["exists"])

    def test_summary_messages_modes(self):
        sample = [{"day": "2026-12-21", "project_name": "vigil", "author": "Alice",
                   "ref": "abcdef1234", "content": "feat: add diff drawer"}]
        for mode in ("changelog", "standup", "summary", "qa"):
            msgs = git_ops.build_summary_messages(sample, mode=mode, scope_label="vigil")
            self.assertEqual(len(msgs), 2)
            self.assertIn("add diff drawer", msgs[1]["content"])


class GitStorageExtensionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vigil_git_st_")
        self.st = Storage(os.path.join(self.tmp, "test.db"))

    def tearDown(self):
        self.st.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_commit_type_hide_merges_prune_and_heatmap(self):
        pid = self.st.add_report_project("demo", self.tmp)
        today = dt.date.today().strftime("%Y-%m-%d")
        yest = (dt.date.today() - dt.timedelta(days=1)).strftime("%Y-%m-%d")

        self.st.add_report_entry(today, "feat(ui): 新功能", source="git", project_id=pid, ref="1111111", author="Alice")
        self.st.add_report_entry(today, "fix: 修复崩溃", source="git", project_id=pid, ref="2222222", author="Bob")
        self.st.add_report_entry(yest, "Merge branch 'main' into dev", source="git", project_id=pid, ref="3333333", author="Alice")
        self.st.add_report_entry(yest, "docs: 补充说明", source="git", project_id=pid, ref="4444444", author="Alice")

        self.assertEqual(self.st.count_report_entries(source="git", project_id=pid, commit_type="feat"), 1)
        self.assertEqual(self.st.count_report_entries(source="git", project_id=pid, commit_type="fix"), 1)
        self.assertEqual(self.st.count_report_entries(source="git", project_id=pid, hide_merges=True), 3)

        hm = self.st.git_heatmap_and_types(project_id=pid, days=30, hide_merges=True)
        self.assertEqual(hm["total"], 3)
        self.assertEqual(hm["active_days"], 2)
        self.assertEqual(hm["streak"], 2)
        self.assertEqual(hm["types"]["feat"], 1)
        self.assertEqual(hm["types"]["fix"], 1)
        self.assertEqual(hm["types"]["docs"], 1)

        # 清理非 Alice 且清理 Merge 提交
        deleted = self.st.prune_project_git_entries(pid, author_filters=["Alice"], remove_merges=True)
        self.assertEqual(deleted, 2)
        remain = self.st.report_entries(source="git", project_id=pid)
        self.assertEqual(len(remain), 2)
        self.assertTrue(all(r["author"] == "Alice" for r in remain))

    def test_multi_project_ids_and_git_ai_scene(self):
        from vigil.settings_contract import ai_scene_settings, ai_view
        p1 = self.st.add_report_project("p1", self.tmp)
        p2 = self.st.add_report_project("p2", self.tmp)
        p3 = self.st.add_report_project("p3", self.tmp)
        today = dt.date.today().strftime("%Y-%m-%d")
        self.st.add_report_entry(today, "feat: a", source="git", project_id=p1, ref="aaaa111")
        self.st.add_report_entry(today, "fix: b", source="git", project_id=p2, ref="bbbb222")
        self.st.add_report_entry(today, "docs: c", source="git", project_id=p3, ref="cccc333")

        self.assertEqual(self.st.count_report_entries(source="git", project_ids=[p1, p2]), 2)
        rows = self.st.report_entries(source="git", project_ids=[p1, p3])
        self.assertEqual({r["project_id"] for r in rows}, {p1, p3})

        view = ai_view({})
        self.assertIn("git", view)
        self.assertEqual(ai_scene_settings(self.st, "git")["thinking"], "auto")


if __name__ == "__main__":
    unittest.main()
