"""笔记与版本历史（冲突副本）的存取 Mixin，由 storage_core.Storage 组合。"""
import re

from .util import now_ms


class NotesStorageMixin:
    # ---------- 笔记 ----------

    @staticmethod
    def _note_word_count(body: str) -> int:
        return len(re.sub(r"\s", "", body or ""))

    @staticmethod
    def _note_folder_name(name) -> str:
        """分组名归一：折叠空白、限长；空串表示未分组。"""
        return " ".join(str(name or "").split())[:60]

    @staticmethod
    def _note_row(row) -> dict:
        d = dict(row)
        d["pinned"] = bool(d.get("pinned"))
        d["deleted"] = d.get("deleted_at") is not None
        wc = d.get("word_count")
        if wc is None:
            d["word_count"] = NotesStorageMixin._note_word_count(d.get("body") or "")
        return d

    def add_note(self, title: str = "", body: str = "", tags="", day: str = "",
                 pinned: bool = False, folder: str = "", device_id: str = None,
                 uid=None, rev=None, rev_at=None, created_at=None, updated_at=None,
                 deleted_at=None) -> dict:
        """新建笔记。rev/rev_at/uid/device_id 参数供同步按远端原样落库；
        本地创建不用传（自动盖本机设备戳）。"""
        import uuid
        t = now_ms()
        if isinstance(tags, (list, tuple)):
            tags = ",".join(str(x).strip() for x in tags if str(x).strip())
        note_uid = uid or str(uuid.uuid4())
        if device_id is None:
            device_id = self.sync_device_id()
        with self._lock:
            if rev_at is None:
                rev_at = self._hlc_next()
            self._db.execute(
                "INSERT INTO notes (uid, title, body, tags, folder, day, pinned, word_count, "
                "device_id, rev, rev_at, created_at, updated_at, deleted_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (note_uid, (title or "").strip()[:200], body or "",
                 (tags or "").strip()[:500],
                 self._note_folder_name(folder), (day or "").strip(),
                 1 if pinned else 0, self._note_word_count(body or ""),
                 device_id or "", rev if rev is not None else 1, rev_at,
                 created_at or t, updated_at or t, deleted_at))
            self._db.commit()
        return self.get_note(note_uid)

    def get_note(self, uid: str, row_by: str = "uid"):
        return self._fetch_one("SELECT * FROM notes WHERE uid = ?",
                               (uid,), self._note_row)

    def update_note(self, uid: str, title=None, body=None, tags=None,
                    day=None, pinned=None, folder=None) -> dict:
        """本地编辑：rev+1、rev_at 走混合逻辑钟。返回更新后的笔记，不存在返回 None。"""
        sets, args = [], []
        if title is not None:
            sets.append("title = ?")
            args.append(str(title).strip()[:200])
        if body is not None:
            sets.append("body = ?")
            args.append(str(body))
            sets.append("word_count = ?")
            args.append(self._note_word_count(str(body)))
        if tags is not None:
            t = ",".join(str(x).strip() for x in tags) if isinstance(tags, (list, tuple)) \
                else str(tags)
            sets.append("tags = ?")
            args.append(t.strip()[:500])
        if day is not None:
            sets.append("day = ?")
            args.append(str(day).strip())
        if pinned is not None:
            sets.append("pinned = ?")
            args.append(1 if pinned else 0)
        if folder is not None:
            sets.append("folder = ?")
            args.append(self._note_folder_name(folder))
        if not sets:
            return self.get_note(uid)
        with self._lock:
            rev_at = self._hlc_next()
            row = self._db.execute("SELECT rev FROM notes WHERE uid = ?", (uid,)).fetchone()
            if row is None:
                return None
            sets += ["rev = ?", "rev_at = ?", "updated_at = ?", "device_id = ?"]
            args += [row["rev"] + 1, rev_at, now_ms(), self.sync_device_id()]
            self._db.execute(f"UPDATE notes SET {', '.join(sets)} WHERE uid = ?",
                             (*args, uid))
            self._db.commit()
        return self.get_note(uid)

    def delete_note(self, uid: str):
        """删除 = 写墓碑（参与 LWW，同步到哪台都不会复活）。

        笔记 + 附件 + blob 引用计数是三个表的联动写，收进 transaction()：
        中途失败整体回滚，不留「笔记没了附件还在」的半截（裸写法异常时
        半截事务会被下一个无关 commit 冲进库）。"""
        with self._lock:
            row = self._db.execute(
                "SELECT rev FROM notes WHERE uid = ? AND deleted_at IS NULL", (uid,)).fetchone()
            if row is None:
                return None
            rev_at = self._hlc_next()
            t = now_ms()
            with self.transaction():
                self._db.execute(
                    "UPDATE notes SET deleted_at = ?, rev = rev + 1, rev_at = ?, "
                    "updated_at = ?, device_id = ? WHERE uid = ?",
                    (t, rev_at, t, self.sync_device_id(), uid))
                # 附件跟着笔记一起走：不递减 refs 的话这些字节永远被当作还在用，回收不掉
                atts = self._db.execute(
                    "SELECT sha256 FROM attachments "
                    "WHERE note_uid = ? AND deleted_at IS NULL", (uid,)).fetchall()
                if atts:
                    att_rev = self._hlc_next()
                    self._db.execute(
                        "UPDATE attachments SET deleted_at = ?, rev_at = ?, device_id = ? "
                        "WHERE note_uid = ? AND deleted_at IS NULL",
                        (t, att_rev, self.sync_device_id(), uid))
                    for a in atts:
                        self._blob_ref(a["sha256"], -1)
        return self.get_note(uid)

    def _note_filters(self, view: str, q: str, tag: str, args: list) -> str:
        conds = []
        view = view or "all"
        if view == "today":
            import datetime as _dt
            start = int(_dt.datetime.combine(_dt.date.today(),
                                             _dt.time.min).timestamp() * 1000)
            conds.append("updated_at >= ?")
            args.append(start)
        elif view == "recent7":
            conds.append("updated_at >= ?")
            args.append(now_ms() - 7 * 86_400_000)
        if tag:
            # 标签独立于 view 生效：任意视图（全部/今天/近7天）下都可叠加标签筛选
            conds.append("(',' || tags || ',') LIKE ?")
            args.append(f"%,{tag},%")
        if q:
            cond, cond_args = self._search_cond(
                "note", "uid", q, ("title", "body", "tags"), numeric=False)
            conds.append(cond)
            args.extend(cond_args)
        return (" AND " + " AND ".join(conds)) if conds else ""

    def notes(self, view: str = "all", q: str = None, tag: str = None,
              limit: int = 50, offset: int = 0) -> list:
        args: list = []
        where = self._note_filters(view, q, tag, args)
        return self._fetch_all(
            f"SELECT * FROM notes WHERE deleted_at IS NULL{where} "
            "ORDER BY pinned DESC, updated_at DESC LIMIT ? OFFSET ?",
            (*args, max(1, int(limit)), max(0, int(offset))), self._note_row)

    def count_notes(self, view: str = "all", q: str = None, tag: str = None) -> int:
        args: list = []
        where = self._note_filters(view, q, tag, args)
        row = self._fetch_one(
            f"SELECT COUNT(*) AS n FROM notes WHERE deleted_at IS NULL{where}", args)
        return row["n"] if row else 0

    # ---------- 笔记分组 ----------

    def note_group_list(self) -> list:
        """分组清单（含空分组），并补上远端笔记带来的、尚未本地建组的分组名。"""
        rows = self._fetch_all(
            "SELECT name FROM note_groups ORDER BY created_at ASC, name ASC")
        counts = {
            r["folder"]: int(r["n"] or 0)
            for r in self._fetch_all(
                "SELECT folder, COUNT(*) AS n FROM notes "
                "WHERE deleted_at IS NULL AND folder != '' GROUP BY folder")
        }
        names = [r["name"] for r in rows]
        for name in sorted(counts):
            if name not in names:
                names.append(name)
        return [{"name": n, "count": counts.get(n, 0)} for n in names]

    def note_ungrouped_count(self) -> int:
        row = self._fetch_one(
            "SELECT COUNT(*) AS n FROM notes WHERE deleted_at IS NULL AND folder = ''")
        return int(row["n"] or 0) if row else 0

    def create_note_group(self, name: str):
        name = self._note_folder_name(name)
        if not name:
            return None
        with self._lock:
            self._db.execute(
                "INSERT OR IGNORE INTO note_groups (name, created_at) VALUES (?, ?)",
                (name, now_ms()))
            self._db.commit()
            row = self._db.execute(
                "SELECT COUNT(*) AS n FROM notes "
                "WHERE deleted_at IS NULL AND folder = ?", (name,)).fetchone()
        return {"name": name, "count": int(row["n"] or 0) if row else 0}

    def delete_note_group(self, name: str) -> int:
        """删分组：组内笔记移回未分组（作为一次本地写，rev/rev_at 正常推进）。"""
        name = self._note_folder_name(name)
        if not name:
            return 0
        with self._lock:
            rows = self._db.execute(
                "SELECT uid FROM notes WHERE folder = ? AND deleted_at IS NULL",
                (name,)).fetchall()
            if rows:
                rev_at = self._hlc_next()
                t = now_ms()
                device = self.sync_device_id()
                self._db.executemany(
                    "UPDATE notes SET folder = '', rev = rev + 1, rev_at = ?, "
                    "updated_at = ?, device_id = ? WHERE uid = ?",
                    [(rev_at, t, device, r["uid"]) for r in rows])
            self._db.execute("DELETE FROM note_groups WHERE name = ?", (name,))
            self._db.commit()
            return len(rows)

    def note_file_counts(self) -> dict:
        """各笔记的非图片附件数（列表徽标用）：一条聚合查询替代逐篇 N+1。"""
        rows = self._fetch_all(
            "SELECT note_uid, COUNT(*) AS n FROM attachments "
            "WHERE deleted_at IS NULL AND kind != 'image' "
            "GROUP BY note_uid")
        return {r["note_uid"]: r["n"] for r in rows}

    def note_tags(self, limit: int = 50) -> list:
        """笔记标签清单（带使用数），按使用数降序。"""
        rows = self._fetch_all(
            "SELECT tags FROM notes WHERE deleted_at IS NULL AND tags != ''")
        counts: dict = {}
        for r in rows:
            for t in str(r["tags"] or "").split(","):
                t = t.strip()
                if t:
                    counts[t] = counts.get(t, 0) + 1
        out = [{"tag": k, "count": v} for k, v in counts.items()]
        out.sort(key=lambda x: (-x["count"], x["tag"]))
        return out[:limit]

    def search_notes(self, q: str, limit: int = 6) -> list:
        q = (q or "").strip()
        if not q:
            return []
        args: list = []
        cond, cond_args = self._search_cond(
            "note", "uid", q, ("title", "body", "tags"), numeric=False)
        return self._fetch_all(
            f"SELECT * FROM notes WHERE deleted_at IS NULL AND {cond} "
            "ORDER BY updated_at DESC LIMIT ?", (*cond_args, *args, limit), self._note_row)


    # ---------- 笔记版本（冲突副本） ----------

    def add_note_revision(self, note: dict, reason: str = "conflict") -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO note_revisions (note_uid, title, body, tags, day, rev, rev_at, "
                "device_id, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (note.get("uid") or "", note.get("title") or "", note.get("body") or "",
                 note.get("tags") or "", note.get("day") or "",
                 int(note.get("rev") or 0), int(note.get("rev_at") or 0),
                 note.get("device_id") or "", reason, now_ms()))
            # 每篇上限 20 条，超出删最旧
            self._db.execute(
                "DELETE FROM note_revisions WHERE note_uid = ? AND id NOT IN ("
                "SELECT id FROM note_revisions WHERE note_uid = ? "
                "ORDER BY created_at DESC, id DESC LIMIT 20)",
                (note.get("uid") or "", note.get("uid") or ""))
            self._db.commit()
            return cur.lastrowid

    def note_revisions(self, uid: str, limit: int = 20) -> list:
        return self._fetch_all(
            "SELECT * FROM note_revisions WHERE note_uid = ? "
            "ORDER BY created_at DESC, id DESC LIMIT ?", (uid, max(1, int(limit))))

    def all_note_revisions(self, limit: int = 50) -> list:
        return self._fetch_all(
            "SELECT * FROM note_revisions ORDER BY created_at DESC, id DESC LIMIT ?",
            (max(1, int(limit)),))

    def get_note_revision(self, rid: int):
        return self._fetch_one("SELECT * FROM note_revisions WHERE id = ?", (rid,))

    def restore_note_revision(self, rid: int):
        """把旧版本内容恢复为一次新的本地编辑（rev/rev_at 继续走本机时钟）。"""
        rev = self.get_note_revision(rid)
        if not rev:
            return None
        return self.update_note(rev["note_uid"], title=rev["title"], body=rev["body"],
                                tags=rev["tags"], day=rev["day"])

