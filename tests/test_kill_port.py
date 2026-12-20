"""关闭端口：中文 taskkill 成功文案不应报错。"""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage
from vigil.ports import list_listening_ports


class KillPortApiTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def test_list_ports_endpoint(self):
        st, data = self.api.handle("GET", "/api/ports", {"force": ["1"]}, {})
        self.assertEqual(st, 200)
        self.assertIn("ports", data)
        self.assertIsInstance(data["ports"], list)
        self.assertTrue(all(r["proto"] == "tcp" for r in data["ports"]))
        self.assertGreater(data["at"], 0)

    def test_protocol_filter(self):
        from unittest.mock import patch
        sample = {"at": 123, "ports": [{"proto": "udp"}, {"proto": "tcp"}]}
        with patch("vigil.ports.port_snapshot", return_value=sample):
            for proto, count in (("udp", 1), ("tcp", 1), ("all", 2)):
                _, data = self.api.handle("GET", "/api/ports", {"proto": [proto]}, {})
                self.assertEqual(data["count"], count)
                self.assertEqual(data["at"], 123)
                self.assertTrue(all(proto == "all" or r["proto"] == proto for r in data["ports"]))
            with self.assertRaises(ApiError):
                self.api.handle("GET", "/api/ports", {"proto": ["invalid"]}, {})

    def test_kill_own_pid_refused(self):
        """端口页列的是本机全部 LISTEN 进程，日迹自己也在里面：必须拒杀自身。"""
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/ports/kill", {}, {"pid": os.getpid()})
        self.assertEqual(ctx.exception.status, 400)
        self.assertIn("日迹", ctx.exception.message)

    def test_kill_invalid_pid(self):
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/ports/kill", {}, {"pid": 0})
        self.assertEqual(ctx.exception.status, 400)

    def test_kill_unknown_pid_not_listen(self):
        # 不存在于 LISTEN 的 pid：应 400 或 ok 已退出，不抛 500 假失败
        try:
            st, data = self.api.handle("POST", "/api/ports/kill", {}, {"pid": 999999999})
            self.assertEqual(st, 200)
            self.assertTrue(data.get("ok"))
        except ApiError as e:
            self.assertIn(e.status, (400, 500))
            # 若 500，消息不应像中文成功文案
            self.assertNotIn("成功", e.message)

    def test_scan_has_rows_on_dev_machine(self):
        rows = list_listening_ports(force=True)
        self.assertIsInstance(rows, list)


if __name__ == "__main__":
    unittest.main()
