"""检查器：对监控目标执行一次探测（HTTP / TCP / Ping / 域名 WHOIS），纯标准库。

每次检查返回 CheckResult：
- ok       布尔，是否视为"通过"（up 与 degraded 都算通过）；
- status   "up" / "degraded" / "down"；
- latency  毫秒；失败时也尽量带上到失败为止的耗时，方便在曲线里看到尖刺；
- info     结构化结果（证书/域名到期等），落进心跳表驱动趋势与告警。

WHOIS 查询失败（网络不通、请求被限流）一律记为 degraded 而不是 down：
查不到不等于域名出事，把它判成故障会让"域名到期监控"变成误报机器。
"""
import datetime
import http.client
import logging
import os
import re
import socket
import ssl
import subprocess
import sys
import time
from urllib.parse import urljoin, urlsplit

log = logging.getLogger("vigil.checker")

USER_AGENT = "Daymark/1.0 (+local-work-journal)"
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
    if mtype == "domain":
        return check_domain(monitor)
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
        return "TLS 证书校验失败（自签/过期？可勾选忽略证书错误）"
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


def _dn_value(field, key: str = "commonName") -> str:
    """从 getpeercert() 的 ((('commonName', 'x'),),) 结构里取一个值。"""
    for rdn in field or ():
        for k, v in rdn:
            if k == key:
                return str(v)
    return ""


def _cert_info(conn) -> dict | None:
    """读 TLS 证书：到期时间、颁发者、主体、SAN。

    verify_mode=CERT_NONE（勾了"忽略证书错误"）时 Python 不解证书，
    getpeercert() 返回空 dict —— 此时返回 None，界面显示"未取得证书信息"，
    而不是编一个"0 天"。
    """
    try:
        cert = conn.sock.getpeercert() or {}
    except (AttributeError, ValueError) as e:
        log.warning("读取 TLS 证书失败：%s", e)
        return None
    not_after = cert.get("notAfter")
    if not not_after:
        return None
    try:
        expire_at = int(ssl.cert_time_to_seconds(not_after) * 1000)
    except ValueError as e:
        log.warning("证书到期时间无法解析（%s）：%s", not_after, e)
        return None
    sans = [str(v) for k, v in cert.get("subjectAltName", ()) if k == "DNS"][:20]
    return {
        "expire_at": expire_at,
        "days": round((expire_at / 1000 - time.time()) / 86400, 1),
        "issuer": _dn_value(cert.get("issuer"), "organizationName") or _dn_value(cert.get("issuer")),
        "subject": _dn_value(cert.get("subject")),
        "sans": sans,
    }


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
                    cert = _cert_info(conn)
                    if cert:
                        info["cert"] = cert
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
    cert = info.get("cert")
    if cert:
        days = cert["days"]
        msg += f" · 证书{'已过期' if days < 0 else '剩余'} {abs(days):.0f} 天"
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


# ---------- 域名（WHOIS） ----------

WHOIS_PORT = 43
WHOIS_IANA = "whois.iana.org"
WHOIS_MAX_BYTES = 256 * 1024  # 单次响应上限：有的注册局会吐几十 KB 免责声明
WHOIS_MAX_HOPS = 3            # IANA -> 注册局 -> 注册商，再深就是环了

# 各家注册局的到期字段名不一样：Verisign 系 Registry Expiry Date、
# CNNIC Expiration Time、部分注册局 expiry date / paid-till、日语注册局 有効期限。
_WHOIS_EXPIRE_RE = re.compile(
    r"(?im)^\s*(?:registry\s+expiry\s+date|registrar\s+registration\s+expiration\s+date|"
    r"expiration\s+time|expiry\s+date|expire\s+date|expires?(?:\s+on)?|paid-till|"
    r"到期时间|过期时间|有效期至)\s*:\s*(.+?)\s*$")
_WHOIS_REFER_RE = re.compile(
    r"(?im)^\s*(?:refer|whois|registrar\s+whois\s+server)\s*:\s*([a-z0-9][a-z0-9.-]*\.[a-z]{2,})\s*$")
_WHOIS_NOMATCH_RE = re.compile(
    r"(?i)(no\s+match|not\s+found|no\s+entries\s+found|no\s+data\s+found|"
    r"domain\s+not\s+exist|not\s+been\s+registered|no\s+object\s+found)")
_WHOIS_RATE_RE = re.compile(
    r"(?i)(limit\s+exceeded|queries\s+exceeded|exceeded\s+the\s+maximum|"
    r"too\s+many\s+requests|try\s+again\s+later|请求过于频繁|查询超限)")
_WHOIS_REGISTRAR_RE = re.compile(
    r"(?im)^\s*(?:sponsoring\s+registrar|registrar)\s*:\s*(.+?)\s*$")

_MONTHS = {name: i for i, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def normalize_domain(raw) -> str:
    """把用户输入收拾成能查 WHOIS 的裸域名；非法返回空串。

    WHOIS 注册的是裸域：查 www.example.com 多数注册局返回 no match，所以剥掉
    www。协议/端口/路径一律丢掉——用户直接粘整条 URL 过来是常态。
    """
    text = str(raw or "").strip().lower()
    if "://" in text:
        text = urlsplit(text).hostname or ""
    else:
        text = re.split(r"[/?#\s]", text, maxsplit=1)[0]
        if text.count(":") == 1:
            text = text.split(":", 1)[0]
    text = text.rstrip(".")
    if text.startswith("www."):
        text = text[4:]
    if re.fullmatch(r"[\d.]+", text):   # IP 不该走域名到期那条路
        return ""
    if not re.fullmatch(
            r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+", text):
        return ""
    return text


def _whois_query(server: str, domain: str, timeout: float) -> str:
    with socket.create_connection((server, WHOIS_PORT), timeout=timeout) as sock:
        sock.sendall((domain + "\r\n").encode("ascii", "ignore"))
        chunks, total = [], 0
        while total < WHOIS_MAX_BYTES:
            data = sock.recv(8192)
            if not data:
                break
            chunks.append(data)
            total += len(data)
    return _decode_proc_output(b"".join(chunks))


def _whois_refer(text: str) -> str:
    m = _WHOIS_REFER_RE.search(text)
    if not m:
        return ""
    server = m.group(1).strip().lower().rstrip(".")
    return "" if server == WHOIS_IANA else server


def _whois_lookup(domain: str, timeout: float) -> str:
    """IANA -> 注册局 -> 注册商 逐级追问，直到拿到到期时间或用完跳数。"""
    text, server, seen = "", WHOIS_IANA, set()
    for _ in range(WHOIS_MAX_HOPS):
        if not server or server in seen:
            break
        seen.add(server)
        chunk = _whois_query(server, domain, timeout)
        text += chunk + "\n"
        if _WHOIS_EXPIRE_RE.search(chunk):
            break
        server = _whois_refer(chunk)
    return text


def _whois_registrar(text: str) -> str:
    for m in _WHOIS_REGISTRAR_RE.finditer(text):
        name = m.group(1).strip()
        if name and not name.lower().startswith("whois"):  # 别把 "Registrar WHOIS Server" 当注册商
            return name[:80]
    return ""


def parse_when(raw) -> int | None:
    """把各家 WHOIS 的到期时间写法归一成毫秒时间戳；认不出返回 None。

    见过的写法：2027-03-08T19:12:48Z、2027-03-21 22:42:05、2027.03.08（.jp）、
    08-Mar-2027（部分注册局）、20270308。带 Z/时区偏移的按 UTC，不带标记的按
    本地时区——CNNIC 的 Expiration Time 给的就是北京时间，按 UTC 解会整整差一天。
    """
    s = str(raw or "").strip()
    s = re.sub(r"\s*\([^)]*\)\s*$", "", s)              # 去掉尾部 "(UTC)" 之类备注
    s = re.sub(r"\s+(?:UTC|GMT|CST|JST|KST)$", "", s, flags=re.I)
    aware = bool(re.search(r"(?:Z|[+-]\d{2}:?\d{2})$", s, flags=re.I))
    year = month = day = None
    hour = minute = second = 0
    m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ](\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?", s)
    if m:
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hour, minute, second = int(m.group(4) or 0), int(m.group(5) or 0), int(m.group(6) or 0)
    else:
        m = re.match(r"(\d{4})[./](\d{1,2})[./](\d{1,2})", s)
        if m:
            year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        else:
            m = re.match(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})", s)
            if m and m.group(2).lower() in _MONTHS:
                day, month, year = int(m.group(1)), _MONTHS[m.group(2).lower()], int(m.group(3))
            else:
                m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", s)
                if m:
                    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not year:
        return None
    try:
        if aware:
            when = datetime.datetime(year, month, day, hour, minute, second,
                                     tzinfo=datetime.timezone.utc)
        else:
            when = datetime.datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None
    return int(when.timestamp() * 1000)


def check_domain(monitor: dict) -> CheckResult:
    """查域名 WHOIS 到期时间。临期记 degraded、已过期记 down。

    WHOIS 查询失败（网络不通、被限流、格式没覆盖）一律算 degraded 并说明原因：
    查不到不等于域名出事，判成 down 会让这个监控变成误报机器。
    """
    cfg = monitor.get("config") or {}
    domain = normalize_domain(monitor.get("target"))
    timeout = _num(cfg.get("timeout"), 10, 1, 60)
    warn_days = _num(cfg.get("warn_days"), 30, 1, 365)
    if not domain:
        return _down(0, "域名格式不对，应形如 example.com")

    start = time.perf_counter()
    try:
        text = _whois_lookup(domain, timeout)
    except (OSError, ValueError) as e:
        return CheckResult(True, "degraded", (time.perf_counter() - start) * 1000,
                           f"WHOIS 查询失败：{_error_text(e, timeout)}")
    latency = (time.perf_counter() - start) * 1000

    if _WHOIS_RATE_RE.search(text):
        return CheckResult(True, "degraded", latency,
                           "WHOIS 服务器限流，本次没取到到期时间（把检查频率放慢些）")
    if _WHOIS_NOMATCH_RE.search(text):
        return _down(latency, f"域名 {domain} 未注册或已被删除",
                     {"domain": {"name": domain}})

    hit = _WHOIS_EXPIRE_RE.search(text)
    expire_at = parse_when(hit.group(1)) if hit else None
    if not expire_at:
        return CheckResult(True, "degraded", latency,
                           f"查到了 {domain} 的记录，但没识别出到期时间（该注册局格式未覆盖）")

    days = round((expire_at / 1000 - time.time()) / 86400, 1)
    info = {"domain": {"name": domain, "expire_at": expire_at, "days": days,
                       "registrar": _whois_registrar(text)}}
    day_text = time.strftime("%Y-%m-%d", time.localtime(expire_at / 1000))
    if days < 0:
        return _down(latency, f"域名已于 {day_text} 过期（{-days:.0f} 天前）", info)
    if days <= warn_days:
        return CheckResult(True, "degraded", latency,
                           f"域名 {day_text} 到期，还剩 {days:.0f} 天", info)
    return CheckResult(True, "up", latency, f"域名有效至 {day_text}（还剩 {days:.0f} 天）", info)
