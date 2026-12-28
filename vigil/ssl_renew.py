"""站点监控 ↔ SSH 证书续签联动模块（全三期）：
1. 多生态只读探测：certbot / acme.sh / Caddy / 1Panel / 宝塔（bt）+ Web 服务 + timer/cron + sudo 能力；
2. 远程试运行（--dry-run）、一键续期与源站证书回查，并比对源站 vs 线上边缘证书到期日；
3. 可视化下发 deploy hook / cron（预览审批 + .daymark-bak-* 自动备份 + 重载前强制语法校验）；
4. 主动 Webhook 回传（DPAPI 加密 Token + 常量时间比对）与被动 SSH 拉取双通道；
5. 结构化续签历史记录（保存在 monitors.config.ssl_renew.history，上限 20 条）。

安全底线：
- 凭据单源：只存 ssh_host_id，连接时在服务端读取 ssh_hosts；
- cert_name / cert_path 严格白名单校验，杜绝 Shell 注入；
- 所有变更操作（下发脚本 / 正式续期）均需上层传入 confirmed=True；
- 所有回显与日志一律走 ssh_ai_agent.redact_secrets 脱敏。
"""
from __future__ import annotations

import base64
import datetime as _dt
import hmac
import logging
import re
import secrets as _pysecrets
import shlex
import time
from typing import Any
from urllib.parse import urlparse

from . import secrets as secret_store
from . import ssh_ai_agent, ssh_tools

log = logging.getLogger("vigil.ssl_renew")

VALID_CLIENTS = ("certbot", "acme.sh", "caddy", "1panel", "bt", "unknown")
VALID_SERVICES = ("nginx", "apache2", "httpd", "caddy", "none")
HISTORY_MAX = 20
_RE_CERT_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,159}$")
_RE_CERT_PATH = re.compile(r"^/[A-Za-z0-9._/-]{1,300}$")
_RE_OPENSSL_DATE = re.compile(r"notAfter\s*=\s*(.+)", re.I)


def host_of(target: str) -> str:
    raw = str(target or "").strip()
    if not raw:
        return ""
    if "://" not in raw:
        raw = "https://" + raw
    try:
        return (urlparse(raw).hostname or "").strip().lower()
    except ValueError:
        return ""


def validate_cert_name(name: str) -> str:
    text = str(name or "").strip()
    if not text or not _RE_CERT_NAME.match(text):
        raise ValueError("证书名称仅允许字母、数字、点、横线和下划线（1~160 字符）")
    return text


def validate_cert_path(path: str) -> str:
    text = str(path or "").strip()
    if not text:
        return ""
    if ".." in text or not _RE_CERT_PATH.match(text):
        raise ValueError("证书路径必须为不含 .. 的合法绝对路径")
    return text


def validate_service(service: str) -> str:
    val = str(service or "nginx").strip().lower()
    return val if val in VALID_SERVICES else "nginx"


def validate_client(client: str) -> str:
    val = str(client or "certbot").strip().lower()
    return val if val in VALID_CLIENTS else "certbot"


def domain_matches(pattern: str, host: str) -> bool:
    p = str(pattern or "").strip().lower()
    h = str(host or "").strip().lower()
    if not p or not h:
        return False
    if p == h:
        return True
    if p.startswith("*.") and h.endswith(p[1:]):
        # *.example.com 匹配 a.example.com（不匹配根域 example.com 或多级子域）
        return h.count(".") == p.count(".")
    return False


def parse_openssl_enddate(text: str) -> int:
    """解析 `openssl x509 -enddate` 输出为毫秒时间戳（失败返回 0）。"""
    m = _RE_OPENSSL_DATE.search(str(text or ""))
    if not m:
        return 0
    raw = " ".join(m.group(1).strip().split())
    for fmt in ("%b %d %H:%M:%S %Y %Z", "%b %d %H:%M:%S %Y"):
        try:
            dt = _dt.datetime.strptime(raw, fmt)
            if fmt.endswith("%Z"):
                dt = dt.replace(tzinfo=_dt.timezone.utc)
            else:
                dt = dt.replace(tzinfo=_dt.timezone.utc)
            return int(dt.timestamp() * 1000)
        except ValueError:
            continue
    return 0


# ==================== 敏感 Token 托管 ====================


def new_callback_token() -> str:
    return _pysecrets.token_urlsafe(24)


def protect_token(plain: str) -> str:
    if not plain:
        return ""
    return secret_store.protect(plain)


def unprotect_token(stored: str) -> str:
    if not stored:
        return ""
    return secret_store.unprotect(stored)


def verify_callback_token(stored_enc: str, provided: str) -> bool:
    if not stored_enc or not provided:
        return False
    expected = unprotect_token(stored_enc)
    if not expected:
        return False
    return hmac.compare_digest(str(expected).encode("utf-8"), str(provided).encode("utf-8"))


def mask_ssl_renew(raw: dict | None) -> dict:
    """对外输出脱敏后的 ssl_renew 配置（绝不回传回调明文 Token）。"""
    src = dict(raw or {})
    has_token = bool(src.get("callback_token_enc"))
    src.pop("callback_token_enc", None)
    src["has_callback_token"] = has_token
    if not isinstance(src.get("history"), list):
        src["history"] = []
    return src


def append_history(ssl_cfg: dict, entry: dict) -> dict:
    out = dict(ssl_cfg or {})
    hist = list(out.get("history") or [])
    clean = {
        "at": int(entry.get("at") or time.time() * 1000),
        "kind": str(entry.get("kind") or "renew"),  # renew | dry_run | apply | sync | callback
        "ok": bool(entry.get("ok")),
        "summary": ssh_ai_agent.redact_secrets(str(entry.get("summary") or ""))[:400],
        "source_expire": int(entry.get("source_expire") or 0),
        "edge_expire": int(entry.get("edge_expire") or 0),
    }
    hist.insert(0, clean)
    out["history"] = hist[:HISTORY_MAX]
    return out


def compare_source_edge(source_expire_ms: int, edge_expire_ms: int) -> dict:
    """对比源站证书与线上边缘证书到期日，快速发现未重载或 CDN 缓存旧证。"""
    src = int(source_expire_ms or 0)
    edge = int(edge_expire_ms or 0)
    if not src or not edge:
        return {"state": "unknown", "label": "待双端对比", "diff_days": None}
    diff_days = round((src - edge) / 86_400_000, 1)
    if abs(diff_days) <= 1.0:
        return {"state": "synced", "label": "源站与线上一致", "diff_days": diff_days}
    if diff_days > 1.0:
        return {"state": "source_newer", "label": f"源站比线上新 {diff_days:g} 天（可能未重载或 CDN 未同步）", "diff_days": diff_days}
    return {"state": "edge_newer", "label": f"线上比源站新 {abs(diff_days):g} 天（可能由 CDN/网关托管）", "diff_days": diff_days}


# ==================== 短连接 SSH 执行器 ====================


def make_ssh_runner(storage, host_id: int):
    """创建连接到已保存 SSH 主机的临时执行函数 runner(cmd, timeout=20) -> (out, rc)。"""
    profile = storage.get_ssh_host(int(host_id))
    if not profile:
        raise ValueError("绑定的 SSH 主机不存在，可能已被删除")
    if not ssh_tools.paramiko_available():
        raise RuntimeError("尚未安装 paramiko，请先在 SSH 页面完成安装")

    import paramiko  # type: ignore

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    connect_kwargs: dict[str, Any] = {
        "hostname": profile["host"],
        "port": int(profile.get("port") or 22),
        "username": profile.get("username") or "root",
        "timeout": 12,
        "banner_timeout": 12,
        "auth_timeout": 12,
    }
    auth_type = str(profile.get("auth_type") or "password")
    if auth_type == "key" and profile.get("key_path"):
        connect_kwargs["key_filename"] = profile["key_path"]
        if profile.get("key_passphrase"):
            connect_kwargs["passphrase"] = profile["key_passphrase"]
    else:
        connect_kwargs["password"] = profile.get("password") or ""

    client.connect(**connect_kwargs)

    class _Runner:
        def __call__(self, cmd: str, timeout: int = 25) -> tuple[str, int]:
            stdin, stdout, stderr = client.exec_command(cmd, timeout=timeout)
            try:
                stdin.close()
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)
            out = stdout.read().decode("utf-8", "replace")
            err = stderr.read().decode("utf-8", "replace")
            rc = stdout.channel.recv_exit_status()
            merged = out + (("\n[stderr]\n" + err.strip()) if err.strip() else "")
            return ssh_ai_agent.redact_secrets(ssh_ai_agent.strip_ansi(merged)).strip(), int(rc)

        def close(self) -> None:
            try:
                client.close()
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)

    return _Runner(), profile


# ==================== 多生态只读探测与解析 ====================

_PROBE_SCRIPT = (
    "echo '===SUDO==='; (sudo -n true 2>/dev/null || [ \"$(id -u)\" = \"0\" ]) && echo YES || echo NO; "
    "echo '===BIN==='; "
    "for b in certbot nginx apache2 httpd caddy acme.sh 1panel bt; do "
    "  command -v \"$b\" >/dev/null 2>&1 && echo \"BIN:$b\"; "
    "done; "
    "[ -x \"$HOME/.acme.sh/acme.sh\" ] && echo 'BIN:acme.sh_home'; "
    "[ -x /root/.acme.sh/acme.sh ] && echo 'BIN:acme.sh_root'; "
    "[ -d /opt/1panel ] && echo 'DIR:1panel'; "
    "[ -d /www/server/panel ] && echo 'DIR:bt'; "
    "echo '===SVC==='; "
    "for s in nginx apache2 httpd caddy; do "
    "  systemctl is-active \"$s\" 2>/dev/null | grep -q '^active$' && echo \"SVC:$s\"; "
    "done; "
    "echo '===TIMER==='; "
    "systemctl list-timers --all --no-pager 2>/dev/null | grep -iE 'certbot|acme|caddy' || true; "
    "echo '===CRON==='; "
    "(crontab -l 2>/dev/null; grep -hE 'certbot|acme\\.sh' /etc/crontab /etc/cron.d/* 2>/dev/null) | grep -iE 'certbot|acme\\.sh' || true; "
    "echo '===CERTBOT==='; "
    "if command -v certbot >/dev/null 2>&1; then "
    "  (if [ \"$(id -u)\" = \"0\" ]; then certbot certificates; else sudo -n certbot certificates; fi) 2>&1 || true; "
    "fi; "
    "echo '===ACME==='; "
    "ACME=$(command -v acme.sh 2>/dev/null || [ -x \"$HOME/.acme.sh/acme.sh\" ] && echo \"$HOME/.acme.sh/acme.sh\" || ([ -x /root/.acme.sh/acme.sh ] && echo /root/.acme.sh/acme.sh || true)); "
    "if [ -n \"$ACME\" ]; then \"$ACME\" --list 2>/dev/null || true; fi; "
    "echo '===NGINX_SSL==='; "
    "if command -v nginx >/dev/null 2>&1; then "
    "  (if [ \"$(id -u)\" = \"0\" ]; then nginx -T; else sudo -n nginx -T; fi) 2>/dev/null | grep -E '^[[:space:]]*(server_name|ssl_certificate)[[:space:]]' | head -n 120 || true; "
    "fi"
)


def parse_certbot_certificates(text: str) -> list[dict]:
    certs: list[dict] = []
    cur: dict | None = None
    for line in str(text or "").splitlines():
        s = line.strip()
        if s.startswith("Certificate Name:"):
            if cur:
                certs.append(cur)
            cur = {"name": s.split(":", 1)[1].strip(), "domains": [], "expiry": "", "cert_path": "", "client": "certbot"}
        elif cur is not None:
            if s.startswith("Domains:"):
                cur["domains"] = [d.strip().lower() for d in s.split(":", 1)[1].split() if d.strip()]
            elif s.startswith("Expiry Date:"):
                cur["expiry"] = s.split(":", 1)[1].strip().split("(", 1)[0].strip()
            elif s.startswith("Certificate Path:"):
                cur["cert_path"] = s.split(":", 1)[1].strip()
    if cur:
        certs.append(cur)
    return certs


def parse_acme_list(text: str) -> list[dict]:
    certs: list[dict] = []
    for line in str(text or "").splitlines():
        s = line.strip()
        if not s or s.startswith("Main_Domain"):
            continue
        cols = re.split(r"\s{2,}", s)
        if not cols:
            continue
        main = cols[0].strip().lower()
        if "." not in main:
            continue
        san_raw = cols[2].strip() if len(cols) >= 3 else ""
        sans = [d.strip().lower() for d in san_raw.split(",") if d.strip() and d.strip().lower() != "no"]
        domains = list(dict.fromkeys([main] + sans))
        renew = cols[-1].strip() if len(cols) >= 4 else ""
        certs.append({"name": main, "domains": domains, "expiry": renew, "cert_path": "", "client": "acme.sh"})
    return certs


def parse_nginx_ssl_map(text: str) -> dict[str, str]:
    """从 `nginx -T` 摘录的 server_name / ssl_certificate 行建立 域名 → 证书路径 映射。"""
    mapping: dict[str, str] = {}
    cur_names: list[str] = []
    for raw_line in str(text or "").splitlines():
        s = raw_line.strip().rstrip(";")
        if s.startswith("server_name "):
            names = [n.strip().lower() for n in s.split()[1:] if n.strip() and n.strip() not in ("_", "localhost")]
            cur_names = names
        elif s.startswith("ssl_certificate ") and not s.startswith("ssl_certificate_key "):
            parts = s.split(None, 1)
            if len(parts) == 2 and parts[1].startswith("/"):
                cert_p = parts[1].strip().strip('"').strip("'")
                for nm in cur_names:
                    mapping.setdefault(nm, cert_p)
    return mapping


def discover_ssh_sites(runner) -> list[dict]:
    """通过只读 `nginx -T` 发现服务器上的 HTTPS/HTTP 站点，供批量导入监控。"""
    cmd = (
        "if command -v nginx >/dev/null 2>&1; then "
        "  (if [ \"$(id -u)\" = \"0\" ]; then nginx -T; else sudo -n nginx -T; fi) 2>/dev/null "
        "  | grep -E '^[[:space:]]*(server|server_name|listen|ssl_certificate)[[:space:]]|\\}' | head -n 400; "
        "fi"
    )
    raw, _ = runner(cmd, timeout=20)
    sites: list[dict] = []
    seen_targets: set[str] = set()
    cur_names: list[str] = []
    cur_ssl = False
    cur_cert = ""

    def _flush() -> None:
        nonlocal cur_names, cur_ssl, cur_cert
        for nm in cur_names:
            if nm.startswith("*.") or "." not in nm or nm in ("_", "localhost"):
                continue
            scheme = "https" if (cur_ssl or cur_cert) else "http"
            target = f"{scheme}://{nm}"
            if target in seen_targets:
                continue
            seen_targets.add(target)
            sites.append({
                "name": nm,
                "target": target,
                "type": "http",
                "cert_path": cur_cert,
                "ssl": bool(cur_ssl or cur_cert),
            })
        cur_names = []
        cur_ssl = False
        cur_cert = ""

    for line in raw.splitlines():
        s = line.strip()
        if re.match(r"^server\s*\{?$", s):
            _flush()
        elif s.startswith("server_name "):
            toks = s.rstrip(";").split()[1:]
            cur_names.extend(t.strip().lower() for t in toks if t.strip())
        elif s.startswith("listen ") and ("443" in s or "ssl" in s):
            cur_ssl = True
        elif s.startswith("ssl_certificate ") and not s.startswith("ssl_certificate_key "):
            parts = s.rstrip(";").split(None, 1)
            if len(parts) == 2 and parts[1].startswith("/"):
                cur_cert = parts[1].strip().strip('"').strip("'")
                cur_ssl = True
        elif s == "}":
            _flush()
    _flush()
    return sites[:100]


def quick_fault_diag(runner, service: str = "nginx") -> str:
    """故障时自动采集的极简只读诊断快照（均脱敏）。"""
    svc = validate_service(service)
    svc_cmd = f"systemctl status {shlex.quote(svc)} --no-pager -n 10 2>&1 || true" if svc != "none" else "echo '未指定服务'"
    cmd = (
        "echo '## 负载与内存'; uptime; free -m 2>/dev/null | head -3; "
        "echo '## 磁盘'; df -h / 2>/dev/null | tail -1; "
        f"echo '## 服务({svc})'; {svc_cmd}; "
        "echo '## Nginx 错误日志'; tail -n 12 /var/log/nginx/error.log 2>/dev/null || true"
    )
    out, _ = runner(cmd, timeout=15)
    return ssh_ai_agent.redact_secrets(ssh_ai_agent.strip_ansi(out))[:2500]


def parse_probe_output(raw: str, target_host: str = "") -> dict:
    sections: dict[str, list[str]] = {}
    cur = ""
    for line in str(raw or "").splitlines():
        m = re.match(r"^===([A-Z_]+)===$", line.strip())
        if m:
            cur = m.group(1)
            sections.setdefault(cur, [])
            continue
        if cur:
            sections[cur].append(line)

    sudo_ok = any("YES" in x for x in sections.get("SUDO") or [])
    bins = set(x.strip() for x in sections.get("BIN") or [] if x.strip())
    ecosystems: list[str] = []
    if "BIN:certbot" in bins:
        ecosystems.append("certbot")
    if any(b.startswith("BIN:acme.sh") for b in bins):
        ecosystems.append("acme.sh")
    if "BIN:caddy" in bins:
        ecosystems.append("caddy")
    if "BIN:1panel" in bins or "DIR:1panel" in bins:
        ecosystems.append("1panel")
    if "BIN:bt" in bins or "DIR:bt" in bins:
        ecosystems.append("bt")

    active_services = [x.split(":", 1)[1] for x in sections.get("SVC") or [] if x.startswith("SVC:")]
    if not active_services:
        for s in ("nginx", "apache2", "httpd", "caddy"):
            if f"BIN:{s}" in bins:
                active_services.append(s)

    timer_lines = [x.strip() for x in sections.get("TIMER") or [] if x.strip()]
    cron_lines = [x.strip() for x in sections.get("CRON") or [] if x.strip()]
    certs = parse_certbot_certificates("\n".join(sections.get("CERTBOT") or []))
    certs.extend(parse_acme_list("\n".join(sections.get("ACME") or [])))
    nginx_ssl_map = parse_nginx_ssl_map("\n".join(sections.get("NGINX_SSL") or []))
    # 为 acme.sh / 未带 cert_path 的证书自动从 nginx -T 反查真实源站证书路径！
    for c in certs:
        if not c.get("cert_path"):
            for d in c.get("domains") or []:
                hit = nginx_ssl_map.get(d) or next(
                    (p for nm, p in nginx_ssl_map.items() if domain_matches(d, nm)),
                    "",
                )
                if hit:
                    c["cert_path"] = hit
                    break

    host = str(target_host or "").strip().lower()
    matched = None
    if host:
        matched = next((c for c in certs if host in (c.get("domains") or [])), None)
        if matched is None:
            matched = next((c for c in certs if any(domain_matches(d, host) for d in (c.get("domains") or []))), None)

    primary_client = (matched["client"] if matched
                      else (ecosystems[0] if ecosystems else "unknown"))
    primary_service = active_services[0] if active_services else "nginx"
    nginx_direct_cert = nginx_ssl_map.get(host, "") if host else ""
    return {
        "sudo_nopass": sudo_ok,
        "ecosystems": ecosystems,
        "active_services": active_services,
        "has_timer": bool(timer_lines),
        "timer_lines": timer_lines[:10],
        "has_cron": bool(cron_lines),
        "cron_lines": cron_lines[:10],
        "certificates": certs,
        "matched_cert": matched,
        "nginx_cert_path": nginx_direct_cert,
        "suggested_client": primary_client,
        "suggested_service": primary_service,
    }


def probe_server(runner, target_host: str, existing_cert_path: str = "") -> dict:
    raw, rc = runner(_PROBE_SCRIPT, timeout=25)
    info = parse_probe_output(raw, target_host)
    info["probe_rc"] = rc
    info["raw_excerpt"] = raw[:2000]
    cpath = ((info.get("matched_cert") or {}).get("cert_path")
             or info.get("nginx_cert_path")
             or existing_cert_path)
    source_expire = 0
    if cpath:
        try:
            safe_p = validate_cert_path(cpath)
            if safe_p:
                out, _ = runner(f"openssl x509 -enddate -noout -in {shlex.quote(safe_p)} 2>/dev/null || true", timeout=10)
                source_expire = parse_openssl_enddate(out)
                if source_expire and info.get("matched_cert") and not info["matched_cert"].get("cert_path"):
                    info["matched_cert"]["cert_path"] = safe_p
                elif source_expire and not info.get("nginx_cert_path"):
                    info["nginx_cert_path"] = safe_p
        except ValueError:
            source_expire = 0
    info["source_expire"] = source_expire
    info["detected_cert_path"] = cpath if source_expire else ""
    return info


# ==================== 命令 / Deploy Hook / Cron 生成 ====================


def _reload_snippet(service: str) -> str:
    if service == "nginx":
        return "nginx -t && systemctl reload nginx"
    if service == "apache2":
        return "apachectl -t && systemctl reload apache2"
    if service == "httpd":
        return "apachectl -t && systemctl reload httpd"
    if service == "caddy":
        return "systemctl reload caddy"
    return "true"


def build_plan(
    *,
    client: str,
    service: str,
    cert_name: str,
    callback_url: str = "",
    callback_token: str = "",
) -> dict:
    c = validate_client(client)
    svc = validate_service(service)
    name = validate_cert_name(cert_name)
    reload_cmd = _reload_snippet(svc)
    hook_path = f"/etc/letsencrypt/renewal-hooks/deploy/daymark-{re.sub(r'[^A-Za-z0-9._-]', '-', name)}.sh"
    cron_path = f"/etc/cron.d/daymark-cert-{re.sub(r'[^A-Za-z0-9._-]', '-', name)}"

    cb_line = ""
    if callback_url and callback_token:
        safe_url = shlex.quote(callback_url)
        safe_hdr = shlex.quote(f"Authorization: Bearer {callback_token}")
        cb_line = (
            "\n# 回传续签结果给日迹（失败不阻断续签）\n"
            f"EXP=$(openssl x509 -enddate -noout -in \"/etc/letsencrypt/live/{name}/fullchain.pem\" 2>/dev/null | cut -d= -f2 || true)\n"
            f"curl -sS -m 5 -X POST {safe_url} "
            f"-H 'Content-Type: application/json' "
            f"-H {safe_hdr} "
            f"-d \"{{\\\"ok\\\":true,\\\"cert_name\\\":\\\"{name}\\\",\\\"reloaded\\\":true,\\\"summary\\\":\\\"Certbot 自动续签完成\\\",\\\"enddate\\\":\\\"$EXP\\\"}}\" >/dev/null 2>&1 || true\n"
        )

    if c == "acme.sh":
        acme_bin = "$(command -v acme.sh || echo \"$HOME/.acme.sh/acme.sh\")"
        # 严禁在试运行中使用 --force，避免误触发真实续签耗尽速率限制！
        dry_cmd = f"{acme_bin} --info -d {shlex.quote(name)}"
        renew_cmd = f"{acme_bin} --renew -d {shlex.quote(name)} && {reload_cmd}"
        hook_script = f"#!/bin/sh\nset -e\n{reload_cmd}\n{cb_line}"
        cron_line = f"17 3,15 * * * root \"$HOME/.acme.sh/acme.sh\" --cron --home \"$HOME/.acme.sh\" >/var/log/daymark-acme.log 2>&1\n"
    elif c == "caddy":
        dry_cmd = "caddy validate --config /etc/caddy/Caddyfile"
        renew_cmd = "caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy"
        hook_script = "# Caddy 内置自动签发与续签 TLS 证书，无需单独 deploy hook。\n"
        cron_line = "# Caddy 内置自动续签调度，无需额外 cron。\n"
    elif c in ("1panel", "bt"):
        label = "1Panel" if c == "1panel" else "宝塔面板"
        dry_cmd = f"# 当前证书由 {label} 托管，请在面板「网站/SSL 证书」查看续签任务与日志"
        renew_cmd = dry_cmd
        hook_script = f"# 建议直接在 {label} 面板配置证书续签与自动部署，避免与面板冲突。\n"
        cron_line = f"# 建议在 {label} 面板管理续签计划任务。\n"
    else:
        qname = shlex.quote(name)
        dry_cmd = f"certbot renew --cert-name {qname} --dry-run"
        renew_cmd = f"certbot renew --cert-name {qname} --no-random-sleep-on-renew && {reload_cmd}"
        hook_script = (
            "#!/bin/sh\nset -e\n"
            f"# Daymark deploy hook for {name}\n"
            f"case \" $RENEWED_DOMAINS \" in\n  *\" {name} \"*)\n"
            f"    {reload_cmd}\n"
            + (f"    {cb_line.strip().replace(chr(10), chr(10) + '    ')}\n" if cb_line else "")
            + "    ;;\nesac\n"
        )
        cron_line = f"17 3,15 * * * root certbot renew --cert-name {qname} -q --no-random-sleep-on-renew\n"

    return {
        "client": c,
        "service": svc,
        "cert_name": name,
        "dry_run_cmd": dry_cmd,
        "renew_cmd": renew_cmd,
        "reload_cmd": reload_cmd,
        "hook_path": hook_path,
        "hook_script": hook_script,
        "cron_path": cron_path,
        "cron_line": cron_line,
    }


def _sudo_wrap(cmd: str) -> str:
    return f"if [ \"$(id -u)\" = \"0\" ]; then sh -c {shlex.quote(cmd)}; else sudo -n sh -c {shlex.quote(cmd)}; fi"


def _write_remote_file_with_backup(runner, path: str, content: str, chmod: str = "644") -> dict:
    ts = _dt.datetime.now().strftime("%Y%m%d%H%M%S")
    bak = f"{path}.daymark-bak-{ts}"
    b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
    inner = (
        f"set -e; mkdir -p $(dirname {shlex.quote(path)}); "
        f"if [ -f {shlex.quote(path)} ]; then cp -p {shlex.quote(path)} {shlex.quote(bak)}; echo BACKUP:{bak}; fi; "
        f"printf %s {shlex.quote(b64)} | base64 -d > {shlex.quote(path)}.tmp; "
        f"chmod {chmod} {shlex.quote(path)}.tmp; "
        f"mv -f {shlex.quote(path)}.tmp {shlex.quote(path)}; echo WROTE:{path}"
    )
    out, rc = runner(_sudo_wrap(inner), timeout=20)
    backup_used = ""
    for ln in out.splitlines():
        if ln.startswith("BACKUP:"):
            backup_used = ln.split(":", 1)[1].strip()
    return {"ok": rc == 0, "rc": rc, "output": out, "path": path, "backup_path": backup_used}


def apply_steps(runner, plan: dict, steps: list[str]) -> dict:
    """按用户勾选的步骤下发 deploy hook / cron / 执行 dry-run。"""
    results: list[dict] = []
    client = plan.get("client")
    if client in ("1panel", "bt"):
        return {"ok": False, "results": [{"step": "panel", "ok": False, "output": plan["renew_cmd"]}]}

    for step in steps:
        if step == "deploy_hook" and client == "certbot":
            r = _write_remote_file_with_backup(runner, plan["hook_path"], plan["hook_script"], chmod="755")
            results.append({"step": "deploy_hook", **r})
            if not r["ok"]:
                return {"ok": False, "results": results}
        elif step == "cron" and client in ("certbot", "acme.sh"):
            r = _write_remote_file_with_backup(runner, plan["cron_path"], plan["cron_line"], chmod="644")
            results.append({"step": "cron", **r})
            if not r["ok"]:
                return {"ok": False, "results": results}
        elif step == "dry_run":
            out, rc = runner(_sudo_wrap(plan["dry_run_cmd"]), timeout=90)
            results.append({"step": "dry_run", "ok": rc == 0, "rc": rc, "output": out[:4000]})
            if rc != 0:
                return {"ok": False, "results": results}
    return {"ok": True, "results": results}


def run_renew(runner, plan: dict, *, dry_run: bool = False, cert_path: str = "") -> dict:
    t0 = time.time()
    client = plan.get("client")
    if client in ("1panel", "bt"):
        return {"ok": False, "rc": -1, "dry_run": dry_run, "duration_ms": 0,
                "output": plan["renew_cmd"], "source_expire": 0}
    cmd = plan["dry_run_cmd"] if dry_run else plan["renew_cmd"]
    out, rc = runner(_sudo_wrap(cmd), timeout=120)
    # acme.sh 在证书未到期时会返回退出码 2 并打印 "Skipping. Next renewal time is: ..."
    # certbot 未到期时会打印 "Certificate not yet due for renewal" —— 均为正常跳过而非失败！
    low_out = out.lower()
    skipped = False
    skip_reason = ""
    if not dry_run:
        if client == "acme.sh" and rc == 2 and ("skipping" in low_out or "next renewal time" in low_out):
            skipped = True
            m_next = re.search(r"Next renewal time is:\s*([^\r\n]+)", out, re.I)
            skip_reason = (f"证书尚未到期，已安全跳过（下次续签：{m_next.group(1).strip()}）"
                           if m_next else "证书尚未到期，acme.sh 已安全跳过")
        elif client == "certbot" and rc == 0 and "not yet due for renewal" in low_out:
            skipped = True
            skip_reason = "证书尚未到期，certbot 已安全跳过"
    source_expire = 0
    if not dry_run and not skipped and cert_path:
        try:
            safe_p = validate_cert_path(cert_path)
            if safe_p:
                exp_out, _ = runner(f"openssl x509 -enddate -noout -in {shlex.quote(safe_p)} 2>/dev/null || true", timeout=10)
                source_expire = parse_openssl_enddate(exp_out)
        except ValueError:
            source_expire = 0
    ok = (rc == 0) or skipped
    return {
        "ok": ok,
        "skipped": skipped,
        "skip_reason": skip_reason,
        "rc": rc,
        "dry_run": dry_run,
        "duration_ms": int((time.time() - t0) * 1000),
        "command": cmd,
        "output": out[:6000],
        "source_expire": source_expire,
    }


def sync_status(runner, cert_path: str, client: str = "certbot") -> dict:
    """被动回传：只读拉取源站证书到期日与最近续签日志。"""
    source_expire = 0
    if cert_path:
        safe_p = validate_cert_path(cert_path)
        if safe_p:
            exp_out, _ = runner(f"openssl x509 -enddate -noout -in {shlex.quote(safe_p)} 2>/dev/null || true", timeout=10)
            source_expire = parse_openssl_enddate(exp_out)
    log_cmd = (
        "tail -n 20 /var/log/letsencrypt/letsencrypt.log 2>/dev/null || true"
        if client == "certbot"
        else "tail -n 20 /var/log/daymark-acme.log 2>/dev/null || true"
    )
    log_out, _ = runner(_sudo_wrap(log_cmd), timeout=12)
    return {"source_expire": source_expire, "log_tail": log_out[:2000]}
