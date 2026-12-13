"""SSH 终端测试补充：起临时 SSH 服务做真实端到端验证。

用 paramiko 自身在进程内起一个回显 SSH 服务器（密钥协商/密码认证/
shell 通道全走真协议），验证 manager.connect → send → read_since →
TOFU 指纹校验的完整链路。"""
import importlib.util
import os
import socket
import tempfile
import threading
import time
import unittest

from vigil import ssh_tools  # noqa: E402
from vigil.api import Api  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.ssh_tools import SshSessionManager, SshError  # noqa: E402
from vigil.storage import Storage  # noqa: E402

HAS_PARAMIKO = importlib.util.find_spec("paramiko") is not None

# 缺 paramiko 时整文件 skip：下面的 _FakeServerInterface 直接继承
# paramiko.ServerInterface，模块级就会 NameError（计成 error 而非 skip）
if not HAS_PARAMIKO:
    raise unittest.SkipTest("本机未安装 paramiko")

if HAS_PARAMIKO:
    import paramiko


class _FakeServerInterface(paramiko.ServerInterface):
    """接受密码认证 u/p，shell 通道回显（前缀 [srv]）。"""

    def __init__(self):
        self.event = threading.Event()

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED

    def get_allowed_auths(self, username):
        return "password"

    def check_auth_password(self, username, password):
        return (paramiko.AUTH_SUCCESSFUL
                if (username, password) == ("u", "p")
                else paramiko.AUTH_FAILED)

    def check_channel_shell_request(self, channel):
        self.event.set()
        return True

    def check_channel_pty_request(self, channel, term, width, height,
                                  pixelwidth, pixelheight, modes):
        return True

    def check_channel_window_change_request(self, channel, width, height,
                                            pixelwidth, pixelheight):
        return True


class _FakeSshd:
    """进程内 SSH 服务器：后台线程 accept，每连接一个回显 shell。"""

    def __init__(self):
        self.host_key = paramiko.RSAKey.generate(2048)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(4)
        self.sock.settimeout(0.3)
        self.port = self.sock.getsockname()[1]
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def fingerprint(self) -> str:
        digest = __import__("hashlib").sha256(
            self.host_key.asbytes()).digest()
        import base64
        return "SHA256:" + base64.b64encode(digest).decode("ascii").rstrip("=")

    def _serve(self):
        while not self.stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,),
                             daemon=True).start()

    def _handle(self, conn):
        try:
            transport = paramiko.Transport(conn)
            transport.add_server_key(self.host_key)
            transport.start_server(server=_FakeServerInterface())
            chan = transport.accept(10)
            if chan is None:
                transport.close()
                return
            try:
                while True:
                    data = chan.recv(4096)
                    if not data:
                        break
                    chan.sendall(b"[srv] " + data)
            except Exception:   # noqa: BLE001
                pass
            transport.close()
        except Exception:   # noqa: BLE001
            pass

    def close(self):
        self.stop.set()
        self.sock.close()


@unittest.skipUnless(HAS_PARAMIKO, "未安装 paramiko")
class SshSessionRealTest(unittest.TestCase):
    """真实 SSH 服务器上的端到端：连接 / 透传回显 / TOFU。"""

    def setUp(self):
        self.manager = SshSessionManager()
        self.sshd = _FakeSshd()
        self.addCleanup(self.sshd.close)
        self.addCleanup(self.manager.close_all)

    def _connect(self, stored_host_key=""):
        return self.manager.connect(
            host="127.0.0.1", port=self.sshd.port, username="u",
            auth_type="password", password="p",
            stored_host_key=stored_host_key, label="测试机")

    def test_unavailable_shell_closes_authenticated_client(self):
        from unittest.mock import Mock, patch
        client = Mock()
        client.get_transport.return_value.get_remote_server_key.return_value = self.sshd.host_key
        client.invoke_shell.side_effect = EOFError("closed")
        with patch.object(self.manager, "_dial_client", return_value=client):
            with self.assertRaises(SshError):
                self._connect()
        client.close.assert_called_once()
        self.assertFalse(self.manager.sessions)

    def test_connect_returns_fingerprint_and_session(self):
        r = self._connect()
        self.assertTrue(r["id"])
        self.assertTrue(r["fingerprint"].startswith("SHA256:"))
        self.assertEqual(r["fingerprint"], self.sshd.fingerprint())

    def test_send_and_read_roundtrip(self):
        """按键透传 → 服务器回显 → 缓冲可读（终端链路的核心）。"""
        r = self._connect()
        time.sleep(0.2)                       # 等读线程就绪
        self.manager.get(r["id"]).send("echo hi\r\n")
        deadline = time.time() + 5
        data = b""
        while time.time() < deadline:
            out = self.manager.get(r["id"]).read_since(0, wait=1)
            data += out["data"]
            if b"[srv] echo hi" in data:
                break
        self.assertIn(b"[srv] echo hi", data)

    def test_tofu_rejects_changed_fingerprint(self):
        """已记录的指纹与本次不一致 → 拒绝连接（中间人防护）。"""
        with self.assertRaises(SshError) as ctx:
            self._connect(stored_host_key="SHA256:ZmFrZQ==")
        self.assertIn("不一致", str(ctx.exception.message))
        self.assertEqual(ctx.exception.status, 400)

    def test_resize_does_not_crash(self):
        r = self._connect()
        time.sleep(0.2)
        self.manager.get(r["id"]).resize(120, 40)   # 不抛即通过

    def test_close_is_final(self):
        r = self._connect()
        self.manager.close(r["id"])
        with self.assertRaises(SshError):
            self.manager.get(r["id"]).send("x")

    def test_api_connect_and_output_roundtrip(self):
        """API 层端到端：/api/ssh/connect → /api/ssh/output 收到回显。"""
        import base64 as b64
        import json as json_mod
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        storage = Storage(os.path.join(tmp.name, "t.db"))
        notifier = Notifier(storage)
        scheduler = Scheduler(storage, notifier, threading.Event())
        api = Api(storage, scheduler, notifier, self_port=8686)
        self.addCleanup(scheduler.stop)
        self.addCleanup(storage.close)

        status, d = api.handle("POST", "/api/ssh/connect", {}, {
            "host": "127.0.0.1", "port": self.sshd.port,
            "username": "u", "auth_type": "password", "password": "p"})
        self.assertEqual(status, 200)
        sid = d["id"]
        status, _ = api.handle("POST", "/api/ssh/input", {},
                               {"session_id": sid, "data": "echo api\r\n"})
        self.assertEqual(status, 200)
        deadline = time.time() + 5
        text = ""
        while time.time() < deadline:
            status, out = api.handle("GET", "/api/ssh/output",
                                     {"session_id": [sid], "since": ["0"]}, {})
            data = b64.b64decode(out["data"])
            text += data.decode("utf-8", "replace")
            if "[srv] echo api" in text:
                break
            time.sleep(0.2)
        self.assertIn("[srv] echo api", text)
        api.handle("POST", "/api/ssh/close", {}, {"session_id": sid})

    def test_bad_password_is_403(self):
        """远端认证失败用 403：401 留给会话门，避免前端误弹登录页。"""
        manager = self.manager
        with self.assertRaises(SshError) as ctx:
            manager.connect(host="127.0.0.1", port=self.sshd.port,
                            username="u", auth_type="password",
                            password="WRONG")
        self.assertEqual(ctx.exception.status, 403)


if __name__ == "__main__":
    unittest.main()
