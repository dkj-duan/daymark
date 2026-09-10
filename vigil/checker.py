"""检查器：对监控目标执行一次探测（HTTP / TCP / Ping），纯标准库。

每次检查返回 CheckResult：
- ok       布尔，是否视为"通过"（up 与 degraded 都算通过）；
- status   "up" / "degraded" / "down"；
- latency  毫秒；失败时也尽量带上到失败为止的耗时，方便在曲线里看到尖刺。
"""
import http.client
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import time
from urllib.parse import urljoin, urlsplit

USER_AGENT = "Vigil/1.0 (+local-uptime-monitor)"
MAX_BODY_BYTES = 2_000_000  # 读响应体上限，防止大响应撑爆内存


class CheckResult:
    __slots__ = ("ok", "status", "latency_ms", "message", "info")

    def __init__(self, ok: bool, status: str, latency_ms: float, message: str, info: dict = None):
        self.ok = ok
        self.status = status
        self.latency_ms = latency_ms
        self.message = message
        self.info = info or {}

    def to_dict(self) -> dict:
        return {"ok": self.ok, "status": self.status, "latency_ms": self.latency_ms,
                "message": self.message, "info": self.info}


def check(monitor: dict) -> CheckResult:
    mtype = monitor.get("type")
    if mtype == "http":
        return check_http(monitor)
    if mtype == "tcp":
        return check_tcp(monitor)
    if mtype == "ping":
        return check_ping(monitor)
    return CheckResult(False, "down", 0, f"未知监控类型：{mtype}")


# ---------- 通用小工具 ----------

def _num(value, default, lo=None, hi=None):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    return v


def _down(latency_ms, message, info=None) -> CheckResult:
    return CheckResult(False, "down", latency_ms, message, info)


def parse_headers(raw) -> dict:
    """把 dict 或 'Key: Value' 每行一段的文本解析成 dict。"""
    headers = {}
    if isinstance(raw, dict):
        items = raw.items()
    elif isinstance(raw, str):
        items = []
        for line in raw.splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                items.append((k, v))
    else:
        items = []
    for k, v in items:
        k = str(k).strip()
        if k:
            headers[k] = str(v).strip()
    return headers


def split_host_port(target: str):
    """解析 'host:port' / '[::1]:80'，失败抛 ValueError。"""
    target = target.strip()
    if target.startswith("["):  # IPv6
        m = re.match(r"^\[(.+)\]:(\d+)$", target)
        if not m:
            raise ValueError("应形如 [::1]:80")
        return m.group(1), int(m.group(2))
    if ":" not in target:
        raise ValueError("缺少端口，应形如 主机:端口")
    host, port = target.rsplit(":", 1)
    if not port.isdigit():
        raise ValueError("端口不是数字")
    return host.strip(), int(port)


def _parse_expected(raw: str):
    """'200-299,301' -> [(200,299),(301,301)]；'any' 放行全部。"""
    raw = (raw or "200-299").strip().lower()
    if raw in ("any", "*", "任意", "所有"):
        return [(100, 599)]
    ranges = []
    for part in re.split(r"[,\s;]+", raw):
        if not part:
            continue
        if "-" in part:
            lo, hi = part.split("-", 1)
            if lo.strip().isdigit() and hi.strip().isdigit():
                ranges.append((int(lo), int(hi)))
        elif part.isdigit():
            ranges.append((int(part), int(part)))
    return ranges or [(200, 299)]


def _decode_body(payload: bytes, ctype: str) -> str:
    m = re.search(r"charset=([\w-]+)", ctype or "", re.I)
    enc = m.group(1) if m else "utf-8"
    try:
        return payload.decode(enc, "replace")
    except LookupError:
        return payload.decode("utf-8", "replace")


def _error_text(e: Exception, timeout: float) -> str:
    """把网络异常翻译成人话。注意顺序：子类在前。"""
    if isinstance(e, (socket.timeout, TimeoutError)):
        return f"请求超时（超过 {timeout:g} 秒）"
    if isinstance(e, ssl.SSLCertVerificationError):
        return f"TLS 证书校验失败（自签/过期？可勾选忽略证书错误）"
    if isinstance(e, ConnectionRefusedError):
        return "连接被拒绝（端口没有服务在听？）"
    if isinstance(e, socket.gaierror):
        return "域名解析失败"
    if isinstance(e, http.client.RemoteDisconnected):
        return "连接被远端关闭（未返回响应）"
    if isinstance(e, http.client.InvalidURL):
        return "URL 无效"
    text = str(e) or type(e).__name__
    return f"{type(e).__name__}: {text[:200]}"


def _cert_days_left(conn) -> float | None:
    try:
        cert = conn.sock.getpeercert() or {}
        not_after = cert.get("notAfter")
        if not not_after:
            return None
        return round((ssl.cert_time_to_seconds(not_after) - time.time()) / 86400, 1)
    except Exception:
        return None


# ---------- HTTP ----------

def check_http(monitor: dict) -> CheckResult:
    cfg = monitor.get("config") or {}
    url = str(monitor.get("target") or "").strip()
    method = (cfg.get("method") or "GET").upper()
    timeout = _num(cfg.get("timeout"), 10, 0.5, 300)
    follow = bool(cfg.get("follow_redirects", True))
    ignore_tls = bool(cfg.get("ignore_tls", False))
    headers = parse_headers(cfg.get("headers"))
    headers.setdefault("User-Agent", USER_AGENT)
    headers.setdefault("Accept-Encoding", "identity")
    headers.pop("Host", None)  # http.client 会按目标自动填，避免重复头
    raw_body = cfg.get("body") or None
    body = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
    if body and method != "GET" and not any(k.lower() == "content-type" for k in headers):
        headers["Content-Type"] = "application/json"
    expected = _parse_expected(cfg.get("expected"))
    keyword = str(cfg.get("keyword") or "").strip()
    invert_kw = bool(cfg.get("invert_keyword", False))
    degraded_ms = _num(cfg.get("degraded_ms"), 0, 0, 10 ** 9)

    ctx = ssl.create_default_context()
    if ignore_tls:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

    start = time.perf_counter()
    info = {}
    try:
        hops = 0
        while True:
            parts = urlsplit(url)
            scheme = (parts.scheme or "http").lower()
            if scheme not in ("http", "https"):
                return _down((time.perf_counter() - start) * 1000, "仅支持 http/https 地址")
            host = parts.hostname
            if not host:
                return _down((time.perf_counter() - start) * 1000, "URL 缺少主机名")
            port = parts.port or (443 if scheme == "https" else 80)
            path = parts.path or "/"
            if parts.query:
                path += "?" + parts.query
            if scheme == "https":
                conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
            else:
                conn = http.client.HTTPConnection(host, port, timeout=timeout)
            try:
                conn.request(method, path, body=body, headers=headers)
                resp = conn.getresponse()
                payload = resp.read(MAX_BODY_BYTES + 1)
                latency = (time.perf_counter() - start) * 1000
                code, reason = resp.status, resp.reason
                ctype = resp.getheader("Content-Type") or ""
                if scheme == "https":
                    days = _cert_days_left(conn)
                    if days is not None:
                        info["cert_days"] = days
            finally:
                conn.close()

            if follow and code in (301, 302, 303, 307, 308) and hops < 5:
                loc = resp.getheader("Location")
                if loc:
                    hops += 1
                    url = urljoin(url, loc)
                    if code in (301, 302, 303):
                        method, body = "GET", None
                    continue
            break
    except Exception as e:
        latency = (time.perf_counter() - start) * 1000
        return _down(latency, _error_text(e, timeout))

    if not any(lo <= code <= hi for lo, hi in expected):
        extra = "（未跟随重定向）" if code in (301, 302, 303, 307, 308) and not follow else ""
        return _down(latency, f"HTTP {code} {reason}{extra}", info)

    if keyword and method != "HEAD":
        found = keyword in _decode_body(payload, ctype)
        if invert_kw and found:
            return _down(latency, f"关键词「{keyword}」不应出现但出现了", info)
        if not invert_kw and not found:
            return _down(latency, f"关键词「{keyword}」未在响应中找到", info)

    msg = f"HTTP {code} {reason} · {latency:.0f}ms"
    if info.get("cert_days") is not None:
        msg += f" · 证书剩余 {info['cert_days']:.0f} 天"
    status = "degraded" if degraded_ms and latency > degraded_ms else "up"
    return CheckResult(True, status, latency, msg, info)


# ---------- TCP ----------

def check_tcp(monitor: dict) -> CheckResult:
    cfg = monitor.get("config") or {}
    target = str(monitor.get("target") or "").strip()
    timeout = _num(cfg.get("timeout"), 10, 0.5, 300)
    degraded_ms = _num(cfg.get("degraded_ms"), 0, 0, 10 ** 9)
    try:
        host, port = split_host_port(target)
    except ValueError as e:
        return _down(0, f"目标格式不对：{e}")

    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            latency = (time.perf_counter() - start) * 1000
    except Exception as e:
        return _down((time.perf_counter() - start) * 1000, _error_text(e, timeout))

    status = "degraded" if degraded_ms and latency > degraded_ms else "up"
    return CheckResult(True, status, latency, f"TCP {host}:{port} 连接成功 · {latency:.0f}ms")


# ---------- Ping ----------

_PING_TIME_RE = re.compile(r"(?:time|时间)\s*[=<]\s*([\d.]+)\s*ms", re.I)
_PING_FAIL_RE = re.compile(r"100%.*(loss|丢失)|请求超时|timed?\s*out|无法访问|unreachable", re.I)


def _decode_proc_output(raw: bytes) -> str:
    for enc in ("utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def check_ping(monitor: dict) -> CheckResult:
    """调用系统 ping 命令（Windows: ping -n 1 -w；其它: ping -c 1 -W）。尽力而为。"""
    cfg = monitor.get("config") or {}
    host = str(monitor.get("target") or "").strip()
    timeout = _num(cfg.get("timeout"), 5, 1, 60)
    is_win = os.name == "nt" or sys.platform.startswith("win")
    if is_win:
        cmd = ["ping", "-n", "1", "-w", str(int(timeout * 1000)), host]
    else:
        cmd = ["ping", "-c", "1", "-W", str(max(1, int(timeout))), host]

    start = time.perf_counter()
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout + 5,
                              creationflags=0x08000000 if is_win else 0)  # CREATE_NO_WINDOW
    except subprocess.TimeoutExpired:
        return _down((time.perf_counter() - start) * 1000, f"Ping 超时（超过 {timeout:g} 秒）")
    except FileNotFoundError:
        return _down(0, "系统里没有 ping 命令")
    latency = (time.perf_counter() - start) * 1000

    out = _decode_proc_output(proc.stdout or b"")
    if proc.returncode != 0:
        first = next((ln.strip() for ln in out.splitlines() if ln.strip()), "")
        return _down(latency, f"Ping 失败（退出码 {proc.returncode}）{('：' + first[:80]) if first else ''}")
    if _PING_FAIL_RE.search(out):
        return _down(latency, "Ping 不通（目标超时或不可达）")
    m = _PING_TIME_RE.search(out)
    if m:
        ms = float(m.group(1))
        return CheckResult(True, "up", ms, f"Ping 正常 · {ms:.0f}ms")
    return CheckResult(True, "up", latency, "Ping 正常")
