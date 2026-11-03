"""SFTP 批量上传：目录展开 / 覆盖策略 / job API 契约。

不依赖真实 SSH 服务器：用 FakeSftp 罩住 put/mkdir/stat。
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api  # noqa: E402
from vigil.api.jobs import job_get, job_put  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.ssh_tools import SshError, SshSession, SshSessionManager  # noqa: E402
from vigil.storage import Storage  # noqa: E402


class FakeSftp:
    """最小 SFTP 假实现：记录已传文件与已建目录。"""

    def __init__(self, existing=None):
        self.files: dict[str, bytes] = dict(existing or {})
        self.dirs: set[str] = set()
        self.put_calls: list[str] = []
        self.fail_names: set[str] = set()
        for p in list(self.files):
            self._ensure_parents(p)

    def _ensure_parents(self, path):
        parts = [p for p in str(path).replace("\\", "/").split("/") if p]
        acc = "" if not str(path).startswith("/") else ""
        # 简单登记路径上的父目录名（不严格区分绝对）
        cur = ""
        for part in parts[:-1]:
            cur = f"{cur}/{part}" if cur else part
            self.dirs.add(cur.lstrip("/") if False else (f"/{cur}" if str(path).startswith("/") else cur))
        if str(path).startswith("/"):
            # 至少登记 / 与逐级
            acc = ""
            for part in parts[:-1]:
                acc = f"{acc}/{part}"
                self.dirs.add(acc)

    def mkdir(self, path):
        if path in self.dirs:
            raise IOError("exists")
        self.dirs.add(path)

    def rmdir(self, path):
        if path in self.dirs:
            self.dirs.discard(path)
            return
        raise IOError("no such dir")

    def remove(self, path):
        if path in self.files:
            del self.files[path]
            return
        raise IOError("no such file")

    def stat(self, path):
        if path in self.files:
            return mock.Mock(st_size=len(self.files[path]), st_mode=0o100644)
        # 目录：dirs 里有，或是某文件的父路径
        if path in self.dirs or any(
                f.startswith(path.rstrip("/") + "/") for f in self.files):
            return mock.Mock(st_size=0, st_mode=0o040755)
        raise IOError("no such file")

    def listdir_attr(self, path):
        base = str(path).rstrip("/")
        out = []
        seen_dirs = set()
        for f in list(self.files):
            if "/" not in f.lstrip("/"):
                continue
            # 直接子文件
            rel = f
            if f.startswith(base + "/"):
                rest = f[len(base) + 1:]
            elif f.startswith(base):
                rest = f[len(base):].lstrip("/")
            else:
                # 尝试相对
                if base in ("", "."):
                    rest = f.lstrip("/")
                else:
                    continue
            if not rest:
                continue
            if "/" in rest:
                dname = rest.split("/", 1)[0]
                if dname not in seen_dirs:
                    seen_dirs.add(dname)
                    out.append(mock.Mock(
                        filename=dname, st_mode=0o040755,
                        st_size=0, st_mtime=0))
            else:
                out.append(mock.Mock(
                    filename=rest, st_mode=0o100644,
                    st_size=len(self.files[f]), st_mtime=0))
        # 已登记的直接子目录（无文件也列出）
        for d in list(self.dirs):
            d = str(d)
            if d == base:
                continue
            if base in ("", "."):
                if "/" not in d.strip("/"):
                    if d.strip("/") not in seen_dirs and d.strip("/"):
                        out.append(mock.Mock(
                            filename=d.strip("/"), st_mode=0o040755,
                            st_size=0, st_mtime=0))
                        seen_dirs.add(d.strip("/"))
                continue
            if d.startswith(base + "/"):
                rest = d[len(base) + 1:]
                if "/" not in rest and rest and rest not in seen_dirs:
                    out.append(mock.Mock(
                        filename=rest, st_mode=0o040755,
                        st_size=0, st_mtime=0))
                    seen_dirs.add(rest)
        return out

    def open(self, path, mode="r"):
        if "w" in mode:
            if path in self.files:
                raise IOError("exists")
            self.files[path] = b""
            self._ensure_parents(path)

            class _W:
                def __enter__(self_inner):
                    return self_inner

                def __exit__(self_inner, *a):
                    return False

                def write(self_inner, data):
                    self.files[path] = data

                def close(self_inner):
                    pass
            return _W()

        class _R:
            def __init__(self, data):
                self._d = data

            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *a):
                return False

            def read(self_inner, n=-1):
                return self_inner._d if n < 0 else self_inner._d[:n]

            def close(self_inner):
                pass
        return _R(self.files[path])

    def put(self, local, remote, callback=None):
        name = os.path.basename(remote)
        if name in self.fail_names or any(
                f in remote for f in self.fail_names):
            raise IOError("permission denied")
        with open(local, "rb") as f:
            data = f.read()
        if callback:
            callback(len(data) // 2, len(data))
            callback(len(data), len(data))
        self.files[remote] = data
        self.put_calls.append(remote)
        self._ensure_parents(remote)

    def close(self):
        pass


class CollectUploadItemsTest(unittest.TestCase):
    def setUp(self):
        self.mgr = SshSessionManager()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_files_and_folder_structure(self):
        root = self.tmp.name
        f1 = os.path.join(root, "a.txt")
        with open(f1, "w", encoding="utf-8") as fh:
            fh.write("hello")
        folder = os.path.join(root, "docs")
        os.makedirs(os.path.join(folder, "sub"), exist_ok=True)
        with open(os.path.join(folder, "readme.md"), "w", encoding="utf-8") as fh:
            fh.write("# t")
        with open(os.path.join(folder, "sub", "x.py"), "w", encoding="utf-8") as fh:
            fh.write("x")

        items = self.mgr.collect_upload_items(
            [f1, folder], "/var/www")
        rels = sorted(it["remote_rel"] for it in items)
        self.assertEqual(rels, [
            "a.txt",
            "docs/readme.md",
            "docs/sub/x.py",
        ])
        self.assertTrue(all(it["size"] >= 0 for it in items))

    def test_skip_missing_and_junk_dirs(self):
        folder = os.path.join(self.tmp.name, "proj")
        os.makedirs(os.path.join(folder, ".git"), exist_ok=True)
        os.makedirs(os.path.join(folder, "src"), exist_ok=True)
        with open(os.path.join(folder, ".git", "cfg"), "w") as fh:
            fh.write("x")
        with open(os.path.join(folder, "src", "main.py"), "w") as fh:
            fh.write("m")
        items = self.mgr.collect_upload_items(
            [folder, os.path.join(self.tmp.name, "nope.txt")], "/tmp")
        self.assertEqual([it["remote_rel"] for it in items],
                         ["proj/src/main.py"])


class SftpUploadModesTest(unittest.TestCase):
    def setUp(self):
        self.mgr = SshSessionManager()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.local = os.path.join(self.tmp.name, "up.txt")
        with open(self.local, "w", encoding="utf-8") as fh:
            fh.write("payload")
        self.session = SshSession(client=mock.Mock(), channel=mock.Mock(),
                                  label="t")
        self.fake = FakeSftp(existing={"/data/up.txt": b"old"})
        self.session.client.exec_command.return_value = (
            None, mock.Mock(read=lambda: b"/data\n"), None)
        self.mgr.sessions[self.session.id] = self.session

    def _upload(self, **kw):
        with mock.patch.object(
                SshSessionManager, "_sftp", return_value=self.fake):
            return self.mgr.sftp_upload(
                self.session.id, self.local, "/data", **kw)

    def test_overwrite_replaces(self):
        r = self._upload(mode="overwrite")
        self.assertFalse(r["skipped"])
        self.assertEqual(self.fake.files["/data/up.txt"], b"payload")

    def test_skip_keeps_old(self):
        r = self._upload(mode="skip")
        self.assertTrue(r["skipped"])
        self.assertEqual(self.fake.files["/data/up.txt"], b"old")

    def test_rename_avoids_collision(self):
        r = self._upload(mode="rename")
        self.assertFalse(r["skipped"])
        self.assertEqual(r["remote_path"], "/data/up-1.txt")
        self.assertEqual(self.fake.files["/data/up-1.txt"], b"payload")
        self.assertEqual(self.fake.files["/data/up.txt"], b"old")

    def test_progress_and_cancel(self):
        seen = []
        stop = {"on": False}

        def cb(sent, total):
            seen.append((sent, total))
            stop["on"] = True   # 第一拍后要求取消

        with mock.patch.object(
                SshSessionManager, "_sftp", return_value=self.fake):
            with self.assertRaises(SshError) as ctx:
                self.mgr.sftp_upload(
                    self.session.id, self.local, "/data",
                    mode="overwrite",
                    on_progress=lambda s, t: cb(s, t),
                    should_stop=lambda: stop["on"])
        # put 的 callback 里 should_stop 为 True → 499
        self.assertEqual(ctx.exception.status, 499)


class SftpMkdirTouchDeleteTest(unittest.TestCase):
    """右键新建 / 删除：名称校验 + 创建 + 递归删除。"""

    def setUp(self):
        self.mgr = SshSessionManager()
        self.session = SshSession(client=mock.Mock(), channel=mock.Mock(),
                                  label="t")
        self.fake = FakeSftp()
        self.mgr.sessions[self.session.id] = self.session
        self.patcher = mock.patch.object(
            SshSessionManager, "_sftp", return_value=self.fake)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_mkdir_and_touch(self):
        r = self.mgr.sftp_mkdir(self.session.id, "/home", "assets")
        self.assertEqual(r["path"], "/home/assets")
        self.assertIn("/home/assets", self.fake.dirs)

        r2 = self.mgr.sftp_touch(self.session.id, "/home", "a.txt")
        self.assertEqual(r2["path"], "/home/a.txt")
        self.assertIn("/home/a.txt", self.fake.files)

        with self.assertRaises(SshError) as ctx:
            self.mgr.sftp_touch(self.session.id, "/home", "a.txt")
        self.assertEqual(ctx.exception.status, 409)

    def test_safe_name_rejects_traversal(self):
        for bad in ("", "..", ".", "a/b", "a\\b", "x" * 300):
            with self.assertRaises(SshError):
                self.mgr._sftp_safe_name(bad)

    def test_delete_file_and_recursive_dir(self):
        self.fake.files["/proj/readme.md"] = b"x"
        self.fake.files["/proj/sub/deep.py"] = b"y"
        self.fake.dirs.update({"/proj", "/proj/sub"})
        self.fake._ensure_parents("/proj/sub/deep.py")

        r = self.mgr.sftp_delete(self.session.id, "/proj/readme.md")
        self.assertFalse(r["is_dir"])
        self.assertNotIn("/proj/readme.md", self.fake.files)

        r2 = self.mgr.sftp_delete(self.session.id, "/proj")
        self.assertTrue(r2["is_dir"])
        self.assertGreaterEqual(r2["removed"], 2)
        self.assertNotIn("/proj/sub/deep.py", self.fake.files)

    def test_delete_refuses_root(self):
        with self.assertRaises(SshError):
            self.mgr.sftp_delete(self.session.id, "/")
        with self.assertRaises(SshError):
            self.mgr.sftp_delete(self.session.id, "/etc")
        with self.assertRaises(SshError):
            self.mgr.sftp_delete(self.session.id, "/usr/bin")


class SshSftpFsApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier,
                                   threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier,
                       self_port=8686)
        self.mgr = self.api._ssh_manager()
        self.session = SshSession(client=mock.Mock(), channel=mock.Mock(),
                                  label="t")
        self.mgr.sessions[self.session.id] = self.session
        self.fake = FakeSftp()
        patcher = mock.patch.object(
            SshSessionManager, "_sftp", return_value=self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.mgr.close_all()
        self.scheduler.stop()
        self.storage.close()
        self.tmp.cleanup()

    def test_mkdir_touch_delete_routes(self):
        sid = self.session.id
        st, d = self.api.handle("POST", "/api/ssh/sftp/mkdir", {}, {
            "session_id": sid, "parent": "/data", "name": "newdir"})
        self.assertEqual(st, 200)
        self.assertEqual(d["path"], "/data/newdir")

        st, d = self.api.handle("POST", "/api/ssh/sftp/touch", {}, {
            "session_id": sid, "parent": "/data", "name": "n.txt"})
        self.assertEqual(st, 200)

        st, d = self.api.handle("POST", "/api/ssh/sftp/delete", {}, {
            "session_id": sid, "remote_path": "/data/n.txt"})
        self.assertEqual(st, 200)
        self.assertFalse(d["is_dir"])

        with self.assertRaises(Exception):
            self.api.handle("POST", "/api/ssh/sftp/delete", {}, {
                "session_id": sid, "remote_path": ""})


class SftpRenameChmodTest(unittest.TestCase):
    def setUp(self):
        self.mgr = SshSessionManager()
        self.session = SshSession(client=mock.Mock(), channel=mock.Mock(),
                                  label="t")
        self.fake = FakeSftp(existing={
            "/data/old.txt": b"x",
            "/data/sub/a.py": b"y",
        })
        self.fake.dirs.update({"/data", "/data/sub"})
        self.fake._ensure_parents("/data/sub/a.py")
        self.fake.modes = {}
        self.fake.chmod = lambda path, mode: self.fake.modes.__setitem__(
            path, mode)

        def _rename(old, new):
            if old in self.fake.files:
                self.fake.files[new] = self.fake.files.pop(old)
            else:
                raise IOError("no such file")
        self.fake.posix_rename = _rename
        self.fake.rename = _rename
        # stat 对目录返回 dir 模式
        orig_stat = self.fake.stat

        def stat(path):
            if path in self.fake.dirs or path == "/data":
                return mock.Mock(st_size=0, st_mode=0o040755, st_mtime=0)
            return orig_stat(path)
        self.fake.stat = stat

        self.mgr.sessions[self.session.id] = self.session
        self.patcher = mock.patch.object(
            SshSessionManager, "_sftp", return_value=self.fake)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def test_rename(self):
        r = self.mgr.sftp_rename(self.session.id, "/data/old.txt", "new.txt")
        self.assertEqual(r["path"], "/data/new.txt")
        self.assertIn("/data/new.txt", self.fake.files)
        self.assertNotIn("/data/old.txt", self.fake.files)

    def test_rename_rejects_slash(self):
        with self.assertRaises(SshError):
            self.mgr.sftp_rename(self.session.id, "/data/old.txt", "a/b")

    def test_chmod_recursive_files_only(self):
        r = self.mgr.sftp_chmod(
            self.session.id, "/data", 0o755,
            recursive=True, apply_to="files")
        self.assertTrue(r["recursive"])
        self.assertGreaterEqual(r["changed"], 1)
        # 自身是目录，files-only 不改；子文件 a.py 应改
        self.assertNotIn("/data", self.fake.modes)
        self.assertEqual(self.fake.modes.get("/data/sub/a.py"), 0o755)

    def test_mode_int_parsing(self):
        self.assertEqual(SshSessionManager._mode_int("755"), 0o755)
        self.assertEqual(SshSessionManager._mode_int("0o644"), 0o644)
        self.assertEqual(SshSessionManager._mode_int(493), 0o755)
        with self.assertRaises(SshError):
            SshSessionManager._mode_int("99999")


class SshSftpUploadApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier,
                                   threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier,
                       self_port=8686)
        self.local = os.path.join(self.tmp.name, "hello.txt")
        with open(self.local, "w", encoding="utf-8") as fh:
            fh.write("hi")
        # 假会话
        self.mgr = self.api._ssh_manager()
        self.session = SshSession(client=mock.Mock(), channel=mock.Mock(),
                                  label="t")
        self.session.client.exec_command.return_value = (
            None, mock.Mock(read=lambda: b"/data\n"), None)
        self.mgr.sessions[self.session.id] = self.session
        self.fake = FakeSftp()
        patcher = mock.patch.object(
            SshSessionManager, "_sftp", return_value=self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.mgr.close_all()
        self.scheduler.stop()
        self.storage.close()
        self.tmp.cleanup()

    def test_upload_job_lifecycle(self):
        status, d = self.api.handle(
            "POST", "/api/ssh/sftp/upload", {}, {
                "session_id": self.session.id,
                "paths": [self.local],
                "remote_dir": "/data",
                "mode": "overwrite",
            })
        self.assertEqual(status, 200)
        job_id = d["job_id"]
        self.assertEqual(d["files_total"], 1)

        # 等 worker 跑完
        deadline = time.time() + 5
        snap = None
        while time.time() < deadline:
            _, snap = self.api.handle(
                "GET", "/api/ssh/sftp/upload/status",
                {"job_id": [job_id]}, {})
            if snap.get("status") in ("done", "error", "cancelled"):
                break
            time.sleep(0.05)
        self.assertEqual(snap["status"], "done", snap)
        self.assertEqual(snap["files_done"], 1)
        self.assertIn("/data/hello.txt", self.fake.files)
        # 敏感字段不回传
        self.assertNotIn("cancel", snap)
        self.assertNotIn("thread", snap)

    def test_upload_requires_paths(self):
        with self.assertRaises(Exception):
            self.api.handle("POST", "/api/ssh/sftp/upload", {}, {
                "session_id": self.session.id,
            })

    def test_cancel_endpoint_sets_flag(self):
        # 直接塞一个 running job 测 cancel 旗标
        flag = {"on": False}
        job_put("canceltest1", {
            "status": "running", "started": time.time(),
            "cancel": flag, "thread": None,
        })
        status, d = self.api.handle(
            "POST", "/api/ssh/sftp/upload/cancel", {},
            {"job_id": "canceltest1"})
        self.assertEqual(status, 200)
        self.assertTrue(flag["on"])
        job = job_get("canceltest1")
        self.assertTrue(job["cancel"]["on"])


if __name__ == "__main__":
    unittest.main()
