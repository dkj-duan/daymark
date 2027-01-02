"""开发日志。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import re

from .common import (
    ApiError,
    _clamp_int,
)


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
        from .. import devlog as devlog_mod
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
        with self.storage.transaction():
            row = self.storage.save_devlog(
                day, title=title, content=content,
                source=source if source in ("manual", "auto") else None)
            if content is not None and content.strip():
                self.storage.save_report("daily", day, content.strip())
        return 200, {"entry": row}

    def devlog_auto(self, match, query, body):
        from .. import devlog as devlog_mod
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

    def devlog_missing(self, match, query, body):
        """扫描指定日期区间内缺少开发日志的日期及每日素材统计。"""
        from .. import devlog as devlog_mod
        start_day = (query.get("start_day") or [""])[0].strip() or None
        end_day = (query.get("end_day") or [""])[0].strip() or None
        for name, v in (("start_day", start_day), ("end_day", end_day)):
            if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                raise ApiError(400, f"{name} 格式应为 YYYY-MM-DD")
        include_empty = (query.get("include_empty") or [""])[0] in ("1", "true", "yes")
        try:
            data = devlog_mod.scan_missing_days(
                self.storage, start_day=start_day, end_day=end_day,
                include_empty=include_empty,
            )
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        return 200, data

    def devlog_backfill_start(self, match, query, body):
        """启动开发日志后台批量补写任务（不覆盖已有日志）。"""
        from .. import devlog as devlog_mod
        body = body or {}
        days = body.get("days")
        if not isinstance(days, list):
            raise ApiError(400, "days 参数应为日期数组")
        use_llm = body.get("use_llm")
        try:
            job_id = devlog_mod.start_backfill_job(
                self.storage, days,
                use_llm=None if use_llm is None else bool(use_llm),
            )
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        return 200, {"ok": True, "job_id": job_id}

    def devlog_backfill_status(self, match, query, body):
        from .. import devlog as devlog_mod
        job_id = str((query.get("job") or [""])[0] or "").strip()
        job = devlog_mod.get_backfill_job(job_id)
        if not job:
            raise ApiError(404, "补写任务不存在或已过期")
        return 200, {"ok": True, **job}

    def devlog_backfill_cancel(self, match, query, body):
        from .. import devlog as devlog_mod
        job_id = str((body or {}).get("job_id") or "").strip()
        return 200, {"ok": devlog_mod.cancel_backfill_job(job_id)}

    # ---------- 首页聚合 / 全局搜索 ----------
