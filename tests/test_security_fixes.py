"""A 批安全加固与核心 Bug 修复回归测试。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import auto_sql, secrets, settings_contract, updater, workspace_bundle
from vigil.auto_sql import SqlRejected
from vigil.storage import Storage


class SecurityAndBundleFixesTest(unittest.TestCase):
    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.storage = Storage(self.db_path)

    def tearDown(self):
        self.storage.close()
        for ext in ("", "-wal", "-shm"):
            p = self.db_path + ext
            if os.path.exists(p):
                try:
                    os.unlink(p)
                except OSError:
                    pass

    def test_translate_provider_secrets_encrypted_and_masked(self):
        self.assertIn("ai", secrets.SECRET_DOMAINS)
        for k in ("app_secret", "secret_key", "secret_id"):
            self.assertIn(k, secrets.SECRET_KEYS)

        self.storage.set_setting("ai", {
            "translate": {
                "engine": "youdao",
                "providers": {
                    "youdao": {"app_key": "yd-id", "app_secret": "yd-super-secret"},
                    "tencent": {"secret_id": "tx-id", "secret_key": "tx-secret"},
                    "google": {"api_key": "g-key"},
                },
            }
        })
        # 视图层必须脱敏为 has_*，不暴露明文
        view = settings_contract.ai_view(self.storage.get_setting("ai"))
        yd = view["translate"]["providers"]["youdao"]
        self.assertEqual(yd["app_key"], "yd-id")
        self.assertEqual(yd["app_secret"], "")
        self.assertTrue(yd["has_app_secret"])
        self.assertEqual(view["translate"]["providers"]["tencent"]["secret_id"], "")
        self.assertTrue(view["translate"]["providers"]["tencent"]["has_secret_id"])
        self.assertEqual(view["translate"]["providers"]["google"]["api_key"], "")
        self.assertTrue(view["translate"]["providers"]["google"]["has_api_key"])

        # 内部翻译场景读取真实解密值
        scene = settings_contract.ai_scene_settings(self.storage, "translate")
        self.assertEqual(scene["providers"]["youdao"]["app_secret"], "yd-super-secret")
        self.assertEqual(scene["providers"]["tencent"]["secret_key"], "tx-secret")

    def test_export_bundle_masks_monitor_and_webhook_secrets(self):
        self.storage.add_monitor(
            name="api", mtype="http", target="https://example.com",
            config={
                "headers": {"Authorization": "Bearer top-secret", "Accept": "application/json"},
                "renew_cmd": "acme.sh --renew -d example.com --token xyz",
                "ssl_renew": {"callback_token_enc": "dpapi:v1:abc"},
            },
        )
        self.storage.set_setting("notify", {
            "email": {"password": "p1", "api_key": "k1"},
            "webhooks": [{"name": "feishu", "url": "https://open.feishu.cn/hook/secret", "secret": "s1"}],
        })
        bundle = self.storage.export_bundle()
        mcfg = bundle["monitors"][0]["config"]
        self.assertEqual(mcfg["headers"]["Authorization"], "***")
        self.assertEqual(mcfg["headers"]["Accept"], "application/json")
        self.assertEqual(mcfg["renew_cmd"], "***")
        self.assertEqual(mcfg["ssl_renew"]["callback_token_enc"], "***")
        wh = bundle["settings"]["notify"]["webhooks"][0]
        self.assertEqual(wh["url"], "***")
        self.assertEqual(wh["secret"], "***")

    def test_auto_sql_blocks_new_sensitive_tables_and_sqlite_schema(self):
        tables = auto_sql.list_tables(self.db_path)
        for tbl in ("password_vault", "password_entries", "lan_peers",
                    "monitors", "proxy_sessions", "proxy_rules"):
            self.assertNotIn(tbl, tables)
            with self.assertRaises(SqlRejected, msg=tbl):
                auto_sql.query(self.db_path, f"SELECT * FROM {tbl}")
            with self.assertRaises(SqlRejected, msg=tbl):
                auto_sql.describe_table(self.db_path, tbl)
        for sys_sql in (
            "SELECT * FROM sqlite_schema",
            "SELECT * FROM sqlite_temp_schema",
            "SELECT * FROM sqlite_temp_master",
        ):
            with self.assertRaises(SqlRejected, msg=sys_sql):
                auto_sql.query(self.db_path, sys_sql)

    def test_workspace_bundle_roundtrip_monitors_ssh_and_proxy_rules(self):
        self.storage.add_monitor(
            name="健康检查", mtype="http", target="https://svc.local/health",
            config={"interval": 120}, notify=True, active=True,
        )
        self.storage.add_ssh_host(
            name="prod-web", host="10.0.0.8", port=2222, username="ops",
            auth_type="password", password="secret-password", key_path="",
            key_passphrase="", group_name="生产集群",
        )
        self.storage.add_proxy_rule({
            "name": "mock-a", "rule_type": "mock", "pattern": "*api/a*", "enabled": True,
        })
        self.storage.add_proxy_rule({
            "name": "mock-a", "rule_type": "map_local", "pattern": "*api/a*", "enabled": True,
        })
        bundle = workspace_bundle.export_bundle(self.storage)

        # 导入到全新库，验证不崩溃、SSH group_name 不错位、同类同名不同 rule_type 规则都保留
        fd2, db2_path = tempfile.mkstemp(suffix=".db")
        os.close(fd2)
        st2 = Storage(db2_path)
        try:
            counts = workspace_bundle.import_bundle(st2, bundle)
            self.assertEqual(counts["monitors"], 1)
            self.assertEqual(counts["ssh_hosts"], 1)
            self.assertEqual(counts["proxy_rules"], 2)

            mons = st2.list_monitors()
            self.assertEqual(mons[0]["target"], "https://svc.local/health")
            self.assertEqual(mons[0]["config"].get("interval"), 120)

            hosts = st2.list_ssh_hosts()
            self.assertEqual(hosts[0]["group_name"], "生产集群")
            self.assertEqual(hosts[0]["auth_type"], "password")
            self.assertEqual(hosts[0].get("key_passphrase", ""), "")
        finally:
            st2.close()
            for ext in ("", "-wal", "-shm"):
                if os.path.exists(db2_path + ext):
                    os.unlink(db2_path + ext)

    def test_updater_require_sha256_and_bat_injection_guard(self):
        with self.assertRaises(ValueError):
            updater.download_installer("https://example.com/a.exe", sha256="", require_sha256=True)
        with self.assertRaises(ValueError):
            updater.launch_install('C:\\bad"path\\setup.exe', app_exe=None)

    def test_ai_context_includes_note_body_and_query_recall(self):
        from vigil import ai_context
        self.storage.add_note(
            title="Nginx 证书排查笔记",
            body="遇到 acme.sh 续签失败时，先检查 80 端口反代规则和 webroot 路径。",
            tags="nginx,ssl",
        )
        self.storage.add_note(
            title="杂项草稿",
            body="今天买了咖啡和面包。",
        )
        res = ai_context.build_context(self.storage, ["notes"], query="Nginx")
        self.assertIn("Nginx 证书排查笔记", res["context"])
        self.assertIn("acme.sh 续签失败", res["context"])

    def test_storage_uptime_maps_stats_series_and_txn_cache_rollback(self):
        import datetime as _dt
        mid = self.storage.add_monitor("s1", "http", "https://a.test", {})
        now = int(_dt.datetime.now().timestamp() * 1000)
        self.storage.insert_heartbeat(mid, now - 1000, 1, 20, "ok")
        self.storage.insert_heartbeat(mid, now - 2 * 86_400_000, 0, 0, "down")
        u24, u7, u30 = self.storage.uptime_maps(
            now - 86_400_000, now - 7 * 86_400_000, now - 30 * 86_400_000)
        self.assertEqual(u24[mid], 100.0)
        self.assertEqual(u7[mid], 50.0)
        self.assertEqual(u30[mid], 50.0)

        today = _dt.date.today().isoformat()
        self.storage.add_report_entry(today, "测试记录内容", source="manual", title="测试记录")
        series = self.storage.stats_series(today, today)
        self.assertEqual(len(series), 1)
        self.assertEqual(series[0]["manual"], 1)

        # 事务内写入+读取后回滚，_setting_cache 不能残留脏值
        self.storage.set_setting("app", {"theme": "light"})
        try:
            with self.storage.transaction():
                self.storage.set_setting("app", {"theme": "dirty"})
                self.assertEqual(self.storage.get_setting("app")["theme"], "dirty")
                raise RuntimeError("boom")
        except RuntimeError:
            pass
        self.assertEqual(self.storage.get_setting("app")["theme"], "light")

        # backup_to 独立连接分步备份可正常恢复
        fd_bk, bk_path = tempfile.mkstemp(suffix=".db")
        os.close(fd_bk)
        try:
            self.storage.backup_to(bk_path)
            st_bk = Storage(bk_path)
            try:
                self.assertEqual(st_bk.get_setting("app")["theme"], "light")
            finally:
                st_bk.close()
        finally:
            for ext in ("", "-wal", "-shm"):
                if os.path.exists(bk_path + ext):
                    os.unlink(bk_path + ext)

    def test_ast_guards_no_direct_commit_and_no_silent_except_pass(self):
        import ast
        import pathlib

        root = pathlib.Path(__file__).resolve().parent.parent / "vigil"
        bad_commits = []
        for p in sorted((root / "storage").glob("*.py")):
            if p.name in ("core.py", "index_store.py"):
                continue
            if "self._db.commit()" in p.read_text(encoding="utf-8"):
                bad_commits.append(p.name)
        self.assertEqual(bad_commits, [], f"storage 业务模块禁止直接调用 _db.commit(): {bad_commits}")

        bad_excepts = []
        for p in sorted(root.rglob("*.py")):
            if p.name == "vigil_logging.py":
                continue
            tree = ast.parse(p.read_text(encoding="utf-8"), str(p))
            for n in ast.walk(tree):
                if isinstance(n, ast.ExceptHandler):
                    is_exc = (n.type is None) or (
                        isinstance(n.type, ast.Name) and n.type.id == "Exception"
                    )
                    if is_exc and len(n.body) == 1 and isinstance(n.body[0], ast.Pass):
                        bad_excepts.append(f"{p.relative_to(root)}:{n.lineno}")
        self.assertEqual(bad_excepts, [], f"发现静默 except Exception: pass: {bad_excepts}")

    def test_auto_event_schedule_and_event_payload_injection(self):
        from vigil import auto_engine
        from vigil.api.auto import _valid_schedule

        sched = _valid_schedule({"kind": "event", "event": "monitor.down", "match": "prod", "cooldown_sec": 30})
        self.assertEqual(sched["kind"], "event")
        self.assertEqual(sched["event"], "monitor.down")
        self.assertEqual(sched["match"], "prod")
        self.assertEqual(sched["cooldown_sec"], 30)

        # execute_graph 应把 event_payload 预注入 outputs["event"] 供 transform 读取
        graph = {
            "nodes": [
                {"id": "n1", "type": "transform", "title": "格式化事件",
                 "params": {"mode": "template", "expression": "告警：{{event.json.name}} -> {{event.json.message}}"}},
            ],
            "edges": [],
        }
        res = auto_engine.execute_graph(
            self.storage, graph,
            event_payload={"name": "prod-api", "message": "HTTP 502"},
        )
        self.assertEqual(res["status"], "ok")
        self.assertIn("prod-api", res["output"])
        self.assertIn("HTTP 502", res["output"])

        # 端到端验证 Scheduler.fire_event（覆盖 json.dumps / match 过滤 / 冷却）
        import threading as _threading
        from unittest import mock as _mock
        from vigil.scheduler import Scheduler

        sched = Scheduler(self.storage, _mock.MagicMock(), _threading.Event())
        tid = self.storage.add_auto_task(
            name="收件联动", goal="test",
            schedule={"kind": "event", "event": "inbox.created", "match": "desktop", "cooldown_sec": 60},
            graph=graph, enabled=True,
        )
        with _mock.patch.object(sched, "_submit_auto", return_value=True) as sub:
            self.assertEqual(sched.fire_event("inbox.created", {"title": "无关内容"}), 0)
            self.assertEqual(sched.fire_event("inbox.created", {"title": "拖入 desktop.py"}), 1)
            # 冷却期内不重复触发
            self.assertEqual(sched.fire_event("inbox.created", {"title": "拖入 desktop.py"}), 0)
            self.assertEqual(sub.call_count, 1)
            self.assertEqual(sub.call_args.args[0], tid)

    def test_todos_lww_sync_and_rolling_backups(self):
        from vigil import data_snapshots, sync

        # 设备 A 创建待办并标记完成，设备 B 拉取后应完整同步 done/priority/tags/subtasks
        tid_a = self.storage.add_todo(
            "完成发版检查", notes="核对清单", subtasks='[{"text":"跑单测","done":true}]',
            priority=2, tags="发版,重要", pinned=True,
        )
        self.storage.toggle_todo(tid_a)
        snap = sync.build_snapshot(self.storage, "dev-a", "space-1")

        fd2, db2 = tempfile.mkstemp(suffix=".db")
        os.close(fd2)
        st2 = Storage(db2)
        try:
            sync._merge_v4_extras(st2, snap)
            done_list = st2.todos(view="done", limit=20)
            self.assertEqual(len(done_list), 1)
            self.assertEqual(done_list[0]["title"], "完成发版检查")
            self.assertEqual(done_list[0]["priority"], 2)
            self.assertEqual(done_list[0]["tags"], "发版,重要")
            self.assertTrue(done_list[0]["pinned"])
            self.assertTrue(done_list[0]["done"])
        finally:
            st2.close()
            for ext in ("", "-wal", "-shm"):
                if os.path.exists(db2 + ext):
                    os.unlink(db2 + ext)

        # 滚动手动备份保留最近 2 份
        b1 = data_snapshots.create_manual_backup(self.storage, database_only=True, keep=2)
        b2 = data_snapshots.create_manual_backup(self.storage, database_only=True, keep=2)
        b3 = data_snapshots.create_manual_backup(self.storage, database_only=True, keep=2)
        self.assertNotEqual(b1["id"], b3["id"])
        listed = data_snapshots.list_backups(self.storage)
        self.assertEqual(len(listed), 2)


if __name__ == "__main__":
    unittest.main()
