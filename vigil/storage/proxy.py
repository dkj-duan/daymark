"""网络抓包域持久化：规则表（proxy_rules）与会话归档表（proxy_sessions）。"""
from __future__ import annotations

import json

from .util import now_ms


def _row_to_rule(row) -> dict:
    try:
        methods = json.loads(row["methods"] or "[]")
    except ValueError:
        methods = []
    try:
        config = json.loads(row["config"] or "{}")
    except ValueError:
        config = {}
    return {
        "id": int(row["id"]),
        "name": row["name"] or "",
        "rule_type": row["rule_type"] or "map_local",
        "enabled": bool(row["enabled"]),
        "match_mode": row["match_mode"] or "wildcard",
        "pattern": row["pattern"] or "",
        "methods": methods if isinstance(methods, list) else [],
        "priority": int(row["priority"] or 0),
        "config": config if isinstance(config, dict) else {},
        "created_at": int(row["created_at"] or 0),
        "updated_at": int(row["updated_at"] or 0),
    }


class ProxyStorageMixin:

    # ---------- 规则 CRUD ----------

    def list_proxy_rules(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM proxy_rules ORDER BY priority DESC, id ASC"
            ).fetchall()
            return [_row_to_rule(r) for r in rows]

    def get_proxy_rule(self, rule_id: int) -> dict | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM proxy_rules WHERE id = ?", (int(rule_id),)
            ).fetchone()
            return _row_to_rule(row) if row else None

    def add_proxy_rule(self, rule: dict) -> dict:
        now = now_ms()
        with self._lock:
            cur = self._db.execute(
                """INSERT INTO proxy_rules
                   (name, rule_type, enabled, match_mode, pattern, methods,
                    priority, config, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(rule.get("name") or "").strip()[:120] or "未命名规则",
                    str(rule.get("rule_type") or "map_local"),
                    1 if rule.get("enabled", True) else 0,
                    str(rule.get("match_mode") or "wildcard"),
                    str(rule.get("pattern") or "").strip(),
                    json.dumps(rule.get("methods") or [], ensure_ascii=False),
                    int(rule.get("priority") or 0),
                    json.dumps(rule.get("config") or {}, ensure_ascii=False),
                    now,
                    now,
                ),
            )
            self._commit()
            rid = int(cur.lastrowid)
        return self.get_proxy_rule(rid) or {}

    def update_proxy_rule(self, rule_id: int, rule: dict) -> dict | None:
        now = now_ms()
        with self._lock:
            cur = self._db.execute(
                """UPDATE proxy_rules
                   SET name = ?, rule_type = ?, enabled = ?, match_mode = ?,
                       pattern = ?, methods = ?, priority = ?, config = ?, updated_at = ?
                   WHERE id = ?""",
                (
                    str(rule.get("name") or "").strip()[:120] or "未命名规则",
                    str(rule.get("rule_type") or "map_local"),
                    1 if rule.get("enabled", True) else 0,
                    str(rule.get("match_mode") or "wildcard"),
                    str(rule.get("pattern") or "").strip(),
                    json.dumps(rule.get("methods") or [], ensure_ascii=False),
                    int(rule.get("priority") or 0),
                    json.dumps(rule.get("config") or {}, ensure_ascii=False),
                    now,
                    int(rule_id),
                ),
            )
            self._commit()
            if cur.rowcount == 0:
                return None
        return self.get_proxy_rule(int(rule_id))

    def toggle_proxy_rule(self, rule_id: int, enabled: bool) -> dict | None:
        now = now_ms()
        with self._lock:
            cur = self._db.execute(
                "UPDATE proxy_rules SET enabled = ?, updated_at = ? WHERE id = ?",
                (1 if enabled else 0, now, int(rule_id)),
            )
            self._commit()
            if cur.rowcount == 0:
                return None
        return self.get_proxy_rule(int(rule_id))

    def delete_proxy_rule(self, rule_id: int) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM proxy_rules WHERE id = ?", (int(rule_id),))
            self._commit()
            return cur.rowcount > 0

    # ---------- 会话归档 ----------

    def list_proxy_sessions(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                """SELECT id, name, note, flow_count, size_bytes, created_at
                   FROM proxy_sessions ORDER BY created_at DESC, id DESC LIMIT 100"""
            ).fetchall()
            return [dict(r) for r in rows]

    def get_proxy_session(self, session_id: int) -> dict | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM proxy_sessions WHERE id = ?", (int(session_id),)
            ).fetchone()
            return dict(row) if row else None

    def save_proxy_session(self, name: str, note: str, flow_count: int, har_json: str) -> dict:
        now = now_ms()
        size_bytes = len(har_json.encode("utf-8"))
        with self._lock:
            cur = self._db.execute(
                """INSERT INTO proxy_sessions (name, note, flow_count, size_bytes, har_json, created_at)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (str(name or "").strip()[:120] or "未命名会话",
                 str(note or "").strip()[:500],
                 int(flow_count or 0),
                 size_bytes,
                 har_json,
                 now),
            )
            self._commit()
            sid = int(cur.lastrowid)
        return {
            "id": sid,
            "name": str(name or "").strip()[:120] or "未命名会话",
            "note": str(note or "").strip()[:500],
            "flow_count": int(flow_count or 0),
            "size_bytes": size_bytes,
            "created_at": now,
        }

    def delete_proxy_session(self, session_id: int) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM proxy_sessions WHERE id = ?", (int(session_id),))
            self._commit()
            return cur.rowcount > 0
