"""SSH 跨机异步大文件直传、日志尾随与远端只读搜索单元测试。"""
from __future__ import annotations

from contextlib import contextmanager
import io
import stat
import time
import unittest
from unittest import mock

from vigil import ssh_sftp_jobs
from vigil.ssh_tools import SshError


class _FakeStat:
    def __init__(self, size: int, is_dir: bool = False):
        self.st_size = size
        self.st_mode = (stat.S_IFDIR | 0o755) if is_dir else (stat.S_IFREG | 0o644)


class _FakeSftp:
    def __init__(self, files: dict[str, bytes]):
        self.files = dict(files)
        self.removed: list[str] = []

    def stat(self, path: str):
        if path not in self.files:
            raise FileNotFoundError(path)
        return _FakeStat(len(self.files[path]))

    def open(self, path: str, mode: str = "rb"):
        if "r" in mode:
            return io.BytesIO(self.files[path])
        buf = io.BytesIO()
        files = self.files

        class _Writer(io.BytesIO):
            def close(self_w):
                files[path] = self_w.getvalue()
                super().close()

        return _Writer()

    def posix_rename(self, src: str, dst: str):
        self.files[dst] = self.files.pop(src)

    def remove(self, path: str):
        self.removed.append(path)
        self.files.pop(path, None)


class _FakeSession:
    def __init__(self, sid: str, label: str, sftp: _FakeSftp):
        self.id = sid
        self.label = label
        self.sftp = sftp
        self.closed = False
        self.channel_mode = "dual"
        self.caps = {"exec": True, "sftp": True}


class _FakeManager:
    def __init__(self, sessions: dict[str, _FakeSession]):
        self._sessions = sessions

    def get(self, sid: str):
        if sid not in self._sessions:
            raise SshError(404, "not found")
        return self._sessions[sid]

    @contextmanager
    def _browse_channel(self, session: _FakeSession):
        yield session.sftp, session


class TestSshSftpJobs(unittest.TestCase):
    def test_cross_transfer_atomic_rename(self):
        payload = b"nginx-config-line\n" * 4000
        src_sftp = _FakeSftp({"/etc/nginx/nginx.conf": payload})
        dst_sftp = _FakeSftp({})
        mgr = _FakeManager({
            "s1": _FakeSession("s1", "host-a", src_sftp),
            "s2": _FakeSession("s2", "host-b", dst_sftp),
        })
        job = ssh_sftp_jobs.start_cross_transfer(mgr, "s1", "/etc/nginx/nginx.conf", "s2", "/data/conf")
        self.assertTrue(job["ok"])
        jid = job["job_id"]

        deadline = time.time() + 5.0
        st = job
        while time.time() < deadline:
            st = ssh_sftp_jobs.get_cross_transfer(jid)
            if st["status"] in ("done", "error", "cancelled"):
                break
            time.sleep(0.03)

        self.assertEqual(st["status"], "done")
        self.assertEqual(st["percent"], 100)
        self.assertEqual(dst_sftp.files.get("/data/conf/nginx.conf"), payload)
        self.assertNotIn("/data/conf/.nginx.conf.daymark-part", dst_sftp.files)

    def test_cross_transfer_rejects_same_session(self):
        s = _FakeSession("s1", "host-a", _FakeSftp({"/a": b"x"}))
        mgr = _FakeManager({"s1": s})
        with self.assertRaises(SshError):
            ssh_sftp_jobs.start_cross_transfer(mgr, "s1", "/a", "s1", "/tmp")

    def test_search_remote_files_quotes_args_and_parses_results(self):
        s = _FakeSession("s1", "host-a", _FakeSftp({}))
        mgr = _FakeManager({"s1": s})
        with mock.patch("vigil.ssh_ops._exec_session") as fake_exec:
            fake_exec.return_value = {"output": "/var/log/a.log:12:ERROR 502 bad gateway\n"}
            res = ssh_sftp_jobs.search_remote_files(mgr, "s1", "/var/log", "502; rm -rf /", mode="content")
            self.assertTrue(res["ok"])
            self.assertEqual(len(res["items"]), 1)
            self.assertEqual(res["items"][0]["line"], 12)
            called_cmd = fake_exec.call_args[0][1]
            # 确认特殊字符已通过 shlex.quote 安全包裹
            self.assertIn("'502; rm -rf /'", called_cmd)


if __name__ == "__main__":
    unittest.main()
