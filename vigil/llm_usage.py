"""全站 LLM 调用用量统计钩子（解耦存储与传输层）。"""
from __future__ import annotations

import logging

log = logging.getLogger("vigil.llm")
_USAGE_STORAGE = None


def bind_usage_storage(storage) -> None:
    """绑定全站 AI 调用统计存储（入口初始化调用一次，无存储时静默跳过）。"""
    global _USAGE_STORAGE
    _USAGE_STORAGE = storage


def estimate_tokens(text) -> int:
    if isinstance(text, list):
        total = 0
        for part in text:
            if not isinstance(part, dict):
                continue
            if part.get("type") == "image_url":
                total += 256
            else:
                total += estimate_tokens(part.get("text") or "")
        return total
    s = str(text or "")
    if not s:
        return 0
    cjk = sum(1 for ch in s if "\u4e00" <= ch <= "\u9fff")
    other = len(s) - cjk
    return max(1, int(cjk * 1.1 + other * 0.35))


def record_ai_usage(
    cfg: dict,
    messages: list,
    output_text: str,
    *,
    ok: bool,
    elapsed_s: float,
    usage: dict | None = None,
    error: str = "",
) -> None:
    st = _USAGE_STORAGE
    if st is None or not hasattr(st, "log_ai_usage"):
        return
    try:
        u = usage if isinstance(usage, dict) else {}
        pt = int(u.get("prompt_tokens") or 0)
        ct = int(u.get("completion_tokens") or 0)
        tt = int(u.get("total_tokens") or 0)
        estimated = False
        if not (pt or ct or tt):
            estimated = True
            pt = sum(
                estimate_tokens(m.get("content") if isinstance(m, dict) else "")
                for m in (messages or [])
            )
            ct = estimate_tokens(output_text)
            tt = pt + ct
        st.log_ai_usage(
            scene=(cfg or {}).get("_scene") or "general",
            model=(cfg or {}).get("model") or "",
            ok=ok,
            ms=int(round(max(0.0, elapsed_s) * 1000)),
            prompt_tokens=pt,
            completion_tokens=ct,
            total_tokens=tt,
            estimated=estimated,
            error=error,
        )
    except Exception as exc:
        log.debug("记录 AI 用量失败（已忽略）：%s", exc)
