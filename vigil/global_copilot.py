"""全局 AI 个人 Copilot 引擎：只读实时查证工具 + 带审批确认的写操作提案与执行。

安全底线：
1. 对话轮次内**绝不直接写入业务库**：所有写操作（建待办、存笔记、存收件箱、记日报、
   标记待办完成）只能通过 propose_* 工具生成结构化提案卡片，必须由用户在前端显式勾选
   并点击「确认执行」后，经 POST /api/ai/copilot/execute 白名单校验后才真正落库；
2. 只读工具严格限定在本机非敏感状态（端口监听、站点监控与证书到期、今日/近期提交与
   待办统计、项目/笔记分组列表、本机知识库检索），绝不读取密码库、SSH 凭据或系统密钥；
3. 模型不支持 function calling（tools）时，首轮无缝自动回落普通流式对话，不中断体验；
4. 严格轮次/步数上限（最多 5 轮、10 次工具调用），支持随时停止。
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import re
import time
import uuid

from . import history_qa, inbox as inbox_mod, ports as ports_mod

log = logging.getLogger("vigil.global_copilot")

MAX_AGENT_ROUNDS = 20
MAX_TOOL_CALLS = 40

TOOL_LABELS = {
    "check_local_ports": "检查本机端口监听",
    "query_work_summary": "统计工作与提交进展",
    "check_site_monitors": "检查站点监控与证书",
    "list_todos": "查询待办清单",
    "search_local_knowledge": "深度检索本机知识库",
    "list_projects_and_groups": "读取项目与笔记分组",
    "query_countdowns": "查询倒数日与纪念日",
    "query_ssh_inspections": "查询最近 SSH 服务器巡检记录",
    "list_auto_tasks": "查询自动化任务列表",
    "propose_create_todos": "起草待办创建确认卡",
    "propose_create_note": "起草笔记保存确认卡",
    "propose_save_inbox": "起草收件箱保存确认卡",
    "propose_save_daily_entry": "起草日报记录确认卡",
    "propose_complete_todos": "起草待办完成确认卡",
    "propose_create_countdown": "起草倒数日创建确认卡",
    "propose_trigger_auto_task": "起草自动化任务触发确认卡",
}

COPILOT_TOOLS: list[dict] = [
    # ── 只读实时查证工具（自动安全执行） ──
    {
        "type": "function",
        "function": {
            "name": "check_local_ports",
            "description": "实时查看本机当前 TCP/UDP 监听端口、占用进程名与 PID。当用户问某个端口被谁占用、或查看本机监听服务时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "port": {"type": "integer", "description": "可选，按端口号精确筛选，例如 8080"},
                    "query": {"type": "string", "description": "可选，按进程名或地址模糊筛选，例如 python / node / nginx"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_work_summary",
            "description": "实时统计今天或最近 N 天的 Git 提交数、日报随手记、开发日志字数，以及当前待办总数、高优先级与逾期数量。",
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {"type": "integer", "description": "统计天数（1=今天，7=近一周，30=近一月），默认 1"},
                    "project": {"type": "string", "description": "可选，按项目名称筛选"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_site_monitors",
            "description": "实时查询站点监控列表、最新探测状态、近期故障告警，以及 SSL 证书/域名即将到期的站点。",
            "parameters": {
                "type": "object",
                "properties": {
                    "only_issues": {"type": "boolean", "description": "是否仅返回故障、降级或证书快到期的站点"},
                    "expiry_within_days": {"type": "integer", "description": "筛选多少天内到期的证书/域名，默认 30"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_todos",
            "description": "实时查询用户的待办事项（含 ID、标题、优先级、截止日期、标签与完成状态）。当用户要查看待办或想把某条待办标为已完成前先调用此工具拿到精确 ID。",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": ["pending", "done", "all"], "description": "默认 pending"},
                    "priority": {"type": "integer", "description": "可选：0 低 / 1 中 / 2 高"},
                    "keyword": {"type": "string", "description": "可选，关键词过滤"},
                    "project": {"type": "string", "description": "可选，按关联项目名过滤"},
                    "limit": {"type": "integer", "description": "最多返回条数，默认 20"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_local_knowledge",
            "description": "在本机 12 类知识库（笔记/开发日志/周期报告/收件箱/待办/Git/GitHub收藏/SSH运维/剪贴板/监控/屏幕记忆/本机文档）中执行二次精准检索。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索关键词或短语"},
                    "scopes": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "可选数据源列表，如 ['notes','ssh_ops','devlog']",
                    },
                    "days": {"type": "integer", "description": "可选，仅查近 N 天"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_projects_and_groups",
            "description": "读取用户已有的 Git 项目名和笔记分组名，用于在起草写操作前对齐准确的分组与项目归属。",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_countdowns",
            "description": "实时查询用户的倒数日与纪念日列表（标题、目标日期、剩余天数、备注与重复规则）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "可选，按标题或备注模糊筛选"},
                    "limit": {"type": "integer", "description": "最多返回条数，默认 20"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_ssh_inspections",
            "description": "实时查询最近 SSH 多机批量/定时巡检记录，包含异常告警数量、巡检预设与主机异常摘要。",
            "parameters": {
                "type": "object",
                "properties": {
                    "only_issues": {"type": "boolean", "description": "是否仅看存在警告/严重/错误的巡检记录"},
                    "limit": {"type": "integer", "description": "最多返回条数，默认 8"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_auto_tasks",
            "description": "实时查询自动化编排任务列表（ID、名称、触发方式、启用状态及最近运行状态）。触发自动化任务前应先调用此工具拿到精确 task_id。",
            "parameters": {
                "type": "object",
                "properties": {
                    "keyword": {"type": "string", "description": "可选，按名称或描述筛选"},
                },
            },
        },
    },
    # ── 带审批确认的写操作提案工具（仅生成确认卡，绝不直接落库） ──
    {
        "type": "function",
        "function": {
            "name": "propose_create_todos",
            "description": "起草一条或多条新建待办的确认卡片（不直接写库，等待用户勾选确认）。当用户要求「建待办 / 加到待办 / 把上面几点拆成任务」时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "items": {
                        "type": "array",
                        "description": "待创建的待办数组（1~15 条）",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string", "description": "待办标题（简洁清晰）"},
                                "notes": {"type": "string", "description": "可选备注说明"},
                                "priority": {"type": "integer", "description": "0 低 / 1 中 / 2 高，默认 1"},
                                "due_date": {"type": "string", "description": "可选截止日期，格式 YYYY-MM-DD"},
                                "tags": {"type": "string", "description": "可选逗号分隔标签"},
                                "project": {"type": "string", "description": "可选关联项目名称"},
                            },
                            "required": ["title"],
                        },
                    },
                },
                "required": ["items"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_create_note",
            "description": "起草新建笔记的确认卡片（不直接写库，等待用户确认）。当用户要求「存成笔记 / 整理保存到某分组」时调用。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "笔记标题"},
                    "body": {"type": "string", "description": "完整 Markdown 正文"},
                    "folder": {"type": "string", "description": "可选分组名（如 工作问题记录）"},
                    "tags": {"type": "string", "description": "可选逗号分隔标签"},
                    "project": {"type": "string", "description": "可选关联项目名"},
                },
                "required": ["title", "body"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_save_inbox",
            "description": "起草存入统一收件箱的确认卡片（等待用户确认）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "摘要标题"},
                    "text": {"type": "string", "description": "要收进收件箱的完整内容"},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_save_daily_entry",
            "description": "起草写入今日（或指定日期）日报随手记的确认卡片（等待用户确认）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {"type": "string", "description": "日报记录内容"},
                    "title": {"type": "string", "description": "可选简短标题"},
                    "day": {"type": "string", "description": "可选日期 YYYY-MM-DD，默认今天"},
                    "project": {"type": "string", "description": "可选关联项目名"},
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_complete_todos",
            "description": "起草将指定待办标记为已完成的确认卡片（等待用户确认）。调用前应先用 list_todos 查出真实 todo_id。",
            "parameters": {
                "type": "object",
                "properties": {
                    "todo_ids": {
                        "type": "array",
                        "items": {"type": "integer"},
                        "description": "要标为已完成的待办 ID 列表",
                    },
                },
                "required": ["todo_ids"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_create_countdown",
            "description": "起草新建倒数日/纪念日的确认卡片（不直接写库，等待用户确认）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "倒数日标题，例如「v2.7 正式发版」「发工资」"},
                    "day": {"type": "string", "description": "目标日期，格式 YYYY-MM-DD"},
                    "kind": {"type": "string", "enum": ["countdown", "anniversary"], "description": "countdown=倒数日，anniversary=纪念日，默认 countdown"},
                    "repeat": {"type": "string", "enum": ["none", "yearly", "monthly"], "description": "重复周期，默认 none"},
                    "note": {"type": "string", "description": "可选备注"},
                },
                "required": ["title", "day"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_trigger_auto_task",
            "description": "起草手动立即触发某条自动化任务的确认卡片（等待用户确认后才真正执行）。调用前应先用 list_auto_tasks 拿到精确 task_id。",
            "parameters": {
                "type": "object",
                "properties": {
                    "task_id": {"type": "integer", "description": "自动化任务 ID"},
                    "reason": {"type": "string", "description": "可选，说明为何触发该任务"},
                },
                "required": ["task_id"],
            },
        },
    },
]


def _parse_due_date_ms(due_date: str | None) -> tuple[str, int | None]:
    """把 YYYY-MM-DD 解析为当天 23:59:00 本地毫秒时间戳。"""
    s = str(due_date or "").strip()
    if not s:
        return "", None
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})$", s)
    if not m:
        return "", None
    try:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        dt = _dt.datetime(y, mo, d, 23, 59, 0)
        return f"{y:04d}-{mo:02d}-{d:02d}", int(dt.timestamp() * 1000)
    except ValueError:
        return "", None


def _resolve_project_id(storage, name: str) -> tuple[int, str]:
    clean = str(name or "").strip()
    if not clean:
        return 0, ""
    low = clean.lower()
    with storage._lock:
        rows = storage._db.execute("SELECT id, name FROM report_projects ORDER BY id ASC").fetchall()
    for r in rows:
        if str(r["name"] or "").lower() == low:
            return int(r["id"]), str(r["name"])
    for r in rows:
        if low in str(r["name"] or "").lower():
            return int(r["id"]), str(r["name"])
    return 0, clean


# ── 只读查证工具实现 ────────────────────────────────────────────────

def _tool_check_local_ports(args: dict) -> dict:
    port = args.get("port")
    query = str(args.get("query") or "").strip().lower()
    try:
        snap = ports_mod.port_snapshot(force=True)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"端口采集失败：{exc}"}

    rows = snap.get("ports") or []
    matched = []
    for r in rows:
        if port is not None:
            try:
                if int(r.get("port") or 0) != int(port):
                    continue
            except (TypeError, ValueError):
                pass
        if query:
            hay = f"{r.get('name', '')} {r.get('process', '')} {r.get('addr', '')} {r.get('port', '')}".lower()
            if query not in hay:
                continue
        matched.append({
            "proto": r.get("proto"),
            "port": r.get("port"),
            "addr": r.get("addr"),
            "pid": r.get("pid"),
            "process": r.get("name") or r.get("process") or "",
        })
    return {
        "ok": True,
        "total_listening": len(rows),
        "matched_count": len(matched),
        "items": matched[:30],
    }


def _tool_query_work_summary(storage, args: dict) -> dict:
    days = max(1, min(90, int(args.get("days") or 1)))
    proj_name = str(args.get("project") or "").strip()
    proj_id, resolved_proj = _resolve_project_id(storage, proj_name) if proj_name else (0, "")

    today = _dt.date.today()
    since_day = (today - _dt.timedelta(days=days - 1)).isoformat()
    now_ms = int(time.time() * 1000)
    today_end_ms = int(_dt.datetime(today.year, today.month, today.day, 23, 59, 59).timestamp() * 1000)

    with storage._lock:
        db = storage._db
        if proj_id:
            entries = db.execute(
                "SELECT e.day, e.source, e.title, e.content, p.name AS project_name "
                "FROM report_entries e LEFT JOIN report_projects p ON p.id = e.project_id "
                "WHERE e.day >= ? AND e.project_id = ? ORDER BY e.day DESC, e.id DESC LIMIT 60",
                (since_day, proj_id),
            ).fetchall()
        else:
            entries = db.execute(
                "SELECT e.day, e.source, e.title, e.content, p.name AS project_name "
                "FROM report_entries e LEFT JOIN report_projects p ON p.id = e.project_id "
                "WHERE e.day >= ? ORDER BY e.day DESC, e.id DESC LIMIT 60",
                (since_day,),
            ).fetchall()

        git_commits = [e for e in entries if e["source"] == "git"]
        manual_entries = [e for e in entries if e["source"] != "git"]

        devlogs = db.execute(
            "SELECT day, title, word_count, content FROM devlogs WHERE day >= ? ORDER BY day DESC LIMIT 15",
            (since_day,),
        ).fetchall()

        pending_todos = db.execute(
            "SELECT id, title, priority, due_at, tags FROM todos WHERE done = 0 "
            "ORDER BY priority DESC, (due_at IS NULL) ASC, due_at ASC LIMIT 50"
        ).fetchall()
        since_ms = int((time.time() - days * 86400) * 1000)
        done_rows = db.execute(
            "SELECT id, title, completed_at FROM todos WHERE done = 1 AND completed_at >= ? "
            "ORDER BY completed_at DESC LIMIT 20",
            (since_ms,),
        ).fetchall()
        done_recent = len(done_rows)

    high_todos = [t for t in pending_todos if int(t["priority"] or 1) == 2]
    overdue_todos = [t for t in pending_todos if t["due_at"] and int(t["due_at"]) < now_ms]
    due_today = [t for t in pending_todos if t["due_at"] and now_ms <= int(t["due_at"]) <= today_end_ms]

    return {
        "ok": True,
        "range": f"{since_day} 至 {today.isoformat()}（共 {days} 天）",
        "project_filter": resolved_proj or "",
        "git_commits_count": len(git_commits),
        "manual_entries_count": len(manual_entries),
        "recent_commits": [
            {
                "day": e["day"],
                "project": e["project_name"] or e["title"] or "",
                "content": str(e["content"] or "").strip()[:300],
            }
            for e in git_commits[:25]
        ],
        "manual_entries": [
            {
                "day": e["day"],
                "project": e["project_name"] or "",
                "title": str(e["title"] or "").strip()[:100],
                "content": str(e["content"] or "").strip()[:300],
            }
            for e in manual_entries[:20]
        ],
        "devlogs": [
            {
                "day": d["day"],
                "title": d["title"] or f"{d['day']} 开发日志",
                "word_count": d["word_count"],
                "excerpt": str(d["content"] or "").strip()[:600],
            }
            for d in devlogs[:7]
        ],
        "todos": {
            "pending_total": len(pending_todos),
            "high_priority_count": len(high_todos),
            "overdue_count": len(overdue_todos),
            "due_today_count": len(due_today),
            "completed_in_range": int(done_recent or 0),
            "completed_items": [
                {"id": t["id"], "title": str(t["title"] or "")[:120]}
                for t in done_rows[:15]
            ],
            "high_priority_items": [
                {
                    "id": t["id"],
                    "title": t["title"],
                    "due": history_qa._fmt_date_ms(t["due_at"]),
                }
                for t in high_todos[:8]
            ],
        },
    }


def _tool_check_site_monitors(storage, args: dict) -> dict:
    only_issues = bool(args.get("only_issues"))
    expiry_days = max(1, min(365, int(args.get("expiry_within_days") or 30)))
    now_ms = int(time.time() * 1000)

    monitors = storage.list_monitors() or []
    exp_map = storage.expiry_map(now_ms) or {}
    status_names = {0: "故障(DOWN)", 1: "正常(UP)", 2: "降级(DEGRADED)"}

    items = []
    with storage._lock:
        db = storage._db
        for m in monitors:
            mid = int(m["id"])
            hb = db.execute(
                "SELECT status, latency, msg, time FROM heartbeats "
                "WHERE monitor_id = ? ORDER BY time DESC LIMIT 1", (mid,),
            ).fetchone()
            open_inc = db.execute(
                "SELECT start_time, message FROM incidents "
                "WHERE monitor_id = ? AND end_time IS NULL ORDER BY start_time DESC LIMIT 1",
                (mid,),
            ).fetchone()
            exp = exp_map.get(mid) or {}
            days_left = round(float(exp["days"]), 1) if "days" in exp else None
            st_code = int(hb["status"]) if hb else -1
            has_issue = (
                st_code in (0, 2)
                or open_inc is not None
                or (days_left is not None and days_left <= expiry_days)
            )
            if only_issues and not has_issue:
                continue
            items.append({
                "id": mid,
                "name": m.get("name") or m.get("target"),
                "type": m.get("type"),
                "target": m.get("target"),
                "active": bool(m.get("active")),
                "status": status_names.get(st_code, "未探测"),
                "latency_ms": round(float(hb["latency"]), 1) if hb and hb["latency"] else 0,
                "last_msg": str(hb["msg"] or "")[:120] if hb else "",
                "open_incident": str(open_inc["message"] or "故障持续中") if open_inc else "",
                "expiry_days_left": days_left,
                "expiry_date": history_qa._fmt_date_ms(exp.get("expire_at")) if exp.get("expire_at") else "",
                "has_issue": has_issue,
            })

    items.sort(key=lambda x: (
        not x["has_issue"],
        x["expiry_days_left"] if x["expiry_days_left"] is not None else 9999,
    ))
    return {
        "ok": True,
        "total_monitors": len(monitors),
        "expiry_threshold_days": expiry_days,
        "items": items[:30],
    }


def _tool_list_todos(storage, args: dict) -> dict:
    status = str(args.get("status") or "pending").lower()
    priority = args.get("priority")
    keyword = str(args.get("keyword") or "").strip().lower()
    proj_name = str(args.get("project") or "").strip()
    limit = max(1, min(40, int(args.get("limit") or 20)))

    proj_id, _ = _resolve_project_id(storage, proj_name) if proj_name else (0, "")
    proj_todo_ids = None
    with storage._lock:
        db = storage._db
        if proj_id:
            proj_todo_ids = {
                int(r[0]) for r in db.execute(
                    "SELECT todo_id FROM project_todo_links WHERE project_id = ?", (proj_id,)
                ).fetchall()
            }
        sql = "SELECT id, title, notes, done, priority, tags, due_at FROM todos WHERE 1=1"
        params: list = []
        if status == "pending":
            sql += " AND done = 0"
        elif status == "done":
            sql += " AND done = 1"
        if priority in (0, 1, 2):
            sql += " AND priority = ?"
            params.append(int(priority))
        sql += " ORDER BY done ASC, priority DESC, (due_at IS NULL) ASC, due_at ASC, updated_at DESC LIMIT 120"
        rows = db.execute(sql, params).fetchall()

    out = []
    for r in rows:
        tid = int(r["id"])
        if proj_todo_ids is not None and tid not in proj_todo_ids:
            continue
        if keyword:
            hay = f"{r['title']} {r['notes']} {r['tags']}".lower()
            if keyword not in hay:
                continue
        out.append({
            "id": tid,
            "title": r["title"],
            "done": bool(r["done"]),
            "priority": int(r["priority"] or 1),
            "priority_label": history_qa.PRIORITY_LABELS.get(int(r["priority"] or 1), "中优先"),
            "due_date": history_qa._fmt_date_ms(r["due_at"]),
            "tags": r["tags"] or "",
            "notes": str(r["notes"] or "")[:120],
        })
        if len(out) >= limit:
            break
    return {"ok": True, "count": len(out), "items": out}


def _tool_list_projects_and_groups(storage) -> dict:
    with storage._lock:
        db = storage._db
        projects = [
            {"id": int(r["id"]), "name": str(r["name"] or ""), "category": str(r["category"] or "work")}
            for r in db.execute("SELECT id, name, category FROM report_projects WHERE active = 1 ORDER BY id ASC").fetchall()
        ]
        folders = set()
        for r in db.execute("SELECT name FROM note_groups").fetchall():
            if r[0]:
                folders.add(str(r[0]))
        for r in db.execute("SELECT DISTINCT folder FROM notes WHERE deleted_at IS NULL AND folder != ''").fetchall():
            if r[0]:
                folders.add(str(r[0]))
    return {
        "ok": True,
        "today": _dt.date.today().isoformat(),
        "weekday": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][_dt.date.today().weekday()],
        "projects": projects[:30],
        "note_folders": sorted(folders)[:40],
    }


def _tool_search_local_knowledge(storage, args: dict, extra_citations: list[dict], filters=None) -> dict:
    q = str(args.get("query") or "").strip()
    if not q:
        return {"ok": False, "error": "缺少检索关键词"}
    filters = filters or {}
    if not filters.get("enabled", True):
        return {"ok": False, "error": "本轮未启用历史检索"}
    allowed = filters.get("scopes") or history_qa.CORE_SCOPES
    requested = args.get("scopes")
    scopes = [s for s in allowed if s in history_qa.VALID_SCOPES
              and (not isinstance(requested, list) or not requested or s in requested)]
    if not scopes:
        return {"ok": False, "error": "所选范围没有可检索的来源"}
    limits = [n for n in (int(args.get("days") or 0), int(filters.get("days") or 0)) if n > 0]
    res = history_qa.retrieve_history(storage, q, scopes=scopes, days=min(limits, default=0),
                                      project_id=int(filters.get("project_id") or 0),
                                      limit=6, budget_chars=5500)

    # 多条日志可能共用一个页面。按实际片段去重，工具只返回全局编号，不夹带局部编号。
    def identity(c):
        return tuple(c.get(k) or "" for k in ("source", "href", "file_path", "title", "date", "snippet"))

    refs = {identity(c): c["index"] for c in extra_citations}
    next_idx = max(refs.values(), default=0) + 1
    items = []
    for c in res.get("citations") or []:
        key = identity(c)
        idx = refs.get(key, next_idx)
        hit = {"ref": f"[{idx}]", "source": c["source_label"], "title": c["title"],
               "date": c["date"], "snippet": c["snippet"]}
        # 工具消息最长 8000 字符，不能登记未传给模型的片段。
        if len(json.dumps(items + [hit], ensure_ascii=False)) > 7800:
            continue
        items.append(hit)
        if key not in refs:
            extra_citations.append({**c, "index": idx})
            refs[key] = idx
            next_idx += 1
    return {"ok": True, "matched": len(items), "items": items}


# ── 带审批确认的写操作提案工具（只生成提案，绝不写库） ──────────────────

def _make_action_id() -> str:
    return "act-" + uuid.uuid4().hex[:10]


def _propose_create_todos(storage, args: dict, proposals_out: list[dict]) -> dict:
    raw_items = args.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        return {"ok": False, "error": "items 必须是非空数组"}
    added = []
    for raw in raw_items[:15]:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()[:200]
        if not title:
            continue
        try:
            prio = int(raw.get("priority", 1))
        except (TypeError, ValueError):
            prio = 1
        prio = prio if prio in (0, 1, 2) else 1
        due_str, _ = _parse_due_date_ms(raw.get("due_date"))
        proj_id, proj_name = _resolve_project_id(storage, raw.get("project") or "")
        act = {
            "id": _make_action_id(),
            "kind": "create_todo",
            "label": "新建待办",
            "title": title,
            "notes": str(raw.get("notes") or "").strip()[:1500],
            "priority": prio,
            "due_date": due_str,
            "tags": str(raw.get("tags") or "").strip()[:120],
            "project_id": proj_id,
            "project_name": proj_name if proj_id else "",
        }
        proposals_out.append(act)
        added.append(act["title"])
    if not added:
        return {"ok": False, "error": "没有有效的待办标题"}
    return {
        "ok": True,
        "queued_for_approval": True,
        "count": len(added),
        "summary": f"已生成 {len(added)} 条「新建待办」确认卡片，请提示用户在下方卡片勾选并点击「确认执行」。",
    }


def _propose_create_note(storage, args: dict, proposals_out: list[dict]) -> dict:
    title = str(args.get("title") or "").strip()[:120]
    body = str(args.get("body") or "").strip()[:24000]
    if not title or not body:
        return {"ok": False, "error": "笔记标题和正文均不能为空"}
    folder = str(args.get("folder") or "").strip()[:60]
    tags = str(args.get("tags") or "").strip()[:120]
    proj_id, proj_name = _resolve_project_id(storage, args.get("project") or "")
    act = {
        "id": _make_action_id(),
        "kind": "create_note",
        "label": "新建笔记",
        "title": title,
        "body": body,
        "folder": folder,
        "tags": tags,
        "project_id": proj_id,
        "project_name": proj_name if proj_id else "",
    }
    proposals_out.append(act)
    return {
        "ok": True,
        "queued_for_approval": True,
        "summary": f"已生成「新建笔记：《{title}》」确认卡片（分组：{folder or '未分组'}），请提示用户在下方卡片确认保存。",
    }


def _propose_save_inbox(args: dict, proposals_out: list[dict]) -> dict:
    title = str(args.get("title") or "").strip()[:120]
    text = str(args.get("text") or "").strip()[:12000]
    if not text:
        return {"ok": False, "error": "收件内容不能为空"}
    act = {
        "id": _make_action_id(),
        "kind": "save_inbox",
        "label": "存入收件箱",
        "title": title or text.splitlines()[0][:50],
        "text": f"{title}\n\n{text}" if title and not text.startswith(title) else text,
    }
    proposals_out.append(act)
    return {
        "ok": True,
        "queued_for_approval": True,
        "summary": f"已生成「存入收件箱：《{act['title']}》」确认卡片，等待用户确认。",
    }


def _propose_save_daily_entry(storage, args: dict, proposals_out: list[dict]) -> dict:
    content = str(args.get("content") or "").strip()[:4000]
    if not content:
        return {"ok": False, "error": "日报内容不能为空"}
    title = str(args.get("title") or "").strip()[:120]
    day = str(args.get("day") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
        day = _dt.date.today().isoformat()
    proj_id, proj_name = _resolve_project_id(storage, args.get("project") or "")
    act = {
        "id": _make_action_id(),
        "kind": "save_daily_entry",
        "label": "记入日报",
        "title": title or content.splitlines()[0][:50],
        "content": content,
        "day": day,
        "project_id": proj_id,
        "project_name": proj_name if proj_id else "",
    }
    proposals_out.append(act)
    return {
        "ok": True,
        "queued_for_approval": True,
        "summary": f"已生成「记入 {day} 日报」确认卡片，等待用户确认。",
    }


def _propose_complete_todos(storage, args: dict, proposals_out: list[dict]) -> dict:
    ids = args.get("todo_ids")
    if not isinstance(ids, list) or not ids:
        return {"ok": False, "error": "todo_ids 不能为空"}
    found = []
    for raw_id in ids[:15]:
        try:
            tid = int(raw_id)
        except (TypeError, ValueError):
            continue
        todo = storage.get_todo(tid)
        if not todo or todo.get("done"):
            continue
        act = {
            "id": _make_action_id(),
            "kind": "complete_todo",
            "label": "完成待办",
            "todo_id": tid,
            "title": str(todo.get("title") or f"待办 #{tid}"),
        }
        proposals_out.append(act)
        found.append(act["title"])
    if not found:
        return {"ok": False, "error": "未找到对应的未完成待办，请先调用 list_todos 确认 ID"}
    return {
        "ok": True,
        "queued_for_approval": True,
        "count": len(found),
        "summary": f"已生成 {len(found)} 条「标记待办完成」确认卡片，等待用户确认。",
    }


def _tool_query_countdowns(storage, args: dict) -> dict:
    kw = str(args.get("keyword") or "").strip().lower()
    lim = max(1, min(40, int(args.get("limit") or 20)))
    rows = storage.list_countdowns() if hasattr(storage, "list_countdowns") else []
    today = _dt.date.today()
    items = []
    for r in rows:
        title = str(r.get("title") or "")
        note = str(r.get("note") or "")
        if kw and kw not in f"{title} {note}".lower():
            continue
        day_str = str(r.get("day") or "")
        days_left = None
        try:
            dt = _dt.date.fromisoformat(day_str[:10])
            days_left = (dt - today).days
        except ValueError:
            pass
        items.append({
            "uid": r.get("uid"),
            "title": title,
            "day": day_str,
            "days_left": days_left,
            "kind": r.get("kind") or "countdown",
            "repeat": r.get("repeat") or "none",
            "note": note[:120],
        })
        if len(items) >= lim:
            break
    return {"ok": True, "count": len(items), "items": items}


def _tool_query_ssh_inspections(storage, args: dict) -> dict:
    only_issues = bool(args.get("only_issues"))
    lim = max(1, min(20, int(args.get("limit") or 8)))
    runs = storage.list_ssh_inspect_runs(limit=20) if hasattr(storage, "list_ssh_inspect_runs") else []
    items = []
    for r in runs:
        warn = int(r.get("warn_count") or 0)
        crit = int(r.get("crit_count") or 0)
        err = int(r.get("err_count") or 0)
        has_issue = (warn + crit + err) > 0
        if only_issues and not has_issue:
            continue
        ts_ms = int(r.get("created_at") or 0)
        when = _dt.datetime.fromtimestamp(ts_ms / 1000).strftime("%Y-%m-%d %H:%M") if ts_ms else ""
        items.append({
            "id": r.get("id"),
            "time": when,
            "source": r.get("source") or "",
            "preset": r.get("preset_label") or r.get("preset") or "",
            "total": int(r.get("total") or 0),
            "ok": int(r.get("ok_count") or 0),
            "warn": warn,
            "crit": crit,
            "err": err,
            "summary": str(r.get("summary") or "")[:300],
        })
        if len(items) >= lim:
            break
    return {"ok": True, "count": len(items), "items": items}


def _tool_list_auto_tasks(storage, args: dict) -> dict:
    kw = str(args.get("keyword") or "").strip().lower()
    tasks = storage.list_auto_tasks() if hasattr(storage, "list_auto_tasks") else []
    items = []
    for t in tasks:
        name = str(t.get("name") or "")
        desc = str(t.get("goal") or t.get("description") or "")
        if kw and kw not in f"{name} {desc}".lower():
            continue
        runs = storage.list_auto_runs(t.get("id"), 1) if hasattr(storage, "list_auto_runs") else []
        last_status = runs[0].get("status") if runs else "never"
        sched = t.get("schedule") if isinstance(t.get("schedule"), dict) else {}
        sched_label = str(
            sched.get("expr") or sched.get("time") or sched.get("event")
            or sched.get("kind") or ""
        )
        items.append({
            "id": t.get("id"),
            "name": name,
            "enabled": bool(t.get("enabled")),
            "trigger_type": str(sched.get("kind") or "schedule"),
            "schedule": sched_label,
            "last_status": last_status,
            "description": desc[:140],
        })
    return {"ok": True, "count": len(items), "items": items[:30]}


def _propose_create_countdown(args: dict, proposals_out: list[dict]) -> dict:
    title = str(args.get("title") or "").strip()[:120]
    day = str(args.get("day") or "").strip()[:10]
    if not title:
        return {"ok": False, "error": "倒数日标题不能为空"}
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
        return {"ok": False, "error": "请提供 YYYY-MM-DD 格式的目标日期"}
    kind = str(args.get("kind") or "countdown").strip()
    if kind not in ("countdown", "anniversary"):
        kind = "countdown"
    repeat = str(args.get("repeat") or "none").strip()
    if repeat not in ("none", "yearly", "monthly"):
        repeat = "none"
    note = str(args.get("note") or "").strip()[:400]
    act = {
        "id": _make_action_id(),
        "kind": "create_countdown",
        "label": "新建倒数日",
        "title": title,
        "day": day,
        "cd_kind": kind,
        "repeat": repeat,
        "note": note,
    }
    proposals_out.append(act)
    return {
        "ok": True,
        "queued_for_approval": True,
        "summary": f"已生成新建倒数日「{title}」（{day}）确认卡片，等待用户确认。",
    }


def _propose_trigger_auto_task(storage, args: dict, proposals_out: list[dict]) -> dict:
    try:
        tid = int(args.get("task_id") or 0)
    except (TypeError, ValueError):
        tid = 0
    task = storage.get_auto_task(tid) if tid and hasattr(storage, "get_auto_task") else None
    if not task:
        return {"ok": False, "error": f"自动化任务 #{tid} 不存在，请先调用 list_auto_tasks 确认 task_id"}
    act = {
        "id": _make_action_id(),
        "kind": "trigger_auto_task",
        "label": "运行自动化",
        "task_id": tid,
        "title": str(task.get("name") or f"自动化任务 #{tid}"),
        "reason": str(args.get("reason") or "").strip()[:200],
    }
    proposals_out.append(act)
    return {
        "ok": True,
        "queued_for_approval": True,
        "summary": f"已生成触发自动化任务「{act['title']}」确认卡片，等待用户确认。",
    }


def execute_tool_call(storage, name: str, raw_args: str | dict,
                      proposals_out: list[dict],
                      extra_citations: list[dict], *, history_filter=None) -> dict:
    """分派执行单个工具调用（只读工具真查，写提案工具仅入待审批列表）。"""
    if isinstance(raw_args, str):
        try:
            args = json.loads(raw_args) if raw_args.strip() else {}
        except ValueError:
            args = {}
    elif isinstance(raw_args, dict):
        args = raw_args
    else:
        args = {}
    if not isinstance(args, dict):
        args = {}

    if name == "check_local_ports":
        return _tool_check_local_ports(args)
    if name == "query_work_summary":
        return _tool_query_work_summary(storage, args)
    if name == "check_site_monitors":
        return _tool_check_site_monitors(storage, args)
    if name == "list_todos":
        return _tool_list_todos(storage, args)
    if name == "list_projects_and_groups":
        return _tool_list_projects_and_groups(storage)
    if name == "query_countdowns":
        return _tool_query_countdowns(storage, args)
    if name == "query_ssh_inspections":
        return _tool_query_ssh_inspections(storage, args)
    if name == "list_auto_tasks":
        return _tool_list_auto_tasks(storage, args)
    if name == "search_local_knowledge":
        return _tool_search_local_knowledge(storage, args, extra_citations, history_filter)
    if name == "propose_create_todos":
        return _propose_create_todos(storage, args, proposals_out)
    if name == "propose_create_note":
        return _propose_create_note(storage, args, proposals_out)
    if name == "propose_save_inbox":
        return _propose_save_inbox(args, proposals_out)
    if name == "propose_save_daily_entry":
        return _propose_save_daily_entry(storage, args, proposals_out)
    if name == "propose_complete_todos":
        return _propose_complete_todos(storage, args, proposals_out)
    if name == "propose_create_countdown":
        return _propose_create_countdown(args, proposals_out)
    if name == "propose_trigger_auto_task":
        return _propose_trigger_auto_task(storage, args, proposals_out)
    return {"ok": False, "error": f"未知工具：{name}"}


# ── 用户确认后真正执行写操作（严格白名单） ───────────────────────────

def execute_approved_actions(storage, actions: list[dict], *, scheduler=None) -> dict:
    """执行用户在前端确认卡片上勾选批准的操作，逐条返回结果与直达链接。"""
    if not isinstance(actions, list) or not actions:
        raise ValueError("没有可执行的已确认操作")

    results: list[dict] = []
    ok_count = 0

    for raw in actions[:20]:
        if not isinstance(raw, dict):
            continue
        aid = str(raw.get("id") or _make_action_id())
        kind = str(raw.get("kind") or "").strip()

        try:
            if kind == "create_todo":
                title = str(raw.get("title") or "").strip()[:200]
                if not title:
                    raise ValueError("待办标题不能为空")
                prio = int(raw.get("priority", 1))
                prio = prio if prio in (0, 1, 2) else 1
                due_str, due_at = _parse_due_date_ms(raw.get("due_date"))
                tid = storage.add_todo(
                    title=title,
                    notes=str(raw.get("notes") or "")[:2000],
                    priority=prio,
                    tags=str(raw.get("tags") or "")[:200],
                    due_at=due_at,
                    source="copilot",
                )
                proj_id = int(raw.get("project_id") or 0)
                if proj_id > 0:
                    with storage._lock:
                        storage._db.execute(
                            "INSERT OR IGNORE INTO project_todo_links (project_id, todo_id) VALUES (?, ?)",
                            (proj_id, tid),
                        )
                        storage._db.commit()
                ok_count += 1
                results.append({
                    "id": aid, "ok": True, "kind": kind,
                    "title": title, "href": f"#/todo?focus={tid}",
                    "detail": f"已创建待办" + (f"（截止 {due_str}）" if due_str else ""),
                })

            elif kind == "create_note":
                title = str(raw.get("title") or "").strip()[:120]
                body = str(raw.get("body") or "").strip()[:30000]
                if not title or not body:
                    raise ValueError("笔记标题与正文不能为空")
                folder = str(raw.get("folder") or "").strip()[:60]
                if folder:
                    with storage._lock:
                        storage._db.execute(
                            "INSERT OR IGNORE INTO note_groups (name, created_at) VALUES (?, ?)",
                            (folder, int(time.time() * 1000)),
                        )
                        storage._db.commit()
                note = storage.add_note(
                    title=title,
                    body=body,
                    tags=str(raw.get("tags") or "")[:200],
                    folder=folder,
                )
                uid = note["uid"]
                proj_id = int(raw.get("project_id") or 0)
                if proj_id > 0:
                    with storage._lock:
                        storage._db.execute(
                            "INSERT OR IGNORE INTO project_note_links (project_id, note_uid) VALUES (?, ?)",
                            (proj_id, uid),
                        )
                        storage._db.commit()
                ok_count += 1
                results.append({
                    "id": aid, "ok": True, "kind": kind,
                    "title": title, "href": f"#/notes/{uid}",
                    "detail": f"已保存至「{folder or '未分组'}」",
                })

            elif kind == "save_inbox":
                text = str(raw.get("text") or "").strip()
                if not text:
                    raise ValueError("收件内容不能为空")
                item = inbox_mod.capture_text(storage, text)
                if scheduler is not None and hasattr(scheduler, "fire_event"):
                    scheduler.fire_event("inbox.created", {
                        "id": item.get("id"),
                        "source": "quick",
                        "title": item.get("title") or "",
                        "body": str(item.get("body") or "")[:400],
                    })
                ok_count += 1
                results.append({
                    "id": aid, "ok": True, "kind": kind,
                    "title": item.get("title") or "收件记录",
                    "href": f"#/inbox/{item.get('id')}",
                    "detail": "已存入统一收件箱",
                })

            elif kind == "save_daily_entry":
                content = str(raw.get("content") or "").strip()[:4000]
                if not content:
                    raise ValueError("日报内容不能为空")
                title = str(raw.get("title") or "").strip()[:120]
                day = str(raw.get("day") or "").strip()
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
                    day = _dt.date.today().isoformat()
                proj_id = int(raw.get("project_id") or 0) or None
                # 日报条目的入口是 add_report_entry；以前写成不存在的 add_entry，
                # 确认卡点了「同意」之后每一步都 AttributeError。
                eid = storage.add_report_entry(
                    day=day, content=content, title=title,
                    source="manual", project_id=proj_id,
                )
                ok_count += 1
                results.append({
                    "id": aid, "ok": True, "kind": kind,
                    "title": title or content.splitlines()[0][:50],
                    "href": f"#/records?tab=daily&day={day}&focus=entry-{eid}",
                    "detail": f"已记入 {day} 日报",
                })

            elif kind == "complete_todo":
                tid = int(raw.get("todo_id") or 0)
                todo = storage.get_todo(tid)
                if not todo:
                    raise ValueError(f"待办 #{tid} 不存在")
                if not todo.get("done"):
                    storage.toggle_todo(tid)
                ok_count += 1
                results.append({
                    "id": aid, "ok": True, "kind": kind,
                    "title": str(todo.get("title") or f"待办 #{tid}"),
                    "href": f"#/todo?focus={tid}",
                    "detail": "已标记为完成",
                })

            elif kind == "create_countdown":
                title = str(raw.get("title") or "").strip()[:120]
                day = str(raw.get("day") or "").strip()[:10]
                if not title or not re.match(r"^\d{4}-\d{2}-\d{2}$", day):
                    raise ValueError("倒数日需要标题与 YYYY-MM-DD 日期")
                cd_kind = str(raw.get("cd_kind") or "countdown")
                repeat = str(raw.get("repeat") or "none")
                note = str(raw.get("note") or "").strip()[:400]
                created = storage.add_countdown(
                    title=title, day=day, kind=cd_kind, note=note, repeat=repeat,
                )
                ok_count += 1
                results.append({
                    "id": aid, "ok": True, "kind": kind,
                    "title": title, "href": "#/countdown",
                    "detail": f"目标日 {created.get('day') or day}",
                })

            elif kind == "trigger_auto_task":
                tid = int(raw.get("task_id") or 0)
                task = storage.get_auto_task(tid) if tid else None
                if not task:
                    raise ValueError(f"自动化任务 #{tid} 不存在")
                if any(r["status"] == "running" for r in storage.list_auto_runs(tid, 5)):
                    raise ValueError("该自动化任务正在执行中，请稍候")
                if scheduler is None or not hasattr(scheduler, "submit_auto_run"):
                    raise ValueError("当前后台调度器未就绪，请在自动化页面手动触发")
                run_id = storage.start_auto_run(tid, "manual")
                scheduler.submit_auto_run(tid, run_id, "manual")
                ok_count += 1
                results.append({
                    "id": aid, "ok": True, "kind": kind,
                    "title": str(task.get("name") or f"任务 #{tid}"),
                    "href": f"#/auto?task={tid}",
                    "detail": f"已提交后台运行（#{run_id}）",
                })

            else:
                raise ValueError(f"不支持的操作类型：{kind}")

        except Exception as exc:  # noqa: BLE001
            log.warning("Copilot 动作执行失败 kind=%s: %s", kind, exc)
            results.append({
                "id": aid, "ok": False, "kind": kind,
                "title": str(raw.get("title") or kind),
                "error": str(exc),
            })

    return {
        "ok": ok_count > 0 or not results,
        "executed": ok_count,
        "total": len(results),
        "results": results,
    }


def _looks_like_tools_unsupported(err: str) -> bool:
    low = str(err or "").lower()
    return any(k in low for k in (
        "tool", "function", "unsupported", "not support", "invalid_request_error", "400", "422",
    ))


def inject_copilot_system_guide(messages: list[dict]) -> list[dict]:
    """在 system prompt 末尾追加 Copilot 工具使用与安全审批规范。"""
    today = _dt.date.today()
    wk = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"][today.weekday()]
    guide = (
        f"\n\n【本机实时工具与行动审批规范（今天是 {today.isoformat()} {wk}）】\n"
        "1. 当用户询问本机实时状态（如端口占用、今日/近期提交数、待办清单、站点监控/证书到期、倒数日、SSH 最近巡检结果、自动化任务列表）时，"
        "主动调用对应的只读查证工具拿到真实数据后再回答，不要靠猜测。\n"
        "2. 当用户明确要求执行写入或触发操作（建待办、批量拆任务、存笔记到指定分组、存收件箱、记日报、把某待办标为完成、新建倒数日、手动运行某自动化任务）时，"
        "务必调用对应的 propose_* 工具生成确认卡片，并用简短清晰的话告诉用户「已在下方生成待确认卡片，勾选确认后即写入/执行」；"
        "若涉及具体分组或项目且不确定准确名称，可先调 list_projects_and_groups 查核；若要完成待办先调 list_todos；若要触发自动化先调 list_auto_tasks 拿到精确 task_id。\n"
        "3. 对于普通知识问答或无需工具的闲聊，直接流式作答即可，不要多余调用工具。"
    )
    out = [dict(m) for m in messages]
    if out and out[0].get("role") == "system":
        out[0]["content"] = str(out[0].get("content") or "") + guide
    else:
        out.insert(0, {"role": "system", "content": guide.strip()})
    return out


def _notify_job_locked(job: dict) -> None:
    """调用方须已持有 job['lock']：唤醒正在等待 SSE 增量帧的流式订阅线程。"""
    cond = job.get("cond")
    if cond is not None:
        cond.notify_all()


def _set_job_text(job: dict, txt: str) -> None:
    with job["lock"]:
        job["text"] = txt
        job["touch"] = time.time()
        _notify_job_locked(job)


def _set_job_reasoning(job: dict, reasoning_acc: list[str], txt: str) -> None:
    merged = "\n".join(x for x in (*reasoning_acc, txt) if x)
    with job["lock"]:
        job["reasoning"] = merged
        job["touch"] = time.time()
        _notify_job_locked(job)


def run_copilot_job(storage, reports_mod, job: dict, messages: list[dict], cfg: dict, *,
                    temperature: float = 0.25, max_tokens=None) -> None:
    """在后台线程运行带只读工具循环 + 审批提案的流式 Copilot 任务。"""
    from .settings_contract import ai_scene_settings, int_limit

    scene_cfg = ai_scene_settings(storage, "notes") if storage is not None else {}
    max_rounds = max(1, min(50, int_limit(scene_cfg, "copilot_rounds", MAX_AGENT_ROUNDS)))
    max_calls = max(1, min(120, int_limit(scene_cfg, "copilot_tool_calls", MAX_TOOL_CALLS)))
    work_msgs = inject_copilot_system_guide(messages)
    proposals: list[dict] = []
    with job["lock"]:
        citations_ref = list((job.get("meta") or {}).get("citations") or [])
        job["events"] = []
        job["activity"] = None

    total_calls = 0
    reasoning_acc: list[str] = []

    def _stopped() -> bool:
        with job["lock"]:
            return bool(job.get("stop"))

    def _run_plain_fallback() -> None:
        def on_delta(text, reasoning):
            with job["lock"]:
                job["text"] = text
                job["reasoning"] = reasoning
                job["touch"] = time.time()
                _notify_job_locked(job)

        try:
            _, _, err = reports_mod.llm_call_stream(
                messages, cfg,
                temperature=temperature,
                max_tokens=max_tokens,
                on_delta=on_delta,
                usage_scene="history_qa",
            )
        except TypeError:
            _, _, err = reports_mod.llm_call_stream(
                messages, cfg,
                temperature=temperature,
                max_tokens=max_tokens,
                on_delta=on_delta,
            )
        with job["lock"]:
            if err and not job["text"]:
                job["error"] = err
            _notify_job_locked(job)

    try:
        for round_idx in range(max_rounds):
            if _stopped():
                break

            round_content = ""
            round_reason = ""

            def _on_content(txt):
                nonlocal round_content
                round_content = txt
                with job["lock"]:
                    job["text"] = txt
                    job["touch"] = time.time()
                    _notify_job_locked(job)

            def _on_reasoning(txt):
                nonlocal round_reason
                round_reason = txt
                merged = "\n".join(x for x in (*reasoning_acc, txt) if x)
                with job["lock"]:
                    job["reasoning"] = merged
                    job["touch"] = time.time()
                    _notify_job_locked(job)

            msg, err = reports_mod.llm_tool_turn(
                work_msgs, cfg,
                tools=COPILOT_TOOLS,
                temperature=temperature,
                max_tokens=max_tokens,
                on_content=_on_content,
                on_reasoning=_on_reasoning,
                checkpoint=lambda: not _stopped(),
            )

            if _stopped():
                break

            if err or not msg:
                # 首轮且未跑过任何工具，如模型不支持 tools 则无缝回落普通流式对话
                if round_idx == 0 and total_calls == 0 and _looks_like_tools_unsupported(err or ""):
                    log.info("模型不支持 tools，自动回落普通流式对话：%s", err)
                    _run_plain_fallback()
                    return
                with job["lock"]:
                    if err and not job["text"]:
                        job["error"] = err
                return

            if round_reason:
                reasoning_acc.append(round_reason)

            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                with job["lock"]:
                    if msg.get("content"):
                        job["text"] = msg["content"]
                    job["activity"] = None
                    job["meta"]["proposals"] = proposals
                    job["meta"]["citations"] = citations_ref
                    _notify_job_locked(job)
                return

            # 有工具调用：把 assistant message 入历史并逐个执行
            assistant_msg: dict = {"role": "assistant", "content": msg.get("content") or "", "tool_calls": tool_calls}
            if msg.get("reasoning_content"):
                assistant_msg["reasoning_content"] = msg["reasoning_content"]
            work_msgs.append(assistant_msg)

            for tc in tool_calls:
                if _stopped() or total_calls >= max_calls:
                    break
                total_calls += 1
                fn = tc.get("function") or {}
                tname = str(fn.get("name") or "")
                targs = fn.get("arguments") or "{}"
                tlabel = TOOL_LABELS.get(tname, tname)
                is_proposal = tname.startswith("propose_")
                ev_id = uuid.uuid4().hex[:8]
                t0 = time.monotonic()

                with job["lock"]:
                    job["activity"] = {"text": f"正在{tlabel}…", "at": time.time()}
                    job["events"].append({
                        "id": ev_id,
                        "tool": tname,
                        "label": tlabel,
                        "kind": "proposal" if is_proposal else "read",
                        "status": "running",
                    })
                    _notify_job_locked(job)

                res = execute_tool_call(storage, tname, targs, proposals, citations_ref,
                                        history_filter=job.get("history_filter"))
                ms = int((time.monotonic() - t0) * 1000)
                ok = bool(res.get("ok", True))

                # 简短可读摘要供前端过程折叠条展示
                if not ok:
                    brief = str(res.get("error") or "执行失败")[:90]
                elif res.get("summary"):
                    brief = str(res["summary"])[:90]
                elif "matched_count" in res:
                    brief = f"匹配 {res['matched_count']} 条（共监听 {res.get('total_listening', 0)} 个端点）"
                elif "git_commits_count" in res:
                    brief = f"提交 {res['git_commits_count']} · 待办 {res['todos']['pending_total']}"
                elif "total_monitors" in res:
                    brief = f"共 {res['total_monitors']} 站 · 返回 {len(res.get('items') or [])} 条"
                elif "count" in res:
                    brief = f"共 {res['count']} 条"
                elif "matched" in res:
                    brief = f"召回 {res['matched']} 条"
                else:
                    brief = "完成"

                with job["lock"]:
                    for ev in job["events"]:
                        if ev["id"] == ev_id:
                            ev["status"] = "ok" if ok else "error"
                            ev["ms"] = ms
                            ev["summary"] = brief
                            break
                    job["meta"]["proposals"] = list(proposals)
                    job["meta"]["citations"] = list(citations_ref)
                    job["touch"] = time.time()
                    _notify_job_locked(job)

                work_msgs.append({
                    "role": "tool",
                    "tool_call_id": tc.get("id") or f"call_{total_calls}",
                    "content": json.dumps(res, ensure_ascii=False)[:8000],
                })

            # 用户点停止 / 工具预算用尽时中途 break：剩下的 tool_call 也要有 tool 消息，
            # 否则带着这对不上的历史再请求一轮就是 400
            from . import auto_tools
            auto_tools.pad_unanswered_tool_calls(work_msgs, assistant_msg)

            with job["lock"]:
                job["activity"] = {"text": "正在整理答复…", "at": time.time()}
                _notify_job_locked(job)

        # 轮次用尽仍未吐出最终答复时，强制进入「收口轮」：仅开放 propose_* 写操作确认工具，
        # 确保总结内容与「保存笔记/建待办」确认卡片绝不会因为只读查询轮次耗尽而丢失。
        if not _stopped():
            proposal_tools = [t for t in COPILOT_TOOLS if str((t.get("function") or {}).get("name") or "").startswith("propose_")]
            work_msgs.append({
                "role": "system",
                "content": (
                    "只读查证阶段已结束。请立刻基于已查到的全部事实直接输出清晰完整的中文答复；"
                    "如果用户要求写入笔记、建待办、存收件箱或记日报，请立即调用对应的 propose_* 工具生成确认卡片，不要再做额外查询。"
                ),
            })
            with job["lock"]:
                job["activity"] = {"text": "正在总结并生成确认卡片…", "at": time.time()}
                _notify_job_locked(job)
            final_msg, _final_err = reports_mod.llm_tool_turn(
                work_msgs, cfg,
                tools=proposal_tools,
                temperature=temperature,
                max_tokens=max_tokens,
                on_content=lambda txt: _set_job_text(job, txt),
                on_reasoning=lambda txt: _set_job_reasoning(job, reasoning_acc, txt),
                checkpoint=lambda: not _stopped(),
            )
            if final_msg and not _stopped():
                final_calls = final_msg.get("tool_calls") or []
                if final_calls:
                    assistant_msg = {"role": "assistant", "content": final_msg.get("content") or "", "tool_calls": final_calls}
                    work_msgs.append(assistant_msg)
                    for tc in final_calls[:5]:
                        fn = tc.get("function") or {}
                        tname = str(fn.get("name") or "")
                        if not tname.startswith("propose_"):
                            continue
                        targs = fn.get("arguments") or "{}"
                        tlabel = TOOL_LABELS.get(tname, tname)
                        res = execute_tool_call(storage, tname, targs, proposals, citations_ref,
                                                history_filter=job.get("history_filter"))
                        with job["lock"]:
                            job["events"].append({
                                "id": uuid.uuid4().hex[:8],
                                "tool": tname,
                                "label": tlabel,
                                "kind": "proposal",
                                "status": "ok" if res.get("ok", True) else "error",
                                "summary": str(res.get("summary") or "完成")[:90],
                            })
                            job["meta"]["proposals"] = list(proposals)
                            _notify_job_locked(job)
                        work_msgs.append({
                            "role": "tool",
                            "tool_call_id": tc.get("id") or f"final_{uuid.uuid4().hex[:6]}",
                            "content": json.dumps(res, ensure_ascii=False)[:4000],
                        })
                    from . import auto_tools
                    auto_tools.pad_unanswered_tool_calls(work_msgs, assistant_msg)
                    # 生成完确认卡片后补一轮纯文本总结
                    summary_msg, _ = reports_mod.llm_tool_turn(
                        work_msgs, cfg,
                        tools=[],
                        temperature=temperature,
                        max_tokens=max_tokens,
                        on_content=lambda txt: _set_job_text(job, txt),
                        on_reasoning=lambda txt: _set_job_reasoning(job, reasoning_acc, txt),
                        checkpoint=lambda: not _stopped(),
                    )
                    if summary_msg and summary_msg.get("content"):
                        _set_job_text(job, summary_msg["content"])
                elif final_msg.get("content"):
                    _set_job_text(job, final_msg["content"])

        # 若仍未吐出正文，按是否有提案给出明确兜底提示，绝不留空白气泡
        with job["lock"]:
            if not job["text"]:
                if proposals:
                    job["text"] = f"已为你准备好 {len(proposals)} 项待确认操作，请在下方卡片核对后点击「确认执行」。"
                elif not job.get("error"):
                    job["text"] = "本轮查证步骤较多未能生成最终文本，请再试一次或缩小问题范围。"
            job["activity"] = None
            job["meta"]["proposals"] = proposals
            job["meta"]["citations"] = citations_ref
    except Exception as exc:  # noqa: BLE001
        log.exception("Global Copilot 任务线程异常")
        with job["lock"]:
            if not job["text"]:
                job["error"] = f"对话任务异常终止：{exc}"
            job["activity"] = None
    finally:
        with job["lock"]:
            job["done"] = True
            job["activity"] = None
            _notify_job_locked(job)
