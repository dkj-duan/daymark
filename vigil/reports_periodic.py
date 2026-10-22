"""周期报告构建：月/季/年的分层汇总、范围元数据与确定性摘要。

从 reports_build.py 拆出，依赖方向单向：本模块 import reports_build 的
git/条目/工作正文/监控/待办/范围 helper，reports_build 不反向 import。
reports.py 仍是对外门面，测试与调用方继续通过 vigil.reports 使用公开名。
"""
import datetime
import re

from . import report_period
from .reports_build import (
    DEFAULT_WEEKLY_TEMPLATE,
    _activity_section,
    _completed_todos_section,
    _grouped_work_md,
    _monitor_section,
    _parse_report_meta,
    _resolve_scope,
    _scope_compatible,
    _scope_entries,
    build_weekly,
    report_settings,
    scope_meta,
)


DEFAULT_MONTHLY_TEMPLATE = """# 工作月报 · {{range}}

**概览**：{{overview}}

## 本月工作
{{work}}

## 完成待办
{{todos}}

## 运行与风险
{{monitor}}

## 环比
{{trend}}"""


DEFAULT_QUARTERLY_TEMPLATE = """# 工作季报 · {{range}}

**概览**：{{overview}}

## 季度重点
{{work}}

## 完成待办
{{todos}}

## 运行与风险
{{monitor}}

## 环比
{{trend}}"""


DEFAULT_ANNUAL_TEMPLATE = """# 工作年报 · {{range}}

**概览**：{{overview}}

## 年度回顾
{{work}}

## 完成待办
{{todos}}

## 运行与风险
{{monitor}}

## 同比
{{trend}}"""


TEMPLATE_SETTING_KEYS = {
    "weekly": "weekly_template",
    "monthly": "monthly_template",
    "quarterly": "quarterly_template",
    "annual": "annual_template",
}
DEFAULT_PERIOD_TEMPLATES = {
    "weekly": DEFAULT_WEEKLY_TEMPLATE,
    "monthly": DEFAULT_MONTHLY_TEMPLATE,
    "quarterly": DEFAULT_QUARTERLY_TEMPLATE,
    "annual": DEFAULT_ANNUAL_TEMPLATE,
}


def _period_counts(entries: list) -> dict:
    return {
        "git": sum(1 for e in entries if e.get("source") == "git"),
        "manual": sum(1 for e in entries if e.get("source") == "manual"),
        "projects": len({e.get("project_id") for e in entries
                         if e.get("source") == "git" and e.get("project_id")}),
    }


def _count_todo_done(todo_section: str) -> int:
    return sum(1 for line in (todo_section or "").splitlines()
               if line.startswith("- ") and not line.startswith("  "))


def _trend_line(storage, kind: str, period: str, resolved: dict,
                current: dict) -> str:
    """确定性环比：只比记录量/项目数，不让模型编「增长原因」。"""
    prev_period = report_period.previous_period(kind, period)
    try:
        s_day, e_day = report_period.period_bounds(kind, prev_period)
    except ValueError:
        return ""
    prev_entries = _scope_entries(storage, s_day, e_day, resolved)
    prev = _period_counts(prev_entries)
    label = "上年" if kind == "annual" else "上期"
    if not prev_entries:
        return f"{label}暂无记录，无法对比。"

    def part(name, cur, old):
        delta = int(cur) - int(old)
        sign = "+" if delta > 0 else ""
        return f"{name} {cur}（{label} {old}，{sign}{delta}）"

    return " · ".join([
        part("提交", current["git"], prev["git"]),
        part("工作记录", current["manual"], prev["manual"]),
        part("覆盖项目", current["projects"], prev["projects"]),
    ])


def _digest_work_md(entries: list) -> str:
    return _grouped_work_md(
        entries, per_project_cap=8, total_cap=80, with_counts=True,
        empty_text="该周期暂无工作记录。")


def _clip_body(text: str, limit: int = 6000):
    if len(text) <= limit:
        return text, False
    cut = text[:limit]
    idx = cut.rfind("\n")
    if idx > int(limit * 0.6):
        cut = cut[:idx]
    return cut.rstrip() + "\n\n（本段内容过长，已截断）", True


_WORK_SECTION_NAMES = {
    "monthly": ("本月工作", "本月重点", "月度工作"),
    "quarterly": ("季度重点", "本季度工作", "季度工作"),
    "annual": ("年度回顾", "年度重点", "全年回顾"),
}


def _extract_work_section(md: str, kind: str) -> str:
    """取下级报告里真正要复用的「工作正文」段，别把概览/待办/风险再嵌一遍。

    自定义模板找不到约定标题时回落到整篇（去掉 H1），宁可多带也不丢内容。
    """
    text = (md or "").strip()
    if not text:
        return ""
    lines = text.splitlines()
    names = _WORK_SECTION_NAMES.get(kind, ())
    start = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if not stripped.startswith("## "):
            continue
        title = stripped[3:].strip()
        if any(title == n or title.startswith(n + " ") for n in names):
            start = i + 1
            break
    if start is not None:
        out = []
        for line in lines[start:]:
            if line.strip().startswith("## "):
                break
            out.append(line)
        body = "\n".join(out).strip()
        if body:
            return body
    return text


def _embed_report_body(md: str, label: str):
    """把下级的完整报告嵌进上级报告：去掉 H1、标题降一级，避免层级打架。"""
    lines = []
    in_fence = False
    skipped_h1 = False
    for line in (md or "").splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            lines.append(line)
            continue
        if not in_fence and not skipped_h1 and re.match(r"^#\s+\S", line):
            skipped_h1 = True
            continue
        if not in_fence and re.match(r"^#{1,5}\s+\S", line):
            line = "#" + line
        lines.append(line)
    body, clipped = _clip_body("\n".join(lines).strip())
    return f"### {label}\n\n{body}".strip(), clipped


def _lower_report_sources(storage, kind: str, period: str, resolved: dict) -> list:
    """季报/年报的下级素材：优先范围一致的存档，缺失用原始条目确定性摘要。"""
    lower = report_period.lower_kind(kind)
    if not lower:
        return []
    projects_by_id = {p["id"]: p for p in storage.list_report_projects()}
    out = []
    for sub in report_period.sub_periods(kind, period):
        label = report_period.period_label(lower, sub)
        rep = storage.get_report(lower, sub)
        meta = _parse_report_meta(rep["meta"] if rep else "")
        note = ""
        if rep and _scope_compatible(meta.get("scope"), resolved, projects_by_id):
            work_body = _extract_work_section(rep["content_md"], lower)
            body, clipped = _embed_report_body(work_body, label)
            source = "report"
            if clipped:
                note = "内容过长已截断"
        else:
            s_day, e_day = report_period.period_bounds(lower, sub)
            entries = _scope_entries(storage, s_day, e_day, resolved)
            body, _ = _embed_report_body(_digest_work_md(entries), label)
            source = "digest"
            if not rep:
                note = "未生成，已用原始记录摘要"
            elif not meta.get("scope"):
                note = "旧报告未记录范围，已用原始记录摘要"
            else:
                note = "范围不一致，已用原始记录摘要"
        item = {"period": sub, "label": label, "source": source, "md": body}
        if note:
            item["note"] = note
        out.append(item)
    return out


def _fill_period_template(storage, kind: str, template, s_day: str, e_day: str,
                          overview: str, work_md: str, todo_body: str,
                          monitor_md: str, trend_md: str) -> str:
    tpl = (template or "").strip() or str(
        report_settings(storage).get(TEMPLATE_SETTING_KEYS.get(kind, "")) or ""
    ).strip() or DEFAULT_PERIOD_TEMPLATES.get(kind, DEFAULT_WEEKLY_TEMPLATE)
    days_md = (work_md + ("\n\n" + todo_body if todo_body else "")).strip()
    out = (tpl
           .replace("{{range}}", f"{s_day} ~ {e_day}")
           .replace("{{overview}}", overview)
           .replace("{{work}}", work_md)
           .replace("{{todos}}", todo_body)
           .replace("{{days}}", days_md)
           .replace("{{monitor}}", (monitor_md or "").strip())
           .replace("{{trend}}", (trend_md or "").strip()))
    if not any(p in tpl for p in ("{{work}}", "{{days}}")):
        out += "\n\n" + work_md
    if "{{todos}}" not in tpl and "{{days}}" not in tpl and todo_body:
        out += "\n\n" + todo_body
    if "{{monitor}}" not in tpl and monitor_md:
        out += "\n\n" + monitor_md.strip()
    return out.strip() + "\n"


def _build_long_period(storage, kind: str, period: str, template=None,
                       scope=None, project_ids=None,
                       generated_by: str = "manual") -> dict:
    resolved = _resolve_scope(storage, scope=scope, project_ids=project_ids)
    s_day, e_day = report_period.period_bounds(kind, period)
    entries = _scope_entries(storage, s_day, e_day, resolved)
    counts = _period_counts(entries)
    todo_body = _completed_todos_section(storage, s_day, e_day).strip()
    n_todo_done = _count_todo_done(todo_body)
    overview = (f"{counts['manual']} 条工作记录 · {counts['git']} 个提交"
                f" · 覆盖 {counts['projects']} 个项目"
                + (f" · 完成 {n_todo_done} 项待办" if n_todo_done else ""))
    trend_md = _trend_line(storage, kind, period, resolved, counts)

    if kind == "monthly":
        work_md = _grouped_work_md(
            entries, per_project_cap=40, total_cap=240,
            empty_text="本月暂无工作记录。")
        coverage = []
        source = "raw"
    else:
        sources = _lower_report_sources(storage, kind, period, resolved)
        work_md = "\n\n".join(x["md"] for x in sources).strip() or "本周期暂无工作记录。"
        coverage = [{k: v for k, v in x.items() if k != "md"} for x in sources]
        used = [x["source"] for x in sources]
        source = ("reports" if used and all(x == "report" for x in used)
                  else "mixed" if any(x == "report" for x in used) else "digest")

    monitor_md = _monitor_section(storage, s_day, e_day)
    md = _fill_period_template(
        storage, kind, template, s_day, e_day, overview, work_md,
        todo_body, monitor_md, trend_md)
    activity = _activity_section(storage, s_day, e_day)
    if activity:
        md = md.rstrip() + "\n\n" + activity.strip() + "\n"
    meta = {
        "scope": scope_meta(resolved),
        "source": source,
        "coverage": coverage,
        "generated_by": generated_by,
    }
    return {"md": md, "template_md": md, "meta": meta}


def period_has_data(storage, kind: str, period: str,
                    scope=None, project_ids=None) -> bool:
    """自动报告用：该周期在当前范围内有没有条目（含待办滚动、未归属记录）。

    月/季/年在应用启动补跑时会对齐上一周期；没有数据就不生成空报告，
    避免升级后突然多出一堆空归档。
    """
    if kind not in report_period.REPORT_KINDS:
        return False
    try:
        period = report_period.normalize_period(kind, period)
        start_day, end_day = report_period.period_bounds(kind, period)
    except ValueError:
        return False
    resolved = _resolve_scope(storage, scope=scope, project_ids=project_ids)
    return bool(_scope_entries(storage, start_day, end_day, resolved))


def build_periodic_report(storage, kind: str, period: str, template=None,
                          scope=None, project_ids=None,
                          generated_by: str = "manual") -> dict:
    """统一构建入口：返回 {md/template_md/meta}；周报走原实现，长周期分层汇总。"""
    if kind not in report_period.REPORT_KINDS:
        raise ValueError("不支持的报告类型")
    period = report_period.normalize_period(kind, period)
    if kind == "weekly":
        resolved = _resolve_scope(storage, scope=scope, project_ids=project_ids)
        start, _ = report_period.parse_period(kind, period)
        md = build_weekly(storage, start, template=template,
                          scope=scope, project_ids=project_ids)
        meta = {
            "scope": scope_meta(resolved),
            "source": "raw",
            "coverage": [],
            "generated_by": generated_by,
        }
        return {"md": md, "template_md": md, "meta": meta}
    return _build_long_period(storage, kind, period, template=template,
                              scope=scope, project_ids=project_ids,
                              generated_by=generated_by)


def build_monthly(storage, period: str, template=None, scope=None, project_ids=None) -> str:
    return build_periodic_report(storage, "monthly", period, template=template,
                                 scope=scope, project_ids=project_ids)["md"]


def build_quarterly(storage, period: str, template=None, scope=None, project_ids=None) -> str:
    return build_periodic_report(storage, "quarterly", period, template=template,
                                 scope=scope, project_ids=project_ids)["md"]


def build_annual(storage, period: str, template=None, scope=None, project_ids=None) -> str:
    return build_periodic_report(storage, "annual", period, template=template,
                                 scope=scope, project_ids=project_ids)["md"]


