"""首页聚合 / 搜索 / 端口。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import traceback

from .api_common import (
    ApiError,
    MONITOR_TYPES,
    HTTP_METHODS,
    RANGES,
    SESSION_TTL_MS,
    SEVERITY as _SEVERITY,
    _clamp,
    _clamp_int,
)
from .checker import check, parse_headers, split_host_port
from .storage import now_ms


class HomeApiMixin:

    def home(self, match, query, body):
        import datetime as _dt
        today = _dt.date.today()
        yest = today - _dt.timedelta(days=1)
        t_s, y_s = today.strftime("%Y-%m-%d"), yest.strftime("%Y-%m-%d")

        manual_today = self.storage.count_report_entries(day=t_s, source="manual")
        git_today = self.storage.count_report_entries(day=t_s, source="git")
        git_yest = self.storage.count_report_entries(day=y_s, source="git")
        manual_yest = self.storage.count_report_entries(day=y_s, source="manual")

        monitors = self.storage.list_monitors()
        up = down = deg = paused = 0
        for m in monitors:
            st = self.scheduler.get_state(m["id"])["state"]
            if not m["active"] or st == "paused":
                paused += 1
            elif st == "down":
                down += 1
            elif st == "degraded":
                deg += 1
            else:
                up += 1

        recent = []
        for e in self.storage.report_entries(order="desc", limit=4):
            if e["source"] == "git":
                # title 字段存的是仓库名，content 才是提交信息
                recent.append({
                    "type": "git",
                    "title": (e["content"] or "Git 提交")[:80],
                    "sub": e.get("project_name") or e["title"] or "Git",
                    "time": e["created_at"],
                    "day": e["day"],
                })
            else:
                recent.append({
                    "type": "entry",
                    "title": e["title"] or e["content"],
                    "sub": "日报随手记",
                    "time": e["created_at"],
                    "day": e["day"],
                })
        for i in self.storage.incidents(limit=3):
            recent.append({
                "type": "incident",
                "title": f"网站监听 - {i.get('monitor_name') or i['monitor_id']}",
                "sub": (i.get("message") or "异常")[:40],
                "time": i["start_time"],
            })
        recent.sort(key=lambda r: r["time"], reverse=True)
        import datetime as _dt
        today = _dt.date.today()
        week_start = today - _dt.timedelta(days=today.weekday())
        w_s = int(_dt.datetime.combine(week_start, _dt.time.min).timestamp() * 1000)
        w_e = int(_dt.datetime.combine(today + _dt.timedelta(days=1),
                                       _dt.time.min).timestamp() * 1000)
        week_stats = self.storage.stats_summary(w_s, w_e)
        return 200, {
            "today": {"manual": manual_today, "git": git_today},
            "yesterday": {"manual": manual_yest, "git": git_yest},
            "monitors": {"up": up, "down": down, "degraded": deg, "paused": paused,
                         "total": len(monitors)},
            "recent": recent[:6],
            "week": {
                "entries": week_stats["entries"],
                "manual": week_stats["manual"],
                "git": week_stats["git"],
                "todos_done": week_stats["todos_done"],
                "incidents": week_stats["incidents"],
                "projects": week_stats["projects"],
                "start_day": week_stats["start_day"],
                "end_day": week_stats["end_day"],
            },
        }

    def search(self, match, query, body):
        q = str((query.get("q") or [""])[0]).strip()
        if not q:
            # 空查询也要回齐所有分组，前端按固定键渲染，少一个就会整块崩
            return 200, {"entries": [], "projects": [], "monitors": [], "ports": [],
                         "todos": [], "clips": [], "devlogs": [], "notes": [],
                         "reports": []}
        entries = self.storage.report_entries(q=q, order="desc", limit=6)
        projects = [p for p in self.storage.list_report_projects()
                    if q.lower() in p["name"].lower() or q.lower() in p["path"].lower()][:5]
        monitors = [m for m in self.storage.list_monitors()
                    if q.lower() in m["name"].lower() or q.lower() in m["target"].lower()][:5]
        ports = self._search_ports(q)
        todos = self.storage.search_todos(q, limit=6)
        clips = self.storage.clipboard_items(q=q, limit=5)
        devlogs = self.storage.list_devlogs(q=q, limit=4)
        notes = self.storage.search_notes(q, limit=5)
        reports = [
            {"kind": r["kind"], "period": r["period"], "created_at": r["created_at"],
             "excerpt": (r["content_md"] or "")[:220]}
            for r in self.storage.list_reports(q=q, limit=5)
        ]
        return 200, {"entries": entries, "projects": projects,
                     "monitors": monitors, "ports": ports,
                     "todos": todos, "clips": clips,
                     "devlogs": devlogs, "notes": notes, "reports": reports}

    @staticmethod
    def _search_ports(q: str) -> list:
        """本机 LISTEN 端口搜索（带缓存，避免每次击键跑 netstat）。"""
        try:
            from .ports import list_listening_ports
        except Exception:
            return []
        s = q.strip().lower()
        if not s:
            return []
        out = []
        try:
            for r in list_listening_ports(force=False):
                hay = " ".join(str(x) for x in (
                    r.get("port"), r.get("addr"), r.get("pid"),
                    r.get("process") or "", r.get("name") or "",
                )).lower()
                if s in hay:
                    out.append({**r, "kind": "port"})
                if len(out) >= 6:
                    break
        except Exception:
            return []
        return out

    def list_ports(self, match, query, body):
        force = str((query.get("force") or ["0"])[0]).lower() in ("1", "true", "yes")
        try:
            from .ports import list_listening_ports
            rows = list_listening_ports(force=force)
        except Exception as e:
            raise ApiError(500, f"扫描端口失败：{e}")
        return 200, {"ports": rows, "count": len(rows)}

    def kill_port(self, match, query, body):
        try:
            pid = int(body.get("pid") or 0)
        except (TypeError, ValueError):
            raise ApiError(400, "缺少有效 pid")
        if pid <= 0:
            raise ApiError(400, "pid 必须为正整数")
        try:
            from .ports import kill_listening_process
            result = kill_listening_process(pid)
        except ValueError as e:
            raise ApiError(400, str(e))
        except Exception as e:
            raise ApiError(500, f"关闭端口失败：{e}")
        return 200, result
