"""GitHub 热门项目：多口径按天抓取 + 本地缓存 + 日环比 + 单项 LLM 解读。

榜单口径的唯一真源是 `_SCOPE_SPECS`（注册表）——加一个榜就是加一条表项，
校验、查询串、前端页签、副标题全从这里派生，**别在调用点再写一份**
（前端曾自己手写 SCOPES 清单，加口径要改两处、还会漂移）。
- new     新贵榜：近 7 天创建、按 star 排序；
- rising  飙升榜：近 30 天创建、按「昨日→今日星标增量」排序（要有前一天缓存）；
- top     总榜：全局按 star 排序（变化慢，同样按天缓存）；
- ai      AI 主题榜：近 30 天创建的 topic:llm 项目。
再叠一层语言维度（LANGS，空串=全部）：缓存 key 是 `日期|scope`，**选了语言才是
`日期|scope|语言`**——留空沿用老 key，历史缓存与既有测试都不受影响。

页面设计：**先出榜**（不做整榜总结），每个项目一个「AI 解读」按钮，
对单个项目生成总结+解释（summarize_item），结果写回缓存 payload 的
`items[i].ai`，同天同榜不重复花钱。

两件事必须知道（都是实测出来的）：
- **环比要连续的历史**：`attach_deltas` 拿前一天同口径缓存对同一 repo 的星标做差。
  历史靠调度器每天自动抓（设置 → GitHub 热榜 AI 的 auto_fetch），
  只靠用户打开页面则不打开就没有那天的数据，日线会断；
- **Search API 按 stars 排序会把刷星农场顶到榜首**（2026-10 实测：新贵榜第一
  创建 15 天 6.1 万★、同账号还有两个万星孪生仓库，watchers 只占 0.4%）。
  `flag_suspicion` 用四条确定性信号做**标注**（灰标 + 理由），一律不删项——
  本地工具里把判定做成静默过滤，用户既不知道少了什么也无从纠正。

规矩（对齐日历的「不重复调公共 API」）：
- 数据源是 GitHub 官方 Search API（匿名 60 次/时；设置里的 GitHub Token
  或环境变量 GITHUB_TOKEN 可提到 5000 次/时）；
- **成功即按天缓存**（gh_trending），当天再看只读本地；
- refresh=1 强制重抓（用户明确点「刷新」才算）；
- LLM 走 settings 的 github 场景（llm_config(storage, 'github')），
  没配 Key 时按钮点了给引导提示——LLM 挂了不影响看榜。
"""
from __future__ import annotations

import datetime
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .github_repos import REQUEST_TIMEOUT_S

log = logging.getLogger("vigil.trending")

API_URL = "https://api.github.com/search/repositories"
FETCH_TIMEOUT_S = 10
TOP_PER_PAGE = 20
# 官方 Trending 页：GitHub 不提供 /trending 的 REST API（社区里官方明确回过），只能抓
# HTML；好处是**不吃 API 配额**，且它按「近 N 天新增 star」排、不限建库时间。
TRENDING_HTML_URL = "https://github.com/trending"
HTML_TIMEOUT_S = 20
# 实测正常给 12–25 条（daily/weekly 12、monthly 22，还会浮动）；少于此值就是
# GitHub 改了 DOM 结构，而不是「今天真的没热门」——交给 LLM 兜底重解析。
HTML_MIN_ITEMS = 5
# 喂 LLM 重解析时只送 article 片段（实测 130–240KB 整段），再设一道字符上限防爆
HTML_LLM_MAX_CHARS = 180_000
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

# ---------- 口径注册表：加一个榜就是加一条表项 ----------
# 校验、查询串、前端页签、副标题全从这里派生（别在调用点再写第二份清单）。
# source="html" 走官方 Trending 页面（GitHub 明确不提供 /trending 的 REST API，
# 只能抓 HTML），它按「近 N 天新增 star」排，**不限建库时间**——这正是 Search 的
# `created:>=` 口径永远看不到的那类「老仓库突然爆火」（2026-10 实测：morluto/rea
# 四月建的，本周官方标 +21 万★，我们的新贵榜里根本没它）。
# window = 与「上一次同口径缓存」对照的间隔（日环比/排名变化的基准），
# 官方周榜要比 7 天前，比昨天没有意义。
# 为什么没有「总榜」：实测 stars>1000 按星标排序天天都是 build-your-own-x /
# awesome / public-apis 那几个，零变化零信息量，已删。
_SCOPE_SPECS: dict[str, dict] = {
    "hot": {"label": "今日榜", "sub": "GitHub 官方 Trending · 今日新增星标",
            "source": "html", "since": "daily", "window": 1},
    "week": {"label": "本周榜", "sub": "官方 Trending · 本周新增星标",
             "source": "html", "since": "weekly", "window": 7},
    "month": {"label": "本月榜", "sub": "官方 Trending · 本月新增星标",
              "source": "html", "since": "monthly", "window": 30},
    "new": {"label": "新贵榜", "sub": "近 7 天新建 · 按星标排序",
            "lookback": 7, "window": 1},
    "ai": {"label": "AI 主题榜", "sub": "近 30 天新建 · topic:llm",
           "lookback": 30, "topic": "llm", "window": 1},
}
DEFAULT_SCOPE = "hot"
SCOPES = tuple(_SCOPE_SPECS)
SCOPE_LABEL = {k: v["label"] for k, v in _SCOPE_SPECS.items()}

# 语言维度：空串＝不限。**留空时缓存 key 不带语言段**（沿用老 key，
# 历史数据与既有测试都不受影响），选了语言才是 日期|scope|语言。
LANGS = ("", "Python", "TypeScript", "Rust", "Go", "Java", "JavaScript", "C++")
LANG_LABELS = {"": "全部语言", "C++": "C++"}


def scope_specs() -> list[dict]:
    """给前端渲染页签的元数据（单一真源，前端不再手写 SCOPES 清单）。"""
    return [{"value": k, "label": v["label"], "sub": v.get("sub", ""),
             "source": v.get("source", "search")}
            for k, v in _SCOPE_SPECS.items()]


def lang_specs() -> list[dict]:
    return [{"value": l, "label": LANG_LABELS.get(l, l)} for l in LANGS]


def norm_scope(scope) -> str:
    return str(scope or "") if str(scope or "") in _SCOPE_SPECS else DEFAULT_SCOPE


def norm_lang(lang) -> str:
    l = str(lang or "").strip()
    return l if l in LANGS else ""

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


def _query(scope: str, today: str, lang: str = "") -> str:
    """按注册表拼 Search API 的 q：时间窗 + 星标门槛 + 话题 + 语言。"""
    spec = _SCOPE_SPECS.get(norm_scope(scope)) or {}
    parts: list[str] = []
    days = int(spec.get("lookback") or 0)
    if days:
        d = datetime.date.fromisoformat(today) - datetime.timedelta(days=days)
        parts.append(f"created:>={d.isoformat()}")
    if spec.get("min_stars"):
        parts.append(f"stars:>{int(spec['min_stars'])}")
    if spec.get("topic"):
        parts.append(f"topic:{spec['topic']}")
    if lang:
        parts.append(f"language:{lang}")
    return " ".join(parts) or "stars:>1"


def _headers(token: str = "") -> dict:
    h = {"User-Agent": "Daymark/1.0 (local-first calendar & trending cache)",
         "Accept": "application/vnd.github+json"}
    tok = (token or os.environ.get("GITHUB_TOKEN") or "").strip()
    if tok:
        h["Authorization"] = f"Bearer {tok}"
    return h


def _github_request(url: str, token: str = "", *, accept: str = "") -> urllib.request.Request:
    headers = _headers(token)
    authorization = headers.pop("Authorization", "")
    if accept:
        headers["Accept"] = accept
    request = urllib.request.Request(url, headers=headers)
    if authorization and urllib.parse.urlsplit(url).netloc == "api.github.com" and url.startswith("https://"):
        request.add_unredirected_header("Authorization", authorization)
    return request


def _open_read(req: urllib.request.Request, timeout: float, attempts: int = 2) -> bytes:
    """urlopen 并整段读出；连接级瞬断重试一次，最终失败统一抛 URLError。

    resp.read() 在分块传输半途断开时抛 http.client.IncompleteRead——它是
    HTTPException 不是 OSError，urllib 不会包成 URLError，get_day 的
    「网络失败退回缓存」兜底接不住，热榜页直接 500（2026-12-23 真机日志，
    读了 363KB 断在半路）。HTTPError 不重试：4xx/5xx 是源的问题，交给调用方。
    """
    import http.client
    last: Exception | None = None
    for attempt in range(max(1, attempts)):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError:
            raise
        except (http.client.HTTPException, OSError, TimeoutError) as e:
            last = e
            if attempt + 1 < attempts:
                time.sleep(0.6)
    raise urllib.error.URLError(f"读取中断：{last}") from last


def _gh_token(storage) -> str:
    """设置里的 GitHub Token（没有 storage / 没配就空串，_headers 再回落环境变量）。"""
    try:
        from .settings_contract import github_token
        return github_token(storage)
    except Exception as exc:
        log.debug("热榜未能读取 GitHub 凭据，回落默认配置（%s）", type(exc).__name__)
        return ""


def fetch_items(scope: str, today: str, fetcher=None, token: str = "",
                lang: str = "") -> list[dict]:
    """调 Search API 并映射成页面项。fetcher 可注入（测试打桩）；token 提额。

    open_issues 一并映射：它是 flag_suspicion 判「新建仓库却有大量 issue」的唯一
    数据来源（Search 的 item 里没有 subscribers_count，那个只有单仓库接口才给）。
    """
    q = urllib.parse.urlencode({
        "q": f"is:public {_query(scope, today, lang)}",
        "sort": "stars", "order": "desc", "per_page": str(TOP_PER_PAGE),
    })
    if fetcher is not None:
        raw = fetcher(scope, today) or {}
    else:
        req = _github_request(f"{API_URL}?{q}", token)
        raw = json.loads(_open_read(req, FETCH_TIMEOUT_S).decode("utf-8"))
    out = []
    for it in (raw.get("items") or [])[:TOP_PER_PAGE]:
        if not isinstance(it, dict) or it.get("private"):
            continue
        owner = it.get("owner") or {}
        out.append({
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
        })
    return out


# ---------- 缓存 key / 日环比 / 存疑标注 ----------

def cache_key(date: str, scope: str, lang: str = "") -> str:
    """缓存主键。**lang 留空时不带语言段**（= 老 key `日期|scope`），
    这样历史缓存不失效、既有测试不必大改，选了语言才是 `日期|scope|语言`。"""
    return f"{date}|{norm_scope(scope)}" if not lang else f"{date}|{norm_scope(scope)}|{lang}"


def split_key(key: str) -> tuple:
    """`日期|scope[|语言]` → (date, scope, lang)；老的两段 key 语言为空。"""
    parts = str(key or "").split("|")
    while len(parts) < 3:
        parts.append("")
    return parts[0], parts[1], "|".join(parts[2:])


def _shift_date(date: str, days: int) -> str:
    try:
        return (datetime.date.fromisoformat(date)
                + datetime.timedelta(days=days)).isoformat()
    except ValueError:
        return ""


def _age_days(created_at: str, today: str = "") -> int | None:
    """仓库年龄（天）。日期残缺/格式不对返回 None，交给调用方跳过判定。"""
    try:
        c = datetime.date.fromisoformat(str(created_at or "")[:10])
        t = (datetime.date.fromisoformat(today) if today else datetime.date.today())
        return max(0, (t - c).days)
    except ValueError:
        return None


def _window_days(scope: str) -> int:
    """这一口径和「哪一次」的缓存比：日环比比昨天，周榜比 7 天前，月榜比 30 天前。"""
    return int(_SCOPE_SPECS.get(norm_scope(scope), {}).get("window") or 1)


def _recent_lists(storage, date: str, scope: str, lang: str, window: int,
                  limit: int = 6) -> list[list[str]]:
    """往前若干期同口径的仓库名清单（**每期只读一次缓存**，别按项目重复读）。"""
    out: list[list[str]] = []
    cur = date
    for _ in range(max(1, limit)):
        cur = _shift_date(cur, -window)
        if not cur:
            break
        row = storage.gh_trending_get(cache_key(cur, scope, lang))
        names = [str(x.get("full_name") or "")
                 for x in ((row or {}).get("items") or []) if isinstance(x, dict)]
        if not names:
            break
        out.append(names)
    return out


def attach_history(storage, items: list[dict], date: str, scope: str,
                   lang: str = "") -> bool:
    """按上一次同口径榜单补视图字段：星标增量、排名升降、新进榜、连续在榜。

    官方 Trending 项自带 `gained`（页面写明的标称增量），这里算的是**我们两次快照的差**：
    gained 用来展示，本地差用来检验 gained 有没有水分（见 flag_suspicion 交叉校验）。
    没有上一次的缓存时返回 False 且**一个字段都不写**——把「不知道」报成「没涨」
    就是假数据；调用方据返回值提示「排名变化需要上一期榜单」。
    每次都先清旧视图字段再重算，反复调用结果一致。
    """
    window = _window_days(scope)
    for it in items:
        for k in _ITEM_VOLATILE:
            it.pop(k, None)
    prev_date = _shift_date(date, -window)
    if not prev_date:
        return False
    prev = storage.gh_trending_get(cache_key(prev_date, scope, lang))
    prev_items = [x for x in ((prev or {}).get("items") or []) if isinstance(x, dict)]
    if not prev_items:
        return False
    before = {str(x.get("full_name") or ""): (int(x.get("stars") or 0), i + 1)
              for i, x in enumerate(prev_items)}
    streaks = _recent_lists(storage, date, scope, lang, window) if window == 1 else []
    for idx, it in enumerate(items):
        name = str(it.get("full_name") or "")
        if name not in before:
            it["new_entry"] = True
        else:
            prev_stars, prev_rank = before[name]
            it["prev_stars"] = prev_stars
            it["delta_stars"] = int(it.get("stars") or 0) - prev_stars
            it["rank_change"] = prev_rank - (idx + 1)
        n = 0
        for names in streaks:
            if name not in names:
                break
            n += 1
        if n:
            it["streak_days"] = n
    return True


def flag_suspicion(items: list[dict], today: str = "") -> None:
    """给疑似刷星的项就地写 suspect（理由串），**只标注、不删项**。

    为什么必须留痕而不是过滤：Search 按 stars 排序会把星标农场直接顶到榜首
    （2026-10 实测新贵榜第一：建库 15 天 6.1 万★、forks 1 万+、issue 1806 个，
    同账号另有两个万星孪生仓库），官方 Trending 榜首同样中招（morluto/rea
    标称本周 +21 万★，但 24.6 万★ 只有 833 个 watcher）。而静默删项的话，
    用户既不知道少了什么也无从纠正——标注出来交给人判断。
    前五条信号只用榜单自带字段；最后一条是**自算增量 vs 官方标称**的交叉校验，
    两种源都可用：Search 榜拿我们自己的快照，HTML 榜拿官方 gained。
    """
    owners: dict[str, int] = {}
    for it in items:
        if int(it.get("stars") or 0) >= 3000:
            owner = str(it.get("full_name") or "").split("/")[0].lower()
            if owner:
                owners[owner] = owners.get(owner, 0) + 1
    for it in items:
        stars = int(it.get("stars") or 0)
        forks = int(it.get("forks") or 0)
        issues = int(it.get("open_issues") or 0)
        gained = int(it.get("gained") or 0)
        local = it.get("delta_stars")
        age = _age_days(str(it.get("created_at") or ""), today)
        owner = str(it.get("full_name") or "").split("/")[0].lower()
        reasons: list[str] = []
        if stars and forks > stars:
            reasons.append(f"fork 数（{forks}）反超 star（{stars}）")
        if age is not None and age <= 30 and issues >= 200:
            reasons.append(f"建库 {age} 天已有 {issues} 个 issue")
        if stars >= 5000 and age is not None and age <= 10 and forks < stars * 0.01:
            reasons.append(f"{age} 天冲到 {stars}★ 却几乎没人 fork")
        if stars >= 3000 and owners.get(owner, 0) >= 2:
            reasons.append("同一作者多仓库同时霸榜")
        if gained >= 1000 and isinstance(local, int) and local < gained * 0.2:
            reasons.append(f"标称 +{gained}，本地两次快照只差 {local}")
        if reasons:
            it["suspect"] = "；".join(reasons)
        else:
            it.pop("suspect", None)


# ---------- 官方 Trending 页（HTML 源：今日 / 本周 / 本月榜） ----------

_HTML_HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Daymark/1.0 trending-view",
                 "Accept": "text/html,application/xhtml+xml"}

_HTML_PARSE_SYSTEM = (
    "你的任务是把 GitHub Trending 页面的 HTML 片段抽成结构化列表，**只做抽取、不做创作**。"
    "每条只允许写页面上真实存在的内容：repo（owner/name，必须逐字照抄页面链接里的路径）、"
    "desc（页面描述原文，没有就空串）、stars、forks、lang、"
    "gained（页面写的「N stars today / this week / this month」里的那个数字）、"
    "gain_window（today / this week / this month 三选一）。"
    "**严禁凭你已知的项目知识补充、翻译、改写或猜测任何字段**；"
    "页面上没有的仓库一条都不许列，看不清的数字写 0。"
    '只输出 JSON：{"items":[{"repo":str,"desc":str,"stars":int,"forks":int,'
    '"lang":str,"gained":int,"gain_window":str}]}，按页面出现顺序，不要输出解释。'
)

_HTML_JSON_SCHEMA = {
    "type": "object", "required": ["items"],
    "properties": {"items": {"type": "array", "items": {
        "type": "object", "required": ["repo"],
        "properties": {"repo": {"type": "string"}, "desc": {"type": "string"},
                       "stars": {"type": "integer"}, "forks": {"type": "integer"},
                       "lang": {"type": "string"}, "gained": {"type": "integer"},
                       "gain_window": {"type": "string"}}}}},
}


def _strip_tags(chunk: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", chunk or "")).strip()


def _int_of(val) -> int:
    try:
        return int(str(val).replace(",", "").strip() or 0)
    except ValueError:
        return 0


def _html_articles(html: str) -> list[str]:
    return re.findall(r'<article class="Box-row"[^>]*>.*?</article>', html or "", re.S)


def parse_trending_html(html: str) -> list[dict]:
    """从 Trending 页切 article.Box-row → 页面项（字段名与 Search 口径对齐）。

    HTML 不是契约，所以每个字段独立取、取不到留空——某条缺个 star 不该丢掉整条；
    「整批条数异常」才当成改版，由 fetch_html_items 转 AI 重解析。
    页面上没有的字段（建库时间、open issues）**一律留空/0，不许拿别处的数凑**：
    flag_suspicion 拿不到 created_at 会自动跳过时效类信号。
    """
    out: list[dict] = []
    for art in _html_articles(html):
        name = re.search(r'<h2[^>]*>\s*<a[^>]*href="/([^"?]+)"', art, re.S)
        if not name:
            continue
        repo = name.group(1).strip().strip("/")
        if repo.count("/") != 1:
            continue                     # 只认 owner/name，别的锚点不认
        desc = (re.search(r'<p\b[^>]*class="[^"]*col-9[^"]*"[^>]*>(.*?)</p>', art, re.S)
                or re.search(r"<p\b[^>]*>(.*?)</p>", art, re.S))
        # star / fork 的链接后紧跟带 height="16" 的 svg——必须只跳标签不跳数字，
        # 写成 >.*?([\d,]+) 会把 svg 的 height 当成星标数（真实页面踩过）
        stars = re.search(r'stargazers"[^>]*>(?:\s*<[^>]+>)*\s*([\d,]+)', art, re.S)
        forks = re.search(r'forks"[^>]*>(?:\s*<[^>]+>)*\s*([\d,]+)', art, re.S)
        gain = re.search(r'([\d,]+)\s+stars? (today|this week|this month)', art)
        lang = re.search(r'itemprop="programmingLanguage">([^<]+)<', art)
        out.append({
            "full_name": repo,
            "desc": _strip_tags(desc.group(1))[:300] if desc else "",
            "stars": _int_of(stars.group(1)) if stars else 0,
            "forks": _int_of(forks.group(1)) if forks else 0,
            "open_issues": 0,
            "lang": lang.group(1).strip() if lang else "",
            "topics": [],
            "url": f"https://github.com/{repo}",
            "avatar": "",
            "created_at": "",
            "gained": _int_of(gain.group(1)) if gain else 0,
            "gain_window": gain.group(2) if gain else "",
            "source": "html",
        })
    return out


def _parse_html_with_llm(html: str, since: str, storage) -> list[dict]:
    """DOM 改版时的 AI 重解析。没配 Key / 结构不对一律回空，由调用方继续降级。

    防幻觉硬闸：**抽出来的 repo 必须能在原始 HTML 里找到**，否则整条丢弃并记日志——
    模型很容易「顺手补几个它知道的热项目」，这一闸把它从「编造」降级成「漏列」，
    漏了几条页面上数得清、日志里看得见，比混进不存在的项目好收拾得多。
    """
    blob = "".join(_html_articles(html)) or (html or "")
    blob = blob[:HTML_LLM_MAX_CHARS]
    if not blob.strip():
        return []
    try:
        cfg, _scene = _llm_cfg(storage)
    except Exception as exc:
        log.warning("读取热榜 AI 配置失败，跳过 AI 解析（%s）", type(exc).__name__)
        return []
    if not (cfg.get("api_key") and cfg.get("base_url")):
        log.info("Trending 页解析异常且未配置 AI：跳过 AI 解析兜底")
        return []
    from . import reports
    from .json_utils import parse_json_object
    text, err = reports.llm_call(
        [{"role": "system", "content": _HTML_PARSE_SYSTEM},
         {"role": "user", "content": f"时间窗：{since}\nHTML 片段：\n{blob}"}],
        cfg, temperature=0.1, json_mode=True)
    if err:
        log.warning("AI 解析 Trending 页失败（降级）：%s", err)
        return []
    data = parse_json_object(text or "")
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        log.warning("AI 解析 Trending 页返回的不是预期 JSON（降级）")
        return []
    bad = reports.validate_json(data, _HTML_JSON_SCHEMA)
    if bad:
        log.warning("AI 解析 Trending 页结构不完全合规（继续用）：%s", bad)
    out: list[dict] = []
    for x in data["items"]:
        if not isinstance(x, dict):
            continue
        repo = str(x.get("repo") or "").strip().strip("/")
        if repo.count("/") != 1:
            continue
        if repo not in (html or ""):      # 链接里一定是 owner/name 连写
            log.warning("AI 解析出的仓库在页面原文里找不到，丢弃：%s", repo)
            continue
        out.append({
            "full_name": repo,
            "desc": str(x.get("desc") or "")[:300],
            "stars": _int_of(x.get("stars")),
            "forks": _int_of(x.get("forks")),
            "open_issues": 0,
            "lang": str(x.get("lang") or ""),
            "topics": [],
            "url": f"https://github.com/{repo}",
            "avatar": "",
            "created_at": "",
            "gained": _int_of(x.get("gained")),
            "gain_window": str(x.get("gain_window") or ""),
            "source": "html",
        })
    return out


def fetch_html_items(since: str, lang: str = "", fetcher=None, storage=None) -> list[dict]:
    """抓官方 Trending 页 → 正则解析 → 条数不对再转 AI 解析 → 都不行才认输。

    fetcher 可注入（测试打桩，签名 fetcher(url) -> html）。
    """
    url = TRENDING_HTML_URL + "?" + urllib.parse.urlencode(
        {k: v for k, v in (("since", since), ("language", lang)) if v})
    if fetcher is not None:
        html = fetcher(url) or ""
    else:
        req = urllib.request.Request(url, headers=_HTML_HEADERS)
        html = _open_read(req, HTML_TIMEOUT_S).decode("utf-8", "replace")
    items = parse_trending_html(html)
    if len(items) >= HTML_MIN_ITEMS:
        return items
    log.warning("Trending 页只解析出 %d 条（阈值 %d），转 AI 解析：%s",
                len(items), HTML_MIN_ITEMS, url)
    ai = _parse_html_with_llm(html, since, storage)
    if ai:
        log.info("Trending 页已由 AI 解析出 %d 条", len(ai))
        return ai
    if items:
        return items        # AI 没救起来也比空榜强（多半只是页面局部改版）
    raise ValueError("GitHub Trending 页面解析失败（官方可能改了结构），"
                     "可先看「新贵榜 / AI 主题榜」，或在「设置 → 报告与 AI → GitHub 热榜 AI」"
                     "配好模型让 AI 代读页面")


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
        except Exception as exc:
            log.debug("README 原始文件源读取失败，改用 GitHub API（%s）", type(exc).__name__)
            break
        if text:
            return text[:README_MAX_CHARS]
    # 源 2：官方 API（全路径发现；配额可用时最快）
    url = README_URL.format(repo=urllib.parse.quote(repo))
    api_err: Exception
    try:
        req = _github_request(url, token, accept="application/vnd.github.raw")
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
        except Exception as exc:
            log.debug("README CDN 读取失败，保留 GitHub API 的错误（%s）", type(exc).__name__)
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
        date, scope, lang = split_key(str(row.get("key") or ""))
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
                "lang": lang,          # 跳回榜单要带上语言维度，否则落到「全部」那一份
                "ai": bool(it.get("ai")),
            })
            if len(out) >= max(1, int(limit)):
                return out
    return out


def summarize_item(storage, scope: str, repo: str,
                   date: str | None = None, regen: bool = False,
                   lang: str = "") -> dict:
    """对榜单里的单个项目生成解读，写回缓存 items[i].ai 并返回。

    返回 {ok, date, scope, lang, items, llm, cached, ..., error?}；
    llm: ok / no_key / error（no_key 时给页面引导去设置）。
    repo 是 full_name（acme/demo），必须命中当天该榜缓存。
    regen=True 强制重新解读并覆盖旧结果（默认已解读的直接回读不重复花钱）。
    """
    scope = norm_scope(scope)
    lang = norm_lang(lang)
    date = date or _today_str()
    key = cache_key(date, scope, lang)
    row = storage.gh_trending_get(key)
    if row is None:
        # 缓存没了（换天/清库）：先补抓再解读
        row = get_day(storage, scope, date, refresh=True, lang=lang)
        if not row.get("ok"):
            row.setdefault("llm", "")
            return row
    items = row.get("items") or []
    target = next((x for x in items
                   if str(x.get("full_name")) == str(repo)), None)
    if target is None:
        return {"ok": False, "date": date, "scope": scope, "lang": lang,
                "items": items, "summary": "", "llm": row.get("llm", ""),
                "cached": True, "fetched_at": row.get("fetched_at", 0),
                "error": f"榜单里没有 {repo}（可能已刷新换榜）"}
    if target.get("ai") and not regen:
        # 已解读过：直接回读，不重复花钱（要换新结果走 regen=True 重新解读）
        row.update({"ok": True, "date": date, "scope": scope, "lang": lang,
                    "cached": True})
        row.pop("error", None)
        return row
    cfg, scene = _llm_cfg(storage)
    if not (cfg.get("api_key") and cfg.get("base_url")):
        return {"ok": True, "date": date, "scope": scope, "lang": lang,
                "items": items, "summary": row.get("summary", ""),
                "llm": "no_key", "cached": True,
                "fetched_at": row.get("fetched_at", 0), "error": None}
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
    user = (f"榜单口径：{SCOPE_LABEL.get(scope, scope)}"
            f"{'·' + lang if lang else ''}（统计日 {date}）\n"
            f"项目数据（JSON）：\n{json.dumps(payload, ensure_ascii=False)}")
    if readme:
        user += (f"\n\nREADME（解读「是什么/怎么使用/部署方式」的主要依据"
                 f"{'，仅超长时截断' if len(readme) >= README_MAX_CHARS else ''}）：\n{readme}")
    else:
        user += "\n\n（README 不可用，仅凭以上数据解读；信息不足时点到为止，别编造。）"
    from . import reports
    from .settings_contract import scene_llm_params
    # 解读参数走场景设置：用户在「GitHub 热榜 AI」设的输出上限（如 120000）优先，
    # 未设才回落内置 6000；温度 -1 = 内置 0.6（2026-10-20 用户反馈「一切按照设置」）
    temperature, max_tokens = scene_llm_params(
        storage, "github", temp_fallback=0.6, tokens_fallback=6000)
    text, err = reports.llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        cfg, temperature=temperature, max_tokens=max_tokens)
    if err:
        log.warning("GitHub 热榜单项解读失败（%s）：%s", repo, err)
        return {"ok": False, "date": date, "scope": scope, "lang": lang,
                "items": items, "summary": row.get("summary", ""),
                "llm": "error", "cached": True,
                "fetched_at": row.get("fetched_at", 0),
                "error": f"AI 解读失败：{err}"}
    target["ai"] = (text or "").strip()
    row["llm"] = "ok"
    # 落库存干净 payload：环比/存疑这类视图字段每次读时按最新历史重算，
    # 写进去就会把「上一轮算出来的旧增量、旧标注」固化，第二天看着还是新的
    storage.gh_trending_set(key, _persistable(row))
    row.update({"ok": True, "date": date, "scope": scope, "lang": lang,
                "cached": True})
    row.pop("error", None)
    return row


# 落库前要剥掉的「每次读都重算」字段：环比和存疑标注属于视图，不属于数据——
# 固化进 payload 的话，第二天有了历史却仍显示第一天算出的旧增量/旧标注。
_ROW_VOLATILE = ("ok", "cached", "date", "scope", "lang", "has_history", "note",
                 "stale_error")
_ITEM_VOLATILE = ("delta_stars", "new_entry", "suspect", "prev_stars",
                  "rank_change", "streak_days")


def _persistable(row: dict) -> dict:
    """返回可落库的干净副本（剥掉视图层字段）。"""
    clean = {k: v for k, v in row.items() if k not in _ROW_VOLATILE}
    clean["items"] = [({k: v for k, v in it.items() if k not in _ITEM_VOLATILE}
                       if isinstance(it, dict) else it)
                      for it in (row.get("items") or [])]
    return clean


def _history_note(scope: str) -> str:
    """没有上一期榜单时的说明：排名类字段算不出来就如实讲，不默默少掉。"""
    w = _window_days(scope)
    back = "昨天" if w <= 1 else f"{w} 天前"
    return (f"排名变化、新进榜和连续在榜都要跟{back}的那一份榜单比，库里还没有——"
            "星标数与官方「新增 star」不受影响，自动落榜跑几天后这里自然会填上。")


def _decorate(row: dict, storage, date: str, scope: str, lang: str,
              cached: bool) -> dict:
    """统一出口：补「与上一期榜单相比」的视图字段，缓存命中与刚抓都走这里。"""
    items = row.get("items") or []
    has_history = attach_history(storage, items, date, scope, lang)
    flag_suspicion(items, date)
    row["items"] = items
    row.update({"ok": True, "cached": cached, "date": date, "scope": scope,
                "lang": lang, "has_history": has_history})
    if has_history:
        row.pop("note", None)
    else:
        row["note"] = _history_note(scope)
    row.pop("error", None)
    return row


_REFRESH_LOCK = threading.Lock()
_REFRESHING: set[str] = set()


def _refresh_in_background(storage, scope: str, lang: str, date: str) -> bool:
    """后台抓今天这个榜并落库；同一个 key 同一时刻只抓一次。返回是否真的起了线程。"""
    key = cache_key(date, scope, lang)
    with _REFRESH_LOCK:
        if key in _REFRESHING:
            return False
        _REFRESHING.add(key)

    def _work():
        try:
            get_day(storage, scope, date, refresh=True, lang=lang)
        except Exception:  # noqa: BLE001 - 后台刷新不能把线程打死
            log.warning("热榜后台刷新异常（%s/%s）", scope, lang, exc_info=True)
        finally:
            with _REFRESH_LOCK:
                _REFRESHING.discard(key)

    threading.Thread(target=_work, name=f"trending-refresh-{scope}", daemon=True).start()
    return True


def get_day(storage, scope: str, date: str | None = None,
            refresh: bool = False, lang: str = "") -> dict:
    """取某天某榜（可选语言）：缓存命中直接回；否则抓取并落库（不做整榜总结）。

    返回 {ok, date, scope, lang, items, llm, cached, fetched_at, has_history, note?,
          error?}；单项解读在 items[i].ai（summarize_item 写入），
    与上一期相比的字段在 items[i].delta_stars / rank_change / new_entry / streak_days，
    官方榜自带 gained（页面标注的新增 star），疑似刷星在 items[i].suspect。
    今天还没抓过时先回这个榜上一期的快照（stale=True、refreshing=True），抓取放到
    后台：以前是在请求线程里等 GitHub，网络一慢页面就挂住（实测最长 115 秒）。
    """
    scope = norm_scope(scope)
    lang = norm_lang(lang)
    date = date or _today_str()
    key = cache_key(date, scope, lang)
    spec = _SCOPE_SPECS.get(scope) or {}
    if not refresh:
        hit = storage.gh_trending_get(key)
        if hit is not None:
            return _decorate(hit, storage, date, scope, lang, cached=True)
        if date == _today_str() and hasattr(storage, "gh_trending_latest_before"):
            stale = storage.gh_trending_latest_before(date, scope, lang)
            if stale is not None and (stale.get("payload") or {}).get("items"):
                _refresh_in_background(storage, scope, lang, date)
                snapshot = json.loads(json.dumps(stale["payload"]))
                # 环比基准跟随快照日期，避免把昨天的榜与它自己比较。
                out = _decorate(snapshot, storage, stale["date"], scope, lang, cached=True)
                out["date"] = date
                out["stale"] = True
                out["stale_date"] = stale["date"]
                out["refreshing"] = True
                return out
    # 历史日期只读已有缓存：现在去抓过去日期拿到的是「当前星标」重算的窗口，
    # 不是当天的真实榜，宁缺毋滥（刷新入口也只对今天开放）
    if date != _today_str():
        return {"ok": False, "date": date, "scope": scope, "lang": lang,
                "items": [], "summary": "", "llm": "", "cached": True,
                "fetched_at": 0, "has_history": False,
                "error": "这一天没有缓存榜单（只保留成功抓取过的日期）"}
    try:
        # 两条取数路径：官方 Trending 页（HTML）与 Search API，口径注册表决定走哪条
        if spec.get("source") == "html":
            items = fetch_html_items(str(spec.get("since") or "daily"), lang,
                                     storage=storage)
        else:
            items = fetch_items(scope, date, token=_gh_token(storage), lang=lang)
    except (urllib.error.URLError, OSError, ValueError, TimeoutError) as e:
        log.warning("GitHub 热榜抓取失败（%s/%s/%s）：%s", scope, lang or "全部", date, e)
        # 抓失败时退回当天已有缓存（若有），别让刷新把好数据刷没
        stale = storage.gh_trending_get(key)
        if stale is not None:
            stale["stale_error"] = str(e)
            return _decorate(stale, storage, date, scope, lang, cached=True)
        return {"ok": False, "date": date, "scope": scope, "lang": lang,
                "items": [], "summary": "", "llm": "", "cached": False,
                "fetched_at": 0, "has_history": False,
                "error": f"GitHub 榜单获取失败（{e}），稍后重试"
                         "（网络受限时可在「设置 → GitHub 热榜 AI」填 Token、"
                         "设置环境变量 GITHUB_TOKEN 或检查代理）"}
    if not items:
        return {"ok": False, "date": date, "scope": scope, "lang": lang,
                "items": [], "summary": "", "llm": "", "cached": False,
                "fetched_at": 0, "has_history": False,
                "error": "GitHub 榜单返回为空，稍后重试"}
    payload = {"items": items, "summary": "",
               "llm": "", "fetched_at": int(time.time() * 1000), "error": None}
    storage.gh_trending_set(key, payload)
    return _decorate(dict(payload), storage, date, scope, lang, cached=False)


# ---------- GitHub 设备授权（设置页一键授权 → token 落 github 域） ----------
# GitHub CLI 的 OAuth App 客户端 ID，来自 cli/cli 的 internal/authflow/flow.go。
# 授权页显示 "GitHub CLI"；日迹直接向 GitHub 换取并保存自己的 Token。
# 轮询端点必须用 /login/oauth/access_token（2026 文档口径）——老教程里的
# /login/device/token 现在直接回 422 HTML，2026-10 真踩过。
GH_OAUTH_CLIENT_ID = "178c6fc778ccc68e1d6a"
GH_REPO_SCOPE = "repo"
GH_DEVICE_CODE_URL = "https://github.com/login/device/code"
GH_OAUTH_TOKEN_URL = "https://github.com/login/oauth/access_token"
_AUTH_SESSIONS: dict[str, dict] = {}   # device_code → {interval, expires_at, last_poll}
_AUTH_LOCK = threading.Lock()
_AUTH_MAX_SESSIONS = 20


def _gh_oauth_post(url: str, data: dict, timeout: int = REQUEST_TIMEOUT_S):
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
        except Exception as exc:
            log.debug("GitHub 授权错误页解析失败，HTTP %s（%s）", e.code, type(exc).__name__)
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
                              {"client_id": GH_OAUTH_CLIENT_ID, "scope": GH_REPO_SCOPE})
    if st == -1:
        raise RuntimeError("无法连接 GitHub，请检查网络或代理后重试。")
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
    req = _github_request("https://api.github.com/rate_limit", token)
    try:
        with urllib.request.urlopen(req, timeout=REQUEST_TIMEOUT_S) as resp:
            try:
                core = (json.loads(resp.read().decode("utf-8"))
                        .get("resources", {}).get("core", {}))
                return {"limit": str(core.get("limit") or "")}
            except Exception as exc:
                log.debug("GitHub 配额响应解析失败，改读响应头（%s）", type(exc).__name__)
                return {"limit": resp.headers.get("X-RateLimit-Limit", "")}
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise RuntimeError(f"Token 校验失败（HTTP {e.code}）")
        return {"limit": ""}
    except Exception as exc:
        log.debug("GitHub 配额查询失败，保留已取得的授权（%s）", type(exc).__name__)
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
    now = time.time()
    with _AUTH_LOCK:
        sess = _AUTH_SESSIONS.get(code)
        if not sess or sess.get("expires_at", 0) <= now:
            _AUTH_SESSIONS.pop(code, None)
            return {"status": "error", "code": "expired",
                    "detail": "授权码已过期，请重新申请"}
        if now - float(sess.get("last_poll") or 0) < float(sess.get("interval") or 5) - 0.5:
            return {"status": "pending"}
        sess["last_poll"] = now
    st, body = _gh_oauth_post(GH_OAUTH_TOKEN_URL, {
        "client_id": GH_OAUTH_CLIENT_ID,
        "device_code": code,
        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
    })
    err = str(body.get("error") or "")
    if st == 200 and body.get("access_token"):
        from .github_repos import oauth_repo_access

        if oauth_repo_access(body.get("scope")) != "full":
            with _AUTH_LOCK:
                _AUTH_SESSIONS.pop(code, None)
            return {"status": "error", "code": "insufficient_scope",
                    "detail": "GitHub 未授予公开和私有仓库的管理权限。请重新授权并确认权限。"}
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
            interval = sess["interval"]
        return {"status": "pending", "interval": interval}
    if st == -1 or st >= 500:
        log.warning("GitHub 设备授权轮询暂时失败（HTTP %s），将在会话有效期内继续重试", st)
        return {"status": "pending", "detail": "暂时无法连接 GitHub，日迹会继续检查授权。"}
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
