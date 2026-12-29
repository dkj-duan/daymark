"""Extended GitHub repository workspace operations (files, branches, PR lifecycle,
labels/milestones, release assets, Actions, cross-repo dashboard, local sync)."""
from __future__ import annotations

import base64
import binascii
from concurrent.futures import ThreadPoolExecutor
import logging
import mimetypes
import os
import re
from urllib.parse import quote, urlencode

from . import github_repos as gh

log = logging.getLogger(__name__)

ASSET_MAX_BYTES = 50 * 1024 * 1024        # 50MB base64 fallback
ASSET_STREAM_MAX_BYTES = 2 * 1024 ** 3    # 2GB GitHub Release asset limit (streaming)
FILE_TEXT_LIMIT = 512_000                 # 512KB decoded text cap for inline editor
IMAGE_PREVIEW_LIMIT = 4 * 1024 * 1024     # 4MB inline image preview
PATCH_LIMIT = 180_000
HEX_COLOR = re.compile(r"^[0-9a-fA-F]{6}$")
REACTIONS = ("+1", "-1", "laugh", "hooray", "confused", "heart", "rocket", "eyes")
SHA = re.compile(r"[0-9a-f]{40}", re.I)
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
IMAGE_EXT_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".bmp": "image/bmp",
}
_BLOCKED_UPLOAD_PARTS = (
    "\\.ssh\\", "\\.gnupg\\", "\\windows\\", "\\system32\\", "\\.aws\\", "\\.kube\\",
)

EXT_VIEWS = frozenset({
    "contents", "tree", "commits", "commit", "milestones",
    "workflows", "workflow-jobs", "workflow-job-logs", "insights",
})
EXT_READ_ACTIONS = frozenset({
    "release-notes-auto",
})
EXT_WRITES = frozenset({
    "file-save", "file-delete", "branch-create", "branch-delete",
    "pull-create", "pull-update", "pull-update-branch", "pull-inline-comment",
    "comment-update", "comment-delete", "reaction",
    "label-create", "label-update", "label-delete",
    "milestone-create", "milestone-update", "milestone-delete",
    "release-update", "release-delete", "release-asset-upload", "release-asset-delete",
    "workflow-rerun", "workflow-dispatch", "fork-sync",
    "note-to-file", "todo-to-issue",
})


def _num(value, label: str) -> int:
    if type(value) is int:
        n = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,19}", value):
        n = int(value)
    else:
        n = 0
    if not 0 < n < 2**63:
        raise gh.GithubRepoError(400, f"{label}无效。")
    return n


def _req_text(fields: dict, key: str, label: str, limit: int) -> str:
    value = gh._text(fields, key, label, limit)
    if not value:
        raise gh.GithubRepoError(400, f"请填写{label}。")
    return value


def _safe_repo_path(raw: str, *, allow_empty: bool = False) -> str:
    if not isinstance(raw, str):
        raise gh.GithubRepoError(400, "文件路径无效。")
    path = raw.strip().replace("\\", "/").strip("/")
    if not path:
        if allow_empty:
            return ""
        raise gh.GithubRepoError(400, "请填写文件路径。")
    if len(path) > 512 or "\x00" in path or re.search(r"[\x00-\x1f\x7f]", path):
        raise gh.GithubRepoError(400, "文件路径包含非法字符或过长。")
    parts = path.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise gh.GithubRepoError(400, "文件路径不能包含空段或相对跳转。")
    return "/".join(parts)


def _quote_path(path: str) -> str:
    return "/".join(quote(part, safe="") for part in path.split("/")) if path else ""


def _valid_branch(name: str, label: str = "分支名") -> str:
    val = (name or "").strip()
    if (not val or len(val) > 255 or ".." in val or "@{" in val or val == "@"
            or val.startswith("-") or re.search(r"[\x00-\x20\x7f~^:?*\[\\]", val)
            or any(not p or p.startswith(".") or p.endswith((".", ".lock")) for p in val.split("/"))):
        raise gh.GithubRepoError(400, f"{label}无效。")
    return val


def _looks_binary(data: bytes) -> bool:
    if not data:
        return False
    return b"\x00" in data[:4096]


def _release_view(item: dict) -> dict:
    from .github_workspace import _release
    return _release(item)


def _commit_view(item: dict) -> dict:
    commit = item.get("commit") or {}
    return {
        "sha": item["sha"],
        "message": commit.get("message") or "",
        "author": (item.get("author") or {}).get("login") or (commit.get("author") or {}).get("name") or "",
        "date": (commit.get("committer") or {}).get("date"),
    }


def _discussion_view(item: dict) -> dict:
    from .github_workspace import _discussion
    return _discussion(item)


def _comment_view(item: dict) -> dict:
    from .github_workspace import _comment
    return _comment(item)


def _actions_hint(exc: gh.GithubRepoError) -> gh.GithubRepoError:
    if exc.status == 403 and "写入" in str(exc):
        return gh.GithubRepoError(
            403,
            "GitHub 拒绝执行此 Actions 操作（可能需要补充 workflow 权限，或仓库规则禁止触发）。",
        )
    return exc


# ---------- Cross-repo dashboard & notifications / stargazers ----------


def fetch_recent_stargazers(token: str, slug: str, total_stars: int = 0, limit: int = 30) -> list[dict]:
    """拉取仓库最新 Stargazers（含精确 starred_at 时间戳），按最新 Star 倒序返回。"""
    import json as _json

    per_page = max(1, min(100, int(limit or 30)))
    page = max(1, (int(total_stars or 0) + per_page - 1) // per_page) if total_stars and total_stars > per_page else 1
    raw, _, _ = gh._request_raw(
        token,
        "GET",
        f"/repos/{slug}/stargazers?per_page={per_page}&page={page}",
        accept="application/vnd.github.star+json",
        timeout=15,
    )
    rows = _json.loads(raw.decode("utf-8", "replace")) if raw and raw.strip() else []
    if not isinstance(rows, list):
        return []
    out: list[dict] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        user = item.get("user") if isinstance(item.get("user"), dict) else item
        login = str((user or {}).get("login") or "").strip()
        if not login:
            continue
        out.append({
            "login": login,
            "avatar_url": str((user or {}).get("avatar_url") or ""),
            "html_url": str((user or {}).get("html_url") or f"https://github.com/{login}"),
            "starred_at": str(item.get("starred_at") or ""),
        })
    # GitHub stargazers 默认按时间升序，倒序后最新点 Star 的排最前
    out.reverse()
    return out[:per_page]


def _notif_html_url(repo_html: str, subject_type: str, subject_url: str) -> tuple[str, int | None]:
    num = None
    m = re.search(r"/(issues|pulls|releases|discussions)/(\d+)$", str(subject_url or ""))
    if m:
        kind, raw_num = m.group(1), m.group(2)
        num = int(raw_num)
        if repo_html:
            seg = "pull" if kind == "pulls" else kind
            return f"{repo_html.rstrip('/')}/{seg}/{num}", num
    return repo_html or "https://github.com/notifications", num


def notifications(storage, *, include_all: bool = False, limit: int = 30) -> dict:
    """读取当前 GitHub 账号的通知流（默认仅未读），缺少 notifications 权限时温和降级。"""
    token = gh._credential(storage)
    per_page = max(1, min(50, int(limit or 30)))
    qs = urlencode({"all": "true" if include_all else "false", "per_page": per_page})
    try:
        rows, _ = gh._request(token, "GET", f"/notifications?{qs}", timeout=15)
    except gh.GithubRepoError as exc:
        if exc.status in (401, 403):
            return {
                "items": [],
                "unread_count": 0,
                "scope_error": "当前 GitHub Token 未包含 notifications 权限，重新授权并勾选 notifications 后可查看通知。",
            }
        raise
    items: list[dict] = []
    for r in (rows if isinstance(rows, list) else []):
        if not isinstance(r, dict):
            continue
        repo_obj = r.get("repository") or {}
        owner_obj = repo_obj.get("owner") or {}
        full_name = str(repo_obj.get("full_name") or "")
        owner = str(owner_obj.get("login") or (full_name.split("/", 1)[0] if "/" in full_name else ""))
        repo_name = str(repo_obj.get("name") or (full_name.split("/", 1)[1] if "/" in full_name else ""))
        repo_html = str(repo_obj.get("html_url") or (f"https://github.com/{full_name}" if full_name else ""))
        subj = r.get("subject") or {}
        stype = str(subj.get("type") or "")
        html_url, number = _notif_html_url(repo_html, stype, str(subj.get("url") or ""))
        items.append({
            "id": str(r.get("id") or ""),
            "unread": bool(r.get("unread")),
            "reason": str(r.get("reason") or ""),
            "updated_at": r.get("updated_at"),
            "owner": owner,
            "repo": repo_name,
            "full_name": full_name,
            "subject_type": stype,
            "subject_title": str(subj.get("title") or ""),
            "subject_number": number,
            "html_url": html_url,
        })
    return {
        "items": items,
        "unread_count": sum(1 for x in items if x["unread"]),
        "scope_error": "",
    }


def mark_notification_read(storage, thread_id: str = "") -> dict:
    """将单条或全部 GitHub 通知标为已读。"""
    token = gh._credential(storage)
    tid = str(thread_id or "").strip()
    if tid:
        if not re.fullmatch(r"[0-9]{1,20}", tid):
            raise gh.GithubRepoError(400, "通知 ID 无效。")
        gh._request(token, "PATCH", f"/notifications/threads/{tid}", timeout=15)
        return {"ok": True, "thread_id": tid}
    gh._request(token, "PUT", "/notifications", {"read": True}, timeout=15)
    return {"ok": True, "all": True}


def _search_item(item: dict, login: str) -> dict:
    repo_url = str(item.get("repository_url") or "")
    parts = repo_url.rstrip("/").split("/")
    owner = parts[-2] if len(parts) >= 2 else login
    name = parts[-1] if len(parts) >= 1 else ""
    labels = [lb["name"] for lb in (item.get("labels") or []) if isinstance(lb, dict) and lb.get("name")]
    return {
        "number": item.get("number"),
        "title": item.get("title") or "",
        "state": item.get("state") or "open",
        "owner": owner,
        "repo": name,
        "full_name": f"{owner}/{name}",
        "author": (item.get("user") or {}).get("login") or "",
        "comments": int(item.get("comments") or 0),
        "labels": labels,
        "updated_at": item.get("updated_at"),
        "draft": bool(item.get("draft")),
        "html_url": item.get("html_url") or "",
        "is_pr": "pull_request" in item,
    }


def dashboard(storage, scope: str = "owned") -> dict:
    """Aggregate open issues & PRs across the user's repositories via Search API."""
    token = gh._credential(storage)
    login, access = gh._identity(token)
    qualifier = f"involves:{login}" if scope == "all" else f"user:{login}"

    def _search(kind: str):
        q = urlencode({"q": f"{qualifier} is:open is:{kind}", "sort": "updated", "per_page": 25})
        data, _ = gh._request(token, "GET", f"/search/issues?{q}")
        items = data.get("items") if isinstance(data, dict) else []
        total = int(data.get("total_count") or len(items or [])) if isinstance(data, dict) else 0
        return total, [_search_item(it, login) for it in (items or []) if isinstance(it, dict)]

    errors = {}
    issues_total, issues = 0, []
    prs_total, pulls = 0, []
    try:
        issues_total, issues = _search("issue")
    except gh.GithubRepoError as exc:
        errors["issues"] = str(exc)
    try:
        prs_total, pulls = _search("pr")
    except gh.GithubRepoError as exc:
        errors["pulls"] = str(exc)

    return {
        "login": login,
        "repo_access": access,
        "scope": "all" if scope == "all" else "owned",
        "open_issues_total": issues_total,
        "open_prs_total": prs_total,
        "issues": issues,
        "pulls": pulls,
        "errors": errors,
    }


# ---------- Extended GET views ----------

def read_ext(repo, view: str, fields: dict):
    if view == "contents":
        path = _safe_repo_path(fields.get("path", ""), allow_empty=True)
        ref = (fields.get("ref") or "").strip()
        suffix = f"/contents/{_quote_path(path)}" if path else "/contents"
        query = {"ref": ref} if ref else {}
        try:
            data = repo.get(suffix, **query)
        except gh.GithubRepoError as exc:
            if exc.status == 404 and not path:
                return {"kind": "dir", "path": "", "ref": ref or repo.data.get("default_branch") or "", "items": []}
            raise
        if isinstance(data, list):
            items = [{
                "name": it.get("name") or "",
                "path": it.get("path") or "",
                "type": it.get("type") or "file",
                "size": int(it.get("size") or 0),
                "sha": it.get("sha") or "",
            } for it in data if isinstance(it, dict)]
            items.sort(key=lambda x: (0 if x["type"] == "dir" else 1, x["name"].lower()))
            return {
                "kind": "dir",
                "path": path,
                "ref": ref or repo.data.get("default_branch") or "",
                "items": items,
            }
        if isinstance(data, dict):
            name = data.get("name") or ""
            ext = os.path.splitext(name)[1].lower()
            size = int(data.get("size") or 0)
            enc = data.get("encoding") or ""
            raw_b64 = data.get("content") or ""
            binary = False
            truncated = False
            content = ""
            is_image = False
            image_url = ""
            if enc == "base64" and raw_b64:
                try:
                    raw = base64.b64decode(raw_b64)
                except (ValueError, binascii.Error):
                    raw = b""
                if ext in IMAGE_EXT_MIME and len(raw) <= IMAGE_PREVIEW_LIMIT:
                    is_image = True
                    binary = ext != ".svg"
                    clean_b64 = base64.b64encode(raw).decode("ascii")
                    image_url = f"data:{IMAGE_EXT_MIME[ext]};base64,{clean_b64}"
                if _looks_binary(raw):
                    binary = True
                elif len(raw) > FILE_TEXT_LIMIT:
                    truncated = True
                    content = raw[:FILE_TEXT_LIMIT].decode("utf-8", "replace")
                else:
                    content = raw.decode("utf-8", "replace")
            elif size > FILE_TEXT_LIMIT:
                truncated = True
            return {
                "kind": "file",
                "name": name,
                "path": data.get("path") or path,
                "ref": ref or repo.data.get("default_branch") or "",
                "sha": data.get("sha") or "",
                "size": size,
                "html_url": data.get("html_url") or "",
                "content": content,
                "binary": binary,
                "is_image": is_image,
                "image_url": image_url,
                "truncated": truncated,
                "editable": not binary and not truncated and size <= FILE_TEXT_LIMIT and (not is_image or ext == ".svg"),
            }
        raise gh.GithubRepoError(502, "GitHub 返回了无法识别的目录内容。")

    if view == "tree":
        ref = (fields.get("ref") or repo.data.get("default_branch") or "main").strip()
        try:
            data = repo.get(f"/git/trees/{quote(ref, safe='/')}", recursive="1")
        except gh.GithubRepoError as exc:
            if exc.status in (404, 409):
                return {"ref": ref, "paths": [], "truncated": False}
            raise
        raw_tree = data.get("tree") if isinstance(data, dict) else []
        paths = [
            it.get("path") for it in (raw_tree or [])
            if isinstance(it, dict) and it.get("type") == "blob" and it.get("path")
        ][:5000]
        return {
            "ref": ref,
            "paths": paths,
            "truncated": bool(isinstance(data, dict) and data.get("truncated")) or len(raw_tree or []) > 5000,
        }

    if view == "commits":
        page = _num(fields.get("page", "1"), "页码")
        ref = (fields.get("ref") or "").strip()
        query = {}
        if ref:
            query["sha"] = ref
        try:
            rows, has_next = repo.page("/commits", page, **query)
        except gh.GithubRepoError as exc:
            if exc.status in (404, 409):
                return {"items": [], "has_next": False, "ref": ref}
            raise
        return {
            "ref": ref or repo.data.get("default_branch") or "",
            "items": [_commit_view(c) for c in (rows or []) if isinstance(c, dict)],
            "has_next": has_next,
        }

    if view == "commit":
        sha = (fields.get("sha") or "").strip()
        if not SHA.fullmatch(sha):
            raise gh.GithubRepoError(400, "提交 SHA 无效。")
        data = repo.get(f"/commits/{sha}")
        files = []
        total = 0
        for row in data.get("files") or []:
            patch = row.get("patch") or ""
            kept = patch[:min(24000, PATCH_LIMIT - total)]
            total += len(kept)
            files.append({
                "path": row.get("filename") or "",
                "previous_path": row.get("previous_filename"),
                "status": row.get("status") or "",
                "added": int(row.get("additions") or 0),
                "deleted": int(row.get("deletions") or 0),
                "patch": kept,
                "truncated": len(patch) > len(kept),
            })
        stats = data.get("stats") or {}
        return {
            **_commit_view(data),
            "stats": {
                "total": int(stats.get("total") or 0),
                "additions": int(stats.get("additions") or 0),
                "deletions": int(stats.get("deletions") or 0),
            },
            "files": files,
        }

    if view == "milestones":
        page = _num(fields.get("page", "1"), "页码")
        state = fields.get("state", "open")
        if state not in ("open", "closed", "all"):
            raise gh.GithubRepoError(400, "里程碑状态无效。")
        rows, has_next = repo.page("/milestones", page, state=state, sort="due_on", direction="asc")
        return {
            "items": [{
                "number": m.get("number"),
                "title": m.get("title") or "",
                "description": m.get("description") or "",
                "state": m.get("state") or "open",
                "open_issues": int(m.get("open_issues") or 0),
                "closed_issues": int(m.get("closed_issues") or 0),
                "due_on": m.get("due_on"),
                "updated_at": m.get("updated_at"),
            } for m in (rows or []) if isinstance(m, dict)],
            "has_next": has_next,
        }

    if view == "workflows":
        try:
            wf_data = repo.get("/actions/workflows", per_page=50)
            runs_data = repo.get("/actions/runs", per_page=25)
        except gh.GithubRepoError as exc:
            raise _actions_hint(exc) from None
        workflows = [{
            "id": w.get("id"),
            "name": w.get("name") or "",
            "path": w.get("path") or "",
            "state": w.get("state") or "",
        } for w in (wf_data.get("workflows") or []) if isinstance(w, dict)]
        runs = [{
            "id": r.get("id"),
            "name": r.get("name") or r.get("display_title") or "",
            "display_title": r.get("display_title") or r.get("name") or "",
            "workflow_id": r.get("workflow_id"),
            "run_number": r.get("run_number"),
            "event": r.get("event") or "",
            "status": r.get("status") or "",
            "conclusion": r.get("conclusion") or "",
            "head_branch": r.get("head_branch") or "",
            "head_sha": r.get("head_sha") or "",
            "created_at": r.get("created_at"),
            "updated_at": r.get("updated_at"),
            "html_url": r.get("html_url") or "",
        } for r in (runs_data.get("workflow_runs") or []) if isinstance(r, dict)]
        return {"workflows": workflows, "runs": runs}

    if view == "workflow-jobs":
        run_id = _num(fields.get("run_id"), "运行 ID")
        try:
            data = repo.get(f"/actions/runs/{run_id}/jobs", per_page=50)
        except gh.GithubRepoError as exc:
            raise _actions_hint(exc) from None
        jobs = [{
            "id": j.get("id"),
            "name": j.get("name") or "",
            "status": j.get("status") or "",
            "conclusion": j.get("conclusion") or "",
            "started_at": j.get("started_at"),
            "completed_at": j.get("completed_at"),
            "html_url": j.get("html_url") or "",
            "steps": [{
                "number": s.get("number"),
                "name": s.get("name") or "",
                "status": s.get("status") or "",
                "conclusion": s.get("conclusion") or "",
            } for s in (j.get("steps") or []) if isinstance(s, dict)],
        } for j in (data.get("jobs") or []) if isinstance(j, dict)]
        return {"run_id": run_id, "jobs": jobs}

    if view == "workflow-job-logs":
        job_id = _num(fields.get("job_id"), "任务 ID")
        try:
            raw, _, _ = gh._request_raw(
                repo.token, "GET", f"/repos/{repo.slug}/actions/jobs/{job_id}/logs",
                accept="*/*", timeout=25, max_bytes=2 * 1024 * 1024,
            )
        except gh.GithubRepoError as exc:
            raise _actions_hint(exc) from None
        text = ANSI_RE.sub("", raw.decode("utf-8", "replace"))
        lines = text.splitlines()
        tail = lines[-200:]
        return {
            "job_id": job_id,
            "lines_total": len(lines),
            "truncated": len(lines) > 200,
            "text": "\n".join(tail),
        }

    if view == "insights":
        total_stars = int(repo.data.get("stargazers_count") or 0)
        loaders = {
            "views": lambda: repo.get("/traffic/views"),
            "clones": lambda: repo.get("/traffic/clones"),
            "referrers": lambda: repo.get("/traffic/popular/referrers"),
            "languages": lambda: repo.get("/languages"),
            "contributors": lambda: repo.get("/contributors", per_page=12),
            "stargazers": lambda: fetch_recent_stargazers(repo.token, repo.slug, total_stars, limit=30),
            "activity": lambda: gh._request_raw(
                repo.token, "GET", f"/repos/{repo.slug}/stats/commit_activity", timeout=15
            ),
        }
        out: dict = {"errors": {}, "activity_computing": False, "stargazers_total": total_stars}
        with ThreadPoolExecutor(max_workers=len(loaders)) as pool:
            futs = {k: pool.submit(fn) for k, fn in loaders.items()}
            for key, fut in futs.items():
                try:
                    val = fut.result()
                    if key == "languages" and isinstance(val, dict):
                        total = sum(int(v or 0) for v in val.values()) or 1
                        items = sorted(
                            [{"name": k, "bytes": int(v or 0), "pct": round((int(v or 0) / total) * 100, 1)}
                             for k, v in val.items()],
                            key=lambda x: -x["bytes"],
                        )
                        out["languages"] = items
                    elif key == "contributors" and isinstance(val, list):
                        out["contributors"] = [{
                            "login": c.get("login") or "",
                            "avatar_url": c.get("avatar_url") or "",
                            "contributions": int(c.get("contributions") or 0),
                            "html_url": c.get("html_url") or "",
                        } for c in val[:12] if isinstance(c, dict)]
                    elif key == "activity":
                        raw, status, _ = val
                        if status == 202 or not raw or not raw.strip():
                            out["activity_computing"] = True
                            out["activity"] = []
                        else:
                            import json as _json
                            parsed = _json.loads(raw)
                            out["activity"] = parsed if isinstance(parsed, list) else []
                    else:
                        out[key] = val
                except gh.GithubRepoError as exc:
                    out["errors"][key] = str(exc)
                except (ValueError, TypeError, OSError):
                    out["errors"][key] = "此项洞察暂时无法读取。"
        return out

    raise gh.GithubRepoError(404, "工作台栏目不存在。")


# ---------- Extended POST actions ----------

def _upload_asset(repo, release_id: int, name: str, content_type: str, raw: bytes) -> dict:
    clean_name = name.strip().replace("\\", "/").split("/")[-1]
    if not clean_name or len(clean_name) > 200 or re.search(r"[\x00-\x1f\x7f]", clean_name):
        raise gh.GithubRepoError(400, "附件文件名无效。")
    qs = urlencode({"name": clean_name})
    url = f"{gh.UPLOAD_ROOT}/repos/{repo.slug}/releases/{release_id}/assets?{qs}"
    data, _ = gh._request(
        repo.token, "POST", "",
        url_override=url,
        raw_body=raw,
        content_type=content_type or "application/octet-stream",
        timeout=60,
    )
    return {
        "id": data.get("id"),
        "name": data.get("name") or clean_name,
        "size": int(data.get("size") or len(raw)),
        "download_count": int(data.get("download_count") or 0),
        "content_type": data.get("content_type") or content_type,
        "browser_download_url": data.get("browser_download_url") or "",
        "updated_at": data.get("updated_at"),
    }


def act_ext(storage, repo, action: str, fields: dict):
    # ---- Files & online commit ----
    if action == "file-save":
        path = _safe_repo_path(fields.get("path", ""))
        message = _req_text(fields, "message", "提交说明", 500)
        content = fields.get("content")
        if not isinstance(content, str) or len(content.encode("utf-8")) > FILE_TEXT_LIMIT:
            raise gh.GithubRepoError(400, "文件内容无效或超过 512KB 在线编辑上限。")
        payload: dict = {
            "message": message,
            "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        }
        sha = (fields.get("sha") or "").strip()
        if sha:
            payload["sha"] = sha
        branch = (fields.get("branch") or "").strip()
        if branch:
            payload["branch"] = _valid_branch(branch)
        res, _ = repo.request(f"/contents/{_quote_path(path)}", "PUT", payload)
        info = (res or {}).get("content") or {}
        commit = (res or {}).get("commit") or {}
        return {"ok": True, "path": info.get("path") or path, "sha": info.get("sha") or "",
                "commit_sha": commit.get("sha") or ""}

    if action == "file-delete":
        path = _safe_repo_path(fields.get("path", ""))
        message = _req_text(fields, "message", "提交说明", 500)
        sha = _req_text(fields, "sha", "文件 SHA", 64)
        payload = {"message": message, "sha": sha}
        branch = (fields.get("branch") or "").strip()
        if branch:
            payload["branch"] = _valid_branch(branch)
        repo.request(f"/contents/{_quote_path(path)}", "DELETE", payload)
        return {"ok": True, "path": path}

    if action == "note-to-file":
        note_uid = _req_text(fields, "note_uid", "笔记", 64)
        note = storage.get_note(note_uid)
        if not note:
            raise gh.GithubRepoError(404, "未找到对应的日迹笔记。")
        path = _safe_repo_path(fields.get("path", ""))
        message = gh._text(fields, "message", "提交说明", 500) or f"docs: sync {note.get('title') or path}"
        branch = (fields.get("branch") or "").strip()
        body = str(note.get("body") or "")
        # Check existing sha if overwriting
        sha = ""
        try:
            q = {"ref": branch} if branch else {}
            existing = repo.get(f"/contents/{_quote_path(path)}", **q)
            if isinstance(existing, dict) and existing.get("type") == "file":
                sha = existing.get("sha") or ""
        except gh.GithubRepoError as exc:
            if exc.status != 404:
                raise
        payload = {
            "message": message,
            "content": base64.b64encode(body.encode("utf-8")).decode("ascii"),
        }
        if sha:
            payload["sha"] = sha
        if branch:
            payload["branch"] = _valid_branch(branch)
        res, _ = repo.request(f"/contents/{_quote_path(path)}", "PUT", payload)
        info = (res or {}).get("content") or {}
        return {"ok": True, "path": info.get("path") or path, "sha": info.get("sha") or ""}

    # ---- Branches ----
    if action == "branch-create":
        name = _valid_branch(fields.get("branch", ""), "新分支名")
        base_ref = _valid_branch(fields.get("base", "") or repo.data.get("default_branch") or "main", "来源分支")
        ref_data = repo.get(f"/git/ref/heads/{quote(base_ref, safe='/')}")
        sha = ((ref_data or {}).get("object") or {}).get("sha") or ""
        if not SHA.fullmatch(sha):
            raise gh.GithubRepoError(502, "未获取到来源分支的提交哈希。")
        created, _ = repo.request("/git/refs", "POST", {"ref": f"refs/heads/{name}", "sha": sha})
        return {"ok": True, "branch": name, "sha": ((created or {}).get("object") or {}).get("sha") or sha}

    if action == "branch-delete":
        name = _valid_branch(fields.get("branch", ""), "分支名")
        if name == repo.data.get("default_branch"):
            raise gh.GithubRepoError(400, "不能删除仓库默认分支。")
        repo.request(f"/git/refs/heads/{quote(name, safe='/')}", "DELETE")
        return {"ok": True, "branch": name}

    # ---- Pull Request lifecycle ----
    if action == "pull-create":
        title = _req_text(fields, "title", "PR 标题", 256)
        head = _valid_branch(fields.get("head", ""), "来源分支")
        base = _valid_branch(fields.get("base", "") or repo.data.get("default_branch") or "main", "目标分支")
        if head == base:
            raise gh.GithubRepoError(400, "来源分支与目标分支不能相同。")
        payload = {
            "title": title,
            "body": gh._text(fields, "body", "PR 描述", 65000),
            "head": head,
            "base": base,
            "draft": fields.get("draft") is True,
        }
        pr, _ = repo.request("/pulls", "POST", payload)
        return _discussion_view(pr)

    if action == "pull-update":
        number = _num(fields.get("number"), "PR 编号")
        payload = {}
        if "title" in fields:
            payload["title"] = _req_text(fields, "title", "PR 标题", 256)
        if "body" in fields:
            payload["body"] = gh._text(fields, "body", "PR 描述", 65000)
        if "state" in fields:
            st = fields.get("state")
            if st not in ("open", "closed"):
                raise gh.GithubRepoError(400, "请选择打开或关闭 PR。")
            payload["state"] = st
        labels = fields.get("labels")
        if not payload and labels is None:
            raise gh.GithubRepoError(400, "没有可保存的 PR 修改。")
        pr = repo.request(f"/pulls/{number}", "PATCH", payload)[0] if payload else repo.get(f"/pulls/{number}")
        if isinstance(labels, list):
            clean_labels = list(dict.fromkeys(str(lb).strip() for lb in labels if str(lb).strip()))[:30]
            repo.request(f"/issues/{number}", "PATCH", {"labels": clean_labels})
            pr = repo.get(f"/pulls/{number}")
        return _discussion_view(pr)

    if action == "pull-update-branch":
        number = _num(fields.get("number"), "PR 编号")
        res, _ = repo.request(f"/pulls/{number}/update-branch", "PUT", {})
        return {"ok": True, "message": (res or {}).get("message") or "已同步目标分支"}

    if action == "pull-inline-comment":
        number = _num(fields.get("number"), "PR 编号")
        sha = _req_text(fields, "sha", "提交 SHA", 64)
        if not SHA.fullmatch(sha):
            raise gh.GithubRepoError(400, "提交 SHA 无效。")
        path = _safe_repo_path(fields.get("path", ""))
        line = _num(fields.get("line"), "行号")
        side = fields.get("side", "RIGHT")
        if side not in ("LEFT", "RIGHT"):
            raise gh.GithubRepoError(400, "行内评论方向无效。")
        body = _req_text(fields, "body", "行内评论", 65000)
        res, _ = repo.request(f"/pulls/{number}/comments", "POST", {
            "body": body, "commit_id": sha, "path": path, "line": line, "side": side,
        })
        return _comment_view(res)

    # ---- Comments & Reactions ----
    if action == "comment-update":
        cid = _num(fields.get("comment_id"), "评论 ID")
        body = _req_text(fields, "body", "评论内容", 65000)
        res, _ = repo.request(f"/issues/comments/{cid}", "PATCH", {"body": body})
        return _comment_view(res)

    if action == "comment-delete":
        cid = _num(fields.get("comment_id"), "评论 ID")
        repo.request(f"/issues/comments/{cid}", "DELETE")
        return {"ok": True, "comment_id": cid}

    if action == "reaction":
        content = fields.get("content")
        if content not in REACTIONS:
            raise gh.GithubRepoError(400, "不支持的表情回应。")
        cid = fields.get("comment_id")
        if cid is not None:
            path = f"/issues/comments/{_num(cid, '评论 ID')}/reactions"
        else:
            path = f"/issues/{_num(fields.get('number'), '编号')}/reactions"
        res, _ = repo.request(path, "POST", {"content": content})
        return {"ok": True, "id": (res or {}).get("id"), "content": content}

    # ---- Labels ----
    if action == "label-create":
        name = _req_text(fields, "label_name", "标签名", 50)
        color = str(fields.get("color") or "0969da").lstrip("#")
        if not HEX_COLOR.fullmatch(color):
            raise gh.GithubRepoError(400, "标签颜色需为 6 位十六进制值。")
        desc = gh._text(fields, "description", "标签说明", 100)
        res, _ = repo.request("/labels", "POST", {"name": name, "color": color.lower(), "description": desc})
        return {"name": res.get("name"), "color": res.get("color"), "description": res.get("description") or ""}

    if action == "label-update":
        current = _req_text(fields, "current_name", "原标签名", 50)
        payload = {}
        if "label_name" in fields:
            payload["new_name"] = _req_text(fields, "label_name", "标签名", 50)
        if "color" in fields:
            color = str(fields.get("color") or "").lstrip("#")
            if not HEX_COLOR.fullmatch(color):
                raise gh.GithubRepoError(400, "标签颜色需为 6 位十六进制值。")
            payload["color"] = color.lower()
        if "description" in fields:
            payload["description"] = gh._text(fields, "description", "标签说明", 100)
        res, _ = repo.request(f"/labels/{quote(current, safe='')}", "PATCH", payload)
        return {"name": res.get("name"), "color": res.get("color"), "description": res.get("description") or ""}

    if action == "label-delete":
        current = _req_text(fields, "current_name", "标签名", 50)
        repo.request(f"/labels/{quote(current, safe='')}", "DELETE")
        return {"ok": True, "name": current}

    # ---- Milestones ----
    if action == "milestone-create":
        title = _req_text(fields, "title", "里程碑标题", 200)
        payload = {
            "title": title,
            "description": gh._text(fields, "description", "说明", 2000),
            "state": "open",
        }
        due = (fields.get("due_on") or "").strip()
        if due:
            payload["due_on"] = due if "T" in due else f"{due}T23:59:59Z"
        res, _ = repo.request("/milestones", "POST", payload)
        return {"number": res.get("number"), "title": res.get("title"), "state": res.get("state")}

    if action == "milestone-update":
        number = _num(fields.get("number"), "里程碑编号")
        payload = {}
        if "title" in fields:
            payload["title"] = _req_text(fields, "title", "里程碑标题", 200)
        if "description" in fields:
            payload["description"] = gh._text(fields, "description", "说明", 2000)
        if "state" in fields:
            if fields["state"] not in ("open", "closed"):
                raise gh.GithubRepoError(400, "里程碑状态无效。")
            payload["state"] = fields["state"]
        if "due_on" in fields:
            due = (fields.get("due_on") or "").strip()
            payload["due_on"] = (due if "T" in due else f"{due}T23:59:59Z") if due else None
        res, _ = repo.request(f"/milestones/{number}", "PATCH", payload)
        return {"number": res.get("number"), "title": res.get("title"), "state": res.get("state")}

    if action == "milestone-delete":
        number = _num(fields.get("number"), "里程碑编号")
        repo.request(f"/milestones/{number}", "DELETE")
        return {"ok": True, "number": number}

    # ---- Releases extended ----
    if action == "release-update":
        number = _num(fields.get("number"), "发布编号")
        current = _release_view(repo.get(f"/releases/{number}"))
        if fields.get("revision") and current["revision"] != fields.get("revision"):
            raise gh.GithubRepoError(409, "发布内容已发生变化，请刷新后再编辑。")
        payload = {
            "name": _req_text(fields, "title", "发布标题", 256),
            "body": gh._text(fields, "body", "发布说明", 65000),
            "prerelease": fields.get("prerelease") is True,
        }
        if "tag" in fields and str(fields["tag"]).strip():
            payload["tag_name"] = str(fields["tag"]).strip()
        if "target" in fields and str(fields["target"]).strip():
            payload["target_commitish"] = str(fields["target"]).strip()
        if current["draft"] and "draft" in fields:
            payload["draft"] = fields["draft"] is True
        return _release_view(repo.request(f"/releases/{number}", "PATCH", payload)[0])

    if action == "release-delete":
        number = _num(fields.get("number"), "发布编号")
        repo.request(f"/releases/{number}", "DELETE")
        return {"ok": True, "number": number}

    if action == "release-notes-auto":
        tag = _req_text(fields, "tag", "版本标签", 255)
        payload = {"tag_name": tag}
        if fields.get("target"):
            payload["target_commitish"] = str(fields["target"]).strip()
        if fields.get("previous_tag"):
            payload["previous_tag_name"] = str(fields["previous_tag"]).strip()
        res, _ = repo.request("/releases/generate-notes", "POST", payload)
        return {"name": (res or {}).get("name") or tag, "body": (res or {}).get("body") or ""}

    if action == "release-asset-upload":
        number = _num(fields.get("number"), "发布编号")
        local_path = str(fields.get("file_path") or "").strip()
        if local_path:
            resolved = os.path.abspath(local_path)
            lower_p = resolved.replace("/", "\\").lower()
            if any(seg in lower_p for seg in _BLOCKED_UPLOAD_PARTS):
                raise gh.GithubRepoError(403, "出于安全考虑，不允许直接上传系统或凭证目录中的文件。")
            if not os.path.isfile(resolved):
                raise gh.GithubRepoError(400, "本地文件不存在或不是普通文件。")
            size = os.path.getsize(resolved)
            if size <= 0:
                raise gh.GithubRepoError(400, "不能上传空文件。")
            if size > ASSET_STREAM_MAX_BYTES:
                raise gh.GithubRepoError(400, "单个附件超过 GitHub 2GB 上限。")
            filename = str(fields.get("filename") or os.path.basename(resolved)).strip()
            clean_name = filename.replace("\\", "/").split("/")[-1]
            if not clean_name or len(clean_name) > 200 or re.search(r"[\x00-\x1f\x7f]", clean_name):
                raise gh.GithubRepoError(400, "附件文件名无效。")
            guessed, _ = mimetypes.guess_type(clean_name)
            ctype = str(fields.get("content_type") or guessed or "application/octet-stream")[:120]
            data = gh._stream_upload_asset(repo.token, repo.slug, number, resolved, clean_name, ctype)
            return {
                "id": data.get("id"),
                "name": data.get("name") or clean_name,
                "size": int(data.get("size") or size),
                "download_count": int(data.get("download_count") or 0),
                "content_type": data.get("content_type") or ctype,
                "browser_download_url": data.get("browser_download_url") or "",
                "updated_at": data.get("updated_at"),
            }

        filename = _req_text(fields, "filename", "附件名", 200)
        b64 = fields.get("content_base64")
        if not isinstance(b64, str) or not b64:
            raise gh.GithubRepoError(400, "缺少附件内容。")
        try:
            raw = base64.b64decode(b64, validate=False)
        except (ValueError, binascii.Error):
            raise gh.GithubRepoError(400, "附件编码无效。") from None
        if len(raw) > ASSET_MAX_BYTES:
            raise gh.GithubRepoError(400, "单个附件不能超过 50MB。")
        ctype = str(fields.get("content_type") or "application/octet-stream")[:120]
        return _upload_asset(repo, number, filename, ctype, raw)

    if action == "fork-sync":
        if not repo.data.get("fork"):
            raise gh.GithubRepoError(400, "当前仓库不是 Fork，无需同步上游。")
        branch = _valid_branch(fields.get("branch", "") or repo.data.get("default_branch") or "main", "分支")
        res, _ = repo.request("/merge-upstream", "POST", {"branch": branch})
        return {
            "ok": True,
            "branch": branch,
            "merge_type": (res or {}).get("merge_type") or "",
            "message": (res or {}).get("message") or "已同步上游仓库。",
        }

    if action == "release-asset-delete":
        asset_id = _num(fields.get("asset_id"), "附件 ID")
        repo.request(f"/releases/assets/{asset_id}", "DELETE")
        return {"ok": True, "asset_id": asset_id}

    # ---- GitHub Actions ----
    if action == "workflow-rerun":
        run_id = _num(fields.get("run_id"), "运行 ID")
        failed_only = fields.get("failed_only") is True
        endpoint = f"/actions/runs/{run_id}/rerun-failed-jobs" if failed_only else f"/actions/runs/{run_id}/rerun"
        try:
            repo.request(endpoint, "POST", {})
        except gh.GithubRepoError as exc:
            raise _actions_hint(exc) from None
        return {"ok": True, "run_id": run_id, "failed_only": failed_only}

    if action == "workflow-dispatch":
        wf_id = fields.get("workflow_id")
        if type(wf_id) is not int and not (isinstance(wf_id, str) and re.fullmatch(r"[A-Za-z0-9._-]{1,128}", wf_id)):
            raise gh.GithubRepoError(400, "工作流 ID 无效。")
        ref = _valid_branch(fields.get("ref", "") or repo.data.get("default_branch") or "main", "运行分支")
        inputs = fields.get("inputs") if isinstance(fields.get("inputs"), dict) else {}
        try:
            repo.request(f"/actions/workflows/{quote(str(wf_id), safe='')}/dispatches", "POST", {
                "ref": ref, "inputs": inputs,
            })
        except gh.GithubRepoError as exc:
            raise _actions_hint(exc) from None
        return {"ok": True, "workflow_id": wf_id, "ref": ref}

    # ---- Daymark Todo -> GitHub Issue ----
    if action == "todo-to-issue":
        todo_id = _num(fields.get("todo_id"), "待办 ID")
        todo = storage.get_todo(todo_id)
        if not todo:
            raise gh.GithubRepoError(404, "未找到对应的日迹待办。")
        title = _req_text({"title": todo.get("title") or ""}, "title", "Issue 标题", 256)
        body_parts = []
        if todo.get("notes"):
            body_parts.append(str(todo["notes"]))
        if todo.get("due_at"):
            body_parts.append(f"截止时间：{todo['due_at']}")
        body = "\n\n".join(body_parts)
        issue, _ = repo.request("/issues", "POST", {"title": title, "body": body})
        url = issue.get("html_url") or f"https://github.com/{repo.slug}/issues/{issue.get('number')}"
        try:
            old_notes = str(todo.get("notes") or "")
            if url not in old_notes:
                storage.update_todo(todo_id, notes=(f"{old_notes}\n\nGitHub: {url}".strip())[:2000])
        except Exception:
            log.warning("回写 GitHub Issue 链接至待办 #%s 失败", todo_id, exc_info=True)
        return _discussion_view(issue)

    raise gh.GithubRepoError(404, "工作台操作不存在。")
