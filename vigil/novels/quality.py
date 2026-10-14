"""成书质量的确定性度量（零 LLM）：给提示词/流程改动一个客观标尺。

基准脚本 tools/novel_bench.py 用它量化生成产物。指标本身可以粗糙——
「有度量」比「凭手感」强：改完提示词跑一遍，看涨跌不看绝对值。
"""
from __future__ import annotations

import re

from .. import novels as nm


def _int(v, d=0) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        m = re.search(r"\d+", str(v or ""))
        return int(m.group()) if m else d


def synopsis_metrics(text: str) -> dict:
    """总纲指标：章区间标注 / 悬念问句 / 赌注与错误信念是否出现 / 陈词。"""
    t = text or ""
    ranges = re.findall(r"第\s*\d+\s*[-–~—~]\s*\d+\s*章", t)
    questions = re.findall(r"[？?]", t)   # 悬念问句的密度信号
    return {
        "chars": len(t),
        "chapter_ranges": len(ranges),
        "questions": len(questions),
        "has_stakes": any(k in t for k in ("赌注", "失去", "代价", "不能退")),
        "has_lie": any(k in t for k in ("错误信念", "误以为", "以为", "谎言")),
        "has_voice": any(k in t for k in ("视角", "人称", "腔调", "基调")),
        "cliches": len(nm.scan_ai_cliches(t)),
    }


def body_metrics(body: str, target_words: int = 0) -> dict:
    """正文指标：字数达标 / 段落形态 / 节奏（句长离散）/ 对话占比 / 章末钩。"""
    b = body or ""
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?![　 ])", b) if p.strip()]
    words = len(re.sub(r"\s", "", b))
    sents = [s for s in re.split(r"[。！？…]", re.sub(r"\s", "", b)) if s]
    avg = (sum(len(s) for s in sents) / len(sents)) if sents else 0.0
    std = (sum((len(s) - avg) ** 2 for s in sents) / len(sents)) ** 0.5 \
        if sents else 0.0
    dialogue = sum(1 for p in paras if ("「" in p or "“" in p or "：" in p))
    last = paras[-1] if paras else ""
    hook_end = bool(re.search(r"[？！…]$", last)) or any(
        k in last for k in ("忽然", "蓦地", "没想到", "而这时", "门开了",
                             "回头"))
    out = {
        "words": words,
        "paragraphs": len(paras),
        "avg_para": round(sum(len(p) for p in paras) / len(paras), 1)
        if paras else 0.0,
        "long_paras": sum(1 for p in paras if len(p) > 240),
        "sentence_len_std": round(std, 1),
        "dialogue_ratio": round(dialogue / len(paras), 2) if paras else 0.0,
        "hook_ending": hook_end,
        "cliches": len(nm.scan_ai_cliches(b)),
    }
    if target_words > 0:
        out["target_hit"] = bool(
            target_words * 0.9 <= words <= target_words * 1.1)
    return out


def chapter_metrics(ch: dict) -> dict:
    """单章指标：正文形态 + 细纲缺项 + 匹配度 + 遗留问题。"""
    card = ch.get("card") or {}
    m = body_metrics(ch.get("body") or "", _int(card.get("target_words")))
    m["gaps"] = nm.card_gaps(card, str(ch.get("outline") or ""))
    m["match_score"] = card.get("match_score")
    # 正文改过 → 分数是改动前那一版的：前端据此显示「待重评」
    m["match_stale"] = bool(card.get("match_score_stale"))
    m["match_score_ai"] = card.get("match_score_ai")
    m["issues"] = len(ch.get("issues") or [])
    return m


def book_metrics(storage, novel_uid: str) -> dict:
    """全书聚合：达标率类指标看分布，不看单章。"""
    cms = []
    for r in storage.list_chapters(novel_uid, with_body=False):
        if (r.get("word_count") or 0):
            cms.append(chapter_metrics(storage.get_chapter(r["id"]) or r))
    n = len(cms)

    def rate(pred):
        return round(sum(1 for m in cms if pred(m)) / n, 2) if n else 0.0

    return {
        "chapters": n,
        "avg_words": round(sum(m["words"] for m in cms) / n) if n else 0,
        "target_hit_rate": rate(lambda m: m.get("target_hit")),
        "hook_ending_rate": rate(lambda m: m.get("hook_ending")),
        "card_gap_rate": rate(lambda m: bool(m["gaps"])),
        "cliche_total": sum(m["cliches"] for m in cms),
        "long_para_total": sum(m["long_paras"] for m in cms),
        "avg_sentence_len_std": round(
            sum(m["sentence_len_std"] for m in cms) / n, 1) if n else 0.0,
        "dialogue_ratio": round(
            sum(m["dialogue_ratio"] for m in cms) / n, 2) if n else 0.0,
    }
