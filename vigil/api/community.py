"""HTTP routes for community boards, discussion digests and Inbox capture."""
from .. import community_boards
from .common import ApiError


def _enabled(value) -> bool:
    return str(value).strip().lower() in ("1", "true", "yes")


class CommunityApiMixin:
    def community_boards_get(self, match, query, body):
        source = (query.get("source") or ["hn_top"])[0]
        date = (query.get("date") or [None])[0]
        refresh = _enabled((query.get("refresh") or ["0"])[0])
        try:
            result = community_boards.get_community_board(self.storage, source, date, refresh=refresh)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, result

    def community_discussion_get(self, match, query, body):
        fields = {name: str((query.get(name) or [""])[0]).strip()
                  for name in ("source", "item_id", "repo", "title", "url", "discuss_url")}
        refresh = _enabled((query.get("refresh") or ["0"])[0])
        try:
            result = community_boards.get_community_discussion(self.storage, **fields, refresh=refresh)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, result

    def community_discuss_summary(self, match, query, body):
        fields = {name: str(body.get(name) or "").strip()
                  for name in ("source", "item_id", "repo", "title", "url", "discuss_url")}
        try:
            result = community_boards.summarize_community_discussion(
                self.storage, **fields, refresh=_enabled(body.get("refresh")),
            )
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, result

    def community_to_inbox(self, match, query, body):
        source = str(body.get("source") or "")
        if source not in community_boards.COMMUNITY_SOURCES and source != "github":
            raise ApiError(400, "不支持的社区来源")
        title = str(body.get("title") or "").strip()
        if not title:
            raise ApiError(400, "缺少社区条目标题")
        url = community_boards.public_url(body.get("url"))
        discussion = community_boards.public_url(body.get("discuss_url"))
        links = []
        if url:
            links.append(f"原文：{url}")
        if discussion and discussion != url:
            links.append(f"原帖讨论：{discussion}")
        summary = str(body.get("summary") or "").strip()[:3000]
        text = "\n\n".join(filter(None, [summary, "\n".join(links)]))
        status, result = self.inbox_create(match, query, {
            "source": "community", "title": title, "text": text, "source_ref": url or discussion,
        })
        return status, {"ok": True, **result}
