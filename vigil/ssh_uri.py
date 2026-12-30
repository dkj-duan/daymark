"""外部 SSH 启动参数解析器（PuTTY / Xshell / OpenSSH / MobaXterm / ssh://）。

供桌面入口、单实例交棒与设置页解析预览共用：当 USM / 齐治 / JumpServer 等堡垒机
把日迹配置为「本地 SSH 客户端」时，统一归一为临时会话连接参数。
凭据仅在内存中使用；日志与 UI 预览一律走 `redact_launch_args` / `redact_parsed`。
"""
from __future__ import annotations

import re
import shlex
from urllib.parse import unquote, urlsplit


_SCHEME_RE = re.compile(r"^(?:ssh|xshell|sftp)://", re.IGNORECASE)
_HOST_SAFE_RE = re.compile(r"^\[?[A-Za-z0-9._:%-]+\]?$")

CLIENT_TEMPLATES = (
    {
        "id": "putty",
        "name": "PuTTY 模板（推荐，支持自动传密码/令牌）",
        "example": "-ssh -P 22 -l user#target -pw <token> 127.0.0.1",
        "note": "USM/齐治/JumpServer 选择 PuTTY 并指向日迹 exe 即可自动建连",
    },
    {
        "id": "xshell",
        "name": "Xshell 模板（URL 传参）",
        "example": "-url ssh://user:<token>@127.0.0.1:2222",
        "note": "兼容裸 ssh:// 与 xshell://，支持未转义 # 复合堡垒机用户名",
    },
    {
        "id": "openssh",
        "name": "OpenSSH 模板（私钥 / 交互认证）",
        "example": "-p 2222 -i C:\\path\\id_rsa user@bastion.example.com",
        "note": "若不带密码/私钥，连上后可在终端里交互输入密码或 OTP 动态码",
    },
    {
        "id": "mobaxterm",
        "name": "MobaXterm 模板",
        "example": '-newtab "ssh -p 2222 user@127.0.0.1"',
        "note": "兼容 -newtab 与 -exec 包裹的 ssh 命令",
    },
)


def _safe_port(raw, default: int = 22) -> int:
    try:
        p = int(raw)
        if 1 <= p <= 65535:
            return p
    except (TypeError, ValueError):
        pass
    return default


def _split_user_host(token: str) -> tuple[str, str, int | None]:
    """拆分 `user@host`、`user@host:port`、`host:port` 或 `[::1]:2222`。"""
    s = str(token or "").strip()
    user = ""
    if "@" in s:
        user, s = s.rsplit("@", 1)
        user = user.strip()
    port = None
    if s.startswith("["):
        end = s.find("]")
        if end != -1:
            host = s[1:end]
            rest = s[end + 1:]
            if rest.startswith(":"):
                port = _safe_port(rest[1:], 0) or None
            return user, host.strip(), port
    if s.count(":") == 1:
        h, p = s.rsplit(":", 1)
        if p.isdigit():
            return user, h.strip(), _safe_port(p, 0) or None
    return user, s.strip(), port


def _parse_uri(raw: str) -> dict | None:
    """解析 `ssh://[user[:pass]@]host[:port]` 或 `xshell://...`（兼容 userinfo 含裸 #）。"""
    s = str(raw or "").strip().strip('"').strip("'")
    if not _SCHEME_RE.match(s):
        return None
    scheme_end = s.index("://") + 3
    body = s[scheme_end:]
    slash_idx = body.find("/")
    q_idx = body.find("?")
    cut = len(body)
    if slash_idx != -1:
        cut = min(cut, slash_idx)
    if q_idx != -1:
        cut = min(cut, q_idx)
    authority = body[:cut]
    query = ""
    if q_idx != -1:
        end_q = body.find("/", q_idx) if slash_idx > q_idx else len(body)
        query = body[q_idx + 1:end_q if end_q != -1 else len(body)]

    if "@" in authority:
        userinfo, hostport = authority.rsplit("@", 1)
        if ":" in userinfo:
            user, pw = userinfo.split(":", 1)
        else:
            user, pw = userinfo, ""
        user = unquote(user).strip()
        pw = unquote(pw)
    else:
        user, pw = "", ""
        hostport = authority

    parsed = urlsplit(f"ssh://{hostport}")
    host = (parsed.hostname or "").strip()
    if not host:
        return None
    port = _safe_port(parsed.port, 22)
    title = ""
    if query:
        for pair in query.split("&"):
            if pair.startswith("name=") or pair.startswith("title="):
                title = unquote(pair.split("=", 1)[1]).strip()[:80]
                break
    return {
        "host": host,
        "port": port,
        "username": user or "root",
        "password": pw,
        "key_path": "",
        "key_passphrase": "",
        "auth_type": "password",
        "title": title or host,
        "source_format": "xshell" if s.lower().startswith("xshell://") else "uri",
        "ephemeral": True,
    }


def _parse_tokens(tokens: list[str], source_hint: str = "") -> dict | None:
    if not tokens:
        return None
    args = list(tokens)
    if args and re.match(r"^(?:.*[/\\])?(?:ssh|putty|xshell|mobaxterm|daymark|vigil|vigil_desktop|日迹)(?:\.exe)?$", args[0].lower()):
        args = args[1:]

    # MobaXterm / Xshell 包装参数
    i = 0
    while i < len(args):
        low = args[i].lower()
        if low in ("-newtab", "-exec", "-cmd") and i + 1 < len(args):
            inner = args[i + 1].strip()
            if _SCHEME_RE.match(inner):
                res = _parse_uri(inner)
                if res:
                    res["source_format"] = source_hint or "mobaxterm"
                    return res
            if re.match(r"^ssh(?:\s|$)", inner, re.IGNORECASE):
                try:
                    sub = shlex.split(inner, posix=False)
                except ValueError:
                    sub = inner.split()
                sub = [t.strip('"').strip("'") for t in sub if t.strip()]
                res = _parse_tokens(sub, source_hint="mobaxterm")
                if res:
                    return res
        if low == "-url" and i + 1 < len(args):
            res = _parse_uri(args[i + 1])
            if res:
                res["source_format"] = source_hint or "xshell"
                return res
        i += 1

    # 直接传入的 ssh:// / xshell:// URL
    for tok in args:
        if _SCHEME_RE.match(tok.strip()):
            res = _parse_uri(tok)
            if res:
                if source_hint:
                    res["source_format"] = source_hint
                return res

    # PuTTY / OpenSSH 参数解析
    host = ""
    port = 22
    user = ""
    password = ""
    key_path = ""
    title = ""
    saw_putty = False
    saw_openssh = False
    skip_next = {"-o", "-c", "-m", "-b", "-d", "-e", "-f", "-j", "-w", "-r", "-log", "-pwfile"}
    i = 0
    while i < len(args):
        tok = args[i]
        low = tok.lower()
        if low == "-ssh":
            saw_putty = True
            i += 1
            continue
        if tok == "-P" and i + 1 < len(args):
            saw_putty = True
            port = _safe_port(args[i + 1], port)
            i += 2
            continue
        if tok == "-p" and i + 1 < len(args):
            saw_openssh = True
            port = _safe_port(args[i + 1], port)
            i += 2
            continue
        if low == "-l" and i + 1 < len(args):
            user = args[i + 1].strip()
            i += 2
            continue
        if low == "-pw" and i + 1 < len(args):
            saw_putty = True
            password = args[i + 1]
            i += 2
            continue
        if low == "-i" and i + 1 < len(args):
            key_path = args[i + 1].strip().strip('"').strip("'")
            i += 2
            continue
        if low in ("-title", "-session") and i + 1 < len(args):
            title = args[i + 1].strip()[:80]
            i += 2
            continue
        if low == "-load" and i + 1 < len(args):
            i += 2
            continue
        if low in skip_next and i + 1 < len(args):
            saw_openssh = True
            i += 2
            continue
        if low.startswith("-") and low != "-":
            i += 1
            continue
        if not host:
            u, h, inline_port = _split_user_host(tok)
            if h and _HOST_SAFE_RE.match(h) and not h.startswith("-"):
                host = h
                if u and not user:
                    user = u
                if inline_port:
                    port = inline_port
        i += 1

    if not host:
        return None
    has_signal = bool(saw_putty or saw_openssh or user or password or key_path or port != 22)
    if not has_signal:
        return None
    fmt = source_hint or ("putty" if saw_putty else "openssh")
    return {
        "host": host,
        "port": port,
        "username": user or "root",
        "password": password,
        "key_path": key_path,
        "key_passphrase": "",
        "auth_type": "key" if (key_path and not password) else "password",
        "title": title or host,
        "source_format": fmt,
        "ephemeral": True,
    }


def parse_ssh_launch_args(argv: list[str]) -> dict | None:
    """从进程启动参数中解析外部 SSH 连接意图；无 SSH 意图时返回 None。"""
    if not argv:
        return None
    cleaned = [str(a) for a in argv if str(a) and str(a) not in ("--tray", "--desktop")]
    if not cleaned:
        return None
    if len(cleaned) == 1 and any(ch.isspace() for ch in cleaned[0]):
        return parse_ssh_command_line(cleaned[0])
    return _parse_tokens(cleaned)


def parse_ssh_command_line(text: str) -> dict | None:
    """解析整行命令文本（供设置页解析预览与测试共用）。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    if _SCHEME_RE.match(raw):
        return _parse_uri(raw)
    try:
        tokens = shlex.split(raw, posix=False)
    except ValueError:
        tokens = raw.split()
    tokens = [t.strip('"').strip("'") for t in tokens if t.strip()]
    return _parse_tokens(tokens)


def redact_launch_args(argv: list[str]) -> str:
    """日志/提示用参数脱敏：屏蔽 `-pw` 后值及 URL 内密码段。"""
    out: list[str] = []
    mask_next = False
    for raw in argv or []:
        s = str(raw)
        if mask_next:
            out.append("***")
            mask_next = False
            continue
        if s.lower() == "-pw":
            out.append(s)
            mask_next = True
            continue
        if _SCHEME_RE.match(s) and "@" in s:
            s = re.sub(r"(://[^:/\s]+):([^@\s]+)@", r"\1:***@", s)
        out.append(s)
    return " ".join(out)


def redact_parsed(parsed: dict | None) -> dict | None:
    """脱敏视图：抹除明文密码与私钥口令，只保留 has_password / has_key 标记。"""
    if not parsed:
        return None
    return {
        "host": parsed.get("host") or "",
        "port": int(parsed.get("port") or 22),
        "username": parsed.get("username") or "root",
        "auth_type": parsed.get("auth_type") or "password",
        "title": parsed.get("title") or parsed.get("host") or "",
        "source_format": parsed.get("source_format") or "external",
        "has_password": bool(parsed.get("password")),
        "has_key": bool(parsed.get("key_path")),
        "key_path": parsed.get("key_path") or "",
        "ephemeral": True,
    }
