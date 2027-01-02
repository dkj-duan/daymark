"""手机伴侣协议鉴权、防重放、配对码与流式上传票据。

设计原则：
- 纯逻辑、无 HTTP 框架耦合，便于单元测试与后续扩展（如 V2 SSE / V3 2FA）；
- 规范串严格按线上传输路径拼接：`METHOD\\nRAW_PATH\\nTS\\nNONCE\\nBODY_SHA256`，
  与 Android 端 OkHttp `Signer.kt` 逐字节一致。
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from dataclasses import dataclass

PROTOCOL_VERSION = 1
TIMESTAMP_SKEW_SEC = 120
NONCE_TTL_SEC = 300
MAX_NONCE_CACHE = 4096
PAIR_DEFAULT_TTL_SEC = 180
PAIR_MAX_FAILS = 8
UPLOAD_TICKET_TTL_SEC = 600


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data or b"").hexdigest()


def canonical_string(
    method: str,
    raw_path: str,
    ts: str | int,
    nonce: str,
    body_sha256: str,
) -> str:
    return f"{str(method).upper()}\n{raw_path}\n{ts}\n{nonce}\n{body_sha256.lower()}"


def sign_request(
    secret: str,
    method: str,
    raw_path: str,
    ts: str | int,
    nonce: str,
    body_sha256: str,
) -> str:
    msg = canonical_string(method, raw_path, ts, nonce, body_sha256).encode("utf-8")
    return hmac.new(str(secret).encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_signature(
    secret: str,
    method: str,
    raw_path: str,
    ts: str | int,
    nonce: str,
    body_sha256: str,
    signature: str,
) -> bool:
    if not secret or not signature:
        return False
    expected = sign_request(secret, method, raw_path, ts, nonce, body_sha256)
    return hmac.compare_digest(expected, str(signature).strip().lower())


class NonceCache:
    """线程安全的短期 Nonce 防重放缓存（有界容量，防内存增长）。"""

    def __init__(self, ttl_sec: int = NONCE_TTL_SEC, max_size: int = MAX_NONCE_CACHE):
        self._ttl = max(30, int(ttl_sec))
        self._max = max(256, int(max_size))
        self._lock = threading.Lock()
        self._seen: dict[str, float] = {}

    def check_and_store(self, device_id: str, nonce: str, now: float | None = None) -> bool:
        """首次见到返回 True 并记录；重放或非法返回 False。"""
        clean = str(nonce or "").strip()
        if not (8 <= len(clean) <= 64):
            return False
        ts = time.time() if now is None else float(now)
        key = f"{device_id}:{clean}"
        with self._lock:
            self._prune_locked(ts)
            if key in self._seen:
                return False
            self._seen[key] = ts + self._ttl
            return True

    def _prune_locked(self, now: float) -> None:
        if len(self._seen) < self._max // 2:
            expired = [k for k, exp in self._seen.items() if exp <= now]
            for k in expired:
                self._seen.pop(k, None)
            return
        # 超过半容量时统一清理过期项，仍超上限则按最早到期淘汰
        self._seen = {k: exp for k, exp in self._seen.items() if exp > now}
        if len(self._seen) >= self._max:
            drop = sorted(self._seen.items(), key=lambda kv: kv[1])[: len(self._seen) - self._max + 64]
            for k, _ in drop:
                self._seen.pop(k, None)


@dataclass
class PairSession:
    code: str
    expires_at: float
    host_ip: str
    fails: int = 0


class PairingManager:
    """一次性 6 位数字配对码管理（有效期 3 分钟，防暴力试错，用后即焚）。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: PairSession | None = None

    def start(self, host_ip: str = "", ttl_sec: int = PAIR_DEFAULT_TTL_SEC) -> PairSession:
        ttl = max(30, min(600, int(ttl_sec or PAIR_DEFAULT_TTL_SEC)))
        code = f"{secrets.randbelow(900000) + 100000:06d}"
        session = PairSession(
            code=code,
            expires_at=time.time() + ttl,
            host_ip=str(host_ip or "").strip(),
            fails=0,
        )
        with self._lock:
            self._active = session
        return session

    def cancel(self) -> None:
        with self._lock:
            self._active = None

    def current(self) -> PairSession | None:
        with self._lock:
            if self._active is None:
                return None
            if time.time() > self._active.expires_at:
                self._active = None
                return None
            return PairSession(
                code=self._active.code,
                expires_at=self._active.expires_at,
                host_ip=self._active.host_ip,
                fails=self._active.fails,
            )

    def consume(self, submitted_code: str) -> tuple[bool, str, str]:
        """校验并消费配对码。返回 (ok, error_code, error_message)。"""
        clean = str(submitted_code or "").strip()
        with self._lock:
            sess = self._active
            if sess is None:
                return False, "PAIR_NOT_ACTIVE", "电脑端当前未开启配对，请在电脑端「手机传文件 → App 永久配对」点击「添加手机设备」或「刷新配对码」"
            if time.time() > sess.expires_at:
                self._active = None
                return False, "PAIR_EXPIRED", "配对码已过期，请在电脑端重新生成"
            if not clean or not hmac.compare_digest(clean, sess.code):
                sess.fails += 1
                if sess.fails >= PAIR_MAX_FAILS:
                    self._active = None
                    return False, "PAIR_LOCKED", "配对码错误次数过多，已自动作废，请在电脑端重新生成"
                return False, "PAIR_INVALID", "配对码不正确，请核对电脑端显示的 6 位数字"
            self._active = None
            return True, "", ""

    def restore(self, session: PairSession | None) -> None:
        """配对码消费后入库失败时归还未过期会话，避免设备没建上码却先作废。"""
        if session is None:
            return
        with self._lock:
            if self._active is None and session.expires_at > time.time():
                self._active = PairSession(
                    code=session.code,
                    expires_at=session.expires_at,
                    host_ip=session.host_ip,
                    fails=session.fails,
                )


@dataclass
class UploadTicket:
    ticket: str
    device_id: str
    next_action: str
    source: str
    expires_at: float
    batch_id: str = ""
    batch_total: int = 1


class UploadTicketStore:
    """大文件流式上传一次性短时票据（避免整文件载入内存算 SHA-256）。"""

    def __init__(self, ttl_sec: int = UPLOAD_TICKET_TTL_SEC) -> None:
        self._ttl = max(60, int(ttl_sec))
        self._lock = threading.Lock()
        self._tickets: dict[str, UploadTicket] = {}

    def issue(
        self,
        device_id: str,
        *,
        next_action: str = "inbox",
        source: str = "app",
        batch_id: str = "",
        batch_total: int = 1,
    ) -> UploadTicket:
        tok = secrets.token_urlsafe(24)
        item = UploadTicket(
            ticket=tok,
            device_id=device_id,
            next_action=str(next_action or "inbox")[:32],
            source=str(source or "app")[:32],
            expires_at=time.time() + self._ttl,
            batch_id=str(batch_id or "").strip()[:48],
            batch_total=max(1, min(100, int(batch_total or 1))),
        )
        with self._lock:
            self._prune_locked()
            self._tickets[tok] = item
        return item

    def pop(self, ticket: str) -> UploadTicket | None:
        tok = str(ticket or "").strip()
        if not tok:
            return None
        with self._lock:
            self._prune_locked()
            item = self._tickets.pop(tok, None)
            if item and time.time() <= item.expires_at:
                return item
            return None

    def revoke_device(self, device_id: str) -> None:
        did = str(device_id or "").strip()
        if not did:
            return
        with self._lock:
            self._tickets = {
                k: v for k, v in self._tickets.items() if v.device_id != did
            }

    def _prune_locked(self) -> None:
        now = time.time()
        self._tickets = {k: v for k, v in self._tickets.items() if v.expires_at > now}
