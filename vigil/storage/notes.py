"""笔记与版本历史（冲突副本）的存取 Mixin，由 storage_core.Storage 组合。"""
import re

from .util import now_ms
from .note_lineage import encode_ancestry

_REVISION_COLUMNS = "rev, rev_at, device_id, ancestry"
_REVISION_UPDATE = "rev = rev + 1, rev_at = ?, updated_at = ?, device_id = ?, ancestry = ?"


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
        d.pop("ancestry", None)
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
            self._commit()
        self._emit_change("notes")
        return self.get_note(note_uid)

    def get_note(self, uid: str, row_by: str = "uid"):
        return self._fetch_one("SELECT * FROM notes WHERE uid = ?",
                               (uid,), self._note_row)

    def _next_note_revision(self, row, timestamp=None) -> tuple:
        device = self.sync_device_id()
        return (self._hlc_next(after=row["rev_at"]), timestamp if timestamp is not None else now_ms(),
                device, encode_ancestry(row["ancestry"], parent=row))

    def update_note(self, uid: str, title=None, body=None, tags=None,
                    day=None, pinned=None, folder=None, expected=None) -> dict:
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
            row = self._db.execute(
                f"SELECT {_REVISION_COLUMNS} FROM notes WHERE uid = ? AND deleted_at IS NULL", (uid,)).fetchone()
            if row is None:
                return None
            if expected and any(row[key] != value for key, value in expected.items()):
                raise ValueError("笔记已在别处更新，请比较后再保存")
            sets.append(_REVISION_UPDATE)
            args.extend(self._next_note_revision(row))
            self._db.execute(f"UPDATE notes SET {', '.join(sets)} WHERE uid = ?",
                             (*args, uid))
            self._commit()
        self._emit_change("notes")
        return self.get_note(uid)

    def delete_note(self, uid: str):
        """删除 = 写墓碑（参与 LWW，同步到哪台都不会复活）。

        笔记 + 附件 + blob 引用计数是三个表的联动写，收进 transaction()：
        中途失败整体回滚，不留「笔记没了附件还在」的半截（裸写法异常时
        半截事务会被下一个无关 commit 冲进库）。"""
        with self._lock:
            row = self._db.execute(
                f"SELECT {_REVISION_COLUMNS} FROM notes WHERE uid = ? AND deleted_at IS NULL", (uid,)).fetchone()
            if row is None:
                return None
            last_deleted = self._db.execute(
                "SELECT MAX(deleted_at) AS t FROM attachments WHERE note_uid = ?", (uid,)
            ).fetchone()["t"]
            # 同毫秒单独删除的附件不属于这次删除，恢复时不能误复活。
            t = max(now_ms(), (last_deleted or 0) + 1)
            with self.transaction():
                self._db.execute(
                    f"UPDATE notes SET deleted_at = ?, {_REVISION_UPDATE} WHERE uid = ?",
                    (t, *self._next_note_revision(row, t), uid))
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
                self._emit_change("notes")
        return self.get_note(uid)

    def trashed_notes(self):
        return self._fetch_all(
            "SELECT * FROM notes WHERE deleted_at > 0 ORDER BY deleted_at DESC",
            (), self._note_row)

    def purge_deleted_note(self, uid: str):
        """保留同步墓碑，清除回收站内容；负时间戳标记不可恢复。"""
        with self.transaction():
            row = self._db.execute(
                f"SELECT {_REVISION_COLUMNS} FROM notes WHERE uid = ? AND deleted_at > 0", (uid,)
            ).fetchone()
            if row is None:
                return False
            self._db.execute(
                "UPDATE notes SET title = '', body = '', tags = '', folder = '', day = '', "
                f"pinned = 0, word_count = 0, deleted_at = -1, {_REVISION_UPDATE} WHERE uid = ?",
                (*self._next_note_revision(row), uid))
            self._emit_change("notes")
        return True

    def restore_deleted_note(self, uid: str):
        """恢复删除时仍属于笔记的附件；之前单独删除的附件不复活。"""
        with self.transaction():
            row = self._db.execute(
                f"SELECT deleted_at, {_REVISION_COLUMNS} FROM notes WHERE uid = ? AND deleted_at > 0",
                (uid,)).fetchone()
            if row is None:
                return None
            deleted_at = row["deleted_at"]
            revision = self._next_note_revision(row)
            self._db.execute(
                f"UPDATE notes SET deleted_at = NULL, {_REVISION_UPDATE} WHERE uid = ?", (*revision, uid))
            attachments = self._db.execute(
                "SELECT sha256, name FROM attachments WHERE note_uid = ? AND deleted_at = ?",
                (uid, deleted_at)).fetchall()
            if attachments:
                self._db.execute(
                    "UPDATE attachments SET deleted_at = NULL, rev_at = ?, device_id = ? "
                    "WHERE note_uid = ? AND deleted_at = ?",
                    (self._hlc_next(), revision[2], uid, deleted_at))
                for attachment in attachments:
                    # 老版本可能已清理 blob 行；重建缺失状态以允许用户从云端拉取。
                    import os
                    self.ensure_blob(attachment["sha256"],
                                     ext=os.path.splitext(attachment["name"] or "")[1])
                    self._blob_ref(attachment["sha256"], 1)
            self._emit_change("notes")
        return self.get_note(uid)

    def _note_filters(self, view: str, q: str, tag: str, args: list, folder=None) -> str:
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
        if folder is not None:
            conds.append("folder = ?")
            args.append(folder)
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
              limit: int = 50, offset: int = 0, folder=None) -> list:
        args: list = []
        where = self._note_filters(view, q, tag, args, folder)
        return self._fetch_all(
            f"SELECT * FROM notes WHERE deleted_at IS NULL{where} "
            "ORDER BY pinned DESC, updated_at DESC, uid ASC LIMIT ? OFFSET ?",
            (*args, max(1, int(limit)), max(0, int(offset))), self._note_row)

    def count_notes(self, view: str = "all", q: str = None, tag: str = None,
                    folder=None) -> int:
        args: list = []
        where = self._note_filters(view, q, tag, args, folder)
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
            self._commit()
            row = self._db.execute(
                "SELECT COUNT(*) AS n FROM notes "
                "WHERE deleted_at IS NULL AND folder = ?", (name,)).fetchone()
        return {"name": name, "count": int(row["n"] or 0) if row else 0}

    def delete_note_group(self, name: str) -> int:
        """删分组：组内笔记移回未分组（作为一次本地写，rev/rev_at 正常推进）。"""
        name = self._note_folder_name(name)
        if not name:
            return 0
        with self.transaction():
            rows = self._db.execute(
                f"SELECT uid, {_REVISION_COLUMNS} FROM notes WHERE folder = ? AND deleted_at IS NULL",
                (name,)).fetchall()
            if rows:
                timestamp = now_ms()
                self._db.executemany(
                    f"UPDATE notes SET folder = '', {_REVISION_UPDATE} WHERE uid = ?",
                    [(*self._next_note_revision(row, timestamp), row["uid"]) for row in rows])
            self._db.execute("DELETE FROM note_groups WHERE name = ?", (name,))
            return len(rows)

    def rename_note_group(self, old_name: str, new_name: str) -> int:
        """重命名分组：更新分组表与组内所有未删除笔记（同步推进 rev/rev_at）。"""
        old_name = self._note_folder_name(old_name)
        new_name = self._note_folder_name(new_name)
        if not old_name or not new_name or old_name == new_name:
            return 0
        with self.transaction():
            old_row = self._db.execute(
                "SELECT created_at FROM note_groups WHERE name = ?",
                (old_name,)).fetchone()
            created_at = int(old_row["created_at"]) if old_row else now_ms()
            self._db.execute(
                "INSERT OR IGNORE INTO note_groups (name, created_at) VALUES (?, ?)",
                (new_name, created_at))
            self._db.execute("DELETE FROM note_groups WHERE name = ?", (old_name,))
            rows = self._db.execute(
                f"SELECT uid, {_REVISION_COLUMNS} FROM notes WHERE folder = ? AND deleted_at IS NULL",
                (old_name,)).fetchall()
            if rows:
                timestamp = now_ms()
                self._db.executemany(
                    f"UPDATE notes SET folder = ?, {_REVISION_UPDATE} WHERE uid = ?",
                    [(new_name, *self._next_note_revision(row, timestamp), row["uid"]) for row in rows])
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

    def note_backlinks(self, uid):
        from ..note_links import linked_note_ids
        candidates = self._fetch_all(
            "SELECT uid, title, folder, updated_at, body FROM notes "
            "WHERE deleted_at IS NULL AND uid != ? AND instr(body, ?) > 0 "
            "ORDER BY updated_at DESC, uid ASC", (uid, f"#/notes/{uid}"))
        return [{key: row[key] for key in ("uid", "title", "folder", "updated_at")}
                for row in candidates if uid in linked_note_ids(row["body"])]

    def touch_note_visit(self, uid):
        with self.transaction():
            last = self._db.execute("SELECT MAX(visited_at) AS t FROM note_visits").fetchone()["t"]
            visited_at = max(now_ms(), (last or 0) + 1)
            cur = self._db.execute(
                "INSERT INTO note_visits (note_uid, visited_at) "
                "SELECT uid, ? FROM notes WHERE uid = ? AND deleted_at IS NULL "
                "ON CONFLICT(note_uid) DO UPDATE SET visited_at = excluded.visited_at",
                (visited_at, uid))
            self._db.execute(
                "DELETE FROM note_visits WHERE note_uid NOT IN "
                "(SELECT note_uid FROM note_visits ORDER BY visited_at DESC, note_uid LIMIT 100)")
            return cur.rowcount > 0

    def recent_notes(self, limit=20):
        return self._fetch_all(
            "SELECT n.uid, n.title, n.folder, v.visited_at FROM note_visits v "
            "JOIN notes n ON n.uid = v.note_uid WHERE n.deleted_at IS NULL "
            "ORDER BY v.visited_at DESC, v.note_uid LIMIT ?", (limit,))


    # ---------- 笔记版本（冲突副本） ----------

    def add_note_revision(self, note: dict, reason: str = "conflict") -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO note_revisions (note_uid, title, body, tags, folder, day, rev, rev_at, "
                "device_id, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (note.get("uid") or "", note.get("title") or "", note.get("body") or "",
                 note.get("tags") or "", note.get("folder"), note.get("day") or "",
                 int(note.get("rev") or 0), int(note.get("rev_at") or 0),
                 note.get("device_id") or "", reason, now_ms()))
            # 每篇上限 20 条，超出删最旧
            self._db.execute(
                "DELETE FROM note_revisions WHERE note_uid = ? AND id NOT IN ("
                "SELECT id FROM note_revisions WHERE note_uid = ? "
                "ORDER BY created_at DESC, id DESC LIMIT 20)",
                (note.get("uid") or "", note.get("uid") or ""))
            self._commit()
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

    def recover_note_draft(self, uid, snapshot, expected):
        """以预览时的版本为前提恢复草稿，保留被替换的已保存内容。"""
        with self.transaction():
            current = self.get_note(uid)
            if not current or current["deleted"]:
                return None
            if any(current[key] != value for key, value in expected.items()):
                raise ValueError("笔记在预览后发生变化，请刷新后重新比较")
            self.add_note_revision(current, reason="before_draft_recovery")
            return self.update_note(uid, **snapshot)

    def restore_note_revision(self, rid: int, expected=None):
        """把旧版本内容恢复为一次新的本地编辑（rev/rev_at 继续走本机时钟）。"""
        with self.transaction():
            rev = self.get_note_revision(rid)
            if not rev:
                return None
            current = self.get_note(rev["note_uid"])
            if not current or current["deleted"]:
                return None
            if expected and any(current[key] != value for key, value in expected.items()):
                raise ValueError("笔记在预览后发生变化，请刷新后重新比较")
            self.add_note_revision(current, reason="before_restore")
            return self.update_note(rev["note_uid"], title=rev["title"], body=rev["body"],
                                    tags=rev["tags"], folder=rev["folder"], day=rev["day"])

    # ---------- 笔记模板库（内置 + 自定义） ----------

    BUILTIN_NOTE_TEMPLATES = (
        {
            "id": "builtin-postmortem",
            "builtin": True,
            "name": "排障复盘",
            "category": "运维排障",
            "description": "线上故障时间线、根因定位、止血与防复发清单",
            "folder": "排障复盘",
            "tags": "排障,复盘",
            "title_pattern": "【排障复盘】{{date}} ",
            "body": (
                "## 故障概览\n\n"
                "- **发生时间**：{{datetime}}\n"
                "- **影响范围**：\n"
                "- **发现渠道**：监控告警 / 用户反馈 / 日志巡检\n"
                "- **恢复耗时**：\n\n"
                "## 现象与时间线\n\n"
                "- `HH:MM` 发现异常：\n"
                "- `HH:MM` 定位原因：\n"
                "- `HH:MM` 止血恢复：\n\n"
                "## 根因分析\n\n"
                "1. 直接原因：\n"
                "2. 深层原因：\n\n"
                "## 临时止血与长期改进\n\n"
                "- [ ] 补齐告警阈值或健康探测\n"
                "- [ ] 补充回归测试或配置防呆\n"
                "- [ ] 沉淀运维操作文档\n"
            ),
        },
        {
            "id": "builtin-weekly",
            "builtin": True,
            "name": "周会纪要",
            "category": "会议协作",
            "description": "本周进展、关键结论、风险阻塞与下周行动项",
            "folder": "会议纪要",
            "tags": "周会,纪要",
            "title_pattern": "周会纪要 · {{date}}",
            "body": (
                "## 基本信息\n\n"
                "- **时间**：{{datetime}}\n"
                "- **参会人**：\n\n"
                "## 本周核心进展\n\n"
                "1. \n"
                "2. \n\n"
                "## 重点讨论与决策\n\n"
                "- **结论 1**：\n"
                "- **结论 2**：\n\n"
                "## 风险与阻塞\n\n"
                "- \n\n"
                "## 下周行动项（Action Items）\n\n"
                "- [ ] @负责人：事项描述（截止日）\n"
                "- [ ] @负责人：事项描述（截止日）\n"
            ),
        },
        {
            "id": "builtin-prd",
            "builtin": True,
            "name": "需求评审",
            "category": "研发设计",
            "description": "背景目标、核心流程、接口/表结构变更与边界异常",
            "folder": "需求评审",
            "tags": "需求,评审",
            "title_pattern": "【需求评审】{{date}} ",
            "body": (
                "## 1. 背景与目标\n\n"
                "- **业务痛点**：\n"
                "- **核心目标**：\n"
                "- **不在本期范围**：\n\n"
                "## 2. 核心流程与交互\n\n"
                "1. \n"
                "2. \n\n"
                "## 3. 技术方案与数据变更\n\n"
                "- **数据库 / 缓存**：\n"
                "- **接口协议**：\n"
                "- **兼容性与灰度**：\n\n"
                "## 4. 边界条件与异常处理\n\n"
                "- \n\n"
                "## 5. 排期与待确认问题\n\n"
                "- [ ] 待确认事项 1\n"
            ),
        },
        {
            "id": "builtin-adr",
            "builtin": True,
            "name": "架构决策 (ADR)",
            "category": "研发设计",
            "description": "记录重要技术选型背景、候选对比与权衡取舍",
            "folder": "架构决策",
            "tags": "ADR,架构",
            "title_pattern": "ADR-{{date}}：",
            "body": (
                "## 状态\n\n"
                "- **当前状态**：提议中 / 已采纳 / 已废弃\n"
                "- **决策日期**：{{date}}\n\n"
                "## 背景与约束\n\n"
                "描述推动本次架构决策的业务背景、性能/成本/团队约束。\n\n"
                "## 决策方案\n\n"
                "明确说明最终选定的技术方案及核心理由。\n\n"
                "## 备选方案对比\n\n"
                "| 方案 | 优点 | 缺点 / 风险 |\n"
                "| --- | --- | --- |\n"
                "| 方案 A（采纳） |  |  |\n"
                "| 方案 B |  |  |\n\n"
                "## 影响与后续动作\n\n"
                "- **正面收益**：\n"
                "- **已知代价**：\n"
                "- [ ] 落地改造任务\n"
            ),
        },
    )

    def list_note_templates(self) -> list[dict]:
        rows = self._fetch_all(
            "SELECT id, name, category, description, folder, tags, body, created_at, updated_at "
            "FROM note_templates ORDER BY updated_at DESC, id DESC LIMIT 100")
        custom = [{
            "id": int(r["id"]),
            "builtin": False,
            "name": r["name"] or "",
            "category": r["category"] or "自定义",
            "description": r["description"] or "",
            "folder": r["folder"] or "",
            "tags": r["tags"] or "",
            "title_pattern": r["name"] or "",
            "body": r["body"] or "",
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
        } for r in rows]
        return [dict(t) for t in self.BUILTIN_NOTE_TEMPLATES] + custom

    def add_note_template(self, name: str, body: str, *, category: str = "自定义",
                          description: str = "", folder: str = "", tags: str = "") -> dict:
        clean_name = str(name or "").strip()[:80]
        if not clean_name:
            raise ValueError("模板名称不能为空")
        now = now_ms()
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO note_templates (name, category, description, folder, tags, body, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (clean_name, str(category or "自定义").strip()[:40],
                 str(description or "").strip()[:200],
                 str(folder or "").strip()[:80],
                 str(tags or "").strip()[:200],
                 str(body or ""), now, now))
            tid = int(cur.lastrowid)
            self._commit()
        return {
            "id": tid, "builtin": False, "name": clean_name,
            "category": str(category or "自定义").strip()[:40],
            "description": str(description or "").strip()[:200],
            "folder": str(folder or "").strip()[:80],
            "tags": str(tags or "").strip()[:200],
            "title_pattern": clean_name,
            "body": str(body or ""), "created_at": now, "updated_at": now,
        }

    def update_note_template(self, tid: int, *, name=None, body=None, category=None,
                             description=None, folder=None, tags=None) -> dict | None:
        old = self._fetch_one("SELECT * FROM note_templates WHERE id = ?", (int(tid),))
        if not old:
            return None
        new_name = str(old["name"] if name is None else name).strip()[:80]
        if not new_name:
            raise ValueError("模板名称不能为空")
        new_cat = str(old["category"] if category is None else category).strip()[:40] or "自定义"
        new_desc = str(old["description"] if description is None else description).strip()[:200]
        new_folder = str(old["folder"] if folder is None else folder).strip()[:80]
        new_tags = str(old["tags"] if tags is None else tags).strip()[:200]
        new_body = str(old["body"] if body is None else body)
        now = now_ms()
        with self._lock:
            self._db.execute(
                "UPDATE note_templates SET name = ?, category = ?, description = ?, "
                "folder = ?, tags = ?, body = ?, updated_at = ? WHERE id = ?",
                (new_name, new_cat, new_desc, new_folder, new_tags, new_body, now, int(tid)))
            self._commit()
        return {
            "id": int(tid), "builtin": False, "name": new_name,
            "category": new_cat, "description": new_desc,
            "folder": new_folder, "tags": new_tags, "title_pattern": new_name,
            "body": new_body, "created_at": old["created_at"], "updated_at": now,
        }

    def delete_note_template(self, tid: int) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM note_templates WHERE id = ?", (int(tid),))
            self._commit()
            return cur.rowcount > 0

    # ---------- 轻量知识关联图谱（笔记双链 + 所属项目脉络） ----------

    def note_knowledge_graph(self, limit: int = 240) -> dict:
        from ..note_links import linked_note_ids
        from .. import notes as notes_mod

        cap = max(10, min(500, int(limit or 240)))
        rows = self._fetch_all(
            "SELECT uid, title, folder, tags, pinned, updated_at, body "
            "FROM notes WHERE deleted_at IS NULL "
            "ORDER BY pinned DESC, updated_at DESC LIMIT ?", (cap,))
        by_uid = {r["uid"]: r for r in rows}

        # 笔记 ↔ 笔记双链边
        edges: list[dict] = []
        degree: dict[str, int] = {uid: 0 for uid in by_uid}
        seen_links: set[tuple[str, str]] = set()
        for r in rows:
            src = r["uid"]
            for target in linked_note_ids(r.get("body") or ""):
                if target in by_uid and target != src and (src, target) not in seen_links:
                    seen_links.add((src, target))
                    edges.append({"source": src, "target": target, "kind": "link"})
                    degree[src] = degree.get(src, 0) + 1
                    degree[target] = degree.get(target, 0) + 1

        # 项目 ↔ 笔记归属边（名称来自 report_projects 表）
        proj_nodes: dict[str, dict] = {}
        proj_links = self._fetch_all(
            "SELECT project_id, note_uid FROM project_note_links")
        projects_meta: dict[str, str] = {}
        for r in self._fetch_all("SELECT id, name FROM report_projects"):
            projects_meta[str(r["id"])] = str(r.get("name") or r["id"])

        proj_edge_count = 0
        for row in proj_links:
            uid = str(row.get("note_uid") or "")
            pid = str(row.get("project_id") or "")
            if uid not in by_uid or not pid:
                continue
            node_id = f"proj:{pid}"
            if node_id not in proj_nodes:
                proj_nodes[node_id] = {
                    "id": node_id,
                    "kind": "project",
                    "project_id": pid,
                    "label": projects_meta.get(pid) or pid,
                    "degree": 0,
                }
            proj_nodes[node_id]["degree"] += 1
            degree[uid] = degree.get(uid, 0) + 1
            edges.append({"source": node_id, "target": uid, "kind": "project"})
            proj_edge_count += 1

        nodes: list[dict] = list(proj_nodes.values())
        for r in rows:
            uid = r["uid"]
            nodes.append({
                "id": uid,
                "kind": "note",
                "uid": uid,
                "label": (r.get("title") or "").strip() or "无标题",
                "folder": r.get("folder") or "",
                "tags": [t.strip() for t in str(r.get("tags") or "").split(",") if t.strip()],
                "pinned": bool(r.get("pinned")),
                "updated_at": r.get("updated_at"),
                "excerpt": notes_mod.md_excerpt(r.get("body"), 120),
                "degree": degree.get(uid, 0),
            })

        return {
            "nodes": nodes,
            "edges": edges,
            "stats": {
                "note_count": len(rows),
                "project_count": len(proj_nodes),
                "link_edge_count": len(seen_links),
                "project_edge_count": proj_edge_count,
            },
        }

