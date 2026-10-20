"""GitHub 热榜按天缓存（trending.py 的持久层）。"""
from __future__ import annotations

import json

from .util import now_ms


class TrendingStorageMixin:

    def gh_trending_get(self, key: str):
        """读一天一榜的缓存 payload；没有返回 None。"""
        row = self._fetch_one(
            "SELECT payload, fetched_at FROM gh_trending WHERE key = ?",
            (str(key),))
        if not row:
            return None
        try:
            data = json.loads(row["payload"])
        except ValueError:
            return None
        if isinstance(data, dict):
            data.setdefault("fetched_at", row["fetched_at"])
            return data
        return None

    def gh_trending_set(self, key: str, payload: dict) -> None:
        self._execute(
            "INSERT INTO gh_trending (key, payload, fetched_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET payload = excluded.payload, "
            "fetched_at = excluded.fetched_at",
            (str(key), json.dumps(payload, ensure_ascii=False), now_ms()))

    def gh_trending_recent(self, limit: int = 60) -> list[dict]:
        """按抓取时间倒序取缓存行 [{key, payload}]；搜索与启动器共用。

        `fetched_at` 是毫秒级写入时间，一次批量刷新会把几十行写进同一毫秒——
        只按它排序时同毫秒的行顺序由 SQLite 扫描顺序决定，同样的数据两次查询
        可能给出不同结果（搜索/启动器列表会莫名跳动）。补一个 `key DESC` 兜底：
        key 形如 `<日期>|<scope>`，倒序即「新的日期优先」，既是确定性的，也符合
        「同一 repo 留最近一天」的语义。"""
        cur = self._execute(
            "SELECT key, payload FROM gh_trending "
            "ORDER BY fetched_at DESC, key DESC LIMIT ?", (max(1, int(limit)),))
        out = []
        for r in cur.fetchall():
            try:
                out.append({"key": r["key"], "payload": json.loads(r["payload"])})
            except ValueError:
                continue
        return out

    # ---------- GitHub 项目收藏 ----------

    @staticmethod
    def _fav_row(r) -> dict:
        try:
            topics = json.loads(r["topics"] or "[]")
        except ValueError:
            topics = []
        return {
            "repo": r["repo"], "name": r["name"], "desc": r["desc"],
            "url": r["url"], "stars": r["stars"], "lang": r["lang"],
            "topics": topics if isinstance(topics, list) else [],
            "ai": r["ai"], "created_at": r["created_at"],
        }

    def gh_fav_add(self, meta: dict) -> None:
        """收藏（upsert）：重复收藏同 repo 只更新元数据，已生成的解读保留。"""
        self._execute(
            "INSERT INTO gh_favs (repo, name, desc, url, stars, lang, topics, ai, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(repo) DO UPDATE SET name = excluded.name, desc = excluded.desc, "
            "url = excluded.url, stars = excluded.stars, lang = excluded.lang, "
            "topics = excluded.topics, ai = CASE WHEN excluded.ai != '' "
            "THEN excluded.ai ELSE gh_favs.ai END",
            (str(meta.get("repo") or ""), str(meta.get("name") or ""),
             str(meta.get("desc") or ""), str(meta.get("url") or ""),
             int(meta.get("stars") or 0), str(meta.get("lang") or ""),
             json.dumps(meta.get("topics") or [], ensure_ascii=False),
             str(meta.get("ai") or ""), now_ms()))

    def gh_fav_remove(self, repo: str) -> None:
        self._execute("DELETE FROM gh_favs WHERE repo = ?", (str(repo),))

    def gh_fav_get(self, repo: str) -> dict | None:
        row = self._fetch_one("SELECT * FROM gh_favs WHERE repo = ?", (str(repo),))
        return self._fav_row(row) if row else None

    def gh_fav_list(self) -> list[dict]:
        rows = self._fetch_all("SELECT * FROM gh_favs ORDER BY created_at DESC, id DESC")
        return [self._fav_row(r) for r in rows]

    def gh_fav_repos(self) -> set:
        """已收藏 repo 集合：前端一次拉走做卡片上的收藏状态标记。"""
        rows = self._fetch_all("SELECT repo FROM gh_favs")
        return {r["repo"] for r in rows}
