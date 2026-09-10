"""SQLite 持久层：监控配置、心跳历史、故障事件与全局设置。

约定：
- 所有时间字段均为 Unix 毫秒时间戳；
- 心跳状态：0=故障 1=正常 2=降级（慢但可用）；
- 线程安全：单连接 + 可重入锁串行化所有访问（本工具读写频率很低，足够）。
"""
import json
import sqlite3
import threading
import time

STATUS_DOWN = 0
STATUS_UP = 1
STATUS_DEGRADED = 2

SCHEMA = """
CREATE TABLE IF NOT EXISTS monitors (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    type       TEXT NOT NULL,
    target     TEXT NOT NULL,
    config     TEXT NOT NULL DEFAULT '{}',
    notify     INTEGER NOT NULL DEFAULT 1,
    active     INTEGER NOT NULL DEFAULT 1,
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS heartbeats (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    monitor_id INTEGER NOT NULL,
    time       INTEGER NOT NULL,
    status     INTEGER NOT NULL,
    latency    REAL NOT NULL DEFAULT 0,
    msg        TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_hb_monitor_time ON heartbeats (monitor_id, time);

CREATE TABLE IF NOT EXISTS incidents (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    monitor_id INTEGER NOT NULL,
    start_time INTEGER NOT NULL,
    end_time   INTEGER,
    message    TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_inc_monitor ON incidents (monitor_id, start_time);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now_ms() -> int:
    return int(time.time() * 1000)


class Storage:
    def __init__(self, path: str):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()

    # ---------- 监控 ----------

    def _row_to_monitor(self, row) -> dict:
        return {
            "id": row["id"],
            "name": row["name"],
            "type": row["type"],
            "target": row["target"],
            "config": json.loads(row["config"] or "{}"),
            "notify": bool(row["notify"]),
            "active": bool(row["active"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def add_monitor(self, name: str, mtype: str, target: str, config: dict,
                    notify: bool = True, active: bool = True) -> int:
        t = now_ms()
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO monitors (name, type, target, config, notify, active, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (name, mtype, target, json.dumps(config, ensure_ascii=False),
                 1 if notify else 0, 1 if active else 0, t, t))
            self._db.commit()
            return cur.lastrowid

    def update_monitor(self, monitor_id: int, **fields):
        """按传入的字段更新监控，config 传 dict 自动序列化。"""
        allowed = {}
        for key in ("name", "type", "target"):
            if key in fields:
                allowed[key] = fields[key]
        if "config" in fields:
            allowed["config"] = json.dumps(fields["config"], ensure_ascii=False)
        for key in ("notify", "active"):
            if key in fields:
                allowed[key] = 1 if fields[key] else 0
        if not allowed:
            return
        allowed["updated_at"] = now_ms()
        sets = ", ".join(f"{k} = ?" for k in allowed)
        with self._lock:
            self._db.execute(f"UPDATE monitors SET {sets} WHERE id = ?",
                             (*allowed.values(), monitor_id))
            self._db.commit()

    def delete_monitor(self, monitor_id: int):
        with self._lock:
            self._db.execute("DELETE FROM heartbeats WHERE monitor_id = ?", (monitor_id,))
            self._db.execute("DELETE FROM incidents WHERE monitor_id = ?", (monitor_id,))
            self._db.execute("DELETE FROM monitors WHERE id = ?", (monitor_id,))
            self._db.commit()

    def get_monitor(self, monitor_id: int):
        with self._lock:
            row = self._db.execute("SELECT * FROM monitors WHERE id = ?", (monitor_id,)).fetchone()
        return self._row_to_monitor(row) if row else None

    def list_monitors(self):
        with self._lock:
            rows = self._db.execute("SELECT * FROM monitors ORDER BY id").fetchall()
        return [self._row_to_monitor(r) for r in rows]

    # ---------- 心跳 ----------

    def insert_heartbeat(self, monitor_id: int, time_ms: int, status: int,
                         latency: float, msg: str = ""):
        with self._lock:
            self._db.execute(
                "INSERT INTO heartbeats (monitor_id, time, status, latency, msg) VALUES (?, ?, ?, ?, ?)",
                (monitor_id, time_ms, status, latency, msg))
            self._db.commit()

    def get_heartbeats(self, monitor_id: int, since: int = None, until: int = None,
                       limit: int = None):
        sql = "SELECT time, status, latency, msg FROM heartbeats WHERE monitor_id = ?"
        args = [monitor_id]
        if since is not None:
            sql += " AND time >= ?"
            args.append(since)
        if until is not None:
            sql += " AND time <= ?"
            args.append(until)
        sql += " ORDER BY time ASC"
        if limit:
            sql += " LIMIT ?"
            args.append(limit)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def recent_beats(self, monitor_id: int, n: int = 100):
        """最近 n 条心跳，按时间升序返回。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT time, status, latency, msg FROM ("
                "  SELECT time, status, latency, msg FROM heartbeats"
                "  WHERE monitor_id = ? ORDER BY time DESC LIMIT ?"
                ") ORDER BY time ASC", (monitor_id, n)).fetchall()
        return [dict(r) for r in rows]

    def recent_beats_all(self, n: int = 30):
        """所有监控各自最近 n 条心跳（用窗口函数一次查完），按监控分组、组内升序。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT monitor_id, time, status, latency, msg FROM ("
                "  SELECT monitor_id, time, status, latency, msg,"
                "         ROW_NUMBER() OVER (PARTITION BY monitor_id ORDER BY time DESC) AS rn"
                "  FROM heartbeats"
                ") WHERE rn <= ? ORDER BY monitor_id, time ASC", (n,)).fetchall()
        grouped = {}
        for r in rows:
            grouped.setdefault(r["monitor_id"], []).append(dict(r))
        return grouped

    def uptime_map(self, since: int):
        """时间窗口内各监控的在线率（降级也算在线），{monitor_id: 百分数}。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT monitor_id,"
                "       100.0 * SUM(CASE WHEN status != 0 THEN 1 ELSE 0 END) / COUNT(*) AS pct"
                " FROM heartbeats WHERE time >= ? GROUP BY monitor_id", (since,)).fetchall()
        return {r["monitor_id"]: round(r["pct"], 3) for r in rows}

    def prune_heartbeats(self, before: int) -> int:
        with self._lock:
            cur = self._db.execute("DELETE FROM heartbeats WHERE time < ?", (before,))
            self._db.commit()
            return cur.rowcount or 0

    # ---------- 故障事件 ----------

    def open_incident(self, monitor_id: int, time_ms: int, message: str) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO incidents (monitor_id, start_time, message) VALUES (?, ?, ?)",
                (monitor_id, time_ms, message))
            self._db.commit()
            return cur.lastrowid

    def close_incidents(self, monitor_id: int, time_ms: int):
        """关闭该监控所有进行中的故障，返回从最早开始到关闭的持续毫秒数；无进行中故障返回 None。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT id, start_time FROM incidents WHERE monitor_id = ? AND end_time IS NULL",
                (monitor_id,)).fetchall()
            if not rows:
                return None
            self._db.execute(
                "UPDATE incidents SET end_time = ? WHERE monitor_id = ? AND end_time IS NULL",
                (time_ms, monitor_id))
            self._db.commit()
            return time_ms - min(r["start_time"] for r in rows)

    def open_incident_map(self):
        """当前进行中的故障 {monitor_id: start_time}（用于重启后恢复状态机）。"""
        with self._lock:
            rows = self._db.execute(
                "SELECT monitor_id, start_time FROM incidents WHERE end_time IS NULL").fetchall()
        return {r["monitor_id"]: r["start_time"] for r in rows}

    def incidents(self, monitor_id: int = None, limit: int = 50):
        sql = ("SELECT i.*, m.name AS monitor_name FROM incidents i "
               "LEFT JOIN monitors m ON m.id = i.monitor_id")
        args = []
        if monitor_id is not None:
            sql += " WHERE i.monitor_id = ?"
            args.append(monitor_id)
        sql += " ORDER BY i.start_time DESC LIMIT ?"
        args.append(limit)
        with self._lock:
            rows = self._db.execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    # ---------- 设置 ----------

    def get_setting(self, key: str, default=None):
        with self._lock:
            row = self._db.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        if row is None:
            return default
        try:
            return json.loads(row["value"])
        except ValueError:
            return default

    def set_setting(self, key: str, value):
        with self._lock:
            self._db.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False)))
            self._db.commit()
