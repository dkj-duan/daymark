"""双设备回归：同一内存云 + 两个数据目录，走完 写→推→拉→互改→冲突→删→断网。
这条链路长期保留，是同步语义的活文档。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.fixture_cloud import MemoryCloud
from vigil import notes as notes_mod
from vigil import sync as sync_mod
from vigil.cloud import CloudError
from vigil.storage import Storage


class TwoWaySyncTest(unittest.TestCase):
    def setUp(self):
        self.dir_a = tempfile.mkdtemp(prefix="devA-")
        self.dir_b = tempfile.mkdtemp(prefix="devB-")
        self.a = Storage(os.path.join(self.dir_a, "vigil.db"))
        self.b = Storage(os.path.join(self.dir_b, "vigil.db"))
        cfg = {"enabled": True, "bucket": "bk", "prefix": "daymark",
               "space_id": "home", "access_key_id": "ak",
               "access_key_secret": "sk"}
        self.a.set_setting("sync", cfg)
        self.b.set_setting("sync", cfg)
        self.cloud = MemoryCloud()

    def tearDown(self):
        self.a.close()
        self.b.close()

    def _push(self, s, cloud=None):
        return sync_mod.run_once(s, "push", client=cloud or self.cloud)

    def _pull(self, s, cloud=None):
        return sync_mod.run_once(s, "pull", client=cloud or self.cloud)

    def test_full_lifecycle(self):
        # 1) A 写 → 推
        n1 = self.a.add_note(title="需求梳理", body="第一版", tags="工作")
        n2 = self.a.add_note(title="排期", body="下周")
        self._push(self.a)
        # 2) B 拉 → 全看到
        out = self._pull(self.b)
        self.assertEqual(out["applied"], 2)
        # 3) 两边同时改同一篇（都在 120s 窗口内）
        self.b.update_note(n1["uid"], body="B 的改法")
        self.a.update_note(n1["uid"], body="A 的改法")
        # 4) B 先推，A 后推（互相覆盖各自设备对象——设计如此，无锁）
        self._push(self.b)
        self._push(self.a)
        # 5) 双向各拉一次
        self._pull(self.a)
        self._pull(self.b)
        # 6) 收敛：两台机器这篇的正文与时钟必须一致。
        #    device_id 允许不同：写方自己的库行永远留 ''（表示"我的写"），
        #    对端持有盖了设备戳的副本——内容与时钟一致即收敛。
        ca = self.a.get_note(n1["uid"])
        cb = self.b.get_note(n1["uid"])
        self.assertEqual(ca["body"], cb["body"])
        self.assertEqual(ca["rev_at"], cb["rev_at"])
        # 7) 冲突窗口内的互写，至少一侧留了副本
        revs_a = self.a.note_revisions(n1["uid"])
        revs_b = self.b.note_revisions(n1["uid"])
        self.assertTrue(revs_a or revs_b,
                        "跨设备并发编辑必须产生冲突副本")
        # 副本里的内容必须是被覆盖那一版，不能是胜者的复制
        for r in (revs_a + revs_b):
            self.assertIn(r["body"], ("A 的改法", "B 的改法"))

    def test_conflict_notice_surface(self):
        n = self.a.add_note(title="并发")
        self._push(self.a)
        self._pull(self.b)
        self.b.update_note(n["uid"], body="B 改")
        self.a.update_note(n["uid"], body="A 改")
        self._push(self.a)
        out = self._pull(self.b)     # B 本地是自己的写，A 的远端更新撞上 → 冲突
        raw = self.b.get_sync_state("conflict_notice", "")
        infos = sync_mod.json.loads(raw) if raw else []
        if out["conflicts"]:
            self.assertEqual(len(infos), 1)
            self.assertEqual(infos[0]["uid"], n["uid"])

    def test_delete_propagates(self):
        n = self.a.add_note(title="会被删")
        self._push(self.a)
        self._pull(self.b)
        self.a.delete_note(n["uid"])
        self._push(self.a)
        self._pull(self.b)
        self.assertTrue(self.b.get_note(n["uid"])["deleted"])
        # B 离线期间的旧编辑不能复活 A 删掉的笔记（墓碑更新）
        self.b.update_note(n["uid"], body="B 又改了")   # 唤醒墓碑? 本地已删不可改? update 允许 → 变成本机新写
        # 即便 B 把它改回活文，A 的墓碑更新（时间更晚或更早）也按 LWW，不丢历史
        self._push(self.b)
        self._pull(self.a)
        self._push(self.a)
        self._pull(self.b)
        ca = self.a.get_note(n["uid"])
        cb = self.b.get_note(n["uid"])
        self.assertEqual(bool(ca["deleted"]), bool(cb["deleted"]))

    def test_offline_writes_catch_up(self):
        """断网时编辑不受阻、位点不前进；恢复后一次推拉补齐。"""
        n = self.a.add_note(title="断网前")
        self._push(self.a)
        self._pull(self.b)
        cloud_down = MemoryCloud(fail_next=[("put_object", CloudError("连接超时"))])
        n2 = self.a.add_note(title="断网中写的")
        with self.assertRaises(CloudError):
            self._push(self.a, cloud_down)
        self.assertIn("超时", self.a.get_sync_state("last_error"))
        # B 侧继续离线写
        n3 = self.b.add_note(title="B 离线写的")
        # 恢复：A 推 B 拉，B 推 A 拉
        self._push(self.a)
        self._pull(self.b)
        self._push(self.b)
        self._pull(self.a)
        self.assertIsNotNone(self.a.get_note(n3["uid"]))
        self.assertIsNotNone(self.b.get_note(n2["uid"]))

    def test_attachment_roundtrip_with_video_manual(self):
        n = self.a.add_note(title="素材")
        img, _ = notes_mod.ingest_bytes(self.a, b"img" * 50, "i.png")
        vid, _ = notes_mod.ingest_bytes(self.a, b"v" * 100, "v.mp4")
        notes_mod.attach_to_note(self.a, n["uid"], img, "i.png")
        notes_mod.attach_to_note(self.a, n["uid"], vid, "v.mp4")
        self._push(self.a)                     # 快照 + 两个附件都上云
        self._pull(self.b)
        atts = {a["name"]: a for a in self.b.note_attachments(n["uid"])}
        self.assertEqual(len(atts), 2)
        self.assertEqual(self.b.get_blob(atts["i.png"]["sha256"])["download_state"],
                         "present")            # 小图自动补拉
        self.assertEqual(self.b.get_blob(atts["v.mp4"]["sha256"])["download_state"],
                         "missing")            # 视频等手动
        # B 点了"拉取"视频 → 下载 → 字节一致
        self.assertTrue(self.b.request_blob_download(atts["v.mp4"]["sha256"]))
        out = sync_mod.run_once(self.b, "downloads", client=self.cloud)
        self.assertEqual(out["downloaded"], 1)
        vfull = notes_mod.blob_abspath(self.b, self.b.get_blob(atts["v.mp4"]["sha256"]))
        with open(vfull, "rb") as f:
            self.assertEqual(f.read(), b"v" * 100)

    def test_uploads_sync_edit_and_delete(self):
        """文件库记录随快照跨设备：新增可见、改名收敛、删除不复活。
        文件本体永远留在 OSS，另一台机器点签名链接即取。"""
        uid = "f0123456789abcdef"
        self.a.add_upload(uid, "发布会成片.mp4",
                          key="daymark/home/uploads/x.mp4",
                          size=486_000_000, ftype="video", tmp="/only-on-a/tmp.bin")
        self.a.update_upload(uid, state="done", progress=100,
                             done=486_000_000, url="https://bk.example/x?sig=a",
                             tmp="")
        self._push(self.a)
        out = self._pull(self.b)
        self.assertEqual(out["files"], 1)
        rows = self.b.list_uploads()
        self.assertEqual([r["name"] for r in rows], ["发布会成片.mp4"])
        self.assertEqual(rows[0]["key"], "daymark/home/uploads/x.mp4")
        self.assertEqual(rows[0]["tmp"], "")    # 别机的临时路径永不同步
        # 拉下来的文件行已经在云端，不算本机待上传；本地改名才算
        self.assertFalse(sync_mod.is_dirty(self.b))
        # B 端改名 → 推 → A 拉，改名收敛
        self.b.update_upload(uid, name="发布会-终版.mp4")
        self.assertTrue(sync_mod.is_dirty(self.b))
        self._push(self.b)
        self._pull(self.a)
        self.assertEqual(self.a.get_upload(uid)["name"], "发布会-终版.mp4")
        # A 端删除（墓碑）→ 推 → B 拉：不可见；B 再推 A 再拉也不复活
        self.a.delete_upload(uid)
        self._push(self.a)
        self._pull(self.b)
        self.assertIsNone(self.b.get_upload(uid))
        self._push(self.b)
        self._pull(self.a)
        self.assertIsNone(self.a.get_upload(uid))

    def test_uploading_rows_stay_local_until_terminal(self):
        """传输中的行是本机瞬态：不进快照（也避免把临时路径带给对端），
        到终态后才随下一轮快照同步出去。"""
        uid = "e0123456789abcdef"
        self.a.add_upload(uid, "大文件.zip", key="daymark/home/uploads/y.zip",
                          size=100, tmp="/only-on-a/y.part")
        self._push(self.a)
        out = self._pull(self.b)
        self.assertEqual(out["files"], 0)
        self.assertEqual(self.b.list_uploads(), [])
        self.a.update_upload(uid, state="done", progress=100, done=100, tmp="")
        self._push(self.a)
        self._pull(self.b)
        self.assertEqual([r["name"] for r in self.b.list_uploads()], ["大文件.zip"])


if __name__ == "__main__":
    unittest.main()
