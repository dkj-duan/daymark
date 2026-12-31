"""首页聚合 / 搜索 / 端口。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import datetime as dt
import logging
import os
from .common import (
    ApiError,
)

# 今日收尾 / 全局搜索的 except 分支要记日志：以前模块里没定义 log，降级路径一走到就
# NameError，把本来只想「忽略并继续」的请求整个打成 500。
log = logging.getLogger("vigil.api")


class HomeApiMixin:

    def nav_badges(self, match, query, body):
        """侧栏与顶栏轻量聚合状态：单次请求替代多路轮询。"""
        import datetime as _dt
        import logging as _logging
        from .. import notify

        _log = _logging.getLogger("vigil.api")
        today = _dt.date.today()
        day_start = int(_dt.datetime.combine(today, _dt.time.min).timestamp() * 1000)
        day_end = int(_dt.datetime.combine(today + _dt.timedelta(days=1), _dt.time.min).timestamp() * 1000)
        try:
            inbox_pending = int((self.storage.list_inbox_items("pending", "", 1, 0) or {}).get("total") or 0)
        except Exception as exc:
            _log.warning("nav_badges 读取收件箱计数失败：%s", exc)
            inbox_pending = 0
        try:
            tc = self.storage.todo_counts(day_start, day_end) or {}
            todo_today = int(tc.get("today") or 0)
            todo_overdue = int(tc.get("overdue") or 0)
        except Exception as exc:
            _log.warning("nav_badges 读取待办计数失败：%s", exc)
            todo_today = todo_overdue = 0
        try:
            incs = self.storage.incidents(limit=30) or []
            incidents = sum(1 for i in incs if not i.get("end_time"))
        except Exception as exc:
            _log.warning("nav_badges 读取监控告警计数失败：%s", exc)
            incidents = 0
        try:
            mt = self.storage.list_media_tasks("active", 10, 0) or {}
            active_items = mt.get("items") or []
            media_active = int(mt.get("total") or len(active_items))
            media_percent = int(active_items[0].get("percent") or 0) if active_items else 0
        except Exception as exc:
            _log.warning("nav_badges 读取后台任务计数失败：%s", exc)
            media_active = media_percent = 0
        return 200, {
            "inbox_pending": inbox_pending,
            "todo_today": todo_today,
            "todo_overdue": todo_overdue,
            "incidents": incidents,
            "media_active": media_active,
            "media_percent": media_percent,
            "dnd": notify.dnd_status(),
        }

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
        up = down = deg = paused = pending = attention = 0
        for m in monitors:
            st = self.scheduler.get_state(m["id"])["state"]
            if not m["active"] or st == "paused":
                paused += 1
            elif st == "down":
                down += 1
            elif st == "degraded":
                deg += 1
            elif st == "up":
                up += 1
            elif st == "pending":
                pending += 1
            else:
                attention += 1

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
                         "pending": pending, "attention": attention,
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

    def _closeout_day(self, query=None, body=None):
        try:
            return dt.date.fromisoformat(self._day_of(query, body))
        except ValueError as exc:
            raise ApiError(400, "日期无效") from exc

    def _current_daily_md(self, day_key: str):
        """当日正式总结唯一读取口径：优先开发日志非空正文，兼容历史仅存于 reports(daily) 的记录。"""
        dev = self.storage.get_devlog(day_key)
        if dev and str(dev.get("content") or "").strip():
            return dev["content"]
        rep = self.storage.get_report("daily", day_key)
        return rep["content_md"] if rep else None

    def home_closeout(self, match, query, body):
        day = self._closeout_day(query)
        day_key = day.isoformat()
        start, end = self.storage.todo_day_bounds(day_key)
        limit = 100
        entries = {source: self.storage.report_entries(day=day_key, source=source, limit=limit + 1)
                   for source in ("manual", "git", "todo")}
        done = self.storage.completed_todos_between(start, end, limit=limit + 1)
        pending = self.storage.todos(view="today", day_end=end, limit=limit + 1)
        inbox = self.storage.list_inbox_items("pending", "", limit + 1, 0, created_between=(start, end))["items"]
        with self.storage.transaction():
            saved_md = self._current_daily_md(day_key)
            draft = self.storage.get_daily_report_draft(day_key)
        # 补齐当日屏幕活动时长 Top 应用与站点监控异常，免得写日报时来回切页
        activity_top = []
        try:
            act_rows = self.storage.activity_day(day_key) or []
            totals: dict[str, int] = {}
            for r in act_rows:
                app_name = str(r.get("app") or r.get("process") or "").strip()
                if not app_name:
                    continue
                totals[app_name] = totals.get(app_name, 0) + int(r.get("duration_sec") or r.get("seconds") or 0)
            activity_top = [
                {"app": k, "minutes": max(1, round(v / 60)), "seconds": v}
                for k, v in sorted(totals.items(), key=lambda x: -x[1])[:8]
                if v >= 60
            ]
        except Exception as exc:
            log.debug("今日收尾聚合屏幕活动失败（忽略）：%s", exc)
        day_incidents = []
        try:
            for inc in (self.storage.incidents(limit=40) or []):
                st_ms = int(inc.get("start_time") or 0)
                if start <= st_ms < end:
                    day_incidents.append({
                        "id": inc.get("id"),
                        "monitor_id": inc.get("monitor_id"),
                        "message": str(inc.get("message") or "")[:120],
                        "start_time": st_ms,
                        "end_time": inc.get("end_time"),
                    })
        except Exception as exc:
            log.debug("今日收尾聚合监控异常失败（忽略）：%s", exc)
        return 200, {"day": day_key, "manual": entries["manual"][:limit], "git": entries["git"][:limit],
                     "repeat_done": entries["todo"][:limit], "done": done[:limit],
                     "pending": pending[:limit], "inbox": inbox[:limit],
                     "activity_top": activity_top,
                     "incidents": day_incidents[:12],
                     "limited": any(len(rows) > limit for rows in (*entries.values(), done, pending, inbox)),
                     "saved": saved_md,
                     "draft": draft}

    def home_closeout_draft(self, match, query, body):
        if not isinstance(body, dict):
            raise ApiError(400, "草稿请求格式无效")
        day = self._closeout_day(body=body).isoformat()
        md = body.get("md")
        base = body.get("base_md")
        if (not isinstance(md, str) or len(md) > 64000 or "draft_revision" not in body
                or "base_md" not in body or (base is not None and not isinstance(base, str))):
            raise ApiError(400, "草稿格式无效或正文超过 64000 字")
        with self.storage.transaction():
            current = self.storage.get_daily_report_draft(day)
            # 已完成的请求可能没收到响应；相同内容可以安全重试。
            if current and current["content_md"] == md and current["base_md"] == base:
                return 200, {"draft": current}
            if not current and md == (base or ""):
                return 200, {"draft": None}
            if body["draft_revision"] != (current["revision"] if current else None):
                raise ApiError(409, "草稿已在别处更新，请复制当前内容后重新打开")
            if md == (base or ""):
                self.storage.delete_daily_report_draft(day)
                return 200, {"draft": None}
            return 200, {"draft": self.storage.save_daily_report_draft(day, md, base)}

    def home_closeout_save(self, match, query, body):
        from .. import devlog as devlog_mod
        day = self._closeout_day(body=body).isoformat()
        md = str(body.get("md") or "").strip()
        if not md or len(md) > 64000:
            raise ApiError(400, "日志正文须在 1 到 64000 字之间")
        if "expected" not in body:
            raise ApiError(400, "请先读取当天的开发日志")
        with self.storage.transaction():
            cur_saved = self._current_daily_md(day)
            if body["expected"] != cur_saved:
                raise ApiError(409, "当天开发日志已在别处更新，请重新打开并核对已保存的内容")
            if "draft_revision" in body:
                current = self.storage.get_daily_report_draft(day)
                if body["draft_revision"] != (current["revision"] if current else None):
                    raise ApiError(409, "草稿已在别处更新，请重新打开今日收尾")
                self.storage.delete_daily_report_draft(day)
            # 主落盘进入开发日志（devlogs），同时双写 reports(daily) 保持搜索/导出兼容
            existing_dev = self.storage.get_devlog(day)
            first_line = md.splitlines()[0].strip() if md else ""
            derived_title = (
                first_line.lstrip("#").strip()[:120]
                if first_line.startswith("#")
                else ""
            )
            title = (
                (existing_dev.get("title") or "").strip()
                if existing_dev and (existing_dev.get("title") or "").strip()
                else (derived_title or devlog_mod.day_title(day))
            )
            dev_row = self.storage.save_devlog(day, title=title, content=md, source="manual")
            self.storage.save_report("daily", day, md)
        return 200, {"md": md, "devlog": dev_row}

    def home_closeout_defer(self, match, query, body):
        tid = int(match.group(1))
        if tid > (1 << 63) - 1:
            raise ApiError(404, "待办不存在")
        today = dt.date.today()
        if self._closeout_day(body=body) != today:
            raise ApiError(409, "日期已变更，请重新打开今日收尾")
        _, end = self.storage.todo_day_bounds(today.isoformat())
        with self.storage.transaction():
            item = self.storage.get_todo(tid)
            if not item:
                raise ApiError(404, "待办不存在")
            due = item["due_at"]
            if item["done"] or due is None or due >= end or due != body.get("due_at"):
                raise ApiError(409, "待办状态已变更，请重新打开今日收尾")
            due_time = dt.datetime.fromtimestamp(due / 1000).time()
            new_due = int(dt.datetime.combine(today + dt.timedelta(days=1), due_time).timestamp() * 1000)
            remind = item["remind_at"]
            new_remind = max(end, new_due - max(0, due - remind)) if remind is not None else None
            item = self.storage.update_todo(tid, due_at=new_due, remind_at=new_remind)
        return 200, {"item": item}

    def search(self, match, query, body):
        q = str((query.get("q") or [""])[0]).strip()
        if not q:
            # 空查询也要回齐所有分组，前端按固定键渲染，少一个就会整块崩
            return 200, {"entries": [], "projects": [], "monitors": [], "ports": [],
                         "todos": [], "clips": [], "devlogs": [], "notes": [],
                         "reports": [], "files": [], "local_files": [], "auto_tasks": [],
                         "frames": [], "trending": [], "inbox": [], "ssh": [],
                         "countdowns": [], "proxy_rules": [], "proxy_sessions": [], "passwords": [],
                         "global_chats": []}
        ql = q.lower()
        entries = self.storage.report_entries(q=q, order="desc", limit=6)
        projects = [p for p in self.storage.list_report_projects()
                    if ql in p["name"].lower() or ql in p["path"].lower()][:5]
        monitors = [m for m in self.storage.list_monitors()
                    if ql in m["name"].lower() or ql in m["target"].lower()][:5]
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
        inbox_hits = self._search_inbox(q)
        ssh_hits = self._search_ssh(ql)
        countdown_hits = self._search_countdowns(ql)
        proxy_rule_hits = self._search_proxy_rules(ql)
        proxy_session_hits = self._search_proxy_sessions(ql)
        password_hits = self._search_passwords(q)
        local_files = self._search_local_files(q)
        auto_tasks = self._search_auto_tasks(q)
        global_chats = self.storage.search_global_chat(q, limit=5)
        return 200, {"entries": entries, "projects": projects,
                     "monitors": monitors, "ports": ports,
                     "todos": todos, "clips": clips,
                     "devlogs": devlogs, "notes": notes, "reports": reports,
                     "files": files,
                     "local_files": local_files,
                     "auto_tasks": auto_tasks,
                     "frames": self._search_frames(q),
                     "trending": self._search_trending(q),
                     "inbox": inbox_hits,
                     "ssh": ssh_hits,
                     "countdowns": countdown_hits,
                     "proxy_rules": proxy_rule_hits,
                     "proxy_sessions": proxy_session_hits,
                     "passwords": password_hits,
                     "global_chats": global_chats}

    def _search_local_files(self, q: str) -> list:
        try:
            from .. import file_index
            res = file_index.search(self.storage, q, limit=5) or {}
            out = []
            for it in (res.get("items") or [])[:5]:
                out.append({
                    "path": it.get("path") or "",
                    "name": it.get("name") or "",
                    "dir": it.get("dir") or "",
                    "size": int(it.get("size") or 0),
                    "is_dir": bool(it.get("is_dir")),
                })
            return out
        except Exception as exc:
            log.debug("全局搜索本机文件索引跳过：%s", exc)
            return []

    def _search_auto_tasks(self, q: str) -> list:
        try:
            from .. import launcher
            return launcher.search_auto_tasks(self.storage, q, limit=4)
        except Exception as exc:
            log.debug("全局搜索自动化任务跳过：%s", exc)
            return []

    def _search_inbox(self, q: str) -> list:
        out = []
        for state in ("pending", "processed"):
            res = self.storage.list_inbox_items(state, q, 4, 0) or {}
            for it in (res.get("items") or []):
                out.append({**it, "state": state})
                if len(out) >= 5:
                    return out
        return out

    def _search_ssh(self, ql: str) -> list:
        out = []
        for h in (self.storage.list_ssh_hosts() or []):
            hay = f"{h.get('name', '')} {h.get('host', '')} {h.get('username', '')} {h.get('group_name', '')}".lower()
            if ql in hay:
                out.append({
                    "kind": "host", "id": h.get("id"),
                    "name": h.get("name") or h.get("host"),
                    "host": h.get("host", ""), "port": h.get("port", 22),
                    "username": h.get("username", ""),
                })
                if len(out) >= 4:
                    break
        for sn in (self.storage.list_ssh_snips() or []):
            hay = f"{sn.get('name', '')} {sn.get('command', '')}".lower()
            if ql in hay:
                out.append({
                    "kind": "snip", "id": sn.get("id"),
                    "name": sn.get("name", ""),
                    "command": str(sn.get("command") or "")[:120],
                })
                if len(out) >= 6:
                    break
        return out

    def _search_countdowns(self, ql: str) -> list:
        out = []
        for c in (self.storage.list_countdowns() or []):
            hay = f"{c.get('title', '')} {c.get('note', '')} {c.get('day', '')}".lower()
            if ql in hay:
                out.append({
                    "uid": c.get("uid"), "title": c.get("title", ""),
                    "day": c.get("day", ""), "days_left": c.get("days_left"),
                })
                if len(out) >= 4:
                    break
        return out

    def _search_proxy_rules(self, ql: str) -> list:
        out = []
        for r in (self.storage.list_proxy_rules() or []):
            hay = f"{r.get('name', '')} {r.get('pattern', '')} {r.get('kind', '')}".lower()
            if ql in hay:
                out.append({
                    "id": r.get("id"), "name": r.get("name", ""),
                    "kind": r.get("kind", ""), "pattern": r.get("pattern", ""),
                    "enabled": bool(r.get("enabled")),
                })
                if len(out) >= 4:
                    break
        return out

    def _search_proxy_sessions(self, ql: str) -> list:
        out = []
        for s in (self.storage.list_proxy_sessions() or []):
            hay = f"{s.get('name', '')} {s.get('note', '')}".lower()
            if ql in hay:
                out.append({
                    "id": s.get("id"), "name": s.get("name", ""),
                    "flow_count": s.get("flow_count", 0),
                    "created_at": s.get("created_at"),
                })
                if len(out) >= 4:
                    break
        return out

    def _search_passwords(self, q: str) -> list:
        from .. import passwords as pw
        return pw.search_meta(self.storage, q, limit=4)

    def timeline(self, match, query, body):
        """单日跨模块时间线：记录 + 待办 + 笔记 + 开发日志 + 屏幕活动 + 监控故障。"""
        import datetime as _dt
        raw_day = str((query.get("day") or [""])[0]).strip()
        try:
            d = _dt.date.fromisoformat(raw_day) if raw_day else _dt.date.today()
        except ValueError:
            raise ApiError(400, "日期格式需为 YYYY-MM-DD")
        day_s = d.strftime("%Y-%m-%d")
        start_ms = int(_dt.datetime(d.year, d.month, d.day).timestamp() * 1000)
        end_ms = start_ms + 24 * 3600 * 1000

        entries = self.storage.report_entries(day=day_s, order="asc", limit=200)
        devlogs = self.storage.list_devlogs(start_day=day_s, end_day=day_s, limit=50)
        # 当天完成或到期的待办
        todos_all = self.storage.todos(view="all", limit=200) or []
        todos = [
            {"id": t.get("id"), "title": t.get("title"), "done": bool(t.get("done")),
             "due_at": t.get("due_at"), "completed_at": t.get("completed_at")}
            for t in todos_all
            if (t.get("completed_at") and start_ms <= int(t["completed_at"]) < end_ms)
            or (t.get("due_at") and str(t.get("due_at")).startswith(day_s))
            or (t.get("due_at") and isinstance(t.get("due_at"), (int, float))
                and start_ms <= int(t["due_at"]) < end_ms)
        ][:80]
        # 当天创建或更新的笔记
        notes_all = self.storage.recent_notes(limit=120) or []
        notes = [
            {"uid": n.get("uid"), "title": n.get("title") or "未命名笔记",
             "word_count": n.get("word_count", 0),
             "updated_at": n.get("updated_at"), "created_at": n.get("created_at")}
            for n in notes_all
            if (n.get("updated_at") and start_ms <= int(n["updated_at"]) < end_ms)
            or (n.get("created_at") and start_ms <= int(n["created_at"]) < end_ms)
        ][:40]
        # 监控故障事件
        inc_all = self.storage.incidents(limit=120) or []
        incidents = [
            {"id": i.get("id"), "monitor_id": i.get("monitor_id"),
             "monitor_name": i.get("monitor_name") or i.get("name") or "",
             "state": i.get("state") or i.get("status") or "",
             "detail": i.get("detail") or i.get("message") or "",
             "started_at": i.get("started_at") or i.get("ts") or 0}
            for i in inc_all
            if start_ms <= int(i.get("started_at") or i.get("ts") or 0) < end_ms
        ][:40]
        # 屏幕使用时长 Top Apps
        act_rows = []
        try:
            act_rows = self.storage.activity_day(day_s) or []
        except Exception as exc:
            import logging
            logging.getLogger("vigil.api").warning("读取当日屏幕活动失败：%s", exc)
        app_totals = {}
        for r in act_rows:
            app_name = str(r.get("app") or r.get("process") or "未知应用")
            sec = int(r.get("duration_sec") or r.get("seconds") or r.get("dur") or 0)
            app_totals[app_name] = app_totals.get(app_name, 0) + sec
        top_apps = [
            {"app": k, "seconds": v}
            for k, v in sorted(app_totals.items(), key=lambda x: -x[1])[:8]
            if v > 0
        ]
        return 200, {
            "day": day_s,
            "entries": entries,
            "devlogs": devlogs,
            "todos": todos,
            "notes": notes,
            "incidents": incidents,
            "activity": {
                "total_seconds": sum(app_totals.values()),
                "top_apps": top_apps,
            },
        }

    def _search_trending(self, q: str) -> list:
        """GitHub 热榜命中：近期缓存里的项目（含所在日期，供跳转回放）。"""
        from .. import trending
        return trending.search_items(self.storage, q, limit=4)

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
        """搜索本机 TCP 监听与 UDP 绑定，共用端口页快照。"""
        try:
            from ..ports import port_snapshot
        except Exception:
            return []
        s = q.strip().lower()
        if not s:
            return []
        out = []
        try:
            for r in port_snapshot()["ports"]:
                hay = " ".join(str(x) for x in (
                    r.get("proto"), r.get("port"), r.get("addr"), r.get("pid"),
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
        proto = str((query.get("proto") or ["tcp"])[0]).lower()
        if proto not in ("tcp", "udp", "all"):
            raise ApiError(400, "无效的协议类型")
        try:
            from ..ports import port_snapshot
            snapshot = port_snapshot(force=force)
        except Exception as e:
            raise ApiError(500, f"扫描端口失败：{e}")
        rows = [r for r in snapshot["ports"] if proto == "all" or r["proto"] == proto]
        return 200, {"ports": rows, "count": len(rows), "at": snapshot["at"]}

    def kill_port(self, match, query, body):
        try:
            pid = int(body.get("pid") or 0)
        except (TypeError, ValueError):
            raise ApiError(400, "缺少有效 pid")
        if pid <= 0:
            raise ApiError(400, "pid 必须为正整数")
        try:
            from ..ports import kill_listening_process
            result = kill_listening_process(pid)
        except ValueError as e:
            raise ApiError(400, str(e))
        except Exception as e:
            raise ApiError(500, f"关闭端口失败：{e}")
        return 200, result

    def list_processes(self, match, query, body):
        """进程管理：工作台使用一致的轻量树快照，保留原分页接口。"""
        force = str((query.get("force") or ["0"])[0]).lower() in ("1", "true", "yes")
        whole_tree = (query.get("view") or [""])[0] == "tree"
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
            from .. import process_mgr
            page = process_mgr.list_processes(
                force=force, tab=tab, limit=limit, offset=offset,
                q=str((query.get("q") or [""])[0])[:128],
                whole_tree=whole_tree,
            )
        except Exception as e:
            raise ApiError(500, f"获取进程失败：{e}")
        return 200, {
            "processes": page["rows"],
            "at": page["at"],
            "selfPid": os.getpid(),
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
            from .. import process_mgr
            path = process_mgr.get_process_path(pid)
            rows = process_mgr.list_processes(q=f"pid:{pid}", limit=1)["rows"]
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
            from .. import process_mgr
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
            from .. import process_mgr
            result = process_mgr.kill_process(pid, expected_key=body.get("key"))
        except ValueError as e:
            raise ApiError(400, str(e))
        except Exception as e:
            raise ApiError(500, f"结束进程失败：{e}")
        return 200, result
