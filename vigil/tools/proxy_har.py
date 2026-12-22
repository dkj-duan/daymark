"""抓包数据导出与导入：标准 HAR 1.2 读写 + 多语言代码片段生成（cURL / fetch / Python / Axios / Raw）。"""
from __future__ import annotations

import base64
import datetime
import json
import shlex
from urllib.parse import parse_qsl, urlsplit

from .. import __version__


def _iso_time(ts_ms: int | float) -> str:
    sec = float(ts_ms or 0) / 1000.0
    dt = datetime.datetime.fromtimestamp(sec, tz=datetime.timezone.utc)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _parse_iso_ms(text: str) -> int:
    s = str(text or "").strip()
    if not s:
        return 0
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.datetime.fromisoformat(s)
        return int(dt.timestamp() * 1000)
    except ValueError:
        return 0


def _headers_to_har(headers: list[list[str]] | list[tuple[str, str]]) -> list[dict]:
    return [{"name": str(k), "value": str(v)} for k, v in (headers or [])]


def _query_to_har(url: str) -> list[dict]:
    try:
        q = urlsplit(url).query
        return [{"name": k, "value": v} for k, v in parse_qsl(q, keep_blank_values=True)]
    except Exception:
        return []


def flows_to_har(flows: list[dict]) -> dict:
    """将内部 Flow 字典列表导出为标准 HAR 1.2 对象。"""
    entries = []
    for f in flows:
        req = f.get("request") or {}
        res = f.get("response") or {}
        url = str(f.get("url") or "")
        req_headers = req.get("headers") or []
        res_headers = res.get("headers") or []
        req_body_text = req.get("body_text") or ""
        req_body_b64 = req.get("body_base64") or ""
        res_body_text = res.get("body_text") or ""
        res_body_b64 = res.get("body_base64") or ""
        req_ct = req.get("content_type") or ""
        res_ct = res.get("content_type") or f.get("content_type") or ""
        timings = f.get("timings") or {}

        post_data = None
        if req_body_text or req_body_b64:
            post_data = {
                "mimeType": req_ct or "application/octet-stream",
                "text": req_body_text if req_body_text else req_body_b64,
            }
            if not req_body_text and req_body_b64:
                post_data["encoding"] = "base64"

        res_content = {
            "size": int(f.get("res_size") or 0),
            "mimeType": res_ct or "application/octet-stream",
        }
        if res_body_text:
            res_content["text"] = res_body_text
        elif res_body_b64:
            res_content["text"] = res_body_b64
            res_content["encoding"] = "base64"

        entry = {
            "startedDateTime": _iso_time(f.get("started_at") or 0),
            "time": round(float(f.get("duration_ms") or 0), 2),
            "request": {
                "method": str(f.get("method") or "GET"),
                "url": url,
                "httpVersion": str(f.get("http_version") or "HTTP/1.1"),
                "cookies": [{"name": c.get("name", ""), "value": c.get("value", "")}
                            for c in (req.get("cookies") or [])],
                "headers": _headers_to_har(req_headers),
                "queryString": _query_to_har(url),
                "headersSize": -1,
                "bodySize": int(f.get("req_size") or 0),
                **({"postData": post_data} if post_data else {}),
            },
            "response": {
                "status": int(f.get("status_code") or 0),
                "statusText": str(f.get("reason") or ""),
                "httpVersion": str(f.get("http_version") or "HTTP/1.1"),
                "cookies": [{"name": c.get("name", ""), "value": c.get("value", "")}
                            for c in (res.get("cookies") or [])],
                "headers": _headers_to_har(res_headers),
                "content": res_content,
                "redirectURL": "",
                "headersSize": -1,
                "bodySize": int(f.get("res_size") or 0),
            },
            "cache": {},
            "timings": {
                "dns": round(float(timings.get("dns") or -1), 2),
                "connect": round(float(timings.get("connect") or -1), 2),
                "ssl": round(float(timings.get("tls") or -1), 2),
                "send": round(float(timings.get("send") or 0), 2),
                "wait": round(float(timings.get("wait") or 0), 2),
                "receive": round(float(timings.get("receive") or 0), 2),
            },
        }
        if f.get("process") and f["process"].get("name"):
            entry["_process"] = f["process"]
        entries.append(entry)

    return {
        "log": {
            "version": "1.2",
            "creator": {"name": "Daymark Proxy", "version": __version__},
            "entries": entries,
        }
    }


def har_to_flows(har_obj: dict) -> list[dict]:
    """解析 HAR 1.2 JSON 为内部 Flow 字典列表（可导入外部抓包文件）。"""
    log_node = har_obj.get("log") if isinstance(har_obj, dict) else None
    entries = (log_node or {}).get("entries") if isinstance(log_node, dict) else None
    if not isinstance(entries, list):
        raise ValueError("无效的 HAR 文件：缺少 log.entries")
    out = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        req = entry.get("request") or {}
        res = entry.get("response") or {}
        url = str(req.get("url") or "")
        parts = urlsplit(url)
        req_headers = [[str(h.get("name", "")), str(h.get("value", ""))]
                       for h in (req.get("headers") or []) if isinstance(h, dict)]
        res_headers = [[str(h.get("name", "")), str(h.get("value", ""))]
                       for h in (res.get("headers") or []) if isinstance(h, dict)]
        post = req.get("postData") or {}
        req_text = ""
        req_b64 = ""
        if isinstance(post, dict) and post.get("text"):
            if post.get("encoding") == "base64":
                req_b64 = str(post.get("text") or "")
            else:
                req_text = str(post.get("text") or "")
        content = res.get("content") or {}
        res_text = ""
        res_b64 = ""
        if isinstance(content, dict) and content.get("text"):
            if content.get("encoding") == "base64":
                res_b64 = str(content.get("text") or "")
            else:
                res_text = str(content.get("text") or "")
        res_ct = str(content.get("mimeType") or "")
        if not res_ct:
            for k, v in res_headers:
                if k.lower() == "content-type":
                    res_ct = v
                    break
        req_ct = str(post.get("mimeType") or "")
        if not req_ct:
            for k, v in req_headers:
                if k.lower() == "content-type":
                    req_ct = v
                    break
        timings_in = entry.get("timings") or {}
        dur = float(entry.get("time") or 0)
        out.append({
            "started_at": _parse_iso_ms(entry.get("startedDateTime") or ""),
            "duration_ms": round(dur, 2),
            "method": str(req.get("method") or "GET").upper(),
            "scheme": parts.scheme or "http",
            "host": parts.hostname or "",
            "port": parts.port or (443 if parts.scheme == "https" else 80),
            "path": (parts.path or "/") + (f"?{parts.query}" if parts.query else ""),
            "url": url,
            "http_version": str(req.get("httpVersion") or "HTTP/1.1"),
            "status_code": int(res.get("status") or 0),
            "reason": str(res.get("statusText") or ""),
            "content_type": res_ct,
            "mime": res_ct.split(";", 1)[0].strip().lower(),
            "req_size": int(req.get("bodySize") or len(req_text.encode("utf-8"))),
            "res_size": int(content.get("size") or res.get("bodySize") or len(res_text.encode("utf-8"))),
            "state": "done" if res.get("status") else "error",
            "error": "",
            "process": entry.get("_process") or {"pid": 0, "name": "HAR 导入", "path": "", "remote": False},
            "tags": ["har"],
            "timings": {
                "dns": max(0.0, float(timings_in.get("dns") or 0)),
                "connect": max(0.0, float(timings_in.get("connect") or 0)),
                "tls": max(0.0, float(timings_in.get("ssl") or 0)),
                "send": max(0.0, float(timings_in.get("send") or 0)),
                "wait": max(0.0, float(timings_in.get("wait") or 0)),
                "receive": max(0.0, float(timings_in.get("receive") or 0)),
                "total": round(dur, 2),
            },
            "request": {
                "headers": req_headers,
                "query": [[k, v] for k, v in parse_qsl(parts.query, keep_blank_values=True)],
                "cookies": [{"name": c.get("name", ""), "value": c.get("value", "")}
                            for c in (req.get("cookies") or []) if isinstance(c, dict)],
                "content_type": req_ct,
                "body_text": req_text,
                "body_base64": req_b64,
                "is_binary": bool(req_b64 and not req_text),
                "truncated": False,
            },
            "response": {
                "headers": res_headers,
                "cookies": [{"name": c.get("name", ""), "value": c.get("value", "")}
                            for c in (res.get("cookies") or []) if isinstance(c, dict)],
                "content_type": res_ct,
                "body_text": res_text,
                "body_base64": res_b64,
                "is_binary": bool(res_b64 and not res_text),
                "truncated": False,
            },
            "ws_messages": [],
        })
    return out


# ---------- 多语言代码片段生成 ----------

_SKIP_CODE_HEADERS = frozenset((
    "host", "content-length", "connection", "proxy-connection",
    "accept-encoding", ":authority", ":method", ":path", ":scheme",
))


def _clean_headers(headers: list) -> list[tuple[str, str]]:
    out = []
    for item in headers or []:
        if len(item) < 2:
            continue
        k, v = str(item[0]), str(item[1])
        if k.lower() in _SKIP_CODE_HEADERS:
            continue
        out.append((k, v))
    return out


def generate_code(flow: dict, target: str = "curl") -> str:
    """将单条 Flow 转为指定语言的可执行请求代码。"""
    kind = str(target or "curl").strip().lower()
    method = str(flow.get("method") or "GET").upper()
    url = str(flow.get("url") or "")
    req = flow.get("request") or {}
    headers = _clean_headers(req.get("headers") or [])
    body = req.get("body_text") or ""
    if not body and req.get("body_base64"):
        try:
            body = base64.b64decode(req["body_base64"]).decode("utf-8", "replace")
        except Exception:
            body = ""

    if kind == "curl":
        lines = [f"curl -X {method} {shlex.quote(url)}"]
        for k, v in headers:
            lines.append(f"  -H {shlex.quote(f'{k}: {v}')}")
        if body:
            lines.append(f"  --data-raw {shlex.quote(body)}")
        return " \\\n".join(lines)

    if kind in ("curl_ps", "powershell"):
        esc = lambda s: str(s).replace("'", "''")
        lines = [f"curl.exe -X {method} '{esc(url)}'"]
        for k, v in headers:
            lines.append(f"  -H '{esc(k)}: {esc(v)}'")
        if body:
            lines.append(f"  --data-raw '{esc(body)}'")
        return " `\n".join(lines)

    if kind == "fetch":
        h_obj = {k: v for k, v in headers}
        opts: dict = {"method": method}
        if h_obj:
            opts["headers"] = h_obj
        if body and method not in ("GET", "HEAD"):
            opts["body"] = body
        return (
            f"const res = await fetch({json.dumps(url, ensure_ascii=False)}, "
            f"{json.dumps(opts, ensure_ascii=False, indent=2)});\n"
            f"const data = await res.text();\n"
            f"console.log(res.status, data);"
        )

    if kind == "axios":
        h_obj = {k: v for k, v in headers}
        cfg: dict = {"method": method.lower(), "url": url}
        if h_obj:
            cfg["headers"] = h_obj
        if body and method not in ("GET", "HEAD"):
            try:
                cfg["data"] = json.loads(body)
            except ValueError:
                cfg["data"] = body
        return (
            f"import axios from 'axios';\n\n"
            f"const res = await axios({json.dumps(cfg, ensure_ascii=False, indent=2)});\n"
            f"console.log(res.status, res.data);"
        )

    if kind == "python":
        h_obj = {k: v for k, v in headers}
        lines = ["import requests", ""]
        lines.append(f"url = {json.dumps(url, ensure_ascii=False)}")
        if h_obj:
            lines.append(f"headers = {json.dumps(h_obj, ensure_ascii=False, indent=4)}")
        call_args = ["url"]
        if h_obj:
            call_args.append("headers=headers")
        if body and method not in ("GET", "HEAD"):
            try:
                parsed = json.loads(body)
                lines.append(f"payload = {json.dumps(parsed, ensure_ascii=False, indent=4)}")
                call_args.append("json=payload")
            except ValueError:
                lines.append(f"data = {json.dumps(body, ensure_ascii=False)}")
                call_args.append("data=data")
        lines.append(f"resp = requests.request({json.dumps(method)}, {', '.join(call_args)})")
        lines.append("print(resp.status_code, resp.text)")
        return "\n".join(lines)

    # raw HTTP
    parts = urlsplit(url)
    path_q = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    lines = [f"{method} {path_q} {flow.get('http_version') or 'HTTP/1.1'}"]
    raw_headers = list(req.get("headers") or [])
    if parts.netloc and not any(str(k).lower() == "host" for k, _ in raw_headers):
        lines.append(f"Host: {parts.netloc}")
    for k, v in raw_headers:
        lines.append(f"{k}: {v}")
    lines.append("")
    if body:
        lines.append(body)
    return "\n".join(lines)
