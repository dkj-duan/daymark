"""LLM 厂商能力表、本地地址判定、思考协议与 JSON 结构校验。

从 vigil/reports.py 拆出，作为全站多厂商 OpenAI 兼容能力的单一真源；
vigil/reports.py 保持重导出以兼容历史调用与单测。
"""
from __future__ import annotations

from urllib.parse import urlsplit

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
        "model": "kimi-k2.5",
        "models": [
            "kimi-k2.5", "kimi-k2-thinking", "kimi-k2-0905-preview",
            "kimi-latest", "moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k",
        ],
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
    host = (urlsplit(str(base_url or "").strip()).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1") or host.endswith(".localhost")


# ---------- 思考参数形态（按厂商） ----------

_THINK_SPECS = {
    "mimo": {"explicit_enable": True, "echo_scope": "calls"},
    "deepseek": {"explicit_enable": True, "echo_scope": "tools",
                 "effort_levels": ("low", "high", "max")},
}
_MIMO_HOSTS = ("xiaomimimo.com",)
_DEEPSEEK_HOSTS = ("api.deepseek.com",)


def think_spec(cfg: dict) -> dict:
    """当前连接用的思考参数形态；没覆盖的厂商返回 {}（沿用老行为）。"""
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
    """这条 assistant 消息要不要把思考回传成 reasoning_content。"""
    scope = think_spec(cfg).get("echo_scope")
    if scope == "calls":
        return bool(has_tool_calls)
    if scope == "tools":
        return bool(tools_present)
    return False


# ---------- 结构化输出（JSON 模式） ----------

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
    if want and json_mode_supported(cfg, model):
        return {"response_format": {"type": "json_object"}}
    return {}


def _ensure_json_word(messages: list) -> list:
    """DeepSeek 硬要求：开 JSON Output 时 prompt 里必须出现 json 字样。"""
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

_JSON_SCHEMAS = {
    "review": {"type": "object", "required": ["ok"],
               "properties": {"ok": {"type": "boolean"},
                              "misses": {"type": "array"}}},
    "archive": {"type": "object", "required": ["summary"],
                "properties": {"summary": {"type": "string"}}},
}

try:
    import jsonschema as _jsonschema
except ImportError:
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
        except Exception as e:
            return str(e).split("\n")[0][:200]
    return _validate_builtin(data, schema)


def json_schema_for(action: str) -> dict:
    return _JSON_SCHEMAS.get(str(action or ""), {})
