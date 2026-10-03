"""storage_memory：帧 CRUD / FTS 检索 / 过滤 / 保留期方法 / 活动区间查询。"""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.storage import Storage, now_ms


class MemoryStorageTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self._td.name, "v.db"))
        self.base = now_ms() - 1000

    def tearDown(self):
        self.storage.close()
        self._td.cleanup()

    def _frame(self, i, app="chrome", title="文档", text="", ts=None):
        ts = ts or (self.base + i * 1000)
        fid = self.storage.add_screen_frame(ts, f"2026-10-0{i}", app, title,
                                            f"frames/x/{i}.jpg", f"{i:016x}")
        if text:
            self.storage.update_frame_ocr(fid, text, 5, "done")
        return fid

    # ---------- 帧 ----------

    def test_fts_chinese_and_title(self):
        self._frame(1, text="屏幕记忆是本地优先的功能")
        self._frame(2, app="code", title="server.py - 项目")
        rows, total = self.storage.search_frames(q="屏幕记忆")
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]["text"], "屏幕记忆是本地优先的功能")
        rows, total = self.storage.search_frames(q="server")
        self.assertEqual(total, 1)
        self.assertEqual(rows[0]["app"], "code")

    def test_like_fallback_when_no_fts(self):
        self._frame(1, text="回落的中文检索")
        self.storage._fts_ok = False
        rows, total = self.storage.search_frames(q="中文")
        self.assertEqual(total, 1)
        self.storage._fts_ok = True

    def test_ocr_update_reindexes(self):
        fid = self._frame(1)   # 无文字
        rows, total = self.storage.search_frames(q="补录")
        self.assertEqual(total, 0)
        self.storage.update_frame_ocr(fid, "后补录的识别文字", 1, "done")
        rows, total = self.storage.search_frames(q="补录")
        self.assertEqual(total, 1)

    def test_browse_filters_and_paging(self):
        for i in range(5):
            self._frame(i, app="a" if i % 2 else "b")
        rows, total = self.storage.search_frames()
        self.assertEqual(total, 5)
        self.assertEqual(rows[0]["ts"], self.base + 4 * 1000)   # 时间倒序
        rows, total = self.storage.search_frames(app="a")
        self.assertEqual(total, 2)
        rows, total = self.storage.search_frames(limit=2, offset=0)
        self.assertEqual(len(rows), 2)

    def test_since_filter(self):
        self._frame(1, ts=now_ms() - 10 * 86400000)
        self._frame(2, ts=now_ms() - 1000)
        rows, total = self.storage.search_frames(since_ms=now_ms() - 86400000)
        self.assertEqual(total, 1)

    def test_frame_apps_and_stats(self):
        self._frame(1, app="chrome")
        self._frame(2, app="chrome")
        self._frame(3, app="code")
        apps = self.storage.frame_apps()
        self.assertEqual(apps[0], {"app": "chrome", "n": 2})
        stats = self.storage.frames_stats("2026-10-01")
        self.assertEqual(stats["count"], 1)
        self.assertGreater(stats["last_ts"], 0)

    def test_clear_images_and_delete_rows(self):
        fid_old = self._frame(1, ts=now_ms() - 10 * 86400000)
        fid_new = self._frame(2, ts=now_ms() - 1000)
        freed = self.storage.clear_frame_images(now_ms() - 7 * 86400000)
        self.assertEqual(freed, ["frames/x/1.jpg"])
        self.assertEqual(self.storage.get_screen_frame(fid_old)["file"], "")
        self.assertNotEqual(self.storage.get_screen_frame(fid_new)["file"], "")
        n, files = self.storage.delete_frames(now_ms() - 400 * 86400000)
        self.assertEqual((n, files), (0, []))     # 老帧 ts 不够 400 天，不该删
        n, files = self.storage.delete_frames(None)
        self.assertEqual(n, 2)
        # 帧 1 的 file 已被上一步清空，随行删除只剩帧 2 的文件
        self.assertEqual(files, ["frames/x/2.jpg"])
        self.assertIsNone(self.storage.get_screen_frame(fid_new))

    # ---------- 活动区间 ----------

    def test_activity_day_range_daysapps(self):
        self.storage.add_activity_events([
            {"day": "2026-10-01", "start_ts": 1000, "end_ts": 61000,
             "app": "code", "title": "a", "seconds": 60},
            {"day": "2026-10-01", "start_ts": 61000, "end_ts": 121000,
             "app": "chrome", "title": "b", "seconds": 60},
            {"day": "2026-10-03", "start_ts": 1000, "end_ts": 31000,
             "app": "code", "title": "c", "seconds": 30},
        ])
        rows = self.storage.activity_day("2026-10-01")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["app"], "code")
        rows = self.storage.activity_events_range("2026-10-01", "2026-10-03")
        self.assertEqual(len(rows), 3)
        days = self.storage.activity_days_apps("2026-10-01", "2026-10-03")
        # 按天分组：10-01 两应用共 120s，10-03 一个 30s
        self.assertEqual(len(days), 3)
        by = {(d["day"], d["app"]): d["seconds"] for d in days}
        self.assertEqual(by[("2026-10-01", "code")], 60)
        self.assertEqual(by[("2026-10-03", "code")], 30)

    def test_activity_guards_and_prune(self):
        # 非法行不落库
        self.assertEqual(self.storage.add_activity_events([
            {"day": "bad", "start_ts": 5000, "end_ts": 1000, "app": "x", "title": "", "seconds": 0},
            {"day": "2026-10-01", "start_ts": 0, "end_ts": 0, "app": "", "title": "", "seconds": 0},
        ]), 0)
        self.storage.add_activity_events([
            {"day": "2026-09-01", "start_ts": 1000, "end_ts": 2000, "app": "a", "title": "", "seconds": 1},
            {"day": "2026-10-01", "start_ts": 1000, "end_ts": 2000, "app": "a", "title": "", "seconds": 1},
        ])
        self.assertEqual(self.storage.prune_activity("2026-09-15"), 1)
        self.assertEqual(len(self.storage.activity_day("2026-10-01")), 1)
        self.assertEqual(self.storage.clear_activity(), 1)
        self.assertEqual(self.storage.activity_day("2026-10-01"), [])

    def test_memory_fts_rebuild_on_old_db(self):
        """老库首次启用 memory_fts：清标记后重建应能搜到已有帧文字。"""
        fid = self._frame(1, text="重建索引验证")
        self.storage.set_setting("memory_fts_v1", False)
        with self.storage._lock:
            self.storage._db.execute("DELETE FROM memory_fts")
            self.storage._db.commit()
        _, total = self.storage.search_frames(q="重建")
        self.assertEqual(total, 0)
        self.storage._rebuild_memory_fts()
        self.storage.set_setting("memory_fts_v1", True)
        _, total = self.storage.search_frames(q="重建")
        self.assertEqual(total, 1)


if __name__ == "__main__":
    unittest.main()
