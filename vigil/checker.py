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
import gzip
import http.client
import io
import logging
import os
import re
import socket
import ssl
import subprocess
import sys
import time
import zlib
from urllib.parse import quote, urljoin, urlsplit

from .monitor_rules import check_assertion, http_target, split_host_port, validate_host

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
        reason = getattr(e, "verify_message", None) or "请检查有效期、域名和证书链"
        return f"TLS 证书校验失败（{reason}）"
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


def _cert_info(sock) -> dict | None:
    """读 TLS 证书：到期时间、颁发者、主体、SAN。

    verify_mode=CERT_NONE（勾了"忽略证书错误"）时 Python 不解证书，
    getpeercert() 返回空 dict —— 此时返回 None，界面显示"未取得证书信息"，
    而不是编一个"0 天"。
    """
    try:
        cert = sock.getpeercert() or {}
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

def _remaining(deadline):
    seconds = deadline - time.perf_counter()
    if seconds <= 0:
        raise TimeoutError
    return seconds


def _read_payload(resp, sock, deadline):
    """限制累计读取时长和字节数，防止持续小流量响应长期占用工作线程。"""
    data = bytearray()
    while len(data) <= MAX_BODY_BYTES:
        seconds = _remaining(deadline)
        if sock is not None and sock.fileno() >= 0:
            sock.settimeout(seconds)
        chunk = resp.read1(min(65536, MAX_BODY_BYTES + 1 - len(data)))
        if not chunk:
            if resp.length:
                raise http.client.IncompleteRead(bytes(data), resp.length)
            break
        data.extend(chunk)
    _remaining(deadline)
    return bytes(data)


def _body_error(payload, encoding, ctype, cfg):
    keyword = str(cfg.get("keyword") or "").strip()
    path = str(cfg.get("json_path") or "").strip()
    check_json = cfg.get("json_check") or path
    if not keyword and not check_json:
        return None
    if encoding == "gzip" and len(payload) <= MAX_BODY_BYTES:
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
            payload = stream.read(MAX_BODY_BYTES + 1)
    elif encoding not in ("", "identity", "gzip"):
        return "响应使用了不支持的内容编码，无法校验"
    if len(payload) > MAX_BODY_BYTES:
        return "响应超过 2 MB，无法完整校验内容"
    if keyword:
        found = keyword in _decode_body(payload, ctype)
        if found and cfg.get("invert_keyword"):
            return "响应包含禁止出现的关键词"
        if not found and not cfg.get("invert_keyword"):
            return "响应缺少指定关键词"
    if check_json:
        return check_assertion(payload, path, cfg.get("json_expected", ""))
    return None


def check_http(monitor: dict) -> CheckResult:
    cfg = monitor.get("config") or {}
    url = str(monitor.get("target") or "").strip()
    method = (cfg.get("method") or "GET").upper()
    timeout = _num(cfg.get("timeout"), 10, 0.5, 300)
    follow = bool(cfg.get("follow_redirects", True))
    ignore_tls = bool(cfg.get("ignore_tls", False))
    headers = {k: v for k, v in parse_headers(cfg.get("headers")).items()
               if k.lower() not in ("host", "content-length", "transfer-encoding", "accept-encoding")}
    headers.setdefault("User-Agent", USER_AGENT)
    headers["Accept-Encoding"] = "identity"
    raw_body = cfg.get("body") or None
    body = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
    if body and method != "GET" and not any(k.lower() == "content-type" for k in headers):
        headers["Content-Type"] = "application/json"
    expected = _parse_expected(cfg.get("expected"))
    degraded_ms = _num(cfg.get("degraded_ms"), 0, 0, 10 ** 9)

    start = time.perf_counter()
    deadline = start + timeout
    info = {}
    ctx = None
    host = None
    try:
        hops = 0
        while True:
            parts = http_target(url)
            scheme, host = parts.scheme, parts.hostname
            port = parts.port or (443 if scheme == "https" else 80)
            safe_path = "/%:@!$&'()*+,;=-._~"
            path = quote(parts.path or "/", safe=safe_path)
            if parts.query:
                path += "?" + quote(parts.query, safe=safe_path + "?[]")
            if scheme == "https":
                if ctx is None:
                    ctx = ssl.create_default_context()
                    if ignore_tls:
                        ctx.check_hostname = False
                        ctx.verify_mode = ssl.CERT_NONE
                conn = http.client.HTTPSConnection(host, port, timeout=_remaining(deadline), context=ctx)
            else:
                conn = http.client.HTTPConnection(host, port, timeout=_remaining(deadline))
            try:
                conn.request(method, path, body=body, headers=headers)
                # getresponse() 可能因 Connection: close 立即释放套接字。
                # 跳转链只记录首个 HTTPS 入口，避免登录页覆盖站点自己的证书。
                if scheme == "https" and "cert" not in info and ctx.verify_mode != ssl.CERT_NONE:
                    cert = _cert_info(conn.sock)
                    if cert:
                        info["cert"] = {**cert, "host": host, "port": port}
                sock = conn.sock
                if sock is not None:
                    sock.settimeout(_remaining(deadline))
                resp = conn.getresponse()
                try:
                    code, reason = resp.status, resp.reason
                    info["http_status"] = code
                    loc = resp.getheader("Location") if follow and code in (301, 302, 303, 307, 308) else None
                    if not loc:
                        ctype = resp.getheader("Content-Type") or ""
                        encoding = (resp.getheader("Content-Encoding") or "").lower()
                        payload = _read_payload(resp, sock, deadline) if method != "HEAD" else b""
                        break
                finally:
                    resp.close()
            finally:
                conn.close()

            if hops >= 5:
                raise ValueError("重定向超过 5 次")
            hops += 1
            url = urljoin(url, loc)
            dest = http_target(url)
            if code in (301, 302, 303) and method != "HEAD":
                method, body = "GET", None
                headers = {k: v for k, v in headers.items() if k.lower() != "content-type"}
            dest_port = dest.port or (443 if dest.scheme == "https" else 80)
            if (scheme, host, port) != (dest.scheme, dest.hostname, dest_port):
                if body or method not in ("GET", "HEAD", "OPTIONS"):
                    raise ValueError("跨源重定向，已停止转发请求体或写入请求")
                # 自定义请求头也可能携带令牌，只保留探测器自身的默认头。
                headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "identity"}
        latency = (time.perf_counter() - start) * 1000
    except Exception as e:
        latency = (time.perf_counter() - start) * 1000
        if isinstance(e, ssl.SSLCertVerificationError):
            info["tls_error_host"] = host
        return _down(latency, _error_text(e, timeout), info)

    if not any(lo <= code <= hi for lo, hi in expected):
        extra = "（未跟随重定向）" if code in (301, 302, 303, 307, 308) and not follow else ""
        return _down(latency, f"HTTP {code} {reason}{extra}", info)

    try:
        error = _body_error(payload, encoding, ctype, cfg)
    except (OSError, EOFError, ValueError, zlib.error):
        error = "无法解析响应体或 JSON 校验规则"
    if error:
        return _down(latency, f"HTTP {code} · {error}", info)

    msg = f"HTTP {code} {reason} · {latency:.0f}ms"
    if cfg.get("json_check") or cfg.get("json_path"):
        msg += " · JSON 校验通过"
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
    deadline = start + timeout
    info = {}
    secure = cfg.get("tls")
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            info["connect_ms"] = round((time.perf_counter() - start) * 1000, 2)
            if secure:
                ctx = ssl.create_default_context()
                sock.settimeout(_remaining(deadline))
                with ctx.wrap_socket(sock, server_hostname=host) as tls:
                    cert = _cert_info(tls)
                    if not cert:
                        return _down((time.perf_counter() - start) * 1000, "未取得 TLS 证书", info)
                    info["cert"] = {**cert, "host": host, "port": port}
            _remaining(deadline)
            latency = (time.perf_counter() - start) * 1000
    except Exception as e:
        if isinstance(e, ssl.SSLCertVerificationError):
            info["tls_error_host"] = host
        stage = "TLS 握手" if "connect_ms" in info and secure else "TCP 连接"
        return _down((time.perf_counter() - start) * 1000, f"{stage}失败 · {_error_text(e, timeout)}", info)

    status = "degraded" if degraded_ms and latency > degraded_ms else "up"
    mode = "TLS 握手及证书校验" if secure else "TCP 连接"
    return CheckResult(True, status, latency, f"{mode}通过 · {latency:.0f}ms", info)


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
    try:
        validate_host(host)
    except ValueError as e:
        return _down(0, str(e))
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
        latency = float(m.group(1))
    threshold = _num(cfg.get("degraded_ms"), 0, 0, 600000)
    status = "degraded" if threshold and latency > threshold else "up"
    return CheckResult(True, status, latency, f"Ping 响应 · {latency:.0f}ms")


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
    deadline = time.perf_counter() + timeout
    with socket.create_connection((server, WHOIS_PORT), timeout=timeout) as sock:
        sock.sendall((domain + "\r\n").encode("ascii", "ignore"))
        chunks, total = [], 0
        while total < WHOIS_MAX_BYTES:
            sock.settimeout(_remaining(deadline))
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
    deadline = time.perf_counter() + timeout
    for _ in range(WHOIS_MAX_HOPS):
        if not server or server in seen:
            break
        seen.add(server)
        chunk = _whois_query(server, domain, _remaining(deadline))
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
