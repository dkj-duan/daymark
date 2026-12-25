"""跨场景 Prompt 片段库领域逻辑（预设模板与增删改查）。"""
from __future__ import annotations

import uuid

from .storage import now_ms

PROMPT_PRESETS = (
    {
        "id": "preset-weekly",
        "title": "周报结论先行提炼",
        "category": "报告",
        "content": "请按「核心成果 / 进行中与阻塞 / 下周计划」三段提炼，结论先行、保留关键数据与仓库名，去掉流水账。",
    },
    {
        "id": "preset-ops-rca",
        "title": "线上故障根因排查",
        "category": "运维",
        "content": "请先给出最可能的 3 个根因假设并按概率排序，每项附带一条只读排查命令（禁止执行修改/重启命令），定位后再给修复方案。",
    },
    {
        "id": "preset-pr-review",
        "title": "PR 代码审阅清单",
        "category": "开发",
        "content": "请重点检查边界条件、异常处理、并发/资源释放、安全隐患与向后兼容性，按「必须修改 / 建议优化」分级给出具体修改建议。",
    },
    {
        "id": "preset-meeting-todo",
        "title": "纪要拆解行动项",
        "category": "效率",
        "content": "请将以上内容提炼为可执行的待办清单：每条含「动作 + 预期产物 + 建议优先级」，并单独列出仍待确认的风险点。",
    },
    {
        "id": "preset-doc-polish",
        "title": "技术文档清晰化润色",
        "category": "写作",
        "content": "在不改变原意和代码片段的前提下，精简冗余表达，统一术语并补齐小标题与要点列表，使读者 30 秒内抓住重点。",
    },
)


def list_snippets(storage) -> list:
    raw = storage.get_setting("prompt_snippets", None)
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw[:200]:
        if not isinstance(item, dict):
            continue
        sid = str(item.get("id") or "").strip()[:48]
        title = str(item.get("title") or "").strip()[:80]
        content = str(item.get("content") or "").strip()[:4000]
        if not sid or not title or not content:
            continue
        out.append({
            "id": sid,
            "title": title,
            "category": str(item.get("category") or "通用").strip()[:24] or "通用",
            "content": content,
            "updated_at": int(item.get("updated_at") or 0),
        })
    return out


def import_presets(storage) -> dict:
    items = list_snippets(storage)
    exist = {x["id"] for x in items}
    ts = now_ms()
    added = 0
    for preset in PROMPT_PRESETS:
        if preset["id"] not in exist:
            items.append({**preset, "updated_at": ts})
            added += 1
    storage.set_setting("prompt_snippets", items[:200])
    return {"ok": True, "added": added, "items": items}


def save_snippet(storage, *, sid: str = "", title: str = "", content: str = "",
                 category: str = "通用") -> dict:
    clean_title = str(title or "").strip()[:80]
    clean_content = str(content or "").strip()[:4000]
    clean_cat = str(category or "通用").strip()[:24] or "通用"
    if not clean_title:
        raise ValueError("请输入片段标题")
    if not clean_content:
        raise ValueError("请输入 Prompt 内容")
    item_id = str(sid or "").strip()[:48] or f"p{uuid.uuid4().hex[:10]}"
    items = list_snippets(storage)
    entry = {
        "id": item_id,
        "title": clean_title,
        "category": clean_cat,
        "content": clean_content,
        "updated_at": now_ms(),
    }
    idx = next((i for i, x in enumerate(items) if x["id"] == item_id), -1)
    if idx >= 0:
        items[idx] = entry
    else:
        items.insert(0, entry)
    storage.set_setting("prompt_snippets", items[:200])
    return {"ok": True, "item": entry, "items": items}


def delete_snippet(storage, sid: str) -> dict:
    items = list_snippets(storage)
    kept = [x for x in items if x["id"] != sid]
    storage.set_setting("prompt_snippets", kept)
    return {"ok": True, "removed": len(items) - len(kept), "items": kept}
