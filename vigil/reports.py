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
import traceback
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
    if entries:
        manual = [e for e in entries if e["source"] == "manual"]
        git = [e for e in entries if e["source"] != "manual"]
        if manual:
            lines.append("## 今日工作")
            lines += [_entry_line(e) for e in manual]
            lines.append("")
        if git:
            lines.append("## 代码提交")
            lines += [_entry_line(e) for e in git]
            lines.append("")
        n_proj = len({e["project_id"] for e in git if e["project_id"]})
        lines.append(f"> 共 {len(manual)} 条工作记录、{len(git)} 个提交"
                     + (f"，涉及 {n_proj} 个项目" if n_proj else ""))
    else:
        lines.append("今日暂无记录。可在日迹面板或用全局热键快速记录。")
    todo_sec = _completed_todos_section(storage, day)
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

    n_git = sum(1 for e in entries if e["source"] != "manual")
    n_manual = len(entries) - n_git
    proj_ids = {e["project_id"] for e in entries if e["project_id"]}
    todos = storage.completed_todos_between(
        int(datetime.datetime.strptime(s_day, "%Y-%m-%d").timestamp() * 1000),
        int((datetime.datetime.strptime(e_day, "%Y-%m-%d") +
             datetime.timedelta(days=1)).timestamp() * 1000))
    overview = (f"{n_manual} 条工作记录 · {n_git} 个提交 · 覆盖 {len(proj_ids)} 个项目"
                + (f" · 完成 {len(todos)} 项待办" if todos else ""))

    day_lines = []
    if entries:
        by_day = {}
        for e in entries:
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
    "custom": {"label": "自定义（OpenAI 兼容）", "base_url": "", "model": ""},
}


def llm_polish(md: str, cfg: dict) -> tuple:
    """调用 OpenAI 兼容接口润色报告。返回 (润色结果|None, 错误|None)。"""
    if not (cfg and cfg.get("enabled") and cfg.get("api_key")):
        return None, None
    base = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    model = cfg.get("model") or "gpt-4o-mini"
    payload = json.dumps({
        "model": model,
        "messages": [
            {"role": "system",
             "content": "你是一个工作汇报助手。把给定的工作记录改写成简洁、专业、"
                        "条理清晰的中文报告，保持模板的章节结构与占位内容布局，"
                        "保留全部事实细节，不要编造内容。"},
            {"role": "user", "content": md},
        ],
        "temperature": 0.3,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/chat/completions", data=payload, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {cfg['api_key']}"})
    try:
        with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as resp:
            data = json.loads(resp.read(1_000_000).decode("utf-8"))
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content")
        return (text, None) if text else (None, "LLM 返回为空")
    except Exception as e:
        return None, str(e)


def llm_test(cfg: dict) -> tuple:
    """测试模型连通性。返回 (回复|None, 错误|None)。"""
    return llm_polish("连接测试：请只回复两个字：成功",
                      {**cfg, "enabled": True})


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
    base = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    model = cfg.get("model") or "gpt-4o-mini"
    messages = [{
        "role": "system",
        "content": "你是日迹 Daymark 的工作汇报助手。根据用户指令改写给定的报告正文。"
                   "只输出改写后的完整 Markdown 报告，不要解释过程。"
                   "保留全部真实事实与章节骨架，不要编造未出现的工作。",
    }]
    for h in (history or [])[-6:]:
        role = "assistant" if h.get("role") == "assistant" else "user"
        content = str(h.get("content") or "")[:8000]
        if content:
            messages.append({"role": role, "content": content})
    messages.append({
        "role": "user",
        "content": f"【当前报告】\n{md}\n\n【精修要求】\n{instruction.strip()}",
    })
    payload = json.dumps({
        "model": model,
        "messages": messages,
        "temperature": 0.35,
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base}/chat/completions", data=payload, method="POST",
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {cfg['api_key']}"})
    try:
        with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as resp:
            data = json.loads(resp.read(2_000_000).decode("utf-8"))
        text = (data.get("choices") or [{}])[0].get("message", {}).get("content")
        if not text:
            return None, "LLM 返回为空"
        text = text.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.startswith("markdown"):
                text = text[len("markdown"):].lstrip()
        return text.strip(), None
    except Exception as e:
        return None, str(e)


def generate(storage, kind: str, period: str, save: bool = True,
             use_llm=None) -> dict:
    """生成报告（kind: daily|weekly，period: 日期/周一日期）。返回 {md, source}。

    use_llm：None 跟随设置里的 llm.enabled；False 本次强制不用润色；
    True 在已配置 api_key 时尝试润色。
    """
    md = build_daily(storage, period) if kind == "daily" else \
        build_weekly(storage, datetime.date.fromisoformat(period))
    source = "template"
    cfg = dict(report_settings(storage).get("llm") or {})
    if use_llm is False:
        cfg["enabled"] = False
    elif use_llm is True:
        cfg["enabled"] = True
    polished, err = llm_polish(md, cfg)
    if polished:
        md, source = polished, "llm"
    elif err:
        print(f"[vigil] LLM 润色失败，使用模板文本：{err}")
    if save:
        storage.save_report(kind, period, md)
    return {"md": md, "source": source, "llm_error": err}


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
