"""同步核心：merge_rows 纯函数表驱动 + 快照往返 + push/pull 闭环（内存云）
+ 脏字段容错（2026-10-15 日期字符串把整轮 pull 打死的事故回归）。

merge_rows 是全方案唯一"错了会丢用户数据"的地方，测试密度最高。
"""
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_cloud import MemoryCloud
from vigil.cloud import CloudError
from vigil.storage import Storage, to_int
from vigil.sync import (SNAPSHOT_FORMAT, SnapshotError, auto_sync_on,
                        build_snapshot, cfg_ready, discover_spaces, device_id,
                        fav_content, is_dirty, merge_rows, note_content,
                        parse_snapshot, run_once, settings, snapshot_bytes)

# 真实事故里的两种脏时间格式（rookie-f09505 快照 16 行 created_at 就长这样）
DIRTY_DT = "2026-10-14 23:52:36"
DIRTY_ISO = "2026-10-15T01:24:27"


def ms_of(text, fmt="%Y-%m-%d %H:%M:%S"):
    """测试期望值：日期字符串 → 本地时区毫秒（与 to_int 同一把尺，独立算）。"""
    return int(time.mktime(time.strptime(text, fmt))) * 1000


def mkrow(uid, rev_at, device, title="t", body="b", deleted=None):
    return {"uid": uid, "title": title, "body": body, "tags": "", "day": "",
            "pinned": False, "device_id": device, "rev": 1, "rev_at": rev_at,
            "created_at": rev_at, "updated_at": rev_at, "deleted_at": deleted}


class BlobGoneTerminalTest(unittest.TestCase):
    """补拉 404 的收敛：gone 终态不再进补拉队列、快照不再携带（孤儿
    元数据此前在设备间无限传染重试）；手动点「拉取」仍可救回。"""

    def _st(self):
        import tempfile
        from vigil.storage import Storage
        td = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(td, True))
        return Storage(td + "/t.db")

    def test_gone_excluded_from_pending_and_snapshot(self):
        st = self._st()
        st.ensure_blob("aa" * 32, size=10)
        st.blob_mark_gone("aa" * 32, "云端下载 404 （…）：对象或桶不存在")
        self.assertEqual(st.pending_download_blobs(), [])
        self.assertEqual([b["sha256"] for b in st.snapshot_rows()["blobs"]], [])
        counts = st.blob_state_counts()
        self.assertEqual(counts["gone"], 1)

    def test_gone_recoverable_by_manual_request(self):
        st = self._st()
        st.ensure_blob("bb" * 32, size=10)
        st.blob_mark_gone("bb" * 32, "404")
        self.assertTrue(st.request_blob_download("bb" * 32))
        self.assertEqual(len(st.pending_download_blobs()), 1)

    def test_give_up_marks_only_404_errors(self):
        st = self._st()
        for sha, err in (("cc" * 32, "云端下载 404 （…）：对象或桶不存在"),
                         ("dd" * 32, "连接超时")):
            st.ensure_blob(sha, size=1)
            st.blob_download_fail(sha, err)
        n = st.blob_give_up_missing()
        self.assertEqual(n, 1)               # 只有 404 被标记，超时继续退避
        # 404 行已是 gone：不进补拉队列、不进快照（不再传染）；
        # 超时行保持 error 退避（退避到期后回队列重试）
        self.assertEqual([b["sha256"] for b in st.snapshot_rows()["blobs"]],
                         ["dd" * 32])
        row = st._fetch_one(
            "SELECT download_state FROM blobs WHERE sha256 = ?", ("dd" * 32,))
        self.assertEqual(row["download_state"], "error")
        self.assertEqual(st.blob_state_counts()["gone"], 1)


class MergeRowsTest(unittest.TestCase):
    U = "note-uid-1"

    def test_remote_new_apply(self):
        loc = mkrow(self.U, 1000, "A")
        rem = mkrow(self.U, 2000, "B", title="新")
        plan = merge_rows({"note-uid-1": loc}, [rem])
        # 两边都是"别的设备"的时间线差异：只按 LWW 走，不算我的并发冲突
        self.assertEqual(plan["apply"], [rem])
        self.assertEqual(plan["conflicts"], [])
        # 但若本地这边是本机自己的写，就要判冲突
        plan2 = merge_rows({"note-uid-1": mkrow(self.U, 1000, "")}, [rem],
                           my_device="me")
        self.assertEqual(len(plan2["conflicts"]), 1)

    def test_remote_older_skip(self):
        loc = mkrow(self.U, 5000, "", title="本地新")
        rem = mkrow(self.U, 2000, "B")
        plan = merge_rows({self.U: loc}, [rem])
        self.assertEqual(plan["apply"], [])
        self.assertEqual(plan["skipped"], 1)

    def test_same_device_replay_idempotent(self):
        row = mkrow(self.U, 1000, "B", title="同样")
        plan = merge_rows({self.U: dict(row)}, [dict(row)])
        self.assertEqual(plan["apply"], [])
        self.assertEqual(plan["skipped"], 1)

    def test_conflict_within_window(self):
        """跨设备 120s 内互写且内容不同 → 远端落库 + 冲突记录。"""
        loc = mkrow(self.U, 100_000, "", title="本地版")       # device_id='' = 本机写
        rem = mkrow(self.U, 160_000, "B", title="远端版")
        plan = merge_rows({self.U: loc}, [rem])
        self.assertEqual(len(plan["conflicts"]), 1)
        self.assertEqual(plan["apply"], [rem])
        self.assertEqual(plan["conflicts"][0]["local"]["title"], "本地版")

    def test_offline_edit_is_preserved_beyond_two_minutes(self):
        loc = mkrow(self.U, 100_000, "")
        rem = mkrow(self.U, 100_000 + 600_000, "B", title="远端版")
        plan = merge_rows({self.U: loc}, [rem], my_device="A")
        self.assertEqual(plan["conflicts"], [{"uid": self.U, "local": loc, "remote": rem}])
        self.assertEqual(plan["apply"], [rem])

    def test_remote_delete_keeps_local_live_version(self):
        loc = mkrow(self.U, 1000, "A", title="本机改动")
        rem = mkrow(self.U, 2000, "B", deleted=2000)
        plan = merge_rows({self.U: loc}, [rem], my_device="A")
        self.assertEqual(plan["apply"], [rem])
        self.assertEqual(plan["conflicts"][0]["local"], loc)

    def test_delete_is_normal_write(self):
        """远端墓碑更新 → 应用（删除生效）；本地更新的墓碑不被旧写复活。"""
        loc = mkrow(self.U, 1000, "A", title="在")
        rem = mkrow(self.U, 2000, "B", deleted=2000)
        plan = merge_rows({self.U: loc}, [rem])
        self.assertEqual(plan["apply"], [rem])
        # 本地墓碑 vs 远端更旧的活写：跳过，不复活
        loc2 = mkrow(self.U, 5000, "", deleted=5000)
        rem2 = mkrow(self.U, 2000, "B")
        plan2 = merge_rows({self.U: loc2}, [rem2])
        self.assertEqual(plan2["apply"], [])

    def test_conflict_not_for_deleted(self):
        """一边已删的 LWW 不算并发冲突（删除是明确意图，不用留副本）。"""
        loc = mkrow(self.U, 100_000, "", deleted=100_000)
        rem = mkrow(self.U, 130_000, "B")
        plan = merge_rows({self.U: loc}, [rem])
        self.assertEqual(plan["conflicts"], [])

    def test_same_device_update_no_conflict(self):
        loc = mkrow(self.U, 1000, "B", title="旧")
        rem = mkrow(self.U, 2000, "B", title="新")
        plan = merge_rows({self.U: loc}, [rem])
        self.assertEqual(plan["conflicts"], [])
        self.assertEqual(plan["apply"], [rem])

    def test_content_equality_ignores_meta(self):
        a = mkrow(self.U, 1000, "")
        b = mkrow(self.U, 1000, "")
        b["rev"] = 9
        self.assertEqual(note_content(a), note_content(b))

    def test_favorites_merge_by_repo(self):
        """收藏没有 uid：LWW 的身份字段是 repo，AI 解读算用户可见内容。"""
        loc = {"repo": "acme/demo", "name": "旧", "desc": "", "url": "",
               "stars": 1, "lang": "", "topics": "[]", "ai": "",
               "rev_at": 1000, "device_id": ""}
        rem = dict(loc, name="新", ai="解读", rev_at=1_000_000, device_id="B")
        plan = merge_rows({"acme/demo": loc}, [rem], my_device="A",
                          content=fav_content, id_key="repo")
        self.assertEqual(plan["apply"], [rem])
        plan2 = merge_rows({"acme/demo": rem}, [dict(loc, rev_at=900_000)],
                           my_device="A", content=fav_content, id_key="repo")
        self.assertEqual(plan2["apply"], [])       # 远端更旧，跳过


class SnapshotTest(unittest.TestCase):
    def test_roundtrip_gzip(self):
        d = tempfile.mkdtemp()
        s = Storage(os.path.join(d, "t.db"))
        s.add_note(title="快", body="内容", tags="x")
        snap = build_snapshot(s, device_id(s), "default")
        raw = snapshot_bytes(snap)
        self.assertTrue(raw[:2] == b"\x1f\x8b")
        back = parse_snapshot(raw)
        self.assertEqual(back["format"], SNAPSHOT_FORMAT)
        self.assertEqual(len(back["notes"]), 1)
        self.assertEqual(back["notes"][0]["title"], "快")

    def test_reject_newer_format(self):
        data = snapshot_bytes({"format": SNAPSHOT_FORMAT + 3, "notes": []})
        with self.assertRaises(SnapshotError):
            parse_snapshot(data)

    def test_accept_plain_json(self):
        snap = parse_snapshot(b'{"format": 1, "notes": []}')
        self.assertEqual(snap["notes"], [])

    def test_snapshot_includes_favorites_and_stamps_device(self):
        s = Storage(os.path.join(tempfile.mkdtemp(), "t.db"))
        self.addCleanup(s.close)
        s.gh_fav_add({"repo": "acme/demo", "name": "acme/demo",
                      "topics": ["ai"], "ai": "解读"})
        # 模拟老库迁移出来的收藏（没有设备戳）；出端必须补上
        s._db.execute("UPDATE gh_favs SET device_id = ''")
        s._db.commit()
        snap = build_snapshot(s, "devA", "default")
        self.assertEqual(snap["format"], SNAPSHOT_FORMAT)
        self.assertEqual(snap["gh_favs"][0]["repo"], "acme/demo")
        self.assertEqual(snap["gh_favs"][0]["device_id"], "devA")


class PushPullTest(unittest.TestCase):
    def setUp(self):
        self.dir_a = tempfile.mkdtemp(prefix="a-")
        self.dir_b = tempfile.mkdtemp(prefix="b-")
        self.a = Storage(os.path.join(self.dir_a, "vigil.db"))
        self.b = Storage(os.path.join(self.dir_b, "vigil.db"))
        self.cloud = MemoryCloud()
        self.cfg = {"enabled": True, "provider": "oss", "bucket": "bk",
                    "prefix": "daymark", "space_id": "sp1", "region": "oss-cn-x",
                    "access_key_id": "ak", "access_key_secret": "sk",
                    "image_pull_max_mb": 20}
        self.a.set_setting("sync", self.cfg)   # run_once 从 storage 读配置
        self.b.set_setting("sync", self.cfg)

    def tearDown(self):
        self.a.close()
        self.b.close()

    def test_push_pull_roundtrip(self):
        n = self.a.add_note(title="A 写的", body="正文", tags="工作")
        res = run_once(self.a, "push", client=self.cloud)
        self.assertEqual(res["notes"], 1)

        out = run_once(self.b, "pull", client=self.cloud)
        self.assertEqual(out["applied"], 1)
        got = self.b.get_note(n["uid"])
        self.assertIsNotNone(got)
        self.assertEqual(got["title"], "A 写的")
        # 快照给本机写盖了设备戳：对端知道这篇是谁写的
        self.assertEqual(got["device_id"], device_id(self.a))

    def test_follow_up_edits_with_older_clock_do_not_create_conflicts(self):
        first = self.a.add_note(body="A 的原文")
        run_once(self.a, "push", client=self.cloud)
        run_once(self.b, "pull", client=self.cloud)

        with mock.patch("vigil.storage.sync.now_ms", return_value=first["rev_at"] - 10000):
            self.b.update_note(first["uid"], body="B 第一次编辑")
            latest = self.b.update_note(first["uid"], body="B 第二次编辑")
        self.assertGreater(latest["rev_at"], first["rev_at"])

        run_once(self.b, "push", client=self.cloud)
        pulled = run_once(self.a, "pull", client=self.cloud)
        self.assertEqual(pulled["conflicts"], 0)
        self.assertEqual(self.a.get_note(first["uid"])["body"], latest["body"])
        self.assertEqual(self.a.note_revisions(first["uid"]), [])

    def test_pull_does_not_overwrite_edit_during_merge_planning(self):
        note = self.a.add_note(body="远端")
        run_once(self.a, "push", client=self.cloud)
        planned = threading.Event()
        release = threading.Event()
        edited = threading.Event()
        errors = []
        original = merge_rows
        def delayed_merge(*args, **kwargs):
            result = original(*args, **kwargs)
            planned.set()
            if not release.wait(5):
                raise RuntimeError("测试等待超时")
            return result
        def pull():
            try:
                run_once(self.b, "pull", client=self.cloud)
            except Exception as exc:
                errors.append(exc)
        def edit():
            self.b.update_note(note["uid"], body="本机编辑")
            edited.set()
        self.b.add_note(uid=note["uid"], body="旧版", rev_at=1)
        with mock.patch("vigil.sync.merge_rows", side_effect=delayed_merge):
            reader = threading.Thread(target=pull)
            reader.start()
            self.assertTrue(planned.wait(5))
            writer = threading.Thread(target=edit)
            writer.start()
            try:
                self.assertFalse(edited.wait(0.2))
            finally:
                release.set()
                reader.join(5)
                writer.join(5)
        self.assertEqual(errors, [])
        self.assertTrue(edited.is_set())
        self.assertEqual(self.b.get_note(note["uid"])["body"], "本机编辑")

    def test_tombstone_sync(self):
        n = self.a.add_note(title="要删")
        run_once(self.a, "push", client=self.cloud)
        run_once(self.b, "pull", client=self.cloud)
        self.a.delete_note(n["uid"])
        run_once(self.a, "push", client=self.cloud)
        run_once(self.b, "pull", client=self.cloud)
        self.assertTrue(self.b.get_note(n["uid"])["deleted"])
        self.assertEqual(self.b.count_notes(), 0)

    def test_conflict_notice_survives_later_pull_until_acknowledged(self):
        note = self.a.add_note(body="初始")
        run_once(self.a, "push", client=self.cloud)
        run_once(self.b, "pull", client=self.cloud)
        local = self.b.update_note(note["uid"], body="本机")
        self.a.update_note(note["uid"], body="远端")
        self.a._db.execute("UPDATE notes SET rev_at = ? WHERE uid = ?",
                           (local["rev_at"] + 10, note["uid"]))
        self.a._db.commit()
        run_once(self.a, "push", client=self.cloud)
        self.assertEqual(run_once(self.b, "pull", client=self.cloud)["conflicts"], 1)
        first = self.b.sync_conflicts()
        self.assertEqual(len(first), 1)
        run_once(self.b, "pull", client=self.cloud)
        self.assertEqual(self.b.sync_conflicts(), first)
        self.b.ack_sync_conflict(first[0]["revision_id"])
        self.assertEqual(self.b.sync_conflicts(), [])
        self.assertIsNotNone(self.b.get_note_revision(first[0]["revision_id"]))

    def test_pull_rolls_back_note_when_conflict_notice_write_fails(self):
        note = self.a.add_note(body="远端内容")
        run_once(self.a, "push", client=self.cloud)
        with mock.patch.object(self.b, "append_sync_conflicts", side_effect=RuntimeError("写入失败")):
            with self.assertRaises(RuntimeError):
                run_once(self.b, "pull", client=self.cloud)
        self.assertIsNone(self.b.get_note(note["uid"]))

    def test_attachment_metadata_sync_and_download(self):
        from vigil import notes as notes_mod
        n = self.a.add_note(title="带图")
        data = b"png-bytes" * 10
        blob, _ = notes_mod.ingest_bytes(self.a, data, "p.png")
        notes_mod.attach_to_note(self.a, n["uid"], blob, "p.png")
        run_once(self.a, "push", client=self.cloud)   # 快照 + 附件一起上云

        out = run_once(self.b, "pull", client=self.cloud)
        self.assertEqual(out["downloaded"], 1)        # 小图自动补拉
        atts = self.b.note_attachments(n["uid"])
        self.assertEqual(len(atts), 1)
        self.assertEqual(atts[0]["kind"], "image")
        self.assertEqual(atts[0]["download_state"], "present")
        full = notes_mod.blob_abspath(self.b, self.b.get_blob(atts[0]["sha256"]))
        with open(full, "rb") as f:
            self.assertEqual(f.read(), data)

    def test_video_stays_manual(self):
        from vigil import notes as notes_mod
        n = self.a.add_note(title="带视频")
        blob, _ = notes_mod.ingest_bytes(self.a, b"vid" * 10, "c.mp4")
        notes_mod.attach_to_note(self.a, n["uid"], blob, "c.mp4")
        run_once(self.a, "push", client=self.cloud)
        out = run_once(self.b, "pull", client=self.cloud)
        self.assertEqual(out.get("downloaded", 0), 0)   # 视频不自动拉
        att = self.b.note_attachments(n["uid"])[0]
        self.assertEqual(att["download_state"], "missing")
        sha = att["sha256"]
        self.assertTrue(self.b.request_blob_download(sha))
        out2 = run_once(self.b, "downloads", client=self.cloud)
        self.assertEqual(out2["downloaded"], 1)
        self.assertEqual(self.b.get_blob(sha)["download_state"], "present")

    def test_same_file_two_devices_upload_once(self):
        """同图两台各传一次：第二台 HEAD 命中直接跳过，云端只存一份。"""
        from vigil import notes as notes_mod
        data = b"same-image" * 5
        n1 = self.a.add_note(title="A 图")
        blob_a, _ = notes_mod.ingest_bytes(self.a, data, "x.png")
        notes_mod.attach_to_note(self.a, n1["uid"], blob_a, "x.png")
        run_once(self.a, "push", client=self.cloud)
        run_once(self.b, "pull", client=self.cloud)     # B 下载到位（upload_state 仍 local）
        n2 = self.b.add_note(title="B 图")
        self.b.add_attachment(n2["uid"], blob_a["sha256"], kind="image", name="x.png")
        puts_before = len([c for c in self.cloud.calls if c[0] == "resumable_upload"])
        run_once(self.b, "push", client=self.cloud)
        puts = [c for c in self.cloud.calls if c[0] == "resumable_upload"]
        self.assertEqual(len(puts), puts_before)        # HEAD 命中，没有重传
        keys = [k for k in self.cloud.store if "/files/" in k]
        self.assertEqual(len(keys), 1)

    def test_pulled_rows_are_not_upload_dirty(self):
        """拉下来的行已经在云端：不能因为它们的 updated_at 比本机上次推送新
        就一直显示「待上传」（全局同步菜单会一直亮着）。"""
        n = self.a.add_note(title="A 写的")
        run_once(self.a, "push", client=self.cloud)
        run_once(self.b, "pull", client=self.cloud)
        self.assertFalse(is_dirty(self.b))
        self.b.update_note(n["uid"], title="B 改")
        self.assertTrue(is_dirty(self.b))

    def test_remote_blob_metadata_is_not_upload_dirty(self):
        """远端只有元数据、本机没有字节的 blob：download_state=missing，
        不是待上传（upload_state 的 local 只是列默认值，不能单独判脏）。"""
        s = Storage(os.path.join(tempfile.mkdtemp(), "t.db"))
        self.addCleanup(s.close)
        s.set_sync_state("last_push_at", 1)
        sha = "a" * 64
        s.ensure_blob(sha, size=10)          # upload=local / download=missing
        s._blob_ref(sha, 1)
        s._db.commit()
        self.assertFalse(is_dirty(s))
        s._db.execute("UPDATE blobs SET download_state = 'present' WHERE sha256 = ?",
                      (sha,))
        s._db.commit()
        self.assertTrue(is_dirty(s))         # 真有本机字节且没上云才算脏

    def test_pull_rejects_newer_format(self):
        dev = "ghost-device"
        key = f"daymark/sp1/v1/devices/{dev}.json"
        self.cloud.store[key] = snapshot_bytes(
            {"format": SNAPSHOT_FORMAT + 1, "notes": []})
        with self.assertRaises(SnapshotError):
            run_once(self.b, "pull", client=self.cloud)
        self.assertIn("升级", self.b.get_sync_state("last_error"))

    def test_favorite_push_pull_update_and_tombstone(self):
        """收藏跟快照跨设备同步：AI 解读保留，元数据 LWW，删除写墓碑。"""
        self.a.gh_fav_add({
            "repo": "acme/demo", "name": "acme/demo", "desc": "演示",
            "stars": 10, "lang": "Python", "topics": ["ai"], "ai": "解读",
        })
        self.assertTrue(is_dirty(self.a))
        a_rev = self.a.snapshot_rows()["gh_favs"][0]["rev_at"]
        res = run_once(self.a, "push", client=self.cloud)
        self.assertEqual(res["favs"], 1)
        self.assertFalse(is_dirty(self.a))

        out = run_once(self.b, "pull", client=self.cloud)
        self.assertEqual(out["favs"], 1)
        self.assertFalse(is_dirty(self.b))    # 刚拉下来的收藏不算本机待上传
        got = self.b.gh_fav_get("acme/demo")
        self.assertEqual(got["ai"], "解读")
        self.assertEqual(got["topics"], ["ai"])

        # B 更新元数据：只改字段，已生成的 AI 解读不能被清掉。
        # 跨机 HLC 不可控，测试里显式把 B 的版本推到 A 之后（确定性 LWW）。
        self.b.gh_fav_add({"repo": "acme/demo", "name": "acme/demo-b",
                           "stars": 99, "topics": ["ai"]})
        self.assertEqual(self.b.gh_fav_get("acme/demo")["ai"], "解读")
        b_rev = int(a_rev) + 1_000_000
        self.b._db.execute(
            "UPDATE gh_favs SET rev_at = ?, updated_at = ? WHERE repo = ?",
            (b_rev, b_rev, "acme/demo"))
        self.b._db.commit()
        run_once(self.b, "push", client=self.cloud)
        out = run_once(self.a, "pull", client=self.cloud)
        self.assertEqual(out["favs"], 1)
        self.assertEqual(self.a.gh_fav_get("acme/demo")["stars"], 99)

        # A 删除：墓碑晚于 B 的更新，B 拉取后也消失（墓碑参与 LWW）
        self.a.gh_fav_remove("acme/demo")
        self.a._db.execute(
            "UPDATE gh_favs SET rev_at = ?, updated_at = ? WHERE repo = ?",
            (b_rev + 1000, b_rev + 1000, "acme/demo"))
        self.a._db.commit()
        self.assertTrue(is_dirty(self.a))
        run_once(self.a, "push", client=self.cloud)
        out = run_once(self.b, "pull", client=self.cloud)
        self.assertEqual(out["favs"], 1)
        self.assertIsNone(self.b.gh_fav_get("acme/demo"))

    def test_push_failure_records_error(self):
        self.a.add_note(title="x")
        cloud = MemoryCloud(fail_next=[("put_object", CloudError("云端上传被拒绝 403"))])
        with self.assertRaises(CloudError):
            run_once(self.a, "push", client=cloud)
        self.assertIn("403", self.a.get_sync_state("last_error"))
        # 恢复后能推上去（断网恢复补齐）
        res = run_once(self.a, "push", client=MemoryCloud())
        self.assertEqual(res["notes"], 1)


class AutoPushGateTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.s = Storage(os.path.join(self.d, "vigil.db"))

    def tearDown(self):
        self.s.close()

    def _cfg(self, **over):
        cfg = {"enabled": True, "bucket": "bk", "access_key_id": "a",
               "access_key_secret": "b"}
        cfg.update(over)
        return cfg

    def test_disabled(self):
        self.s.set_setting("sync", {"enabled": False, "bucket": ""})
        st = settings(self.s)
        self.assertFalse(st["enabled"])

    def test_cfg_ready(self):
        ok, _ = cfg_ready(self._cfg())
        self.assertTrue(ok)
        ok, err = cfg_ready(self._cfg(bucket=" "))
        self.assertFalse(ok)
        self.assertIn("云存储", err)
        ok, err = cfg_ready(self._cfg(access_key_id=""))
        self.assertFalse(ok)
        self.assertIn("AccessKey", err)

    def test_auto_sync_defaults_clamp_and_policy(self):
        """auto_sync 默认关；auto_sync_sec 钳制在 [60,3600]；
        auto_sync_on = 开关 且 配置就绪（调度器/上传触发共用该判定）。"""
        st = settings(self.s)
        self.assertIn("auto_sync", st)
        self.assertIn("auto_sync_sec", st)
        self.s.set_setting("sync", self._cfg(auto_sync=True, auto_sync_sec=5))
        st = settings(self.s)
        self.assertEqual(st["auto_sync_sec"], 60)      # 下限钳制
        self.assertTrue(auto_sync_on(self.s))
        self.s.set_setting("sync", self._cfg(auto_sync=True))   # 配置就绪 + 开 → 开
        self.assertTrue(auto_sync_on(self.s))
        self.s.set_setting("sync", self._cfg(auto_sync=True, bucket=" "))  # 配置没就绪
        self.assertFalse(auto_sync_on(self.s))
        self.s.set_setting("sync", self._cfg())        # 默认关
        self.assertFalse(auto_sync_on(self.s))


class DiscoverTest(unittest.TestCase):
    def test_discover_spaces(self):
        cloud = MemoryCloud()
        cloud.store = {
            "daymark/sp1/v1/meta.json": b"{}",
            "daymark/sp2/v1/meta.json": b"{}",
            "daymark/sp1/v1/devices/d.json": b"{}",
            "other/x.json": b"{}",
        }
        spaces = discover_spaces(cloud, {"prefix": "daymark"})
        self.assertEqual(spaces, ["sp1", "sp2"])


class ToIntGateTest(unittest.TestCase):
    """storage.to_int：同步收/发两端共用的脏标量归一唯一闸。"""

    def test_numeric_passthrough(self):
        self.assertEqual(to_int(1791993181850), 1791993181850)
        self.assertEqual(to_int("1791993181850"), 1791993181850)
        self.assertEqual(to_int(1791993181850.0), 1791993181850)
        self.assertEqual(to_int(True), 1)
        self.assertEqual(to_int(None), 0)
        self.assertEqual(to_int(""), 0)

    def test_datetime_strings_become_ms(self):
        """事故的两种格式都转毫秒；带毫秒尾巴的 ISO 也能转。"""
        self.assertEqual(to_int(DIRTY_DT), ms_of(DIRTY_DT))
        self.assertEqual(to_int(DIRTY_ISO), ms_of(DIRTY_ISO, "%Y-%m-%dT%H:%M:%S"))
        self.assertEqual(to_int(DIRTY_ISO + ".123"), ms_of(DIRTY_ISO, "%Y-%m-%dT%H:%M:%S"))

    def test_unparseable_falls_back_and_logs(self):
        """解析不了回落 default 并记 warning——不许静默吞（也不许抛）。"""
        with self.assertLogs("vigil.storage", level="WARNING") as cm:
            got = to_int("不是时间", default=7)
        self.assertEqual(got, 7)
        self.assertTrue(any("不是时间" in line for line in cm.output))


class DirtyRowTest(unittest.TestCase):
    """对端/本机行混进日期字符串：落库各 int() 触点与 LWW 裁决都不许抛
    （2026-10-15 事故：rookie-f09505 的 16 行 created_at 是字符串，
    `int()` 让此后每一轮 pull 全部失败）。"""

    def _storage(self):
        s = Storage(os.path.join(tempfile.mkdtemp(), "t.db"))
        self.addCleanup(s.close)
        return s

    def test_merge_rows_dirty_rev_at(self):
        """rev_at 是日期字符串：merge_rows 不抛，按解析后的毫秒走 LWW。"""
        rem = mkrow("u1", DIRTY_DT, "B")
        loc_older = mkrow("u1", ms_of(DIRTY_DT) - 1000, "", title="本地稍旧")
        plan = merge_rows({"u1": loc_older}, [rem])
        self.assertEqual(plan["apply"], [rem])          # 远端新 → 应用
        loc_newer = mkrow("u1", ms_of(DIRTY_DT) + 60_000, "", title="本地更新")
        plan2 = merge_rows({"u1": loc_newer}, [rem])
        self.assertEqual(plan2["apply"], [])            # 本地新 → 远端跳过
        self.assertEqual(plan2["skipped"], 1)

    def test_apply_remote_note_dirty_times_land_as_integer_ms(self):
        s = self._storage()
        row = mkrow("u1", DIRTY_DT, "B", title="远端")
        row["created_at"] = DIRTY_DT
        row["updated_at"] = DIRTY_ISO
        s.apply_remote_note(row)
        got = s.get_note("u1")
        self.assertEqual(got["rev_at"], ms_of(DIRTY_DT))
        self.assertEqual(got["created_at"], ms_of(DIRTY_DT))
        self.assertEqual(got["updated_at"], ms_of(DIRTY_ISO, "%Y-%m-%dT%H:%M:%S"))
        self.assertFalse(got["deleted"])
        cols = s._db.execute(
            "SELECT typeof(rev_at) a, typeof(created_at) b, typeof(updated_at) c "
            "FROM notes WHERE uid = 'u1'").fetchone()
        self.assertEqual((cols["a"], cols["b"], cols["c"]),
                         ("integer", "integer", "integer"))

    def test_apply_remote_note_dirty_tombstone_stays_deleted(self):
        """脏 deleted_at：能转毫秒按毫秒记删除；转不了也按"已删"保守处理
        （墓碑永不清理的既有口径——宁可留墓碑，不赌复活）。"""
        s = self._storage()
        row_a = mkrow("u2", 1000, "B", deleted=DIRTY_DT)
        s.apply_remote_note(row_a)
        got_a = s.get_note("u2")
        self.assertTrue(got_a["deleted"])
        self.assertEqual(got_a["deleted_at"], ms_of(DIRTY_DT))
        row_b = mkrow("u3", 1000, "B", deleted="乱码值")
        with self.assertLogs("vigil.storage", level="WARNING"):
            s.apply_remote_note(row_b)
        got_b = s.get_note("u3")
        self.assertTrue(got_b["deleted"])               # 有值即已删
        typeof = s._db.execute(
            "SELECT typeof(deleted_at) t FROM notes WHERE uid = 'u3'").fetchone()
        self.assertEqual(typeof["t"], "integer")         # 库里不留 TEXT

    def test_apply_remote_attachment_dirty_fields(self):
        s = self._storage()
        att = {"id": "a1", "note_uid": "n1", "sha256": "ab" * 32, "kind": "file",
               "name": "f.txt", "caption": "", "position": "3",
               "device_id": "B", "rev_at": DIRTY_DT,
               "created_at": DIRTY_ISO, "deleted_at": None, "size": 7}
        self.assertEqual(s.apply_remote_attachment(att), "added")
        rows = s.note_attachments("n1")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["position"], 3)
        self.assertEqual(rows[0]["rev_at"], ms_of(DIRTY_DT))
        self.assertEqual(rows[0]["created_at"], ms_of(DIRTY_ISO, "%Y-%m-%dT%H:%M:%S"))
        # 同一行再拉一次（rev_at 相等）→ 幂等 unchanged
        self.assertEqual(s.apply_remote_attachment(att), "unchanged")


class PushPullDirtyTest(unittest.TestCase):
    """push/pull 闭环两端的脏字段护栏（复用 PushPullTest 的内存云骨架）。"""

    def setUp(self):
        self.dir_a = tempfile.mkdtemp(prefix="a-")
        self.dir_b = tempfile.mkdtemp(prefix="b-")
        self.a = Storage(os.path.join(self.dir_a, "vigil.db"))
        self.b = Storage(os.path.join(self.dir_b, "vigil.db"))
        self.cloud = MemoryCloud()
        cfg = {"enabled": True, "provider": "oss", "bucket": "bk",
               "prefix": "daymark", "space_id": "sp1", "region": "oss-cn-x",
               "access_key_id": "ak", "access_key_secret": "sk",
               "image_pull_max_mb": 20}
        self.a.set_setting("sync", cfg)
        self.b.set_setting("sync", cfg)

    def tearDown(self):
        self.a.close()
        self.b.close()

    def test_pull_survives_dirty_device_snapshot(self):
        """对端快照混进日期字符串：整轮 pull 照常完成、last_error 干净。
        这是 2026-10-15「同步任务 pull 失败：invalid literal for int()…」
        的直接回归——修前 apply_remote_note 的 int(created_at) 必抛。"""
        note = mkrow("ghost-1", DIRTY_DT, "ghost-dev", title="远端脏行")
        note["created_at"] = DIRTY_DT
        note["updated_at"] = DIRTY_ISO
        upload = {"id": "up-1", "name": "u.txt", "desc": "", "type": "txt",
                  "key": "k", "size": 4, "done": 4, "progress": 100,
                  "state": "done", "url": "", "error": "",
                  "created_at": DIRTY_ISO, "updated_at": DIRTY_DT,
                  "deleted_at": 0}
        snap = {"format": SNAPSHOT_FORMAT, "app": "daymark",
                "device_id": "ghost-dev", "space_id": "sp1",
                "generated_at": 1792005510007, "notes": [note],
                "attachments": [], "blobs": [], "uploads": [upload]}
        self.cloud.store["daymark/sp1/v1/devices/ghost-dev.json"] = snapshot_bytes(snap)

        out = run_once(self.b, "pull", client=self.cloud)
        self.assertEqual(out["applied"], 1)
        self.assertEqual(out["files"], 1)                # 脏 updated_at 解析后参与 LWW
        self.assertEqual(self.b.get_sync_state("last_error"), "")
        got = self.b.get_note("ghost-1")
        self.assertIsInstance(got["created_at"], int)
        self.assertEqual(got["created_at"], ms_of(DIRTY_DT))

    def test_push_strips_dirty_local_fields(self):
        """本机库混进日期字符串（仓库外直写库）：出快照归一成毫秒，
        别把脏值推上云——对端老版本的 int() 同样会炸。"""
        n = self.a.add_note(title="本机", body="x")
        # SQLite INTEGER 亲和：非数字文本按 TEXT 存，模拟脚本节点/手工改库
        self.a._db.execute(
            "UPDATE notes SET created_at = ?, rev_at = ? WHERE uid = ?",
            (DIRTY_DT, DIRTY_ISO, n["uid"]))
        self.a._db.commit()
        run_once(self.a, "push", client=self.cloud)
        back = parse_snapshot(
            self.cloud.store[f"daymark/sp1/v1/devices/{device_id(self.a)}.json"])
        got = back["notes"][0]
        self.assertEqual(got["created_at"], ms_of(DIRTY_DT))
        self.assertEqual(got["rev_at"], ms_of(DIRTY_ISO, "%Y-%m-%dT%H:%M:%S"))
        self.assertIsInstance(got["created_at"], int)


if __name__ == "__main__":
    unittest.main()
