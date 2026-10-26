"""拼音匹配工具：名称 → (首字母, 全拼)。文件索引与启动器共用这一份实现。

可选依赖 pypinyin：缺包时 available() 返回 False、pinyin_forms() 返回空串，
调用方降级为纯名称匹配（不报错、不挡主路径）。
"""
from __future__ import annotations

import logging

from .storage.util import is_hanzi

log = logging.getLogger("vigil.pinyin_text")


def available() -> bool:
    try:
        import pypinyin  # noqa: F401
        return True
    except ImportError:
        return False


def has_hanzi(text: str) -> bool:
    return any(is_hanzi(ch) for ch in str(text or ""))


def pinyin_forms(text: str) -> tuple:
    """(首字母, 全拼)，均小写；不含汉字 / 缺 pypinyin / 计算异常都返回空串。

    中英混排名（如「微信 WeChat」）按音节拼接，空白与标点不计入——
    pypinyin 会把非汉字片段原样留在音节里，必须逐段 strip 再取首字母。
    """
    src = str(text or "").strip()
    if not has_hanzi(src):
        return "", ""
    try:
        from pypinyin import lazy_pinyin
    except ImportError:
        return "", ""
    try:
        parts = [s.strip() for s in lazy_pinyin(src)]
    except Exception:
        # pypinyin 对极端输入可能抛内部异常：单个名称降级为无拼音，不中断调用方
        log.warning("拼音计算失败：%s", src, exc_info=True)
        return "", ""
    parts = [s for s in parts if s]
    if not parts:
        return "", ""
    return "".join(s[0] for s in parts).lower(), "".join(parts).lower()
