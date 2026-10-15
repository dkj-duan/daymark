"""文件索引（file_index / file_fts）存取：批量双写 / 扫描会话 / 名称条件 / 查询。

file_index 的唯一写者是索引器（vigil/file_index.py 的 scan）：主表与 FTS 行在
同一事务里双写、不设触发器——与 search_index 的触发器口径不同是有意的，那边
要覆盖任意写路径（同步合并裸 SQL 也会写），这边只有索引器一条写路径，批量
executemany 比逐行触发快得多。

扫描会话（temp 表 file_scan_seen）：整根扫完后按「见过集合」删陈旧行，扫描
过程不持有长事务——walk 在锁外做，只有每批落库短暂持锁。
"""
from __future__ import annotations

import os

from .util import _like_token, fts_match, fts_seg_text, now_ms


class FilesStorageMixin:

    # file_index 的列序（索引器构造元组按它对齐；改动要同步 file_index.py）
    FILE_ROW_COLS = ("path_key", "path", "name", "dir", "ext", "size", "mtime",
                     "is_dir", "root", "py_init", "py_full", "content")

    # ---------- 索引读写（索引器唯一写路径） ----------

    def _file_ids_map(self, path_keys) -> dict:
        """path_key → file_index.id。FTS 行一律以 rowid = id 关联：
        fts5 对 UNINDEXED 列没有索引，按 path_key 删 FTS 行是**逐条全表线性扫描**
        （实测 3 万行时 3.7ms/条、整盘建索每批 800 条要持锁数秒~数十秒，把全局
        存储锁拖死、所有页面卡「加载中」）；rowid 删除是 0.001ms/条。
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

        分块读取、块间释放锁——百万级索引一次性 fetchall 会把全局锁按住数秒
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
            self._commit()

    def file_index_count(self) -> int:
        row = self._fetch_one("SELECT COUNT(*) AS n FROM file_index")
        return int(row["n"]) if row else 0

    def file_index_roots_stats(self) -> list:
        return self._fetch_all(
            "SELECT root, COUNT(*) AS n, SUM(size) AS bytes FROM file_index"
            " GROUP BY root ORDER BY n DESC")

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
        """删掉本根下这轮没见到的主表行，并清 FTS 孤儿行。返回删除条数。"""
        with self._lock:
            cur = self._db.execute(
                "DELETE FROM file_index WHERE root = ? AND path_key NOT IN"
                " (SELECT path_key FROM file_scan_seen)", (root,))
            removed = cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0
            if self._fts_ok:
                # FTS 行号口径 = file_index.id：孤儿清理是一趟 rowid 比对，别按 path_key
                self._db.execute(
                    "DELETE FROM file_fts WHERE rowid NOT IN (SELECT id FROM file_index)")
                self._db.execute(
                    "DELETE FROM file_content_fts WHERE rowid NOT IN"
                    " (SELECT id FROM file_index)")
            self._commit()
        return removed

    # ---------- 查询 ----------

    def file_index_name_cond(self, tokens) -> tuple:
        """名称 / 拼音匹配条件 → (sql, args)。FTS 可用且词形干净走 MATCH
        （短语对逐字切分索引 = 子串匹配，且覆盖 py_init / py_full 两列）；
        否则回落主表 LIKE（同样带上拼音列）。列名带 fi. 前缀：查询会 LEFT JOIN
        file_usage（列名会撞）。"""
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
                         order_sql: str = "", order_args=()) -> list:
        """带使用记录的查询：LEFT JOIN file_usage 供排序加权与「最近打开」。

        order_sql 由领域层给（相关度排序需要它同时算 rank 参数）；不给就用
        默认口径：目录在前 → 打开过的最多 → 最近修改 → 名称。
        """
        sql = ("SELECT fi.path, fi.name, fi.dir, fi.ext, fi.size, fi.mtime,"
               " fi.is_dir, fi.py_init, fi.py_full FROM file_index fi"
               " LEFT JOIN file_usage u ON u.path_key = fi.path_key")
        if where_sql:
            sql += f" WHERE {where_sql}"
        sql += " ORDER BY " + (order_sql or (
            "fi.is_dir DESC, COALESCE(u.hits, 0) DESC, fi.mtime DESC,"
            " fi.name COLLATE NOCASE ASC"))
        sql += " LIMIT ?"
        return self._fetch_all(sql, [*(args or []), *(order_args or []), int(limit)])

    def file_index_count_where(self, where_sql: str, args) -> int:
        """同条件总数（结果被 LIMIT 截断时前端要能说清「共 N 条」）。"""
        sql = "SELECT COUNT(*) AS n FROM file_index fi"
        if where_sql:
            sql += f" WHERE {where_sql}"
        row = self._fetch_one(sql, args or [])
        return int(row["n"]) if row else 0

    def file_usage_touch(self, path: str):
        """记一次「打开」：hits 自增、时间就地更新；顺手裁剪到最近 500 条。"""
        text = str(path or "")
        key = os.path.normcase(os.path.abspath(text)) if text else ""
        if not key:
            return
        with self._lock:
            self._db.execute(
                "INSERT INTO file_usage (path_key, path, used_at, hits)"
                " VALUES (?,?,?,1)"
                " ON CONFLICT(path_key) DO UPDATE SET"
                " path = excluded.path, used_at = excluded.used_at, hits = hits + 1",
                (key, text, now_ms()))
            self._db.execute(
                "DELETE FROM file_usage WHERE path_key NOT IN"
                " (SELECT path_key FROM file_usage ORDER BY used_at DESC LIMIT 500)")
            self._commit()

    def file_usage_top(self, limit: int = 12) -> list:
        return self._fetch_all(
            "SELECT path, used_at, hits FROM file_usage"
            " ORDER BY used_at DESC LIMIT ?", (int(limit),))

    def file_index_top_files(self, limit: int = 100) -> list:
        """大文件榜（索引是唯一数据源；未建索引时前端会先引导建立）。"""
        return self._fetch_all(
            "SELECT path, name, dir, ext, size, mtime FROM file_index"
            " WHERE is_dir = 0 AND size > 0 ORDER BY size DESC LIMIT ?",
            (int(limit),))

    def file_index_subtree_rows(self, directory: str) -> list:
        """某目录下的全部索引行 (path, size, is_dir)；path_key 范围查询走唯一索引。"""
        base = os.path.normcase(os.path.abspath(directory).rstrip("\\/"))
        lo = base + os.sep
        return self._fetch_all(
            "SELECT path, size, is_dir FROM file_index"
            " WHERE path_key >= ? AND path_key < ?",
            (lo, lo + "\uffff"),
            mapper=lambda r: (r["path"], r["size"], r["is_dir"]))
