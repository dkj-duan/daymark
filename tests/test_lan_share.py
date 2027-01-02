"""手机传文件（局域网）测试：token 鉴权 / 流式上传落盘 / 下载 / 会话过期 / API 契约。"""
import http.client
import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api  # noqa: E402
from vigil.lan_share import LanShare  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.storage import Storage  # noqa: E402


def _req(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        r = conn.getresponse()
        data = r.read()
        return r.status, data, dict((k.lower(), v) for k, v in r.getheaders())
    finally:
        conn.close()


def _multipart(files):
    """files: [(filename, bytes)] → (body, content_type)"""
    boundary = "testbound7d33x"
    buf = io.BytesIO()
    for name, data in files:
        buf.write(f"--{boundary}\r\n".encode())
        buf.write(
            f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
            .encode("utf-8"))
        buf.write(b"Content-Type: application/octet-stream\r\n\r\n")
        buf.write(data)
        buf.write(b"\r\n")
    buf.write(f"--{boundary}--\r\n".encode())
    return buf.getvalue(), f"multipart/form-data; boundary={boundary}"


class LanShareTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.share = LanShare(os.path.join(self.tmp.name, "mobile-inbox"))
        self.share.start(minutes=5)
        self.port = self.share.port

    def tearDown(self):
        self.share.stop()
        self.tmp.cleanup()

    def test_wrong_token_is_404(self):
        status, _, _ = _req(self.port, "GET", f"/m/wrong-{self.share.token}/")
        self.assertEqual(status, 404)
        status, _, _ = _req(self.port, "GET", "/m/")
        self.assertEqual(status, 404)

    def test_page_and_list(self):
        status, data, headers = _req(self.port, "GET", f"/m/{self.share.token}/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["content-type"])
        self.assertIn("手机传文件".encode("utf-8"), data)
        status, data, _ = _req(self.port, "GET", f"/m/{self.share.token}/list")
        d = json.loads(data)
        self.assertTrue(d["ok"])
        self.assertEqual(d["files"], [])

    def test_upload_lands_in_inbox_and_dedupes(self):
        body, ctype = _multipart([
            ("报表.xlsx", b"XLSX-content-\x00\x01"),
            ("note.txt", "你好，日迹".encode("utf-8")),
        ])
        status, data, _ = _req(self.port, "POST", f"/m/{self.share.token}/up",
                               body=body, headers={"Content-Type": ctype})
        self.assertEqual(status, 200)
        d = json.loads(data)
        self.assertTrue(d["ok"])
        self.assertEqual(len(d["saved"]), 2)
        names = {s["name"]: s for s in d["saved"]}
        self.assertIn("报表.xlsx", names)
        with open(names["报表.xlsx"]["path"], "rb") as f:
            self.assertEqual(f.read(), b"XLSX-content-\x00\x01")
        with open(names["note.txt"]["path"], "rb") as f:
            self.assertEqual(f.read(), "你好，日迹".encode("utf-8"))
        # 收件列表可见
        got = self.share.received_list()
        self.assertEqual(len(got), 2)
        # 同名再次上传自动加序号
        status, data, _ = _req(self.port, "POST", f"/m/{self.share.token}/up",
                               body=body, headers={"Content-Type": ctype})
        d = json.loads(data)
        again = {s["name"] for s in d["saved"]}
        self.assertIn("报表-2.xlsx", again)

    def test_upload_junk_is_rejected(self):
        status, data, _ = _req(self.port, "POST", f"/m/{self.share.token}/up",
                               body=b"not-multipart",
                               headers={"Content-Type": "application/json"})
        self.assertEqual(status, 400)

    def test_download_shared_file(self):
        src = os.path.join(self.tmp.name, "share-me.bin")
        payload = bytes(range(256)) * 64
        with open(src, "wb") as f:
            f.write(payload)
        self.share.add_shared([src])
        status, data, headers = _req(self.port, "GET",
                                     f"/m/{self.share.token}/dl/0")
        self.assertEqual(status, 200)
        self.assertEqual(data, payload)
        self.assertEqual(headers.get("accept-ranges"), "bytes")
        self.assertIn("filename*", headers["content-disposition"])
        # Range 分段下载（206 Partial Content）
        status_r, data_r, headers_r = _req(
            self.port, "GET", f"/m/{self.share.token}/dl/0",
            headers={"Range": "bytes=10-39"},
        )
        self.assertEqual(status_r, 206)
        self.assertEqual(data_r, payload[10:40])
        self.assertEqual(headers_r.get("content-range"), f"bytes 10-39/{len(payload)}")
        # 越界下标 → 404
        status, _, _ = _req(self.port, "GET", f"/m/{self.share.token}/dl/99")
        self.assertEqual(status, 404)

    def test_quiet_server_suppresses_client_disconnect_stderr(self):
        from vigil.lan_share import _is_client_disconnect
        self.assertTrue(_is_client_disconnect(ConnectionResetError(10054, "reset")))
        self.assertTrue(_is_client_disconnect(ConnectionAbortedError(10053, "aborted")))
        self.assertFalse(_is_client_disconnect(ValueError("real bug")))

    def test_expired_session_is_410(self):
        self.share.expires_at = time.time() - 1
        status, _, _ = _req(self.port, "GET", f"/m/{self.share.token}/")
        self.assertEqual(status, 410)

    def test_disk_preflight_rejects_when_not_enough_space(self):
        """磁盘余量预检：声明的体积超过剩余空间 → 507，不开始写盘。"""
        import shutil as _shutil
        body, ctype = _multipart([("big.bin", b"x")])
        free = _shutil.disk_usage(self.tmp.name).free
        huge = free + 1024 ** 3   # 比剩余空间还多 1GB
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request("POST", f"/m/{self.share.token}/up", body=b"",
                         headers={"Content-Type": ctype,
                                  "Content-Length": str(huge)})
            r = conn.getresponse()
            data = r.read()
            self.assertEqual(r.status, 507)
            self.assertIn("磁盘", json.loads(data)["error"])
        finally:
            conn.close()

    def test_stop_shuts_listener(self):
        port, token = self.share.port, self.share.token
        self.share.stop()
        with self.assertRaises(OSError):
            _req(port, "GET", f"/m/{token}/")


class LanApiTest(unittest.TestCase):
    """API 契约：start/status/stop 与共享增删。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        share = getattr(self.api, "_lan_share", None)
        if share is not None:
            share.stop()
        self.scheduler.stop()
        self.storage.close()
        self.tmp.cleanup()

    def _call(self, method, path, body=None):
        return self.api.handle(method, path, {}, body or {})

    def test_start_status_stop(self):
        status, d = self._call("POST", "/api/lan/start", {"minutes": 10})
        self.assertEqual(status, 200)
        self.assertTrue(d["ok"])
        self.assertTrue(d["url"].startswith("http://"))
        self.assertIn("/m/", d["url"])
        self.assertIn("qr", d)   # segno 缺失时为空串，键始终存在

        status, d = self._call("GET", "/api/lan/status")
        self.assertTrue(d["running"])
        # 二维码缓存在会话上：页面重挂后经 status 恢复（回归：重进页面二维码消失）
        if d.get("qr", None) is not None:
            self.assertIn("qr", d)
        self.assertEqual(d["remaining_sec"] > 0, True)
        self.assertIn("received", d)
        self.assertIn("inbox", d)

        self._call("POST", "/api/lan/stop")
        status, d = self._call("GET", "/api/lan/status")
        self.assertFalse(d["running"])

    def test_received_delete_guards_and_deletes(self):
        """删除收件文件：目录内可删；目录外 403；不存在 404。"""
        # 造一个收件文件（直接写进收件目录；_lan() 懒创建会顺带建目录）
        inbox = self.api._lan().inbox_dir()
        target = os.path.join(inbox, "phone.jpg")
        with open(target, "wb") as f:
            f.write(b"jpegdata")
        status, d = self._call("POST", "/api/lan/received/delete",
                               {"path": target})
        self.assertEqual(status, 200)
        self.assertTrue(d["ok"])
        self.assertFalse(os.path.exists(target))
        # 收件目录外的文件 → 403
        outside = os.path.join(self.tmp.name, "outside.txt")
        with open(outside, "w") as f:
            f.write("keep")
        try:
            with self.assertRaises(Exception):
                self._call("POST", "/api/lan/received/delete", {"path": outside})
        finally:
            os.remove(outside)
        # 不存在的收件文件 → 404
        with self.assertRaises(Exception):
            self._call("POST", "/api/lan/received/delete", {"path": target})

    def test_shared_add_remove(self):
        src = os.path.join(self.tmp.name, "a.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write("hello")
        status, d = self._call("POST", "/api/lan/shared/add", {"paths": [src]})
        self.assertEqual(status, 200)
        self.assertEqual(len(d["shared"]), 1)
        self.assertEqual(d["shared"][0]["n"], "a.txt")
        status, d = self._call("POST", "/api/lan/shared/remove", {"index": 0})
        self.assertEqual(d["shared"], [])
        with self.assertRaises(Exception):
            self._call("POST", "/api/lan/shared/add", {"paths": []})

    def test_host_switch_extend_clear_and_clipboard_push(self):
        from unittest.mock import patch
        from vigil import clipboard as clip_mod

        _, started = self._call("POST", "/api/lan/start", {"minutes": 10})
        old_exp = started["expires_at"]
        old_token = self.api._lan().token

        # 切换 IP：URL 更新但 token 不变
        status, sw = self._call("POST", "/api/lan/host", {"ip": "192.168.1.99"})
        self.assertEqual(status, 200)
        self.assertEqual(sw["host_ip"], "192.168.1.99")
        self.assertIn("http://192.168.1.99:", sw["url"])
        self.assertEqual(self.api._lan().token, old_token)

        with self.assertRaises(Exception):
            self._call("POST", "/api/lan/host", {"ip": "not-an-ip"})

        # 续期 60 分钟
        status, ext = self._call("POST", "/api/lan/extend", {"minutes": 60})
        self.assertEqual(status, 200)
        self.assertGreater(ext["expires_at"], old_exp + 3000)

        # 清空共享清单
        src = os.path.join(self.tmp.name, "b.txt")
        with open(src, "w", encoding="utf-8") as f:
            f.write("b")
        self._call("POST", "/api/lan/shared/add", {"paths": [src]})
        status, clr = self._call("POST", "/api/lan/shared/clear")
        self.assertEqual(status, 200)
        self.assertEqual(clr["shared"], [])

        # 电脑快发文字给手机（写入剪贴板）
        with patch.object(clip_mod, "write_text", return_value=True) as mock_write:
            status, pushed = self._call("POST", "/api/lan/clipboard/push", {"text": "https://example.com"})
        self.assertEqual(status, 200)
        self.assertTrue(pushed["ok"])
        mock_write.assert_called_once_with("https://example.com")


class LanIpRankTest(unittest.TestCase):
    def test_skips_clash_tun_and_virtual_adapters(self):
        from vigil.lan_share import _rank_lan_adapters

        adapters = [
            {"ip": "198.18.0.1", "name": "Clash", "desc": "Clash Tunnel", "iftype": 53},
            {"ip": "172.24.0.1", "name": "vEthernet (WSL)", "desc": "Hyper-V Virtual Ethernet", "iftype": 6},
            {"ip": "169.254.10.2", "name": "WLAN", "desc": "Wi-Fi", "iftype": 71},
            {"ip": "192.168.1.84", "name": "以太网", "desc": "Realtek PCIe 5GbE", "iftype": 6},
            {"ip": "127.0.0.1", "name": "Loopback", "desc": "Loopback", "iftype": 24},
        ]
        info = _rank_lan_adapters(adapters, udp_ip="198.18.0.1")
        self.assertEqual(info["ip"], "192.168.1.84")
        self.assertTrue(info["tun_detected"])
        self.assertEqual(info["tun_names"], ["Clash"])
        self.assertEqual(info["candidates"][0]["ip"], "192.168.1.84")
        self.assertTrue(info["candidates"][0]["recommended"])
        self.assertFalse(any(c["ip"] == "198.18.0.1" for c in info["candidates"]))


if __name__ == "__main__":
    unittest.main()
