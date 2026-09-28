"""跨设备同步的存取 Mixin：混合逻辑钟、设备身份、远端行落库与快照读取。

_hlc_next / sync_device_id 是同步语义（被 notes/blobs 域经 self 调用），归本域。
"""
import sqlite3

from .storage_util import now_ms


class SyncStorageMixin:
    def _hlc_next(self) -> int:
        """混合逻辑钟：max(当前毫秒, 上次值+1)。本机时钟被 NTP 回拨也不会产生倒退的 rev_at。"""
        prev = 0
        try:
            row = self._db.execute(
                "SELECT value FROM sync_state WHERE key = 'hlc_last'").fetchone()
            if row:
                prev = int(row["value"] or 0)
        except (sqlite3.Error, ValueError):
            prev = 0
        val = max(now_ms(), prev + 1)
        self._db.execute(
            "INSERT INTO sync_state (key, value) VALUES ('hlc_last', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (str(val),))
        return val

    def sync_device_id(self) -> str:
        """本机在同步空间的身份：主机名 + 随机尾巴，生成一次永久使用。
        每次本机写入都盖上它——空 device_id 在 LWW 平局（同一毫秒）裁决里
        必输给任何非空串，会导致"自己的写在自己的库里被静默丢掉"。"""
        v = self.get_sync_state("device_id")
        if v:
            return v
        import socket
        import uuid
        name = f"{socket.gethostname() or 'device'}-{uuid.uuid4().hex[:6]}"
        self.set_sync_state("device_id", name)
        return name


    # ---------- 同步：远端行落库 / 快照读取 / 游标 ----------

    def get_sync_state(self, key: str, default=None):
        v = self._fetch_one("SELECT value FROM sync_state WHERE key = ?", (key,),
                            lambda r: r["value"])
        return v if v is not None else default

    def set_sync_state(self, key: str, value):
        self._execute(
            "INSERT INTO sync_state (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, str(value)))

    def apply_remote_note(self, row: dict) -> str:
        """远端笔记按原样落库（保留它的 rev/rev_at，后续比较才稳定）。
        返回 'applied'。调用方保证已经过 merge_rows 判定。"""
        t = row.get("updated_at") or row.get("rev_at") or now_ms()
        self._execute(
            "INSERT INTO notes (uid, title, body, tags, day, pinned, word_count, "
            "device_id, rev, rev_at, created_at, updated_at, deleted_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(uid) DO UPDATE SET title = excluded.title, "
            "body = excluded.body, tags = excluded.tags, day = excluded.day, "
            "pinned = excluded.pinned, word_count = excluded.word_count, "
            "device_id = excluded.device_id, rev = excluded.rev, "
            "rev_at = excluded.rev_at, updated_at = excluded.updated_at, "
            "deleted_at = excluded.deleted_at",
            (row["uid"], row.get("title") or "", row.get("body") or "",
             row.get("tags") or "", row.get("day") or "",
             1 if row.get("pinned") else 0, self._note_word_count(row.get("body") or ""),
             row.get("device_id") or "", int(row.get("rev") or 1),
             int(row.get("rev_at") or 0), int(row.get("created_at") or t), t,
             row.get("deleted_at")))
        return "applied"

    def apply_remote_attachment(self, row: dict) -> str:
        """远端附件按 (note_uid, sha256) 键合并，LWW 取 rev_at 新者。"""
        key_sha = row.get("sha256") or ""
        note_uid = row.get("note_uid") or ""
        if not key_sha or not note_uid:
            return "unchanged"
        remote_alive = row.get("deleted_at") is None
        with self._lock:
            local = self._db.execute(
                "SELECT * FROM attachments WHERE note_uid = ? AND sha256 = ?",
                (note_uid, key_sha)).fetchone()
            if local is None:
                if not remote_alive:
                    return "unchanged"  # 远端墓碑、本地从来没有：不必留痕
                import uuid
                aid = row.get("id") or str(uuid.uuid4())
                clash = self._db.execute(
                    "SELECT 1 FROM attachments WHERE id = ?", (aid,)).fetchone()
                if clash:
                    aid = str(uuid.uuid4())  # id 撞了（几乎不可能）换新 id，键才是身份
                self.ensure_blob(key_sha, size=row.get("size"),
                                 mime=row.get("mime") or "", ext=row.get("ext") or "")
                self._db.execute(
                    "INSERT INTO attachments (id, note_uid, sha256, kind, name, caption, "
                    "position, device_id, rev_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (aid, note_uid, key_sha, row.get("kind") or "file",
                     row.get("name") or "", row.get("caption") or "",
                     int(row.get("position") or 0), row.get("device_id") or "",
                     int(row.get("rev_at") or 0),
                     int(row.get("created_at") or now_ms())))
                self._blob_ref(key_sha, 1)
                self._db.commit()
                return "added"
            if int(row.get("rev_at") or 0) <= int(local["rev_at"] or 0):
                return "unchanged"
            # 远端更新：应用内容；活跃状态变化要修 refs
            if bool(local["deleted_at"] is None) != remote_alive:
                self._blob_ref(key_sha, 1 if remote_alive else -1)
            self._db.execute(
                "UPDATE attachments SET kind = ?, name = ?, caption = ?, position = ?, "
                "device_id = ?, rev_at = ?, deleted_at = ? WHERE id = ?",
                (row.get("kind") or "file", row.get("name") or "",
                 row.get("caption") or "", int(row.get("position") or 0),
                 row.get("device_id") or "", int(row.get("rev_at") or 0),
                 row.get("deleted_at"), local["id"]))
            self.ensure_blob(key_sha, size=row.get("size"))
            self._db.commit()
            return "tombstoned" if not remote_alive else "updated"

    def merge_remote_blobs(self, rows: list) -> int:
        """快照里的 blob 元数据：INSERT OR IGNORE，本机的上传/下载状态不动。"""
        added = 0
        with self._lock:
            for r in rows:
                sha = r.get("sha256") or ""
                if not sha:
                    continue
                cur = self._db.execute(
                    "SELECT 1 FROM blobs WHERE sha256 = ?", (sha,)).fetchone()
                if cur:
                    continue
                self._db.execute(
                    "INSERT INTO blobs (sha256, size, mime, ext, download_state, created_at) "
                    "VALUES (?, ?, ?, ?, 'missing', ?)",
                    (sha, int(r.get("size") or 0), r.get("mime") or "",
                     r.get("ext") or "", now_ms()))
                added += 1
            self._db.commit()
        return added

    def snapshot_rows(self) -> dict:
        """全量快照行：笔记含墓碑，附件含墓碑，blob 只带元数据。
        文件库记录含墓碑但不含 uploading 瞬态（还在传的行等终态再同步，
        也避免把本机临时文件路径带给别的设备）。"""
        with self._lock:
            notes = [dict(r) for r in self._db.execute(
                "SELECT uid, title, body, tags, day, pinned, device_id, rev, rev_at, "
                "created_at, updated_at, deleted_at FROM notes").fetchall()]
            atts = [dict(r) for r in self._db.execute(
                "SELECT a.id, a.note_uid, a.sha256, a.kind, a.name, a.caption, "
                "a.position, a.device_id, a.rev_at, a.created_at, a.deleted_at, "
                "b.size, b.mime, b.ext FROM attachments a "
                "LEFT JOIN blobs b ON b.sha256 = a.sha256").fetchall()]
            blobs = [dict(r) for r in self._db.execute(
                "SELECT sha256, size, mime, ext FROM blobs").fetchall()]
            files = [dict(r) for r in self._db.execute(
                "SELECT id, name, desc, type, key, size, done, progress, state, "
                "url, error, created_at, updated_at, deleted_at FROM uploads "
                "WHERE state != 'uploading'").fetchall()]
        return {"notes": notes, "attachments": atts, "blobs": blobs,
                "uploads": files}

