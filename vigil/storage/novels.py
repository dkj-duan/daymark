"""小说（AI 长篇写作）的存取 Mixin，由 storage_core.Storage 组合。

书（novels）/ 章节（novel_chapters）/ 设定集（novel_bibles）三表。
章节全局顺序 = (volume_idx, idx)；移动 = 有序列表内与相邻交换两行的坐标。
"""
import json
import re
import uuid

from .util import _like_token, fts_match, now_ms

NOVEL_BIBLE_CATEGORIES = ("character", "world", "plotline", "foreshadow", "timeline")

# 细纲卡字段别名：模型用 apply_action/create_chapter 直写卡片时偶尔自造中文字段名。
# 不归一的话 card_gaps/生成清单/评审全读不到——模型认真排的伏笔操作等于丢了
# （真实数据踩过：2-9 章的卡全是「核心冲突/伏笔操作/逐拍施工表」，系统只认
# conflict/foreshadow_ops/beats）。
_CARD_ALIASES = {
    "章名": "title", "章标题": "title", "标题": "title",
    "章纲": "outline", "一句话章纲": "outline",
    "核心冲突": "conflict", "冲突": "conflict", "冲突转折": "conflict",
    "本章的冲突": "conflict", "目标/冲突/转折": "conflict",
    "出场人物": "characters", "人物": "characters", "人物出场": "characters",
    "场景": "scene", "场景地点": "scene",
    "时间地点": "time_place", "时间": "time_place",
    "悬念": "suspense", "悬念强度": "suspense",
    "转折": "turn", "转折量级": "turn",
    "字数": "target_words", "字数目标": "target_words",
    "目标字数": "target_words",
    "伏笔": "foreshadow_ops", "伏笔操作": "foreshadow_ops",
    "逐拍施工表": "beats", "施工表": "beats", "细纲": "beats", "拍点": "beats",
}
_FO_ALIASES = {"埋设": "plant", "埋": "plant", "强化": "reinforce",
               "回收": "pay", "收": "pay"}
# 零宽字符（网页复制常带）：看着空白但 length>0，范文入库前必须剔掉
_ZW_CHARS = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
_FB_ITEM_ALIASES = {"伏笔名": "name", "名字": "name", "名": "name",
                    "画面": "beat", "beat文本": "beat", "情节": "beat"}
_BEAT_ITEM_ALIASES = {"拍点": "desc", "描述": "desc", "内容": "desc",
                      "字数": "words", "目标字数": "words"}


def _first_int(v, default: int = 0) -> int:
    """数字字段的宽容解析：模型爱写「2000-2600」这种区间字符串。"""
    try:
        return int(v)
    except (TypeError, ValueError):
        m = re.search(r"\d+", str(v or ""))
        return int(m.group()) if m else default


def normalize_card(card):
    """细纲卡字段归一到规范键（conflict/foreshadow_ops/beats…）。

    只做「缺则映射」：规范键已存在时不覆盖；别名键归一后删除，
    其余未知键原样保留（不丢模型写的任何信息）。"""
    if not isinstance(card, dict):
        return card
    out = dict(card)
    for alias, canon in _CARD_ALIASES.items():
        if alias in out and not out.get(canon):
            out[canon] = out.pop(alias)
        elif alias in out:
            out.pop(alias)   # 规范键已有：别名键丢弃防双份
    if out.get("target_words") is not None:
        out["target_words"] = _first_int(out["target_words"], 0)
    # 伏笔操作：两种历史形状都要认——
    # ① {plant|reinforce|pay:[{name,beat}]}（规范/中文键变体）；
    # ② 扁平列表 [{id:"FB04", action:"埋|强化|推进|回收", 画面:"…"}]
    #    （模型按 FB 编号自创的标签法，真实数据踩过：不转就是一堆读不到的死数据）
    fo = out.get("foreshadow_ops")
    if isinstance(fo, list):
        groups = {"plant": [], "reinforce": [], "pay": []}
        for it in fo:
            if not isinstance(it, dict):
                continue
            it = dict(it)
            act = str(it.get("action") or it.get("操作") or "").strip()
            if act in ("埋", "埋设", "plant"):
                grp = "plant"
            elif act in ("收", "回收", "pay"):
                grp = "pay"
            else:   # 强化 / 推进 / 加深 …
                grp = "reinforce"
            fb = str(it.get("id") or it.get("fb") or it.get("编号") or "").strip()
            item = {
                "name": str(it.get("name") or it.get("伏笔名") or "").strip(),
                "beat": str(it.get("画面") or it.get("beat") or it.get("描述")
                           or it.get("内容") or "").strip(),
            }
            if fb:
                item["fb"] = fb
            if item["name"] or fb:
                groups[grp].append(item)
        out["foreshadow_ops"] = groups
        fo = groups
    if isinstance(fo, dict):
        fo = dict(fo)
        for alias, canon in _FO_ALIASES.items():
            if alias in fo and not fo.get(canon):
                fo[canon] = fo.pop(alias)
            elif alias in fo:
                fo.pop(alias)
        for key in ("plant", "reinforce", "pay"):
            items = fo.get(key)
            if isinstance(items, list):
                fixed = []
                for it in items:
                    if isinstance(it, dict):
                        it = dict(it)
                        for alias, canon in _FB_ITEM_ALIASES.items():
                            if alias in it and not it.get(canon):
                                it[canon] = it.pop(alias)
                            elif alias in it:
                                it.pop(alias)
                    fixed.append(it)
                fo[key] = fixed
        out["foreshadow_ops"] = fo
    # 逐拍施工表嵌套：拍点/字数 → desc/words
    beats = out.get("beats")
    if isinstance(beats, list):
        fixed = []
        for b in beats:
            if isinstance(b, dict):
                b = dict(b)
                for alias, canon in _BEAT_ITEM_ALIASES.items():
                    if alias in b and not b.get(canon):
                        b[canon] = b.pop(alias)
                    elif alias in b:
                        b.pop(alias)
                if b.get("words") is not None:
                    b["words"] = _first_int(b["words"], 0)
            fixed.append(b)
        out["beats"] = fixed
    return out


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
        # 存量卷纲可能缺 idx（模型直写漏字段）：读回按位置补齐，别在 UI 上显示「第 undefined 卷」
        for i, v in enumerate(d["volumes"], 1):
            if isinstance(v, dict) and not v.get("idx"):
                v["idx"] = i
        try:
            d["agent_plan"] = json.loads(d.get("agent_plan") or "[]")
        except ValueError:
            d["agent_plan"] = []
        if not isinstance(d["agent_plan"], list):
            d["agent_plan"] = []
        try:
            d["agent_prefs"] = json.loads(d.get("agent_prefs") or "[]")
        except ValueError:
            d["agent_prefs"] = []
        if not isinstance(d["agent_prefs"], list):
            d["agent_prefs"] = []
        try:
            d["book_review"] = json.loads(d.get("book_review") or "null")
        except ValueError:
            d["book_review"] = None
        if not isinstance(d["book_review"], dict):
            d["book_review"] = None
        return d

    def add_novel(self, title="", author="", genre="", style="",
                  length_type="", style_ref="", cover="", pov="") -> dict:
        t = now_ms()
        uid = str(uuid.uuid4())
        self._execute(
            "INSERT INTO novels (uid, title, author, genre, style, style_ref, "
            "cover, length_type, pov, device_id, rev, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (uid, (title or "").strip()[:200], (author or "").strip()[:100],
             (genre or "").strip()[:50], (style or "").strip()[:20],
             (style_ref or "").strip()[:64], (cover or "").strip()[:120],
             (length_type or "").strip()[:20], (pov or "").strip()[:120],
             self.sync_device_id(), t, t))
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
                     length_type=None, agent_note=None, agent_plan=None,
                     agent_prefs=None, book_review=None, style_ref=None,
                     cover=None, pov=None):
        sets, args = [], []
        if title is not None:
            sets.append("title = ?")
            args.append(str(title).strip()[:200])
        if pov is not None:
            sets.append("pov = ?")
            args.append(str(pov).strip()[:120])
        if author is not None:
            sets.append("author = ?")
            args.append(str(author).strip()[:100])
        if genre is not None:
            sets.append("genre = ?")
            args.append(str(genre).strip()[:50])
        if style is not None:
            sets.append("style = ?")
            args.append(str(style).strip()[:20])
        if style_ref is not None:
            sets.append("style_ref = ?")
            args.append(str(style_ref).strip()[:64])
        if cover is not None:
            sets.append("cover = ?")
            args.append(str(cover).strip()[:120])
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
        if agent_note is not None:
            sets.append("agent_note = ?")
            args.append(str(agent_note)[:20000])
        if agent_plan is not None:
            sets.append("agent_plan = ?")
            args.append(json.dumps(
                agent_plan if isinstance(agent_plan, list) else [],
                ensure_ascii=False))
        if agent_prefs is not None:
            sets.append("agent_prefs = ?")
            args.append(json.dumps(
                agent_prefs if isinstance(agent_prefs, list) else [],
                ensure_ascii=False))
        if book_review is not None:
            sets.append("book_review = ?")
            args.append(json.dumps(book_review, ensure_ascii=False)
                        if isinstance(book_review, dict) else "")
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

    # ---------- 参考风格库（范文 → 风格说明书，供各书引用） ----------

    MAX_SAMPLES = 8              # 一篇风格最多参考 8 篇范文
    MAX_SAMPLE_CHARS = 20000     # 单篇最多存 2 万字（够提炼风格，不撑爆库）

    @staticmethod
    def _style_row(row) -> dict:
        d = dict(row)
        try:
            d["samples"] = json.loads(d.get("samples") or "[]")
        except ValueError:
            d["samples"] = []
        if not isinstance(d["samples"], list):
            d["samples"] = []
        d["samples"] = [s for s in d["samples"] if isinstance(s, dict)]
        return d

    def _clean_samples(self, samples) -> tuple:
        """范文归一：剔零宽字符、最多 8 篇、单篇 2 万字；返回 (json, 总字数)。"""
        out, words = [], 0
        for s in (samples or []):
            if not isinstance(s, dict):
                continue
            raw = _ZW_CHARS.sub("", str(s.get("text") or "")).strip()
            text = raw[:self.MAX_SAMPLE_CHARS]
            if not text:
                continue
            out.append({"title": str(s.get("title") or "").strip()[:120],
                        "text": text})
            words += len(re.sub(r"\s", "", text))
            if len(out) >= self.MAX_SAMPLES:
                break
        return json.dumps(out, ensure_ascii=False), words

    def add_style(self, name="", card="", note="", samples=None) -> dict:
        t = now_ms()
        uid = str(uuid.uuid4())
        payload, words = self._clean_samples(samples)
        self._execute(
            "INSERT INTO novel_styles (uid, name, card, note, samples, "
            "source_words, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (uid, (name or "").strip()[:80], str(card or "")[:20000],
             str(note or "")[:2000], payload, words, t, t))
        return self.get_style(uid)

    def get_style(self, uid: str):
        return self._fetch_one("SELECT * FROM novel_styles WHERE uid = ?",
                               (uid,), self._style_row)

    def list_styles(self):
        return self._fetch_all(
            "SELECT * FROM novel_styles ORDER BY updated_at DESC", (),
            self._style_row)

    def update_style(self, uid: str, name=None, card=None, note=None,
                     samples=None):
        sets, args = [], []
        if name is not None:
            sets.append("name = ?")
            args.append(str(name).strip()[:80])
        if card is not None:
            sets.append("card = ?")
            args.append(str(card)[:20000])
        if note is not None:
            sets.append("note = ?")
            args.append(str(note)[:2000])
        if samples is not None:
            payload, words = self._clean_samples(samples)
            sets.append("samples = ?")
            args.append(payload)
            sets.append("source_words = ?")
            args.append(words)
        if not sets:
            return self.get_style(uid)
        sets.append("updated_at = ?")
        args.append(now_ms())
        args.append(uid)
        self._execute(f"UPDATE novel_styles SET {', '.join(sets)} WHERE uid = ?",
                      tuple(args))
        return self.get_style(uid)

    def delete_style(self, uid: str) -> bool:
        """删风格：连带把引用它的书解绑（引用悬空会静默失效，不如清干净）。"""
        cur = self._execute("DELETE FROM novel_styles WHERE uid = ?", (uid,))
        if cur.rowcount <= 0:
            return False
        self._execute("UPDATE novels SET style_ref = '', updated_at = ? "
                      "WHERE style_ref = ?", (now_ms(), uid))
        return True

    # ---------- 章节 ----------

    @staticmethod
    def _chapter_row(row) -> dict:
        d = dict(row)
        try:
            d["card"] = normalize_card(json.loads(d.get("card") or "{}"))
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
        row = self._fetch_one(
            "SELECT * FROM novel_chapters WHERE id = ?", (chapter_id,),
            self._chapter_row)
        if row:
            self._resolve_card_fb_names(row.get("novel_uid"), [row])
        return row

    # 轻量列（不带 body）：全书扫描类调用（上下文装配/排期/健康度/列表）
    # 不必把几十万字正文从库里拉出来；body 只在写正文/读正文时按章取。
    _CHAPTER_LIGHT_COLS = (
        "id, novel_uid, volume_idx, idx, title, card, outline, summary, "
        "facts, timeline, status, issues, archive_log, word_count, updated_at, "
        # 只带「有没有上一版」的标记，不把上一版正文也拖出来（几十万字）
        "(body_prev <> '') AS has_prev")

    def list_chapters(self, novel_uid: str, with_body: bool = True):
        if with_body:
            rows = self._fetch_all(
                "SELECT * FROM novel_chapters WHERE novel_uid = ? "
                "ORDER BY volume_idx, idx", (novel_uid,), self._chapter_row)
        else:
            rows = self._fetch_all(
                f"SELECT {self._CHAPTER_LIGHT_COLS} FROM novel_chapters "
                "WHERE novel_uid = ? ORDER BY volume_idx, idx",
                (novel_uid,), self._chapter_row)
            # 形状对齐：轻量行也带 body 键，但值是 None=「这行没带正文」。
            # 早先填的是空串，前端把「没带」当成「正文是空的」——旧响应一到就
            # 把当前章正文清空，下一次 flush 再把空正文写回库，正文就这么没了。
            for r in rows:
                r["body"] = None
        self._resolve_card_fb_names(novel_uid, rows)
        return rows

    def _fb_name_map(self, novel_uid: str) -> dict:
        """账本 FB 编号 → 标准名（模型偶尔按「FB04」编号指代伏笔）。"""
        out = {}
        for b in self.list_bible(novel_uid, "foreshadow"):
            fb = str((b.get("extras") or {}).get("fb") or "").strip()
            if fb and b.get("name"):
                out[fb.upper()] = b["name"]
        return out

    def _resolve_card_fb_names(self, novel_uid: str, rows: list) -> None:
        """细纲卡里只写 FB 编号的伏笔条目 → 补标准名（否则清单/排期匹配不上）。

        三级还原（真实数据踩过：账本漏发编号、模型自己按列表序号编 FB04…）：
        ① 显式编号精确匹配；② 画面文本里认出账本名；③ 「FBnn」按账本序号兜底。
        批量解析：一次查账本套用到全部行，不做 N+1。"""
        if not rows or not novel_uid:
            return
        need = False
        for r in rows:
            fo = (r.get("card") or {}).get("foreshadow_ops")
            if isinstance(fo, dict) and any(
                    isinstance(it, dict) and not it.get("name")
                    for key in ("plant", "reinforce", "pay")
                    for it in (fo.get(key) or [])):
                need = True
                break
        if not need:
            return
        by_fb: dict = {}
        ordered: list = []
        for b in self.list_bible(novel_uid, "foreshadow"):
            ex = b.get("extras") or {}
            fb = str(ex.get("fb") or "").strip().upper()
            nm = b.get("name") or ""
            if fb and nm:
                by_fb[fb] = nm
            ordered.append(nm)
        names = [n for n in ordered if n]
        for r in rows:
            fo = (r.get("card") or {}).get("foreshadow_ops")
            if not isinstance(fo, dict):
                continue
            for key in ("plant", "reinforce", "pay"):
                for it in fo.get(key) or []:
                    if not isinstance(it, dict) or it.get("name"):
                        continue
                    ref = str(it.get("fb") or "").upper()
                    name = by_fb.get(ref, "")
                    if not name:
                        beat = str(it.get("beat") or "")
                        name = next((n for n in names if n and n in beat), "")
                    if not name:
                        m = re.match(r"FB(\d+)", ref)
                        if m:
                            i = int(m.group(1)) - 1
                            if 0 <= i < len(ordered):
                                name = ordered[i] or ""
                    if name:
                        it["name"] = name

    def list_chapter_ids(self, novel_uid: str) -> list:
        """轻量顺序表：只要 id（全局序号映射用，不拉正文）。"""
        return [r["id"] for r in self._fetch_all(
            "SELECT id FROM novel_chapters WHERE novel_uid = ? "
            "ORDER BY volume_idx, idx", (novel_uid,))]

    def update_chapter(self, chapter_id: int, title=None, outline=None,
                       card=None, summary=None, timeline=None, body=None,
                       status=None, volume_idx=None, issues=None,
                       archive_log=None, facts=None, body_prev=None):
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
            new_card = normalize_card(card) if isinstance(card, dict) else {}
            # 新卡没带匹配度（AI 重拟细纲、前端编辑器只改几个字段…）时，
            # **绝不因此丢掉旧分**：把旧分搬过来并标 stale——分数只会"待重评"，
            # 不会凭空消失（用户明确关心这条）。
            if "match_score" not in new_card:
                cur_card = (self.get_chapter(chapter_id) or {}).get("card") or {}
                if isinstance(cur_card, dict) and "match_score" in cur_card:
                    new_card["match_score"] = cur_card["match_score"]
                    new_card["match_score_stale"] = True
                    if "match_score_ai" in cur_card:
                        new_card.pop("match_score_ai", None)
            sets.append("card = ?")
            args.append(json.dumps(new_card, ensure_ascii=False))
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
        if body_prev is not None:
            sets.append("body_prev = ?")
            args.append(str(body_prev))
        if body is not None:
            new_body = str(body)
            cur_row = self.get_chapter(chapter_id) or {}
            # 只有**内容真的不同**才算"正文被改动"：编辑器自动保存/润色回写
            # 常常送同一份文本，那种情况不该把匹配度打成「待重评」。
            body_changed = new_body != str(cur_row.get("body") or "")
            sets.append("body = ?")
            args.append(new_body)
            sets.append("word_count = ?")
            args.append(self._word_count(new_body))
            if status is None:
                sets.append("status = ?")
                args.append("draft" if new_body.strip() else "empty")
            # 正文变了 → 旧审查结果不再对应本章内容，就地失效（回到「从未审查」）
            if body_changed and issues is None:
                sets.append("issues = ?")
                args.append("")
            # 旧匹配度：正文一改就是陈旧分，但**不删除**——只标 stale，
            # 界面显示「84% · 待重评」，比直接消失（看起来像从没算过）清楚。
            if body_changed and card is None:
                if isinstance(cur_row.get("card"), dict) \
                        and "match_score" in cur_row["card"]:
                    card2 = dict(cur_row["card"])
                    card2["match_score_stale"] = True
                    card2.pop("match_score_ai", None)
                    sets.append("card = ?")
                    args.append(json.dumps(card2, ensure_ascii=False))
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
            "INSERT OR IGNORE INTO novel_tool_writes (novel_uid, chapter_id, "
            "run_id, tool_call_id, tool_name, target_kind, target_id, "
            "before_json, after_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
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
        like = f"%{_like_token(q)}%"   # 与 _like_token 同口径转义 + ESCAPE 成对：
        rows = self._fetch_all(        # 搜 "100%" / "a_b" 按字面，不当通配符
            "SELECT id AS chapter_id, title, idx, volume_idx, summary, body "
            "FROM novel_chapters WHERE novel_uid = ? AND "
            "(title LIKE ? ESCAPE '\\' OR outline LIKE ? ESCAPE '\\'"
            " OR summary LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\') "
            "ORDER BY volume_idx, idx LIMIT ?",
            (novel_uid, like, like, like, like, limit))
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

    # ---------- 目标驱动续写任务（novel_runs：持久化，断点可续） ----------

    def add_run(self, novel_uid: str, goal: str = "", volume_idx: int = 0,
                max_chapters: int = 5) -> dict:
        t = now_ms()
        self._execute(
            "INSERT INTO novel_runs (novel_uid, goal, volume_idx, cursor, "
            "max_chapters, status, stop_reason, stats, created_at, updated_at)"
            " VALUES (?, ?, ?, 0, ?, 'running', '', '{}', ?, ?)",
            (novel_uid, str(goal or "")[:200], int(volume_idx or 0),
             int(max_chapters or 0), t, t))
        row = self._fetch_one(
            "SELECT id FROM novel_runs WHERE novel_uid = ? "
            "ORDER BY id DESC LIMIT 1", (novel_uid,))
        return self.get_run(row["id"])

    def get_run(self, run_id: int):
        return self._fetch_one(
            "SELECT * FROM novel_runs WHERE id = ?", (run_id,), self._run_row)

    def latest_run(self, novel_uid: str):
        return self._fetch_one(
            "SELECT * FROM novel_runs WHERE novel_uid = ? "
            "ORDER BY id DESC LIMIT 1", (novel_uid,), self._run_row)

    def update_run(self, run_id: int, **fields):
        sets, args = [], []
        for k in ("goal", "stop_reason"):
            if k in fields:
                sets.append(f"{k} = ?")
                args.append(str(fields[k] or "")[:200])
        for k in ("volume_idx", "cursor", "max_chapters"):
            if k in fields:
                sets.append(f"{k} = ?")
                args.append(int(fields[k] or 0))
        if "status" in fields and str(fields["status"]) in (
                "running", "paused", "done", "stopped", "error"):
            sets.append("status = ?")
            args.append(str(fields["status"]))
        if "stats" in fields and isinstance(fields["stats"], dict):
            sets.append("stats = ?")
            args.append(json.dumps(fields["stats"], ensure_ascii=False))
        if not sets:
            return self.get_run(run_id)
        sets.append("updated_at = ?")
        args.append(now_ms())
        args.append(run_id)
        self._execute(f"UPDATE novel_runs SET {', '.join(sets)} WHERE id = ?",
                      tuple(args))
        return self.get_run(run_id)

    @staticmethod
    def _run_row(row) -> dict:
        d = dict(row)
        try:
            d["stats"] = json.loads(d.get("stats") or "{}")
        except ValueError:
            d["stats"] = {}
        if not isinstance(d["stats"], dict):
            d["stats"] = {}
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
                        events=None, reasoning: str = "") -> dict:
        self._execute(
            "INSERT INTO novel_session_msgs (session_id, role, content, events,"
            " reasoning, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, str(role)[:20], str(content or ""),
             json.dumps(events or [], ensure_ascii=False),
             str(reasoning or "")[:20000], now_ms()))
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
