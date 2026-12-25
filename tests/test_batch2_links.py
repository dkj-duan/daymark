"""Tests for Batch 2 cross-module linkages: @ context sources, Inbox batch ops, Git->GitHub slug."""
import os
import tempfile
import unittest
from unittest.mock import patch

from vigil import ai_context, git_ops
from vigil.api import Api, ApiError
from vigil.storage import Storage


class Batch2LinkageTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.addCleanup(self.storage.close)
        self.api = Api(self.storage, None, None)

    def test_ai_context_new_sources_and_clipboard_secret_filter(self):
        self.storage.save_devlog("2026-12-25", "今日进展", "完成了批量整理与全站联动")
        self.storage.gh_fav_add({"repo": "octo/daymark", "stars": 123, "desc": "Local workbench"})
        self.storage.add_clipboard_item(kind="text", content="normal helpful snippet", text_preview="normal helpful snippet")
        self.storage.add_clipboard_item(kind="text", content="Authorization: Bearer sk-secret-123", text_preview="Bearer")

        res = ai_context.build_context(self.storage, ["devlog", "github_favs", "clipboard"], budget_chars=4000)
        ctx = res["context"]
        self.assertIn("@近期开发日志", ctx)
        self.assertIn("今日进展", ctx)
        self.assertIn("octo/daymark", ctx)
        self.assertIn("normal helpful snippet", ctx)
        self.assertNotIn("sk-secret-123", ctx)

    def test_inbox_batch_merge_todo_archive_delete(self):
        i1 = self.storage.add_inbox_item("quick", "第一条灵感", "细节 A", "", [])["id"]
        i2 = self.storage.add_inbox_item("quick", "第二条灵感", "细节 B", "", [])["id"]
        i3 = self.storage.add_inbox_item("quick", "待办事项", "买咖啡", "", [])["id"]
        i4 = self.storage.add_inbox_item("quick", "归档条目", "旧信息", "", [])["id"]
        i5 = self.storage.add_inbox_item("quick", "删除条目", "无效", "", [])["id"]

        st, merged = self.api.handle("POST", "/api/inbox/batch", {}, {"ids": [i1, i2], "action": "merge-note"})
        self.assertEqual(st, 200)
        self.assertEqual(merged["count"], 2)
        note = self.storage.get_note(merged["note_uid"])
        self.assertIn("细节 A", note["body"])
        self.assertIn("细节 B", note["body"])
        self.assertEqual(self.storage.get_inbox_item(i1)["state"], "processed")

        st, todos = self.api.handle("POST", "/api/inbox/batch", {}, {"ids": [i3], "action": "todo"})
        self.assertEqual(st, 200)
        self.assertEqual(todos["count"], 1)
        self.assertEqual(self.storage.get_inbox_item(i3)["state"], "processed")

        st, arch = self.api.handle("POST", "/api/inbox/batch", {}, {"ids": [i4], "action": "archive"})
        self.assertEqual(st, 200)
        self.assertEqual(arch["count"], 1)
        self.assertEqual(self.storage.get_inbox_item(i4)["state"], "archived")

        st, deleted = self.api.handle("POST", "/api/inbox/batch", {}, {"ids": [i5], "action": "delete"})
        self.assertEqual(st, 200)
        self.assertEqual(deleted["count"], 1)
        self.assertIsNone(self.storage.get_inbox_item(i5))

        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/inbox/batch", {}, {"ids": [], "action": "archive"})

    def test_report_projects_attaches_github_slug(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            self.storage.add_report_project("daymark", tmpdir)
            with patch.object(git_ops, "github_remotes", return_value={"dkj-duan/daymark"}):
                st, data = self.api.handle("GET", "/api/report/projects", {}, {})
            self.assertEqual(st, 200)
            self.assertEqual(data["projects"][0]["github_slug"], "dkj-duan/daymark")


if __name__ == "__main__":
    unittest.main()
