"""主动截图识字的可选 AI 排版；依赖设置契约和统一 LLM 调用。"""
import logging
import re
from difflib import SequenceMatcher

log = logging.getLogger('vigil.ocr_format')
MAX_FORMAT_CHARS = 6000


def recover_line_breaks(original, proposal):
    """以原文字符为准，仅转移可靠对应的空白；差异过大时拒绝结果。"""
    source_chars = list(re.finditer(r'\S', original))
    target_chars = list(re.finditer(r'\S', proposal))
    if not source_chars or not target_chars:
        return None
    source = ''.join(m.group() for m in source_chars)
    target = ''.join(m.group() for m in target_chars)
    matcher = SequenceMatcher(None, source, target, autojunk=len(source) > 1000)
    ops = matcher.get_opcodes()
    changed = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in ops if tag != 'equal')
    if changed > max(1, len(source) // 40) or matcher.ratio() < .9:
        return None
    mapping = {}
    for tag, i1, i2, j1, _ in ops:
        if tag == 'equal':
            mapping.update((i, j1 + i - i1) for i in range(i1, i2))
    parts = [original[:source_chars[0].start()], source_chars[0].group()]
    for i in range(1, len(source_chars)):
        gap = original[source_chars[i - 1].end():source_chars[i].start()]
        before, after = mapping.get(i - 1), mapping.get(i)
        if before is not None and after is not None and after > before:
            target_gap = proposal[target_chars[before].end():target_chars[after].start()]
            if after == before + 1:
                gap = target_gap
            elif '\n' in target_gap:
                gap = '\n'
        parts.extend((gap, source_chars[i].group()))
    parts.append(original[source_chars[-1].end():])
    return ''.join(parts).strip()


def format_ocr_result(storage, result):
    """以识字内容为准采纳 AI 排版；差异过大或失败时保留本地结果。"""
    from .settings_contract import ai_scene_settings, llm_config
    scene = ai_scene_settings(storage, 'translate')
    text = result.get('text') or ''
    if not scene['ocr_format'] or not text:
        return result
    output = dict(result)
    if len(text) > MAX_FORMAT_CHARS:
        output['format_warning'] = 'AI 断句文本过长，已保留本地断句结果'
        return output
    cfg = llm_config(storage, 'translate')
    if not cfg.get('api_key'):
        output['format_warning'] = 'AI 断句未配置连接，已保留本地断句结果'
        return output
    messages = [
        {'role': 'system', 'content': '整理 OCR 文字的断句和段落，只允许调整空格和换行；'
         '逐字原样保留所有文字、数字、标点及错字，绝不纠错、增补标点、翻译或改写；'
         '不要解释、标题、引号或代码围栏，只输出调整换行后的原文。'},
        {'role': 'user', 'content': text},
    ]
    try:
        from . import reports
        formatted, error = reports.llm_call(messages, cfg, temperature=0, max_tokens=scene['max_tokens'])
        recovered = recover_line_breaks(text, formatted) if formatted and not error else None
        if recovered is None:
            log.warning('AI 断句失败或改变原文：%s', error or '文本校验未通过')
            output['format_warning'] = 'AI 断句失败或修改了原文，已保留本地断句结果'
            return output
        output['text'] = recovered
        output['format_method'] = 'ai'
    except Exception:
        log.exception('AI 断句调用异常，保留本地结果')
        output['format_warning'] = 'AI 断句调用失败，已保留本地断句结果'
    return output
