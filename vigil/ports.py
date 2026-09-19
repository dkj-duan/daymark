"""本机 TCP LISTEN 端口扫描与「关闭端口」（结束占用进程）。

不依赖第三方库：Windows 用 netstat + tasklist / taskkill。
杀进程有风险，API 须再次校验 PID 仍在 LISTEN，UI 须二次确认。
"""
from __future__ import annotations

import re
import subprocess
import sys
import threading
import time

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "rows": []}
CACHE_TTL = 8.0  # 秒，避免全局搜索每次击键都跑 netstat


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
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", "replace")
    else:
        text = str(raw)
    # 中文系统 taskkill 成功文案在 stdout；编码失败时也看 stderr
    if not text and proc.stderr:
        if isinstance(proc.stderr, bytes):
            text = proc.stderr.decode("utf-8", "replace")
        else:
            text = str(proc.stderr)
    return int(proc.returncode or 0), text


def _parse_netstat(text: str) -> list[dict]:
    """解析 netstat -ano -p tcp 中 LISTENING 行。"""
    rows: list[dict] = []
    seen: set[tuple] = set()
    for line in text.splitlines():
        line = line.strip()
        if not line or "LISTENING" not in line.upper():
            continue
        parts = line.split()
        if len(parts) < 5:
            continue
        if parts[0].upper() not in ("TCP", "TCPV6"):
            continue
        local = parts[1]
        state = parts[-2].upper()
        if state != "LISTENING":
            continue
        try:
            pid = int(parts[-1])
        except ValueError:
            continue
        if ":" not in local:
            continue
        addr, _, port_s = local.rpartition(":")
        try:
            port = int(port_s)
        except ValueError:
            continue
        addr = addr.strip("[]")
        key = (addr, port, pid)
        if key in seen:
            continue
        seen.add(key)
        rows.append({"addr": addr or "0.0.0.0", "port": port, "pid": pid, "proto": "tcp"})
    rows.sort(key=lambda r: (r["port"], r["addr"]))
    return rows


def _parse_ss(text: str) -> list[dict]:
    rows: list[dict] = []
    seen: set[tuple] = set()
    for line in text.splitlines():
        if "LISTEN" not in line.upper():
            continue
        # 支持 127.0.0.1:80 与 [::]:443
        m = re.search(r"(\[[^\]]+\]|[\d.*]+):(\d+)", line)
        if not m:
            # 宽松：任意冒号前缀
            m = re.search(r"([^\s:]+):(\d+)", line)
        if not m:
            continue
        try:
            port = int(m.group(2))
        except ValueError:
            continue
        pid_m = re.search(r"pid=(\d+)", line)
        pid = int(pid_m.group(1)) if pid_m else 0
        proc_m = re.search(r'\("([^"]+)"', line)
        if not proc_m:
            proc_m = re.search(r"users:\(\(\"([^\"]+)\"", line)
        name = proc_m.group(1) if proc_m else ""
        addr = m.group(1).strip("[]")
        key = (addr, port, pid)
        if key in seen:
            continue
        seen.add(key)
        rows.append({
            "addr": addr or "0.0.0.0",
            "port": port,
            "pid": pid,
            "proto": "tcp",
            "process": name,
            "name": name or f"PID {pid}",
            "key": f"{addr}:{port}:{pid}",
        })
    rows.sort(key=lambda r: (r["port"], r["addr"]))
    return rows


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


def list_listening_ports(force: bool = False) -> list[dict]:
    """本机 TCP LISTEN 列表：addr/port/pid/process，短缓存。"""
    with _lock:
        now = time.time()
        if not force and _cache["rows"] and (now - _cache["at"]) < CACHE_TTL:
            return list(_cache["rows"])

        if sys.platform == "win32":
            text = _run(["netstat", "-ano", "-p", "tcp"])
            rows = _parse_netstat(text)
            names = _process_names({r["pid"] for r in rows})
            for r in rows:
                r["process"] = names.get(r["pid"], "")
                r["name"] = r["process"] or f"PID {r['pid']}"
                r["key"] = f"{r['addr']}:{r['port']}:{r['pid']}"
        else:
            text = _run(["ss", "-lntup"]) or _run(["netstat", "-lntup"])
            rows = _parse_ss(text)

        _cache.update(at=time.time(), rows=rows)
        return list(rows)


def invalidate_cache() -> None:
    with _lock:
        _cache.update(at=0.0, rows=[])


def kill_listening_process(pid: int) -> dict:
    """结束占用 LISTEN 端口的进程（真正关端口）。"""
    if pid <= 0:
        raise ValueError("无效的 PID")
    rows = list_listening_ports(force=True)
    hit = next((r for r in rows if r["pid"] == pid), None)
    if not hit:
        # 可能刚被别的操作关掉：不视为失败
        return {"ok": True, "pid": pid, "port": 0, "output": "进程已不在监听列表"}

    if sys.platform == "win32":
        code, out = _run_ex(["taskkill", "/PID", str(pid), "/T", "/F"], timeout=10.0)
        text = (out or "").strip()
        lower = text.lower()
        # 中文 Windows：「成功: 已终止进程…」；英文：SUCCESS: …
        succeeded = (
            code == 0
            or "success" in lower
            or "成功" in text
            or "已终止" in text
            or "not found" in lower
            or "找不到" in text
            or "没有找到" in text
            or "cannot find" in lower
            or "指定的进程" in text and "不存在" in text
        )
        invalidate_cache()
        if succeeded:
            # 再扫一次：进程若已消失则确认成功
            time.sleep(0.15)
            still = any(r["pid"] == pid for r in list_listening_ports(force=True))
            if still and code != 0 and "成功" not in text and "success" not in lower:
                raise RuntimeError(text or "taskkill 失败（可能需要管理员权限）")
            return {
                "ok": True,
                "pid": pid,
                "port": hit["port"],
                "output": text or f"已结束 PID {pid}",
            }
        raise RuntimeError(text or "taskkill 失败（可能需要管理员权限）")

    code, out = _run_ex(["kill", "-9", str(pid)], timeout=5.0)
    invalidate_cache()
    return {
        "ok": True,
        "pid": pid,
        "port": hit["port"],
        "output": (out or "").strip() or "已发送 SIGKILL",
    }
