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
        self.forwarded = []      # [(address, port, handler)]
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


class ForwardEngineTest(unittest.TestCase):

    def _session(self):
        t = FakeTransport()
        ch = FakeChannel()
        s = SshSession(FakeClient(t), ch, "test@host")
        return s, t, ch

    def test_start_forward_binds_localhost_and_pipes(self):
        s, t, ch = self._session()
        info = s.start_forward(7, 15432, "127.0.0.1", 5432)
        self.assertEqual(info["listen_port"], 15432)
        self.assertEqual(t.forwarded[0][:2], ("127.0.0.1", 15432))
        self.assertFalse(info["error"])   # 无错时为空串
        # 触发 handler：本地连进来，应开 direct-tcpip 到远端并双向泵
        handler = t.forwarded[0][2]
        local = FakeChannel()
        handler(local, ("127.0.0.1", 50000), ("127.0.0.1", 15432))
        self.assertEqual(t.direct_opened[0][0], "direct-tcpip")
        self.assertEqual(t.direct_opened[0][1], ("127.0.0.1", 5432))
        local.outbox.append(b"ping")
        import time
        for _ in range(20):
            if t.remote.inbox:
                break
            time.sleep(0.05)
        self.assertEqual(t.remote.inbox[-1], b"ping")

    def test_stop_forward_cancels(self):
        s, t, ch = self._session()
        s.start_forward(7, 15432, "127.0.0.1", 5432)
        s.stop_forward(7)
        self.assertEqual(t.cancelled[0], ("127.0.0.1", 15432))
        self.assertNotIn(7, s.forwards)

    def test_start_twice_or_bad_port_raises(self):
        s, t, ch = self._session()
        s.start_forward(7, 15432, "127.0.0.1", 5432)
        with self.assertRaises(SshError):
            s.start_forward(7, 15432, "127.0.0.1", 5432)   # 同 id 已在跑
        with self.assertRaises(SshError):
            s.start_forward(8, 0, "127.0.0.1", 5432)       # 端口非法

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
