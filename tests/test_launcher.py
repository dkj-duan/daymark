"""启动器：应用扫描/评分/安全启动、聚合搜索、执行分发、API 路由契约。"""
import datetime
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import launcher
from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage, now_ms


def _touch(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"x")


class ScanTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        launcher.scan_apps(roots=[], force=True)   # 清缓存

    def tearDown(self):
        launcher.scan_apps(roots=[], force=True)
        self._td.cleanup()

    def test_scan_dedupe_and_name_clean(self):
        root = os.path.join(self._td.name, "menu")
        _touch(os.path.join(root, "WeChat - 快捷方式.lnk"))
        _touch(os.path.join(root, "sub", "Chrome.lnk"))
        _touch(os.path.join(root, "Chrome (重复).lnk"))
        _touch(os.path.join(root, "readme.txt"))          # 非 lnk 不收
        _touch(os.path.join(root, "sub", "老版本", "Chrome.lnk"))  # 同名去重留先扫到的
        apps = launcher.scan_apps(roots=[root], force=True)
        names = [a["name"] for a in apps]
        self.assertIn("WeChat", names)                     # 「- 快捷方式」后缀剥掉
        self.assertEqual(names.count("Chrome"), 1)         # 同名去重
        self.assertNotIn("readme", " ".join(names).lower())

    def test_score(self):
        self.assertEqual(launcher._score("Google Chrome", "goo"), 0)      # 前缀
        self.assertEqual(launcher._score("Google Chrome", "chrome"), 1)   # 词首
        self.assertEqual(launcher._score("Google Chrome", "hro"), 2)      # 子串
        self.assertIsNone(launcher._score("Google Chrome", "edge"))

    def test_search_apps_prefix_first(self):
        fake = [{"name": "MyNotes", "path": "a.lnk"},
                {"name": "NotePad++", "path": "b.lnk"}]
        with patch.object(launcher, "scan_apps", return_value=fake):
            hits = launcher.search_apps("note")
        self.assertEqual([h["name"] for h in hits][0], "NotePad++")

    def test_safe_open_guards(self):
        # 不存在
        r = launcher.safe_open_app(os.path.join(self._td.name, "nope.lnk"))
        self.assertFalse(r["ok"])
        # 扩展名限制
        r = launcher.safe_open_app(__file__.replace(".py", ".py"))
        self.assertFalse(r["ok"])
        # 存在但在扫描根之外（root 目录本身不算）
        outside = os.path.join(self._td.name, "evil.exe")
        _touch(outside)
        with patch.object(launcher.os.path, "isfile", return_value=True):
            r = launcher.safe_open_app(outside)
        self.assertFalse(r["ok"])
        self.assertIn("范围", r["error"])
        # 扫描根之内 → 放行到 os.startfile（打桩防真启动；根也打桩成临时目录）
        root = os.path.join(self._td.name, "menu3")
        target = os.path.join(root, "App.lnk")
        _touch(target)
        started = []
        with patch.object(launcher, "app_roots", return_value=[root]), \
                patch.object(launcher.subprocess, "Popen",
                             side_effect=lambda cmd, **kw: started.append((cmd, kw))):
            r = launcher.safe_open_app(target)
        self.assertTrue(r["ok"])
        self.assertEqual(len(started), 1)
        cmd, kw = started[0]
        # 脱钩启动：DETACHED + 新进程组 + BREAKAWAY（日迹退出不连带关闭）
        flags = kw.get("creationflags", 0)
        self.assertTrue(flags & subprocess.DETACHED_PROCESS)
        self.assertTrue(flags & subprocess.CREATE_NEW_PROCESS_GROUP)
        self.assertTrue(flags & subprocess.CREATE_BREAKAWAY_FROM_JOB)


class ResultsAndExecTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self._td.name, "v.db"))
        launcher.scan_apps(roots=[], force=True)   # 应用分组为空，专注内容断言

    def tearDown(self):
        self.storage.close()
        launcher.scan_apps(roots=[], force=True)
        self._td.cleanup()

    def test_empty_query_actions_only(self):
        items = launcher.build_results(self.storage, "")
        self.assertTrue(items)
        self.assertTrue(all(i["kind"] == "page" or i["kind"] in ("todo-new", "form")
                            for i in items))
        self.assertNotIn("act-memory-toggle", [i["id"] for i in items])
        # 页面直达契约：路由表里的每个页面（含设置/关于）都能从启动器到达，
        # 以后加新页面忘了补动作，这条会先红
        covered = {i["href"].split("?")[0] for i in items if i.get("href")}
        expected = {"#/", "#/records", "#/notes", "#/todo", "#/clipboard", "#/memory",
                    "#/toolbox", "#/git", "#/sites", "#/images", "#/videos", "#/compare",
                    "#/ports", "#/upload", "#/screenshot", "#/record", "#/settings", "#/about"}
        self.assertEqual(expected - covered, set(),
                         f"启动器缺页面直达：{expected - covered}")

    def test_monitors_and_ports_search(self):
        self.storage.add_monitor(name="生产网关", mtype="http",
                                 target="https://gw.example.com", config={})
        items = launcher.build_results(self.storage, "网关")
        mon = [i for i in items if i["kind"] == "monitor"]
        self.assertEqual(len(mon), 1)
        self.assertEqual(mon[0]["href"], "#/m/1")
        # 端口源：打桩 netstat 缓存，避免测试跑真扫描
        fake = [{"port": 8686, "addr": "0.0.0.0", "pid": 4242,
                 "process": "python.exe", "name": "python"}]
        from vigil.api_home import HomeApiMixin
        with patch.object(HomeApiMixin, "_search_ports", staticmethod(lambda q: fake)):
            items = launcher.build_results(self.storage, "8686")
        ports = [i for i in items if i["kind"] == "port"]
        self.assertEqual(len(ports), 1)
        self.assertIn("8686", ports[0]["title"])
        self.assertTrue(ports[0]["href"].startswith("#/ports?q=8686"))
        r = launcher.execute(self.storage, ports[0])
        self.assertEqual(r, {"ok": True, "navigate": ports[0]["href"]})

    def test_free_text_and_content(self):
        self.storage.add_todo("修复登录页的验证码 bug", source="manual")
        items = launcher.build_results(self.storage, "修一下登录验证码")
        # 自由文本动作永远在最前（整句不命中内容也照样能一键入库/建待办）
        self.assertEqual(items[0]["kind"], "quick-save")
        self.assertEqual(items[1]["kind"], "todo-add")
        self.assertEqual(items[0]["text"], "修一下登录验证码")
        # 关键词命中待办内容
        items = launcher.build_results(self.storage, "验证码")
        todo_hits = [i for i in items if i["kind"] == "todo"]
        self.assertEqual(len(todo_hits), 1)
        self.assertIn("验证码", todo_hits[0]["title"])
        self.assertTrue(todo_hits[0]["href"].startswith("#/todo"))

    def test_exec_quick_save(self):
        r = launcher.execute(self.storage, {"kind": "quick-save",
                                            "text": "上午对齐了启动器交互"})
        self.assertTrue(r["ok"])
        today = datetime.date.today().strftime("%Y-%m-%d")
        self.assertEqual(
            self.storage.count_report_entries(day=today, source="manual"), 1)
        entry = self.storage.report_entries(day=today)[0]
        # 一句话速记进标题、不进正文（列表直接可见）
        self.assertEqual(entry["title"], "上午对齐了启动器交互")
        self.assertEqual(entry["content"], "")
        # 超长截断到 100 字并有提示
        long_text = "长" * 150
        r = launcher.execute(self.storage, {"kind": "quick-save", "text": long_text})
        self.assertTrue(r["ok"])
        self.assertIn("截断", r["message"])
        entry = self.storage.report_entries(day=today, order="desc")[0]
        self.assertEqual(len(entry["title"]), 100)

    def test_exec_todo_add(self):
        before = len(self.storage.todos("all", limit=100))
        r = launcher.execute(self.storage, {"kind": "todo-add", "text": "买咖啡豆"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["navigate"], "#/todo")
        after = self.storage.todos("all", limit=100)
        self.assertEqual(len(after), before + 1)
        self.assertEqual(after[-1]["title"], "买咖啡豆")
        self.assertTrue(after[-1]["due_at"])   # 默认截止今天/明天 18:00

    def test_exec_memory_toggle(self):
        r1 = launcher.execute(self.storage, {"kind": "memory-toggle"})
        self.assertTrue(r1["ok"])
        self.assertTrue(self.storage.get_setting("memory", {})["paused"])
        r2 = launcher.execute(self.storage, {"kind": "memory-toggle"})
        self.assertFalse(self.storage.get_setting("memory", {})["paused"])

    def test_exec_page_navigation_guard(self):
        r = launcher.execute(self.storage, {"kind": "page", "href": "#/todo"})
        self.assertEqual(r, {"ok": True, "navigate": "#/todo"})
        r = launcher.execute(self.storage, {"kind": "page", "href": "https://evil"})
        self.assertFalse(r["ok"])
        r = launcher.execute(self.storage, {"kind": "nope"})
        self.assertFalse(r["ok"])


class LauncherApiTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self._td.name, "v.db"))
        self.scheduler = Scheduler(self.storage, Notifier(self.storage), threading.Event())
        self.api = Api(self.storage, self.scheduler, Notifier(self.storage), self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        self._td.cleanup()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_routes_contract(self):
        launcher.scan_apps(roots=[], force=True)
        status, data = self.call("GET", "/api/launcher/search", query={"q": ["记一条"]})
        self.assertEqual(status, 200)
        kinds = [i["kind"] for i in data["items"]]
        self.assertIn("quick-save", kinds)
        status, data = self.call("GET", "/api/launcher/search", query={"q": [""]})
        self.assertEqual(status, 200)
        self.assertTrue(data["items"])

        status, data = self.call("POST", "/api/launcher/exec", {
            "item": {"kind": "quick-save", "text": "路由契约测试"}})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        with self.assertRaises(ApiError):
            self.call("POST", "/api/launcher/exec", {"item": 42})


if __name__ == "__main__":
    unittest.main()
