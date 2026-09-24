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
import json
import os
import re
import subprocess
import time
import traceback
import urllib.error
import urllib.request

GIT_FIELD_SEP = "\x1f"      # git log 字段分隔
GIT_RECORD_SEP = "\x1e"     # git log 记录分隔
LLM_TIMEOUT = 30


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
    fmt = "%x1e%H%x1f%aI%x1f%s%x1f%an%x1f%ae"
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
    if since_ms > 0:  # 增量：只取上次同步之后的提交（去重靠 ref 唯一索引）
        since = datetime.datetime.fromtimestamp(since_ms / 1000).date()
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
    now_ms = int(datetime.datetime.now().timestamp() * 1000)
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
                                    detail=f"{dt.astimezone().strftime('%H:%M')} · {ref[:8]}",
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

def _entry_line(e: dict) -> str:
    name = e.get("project_name")
    prefix = f"**{name}**：" if name else ""
    detail = f" `{e['detail']}`" if e.get("detail") else ""
    return f"- {prefix}{e['content']}{detail}"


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
    """区间内完成的待办，写入日报/周报。"""
    import datetime as _dt
    end_day = end_day or start_day
    s = _dt.datetime.strptime(start_day, "%Y-%m-%d")
    e = _dt.datetime.strptime(end_day, "%Y-%m-%d") + _dt.timedelta(days=1)
    start_ms = int(s.timestamp() * 1000)
    end_ms = int(e.timestamp() * 1000)
    todos = storage.completed_todos_between(start_ms, end_ms)
    if not todos:
        return ""
    lines = ["## 完成待办"]
    for t in todos:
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
    lines.append(f"> 共完成 {len(todos)} 项待办")
    return "\n".join(lines) + "\n"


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
    mon = _monitor_section(storage, day, day)
    if mon:
        lines += ["", mon]
    return "\n".join(lines).strip() + "\n"


def build_weekly(storage, start: datetime.date, template: str = None) -> str:
    """start 为周一。支持模板占位符：{{range}} {{overview}} {{days}} {{monitor}}。
    template 为空时回落到设置里保存的 weekly_template，再回落到内置模板。"""
    end = start + datetime.timedelta(days=6)
    s_day, e_day = day_str(start), day_str(end)
    entries = storage.report_entries(start_day=s_day, end_day=e_day)

    n_git = sum(1 for e in entries if e["source"] == "git")
    n_manual = sum(1 for e in entries if e["source"] == "manual")
    n_todo_e = sum(1 for e in entries if e["source"] == "todo")
    proj_ids = {e["project_id"] for e in entries if e["project_id"] and e["source"] == "git"}
    todos = storage.completed_todos_between(
        int(datetime.datetime.strptime(s_day, "%Y-%m-%d").timestamp() * 1000),
        int((datetime.datetime.strptime(e_day, "%Y-%m-%d") +
             datetime.timedelta(days=1)).timestamp() * 1000))
    overview = (f"{n_manual} 条工作记录 · {n_git} 个提交 · 覆盖 {len(proj_ids)} 个项目"
                + (f" · 完成 {len(todos) + n_todo_e} 项待办" if (todos or n_todo_e) else ""))

    day_lines = []
    if entries:
        by_day = {}
        for e in entries:
            # 待办自动条目不进逐日「工作记录」列表，只进完成待办段
            if e["source"] == "todo":
                continue
            by_day.setdefault(e["day"], []).append(e)
        for i in range(7):
            d = start + datetime.timedelta(days=i)
            d_s = day_str(d)
            items = by_day.get(d_s)
            if not items:
                continue
            weekday = "一二三四五六日"[d.weekday()]
            day_lines.append(f"## {d_s} 周{weekday}")
            day_lines += [_entry_line(e) for e in items]
            day_lines.append("")
    else:
        day_lines.append("本周暂无记录。")
    days_md = "\n".join(day_lines).strip()
    todo_sec = _completed_todos_section(storage, s_day, e_day)
    if todo_sec:
        days_md = (days_md + "\n\n" + todo_sec.strip()).strip()
    mon = _monitor_section(storage, s_day, e_day)

    tpl = (template or "").strip() or str(
        report_settings(storage).get("weekly_template") or "").strip() \
        or DEFAULT_WEEKLY_TEMPLATE
    out = (tpl
           .replace("{{range}}", f"{s_day} ~ {e_day}")
           .replace("{{overview}}", overview)
           .replace("{{days}}", days_md)
           .replace("{{monitor}}", (mon or "").strip()))
    # 模板里没写占位符的章节自动补在末尾，避免丢数据
    if "{{days}}" not in tpl:
        out += "\n\n" + days_md
    if "{{monitor}}" not in tpl and mon:
        out += "\n\n" + mon.strip()
    return out.strip() + "\n"


DEFAULT_WEEKLY_TEMPLATE = """# 工作周报 · {{range}}

**概览**：{{overview}}

{{days}}

{{monitor}}"""


# ---------- LLM 多厂商接入（OpenAI 兼容协议） ----------

LLM_PROVIDERS = {
    "deepseek": {"label": "DeepSeek", "base_url": "https://api.deepseek.com",
                 "model": "deepseek-chat"},
    "zhipu": {"label": "智谱 GLM", "base_url": "https://open.bigmodel.cn/api/paas/v4",
              "model": "glm-4-flash"},
    "qwen": {"label": "通义千问", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
             "model": "qwen-plus"},
    "mimo": {"label": "小米 MiMo", "base_url": "https://api.xiaomimimo.com/v1",
             "model": "MiMo-7B-RL"},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1",
               "model": "gpt-4o-mini"},
    "moonshot": {"label": "Kimi（月之暗面）", "base_url": "https://api.moonshot.cn/v1",
                 "model": "moonshot-v1-8k"},
    "doubao": {"label": "豆包（火山方舟）", "base_url": "https://ark.cn-beijing.volces.com/api/v3",
               "model": ""},
    "openrouter": {"label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1",
                   "model": ""},
    "siliconflow": {"label": "硅基流动", "base_url": "https://api.siliconflow.cn/v1",
                    "model": ""},
    "custom": {"label": "自定义（OpenAI 兼容）", "base_url": "", "model": ""},
}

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
        "你是工作汇报助手。把给定的周报草稿改写成结构清晰、便于向上汇报的中文周报。"
        "保持模板章节骨架与全部事实；同一天的零散条目可合并归纳，但不得新增事实。"
        "不要输出模板与素材里没有的板块（例如「下周计划」「本周目标」），"
        "素材没写的部分不要发明小节，宁可不写。"
        "只输出完整 Markdown 正文，不要解释过程。"
    ),
    "refine": (
        "你是日迹 Daymark 的工作汇报助手。根据用户指令改写给定的报告正文。"
        "只输出改写后的完整 Markdown 报告，不要解释过程、不要前后缀说明。"
        "保留真实事实，不要编造未出现的工作；除非指令明确要求，否则保持章节结构。"
    ),
    "test": "你是连接测试助手。只回复两个字：成功",
}


def _clamp_cfg_num(value, lo, hi, default):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def llm_params(cfg: dict) -> dict:
    """从设置里取可调调用参数（带默认与钳制）。"""
    cfg = cfg or {}
    return {
        "temperature": _clamp_cfg_num(cfg.get("temperature"), 0.0, 1.5, 0.3),
        "max_tokens": int(_clamp_cfg_num(cfg.get("max_tokens"), 256, 16000, 4096)),
        "timeout": int(_clamp_cfg_num(cfg.get("timeout_sec"), 5, 120, LLM_TIMEOUT)),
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
    """润色结果必须保住模板骨架：H1 + 足够多的 ## 章节，且不能短得离谱。"""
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
    if t_secs:
        # 必须仍是行首标题（##~######）：粘在上一行行尾的「假标题」不算保留
        r_heads = [m.group(1) for m in re.finditer(r"^#{2,6}\s+(.+)$", r, re.M)]
        kept = sum(1 for s in t_secs
                   if s.strip() and any(s.strip() in h for h in r_heads))
        need = max(1, int(len(t_secs) * 0.7))
        if kept < need:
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


def llm_call(messages: list, cfg: dict, *, temperature=None, max_tokens=None) -> tuple:
    """统一 OpenAI 兼容调用。返回 (文本|None, 错误|None)。瞬时失败自动重试一次。"""
    if not (cfg and cfg.get("api_key")):
        return None, "未配置 API Key"
    base = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    model = cfg.get("model") or "gpt-4o-mini"
    params = llm_params(cfg)
    if temperature is not None:
        params["temperature"] = _clamp_cfg_num(temperature, 0.0, 1.5, params["temperature"])
    if max_tokens is not None:
        params["max_tokens"] = int(_clamp_cfg_num(max_tokens, 256, 16000, params["max_tokens"]))
    payload = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": params["temperature"],
        "max_tokens": params["max_tokens"],
    }).encode("utf-8")
    last_err = None
    for attempt in range(2):
        req = urllib.request.Request(
            f"{base}/chat/completions", data=payload, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {cfg['api_key']}"})
        try:
            with urllib.request.urlopen(req, timeout=params["timeout"]) as resp:
                data = json.loads(resp.read(2_000_000).decode("utf-8"))
            text = (data.get("choices") or [{}])[0].get("message", {}).get("content")
            if not text:
                return None, "LLM 返回为空"
            return strip_code_fence(text), None
        except Exception as e:
            last_err = e
            if attempt == 0 and _retryable(e):
                time.sleep(0.8)
                continue
            break
    return None, str(last_err) if last_err else "LLM 调用失败"


def _few_shot_block(cfg: dict) -> str:
    """设置里的参考样例 → user 消息前缀（few-shot 比空描述有效得多）。"""
    ex = str((cfg or {}).get("examples") or "").strip()[:8000]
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
    cfg = dict(report_settings(storage).get("llm") or {})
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
        s = re.sub(r"`(.+?)`", r'<code style="background:#f1f5f9;">\1</code>', s)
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
                out.append('<table border="0" cellpadding="7" cellspacing="0" '
                           'style="border-collapse:collapse;border:1px solid #e7ebf1;">')
                table_open = True
                out.append('<tr style="background:#f8fafc;">'
                           + "".join(f"<th style='text-align:left;'>{inline(c)}</th>" for c in cells)
                           + "</tr>")
            else:
                out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in cells) + "</tr>")
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            close_open()
            lvl = min(4, len(m.group(1)) + 1)
            out.append(f"<h{lvl} style='margin:18px 0 6px;'>{inline(m.group(2))}</h{lvl}>")
        elif s.startswith("- "):
            if not list_open:
                close_open()
                out.append("<ul style='margin:6px 0;padding-left:22px;'>")
                list_open = True
            out.append(f"<li style='margin:3px 0;'>{inline(s[2:])}</li>")
        elif s.startswith(">"):
            close_open()
            out.append(f"<blockquote style='color:#667488;margin:8px 0;'>{inline(s.lstrip('> '))}</blockquote>")
        elif not s:
            close_open()
        else:
            close_open()
            out.append(f"<p style='margin:6px 0;'>{inline(s)}</p>")
    close_open()
    return "\n".join(out)


def report_email_html(kind: str, md: str) -> str:
    body = md_to_html(md)
    title = "工作日报" if kind == "daily" else "工作周报"
    return f"""<!doctype html><html><body style="margin:0;padding:0;background:#f4f6f9;">
<div style="padding:24px 12px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center">
<table role="presentation" width="640" cellpadding="0" cellspacing="0"
       style="max-width:640px;width:100%;background:#ffffff;border:1px solid #e7ebf1;border-radius:12px;
              overflow:hidden;font-family:system-ui,'Segoe UI','Microsoft YaHei',sans-serif;
              color:#17212b;font-size:14px;line-height:1.6;">
  <tr><td style="background:#2563eb;background-image:linear-gradient(135deg,#0ea5e9,#6366f1);padding:14px 24px;">
    <span style="color:#ffffff;font-size:16px;font-weight:700;">日迹 · {title}</span>
  </td></tr>
  <tr><td style="padding:8px 28px 28px;">{body}</td></tr>
  <tr><td style="padding:12px 24px;background:#f8fafc;border-top:1px solid #e7ebf1;text-align:center;">
    <span style="color:#98a2b3;font-size:12px;">由 日迹 自动发送</span>
  </td></tr>
</table>
</td></tr></table></div></body></html>"""
