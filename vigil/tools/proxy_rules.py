"""抓包调试规则引擎：URL 匹配、Mock (Map Local)、远程转发 (Map Remote)、改写 (Rewrite)、断点 (Breakpoint)。

纯逻辑模块（不强依赖 mitmproxy），方便单元测试独立覆盖。
"""
from __future__ import annotations

import fnmatch
import json
import logging
import os
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

log = logging.getLogger("vigil.proxy.rules")

RULE_TYPES = ("map_local", "map_remote", "rewrite", "breakpoint", "bypass")
MATCH_MODES = ("contains", "wildcard", "regex", "exact")

THROTTLE_PRESETS = {
    "none": {"label": "不限速", "down_kbps": 0, "up_kbps": 0, "latency_ms": 0},
    "wifi": {"label": "Wi-Fi (30 Mbps)", "down_kbps": 3750, "up_kbps": 1500, "latency_ms": 20},
    "4g": {"label": "4G (12 Mbps)", "down_kbps": 1500, "up_kbps": 500, "latency_ms": 60},
    "fast3g": {"label": "Fast 3G (1.6 Mbps)", "down_kbps": 200, "up_kbps": 90, "latency_ms": 180},
    "slow3g": {"label": "Slow 3G (400 Kbps)", "down_kbps": 50, "up_kbps": 25, "latency_ms": 400},
    "offline": {"label": "断网模拟", "down_kbps": -1, "up_kbps": -1, "latency_ms": 0},
}


def normalize_rule(raw: dict) -> dict:
    """规范化规则结构，保证所有字段类型安全、有合理默认。"""
    rtype = str(raw.get("rule_type") or raw.get("type") or "map_local").strip().lower()
    if rtype not in RULE_TYPES:
        rtype = "map_local"
    match_mode = str(raw.get("match_mode") or "wildcard").strip().lower()
    if match_mode not in MATCH_MODES:
        match_mode = "wildcard"
    methods_raw = raw.get("methods") or []
    if isinstance(methods_raw, str):
        methods = [m.strip().upper() for m in methods_raw.split(",") if m.strip()]
    else:
        methods = [str(m).strip().upper() for m in methods_raw if str(m).strip()]
    config = raw.get("config")
    if isinstance(config, str):
        try:
            config = json.loads(config) if config.strip() else {}
        except ValueError:
            config = {}
    if not isinstance(config, dict):
        config = {}
    return {
        "id": raw.get("id"),
        "name": str(raw.get("name") or "").strip()[:120] or "未命名规则",
        "rule_type": rtype,
        "enabled": bool(raw.get("enabled", True)),
        "match_mode": match_mode,
        "pattern": str(raw.get("pattern") or "").strip(),
        "methods": methods,
        "priority": int(raw.get("priority") or 0),
        "config": config,
    }


def match_url(url: str, pattern: str, match_mode: str = "wildcard") -> re.Match | bool:
    """URL 匹配。regex 模式命中返回 Match 对象（可用于替换组），其余返回 bool。"""
    pat = (pattern or "").strip()
    if not pat:
        return False
    u = str(url or "")
    mode = (match_mode or "wildcard").lower()
    if mode == "exact":
        return u == pat
    if mode == "contains":
        return pat.lower() in u.lower()
    if mode == "regex":
        try:
            m = re.search(pat, u, re.IGNORECASE)
            return m if m is not None else False
        except re.error:
            return False
    # wildcard: 支持 * 与 ? 通配符，若用户没写 * 则退化为子串匹配（更符合直觉）
    if "*" not in pat and "?" not in pat:
        return pat.lower() in u.lower()
    return fnmatch.fnmatchcase(u.lower(), pat.lower())


def rule_matches(rule: dict, url: str, method: str = "GET") -> re.Match | bool:
    if not rule.get("enabled"):
        return False
    methods = rule.get("methods") or []
    if methods and method.upper() not in methods and "*" not in methods:
        return False
    return match_url(url, rule.get("pattern") or "", rule.get("match_mode") or "wildcard")


def compute_map_remote_url(url: str, rule: dict) -> str | None:
    """计算 Map Remote 映射后的目标 URL。"""
    cfg = rule.get("config") or {}
    target = str(cfg.get("target_url") or "").strip()
    if not target:
        return None
    mode = (rule.get("match_mode") or "wildcard").lower()
    pat = str(rule.get("pattern") or "").strip()
    if mode == "regex":
        try:
            return re.sub(pat, target, url, count=1, flags=re.IGNORECASE)
        except re.error:
            return target
    # wildcard / contains：若 pattern 含尾部 * 且 target 含 * 或尾部斜杠，保留余下路径与查询串
    if mode == "wildcard" and "*" in pat:
        prefix = pat.split("*", 1)[0]
        if url.lower().startswith(prefix.lower()):
            rest = url[len(prefix):]
            if "*" in target:
                return target.replace("*", rest, 1)
            if target.endswith("/") and rest.startswith("/"):
                return target + rest[1:]
            return target + rest
    # 若仅填了 scheme://host[:port]，则替换 origin 并保留原始路径和 query
    t_parts = urlsplit(target)
    u_parts = urlsplit(url)
    if t_parts.scheme and t_parts.netloc and (not t_parts.path or t_parts.path == "/") and not t_parts.query:
        return urlunsplit((t_parts.scheme, t_parts.netloc, u_parts.path, u_parts.query, u_parts.fragment))
    return target


def build_map_local_response(rule: dict) -> dict:
    """根据 Map Local 规则构造响应描述：status_code, headers(dict), body(bytes), delay_ms。"""
    cfg = rule.get("config") or {}
    try:
        status_code = int(cfg.get("status_code") or 200)
    except (TypeError, ValueError):
        status_code = 200
    status_code = max(100, min(599, status_code))
    try:
        delay_ms = max(0, min(30000, int(cfg.get("delay_ms") or 0)))
    except (TypeError, ValueError):
        delay_ms = 0

    headers: dict[str, str] = {}
    raw_headers = cfg.get("headers") or {}
    if isinstance(raw_headers, dict):
        for k, v in raw_headers.items():
            ks = str(k).strip()
            if ks:
                headers[ks] = str(v)
    elif isinstance(raw_headers, list):
        for item in raw_headers:
            if isinstance(item, dict) and item.get("key"):
                headers[str(item["key"]).strip()] = str(item.get("value") or "")

    source = str(cfg.get("source") or "inline").lower()
    body_bytes = b""
    if source == "file":
        file_path = str(cfg.get("file_path") or "").strip().strip('"')
        if file_path and os.path.isfile(file_path):
            try:
                with open(file_path, "rb") as f:
                    body_bytes = f.read(20 * 1024 * 1024)
            except OSError as e:
                body_bytes = f"读取本地映射文件失败：{e}".encode("utf-8")
                status_code = 500
        else:
            body_bytes = f"本地映射文件不存在：{file_path}".encode("utf-8")
            status_code = 404
    else:
        body_text = str(cfg.get("body") or "")
        body_bytes = body_text.encode("utf-8")

    # 若未显式设 Content-Type，根据内容合理补全
    has_ct = any(k.lower() == "content-type" for k in headers)
    if not has_ct:
        ct = str(cfg.get("content_type") or "").strip()
        if not ct:
            stripped = body_bytes.lstrip()
            if stripped.startswith((b"{", b"[")):
                ct = "application/json; charset=utf-8"
            elif stripped.startswith((b"<html", b"<!doctype", b"<!DOCTYPE")):
                ct = "text/html; charset=utf-8"
            else:
                ct = "text/plain; charset=utf-8"
        headers["Content-Type"] = ct
    headers.setdefault("X-Daymark-Mock", rule.get("name") or "MapLocal")
    return {
        "status_code": status_code,
        "headers": headers,
        "body": body_bytes,
        "delay_ms": delay_ms,
    }


def apply_rewrite_headers(headers_list: list[tuple[str, str]], actions: list[dict]) -> list[tuple[str, str]]:
    """对 header 列表执行 add / set / remove 改写动作。"""
    result = list(headers_list)
    for act in actions or []:
        if not isinstance(act, dict):
            continue
        op = str(act.get("op") or "set").lower()
        key = str(act.get("key") or "").strip()
        val = str(act.get("value") or "")
        if not key:
            continue
        kl = key.lower()
        if op == "remove":
            result = [(k, v) for k, v in result if k.lower() != kl]
        elif op == "add":
            result.append((key, val))
        else:  # set
            replaced = False
            next_res = []
            for k, v in result:
                if k.lower() == kl:
                    if not replaced:
                        next_res.append((key, val))
                        replaced = True
                else:
                    next_res.append((k, v))
            if not replaced:
                next_res.append((key, val))
            result = next_res
    return result


def apply_rewrite_query(url: str, actions: list[dict]) -> str:
    """对 URL Query 参数执行 set / add / remove。"""
    if not actions:
        return url
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    for act in actions:
        if not isinstance(act, dict):
            continue
        op = str(act.get("op") or "set").lower()
        key = str(act.get("key") or "").strip()
        val = str(act.get("value") or "")
        if not key:
            continue
        if op == "remove":
            pairs = [(k, v) for k, v in pairs if k != key]
        elif op == "add":
            pairs.append((key, val))
        else:
            replaced = False
            next_pairs = []
            for k, v in pairs:
                if k == key:
                    if not replaced:
                        next_pairs.append((key, val))
                        replaced = True
                else:
                    next_pairs.append((k, v))
            if not replaced:
                next_pairs.append((key, val))
            pairs = next_pairs
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(pairs, doseq=True), parts.fragment))


def apply_rewrite_body(body_bytes: bytes, body_rules: list[dict]) -> tuple[bytes, bool]:
    """对文本/JSON Body 执行查找替换（文本或正则），返回 (new_bytes, changed)。"""
    if not body_rules or not body_bytes:
        return body_bytes, False
    try:
        text = body_bytes.decode("utf-8")
    except UnicodeDecodeError:
        return body_bytes, False
    changed = False
    for item in body_rules:
        if not isinstance(item, dict):
            continue
        find = str(item.get("find") or "")
        replace = str(item.get("replace") or "")
        if not find:
            continue
        is_regex = bool(item.get("regex"))
        if is_regex:
            try:
                new_text, count = re.subn(find, replace, text)
                if count > 0:
                    text = new_text
                    changed = True
            except re.error:
                continue
        else:
            if find in text:
                text = text.replace(find, replace)
                changed = True
    return (text.encode("utf-8") if changed else body_bytes), changed


def cors_headers_actions() -> list[dict]:
    """一键补齐常用跨域头的便捷改写动作集。"""
    return [
        {"op": "set", "key": "Access-Control-Allow-Origin", "value": "*"},
        {"op": "set", "key": "Access-Control-Allow-Methods", "value": "GET, POST, PUT, PATCH, DELETE, OPTIONS"},
        {"op": "set", "key": "Access-Control-Allow-Headers", "value": "*"},
    ]
