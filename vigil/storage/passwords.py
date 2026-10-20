"""密码库存取 Mixin：只碰 SQLite，加密/校验/会话一律在 vigil.passwords。

表里没有任何明文：password_vault 存 salt / KDF 参数 / 校验块，password_entries
只存密文 blob。所有方法走 Storage 的主连接与可重入锁（与其它域同一约定）。
"""
import logging

log = logging.getLogger("vigil.storage.passwords")


class PasswordsStorageMixin:
    # ---------- 密码库元信息（单行） ----------

    def password_vault_get(self) -> dict | None:
        row = self._fetch_one("SELECT * FROM password_vault WHERE id = 1", ())
        return row or None

    def password_vault_set(self, salt: str, kdf: str, check_blob: str,
                           created_at: int, updated_at: int) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO password_vault (id, salt, kdf, check_blob, created_at, updated_at) "
                "VALUES (1, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET salt = excluded.salt, kdf = excluded.kdf, "
                "check_blob = excluded.check_blob, updated_at = excluded.updated_at",
                (salt, kdf, check_blob, created_at, updated_at))
            self._commit()

    # ---------- 条目密文 ----------

    def password_entries_all(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT id, blob, created_at, updated_at FROM password_entries "
                "ORDER BY updated_at DESC, id ASC").fetchall()
        return [dict(r) for r in rows]

    def password_entry_get(self, entry_id: str) -> dict | None:
        row = self._fetch_one(
            "SELECT id, blob, created_at, updated_at FROM password_entries WHERE id = ?",
            (entry_id,))
        return row or None

    def password_entries_count(self) -> int:
        row = self._fetch_one("SELECT COUNT(*) AS n FROM password_entries", ())
        return int(row["n"]) if row else 0

    def password_entry_upsert(self, entry_id: str, blob: str,
                              created_at: int, updated_at: int) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO password_entries (id, blob, created_at, updated_at) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET blob = excluded.blob, "
                "updated_at = excluded.updated_at",
                (entry_id, blob, created_at, updated_at))
            self._commit()

    def password_entry_delete(self, entry_id: str) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM password_entries WHERE id = ?", (entry_id,))
            self._commit()
        return cur.rowcount > 0
