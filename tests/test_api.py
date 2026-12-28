"""API 层单元测试 + 一条真实的调度集成链路。"""
from datetime import date, timedelta
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_http import Fixture
from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fx = Fixture()
        cls.fx.start()

    @classmethod
    def tearDownClass(cls):
        cls.fx.stop()

    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_closeout_draft_restores_and_only_publish_changes_the_report(self):
        day = date.today().isoformat()
        url = "/api/home/closeout"
        self.storage.save_report("daily", day, "正式日报")
        payload = {"day": day, "md": "编辑中的草稿", "base_md": "正式日报", "draft_revision": None}
        _, result = self.call("PUT", f"{url}/draft", payload)
        revision = result["draft"]["revision"]
        _, retry = self.call("PUT", f"{url}/draft", payload)
        self.assertEqual(retry["draft"]["revision"], revision)
        _, opened = self.call("GET", url, query={"day": [day]})
        self.assertEqual(opened["saved"], "正式日报")
        self.assertEqual(opened["draft"]["content_md"], "编辑中的草稿")

        with self.assertRaises(ApiError) as caught:
            self.call("PUT", f"{url}/draft", {**payload, "md": "另一窗口的草稿"})
        self.assertEqual(caught.exception.status, 409)
        self.storage.save_report("daily", day, "另一窗口已保存")
        with self.assertRaises(ApiError) as caught:
            self.call("PUT", url, {"day": day, "md": "编辑中的草稿", "expected": "正式日报", "draft_revision": revision})
        self.assertEqual(caught.exception.status, 409)
        self.assertEqual(self.storage.get_daily_report_draft(day)["revision"], revision)

        self.call("PUT", url, {"day": day, "md": "编辑中的草稿", "expected": "另一窗口已保存", "draft_revision": revision})
        self.assertEqual(self.storage.get_report("daily", day)["content_md"], "编辑中的草稿")
        self.assertIsNone(self.storage.get_daily_report_draft(day))

    def test_closeout_restores_empty_draft_and_clears_it_when_reverted(self):
        day = date.today().isoformat()
        url = "/api/home/closeout/draft"
        self.storage.save_report("daily", day, "已有日报")
        payload = {"day": day, "base_md": "已有日报", "draft_revision": None}
        _, emptied = self.call("PUT", url, {**payload, "md": ""})
        self.assertEqual(self.storage.get_daily_report_draft(day)["content_md"], "")
        _, reverted = self.call("PUT", url, {**payload, "md": "已有日报", "draft_revision": emptied["draft"]["revision"]})
        self.assertIsNone(reverted["draft"])
        self.assertIsNone(self.storage.get_daily_report_draft(day))

    def test_project_workspace_creates_and_links_todos_and_notes_atomically(self):
        project = self.storage.add_report_project("新建测试", "/project")
        url = f"/api/git/projects/{project}/workspace"
        _, todo = self.call("POST", f"{url}/items", {"kind": "todo", "title": "新待办", "priority": 0, "notes": "备注"})
        _, note = self.call("POST", f"{url}/items", {"kind": "note", "title": "新笔记", "body": "笔记内容"})
        _, workspace = self.call("GET", url)
        self.assertEqual([row["id"] for row in workspace["todos"]], [todo["item"]["id"]])
        self.assertEqual(todo["item"]["priority"], 0)
        self.assertEqual([row["uid"] for row in workspace["notes"]], [note["item"]["uid"]])
        self.assertEqual(self.storage.get_note(note["item"]["uid"])["body"], "笔记内容")

        with mock.patch.object(self.storage, "link_project_workspace_items", side_effect=LookupError("项目不存在")):
            for kind in ("todo", "note"):
                with self.assertRaises(ApiError) as caught:
                    self.call("POST", f"{url}/items", {"kind": kind, "title": "失败回滚"})
                self.assertEqual(caught.exception.status, 404)
        self.assertEqual(self.storage._fetch_all("SELECT id FROM todos WHERE title = ?", ("失败回滚",)), [])
        self.assertEqual(self.storage._fetch_all("SELECT uid FROM notes WHERE title = ?", ("失败回滚",)), [])

    def test_project_workspace_keeps_links_scoped_and_filters_candidates(self):
        first = self.storage.add_report_project("第一个项目", "/project/one")
        second = self.storage.add_report_project("第二个项目", "/project/two")
        todo = self.storage.add_todo("发版准备")
        other = self.storage.add_todo("发布文档")
        note = self.storage.add_note(title="发版笔记")["uid"]
        url = f"/api/git/projects/{first}/workspace"
        for _ in range(2):
            self.call("POST", f"{url}/links", {"kind": "todo", "ids": [todo, todo]})
        self.call("POST", f"{url}/links", {"kind": "note", "ids": [note]})
        self.call("POST", f"/api/git/projects/{second}/workspace/links", {"kind": "todo", "ids": [todo]})

        _, result = self.call("GET", url)
        self.assertEqual([row["id"] for row in result["todos"]], [todo])
        self.assertEqual([row["uid"] for row in result["notes"]], [note])
        self.assertEqual(result["open_todos"], 1)

        _, candidates = self.call("GET", f"{url}/candidates", query={"kind": ["todo"], "q": ["发布"]})
        self.assertEqual([row["id"] for row in candidates["items"]], [other])
        with self.assertRaises(ApiError) as caught:
            self.call("POST", f"{url}/links", {"kind": "todo", "ids": [other, 987654]})
        self.assertEqual(caught.exception.status, 404)
        _, result = self.call("GET", url)
        self.assertEqual([row["id"] for row in result["todos"]], [todo])

        self.call("DELETE", f"{url}/links", {"kind": "todo", "id": todo})
        self.assertTrue(self.storage.get_todo(todo))
        _, other_workspace = self.call("GET", f"/api/git/projects/{second}/workspace")
        self.assertEqual([row["id"] for row in other_workspace["todos"]], [todo])

    def test_project_workspace_paginates_commits_and_respects_note_trash(self):
        project = self.storage.add_report_project("仓库", "/project")
        other = self.storage.add_report_project("无关仓库", "/other")
        day = date.today().isoformat()
        older = self.storage.add_report_entry(day, "旧提交", source="git", project_id=project, committed_at=1)
        newer = self.storage.add_report_entry(day, "新提交", source="git", project_id=project, committed_at=2)
        self.storage.add_report_entry(day, "无关提交", source="git", project_id=other)
        uid = self.storage.add_note(title="关联笔记")["uid"]
        url = f"/api/git/projects/{project}/workspace"
        self.call("POST", f"{url}/links", {"kind": "note", "ids": [uid]})
        first_query = {"section": ["commits"], "size": ["1"]}
        _, first = self.call("GET", url, query=first_query)
        _, second = self.call("GET", url, query={**first_query, "page": ["2"]})
        self.assertEqual([row["id"] for row in first["items"]], [newer])
        self.assertTrue(first["has_more"])
        self.assertEqual([row["id"] for row in second["items"]], [older])
        self.assertFalse(second["has_more"])

        self.storage.delete_note(uid)
        _, trashed = self.call("GET", url)
        self.assertEqual(trashed["notes"], [])
        self.storage.restore_deleted_note(uid)
        _, restored = self.call("GET", url)
        self.assertEqual([row["uid"] for row in restored["notes"]], [uid])
        self.storage.delete_report_project(project)
        self.assertTrue(self.storage.get_note(uid))
        self.assertFalse(self.storage._fetch_all("SELECT * FROM project_note_links"))

    def test_home_closeout_collects_sources_and_checks_draft_conflict(self):
        day = date.today().isoformat()
        note = self.storage.add_report_entry(day, "随手记")
        commit = self.storage.add_report_entry(day, "修复搜索", source="git")
        repeat = self.storage.add_report_entry(day, "例行检查", source="todo")
        todo = self.storage.add_todo("整理素材")
        self.storage.toggle_todo(todo)
        inbox = self.storage.add_inbox_item("quick", "收件", "今天的收件", "", [])
        _, materials = self.call("GET", "/api/home/closeout", query={"day": [day]})
        for key, expected in (("manual", note), ("git", commit), ("repeat_done", repeat),
                              ("done", todo), ("inbox", inbox["id"])):
            self.assertEqual([row["id"] for row in materials[key]], [expected])
        self.assertIsNone(materials["saved"])

        self.call("PUT", "/api/home/closeout", {"day": day, "md": "# 日报", "expected": None})
        with self.assertRaises(ApiError) as caught:
            self.call("PUT", "/api/home/closeout", {"day": day, "md": "旧草稿", "expected": None})
        self.assertEqual(caught.exception.status, 409)
        _, report = self.call("GET", "/api/report/view", query={"kind": ["daily"], "period": [day]})
        self.assertEqual(report["md"], "# 日报")
        # 方案 A：今日收尾保存自动落盘至当日开发日志，且在开发日志页修改后两边保持同一真源
        dev = self.storage.get_devlog(day)
        self.assertIsNotNone(dev)
        self.assertEqual(dev["content"], "# 日报")
        self.call("POST", "/api/devlog", {"day": day, "content": "# 开发日志更新版"})
        _, reopened = self.call("GET", "/api/home/closeout", query={"day": [day]})
        self.assertEqual(reopened["saved"], "# 开发日志更新版")

    def test_home_closeout_defers_only_an_unchanged_pending_todo(self):
        today = date.today()
        start, end = self.storage.todo_day_bounds(today.isoformat())
        due = start + 16 * 3600 * 1000
        tid = self.storage.add_todo("未完成任务", due_at=due)
        url = f"/api/home/closeout/defer/{tid}"
        _, result = self.call("POST", url, {"day": today.isoformat(), "due_at": due})
        _, tomorrow_end = self.storage.todo_day_bounds((today + timedelta(days=1)).isoformat())
        self.assertTrue(end <= result["item"]["due_at"] < tomorrow_end)
        self.assertIsNone(result["item"]["remind_at"])
        with self.assertRaises(ApiError) as caught:
            self.call("POST", url, {"day": today.isoformat(), "due_at": due})
        self.assertEqual(caught.exception.status, 409)

    def test_create_and_list(self):
        status, data = self.call("POST", "/api/monitors", {
            "name": "本机", "type": "http", "target": self.fx.url("/ok"),
            "config": {"interval": 30, "keyword": "hello"},
        })
        self.assertEqual(status, 200)
        m = data["monitor"]
        self.assertEqual(m["config"]["interval"], 30)
        self.assertEqual(m["config"]["keyword"], "hello")
        self.assertTrue(m["config"]["follow_redirects"])  # 默认值补全

        status, data = self.call("GET", "/api/monitors")
        self.assertEqual(len(data["monitors"]), 1)

    def test_normalize_http_scheme(self):
        _, data = self.call("POST", "/api/monitors", {"type": "http", "target": "example.com/x"})
        self.assertEqual(data["monitor"]["target"], "http://example.com/x")

    def test_normalize_errors(self):
        with self.assertRaises(ApiError):
            self.call("POST", "/api/monitors", {"type": "http", "target": ""})
        with self.assertRaises(ApiError):
            self.call("POST", "/api/monitors", {"type": "smtp", "target": "x"})
        with self.assertRaises(ApiError):
            self.call("POST", "/api/monitors", {"type": "tcp", "target": "no-port"})
        with self.assertRaises(ApiError):
            self.call("POST", "/api/monitors", {"type": "http", "target": "http://x/",
                                                "config": {"method": "BREW"}})

    def test_add_entry_with_project_id(self):
        """手动日报条目应能挂到 Git 项目上（project_id 落库）。"""
        pid = self.storage.add_report_project("demo", "F:/somewhere/demo")
        status, data = self.call("POST", "/api/report/entries", {
            "content": "修复登录跳转", "title": "demo", "project_id": pid,
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["entry"]["project_id"], pid)
        self.assertEqual(data["entry"]["project_name"], "demo")

    def test_settings_report_hotkey_defaults_enabled(self):
        """未写入过 report 设置时，接口应返回与后端一致的热键默认（启用）。"""
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["report"].get("hotkey_enabled", True))
        self.assertEqual(data["report"].get("hotkey") or "ctrl+alt+d", "ctrl+alt+d")

    def test_profile_avatar_upload_and_delete(self):
        import base64
        # 1x1 PNG
        png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        b64 = base64.b64encode(png).decode("ascii")
        status, data = self.call("POST", "/api/profile/avatar", {"image": f"data:image/png;base64,{b64}"})
        self.assertEqual(status, 200)
        self.assertTrue(data["profile"].get("avatar"))
        self.assertIn("/api/profile/avatar.png", data["profile"].get("avatar_url", ""))
        _, settings = self.call("GET", "/api/settings")
        self.assertIn("avatar_url", settings["profile"])
        self.assertTrue(settings["profile"]["avatar_url"].startswith("/api/profile/avatar.png"))
        status, data = self.call("DELETE", "/api/profile/avatar")
        self.assertEqual(status, 200)
        self.assertFalse(data["profile"].get("avatar_url"))

    def test_avatar_large_image_converts_webp(self):
        """体积偏大的原图应落盘为 WebP（有 Pillow 时）。"""
        import base64
        import io
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow 不可用")
        # 800x800 随机像素，PNG 基本不可压，确保超过体积阈值
        im = Image.frombytes("RGB", (800, 800), os.urandom(800 * 800 * 3))
        buf = io.BytesIO()
        im.save(buf, format="PNG")
        raw = buf.getvalue()
        self.assertGreater(len(raw), 200 * 1024)
        b64 = base64.b64encode(raw).decode("ascii")
        status, data = self.call("POST", "/api/profile/avatar", {"image": b64})
        self.assertEqual(status, 200)
        self.assertEqual(data.get("format"), "webp")
        self.assertEqual(data["profile"].get("avatar"), "avatar.webp")
        path = self.api.avatar_file_path()
        with open(path, "rb") as f:
            head = f.read(12)
        self.assertEqual(head[:4], b"RIFF")
        self.assertEqual(head[8:12], b"WEBP")
        self.call("DELETE", "/api/profile/avatar")

    def test_update_pause_resume_delete(self):
        _, data = self.call("POST", "/api/monitors", {"type": "tcp", "target": "127.0.0.1:80"})
        mid = data["monitor"]["id"]
        _, data = self.call("PUT", f"/api/monitors/{mid}",
                            {"name": "改名", "type": "tcp", "target": "127.0.0.1:443"})
        self.assertEqual(data["monitor"]["target"], "127.0.0.1:443")
        self.call("POST", f"/api/monitors/{mid}/pause")
        self.assertFalse(self.storage.get_monitor(mid)["active"])
        self.call("POST", f"/api/monitors/{mid}/resume")
        self.assertTrue(self.storage.get_monitor(mid)["active"])
        self.call("DELETE", f"/api/monitors/{mid}")
        self.assertIsNone(self.storage.get_monitor(mid))
        with self.assertRaises(ApiError):
            self.call("DELETE", f"/api/monitors/{mid}")

    def test_dry_check(self):
        status, data = self.call("POST", "/api/test",
                                 {"type": "http", "target": self.fx.url("/ok")})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])

    def test_heartbeats_endpoint(self):
        _, data = self.call("POST", "/api/monitors", {"type": "http", "target": "http://x/"})
        mid = data["monitor"]["id"]
        from vigil.storage import STATUS_UP
        now = int(time.time() * 1000)
        for i in range(5):
            self.storage.insert_heartbeat(mid, now - (5 - i) * 1000, STATUS_UP, 10.0 + i, "")
        _, hb = self.call("GET", f"/api/monitors/{mid}/heartbeats", query={"range": ["1h"]})
        self.assertEqual(hb["range"], "1h")
        self.assertEqual(len(hb["points"]), 5)
        _, beats = self.call("GET", f"/api/monitors/{mid}/beats", query={"limit": ["3"]})
        self.assertEqual(len(beats["beats"]), 3)

    def test_incidents_endpoint(self):
        _, data = self.call("POST", "/api/monitors", {"type": "http", "target": "http://x/"})
        mid = data["monitor"]["id"]
        self.storage.open_incident(mid, 1000, "boom")
        _, data = self.call("GET", "/api/incidents", query={"monitor_id": [str(mid)]})
        self.assertEqual(data["incidents"][0]["monitor_name"], "http://x/")

    def test_overview_shape(self):
        _, data = self.call("GET", "/api/overview")
        self.assertEqual(data["monitors"], [])
        self.assertEqual(data["overall"], "up")

    def test_settings_roundtrip_and_mask(self):
        # 未配置时系统通知默认开启（待办提醒与网站告警共用）
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["notify"].get("toast"))
        self.call("POST", "/api/settings", {"notify": {"toast": True}, "retention_days": 15})
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["notify"]["toast"])
        self.assertEqual(data["retention_days"], 15)
        self.call("POST", "/api/settings", {"notify": {"toast": False}})
        _, data = self.call("GET", "/api/settings")
        self.assertFalse(data["notify"]["toast"])
        # 邮箱密码：设置后读取被掩码，留空不覆盖
        self.call("POST", "/api/settings", {"notify": {"email": {"enabled": True, "password": "s3cret"}}})
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["notify"]["email"]["has_password"])
        self.assertEqual(data["notify"]["email"].get("password", ""), "")
        self.call("POST", "/api/settings", {"notify": {"email": {"password": ""}}})
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["notify"]["email"]["has_password"])  # 留空 = 保留旧密码
        # UI 密码：设置 + 校验 + 清除
        self.call("POST", "/api/settings", {"ui_password": "pw123"})
        self.assertTrue(self.api.verify_password("pw123"))
        self.assertFalse(self.api.verify_password("wrong"))
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["ui_password_set"])
        self.call("POST", "/api/settings", {"ui_password": None})
        self.assertFalse(self.api.verify_password("pw123"))

    def test_notify_test_uses_draft_without_persisting(self):
        """测试通知要能测「还没保存」的渠道开关，且不得把草稿写进设置。"""
        self.call("POST", "/api/settings", {"notify": {"desktop_popup": False, "toast": False}})
        seen = []
        self.notifier.desktop_popup = lambda title, body, link="", event="remind": (
            seen.append((title, event)) or True)
        status, data = self.call("POST", "/api/notify/test", {
            "notify": {"desktop_popup": True, "toast": False, "webhooks": [],
                       "email": {"enabled": False}},
        })
        self.assertEqual(status, 200)
        self.assertEqual(data["results"], [("popup", "ok")])
        self.assertEqual(seen[0][1], "test")
        _, saved = self.call("GET", "/api/settings")
        self.assertFalse(saved["notify"]["desktop_popup"])  # 草稿没落库

    def test_notify_test_merges_saved_email_password(self):
        """草稿没带密码时沿用已存密码；主机/收件人按草稿发。"""
        self.call("POST", "/api/settings", {"notify": {"email": {
            "enabled": False, "host": "smtp.old", "to": "old@x", "password": "s3cret",
        }}})
        captured = {}

        def fake_send(mail, subject, text, html):
            captured.update(mail)
            return "ok"

        self.notifier._smtp_send = fake_send
        status, data = self.call("POST", "/api/notify/test", {"notify": {
            "desktop_popup": False, "toast": False, "webhooks": [],
            "email": {"enabled": True, "host": "smtp.new", "to": "new@x"},
        }})
        self.assertEqual(status, 200)
        self.assertEqual(data["results"], [("email", "ok")])
        self.assertEqual(captured["host"], "smtp.new")
        self.assertEqual(captured["to"], "new@x")
        self.assertEqual(captured["password"], "s3cret")

    def test_notify_test_rejects_non_http_webhook(self):
        with self.assertRaises(ApiError):
            self.call("POST", "/api/notify/test", {
                "notify": {"webhooks": [{"url": "file:///etc/passwd"}]},
            })

    def test_github_token_mask_and_save(self):
        """GitHub 抓取 Token：出口只回 has_token + 保存三态（掩码约定）。"""
        from vigil.settings_contract import github_token
        _, data = self.call("GET", "/api/settings")
        self.assertIn("github", data)
        self.assertFalse(data["github"]["has_token"])
        self.assertNotIn("token", data["github"])       # 明文永不回前端
        # 非空 = 覆盖
        self.call("POST", "/api/settings", {"github": {"token": "ghp_abc123"}})
        _, data = self.call("GET", "/api/settings")
        self.assertTrue(data["github"]["has_token"])
        self.assertNotIn("token", data["github"])
        self.assertEqual((self.storage.get_setting("github", {}) or {}).get("token"),
                         "ghp_abc123")
        self.assertEqual(github_token(self.storage), "ghp_abc123")
        # 不传 token / 空串 = 保持
        self.call("POST", "/api/settings", {"github": {}})
        self.call("POST", "/api/settings", {"github": {"token": ""}})
        self.assertEqual((self.storage.get_setting("github", {}) or {}).get("token"),
                         "ghp_abc123")
        # null = 清除
        self.call("POST", "/api/settings", {"github": {"token": None}})
        _, data = self.call("GET", "/api/settings")
        self.assertFalse(data["github"]["has_token"])
        self.assertEqual(github_token(self.storage), "")

    def test_login(self):
        self.call("POST", "/api/settings", {"ui_password": "abc"})
        with self.assertRaises(ApiError) as cm:
            self.call("POST", "/api/login", {"password": "wrong"})
        self.assertEqual(cm.exception.status, 401)
        status, data = self.call("POST", "/api/login", {"password": "abc"})
        self.assertEqual(status, 200)
        self.assertIn("token", data)

    def test_search_empty_query_shape(self):
        """空查询也要回齐所有分组：前端按固定键渲染，少一个就整块崩。"""
        status, data = self.call("GET", "/api/search", query={"q": [""]})
        self.assertEqual(status, 200)
        for k in ("entries", "projects", "monitors", "ports", "todos",
                  "clips", "devlogs", "notes", "reports", "files"):
            self.assertIn(k, data)
            self.assertIsInstance(data[k], list)

    def test_downsample_keeps_all_up_buckets_up(self):
        """降采样取桶内最坏状态：全 up 的桶不能因为哨兵值被标成"缓慢"。"""
        from vigil.storage import STATUS_UP
        rows = [{"time": 1000 + i * 100, "latency": 10.0, "status": STATUS_UP, "msg": ""}
                for i in range(400)]
        points = self.api._downsample(rows, 300)
        self.assertTrue(points)
        self.assertEqual({p["s"] for p in points}, {STATUS_UP})
        self.assertLess(len(points), len(rows), "400 点应被压到 300 桶")

    def test_invalid_numeric_body_is_400_not_500(self):
        """脏参数该 400：project_id / 子任务 id 之前直接 int() 抛 ValueError → 500。"""
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/report/entries",
                      {"content": "x", "project_id": "abc"})
        self.assertEqual(ctx.exception.status, 400)
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/todos",
                      {"title": "t", "subtasks": [{"id": "abc", "title": "s"}]})
        self.assertEqual(ctx.exception.status, 400)

    def test_unknown_route(self):
        with self.assertRaises(ApiError) as cm:
            self.call("GET", "/api/nothing")
        self.assertEqual(cm.exception.status, 404)

    def test_app_theme_contract(self):
        """主题上报：只认 dark/light；浏览器模式（没有 pywebview）窗口数为 0；
        并且**必须落库到 app.theme**——那是唯一能跨启动留存的那份
        （WebView 的 localStorage 在 InPrivate 下不保留，真实反馈：切了黑夜模式重启就没了）。"""
        status, data = self.call("POST", "/api/app/theme", {"theme": "dark"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["theme"], "dark")
        self.assertEqual(data["windows"], 0)      # 测试环境没有 pywebview 窗口
        _, settings = self.call("GET", "/api/settings")
        self.assertEqual(settings["app"]["theme"], "dark")
        status, data = self.call("POST", "/api/app/theme", {"theme": "light"})
        self.assertEqual(data["theme"], "light")
        _, settings = self.call("GET", "/api/settings")
        self.assertEqual(settings["app"]["theme"], "light")
        with self.assertRaises(ApiError) as cm:
            self.call("POST", "/api/app/theme", {"theme": "chartreuse"})
        self.assertEqual(cm.exception.status, 400)
        with self.assertRaises(ApiError):
            self.call("POST", "/api/app/theme", {})
        # 标题栏颜色：只收 #RRGGBB（会直接进 DWM），非法值被丢掉而不是原样下发
        status, data = self.call("POST", "/api/app/theme", {
            "theme": "dark", "caption": "#181818", "text": "#e8e8e8", "border": "red"})
        self.assertEqual(status, 200)
        self.assertEqual(data["theme"], "dark")
        # 保存设置那条路也要认 theme（设置页用同一份契约）
        self.call("POST", "/api/settings", {"app": {"theme": "dark"}})
        _, settings = self.call("GET", "/api/settings")
        self.assertEqual(settings["app"]["theme"], "dark")
        # 别的 app 字段不能被主题写丢
        self.assertIn("hotkey", settings["app"])


class IntegrationTest(unittest.TestCase):
    """起真实调度线程，验证 添加→自动检查→心跳落库 全链路。"""

    # 只启动监控链路，避免日历联网预热在内存库关闭后仍尝试写入。
    @mock.patch.object(Scheduler, "_calendar_warmup", new=lambda self: None)
    @mock.patch.object(Scheduler, "_start_memory", new=lambda self: None)
    def test_full_loop(self):
        fx = Fixture()
        fx.start()
        storage = Storage(":memory:")
        stop_event = threading.Event()
        scheduler = Scheduler(storage, Notifier(storage), stop_event)
        api = Api(storage, scheduler, Notifier(storage))
        try:
            _, data = api.handle("POST", "/api/monitors", {}, {
                "name": "fixture", "type": "http", "target": fx.url("/ok"),
                "config": {"interval": 5, "retries": 1},
            })
            mid = data["monitor"]["id"]
            scheduler.start()
            deadline = time.time() + 5
            beats = []
            while time.time() < deadline:
                beats = storage.recent_beats(mid, 1)
                if beats:
                    break
                time.sleep(0.1)
            self.assertTrue(beats, "5 秒内应产生至少一次心跳")
            self.assertEqual(scheduler.get_state(mid)["state"], "up")
        finally:
            stop_event.set()
            scheduler.stop()
            storage.close()
            fx.stop()


class AiApiTest(unittest.TestCase):
    """统一 AI 场景端点：场景注册表 + 流式 job 契约（防前后端形状漂移）。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def _with_key(self):
        self.storage.set_setting("report", {"llm": {
            "api_key": "sk-test", "base_url": "https://example.com/v1",
            "model": "test-model"}})

    def _mk_note(self, body="今天天气很好，我去公园散步了一个小时。"):
        _, data = self.call("POST", "/api/notes", {"title": "测试", "body": body})
        return data["note"]["uid"]

    def test_ai_status_tracks_key(self):
        _, data = self.call("GET", "/api/ai/status")
        self.assertFalse(data["has_key"])
        self._with_key()
        _, data = self.call("GET", "/api/ai/status")
        self.assertTrue(data["has_key"])

    def test_ai_chat_validates_scene_and_action(self):
        self._with_key()
        with self.assertRaises(ApiError):
            self.call("POST", "/api/ai/chat", {"scene": "nope", "action": "summarize"})
        uid = self._mk_note()
        with self.assertRaises(ApiError):
            self.call("POST", "/api/ai/chat",
                      {"scene": "notes", "action": "nope", "uid": uid})

    def test_ai_chat_requires_key(self):
        uid = self._mk_note()
        with self.assertRaises(ApiError) as cm:
            self.call("POST", "/api/ai/chat",
                      {"scene": "notes", "action": "summarize", "uid": uid})
        self.assertIn("API Key", str(cm.exception))

    def test_ai_chat_empty_note_blocked_unless_allowed(self):
        self._with_key()
        uid = self._mk_note(body="")
        with self.assertRaises(ApiError):
            self.call("POST", "/api/ai/chat",
                      {"scene": "notes", "action": "summarize", "uid": uid})
        # custom 动作允许空笔记（从零起草）
        with mock.patch("vigil.reports.llm_call_stream", return_value=("草稿", "", None)):
            status, data = self.call("POST", "/api/ai/chat",
                                     {"scene": "notes", "action": "custom",
                                      "uid": uid, "prompt": "写一篇日记"})
        self.assertEqual(status, 200)
        self.assertIn("job_id", data)

    def test_ai_chat_custom_requires_prompt(self):
        self._with_key()
        uid = self._mk_note()
        with self.assertRaises(ApiError):
            self.call("POST", "/api/ai/chat",
                      {"scene": "notes", "action": "custom", "uid": uid})

    def test_ai_chat_stream_contract(self):
        """POST 建 job + 假流式产出 → result 轮询拿全文；上下文由服务端注入。"""
        self._with_key()
        uid = self._mk_note()
        seen = {}

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            seen["messages"] = messages
            seen["cfg"] = cfg
            seen["temperature"] = temperature
            on_delta("这是续写的", "")
            on_delta("这是续写的内容", "")   # on_delta 契约：收累计全文
            return ("这是续写的内容", "", None)

        with mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            status, data = self.call("POST", "/api/ai/chat",
                                     {"scene": "notes", "action": "continue",
                                      "uid": uid})
        self.assertEqual(status, 200)
        job_id = data["job_id"]
        self.assertEqual(data["scope"], f"notes:{uid}")

        deadline = time.time() + 5
        while time.time() < deadline:
            _, r = self.call("GET", "/api/ai/chat/result", query={"job_id": [job_id]})
            if r["done"]:
                break
            time.sleep(0.02)
        self.assertTrue(r["done"])
        self.assertEqual(r["text"], "这是续写的内容")
        self.assertIsNone(r["error"])
        # 服务端注入：system 人设 + 用户消息带笔记正文；配置透传
        self.assertIn("写作助手", seen["messages"][0]["content"])
        self.assertIn("公园散步", seen["messages"][1]["content"])
        self.assertEqual(seen["cfg"]["api_key"], "sk-test")
        self.assertTrue(seen["cfg"]["enabled"])

    def test_ai_chat_selection_beats_full_context(self):
        """带选区的动作优先用选区，不注入全文。"""
        self._with_key()
        uid = self._mk_note()
        seen = {}

        def fake_stream(messages, cfg, **kw):
            seen["user"] = messages[1]["content"]
            return ("OK", "", None)

        with mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            self.call("POST", "/api/ai/chat",
                      {"scene": "notes", "action": "summarize", "uid": uid,
                       "selection": "选中这一句"})
        self.assertIn("选中的文本", seen["user"])
        self.assertIn("选中这一句", seen["user"])
        self.assertNotIn("公园散步", seen["user"])

    def test_ai_chat_restyle_takes_style_word(self):
        """restyle 用 prompt 传风格词，拼进指令；未传时回落默认风格。"""
        self._with_key()
        uid = self._mk_note()
        seen = {}

        def fake_stream(messages, cfg, **kw):
            seen["user"] = messages[1]["content"]
            return ("OK", "", None)

        with mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            self.call("POST", "/api/ai/chat",
                      {"scene": "notes", "action": "restyle", "uid": uid,
                       "selection": "一段文字", "prompt": "更正式、书面化"})
        self.assertIn("更正式、书面化", seen["user"])
        self.assertIn("一段文字", seen["user"])
        with mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            self.call("POST", "/api/ai/chat",
                      {"scene": "notes", "action": "restyle", "uid": uid,
                       "selection": "一段文字"})
        self.assertIn("更正式", seen["user"])

    def test_ai_scene_registers_rewrite_actions(self):
        """改写组动作（polish/shorten/expand/restyle）必须注册且选区优先。"""
        from vigil.api.ai import AI_SCENES
        actions = AI_SCENES["notes"]["actions"]
        for key in ("polish", "shorten", "expand", "restyle"):
            self.assertTrue(actions[key]["uses_selection"], key)

    def test_ai_settings_contract(self):
        """AI 场景设置：默认形状 / 保存钳制 / 未提交场景不动。"""
        _, d = self.call("GET", "/api/settings")
        self.assertEqual(d["ai"]["ssh"]["temperature"], -1)
        self.assertEqual(d["ai"]["notes"]["max_tokens"], 4000)
        self.assertEqual(d["ai"]["notes"]["system_extra"], "")
        self.call("POST", "/api/settings", {"ai": {"ssh": {
            "system_extra": "  生产全是 Ubuntu  ",
            "temperature": 9, "max_tokens": 1}}})
        _, d = self.call("GET", "/api/settings")
        self.assertEqual(d["ai"]["ssh"]["system_extra"], "生产全是 Ubuntu")
        self.assertEqual(d["ai"]["ssh"]["temperature"], 1.5)   # 钳到上限
        self.assertEqual(d["ai"]["ssh"]["max_tokens"], 256)    # 钳到下限
        self.assertEqual(d["ai"]["notes"]["temperature"], -1)  # 未提交的场景保持默认
        # 温度 <0 归一为 -1（跟随内置）
        self.call("POST", "/api/settings", {"ai": {"notes": {"temperature": -5}}})
        _, d = self.call("GET", "/api/settings")
        self.assertEqual(d["ai"]["notes"]["temperature"], -1)

    def test_ai_chat_applies_scene_settings(self):
        """笔记场景设置要真实生效：人设追加 / 温度覆盖 / 输出上限。"""
        self._with_key()
        self.storage.set_setting("ai", {"notes": {
            "system_extra": "要点优先用列表", "temperature": 0.9,
            "max_tokens": 1500}})
        uid = self._mk_note()
        seen = {}

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            seen.update(system=messages[0]["content"],
                        temperature=temperature, max_tokens=max_tokens)
            return ("OK", "", None)

        with mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            self.call("POST", "/api/ai/chat",
                      {"scene": "notes", "action": "summarize", "uid": uid})
        self.assertIn("要点优先用列表", seen["system"])
        self.assertEqual(seen["temperature"], 0.9)
        self.assertEqual(seen["max_tokens"], 1500)

    def test_ssh_ai_applies_scene_settings(self):
        """SSH 场景设置要真实生效；温度 <0 时回落内置 0.4。"""
        self._with_key()
        self.storage.set_setting("ai", {"ssh": {
            "system_extra": "生产全是 Ubuntu", "temperature": -1,
            "max_tokens": 2048}})
        seen = {}

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            seen.update(system=messages[0]["content"],
                        temperature=temperature, max_tokens=max_tokens)
            return ("OK", "", None)

        with mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            self.call("POST", "/api/ssh/ai", {"prompt": "磁盘满了怎么排查"})
        self.assertIn("生产全是 Ubuntu", seen["system"])
        self.assertEqual(seen["temperature"], 0.4)   # -1 → 内置默认
        self.assertEqual(seen["max_tokens"], 2048)

    def test_ai_chat_result_404_for_unknown_job(self):
        with self.assertRaises(ApiError):
            self.call("GET", "/api/ai/chat/result", query={"job_id": ["nope"]})

    def test_ai_jobs_evicts_oldest_not_uuid_smallest(self):
        """保留最近 20 个：按插入顺序淘汰最旧的已完成任务。

        曾按 job_id 字典序淘汰——uuid 最小的「最新」任务（重写/自检链里
        正在轮询的那个）会被误删，前端轮询 404 任务不存在。"""
        mk = lambda done: {"text": "", "reasoning": "", "done": done,
                           "error": None, "lock": threading.Lock()}
        store = self.api._ai_jobs()
        # 20 个旧任务：uuid 全部以 f 开头（字典序排在新任务之后）
        for i in range(20):
            store[f"f{i:031x}"] = mk(done=True)
        # 新插入的进行中任务：uuid 字典序最小（0 开头）——旧逻辑会第一个踢它
        fresh = "0" + "a" * 31
        store[fresh] = mk(done=False)
        jobs = self.api._ai_jobs()          # 触发淘汰（len=21 > 20）
        self.assertEqual(len(jobs), 20)
        self.assertIsNotNone(jobs.get(fresh), "正在轮询的新任务不能被淘汰")
        self.assertIsNone(jobs.get("f0" + "0" * 30), "最旧的已完成任务应被淘汰")


class RouteIndexTest(unittest.TestCase):
    """路由分桶索引（handle 的查找结构）的形状契约。

    分桶的前提是「每条路由的首段都是字面量 ^/api/<seg>」——出现非字面量
    首段（字符类/可选段/交替）会静默落 "*" 兜底桶退回全扫，这里直接红掉，
    让新增者有意识地处理形状或更新本契约。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def test_all_routes_bucketed_no_fallback(self):
        import re as _re
        idx = self.api._route_index
        self.assertNotIn("*", idx, "存在首段非字面量的路由，分桶退化为兜底全扫")
        self.assertEqual(sum(len(v) for v in idx.values()), len(self.api.routes))
        for (_method, seg), entries in idx.items():
            for pattern, _fn in entries:
                pm = _re.match(r"\^/api/([A-Za-z0-9_.-]+)", pattern.pattern)
                self.assertIsNotNone(pm, pattern.pattern)
                self.assertEqual(pm.group(1), seg, pattern.pattern)

    def test_dispatch_same_result_as_linear_scan(self):
        """桶化选择与原线性扫描对同一 (method, path) 选中的 handler 一致。"""
        cases = [
            ("GET", "/api/monitors"), ("POST", "/api/monitors"),
            ("GET", "/api/ssh/output"), ("GET", "/api/ssh/output/multi"),
            ("GET", "/api/images/result"), ("POST", "/api/images/cutout"),
            ("GET", "/api/nope-404"), ("GET", "/api"), ("GET", "/notapi/x"),
        ]
        for method, path in cases:
            with self.subTest(path=path):
                parts = path.split("/", 3)
                key = ((method, parts[2])
                       if len(parts) > 2 and parts[1] == "api" else None)
                bucket_fn = None
                for pattern, fn in self.api._route_index.get(key) or ():
                    if pattern.match(path):
                        bucket_fn = fn
                        break
                else:
                    for pattern, fn in self.api._route_index.get("*", ()):
                        if pattern.match(path):
                            bucket_fn = fn
                            break
                linear_fn = None
                for m, pattern, fn in self.api.routes:
                    if m == method and pattern.match(path):
                        linear_fn = fn
                        break
                self.assertIs(bucket_fn, linear_fn, path)


if __name__ == "__main__":
    unittest.main()
