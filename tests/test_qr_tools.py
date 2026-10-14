"""二维码工具测试：生成→识别往返（真 segno / cv2，缺包时 skip）。"""
import base64
import importlib.util
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api, ApiError  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.tools.qr_tools import (  # noqa: E402
    QrError,
    decode,
    generate,
    generate_wifi,
)
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.storage import Storage  # noqa: E402

HAS_SEGNO = importlib.util.find_spec("segno") is not None
HAS_CV2 = importlib.util.find_spec("cv2") is not None


@unittest.skipUnless(HAS_SEGNO, "本机未安装 segno")
class QrGenerateTest(unittest.TestCase):
    def test_generate_returns_png(self):
        res = generate("https://example.com", scale=6)
        self.assertEqual(res["name"], "二维码.png")
        raw = base64.b64decode(res["data"])
        self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n")

    def test_generate_ecc_and_color_params_pass_through(self):
        res = generate("内容", ecc="H", dark="#1F1F1F", light="#FAFAFA")
        self.assertEqual(res["ecc"], "h")

    def test_generate_validation(self):
        for kwargs in (
            {"text": "  "},
            {"text": "x" * 2001},
            {"text": "x", "scale": 0},
            {"text": "x", "scale": 99},
            {"text": "x", "border": 11},
            {"text": "x", "ecc": "z"},
            {"text": "x", "dark": "not-a-color"},
        ):
            with self.assertRaises(QrError, msg=str(kwargs)):
                generate(**kwargs)


@unittest.skipUnless(HAS_SEGNO and HAS_CV2, "需要 segno 与 cv2")
class QrRoundtripTest(unittest.TestCase):
    def test_generate_then_decode(self):
        text = "https://daymark.local/p/123?from=qr"
        png = base64.b64decode(generate(text, scale=8)["data"])
        res = decode(base64.b64encode(png).decode("ascii"))
        self.assertEqual(res["count"], 1)
        self.assertEqual(res["texts"][0], text)

    def test_decode_garbage_image(self):
        with self.assertRaises(QrError):
            decode(base64.b64encode(b"not an image").decode("ascii"))

    def test_decode_empty(self):
        with self.assertRaises(QrError):
            decode("")


@unittest.skipUnless(HAS_SEGNO, "本机未安装 segno")
class QrWifiSvgTest(unittest.TestCase):
    BS = chr(92)

    def test_wifi_payload_escape(self):
        from vigil.tools.qr_tools import _wifi_payload
        assert _wifi_payload("家里", "pwd;123", "WPA", False) == (
            "WIFI:T:WPA;S:家里;P:pwd" + self.BS + ";123;;")
        assert _wifi_payload("cafe", "", "nopass", True) == "WIFI:T:nopass;S:cafe;H:true;;"

    def test_wifi_svg_roundtrip(self):
        import base64
        res = generate_wifi(ssid="home", password="pw-1", auth="WPA", fmt="svg")
        self.assertEqual(res["name"], "二维码.svg")
        head = base64.b64decode(res["data"])[:80].decode("utf-8", "ignore")
        self.assertIn("svg", head)

    def test_wifi_transparent_png(self):
        import base64
        res = generate_wifi(ssid="s", password="p", fmt="png", transparent=True)
        self.assertEqual(base64.b64decode(res["data"])[:4], b"\x89PNG")

    def test_wifi_validation(self):
        for kwargs in (
            {"ssid": ""},
            {"ssid": "x", "auth": "WPA", "password": ""},
            {"ssid": "x", "auth": "WPA2"},
            {"ssid": "x", "password": "p", "fmt": "gif"},
        ):
            with self.assertRaises(QrError, msg=str(kwargs)):
                generate_wifi(**kwargs)

    def test_generate_svg_and_unknown_fmt(self):
        import base64
        res = generate("https://example.com", fmt="svg")
        head = base64.b64decode(res["data"])[:80].decode("utf-8", "ignore")
        self.assertIn("svg", head)
        with self.assertRaises(QrError):
            generate("x", fmt="bmp")


class QrApiContractTest(unittest.TestCase):
    """路由契约：状态形状 / 参数错误 4xx。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        self.tmp.cleanup()

    def _call(self, method, path, body=None):
        return self.api.handle(method, path, {}, body or {})

    def test_status_shape(self):
        status, data = self._call("GET", "/api/qr/status")
        self.assertEqual(status, 200)
        self.assertIn("generate", data)
        self.assertIn("decode", data)
        self.assertIn("generate_hint", data)

    @unittest.skipUnless(HAS_SEGNO, "需要 segno")
    def test_generate_endpoint(self):
        status, data = self._call("POST", "/api/qr/generate", {"text": "hello"})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(base64.b64decode(data["data"])[:4], b"\x89PNG")

    def test_generate_endpoint_validation(self):
        with self.assertRaises(ApiError):
            self._call("POST", "/api/qr/generate", {"text": ""})
        with self.assertRaises(ApiError):
            self._call("POST", "/api/qr/generate", {"text": "x", "scale": "big"})

    @unittest.skipUnless(HAS_CV2, "需要 cv2")
    def test_decode_endpoint_rejects_junk(self):
        with self.assertRaises(ApiError):
            self._call("POST", "/api/qr/decode",
                       {"image": base64.b64encode(b"junk").decode("ascii")})

    # ---------- 保存契约（与 /api/audio/save、/api/pdfs/save 同形状） ----------

    @unittest.skipUnless(HAS_SEGNO, "需要 segno")
    def test_save_writes_dated_subfolder(self):
        """处理与保存分离：/api/qr/save 把 base64 产物写入 target_dir/daymark-qr-日期/。"""
        import datetime
        gen_status, gen = self._call("POST", "/api/qr/generate", {"text": "save-me"})
        target = os.path.join(self.tmp.name, "qr-out")
        status, data = self._call("POST", "/api/qr/save", {
            "items": [{"data": gen["data"], "name": gen["name"]}],
            "target_dir": target,
        })
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        today = datetime.date.today().isoformat()
        dest = os.path.join(target, f"daymark-qr-{today}")
        self.assertEqual(data["path"], dest)
        self.assertEqual(len(data["saved"]), 1)
        self.assertTrue(os.path.isfile(data["saved"][0]["path"]))
        with open(data["saved"][0]["path"], "rb") as f:
            self.assertEqual(f.read(4), b"\x89PNG")
        self.assertEqual(data["saved_bytes"],
                         os.path.getsize(data["saved"][0]["path"]))

    @unittest.skipUnless(HAS_SEGNO, "需要 segno")
    def test_save_dedupes_same_name(self):
        _, gen = self._call("POST", "/api/qr/generate", {"text": "dup"})
        target = os.path.join(self.tmp.name, "qr-dup")
        _, first = self._call("POST", "/api/qr/save", {
            "items": [{"data": gen["data"], "name": "二维码.png"}],
            "target_dir": target})
        _, second = self._call("POST", "/api/qr/save", {
            "items": [{"data": gen["data"], "name": "二维码.png"}],
            "target_dir": target})
        self.assertNotEqual(first["saved"][0]["path"], second["saved"][0]["path"])
        self.assertEqual(os.path.basename(second["saved"][0]["path"]),
                         "二维码-2.png")

    def test_save_validation(self):
        with self.assertRaises(ApiError):   # 空 items
            self._call("POST", "/api/qr/save", {"items": [], "target_dir": "x"})
        with self.assertRaises(ApiError):   # 无 target_dir
            self._call("POST", "/api/qr/save",
                       {"items": [{"data": "AAAA", "name": "a.png"}]})
        with self.assertRaises(ApiError):   # 非法 base64
            self._call("POST", "/api/qr/save", {
                "items": [{"data": "!!!not-base64!!!", "name": "a.png"}],
                "target_dir": os.path.join(self.tmp.name, "q")})

    def test_settings_qr_domain_roundtrip(self):
        """qr 域设置契约：DEFAULTS 有 output_dir，经 /api/settings 可写可读。"""
        from vigil.settings_contract import DEFAULTS, qr_view
        self.assertIn("qr", DEFAULTS)
        self.assertEqual(qr_view(None), {"output_dir": ""})
        status, data = self._call("POST", "/api/settings",
                                  {"qr": {"output_dir": "D:/out"}})
        self.assertEqual(status, 200)
        _, after = self._call("GET", "/api/settings")
        self.assertEqual(after["qr"]["output_dir"], "D:/out")


if __name__ == "__main__":
    unittest.main()
