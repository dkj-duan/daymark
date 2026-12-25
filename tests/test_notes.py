"""笔记 + 附件通路：存储层 CRUD、API 层、真实 HTTP 的流式上传与 Range 下载。"""
import http.client
import io
import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_http import Fixture
from vigil import notes as notes_mod
from vigil import note_export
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
        self.assertIsNone(self.s.update_note(n["uid"], body="迟到的保存"))
        self.assertEqual(self.s.get_note(n["uid"])["body"], "")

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

    def test_rename_note_group(self):
        self.s.create_note_group("旧分组")
        a = self.s.add_note(title="A", folder="旧分组")
        rev0 = a["rev"]
        moved = self.s.rename_note_group("旧分组", "新分组")
        self.assertEqual(moved, 1)
        after = self.s.get_note(a["uid"])
        self.assertEqual(after["folder"], "新分组")
        self.assertEqual(after["rev"], rev0 + 1)
        self.assertEqual([(g["name"], g["count"]) for g in self.s.note_group_list()],
                         [("新分组", 1)])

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

    def test_old_revision_without_folder_keeps_current_folder(self):
        note = self.s.add_note(folder="现有分组")
        rid = self.s.add_note_revision({"uid": note["uid"], "body": "旧内容"})
        restored = self.s.restore_note_revision(rid)
        self.assertEqual(restored["folder"], "现有分组")

    def test_restore_preserves_current_content_as_revision(self):
        note = self.s.add_note(title="当前", body="不可丢失")
        rid = self.s.add_note_revision({**note, "title": "旧版", "body": "旧内容"})
        self.s.restore_note_revision(rid)
        revisions = self.s.note_revisions(note["uid"])
        self.assertEqual((revisions[0]["title"], revisions[0]["body"], revisions[0]["reason"]),
                         ("当前", "不可丢失", "before_restore"))
        self.s.restore_note_revision(revisions[0]["id"])
        self.assertEqual(self.s.get_note(note["uid"])["body"], "不可丢失")

    def test_restore_rolls_back_snapshot_if_update_fails(self):
        note = self.s.add_note(body="当前")
        rid = self.s.add_note_revision({**note, "body": "旧版"})
        with mock.patch.object(self.s, "update_note", side_effect=RuntimeError("写入失败")):
            with self.assertRaises(RuntimeError):
                self.s.restore_note_revision(rid)
        self.assertEqual(len(self.s.note_revisions(note["uid"])), 1)
        self.assertEqual(self.s.get_note(note["uid"])["body"], "当前")

    def test_restore_revision_does_not_modify_deleted_note(self):
        note = self.s.add_note(body="当前")
        rid = self.s.add_note_revision({**note, "body": "旧版"})
        deleted = self.s.delete_note(note["uid"])
        self.assertIsNone(self.s.restore_note_revision(rid))
        self.assertEqual(self.s.get_note(note["uid"])["rev"], deleted["rev"])

    def test_trash_keeps_attachments_and_restore(self):
        """回收站附件不能被孤儿清理删除；恢复后重新计引用。"""
        n = self.s.add_note(title="带图")
        data = b"PNGDATA" * 10
        blob, _ = notes_mod.ingest_bytes(self.s, data, "a.png")
        self.s.add_attachment(n["uid"], blob["sha256"], kind="image")
        self.assertEqual(self.s.get_blob(blob["sha256"])["refs"], 1)
        path = notes_mod.blob_abspath(self.s, self.s.get_blob(blob["sha256"]))
        self.assertTrue(os.path.isfile(path))

        self.s.delete_note(n["uid"])
        self.assertEqual(self.s.get_blob(blob["sha256"])["refs"], 0, "删笔记必须递减 refs")
        self.assertIn(blob["sha256"], [b["sha256"] for b in self.s.pending_upload_blobs()])
        self.assertEqual(self.s.note_attachments(n["uid"]), [], "附件跟着笔记进墓碑")
        self.assertEqual(notes_mod.orphan_stats(self.s), {"count": 0, "bytes": 0})

        r = notes_mod.purge_orphans(self.s)
        self.assertEqual(r["count"], 0)
        self.assertTrue(os.path.isfile(path))
        self.assertEqual([row["uid"] for row in self.s.trashed_notes()], [n["uid"]])
        restored = self.s.restore_deleted_note(n["uid"])
        self.assertFalse(restored["deleted"])
        self.assertEqual(self.s.get_blob(blob["sha256"])["refs"], 1)
        self.assertEqual(len(self.s.note_attachments(n["uid"])), 1)

    def test_trash_does_not_restore_previously_deleted_attachment(self):
        note = self.s.add_note()
        blob, _ = notes_mod.ingest_bytes(self.s, b"old attachment", "old.png")
        att = self.s.add_attachment(note["uid"], blob["sha256"])
        with mock.patch("vigil.storage.notes.now_ms", return_value=1), \
             mock.patch("vigil.storage.blobs.now_ms", return_value=1):
            self.s.delete_attachment(att["id"])
            self.s.delete_note(note["uid"])
        self.s.restore_deleted_note(note["uid"])
        self.assertEqual(self.s.note_attachments(note["uid"]), [])

    def test_trash_arriving_on_new_device_keeps_attachment_metadata(self):
        note = self.s.add_note(title="跨设备")
        blob, _ = notes_mod.ingest_bytes(self.s, b"image bytes", "a.png")
        self.s.add_attachment(note["uid"], blob["sha256"], kind="image")
        self.s.delete_note(note["uid"])
        snapshot = self.s.snapshot_rows()
        other = Storage(os.path.join(self.d, "other.db"))
        try:
            other.apply_remote_note(snapshot["notes"][0])
            other.apply_remote_attachment(snapshot["attachments"][0])
            self.assertEqual(len(other.note_attachments(note["uid"], include_deleted=True)), 1)
            other.restore_deleted_note(note["uid"])
            self.assertEqual(len(other.note_attachments(note["uid"])), 1)
            self.assertEqual(other.get_blob(blob["sha256"])["refs"], 1)
            self.assertNotEqual(other.get_blob(blob["sha256"])["download_state"], "present")
        finally:
            other.close()

    def test_restore_recreates_previously_purged_blob_metadata(self):
        note = self.s.add_note()
        blob, _ = notes_mod.ingest_bytes(self.s, b"old image", "old.png")
        self.s.add_attachment(note["uid"], blob["sha256"], name="old.png")
        self.s.delete_note(note["uid"])
        self.s.delete_blobs([blob["sha256"]])  # 模拟升级前已执行的清理
        self.s.restore_deleted_note(note["uid"])
        restored_blob = self.s.get_blob(blob["sha256"])
        self.assertEqual((restored_blob["refs"], restored_blob["download_state"], restored_blob["ext"]),
                         (1, "missing", ".png"))

    def test_export_markdown_with_deduplicated_and_missing_attachments(self):
        import zipfile
        from urllib.parse import quote
        blob, _ = notes_mod.ingest_bytes(self.s, b"shared image", "a.png")
        missing, _ = notes_mod.ingest_bytes(self.s, b"missing image", "b.png")
        one = self.s.add_note(title="同名/标题", folder="项目", tags="工作",
                              body=f"![图](/api/notes/file/{blob['sha256']})")
        two = self.s.add_note(title="同名/标题", body="正文")
        three = self.s.add_note(title="同名/标题", body="另一篇")
        self.s.update_note(one["uid"], body=one["body"] + f"\n[关联](#/notes/{three['uid']})")
        for n in (one, two, three):
            self.s.add_attachment(n["uid"], blob["sha256"], name="a.png")
        self.s.add_attachment(one["uid"], missing["sha256"], name="b.png")
        os.remove(notes_mod.blob_abspath(self.s, missing))
        self.s.delete_note(two["uid"])
        out = os.path.join(self.d, "notes.zip")
        report = note_export.export_notes(self.s, out)
        with zipfile.ZipFile(out) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual(len(manifest["notes"]), 2)
            exported = next(n for n in manifest["notes"] if n["uid"] == one["uid"])
            self.assertEqual(exported["folder"], "项目")
            self.assertEqual(len({n["path"] for n in manifest["notes"]}), 2)
            self.assertEqual(len(manifest["missing_attachments"]), 1)
            self.assertIn(f"attachments/{blob['sha256']}.png", archive.namelist())
            content = archive.read(exported["path"]).decode("utf-8")
            self.assertIn(f"attachments/{blob['sha256']}.png", content)
            self.assertNotIn("/api/notes/file/", content)
            target = next(n for n in manifest["notes"] if n["uid"] == three["uid"])
            self.assertIn(f"[关联]({quote(target['path'])})", content)
        self.assertEqual(report["missing"], 1)
        self.assertEqual(report["attachments"], 1)

    def test_export_can_be_cancelled(self):
        self.s.add_note(body="内容")
        with self.assertRaises(InterruptedError):
            note_export.export_notes(self.s, os.path.join(self.d, "cancel.zip"),
                                     should_stop=lambda: True)

    def test_purge_keeps_referenced_and_survives_resync(self):
        """还在用的附件一个字节都不能动；同名内容从别的设备同步回来要能重建行。"""
        keep = self.s.add_note(title="还在用")
        kb, _ = notes_mod.ingest_bytes(self.s, b"keep-me", "k.png")
        self.s.add_attachment(keep["uid"], kb["sha256"])
        gone = self.s.add_note(title="要删")
        gb, _ = notes_mod.ingest_bytes(self.s, b"gone-gone", "g.png")
        att = self.s.add_attachment(gone["uid"], gb["sha256"])
        self.s.delete_attachment(att["id"])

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

    def test_group_rename_api(self):
        self.call("POST", "/api/notes/groups", {"name": "项目A"})
        self.call("POST", "/api/notes/groups", {"name": "项目B"})
        _, created = self.call("POST", "/api/notes", {"title": "N1", "folder": "项目A"})
        uid = created["note"]["uid"]

        with self.assertRaises(ApiError) as dup_ctx:
            self.call("PUT", "/api/notes/groups", {"old_name": "项目A", "new_name": "项目B"})
        self.assertEqual(dup_ctx.exception.status, 400)

        code, res = self.call("PUT", "/api/notes/groups", {"old_name": "项目A", "new_name": "归档项目"})
        self.assertEqual(code, 200)
        self.assertEqual(res["moved"], 1)
        names = [g["name"] for g in res["groups"]]
        self.assertIn("归档项目", names)
        self.assertNotIn("项目A", names)
        _, fetched = self.call("GET", f"/api/notes/{uid}")
        self.assertEqual(fetched["note"]["folder"], "归档项目")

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

    def test_restore_revision_rejects_stale_preview(self):
        note = self.storage.add_note(body="预览时")
        rid = self.storage.add_note_revision({**note, "body": "历史"})
        self.storage.update_note(note["uid"], body="其他设备的新内容")
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", f"/api/notes/{note['uid']}/revisions/{rid}/restore",
                      {"expected_rev": note["rev"]})
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(self.storage.get_note(note["uid"])["body"], "其他设备的新内容")
        self.assertEqual(len(self.storage.note_revisions(note["uid"])), 1)

    def test_restore_checks_revision_clock_even_when_revision_number_matches(self):
        note = self.storage.add_note(body="预览时")
        rid = self.storage.add_note_revision({**note, "body": "历史"})
        self.storage.update_note(note["uid"], body="并发内容")
        self.storage._db.execute("UPDATE notes SET rev = ? WHERE uid = ?", (note["rev"], note["uid"]))
        self.storage._db.commit()
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", f"/api/notes/{note['uid']}/revisions/{rid}/restore", {
                "expected_rev": note["rev"], "expected_rev_at": note["rev_at"],
                "expected_device_id": note["device_id"]})
        self.assertEqual(ctx.exception.status, 409)

    def test_recover_draft_saves_current_and_rejects_stale_base(self):
        note = self.storage.add_note(title="当前", body="服务端", folder="原分组")
        uid = note["uid"]
        payload = {"title": "草稿", "body": "本机未保存", "tags": "", "folder": "",
                   "expected_rev": note["rev"], "expected_rev_at": note["rev_at"],
                   "expected_device_id": note["device_id"]}
        self.storage.update_note(uid, body="新内容")
        with self.assertRaises(ApiError) as ctx:
            self.call("POST", f"/api/notes/{uid}/draft/restore", payload)
        self.assertEqual(ctx.exception.status, 409)
        latest = self.storage.get_note(uid)
        payload.update(expected_rev=latest["rev"], expected_rev_at=latest["rev_at"],
                       expected_device_id=latest["device_id"])
        _, result = self.call("POST", f"/api/notes/{uid}/draft/restore", payload)
        self.assertEqual(result["note"]["body"], "本机未保存")
        self.assertEqual(self.storage.note_revisions(uid)[0]["body"], "新内容")
        self.assertEqual(self.storage.note_revisions(uid)[0]["folder"], "原分组")
        restored = self.storage.restore_note_revision(self.storage.note_revisions(uid)[0]["id"])
        self.assertEqual(restored["folder"], "原分组")

    def test_save_rejects_newer_remote_version(self):
        note = self.storage.add_note(body="打开时")
        self.storage.update_note(note["uid"], body="同步的新内容")
        with self.assertRaises(ApiError) as ctx:
            self.call("PUT", f"/api/notes/{note['uid']}", {
                "body": "未保存的编辑", "expected_rev": note["rev"],
                "expected_rev_at": note["rev_at"], "expected_device_id": note["device_id"]})
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(self.storage.get_note(note["uid"])["body"], "同步的新内容")

    def test_trash_permanent_delete_keeps_sync_tombstone(self):
        note = self.storage.add_note(title="删除", body="正文")
        uid = note["uid"]
        with self.assertRaises(ApiError):
            self.call("DELETE", f"/api/notes/{uid}/trash")
        self.call("DELETE", f"/api/notes/{uid}")
        self.call("DELETE", f"/api/notes/{uid}/trash")
        self.assertEqual(self.call("GET", "/api/notes/trash")[1]["items"], [])
        tombstone = self.storage.get_note(uid)
        self.assertEqual((tombstone["deleted_at"], tombstone["body"]), (-1, ""))
        with self.assertRaises(ApiError):
            self.call("POST", f"/api/notes/{uid}/trash/restore")
        self.assertIn(uid, [row["uid"] for row in self.storage.snapshot_rows()["notes"]])
        peer = Storage(os.path.join(self.d, "peer.db"))
        try:
            peer.apply_remote_note(tombstone)
            self.assertEqual(peer.trashed_notes(), [])
            self.assertIsNone(peer.restore_deleted_note(uid))
        finally:
            peer.close()

    def test_trash_restore_api(self):
        _, result = self.call("POST", "/api/notes", {"title": "恢复测试"})
        uid = result["note"]["uid"]
        self.call("DELETE", f"/api/notes/{uid}")
        _, result = self.call("GET", "/api/notes/trash")
        self.assertEqual([n["uid"] for n in result["items"]], [uid])
        _, result = self.call("POST", f"/api/notes/{uid}/trash/restore")
        self.assertFalse(result["note"]["deleted"])
        self.assertEqual(self.call("GET", "/api/notes/trash")[1]["items"], [])

    def test_note_list_filters_folder_before_pagination_and_search(self):
        for index in range(105):
            self.storage.add_note(title=f"目标 {index}", folder="工作", tags="重点")
        self.storage.add_note(title="目标 其他组", folder="生活", tags="重点")
        self.storage.add_note(title="目标 未分组", tags="重点")
        query = {"folder": ["工作"], "q": ["目标"], "tag": ["重点"],
                 "page_size": ["100"], "page": ["2"]}
        _, result = self.call("GET", "/api/notes", query=query)
        self.assertEqual(result["total"], 105)
        self.assertEqual(len(result["items"]), 5)
        self.assertTrue(all(note["folder"] == "工作" for note in result["items"]))
        self.assertEqual({g["name"] for g in result["groups"]}, {"工作", "生活"})
        _, ungrouped = self.call("GET", "/api/notes", query={"folder": [""]})
        self.assertEqual(ungrouped["total"], 1)
        self.assertEqual(ungrouped["items"][0]["folder"], "")
        _, all_notes = self.call("GET", "/api/notes")
        self.assertEqual(all_notes["total"], 107)

    def test_export_job_completes_and_exposes_result(self):
        from vigil.api.jobs import job_get
        self.storage.add_note(title="导出", body="内容")
        _, result = self.call("POST", "/api/notes/export")
        job_id = result["job_id"]
        job_get(job_id)["thread"].join(timeout=10)
        _, status = self.call("GET", f"/api/notes/export/{job_id}")
        self.assertEqual(status["status"], "done")
        self.assertEqual(status["result"]["notes"], 1)
        self.assertTrue(os.path.isfile(job_get(job_id)["path"]))
        with self.assertRaises(ApiError):
            self.call("GET", "/api/notes/export/00000000000000000000000000000000")

    def test_export_saves_to_preselected_directory_before_completion(self):
        from vigil.api.jobs import job_get
        note = self.storage.add_note(title="先选目录", body="正文")
        _, result = self.call("POST", "/api/notes/export", {
            "note_uids": [note["uid"]], "format": "markdown", "target_dir": self.d})
        job_id = result["job_id"]
        job_get(job_id)["thread"].join(timeout=10)
        _, status = self.call("GET", f"/api/notes/export/{job_id}")
        self.assertEqual(status["status"], "done")
        self.assertTrue(os.path.isfile(status["result"]["path"]))
        with open(status["result"]["path"], encoding="utf-8") as exported:
            self.assertEqual(exported.read(), "正文")
        with self.assertRaises(ApiError):
            self.call("POST", "/api/notes/export", {"target_dir": "不存在的目录"})

    def test_single_markdown_export_and_desktop_save(self):
        from vigil.api.jobs import job_get
        note = self.storage.add_note(title="单篇", body="正文\n![图片](/api/notes/file/example)")
        _, result = self.call("POST", "/api/notes/export", {
            "note_uids": [note["uid"]], "format": "markdown"})
        job_id = result["job_id"]
        job_get(job_id)["thread"].join(timeout=10)
        _, status = self.call("GET", f"/api/notes/export/{job_id}")
        self.assertEqual(status["status"], "done")
        _, saved = self.call("POST", f"/api/notes/export/{job_id}/save", {"target_dir": self.d})
        self.assertTrue(saved["path"].endswith(".md"))
        with open(saved["path"], encoding="utf-8") as exported:
            self.assertEqual(exported.read(), note["body"])
        with self.assertRaises(ApiError):
            self.call("POST", "/api/notes/export", {"format": "markdown"})

    def test_selected_export_and_desktop_save(self):
        from vigil.api.jobs import job_get
        import zipfile
        first = self.storage.add_note(title="保留", body="保留正文")
        self.storage.add_note(title="排除", body="不应导出")
        _, result = self.call("POST", "/api/notes/export", {"note_uids": [first["uid"]]})
        job_id = result["job_id"]
        job_get(job_id)["thread"].join(timeout=10)
        _, saved = self.call("POST", f"/api/notes/export/{job_id}/save", {"target_dir": self.d})
        with zipfile.ZipFile(saved["path"]) as archive:
            manifest = json.loads(archive.read("manifest.json"))
            self.assertEqual([note["uid"] for note in manifest["notes"]], [first["uid"]])
            self.assertEqual(archive.read(manifest["notes"][0]["path"]).decode(), "保留正文")
        with self.assertRaises(ApiError):
            self.call("POST", "/api/notes/export", {"note_uids": []})
        with self.assertRaises(ApiError):
            self.call("POST", f"/api/notes/export/{job_id}/save", {"target_dir": "不存在的目录"})

    def test_export_job_cancellation_removes_partial_file(self):
        from vigil.api.jobs import job_get
        entered = threading.Event()
        release = threading.Event()
        def slow_export(storage, path, should_stop, progress):
            with open(path, "wb") as output:
                output.write(b"partial")
            entered.set()
            self.assertTrue(release.wait(5))
            self.assertTrue(should_stop())
            raise InterruptedError("取消")
        with mock.patch("vigil.api.note_exports.note_export.export_notes", side_effect=slow_export):
            _, result = self.call("POST", "/api/notes/export")
            job_id = result["job_id"]
            self.assertTrue(entered.wait(5))
            self.call("POST", f"/api/notes/export/{job_id}/cancel")
            release.set()
            job_get(job_id)["thread"].join(timeout=5)
        self.assertEqual(job_get(job_id)["status"], "cancelled")
        self.assertFalse(os.path.exists(job_get(job_id)["path"]))

    def test_search_excerpt_includes_late_match_and_code(self):
        body = "前文 " * 100 + "\n```python\nrare_needle = 42\n```"
        self.storage.add_note(title="代码笔记", body=body)
        _, result = self.call("GET", "/api/notes", query={"q": ["rare_needle"]})
        self.assertEqual(result["total"], 1)
        self.assertIn("rare_needle", result["items"][0]["excerpt"])

    def test_backlinks_follow_uid_ignore_code_and_deleted_sources(self):
        target = self.storage.add_note(title="目标")
        uid = target["uid"]
        source = self.storage.add_note(title="来源", body=f"[旧标题](#/notes/{uid})")
        self.storage.add_note(title="代码", body=f"```md\n[目标](#/notes/{uid})\n```\n`[目标](#/notes/{uid})`")
        deleted = self.storage.add_note(title="已删除", body=f"[目标](#/notes/{uid})")
        self.storage.delete_note(deleted["uid"])
        self.storage.update_note(uid, title="新标题")
        _, result = self.call("GET", f"/api/notes/{uid}/backlinks")
        self.assertEqual([item["uid"] for item in result["items"]], [source["uid"]])
        self.storage.update_note(source["uid"], body="链接已移除")
        self.assertEqual(self.call("GET", f"/api/notes/{uid}/backlinks")[1]["items"], [])

    def test_note_link_parser_skips_images_and_fenced_or_inline_code(self):
        from vigil.note_links import linked_note_ids
        uid = "12345678-1234-1234-1234-123456789abc"
        text = (f"![图片](#/notes/{uid})\n~~~md\n[围栏](#/notes/{uid})\n~~~\n"
                f"`[行内](#/notes/{uid})`\n")
        self.assertEqual(linked_note_ids(text), set())
        self.assertEqual(linked_note_ids(text + f"[带\\]括号](#/notes/{uid})"), {uid})

    def test_note_list_paginates_without_omitting_large_library(self):
        for i in range(205):
            self.storage.add_note(title=f"笔记 {i}")
        pages = [self.call("GET", "/api/notes", query={"page": [str(page)], "page_size": ["100"]})[1]
                 for page in (1, 2, 3)]
        self.assertEqual([len(page["items"]) for page in pages], [100, 100, 5])
        self.assertEqual(pages[0]["total"], 205)
        self.assertEqual(len({n["uid"] for page in pages for n in page["items"]}), 205)

    def test_recent_notes_are_local_reads_not_edits_and_exclude_deleted(self):
        note = self.storage.add_note(title="最初标题")
        uid = note["uid"]
        self.call("POST", f"/api/notes/{uid}/visit")
        self.assertEqual(self.storage.get_note(uid)["rev"], note["rev"])
        self.storage.update_note(uid, title="新标题")
        _, recent = self.call("GET", "/api/notes/recent")
        self.assertEqual([(n["uid"], n["title"]) for n in recent["items"]], [(uid, "新标题")])
        self.storage.delete_note(uid)
        self.assertEqual(self.call("GET", "/api/notes/recent")[1]["items"], [])
        with self.assertRaises(ApiError):
            self.call("POST", f"/api/notes/{uid}/visit")

    def test_recent_visits_remain_ordered_in_same_millisecond(self):
        first = self.storage.add_note(title="第一篇")
        second = self.storage.add_note(title="第二篇")
        with mock.patch("vigil.storage.notes.now_ms", return_value=42):
            self.storage.touch_note_visit(first["uid"])
            self.storage.touch_note_visit(second["uid"])
            self.storage.touch_note_visit(first["uid"])
        self.assertEqual([n["uid"] for n in self.storage.recent_notes()],
                         [first["uid"], second["uid"]])

    def test_create_todo_from_note_retains_source(self):
        note = self.storage.add_note(title="项目纪要", body="准备材料")
        uid = note["uid"]
        _, result = self.call("POST", f"/api/notes/{uid}/todos", {
            "title": "准备材料", "notes": "准备材料的细节"})
        item = result["item"]
        self.assertEqual((item["source"], item["source_note_uid"], item["notes"]),
                         ("note", uid, "准备材料的细节"))
        self.assertEqual(self.storage.get_todo(item["id"])["source_note_uid"], uid)
        self.storage.delete_note(uid)
        with self.assertRaises(ApiError):
            self.call("POST", f"/api/notes/{uid}/todos", {"title": "不能创建"})

    def test_ocr_note_saves_image_and_full_edited_text(self):
        import base64
        image = b"\x89PNG\r\n\x1a\nexample-image"
        text = "修改后的文字\n第二行"
        _, result = self.call("POST", "/api/ocr/save-note", {
            "image": base64.b64encode(image).decode("ascii"), "text": text})
        note = self.storage.get_note(result["note"]["uid"])
        attachments = self.storage.note_attachments(note["uid"])
        self.assertEqual(len(attachments), 1)
        self.assertIn(text, note["body"])
        self.assertIn(f"/api/notes/file/{attachments[0]['sha256']}", note["body"])
        with open(notes_mod.blob_abspath(self.storage, self.storage.get_blob(attachments[0]["sha256"])), "rb") as saved:
            self.assertEqual(saved.read(), image)

    def test_ocr_note_rolls_back_note_if_attachment_fails(self):
        from vigil import ocr_notes
        with mock.patch.object(self.storage, "add_attachment", side_effect=RuntimeError("附件失败")):
            with self.assertRaises(RuntimeError):
                ocr_notes.save_ocr_note(self.storage, b"\x89PNG\r\n\x1a\nimage", "文字")
        self.assertEqual(self.storage.count_notes(), 0)

    def test_ocr_note_rejects_invalid_image(self):
        import base64
        with self.assertRaises(ApiError):
            self.call("POST", "/api/ocr/save-note", {
                "image": base64.b64encode(b"not-image").decode("ascii"), "text": "文字"})

    def test_ocr_note_can_save_image_without_recognized_text(self):
        import base64
        image = b"\x89PNG\r\n\x1a\nempty-result-image"
        _, result = self.call("POST", "/api/ocr/save-note", {
            "image": base64.b64encode(image).decode("ascii"), "text": ""})
        self.assertEqual(result["note"]["title"], "截图识字")
        self.assertEqual(len(result["note"]["attachments"]), 1)

    def test_desktop_ocr_bridge_saves_real_note(self):
        from vigil import ocr_notes
        from vigil.desktop.ocr_panel import _PanelApi
        from vigil.tools import ocr_tools
        ocr_tools.set_ocr_note_saver(lambda image, text: ocr_notes.save_ocr_note(self.storage, image, text))
        self.addCleanup(ocr_tools.set_ocr_note_saver, None)
        result = _PanelApi("原文", "", b"\x89PNG\r\n\x1a\nbridge-image").save_note("编辑后")
        self.assertTrue(result["ok"])
        note = self.storage.get_note(result["uid"])
        self.assertIn("编辑后", note["body"])
        self.assertEqual(len(self.storage.note_attachments(note["uid"])), 1)

    def test_ocr_note_preserves_large_original_and_recreates_missing_blob(self):
        from vigil import ocr_notes
        image = b"\x89PNG\r\n\x1a\n" + b"x" * (600 * 1024)
        with mock.patch.object(notes_mod, "_convert_webp_inplace") as convert:
            first = ocr_notes.save_ocr_note(self.storage, image, "首次")
            blob = self.storage.get_blob(self.storage.note_attachments(first["uid"])[0]["sha256"])
            path = notes_mod.blob_abspath(self.storage, blob)
            os.remove(path)
            self.storage.set_blob_download(blob["sha256"], "missing")
            second = ocr_notes.save_ocr_note(self.storage, image, "再次")
            convert.assert_not_called()
        self.assertEqual(self.storage.get_blob(blob["sha256"])["download_state"], "present")
        self.assertEqual(self.storage.get_blob(blob["sha256"])["refs"], 2)
        self.assertEqual(len(self.storage.note_attachments(second["uid"])), 1)
        with open(path, "rb") as saved:
            self.assertEqual(saved.read(), image)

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

    def test_conflict_ack_is_scoped_to_revision(self):
        self.storage.append_sync_conflicts([
            {"uid": "a", "title": "A", "revision_id": 1},
            {"uid": "b", "title": "B", "revision_id": 2}])
        self.call("POST", "/api/sync/conflicts/1/ack")
        self.assertEqual([c["revision_id"] for c in self.call("GET", "/api/sync/status")[1]["conflicts"]], [2])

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
        cls.server.server_close()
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

    def test_export_download_http(self):
        import zipfile
        from vigil.api.jobs import job_get
        req = urllib.request.Request(self.url("/api/notes/export"), method="POST",
                                     data=b"{}", headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req) as response:
            job_id = json.load(response)["job_id"]
        job_get(job_id)["thread"].join(timeout=10)
        with urllib.request.urlopen(self.url(f"/api/notes/export/{job_id}/download")) as response:
            self.assertEqual(response.headers.get_content_type(), "application/zip")
            self.assertIn("attachment", response.headers["Content-Disposition"])
            with zipfile.ZipFile(io.BytesIO(response.read())) as archive:
                self.assertIn("manifest.json", archive.namelist())

    def test_ocr_note_image_round_trip_over_http(self):
        import base64
        image = b"\x89PNG\r\n\x1a\nocr-http-image"
        payload = json.dumps({"image": base64.b64encode(image).decode("ascii"),
                              "text": "识别后修改的文字"}).encode("utf-8")
        request = urllib.request.Request(self.url("/api/ocr/save-note"), method="POST", data=payload,
                                         headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request) as response:
            result = json.load(response)
        note = result["note"]
        self.assertIn("识别后修改的文字", note["body"])
        self.assertEqual(len(note["attachments"]), 1)
        with urllib.request.urlopen(self.url(note["attachments"][0]["url"])) as response:
            self.assertEqual(response.read(), image)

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
