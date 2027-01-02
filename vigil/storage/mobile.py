"""手机伴侣（原生 Android App）设备与幂等存储 Mixin，由 storage.core.Storage 组合。

安全底线：
- device_secret 落库统一走 vigil.secrets.protect（Windows DPAPI 加密）；
- 列表/视图接口绝不返回 secret 或 secret_enc；
- 仅后端鉴权路径传 include_secret=True 解密使用。
"""
from __future__ import annotations

import json
import logging

from .. import secrets
from .util import now_ms

log = logging.getLogger("vigil.storage.mobile")

DEFAULT_DEVICE_PERMISSIONS = {
    "files": True,
    "clipboard": True,
    "ocr": True,
    "records": True,
    "ai": True,
    "remote": False,
    "auto": False,
    "browse": False,
    "totp": False,
}

_IDEMPOTENCY_TTL_MS = 30 * 24 * 3600 * 1000


def _parse_permissions(raw: str | dict | None) -> dict:
    perms = dict(DEFAULT_DEVICE_PERMISSIONS)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw) if raw.strip() else {}
        except ValueError:
            parsed = {}
    elif isinstance(raw, dict):
        parsed = raw
    else:
        parsed = {}
    if isinstance(parsed, dict):
        for k in perms:
            if k in parsed:
                perms[k] = bool(parsed[k])
    return perms


def _public_device(row: dict | None, include_secret: bool = False) -> dict | None:
    if not row:
        return None
    out = {
        "device_id": str(row.get("device_id") or ""),
        "name": str(row.get("name") or ""),
        "model": str(row.get("model") or ""),
        "app_version": str(row.get("app_version") or ""),
        "permissions": _parse_permissions(row.get("permissions_json")),
        "last_ip": str(row.get("last_ip") or ""),
        "last_seen_at": int(row.get("last_seen_at") or 0),
        "created_at": int(row.get("created_at") or 0),
    }
    if include_secret:
        enc = str(row.get("secret_enc") or "")
        out["secret"] = secrets.unprotect(enc) if enc else ""
    return out


class MobileStorageMixin:
    """mobile_devices 与 mobile_idempotency 表存取。"""

    def save_mobile_device(
        self,
        device_id: str,
        name: str,
        secret: str,
        *,
        model: str = "",
        app_version: str = "",
        permissions: dict | None = None,
        ip: str = "",
    ) -> dict:
        did = str(device_id or "").strip()[:64]
        if not did or not secret:
            raise ValueError("device_id 与 secret 不能为空")
        perms = _parse_permissions(permissions)
        enc = secrets.protect(str(secret))
        now = now_ms()
        self._execute(
            "INSERT INTO mobile_devices "
            "(device_id, name, model, app_version, secret_enc, permissions_json, "
            " last_ip, last_seen_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(device_id) DO UPDATE SET "
            "name=excluded.name, model=excluded.model, app_version=excluded.app_version, "
            "secret_enc=excluded.secret_enc, permissions_json=excluded.permissions_json, "
            "last_ip=excluded.last_ip, last_seen_at=excluded.last_seen_at",
            (
                did,
                str(name or "Android 设备")[:80],
                str(model or "")[:80],
                str(app_version or "")[:32],
                enc,
                json.dumps(perms, ensure_ascii=False),
                str(ip or "")[:64],
                now,
                now,
            ),
        )
        return self.get_mobile_device(did, include_secret=False) or {}

    def get_mobile_device(self, device_id: str, *, include_secret: bool = False) -> dict | None:
        row = self._fetch_one(
            "SELECT * FROM mobile_devices WHERE device_id = ?",
            (str(device_id or "").strip(),),
        )
        return _public_device(row, include_secret=include_secret)

    def list_mobile_devices(self) -> list[dict]:
        rows = self._fetch_all(
            "SELECT * FROM mobile_devices ORDER BY last_seen_at DESC, created_at DESC"
        )
        return [d for r in rows if (d := _public_device(r, include_secret=False))]

    def update_mobile_device_permissions(self, device_id: str, patch: dict) -> dict | None:
        cur = self.get_mobile_device(device_id, include_secret=False)
        if not cur:
            return None
        perms = dict(cur["permissions"])
        for k in DEFAULT_DEVICE_PERMISSIONS:
            if k in (patch or {}):
                perms[k] = bool(patch[k])
        self._execute(
            "UPDATE mobile_devices SET permissions_json = ? WHERE device_id = ?",
            (json.dumps(perms, ensure_ascii=False), cur["device_id"]),
        )
        return self.get_mobile_device(cur["device_id"], include_secret=False)

    def touch_mobile_device(self, device_id: str, ip: str = "", app_version: str = "") -> None:
        did = str(device_id or "").strip()
        if not did:
            return
        if app_version:
            self._execute(
                "UPDATE mobile_devices SET last_ip = ?, last_seen_at = ?, app_version = ? "
                "WHERE device_id = ?",
                (str(ip or "")[:64], now_ms(), str(app_version)[:32], did),
            )
        else:
            self._execute(
                "UPDATE mobile_devices SET last_ip = ?, last_seen_at = ? WHERE device_id = ?",
                (str(ip or "")[:64], now_ms(), did),
            )

    def delete_mobile_device(self, device_id: str) -> bool:
        did = str(device_id or "").strip()
        if not did:
            return False
        cur = self._execute("DELETE FROM mobile_devices WHERE device_id = ?", (did,))
        return bool(cur.rowcount)

    # ---------- 离线补传幂等表 ----------

    def get_mobile_idempotent(self, client_id: str) -> dict | None:
        cid = str(client_id or "").strip()[:120]
        if not cid:
            return None
        row = self._fetch_one(
            "SELECT kind, result_json, created_at FROM mobile_idempotency WHERE client_id = ?",
            (cid,),
        )
        if not row:
            return None
        try:
            data = json.loads(row.get("result_json") or "{}")
        except ValueError:
            data = {}
        return {"kind": row.get("kind") or "", "result": data}

    def save_mobile_idempotent(self, client_id: str, kind: str, result: dict) -> None:
        cid = str(client_id or "").strip()[:120]
        if not cid:
            return
        now = now_ms()
        self._execute(
            "INSERT OR IGNORE INTO mobile_idempotency (client_id, kind, result_json, created_at) "
            "VALUES (?, ?, ?, ?)",
            (cid, str(kind or "")[:32], json.dumps(result or {}, ensure_ascii=False), now),
        )
        # 惰性清理超过 30 天的幂等键
        self._execute(
            "DELETE FROM mobile_idempotency WHERE created_at < ?",
            (now - _IDEMPOTENCY_TTL_MS,),
        )
