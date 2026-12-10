"""报告构建层：git 提交收集、日/周报组装与 HTML 渲染。

从 reports.py 抽出，职责单一且自包含（仅依赖标准库）：
- sync_project()/sync_all()/list_repo_authors():  轮询本地 git 仓库，落 report_entries；
- build_daily()/build_weekly():  把条目汇总成结构化 Markdown，并附 Vigil 监控概况；
- md_to_html()/report_email_html():  报告正文渲染为 HTML。

LLM 调用（润色/结构化）留在 reports.py —— 因其被测试以 mock.patch("vigil.reports.X") 打桩。
"""
import datetime
import html
import io
import json
import logging
import os
import re
import subprocess
import time
import traceback
import urllib.error
import urllib.request

from . import report_period


GIT_FIELD_SEP = "\x1f"      # git log 字段分隔


GIT_RECORD_SEP = "\x1e"     # git log 记录分隔


def day_str(d: datetime.date) -> str:
    return d.strftime("%Y-%m-%d")


def today_str() -> str:
    return day_str(datetime.date.today())


def week_start(d: datetime.date) -> datetime.date:
    """本周周一。"""
    return d - datetime.timedelta(days=d.weekday())


# ---------- report 设置 ----------

# 默认值单源：定时任务/设置页/构建层都读这里，避免调用点各写一份 09:00/18:00
REPORT_DEFAULTS = {
    "daily_time": "22:00",
    "weekly_enabled": True,
    "weekly_day": 5,
    "weekly_time": "18:00",
    "monthly_enabled": True,
    "monthly_time": "09:00",
    "quarterly_enabled": True,
    "quarterly_time": "09:00",
    "annual_enabled": True,
    "annual_time": "09:00",
    "email_enabled": False,
    "weekly_template": "",
    "monthly_template": "",
    "quarterly_template": "",
    "annual_template": "",
}


def report_settings(storage) -> dict:
    value = storage.get_setting("report", {})
    out = dict(REPORT_DEFAULTS)
    if isinstance(value, dict):
        out.update(value)
    return out


# ---------- git 收集 ----------

def is_noise_git_commit(subject: str, author: str = "") -> bool:
    """工具/机器人自动提交，不进日报与 Git 提交记录。

    Orca 会话在 ``refs/orca/checkpoints/*`` 上打 checkpoint，主题形如
    「orca checkpoint ref=refs/orca/checkpoints/...」——不是人写的提交；
    灌进提交记录会把真提交淹没（2026-12 用户反馈：「不要什么都录入」）。
    """
    s = (subject or "").strip().lower()
    if not s:
        return False
    if s.startswith("orca checkpoint"):
        return True
    if "refs/orca/checkpoints/" in s:
        return True
    return False


def sync_project(storage, project: dict) -> tuple:
    """收集一个项目的新提交。首次同步（last_sync=0）拉取全部历史，之后增量。"""
    path = project["path"]
    since_ms = int(project.get("last_sync") or 0)

    # %x1e/%x1f：控制符；第 4 段作者名，第 5 段作者邮箱
    fmt = "%x1e%H%x1f%cI%x1f%s%x1f%an%x1f%ae"  # cI=提交时间，与 --since 同口径
    cmd = ["git", "-C", path, "log", "--all", f"--pretty=format:{fmt}"]
    # 项目级作者过滤：多人各自 --author（git 语义为 OR）。
    # --author 是大小写敏感正则：先 re.escape 成字面量，再 --regexp-ignore-case，
    # 避免用户输入 [ 等元字符导致 git fatal，或大小写不一致静默漏收。
    from .storage import parse_author_filter
    author_filters = parse_author_filter(project.get("author_filter"))
    if author_filters:
        cmd.append("--regexp-ignore-case")
        for af_val in author_filters:
            cmd.append(f"--author={re.escape(af_val)}")
    if since_ms > 0:
        # 增量窗口往前留 1 天：水位是「上次同步时刻」，后 fetch 到的旧分支
        # 提交时间可能更早；靠 ref 唯一索引去重，宁可多扫一天。
        since = datetime.datetime.fromtimestamp(since_ms / 1000).date()
        since = since - datetime.timedelta(days=1)
        cmd.append(f"--since={day_str(since)} 00:00")
    try:
        proc = subprocess.run(
            cmd, capture_output=True, timeout=120,
            creationflags=0x08000000 if os.name == "nt" else 0)
    except FileNotFoundError:
        return 0, "未找到 git 命令"
    except subprocess.TimeoutExpired:
        return 0, "git log 超时"
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()
        return 0, (err or "git 失败")[:200]

    out = (proc.stdout or b"").decode("utf-8", "replace")
    latest_ms = since_ms
    added = 0
    af_list = [a.lower() for a in author_filters]

    def _author_match(name: str, email: str) -> bool:
        if not af_list:
            return True
        nl, el = (name or "").lower(), (email or "").lower()
        return any(a in nl or a in el for a in af_list)

    for record in out.split(GIT_RECORD_SEP):
        if not record.strip():
            continue
        parts = record.strip().split(GIT_FIELD_SEP)
        if len(parts) < 3:
            continue
        ref, committed_at, subject = parts[0].strip(), parts[1].strip(), parts[2].strip()
        author_name = parts[3].strip() if len(parts) > 3 else ""
        author_email = parts[4].strip() if len(parts) > 4 else ""
        author = author_name or author_email
        try:
            dt = datetime.datetime.fromisoformat(committed_at)
            ts = int(dt.timestamp() * 1000)
        except ValueError:
            continue
        # 水位照常推进：噪音提交也要越过，避免每轮 --since 反复扫同一批
        latest_ms = max(latest_ms, ts)
        if is_noise_git_commit(subject, author):
            continue
        if not _author_match(author_name, author_email):
            continue
        day = dt.astimezone().strftime("%Y-%m-%d")
        if storage.adopt_orphan_git_entry(project["id"], ref, project["name"]):
            if author:
                storage.backfill_entry_author(ref, author, project_id=project["id"])
            storage.backfill_entry_committed_at(ref, ts, project_id=project["id"])
            continue  # 遗留条目已认领到新项目，不算新增
        if storage.add_report_entry(day=day, content=subject[:200], source="git",
                                    project_id=project["id"],
                                    title=project["name"][:100], tags="开发",
                                    # 正文不展示 commit 短哈希；ref 仍存全量 hash 做去重
                                    detail=dt.astimezone().strftime("%H:%M"),
                                    ref=ref, author=author[:120],
                                    committed_at=ts) is not None:
            added += 1
        else:
            # 已存在：回填历史条目作者与提交时间（排序键）
            if author:
                storage.backfill_entry_author(ref, author, project_id=project["id"])
            storage.backfill_entry_committed_at(ref, ts, project_id=project["id"])
    if latest_ms > since_ms:
        storage.update_report_project(project["id"], last_sync=latest_ms + 1)
    return added, None


def list_repo_authors(path: str) -> list:
    """读取本地 git 仓库的提交作者（name/email），按出现次数降序。失败返回 []。"""
    fmt = "%an%x1f%ae"
    cmd = ["git", "-C", path, "log", "--all", f"--pretty=format:{fmt}"]
    try:
        proc = subprocess.run(
            cmd, capture_output=True, timeout=30,
            creationflags=0x08000000 if os.name == "nt" else 0)
    except Exception:
        # FileNotFoundError / TimeoutExpired / OSError / ValueError(NUL 路径) 等一律视为空列表
        return []
    if proc.returncode != 0:
        return []
    out = (proc.stdout or b"").decode("utf-8", "replace")
    counts = {}
    for line in out.splitlines():
        parts = line.split("\x1f")
        if len(parts) < 2:
            continue
        name, email = parts[0].strip(), parts[1].strip()
        author = name or email
        if not author:
            continue
        counts[author] = counts.get(author, 0) + 1
    return sorted(
        ({"author": a, "n": n, "from_repo": True} for a, n in counts.items()),
        key=lambda x: (-x["n"], x["author"]))


def sync_all(storage) -> list:
    """同步所有活跃项目，返回 [(项目名, 新增条数, 错误), ...]。"""
    results = []
    for project in storage.list_report_projects():
        if not project["active"]:
            continue
        try:
            added, err = sync_project(storage, project)
            results.append((project["name"], added, err))
        except Exception as e:
            traceback.print_exc()
            results.append((project["name"], 0, str(e)))
    return results


# ---------- 报告构建 ----------

# 条目 detail 历史格式为 "HH:MM · 短哈希"；报告/日志正文不要展示 commit 短哈希
_COMMIT_HASH_RE = re.compile(r"\s*[·•]?\s*\b[0-9a-f]{7,40}\b\s*$", re.I)


def display_detail(detail: str) -> str:
    """报告正文用的 detail：去掉尾部 commit 短哈希，只留时间等可读信息。"""
    s = (detail or "").strip()
    if not s:
        return ""
    return _COMMIT_HASH_RE.sub("", s).strip()


def _entry_line(e: dict) -> str:
    name = e.get("project_name")
    prefix = f"**{name}**：" if name else ""
    detail = display_detail(e.get("detail") or "")
    detail_s = f" `{detail}`" if detail else ""
    return f"- {prefix}{e['content']}{detail_s}"


def _monitor_section(storage, start_day: str, end_day: str) -> str:
    """Vigil 自身的监控概况（差异化章节）：期间故障事件与当前在线率。"""
    try:
        from .storage import now_ms
        def _d(day):  # YYYY-MM-DD -> 毫秒（本地时区）
            return int(datetime.datetime.fromisoformat(day).timestamp() * 1000)
        incidents = [i for i in storage.incidents(limit=100)
                     if i["end_time"] is None or i["end_time"] >= _d(start_day)]
        incidents = [i for i in incidents if i["start_time"] <= _d(end_day) + 86_399_000]
        up = storage.uptime_map(now_ms() - 86_400_000)
        monitors = storage.list_monitors()
        lines = []
        if incidents:
            lines.append("| 服务 | 开始 | 持续 | 状态 |")
            lines.append("| --- | --- | --- | --- |")
            for i in incidents[:10]:
                dur = (i["end_time"] or now_ms()) - i["start_time"]
                h, m = divmod(max(1, dur // 60000), 60)
                dur_s = f"{h} 小时 {m} 分" if h else f"{m} 分钟"
                state = "进行中" if i["end_time"] is None else "已恢复"
                lines.append(f"| {i.get('monitor_name') or i['monitor_id']} "
                             f"| {datetime.datetime.fromtimestamp(i['start_time']/1000).strftime('%m-%d %H:%M')} "
                             f"| {dur_s} | {state} |")
        else:
            lines.append("期间无故障事件。")
        if monitors:
            parts = []
            for m in monitors:
                if not m["active"]:
                    continue
                v = up.get(m["id"])
                parts.append(f"{m['name']} {v:.2f}%" if isinstance(v, float) else f"{m['name']} —")
            lines.append("")
            lines.append(f"近 24h 在线率：{'、'.join(parts)}")
        return "## 服务运行情况\n\n" + "\n".join(lines) + "\n"
    except Exception:
        traceback.print_exc()
        return ""


def _completed_todos_section(storage, start_day: str, end_day: str = None) -> str:
    """区间内完成的待办，写入日报/周报。

    两类来源合并去重：
    - todos 表 done=1（普通完成）
    - report_entries source=todo（重复任务滚动写入，completed_at 为空进不了上一类）
    """
    import datetime as _dt
    end_day = end_day or start_day
    s = _dt.datetime.strptime(start_day, "%Y-%m-%d")
    e = _dt.datetime.strptime(end_day, "%Y-%m-%d") + _dt.timedelta(days=1)
    start_ms = int(s.timestamp() * 1000)
    end_ms = int(e.timestamp() * 1000)
    todos = storage.completed_todos_between(start_ms, end_ms)
    # 重复任务滚动条目：标题/备注在 report_entries，按标题+备注去重
    extra = []
    for e in storage.report_entries(start_day=start_day, end_day=end_day, source="todo"):
        extra.append({
            "title": e.get("title") or e.get("content") or "",
            "notes": (e.get("detail") or "").strip() or (
                (e.get("content") or "").strip()
                if (e.get("content") or "").strip() != (e.get("title") or "") else ""),
            "tags": e.get("tags") or "",
        })
    seen = set()
    merged = []
    for t in list(todos) + extra:
        key = ((t.get("title") or "").strip(), (t.get("notes") or "").strip())
        if key in seen:
            continue
        seen.add(key)
        merged.append(t)
    if not merged:
        return ""
    lines = ["## 完成待办"]
    for t in merged:
        tags = f" `#{t['tags']}`" if t.get("tags") else ""
        lines.append(f"- {t['title']}{tags}")
        notes = str(t.get("notes") or "").strip()
        if notes:
            # 备注正文缩进续在同一列表项下（markdown 换行仍属该条待办），
            # 不是只写标题；超长截断，日报不被单条待办淹没
            if len(notes) > 500:
                notes = notes[:500].rstrip() + "…"
            for ln in notes.splitlines():
                lines.append(f"  {ln}".rstrip())
    lines.append("")
    lines.append(f"> 共完成 {len(merged)} 项待办")
    return "\n".join(lines) + "\n"


def _fmt_duration(ms: int) -> str:
    m = max(1, round(ms / 60000))
    h, m = divmod(m, 60)
    return f"{h} 小时 {m} 分" if h else f"{m} 分钟"


def _activity_section(storage, s_day: str, e_day: str, top: int = 6) -> str:
    """时间追踪段：活跃总时长 + 头部应用排行。没有区间数据时返回空串。"""
    try:
        rows = storage.activity_events_range(s_day, e_day)
    except Exception:
        return ""
    if not rows:
        return ""
    per_app: dict = {}
    for r in rows:
        name = (r.get("app") or "").strip() or "（未知应用）"
        per_app[name] = per_app.get(name, 0) + int(r.get("seconds") or 0) * 1000
    total = sum(per_app.values())
    if not total:
        return ""
    ranked = sorted(per_app.items(), key=lambda kv: -kv[1])[:top]
    lines = ["## 时间分布",
             f"> 时间追踪：活跃 {len(per_app)} 个应用，合计 {_fmt_duration(total)}",
             *[
                 f"- {name} — {_fmt_duration(ms)}（{round(ms * 100 / total)}%）"
                 for name, ms in ranked
             ]]
    return "\n".join(lines)


def build_daily(storage, day: str) -> str:
    entries = storage.report_entries(day=day)
    lines = [f"# 工作日报 · {day}", ""]
    manual = [e for e in entries if e["source"] == "manual"]
    git = [e for e in entries if e["source"] == "git"]
    # 待办自动写入（source=todo，含重复任务滚动）不进「今日工作 / 代码提交」
    todo_entries = [e for e in entries if e["source"] == "todo"]
    if manual:
        lines.append("## 今日工作")
        lines += [_entry_line(e) for e in manual]
        lines.append("")
    if git:
        lines.append("## 代码提交")
        lines += [_entry_line(e) for e in git]
        lines.append("")
    if manual or git:
        n_proj = len({e["project_id"] for e in git if e["project_id"]})
        lines.append(f"> 共 {len(manual)} 条工作记录、{len(git)} 个提交"
                     + (f"，涉及 {n_proj} 个项目" if n_proj else ""))
    elif not todo_entries:
        lines.append("今日暂无记录。可在日迹面板或用全局热键快速记录。")
    todo_sec = _completed_todos_section(storage, day)
    # 重复任务滚动只有 report 条目（done 仍为 0），补进完成待办正文
    if todo_entries:
        extra = []
        if not todo_sec:
            extra.append("## 完成待办")
        for e in todo_entries:
            tags = f" `#{e['tags']}`" if e.get("tags") else ""
            extra.append(f"- {e.get('title') or e.get('content') or ''}{tags}")
            notes = str(e.get("content") or "").strip()
            if notes and notes != (e.get("title") or ""):
                if len(notes) > 500:
                    notes = notes[:500].rstrip() + "…"
                for ln in notes.splitlines():
                    extra.append(f"  {ln}".rstrip())
        if not todo_sec:
            extra.append("")
            extra.append(f"> 共完成 {len(todo_entries)} 项待办")
            todo_sec = "\n".join(extra) + "\n"
        else:
            # 已有 completed_todos 段：追加重复任务行（避免重复计标题）
            body = todo_sec.rstrip("\n")
            add_lines = []
            for e in todo_entries:
                title = e.get("title") or ""
                if title and title in body:
                    continue
                tags = f" `#{e['tags']}`" if e.get("tags") else ""
                add_lines.append(f"- {title}{tags}")
                notes = str(e.get("content") or "").strip()
                if notes and notes != title:
                    for ln in notes.splitlines()[:8]:
                        add_lines.append(f"  {ln}".rstrip())
            if add_lines:
                todo_sec = body + "\n" + "\n".join(add_lines) + "\n"
    if todo_sec:
        lines += ["", todo_sec]
    act = _activity_section(storage, day, day)
    if act:
        lines += ["", act]
    mon = _monitor_section(storage, day, day)
    if mon:
        lines += ["", mon]
    return "\n".join(lines).strip() + "\n"


def _grouped_work_md(entries: list, *, per_project_cap=None, total_cap=None,
                     with_counts=False, empty_text="本周暂无工作记录。") -> str:
    """按项目/主题归纳工作正文；长周期只做确定性压缩，不按天罗列流水账。

    周报保持原有输出（无上限、无计数）；月/季/年与缺口摘要通过 cap 控制进
    LLM 的体量，超出部分显式写「另有 N 条」，不静默丢数据。
    """
    from collections import OrderedDict
    groups: "OrderedDict[str, list]" = OrderedDict()
    for e in entries:
        if e.get("source") == "todo":
            continue
        name = (e.get("project_name") or "").strip()
        if e.get("source") == "git" and name:
            key = name
        else:
            key = "工作记录"
        groups.setdefault(key, []).append(e)
    if not groups:
        return empty_text
    parts = []
    used = 0
    for name, items in groups.items():
        # 同主题提交按内容去重（同一句话别重复三遍）
        seen = set()
        lines = []
        for e in items:
            line = _entry_line(e)
            # 分组标题已是项目名，行内不再重复「**项目**：」
            prefix = f"**{name}**："
            if line.startswith("- " + prefix):
                line = "- " + line[len("- " + prefix):]
            key = line
            if key in seen:
                continue
            seen.add(key)
            lines.append(line if line.startswith("- ") else f"- {line}")
        heading = f"**{name}**（{len(lines)} 条）" if with_counts else f"**{name}**"
        parts.append(heading)
        if per_project_cap is not None:
            extra = max(0, len(lines) - per_project_cap)
            lines = lines[:per_project_cap]
        else:
            extra = 0
        for line in lines:
            if total_cap is not None and used >= total_cap:
                parts.append("- （其余记录未展开）")
                return "\n".join(parts).strip()
            parts.append(line)
            used += 1
        if extra:
            parts.append(f"- （另有 {extra} 条未展开）")
        parts.append("")
    return "\n".join(parts).strip()


def _weekly_work_md(entries: list) -> str:
    """一周工作正文：保持原有输出，供既有测试/调用方使用。"""
    return _grouped_work_md(entries)


# ---------- 生成范围（工作/个人项目） ----------

def _resolve_scope(storage, scope=None, project_ids=None) -> dict:
    """把 scope 参数解析成稳定的项目集合。

    mode:
    - work（默认/自动报告）：所有工作项目 + 未归属记录
    - all：所有项目（含个人）
    - custom：仅勾选项目 + 未归属记录
    项目被删除后遗留的条目按「未归属」保留，避免删项目导致历史报告少内容。
    """
    projects = storage.list_report_projects()
    by_id = {p["id"]: p for p in projects}
    mode = str(scope or "work").strip().lower()
    if mode not in ("work", "all", "custom"):
        mode = "work"
    if mode == "all":
        selected = sorted(by_id)
    elif mode == "custom":
        chosen = set()
        for raw in project_ids or []:
            try:
                pid = int(raw)
            except (TypeError, ValueError):
                continue
            if pid in by_id:
                chosen.add(pid)
        selected = sorted(chosen)
    else:
        mode = "work"
        selected = sorted(
            pid for pid, p in by_id.items()
            if (p.get("category") or "work") != "personal")
    return {
        "mode": mode,
        "project_ids": selected,
        "all_project_ids": sorted(by_id),
        "projects": [
            {"id": pid, "name": by_id[pid]["name"],
             "category": by_id[pid].get("category") or "work"}
            for pid in selected
        ],
        "include_untracked": True,
    }


def scope_meta(resolved: dict) -> dict:
    """对外落库的 scope（不含内部全量 id 列表）。"""
    return {
        "mode": resolved.get("mode") or "work",
        "project_ids": list(resolved.get("project_ids") or []),
        "projects": list(resolved.get("projects") or []),
        "include_untracked": True,
    }


def _scope_entries(storage, start_day: str, end_day: str, resolved: dict) -> list:
    rows = storage.report_entries(start_day=start_day, end_day=end_day)
    all_ids = set(resolved.get("all_project_ids") or [])
    selected = set(resolved.get("project_ids") or [])
    out = []
    for e in rows:
        pid = e.get("project_id")
        # 未归属（含已删除项目的孤儿条目）始终保留
        if not pid or pid not in all_ids or pid in selected:
            out.append(e)
    return out


def _parse_report_meta(raw) -> dict:
    try:
        data = json.loads(raw or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _scope_compatible(saved_scope, resolved: dict, projects_by_id: dict) -> bool:
    """已存档子报告的范围是否可直接引用。

    work/all 比较的是「口径」而不只是 id 快照：后来新增的工作项目不影响旧月报
    被引用；但旧月报里若已有项目被改成 personal，就不能再进自动季报。
    """
    if not isinstance(saved_scope, dict):
        return False
    saved_mode = str(saved_scope.get("mode") or "")
    cur_mode = str(resolved.get("mode") or "")
    if saved_mode == cur_mode == "all":
        return True
    if saved_mode == cur_mode == "custom":
        try:
            return (sorted(int(x) for x in (saved_scope.get("project_ids") or []))
                    == sorted(int(x) for x in (resolved.get("project_ids") or [])))
        except (TypeError, ValueError):
            return False
    if saved_mode == cur_mode == "work":
        ids = saved_scope.get("project_ids") or []
        for pid in ids:
            try:
                pid = int(pid)
            except (TypeError, ValueError):
                continue
            project = projects_by_id.get(pid)
            if project and (project.get("category") or "work") == "personal":
                return False
        return True
    return False


def build_weekly(storage, start: datetime.date, template: str = None,
                 scope=None, project_ids=None) -> str:
    """start 为周一。周报 = **一周的总结**（按项目归纳），不是每天的日记。

    占位符：{{range}} 周期 · {{overview}} 概览 · {{work}} 本周工作（按项目）·
    {{todos}} 完成待办 · {{monitor}} 监控概况。
    兼容旧模板：{{days}} 等价 {{work}}+{{todos}}。
    template 为空时回落到设置里保存的 weekly_template，再回落到内置模板。
    scope/project_ids：手动生成时的项目范围；默认 work（个人项目不进自动报告）。
    """
    end = start + datetime.timedelta(days=6)
    s_day, e_day = day_str(start), day_str(end)
    resolved = _resolve_scope(storage, scope=scope, project_ids=project_ids)
    entries = _scope_entries(storage, s_day, e_day, resolved)

    n_git = sum(1 for e in entries if e["source"] == "git")
    n_manual = sum(1 for e in entries if e["source"] == "manual")
    proj_ids = {e["project_id"] for e in entries if e["project_id"] and e["source"] == "git"}
    # 概览计数与 {{todos}} 正文同口径：普通完成 + 重复滚动条目（去重后）
    todo_sec_preview = _completed_todos_section(storage, s_day, e_day)
    n_todo_done = sum(
        1 for line in todo_sec_preview.splitlines()
        if line.startswith("- ") and not line.startswith("  "))
    overview = (f"{n_manual} 条工作记录 · {n_git} 个提交 · 覆盖 {len(proj_ids)} 个项目"
                + (f" · 完成 {n_todo_done} 项待办" if n_todo_done else ""))

    work_md = _weekly_work_md(entries)
    todo_body = todo_sec_preview.strip()
    # 兼容旧 {{days}}：工作 + 待办拼在一起
    days_md = (work_md + ("\n\n" + todo_body if todo_body else "")).strip()
    mon = _monitor_section(storage, s_day, e_day)

    tpl = (template or "").strip() or str(
        report_settings(storage).get("weekly_template") or "").strip() \
        or DEFAULT_WEEKLY_TEMPLATE
    out = (tpl
           .replace("{{range}}", f"{s_day} ~ {e_day}")
           .replace("{{overview}}", overview)
           .replace("{{work}}", work_md)
           .replace("{{todos}}", todo_body)
           .replace("{{days}}", days_md)
           .replace("{{monitor}}", (mon or "").strip()))
    # 模板里没写工作/明细占位符的自动补在末尾，避免丢数据
    if not any(p in tpl for p in ("{{work}}", "{{days}}")):
        out += "\n\n" + work_md
    if "{{todos}}" not in tpl and "{{days}}" not in tpl and todo_body:
        out += "\n\n" + todo_body
    if "{{monitor}}" not in tpl and mon:
        out += "\n\n" + mon.strip()
    # 时间追踪段固定补在末尾（不占模板位，没有数据时整体不出现）
    act = _activity_section(storage, s_day, e_day)
    if act:
        out += "\n\n" + act
    return out.strip() + "\n"


DEFAULT_WEEKLY_TEMPLATE = """# 工作周报 · {{range}}

**概览**：{{overview}}

## 本周工作
{{work}}

## 完成待办
{{todos}}

## 运行与风险
{{monitor}}"""


# ---------- 邮件 HTML ----------

def md_to_html(md: str) -> str:
    """极简 Markdown -> HTML（标题/列表/表格/粗体/行内码），够报告邮件排版用。"""
    def inline(s: str) -> str:
        s = html.escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"`(.+?)`",
                   r'<code style="background:#f2f4f7;border:1px solid #e8ecf4;'
                   r'border-radius:3px;padding:1px 5px;font-size:13px;'
                   r'color:#1d2129;">\1</code>', s)
        return s

    out, table_open, list_open = [], False, False

    def close_open():
        nonlocal table_open, list_open
        if table_open:
            out.append("</table>")
            table_open = False
        if list_open:
            out.append("</ul>")
            list_open = False

    for line in md.splitlines():
        s = line.strip()
        if s.startswith("|") and s.endswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if all(re.fullmatch(r":?-{3,}:?", c) for c in cells):
                continue  # 表头分隔行
            if not table_open:
                close_open()
                out.append('<table border="0" cellpadding="8" cellspacing="0" '
                           'style="border-collapse:collapse;border:1px solid #e8ecf4;'
                           'border-radius:8px;overflow:hidden;margin:8px 0;width:100%;">')
                table_open = True
                out.append('<tr style="background:#f7f8fa;">'
                           + "".join(
                               "<th style='text-align:left;padding:8px 12px;font-size:13px;"
                               "font-weight:600;color:#4e5969;border-bottom:1px solid #e8ecf4;'>"
                               f"{inline(c)}</th>" for c in cells)
                           + "</tr>")
            else:
                out.append("<tr>"
                           + "".join(
                               "<td style='padding:8px 12px;font-size:13px;color:#1d2129;"
                               "border-bottom:1px solid #f0f2f5;'>"
                               f"{inline(c)}</td>" for c in cells)
                           + "</tr>")
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            close_open()
            lvl = min(4, len(m.group(1)) + 1)
            size = {2: 17, 3: 15, 4: 14}.get(lvl, 16)
            top = 20 if lvl <= 3 else 16
            out.append(f"<h{lvl} style='margin:{top}px 0 6px;font-size:{size}px;"
                       f"font-weight:700;color:#1d2129;line-height:1.4;'>"
                       f"{inline(m.group(2))}</h{lvl}>")
        elif s.startswith("- "):
            if not list_open:
                close_open()
                out.append("<ul style='margin:6px 0;padding-left:22px;'>")
                list_open = True
            out.append("<li style='margin:4px 0;font-size:14px;color:#1d2129;"
                       "line-height:1.7;'>" + inline(s[2:]) + "</li>")
        elif s.startswith(">"):
            close_open()
            out.append("<blockquote style='color:#4e5969;margin:8px 0;padding:8px 14px;"
                       "background:#f7f8fa;border-left:3px solid #c9ced8;"
                       "font-size:13px;line-height:1.7;'>" + inline(s.lstrip('> ')) + "</blockquote>")
        elif not s:
            close_open()
        else:
            close_open()
            out.append("<p style='margin:6px 0;font-size:14px;color:#1d2129;"
                       "line-height:1.7;'>" + inline(s) + "</p>")
    close_open()
    return "\n".join(out)


def report_email_html(kind: str, md: str) -> str:
    body = md_to_html(md)
    title = f"工作{report_period.kind_label(kind)}"
    sub = {
        "daily": "今日工作记录汇总",
        "weekly": "本周工作记录汇总",
        "monthly": "本月工作记录汇总",
        "quarterly": "本季度工作记录汇总",
        "annual": "本年度工作记录汇总",
    }.get(kind, "工作记录汇总")
    # 单色深底页头（不用渐变）；正文各节间距、配色随 md_to_html 一并重写
    return f"""<!doctype html><html><body style="margin:0;padding:0;background:#f4f6f9;">
<div style="padding:24px 12px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
<table role="presentation" width="640" cellpadding="0" cellspacing="0"
       style="max-width:640px;width:100%;background:#ffffff;border:1px solid #e8ecf4;border-radius:10px;
              overflow:hidden;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','Microsoft YaHei',sans-serif;
              color:#1d2129;font-size:14px;line-height:1.7;">
  <tr><td style="background:#1d2129;padding:16px 24px;">
    <span style="color:#ffffff;font-size:15px;font-weight:700;">日迹</span>
    <span style="color:#86909c;font-size:12px;margin-left:8px;">{title}</span>
    <span style="float:right;color:#86909c;font-size:12px;">{sub}</span>
  </td></tr>
  <tr><td style="padding:18px 28px 26px;">{body}</td></tr>
  <tr><td style="padding:12px 24px;background:#f7f8fa;border-top:1px solid #e8ecf4;">
    <span style="color:#86909c;font-size:12px;">日迹 · 本地记录与报告</span>
  </td></tr>
</table>
</td></tr></table></div></body></html>"""
