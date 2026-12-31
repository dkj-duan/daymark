"""凭据落盘加密：Windows DPAPI（按用户+机器）与可移植导出备份。

职责
- `protect/unprotect`：字符串级加解密，密文格式 `dpapi:v1:<base64>`；
- `encrypt_tree/decrypt_tree`：对设置字典里**指定键名**的敏感字段做递归转换；
- `export_bundle/import_bundle`：跨机迁移用的口令加密包（AES-GCM + scrypt）。

边界
- 只保护"值"，不改结构：调用方拿到的仍然是普通 dict / str，读写透明；
- 换用户或换机器后 DPAPI 解不开：此时返回空串并记 WARNING，让用户重填，
  **绝不把密文当密钥发出去**；
- 非 Windows（CI / 开发机）DPAPI 不可用：加解密均为恒等变换，主路径照常跑；
  `available()` 供调用方决定是否值得展示"已加密"；
- 导出备份依赖 `cryptography`（可选包）：缺包时 `export_bundle` 明确抛错，
  不影响日常使用。

依赖方向：storage → secrets；本模块只依赖标准库，不 import 任何业务模块。
"""
from __future__ import annotations

import base64
import ctypes
import functools
import json
import logging
import os
import sys
import time
from typing import Any

log = logging.getLogger("vigil.secrets")

PREFIX = "dpapi:v1:"
# 这些域里的敏感键才加密：整域递归，但**只认精确键名**。
# 不能做子串匹配——`llm.max_tokens` / `app.hotkey` 都含关键词，误伤就是把数字和
# 快捷键加密了，启动配置直接坏掉。
SECRET_DOMAINS = frozenset(("llm", "github", "notify", "sync", "ai"))
SECRET_KEYS = frozenset((
    "api_key", "password", "token", "secret", "client_secret",
    "access_token", "refresh_token", "key_passphrase", "passphrase",
    # 翻译第三方引擎凭据（有道 / 百度 / 腾讯 / Google）
    "app_secret", "secret_key", "secret_id",
    # 云同步（阿里云 OSS）：字段名不带 password/token，单独列出
    "access_key_id", "access_key_secret", "webdav_password",
))
# 域分隔：别的程序即使在同一用户下也解不开这份密文
_ENTROPY = b"vigil.daymark.secrets.v1"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_ulong), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _load_dpapi():
    """返回 (protect_fn, unprotect_fn, free_fn)；不可用时返回 None。"""
    if sys.platform != "win32":
        return None
    try:
        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_Blob), ctypes.c_wchar_p, ctypes.POINTER(_Blob),
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(_Blob)]
        crypt32.CryptProtectData.restype = ctypes.c_int
        crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_Blob), ctypes.POINTER(ctypes.c_wchar_p),
            ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_ulong, ctypes.POINTER(_Blob)]
        crypt32.CryptUnprotectData.restype = ctypes.c_int
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        return crypt32, kernel32
    except (OSError, AttributeError):
        log.warning("DPAPI 不可用，凭据将以明文落盘", exc_info=True)
        return None


_DPAPI = _load_dpapi()
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


def available() -> bool:
    """当前进程能否真正加密（Windows 且 crypt32 可用）。"""
    return _DPAPI is not None


def is_protected(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def _blob(data: bytes):
    """构造 DATA_BLOB，同时返回底层 buffer（必须持有引用，否则被 GC 掉）。"""
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def protect(text: str) -> str:
    """明文 → `dpapi:v1:<base64>`；不可用时原样返回（调用方无需分支）。"""
    if not text:
        return text
    if is_protected(text):
        return text
    if _DPAPI is None:
        return text
    crypt32, _kernel32 = _DPAPI
    data = text.encode("utf-8")
    blob_in, _keep = _blob(data)
    entropy, _keep2 = _blob(_ENTROPY)
    blob_out = _Blob()
    ok = crypt32.CryptProtectData(ctypes.byref(blob_in), None,
                                  ctypes.byref(entropy), None, None,
                                  _CRYPTPROTECT_UI_FORBIDDEN,
                                  ctypes.byref(blob_out))
    if not ok:
        raise OSError(f"CryptProtectData 失败：{ctypes.get_last_error()}")
    try:
        raw = ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        _kernel32.LocalFree(blob_out.pbData)
    return PREFIX + base64.b64encode(raw).decode("ascii")


@functools.lru_cache(maxsize=512)
def _unprotect_cached(cipher: str) -> str:
    crypt32, kernel32 = _DPAPI
    raw = base64.b64decode(cipher[len(PREFIX):])
    blob_in, _keep = _blob(raw)
    entropy, _keep2 = _blob(_ENTROPY)
    blob_out = _Blob()
    ok = crypt32.CryptUnprotectData(ctypes.byref(blob_in), None,
                                    ctypes.byref(entropy), None, None,
                                    _CRYPTPROTECT_UI_FORBIDDEN,
                                    ctypes.byref(blob_out))
    if not ok:
        raise OSError(f"CryptUnprotectData 失败：{ctypes.get_last_error()}")
    try:
        plain = ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)
    return plain.decode("utf-8")


def unprotect(value: str) -> str:
    """密文 → 明文；非密文原样返回。解不开时返回空串并留痕（换机/换用户）。"""
    if not is_protected(value):
        return value
    if _DPAPI is None:
        log.warning("密文凭据遇到不支持 DPAPI 的环境，按未配置处理")
        return ""
    try:
        return _unprotect_cached(value)
    except Exception:  # noqa: BLE001 - 解密失败必须降级，不能让设置页整个 500
        log.warning("凭据解密失败（多半是换了 Windows 用户或机器），按未配置处理",
                    exc_info=True)
        return ""


def _walk(obj: Any, fn, key: str | None = None) -> Any:
    if isinstance(obj, dict):
        return {k: _walk(v, fn, k) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_walk(v, fn, key) for v in obj]
    if isinstance(obj, str) and obj and key in SECRET_KEYS:
        return fn(obj)
    return obj


def encrypt_tree(payload: Any) -> Any:
    """把 payload 里的敏感键加密（幂等：已加密的值不动）。"""
    if _DPAPI is None:
        return payload
    return _walk(payload, protect)


def decrypt_tree(payload: Any) -> Any:
    """把 payload 里的密文解密（明文原样返回，兼容老库）。"""
    if _DPAPI is None:
        return payload
    return _walk(payload, unprotect)


def export_bundle(storage, path: str, passphrase: str) -> dict:
    """导出所有凭据到一个口令加密的 JSON（跨机可还原）。

    只导出**凭据本身**（设置里的敏感键 + SSH 密码/私钥口令），不含业务数据。
    口令至少 8 位；产物可以进云盘，但没有口令打不开。
    """
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    except ImportError as e:
        raise RuntimeError(
            "导出备份需要 cryptography：pip install cryptography") from e
    if len(str(passphrase or "")) < 8:
        raise ValueError("导出备份的口令至少 8 位")

    settings = {}
    for domain in sorted(SECRET_DOMAINS):
        value = storage.get_setting(domain)
        if value:
            settings[domain] = value
    ssh_hosts = []
    for host in storage.list_ssh_hosts():
        full = storage.get_ssh_host(int(host["id"])) or {}
        if full.get("password") or full.get("key_passphrase"):
            ssh_hosts.append({
                "id": full.get("id"), "name": full.get("name"),
                "host": full.get("host"), "port": int(full["port"]),
                "username": full.get("username"),
                "password": full.get("password") or "",
                "key_passphrase": full.get("key_passphrase") or "",
            })
    payload = {"settings": settings, "ssh_hosts": ssh_hosts}
    salt, nonce = os.urandom(16), os.urandom(12)
    key = Scrypt(salt=salt, length=32, n=2 ** 14, r=8, p=1).derive(passphrase.encode())
    sealed = AESGCM(key).encrypt(nonce, json.dumps(payload, ensure_ascii=False).encode(),
                                 b"vigil-secrets-v1")
    bundle = {
        "format": "vigil-secrets", "version": 1, "created_at": int(time.time()),
        "kdf": "scrypt", "salt": base64.b64encode(salt).decode(),
        "nonce": base64.b64encode(nonce).decode(),
        "data": base64.b64encode(sealed).decode(),
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(bundle, f, ensure_ascii=False, indent=2)
    return {"path": path, "domains": len(settings), "ssh_hosts": len(ssh_hosts)}


def import_bundle(storage, path: str, passphrase: str) -> dict:
    """还原设置，SSH 仅按明确且唯一的 (host, port, username) 匹配。"""
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
    except ImportError as e:
        raise RuntimeError(
            "还原备份需要 cryptography：pip install cryptography") from e
    with open(path, "r", encoding="utf-8") as f:
        bundle = json.load(f)
    if bundle.get("format") != "vigil-secrets":
        raise ValueError("不是日迹凭据备份文件")
    try:
        salt = base64.b64decode(bundle["salt"])
        nonce = base64.b64decode(bundle["nonce"])
        sealed = base64.b64decode(bundle["data"])
        key = Scrypt(salt=salt, length=32, n=2 ** 14, r=8, p=1).derive(
            str(passphrase).encode())
        raw = AESGCM(key).decrypt(nonce, sealed, b"vigil-secrets-v1")
    except Exception as e:  # noqa: BLE001 - 口令错/文件损坏都归为"打不开"
        raise ValueError("口令不对或备份文件已损坏") from e

    payload = json.loads(raw.decode("utf-8"))
    restored = 0
    for domain, value in (payload.get("settings") or {}).items():
        if domain not in SECRET_DOMAINS or not isinstance(value, dict):
            continue
        storage.set_setting(domain, value)
        restored += 1

    # 老备份没保存端口，无法区分 22 与自定义端口。跨机也不能用自增 id 猜。
    by_addr = _unique_ssh_hosts(storage.list_ssh_hosts())
    saved = payload.get("ssh_hosts") or []
    sources = _unique_ssh_hosts(saved)
    ssh_done = 0
    for addr, item in sources.items():
        target = by_addr.get(addr)
        if not target:
            continue
        fields = {}
        if item.get("password"):
            fields["password"] = item["password"]
        if item.get("key_passphrase"):
            fields["key_passphrase"] = item["key_passphrase"]
        if fields:
            storage.update_ssh_host(int(target["id"]), fields)
            ssh_done += 1
    skipped = len(saved) - ssh_done
    if skipped:
        log.warning("跳过 %d 条 SSH 凭据，缺少端口或无法唯一匹配主机，请核对并重新导出", skipped)
    return {"domains": restored, "ssh_hosts": ssh_done, "ssh_skipped": skipped}


def _unique_ssh_hosts(hosts):
    """同一地址可能配置了多条不同跳板路径，来源和目标都需要唯一。"""
    result = {}
    for h in hosts:
        try:
            port = int(h.get("port"))
        except (TypeError, ValueError):
            continue  # 由导入方汇总报告未匹配的条数
        if not h.get("host") or not h.get("username") or not 1 <= port <= 65535:
            continue
        addr = (h["host"], port, h["username"])
        result[addr] = None if addr in result else h
    return {addr: h for addr, h in result.items() if h is not None}
