"""SSH 主机连接配置与快捷命令的存储（Storage Mixin）。

表：
- ssh_hosts   保存的连接（名称/主机/端口/用户/认证方式/凭据）。
              密码与私钥口令只落库，任何 API 输出都不回传明文（只给 has_*）。
- ssh_snips   快捷命令片段（name + command），点击即发送到当前终端。

删除主机为硬删；无 FTS 需求（条目量小，LIKE 足够）。
"""
from __future__ import annotations

import time

from .. import secrets


def _now_ms() -> int:
    return int(time.time() * 1000)


class SshStorageMixin:

    # ---------- 主机连接 ----------

    def add_ssh_host(self, name: str, host: str, port: int, username: str,
                     auth_type: str, password: str = "", key_path: str = "",
                     key_passphrase: str = "", group_name: str = "",
                     env_tag: str = "", jump_host_id: int = 0,
                     vault_item_id: str = "") -> int:
        from ..ssh_config import normalize_env_tag
        cur = self._execute(
            "INSERT INTO ssh_hosts (name, host, port, username, auth_type, password, "
            "key_path, key_passphrase, group_name, env_tag, jump_host_id, vault_item_id, created_at, last_connected_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
            (name[:100], host[:255], int(port), username[:120], auth_type,
             secrets.protect(str(password or "")), key_path[:500],
             secrets.protect(str(key_passphrase or "")),
             str(group_name or "")[:60], normalize_env_tag(env_tag),
             max(0, int(jump_host_id or 0)), str(vault_item_id or "").strip()[:64], _now_ms()))
        return int(cur.lastrowid)

    def update_ssh_host(self, hid: int, fields: dict) -> bool:
        """按需更新；password/key_passphrase 传 None 表示保持不变。"""
        from ..ssh_config import normalize_env_tag
        allowed = {"name", "host", "port", "username", "auth_type",
                   "key_path", "host_key", "group_name", "os",
                   "env_tag", "jump_host_id", "vault_item_id"}
        sets, args = [], []
        for k in allowed:
            if k in fields:
                sets.append(f"{k} = ?")
                if k == "env_tag":
                    args.append(normalize_env_tag(fields[k]))
                elif k == "jump_host_id":
                    args.append(max(0, int(fields[k] or 0)))
                elif k == "vault_item_id":
                    args.append(str(fields[k] or "").strip()[:64])
                else:
                    args.append(fields[k])
        for k in ("password", "key_passphrase"):
            if fields.get(k) is not None:
                sets.append(f"{k} = ?")
                # 空串＝用户主动清除，不加密；非空一律 DPAPI
                args.append(secrets.protect(str(fields[k])))
        if not sets:
            return False
        cur = self._execute(
            f"UPDATE ssh_hosts SET {', '.join(sets)} WHERE id = ?",
            (*args, int(hid)))
        return cur.rowcount > 0

    def touch_ssh_host(self, hid: int) -> None:
        self._execute("UPDATE ssh_hosts SET last_connected_at = ? WHERE id = ?",
                      (_now_ms(), int(hid)))

    def list_ssh_hosts(self) -> list[dict]:
        """列表输出：绝不回传 password / key_passphrase 明文。"""
        rows = self._fetch_all(
            "SELECT id, name, host, port, username, auth_type, "
            "length(password) AS pw_len, key_path, "
            "length(key_passphrase) AS kp_len, group_name, os, "
            "env_tag, jump_host_id, vault_item_id, created_at, last_connected_at "
            "FROM ssh_hosts ORDER BY last_connected_at DESC, id DESC")
        return [{
            "id": r["id"], "name": r["name"], "host": r["host"],
            "port": r["port"], "username": r["username"],
            "auth_type": r["auth_type"],
            "has_password": bool(r["pw_len"]),
            "key_path": r["key_path"],
            "has_key_passphrase": bool(r["kp_len"]),
            "group_name": r["group_name"],
            "os": r["os"],
            "env_tag": r["env_tag"] or "",
            "jump_host_id": int(r["jump_host_id"] or 0),
            "vault_item_id": r["vault_item_id"] or "",
            "created_at": r["created_at"],
            "last_connected_at": r["last_connected_at"],
        } for r in rows]

    def get_ssh_host(self, hid: int) -> dict | None:
        row = self._fetch_one(
            "SELECT id, name, host, port, username, auth_type, password, "
            "key_path, key_passphrase, host_key, group_name, os, "
            "env_tag, jump_host_id, vault_item_id "
            "FROM ssh_hosts WHERE id = ?",
            (int(hid),))
        if not row:
            return None
        return {"id": row["id"], "name": row["name"], "host": row["host"],
                "port": row["port"], "username": row["username"],
                "auth_type": row["auth_type"],
                "password": secrets.unprotect(row["password"] or ""),
                "key_path": row["key_path"],
                "key_passphrase": secrets.unprotect(row["key_passphrase"] or ""),
                "host_key": row["host_key"],
                "group_name": row["group_name"],
                "os": row["os"],
                "env_tag": row["env_tag"] or "",
                "jump_host_id": int(row["jump_host_id"] or 0),
                "vault_item_id": row["vault_item_id"] or ""}

    def list_ssh_vault_refs(self) -> dict[str, list[dict]]:
        """返回 vault_item_id -> [{id, name, host, env_tag}]，供密码库安全体检标注 SSH 联动风险。"""
        rows = self._fetch_all(
            "SELECT id, name, host, env_tag, vault_item_id FROM ssh_hosts "
            "WHERE vault_item_id != '' ORDER BY id")
        out: dict[str, list[dict]] = {}
        for r in rows:
            vid = str(r["vault_item_id"] or "").strip()
            if vid:
                out.setdefault(vid, []).append({
                    "id": int(r["id"]),
                    "name": r["name"] or r["host"],
                    "host": r["host"],
                    "env_tag": r["env_tag"] or "",
                })
        return out

    def delete_ssh_host(self, hid: int) -> bool:
        cur = self._execute("DELETE FROM ssh_hosts WHERE id = ?", (int(hid),))
        return cur.rowcount > 0

    # ---------- 快捷命令片段 ----------

    def list_ssh_snips(self) -> list[dict]:
        return self._fetch_all(
            "SELECT id, name, command, sort FROM ssh_snips ORDER BY sort, id")

    def add_ssh_snip(self, name: str, command: str, sort: int = 0) -> int:
        cur = self._execute(
            "INSERT INTO ssh_snips (name, command, sort) VALUES (?, ?, ?)",
            (name[:100], str(command or "")[:2000], int(sort)))
        return int(cur.lastrowid)

    def update_ssh_snip(self, sid: int, name: str, command: str) -> bool:
        cur = self._execute(
            "UPDATE ssh_snips SET name = ?, command = ? WHERE id = ?",
            (name[:100], str(command or "")[:2000], int(sid)))
        return cur.rowcount > 0

    def delete_ssh_snip(self, sid: int) -> bool:
        cur = self._execute("DELETE FROM ssh_snips WHERE id = ?", (int(sid),))
        return cur.rowcount > 0

    # ---------- AI 聊天存档 ----------

    AI_SESSION_LIMIT = 20    # 每主机保留的会话数（超限删最旧）
    AI_MESSAGE_LIMIT = 200   # 每会话保留的消息数（超限删最旧）

    def add_ssh_ai_session(self, host_key: str, host_label: str,
                           title: str) -> int:
        now = _now_ms()
        hk = str(host_key or "")
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO ssh_ai_sessions "
                "(host_key, host_label, title, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (hk, str(host_label or "")[:200], str(title or "")[:60],
                 now, now))
            sid = int(cur.lastrowid)
            # 限流：同主机保留最近 20 个（同一毫秒创建靠 id DESC 定序）。
            # 连接未开 foreign_keys，删会话必须手动删消息。
            old = self._db.execute(
                "SELECT id FROM ssh_ai_sessions WHERE host_key = ? "
                "ORDER BY updated_at DESC, id DESC LIMIT -1 OFFSET ?",
                (hk, self.AI_SESSION_LIMIT)).fetchall()
            for r in old:
                self._db.execute(
                    "DELETE FROM ssh_ai_messages WHERE session_id = ?",
                    (r["id"],))
                self._db.execute(
                    "DELETE FROM ssh_ai_sessions WHERE id = ?", (r["id"],))
            self._commit()
        return sid

    def append_ssh_ai_message(self, session_id: int, role: str, content: str,
                              reasoning: str = "",
                              error: bool = False) -> int:
        """追加消息并顶起会话 updated_at；会话不存在（已被限流删除）时
        返回 0、不写入。"""
        now = _now_ms()
        sid = int(session_id)
        with self._lock:
            # 会话可能已被 20 会话限流删掉：不写孤儿消息，返回 0。
            exists = self._db.execute(
                "SELECT 1 FROM ssh_ai_sessions WHERE id = ?",
                (sid,)).fetchone()
            if not exists:
                return 0
            cur = self._db.execute(
                "INSERT INTO ssh_ai_messages "
                "(session_id, role, content, reasoning, error, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (sid, str(role or "user"),
                 str(content or "")[:20000], str(reasoning or "")[:8000],
                 1 if error else 0, now))
            self._db.execute(
                "UPDATE ssh_ai_sessions SET updated_at = ? WHERE id = ?",
                (now, sid))
            self._db.execute(
                "DELETE FROM ssh_ai_messages WHERE session_id = ? AND id NOT "
                "IN (SELECT id FROM ssh_ai_messages WHERE session_id = ? "
                "ORDER BY id DESC LIMIT ?)",
                (sid, sid, self.AI_MESSAGE_LIMIT))
            self._commit()
        return int(cur.lastrowid)

    def get_ssh_ai_session(self, session_id: int) -> dict | None:
        return self._fetch_one(
            "SELECT id, host_key, host_label, title, created_at, updated_at "
            "FROM ssh_ai_sessions WHERE id = ?", (int(session_id),))

    def list_ssh_ai_sessions(self, host_key: str) -> list[dict]:
        rows = self._fetch_all(
            "SELECT id, host_label, title, created_at, updated_at "
            "FROM ssh_ai_sessions WHERE host_key = ? "
            "ORDER BY updated_at DESC, id DESC LIMIT ?",
            (str(host_key or ""), self.AI_SESSION_LIMIT))
        return [dict(r) for r in rows]

    def get_ssh_ai_messages(self, session_id: int) -> list[dict]:
        rows = self._fetch_all(
            "SELECT id, role, content, reasoning, error, created_at "
            "FROM ssh_ai_messages WHERE session_id = ? ORDER BY id",
            (int(session_id),))
        return [{"id": r["id"], "role": r["role"], "content": r["content"],
                 "reasoning": r["reasoning"], "error": bool(r["error"]),
                 "created_at": r["created_at"]} for r in rows]

    def delete_ssh_ai_session(self, session_id: int) -> bool:
        with self._lock:
            cur = self._db.execute(
                "DELETE FROM ssh_ai_sessions WHERE id = ?", (int(session_id),))
            self._db.execute(
                "DELETE FROM ssh_ai_messages WHERE session_id = ?",
                (int(session_id),))
            self._commit()
        return cur.rowcount > 0

    def set_ssh_host_os(self, hid: int, os_name: str) -> None:
        self._execute("UPDATE ssh_hosts SET os = ? WHERE id = ?",
                      (str(os_name or "")[:40], int(hid)))

    # ---------- SSH AI 记忆（主机画像 / 全局回答偏好） ----------

    def add_ssh_ai_memory(self, scope: str, content: str) -> int:
        now = _now_ms()
        cur = self._execute(
            "INSERT INTO ssh_ai_memory (scope, content, created_at, updated_at) "
            "VALUES (?, ?, ?, ?)",
            (str(scope or "*"), str(content or "").strip()[:2000], now, now))
        return int(cur.lastrowid)

    def update_ssh_ai_memory(self, mid: int, content: str) -> bool:
        with self._lock:
            cur = self._db.execute(
                "UPDATE ssh_ai_memory SET content = ?, updated_at = ? "
                "WHERE id = ?",
                (str(content or "").strip()[:2000], _now_ms(), int(mid)))
            self._commit()
        return cur.rowcount > 0

    def list_ssh_ai_memory(self, scope: str) -> list[dict]:
        rows = self._fetch_all(
            "SELECT id, scope, content, updated_at FROM ssh_ai_memory "
            "WHERE scope = ? ORDER BY updated_at DESC LIMIT 50",
            (str(scope or "*"),))
        return [dict(r) for r in rows]

    def list_ssh_ai_memory_all(self) -> list[dict]:
        """主机画像 + 全局偏好一起取（问答时注入 system 用）。"""
        rows = self._fetch_all(
            "SELECT id, scope, content FROM ssh_ai_memory "
            "ORDER BY scope, updated_at DESC LIMIT 100")
        return [dict(r) for r in rows]

    def delete_ssh_ai_memory(self, mid: int) -> bool:
        with self._lock:
            cur = self._db.execute(
                "DELETE FROM ssh_ai_memory WHERE id = ?", (int(mid),))
            self._commit()
        return cur.rowcount > 0

    # ---------- 端口转发配置 ----------

    def add_ssh_forward(self, host_key: str, name: str, listen_port: int,
                        remote_host: str, remote_port: int,
                        direction: str = "L", public: int = 0) -> int:
        cur = self._execute(
            "INSERT INTO ssh_forwards "
            "(host_key, name, direction, public, listen_port, remote_host, "
            "remote_port, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (str(host_key or ""), str(name or "")[:60],
             "R" if str(direction).upper() == "R" else "L",
             1 if public else 0, int(listen_port),
             str(remote_host or "")[:255], int(remote_port), _now_ms()))
        return int(cur.lastrowid)

    def update_ssh_forward(self, fid: int, fields: dict) -> bool:
        allowed = {"name", "direction", "public", "listen_port",
                   "remote_host", "remote_port"}
        sets, args = [], []
        for k in allowed:
            if k in fields:
                sets.append(f"{k} = ?")
                args.append(fields[k])
        if not sets:
            return False
        cur = self._execute(
            f"UPDATE ssh_forwards SET {', '.join(sets)} WHERE id = ?",
            (*args, int(fid)))
        return cur.rowcount > 0

    def get_ssh_forward(self, fid: int) -> dict | None:
        return self._fetch_one(
            "SELECT id, host_key, name, direction, public, listen_port, "
            "remote_host, remote_port, created_at "
            "FROM ssh_forwards WHERE id = ?", (int(fid),))

    def list_ssh_forwards(self, host_key: str) -> list[dict]:
        return [dict(r) for r in self._fetch_all(
            "SELECT id, host_key, name, direction, public, listen_port, "
            "remote_host, remote_port, created_at FROM ssh_forwards "
            "WHERE host_key = ? ORDER BY id", (str(host_key or ""),))]

    def delete_ssh_forward(self, fid: int) -> bool:
        cur = self._execute("DELETE FROM ssh_forwards WHERE id = ?", (int(fid),))
        return cur.rowcount > 0

    # ---------- 批量巡检历史记录 ----------

    def add_ssh_inspect_run(self, source: str, report: dict, summary: str = "") -> int:
        import json as _json
        r = report or {}
        counts = r.get("counts") or {}
        now = _now_ms()
        payload = _json.dumps(r, ensure_ascii=False)
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO ssh_inspect_runs "
                "(source, preset, preset_label, total, ok_count, warn_count, crit_count, "
                "err_count, elapsed_ms, summary, payload, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (str(source or "manual")[:24],
                 str(r.get("preset") or "health")[:40],
                 str(r.get("preset_label") or "")[:80],
                 int(r.get("total") or 0),
                 int(r.get("ok_count", counts.get("ok", 0)) or 0),
                 int(r.get("warn_count", counts.get("warn", 0)) or 0),
                 int(r.get("crit_count", counts.get("crit", 0)) or 0),
                 int(r.get("err_count", counts.get("error", 0)) or 0),
                 int(r.get("elapsed_ms") or 0),
                 str(summary or "")[:300],
                 payload,
                 now))
            rid = int(cur.lastrowid)
            # 保留最近 30 条巡检历史
            self._db.execute(
                "DELETE FROM ssh_inspect_runs WHERE id NOT IN ("
                "SELECT id FROM ssh_inspect_runs ORDER BY created_at DESC, id DESC LIMIT 30)")
            self._commit()
        return rid

    def list_ssh_inspect_runs(self, limit: int = 20) -> list[dict]:
        rows = self._fetch_all(
            "SELECT id, source, preset, preset_label, total, ok_count, warn_count, "
            "crit_count, err_count, elapsed_ms, summary, created_at "
            "FROM ssh_inspect_runs ORDER BY created_at DESC, id DESC LIMIT ?",
            (max(1, min(50, int(limit or 20))),))
        return [dict(r) for r in rows]

    def get_ssh_inspect_run(self, run_id: int) -> dict | None:
        import json as _json
        row = self._fetch_one(
            "SELECT * FROM ssh_inspect_runs WHERE id = ?", (int(run_id),))
        if not row:
            return None
        out = dict(row)
        try:
            out["report"] = _json.loads(out.pop("payload", "{}") or "{}")
        except (ValueError, TypeError):
            out["report"] = {}
        return out

    # ---------- SFTP 远端配置文件自动快照 ----------

    def add_ssh_file_snapshot(self, host_key: str, host_label: str, path: str,
                              content: str, note: str = "") -> int:
        import hashlib
        hk = str(host_key or "").strip()[:120]
        p = str(path or "").strip()[:512]
        text = str(content or "")
        raw_bytes = text.encode("utf-8", errors="replace")
        sha = hashlib.sha256(raw_bytes).hexdigest()
        size = len(raw_bytes)
        note_clean = str(note or "").strip()[:120]
        with self._lock:
            # 连续完全相同内容且同备注去重，避免重复保存刷屏快照
            latest = self._db.execute(
                "SELECT id, sha256, note FROM ssh_file_snapshots "
                "WHERE host_key = ? AND path = ? ORDER BY created_at DESC, id DESC LIMIT 1",
                (hk, p)).fetchone()
            if latest and latest["sha256"] == sha and (not note_clean or latest["note"] == note_clean):
                return int(latest["id"])
            cur = self._db.execute(
                "INSERT INTO ssh_file_snapshots "
                "(host_key, host_label, path, content, size, sha256, note, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (hk, str(host_label or "")[:120], p, text, size, sha, note_clean, _now_ms()))
            sid = int(cur.lastrowid)
            # 单主机单文件最多保留最近 20 份快照
            self._db.execute(
                "DELETE FROM ssh_file_snapshots WHERE host_key = ? AND path = ? AND id NOT IN ("
                "SELECT id FROM ssh_file_snapshots WHERE host_key = ? AND path = ? "
                "ORDER BY created_at DESC, id DESC LIMIT 20)",
                (hk, p, hk, p))
            self._commit()
        return sid

    def list_ssh_file_snapshots(self, host_key: str, path: str, limit: int = 20) -> list[dict]:
        rows = self._fetch_all(
            "SELECT id, host_key, host_label, path, size, sha256, note, created_at "
            "FROM ssh_file_snapshots WHERE host_key = ? AND path = ? "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            (str(host_key or "").strip(), str(path or "").strip(), max(1, min(50, int(limit or 20)))))
        return [dict(r) for r in rows]

    def get_ssh_file_snapshot(self, snap_id: int) -> dict | None:
        row = self._fetch_one(
            "SELECT * FROM ssh_file_snapshots WHERE id = ?", (int(snap_id),))
        return dict(row) if row else None

    def delete_ssh_file_snapshot(self, snap_id: int) -> bool:
        cur = self._execute("DELETE FROM ssh_file_snapshots WHERE id = ?", (int(snap_id),))
        return cur.rowcount > 0
