"""前端入口注册的文本契约（手写清单是漂移高发区）。

这些断言只读源码文本，不跑行为：它们是「加页面 / 加工具时必须同步」的清单，
没有可执行的 JS 单测（前端没有测试运行器），所以用文本锁住。
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class RouteSkeletonContractTest(unittest.TestCase):
    def test_git_menu_and_page_share_repository_skeleton(self):
        route = read("frontend", "src", "components", "RoutePlaceholder.jsx")
        git = read("frontend", "src", "pages", "GitPage.jsx")
        shared = read("frontend", "src", "features", "git", "GitSkeleton.jsx")
        self.assertIn("features/git/GitSkeleton.jsx", route)
        self.assertIn("features/git/GitSkeleton.jsx", git)
        self.assertIn("<GitPageSkeleton />", route)
        self.assertIn("<GitPageSkeleton />", git)
        for block in ('className="gt-rail"', 'className="gt-heat-grid"', 'className="gt-toolbar-stack"', '<CommitListSkeleton />'):
            self.assertIn(block, shared)

    def test_every_route_has_full_page_skeleton_branch(self):
        routes = read("frontend", "src", "lib", "routes.js")
        pages_block = routes.split("export const PAGES = {", 1)[1].split("};", 1)[0]
        keys = re.findall(r"^  (\w+): \{ hash:", pages_block, flags=re.M)
        self.assertGreaterEqual(len(keys), 38)
        # home / notes 在 App.jsx 直接用 HomeSkeleton / NotesSkeleton 占位，其余全部由 RoutePlaceholder 分支覆盖。
        route = read("frontend", "src", "components", "RoutePlaceholder.jsx")
        app = read("frontend", "src", "App.jsx")
        for key in keys:
            if key in ("home", "notes"):
                continue
            self.assertIn(f"case '{key}':", route, f"缺少页面骨架分支: {key}")
        self.assertIn("page === 'notes' ? <NotesSkeleton />", app)
        self.assertIn("<HomeSkeleton />", app)
        for key in ("monitor", "settings", "about"):
            self.assertIn(f"case '{key}':", route)

        for mod in ("dailySkeletons", "mediaToolSkeletons", "netDataSkeletons", "miscSkeletons"):
            self.assertIn(f"route-skeletons/{mod}.jsx", route)
        self.assertIn("../styles/route-skeletons.css", route)
        for css in (
            "record-workspace.css", "inbox.css", "media-tasks.css", "sites.css",
            "proxy.css", "files.css", "pdfs.css", "passwords.css", "countdown.css",
            "toolbox.css", "ssh-workspace.css", "route-skeletons.css",
        ):
            self.assertIn(f"import '../styles/{css}'", route)
        self.assertIn("import '../features/ports/monitor.css'", route)

        css = read("frontend", "src", "styles", "route-skeletons.css")
        self.assertIn("animation: none !important", css)

        skel_all = "\n".join(
            read("frontend", "src", "components", "route-skeletons", name)
            for name in ("dailySkeletons.jsx", "mediaToolSkeletons.jsx", "netDataSkeletons.jsx", "miscSkeletons.jsx")
        )
        for pref in ("vigil_proxy_layout", "daymark_tb_view_v1", "vigil_decision_tab", "vigil_ssh_layout"):
            self.assertIn(pref, skel_all)
        self.assertIn('className="rw-row inbox-row"', skel_all)
        self.assertIn('className="fm-home-grid"', skel_all)

    def test_first_load_skeleton_and_cached_revisit_tb_fadeup(self):
        hook = read("frontend", "src", "hooks", "usePageHandoff.js")
        app = read("frontend", "src", "App.jsx")
        css = read("frontend", "src", "styles", "base.css")
        self.assertIn("MIN_SKELETON_VISIBLE = 220", hook)
        self.assertNotIn("GRACE_MS", hook)
        self.assertIn("!seenPagesRef.current.has(pageKey(next))", app)
        self.assertIn("seenPagesRef.current.add(pageKey(route))", app)
        self.assertIn("${pending ? ' page-pending' : ' page-tb-reveal'}", app)
        self.assertIn("animation: tbFadeUp var(--dur) var(--ease-out) both;", css)
        self.assertNotIn("page-underlay", app)

    def test_home_skeleton_uses_real_card_shell_classes(self):
        skel = read("frontend", "src", "features", "home", "HomeSkeleton.jsx")
        css = read("frontend", "src", "styles", "home.css")
        for cls in ("hm-panel hm-todo hm-skl-card", "hm-panel hm-inbox hm-skl-card", "hm-panel hm-feed hm-skl-card",
                    "hm-panel hm-pulse hm-skl-card", "hm-panel hm-track hm-skl-card", "hm-panel hm-timescale hm-skl-card"):
            self.assertIn(cls, skel)
        self.assertNotIn("hm-skel-blk", skel)
        self.assertIn(".hm-skl .hm-track.hm-skl-card { height: 137px; }".replace(".hm-skl ", ".hm-skel "), css)
        self.assertIn(".hm-skel .hm-pulse.hm-skl-card { height: 247px; }", css)
        self.assertIn(".hm-skl-bar", css)

    def test_home_revisit_uses_memory_snapshot_without_internal_skeleton(self):
        home = read("frontend", "src", "pages", "HomePage.jsx")
        self.assertIn("let homeMemoryCache = null;", home)
        self.assertIn("function readHomeCache()", home)
        self.assertIn("const [home, setHome] = useState(() => initCache?.home ?? null);", home)
        self.assertIn("loadFeed(selectedDay, { silent });", home)
        self.assertIn("homeMemoryCache = {", home)

    def test_project_view_switches_project_without_outer_remount(self):
        app = read("frontend", "src", "App.jsx")
        req_js = read("frontend", "src", "features", "git", "projectWorkspace.js")
        self.assertIn("if (route.page === 'git' && route.projectView) return 'git-project';", app)
        self.assertNotIn("git-project-${route.projectId}", app)
        self.assertIn("requestCache", req_js)
        self.assertIn("readCachedRequest(url, revision)", req_js)

    def test_route_loading_shell_matches_page_tool_class(self):
        app = read("frontend", "src", "App.jsx")
        self.assertIn("TOOLBOX_TOOLS.includes(page) ? ' page-tool' : ''}", app)


class ToolboxRegistryTest(unittest.TestCase):
    def setUp(self):
        self.routes = read("frontend", "src", "lib", "routes.js")
        self.toolbox = read("frontend", "src", "pages", "ToolboxPage.jsx")
        self.palette = read("frontend", "src", "components", "CommandPalette.jsx")

    def test_toolbox_has_single_source(self):
        self.assertIn("export const TOOLBOX_GROUPS = [", self.routes)
        self.assertIn("export const TOOLBOX_TOOLS = TOOLBOX_GROUPS.flatMap", self.routes)
        self.assertIn("TOOLBOX_GROUPS", self.toolbox)
        self.assertIn("PAGES[t.key]", self.toolbox)
        self.assertNotIn("const GROUPS = [", self.toolbox)

    def test_every_toolbox_tool_has_palette_entry(self):
        block = self.routes.split("export const TOOLBOX_GROUPS = [", 1)[1]
        block = block.split("export const TOOLBOX_TOOLS", 1)[0]
        keys = re.findall(r"key: '([a-z0-9-]+)'", block)
        self.assertGreaterEqual(len(keys), 20)
        for key in keys:
            self.assertIn(f"id: 'go-{key}'", self.palette, key)
            self.assertIn(f"key: '{key}'", self.routes, key)


class ChangelogRegistryTest(unittest.TestCase):
    """更新日志：页面/入口/数据单源 + 首条版本号与 __version__ 同步。

    发版改了版本号却忘写日志时，这条会先红——更新日志是用户能看到的发布面，
    不能靠"下次想起来再补"。"""

    def test_page_and_entries_registered(self):
        routes = read("frontend", "src", "lib", "routes.js")
        self.assertIn("changelog: { hash: '#/changelog'", routes)
        self.assertIn("page: 'changelog'", routes)
        app = read("frontend", "src", "App.jsx")
        self.assertIn("const ChangelogPage = lazy", app)
        self.assertIn("page === 'changelog'", app)
        topbar = read("frontend", "src", "components", "TopBar.jsx")
        self.assertIn("go('#/changelog')", topbar)
        self.assertIn("vigil_changelog_seen", topbar)
        palette = read("frontend", "src", "components", "CommandPalette.jsx")
        self.assertIn("href: '#/changelog'", palette)
        launcher = read("vigil", "launcher.py")
        self.assertIn('"act-changelog"', launcher)
        about = read("frontend", "src", "pages", "AboutPage.jsx")
        self.assertIn('href="#/changelog"', about)
        self.assertIn("更新日志", about)

    def test_latest_entry_matches_app_version(self):
        init = read("vigil", "__init__.py")
        app_version = re.search(r'__version__\s*=\s*"([^"]+)"', init).group(1)
        releases = read("frontend", "src", "features", "changelog", "releases.js")
        versions = re.findall(r"version:\s*'([0-9]+\.[0-9]+\.[0-9]+(?:-(?:alpha|beta|rc)\.[0-9]+)?)'", releases)
        self.assertGreaterEqual(len(versions), 30, "更新日志应覆盖全部版本")
        self.assertEqual(versions[0], app_version, "更新日志首条必须等于当前版本号")
        self.assertEqual(versions[-1], "1.0.0", "最早要追到项目起点")
        stage_rank = {"alpha": 1, "beta": 2, "rc": 3}

        def key(v):
            core, sep, pre = v.partition("-")
            base = tuple(int(x) for x in core.split("."))
            if not sep or not pre:
                return (*base, 1, 0, 0)
            st, _, num = pre.partition(".")
            return (*base, 0, stage_rank.get(st, 0), int(num or 0))

        self.assertEqual(versions, sorted(versions, key=key, reverse=True), "版本必须倒序")
        kinds = set(re.findall(r"kind:\s*'([a-z]+)'", releases))
        self.assertEqual(kinds - {"new", "improve", "fix"}, set())
        page = read("frontend", "src", "pages", "ChangelogPage.jsx")
        self.assertIn("from '../features/changelog/releases.js'", page)
        self.assertNotIn("version: '1.0.0'", page, "页面不许再抄一份版本清单")


class ReportsMenuRegistryTest(unittest.TestCase):
    """报告是独立菜单：记录只留日报/开发日志，旧链接必须有出口。"""

    def test_menu_page_and_legacy_links(self):
        routes = read("frontend", "src", "lib", "routes.js")
        self.assertIn("reports: {", routes)
        self.assertIn("FundProjectionScreenOutlined", routes)
        self.assertIn("'records', 'reports'", routes)
        self.assertIn("page: 'reports'", routes)
        self.assertIn("h.startsWith('#/generate')", routes)
        self.assertIn("sp.get('tab') === 'weekly'", routes)
        app = read("frontend", "src", "App.jsx")
        self.assertIn("const ReportsPage = lazy", app)
        self.assertIn("page === 'reports'", app)
        page = read("frontend", "src", "pages", "ReportsPage.jsx")
        self.assertIn("<ReportLibrary", page)
        self.assertIn("<ReportWorkbench", page)
        self.assertIn("#/reports?", page)
        records = read("frontend", "src", "pages", "RecordsPage.jsx")
        self.assertNotIn("GeneratePage", records)
        self.assertNotIn("value: 'weekly'", records)
        self.assertFalse(os.path.exists(os.path.join(
            ROOT, "frontend", "src", "pages", "GeneratePage.jsx")),
            "旧 GeneratePage 已由报告页工作台取代")

    def test_entries_and_settings_are_wired(self):
        palette = read("frontend", "src", "components", "CommandPalette.jsx")
        self.assertIn("href: '#/reports'", palette)
        self.assertIn("#/reports?refine=1", palette)
        launcher = read("vigil", "launcher.py")
        self.assertIn('"act-reports"', launcher)
        self.assertIn('"sub": "日报 / 开发日志"', launcher)
        settings = read("frontend", "src", "pages", "SettingsPage.jsx")
        for token in ("weekly_enabled:", "monthly_time:", "monthly_template:",
                      "quarterly_time:", "annual_template:"):
            self.assertIn(token, settings, token)
        meta = read("frontend", "src", "pages", "settings", "settingsMeta.js")
        for token in ("key: 'devlog'", "key: 'reports'", "'report-ai': 'reports'"):
            self.assertIn(token, meta, token)
        panel = read("frontend", "src", "pages", "settings", "panels",
                     "ReportsPanel.jsx")
        for token in ("周期报告", "月报", "季报", "年报"):
            self.assertIn(token, panel, token)
        workbench = read("frontend", "src", "features", "reports",
                         "ReportWorkbench.jsx")
        self.assertIn("AiModelControl", workbench)
        self.assertIn('scene="report"', workbench)
        devlog = read("frontend", "src", "pages", "settings", "panels",
                      "DevlogPanel.jsx")
        for token in ("开发日志", "提醒与草稿", "草稿骨架"):
            self.assertIn(token, devlog, token)
        devlog_page = read("frontend", "src", "pages", "DevlogPage.jsx")
        self.assertIn("AiModelControl", devlog_page)
        self.assertIn('scene="devlog"', devlog_page)
        self.assertFalse(os.path.exists(os.path.join(
            ROOT, "frontend", "src", "pages", "settings", "panels",
            "ReportAiPanel.jsx")),
            "旧的合并报告/日志面板已拆成 DevlogPanel + ReportsPanel")


class GlobalSyncEntryContractTest(unittest.TestCase):
    """云同步入口单源：顶栏常驻，任何页面都能上传/拉取；单页不再各放一枚。"""

    def test_global_sync_is_the_only_entry(self):
        topbar = read("frontend", "src", "components", "TopBar.jsx")
        self.assertIn("import GlobalSync from './GlobalSync.jsx';", topbar)
        self.assertIn("<GlobalSync go={go} />", topbar)
        self.assertNotIn("SyncPill", topbar)
        self.assertFalse(
            os.path.exists(os.path.join(ROOT, "frontend", "src", "components",
                                        "SyncPill.jsx")),
            "旧的 SyncPill 动态岛已由顶栏常驻入口取代")
        notes = read("frontend", "src", "pages", "NotesTab.jsx")
        self.assertNotIn("SyncIcon", notes)
        self.assertNotIn("runSync", notes)
        sync = read("frontend", "src", "components", "GlobalSync.jsx")
        for token in ("/api/sync/status", "/api/sync/${kind}",
                      "run('pull')", "run('push')", "vigil-sync-done"):
            self.assertIn(token, sync, token)
        for name in ("NotesTab.jsx", "TrendingPage.jsx", "CountdownPage.jsx",
                     "HomePage.jsx"):
            self.assertIn("vigil-sync-done", read("frontend", "src", "pages", name), name)


class TopBarCalendarEntryTest(unittest.TestCase):
    """顶栏日期胶囊和首页日期徽章共用同一套日历弹层。"""

    def test_topbar_date_opens_calendar(self):
        topbar = read("frontend", "src", "components", "TopBar.jsx")
        self.assertIn("import('./CalendarPanel.jsx')", topbar)
        self.assertIn("className=\"top-date\"", topbar)
        self.assertIn("setCalSeen(true); setCalOpen(true)", topbar)
        self.assertIn("<CalendarPanel open={calOpen}", topbar)


class MonitorDetailEntryTest(unittest.TestCase):
    def test_detail_page_registered_and_search_deep_links(self):
        routes = read("frontend", "src", "lib", "routes.js")
        self.assertIn("export const DETAIL_PAGES", routes)
        self.assertIn("monitor:", routes)
        self.assertIn("page: 'monitor', monitorId", routes)
        palette = read("frontend", "src", "components", "CommandPalette.jsx")
        self.assertIn("href: `#/m/${m.id}`", palette)


class ScrollbarStyleContractTest(unittest.TestCase):
    """滚动条样式单源：小窗样式包独立，必须在入口显式引用共享文件。

    2026-10 真实反馈：启动器 / 剪贴板小窗仍是系统粗滚动条——它们的入口
    没加载 base.css。前端没有测试运行器，这里用文本契约锁住引用关系。
    """

    def test_shared_scrollbar_is_single_source(self):
        base = read("frontend", "src", "styles", "base.css")
        shared = read("frontend", "src", "styles", "scrollbar.css")
        self.assertIn("@import './scrollbar.css';", base)
        self.assertIn("::-webkit-scrollbar { width: 6px; height: 6px; }", shared)
        self.assertNotIn("::-webkit-scrollbar", base)
        for name in ("quick.css", "clipboard-popup.css",
                     "todo-quick.css", "ssh-quick.css"):
            self.assertNotIn("::-webkit-scrollbar", read(
                "frontend", "src", "styles", name), name)

    def test_every_independent_entry_imports_scrollbar(self):
        entries = os.path.join(ROOT, "frontend", "src", "entries")
        checked = 0
        for name in sorted(os.listdir(entries)):
            if not name.endswith(".jsx"):
                continue
            src = read("frontend", "src", "entries", name)
            if "../styles/base.css" in src:
                continue        # base.css 已经 @import 共享滚动条
            self.assertIn("import '../styles/scrollbar.css';", src, name)
            checked += 1
        self.assertGreaterEqual(checked, 4)


class NoteEditorCodeContractTest(unittest.TestCase):
    """前端没有测试运行器：锁住 TipTap 代码块、Mermaid 预览与安全设置。"""

    def test_tiptap_uses_shared_code_block(self):
        editor = read("frontend", "src", "components", "TiptapEditor.jsx")
        self.assertIn("NoteCodeBlock.configure({ lowlight })", editor)
        self.assertIn("codeBlock: false", editor)
        block = read("frontend", "src", "components", "NoteCodeBlock.jsx")
        self.assertIn("createLowlight(common)", block)
        self.assertIn("import('mermaid')", block)
        self.assertIn("securityLevel: 'strict'", block)
        self.assertIn("ReactNodeViewRenderer", block)

    def test_notes_css_has_highlight_and_mermaid(self):
        css = read("frontend", "src", "styles", "notes.css")
        imports = re.findall(r"@import\s+['\"]\./([^'\"]+)['\"]", css)
        for name in imports:
            css += "\n" + read("frontend", "src", "styles", name)
        for token in (".ntt-codeblock", ".hljs-keyword", ".ntt-mermaid"):
            self.assertIn(token, css, token)

    def test_markdown_paste_is_wired(self):
        editor = read("frontend", "src", "components", "TiptapEditor.jsx")
        self.assertIn("looksLikeMarkdown(text)", editor)
        self.assertIn("editor.storage.markdown.parser.parse(text)", editor)
        self.assertIn("parseSlice", editor)
        helper = read("frontend", "src", "lib", "markdownPaste.js")
        self.assertIn("export function looksLikeMarkdown", helper)

    def test_ai_insert_keeps_block_structure(self):
        """AI 生成的内容按「完整块」插入笔记：行内插入会把标题/列表压进上一段
        （列表首项掉成普通段落），代码块与 Mermaid 也会跟着掉格式。
        流式切块只在空行切，围栏代码块（``` 与 ~~~）内部不切。"""
        notes = read("frontend", "src", "pages", "NotesTab.jsx")
        self.assertIn("new Slice(parsedDoc.content, 0, 0)", notes)
        self.assertIn("insertBlock(md, streamPos)", notes)
        bar = read("frontend", "src", "components", "NoteAiBar.jsx")
        self.assertIn("fences(buffer.slice(0, hard))", bar)
        self.assertIn("(?:```|~~~)", bar)


class NotesSplitContractTest(unittest.TestCase):
    """笔记页是双栏工作台：左分组列表 + 右编辑，别再拆回两个路由页面。"""

    def test_notes_split_and_groups_are_wired(self):
        page = read("frontend", "src", "pages", "NotesTab.jsx")
        rail = read("frontend", "src", "features", "notes", "NotesRail.jsx")
        self.assertIn("<NotesRail", page)
        self.assertIn("/api/notes/groups", page)
        self.assertIn("folder", page)
        self.assertIn("markdownHeadings", page)
        self.assertIn("notes-outline", page)
        self.assertIn("notes-rail-resizer", page)
        self.assertIn("NotesRail", rail)
        self.assertIn("note-folder", rail)
        self.assertIn("onCreateInGroup", rail)
        outline = read("frontend", "src", "lib", "markdownOutline.js")
        self.assertIn("export function markdownHeadings", outline)


class RecordLibraryContractTest(unittest.TestCase):
    def test_api_and_ui_wired(self):
        api = read("vigil", "api", "__init__.py")
        for path in ("/api/record/list", "/api/record/open", "/api/record/delete"):
            self.assertIn(path, api, path)
        page = read("frontend", "src", "pages", "RecordPage.jsx")
        for path in ("/api/record/list", "/api/record/open",
                     "/api/record/reveal", "/api/record/delete"):
            self.assertIn(path, page, path)

    def test_delete_uses_recycle_bin(self):
        src = read("vigil", "api", "record.py")
        self.assertIn("file_manager", src)
        self.assertIn("delete_items", src)
        self.assertNotIn("os.remove", src)

    def test_library_is_a_tab_not_below_workspace(self):
        page = read("frontend", "src", "pages", "RecordPage.jsx")
        self.assertIn("const LIB_TAB", page)
        self.assertIn("{!showLib && !active && (", page)
        self.assertRegex(page, r'\{showLib && !active && \(\s*<section className="rec-lib-screen">')

    def test_pin_close_has_ui(self):
        page = read("frontend", "src", "pages", "ScreenshotPage.jsx")
        self.assertIn("/api/ocr/pin/close", page)


if __name__ == "__main__":
    unittest.main()
