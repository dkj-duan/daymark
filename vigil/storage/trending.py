"""GitHub 热榜按天缓存（trending.py 的持久层）。"""
from __future__ import annotations

import json

from .util import now_ms, to_int


class TrendingStorageMixin:

    def gh_trending_get(self, key: str):
        """读一天一榜的缓存 payload；没有返回 None。"""
        row = self._fetch_one(
            "SELECT payload, fetched_at FROM gh_trending WHERE key = ?",
            (str(key),))
        if not row:
            return None
        try:
            data = json.loads(row["payload"])
        except ValueError:
            return None
        if isinstance(data, dict):
            data.setdefault("fetched_at", row["fetched_at"])
            return data
        return None

    def gh_trending_set(self, key: str, payload: dict) -> None:
        self._execute(
            "INSERT INTO gh_trending (key, payload, fetched_at) VALUES (?, ?, ?) "
            "ON CONFLICT(key) DO UPDATE SET payload = excluded.payload, "
            "fetched_at = excluded.fetched_at",
            (str(key), json.dumps(payload, ensure_ascii=False), now_ms()))

    def gh_trending_latest_before(self, date: str, scope: str, lang: str = "",
                                  *, namespace: str = ""):
        """同一榜（可选语言）在 date 之前最近一天的成功缓存，没有返回 None。

        key 形如 `<日期>|<scope>[|<语言>]`，主键天然按日期有序：`key < date` 倒序
        取第一条就是上一期的快照。给「今天还没抓到时先回旧榜」用。"""
        suffix = "|" + str(scope) + (("|" + str(lang)) if lang else "")
        esc = suffix.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        prefix = f"{namespace}|" if namespace else ""
        row = self._fetch_one(
            "SELECT key, payload, fetched_at FROM gh_trending "
            "WHERE key >= ? AND key < ? AND key LIKE ? ESCAPE '!' "
            "ORDER BY key DESC LIMIT 1",
            (prefix, prefix + str(date), "%" + esc))
        if not row:
            return None
        try:
            data = json.loads(row["payload"])
        except ValueError:
            return None
        if not isinstance(data, dict):
            return None
        data.setdefault("fetched_at", row["fetched_at"])
        key = row["key"]
        return {"key": key, "date": key.removeprefix(prefix).split("|", 1)[0], "payload": data}

    def gh_trending_recent(self, limit: int = 60) -> list[dict]:
        """按抓取时间倒序取缓存行 [{key, payload}]；搜索与启动器共用。

        `fetched_at` 是毫秒级写入时间，一次批量刷新会把几十行写进同一毫秒——
        只按它排序时同毫秒的行顺序由 SQLite 扫描顺序决定，同样的数据两次查询
        可能给出不同结果（搜索/启动器列表会莫名跳动）。补一个 `key DESC` 兜底：
        key 形如 `<日期>|<scope>`，倒序即「新的日期优先」，既是确定性的，也符合
        「同一 repo 留最近一天」的语义。"""
        cur = self._execute(
            "SELECT key, payload FROM gh_trending "
            "WHERE key NOT GLOB 'comm|*' AND key NOT GLOB 'comm_ai|*' "
            "ORDER BY fetched_at DESC, key DESC LIMIT ?", (max(1, int(limit)),))
        out = []
        for r in cur.fetchall():
            try:
                out.append({"key": r["key"], "payload": json.loads(r["payload"])})
            except ValueError:
                continue
        return out

    # ---------- GitHub 项目收藏 ----------

    @staticmethod
    def _fav_row(r) -> dict:
        try:
            topics = json.loads(r["topics"] or "[]")
        except ValueError:
            topics = []
        keys = r.keys() if hasattr(r, "keys") else ()
        raw_tags = r["tags"] if "tags" in keys else "[]"
        try:
            tags = json.loads(raw_tags or "[]")
        except ValueError:
            tags = []
        return {
            "repo": r["repo"], "name": r["name"], "desc": r["desc"],
            "url": r["url"], "stars": r["stars"], "lang": r["lang"],
            "topics": topics if isinstance(topics, list) else [],
            "ai": r["ai"],
            "tags": tags if isinstance(tags, list) else [],
            "note": (r["note"] if "note" in keys else "") or "",
            "status": (r["status"] if "status" in keys else "") or "",
            "latest_release": (r["latest_release"] if "latest_release" in keys else "") or "",
            "release_at": (r["release_at"] if "release_at" in keys else "") or "",
            "pushed_at": (r["pushed_at"] if "pushed_at" in keys else "") or "",
            "created_at": r["created_at"],
        }

    def gh_fav_add(self, meta: dict) -> None:
        """收藏（upsert）：重复收藏同 repo 只更新元数据，已生成的解读保留。

        与笔记/倒数日同一套本地写纪律：rev+1、rev_at 走混合逻辑钟、盖本机设备戳；
        重新收藏已删除的条目会清掉墓碑（deleted_at=NULL），下一轮同步复活。
        """
        repo = str(meta.get("repo") or "").strip()
        if not repo:
            return
        topics = meta.get("topics") or []
        if not isinstance(topics, (list, tuple)):
            topics = []
        device = self.sync_device_id()
        t = now_ms()
        pushed_at = str(meta.get("pushed_at") or meta.get("updated_at") or "")[:10]
        with self._lock:
            rev_at = self._hlc_next()
            self._db.execute(
                "INSERT INTO gh_favs (repo, name, desc, url, stars, lang, topics, ai, "
                "pushed_at, created_at, device_id, rev, rev_at, updated_at, deleted_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, NULL) "
                "ON CONFLICT(repo) DO UPDATE SET name = excluded.name, "
                "desc = excluded.desc, url = excluded.url, stars = excluded.stars, "
                "lang = excluded.lang, topics = excluded.topics, "
                "pushed_at = CASE WHEN excluded.pushed_at != '' THEN excluded.pushed_at ELSE gh_favs.pushed_at END, "
                "ai = CASE WHEN excluded.ai != '' THEN excluded.ai ELSE gh_favs.ai END, "
                "device_id = excluded.device_id, rev = gh_favs.rev + 1, "
                "rev_at = excluded.rev_at, updated_at = excluded.updated_at, "
                "deleted_at = NULL",
                (repo, str(meta.get("name") or ""), str(meta.get("desc") or ""),
                 str(meta.get("url") or ""), to_int(meta.get("stars")),
                 str(meta.get("lang") or ""),
                 json.dumps([str(x) for x in topics], ensure_ascii=False),
                 str(meta.get("ai") or ""), pushed_at, t, device, rev_at, t))
            self._commit()

    def gh_fav_remove(self, repo: str) -> bool:
        """取消收藏 = 写墓碑（参与 LWW，离线设备不会把它推回来）。"""
        repo = str(repo or "").strip()
        if not repo:
            return False
        device = self.sync_device_id()
        with self._lock:
            row = self._db.execute(
                "SELECT rev FROM gh_favs WHERE repo = ? AND deleted_at IS NULL",
                (repo,)).fetchone()
            if row is None:
                return False
            t = now_ms()
            self._db.execute(
                "UPDATE gh_favs SET deleted_at = ?, rev = rev + 1, rev_at = ?, "
                "updated_at = ?, device_id = ? WHERE repo = ?",
                (t, self._hlc_next(), t, device, repo))
            self._commit()
        return True

    def gh_fav_get(self, repo: str) -> dict | None:
        row = self._fetch_one(
            "SELECT * FROM gh_favs WHERE repo = ? AND deleted_at IS NULL",
            (str(repo),))
        return self._fav_row(row) if row else None

    def gh_fav_list(self) -> list[dict]:
        rows = self._fetch_all(
            "SELECT * FROM gh_favs WHERE deleted_at IS NULL "
            "ORDER BY created_at DESC, id DESC")
        return [self._fav_row(r) for r in rows]

    def gh_fav_repos(self) -> set:
        """已收藏 repo 集合：前端一次拉走做卡片上的收藏状态标记。"""
        rows = self._fetch_all(
            "SELECT repo FROM gh_favs WHERE deleted_at IS NULL")
        return {r["repo"] for r in rows}

    def gh_fav_update_meta(self, repo: str, *, tags=None, note=None,
                           status=None, latest_release=None,
                           release_at=None, pushed_at=None, stars=None, ai=None) -> dict | None:
        """更新已收藏项目的进阶元数据（标签/备注/状态/最新 Release/星标/解读）。"""
        repo = str(repo or "").strip()
        if not repo:
            return None
        sets: list[str] = []
        params: list = []
        if tags is not None:
            clean_tags = [str(x).strip()[:24] for x in (tags if isinstance(tags, (list, tuple)) else []) if str(x).strip()]
            sets.append("tags = ?")
            params.append(json.dumps(list(dict.fromkeys(clean_tags))[:12], ensure_ascii=False))
        if note is not None:
            sets.append("note = ?")
            params.append(str(note)[:4000])
        if status is not None:
            st = str(status).strip().lower()
            if st not in ("", "todo", "using", "archived"):
                st = ""
            sets.append("status = ?")
            params.append(st)
        if latest_release is not None:
            sets.append("latest_release = ?")
            params.append(str(latest_release)[:80])
        if release_at is not None:
            sets.append("release_at = ?")
            params.append(str(release_at)[:32])
        if pushed_at is not None:
            sets.append("pushed_at = ?")
            params.append(str(pushed_at)[:10])
        if stars is not None:
            sets.append("stars = ?")
            params.append(to_int(stars))
        if ai is not None and str(ai).strip():
            sets.append("ai = ?")
            params.append(str(ai))
        if not sets:
            return self.gh_fav_get(repo)
        device = self.sync_device_id()
        with self._lock:
            row = self._db.execute(
                "SELECT id FROM gh_favs WHERE repo = ? AND deleted_at IS NULL",
                (repo,)).fetchone()
            if row is None:
                return None
            t = now_ms()
            sets.extend(["device_id = ?", "rev = rev + 1", "rev_at = ?", "updated_at = ?"])
            params.extend([device, self._hlc_next(), t, repo])
            self._db.execute(
                f"UPDATE gh_favs SET {', '.join(sets)} WHERE repo = ? AND deleted_at IS NULL",
                tuple(params))
            self._commit()
        return self.gh_fav_get(repo)

    # ---------- 历史曲线 / 已读 / 译文缓存 / 账号 Star ----------

    def gh_trending_history_rows(self, limit_rows: int = 400) -> list[dict]:
        """按日期升序取全部缓存行 [{key, payload}]，供 sparkline 与多项目历史对比使用。"""
        rows = self._fetch_all(
            "SELECT key, payload FROM gh_trending "
            "WHERE key NOT GLOB 'comm|*' AND key NOT GLOB 'comm_ai|*' "
            "ORDER BY key DESC LIMIT ?",
            (max(1, int(limit_rows)),))
        out = []
        for r in reversed(rows):
            try:
                payload = json.loads(r["payload"])
            except ValueError:
                continue
            if isinstance(payload, dict):
                out.append({"key": r["key"], "payload": payload})
        return out

    def gh_read_set(self) -> set[str]:
        rows = self._fetch_all("SELECT repo FROM gh_read_repos")
        return {r["repo"] for r in rows}

    def gh_read_mark(self, repos: list[str], read: bool = True) -> None:
        clean = [str(r).strip() for r in (repos or []) if str(r).strip()]
        if not clean:
            return
        t = now_ms()
        with self._lock:
            if read:
                self._db.executemany(
                    "INSERT INTO gh_read_repos (repo, read_at) VALUES (?, ?) "
                    "ON CONFLICT(repo) DO UPDATE SET read_at = excluded.read_at",
                    [(r, t) for r in clean])
            else:
                self._db.executemany(
                    "DELETE FROM gh_read_repos WHERE repo = ?",
                    [(r,) for r in clean])
            self._commit()

    def gh_i18n_get_many(self, keys: list[str]) -> dict[str, dict]:
        clean = [str(k) for k in (keys or []) if k]
        if not clean:
            return {}
        out: dict[str, dict] = {}
        # 分批防 SQLite 参数上限
        for i in range(0, len(clean), 200):
            chunk = clean[i:i + 200]
            ph = ",".join("?" for _ in chunk)
            rows = self._fetch_all(
                f"SELECT key, translated, engine FROM gh_desc_i18n WHERE key IN ({ph})",
                tuple(chunk))
            for r in rows:
                out[r["key"]] = {"translated": r["translated"], "engine": r["engine"]}
        return out

    def gh_i18n_put_many(self, items: list[tuple[str, str, str, str]]) -> None:
        """items: [(key, orig_text, translated, engine), ...]"""
        if not items:
            return
        t = now_ms()
        with self._lock:
            self._db.executemany(
                "INSERT INTO gh_desc_i18n (key, orig_text, translated, engine, updated_at) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET translated = excluded.translated, "
                "engine = excluded.engine, updated_at = excluded.updated_at",
                [(k, o, tr, eng, t) for (k, o, tr, eng) in items])
            self._commit()

    def gh_starred_set(self) -> set[str]:
        rows = self._fetch_all("SELECT repo FROM gh_starred_cache")
        return {r["repo"] for r in rows}

    def gh_starred_replace(self, repos: list[str]) -> int:
        clean = list(dict.fromkeys(str(r).strip() for r in (repos or []) if str(r).strip() and "/" in str(r)))
        t = now_ms()
        with self._lock:
            self._db.execute("DELETE FROM gh_starred_cache")
            if clean:
                self._db.executemany(
                    "INSERT INTO gh_starred_cache (repo, synced_at) VALUES (?, ?)",
                    [(r, t) for r in clean])
            self._commit()
        return len(clean)

    def apply_remote_fav(self, row: dict) -> str:
        """远端收藏按 repo 落库，保留它的 rev/rev_at（后续 LWW 才稳定）。

        只被 merge 判定远端胜出后调用；墓碑同样落库（不物理删除）。
        """
        repo = str((row or {}).get("repo") or "").strip()
        if not repo:
            return "skipped"
        topics = row.get("topics")
        if isinstance(topics, str):
            try:
                topics = json.loads(topics)
            except ValueError:
                topics = []
        if not isinstance(topics, list):
            topics = []
        t = to_int(row.get("updated_at")) or to_int(row.get("rev_at")) or now_ms()
        raw_deleted = row.get("deleted_at")
        deleted_ms = None
        if raw_deleted not in (None, 0, "0", ""):
            deleted_ms = to_int(raw_deleted) or None
        # AI 解读是花钱生成的：对端没有带解读（空串）时保留本机这份，
        # 别让一次纯元数据更新把它清掉；有解读则按 LWW 覆盖。
        self._execute(
            "INSERT INTO gh_favs (repo, name, desc, url, stars, lang, topics, ai, "
            "created_at, device_id, rev, rev_at, updated_at, deleted_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(repo) DO UPDATE SET name = excluded.name, "
            "desc = excluded.desc, url = excluded.url, stars = excluded.stars, "
            "lang = excluded.lang, topics = excluded.topics, "
            "ai = CASE WHEN excluded.ai != '' THEN excluded.ai ELSE gh_favs.ai END, "
            "device_id = excluded.device_id, rev = excluded.rev, "
            "rev_at = excluded.rev_at, updated_at = excluded.updated_at, "
            "deleted_at = excluded.deleted_at",
            (repo, str(row.get("name") or ""), str(row.get("desc") or ""),
             str(row.get("url") or ""), to_int(row.get("stars")),
             str(row.get("lang") or ""),
             json.dumps([str(x) for x in topics], ensure_ascii=False),
             str(row.get("ai") or ""), to_int(row.get("created_at")) or t,
             str(row.get("device_id") or ""), to_int(row.get("rev")) or 1,
             to_int(row.get("rev_at")), t, deleted_ms))
        return "applied"
