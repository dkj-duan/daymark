"""SQLite storage for GitHub discovery radar tasks and their hits."""
import json

from .util import now_ms

_TASK_FIELDS = dict.fromkeys((
    "name", "goal", "mode", "language", "min_stars", "max_stale_months", "schedule",
    "run_time", "run_weekday", "enabled", "notify_inbox", "notify_desktop",
))
_TASK_FIELDS["exclude_keywords"] = lambda value: json.dumps(value, ensure_ascii=False)


def _task_row(row):
    task = dict(row)
    task["exclude_keywords"] = json.loads(task["exclude_keywords"])
    return task


class RadarStorageMixin:
    def radar_task_list(self) -> list[dict]:
        return self._fetch_all(
            "SELECT t.*, COALESCE(u.unread_count, 0) AS unread_count "
            "FROM gh_radar_tasks t LEFT JOIN ("
            "SELECT task_id, COUNT(*) AS unread_count FROM gh_radar_hits "
            "WHERE seen = 0 AND dismissed = 0 GROUP BY task_id"
            ") u ON u.task_id = t.id ORDER BY t.id DESC", mapper=_task_row,
        )

    def radar_task_get(self, task_id: int) -> dict | None:
        return self._fetch_one(
            "SELECT * FROM gh_radar_tasks WHERE id = ?", (task_id,), _task_row,
        )

    def radar_task_create(self, data: dict) -> dict:
        values = {key: transform(data[key]) if transform else data[key]
                  for key, transform in _TASK_FIELDS.items() if key in data}
        now = now_ms()
        values.update(created_at=now, updated_at=now)
        with self.transaction():
            task_id = self._execute(
                f"INSERT INTO gh_radar_tasks ({', '.join(values)}) "
                f"VALUES ({', '.join('?' for _ in values)})", tuple(values.values()),
            ).lastrowid
            return self.radar_task_get(task_id)

    def radar_task_update(self, task_id: int, patch: dict) -> dict | None:
        with self.transaction():
            self._patch_row("gh_radar_tasks", task_id, patch, _TASK_FIELDS, touch="updated_at")
            return self.radar_task_get(task_id)

    def radar_task_delete(self, task_id: int) -> bool:
        with self.transaction():
            self._execute("DELETE FROM gh_radar_hits WHERE task_id = ?", (task_id,))
            return self._execute("DELETE FROM gh_radar_tasks WHERE id = ?", (task_id,)).rowcount > 0

    def radar_task_mark_run(self, task_id: int, status: str, error="", new_count=0) -> dict | None:
        with self.transaction():
            self._execute(
                "UPDATE gh_radar_tasks SET last_run_at = ?, last_status = ?, last_error = ?, "
                "last_new_count = ? WHERE id = ?", (now_ms(), status, error, new_count, task_id),
            )
            return self.radar_task_get(task_id)

    def radar_hits_list(self, task_id=None, include_dismissed=False, limit=100, *, before_id=None) -> list[dict]:
        filters, args = [], []
        if task_id is not None:
            filters.append("task_id = ?")
            args.append(task_id)
        if not include_dismissed:
            filters.append("dismissed = 0")
        if before_id is not None:
            filters.append("id < ?")
            args.append(before_id)
        where = " WHERE " + " AND ".join(filters) if filters else ""
        return self._fetch_all(
            f"SELECT * FROM gh_radar_hits{where} ORDER BY id DESC LIMIT ?", (*args, limit),
        )

    def radar_hits_seen_repos(self, task_id: int) -> set[str]:
        rows = self._fetch_all("SELECT repo FROM gh_radar_hits WHERE task_id = ?", (task_id,))
        return {row["repo"] for row in rows}

    def radar_hits_add(self, task_id: int, items: list[dict]) -> list[dict]:
        new_hits = []
        found_at = now_ms()
        with self.transaction():
            if self.radar_task_get(task_id) is None:
                return new_hits
            for item in items:
                repo = (item.get("repo") or item.get("full_name") or "").strip()
                if not repo:
                    continue
                cur = self._execute(
                    "INSERT INTO gh_radar_hits "
                    "(task_id, repo, name, desc, url, stars, lang, pushed_at, reason, tag, found_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(task_id, repo) DO NOTHING",
                    (task_id, repo, item.get("name") or repo, item.get("desc") or "",
                     item.get("url") or "", item.get("stars") or 0, item.get("lang") or "",
                     item.get("pushed_at") or item.get("updated_at") or "",
                     item.get("reason") or item.get("ai_reason") or "",
                     item.get("tag") or item.get("ai_tag") or "", found_at),
                )
                if cur.rowcount:
                    new_hits.append(self._fetch_one(
                        "SELECT * FROM gh_radar_hits WHERE id = ?", (cur.lastrowid,),
                    ))
        return new_hits

    def radar_hit_mark(self, hit_id: int, *, seen=None, dismissed=None) -> dict | None:
        patch = {key: value for key, value in {"seen": seen, "dismissed": dismissed}.items()
                 if value is not None}
        with self.transaction():
            self._patch_row("gh_radar_hits", hit_id, patch, dict.fromkeys(patch, int))
            return self._fetch_one("SELECT * FROM gh_radar_hits WHERE id = ?", (hit_id,))

    def radar_hits_mark_all_seen(self, task_id=None) -> int:
        sql = "UPDATE gh_radar_hits SET seen = 1 WHERE seen = 0"
        if task_id is None:
            return self._execute(sql).rowcount
        return self._execute(sql + " AND task_id = ?", (task_id,)).rowcount
