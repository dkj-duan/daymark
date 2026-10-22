"""跨域只读聚合 Mixin：回顾统计、通知时间线、导出。由 storage_core.Storage 组合。

只经 self 复用其它域的行转换 helper（_todo_row/_note_row/todo_day_bounds），
自身不做任何写入。
"""
import json

from ..report_period import kind_label
from .util import now_ms


class StatsStorageMixin:
    def stats_summary(self, start_ms: int, end_ms: int) -> dict:
        """区间回顾：记录/提交/待办/故障，供首页与导出使用。"""
        import datetime as _dt
        start_d = _dt.datetime.fromtimestamp(start_ms / 1000).strftime("%Y-%m-%d")
        end_d = _dt.datetime.fromtimestamp((end_ms - 1) / 1000).strftime("%Y-%m-%d")
        # 逾期只能以「现在」为界：回顾本周时区间末还在未来，
        # 直接用 end_ms 会把今天晚些才到期的待办算成逾期
        overdue_ms = min(now_ms(), end_ms)
        with self._lock:
            ent = self._db.execute(
                "SELECT "
                " SUM(CASE WHEN source='manual' THEN 1 ELSE 0 END) AS manual, "
                " SUM(CASE WHEN source!='manual' THEN 1 ELSE 0 END) AS git, "
                " COUNT(*) AS total "
                "FROM report_entries WHERE day >= ? AND day <= ?",
                (start_d, end_d)).fetchone()
            todo = self._db.execute(
                "SELECT "
                " SUM(CASE WHEN done=1 AND completed_at >= ? AND completed_at < ? "
                "     THEN 1 ELSE 0 END) AS done, "
                " SUM(CASE WHEN created_at >= ? AND created_at < ? THEN 1 ELSE 0 END) AS created, "
                " SUM(CASE WHEN done=0 AND due_at IS NOT NULL AND due_at < ? THEN 1 ELSE 0 END) AS overdue "
                "FROM todos",
                (start_ms, end_ms, start_ms, end_ms, overdue_ms)).fetchone()
            inc = self._db.execute(
                "SELECT COUNT(*) AS n FROM incidents WHERE start_time >= ? AND start_time < ?",
                (start_ms, end_ms)).fetchone()
            reports = self._db.execute(
                "SELECT COUNT(*) AS n FROM reports WHERE created_at >= ? AND created_at < ?",
                (start_ms, end_ms)).fetchone()
            projects = self._db.execute(
                "SELECT COUNT(DISTINCT project_id) AS n FROM report_entries "
                "WHERE day >= ? AND day <= ? AND project_id IS NOT NULL",
                (start_d, end_d)).fetchone()
        return {
            "start_ms": start_ms, "end_ms": end_ms,
            "start_day": start_d, "end_day": end_d,
            "manual": ent["manual"] or 0,
            "git": ent["git"] or 0,
            "entries": ent["total"] or 0,
            "projects": projects["n"] or 0,
            "todos_done": todo["done"] or 0,
            "todos_created": todo["created"] or 0,
            "todos_overdue": todo["overdue"] or 0,
            "incidents": inc["n"] or 0,
            "reports": reports["n"] or 0,
        }

    def stats_series(self, start_day: str, end_day: str) -> list:
        """按天序列：manual/git/记录数 + 当日完成待办，用于回顾曲线。"""
        import datetime as _dt
        s = _dt.datetime.strptime(start_day, "%Y-%m-%d").date()
        e = _dt.datetime.strptime(end_day, "%Y-%m-%d").date()
        days = []
        d = s
        while d <= e:
            ds = d.strftime("%Y-%m-%d")
            d0, d1 = self.todo_day_bounds(ds)
            with self._lock:
                ent = self._db.execute(
                    "SELECT "
                    " SUM(CASE WHEN source='manual' THEN 1 ELSE 0 END) AS manual, "
                    " SUM(CASE WHEN source!='manual' THEN 1 ELSE 0 END) AS git "
                    "FROM report_entries WHERE day = ?", (ds,)).fetchone()
                td = self._db.execute(
                    "SELECT COUNT(*) AS n FROM todos WHERE done=1 "
                    "AND completed_at >= ? AND completed_at < ?", (d0, d1)).fetchone()
            days.append({
                "day": ds,
                "manual": ent["manual"] or 0,
                "git": ent["git"] or 0,
                "entries": (ent["manual"] or 0) + (ent["git"] or 0),
                "todos_done": td["n"] or 0,
            })
            d += _dt.timedelta(days=1)
        return days

    def notice_timeline(self, limit: int = 40) -> list:
        """通知中心时间线：故障/恢复、报告生成、待办提醒/逾期，统一倒序。"""
        items = []
        with self._lock:
            for i in self._db.execute(
                    "SELECT i.*, m.name AS monitor_name FROM incidents i "
                    "LEFT JOIN monitors m ON m.id = i.monitor_id "
                    "ORDER BY i.start_time DESC LIMIT ?", (limit,)).fetchall():
                items.append({
                    "id": f"inc-{i['id']}",
                    "kind": "incident",
                    "title": f"网站监听异常 - {i['monitor_name'] or ('#' + str(i['monitor_id']))}",
                    "body": (i["message"] or "")[:80],
                    "time": i["start_time"],
                    "href": "#/sites",
                    "status": "error",
                })
                if i["end_time"]:
                    items.append({
                        "id": f"inc-up-{i['id']}",
                        "kind": "incident_up",
                        "title": f"网站监听恢复 - {i['monitor_name'] or ('#' + str(i['monitor_id']))}",
                        "body": "",
                        "time": i["end_time"],
                        "href": "#/sites",
                        "status": "success",
                    })
            for r in self._db.execute(
                    "SELECT kind, period, created_at FROM reports "
                    "ORDER BY created_at DESC LIMIT ?", (max(8, limit // 3),)).fetchall():
                what = kind_label(r["kind"])
                items.append({
                    "id": f"rep-{r['kind']}-{r['period']}",
                    "kind": "report",
                    "title": f"{what}已生成 · {r['period']}",
                    "body": "",
                    "time": r["created_at"],
                    "href": (f"#/reports?kind={r['kind']}"
                             f"&period={r['period']}"),
                    "status": "processing",
                })
            now = now_ms()
            for t in self._db.execute(
                    "SELECT id, title, notes, remind_at, due_at FROM todos "
                    "WHERE done = 0 AND ("
                    "  (remind_at IS NOT NULL AND remind_at <= ? AND reminded = 1) "
                    "  OR (due_at IS NOT NULL AND due_at < ?)"
                    ") ORDER BY COALESCE(remind_at, due_at) DESC LIMIT ?",
                    (now, now, max(8, limit // 3))).fetchall():
                ms = t["remind_at"] or t["due_at"]
                overdue = t["due_at"] is not None and t["due_at"] < now
                items.append({
                    "id": f"todo-{t['id']}",
                    "kind": "todo",
                    "title": f"待办{'逾期' if overdue else '提醒'} - {t['title']}",
                    "body": (t["notes"] or "")[:60],
                    "time": ms or now,
                    "href": "#/todo",
                    "status": "warning" if overdue else "processing",
                })
        items.sort(key=lambda x: x["time"] or 0, reverse=True)
        return items[:limit]

    def export_bundle(self) -> dict:
        """导出业务数据（不含剪贴板图片二进制与密钥）。"""
        with self._lock:
            monitors = [dict(r) for r in self._db.execute(
                "SELECT * FROM monitors ORDER BY id").fetchall()]
            for m in monitors:
                try:
                    m["config"] = json.loads(m["config"] or "{}")
                except ValueError:
                    m["config"] = {}
                m["notify"] = bool(m["notify"])
                m["active"] = bool(m["active"])
            entries = [dict(r) for r in self._db.execute(
                "SELECT * FROM report_entries ORDER BY day, created_at").fetchall()]
            reports = [{
                "kind": r["kind"], "period": r["period"],
                "content_md": r["content_md"], "meta": r["meta"] or "",
                "created_at": r["created_at"],
            } for r in self._db.execute(
                "SELECT * FROM reports ORDER BY created_at").fetchall()]
            todos = [self._todo_row(r) for r in self._db.execute(
                "SELECT * FROM todos ORDER BY created_at").fetchall()]
            projects = [dict(r) for r in self._db.execute(
                "SELECT id, name, path, active, author_filter, category, created_at "
                "FROM report_projects ORDER BY id").fetchall()]
            incidents = [dict(r) for r in self._db.execute(
                "SELECT * FROM incidents ORDER BY start_time DESC LIMIT 500").fetchall()]
            devlogs = [dict(r) for r in self._db.execute(
                "SELECT * FROM devlogs ORDER BY day").fetchall()]
            notes = [self._note_row(r) for r in self._db.execute(
                "SELECT * FROM notes ORDER BY updated_at DESC").fetchall()]
            attachments = [dict(r) for r in self._db.execute(
                "SELECT id, note_uid, sha256, kind, name, caption, position, "
                "created_at FROM attachments WHERE deleted_at IS NULL "
                "ORDER BY note_uid, position").fetchall()]
            notify = self.get_setting("notify", {}) or {}
            if isinstance(notify, dict):
                mail = dict(notify.get("email") or {})
                if mail.get("password"):
                    mail["password"] = "***"
                if mail.get("api_key"):
                    mail["api_key"] = "***"
                notify = {**notify, "email": mail}
            report_cfg = self.get_setting("report", {}) or {}
            if isinstance(report_cfg, dict):
                llm = dict(report_cfg.get("llm") or {})
                if llm.get("api_key"):
                    llm["api_key"] = "***"
                report_cfg = {**report_cfg, "llm": llm}
            llm_cfg = self.get_setting("llm", {}) or {}
            if isinstance(llm_cfg, dict):
                conns = []
                for c in (llm_cfg.get("connections") or []):
                    c = dict(c or {})
                    if c.get("api_key"):
                        c["api_key"] = "***"
                    conns.append(c)
                llm_cfg = {**llm_cfg, "connections": conns}
            profile = self.get_setting("profile", {}) or {}
        return {
            "app": "daymark",
            "version": "2.0.0",
            "exported_at": now_ms(),
            "profile": {k: v for k, v in (profile or {}).items() if k != "avatar"},
            "monitors": monitors,
            "report_projects": projects,
            "report_entries": entries,
            "reports": reports,
            "todos": todos,
            "incidents": incidents,
            "devlogs": devlogs,
            "notes": notes,
            "attachments": attachments,
            "settings": {
                "notify": notify,
                "report": report_cfg,
                "llm": llm_cfg,
                "retention_days": self.get_setting("retention_days", 30),
            },
        }

    def export_markdown(self) -> str:
        """人可读导出：工作记录按日汇总 + 待办 + 报告存档索引。"""
        import datetime as _dt
        lines = ["# 日迹 Daymark 数据导出", "",
                 f"导出时间：{_dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", ""]
        with self._lock:
            open_todos = [self._todo_row(r) for r in self._db.execute(
                "SELECT * FROM todos WHERE done = 0 ORDER BY "
                "pinned DESC, (due_at IS NULL) ASC, due_at ASC").fetchall()]
            done_todos = [self._todo_row(r) for r in self._db.execute(
                "SELECT * FROM todos WHERE done = 1 AND completed_at IS NOT NULL "
                "ORDER BY completed_at DESC LIMIT 200").fetchall()]
            days = [r["day"] for r in self._db.execute(
                "SELECT DISTINCT day FROM report_entries ORDER BY day DESC").fetchall()]
            for day in days:
                lines.append(f"## {day}")
                for e in self._db.execute(
                        "SELECT * FROM report_entries WHERE day = ? ORDER BY created_at",
                        (day,)).fetchall():
                    body = (e["content"] or "").strip().replace("\n", " ")
                    if e["source"] != "manual":
                        repo = (e["title"] or "").strip()
                        lines.append(f"- [Git] {repo}｜{body}" if repo else f"- [Git] {body}")
                        continue
                    lines.append(f"- [随手记] {e['title'] or body[:40]}")
                    if body:
                        lines.append(f"  - {body[:120]}")
                d0, d1 = self.todo_day_bounds(day)
                for t in done_todos:
                    if d0 <= (t["completed_at"] or 0) < d1:
                        lines.append(f"- [待办完成] {t['title']}")
                lines.append("")
            if open_todos:
                lines.append("## 待办（未完成）")
                for t in open_todos:
                    lines.append(f"- {t['title']}")
                lines.append("")
            if done_todos:
                lines.append("## 待办（已完成）")
                for t in done_todos:
                    stamp = ""
                    if t.get("completed_at"):
                        stamp = _dt.datetime.fromtimestamp(
                            t["completed_at"] / 1000).strftime(" %Y-%m-%d")
                    lines.append(f"- {t['title']}{stamp}")
                lines.append("")
            reps = self._db.execute(
                "SELECT kind, period, created_at FROM reports ORDER BY created_at DESC LIMIT 30"
            ).fetchall()
            if reps:
                lines.append("## 报告存档")
                for r in reps:
                    what = kind_label(r["kind"])
                    lines.append(f"- {what} · {r['period']}")
                lines.append("")
        return "\n".join(lines).strip() + "\n"

