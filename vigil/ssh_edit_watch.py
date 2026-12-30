"""SSH SFTP 系统编辑器自动回传监视器（监视线程 + 本地副本命名）。"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import time

log = logging.getLogger("vigil.ssh")

SSH_EDIT_MAX_BYTES = 2 * 1024 * 1024
SSH_EDIT_WATCH_POLL = 1.0
SSH_EDIT_WATCH_TTL = 1800.0

_EDIT_WATCHES: dict[str, dict] = {}
_EDIT_WATCH_LOCK = threading.Lock()
_EDIT_WATCHER: dict[str, threading.Thread | None] = {"thread": None}

def _edit_local_name(remote_path: str) -> str:
    """远端 basename → Windows 本地临时副本文件名（去非法字符，保留扩展名）。"""
    name = os.path.basename(str(remote_path or "").replace("\\", "/"))
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).rstrip(" .")[:120]
    return name or "remote.txt"


def _drop_edit_watch(watch_id: str, reason: str, remove_local: bool = False) -> None:
    with _EDIT_WATCH_LOCK:
        w = _EDIT_WATCHES.get(watch_id)
        if w is None:
            return
        w["status"] = "closed"
        w["manager"] = None
        if not w["error"]:
            w["error"] = reason
        w["closed_at"] = time.time()
    if remove_local:
        try:
            os.remove(w["local_path"])
        except OSError as e:
            log.info("删除编辑临时副本失败（%s）：%s", w["local_path"], e)


def _prune_edit_watches():
    """在锁内按需清理，最后一个任务结束后不再常驻轮询。"""
    cutoff = time.time() - 600
    for wid, watch in list(_EDIT_WATCHES.items()):
        if watch.get("closed_at", float("inf")) < cutoff:
            _EDIT_WATCHES.pop(wid)


def _stop_session_watches(sid):
    with _EDIT_WATCH_LOCK:
        for watch in _EDIT_WATCHES.values():
            if watch["sid"] == sid and watch["status"] == "watching":
                watch.update(status="closed", closed_at=time.time(), manager=None,
                             error="会话结束，已停止自动回传并保留本地副本")
                log.info("会话结束，保留编辑副本 %s", watch["local_path"])


def _ensure_edit_watcher() -> None:
    """确保进程内只有一个监视线程（所有 watch 共用，1s 一拍）。

    不吃某个 manager 实例：watch 里自带创建它的 manager（生产只有一个，
    测试里每个用例一个），线程按 watch 分派，别把第一台 manager 钉死。"""
    with _EDIT_WATCH_LOCK:
        th = _EDIT_WATCHER.get("thread")
        if th is not None and th.is_alive():
            return
        th = threading.Thread(target=_edit_watch_loop,
                              name="sftp-edit-watch", daemon=True)
        _EDIT_WATCHER["thread"] = th
        th.start()


def _pending_edit_signature(watch, now):
    """等到两次快照一致才写回，过期前再核对一次实际内容。"""
    try:
        st = os.stat(watch["local_path"])
    except OSError as exc:
        log.warning("无法检查编辑副本 %s：%s", watch["local_path"], exc)
        _drop_edit_watch(watch["id"], "本地副本已被删除或不可读")
        return None
    sig = [int(st.st_mtime_ns), int(st.st_size)]
    if sig == watch["local_sig"]:
        # Windows 同一时钟刻度内等长改写可能保留 mtime。
        expired = now - max(watch["saved_at"], watch["created"]) > SSH_EDIT_WATCH_TTL
        if not expired and now < watch["verify_at"] and watch["pending_sig"] is None:
            return None
        try:
            with open(watch["local_path"], "rb") as stream:
                digest = hashlib.sha256(stream.read(SSH_EDIT_MAX_BYTES + 1)).digest()
        except OSError as exc:
            log.warning("编辑副本暂不可读：%s", exc)
            return None
        if digest == watch["digest"]:
            watch.update(pending_sig=None, verify_at=now + 15)
            if expired:
                _drop_edit_watch(watch["id"], "编辑已闲置到期", remove_local=True)
            return None
        sig.append(digest)
    if sig != watch["pending_sig"]:
        watch["pending_sig"] = sig
        return None
    return sig[:2]


def _edit_watch_loop() -> None:
    """系统编辑器保存 → 本地文件签名稳定一拍 → sftp_write_file 回传。

    只认「签名变化且连续两拍相同」的改动：VS Code 走原子替换、记事本就地写，
    都会在保存过程中出现中间态；稳定后才是完整内容。回传失败（远端被改 /
    断线）把 watch 标成 error 并记原因，由前端轮询提示，不静默重试。
    """
    while True:
        time.sleep(SSH_EDIT_WATCH_POLL)
        now = time.time()
        with _EDIT_WATCH_LOCK:
            watches = [w for w in _EDIT_WATCHES.values()
                       if w["status"] == "watching"]
            if not watches:
                _EDIT_WATCHER["thread"] = None
                return
        for w in watches:
            sig = _pending_edit_signature(w, now)
            if sig is None or w["status"] != "watching":
                continue
            try:
                with open(w["local_path"], "rb") as f:
                    raw = f.read(SSH_EDIT_MAX_BYTES + 1)
                if len(raw) > SSH_EDIT_MAX_BYTES:
                    raise ValueError("文件超过 2MB 在线编辑上限，已停止回传")
                if b"\x00" in raw:
                    raise ValueError("保存后不是文本文件，已停止回传")
                text = raw.decode("utf-8")
                manager = w.get("manager")
                if manager is None:
                    raise ValueError("监视线程已丢失会话管理器")
                r = manager.sftp_write_file(
                    w["sid"], w["remote_path"], text,
                    expect_mtime=w["expect_mtime"])
            except Exception as exc:
                # 第三方客户端也可能抛 EOFError/SSHException，不让一个任务结束整个监听器。
                with _EDIT_WATCH_LOCK:
                    w.update(status="error", error=str(exc) or type(exc).__name__,
                             closed_at=time.time(), pending_sig=None, manager=None)
                log.exception("自动回传失败，保留本地副本 %s", w["local_path"])
                continue
            with _EDIT_WATCH_LOCK:
                cur = _EDIT_WATCHES.get(w["id"])
                if cur is None or cur["status"] != "watching":
                    continue
                cur.update(local_sig=sig, pending_sig=None, digest=hashlib.sha256(raw).digest(),
                           expect_mtime=r["mtime"], rev=cur["rev"] + 1,
                           saved_at=time.time(), status="watching", error="")
            log.info("系统编辑器保存已回传：%s（%s 字节）",
                     w["remote_path"], r["size"])
        with _EDIT_WATCH_LOCK:
            _prune_edit_watches()
