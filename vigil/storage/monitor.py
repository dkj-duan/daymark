"""监控/心跳/故障事件的存取 Mixin，由 storage_core.Storage 组合。"""
import json

from .util import bool_int, now_ms


class MonitorStorageMixin:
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
        cur = self._execute(
            "INSERT INTO monitors (name, type, target, config, notify, active, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (name, mtype, target, json.dumps(config, ensure_ascii=False),
             1 if notify else 0, 1 if active else 0, t, t))
        self._emit_change("dashboard")
        return cur.lastrowid

    def update_monitor(self, monitor_id: int, **fields):
        """按传入的字段更新监控，config 传 dict 自动序列化。"""
        with self.transaction():
            old = self.get_monitor(monitor_id)
            if old and any(k in fields and fields[k] != old[k] for k in ("type", "target")):
                self._execute("DELETE FROM monitor_expiry WHERE monitor_id = ?", (monitor_id,))
            self._patch_row(
                "monitors", monitor_id, fields,
                {"name": None, "type": None, "target": None,
                 "config": lambda v: json.dumps(v, ensure_ascii=False),
                 "notify": bool_int, "active": bool_int},
                touch="updated_at")
            self._emit_change("dashboard")

    def delete_monitor(self, monitor_id: int):
        with self._lock:
            self._db.execute("DELETE FROM monitor_expiry WHERE monitor_id = ?", (monitor_id,))
            self._db.execute("DELETE FROM heartbeats WHERE monitor_id = ?", (monitor_id,))
            self._db.execute("DELETE FROM incidents WHERE monitor_id = ?", (monitor_id,))
            self._db.execute("DELETE FROM monitors WHERE id = ?", (monitor_id,))
            self._commit()
        self._emit_change("dashboard")

    def get_monitor(self, monitor_id: int):
        return self._fetch_one("SELECT * FROM monitors WHERE id = ?",
                               (monitor_id,), self._row_to_monitor)

    def list_monitors(self):
        return self._fetch_all("SELECT * FROM monitors ORDER BY id",
                               mapper=self._row_to_monitor)

    # ---------- 心跳 ----------

    @staticmethod
    def _expiry_data(row):
        try:
            data = json.loads(row["data"])
        except (ValueError, TypeError):
            return {}
        return data if isinstance(data, dict) and isinstance(data.get("expire_at"), int) else {}

    def observe_expiry(self, mon: dict, time_ms: int, info: dict):
        """仅比较同一入口的观测。超时、TLS 校验失败等不覆盖上一次有效值。"""
        kind = "domain" if mon["type"] == "domain" else "cert"
        current = info.get(kind)
        if not isinstance(current, dict) or not isinstance(current.get("expire_at"), int):
            return
        mid = mon["id"]
        with self.transaction():
            # 慢探测返回时可能已删除或更换目标。
            saved = self._fetch_one("SELECT type, target FROM monitors WHERE id = ?", (mid,))
            if not saved or any(saved[k] != mon[k] for k in ("type", "target")):
                return
            row = self._fetch_one("SELECT * FROM monitor_expiry WHERE monitor_id = ?", (mid,))
            if row and row["observed_at"] > time_ms:
                return
            previous = self._expiry_data(row) if row else {}
            data = dict(current)
            if previous and all(data.get(k) == previous.get(k) for k in ("host", "port", "name")):
                if previous["expire_at"] != data["expire_at"]:
                    data.update(previous_expire_at=previous["expire_at"], changed_at=time_ms)
                elif "changed_at" in previous:
                    data.update(previous_expire_at=previous["previous_expire_at"],
                                changed_at=previous["changed_at"])
            self._execute("INSERT OR REPLACE INTO monitor_expiry (monitor_id, observed_at, data) "
                          "VALUES (?, ?, ?)", (mid, time_ms, json.dumps(data, ensure_ascii=False)))

    def expiry_map(self, now: int):
        observations = {}
        for row in self._fetch_all("SELECT * FROM monitor_expiry"):
            data = self._expiry_data(row)
            if data:
                data.update(observed_at=row["observed_at"], days=(data["expire_at"] - now) / 86_400_000)
                observations[row["monitor_id"]] = data
        return observations

    def insert_heartbeat(self, monitor_id: int, time_ms: int, status: int,
                         latency: float, msg: str = "", info: dict = None):
        self._execute(
            "INSERT INTO heartbeats (monitor_id, time, status, latency, msg, info) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (monitor_id, time_ms, status, latency, msg,
             json.dumps(info, ensure_ascii=False) if info else "{}"))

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
        return self._fetch_all(sql, args)

    def recent_beats(self, monitor_id: int, n: int = 100):
        """最近 n 条心跳，按时间升序返回。"""
        return self._fetch_all(
            "SELECT time, status, latency, msg FROM ("
            "  SELECT time, status, latency, msg FROM heartbeats"
            "  WHERE monitor_id = ? ORDER BY time DESC LIMIT ?"
            ") ORDER BY time ASC", (monitor_id, n))

    def recent_beats_all(self, n: int = 30):
        """按索引截取每个监控最近 n 条心跳，避免轮询时对整张历史表排序。"""
        rows = self._fetch_all(
            "SELECT b.monitor_id, b.time, b.status, b.latency, b.msg, b.info "
            "FROM monitors m CROSS JOIN heartbeats b WHERE b.id IN ("
            "  SELECT id FROM heartbeats WHERE monitor_id=m.id "
            "  ORDER BY time DESC, id DESC LIMIT ?"
            ") ORDER BY b.monitor_id, b.time, b.id", (n,))
        grouped = {}
        for r in rows:
            grouped.setdefault(r["monitor_id"], []).append(r)
        return grouped

    def uptime_map(self, since: int):
        """时间窗口内各监控的在线率（降级也算在线），{monitor_id: 百分数}。"""
        rows = self._fetch_all(
            "SELECT monitor_id,"
            "       100.0 * SUM(CASE WHEN status != 0 THEN 1 ELSE 0 END) / COUNT(*) AS pct"
            " FROM heartbeats WHERE time >= ? GROUP BY monitor_id", (since,))
        return {r["monitor_id"]: round(r["pct"], 3) for r in rows}

    def uptime_maps(self, t24: int, t7: int, t30: int) -> tuple[dict, dict, dict]:
        """单次范围扫描同时算出 24h / 7d / 30d 在线率，避免 /api/overview 重复扫表 3 次。"""
        since = min(t24, t7, t30)
        rows = self._fetch_all(
            "SELECT monitor_id,"
            " SUM(CASE WHEN time >= ? THEN 1 ELSE 0 END) AS c24,"
            " SUM(CASE WHEN time >= ? AND status != 0 THEN 1 ELSE 0 END) AS ok24,"
            " SUM(CASE WHEN time >= ? THEN 1 ELSE 0 END) AS c7,"
            " SUM(CASE WHEN time >= ? AND status != 0 THEN 1 ELSE 0 END) AS ok7,"
            " COUNT(*) AS c30,"
            " SUM(CASE WHEN status != 0 THEN 1 ELSE 0 END) AS ok30"
            " FROM heartbeats WHERE time >= ? GROUP BY monitor_id",
            (t24, t24, t7, t7, since),
        )
        u24, u7, u30 = {}, {}, {}
        for r in rows:
            mid = r["monitor_id"]
            if r["c24"]:
                u24[mid] = round(100.0 * r["ok24"] / r["c24"], 3)
            if r["c7"]:
                u7[mid] = round(100.0 * r["ok7"] / r["c7"], 3)
            if r["c30"]:
                u30[mid] = round(100.0 * r["ok30"] / r["c30"], 3)
        return u24, u7, u30

    def prune_heartbeats(self, before: int) -> int:
        return self._execute("DELETE FROM heartbeats WHERE time < ?", (before,)).rowcount or 0

    # ---------- 故障事件 ----------

    def open_incident(self, monitor_id: int, time_ms: int, message: str) -> int:
        cur = self._execute(
            "INSERT INTO incidents (monitor_id, start_time, message) VALUES (?, ?, ?)",
            (monitor_id, time_ms, message))
        self._emit_change("dashboard")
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
            self._commit()
            dur = time_ms - min(r["start_time"] for r in rows)
        self._emit_change("dashboard")
        return dur

    def open_incident_map(self):
        """当前进行中的故障 {monitor_id: start_time}（用于重启后恢复状态机）。"""
        rows = self._fetch_all(
            "SELECT monitor_id, start_time FROM incidents WHERE end_time IS NULL")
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
        return self._fetch_all(sql, args)
