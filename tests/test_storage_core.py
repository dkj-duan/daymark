"""Storage 启动 / 迁移 / 同步的缺陷回归锁（2026-10 存储层审查）：

① idx_entry_ref 重建迁移不许让带重复行的老库启动即崩——IntegrityError 不是
   OperationalError 的子类，曾从 Storage.__init__ 逸出（每次启动都失败）；
   用户数据绝不自动去重删行。
② 非 FTS 的普通表（share_links 等）不许寄居 FTS_SCHEMA：无 FTS5 时
   executescript 整段中止，表会整批不建（分享链接 no such table）。
③ _hlc_next 读-改-写共享连接必须持锁：并发算出同一 rev_at 会在 LWW
   同毫秒裁决里静默丢掉本机写入。
"""
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.storage import Storage

LOG = "vigil.storage"

# 老库形态：report_entries 还没有 title/author/committed_at 列（启动时由
# _migrate 补列），idx_entry_ref 是 (project_id, ref) 直接唯一——SQLite 唯一
# 索引把 NULL 当互不相等，重复任务条目（project_id=NULL）合法地重复插入。
OLD_ENTRY_SCHEMA = """
CREATE TABLE report_entries (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    day        TEXT NOT NULL,
    project_id INTEGER,
    source     TEXT NOT NULL DEFAULT 'manual',
    content    TEXT NOT NULL,
    tags       TEXT NOT NULL DEFAULT '',
    detail     TEXT NOT NULL DEFAULT '',
    ref        TEXT NOT NULL DEFAULT '',
    created_at INTEGER NOT NULL
);
"""


def _make_db(path, with_old_index=True, rows=()):
    """造老库：可选旧式 idx_entry_ref + 若干 (NULL, ref) 相同的重复行。"""
    db = sqlite3.connect(path)
    try:
        db.executescript(OLD_ENTRY_SCHEMA)
        if with_old_index:
            db.execute("CREATE UNIQUE INDEX idx_entry_ref"
                       " ON report_entries (project_id, ref) WHERE ref != ''")
        for ref in rows:
            db.execute(
                "INSERT INTO report_entries"
                " (day, project_id, content, ref, created_at)"
                " VALUES ('2026-01-01', NULL, '重复任务条目', ?, 1)", (ref,))
        db.commit()
    finally:
        db.close()


def _entry_ref_index_sql(db) -> str:
    row = db.execute("SELECT sql FROM sqlite_master"
                     " WHERE type='index' AND name='idx_entry_ref'").fetchone()
    return (row["sql"] or "") if row else ""


def _entry_rows(db) -> int:
    return db.execute("SELECT COUNT(*) AS n FROM report_entries").fetchone()["n"]


class EntryRefIndexMigrationTest(unittest.TestCase):
    """idx_entry_ref 重建：探测重复 → 保旧索引降级，绝不删用户数据、绝不崩启动。"""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._tmp.name, "vigil.db")

    def tearDown(self):
        self._tmp.cleanup()

    def test_dup_rows_keep_old_index_and_start(self):
        """老库 + 两行 (NULL, ref) 相同：能打开、旧索引还在、有 warning、数据没动。"""
        _make_db(self.path, rows=("task-1", "task-1"))
        with self.assertLogs(LOG, level="WARNING") as cm:
            st = Storage(self.path)
        try:
            sql = _entry_ref_index_sql(st._db)
            self.assertIn("idx_entry_ref", sql)
            self.assertNotIn("IFNULL", sql)        # 旧索引原样保留（去重约束降级）
            self.assertTrue(any("重复" in m for m in cm.output), cm.output)
            self.assertEqual(_entry_rows(st._db), 2)   # 不许去重删行
        finally:
            st.close()

    def test_clean_rows_rebuild_to_ifnull_unique(self):
        """无重复的库：重建成 IFNULL 唯一索引；连续 open 两次幂等。"""
        _make_db(self.path, rows=("task-1", "task-2"))
        st = Storage(self.path)
        try:
            sql = _entry_ref_index_sql(st._db)
            self.assertIn("IFNULL", sql)
            self.assertIn("UNIQUE", sql.upper())
        finally:
            st.close()
        st = Storage(self.path)                        # 第二次 open：不报错、不重复破坏
        try:
            self.assertEqual(_entry_ref_index_sql(st._db), sql)
            self.assertEqual(_entry_rows(st._db), 2)
        finally:
            st.close()

    def test_fresh_db_gets_unique_index(self):
        """新建库也要有去重索引（建索引责任在启动迁移，不在静态 DDL）。"""
        st = Storage(self.path)
        try:
            self.assertIn("IFNULL", _entry_ref_index_sql(st._db))
        finally:
            st.close()

    def test_damaged_db_missing_index_with_dups_still_opens(self):
        """被上一次失败迁移坑过的库（旧索引已丢、重复行还在）：照样能启动。

        这是真实用户第二次启动时的形态——静态 DDL 里的 CREATE UNIQUE INDEX
        同样会对重复行抛 IntegrityError，必须一并兜住。
        """
        _make_db(self.path, with_old_index=False, rows=("task-1", "task-1"))
        with self.assertLogs(LOG, level="WARNING") as cm:
            st = Storage(self.path)
        try:
            self.assertEqual(_entry_ref_index_sql(st._db), "")
            self.assertTrue(any("重复" in m for m in cm.output), cm.output)
            self.assertEqual(_entry_rows(st._db), 2)
        finally:
            st.close()

    def test_create_failure_restores_old_index(self):
        """DROP 后 CREATE 仍失败（如并发插入造成的新重复）：用事先捕获的旧
        索引 SQL 恢复原状——否则旧索引丢失且守卫不再满足＝永久不再重试。"""
        _make_db(self.path, rows=("task-1", "task-2"))
        real_connect = sqlite3.connect
        state = {"failed": False}

        class _RaceConnection(sqlite3.Connection):
            """一次性注入 CREATE 失败，模拟探测与建索引之间的竞态。"""

            def execute(self, sql, *args):
                if (not state["failed"]
                        and sql.strip().upper().startswith("CREATE UNIQUE INDEX IDX_ENTRY_REF")):
                    state["failed"] = True
                    raise sqlite3.IntegrityError(
                        "UNIQUE constraint failed: index 'idx_entry_ref'")
                return super().execute(sql, *args)

        def _connect(*a, **kw):
            kw.setdefault("factory", _RaceConnection)
            return real_connect(*a, **kw)

        with mock.patch("sqlite3.connect", _connect), \
             self.assertLogs(LOG, level="WARNING"):
            st = Storage(self.path)                    # 不许把异常逸出 __init__
        try:
            self.assertTrue(state["failed"])
            sql = _entry_ref_index_sql(st._db)
            self.assertIn("idx_entry_ref", sql)
            self.assertNotIn("IFNULL", sql)            # 旧索引已恢复
            self.assertEqual(_entry_rows(st._db), 2)
        finally:
            st.close()


class _NoFtsConnection(sqlite3.Connection):
    """真降级替身：FTS5 虚拟表 DDL 抛「no such module: fts5」，与未编入 FTS5
    的 SQLite 一致（executescript 中止整段）——不是事后把 _fts_ok 改成 False。

    判定只认 `USING fts5` 建表语句：SCHEMA 注释里也会写到「FTS5」这个词，
    拿裸词判会把主 SCHEMA 误伤成「不支持」。
    """

    def executescript(self, script):
        if "using fts5" in script.lower():
            raise sqlite3.OperationalError("no such module: fts5")
        return super().executescript(script)


class ShareLinksNoFtsTest(unittest.TestCase):
    """无 FTS5 启动：share_links 等非 FTS 表必须照样建起来。"""

    def test_share_link_usable_without_fts5(self):
        real_connect = sqlite3.connect

        def _connect(*a, **kw):
            kw.setdefault("factory", _NoFtsConnection)
            return real_connect(*a, **kw)

        with mock.patch("sqlite3.connect", _connect):
            st = Storage(":memory:")
        try:
            self.assertFalse(st._fts_ok)               # 走的是真降级路径
            link = st.create_share_link("up1", "tok-1",
                                        expires_at=2_000_000_000, max_visits=3)
            self.assertEqual(link["token"], "tok-1")
            self.assertEqual(link["max_visits"], 3)
            self.assertEqual(st.get_share_link("tok-1")["upload_id"], "up1")
            self.assertEqual(st.count_share_visit("tok-1")["visits"], 1)
            # FTS_SCHEMA 只留虚拟表与触发器：其余普通表不陪葬
            names = {r["name"] for r in st._db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue({"share_links", "novel_chapters",
                             "novel_sessions", "countdowns"} <= names, names)
        finally:
            st.close()


class HlcNextConcurrencyTest(unittest.TestCase):
    """_hlc_next 并发取号：单调递增、绝不重复。"""

    def test_concurrent_hlc_never_repeats(self):
        st = Storage(":memory:")
        try:
            n_threads, per_thread = 16, 200
            barrier = threading.Barrier(n_threads)
            got, got_lock = [], threading.Lock()

            def hammer():
                barrier.wait()
                mine = [st._hlc_next() for _ in range(per_thread)]
                with got_lock:
                    got.extend(mine)

            old_interval = sys.getswitchinterval()
            sys.setswitchinterval(1e-5)    # 放大切换频率，逼出读-改-写竞态
            try:
                threads = [threading.Thread(target=hammer) for _ in range(n_threads)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
            finally:
                sys.setswitchinterval(old_interval)
            self.assertEqual(len(got), n_threads * per_thread)
            self.assertEqual(len(set(got)), len(got),
                             "HLC 出现重复值：同毫秒 LWW 裁决会静默丢本机写入")
        finally:
            st.close()


class SettingReadCacheTest(unittest.TestCase):
    """get_setting 读缓存（2026-10 性能优化）的语义锁：

    - 写后立即可见（逐键失效生效），事务回滚后回到旧值；
    - 返回值不得与缓存共享对象——调用方惯用「get 出来原地改再 set 回去」，
      缓存若共享 dict 会把半成品泄漏给下一个读者；
    - 缺失键的默认值语义不受缓存影响。
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.addCleanup(self.storage.close)

    def test_write_invalidates(self):
        self.storage.set_setting("todo", {"a": 1})
        self.assertEqual(self.storage.get_setting("todo")["a"], 1)
        self.storage.set_setting("todo", {"a": 2})
        self.assertEqual(self.storage.get_setting("todo")["a"], 2)

    def test_returned_dict_not_shared_with_cache(self):
        self.storage.set_setting("todo", {"a": 1})
        got = self.storage.get_setting("todo")
        got["a"] = 999                      # 模拟调用方原地改
        got["injected"] = True
        self.assertEqual(self.storage.get_setting("todo"), {"a": 1})

    def test_missing_key_default_stable(self):
        self.assertIsNone(self.storage.get_setting("nope"))
        self.assertEqual(self.storage.get_setting("nope", 7), 7)

    def test_rollback_restores_old_value(self):
        self.storage.set_setting("todo", {"a": 1})
        with self.assertRaises(RuntimeError):
            with self.storage.transaction():
                self.storage.set_setting("todo", {"a": 2})
                raise RuntimeError("boom")
        self.assertEqual(self.storage.get_setting("todo")["a"], 1)


if __name__ == "__main__":
    unittest.main()
