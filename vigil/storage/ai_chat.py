"""全局 AI 对话 SQLite 持久化（会话 + 轮次 + 轻量图片缩略图 + 全站检索）。"""
from __future__ import annotations

import base64
import io
import json
import logging

from .util import now_ms, to_int

log = logging.getLogger("vigil.storage.ai_chat")

MAX_SESSIONS = 80
MAX_TURNS_PER_SESSION = 60
MAX_THUMB_CHARS = 240_000   # 单张持久化缩略图上限 ~180KB base64


def _compact_data_url(data_url: str, *, max_edge: int = 640) -> str:
    """把图片 data URL 压成轻量缩略图，兼顾刷新后可预览与 SQLite 体积控制。"""
    s = str(data_url or "").strip()
    if not s.startswith("data:image/") or "," not in s:
        return ""
    if len(s) <= 85_000:
        return s
    try:
        from PIL import Image
        raw = base64.b64decode(s.split(",", 1)[1])
        with Image.open(io.BytesIO(raw)) as im:
            w, h = im.size
            if max(w, h) > max_edge:
                r = max_edge / float(max(w, h))
                im = im.resize((max(1, int(round(w * r))), max(1, int(round(h * r)))), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            im.convert("RGB").save(buf, format="JPEG", quality=78, optimize=True)
            out = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            return out if len(out) <= MAX_THUMB_CHARS else ""
    except Exception as exc:  # noqa: BLE001
        log.debug("压缩全局 AI 缩略图跳过：%s", exc)
        return s if len(s) <= MAX_THUMB_CHARS else ""


def _sanitize_previews(raw_previews) -> list[dict]:
    out: list[dict] = []
    if not isinstance(raw_previews, list):
        return out
    for it in raw_previews[:4]:
        if not isinstance(it, dict):
            continue
        url = _compact_data_url(it.get("data_url") or "")
        if not url:
            continue
        out.append({
            "name": str(it.get("name") or "图片")[:120],
            "data_url": url,
            "ocr_text": str(it.get("ocr_text") or "")[:2000],
            "width": int(it.get("width") or 0),
            "height": int(it.get("height") or 0),
        })
    return out


def _jloads(raw: str, default):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return default


class AiChatStorageMixin:
    def list_global_chat_sessions(self, *, limit: int = MAX_SESSIONS) -> list[dict]:
        lim = max(1, min(MAX_SESSIONS, int(limit or MAX_SESSIONS)))
        with self._lock:
            srows = self._db.execute(
                "SELECT id, title, pinned, created_at, updated_at "
                "FROM global_chat_sessions "
                "ORDER BY pinned DESC, updated_at DESC LIMIT ?",
                (lim,),
            ).fetchall()
            if not srows:
                return []
            sids = [r["id"] for r in srows]
            placeholders = ",".join("?" for _ in sids)
            mrows = self._db.execute(
                f"SELECT id, session_id, seq, question, answer, reasoning, meta_json, created_at "
                f"FROM global_chat_messages WHERE session_id IN ({placeholders}) "
                f"ORDER BY seq ASC, created_at ASC",
                sids,
            ).fetchall()
        by_sid: dict[str, list[dict]] = {sid: [] for sid in sids}
        for r in mrows:
            meta = _jloads(r["meta_json"], {})
            if not isinstance(meta, dict):
                meta = {}
            by_sid.setdefault(r["session_id"], []).append({
                "id": r["id"],
                "question": r["question"] or "",
                "answer": r["answer"] or "",
                "reasoning": r["reasoning"] or "",
                "at": to_int(r["created_at"], now_ms()),
                "localOnly": bool(meta.get("localOnly")),
                "useHistory": meta.get("useHistory", True) is not False,
                "pageDocLabel": str(meta.get("pageDocLabel") or ""),
                "attachmentNames": meta.get("attachmentNames") if isinstance(meta.get("attachmentNames"), list) else [],
                "attachmentPreviews": meta.get("attachmentPreviews") if isinstance(meta.get("attachmentPreviews"), list) else [],
                "citations": meta.get("citations") if isinstance(meta.get("citations"), list) else [],
                "sourceChecked": bool(meta.get("sourceChecked")),
                "legacySources": bool(meta.get("legacySources")),
                "events": meta.get("events") if isinstance(meta.get("events"), list) else [],
                "proposals": meta.get("proposals") if isinstance(meta.get("proposals"), list) else [],
                "proposalState": meta.get("proposalState") if isinstance(meta.get("proposalState"), dict) else None,
                "totalScanned": int(meta.get("totalScanned") or 0),
                "totalMatched": int(meta.get("totalMatched") or 0),
                "noAiKey": bool(meta.get("noAiKey")),
                "error": str(meta.get("error") or ""),
                "model": str(meta.get("model") or ""),
                "loading": False,
                "streaming": False,
            })
        return [
            {
                "id": r["id"],
                "title": r["title"] or "新对话",
                "pinned": bool(r["pinned"]),
                "createdAt": to_int(r["created_at"], now_ms()),
                "updatedAt": to_int(r["updated_at"], now_ms()),
                "turns": by_sid.get(r["id"], []),
            }
            for r in srows
        ]

    def upsert_global_chat_session(self, session: dict) -> dict:
        if not isinstance(session, dict):
            raise ValueError("会话数据无效")
        sid = str(session.get("id") or "").strip()[:80]
        if not sid:
            raise ValueError("缺少会话 id")
        title = str(session.get("title") or "新对话").strip()[:120] or "新对话"
        pinned = 1 if session.get("pinned") else 0
        now = now_ms()
        created_at = to_int(session.get("createdAt") or session.get("created_at"), now)
        updated_at = to_int(session.get("updatedAt") or session.get("updated_at"), now)
        raw_turns = session.get("turns") if isinstance(session.get("turns"), list) else []
        turns = raw_turns[-MAX_TURNS_PER_SESSION:]

        with self._lock, self.transaction():
            self._db.execute(
                "INSERT INTO global_chat_sessions (id, title, pinned, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "title=excluded.title, pinned=excluded.pinned, updated_at=excluded.updated_at",
                (sid, title, pinned, created_at, updated_at),
            )
            self._db.execute("DELETE FROM global_chat_messages WHERE session_id=?", (sid,))
            for seq, t in enumerate(turns):
                if not isinstance(t, dict):
                    continue
                tid = str(t.get("id") or f"{sid}-{seq}")[:80]
                question = str(t.get("question") or "")[:12000]
                answer = str(t.get("answer") or "")[:60000]
                reasoning = str(t.get("reasoning") or "")[:20000]
                t_at = to_int(t.get("at") or t.get("created_at"), updated_at)
                meta = {
                    "localOnly": bool(t.get("localOnly")),
                    "useHistory": t.get("useHistory", True) is not False,
                    "pageDocLabel": str(t.get("pageDocLabel") or "")[:160],
                    "attachmentNames": [str(x)[:160] for x in (t.get("attachmentNames") or [])[:4]],
                    "attachmentPreviews": _sanitize_previews(t.get("attachmentPreviews")),
                    "citations": (t.get("citations") or [])[:20],
                    "sourceChecked": bool(t.get("sourceChecked")),
                    "legacySources": bool(t.get("legacySources")),
                    "events": (t.get("events") or [])[:20],
                    "proposals": (t.get("proposals") or [])[:20],
                    "proposalState": t.get("proposalState") if isinstance(t.get("proposalState"), dict) else None,
                    "totalScanned": int(t.get("totalScanned") or 0),
                    "totalMatched": int(t.get("totalMatched") or 0),
                    "noAiKey": bool(t.get("noAiKey")),
                    "error": str(t.get("error") or "")[:1000],
                    "model": str(t.get("model") or "")[:100],
                }
                self._db.execute(
                    "INSERT INTO global_chat_messages "
                    "(id, session_id, seq, question, answer, reasoning, meta_json, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (tid, sid, seq, question, answer, reasoning,
                     json.dumps(meta, ensure_ascii=False), t_at),
                )
            # 控制总会话上限，按未置顶最旧淘汰。schema 里声明了 ON DELETE CASCADE，
            # 但连接从没开 PRAGMA foreign_keys（SQLite 默认关），级联不会触发——
            # 必须先删消息，否则每淘汰一个会话就留一整套孤儿消息（含缩略图）
            evicted = (
                "  SELECT id FROM global_chat_sessions "
                "  ORDER BY pinned DESC, updated_at DESC LIMIT -1 OFFSET ?"
            )
            self._db.execute(
                "DELETE FROM global_chat_messages WHERE session_id IN (" + evicted + ")",
                (MAX_SESSIONS,),
            )
            self._db.execute(
                "DELETE FROM global_chat_sessions WHERE id IN (" + evicted + ")",
                (MAX_SESSIONS,),
            )
        return {"id": sid, "title": title, "pinned": bool(pinned), "turns": len(turns)}

    def delete_global_chat_session(self, session_id: str) -> bool:
        sid = str(session_id or "").strip()
        if not sid:
            return False
        with self._lock, self.transaction():
            self._db.execute("DELETE FROM global_chat_messages WHERE session_id=?", (sid,))
            cur = self._db.execute("DELETE FROM global_chat_sessions WHERE id=?", (sid,))
            return cur.rowcount > 0

    def import_global_chat_sessions(self, sessions: list[dict]) -> int:
        """从旧版 localStorage 一次性无感迁移会话（已存在的 session id 自动跳过）。"""
        if not isinstance(sessions, list):
            return 0
        with self._lock:
            existing = {
                r["id"] for r in self._db.execute("SELECT id FROM global_chat_sessions").fetchall()
            }
        imported = 0
        for s in sessions[:MAX_SESSIONS]:
            if not isinstance(s, dict):
                continue
            sid = str(s.get("id") or "").strip()
            turns = s.get("turns") if isinstance(s.get("turns"), list) else []
            if not sid or sid in existing or not turns:
                continue
            self.upsert_global_chat_session(s)
            existing.add(sid)
            imported += 1
        return imported

    def search_global_chat(self, q: str, *, limit: int = 5) -> list[dict]:
        kw = str(q or "").strip()
        if not kw:
            return []
        esc = kw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pat = f"%{esc}%"
        lim = max(1, min(20, int(limit or 5)))
        with self._lock:
            rows = self._db.execute(
                "SELECT s.id AS session_id, s.title, s.updated_at, "
                "       m.question, m.answer, m.created_at AS msg_at "
                "FROM global_chat_sessions s "
                "LEFT JOIN global_chat_messages m ON m.session_id = s.id "
                "WHERE s.title LIKE ? ESCAPE '\\' "
                "   OR m.question LIKE ? ESCAPE '\\' "
                "   OR m.answer LIKE ? ESCAPE '\\' "
                "ORDER BY s.updated_at DESC, m.seq DESC "
                "LIMIT ?",
                (pat, pat, pat, lim * 4),
            ).fetchall()
        seen: set[str] = set()
        out: list[dict] = []
        for r in rows:
            sid = r["session_id"]
            if sid in seen:
                continue
            seen.add(sid)
            out.append({
                "id": sid,
                "title": r["title"] or "新对话",
                "question": (r["question"] or "")[:160],
                "answer_excerpt": (r["answer"] or "")[:220],
                "updated_at": to_int(r["updated_at"], 0),
            })
            if len(out) >= lim:
                break
        return out
