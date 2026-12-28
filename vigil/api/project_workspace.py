"""全局项目工作台与全站实体项目标签 API。

项目工作台支持：
  overview / commits / github / todos / notes / devlogs / monitors / ssh
全站实体项目标签支持（5 类一等公民实体）：
  todo / note / devlog / monitor / ssh
"""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.error
import urllib.request

from .common import ApiError, _clamp_int
from .. import git_ops
from ..settings_contract import github_token
from ..storage.project_workspace import LINK_KINDS

log = logging.getLogger("vigil.project_workspace")

_SECTIONS = frozenset({
    "overview", "commits", "github", "todos", "notes", "devlogs", "monitors", "ssh",
})
_SECTION_TO_KIND = {
    "todos": "todo",
    "notes": "note",
    "devlogs": "devlog",
    "monitors": "monitor",
    "ssh": "ssh",
}
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _target_kind(value) -> str:
    v = str(value or "").strip().lower()
    if v not in LINK_KINDS:
        raise ApiError(400, "关联类型必须是 todo / note / devlog / monitor / ssh")
    return v


def _target_id(kind: str, value):
    raw = str(value or "").strip()
    if kind in ("todo", "monitor", "ssh"):
        if re.fullmatch(r"[1-9][0-9]{0,18}", raw) and int(raw) <= (1 << 63) - 1:
            return int(raw)
    elif kind == "note":
        if re.fullmatch(r"[\w-]{8,64}", raw, re.ASCII):
            return raw
    elif kind == "devlog":
        if _DAY_RE.fullmatch(raw):
            return raw
    raise ApiError(400, "关联条目标识无效")


def _project_github_slug(project: dict) -> str:
    path = str(project.get("path") or "").strip()
    if not path or not os.path.isdir(path):
        return ""
    try:
        remotes = sorted(git_ops.github_remotes(path))
        return remotes[0] if remotes else ""
    except Exception as exc:
        log.debug("解析项目 GitHub 远端失败（%s）：%s", path, exc)
        return ""


def _github_get_json(url: str, token: str, timeout: float = 8.0):
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "Daymark-ProjectWorkspace",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


class ProjectWorkspaceApiMixin:
    def _workspace_project(self, match) -> dict:
        project_id = int(match.group(1))
        if project_id > (1 << 63) - 1:
            raise ApiError(404, "项目不存在")
        project = self.storage.get_report_project(project_id)
        if not project:
            raise ApiError(404, "项目不存在")
        return project

    def _workspace_page(self, query):
        page = _clamp_int(self._q1(query, "page", "1"), 1, 10000, 1)
        size = _clamp_int(self._q1(query, "size", "30"), 1, 100, 30)
        return page, size, self._q1(query, "q").strip()[:160]

    def _active_ssh_host_ids(self) -> set[int]:
        mgr = getattr(self, "_ssh_sessions", None)
        if mgr is None:
            return set()
        out: set[int] = set()
        try:
            for s in mgr.list_sessions():
                if s.get("closed"):
                    continue
                hk = str(s.get("host_key") or "")
                if hk.startswith("h") and hk[1:].isdigit():
                    out.add(int(hk[1:]))
        except Exception as exc:
            log.debug("读取活跃 SSH 会话列表失败：%s", exc)
        return out

    def _attach_ssh_live(self, rows: list[dict]) -> list[dict]:
        live_ids = self._active_ssh_host_ids()
        return [{**r, "connected": int(r["id"]) in live_ids} for r in rows]

    def _fetch_project_github(self, project: dict) -> dict:
        slug = _project_github_slug(project)
        if not slug:
            return {"slug": "", "available": False, "error": "", "issues": [], "pulls": []}
        token = github_token(self.storage) or ""
        try:
            pulls_raw = _github_get_json(
                f"https://api.github.com/repos/{slug}/pulls?state=open&per_page=15&sort=updated&direction=desc",
                token,
            )
            issues_raw = _github_get_json(
                f"https://api.github.com/repos/{slug}/issues?state=open&per_page=25&sort=updated&direction=desc",
                token,
            )
            pulls = [
                {
                    "number": p.get("number"),
                    "title": p.get("title") or "",
                    "state": p.get("state") or "open",
                    "draft": bool(p.get("draft")),
                    "user": (p.get("user") or {}).get("login") or "",
                    "updated_at": p.get("updated_at") or "",
                    "html_url": p.get("html_url") or "",
                    "branch": ((p.get("head") or {}).get("ref") or ""),
                }
                for p in (pulls_raw if isinstance(pulls_raw, list) else [])
            ]
            # GitHub /issues 接口包含 PR，需过滤掉 pull_request 字段
            issues = [
                {
                    "number": it.get("number"),
                    "title": it.get("title") or "",
                    "state": it.get("state") or "open",
                    "user": (it.get("user") or {}).get("login") or "",
                    "comments": int(it.get("comments") or 0),
                    "labels": [lb.get("name") for lb in (it.get("labels") or []) if isinstance(lb, dict) and lb.get("name")][:4],
                    "updated_at": it.get("updated_at") or "",
                    "html_url": it.get("html_url") or "",
                }
                for it in (issues_raw if isinstance(issues_raw, list) else [])
                if not it.get("pull_request")
            ][:15]
            return {
                "slug": slug,
                "available": True,
                "authorized": bool(token),
                "error": "",
                "issues": issues,
                "pulls": pulls,
            }
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403, 404):
                msg = ("私有仓库或未授权，请在「GitHub 热榜 → 我的仓库」登录 GitHub 账号"
                       if not token else f"GitHub 接口返回 HTTP {exc.code}（可能无权限或达到频率限制）")
            else:
                msg = f"GitHub 接口请求失败（HTTP {exc.code}）"
            return {"slug": slug, "available": False, "authorized": bool(token), "error": msg, "issues": [], "pulls": []}
        except Exception as exc:  # noqa: BLE001 - 离线/代理超时时优雅降级
            log.info("拉取项目 GitHub Issues/PR 失败（%s）：%s", slug, exc)
            return {
                "slug": slug, "available": False, "authorized": bool(token),
                "error": f"暂无法连接 GitHub（{exc}）", "issues": [], "pulls": [],
            }

    def git_project_workspace(self, match, query, body):
        project = self._workspace_project(match)
        project_id = int(project["id"])
        section = self._q1(query, "section", "overview")
        if section not in _SECTIONS:
            raise ApiError(400, "项目视图页签无效")
        counts = self.storage.project_workspace_counts(project_id)

        if section == "overview":
            monitors = self.storage.project_workspace_items(project_id, "monitor", limit=20)
            ssh_hosts = self._attach_ssh_live(
                self.storage.project_workspace_items(project_id, "ssh", limit=20))
            return 200, {
                **counts,
                "weekly_hours": self.storage.project_weekly_hours(project),
                "commits": self.storage.report_entries(
                    project_id=project_id, source="git", order="desc", limit=6),
                "todos": self.storage.project_workspace_items(project_id, "todo", limit=6),
                "notes": self.storage.project_workspace_items(project_id, "note", limit=6),
                "devlogs": self.storage.project_workspace_items(project_id, "devlog", limit=5),
                "monitors": monitors,
                "ssh_hosts": ssh_hosts,
            }

        if section == "github":
            return 200, {**counts, **self._fetch_project_github(project)}

        page, size, q = self._workspace_page(query)
        offset = (page - 1) * size
        if section == "commits":
            items = self.storage.report_entries(
                project_id=project_id, source="git", q=q,
                order="desc", limit=size + 1, offset=offset)
        else:
            kind = _SECTION_TO_KIND[section]
            items = self.storage.project_workspace_items(
                project_id, kind, q=q, limit=size + 1, offset=offset)
            if kind == "ssh":
                items = self._attach_ssh_live(items)
        return 200, {**counts, "items": items[:size], "page": page, "has_more": len(items) > size}

    def git_project_workspace_candidates(self, match, query, body):
        project = self._workspace_project(match)
        project_id = int(project["id"])
        kind = _target_kind(self._q1(query, "kind"))
        page, size, q = self._workspace_page(query)
        items = self.storage.project_workspace_items(
            project_id, kind, linked=False, q=q,
            limit=size + 1, offset=(page - 1) * size)
        return 200, {"items": items[:size], "page": page, "has_more": len(items) > size}

    def git_project_workspace_link(self, match, query, body):
        project = self._workspace_project(match)
        project_id = int(project["id"])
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
        project = self._workspace_project(match)
        project_id = int(project["id"])
        if not isinstance(body, dict):
            raise ApiError(400, "新建请求格式无效")
        kind = _target_kind(body.get("kind"))
        if kind not in ("todo", "note"):
            raise ApiError(400, "快捷新建仅支持待办或笔记")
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
        project = self._workspace_project(match)
        project_id = int(project["id"])
        if not isinstance(body, dict):
            raise ApiError(400, "关联请求格式无效")
        kind = _target_kind(body.get("kind"))
        self.storage.unlink_project_workspace_item(project_id, kind, _target_id(kind, body.get("id")))
        return 200, {"ok": True}

    # ---------- 全站实体项目标签接口（待办/笔记/开发日志/站点/SSH 统一复用） ----------

    def projects_entity_links_get(self, match, query, body):
        kind = _target_kind(self._q1(query, "kind"))
        ident = _target_id(kind, self._q1(query, "id"))
        projects = self.storage.entity_projects(kind, ident)
        return 200, {
            "ok": True,
            "kind": kind,
            "id": ident,
            "project_ids": [p["id"] for p in projects],
            "projects": projects,
        }

    def projects_entity_links_set(self, match, query, body):
        if not isinstance(body, dict):
            raise ApiError(400, "请求格式无效")
        kind = _target_kind(body.get("kind"))
        ident = _target_id(kind, body.get("id"))
        raw_ids = body.get("project_ids")
        if not isinstance(raw_ids, list) or len(raw_ids) > 50:
            raise ApiError(400, "project_ids 必须是长度不超过 50 的数组")
        pids: list[int] = []
        for x in raw_ids:
            try:
                pid = int(x)
            except (TypeError, ValueError) as exc:
                raise ApiError(400, f"无效的项目 ID：{x}") from exc
            if pid <= 0 or pid > (1 << 63) - 1:
                raise ApiError(400, f"无效的项目 ID：{x}")
            pids.append(pid)
        try:
            projects = self.storage.set_entity_projects(kind, ident, pids)
        except LookupError as exc:
            raise ApiError(404, str(exc)) from exc
        return 200, {
            "ok": True,
            "kind": kind,
            "id": ident,
            "project_ids": [p["id"] for p in projects],
            "projects": projects,
        }

    def projects_links_map(self, match, query, body):
        kind = _target_kind(self._q1(query, "kind"))
        projects = [
            {"id": p["id"], "name": p["name"], "category": p.get("category") or "work"}
            for p in self.storage.list_report_projects()
        ]
        return 200, {
            "ok": True,
            "kind": kind,
            "projects": projects,
            "map": self.storage.project_links_map(kind),
        }
