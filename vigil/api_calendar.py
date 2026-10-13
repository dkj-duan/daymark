"""日历 API：月视图（节假日/补班 + 黄历 + 每日打点）与单日总览（做了什么/要做什么）。

节假日数据经 `cal_tools.ensure_year` 按年缓存进本地库——**成功后不再调公共 API**；
黄历是本地计算（lunar_python，缺包降级）。本层不写裸 SQL，切片查询全在 storage_cal。
"""
from __future__ import annotations

import datetime as _dt

from .api_common import ApiError
from . import cal_tools


def _parse_ym(ym: str) -> _dt.date:
    try:
        d = _dt.datetime.strptime(ym, "%Y-%m").date()
    except ValueError:
        raise ApiError(400, "ym 需为 YYYY-MM")
    return d.replace(day=1)


def _parse_date(date: str) -> _dt.date:
    try:
        return _dt.datetime.strptime(date, "%Y-%m-%d").date()
    except ValueError:
        raise ApiError(400, "date 需为 YYYY-MM-DD")


def _entry_view(e: dict) -> dict:
    """日详情里的记录行：git 的 title 是仓库名、content 才是提交信息。"""
    content = (e.get("content") or "").strip()
    return {
        "id": e.get("id"),
        "source": e.get("source") or "manual",
        "title": (e.get("title") or "")[:120],
        "excerpt": content[:300],
        "project_name": e.get("project_name") or "",
        "author": e.get("author") or "",
        "created_at": e.get("created_at"),
        "committed_at": e.get("committed_at") or 0,
    }


def _todo_view(t: dict) -> dict:
    return {
        "id": t.get("id"), "title": (t.get("title") or "")[:120],
        "done": bool(t.get("done")), "priority": t.get("priority") or 1,
        "due_at": t.get("due_at"), "completed_at": t.get("completed_at"),
    }


class CalendarApiMixin:

    def calendar_month(self, match, query, body):
        """?ym=YYYY-MM → 6×7 整月网格：节假日/补班/农历标签 + 每日活动打点。"""
        ym = str((query.get("ym") or [""])[0]).strip()
        first = _parse_ym(ym)
        grid_start = first - _dt.timedelta(days=first.weekday())   # 周一起
        grid_end = grid_start + _dt.timedelta(days=41)

        # 网格跨年时两年都补；已缓存年份零网络（ensure_year 内部台账判定）
        fetch = {}
        for y in sorted({grid_start.year, grid_end.year}):
            fetch[str(y)] = cal_tools.ensure_year(self.storage, y)

        hol_map = {r["date"]: r for r in self.storage.cal_days_between(
            grid_start.isoformat(), grid_end.isoformat())}
        counts = self.storage.cal_counts(grid_start.isoformat(), grid_end.isoformat())
        today = _dt.date.today().isoformat()

        days = []
        for i in range(42):
            d = grid_start + _dt.timedelta(days=i)
            ds = d.isoformat()
            hol = hol_map.get(ds) or {}
            info = cal_tools.lunar_info(ds)
            hol_name = hol.get("holiday") or ""
            days.append({
                "date": ds,
                "day": d.day,
                "week": d.weekday(),
                "other_month": d.month != first.month,
                "is_today": ds == today,
                "day_type": hol.get("day_type") or "work",
                "holiday": hol_name,
                "target": hol.get("target") or "",
                "wage": hol.get("wage") or 1,
                "label": cal_tools.cell_label(info, hol_name),
                "festivals": (info.get("festivals") or []) + (info.get("solar_festivals") or []),
                "term": info.get("term") or "",
                "counts": counts.get(ds) or {"manual": 0, "git": 0, "done": 0, "due": 0},
            })
        return 200, {
            "ym": ym,
            "today": today,
            "days": days,
            "fetch": fetch,
            "lunar_available": cal_tools.lunar_available(),
        }

    def calendar_day(self, match, query, body):
        """?date=YYYY-MM-DD → 单日总览：黄历 + 当天做了什么 + 后续要做什么。"""
        date = str((query.get("date") or [""])[0]).strip()
        day = _parse_date(date)
        fetch = cal_tools.ensure_year(self.storage, day.year)
        hol = self.storage.cal_day(date) or {}
        info = cal_tools.lunar_info(date)

        d0, d1 = self.storage.todo_day_bounds(date)
        counts = (self.storage.cal_counts(date, date).get(date)
                  or {"manual": 0, "git": 0, "done": 0, "due": 0})
        devlog = self.storage.get_devlog(date)
        return 200, {
            "date": date,
            "week": day.weekday(),
            "day_type": hol.get("day_type") or "work",
            "holiday": hol.get("holiday") or "",
            "target": hol.get("target") or "",
            "wage": hol.get("wage") or 1,
            "lunar": info,
            "counts": counts,
            "entries": [_entry_view(e) for e in self.storage.report_entries(
                day=date, order="asc", limit=80)],
            "devlog": {
                "id": devlog["id"], "title": devlog["title"] or "",
                "excerpt": (devlog["content"] or "")[:600],
                "word_count": devlog["word_count"] or 0,
            } if devlog else None,
            "todos_done": [_todo_view(t) for t in self.storage.cal_done_todos(d0, d1)],
            "todos_due": [_todo_view(t) for t in self.storage.cal_due_todos(d0, d1)],
            "todos_next": [_todo_view(t) for t in self.storage.cal_next_todos(d1, 8)],
            "fetch": fetch,
            "lunar_available": cal_tools.lunar_available(),
        }
