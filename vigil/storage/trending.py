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
