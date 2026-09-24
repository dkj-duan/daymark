"""Storage 组合：生命周期（连接/迁移/备份/关闭）+ 全局设置。

各域增删改查在 storage_*.py 的 Mixin 上，这里组合继承；跨域方法调用
一律经 self 在运行期解析（与 api_*.py Mixin 同一模式）。
"""
import json
import logging
import os
import sqlite3
import threading

from .storage_blobs import BlobStorageMixin
from .storage_clipboard import ClipboardStorageMixin
from .storage_monitor import MonitorStorageMixin
from .storage_notes import NotesStorageMixin
from .storage_report import ReportStorageMixin
from .storage_stats import StatsStorageMixin
from .storage_sync import SyncStorageMixin
from .storage_schema import SCHEMA
from .storage_todo import TodoStorageMixin
from .storage_util import now_ms


class Storage(
    MonitorStorageMixin,
    ReportStorageMixin,
    ClipboardStorageMixin,
    TodoStorageMixin,
    StatsStorageMixin,
    NotesStorageMixin,
    BlobStorageMixin,
    SyncStorageMixin,
):
    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        self._migrate()
        self._db.commit()

    def _migrate(self):
        """轻量迁移：给老库补新列（IF NOT EXISTS 建表只对新建库生效）。"""
        try:
            self._db.execute(
                "ALTER TABLE report_projects ADD COLUMN author_filter TEXT NOT NULL DEFAULT ''")
        except sqlite3.OperationalError:
            pass
        for col, ddl in (("title", "TEXT NOT NULL DEFAULT ''"),
                         ("tags", "TEXT NOT NULL DEFAULT ''"),
                         ("author", "TEXT NOT NULL DEFAULT ''"),
                         ("committed_at", "INTEGER NOT NULL DEFAULT 0")):
            try:
                self._db.execute(f"ALTER TABLE report_entries ADD COLUMN {col} {ddl}")
            except sqlite3.OperationalError:
                pass  # 列已存在
        self._backfill_clipboard_image_kind()

    def _backfill_clipboard_image_kind(self):
        """一次性：把旧规则写成 files 的纯图片条目重分类为 image，并重算 hash。

        分类规则改成"图片文件不论大小都算 image"后，老行若不回填，筛选/计数
        会一直按旧分类显示；hash 里带 kind，不一起重算的话同内容再复制一次
        会去重失败、插出重复条目。用设置标记保证只跑一遍。
        """
        if self.get_setting("clipboard_kind_v2"):
            return
        from .clipboard import classify_files, content_hash
        try:
            with self._lock:
                rows = self._db.execute(
                    "SELECT id, kind, content FROM clipboard_items WHERE kind = 'files'").fetchall()
                for r in rows:
                    try:
                        paths = json.loads(r["content"] or "[]")
                    except ValueError:
                        continue
                    if not isinstance(paths, list) or not paths:
                        continue
                    kind = classify_files(paths)
                    if kind == r["kind"]:
                        continue
                    norm = json.dumps(paths, ensure_ascii=False)
                    self._db.execute(
                        "UPDATE clipboard_items SET kind = ?, hash = ? WHERE id = ?",
                        (kind, content_hash(kind, norm.lower()), r["id"]))
                self.set_setting("clipboard_kind_v2", True)
                self._db.commit()
        except Exception:
            # 回填只是展示口径修正，任何意外都不能把启动拖垮；下次启动还会再试
            logging.getLogger("vigil.storage").exception(
                "剪贴板图片分类回填失败，跳过（不影响启动）")

    def close(self):
        with self._lock:
            self._db.close()

    def backup_to(self, target_db_path: str):
        """用 SQLite 在线备份把当前库完整快照到目标路径（迁移数据目录用）。"""
        with self._lock:
            dest = sqlite3.connect(target_db_path)
            try:
                self._db.backup(dest)
                dest.execute("PRAGMA journal_mode=WAL")
                dest.commit()
            finally:
                dest.close()


    # ---------- 读写样板 ----------
    # 单条写用 _execute（自带锁与提交），读路径用 _fetch_one/_fetch_all
    # （锁内取行、锁外做行转换），白名单部分更新用 _patch_row。
    # 多语句事务仍手写 with self._lock，保证多条语句同事务提交。

    def _execute(self, sql: str, args=()):
        """单条写语句：持锁执行并提交，返回 cursor。"""
        with self._lock:
            cur = self._db.execute(sql, args)
            self._db.commit()
            return cur

    def _fetch_one(self, sql: str, args=(), mapper=dict):
        with self._lock:
            row = self._db.execute(sql, args).fetchone()
        return mapper(row) if row else None

    def _fetch_all(self, sql: str, args=(), mapper=dict):
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [mapper(r) for r in rows]

    def _patch_row(self, table: str, row_id: int, fields: dict,
                   transforms: dict, touch: str = "") -> bool:
        """白名单部分更新骨架：只收 fields 里出现在 transforms 的键；
        transform 为 None 表示原样入库；touch 给列名时顺带盖该列（updated_at）。
        返回是否有可写改动。"""
        sets, args = [], []
        for key, trans in transforms.items():
            if key not in fields:
                continue
            sets.append(f"{key} = ?")
            args.append(trans(fields[key]) if trans else fields[key])
        if not sets:
            return False
        if touch:
            sets.append(f"{touch} = ?")
            args.append(now_ms())
        args.append(row_id)
        self._execute(f"UPDATE {table} SET {', '.join(sets)} WHERE id = ?", args)
        return True

    # ---------- 设置 ----------

    def get_setting(self, key: str, default=None):
        with self._lock:
            row = self._db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except ValueError:
            return default

    def set_setting(self, key: str, value):
        with self._lock:
            self._db.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False)))
            self._db.commit()
