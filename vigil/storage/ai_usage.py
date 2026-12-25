"""全站 AI 调用用量统计存储 Mixin。"""
from __future__ import annotations

from .util import now_ms

SCENE_LABELS = {
    "report": "周期报告",
    "devlog": "开发日志",
    "notes": "笔记助手",
    "ssh": "SSH 运维",
    "github": "GitHub 仓库",
    "inbox": "统一收件箱",
    "auto": "自动化编排",
    "translate": "翻译与 OCR",
    "files": "文件重命名",
    "git": "Git 总结",
    "proxy": "抓包诊断",
    "general": "其他场景",
}


class AiUsageStorageMixin:
    def log_ai_usage(
        self,
        *,
        scene: str = "",
        model: str = "",
        ok: bool = True,
        ms: int = 0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        total_tokens: int = 0,
        estimated: bool = False,
        error: str = "",
    ) -> None:
        sc = str(scene or "general").strip().lower()[:32] or "general"
        md = str(model or "").strip()[:120]
        pt = max(0, int(prompt_tokens or 0))
        ct = max(0, int(completion_tokens or 0))
        tt = max(0, int(total_tokens or (pt + ct)))
        dur = max(0, int(ms or 0))
        err = str(error or "").strip()[:240]
        ts = now_ms()
        with self._lock:
            self._db.execute(
                "INSERT INTO ai_usage "
                "(ts, scene, model, ok, ms, prompt_tokens, completion_tokens, total_tokens, estimated, error) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (ts, sc, md, 1 if ok else 0, dur, pt, ct, tt, 1 if estimated else 0, err),
            )
            self._commit()

    def ai_usage_summary(self, days: int = 30) -> dict:
        days = max(1, min(365, int(days or 30)))
        since = now_ms() - days * 86_400_000
        with self._lock:
            tot = self._db.execute(
                "SELECT COUNT(*) AS calls, "
                "SUM(CASE WHEN ok=1 THEN 1 ELSE 0 END) AS ok_calls, "
                "AVG(CASE WHEN ms>0 THEN ms END) AS avg_ms, "
                "COALESCE(SUM(prompt_tokens), 0) AS pt, "
                "COALESCE(SUM(completion_tokens), 0) AS ct, "
                "COALESCE(SUM(total_tokens), 0) AS tt "
                "FROM ai_usage WHERE ts >= ?",
                (since,),
            ).fetchone()
            scene_rows = self._db.execute(
                "SELECT scene, COUNT(*) AS calls, "
                "SUM(CASE WHEN ok=1 THEN 1 ELSE 0 END) AS ok_calls, "
                "AVG(CASE WHEN ms>0 THEN ms END) AS avg_ms, "
                "COALESCE(SUM(total_tokens), 0) AS tt "
                "FROM ai_usage WHERE ts >= ? "
                "GROUP BY scene ORDER BY calls DESC, tt DESC",
                (since,),
            ).fetchall()
            model_rows = self._db.execute(
                "SELECT model, COUNT(*) AS calls, "
                "SUM(CASE WHEN ok=1 THEN 1 ELSE 0 END) AS ok_calls, "
                "AVG(CASE WHEN ms>0 THEN ms END) AS avg_ms, "
                "COALESCE(SUM(total_tokens), 0) AS tt "
                "FROM ai_usage WHERE ts >= ? AND model != '' "
                "GROUP BY model ORDER BY calls DESC, tt DESC LIMIT 12",
                (since,),
            ).fetchall()
            recent_rows = self._db.execute(
                "SELECT id, ts, scene, model, ok, ms, total_tokens, estimated, error "
                "FROM ai_usage WHERE ts >= ? ORDER BY ts DESC LIMIT 20",
                (since,),
            ).fetchall()

        calls = int(tot["calls"] or 0) if tot else 0
        ok_calls = int(tot["ok_calls"] or 0) if tot else 0
        return {
            "days": days,
            "total_calls": calls,
            "ok_calls": ok_calls,
            "fail_calls": max(0, calls - ok_calls),
            "success_rate": round(ok_calls * 100.0 / calls, 1) if calls > 0 else 100.0,
            "avg_ms": int(round(tot["avg_ms"] or 0)) if tot else 0,
            "prompt_tokens": int(tot["pt"] or 0) if tot else 0,
            "completion_tokens": int(tot["ct"] or 0) if tot else 0,
            "total_tokens": int(tot["tt"] or 0) if tot else 0,
            "by_scene": [
                {
                    "scene": r["scene"],
                    "label": SCENE_LABELS.get(r["scene"], r["scene"]),
                    "calls": int(r["calls"] or 0),
                    "ok_calls": int(r["ok_calls"] or 0),
                    "avg_ms": int(round(r["avg_ms"] or 0)),
                    "total_tokens": int(r["tt"] or 0),
                }
                for r in scene_rows
            ],
            "by_model": [
                {
                    "model": r["model"],
                    "calls": int(r["calls"] or 0),
                    "ok_calls": int(r["ok_calls"] or 0),
                    "avg_ms": int(round(r["avg_ms"] or 0)),
                    "total_tokens": int(r["tt"] or 0),
                }
                for r in model_rows
            ],
            "recent": [
                {
                    "id": r["id"],
                    "ts": r["ts"],
                    "scene": r["scene"],
                    "scene_label": SCENE_LABELS.get(r["scene"], r["scene"]),
                    "model": r["model"],
                    "ok": bool(r["ok"]),
                    "ms": int(r["ms"] or 0),
                    "total_tokens": int(r["total_tokens"] or 0),
                    "estimated": bool(r["estimated"]),
                    "error": r["error"] or "",
                }
                for r in recent_rows
            ],
        }

    def clear_ai_usage(self) -> int:
        with self._lock:
            cur = self._db.execute("DELETE FROM ai_usage")
            self._commit()
            return int(cur.rowcount or 0)
