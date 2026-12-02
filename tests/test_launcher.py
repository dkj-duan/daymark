"""启动器：应用扫描/评分/安全启动、聚合搜索、执行分发、API 路由契约。"""
import datetime
import os
import pathlib
import re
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

ROUTES_JS = (pathlib.Path(__file__).resolve().parent.parent
             / "frontend" / "src" / "lib" / "routes.js")


def route_page_hashes():
    """页面直达契约的期望集合，从 routes.js 的 hash 字段派生（PAGES + 底部导航）。

    别再手写第二份清单：手写的那份落后了（缺 #/novel / #/auto / #/ssh 等）
    一直没人发现，契约就形同虚设。routes.js 是路由唯一真源——加新页面忘了
    补启动器动作时，这条派生出来的集合会让测试先红。"""
    src = ROUTES_JS.read_text(encoding="utf-8")
    hashes = set(re.findall(r"hash:\s*['\"](#[^'\"]*)['\"]", src))
    assert "#/" in hashes and len(hashes) > 20, \
        f"routes.js 解析出的 hash 异常（解析方式过期？）：{sorted(hashes)}"
    return hashes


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

    def test_scan_apps_pinyin_columns(self):
        if not launcher.pinyin_text.available():
            self.skipTest("未安装 pypinyin，拼音搜索按设计降级")
        root = os.path.join(self._td.name, "menu-py")
        _touch(os.path.join(root, "微信.lnk"))
        _touch(os.path.join(root, "网易云音乐.lnk"))
        apps = {a["name"]: a for a in launcher.scan_apps(roots=[root], force=True)}
        self.assertEqual(apps["微信"]["pinyin"], "weixin")
        self.assertEqual(apps["微信"]["pinyin_initials"], "wx")
        self.assertEqual(apps["网易云音乐"]["pinyin"], "wangyiyunyinyue")

    def test_scan_apps_pinyin_degrades_without_pypinyin(self):
        """缺 pypinyin 只少拼音列，扫描本身照常（主路径不许挂）。"""
        root = os.path.join(self._td.name, "menu-nopy")
        _touch(os.path.join(root, "微信.lnk"))
        with patch.object(launcher.pinyin_text, "pinyin_forms", return_value=("", "")):
            apps = launcher.scan_apps(roots=[root], force=True)
        self.assertEqual([a["name"] for a in apps], ["微信"])
        self.assertEqual(apps[0]["pinyin"], "")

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
        self.assertTrue(all(i["kind"] in ("page", "todo-new", "form", "app-rescan")
                            for i in items))
        self.assertNotIn("act-memory-toggle", [i["id"] for i in items])
        # 尾部固定「重新扫描本机应用」，不占页面直达语义（无 href）
        self.assertEqual(items[-1]["kind"], "app-rescan")
        self.assertFalse(items[-1].get("href"))
        # 页面直达契约：路由表里的每个页面（含设置/关于）都能从启动器到达，
        # 以后加新页面忘了补动作，这条会先红（expected 从 routes.js 派生）
        covered = {i["href"].split("?")[0] for i in items if i.get("href")}
        expected = route_page_hashes()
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
        from vigil.api.home import HomeApiMixin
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
        # 整句没有真命中：自由文本出口就是全部结果，回车＝速记（老习惯不破）
        self.assertEqual(items[0]["kind"], "quick-save")
        self.assertEqual(items[1]["kind"], "todo-add")
        self.assertEqual(items[0]["text"], "修一下登录验证码")
        # 有真命中时让路：命中项在前，速记/待办固定沉底（回车＝打开命中）
        items = launcher.build_results(self.storage, "验证码")
        todo_hits = [i for i in items if i["kind"] == "todo"]
        self.assertEqual(len(todo_hits), 1)
        self.assertIn("验证码", todo_hits[0]["title"])
        self.assertTrue(todo_hits[0]["href"].startswith("#/todo"))
        self.assertEqual([item['kind'] for item in items[-3:]], ['quick-save', 'todo-add', 'inbox-capture'])
        self.assertLess(items.index(todo_hits[0]), len(items) - 3)

    def test_exec_inbox_capture_preserves_explicit_quick_text(self):
        result = launcher.execute(self.storage, {'kind': 'inbox-capture', 'text': '以后再处理'})
        self.assertTrue(result['ok'])
        pending = self.storage.list_inbox_items('pending', '', 20, 0)
        self.assertEqual([entry['title'] for entry in pending['items']], ['以后再处理'])

    def test_exec_quick_save(self):
        r = launcher.execute(self.storage, {"kind": "quick-save",
                                            "text": "上午对齐了启动器交互"})
        self.assertTrue(r["ok"])
        today = datetime.date.today().strftime("%Y-%m-%d")
        self.assertEqual(
            self.storage.count_report_entries(day=today, source="manual"), 1)
        entry = self.storage.report_entries(day=today)[0]
        # 纯内容速记：标题留空、全文进 content（列表标题位由渲染首行兜底）
        self.assertEqual(entry["title"], "")
        self.assertEqual(entry["content"], "上午对齐了启动器交互")
        # 超长也全文保留，不再截断丢数据
        long_text = "长" * 150
        r = launcher.execute(self.storage, {"kind": "quick-save", "text": long_text})
        self.assertTrue(r["ok"])
        self.assertEqual(r["message"], "已记录")
        entry = self.storage.report_entries(day=today, order="desc")[0]
        self.assertEqual(entry["title"], "")
        self.assertEqual(entry["content"], long_text)

    def test_exec_todo_add(self):
        before = len(self.storage.todos("all", limit=100))
        r = launcher.execute(self.storage, {"kind": "todo-add", "text": "买咖啡豆"})
        self.assertTrue(r["ok"])
        self.assertEqual(r["navigate"], "#/todo")
        self.assertIn("提前 2 小时提醒", r["message"])
        after = self.storage.todos("all", limit=100)
        self.assertEqual(len(after), before + 1)
        row = after[-1]
        self.assertEqual(row["title"], "买咖啡豆")
        # 启动器口径（产品要求）：今天 18:00 截止 + 提前 2 小时提醒
        self.assertTrue(row["due_at"])
        self.assertTrue(row["remind_at"])
        self.assertEqual(row["due_at"] - row["remind_at"], 2 * 3600 * 1000)
        self.assertEqual(row["priority"], 1)

    def test_default_todo_due_roll_after_18(self):
        """18:00 前=今天截止；到点后顺延明天；提醒恒为截止前 2 小时。"""
        import datetime as dt
        before = dt.datetime(2026, 10, 13, 10, 0)
        after = dt.datetime(2026, 10, 13, 18, 0)   # 到点即顺延
        due1, remind1 = launcher._default_todo_due(before)
        due2, remind2 = launcher._default_todo_due(after)
        self.assertEqual(due1, int(dt.datetime(2026, 10, 13, 18, 0).timestamp() * 1000))
        self.assertEqual(due2, int(dt.datetime(2026, 10, 14, 18, 0).timestamp() * 1000))
        self.assertEqual(remind1, due1 - 2 * 3600 * 1000)
        self.assertEqual(remind2, due2 - 2 * 3600 * 1000)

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

    def test_exec_todo_new(self):
        """todo-new 是页面直达的一种：曾漏出白名单、点了直接报错，回归锁。"""
        r = launcher.execute(self.storage, {"kind": "todo-new",
                                            "href": "#/todo?new=1",
                                            "title": "新建待办"})
        self.assertEqual(r, {"ok": True, "navigate": "#/todo?new=1"})


class AutoTaskMatchTest(unittest.TestCase):
    """启动器自动化匹配：名称 / 需求 / 节点标题 → 置顶运行入口 → 调度执行。"""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self._td.name, "v.db"))
        launcher.scan_apps(roots=[], force=True)
        self.task_id = self.storage.add_auto_task(
            "每日开发日志",
            goal="汇总当天的 git 提交，生成开发日志",
            graph={"nodes": [{"id": "n1", "type": "ai_generate",
                              "title": "生成日报正文", "params": {}}],
                   "edges": []},
            schedule={"kind": "daily", "time": "09:00"})

    def tearDown(self):
        self.storage.close()
        launcher.scan_apps(roots=[], force=True)
        self._td.cleanup()

    def _auto_items(self, q):
        return [i for i in launcher.build_results(self.storage, q)
                if i["kind"] == "auto-run"]

    def test_matches_name_goal_and_node_title(self):
        for q in ("开发日志", "git 提交", "生成日报"):
            items = self._auto_items(q)
            self.assertEqual(len(items), 1, q)
            self.assertEqual(items[0]["task_id"], self.task_id)
            self.assertIn("运行自动化", items[0]["title"])
            self.assertIn("每天 09:00", items[0]["sub"])
        # 命中项置顶，自由文本出口仍然沉底
        items = launcher.build_results(self.storage, "开发日志")
        self.assertEqual(items[0]["kind"], "auto-run")
        self.assertEqual([item['kind'] for item in items[-3:]], ['quick-save', 'todo-add', 'inbox-capture'])

    def test_single_char_only_matches_name_prefix(self):
        other = self.storage.add_auto_task("截图归档", goal="整理图片")
        self.assertEqual([i["task_id"] for i in self._auto_items("截")], [other])
        # 「图」只在另一个任务的 goal 里，不能把整张列表刷满
        self.assertEqual(self._auto_items("图"), [])

    def test_exec_starts_scheduler_and_blocks_duplicate(self):
        calls = []

        class FakeScheduler:
            def submit_auto_run(self, *args, **kwargs):
                calls.append((args, kwargs))

        item = self._auto_items("开发日志")[0]
        r = launcher.execute(self.storage, item, scheduler=FakeScheduler())
        self.assertTrue(r["ok"])
        self.assertEqual(len(calls), 1)
        task_id, run_id, trigger = calls[0][0]
        self.assertEqual((task_id, trigger), (self.task_id, "launcher"))
        self.assertEqual(r["navigate"], f"#/auto?task={task_id}&run={run_id}")
        self.assertEqual(len(self.storage.list_auto_runs(self.task_id, 5)), 1)
        run = self.storage.list_auto_runs(self.task_id, 5)[0]
        self.assertEqual((run["status"], run["trigger"]), ("running", "launcher"))

        # 同任务还在跑：前端再点必须明确拒绝，不能起第二条
        again = launcher.execute(self.storage, item, scheduler=FakeScheduler())
        self.assertFalse(again["ok"])
        self.assertIn("正在执行中", again["error"])
        self.assertEqual(len(calls), 1)

    def test_launcher_trigger_counts_as_manual(self):
        """停用任务也能被启动器手动跑：触发类型必须进 MANUAL_TRIGGERS。"""
        self.assertIn("launcher", Scheduler.MANUAL_TRIGGERS)


class MruAndInitialsTest(unittest.TestCase):
    """第二梯队：MRU 最近使用 / 查询加权 / 首字母缩写 / 重新扫描。"""

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self._td.name, "v.db"))
        launcher.scan_apps(roots=[], force=True)

    def tearDown(self):
        self.storage.close()
        launcher.scan_apps(roots=[], force=True)
        self._td.cleanup()

    def test_usage_touch_dedupe_and_order(self):
        self.storage.touch_launcher_usage("page", "#/notes", "打开笔记")
        self.storage.touch_launcher_usage("page", "#/ssh", "打开 SSH 终端")
        self.storage.touch_launcher_usage("page", "#/notes", "打开笔记")  # 再用一次
        rows = self.storage.recent_launcher_usage(10)
        self.assertEqual(len(rows), 2)                # 同键覆盖，不越攒越多
        self.assertEqual(rows[0]["key"], "#/notes")   # 最近用的排最前
        self.assertEqual(rows[0]["hits"], 2)

    def test_empty_query_mru_on_top_no_dup(self):
        launcher.execute(self.storage, {"kind": "page", "href": "#/notes",
                                        "title": "打开笔记"})
        items = launcher.build_results(self.storage, "")
        self.assertEqual(items[0]["href"], "#/notes")           # MRU 置顶
        self.assertEqual(len([i for i in items if i.get("href") == "#/notes"]), 1)
        self.assertEqual(items[-1]["kind"], "app-rescan")       # rescan 永远收尾

    def test_quick_save_and_todo_add_not_recorded(self):
        """速记/待办内容一次一义，不进 MRU（否则空查询被一次性动作刷屏）。"""
        launcher.execute(self.storage, {"kind": "quick-save", "text": "记一条"})
        launcher.execute(self.storage, {"kind": "todo-add", "text": "买牛奶"})
        self.assertEqual(self.storage.recent_launcher_usage(10), [])

    def test_query_weighting_recent_page_first(self):
        """7 天内用过的命中项上浮到最前。

        q='图片' 命中 act-images / act-toolbox / act-compare，ACTIONS 表序里
        compare 排最后；最近用过 compare 后它必须第一（未加权时是第三）。
        """
        self.storage.touch_launcher_usage("page", "#/compare", "打开内容对比")
        items = launcher.build_results(self.storage, "图片")
        self.assertGreater(len(items), 3)
        self.assertEqual(items[0]["href"], "#/compare")
        self.assertEqual([item['kind'] for item in items[-3:]], ['quick-save', 'todo-add', 'inbox-capture'])

    def test_initials_helpers(self):
        self.assertEqual(launcher._initials("Visual Studio Code"), "vsc")
        self.assertEqual(launcher._initials("VisualStudioCode"), "vsc")  # 驼峰切分
        self.assertEqual(launcher._initials("NotePad++"), "np")
        self.assertEqual(launcher._initials("微信"), "")                 # 非 ASCII 不造缩写
        # 评分档：前缀 0 > 词首 1 > 子串 2 > 缩写 3；无缩写信息不猜
        self.assertEqual(launcher._score("Visual Studio Code", "vis"), 0)
        self.assertEqual(launcher._score("Visual Studio Code", "vsc", "vsc"), 3)
        self.assertIsNone(launcher._score("Visual Studio Code", "vsc"))

    def test_search_apps_by_initials(self):
        fake = [{"name": "Visual Studio Code", "path": "a.lnk",
                 "initials": launcher._initials("Visual Studio Code")},
                {"name": "Vim", "path": "b.lnk",
                 "initials": launcher._initials("Vim")}]
        with patch.object(launcher, "scan_apps", return_value=fake):
            hits = launcher.search_apps("vsc")
        self.assertEqual([h["name"] for h in hits], ["Visual Studio Code"])
        # 缩写档排在真实词面命中之后
        with patch.object(launcher, "scan_apps", return_value=fake):
            hits = launcher.search_apps("vim")
        self.assertEqual([h["name"] for h in hits][0], "Vim")

    def test_score_pinyin_ranks(self):
        if not launcher.pinyin_text.available():
            self.skipTest("未安装 pypinyin，拼音搜索按设计降级")
        self.assertEqual(launcher._score("微信", "weixin", "", "weixin", "wx"), 4)  # 全拼前缀
        self.assertEqual(launcher._score("网易云音乐", "yinyue", "", "wangyiyunyinyue", "wyyyy"), 5)
        self.assertEqual(launcher._score("微信", "wx", "", "weixin", "wx"), 6)  # 拼音首字母
        # 单字母不参与拼音档（否则一敲 w 满屏中文应用）
        self.assertIsNone(launcher._score("微信", "w", "", "weixin", "wx"))
        # 真实名称命中永远优先于拼音
        self.assertEqual(launcher._score("微信 WeChat", "wechat", "", "weixinwechat", "wxw"), 1)

    def test_search_apps_by_pinyin(self):
        if not launcher.pinyin_text.available():
            self.skipTest("未安装 pypinyin，拼音搜索按设计降级")
        fake = []
        for name in ("微信", "网易云音乐", "NotePad++"):
            py_initials, pinyin = launcher.pinyin_text.pinyin_forms(name)
            fake.append({"name": name, "path": f"{name}.lnk",
                         "initials": launcher._initials(name),
                         "pinyin": pinyin, "pinyin_initials": py_initials})
        with patch.object(launcher, "scan_apps", return_value=fake):
            self.assertEqual([h["name"] for h in launcher.search_apps("weixin")], ["微信"])
            self.assertEqual([h["name"] for h in launcher.search_apps("wx")], ["微信"])
            self.assertEqual([h["name"] for h in launcher.search_apps("wangyiyun")],
                             ["网易云音乐"])
            self.assertEqual([h["name"] for h in launcher.search_apps("note")],
                             ["NotePad++"])

    def test_rescan_action(self):
        items = launcher.build_results(self.storage, "")
        self.assertEqual(items[-1]["kind"], "app-rescan")
        called = {}

        def fake_scan(roots=None, force=False):
            called["force"] = force
            return [{"name": "X", "path": "x.lnk"}, {"name": "Y", "path": "y.lnk"}]

        with patch.object(launcher, "scan_apps", side_effect=fake_scan):
            r = launcher.execute(self.storage, dict(items[-1]))
        self.assertTrue(r["ok"])
        self.assertTrue(called.get("force"))            # 必须绕过 10 分钟缓存
        self.assertIn("2 个应用", r["message"])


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

    def test_exec_auto_run_uses_api_scheduler(self):
        task_id = self.storage.add_auto_task("启动器执行", goal="路由契约")
        with patch.object(self.scheduler, "submit_auto_run") as submit:
            status, data = self.call("POST", "/api/launcher/exec", {
                "item": {"kind": "auto-run", "task_id": task_id}})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertTrue(submit.called)
        self.assertIn(f"#/auto?task={task_id}&run=", data["navigate"])


if __name__ == "__main__":
    unittest.main()
