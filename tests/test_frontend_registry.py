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
