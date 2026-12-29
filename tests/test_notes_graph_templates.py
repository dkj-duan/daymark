"""笔记模板库 / 知识关联图谱 与 SSH 定时自动巡检 / SFTP 配置快照回滚 单测（零联网）。"""
import os
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import ssh_ops
from vigil.api import Api
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class NotesTemplatesAndGraphTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.tmp, "vigil.db"))
        self.api = Api(self.storage, MagicMock(), MagicMock())

    def tearDown(self):
        self.storage.close()

    def test_templates_builtin_and_custom_crud(self):
        status, data = self.api.handle("GET", "/api/notes/templates", {}, {})
        self.assertEqual(status, 200)
        items = data["items"]
        names = [x["name"] for x in items]
        self.assertIn("排障复盘", names)
        self.assertIn("周会纪要", names)
        self.assertIn("需求评审", names)
        self.assertIn("架构决策 (ADR)", names)

        # 新建自定义模板
        status, created = self.api.handle("POST", "/api/notes/templates", {}, {
            "name": "发布上线清单",
            "category": "发布运维",
            "folder": "上线",
            "tags": "发布,清单",
            "body": "## 发布 {{date}}\n- [ ] 回归测试",
        })
        self.assertEqual(status, 200)
        tid = created["item"]["id"]
        self.assertFalse(created["item"]["builtin"])

        # 更新自定义模板
        status, updated = self.api.handle("PUT", f"/api/notes/templates/{tid}", {}, {
            "name": "发布上线清单 v2",
            "body": "## 发布 v2",
        })
        self.assertEqual(status, 200)
        self.assertEqual(updated["item"]["name"], "发布上线清单 v2")

        # 删除自定义模板
        status, _ = self.api.handle("DELETE", f"/api/notes/templates/{tid}", {}, {})
        self.assertEqual(status, 200)

    def test_knowledge_graph_links_and_projects(self):
        n1 = self.storage.add_note(title="Nginx 排障手册", body="根因与处理步骤", folder="运维", tags="nginx")
        n2 = self.storage.add_note(
            title="线上 502 复盘",
            body=f"详见 [Nginx 排障手册](#/notes/{n1['uid']})",
            folder="排障复盘",
        )
        proj_id = self.storage.add_report_project(name="日迹", path=self.tmp)
        self.storage.set_entity_projects("note", n1["uid"], [proj_id])

        status, graph = self.api.handle("GET", "/api/notes/graph", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(graph["stats"]["note_count"], 2)
        self.assertEqual(graph["stats"]["project_count"], 1)
        self.assertEqual(graph["stats"]["link_edge_count"], 1)
        self.assertEqual(graph["stats"]["project_edge_count"], 1)

        node_ids = {n["id"] for n in graph["nodes"]}
        self.assertIn(n1["uid"], node_ids)
        self.assertIn(n2["uid"], node_ids)
        self.assertIn(f"proj:{proj_id}", node_ids)
        self.assertTrue(any(e["kind"] == "link" and e["source"] == n2["uid"] and e["target"] == n1["uid"] for e in graph["edges"]))
        self.assertTrue(any(e["kind"] == "project" and e["source"] == f"proj:{proj_id}" and e["target"] == n1["uid"] for e in graph["edges"]))


class SshAutoInspectAndSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.tmp, "vigil.db"))
        self.api = Api(self.storage, MagicMock(), MagicMock())
        self.hid = self.storage.add_ssh_host(
            "prod-1", "10.0.0.10", 22, "root", "password", password="pw",
        )

    def tearDown(self):
        self.storage.close()

    def test_evaluate_alerts_and_scheduled_run(self):
        fake_report = {
            "mode": "preset", "preset": "health", "preset_label": "综合体检",
            "structured": True, "total": 1,
            "ok_count": 0, "warn_count": 1, "crit_count": 0, "err_count": 0,
            "elapsed_ms": 120,
            "results": [{
                "host_id": self.hid, "name": "prod-1", "host": "10.0.0.10",
                "ok": True, "level": "warn", "summary": "磁盘预警",
                "metrics": {
                    "max_disk": {"mount": "/", "pct": 88},
                    "mem_pct": 70.0,
                    "docker": {"installed": True, "running": 2, "total": 3, "error": ""},
                    "failed_count": 0,
                    "nginx": "active",
                },
            }],
        }
        alerts = ssh_ops.evaluate_inspect_alerts(fake_report, {"disk_warn_pct": 85, "alert_docker_exited": True})
        self.assertEqual(len(alerts), 1)
        self.assertTrue(any("磁盘" in r for r in alerts[0]["reasons"]))
        self.assertTrue(any("Docker" in r for r in alerts[0]["reasons"]))

        notifier = MagicMock()
        fired = []
        with patch.object(ssh_ops, "run_batch_inspect", return_value=fake_report):
            res = ssh_ops.run_scheduled_inspect(
                self.storage, manager=MagicMock(),
                cfg={"enabled": True, "disk_warn_pct": 85, "alert_docker_exited": True},
                source="scheduled", notifier=notifier,
                fire_event=lambda ev, data: fired.append((ev, data)),
            )
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["alerts"]), 1)
            self.assertEqual(notifier.send_state.call_count, 1)
            self.assertEqual(fired[0][0], "ssh.inspect.alert")

        # 巡检历史已落库可查
        st, hdata = self.api.handle("GET", "/api/ssh/inspect/history", {}, {})
        self.assertEqual(st, 200)
        self.assertEqual(len(hdata["items"]), 1)
        rid = hdata["items"][0]["id"]
        st, detail = self.api.handle("GET", f"/api/ssh/inspect/history/{rid}", {}, {})
        self.assertEqual(st, 200)
        self.assertEqual(detail["item"]["report"]["total"], 1)

    def test_schedule_api_save_and_scheduler_trigger(self):
        st, saved = self.api.handle("POST", "/api/ssh/inspect/schedule", {}, {
            "enabled": True, "mode": "daily", "time": "00:00",
            "disk_warn_pct": 85, "mem_warn_pct": 90,
        })
        self.assertEqual(st, 200)
        self.assertTrue(saved["config"]["enabled"])

        notifier = MagicMock()
        sched = Scheduler(self.storage, notifier, threading.Event())
        with patch.object(ssh_ops, "run_scheduled_inspect", return_value={"ok": True, "alerts": []}) as mock_run:
            sched._check_ssh_auto_inspect()
            self.assertEqual(mock_run.call_count, 1)
            # 当天已跑过不再重复跑
            sched._check_ssh_auto_inspect()
            self.assertEqual(mock_run.call_count, 1)

    def test_sftp_write_snapshot_and_rollback(self):
        remote_store = {"/etc/nginx/nginx.conf": "worker_processes 1;\n"}
        fake_sess = SimpleNamespace(
            id="s1", host_key=f"h{self.hid}", label="root@10.0.0.10",
        )

        class FakeMgr:
            def get(self, sid):
                return fake_sess

            def sftp_read_file(self, sid, path):
                c = remote_store[path]
                return {"content": c, "size": len(c.encode()), "mtime": 100}

            def sftp_write_file(self, sid, path, content, expect_mtime=None, force=False):
                remote_store[path] = content
                return {"size": len(content.encode()), "mtime": 200}

        with patch.object(self.api, "_ssh_manager", return_value=FakeMgr()):
            # 1. 保存修改 → 自动给原版留快照
            st, w = self.api.handle("POST", "/api/ssh/sftp/write", {}, {
                "session_id": "s1",
                "remote_path": "/etc/nginx/nginx.conf",
                "content": "worker_processes 4;\n",
            })
            self.assertEqual(st, 200)
            self.assertIsNotNone(w["snapshot_id"])
            self.assertEqual(len(w["snapshots"]), 1)
            snap_id = w["snapshot_id"]

            # 2. 读取快照内容确认是修改前原版
            st, snap_res = self.api.handle("GET", f"/api/ssh/sftp/snapshots/{snap_id}", {}, {})
            self.assertEqual(st, 200)
            self.assertEqual(snap_res["snapshot"]["content"], "worker_processes 1;\n")

            # 3. 一键回滚 → 远端恢复为原版，且回滚前版本也自动留存为新快照
            st, rb = self.api.handle("POST", f"/api/ssh/sftp/snapshots/{snap_id}/rollback", {}, {
                "session_id": "s1",
            })
            self.assertEqual(st, 200)
            self.assertEqual(remote_store["/etc/nginx/nginx.conf"], "worker_processes 1;\n")
            self.assertEqual(len(rb["snapshots"]), 2)


if __name__ == "__main__":
    unittest.main()
