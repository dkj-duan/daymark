"""全局项目视角单测：5 类实体多对多打标、反向查询、本周工时与扁平项目工作台接口。"""
import datetime as _dt
import os
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api  # noqa: E402
from vigil.api.common import ApiError  # noqa: E402
from vigil.api import project_workspace as pw_api  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.ssh_tools import SshSession  # noqa: E402
from vigil.storage import Storage  # noqa: E402


class _FakePty:
    closed = False

    def close(self):
        self.closed = True


class GlobalProjectWorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.tmp, "vigil.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier)

        self.p1 = self.storage.add_report_project("日迹", os.path.join(self.tmp, "vigil"))
        self.p2 = self.storage.add_report_project("工具箱", os.path.join(self.tmp, "tools"))
        self.todo_id = self.storage.add_todo("完成全局项目视图")
        self.note = self.storage.add_note(title="架构调研笔记", body="项目一等公民方案")
        self.day = _dt.date.today().isoformat()
        self.storage.save_devlog(self.day, "今日开发日志", "完成了项目视角重构")
        self.mon_id = self.storage.add_monitor("日迹官网", "http", "https://example.com", {"group": "线上"})
        self.storage.insert_heartbeat(self.mon_id, int(_dt.datetime.now().timestamp() * 1000), 1, 86.4, "OK")
        self.ssh_id = self.storage.add_ssh_host("Prod-1", "10.0.0.8", 22, "root", "password", password="secret-pw", group_name="生产")

    def tearDown(self):
        self.storage.close()

    def test_entity_links_roundtrip_for_all_five_kinds(self):
        cases = [
            ("todo", self.todo_id),
            ("note", self.note["uid"]),
            ("devlog", self.day),
            ("monitor", self.mon_id),
            ("ssh", self.ssh_id),
        ]
        for kind, ident in cases:
            with self.subTest(kind=kind):
                st, put_res = self.api.handle("PUT", "/api/projects/entity-links", {}, {
                    "kind": kind, "id": ident, "project_ids": [self.p1, self.p2],
                })
                self.assertEqual(st, 200)
                self.assertEqual(set(put_res["project_ids"]), {self.p1, self.p2})

                st, get_res = self.api.handle("GET", "/api/projects/entity-links", {
                    "kind": [kind], "id": [str(ident)],
                }, {})
                self.assertEqual(st, 200)
                self.assertEqual(set(get_res["project_ids"]), {self.p1, self.p2})

                st, mp = self.api.handle("GET", "/api/projects/links-map", {"kind": [kind]}, {})
                self.assertEqual(st, 200)
                self.assertIn(str(ident), mp["map"])
                self.assertEqual(set(mp["map"][str(ident)]), {self.p1, self.p2})

        # 清空单条关联
        st, cleared = self.api.handle("PUT", "/api/projects/entity-links", {}, {
            "kind": "monitor", "id": self.mon_id, "project_ids": [],
        })
        self.assertEqual(st, 200)
        self.assertEqual(cleared["project_ids"], [])

    def test_devlog_pre_tagging_and_validation(self):
        future_day = "2026-12-30"
        st, res = self.api.handle("PUT", "/api/projects/entity-links", {}, {
            "kind": "devlog", "id": future_day, "project_ids": [self.p1],
        })
        self.assertEqual(st, 200)
        self.assertEqual(res["project_ids"], [self.p1])

        with self.assertRaises(ApiError) as ctx:
            self.api.handle("PUT", "/api/projects/entity-links", {}, {
                "kind": "unknown", "id": "1", "project_ids": [self.p1],
            })
        self.assertEqual(ctx.exception.status, 400)

        with self.assertRaises(ApiError) as ctx:
            self.api.handle("PUT", "/api/projects/entity-links", {}, {
                "kind": "todo", "id": self.todo_id, "project_ids": [999999],
            })
        self.assertEqual(ctx.exception.status, 404)

    def test_workspace_overview_includes_all_assets_and_weekly_hours(self):
        # 关联 5 类实体到 p1
        self.storage.link_project_workspace_items(self.p1, "todo", [self.todo_id])
        self.storage.link_project_workspace_items(self.p1, "note", [self.note["uid"]])
        self.storage.link_project_workspace_items(self.p1, "devlog", [self.day])
        self.storage.link_project_workspace_items(self.p1, "monitor", [self.mon_id])
        self.storage.link_project_workspace_items(self.p1, "ssh", [self.ssh_id])

        # 造本周 2 条 Git 提交（间隔 20 分钟 → 同一会话 45 分钟）与一条屏幕活动（7200 秒 = 2 小时）
        now_ms = int(_dt.datetime.now().timestamp() * 1000)
        self.storage.add_report_entry(self.day, "feat: add workspace", source="git",
                                      project_id=self.p1, ref="aaa1111", committed_at=now_ms - 20 * 60 * 1000)
        self.storage.add_report_entry(self.day, "fix: polish layout", source="git",
                                      project_id=self.p1, ref="bbb2222", committed_at=now_ms)
        self.storage.add_activity_events([{
            "day": self.day,
            "start_ts": now_ms - 7200 * 1000,
            "end_ts": now_ms,
            "app": "Code.exe",
            "title": "ProjectWorkspacePage.jsx - vigil - Visual Studio Code",
            "seconds": 7200,
        }])

        # 模拟 ssh_id 有活跃终端会话
        sess = SshSession(client=None, channel=_FakePty(), label="Prod-1")
        sess.host_key = f"h{self.ssh_id}"
        self.api._ssh_manager().sessions[sess.id] = sess

        st, ov = self.api.handle("GET", f"/api/git/projects/{self.p1}/workspace", {"section": ["overview"]}, {})
        self.assertEqual(st, 200)
        self.assertEqual(ov["open_todos"], 1)
        self.assertEqual(ov["notes_count"], 1)
        self.assertEqual(ov["devlogs_count"], 1)
        self.assertEqual(ov["monitors_count"], 1)
        self.assertEqual(ov["ssh_count"], 1)

        # 线上站点带最新心跳状态与延迟
        self.assertEqual(ov["monitors"][0]["last_status"], 1)
        self.assertAlmostEqual(ov["monitors"][0]["last_latency"], 86.4)

        # SSH 服务器带在线标记且绝不泄密码
        self.assertTrue(ov["ssh_hosts"][0]["connected"])
        self.assertNotIn("password", ov["ssh_hosts"][0])

        # 本周投入工时：屏幕活动 2.0h + 2 次提交 + 7 天明细
        wh = ov["weekly_hours"]
        self.assertEqual(wh["week_commits"], 2)
        self.assertGreaterEqual(wh["total_hours"], 2.0)
        self.assertEqual(len(wh["daily"]), 7)
        self.assertIn("屏幕活动", wh["source"])

    def test_workspace_github_section_separates_pulls_and_issues(self):
        fake_pulls = [{"number": 12, "title": "Add SSH inspect", "state": "open", "draft": False,
                       "user": {"login": "dkj"}, "head": {"ref": "dev"}, "html_url": "https://github.com/a/b/pull/12"}]
        fake_issues = [
            {"number": 12, "title": "Add SSH inspect", "pull_request": {"url": "..."}},
            {"number": 15, "title": "Support global project view", "state": "open", "comments": 2,
             "labels": [{"name": "enhancement"}], "user": {"login": "dkj"}, "html_url": "https://github.com/a/b/issues/15"},
        ]

        def fake_get(url, token, timeout=8.0):
            return fake_pulls if "/pulls?" in url else fake_issues

        with patch.object(pw_api, "_project_github_slug", return_value="dkj-duan/daymark"), \
             patch.object(pw_api, "_github_get_json", side_effect=fake_get):
            st, gh = self.api.handle("GET", f"/api/git/projects/{self.p1}/workspace", {"section": ["github"]}, {})
        self.assertEqual(st, 200)
        self.assertTrue(gh["available"])
        self.assertEqual(len(gh["pulls"]), 1)
        self.assertEqual(len(gh["issues"]), 1)
        self.assertEqual(gh["issues"][0]["number"], 15)

    def test_cascade_triggers_clean_links_on_entity_or_project_delete(self):
        self.storage.link_project_workspace_items(self.p1, "monitor", [self.mon_id])
        self.storage.link_project_workspace_items(self.p1, "ssh", [self.ssh_id])
        self.storage.link_project_workspace_items(self.p1, "devlog", [self.day])

        self.storage.delete_monitor(self.mon_id)
        self.assertEqual(self.storage.project_workspace_items(self.p1, "monitor"), [])

        self.storage.delete_ssh_host(self.ssh_id)
        self.assertEqual(self.storage.project_workspace_items(self.p1, "ssh"), [])

        self.storage.delete_report_project(self.p1)
        self.assertEqual(self.storage.entity_projects("devlog", self.day), [])


if __name__ == "__main__":
    unittest.main()
