"""文件库（工具箱 → OSS 上传记录）的存取 Mixin，由 storage_core.Storage 组合。

跨设备同步：非 uploading 行（含删除墓碑）进快照，拉取端按 updated_at LWW
合并（merge_remote_uploads）；文件本体始终留在 OSS，其他机器点链接即取。
对端行的数字/时间字段一律过 to_int（脏值转毫秒/回落并留 warning，
不许拖垮整轮拉取）。
"""
import logging

from .util import like_all, now_ms, to_int

log = logging.getLogger("vigil.storage.upload")


class UploadStorageMixin:
    def add_upload(self, uid: str, name: str, key: str = "", size: int = 0,
                   tmp: str = "", desc: str = "", ftype: str = "") -> dict:
        """登记一次上传（id 由调用方生成：注册存活事件与建行必须同序，
        否则列表读取会把刚建的任务误判为「已中断」）。
        updated_at 用 HLC：同机写入严格递增，LWW 合并永不撞毫秒。"""
        u = self._hlc_next()
        self._execute(
            "INSERT INTO uploads (id, name, desc, type, key, size, done,"
            " progress, state, tmp, device_id, created_at, updated_at, deleted_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 0, 0, 'uploading', ?, ?, ?, ?, 0)",
            (uid, str(name or "")[:200], desc or "", ftype or "", key or "",
             int(size or 0), tmp or "", self.sync_device_id(), u, u))
        return self.get_upload(uid)

    def get_upload(self, uid: str):
        return self._fetch_one(
            "SELECT * FROM uploads WHERE id = ? AND deleted_at = 0", (uid,))

    def list_uploads(self, limit: int = 200) -> list:
        return self._fetch_all(
            "SELECT * FROM uploads WHERE deleted_at = 0 "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (max(1, int(limit)),))

    def search_uploads(self, q: str, limit: int = 5) -> list:
        """全局搜索：文件名/描述模糊匹配（uploads 量小，直接 LIKE，不走 FTS）。"""
        cond, args = like_all(('"name"', '"desc"'), q)
        if not cond:
            return []
        return self._fetch_all(
            f"SELECT * FROM uploads WHERE deleted_at = 0 AND {cond} "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (*args, max(1, int(limit))))

    def update_upload(self, uid: str, **fields) -> bool:
        changed = self._patch_row(
            "uploads", uid, fields,
            {"key": None, "name": None, "desc": None, "type": None,
             "size": int, "done": int, "progress": int, "state": None,
             "url": None, "error": None, "tmp": None},
            touch="updated_at", touch_value=self._hlc_next())
        if changed:
            # 本地改写：盖本机戳，is_dirty 才不会把别机拉来的行算成待上传
            self._execute("UPDATE uploads SET device_id = ? WHERE id = ?",
                          (self.sync_device_id(), uid))
        return changed

    def transition_upload_if_uploading(self, uid: str, state: str,
                                       error: str = "") -> bool:
        """条件迁移：仅当行仍是 uploading 才改写。中断回收/取消必须走它——
        无条件覆盖会跟线程刚写入的 done/error 打架（读-改竞态）。"""
        cur = self._execute(
            "UPDATE uploads SET state = ?, error = ?, updated_at = ?, device_id = ? "
            "WHERE id = ? AND state = 'uploading'",
            (state, error, self._hlc_next(), self.sync_device_id(), uid))
        return cur.rowcount > 0

    def delete_upload(self, uid: str):
        """删除 = 盖墓碑（deleted_at + updated_at），行保留在表里参与同步——
        物理删除会被其他设备的快照「复活」。墓碑行对所有业务查询不可见。"""
        row = self.get_upload(uid)
        if row is None:
            return None
        u = self._hlc_next()
        self._execute(
            "UPDATE uploads SET deleted_at = ?, updated_at = ?, device_id = ? WHERE id = ?",
            (now_ms(), u, self.sync_device_id(), uid))
        return row

    def merge_remote_uploads(self, rows: list) -> int:
        """同步拉取：远端文件行按 updated_at LWW 落库（调用方不再判时钟）。
        uploading 是本机瞬态，远端快照里不该有；防御性跳过。返回应用行数。

        HLC 接收侧推进：无论行是否应用，都把本机 hlc_last 推到见过的最大
        远端 updated_at——之后本机的写入必然晚于它观察到的远端状态，
        「B 拉到 A 的行后再编辑」才不会与 A 的原值撞毫秒而被静默丢弃。"""
        applied = 0
        max_remote = 0
        with self._lock:
            for r in rows:
                rid = str(r.get("id") or "")
                if not rid or r.get("state") == "uploading":
                    continue
                try:
                    r_updated = to_int(r.get("updated_at"))
                    if r_updated > max_remote:
                        max_remote = r_updated
                    if r_updated <= 0:
                        continue
                    local = self._db.execute(
                        "SELECT updated_at, deleted_at FROM uploads WHERE id = ?",
                        (rid,)).fetchone()
                    if local is not None:
                        l_updated = to_int(local["updated_at"])
                        if r_updated < l_updated:
                            continue
                        if r_updated == l_updated:
                            # 同毫秒平局：墓碑优先——把已删文件"复活"比
                            # 多应用一次删除糟糕得多（跨设备时钟本就可能撞）
                            r_del = to_int(r.get("deleted_at"))
                            l_del = to_int(local["deleted_at"])
                            if not (r_del and not l_del):
                                continue
                    # 老快照没有 device_id：拉来的行一律不是本机写，给个
                    # 本机 ID（hostname-uuid）不会撞上的哨兵
                    origin = str(r.get("device_id") or "remote")
                    self._db.execute(
                        "INSERT OR REPLACE INTO uploads (id, name, desc, type, key,"
                        " size, done, progress, state, url, error, tmp, device_id,"
                        " created_at, updated_at, deleted_at)"
                        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?)",
                        (rid, str(r.get("name") or ""), str(r.get("desc") or ""),
                         str(r.get("type") or ""), str(r.get("key") or ""),
                         to_int(r.get("size")), to_int(r.get("done")),
                         to_int(r.get("progress")),
                         str(r.get("state") or "done"), str(r.get("url") or ""),
                         str(r.get("error") or ""), origin,
                         to_int(r.get("created_at")), r_updated,
                         to_int(r.get("deleted_at"))))
                except (TypeError, ValueError) as e:
                    # 单行脏数据跳过，不拖垮整轮拉取；必须留痕（静默丢行＝玄学丢文件）
                    log.warning("同步跳过无法解析的文件行 %s：%s", rid, e)
                    continue
                applied += 1
            if max_remote > 0:
                cur = self._db.execute(
                    "SELECT value FROM sync_state WHERE key = 'hlc_last'").fetchone()
                try:
                    prev = int(float(cur["value"] or 0)) if cur else 0
                except (TypeError, ValueError):
                    prev = 0
                if max_remote > prev:
                    self._db.execute(
                        "INSERT INTO sync_state (key, value) VALUES ('hlc_last', ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (str(max_remote),))
            self._db.commit()
        return applied


    # ---------- 分享链接（限次/限时） ----------

    def create_share_link(self, upload_id: str, token: str, expires_at: int,
                          max_visits: int = 0) -> dict:
        t = now_ms()
        self._execute(
            "INSERT INTO share_links (token, upload_id, max_visits, visits, "
            "expires_at, revoked, created_at) VALUES (?, ?, ?, 0, ?, 0, ?)",
            (token, upload_id, int(max_visits or 0), int(expires_at), t))
        return self.get_share_link(token)

    def get_share_link(self, token: str):
        return self._fetch_one(
            "SELECT * FROM share_links WHERE token = ?", (token,))

    def count_share_visit(self, token: str):
        """原子 +1；返回新计数。链接不存在返回 None。"""
        with self._lock:
            self._db.execute(
                "UPDATE share_links SET visits = visits + 1 WHERE token = ?",
                (token,)).fetchone()
            self._db.commit()
            r = self._db.execute(
                "SELECT * FROM share_links WHERE token = ?", (token,)).fetchone()
            return None if r is None else self._share_row(r)

    def _share_row(self, row) -> dict:
        return {
            "token": row["token"],
            "upload_id": row["upload_id"],
            "max_visits": int(row["max_visits"] or 0),
            "visits": int(row["visits"] or 0),
            "expires_at": int(row["expires_at"] or 0),
            "revoked": bool(row["revoked"]),
            "created_at": int(row["created_at"] or 0),
        }

    def share_link_usable(self, token: str):
        """返回 (row, ok, reason)。"""
        row = self.get_share_link(token)
        if not row:
            return None, False, "链接不存在"
        if row["revoked"]:
            return row, False, "链接已取消"
        if row["expires_at"] and row["expires_at"] * 1000 <= now_ms():
            return row, False, "链接已过期"
        if row["max_visits"] and row["visits"] >= row["max_visits"]:
            return row, False, f"访问次数已达上限（{row['max_visits']} 次）"
        return row, True, ""
