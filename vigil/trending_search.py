"""热榜 · AI 找项目：自然语言 → 多路 GitHub 检索（GraphQL 优先 / REST 降级）→ 融合去重 → AI 精排与推荐理由。

依赖方向：settings_contract（github 场景 LLM 配置）+ trending（GitHub 请求头 /
令牌 / Search API 常量 / 刷星标注）。不落库——搜索是即时动作，结果不缓存。

核心增强链路：
1. 意图拆解：LLM 按所选模式（综合/新锐/近期活跃/找替代品）生成 2~3 条互补检索式
   （精准关键词 / Topic 主题 / 同类替代），也支持前端直接传 overrides 跳过规划秒重搜；
2. 双引擎并发召回：已授权 GitHub Token 时优先走 GraphQL search(type: REPOSITORY)
   （单次请求顺带拿回 isArchived / pushedAt / latestRelease / license / watchers），
   无 Token 或 GraphQL 不可用时自动无缝降级回 REST Search API；
3. 自动兜底放宽：HTTP 422 逐级去限定词重试；多路合并命中过少时自动放宽门槛补召回；
4. 融合粗排 + AI 精排：多路命中加权 + 热度/活跃度粗排 + 防刷星标注，再由 LLM 对
   Top 候选按需求贴合度重排并生成一句中文推荐理由（失败平滑回落粗排）。

降级链：没配 AI Key → 原文直搜；AI 输出解析失败 → 同样降级直搜；精排失败 → 保留粗排。
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import datetime
import json
import logging
import math
import re
import urllib.error
import urllib.parse
import urllib.request

from .settings_contract import llm_config
from .trending import (
    API_URL,
    FETCH_TIMEOUT_S,
    _gh_token,
    _github_request,
    flag_suspicion,
)

log = logging.getLogger("vigil.trending")

REPO_URL = "https://api.github.com/repos/{repo}"
GRAPHQL_URL = "https://api.github.com/graphql"
GRAPHQL_TIMEOUT_S = 14

SEARCH_MODES = ("balanced", "rising", "active", "alternative")
_MODE_HINTS = {
    "balanced": (
        "模式：综合推荐。兼顾头部成熟项目与细分精准方案。"
        "第 1 路用核心英文功能词，第 2 路用社区常见 topic: 标签，第 3 路（可选）用同义表达或具体场景词。"
    ),
    "rising": (
        "模式：新锐潜力。重点发掘近 18 个月内创建的新项目，避开多年老库。"
        "min_stars 适当放宽（建议 20~100），created_after 设为近 18 个月的日期，sort 优先 stars。"
    ),
    "active": (
        "模式：近期活跃。优先仍在高频迭代维护的仓库。"
        "pushed_after 设为近 6 个月内的日期，sort 优先 updated（或热度与活跃兼顾用 stars）。"
    ),
    "alternative": (
        "模式：找替代品。用户在找某产品/工具的开源替代或同类项目。"
        "第 1 路用「竞品名 + alternative / open-source」或核心替代词，"
        "第 2 路用该产品所属品类的通用英文功能词，第 3 路用对应 topic: 标签。"
    ),
}

# 只输出 JSON（DeepSeek 要求 prompt 出现 JSON 字样）
_SEARCH_SYSTEM = (
    "你是 GitHub 检索规划专家：把用户的自然语言需求拆成 2~3 条互补的 GitHub 仓库检索式，"
    "提升召回率并避免单条检索词过多导致 0 命中。\n"
    "只输出 JSON：\n"
    '{"q": "主英文检索词", '
    '"queries": [{"q": "检索词1", "label": "4~8字中文路名"}, {"q": "检索词2", "label": "路名"}], '
    '"language": "编程语言或空串", "sort": "stars 或 updated", '
    '"min_stars": 整数, "pushed_after": "YYYY-MM-DD或空串", '
    '"created_after": "YYYY-MM-DD或空串", '
    '"note": "一句中文说明你理解的意图和检索策略"}\n'
    "规则：\n"
    "- queries 给 2~3 条互补检索式，每条 q 保持精炼（2~5 个英文核心词，避免堆砌导致 GitHub AND 0 命中），"
    "  禁止在 queries[i].q 里重复写 language:/stars:/pushed:/created:/archived: 限定词（这些放顶层字段）\n"
    "- 可在其中 1 路使用 1~2 个常见 topic:xxx（如 topic:self-hosted），另一路用普通英文关键词互补\n"
    "- 顶层 q 填第 1 路的核心英文词\n"
    "- 用户没提编程语言时 language 留空串；没提热度时综合模式 min_stars 给 50，新锐模式给 20\n"
    "- 用户要「最近/新/活跃」的项目 sort 用 updated 并可填 pushed_after，否则 stars\n"
    "- note 简洁说清你对需求的理解（不超过 90 字），供用户确认是否理解偏"
)

_RERANK_SYSTEM = (
    "你是开源项目选型顾问。下面给出一批 GitHub 候选仓库元数据，请紧扣用户的原始需求，"
    "按真实需求契合度、项目成熟度/活跃度综合排序，挑出最值得看的项目并各写一句简明中文推荐理由。\n"
    '只输出 JSON：{"picks": [{"repo": "owner/name", "reason": "18~48字中文推荐理由", '
    '"fit": "high 或 medium", "tag": "2~6字亮点标签如 高度契合/轻量部署/新锐活跃/生态成熟"}]}\n'
    "规则：\n"
    "- 只能从候选列表里选 repo，必须逐字照抄 owner/name，严禁编造列表之外的仓库\n"
    "- 把最贴合用户具体需求（而非仅靠总 Star 高但偏题的泛工具）排在前面\n"
    "- 已归档或长期未更新的项目除非高度不可替代，否则往后排\n"
    "- reason 必须基于候选提供的描述/语言/主题/Release 等事实，直指「为什么适合用户」，不要泛泛夸奖\n"
    "- picks 数量不超过要求上限，尽量覆盖所有相关候选"
)

_GRAPHQL_SEARCH_QUERY = """
query($q: String!, $first: Int!) {
  search(query: $q, type: REPOSITORY, first: $first) {
    repositoryCount
    nodes {
      ... on Repository {
        nameWithOwner
        description
        stargazerCount
        forkCount
        isPrivate
        isArchived
        isFork
        url
        createdAt
        updatedAt
        pushedAt
        primaryLanguage { name }
        owner { avatarUrl }
        licenseInfo { spdxId }
        watchers { totalCount }
        issues(states: OPEN) { totalCount }
        latestRelease { tagName publishedAt }
        repositoryTopics(first: 6) {
          nodes { topic { name } }
        }
      }
    }
  }
}
"""

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_AWESOME_NAME_RE = re.compile(r"(^|[-_/])awesome([-_]|$)", re.I)
_AWESOME_USER_RE = re.compile(r"awesome|合集|清单|汇总|列表|导航|resources?\s+list", re.I)
_QUALIFIER_STRIP_RE = re.compile(
    r"\b(?:language|stars|pushed|created|archived|fork|is):[^\s]+", re.I
)
_TOPIC_STRIP_RE = re.compile(r"\btopic:[^\s]+", re.I)


def _norm_mode(mode: str | None) -> str:
    m = str(mode or "").strip().lower()
    return m if m in SEARCH_MODES else "balanced"


def _norm_date(val) -> str:
    s = str(val or "").strip()[:10]
    if not _DATE_RE.match(s):
        return ""
    try:
        datetime.date.fromisoformat(s)
        return s
    except ValueError:
        return ""


def _clean_route_q(text: str) -> str:
    """清理单路关键词里多余的顶层限定词，防止与外层参数冲突或重复。"""
    cleaned = _QUALIFIER_STRIP_RE.sub(" ", str(text or ""))
    return re.sub(r"\s+", " ", cleaned).strip()[:200]


def _default_dates_for_mode(mode: str, today: datetime.date | None = None) -> tuple[str, str]:
    """返回模式建议的 (created_after, pushed_after) 兜底日期。"""
    now = today or datetime.date.today()
    if mode == "rising":
        return (now - datetime.timedelta(days=540)).isoformat(), ""
    if mode == "active":
        return "", (now - datetime.timedelta(days=180)).isoformat()
    return "", ""


def _plan_fallback(query: str, mode: str = "balanced") -> dict:
    """LLM 不可用时的保底计划：原文当关键词直搜（英文最有效，中文命中少但可用）。"""
    created_after, pushed_after = _default_dates_for_mode(mode)
    sort = "updated" if mode == "active" else "stars"
    return {
        "q": query,
        "queries": [{"q": query, "label": "原文直搜"}],
        "language": "",
        "sort": sort,
        "min_stars": 0,
        "pushed_after": pushed_after,
        "created_after": created_after,
        "mode": mode,
        "note": "AI 未参与，直接按原文关键词搜索",
    }


def _normalize_plan(raw_plan: dict, fallback_q: str, mode: str) -> dict:
    """将 LLM 输出或用户 overrides 规整为统一计划结构。"""
    routes: list[dict] = []
    seen_q: set[str] = set()
    raw_queries = raw_plan.get("queries")
    if isinstance(raw_queries, list):
        for idx, entry in enumerate(raw_queries[:3]):
            if isinstance(entry, str):
                rq, label = _clean_route_q(entry), f"检索 {idx + 1}"
            elif isinstance(entry, dict):
                rq = _clean_route_q(entry.get("q") or "")
                label = str(entry.get("label") or f"检索 {idx + 1}").strip()[:18]
            else:
                continue
            key = rq.lower()
            if rq and key not in seen_q:
                seen_q.add(key)
                routes.append({"q": rq, "label": label or f"检索 {idx + 1}"})

    top_q = _clean_route_q(raw_plan.get("q") or "")
    if top_q and top_q.lower() not in seen_q:
        routes.insert(0, {"q": top_q, "label": "主检索"})
        routes = routes[:3]
    if not routes:
        base_q = top_q or str(fallback_q or "").strip()[:200]
        if base_q:
            routes = [{"q": base_q, "label": "主检索"}]

    main_q = routes[0]["q"] if routes else str(fallback_q or "").strip()[:200]
    language = str(raw_plan.get("language") or "").strip()[:30]
    sort = "updated" if raw_plan.get("sort") == "updated" else "stars"
    try:
        min_stars = max(0, int(raw_plan.get("min_stars") or 0))
    except (TypeError, ValueError):
        min_stars = 20 if mode == "rising" else 50

    created_after = _norm_date(raw_plan.get("created_after"))
    pushed_after = _norm_date(raw_plan.get("pushed_after"))
    # 若用户选了新锐/近期活跃模式而模型没填日期，则自动补齐模式默认时间窗
    def_created, def_pushed = _default_dates_for_mode(mode)
    if mode == "rising" and not created_after:
        created_after = def_created
    if mode == "active" and not pushed_after:
        pushed_after = def_pushed

    note = str(raw_plan.get("note") or "").strip()[:140]
    return {
        "q": main_q,
        "queries": routes,
        "language": language,
        "sort": sort,
        "min_stars": min_stars,
        "pushed_after": pushed_after,
        "created_after": created_after,
        "mode": mode,
        "note": note,
    }


def _plan_from_overrides(overrides: dict, query: str, mode: str) -> dict:
    """前端用户手动调整条件重搜：跳过 LLM 意图规划直接生成计划。"""
    raw = dict(overrides or {})
    if not raw.get("q") and not raw.get("queries"):
        raw["q"] = query
    plan = _normalize_plan(raw, query, mode)
    # 用户显式清空日期时允许覆盖模式默认日期
    if "created_after" in raw:
        plan["created_after"] = _norm_date(raw.get("created_after"))
    if "pushed_after" in raw:
        plan["pushed_after"] = _norm_date(raw.get("pushed_after"))
    if not plan["note"]:
        plan["note"] = "按你调整后的检索条件直接搜索"
    return plan


def _plan_with_llm(storage: object, query: str, mode: str = "balanced") -> tuple[dict | None, str]:
    """自然语言 → 多路检索计划。返回 (计划, llm 状态)；计划为 None 表示走了降级。

    llm 状态：ok / no_key / error——前端据此决定要不要引导去设置页配 Key。
    """
    cfg = llm_config(storage, "github")
    if not (cfg.get("api_key") and cfg.get("base_url")):
        return None, "no_key"
    from . import reports   # 延迟导入：reports 体量大，且与热榜无反向依赖
    from .settings_contract import ai_scene_settings, scene_llm_params
    extra = ""
    try:
        extra = str(ai_scene_settings(storage, "github").get("system_extra") or "").strip()
    except Exception as e:   # noqa: BLE001 - 追加要求读不到只影响提示词，不阻止检索
        log.debug("读取 github 场景追加要求失败（忽略）：%s", e)

    today_str = datetime.date.today().isoformat()
    mode_hint = _MODE_HINTS.get(mode, _MODE_HINTS["balanced"])
    system = (
        f"{_SEARCH_SYSTEM}\n\n当前日期：{today_str}\n{mode_hint}"
        + (f"\n\n【追加要求】\n{extra}" if extra else "")
    )
    temperature, max_tokens = scene_llm_params(
        storage, "github", temp_fallback=0.3, tokens_fallback=650)
    text, err = reports.llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": query}],
        cfg, json_mode=True, temperature=temperature, max_tokens=max_tokens)
    if err:
        log.warning("AI 找项目：意图解析失败（降级直搜）：%s", err)
        return None, "error"
    try:
        raw_plan = json.loads(text)
        if not isinstance(raw_plan, dict):
            raise ValueError("规划结果不是对象")
        has_q = bool(str(raw_plan.get("q") or "").strip())
        has_routes = isinstance(raw_plan.get("queries"), list) and any(
            (isinstance(x, str) and x.strip())
            or (isinstance(x, dict) and str(x.get("q") or "").strip())
            for x in raw_plan["queries"]
        )
        if not (has_q or has_routes):
            raise ValueError("缺少有效 q")
    except (ValueError, TypeError) as e:
        log.warning("AI 找项目：计划 JSON 解析失败（降级直搜）：%s · %s",
                    e, str(text)[:200])
        return None, "error"

    plan = _normalize_plan(raw_plan, query, mode)
    return plan, "ok"


# ---------- GitHub 检索引擎：GraphQL 优先（需 Token）+ REST Search 兜底 ----------

def _gh_search(parts: list, sort: str, limit: int, token: str = "") -> dict:
    """调 GitHub REST Search API，返回原始 JSON。HTTP 错误抛出由上层翻译。"""
    sp = urllib.parse.urlencode({
        "q": " ".join(["is:public", *(p for p in parts if p)]),
        "sort": sort, "order": "desc", "per_page": str(limit),
    })
    req = _github_request(f"{API_URL}?{sp}", token)
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _gh_graphql_search(parts: list, sort: str, limit: int, token: str) -> dict:
    """调 GitHub GraphQL Search API（需 Token），一次返回富信息字段。

    返回结构规整为与 REST 兼容的 {"total_count": int, "items": [...], "_engine": "graphql"}。
    """
    q_parts = ["is:public", *(p for p in parts if p)]
    if sort == "updated":
        q_parts.append("sort:updated-desc")
    else:
        q_parts.append("sort:stars-desc")
    payload = json.dumps({
        "query": _GRAPHQL_SEARCH_QUERY,
        "variables": {"q": " ".join(q_parts), "first": max(1, min(int(limit), 50))},
    }).encode("utf-8")
    req = _github_request(GRAPHQL_URL, token)
    req.data = payload
    req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=GRAPHQL_TIMEOUT_S) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if body.get("errors"):
        msgs = "; ".join(str(e.get("message") or "") for e in body["errors"][:2])
        raise ValueError(f"GraphQL error: {msgs}")
    search = (body.get("data") or {}).get("search") or {}
    nodes = search.get("nodes") or []
    items = []
    for n in nodes:
        if not isinstance(n, dict) or not n.get("nameWithOwner") or n.get("isPrivate"):
            continue
        topics_nodes = ((n.get("repositoryTopics") or {}).get("nodes") or [])
        topics = [
            str((t.get("topic") or {}).get("name") or "")
            for t in topics_nodes if isinstance(t, dict)
        ]
        rel = n.get("latestRelease") or {}
        lic = n.get("licenseInfo") or {}
        lang_obj = n.get("primaryLanguage") or {}
        owner = n.get("owner") or {}
        items.append({
            "full_name": str(n.get("nameWithOwner") or ""),
            "description": str(n.get("description") or ""),
            "stargazers_count": int(n.get("stargazerCount") or 0),
            "forks_count": int(n.get("forkCount") or 0),
            "open_issues_count": int((n.get("issues") or {}).get("totalCount") or 0),
            "watchers_count": int((n.get("watchers") or {}).get("totalCount") or 0),
            "language": str(lang_obj.get("name") or ""),
            "topics": [t for t in topics if t][:6],
            "html_url": str(n.get("url") or ""),
            "owner": {"avatar_url": str(owner.get("avatarUrl") or "")},
            "created_at": str(n.get("createdAt") or ""),
            "updated_at": str(n.get("updatedAt") or ""),
            "pushed_at": str(n.get("pushedAt") or ""),
            "archived": bool(n.get("isArchived")),
            "fork": bool(n.get("isFork")),
            "license": {"spdx_id": str(lic.get("spdxId") or "")} if lic.get("spdxId") else None,
            "latest_release": str(rel.get("tagName") or ""),
            "latest_release_at": str(rel.get("publishedAt") or "")[:10],
        })
    return {
        "total_count": int(search.get("repositoryCount") or len(items)),
        "items": items,
        "_engine": "graphql",
    }


def _run_search_call(parts: list, sort: str, limit: int, token: str = "") -> tuple[dict, str]:
    """有 Token 时优先 GraphQL，失败自动回落 REST；无 Token 直接走 REST。"""
    if token:
        try:
            raw = _gh_graphql_search(parts, sort, limit, token)
            return raw, "graphql"
        except urllib.error.HTTPError as e:
            # 401/403 直接向上抛出，避免用失效 Token 重复撞墙；其余回落 REST
            if e.code in (401, 403):
                raise
            log.warning("GraphQL 检索返回 HTTP %s，回落 REST Search", e.code)
        except Exception as e:   # noqa: BLE001 - GraphQL 网络/结构异常时无缝回落 REST
            log.warning("GraphQL 检索异常（回落 REST Search）：%s", e)
    return _gh_search(parts, sort, limit, token=token), "rest"


def _map_items(raw: dict, limit: int) -> list[dict]:
    """Search 结果映射成与榜单一致的条目形状（前端卡片直接复用），保留富信息字段。"""
    out = []
    for it in (raw.get("items") or [])[:limit]:
        if not isinstance(it, dict) or it.get("private"):
            continue
        owner = it.get("owner") or {}
        lic = it.get("license") or {}
        spdx = str(lic.get("spdx_id") or "") if isinstance(lic, dict) else str(lic or "")
        if spdx.upper() in ("NOASSERTION", "OTHER"):
            spdx = ""
        row = {
            "full_name": str(it.get("full_name") or ""),
            "desc": str(it.get("description") or "")[:300],
            "stars": int(it.get("stargazers_count") or 0),
            "forks": int(it.get("forks_count") or 0),
            "open_issues": int(it.get("open_issues_count") or 0),
            "lang": str(it.get("language") or ""),
            "topics": [str(t) for t in (it.get("topics") or [])][:6],
            "url": str(it.get("html_url") or ""),
            "avatar": str(owner.get("avatar_url") or ""),
            "created_at": str(it.get("created_at") or "")[:10],
            "updated_at": str(it.get("updated_at") or "")[:10],
            "pushed_at": str(it.get("pushed_at") or it.get("updated_at") or "")[:10],
            "archived": bool(it.get("archived")),
        }
        if spdx:
            row["license"] = spdx
        if it.get("watchers_count"):
            row["watchers"] = int(it["watchers_count"])
        if it.get("latest_release"):
            row["latest_release"] = str(it["latest_release"])[:40]
        if it.get("latest_release_at"):
            row["latest_release_at"] = str(it["latest_release_at"])[:10]
        out.append(row)
    return out


def _build_parts(route_q: str, plan: dict, *,
                 exclude_archived: bool = True,
                 include_qualifiers: bool = True,
                 include_min_stars: bool = True,
                 include_dates: bool = True,
                 include_language: bool = True) -> list[str]:
    """按开关把单路关键词和顶层筛选拼成 GitHub Search 限定片段。"""
    parts: list[str] = []
    if route_q:
        parts.append(route_q)
    if not include_qualifiers:
        return parts
    if include_language and plan.get("language"):
        parts.append(f"language:{plan['language']}")
    if include_min_stars and int(plan.get("min_stars") or 0) > 0:
        parts.append(f"stars:>{int(plan['min_stars'])}")
    if include_dates and plan.get("pushed_after"):
        parts.append(f"pushed:>={plan['pushed_after']}")
    if include_dates and plan.get("created_after"):
        parts.append(f"created:>={plan['created_after']}")
    if exclude_archived:
        parts.append("archived:false")
    return parts


def _is_awesome_repo(item: dict) -> bool:
    name = str(item.get("full_name") or "").split("/")[-1]
    if _AWESOME_NAME_RE.search(name):
        return True
    desc = str(item.get("desc") or "").lower()
    if desc.startswith("a curated list of") or desc.startswith("curated list of"):
        return True
    return False


def _merge_score(item: dict, *, sort: str = "stars", today: datetime.date | None = None) -> float:
    """多路召回粗排分：多路交叉命中 > 热度 > 近期活跃度 + Release 加分。"""
    now = today or datetime.date.today()
    hits = int(item.get("_hit_count") or 1)
    stars = max(0, int(item.get("stars") or 0))
    star_score = math.log10(stars + 10) * 1.4
    recency = 0.0
    pushed = str(item.get("pushed_at") or item.get("updated_at") or "")[:10]
    if _DATE_RE.match(pushed):
        try:
            days = max(0, (now - datetime.date.fromisoformat(pushed)).days)
            if days <= 30:
                recency = 2.0
            elif days <= 90:
                recency = 1.4
            elif days <= 180:
                recency = 0.8
            elif days <= 365:
                recency = 0.2
            elif days <= 730:
                recency = -1.2
            else:
                recency = -2.2
        except ValueError:
            pass
    if sort == "updated":
        recency *= 1.8
    rel_bonus = 0.45 if item.get("latest_release") else 0.0
    arch_penalty = -3.0 if item.get("archived") else 0.0
    return (hits - 1) * 2.6 + star_score + recency + rel_bonus + arch_penalty


def _rerank_with_llm(storage: object, query: str, mode: str,
                     candidates: list[dict], limit: int) -> tuple[list[dict], bool]:
    """对多路融合后的候选做 AI 语义精排，并生成一句中文推荐理由。失败平滑回落粗排。"""
    if len(candidates) < 2:
        return candidates[:limit], False
    cfg = llm_config(storage, "github")
    if not (cfg.get("api_key") and cfg.get("base_url")):
        return candidates[:limit], False

    pool = candidates[:35]
    brief = []
    for it in pool:
        row = {
            "repo": it["full_name"],
            "desc": it.get("desc", "")[:180],
            "stars": it.get("stars", 0),
            "lang": it.get("lang", ""),
            "topics": (it.get("topics") or [])[:5],
            "pushed": it.get("pushed_at") or it.get("updated_at") or "",
        }
        if it.get("latest_release"):
            row["release"] = it["latest_release"]
        if it.get("license"):
            row["license"] = it["license"]
        if it.get("archived"):
            row["archived"] = True
        if int(it.get("_hit_count") or 1) > 1:
            row["multi_hits"] = int(it["_hit_count"])
        brief.append(row)

    from . import reports
    from .settings_contract import scene_llm_params
    temperature, max_tokens = scene_llm_params(
        storage, "github", temp_fallback=0.2, tokens_fallback=1800)
    max_tokens = max(int(max_tokens or 1800), 1200)
    user_msg = (
        f"用户原始需求：{query}\n"
        f"搜索模式：{mode}\n"
        f"最多返回：{min(limit, len(pool))} 条\n"
        f"候选仓库列表（JSON）：\n{json.dumps(brief, ensure_ascii=False)}"
    )
    text, err = reports.llm_call(
        [{"role": "system", "content": _RERANK_SYSTEM},
         {"role": "user", "content": user_msg}],
        cfg, json_mode=True, temperature=temperature, max_tokens=max_tokens)
    if err:
        log.warning("AI 找项目：语义精排失败（保留融合排序）：%s", err)
        return candidates[:limit], False
    try:
        data = json.loads(text)
        picks = data.get("picks") if isinstance(data, dict) else None
        if not isinstance(picks, list) or not picks:
            raise ValueError("缺少 picks 列表")
    except (ValueError, TypeError) as e:
        log.warning("AI 找项目：精排 JSON 解析失败（保留融合排序）：%s · %s",
                    e, str(text)[:200])
        return candidates[:limit], False

    by_key = {it["full_name"].lower(): it for it in candidates}
    ordered: list[dict] = []
    used: set[str] = set()
    for p in picks:
        if not isinstance(p, dict):
            continue
        repo_key = str(p.get("repo") or "").strip().lower()
        if not repo_key or repo_key in used or repo_key not in by_key:
            continue
        used.add(repo_key)
        item = dict(by_key[repo_key])
        reason = str(p.get("reason") or "").strip()[:120]
        if reason:
            item["ai_reason"] = reason
        fit = str(p.get("fit") or "").strip().lower()
        if fit in ("high", "medium"):
            item["ai_fit"] = fit
        tag = str(p.get("tag") or "").strip()[:16]
        if tag:
            item["ai_tag"] = tag
        ordered.append(item)
        if len(ordered) >= limit:
            break

    if not ordered:
        return candidates[:limit], False

    # 精排结果不足 limit 时，用剩余高质量候选补齐，避免丢失有效项目
    if len(ordered) < limit:
        for it in candidates:
            k = it["full_name"].lower()
            if k not in used:
                used.add(k)
                ordered.append(dict(it))
                if len(ordered) >= limit:
                    break
    return ordered, True


def _translate_http_error(code: int, has_token: bool) -> str:
    if code == 401:
        return "GitHub Token 无效或已过期，请在右上角「授权」中重新授权"
    if code == 403:
        return ("GitHub 搜索接口触发频率限制，请稍后重试"
                if has_token
                else "GitHub 匿名搜索已达限额，请在右上角「授权」绑定 GitHub 账号提额")
    return f"GitHub 搜索失败（HTTP {code}）"


def _apply_filters(items: list[dict], *,
                   exclude_archived: bool,
                   exclude_awesome: bool,
                   starred_set: set[str]) -> list[dict]:
    out = []
    for it in items:
        if exclude_archived and it.get("archived"):
            continue
        if exclude_awesome and _is_awesome_repo(it):
            continue
        if starred_set and it["full_name"].lower() in starred_set:
            continue
        out.append(it)
    return out


def _annotate_extra_suspicion(items: list[dict]) -> None:
    """结合热榜通用刷星检测，并在 GraphQL 给出 watchers 时补充极端低关注比标注。"""
    flag_suspicion(items)
    today = datetime.date.today()
    for it in items:
        stars = int(it.get("stars") or 0)
        watchers = int(it.get("watchers") or 0)
        created = str(it.get("created_at") or "")[:10]
        if stars >= 15000 and watchers > 0 and watchers < stars * 0.002 and _DATE_RE.match(created):
            try:
                age = (today - datetime.date.fromisoformat(created)).days
            except ValueError:
                age = 999
            if age <= 90:
                extra = f"建库 {age} 天 {stars}★ 但关注者仅 {watchers} 人"
                it["suspect"] = f"{it['suspect']}；{extra}" if it.get("suspect") else extra


def ai_search(storage: object, query: str, limit: int = 20, *,
              mode: str = "balanced",
              rerank: bool = True,
              exclude_archived: bool = True,
              exclude_awesome: bool = True,
              exclude_starred: bool = False,
              max_stale_months: int = 0,
              overrides: dict | None = None) -> dict:
    """自然语言找 GitHub 项目。永远返回 ok 字段（错误放 error，由页面内展示），
    与榜单接口「永远 200」的口径一致。

    流程：
    1. 意图规划（overrides 直通 / LLM 多路规划 / 降级原文直搜）
    2. 并发执行多路检索（有 Token 优先 GraphQL 富信息，无 Token 走 REST）
    3. 422 逐级去限定词重试；多路合并命中过少时自动放宽条件补召回
    4. 去重过滤 + 融合粗排 + 刷星标注
    5. 可选 AI 语义精排与一句推荐理由
    """
    q = str(query or "").strip()
    if not q and not (isinstance(overrides, dict) and (overrides.get("q") or overrides.get("queries"))):
        return {
            "ok": False,
            "error": "先描述一下你想找什么，比如「找一个自托管的网盘」",
            "items": [], "llm": "idle", "plan": None,
            "reranked": False, "engine": "rest", "relaxed": False,
        }
    limit = max(5, min(int(limit or 20), 50))
    mode = _norm_mode(mode)
    # 用户主动搜 awesome/合集 时不误杀 awesome 仓库
    eff_exclude_awesome = bool(exclude_awesome) and not bool(_AWESOME_USER_RE.search(q))
    eff_exclude_archived = bool(exclude_archived)

    if isinstance(overrides, dict) and overrides:
        plan = _plan_from_overrides(overrides, q, mode)
        llm_state = "override"
    else:
        plan, llm_state = _plan_with_llm(storage, q, mode=mode)
        if plan is None:
            plan = _plan_fallback(q, mode=mode)

    stale_months = max(0, min(60, int(max_stale_months or 0)))
    stale_cutoff = ""
    if stale_months > 0:
        stale_cutoff = (datetime.date.today() - datetime.timedelta(days=stale_months * 30)).isoformat()
        explicit_pushed = isinstance(overrides, dict) and bool(overrides.get("pushed_after"))
        if not explicit_pushed and (not plan.get("pushed_after") or plan["pushed_after"] < stale_cutoff):
            plan["pushed_after"] = stale_cutoff

    routes = plan.get("queries") or [{"q": plan["q"], "label": "主检索"}]
    token = _gh_token(storage)
    per_route = max(12, min(limit, 25)) if len(routes) > 1 else limit

    # 仅在有实际筛选条件（AI 规划/模式日期/用户微调）时默认加 archived:false；
    # 保持纯无 Key 降级且默认模式时，REST 请求保持干净关键词（兼容单测与最简查询）。
    add_archived_qualifier = eff_exclude_archived and (
        llm_state != "no_key" or mode != "balanced" or bool(token)
    )

    def _exec_one(route: dict) -> dict:
        rq = route["q"]
        parts = _build_parts(rq, plan, exclude_archived=add_archived_qualifier)
        raw, eng = _run_search_call(parts, plan["sort"], per_route, token=token)
        return {
            "route": route,
            "parts": parts,
            "raw": raw,
            "engine": eng,
        }

    route_results: list[dict] = []
    http_errors: list[urllib.error.HTTPError] = []
    net_errors: list[Exception] = []

    if len(routes) == 1:
        try:
            route_results.append(_exec_one(routes[0]))
        except urllib.error.HTTPError as e:
            http_errors.append(e)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            net_errors.append(e)
    else:
        with ThreadPoolExecutor(max_workers=min(3, len(routes))) as pool:
            futs = [pool.submit(_exec_one, r) for r in routes]
            for fut in as_completed(futs):
                try:
                    route_results.append(fut.result())
                except urllib.error.HTTPError as e:
                    http_errors.append(e)
                except (urllib.error.URLError, TimeoutError, OSError) as e:
                    net_errors.append(e)

    engines_used: set[str] = {r["engine"] for r in route_results}
    relaxed = False

    # 全部失败时的 422 逐级回退与错误翻译
    if not route_results:
        if http_errors:
            non_422 = [e for e in http_errors if e.code != 422]
            if non_422:
                return {
                    "ok": False,
                    "error": _translate_http_error(non_422[0].code, bool(token)),
                    "items": [], "plan": plan, "llm": llm_state,
                    "reranked": False, "engine": "graphql" if token else "rest",
                    "relaxed": False,
                }
            # 422：AI 拼的限定词非法（多半是 language 值不存在）。逐级回退重试
            recovered = None
            for fb_parts in ([plan["q"]], [q] if q and q != plan["q"] else []):
                if not fb_parts or not fb_parts[0]:
                    continue
                try:
                    raw, eng = _run_search_call(fb_parts, "stars", limit, token=token)
                    recovered = {
                        "route": {"q": fb_parts[0], "label": "回退检索"},
                        "parts": fb_parts, "raw": raw, "engine": eng,
                    }
                    engines_used.add(eng)
                    plan["note"] = (
                        f"{plan['note']}（{plan.get('language') or '限定词'}"
                        "未被 GitHub 接受，已回退为普通关键词搜索）"
                    ).strip("（）")
                    relaxed = True
                    break
                except urllib.error.HTTPError:
                    continue
                except (urllib.error.URLError, TimeoutError, OSError) as e:
                    net_errors.append(e)
                    break
            if recovered is not None:
                route_results.append(recovered)
            else:
                return {
                    "ok": False,
                    "error": "GitHub 认为搜索条件不合法，回退后仍未命中",
                    "items": [], "plan": plan, "llm": llm_state,
                    "reranked": False, "engine": "graphql" if token else "rest",
                    "relaxed": False,
                }
        elif net_errors:
            return {
                "ok": False,
                "error": f"GitHub 搜索不可达：{net_errors[0]}",
                "items": [], "plan": plan, "llm": llm_state,
                "reranked": False, "engine": "graphql" if token else "rest",
                "relaxed": False,
            }

    # 合并多路候选 + 去重统计
    merged_map: dict[str, dict] = {}
    total_count = 0
    route_meta: list[dict] = []

    def _ingest(res_obj: dict) -> None:
        nonlocal total_count
        raw = res_obj["raw"]
        total_count = max(total_count, int(raw.get("total_count") or 0))
        mapped = _map_items(raw, max(per_route, limit))
        label = res_obj["route"].get("label") or "检索"
        route_meta.append({
            "q": res_obj["route"]["q"],
            "label": label,
            "effective_q": " ".join(res_obj["parts"]),
            "count": len(mapped),
        })
        for it in mapped:
            key = it["full_name"].lower()
            if not key:
                continue
            existing = merged_map.get(key)
            if existing is None:
                it["_hit_count"] = 1
                it["_hit_labels"] = [label]
                merged_map[key] = it
            else:
                existing["_hit_count"] = int(existing.get("_hit_count") or 1) + 1
                if label not in existing.get("_hit_labels", []):
                    existing.setdefault("_hit_labels", []).append(label)
                # 若后到的条目字段更全（如 GraphQL 补充），合并缺失项
                for k in ("license", "latest_release", "latest_release_at", "watchers", "pushed_at"):
                    if not existing.get(k) and it.get(k):
                        existing[k] = it[k]

    for rr in route_results:
        _ingest(rr)

    # 读取已 Star 集合（用于可选排除）
    starred_set: set[str] = set()
    if exclude_starred and hasattr(storage, "gh_starred_set"):
        try:
            starred_set = {str(r).lower() for r in (storage.gh_starred_set() or ())}
        except Exception as e:   # noqa: BLE001 - 辅助过滤读取失败不阻塞搜索
            log.debug("读取已 Star 集合失败（忽略）：%s", e)

    filtered = _apply_filters(
        list(merged_map.values()),
        exclude_archived=eff_exclude_archived,
        exclude_awesome=eff_exclude_awesome,
        starred_set=starred_set,
    )

    # 自动放宽：结果为 0 或多路召回合并仍极少（< 4）且存在严格筛选条件时，自动放宽补召回
    has_strict_constraints = bool(
        int(plan.get("min_stars") or 0) > 0
        or plan.get("pushed_after")
        or plan.get("created_after")
        or any("topic:" in r["q"].lower() for r in routes)
    )
    need_relax = (len(filtered) == 0) or (len(routes) > 1 and len(filtered) < 4)
    if need_relax and has_strict_constraints and not relaxed:
        base_kw = _TOPIC_STRIP_RE.sub(" ", plan["q"]).strip()
        base_kw = re.sub(r"\s+", " ", base_kw)
        # 优先放宽星标/时间/topic，再不行缩短前 3 词并去语言限制
        relax_candidates: list[list[str]] = []
        if base_kw:
            relax_candidates.append(_build_parts(
                base_kw, plan,
                exclude_archived=add_archived_qualifier,
                include_min_stars=False, include_dates=False, include_language=True,
            ))
            short_kw = " ".join(base_kw.split()[:3])
            if short_kw and (short_kw != base_kw or plan.get("language")):
                relax_candidates.append([short_kw])
        elif q:
            relax_candidates.append([q])

        for rc_parts in relax_candidates:
            try:
                raw, eng = _run_search_call(rc_parts, "stars", limit, token=token)
                engines_used.add(eng)
                _ingest({
                    "route": {"q": rc_parts[0], "label": "放宽补召回"},
                    "parts": rc_parts, "raw": raw, "engine": eng,
                })
                filtered = _apply_filters(
                    list(merged_map.values()),
                    exclude_archived=eff_exclude_archived,
                    exclude_awesome=eff_exclude_awesome,
                    starred_set=starred_set,
                )
                relaxed = True
                if len(filtered) >= 5:
                    break
            except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as e:
                log.debug("自动放宽补召回失败（忽略）：%s", e)
                continue
        if relaxed and "放宽" not in plan["note"]:
            plan["note"] = (
                f"{plan['note']}（原条件命中偏少，已自动放宽门槛补充结果）"
            ).strip("（）")

    # 融合粗排（多路或有富信息时启用智能分；单路无 Key 保持 GitHub 原始排序）
    stale_hidden = 0
    if stale_cutoff:
        fresh_items = []
        for it in filtered:
            pushed = str(it.get("pushed_at") or it.get("updated_at") or "")[:10]
            if _DATE_RE.match(pushed) and pushed < stale_cutoff:
                stale_hidden += 1
                continue
            fresh_items.append(it)
        if fresh_items:
            filtered = fresh_items
    if len(routes) > 1 or relaxed or "graphql" in engines_used:
        filtered.sort(key=lambda it: _merge_score(it, sort=plan["sort"]), reverse=True)

    _annotate_extra_suspicion(filtered)

    # AI 语义精排 + 一句话推荐理由
    reranked = False
    should_rerank = bool(rerank) and llm_state in ("ok", "override") and len(filtered) >= 2
    if should_rerank:
        final_items, reranked = _rerank_with_llm(
            storage, q or plan["q"], mode, filtered, limit)
    else:
        final_items = [dict(it) for it in filtered[:limit]]

    # 清理内部打分键，保留对前端有用的命中路数与路名
    for it in final_items:
        hits = int(it.pop("_hit_count", 1) or 1)
        labels = it.pop("_hit_labels", None) or []
        if len(route_meta) > 1:
            it["hit_count"] = hits
            it["hit_labels"] = labels

    plan["queries"] = route_meta or plan.get("queries") or []
    engine_label = "graphql" if "graphql" in engines_used else "rest"
    return {
        "ok": True,
        "items": final_items,
        "total": total_count or len(final_items),
        "candidate_count": len(merged_map),
        "plan": plan,
        "llm": llm_state,
        "reranked": reranked,
        "engine": engine_label,
        "relaxed": relaxed,
        "stale_hidden_count": stale_hidden,
        "error": None,
    }


search_repos = ai_search


# ---------- 搜索结果的 AI 解读 ----------

def summarize_search_item(storage: object, repo: str, regen: bool = False) -> dict:
    """搜索/收藏结果的 AI 解读：单仓库元数据 + README → LLM（与榜单解读同一提示词）。

    结果缓存到 gh_trending 表（key = 'search:<repo>'），重复查看不重复花钱；
    regen=True 强制重新生成。已收藏的项目生成后会把解读同步回收藏行——
    收藏视图直接看，不触发第二次生成。
    """
    from .trending import _ITEM_SYSTEM, fetch_readme   # 提示词唯一真源在 trending

    repo = str(repo or "").strip()
    if not repo or "/" not in repo:
        return {"ok": False, "repo": repo, "item": None, "llm": "",
                "cached": False, "error": "缺少 repo（owner/name）"}
    key = f"search:{repo}"
    cached = storage.gh_trending_get(key)
    item = ((cached or {}).get("items") or [None])[0] if cached else None
    if item and isinstance(item, dict) and item.get("ai") and not regen:
        return {"ok": True, "repo": repo, "item": item,
                "llm": cached.get("llm", "ok"), "cached": True, "error": None}

    cfg = llm_config(storage, "github")
    if not (cfg.get("api_key") and cfg.get("base_url")):
        return {"ok": False, "repo": repo, "item": item, "llm": "no_key",
                "cached": bool(item), "error":
                    "还没配置 AI：到「设置 → 报告与 AI → GitHub 热榜 AI」添加模型连接"}

    token = _gh_token(storage)
    try:
        req = _github_request(REPO_URL.format(repo=repo), token)
        with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        msg = ("仓库不存在或已转私有" if e.code == 404
               else f"GitHub 仓库信息获取失败（HTTP {e.code}）")
        if e.code == 403:
            msg = "GitHub 限流（可在设置里配 GitHub Token 提额）"
        return {"ok": False, "repo": repo, "item": item, "llm": "",
                "cached": bool(item), "error": msg}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {"ok": False, "repo": repo, "item": item, "llm": "",
                "cached": bool(item), "error": f"GitHub 不可达：{e}"}

    if meta.get("private"):
        return {"ok": False, "repo": repo, "item": item, "llm": "",
                "cached": bool(item), "error": "热榜 AI 解读仅支持公开仓库"}

    owner = meta.get("owner") or {}
    item = {
        "full_name": str(meta.get("full_name") or repo),
        "desc": str(meta.get("description") or "")[:300],
        "stars": int(meta.get("stargazers_count") or 0),
        "forks": int(meta.get("forks_count") or 0),
        "lang": str(meta.get("language") or ""),
        "topics": [str(t) for t in (meta.get("topics") or [])][:6],
        "url": str(meta.get("html_url") or ""),
        "avatar": str(owner.get("avatar_url") or ""),
        "created_at": str(meta.get("created_at") or "")[:10],
        "updated_at": str(meta.get("updated_at") or "")[:10],
    }

    # README：404 是常态（debug），限流/断网才 warning
    readme = ""
    try:
        readme = fetch_readme(repo, token=token)
    except Exception as e:   # noqa: BLE001 - 网络/404 都不阻止解读
        missing = isinstance(e, urllib.error.HTTPError) and e.code == 404
        (log.debug if missing else log.warning)(
            "README 抓取失败（降级）%s：%s", repo, e)

    from . import reports
    from .settings_contract import scene_llm_params
    # 解读参数走场景设置（温度 -1 = 内置 0.6；输出上限用户设 120000 就用 120000）
    temperature, max_tokens = scene_llm_params(
        storage, "github", temp_fallback=0.6, tokens_fallback=6000)
    text, err = reports.llm_call(
        [{"role": "system", "content": _ITEM_SYSTEM},
         {"role": "user", "content":
          f"项目数据（JSON）：\n{json.dumps(item, ensure_ascii=False)}"
          + (f"\n\nREADME（「是什么/怎么使用/部署方式」的主要依据）：\n{readme}"
             if readme else "\n\n（README 不可用，仅凭以上数据解读；信息不足时点到为止，别编造。）")}],
        cfg, temperature=temperature, max_tokens=max_tokens)
    if err:
        log.warning("搜索项目解读失败（%s）：%s", repo, err)
        return {"ok": False, "repo": repo, "item": item, "llm": "error",
                "cached": bool(item), "error": f"AI 解读失败：{err}"}
    item["ai"] = (text or "").strip()
    storage.gh_trending_set(key, {"items": [item], "summary": "",
                                  "llm": "ok", "fetched_at": 0})
    # 已收藏则同步解读进收藏行：收藏视图直接看
    fav = storage.gh_fav_get(repo)
    if fav:
        fav["ai"] = item["ai"]
        storage.gh_fav_add(fav)
    return {"ok": True, "repo": repo, "item": item, "llm": "ok",
            "cached": False, "error": None}
