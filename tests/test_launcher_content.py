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


class LanSendActionTest(unittest.TestCase):
    """启动器里的「局域网发送」：识别阶段出动作，执行阶段走 api 注入的回调。

    锁三件事：① 有已配对设备时文件内容卡要出现局域网动作；② 凭据版本对不上的
    设备不列（密钥已作废，发过去也连不上）；③ 执行时必须有回调，回调缺失/
    失败都要给中文错误，不许静默。
    """

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vigil-launcher-lan-")
        self.storage = Storage(os.path.join(self.dir, "vigil.db"))
        self.file = os.path.join(self.dir, "季度报表.xlsx")
        with open(self.file, "wb") as fp:
            fp.write(b"x" * 1024)

    def tearDown(self):
        self.storage.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _peer(self, device_id="dev-a", name="张三的电脑", key_ver=None):
        from vigil import lan_transfer
        ver = lan_transfer.KEY_VER if key_ver is None else key_ver
        self.storage.save_lan_peer(device_id, name, "secret",
                                   "192.168.1.20", 45301, key_ver=ver)

    def test_file_content_lists_lan_action_per_peer(self):
        # 存储按配对时间倒序返回，不能依赖两次写入恰好在同一毫秒。
        with mock.patch("vigil.storage.lan.now_ms", side_effect=[1000, 2000]):
            self._peer("dev-a", "张三的电脑")
            self._peer("dev-b", "办公室台式机")
        got = lc.detect_content(self.storage, paths=[self.file])
        lan_actions = [a for a in got["actions"] if a["tool"] == "lan"]
        self.assertEqual(len(lan_actions), 2)
        self.assertEqual([a["peer_name"] for a in lan_actions],
                         ["办公室台式机", "张三的电脑"])
        self.assertEqual(lan_actions[0]["paths"], [self.file])
        # 局域网动作排在工具动作前面（它更贴近「把文件给对面」的意图）
        self.assertEqual(got["actions"][0]["tool"], "lan")

    def test_malformed_peer_is_logged_without_dropping_valid_peers(self):
        self._peer()
        rows = [{"key_ver": "bad"}, *self.storage.list_lan_peers()]
        with mock.patch.object(self.storage, "list_lan_peers", return_value=rows), \
                self.assertLogs(lc.log, level="DEBUG") as logs:
            targets = lc._lan_targets(self.storage)
        self.assertEqual([row["peer_id"] for row in targets], ["dev-a"])
        self.assertIn("无效的局域网设备记录", logs.output[0])

    def test_stale_peer_is_not_listed(self):
        from vigil import lan_transfer
        self._peer("old", "老设备", key_ver=0)
        got = lc.detect_content(self.storage, paths=[self.file])
        self.assertEqual([a for a in got["actions"] if a["tool"] == "lan"], [])

    def test_no_peer_means_no_lan_action(self):
        got = lc.detect_content(self.storage, paths=[self.file])
        self.assertEqual([a for a in got["actions"] if a["tool"] == "lan"], [])

    def test_execute_dispatches_to_injected_sender(self):
        from vigil import launcher
        self._peer("dev-a", "张三的电脑")
        got = lc.detect_content(self.storage, paths=[self.file])
        action = next(a for a in got["actions"] if a["tool"] == "lan")
        seen = {}

        def fake_send(peer_id, paths):
            seen["peer_id"] = peer_id
            seen["paths"] = paths
            return {"ok": True, "message": "正在发送"}

        r = launcher.execute(self.storage, action, lan_send=fake_send)
        self.assertTrue(r["ok"])
        self.assertEqual(seen["peer_id"], "dev-a")
        self.assertEqual(len(seen["paths"]), 1)

    def test_execute_without_sender_gives_chinese_error(self):
        from vigil import launcher
        self._peer("dev-a", "张三的电脑")
        got = lc.detect_content(self.storage, paths=[self.file])
        action = next(a for a in got["actions"] if a["tool"] == "lan")
        r = launcher.execute(self.storage, action)
        self.assertFalse(r["ok"])
        self.assertIn("局域网", r["error"])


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
