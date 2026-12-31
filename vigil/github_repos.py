"""Manage personal GitHub repositories from the local Trending workspace."""
from __future__ import annotations

import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .settings_contract import github_token


API_ROOT = "https://api.github.com"
UPLOAD_ROOT = "https://uploads.github.com"
PAGE_SIZE = 30
REQUEST_TIMEOUT_S = 8  # 常规工作台请求，Release 附件上传单独设置时限
LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
REPO_NAME = re.compile(r"[A-Za-z0-9._-]{1,100}")
TOPIC_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,49}")

_RATE_LOCK = threading.Lock()
_RATE_STATE: dict = {"limit": 0, "remaining": 0, "reset": 0, "updated_at": 0}


def _record_rate_limit(headers) -> None:
    if not headers:
        return
    try:
        lim = headers.get("X-RateLimit-Limit")
        rem = headers.get("X-RateLimit-Remaining")
        rst = headers.get("X-RateLimit-Reset")
        if lim is None or rem is None:
            return
        with _RATE_LOCK:
            _RATE_STATE["limit"] = int(lim)
            _RATE_STATE["remaining"] = int(rem)
            _RATE_STATE["reset"] = int(rst or 0)
            _RATE_STATE["updated_at"] = int(time.time())
    except (ValueError, TypeError):
        return


def get_rate_limit(storage=None, *, refresh: bool = False) -> dict:
    if refresh and storage is not None:
        token = _credential(storage)
        data, headers = _request(token, "GET", "/rate_limit")
        _record_rate_limit(headers)
        core = ((data or {}).get("resources") or {}).get("core") or {}
        if core.get("limit"):
            with _RATE_LOCK:
                _RATE_STATE["limit"] = int(core.get("limit") or 0)
                _RATE_STATE["remaining"] = int(core.get("remaining") or 0)
                _RATE_STATE["reset"] = int(core.get("reset") or 0)
                _RATE_STATE["updated_at"] = int(time.time())
    with _RATE_LOCK:
        return dict(_RATE_STATE)


class GithubRepoError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _credential(storage) -> str:
    token = github_token(storage)
    if not token:
        raise GithubRepoError(403, "请先在日迹中授权管理 GitHub 仓库。")
    return token


def oauth_repo_access(scope_header: str | None) -> str:
    if not isinstance(scope_header, str):
        return "unknown"  # 细粒度 Token 由 GitHub 逐操作检查权限。
    scopes = set(re.split(r"[\s,]+", scope_header.strip()))
    if "repo" in scopes:
        return "full"
    if "public_repo" in scopes:
        return "public"
    return "read_only"


def _github_error(exc: urllib.error.HTTPError, method: str) -> GithubRepoError:
    status = exc.code
    if status == 429 or (status == 403 and exc.headers.get("X-RateLimit-Remaining") == "0"):
        return GithubRepoError(429, "已达到 GitHub 请求频率限制，请稍后重试。")
    if status == 401:
        return GithubRepoError(403, "GitHub 授权已失效，请重新登录或更新 Token。")
    if status == 403:
        message = ("当前 Token 缺少此仓库的写入权限，请在日迹中重新授权。"
                   if method != "GET" else "GitHub 拒绝访问，请检查所选账号和凭证权限。")
        return GithubRepoError(403, message)
    if status == 404:
        return GithubRepoError(404, "GitHub 资源不存在，或当前凭证无权访问。请刷新后重试。")
    if status == 405:
        return GithubRepoError(405, "GitHub 当前不允许此操作，请检查仓库规则和合并状态。")
    if status in (409, 422):
        return GithubRepoError(status, "GitHub 拒绝了操作，请检查输入、资源状态和仓库规则。")
    return GithubRepoError(502, f"GitHub 请求失败（HTTP {status}），请稍后重试。")


def _network_error(exc, method: str, timeout: int) -> GithubRepoError:
    # urllib 会把建连超时包装成 URLError，读取超时则直接抛 TimeoutError。
    reason = getattr(exc, "reason", exc)
    message = (f"GitHub 请求超时（{timeout} 秒）。" if isinstance(reason, TimeoutError)
               else "未收到有效的 GitHub 响应。")
    if method == "GET":
        return GithubRepoError(502, message + "请检查网络或代理后重试。")
    return GithubRepoError(502, message + "写入结果未知，请先刷新确认，再决定是否重试。")


def _request(token: str, method: str, path: str, payload: dict | None = None, *,
             url_override: str | None = None, raw_body: bytes | None = None,
             content_type: str = "application/json", timeout: int = REQUEST_TIMEOUT_S):
    target = url_override or (API_ROOT + path)
    parsed = urllib.parse.urlsplit(target)
    if parsed.scheme != "https" or parsed.hostname not in ("api.github.com", "uploads.github.com"):
        raise GithubRepoError(400, "不允许的 GitHub 请求地址。")
    body = raw_body if raw_body is not None else (
        json.dumps(payload).encode("utf-8") if payload is not None else None
    )
    request = urllib.request.Request(
        target,
        data=body,
        headers={
            "Accept": "application/vnd.github+json",
            "Content-Type": content_type,
            "User-Agent": "Daymark",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method=method,
    )
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            _record_rate_limit(response.headers)
            raw = response.read()
            if not raw or not raw.strip():
                return {}, response.headers
            return json.loads(raw), response.headers
    except urllib.error.HTTPError as exc:
        with exc:
            _record_rate_limit(exc.headers)
            raise _github_error(exc, method) from None
    except (OSError, http.client.HTTPException, ValueError) as exc:
        raise _network_error(exc, method, timeout) from None


def _request_raw(token: str, method: str, path: str, *, accept: str = "application/vnd.github+json",
                 timeout: int = REQUEST_TIMEOUT_S, max_bytes: int = 2 * 1024 * 1024) -> tuple[bytes, int, object]:
    """Send a GitHub API request and return raw bytes + HTTP status + headers.
    Uses add_unredirected_header so Authorization is stripped on 302 (e.g. job logs)."""
    request = urllib.request.Request(
        API_ROOT + path,
        headers={
            "Accept": accept,
            "User-Agent": "Daymark",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method=method,
    )
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            _record_rate_limit(response.headers)
            data = response.read(max_bytes + 1)
            return data[:max_bytes], getattr(response, "status", 200), response.headers
    except urllib.error.HTTPError as exc:
        with exc:
            _record_rate_limit(exc.headers)
            raise _github_error(exc, method) from None
    except (OSError, http.client.HTTPException) as exc:
        raise _network_error(exc, method, timeout) from None


def _stream_upload_asset(token: str, slug: str, release_id: int, file_path: str,
                         filename: str, content_type: str = "application/octet-stream",
                         timeout: int = 600) -> dict:
    """Stream a local file directly to uploads.github.com without loading it into RAM."""
    size = os.path.getsize(file_path)
    qs = urllib.parse.urlencode({"name": filename})
    target = f"{UPLOAD_ROOT}/repos/{slug}/releases/{release_id}/assets?{qs}"
    with open(file_path, "rb") as fh:
        request = urllib.request.Request(
            target,
            data=fh,
            headers={
                "Accept": "application/vnd.github+json",
                "Content-Type": content_type or "application/octet-stream",
                "Content-Length": str(size),
                "User-Agent": "Daymark",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            method="POST",
        )
        request.add_unredirected_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                _record_rate_limit(response.headers)
                raw = response.read()
                return json.loads(raw) if raw and raw.strip() else {}
        except urllib.error.HTTPError as exc:
            with exc:
                _record_rate_limit(exc.headers)
                raise _github_error(exc, "POST") from None
        except (OSError, ValueError):
            raise GithubRepoError(502, "流式上传附件失败，请检查网络与文件后重试。") from None


def _identity(token: str) -> tuple[str, str]:
    data, headers = _request(token, "GET", "/user")
    login = data.get("login") if isinstance(data, dict) else None
    if not isinstance(login, str) or not LOGIN.fullmatch(login):
        raise GithubRepoError(502, "GitHub 未返回有效的账号。")
    return login, oauth_repo_access(headers.get("X-OAuth-Scopes"))


def _valid_name(name) -> bool:
    return isinstance(name, str) and name not in (".", "..") and bool(REPO_NAME.fullmatch(name))


def _view(repo: dict, login: str) -> dict:
    name = repo["name"]
    owner = (repo.get("owner") or {}).get("login") or login
    is_owner = owner.casefold() == login.casefold()
    lic = repo.get("license") or {}
    return {
        "id": repo["id"],
        "name": name,
        "owner": owner,
        "full_name": f"{owner}/{name}",
        "is_owner": is_owner,
        "url": repo.get("html_url") or f"https://github.com/{owner}/{name}",
        "description": repo.get("description") or "",
        "homepage": repo.get("homepage") or "",
        "private": bool(repo.get("private")),
        "archived": bool(repo.get("archived")),
        "fork": bool(repo.get("fork")),
        "default_branch": repo.get("default_branch") or "",
        "language": repo.get("language") or "",
        "topics": [str(t) for t in (repo.get("topics") or [])][:20],
        "license": str(lic.get("spdx_id") or "") if isinstance(lic, dict) else "",
        "updated_at": repo.get("updated_at"),
        "has_issues": bool(repo.get("has_issues")),
        "has_wiki": bool(repo.get("has_wiki")),
        "has_discussions": bool(repo.get("has_discussions")),
        "stars": int(repo.get("stargazers_count") or 0),
        "forks": int(repo.get("forks_count") or 0),
        "open_issues": int(repo.get("open_issues_count") or 0),
        "pushed_at": repo.get("pushed_at"),
        "can_edit": (repo.get("permissions") or {}).get("admin") is not False,
    }


def _owned(repo: dict, login: str) -> bool:
    owner = (repo.get("owner") or {}).get("login")
    return isinstance(owner, str) and owner.casefold() == login.casefold()


def _valid_topics(topics) -> list[str]:
    if not isinstance(topics, list) or len(topics) > 20:
        raise GithubRepoError(400, "Topics 最多 20 个。")
    cleaned = []
    for item in topics:
        if not isinstance(item, str):
            raise GithubRepoError(400, "Topic 格式无效。")
        val = item.strip().lower().replace(" ", "-")
        if not val:
            continue
        if not TOPIC_NAME.fullmatch(val):
            raise GithubRepoError(400, f"Topic「{val}」只能包含小写字母、数字和连字符。")
        if val not in cleaned:
            cleaned.append(val)
    return cleaned


def list_repos(storage, page: int, page_size: int = PAGE_SIZE, affiliation: str = "owner") -> dict:
    token = _credential(storage)
    login, access = _identity(token)
    include_all = affiliation == "all"
    query = urllib.parse.urlencode({
        "affiliation": "owner,collaborator,organization_member" if include_all else "owner",
        "sort": "updated", "direction": "desc",
        "per_page": page_size, "page": page,
    })
    repos, headers = _request(token, "GET", f"/user/repos?{query}")
    if not isinstance(repos, list):
        raise GithubRepoError(502, "GitHub 未返回有效的仓库列表。")
    items = [
        _view(repo, login) for repo in repos
        if _valid_name(repo.get("name")) and (include_all or _owned(repo, login))
    ]
    return {
        "login": login,
        "repo_access": access,
        "affiliation": "all" if include_all else "owner",
        "items": items,
        "has_next": bool(re.search(r';\s*rel="next"', headers.get("Link", ""))),
        "rate_limit": get_rate_limit(),
    }


def _text(body: dict, key: str, label: str, limit: int) -> str:
    value = body.get(key, "")
    if not isinstance(value, str) or len(value.strip()) > limit:
        raise GithubRepoError(400, f"{label}最多 {limit} 个字符。")
    return value.strip()


def _write_identity(storage, body: dict) -> tuple[str, str, str]:
    token = _credential(storage)
    login, access = _identity(token)
    if login != body.get("login"):
        raise GithubRepoError(409, "GitHub 当前账号已更换，请刷新列表后重新操作。")
    if access == "read_only":
        raise GithubRepoError(403, "当前 Token 仅可读取，请在日迹中重新授权仓库管理。")
    return token, login, access


def create_repo(storage, body: dict) -> dict:
    name = _text(body, "name", "仓库名", 100)
    if not _valid_name(name):
        raise GithubRepoError(400, "仓库名只能包含字母、数字、点、下划线和连字符。")
    private = body.get("private", True)
    if type(private) is not bool:
        raise GithubRepoError(400, "请选择公开或私有。")
    description = _text(body, "description", "描述", 350)
    payload: dict = {"name": name, "description": description, "private": private}
    if body.get("auto_init") is True:
        payload["auto_init"] = True
    gi = _text(body, "gitignore_template", ".gitignore 模板", 80) if "gitignore_template" in body else ""
    if gi:
        payload["gitignore_template"] = gi
    lic = _text(body, "license_template", "开源协议", 80) if "license_template" in body else ""
    if lic:
        payload["license_template"] = lic
    if "homepage" in body:
        hp = _text(body, "homepage", "主页链接", 255)
        if hp:
            _check_homepage(hp)
            payload["homepage"] = hp
    token, login, access = _write_identity(storage, body)
    if private and access == "public":
        raise GithubRepoError(403, "当前 Token 仅能管理公开仓库，请重新授权后再创建私有仓库。")
    repo, _ = _request(token, "POST", "/user/repos", payload)
    return _view(repo, login)


def _check_homepage(hp: str) -> None:
    try:
        url = urllib.parse.urlsplit(hp)
        valid = url.scheme in ("https", "http") and bool(url.hostname) and url.username is None
    except ValueError:
        valid = False
    if not valid:
        raise GithubRepoError(400, "主页链接应以 http:// 或 https:// 开头。")


def update_repo(storage, body: dict) -> dict:
    name, repo_id = body.get("name"), body.get("id")
    if not _valid_name(name) or type(repo_id) is not int or repo_id < 1:
        raise GithubRepoError(400, "请选择有效的仓库。")
    req_owner = body.get("owner")
    changes: dict = {}
    topics_patch = None
    if "archived" in body:
        if type(body["archived"]) is not bool or any(
            k in body for k in ("description", "homepage", "private", "topics", "default_branch", "has_issues", "has_wiki", "has_discussions")
        ):
            raise GithubRepoError(400, "请选择归档或恢复。")
        changes["archived"] = body["archived"]
    else:
        if "description" in body:
            changes["description"] = _text(body, "description", "描述", 350)
        if "homepage" in body:
            hp = _text(body, "homepage", "主页链接", 255)
            if hp:
                _check_homepage(hp)
            changes["homepage"] = hp
        if "private" in body:
            if type(body["private"]) is not bool:
                raise GithubRepoError(400, "可见性参数无效。")
            changes["private"] = body["private"]
        if "default_branch" in body:
            branch = _text(body, "default_branch", "默认分支", 255)
            if branch:
                changes["default_branch"] = branch
        for flag in ("has_issues", "has_wiki", "has_discussions"):
            if flag in body:
                if type(body[flag]) is not bool:
                    raise GithubRepoError(400, f"{flag} 参数无效。")
                changes[flag] = body[flag]
        if "topics" in body:
            topics_patch = _valid_topics(body["topics"])
        if not changes and topics_patch is None:
            raise GithubRepoError(400, "没有可保存的仓库修改。")

    token, login, access = _write_identity(storage, body)
    owner = login
    if isinstance(req_owner, str) and req_owner.strip() and req_owner.strip().casefold() != login.casefold():
        if not LOGIN.fullmatch(req_owner.strip()):
            raise GithubRepoError(400, "仓库所属账号无效。")
        owner = req_owner.strip()
    if changes.get("private") is True and access == "public":
        raise GithubRepoError(403, "当前 Token 仅能管理公开仓库，无法切换为私有。")
    path = f"/repos/{owner}/{name}"
    current, _ = _request(token, "GET", path)
    cur_owner = (current.get("owner") or {}).get("login") or ""
    if (current.get("id") != repo_id or cur_owner.casefold() != owner.casefold()
            or str(current.get("name")).casefold() != name.casefold()):
        raise GithubRepoError(409, "仓库已发生变化，请刷新列表后重新操作。")
    if (current.get("permissions") or {}).get("admin") is False:
        raise GithubRepoError(403, "当前凭证没有此仓库的管理权限。")
    if current.get("archived") and "archived" not in changes:
        raise GithubRepoError(409, "请先恢复已归档的仓库，再编辑仓库信息。")
    if "archived" in changes and changes["archived"] == bool(current.get("archived")):
        return _view(current, login)
    repo = current
    if changes:
        repo, _ = _request(token, "PATCH", path, changes)
    if topics_patch is not None:
        topic_res, _ = _request(token, "PUT", f"{path}/topics", {"names": topics_patch})
        repo = {**repo, "topics": (topic_res or {}).get("names", topics_patch)}
    return _view(repo, login)
