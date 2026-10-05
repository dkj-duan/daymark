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
                         "reports": [], "files": [], "snips": [], "frames": []}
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
        files = [
            {k: r[k] for k in ("id", "name", "desc", "type", "size", "state",
                               "created_at")}
            for r in self.storage.search_uploads(q, limit=5)
        ]
        reports = [
            {"kind": r["kind"], "period": r["period"], "created_at": r["created_at"],
             "excerpt": (r["content_md"] or "")[:220]}
            for r in self.storage.list_reports(q=q, limit=5)
        ]
        return 200, {"entries": entries, "projects": projects,
                     "monitors": monitors, "ports": ports,
                     "todos": todos, "clips": clips,
                     "devlogs": devlogs, "notes": notes, "reports": reports,
                     "files": files,
                     "snips": self._search_snips(q),
                     "frames": self._search_frames(q)}

    def _search_snips(self, q: str) -> list:
        """截图库全文命中：凭内容找到截图（图片走 /api/snips/<id>.png）。"""
        rows, _total = self.storage.list_snips(q=q, limit=4)
        return [{"id": r["id"], "ts": r["ts"], "name": r["name"],
                 "text_len": len(r["text"] or ""),
                 "excerpt": self._snippet(r["text"], q)}
                for r in rows]

    def _search_frames(self, q: str) -> list:
        """屏幕记忆帧命中：画面 OCR 文本与窗口标题（图走 /api/memory/frame）。"""
        rows, _total = self.storage.search_frames(q=q, limit=4)
        return [{"id": r["id"], "ts": r["ts"], "app": r["app"], "title": r["title"],
                 "snippet": self._snippet(r["text"] or r["title"], q)}
                for r in rows]

    @staticmethod
    def _snippet(text: str, q: str, width: int = 90) -> str:
        """围绕首个命中词截取上下文；没命中给开头（与 memory 页同口径）。"""
        text = " ".join(str(text or "").split())
        if not text:
            return ""
        low = text.lower()
        pos = len(text)
        for t in str(q).split():
            i = low.find(t.lower())
            if 0 <= i < pos:
                pos = i
        if pos >= len(text):
            return text[:width] + ("…" if len(text) > width else "")
        start = max(0, pos - width // 3)
        end = min(len(text), start + width)
        return ("…" if start > 0 else "") + text[start:end] + ("…" if end < len(text) else "")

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

    def list_processes(self, match, query, body):
        """进程管理：分页列表 + CPU/内存 + 连接聚合。"""
        force = str((query.get("force") or ["0"])[0]).lower() in ("1", "true", "yes")
        tab = str((query.get("tab") or ["all"])[0]).lower() or "all"
        if tab not in ("all", "cpu", "mem", "net", "gui", "listen"):
            tab = "all"
        try:
            limit = int(str((query.get("limit") or ["80"])[0]))
        except (TypeError, ValueError):
            limit = 80
        try:
            offset = int(str((query.get("offset") or ["0"])[0]))
        except (TypeError, ValueError):
            offset = 0
        try:
            from . import process_mgr
            page = process_mgr.list_processes(
                force=force, tab=tab, limit=limit, offset=offset,
            )
        except Exception as e:
            raise ApiError(500, f"获取进程失败：{e}")
        return 200, {
            "processes": page["rows"],
            "count": page["filtered"],
            "total": page["total"],
            "offset": page["offset"],
            "limit": page["limit"],
            "summary": page["summary"],
        }

    def process_detail(self, match, query, body):
        """单进程详情（路径等慢字段按需取）。"""
        try:
            pid = int(str((query.get("pid") or ["0"])[0]))
        except (TypeError, ValueError):
            raise ApiError(400, "缺少 pid")
        if pid <= 0:
            raise ApiError(400, "pid 必须为正整数")
        try:
            from . import process_mgr
            path = process_mgr.get_process_path(pid)
            rows = process_mgr.list_processes(force=False, tab="all", limit=400)["rows"]
            hit = next((r for r in rows if r["pid"] == pid), None)
        except Exception as e:
            raise ApiError(500, f"获取详情失败：{e}")
        if not hit:
            raise ApiError(404, "进程不存在或已退出")
        hit["path"] = path
        return 200, {"process": hit}

    def process_icons(self, match, query, body):
        """批量进程图标：?pids=1,2,3 → {pid: dataURL}。"""
        raw = str((query.get("pids") or [""])[0])
        pids = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                pids.append(int(part))
            except ValueError:
                continue
        if not pids:
            raise ApiError(400, "缺少 pids")
        try:
            from . import process_mgr
            icons = process_mgr.fetch_icons(pids)
        except Exception as e:
            raise ApiError(500, f"获取图标失败：{e}")
        # JSON 键必须是字符串
        return 200, {"icons": {str(k): v for k, v in icons.items()}}

    def kill_process(self, match, query, body):
        """结束任意进程（进程管理页）。"""
        try:
            pid = int(body.get("pid") or 0)
        except (TypeError, ValueError):
            raise ApiError(400, "缺少有效 pid")
        if pid <= 0:
            raise ApiError(400, "pid 必须为正整数")
        try:
            from . import process_mgr
            result = process_mgr.kill_process(pid)
        except ValueError as e:
            raise ApiError(400, str(e))
        except Exception as e:
            raise ApiError(500, f"结束进程失败：{e}")
        return 200, result
