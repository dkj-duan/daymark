"""小说（AI 长篇写作）的存取 Mixin，由 storage_core.Storage 组合。

书（novels）/ 章节（novel_chapters）/ 设定集（novel_bibles）三表。
章节全局顺序 = (volume_idx, idx)；移动 = 有序列表内与相邻交换两行的坐标。
"""
import json
import re
import uuid

from .storage_util import fts_match, now_ms

NOVEL_BIBLE_CATEGORIES = ("character", "world", "plotline", "foreshadow", "timeline")


class NovelStorageMixin:
    # ---------- 书 ----------

    @staticmethod
    def _word_count(text: str) -> int:
        return len(re.sub(r"\s", "", text or ""))

    @staticmethod
    def _novel_row(row) -> dict:
        d = dict(row)
        d["deleted"] = d.get("deleted_at") is not None
        try:
            d["volumes"] = json.loads(d.get("volumes") or "[]")
        except ValueError:
            d["volumes"] = []
        return d

    def add_novel(self, title="", author="", genre="", style="",
                  length_type="") -> dict:
        t = now_ms()
        uid = str(uuid.uuid4())
        self._execute(
            "INSERT INTO novels (uid, title, author, genre, style, length_type, "
            "device_id, rev, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (uid, (title or "").strip()[:200], (author or "").strip()[:100],
             (genre or "").strip()[:50], (style or "").strip()[:20],
             (length_type or "").strip()[:20], self.sync_device_id(), t, t))
        return self.get_novel(uid)

    def get_novel(self, uid: str):
        return self._fetch_one(
            "SELECT * FROM novels WHERE uid = ? AND deleted_at IS NULL", (uid,),
            self._novel_row)

    def list_novels(self):
        rows = self._fetch_all(
            "SELECT n.*, COALESCE(c.chapters, 0) AS chapter_count, "
            "COALESCE(c.words, 0) AS total_words "
            "FROM novels n LEFT JOIN (SELECT novel_uid, COUNT(*) AS chapters, "
            "SUM(word_count) AS words FROM novel_chapters GROUP BY novel_uid) c "
            "ON c.novel_uid = n.uid "
            "WHERE n.deleted_at IS NULL ORDER BY n.updated_at DESC",
            (), self._novel_row)
        return rows

    def update_novel(self, uid: str, title=None, author=None, genre=None,
                     synopsis=None, volumes=None, status=None, style=None,
                     length_type=None):
        sets, args = [], []
        if title is not None:
            sets.append("title = ?")
            args.append(str(title).strip()[:200])
        if author is not None:
            sets.append("author = ?")
            args.append(str(author).strip()[:100])
        if genre is not None:
            sets.append("genre = ?")
            args.append(str(genre).strip()[:50])
        if style is not None:
            sets.append("style = ?")
            args.append(str(style).strip()[:20])
        if length_type is not None:
            sets.append("length_type = ?")
            args.append(str(length_type).strip()[:20])
        if synopsis is not None:
            sets.append("synopsis = ?")
            args.append(str(synopsis)[:20000])
        if volumes is not None:
            sets.append("volumes = ?")
            args.append(json.dumps(volumes if isinstance(volumes, list) else [],
                                   ensure_ascii=False))
        if status is not None:
            sets.append("status = ?")
            args.append(str(status) if str(status) in ("drafting", "finished")
                        else "drafting")
        if not sets:
            return self.get_novel(uid)
        sets.append("updated_at = ?")
        args.append(now_ms())
        args.append(uid)
        self._execute(f"UPDATE novels SET {', '.join(sets)} WHERE uid = ?",
                      tuple(args))
        return self.get_novel(uid)

    def delete_novel(self, uid: str) -> bool:
        """墓碑：连带章节/设定集一起对用户隐藏（数据保留，便于反悔）。

        返回本次是否执行了墓碑（True=刚删，False=不存在或已删过）。
        注意：不能用 get_novel() 判断——它带 deleted_at IS NULL 过滤，
        墓碑成功后必取回 None，会让 handler 误报 404。
        """
        t = now_ms()
        cur = self._execute(
            "UPDATE novels SET deleted_at = ?, updated_at = ? "
            "WHERE uid = ? AND deleted_at IS NULL", (t, t, uid))
        return cur.rowcount > 0

    # ---------- 章节 ----------

    @staticmethod
    def _chapter_row(row) -> dict:
        d = dict(row)
        try:
            d["card"] = json.loads(d.get("card") or "{}")
        except ValueError:
            d["card"] = {}
        # issues 三态：''/NULL=从未审查，'[]'=审查通过，'[...]'=有问题
        raw = d.get("issues")
        if raw is None or str(raw).strip() == "":
            d["issues"] = None
        else:
            try:
                d["issues"] = json.loads(raw)
            except ValueError:
                d["issues"] = []
        try:
            d["archive_log"] = json.loads(d.get("archive_log") or "[]")
        except ValueError:
            d["archive_log"] = []
        if isinstance(d["archive_log"], dict):   # 老数据：单条日志
            d["archive_log"] = [d["archive_log"]] if d["archive_log"] else []
        try:
            d["facts"] = json.loads(d.get("facts") or "[]")
        except ValueError:
            d["facts"] = []
        if not isinstance(d["facts"], list):
            d["facts"] = []
        return d

    def add_chapter(self, novel_uid: str, title="", outline="",
                    volume_idx=None) -> dict:
        """追加到卷尾（不传 volume_idx 则落到最后一卷）。"""
        if volume_idx is None:
            row = self._fetch_one(
                "SELECT COALESCE(MAX(volume_idx), 1) AS v FROM novel_chapters "
                "WHERE novel_uid = ?", (novel_uid,))
            volume_idx = (row or {}).get("v", 1)
        seq = self._fetch_one(
            "SELECT COALESCE(MAX(idx), 0) + 1 AS n FROM novel_chapters "
            "WHERE novel_uid = ? AND volume_idx = ?",
            (novel_uid, volume_idx))
        self._execute(
            "INSERT INTO novel_chapters (novel_uid, volume_idx, idx, title, "
            "outline, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
            (novel_uid, int(volume_idx), (seq or {}).get("n", 1),
             (title or "").strip()[:200], (outline or "").strip()[:500],
             now_ms()))
        row = self._fetch_one(
            "SELECT id FROM novel_chapters WHERE novel_uid = ? AND volume_idx = ? "
            "AND idx = ?", (novel_uid, volume_idx, (seq or {}).get("n", 1)))
        return self.get_chapter(row["id"])

    def get_chapter(self, chapter_id: int):
        return self._fetch_one(
            "SELECT * FROM novel_chapters WHERE id = ?", (chapter_id,),
            self._chapter_row)

    def list_chapters(self, novel_uid: str):
        return self._fetch_all(
            "SELECT * FROM novel_chapters WHERE novel_uid = ? "
            "ORDER BY volume_idx, idx", (novel_uid,), self._chapter_row)

    def update_chapter(self, chapter_id: int, title=None, outline=None,
                       card=None, summary=None, timeline=None, body=None,
                       status=None, volume_idx=None, issues=None,
                       archive_log=None, facts=None):
        sets, args = [], []
        if title is not None:
            sets.append("title = ?")
            args.append(str(title).strip()[:200])
        if facts is not None:
            sets.append("facts = ?")
            args.append(json.dumps(facts if isinstance(facts, list) else [],
                                   ensure_ascii=False))
        if outline is not None:
            sets.append("outline = ?")
            args.append(str(outline).strip()[:500])
        if card is not None:
            sets.append("card = ?")
            args.append(json.dumps(card if isinstance(card, dict) else {},
                                   ensure_ascii=False))
        if summary is not None:
            sets.append("summary = ?")
            args.append(str(summary)[:20000])
        if timeline is not None:
            sets.append("timeline = ?")
            args.append(str(timeline).strip()[:2000])
        if archive_log is not None:
            sets.append("archive_log = ?")
            args.append(json.dumps(
                archive_log if isinstance(archive_log, (dict, list)) else [],
                ensure_ascii=False))
        if body is not None:
            sets.append("body = ?")
            args.append(str(body))
            sets.append("word_count = ?")
            args.append(self._word_count(str(body)))
            if status is None:
                sets.append("status = ?")
                args.append("draft" if str(body).strip() else "empty")
            # 正文变了 → 旧审查结果不再对应本章内容，就地失效（回到「从未审查」）
            if issues is None:
                sets.append("issues = ?")
                args.append("")
        if issues is not None:
            sets.append("issues = ?")
            args.append(json.dumps(issues if isinstance(issues, list) else [],
                                   ensure_ascii=False))
        if status is not None:
            sets.append("status = ?")
            args.append(str(status) if str(status) in ("empty", "draft", "done")
                        else "draft")
        if volume_idx is not None:
            sets.append("volume_idx = ?")
            args.append(int(volume_idx))
        if not sets:
            return self.get_chapter(chapter_id)
        sets.append("updated_at = ?")
        args.append(now_ms())
        args.append(chapter_id)
        self._execute(f"UPDATE novel_chapters SET {', '.join(sets)} WHERE id = ?",
                      tuple(args))
        return self.get_chapter(chapter_id)

    def delete_chapter(self, chapter_id: int):
        self._execute("DELETE FROM novel_chapters WHERE id = ?", (chapter_id,))

    def move_chapter(self, chapter_id: int, direction: int):
        """在有序列表内与相邻章交换 (volume_idx, idx)；返回本章新行。"""
        ch = self.get_chapter(chapter_id)
        if not ch or direction not in (-1, 1):
            return ch
        rows = self.list_chapters(ch["novel_uid"])
        pos = next((i for i, r in enumerate(rows) if r["id"] == chapter_id), -1)
        other = pos + direction
        if pos < 0 or other < 0 or other >= len(rows):
            return ch
        a, b = rows[pos], rows[other]
        with self._lock:
            self._db.execute(
                "UPDATE novel_chapters SET volume_idx = ?, idx = ? WHERE id = ?",
                (b["volume_idx"], b["idx"], a["id"]))
            self._db.execute(
                "UPDATE novel_chapters SET volume_idx = ?, idx = ? WHERE id = ?",
                (a["volume_idx"], a["idx"], b["id"]))
            self._db.commit()
        return self.get_chapter(chapter_id)

    # ---------- 设定集 ----------

    @staticmethod
    def _bible_row(row) -> dict:
        d = dict(row)
        try:
            d["extras"] = json.loads(d.get("extras") or "{}")
        except ValueError:
            d["extras"] = {}
        return d

    def add_bible(self, novel_uid: str, category: str, name="", content="",
                  extras=None) -> dict:
        if category not in NOVEL_BIBLE_CATEGORIES:
            category = "character"
        seq = self._fetch_one(
            "SELECT COALESCE(MAX(sort), 0) + 1 AS n FROM novel_bibles "
            "WHERE novel_uid = ? AND category = ?", (novel_uid, category))
        self._execute(
            "INSERT INTO novel_bibles (novel_uid, category, name, content, "
            "extras, sort, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (novel_uid, category, (name or "").strip()[:100], (content or "")[:8000],
             json.dumps(extras or {}, ensure_ascii=False),
             (seq or {}).get("n", 1), now_ms()))
        row = self._fetch_one(
            "SELECT id FROM novel_bibles WHERE novel_uid = ? AND category = ? "
            "ORDER BY id DESC LIMIT 1", (novel_uid, category))
        return self.get_bible(row["id"])

    def get_bible(self, card_id: int):
        return self._fetch_one(
            "SELECT * FROM novel_bibles WHERE id = ? AND deleted_at IS NULL",
            (card_id,), self._bible_row)

    def list_bible(self, novel_uid: str, category=None):
        if category:
            return self._fetch_all(
                "SELECT * FROM novel_bibles WHERE novel_uid = ? AND category = ? "
                "AND deleted_at IS NULL ORDER BY sort, id",
                (novel_uid, category), self._bible_row)
        return self._fetch_all(
            "SELECT * FROM novel_bibles WHERE novel_uid = ? AND deleted_at IS NULL "
            "ORDER BY category, sort, id", (novel_uid,), self._bible_row)

    def update_bible(self, card_id: int, name=None, content=None, extras=None,
                     category=None):
        sets, args = [], []
        if name is not None:
            sets.append("name = ?")
            args.append(str(name).strip()[:100])
        if content is not None:
            sets.append("content = ?")
            args.append(str(content)[:8000])
        if extras is not None:
            sets.append("extras = ?")
            args.append(json.dumps(extras if isinstance(extras, dict) else {},
                                   ensure_ascii=False))
        if category is not None and str(category) in NOVEL_BIBLE_CATEGORIES:
            sets.append("category = ?")
            args.append(str(category))
        if not sets:
            return self.get_bible(card_id)
        sets.append("updated_at = ?")
        args.append(now_ms())
        args.append(card_id)
        self._execute(f"UPDATE novel_bibles SET {', '.join(sets)} WHERE id = ?",
                      tuple(args))
        return self.get_bible(card_id)

    def delete_bible(self, card_id: int):
        self._execute(
            "DELETE FROM novel_bibles WHERE id = ?", (card_id,))

    # ---------- 工具调用审计（写回登记的 draft/commit 与回滚） ----------

    def add_tool_write(self, novel_uid: str, tool_call_id: str, tool_name: str,
                       target_kind: str = "", target_id: str = "",
                       before_json: str = "", after_json: str = "",
                       chapter_id: int = 0, run_id: str = "") -> dict | None:
        """落一条写审计；tool_call_id 冲突（幂等重放）返回既有行。"""
        self._execute(
            "INSERT INTO novel_tool_writes (novel_uid, chapter_id, run_id, "
            "tool_call_id, tool_name, target_kind, target_id, before_json, "
            "after_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (novel_uid, int(chapter_id or 0), run_id or "", tool_call_id,
             tool_name, target_kind, str(target_id)[:64],
             before_json or "", after_json or "", now_ms()))
        return self.get_tool_write(tool_call_id)

    def get_tool_write(self, tool_call_id: str):
        return self._fetch_one(
            "SELECT * FROM novel_tool_writes WHERE tool_call_id = ?",
            (tool_call_id,), self._tool_write_row)

    def list_tool_writes(self, novel_uid: str, run_id: str = "",
                         status: str = "") -> list[dict]:
        sql = "SELECT * FROM novel_tool_writes WHERE novel_uid = ?"
        args: list = [novel_uid]
        if run_id:
            sql += " AND run_id = ?"
            args.append(run_id)
        if status:
            sql += " AND status = ?"
            args.append(status)
        sql += " ORDER BY id DESC LIMIT 500"
        return self._fetch_all(sql, tuple(args), self._tool_write_row)

    def mark_tool_writes_reverted(self, run_id: str) -> int:
        """按 run 标记已回滚（返回受影响条数）；实际数据回滚由调用方做。"""
        cur = self._execute(
            "UPDATE novel_tool_writes SET status = 'reverted', reverted_at = ? "
            "WHERE run_id = ? AND status = 'applied'",
            (now_ms(), run_id))
        return cur.rowcount if cur is not None else 0

    def mark_tool_write_reverted(self, tool_call_id: str) -> bool:
        """单条审计标记已回滚（revert_tool_writes 逐条用）。"""
        cur = self._execute(
            "UPDATE novel_tool_writes SET status = 'reverted', reverted_at = ? "
            "WHERE tool_call_id = ? AND status = 'applied'",
            (now_ms(), tool_call_id))
        return bool(cur is not None and cur.rowcount)

    @staticmethod
    def _tool_write_row(row) -> dict:
        d = dict(row)
        for key in ("before_json", "after_json"):
            try:
                d[key.replace("_json", "")] = json.loads(d.get(key) or "null")
            except ValueError:
                d[key.replace("_json", "")] = None
        return d

    # ---------- 全文检索（full_text_search 工具的取证路径） ----------

    def search_novel_text(self, novel_uid: str, query: str, limit: int = 10) -> list[dict]:
        """章标题/章纲/摘要/正文全文检索；FTS 不可用或表达不了时回落 LIKE。"""
        limit = max(1, min(50, int(limit or 10)))
        q = str(query or "").strip()
        if not q:
            return []
        match = fts_match(q) if getattr(self, "_fts_ok", False) else None
        if match:
            return self._fetch_all(
                "SELECT c.id AS chapter_id, c.title, c.idx, c.volume_idx, "
                "snippet(novel_fts, 2, '[', ']', '…', 14) AS snippet "
                "FROM novel_fts JOIN novel_chapters c "
                "  ON c.id = CAST(novel_fts.ref AS INTEGER) "
                "WHERE novel_fts MATCH ? AND c.novel_uid = ? "
                "ORDER BY bm25(novel_fts) LIMIT ?",
                (match, novel_uid, limit), self._search_row)
        rows = self._fetch_all(
            "SELECT id AS chapter_id, title, idx, volume_idx, summary, body "
            "FROM novel_chapters WHERE novel_uid = ? AND "
            "(title LIKE ? OR outline LIKE ? OR summary LIKE ? OR body LIKE ?) "
            "ORDER BY volume_idx, idx LIMIT ?",
            (novel_uid, f"%{q}%", f"%{q}%", f"%{q}%", f"%{q}%", limit))
        out = []
        for r in rows:
            body = r.get("summary") or ""
            pos = (r.get("body") or "").find(q)
            if pos >= 0:
                body = (r.get("body") or "")[max(0, pos - 40):pos + 100]
            out.append({"chapter_id": r["chapter_id"], "title": r.get("title") or "",
                        "idx": r.get("idx"), "volume_idx": r.get("volume_idx"),
                        "snippet": body})
        return out

    @staticmethod
    def _search_row(row) -> dict:
        d = dict(row)
        d["snippet"] = re.sub(r"\s+", " ", d.get("snippet") or "").strip()
        return d

    # ---------- 对话会话（MiMoCode 式：一本书多个持久会话） ----------

    def add_session(self, novel_uid: str, title: str = "") -> dict:
        t = now_ms()
        self._execute(
            "INSERT INTO novel_sessions (novel_uid, title, created_at, updated_at)"
            " VALUES (?, ?, ?, ?)",
            (novel_uid, (title or "").strip()[:80] or "新会话", t, t))
        row = self._fetch_one(
            "SELECT id FROM novel_sessions WHERE novel_uid = ? "
            "ORDER BY id DESC LIMIT 1", (novel_uid,))
        return self.get_session(row["id"])

    def get_session(self, session_id: int):
        return self._fetch_one(
            "SELECT * FROM novel_sessions WHERE id = ? AND deleted_at IS NULL",
            (session_id,))

    def list_sessions(self, novel_uid: str) -> list[dict]:
        return self._fetch_all(
            "SELECT * FROM novel_sessions WHERE novel_uid = ? "
            "AND deleted_at IS NULL ORDER BY updated_at DESC, id DESC",
            (novel_uid,))

    def touch_session(self, session_id: int, title: str = "") -> None:
        if title:
            self._execute(
                "UPDATE novel_sessions SET updated_at = ?, title = ? WHERE id = ?",
                (now_ms(), str(title).strip()[:80], session_id))
        else:
            self._execute(
                "UPDATE novel_sessions SET updated_at = ? WHERE id = ?",
                (now_ms(), session_id))

    def delete_session(self, session_id: int) -> bool:
        cur = self._execute(
            "UPDATE novel_sessions SET deleted_at = ? WHERE id = ? "
            "AND deleted_at IS NULL", (now_ms(), session_id))
        return cur.rowcount > 0

    def add_session_msg(self, session_id: int, role: str, content: str,
                        events=None) -> dict:
        self._execute(
            "INSERT INTO novel_session_msgs (session_id, role, content, events,"
            " created_at) VALUES (?, ?, ?, ?, ?)",
            (session_id, str(role)[:20], str(content or ""),
             json.dumps(events or [], ensure_ascii=False), now_ms()))
        self.touch_session(session_id)
        row = self._fetch_one(
            "SELECT id FROM novel_session_msgs WHERE session_id = ? "
            "ORDER BY id DESC LIMIT 1", (session_id,))
        return self.get_session_msg(row["id"])

    def get_session_msg(self, msg_id: int):
        return self._fetch_one(
            "SELECT * FROM novel_session_msgs WHERE id = ?", (msg_id,),
            self._session_msg_row)

    def list_session_msgs(self, session_id: int, limit: int = 200) -> list[dict]:
        limit = max(1, min(500, int(limit or 200)))
        return self._fetch_all(
            "SELECT * FROM (SELECT * FROM novel_session_msgs "
            "WHERE session_id = ? ORDER BY id DESC LIMIT ?) "
            "ORDER BY id ASC", (session_id, limit), self._session_msg_row)

    @staticmethod
    def _session_msg_row(row) -> dict:
        d = dict(row)
        try:
            d["events"] = json.loads(d.get("events") or "[]")
        except ValueError:
            d["events"] = []
        return d
