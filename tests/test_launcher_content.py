"""启动器内容识别（vigil/launcher_content.py）。

锁的是：JSON/JSONL/CSV/URL/代码/文本的类型判断、文件按扩展名分流、
本地暂存与执行交接（JSON/内容对比/笔记/CSV 转 JSON/URL）。
"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock
from urllib.parse import unquote

from vigil import launcher_content as lc
from vigil.storage import Storage


class DetectTest(unittest.TestCase):
    def test_json_actions_are_staged(self):
        got = lc.detect_content(None, text='{"a": 1, "b": [2, 3]}')
        self.assertEqual(got["kind"], "json")
        self.assertEqual([a["tool"] for a in got["actions"]], ["json", "compare"])
        for action in got["actions"]:
            self.assertTrue(action["paths"])
            self.assertTrue(os.path.isfile(action["paths"][0]))

    def test_jsonl_csv_url_code_and_short_text(self):
        cases = {
            '{"a":1}\n{"a":2}': "jsonl",
            "name,age\nAlice,30\nBob,28": "csv",
            "https://example.com/a?b=1": "url",
            "def hello(name):\n    print(name)\n": "code",
            "只是一句普通文字": None,
        }
        for text, kind in cases.items():
            got = lc.detect_content(None, text=text)
            self.assertEqual(got and got["kind"], kind, text)

    def test_csv_conversion_action_carries_delimiter(self):
        got = lc.detect_content(None, text="a\tb\n1\t2\n")
        self.assertEqual(got["kind"], "tsv")
        action = got["actions"][0]
        self.assertEqual(action["tool"], "json")
        self.assertEqual(action["convert"], "csv")
        self.assertEqual(action["delimiter"], "\t")

    def test_file_groups_by_extension(self):
        d = tempfile.mkdtemp(prefix="vigil-launcher-files-")
        try:
            names = ["a.json", "b.jsonl", "c.png", "d.pdf", "e.txt", "f.bin"]
            paths = []
            for name in names:
                p = os.path.join(d, name)
                with open(p, "wb") as fp:
                    fp.write(b"{}" if name.endswith((".json", ".jsonl")) else b"x")
                paths.append(p)
            got = lc.detect_content(None, paths=paths)
            self.assertEqual(got["file_count"], 6)
            tools = [a["tool"] for a in got["actions"]]
            self.assertIn("images", tools)
            self.assertIn("pdf", tools)
            self.assertIn("json", tools)
            self.assertIn("compare", tools)
            self.assertIn("open", tools)
            json_action = next(a for a in got["actions"] if a["tool"] == "json")
            self.assertEqual(len(json_action["paths"]), 2)
        finally:
            shutil.rmtree(d, ignore_errors=True)

    def test_multiple_images_preview_first(self):
        d = tempfile.mkdtemp(prefix="vigil-launcher-img-")
        try:
            paths = []
            for name in ("a.png", "b.jpg"):
                p = os.path.join(d, name)
                with open(p, "wb") as fp:
                    fp.write(b"not-a-real-image")
                paths.append(p)
            got = lc.detect_content(None, paths=paths)
            self.assertEqual(got["kind"], "images")
            self.assertEqual(got["image_path"], os.path.abspath(paths[0]))
        finally:
            shutil.rmtree(d, ignore_errors=True)


class ExecuteTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vigil-launcher-db-")
        self.storage = Storage(os.path.join(self.dir, "vigil.db"))

    def tearDown(self):
        self.storage.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_json_open_returns_navigate_with_path(self):
        got = lc.detect_content(self.storage, text='{"a": 1}')
        action = next(a for a in got["actions"] if a["tool"] == "json")
        r = lc.execute_content(self.storage, action)
        self.assertTrue(r["ok"])
        self.assertTrue(r["navigate"].startswith("#/json?in="))
        path = unquote(r["navigate"].split("in=", 1)[1])
        self.assertTrue(os.path.isfile(path))

    def test_note_action_creates_note(self):
        got = lc.detect_content(self.storage, text="def a():\n    return 1\n")
        action = next(a for a in got["actions"] if a["tool"] == "note")
        r = lc.execute_content(self.storage, action)
        self.assertTrue(r["ok"])
        uid = r["navigate"].split("/")[-1]
        note = self.storage.get_note(uid)
        self.assertIn("def a():", note["body"])

    def test_csv_converts_to_json_and_navigates(self):
        got = lc.detect_content(self.storage, text="name,age\nAlice,30\nBob,28\n")
        action = next(a for a in got["actions"] if a.get("convert") == "csv")
        r = lc.execute_content(self.storage, action)
        self.assertTrue(r["ok"])
        self.assertIn("CSV", r.get("message", ""))
        path = unquote(r["navigate"].split("in=", 1)[1])
        with open(path, encoding="utf-8") as fp:
            data = json.load(fp)
        self.assertEqual(data, [{"name": "Alice", "age": "30"}, {"name": "Bob", "age": "28"}])

    def test_qr_image_and_text_actions(self):
        d = tempfile.mkdtemp(prefix="vigil-launcher-qr-")
        try:
            p = os.path.join(d, "code.png")
            with open(p, "wb") as fp:
                fp.write(b"image")
            r = lc.execute_content(self.storage, {"tool": "qr", "paths": [p]})
            self.assertTrue(r["ok"])
            self.assertTrue(r["navigate"].startswith("#/qr?in="))
            self.assertEqual(unquote(r["navigate"].split("in=", 1)[1]), os.path.abspath(p))
        finally:
            shutil.rmtree(d, ignore_errors=True)
        r = lc.execute_content(self.storage, {"tool": "qr", "qr_text": "https://example.com"})
        self.assertTrue(r["ok"])
        self.assertIn("#/qr?text=", r["navigate"])

    def test_url_action_opens_browser(self):
        with mock.patch.object(lc.webbrowser, "open", return_value=True) as opener:
            r = lc.execute_content(self.storage, {
                "tool": "url", "url": "https://example.com/a",
            })
            self.assertTrue(r["ok"])
            opener.assert_called_once()

    def test_url_rejects_non_http(self):
        r = lc.execute_content(self.storage, {"tool": "url", "url": "file:///C:/x"})
        self.assertFalse(r["ok"])

    def test_compare_limits_two_paths(self):
        d = tempfile.mkdtemp(prefix="vigil-launcher-cmp-")
        try:
            paths = []
            for i in range(3):
                p = os.path.join(d, f"{i}.txt")
                with open(p, "w", encoding="utf-8") as fp:
                    fp.write(str(i))
                paths.append(p)
            got = lc.detect_content(self.storage, paths=paths)
            action = next(a for a in got["actions"] if a["tool"] == "compare")
            r = lc.execute_content(self.storage, action)
            self.assertTrue(r["ok"])
            self.assertEqual(r["navigate"].count("in="), 2)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class ClipboardTest(unittest.TestCase):
    def test_files_take_priority_over_text(self):
        d = tempfile.mkdtemp(prefix="vigil-launcher-clip-")
        try:
            p = os.path.join(d, "a.json")
            with open(p, "w", encoding="utf-8") as fp:
                fp.write("{}")
            with mock.patch.object(lc, "_stage_clipboard_image", return_value=""), \
                    mock.patch("vigil.clipboard._clipboard_seq", return_value=9999), \
                    mock.patch("vigil.clipboard._has_format",
                               side_effect=lambda fmt: fmt == __import__("vigil.clipboard", fromlist=["CF_HDROP"]).CF_HDROP), \
                    mock.patch("vigil.clipboard.read_files", return_value=[p]), \
                    mock.patch("vigil.clipboard.read_text", return_value='{"ignored":1}'):
                got = lc.clipboard_content(None)
                self.assertEqual(got["kind"], "file")
                self.assertEqual(got["seq"], 9999)
        finally:
            shutil.rmtree(d, ignore_errors=True)


class LauncherContentContractTest(unittest.TestCase):
    def test_routes_and_bridge(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        api = root.joinpath("vigil", "api", "__init__.py").read_text(encoding="utf-8")
        self.assertIn("/api/launcher/clipboard", api)
        self.assertIn("/api/launcher/detect", api)
        app = root.joinpath("vigil", "app.py").read_text(encoding="utf-8")
        self.assertIn("/api/launcher/import", app)
        bridge = root.joinpath("vigil", "desktop", "jsapi.py").read_text(encoding="utf-8")
        self.assertIn("launcher_clipboard", bridge)
        self.assertIn("launcher_detect", bridge)
        front = root.joinpath("frontend", "src", "components", "Launcher.jsx").read_text(encoding="utf-8")
        self.assertIn("onPaste={onPaste}", front)
        self.assertIn("lc-content", front)


if __name__ == "__main__":
    unittest.main()
