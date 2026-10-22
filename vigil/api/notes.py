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
        page = _clamp_int(self._q1(query, "page", "1"), 1, 10 ** 9, 1)
        page_size = _clamp_int(self._q1(query, "page_size", "50"), 1, 200, 50)
        rows = self.storage.notes(view=view, q=q or None, tag=tag or None,
                                  limit=page_size, offset=(page - 1) * page_size)
        file_counts = self.storage.note_file_counts()
        slim_keys = ("uid", "title", "tags", "folder", "pinned", "word_count",
                     "device_id", "rev", "rev_at", "created_at", "updated_at")
        # 列表只发摘要与计数，不发全量正文/附件明细（点击时详情接口按需加载），
        # 100 篇的 payload 从 ~300KB 降到 ~20KB
        items = []
        for n in rows:
            it = {k: n.get(k) for k in slim_keys}
            from .. import notes as notes_mod
            it["excerpt"] = notes_mod.md_excerpt(n.get("body"), 160)
            it["file_count"] = file_counts.get(n["uid"], 0)
            items.append(it)
        return 200, {
            "items": items,
            "total": self.storage.count_notes(view=view, q=q or None, tag=tag or None),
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

    def note_update(self, match, query, body):
        uid = match.group(1)
        note = self.storage.update_note(
            uid,
            title=body.get("title") if "title" in body else None,
            body=body.get("body") if "body" in body else None,
            tags=body.get("tags") if "tags" in body else None,
            day=body.get("day") if "day" in body else None,
            pinned=body.get("pinned") if "pinned" in body else None,
            folder=body.get("folder") if "folder" in body else None)
        if note is None:
            raise ApiError(404, "笔记不存在")
        return 200, {"note": self._note_full(note)}

    def note_delete(self, match, query, body):
        note = self.storage.delete_note(match.group(1))
        if note is None:
            raise ApiError(404, "笔记不存在")
        return 200, {"ok": True, "note": note}

    def note_tags_list(self, match, query, body):
        return 200, {"tags": self.storage.note_tags()}

    @staticmethod
    def _note_group_name(body) -> str:
        name = str(body.get("name") or "").strip()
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

    def note_group_delete(self, match, query, body):
        name = self._note_group_name(body)
        moved = self.storage.delete_note_group(name)
        return 200, {"ok": True, "moved": moved,
                     "groups": self.storage.note_group_list(),
                     "ungrouped": self.storage.note_ungrouped_count()}

    def note_rev_list(self, match, query, body):
        return 200, {"items": self.storage.note_revisions(match.group(1), limit=20)}

    def note_rev_restore(self, match, query, body):
        uid, rid = match.group(1), int(match.group(2))
        rev = self.storage.get_note_revision(rid)
        if not rev or rev["note_uid"] != uid:
            raise ApiError(404, "版本不存在")
        note = self.storage.restore_note_revision(rid)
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
