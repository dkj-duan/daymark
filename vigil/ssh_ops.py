"""SSH 运维增强：批量多机只读巡检 + Docker 容器 / Systemd 服务可视化管理。

安全约定：
1. 批量多机巡检严格只允许只读命令：内置预设全部为只读采集，自定义命令必须
   通过 ssh_ai_agent.classify_command 判定为 risk == "readonly"，否则直接拒绝；
2. 批量巡检优先复用已活跃的 SSH 会话；未连接的勾选主机按需建立短连并走 TOFU
   指纹校验，采集完立即关闭，不污染交互终端标签栏；
3. Docker / Systemd 名称按严格白名单正则校验 + shlex.quote 转义，杜绝命令注入；
4. 所有容器/服务写操作（重启/启动/停止/重载）均过 scan_dangerous_command 与
   classify_command，后端强制要求 confirm=True（高危如停 sshd 另需 allow_danger=True）；
5. 巡检输出与容器/服务日志均经去 ANSI 与 redact_secrets 脱敏后再返回前端。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import logging
import re
import shlex
import time
from typing import Any

from . import ssh_ai_agent
from . import ssh_tools
from .ssh_tools import SshError

log = logging.getLogger("vigil.ssh_ops")

MAX_INSPECT_HOSTS = 30
MAX_INSPECT_WORKERS = 8
MAX_INSPECT_OUTPUT_CHARS = 16_000
MAX_LOG_OUTPUT_CHARS = 48_000
DEFAULT_INSPECT_TIMEOUT = 12
MAX_INSPECT_TIMEOUT = 30
SERVICES_CACHE_TTL = 20.0
MAX_SYSTEMD_UNITS = 80

# 严格标识正则：只允许合法容器名/ID 与 Systemd unit 名，彻底杜绝 shell 注入
_RE_DOCKER_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_RE_SYSTEMD_UNIT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9@._:-]{0,127}$")

_DOCKER_ACTIONS = frozenset({"restart", "start", "stop"})
_SYSTEMD_ACTIONS = frozenset({"restart", "start", "stop", "reload"})

# Systemd 列表优先展示的运维关键服务前缀（异常/failed 服务始终排在最前面）
_KEY_SERVICE_PREFIXES = (
    "nginx", "openresty", "caddy", "haproxy", "traefik", "apache2", "httpd",
    "docker", "containerd", "podman",
    "mysql", "mysqld", "mariadb", "postgresql", "postgres", "redis", "mongod",
    "php", "supervisor", "supervisord", "pm2",
    "ssh", "sshd", "cron", "crond",
    "firewalld", "ufw", "fail2ban", "nftables",
    "frps", "frpc", "tailscaled", "wireguard", "xray", "sing-box",
    "prometheus", "grafana", "node_exporter", "alertmanager",
    "elasticsearch", "kibana", "kafka", "zookeeper", "rabbitmq", "minio",
)

# ---------- 综合体检单次只读采集脚本（分段标记，缺失工具自动降级不报错） ----------
_HEALTH_PROBE_CMD = (
    "echo '__DM_HOST__'; hostname 2>/dev/null; "
    "echo '__DM_LOAD__'; cut -d' ' -f1-3 /proc/loadavg 2>/dev/null; "
    "echo '__DM_CORES__'; nproc 2>/dev/null || grep -c ^processor /proc/cpuinfo 2>/dev/null; "
    "echo '__DM_MEM__'; free -m 2>/dev/null | awk 'NR==2{print $3, $2}'; "
    "echo '__DM_DISK__'; df -hP -x tmpfs -x devtmpfs -x squashfs -x overlay 2>/dev/null | awk 'NR>1{print $5, $6, $3\"/\"$2}'; "
    "echo '__DM_UPTIME__'; uptime -p 2>/dev/null | sed 's/^up //' || uptime 2>/dev/null; "
    "echo '__DM_NGINX__'; "
    "if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files nginx.service 2>/dev/null | grep -q nginx; then "
    "  systemctl is-active nginx 2>/dev/null || true; "
    "elif command -v nginx >/dev/null 2>&1; then "
    "  pgrep -x nginx >/dev/null 2>&1 && echo active || echo inactive; "
    "else echo none; fi; "
    "echo '__DM_DOCKER__'; "
    "if command -v docker >/dev/null 2>&1; then "
    "  docker ps -a --format '{{.State}}' 2>&1; "
    "else echo __NO_DOCKER__; fi; "
    "echo '__DM_FAILED__'; "
    "if command -v systemctl >/dev/null 2>&1; then "
    "  systemctl --failed --no-pager --no-legend --plain 2>/dev/null | awk '{print $1}'; "
    "fi"
)

INSPECT_PRESETS: tuple[dict[str, Any], ...] = (
    {
        "id": "health",
        "label": "综合体检",
        "desc": "一次采集负载 / 内存 / 磁盘 / Nginx / Docker / 失败服务，自动汇总状态表",
        "structured": True,
        "command": _HEALTH_PROBE_CMD,
    },
    {
        "id": "disk",
        "label": "磁盘与 Inode",
        "desc": "检查各挂载点容量与 Inode 使用率",
        "structured": False,
        "command": "df -hP -x tmpfs -x devtmpfs -x squashfs 2>/dev/null; echo '--- Inode ---'; df -iP -x tmpfs -x devtmpfs -x squashfs 2>/dev/null",
    },
    {
        "id": "memory",
        "label": "内存与高占进程",
        "desc": "查看内存/Swap 及内存占用 Top 6 进程",
        "structured": False,
        "command": "free -h; echo '--- Top Mem ---'; ps aux --sort=-%mem 2>/dev/null | head -n 7",
    },
    {
        "id": "nginx",
        "label": "Nginx 状态与配置",
        "desc": "检查 Nginx 运行状态、配置语法（nginx -t）及 80/443 监听",
        "structured": False,
        "command": "systemctl is-active nginx 2>/dev/null || true; nginx -t 2>&1 || true; ss -lntp 2>/dev/null | grep -E ':(80|443)\\b' || true",
    },
    {
        "id": "docker",
        "label": "Docker 容器概览",
        "desc": "列出各机器全部 Docker 容器状态与端口映射",
        "structured": False,
        "command": "docker ps -a --format 'table {{.Names}}\\t{{.State}}\\t{{.Status}}\\t{{.Ports}}' 2>&1",
    },
    {
        "id": "ports",
        "label": "监听端口",
        "desc": "查看本机 TCP 监听端口与对应进程",
        "structured": False,
        "command": "ss -lntp 2>/dev/null | head -n 40 || netstat -lntp 2>/dev/null | head -n 40",
    },
    {
        "id": "failed",
        "label": "异常服务与错误日志",
        "desc": "列出 systemd 失败服务及最近 8 条系统错误日志",
        "structured": False,
        "command": "systemctl --failed --no-pager --no-legend 2>/dev/null || true; echo '--- Recent Errors ---'; journalctl -p err -n 8 --no-pager 2>/dev/null || dmesg 2>/dev/null | tail -n 8",
    },
)

_PRESET_BY_ID: dict[str, dict[str, Any]] = {p["id"]: p for p in INSPECT_PRESETS}


def list_inspect_presets() -> list[dict[str, Any]]:
    """返回前端展示的内置巡检预设（health 的内部标记脚本用简洁说明代替）。"""
    out = []
    for p in INSPECT_PRESETS:
        out.append({
            "id": p["id"],
            "label": p["label"],
            "desc": p["desc"],
            "structured": bool(p["structured"]),
            "command_preview": "" if p["structured"] else p["command"],
        })
    return out


def validate_readonly_command(command: str) -> str:
    """严格校验批量巡检自定义命令：仅允许只读命令，否则抛 SshError(400)。"""
    cmd = str(command or "").strip()
    if not cmd:
        raise SshError(400, "请输入要批量执行的只读巡检命令")
    if len(cmd) > 2000:
        raise SshError(400, "命令过长（最多 2000 字符）")
    verdict = ssh_ai_agent.classify_command(cmd)
    if verdict.get("risk") != "readonly":
        reasons = "；".join(verdict.get("reasons") or ["非只读命令"])
        raise SshError(400, f"批量巡检仅允许只读命令，已拦截：{reasons}")
    return cmd


def _exec_client(client, command: str, timeout: float = DEFAULT_INSPECT_TIMEOUT,
                 max_chars: int = MAX_INSPECT_OUTPUT_CHARS,
                 *, redact: bool = True, cancel_event=None) -> dict[str, Any]:
    """在 paramiko SSHClient 上执行单条非交互命令，带硬超时、退出码与截断保护。"""
    t0 = time.perf_counter()
    chan = None
    try:
        stdin, stdout, stderr = client.exec_command(command, timeout=timeout)
        try:
            stdin.close()
        except Exception as exc:
            log.debug("关闭 exec stdin 忽略：%s", exc)
        chan = stdout.channel
        deadline = time.monotonic() + max(1.0, float(timeout))
        out_chunks: list[bytes] = []
        err_chunks: list[bytes] = []
        byte_limit = max_chars * 4
        total_bytes = 0
        timed_out = False
        while total_bytes < byte_limit and not (cancel_event and cancel_event.is_set()):
            got = False
            for ready, recv, chunks in ((chan.recv_ready, chan.recv, out_chunks),
                                        (chan.recv_stderr_ready, chan.recv_stderr, err_chunks)):
                remaining = byte_limit - total_bytes
                if remaining <= 0 or not ready():
                    continue
                chunk = recv(min(8192, remaining))
                chunks.append(chunk)
                total_bytes += len(chunk)
                got |= bool(chunk)
            if chan.exit_status_ready() and not chan.recv_ready() and not chan.recv_stderr_ready():
                break
            if time.monotonic() >= deadline:
                timed_out = True
                break
            if not got:
                time.sleep(0.05)
        exit_code = chan.recv_exit_status() if chan.exit_status_ready() else None
        raw_out = b"".join(out_chunks).decode("utf-8", "replace")
        raw_err = b"".join(err_chunks).decode("utf-8", "replace")
        combined = raw_out
        if raw_err.strip():
            combined = (combined.rstrip() + ("\n" if combined.strip() else "")
                        + raw_err.strip())
        cleaned = ssh_ai_agent.strip_ansi(combined)
        if redact:
            cleaned = ssh_ai_agent.redact_secrets(cleaned)
        cleaned = cleaned.strip()
        truncated = total_bytes >= byte_limit
        if len(cleaned) > max_chars:
            cleaned = cleaned[:max_chars] + f"\n…（输出过长，已截断至 {max_chars} 字符）"
            truncated = True
        return {
            "output": cleaned,
            "stdout": ssh_ai_agent.strip_ansi(raw_out),
            "stderr": ssh_ai_agent.strip_ansi(raw_err),
            "exit_code": exit_code,
            "timed_out": timed_out,
            "truncated": truncated,
            "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        }
    finally:
        if chan is not None:
            try:
                chan.close()
            except Exception as exc:
                log.debug("关闭 exec channel 忽略：%s", exc)


def _split_sections(text: str) -> dict[str, list[str]]:
    """按 __DM_XXX__ 标记行拆分探测输出。"""
    sections: dict[str, list[str]] = {}
    cur = ""
    for line in str(text or "").splitlines():
        s = line.strip()
        if s.startswith("__DM_") and s.endswith("__"):
            cur = s
            sections.setdefault(cur, [])
            continue
        if cur:
            sections[cur].append(line)
    return sections


def parse_health_output(stdout: str) -> dict[str, Any]:
    """解析综合体检脚本输出，生成结构化指标与健康级别（ok / warn / crit）。"""
    sec = _split_sections(stdout)
    first = lambda k: next((x.strip() for x in sec.get(k, []) if x.strip()), "")

    hostname = first("__DM_HOST__")
    load_raw = first("__DM_LOAD__")
    load_parts = load_raw.split()
    load1 = None
    if load_parts:
        try:
            load1 = float(load_parts[0])
        except ValueError:
            load1 = None

    cores = 0
    try:
        cores = max(0, int(first("__DM_CORES__") or 0))
    except ValueError:
        cores = 0

    mem_used = mem_total = mem_pct = None
    mem_parts = first("__DM_MEM__").split()
    if len(mem_parts) >= 2:
        try:
            mem_used = int(float(mem_parts[0]))
            mem_total = int(float(mem_parts[1]))
            if mem_total > 0:
                mem_pct = round(mem_used * 100.0 / mem_total, 1)
        except ValueError:
            mem_used = mem_total = mem_pct = None

    disks: list[dict[str, Any]] = []
    root_disk = None
    max_disk = None
    for ln in sec.get("__DM_DISK__", []):
        parts = ln.strip().split()
        if len(parts) < 2:
            continue
        pct_str = parts[0].rstrip("%")
        mount = parts[1]
        usage = parts[2] if len(parts) >= 3 else ""
        try:
            pct = int(float(pct_str))
        except ValueError:
            continue
        entry = {"mount": mount, "pct": pct, "usage": usage}
        disks.append(entry)
        if mount == "/":
            root_disk = entry
        if max_disk is None or pct > max_disk["pct"]:
            max_disk = entry

    uptime = first("__DM_UPTIME__")

    nginx_raw = first("__DM_NGINX__").lower()
    if nginx_raw in ("active", "running"):
        nginx = "active"
    elif nginx_raw in ("failed",):
        nginx = "failed"
    elif nginx_raw in ("inactive", "dead", "deactivating", "reloading", "activating"):
        nginx = nginx_raw
    else:
        nginx = "none"

    docker_lines = [x.strip() for x in sec.get("__DM_DOCKER__", []) if x.strip()]
    docker_info: dict[str, Any] = {"installed": False, "running": 0, "total": 0, "error": ""}
    if docker_lines and docker_lines[0] != "__NO_DOCKER__":
        joined_low = " ".join(docker_lines).lower()
        if ("permission denied" in joined_low or "cannot connect" in joined_low
                or "is the docker daemon running" in joined_low):
            docker_info["installed"] = True
            docker_info["error"] = docker_lines[0][:120]
        else:
            docker_info["installed"] = True
            states = [ln.lower() for ln in docker_lines if ln]
            docker_info["total"] = len(states)
            docker_info["running"] = sum(1 for st in states if st == "running")

    failed_units = [x.strip() for x in sec.get("__DM_FAILED__", []) if x.strip()]

    # 综合告警分级与原因
    alerts: list[str] = []
    level = "ok"

    def _bump(lv: str, msg: str):
        nonlocal level
        alerts.append(msg)
        if lv == "crit" or (lv == "warn" and level == "ok"):
            level = lv

    if max_disk is not None:
        if max_disk["pct"] >= 90:
            _bump("crit", f"磁盘 {max_disk['mount']} 达 {max_disk['pct']}%")
        elif max_disk["pct"] >= 80:
            _bump("warn", f"磁盘 {max_disk['mount']} 达 {max_disk['pct']}%")
    if mem_pct is not None:
        if mem_pct >= 92:
            _bump("crit", f"内存占用 {mem_pct}%")
        elif mem_pct >= 80:
            _bump("warn", f"内存占用 {mem_pct}%")
    if load1 is not None and cores > 0:
        ratio = load1 / cores
        if ratio >= 1.5:
            _bump("crit", f"负载偏高 {load1:.2f}/{cores}核")
        elif ratio >= 1.0:
            _bump("warn", f"负载较高 {load1:.2f}/{cores}核")
    if nginx == "failed":
        _bump("crit", "Nginx 服务异常")
    if failed_units:
        _bump("crit", f"{len(failed_units)} 个系统服务失败")
    if docker_info["installed"] and not docker_info["error"]:
        stopped = docker_info["total"] - docker_info["running"]
        if stopped > 0 and docker_info["total"] > 0:
            _bump("warn", f"Docker {stopped}/{docker_info['total']} 容器未运行")

    return {
        "hostname": hostname,
        "load": load_raw,
        "load1": load1,
        "cores": cores,
        "mem_used_mb": mem_used,
        "mem_total_mb": mem_total,
        "mem_pct": mem_pct,
        "root_disk": root_disk,
        "max_disk": max_disk,
        "disks": disks[:8],
        "uptime": uptime,
        "nginx": nginx,
        "docker": docker_info,
        "failed_units": failed_units[:12],
        "failed_count": len(failed_units),
        "level": level,
        "alerts": alerts,
    }


def _find_active_session(manager, host_id: int):
    """查找同一主机已活跃的 SSH 会话，避免批量巡检重复握手。"""
    target_key = f"h{int(host_id)}"
    with manager.lock:
        sessions = list(manager.sessions.values())
    for s in sessions:
        if s.closed or getattr(s, "host_key", "") != target_key:
            continue
        client = getattr(s, "client", None)
        if client is None:
            continue
        try:
            tr = client.get_transport()
            if tr is not None and tr.is_active():
                return s
        except Exception as exc:
            log.debug("检测活跃会话 transport 失败（%s）：%s", s.id[:6], exc)
    return None


def _inspect_one_host(storage, manager, profile: dict[str, Any], *,
                      exec_cmd: str, structured: bool,
                      timeout: float) -> dict[str, Any]:
    hid = int(profile["id"])
    base = {
        "host_id": hid,
        "name": profile.get("name") or f"{profile.get('username')}@{profile.get('host')}",
        "host": profile.get("host") or "",
        "port": int(profile.get("port") or 22),
        "username": profile.get("username") or "root",
        "group_name": profile.get("group_name") or "",
        "reused_session": False,
        "ok": False,
        "level": "error",
        "error": "",
        "exit_code": None,
        "timed_out": False,
        "elapsed_ms": 0,
        "summary": "",
        "output": "",
        "metrics": None,
    }
    t0 = time.perf_counter()
    temp_client = None
    try:
        sess = _find_active_session(manager, hid)
        if sess is not None:
            client = sess.client
            base["reused_session"] = True
        else:
            from .ssh_config import resolve_jump_chain
            try:
                jump_chain = resolve_jump_chain(storage, profile)
            except ValueError as exc:
                raise SshError(400, str(exc)) from exc
            temp_client = manager._dial_client(
                host=profile["host"],
                port=int(profile["port"]),
                username=profile["username"],
                auth_type=profile["auth_type"],
                password=profile.get("password") or "",
                key_path=profile.get("key_path") or "",
                key_passphrase=profile.get("key_passphrase") or "",
                timeout=min(10.0, float(timeout)),
                jump_chain=jump_chain or None,
                # 首连之后的巡检同样在认证前比对指纹（下面那段事后比对只兜首连）
                stored_host_key=profile.get("host_key") or "",
            )
            tr = temp_client.get_transport()
            if tr is not None:
                fp = ssh_tools.fingerprint_of_key(tr.get_remote_server_key())
                stored = profile.get("host_key") or ""
                if stored and stored != fp:
                    raise SshError(400, f"主机密钥指纹变更（已记录 {stored[:18]}…）")
                if not stored:
                    try:
                        storage.update_ssh_host(hid, {"host_key": fp})
                    except Exception as exc:
                        log.warning("回写巡检主机指纹失败（host_id=%s）：%s", hid, exc)
            client = temp_client

        res = _exec_client(client, exec_cmd, timeout=timeout,
                           max_chars=MAX_INSPECT_OUTPUT_CHARS, redact=not structured)
        base["exit_code"] = res["exit_code"]
        base["timed_out"] = res["timed_out"]
        base["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)

        if res["timed_out"]:
            base["error"] = f"执行超时（>{int(timeout)}s）"
            base["output"] = ssh_ai_agent.redact_secrets(res["output"])
            return base

        if structured:
            metrics = parse_health_output(res["stdout"])
            base["metrics"] = metrics
            base["ok"] = True
            base["level"] = metrics["level"]
            base["summary"] = " · ".join(metrics["alerts"]) if metrics["alerts"] else "全部正常"
            base["output"] = ssh_ai_agent.redact_secrets(res["output"])
        else:
            base["ok"] = (res["exit_code"] in (0, None))
            base["level"] = "ok" if base["ok"] else "warn"
            base["output"] = res["output"]
            first_line = next((ln.strip() for ln in res["output"].splitlines() if ln.strip()), "")
            base["summary"] = first_line[:160] if first_line else ("（无输出）" if base["ok"] else f"退出码 {res['exit_code']}")
        return base
    except SshError as exc:
        base["error"] = exc.message
        base["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
        return base
    except Exception as exc:  # noqa: BLE001 - 单台失败不影响其余主机
        log.warning("批量巡检主机 %s(%s) 失败：%s", base["name"], base["host"], exc)
        base["error"] = str(exc) or type(exc).__name__
        base["elapsed_ms"] = int((time.perf_counter() - t0) * 1000)
        return base
    finally:
        if temp_client is not None:
            try:
                temp_client.close()
            except Exception as exc:
                log.debug("关闭批量巡检临时连接失败：%s", exc)


def run_batch_inspect(storage, manager, host_ids: list[Any], *,
                      preset: str = "health", command: str = "",
                      timeout: int = DEFAULT_INSPECT_TIMEOUT) -> dict[str, Any]:
    """并发在多台主机执行只读巡检，汇总成表。"""
    if not ssh_tools.paramiko_available():
        raise SshError(400, "批量巡检需要 paramiko 组件，请先安装")
    # 去重并保持选择顺序
    ids: list[int] = []
    seen: set[int] = set()
    for raw in host_ids or []:
        try:
            hid = int(raw)
        except (TypeError, ValueError) as exc:
            raise SshError(400, f"无效的 host_id：{raw}") from exc
        if hid > 0 and hid not in seen:
            seen.add(hid)
            ids.append(hid)
    if not ids:
        raise SshError(400, "请至少选择一台主机")
    if len(ids) > MAX_INSPECT_HOSTS:
        raise SshError(400, f"单次最多巡检 {MAX_INSPECT_HOSTS} 台主机")

    custom_cmd = str(command or "").strip()
    if custom_cmd:
        exec_cmd = validate_readonly_command(custom_cmd)
        mode = "custom"
        preset_id = ""
        preset_label = "自定义只读命令"
        structured = False
    else:
        p = _PRESET_BY_ID.get(str(preset or "health").strip().lower())
        if not p:
            raise SshError(400, f"未知的巡检预设：{preset}")
        exec_cmd = p["command"]
        mode = "preset"
        preset_id = p["id"]
        preset_label = p["label"]
        structured = bool(p["structured"])

    try:
        t_sec = max(3, min(MAX_INSPECT_TIMEOUT, int(timeout or DEFAULT_INSPECT_TIMEOUT)))
    except (TypeError, ValueError):
        t_sec = DEFAULT_INSPECT_TIMEOUT

    profiles: list[dict[str, Any]] = []
    for hid in ids:
        prof = storage.get_ssh_host(hid)
        if prof:
            profiles.append(prof)
    if not profiles:
        raise SshError(404, "所选主机不存在")

    t0 = time.perf_counter()
    results_by_id: dict[int, dict[str, Any]] = {}
    workers = max(1, min(MAX_INSPECT_WORKERS, len(profiles)))
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="ssh-inspect") as pool:
        futs = {
            pool.submit(
                _inspect_one_host, storage, manager, prof,
                exec_cmd=exec_cmd, structured=structured, timeout=t_sec,
            ): int(prof["id"])
            for prof in profiles
        }
        for fut in as_completed(futs):
            hid = futs[fut]
            try:
                results_by_id[hid] = fut.result()
            except Exception as exc:  # noqa: BLE001
                log.exception("批量巡检线程异常（host_id=%s）", hid)
                results_by_id[hid] = {
                    "host_id": hid, "name": f"#{hid}", "host": "", "port": 22,
                    "username": "", "group_name": "", "reused_session": False,
                    "ok": False, "level": "error", "error": str(exc),
                    "exit_code": None, "timed_out": False, "elapsed_ms": 0,
                    "summary": "", "output": "", "metrics": None,
                }

    ordered = [results_by_id[int(p["id"])] for p in profiles if int(p["id"]) in results_by_id]
    ok_count = sum(1 for r in ordered if r["level"] == "ok")
    warn_count = sum(1 for r in ordered if r["level"] == "warn")
    crit_count = sum(1 for r in ordered if r["level"] == "crit")
    err_count = sum(1 for r in ordered if r["level"] == "error")
    return {
        "mode": mode,
        "preset": preset_id,
        "preset_label": preset_label,
        "structured": structured,
        "command": custom_cmd if mode == "custom" else ("" if structured else exec_cmd),
        "total": len(ordered),
        "ok_count": ok_count,
        "warn_count": warn_count,
        "crit_count": crit_count,
        "err_count": err_count,
        "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        "checked_at": int(time.time() * 1000),
        "results": ordered,
    }


def evaluate_inspect_alerts(report: dict, cfg: dict | None = None) -> list[dict[str, Any]]:
    """按用户配置的阈值从巡检报告中筛选出需要告警的主机与原因列表。"""
    from .settings_contract import ssh_inspect_view

    c = ssh_inspect_view(cfg)
    disk_thr = int(c.get("disk_warn_pct", 85))
    mem_thr = int(c.get("mem_warn_pct", 90))
    chk_docker = bool(c.get("alert_docker_exited", True))
    chk_svc = bool(c.get("alert_failed_svc", True))
    chk_unreach = bool(c.get("alert_unreachable", True))

    alerts: list[dict[str, Any]] = []
    for r in (report or {}).get("results") or []:
        reasons: list[str] = []
        level = "warn"
        if not r.get("ok"):
            if chk_unreach:
                reasons.append(f"巡检失败（{r.get('error') or '无法连接'}）")
                level = "crit"
        else:
            m = r.get("metrics")
            if isinstance(m, dict):
                max_disk = m.get("max_disk")
                if isinstance(max_disk, dict) and int(max_disk.get("pct") or 0) >= disk_thr:
                    dpct = int(max_disk["pct"])
                    reasons.append(f"磁盘 {max_disk.get('mount') or '/'} 占用 {dpct}%（≥{disk_thr}%）")
                    if dpct >= 92:
                        level = "crit"
                mpct = m.get("mem_pct")
                if mpct is not None and float(mpct) >= mem_thr:
                    reasons.append(f"内存占用 {mpct}%（≥{mem_thr}%）")
                    if float(mpct) >= 95:
                        level = "crit"
                dk = m.get("docker")
                if chk_docker and isinstance(dk, dict) and dk.get("installed") and not dk.get("error"):
                    total_c = int(dk.get("total") or 0)
                    run_c = int(dk.get("running") or 0)
                    if total_c > run_c:
                        reasons.append(f"Docker 有 {total_c - run_c} 个容器未运行（{run_c}/{total_c}）")
                if chk_svc and int(m.get("failed_count") or 0) > 0:
                    reasons.append(f"存在 {int(m['failed_count'])} 个失败 Systemd 服务")
                if chk_svc and m.get("nginx") == "failed":
                    reasons.append("Nginx 服务异常")
            elif r.get("level") in ("warn", "crit", "error"):
                reasons.append(r.get("summary") or "巡检结果异常")
        if reasons:
            alerts.append({
                "host_id": r.get("host_id"),
                "name": r.get("name") or r.get("host") or "",
                "host": r.get("host") or "",
                "level": level,
                "reasons": reasons,
            })
    return alerts


def run_scheduled_inspect(
    storage,
    manager=None,
    cfg: dict | None = None,
    *,
    source: str = "scheduled",
    notifier=None,
    fire_event=None,
) -> dict[str, Any]:
    """执行一次策略化巡检（定时或立即试跑）：落库历史、按阈值发告警与自动化事件。"""
    from .settings_contract import ssh_inspect_view

    c = ssh_inspect_view(cfg if cfg is not None else storage.get_setting("ssh_inspect", {}))
    all_hosts = storage.list_ssh_hosts()
    all_ids = [int(h["id"]) for h in all_hosts]
    target_ids = [hid for hid in c["host_ids"] if hid in all_ids] if c["host_ids"] else all_ids
    if not target_ids:
        return {"ok": True, "skipped": True, "reason": "没有可巡检的 SSH 主机", "alerts": []}

    # 定时巡检没有常驻会话管理器可传：自建一个，用完把里面的连接收干净
    own_mgr = manager is None
    mgr = ssh_tools.SshSessionManager() if own_mgr else manager
    try:
        report = run_batch_inspect(
            storage, mgr, target_ids,
            preset=c["preset"] or "health",
            timeout=DEFAULT_INSPECT_TIMEOUT,
        )
    finally:
        if own_mgr:
            try:
                mgr.close_all()
            except Exception as exc:  # noqa: BLE001 - 收尾失败不该盖掉巡检结果
                log.debug("关闭巡检临时会话忽略：%s", exc)
    alerts = evaluate_inspect_alerts(report, c)
    if alerts:
        summary = "；".join(f"{a['name']}：{'，'.join(a['reasons'])}" for a in alerts[:4])
        if len(alerts) > 4:
            summary += f" 等 {len(alerts)} 台异常"
    else:
        summary = f"全部 {report['total']} 台主机正常"

    run_id = storage.add_ssh_inspect_run(source, report, summary=summary)

    if alerts:
        inbox_title = f"SSH 自动巡检发现 {len(alerts)} 台主机异常"[:120]
        inbox_lines = [f"巡检模式：{report.get('preset_label') or c['preset']} · 共 {report['total']} 台"]
        for a in alerts[:10]:
            inbox_lines.append(f"- {a['name']} ({a['host']})：{'；'.join(a['reasons'])}")
        try:
            storage.add_inbox_item("ssh", inbox_title, "\n".join(inbox_lines), "#/ssh", [])
        except Exception as exc:
            log.warning("写入 SSH 巡检告警收件箱失败：%s", exc)
        if notifier is not None:
            try:
                notifier.send_state({"name": inbox_title, "id": None}, "down", summary[:200])
            except Exception as exc:
                log.warning("发送 SSH 巡检告警通知失败：%s", exc)
        if fire_event is not None:
            try:
                fire_event("ssh.inspect.alert", {
                    "run_id": run_id,
                    "source": source,
                    "total": report["total"],
                    "alert_count": len(alerts),
                    "summary": summary,
                    "alerts": alerts[:10],
                })
            except Exception as exc:
                log.warning("触发 ssh.inspect.alert 事件失败：%s", exc)
    elif c.get("notify_ok") and notifier is not None:
        try:
            notifier.send_state({"name": "SSH 定时巡检通过", "id": None}, "remind", summary)
        except Exception as exc:
            log.warning("发送 SSH 巡检通过通知失败：%s", exc)

    return {
        "ok": True,
        "run_id": run_id,
        "summary": summary,
        "alerts": alerts,
        "report": report,
    }


# ==================== Docker 容器 / Systemd 服务可视化面板 ====================

_SERVICES_PROBE_CMD = (
    "echo '__DM_DOCKER_BIN__'; "
    "if command -v docker >/dev/null 2>&1; then echo YES; else echo NO; fi; "
    "echo '__DM_DOCKER_PS__'; "
    "if command -v docker >/dev/null 2>&1; then "
    "  docker ps -a --format '{{.ID}}\\t{{.Names}}\\t{{.Image}}\\t{{.State}}\\t{{.Status}}\\t{{.Ports}}' 2>&1; "
    "fi; "
    "echo '__DM_SYS_BIN__'; "
    "if command -v systemctl >/dev/null 2>&1; then echo YES; else echo NO; fi; "
    "echo '__DM_SYS_UNITS__'; "
    "if command -v systemctl >/dev/null 2>&1; then "
    "  systemctl list-units --type=service --all --no-pager --no-legend --plain 2>&1; "
    "fi"
)


def _is_key_service(short_name: str) -> bool:
    low = short_name.lower()
    return any(low == p or low.startswith(p + "-") or low.startswith(p + "@") or low.startswith(p)
               for p in _KEY_SERVICE_PREFIXES)


def parse_services_output(stdout: str) -> dict[str, Any]:
    """解析单次采集的 Docker 容器与 Systemd 服务清单。"""
    sec = _split_sections(stdout)
    first = lambda k: next((x.strip() for x in sec.get(k, []) if x.strip()), "")

    # --- Docker ---
    docker_avail = first("__DM_DOCKER_BIN__") == "YES"
    docker_items: list[dict[str, Any]] = []
    docker_error = ""
    if docker_avail:
        lines = [ln for ln in sec.get("__DM_DOCKER_PS__", []) if ln.strip()]
        if lines and "\t" not in lines[0]:
            low = " ".join(lines).lower()
            if ("permission denied" in low or "cannot connect" in low
                    or "daemon" in low or "error" in low):
                docker_error = ("当前用户无权限访问 Docker（请加入 docker 组或使用 root）"
                                if "permission denied" in low
                                else lines[0].strip()[:180])
        if not docker_error:
            for ln in lines:
                cols = ln.split("\t")
                if len(cols) < 4:
                    continue
                cid = cols[0].strip()
                name = cols[1].strip()
                image = cols[2].strip()
                state = cols[3].strip().lower()
                status = cols[4].strip() if len(cols) > 4 else state
                ports = cols[5].strip() if len(cols) > 5 else ""
                if not name:
                    continue
                docker_items.append({
                    "id": cid[:12],
                    "name": name,
                    "image": image,
                    "state": state,
                    "status": status,
                    "ports": ports,
                })
            # 排序：restarting/unhealthy/exited 等需关注状态与 running 分明排列
            state_order = {"restarting": 0, "dead": 1, "paused": 2, "running": 3, "exited": 4, "created": 5}
            docker_items.sort(key=lambda x: (state_order.get(x["state"], 9), x["name"].lower()))

    docker_running = sum(1 for x in docker_items if x["state"] == "running")

    # --- Systemd ---
    sys_avail = first("__DM_SYS_BIN__") == "YES"
    sys_items: list[dict[str, Any]] = []
    sys_error = ""
    sys_active = 0
    sys_failed = 0
    if sys_avail:
        lines = [ln for ln in sec.get("__DM_SYS_UNITS__", []) if ln.strip()]
        if lines and not any(".service" in ln for ln in lines[:5]):
            low = " ".join(lines).lower()
            if "system has not been booted with systemd" in low or "failed to connect to bus" in low:
                sys_avail = False
                sys_error = "当前环境未运行 Systemd（常见于容器/WSL）"
        if sys_avail:
            parsed: list[dict[str, Any]] = []
            for ln in lines:
                # 格式：UNIT LOAD ACTIVE SUB DESCRIPTION...
                parts = ln.strip().split(None, 4)
                if len(parts) < 4 or not parts[0].endswith(".service"):
                    continue
                unit, load_st, active_st, sub_st = parts[0], parts[1], parts[2], parts[3]
                desc = parts[4].strip() if len(parts) > 4 else ""
                short = unit[:-8]  # 去掉 .service
                if active_st == "active":
                    sys_active += 1
                if active_st == "failed" or sub_st == "failed":
                    sys_failed += 1
                is_key = _is_key_service(short)
                # 只收 failed / 常见关键服务 / 正在运行的常驻服务，过滤掉大量一次性 exited 系统单元
                if active_st == "failed" or sub_st == "failed" or is_key or (active_st == "active" and sub_st == "running"):
                    prio = (0 if (active_st == "failed" or sub_st == "failed")
                            else 1 if (is_key and active_st == "active")
                            else 2 if is_key
                            else 3)
                    parsed.append({
                        "name": unit,
                        "short": short,
                        "load": load_st,
                        "active": active_st,
                        "sub": sub_st,
                        "desc": desc[:140],
                        "key": is_key,
                        "_prio": prio,
                    })
            parsed.sort(key=lambda x: (x["_prio"], x["short"].lower()))
            for it in parsed[:MAX_SYSTEMD_UNITS]:
                it.pop("_prio", None)
                sys_items.append(it)

    return {
        "docker": {
            "available": docker_avail,
            "error": docker_error,
            "running": docker_running,
            "total": len(docker_items),
            "items": docker_items,
        },
        "systemd": {
            "available": sys_avail,
            "error": sys_error,
            "active": sys_active,
            "failed": sys_failed,
            "total": len(sys_items),
            "items": sys_items,
        },
        "fetched_at": int(time.time() * 1000),
    }


def _exec_session(session, command: str, timeout: float = DEFAULT_INSPECT_TIMEOUT,
                  max_chars: int = MAX_INSPECT_OUTPUT_CHARS,
                  *, redact: bool = True) -> dict[str, Any]:
    """带堡垒机 L2/L3 `caps["exec"]` 检测与自动降级缓存的会话命令执行器。"""
    caps = getattr(session, "caps", None) or {}
    if caps.get("exec") is False:
        raise SshError(403, "受堡垒机策略限制：当前会话未开放 exec 通道，仅可使用交互终端")
    try:
        res = _exec_client(session.client, command, timeout=timeout,
                           max_chars=max_chars, redact=redact)
        ssh_tools.SshSessionManager._record_cap(session, "exec", True)
        return res
    except SshError:
        raise
    except Exception as exc:
        if getattr(session, "channel_mode", "dual") in ("mux", "shell") or getattr(session, "ephemeral", False):
            ssh_tools.SshSessionManager._record_cap(session, "exec", False)
            raise SshError(
                403,
                "受堡垒机策略限制：当前会话未开放 exec 通道，仅可使用交互终端",
            ) from exc
        raise SshError(502, f"执行远程命令失败：{exc}") from exc


def probe_services(session, *, force: bool = False, timeout: float = 10.0) -> dict[str, Any]:
    """探测当前活跃 SSH 会话上的 Docker 容器与 Systemd 服务状态（20s 缓存）。"""
    if session.closed:
        raise SshError(410, "连接已断开")
    now = time.time()
    cached = getattr(session, "services_cache", None)
    cached_at = float(getattr(session, "services_cache_at", 0.0) or 0.0)
    if not force and cached and now - cached_at < SERVICES_CACHE_TTL:
        return cached
    res = _exec_session(session, _SERVICES_PROBE_CMD, timeout=timeout,
                        max_chars=MAX_LOG_OUTPUT_CHARS, redact=False)
    if res["timed_out"]:
        raise SshError(504, "采集容器与服务状态超时，请稍后重试")
    data = parse_services_output(res["stdout"])
    session.services_cache = data
    session.services_cache_at = now
    return data


def _validate_target(kind: str, name: str) -> tuple[str, str]:
    k = str(kind or "").strip().lower()
    if k not in ("docker", "systemd"):
        raise SshError(400, "kind 必须是 docker 或 systemd")
    n = str(name or "").strip()
    if k == "docker":
        if not _RE_DOCKER_NAME.fullmatch(n):
            raise SshError(400, f"非法的容器名称或 ID：{n}")
    else:
        if not _RE_SYSTEMD_UNIT.fullmatch(n):
            raise SshError(400, f"非法的 Systemd 服务名：{n}")
    return k, n


def fetch_service_logs(session, kind: str, name: str, *,
                       tail: int = 120, timeout: float = 12.0) -> dict[str, Any]:
    """只读拉取 Docker 容器或 Systemd 服务最近日志（已去 ANSI 并脱敏）。"""
    if session.closed:
        raise SshError(410, "连接已断开")
    k, n = _validate_target(kind, name)
    try:
        lines = max(10, min(500, int(tail or 120)))
    except (TypeError, ValueError):
        lines = 120
    qname = shlex.quote(n)
    if k == "docker":
        cmd = f"docker logs --tail {lines} --timestamps {qname} 2>&1"
    else:
        cmd = f"journalctl -u {qname} -n {lines} --no-pager --output=short-iso 2>&1"
    res = _exec_session(session, cmd, timeout=timeout,
                       max_chars=MAX_LOG_OUTPUT_CHARS, redact=True)
    return {
        "kind": k,
        "name": n,
        "tail": lines,
        "command": cmd,
        "logs": res["output"],
        "exit_code": res["exit_code"],
        "timed_out": res["timed_out"],
        "truncated": res["truncated"],
        "elapsed_ms": res["elapsed_ms"],
    }


def build_service_action(kind: str, name: str, action: str) -> dict[str, Any]:
    """构造安全的容器/服务写操作命令并走统一危险护栏分级。"""
    k, n = _validate_target(kind, name)
    act = str(action or "").strip().lower()
    allowed = _DOCKER_ACTIONS if k == "docker" else _SYSTEMD_ACTIONS
    if act not in allowed:
        raise SshError(400, f"{k} 不支持的操作：{act}")
    qname = shlex.quote(n)
    if k == "docker":
        cmd = f"docker {act} {qname}"
    else:
        cmd = f"systemctl {act} {qname}"

    scan = ssh_tools.scan_dangerous_command(cmd)
    cls = ssh_ai_agent.classify_command(cmd)
    reasons: list[str] = []
    for r in list(scan.get("reasons") or []) + list(cls.get("reasons") or []):
        if r and r not in reasons:
            reasons.append(r)

    # 额外保护：停止/重启 sshd 或停止任何容器/服务均明确标出影响
    short = n[:-8] if n.endswith(".service") else n
    is_ssh_unit = k == "systemd" and short.lower() in ("ssh", "sshd")
    danger = bool(scan.get("danger") or cls.get("risk") == "danger" or (is_ssh_unit and act in ("stop", "restart")))
    if is_ssh_unit and act == "restart" and not any("SSH" in r for r in reasons):
        reasons.insert(0, "【高危】重启 SSH 服务可能导致当前管理连接中断")
    if act == "stop" and not reasons:
        reasons.append(f"停止 {n} 会中断该服务对外提供能力")
    if not reasons:
        act_label = {"restart": "重启", "start": "启动", "stop": "停止", "reload": "重载配置"}.get(act, act)
        reasons.append(f"将在远端执行「{act_label} {n}」")

    return {
        "kind": k,
        "name": n,
        "action": act,
        "command": cmd,
        "risk": "danger" if danger else "write",
        "danger": danger,
        "reasons": reasons,
    }


def execute_service_action(session, kind: str, name: str, action: str, *,
                           confirm: bool = False, allow_danger: bool = False,
                           timeout: float = 20.0) -> dict[str, Any]:
    """执行容器/服务写操作：强制 confirm=True，高危操作另需 allow_danger=True。"""
    if session.closed:
        raise SshError(410, "连接已断开")
    meta = build_service_action(kind, name, action)
    if not confirm:
        raise SshError(400, f"该写操作需要确认后再执行：{meta['command']}")
    if meta["danger"] and not allow_danger:
        raise SshError(400, "；".join(meta["reasons"]) + "（需要高危二次确认）")

    res = _exec_session(session, meta["command"], timeout=timeout,
                        max_chars=MAX_INSPECT_OUTPUT_CHARS, redact=True)
    # 写操作后立刻失效服务缓存，前端刷新即可看到最新状态
    session.services_cache = None
    session.services_cache_at = 0.0
    ok = (not res["timed_out"]) and (res["exit_code"] in (0, None))
    return {
        "ok": ok,
        "kind": meta["kind"],
        "name": meta["name"],
        "action": meta["action"],
        "command": meta["command"],
        "risk": meta["risk"],
        "danger": meta["danger"],
        "reasons": meta["reasons"],
        "exit_code": res["exit_code"],
        "timed_out": res["timed_out"],
        "output": res["output"],
        "elapsed_ms": res["elapsed_ms"],
    }
