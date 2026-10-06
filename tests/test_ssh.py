"""SSH 终端 API 契约测试：主机 CRUD（凭据不回传）/ 快捷命令 / 会话校验。

不依赖真实 SSH 服务器：连接类只验证参数校验与错误路径。
"""
import importlib.util
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.storage import Storage  # noqa: E402


class SshApiTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        manager = getattr(self.api, "_ssh_sessions", None)
        if manager is not None:
            manager.close_all()
        self.scheduler.stop()
        self.storage.close()
        self.tmp.cleanup()

    def _call(self, method, path, body=None):
        return self.api.handle(method, path, {}, body or {})

    def test_host_crud_and_credential_masking(self):
        status, d = self._call("POST", "/api/ssh/host/save", {
            "name": "生产机", "host": "10.0.0.8", "port": 2222,
            "username": "deploy", "auth_type": "password",
            "password": "sup3r-secret",
        })
        self.assertEqual(status, 200)
        self.assertEqual(len(d["hosts"]), 1)
        row = d["hosts"][0]
        # 凭据只给 has_* 标记，明文永不回传
        self.assertTrue(row["has_password"])
        self.assertNotIn("password", row)
        self.assertNotIn("sup3r-secret", str(d))

        # 编辑：密码留空 = 保留原密码
        self._call("POST", "/api/ssh/host/save", {
            "id": row["id"], "name": "生产机-改名", "host": "10.0.0.8",
            "port": 2222, "username": "deploy", "auth_type": "password",
        })
        _, hosts = self._call("GET", "/api/ssh/hosts")
        self.assertEqual(hosts["hosts"][0]["name"], "生产机-改名")
        self.assertTrue(hosts["hosts"][0]["has_password"])

        # 删除
        status, d = self._call("POST", "/api/ssh/host/delete",
                               {"id": row["id"]})
        self.assertTrue(d["hosts"] == [])

    def test_host_validation(self):
        with self.assertRaises(Exception):
            self._call("POST", "/api/ssh/host/save", {"host": ""})
        with self.assertRaises(Exception):
            self._call("POST", "/api/ssh/host/save",
                       {"host": "x", "port": 99999})
        with self.assertRaises(Exception):
            self._call("POST", "/api/ssh/host/delete", {"id": 999})

    def test_connect_requires_fields(self):
        with self.assertRaises(Exception):
            self._call("POST", "/api/ssh/connect", {"host": ""})

    def test_connect_unreachable_is_502(self):
        if importlib.util.find_spec("paramiko") is None:
            self.skipTest("未安装 paramiko")
        with self.assertRaises(Exception) as ctx:
            self._call("POST", "/api/ssh/connect", {
                "host": "127.0.0.1", "port": 1, "username": "u",
                "auth_type": "password", "password": "x",
            })
        self.assertIn("502", str(getattr(ctx.exception, "status", "")) + "")

    def test_output_unknown_session_404(self):
        with self.assertRaises(Exception):
            self.api.handle("GET", "/api/ssh/output",
                            {"session_id": ["missing"]}, {})

    def test_status_endpoint(self):
        status, d = self._call("POST", "/api/ssh/install", {})
        self.assertEqual(status, 200)

    def test_ai_endpoint_validation(self):
        """AI 端点：空问题 400；未配置 Key 返回引导任务（不抛 500）。"""
        with self.assertRaises(Exception):
            self._call("POST", "/api/ssh/ai", {"prompt": ""})
        with self.assertRaises(Exception) as ctx:
            self._call("POST", "/api/ssh/ai", {"prompt": "磁盘满了"})
        self.assertIn("API Key", str(getattr(ctx.exception, "message", "")
                                     or ctx.exception))

    def test_snips_crud(self):
        status, d = self._call("POST", "/api/ssh/snip/save",
                               {"name": "查磁盘", "command": "df -h"})
        self.assertEqual(len(d["snips"]), 1)
        status, d = self._call("POST", "/api/ssh/snip/save",
                               {"id": d["snips"][0]["id"],
                                "name": "查磁盘2", "command": "df -h"})
        self.assertEqual(d["snips"][0]["name"], "查磁盘2")
        status, d = self._call("POST", "/api/ssh/snip/delete",
                               {"id": d["snips"][0]["id"]})
        self.assertEqual(d["snips"], [])
        with self.assertRaises(Exception):
            self._call("POST", "/api/ssh/snip/save", {"name": "", "command": ""})


if __name__ == "__main__":
    unittest.main()
