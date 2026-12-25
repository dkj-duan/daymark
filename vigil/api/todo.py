"""待办。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import json

from .common import (
    ApiError,
    _clamp_int,
)


class TodoApiMixin:

    @staticmethod
    def _day_bounds() -> tuple:
        """今天 0 点与明天 0 点的毫秒时间戳（本地时区）。"""
        import datetime
        now = datetime.datetime.now()
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + datetime.timedelta(days=1)
        return int(day_start.timestamp() * 1000), int(day_end.timestamp() * 1000)

    def _todo_input(self, body: dict) -> dict:
        """创建/更新共用的字段规范化。"""
        out = {}
        if "title" in body:
            title = str(body.get("title") or "").strip()
            if not title:
                raise ApiError(400, "待办标题不能为空")
            out["title"] = title[:200]
        if "notes" in body:
            out["notes"] = str(body.get("notes") or "")[:2000]
        if "subtasks" in body:
            subs = body.get("subtasks")
            if not isinstance(subs, list):
                raise ApiError(400, "子任务格式错误")
            clean = []
            for s in subs[:50]:
                if not isinstance(s, dict):
                    continue
                st = str(s.get("title") or "").strip()
                if not st:
                    continue
                try:
                    sid = int(s.get("id") or 0)
                except (TypeError, ValueError):
                    raise ApiError(400, "子任务 id 无效")
                clean.append({"id": sid, "title": st[:200],
                              "done": bool(s.get("done"))})
            out["subtasks"] = json.dumps(clean, ensure_ascii=False)
        if "priority" in body:
            try:
                pri = int(body.get("priority"))
            except (TypeError, ValueError):
                raise ApiError(400, "优先级无效")
            if pri not in (0, 1, 2):
                raise ApiError(400, "优先级无效（0 低 / 1 中 / 2 高）")
            out["priority"] = pri
        if "tags" in body:
            tags = body.get("tags")
            if isinstance(tags, list):  # 允许传数组
                tags = ",".join(str(t).strip() for t in tags if str(t).strip())
            out["tags"] = str(tags or "")[:200]
        for key in ("due_at", "remind_at"):
            if key in body:
                v = body.get(key)
                if v in ("", None):
                    out[key] = None
                else:
                    try:
                        out[key] = int(v)
                    except (TypeError, ValueError):
                        raise ApiError(400, f"{key} 时间无效")
        if "repeat" in body:
            rp = str(body.get("repeat") or "")
            if rp not in self._TODO_REPEATS:
                raise ApiError(400, "重复规则无效")
            out["repeat"] = rp
        if "pinned" in body:
            out["pinned"] = bool(body.get("pinned"))
        return out

    def todo_list(self, match, query, body):
        page = _clamp_int(self._q1(query, "page", "1"), 1, 10 ** 9, 1)
        page_size = _clamp_int(self._q1(query, "page_size", "50"), 1, 200, 50)
        view = self._q1(query, "view", "all")
        if view not in ("all", "today", "upcoming", "done"):
            view = "all"
        q = self._q1(query, "q").strip()
        tag = self._q1(query, "tag").strip()
        pri = self._q1(query, "priority", "").strip()
        priority = _clamp_int(pri, 0, 2, -1) if pri != "" else None
        sort = self._q1(query, "sort", "smart").strip()
        if sort not in ("smart", "priority", "due", "created"):
            sort = "smart"
        day_start, day_end = self._day_bounds()
        items = self.storage.todos(
            view=view, q=q or None, priority=priority, tag=tag or None,
            limit=page_size, offset=(page - 1) * page_size, day_end=day_end,
            sort=sort)
        total = self.storage.count_todos(
            view=view, q=q or None, priority=priority, tag=tag or None, day_end=day_end)
        return 200, {"items": items, "total": total, "page": page,
                     "page_size": page_size,
                     "counts": self.storage.todo_counts(day_start, day_end),
                     "tags": self.storage.todo_tags()}

    def todo_detail(self, match, query, body):
        todo_id = int(match.group(1))
        item = self.storage.get_todo(todo_id) if todo_id <= (1 << 63) - 1 else None
        if item is None:
            raise ApiError(404, "待办不存在或已被删除")
        return 200, {"item": item}

    def todo_create(self, match, query, body):
        fields = self._todo_input(body)
        title = fields.pop("title", "")
        if not title:
            raise ApiError(400, "待办标题不能为空")
        tid = self.storage.add_todo(title, source="manual", **fields)
        return 200, {"item": self.storage.get_todo(tid)}

    def todo_update(self, match, query, body):
        tid = int(match.group(1))
        if not self.storage.get_todo(tid):
            raise ApiError(404, "待办不存在或已被删除")
        fields = self._todo_input(body)
        return 200, {"item": self.storage.update_todo(tid, **fields)}

    def todo_toggle(self, match, query, body):
        item = self.storage.toggle_todo(int(match.group(1)))
        if not item:
            raise ApiError(404, "待办不存在或已被删除")
        return 200, {"item": item}

    def todo_end_repeat(self, match, query, body):
        """结束重复任务：清除 repeat 并标记完成，不再滚动。"""
        item = self.storage.end_todo_repeat(int(match.group(1)))
        if not item:
            raise ApiError(404, "待办不存在或已被删除")
        return 200, {"item": item}

    def todo_pin(self, match, query, body):
        tid = int(match.group(1))
        item = self.storage.get_todo(tid)
        if not item:
            raise ApiError(404, "待办不存在或已被删除")
        pinned = body.get("pinned")
        pinned = (not item["pinned"]) if pinned is None else bool(pinned)
        return 200, {"item": self.storage.set_todo_pinned(tid, pinned)}

    def todo_delete(self, match, query, body):
        if not self.storage.delete_todo(int(match.group(1))):
            raise ApiError(404, "待办不存在或已被删除")
        return 200, {"ok": True}

    def todo_clear_done(self, match, query, body):
        return 200, {"ok": True, "removed": self.storage.clear_done_todos()}
