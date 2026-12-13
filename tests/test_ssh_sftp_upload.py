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
from http.client import HTTPConnection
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
        self.mtimes: dict[str, int] = {}
        self.modes: dict[str, int] = {}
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
            return mock.Mock(st_size=len(self.files[path]), st_mode=0o100644,
                             st_mtime=self.mtimes.get(path, 0))
        # 目录：dirs 里有，或是某文件的父路径
        if path in self.dirs or any(
                f.startswith(path.rstrip("/") + "/") for f in self.files):
            return mock.Mock(st_size=0, st_mode=0o040755, st_mtime=0)
        raise IOError("no such file")

    def chmod(self, path, mode):
        self.modes[path] = mode

    def _move(self, old, new):
        if old in self.files:
            self.files[new] = self.files.pop(old)
            self._ensure_parents(new)
            if old in self.modes:
                self.modes[new] = self.modes.pop(old)
            if old in self.mtimes:
                self.mtimes[new] = self.mtimes.pop(old)
            return
        raise IOError("no such file")

    def posix_rename(self, old, new):
        self._move(old, new)

    def rename(self, old, new):
        self._move(old, new)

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

    def put(self, local, remote, callback=None, confirm=True):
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

    def test_partial_put_does_not_damage_existing_file(self):
        def interrupt(local, remote, **kwargs):
            self.fake.files[remote] = b"p"
            raise IOError("disconnected")

        self.fake.put = interrupt
        with self.assertRaises(SshError):
            self._upload(mode="overwrite")
        self.assertEqual(self.fake.files, {"/data/up.txt": b"old"})

    def test_close_releases_connections_once(self):
        self.session.browse_client = browser = mock.Mock()
        self.session.close()
        self.session.close()
        browser.close.assert_called_once()
        self.session.client.close.assert_called_once()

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

    def test_join_explicit_root_keeps_create_target_at_root(self):
        self.assertEqual(self.mgr._sftp_join("/", "config.yml"), "/config.yml")
        self.assertEqual(self.mgr._sftp_join("", "config.yml"), "./config.yml")

    def test_list_home_returns_usable_remote_address(self):
        self.fake.files["/home/config.yml"] = b"config"
        self.fake.dirs.add("/home")
        with mock.patch.object(self.fake, "normalize", create=True, return_value="/home"):
            listing = self.mgr.sftp_list(self.session.id, ".")
        self.assertEqual(listing["path"], "/home")
        self.assertEqual([entry["name"] for entry in listing["entries"]], ["config.yml"])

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

    def test_read_write_and_watches_routes(self):
        sid = self.session.id
        self.fake.files["/data/e.txt"] = b"hi"
        st, d = self.api.handle("POST", "/api/ssh/sftp/read", {}, {
            "session_id": sid, "remote_path": "/data/e.txt"})
        self.assertEqual(st, 200)
        self.assertEqual(d["content"], "hi")
        st, d2 = self.api.handle("POST", "/api/ssh/sftp/write", {}, {
            "session_id": sid, "remote_path": "/data/e.txt",
            "content": "bye", "expect_mtime": d["mtime"]})
        self.assertEqual(st, 200)
        self.assertEqual(self.fake.files["/data/e.txt"], b"bye")
        st, d3 = self.api.handle(
            "GET", "/api/ssh/sftp/edit/watches", {"session_id": [sid]}, {})
        self.assertEqual(st, 200)
        self.assertIn("watches", d3)

    def test_edit_open_route(self):
        from vigil import ssh_tools
        sid = self.session.id
        self.fake.files["/data/open.txt"] = b"v1"
        with mock.patch.object(ssh_tools.os, "startfile", create=True):
            st, d = self.api.handle("POST", "/api/ssh/sftp/edit/open", {}, {
                "session_id": sid, "remote_path": "/data/open.txt"})
        self.assertEqual(st, 200)
        self.assertTrue(os.path.isfile(d["local_path"]))
        with ssh_tools._EDIT_WATCH_LOCK:
            ssh_tools._EDIT_WATCHES.pop(d["watch_id"], None)
        os.remove(d["local_path"])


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

    def test_download_scans_once_and_reports_partial_failure(self):
        self.fake.files.update({"/data/a": b"ok", "/data/b": b"bad"})
        self.fake.dirs.add("/data")

        def get(remote, local, callback):
            if remote.endswith("/b"):
                raise IOError("interrupted")
            with open(local, "wb") as target:
                target.write(self.fake.files[remote])

        self.fake.get = get
        with mock.patch.object(self.mgr, "collect_download_items",
                               wraps=self.mgr.collect_download_items) as scan, \
                mock.patch.object(self.api, "_ssh_reveal_download") as reveal, \
                mock.patch.object(self.api, "_ssh_inbox", return_value=self.tmp.name):
            _, start = self.api.handle("POST", "/api/ssh/sftp/download", {}, {
                "session_id": self.session.id, "remote_paths": ["/data"]})
            deadline = time.monotonic() + 5
            while True:
                _, result = self.api.handle("GET", "/api/ssh/sftp/download/status",
                                            {"job_id": [start["job_id"]]}, {})
                if result["status"] != "running" or time.monotonic() > deadline:
                    break
                time.sleep(0.02)
            self.assertEqual(result["status"], "error", result)
            self.assertEqual(result["files_done"], 1)
            self.assertEqual(result["files_failed"], 1)
            self.assertEqual(result["files_total"], 2)
            self.assertIn("interrupted", result["error"])
            scan.assert_called_once()
            reveal.assert_not_called()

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

    def test_staged_drop_upload_then_cleanup(self):
        """拖放暂存整链：暂存目录进 job 能按结构上传，收尾清掉副本。"""
        from vigil.ssh_tools import ssh_stage_root
        stage = os.path.join(ssh_stage_root(self.tmp.name), "abc12345", "drop")
        os.makedirs(os.path.join(stage, "sub"))
        with open(os.path.join(stage, "a.txt"), "w", encoding="utf-8") as fh:
            fh.write("A")
        with open(os.path.join(stage, "sub", "b.py"), "w",
                  encoding="utf-8") as fh:
            fh.write("B")
        status, d = self.api.handle("POST", "/api/ssh/sftp/upload", {}, {
            "session_id": self.session.id,
            "paths": [stage],
            "remote_dir": "/data",
            "mode": "overwrite",
        })
        self.assertEqual(status, 200)
        self.assertEqual(d["files_total"], 2)
        job_id = d["job_id"]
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
        self.assertIn("/data/drop/a.txt", self.fake.files)
        self.assertIn("/data/drop/sub/b.py", self.fake.files)
        # 收尾清理可能在 status 落 done 之后一拍才跑完
        drop_root = os.path.join(ssh_stage_root(self.tmp.name), "abc12345")
        for _ in range(100):
            if not os.path.exists(drop_root):
                break
            time.sleep(0.02)
        self.assertFalse(os.path.exists(drop_root))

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


class StageHelpersTest(unittest.TestCase):
    """WebView2 拖放暂存：路径净化与清理只碰暂存树。"""

    def test_safe_rel_blocks_escape_and_keeps_dotfiles(self):
        from vigil.ssh_tools import safe_stage_rel
        self.assertEqual(safe_stage_rel("docs/a.txt"), "docs/a.txt")
        self.assertEqual(safe_stage_rel("a/../b.txt"), "a/b.txt")
        self.assertEqual(safe_stage_rel("..\\..\\windows\\system32\\x.dll"),
                         "windows/system32/x.dll")
        self.assertEqual(safe_stage_rel("C:\\tmp\\x.txt"), "C_/tmp/x.txt")
        self.assertEqual(safe_stage_rel("/etc/passwd"), "etc/passwd")
        self.assertEqual(safe_stage_rel(".env"), ".env")
        self.assertEqual(safe_stage_rel(""), "")

    def test_cleanup_only_stage_tree(self):
        from vigil.ssh_tools import cleanup_stage_paths, ssh_stage_root
        with tempfile.TemporaryDirectory() as data:
            root = ssh_stage_root(data)
            staged = os.path.join(root, "abcdef12", "drop", "a.txt")
            os.makedirs(os.path.dirname(staged))
            with open(staged, "w", encoding="utf-8") as fh:
                fh.write("x")
            keep = os.path.join(data, "keep.txt")
            with open(keep, "w", encoding="utf-8") as fh:
                fh.write("keep")
            # 前缀相同但不是暂存树：commonpath 判定必须拦住
            prefix_twin = os.path.join(data, "tmp", "ssh-drop-keep")
            os.makedirs(prefix_twin, exist_ok=True)
            removed = cleanup_stage_paths(data, [staged, keep, prefix_twin])
            self.assertEqual(removed, 1)
            self.assertFalse(os.path.exists(os.path.join(root, "abcdef12")))
            self.assertTrue(os.path.exists(keep))
            self.assertTrue(os.path.isdir(prefix_twin))


class SshStageHttpTest(unittest.TestCase):
    """端到端：拖放暂存的裸流路由真实落盘、清理、拒绝路径穿越。

    用临时数据目录 + 随机端口起真 HTTP 服务（与 test_static_cache 同款
    夹具），不依赖 WebView2——前端那半靠契约测试钉住。
    """

    @classmethod
    def setUpClass(cls):
        from vigil.app import VigilApp, VigilServer
        cls.d = tempfile.mkdtemp()
        cls.storage = Storage(os.path.join(cls.d, "vigil.db"))
        cls.notifier = Notifier(cls.storage)
        cls.scheduler = Scheduler(cls.storage, cls.notifier, threading.Event())
        cls.app = VigilApp(cls.storage, cls.scheduler, cls.notifier,
                           self_port=0)
        cls.server = VigilServer(("127.0.0.1", 0), cls.app)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.scheduler.stop()
        cls.storage.close()

    def _req(self, method, path, body=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            headers = {}
            if body is not None:
                headers["Content-Length"] = str(len(body))
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, data
        finally:
            conn.close()

    def test_stage_then_cleanup(self):
        root = "abcdef1234"
        status, data = self._req(
            "POST", f"/api/ssh/sftp/stage?root={root}&name=docs%2Fa.txt",
            b"hello")
        self.assertEqual(status, 200, data)
        import json
        d = json.loads(data)
        self.assertTrue(d["path"].endswith(os.path.join("docs", "a.txt")))
        self.assertTrue(os.path.isfile(d["path"]))
        with open(d["path"], "rb") as fh:
            self.assertEqual(fh.read(), b"hello")
        status, _ = self._req("DELETE", f"/api/ssh/sftp/stage?root={root}")
        self.assertEqual(status, 200)
        self.assertFalse(os.path.exists(
            os.path.join(self.d, "tmp", "ssh-drop", root)))

    def test_traversal_lands_inside_stage_root(self):
        root = "ffffffffff"
        status, data = self._req(
            "POST",
            f"/api/ssh/sftp/stage?root={root}&name=..%2F..%2Fevil.txt", b"x")
        self.assertEqual(status, 200)
        import json
        full = os.path.abspath(json.loads(data)["path"])
        stage = os.path.join(os.path.abspath(self.d), "tmp", "ssh-drop", root)
        self.assertTrue(
            os.path.normcase(full).startswith(os.path.normcase(stage) + os.sep),
            full)
        self.assertTrue(os.path.isfile(full))
        self._req("DELETE", f"/api/ssh/sftp/stage?root={root}")

    def test_bad_root_rejected(self):
        status, _ = self._req(
            "POST", "/api/ssh/sftp/stage?root=..%2Fx&name=a.txt", b"x")
        self.assertEqual(status, 400)


class SshDropStageContractTest(unittest.TestCase):
    """拖放暂存没有无头可跑的行为端点（要真 WebView2 的 drop 事件），
    所以读源码钉住接线：裸流路由 + 清理接线 + 前端暂存调用链，
    锁的关键字见各断言；能跑行为断言的纯函数/路由已在上面两个类覆盖。"""

    def test_routes_and_frontend_wiring(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        app = root.joinpath("vigil", "app.py").read_text(encoding="utf-8")
        self.assertIn('"/api/ssh/sftp/stage"', app)
        streams = root.joinpath("vigil", "web_streams.py").read_text(encoding="utf-8")
        self.assertIn("_ssh_sftp_stage", streams)
        self.assertIn("safe_stage_rel", streams)
        api_ssh = root.joinpath("vigil", "api", "ssh.py").read_text(encoding="utf-8")
        self.assertIn("cleanup_stage_paths", api_ssh)
        panel = root.joinpath(
            "frontend", "src", "pages", "SshSftpPanel.jsx"
        ).read_text(encoding="utf-8")
        self.assertIn("stageDroppedItems", panel)
        # 旧的假路径兜底（webkitGetAsEntry 的虚拟 fullPath）必须已删除
        self.assertNotIn("en.fullPath || en.name", panel)
        stage_js = root.joinpath(
            "frontend", "src", "features", "ssh", "dropStage.js"
        ).read_text(encoding="utf-8")
        self.assertIn("/api/ssh/sftp/stage", stage_js)
        self.assertIn("webkitGetAsEntry", stage_js)


class SftpEditTest(unittest.TestCase):
    """远端文件在线编辑：读写 / 冲突 / 权限保持 / 系统编辑器自动回传。"""

    def setUp(self):
        from vigil import ssh_tools
        self.ssh_tools = ssh_tools
        self.mgr = SshSessionManager()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.session = SshSession(client=mock.Mock(), channel=mock.Mock(),
                                  label="t")
        self.fake = FakeSftp(existing={"/data/app.conf": b"a=1\n"})
        self.fake.dirs.add("/data")
        self.mgr.sessions[self.session.id] = self.session
        patcher = mock.patch.object(
            SshSessionManager, "_sftp", return_value=self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        self._old_poll = ssh_tools.SSH_EDIT_WATCH_POLL
        ssh_tools.SSH_EDIT_WATCH_POLL = 0.02
        self.addCleanup(setattr, ssh_tools, "SSH_EDIT_WATCH_POLL",
                        self._old_poll)

    def tearDown(self):
        with self.ssh_tools._EDIT_WATCH_LOCK:
            for wid, w in list(self.ssh_tools._EDIT_WATCHES.items()):
                if w.get("manager") is self.mgr:
                    self.ssh_tools._EDIT_WATCHES.pop(wid, None)

    def test_read_text_file(self):
        r = self.mgr.sftp_read_file(self.session.id, "/data/app.conf")
        self.assertEqual(r["content"], "a=1\n")
        self.assertEqual(r["mode"], 0o644)
        self.assertEqual(r["mtime"], 0)

    def test_read_rejects_binary_and_invalid_utf8(self):
        self.fake.files["/data/bin"] = b"\x00\x01"
        with self.assertRaises(SshError) as ctx:
            self.mgr.sftp_read_file(self.session.id, "/data/bin")
        self.assertEqual(ctx.exception.status, 415)
        self.fake.files["/data/gbk.txt"] = "中文".encode("gbk")
        with self.assertRaises(SshError) as ctx:
            self.mgr.sftp_read_file(self.session.id, "/data/gbk.txt")
        self.assertEqual(ctx.exception.status, 415)

    def test_read_rejects_oversize(self):
        self.fake.files["/data/big.txt"] = b"x" * (
            self.ssh_tools.SSH_EDIT_MAX_BYTES + 1)
        with self.assertRaises(SshError) as ctx:
            self.mgr.sftp_read_file(self.session.id, "/data/big.txt")
        self.assertEqual(ctx.exception.status, 413)

    def test_write_replaces_and_keeps_mode(self):
        self.fake.modes.clear()
        r = self.mgr.sftp_write_file(
            self.session.id, "/data/app.conf", "a=2\n", expect_mtime=0)
        self.assertEqual(self.fake.files["/data/app.conf"], b"a=2\n")
        self.assertEqual(self.fake.modes.get("/data/app.conf"), 0o644)
        self.assertFalse([p for p in self.fake.files if ".vigil-edit-" in p])
        self.assertEqual(r["size"], 4)

    def test_rename_failure_never_deletes_original(self):
        for error in ("permission denied", "Operation unsupported"):
            with self.subTest(error=error):
                self.fake.posix_rename = mock.Mock(side_effect=IOError(error))
                move = self.fake._move

                def rename(src, dest):
                    if "vigil-edit" in src:
                        raise IOError("cannot publish")
                    move(src, dest)

                self.fake.rename = rename
                with self.assertRaises(SshError):
                    self.mgr.sftp_write_file(self.session.id, "/data/app.conf", "new")
                self.assertEqual(self.fake.files, {"/data/app.conf": b"a=1\n"})

    def test_recovery_path_survives_even_when_rollback_fails(self):
        self.fake.posix_rename = mock.Mock(side_effect=IOError("Operation unsupported"))

        def rename(src, dest):
            if src != "/data/app.conf":
                raise IOError("network lost")
            self.fake._move(src, dest)

        self.fake.rename = rename
        with self.assertRaises(SshError) as ctx:
            self.mgr.sftp_write_file(self.session.id, "/data/app.conf", "new")
        backup, = self.fake.files
        self.assertIn(backup, ctx.exception.message)
        self.assertEqual(self.fake.files[backup], b"a=1\n")

    def test_write_conflict_and_force(self):
        self.fake.mtimes["/data/app.conf"] = 99
        with self.assertRaises(SshError) as ctx:
            self.mgr.sftp_write_file(
                self.session.id, "/data/app.conf", "a=3\n", expect_mtime=0)
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(self.fake.files["/data/app.conf"], b"a=1\n")
        self.mgr.sftp_write_file(
            self.session.id, "/data/app.conf", "a=3\n",
            expect_mtime=0, force=True)
        self.assertEqual(self.fake.files["/data/app.conf"], b"a=3\n")

    def test_write_with_baseline_does_not_recreate_deleted_file(self):
        del self.fake.files["/data/app.conf"]
        with self.assertRaises(SshError) as ctx:
            self.mgr.sftp_write_file(
                self.session.id, "/data/app.conf", "a=3\n", expect_mtime=0)
        self.assertEqual(ctx.exception.status, 409)
        self.assertNotIn("/data/app.conf", self.fake.files)

    def test_system_editor_watch_uploads_on_save(self):
        with mock.patch.object(self.ssh_tools.os, "startfile", create=True):
            r = self.mgr.open_sftp_edit(
                self.session.id, "/data/app.conf", self.tmp.name)
        self.assertTrue(os.path.isfile(r["local_path"]))
        stamp = os.stat(r["local_path"]).st_mtime_ns
        with open(r["local_path"], "w", encoding="utf-8", newline="") as f:
            f.write("b=9\n")
        os.utime(r["local_path"], ns=(stamp, stamp))
        deadline = time.time() + 3
        rev = 0
        while time.time() < deadline:
            w = next((x for x in self.mgr.sftp_edit_watches(self.session.id)
                      if x["watch_id"] == r["watch_id"]), None)
            if w and w["rev"] > 0:
                rev = w["rev"]
                break
            time.sleep(0.02)
        self.assertGreater(rev, 0)
        self.assertEqual(self.fake.files["/data/app.conf"], b"b=9\n")


class SshEditContractTest(unittest.TestCase):
    """远端文件编辑：后端路由 + 前端双击/菜单接线。真实编辑交互要
    CodeMirror + 真 SFTP，无头环境跑不了，所以读源码钉住接线关键字。"""

    def test_routes_and_frontend_wiring(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        api_init = root.joinpath(
            "vigil", "api", "__init__.py").read_text(encoding="utf-8")
        for route in ("/api/ssh/sftp/read", "/api/ssh/sftp/write",
                      "/api/ssh/sftp/edit/open", "/api/ssh/sftp/edit/watches"):
            self.assertIn(route, api_init)
        api_ssh = root.joinpath(
            "vigil", "api", "ssh.py").read_text(encoding="utf-8")
        self.assertIn("ssh_sftp_write", api_ssh)
        panel = root.joinpath(
            "frontend", "src", "pages", "SshSftpPanel.jsx"
        ).read_text(encoding="utf-8")
        self.assertIn("/api/ssh/sftp/edit/open", panel)
        self.assertIn("onEditFile", panel)
        workspace = root.joinpath(
            "frontend", "src", "pages", "SshPage.jsx"
        ).read_text(encoding="utf-8")
        self.assertIn("SshFileEditor", workspace)
        editor = root.joinpath(
            "frontend", "src", "features", "ssh", "useRemoteFile.js"
        ).read_text(encoding="utf-8")
        self.assertIn("/api/ssh/sftp/${op}", editor)
        self.assertIn("perform('write'", editor)
        self.assertIn("expect_mtime", editor)


class PriorityIoTest(unittest.TestCase):
    """上传与列目录共用一条 SSH/TCP：交互操作期间上传要让路。

    门闩由 _priority_io 置位/清除；嵌套交互操作要等最后一个结束才解除。
    行为断言用假 session（只要 Event + 计数 + 锁），不碰真实 SSH。
    """

    @staticmethod
    def _session():
        from types import SimpleNamespace
        return SimpleNamespace(
            io_priority=threading.Event(),
            io_priority_count=0,
            io_priority_lock=threading.Lock())

    def test_gate_set_and_cleared(self):
        mgr = SshSessionManager()
        sess = self._session()
        with mgr._priority_io(sess, drain=0):
            self.assertTrue(sess.io_priority.is_set())
        self.assertFalse(sess.io_priority.is_set())
        self.assertEqual(sess.io_priority_count, 0)

    def test_nested_keeps_gate_until_last(self):
        mgr = SshSessionManager()
        sess = self._session()
        with mgr._priority_io(sess, drain=0):
            with mgr._priority_io(sess, drain=0):
                self.assertTrue(sess.io_priority.is_set())
            self.assertTrue(sess.io_priority.is_set())
        self.assertFalse(sess.io_priority.is_set())

    def test_list_and_read_use_browse_channel(self):
        import inspect
        for fn in (SshSessionManager.sftp_list, SshSessionManager.sftp_read_head):
            self.assertIn("_browse_channel", inspect.getsource(fn), fn.__name__)


class UploadQueueContractTest(unittest.TestCase):
    """上传队列：后加的任务排队，不把正在跑的那条进度顶掉。

    前端没有组件测试环境，这里锁接线——单槽 uploadJob 换成了 uploadJobs
    队列 + pumpUploadQueue；TransferBar 必须认识「排队中」这个状态。
    """

    def test_frontend_queues_uploads(self):
        from pathlib import Path
        root = Path(__file__).resolve().parent.parent
        page = root.joinpath(
            "frontend", "src", "pages", "SshPage.jsx"
        ).read_text(encoding="utf-8")
        self.assertIn("uploadJobs", page)
        self.assertIn("pumpUploadQueue", page)
        self.assertNotIn("setUploadJob(", page)
        bar = root.joinpath(
            "frontend", "src", "features", "ssh", "TransferBar.jsx"
        ).read_text(encoding="utf-8")
        self.assertIn("排队中", bar)
        self.assertIn("job.localId", bar)


class BrowseConnectionTest(unittest.TestCase):
    """专用浏览连接：优先独立 TCP；建不起来回落主连接并退避。

    只替换 dial 与 _sftp，不碰真实服务器：这里锁的是「浏览走哪条连接」，
    传输那条连接（_sftp 主连接）只在回落时才会被用到。
    """

    @staticmethod
    def _session():
        sess = SshSession(client=mock.Mock(), channel=mock.Mock(), label="b")
        sess.host_fp = ""
        return sess

    @staticmethod
    def _client(serial=b"k"):
        key = mock.Mock()
        key.asbytes.return_value = serial
        transport = mock.Mock()
        transport.get_remote_server_key.return_value = key
        transport.is_active.return_value = True
        client = mock.Mock()
        client.get_transport.return_value = transport
        client.open_sftp.return_value = mock.Mock()
        return client

    def test_dedicated_connection_is_lazy_and_cached(self):
        mgr = SshSessionManager()
        sess = self._session()
        calls = []

        def dial():
            calls.append(1)
            return self._client()

        sess._browse_dial = dial
        self.assertEqual(calls, [])
        first = mgr._browse_client(sess)
        second = mgr._browse_client(sess)
        self.assertIs(first, second)
        self.assertEqual(len(calls), 1)
        self.assertIs(sess.browse_client, first)

    def test_dial_failure_falls_back_and_backs_off(self):
        mgr = SshSessionManager()
        sess = self._session()
        calls = []

        def dial():
            calls.append(1)
            raise RuntimeError("server refuses a second session")

        sess._browse_dial = dial
        self.assertIsNone(mgr._browse_client(sess))
        self.assertIsNone(mgr._browse_client(sess))   # 退避期内不反复重连
        self.assertEqual(len(calls), 1)

    def test_host_key_mismatch_keeps_main_connection(self):
        mgr = SshSessionManager()
        sess = self._session()
        sess.host_fp = "SHA256:expected"
        sess._browse_dial = lambda: self._client(b"other-key")
        self.assertIsNone(mgr._browse_client(sess))
        self.assertIsNone(sess.browse_client)

    def test_browse_channel_prefers_dedicated(self):
        mgr = SshSessionManager()
        sess = self._session()
        dedicated = self._client()
        sess._browse_dial = lambda: dedicated
        with mgr._browse_channel(sess) as (sftp, is_dedicated):
            self.assertTrue(is_dedicated)
            self.assertIs(sftp, dedicated.open_sftp.return_value)
            # 独立 TCP 不需要让上传让路
            self.assertFalse(sess.io_priority.is_set())
        dedicated.open_sftp.return_value.close.assert_called_once()

    def test_fallback_uses_main_connection_under_priority_gate(self):
        mgr = SshSessionManager()
        sess = self._session()
        sess._browse_dial = None
        fake = FakeSftp()
        seen = {}

        def fake_sftp(_session):
            seen["gate"] = sess.io_priority.is_set()
            return fake

        with mock.patch.object(SshSessionManager, "_sftp",
                               side_effect=fake_sftp):
            with mgr._browse_channel(sess) as (sftp, is_dedicated):
                self.assertFalse(is_dedicated)
                self.assertIs(sftp, fake)
        self.assertTrue(seen.get("gate"))
        self.assertFalse(sess.io_priority.is_set())


if __name__ == "__main__":
    unittest.main()

