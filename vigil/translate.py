"""AI 翻译（场景「翻译」：设置 → 报告与 AI → 翻译 AI）。

一次性翻译任务的唯一实现：截图识字结果窗的「翻译」按钮等都走
translate_text——别再各写一份提示词。LLM 调用走 reports.llm_call +
settings_contract.llm_config(storage, "translate")；缺连接/缺 Key 时明确
报错（不静默降级成机翻），失败永远带错误文案返回。
"""
from __future__ import annotations

import logging

log = logging.getLogger("vigil.translate")

MAX_INPUT_CHARS = 6000      # 截图 OCR 全文也就几千字；超长明确报错，不静默截断
TEMPERATURE = 0.2           # 场景温度 -1（跟随内置）时的默认值：翻译要稳
_LANG_NAMES = {"zh": "中文", "en": "英文"}


def target_instruction(target: str) -> str:
    """目标语种 → 指令文本（纯函数，可测）。auto = 中英互译。"""
    if target in _LANG_NAMES:
        return f"把下面的文字翻译成{_LANG_NAMES[target]}"
    return "翻译下面的文字：原文是中文就翻成英文，否则翻成中文"


def build_messages(text: str, target: str = "auto",
                   system_extra: str = "") -> list:
    """拼翻译消息（纯函数，可测）：system 铁律 + 场景人设追加 + 语种指令。"""
    system = ("你是专业翻译引擎。只输出译文本身——不要解释、不要引号包裹、"
              "不要复述原文、不要任何前后缀。术语、代码、专有名词与 Markdown "
              "结构保留原文样式，语气与原文一致。")
    extra = str(system_extra or "").strip()
    if extra:
        system += "\n" + extra
    return [{"role": "system", "content": system},
            {"role": "user", "content": f"{target_instruction(target)}：\n\n{text}"}]


def translate_text(storage, text: str, target: str = "") -> tuple:
    """翻译一段文字。返回 (译文|None, 错误|None)——失败永远给错误文案。

    target 留空 = 跟随设置（ai.translate.target_lang，auto = 中英互译）。
    """
    text = str(text or "").strip()
    if not text:
        return None, "没有可翻译的文字"
    if len(text) > MAX_INPUT_CHARS:
        return None, f"文字太长（{len(text)} 字），请分段翻译"

    from .settings_contract import (
        _target_lang_val, ai_scene_settings, llm_config)
    scene_cfg = ai_scene_settings(storage, "translate")
    lang = _target_lang_val(target or scene_cfg.get("target_lang") or "auto")

    from . import reports
    cfg = llm_config(storage, "translate")
    if not (cfg and cfg.get("api_key")):
        return None, "还没有可用的 AI 连接：到「设置 → 报告与 AI → 翻译 AI」配好连接再试"

    messages = build_messages(text, lang,
                              system_extra=scene_cfg.get("system_extra") or "")
    temperature = scene_cfg.get("temperature")
    log.info("AI 翻译 lang=%s chars=%d", lang, len(text))
    out, err = reports.llm_call(
        messages, cfg,
        temperature=temperature if temperature is not None and temperature >= 0
        else TEMPERATURE,
        max_tokens=scene_cfg.get("max_tokens"))
    if err or not (out or "").strip():
        return None, f"翻译失败：{err or '模型返回为空'}"
    return out.strip(), None


def translate_segments(storage, texts: list[str]) -> tuple:
    """批量翻译带序号的截图文字，返回原始 JSON 与错误。"""
    import json
    from .settings_contract import _target_lang_val, ai_scene_settings, llm_config
    from . import reports

    if not texts or sum(len(text) for text in texts) > MAX_INPUT_CHARS:
        return None, "没有可翻译的文字或文字过长"
    scene = ai_scene_settings(storage, "translate")
    cfg = llm_config(storage, "translate")
    if not (cfg and cfg.get("api_key")):
        return None, "还没有可用的 AI 连接：到设置中配置翻译 AI"
    lang = _target_lang_val(scene.get("target_lang") or "auto")
    rows = [{"id": i, "text": text} for i, text in enumerate(texts)]
    system = ("你是翻译引擎。保留每个 id，翻译 text，只返回 JSON 数组，"
              "每项包含原 id 和译文 text。不要合并、遗漏或添加条目。"
              "翻译文件路径中的普通词语，保留斜杠、下划线和扩展名；"
              "真正的产品专名可保留，相邻条目可作为上下文。")
    if scene.get("system_extra"):
        system += "\n" + scene["system_extra"]
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": target_instruction(lang) + "：\n" +
                 json.dumps(rows, ensure_ascii=False)}]
    temp = scene.get("temperature")
    out, err = reports.llm_call(messages, cfg,
                                temperature=temp if temp is not None and temp >= 0 else TEMPERATURE,
                                max_tokens=scene.get("max_tokens"))
    if err or not (out or "").strip():
        return None, f"翻译失败：{err or '模型返回为空'}"
    return out.strip(), None
