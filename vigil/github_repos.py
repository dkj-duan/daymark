"""Manage personal GitHub repositories from the local Trending workspace."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

from .settings_contract import github_token


API_ROOT = "https://api.github.com"
PAGE_SIZE = 30
LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
REPO_NAME = re.compile(r"[A-Za-z0-9._-]{1,100}")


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


def _request(token: str, method: str, path: str, payload: dict | None = None):
    request = urllib.request.Request(
        API_ROOT + path,
        data=json.dumps(payload).encode("utf-8") if payload is not None else None,
        headers={
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "Daymark",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method=method,
    )
    request.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read()), response.headers
    except urllib.error.HTTPError as exc:
        with exc:
            raise _github_error(exc, method) from None
    except (OSError, ValueError):
        message = ("未收到 GitHub 的写入结果。请先刷新仓库列表，再决定是否重试。"
                   if method != "GET" else "无法读取 GitHub 响应，请检查网络后重试。")
        raise GithubRepoError(502, message) from None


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
    return {
        "id": repo["id"],
        "name": name,
        "url": f"https://github.com/{login}/{name}",
        "description": repo.get("description") or "",
        "homepage": repo.get("homepage") or "",
        "private": bool(repo.get("private")),
        "archived": bool(repo.get("archived")),
        "fork": bool(repo.get("fork")),
        "default_branch": repo.get("default_branch") or "",
        "language": repo.get("language") or "",
        "updated_at": repo.get("updated_at"),
        "has_issues": bool(repo.get("has_issues")),
        "stars": int(repo.get("stargazers_count") or 0),
        "forks": int(repo.get("forks_count") or 0),
        "open_issues": int(repo.get("open_issues_count") or 0),
        "pushed_at": repo.get("pushed_at"),
        "can_edit": (repo.get("permissions") or {}).get("admin") is not False,
    }


def _owned(repo: dict, login: str) -> bool:
    owner = (repo.get("owner") or {}).get("login")
    return isinstance(owner, str) and owner.casefold() == login.casefold()


def list_repos(storage, page: int, page_size: int = PAGE_SIZE) -> dict:
    token = _credential(storage)
    login, access = _identity(token)
    query = urllib.parse.urlencode({
        "affiliation": "owner", "sort": "updated", "direction": "desc",
        "per_page": page_size, "page": page,
    })
    repos, headers = _request(token, "GET", f"/user/repos?{query}")
    if not isinstance(repos, list):
        raise GithubRepoError(502, "GitHub 未返回有效的仓库列表。")
    return {
        "login": login,
        "repo_access": access,
        "items": [_view(repo, login) for repo in repos
                  if _owned(repo, login) and _valid_name(repo.get("name"))],
        "has_next": bool(re.search(r';\s*rel="next"', headers.get("Link", ""))),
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
    token, login, access = _write_identity(storage, body)
    if private and access == "public":
        raise GithubRepoError(403, "当前 Token 仅能管理公开仓库，请重新授权后再创建私有仓库。")
    repo, _ = _request(token, "POST", "/user/repos", {
        "name": name, "description": description, "private": private,
    })
    return _view(repo, login)


def update_repo(storage, body: dict) -> dict:
    name, repo_id = body.get("name"), body.get("id")
    if not _valid_name(name) or type(repo_id) is not int or repo_id < 1:
        raise GithubRepoError(400, "请选择有效的仓库。")
    if "archived" in body:
        if type(body["archived"]) is not bool or "description" in body or "homepage" in body:
            raise GithubRepoError(400, "请选择归档或恢复。")
        changes = {"archived": body["archived"]}
    else:
        changes = {"description": _text(body, "description", "描述", 350),
                   "homepage": _text(body, "homepage", "主页链接", 255)}
        if changes["homepage"]:
            try:
                url = urllib.parse.urlsplit(changes["homepage"])
                valid = url.scheme in ("https", "http") and bool(url.hostname) and url.username is None
            except ValueError:
                valid = False
            if not valid:
                raise GithubRepoError(400, "主页链接应以 http:// 或 https:// 开头。")

    token, login, _ = _write_identity(storage, body)
    path = f"/repos/{login}/{name}"
    current, _ = _request(token, "GET", path)
    if (current.get("id") != repo_id or not _owned(current, login)
            or str(current.get("name")).casefold() != name.casefold()):
        raise GithubRepoError(409, "仓库已发生变化，请刷新列表后重新操作。")
    if (current.get("permissions") or {}).get("admin") is False:
        raise GithubRepoError(403, "当前凭证没有此仓库的管理权限。")
    if current.get("archived") and "archived" not in changes:
        raise GithubRepoError(409, "请先恢复已归档的仓库，再编辑仓库信息。")
    if "archived" in changes and changes["archived"] == bool(current.get("archived")):
        return _view(current, login)
    repo, _ = _request(token, "PATCH", path, changes)
    return _view(repo, login)
