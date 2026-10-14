"""屏幕记忆 / 时间追踪 API。

方法定义在 Mixin 上，由 vigil.api.Api 继承。
- 检索与统计是纯查询；帧 JPEG 走 app.py 的二进制分支（/api/memory/frame/<id>.jpg）
- 暂停/清空直接写 memory 设置，采集线程下一轮就能看到
"""
from __future__ import annotations

import datetime
import re

from .common import ApiError, _clamp_int

_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_DAY_MS = 86_400_000


def _q_str(query: dict, key: str, default: str = "") -> str:
    v = (query.get(key) or [default])[0]
    return str(v or default).strip()


def _snippet(text: str, tokens: list, width: int = 90) -> str:
    """围绕首个命中词截取上下文；没命中给开头。"""
    text = " ".join(str(text or "").split())
    if not text:
        return ""
    pos = len(text)
    low = text.lower()
    for t in tokens:
        i = low.find(t.lower())
        if 0 <= i < pos:
            pos = i
    if pos >= len(text):
        return text[:width] + ("…" if len(text) > width else "")
    start = max(0, pos - width // 3)
    end = min(len(text), start + width)
    return ("…" if start > 0 else "") + text[start:end] + ("…" if end < len(text) else "")


class MemoryApiMixin:

    def memory_status(self, match, query, body):
        from .. import memory_tools
        from ..settings_contract import memory_view
        svc = getattr(self.scheduler, "memory", None)
        runtime = svc.status() if svc else {
            "screen_running": False, "activity_running": False, "paused": False,
            "platform_ok": memory_tools.win32_available(), "interval_sec": 120,
            "stats": {"frames": 0, "ocr_done": 0, "events": 0, "last_frame_ts": 0},
            "pending_ocr": 0, "stopped": True,
        }
        try:
            from ..tools import ocr_tools
            ocr_available = ocr_tools.rapid_ocr_available()
        except Exception:
            ocr_available = False
        today = datetime.date.today().strftime("%Y-%m-%d")
        return 200, {
            "config": memory_view(self.storage.get_setting("memory", {})),
            "runtime": runtime,
            "ocr_available": ocr_available,
            "frames": self.storage.frames_stats(),
            "frames_today": self.storage.frames_stats(today)["count"],
        }

    def memory_pause(self, match, query, body):
        """一键暂停/恢复（写设置，采集线程下一轮生效）。"""
        from ..settings_contract import memory_view
        paused = bool(body.get("paused"))
        cfg = memory_view(self.storage.get_setting("memory", {}))
        cfg["paused"] = paused
        self.storage.set_setting("memory", cfg)
        return 200, {"ok": True, "paused": paused}

    def memory_search(self, match, query, body):
        q = _q_str(query, "q")
        days = _clamp_int(_q_str(query, "days", "7") or "7", 0, 365, 7)
        app = _q_str(query, "app")[:120]
        limit = _clamp_int(_q_str(query, "limit", "50") or "50", 1, 200, 50)
        offset = _clamp_int(_q_str(query, "offset", "0") or "0", 0, 100000, 0)
        from ..storage.util import now_ms
        since = now_ms() - days * _DAY_MS if days > 0 else None
        rows, total = self.storage.search_frames(
            q=q, app=app, since_ms=since, limit=limit, offset=offset)
        tokens = [t for t in q.split() if t]
        items = []
        for r in rows:
            body_text = r["text"] or ""
            snippet = _snippet(body_text, tokens) or _snippet(r["title"], tokens, 60)
            items.append({
                "id": r["id"], "ts": r["ts"], "day": r["day"], "app": r["app"],
                "title": r["title"], "has_image": bool(r["file"]),
                "ocr_state": r["ocr_state"],
                "snippet": snippet,
                "text_len": len(body_text),
            })
        return 200, {"total": total, "items": items,
                     "limit": limit, "offset": offset, "q": q}

    def memory_apps(self, match, query, body):
        days = _clamp_int(_q_str(query, "days", "30") or "30", 0, 365, 30)
        from ..storage.util import now_ms
        since = now_ms() - days * _DAY_MS if days > 0 else None
        return 200, {"apps": self.storage.frame_apps(since_ms=since)}

    def memory_frame(self, match, query, body):
        """帧详情（JSON）：完整 OCR 文本 + 元信息。图片本体走 .jpg 二进制路由。"""
        fid = int(match.group(1))
        r = self.storage.get_screen_frame(fid)
        if not r:
            raise ApiError(404, "帧不存在或已清理")
        return 200, {"frame": {
            "id": r["id"], "ts": r["ts"], "day": r["day"], "app": r["app"],
            "title": r["title"], "has_image": bool(r["file"]),
            "ocr_state": r["ocr_state"], "ocr_ms": r["ocr_ms"],
            "text": r["text"][:20000],
        }}

    def memory_activity_day(self, match, query, body):
        from .. import memory_tools
        date = _q_str(query, "date")
        if not _DAY_RE.match(date):
            date = datetime.date.today().strftime("%Y-%m-%d")
        rows = self.storage.activity_day(date)
        agg = memory_tools.aggregate_activity(rows)
        agg["date"] = date
        return 200, agg

    def memory_activity_range(self, match, query, body):
        """近 N 天每日活跃趋势（点日期跳转日视图）。"""
        days = _clamp_int(_q_str(query, "days", "7") or "7", 1, 31, 7)
        end = datetime.date.today()
        start = end - datetime.timedelta(days=days - 1)
        by_day: dict = {}
        for r in self.storage.activity_days_apps(start.strftime("%Y-%m-%d"),
                                                 end.strftime("%Y-%m-%d")):
            d = by_day.setdefault(r["day"], {"seconds": 0, "top_app": "", "top_seconds": 0})
            s = int(r["seconds"] or 0)
            d["seconds"] += s
            # rows 已按天内部 seconds 倒序，第一条就是头名
            if not d["top_app"] and r["app"]:
                d["top_app"], d["top_seconds"] = r["app"], s
        out = []
        cur = start
        while cur <= end:
            key = cur.strftime("%Y-%m-%d")
            d = by_day.get(key) or {"seconds": 0, "top_app": "", "top_seconds": 0}
            out.append({"day": key, "seconds": d["seconds"],
                        "top_app": d["top_app"], "top_seconds": d["top_seconds"]})
            cur += datetime.timedelta(days=1)
        return 200, {"days": out}

    def memory_clear(self, match, query, body):
        """隐私清空：scope = frames / activity / all。"""
        from .. import memory_tools
        scope = str(body.get("scope") or "")
        if scope not in ("frames", "activity", "all"):
            raise ApiError(400, "scope 必须是 frames / activity / all")
        out = memory_tools.clear_all(self.storage, scope)
        return 200, {"ok": True, **out}
