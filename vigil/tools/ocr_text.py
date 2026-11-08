"""OCR 识别结果整理：合并 OCR 行内折行，再按句子断开。

OCR 引擎按图片里的视觉行返回文本，经常把一句话拆成几行（中英文都有），
甚至把「删 / 除」这种词拆开。这里做两层整理：
1) 同一段内的视觉行合并（中文不加空格、英文补空格、英文连字符去掉）；
2) 在句末标点后断行，让复制/阅读是一句一行，而不是按图片宽度乱断。

只做文本排版，不改写任何字词。列表项、日期/时间行、空行保留原有分隔。
"""
from __future__ import annotations

import re

_CJK_RANGES = (
    ("\u2e80", "\u9fff"),      # 部首 / 假名 / 汉字
    ("\uf900", "\ufaff"),      # 兼容汉字
    ("\uff00", "\uffef"),      # 全角标点
)
_CLOSERS = "”’\"'）)]】》」』"
_LIST_RE = re.compile(r"^\s*(?:[-*•·▪◦]|\(?\d{1,3}\.(?=\s|$)|\(?\d{1,3}[、)）]|[①-⑳])\s*")
_DATE_RE = re.compile(
    r"^\s*(?:"
    r"\d{4}[-/.年]\d{1,2}(?:[-/.月]\d{1,2})?日?"
    r"|\d{1,2}[-/月]\d{1,2}日?"
    r"|\d{1,2}:\d{2}(?::\d{2})?"
    r")\s*$")
# 中文句末标点无条件断；英文句点只在空格/行尾/右引号前断，避免 3.14 / 1.2.3 被切开
_SENT_RE = re.compile(r"[。！？!?；;]+|…{2,}|\.{3,}|\.(?=[\s" + re.escape(_CLOSERS) + r"]|$)")
_ABBREV_RE = re.compile(r"(?:\b(?:mr|mrs|ms|dr|prof|sr|jr|st|vs|etc)\.|(?:\b[a-z]\.){2,})$", re.I)


def _is_abbreviation(text: str) -> bool:
    return bool(_ABBREV_RE.search(text))


def _inside_url(text: str, start: int, end: int) -> bool:
    """URL 内的问号、分号是内容；紧随链接的句末标点仍参与断句。"""
    token_start = start
    while token_start and not text[token_start - 1].isspace():
        token_start -= 1
    prefix = text[token_start:start]
    return bool(re.search(r"(?:https?://|www\.)\S*", prefix, re.I)
                and end < len(text) and not text[end].isspace()
                and text[end] not in _CLOSERS + "。！？；")


def _is_cjk(ch: str) -> bool:
    if not ch:
        return False
    o = ord(ch)
    return any(ord(lo) <= o <= ord(hi) for lo, hi in _CJK_RANGES)


def _ends_sentence(s: str) -> bool:
    core = str(s or "").rstrip(_CLOSERS).rstrip()
    if not core:
        return False
    if _DATE_RE.match(core):
        return True                     # 独立日期/时间行：下一行另起
    if core[-1] in "。！？!?；;：:":
        return True
    if core[-1] == ".":
        if _is_abbreviation(core):
            return False
        # 版本号/小数/域名末尾的点不算断句
        return not (len(core) > 1 and core[-2].isdigit())
    return False


def _join(a: str, b: str) -> str:
    if not a:
        return b
    if not b:
        return a
    if a.endswith("-") and b[:1].islower():
        return a[:-1] + b
    if b[0] in _CLOSERS or b[0] in "，。；：！？、,.;:!?)]}":
        return a + b
    if a[-1] in "([{（【《「『\"'":
        return a + b
    if _is_cjk(a[-1]) or _is_cjk(b[0]):
        return a + b
    return a + " " + b


def _split_sentences(paragraph: str) -> list:
    p = str(paragraph or "").strip()
    if not p or _DATE_RE.match(p):
        return [p] if p else []
    out = []
    start = 0
    marker = _LIST_RE.match(p)
    for m in _SENT_RE.finditer(p):
        if marker and m.start() < marker.end():
            continue
        if _inside_url(p, m.start(), m.end()):
            continue
        if m.group() == "." and _is_abbreviation(p[start:m.end()]):
            continue
        end = m.end()
        while end < len(p) and p[end] in _CLOSERS:
            end += 1
        chunk = p[start:end].strip()
        if chunk:
            out.append(chunk)
        start = end
    tail = p[start:].strip()
    if tail:
        out.append(tail)
    return out or [p]


def normalize_ocr_text(text: str) -> str:
    """OCR 原文 → 合并折行 + 一句一行；空行只保留为段落分隔。"""
    lines = (str(text or "").replace("\r\n", "\n").replace("\r", "\n")
             .split("\n"))
    blocks = []          # [(段落文本, 前面是否有空行)]
    cur = ""
    cur_gap = False
    pending_gap = False
    for raw in lines:
        line = raw.strip()
        if not line:
            if cur:
                blocks.append((cur, cur_gap))
                cur = ""
                cur_gap = False
            pending_gap = True
            continue
        if not cur:
            cur = line
            cur_gap = pending_gap
            pending_gap = False
            continue
        # 列表项 / 独立日期时间行：另起一块，不和上一行粘在一起
        if _LIST_RE.match(line) or _DATE_RE.match(line):
            blocks.append((cur, cur_gap))
            cur = line
            cur_gap = pending_gap
            pending_gap = False
            continue
        if _ends_sentence(cur):
            blocks.append((cur, cur_gap))
            cur = line
            cur_gap = pending_gap
            pending_gap = False
            continue
        cur = _join(cur, line)
    if cur:
        blocks.append((cur, cur_gap))

    out = []
    for idx, (block, gap) in enumerate(blocks):
        if idx and gap:
            out.append("")             # 保留一个空行作为段落分隔
        out.extend(_split_sentences(block))
    return "\n".join(out).strip()
