"""GitHub 热榜 API（浏览器与桌面桥共用 JSON 路由）。"""
from __future__ import annotations

from .api_common import ApiError


class TrendingApiMixin:

    def trending_get(self, match, query, body):
        """GET /api/trending?scope=new|top&date=YYYY-MM-DD&refresh=1

        读当天缓存（无则现场抓取并落库）；refresh=1 强制重抓。
        永远 200：错误放 body.error 由页面内展示（对齐启动器的失败态）。
        """
        from . import trending

        def q(k, d=""):
            return str((query.get(k) or [d])[0] or d).strip()
        scope = q("scope", "new")
        if scope not in trending.SCOPES:
            raise ApiError(400, "scope 必须是 new / top")
        date = q("date") or None
        if date and len(date) != 10:
            raise ApiError(400, "date 需为 YYYY-MM-DD")
        refresh = q("refresh") in ("1", "true", "yes")
        out = trending.get_day(self.storage, scope, date, refresh=refresh)
        return 200, out

    def trending_item_summarize(self, match, query, body):
        """POST /api/trending/item-summarize {scope, date?, repo, regen?}：
        对榜单里的单个项目生成 AI 解读，写回缓存后返回整包。
        regen=true 强制重新解读并覆盖旧结果（默认已解读的直接回读）。"""
        from . import trending
        body = body or {}
        scope = str(body.get("scope") or "new")
        if scope not in trending.SCOPES:
            raise ApiError(400, "scope 必须是 new / top")
        repo = str(body.get("repo") or "").strip()
        if not repo or "/" not in repo:
            raise ApiError(400, "缺少 repo（owner/name）")
        date = str(body.get("date") or "").strip() or None
        out = trending.summarize_item(self.storage, scope, repo, date,
                                      regen=bool(body.get("regen")))
        return 200, out
