"""日历存储（cal 域 Mixin），由 storage_core.Storage 组合。

节假日/补班逐日落 cal_days（普通日不落行）；抓取台账在 cal_meta——
公共 API 的数据成功即永久缓存，失败按时间戳退避，绝不重复调用（见 cal_tools）。
日详情的待办切片查询也收口在这里：api_calendar 不写裸 SQL。
"""
from __future__ import annotations

import datetime as _dt

from .storage_util import now_ms


class CalStorageMixin:
    # ---------- 节假日/补班缓存 ----------

    def cal_day(self, date: str) -> dict | None:
        return self._fetch_one("SELECT * FROM cal_days WHERE date = ?", (date,))

    def cal_days_between(self, start_day: str, end_day: str) -> list:
        """区间内有节假日/补班标记的日子（无行＝普通日）。"""
        return self._fetch_all(
            "SELECT * FROM cal_days WHERE date >= ? AND date <= ? ORDER BY date",
            (start_day, end_day))

    def cal_upsert_day(self, date: str, day_type: str, holiday: str = "",
                       target: str = "", wage: int = 1, source: str = ""):
        self._execute(
            "INSERT INTO cal_days (date, day_type, holiday, target, wage, source,"
            " updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(date) DO UPDATE SET day_type = excluded.day_type,"
            " holiday = excluded.holiday, target = excluded.target,"
            " wage = excluded.wage, source = excluded.source,"
            " updated_at = excluded.updated_at",
            (date, day_type, holiday or "", target or "", int(wage or 1),
             source or "", now_ms()))

    def cal_clear_year(self, year: int) -> int:
        """清掉某年的缓存行（供重拉；正常流程用不到）。"""
        return self._execute(
            "DELETE FROM cal_days WHERE date >= ? AND date < ?",
            (f"{int(year):04d}-01-01", f"{int(year) + 1:04d}-01-01")).rowcount

    # ---------- 抓取台账 ----------

    def cal_meta_get(self, key: str) -> str | None:
        row = self._fetch_one("SELECT value FROM cal_meta WHERE key = ?", (key,))
        return row["value"] if row else None

    def cal_meta_set(self, key: str, value: str):
        self._execute(
            "INSERT INTO cal_meta (key, value, updated_at) VALUES (?, ?, ?)"
            " ON CONFLICT(key) DO UPDATE SET value = excluded.value,"
            " updated_at = excluded.updated_at",
            (key, str(value), now_ms()))

    def cal_meta_del(self, key: str):
        self._execute("DELETE FROM cal_meta WHERE key = ?", (key,))

    # ---------- 打点与日详情切片 ----------

    def cal_counts(self, start_day: str, end_day: str) -> dict:
        """按天聚合：随手记 / Git 提交 / 当日完成待办 / 当日截止待办。
        返回 {YYYY-MM-DD: {manual, git, done, due}}，区间内每天都给（零值也给）。"""
        s = _dt.datetime.strptime(start_day, "%Y-%m-%d").date()
        e = _dt.datetime.strptime(end_day, "%Y-%m-%d").date()
        out = {}
        d = s
        while d <= e:
            out[d.strftime("%Y-%m-%d")] = {"manual": 0, "git": 0, "done": 0, "due": 0}
            d += _dt.timedelta(days=1)
        start_ms, end_ms = self.todo_day_bounds(start_day)[0], self.todo_day_bounds(end_day)[1]
        with self._lock:
            for r in self._db.execute(
                    "SELECT day, "
                    " SUM(CASE WHEN source = 'manual' THEN 1 ELSE 0 END) AS manual, "
                    " SUM(CASE WHEN source != 'manual' THEN 1 ELSE 0 END) AS git "
                    "FROM report_entries WHERE day >= ? AND day <= ? GROUP BY day",
                    (start_day, end_day)).fetchall():
                row = out.setdefault(r["day"], {"manual": 0, "git": 0, "done": 0, "due": 0})
                row["manual"] = int(r["manual"] or 0)
                row["git"] = int(r["git"] or 0)
            # 待办的完成/截止时间是 Unix 毫秒，按本地日聚合
            for col, key in (("completed_at", "done"), ("due_at", "due")):
                for r in self._db.execute(
                        f"SELECT strftime('%Y-%m-%d', {col} / 1000, 'unixepoch',"
                        f" 'localtime') AS day, COUNT(*) AS n FROM todos "
                        f"WHERE {col} IS NOT NULL AND {col} >= ? AND {col} < ? "
                        "GROUP BY day", (start_ms, end_ms)).fetchall():
                    row = out.setdefault(r["day"], {"manual": 0, "git": 0, "done": 0, "due": 0})
                    row[key] = int(r["n"] or 0)
        return out

    def cal_done_todos(self, start_ms: int, end_ms: int, limit: int = 30) -> list:
        """区间内完成的待办（按完成时间升序）。"""
        return self._fetch_all(
            "SELECT * FROM todos WHERE done = 1 AND completed_at IS NOT NULL "
            "AND completed_at >= ? AND completed_at < ? "
            "ORDER BY completed_at ASC LIMIT ?",
            (start_ms, end_ms, limit), self._todo_row)

    def cal_due_todos(self, start_ms: int, end_ms: int, limit: int = 30) -> list:
        """区间内截止的待办（未完成在前，再按截止时间升序）。"""
        return self._fetch_all(
            "SELECT * FROM todos WHERE due_at IS NOT NULL "
            "AND due_at >= ? AND due_at < ? "
            "ORDER BY done ASC, due_at ASC LIMIT ?",
            (start_ms, end_ms, limit), self._todo_row)

    def cal_next_todos(self, after_ms: int, limit: int = 8) -> list:
        """「后续要做什么」：截止在某刻之后的未完成待办，无截止的排最后。"""
        return self._fetch_all(
            "SELECT * FROM todos WHERE done = 0 AND (due_at IS NULL OR due_at >= ?) "
            "ORDER BY (due_at IS NULL) ASC, due_at ASC, priority DESC, created_at DESC "
            "LIMIT ?", (after_ms, limit), self._todo_row)
