"""SSH 端口转发测试：配置 API 契约 + 隧道 start/stop（Fake transport 罩 paramiko）。"""
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.ssh_tools import SshSession, SshSessionManager, SshError  # noqa: E402
from vigil.storage import Storage  # noqa: E402


class FakeChannel:
    """双向管道的一端：sendall 落进 inbox，recv 从 outbox 取。"""

    def __init__(self):
        self.inbox = []
        self.outbox = []
        self.cond = threading.Condition()
        self.closed = False

    def sendall(self, data):
        with self.cond:
            self.inbox.append(data)

    def recv(self, n):
        with self.cond:
            while not self.outbox and not self.closed:
                self.cond.wait(0.2)
                if self.closed and not self.outbox:
                    return b""
            return self.outbox.pop(0) if self.outbox else b""

    def close(self):
        with self.cond:
            self.closed = True
            self.cond.notify_all()


class FakeTransport:
    def __init__(self):
        self.forwarded = []      # -R：[(address, port, handler)]
        self.cancelled = []
        self.remote = FakeChannel()
        self.direct_opened = []

    def request_port_forward(self, address, port, handler=None):
        self.forwarded.append((address, port, handler))
        return port

    def cancel_port_forward(self, address, port):
        self.cancelled.append((address, port))

    def open_channel(self, kind, dest_addr, src_addr=None):
        self.direct_opened.append((kind, dest_addr))
        return self.remote

    def is_active(self):
        return True


class FakeClient:
    def __init__(self, transport):
        self._t = transport

    def get_transport(self):
        return self._t


def _free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class ForwardEngineTest(unittest.TestCase):

    def _session(self):
        t = FakeTransport()
        ch = FakeChannel()
        s = SshSession(FakeClient(t), ch, "test@host")
        return s, t, ch

    def test_local_forward_pipes_real_tcp(self):
        """真 TCP 客户端连本地监听口 → direct-tcpip 通道 → 双向泵到远端管道。"""
        import socket
        import time
        s, t, _ch = self._session()
        port = _free_port()
        info = s.start_forward(7, port, "127.0.0.1", 5432)
        self.assertEqual(info["listen_port"], port)
        self.assertFalse(info["error"])
        self.assertEqual(t.direct_opened, [])      # 尚无连接，不开通道

        cli = socket.create_connection(("127.0.0.1", port), timeout=3)
        cli.settimeout(3)
        for _ in range(40):
            if t.direct_opened:
                break
            time.sleep(0.05)
        self.assertEqual(t.direct_opened[0][0], "direct-tcpip")
        self.assertEqual(t.direct_opened[0][1], ("127.0.0.1", 5432))

        cli.sendall(b"ping")                        # 本地 → 通道 → 远端管道
        for _ in range(40):
            if t.remote.inbox:
                break
            time.sleep(0.05)
        self.assertIn(b"ping", b"".join(t.remote.inbox))

        t.remote.outbox.append(b"pong")             # 远端 → 通道 → 本地
        buf = b""
        while len(buf) < 4:
            buf += cli.recv(4 - len(buf))
        self.assertEqual(buf, b"pong")
        cli.close()

    def test_stop_forward_closes_listener_and_tunnels(self):
        import socket
        import time
        s, t, _ch = self._session()
        port = _free_port()
        s.start_forward(7, port, "127.0.0.1", 5432)
        cli = socket.create_connection(("127.0.0.1", port), timeout=3)
        for _ in range(40):
            if t.direct_opened:
                break
            time.sleep(0.05)
        self.assertTrue(s.stop_forward(7))
        self.assertNotIn(7, s.forwards)
        cli.close()                                  # 存量隧道被掐断
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
        self.assertFalse(s.stop_forward(7))          # 重复停止安全

    def test_reverse_forward_pipes_remote_incoming(self):
        """-R 内网穿透：request_port_forward 挂 handler；远端访问者连入
        handler → 引擎连本机目标服务 → 双向泵数据。"""
        import socket
        import threading
        import time

        # 真本地目标服务：收什么回什么（模拟本机 3000 端口的 Web 服务）
        svc = socket.socket()
        svc.bind(("127.0.0.1", 0))
        svc.listen(4)
        svc_port = svc.getsockname()[1]
        svc_conns = []

        def svc_loop():
            while True:
                try:
                    c, _ = svc.accept()
                except OSError:
                    return
                svc_conns.append(c)
                try:
                    data = c.recv(256)
                    c.sendall(b"RESP:" + data)
                except OSError:
                    pass
        threading.Thread(target=svc_loop, daemon=True).start()

        s, t, _ch = self._session()
        port = _free_port()
        info = s.start_forward(9, port, "127.0.0.1", svc_port, direction="R")
        self.assertEqual(info["listen_port"], port)
        self.assertEqual(t.forwarded[0][:2], ("127.0.0.1", port))
        handler = t.forwarded[0][2]

        # 模拟 sshd：访问者连服务器端口 → 送来一条 forwarded-tcpip 通道
        fake_chan = FakeChannel()
        threading.Thread(target=handler, daemon=True,
                         args=(fake_chan, ("1.2.3.4", 50000),
                               ("127.0.0.1", port))).start()

        # 访问者数据 → handler 泵 → 本地目标服务
        fake_chan.outbox.append(b"PING-FROM-VISITOR")
        for _ in range(60):
            if any(b"PING-FROM-VISITOR" in bytes(c.inbox) for c in []):
                break
            time.sleep(0.05)
        # 本地服务的响应 → 隧道 → fake_chan.inbox（访问者侧收到）
        got = b""
        for _ in range(60):
            joined = b"".join(fake_chan.inbox)
            if b"PING-FROM-VISITOR" in joined:
                got = joined
                break
            time.sleep(0.05)
        self.assertIn(b"PING-FROM-VISITOR", got)
        # 停止：撤销服务器监听 + 收尾
        self.assertTrue(s.stop_forward(9))
        self.assertNotIn(9, s.forwards)

    def test_start_twice_or_bad_port_raises(self):
        s, t, _ch = self._session()
        port = _free_port()
        s.start_forward(7, port, "127.0.0.1", 5432)
        with self.assertRaises(SshError):
            s.start_forward(7, port, "127.0.0.1", 5432)    # 同 id 已在跑
        with self.assertRaises(SshError):
            s.start_forward(8, 0, "127.0.0.1", 5432)       # 端口非法
        s.stop_forward(7)

    def test_api_config_crud_and_validation(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        storage = Storage(os.path.join(tmp.name, "t.db"))
        self.addCleanup(storage.close)
        notifier = Notifier(storage)
        scheduler = Scheduler(storage, notifier, threading.Event())
        self.addCleanup(scheduler.stop)
        api = Api(storage, scheduler, notifier, self_port=8686)

        def call(method, path, body=None, query=None):
            return api.handle(method, path, query or {}, body or {})

        with self.assertRaises(Exception):
            call("POST", "/api/ssh/forward/save",
                 {"host_key": "h1", "name": "x", "listen_port": 99999,
                  "remote_host": "1.1.1.1", "remote_port": 80})
        with self.assertRaises(Exception):
            call("POST", "/api/ssh/forward/save",
                 {"host_key": "h1", "name": "x", "listen_port": 8080,
                  "remote_host": "", "remote_port": 80})
        _, d = call("POST", "/api/ssh/forward/save",
                    {"host_key": "h1", "name": "web", "listen_port": 8080,
                     "remote_host": "10.0.0.9", "remote_port": 80})
        fid = d["forwards"][0]["id"]
        call("POST", "/api/ssh/forward/save",
             {"id": fid, "host_key": "h1", "name": "web2", "listen_port": 8081,
              "remote_host": "10.0.0.9", "remote_port": 80})
        _, d = call("GET", "/api/ssh/forwards", query={"host_key": ["h1"]})
        self.assertEqual(d["forwards"][0]["name"], "web2")
        call("POST", "/api/ssh/forward/delete", {"id": fid})
        _, d = call("GET", "/api/ssh/forwards", query={"host_key": ["h1"]})
        self.assertEqual(d["forwards"], [])
