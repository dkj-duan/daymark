"""截图库存储（snips 域 Mixin），由 storage_core.Storage 组合。

文件本体落数据目录 snips/YYYY-MM/（相对路径存 file 列），OCR 文本
随行落库；检索走 snips_fts（触发器同步），fts 不可用回落 LIKE。
截图库不参与云同步，删除一律硬删（FTS 触发器同步清索引），
文件本体由调用方在确认删除后一并 unlink。
"""
from __future__ import annotations

from .storage_util import fts_match, like_all, now_ms


class SnipsStorageMixin:

    def add_snip(self, ts: int, name: str, file: str, size: int,
                 text: str, ocr_ms: int = 0, ocr_state: str = "done") -> int:
        cur = self._execute(
            "INSERT INTO snips (ts, name, file, size, ocr_state, ocr_ms, text, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (int(ts), name[:200], file, int(size or 0), ocr_state,
             int(ocr_ms or 0), str(text or "")[:20000], now_ms()))
        return int(cur.lastrowid)

    def get_snip(self, sid: int) -> dict | None:
        return self._fetch_one("SELECT * FROM snips WHERE id = ?", (int(sid),))

    def _snips_fts_cond(self, q: str):
        """snips 检索条件：fts 可用走 MATCH，否则回落 LIKE（同 memory 口径）。"""
        match = fts_match(q) if getattr(self, "_fts_ok", False) else None
        if match:
            return ("id IN (SELECT CAST(ref AS INTEGER) FROM snips_fts "
                    "WHERE snips_fts MATCH ?)", [match])
        return like_all(("name", "text"), q)

    def list_snips(self, q: str = "", days: int = 0,
                   limit: int = 50, offset: int = 0) -> tuple[list[dict], int]:
        """按时间倒序分页；q 空时纯浏览，非空走全文检索。返回 (rows, total)。"""
        limit = max(1, min(200, int(limit or 50)))
        offset = max(0, int(offset or 0))
        where = "1=1"
        args: list = []
        if q and str(q).strip():
            cond, fargs = self._snips_fts_cond(str(q))
            where += f" AND {cond}"
            args += list(fargs)
        if days and int(days) > 0:
            where += " AND ts >= ?"
            args.append(now_ms() - int(days) * 86_400_000)
        total_row = self._fetch_one(
            f"SELECT COUNT(*) AS n FROM snips WHERE {where}", args)
        rows = self._fetch_all(
            f"SELECT * FROM snips WHERE {where} "
            f"ORDER BY ts DESC, id DESC LIMIT {limit} OFFSET {offset}", args)
        return [dict(r) for r in rows], int(total_row["n"]) if total_row else 0

    def delete_snip(self, sid: int) -> dict | None:
        """硬删一行（触发器同步清 snips_fts），返回被删行供调用方删文件。"""
        row = self.get_snip(sid)
        if not row:
            return None
        self._execute("DELETE FROM snips WHERE id = ?", (int(sid),))
        return row

    def purge_snips(self, before_ts: int = 0) -> list[dict]:
        """硬删多行：before_ts>0 只删更早的，否则清全部。返回被删行（含文件路径）。"""
        if before_ts and int(before_ts) > 0:
            rows = self._fetch_all(
                "SELECT * FROM snips WHERE ts < ?", (int(before_ts),))
            self._execute("DELETE FROM snips WHERE ts < ?", (int(before_ts),))
        else:
            rows = self._fetch_all("SELECT * FROM snips")
            self._execute("DELETE FROM snips")
        return [dict(r) for r in rows]

    def snips_stats(self) -> dict:
        row = self._fetch_one(
            "SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS bytes FROM snips")
        return {"count": int(row["n"]) if row else 0,
                "bytes": int(row["bytes"]) if row else 0}
