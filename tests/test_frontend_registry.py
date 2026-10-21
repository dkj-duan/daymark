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
        self.assertIn("{showLib && (", page)
        self.assertIn("rec-lib-screen", page)

    def test_pin_close_has_ui(self):
        page = read("frontend", "src", "pages", "ScreenshotPage.jsx")
        self.assertIn("/api/ocr/pin/close", page)


if __name__ == "__main__":
    unittest.main()
