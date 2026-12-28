"""全局项目视图的跨模块关联、分页查询、反向标签与本周工时统计。

支持 5 类一等公民实体与 report_projects 多对多互连：
  todo    ↔ project_todo_links (todo_id)
  note    ↔ project_note_links (note_uid)
  devlog  ↔ project_devlog_links (devlog_day)
  monitor ↔ project_monitor_links (monitor_id)
  ssh     ↔ project_ssh_links (ssh_host_id)
"""
from __future__ import annotations

from dataclasses import dataclass
import datetime as _dt
import json
import os

from .util import like_all, now_ms


@dataclass(frozen=True)
class _Target:
    table: str
    link_table: str
    link_key: str
    id_column: str
    columns: str
    visible: str
    order: str
    search_columns: tuple[str, ...]
    fts_kind: str = ""
    numeric_id: bool = True


_TARGETS: dict[str, _Target] = {
    "todo": _Target(
        "todos", "project_todo_links", "todo_id", "id",
        "t.id, t.title, t.done, t.due_at, t.repeat, t.priority", "1=1",
        "t.done ASC, t.pinned DESC, t.due_at IS NULL, t.due_at, t.updated_at DESC, t.id DESC",
        ("t.title", "t.notes", "t.tags"),
        fts_kind="todo", numeric_id=True,
    ),
    "note": _Target(
        "notes", "project_note_links", "note_uid", "uid",
        "t.uid, t.title, t.folder, t.updated_at", "t.deleted_at IS NULL",
        "t.pinned DESC, t.updated_at DESC, t.uid ASC",
        ("t.title", "t.body", "t.tags"),
        fts_kind="note", numeric_id=False,
    ),
    "devlog": _Target(
        "devlogs", "project_devlog_links", "devlog_day", "day",
        "t.id, t.day, t.title, t.word_count, t.source, t.updated_at", "1=1",
        "t.day DESC, t.id DESC",
        ("t.day", "t.title", "t.content"),
        fts_kind="", numeric_id=False,
    ),
    "monitor": _Target(
        "monitors", "project_monitor_links", "monitor_id", "id",
        "t.id, t.name, t.type, t.target, t.config, t.active, t.updated_at", "1=1",
        "t.active DESC, t.id ASC",
        ("t.name", "t.target"),
        fts_kind="", numeric_id=True,
    ),
    "ssh": _Target(
        "ssh_hosts", "project_ssh_links", "ssh_host_id", "id",
        "t.id, t.name, t.host, t.port, t.username, t.auth_type, t.group_name, t.os, t.last_connected_at", "1=1",
        "t.last_connected_at DESC, t.id DESC",
        ("t.name", "t.host", "t.username", "t.group_name"),
        fts_kind="", numeric_id=True,
    ),
}

LINK_KINDS = tuple(_TARGETS.keys())


class ProjectWorkspaceStorageMixin:

    def _enrich_workspace_items(self, kind: str, rows: list[dict]) -> list[dict]:
        if not rows:
            return rows
        if kind == "monitor":
            now = now_ms()
            exp_map = self.expiry_map(now)
            out = []
            for r in rows:
                mid = int(r["id"])
                hb = self._fetch_one(
                    "SELECT time, status, latency, msg FROM heartbeats "
                    "WHERE monitor_id = ? ORDER BY time DESC LIMIT 1", (mid,))
                try:
                    cfg = json.loads(r.get("config") or "{}")
                except (TypeError, ValueError):
                    cfg = {}
                exp = exp_map.get(mid)
                out.append({
                    "id": mid,
                    "name": r["name"],
                    "type": r["type"],
                    "target": r["target"],
                    "group": str(cfg.get("group") or ""),
                    "active": bool(r["active"]),
                    "last_status": hb["status"] if hb else None,
                    "last_latency": round(float(hb["latency"] or 0), 1) if hb else None,
                    "last_time": hb["time"] if hb else 0,
                    "last_msg": hb["msg"] if hb else "",
                    "expiry_days": int(exp["days"]) if exp and exp.get("days") is not None else None,
                })
            return out
        return rows

    def project_workspace_items(self, project_id, kind, *, linked=True, q="", limit=30, offset=0):
        target = _TARGETS[kind]
        relation = f"l.project_id = ? AND l.{target.link_key} = t.{target.id_column}"
        if linked:
            source = f"{target.link_table} l JOIN {target.table} t ON l.{target.link_key} = t.{target.id_column}"
            filters = f"{target.visible} AND l.project_id = ?"
        else:
            source = f"{target.table} t"
            filters = f"{target.visible} AND NOT EXISTS (SELECT 1 FROM {target.link_table} l WHERE {relation})"
        args = [project_id]
        if q:
            if target.fts_kind:
                condition, search_args = self._search_cond(
                    target.fts_kind, f"t.{target.id_column}", q,
                    target.search_columns, numeric=target.numeric_id)
            else:
                condition, search_args = like_all(target.search_columns, q)
            if condition:
                filters += f" AND {condition}"
                args.extend(search_args)
        rows = self._fetch_all(
            f"SELECT {target.columns} FROM {source} WHERE {filters} ORDER BY {target.order} LIMIT ? OFFSET ?",
            (*args, limit, offset))
        return self._enrich_workspace_items(kind, rows)

    def project_workspace_open_todos(self, project_id) -> int:
        return int(self._fetch_one(
            "SELECT COUNT(*) AS total FROM project_todo_links l JOIN todos t ON t.id = l.todo_id "
            "WHERE l.project_id = ? AND t.done = 0", (project_id,))["total"])

    def project_workspace_counts(self, project_id: int) -> dict:
        """项目概览计数摘要（一次轻量统计）。"""
        pid = int(project_id)
        open_todos = self.project_workspace_open_todos(pid)
        notes_count = int(self._fetch_one(
            "SELECT COUNT(*) AS n FROM project_note_links l JOIN notes t ON t.uid = l.note_uid "
            "WHERE l.project_id = ? AND t.deleted_at IS NULL", (pid,))["n"])
        devlogs_count = int(self._fetch_one(
            "SELECT COUNT(*) AS n FROM project_devlog_links l JOIN devlogs t ON t.day = l.devlog_day "
            "WHERE l.project_id = ?", (pid,))["n"])
        monitors_count = int(self._fetch_one(
            "SELECT COUNT(*) AS n FROM project_monitor_links l JOIN monitors t ON t.id = l.monitor_id "
            "WHERE l.project_id = ?", (pid,))["n"])
        ssh_count = int(self._fetch_one(
            "SELECT COUNT(*) AS n FROM project_ssh_links l JOIN ssh_hosts t ON t.id = l.ssh_host_id "
            "WHERE l.project_id = ?", (pid,))["n"])
        return {
            "open_todos": open_todos,
            "notes_count": notes_count,
            "devlogs_count": devlogs_count,
            "monitors_count": monitors_count,
            "ssh_count": ssh_count,
        }

    def project_weekly_hours(self, project: dict, today: _dt.date | None = None) -> dict:
        """计算本项目本周（周一至周日）投入工时。

        双源融合（真实透明）：
        1. 屏幕时间追踪（activity_events）：按项目名 / 仓库目录名匹配本周前台窗口标题；
        2. Git 提交会话估算（report_entries）：45 分钟内相邻提交归为同一编码会话，
           每段会话起点前置 25 分钟，得到最小编码投入时长。
        返回总秒数、小时数、来源说明与周一~周日 7 天明细（分钟 + 提交数）。
        """
        pid = int(project["id"])
        ref_day = today or _dt.date.today()
        monday = ref_day - _dt.timedelta(days=ref_day.weekday())
        days = [(monday + _dt.timedelta(days=i)).isoformat() for i in range(7)]
        start_day, end_day = days[0], days[-1]

        # 1. Git 提交按天与会话估算
        commits = self._fetch_all(
            "SELECT day, COALESCE(NULLIF(committed_at, 0), created_at) AS ts "
            "FROM report_entries WHERE project_id = ? AND source = 'git' "
            "AND day >= ? AND day <= ? ORDER BY ts ASC",
            (pid, start_day, end_day))
        commit_by_day: dict[str, list[int]] = {d: [] for d in days}
        for c in commits:
            d = c["day"]
            if d in commit_by_day:
                commit_by_day[d].append(int(c["ts"] or 0))

        commit_sec_by_day: dict[str, int] = {}
        for d, ts_list in commit_by_day.items():
            if not ts_list:
                commit_sec_by_day[d] = 0
                continue
            # 相邻提交间隔 ≤ 45 分钟视为连续会话；每段会话额外补 25 分钟编码前置时间
            total_s = 0
            sess_start = ts_list[0]
            sess_end = ts_list[0]
            for ts in ts_list[1:]:
                if ts - sess_end <= 45 * 60 * 1000:
                    sess_end = ts
                else:
                    total_s += 25 * 60 + max(0, (sess_end - sess_start) // 1000)
                    sess_start = sess_end = ts
            total_s += 25 * 60 + max(0, (sess_end - sess_start) // 1000)
            # 单日估算封顶 12 小时，避免异常时间戳拉歪统计
            commit_sec_by_day[d] = min(12 * 3600, total_s)

        # 2. 屏幕活动按项目名 / 仓库目录名匹配
        keywords: list[str] = []
        name = str(project.get("name") or "").strip()
        repo_base = os.path.basename(str(project.get("path") or "").rstrip("\\/")).strip()
        for tok in (name, repo_base):
            low = tok.lower()
            if len(low) >= 2 and low not in keywords:
                keywords.append(low)

        act_sec_by_day: dict[str, int] = {d: 0 for d in days}
        if keywords:
            conds = " OR ".join("LOWER(title) LIKE ?" for _ in keywords)
            args = [start_day, end_day, *(f"%{kw}%" for kw in keywords)]
            rows = self._fetch_all(
                f"SELECT day, SUM(seconds) AS sec FROM activity_events "
                f"WHERE day >= ? AND day <= ? AND ({conds}) GROUP BY day",
                tuple(args))
            for r in rows:
                if r["day"] in act_sec_by_day:
                    act_sec_by_day[r["day"]] = max(0, int(r["sec"] or 0))

        act_total = sum(act_sec_by_day.values())
        commit_total = sum(commit_sec_by_day.values())
        use_activity = act_total > 0

        daily = []
        for idx, d in enumerate(days):
            sec = max(act_sec_by_day[d], commit_sec_by_day[d]) if use_activity else commit_sec_by_day[d]
            daily.append({
                "day": d,
                "weekday": idx,
                "minutes": round(sec / 60.0, 1),
                "commits": len(commit_by_day[d]),
            })

        total_sec = sum(max(act_sec_by_day[d], commit_sec_by_day[d]) if use_activity else commit_sec_by_day[d] for d in days)
        active_days = sum(1 for item in daily if item["minutes"] > 0 or item["commits"] > 0)
        return {
            "start_day": start_day,
            "end_day": end_day,
            "total_seconds": total_sec,
            "total_hours": round(total_sec / 3600.0, 1),
            "activity_seconds": act_total,
            "commit_seconds": commit_total,
            "week_commits": len(commits),
            "active_days": active_days,
            "source": "屏幕活动 + 提交" if (act_total > 0 and commit_total > 0)
                      else "屏幕活动" if act_total > 0
                      else "Git 提交估算" if commit_total > 0
                      else "暂无记录",
            "daily": daily,
        }

    def link_project_workspace_items(self, project_id, kind, identifiers):
        target = _TARGETS[kind]
        placeholders = ",".join("?" for _ in identifiers)
        with self.transaction():
            if not self.get_report_project(project_id):
                raise LookupError("项目不存在")
            found = self._fetch_all(
                f"SELECT t.{target.id_column} AS id FROM {target.table} t WHERE {target.visible} "
                f"AND t.{target.id_column} IN ({placeholders})", tuple(identifiers))
            if len(found) != len(identifiers):
                raise LookupError("部分待关联条目已不存在，请刷新后重试")
            for identifier in identifiers:
                self._execute(
                    f"INSERT INTO {target.link_table} (project_id, {target.link_key}) VALUES (?, ?) "
                    "ON CONFLICT DO NOTHING", (project_id, identifier))

    def unlink_project_workspace_item(self, project_id, kind, identifier):
        target = _TARGETS[kind]
        self._execute(
            f"DELETE FROM {target.link_table} WHERE project_id = ? AND {target.link_key} = ?",
            (project_id, identifier))

    # ---------- 反向查询与全站实体打项目标签 ----------

    def entity_projects(self, kind: str, identifier) -> list[dict]:
        """查询某实体（待办/笔记/开发日志/监控站点/SSH 主机）所属的全部项目。"""
        target = _TARGETS[kind]
        return self._fetch_all(
            f"SELECT p.id, p.name, p.category, p.path FROM {target.link_table} l "
            f"JOIN report_projects p ON p.id = l.project_id "
            f"WHERE l.{target.link_key} = ? ORDER BY p.name ASC, p.id ASC",
            (identifier,))

    def set_entity_projects(self, kind: str, identifier, project_ids: list[int]) -> list[dict]:
        """原子替换某实体的所属项目标签列表。devlog 允许在正文落盘前预打标签。"""
        target = _TARGETS[kind]
        clean_ids = list(dict.fromkeys(int(pid) for pid in project_ids))
        with self.transaction():
            if kind != "devlog":
                exists = self._fetch_one(
                    f"SELECT 1 AS ok FROM {target.table} t WHERE {target.visible} "
                    f"AND t.{target.id_column} = ?", (identifier,))
                if not exists:
                    raise LookupError("目标条目不存在")
            if clean_ids:
                ph = ",".join("?" for _ in clean_ids)
                found = self._fetch_all(
                    f"SELECT id FROM report_projects WHERE id IN ({ph})", tuple(clean_ids))
                if len(found) != len(clean_ids):
                    raise LookupError("部分所选项目已不存在，请刷新后重试")
            self._execute(f"DELETE FROM {target.link_table} WHERE {target.link_key} = ?", (identifier,))
            for pid in clean_ids:
                self._execute(
                    f"INSERT INTO {target.link_table} (project_id, {target.link_key}) VALUES (?, ?) "
                    "ON CONFLICT DO NOTHING", (pid, identifier))
        return self.entity_projects(kind, identifier)

    def project_links_map(self, kind: str) -> dict[str, list[int]]:
        """批量返回某类型全部实体的 {entity_id: [project_id, ...]} 映射，供列表页筛选与展示徽标。"""
        target = _TARGETS[kind]
        rows = self._fetch_all(
            f"SELECT l.project_id, l.{target.link_key} AS target_id "
            f"FROM {target.link_table} l JOIN report_projects p ON p.id = l.project_id "
            f"ORDER BY p.name ASC, p.id ASC")
        mapping: dict[str, list[int]] = {}
        for r in rows:
            key = str(r["target_id"])
            mapping.setdefault(key, []).append(int(r["project_id"]))
        return mapping
