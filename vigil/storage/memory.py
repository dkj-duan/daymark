"""屏幕记忆 / 时间追踪存储（memory 域 Mixin），由 storage_core.Storage 组合。

- screen_frames：一行一帧，JPEG 文件在数据目录 memory/frames/ 下，行里只存相对路径；
  OCR 文本异步回填（UPDATE text 触发 memory_fts 重索引）；
- activity_events：前台区间（进程+标题相同合并），聚合统计在 memory_tools 里做。
刻意不进全局 search_index（量级与归属见 storage_schema 注释）。
"""
from __future__ import annotations

import re

from .util import fts_match, like_all, now_ms

_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _valid_day(day: str) -> bool:
    return bool(_DAY_RE.match(str(day or "")))


class MemoryStorageMixin:

    # ---------- 屏幕记忆帧 ----------

    def add_screen_frame(self, ts: int, day: str, app: str, title: str,
                         file: str, phash: str, ocr_state: str = "pending") -> int:
        cur = self._execute(
            "INSERT INTO screen_frames (ts, day, app, title, file, phash, ocr_state, "
            "text, ocr_ms, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, '', 0, ?)",
            (int(ts), day, app[:120], title[:300], file, phash, ocr_state, now_ms()))
        return int(cur.lastrowid)

    def update_frame_ocr(self, fid: int, text: str, ocr_ms: int = 0,
                         state: str = "done") -> bool:
        cur = self._execute(
            "UPDATE screen_frames SET text = ?, ocr_ms = ?, ocr_state = ? WHERE id = ?",
            (str(text or "")[:20000], int(ocr_ms or 0), state, int(fid)))
        return cur.rowcount > 0

    def _frame_row(self, row) -> dict:
        return {
            "id": row["id"], "ts": row["ts"], "day": row["day"],
            "app": row["app"], "title": row["title"], "file": row["file"],
            "phash": row["phash"], "ocr_state": row["ocr_state"],
            "text": row["text"], "ocr_ms": row["ocr_ms"],
        }

    def get_screen_frame(self, fid: int) -> dict | None:
        return self._fetch_one(
            "SELECT * FROM screen_frames WHERE id = ?", (int(fid),), self._frame_row)

    def ocr_backlog_ids(self, limit: int = 24, *, before_id: int | None = None) -> list[dict]:
        """OCR 回填候选：引擎缺位期（off）/ 识别失败（error）/ 遗留 pending 的帧。
        game / skip 是采集时的有意跳过，不回填；文件已过保留期的（file=''）跳过。"""
        boundary = "AND id < ? " if before_id is not None else ""
        args = (before_id,) if before_id is not None else ()
        return self._fetch_all(
            "SELECT id, file FROM screen_frames "
            "WHERE ocr_state IN ('off', 'pending', 'error') AND file != '' "
            f"{boundary}ORDER BY id DESC LIMIT ?", (*args, max(1, int(limit))))

    def _memory_fts_cond(self, q: str):
        """帧检索条件：memory_fts 能表达的走 MATCH，否则回落 LIKE（同全局口径）。"""
        match = fts_match(q) if getattr(self, "_fts_ok", False) else None
        if match:
            return ("id IN (SELECT CAST(ref AS INTEGER) FROM memory_fts "
                    "WHERE memory_fts MATCH ?)", [match])
        return like_all(("app", "title", "text"), q)

    def _frame_filters(self, q: str, days: int, app: str, since_ms: int | None):
        sql, args = "", []
        if days and days > 0 and since_ms is None:
            # days 由 api 层换算成 since_ms 传入；这里兜底老调用方
            since_ms = now_ms() - int(days) * 86_400_000
        if since_ms is not None:
            sql += " AND ts >= ?"
            args.append(int(since_ms))
        if app:
            sql += " AND app = ?"
            args.append(app)
        if q:
            cond, cond_args = self._memory_fts_cond(q)
            sql += " AND " + cond
            args += cond_args
        return sql, args

    def search_frames(self, q: str = "", days: int = 0, app: str = "",
                      since_ms: int | None = None, limit: int = 50,
                      offset: int = 0) -> tuple[list[dict], int]:
        """检索/浏览帧。q 为空即浏览模式（纯时间倒序 + 过滤）。"""
        limit = max(1, min(200, int(limit or 50)))
        offset = max(0, int(offset or 0))
        cond, args = self._frame_filters(q, days, app, since_ms)
        total = self._fetch_one(
            f"SELECT COUNT(*) AS n FROM screen_frames WHERE 1=1{cond}", args)
        rows = self._fetch_all(
            f"SELECT * FROM screen_frames WHERE 1=1{cond} "
            f"ORDER BY ts DESC, id DESC LIMIT ? OFFSET ?",
            args + [limit, offset], self._frame_row)
        return rows, int(total["n"]) if total else 0

    def frame_apps(self, since_ms: int | None = None, limit: int = 30) -> list[dict]:
        """出现过的前台进程（搜索页应用筛选下拉）。"""
        sql = ("SELECT app, COUNT(*) AS n FROM screen_frames "
               "WHERE app != ''")
        args = []
        if since_ms is not None:
            sql += " AND ts >= ?"
            args.append(int(since_ms))
        sql += " GROUP BY app ORDER BY n DESC LIMIT ?"
        args.append(max(1, min(200, int(limit or 30))))
        return self._fetch_all(sql, args)

    def frames_stats(self, day: str | None = None) -> dict:
        if _valid_day(day):
            row = self._fetch_one(
                "SELECT COUNT(*) AS n, MAX(ts) AS last_ts FROM screen_frames WHERE day = ?",
                (day,))
        else:
            row = self._fetch_one(
                "SELECT COUNT(*) AS n, MAX(ts) AS last_ts FROM screen_frames")
        return {"count": int(row["n"]) if row else 0,
                "last_ts": int(row["last_ts"]) if row and row["last_ts"] else 0}

    def clear_frame_images(self, before_ts: int) -> list[str]:
        """图片保留期外：清空行的 file 字段（行与文字保留），返回被释放的相对路径。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT file FROM screen_frames WHERE file != '' AND ts < ?",
                (int(before_ts),)).fetchall()
            self._db.execute(
                "UPDATE screen_frames SET file = '' WHERE file != '' AND ts < ?",
                (int(before_ts),))
            self._db.commit()
        return [r["file"] for r in rows]

    def delete_frames(self, before_ts: int | None = None) -> tuple[int, list[str]]:
        """删除帧行（文本保留期外传 before_ts；None = 全删），返回 (行数, 文件路径)。"""
        extra = "" if before_ts is None else " AND ts < ?"
        args = () if before_ts is None else (int(before_ts),)
        with self._lock:
            rows = self._db.execute(
                f"SELECT file FROM screen_frames WHERE file != ''{extra}", args).fetchall()
            cur = self._db.execute(
                f"DELETE FROM screen_frames WHERE 1=1{extra}", args)
            self._db.commit()
        return int(cur.rowcount), [r["file"] for r in rows]

    def frame_files(self) -> list[str]:
        """库中仍被引用的 JPEG 相对路径（清理孤儿文件用）。"""
        return self._fetch_all(
            "SELECT file FROM screen_frames WHERE file != ''",
            mapper=lambda r: r["file"])

    def _rebuild_memory_fts(self):
        """全量重建帧索引（老库首次补 memory_fts 用，口径同 _rebuild_search_index）。"""
        with self._lock:
            self._db.execute("DELETE FROM memory_fts")
            self._db.execute(
                "INSERT INTO memory_fts (ref, title, body) "
                "SELECT CAST(id AS TEXT), fts_seg(app || ' ' || title), fts_seg(text) "
                "FROM screen_frames")
            self._db.commit()

    # ---------- 时间追踪 ----------

    def add_activity_events(self, events: list[dict]) -> int:
        """批量落一段或多段区间。seconds 由调用方算好（毫秒向上取整到秒）。"""
        rows = []
        for e in events or []:
            rows.append((e.get("day") or "", int(e.get("start_ts") or 0),
                         int(e.get("end_ts") or 0), str(e.get("app") or "")[:120],
                         str(e.get("title") or "")[:300],
                         max(0, int(e.get("seconds") or 0))))
        rows = [r for r in rows if r[1] > 0 and r[2] > r[1]]
        if not rows:
            return 0
        with self._lock:
            self._db.executemany(
                "INSERT INTO activity_events (day, start_ts, end_ts, app, title, seconds) "
                "VALUES (?, ?, ?, ?, ?, ?)", rows)
            self._db.commit()
        return len(rows)

    def _activity_row(self, row) -> dict:
        return {"id": row["id"], "day": row["day"], "start_ts": row["start_ts"],
                "end_ts": row["end_ts"], "app": row["app"], "title": row["title"],
                "seconds": row["seconds"]}

    def activity_day(self, day: str) -> list[dict]:
        if not _valid_day(day):
            return []
        return self._fetch_all(
            "SELECT * FROM activity_events WHERE day = ? ORDER BY start_ts, id",
            (day,), self._activity_row)

    def activity_events_range(self, start_day: str, end_day: str) -> list[dict]:
        """跨天取区间（日报/周报的时间分布段）。"""
        if not (_valid_day(start_day) and _valid_day(end_day)):
            return []
        return self._fetch_all(
            "SELECT * FROM activity_events WHERE day >= ? AND day <= ? "
            "ORDER BY start_ts, id",
            (start_day, end_day), self._activity_row)

    def activity_days_apps(self, start_day: str, end_day: str) -> list[dict]:
        """按天 × 应用汇总（趋势条）：[{day, app, seconds}]，api 层归并出每日总量与头名。"""
        if not (_valid_day(start_day) and _valid_day(end_day)):
            return []
        return self._fetch_all(
            "SELECT day, app, SUM(seconds) AS seconds FROM activity_events "
            "WHERE day >= ? AND day <= ? GROUP BY day, app ORDER BY day, seconds DESC",
            (start_day, end_day))

    def prune_activity(self, before_day: str) -> int:
        if not _valid_day(before_day):
            return 0
        cur = self._execute("DELETE FROM activity_events WHERE day < ?", (before_day,))
        return cur.rowcount

    def clear_activity(self) -> int:
        cur = self._execute("DELETE FROM activity_events")
        return cur.rowcount
