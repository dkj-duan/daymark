"""Tests for cross-module links: global search expansion, timeline, inbox sources,
password health check, automation presets & write nodes, and app runtime info.
"""
import datetime
import os
import tempfile
import unittest

from vigil import auto_engine, auto_graph, inbox, passwords
from vigil.api import Api
from vigil.storage import Storage


class _DummyScheduler:
    def get_state(self, mid):
        return {"state": "up"}


class _DummyNotifier:
    pass


class CrossLinksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp.name, "vigil.db")
        self.storage = Storage(self.db_path)
        self.api = Api(self.storage, _DummyScheduler(), _DummyNotifier())

    def tearDown(self):
        passwords.lock()
        self.storage.close()
        self.tmp.cleanup()

    def test_global_search_covers_new_domains_without_leaking_secrets(self):
        # Empty query must return all keys
        code, empty = self.api.handle("GET", "/api/search", {}, {})
        self.assertEqual(code, 200)
        for key in ("inbox", "ssh", "countdowns", "proxy_rules", "passwords"):
            self.assertIn(key, empty)

        # Populate new domains
        inbox.capture_external(self.storage, "proxy", "API超时排查", "needle-proxy-body", "https://example.com")
        self.storage.add_ssh_host("prod-needle", "10.0.0.5", 22, "root", "", "", "", "")
        self.storage.add_countdown(title="上线倒计时 needle", day="2027-01-15")
        self.storage.add_proxy_rule({"name": "mock-needle", "kind": "map_local", "pattern": "/api/needle", "enabled": True})

        if passwords.crypto_available():
            passwords.setup(self.storage, "StrongMaster#2026")
            passwords.save_entry(self.storage, {
                "title": "GitHub needle",
                "username": "dev@example.com",
                "password": "TopSecretPassword!99",
                "url": "https://github.com",
                "notes": "private note",
            })

        code, res = self.api.handle("GET", "/api/search", {"q": ["needle"]}, {})
        self.assertEqual(code, 200)
        self.assertTrue(res["inbox"])
        self.assertTrue(res["ssh"])
        self.assertTrue(res["countdowns"])
        self.assertTrue(res["proxy_rules"])
        if passwords.crypto_available():
            self.assertEqual(len(res["passwords"]), 1)
            hit = res["passwords"][0]
            self.assertEqual(hit["title"], "GitHub needle")
            self.assertNotIn("password", hit)
            self.assertNotIn("notes", hit)
            # Locked vault returns no password results
            passwords.lock()
            _, locked_res = self.api.handle("GET", "/api/search", {"q": ["needle"]}, {})
            self.assertEqual(locked_res["passwords"], [])

    def test_inbox_external_sources_and_countdown_conversion(self):
        item = inbox.capture_external(self.storage, "site", "证书续期提醒", "目标到期 2027-02-20", "mon-1")
        self.assertEqual(item["source"], "site")
        res = inbox.convert(self.storage, item["id"], "countdown")
        self.assertEqual(res["target_kind"], "countdown")
        cds = self.storage.list_countdowns()
        self.assertTrue(any(c.get("day") == "2027-02-20" for c in cds))

    def test_timeline_and_runtime(self):
        today = datetime.date.today().isoformat()
        self.storage.add_report_entry(today, "完成跨模块联动", title="联动进度")
        self.storage.add_todo("跟进测试", source="manual")
        code, tl = self.api.handle("GET", "/api/timeline", {"day": [today]}, {})
        self.assertEqual(code, 200)
        self.assertEqual(tl["day"], today)
        self.assertGreaterEqual(len(tl["entries"]), 1)
        self.assertIn("activity", tl)
        self.assertIn("incidents", tl)

        code2, rt = self.api.handle("GET", "/api/app/runtime", {}, {})
        self.assertEqual(code2, 200)
        self.assertTrue(rt["version"])
        self.assertGreater(rt["boot_time"], 0)

    def test_password_health_check(self):
        if not passwords.crypto_available():
            self.skipTest("cryptography not installed")
        passwords.setup(self.storage, "StrongMaster#2026")
        passwords.save_entry(self.storage, {"title": "weak1", "password": "123456"})
        passwords.save_entry(self.storage, {"title": "dupA", "password": "SameValue#2026!"})
        passwords.save_entry(self.storage, {"title": "dupB", "password": "SameValue#2026!"})
        code, health = self.api.handle("GET", "/api/passwords/health", {}, {})
        self.assertEqual(code, 200)
        self.assertEqual(health["total"], 3)
        self.assertEqual(len(health["weak"]), 1)
        self.assertEqual(len(health["reused"]), 1)
        self.assertNotIn("123456", str(health))
        self.assertNotIn("SameValue#2026!", str(health))

    def test_automation_presets_and_write_nodes(self):
        for kind in ("create_todo", "append_note", "write_inbox"):
            self.assertIn(kind, auto_graph.NODE_TYPES)
        src_vals = {
            o["value"] for o in auto_graph.NODE_TYPES["local_fetch"]["fields"][0]["options"]
        }
        for preset in ("todos", "inbox", "monitors", "memory", "trending"):
            self.assertIn(preset, src_vals)

        self.storage.add_todo("待办样本")
        out_todos = auto_engine._exec_local_fetch({"params": {"source": "todos"}}, self.storage, [])
        self.assertIn("待办样本", out_todos)

        out_todo_write = auto_engine._exec_create_todo({"params": {"title": "自动生成待办"}}, ["备注内容"], self.storage)
        self.assertIn("自动生成待办", out_todo_write)

        out_note = auto_engine._exec_append_note({"params": {"title": "自动笔记", "mode": "create"}}, ["第一段"], self.storage)
        self.assertIn("已新建笔记", out_note)

        out_inbox = auto_engine._exec_write_inbox({"params": {"title": "自动收件"}}, ["收件正文"], self.storage)
        self.assertIn("已存入收件箱", out_inbox)

    def test_ai_context_workspace_bundle_and_password_csv(self):
        from vigil import ai_context, cloud, sync, workspace_bundle

        # AI context builder
        self.storage.add_todo("上下文待办")
        ctx = ai_context.build_context(self.storage, ["todos"], budget_chars=2000)
        self.assertIn("上下文待办", ctx["context"])

        # Workspace bundle export/import (no secrets)
        self.storage.add_monitor("测试站", "http", "https://example.com/health", config={"token": "secret123"})
        self.storage.add_proxy_rule({"name": "r1", "kind": "map_local", "pattern": "/x", "enabled": True})
        self.storage.add_ssh_snip("ls", "ls -la")
        bundle = workspace_bundle.export_bundle(self.storage)
        self.assertNotIn("secret123", str(bundle))
        self.assertEqual(bundle["format"], workspace_bundle.BUNDLE_FORMAT)

        # Password CSV import + encrypted export
        if passwords.crypto_available():
            passwords.setup(self.storage, "StrongMaster#2026")
            csv_data = "name,url,username,password,note\nDemo,https://demo.test,alice,GoodPass#2026!,hi\n"
            res = passwords.import_csv(self.storage, csv_data)
            self.assertEqual(res["imported"], 1)
            enc = passwords.export_encrypted(self.storage)
            self.assertEqual(enc["format"], "daymark-vault-encrypted-v1")
            self.assertNotIn("GoodPass#2026!", str(enc))

        # Cloud WebDAV provider registered + cfg_ready validation
        self.assertIn("webdav", cloud.PROVIDERS)
        ok, _ = sync.cfg_ready({"provider": "webdav", "webdav_url": "https://dav.example.com/d",
                                "webdav_user": "u", "webdav_password": "p"})
        self.assertTrue(ok)
        ok2, _ = sync.cfg_ready({"provider": "webdav", "webdav_url": ""})
        self.assertFalse(ok2)

        # Sync v4 snapshot includes optional extras
        snap = sync.build_snapshot(self.storage, "dev-a", "default")
        self.assertEqual(snap["format"], 4)
        self.assertIn("todos", snap)
        self.assertIn("proxy_rules", snap)


if __name__ == "__main__":
    unittest.main()
