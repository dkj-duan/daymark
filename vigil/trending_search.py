"""热榜 · AI 找项目：自然语言 → GitHub 检索条件 → Search API 结果列表。

依赖方向：settings_contract（github 场景 LLM 配置）+ trending（GitHub 请求头 /
令牌 / Search API 常量）。不落库——搜索是即时动作，结果不缓存（榜单才有缓存价值）。

降级链：没配 AI Key → 原文当关键词直搜；AI 输出解析失败 → 同样降级直搜。
也就是说这个功能永远可用，AI 只是让「一句话」变「精确检索」的翻译器。

LLM 走 settings 的 github 场景（llm_config(storage, 'github')），与榜单解读共用
同一套模型连接——用户只配一处。
"""
import json
import logging
import urllib.error
import urllib.parse
import urllib.request

from .settings_contract import llm_config
from .trending import API_URL, FETCH_TIMEOUT_S, _gh_token, _github_request

log = logging.getLogger("vigil.trending")

REPO_URL = "https://api.github.com/repos/{repo}"

# 只输出 JSON（llm_call json_mode 会带 response_format，DeepSeek 还硬要求
# prompt 出现 json 字样——这里"只输出 JSON"四个字就是给它的）。
_SEARCH_SYSTEM = (
    "你是 GitHub 检索助手：把用户的自然语言需求转成一次 GitHub 仓库搜索条件。"
    '只输出 JSON：{"q": "检索关键词", "language": "编程语言或空串", '
    '"sort": "stars 或 updated", "min_stars": 整数, '
    '"note": "一句中文说明你理解的意图"}\n'
    "规则：\n"
    "- q 用英文检索词（GitHub 对中文命中差），可用 topic:xxx 等语法\n"
    "- 用户没提编程语言 language 留空串；没提热度 min_stars 给 50\n"
    "- 用户要「最近/新/活跃」的项目 sort 用 updated，否则 stars\n"
    "- note 说清你把需求理解成了什么，供用户确认有没有理解偏"
)


def _plan_fallback(query: str) -> dict:
    """LLM 不可用时的保底计划：原文当关键词直搜（英文最有效，中文命中少但可用）。"""
    return {"q": query, "language": "", "sort": "stars", "min_stars": 0,
            "note": "AI 未参与，直接按原文关键词搜索"}


def _plan_with_llm(storage: object, query: str) -> tuple[dict | None, str]:
    """自然语言 → 检索计划。返回 (计划, llm 状态)；计划为 None 表示走了降级。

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
    system = _SEARCH_SYSTEM + (f"\n\n【追加要求】\n{extra}" if extra else "")
    # 温度/输出上限全部走场景设置（用户设 120000 就用 120000），调用方不再写死
    temperature, max_tokens = scene_llm_params(
        storage, "github", temp_fallback=0.3, tokens_fallback=400)
    text, err = reports.llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": query}],
        cfg, json_mode=True, temperature=temperature, max_tokens=max_tokens)
    if err:
        log.warning("AI 找项目：意图解析失败（降级直搜）：%s", err)
        return None, "error"
    try:
        plan = json.loads(text)
        if not isinstance(plan, dict) or not str(plan.get("q") or "").strip():
            raise ValueError("缺少有效 q")
    except (ValueError, TypeError) as e:
        log.warning("AI 找项目：计划 JSON 解析失败（降级直搜）：%s · %s",
                    e, str(text)[:200])
        return None, "error"
    plan["q"] = str(plan["q"]).strip()[:200]
    plan["language"] = str(plan.get("language") or "").strip()[:30]
    plan["sort"] = "updated" if plan.get("sort") == "updated" else "stars"
    try:
        plan["min_stars"] = max(0, int(plan.get("min_stars") or 0))
    except (TypeError, ValueError):
        plan["min_stars"] = 50
    plan["note"] = str(plan.get("note") or "")[:120]
    return plan, "ok"


def _gh_search(parts: list, sort: str, limit: int, token: str = "") -> dict:
    """调 GitHub Search API，返回原始 JSON。HTTP 错误抛出由上层翻译。"""
    sp = urllib.parse.urlencode({
        "q": " ".join(["is:public", *(p for p in parts if p)]),
        "sort": sort, "order": "desc", "per_page": str(limit),
    })
    req = _github_request(f"{API_URL}?{sp}", token)
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _map_items(raw: dict, limit: int) -> list[dict]:
    """Search 结果映射成与榜单一致的条目形状（前端卡片直接复用）。"""
    out = []
    for it in (raw.get("items") or [])[:limit]:
        if not isinstance(it, dict) or it.get("private"):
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
            "updated_at": str(it.get("updated_at") or "")[:10],
        })
    return out


def ai_search(storage: object, query: str, limit: int = 20) -> dict:
    """自然语言找 GitHub 项目。永远返回 ok 字段（错误放 error，由页面内展示），
    与榜单接口「永远 200」的口径一致——前端不用为正常失败写 catch 分支。

    422（搜索语法非法，比如 AI 给了不存在的 language 值）时自动回退：
    去掉修饰限定词重试一次，再不行用原文关键词，最后才报错。
    """
    q = str(query or "").strip()
    if not q:
        return {"ok": False, "error": "先描述一下你想找什么，比如「找一个自托管的网盘」",
                "items": [], "llm": "idle", "plan": None}
    limit = max(5, min(int(limit or 20), 50))
    plan, llm_state = _plan_with_llm(storage, q)
    if plan is None:
        plan = _plan_fallback(q)

    def parts_of(p: dict) -> list:
        out = [p["q"]]
        if p.get("language"):
            out.append(f"language:{p['language']}")
        if p.get("min_stars", 0) > 0:
            out.append(f"stars:>{p['min_stars']}")
        return out

    token = _gh_token(storage)
    raw = None
    try:
        raw = _gh_search(parts_of(plan), plan["sort"], limit, token=token)
    except urllib.error.HTTPError as e:
        if e.code != 422:
            return {"ok": False, "error": f"GitHub 搜索失败（HTTP {e.code}）",
                    "items": [], "plan": plan, "llm": llm_state}
        # 422：AI 拼的限定词非法（多半是 language 值不存在）。逐级回退重试
        for fallback in ([plan["q"]], [q]):
            try:
                raw = _gh_search(fallback, "stars", limit, token=token)
                plan["note"] = (f"{plan['note']}（{plan.get('language') or '限定词'}"
                                "未被 GitHub 接受，已回退为普通关键词搜索）"
                                ).strip("（）")
                break
            except urllib.error.HTTPError:
                continue
        if raw is None:
            return {"ok": False, "error": "GitHub 认为搜索条件不合法，回退后仍未命中",
                    "items": [], "plan": plan, "llm": llm_state}
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        return {"ok": False, "error": f"GitHub 搜索不可达：{e}",
                "items": [], "plan": plan, "llm": llm_state}

    items = _map_items(raw, limit)
    return {
        "ok": True,
        "items": items,
        "total": int(raw.get("total_count") or len(items)),
        "plan": plan,
        "llm": llm_state,
        "error": None,
    }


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
