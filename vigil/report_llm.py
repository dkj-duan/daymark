"""周期报告 / 开发日志各自的 AI 配置解析。

从 settings_contract 拆出，避免设置契约继续膨胀。连接注册表、全局参数与
llm_config 仍在 settings_contract；这里只负责按类型合并 legacy / devlog 覆盖。
"""
from .settings_contract import _reasoning_effort, _thinking_val


REPORT_LLM_KINDS = ("weekly", "monthly", "quarterly", "annual")
REPORT_LLM_FIELDS = (
    "enabled", "connection_id", "model", "thinking", "reasoning_effort",
    "temperature", "max_tokens",
    "persona_role", "persona_audience", "persona_style",
    "system_extra", "examples", "segmented",
)


def normalize_llm_overlay(value) -> dict:
    """归一化一份「报告/日志自己的 AI 配置」；只返回输入里出现的字段。

    设置页保存完整块，报告页 AI 开关只发 {enabled}——所以这里必须支持部分
    字段，不能把缺省字段补成默认值覆盖旧配置。
    """
    if not isinstance(value, dict):
        return {}
    out = {}
    for key in REPORT_LLM_FIELDS:
        if key not in value:
            continue
        raw = value.get(key)
        if key in ("enabled", "segmented"):
            out[key] = bool(raw)
        elif key == "thinking":
            out[key] = _thinking_val(raw)
        elif key == "connection_id":
            out[key] = str(raw or "").strip()[:40]
        elif key == "model":
            out[key] = str(raw or "").strip()[:100]
        elif key == "reasoning_effort":
            out[key] = _reasoning_effort(raw)
        elif key == "temperature":
            try:
                out[key] = max(0.0, min(1.5, float(raw)))
            except (TypeError, ValueError):
                continue
        elif key == "max_tokens":
            try:
                out[key] = max(256, min(10 ** 9, int(float(raw))))
            except (TypeError, ValueError):
                continue
        elif key in ("persona_role", "persona_audience"):
            out[key] = str(raw or "").strip()[:80]
        elif key == "persona_style":
            out[key] = str(raw or "").strip()[:200]
        else:
            out[key] = str(raw or "")[:8000]
    return out


def report_kind_llm_config(storage, kind: str) -> dict:
    """某一类周期报告的 AI 配置：legacy report.llm 打底，该类型的覆盖项优先。"""
    kind = str(kind or "weekly").strip().lower()
    report = storage.get_setting("report", {}) or {}
    if not isinstance(report, dict):
        return {}
    legacy = report.get("llm") if isinstance(report.get("llm"), dict) else {}
    by_kind = report.get("llm_by_kind") if isinstance(report.get("llm_by_kind"), dict) else {}
    # 旧版单连接里的 model 之前对报告是忽略的（只用连接自带模型）；
    # 迁移时不要把旧 model 悄悄变成每类的模型覆盖
    out = {k: v for k, v in legacy.items() if k != "model"}
    own = by_kind.get(kind)
    if isinstance(own, dict):
        out.update(own)
    return out


def devlog_llm_config(storage) -> dict:
    """开发日志的 AI 配置：legacy report.llm 打底，devlog.llm 覆盖。

    examples 不从这里取：开发日志有自己的 prompt/examples（devlog 域），
    避免报告样例串到日志里。
    """
    report = storage.get_setting("report", {}) or {}
    legacy = report.get("llm") if isinstance(report, dict) and isinstance(
        report.get("llm"), dict) else {}
    dev = storage.get_setting("devlog", {}) or {}
    out = {k: v for k, v in legacy.items() if k != "model"}
    own = dev.get("llm") if isinstance(dev, dict) and isinstance(dev.get("llm"), dict) else {}
    out.update(own)
    # 开发日志的 few-shot 在 devlog.examples，不继承报告样例
    out["examples"] = ""
    return out


