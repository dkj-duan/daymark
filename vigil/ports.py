"""本机 TCP LISTEN 端口扫描与「关闭端口」（结束占用进程）。

不依赖第三方库：Windows 用 netstat + tasklist / taskkill。
杀进程有风险，API 须再次校验 PID 仍在 LISTEN，UI 须二次确认。
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time

_lock = threading.Lock()
_cache: dict = {"at": 0.0, "rows": []}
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
