"""倒数日 / 纪念日的存取 Mixin（由 core.Storage 组合）。

写入纪律与笔记一致：每次本地写 `rev+1`、`rev_at` 走混合逻辑钟、盖上本机设备戳；
删除是墓碑（`deleted_at` 非空）而不是 DELETE——墓碑参与 LWW，别的设备离线复活
时不会把删掉的东西带回来。

**封面走 blobs（内容寻址），不走普通文件**：同步里的上传/下载队列本来就按 blob 写，
复用等于白拿「OSS 上传 + 换设备自动补图」。代价是 `blobs.refs` 的算法要变——
它原来是「附件数」，现在多了「有多少个倒数日拿它当封面」。这里用 `recount_blob_refs`
**重算**而不是加减：拉取/覆盖/复活三条路径都会碰封面，加减法迟早算漏一次，
而重算天然幂等，多次拉取同一份快照也不会把 refs 顶到天上。
"""
import uuid
from datetime import timedelta

from .util import now_ms, to_int
from .. import countdowns as cd_mod


class CountdownStorageMixin:
    @staticmethod
    def _countdown_row(row) -> dict:
        d = dict(row)
        d["deleted"] = d.get("deleted_at") is not None
        d["remind"] = to_int(d.get("remind"))
        d["lunar"] = bool(to_int(d.get("lunar")))
        d["repeat"] = d.get("repeat") or "none"
        return d

    @staticmethod
    def _lunar_cols(day: str, lunar: int) -> tuple:
        """lunar=1 时把公历锚点折成 (月, 日)；换算不可用就回落公历（返回 0,0）。"""
        if not lunar:
            return 0, 0
        got = cd_mod.solar_to_lunar(day)
        return got if got else (0, 0)

    # ---------- 读 ----------

    def list_countdowns(self, include_deleted: bool = False) -> list:
        sql = "SELECT * FROM countdowns"
        if not include_deleted:
            sql += " WHERE deleted_at IS NULL"
        sql += " ORDER BY day ASC, created_at ASC"
        return self._fetch_all(sql, (), self._countdown_row)

    def get_countdown(self, uid: str):
        return self._fetch_one("SELECT * FROM countdowns WHERE uid = ?",
                              (uid,), self._countdown_row)

    # ---------- 写 ----------

    def add_countdown(self, title: str = "", day: str = "", kind: str = "countdown",
                      note: str = "", remind: int = 0, remind_at: str = "",
                      repeat: str = "none", lunar: int = 0,
                      lunar_m: int = 0, lunar_d: int = 0,
                      sort: int = 0, uid=None, device_id=None, rev=None,
                      rev_at=None, created_at=None, updated_at=None,
                      deleted_at=None) -> dict:
        """新建。rev/rev_at/uid/device_id 参数供同步按远端原样落库，本地创建不用传。"""
        t = now_ms()
        new_uid = uid or str(uuid.uuid4())
        if device_id is None:
            device_id = self.sync_device_id()
        day_norm = cd_mod.normalize_day(day)
        is_lunar = 1 if (lunar and cd_mod.lunar_available()) else 0
        if is_lunar and lunar_m and lunar_d:
            lm, ld = int(lunar_m), int(lunar_d)          # 用户直接选的农历月日
        else:
            lm, ld = self._lunar_cols(day_norm, is_lunar)
        with self._lock:
            if rev_at is None:
                rev_at = self._hlc_next()
            self._db.execute(
                "INSERT INTO countdowns (uid, title, day, kind, note, cover_sha, remind, "
                "remind_at, repeat, lunar, lunar_m, lunar_d, sort, device_id, rev, rev_at, "
                "created_at, updated_at, deleted_at) "
                "VALUES (?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (new_uid, (title or "").strip()[:120], day_norm,
                 kind if kind in cd_mod.KINDS else "countdown",
                 note or "", int(remind or 0),
                 cd_mod.normalize_remind_at(remind_at),
                 repeat if repeat in cd_mod.REPEATS else "none",
                 is_lunar, lm, ld, int(sort or 0),
                 device_id or "", rev if rev is not None else 1, rev_at,
                 created_at or t, updated_at or t, deleted_at))
            self._commit()
        self._emit_change("countdowns")
        return self.get_countdown(new_uid)

    def update_countdown(self, uid: str, **fields) -> dict:
        """本地编辑：rev+1、rev_at 走混合逻辑钟。未知字段直接忽略。"""
        allowed = {"title", "day", "kind", "note", "remind", "remind_at", "sort",
                   "repeat", "lunar", "lunar_m", "lunar_d"}
        sets, args = [], []
        for key, value in fields.items():
            if key not in allowed:
                continue
            if key == "title":
                sets.append("title = ?")
                args.append(str(value or "").strip()[:120])
            elif key == "day":
                sets.append("day = ?")
                args.append(cd_mod.normalize_day(value))
            elif key == "kind":
                sets.append("kind = ?")
                args.append(value if value in cd_mod.KINDS else "countdown")
            elif key == "note":
                sets.append("note = ?")
                args.append(str(value or ""))
            elif key == "remind":
                sets.append("remind = ?")
                args.append(int(value or 0))
            elif key == "remind_at":
                sets.append("remind_at = ?")
                args.append(cd_mod.normalize_remind_at(value))
            elif key == "sort":
                sets.append("sort = ?")
                args.append(int(value or 0))
            elif key == "repeat":
                sets.append("repeat = ?")
                args.append(value if value in cd_mod.REPEATS else "none")
            elif key == "lunar":
                sets.append("lunar = ?")
                args.append(1 if (value and cd_mod.lunar_available()) else 0)
            elif key in ("lunar_m", "lunar_d"):
                sets.append(f"{key} = ?")
                args.append(int(value or 0))
        if not sets:
            return self.get_countdown(uid)
        # 农历列：直接给了农历月日就按它；否则在「公历锚点 / 农历开关」变化时从公历反推
        cur = self.get_countdown(uid)
        if ("day" in fields or "lunar" in fields) and not ("lunar_m" in fields and "lunar_d" in fields):
            day_now = cd_mod.normalize_day(fields.get("day", (cur or {}).get("day") or ""))
            lunar_now = 1 if fields.get("lunar", (cur or {}).get("lunar") or 0) else 0
            lm, ld = self._lunar_cols(day_now, lunar_now)
            sets += ["lunar_m = ?", "lunar_d = ?"]
            args += [lm, ld]
        sets += ["rev = rev + 1", "rev_at = ?", "device_id = ?", "updated_at = ?"]
        args += [self._hlc_next(), self.sync_device_id(), now_ms(), uid]
        self._execute(f"UPDATE countdowns SET {', '.join(sets)} WHERE uid = ?", tuple(args))
        self._emit_change("countdowns")
        return self.get_countdown(uid)

    def delete_countdown(self, uid: str) -> bool:
        """删除 = 墓碑（参与 LWW）。封面的引用同时重算，别让图片永远回收不掉。"""
        row = self.get_countdown(uid)
        if not row:
            return False
        self._execute(
            "UPDATE countdowns SET deleted_at = ?, rev = rev + 1, rev_at = ?, "
            "device_id = ?, updated_at = ? WHERE uid = ?",
            (now_ms(), self._hlc_next(), self.sync_device_id(), now_ms(), uid))
        if row.get("cover_sha"):
            self.recount_blob_refs(row["cover_sha"])
        self._emit_change("countdowns")
        return True

    # ---------- 封面 ----------

    def recount_blob_refs(self, sha256: str):
        """重算某个 blob 的引用数 = 活着的附件数 + 活着的倒数日封面数。

        幂等：重复拉取/多次改封面都不会把引用数算歪（加减法则会）。
        附件侧的 `_blob_ref` 仍按增量走，这里重算顺带把它也纠正回来。
        """
        sha = (sha256 or "").strip()
        if not sha:
            return
        with self._lock:
            a = self._db.execute(
                "SELECT COUNT(*) AS n FROM attachments WHERE sha256 = ? AND deleted_at IS NULL",
                (sha,)).fetchone()["n"]
            c = self._db.execute(
                "SELECT COUNT(*) AS n FROM countdowns WHERE cover_sha = ? AND deleted_at IS NULL",
                (sha,)).fetchone()["n"]
            self._db.execute("UPDATE blobs SET refs = ? WHERE sha256 = ?", (int(a) + int(c), sha))
            self._commit()

    def set_countdown_cover(self, uid: str, blob: dict) -> dict:
        """换封面：先接新引用、再放旧引用，最后各自重算一次。"""
        row = self.get_countdown(uid)
        if not row:
            return None
        sha = str((blob or {}).get("sha256") or "")
        if not sha or not self.get_blob(sha):
            return row
        old = row.get("cover_sha") or ""
        self._execute(
            "UPDATE countdowns SET cover_sha = ?, rev = rev + 1, rev_at = ?, "
            "device_id = ?, updated_at = ? WHERE uid = ?",
            (sha, self._hlc_next(), self.sync_device_id(), now_ms(), uid))
        self.recount_blob_refs(sha)
        if old and old != sha:
            self.recount_blob_refs(old)
        return self.get_countdown(uid)

    def clear_countdown_cover(self, uid: str) -> dict:
        row = self.get_countdown(uid)
        if not row:
            return None
        old = row.get("cover_sha") or ""
        self._execute(
            "UPDATE countdowns SET cover_sha = '', rev = rev + 1, rev_at = ?, "
            "device_id = ?, updated_at = ? WHERE uid = ?",
            (self._hlc_next(), self.sync_device_id(), now_ms(), uid))
        if old:
            self.recount_blob_refs(old)
        return self.get_countdown(uid)

    # ---------- 提醒 ----------

    def due_countdown_reminders(self, today_iso: str, hhmm: str) -> list:
        """今天该提醒、且已到点、今天还没提醒过的条目。

        触发日由 countdowns.trigger_date 统一算（纪念日按年循环），
        reminded_on 记的是**触发日**，所以纪念日明年同一天会自然再提醒一次。
        """
        rows = self._fetch_all(
            "SELECT * FROM countdowns WHERE deleted_at IS NULL AND remind > 0 "
            "AND reminded_on <> ?", (today_iso,), self._countdown_row)
        today = cd_mod.parse_day(today_iso)
        out = []
        for r in rows:
            occ = cd_mod.next_occurrence(r, today)      # 循环条目看这一次的发生日
            if occ is None:
                continue
            trig = occ - timedelta(days=max(0, to_int(r.get("remind"))))
            if trig != today:
                continue
            if cd_mod.normalize_remind_at(r.get("remind_at")) > (hhmm or "00:00"):
                continue
            out.append(r)
        return out

    def mark_countdown_reminded(self, uid: str, trigger_iso: str):
        """只写 reminded_on：这不是用户可见内容，不推进 rev/rev_at，避免无谓的同步。"""
        self._execute("UPDATE countdowns SET reminded_on = ? WHERE uid = ?",
                      (trigger_iso, uid))

    # ---------- 同步 ----------

    def apply_remote_countdown(self, row: dict) -> str:
        """远端条目按原样落库（保留它的 rev/rev_at，后续比较才稳定）。
        时间/数字列过 to_int；deleted_at 的 NULL 语义保留（活 = NULL）。"""
        uid = str((row or {}).get("uid") or "")
        if not uid:
            return "skipped"
        t = to_int(row.get("updated_at")) or to_int(row.get("rev_at")) or now_ms()
        raw_deleted = row.get("deleted_at")
        deleted_ms = None if raw_deleted is None else to_int(raw_deleted)
        cover = str(row.get("cover_sha") or "")
        self._execute(
            "INSERT INTO countdowns (uid, title, day, kind, note, cover_sha, remind, "
            "remind_at, repeat, lunar, lunar_m, lunar_d, reminded_on, sort, device_id, rev, "
            "rev_at, created_at, updated_at, deleted_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(uid) DO UPDATE SET title = excluded.title, day = excluded.day, "
            "kind = excluded.kind, note = excluded.note, cover_sha = excluded.cover_sha, "
            "remind = excluded.remind, remind_at = excluded.remind_at, "
            "repeat = excluded.repeat, lunar = excluded.lunar, "
            "lunar_m = excluded.lunar_m, lunar_d = excluded.lunar_d, "
            "sort = excluded.sort, device_id = excluded.device_id, rev = excluded.rev, "
            "rev_at = excluded.rev_at, updated_at = excluded.updated_at, "
            "deleted_at = excluded.deleted_at",
            (uid, row.get("title") or "", cd_mod.normalize_day(row.get("day")),
             row.get("kind") if row.get("kind") in cd_mod.KINDS else "countdown",
             row.get("note") or "", cover, to_int(row.get("remind")),
             cd_mod.normalize_remind_at(row.get("remind_at")),
             row.get("repeat") if row.get("repeat") in cd_mod.REPEATS else "none",
             to_int(row.get("lunar")), to_int(row.get("lunar_m")), to_int(row.get("lunar_d")),
             to_int(row.get("sort")), row.get("device_id") or "", to_int(row.get("rev")) or 1,
             to_int(row.get("rev_at")), to_int(row.get("created_at")) or t, t,
             deleted_ms))
        if cover:
            # 对端带着封面过来的：blob 行已由快照合并建好，这里把引用数补上，
            # 否则下载队列按 refs>0 过滤，图片永远拉不下来
            self.recount_blob_refs(cover)
        return "applied"
