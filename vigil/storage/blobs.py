"""内容寻址 blob 与笔记附件的存取 Mixin，由 storage_core.Storage 组合。"""
from .util import now_ms, to_int


class BlobStorageMixin:
    # ---------- 笔记附件 / 内容寻址 blob ----------

    def get_blob(self, sha256: str):
        return self._fetch_one("SELECT * FROM blobs WHERE sha256 = ?", (sha256,))

    def ensure_blob(self, sha256: str, size=None, mime="", ext="",
                    rel_path="", download_state=None):
        """blob 行不存在则建（同步合并附件可能先于字节到达本机）；
        已存在则只补空缺的元数据，绝不覆盖本机的上传/下载状态。
        size 过 to_int：可能来自对端快照的脏字段。"""
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM blobs WHERE sha256 = ?", (sha256,)).fetchone()
            if row is None:
                self._db.execute(
                    "INSERT INTO blobs (sha256, size, mime, ext, rel_path, download_state, "
                    "created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (sha256, to_int(size), mime or "", ext or "", rel_path or "",
                     download_state or "missing", now_ms()))
                self._commit()   # 深度感知：transaction() 块内不提前收口
                return self.get_blob(sha256)
            fixes = {}
            if not row["size"] and size:
                fixes["size"] = to_int(size)
            if not row["mime"] and mime:
                fixes["mime"] = mime
            if not row["ext"] and ext:
                fixes["ext"] = ext
            if not row["rel_path"] and rel_path:
                fixes["rel_path"] = rel_path
            if fixes:
                self._db.execute(
                    f"UPDATE blobs SET {', '.join(k + ' = ?' for k in fixes)} WHERE sha256 = ?",
                    (*fixes.values(), sha256))
                self._commit()
                return self.get_blob(sha256)
            return dict(row)

    def set_blob_upload(self, sha256: str, state: str, error: str = None,
                        upload_id=None, part_size=None, parts_total=None,
                        remote_key=None):
        self._execute(
            "UPDATE blobs SET upload_state = ?, last_error = ?, upload_id = ?, "
            "part_size = ?, parts_total = ?, attempts = 0, next_at = 0, "
            "remote_key = COALESCE(?, remote_key) WHERE sha256 = ?",
            (state, error, upload_id, part_size, parts_total, remote_key, sha256))

    def blobs_missing(self, limit: int = 500) -> list:
        """登记了但本地没有字节的 blob（合并远端快照后产生）。"""
        return self._fetch_all(
            "SELECT * FROM blobs WHERE download_state = 'missing' LIMIT ?",
            (max(1, int(limit)),))

    def blob_upload_fail(self, sha256: str, error: str):
        """上传失败：指数退避（30s 起，翻倍封顶 1h）。"""
        with self._lock:
            row = self._db.execute(
                "SELECT attempts FROM blobs WHERE sha256 = ?", (sha256,)).fetchone()
            attempts = (row["attempts"] + 1) if row else 1
            delay = min(30_000 * (2 ** min(attempts - 1, 8)), 3_600_000)
            self._db.execute(
                "UPDATE blobs SET upload_state = 'error', last_error = ?, attempts = ?, "
                "next_at = ? WHERE sha256 = ?", (error[:500], attempts, now_ms() + delay,
                                                 sha256))
            self._db.commit()

    def pending_upload_blobs(self) -> list:
        return self._fetch_all(
            "SELECT * FROM blobs b WHERE (refs > 0 OR EXISTS ("
            "SELECT 1 FROM attachments a JOIN notes n ON n.uid = a.note_uid "
            "WHERE a.sha256 = b.sha256 AND n.deleted_at IS NOT NULL "
            "AND a.deleted_at = n.deleted_at)) AND upload_state IN ('local', 'error') "
            "AND download_state = 'present' AND next_at <= ? ORDER BY size ASC",
            (now_ms(),))

    def set_blob_download(self, sha256: str, state: str, error: str = None):
        self._execute("UPDATE blobs SET download_state = ?, last_error = ? WHERE sha256 = ?",
                      (state, error, sha256))

    def blob_give_up_missing(self) -> int:
        """一键清理：把补拉 404（云端已不存在）的失效行标记为 gone。
        只认 404 特征错误——网络/签名等其它失败继续走退避重试。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT sha256, last_error FROM blobs "
                "WHERE download_state IN ('pending', 'error', 'requested') "
                "AND (last_error LIKE '%404%' OR last_error LIKE '%对象或桶不存在%')"
            ).fetchall()
            for r in rows:
                self._db.execute(
                    "UPDATE blobs SET download_state = 'gone', last_error = last_error, "
                    "attempts = 0, next_at = 0 WHERE sha256 = ?", (r["sha256"],))
            self._commit()
            return len(rows)

    def blob_mark_gone(self, sha256: str, error: str):
        """补拉终态「云端已不存在」：OSS 明确 404 的行不再进补拉队列
        （pending_download_blobs 只取 pending/error），快照也不再携带
        （snapshot_rows 过滤 gone）——孤儿元数据不再在设备间传染重试。
        行本身保留（附件卡片显示「云端已不存在」）；用户手动点「拉取」
        可重置回 pending（request_blob_download 允许从 gone 恢复）。"""
        with self._lock:
            self._db.execute(
                "UPDATE blobs SET download_state = 'gone', last_error = ?, "
                "attempts = 0, next_at = 0 WHERE sha256 = ?",
                (error[:500], sha256))
            self._commit()

    def blob_download_fail(self, sha256: str, error: str):
        with self._lock:
            row = self._db.execute(
                "SELECT attempts FROM blobs WHERE sha256 = ?", (sha256,)).fetchone()
            attempts = (row["attempts"] + 1) if row else 1
            delay = min(30_000 * (2 ** min(attempts - 1, 8)), 3_600_000)
            self._db.execute(
                "UPDATE blobs SET download_state = 'error', last_error = ?, attempts = ?, "
                "next_at = ? WHERE sha256 = ?", (error[:500], attempts, now_ms() + delay,
                                                 sha256))
            self._db.commit()

    def pending_download_blobs(self, limit: int = 10) -> list:
        """自动补拉队列：pending（图片小文件，也包含用户点了「拉取」的大图/视频）
        + 到了退避时间的 error（与上传队列同一套自动重试语义）。"""
        return self._fetch_all(
            "SELECT * FROM blobs WHERE (download_state = 'pending' "
            "OR (download_state = 'error' AND next_at <= ?)) "
            "ORDER BY size ASC LIMIT ?", (now_ms(), max(1, int(limit))))

    def requested_download_blobs(self, limit: int = 10) -> list:
        """历史遗留状态：8556c9b 之前用户点「拉取」写的是 requested，现在的
        request_blob_download 只置 pending。老库里可能还留着 requested 行，
        这个查询得继续跟着下载队列跑，别当死代码删。"""
        return self._fetch_all(
            "SELECT * FROM blobs WHERE download_state = 'requested' "
            "ORDER BY size ASC LIMIT ?", (max(1, int(limit)),))

    def request_blob_download(self, sha256: str) -> bool:
        cur = self._execute(
            "UPDATE blobs SET download_state = 'pending', next_at = 0 "
            "WHERE sha256 = ? AND download_state IN ('missing', 'error', 'gone')",
            (sha256,))
        return cur.rowcount > 0

    def blob_state_counts(self) -> dict:
        """设置页与笔记页的状态汇总：待传/待拉/已上云的数量与字节。

        待上传 = 本机有字节、还没上云（从云端合并来的"只有元数据"的行不算，
        它们没有字节可传，属于待拉取一侧，否则数字永远清不了零）。
        待拉取 = 已排队等待下载的（pending/requested；missing 是视频等需手动
        点拉取的，不算自动队列的债，在附件卡片上单独特效）。"""
        with self._lock:
            r1 = self._db.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS b FROM blobs "
                "WHERE refs > 0 AND upload_state IN ('local', 'error') "
                "AND download_state = 'present'").fetchone()
            r2 = self._db.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS b FROM blobs "
                "WHERE download_state IN ('pending', 'requested')").fetchone()
            r3 = self._db.execute(
                "SELECT COUNT(*) AS n FROM blobs WHERE upload_state = 'remote'").fetchone()
            r4 = self._db.execute("SELECT COUNT(*) AS n FROM blobs").fetchone()
            r5 = self._db.execute(
                "SELECT COUNT(*) AS n, COALESCE(SUM(size), 0) AS b FROM blobs "
                "WHERE download_state = 'gone'").fetchone()
        return {"to_upload": r1["n"], "to_upload_bytes": r1["b"],
                "to_download": r2["n"], "to_download_bytes": r2["b"],
                "remote_ok": r3["n"], "total": r4["n"],
                "gone": r5["n"], "gone_bytes": r5["b"]}

    def unreferenced_blobs(self) -> list:
        """回收站关联的附件仍可恢复，不能当成孤儿清理。"""
        return self._fetch_all(
            "SELECT b.sha256, b.size, b.rel_path FROM blobs b "
            "WHERE b.refs <= 0 AND b.rel_path <> '' "
            "AND NOT EXISTS (SELECT 1 FROM inbox_assets i WHERE i.sha256 = b.sha256) AND NOT EXISTS ("
            "SELECT 1 FROM attachments a JOIN notes n ON n.uid = a.note_uid "
            "WHERE a.sha256 = b.sha256 AND n.deleted_at IS NOT NULL "
            "AND a.deleted_at = n.deleted_at) ORDER BY b.size DESC")

    def delete_blobs(self, shas: list) -> int:
        if not shas:
            return 0
        with self._lock:
            self._db.executemany("DELETE FROM blobs WHERE sha256 = ?",
                                 [(s,) for s in shas])
            self._db.commit()
        return len(shas)

    def note_attachments(self, uid: str, include_deleted: bool = False) -> list:
        """附件列表，联 blob 带上大小与上传/下载状态（前端卡片状态机用）。"""
        sql = ("SELECT a.*, b.size AS size, b.mime AS mime, "
               "b.upload_state AS upload_state, b.download_state AS download_state "
               "FROM attachments a LEFT JOIN blobs b ON b.sha256 = a.sha256 "
               "WHERE a.note_uid = ?")
        if not include_deleted:
            sql += " AND a.deleted_at IS NULL"
        sql += " ORDER BY a.position ASC, a.created_at ASC"
        return self._fetch_all(sql, (uid,))

    def get_attachment(self, aid: str):
        return self._fetch_one("SELECT * FROM attachments WHERE id = ?", (aid,))

    def attachment_by_sha(self, uid: str, sha256: str):
        return self._fetch_one(
            "SELECT * FROM attachments WHERE note_uid = ? AND sha256 = ?", (uid, sha256))

    def _blob_ref(self, sha256: str, delta: int):
        self._db.execute("UPDATE blobs SET refs = MAX(0, refs + ?) WHERE sha256 = ?",
                         (delta, sha256))

    def add_attachment(self, note_uid: str, sha256: str, kind: str = "file",
                       name: str = "", caption: str = "", position: int = 0,
                       device_id: str = None, aid=None, rev_at=None,
                       created_at=None) -> dict:
        """挂附件。同一 (note_uid, sha256) 已存在（含墓碑）时直接返回既有行，refs 不重复加。"""
        import uuid
        t = now_ms()
        if device_id is None:
            device_id = self.sync_device_id()
        with self._lock:
            exist = self._db.execute(
                "SELECT * FROM attachments WHERE note_uid = ? AND sha256 = ?",
                (note_uid, sha256)).fetchone()
            if exist:
                if exist["deleted_at"] is not None:
                    # 复活：清墓碑并按一次本地写推进时钟
                    rev_at = rev_at or self._hlc_next()
                    self._db.execute(
                        "UPDATE attachments SET deleted_at = NULL, rev_at = ?, "
                        "device_id = ? WHERE id = ?", (rev_at, device_id, exist["id"]))
                    self._blob_ref(sha256, 1)
                    self._commit()
                    return self.get_attachment(exist["id"])
                return dict(exist)
            rev_at = rev_at or self._hlc_next()
            new_id = aid or str(uuid.uuid4())
            self._db.execute(
                "INSERT INTO attachments (id, note_uid, sha256, kind, name, caption, "
                "position, device_id, rev_at, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (new_id, note_uid, sha256, kind or "file",
                 (name or "")[:255], (caption or "")[:500], int(position or 0),
                 device_id or "", rev_at, created_at or t))
            self._blob_ref(sha256, 1)
            self._commit()
            return self.get_attachment(new_id)

    def update_attachment(self, aid: str, caption=None, position=None):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM attachments WHERE id = ? AND deleted_at IS NULL",
                (aid,)).fetchone()
            if row is None:
                return None
            sets, args = ["rev_at = ?", "device_id = ?"], [self._hlc_next(),
                                                           self.sync_device_id()]
            if caption is not None:
                sets.insert(0, "caption = ?")
                args.insert(0, str(caption)[:500])
            if position is not None:
                sets.insert(0, "position = ?")
                args.insert(0, int(position))
            self._db.execute(f"UPDATE attachments SET {', '.join(sets)} WHERE id = ?",
                             (*args, aid))
            self._db.commit()
        return self.get_attachment(aid)

    def delete_attachment(self, aid: str):
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM attachments WHERE id = ? AND deleted_at IS NULL",
                (aid,)).fetchone()
            if row is None:
                return None
            self._db.execute(
                "UPDATE attachments SET deleted_at = ?, rev_at = ?, device_id = ? "
                "WHERE id = ?", (now_ms(), self._hlc_next(), self.sync_device_id(), aid))
            self._blob_ref(row["sha256"], -1)
            self._db.commit()
            return self.get_attachment(aid)

