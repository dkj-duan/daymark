"""SSH 运维增强单测：批量多机只读巡检 + Docker / Systemd 服务可视化管理。

全部使用本地 Mock SSHClient / Channel，不依赖真实远端服务器。
"""
import os
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import ssh_ops, ssh_tools  # noqa: E402
from vigil.api import Api  # noqa: E402
from vigil.api.common import ApiError  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.ssh_tools import SshError, SshSession, SshSessionManager  # noqa: E402
from vigil.storage import Storage  # noqa: E402


class _FakeExecChannel:
    def __init__(self, stdout: bytes = b"", stderr: bytes = b"", exit_code: int = 0):
        self._out = stdout
        self._err = stderr
        self._code = exit_code
        self.closed = False

    def recv_ready(self):
        return bool(self._out)

    def recv(self, n):
        chunk, self._out = self._out[:n], self._out[n:]
        return chunk

    def recv_stderr_ready(self):
        return bool(self._err)

    def recv_stderr(self, n):
        chunk, self._err = self._err[:n], self._err[n:]
        return chunk

    def exit_status_ready(self):
        return True

    def recv_exit_status(self):
        return self._code

    def close(self):
        self.closed = True


class _FakeStream:
    def __init__(self, channel):
        self.channel = channel

    def close(self):
        pass


class _FakeTransport:
    def __init__(self, active=True, key_bytes=b"fake-host-key-1"):
        self._active = active
        self._key_bytes = key_bytes

    def is_active(self):
        return self._active

    def get_remote_server_key(self):
        key_bytes = self._key_bytes

        class _K:
            def asbytes(self):
                return key_bytes

        return _K()


class _FakeClient:
    def __init__(self, responder, *, active=True, key_bytes=b"fake-host-key-1"):
        self._responder = responder
        self._transport = _FakeTransport(active=active, key_bytes=key_bytes)
        self.commands: list[str] = []
        self.closed = False

    def get_transport(self):
        return self._transport

    def exec_command(self, command, timeout=None):
        self.commands.append(command)
        out, err, code = self._responder(command)
        chan = _FakeExecChannel(
            out.encode("utf-8") if isinstance(out, str) else out,
            err.encode("utf-8") if isinstance(err, str) else err,
            code,
        )
        return _FakeStream(chan), _FakeStream(chan), _FakeStream(chan)

    def close(self):
        self.closed = True


class _FakePtyChannel:
    closed = False

    def sendall(self, data):
        pass

    def close(self):
        self.closed = True


class ReadonlyGuardTest(unittest.TestCase):
    def test_allows_safe_readonly_commands(self):
        for cmd in (
            "uptime && df -h /",
            "free -m",
            "nginx -t",
            "docker ps -a",
            "systemctl is-active nginx",
            "ss -lntp | head -n 20",
        ):
            self.assertEqual(ssh_ops.validate_readonly_command(cmd), cmd)

    def test_rejects_write_danger_and_injection(self):
        for bad in (
            "",
            "   ",
            "rm -rf /tmp/test",
            "systemctl restart nginx",
            "docker stop web",
            "echo test > /tmp/a.txt",
            "uptime && $(id)",
            "cat /etc/shadow",
            "sudo df -h",
            "tail -f /var/log/syslog",
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(SshError) as ctx:
                    ssh_ops.validate_readonly_command(bad)
                self.assertEqual(ctx.exception.status, 400)


class HealthParserTest(unittest.TestCase):
    def test_healthy_machine(self):
        raw = """__DM_HOST__
web-01
__DM_LOAD__
0.42 0.35 0.28
__DM_CORES__
4
__DM_MEM__
2048 8192
__DM_DISK__
42% / 20G/50G
55% /data 55G/100G
__DM_UPTIME__
12 days, 3 hours
__DM_NGINX__
active
__DM_DOCKER__
running
running
__DM_FAILED__
"""
        m = ssh_ops.parse_health_output(raw)
        self.assertEqual(m["hostname"], "web-01")
        self.assertEqual(m["level"], "ok")
        self.assertEqual(m["cores"], 4)
        self.assertAlmostEqual(m["mem_pct"], 25.0)
        self.assertEqual(m["root_disk"]["pct"], 42)
        self.assertEqual(m["max_disk"]["mount"], "/data")
        self.assertEqual(m["nginx"], "active")
        self.assertEqual(m["docker"]["running"], 2)
        self.assertEqual(m["docker"]["total"], 2)
        self.assertEqual(m["failed_count"], 0)

    def test_crit_and_warn_escalation(self):
        raw = """__DM_HOST__
db-01
__DM_LOAD__
7.50 6.10 5.00
__DM_CORES__
4
__DM_MEM__
7800 8192
__DM_DISK__
93% / 46G/50G
__DM_UPTIME__
3 days
__DM_NGINX__
failed
__DM_DOCKER__
running
exited
__DM_FAILED__
nginx.service
"""
        m = ssh_ops.parse_health_output(raw)
        self.assertEqual(m["level"], "crit")
        self.assertEqual(m["nginx"], "failed")
        self.assertEqual(m["failed_count"], 1)
        self.assertEqual(m["docker"]["running"], 1)
        self.assertEqual(m["docker"]["total"], 2)
        self.assertTrue(any("磁盘" in a for a in m["alerts"]))
        self.assertTrue(any("Nginx" in a for a in m["alerts"]))


class ServicesParserAndGuardTest(unittest.TestCase):
    def test_parse_docker_and_systemd(self):
        raw = """__DM_DOCKER_BIN__
YES
__DM_DOCKER_PS__
a1b2c3d4e5f6\tapi-app\tmy/api:1.2\trunning\tUp 2 days\t0.0.0.0:8080->8080/tcp
f6e5d4c3b2a1\tworker\tmy/worker:1.2\trestarting\tRestarting (1) 5s ago\t
__DM_SYS_BIN__
YES
__DM_SYS_UNITS__
nginx.service loaded active running A high performance web server
broken-job.service loaded failed failed Broken background worker
dbus.service loaded active running D-Bus System Message Bus
oneshot-init.service loaded active exited One-shot init script
"""
        parsed = ssh_ops.parse_services_output(raw)
        self.assertTrue(parsed["docker"]["available"])
        self.assertEqual(parsed["docker"]["running"], 1)
        self.assertEqual(parsed["docker"]["total"], 2)
        # restarting 异常容器排在 running 前面
        self.assertEqual(parsed["docker"]["items"][0]["name"], "worker")
        self.assertTrue(parsed["systemd"]["available"])
        self.assertEqual(parsed["systemd"]["failed"], 1)
        # failed 服务排在首位
        self.assertEqual(parsed["systemd"]["items"][0]["name"], "broken-job.service")
        names = [x["name"] for x in parsed["systemd"]["items"]]
        self.assertIn("nginx.service", names)
        self.assertNotIn("oneshot-init.service", names)

    def test_parse_docker_permission_denied_and_no_systemd(self):
        raw = """__DM_DOCKER_BIN__
YES
__DM_DOCKER_PS__
permission denied while trying to connect to the Docker daemon socket
__DM_SYS_BIN__
YES
__DM_SYS_UNITS__
System has not been booted with systemd as init system (PID 1). Can't operate.
"""
        parsed = ssh_ops.parse_services_output(raw)
        self.assertTrue(parsed["docker"]["available"])
        self.assertIn("无权限", parsed["docker"]["error"])
        self.assertFalse(parsed["systemd"]["available"])
        self.assertIn("Systemd", parsed["systemd"]["error"])

    def test_target_validation_blocks_injection(self):
        for bad in ("nginx; rm -rf /", "$(id)", "a b", "../etc/passwd", ""):
            with self.assertRaises(SshError):
                ssh_ops.build_service_action("docker", bad, "restart")
            with self.assertRaises(SshError):
                ssh_ops.build_service_action("systemd", bad, "restart")

    def test_service_action_confirmation_and_danger_guard(self):
        client = _FakeClient(lambda cmd: ("restarted ok\n", "", 0))
        sess = SshSession(client=client, channel=_FakePtyChannel(), label="prod")
        sess.services_cache = {"cached": True}
        sess.services_cache_at = 9999999999.0

        # 未显式 confirm 拒绝
        with self.assertRaises(SshError):
            ssh_ops.execute_service_action(sess, "systemd", "nginx.service", "restart", confirm=False)

        # 高危操作（停止 sshd）未带 allow_danger 拒绝
        meta_ssh = ssh_ops.build_service_action("systemd", "sshd.service", "stop")
        self.assertTrue(meta_ssh["danger"])
        with self.assertRaises(SshError):
            ssh_ops.execute_service_action(sess, "systemd", "sshd.service", "stop", confirm=True, allow_danger=False)

        # 正常确认执行并清空服务缓存
        res = ssh_ops.execute_service_action(sess, "systemd", "nginx.service", "restart", confirm=True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["command"], "systemctl restart nginx.service")
        self.assertIsNone(sess.services_cache)

    def test_logs_redact_secrets_and_strip_ansi(self):
        client = _FakeClient(
            lambda cmd: ("\x1b[32mINFO\x1b[0m token=supersecret12345 started\n", "", 0)
        )
        sess = SshSession(client=client, channel=_FakePtyChannel(), label="prod")
        res = ssh_ops.fetch_service_logs(sess, "docker", "web-api", tail=9999)
        self.assertEqual(res["tail"], 500)
        self.assertNotIn("supersecret12345", res["logs"])
        self.assertIn("[已脱敏]", res["logs"])
        self.assertNotIn("\x1b[", res["logs"])


class BatchInspectAndApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.tmp, "vigil.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier)
        self.h1 = self.storage.add_ssh_host("Web-1", "10.0.0.1", 22, "root", "password", password="p1", group_name="prod")
        self.h2 = self.storage.add_ssh_host("Web-2", "10.0.0.2", 22, "root", "password", password="p2", group_name="prod")

    def tearDown(self):
        self.storage.close()

    def test_presets_endpoint(self):
        status, data = self.api.handle("GET", "/api/ssh/inspect/presets", {}, {})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        ids = [p["id"] for p in data["presets"]]
        self.assertIn("health", ids)
        self.assertIn("nginx", ids)

    def test_batch_inspect_reuses_active_session_and_dials_temp(self):
        sample_health = """__DM_HOST__
host-ok
__DM_LOAD__
0.20 0.15 0.10
__DM_CORES__
2
__DM_MEM__
512 2048
__DM_DISK__
30% / 15G/50G
__DM_UPTIME__
5 days
__DM_NGINX__
active
__DM_DOCKER__
__NO_DOCKER__
__DM_FAILED__
"""
        mgr = self.api._ssh_manager()
        active_client = _FakeClient(lambda cmd: (sample_health, "", 0))
        sess = SshSession(client=active_client, channel=_FakePtyChannel(), label="Web-1")
        sess.host_key = f"h{self.h1}"
        mgr.sessions[sess.id] = sess

        dialed_clients: list[_FakeClient] = []

        def fake_dial(**kwargs):
            c = _FakeClient(lambda cmd: (sample_health.replace("host-ok", "host-2"), "", 0))
            dialed_clients.append(c)
            return c

        with patch.object(ssh_tools, "paramiko_available", return_value=True), \
             patch.object(SshSessionManager, "_dial_client", side_effect=fake_dial):
            status, data = self.api.handle("POST", "/api/ssh/inspect/run", {}, {
                "host_ids": [self.h1, self.h2],
                "preset": "health",
            })
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["ok_count"], 2)
        by_id = {r["host_id"]: r for r in data["results"]}
        self.assertTrue(by_id[self.h1]["reused_session"])
        self.assertFalse(by_id[self.h2]["reused_session"])
        self.assertEqual(len(dialed_clients), 1)
        self.assertTrue(dialed_clients[0].closed)  # 临时连接已正确释放

    def test_batch_inspect_rejects_write_command_via_api(self):
        with patch.object(ssh_tools, "paramiko_available", return_value=True):
            with self.assertRaises(ApiError) as ctx:
                self.api.handle("POST", "/api/ssh/inspect/run", {}, {
                    "host_ids": [self.h1],
                    "command": "systemctl restart nginx",
                })
        self.assertEqual(ctx.exception.status, 400)

    def test_services_endpoints_end_to_end(self):
        probe_out = """__DM_DOCKER_BIN__
YES
__DM_DOCKER_PS__
1234567890ab\tredis\tredis:7\trunning\tUp 4 hours\t6379/tcp
__DM_SYS_BIN__
YES
__DM_SYS_UNITS__
nginx.service loaded active running Nginx HTTP Server
"""
        client = _FakeClient(lambda cmd: (
            (probe_out, "", 0) if "__DM_DOCKER_BIN__" in cmd
            else ("line1\nline2\n", "", 0) if "docker logs" in cmd
            else ("ok\n", "", 0)
        ))
        mgr = self.api._ssh_manager()
        sess = SshSession(client=client, channel=_FakePtyChannel(), label="Web-1")
        mgr.sessions[sess.id] = sess

        st, svc = self.api.handle("GET", "/api/ssh/services", {"session_id": [sess.id]}, {})
        self.assertEqual(st, 200)
        self.assertEqual(svc["docker"]["running"], 1)
        self.assertEqual(svc["systemd"]["items"][0]["short"], "nginx")

        st, logs = self.api.handle("GET", "/api/ssh/services/logs", {
            "session_id": [sess.id], "kind": ["docker"], "name": ["redis"], "tail": ["50"],
        }, {})
        self.assertEqual(st, 200)
        self.assertIn("line1", logs["logs"])

        st, chk = self.api.handle("POST", "/api/ssh/services/action/check", {}, {
            "kind": "docker", "name": "redis", "action": "restart",
        })
        self.assertEqual(st, 200)
        self.assertEqual(chk["command"], "docker restart redis")

        # 缺 confirm 拒绝
        with self.assertRaises(ApiError) as ctx:
            self.api.handle("POST", "/api/ssh/services/action", {}, {
                "session_id": sess.id, "kind": "docker", "name": "redis", "action": "restart",
            })
        self.assertEqual(ctx.exception.status, 400)

        # 带 confirm 成功
        st, act = self.api.handle("POST", "/api/ssh/services/action", {}, {
            "session_id": sess.id, "kind": "docker", "name": "redis", "action": "restart", "confirm": True,
        })
        self.assertEqual(st, 200)
        self.assertTrue(act["ok"])


if __name__ == "__main__":
    unittest.main()
