"""外部 SSH 唤起交棒队列、本机鉴权 IPC 与 Windows ssh:// 协议注册。

安全约束：
- 一次性凭据仅存本机进程内存，消费即销毁，绝不落盘、绝不写日志、绝不回传明文给前端。
- 运行中实例交棒通过 `<data_dir>/ssh-ipc.json` 内的随机 `token` 鉴权（`X-Daymark-IPC` 头），
  使用 `hmac.compare_digest` 常数时间比较，防止本机任意网页/进程伪造连接请求。
- Windows `ssh://` 协议注册只写 `HKCU\\Software\\Classes\\ssh`（无需管理员权限）。
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

log = logging.getLogger("vigil.ssh_handoff")

IPC_FILENAME = "ssh-ipc.json"
PENDING_TTL_SEC = 180.0

_LOCK = threading.Lock()
_QUEUE: dict[str, dict] = {}
_IPC_TOKEN = ""
_ON_ENQUEUE = None


def set_enqueue_callback(cb) -> None:
    """桌面壳注册回调：收到外部 SSH 交棒时唤醒主窗口并跳转到 #/ssh。"""
    global _ON_ENQUEUE
    _ON_ENQUEUE = cb


def _prune_locked() -> None:
    now = time.time()
    expired = [k for k, v in _QUEUE.items() if now - float(v.get("created_at") or 0) > PENDING_TTL_SEC]
    for k in expired:
        _QUEUE.pop(k, None)


def enqueue(payload: dict, *, notify: bool = True) -> str:
    """把外部 SSH 连接请求压入内存队列，返回不含凭据的临时 id。"""
    req_id = uuid.uuid4().hex
    entry = {
        "id": req_id,
        "host": str(payload.get("host") or "").strip()[:255],
        "port": max(1, min(65535, int(payload.get("port") or 22))),
        "username": str(payload.get("username") or "root").strip()[:255] or "root",
        "password": str(payload.get("password") or ""),
        "key_path": str(payload.get("key_path") or "").strip()[:500],
        "key_passphrase": str(payload.get("key_passphrase") or ""),
        "auth_type": "key" if str(payload.get("auth_type") or "") == "key" else "password",
        "title": str(payload.get("title") or payload.get("host") or "临时会话").strip()[:100],
        "source_format": str(payload.get("source_format") or "external").strip()[:32],
        "ephemeral": True,
        "created_at": time.time(),
    }
    with _LOCK:
        _prune_locked()
        _QUEUE[req_id] = entry
    if notify and callable(_ON_ENQUEUE):
        try:
            _ON_ENQUEUE(entry["id"])
        except Exception as exc:
            log.debug("触发外部 SSH 唤醒回调失败：%s", exc)
    return req_id


def list_pending_public() -> list[dict]:
    """返回待连接的外部会话元数据（严格抹除 password / key_passphrase）。"""
    with _LOCK:
        _prune_locked()
        items = list(_QUEUE.values())
    items.sort(key=lambda x: float(x.get("created_at") or 0))
    return [{
        "id": it["id"],
        "host": it["host"],
        "port": it["port"],
        "username": it["username"],
        "auth_type": it["auth_type"],
        "title": it["title"],
        "source_format": it["source_format"],
        "has_password": bool(it["password"]),
        "has_key": bool(it["key_path"]),
        "ephemeral": True,
    } for it in items]


def pop_pending(req_id: str) -> dict | None:
    """原子取出并销毁一条待连接请求（含凭据，仅供后端建立 SSH 使用）。"""
    with _LOCK:
        _prune_locked()
        return _QUEUE.pop(str(req_id or "").strip(), None)


def clear_all() -> None:
    with _LOCK:
        _QUEUE.clear()


def ipc_path(data_dir: str) -> str:
    return os.path.join(data_dir, IPC_FILENAME)


def write_ipc_info(data_dir: str, port: int) -> str:
    """主实例启动后写入本机交棒端口与随机鉴权 token，返回 token。"""
    global _IPC_TOKEN
    token = secrets.token_urlsafe(32)
    _IPC_TOKEN = token
    path = ipc_path(data_dir)
    tmp = path + ".tmp"
    data = {"port": int(port), "token": token, "pid": os.getpid()}
    try:
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.replace(tmp, path)
    except OSError as exc:
        log.warning("写入 SSH IPC 文件失败：%s", exc)
    return token


def remove_ipc_info(data_dir: str) -> None:
    global _IPC_TOKEN
    _IPC_TOKEN = ""
    path = ipc_path(data_dir)
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError as exc:
        log.debug("清理 SSH IPC 文件忽略：%s", exc)


def verify_ipc_token(candidate: str) -> bool:
    if not _IPC_TOKEN or not candidate:
        return False
    return hmac.compare_digest(_IPC_TOKEN, str(candidate).strip())


def try_forward_to_running_instance(data_dir: str, payload: dict, timeout: float = 3.0) -> bool:
    """若主实例已运行且 IPC 文件有效，通过本机鉴权接口把 SSH 请求交棒进去。"""
    path = ipc_path(data_dir)
    if not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8") as fh:
            info = json.load(fh)
        port = int(info.get("port") or 0)
        token = str(info.get("token") or "")
    except (OSError, ValueError, TypeError) as exc:
        log.debug("读取 SSH IPC 文件失败：%s", exc)
        return False
    if port <= 0 or not token:
        return False
    url = f"http://127.0.0.1:{port}/api/ssh/external/enqueue"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Daymark-IPC": token,
        },
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log.warning("向运行中的日迹实例转发 SSH 请求失败：%s", exc)
        return False


def launch_command_info() -> dict:
    """返回当前运行环境下可供 USM / 堡垒机配置的启动程序路径。"""
    if getattr(sys, "frozen", False):
        exe = os.path.abspath(sys.executable)
        return {
            "executable": exe,
            "display_path": exe,
            "command": f'"{exe}" "%1"',
            "is_frozen": True,
        }
    from .paths import repo_root
    script = os.path.join(repo_root(), "desktop.py")
    py = os.path.abspath(sys.executable)
    return {
        "executable": py,
        "script": script,
        "display_path": f'"{py}" "{script}"',
        "command": f'"{py}" "{script}" "%1"',
        "is_frozen": False,
    }


def ssh_protocol_status() -> dict:
    """检测当前用户 HKCU 下 `ssh://` 协议关联状态。"""
    if os.name != "nt":
        return {"supported": False, "registered": False, "command": ""}
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Classes\ssh\shell\open\command") as key:
            cmd, _ = winreg.QueryValueEx(key, "")
        info = launch_command_info()
        target = info["executable"] if info["is_frozen"] else info.get("script", "")
        registered = bool(cmd and target and target.lower() in str(cmd).lower())
        return {"supported": True, "registered": registered, "command": str(cmd or "")}
    except FileNotFoundError:
        return {"supported": True, "registered": False, "command": ""}
    except OSError as exc:
        log.debug("读取 ssh:// 注册表失败：%s", exc)
        return {"supported": True, "registered": False, "command": ""}


def set_ssh_protocol_registered(enable: bool) -> dict:
    """注册或卸载当前用户 `HKCU\\Software\\Classes\\ssh` 协议关联（免管理员权限）。"""
    if os.name != "nt":
        raise RuntimeError("当前系统暂不支持自动注册 ssh:// 协议")
    import winreg
    base = r"Software\Classes\ssh"
    if not enable:
        for sub in (base + r"\shell\open\command", base + r"\shell\open", base + r"\shell", base):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, sub)
            except FileNotFoundError:
                continue
        return ssh_protocol_status()

    info = launch_command_info()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:SSH Protocol (Daymark)")
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + r"\shell\open\command") as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, info["command"])
    return ssh_protocol_status()
