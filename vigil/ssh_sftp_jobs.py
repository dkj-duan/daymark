"""SSH 跨机异步流式直传任务 + 远端日志实时尾随（tail -f）+ 远端文件搜索。

设计要点：
- 跨机直传：后台线程流式拷贝至目标目录 `.文件名.daymark-part`，完成后原子重命名，
  取消或出错自动清理半截临时文件；实时汇报百分比、速率、ETA 与卡顿状态；
  L2 复用模式用 32KB 温和分块、L1 双连接用 256KB 高速块。
- 远端日志尾随：单独立 exec channel 执行只读 `tail -n N -F <path>`，输出去 ANSI 并脱敏，
  遵守堡垒机 L2/L3 `caps["exec"]` 降级保护。
- 远端搜索：只读 `find`（按文件名）或 `grep -rnI`（按内容），全部参数 `shlex.quote`。
"""
from __future__ import annotations

import logging
import posixpath
import shlex
import stat as stat_mod
import threading
import time
import uuid

from . import ssh_ops
from .ssh_tools import SshError, SshSessionManager

log = logging.getLogger("vigil.ssh_jobs")

MAX_CROSS_BYTES = 2 * 1024 * 1024 * 1024  # 2 GB
JOB_TTL_SEC = 1800.0
TAIL_TTL_SEC = 1800.0
TAIL_MAX_LINES = 1500

_LOCK = threading.Lock()
_CROSS_JOBS: dict[str, dict] = {}
_TAIL_JOBS: dict[str, dict] = {}


def _prune_locked() -> None:
    now = time.time()
    for store, ttl in ((_CROSS_JOBS, JOB_TTL_SEC), (_TAIL_JOBS, TAIL_TTL_SEC)):
        stale = [
            jid for jid, item in store.items()
            if item.get("status") != "running" and now - float(item.get("updated_at") or 0) > ttl
        ]
        for jid in stale:
            store.pop(jid, None)


def _public_cross_job(job: dict) -> dict:
    now = time.time()
    running = job["status"] == "running"
    stalled = bool(running and job["last_progress_at"] and (now - job["last_progress_at"]) >= 3.0)
    total = int(job["bytes_total"] or 0)
    done = int(job["bytes_done"] or 0)
    speed = float(job["speed_bps"] or 0.0)
    eta = int((total - done) / speed) if (running and speed > 1 and total > done) else 0
    pct = 100 if (job["status"] == "done" or (total == 0 and job["status"] == "done")) else (
        min(99, int(done * 100 / total)) if total > 0 else 0
    )
    return {
        "job_id": job["job_id"],
        "kind": "cross",
        "status": job["status"],
        "src_session_id": job["src_session_id"],
        "dst_session_id": job["dst_session_id"],
        "src_label": job["src_label"],
        "dst_label": job["dst_label"],
        "src_path": job["src_path"],
        "dst_path": job["dst_path"],
        "current": f"{job['src_label']} → {job['dst_label']} · {job['filename']}",
        "filename": job["filename"],
        "bytes_total": total,
        "bytes_done": done,
        "bytes_sent": done,
        "files_total": 1,
        "files_done": 1 if job["status"] == "done" else 0,
        "percent": pct,
        "speed_bps": int(speed),
        "eta_sec": eta,
        "stalled": stalled,
        "error": job["error"],
    }


def start_cross_transfer(manager: SshSessionManager, src_sid: str, src_path: str,
                         dst_sid: str, dst_dir: str) -> dict:
    if not src_sid or not dst_sid:
        raise SshError(400, "请选择源会话和目标会话")
    if src_sid == dst_sid:
        raise SshError(400, "源主机和目标主机不能是同一个会话")
    src = manager.get(src_sid)
    dst = manager.get(dst_sid)
    src_p = str(src_path or "").strip()
    dst_d = str(dst_dir or "").strip() or "/"
    if not src_p:
        raise SshError(400, "请指定要中转的源文件路径")
    base_name = posixpath.basename(src_p.rstrip("/"))
    if not base_name:
        raise SshError(400, "无效的源文件路径")
    dst_p = posixpath.join(dst_d, base_name)
    tmp_p = posixpath.join(dst_d, f".{base_name}.daymark-part")

    # 预先校验源文件属性，尽早反馈 404/目录/超大文件
    with manager._browse_channel(src) as (ssftp, _):
        try:
            st = ssftp.stat(src_p)
        except OSError as exc:
            raise SshError(404, f"源文件不可读：{exc}") from exc
        if stat_mod.S_ISDIR(st.st_mode or 0):
            raise SshError(400, "跨机直传暂仅支持单个文件（文件夹请先打包或下载后再传）")
        total = int(st.st_size or 0)
        if total > MAX_CROSS_BYTES:
            raise SshError(400, "跨机直传单文件上限 2GB")

    job_id = uuid.uuid4().hex[:16]
    cancel_ev = threading.Event()
    now = time.time()
    job = {
        "job_id": job_id,
        "status": "running",
        "src_session_id": src_sid,
        "dst_session_id": dst_sid,
        "src_label": src.label,
        "dst_label": dst.label,
        "src_path": src_p,
        "dst_path": dst_p,
        "tmp_path": tmp_p,
        "filename": base_name,
        "bytes_total": total,
        "bytes_done": 0,
        "speed_bps": 0.0,
        "started_at": now,
        "last_progress_at": now,
        "updated_at": now,
        "error": "",
        "cancel": cancel_ev,
    }
    with _LOCK:
        _prune_locked()
        _CROSS_JOBS[job_id] = job

    def _cleanup_part(dsftp) -> None:
        try:
            dsftp.remove(tmp_p)
        except OSError as exc:
            log.debug("清理跨机临时文件失败（%s）：%s", tmp_p, exc)

    def _worker() -> None:
        is_mux = (
            getattr(src, "channel_mode", "dual") == "mux"
            or getattr(dst, "channel_mode", "dual") == "mux"
        )
        chunk_size = 32768 if is_mux else 262144
        copied = 0
        sample_bytes = 0
        sample_at = time.time()
        try:
            with manager._browse_channel(src) as (ssftp, _), manager._browse_channel(dst) as (dsftp, _):
                try:
                    with ssftp.open(src_p, "rb") as rf, dsftp.open(tmp_p, "wb") as wf:
                        if not is_mux and hasattr(rf, "prefetch"):
                            try:
                                rf.prefetch(total)
                            except Exception as exc:  # noqa: BLE001
                                log.debug("SFTP prefetch 忽略：%s", exc)
                        while True:
                            if cancel_ev.is_set():
                                break
                            chunk = rf.read(chunk_size)
                            if not chunk:
                                break
                            wf.write(chunk)
                            n = len(chunk)
                            copied += n
                            sample_bytes += n
                            t_now = time.time()
                            dt = t_now - sample_at
                            if dt >= 0.4:
                                inst_speed = sample_bytes / dt
                                job["speed_bps"] = (
                                    inst_speed if job["speed_bps"] <= 0
                                    else job["speed_bps"] * 0.6 + inst_speed * 0.4
                                )
                                sample_bytes = 0
                                sample_at = t_now
                            job["bytes_done"] = copied
                            job["last_progress_at"] = t_now
                            job["updated_at"] = t_now
                    if cancel_ev.is_set():
                        _cleanup_part(dsftp)
                        job["status"] = "cancelled"
                        job["updated_at"] = time.time()
                        return
                    # 原子替换目标文件
                    try:
                        if hasattr(dsftp, "posix_rename"):
                            dsftp.posix_rename(tmp_p, dst_p)
                        else:
                            raise OSError("no posix_rename")
                    except OSError:
                        try:
                            dsftp.remove(dst_p)
                        except OSError as rm_exc:
                            log.debug("替换前移除旧目标文件忽略（%s）：%s", dst_p, rm_exc)
                        dsftp.rename(tmp_p, dst_p)
                    job["bytes_done"] = copied
                    job["status"] = "done"
                    job["updated_at"] = time.time()
                except Exception as exc:  # noqa: BLE001
                    _cleanup_part(dsftp)
                    raise exc
        except Exception as exc:  # noqa: BLE001
            log.warning("跨机异步直传失败（%s -> %s）：%s", src_p, dst_p, exc)
            job["status"] = "error"
            job["error"] = str(exc)
            job["updated_at"] = time.time()

    threading.Thread(target=_worker, name=f"ssh-xtr-{job_id[:6]}", daemon=True).start()
    return {"ok": True, **_public_cross_job(job)}


def get_cross_transfer(job_id: str) -> dict:
    with _LOCK:
        job = _CROSS_JOBS.get(str(job_id or "").strip())
    if not job:
        raise SshError(404, "跨机传输任务不存在或已过期")
    return {"ok": True, **_public_cross_job(job)}


def cancel_cross_transfer(job_id: str) -> dict:
    with _LOCK:
        job = _CROSS_JOBS.get(str(job_id or "").strip())
    if not job:
        raise SshError(404, "跨机传输任务不存在")
    job["cancel"].set()
    return {"ok": True, "job_id": job["job_id"], "cancelling": True}


# ---------- 远端日志实时尾随（tail -f） ----------

def start_log_tail(manager: SshSessionManager, sid: str, remote_path: str,
                   lines: int = 120) -> dict:
    from .history_qa import redact_secrets
    from .ssh_ai_agent import strip_ansi

    session = manager.get(sid)
    if session.closed:
        raise SshError(410, "连接已断开")
    caps = getattr(session, "caps", None) or {}
    if caps.get("exec") is False:
        raise SshError(403, "受堡垒机策略限制：当前会话未开放 exec 通道，无法实时追踪日志")
    path = str(remote_path or "").strip()
    if not path:
        raise SshError(400, "缺少远端日志路径")
    n = max(10, min(500, int(lines or 120)))
    qpath = shlex.quote(path)
    cmd = f"tail -n {n} -F {qpath} 2>&1"
    try:
        stdin, stdout, _stderr = session.client.exec_command(cmd)
        try:
            stdin.close()
        except Exception as exc:  # noqa: BLE001
            log.debug("关闭 tail stdin 忽略：%s", exc)
        SshSessionManager._record_cap(session, "exec", True)
    except Exception as exc:  # noqa: BLE001
        if getattr(session, "channel_mode", "dual") in ("mux", "shell") or getattr(session, "ephemeral", False):
            SshSessionManager._record_cap(session, "exec", False)
            raise SshError(403, "受堡垒机策略限制：当前会话未开放 exec 通道，无法实时追踪日志") from exc
        raise SshError(502, f"启动日志尾随失败：{exc}") from exc

    tail_id = uuid.uuid4().hex[:14]
    stop_ev = threading.Event()
    buf_lock = threading.Lock()
    job = {
        "tail_id": tail_id,
        "session_id": sid,
        "path": path,
        "status": "running",
        "stop": stop_ev,
        "lock": buf_lock,
        "lines": [],          # [(seq, text), ...]
        "next_seq": 1,
        "chan": stdout.channel,
        "error": "",
        "updated_at": time.time(),
    }
    with _LOCK:
        _prune_locked()
        _TAIL_JOBS[tail_id] = job

    def _reader() -> None:
        chan = stdout.channel
        pending = ""
        try:
            chan.settimeout(1.0)
            while not stop_ev.is_set() and not session.closed:
                try:
                    raw = chan.recv(8192)
                except TimeoutError:
                    if chan.exit_status_ready():
                        break
                    continue
                except OSError:
                    if chan.exit_status_ready():
                        break
                    continue
                if not raw:
                    break
                text = raw.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n")
                pending += text
                parts = pending.split("\n")
                pending = parts.pop()
                if parts:
                    cleaned = [redact_secrets(strip_ansi(p)) for p in parts]
                    with buf_lock:
                        for ln in cleaned:
                            job["lines"].append((job["next_seq"], ln))
                            job["next_seq"] += 1
                        if len(job["lines"]) > TAIL_MAX_LINES:
                            del job["lines"][:-TAIL_MAX_LINES]
                        job["updated_at"] = time.time()
            if pending.strip():
                with buf_lock:
                    job["lines"].append((job["next_seq"], redact_secrets(strip_ansi(pending))))
                    job["next_seq"] += 1
        except Exception as exc:  # noqa: BLE001
            job["error"] = str(exc)
        finally:
            try:
                chan.close()
            except Exception as exc:  # noqa: BLE001
                log.debug("关闭 tail channel 忽略：%s", exc)
            job["status"] = "stopped"
            job["updated_at"] = time.time()

    threading.Thread(target=_reader, name=f"ssh-tail-{tail_id[:6]}", daemon=True).start()
    return {"ok": True, "tail_id": tail_id, "path": path, "status": "running"}


def read_log_tail(tail_id: str, since: int = 0, keyword: str = "") -> dict:
    with _LOCK:
        job = _TAIL_JOBS.get(str(tail_id or "").strip())
    if not job:
        raise SshError(404, "日志尾随会话已结束或不存在")
    kw = str(keyword or "").strip().lower()
    with job["lock"]:
        rows = [
            {"seq": seq, "text": txt}
            for seq, txt in job["lines"]
            if seq > since and (not kw or kw in txt.lower())
        ]
        last_seq = job["next_seq"] - 1
    return {
        "ok": True,
        "tail_id": job["tail_id"],
        "path": job["path"],
        "status": job["status"],
        "error": job["error"],
        "last_seq": last_seq,
        "lines": rows,
    }


def stop_log_tail(tail_id: str) -> dict:
    with _LOCK:
        job = _TAIL_JOBS.get(str(tail_id or "").strip())
    if not job:
        return {"ok": True, "stopped": True}
    job["stop"].set()
    try:
        job["chan"].close()
    except Exception as exc:  # noqa: BLE001
        log.debug("停止 tail 关闭通道忽略：%s", exc)
    job["status"] = "stopped"
    job["updated_at"] = time.time()
    return {"ok": True, "stopped": True}


# ---------- 远端文件 / 内容只读搜索 ----------

def search_remote_files(manager: SshSessionManager, sid: str, base_dir: str,
                        query: str, mode: str = "name", max_results: int = 60) -> dict:
    session = manager.get(sid)
    if session.closed:
        raise SshError(410, "连接已断开")
    q = str(query or "").strip()
    if not q:
        raise SshError(400, "请输入搜索关键词")
    if len(q) > 120:
        raise SshError(400, "搜索词过长（上限 120 字符）")
    root = str(base_dir or ".").strip() or "."
    limit = max(5, min(120, int(max_results or 60)))
    m = "content" if str(mode or "").lower() == "content" else "name"
    qroot = shlex.quote(root)

    if m == "name":
        pattern = q if ("*" in q or "?" in q) else f"*{q}*"
        cmd = (
            f"find {qroot} -maxdepth 5 -iname {shlex.quote(pattern)} "
            f"-not -path '*/.git/*' -not -path '*/node_modules/*' 2>/dev/null | head -n {limit}"
        )
        res = ssh_ops._exec_session(session, cmd, timeout=12, max_chars=24_000, redact=True)
        items = []
        for ln in (res.get("output") or "").splitlines():
            p = ln.strip()
            if p:
                items.append({"path": p, "line": 0, "snippet": ""})
        return {"ok": True, "mode": "name", "base_dir": root, "query": q, "items": items}

    cmd = (
        f"grep -rnI --binary-files=without-match "
        f"--exclude-dir=.git --exclude-dir=node_modules --exclude-dir=__pycache__ "
        f"-F -- {shlex.quote(q)} {qroot} 2>/dev/null | head -n {limit}"
    )
    res = ssh_ops._exec_session(session, cmd, timeout=14, max_chars=32_000, redact=True)
    items = []
    for ln in (res.get("output") or "").splitlines():
        parts = ln.split(":", 2)
        if len(parts) == 3 and parts[1].isdigit():
            items.append({
                "path": parts[0],
                "line": int(parts[1]),
                "snippet": parts[2].strip()[:240],
            })
    return {"ok": True, "mode": "content", "base_dir": root, "query": q, "items": items}
