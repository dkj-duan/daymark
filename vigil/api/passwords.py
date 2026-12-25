"""密码库 API：状态 / 建库 / 解锁 / 锁定 / 条目 CRUD / 查看密码 / 改主密码。

入参只做搬运与错误翻译；加密、校验、会话与空闲锁定都在 `vigil.passwords`。
本组接口在 `app.py` 还有一道**仅本机回环**的守卫（即使开了局域网访问也不放行）。
"""
from .common import ApiError
from .. import passwords as pw


class PasswordsApiMixin:
    def _pw(self, fn, *args, **kwargs):
        try:
            return fn(self.storage, *args, **kwargs)
        except pw.PasswordError as e:
            raise ApiError(e.status, e.message) from e

    def passwords_status(self, match, query, body):
        return 200, {"ok": True, **pw.status(self.storage)}

    def passwords_setup(self, match, query, body):
        master = (body or {}).get("master")
        return 200, {"ok": True, **self._pw(pw.setup, master)}

    def passwords_unlock(self, match, query, body):
        master = (body or {}).get("master")
        return 200, {"ok": True, **self._pw(pw.unlock, master)}

    def passwords_lock(self, match, query, body):
        pw.lock()
        return 200, {"ok": True, "locked": True}

    def passwords_items(self, match, query, body):
        return 200, {"ok": True, **self._pw(pw.list_entries)}

    def passwords_item_get(self, match, query, body):
        return 200, {"ok": True, "item": self._pw(pw.get_entry, match.group(1))}

    def passwords_item_reveal(self, match, query, body):
        return 200, {"ok": True, **self._pw(pw.reveal_entry, match.group(1))}

    def passwords_item_totp(self, match, query, body):
        return 200, {"ok": True, **self._pw(pw.totp_entry, match.group(1))}

    def passwords_item_favorite(self, match, query, body):
        fav = (body or {}).get("favorite") if isinstance(body, dict) and "favorite" in body else None
        item = self._pw(pw.toggle_favorite, match.group(1), fav)
        return 200, {"ok": True, "item": item}

    def passwords_item_create(self, match, query, body):
        item = self._pw(pw.save_entry, body)
        return 200, {"ok": True, "item": item}

    def passwords_item_update(self, match, query, body):
        item = self._pw(pw.save_entry, body, entry_id=match.group(1))
        return 200, {"ok": True, "item": item}

    def passwords_item_delete(self, match, query, body):
        return 200, {"ok": True, **self._pw(pw.delete_entry, match.group(1))}

    def passwords_change_master(self, match, query, body):
        body = body or {}
        status = self._pw(pw.change_master, body.get("current"), body.get("new"))
        return 200, {"ok": True, **status}

    def passwords_health(self, match, query, body):
        return 200, {"ok": True, **self._pw(pw.health_check)}

    def passwords_import_csv(self, match, query, body):
        text = (body or {}).get("csv") or ""
        return 200, {"ok": True, **self._pw(pw.import_csv, text)}

    def passwords_export_encrypted(self, match, query, body):
        return 200, {"ok": True, **self._pw(pw.export_encrypted)}

    def passwords_import_encrypted(self, match, query, body):
        body = body or {}
        return 200, {"ok": True, **self._pw(pw.import_encrypted, body.get("backup"), body.get("master"))}

    def passwords_clipboard_copy(self, match, query, body):
        body = body or {}
        return 200, {"ok": True, **self._pw(
            pw.copy_secret_to_clipboard,
            entry_id=str(body.get("id") or ""),
            kind=str(body.get("kind") or "password"),
            text=body.get("text") if "text" in body else None,
            clear_sec=body.get("clear_sec", 30),
        )}

    def passwords_clipboard_clear(self, match, query, body):
        body = body or {}
        force = bool(body.get("force", True))
        return 200, {"ok": True, **pw.clear_secret_clipboard(force=force)}

    def passwords_clipboard_cancel(self, match, query, body):
        return 200, {"ok": True, **pw.cancel_secret_clipboard_clear()}
