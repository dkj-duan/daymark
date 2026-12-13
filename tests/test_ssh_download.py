"""SSH 后台下载：目录递归展开 / 本地结构保留 / 进度与取消。

用假 SFTP（内存树）跑 SshSessionManager 的批量下载方法——不需要真服务器，
也不碰网络；重点锁住「目录能下、结构不丢、字节数对得上」这三件事。
"""
from __future__ import annotations

import os
import stat
import tempfile
import unittest
from unittest import mock

from vigil.ssh_tools import SshError, SshSessionManager


class _Attr:
    """paramiko SFTPAttributes 的最小替身。"""

    def __init__(self, name, is_dir, size=0):
        self.filename = name
        self.st_mode = (stat.S_IFDIR | 0o755) if is_dir else (stat.S_IFREG | 0o644)
        self.st_size = size


class _FakeSFTP:
    """内存文件树：{远端绝对路径: bytes} + {目录路径: None}。"""

    def __init__(self, files):
        self.files = files
        self.closed = 0

    def stat(self, path):
        if path in self.files:
            data = self.files[path]
            if data is None:
                return _Attr(os.path.basename(path), True)
            return _Attr(os.path.basename(path), False, len(data))
        raise IOError(f"no such path: {path}")

    def listdir_attr(self, path):
        prefix = path.rstrip("/") + "/"
        out, seen = [], set()
        for p, data in self.files.items():
            if not p.startswith(prefix):
                continue
            rest = p[len(prefix):]
            if not rest:
                continue
            head = rest.split("/")[0]
            if head in seen:
                continue
            seen.add(head)
            child = prefix + head
            is_dir = self.files.get(child, b"") is None
            out.append(_Attr(head, is_dir, 0 if is_dir else len(self.files[child])))
        return out

    def get(self, remote, local, callback=None):
        data = self.files[remote]
        with open(local, "wb") as f:
            f.write(data)
        if callback:
            callback(len(data), len(data))

    def close(self):
        self.closed += 1


class _FakeClient:
    def __init__(self, sftp):
        self._sftp = sftp

    def open_sftp(self):
        self._sftp = _FakeSFTP(self._sftp.files) if not hasattr(
            self._sftp, "files") else self._sftp
        return self._sftp


class _FakeSession:
    def __init__(self, sftp):
        self.client = _FakeClient(sftp)
        self.bytes_in = 0


class DownloadBatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="vigil-sftp-dl-")
        self.addCleanup(self._cleanup)

        files = {
            "/data": None,
            "/data/report.txt": b"hello world",
            "/data/logs": None,
            "/data/logs/a.log": b"aaaa",
            "/data/logs/empty": None,
            "/data/空目录": None,
        }
        self.sftp = _FakeSFTP(files)
        self.manager = SshSessionManager()
        self.session = _FakeSession(self.sftp)
        self.manager.get = lambda sid: self.session      # 绕过真实会话表

    def _cleanup(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_expand_dir_keeps_structure(self):
        items = self.manager.collect_download_items("sid", ["/data"], self.tmp)
        rels = {it["rel"] for it in items}
        self.assertIn("data/report.txt", rels)
        self.assertIn("data/logs/a.log", rels)
        # 空目录也要有占位项，否则本地会缺层
        self.assertIn("data/logs/empty", rels)
        self.assertIn("data/空目录", rels)
        total = sum(it["size"] for it in items if not it.get("is_dir"))
        self.assertEqual(total, len(b"hello world") + len(b"aaaa"))

    def test_download_dir_writes_files(self):
        updates = []
        out = self.manager.sftp_download_batch(
            "sid", ["/data"], self.tmp, on_update=updates.append)

        self.assertEqual(out["files_failed"], 0)
        self.assertFalse(out["cancelled"])
        self.assertEqual(out["bytes_done"], len(b"hello world") + len(b"aaaa"))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "data", "report.txt")))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "data", "logs", "a.log")))
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, "data", "logs", "empty")))
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, "data", "空目录")))
        # 进度必须一路涨到总量
        self.assertTrue(updates)
        self.assertEqual(updates[-1]["bytes_done"], out["bytes_done"])
        self.assertEqual(self.session.bytes_in, out["bytes_done"])

    def test_single_file_keeps_name(self):
        out = self.manager.sftp_download_batch("sid", ["/data/report.txt"], self.tmp)
        self.assertEqual(out["files_done"], 1)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "report.txt")))

    def test_same_name_not_overwritten(self):
        open(os.path.join(self.tmp, "report.txt"), "w").close()   # 已存在
        out = self.manager.sftp_download_batch("sid", ["/data/report.txt"], self.tmp)
        self.assertEqual(out["files_done"], 1)
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "report-2.txt")))

    def test_limit_is_explicit_and_inclusive(self):
        with mock.patch("vigil.ssh_tools.SSH_TRANSFER_MAX_FILES", 1):
            self.manager.collect_download_items("sid", ["/data/report.txt"], self.tmp)
            with self.assertRaises(SshError) as error:
                self.manager.collect_download_items("sid", ["/data"], self.tmp)
            self.assertEqual(error.exception.status, 413)

    def test_incomplete_download_is_not_published(self):
        def interrupted(remote, local, callback):
            with open(local, "wb") as target:
                target.write(b"x")
            raise IOError("disconnected")

        self.sftp.get = interrupted
        result = self.manager.sftp_download_batch("sid", ["/data/report.txt"], self.tmp)
        self.assertEqual(result["files_failed"], 1)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_cancel_stops_early(self):
        out = self.manager.sftp_download_batch(
            "sid", ["/data"], self.tmp, should_stop=lambda: True)
        self.assertTrue(out["cancelled"])
        self.assertEqual(out["files_done"], 0)

    def test_missing_remote_raises_404(self):
        with self.assertRaises(SshError) as ctx:
            self.manager.collect_download_items("sid", ["/nope"], self.tmp)
        self.assertEqual(ctx.exception.status, 404)


if __name__ == "__main__":
    unittest.main()
