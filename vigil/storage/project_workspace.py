"""本地 Git 项目工作台的关联和分页查询。"""
from dataclasses import dataclass


@dataclass(frozen=True)
class _Target:
    table: str
    link_table: str
    link_key: str
    id_column: str
    columns: str
    visible: str
    order: str
    search_columns: tuple[str, ...]


_TARGETS = {
    "todo": _Target("todos", "project_todo_links", "todo_id", "id",
                    "t.id, t.title, t.done, t.due_at, t.repeat, t.priority", "1=1",
                    "t.done ASC, t.pinned DESC, t.due_at IS NULL, t.due_at, t.updated_at DESC, t.id DESC",
                    ("t.title", "t.notes", "t.tags")),
    "note": _Target("notes", "project_note_links", "note_uid", "uid",
                    "t.uid, t.title, t.folder, t.updated_at", "t.deleted_at IS NULL",
                    "t.pinned DESC, t.updated_at DESC, t.uid ASC", ("t.title", "t.body", "t.tags")),
}


class ProjectWorkspaceStorageMixin:
    def project_workspace_items(self, project_id, kind, *, linked=True, q="", limit=30, offset=0):
        target = _TARGETS[kind]
        relation = (f"l.project_id = ? AND l.{target.link_key} = t.{target.id_column}")
        if linked:
            source = f"{target.link_table} l JOIN {target.table} t ON l.{target.link_key} = t.{target.id_column}"
            filters = f"{target.visible} AND l.project_id = ?"
        else:
            source = f"{target.table} t"
            filters = f"{target.visible} AND NOT EXISTS (SELECT 1 FROM {target.link_table} l WHERE {relation})"
        args = [project_id]
        condition, search_args = self._search_cond(kind, f"t.{target.id_column}", q,
                                                    target.search_columns, numeric=kind == "todo")
        if condition:
            filters += f" AND {condition}"
            args.extend(search_args)
        return self._fetch_all(
            f"SELECT {target.columns} FROM {source} WHERE {filters} ORDER BY {target.order} LIMIT ? OFFSET ?",
            (*args, limit, offset))

    def project_workspace_open_todos(self, project_id):
        return self._fetch_one(
            "SELECT COUNT(*) AS total FROM project_todo_links l JOIN todos t ON t.id = l.todo_id "
            "WHERE l.project_id = ? AND t.done = 0", (project_id,))["total"]

    def link_project_workspace_items(self, project_id, kind, identifiers):
        target = _TARGETS[kind]
        placeholders = ",".join("?" for _ in identifiers)
        with self.transaction():
            if not self.get_report_project(project_id):
                raise LookupError("项目不存在")
            found = self._fetch_all(
                f"SELECT t.{target.id_column} AS id FROM {target.table} t WHERE {target.visible} "
                f"AND t.{target.id_column} IN ({placeholders})", tuple(identifiers))
            if len(found) != len(identifiers):
                raise LookupError("部分待关联条目已不存在，请刷新后重试")
            for identifier in identifiers:
                self._execute(f"INSERT INTO {target.link_table} (project_id, {target.link_key}) VALUES (?, ?) "
                              "ON CONFLICT DO NOTHING", (project_id, identifier))

    def unlink_project_workspace_item(self, project_id, kind, identifier):
        target = _TARGETS[kind]
        self._execute(f"DELETE FROM {target.link_table} WHERE project_id = ? AND {target.link_key} = ?",
                      (project_id, identifier))
