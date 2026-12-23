"""日报 / 周报：LLM 润色层 + 报告编排。

本模块保留：
- LLM 调用层（请求构造、重试、流式、JSON 校验、润色）—— 全部历史公开名；
- generate()：日报/周报的顶层编排（组装 + 可选 LLM 润色）。

报告构建（git 收集 / 日周报组装 / HTML 渲染）已抽出到 reports_build.py；
本模块通过下方转发层再导出其全部公开名，保证 `reports.X` 对既有调用方完全兼容。
（注意：LLM 相关函数必须定义在本模块，因为测试以 mock.patch("vigil.reports.X") 打桩，
  补丁只对定义在本模块的调用点生效。）

配置存 settings 表 "report" 键：
{
  "hotkey_enabled": true, "hotkey": "ctrl+alt+d",
  "daily_time": "22:00", "weekly_day": 5, "weekly_time": "18:00",
  "email_enabled": false,
  "llm": {"enabled": false, "base_url": "https://api.openai.com/v1",
          "api_key": "...", "model": "gpt-4o-mini"}
}
"""
import datetime
import html
import io
import json
import logging
import os
import re
import subprocess
import time
import traceback
import urllib.error
import urllib.request

from .reports_build import (
    GIT_FIELD_SEP,
    GIT_RECORD_SEP,
    day_str,
    today_str,
    week_start,
    report_settings,
    sync_project,
    list_repo_authors,
    sync_all,
    _COMMIT_HASH_RE,
    display_detail,
    _entry_line,
    _monitor_section,
    _completed_todos_section,
    _fmt_duration,
    _activity_section,
    build_daily,
    _weekly_work_md,
    build_weekly,
    DEFAULT_WEEKLY_TEMPLATE,
    REPORT_DEFAULTS,
    scope_meta,
    md_to_html,
    report_email_html,
)
from .reports_periodic import (
    build_periodic_report,
    period_has_data,
    build_monthly,
    build_quarterly,
    build_annual,
    DEFAULT_MONTHLY_TEMPLATE,
    DEFAULT_QUARTERLY_TEMPLATE,
    DEFAULT_ANNUAL_TEMPLATE,
)
from . import report_period
from .reports_prompts import (
    DEFAULT_EXAMPLES, DEFAULT_WEEKLY_EXAMPLE, SYSTEM_BASE as _SYSTEM_BASE,
)
from .report_llm import report_kind_llm_config


# 读超时默认：30s 对 gen_bible/整章生成不够（输出还没吐完就被掐）。
# llm_params 会再按 max_tokens 抬高。
LLM_TIMEOUT = 60


log = logging.getLogger("vigil.llm")


def _msgs_brief(messages: list) -> str:
    """请求消息摘要（条数/总字数）——内容正文不全量落日志，只留体量。"""
    n = 0
    for m in messages or []:
        n += len(str(m.get("content") or ""))
    return f"msgs={len(messages or [])}/{n}字"


def _tools_brief(tools) -> str:
    names = []
    for t in tools or []:
        try:
            names.append(t["function"]["name"])
        except (KeyError, TypeError):
            pass
    return ",".join(names) or "-"


# ---------- LLM 多厂商接入（OpenAI 兼容协议） ----------

LLM_PROVIDERS = {
    # —— 国内主流 ——
    "deepseek": {
        "label": "DeepSeek",
        "group": "cn",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat",
        "models": ["deepseek-chat", "deepseek-reasoner"],
        "key_url": "https://platform.deepseek.com/api_keys",
    },
    "qwen": {
        "label": "通义千问（百炼）",
        "group": "cn",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model": "qwen-plus",
        "models": ["qwen-turbo", "qwen-plus", "qwen-max", "qwen-long"],
        "key_url": "https://bailian.console.aliyun.com/",
    },
    "zhipu": {
        "label": "智谱 GLM",
        "group": "cn",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "model": "glm-4-flash",
        "models": ["glm-4-flash", "glm-4-air", "glm-4-plus", "glm-4-long"],
        "key_url": "https://open.bigmodel.cn/",
    },
    "moonshot": {
        "label": "Kimi（月之暗面）",
        "group": "cn",
        "base_url": "https://api.moonshot.cn/v1",
        "model": "moonshot-v1-8k",
        "models": ["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k", "kimi-latest"],
        "key_url": "https://platform.moonshot.cn/",
    },
    "doubao": {
        "label": "豆包（火山方舟）",
        "group": "cn",
        "base_url": "https://ark.cn-beijing.volces.com/api/v3",
        "model": "",
        "models": [],
        "key_url": "https://console.volcengine.com/ark/",
        "note": "模型处填写开通的推理接入点 ID（ep-…）或官方模型 ID",
    },
    "mimo": {
        "label": "小米 MiMo",
        "group": "cn",
        "base_url": "https://api.xiaomimimo.com/v1",
        "model": "mimo-v2.6-flash",
        "models": ["mimo-v2.6-flash", "MiMo-7B-RL"],
    },
    "minimax": {
        "label": "MiniMax（国内）",
        "group": "cn",
        "base_url": "https://api.minimaxi.com/v1",
        "model": "",
        "models": [],
        "key_url": "https://platform.minimaxi.com/",
        "note": "国际版接口为 https://api.minimax.io/v1",
    },
    "stepfun": {
        "label": "阶跃星辰",
        "group": "cn",
        "base_url": "https://api.stepfun.com/v1",
        "model": "",
        "models": [],
        "key_url": "https://platform.stepfun.com/",
        "note": "国际版接口为 https://api.stepfun.ai/v1",
    },
    "hunyuan": {
        "label": "腾讯混元",
        "group": "cn",
        "base_url": "https://api.hunyuan.cloud.tencent.com/v1",
        "model": "hunyuan-turbos-latest",
        "models": ["hunyuan-turbos-latest", "hunyuan-lite", "hunyuan-pro"],
    },
    "qianfan": {
        "label": "百度千帆",
        "group": "cn",
        "base_url": "https://qianfan.baidubce.com/v2",
        "model": "ernie-4.0-turbo-8k",
        "models": ["ernie-4.0-turbo-8k"],
        "key_url": "https://console.bce.baidu.com/qianfan/",
        "note": "API Key 通常以 bce-v3/ 开头",
    },
    "yi": {
        "label": "零一万物（Yi）",
        "group": "cn",
        "base_url": "https://api.lingyiwanwu.com/v1",
        "model": "yi-lightning",
        "models": ["yi-lightning", "yi-large", "yi-medium"],
        "key_url": "https://platform.lingyiwanwu.com/",
    },
    "baichuan": {
        "label": "百川智能",
        "group": "cn",
        "base_url": "https://api.baichuan-ai.com/v1",
        "model": "Baichuan4",
        "models": ["Baichuan4", "Baichuan3-Turbo"],
    },
    # —— 聚合网关 ——
    "siliconflow": {
        "label": "硅基流动",
        "group": "agg",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "",
        "models": [],
        "key_url": "https://cloud.siliconflow.cn/",
        "note": "国内直连，聚合 DeepSeek / Qwen / GLM 等开源模型",
    },
    "openrouter": {
        "label": "OpenRouter",
        "group": "agg",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "",
        "models": [],
        "key_url": "https://openrouter.ai/settings/keys",
        "note": "一个 Key 聚合调用全球百余款模型",
    },
    "modelscope": {
        "label": "魔搭社区",
        "group": "agg",
        "base_url": "https://api-inference.modelscope.cn/v1",
        "model": "",
        "models": [],
        "key_url": "https://modelscope.cn/",
        "note": "填写魔搭平台 Access Token（需绑定阿里云账号）",
    },
    # —— 海外主流 ——
    "openai": {
        "label": "OpenAI",
        "group": "intl",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "models": ["gpt-4o", "gpt-4o-mini", "o1-mini", "o3-mini"],
        "key_url": "https://platform.openai.com/api-keys",
    },
    "gemini": {
        "label": "Google Gemini",
        "group": "intl",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "model": "",
        "models": [],
        "key_url": "https://aistudio.google.com/",
        "note": "使用 Google AI Studio 的 OpenAI 兼容接口",
    },
    "xai": {
        "label": "xAI（Grok）",
        "group": "intl",
        "base_url": "https://api.x.ai/v1",
        "model": "",
        "models": [],
        "key_url": "https://console.x.ai/",
    },
    "groq": {
        "label": "Groq",
        "group": "intl",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "",
        "models": [],
        "key_url": "https://console.groq.com/keys",
        "note": "高速开源模型推理云",
    },
    "mistral": {
        "label": "Mistral AI",
        "group": "intl",
        "base_url": "https://api.mistral.ai/v1",
        "model": "",
        "models": [],
        "key_url": "https://console.mistral.ai/",
    },
    "together": {
        "label": "Together AI",
        "group": "intl",
        "base_url": "https://api.together.xyz/v1",
        "model": "",
        "models": [],
        "key_url": "https://api.together.ai/",
    },
    "fireworks": {
        "label": "Fireworks AI",
        "group": "intl",
        "base_url": "https://api.fireworks.ai/inference/v1",
        "model": "",
        "models": [],
        "key_url": "https://fireworks.ai/",
    },
    "cohere": {
        "label": "Cohere",
        "group": "intl",
        "base_url": "https://api.cohere.ai/compatibility/v1",
        "model": "",
        "models": [],
        "key_url": "https://dashboard.cohere.com/",
    },
    # —— 本地部署 ——
    "ollama": {
        "label": "Ollama（本地）",
        "group": "local",
        "base_url": "http://localhost:11434/v1",
        "model": "",
        "models": [],
        "no_key": True,
        "note": "免 API Key，点「拉取模型」自动读取本机已安装模型",
    },
    "lmstudio": {
        "label": "LM Studio（本地）",
        "group": "local",
        "base_url": "http://127.0.0.1:1234/v1",
        "model": "",
        "models": [],
        "no_key": True,
        "note": "免 API Key，请先在 LM Studio 中开启 Local Server",
    },
    # —— 自定义 ——
    "custom": {
        "label": "自定义（OpenAI 兼容）",
        "group": "custom",
        "base_url": "",
        "model": "",
        "models": [],
    },
}


def is_local_llm_url(base_url: str) -> bool:
    """本机回环地址（Ollama / LM Studio / vLLM 等）允许不填 API Key。"""
    from urllib.parse import urlsplit
    host = (urlsplit(str(base_url or "").strip()).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


def llm_models(cfg: dict) -> tuple:
    """拉取接口可用的模型列表（GET {base}/models，OpenAI 兼容）。

    返回 (names, err)。names 为空时 err 是人话原因——拉取只是配置辅助，
    拿不到不影响保存（前端回落厂商预设 models）。本机地址允许无 Key 拉取。"""
    base = str((cfg or {}).get("base_url") or "").rstrip("/")
    key = str((cfg or {}).get("api_key") or "").strip()
    if not base:
        return [], "请先填写接口地址"
    if not key and not is_local_llm_url(base):
        return [], "请先填写 API Key"
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    req = urllib.request.Request(f"{base}/models", headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads((resp.read() or b"{}").decode("utf-8", "replace"))
    except Exception as e:  # noqa: BLE001 - 配置辅助接口不抛栈，错误体已人话化
        return [], _error_text(e)
    names = []
    for m in (data.get("data") or []) if isinstance(data, dict) else []:
        if isinstance(m, dict) and m.get("id"):
            names.append(str(m["id"]))
    if not names:
        return [], "接口没有返回模型列表（可能不支持 /models，可手动填模型名）"
    return names[:300], None


# 与 devlog.HARD_RULE 同口径：报告润色同样禁止编造
HARD_RULE = (
    "【硬约束】只能使用素材中出现的事实：不得虚构、推测或补全素材里没有的工作、"
    "时间、数字、项目名、人名、进度与结论；不得夸大完成度（素材里没写「完成」就"
    "不能写「完成」）。拿不准的信息一律不写。"
)


def _clamp_cfg_num(value, lo, hi, default):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def llm_params(cfg: dict) -> dict:
    """从设置里取可调调用参数（带默认与钳制）。

    timeout 不按设置一刀切：max_tokens 很大时（如长文本生成场景）
    30s 读超时会在输出中途掐断，整批作废——按输出额度抬高，上限 300s。"""
    cfg = cfg or {}
    mt = int(_clamp_cfg_num(cfg.get("max_tokens"), 256, 10 ** 9, 4096))
    # 超时只保留下限，不设上限：大输出（整包设定/写章）需要跑多久由用户定
    timeout = max(5, int(_clamp_cfg_num(cfg.get("timeout_sec"), 5, 10 ** 9,
                                        LLM_TIMEOUT)))
    # 大输出再抬高一档：避免 max_tokens 很大但 timeout 还是默认小值时被掐断
    if mt >= 8000:
        timeout = max(timeout, 30 + mt // 400)
    return {
        "temperature": _clamp_cfg_num(cfg.get("temperature"), 0.0, 1.5, 0.3),
        "max_tokens": mt,
        "timeout": timeout,
    }


def build_system(kind: str, cfg: dict) -> str:
    """按场景 + 用户画像拼 system prompt。kind: 周期报告|refine|test。"""
    cfg = cfg or {}
    parts = [_SYSTEM_BASE.get(kind, _SYSTEM_BASE["weekly"])]
    role = str(cfg.get("persona_role") or "").strip()[:80]
    audience = str(cfg.get("persona_audience") or "").strip()[:80]
    style = str(cfg.get("persona_style") or "").strip()[:200]
    if role:
        parts.append(f"作者角色：{role}")
    if audience:
        parts.append(f"汇报对象：{audience}")
    if style:
        parts.append(f"文风要求：{style}")
    extra = str(cfg.get("system_extra") or "").strip()[:2000]
    if extra:
        parts.append(f"附加要求：{extra}")
    if kind != "test":
        parts.append(HARD_RULE)
    return "\n".join(parts)


def strip_code_fence(text: str) -> str:
    """稳妥剥掉模型包的 ```markdown 围栏（不能用 str.strip('`')，会啃掉正文反引号）。"""
    text = (text or "").strip()
    m = re.match(r"^```([A-Za-z0-9_+-]*)[ \t]*\r?\n", text)
    if not m:
        return text
    body = text[m.end():]
    # 只剥最后一处闭合围栏，避免正文里的 ``` 被误伤
    end = body.rfind("```")
    if end >= 0:
        body = body[:end]
    return body.strip("\r\n").strip()


def keeps_report_structure(template: str, result: str, kind: str = "weekly") -> bool:
    """润色结果必须保住模板骨架：H1 + 足够多的 ## 章节，且不能短得离谱。

    同时拒绝「自创状态小节」：模板没有的 ##（如 已完成 / 进行中 / 下周计划）
    出现且原章节标题大量丢失时，视为跑偏。周报额外要求标题日期锚点仍在；
    月/季/年标题允许改写，只看章节骨架。"""
    if not result or not result.strip():
        return False
    t = (template or "").strip()
    r = result.strip()
    if not t:
        return len(r) >= 20
    t_h1 = re.search(r"^#\s+(.+)$", t, re.M)
    if t_h1:
        title = t_h1.group(1).strip()
        # 周报标题的日期锚点是硬要求；长周期允许改写标题，只校验章节骨架
        date_m = re.search(r"\d{4}-\d{2}-\d{2}", title) if kind == "weekly" else None
        if date_m and date_m.group(0) not in r:
            return False
        if not date_m and title and title not in r and len(title) >= 4:
            # 主标题完全消失且无日期锚点 → 大概率跑偏
            head = r.splitlines()[0] if r.splitlines() else ""
            if not head.startswith("#"):
                return False
    t_secs = re.findall(r"^##\s+(.+)$", t, re.M)
    r_secs = re.findall(r"^##\s+(.+)$", r, re.M)
    if t_secs:
        # 必须仍是行首标题（##~######）：粘在上一行行尾的「假标题」不算保留
        r_heads = [m.group(1) for m in re.finditer(r"^#{2,6}\s+(.+)$", r, re.M)]
        kept = sum(1 for s in t_secs
                   if s.strip() and any(s.strip() in h for h in r_heads))
        need = max(1, int(len(t_secs) * 0.7))
        if kept < need:
            return False
        # 禁止自创状态分组小节：模板 ## 都不在结果里，却冒出新的 ##
        if r_secs and kept < len(t_secs):
            invented = [s for s in r_secs if s.strip() and not any(
                s.strip() in th or th.strip() in s for th in t_secs if th.strip())]
            # 允许改写标题措辞；但「模板标题几乎全丢 + 大量新小节」判跑偏
            if len(invented) >= max(2, len(r_secs) - kept) and kept < len(t_secs) * 0.5:
                return False
        # 周报禁止变回「按天日记」：结果冒出日期小节而模板没有
        t_has_dates = any(re.search(r"\d{4}-\d{2}-\d{2}", s) for s in t_secs)
        if not t_has_dates:
            day_secs = [s for s in r_secs if re.search(r"\d{1,2}月\d{1,2}日|周[一二三四五六日]", s)]
            if len(day_secs) >= 3:
                return False
    if len(r) < max(40, int(len(t) * 0.25)):
        return False
    return True


def _retryable(err: Exception) -> bool:
    if isinstance(err, urllib.error.HTTPError):
        return err.code in (408, 425, 429, 500, 502, 503, 504)
    if isinstance(err, (TimeoutError, ConnectionError, urllib.error.URLError)):
        return True
    msg = str(err).lower()
    return "timed out" in msg or "timeout" in msg or "temporarily" in msg


def _http_body(err: Exception) -> str:
    """读 HTTPError 的错误体（只读一次并缓存：诊断与钳位都要用）。"""
    cached = getattr(err, "_dsh_body", None)
    if cached is not None:
        return cached
    try:
        body = err.read().decode("utf-8", "replace").strip()
    except Exception:   # noqa: BLE001 - 体已读走就只报状态码
        body = ""
    try:
        err._dsh_body = body
    except Exception as e:   # noqa: BLE001
        log.debug("缓存错误体到异常对象失败（友好文案退化）：%s", e)
    return body


def _max_tokens_cap(err: Exception):
    """provider 报「max_tokens 超限」时抠出它允许的输出上限；否则 None。

    动作额度有硬下限（如 16000），小输出上限的模型会一直被拒——与其让用户
    「调小再试」（调小也会被下限抬回去），不如直接按 provider 的上限钳位重试。"""
    if not isinstance(err, urllib.error.HTTPError) or err.code != 400:
        return None
    m = re.search(r"max_tokens is too large.*?at most (\d+)", _http_body(err))
    return int(m.group(1)) if m else None


def _error_text(err: Exception) -> str:
    """调用失败 → 人话：HTTP 状态码没有诊断价值，要把 provider 的错误体带出来。"""
    if not isinstance(err, urllib.error.HTTPError):
        return str(err) or type(err).__name__
    body = _http_body(err)
    m = re.search(r"max_tokens is too large.*?at most (\d+)", body)
    if m:
        return (f"Max Tokens 超出该模型的输出上限（最多 {m.group(1)}）："
                "请到 设置 → AI 设置 调小后重试")
    if body:
        return f"HTTP {err.code}：{body[:400]}"
    return f"HTTP {err.code}: {err}"


# ---------- 思考参数形态（按厂商） ----------
# 两家官方文档口径（都很像，但「回传 reasoning_content」的触发条件不同）：
#  小米 MiMo：thinking.type = enabled|disabled（默认开，但要开就显式发）；
#    **带 tool_calls 的 assistant 消息**必须回传 reasoning_content，否则 400。
#  DeepSeek：同一个 thinking.type 开关 + `reasoning_effort` = low|high|max（默认 high，
#    映射表 minimal/low→low、medium/high→high、xhigh/ultra/max→max）；
#    **只要请求带了 tools**，后续所有请求的 assistant 都必须回传 reasoning_content
#    （哪怕那一轮没有真的工具调用），否则 400。
#  两家都：思考开启时 temperature 不生效（MiMo 强制 1.0/0.95；DeepSeek 直接忽略
#  temperature/presence/frequency，top_p 只在思考下生效且下限 0.95）。
_THINK_SPECS = {
    "mimo": {"explicit_enable": True, "echo_scope": "calls"},
    "deepseek": {"explicit_enable": True, "echo_scope": "tools",
                 "effort_levels": ("low", "high", "max")},
}


_MIMO_HOSTS = ("xiaomimimo.com",)


_DEEPSEEK_HOSTS = ("api.deepseek.com",)


def think_spec(cfg: dict) -> dict:
    """当前连接用的思考参数形态；没覆盖的厂商返回 {}（沿用老行为）。

    以 provider 为准，域名兜底——自定义连接填了对应厂家的地址也算数。"""
    cfg = cfg or {}
    base = str(cfg.get("base_url") or "").lower()
    prov = str(cfg.get("provider") or "")
    if prov == "mimo" or any(h in base for h in _MIMO_HOSTS):
        return _THINK_SPECS["mimo"]
    if prov == "deepseek" or any(h in base for h in _DEEPSEEK_HOSTS):
        return _THINK_SPECS["deepseek"]
    return {}


def should_echo_reasoning(cfg: dict, tools_present: bool,
                          has_tool_calls: bool) -> bool:
    """这条 assistant 消息要不要把思考回传成 reasoning_content。

    只有能力表里的厂商才需要，而且触发条件不同：
    MiMo 看「这条消息有没有 tool_calls」；DeepSeek 看「请求里有没有 tools」。"""
    scope = think_spec(cfg).get("echo_scope")
    if scope == "calls":
        return bool(has_tool_calls)
    if scope == "tools":
        return bool(tools_present)
    return False


# ---------- 结构化输出（JSON 模式）----------
# MiMo / DeepSeek / OpenAI 等官方支持 response_format={"type":"json_object"}：
# 它只保证「语法合法的 JSON」，字段结构仍靠提示词（我们的 JSON 动作提示词
# 都写了「只输出 JSON」＋字段表）。不支持的网关会 400——拒过一次就记住，
# 别再每次都发（否则每次 JSON 调用都要白跑一趟重试）。
_JSON_MODE_PROVIDERS = ("mimo", "deepseek", "openai", "zhipu", "qwen",
                        "moonshot", "siliconflow")


_JSON_MODE_REJECTED: set = set()      # {(base_url, model)}


def json_mode_supported(cfg: dict, model: str = "") -> bool:
    cfg = cfg or {}
    base = str(cfg.get("base_url") or "")
    prov = str(cfg.get("provider") or "")
    if prov not in _JSON_MODE_PROVIDERS \
            and not any(h in base.lower()
                        for h in _MIMO_HOSTS + _DEEPSEEK_HOSTS):
        return False
    return (base.rstrip("/"), str(model or cfg.get("model") or "")) \
        not in _JSON_MODE_REJECTED


def _json_block(cfg: dict, model: str, want: bool) -> dict:
    """JSON 动作的请求参数：只给「结果会被 parse_json_block 解析」的调用。"""
    if want and json_mode_supported(cfg, model):
        return {"response_format": {"type": "json_object"}}
    return {}


def _ensure_json_word(messages: list) -> list:
    """DeepSeek 硬要求：开 JSON Output 时 prompt 里**必须出现 json 字样**。

    我们的动作提示词基本都写了「只输出 JSON」，但那是大写且靠人维护——
    这里兜一道：一条都没有就补一句 system 说明（顺带把「别加解释」讲清）。"""
    for m in messages or []:
        if isinstance(m, dict) and "json" in str(m.get("content") or "").lower():
            return messages
    note = "只输出一个 json 对象，不要任何解释文字或 Markdown 代码块。"
    out = [dict(m) if isinstance(m, dict) else m for m in (messages or [])]
    for m in out:
        if isinstance(m, dict) and m.get("role") == "system":
            m["content"] = str(m.get("content") or "") + "\n" + note
            return out
    out.append({"role": "system", "content": note})
    return out


# ---------- JSON 结构校验（可选依赖 jsonschema；缺包用内置子集） ----------
# 提示词的字段约束靠模型自觉，这里给「结果会被当 JSON 用」的动作补一道体检。
# **只做诊断**：不通过也照样返回数据（下游有自己的缺字段兜底），但会写日志，
# 并按文档建议把问题带进下一次重试提示。
_JSON_SCHEMAS = {
    "review": {"type": "object", "required": ["ok"],
               "properties": {"ok": {"type": "boolean"},
                              "misses": {"type": "array"}}},
    "archive": {"type": "object", "required": ["summary"],
                "properties": {"summary": {"type": "string"}}},
}


try:                                    # 有 jsonschema 就用它（更全）
    import jsonschema as _jsonschema
except ImportError:                     # noqa: BLE001 - 缺包走内置子集
    _jsonschema = None


_TYPES = {"object": dict, "array": list, "string": str,
          "number": (int, float), "integer": int, "boolean": bool}


def _validate_builtin(data, schema: dict, path: str = "") -> str:
    """内置子集校验：type / required / properties / items / enum。返回 '' 或问题描述。"""
    if not isinstance(schema, dict):
        return ""
    want = schema.get("type")
    if want:
        want_list = want if isinstance(want, list) else [want]
        ok = False
        for w in want_list:
            py = _TYPES.get(w)
            if py and isinstance(data, py) \
                    and not (w in ("number", "integer")
                             and isinstance(data, bool)):
                ok = True
            elif w == "null" and data is None:
                ok = True
        if not ok:
            return f"{path or '根'}：类型应为 {want_list}，实际 {type(data).__name__}"
    if "enum" in schema and data not in schema["enum"]:
        return f"{path or '根'}：取值不在 {schema['enum']} 内"
    if isinstance(data, dict):
        for key in schema.get("required") or []:
            if key not in data:
                return f"缺少字段 {path + '.' if path else ''}{key}"
        for key, sub in (schema.get("properties") or {}).items():
            if key in data:
                bad = _validate_builtin(data[key], sub, f"{path}.{key}" if path
                                        else key)
                if bad:
                    return bad
    if isinstance(data, list) and isinstance(schema.get("items"), dict):
        for i, item in enumerate(data[:20]):
            bad = _validate_builtin(item, schema["items"], f"{path}[{i}]")
            if bad:
                return bad
    return ""


def validate_json(data, schema) -> str:
    """按 schema 校验（诊断用）。返回 '' 表示通过，否则是人话问题描述。"""
    if not schema:
        return ""
    if _jsonschema is not None:
        try:
            _jsonschema.validate(instance=data, schema=schema)
            return ""
        except Exception as e:                # noqa: BLE001 - ValidationError 等
            return str(e).split("\n")[0][:200]
    return _validate_builtin(data, schema)


def json_schema_for(action: str) -> dict:
    """动作 → JSON schema（没登记的动作返回 {}，即不校验）。"""
    return _JSON_SCHEMAS.get(str(action or ""), {})


def _thinking_block(cfg: dict) -> dict:
    """思考开关 → 请求参数（cfg["thinking"] is False → 关）。

    关：一律发 `thinking.type=disabled`（实测 MiMo 只认这一种关法，
    enable_thinking / reasoning_effort 都被忽略）。
    开：命中能力表的厂商显式发 enabled；其余厂商沿用「什么都不发」（吃各自默认）。"""
    cfg = cfg or {}
    if cfg.get("thinking") is False:
        return {"thinking": {"type": "disabled"}}
    spec = think_spec(cfg)
    block = {"thinking": {"type": "enabled"}} if spec.get("explicit_enable") else {}
    levels = (spec.get("effort_levels") or () if spec.get("explicit_enable")
              else tuple(cfg.get("model_reasoning_levels") or []))
    if levels:
        default_effort = "high" if "high" in levels else levels[0]
        effort = str(cfg.get("reasoning_effort") or default_effort).lower()
        block["reasoning_effort"] = effort if effort in levels else default_effort
    return block


def _echo_reasoning_once(body: dict) -> bool:
    """把 `reasoning` 补成接口要的 `reasoning_content`（最后一条 assistant）。

    回传要求是「有工具调用就必须带」——调用方拿不到思考时返回 False，
    由它决定改成关思考重试（保命，别整条链报 400）。"""
    msgs = body.get("messages")
    if not isinstance(msgs, list):
        return False
    for m in reversed(msgs):
        if not isinstance(m, dict) or m.get("role") != "assistant":
            continue
        if m.get("reasoning_content") or not m.get("reasoning"):
            return False
        m["reasoning_content"] = m["reasoning"]
        return True
    return False


def _auth_headers(cfg: dict) -> dict:
    headers = {"Content-Type": "application/json"}
    key = str((cfg or {}).get("api_key") or "").strip()
    if key:
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _has_key_or_local(cfg: dict) -> bool:
    if not cfg:
        return False
    if str(cfg.get("api_key") or "").strip():
        return True
    return is_local_llm_url(cfg.get("base_url") or "")


def _open_chat(base: str, cfg: dict, body: dict, timeout: int):
    """POST /chat/completions。带 thinking 被 400 拒绝时去掉该字段重试一次——
    不同 provider 字段支持不同，不能让一个开关把整条调用链打死。"""
    def post(obj):
        req = urllib.request.Request(
            f"{base}/chat/completions", data=json.dumps(obj).encode("utf-8"),
            method="POST",
            headers=_auth_headers(cfg))
        return urllib.request.urlopen(req, timeout=timeout)

    try:
        return post(body)
    except urllib.error.HTTPError as e:
        # 只在「可能与思考有关」时才读错误体：读一次就没了，而 _error_text 还要靠它
        # 做友好文案（Max Tokens 超限等），无关的 400 原样抛出去。
        spec = think_spec(cfg)
        if e.code != 400 or not ("thinking" in body
                                 or spec.get("echo_scope")
                                 or "response_format" in body):
            raise
        try:
            raw = e.read().decode("utf-8", "replace")
        except Exception:   # noqa: BLE001
            raw = ""
        try:
            e._dsh_body = raw        # 与 _http_body 的缓存约定对齐：上层照样能读到
        except Exception as e:   # noqa: BLE001
            log.debug("缓存错误体到异常对象失败（友好文案退化）：%s", e)
        # 网关不认 JSON 模式：记住它，去掉字段重试（下次这颗配置不再发）
        if "response_format" in body and ("response_format" in raw
                                          or "json_object" in raw):
            _JSON_MODE_REJECTED.add((base.rstrip("/"),
                                     str(body.get("model") or "")))
            logging.getLogger("vigil.llm").warning(
                "接口不认 response_format，已去掉该字段重试（之后不再发）")
            return post({k: v for k, v in body.items()
                         if k != "response_format"})
        # MiMo / DeepSeek 等：带工具调用的对话必须回传 reasoning_content，否则 400。
        # 我们回来的时候把思考存在 `reasoning` 上——就地补成接口要的字段再重试一次。
        if "reasoning_content" in raw:
            if _echo_reasoning_once(body):
                logging.getLogger("vigil.llm").warning(
                    "接口要求回传 reasoning_content（工具调用），已补齐后重试")
                return post(body)
            if "thinking" in body:
                # 拿不到思考（比如历史重建过）→ 这一轮关掉思考重试，别整条链挂掉
                logging.getLogger("vigil.llm").warning(
                    "拿不到 reasoning_content 可回传，本轮关闭思考重试")
                return post({k: v for k, v in body.items() if k != "thinking"})
        if "thinking" not in body or "thinking" not in raw:
            # 与 thinking 无关：原样抛出（错误体已缓存，文案不受影响）
            raise
        logging.getLogger("vigil.llm").warning(
            "接口不认 thinking 参数，已去掉该字段重试")
        return post({k: v for k, v in body.items() if k != "thinking"})


def _salvage_from_reasoning(reasoning: str) -> str:
    """思考里捞正文：有些模型把答案写进 reasoning_content，content 却是空。
    有 JSON 就抠 JSON，否则取最长非空段落。"""
    t = (reasoning or "").strip()
    if not t:
        return ""
    m = re.search(r"\{[\s\S]*\}", t)
    if m and len(m.group(0)) >= 20:
        return m.group(0)
    paras = [p.strip() for p in re.split(r"\n\s*\n", t) if p.strip()]
    if paras:
        return max(paras, key=len)
    return ""


def _note_llm_meta(meta, choice, data) -> None:
    """把 finish_reason / usage 回填给调用方（`meta` 可选出参）。

    `finish_reason == "length"` = 被输出上限截断：正文照样返回，但调用方
    必须能看出这是半成品——否则半截稿会静默当完整稿落库。"""
    if meta is None:
        return
    finish = (choice or {}).get("finish_reason")
    if finish:
        meta["finish_reason"] = finish
    meta["truncated"] = finish == "length"
    usage = (data or {}).get("usage")
    if isinstance(usage, dict) and usage:
        meta["usage"] = usage


def llm_call(messages: list, cfg: dict, *, temperature=None, max_tokens=None,
             meta: dict | None = None, json_mode: bool = False) -> tuple:
    """统一 OpenAI 兼容调用。返回 (文本|None, 错误|None)。瞬时失败自动重试一次。

    `meta` 为可选出参：回填 finish_reason / truncated / usage（截断检测与
    用量统计用），不改返回值形状，老调用方零改动。
    `json_mode`：结果会被当 JSON 解析的调用（细纲卡/存档/评审/总纲…）传 True，
    支持该能力的厂商会带上 response_format=json_object（语法必合法），
    只靠提示词约束字段结构。"""
    if not _has_key_or_local(cfg):
        return None, "未配置 API Key"
    base = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    model = cfg.get("model") or "gpt-4o-mini"
    params = llm_params(cfg)
    if temperature is not None:
        params["temperature"] = _clamp_cfg_num(temperature, 0.0, 1.5, params["temperature"])
    if max_tokens is not None:
        params["max_tokens"] = int(_clamp_cfg_num(max_tokens, 256, 10 ** 9, params["max_tokens"]))
    jb = _json_block(cfg, model, json_mode)
    if jb:
        # DeepSeek 硬要求：prompt 必须出现 json 字样，否则 JSON Output 会被拒
        messages = _ensure_json_word(messages)
    body = {
        "model": model,
        "messages": messages,
        "temperature": params["temperature"],
        "max_tokens": params["max_tokens"],
        **_thinking_block(cfg),
        **jb,
    }
    t0 = time.monotonic()
    log.info("llm_call 请求 model=%s temp=%s max_tokens=%s %s",
             model, body["temperature"], body["max_tokens"],
             _msgs_brief(messages))
    last_err = None
    for attempt in range(2):
        try:
            with _open_chat(base, cfg, body, params["timeout"]) as resp:
                data = json.loads(resp.read(2_000_000).decode("utf-8"))
            choice = (data.get("choices") or [{}])[0]
            _note_llm_meta(meta, choice, data)
            text = choice.get("message", {}).get("content")
            if not text:
                # 有些模型答案写在 reasoning 里、content 为空——先捞再谈重试
                reasoning = (data.get("choices") or [{}])[0].get(
                    "message", {}).get("reasoning_content") or ""
                salvaged = _salvage_from_reasoning(reasoning)
                if salvaged:
                    log.info("llm_call 完成（思考中捞稿）耗时%.1fs 正文%d字",
                             time.monotonic() - t0, len(salvaged))
                    return strip_code_fence(salvaged), None
                if jb:
                    # DeepSeek 的 JSON Output 有概率返回空 content（官方已知问题，
                    # 正在优化）：去掉 JSON 模式重试一次，别在这条路上死磕
                    log.warning("llm_call JSON 模式返回空 content，"
                                "去掉 response_format 重试")
                    t3, e3 = llm_call(messages, cfg, temperature=temperature,
                                      max_tokens=max_tokens, meta=meta)
                    if t3:
                        return t3, None
                    last_err = last_err or RuntimeError(e3 or "空正文")
                # 只吐思考/空正文：关思考重试一次（思考会吃光 max_tokens）
                if not (cfg or {}).get("thinking") is False:
                    log.warning("llm_call 空正文，关思考重试（思考 %d 字）",
                                len(reasoning or ""))
                    t2, e2 = llm_call(
                        messages, {**(cfg or {}), "thinking": False},
                        temperature=temperature, max_tokens=max_tokens, meta=meta)
                    if t2:
                        return t2, None
                    return None, e2 or "LLM 返回为空"
                log.warning("llm_call 完成 耗时%.1fs：LLM 返回为空",
                            time.monotonic() - t0)
                return None, "LLM 返回为空"
            log.info("llm_call 完成 耗时%.1fs 正文%d字",
                     time.monotonic() - t0, len(text))
            return strip_code_fence(text), None
        except Exception as e:
            last_err = e
            log.warning("llm_call 异常（第 %d 次）%s：%s",
                        attempt + 1, type(e).__name__, e)
            if attempt == 0:
                cap = _max_tokens_cap(e)
                if cap and cap < int(body.get("max_tokens") or 0):
                    log.warning("llm_call max_tokens=%s 超出模型上限，"
                                "钳位到 %d 重试", body.get("max_tokens"), cap)
                    body["max_tokens"] = cap
                    continue
                if _retryable(e):
                    time.sleep(0.8)
                    continue
            break
    log.warning("llm_call 失败 耗时%.1fs：%s",
                time.monotonic() - t0, _error_text(last_err) if last_err else "-")
    return None, _error_text(last_err) if last_err else "LLM 调用失败"


def llm_tool_turn(messages: list, cfg: dict, *, tools: list,
                  temperature=None, max_tokens=None, on_content=None,
                  on_reasoning=None, meta: dict | None = None,
                  checkpoint=None, on_arguments=None) -> tuple:
    """带 tools 的单轮调用：内部走 SSE 流式。

    非流式要等整段产出生成完才回包——bible/细纲这类上万 token 的大 JSON
    必然撞 socket 读超时（实测 bible_from_synopsis 93s 超时）；流式边生成
    边收，超时只约束相邻块间隔。
    on_reasoning(累计思考) 逐块回调（思考实时可见，别让界面像卡死）。
    返回 (message | None, 错误 | None)；message 为 OpenAI 兼容
    {"role":"assistant","content":str|None,"tool_calls":[...]}。
    无工具且未要求增量回调时，保留普通 llm_call 的兼容路径。
    checkpoint 在流读取和重试前检查暂停/取消，返回 False 即停止。"""
    if not tools and not (on_content or on_reasoning or checkpoint):
        text, err = llm_call(messages, cfg, temperature=temperature,
                             max_tokens=max_tokens, meta=meta)
        if err:
            return None, err
        return {"role": "assistant", "content": text or ""}, None
    if not _has_key_or_local(cfg):
        return None, "未配置 API Key"
    base = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    model = cfg.get("model") or "gpt-4o-mini"
    params = llm_params(cfg)
    if temperature is not None:
        params["temperature"] = _clamp_cfg_num(temperature, 0.0, 1.5, params["temperature"])
    if max_tokens is not None:
        params["max_tokens"] = int(_clamp_cfg_num(max_tokens, 256, 10 ** 9, params["max_tokens"]))
    body = {
        "model": model,
        "messages": messages,
        "temperature": params["temperature"],
        "max_tokens": params["max_tokens"],
        "stream": True,
        **({"tools": tools, "tool_choice": "auto"} if tools else {}),
        **_thinking_block(cfg),
    }
    t0 = time.monotonic()
    log.info("llm_tool_turn 请求 model=%s temp=%s max_tokens=%s tools=[%s] %s",
             model, body["temperature"], body["max_tokens"],
             _tools_brief(tools), _msgs_brief(messages))
    last_err = None
    for attempt in range(2):
        try:
            if checkpoint and not checkpoint():
                return None, "已停止编排"
            content_parts: list = []
            reason_parts: list = []
            tool_acc: dict = {}
            finish_reason = None      # 撞输出上限时是 "length"：参数的 JSON 会被切断
            with _open_chat(base, cfg, body, params["timeout"]) as resp:
                for raw in resp:
                    if checkpoint and not checkpoint():
                        return None, "已停止编排"
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    chunk = line[5:].strip()
                    if chunk == "[DONE]":
                        break
                    try:
                        data = json.loads(chunk)
                    except ValueError:
                        continue
                    choice = (data.get("choices") or [{}])[0]
                    delta = choice.get("delta") or {}
                    if choice.get("finish_reason"):
                        finish_reason = choice["finish_reason"]
                    if delta.get("reasoning_content"):
                        reason_parts.append(delta["reasoning_content"])
                        if on_reasoning:
                            try:
                                on_reasoning("".join(reason_parts))
                            except Exception as e:   # noqa: BLE001
                                log.debug("思考流回调抛错（不中断流式）：%s", e)
                    content = delta.get("content") or delta.get("text")
                    if content:
                        content_parts.append(content)
                        if on_content:
                            try:
                                on_content("".join(content_parts))
                            except Exception as e:   # noqa: BLE001
                                log.debug("内容流回调抛错（不中断流式）：%s", e)
                    # 流式 tool_calls：按 index 聚合 id/name/arguments 片段
                    for tc in (delta.get("tool_calls") or []):
                        if not isinstance(tc, dict):
                            continue
                        try:
                            idx = int(tc.get("index"))
                        except (TypeError, ValueError):
                            idx = 0
                        acc = tool_acc.setdefault(idx, {
                            "id": "", "type": "function",
                            "function": {"name": "", "arguments": ""}})
                        if tc.get("id"):
                            acc["id"] = tc["id"]
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            acc["function"]["name"] += fn["name"]
                        if fn.get("arguments"):
                            acc["function"]["arguments"] += fn["arguments"]
                            if on_arguments:
                                on_arguments(len(acc["function"]["arguments"]))
            tool_calls = []
            for k in sorted(tool_acc):
                acc = tool_acc[k]
                if acc["function"].get("name"):
                    if not acc.get("id"):
                        acc["id"] = f"call_{k}"
                    tool_calls.append(acc)
            reasoning = "".join(reason_parts)
            content = strip_code_fence("".join(content_parts))
            msg: dict = {"role": "assistant", "content": content or ""}
            if tool_calls:
                msg["tool_calls"] = tool_calls
            if reasoning:
                msg["reasoning"] = reasoning
                # MiMo（带 tool_calls 时）/ DeepSeek（请求带 tools 时）必须原样回传
                # reasoning_content，否则下一轮 400；缺了上下文也不完整
                if should_echo_reasoning(cfg or {}, bool(tools), bool(tool_calls)):
                    msg["reasoning_content"] = reasoning
            if tool_calls or content:
                log.info("llm_tool_turn 完成 耗时%.1fs 正文%d字 思考%d字 "
                         "tool_calls=%s",
                         time.monotonic() - t0, len(content),
                         len(reasoning),
                         ",".join(t["function"]["name"] for t in tool_calls) or "-")
                _note_llm_meta(meta, {"finish_reason": finish_reason}, None)
                return msg, None
            # 只吐思考没正文：关思考重试一次，与 llm_call 同款
            if reasoning and not (cfg or {}).get("thinking") is False:
                return llm_tool_turn(
                    messages, {**(cfg or {}), "thinking": False},
                    tools=tools, temperature=temperature,
                    max_tokens=max_tokens, on_content=on_content,
                    on_reasoning=on_reasoning, meta=meta,
                    checkpoint=checkpoint, on_arguments=on_arguments)
            return None, "LLM 返回为空"
        except Exception as e:
            last_err = e
            log.warning("llm_tool_turn 异常（第 %d 次）%s：%s",
                        attempt + 1, type(e).__name__, e)
            if attempt == 0:
                cap = _max_tokens_cap(e)
                if cap and cap < int(body.get("max_tokens") or 0):
                    log.warning("llm_tool_turn max_tokens=%s 超出模型上限，"
                                "钳位到 %d 重试", body.get("max_tokens"), cap)
                    body["max_tokens"] = cap
                    continue
                if _retryable(e):
                    time.sleep(0.8)
                    continue
            break
    log.warning("llm_tool_turn 失败 耗时%.1fs：%s",
                time.monotonic() - t0,
                _error_text(last_err) if last_err else "-")
    return None, _error_text(last_err) if last_err else "LLM 调用失败"


def _few_shot_block(cfg: dict, kind: str = "weekly") -> str:
    """设置里的参考样例 → user 消息前缀（few-shot 比空描述有效得多）。

    每类报告有自己的内置样例；用户覆盖为空时按 kind 回落，不再拿周报样例
    去教月报/季报/年报。"""
    ex = str((cfg or {}).get("examples") or "").strip()[:8000]
    if not ex:
        ex = str(DEFAULT_EXAMPLES.get(kind) or DEFAULT_WEEKLY_EXAMPLE).strip()
    if not ex:
        return ""
    return f"【参考范例（只学结构与语气，禁止照抄事实）】\n{ex}\n\n"


def _split_segments(md: str) -> list:
    """按 ## 切段；无正文段时返回整篇。"""
    lines = md.splitlines(keepends=True)
    segs, cur = [], []
    for line in lines:
        if line.startswith("## ") and cur and any(x.strip() for x in cur):
            segs.append("".join(cur))
            cur = [line]
        else:
            cur.append(line)
    if cur:
        segs.append("".join(cur))
    return segs or [md]


def _polish_once(md: str, system: str, cfg: dict, note: str = "",
                 kind: str = "weekly") -> tuple:
    user = f"{_few_shot_block(cfg, kind)}【当前报告】\n{md}{note}"
    return llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        cfg, temperature=_clamp_cfg_num(cfg.get("temperature"), 0.0, 1.5, 0.3),
    )


# 结构校验没过时追加的纠错提示，带它重试一次再失败才回落模板
_STRUCT_FIX_NOTE = (
    "\n\n【纠错】上一稿未通过结构校验：丢了模板的日期标题、## 章节或篇幅缩水太多。"
    "请重新输出完整 Markdown：原样保留模板的 H1 标题和全部 ## 章节标题，"
    "只润色章节内的文字。"
)


def llm_call_stream(messages: list, cfg: dict, *, temperature=None,
                    max_tokens=None, on_delta=None, _clamped=False,
                    meta: dict | None = None) -> tuple:
    """流式版 llm_call（SSE）。on_delta(累计正文, 累计思考) 逐块回调；
    思考内容取 reasoning_content 字段（DeepSeek-R1 等推理模型）。
    返回 (正文, 思考, 错误|None)；`meta` 可选回填 finish_reason/truncated。"""
    if not _has_key_or_local(cfg):
        return "", "", "未配置 API Key"
    base = (cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    model = cfg.get("model") or "gpt-4o-mini"
    params = llm_params(cfg)
    if temperature is not None:
        params["temperature"] = _clamp_cfg_num(temperature, 0.0, 1.5, params["temperature"])
    body = {
        "model": model,
        "messages": messages,
        "temperature": params["temperature"],
        "max_tokens": int(_clamp_cfg_num(max_tokens, 256, 10 ** 9, params["max_tokens"])),
        "stream": True,
        **_thinking_block(cfg),
    }
    t0 = time.monotonic()
    log.info("llm_call_stream 请求 model=%s temp=%s max_tokens=%s %s",
             model, body["temperature"], body["max_tokens"],
             _msgs_brief(messages))
    text_parts: list[str] = []
    reason_parts: list[str] = []
    finish_reason = None
    try:
        with _open_chat(base, cfg, body, params["timeout"]) as resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                chunk = line[5:].strip()
                if chunk == "[DONE]":
                    break
                try:
                    data = json.loads(chunk)
                except ValueError:
                    continue
                choice = (data.get("choices") or [{}])[0]
                delta = choice.get("delta") or {}
                if delta.get("reasoning_content"):
                    reason_parts.append(delta["reasoning_content"])
                # 兼容非标准接口：部分服务商把正文放在 delta.text
                content = delta.get("content") or delta.get("text")
                if content:
                    text_parts.append(content)
                if choice.get("finish_reason"):
                    finish_reason = choice["finish_reason"]
                if on_delta:
                    on_delta("".join(text_parts), "".join(reason_parts))
    except Exception as e:   # noqa: BLE001 - 中断也返回已收到的部分
        cap = _max_tokens_cap(e)
        if cap and not text_parts and not _clamped:
            log.warning("llm_call_stream max_tokens=%s 超出模型上限，"
                        "钳位到 %d 重试", body.get("max_tokens"), cap)
            return llm_call_stream(messages, cfg, temperature=temperature,
                                   max_tokens=cap, on_delta=on_delta,
                                   _clamped=True)
        log.warning("llm_call_stream 中断 耗时%.1fs 已收正文%d字：%s",
                    time.monotonic() - t0, len("".join(text_parts)), e)
        return "".join(text_parts), "".join(reason_parts), \
            _error_text(e) or "流式调用失败"
    text = "".join(text_parts)
    _note_llm_meta(meta, {"finish_reason": finish_reason}, None)
    if not text:
        reasoning = "".join(reason_parts)
        # 截断在思考上（finish_reason=length）：思考只写了个开头，是半成品，
        # 不能当正文捞（曾把「思考中」捞成正文）——交给下面的耗尽诊断报错
        salvaged = ("" if finish_reason == "length"
                    else _salvage_from_reasoning(reasoning))
        if salvaged:
            return salvaged, reasoning, None
        # 只吐思考没正文：多半是思考吃光了 max_tokens——关思考重试一次
        if reasoning and not (cfg or {}).get("thinking") is False:
            retry_cfg = {**(cfg or {}), "thinking": False}
            t2, r2, e2 = llm_call_stream(
                messages, retry_cfg, temperature=temperature,
                max_tokens=max_tokens, on_delta=on_delta)
            if t2:
                return t2, reasoning + r2, None
            # 重试也空：保留首版思考原文——拼接重试残渣会让诊断里的
            # 「思考 N 字」失真（且重试响应往往同样被截断）
        if reasoning:
            return "", reasoning, (
                f"模型只输出了思考内容（{len(reasoning)} 字）没有正文——"
                "通常是输出上限被推理耗尽：请到 设置 → AI 设置 调大 Max Tokens，"
                "或关闭深度思考/换非推理模型")
        if finish_reason == "length":
            return "", reasoning, "输出被截断（finish_reason=length）且无正文：请调大 Max Tokens"
        log.warning("llm_call_stream 完成 耗时%.1fs：LLM 返回为空",
                    time.monotonic() - t0)
        return "", reasoning, "LLM 返回为空（接口未返回正文，请检查模型名是否正确）"
    log.info("llm_call_stream 完成 耗时%.1fs 正文%d字 思考%d字 finish=%s",
             time.monotonic() - t0, len(text), len("".join(reason_parts)),
             finish_reason or "-")
    return text, "".join(reason_parts), None


def llm_polish(md: str, cfg: dict, kind: str = "weekly") -> tuple:
    """润色报告。返回 (润色结果|None, 错误|None)；未启用时 (None, None)。
    结构校验没过会带纠错提示重试一次，仍失败返回 (None, 错误) 让调用方回落模板。"""
    if not (cfg and cfg.get("enabled") and cfg.get("api_key")):
        return None, None
    if kind == "daily":
        return None, None  # 日报固定走模板，不进 LLM
    system = build_system(kind if kind in _SYSTEM_BASE else "weekly", cfg)
    # 分段润色：周期报告按 ## 拆开，单段失败保留原文，整体更稳
    if cfg.get("segmented") and kind in report_period.REPORT_KINDS and len(md) > 1200:
        segs = _split_segments(md)
        if len(segs) >= 3:
            out_parts, any_ok, first_err = [], False, None
            for seg in segs:
                polished, err = _polish_once(seg, system, cfg, kind=kind)
                if polished and keeps_report_structure(seg, polished, kind=kind):
                    out_parts.append(polished)
                    any_ok = True
                else:
                    first_err = first_err or err
                    out_parts.append(seg)
            if any_ok:
                # 每段已被 strip 掉尾换行，必须补分隔再拼，否则下一段的 ##
                # 粘在上一行行尾，Markdown 不再当标题，内容会塌进上一个标题里
                return "\n\n".join(p.strip() for p in out_parts), None
            return None, first_err or "分段润色均未通过结构校验"
    text, err = _polish_once(md, system, cfg, kind=kind)
    if err or not text:
        return None, err
    if keeps_report_structure(md, text, kind=kind):
        return text, None
    retry, rerr = _polish_once(md, system, cfg, note=_STRUCT_FIX_NOTE, kind=kind)
    if retry and keeps_report_structure(md, retry, kind=kind):
        return retry, None
    return None, rerr or "两次润色均未通过结构校验"


def llm_test(cfg: dict) -> tuple:
    """测试模型连通性。返回 (回复|None, 错误|None)。"""
    system = build_system("test", cfg)
    return llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": "连接测试：请只回复两个字：成功"}],
        {**cfg, "enabled": True}, temperature=0.0, max_tokens=32,
    )


REFINE_PRESETS = {
    "compress": "压缩篇幅，保留关键结论与数据，去掉重复表述，仍保持章节结构。",
    "impact": "补强成果与影响：量化结果、突出推进与交付，语气专业不浮夸。",
    "split": "按「研发 / 协作 / 问题与风险」重组内容，便于向上汇报。",
    "polish": "通顺润色，修正口语与错别字，保持全部事实，不编造。",
}


REFINE_HISTORY_MAX = 40     # 最多携带的历史条数（真闸门是上下文预算，见 context_budget）
REFINE_CONTENT_MAX = 8000   # 单条历史正文上限


def llm_refine(md: str, instruction: str, cfg: dict, history: list = None,
               *, storage=None, chat_key: str = "", few_shot: bool = True,
               few_shot_kind: str = "weekly") -> tuple:
    """对话式精修报告。history: [{role, content}]；返回 (结果|None, 错误|None)。

    带 `storage` 时走统一上下文预算（`context_budget`）：越过临界就把最早的几轮
    折成摘要拼进 system。当前报告全文每次都占大头，所以把它算进固定开销——
    光看历史条数会误判「还没超限」。devlog 的单次润色没有历史，不传 storage。
    """
    if not (cfg and cfg.get("enabled") and cfg.get("api_key")):
        return None, "未配置可用的 LLM，请到设置 → LLM 润色填写"
    if not (instruction or "").strip():
        return None, "请填写精修要求"
    system = build_system("refine", cfg)
    few = _few_shot_block(cfg, few_shot_kind) if few_shot else ""
    body = f"{few}【当前报告】\n{md}\n\n【精修要求】\n{instruction.strip()}"
    hist = []
    for h in (history or [])[-REFINE_HISTORY_MAX:]:
        if not isinstance(h, dict):
            continue
        role = "assistant" if h.get("role") == "assistant" else "user"
        content = str(h.get("content") or "")[:REFINE_CONTENT_MAX]
        if content:
            hist.append({"role": role, "content": content})
    from . import context_budget as cb
    kept, summary = cb.fit_history(
        hist, cfg=cfg, storage=storage, tag="报告精修", cache_key=chat_key,
        overhead_tokens=cb.estimate_tokens(system) + cb.estimate_tokens(body))
    messages = [{"role": "system", "content": system + cb.summary_block(summary)}]
    messages.extend(kept)
    messages.append({"role": "user", "content": body})
    # 精修预设允许改结构（如「拆结构」），温度略高一点
    text, err = llm_call(messages, cfg, temperature=0.35)
    if err:
        return None, err
    text = (text or "").strip()
    if not text:
        return None, "LLM 返回为空"
    return text, None


def generate(storage, kind: str, period: str, save: bool = True,
             use_llm=None, scope=None, project_ids=None,
             generated_by: str = "manual") -> dict:
    """生成报告（daily|weekly|monthly|quarterly|annual）。

    - 日报固定模板；周/月/季/年可走 LLM，结构校验失败自动回落模板；
    - scope/project_ids 控制生成范围（默认 work，个人项目不进自动报告）；
    - save=False 时不落库（预览确认流）；meta 记录范围、覆盖与来源；
    - 返回 {md, template_md, source, llm_error, meta}。
    """
    if kind != "daily" and kind not in report_period.REPORT_KINDS:
        raise ValueError("不支持的报告类型")
    meta = {}
    if kind == "daily":
        period = str(period or "").strip()
        template_md = build_daily(storage, period)
        meta = {"scope": None, "source": "template", "coverage": [],
                "generated_by": generated_by}
    else:
        period = report_period.normalize_period(kind, period)
        built = build_periodic_report(
            storage, kind, period, scope=scope, project_ids=project_ids,
            generated_by=generated_by)
        template_md = built["template_md"]
        meta = built["meta"]
    md = template_md
    source = "template"
    err = None
    from .settings_contract import llm_config
    cfg = llm_config(storage, "report",
                     scene_cfg=report_kind_llm_config(storage, kind))
    if use_llm is False:
        cfg["enabled"] = False
    elif use_llm is True:
        cfg["enabled"] = True
    if kind == "daily":
        cfg["enabled"] = False  # 日报固定走模板，不进 LLM
    if cfg.get("enabled") and cfg.get("api_key"):
        polished, err = llm_polish(template_md, cfg, kind=kind)
        if polished and keeps_report_structure(template_md, polished, kind=kind):
            md, source = polished, "llm"
        else:
            err = err or "LLM 输出未通过结构校验，已使用模板"
            print(f"[vigil] LLM 润色失败，使用模板文本：{err}")
    # source 记「这次是模板还是 LLM 出的稿」；build_source 保留素材来源
    # （raw / reports / mixed / digest），两个口径别互相覆盖
    meta["build_source"] = meta.get("source") or "raw"
    meta["source"] = source
    if save:
        storage.save_report(kind, period, md,
                            meta=json.dumps(meta, ensure_ascii=False))
    return {"md": md, "template_md": template_md, "source": source,
            "llm_error": err, "meta": meta}
