"""本机进程管理：进程列表（CPU/内存）+ TCP 连接聚合 + 结束进程。

性能约定：
- 默认不取可执行路径（$_.Path 很慢），详情页再按 PID 补查
- PowerShell 只取 Id/CPU/WorkingSet/MainWindowHandle
- 同一时刻的轻量树快照，图标和路径另行按需读取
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
        "$pp=@{};$born=@{};Get-CimInstance Win32_Process -Property ProcessId,ParentProcessId,CreationDate | ForEach-Object {"
        "if($_.CreationDate){$born[[int]$_.ProcessId]=$_.CreationDate.ToFileTimeUtc().ToString()};"
        "$pp[[int]$_.ProcessId]=[int]$_.ParentProcessId};"
        "Get-Process | ForEach-Object { "
        "$id=[int]$_.Id;$parent=0;"
        "if($pp.ContainsKey($id)){$parent=$pp[$id]};"
        "[PSCustomObject]@{"
        " id=$id;"
        " ppid=$parent;born=$born[$id];"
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
            "born": str(d.get("born") or ""),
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


def _tree_order(rows: list[dict], tab: str) -> list[dict]:
    """父节点先于子节点。孤儿、PID 复用、环均不会丢行或造成无限递归。"""
    by_pid = {r["pid"]: r for r in rows}
    parents = {}
    for pid, row in by_pid.items():
        parent = row.get("parent", 0)
        owner = by_pid.get(parent)
        if not owner or parent == pid or not parent:
            parent = 0
        elif owner.get("born") and row.get("born") and int(owner["born"]) > int(row["born"]):
            parent = 0  # 旧父进程已经退出，该 PID 已被新进程复用。
        parents[pid] = parent

    # 环内仅切断一条显示边，保留操作系统上报的原始 parent 字段。
    checked = set()
    for pid in parents:
        chain = {}
        while pid and pid not in checked:
            if pid in chain:
                cycle = list(chain)[chain[pid]:]
                parents[min(cycle)] = 0
                break
            chain[pid] = len(chain)
            pid = parents[pid]
        checked.update(chain)

    children = {}
    for row in _sort_rows(rows, tab):
        children.setdefault(parents[row["pid"]], []).append(row)
    roots = children.get(0, [])
    if tab == "all":
        roots.sort(key=lambda r: (not r.get("gui"), -r.get("port_count", 0)))
    stack = [(r, 0) for r in reversed(roots)]
    ordered = []
    while stack:
        row, depth = stack.pop()
        pid = row["pid"]
        ordered.append(dict(row, depth=depth, tree_parent=parents[pid], is_child=bool(depth)))
        if pid:
            stack.extend((child, depth + 1) for child in reversed(children.get(pid, [])))
    return ordered


def list_processes(
    force: bool = False,
    tab: str = "all",
    limit: int = DEFAULT_LIMIT,
    offset: int = 0,
    q: str = "",
    whole_tree: bool = False,
) -> dict:
    """按「根进程块」分页：limit/offset 单位是主进程（根），子进程随父整块带上。

    whole_tree 给工作台一次一致的树快照，避免滚动时跨快照拼接。
    """
    limit = max(1, min(200, int(limit or DEFAULT_LIMIT)))
    offset = max(0, int(offset or 0))

    with _lock:
        now = time.time()
        if force or not _snap["rows"] or (now - _snap["at"]) > CACHE_TTL:
            _refresh_locked(force)

        rows = list(_snap["rows"])
        captured_at = int(_snap["at"] * 1000)

    filtered = _filter_rows(rows, tab)
    term = q.strip().casefold()
    if term:
        # 先搜索整份快照，再对命中项分页，避免子进程被树折叠或块大小限制隐藏。
        def matches(row):
            if term.startswith("pid:"):
                return str(row["pid"]) == term[4:].strip()
            return (term in row["name"].casefold() or term in str(row["pid"])
                    or any(term in str(port) for port in row.get("listen_ports", ())))

        hits = [r for r in filtered if matches(r)]
        ordered = [dict(r, depth=0, is_child=False) for r in _sort_rows(hits, tab)]
    else:
        ordered = _tree_order(filtered, tab)

    blocks: list[list[dict]] = []
    for r in ordered:
        if r.get("depth", 0) == 0 or not blocks:
            blocks.append([dict(r)])
        else:
            blocks[-1].append(dict(r))

    page_blocks = blocks if whole_tree else blocks[offset:offset + limit]
    page: list[dict] = []
    for b in page_blocks:
        page.extend(b)
    for r in page:
        r.pop("path", None)
        r.pop("born", None)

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
        "at": captured_at,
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
            text = _run(["netstat", "-ano"], timeout=8.0)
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

    if sys.platform == "win32" and not procs:
        raise RuntimeError("无法读取进程列表，请检查系统进程查询权限")
    by_pid: dict[int, dict] = {}
    for c in conns:
        pid = c["pid"]
        if not pid:
            continue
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
    previous_keys = {r["pid"]: r["key"] for r in _snap["rows"]}
    cpu_map: dict[int, tuple[float, float]] = {}
    rows: list[dict] = []
    for p in procs:
        pid = p["pid"]
        cpu_s = float(p.get("cpu_seconds") or 0)
        born = p.get("born") or ""
        key = f"{pid}:{born or p['name']}"
        prev = prev_cpu.get(pid) if previous_keys.get(pid) == key else None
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
            "key": key,
            "born": born,
        })

    _snap["at"] = wall
    _snap["rows"] = rows
    _snap["cpu_map"] = cpu_map
    # 路径缓存只保留仍存活的
    alive = {r["pid"] for r in rows if previous_keys.get(r["pid"]) == r["key"]}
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


def kill_process(pid: int, expected_key: str | None = None) -> dict:
    """结束任意进程（非必须 LISTEN）。拒绝自杀。

    成败只看系统侧 PID 是否还活着；taskkill 输出文案不作判定。
    """
    if pid <= 0:
        raise ValueError("无效的 PID")
    if pid == os.getpid():
        raise ValueError("不能结束日迹自己的进程")
    if expected_key is not None:
        current = list_processes(force=True, q=f"pid:{pid}", limit=1)["rows"]
        if not current or current[0]["key"] != expected_key:
            raise ValueError("进程已退出或 PID 已被复用，请刷新后重试")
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
