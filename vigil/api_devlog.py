"""开发日志。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import traceback

from .api_common import (
    ApiError,
    MONITOR_TYPES,
    HTTP_METHODS,
    RANGES,
    SESSION_TTL_MS,
    SEVERITY as _SEVERITY,
    _clamp,
    _clamp_int,
)
from .checker import check, parse_headers, split_host_port
from .storage import now_ms


class DevlogApiMixin:

    # ---------- 开发日志 ----------

    DEVLOG_MAX_CHARS = 200_000

    def devlog_get(self, match, query, body):
        import datetime as _dt
        day = self._day_of(query)
        return 200, {"day": day, "entry": self.storage.get_devlog(day),
                     "today": _dt.date.today().strftime("%Y-%m-%d")}

    def devlog_list(self, match, query, body):
        start_day = (query.get("start_day") or [""])[0] or None
        end_day = (query.get("end_day") or [""])[0] or None
        for name, v in (("start_day", start_day), ("end_day", end_day)):
            if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                raise ApiError(400, f"{name} 格式应为 YYYY-MM-DD")
        page = _clamp_int((query.get("page") or [1])[0], 1, 10000, 1)
        page_size = _clamp_int((query.get("page_size") or [20])[0], 1, 200, 20)
        rows = self.storage.list_devlogs(
            start_day=start_day, end_day=end_day,
            q=(query.get("q") or [""])[0] or None,
            has_content=bool((query.get("has_content") or [""])[0] == "1"),
            limit=page_size, offset=(page - 1) * page_size)
        return 200, {"entries": rows, "page": page, "page_size": page_size}

    def devlog_month(self, match, query, body):
        month = (query.get("month") or [""])[0].strip()
        if not re.fullmatch(r"\d{4}-\d{2}", month):
            raise ApiError(400, "month 格式应为 YYYY-MM")
        return 200, {"month": month, "days": self.storage.devlog_month_days(month)}

    def devlog_save(self, match, query, body):
        from . import devlog as devlog_mod
        day = self._day_of(None, body)
        content = body.get("content")
        if content is not None:
            content = str(content)
            if len(content) > self.DEVLOG_MAX_CHARS:
                raise ApiError(400, "日志内容过长，请拆分或精简")
        title = body.get("title")
        if title is not None:
            title = str(title).strip()[:120] or devlog_mod.day_title(day)
        source = body.get("source")
        row = self.storage.save_devlog(
            day, title=title, content=content,
            source=source if source in ("manual", "auto") else None)
        return 200, {"entry": row}

    def devlog_auto(self, match, query, body):
        from . import devlog as devlog_mod
        day = self._day_of(None, body)
        exist = self.storage.get_devlog(day)
        if exist and (exist.get("content") or "").strip() and not body.get("overwrite"):
            raise ApiError(409, "这一天已有日志内容，确认后被自动总结覆盖")
        use_llm = body.get("use_llm")
        # preview：先出稿不落库，前端 Diff 确认后再 POST /api/devlog 保存
        preview = bool(body.get("preview"))
        res = devlog_mod.generate(self.storage, day,
                                  use_llm=None if use_llm is None else bool(use_llm),
                                  save=not preview)
        return 200, {"entry": self.storage.get_devlog(day),
                     "md": res["md"], "template_md": res["template_md"],
                     "source": res["source"], "preview": preview,
                     "title": res["title"], "llm_error": res["llm_error"]}

    def devlog_delete(self, match, query, body):
        if not self.storage.delete_devlog(int(match.group(1))):
            raise ApiError(404, "日志不存在")
        return 200, {"ok": True}

    # ---------- 首页聚合 / 全局搜索 ----------
