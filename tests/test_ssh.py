"""SSH 终端 API 契约测试：主机 CRUD（凭据不回传）/ 快捷命令 / 会话校验。

不依赖真实 SSH 服务器：连接类只验证参数校验与错误路径。
"""
import importlib.util
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.ssh_tools import SshSession  # noqa: E402
from vigil.storage import Storage  # noqa: E402


class _FakeChannel:
    closed = False

    def sendall(self, data):
        pass

    def close(self):
        pass


class SshSessionOutputTest(unittest.TestCase):
    """输出缓冲的偏移算术：截断后长轮询必须继续吐新数据。

    回归：缓冲满 4MB 截断后 len(buffer) 被钉死，追赶到位的客户端
    （since == len）永远等不到新输出——表现为终端卡死、打字无回显。"""

    def _session(self):
        return SshSession(client=None, channel=_FakeChannel(), label="t")

    def test_output_offset_survives_buffer_trim(self):
        from vigil.ssh_tools import BUFFER_MAX
        s = self._session()
        chunk = 65536
        total = (BUFFER_MAX // chunk + 8) * chunk      # 明确跨过截断边界
        sent = b""
        for _ in range(total // chunk):
            sent += b"x" * chunk
            s.append(b"x" * chunk)

        # 追赶到最新（模拟前端长轮询循环）
        since, first = 0, True
        while True:
            r = s.read_since(since, wait=0.2)
            since = r["index"]
            if not r["data"]:
                break
            first = False
        self.assertFalse(first)                        # 追赶路径确实读到过数据

        # 关键断言：截断发生后，新输出仍能在等待期内送达
        s.append(b"NEW-OUTPUT")
        t0 = time.perf_counter()
        r = s.read_since(since, wait=1.0)
        self.assertLess(time.perf_counter() - t0, 0.9)
        self.assertIn(b"NEW-OUTPUT", r["data"])

        # 偏移连续性：从头回放（会话恢复路径）拿到的必须是保留窗口内的
        # 精确尾部——无重复、无错位
        since, replay = 0, b""
        while True:
            r = s.read_since(since, wait=0.1)
            if not r["data"]:
                break
            replay += r["data"]
            since = r["index"]
        expect = (sent + b"NEW-OUTPUT")[-BUFFER_MAX:]
        self.assertEqual(replay, expect)


class SshMultiOutputTest(unittest.TestCase):
    """多路复用长轮询（read_multi）：所有会话共用一条连接。

    背景：浏览器每 host 只有 6 条 HTTP/1.1 连接，每会话各挂一条长轮询
    在多台服务器时会吃光连接池，按键 POST 排队——表现为打字卡顿。"""

    def _manager_with(self, n=2):
        from vigil.ssh_tools import SshSessionManager
        m = SshSessionManager()
        sessions = []
        for _ in range(n):
            s = SshSession(client=None, channel=_FakeChannel(), label="t")
            s._activity = m.activity
            m.sessions[s.id] = s
            sessions.append(s)
        return m, sessions

    def test_multi_returns_changed_and_gone_only(self):
        m, (a, b) = self._manager_with()
        a.append(b"hello")
        r = m.read_multi({a.id: 0, b.id: 0, "ghost": 0}, wait=0.3)
        self.assertIn(a.id, r)
        self.assertEqual(r[a.id]["data"], b"hello")
        self.assertNotIn(b.id, r)          # 安静会话不返回，客户端沿用旧 since
        self.assertTrue(r["ghost"].get("gone"))

    def test_multi_wakes_on_any_session_output(self):
        m, (a, b) = self._manager_with()

        def later():
            time.sleep(0.25)
            b.append(b"WAKE")
        threading.Thread(target=later, daemon=True).start()
        t0 = time.perf_counter()
        r = m.read_multi({a.id: 0, b.id: 0}, wait=3)
        dt = time.perf_counter() - t0
        self.assertLess(dt, 2.0)           # 广播唤醒，不等满超时
        self.assertIn(b"WAKE", r[b.id]["data"])

    def test_multi_closed_and_trim_survive(self):
        from vigil.ssh_tools import BUFFER_MAX
        m, (a,) = self._manager_with(1)
        a.append(b"x" * (BUFFER_MAX + 1024))   # 跨过截断边界
        r = m.read_multi({a.id: 0}, wait=0.2)
        self.assertEqual(r[a.id]["index"], BUFFER_MAX + 1024)
        a.close()
        r = m.read_multi({a.id: r[a.id]["index"]}, wait=0.2)
        self.assertTrue(r[a.id]["closed"])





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

    def test_output_multi_route_shape(self):
        """多路复用路由：未知会话回 gone（不 500），空 sids 400。"""
        status, d = self.api.handle(
            "GET", "/api/ssh/output/multi", {"sids": ["nope"], "wait": ["0.5"]}, {})
        self.assertEqual(status, 200)
        self.assertTrue(d["sessions"]["nope"].get("gone"))
        with self.assertRaises(Exception):
            self.api.handle("GET", "/api/ssh/output/multi", {}, {})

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
