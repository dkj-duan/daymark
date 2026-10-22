"""笔记 + 附件通路：存储层 CRUD、API 层、真实 HTTP 的流式上传与 Range 下载。"""
import http.client
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_http import Fixture
from vigil import notes as notes_mod
from vigil.api import Api, ApiError
from vigil.app import VigilApp, VigilServer
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class NoteStorageTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.s = Storage(os.path.join(self.d, "t.db"))

    def tearDown(self):
        self.s.close()

    def test_crud_and_word_count(self):
        n = self.s.add_note(title="  标题  ", body="两 行\n正文", tags=["工作", " demo "])
        self.assertEqual(n["title"], "标题")
        self.assertEqual(n["tags"], "工作,demo")
        self.assertEqual(n["word_count"], 4)   # 去空白字符后计数
        u = self.s.update_note(n["uid"], body="新的正文", pinned=True)
        self.assertEqual(u["rev"], 2)
        self.assertTrue(u["pinned"])
        self.assertEqual(u["word_count"], 4)
        self.assertIsNone(self.s.update_note("no-such-uid", body="x"))

    def test_hlc_monotonic_even_if_clock_regresses(self):
        """混合逻辑钟：手动把游标拨到未来，下次写入仍要大于它（防 NTP 回拨）。"""
        self.s.set_sync_state("hlc_last", str(notes_mod and 9_999_999_999_999))
        v1 = self.s._hlc_next()
        v2 = self.s._hlc_next()
        self.assertGreater(v2, v1)
        self.assertGreater(v1, 9_999_999_999_999)

    def test_delete_is_tombstone(self):
        n = self.s.add_note(title="x")
        self.s.delete_note(n["uid"])
        self.assertTrue(self.s.get_note(n["uid"])["deleted"])
        self.assertEqual(self.s.count_notes(), 0)
        self.assertIsNone(self.s.delete_note(n["uid"]))   # 再删幂等

    def test_note_groups_and_folder(self):
        a = self.s.add_note(title="A", folder="  运维  ")
        b = self.s.add_note(title="B")
        self.assertEqual(a["folder"], "运维")
        self.assertEqual(b["folder"], "")
        self.assertEqual([(g["name"], g["count"]) for g in self.s.note_group_list()],
                         [("运维", 1)])
        empty = self.s.create_note_group("项目")
        self.assertEqual(empty, {"name": "项目", "count": 0})
        moved = self.s.update_note(a["uid"], folder="项目")
        self.assertEqual(moved["folder"], "项目")
        groups = {g["name"]: g["count"] for g in self.s.note_group_list()}
        self.assertEqual(groups, {"项目": 1})
        self.assertEqual(self.s.note_ungrouped_count(), 1)

        # 删分组：组内笔记移回未分组，且作为一次本地写推进 rev
        before_rev = self.s.get_note(a["uid"])["rev"]
        self.assertEqual(self.s.delete_note_group("项目"), 1)
        after = self.s.get_note(a["uid"])
        self.assertEqual(after["folder"], "")
        self.assertEqual(after["rev"], before_rev + 1)
        self.assertEqual(self.s.note_group_list(), [])
        self.assertEqual(self.s.note_ungrouped_count(), 2)

    def test_folder_participates_in_sync_rows(self):
        n = self.s.add_note(title="同步分组", folder="运维")
        row = next(r for r in self.s.snapshot_rows()["notes"] if r["uid"] == n["uid"])
        self.assertEqual(row["folder"], "运维")
        self.s.update_note(n["uid"], folder="")
        self.s.apply_remote_note(row)
        self.assertEqual(self.s.get_note(n["uid"])["folder"], "运维")

    def test_views_and_tags(self):
        import datetime
        a = self.s.add_note(title="老", tags="git,效率")
        b = self.s.add_note(title="新", tags="效率")
        self.s._db.execute("UPDATE notes SET updated_at = ? WHERE uid = ?",
                           (0, a["uid"]))
        self.s._db.commit()
        self.assertEqual(self.s.count_notes(view="recent7"), 1)
        self.assertEqual([t["tag"] for t in self.s.note_tags()], ["效率", "git"])
        self.assertEqual(len(self.s.notes(view="tag", tag="git")), 1)
        self.assertEqual(len(self.s.notes(q="新")), 1)

    def test_revisions_cap_and_restore(self):
        n = self.s.add_note(title="v0")
        for i in range(25):
            self.s.add_note_revision({**n, "title": f"v{i}", "uid": n["uid"]},
                                     reason="conflict")
        revs = self.s.note_revisions(n["uid"])
        self.assertEqual(len(revs), 20)
        restored = self.s.restore_note_revision(revs[0]["id"])
        self.assertEqual(restored["title"], "v24")
        self.assertEqual(restored["rev"], 2)   # 恢复是一次新的本机写

    def test_delete_note_releases_refs_and_purge_frees_disk(self):
        """删笔记要递减附件 refs；设置页的"清理未引用附件"要能把本机字节放掉。"""
        n = self.s.add_note(title="带图")
        data = b"PNGDATA" * 10
        blob, _ = notes_mod.ingest_bytes(self.s, data, "a.png")
        self.s.add_attachment(n["uid"], blob["sha256"], kind="image")
        self.assertEqual(self.s.get_blob(blob["sha256"])["refs"], 1)
        path = notes_mod.blob_abspath(self.s, self.s.get_blob(blob["sha256"]))
        self.assertTrue(os.path.isfile(path))

        self.s.delete_note(n["uid"])
        self.assertEqual(self.s.get_blob(blob["sha256"])["refs"], 0, "删笔记必须递减 refs")
        self.assertEqual(self.s.note_attachments(n["uid"]), [], "附件跟着笔记进墓碑")
        self.assertEqual(notes_mod.orphan_stats(self.s),
                         {"count": 1, "bytes": len(data)})

        r = notes_mod.purge_orphans(self.s)
        self.assertEqual(r["count"], 1)
        self.assertEqual(r["bytes"], len(data))
        self.assertIsNone(self.s.get_blob(blob["sha256"]), "清完不该留孤儿行")
        self.assertFalse(os.path.isfile(path), "本机字节要真的删掉")
        self.assertEqual(notes_mod.orphan_stats(self.s), {"count": 0, "bytes": 0})

    def test_purge_keeps_referenced_and_survives_resync(self):
        """还在用的附件一个字节都不能动；同名内容从别的设备同步回来要能重建行。"""
        keep = self.s.add_note(title="还在用")
        kb, _ = notes_mod.ingest_bytes(self.s, b"keep-me", "k.png")
        self.s.add_attachment(keep["uid"], kb["sha256"])
        gone = self.s.add_note(title="要删")
        gb, _ = notes_mod.ingest_bytes(self.s, b"gone-gone", "g.png")
        self.s.add_attachment(gone["uid"], gb["sha256"])
        self.s.delete_note(gone["uid"])

        r = notes_mod.purge_orphans(self.s)
        self.assertEqual(r["count"], 1)
        self.assertIsNotNone(self.s.get_blob(kb["sha256"]), "被引用的附件不能删")
        self.assertTrue(os.path.isfile(notes_mod.blob_abspath(self.s, self.s.get_blob(kb["sha256"]))))

        # 云端又同步回这篇附件：ensure_blob 重新建行，字节按 sha 路径重新落
        self.s.ensure_blob(gb["sha256"], size=len(b"gone-gone"), ext=".png",
                           rel_path=notes_mod.blob_rel_path(gb["sha256"], ".png"))
        self.s.add_attachment(keep["uid"], gb["sha256"])
        self.assertEqual(self.s.get_blob(gb["sha256"])["refs"], 1)

    def test_attachment_refs_and_unique(self):
        n = self.s.add_note(title="n")
        data = b"same"
        blob, _ = notes_mod.ingest_bytes(self.s, data, "a.png")
        a1 = self.s.add_attachment(n["uid"], blob["sha256"], kind="image")
        a2 = self.s.add_attachment(n["uid"], blob["sha256"], kind="image")
        self.assertEqual(a1["id"], a2["id"])            # (note,sha) 唯一
        self.assertEqual(self.s.get_blob(blob["sha256"])["refs"], 1)
        self.s.delete_attachment(a1["id"])
        self.assertEqual(self.s.get_blob(blob["sha256"])["refs"], 0)

    def test_blob_state_backoff(self):
        n = self.s.add_note(title="n")
        blob, _ = notes_mod.ingest_bytes(self.s, b"x", "x.bin")
        self.s.add_attachment(n["uid"], blob["sha256"])
        self.s.blob_upload_fail(blob["sha256"], "网络断了")
        b = self.s.get_blob(blob["sha256"])
        self.assertEqual(b["upload_state"], "error")
        self.assertGreater(b["next_at"], 0)
        self.assertEqual(self.s.blob_state_counts()["to_upload"], 1)
        self.s.set_blob_upload(blob["sha256"], "remote")
        self.assertEqual(self.s.blob_state_counts()["to_upload"], 0)


class NoteApiTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.d, "vigil.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_restore_revision_requires_matching_uid(self):
        """恢复版本只认自己笔记的历史：路径里的 uid 与 rev 所属不符要 404。"""
        _, a = self.call("POST", "/api/notes", {"title": "A", "body": "a0"})
        _, b = self.call("POST", "/api/notes", {"title": "B", "body": "b0"})
        uid_a, uid_b = a["note"]["uid"], b["note"]["uid"]
        rev_id = self.storage.add_note_revision(
            {"uid": uid_a, "title": "A", "body": "a1"}, reason="conflict")

        with self.assertRaises(ApiError) as ctx:
            self.call("POST", f"/api/notes/{uid_b}/revisions/{rev_id}/restore")
        self.assertEqual(ctx.exception.status, 404)
        self.assertEqual(self.call("GET", f"/api/notes/{uid_b}")[1]["note"]["body"], "b0")

        _, d = self.call("POST", f"/api/notes/{uid_a}/revisions/{rev_id}/restore")
        self.assertEqual(d["note"]["body"], "a1")

    def test_note_crud_flow(self):
        _, d = self.call("POST", "/api/notes", {"title": "会议", "body": "要点",
                                                "tags": ["工作"]})
        uid = d["note"]["uid"]
        self.assertEqual(d["note"]["tags"], "工作")
        _, d = self.call("GET", f"/api/notes/{uid}")
        self.assertEqual(d["note"]["word_count"], 2)
        _, d = self.call("PUT", f"/api/notes/{uid}", {"body": "更多内容"})
        self.assertEqual(d["note"]["body"], "更多内容")
        _, d = self.call("GET", "/api/notes")
        self.assertEqual(d["total"], 1)
        self.assertEqual(d["blob_states"]["total"], 0)
        _, d = self.call("DELETE", f"/api/notes/{uid}")
        self.assertTrue(d["ok"])
        with self.assertRaises(ApiError):
            self.call("GET", f"/api/notes/{uid}")

    def test_note_groups_api(self):
        _, d = self.call("POST", "/api/notes", {"title": "A", "folder": "运维"})
        uid = d["note"]["uid"]
        _, d = self.call("GET", "/api/notes")
        self.assertEqual(d["items"][0]["folder"], "运维")
        self.assertEqual(d["groups"], [{"name": "运维", "count": 1}])
        self.assertEqual(d["ungrouped"], 0)

        _, d = self.call("POST", "/api/notes/groups", {"name": "项目"})
        self.assertEqual(d["group"], {"name": "项目", "count": 0})
        _, d = self.call("PUT", f"/api/notes/{uid}", {"folder": "项目"})
        self.assertEqual(d["note"]["folder"], "项目")
        _, d = self.call("DELETE", "/api/notes/groups", {"name": "项目"})
        self.assertTrue(d["ok"])
        self.assertEqual(d["moved"], 1)
        self.assertEqual(d["groups"], [])
        self.assertEqual(d["ungrouped"], 1)
        _, d = self.call("GET", f"/api/notes/{uid}")
        self.assertEqual(d["note"]["folder"], "")
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", "/api/notes/groups", {"name": " "})
        self.assertEqual(ctx.exception.status, 400)

    def test_search_includes_notes(self):
        self.call("POST", "/api/notes", {"title": "量子波动速读", "body": "笔记正文"})
        _, d = self.call("GET", "/api/search", query={"q": ["量子"]})
        self.assertEqual(len(d["notes"]), 1)
        self.assertEqual(d["notes"][0]["title"], "量子波动速读")

    def test_settings_mask_sync_keys(self):
        self.call("POST", "/api/settings",
                  {"sync": {"bucket": "my-bucket", "access_key_id": "LTAI",
                            "access_key_secret": "SECRET", "space_id": "work"}})
        _, d = self.call("GET", "/api/settings")
        sync = d["sync"]
        self.assertEqual(sync["bucket"], "my-bucket")
        self.assertEqual(sync["space_id"], "work")
        self.assertTrue(sync["has_ak"] and sync["has_sk"])
        self.assertEqual(sync["access_key_secret"], "")   # 密钥永不下发
        # 缺键不动
        self.call("POST", "/api/settings", {"sync": {"bucket": "changed"}})
        _, d = self.call("GET", "/api/settings")
        self.assertEqual(d["sync"]["bucket"], "changed")
        self.assertTrue(d["sync"]["has_sk"])
        # None 清除
        self.call("POST", "/api/settings", {"sync": {"access_key_secret": None}})
        _, d = self.call("GET", "/api/settings")
        self.assertFalse(d["sync"]["has_sk"])

    def test_sync_status_and_bad_space(self):
        _, d = self.call("GET", "/api/sync/status")
        self.assertFalse(d["configured"])
        self.assertIn("device_id", d)
        with self.assertRaises(ApiError):
            self.call("POST", "/api/settings", {"sync": {"space_id": "bad space!"}})

    def test_export_includes_notes(self):
        self.call("POST", "/api/notes", {"title": "导出我"})
        _, d = self.call("GET", "/api/export", query={"format": ["json"]})
        bundle = json.loads(d["content"])
        self.assertEqual(bundle["notes"][0]["title"], "导出我")


class NoteHttpTest(unittest.TestCase):
    """真实 HTTP 栈：流式 PUT、Range/206、411/413/416/304。"""

    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.storage = Storage(os.path.join(cls.d, "vigil.db"))
        cls.notifier = Notifier(cls.storage)
        cls.scheduler = Scheduler(cls.storage, cls.notifier, threading.Event())
        cls.app = VigilApp(cls.storage, cls.scheduler, cls.notifier, self_port=0)
        cls.server = VigilServer(("127.0.0.1", 0), cls.app)
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.scheduler.stop()
        cls.storage.close()

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def setUp(self):
        _, d = self.api_create_note()
        self.uid = d["note"]["uid"]

    def api_create_note(self, body=None):
        req = urllib.request.Request(
            self.url("/api/notes"), method="POST",
            data=json.dumps(body or {"title": "http 笔记"}).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)

    def test_upload_download_range_flow(self):
        data = bytes(range(256)) * 64            # 16KB，跨多个 1MiB 块以下的普通量
        sha = notes_mod.hash_file(self._tmp_with(data))
        req = urllib.request.Request(
            self.url(f"/api/notes/file?note={self.uid}&name=pix.png"),
            data=data, method="PUT",
            headers={"Content-Type": "application/octet-stream"})
        with urllib.request.urlopen(req) as r:
            d = json.load(r)
        self.assertEqual(d["attachment"]["sha256"], sha)
        self.assertEqual(d["attachment"]["kind"], "image")

        base = self.url(f"/api/notes/file/{sha}")
        with urllib.request.urlopen(base) as r:
            self.assertEqual(r.status, 200)
            self.assertEqual(r.read(), data)
            self.assertEqual(r.headers.get("Accept-Ranges"), "bytes")
            self.assertIn("immutable", r.headers.get("Cache-Control", ""))

        # 中段 206
        req = urllib.request.Request(base, headers={"Range": "bytes=10-19"})
        with urllib.request.urlopen(req) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(r.headers.get("Content-Range"), f"bytes 10-19/{len(data)}")
            self.assertEqual(r.read(), data[10:20])
        # 后缀 range
        req = urllib.request.Request(base, headers={"Range": "bytes=-5"})
        with urllib.request.urlopen(req) as r:
            self.assertEqual(r.status, 206)
            self.assertEqual(r.read(), data[-5:])
        # 越界 416
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(urllib.request.Request(
                base, headers={"Range": f"bytes={len(data)}-"}))
        self.assertEqual(ctx.exception.code, 416)
        # ETag 304
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(urllib.request.Request(
                base, headers={"If-None-Match": f'"{sha}"'}))
        self.assertEqual(ctx.exception.code, 304)

    def test_upload_dedup_and_attachment_unique(self):
        data = b"duplicate-content"
        for _ in range(2):
            urllib.request.urlopen(urllib.request.Request(
                self.url(f"/api/notes/file?note={self.uid}&name=d.png"),
                data=data, method="PUT"))
        _, d = self.api_create_note()
        urllib.request.urlopen(urllib.request.Request(
            self.url(f"/api/notes/file?note={d['note']['uid']}&name=d.png"),
            data=data, method="PUT"))
        blobs = self.storage._db.execute(
            "SELECT refs FROM blobs WHERE size = ?", (len(data),)).fetchall()
        self.assertEqual(len(blobs), 1)
        self.assertEqual(blobs[0]["refs"], 2)

    def test_upload_to_missing_note_404(self):
        data = b"orphan"
        req = urllib.request.Request(
            self.url("/api/notes/file?note=nope-not-exist&name=x.txt"),
            data=data, method="PUT")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req)
        self.assertEqual(ctx.exception.code, 404)
        leftovers = os.listdir(notes_mod.tmp_dir(self.storage))
        self.assertEqual(leftovers, [])       # 失败不留 tmp 垃圾

    def test_put_without_content_length_411(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.putrequest("PUT", f"/api/notes/file?note={self.uid}&name=x")
            conn.putheader("Content-Type", "application/octet-stream")
            conn.endheaders()
            resp = conn.getresponse()
            self.assertEqual(resp.status, 411)
            body = json.loads(resp.read().decode())
            self.assertIn("Content-Length", body["error"])
        finally:
            conn.close()

    def test_range_on_missing_file_404_with_state(self):
        from vigil.storage import now_ms
        sha = "ab" * 32
        self.storage.ensure_blob(sha, size=100, download_state="missing")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(self.url(f"/api/notes/file/{sha}"))
        self.assertEqual(ctx.exception.code, 404)
        self.assertIn("拉取", ctx.exception.read().decode("utf-8"))

    def _tmp_with(self, data):
        p = os.path.join(self.d, "src.bin")
        with open(p, "wb") as f:
            f.write(data)
        return p

    def test_download_endpoint_via_api(self):
        """api.note_file_save 供桌面桥与 HTTP 共用；这里走桥式直调。"""
        data = b"bridge-bytes"
        tmp = self._tmp_with(data)
        status, d = self.api_note_file_save(tmp)
        self.assertEqual(status, 200)
        self.assertEqual(d["attachment"]["kind"], "image")
        blob = self.storage.get_blob(d["attachment"]["sha256"])
        full = notes_mod.blob_abspath(self.storage, blob)
        with open(full, "rb") as f:
            self.assertEqual(f.read(), data)

    def api_note_file_save(self, tmp):
        # 与 parse_qs 一致：query 值是列表
        return self.app.api.note_file_save({"note": [self.uid], "name": ["bridge.png"]},
                                           tmp)


if __name__ == "__main__":
    unittest.main()
