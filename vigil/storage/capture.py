"""屏幕录制历史存储（capture 域 Mixin）。

文件本体落用户选定目录，这里只记元信息（文件名/路径/大小/时长）；
删除记录不动文件（是否删文件由 api 层问过用户再定）。
"""
from __future__ import annotations

import os
import time


class CaptureStorageMixin:

    def add_capture(self, name: str, path: str, size: int,
                    duration_ms: int, mode: str = "") -> dict:
        """录制完成落历史。id = 文件名：同目录同名（-2 后缀兜底）天然唯一。"""
        now = int(time.time() * 1000)
        self._execute(
            "INSERT OR REPLACE INTO captures "
            "(id, name, path, size, duration_ms, mode, created_at, deleted_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
            (name, name, path, int(size or 0), int(duration_ms or 0),
             mode or "", now))
        return self.get_capture(name) or {}

    def get_capture(self, cid: str) -> dict | None:
        return self._fetch_one(
            "SELECT * FROM captures WHERE id = ? AND deleted_at = 0", (cid,))

    def list_captures(self, limit: int = 100) -> list[dict]:
        rows = self._fetch_all(
            "SELECT * FROM captures WHERE deleted_at = 0 "
            "ORDER BY created_at DESC LIMIT ?", (int(limit or 100),))
        out = []
        for r in rows:
            it = dict(r)
            it["exists"] = bool(it.get("path")) and os.path.exists(it["path"])
            out.append(it)
        return out

    def delete_capture(self, cid: str) -> bool:
        cur = self._execute(
            "UPDATE captures SET deleted_at = ? WHERE id = ? AND deleted_at = 0",
            (int(time.time() * 1000), cid))
        return cur.rowcount > 0

    def capture_stats(self) -> dict:
        """录制库总量：列表只取最近 100 条，页头「共 N 个 · 共 X」要走全表。"""
        row = self._fetch_one(
            "SELECT COUNT(*) AS total, COALESCE(SUM(size), 0) AS bytes "
            "FROM captures WHERE deleted_at = 0") or {}
        return {"total": int(row.get("total") or 0),
                "total_bytes": int(row.get("bytes") or 0)}
