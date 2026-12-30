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
import hmac
import json
import logging
import os
import struct
import threading
import time
import urllib.parse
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
MAX_TOTP = 512
MAX_FIELDS = 20
MAX_FIELD_LABEL = 60
MAX_FIELD_VALUE = 2000

_CHECK_TEXT = b"vigil-password-vault-v1"
_SALT_BYTES = 16

# 解锁会话：key 只在内存；last 用于空闲锁定。单用户，进程级一把锁。
_SESSION = {"key": None, "last": 0.0}
_SESSION_LOCK = threading.Lock()

# 敏感剪贴板定时清空状态（原生 Win32 EmptyClipboard，不受窗口失焦或页面切换影响）
_CLIP_LOCK = threading.Lock()
_CLIP_STATE = {"timer": None, "seq": 0}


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


def _parse_totp_spec(raw: str) -> dict | None:
    """解析 Base32 密钥或 otpauth://totp/... URI；空串返回 None，非法抛 PasswordError。"""
    text = str(raw or "").strip()
    if not text:
        return None
    secret = text
    period = 30
    digits = 6
    algo = "sha1"
    if text.lower().startswith("otpauth://"):
        parsed = urllib.parse.urlparse(text)
        qs = urllib.parse.parse_qs(parsed.query)
        secret = (qs.get("secret") or [""])[0].strip()
        try:
            period = max(10, min(120, int((qs.get("period") or ["30"])[0])))
            digits = int((qs.get("digits") or ["6"])[0])
            if digits not in (6, 7, 8):
                digits = 6
        except (TypeError, ValueError):
            period, digits = 30, 6
        a = str((qs.get("algorithm") or ["SHA1"])[0]).strip().lower()
        if a in ("sha1", "sha256", "sha512"):
            algo = a
    cleaned = "".join(secret.replace("-", "").split()).upper()
    if not cleaned:
        raise PasswordError(400, "两步验证密钥（TOTP）不能为空", "invalid")
    pad = (-len(cleaned)) % 8
    try:
        key_bytes = base64.b32decode(cleaned + "=" * pad, casefold=True)
    except (binascii.Error, ValueError) as e:
        raise PasswordError(
            400, "两步验证密钥格式不正确，请粘贴 Base32 密钥或 otpauth:// 链接", "invalid"
        ) from e
    if len(key_bytes) < 4:
        raise PasswordError(400, "两步验证密钥长度过短", "invalid")
    return {"key": key_bytes, "period": period, "digits": digits, "algo": algo}


def _generate_totp(raw: str, at_time: float = None) -> dict:
    """RFC 6238 TOTP 动态验证码（纯标准库实现）。"""
    spec = _parse_totp_spec(raw)
    if not spec:
        raise PasswordError(400, "该条目未配置两步验证密钥", "no_totp")
    now = time.time() if at_time is None else float(at_time)
    period = spec["period"]
    counter = int(now // period)
    remaining = max(1, period - int(now % period))
    digest_mod = {"sha1": hashlib.sha1, "sha256": hashlib.sha256, "sha512": hashlib.sha512}[spec["algo"]]
    mac = hmac.new(spec["key"], struct.pack(">Q", counter), digest_mod).digest()
    offset = mac[-1] & 0x0F
    binary = struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF
    code = str(binary % (10 ** spec["digits"])).zfill(spec["digits"])
    return {"code": code, "period": period, "remaining": remaining, "digits": spec["digits"]}


def _clean_fields(raw) -> list[dict]:
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw[:MAX_FIELDS]:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()[:MAX_FIELD_LABEL]
        value = str(item.get("value") or "")[:MAX_FIELD_VALUE]
        if not label and not value.strip():
            continue
        out.append({
            "label": label or "字段",
            "value": value,
            "secret": bool(item.get("secret")),
        })
    return out


def _password_strength(pw_text: str) -> str:
    s = str(pw_text or "")
    if not s:
        return "weak"
    reasons = _is_weak_password(s)
    if "常见弱口令" in reasons or len(s) < 8:
        return "weak"
    kinds = sum([
        any(c.islower() for c in s),
        any(c.isupper() for c in s),
        any(c.isdigit() for c in s),
        any(not c.isalnum() for c in s),
    ])
    score = 0
    if len(s) >= 8:
        score += 1
    if len(s) >= 12:
        score += 1
    if len(s) >= 16:
        score += 1
    score += max(0, kinds - 1)
    if score <= 2:
        return "weak"
    if score == 3:
        return "fair"
    if score <= 4:
        return "good"
    return "strong"


def _clean_entry(data) -> dict:
    if not isinstance(data, dict):
        raise PasswordError(400, "条目格式不正确", "invalid")
    title = str(data.get("title") or "").strip()
    password = str(data.get("password") or "")
    username = str(data.get("username") or "").strip()
    url = str(data.get("url") or "").strip()
    notes = str(data.get("notes") or "")
    totp = str(data.get("totp") or "").strip()
    if not title:
        raise PasswordError(400, "请填写标题", "invalid")
    if not password:
        raise PasswordError(400, "请填写密码", "invalid")
    for value, limit, label in (
            (title, MAX_TITLE, "标题"), (username, MAX_USERNAME, "账号"),
            (url, MAX_URL, "网址"), (notes, MAX_NOTES, "备注"),
            (password, MAX_PASSWORD, "密码"), (totp, MAX_TOTP, "两步验证密钥")):
        if len(value) > limit:
            raise PasswordError(400, f"{label}过长（最多 {limit} 字）", "invalid")
    if totp:
        _parse_totp_spec(totp)
    return {
        "title": title, "username": username, "password": password,
        "url": url, "notes": notes, "tags": _clean_tags(data.get("tags")),
        "favorite": bool(data.get("favorite")),
        "totp": totp,
        "fields": _clean_fields(data.get("fields")),
    }


def _public_entry(entry_id: str, payload: dict, created_at: int,
                  updated_at: int, include_secret: bool = False) -> dict:
    fields = _clean_fields(payload.get("fields"))
    item = {
        "id": entry_id,
        "title": payload.get("title", ""),
        "username": payload.get("username", ""),
        "url": payload.get("url", ""),
        "tags": payload.get("tags", []),
        "favorite": bool(payload.get("favorite")),
        "has_password": bool(payload.get("password")),
        "has_notes": bool(payload.get("notes")),
        "has_totp": bool(payload.get("totp")),
        "field_count": len(fields),
        "strength": _password_strength(payload.get("password", "")),
        "created_at": created_at,
        "updated_at": updated_at,
    }
    if include_secret:
        item["password"] = payload.get("password", "")
        item["notes"] = payload.get("notes", "")
        item["totp"] = payload.get("totp", "")
        item["fields"] = fields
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


def totp_entry(storage, entry_id: str) -> dict:
    """按需计算条目的当前 TOTP 动态码，不向前端暴露原始种子。"""
    key = _session_key()
    row = storage.password_entry_get(entry_id)
    if not row:
        raise PasswordError(404, "条目不存在", "not_found")
    payload = _read_entry(key, row)
    return {"id": entry_id, **_generate_totp(payload.get("totp") or "")}


def copy_secret_to_clipboard(storage, *, entry_id: str = "", kind: str = "password",
                             text: str = None, clear_sec: int = 30) -> dict:
    """将密码 / 动态码 / 敏感字段直接写入系统剪贴板并启动后台定时清空。

    - 排除日迹自身剪贴板历史与 Windows Win+V 历史；
    - 后台 threading.Timer 到点调用 Win32 EmptyClipboard（不受 WebView2 失焦/无手势限制）；
    - 若用户在倒计时期间已复制其他内容，通过序号比对自动跳过，不误删新内容。
    """
    _session_key()
    secret = ""
    if entry_id:
        if kind == "totp":
            secret = totp_entry(storage, entry_id).get("code") or ""
        else:
            secret = reveal_entry(storage, entry_id).get("password") or ""
    elif text is not None:
        secret = str(text)
    if not secret:
        raise PasswordError(400, "没有可复制的内容", "empty")

    sec = max(5, min(300, int(clear_sec or 30)))
    from . import clipboard as clip_mod
    ok, seq = clip_mod.write_secret_text(secret)
    if not ok:
        return {"native": False, "copied": False, "clear_sec": sec}

    def _auto_clear(expected_seq: int):
        cleared, skipped = clip_mod.clear_clipboard(expected_seq=expected_seq)
        with _CLIP_LOCK:
            if _CLIP_STATE["seq"] == expected_seq:
                _CLIP_STATE["timer"] = None
                _CLIP_STATE["seq"] = 0
        if cleared:
            log.info("敏感剪贴板已到时自动清空")
        elif skipped:
            log.debug("剪贴板内容已变更，跳过自动清空")

    with _CLIP_LOCK:
        old_timer = _CLIP_STATE["timer"]
        if old_timer is not None:
            old_timer.cancel()
        timer = threading.Timer(sec, _auto_clear, args=(seq,))
        timer.daemon = True
        _CLIP_STATE["timer"] = timer
        _CLIP_STATE["seq"] = seq
        timer.start()
    return {"native": True, "copied": True, "clear_sec": sec}


def clear_secret_clipboard(force: bool = True) -> dict:
    """立即清空敏感剪贴板并取消挂起的定时任务。"""
    from . import clipboard as clip_mod
    with _CLIP_LOCK:
        old_timer = _CLIP_STATE["timer"]
        seq = _CLIP_STATE["seq"]
        if old_timer is not None:
            old_timer.cancel()
        _CLIP_STATE["timer"] = None
        _CLIP_STATE["seq"] = 0
    cleared, skipped = clip_mod.clear_clipboard(expected_seq=0 if force else seq)
    return {"cleared": cleared, "skipped": skipped}


def cancel_secret_clipboard_clear() -> dict:
    """取消挂起的定时清空任务（用户选择保留剪贴板内容）。"""
    with _CLIP_LOCK:
        old_timer = _CLIP_STATE["timer"]
        if old_timer is not None:
            old_timer.cancel()
        _CLIP_STATE["timer"] = None
        _CLIP_STATE["seq"] = 0
    return {"cancelled": True}


def toggle_favorite(storage, entry_id: str, favorite=None) -> dict:
    """切换条目收藏状态（无需前端回传密码明文）。"""
    key = _session_key()
    row = storage.password_entry_get(entry_id)
    if not row:
        raise PasswordError(404, "条目不存在", "not_found")
    payload = _read_entry(key, row)
    payload["favorite"] = (not bool(payload.get("favorite"))) if favorite is None else bool(favorite)
    created_at = int(row.get("created_at") or _now_ms())
    now = _now_ms()
    blob = _encrypt(key, json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    b"entry:" + str(row["id"]).encode("utf-8"))
    storage.password_entry_upsert(str(row["id"]), blob, created_at, now)
    return _public_entry(str(row["id"]), payload, created_at, now)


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


def search_meta(storage, q: str, limit: int = 5) -> list[dict]:
    """全局搜索仅在已解锁时匹配标题/账号/网址/标签，绝不返回密码或备注。"""
    key_bytes = None
    now = time.monotonic()
    with _SESSION_LOCK:
        if _SESSION["key"] is not None and now - _SESSION["last"] <= IDLE_SEC:
            key_bytes = _SESSION["key"]
    if key_bytes is None:
        return []
    needle = str(q or "").strip().lower()
    if not needle:
        return []
    hits = []
    for row in storage.password_entries_all():
        try:
            payload = _read_entry(key_bytes, row)
        except PasswordError:
            continue
        hay = " ".join([
            str(payload.get("title") or ""),
            str(payload.get("username") or ""),
            str(payload.get("url") or ""),
            " ".join(payload.get("tags") or []),
        ]).lower()
        if needle in hay:
            hits.append({
                "id": str(row["id"]),
                "title": payload.get("title", ""),
                "username": payload.get("username", ""),
                "url": payload.get("url", ""),
                "tags": payload.get("tags", []),
                "has_totp": bool(payload.get("totp")),
            })
            if len(hits) >= max(1, int(limit)):
                break
    return hits


def _is_weak_password(pw_text: str) -> list[str]:
    reasons = []
    s = str(pw_text or "")
    if len(s) < 10:
        reasons.append("长度不足 10 位")
    kinds = sum([
        any(c.islower() for c in s),
        any(c.isupper() for c in s),
        any(c.isdigit() for c in s),
        any(not c.isalnum() for c in s),
    ])
    if kinds <= 2:
        reasons.append("字符种类单一")
    low = s.lower()
    if low in ("123456", "12345678", "password", "qwerty", "admin", "abc123", "111111", "000000"):
        reasons.append("常见弱口令")
    return reasons


def health_check(storage) -> dict:
    """本地安全体检：弱密码 / 复用密码（按 SHA-256 指纹归并，不泄露明文）/ 超 180 天未更新。"""
    key = _session_key()
    now = _now_ms()
    stale_ms = 180 * 24 * 3600 * 1000
    weak = []
    old = []
    by_fp = {}
    total = 0
    for row in storage.password_entries_all():
        try:
            payload = _read_entry(key, row)
        except PasswordError as e:
            if e.code != "corrupt":
                raise
            continue
        total += 1
        eid = str(row["id"])
        title = payload.get("title", "")
        username = payload.get("username", "")
        secret = str(payload.get("password") or "")
        updated_at = int(row.get("updated_at") or 0)
        reasons = _is_weak_password(secret)
        if reasons:
            weak.append({"id": eid, "title": title, "username": username, "reasons": reasons})
        if updated_at and now - updated_at > stale_ms:
            old.append({"id": eid, "title": title, "username": username,
                        "days": int((now - updated_at) // (24 * 3600 * 1000))})
        if secret:
            fp = hashlib.sha256(secret.encode("utf-8")).hexdigest()
            by_fp.setdefault(fp, []).append({"id": eid, "title": title, "username": username})
    reused = [group for group in by_fp.values() if len(group) > 1]
    reused_count = sum(len(g) for g in reused)
    weak_ids = {item["id"] for item in weak}
    old_ids = {item["id"] for item in old}
    reused_ids = {g["id"] for group in reused for g in group}
    ssh_refs = {}
    if hasattr(storage, "list_ssh_vault_refs"):
        try:
            ssh_refs = storage.list_ssh_vault_refs() or {}
        except Exception as exc:
            log.warning("读取 SSH 密码库关联失败：%s", exc)
    ssh_linked = []
    if ssh_refs:
        title_by_id = {}
        for row in storage.password_entries_all():
            eid = str(row["id"])
            if eid in ssh_refs:
                try:
                    p = _read_entry(key, row)
                    title_by_id[eid] = str(p.get("title") or "")
                except PasswordError:
                    title_by_id[eid] = "(已损坏)"
        for eid, hosts in ssh_refs.items():
            ssh_linked.append({
                "id": eid,
                "title": title_by_id.get(eid) or "(未找到条目)",
                "missing": eid not in title_by_id,
                "hosts": hosts,
                "weak": eid in weak_ids,
                "reused": eid in reused_ids,
                "old": eid in old_ids,
            })
    if total == 0:
        score = 100
    else:
        penalty = (len(weak) * 18 + reused_count * 12 + len(old) * 5) / max(1, total)
        score = max(0, min(100, round(100 - penalty * 2)))
    return {
        "total": total,
        "score": score,
        "weak": weak,
        "reused": reused,
        "old": old,
        "ssh_linked": ssh_linked,
        "ssh_linked_count": len(ssh_linked),
    }


def import_csv(storage, csv_text: str) -> dict:
    """兼容导入 Chrome / Edge / Bitwarden CSV；解析后即刻加密入库，不落盘明文。"""
    import csv
    import io
    key = _session_key()
    if not isinstance(csv_text, str) or not csv_text.strip():
        raise PasswordError(400, "请提供非空的 CSV 内容", "invalid")
    if len(csv_text) > 5 * 1024 * 1024:
        raise PasswordError(400, "CSV 文件过大（上限 5MB）", "invalid")
    reader = csv.DictReader(io.StringIO(csv_text.lstrip("\ufeff")))
    if not reader.fieldnames:
        raise PasswordError(400, "CSV 缺少表头", "invalid")
    norm_fields = {f.strip().lower(): f for f in reader.fieldnames if f}

    def pick(row, *names):
        for n in names:
            col = norm_fields.get(n)
            if col and row.get(col) is not None:
                return str(row.get(col)).strip()
        return ""

    existing_keys = set()
    for row in storage.password_entries_all():
        try:
            p = _read_entry(key, row)
            existing_keys.add((
                str(p.get("title") or "").lower(),
                str(p.get("username") or "").lower(),
                str(p.get("url") or "").lower(),
            ))
        except PasswordError:
            continue

    imported = skipped = 0
    for row in reader:
        title = pick(row, "name", "title", "site", "login_name")
        url = pick(row, "url", "login_uri", "website", "uri")
        username = pick(row, "username", "login_username", "user", "account")
        password = pick(row, "password", "login_password")
        notes = pick(row, "note", "notes")
        if not title and url:
            title = url.split("//")[-1].split("/")[0][:MAX_TITLE]
        if not title or not password:
            skipped += 1
            continue
        dedupe = (title.lower(), username.lower(), url.lower())
        if dedupe in existing_keys:
            skipped += 1
            continue
        try:
            save_entry(storage, {
                "title": title[:MAX_TITLE],
                "username": username[:MAX_USERNAME],
                "password": password[:MAX_PASSWORD],
                "url": url[:MAX_URL],
                "notes": notes[:MAX_NOTES],
                "tags": ["导入"],
            })
            existing_keys.add(dedupe)
            imported += 1
        except PasswordError:
            skipped += 1
    log.info("密码库 CSV 导入完成：新增 %d 条，跳过 %d 条", imported, skipped)
    return {"imported": imported, "skipped": skipped}


def export_encrypted(storage) -> dict:
    """导出加密备份（仅密文 blob 与元信息，绝不包含明文密码或主密码）。"""
    _session_key()
    vault = storage.password_vault_get()
    if not vault:
        raise PasswordError(404, "密码库还没有建立", "no_vault")
    rows = storage.password_entries_all()
    return {
        "format": "daymark-vault-encrypted-v1",
        "exported_at": _now_ms(),
        "vault": {
            "salt": vault.get("salt"),
            "kdf": vault.get("kdf"),
            "check_blob": vault.get("check_blob"),
        },
        "entries": [
            {
                "id": str(r["id"]),
                "blob": r["blob"],
                "created_at": int(r.get("created_at") or 0),
                "updated_at": int(r.get("updated_at") or 0),
            }
            for r in rows
        ],
    }


def import_encrypted(storage, backup, master: str) -> dict:
    """从加密备份 JSON 解密并用当前会话密钥重加密合并入库（自动去重）。"""
    cur_key = _session_key()
    if isinstance(backup, str):
        try:
            backup = json.loads(backup)
        except ValueError as e:
            raise PasswordError(400, "备份文件不是有效的 JSON", "invalid") from e
    if not isinstance(backup, dict) or backup.get("format") != "daymark-vault-encrypted-v1":
        raise PasswordError(400, "不支持的加密备份格式", "invalid")
    bv = backup.get("vault")
    entries = backup.get("entries")
    if not isinstance(bv, dict) or not isinstance(entries, list):
        raise PasswordError(400, "加密备份内容不完整", "invalid")
    backup_key = _verify_master(bv, master)

    existing_keys = set()
    for row in storage.password_entries_all():
        try:
            p = _read_entry(cur_key, row)
            existing_keys.add((
                str(p.get("title") or "").lower(),
                str(p.get("username") or "").lower(),
                str(p.get("url") or "").lower(),
            ))
        except PasswordError:
            continue

    imported = skipped = corrupt = 0
    for row in entries:
        if not isinstance(row, dict):
            corrupt += 1
            continue
        try:
            payload = _read_entry(backup_key, row)
        except PasswordError:
            corrupt += 1
            continue
        dedupe = (
            str(payload.get("title") or "").strip().lower(),
            str(payload.get("username") or "").strip().lower(),
            str(payload.get("url") or "").strip().lower(),
        )
        if dedupe in existing_keys:
            skipped += 1
            continue
        try:
            save_entry(storage, payload)
            existing_keys.add(dedupe)
            imported += 1
        except PasswordError:
            skipped += 1
    log.info("密码库加密备份导入完成：新增 %d 条，跳过 %d 条，损坏 %d 条", imported, skipped, corrupt)
    return {"imported": imported, "skipped": skipped, "corrupt": corrupt}
