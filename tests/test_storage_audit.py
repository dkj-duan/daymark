"""存储空间体检/一键瘦身 与 GitHub Star/通知/桌面喜报 单测（零联网）。"""
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import github_workspace_ext as ext
from vigil import storage_audit
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class StorageAuditHealthTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db_path = os.path.join(self.tmp, "vigil.db")
        self.storage = Storage(self.db_path)

    def tearDown(self):
        self.storage.close()

    def _write(self, rel: str, size: int = 1024, age_days: float = 0) -> str:
        path = os.path.join(self.tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(b"x" * size)
        if age_days > 0:
            old_ts = time.time() - age_days * 86400
            os.utime(path, (old_ts, old_ts))
        return path

    def test_audit_health_and_slim_all(self):
        self._write("tmp/cache1.bin", 4096)
        self._write("backups/b1.db", 2048, age_days=20)
        self._write("backups/b2.db", 2048, age_days=10)
        self._write("backups/b3.db", 2048, age_days=1)
        self._write("memory/old.jpg", 3072, age_days=45)
        self._write("memory/fresh.jpg", 1024, age_days=1)
        self._write("clipboard/old.png", 2560, age_days=40)

        audit = storage_audit.audit_data_dir(self.storage)
        health = audit["health"]
        by_key = {x["key"]: x for x in health["items"]}
        self.assertEqual(by_key["tmp"]["files"], 1)
        self.assertEqual(by_key["old_backups"]["files"], 1)
        self.assertEqual(by_key["old_memory"]["files"], 1)
        self.assertEqual(by_key["old_clipboard"]["files"], 1)
        self.assertGreaterEqual(health["safe_reclaimable_bytes"], 4096 + 2048)

        # 一键安全瘦身：清理 tmp + 旧备份（保留最新 2 份）+ vacuum，不碰 memory/clipboard
        with patch.object(storage_audit, "_trash_or_unlink", side_effect=lambda p: (os.unlink(p), True)[1]):
            res = storage_audit.cleanup_storage(self.storage, "slim_all")
            self.assertTrue(res["ok"])
            self.assertEqual(res["removed_files"], 2)
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "tmp/cache1.bin")))
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "backups/b1.db")))
            self.assertTrue(os.path.exists(os.path.join(self.tmp, "backups/b2.db")))
            self.assertTrue(os.path.exists(os.path.join(self.tmp, "backups/b3.db")))
            self.assertTrue(os.path.exists(os.path.join(self.tmp, "memory/old.jpg")))

            # 单独清理过期屏幕记忆与剪贴板图
            r_mem = storage_audit.cleanup_storage(self.storage, "old_memory")
            self.assertEqual(r_mem["removed_files"], 1)
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "memory/old.jpg")))
            self.assertTrue(os.path.exists(os.path.join(self.tmp, "memory/fresh.jpg")))

            r_clip = storage_audit.cleanup_storage(self.storage, "old_clipboard")
            self.assertEqual(r_clip["removed_files"], 1)
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "clipboard/old.png")))


class GithubStarAndNotificationsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.tmp, "vigil.db"))
        self.storage.set_setting("github", {"token": "ghp_testtoken123", "watch_own_repos": True})

    def tearDown(self):
        self.storage.close()

    def test_fetch_recent_stargazers_reversed_order(self):
        payload = json.dumps([
            {"starred_at": "2026-12-24T08:48:30Z", "user": {"login": "alice", "avatar_url": "a.png", "html_url": "https://github.com/alice"}},
            {"starred_at": "2026-12-28T09:49:02Z", "user": {"login": "bob", "avatar_url": "b.png", "html_url": "https://github.com/bob"}},
        ]).encode("utf-8")
        with patch("vigil.github_repos._request_raw", return_value=(payload, 200, {})) as mock_req:
            rows = ext.fetch_recent_stargazers("tok", "dkj-duan/daymark", total_stars=2, limit=30)
            self.assertEqual([r["login"] for r in rows], ["bob", "alice"])
            self.assertEqual(rows[0]["starred_at"], "2026-12-28T09:49:02Z")
            self.assertIn("application/vnd.github.star+json", mock_req.call_args.kwargs.get("accept", ""))

    def test_notifications_and_mark_read(self):
        sample = [{
            "id": "12345",
            "unread": True,
            "reason": "mention",
            "updated_at": "2026-12-28T10:00:00Z",
            "repository": {"full_name": "dkj-duan/daymark", "name": "daymark", "owner": {"login": "dkj-duan"}, "html_url": "https://github.com/dkj-duan/daymark"},
            "subject": {"type": "Issue", "title": "Need feature", "url": "https://api.github.com/repos/dkj-duan/daymark/issues/7"},
        }]
        with patch("vigil.github_repos._request", return_value=(sample, {})):
            res = ext.notifications(self.storage)
            self.assertEqual(res["unread_count"], 1)
            self.assertEqual(res["items"][0]["subject_number"], 7)
            self.assertEqual(res["items"][0]["html_url"], "https://github.com/dkj-duan/daymark/issues/7")

        with patch("vigil.github_repos._request", return_value=({}, {})) as mock_req:
            ext.mark_notification_read(self.storage, "12345")
            self.assertEqual(mock_req.call_args.args[1], "PATCH")
            self.assertEqual(mock_req.call_args.args[2], "/notifications/threads/12345")

    def test_scheduler_star_celebration_and_event(self):
        notifier = MagicMock()
        sched = Scheduler(self.storage, notifier, threading.Event())
        fired = []
        sched.fire_event = lambda ev, data: fired.append((ev, data))

        dash_empty = {"issues": [], "pulls": []}
        repos_v1 = {"items": [{"full_name": "dkj-duan/daymark", "name": "daymark", "stars": 2, "html_url": "https://github.com/dkj-duan/daymark"}]}
        repos_v2 = {"items": [{"full_name": "dkj-duan/daymark", "name": "daymark", "stars": 3, "html_url": "https://github.com/dkj-duan/daymark"}]}
        new_gazers = [{"login": "charlie", "avatar_url": "", "html_url": "https://github.com/charlie", "starred_at": "2026-12-29T01:00:00Z"}]

        # 第一次建立基线，不弹提醒
        with patch.object(ext, "dashboard", return_value=dash_empty), \
             patch("vigil.github_repos.list_repos", return_value=repos_v1):
            sched._github_own_repos_watch()
            self.assertEqual(notifier.send_state.call_count, 0)
            self.assertEqual(fired, [])

        # 第二次 Star +1：弹桌面喜报 + 入收件箱 + 触发 github.star 事件
        with patch.object(ext, "dashboard", return_value=dash_empty), \
             patch("vigil.github_repos.list_repos", return_value=repos_v2), \
             patch.object(ext, "fetch_recent_stargazers", return_value=new_gazers):
            sched._github_own_repos_watch()
            self.assertEqual(notifier.send_state.call_count, 1)
            title_arg = notifier.send_state.call_args.args[0]["name"]
            msg_arg = notifier.send_state.call_args.args[2]
            self.assertIn("Star", title_arg)
            self.assertIn("charlie", msg_arg)
            self.assertEqual(len(fired), 1)
            self.assertEqual(fired[0][0], "github.star")
            self.assertEqual(fired[0][1]["delta"], 1)
            self.assertEqual(fired[0][1]["total_stars"], 3)


if __name__ == "__main__":
    unittest.main()
