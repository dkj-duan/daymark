"""密码库：本地主密码加密存储（单用户、无云、无恢复）。

- 主密码 → scrypt 派生 256-bit 密钥；密钥只驻进程内存，空闲 `IDLE_SEC` 自动清除，
  进程重启即锁定。主密码本身从不落库、不写日志。
- 每条密码是一个 JSON（标题/账号/密码/网址/备注/标签），整体 AES-256-GCM 加密后
  存 blob；AAD 绑定条目 id，密文挪到别的条目会解密失败。库里只有密文。
- 存储层只做 `password_*` 增删改查；API 层只做入参搬运。依赖方向单向。
- 可选依赖 `cryptography`：缺失时 `crypto_available()` 为 False，整个功能明确报
  「缺少加密组件」，**绝不退化成明文**；KDF 用标准库 hashlib.scrypt，不依赖它。
"""
import base64
import binascii
import hashlib
import json
import logging
import os
import threading
import time
import uuid

try:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    _CRYPTO_OK = True
except ImportError:  # 缺包：功能整体不可用，主路径不受影响
    AESGCM = None
    InvalidTag = None
    _CRYPTO_OK = False

log = logging.getLogger("vigil.passwords")

KDF = {"name": "scrypt", "n": 2 ** 15, "r": 8, "p": 1, "dklen": 32}
IDLE_SEC = 10 * 60
MIN_MASTER = 8
MAX_MASTER = 1024
MAX_TITLE = 120
MAX_USERNAME = 200
MAX_URL = 500
MAX_NOTES = 20000
MAX_TAGS = 12
MAX_TAG_LEN = 24
MAX_PASSWORD = 4096

_CHECK_TEXT = b"vigil-password-vault-v1"
_SALT_BYTES = 16

# 解锁会话：key 只在内存；last 用于空闲锁定。单用户，进程级一把锁。
_SESSION = {"key": None, "last": 0.0}
_SESSION_LOCK = threading.Lock()


class PasswordError(Exception):
    """可安全展示给用户的错误；message 不含任何秘密。"""

    def __init__(self, status: int, message: str, code: str = "error"):
        super().__init__(message)
        self.status = status
        self.message = message
        self.code = code


def crypto_available() -> bool:
    return _CRYPTO_OK


def _no_crypto():
    raise PasswordError(
        503, "缺少加密组件 cryptography，密码库无法启用（不会以明文保存）。"
             "请运行：pip install cryptography", "no_crypto")


def _now_ms() -> int:
    return int(time.time() * 1000)


def _b64e(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.b64decode(str(text or "").encode("ascii"), validate=True)


def _kdf_params(vault: dict) -> dict:
    try:
        params = json.loads(vault.get("kdf") or "{}")
    except (TypeError, ValueError) as e:
        raise PasswordError(500, "密码库配置损坏", "corrupt") from e
    return params if isinstance(params, dict) else dict(KDF)


def _derive(master: str, salt: bytes, params: dict) -> bytes:
    try:
        return hashlib.scrypt(
            master.encode("utf-8"), salt=salt,
            n=max(2 ** 12, int(params.get("n", KDF["n"]))),
            r=max(1, int(params.get("r", KDF["r"]))),
            p=max(1, int(params.get("p", KDF["p"]))),
            dklen=max(16, int(params.get("dklen", KDF["dklen"]))),
            maxmem=128 * 1024 * 1024)
    except (ValueError, MemoryError, AttributeError) as e:
        log.exception("密码库 KDF 执行失败")
        raise PasswordError(500, "主密码校验失败（KDF 参数异常）", "kdf") from e


def _encrypt(key: bytes, plaintext: bytes, aad: bytes) -> str:
    if not _CRYPTO_OK:
        _no_crypto()
    nonce = os.urandom(12)
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, aad)
    return "v1:" + _b64e(nonce) + ":" + _b64e(ciphertext)


def _decrypt(key: bytes, blob: str, aad: bytes) -> bytes:
    if not _CRYPTO_OK:
        _no_crypto()
    try:
        version, nonce, ciphertext = str(blob or "").split(":", 2)
        if version != "v1":
            raise ValueError("不支持的密文版本")
        return AESGCM(key).decrypt(_b64d(nonce), _b64d(ciphertext), aad)
    except (InvalidTag, ValueError, binascii.Error, TypeError, UnicodeError) as e:
        log.warning("密码库密文校验失败（数据损坏或密钥不匹配）")
        raise PasswordError(500, "密码库数据损坏或密钥不匹配", "corrupt") from e


def _validate_master(master) -> str:
    if not isinstance(master, str):
        raise PasswordError(400, "请输入主密码", "bad_master")
    if len(master) < MIN_MASTER:
        raise PasswordError(400, f"主密码至少 {MIN_MASTER} 位", "weak_master")
    if len(master) > MAX_MASTER:
        raise PasswordError(400, "主密码过长", "bad_master")
    return master


def _master_for_check(master) -> str:
    """校验已有主密码时只验形状：错误统一报「不正确」，不泄露密码策略。"""
    if not isinstance(master, str) or not master or len(master) > MAX_MASTER:
        raise PasswordError(401, "主密码不正确", "bad_master")
    return master


def _session_set(key: bytes) -> None:
    with _SESSION_LOCK:
        _SESSION["key"] = key
        _SESSION["last"] = time.monotonic()


def _session_clear() -> None:
    with _SESSION_LOCK:
        _SESSION["key"] = None
        _SESSION["last"] = 0.0


def _session_key() -> bytes:
    """取当前解锁密钥；空闲超时立即清除。每次读取秘密都会续期。"""
    now = time.monotonic()
    with _SESSION_LOCK:
        key = _SESSION["key"]
        if key is None:
            raise PasswordError(423, "密码库已锁定，请先解锁", "locked")
        if now - _SESSION["last"] > IDLE_SEC:
            _SESSION["key"] = None
            _SESSION["last"] = 0.0
            raise PasswordError(423, "密码库已自动锁定（空闲超时）", "locked")
        _SESSION["last"] = now
        return key


def _verify_master(vault: dict, master) -> bytes:
    salt = _decode_salt(vault)
    key = _derive(_master_for_check(master), salt, _kdf_params(vault))
    try:
        ok = _decrypt(key, vault.get("check_blob") or "", b"check") == _CHECK_TEXT
    except PasswordError:
        ok = False
    if not ok:
        log.warning("密码库主密码校验失败")
        raise PasswordError(401, "主密码不正确", "bad_master")
    return key


def _decode_salt(vault: dict) -> bytes:
    try:
        return _b64d(vault.get("salt") or "")
    except (binascii.Error, UnicodeError, TypeError) as e:
        raise PasswordError(500, "密码库配置损坏", "corrupt") from e


def status(storage) -> dict:
    """只报库状态与条目数，不返回 salt / 校验块 / 任何秘密。"""
    vault = storage.password_vault_get()
    now = time.monotonic()
    with _SESSION_LOCK:
        if _SESSION["key"] and now - _SESSION["last"] > IDLE_SEC:
            _SESSION["key"] = None
            _SESSION["last"] = 0.0
        locked = _SESSION["key"] is None
        idle_left = 0 if locked else max(0, int(IDLE_SEC - (now - _SESSION["last"])))
    return {
        "has_vault": bool(vault),
        "locked": locked,
        "crypto": _CRYPTO_OK,
        "count": storage.password_entries_count() if vault else 0,
        "idle_sec": IDLE_SEC,
        "idle_left": idle_left,
    }


def setup(storage, master) -> dict:
    if not _CRYPTO_OK:
        _no_crypto()
    _validate_master(master)
    if storage.password_vault_get():
        raise PasswordError(409, "密码库已经建立，直接解锁即可", "exists")
    salt = os.urandom(_SALT_BYTES)
    key = _derive(master, salt, KDF)
    check = _encrypt(key, _CHECK_TEXT, b"check")
    now = _now_ms()
    storage.password_vault_set(_b64e(salt), json.dumps(KDF), check, now, now)
    _session_set(key)
    log.info("密码库已建立（scrypt n=%d）", KDF["n"])
    return status(storage)


def unlock(storage, master) -> dict:
    if not _CRYPTO_OK:
        _no_crypto()
    vault = storage.password_vault_get()
    if not vault:
        raise PasswordError(404, "密码库还没有建立", "no_vault")
    _session_set(_verify_master(vault, master))
    log.info("密码库已解锁")
    return status(storage)


def lock() -> dict:
    _session_clear()
    return {"locked": True}


def _clean_tags(raw) -> list[str]:
    if isinstance(raw, str):
        items = raw.replace("，", ",").split(",")
    elif isinstance(raw, (list, tuple)):
        items = raw
    else:
        items = []
    out = []
    for item in items:
        tag = str(item or "").strip()[:MAX_TAG_LEN]
        if tag and tag not in out:
            out.append(tag)
    return out[:MAX_TAGS]


def _clean_entry(data) -> dict:
    if not isinstance(data, dict):
        raise PasswordError(400, "条目格式不正确", "invalid")
    title = str(data.get("title") or "").strip()
    password = str(data.get("password") or "")
    username = str(data.get("username") or "").strip()
    url = str(data.get("url") or "").strip()
    notes = str(data.get("notes") or "")
    if not title:
        raise PasswordError(400, "请填写标题", "invalid")
    if not password:
        raise PasswordError(400, "请填写密码", "invalid")
    for value, limit, label in (
            (title, MAX_TITLE, "标题"), (username, MAX_USERNAME, "账号"),
            (url, MAX_URL, "网址"), (notes, MAX_NOTES, "备注"),
            (password, MAX_PASSWORD, "密码")):
        if len(value) > limit:
            raise PasswordError(400, f"{label}过长（最多 {limit} 字）", "invalid")
    return {
        "title": title, "username": username, "password": password,
        "url": url, "notes": notes, "tags": _clean_tags(data.get("tags")),
    }


def _public_entry(entry_id: str, payload: dict, created_at: int,
                  updated_at: int, include_secret: bool = False) -> dict:
    item = {
        "id": entry_id,
        "title": payload.get("title", ""),
        "username": payload.get("username", ""),
        "url": payload.get("url", ""),
        "tags": payload.get("tags", []),
        "has_password": bool(payload.get("password")),
        "has_notes": bool(payload.get("notes")),
        "created_at": created_at,
        "updated_at": updated_at,
    }
    if include_secret:
        item["password"] = payload.get("password", "")
        item["notes"] = payload.get("notes", "")
    return item


def _read_entry(key: bytes, row: dict) -> dict:
    entry_id = str(row.get("id") or "")
    raw = _decrypt(key, row.get("blob") or "", b"entry:" + entry_id.encode("utf-8"))
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as e:
        log.warning("密码条目 JSON 损坏：%s", entry_id)
        raise PasswordError(500, "密码条目数据损坏", "corrupt") from e
    if not isinstance(payload, dict):
        raise PasswordError(500, "密码条目数据损坏", "corrupt")
    return payload


def list_entries(storage) -> dict:
    key = _session_key()
    items, corrupt = [], 0
    for row in storage.password_entries_all():
        try:
            payload = _read_entry(key, row)
        except PasswordError as e:
            if e.code != "corrupt":
                raise
            corrupt += 1
            log.warning("密码条目无法解密，已跳过：%s", row.get("id"))
            continue
        items.append(_public_entry(str(row["id"]), payload,
                                   int(row.get("created_at") or 0),
                                   int(row.get("updated_at") or 0)))
    return {"items": items, "corrupt": corrupt}


def get_entry(storage, entry_id: str) -> dict:
    key = _session_key()
    row = storage.password_entry_get(entry_id)
    if not row:
        raise PasswordError(404, "条目不存在", "not_found")
    payload = _read_entry(key, row)
    return _public_entry(entry_id, payload, int(row.get("created_at") or 0),
                         int(row.get("updated_at") or 0), include_secret=True)


def reveal_entry(storage, entry_id: str) -> dict:
    key = _session_key()
    row = storage.password_entry_get(entry_id)
    if not row:
        raise PasswordError(404, "条目不存在", "not_found")
    payload = _read_entry(key, row)
    return {"id": entry_id, "password": payload.get("password", "")}


def save_entry(storage, data, entry_id: str = None) -> dict:
    key = _session_key()
    payload = _clean_entry(data)
    if entry_id:
        existing = storage.password_entry_get(entry_id)
        if not existing:
            raise PasswordError(404, "条目不存在", "not_found")
        created_at = int(existing.get("created_at") or _now_ms())
        entry_id = str(existing["id"])
    else:
        entry_id = uuid.uuid4().hex
        created_at = _now_ms()
    now = _now_ms()
    blob = _encrypt(key, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    b"entry:" + entry_id.encode("utf-8"))
    storage.password_entry_upsert(entry_id, blob, created_at, now)
    return _public_entry(entry_id, payload, created_at, now)


def delete_entry(storage, entry_id: str) -> dict:
    _session_key()
    if not storage.password_entry_delete(entry_id):
        raise PasswordError(404, "条目不存在", "not_found")
    log.info("密码条目已删除：%s", entry_id)
    return {"id": entry_id, "deleted": True}


def change_master(storage, current, new) -> dict:
    if not _CRYPTO_OK:
        _no_crypto()
    vault = storage.password_vault_get()
    if not vault:
        raise PasswordError(404, "密码库还没有建立", "no_vault")
    _validate_master(new)
    old_key = _verify_master(vault, current)
    new_salt = os.urandom(_SALT_BYTES)
    new_key = _derive(new, new_salt, KDF)
    now = _now_ms()
    rows = storage.password_entries_all()
    reencrypted = []
    try:
        for row in rows:
            payload = _read_entry(old_key, row)
            blob = _encrypt(new_key, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                            b"entry:" + str(row["id"]).encode("utf-8"))
            reencrypted.append((str(row["id"]), blob, int(row.get("created_at") or now)))
    except PasswordError as e:
        if e.code == "corrupt":
            log.exception("改主密码中止：有条目无法解密")
            raise PasswordError(500, "有条目无法解密，未修改主密码", "corrupt") from e
        raise
    check = _encrypt(new_key, _CHECK_TEXT, b"check")
    with storage.transaction():
        for pid, blob, created_at in reencrypted:
            storage.password_entry_upsert(pid, blob, created_at, now)
        storage.password_vault_set(_b64e(new_salt), json.dumps(KDF), check,
                                   int(vault.get("created_at") or now), now)
    _session_set(new_key)
    log.info("密码库主密码已更换，已重加密 %d 条", len(reencrypted))
    return status(storage)
