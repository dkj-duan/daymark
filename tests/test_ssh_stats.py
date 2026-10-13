"""SSH 连接统计测试：字节计数、延迟环形缓冲、stats API 形状。"""
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.ssh_tools import SshSession  # noqa: E402
from vigil.storage import Storage  # noqa: E402


class FakeChannel:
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
    def is_active(self):
        return True

    def request_port_forward(self, address, port, handler=None):
        return port

    def cancel_port_forward(self, address, port):
        pass

    def open_channel(self, kind, dest_addr, src_addr=None):
        return FakeChannel()


class _FakeStdout:
    def __init__(self, data):
        self._d = data

    def read(self):
        return self._d


class FakeClient:
    def __init__(self, transport):
        self._t = transport

    def get_transport(self):
        return self._t

    def exec_command(self, cmd, timeout=None):
        # 真实踩过：awk 大数打成科学计数法（7.91356e+10），int() 直接崩
        out = ("host\nOS X\n6.0.0\n2 days\n8\n100/200\n20/100\n"
               "0.5 0.5 0.5\n5.0\n10/20\n7.91356e+10 8.02313e+10\n")
        return None, _FakeStdout(out.encode("utf-8")), None


class StatsTest(unittest.TestCase):

    def _session(self):
        ch = FakeChannel()
        return SshSession(FakeClient(FakeTransport()), ch, "u@h")

    def test_byte_counters(self):
        s = self._session()
        s.append(b"12345")            # 远端 → 本地 = bytes_in
        s.append(b"6789")
        self.assertEqual(s.bytes_in, 9)
        s.send("abc")                 # 本地 → 远端 = bytes_out（utf-8 编码后）
        self.assertEqual(s.bytes_out, 3)

    def test_latency_ring_max_60_and_null(self):
        s = self._session()
        s.probe_latency(force=True)
        self.assertEqual(len(s.latency), 1)
        self.assertIn("t", s.latency[0])
        self.assertIn("ms", s.latency[0])
        for _ in range(70):
            s.probe_latency(force=True)
        self.assertEqual(len(s.latency), 60)   # 环形上限

    def test_probe_latency_is_lazy(self):
        s = self._session()
        calls = []
        orig = s._probe_once
        s._probe_once = lambda: calls.append(1) or orig()
        s.probe_latency()                 # 首次探测
        s.probe_latency()                 # 15s 内：跳过
        self.assertEqual(len(calls), 1)
        s.latency[-1]["t"] -= 20000       # 伪造 20s 前
        s.probe_latency()
        self.assertEqual(len(calls), 2)

    def test_stats_api_shape(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        storage = Storage(os.path.join(tmp.name, "t.db"))
        self.addCleanup(storage.close)
        notifier = Notifier(storage)
        scheduler = Scheduler(storage, notifier, threading.Event())
        self.addCleanup(scheduler.stop)
        api = Api(storage, scheduler, notifier, self_port=8686)
        manager = api._ssh_manager()
        ch = FakeChannel()
        s = SshSession(FakeClient(FakeTransport()), ch, "u@h")
        manager.sessions[s.id] = s
        s.append(b"hello")
        s.send("xy")
        s.probe_latency(force=True)
        status, d = api.handle("GET", "/api/ssh/stats",
                               {"session_id": [s.id]}, {})
        self.assertEqual(status, 200)
        self.assertEqual(d["bytes_in"], 5)
        self.assertEqual(d["bytes_out"], 2)
        self.assertIsInstance(d["uptime_ms"], int)
        self.assertEqual(len(d["latency"]), 1)
        with self.assertRaises(Exception):
            api.handle("GET", "/api/ssh/stats", {"session_id": ["nope"]}, {})

    def test_server_info_sci_notation_counters(self):
        """awk 大数打成科学计数法（7.91356e+10）不能让 /api/ssh/info 崩掉。"""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        storage = Storage(os.path.join(tmp.name, "t.db"))
        self.addCleanup(storage.close)
        notifier = Notifier(storage)
        scheduler = Scheduler(storage, notifier, threading.Event())
        self.addCleanup(scheduler.stop)
        api = Api(storage, scheduler, notifier, self_port=8686)
        manager = api._ssh_manager()
        s = SshSession(FakeClient(FakeTransport()), FakeChannel(), "u@h")
        manager.sessions[s.id] = s
        status, d = api.handle("GET", "/api/ssh/info",
                               {"session_id": [s.id], "force": ["1"]}, {})
        self.assertEqual(status, 200)
        self.assertEqual(d["net_rx"], 79135600000)     # 7.91356e+10 → int
        self.assertEqual(d["net_tx"], 80231300000)
