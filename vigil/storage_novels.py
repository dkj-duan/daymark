"""小说（AI 长篇写作）的存取 Mixin，由 storage_core.Storage 组合。

书（novels）/ 章节（novel_chapters）/ 设定集（novel_bibles）三表。
章节全局顺序 = (volume_idx, idx)；移动 = 有序列表内与相邻交换两行的坐标。
"""
import json
import re
import uuid

from .storage_util import now_ms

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
                       archive_log=None):
        sets, args = [], []
        if title is not None:
            sets.append("title = ?")
            args.append(str(title).strip()[:200])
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
