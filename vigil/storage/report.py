"""日报项目/条目、报告存档与开发日志的存取 Mixin，由 storage_core.Storage 组合。"""
import re
import sqlite3
from uuid import uuid4

from .util import bool_int, normalize_author_filter, now_ms


PROJECT_CATEGORIES = ("work", "personal")


def normalize_project_category(value) -> str:
    """项目分类：personal 才按个人项目处理，其余一律 work（老数据/脏值不丢）。"""
    v = str(value or "").strip().lower()
    return "personal" if v == "personal" else "work"


class ReportStorageMixin:
    # ---------- 日报：项目（本地 git 仓库） ----------

    def add_report_project(self, name: str, path: str, active: bool = True,
                           author_filter=None, category: str = "work") -> int:
        t = now_ms()
        cur = self._execute(
            "INSERT INTO report_projects (name, path, active, author_filter, "
            "category, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (name, path, 1 if active else 0,
             normalize_author_filter(author_filter),
             normalize_project_category(category), t, t))
        return cur.lastrowid

    def _report_project_row(self, row) -> dict:
        data = {"id": row["id"], "name": row["name"], "path": row["path"],
                "active": bool(row["active"]), "last_sync": row["last_sync"],
                "author_filter": row["author_filter"] or "",
                "category": normalize_project_category(row["category"]),
                "created_at": row["created_at"], "updated_at": row["updated_at"]}
        try:
            data["last_commit_at"] = int(row["last_commit_at"] or 0)
        except (IndexError, KeyError, TypeError, ValueError):
            data["last_commit_at"] = 0
        return data

    def get_report_project(self, pid: int):
        return self._fetch_one("SELECT * FROM report_projects WHERE id = ?",
                               (pid,), self._report_project_row)

    def list_report_projects(self):
        """Git 项目列表：按最近一条提交时间降序（无提交的排在后面）。"""
        return self._fetch_all(
            "SELECT p.*, COALESCE(MAX(COALESCE(NULLIF(e.committed_at, 0), e.created_at)), 0)"
            " AS last_commit_at"
            " FROM report_projects p"
            " LEFT JOIN report_entries e ON e.project_id = p.id AND e.source = 'git'"
            " GROUP BY p.id"
            " ORDER BY last_commit_at DESC, p.id DESC", mapper=self._report_project_row)

    def update_report_project(self, pid: int, **fields):
        self._patch_row(
            "report_projects", pid, fields,
            {"name": None, "path": None,
             "author_filter": normalize_author_filter,
             "category": normalize_project_category,
             "active": bool_int, "last_sync": int},
            touch="updated_at")

    def delete_report_project(self, pid: int, delete_entries: bool = False):
        """删除项目。delete_entries=True 时连同该项目收集的 Git 提交记录一并删除。"""
        with self._lock:
            if delete_entries:
                self._db.execute("DELETE FROM report_entries WHERE project_id = ?", (pid,))
            self._db.execute("DELETE FROM report_projects WHERE id = ?", (pid,))
            self._commit()

    def adopt_orphan_git_entry(self, new_project_id: int, ref: str, title: str, tag: str = "开发") -> bool:
        """删除项目后重加同仓库时，把遗留的同 hash 提交条目认领到新项目下，
        避免同一提交出现两份。认领时补主题（项目名）与默认标签（仅空值）。"""
        with self._lock:
            row = self._db.execute(
                "SELECT id FROM report_entries WHERE source = 'git' AND ref = ? "
                "AND project_id IS NOT NULL AND project_id NOT IN (SELECT id FROM report_projects) "
                "LIMIT 1", (ref,)).fetchone()
            if not row:
                return False
            self._db.execute(
                "UPDATE report_entries SET project_id = ?, "
                "title = ?, tags = CASE WHEN tags = '' THEN ? ELSE tags END WHERE id = ?",
                (new_project_id, title[:100], tag, row["id"]))
            self._commit()
            return True

    # ---------- 日报：条目 ----------

    def add_report_entry(self, day: str, content: str, source: str = "manual",
                         project_id=None, detail: str = "", ref: str = "",
                         title: str = "", tags: str = "", author: str = "",
                         committed_at=None):
        """插入一条日报条目。ref 非空时按 (project_id, ref) 去重，重复返回 None。

        committed_at：git 提交人时间（Unix ms）；缺省/0 时排序回落到 created_at。
        """
        try:
            committed_at = int(committed_at or 0)
        except (TypeError, ValueError):
            committed_at = 0
        try:
            cur = self._execute(
                "INSERT INTO report_entries "
                "(day, project_id, source, title, content, tags, detail, ref, author, "
                " committed_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (day, project_id, source, title, content, tags, detail, ref,
                 author or "", committed_at, now_ms()))
            self._emit_change("daily")
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def backfill_entry_author(self, ref: str, author: str, project_id=None) -> bool:
        """老数据缺作者时，同步遇到重复 ref 可回填 author。"""
        if not ref or not author:
            return False
        if project_id is None:
            cur = self._execute(
                "UPDATE report_entries SET author = ? WHERE ref = ? AND (author = '' OR author IS NULL)",
                (author, ref))
        else:
            cur = self._execute(
                "UPDATE report_entries SET author = ? WHERE project_id = ? AND ref = ? "
                "AND (author = '' OR author IS NULL)",
                (author, project_id, ref))
        return bool(cur.rowcount)

    def backfill_entry_committed_at(self, ref: str, committed_at, project_id=None) -> bool:
        """老数据缺提交时间时，同步遇到重复 ref 可回填 committed_at。"""
        if not ref:
            return False
        try:
            committed_at = int(committed_at or 0)
        except (TypeError, ValueError):
            return False
        if committed_at <= 0:
            return False
        if project_id is None:
            cur = self._execute(
                "UPDATE report_entries SET committed_at = ? WHERE ref = ? "
                "AND (committed_at = 0 OR committed_at IS NULL)",
                (committed_at, ref))
        else:
            cur = self._execute(
                "UPDATE report_entries SET committed_at = ? WHERE project_id = ? AND ref = ? "
                "AND (committed_at = 0 OR committed_at IS NULL)",
                (committed_at, project_id, ref))
        return bool(cur.rowcount)

    def update_report_entry(self, eid: int, **fields):
        if self._patch_row(
            "report_entries", eid, fields,
            {"day": None, "title": None, "content": None, "tags": None}):
            self._emit_change("daily")

    def get_report_entry(self, eid: int):
        return self._fetch_one(
            "SELECT e.*, p.name AS project_name FROM report_entries e "
            "LEFT JOIN report_projects p ON p.id = e.project_id WHERE e.id = ?", (eid,))

    def _entry_filter_sql(self, *, day=None, start_day=None, end_day=None,
                          source=None, project_id=None, project_ids=None,
                          q=None, author=None,
                          commit_type=None, hide_merges=False, alias=""):
        p = f"{alias}." if alias else ""
        clauses = []
        args = []
        if day is not None:
            clauses.append(f"{p}day = ?")
            args.append(day)
        if start_day is not None:
            clauses.append(f"{p}day >= ?")
            args.append(start_day)
        if end_day is not None:
            clauses.append(f"{p}day <= ?")
            args.append(end_day)
        if source is not None:
            clauses.append(f"{p}source = ?")
            args.append(source)
        if project_ids:
            pids = [int(x) for x in project_ids]
            marks = ",".join("?" for _ in pids)
            clauses.append(f"{p}project_id IN ({marks})")
            args.extend(pids)
        elif project_id is not None:
            clauses.append(f"{p}project_id = ?")
            args.append(project_id)
        if author is not None and author != "":
            clauses.append(f"{p}author = ?")
            args.append(author)
        if hide_merges:
            clauses.append(f"LOWER(LTRIM({p}content)) NOT LIKE 'merge %'")
        if commit_type and commit_type != "all":
            from ..git_ops import COMMIT_TYPE_PREFIXES
            if commit_type in COMMIT_TYPE_PREFIXES:
                pats = COMMIT_TYPE_PREFIXES[commit_type]
                sub = " OR ".join(f"LOWER(LTRIM({p}content)) LIKE ?" for _ in pats)
                clauses.append(f"({sub})")
                args.extend(f"{px}%" for px in pats)
            elif commit_type == "other":
                all_pats = [px for pxs in COMMIT_TYPE_PREFIXES.values() for px in pxs]
                sub = " AND ".join(f"LOWER(LTRIM({p}content)) NOT LIKE ?" for _ in all_pats)
                clauses.append(f"({sub})")
                args.extend(f"{px}%" for px in all_pats)
        cond, cond_args = self._search_cond(
            "entry", f"{p}id", q,
            (f"{p}content", f"{p}title", f"{p}author", f"{p}tags", f"{p}detail"))
        if cond:
            clauses.append(cond)
            args.extend(cond_args)
        where = (" AND " + " AND ".join(clauses)) if clauses else ""
        return where, args

    def report_entries(self, day: str = None, start_day: str = None, end_day: str = None,
                       source: str = None, project_id=None, project_ids=None, q: str = None,
                       author: str = None, commit_type: str = None,
                       hide_merges: bool = False,
                       order: str = "asc", limit: int = None, offset: int = None):
        """按日/区间/来源/项目/作者/类型/关键词查条目，附项目名。"""
        where, args = self._entry_filter_sql(
            day=day, start_day=start_day, end_day=end_day, source=source,
            project_id=project_id, project_ids=project_ids, q=q, author=author,
            commit_type=commit_type, hide_merges=hide_merges, alias="e")
        sql = ("SELECT e.*, p.name AS project_name FROM report_entries e "
               f"LEFT JOIN report_projects p ON p.id = e.project_id WHERE 1=1{where}")
        # 日期优先：最新日期在最上；同日再按提交/记录时间（git 用 committed_at）
        direction = "ASC" if order == "asc" else "DESC"
        sql += (
            f" ORDER BY e.day {direction}, "
            f"COALESCE(NULLIF(e.committed_at, 0), e.created_at) {direction}, "
            f"e.id {direction}"
        )
        if limit is not None:
            sql += " LIMIT ?"
            args.append(limit)
            if offset:
                sql += " OFFSET ?"
                args.append(offset)
        return self._fetch_all(sql, args)

    def count_report_entries(self, day: str = None, start_day: str = None, end_day: str = None,
                             source: str = None, project_id=None, project_ids=None, q: str = None,
                             author: str = None, commit_type: str = None,
                             hide_merges: bool = False) -> int:
        where, args = self._entry_filter_sql(
            day=day, start_day=start_day, end_day=end_day, source=source,
            project_id=project_id, project_ids=project_ids, q=q, author=author,
            commit_type=commit_type, hide_merges=hide_merges)
        row = self._fetch_one(f"SELECT COUNT(*) AS n FROM report_entries WHERE 1=1{where}", args)
        return row["n"] if row else 0

    def prune_project_git_entries(self, project_id: int, author_filters: list | None = None,
                                  remove_merges: bool = False) -> int:
        """按新上传人过滤 / Merge 开关清理某项目的历史 Git 条目，返回删除条数。"""
        af_list = [str(a).strip().lower() for a in (author_filters or []) if str(a).strip()]
        if not af_list and not remove_merges:
            return 0
        from ..git_ops import is_merge_subject
        with self._lock:
            rows = self._db.execute(
                "SELECT id, author, content FROM report_entries "
                "WHERE project_id = ? AND source = 'git'", (project_id,)).fetchall()
            to_del = []
            for r in rows:
                a = (r["author"] or "").lower()
                c = r["content"] or ""
                if af_list and not any(f in a for f in af_list):
                    to_del.append((r["id"],))
                elif remove_merges and is_merge_subject(c):
                    to_del.append((r["id"],))
            if to_del:
                self._db.executemany("DELETE FROM report_entries WHERE id = ?", to_del)
                self._commit()
            return len(to_del)

    def git_heatmap_and_types(self, project_id=None, author: str = None,
                              days: int = 91, hide_merges: bool = False) -> dict:
        """近 N 天每日提交计数 + 提交类型分布 + 活跃天数与连续天数。"""
        import datetime as _dt
        from ..git_ops import classify_commit_type
        days = max(14, min(int(days or 91), 366))
        today = _dt.date.today()
        start = today - _dt.timedelta(days=days - 1)
        start_s = start.strftime("%Y-%m-%d")
        end_s = today.strftime("%Y-%m-%d")

        where, args = self._entry_filter_sql(
            start_day=start_s, end_day=end_s, source="git",
            project_id=project_id, author=author, hide_merges=hide_merges)
        rows = self._fetch_all(
            f"SELECT day, content FROM report_entries WHERE 1=1{where}", args)

        by_day: dict[str, int] = {}
        type_counts = {"feat": 0, "fix": 0, "style": 0, "docs": 0, "chore": 0, "other": 0}
        for r in rows:
            d = r["day"]
            by_day[d] = by_day.get(d, 0) + 1
            t = classify_commit_type(r["content"] or "")
            type_counts[t] = type_counts.get(t, 0) + 1

        # 连续提交天数（从今天或昨天起算）
        streak = 0
        cursor = today
        if by_day.get(cursor.strftime("%Y-%m-%d"), 0) == 0:
            cursor = today - _dt.timedelta(days=1)
        while cursor >= start and by_day.get(cursor.strftime("%Y-%m-%d"), 0) > 0:
            streak += 1
            cursor -= _dt.timedelta(days=1)

        series = []
        max_day = 0
        cur = start
        while cur <= today:
            ds = cur.strftime("%Y-%m-%d")
            n = by_day.get(ds, 0)
            if n > max_day:
                max_day = n
            series.append({"day": ds, "n": n})
            cur += _dt.timedelta(days=1)

        return {
            "start_day": start_s,
            "end_day": end_s,
            "days": series,
            "max": max_day,
            "total": len(rows),
            "active_days": len(by_day),
            "streak": streak,
            "types": type_counts,
        }

    def list_git_authors(self) -> list:
        """已收集到的 git 作者（上传人）列表。"""
        return self._fetch_all(
            "SELECT author, COUNT(*) AS n FROM report_entries "
            "WHERE source = 'git' AND author != '' "
            "GROUP BY author ORDER BY n DESC, author ASC")

    def delete_report_entry(self, eid: int):
        if self._execute("DELETE FROM report_entries WHERE id = ?", (eid,)).rowcount > 0:
            self._emit_change("daily")

    # ---------- 报告（生成结果） ----------

    def get_daily_report_draft(self, day: str):
        return self._fetch_one("SELECT content_md, base_md, revision FROM daily_report_drafts WHERE day = ?", (day,))

    def save_daily_report_draft(self, day: str, content_md: str, base_md: str | None):
        revision = uuid4().hex
        self._execute(
            "INSERT INTO daily_report_drafts (day, content_md, base_md, revision) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(day) DO UPDATE SET content_md = excluded.content_md, "
            "base_md = excluded.base_md, revision = excluded.revision",
            (day, content_md, base_md, revision))
        return {"content_md": content_md, "base_md": base_md, "revision": revision}

    def delete_daily_report_draft(self, day: str):
        self._execute("DELETE FROM daily_report_drafts WHERE day = ?", (day,))

    def save_report(self, kind: str, period: str, content_md: str,
                    meta: str = None) -> int:
        """保存报告。meta=None 保留旧元数据（手动改正文不该丢范围），空串则清空。"""
        t = now_ms()
        if meta is None:
            cur = self._execute(
                "INSERT INTO reports (kind, period, content_md, meta, created_at) "
                "VALUES (?, ?, ?, '', ?) "
                "ON CONFLICT(kind, period) DO UPDATE SET content_md = excluded.content_md, "
                "created_at = excluded.created_at",
                (kind, period, content_md, t))
        else:
            cur = self._execute(
                "INSERT INTO reports (kind, period, content_md, meta, created_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(kind, period) DO UPDATE SET content_md = excluded.content_md, "
                "meta = excluded.meta, created_at = excluded.created_at",
                (kind, period, content_md, str(meta), t))
        return cur.lastrowid

    def get_report(self, kind: str, period: str):
        return self._fetch_one("SELECT * FROM reports WHERE kind = ? AND period = ?",
                               (kind, period))

    def report_kind_counts(self) -> dict:
        rows = self._fetch_all(
            "SELECT kind, COUNT(*) AS n FROM reports GROUP BY kind")
        return {r["kind"]: int(r["n"] or 0) for r in rows}

    def list_reports(self, kind: str = None, limit: int = 50, q: str = None,
                     offset: int = 0):
        sql = "SELECT * FROM reports WHERE 1=1"
        args = []
        if kind is not None:
            sql += " AND kind = ?"
            args.append(kind)
        cond, cond_args = self._search_cond(
            "report", "id", q, ("content_md", "period"))
        if cond:
            sql += " AND " + cond
            args += cond_args
        # 同一类型内 period 的字典序就是时间序；混合类型按生成时间更直观
        sql += " ORDER BY period DESC" if kind is not None else " ORDER BY created_at DESC"
        sql += " LIMIT ? OFFSET ?"
        args += [limit, max(0, int(offset or 0))]
        return self._fetch_all(sql, args)

    # ---------- 开发日志（一天一篇 Markdown） ----------

    def save_devlog(self, day: str, title: str = None, content: str = None,
                    source: str = None) -> dict:
        """按天写入开发日志：不传的字段保持原值，空正文不计字数。"""
        t = now_ms()
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM devlogs WHERE day = ?", (day,)).fetchone()
            old = dict(row) if row else {}
            new_title = old.get("title", "") if title is None else str(title)[:120]
            new_content = old.get("content", "") if content is None else str(content)
            new_source = old.get("source", "manual") if source is None else source
            self._db.execute(
                "INSERT INTO devlogs (day, title, content, source, word_count,"
                " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(day) DO UPDATE SET title = excluded.title,"
                " content = excluded.content, source = excluded.source,"
                " word_count = excluded.word_count, updated_at = excluded.updated_at",
                (day, new_title, new_content, new_source,
                 len(re.sub(r"\s", "", new_content)),
                 old.get("created_at") or t, t))
            self._commit()
            row = self._db.execute(
                "SELECT * FROM devlogs WHERE day = ?", (day,)).fetchone()
        self._emit_change("devlog")
        return dict(row)

    def get_devlog(self, day: str):
        return self._fetch_one("SELECT * FROM devlogs WHERE day = ?", (day,))

    def get_devlog_by_id(self, did: int):
        return self._fetch_one("SELECT * FROM devlogs WHERE id = ?", (did,))

    def delete_devlog(self, did: int) -> bool:
        ok = self._execute("DELETE FROM devlogs WHERE id = ?", (did,)).rowcount > 0
        if ok:
            self._emit_change("devlog")
        return ok

    def list_devlogs(self, start_day: str = None, end_day: str = None,
                     q: str = None, has_content: bool = False,
                     limit: int = 60, offset: int = 0):
        """日志列表（不含正文，只给摘要），按日期降序。"""
        sql = ("SELECT id, day, title, source, word_count, created_at, updated_at,"
               " substr(content, 1, 400) AS excerpt FROM devlogs WHERE 1=1")
        args = []
        if start_day is not None:
            sql += " AND day >= ?"
            args.append(start_day)
        if end_day is not None:
            sql += " AND day <= ?"
            args.append(end_day)
        cond, cond_args = self._search_cond("devlog", "id", q, ("title", "content"))
        if cond:
            sql += " AND " + cond
            args += cond_args
        if has_content:
            sql += " AND word_count > 0"
        sql += " ORDER BY day DESC LIMIT ? OFFSET ?"
        args += [limit, offset]
        rows = self._fetch_all(sql, args)
        from ..notes import md_excerpt   # 与笔记卡片同口径：摘要里不带 # / | 等记号
        for d in rows:
            d["excerpt"] = md_excerpt(d.get("excerpt") or "", 160)
        return rows

    def devlog_month_days(self, month: str) -> list:
        """某月（YYYY-MM）写过内容的日期与字数，供月历打点。"""
        return self._fetch_all(
            "SELECT day, word_count, title FROM devlogs"
            " WHERE day LIKE ? AND word_count > 0 ORDER BY day", (f"{month}%",))

    def devlog_range_activity(self, start_day: str, end_day: str) -> dict:
        """批量扫描 [start_day, end_day] 区间内已有日志日期与每日素材计数（4 条轻查询）。"""
        import datetime as _dt

        start_ms, _ = self.todo_day_bounds(start_day)
        _, end_ms = self.todo_day_bounds(end_day)
        with self._lock:
            existing = {
                r["day"] for r in self._db.execute(
                    "SELECT day FROM devlogs WHERE day >= ? AND day <= ? AND word_count > 0",
                    (start_day, end_day),
                ).fetchall()
            }
            entry_rows = self._db.execute(
                "SELECT day, source, COUNT(*) AS cnt FROM report_entries"
                " WHERE day >= ? AND day <= ? GROUP BY day, source",
                (start_day, end_day),
            ).fetchall()
            todo_rows = self._db.execute(
                "SELECT completed_at FROM todos"
                " WHERE done = 1 AND completed_at >= ? AND completed_at < ?",
                (start_ms, end_ms),
            ).fetchall()
            inc_rows = self._db.execute(
                "SELECT start_time, end_time FROM incidents"
                " WHERE start_time < ? AND (end_time IS NULL OR end_time >= ?)",
                (end_ms, start_ms),
            ).fetchall()

        manual: dict[str, int] = {}
        git: dict[str, int] = {}
        for r in entry_rows:
            d = r["day"]
            cnt = int(r["cnt"] or 0)
            if r["source"] == "git":
                git[d] = git.get(d, 0) + cnt
            else:
                manual[d] = manual.get(d, 0) + cnt

        todos: dict[str, int] = {}
        for r in todo_rows:
            ts = r["completed_at"]
            if ts:
                d = _dt.datetime.fromtimestamp(ts / 1000.0).strftime("%Y-%m-%d")
                todos[d] = todos.get(d, 0) + 1

        incidents: dict[str, int] = {}
        if inc_rows:
            d0 = _dt.date.fromisoformat(start_day)
            d1 = _dt.date.fromisoformat(end_day)
            cur = d0
            while cur <= d1:
                ds = cur.strftime("%Y-%m-%d")
                ds_start, ds_end = self.todo_day_bounds(ds)
                cnt = 0
                for r in inc_rows:
                    st_t = r["start_time"]
                    en_t = r["end_time"]
                    if st_t >= ds_end:
                        continue
                    if en_t is None:
                        if st_t >= ds_start:
                            cnt += 1
                    elif en_t >= ds_start:
                        cnt += 1
                if cnt:
                    incidents[ds] = cnt
                cur += _dt.timedelta(days=1)

        return {
            "existing": existing,
            "manual": manual,
            "git": git,
            "todos": todos,
            "incidents": incidents,
        }

