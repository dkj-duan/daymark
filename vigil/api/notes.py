"""笔记与附件。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import os
import traceback

from .common import (
    ApiError,
    _clamp_int,
)


class NotesApiMixin:

    # ---------- 笔记 ----------

    def _note_full(self, note):
        """笔记 + 附件（带本机文件 url；缺字节时前端按 download_state 出卡片）。"""
        if not note:
            return note
        out = dict(note)
        atts = []
        for a in self.storage.note_attachments(note["uid"]):
            a = dict(a)
            a["url"] = f"/api/notes/file/{a['sha256']}"
            atts.append(a)
        out["attachments"] = atts
        return out

    def note_list(self, match, query, body):
        view = self._q1(query, "view", "all")
        q = self._q1(query, "q").strip()
        tag = self._q1(query, "tag").strip()
        folder = self._q1(query, "folder") if "folder" in query else None
        page = _clamp_int(self._q1(query, "page", "1"), 1, 10 ** 9, 1)
        page_size = _clamp_int(self._q1(query, "page_size", "50"), 1, 200, 50)
        rows = self.storage.notes(view=view, q=q or None, tag=tag or None,
                                  limit=page_size, offset=(page - 1) * page_size,
                                  folder=folder)
        file_counts = self.storage.note_file_counts()
        slim_keys = ("uid", "title", "tags", "folder", "pinned", "word_count",
                     "device_id", "rev", "rev_at", "created_at", "updated_at")
        # 列表只发摘要与计数，不发全量正文/附件明细（点击时详情接口按需加载），
        # 100 篇的 payload 从 ~300KB 降到 ~20KB
        items = []
        for n in rows:
            it = {k: n.get(k) for k in slim_keys}
            from .. import notes as notes_mod
            it["excerpt"] = (self._snippet(n.get("body"), q, 160) if q
                             else notes_mod.md_excerpt(n.get("body"), 160))
            it["file_count"] = file_counts.get(n["uid"], 0)
            items.append(it)
        return 200, {
            "items": items,
            "total": self.storage.count_notes(view=view, q=q or None, tag=tag or None, folder=folder),
            "tags": self.storage.note_tags(),
            "groups": self.storage.note_group_list(),
            "ungrouped": self.storage.note_ungrouped_count(),
            "blob_states": self.storage.blob_state_counts(),
        }

    def note_create(self, match, query, body):
        note = self.storage.add_note(
            title=str(body.get("title") or ""),
            body=str(body.get("body") or ""),
            tags=body.get("tags") or "",
            folder=body.get("folder") or "",
            day=str(body.get("day") or ""))
        return 200, {"note": self._note_full(note)}

    def note_get(self, match, query, body):
        note = self.storage.get_note(match.group(1))
        if not note or note["deleted"]:
            raise ApiError(404, "笔记不存在或已删除")
        return 200, {"note": self._note_full(note)}

    def note_backlinks(self, match, query, body):
        uid = match.group(1)
        note = self.storage.get_note(uid)
        if not note or note["deleted"]:
            raise ApiError(404, "笔记不存在或已删除")
        return 200, {"items": self.storage.note_backlinks(uid)}

    def note_recent(self, match, query, body):
        return 200, {"items": self.storage.recent_notes()}

    def note_graph(self, match, query, body):
        limit = _clamp_int(self._q1(query, "limit", "240"), 10, 500, 240)
        return 200, self.storage.note_knowledge_graph(limit=limit)

    def note_template_list(self, match, query, body):
        return 200, {"items": self.storage.list_note_templates()}

    def note_template_create(self, match, query, body):
        b = body or {}
        try:
            item = self.storage.add_note_template(
                name=str(b.get("name") or ""),
                body=str(b.get("body") or ""),
                category=str(b.get("category") or "自定义"),
                description=str(b.get("description") or ""),
                folder=str(b.get("folder") or ""),
                tags=str(b.get("tags") or ""),
            )
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"item": item}

    def note_template_update(self, match, query, body):
        tid = int(match.group(1))
        b = body or {}
        try:
            item = self.storage.update_note_template(
                tid,
                name=b.get("name") if "name" in b else None,
                body=b.get("body") if "body" in b else None,
                category=b.get("category") if "category" in b else None,
                description=b.get("description") if "description" in b else None,
                folder=b.get("folder") if "folder" in b else None,
                tags=b.get("tags") if "tags" in b else None,
            )
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        if not item:
            raise ApiError(404, "模板不存在")
        return 200, {"item": item}

    def note_template_delete(self, match, query, body):
        tid = int(match.group(1))
        if not self.storage.delete_note_template(tid):
            raise ApiError(404, "模板不存在")
        return 200, {"ok": True}

    def note_visit(self, match, query, body):
        if not self.storage.touch_note_visit(match.group(1)):
            raise ApiError(404, "笔记不存在或已删除")
        return 200, {"ok": True}

    def note_create_todo(self, match, query, body):
        uid = match.group(1)
        fields = self._todo_input(body)
        title = fields.pop("title", "")
        if not title:
            raise ApiError(400, "待办标题不能为空")
        with self.storage.transaction():
            note = self.storage.get_note(uid)
            if not note or note["deleted"]:
                raise ApiError(404, "来源笔记不存在或已删除")
            tid = self.storage.add_todo(title, source="note", source_note_uid=uid, **fields)
        return 200, {"item": self.storage.get_todo(tid)}

    def note_update(self, match, query, body):
        uid = match.group(1)
        try:
            note = self.storage.update_note(
                uid,
                title=body.get("title") if "title" in body else None,
                body=body.get("body") if "body" in body else None,
                tags=body.get("tags") if "tags" in body else None,
                day=body.get("day") if "day" in body else None,
                pinned=body.get("pinned") if "pinned" in body else None,
                folder=body.get("folder") if "folder" in body else None,
                expected=self._note_expected(body))
        except ValueError as exc:
            raise ApiError(409, str(exc)) from exc
        if note is None:
            raise ApiError(404, "笔记不存在")
        return 200, {"note": self._note_full(note)}

    def note_delete(self, match, query, body):
        note = self.storage.delete_note(match.group(1))
        if note is None:
            raise ApiError(404, "笔记不存在")
        return 200, {"ok": True, "note": note}

    def note_trash_list(self, match, query, body):
        items = self.storage.trashed_notes()
        return 200, {"items": [{key: n[key] for key in
                               ("uid", "title", "deleted_at", "folder")}
                              for n in items]}

    def note_trash_delete(self, match, query, body):
        if not self.storage.purge_deleted_note(match.group(1)):
            raise ApiError(404, "回收站中没有这篇笔记")
        return 200, {"ok": True}

    def note_trash_restore(self, match, query, body):
        note = self.storage.restore_deleted_note(match.group(1))
        if note is None:
            raise ApiError(404, "回收站中没有这篇笔记")
        return 200, {"note": self._note_full(note)}

    def note_tags_list(self, match, query, body):
        return 200, {"tags": self.storage.note_tags()}

    @staticmethod
    def _note_group_name(body, field: str = "name") -> str:
        name = str(body.get(field) or "").strip()
        if not name:
            raise ApiError(400, "分组名称不能为空")
        if len(name) > 60:
            raise ApiError(400, "分组名称最多 60 个字")
        if name == "未分组":
            raise ApiError(400, "「未分组」是内置分组，请换一个名称")
        return name

    def note_group_create(self, match, query, body):
        name = self._note_group_name(body)
        group = self.storage.create_note_group(name)
        return 200, {"group": group, "groups": self.storage.note_group_list()}

    def note_group_rename(self, match, query, body):
        old_name = self._note_group_name(body, "old_name")
        new_name = self._note_group_name(body, "new_name")
        existing = {g["name"] for g in self.storage.note_group_list()}
        if old_name != new_name and new_name in existing:
            raise ApiError(400, f"分组「{new_name}」已存在，请换一个名称")
        moved = self.storage.rename_note_group(old_name, new_name)
        return 200, {"ok": True, "moved": moved, "old_name": old_name, "new_name": new_name,
                     "groups": self.storage.note_group_list(),
                     "ungrouped": self.storage.note_ungrouped_count()}

    def note_group_delete(self, match, query, body):
        name = self._note_group_name(body)
        moved = self.storage.delete_note_group(name)
        return 200, {"ok": True, "moved": moved,
                     "groups": self.storage.note_group_list(),
                     "ungrouped": self.storage.note_ungrouped_count()}

    def note_rev_list(self, match, query, body):
        return 200, {"items": self.storage.note_revisions(match.group(1), limit=20)}

    @staticmethod
    def _note_expected(body, required=False):
        expected = {}
        for key in ("rev", "rev_at", "device_id"):
            value = body.get(f"expected_{key}")
            if value is None and not required:
                continue
            wanted = str if key == "device_id" else int
            if isinstance(value, bool) or not isinstance(value, wanted):
                raise ApiError(400, "笔记版本标记无效")
            expected[key] = value
        return expected

    def note_draft_restore(self, match, query, body):
        expected = self._note_expected(body, required=True)
        keys = ("title", "body", "tags", "folder")
        if any(not isinstance(body.get(key), str) for key in keys):
            raise ApiError(400, "草稿内容无效")
        try:
            note = self.storage.recover_note_draft(
                match.group(1), {key: body[key] for key in keys}, expected)
        except ValueError as exc:
            raise ApiError(409, str(exc)) from exc
        if note is None:
            raise ApiError(404, "笔记不存在或已删除")
        return 200, {"note": self._note_full(note)}

    def note_rev_restore(self, match, query, body):
        uid, rid = match.group(1), int(match.group(2))
        rev = self.storage.get_note_revision(rid)
        if not rev or rev["note_uid"] != uid:
            raise ApiError(404, "版本不存在")
        expected = self._note_expected(body)
        try:
            note = self.storage.restore_note_revision(rid, expected=expected)
        except ValueError as exc:
            raise ApiError(409, str(exc)) from exc
        if note is None:
            raise ApiError(404, "版本不存在")
        return 200, {"note": self._note_full(note)}

    def note_orphan_stats(self, match, query, body):
        from .. import notes as notes_mod
        return 200, notes_mod.orphan_stats(self.storage)

    def note_orphan_purge(self, match, query, body):
        """清理本机未引用的附件字节（云端不动）；由设置页显式点一下才执行。"""
        from .. import notes as notes_mod
        return 200, notes_mod.purge_orphans(self.storage)

    def note_att_update(self, match, query, body):
        att = self.storage.update_attachment(
            match.group(1),
            caption=body.get("caption") if "caption" in body else None,
            position=body.get("position") if "position" in body else None)
        if att is None:
            raise ApiError(404, "附件不存在")
        return 200, {"attachment": att}

    def note_att_delete(self, match, query, body):
        att = self.storage.delete_attachment(match.group(1))
        if att is None:
            raise ApiError(404, "附件不存在")
        return 200, {"ok": True, "attachment": att}

    def note_att_fetch(self, match, query, body):
        """手动拉取一个远端附件（视频/大图）：入队并立刻唤醒同步线程。"""
        from .. import notes as notes_mod
        att = self.storage.get_attachment(match.group(1))
        if not att:
            raise ApiError(404, "附件不存在")
        blob = self.storage.get_blob(att["sha256"])
        if not blob:
            raise ApiError(404, "找不到附件记录")
        if not os.path.isfile(notes_mod.blob_abspath(self.storage, blob)):
            if not self.storage.request_blob_download(att["sha256"]):
                raise ApiError(400, "附件已在下载队列中")
        self._kick_sync()
        return 200, {"ok": True,
                     "blob": self.storage.get_blob(att["sha256"])}

    def note_file_save(self, query, tmp_path):
        """app.py 流式接收完附件字节后调用：tmp 归位入库并挂到笔记上。
        返回 (status, data)。query 取自 parse_qs（值是列表）。"""
        uid = str((query.get("note") or [""])[0]).strip()
        name = os.path.basename(str((query.get("name") or [""])[0]))[:255]
        note = self.storage.get_note(uid)
        if not note or note["deleted"]:
            raise ApiError(404, "笔记不存在，先保存笔记再上传附件")
        from .. import notes as notes_mod
        ext = os.path.splitext(name)[1].lower()
        if ext not in getattr(notes_mod, "IMAGE_EXTS", set()):
            raise ApiError(400, "笔记只支持插入图片")
        blob, _created = notes_mod.ingest_tmp(self.storage, tmp_path, name)
        att = self.storage.attachment_by_sha(uid, blob["sha256"])
        if att is None:
            att = notes_mod.attach_to_note(self.storage, uid, blob, name)
        att = dict(att)
        att["url"] = f"/api/notes/file/{att['sha256']}"
        return 200, {"ok": True, "attachment": att,
                     "blob": {"sha256": blob["sha256"], "size": blob["size"],
                              "mime": blob["mime"], "ext": blob["ext"]}}

    def _kick_sync(self):
        """让调度器尽快跑一轮同步（附件点击拉取后不用等下一个周期）。"""
        try:
            if self.scheduler is not None and hasattr(self.scheduler, "kick_sync"):
                self.scheduler.kick_sync()
        except Exception:
            traceback.print_exc()
