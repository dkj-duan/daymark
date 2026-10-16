"""文件索引（file_index / file_fts）门面：委托独立库 FileIndexStore。

2026-10 起索引三表（file_index / file_fts / file_content_fts）住在数据目录下
的独立 SQLite 文件 file_index.db（vigil/storage/index_store.py，独立连接 +
独立锁）——百万行索引与数 GB 内容 FTS 的维护不再占用主库全局锁，截图入库、
剪贴板、页面轮询不会再被索引扫描卡住（真凶修复记录见 index_store 模块注释）。

本 Mixin 只保留：file_index_* / file_usage_* 的门面签名（调用方
file_index.py / api/files.py / scheduler.py 不感知搬运）+ file_usage 的主库
读写（使用记录只有 ≤500 行，留在主库参与备份口径）。

file_index 的唯一写者是索引器（vigil/file_index.py 的 scan）：主表与 FTS 行在
同一事务里双写、不设触发器——与 search_index 的触发器口径不同是有意的，那边
要覆盖任意写路径（同步合并裸 SQL 也会写），这边只有索引器一条写路径，批量
executemany 比逐行触发快得多。
"""
from __future__ import annotations

import os

from .util import now_ms


class FilesStorageMixin:

    # file_index 的列序（索引器构造元组按它对齐；改动要同步 file_index.py）。
    # 真身与实现都在 index_store.FileIndexStore，这里保留常量兼容既有引用。
    FILE_ROW_COLS = ("path_key", "path", "name", "dir", "ext", "size", "mtime",
                     "is_dir", "root", "py_init", "py_full", "content")

    # ---------- 独立索引库句柄 ----------

    def _index_store(self):
        """惰性创建独立索引库（谁先用文件搜索谁才建 file_index.db；
        双检锁防并发首调重复建连）。"""
        if self._idx is None:
            with self._idx_init_lock:
                if self._idx is None:
                    from .index_store import FileIndexStore, index_db_path
                    self._idx = FileIndexStore(index_db_path(self.path))
        return self._idx

    # ---------- 索引读写（索引器唯一写路径，委托独立库） ----------

    def file_index_upsert_batch(self, rows) -> int:
        return self._index_store().file_index_upsert_batch(rows)

    def file_index_delete_paths(self, path_keys) -> int:
        return self._index_store().file_index_delete_paths(path_keys)

    def file_index_stat_map(self, root: str) -> dict:
        return self._index_store().file_index_stat_map(root)

    def file_index_scan_begin(self):
        return self._index_store().file_index_scan_begin()

    def file_index_scan_touch(self, path_keys):
        return self._index_store().file_index_scan_touch(path_keys)

    def file_index_scan_finish(self, root: str) -> int:
        return self._index_store().file_index_scan_finish(root)

    def file_index_clear(self):
        return self._index_store().file_index_clear()

    def file_index_vacuum(self):
        return self._index_store().file_index_vacuum()

    def file_index_db_size(self) -> int:
        return self._index_store().file_index_db_size()

    def file_index_count(self) -> int:
        return self._index_store().file_index_count()

    def file_index_roots_stats(self) -> list:
        return self._index_store().file_index_roots_stats()

    # ---------- 查询 ----------

    def file_index_name_cond(self, tokens) -> tuple:
        return self._index_store().file_index_name_cond(tokens)

    def file_index_content_cond(self, tokens) -> tuple:
        return self._index_store().file_index_content_cond(tokens)

    def file_index_query(self, where_sql: str, args, limit: int = 200,
                         order_sql: str = "", order_args=()) -> list:
        """带使用记录的查询：「最近打开」在主库（file_usage，≤500 行），读出
        后镜像进独立库的 TEMP 表参与排序 JOIN——独立库不反向依赖主库连接。
        order_sql 由领域层给（相关度排序需要它同时算 rank 参数）；不给就用
        默认口径：目录在前 → 打开过的最多 → 最近修改 → 名称。"""
        usage = self._fetch_all("SELECT path_key, hits FROM file_usage")
        return self._index_store().file_index_query(
            where_sql, args, limit, order_sql=order_sql,
            order_args=order_args, usage_rows=usage)

    def file_index_count_where(self, where_sql: str, args) -> int:
        return self._index_store().file_index_count_where(where_sql, args)

    def file_index_top_files(self, limit: int = 100) -> list:
        return self._index_store().file_index_top_files(limit)

    def file_index_subtree_rows(self, directory: str) -> list:
        return self._index_store().file_index_subtree_rows(directory)

    # ---------- 使用记录（主库） ----------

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
