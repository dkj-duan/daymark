"""文件索引独立库（file_index.db）：连接与建表 / 批量双写 / 扫描会话 / 查询。

为什么要独立库：索引本体（百万行、内容 FTS 数 GB）的维护成本不能压在主库的
全局锁上——2026-10-16 实测，每小时整盘增量扫描的收尾要连续持锁 53 秒，期间
截图入库、剪贴板、页面轮询全部排队（日志里 40-50s 的请求簇全对齐「文件索引
增量完成」）。索引是可重建的缓存数据，搬进自己的 SQLite 文件、自己的连接 +
自己的锁之后，主库与索引维护互不影响（与 Everything / Windows Search 的
「索引独立存储」同一架构方向）。

- 唯一写者仍是索引器（vigil/file_index.py 的 scan），一律走 Storage 门面的
  file_index_* 方法进来；本类不对 storage 之外直接暴露。
- 排序用的「最近打开」记录在主库（file_usage，≤500 行）：查询时由门面读出
  传进来，灌进本连接的 TEMP 镜像表参与 JOIN——独立库不反向依赖主库。
- 主库是 :memory:（测试）时索引库同样取 :memory:，每个 Storage 私有一份。
- 索引库不参与 backup_to：它是可重建缓存，备份主库即可。
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading

from .util import _like_token, fts_match, fts_seg_text, now_ms

log = logging.getLogger("vigil.storage")

# （收尾分块行数 FINISH_CHUNK 是 FileIndexStore 的类属性：测试要按实例收窄
# 强制走分块路径）

FILE_ROW_COLS = ("path_key", "path", "name", "dir", "ext", "size", "mtime",
                 "is_dir", "root", "py_init", "py_full", "content")

SCHEMA = """
-- 文件索引（文件管理页的本地搜索）：唯一写路径是索引器（file_index.scan），
-- path_key = normcase(绝对路径) 作 UPSERT 键（Windows 大小写不敏感）；
-- py_init/py_full 是拼音列（pypinyin 可选依赖，缺包为空串）。
CREATE TABLE IF NOT EXISTS file_index (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    path_key   TEXT NOT NULL UNIQUE,
    path       TEXT NOT NULL,
    name       TEXT NOT NULL,
    dir        TEXT NOT NULL DEFAULT '',
    ext        TEXT NOT NULL DEFAULT '',
    size       INTEGER NOT NULL DEFAULT 0,
    mtime      INTEGER NOT NULL DEFAULT 0,
    is_dir     INTEGER NOT NULL DEFAULT 0,
    root       TEXT NOT NULL DEFAULT '',
    py_init    TEXT NOT NULL DEFAULT '',
    py_full    TEXT NOT NULL DEFAULT '',
    content    TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_file_index_root ON file_index (root);
CREATE INDEX IF NOT EXISTS idx_file_index_name ON file_index (name);
"""

FTS_SCHEMA = """
-- 文件索引 FTS（名称 + 拼音三列，逐字切分口径与 search_index 一致）。
-- 行由索引器与主表同事务双写（不设触发器：这里只有索引器一个写者）。
-- SQLite 缺 FTS5 时这张表建不出来，查询侧回落主表 LIKE（file_index_name_cond）。
CREATE VIRTUAL TABLE IF NOT EXISTS file_fts USING fts5(
    path_key UNINDEXED,
    name,
    py_init,
    py_full,
    tokenize = 'unicode61'
);

-- 全文内容索引（仅 txt/md/代码类的前 64KB，随索引器双写）。
-- 查询语法「内容:词」；缺 FTS5 时回落 file_index.content 的 LIKE。
CREATE VIRTUAL TABLE IF NOT EXISTS file_content_fts USING fts5(
    path_key UNINDEXED,
    body,
    tokenize = 'unicode61'
);
"""


def index_db_path(main_db_path: str) -> str:
    """独立索引库路径：与主库同目录（:memory: 测试库同样取 :memory:）。
    注意 Storage.__init__ 会把路径 abspath——":memory:" 变成「<cwd>\\:memory:」，
    所以按 basename 识别（Windows 文件名本就不允许含冒号）。"""
    text = str(main_db_path)
    if text == ":memory:" or os.path.basename(text) == ":memory:":
        return ":memory:"
    return os.path.join(os.path.dirname(os.path.abspath(text)),
                        "file_index.db")


class FileIndexStore:
    """file_index.db 的存取：独立连接 + 独立锁，方法与原 FilesStorageMixin 同名。"""

    # 收尾分块行数：每块一个独立事务，块间释放锁（老实现反连接全表扫一次锁几十秒）
    FINISH_CHUNK = 2000

    def __init__(self, path: str):
        self.path = os.path.abspath(path) if path != ":memory:" else path
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        self._fts_ok = self._create_fts_schema()

    def _create_fts_schema(self) -> bool:
        try:
            self._db.executescript(FTS_SCHEMA)
            return True
        except sqlite3.OperationalError:
            log.warning("SQLite 不支持 FTS5，文件搜索回落 LIKE", exc_info=True)
            return False

    def close(self):
        with self._lock:
            self._db.close()

    def _commit(self):
        self._db.commit()

    def _file_ids_map(self, path_keys) -> dict:
        """path_key → file_index.id。FTS 行一律以 rowid = id 关联：
        fts5 对 UNINDEXED 列没有索引，按 path_key 删 FTS 行是**逐条全表线性扫描**
        （实测 3 万行时 3.7ms/条）；rowid 删除是 0.001ms/条。
        分块查询避开 SQLite 的绑定变量数上限。"""
        out = {}
        keys = list(path_keys)
        for i in range(0, len(keys), 200):
            part = keys[i:i + 200]
            marks = ",".join("?" * len(part))
            for row in self._db.execute(
                    f"SELECT id, path_key FROM file_index WHERE path_key IN ({marks})",
                    part):
                out[row["path_key"]] = row["id"]
        return out

    # ---------- 索引读写（索引器唯一写路径） ----------

    def file_index_upsert_batch(self, rows) -> int:
        """批量 upsert；主表 + 名称 FTS + 内容 FTS 同事务（FTS 按 rowid 双写）。
        rows = FILE_ROW_COLS 顺序的元组列表（content 可空串）。"""
        if not rows:
            return 0
        dedup = {}
        for row in rows:
            dedup[row[0]] = row          # 批内同 path_key 去重（重复 rowid 插入会约束报错）
        rows = list(dedup.values())
        ts = now_ms()
        with self._lock:
            self._db.executemany(
                "INSERT INTO file_index (path_key, path, name, dir, ext, size, mtime,"
                " is_dir, root, py_init, py_full, content, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(path_key) DO UPDATE SET"
                " path=excluded.path, name=excluded.name, dir=excluded.dir,"
                " ext=excluded.ext, size=excluded.size, mtime=excluded.mtime,"
                " is_dir=excluded.is_dir, root=excluded.root, py_init=excluded.py_init,"
                " py_full=excluded.py_full, content=excluded.content,"
                " updated_at=excluded.updated_at",
                [(*row, ts) for row in rows])
            if self._fts_ok:
                id_map = self._file_ids_map([row[0] for row in rows])
                old_ids = [(id_map[row[0]],) for row in rows if row[0] in id_map]
                self._db.executemany("DELETE FROM file_fts WHERE rowid = ?", old_ids)
                self._db.executemany("DELETE FROM file_content_fts WHERE rowid = ?",
                                     old_ids)
                self._db.executemany(
                    "INSERT INTO file_fts (rowid, path_key, name, py_init, py_full)"
                    " VALUES (?,?,?,?,?)",
                    [(id_map[row[0]], row[0], fts_seg_text(row[2]),
                      fts_seg_text(row[9]), fts_seg_text(row[10]))
                     for row in rows if row[0] in id_map])
                content_rows = [(id_map[row[0]], row[0], fts_seg_text(row[11]))
                                for row in rows if row[0] in id_map and row[11]]
                if content_rows:
                    self._db.executemany(
                        "INSERT INTO file_content_fts (rowid, path_key, body)"
                        " VALUES (?,?,?)", content_rows)
            self._commit()
        return len(rows)

    def file_index_delete_paths(self, path_keys) -> int:
        keys = [str(k) for k in path_keys if k]
        if not keys:
            return 0
        with self._lock:
            ids = list(self._file_ids_map(keys).values())   # 先取 id，删主行前
            self._db.executemany("DELETE FROM file_index WHERE path_key = ?",
                                 [(k,) for k in keys])
            if self._fts_ok and ids:
                id_rows = [(i,) for i in ids]
                self._db.executemany("DELETE FROM file_fts WHERE rowid = ?", id_rows)
                self._db.executemany("DELETE FROM file_content_fts WHERE rowid = ?",
                                     id_rows)
            self._commit()
        return len(keys)

    def file_index_stat_map(self, root: str) -> dict:
        """一整根文件的 (size, mtime, is_dir, 有内容?, 有拼音?) 快照：增量扫描据此跳过未变行。

        分块读取、块间释放锁——百万级索引一次性 fetchall 会把锁按住数秒
        （每小时的增量刷新都会来一发），分块后其它请求能插空执行。
        """
        out = {}
        last_id = 0
        while True:
            with self._lock:
                rows = self._db.execute(
                    "SELECT id, path_key, size, mtime, is_dir,"
                    " (content != '') AS has_content,"
                    " (py_init != '') AS has_py"
                    " FROM file_index WHERE root = ? AND id > ? ORDER BY id LIMIT 20000",
                    (root, last_id)).fetchall()
            if not rows:
                break
            for row in rows:
                out[row["path_key"]] = (row["size"], row["mtime"], row["is_dir"],
                                        row["has_content"], row["has_py"])
            last_id = rows[-1]["id"]
        return out

    def file_index_clear(self):
        with self._lock:
            self._db.execute("DELETE FROM file_index")
            if self._fts_ok:
                self._db.execute("DELETE FROM file_fts")
                self._db.execute("DELETE FROM file_content_fts")
            self._commit()

    def file_index_vacuum(self):
        """压缩索引库文件：DELETE 大量行后文件不自动缩小，显式 VACUUM 回收磁盘。
        只在独立库连接上执行（VACUUM 不能在事务内跑，先收口未决事务），
        期间只占索引库自己的锁——文件搜索短暂不可用，主库与应用不受影响。"""
        with self._lock:
            self._db.commit()
            self._db.execute("VACUUM")

    def file_index_db_size(self) -> int:
        """索引库文件字节数（回执/日志展示用；文件不存在返回 0）。"""
        try:
            return os.path.getsize(self.path)
        except OSError:
            return 0

    def file_index_count(self) -> int:
        with self._lock:
            row = self._db.execute("SELECT COUNT(*) AS n FROM file_index").fetchone()
        return int(row["n"]) if row else 0

    def file_index_roots_stats(self) -> list:
        with self._lock:
            rows = self._db.execute(
                "SELECT root, COUNT(*) AS n, SUM(size) AS bytes FROM file_index"
                " GROUP BY root ORDER BY n DESC").fetchall()
        return [dict(r) for r in rows]

    # ---------- 扫描会话（seen 集合 → 删陈旧行） ----------

    def file_index_scan_begin(self):
        with self._lock:
            self._db.execute("CREATE TEMP TABLE IF NOT EXISTS file_scan_seen"
                             " (path_key TEXT PRIMARY KEY)")
            self._db.execute("DELETE FROM file_scan_seen")
            self._commit()

    def file_index_scan_touch(self, path_keys):
        if not path_keys:
            return
        with self._lock:
            self._db.executemany("INSERT OR IGNORE INTO file_scan_seen (path_key)"
                                 " VALUES (?)", [tuple(k) for k in path_keys])
            self._commit()

    def file_index_scan_finish(self, root: str) -> int:
        """删掉本根下这轮没见到的行，主表与两 FTS 行按 id 精确同删。

        老实现是三条「NOT IN (seen) 反连接」DELETE 全表扫——101 万行索引 +
        4.87GB 内容 FTS 实测 53 秒连续持锁，且哪怕一个文件都没删也要扫完全表
        （2026-10-16 真库实测，正是「截图这些有时候很慢」的元凶）。改为分块
        推进：每块取本根一段主表行、与 seen 集合比对后精确删除；每块独立
        事务、块间释放锁，其它请求随时插空，没有几十秒级的整体停顿。
        """
        removed = 0
        last_id = 0
        while True:
            rows, stale = [], []
            with self._lock:
                rows = self._db.execute(
                    "SELECT id, path_key FROM file_index"
                    " WHERE root = ? AND id > ? ORDER BY id LIMIT ?",
                    (root, last_id, self.FINISH_CHUNK)).fetchall()
                if rows:
                    last_id = rows[-1]["id"]
                    keys = [r["path_key"] for r in rows]
                    marks = ",".join("?" * len(keys))
                    seen = {r["path_key"] for r in self._db.execute(
                        f"SELECT path_key FROM file_scan_seen"
                        f" WHERE path_key IN ({marks})", keys)}
                    stale = [(r["id"],) for r in rows if r["path_key"] not in seen]
                    if stale:
                        self._db.executemany("DELETE FROM file_index WHERE id = ?", stale)
                        if self._fts_ok:
                            self._db.executemany(
                                "DELETE FROM file_fts WHERE rowid = ?", stale)
                            self._db.executemany(
                                "DELETE FROM file_content_fts WHERE rowid = ?", stale)
                    self._commit()
            if not rows:
                return removed
            removed += len(stale)

    # ---------- 查询 ----------

    def file_index_name_cond(self, tokens) -> tuple:
        """名称 / 拼音匹配条件 → (sql, args)。FTS 可用且词形干净走 MATCH
        （短语对逐字切分索引 = 子串匹配，且覆盖 py_init / py_full 两列）；
        否则回落主表 LIKE（同样带上拼音列）。列名带 fi. 前缀：查询会 LEFT JOIN
        usage_mirror（列名会撞）。"""
        tokens = [str(t) for t in (tokens or []) if str(t).strip()]
        if not tokens:
            return "", []
        if self._fts_ok:
            match = fts_match(" ".join(tokens))
            if match:
                return ("fi.path_key IN (SELECT path_key FROM file_fts"
                        " WHERE file_fts MATCH ?)", [match])
        sql, args = [], []
        for token in tokens:
            like = f"%{_like_token(token)}%"
            sql.append("(fi.name LIKE ? OR fi.py_init LIKE ? OR fi.py_full LIKE ?)")
            args += [like, like, like]
        return "(" + " AND ".join(sql) + ")", args

    def file_index_content_cond(self, tokens) -> tuple:
        """正文匹配条件（语法「内容:词」）→ (sql, args)。FTS 走 file_content_fts，
        否则回落 file_index.content 的 LIKE。"""
        tokens = [str(t) for t in (tokens or []) if str(t).strip()]
        if not tokens:
            return "", []
        if self._fts_ok:
            match = fts_match(" ".join(tokens))
            if match:
                return ("fi.path_key IN (SELECT path_key FROM file_content_fts"
                        " WHERE file_content_fts MATCH ?)", [match])
        sql, args = [], []
        for token in tokens:
            sql.append("fi.content LIKE ?")
            args.append(f"%{_like_token(token)}%")
        return "(" + " AND ".join(sql) + ")", args

    def file_index_query(self, where_sql: str, args, limit: int = 200,
                         order_sql: str = "", order_args=(), usage_rows=()) -> list:
        """带使用记录的查询：LEFT JOIN usage_mirror（主库 file_usage 的镜像）
        供排序加权与「最近打开」。

        order_sql 由领域层给（相关度排序需要它同时算 rank 参数）；不给就用
        默认口径：目录在前 → 打开过的最多 → 最近修改 → 名称。
        """
        with self._lock:
            self._db.execute("CREATE TEMP TABLE IF NOT EXISTS usage_mirror"
                             " (path_key TEXT PRIMARY KEY, hits INTEGER)")
            self._db.execute("DELETE FROM usage_mirror")
            if usage_rows:
                self._db.executemany(
                    "INSERT OR REPLACE INTO usage_mirror (path_key, hits) VALUES (?,?)",
                    [(r["path_key"], r["hits"]) for r in usage_rows])
            sql = ("SELECT fi.path, fi.name, fi.dir, fi.ext, fi.size, fi.mtime,"
                   " fi.is_dir, fi.py_init, fi.py_full FROM file_index fi"
                   " LEFT JOIN usage_mirror u ON u.path_key = fi.path_key")
            if where_sql:
                sql += f" WHERE {where_sql}"
            sql += " ORDER BY " + (order_sql or (
                "fi.is_dir DESC, COALESCE(u.hits, 0) DESC, fi.mtime DESC,"
                " fi.name COLLATE NOCASE ASC"))
            sql += " LIMIT ?"
            rows = self._db.execute(sql, [*(args or []), *(order_args or []),
                                          int(limit)]).fetchall()
            self._commit()
        return [dict(r) for r in rows]

    def file_index_count_where(self, where_sql: str, args) -> int:
        """同条件总数（结果被 LIMIT 截断时前端要能说清「共 N 条」）。"""
        sql = "SELECT COUNT(*) AS n FROM file_index fi"
        if where_sql:
            sql += f" WHERE {where_sql}"
        with self._lock:
            row = self._db.execute(sql, args or []).fetchone()
        return int(row["n"]) if row else 0

    def file_index_top_files(self, limit: int = 100) -> list:
        """大文件榜（索引是唯一数据源；未建索引时前端会先引导建立）。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT path, name, dir, ext, size, mtime FROM file_index"
                " WHERE is_dir = 0 AND size > 0 ORDER BY size DESC LIMIT ?",
                (int(limit),)).fetchall()
        return [dict(r) for r in rows]

    def file_index_subtree_rows(self, directory: str) -> list:
        """某目录下的全部索引行 (path, size, is_dir)；path_key 范围查询走唯一索引。"""
        base = os.path.normcase(os.path.abspath(directory).rstrip("\\/"))
        lo = base + os.sep
        with self._lock:
            rows = self._db.execute(
                "SELECT path, size, is_dir FROM file_index"
                " WHERE path_key >= ? AND path_key < ?",
                (lo, lo + "\uffff")).fetchall()
        return [tuple(r) for r in rows]
