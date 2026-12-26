"""本地 Git 项目工作台的概览、分页和关联操作。"""
import re

from .common import ApiError, _clamp_int


def _target_kind(value):
    if value not in ("todo", "note"):
        raise ApiError(400, "请选择待办或笔记")
    return value


def _target_id(kind, value):
    raw = str(value or "")
    if kind == "todo" and re.fullmatch(r"[1-9][0-9]{0,18}", raw) and int(raw) <= (1 << 63) - 1:
        return int(raw)
    if kind == "note" and re.fullmatch(r"[\w-]{8,64}", raw, re.ASCII):
        return raw
    raise ApiError(400, "关联条目标识无效")


class ProjectWorkspaceApiMixin:
    def _workspace_project_id(self, match):
        project_id = int(match.group(1))
        if project_id > (1 << 63) - 1 or not self.storage.get_report_project(project_id):
            raise ApiError(404, "项目不存在")
        return project_id

    def _workspace_page(self, query):
        page = _clamp_int(self._q1(query, "page", "1"), 1, 10000, 1)
        size = _clamp_int(self._q1(query, "size", "30"), 1, 100, 30)
        return page, size, self._q1(query, "q").strip()[:160]

    def git_project_workspace(self, match, query, body):
        project_id = self._workspace_project_id(match)
        section = self._q1(query, "section", "overview")
        if section not in ("overview", "commits", "todos", "notes"):
            raise ApiError(400, "项目视图页签无效")
        summary = {"open_todos": self.storage.project_workspace_open_todos(project_id)}
        if section == "overview":
            return 200, {**summary, "commits": self.storage.report_entries(
                project_id=project_id, source="git", order="desc", limit=5),
                "todos": self.storage.project_workspace_items(project_id, "todo", limit=5),
                "notes": self.storage.project_workspace_items(project_id, "note", limit=5)}

        page, size, q = self._workspace_page(query)
        offset = (page - 1) * size
        if section == "commits":
            items = self.storage.report_entries(project_id=project_id, source="git", q=q,
                                                order="desc", limit=size + 1, offset=offset)
        else:
            kind = "todo" if section == "todos" else "note"
            items = self.storage.project_workspace_items(project_id, kind, q=q,
                                                         limit=size + 1, offset=offset)
        return 200, {**summary, "items": items[:size], "page": page, "has_more": len(items) > size}

    def git_project_workspace_candidates(self, match, query, body):
        project_id = self._workspace_project_id(match)
        kind = _target_kind(self._q1(query, "kind"))
        page, size, q = self._workspace_page(query)
        items = self.storage.project_workspace_items(project_id, kind, linked=False, q=q,
                                                     limit=size + 1, offset=(page - 1) * size)
        return 200, {"items": items[:size], "page": page, "has_more": len(items) > size}

    def git_project_workspace_link(self, match, query, body):
        project_id = self._workspace_project_id(match)
        if not isinstance(body, dict):
            raise ApiError(400, "关联请求格式无效")
        kind = _target_kind(body.get("kind"))
        ids = body.get("ids")
        if not isinstance(ids, list) or not 1 <= len(ids) <= 100:
            raise ApiError(400, "请选择 1 到 100 个条目")
        identifiers = list(dict.fromkeys(_target_id(kind, item) for item in ids))
        try:
            self.storage.link_project_workspace_items(project_id, kind, identifiers)
        except LookupError as exc:
            raise ApiError(404, str(exc)) from exc
        return 200, {"ok": True}

    def git_project_workspace_create(self, match, query, body):
        project_id = self._workspace_project_id(match)
        if not isinstance(body, dict):
            raise ApiError(400, "新建请求格式无效")
        kind = _target_kind(body.get("kind"))
        title = body.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ApiError(400, "标题不能为空")
        try:
            with self.storage.transaction():
                if kind == "todo":
                    _, result = self.todo_create(match, query, body)
                    item = result["item"]
                    identifier = item["id"]
                else:
                    content = body.get("body", "")
                    if not isinstance(content, str) or len(content) > 64000:
                        raise ApiError(400, "笔记正文格式无效或超过 64000 字")
                    note = self.storage.add_note(title=title, body=content)
                    identifier = note["uid"]
                    item = {"uid": identifier, "title": note["title"]}
                self.storage.link_project_workspace_items(project_id, kind, [identifier])
        except LookupError as exc:
            raise ApiError(404, str(exc)) from exc
        return 200, {"item": item}

    def git_project_workspace_unlink(self, match, query, body):
        project_id = self._workspace_project_id(match)
        if not isinstance(body, dict):
            raise ApiError(400, "关联请求格式无效")
        kind = _target_kind(body.get("kind"))
        self.storage.unlink_project_workspace_item(project_id, kind, _target_id(kind, body.get("id")))
        return 200, {"ok": True}
