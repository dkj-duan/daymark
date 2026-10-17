"""FTS5 全文检索：查询构造、各域索引同步、LIKE 回落与索引重建。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.storage import Storage
from vigil.storage.util import fts_match, fts_seg_text


class FtsMatchTest(unittest.TestCase):
    """fts_match 是查询侧的唯一入口，结果直接决定走 FTS 还是回落 LIKE。"""

    def test_char_segmented_phrase(self):
        # 逐字短语 = 子串语义："日志" 要能命中 "开发日志"
        self.assertEqual(fts_match("开发日志"), '"开 发 日 志"')

    def test_tokens_anded(self):
        self.assertEqual(fts_match("记录 布局"), '"记 录" "布 局"')

    def test_ascii_digits_case_preserved(self):
        # 大小写交给 unicode61 折叠，查询侧原样保留
        self.assertEqual(fts_match("Search 2026"), '"S e a r c h" "2 0 2 6"')

    def test_punctuation_falls_back(self):
        for q in ("100%", "a_b", "v.mp4", "c++", "日志!"):
            self.assertIsNone(fts_match(q), q)

    def test_empty_returns_none(self):
        for q in ("", "   ", None):
            self.assertIsNone(fts_match(q))

    def test_seg_text_joins_chars(self):
        self.assertEqual(fts_seg_text("中文ab"), "中 文 a b")
        self.assertEqual(fts_seg_text(None), "")
        self.assertEqual(fts_seg_text(""), "")


class SearchFtsTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.assertTrue(self.st._fts_ok, "测试环境需支持 FTS5")

    def tearDown(self):
        self.st.close()

    # ---------- 各域：增改删都要跟着动 ----------

    def test_entries_search_update_delete(self):
        day = "2026-03-01"
        keep = self.st.add_report_entry(day=day, content="重构记录页布局")
        drop = self.st.add_report_entry(day=day, content="修复监控误报")
        self.assertEqual(len(self.st.report_entries(q="记录")), 1)
        self.assertEqual(len(self.st.report_entries(q="记录 布局")), 1)   # 词间 AND
        self.assertEqual(self.st.report_entries(q="记录 不存在"), [])
        self.st.update_report_entry(keep, content="改写成别的内容")
        self.assertEqual(self.st.report_entries(q="记录"), [])
        self.assertEqual(len(self.st.report_entries(q="改写成")), 1)
        self.st.delete_report_entry(drop)
        self.assertEqual(self.st.report_entries(q="修复"), [])
        self.assertEqual(self.st.count_report_entries(q="改写成"), 1)

    def test_note_search_tombstone_and_resurrect(self):
        n = self.st.add_note(title="量子力学笔记", body="叠加态与纠缠的推导", tags="物理")
        self.assertEqual(len(self.st.search_notes("量子")), 1)
        self.assertEqual(len(self.st.notes(q="量子")), 1)
        self.assertEqual(len(self.st.search_notes("推导")), 1)   # 子串命中正文
        self.st.update_note(n["uid"], body="只讲纠缠不讲别的")
        self.assertEqual(self.st.search_notes("叠加态"), [])
        self.st.delete_note(n["uid"])
        self.assertEqual(self.st.search_notes("纠缠"), [])       # 墓碑即搜不到
        # LWW 合并可能把墓碑改回活笔记且不碰正文——索引留着原文才找得回
        self.st._db.execute("UPDATE notes SET deleted_at = NULL WHERE uid = ?",
                            (n["uid"],))
        self.st._db.commit()
        self.assertEqual(len(self.st.search_notes("纠缠")), 1)

    def test_todo_clip_devlog_report(self):
        self.st.add_todo("写采购申请", notes="对比三家供应商")
        self.assertEqual(len(self.st.search_todos("采购")), 1)
        self.assertEqual(len(self.st.todos(q="供应商")), 1)

        self.st.add_clipboard_item("text", "https://example.com/page",
                                   text_preview="example url")
        self.assertEqual(len(self.st.clipboard_items(q="example")), 1)
        self.assertEqual(self.st.count_clipboard_items(q="example"), 1)

        self.st.save_devlog("2026-03-01", title="日志提示词",
                            content="加了不得虚构的硬约束")
        self.assertEqual(len(self.st.list_devlogs(q="虚构 硬约束")), 1)

        self.st.save_report("weekly", "2026-W01", "# 工作周报\n\n- 重构记录页布局")
        self.assertEqual(len(self.st.list_reports(q="周报 布局")), 1)

    def test_punctuation_query_hits_via_like_fallback(self):
        self.st.add_report_entry(day="2026-03-01", content="完成度 100% 上线")
        self.st.add_report_entry(day="2026-03-01", content="完成度 未知 上线")
        hits = self.st.report_entries(q="100%")
        self.assertEqual(len(hits), 1)
        self.assertIn("100%", hits[0]["content"])
        self.assertEqual(self.st.report_entries(q="a_b"), [])

    def test_like_fallback_when_fts_unavailable(self):
        """SQLite 没编 FTS5 的环境靠 _fts_ok=False 整体回落，行为与 LIKE 一致。"""
        self.st.add_report_entry(day="2026-03-01", content="重构记录页布局")
        self.st._fts_ok = False
        try:
            self.assertEqual(len(self.st.report_entries(q="记录")), 1)
            self.assertEqual(len(self.st.report_entries(q="记录 布局")), 1)
        finally:
            self.st._fts_ok = True

    # ---------- 索引生命周期 ----------

    def test_rebuild_restores_missing_index(self):
        n = self.st.add_note(title="丢失的笔记", body="重建后要能搜到")
        self.st.add_todo("重建待办")
        self.st._db.execute("DELETE FROM search_index")
        self.st._db.commit()
        self.assertEqual(self.st.search_notes("重建后"), [])
        self.st.set_setting("search_index_v1", False)
        self.st._migrate()                          # 清标记重跑 = 强制重建
        self.assertEqual(len(self.st.search_notes("重建后")), 1)
        self.assertEqual(len(self.st.search_todos("重建待办")), 1)
        self.assertEqual(len(self.st.search_notes("丢失的笔记")), 1)
        self.st._migrate()                          # 重复重建不产生重复行
        self.assertEqual(len(self.st.search_notes("重建后")), 1)
        self.st.delete_note(n["uid"])

    def test_backfill_includes_tombstones_but_query_hides(self):
        n = self.st.add_note(title="墓碑也要进索引", body="x")
        self.st.delete_note(n["uid"])
        self.st._db.execute("DELETE FROM search_index")
        self.st._db.commit()
        self.st.set_setting("search_index_v1", False)
        self.st._migrate()
        row = self.st._db.execute(
            "SELECT COUNT(*) AS n FROM search_index WHERE kind = 'note'"
        ).fetchone()
        self.assertEqual(row["n"], 1)               # 回填保留墓碑行
        self.assertEqual(self.st.search_notes("墓碑"), [])


class SearchApiFtsTest(unittest.TestCase):
    """/api/search 走同一套索引，返回分组形状不变。"""

    def setUp(self):
        import threading
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, path, query=None):
        return self.api.handle("GET", path, query or {}, {})

    def test_groups_hit_via_fts(self):
        self.storage.add_report_entry(day="2026-03-01", content="重构记录页布局")
        self.storage.add_todo("写采购申请")
        n = self.storage.add_note(title="量子笔记", body="叠加态")
        status, data = self.call("/api/search", {"q": ["记录"]})
        self.assertEqual(status, 200)
        self.assertEqual(len(data["entries"]), 1)
        self.assertEqual(len(self.call("/api/search", {"q": ["采购"]})[1]["todos"]), 1)
        self.assertEqual(len(self.call("/api/search", {"q": ["量子"]})[1]["notes"]), 1)
        empty = self.call("/api/search", {"q": [""]})[1]
        self.assertEqual(empty["notes"], [])
        self.storage.delete_note(n["uid"])


class NovelTextSearchEscapeTest(unittest.TestCase):
    """search_novel_text 的 LIKE 回落：`100%` / `a_b` 按字面匹配，不当通配符。

    标点词天然回落 LIKE（fts_match 只认字母数字），所以这组用例不需要关 FTS。
    """

    def setUp(self):
        self.st = Storage(":memory:")
        self.novel = self.st.add_novel(title="测试书")
        self.ch_lit = self.st.add_chapter(self.novel["uid"], title="完成度")
        self.st.update_chapter(self.ch_lit["id"],
                               body="进度 100% 完成，代号 a_b。")
        self.ch_wild = self.st.add_chapter(self.novel["uid"], title="数字")
        self.st.update_chapter(self.ch_wild["id"],
                               body="进度 1000 完成，代号 axb。")

    def tearDown(self):
        self.st.close()

    def _ids(self, q):
        return [h["chapter_id"]
                for h in self.st.search_novel_text(self.novel["uid"], q)]

    def test_percent_matches_literal_only(self):
        # 不转义时 % 是通配符：1000 那章会被误命中；转义没配 ESCAPE 又会全落空
        self.assertEqual(self._ids("100%"), [self.ch_lit["id"]])

    def test_underscore_matches_literal_only(self):
        # 不转义时 _ 匹配任意单字符：axb 那章会被误命中
        self.assertEqual(self._ids("a_b"), [self.ch_lit["id"]])

    def test_plain_word_unaffected(self):
        # 普通词不受转义影响：走 FTS 或 LIKE 都该照常命中
        self.assertEqual(self._ids("1000"), [self.ch_wild["id"]])
        self.assertEqual(sorted(self._ids("进度")),
                         sorted([self.ch_lit["id"], self.ch_wild["id"]]))


if __name__ == "__main__":
    unittest.main()
