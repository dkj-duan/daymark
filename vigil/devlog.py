"""开发日志：按天成文的长篇 Markdown 日志，与「日报」的短记录互补。

职责：
- generate(): 用当天已有的工作记录、Git 提交、完成待办、故障事件拼出草稿，
  配置了 LLM 时再按「AI 成文模板」润色成文（失败自动回落模板）；
- settings()/normalize_settings(): settings 表 "devlog" 键的读写口径；
- is_empty(): 供调度器判断"今天还没写日志"。

模板三套（均可在设置页改）：
- draft_template  一键总结 / 自动生成 的草稿骨架（占位符装事实）
- prompt          AI 成文/润色指令
- examples        AI 参考样例（few-shot）

正文一律存在 devlogs 表（day 唯一，一天一篇），不参与过期清理。
"""
import datetime
import logging
import re

from .report_llm import normalize_llm_overlay

log = logging.getLogger("vigil.devlog")

WEEKDAYS = "一二三四五六日"
REMIND_DEFAULT_TIME = "18:00:00"
# 事实归类键：与 draft_template 默认占位符一一对应
FACT_KEYS = ("今日完成", "进行中", "问题与风险", "明日计划")
SECTIONS = FACT_KEYS  # 兼容旧名
PROMPT_MAX_CHARS = 4000
DRAFT_MAX_CHARS = 8000
EXAMPLE_MAX_CHARS = 8000

# 默认草稿骨架：一键总结 / 自动生成用；占位符见 DRAFT_PLACEHOLDERS
DEFAULT_DRAFT_TEMPLATE = """# 开发日志 · {{title}}

## 今日完成
{{今日完成}}

## 进行中
{{进行中}}

## 问题与风险
{{问题与风险}}

## 明日计划
{{明日计划}}
"""

# 设置页可编辑的 AI 成文模板（占位符见 PLACEHOLDERS）
DEFAULT_PROMPT = (
    "把下面的原始素材整理成一篇 {{day}}（周{{weekday}}）的开发日志，"
    "严格保持四段结构：「## 今日完成」「## 进行中」「## 问题与风险」「## 明日计划」。"
    "每条用 - 开头，一句话说清做了什么、结果如何；"
    "同一件事的多条素材合并成一条；没有内容的章节保留标题并写「无」。"
)

# 硬约束：模板随便改，这几句永远追加，且不在设置页开放编辑
HARD_RULE = (
    "【硬约束】只能使用素材中出现的事实：不得虚构、推测或补全任何素材里没有的工作、"
    "时间、数字、项目名、人名、进度与结论；不得夸大完成度（素材里没写「完成」就"
    "不能写「完成」）。拿不准的信息一律不写。"
)

PLACEHOLDERS = (
    {"key": "{{day}}", "desc": "日期，如 2026-09-21"},
    {"key": "{{weekday}}", "desc": "星期，如 一"},
    {"key": "{{sections}}", "desc": "章节名，如 今日完成、进行中、问题与风险、明日计划"},
)

DRAFT_PLACEHOLDERS = (
    {"key": "{{title}}", "desc": "标题日期，如 9月21日 · 周日"},
    {"key": "{{今日完成}}", "desc": "当日完成条目列表"},
    {"key": "{{进行中}}", "desc": "进行中条目"},
    {"key": "{{问题与风险}}", "desc": "故障与风险"},
    {"key": "{{明日计划}}", "desc": "明日及以后待办"},
)


def build_instruction(prompt: str, day: str) -> str:
    """AI 成文模板 + 占位符替换 + 追加硬约束；空模板回落默认模板。"""
    d = datetime.date.fromisoformat(day)
    text = (prompt or "").strip() or DEFAULT_PROMPT
    text = (text
            .replace("{{day}}", day)
            .replace("{{weekday}}", WEEKDAYS[d.weekday()])
            .replace("{{sections}}", "、".join(FACT_KEYS)))
    return f"{text}\n{HARD_RULE}"


def settings(storage) -> dict:
    """devlog 设置：提醒、自动草稿、三套模板。"""
    raw = storage.get_setting("devlog", {}) or {}
    if not isinstance(raw, dict):
        raw = {}
    return {
        "enabled": bool(raw.get("enabled", True)),
        "time": str(raw.get("time") or REMIND_DEFAULT_TIME),
        "auto_generate": bool(raw.get("auto_generate", False)),
        "draft_template": str(raw.get("draft_template") or ""),
        "prompt": str(raw.get("prompt") or ""),
        "examples": str(raw.get("examples") or ""),
        # 日志自己的模型/连接/文风；mock 模式下也允许直接存 dict
        "llm": dict(raw.get("llm")) if isinstance(raw.get("llm"), dict) else {},
    }


def normalize_settings(value) -> dict:
    """请求体里的 devlog 设置规范化（没传的字段不动）。"""
    v = value if isinstance(value, dict) else {}
    out = {}
    if "enabled" in v:
        out["enabled"] = bool(v["enabled"])
    if "auto_generate" in v:
        out["auto_generate"] = bool(v["auto_generate"])
    if "time" in v:
        t = str(v.get("time") or "").strip()
        out["time"] = t if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", t) else REMIND_DEFAULT_TIME
    if "draft_template" in v:
        out["draft_template"] = str(v.get("draft_template") or "").strip()[:DRAFT_MAX_CHARS]
    if "prompt" in v:
        out["prompt"] = str(v.get("prompt") or "").strip()[:PROMPT_MAX_CHARS]
    if "examples" in v:
        out["examples"] = str(v.get("examples") or "").strip()[:EXAMPLE_MAX_CHARS]
    if "llm" in v:
        out["llm"] = normalize_llm_overlay(v.get("llm"))
    return out


def is_empty(storage, day: str) -> bool:
    row = storage.get_devlog(day)
    return not ((row or {}).get("content") or "").strip()


def day_title(day: str) -> str:
    d = datetime.date.fromisoformat(day)
    return f"{d.month}月{d.day}日 · 周{WEEKDAYS[d.weekday()]}"


# ---------- 草稿拼装 ----------

def _risk_lines(storage, day: str) -> list:
    """当天的故障事件（含仍未恢复的）。"""
    start_ms, end_ms = storage.todo_day_bounds(day)
    lines = []
    try:
        for inc in storage.incidents(limit=100):
            msg = (inc.get("message") or "")[:80]
            name = inc.get("monitor_name") or f"监控 {inc['monitor_id']}"
            if inc["start_time"] >= end_ms:
                continue
            if inc["end_time"] is None:
                if inc["start_time"] >= start_ms:
                    lines.append(f"- {name} 仍在故障中：{msg}")
            elif inc["end_time"] >= start_ms:
                mins = max(1, (inc["end_time"] - inc["start_time"]) // 60000)
                lines.append(f"- {name} 故障 {mins} 分钟：{msg}")
    except Exception:
        log.exception("汇总当天故障事件失败")
    return lines


def _todo_line(t: str, notes: str = "") -> list:
    """待办拼成草稿条目：标题一行，备注正文缩进续在下面（与日报同一排版）。"""
    lines = [f"- {t}"]
    notes = (notes or "").strip()
    if notes:
        if len(notes) > 500:
            notes = notes[:500].rstrip() + "…"
        lines += [f"  {ln}".rstrip() for ln in notes.splitlines()]
    return lines


def facts(storage, day: str) -> dict:
    """{章节: [条目]} —— 当天可汇总进日志的事实。"""
    from . import reports
    day_start, day_end = storage.todo_day_bounds(day)
    entries = storage.report_entries(day=day, order="asc")
    done = storage.completed_todos_between(day_start, day_end)
    # 进行中 = 今天到期或已逾期但没做完；明日计划 = 明天及以后到期（含未定时间）
    overdue = storage.todos(view="today", day_end=day_end, limit=20)
    upcoming = storage.todos(view="upcoming", day_end=day_end, limit=20)
    done_lines: list = []
    for t in done:
        done_lines += _todo_line(f"完成待办：{t['title']}", t.get("notes"))
    plan_lines: list = []
    for t in upcoming[:10]:
        plan_lines += _todo_line(t["title"], t.get("notes"))
    return {
        "今日完成": [reports._entry_line(e) for e in entries] + done_lines,
        "进行中": [f"- {t['title']}" + (f"：{(t.get('notes') or '').strip()}"
                  if (t.get("notes") or "").strip() else "")
                  for t in overdue],
        "问题与风险": _risk_lines(storage, day),
        "明日计划": plan_lines,
    }


def _facts_block(rows: list) -> str:
    return "\n".join(rows) if rows else "- 无"


def draft_template(storage) -> str:
    return (settings(storage).get("draft_template") or "").strip() or DEFAULT_DRAFT_TEMPLATE


def build_draft(storage, day: str) -> str:
    """一键总结/自动草稿：按 draft_template 骨架填入当天事实。"""
    d = datetime.date.fromisoformat(day)
    data = facts(storage, day)
    tpl = draft_template(storage)
    out = tpl.replace("{{title}}", f"{day} 周{WEEKDAYS[d.weekday()]}")
    for name in FACT_KEYS:
        out = out.replace("{{" + name + "}}", _facts_block(data.get(name) or []))
    # 用户模板若没写某个事实占位符，不要求；但完全空事实时给一句提示
    if not any(data.get(name) for name in FACT_KEYS):
        if "还没有可汇总" not in out:
            out = out.rstrip() + "\n\n> 今天还没有可汇总的记录，可以直接开始写，或先到「日报」补几条。\n"
    return out.strip() + "\n"


def template_section_titles(tpl: str) -> list:
    """从模板里抽出 ## 标题，作为结构校验基准。"""
    titles = re.findall(r"^##\s+(.+)$", (tpl or "").strip(), re.M)
    return [t.strip() for t in titles if t.strip()]


def _keeps_structure(md: str, tpl: str = None) -> bool:
    """LLM 成文后必须保留模板章节标题；缺一个就视为跑偏、回落模板。"""
    titles = template_section_titles(tpl) or list(FACT_KEYS)
    return all(f"## {name}" in md for name in titles)


# 结构校验没过时追加的纠错提示，带它重试一次再失败才回落模板
_STRUCT_FIX_NOTE = (
    "【纠错】上一稿丢失了规定的章节结构：必须保留模板中的全部「##」章节标题，"
    "缺内容的章节写「- 无」。请重新输出完整日志。"
)


def generate(storage, day: str, use_llm=None, save: bool = True) -> dict:
    """生成开发日志。返回 {md, template_md, source, title, llm_error}。

    草稿走 draft_template（一键总结/自动草稿同一骨架）；
    use_llm：None 跟随设置里的 report.llm.enabled，True/False 本次强制。
    AI 成文用 prompt + examples；跑偏（丢章节）先带纠错提示重试一次，
    仍跑偏或调用失败都回落模板文本，不阻断保存。template_md 供前端 Diff 确认。
    """
    from . import reports
    from .report_llm import devlog_llm_config
    from .settings_contract import llm_config
    template_md = build_draft(storage, day)
    md = template_md
    source, err = "template", None
    cfg = llm_config(storage, "devlog", scene_cfg=devlog_llm_config(storage))
    if use_llm is False:
        cfg["enabled"] = False
    elif use_llm is True:
        cfg["enabled"] = True
    if cfg.get("enabled") and cfg.get("api_key"):
        dev_cfg = settings(storage)
        instruction = build_instruction(dev_cfg.get("prompt"), day)
        ex = str(dev_cfg.get("examples") or "").strip()[:EXAMPLE_MAX_CHARS]
        if ex:
            instruction = (
                f"【参考范例（只学结构与语气，禁止照抄事实）】\n{ex}\n\n{instruction}"
            )
        # 日志的 few-shot 已拼进 instruction，不能再让 llm_refine 塞一份报告样例
        polished, err = reports.llm_refine(md, instruction, cfg, few_shot=False)
        if polished and not _keeps_structure(polished, template_md):
            polished, err = reports.llm_refine(
                md, f"{instruction}\n{_STRUCT_FIX_NOTE}", cfg, few_shot=False)
        if polished and _keeps_structure(polished, template_md):
            md, source = polished, "llm"
        else:
            err = err or "LLM 输出缺少规定的四段结构（或模板章节）"
            log.warning("开发日志 LLM 成文不可用，使用模板：%s", err)
    if save:
        storage.save_devlog(day, title=day_title(day), content=md, source="auto")
    return {"md": md, "template_md": template_md, "source": source,
            "title": day_title(day), "llm_error": err}
