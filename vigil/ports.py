"""本机 TCP 监听与 UDP 绑定快照与「关闭端口」（结束占用进程）。

不依赖第三方库：Windows 用 netstat + tasklist / taskkill。
杀进程有风险，API 须再次校验 PID 仍在 LISTEN，UI 须二次确认。
"""
from __future__ import annotations

import ipaddress
import os
import re
import subprocess
import sys
import threading
import time

_lock = threading.Lock()
_cache: dict = {"at": 0, "updated": None, "rows": []}
CACHE_TTL = 8.0  # 秒，避免全局搜索每次击键都跑 netstat


def _decode(raw) -> str:
    """netstat/tasklist/taskkill 的输出：中文系统是 GBK，硬按 utf-8 解会得到乱码。"""
    if not isinstance(raw, bytes):
        return str(raw)
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gbk", "replace")


def _run(args, timeout=8.0) -> str:
    """返回 stdout/stderr 文本（兼容旧调用）。"""
    return _run_ex(args, timeout=timeout)[1]


def _run_ex(args, timeout=8.0) -> tuple[int, str]:
    """返回 (returncode, text)。失败 returncode 为 -1。"""
    try:
        proc = subprocess.run(
            args,
            capture_output=True,
            timeout=timeout,
            creationflags=0x08000000 if sys.platform == "win32" else 0,
        )
    except (OSError, subprocess.TimeoutExpired):
        return -1, ""
    raw = proc.stdout or b""
    if not raw and proc.stderr:
        raw = proc.stderr
    text = _decode(raw)
    # 中文系统 taskkill 成功文案在 stdout；stdout 空时再看 stderr
    if not text and proc.stderr:
        text = _decode(proc.stderr)
    return int(proc.returncode or 0), text


def _endpoint(proto: str, local: str, pid: int, name: str = "") -> dict | None:
    addr, _, port = local.rpartition(":")
    addr = addr.strip("[]")
    if not addr or not port.isdecimal() or not 0 < int(port) <= 65535:
        return None
    family, scope = 0, "all"
    if addr != "*":
        try:
            ip = ipaddress.ip_address(addr.split("%", 1)[0])
        except ValueError:
            return None
        family = ip.version
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if not ip.is_unspecified:
            scope = "loopback" if ip.is_loopback else "specific"
    # 保留原有 TCP 键，UDP 即使与 TCP 共用地址、端口和 PID 也要单独记录。
    key = f"{addr}:{int(port)}:{pid}"
    return {
        "proto": proto, "addr": addr, "port": int(port), "pid": pid,
        "family": family, "scope": scope, "process": name,
        "name": name or (f"PID {pid}" if pid else "未知进程"),
        "key": key if proto == "tcp" else f"udp:{key}",
    }


def _unique(rows: list[dict]) -> list[dict]:
    return sorted({r["key"]: r for r in rows}.values(),
                  key=lambda r: (r["port"], r["proto"], r["addr"], r["pid"]))


def _parse_netstat(text: str, include_udp: bool = False) -> list[dict]:
    """Windows netstat -ano。UDP 行没有 TCP 的状态列。"""
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) < 4 or not parts[-1].isdecimal():
            continue
        proto = parts[0].lower().removesuffix("v6")
        if proto == "tcp":
            if len(parts) != 5 or parts[3].upper() != "LISTENING":
                continue
        elif not (include_udp and proto == "udp" and parts[2] == "*:*"):
            continue
        row = _endpoint(proto, parts[1], int(parts[-1]))
        if row:
            rows.append(row)
    return _unique(rows)


def _parse_ss(text: str, include_udp: bool = False) -> list[dict]:
    """Linux ss / netstat -lntup。保留无权限查询进程的端点。"""
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if not parts:
            continue
        proto = "tcp" if parts[0] == "LISTEN" else parts.pop(0).removesuffix("6")
        if len(parts) < 4 or proto not in ("tcp", "udp") or (proto == "udp" and not include_udp):
            continue
        if parts[0].isdecimal():  # netstat: Recv-Q Send-Q Local Foreign [State] PID/name
            if proto == "tcp" and (len(parts) < 5 or parts[4] != "LISTEN"):
                continue
            local = parts[2]
            owners = re.findall(r"\b(\d+)/(\S+)", line)
        else:
            if parts[0] != ("LISTEN" if proto == "tcp" else "UNCONN"):
                continue
            local = parts[3]
            owners = re.findall(r'\("([^"]+)",pid=(\d+)', line)
            owners = [(pid, name) for name, pid in owners]
        for pid, name in owners or [("0", "")]:
            row = _endpoint(proto, local, int(pid), name)
            if row:
                rows.append(row)
    return _unique(rows)


def _process_names(pids: set[int]) -> dict[int, str]:
    if not pids or sys.platform != "win32":
        return {}
    text = _run(["tasklist", "/FO", "CSV", "/NH"], timeout=10.0)
    names: dict[int, str] = {}
    for line in text.splitlines():
        m = re.match(r'^"([^"]+)","(\d+)"', line.strip())
        if not m:
            continue
        name, pid_s = m.group(1), m.group(2)
        try:
            pid = int(pid_s)
        except ValueError:
            continue
        if pid in pids:
            names[pid] = name
    return names


def _collect() -> list[dict]:
    if sys.platform == "win32":
        code, text = _run_ex(["netstat", "-ano"])
        if code or not text.strip():
            raise RuntimeError("无法读取本机网络端点，请检查 netstat 是否可用")
        rows = _parse_netstat(text, include_udp=True)
        if not rows and not re.search(r"(?im)^\s*(Proto\s+|TCP\s+\S+:\d+\s+)", text):
            raise RuntimeError("无法识别 netstat 返回的数据")
        names = _process_names({r["pid"] for r in rows})
        for row in rows:
            if row["pid"] in names:
                row["name"] = row["process"] = names[row["pid"]]
        return rows

    for cmd in ("ss", "netstat"):
        code, text = _run_ex([cmd, "-lntup"])
        if not code and text.strip():
            return _parse_ss(text, include_udp=True)
    raise RuntimeError("无法读取本机网络端点，请检查 ss 或 netstat 是否可用")


def port_snapshot(force: bool = False) -> dict:
    """失败时保留上次成功快照并向调用方报错，避免把采集错误当作端口全部消失。"""
    with _lock:
        updated = _cache["updated"]
        if force or updated is None or time.monotonic() - updated >= CACHE_TTL:
            rows = _collect()
            _cache.update(at=int(time.time() * 1000), updated=time.monotonic(), rows=rows)
        return {"at": _cache["at"], "ports": [dict(r) for r in _cache["rows"]]}


def list_listening_ports(force: bool = False) -> list[dict]:
    """兼容旧调用及结束进程前后的核验，仅返回 TCP 监听。"""
    return [r for r in port_snapshot(force)["ports"] if r["proto"] == "tcp"]


def invalidate_cache() -> None:
    with _lock:
        _cache.update(at=0, updated=None, rows=[])


def _wait_pid_gone(pid: int, attempts: int = 6, interval: float = 0.15) -> bool:
    """轮询确认 PID 已不在 LISTEN 列表。成败的唯一事实来源，不依赖命令输出文案。"""
    for _ in range(attempts):
        if not any(r["pid"] == pid for r in list_listening_ports(force=True)):
            return True
        time.sleep(interval)
    return False


def kill_listening_process(pid: int) -> dict:
    """结束占用 LISTEN 端口的进程（真正关端口）。

    成败只看命令执行后的重扫结果：PID 不再监听即成功。
    taskkill 的输出文案（中英文、成功/失败措辞）不做判定依据。
    """
    if pid <= 0:
        raise ValueError("无效的 PID")
    if pid == os.getpid():
        # 端口页列的是本机全部 LISTEN 进程，日迹自己也在里面——别让自己一枪打死自己
        raise ValueError("不能结束日迹自己的进程")
    rows = list_listening_ports(force=True)
    hit = next((r for r in rows if r["pid"] == pid), None)
    if not hit:
        # 可能刚被别的操作关掉：不视为失败
        return {"ok": True, "pid": pid, "port": 0, "output": "进程已不在监听列表"}

    if sys.platform == "win32":
        code, out = _run_ex(["taskkill", "/PID", str(pid), "/T", "/F"], timeout=10.0)
        text = (out or "").strip()
        if _wait_pid_gone(pid):
            return {
                "ok": True,
                "pid": pid,
                "port": hit["port"],
                "output": text or f"已结束 PID {pid}",
            }
        hint = "（可能需要管理员权限）" if code == -1 or not text else ""
        raise RuntimeError((text or f"taskkill 未能结束进程{hint}").strip())

    code, out = _run_ex(["kill", "-9", str(pid)], timeout=5.0)
    text = (out or "").strip()
    if code == 0 and _wait_pid_gone(pid):
        return {
            "ok": True,
            "pid": pid,
            "port": hit["port"],
            "output": text or "已发送 SIGKILL",
        }
    raise RuntimeError(text or "kill 未能结束进程")
