"""剪贴板历史的存取 Mixin，由 storage_core.Storage 组合。"""
from .util import now_ms


class ClipboardStorageMixin:
    # ---------- 剪贴板历史 ----------

    def add_clipboard_item(self, kind: str, content: str, file: str = "",
                           text_preview: str = "", size: int = 0, hash: str = ""):
        """插入剪贴板条目；hash 命中历史记录时不新增，只把该条刷回最前，返回 None。"""
        t = now_ms()
        with self._lock:
            if hash:
                row = self._db.execute(
                    "SELECT id FROM clipboard_items WHERE hash = ? "
                    "ORDER BY created_at DESC, id DESC LIMIT 1", (hash,)).fetchone()
                if row:
                    self._db.execute(
                        "UPDATE clipboard_items SET created_at = ? WHERE id = ?",
                        (t, row["id"]))
                    self._commit()
                    inserted_id = None
                else:
                    cur = self._db.execute(
                        "INSERT INTO clipboard_items (kind, content, file, text_preview, size, "
                        "pinned, hash, created_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
                        (kind, content, file, text_preview, size, hash, t))
                    self._commit()
                    inserted_id = cur.lastrowid
            else:
                cur = self._db.execute(
                    "INSERT INTO clipboard_items (kind, content, file, text_preview, size, "
                    "pinned, hash, created_at) VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
                    (kind, content, file, text_preview, size, hash, t))
                self._commit()
                inserted_id = cur.lastrowid
        self._emit_change("clipboard")
        return inserted_id

    def touch_clipboard_item(self, cid: int) -> int:
        """把已有条目刷到最新（点击历史条目重新复制后调用），返回新的时间戳。"""
        t = now_ms()
        self._execute("UPDATE clipboard_items SET created_at = ? WHERE id = ?", (t, cid))
        self._emit_change("clipboard")
        return t

    def _clipboard_row(self, row) -> dict:
        return {
            "id": row["id"], "kind": row["kind"], "content": row["content"],
            "file": row["file"], "text_preview": row["text_preview"],
            "size": row["size"], "pinned": bool(row["pinned"]),
            "created_at": row["created_at"],
        }

    def get_clipboard_item(self, cid: int):
        return self._fetch_one("SELECT * FROM clipboard_items WHERE id = ?",
                               (cid,), self._clipboard_row)

    def clipboard_items(self, kind: str = None, q: str = None,
                        limit: int = 50, offset: int = 0):
        sql = "SELECT * FROM clipboard_items WHERE 1=1"
        args = []
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        cond, cond_args = self._search_cond(
            "clip", "id", q, ("content", "text_preview"))
        if cond:
            sql += " AND " + cond
            args += cond_args
        # 置顶在前，其余按时间倒序
        sql += " ORDER BY pinned DESC, created_at DESC, id DESC LIMIT ? OFFSET ?"
        args += [limit, offset]
        return self._fetch_all(sql, args, self._clipboard_row)

    def count_clipboard_items(self, kind: str = None, q: str = None) -> int:
        sql = "SELECT COUNT(*) AS n FROM clipboard_items WHERE 1=1"
        args = []
        if kind:
            sql += " AND kind = ?"
            args.append(kind)
        cond, cond_args = self._search_cond(
            "clip", "id", q, ("content", "text_preview"))
        if cond:
            sql += " AND " + cond
            args += cond_args
        row = self._fetch_one(sql, args)
        return row["n"] if row else 0

    def set_clipboard_pinned(self, cid: int, pinned: bool):
        self._execute("UPDATE clipboard_items SET pinned = ? WHERE id = ?",
                      (1 if pinned else 0, cid))
        self._emit_change("clipboard")

    def delete_clipboard_item(self, cid: int) -> str:
        """删除条目，返回其图片文件相对路径（供调用方删文件，空串表示无）。"""
        with self._lock:
            row = self._db.execute(
                "SELECT file FROM clipboard_items WHERE id = ?", (cid,)).fetchone()
            if not row:
                return ""
            self._db.execute("DELETE FROM clipboard_items WHERE id = ?", (cid,))
            self._commit()
        self._emit_change("clipboard")
        return row["file"] or ""

    def clear_clipboard_items(self, keep_pinned: bool = True) -> list:
        """清空历史（默认保留置顶），返回被删图片的相对路径列表。"""
        sql = "DELETE FROM clipboard_items"
        if keep_pinned:
            sql += " WHERE pinned = 0"
        with self._lock:
            files = [r["file"] for r in self._db.execute(
                f"SELECT file FROM clipboard_items WHERE file != '' "
                f"{'AND pinned = 0' if keep_pinned else ''}").fetchall()]
            self._db.execute(sql)
            self._commit()
        self._emit_change("clipboard")
        return files

    def purge_clipboard(self, before: int) -> list:
        """删除 before（毫秒）之前的非置顶条目，返回被删图片的相对路径列表。"""
        with self._lock:
            files = [r["file"] for r in self._db.execute(
                "SELECT file FROM clipboard_items WHERE created_at < ? AND pinned = 0 "
                "AND file != ''", (before,)).fetchall()]
            self._db.execute(
                "DELETE FROM clipboard_items WHERE created_at < ? AND pinned = 0", (before,))
            self._commit()
        return files

    def clipboard_files(self) -> list:
        """库中仍被引用的图片文件相对路径（清理孤儿文件用）。"""
        return self._fetch_all(
            "SELECT file FROM clipboard_items WHERE file != ''",
            mapper=lambda r: r["file"])

