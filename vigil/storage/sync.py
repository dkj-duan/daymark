"""跨设备同步的存取 Mixin：混合逻辑钟、设备身份、远端行落库与快照读取。

_hlc_next / sync_device_id 是同步语义（被 notes/blobs 域经 self 调用），归本域。

数字/时间字段（对端行、本机库脏值）一律过 `util.to_int` 再用——远端快照混进
日期字符串会把整轮 pull 打死（见 to_int 的 2026-10-15 事故注释），出端
snapshot_rows 同样归一，别把脏值推上云给老版本对端埋雷。
"""
import json
import logging
import sqlite3

from .util import now_ms, to_int

# 快照出端要归一的数字/时间列（按表）。deleted_at 只对值非 NULL 时归一——
# notes/attachments 活 = NULL、uploads 活 = 0，两种约定都靠"NULL/0 原样过"
# 保住，不让护栏改写生死语义。
_SNAPSHOT_INT_COLS = {
    "notes": ("pinned", "rev", "rev_at", "created_at", "updated_at", "deleted_at"),
    "attachments": ("position", "rev_at", "created_at", "deleted_at"),
    "blobs": ("size",),
    "uploads": ("size", "done", "progress", "created_at", "updated_at", "deleted_at"),
    "countdowns": ("remind", "lunar", "lunar_m", "lunar_d", "sort", "rev", "rev_at",
                   "created_at", "updated_at", "deleted_at"),
    "gh_favs": ("stars", "rev", "rev_at", "created_at", "updated_at", "deleted_at"),
}


def _coerce_out_row(row: dict, cols: tuple) -> dict:
    """出端护栏：脏（非 int）数字列过 to_int；NULL 原样保留 NULL 语义。"""
    for c in cols:
        v = row.get(c)
        if v is not None and not isinstance(v, int):
            row[c] = to_int(v)
    return row


class SyncStorageMixin:
    def _hlc_next(self) -> int:
        """混合逻辑钟：max(当前毫秒, 上次值+1)。本机时钟被 NTP 回拨也不会产生倒退的 rev_at。

        读-改-写全程持锁（RLock 可重入，锁内调用点不受影响）：锁外并发时两个
        线程会读到同一个 prev、算出同一个 rev_at——LWW 同毫秒裁决会静默丢掉
        本机写入；且共享连接的写会插进别的线程持锁事务中间。
        """
        with self._lock:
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

    def sync_conflicts(self):
        raw = self.get_sync_state("conflict_notice", "")
        if not raw:
            return []
        try:
            rows = json.loads(raw)
            if not isinstance(rows, list):
                raise ValueError("冲突通知格式不是列表")
            return rows
        except (TypeError, ValueError):
            logging.getLogger("vigil.sync").exception("无法读取同步冲突通知，保留原记录")
            raise

    def append_sync_conflicts(self, items):
        if not items:
            return
        with self.transaction():
            rows = self.sync_conflicts()
            known = {row.get("revision_id") for row in rows if isinstance(row, dict)}
            rows.extend(row for row in items if row.get("revision_id") not in known)
            self.set_sync_state("conflict_notice", json.dumps(rows, ensure_ascii=False))

    def ack_sync_conflict(self, revision_id):
        with self.transaction():
            rows = self.sync_conflicts()
            remaining = [row for row in rows if not isinstance(row, dict)
                         or row.get("revision_id") != revision_id]
            self.set_sync_state("conflict_notice", json.dumps(remaining, ensure_ascii=False))
            return len(rows) != len(remaining)

    def apply_remote_note(self, row: dict) -> str:
        """远端笔记按原样落库（保留它的 rev/rev_at，后续比较才稳定）。
        返回 'applied'。调用方保证已经过 merge_rows 判定。
        时间/数字列过 to_int：对端可能推来日期字符串（rookie 事故），脏值
        转毫秒、转不了回落——NULL 语义只保留给 deleted_at（活= NULL）。"""
        t = to_int(row.get("updated_at")) or to_int(row.get("rev_at")) or now_ms()
        raw_deleted = row.get("deleted_at")
        deleted_ms = None if raw_deleted is None else to_int(raw_deleted)
        self._execute(
            "INSERT INTO notes (uid, title, body, tags, folder, day, pinned, word_count, "
            "device_id, rev, rev_at, created_at, updated_at, deleted_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(uid) DO UPDATE SET title = excluded.title, "
            "body = excluded.body, tags = excluded.tags, folder = excluded.folder, "
            "day = excluded.day, pinned = excluded.pinned, "
            "word_count = excluded.word_count, device_id = excluded.device_id, "
            "rev = excluded.rev, rev_at = excluded.rev_at, "
            "updated_at = excluded.updated_at, deleted_at = excluded.deleted_at",
            (row["uid"], row.get("title") or "", row.get("body") or "",
             row.get("tags") or "", self._note_folder_name(row.get("folder") or ""),
             row.get("day") or "", 1 if to_int(row.get("pinned")) else 0,
             self._note_word_count(row.get("body") or ""),
             row.get("device_id") or "", to_int(row.get("rev")) or 1,
             to_int(row.get("rev_at")), to_int(row.get("created_at")) or t, t,
             deleted_ms))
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
                    note = self._db.execute(
                        "SELECT deleted_at FROM notes WHERE uid = ?", (note_uid,)).fetchone()
                    if not note or note["deleted_at"] != row.get("deleted_at"):
                        return "unchanged"
                import uuid
                aid = row.get("id") or str(uuid.uuid4())
                clash = self._db.execute(
                    "SELECT 1 FROM attachments WHERE id = ?", (aid,)).fetchone()
                if clash:
                    aid = str(uuid.uuid4())  # id 撞了（几乎不可能）换新 id，键才是身份
                # blob 行 + 附件行 + 引用计数是联动写，收进 transaction()
                with self.transaction():
                    self.ensure_blob(key_sha, size=row.get("size"),
                                     mime=row.get("mime") or "", ext=row.get("ext") or "")
                    self._db.execute(
                        "INSERT INTO attachments (id, note_uid, sha256, kind, name, caption, "
                        "position, device_id, rev_at, created_at, deleted_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (aid, note_uid, key_sha, row.get("kind") or "file",
                         row.get("name") or "", row.get("caption") or "",
                         to_int(row.get("position")), row.get("device_id") or "",
                         to_int(row.get("rev_at")),
                         to_int(row.get("created_at")) or now_ms(),
                         None if remote_alive else to_int(row.get("deleted_at"))))
                    if remote_alive:
                        self._blob_ref(key_sha, 1)
                return "added"
            if to_int(row.get("rev_at")) <= to_int(local["rev_at"]):
                return "unchanged"
            # 远端更新：应用内容；活跃状态变化要修 refs（与内容更新同事务）
            with self.transaction():
                if bool(local["deleted_at"] is None) != remote_alive:
                    self._blob_ref(key_sha, 1 if remote_alive else -1)
                upd_deleted = (None if row.get("deleted_at") is None
                               else to_int(row.get("deleted_at")))
                self._db.execute(
                    "UPDATE attachments SET kind = ?, name = ?, caption = ?, position = ?, "
                    "device_id = ?, rev_at = ?, deleted_at = ? WHERE id = ?",
                    (row.get("kind") or "file", row.get("name") or "",
                     row.get("caption") or "", to_int(row.get("position")),
                     row.get("device_id") or "", to_int(row.get("rev_at")),
                     upd_deleted, local["id"]))
                self.ensure_blob(key_sha, size=row.get("size"))
            return "tombstoned" if not remote_alive else "updated"

    def merge_remote_blobs(self, rows: list) -> int:
        """快照里的 blob 元数据：INSERT OR IGNORE，本机的上传/下载状态不动。

        整批收进 transaction()：同步快照一行行插到一半失败时整体回滚，
        重拉是干净的全量或全无，不会留下半批 blob。"""
        added = 0
        with self._lock:
            with self.transaction():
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
                        (sha, to_int(r.get("size")), r.get("mime") or "",
                         r.get("ext") or "", now_ms()))
                    added += 1
        return added

    def snapshot_rows(self) -> dict:
        """全量快照行：笔记含墓碑，附件含墓碑，blob 只带元数据（gone=云端已不存在的孤儿元数据不携带，防止设备间传染）。
        文件库记录含墓碑但不含 uploading 瞬态（还在传的行等终态再同步，
        也避免把本机临时文件路径带给别的设备）。
        出端护栏：数字/时间列过 to_int 归一（NULL 保留），本机库里若混进
        日期字符串（仓库外脚本直写库），也绝不带上云——对端老版本的
        `int()` 同样会炸。"""
        with self._lock:
            notes = [dict(r) for r in self._db.execute(
                "SELECT uid, title, body, tags, folder, day, pinned, device_id, rev, rev_at, "
                "created_at, updated_at, deleted_at FROM notes").fetchall()]
            atts = [dict(r) for r in self._db.execute(
                "SELECT a.id, a.note_uid, a.sha256, a.kind, a.name, a.caption, "
                "a.position, a.device_id, a.rev_at, a.created_at, a.deleted_at, "
                "b.size, b.mime, b.ext FROM attachments a "
                "LEFT JOIN blobs b ON b.sha256 = a.sha256").fetchall()]
            blobs = [dict(r) for r in self._db.execute(
                "SELECT sha256, size, mime, ext FROM blobs "
                "WHERE download_state <> 'gone'").fetchall()]
            files = [dict(r) for r in self._db.execute(
                "SELECT id, name, desc, type, key, size, done, progress, state, "
                "url, error, device_id, created_at, updated_at, deleted_at FROM uploads "
                "WHERE state != 'uploading'").fetchall()]
            # reminded_on 不进快照：它是本机的"今天推过了"标记，跟着走会让另一台
            # 设备以为自己也提醒过了（跨设备漏提醒）
            cds = [dict(r) for r in self._db.execute(
                "SELECT uid, title, day, kind, note, cover_sha, remind, remind_at, repeat, "
                "lunar, lunar_m, lunar_d, sort, device_id, rev, rev_at, created_at, "
                "updated_at, deleted_at FROM countdowns").fetchall()]
            # 收藏的跨设备身份是 repo（id 是各机自增），墓碑也进快照。
            favs = [dict(r) for r in self._db.execute(
                "SELECT repo, name, desc, url, stars, lang, topics, ai, created_at, "
                "device_id, rev, rev_at, updated_at, deleted_at FROM gh_favs").fetchall()]
        return {"notes": [_coerce_out_row(r, _SNAPSHOT_INT_COLS["notes"]) for r in notes],
                "countdowns": [_coerce_out_row(r, _SNAPSHOT_INT_COLS["countdowns"]) for r in cds],
                "gh_favs": [_coerce_out_row(r, _SNAPSHOT_INT_COLS["gh_favs"]) for r in favs],
                "attachments": [_coerce_out_row(r, _SNAPSHOT_INT_COLS["attachments"])
                                for r in atts],
                "blobs": [_coerce_out_row(r, _SNAPSHOT_INT_COLS["blobs"]) for r in blobs],
                "uploads": [_coerce_out_row(r, _SNAPSHOT_INT_COLS["uploads"])
                            for r in files]}

