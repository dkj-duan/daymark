"""日报 / 周报：git 提交收集、报告生成与 LLM 润色。

三个职责：
- sync_project():  轮询本地 git 仓库的新提交，落到 report_entries（按 commit hash 去重）；
- build_daily()/build_weekly():  把条目汇总成结构化 Markdown，并附 Vigil 监控概况；
- llm_polish():  可选调用 OpenAI 兼容接口润色，失败自动回落模板文本。

配置存 settings 表 "report" 键：
{
  "hotkey_enabled": true, "hotkey": "ctrl+alt+d",
  "daily_time": "22:00", "weekly_day": 5, "weekly_time": "18:00",
  "email_enabled": false,
  "llm": {"enabled": false, "base_url": "https://api.openai.com/v1",
          "api_key": "...", "model": "gpt-4o-mini"}
}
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

GIT_FIELD_SEP = "\x1f"      # git log 字段分隔
GIT_RECORD_SEP = "\x1e"     # git log 记录分隔
# 读超时默认：30s 对 gen_bible/整章生成不够（输出还没吐完就被掐）。
# llm_params 会再按 max_tokens 抬高。
LLM_TIMEOUT = 60

log = logging.getLogger("vigil.llm")


def _msgs_brief(messages: list) -> str:
    """请求消息摘要（条数/总字数）——内容正文不全量落日志，只留体量。"""
    n = 0
    for m in messages or []:
        n += len(str(m.get("content") or ""))
    return f"msgs={len(messages or [])}/{n}字"


def _tools_brief(tools) -> str:
    names = []
    for t in tools or []:
        try:
            names.append(t["function"]["name"])
        except (KeyError, TypeError):
            pass
    return ",".join(names) or "-"


def day_str(d: datetime.date) -> str:
    return d.strftime("%Y-%m-%d")


def today_str() -> str:
    return day_str(datetime.date.today())


def week_start(d: datetime.date) -> datetime.date:
    """本周周一。"""
    return d - datetime.timedelta(days=d.weekday())


# ---------- report 设置 ----------

def report_settings(storage) -> dict:
    value = storage.get_setting("report", {})
    return value if isinstance(value, dict) else {}


# ---------- git 收集 ----------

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
        if not _author_match(author_name, author_email):
            continue
        try:
            dt = datetime.datetime.fromisoformat(committed_at)
            ts = int(dt.timestamp() * 1000)
        except ValueError:
            continue
        day = dt.astimezone().strftime("%Y-%m-%d")
        if storage.adopt_orphan_git_entry(project["id"], ref, project["name"]):
            if author:
                storage.backfill_entry_author(ref, author, project_id=project["id"])
            storage.backfill_entry_committed_at(ref, ts, project_id=project["id"])
            latest_ms = max(latest_ms, ts)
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
        latest_ms = max(latest_ms, ts)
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


def _weekly_work_md(entries: list) -> str:
    """一周工作正文：按项目/主题归纳，**不要**按天罗列流水账。

    手动记录归「工作记录」，git 提交按项目分组；同项目多条保留要点行，
    供 LLM 再合并，也保证无模型时仍是「周总结」而不是「七篇日记」。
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
        return "本周暂无工作记录。"
    parts = []
    for name, items in groups.items():
        parts.append(f"**{name}**")
        # 同主题提交按内容去重（同一句话别重复三遍）
        seen = set()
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
            parts.append(line if line.startswith("- ") else f"- {line}")
        parts.append("")
    return "\n".join(parts).strip()


def build_weekly(storage, start: datetime.date, template: str = None) -> str:
    """start 为周一。周报 = **一周的总结**（按项目归纳），不是每天的日记。

    占位符：{{range}} 周期 · {{overview}} 概览 · {{work}} 本周工作（按项目）·
    {{todos}} 完成待办 · {{monitor}} 监控概况。
    兼容旧模板：{{days}} 等价 {{work}}+{{todos}}。
    template 为空时回落到设置里保存的 weekly_template，再回落到内置模板。
    """
    end = start + datetime.timedelta(days=6)
    s_day, e_day = day_str(start), day_str(end)
    entries = storage.report_entries(start_day=s_day, end_day=e_day)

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


# ---------- LLM 多厂商接入（OpenAI 兼容协议） ----------

LLM_PROVIDERS = {
    "deepseek": {"label": "DeepSeek", "base_url": "https://api.deepseek.com",
                 "model": "deepseek-chat",
                 "models": ["deepseek-chat", "deepseek-reasoner"]},
    "zhipu": {"label": "智谱 GLM", "base_url": "https://open.bigmodel.cn/api/paas/v4",
              "model": "glm-4-flash",
              "models": ["glm-4-flash", "glm-4-air", "glm-4-plus", "glm-4-long"]},
    "qwen": {"label": "通义千问", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
             "model": "qwen-plus",
             "models": ["qwen-turbo", "qwen-plus", "qwen-max", "qwen-long"]},
    "mimo": {"label": "小米 MiMo", "base_url": "https://api.xiaomimimo.com/v1",
             "model": "MiMo-7B-RL",
             "models": ["MiMo-7B-RL", "mimo-v2.6-flash"]},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1",
               "model": "gpt-4o-mini",
               "models": ["gpt-4o", "gpt-4o-mini", "o1-mini", "o3-mini"]},
    "moonshot": {"label": "Kimi（月之暗面）", "base_url": "https://api.moonshot.cn/v1",
                 "model": "moonshot-v1-8k",
                 "models": ["moonshot-v1-8k", "moonshot-v1-32k",
                            "moonshot-v1-128k", "kimi-latest"]},
    "doubao": {"label": "豆包（火山方舟）", "base_url": "https://ark.cn-beijing.volces.com/api/v3",
               "model": "", "models": []},
    "openrouter": {"label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
                   "model": "", "models": []},
    "siliconflow": {"label": "硅基流动", "base_url": "https://api.siliconflow.cn/v1",
                    "model": "", "models": []},
    "custom": {"label": "自定义（OpenAI 兼容）", "base_url": "", "model": "", "models": []},
}


def llm_models(cfg: dict) -> tuple:
    """拉取接口可用的模型列表（GET {base}/models，OpenAI 兼容）。

    返回 (names, err)。names 为空时 err 是人话原因——拉取只是配置辅助，
    拿不到不影响保存（前端回落厂商预设 models）。"""
    base = str((cfg or {}).get("base_url") or "").rstrip("/")
    key = str((cfg or {}).get("api_key") or "")
    if not base:
        return [], "请先填写接口地址"
    if not key:
        return [], "请先填写 API Key"
    req = urllib.request.Request(
        f"{base}/models", headers={"Authorization": f"Bearer {key}"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads((resp.read() or b"{}").decode("utf-8", "replace"))
    except Exception as e:  # noqa: BLE001 - 配置辅助接口不抛栈，错误体已人话化
        return [], _error_text(e)
    names = []
    for m in (data.get("data") or []) if isinstance(data, dict) else []:
        if isinstance(m, dict) and m.get("id"):
            names.append(str(m["id"]))
    if not names:
        return [], "接口没有返回模型列表（可能不支持 /models，可手动填模型名）"
    return names[:300], None

# 与 devlog.HARD_RULE 同口径：报告润色同样禁止编造
HARD_RULE = (
    "【硬约束】只能使用素材中出现的事实：不得虚构、推测或补全素材里没有的工作、"
    "时间、数字、项目名、人名、进度与结论；不得夸大完成度（素材里没写「完成」就"
    "不能写「完成」）。拿不准的信息一律不写。"
)

# 三套 system：weekly（周报润色）/ refine（精修与开发日志成文）/ test（连通测试）。
# 日报固定走模板，不进 LLM。
_SYSTEM_BASE = {
    "weekly": (
        "你是工作汇报助手。把给定的**一周素材**改写成面向汇报的中文**周总结**"
        "（不是按天流水账的日记）。\n"
        "写作方式：\n"
        "1. 以「这一周做成了什么」为主线，按项目或主题归纳，同一件事的多条提交/记录合并成要点；\n"
        "2. 禁止输出「周一/周二」或「M月D日」作为正文主结构，也禁止「已完成/进行中」"
        "「下周计划」「本周目标」等模板未要求的小节；\n"
        "3. 保持输入模板的章节骨架与全部事实，不得新增事实、不得编造进度或结论；\n"
        "4. 只输出完整 Markdown 正文，不要解释过程。"
    ),
    "refine": (
        "你是日迹 Daymark 的工作汇报助手。根据用户指令改写给定的报告正文。"
        "只输出改写后的完整 Markdown 报告，不要解释过程、不要前后缀说明。"
        "保留真实事实，不要编造未出现的工作；除非指令明确要求，否则保持章节结构。"
        "不要自行增加「已完成 / 进行中」等状态分组小节；周报应是周维度总结，而非按天罗列。"
    ),
    "test": "你是连接测试助手。只回复两个字：成功",
}

# few-shot 参考样例（用户可在设置里改）：教模型「周总结」长什么样，而不是日记。
DEFAULT_WEEKLY_EXAMPLE = """# 工作周报 · 2026-01-05 ~ 2026-01-11

**概览**：12 个提交 · 覆盖 3 个项目 · 完成 3 项待办

## 本周工作
**日迹桌面端**
- 完成文件库 2.0：双视图、全局上传进度、跨设备同步与分享签名链接
- 主包体积通过路由级代码分割从 919KB 降到 205KB
- 修复打包依赖与提醒弹窗焦点问题，桌面版 AI 模型可用

**灵藤元境**
- 审核链路加固：溯源、缩略图、机审配置与 Docker 卷持久化

**数字花艺**
- 调整 OSS 下载链接策略：匿名可访问 / 凭证访问需登录

## 完成待办
- 灵藤元境二期：开发审核功能

## 运行与风险
期间无故障事件，核心站点近 24h 在线率 100%。
"""


def _clamp_cfg_num(value, lo, hi, default):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def llm_params(cfg: dict) -> dict:
    """从设置里取可调调用参数（带默认与钳制）。

    timeout 不按设置一刀切：max_tokens 很大时（如小说 gen_bible/写章 131072）
    30s 读超时会在输出中途掐断，整批作废——按输出额度抬高，上限 300s。"""
    cfg = cfg or {}
    mt = int(_clamp_cfg_num(cfg.get("max_tokens"), 256, 10 ** 9, 4096))
    # 超时只保留下限，不设上限：大输出（整包设定/写章）需要跑多久由用户定
    timeout = max(5, int(_clamp_cfg_num(cfg.get("timeout_sec"), 5, 10 ** 9,
                                        LLM_TIMEOUT)))
    # 大输出再抬高一档：避免 max_tokens 很大但 timeout 还是默认小值时被掐断
    if mt >= 8000:
        timeout = max(timeout, 30 + mt // 400)
    return {
        "temperature": _clamp_cfg_num(cfg.get("temperature"), 0.0, 1.5, 0.3),
        "max_tokens": mt,
        "timeout": timeout,
    }


def build_system(kind: str, cfg: dict) -> str:
    """按场景 + 用户画像拼 system prompt。kind: weekly|refine|test。"""
    cfg = cfg or {}
    parts = [_SYSTEM_BASE.get(kind, _SYSTEM_BASE["weekly"])]
    role = str(cfg.get("persona_role") or "").strip()[:80]
    audience = str(cfg.get("persona_audience") or "").strip()[:80]
    style = str(cfg.get("persona_style") or "").strip()[:200]
    if role:
        parts.append(f"作者角色：{role}")
    if audience:
        parts.append(f"汇报对象：{audience}")
    if style:
        parts.append(f"文风要求：{style}")
    extra = str(cfg.get("system_extra") or "").strip()[:2000]
    if extra:
        parts.append(f"附加要求：{extra}")
    if kind != "test":
        parts.append(HARD_RULE)
    return "\n".join(parts)


def strip_code_fence(text: str) -> str:
    """稳妥剥掉模型包的 ```markdown 围栏（不能用 str.strip('`')，会啃掉正文反引号）。"""
    text = (text or "").strip()
    m = re.match(r"^```([A-Za-z0-9_+-]*)[ \t]*\r?\n", text)
    if not m:
        return text
    body = text[m.end():]
    # 只剥最后一处闭合围栏，避免正文里的 ``` 被误伤
    end = body.rfind("```")
    if end >= 0:
        body = body[:end]
    return body.strip("\r\n").strip()


def keeps_report_structure(template: str, result: str) -> bool:
    """润色结果必须保住模板骨架：H1 + 足够多的 ## 章节，且不能短得离谱。

    同时拒绝「自创状态小节」：模板没有的 ##（如 已完成 / 进行中 / 下周计划）
    出现且原章节标题大量丢失时，视为跑偏。"""
    if not result or not result.strip():
        return False
    t = (template or "").strip()
    r = result.strip()
    if not t:
        return len(r) >= 20
    t_h1 = re.search(r"^#\s+(.+)$", t, re.M)
    if t_h1:
        title = t_h1.group(1).strip()
        # 标题允许改写措辞，但日期/主关键词应还在
        date_m = re.search(r"\d{4}-\d{2}-\d{2}", title)
        if date_m and date_m.group(0) not in r:
            return False
        if not date_m and title and title not in r and len(title) >= 4:
            # 主标题完全消失且无日期锚点 → 大概率跑偏
            head = r.splitlines()[0] if r.splitlines() else ""
            if not head.startswith("#"):
                return False
    t_secs = re.findall(r"^##\s+(.+)$", t, re.M)
    r_secs = re.findall(r"^##\s+(.+)$", r, re.M)
    if t_secs:
        # 必须仍是行首标题（##~######）：粘在上一行行尾的「假标题」不算保留
        r_heads = [m.group(1) for m in re.finditer(r"^#{2,6}\s+(.+)$", r, re.M)]
        kept = sum(1 for s in t_secs
                   if s.strip() and any(s.strip() in h for h in r_heads))
        need = max(1, int(len(t_secs) * 0.7))
        if kept < need:
            return False
        # 禁止自创状态分组小节：模板 ## 都不在结果里，却冒出新的 ##
        if r_secs and kept < len(t_secs):
            invented = [s for s in r_secs if s.strip() and not any(
                s.strip() in th or th.strip() in s for th in t_secs if th.strip())]
            # 允许改写标题措辞；但「模板标题几乎全丢 + 大量新小节」判跑偏
            if len(invented) >= max(2, len(r_secs) - kept) and kept < len(t_secs) * 0.5:
                return False
        # 周报禁止变回「按天日记」：结果冒出日期小节而模板没有
        t_has_dates = any(re.search(r"\d{4}-\d{2}-\d{2}", s) for s in t_secs)
        if not t_has_dates:
            day_secs = [s for s in r_secs if re.search(r"\d{1,2}月\d{1,2}日|周[一二三四五六日]", s)]
            if len(day_secs) >= 3:
                return False
    if len(r) < max(40, int(len(t) * 0.25)):
        return False
    return True


def _retryable(err: Exception) -> bool:
    if isinstance(err, urllib.error.HTTPError):
        return err.code in (408, 425, 429, 500, 502, 503, 504)
    if isinstance(err, (TimeoutError, ConnectionError, urllib.error.URLError)):
        return True
    msg = str(err).lower()
    return "timed out" in msg or "timeout" in msg or "temporarily" in msg


def _http_body(err: Exception) -> str:
    """读 HTTPError 的错误体（只读一次并缓存：诊断与钳位都要用）。"""
    cached = getattr(err, "_dsh_body", None)
    if cached is not None:
        return cached
    try:
        body = err.read().decode("utf-8", "replace").strip()
    except Exception:   # noqa: BLE001 - 体已读走就只报状态码
        body = ""
    try:
        err._dsh_body = body
    except Exception:   # noqa: BLE001
        pass
    return body


def _max_tokens_cap(err: Exception):
    """provider 报「max_tokens 超限」时抠出它允许的输出上限；否则 None。

    动作额度有硬下限（如 16000），小输出上限的模型会一直被拒——与其让用户
    「调小再试」（调小也会被下限抬回去），不如直接按 provider 的上限钳位重试。"""
    if not isinstance(err, urllib.error.HTTPError) or err.code != 400:
        return None
    m = re.search(r"max_tokens is too large.*?at most (\d+)", _http_body(err))
    return int(m.group(1)) if m else None


def _error_text(err: Exception) -> str:
    """调用失败 → 人话：HTTP 状态码没有诊断价值，要把 provider 的错误体带出来。"""
    if not isinstance(err, urllib.error.HTTPError):
        return str(err) or type(err).__name__
    body = _http_body(err)
    m = re.search(r"max_tokens is too large.*?at most (\d+)", body)
    if m:
        return (f"Max Tokens 超出该模型的输出上限（最多 {m.group(1)}）："
                "请到 设置 → AI 设置 调小后重试")
    if body:
        return f"HTTP {err.code}：{body[:400]}"
    return f"HTTP {err.code}: {err}"


# ---------- 思考参数形态（按厂商） ----------
# 两家官方文档口径（都很像，但「回传 reasoning_content」的触发条件不同）：
#  小米 MiMo：thinking.type = enabled|disabled（默认开，但要开就显式发）；
#    **带 tool_calls 的 assistant 消息**必须回传 reasoning_content，否则 400。
#  DeepSeek：同一个 thinking.type 开关 + `reasoning_effort` = low|high|max（默认 high，
#    映射表 minimal/low→low、medium/high→high、xhigh/ultra/max→max）；
#    **只要请求带了 tools**，后续所有请求的 assistant 都必须回传 reasoning_content
#    （哪怕那一轮没有真的工具调用），否则 400。
#  两家都：思考开启时 temperature 不生效（MiMo 强制 1.0/0.95；DeepSeek 直接忽略
#  temperature/presence/frequency，top_p 只在思考下生效且下限 0.95）。
_THINK_SPECS = {
    "mimo": {"explicit_enable": True, "echo_scope": "calls"},
    "deepseek": {"explicit_enable": True, "echo_scope": "tools",
                 "effort_levels": ("low", "high", "max")},
}
_MIMO_HOSTS = ("xiaomimimo.com",)
_DEEPSEEK_HOSTS = ("api.deepseek.com",)


def think_spec(cfg: dict) -> dict:
    """当前连接用的思考参数形态；没覆盖的厂商返回 {}（沿用老行为）。

    以 provider 为准，域名兜底——自定义连接填了对应厂家的地址也算数。"""
    cfg = cfg or {}
    base = str(cfg.get("base_url") or "").lower()
    prov = str(cfg.get("provider") or "")
    if prov == "mimo" or any(h in base for h in _MIMO_HOSTS):
        return _THINK_SPECS["mimo"]
    if prov == "deepseek" or any(h in base for h in _DEEPSEEK_HOSTS):
        return _THINK_SPECS["deepseek"]
    return {}


def should_echo_reasoning(cfg: dict, tools_present: bool,
                          has_tool_calls: bool) -> bool:
    """这条 assistant 消息要不要把思考回传成 reasoning_content。

    只有能力表里的厂商才需要，而且触发条件不同：
    MiMo 看「这条消息有没有 tool_calls」；DeepSeek 看「请求里有没有 tools」。"""
    scope = think_spec(cfg).get("echo_scope")
    if scope == "calls":
        return bool(has_tool_calls)
    if scope == "tools":
        return bool(tools_present)
    return False


# ---------- 结构化输出（JSON 模式）----------
# MiMo / DeepSeek / OpenAI 等官方支持 response_format={"type":"json_object"}：
# 它只保证「语法合法的 JSON」，字段结构仍靠提示词（我们的 JSON 动作提示词
# 都写了「只输出 JSON」＋字段表）。不支持的网关会 400——拒过一次就记住，
# 别再每次都发（否则每次 JSON 调用都要白跑一趟重试）。
_JSON_MODE_PROVIDERS = ("mimo", "deepseek", "openai", "zhipu", "qwen",
                        "moonshot", "siliconflow")
_JSON_MODE_REJECTED: set = set()      # {(base_url, model)}


def json_mode_supported(cfg: dict, model: str = "") -> bool:
    cfg = cfg or {}
    base = str(cfg.get("base_url") or "")
    prov = str(cfg.get("provider") or "")
    if prov not in _JSON_MODE_PROVIDERS \
            and not any(h in base.lower()
                        for h in _MIMO_HOSTS + _DEEPSEEK_HOSTS):
        return False
    return (base.rstrip("/"), str(model or cfg.get("model") or "")) \
        not in _JSON_MODE_REJECTED


def _json_block(cfg: dict, model: str, want: bool) -> dict:
    """JSON 动作的请求参数：只给「结果会被 parse_json_block 解析」的调用。"""
    if want and json_mode_supported(cfg, model):
        return {"response_format": {"type": "json_object"}}
    return {}


def _ensure_json_word(messages: list) -> list:
    """DeepSeek 硬要求：开 JSON Output 时 prompt 里**必须出现 json 字样**。

    我们的动作提示词基本都写了「只输出 JSON」，但那是大写且靠人维护——
    这里兜一道：一条都没有就补一句 system 说明（顺带把「别加解释」讲清）。"""
    for m in messages or []:
        if isinstance(m, dict) and "json" in str(m.get("content") or "").lower():
            return messages
    note = "只输出一个 json 对象，不要任何解释文字或 Markdown 代码块。"
    out = [dict(m) if isinstance(m, dict) else m for m in (messages or [])]
    for m in out:
        if isinstance(m, dict) and m.get("role") == "system":
            m["content"] = str(m.get("content") or "") + "\n" + note
            return out
    out.append({"role": "system", "content": note})
    return out


# ---------- JSON 结构校验（可选依赖 jsonschema；缺包用内置子集） ----------
# 提示词的字段约束靠模型自觉，这里给「结果会被当 JSON 用」的动作补一道体检。
# **只做诊断**：不通过也照样返回数据（下游有自己的缺字段兜底），但会写日志，
# 并按文档建议把问题带进下一次重试提示。
_JSON_SCHEMAS = {
    "review": {"type": "object", "required": ["ok"],
               "properties": {"ok": {"type": "boolean"},
                              "misses": {"type": "array"}}},
    "archive": {"type": "object", "required": ["summary"],
                "properties": {"summary": {"type": "string"}}},
}

try:                                    # 有 jsonschema 就用它（更全）
    import jsonschema as _jsonschema
except ImportError:                     # noqa: BLE001 - 缺包走内置子集
    _jsonschema = None

_TYPES = {"object": dict, "array": list, "string": str,
          "number": (int, float), "integer": int, "boolean": bool}


def _validate_builtin(data, schema: dict, path: str = "") -> str:
    """内置子集校验：type / required / properties / items / enum。返回 '' 或问题描述。"""
    if not isinstance(schema, dict):
        return ""
    want = schema.get("type")
    if want:
        want_list = want if isinstance(want, list) else [want]
        ok = False
        for w in want_list:
            py = _TYPES.get(w)
            if py and isinstance(data, py) \
                    and not (w in ("number", "integer")
                             and isinstance(data, bool)):
                ok = True
            elif w == "null" and data is None:
                ok = True
        if not ok:
            return f"{path or '根'}：类型应为 {want_list}，实际 {type(data).__name__}"
    if "enum" in schema and data not in schema["enum"]:
        return f"{path or '根'}：取值不在 {schema['enum']} 内"
    if isinstance(data, dict):
        for key in schema.get("required") or []:
            if key not in data:
                return f"缺少字段 {path + '.' if path else ''}{key}"
        for key, sub in (schema.get("properties") or {}).items():
            if key in data:
                bad = _validate_builtin(data[key], sub, f"{path}.{key}" if path
                                        else key)
                if bad:
                    return bad
    if isinstance(data, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(data[:20]):
            bad = _validate_builtin(item, schema["items"], f"{path}[{i}]")
            if bad:
                return bad
    return ""


def validate_json(data, schema) -> str:
    """按 schema 校验（诊断用）。返回 '' 表示通过，否则是人话问题描述。"""
    if not schema:
        return ""
    if _jsonschema is not None:
        try:
            _jsonschema.validate(instance=data, schema=schema)
            return ""
        except Exception as e:                # noqa: BLE001 - ValidationError 等
            return str(e).split("\n")[0][:200]
    return _validate_builtin(data, schema)


def json_schema_for(action: str) -> dict:
    """动作 → JSON schema（没登记的动作返回 {}，即不校验）。"""
    return _JSON_SCHEMAS.get(str(action or ""), {})


def _thinking_block(cfg: dict) -> dict:
    """思考开关 → 请求参数（cfg["thinking"] is False → 关）。

    关：一律发 `thinking.type=disabled`（实测 MiMo 只认这一种关法，
    enable_thinking / reasoning_effort 都被忽略）。
    开：命中能力表的厂商显式发 enabled；其余厂商沿用「什么都不发」（吃各自默认）。"""
    if (cfg or {}).get("thinking") is False:
        return {"thinking": {"type": "disabled"}}
    if think_spec(cfg).get("explicit_enable"):
        return {"thinking": {"type": "enabled"}}
    return {}


def _echo_reasoning_once(body: dict) -> bool:
    """把 `reasoning` 补成接口要的 `reasoning_content`（最后一条 assistant）。

    回传要求是「有工具调用就必须带」——调用方拿不到思考时返回 False，
    由它决定改成关思考重试（保命，别整条链报 400）。"""
    msgs = body.get("messages")
    if not isinstance(msgs, list):
        return False
    for m in reversed(msgs):
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        if m.get("reasoning_content") or not m.get("reasoning"):
            return False
        m["reasoning_content"] = m["reasoning"]
        return True
    return False


def _open_chat(base: str, cfg: dict, body: dict, timeout: int):
    """POST /chat/completions。带 thinking 被 400 拒绝时去掉该字段重试一次——
    不同 provider 字段支持不同，不能让一个开关把整条调用链打死。"""
    def post(obj):
        req = urllib.request.Request(
            f"{base}/chat/completions", data=json.dumps(obj).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {cfg['api_key']}"})
        return urllib.request.urlopen(req, timeout=timeout)

    try:
        return post(body)
    except urllib.error.HTTPError as e:
        # 只在「可能与思考有关」时才读错误体：读一次就没了，而 _error_text 还要靠它
        # 做友好文案（Max Tokens 超限等），无关的 400 原样抛出去。
        spec = think_spec(cfg)
        if e.code != 400 or not ("thinking" in body
                                 or spec.get("echo_scope")
                                 or "response_format" in body):
            raise
        try:
            raw = e.read().decode("utf-8", "replace")
        except Exception:   # noqa: BLE001
            raw = ""
        try:
            e._dsh_body = raw        # 与 _http_body 的缓存约定对齐：上层照样能读到
        except Exception:   # noqa: BLE001
            pass
        # 网关不认 JSON 模式：记住它，去掉字段重试（下次这颗配置不再发）
        if "response_format" in body and ("response_format" in raw
                                          or "json_object" in raw):
            _JSON_MODE_REJECTED.add((base.rstrip("/"),
                                     str(body.get("model") or "")))
            logging.getLogger("vigil.llm").warning(
                "接口不认 response_format，已去掉该字段重试（之后不再发）")
            return post({k: v for k, v in body.items()
                         if k != "response_format"})
        # MiMo / DeepSeek 等：带工具调用的对话必须回传 reasoning_content，否则 400。
        # 我们回来的时候把思考存在 `reasoning` 上——就地补成接口要的字段再重试一次。
        if "reasoning_content" in raw:
            if _echo_reasoning_once(body):
                logging.getLogger("vigil.llm").warning(
                    "接口要求回传 reasoning_content（工具调用），已补齐后重试")
                return post(body)
            if "thinking" in body:
                # 拿不到思考（比如历史重建过）→ 这一轮关掉思考重试，别整条链挂掉
                logging.getLogger("vigil.llm").warning(
                    "拿不到 reasoning_content 可回传，本轮关闭思考重试")
                return post({k: v for k, v in body.items() if k != "thinking"})
        if "thinking" not in body or "thinking" not in raw:
            # 与 thinking 无关：原样抛出（错误体已缓存，文案不受影响）
            raise
        logging.getLogger("vigil.llm").warning(
            "接口不认 thinking 参数，已去掉该字段重试")
        return post({k: v for k, v in body.items() if k != "thinking"})


def _salvage_from_reasoning(reasoning: str) -> str:
    """思考里捞正文：有些模型把答案写进 reasoning_content，content 却是空。
    有 JSON 就抠 JSON，否则取最长非空段落。"""
    t = (reasoning or "").strip()
    if not t:
        return ""
    m = re.search(r"\{[\s\S]*\}", t)
    if m and len(m.group(0)) >= 20:
        return m.group(0)
    paras = [p.strip() for p in re.split(r"\n\s*\n", t) if p.strip()]
    if paras:
        return max(paras, key=len)
    return ""


def _note_llm_meta(meta, choice, data) -> None:
    """把 finish_reason / usage 回填给调用方（`meta` 可选出参）。

    `finish_reason == "length"` = 被输出上限截断：正文照样返回，但调用方
    必须能看出这是半成品——否则半截稿会静默当完整稿落库。"""
    if meta is None:
        return
    finish = (choice or {}).get("finish_reason")
    if finish:
        meta["finish_reason"] = finish
    meta["truncated"] = finish == "length"
    usage = (data or {}).get("usage")
    if isinstance(usage, dict) and usage:
        meta["usage"] = usage


def llm_call(messages: list, cfg: dict, *, temperature=None, max_tokens=None,
             meta: dict | None = None, json_mode: bool = False) -> tuple:
    """统一 OpenAI 兼容调用。返回 (文本|None, 错误|None)。瞬时失败自动重试一次。

    `meta` 为可选出参：回填 finish_reason / truncated / usage（截断检测与
    用量统计用），不改返回值形状，老调用方零改动。
    `json_mode`：结果会被当 JSON 解析的调用（细纲卡/存档/评审/总纲…）传 True，
    支持该能力的厂商会带上 response_format=json_object（语法必合法），
    只靠提示词约束字段结构。"""
    if not (cfg and cfg.get("api_key")):
        return None, "未配置 API Key"
    base = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    model = cfg.get("model") or "gpt-4o-mini"
    params = llm_params(cfg)
    if temperature is not None:
        params["temperature"] = _clamp_cfg_num(temperature, 0.0, 1.5, params["temperature"])
    if max_tokens is not None:
        params["max_tokens"] = int(_clamp_cfg_num(max_tokens, 256, 10 ** 9, params["max_tokens"]))
    jb = _json_block(cfg, model, json_mode)
    if jb:
        # DeepSeek 硬要求：prompt 必须出现 json 字样，否则 JSON Output 会被拒
        messages = _ensure_json_word(messages)
    body = {
        "model": model,
        "messages": messages,
        "temperature": params["temperature"],
        "max_tokens": params["max_tokens"],
        **_thinking_block(cfg),
        **jb,
    }
    t0 = time.monotonic()
    log.info("llm_call 请求 model=%s temp=%s max_tokens=%s %s",
             model, body["temperature"], body["max_tokens"],
             _msgs_brief(messages))
    last_err = None
    for attempt in range(2):
        try:
            with _open_chat(base, cfg, body, params["timeout"]) as resp:
                data = json.loads(resp.read(2_000_000).decode("utf-8"))
            choice = (data.get("choices") or [{}])[0]
            _note_llm_meta(meta, choice, data)
            text = choice.get("message", {}).get("content")
            if not text:
                # 有些模型答案写在 reasoning 里、content 为空——先捞再谈重试
                reasoning = (data.get("choices") or [{}])[0].get(
                    "message", {}).get("reasoning_content") or ""
                salvaged = _salvage_from_reasoning(reasoning)
                if salvaged:
                    log.info("llm_call 完成（思考中捞稿）耗时%.1fs 正文%d字",
                             time.monotonic() - t0, len(salvaged))
                    return strip_code_fence(salvaged), None
                if jb:
                    # DeepSeek 的 JSON Output 有概率返回空 content（官方已知问题，
                    # 正在优化）：去掉 JSON 模式重试一次，别在这条路上死磕
                    log.warning("llm_call JSON 模式返回空 content，"
                                "去掉 response_format 重试")
                    t3, e3 = llm_call(messages, cfg, temperature=temperature,
                                      max_tokens=max_tokens, meta=meta)
                    if t3:
                        return t3, None
                    last_err = last_err or RuntimeError(e3 or "空正文")
                # 只吐思考/空正文：关思考重试一次（思考会吃光 max_tokens）
                if not (cfg or {}).get("thinking") is False:
                    log.warning("llm_call 空正文，关思考重试（思考 %d 字）",
                                len(reasoning or ""))
                    t2, e2 = llm_call(
                        messages, {**(cfg or {}), "thinking": False},
                        temperature=temperature, max_tokens=max_tokens, meta=meta)
                    if t2:
                        return t2, None
                    return None, e2 or "LLM 返回为空"
                log.warning("llm_call 完成 耗时%.1fs：LLM 返回为空",
                            time.monotonic() - t0)
                return None, "LLM 返回为空"
            log.info("llm_call 完成 耗时%.1fs 正文%d字",
                     time.monotonic() - t0, len(text))
            return strip_code_fence(text), None
        except Exception as e:
            last_err = e
            log.warning("llm_call 异常（第 %d 次）%s：%s",
                        attempt + 1, type(e).__name__, e)
            if attempt == 0:
                cap = _max_tokens_cap(e)
                if cap and cap < int(body.get("max_tokens") or 0):
                    log.warning("llm_call max_tokens=%s 超出模型上限，"
                                "钳位到 %d 重试", body.get("max_tokens"), cap)
                    body["max_tokens"] = cap
                    continue
                if _retryable(e):
                    time.sleep(0.8)
                    continue
            break
    log.warning("llm_call 失败 耗时%.1fs：%s",
                time.monotonic() - t0, _error_text(last_err) if last_err else "-")
    return None, _error_text(last_err) if last_err else "LLM 调用失败"


def llm_tool_turn(messages: list, cfg: dict, *, tools: list,
                  temperature=None, max_tokens=None, on_content=None,
                  on_reasoning=None, meta: dict | None = None) -> tuple:
    """带 tools 的单轮调用：内部走 SSE 流式。

    非流式要等整段产出生成完才回包——bible/细纲这类上万 token 的大 JSON
    必然撞 socket 读超时（实测 bible_from_synopsis 93s 超时）；流式边生成
    边收，超时只约束相邻块间隔。
    on_reasoning(累计思考) 逐块回调（思考实时可见，别让界面像卡死）。
    返回 (message | None, 错误 | None)；message 为 OpenAI 兼容
    {"role":"assistant","content":str|None,"tool_calls":[...]}。
    tools 为空时退化为普通 llm_call（只回 content），调用方零分支。"""
    if not tools:
        text, err = llm_call(messages, cfg, temperature=temperature,
                             max_tokens=max_tokens, meta=meta)
        if err:
            return None, err
        return {"role": "assistant", "content": text or ""}, None
    if not (cfg and cfg.get("api_key")):
        return None, "未配置 API Key"
    base = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    model = cfg.get("model") or "gpt-4o-mini"
    params = llm_params(cfg)
    if temperature is not None:
        params["temperature"] = _clamp_cfg_num(temperature, 0.0, 1.5, params["temperature"])
    if max_tokens is not None:
        params["max_tokens"] = int(_clamp_cfg_num(max_tokens, 256, 10 ** 9, params["max_tokens"]))
    body = {
        "model": model,
        "messages": messages,
        "temperature": params["temperature"],
        "max_tokens": params["max_tokens"],
        "stream": True,
        "tools": tools,
        "tool_choice": "auto",
        **_thinking_block(cfg),
    }
    t0 = time.monotonic()
    log.info("llm_tool_turn 请求 model=%s temp=%s max_tokens=%s tools=[%s] %s",
             model, body["temperature"], body["max_tokens"],
             _tools_brief(tools), _msgs_brief(messages))
    last_err = None
    for attempt in range(2):
        try:
            content_parts: list = []
            reason_parts: list = []
            tool_acc: dict = {}
            finish_reason = None      # 撞输出上限时是 "length"：参数的 JSON 会被切断
            with _open_chat(base, cfg, body, params["timeout"]) as resp:
                for raw in resp:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        data = json.loads(chunk)
                    except ValueError:
                        continue
                    choice = (data.get("choices") or [{}])[0]
                    delta = choice.get("delta") or {}
                    if choice.get("finish_reason"):
                        finish_reason = choice["finish_reason"]
                    if delta.get("reasoning_content"):
                        reason_parts.append(delta["reasoning_content"])
                        if on_reasoning:
                            try:
                                on_reasoning("".join(reason_parts))
                            except Exception:   # noqa: BLE001
                                pass
                    content = delta.get("content") or delta.get("text")
                    if content:
                        content_parts.append(content)
                        if on_content:
                            try:
                                on_content("".join(content_parts))
                            except Exception:   # noqa: BLE001
                                pass
                    # 流式 tool_calls：按 index 聚合 id/name/arguments 片段
                    for tc in (delta.get("tool_calls") or []):
                        if not isinstance(tc, dict):
                            continue
                        try:
                            idx = int(tc.get("index"))
                        except (TypeError, ValueError):
                            idx = 0
                        acc = tool_acc.setdefault(idx, {
                            "id": "", "type": "function",
                            "function": {"name": "", "arguments": ""}})
                        if tc.get("id"):
                            acc["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            acc["function"]["name"] += fn["name"]
                        if fn.get("arguments"):
                            acc["function"]["arguments"] += fn["arguments"]
            tool_calls = []
            for k in sorted(tool_acc):
                acc = tool_acc[k]
                if acc["function"].get("name"):
                    if not acc.get("id"):
                        acc["id"] = f"call_{k}"
                    tool_calls.append(acc)
            reasoning = "".join(reason_parts)
            content = strip_code_fence("".join(content_parts))
            msg: dict = {"role": "assistant", "content": content or ""}
            if tool_calls:
                msg["tool_calls"] = tool_calls
            if reasoning:
                msg["reasoning"] = reasoning
                # MiMo（带 tool_calls 时）/ DeepSeek（请求带 tools 时）必须原样回传
                # reasoning_content，否则下一轮 400；缺了上下文也不完整
                if should_echo_reasoning(cfg or {}, bool(tools), bool(tool_calls)):
                    msg["reasoning_content"] = reasoning
            if tool_calls or content:
                log.info("llm_tool_turn 完成 耗时%.1fs 正文%d字 思考%d字 "
                         "tool_calls=%s",
                         time.monotonic() - t0, len(content),
                         len(reasoning),
                         ",".join(t["function"]["name"] for t in tool_calls) or "-")
                _note_llm_meta(meta, {"finish_reason": finish_reason}, None)
                return msg, None
            # 只吐思考没正文：关思考重试一次，与 llm_call 同款
            if reasoning and not (cfg or {}).get("thinking") is False:
                return llm_tool_turn(
                    messages, {**(cfg or {}), "thinking": False},
                    tools=tools, temperature=temperature,
                    max_tokens=max_tokens, on_content=on_content,
                    on_reasoning=on_reasoning)
            return None, "LLM 返回为空"
        except Exception as e:
            last_err = e
            log.warning("llm_tool_turn 异常（第 %d 次）%s：%s",
                        attempt + 1, type(e).__name__, e)
            if attempt == 0:
                cap = _max_tokens_cap(e)
                if cap and cap < int(body.get("max_tokens") or 0):
                    log.warning("llm_tool_turn max_tokens=%s 超出模型上限，"
                                "钳位到 %d 重试", body.get("max_tokens"), cap)
                    body["max_tokens"] = cap
                    continue
                if _retryable(e):
                    time.sleep(0.8)
                    continue
            break
    log.warning("llm_tool_turn 失败 耗时%.1fs：%s",
                time.monotonic() - t0,
                _error_text(last_err) if last_err else "-")
    return None, _error_text(last_err) if last_err else "LLM 调用失败"


def _few_shot_block(cfg: dict) -> str:
    """设置里的参考样例 → user 消息前缀（few-shot 比空描述有效得多）。

    未自定义时回落 DEFAULT_WEEKLY_EXAMPLE，让模型默认学会「周总结」而非日记。"""
    ex = str((cfg or {}).get("examples") or "").strip()[:8000]
    if not ex:
        ex = DEFAULT_WEEKLY_EXAMPLE.strip()
    if not ex:
        return ""
    return f"【参考范例（只学结构与语气，禁止照抄事实）】\n{ex}\n\n"


def _split_segments(md: str) -> list:
    """按 ## 切段；无正文段时返回整篇。"""
    lines = md.splitlines(keepends=True)
    segs, cur = [], []
    for line in lines:
        if line.startswith("## ") and cur and any(x.strip() for x in cur):
            segs.append("".join(cur))
            cur = [line]
        else:
            cur.append(line)
    if cur:
        segs.append("".join(cur))
    return segs or [md]


def _polish_once(md: str, system: str, cfg: dict, note: str = "") -> tuple:
    user = f"{_few_shot_block(cfg)}【当前报告】\n{md}{note}"
    return llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        cfg, temperature=_clamp_cfg_num(cfg.get("temperature"), 0.0, 1.5, 0.3),
    )


# 结构校验没过时追加的纠错提示，带它重试一次再失败才回落模板
_STRUCT_FIX_NOTE = (
    "\n\n【纠错】上一稿未通过结构校验：丢了模板的日期标题、## 章节或篇幅缩水太多。"
    "请重新输出完整 Markdown：原样保留模板的 H1 标题和全部 ## 章节标题，"
    "只润色章节内的文字。"
)


def llm_call_stream(messages: list, cfg: dict, *, temperature=None,
                    max_tokens=None, on_delta=None, _clamped=False,
                    meta: dict | None = None) -> tuple:
    """流式版 llm_call（SSE）。on_delta(累计正文, 累计思考) 逐块回调；
    思考内容取 reasoning_content 字段（DeepSeek-R1 等推理模型）。
    返回 (正文, 思考, 错误|None)；`meta` 可选回填 finish_reason/truncated。"""
    if not (cfg and cfg.get("api_key")):
        return "", "", "未配置 API Key"
    base = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    model = cfg.get("model") or "gpt-4o-mini"
    params = llm_params(cfg)
    if temperature is not None:
        params["temperature"] = _clamp_cfg_num(temperature, 0.0, 1.5, params["temperature"])
    body = {
        "model": model,
        "messages": messages,
        "temperature": params["temperature"],
        "max_tokens": int(_clamp_cfg_num(max_tokens, 256, 10 ** 9, params["max_tokens"])),
        "stream": True,
        **_thinking_block(cfg),
    }
    t0 = time.monotonic()
    log.info("llm_call_stream 请求 model=%s temp=%s max_tokens=%s %s",
             model, body["temperature"], body["max_tokens"],
             _msgs_brief(messages))
    text_parts: list[str] = []
    reason_parts: list[str] = []
    finish_reason = None
    try:
        with _open_chat(base, cfg, body, params["timeout"]) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    data = json.loads(chunk)
                except ValueError:
                    continue
                choice = (data.get("choices") or [{}])[0]
                delta = choice.get("delta") or {}
                if delta.get("reasoning_content"):
                    reason_parts.append(delta["reasoning_content"])
                # 兼容非标准接口：部分服务商把正文放在 delta.text
                content = delta.get("content") or delta.get("text")
                if content:
                    text_parts.append(content)
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
                if on_delta:
                    on_delta("".join(text_parts), "".join(reason_parts))
    except Exception as e:   # noqa: BLE001 - 中断也返回已收到的部分
        cap = _max_tokens_cap(e)
        if cap and not text_parts and not _clamped:
            log.warning("llm_call_stream max_tokens=%s 超出模型上限，"
                        "钳位到 %d 重试", body.get("max_tokens"), cap)
            return llm_call_stream(messages, cfg, temperature=temperature,
                                   max_tokens=cap, on_delta=on_delta,
                                   _clamped=True)
        log.warning("llm_call_stream 中断 耗时%.1fs 已收正文%d字：%s",
                    time.monotonic() - t0, len("".join(text_parts)), e)
        return "".join(text_parts), "".join(reason_parts), \
            _error_text(e) or "流式调用失败"
    text = "".join(text_parts)
    _note_llm_meta(meta, {"finish_reason": finish_reason}, None)
    if not text:
        reasoning = "".join(reason_parts)
        # 截断在思考上（finish_reason=length）：思考只写了个开头，是半成品，
        # 不能当正文捞（曾把「思考中」捞成正文）——交给下面的耗尽诊断报错
        salvaged = ("" if finish_reason == "length"
                    else _salvage_from_reasoning(reasoning))
        if salvaged:
            return salvaged, reasoning, None
        # 只吐思考没正文：多半是思考吃光了 max_tokens——关思考重试一次
        if reasoning and not (cfg or {}).get("thinking") is False:
            retry_cfg = {**(cfg or {}), "thinking": False}
            t2, r2, e2 = llm_call_stream(
                messages, retry_cfg, temperature=temperature,
                max_tokens=max_tokens, on_delta=on_delta)
            if t2:
                return t2, reasoning + r2, None
            # 重试也空：保留首版思考原文——拼接重试残渣会让诊断里的
            # 「思考 N 字」失真（且重试响应往往同样被截断）
        if reasoning:
            return "", reasoning, (
                f"模型只输出了思考内容（{len(reasoning)} 字）没有正文——"
                "通常是输出上限被推理耗尽：请到 设置 → AI 设置 调大 Max Tokens，"
                "或关闭深度思考/换非推理模型")
        if finish_reason == "length":
            return "", reasoning, "输出被截断（finish_reason=length）且无正文：请调大 Max Tokens"
        log.warning("llm_call_stream 完成 耗时%.1fs：LLM 返回为空",
                    time.monotonic() - t0)
        return "", reasoning, "LLM 返回为空（接口未返回正文，请检查模型名是否正确）"
    log.info("llm_call_stream 完成 耗时%.1fs 正文%d字 思考%d字 finish=%s",
             time.monotonic() - t0, len(text), len("".join(reason_parts)),
             finish_reason or "-")
    return text, "".join(reason_parts), None


def llm_polish(md: str, cfg: dict, kind: str = "weekly") -> tuple:
    """润色报告。返回 (润色结果|None, 错误|None)；未启用时 (None, None)。
    结构校验没过会带纠错提示重试一次，仍失败返回 (None, 错误) 让调用方回落模板。"""
    if not (cfg and cfg.get("enabled") and cfg.get("api_key")):
        return None, None
    if kind == "daily":
        return None, None  # 日报固定走模板，不进 LLM
    system = build_system(kind if kind in _SYSTEM_BASE else "weekly", cfg)
    # 分段润色：周报按 ## 拆开，单段失败保留原文，整体更稳
    if cfg.get("segmented") and kind == "weekly" and len(md) > 1200:
        segs = _split_segments(md)
        if len(segs) >= 3:
            out_parts, any_ok, first_err = [], False, None
            for seg in segs:
                polished, err = _polish_once(seg, system, cfg)
                if polished and keeps_report_structure(seg, polished):
                    out_parts.append(polished)
                    any_ok = True
                else:
                    first_err = first_err or err
                    out_parts.append(seg)
            if any_ok:
                # 每段已被 strip 掉尾换行，必须补分隔再拼，否则下一段的 ##
                # 粘在上一行行尾，Markdown 不再当标题，内容会塌进上一个标题里
                return "\n\n".join(p.strip() for p in out_parts), None
            return None, first_err or "分段润色均未通过结构校验"
    text, err = _polish_once(md, system, cfg)
    if err or not text:
        return None, err
    if keeps_report_structure(md, text):
        return text, None
    retry, rerr = _polish_once(md, system, cfg, note=_STRUCT_FIX_NOTE)
    if retry and keeps_report_structure(md, retry):
        return retry, None
    return None, rerr or "两次润色均未通过结构校验"


def llm_test(cfg: dict) -> tuple:
    """测试模型连通性。返回 (回复|None, 错误|None)。"""
    system = build_system("test", cfg)
    return llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": "连接测试：请只回复两个字：成功"}],
        {**cfg, "enabled": True}, temperature=0.0, max_tokens=32,
    )


REFINE_PRESETS = {
    "compress": "压缩篇幅，保留关键结论与数据，去掉重复表述，仍保持章节结构。",
    "impact": "补强成果与影响：量化结果、突出推进与交付，语气专业不浮夸。",
    "split": "按「研发 / 协作 / 问题与风险」重组内容，便于向上汇报。",
    "polish": "通顺润色，修正口语与错别字，保持全部事实，不编造。",
}


def llm_refine(md: str, instruction: str, cfg: dict, history: list = None) -> tuple:
    """对话式精修报告。history: [{role, content}]；返回 (结果|None, 错误|None)。"""
    if not (cfg and cfg.get("enabled") and cfg.get("api_key")):
        return None, "未配置可用的 LLM，请到设置 → LLM 润色填写"
    if not (instruction or "").strip():
        return None, "请填写精修要求"
    system = build_system("refine", cfg)
    messages = [{"role": "system", "content": system}]
    for h in (history or [])[-6:]:
        role = "assistant" if h.get("role") == "assistant" else "user"
        content = str(h.get("content") or "")[:8000]
        if content:
            messages.append({"role": role, "content": content})
    body = f"{_few_shot_block(cfg)}【当前报告】\n{md}\n\n【精修要求】\n{instruction.strip()}"
    messages.append({"role": "user", "content": body})
    # 精修预设允许改结构（如「拆结构」），温度略高一点
    text, err = llm_call(messages, cfg, temperature=0.35)
    if err:
        return None, err
    text = (text or "").strip()
    if not text:
        return None, "LLM 返回为空"
    return text, None


def generate(storage, kind: str, period: str, save: bool = True,
             use_llm=None) -> dict:
    """生成报告（kind: daily|weekly，period: 日期/周一日期）。

    返回 {md, template_md, source, llm_error}。
    - template_md：模板原文，供前端 Diff 对比；
    - source：template | llm；结构校验失败自动回落 template；
    - save=False 时不落库（预览确认流）。
    - 日报（daily）固定走模板，不进 LLM；润色只用于周报。

    use_llm：None 跟随设置里的 llm.enabled；False 本次强制不用润色；
    True 在已配置 api_key 时尝试润色。
    """
    template_md = build_daily(storage, period) if kind == "daily" else \
        build_weekly(storage, datetime.date.fromisoformat(period))
    md = template_md
    source = "template"
    err = None
    from .settings_contract import llm_config
    cfg = llm_config(storage, "report")
    if use_llm is False:
        cfg["enabled"] = False
    elif use_llm is True:
        cfg["enabled"] = True
    if kind == "daily":
        cfg["enabled"] = False  # 日报固定走模板，不进 LLM
    if cfg.get("enabled") and cfg.get("api_key"):
        polished, err = llm_polish(template_md, cfg, kind=kind)
        if polished and keeps_report_structure(template_md, polished):
            md, source = polished, "llm"
        else:
            err = err or "LLM 输出未通过结构校验，已使用模板"
            print(f"[vigil] LLM 润色失败，使用模板文本：{err}")
    if save:
        storage.save_report(kind, period, md)
    return {"md": md, "template_md": template_md, "source": source,
            "llm_error": err}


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
    title = "工作日报" if kind == "daily" else "工作周报"
    sub = "今日工作记录汇总" if kind == "daily" else "本周工作记录汇总"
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
