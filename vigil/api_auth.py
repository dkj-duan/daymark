"""登录与会话。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import traceback

from .api_common import (
    ApiError,
    MONITOR_TYPES,
    HTTP_METHODS,
    RANGES,
    SESSION_TTL_MS,
    SEVERITY as _SEVERITY,
    _clamp,
    _clamp_int,
)
from .checker import check, parse_headers, split_host_port
from .storage import now_ms


class AuthApiMixin:

    # ---------- 密码 ----------

    def _set_password(self, password: str):
        salt = secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                     bytes.fromhex(salt), 200_000).hex()
        self.storage.set_setting("ui_password_hash", digest)
        self.storage.set_setting("ui_salt", salt)
        # 改密后旧 Cookie 必须失效，否则 30 天 TTL 内仍可进入
        try:
            self.sessions.clear()
        except Exception:
            pass

    def verify_password(self, password: str) -> bool:
        digest = self.storage.get_setting("ui_password_hash")
        salt = self.storage.get_setting("ui_salt")
        if not digest or not salt:
            return False
        calc = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                   bytes.fromhex(salt), 200_000).hex()
        return secrets.compare_digest(calc, digest)

    def session_touch(self, token: str) -> bool:
        """校验会话并顺延有效期：常用的人永远不会被踢，长期不用的才需要重登。"""
        from .storage import now_ms
        seen = self.sessions.get(token)
        if seen is None or now_ms() - seen > SESSION_TTL_MS:
            self.sessions.pop(token, None)
            return False
        self.sessions[token] = now_ms()
        if len(self.sessions) > 50:      # 顺手清掉过期项，避免无限增长
            self.sessions = {k: v for k, v in self.sessions.items()
                             if now_ms() - v <= SESSION_TTL_MS}
        return True

    def login(self, match, query, body):
        password = str(body.get("password") or "")
        if not self.verify_password(password):
            raise ApiError(401, "密码错误")
        token = secrets.token_urlsafe(32)
        from .storage import now_ms
        self.sessions[token] = now_ms()
        return 200, {"token": token}
