"""GitHub 热门项目：按天抓取 + 本地缓存 + 单项 LLM 解读。

两个口径（用户拍板都要）：
- new  近 7 天创建、按 star 排序 —— 「新贵榜」（今天的热门新项目）；
- top  全局按 star 排序 —— 「总榜」（变化慢，同样按天缓存）。

页面设计：**先出榜**（不做整榜总结），每个项目一个「AI 解读」按钮，
对单个项目生成总结+解释（summarize_item），结果写回缓存 payload 的
`items[i].ai`，同天同榜不重复花钱。

规矩（对齐日历的「不重复调公共 API」）：
- 数据源是 GitHub 官方 Search API（匿名 60 次/时；设置里的 GitHub Token
  或环境变量 GITHUB_TOKEN 可提到 5000 次/时）；
- **成功即按天缓存**（gh_trending，key=日期|scope），当天再看只读本地；
- refresh=1 强制重抓（用户明确点「刷新」才算）；
- LLM 走 settings 的 github 场景（llm_config(storage, 'github')），
  没配 Key 时按钮点了给引导提示——LLM 挂了不影响看榜。
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("vigil.trending")

API_URL = "https://api.github.com/search/repositories"
FETCH_TIMEOUT_S = 10
TOP_PER_PAGE = 20
NEW_LOOKBACK_DAYS = 7
README_URL = "https://api.github.com/repos/{repo}/readme"
# 三源链：raw（无配额，网络错误重试抗代理抖动）→ 官方 API（配额可用时最快、能发现
# .github/ 等非根目录 README；匿名 60 次/时，代理共享出口 IP 常被别人打满 → 403）
# → jsdelivr CDN（保底：raw 被墙且 API 限流时仍能活，无配额但经代理可能慢，只试一次）。
# 前两个源只认确切路径，按常见文件名依次猜；API 404 = 仓库真没有 README，直接抛。
README_RAW_NAMES = ("README.md", "README", "readme.md", "README.rst",
                    "README.txt", "Readme.md")
README_RAW_URL = "https://raw.githubusercontent.com/{repo}/HEAD/{name}"
README_CDN_URL = "https://cdn.jsdelivr.net/gh/{repo}@HEAD/{name}"
README_TRY_ATTEMPTS = 2       # 单个 URL 网络错误的尝试次数（404 不重试、直接换候选）
# 完整 README 直接喂（用户上下文 131072 token：20 万字符英文 ≈ 5 万 token，
# 覆盖率对常见 README 是全量）；只拦异常巨型 README 防撑爆与浪费。
README_MAX_CHARS = 200_000

SCOPES = ("new", "top")

SCOPE_LABEL = {"new": "新贵榜", "top": "总榜"}

_ITEM_SYSTEM = (
    "你是资深技术编辑，用简体中文解读一个 GitHub 项目。"
    "输入含榜单字段与 README 全文：**「是什么」「怎么使用」「部署方式」以 README 为主要依据**"
    "（没有 README 时才凭描述与话题推断，且点到为止）。"
    "输出 Markdown，四节，每节 3~5 句或要点列表："
    "`## 是什么`（解决什么问题、核心亮点、技术栈与形态〔库/CLI/服务/插件/模板〕）；"
    "`## 值得看吗`（适合谁、与同类比的差异、结合星标与创建时间说说为什么值得关注）；"
    "`## 怎么使用`（上手路径：安装或引入方式 → 最小可用示例或常用命令 → 典型使用场景；"
    "命令与参数必须照抄 README，README 没给就明写「README 未给出具体命令」并建议去"
    "Quick Start / Docs / 官网找，绝不编造命令、参数或版本号）；"
    "`## 部署方式`（怎么跑起来：按 README 实际提供的写——Docker/Compose、包管理器安装、"
    "二进制下载、源码运行、作为库引入等；要指出前置依赖：数据库、环境变量、API Key、"
    "中间件；README 完全没提部署就写「引入即用，README 未提供独立部署说明」）。"
    "不要编造星标数、贡献者、命令或不存在的特性；语言精炼，不要客套话，不要复述字段。"
)


def _today_str(now: datetime.datetime | None = None) -> str:
    return (now or datetime.datetime.now()).strftime("%Y-%m-%d")


def _query(scope: str, today: str) -> str:
    if scope == "top":
        return "stars:>1000"
    d = datetime.date.fromisoformat(today) - datetime.timedelta(days=NEW_LOOKBACK_DAYS)
    return f"created:>={d.isoformat()}"


def _headers(token: str = "") -> dict:
    h = {"User-Agent": "Daymark/1.0 (local-first calendar & trending cache)",
         "Accept": "application/vnd.github+json"}
    tok = (token or os.environ.get("GITHUB_TOKEN") or "").strip()
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return h


def _gh_token(storage) -> str:
    """设置里的 GitHub Token（没有 storage / 没配就空串，_headers 再回落环境变量）。"""
    try:
        from .settings_contract import github_token
        return github_token(storage)
    except Exception:               # noqa: BLE001 - 凭证缺失不该挡抓取
        return ""


def fetch_items(scope: str, today: str, fetcher=None, token: str = "") -> list[dict]:
    """调 Search API 并映射成页面项。fetcher 可注入（测试打桩）；token 提额。"""
    q = urllib.parse.urlencode({
        "q": _query(scope, today),
        "sort": "stars", "order": "desc", "per_page": str(TOP_PER_PAGE),
    })
    if fetcher is not None:
        raw = fetcher(scope, today) or {}
    else:
        req = urllib.request.Request(f"{API_URL}?{q}", headers=_headers(token))
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
    out = []
    for it in (raw.get("items") or [])[:TOP_PER_PAGE]:
        if not isinstance(it, dict):
            continue
        owner = it.get("owner") or {}
        out.append({
            "full_name": str(it.get("full_name") or ""),
            "desc": str(it.get("description") or "")[:300],
            "stars": int(it.get("stargazers_count") or 0),
            "forks": int(it.get("forks_count") or 0),
            "lang": str(it.get("language") or ""),
            "topics": [str(t) for t in (it.get("topics") or [])][:6],
            "url": str(it.get("html_url") or ""),
            "avatar": str(owner.get("avatar_url") or ""),
            "created_at": str(it.get("created_at") or "")[:10],
        })
    return out


def _get_readme_url(url: str, headers: dict, attempts: int = README_TRY_ATTEMPTS) -> str | None:
    """GET 一个 README 候选 URL。

    404 → None（换下一个文件名/源）；网络错误重试 attempts 次（代理抖动是常态，
    raw 单次瞬断不该直接放弃）；其它 HTTPError（403/5xx）属源级故障，
    抛给调用方换源。
    """
    err: Exception | None = None
    for _ in range(max(1, attempts)):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:
                return resp.read().decode("utf-8", "replace").strip()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
        except Exception as e:       # noqa: BLE001 - 超时/连接重置，重试
            err = e
    raise err                        # 循环至少一轮，err 必有值


def fetch_readme(repo: str, token: str = "") -> str:
    """抓仓库 README（raw markdown）前 README_MAX_CHARS 字。

    三源链：raw 常见文件名 → 官方 API → jsdelivr CDN 保底（详见源顺序注释）。
    单项解读比整榜多花一两次网络请求（手动低频可接受）；
    任何失败抛给调用方降级——README 缺失不阻止解读。
    """
    ua = {"User-Agent": _headers(token)["User-Agent"]}
    # 源 1：raw 常见文件名（无配额，逐名猜，网络错误重试）
    for name in README_RAW_NAMES:
        try:
            text = _get_readme_url(README_RAW_URL.format(repo=repo, name=name), ua)
        except urllib.error.HTTPError:
            break                 # 源级故障（403/5xx）→ 换官方 API
        except Exception:         # noqa: BLE001 - 该源网络不通 → 换官方 API
            break
        if text:
            return text[:README_MAX_CHARS]
    # 源 2：官方 API（全路径发现；配额可用时最快）
    url = README_URL.format(repo=urllib.parse.quote(repo))
    h = _headers(token)
    h["Accept"] = "application/vnd.github.raw"
    api_err: Exception
    try:
        req = urllib.request.Request(url, headers=h)
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:
            text = resp.read().decode("utf-8", "replace").strip()
        if text:
            return text[:README_MAX_CHARS]
        api_err = RuntimeError("GitHub API 返回空 README")
    except Exception as e:        # noqa: BLE001 - 404 也先记下，404 无需再试 CDN
        if isinstance(e, urllib.error.HTTPError) and e.code == 404:
            raise                 # 仓库真没有 README，CDN 不可能有
        api_err = e
    # 源 3：jsdelivr 保底（raw 被墙且 API 限流时；经代理可能慢，单次不重试）
    for name in README_RAW_NAMES:
        try:
            text = _get_readme_url(README_CDN_URL.format(repo=repo, name=name),
                                   ua, attempts=1)
        except Exception:         # noqa: BLE001 - CDN 也不通 → 抛 API 的错（更有信息量）
            break
        if text:
            return text[:README_MAX_CHARS]
    raise api_err


def _llm_cfg(storage):
    """github 场景的扁平 LLM 配置；场景 temperature/max_tokens 覆盖全局。"""
    from .settings_contract import ai_scene_settings, llm_config
    cfg = llm_config(storage, "github")
    scene = ai_scene_settings(storage, "github")
    t = scene.get("temperature", -1)
    if t is not None and float(t) >= 0:
        cfg["temperature"] = float(t)
    mt = int(scene.get("max_tokens") or 0)
    if mt > 0:
        cfg["max_tokens"] = max(int(cfg.get("max_tokens") or 0), mt)
    return cfg, scene


def search_items(storage, q: str, limit: int = 5) -> list[dict]:
    """近期缓存里的项目子串匹配（全局搜索 / 命令面板 / 启动器共用）。

    不走 FTS——数据量小（每行 20 条、几十行），直接遍历即可；
    同一 repo 多天命中只留最近一天。
    """
    k = (q or "").strip().lower()
    if not k:
        return []
    seen: set = set()
    out: list = []
    try:
        rows = storage.gh_trending_recent(60)
    except Exception:   # noqa: BLE001 - 搜索是增强路径，失败返回空
        log.debug("热榜搜索读取失败", exc_info=True)
        return []
    for row in rows:
        payload = row.get("payload") or {}
        date, _, scope = str(row.get("key") or "").partition("|")
        for it in (payload.get("items") or []):
            if not isinstance(it, dict):
                continue
            name = str(it.get("full_name") or "")
            if not name or name.lower() in seen:
                continue
            hay = " ".join([name, str(it.get("desc") or ""),
                            str(it.get("lang") or ""),
                            " ".join(str(t) for t in (it.get("topics") or []))])
            if k not in hay.lower():
                continue
            seen.add(name.lower())
            out.append({
                "full_name": name,
                "desc": str(it.get("desc") or "")[:160],
                "stars": int(it.get("stars") or 0),
                "url": str(it.get("url") or ""),
                "date": date,
                "scope": scope,
                "ai": bool(it.get("ai")),
            })
            if len(out) >= max(1, int(limit)):
                return out
    return out


def summarize_item(storage, scope: str, repo: str,
                   date: str | None = None, regen: bool = False) -> dict:
    """对榜单里的单个项目生成解读，写回缓存 items[i].ai 并返回。

    返回 {ok, date, scope, items, llm, cached, ..., error?}；
    llm: ok / no_key / error（no_key 时给页面引导去设置）。
    repo 是 full_name（acme/demo），必须命中当天该榜缓存。
    regen=True 强制重新解读并覆盖旧结果（默认已解读的直接回读不重复花钱）。
    """
    scope = scope if scope in SCOPES else "new"
    date = date or _today_str()
    key = f"{date}|{scope}"
    row = storage.gh_trending_get(key)
    if row is None:
        # 缓存没了（换天/清库）：先补抓再解读
        row = get_day(storage, scope, date, refresh=True)
        if not row.get("ok"):
            row.setdefault("llm", "")
            return row
    items = row.get("items") or []
    target = next((x for x in items
                   if str(x.get("full_name")) == str(repo)), None)
    if target is None:
        return {"ok": False, "date": date, "scope": scope, "items": items,
                "summary": "", "llm": row.get("llm", ""),
                "cached": True, "fetched_at": row.get("fetched_at", 0),
                "error": f"榜单里没有 {repo}（可能已刷新换榜）"}
    if target.get("ai") and not regen:
        # 已解读过：直接回读，不重复花钱（要换新结果走 regen=True 重新解读）
        row.update({"ok": True, "date": date, "scope": scope,
                    "cached": True})
        row.pop("error", None)
        return row
    cfg, scene = _llm_cfg(storage)
    if not (cfg.get("api_key") and cfg.get("base_url")):
        return {"ok": True, "date": date, "scope": scope, "items": items,
                "summary": row.get("summary", ""), "llm": "no_key",
                "cached": True, "fetched_at": row.get("fetched_at", 0),
                "error": None}
    payload = {
        "repo": target.get("full_name"), "desc": target.get("desc"),
        "stars": target.get("stars"), "forks": target.get("forks"),
        "lang": target.get("lang"), "created": target.get("created_at"),
        "topics": target.get("topics"),
    }
    # README 全文：「是什么/怎么使用/部署方式」的主要依据；抓失败降级为纯榜单字段
    readme = ""
    try:
        readme = fetch_readme(str(target.get("full_name") or repo),
                              token=_gh_token(storage))
    except Exception as e:   # noqa: BLE001 - 网络/404 都不阻止解读
        # 真没有 README 是常态（debug）；限流/断网才值得 warning 排查
        missing = isinstance(e, urllib.error.HTTPError) and e.code == 404
        (log.debug if missing else log.warning)(
            "README 抓取失败（降级）%s：%s", repo, e)
    extra = str(scene.get("system_extra") or "").strip()
    system = _ITEM_SYSTEM + (f"\n\n【追加要求】\n{extra}" if extra else "")
    user = (f"榜单口径：{SCOPE_LABEL.get(scope, scope)}（统计日 {date}）\n"
            f"项目数据（JSON）：\n{json.dumps(payload, ensure_ascii=False)}")
    if readme:
        user += (f"\n\nREADME（解读「是什么/怎么使用/部署方式」的主要依据"
                 f"{'，仅超长时截断' if len(readme) >= README_MAX_CHARS else ''}）：\n{readme}")
    else:
        user += "\n\n（README 不可用，仅凭以上数据解读；信息不足时点到为止，别编造。）"
    from . import reports
    text, err = reports.llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        cfg, temperature=0.6, max_tokens=6000)   # 四节详解要留足输出额度
    if err:
        log.warning("GitHub 热榜单项解读失败（%s）：%s", repo, err)
        return {"ok": False, "date": date, "scope": scope, "items": items,
                "summary": row.get("summary", ""), "llm": "error",
                "cached": True, "fetched_at": row.get("fetched_at", 0),
                "error": f"AI 解读失败：{err}"}
    target["ai"] = (text or "").strip()
    row["llm"] = "ok"
    for k in ("ok", "cached", "date", "scope", "stale_error"):
        row.pop(k, None)          # get_day 补抓分支会带这些杂键，别存进 payload
    storage.gh_trending_set(key, row)
    row.update({"ok": True, "date": date, "scope": scope, "cached": True})
    row.pop("error", None)
    return row


def get_day(storage, scope: str, date: str | None = None,
            refresh: bool = False) -> dict:
    """取某天某榜：缓存命中直接回；否则抓取并落库（不做整榜总结）。

    返回 {ok, date, scope, items, llm, cached, fetched_at, error?}；
    单项解读在 items[i].ai（summarize_item 写入）。
    """
    scope = scope if scope in SCOPES else "new"
    date = date or _today_str()
    key = f"{date}|{scope}"
    if not refresh:
        hit = storage.gh_trending_get(key)
        if hit is not None:
            hit.update({"ok": True, "cached": True, "date": date, "scope": scope})
            hit.pop("error", None)
            return hit
    # 历史日期只读已有缓存：现在去抓过去日期拿到的是「当前星标」重算的窗口，
    # 不是当天的真实榜，宁缺毋滥（刷新入口也只对今天开放）
    if date != _today_str():
        return {"ok": False, "date": date, "scope": scope, "items": [],
                "summary": "", "llm": "", "cached": True, "fetched_at": 0,
                "error": "这一天没有缓存榜单（只保留成功抓取过的日期）"}
    try:
        items = fetch_items(scope, date, token=_gh_token(storage))
    except (urllib.error.URLError, OSError, ValueError, TimeoutError) as e:
        log.warning("GitHub 热榜抓取失败（%s/%s）：%s", scope, date, e)
        # 抓失败时退回当天已有缓存（若有），别让刷新把好数据刷没
        stale = storage.gh_trending_get(key)
        if stale is not None:
            stale.update({"ok": True, "cached": True, "date": date,
                          "scope": scope, "error": None})
            stale["stale_error"] = str(e)
            return stale
        return {"ok": False, "date": date, "scope": scope, "items": [],
                "summary": "", "llm": "", "cached": False, "fetched_at": 0,
                "error": f"GitHub 榜单获取失败（{e}），稍后重试"
                         "（网络受限时可在「设置 → GitHub 热榜 AI」填 Token、"
                         "设置环境变量 GITHUB_TOKEN 或检查代理）"}
    if not items:
        return {"ok": False, "date": date, "scope": scope, "items": [],
                "summary": "", "llm": "", "cached": False, "fetched_at": 0,
                "error": "GitHub 榜单返回为空，稍后重试"}
    payload = {"items": items, "summary": "",
               "llm": "", "fetched_at": int(time.time() * 1000), "error": None}
    storage.gh_trending_set(key, payload)
    return {"ok": True, "date": date, "scope": scope, "cached": False, **payload}


# ---------- GitHub 设备授权（设置页一键授权 → token 落 github 域） ----------
# client_id 用 GitHub CLI 的公开客户端（device flow 的 client_id 本就是公开信息，
# 授权页会显示 "GitHub CLI"）；scope 留空 = 只拿公开读权限，配额 5000~15000/时。
# 轮询端点必须用 /login/oauth/access_token（2026 文档口径）——老教程里的
# /login/device/token 现在直接回 422 HTML，2026-10 真踩过。
GH_OAUTH_CLIENT_ID = "Iv1.b507a08c87ecfe98"
GH_DEVICE_CODE_URL = "https://github.com/login/device/code"
GH_OAUTH_TOKEN_URL = "https://github.com/login/oauth/access_token"
_AUTH_SESSIONS: dict[str, dict] = {}   # device_code → {interval, expires_at, last_poll}
_AUTH_LOCK = threading.Lock()
_AUTH_MAX_SESSIONS = 20


def _gh_oauth_post(url: str, data: dict, timeout: int = 15):
    """GitHub OAuth 表单 POST；返回 (status, dict)，网络错 status=-1。"""
    req = urllib.request.Request(
        url, data=urllib.parse.urlencode(data).encode("utf-8"),
        headers={"User-Agent": _headers()["User-Agent"],
                 "Accept": "application/json",
                 "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(raw) if raw.strip() else {})
    except urllib.error.HTTPError as e:
        try:
            raw = e.read().decode("utf-8", "replace")
            return e.code, (json.loads(raw) if raw.strip() else {})
        except Exception:               # noqa: BLE001 - 422 HTML 之类非 JSON 错误页
            return e.code, {}
    except Exception as e:               # noqa: BLE001 - 超时/代理抖动
        return -1, {"error": type(e).__name__, "error_description": str(e)}


def _prune_auth_sessions(now: float | None = None) -> None:
    now = now or time.time()
    with _AUTH_LOCK:
        dead = [k for k, s in _AUTH_SESSIONS.items() if s.get("expires_at", 0) <= now]
        for k in dead:
            _AUTH_SESSIONS.pop(k, None)
        while len(_AUTH_SESSIONS) >= _AUTH_MAX_SESSIONS:
            _AUTH_SESSIONS.pop(next(iter(_AUTH_SESSIONS)))


def device_auth_start() -> dict:
    """申请一组设备授权码（15 分钟有效），会话只放内存。

    返回 {user_code, verification_uri, device_code, interval, expires_in}
    ——device_code 给前端轮询用，user_code 给人看。
    """
    _prune_auth_sessions()
    st, body = _gh_oauth_post(GH_DEVICE_CODE_URL,
                              {"client_id": GH_OAUTH_CLIENT_ID, "scope": ""})
    if st != 200 or not body.get("device_code"):
        raise RuntimeError(f"HTTP {st} {body.get('error') or body.get('error_description') or ''}".strip())
    device_code = str(body["device_code"])
    interval = max(5, int(body.get("interval") or 5))
    expires_in = min(int(body.get("expires_in") or 900), 900)
    with _AUTH_LOCK:
        _AUTH_SESSIONS[device_code] = {
            "interval": interval,
            "expires_at": time.time() + expires_in,
            "last_poll": 0.0,
        }
    return {
        "user_code": str(body.get("user_code") or ""),
        "verification_uri": str(body.get("verification_uri")
                                or "https://github.com/login/device"),
        "device_code": device_code,
        "interval": interval,
        "expires_in": expires_in,
    }


def _gh_validate_token(token: str) -> dict:
    """确认 token 可用并读配额；网络抖动不挡保存（device flow 成功已是凭证证明）。"""
    req = urllib.request.Request(
        "https://api.github.com/rate_limit",
        headers={"User-Agent": _headers()["User-Agent"],
                 "Accept": "application/vnd.github+json",
                 "Authorization": f"Bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            try:
                core = (json.loads(resp.read().decode("utf-8"))
                        .get("resources", {}).get("core", {}))
                return {"limit": str(core.get("limit") or "")}
            except Exception:           # noqa: BLE001
                return {"limit": resp.headers.get("X-RateLimit-Limit", "")}
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise RuntimeError(f"Token 校验失败（HTTP {e.code}）")
        return {"limit": ""}
    except Exception:                   # noqa: BLE001 - 端点偶发不通就算了
        return {"limit": ""}


def save_device_token(storage, token: str) -> None:
    """把授权拿到的 token 写进 github 域（掩码约定见 settings_contract）。"""
    cur = storage.get_setting("github", {}) or {}
    if not isinstance(cur, dict):
        cur = {}
    cur["token"] = str(token).strip()[:200]
    storage.set_setting("github", cur)


def device_auth_poll(storage, device_code: str) -> dict:
    """轮询一次授权状态；成功时校验并直接落库。

    返回 {status: pending|ok|error, code?, detail?, has_token?, rate_limit?}。
    服务端按会话 interval 节流——前端轮快了也直接回 pending，不打 GitHub。
    """
    code = str(device_code or "").strip()
    with _AUTH_LOCK:
        sess = _AUTH_SESSIONS.get(code)
    now = time.time()
    if not sess or sess.get("expires_at", 0) <= now:
        if code:
            with _AUTH_LOCK:
                _AUTH_SESSIONS.pop(code, None)
        return {"status": "error", "code": "expired",
                "detail": "授权码已过期，请重新申请"}
    if now - float(sess.get("last_poll") or 0) < float(sess.get("interval") or 5) - 0.5:
        return {"status": "pending"}
    with _AUTH_LOCK:
        sess["last_poll"] = now
    st, body = _gh_oauth_post(GH_OAUTH_TOKEN_URL, {
        "client_id": GH_OAUTH_CLIENT_ID,
        "device_code": code,
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
    })
    err = str(body.get("error") or "")
    if st == 200 and body.get("access_token"):
        token = str(body["access_token"]).strip()
        try:
            info = _gh_validate_token(token)
        except RuntimeError as e:
            with _AUTH_LOCK:
                _AUTH_SESSIONS.pop(code, None)
            return {"status": "error", "code": "invalid", "detail": str(e)}
        save_device_token(storage, token)
        with _AUTH_LOCK:
            _AUTH_SESSIONS.pop(code, None)
        return {"status": "ok", "has_token": True,
                "rate_limit": info.get("limit") or ""}
    if err == "slow_down":
        with _AUTH_LOCK:
            sess["interval"] = int(sess.get("interval") or 5) + 5
        return {"status": "pending"}
    if err in ("authorization_pending", "") and st in (200, 400, 429):
        # 空 err + 4xx：代理/网关偶发怪响应，当未授权继续等，过期自然收束
        return {"status": "pending"}
    with _AUTH_LOCK:
        _AUTH_SESSIONS.pop(code, None)
    detail = {"access_denied": "你在浏览器里取消了授权",
              "expired_token": "授权码已过期，请重新申请",
              "incorrect_device_code": "授权码无效，请重新申请",
              "device_flow_disabled": "GitHub 侧未启用设备流",
              "incorrect_client_credentials": "客户端参数无效"}.get(
                  err, f"{err or st} {body.get('error_description') or ''}".strip())
    return {"status": "error", "code": err or str(st), "detail": detail}
