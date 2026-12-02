"""剪贴板。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations


from .common import (
    ApiError,
    _clamp_int,
)


class ClipboardApiMixin:

    # ---------- 剪贴板历史 ----------

    def _q1(self, query, key: str, default: str = "") -> str:
        return str((query.get(key) or [default])[0]) if query else default

    def clipboard_list(self, match, query, body):
        page = _clamp_int(self._q1(query, "page", "1"), 1, 10 ** 9, 1)
        page_size = _clamp_int(self._q1(query, "page_size", "50"), 1, 200, 50)
        kind = self._q1(query, "kind")
        q = self._q1(query, "q").strip()
        items = self.storage.clipboard_items(
            kind=kind or None, q=q or None,
            limit=page_size, offset=(page - 1) * page_size)
        total = self.storage.count_clipboard_items(kind=kind or None, q=q or None)
        return 200, {"items": items, "total": total, "page": page, "page_size": page_size}

    def clipboard_copy(self, match, query, body):
        """把历史条目写回系统剪贴板（图片为 PNG 转发，文件为路径引用）。"""
        item = self.storage.get_clipboard_item(int(match.group(1)))
        if not item:
            raise ApiError(404, "条目不存在或已被清理")
        from ..clipboard import data_dir_of, write_to_clipboard
        if not write_to_clipboard(item, data_dir_of(self.storage)):
            raise ApiError(500, "写入剪贴板失败（剪贴板可能被其他程序占用）")
        # 写回时监听被抑制，不会自动刷新位置，这里显式把该条刷到最新
        return 200, {"ok": True, "created_at": self.storage.touch_clipboard_item(item["id"])}

    def clipboard_pin(self, match, query, body):
        cid = int(match.group(1))
        item = self.storage.get_clipboard_item(cid)
        if not item:
            raise ApiError(404, "条目不存在或已被清理")
        pinned = body.get("pinned")
        pinned = (not item["pinned"]) if pinned is None else bool(pinned)
        self.storage.set_clipboard_pinned(cid, pinned)
        return 200, {"ok": True, "pinned": pinned}

    def clipboard_merge(self, match, query, body):
        from ..clipboard_merge import paste_items
        try:
            ok = paste_items(self.storage, body.get("ids"))
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        if not ok:
            raise ApiError(500, "剪贴板写入失败，请重试")
        return 200, {"ok": True}

    def clipboard_merge_note(self, match, query, body):
        from ..clipboard_merge import save_note
        try:
            note = save_note(self.storage, body.get("ids"))
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, {"ok": True, "uid": note["uid"]}

    def clipboard_delete(self, match, query, body):
        from ..clipboard import remove_clipboard_file
        rel = self.storage.delete_clipboard_item(int(match.group(1)))
        if rel:
            remove_clipboard_file(self.storage, rel)
        return 200, {"ok": True}

    def clipboard_clear(self, match, query, body):
        from ..clipboard import remove_clipboard_file
        keep_pinned = body.get("keep_pinned", True)
        files = self.storage.clear_clipboard_items(keep_pinned=bool(keep_pinned))
        for rel in files:
            remove_clipboard_file(self.storage, rel)
        return 200, {"ok": True, "cleared": len(files)}

    # ---------- 待办事项 ----------

    _TODO_REPEATS = ("", "daily", "weekly", "weekdays", "monthly")

