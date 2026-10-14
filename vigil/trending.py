"""GitHub 热门项目：按天抓取 + 本地缓存 + 单项 LLM 解读。

两个口径（用户拍板都要）：
- new  近 7 天创建、按 star 排序 —— 「新贵榜」（今天的热门新项目）；
- top  全局按 star 排序 —— 「总榜」（变化慢，同样按天缓存）。

页面设计：**先出榜**（不做整榜总结），每个项目一个「AI 解读」按钮，
对单个项目生成总结+解释（summarize_item），结果写回缓存 payload 的
`items[i].ai`，同天同榜不重复花钱。

规矩（对齐日历的「不重复调公共 API」）：
- 数据源是 GitHub 官方 Search API（匿名 60 次/时；环境变量 GITHUB_TOKEN 可提额）；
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


def fetch_items(scope: str, today: str, fetcher=None) -> list[dict]:
    """调 Search API 并映射成页面项。fetcher 可注入（测试打桩）。"""
    q = urllib.parse.urlencode({
        "q": _query(scope, today),
        "sort": "stars", "order": "desc", "per_page": str(TOP_PER_PAGE),
    })
    if fetcher is not None:
        raw = fetcher(scope, today) or {}
    else:
        req = urllib.request.Request(f"{API_URL}?{q}", headers=_headers())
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


def fetch_readme(repo: str) -> str:
    """抓仓库 README（raw markdown）前 README_MAX_CHARS 字。

    单项解读比整榜多花一次 API 调用（匿名限额内、手动低频可接受）；
    任何失败抛给调用方降级——README 缺失不阻止解读。
    """
    url = README_URL.format(repo=urllib.parse.quote(repo))
    h = _headers()
    h["Accept"] = "application/vnd.github.raw"
    req = urllib.request.Request(url, headers=h)
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:
        text = resp.read().decode("utf-8", "replace")
    return text.strip()[:README_MAX_CHARS]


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
        readme = fetch_readme(str(target.get("full_name") or repo))
    except Exception as e:   # noqa: BLE001 - 网络/404 都不阻止解读
        log.debug("README 抓取失败（降级）%s：%s", repo, e)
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
        items = fetch_items(scope, date)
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
                         "（网络受限时可设置环境变量 GITHUB_TOKEN 或检查代理）"}
    if not items:
        return {"ok": False, "date": date, "scope": scope, "items": [],
                "summary": "", "llm": "", "cached": False, "fetched_at": 0,
                "error": "GitHub 榜单返回为空，稍后重试"}
    payload = {"items": items, "summary": "",
               "llm": "", "fetched_at": int(time.time() * 1000), "error": None}
    storage.gh_trending_set(key, payload)
    return {"ok": True, "date": date, "scope": scope, "cached": False, **payload}
