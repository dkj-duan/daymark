"""本机进程管理：进程列表（CPU/内存）+ TCP 连接聚合 + 结束进程。

性能约定：
- 默认不取可执行路径（$_.Path 很慢），详情页再按 PID 补查
- PowerShell 只取 Id/CPU/WorkingSet/MainWindowHandle
- 短缓存 + limit 截断，避免全量 JSON 每次刷爆前端
CPU% 两次快照差分（间隔 ≥1s）。
"""
from __future__ import annotations

import json
import os
import re
import sys
import threading
import time

from .ports import (
    _process_names,
    _run,
    _run_ex,
    invalidate_cache,
    kill_listening_process,
    list_listening_ports,
)

_lock = threading.Lock()
_snap = {
    "at": 0.0,
    "rows": [],
    "cpu_map": {},  # pid -> (cpu_seconds, wall_time)
    "paths": {},    # pid -> path（按需缓存）
}
CACHE_TTL = 10.0
CPU_INTERVAL = 1.0
DEFAULT_LIMIT = 80


def _parse_netstat_all(text: str) -> list[dict]:
    rows: list[dict] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        parts = s.split()
        if len(parts) < 5:
            continue
        proto = parts[0].upper()
        if proto not in ("TCP", "TCPV6"):
            continue
        local, foreign, state, pid_s = parts[1], parts[2], parts[3].upper(), parts[-1]
        try:
            pid = int(pid_s)
        except ValueError:
            continue
        addr, port = "", 0
        if ":" in local:
            a, _, p = local.rpartition(":")
            addr = a.strip("[]")
            try:
                port = int(p)
            except ValueError:
                port = 0
        rows.append({
            "pid": pid,
            "addr": addr,
            "port": port,
            "state": state,
            "remote": foreign,
        })
    return rows


def _ps_process_snapshot() -> list[dict] | None:
    """轻量进程快照：不含 Path（最慢字段）。"""
    if sys.platform != "win32":
        return None
    # Parent.Id 在部分 Windows/PS 版本恒 null，用 Win32_Process.ParentProcessId 合并
    ps = (
        "$ErrorActionPreference='SilentlyContinue';"
        "$pp=@{};Get-CimInstance Win32_Process | ForEach-Object {"
        "$pp[[int]$_.ProcessId]=[int]$_.ParentProcessId};"
        "Get-Process | ForEach-Object { "
        "$id=[int]$_.Id;$parent=0;"
        "if($pp.ContainsKey($id)){$parent=$pp[$id]};"
        "[PSCustomObject]@{"
        " id=$id;"
        " ppid=$parent;"
        " name=$_.ProcessName;"
        " cpu=if ($null -ne $_.CPU) { [double]$_.CPU } else { 0.0 };"
        " mem=[math]::Round($_.WorkingSet64/1MB,1);"
        " gui=($_.MainWindowHandle -ne 0)"
        "} } | ConvertTo-Json -Compress"
    )
    code, text = _run_ex(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        timeout=8.0,
    )
    if code != 0 or not text.strip():
        return None
    try:
        data = json.loads(text.strip())
    except Exception:
        return None
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return None
    out = []
    for d in data:
        if not isinstance(d, dict) or not d.get("id"):
            continue
        try:
            pid = int(d["id"])
        except (TypeError, ValueError):
            continue
        try:
            ppid = int(d.get("ppid") or 0)
        except (TypeError, ValueError):
            ppid = 0
        out.append({
            "pid": pid,
            "parent": ppid,
            "name": str(d.get("name") or "") or f"PID {pid}",
            "cpu_seconds": float(d.get("cpu") or 0),
            "mem_mb": float(d.get("mem") or 0),
            "gui": bool(d.get("gui")),
        })
    return out


def _tasklist_fallback() -> list[dict]:
    text = _run(["tasklist", "/FO", "CSV", "/NH"], timeout=8.0)
    rows = []
    for line in text.splitlines():
        m = re.match(r'^"([^"]+)","(\d+)"', line.strip())
        if not m:
            continue
        name, pid_s = m.group(1), m.group(2)
        try:
            pid = int(pid_s)
        except ValueError:
            continue
        mem_mb = 0.0
        if m.lastindex and m.lastindex >= 5:
            raw = m.group(5) if '"' in line else m.group(4)
        km = re.search(r"([\d,]+)\s*K", line, re.I)
        if km:
            try:
                mem_mb = float(km.group(1).replace(",", "")) / 1024.0
            except ValueError:
                mem_mb = 0.0
        rows.append({
            "pid": pid,
            "parent": 0,
            "name": name,
            "cpu_seconds": 0.0,
            "mem_mb": round(mem_mb, 1),
            "gui": False,
        })
    return rows


def get_process_path(pid: int) -> str:
    """按需取可执行路径（仅选中进程时调用，带缓存）。"""
    if pid <= 0:
        return ""
    with _lock:
        if pid in _snap["paths"]:
            return _snap["paths"][pid]
    path = ""
    if sys.platform == "win32":
        ps = (
            "$ErrorActionPreference='SilentlyContinue';"
            f"(Get-Process -Id {int(pid)}).Path"
        )
        _code, text = _run_ex(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            timeout=4.0,
        )
        path = (text or "").strip().strip("'\"")
        if path in ("", "$null"):
            path = ""
    with _lock:
        if path:
            _snap["paths"][int(pid)] = path
    return path


def _sort_rows(rows: list[dict], tab: str) -> list[dict]:
    arr = list(rows)
    if tab == "cpu":
        arr.sort(key=lambda r: (-r.get("cpu_pct", 0), -r.get("cpu_seconds", 0), r["name"]))
    elif tab == "mem":
        arr.sort(key=lambda r: (-r.get("mem_mb", 0), r["name"]))
    elif tab == "net":
        arr.sort(key=lambda r: (-r.get("conns", 0), -r.get("port_count", 0), r["name"]))
    elif tab == "gui":
        arr.sort(key=lambda r: (not r.get("gui"), r["name"].lower()))
    elif tab == "listen":
        arr.sort(key=lambda r: (-r.get("port_count", 0), r["name"].lower()))
    else:
        arr.sort(key=lambda r: (r["name"].lower(), r["pid"]))
    return arr


def _filter_rows(rows: list[dict], tab: str) -> list[dict]:
    if tab == "listen":
        return [r for r in rows if r.get("port_count")]
    if tab == "net":
        return [r for r in rows if r.get("conns")]
    if tab == "gui":
        return [r for r in rows if r.get("gui")]
    return rows




def _is_display_root(r: dict) -> bool:
    """主进程判定：界面应用、有监听端口、或无父进程。"""
    if r.get("gui") or r.get("port_count"):
        return True
    return not int(r.get("parent") or 0)


def _nearest_display_root(pid: int, by_pid: dict) -> int:
    """沿 parent 向上找最近主进程，作为树上的直接父级。"""
    cur = by_pid.get(pid)
    guard = 0
    seen = set()
    while cur is not None and guard < 10:
        pid_cur = cur["pid"]
        if pid_cur in seen:
            break
        seen.add(pid_cur)
        pp = int(cur.get("parent") or 0)
        if not pp or pp == pid_cur or pp not in by_pid:
            return 0
        parent = by_pid[pp]
        if _is_display_root(parent):
            return pp
        cur = parent
        guard += 1
    return 0


def _is_display_root(r: dict) -> bool:
    """主进程判定：界面应用、有监听端口、或无父进程。"""
    if r.get("gui") or r.get("port_count"):
        return True
    return not int(r.get("parent") or 0)


def _nearest_display_root(pid: int, by_pid: dict) -> int:
    """沿 parent 向上找最近主进程，作为树上的直接父级。"""
    cur = by_pid.get(pid)
    guard = 0
    seen = set()
    while cur is not None and guard < 10:
        pid_cur = cur["pid"]
        if pid_cur in seen:
            break
        seen.add(pid_cur)
        pp = int(cur.get("parent") or 0)
        if not pp or pp == pid_cur or pp not in by_pid:
            return 0
        parent = by_pid[pp]
        if _is_display_root(parent):
            return pp
        cur = parent
        guard += 1
    return 0


def _tree_order(rows: list[dict], tab: str) -> list[dict]:
    """主进程（界面/监听/孤儿）在上，其它进程挂到最近主进程下作子级。

    Windows 上多数进程挂在 System/explorer 下，若把「无父才当根」会几乎只剩
    系统根；这里按应用视角定义主进程，避免折叠后只剩 2 行。
    """
    from collections import defaultdict
    by_pid = {r["pid"]: r for r in rows}
    children = defaultdict(list)
    roots = []
    for r in rows:
        if _is_display_root(r):
            roots.append(r)
            continue
        ppid = _nearest_display_root(r["pid"], by_pid)
        if ppid and ppid != r["pid"]:
            children[ppid].append(r)
        else:
            roots.append(r)

    if tab == "cpu":
        roots.sort(key=lambda r: (-r.get("cpu_pct", 0), -r.get("cpu_seconds", 0), r.get("name") or ""))
    elif tab == "mem":
        roots.sort(key=lambda r: (-r.get("mem_mb", 0), r.get("name") or ""))
    elif tab == "net":
        roots.sort(key=lambda r: (-r.get("conns", 0), -r.get("port_count", 0), r.get("name") or ""))
    elif tab == "gui":
        roots.sort(key=lambda r: (not r.get("gui"), (r.get("name") or "").lower()))
    elif tab == "listen":
        roots.sort(key=lambda r: (-r.get("port_count", 0), (r.get("name") or "").lower()))
    else:
        roots.sort(key=lambda r: (
            not r.get("gui"),
            -r.get("port_count", 0),
            (r.get("name") or "").lower(),
        ))

    for kids in children.values():
        kids.sort(key=lambda r: (r.get("name") or "").lower())

    ordered = []
    seen = set()

    def dfs(pid, depth):
        if pid in seen or depth > 6:
            return
        seen.add(pid)
        node = by_pid.get(pid)
        if node is None:
            return
        row = dict(node)
        row["depth"] = depth
        row["is_child"] = depth > 0
        ordered.append(row)
        for c in children.get(pid, []):
            dfs(c["pid"], depth + 1)

    for r in roots:
        dfs(r["pid"], 0)
    for r in rows:
        if r["pid"] not in seen:
            row = dict(r)
            row["depth"] = 0
            row["is_child"] = False
            ordered.append(row)
            seen.add(r["pid"])
    return ordered


def list_processes(
    force: bool = False,
    tab: str = "all",
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
) -> dict:
    """按「根进程块」分页：limit/offset 单位是主进程（根），子进程随父整块带上。

    若按扁平行分页，第一页全是某根的子孙，其它主进程永远翻不到。
    """
    limit = max(1, min(200, int(limit or DEFAULT_LIMIT)))
    offset = max(0, int(offset or 0))

    with _lock:
        now = time.time()
        if force or not _snap["rows"] or (now - _snap["at"]) > CACHE_TTL:
            _refresh_locked(force)

        rows = list(_snap["rows"])

    filtered = _filter_rows(rows, tab)
    ordered = _tree_order(filtered, tab)

    blocks: list[list[dict]] = []
    for r in ordered:
        if r.get("depth", 0) == 0 or not blocks:
            blocks.append([dict(r)])
        elif len(blocks[-1]) < 120:
            blocks[-1].append(dict(r))

    page_blocks = blocks[offset:offset + limit]
    page: list[dict] = []
    for b in page_blocks:
        page.extend(b)
    for r in page:
        r.pop("path", None)

    roots_total = len(blocks)
    summary = {
        "count": len(rows),
        "roots": roots_total,
        "filtered": roots_total,
        "cpu_pct": round(sum(r.get("cpu_pct") or 0 for r in rows), 1),
        "mem_mb": round(sum(r.get("mem_mb") or 0 for r in rows), 1),
        "listening": sum(1 for r in rows if r.get("port_count")),
        "net": sum(1 for r in rows if r.get("conns")),
    }
    return {
        "rows": page,
        "total": len(rows),
        "filtered": roots_total,
        "roots": roots_total,
        "summary": summary,
        "offset": offset + len(page_blocks),
        "limit": limit,
    }


def _refresh_locked(force: bool) -> None:
    """持锁刷新快照。进程与 netstat 并行，缩短首屏等待。"""
    import concurrent.futures

    def _ps():
        p = _ps_process_snapshot()
        return p if p is not None else _tasklist_fallback()

    def _net():
        if sys.platform == "win32":
            text = _run(["netstat", "-ano", "-p", "tcp"], timeout=8.0)
            return _parse_netstat_all(text)
        return []

    procs = None
    conns: list[dict] = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            fu_p = ex.submit(_ps)
            fu_n = ex.submit(_net)
            procs = fu_p.result(timeout=9)
            conns = fu_n.result(timeout=9)
    except Exception:
        procs = procs or _tasklist_fallback()
        conns = conns or []

    by_pid: dict[int, dict] = {}
    for c in conns:
        pid = c["pid"]
        slot = by_pid.setdefault(pid, {"listen": set(), "states": {}, "conns": 0})
        st = c.get("state") or ""
        slot["states"][st] = slot["states"].get(st, 0) + 1
        slot["conns"] += 1
        if st == "LISTENING" and c.get("port"):
            slot["listen"].add(c["port"])

    if not by_pid:
        for r in list_listening_ports(force=force):
            by_pid.setdefault(r["pid"], {"listen": set(), "states": {}, "conns": 0})
            by_pid[r["pid"]]["listen"].add(r["port"])

    known = {p["pid"] for p in procs}
    missing = set(by_pid) - known
    if missing:
        names = _process_names(missing)
        for pid in missing:
            procs.append({
                "pid": pid,
                "parent": 0,
                "name": names.get(pid, f"PID {pid}"),
                "cpu_seconds": 0.0,
                "mem_mb": 0.0,
                "gui": False,
            })

    wall = time.time()
    prev_cpu = _snap.get("cpu_map") or {}
    cpu_map: dict[int, tuple[float, float]] = {}
    rows: list[dict] = []
    for p in procs:
        pid = p["pid"]
        cpu_s = float(p.get("cpu_seconds") or 0)
        prev = prev_cpu.get(pid)
        cpu_pct = 0.0
        if prev:
            d_cpu = max(0.0, cpu_s - prev[0])
            d_t = wall - prev[1]
            if d_t >= CPU_INTERVAL:
                cores = os.cpu_count() or 1
                cpu_pct = min(999.0, (d_cpu / d_t) * 100.0 / cores)
        cpu_map[pid] = (cpu_s, wall)
        agg = by_pid.get(pid, {})
        listen = sorted(agg.get("listen") or [])
        states = agg.get("states") or {}
        rows.append({
            "pid": pid,
            "parent": int(p.get("parent") or 0),
            "name": p["name"],
            "mem_mb": float(p.get("mem_mb") or 0),
            "cpu_seconds": cpu_s,
            "cpu_pct": round(cpu_pct, 1),
            "gui": bool(p.get("gui")),
            "listen_ports": listen,
            "port_count": len(listen),
            "conns": int(agg.get("conns") or 0),
            "established": int(states.get("ESTABLISHED") or 0),
            "net": bool(agg.get("conns")),
            "key": str(pid),
        })

    _snap["at"] = wall
    _snap["rows"] = rows
    _snap["cpu_map"] = cpu_map
    # 路径缓存只保留仍存活的
    alive = {r["pid"] for r in rows}
    _snap["paths"] = {k: v for k, v in (_snap.get("paths") or {}).items() if k in alive}


def _pid_alive(pid: int) -> bool:
    """系统侧确认 PID 是否仍存活。不依赖进程列表缓存（杀掉后缓存可能还脏）。"""
    if sys.platform == "win32":
        code, out = _run_ex(["tasklist", "/FI", f"PID eq {pid}", "/NH"], timeout=5.0)
        text = out or ""
        if "没有运行的任务" in text or "No tasks are running" in text:
            return False
        return re.search(rf"\b{int(pid)}\b", text) is not None
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def kill_process(pid: int) -> dict:
    """结束任意进程（非必须 LISTEN）。拒绝自杀。

    成败只看系统侧 PID 是否还活着；taskkill 输出文案不作判定。
    """
    if pid <= 0:
        raise ValueError("无效的 PID")
    if pid == os.getpid():
        raise ValueError("不能结束日迹自己的进程")
    if sys.platform != "win32":
        return kill_listening_process(pid)

    if not _pid_alive(pid):
        with _lock:
            alive = any(r["pid"] == pid for r in _snap["rows"])
        if not alive:
            return {"ok": True, "pid": pid, "output": "进程已不存在"}
        # 快照脏：进程其实已死，清缓存即可
        invalidate_cache()
        with _lock:
            _snap["rows"] = []
        return {"ok": True, "pid": pid, "output": "进程已不存在"}

    code, out = _run_ex(["taskkill", "/PID", str(pid), "/T", "/F"], timeout=8.0)
    text = (out or "").strip()
    for _ in range(8):
        time.sleep(0.12)
        if not _pid_alive(pid):
            invalidate_cache()
            with _lock:
                _snap["rows"] = []
            return {"ok": True, "pid": pid, "output": text or f"已结束 PID {pid}"}
    # 还在：失败。不要把「成功: 已终止…」的 stdout 当错误正文（那会变成
    # 「结束进程失败：成功: …」），换成可执行的提示。
    hint = "（可能需要管理员权限）" if code == -1 or not text else ""
    if text and ("成功" in text or text.lower().startswith("success")):
        msg = f"进程 {pid} 仍存在，可能有权限限制或正在重启{hint}"
    else:
        msg = (text or f"未能结束进程 {pid}{hint}").strip()
    raise RuntimeError(msg)


# ---------- 进程图标（按需批量，path→b64 PNG 缓存） ----------
_icon_lock = threading.Lock()
_icon_cache: dict[str, str] = {}  # path -> dataurl
_ICON_MAX = 400
ICON_BATCH = 40


def fetch_icons(pids: list[int]) -> dict[int, str]:
    """批量取进程图标：{pid: dataURL}。失败/无图标跳过。

    一次 PowerShell：按 PID 取 Path → ExtractAssociatedIcon → PNG base64。
    结果按可执行路径缓存，重复打开页面不重复解析。
    """
    if sys.platform != "win32" or not pids:
        return {}
    pids = [int(p) for p in pids if int(p) > 0][:ICON_BATCH]
    out: dict[int, str] = {}

    need: list[int] = []
    with _icon_lock:
        # 路径未知的 pid 需要查询
        for pid in pids:
            path = _snap["paths"].get(pid)
            if path and path in _icon_cache:
                out[pid] = _icon_cache[path]
            else:
                need.append(pid)

    if not need:
        return out

    id_list = ",".join(str(int(p)) for p in need)
    ps = (
        "$ErrorActionPreference='SilentlyContinue';"
        "Add-Type -AssemblyName System.Drawing;"
        f"$ids=@({id_list});"
        "Get-Process -Id $ids | ForEach-Object {"
        "$p=$_.Path;$id=[int]$_.Id;$b64=$null;"
        "if($p){try{$ic=[System.Drawing.Icon]::ExtractAssociatedIcon($p);"
        "if($ic){$bm=$ic.ToBitmap();$ms=New-Object IO.MemoryStream;"
        "$bm.Save($ms,[System.Drawing.Imaging.ImageFormat]::Png);"
        "$b64=[Convert]::ToBase64String($ms.ToArray());"
        "$ms.Dispose();$bm.Dispose();$ic.Dispose();}"
        "}catch{}};"
        "[PSCustomObject]@{id=$id;path=$p;icon=$b64}"
        "} | ConvertTo-Json -Compress"
    )
    code, text = _run_ex(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
        timeout=10.0,
    )
    if code != 0 or not text.strip():
        return out
    try:
        data = json.loads(text.strip())
    except Exception:
        return out
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return out

    with _icon_lock:
        for item in data:
            if not isinstance(item, dict):
                continue
            try:
                pid = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            path = str(item.get("path") or "")
            b64 = item.get("icon")
            if path:
                _snap["paths"][pid] = path
            if b64:
                url = f"data:image/png;base64,{b64}"
                out[pid] = url
                if path:
                    if len(_icon_cache) >= _ICON_MAX:
                        _icon_cache.clear()
                    _icon_cache[path] = url
    return out
