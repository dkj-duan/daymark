"""统一翻译服务（多引擎：AI 大模型 / 有道智云 / 百度翻译 / 腾讯 TMT / Google 翻译）。

设计：
- 零额外 SDK 依赖：有道/百度/腾讯/Google 全部走标准库 urllib + hashlib/hmac；
- 速度优先：传统机翻批量请求典型延迟 150~500ms（比 LLM 快 5~20 倍）；
- 智能过滤：原位翻译跳过纯数字/符号/短单位，减少请求量并避免误改技术数字；
- 内存 LRU 缓存：同引擎同语种重复翻译 0ms 返回；
- AI 模式优化：强制关闭非必要的思考链并启用 json_mode。
"""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

log = logging.getLogger("vigil.translate")

MAX_INPUT_CHARS = 6000
TEMPERATURE = 0.2
HTTP_TIMEOUT = 10.0
_LANG_NAMES = {"zh": "中文", "en": "英文"}

ENGINE_LABELS = {
    "ai": "AI 模型",
    "youdao": "有道翻译",
    "baidu": "百度翻译",
    "tencent": "腾讯翻译",
    "google": "Google 翻译",
}

PROVIDER_SIGNUP_URLS = {
    "youdao": "https://ai.youdao.com/",
    "baidu": "https://fanyi-api.baidu.com/",
    "tencent": "https://console.cloud.tencent.com/tmt",
    "google": "https://console.cloud.google.com/apis/library/translate.googleapis.com",
}

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")
_SKIP_UNIT_RE = re.compile(r"^[\d\s.,:%+\-*/=<>()\[\]{}'\"`~!@#$^&|\\;:?·—–…°]+$")
_SKIP_SHORT_METRIC_RE = re.compile(r"^\d+(?:\.\d+)?\s*(?:px|ms|s|m|h|kb|mb|gb|tb|fps|hz|%|vw|vh)$", re.I)

_CACHE: OrderedDict = OrderedDict()
_CACHE_LOCK = threading.Lock()
_CACHE_MAX = 128


def target_instruction(target: str) -> str:
    """目标语种 → 指令文本（纯函数，可测）。auto = 中英互译。"""
    if target in _LANG_NAMES:
        return f"把下面的文字翻译成{_LANG_NAMES[target]}"
    return "翻译下面的文字：原文是中文就翻成英文，否则翻成中文"


def resolve_target_lang(texts: list[str], target: str = "auto") -> str:
    """将 auto 解析成实际目标语言 ('zh' 或 'en')。"""
    if target in ("zh", "en"):
        return target
    joined = " ".join(texts or [])
    cjk = len(_CJK_RE.findall(joined))
    lat = len(_LATIN_RE.findall(joined))
    return "en" if cjk > 0 and cjk * 2 >= max(1, lat) else "zh"


def needs_translation(text: str) -> bool:
    """判断一行 OCR 文字是否值得送翻译（跳过纯数字/符号/短度量单位）。"""
    s = str(text or "").strip()
    if not s:
        return False
    if _SKIP_UNIT_RE.match(s) or _SKIP_SHORT_METRIC_RE.match(s):
        return False
    return bool(_CJK_RE.search(s) or _LATIN_RE.search(s))


def active_engine_label(storage) -> str:
    """返回当前生效翻译引擎的友好显示名（用于原位翻译提示）。"""
    try:
        from .settings_contract import ai_scene_settings
        sc = ai_scene_settings(storage, "translate")
        eng = str(sc.get("engine") or "ai").lower()
        return ENGINE_LABELS.get(eng, "AI 模型")
    except Exception:
        return "AI 模型"


def _cache_get(key):
    with _CACHE_LOCK:
        val = _CACHE.get(key)
        if val is not None:
            _CACHE.move_to_end(key)
        return val


def _cache_set(key, val):
    with _CACHE_LOCK:
        _CACHE[key] = val
        _CACHE.move_to_end(key)
        while len(_CACHE) > _CACHE_MAX:
            _CACHE.popitem(last=False)


_DIRECT_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _urlopen(req, timeout: float = HTTP_TIMEOUT, *, direct: bool = False):
    """国内机翻直连（绕过 Clash 等系统代理，延迟从 16~37s 降至 <100ms）；海外（Google）走默认代理。"""
    if direct:
        return _DIRECT_OPENER.open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def _http_post_json(url: str, payload: dict, headers: dict | None = None,
                    timeout: float = HTTP_TIMEOUT, *, direct: bool = False) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/json; charset=utf-8", **(headers or {})},
        method="POST",
    )
    try:
        with _urlopen(req, timeout=timeout, direct=direct) as resp:
            return json.loads(resp.read(2_000_000).decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read(4000).decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {e.code}: {raw[:180]}") from e


def _http_post_form(url: str, form: dict, timeout: float = HTTP_TIMEOUT,
                    *, direct: bool = False) -> dict:
    data = urllib.parse.urlencode(form).encode("utf-8")
    req = urllib.request.Request(
        url, data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded; charset=utf-8"},
        method="POST",
    )
    try:
        with _urlopen(req, timeout=timeout, direct=direct) as resp:
            return json.loads(resp.read(2_000_000).decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read(4000).decode("utf-8", "replace")
        raise RuntimeError(f"HTTP {e.code}: {raw[:180]}") from e


# ---------- 4 大高速机翻引擎（标准库零依赖） ----------

def _youdao_truncate(q: str) -> str:
    n = len(q)
    return q if n <= 20 else f"{q[:10]}{n}{q[-10:]}"


def _translate_youdao(texts: list[str], target: str, creds: dict) -> list[str]:
    app_key = str(creds.get("app_key") or "").strip()
    app_secret = str(creds.get("app_secret") or "").strip()
    if not app_key or not app_secret:
        raise ValueError("有道翻译未配置 AppKey 或 AppSecret")
    to_lang = "zh-CHS" if target == "zh" else "en"
    joined = "\n".join(texts)

    def _call_one(q: str) -> str:
        salt = uuid.uuid4().hex
        curtime = str(int(time.time()))
        sign_raw = f"{app_key}{_youdao_truncate(q)}{salt}{curtime}{app_secret}"
        sign = hashlib.sha256(sign_raw.encode("utf-8")).hexdigest()
        data = _http_post_form("https://openapi.youdao.com/api", {
            "q": q, "from": "auto", "to": to_lang,
            "appKey": app_key, "salt": salt, "sign": sign,
            "signType": "v3", "curtime": curtime,
        }, direct=True)
        if str(data.get("errorCode")) != "0":
            raise RuntimeError(f"有道错误码 {data.get('errorCode')}")
        arr = data.get("translation") or []
        return str(arr[0] if arr else "")

    if len(texts) == 1:
        return [_call_one(texts[0])]
    res = _call_one(joined)
    lines = res.split("\n")
    if len(lines) == len(texts):
        return [x.strip() or orig for x, orig in zip(lines, texts)]
    # 若有道合并/拆行导致行数不一致，逐行兜底（保底精确对应）
    return [_call_one(t).strip() or t for t in texts]


def _translate_baidu(texts: list[str], target: str, creds: dict) -> list[str]:
    app_id = str(creds.get("app_id") or "").strip()
    secret = str(creds.get("secret_key") or "").strip()
    if not app_id or not secret:
        raise ValueError("百度翻译未配置 AppID 或密钥")
    to_lang = "zh" if target == "zh" else "en"
    # 剥离单条文本内的换行，避免破坏批量换行分隔边界
    clean_texts = [re.sub(r"[\r\n]+", " ", str(t or "")).strip() for t in texts]

    def _call(q: str) -> list[str]:
        last_err: Exception | None = None
        for attempt in range(3):
            salt = str(random.randint(100000, 99999999))
            sign = hashlib.md5(f"{app_id}{q}{salt}{secret}".encode("utf-8")).hexdigest()
            data = _http_post_form("https://fanyi-api.baidu.com/api/trans/vip/translate", {
                "q": q, "from": "auto", "to": to_lang,
                "appid": app_id, "salt": salt, "sign": sign,
            }, direct=True)
            code = str(data.get("error_code") or "")
            if code == "54003" and attempt < 2:
                # 免费版 QPS 受限，稍等后重试
                last_err = RuntimeError(f"百度错误 {code}: {data.get('error_msg') or ''}")
                time.sleep(1.05)
                continue
            if code:
                raise RuntimeError(f"百度错误 {code}: {data.get('error_msg') or ''}")
            items = data.get("trans_result") or []
            return [str(it.get("dst") or "").strip() for it in items]
        raise last_err or RuntimeError("百度翻译请求失败")

    if len(clean_texts) == 1:
        out = _call(clean_texts[0])
        return ["\n".join(out).strip() or texts[0]] if out else [texts[0]]

    out = _call("\n".join(clean_texts))
    if len(out) == len(clean_texts):
        return [a or b for a, b in zip(out, texts)]

    # 百度有时会把多行合并进 1 条 dst（内部仍保留 \n），优先零额外请求拆回
    if len(out) == 1 and "\n" in out[0]:
        parts = [p.strip() for p in out[0].split("\n") if p.strip()]
        if len(parts) == len(clean_texts):
            return [a or b for a, b in zip(parts, texts)]

    # 确实丢失分隔边界时自动降级逐条翻译，彻底避免「返回行数不匹配」
    log.warning("百度批量翻译返回行数不匹配（%d/%d），自动降级逐条翻译", len(out), len(clean_texts))
    fallback: list[str] = []
    for orig, q in zip(texts, clean_texts):
        if not q:
            fallback.append(orig)
            continue
        single = _call(q)
        fallback.append(" ".join(single).strip() or orig)
    return fallback


def _tc3_hmac(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _translate_tencent(texts: list[str], target: str, creds: dict) -> list[str]:
    sid = str(creds.get("secret_id") or "").strip()
    skey = str(creds.get("secret_key") or "").strip()
    if not sid or not skey:
        raise ValueError("腾讯翻译未配置 SecretId 或 SecretKey")
    service = "tmt"
    host = "tmt.tencentcloudapi.com"
    action = "TextTranslateBatch"
    version = "2018-03-21"
    region = "ap-guangzhou"
    to_lang = "zh" if target == "zh" else "en"
    payload = json.dumps({
        "Source": "auto",
        "Target": to_lang,
        "ProjectId": 0,
        "SourceTextList": texts,
    }, ensure_ascii=False)
    ts = int(time.time())
    date = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
    ct = "application/json; charset=utf-8"
    canonical_headers = f"content-type:{ct}\nhost:{host}\n"
    signed_headers = "content-type;host"
    hashed_payload = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    canonical_request = (
        f"POST\n/\n\n{canonical_headers}\n{signed_headers}\n{hashed_payload}"
    )
    credential_scope = f"{date}/{service}/tc3_request"
    string_to_sign = (
        f"TC3-HMAC-SHA256\n{ts}\n{credential_scope}\n"
        f"{hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()}"
    )
    secret_date = _tc3_hmac(("TC3" + skey).encode("utf-8"), date)
    secret_service = _tc3_hmac(secret_date, service)
    secret_signing = _tc3_hmac(secret_service, "tc3_request")
    signature = hmac.new(secret_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()
    auth = (
        f"TC3-HMAC-SHA256 Credential={sid}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )
    req = urllib.request.Request(
        f"https://{host}/", data=payload.encode("utf-8"),
        headers={
            "Authorization": auth, "Content-Type": ct, "Host": host,
            "X-TC-Action": action, "X-TC-Timestamp": str(ts),
            "X-TC-Version": version, "X-TC-Region": region,
        },
        method="POST",
    )
    try:
        with _urlopen(req, timeout=HTTP_TIMEOUT, direct=True) as resp:
            data = json.loads(resp.read(2_000_000).decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw = e.read(4000).decode("utf-8", "replace")
        raise RuntimeError(f"腾讯 HTTP {e.code}: {raw[:180]}") from e
    body = data.get("Response") or {}
    if body.get("Error"):
        err = body["Error"]
        raise RuntimeError(f"腾讯错误 {err.get('Code')}: {err.get('Message')}")
    out = [str(x or "").strip() for x in (body.get("TargetTextList") or [])]
    if len(out) != len(texts):
        raise RuntimeError(f"腾讯返回条数不匹配（{len(out)}/{len(texts)}）")
    return [a or b for a, b in zip(out, texts)]


def _translate_google(texts: list[str], target: str, creds: dict) -> list[str]:
    api_key = str(creds.get("api_key") or "").strip()
    if not api_key:
        raise ValueError("Google 翻译未配置 API Key")
    to_lang = "zh-CN" if target == "zh" else "en"
    url = f"https://translation.googleapis.com/language/translate/v2?key={urllib.parse.quote(api_key)}"
    data = _http_post_json(url, {"q": texts, "target": to_lang, "format": "text"})
    if data.get("error"):
        raise RuntimeError(f"Google 错误：{data['error'].get('message') or data['error']}")
    items = (data.get("data") or {}).get("translations") or []
    out = [str(it.get("translatedText") or "").strip() for it in items]
    if len(out) != len(texts):
        raise RuntimeError(f"Google 返回条数不匹配（{len(out)}/{len(texts)}）")
    return [a or b for a, b in zip(out, texts)]


_PROVIDER_DISPATCH = {
    "youdao": _translate_youdao,
    "baidu": _translate_baidu,
    "tencent": _translate_tencent,
    "google": _translate_google,
}


def build_messages(text: str, target: str = "auto",
                   system_extra: str = "") -> list:
    """拼 AI 翻译消息（纯函数，可测）。"""
    system = ("你是专业翻译引擎。只输出译文本身——不要解释、不要引号包裹、"
              "不要复述原文、不要任何前后缀。术语、代码、专有名词与 Markdown "
              "结构保留原文样式，语气与原文一致。")
    extra = str(system_extra or "").strip()
    if extra:
        system += "\n" + extra
    return [{"role": "system", "content": system},
            {"role": "user", "content": f"{target_instruction(target)}：\n\n{text}"}]


def translate_text(storage, text: str, target: str = "") -> tuple:
    """翻译一段文字（自动走当前设置的引擎）。返回 (译文|None, 错误|None)。"""
    text = str(text or "").strip()
    if not text:
        return None, "没有可翻译的文字"
    if len(text) > MAX_INPUT_CHARS:
        return None, f"文字太长（{len(text)} 字），请分段翻译"

    from .settings_contract import _target_lang_val, ai_scene_settings, llm_config
    scene_cfg = ai_scene_settings(storage, "translate")
    lang = _target_lang_val(target or scene_cfg.get("target_lang") or "auto")
    engine = str(scene_cfg.get("engine") or "ai").lower()

    if engine in _PROVIDER_DISPATCH:
        resolved = resolve_target_lang([text], lang)
        key = (engine, resolved, (text,))
        hit = _cache_get(key)
        if hit:
            return hit[0], None
        providers = scene_cfg.get("providers") or {}
        try:
            t0 = time.monotonic()
            out_list = _PROVIDER_DISPATCH[engine]([text], resolved, providers.get(engine) or {})
            log.info("%s 翻译完成 耗时%.2fs chars=%d", ENGINE_LABELS.get(engine), time.monotonic() - t0, len(text))
            _cache_set(key, out_list)
            return out_list[0], None
        except Exception as e:
            return None, f"{ENGINE_LABELS.get(engine)} 失败：{e}"

    from . import reports
    cfg = llm_config(storage, "translate")
    if not (cfg and cfg.get("api_key")):
        return None, "还没有可用的翻译连接：到「设置 → 翻译」配置 AI 模型或有道/百度/腾讯/Google Key"

    messages = build_messages(text, lang, system_extra=scene_cfg.get("system_extra") or "")
    temperature = scene_cfg.get("temperature")
    log.info("AI 翻译 lang=%s chars=%d", lang, len(text))
    out, err = reports.llm_call(
        messages, cfg,
        temperature=temperature if temperature is not None and temperature >= 0 else TEMPERATURE,
        max_tokens=scene_cfg.get("max_tokens"))
    if err or not (out or "").strip():
        return None, f"翻译失败：{err or '模型返回为空'}"
    return out.strip(), None


def translate_segments(storage, texts: list[str]) -> tuple:
    """批量翻译带序号的截图文字（过滤纯数字/符号 + 缓存 + 多引擎直连），返回 JSON 数组字符串与错误。"""
    from .settings_contract import _target_lang_val, ai_scene_settings, llm_config
    from . import reports

    if not texts or sum(len(text) for text in texts) > MAX_INPUT_CHARS:
        return None, "没有可翻译的文字或文字过长"

    scene = ai_scene_settings(storage, "translate")
    lang = _target_lang_val(scene.get("target_lang") or "auto")
    engine = str(scene.get("engine") or "ai").lower()

    # 仅将需要翻译的行发往接口（纯数字/符号/短单位原样保留，大幅减负提速）
    active_idx = [i for i, t in enumerate(texts) if needs_translation(t)]
    results = list(texts)
    if not active_idx:
        return json.dumps([{"id": i, "text": t} for i, t in enumerate(results)], ensure_ascii=False), None

    active_texts = [texts[i] for i in active_idx]
    resolved = resolve_target_lang(active_texts, lang)
    cache_key = (engine, resolved, tuple(active_texts))
    cached = _cache_get(cache_key)
    if cached and len(cached) == len(active_idx):
        for i, val in zip(active_idx, cached):
            results[i] = val
        return json.dumps([{"id": i, "text": t} for i, t in enumerate(results)], ensure_ascii=False), None

    if engine in _PROVIDER_DISPATCH:
        providers = scene.get("providers") or {}
        try:
            t0 = time.monotonic()
            translated = _PROVIDER_DISPATCH[engine](active_texts, resolved, providers.get(engine) or {})
            log.info("%s 批量翻译 %d/%d 行 耗时%.2fs",
                     ENGINE_LABELS.get(engine), len(active_texts), len(texts), time.monotonic() - t0)
            _cache_set(cache_key, translated)
            for i, val in zip(active_idx, translated):
                results[i] = val
            return json.dumps([{"id": i, "text": t} for i, t in enumerate(results)], ensure_ascii=False), None
        except Exception as e:
            return None, f"{ENGINE_LABELS.get(engine)} 失败：{e}"

    cfg = llm_config(storage, "translate")
    if not (cfg and cfg.get("api_key")):
        return None, "还没有可用的翻译连接：请在截图页右上角配置翻译引擎或 AI 模型"

    # AI 原位翻译强制关闭思考链提速（除非用户显式选了 on）
    if str(scene.get("thinking") or "off") != "on":
        cfg = {**cfg, "thinking": False}
    rows = [{"id": idx, "text": txt} for idx, txt in enumerate(active_texts)]
    system = ("你是翻译引擎。保留每个 id，翻译 text，只返回 JSON 对象 {\"items\": [{\"id\": 0, \"text\": \"...\"}]}。"
              "不要合并、遗漏或添加条目。保留代码符号、路径分隔符与数字。")
    if scene.get("system_extra"):
        system += "\n" + scene["system_extra"]
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": target_instruction(lang) + "：\n" +
                 json.dumps(rows, ensure_ascii=False)}]
    temp = scene.get("temperature")
    out, err = reports.llm_call(
        messages, cfg,
        temperature=temp if temp is not None and temp >= 0 else TEMPERATURE,
        max_tokens=scene.get("max_tokens"),
        json_mode=True,
    )
    if err or not (out or "").strip():
        return None, f"翻译失败：{err or '模型返回为空'}"
    # 兼容 {"items": [...]} 与旧格式 [...]
    try:
        raw_clean = out.strip()
        if raw_clean.startswith("```") and raw_clean.endswith("```"):
            raw_clean = raw_clean.split("\n", 1)[1].rsplit("```", 1)[0].strip()
        parsed = json.loads(raw_clean)
        arr = parsed.get("items") if isinstance(parsed, dict) else parsed
        if isinstance(arr, list) and len(arr) == len(active_idx):
            mapping = {int(r["id"]): str(r["text"]).strip() for r in arr if isinstance(r, dict)}
            if set(mapping) == set(range(len(active_idx))):
                translated = [mapping[k] for k in range(len(active_idx))]
                _cache_set(cache_key, translated)
                for i, val in zip(active_idx, translated):
                    results[i] = val
                return json.dumps([{"id": i, "text": t} for i, t in enumerate(results)], ensure_ascii=False), None
    except Exception as _exc:
        log.debug("忽略非致命异常（%s）", _exc)
    return out.strip(), None
