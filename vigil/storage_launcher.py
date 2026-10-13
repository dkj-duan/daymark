"""启动器最近使用（MRU）：page/app 执行记录。

空查询首屏把最近用过的置顶（uTools/Spotlight 习惯），有查询时给
7 天内用过的 page/app 加权上浮。key = href（页面类）或 path（应用类）。
"""
from __future__ import annotations

from .storage_util import now_ms


class LauncherStorageMixin:

    def touch_launcher_usage(self, kind: str, key: str, title: str = "") -> None:
        """记一次使用：同键覆盖时间与元数据、累加 hits。key 为空直接跳过。"""
        if not key:
            return
        self._execute(
            "INSERT INTO launcher_usage (key, kind, title, used_at, hits) "
            "VALUES (?, ?, ?, ?, 1) "
            "ON CONFLICT(key) DO UPDATE SET kind = excluded.kind, "
            "title = excluded.title, used_at = excluded.used_at, "
            "hits = launcher_usage.hits + 1",
            (str(key), str(kind or ""), str(title or "")[:200], now_ms()))

    def recent_launcher_usage(self, limit: int = 5) -> list[dict]:
        """按最近使用倒序取记录。"""
        cur = self._execute(
            "SELECT key, kind, title, used_at, hits FROM launcher_usage "
            "ORDER BY used_at DESC LIMIT ?",
            (max(1, int(limit or 5)),))
        return [dict(r) for r in cur.fetchall()]
