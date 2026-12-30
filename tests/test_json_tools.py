"""JSON 工作台的大文件流式处理（vigil/tools/json_tools.py）。

锁的是：格式化/压缩结果与标准 json 一致、错误带行列、分块边界不改变结果、
中途失败不留下半截输出、自动输出不覆盖已有文件、JSONL 逐行定位。
"""
import json
import os
import tempfile
import unittest
from pathlib import Path

from vigil.tools import json_tools

ROOT = Path(__file__).resolve().parent.parent


def read(*parts):
    return (ROOT.joinpath(*parts)).read_text(encoding="utf-8")


class JsonStreamTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vigil-json-test-")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, text, encoding="utf-8"):
        path = os.path.join(self.dir, name)
        with open(path, "w", encoding=encoding, newline="") as fp:
            fp.write(text)
        return path

    def read(self, path):
        with open(path, "r", encoding="utf-8", newline="") as fp:
            return fp.read()

    def test_format_matches_standard_json(self):
        text = '{"a":1,"b":[true,null,"x"],"c":{"d":2},"e":[],"f":{}}'
        path = self.write("a.json", text)
        got = json_tools.process_file(path, action="format", indent=2)
        expected = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        self.assertEqual(self.read(got["output"]), expected)
        self.assertEqual(got["stats"]["objects"], 3)
        self.assertEqual(got["stats"]["arrays"], 2)
        self.assertEqual(got["stats"]["max_depth"], 2)

    def test_minify_matches_standard_json(self):
        text = '{\n  "a": 1,\n  "b": [1, 2, 3]\n}\n'
        path = self.write("b.json", text)
        got = json_tools.process_file(path, action="minify")
        expected = json.dumps(json.loads(text), ensure_ascii=False, separators=(",", ":"))
        self.assertEqual(self.read(got["output"]), expected)

    def test_chunk_boundaries_do_not_change_result(self):
        text = '{"message":"换行\\n引号\\\"","list":[1,2,3,4,5]}'
        path = self.write("c.json", text)
        old = json_tools.CHUNK_BYTES
        json_tools.CHUNK_BYTES = 3
        try:
            got = json_tools.process_file(path, action="format")
        finally:
            json_tools.CHUNK_BYTES = old
        expected = json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        self.assertEqual(self.read(got["output"]), expected)

    def test_validate_reports_line_and_column(self):
        path = self.write("bad.json", '{\n  "a": 1,\n  "b": ,\n}\n')
        with self.assertRaises(json_tools.JsonStreamError) as ctx:
            json_tools.process_file(path, action="validate")
        self.assertEqual(ctx.exception.line, 3)
        self.assertGreaterEqual(ctx.exception.column, 7)

    def test_trailing_comma_message(self):
        path = self.write("bad3.json", '{"a": [1, 2,]}')
        with self.assertRaises(json_tools.JsonStreamError) as ctx:
            json_tools.process_file(path, action="validate")
        self.assertIn("尾逗号", ctx.exception.message)

    def test_failed_format_leaves_no_partial_output(self):
        path = self.write("bad2.json", '{"a": 1, "b": [1, 2,}')
        with self.assertRaises(json_tools.JsonStreamError):
            json_tools.process_file(path, action="format")
        self.assertEqual(
            [n for n in os.listdir(self.dir) if n.startswith(".vigil-json-")], [])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "bad2.formatted.json")))

    def test_auto_output_never_overwrites(self):
        path = self.write("d.json", '{"a":1}')
        first = json_tools.process_file(path, action="format")
        second = json_tools.process_file(path, action="format")
        self.assertNotEqual(first["output"], second["output"])
        self.assertTrue(os.path.exists(first["output"]))
        self.assertTrue(os.path.exists(second["output"]))

    def test_explicit_output_requires_overwrite(self):
        path = self.write("e.json", '{"a":1}')
        out = os.path.join(self.dir, "e.out.json")
        with open(out, "w", encoding="utf-8") as fp:
            fp.write("old")
        with self.assertRaises(json_tools.JsonStreamError):
            json_tools.process_file(path, action="format", output_path=out)
        got = json_tools.process_file(
            path, action="format", output_path=out, overwrite=True)
        self.assertEqual(got["output"], out)
        self.assertNotEqual(self.read(out), "old")

    def test_duplicate_keys_and_big_ints_are_reported(self):
        path = self.write("f.json", '{"a":1,"a":2,"id":9007199254740993}')
        got = json_tools.process_file(path, action="validate")
        self.assertEqual(len(got["duplicates"]), 1)
        self.assertEqual(got["duplicates"][0]["key"], "a")
        self.assertTrue(got["duplicates_checked"])
        self.assertEqual(len(got["big_ints"]), 1)

    def test_jsonl_format_and_errors(self):
        path = self.write("g.jsonl", '{"a":1}\n\n{"a":2}\n')
        got = json_tools.process_file(path, action="format")
        self.assertTrue(got["jsonl"])
        self.assertEqual(self.read(got["output"]), '{"a":1}\n{"a":2}\n')
        bad = self.write("bad.jsonl", '{"a":1}\n{"a":\n')
        with self.assertRaises(json_tools.JsonStreamError) as ctx:
            json_tools.process_file(bad, action="validate")
        self.assertEqual(ctx.exception.line, 2)

    def test_utf8_bom_is_accepted_and_utf16_is_rejected(self):
        path = self.write("h.json", '\ufeff{"a":1}')
        got = json_tools.process_file(path, action="validate")
        self.assertEqual(got["stats"]["objects"], 1)
        utf16 = os.path.join(self.dir, "i.json")
        with open(utf16, "w", encoding="utf-16", newline="") as fp:
            fp.write('{"a":1}')
        with self.assertRaises(json_tools.JsonStreamError) as ctx:
            json_tools.process_file(utf16, action="validate")
        self.assertIn("UTF-16", ctx.exception.message)

    def test_nan_is_rejected_in_jsonl(self):
        path = self.write("j.jsonl", '{"a": NaN}\n')
        with self.assertRaises(json_tools.JsonStreamError):
            json_tools.process_file(path, action="validate")


class JsonWorkspaceContractTest(unittest.TestCase):
    """入口与前后端形状的文本契约：漏一个就搜不到 / 打不开。"""

    def test_route_and_toolbox_registration(self):
        routes = read("frontend", "src", "lib", "routes.js")
        self.assertIn("json: { hash: '#/json'", routes)
        # 工具箱清单收口后：分组是唯一真源，扁平列表由它派生
        self.assertIn("TOOLBOX_GROUPS = [", routes)
        self.assertIn("TOOLBOX_TOOLS = TOOLBOX_GROUPS.flatMap", routes)
        self.assertIn("key: 'json'", routes)
        self.assertIn("startsWith('#/json')", routes)
        toolbox = read("frontend", "src", "pages", "ToolboxPage.jsx")
        self.assertIn("TOOLBOX_GROUPS", toolbox)
        self.assertIn("PAGES[t.key]", toolbox)
        self.assertNotIn("const GROUPS = [", toolbox)
        app = read("frontend", "src", "App.jsx")
        self.assertIn("pages/JsonPage.jsx", app)
        self.assertIn("page === 'json'", app)
        self.assertIn("initialIns={route.ins}", app)
        launcher = read("vigil", "launcher.py")
        self.assertIn('"#/json"', launcher)
        palette = read("frontend", "src", "components", "CommandPalette.jsx")
        self.assertIn("go-json", palette)
        about = read("frontend", "src", "pages", "AboutPage.jsx")
        self.assertIn("JSON 处理", about)

    def test_file_manager_send_entry(self):
        files = read("frontend", "src", "pages", "FilesPage.jsx") + "\n" + read(
            "frontend", "src", "pages", "files", "fmMenuUtils.js")
        self.assertIn("to-json", files)
        self.assertIn("发去 JSON 处理", files)
        self.assertIn("json: files.filter", files)

    def test_backend_route_and_mixin(self):
        api = read("vigil", "api", "__init__.py")
        self.assertIn("JsonToolsApiMixin", api)
        self.assertIn("json_large", api)
        self.assertIn("/api/json/large", api)
        self.assertTrue((ROOT / "vigil" / "api" / "json_tools.py").is_file())

    def test_layout_contracts(self):
        css = read("frontend", "src", "styles", "json.css")
        panels = read("frontend", "src", "styles", "json-panels.css")
        self.assertIn(".page.json-screen", css)
        self.assertIn("@media (max-width: 1180px)", panels)
        self.assertIn(".json-panel-wrap", css)
        self.assertIn(".json-body.has-insp", css)
        self.assertIn(".json-emptybar", css)
        page = read("frontend", "src", "pages", "JsonPage.jsx")
        self.assertIn("addEventListener('paste'", page)
        self.assertIn("showInspector", page)
        base = read("frontend", "src", "styles", "base.css")
        self.assertIn(".page-fit:has(.tb-backbar)", base)
        self.assertIn("> .page", base)


if __name__ == "__main__":
    unittest.main()
