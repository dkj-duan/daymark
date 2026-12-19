"""监控配置和响应断言。试测、保存和定时检查共享规则。"""
import ipaddress
import json
import math
import re
from urllib.parse import urlsplit


def overall_state(states):
    """未知、延迟、待确认都不能显示为全部在线。"""
    for state in ("down", "stale", "retrying", "degraded", "pending", "up"):
        if state in states:
            return state
    return "paused"


def validate_host(host: str):
    if not host or host.startswith("-") or re.search(r"[\s\x00-\x1f/\\?#@]", host):
        raise ValueError("请填写主机名或 IP 地址")
    try:
        ipaddress.ip_address(host)
        return
    except ValueError:
        pass
    try:
        ascii_host = host.rstrip(".").encode("idna").decode("ascii")
    except UnicodeError:
        raise ValueError("主机名格式不正确") from None
    if (not ascii_host or len(ascii_host) > 253 or host.endswith("..")
            or not re.fullmatch(r"[A-Za-z0-9_.-]+", ascii_host)
            or re.fullmatch(r"\d+(?:\.\d+){3}", ascii_host)):
        raise ValueError("主机名或 IP 地址格式不正确")


def split_host_port(target: str):
    """只接受单个 host:port，包括 [IPv6]:port。"""
    match = re.fullmatch(r"(?:\[([^\]]+)\]|([^:\[\]]+)):([0-9]{1,5})", target.strip())
    if not match:
        raise ValueError("应形如 主机:端口 或 [IPv6]:端口")
    ipv6, host, port = match.groups()
    if ipv6:
        ipaddress.IPv6Address(ipv6)
        host = ipv6
    validate_host(host)
    if not 1 <= int(port) <= 65535:
        raise ValueError("端口范围为 1 到 65535")
    return host, int(port)


def http_target(url):
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ValueError("网址或端口格式不正确") from None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("请填写完整的 HTTP 或 HTTPS 地址")
    if parts.username is not None:
        raise ValueError("请勿在网址中嵌入账号密码")
    if port == 0 or parts.netloc.endswith(":") or re.search(r"[\s\x00-\x1f\\]", url):
        raise ValueError("请检查网址中的端口或空白字符")
    validate_host(parts.hostname)
    return parts


def validate_expected(raw):
    if raw.lower() in ("any", "*", "任意", "所有"):
        return
    for token in re.split(r"[,;\s]+", raw):
        match = re.fullmatch(r"([1-5][0-9]{2})(?:-([1-5][0-9]{2}))?", token)
        if not match or (match[2] and match[1] > match[2]):
            raise ValueError("期望状态码应为 100 到 599，可填写 200-299,304 或 any")


def _invalid_number(_):
    raise ValueError("无效的 JSON 数字")


def validate_assertion(path, expected):
    if not path and not expected:
        return
    if not path or len(path) > 256 or not re.fullmatch(r"[\w-]+(?:\.[\w-]+)*", path):
        raise ValueError("请填写 JSON 字段路径，例如 data.status 或 items.0.ready")
    try:
        value = json.loads(expected, parse_constant=_invalid_number)
    except (ValueError, RecursionError):
        raise ValueError('请填写 JSON 值，例如 true、0 或 "ok"') from None
    if isinstance(value, (list, dict)) or (isinstance(value, float) and not math.isfinite(value)):
        raise ValueError("只支持 JSON 字符串、数字、布尔值和 null")
    return value


def check_assertion(payload, path, expected):
    """不在心跳、通知或错误信息中写入接口响应值。"""
    required = validate_assertion(path, expected)
    try:
        value = json.loads(payload, parse_constant=_invalid_number)
    except (ValueError, RecursionError):
        return "响应不是有效的 JSON"
    if not path:
        return None
    for key in path.split("."):
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and key.isascii() and key.isdecimal() and int(key) < len(value):
            value = value[int(key)]
        else:
            return f"JSON 字段 {path} 不存在"
    # Python 中 True == 1，但两者的 JSON 类型不同。
    if isinstance(value, bool) != isinstance(required, bool) or value != required:
        return f"JSON 字段 {path} 与期望值不符"
    return None
