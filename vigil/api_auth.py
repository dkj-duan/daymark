"""登录与会话。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import hashlib
import secrets
import time

from .api_common import (
    ApiError,
    SESSION_TTL_MS,
)

# 登录失败退避：连续失败**超过** LOGIN_FAIL_FREE 次（即第 4 次失败）起开始
# 延迟，之后每次失败按 1s/2s/4s… 指数拉长，封顶 30 秒；登录成功即清零。
# 计数是**全局**的（不区分来源 IP）——本工具定位单机自用，会话门通常只有
# 一个用户；换来的是不必把客户端地址从 HTTP 层一路传进 Api。只防在线爆破，
# 不做持久封禁，进程重启即失效。
LOGIN_FAIL_FREE = 3
LOGIN_BACKOFF_BASE_MS = 1000
LOGIN_BACKOFF_MAX_MS = 30_000


class AuthApiMixin:

    # ---------- 密码 ----------

    def _set_password(self, password: str):
        salt = secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                     bytes.fromhex(salt), 200_000).hex()
        self.storage.set_setting("ui_password_hash", digest)
        self.storage.set_setting("ui_salt", salt)
        # 改密后旧 Cookie 必须失效，否则 30 天 TTL 内仍可进入
        self._clear_sessions()

    def _clear_sessions(self):
        """清空所有会话（改密/取消密码时用）。持锁，避免与 session_touch 抢。"""
        with self._session_lock:
            self.sessions.clear()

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
        now = now_ms()
        with self._session_lock:
            seen = self.sessions.get(token)
            if seen is None or now - seen > SESSION_TTL_MS:
                self.sessions.pop(token, None)
                return False
            self.sessions[token] = now
            if len(self.sessions) > 50:      # 顺手清掉过期项，避免无限增长
                # 就地删除，不整体重建 dict——其它线程可能正持有它的引用
                for k in [k for k, v in self.sessions.items()
                          if now - v > SESSION_TTL_MS]:
                    self.sessions.pop(k, None)
            return True

    # ---------- 登录退避 ----------

    def _login_wait_ms(self) -> int:
        """距允许再次尝试登录还需等待的毫秒数；0 表示可以试。

        只看 until（由 _login_failed 在失败超标时推进），不看计数——
        这样"是否退避"只有一个判据，不会出现计数与时间窗打架的情况。
        """
        with self._login_lock:
            return max(0, int(self._login_state["until"] - time.time() * 1000))

    def _login_failed(self):
        with self._login_lock:
            st = self._login_state
            st["fails"] += 1
            over = st["fails"] - LOGIN_FAIL_FREE
            if over > 0:
                delay = min(LOGIN_BACKOFF_MAX_MS,
                            LOGIN_BACKOFF_BASE_MS * (2 ** (over - 1)))
                st["until"] = time.time() * 1000 + delay

    def _login_succeeded(self):
        with self._login_lock:
            self._login_state = {"fails": 0, "until": 0.0}

    def login(self, match, query, body):
        from .storage import now_ms
        wait = self._login_wait_ms()
        if wait > 0:
            raise ApiError(429, f"密码错误次数过多，请 {max(1, wait // 1000)} 秒后再试")
        password = str(body.get("password") or "")
        if not self.verify_password(password):
            self._login_failed()
            raise ApiError(401, "密码错误")
        self._login_succeeded()
        token = secrets.token_urlsafe(32)
        with self._session_lock:
            self.sessions[token] = now_ms()
        return 200, {"token": token}
