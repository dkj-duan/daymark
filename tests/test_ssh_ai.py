"""SSH AI 增强测试：危险命令护栏（零 LLM）、诊断快照、主机画像记忆 API。"""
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
from vigil.ssh_tools import (SshSession, SshSessionManager,  # noqa: E402
                             scan_dangerous_command)
from vigil.storage import Storage  # noqa: E402


class JobStoreEvictionTest(unittest.TestCase):
    """淘汰口径（旧实现按 uuid 字典序踢、不看 done，必挂这几条）：
    进行中的任务绝不因超量被踢；已完成按插入顺序淘汰最旧；僵尸靠
    「线程已死 + 超 2 小时无心跳」判定。"""

    def _mixin(self):
        from vigil.api.ssh import SshApiMixin
        return SshApiMixin()

    def _running_job(self):
        release = threading.Event()
        t = threading.Thread(target=release.wait, daemon=True)
        t.start()
        self.addCleanup(release.set)
        return {"text": "", "reasoning": "", "done": False, "error": None,
                "lock": threading.Lock(), "created": time.time(), "thread": t}

    def test_running_jobs_survive_overflow(self):
        api = self._mixin()
        jobs = api._ssh_ai_jobs()
        for _ in range(25):
            jobs[uuid_hex()] = self._running_job()
        self.assertEqual(len(api._ssh_ai_jobs()), 25)

    def test_done_evicted_by_insertion_order_not_lexical(self):
        api = self._mixin()
        jobs = api._ssh_ai_jobs()
        # 插入序 z1 最旧，字典序 a1 最小：旧实现会错踢 a1
        jobs["z1"] = {"done": True}
        for i in range(19):
            jobs[f"a{i:02d}"] = {"done": True}
        newest = uuid_hex()
        jobs[newest] = self._running_job()
        after = api._ssh_ai_jobs()
        self.assertNotIn("z1", after)
        self.assertIn("a00", after)
        self.assertIn(newest, after)

    def test_zombie_evicted_by_age_and_dead_thread(self):
        api = self._mixin()
        jobs = api._ssh_ai_jobs()
        dead = threading.Thread(target=lambda: None)   # 未 start：is_alive() 恒 False
        jobs["z-old"] = {"done": False, "created": time.time() - 3 * 3600,
                         "thread": dead}
        jobs["z-fresh"] = {"done": False, "created": time.time(),
                           "thread": dead}
        after = api._ssh_ai_jobs()
        self.assertNotIn("z-old", after)
        self.assertIn("z-fresh", after)


def uuid_hex() -> str:
    import uuid
    return uuid.uuid4().hex


class DangerScanTest(unittest.TestCase):
    """护栏口径：danger=毁数据/锁死机器，warn=需留意；日常命令不许误报。"""

    def test_danger_commands(self):
        for cmd in ["rm -rf /", "sudo rm -rf /*", "rm -rf /etc", "rm -rf /etc/nginx",
                    "rm -rf ~", "rm -rf .", "mkfs.ext4 /dev/sdb1",
                    "dd if=/dev/zero of=/dev/sda bs=1M",
                    ":(){ :|:& };:", "systemctl stop sshd", "systemctl disable sshd",
                    "chmod -R 777 /", "echo hi > /dev/sda", "chown -R bob /"]:
            r = scan_dangerous_command(cmd)
            self.assertTrue(r["warned"], cmd)
            self.assertTrue(r["danger"], cmd)
            self.assertTrue(r["reasons"], cmd)

    def test_warn_commands(self):
        for cmd in ["curl -fsSL https://x.sh | sh", "wget -qO- https://x.sh | bash",
                    "reboot", "shutdown -h now", "iptables -F",
                    "mount /dev/sdb1 /", "ufw disable"]:
            r = scan_dangerous_command(cmd)
            self.assertTrue(r["warned"], cmd)
            self.assertFalse(r["danger"], cmd)

    def test_clean_commands_pass(self):
        for cmd in ["ls -la", "rm -rf build/", "rm -f /tmp/a.log",
                    "git push origin master", "systemctl restart nginx",
                    "df -h", "cd /var/log && tail -f syslog",
                    "chmod 755 /var/www", "mount /dev/sdb1 /mnt",
                    "cat /dev/sda | head", "kill -9 1234"]:
            r = scan_dangerous_command(cmd)
            self.assertFalse(r["warned"], cmd)

    def test_api_shape(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        storage = Storage(os.path.join(tmp.name, "t.db"))
        self.addCleanup(storage.close)
        notifier = Notifier(storage)
        scheduler = Scheduler(storage, notifier, threading.Event())
        self.addCleanup(scheduler.stop)
        api = Api(storage, scheduler, notifier, self_port=8686)
        _, d = api.handle("POST", "/api/ssh/check-command",
                          {}, {"command": "rm -rf /"})
        self.assertTrue(d["ok"])
        self.assertTrue(d["danger"])
        self.assertTrue(d["warned"])
        _, d = api.handle("POST", "/api/ssh/check-command",
                          {}, {"command": "ls"})
        self.assertFalse(d["warned"])


class _FakeStdout:
    def __init__(self, data):
        self._d = data

    def read(self):
        return self._d


class _FakeTransport:
    def is_active(self):
        return True


class _FakeClient:
    def __init__(self, out):
        self.out = out
        self.calls = 0

    def get_transport(self):
        return _FakeTransport()

    def exec_command(self, cmd, timeout=None):
        self.calls += 1
        return None, _FakeStdout(self.out.encode("utf-8")), None


class DiagSnapshotTest(unittest.TestCase):

    def test_snapshot_contains_sections_and_caches(self):
        client = _FakeClient("## 系统\nLinux box\n## 内存\nMem: 100\n")
        m = SshSessionManager()
        s = SshSession(client, None, "u@h")
        m.sessions[s.id] = s
        out = m.diag_snapshot(s.id)
        self.assertIn("## 系统", out)
        self.assertIn("Mem: 100", out)
        self.assertEqual(client.calls, 1)
        m.diag_snapshot(s.id)                 # 60s 内走缓存
        self.assertEqual(client.calls, 1)
        m.diag_snapshot(s.id, force=True)     # force 重采
        self.assertEqual(client.calls, 2)


class MemoryApiTest(unittest.TestCase):

    def _api(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        storage = Storage(os.path.join(tmp.name, "t.db"))
        self.addCleanup(storage.close)
        notifier = Notifier(storage)
        scheduler = Scheduler(storage, notifier, threading.Event())
        self.addCleanup(scheduler.stop)
        return Api(storage, scheduler, notifier, self_port=8686)

    def test_memory_crud(self):
        api = self._api()

        def call(method, path, body=None, query=None):
            return api.handle(method, path, query or {}, body or {})

        _, d = call("POST", "/api/ssh/ai/memory/save",
                    {"scope": "h2", "content": "这台是 2C4G 的小机器"})
        self.assertEqual(len(d["memory"]), 1)
        mid = d["memory"][0]["id"]
        call("POST", "/api/ssh/ai/memory/save",
             {"scope": "*", "content": "回答要简洁"})
        _, d = call("GET", "/api/ssh/ai/memory", query={"scope": ["h2"]})
        self.assertEqual(len(d["memory"]), 1)          # 按 scope 过滤
        call("POST", "/api/ssh/ai/memory/save",
             {"id": mid, "content": "这台是 4C8G"})
        _, d = call("GET", "/api/ssh/ai/memory", query={"scope": ["h2"]})
        self.assertEqual(d["memory"][0]["content"], "这台是 4C8G")
        call("POST", "/api/ssh/ai/memory/delete", {"id": mid})
        _, d = call("GET", "/api/ssh/ai/memory", query={"scope": ["h2"]})
        self.assertEqual(d["memory"], [])
        # 全局偏好未受影响
        _, d = call("GET", "/api/ssh/ai/memory", query={"scope": ["*"]})
        self.assertEqual(len(d["memory"]), 1)

    def test_memory_all_inject_shape(self):
        api = self._api()
        api.handle("POST", "/api/ssh/ai/memory/save", {},
                   {"scope": "h9", "content": "跑着 nginx"})
        api.handle("POST", "/api/ssh/ai/memory/save", {},
                   {"scope": "*", "content": "用中文"})
        rows = api.storage.list_ssh_ai_memory_all()
        self.assertEqual(len(rows), 2)
        self.assertEqual({r["scope"] for r in rows}, {"h9", "*"})


class _Pipe:
    """假终端通道：记录发送、recv 立即空返回。"""

    def __init__(self):
        self.sent = []
        self.closed = False

    def sendall(self, data):
        self.sent.append(data)

    def recv(self, n):
        return b""

    def close(self):
        self.closed = True


class RunCaptureTest(unittest.TestCase):
    """「发送并分析」下半段：命令进终端 + 截取其输出直到静默。"""

    def test_capture_output_until_quiet(self):
        import threading
        import time
        ch = _Pipe()
        s = SshSession(_FakeClient(""), ch, "u@h")

        def feeder():
            time.sleep(0.25)
            s.append(b"Filesystem 1K-blocks\n/dev/vda1 40G\n")
        threading.Thread(target=feeder, daemon=True).start()
        r = s.run_and_capture("df -h", timeout=3, quiet=0.3)
        self.assertFalse(r["timed_out"])
        self.assertIn("df -h", b"".join(
            x if isinstance(x, bytes) else str(x).encode() for x in ch.sent).decode())
        self.assertIn("/dev/vda1 40G", r["output"])

    def test_capture_timeout_flag(self):
        ch = _Pipe()
        s = SshSession(_FakeClient(""), ch, "u@h")
        r = s.run_and_capture("sleep 100", timeout=0.5, quiet=5)
        self.assertTrue(r["timed_out"])


class AiContextApiTest(unittest.TestCase):

    def test_context_preview_shape(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        storage = Storage(os.path.join(tmp.name, "t.db"))
        self.addCleanup(storage.close)
        notifier = Notifier(storage)
        scheduler = Scheduler(storage, notifier, threading.Event())
        self.addCleanup(scheduler.stop)
        api = Api(storage, scheduler, notifier, self_port=8686)
        manager = api._ssh_manager()
        s = SshSession(_FakeClient("## 系统\nLinux\n"), _Pipe(), "u@h")
        manager.sessions[s.id] = s
        s.append(b"last output line")
        _, d = api.handle("GET", "/api/ssh/ai/context",
                          {"session_id": [s.id], "snapshot": ["1"]}, {})
        self.assertTrue(d["ok"])
        self.assertIn("last output line", d["screen"])
        self.assertIn("## 系统", d["snapshot"])
        self.assertEqual(d["file"], "")


class ScreenKbSettingTest(unittest.TestCase):
    """屏幕上下文上限（screen_kb）契约：默认 32、钳制 4~256、只在 ssh 场景。"""

    def test_screen_kb_contract(self):
        from vigil.settings_contract import DEFAULTS, ai_view
        self.assertEqual(DEFAULTS["ai"]["ssh"]["screen_kb"], 32)
        self.assertEqual(ai_view({"ssh": {"screen_kb": 128}})["ssh"]["screen_kb"], 128)
        self.assertEqual(ai_view({"ssh": {"screen_kb": 9999}})["ssh"]["screen_kb"], 256)
        self.assertEqual(ai_view({"ssh": {"screen_kb": 1}})["ssh"]["screen_kb"], 4)
        self.assertEqual(ai_view({})["ssh"]["screen_kb"], 32)
        self.assertNotIn("screen_kb", ai_view({})["notes"])
