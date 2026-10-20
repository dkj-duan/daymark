"""GitHub 热榜 API（浏览器与桌面桥共用 JSON 路由）。"""
from __future__ import annotations

from .common import ApiError


class TrendingApiMixin:

    def trending_get(self, match, query, body):
        """GET /api/trending?scope=new|rising|top|ai&lang=Python&date=YYYY-MM-DD&refresh=1

        读当天缓存（无则现场抓取并落库）；refresh=1 强制重抓。
        **scopes / langs 随包返回**：口径与语言的真源只有 trending._SCOPE_SPECS /
        LANGS 一处，前端页签按它渲染——加一个榜要改两处迟早漂移。
        永远 200：错误放 body.error 由页面内展示（对齐启动器的失败态）。
        """
        from .. import trending

        def q(k, d=""):
            return str((query.get(k) or [d])[0] or d).strip()
        scope = q("scope", trending.DEFAULT_SCOPE)
        if scope not in trending.SCOPES:
            raise ApiError(400, f"scope 必须是 {' / '.join(trending.SCOPES)}")
        lang = q("lang")
        if lang and lang not in trending.LANGS:
            raise ApiError(400, "语言不在支持列表里")
        date = q("date") or None
        if date and len(date) != 10:
            raise ApiError(400, "date 需为 YYYY-MM-DD")
        refresh = q("refresh") in ("1", "true", "yes")
        out = trending.get_day(self.storage, scope, date,
                               refresh=refresh, lang=lang)
        out["scopes"] = trending.scope_specs()
        out["langs"] = trending.lang_specs()
        return 200, out

    def trending_item_summarize(self, match, query, body):
        """POST /api/trending/item-summarize {scope, lang?, date?, repo, regen?}：
        对榜单里的单个项目生成 AI 解读，写回缓存后返回整包。
        regen=true 强制重新解读并覆盖旧结果（默认已解读的直接回读）。"""
        from .. import trending
        body = body or {}
        scope = str(body.get("scope") or trending.DEFAULT_SCOPE)
        if scope not in trending.SCOPES:
            raise ApiError(400, f"scope 必须是 {' / '.join(trending.SCOPES)}")
        lang = str(body.get("lang") or "").strip()
        if lang and lang not in trending.LANGS:
            raise ApiError(400, "语言不在支持列表里")
        repo = str(body.get("repo") or "").strip()
        if not repo or "/" not in repo:
            raise ApiError(400, "缺少 repo（owner/name）")
        date = str(body.get("date") or "").strip() or None
        out = trending.summarize_item(self.storage, scope, repo, date,
                                      regen=bool(body.get("regen")), lang=lang)
        return 200, out

    def trending_ai_search(self, match, query, body):
        """POST /api/trending/ai-search {q, limit?}：自然语言找 GitHub 项目。

        AI 把一句话翻译成检索条件（github 场景 LLM，与榜单解读共用连接），
        没配 Key 自动降级为原文直搜——功能永远可用。错误放 body 内由页面展示，
        与榜单接口「永远 200」的口径一致。"""
        from .. import trending_search
        b = body or {}
        limit = b.get("limit")
        try:
            limit = int(limit) if limit is not None else 20
        except (TypeError, ValueError):
            limit = 20
        return 200, trending_search.ai_search(self.storage, str(b.get("q") or ""),
                                              limit=limit)

    def trending_search_summarize(self, match, query, body):
        """POST /api/trending/search-summarize {repo, regen?}：
        AI 找项目 / 收藏条目的 AI 解读（结果缓存到 search:<repo>，
        已收藏则同步回收藏行）。"""
        from .. import trending_search
        b = body or {}
        repo = str(b.get("repo") or "").strip()
        if not repo or "/" not in repo:
            raise ApiError(400, "缺少 repo（owner/name）")
        return 200, trending_search.summarize_search_item(
            self.storage, repo, regen=bool(b.get("regen")))

    def trending_fav_add(self, match, query, body):
        """POST /api/trending/fav {repo, name?, desc?, url?, stars?, lang?, topics?, ai?}：
        收藏（upsert）。"""
        from .. import trending
        meta = body or {}
        repo = str(meta.get("repo") or "").strip()
        if not repo or "/" not in repo:
            raise ApiError(400, "缺少 repo（owner/name）")
        self.storage.gh_fav_add({**meta, "repo": repo})
        return 200, {"ok": True, "repo": repo,
                     "favs": sorted(self.storage.gh_fav_repos())}

    def trending_fav_remove(self, match, query, body):
        """POST /api/trending/fav/remove {repo}：取消收藏。"""
        repo = str((body or {}).get("repo") or "").strip()
        if not repo:
            raise ApiError(400, "缺少 repo")
        self.storage.gh_fav_remove(repo)
        return 200, {"ok": True, "repo": repo,
                     "favs": sorted(self.storage.gh_fav_repos())}

    def trending_fav_list(self, match, query, body):
        """GET /api/trending/favs：收藏列表 + repo 集合（卡片状态标记用）。"""
        favs = self.storage.gh_fav_list()
        return 200, {"ok": True, "items": favs,
                     "favs": sorted(f["repo"] for f in favs)}

    def trending_github_device_code(self, match, query, body):
        """POST /api/trending/github/device-code：发起 GitHub 设备授权，回授权码。"""
        from .. import trending
        try:
            out = trending.device_auth_start()
        except Exception as e:   # noqa: BLE001 - GitHub 侧故障统一成 502 中文提示
            raise ApiError(502, f"GitHub 授权服务不可用：{e}") from e
        return 200, out

    def trending_github_device_token(self, match, query, body):
        """POST /api/trending/github/device-token {device_code}：
        轮询授权结果；成功时后端直接校验并把 token 落进设置。"""
        from .. import trending
        code = str((body or {}).get("device_code") or "").strip()
        if not code:
            raise ApiError(400, "缺少 device_code")
        return 200, trending.device_auth_poll(self.storage, code)
