"""待办的存取 Mixin，由 storage_core.Storage 组合。

toggle_todo 对重复任务补写日报条目（_log_todo_report_locked）是纯 SQL
跨表写入，不调用 reports 域方法，留在本域不会产生循环导入。
"""
import sqlite3

from .util import advance_repeat, now_ms


class TodoStorageMixin:
    # ---------- 待办事项 ----------

    def add_todo(self, title: str, notes: str = "", subtasks: str = "[]",
                 priority: int = 1, tags: str = "", due_at=None,
                 remind_at=None, repeat: str = "", pinned: bool = False,
                 source: str = "manual", source_note_uid: str = "") -> int:
        t = now_ms()
        cur = self._execute(
            "INSERT INTO todos (title, notes, subtasks, priority, tags, due_at, "
            "remind_at, repeat, pinned, source, source_note_uid, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (title, notes or "", subtasks or "[]", int(1 if priority is None else priority), tags or "",
             due_at, remind_at, repeat or "", 1 if pinned else 0, source,
             source_note_uid or "", t, t))
        self._emit_change("todos")
        return cur.lastrowid

    def _todo_row(self, row) -> dict:
        return {
            "id": row["id"], "title": row["title"], "notes": row["notes"],
            "subtasks": row["subtasks"], "done": bool(row["done"]),
            "priority": row["priority"], "tags": row["tags"],
            "due_at": row["due_at"], "remind_at": row["remind_at"],
            "reminded": bool(row["reminded"]), "repeat": row["repeat"],
            "pinned": bool(row["pinned"]), "source": row["source"],
            "source_note_uid": row["source_note_uid"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
            "completed_at": row["completed_at"],
        }

    def get_todo(self, tid: int):
        return self._fetch_one("SELECT * FROM todos WHERE id = ?",
                               (tid,), self._todo_row)

    def _todo_filters(self, sql: str, args: list, q: str = None,
                      priority=None, tag: str = None):
        cond, cond_args = self._search_cond("todo", "id", q, ("title", "notes"))
        if cond:
            sql += " AND " + cond
            args += cond_args
        if priority is not None:
            sql += " AND priority = ?"
            args.append(int(priority))
        if tag:
            # 逗号串精确匹配单个标签：tags='a,b' 时命中 'b' 不误伤 'bc'
            sql += " AND (',' || tags || ',') LIKE ?"
            args.append(f"%,{tag},%")
        return sql, args

    def todos(self, view: str = "all", q: str = None, priority=None,
              tag: str = None, limit: int = 50, offset: int = 0,
              day_end: int = 0, sort: str = "smart"):
        """按视图列待办。day_end=明天 0 点的毫秒时间戳（由调用方按本地时区算）。"""
        sql, args = "SELECT * FROM todos WHERE 1=1", []
        if view == "done":
            sql += " AND done = 1"
        elif view == "today":    # 今天到期（含逾期）
            sql += " AND done = 0 AND due_at IS NOT NULL AND due_at < ?"
            args.append(day_end)
        elif view == "upcoming":  # 未来到期 + 无截止
            sql += " AND done = 0 AND (due_at IS NULL OR due_at >= ?)"
            args.append(day_end)
        else:                     # all：全部未完成
            sql += " AND done = 0"
        sql, args = self._todo_filters(sql, args, q, priority, tag)
        if view == "done":
            sql += " ORDER BY completed_at DESC, id DESC LIMIT ? OFFSET ?"
        elif sort == "priority":
            sql += (" ORDER BY pinned DESC, priority DESC, (due_at IS NULL) ASC, "
                    "due_at ASC, created_at DESC LIMIT ? OFFSET ?")
        elif sort == "due":
            sql += (" ORDER BY (due_at IS NULL) ASC, due_at ASC, pinned DESC, "
                    "priority DESC, created_at DESC LIMIT ? OFFSET ?")
        elif sort == "created":
            sql += " ORDER BY pinned DESC, created_at DESC, id DESC LIMIT ? OFFSET ?"
        else:  # smart：置顶 → 有截止在前按时间升序 → 优先级高在前
            sql += (" ORDER BY pinned DESC, (due_at IS NULL) ASC, due_at ASC, "
                    "priority DESC, created_at DESC LIMIT ? OFFSET ?")
        args += [limit, offset]
        return self._fetch_all(sql, args, self._todo_row)

    def todo_tags(self, limit: int = 40) -> list:
        """汇总所有待办标签：统计未完成数量，按未完成数降序排列。"""
        rows = self._fetch_all(
            "SELECT tags, done FROM todos WHERE tags != ''")
        counts = {}
        for r in rows:
            is_open = not r["done"]
            for t in str(r["tags"] or "").split(","):
                t = t.strip()
                if not t:
                    continue
                if t not in counts:
                    counts[t] = 0
                if is_open:
                    counts[t] += 1
        out = [{"tag": k, "count": v} for k, v in counts.items()]
        out.sort(key=lambda x: (-x["count"], x["tag"]))
        return out[:limit]

    def count_todos(self, view: str = "all", q: str = None, priority=None,
                    tag: str = None, day_end: int = 0) -> int:
        sql, args = "SELECT COUNT(*) AS n FROM todos WHERE 1=1", []
        if view == "done":
            sql += " AND done = 1"
        elif view == "today":
            sql += " AND done = 0 AND due_at IS NOT NULL AND due_at < ?"
            args.append(day_end)
        elif view == "upcoming":
            sql += " AND done = 0 AND (due_at IS NULL OR due_at >= ?)"
            args.append(day_end)
        else:
            sql += " AND done = 0"
        sql, args = self._todo_filters(sql, args, q, priority, tag)
        row = self._fetch_one(sql, args)
        return row["n"] if row else 0

    def todo_counts(self, day_start: int, day_end: int) -> dict:
        """首页统计：today 含 overdue；upcoming = 未来到期 + 无截止的未完成。"""
        row = self._fetch_one(
            "SELECT "
            " SUM(CASE WHEN done=0 AND due_at IS NOT NULL AND due_at < ? "
            "     THEN 1 ELSE 0 END) AS today, "
            " SUM(CASE WHEN done=0 AND due_at IS NOT NULL AND due_at < ? "
            "     THEN 1 ELSE 0 END) AS overdue, "
            " SUM(CASE WHEN done=0 AND (due_at IS NULL OR due_at >= ?) "
            "     THEN 1 ELSE 0 END) AS upcoming, "
            " SUM(CASE WHEN done=1 THEN 1 ELSE 0 END) AS done "
            "FROM todos", (day_end, day_start, day_end))
        return {"today": row["today"] or 0, "overdue": row["overdue"] or 0,
                "upcoming": row["upcoming"] or 0, "done": row["done"] or 0}

    def update_todo(self, tid: int, **fields):
        """白名单部分更新；改动截止/提醒时间后重置已提醒标记（重新可提醒）。"""
        allowed = ("title", "notes", "subtasks", "priority", "tags",
                   "due_at", "remind_at", "repeat", "pinned", "source_note_uid")
        sets, args = [], []
        for k in allowed:
            if k not in fields:
                continue
            v = fields[k]
            if k == "pinned":
                v = 1 if v else 0
            sets.append(f"{k} = ?")
            args.append(v)
        if not sets:
            return self.get_todo(tid)
        if "due_at" in fields or "remind_at" in fields:
            sets.append("reminded = 0")
        sets.append("updated_at = ?")
        args.append(now_ms())
        args.append(tid)
        self._execute(f"UPDATE todos SET {', '.join(sets)} WHERE id = ?", args)
        self._emit_change("todos")
        return self.get_todo(tid)

    def apply_remote_todo_patch(self, tid: int, *, notes: str = "", subtasks: str = "[]",
                                priority: int = 1, tags: str = "", due_at=None,
                                remind_at=None, repeat: str = "", pinned: bool = False,
                                done: bool = False, completed_at=None, updated_at: int = 0):
        """云同步 LWW 专用落库：同步包含 done / completed_at / updated_at 在内的完整状态。"""
        ts = int(updated_at or now_ms())
        self._execute(
            "UPDATE todos SET notes=?, subtasks=?, priority=?, tags=?, due_at=?, "
            "remind_at=?, repeat=?, pinned=?, done=?, completed_at=?, updated_at=? "
            "WHERE id=?",
            (notes or "", subtasks or "[]", int(priority), tags or "",
             due_at, remind_at, repeat or "", 1 if pinned else 0,
             1 if done else 0, completed_at if done else None, ts, int(tid)),
        )
        self._emit_change("todos")
        return self.get_todo(tid)

    def toggle_todo(self, tid: int):
        """切换完成状态。重复任务完成时不落定，而是滚动到下一次截止。

        滚动分支要同时写 todos 与 report_entries 两张表，收进 transaction()
        保证原子（半截写会让日报少一条但截止已滚走，静默丢记录）。"""
        with self._lock:
            row = self._db.execute("SELECT * FROM todos WHERE id = ?", (tid,)).fetchone()
            if not row:
                return None
            t = now_ms()
            with self.transaction():
                if row["repeat"] and not row["done"]:
                    # 重复任务：滚动截止 + 提醒，保持未完成并重置提醒标记。
                    # 逾期多日时一次只加一档会让「下一次」仍在过去，故滚到未来。
                    base = row["due_at"] or t
                    # 月度：把「每月几号」记在 repeat_dom，避免 1/31→2/28 后永久变成 28
                    dom = int(row["repeat_dom"] or 0) if "repeat_dom" in row.keys() else 0
                    if row["repeat"] == "monthly" and not dom:
                        import datetime as _dt
                        dom = _dt.datetime.fromtimestamp(base / 1000).day
                        self._db.execute(
                            "UPDATE todos SET repeat_dom = ? WHERE id = ?", (dom, tid))
                    next_due = advance_repeat(row["repeat"], base, t, dom=dom)
                    next_remind = None
                    if row["remind_at"]:
                        next_remind = advance_repeat(row["repeat"], row["remind_at"], t, dom=dom)
                        if next_due and next_remind and next_remind > next_due:
                            next_remind = next_due
                    self._db.execute(
                        "UPDATE todos SET due_at = ?, remind_at = ?, done = 0, reminded = 0, "
                        "completed_at = NULL, updated_at = ? WHERE id = ?",
                        (next_due, next_remind, t, tid))
                    # 重复滚动：completed_at 为空进不了「完成待办」，用 source=todo 条目补日报
                    self._log_todo_report_locked(row, t)
                    self._emit_change("todos", "daily")
                elif row["done"]:
                    self._db.execute(
                        "UPDATE todos SET done = 0, completed_at = NULL, updated_at = ? "
                        "WHERE id = ?", (t, tid))
                    self._emit_change("todos")
                else:
                    # 普通完成：只靠 todos 表进「完成待办」，不写 manual 条目（避免双显）
                    self._db.execute(
                        "UPDATE todos SET done = 1, completed_at = ?, reminded = 1, "
                        "updated_at = ? WHERE id = ?", (t, t, tid))
                    self._emit_change("todos")
        return self.get_todo(tid)

    def _log_todo_report_locked(self, row, at_ms: int) -> None:
        """重复任务本次完成写入日报（source=todo，不进「我的记录」）。
        备注放 content，便于日报卡片直接展示。调用方须已持有 self._lock。"""
        import datetime
        day = datetime.datetime.fromtimestamp(at_ms / 1000).strftime("%Y-%m-%d")
        title = row["title"] or ""
        notes = (row["notes"] or "").strip()
        content = notes if notes else title
        try:
            self._db.execute(
                "INSERT INTO report_entries "
                "(day, project_id, source, title, content, tags, detail, ref, author, "
                " committed_at, created_at) "
                "VALUES (?, NULL, 'todo', ?, ?, ?, ?, ?, '', 0, ?)",
                (day, title, content,
                 row["tags"] or "", notes,
                 f"todo-{row['id']}-{at_ms}", at_ms))
        except sqlite3.IntegrityError:
            pass

    def end_todo_repeat(self, tid: int):
        """结束重复：清除规则并标记完成，不再滚动。"""
        with self._lock:
            row = self._db.execute("SELECT * FROM todos WHERE id = ?", (tid,)).fetchone()
            if not row:
                return None
            t = now_ms()
            self._db.execute(
                "UPDATE todos SET repeat = '', done = 1, completed_at = ?, "
                "reminded = 1, updated_at = ? WHERE id = ?",
                (t, t, tid))
            # done=1 + completed_at 已进「完成待办」，不写 manual 条目
            self._commit()
        self._emit_change("todos")
        return self.get_todo(tid)

    def set_todo_pinned(self, tid: int, pinned: bool):
        return self.update_todo(tid, pinned=pinned)

    def delete_todo(self, tid: int) -> bool:
        deleted = self._execute("DELETE FROM todos WHERE id = ?", (tid,)).rowcount > 0
        if deleted:
            self._emit_change("todos")
        return deleted

    def clear_done_todos(self) -> int:
        cnt = self._execute("DELETE FROM todos WHERE done = 1").rowcount
        if cnt:
            self._emit_change("todos")
        return cnt

    def due_todo_reminders(self, now: int = None) -> list:
        """到提醒时间且尚未提醒过的未完成待办（调度器扫描用）。"""
        now = now or now_ms()
        return self._fetch_all(
            "SELECT * FROM todos WHERE done = 0 AND remind_at IS NOT NULL "
            "AND remind_at <= ? AND reminded = 0 "
            "ORDER BY remind_at ASC LIMIT 20", (now,), self._todo_row)

    def todo_notice_items(self, now: int = None, limit: int = 8) -> list:
        """应用内「系统通知」面板：已触发提醒或已逾期的未完成待办。"""
        now = now or now_ms()
        return self._fetch_all(
            "SELECT * FROM todos WHERE done = 0 AND ("
            "  (remind_at IS NOT NULL AND remind_at <= ? AND reminded = 1) "
            "  OR (due_at IS NOT NULL AND due_at < ?)"
            ") ORDER BY "
            "CASE WHEN remind_at IS NOT NULL AND reminded = 1 THEN 0 ELSE 1 END, "
            "COALESCE(remind_at, due_at) ASC LIMIT ?", (now, now, limit), self._todo_row)

    def completed_todos_between(self, start_ms: int, end_ms: int, limit: int = 100) -> list:
        """区间内完成的待办（按完成时间升序），用于回顾统计与日报汇总。"""
        return self._fetch_all(
            "SELECT * FROM todos WHERE done = 1 AND completed_at IS NOT NULL "
            "AND completed_at >= ? AND completed_at < ? "
            "ORDER BY completed_at ASC LIMIT ?", (start_ms, end_ms, limit), self._todo_row)

    def todo_day_bounds(self, day: str) -> tuple:
        """本地日 'YYYY-MM-DD' → (day_start_ms, next_day_start_ms)。"""
        import datetime as _dt
        d = _dt.datetime.strptime(day, "%Y-%m-%d")
        start = int(d.timestamp() * 1000)
        end = int((d + _dt.timedelta(days=1)).timestamp() * 1000)
        return start, end


    def mark_todo_reminded(self, tid: int):
        self._execute("UPDATE todos SET reminded = 1 WHERE id = ?", (tid,))

    def todo_today_summary(self, day_end: int) -> dict:
        """热键小窗速览：今日数量 / 逾期数量 / 最近一条（截止最早的未完成）。"""
        counts = self.todo_counts(day_end - 86400000, day_end)
        row = self._fetch_one(
            "SELECT title, due_at FROM todos WHERE done = 0 AND due_at IS NOT NULL "
            "ORDER BY due_at ASC LIMIT 1")
        return {
            "today": counts["today"], "overdue": counts["overdue"],
            "next": {"title": row["title"], "due_at": row["due_at"]}
            if row else None,
        }

    def search_todos(self, q: str, limit: int = 6) -> list:
        """全局搜索：标题/备注模糊匹配，未完成在前。"""
        q = (q or "").strip()
        if not q:
            return []
        cond, cond_args = self._search_cond("todo", "id", q, ("title", "notes"))
        return self._fetch_all(
            f"SELECT * FROM todos WHERE {cond} "
            "ORDER BY done ASC, updated_at DESC LIMIT ?",
            (*cond_args, limit), self._todo_row)

