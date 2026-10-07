"""小说（AI 长篇写作）的 HTTP 层：书/章节/设定集 CRUD + AI 动作 + 批量成书队列。

AI 动作走统一 job 机制（复用 AiApiMixin 的 _ai_jobs，前端照旧轮询
/api/ai/chat/result）；批量成书是独立的长任务（逐章串行：细纲→正文→存档→审查）。
"""
from __future__ import annotations

import logging
import re
import threading
import time

from .api_common import ApiError
from . import novels as novels_mod

log = logging.getLogger("vigil.novels")


def _ch_no(chapters: list, ch: dict) -> int:
    for i, r in enumerate(chapters, 1):
        if r["id"] == ch["id"]:
            return i
    return 0


# 批量生成的阶段 → 对话泡里的标签
_PHASE_LABEL = {"chapter_card": "细纲", "archive": "存档", "review": "审查",
                "chapter_summary": "摘要"}


def _push_batch_msg(job, label, text):
    """把已完成步骤的产出推进对话泡轨迹（只留最近 8 条，文本截尾控体积）。"""
    msg = {"label": label, "text": (text or "")[-1600:], "reasoning": ""}
    job["messages"] = (job.get("messages") or [])[-7:] + [msg]


class NovelApiMixin:

    # ---------- 书 ----------

    def novel_list(self, match, query, body):
        return 200, {"items": self.storage.list_novels()}

    def novel_create(self, match, query, body):
        body = body or {}
        novel = self.storage.add_novel(
            title=str(body.get("title") or ""),
            author=str(body.get("author") or ""),
            genre=str(body.get("genre") or ""),
            style=str(body.get("style") or ""),
            length_type=str(body.get("length_type") or ""))
        return 200, {"novel": novel}

    def novel_get(self, match, query, body):
        novel = self.storage.get_novel(match.group(1))
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        return 200, {"novel": novel,
                     "chapters": self.storage.list_chapters(novel["uid"]),
                     "bible": self.storage.list_bible(novel["uid"])}

    def novel_update(self, match, query, body):
        body = body or {}
        novel = self.storage.update_novel(
            match.group(1),
            title=body.get("title") if "title" in body else None,
            author=body.get("author") if "author" in body else None,
            genre=body.get("genre") if "genre" in body else None,
            style=body.get("style") if "style" in body else None,
            length_type=body.get("length_type") if "length_type" in body else None,
            synopsis=body.get("synopsis") if "synopsis" in body else None,
            volumes=body.get("volumes") if "volumes" in body else None,
            status=body.get("status") if "status" in body else None)
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        return 200, {"novel": novel}

    def novel_delete(self, match, query, body):
        novel = self.storage.delete_novel(match.group(1))
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        return 200, {"ok": True}

    # ---------- 章节 ----------

    def novel_chapters(self, match, query, body):
        if not self.storage.get_novel(match.group(1)):
            raise ApiError(404, "书不存在或已删除")
        return 200, {"chapters": self.storage.list_chapters(match.group(1))}

    def novel_chapter_create(self, match, query, body):
        body = body or {}
        if not self.storage.get_novel(match.group(1)):
            raise ApiError(404, "书不存在或已删除")
        ch = self.storage.add_chapter(
            match.group(1),
            title=str(body.get("title") or ""),
            outline=str(body.get("outline") or ""),
            volume_idx=body.get("volume_idx"))
        return 200, {"chapter": ch}

    def novel_chapter_update(self, match, query, body):
        body = body or {}
        ch = self.storage.update_chapter(
            int(match.group(1)),
            title=body.get("title") if "title" in body else None,
            outline=body.get("outline") if "outline" in body else None,
            card=body.get("card") if "card" in body else None,
            summary=body.get("summary") if "summary" in body else None,
            timeline=body.get("timeline") if "timeline" in body else None,
            body=body.get("body") if "body" in body else None,
            status=body.get("status") if "status" in body else None,
            volume_idx=body.get("volume_idx") if "volume_idx" in body else None,
            issues=body.get("issues") if "issues" in body else None)
        if not ch:
            raise ApiError(404, "章节不存在")
        return 200, {"chapter": ch}

    def novel_chapter_delete(self, match, query, body):
        self.storage.delete_chapter(int(match.group(1)))
        return 200, {"ok": True}

    def novel_chapter_move(self, match, query, body):
        ch = self.storage.move_chapter(
            int(match.group(1)),
            -1 if str((body or {}).get("direction")) == "up" else 1)
        if not ch:
            raise ApiError(404, "章节不存在")
        return 200, {"chapter": ch,
                     "chapters": self.storage.list_chapters(ch["novel_uid"])}

    # ---------- 设定集 ----------

    def novel_bible_list(self, match, query, body):
        if not self.storage.get_novel(match.group(1)):
            raise ApiError(404, "书不存在或已删除")
        return 200, {"cards": self.storage.list_bible(match.group(1))}

    def novel_bible_create(self, match, query, body):
        body = body or {}
        if not self.storage.get_novel(match.group(1)):
            raise ApiError(404, "书不存在或已删除")
        card = self.storage.add_bible(
            match.group(1),
            str(body.get("category") or "character"),
            name=str(body.get("name") or ""),
            content=str(body.get("content") or ""),
            extras=body.get("extras"))
        return 200, {"card": card}

    def novel_bible_update(self, match, query, body):
        body = body or {}
        card = self.storage.update_bible(
            int(match.group(1)),
            name=body.get("name") if "name" in body else None,
            content=body.get("content") if "content" in body else None,
            extras=body.get("extras") if "extras" in body else None,
            category=body.get("category") if "category" in body else None)
        if not card:
            raise ApiError(404, "设定卡不存在")
        return 200, {"card": card}

    def novel_bible_delete(self, match, query, body):
        self.storage.delete_bible(int(match.group(1)))
        return 200, {"ok": True}

    # ---------- AI 动作（单次，流式 job） ----------

    def _novel_llm(self):
        """(cfg, scene_cfg)：共用连接 + novel 场景设置。"""
        from . import reports as reports_mod
        from .settings_contract import ai_scene_settings
        cfg = dict(reports_mod.report_settings(self.storage).get("llm") or {})
        cfg["enabled"] = True
        if not cfg.get("api_key"):
            raise ApiError(400, "未配置 AI：请到「设置 → AI 设置」填写 API Key")
        return cfg, ai_scene_settings(self.storage, "novel")

    def _ai_job_id(self) -> str:
        import uuid
        return uuid.uuid4().hex

    def _job_start(self, messages, cfg, temperature, max_tokens, name="novel"):
        from . import reports as reports_mod
        job_id = self._ai_job_id()
        job = {"text": "", "reasoning": "", "done": False, "error": None,
               "lock": threading.Lock()}
        self._ai_jobs()[job_id] = job
        t0 = time.monotonic()
        seen = {"think": False, "text": False}
        model = str((cfg or {}).get("model") or "?")
        log.info("AI job %s 开始调用（%s，模型=%s，max_tokens=%s）",
                 job_id[:8], name, model, max_tokens)

        def _work():
            def on_delta(text, reasoning):
                with job["lock"]:
                    if reasoning and not seen["think"]:
                        seen["think"] = True
                        log.info("AI job %s 已返回思考内容（reasoning 首块）",
                                 job_id[:8])
                    if text and not seen["text"]:
                        seen["text"] = True
                        log.info("AI job %s 已返回正文（正文首块）", job_id[:8])
                    job["text"] = text
                    job["reasoning"] = reasoning
            _, _, err = reports_mod.llm_call_stream(
                messages, cfg, temperature=temperature, max_tokens=max_tokens,
                on_delta=on_delta)
            with job["lock"]:
                if err and not job["text"]:
                    job["error"] = err
                job["done"] = True
                n_text, n_think = len(job["text"]), len(job["reasoning"])
            log.info("AI job %s 完成：耗时 %.1fs，正文 %d 字，思考 %d 字，err=%s",
                     job_id[:8], time.monotonic() - t0, n_text, n_think,
                     err or "-")

        threading.Thread(target=_work, name=f"{name}-{job_id[:6]}",
                         daemon=True).start()
        return job_id

    def novel_ai(self, match, query, body):
        """单次 AI 动作：流式 job，产出经 /api/ai/chat/result 拉取。
        body: {action, novel_uid, chapter_id?, selection?, prompt?}"""
        body = body or {}
        action = str(body.get("action") or "").strip()
        if action not in novels_mod.NOVEL_ACTIONS:
            raise ApiError(400, "未知的小说 AI 动作")
        novel_uid = str(body.get("novel_uid") or "").strip()
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        chapter_id = body.get("chapter_id")
        if chapter_id is not None:
            chapter_id = int(chapter_id)
            if not self.storage.get_chapter(chapter_id):
                raise ApiError(404, "章节不存在")
        system, user, temperature = novels_mod.build_messages(
            self.storage, novel_uid, chapter_id, action,
            selection=str(body.get("selection") or "")[:6000],
            prompt=str(body.get("prompt") or "")[:2000])
        cfg, scene = self._novel_llm()
        cfg = novels_mod.llm_cfg(cfg, action)   # 正文类动作关思考（共享 max_tokens）
        extra = str(scene.get("system_extra") or "").strip()
        if extra:
            system += "\n" + extra
        st = scene.get("temperature")
        if st is not None and st >= 0:
            temperature = st
        job_id = self._job_start(
            [{"role": "system", "content": system},
             {"role": "user", "content": user}],
            cfg, temperature, scene.get("max_tokens") or 16000,
            name=f"novel-{action[:12]}")
        log.info("POST /api/novels/ai → action=%s novel=%s chapter=%s job=%s "
                 "（system %d 字 + user %d 字）",
                 action, novel_uid[:8], chapter_id, job_id[:8],
                 len(system), len(user))
        return 200, {"ok": True, "job_id": job_id}

    def novel_ai_archive(self, match, query, body):
        """人工审完的存档写回：{novel_uid, chapter_id, data}（data=存档 JSON）。"""
        body = body or {}
        novel_uid = str(body.get("novel_uid") or "")
        chapter_id = int(body.get("chapter_id") or 0)
        data = body.get("data")
        if not isinstance(data, dict):
            raise ApiError(400, "存档数据缺失")
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        if not self.storage.get_chapter(chapter_id):
            raise ApiError(404, "章节不存在")
        applied = novels_mod.apply_archive(self.storage, novel_uid,
                                           chapter_id, data)
        return 200, {"ok": True, "applied": applied,
                     "bible": self.storage.list_bible(novel_uid),
                     "chapter": self.storage.get_chapter(chapter_id)}

    # ---------- 批量成书（逐章串行：细纲→正文→存档→审查） ----------

    def _novel_batch_jobs(self) -> dict:
        jobs = getattr(self, "_novel_batch_store", None)
        if jobs is None:
            jobs = {}
            self._novel_batch_store = jobs
        return jobs

    def novel_batch_start(self, match, query, body):
        body = body or {}
        novel_uid = match.group(1)
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        if self._novel_batch_jobs().get(novel_uid, {}).get("running"):
            raise ApiError(400, "这本书已有批量生成在进行")
        chapters = self.storage.list_chapters(novel_uid)
        if not chapters:
            raise ApiError(400, "还没有章节，先建章再批量生成")
        frm = int(body.get("from") or 1)
        to = int(body.get("to") or len(chapters))
        frm, to = max(1, frm), min(max(1, to), len(chapters))
        if frm > to:
            raise ApiError(400, "章节范围无效")
        auto_review = bool(body.get("auto_review", True))
        targets = chapters[frm - 1:to]
        job = {
            "novel_uid": novel_uid, "running": True, "stop": False,
            "total": len(targets), "done_ch": 0, "current_id": None,
            "current_title": "", "chars": 0, "phase": "", "issues": [],
            "error": None, "done": False,
            # 生成过程（对话泡展示）：live=当前阶段的流式输出，messages=已完成步骤
            "live": None, "messages": [],
        }
        self._novel_batch_jobs()[novel_uid] = job
        cfg, scene = self._novel_llm()

        def _work():
            try:
                for ch in targets:
                    if job["stop"]:
                        break
                    job["current_id"] = ch["id"]
                    job["current_title"] = ch["title"] or f"第{_ch_no(chapters, ch)}章"
                    job["chars"] = 0
                    self._batch_one_chapter(job, novel_uid, ch["id"], cfg,
                                            scene, auto_review)
                    job["done_ch"] += 1
            except Exception as e:   # noqa: BLE001 - 批量长任务兜底
                job["error"] = str(e)
            finally:
                job["running"] = False
                job["done"] = True

        threading.Thread(target=_work, name=f"novel-batch-{novel_uid[:6]}",
                         daemon=True).start()
        return 200, {"ok": True}

    def _batch_one_chapter(self, job, novel_uid, chapter_id, cfg, scene,
                           auto_review):
        from . import reports as reports_mod

        def call(action, temperature, max_tokens=None):
            system, user, temp = novels_mod.build_messages(
                self.storage, novel_uid, chapter_id, action)
            extra = str(scene.get("system_extra") or "").strip()
            if extra:
                system += "\n" + extra
            st = scene.get("temperature")
            if st is not None and st >= 0:
                temperature = st
            if max_tokens is None:
                max_tokens = scene.get("max_tokens") or 16000
            job["live"] = None   # 非流式步骤：泡里只留阶段标签，不挂上一步的文本
            text, err = reports_mod.llm_call(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}],
                novels_mod.llm_cfg(cfg, action),
                temperature=temperature, max_tokens=max_tokens)
            if err and not text:
                raise RuntimeError(f"{action} 失败：{err}")
            _push_batch_msg(job, _PHASE_LABEL.get(action, action), text)
            return text

        # ① 章节卡：没有就自动起草（批量信任模式，不等人审）
        ch = self.storage.get_chapter(chapter_id)
        job["phase"] = "细纲"
        if not ch.get("card") or not ch["card"].get("characters"):
            card_txt = call("chapter_card", 0.6)
            card = novels_mod.parse_json_block(card_txt)
            if isinstance(card, dict) and card.get("characters"):
                self.storage.update_chapter(
                    chapter_id,
                    title=str(card.get("title") or ch["title"])[:200],
                    outline=str(card.get("outline") or ch["outline"])[:500],
                    card=card)
        # ② 正文（流式进度）
        job["phase"] = "正文"
        system, user, temperature = novels_mod.build_messages(
            self.storage, novel_uid, chapter_id, "gen_chapter")
        extra = str(scene.get("system_extra") or "").strip()
        if extra:
            system += "\n" + extra
        st = scene.get("temperature")
        if st is not None and st >= 0:
            temperature = st
        box = {"text": ""}

        def on_delta(text, reasoning):
            box["text"] = text
            job["chars"] = len(text)
            # 实时喂给对话泡：截尾控体积，前端贴底跟随
            job["live"] = {"label": "正文",
                           "text": (text or "")[-1600:],
                           "reasoning": (reasoning or "")[-1400:]}

        _, _, err = reports_mod.llm_call_stream(
            [{"role": "system", "content": system},
             {"role": "user", "content": user}],
            novels_mod.llm_cfg(cfg, "gen_chapter"), temperature=temperature,
            max_tokens=scene.get("max_tokens") or 16000, on_delta=on_delta)
        body_text = (box["text"] or "").strip()
        if not body_text:
            raise RuntimeError(f"正文生成失败：{err or 'LLM 返回为空'}")
        job["live"] = None
        _push_batch_msg(job, "正文", body_text)
        # 模型只用单换行分段时，Markdown 渲染会合并成一段——统一升级双换行
        body_text = re.sub(r"(?<!\n)\n(?!\n)", "\n\n", body_text)
        self.storage.update_chapter(
            chapter_id, body=novels_mod.strip_meta_tail(body_text))
        # ③ 存档（批量信任模式自动写回；解析失败兜底补章摘要，摘要链不断）
        job["phase"] = "存档"
        archive_txt = call("archive", 0.2)
        data = novels_mod.parse_json_block(archive_txt)
        if isinstance(data, dict) and data.get("summary"):
            novels_mod.apply_archive(self.storage, novel_uid, chapter_id, data)
        else:
            summary_txt = call("chapter_summary", 0.3)
            self.storage.update_chapter(chapter_id, summary=summary_txt[:2000])
        # ④ 一致性审查（结论落章节列持久化，同时累积到批次报告）
        if auto_review and not job["stop"]:
            job["phase"] = "审查"
            review_txt = call("review", 0.2)
            review = novels_mod.parse_json_block(review_txt)
            if isinstance(review, dict):
                its = review.get("issues") or []
                self.storage.update_chapter(chapter_id, issues=its)
                for it in its:
                    job["issues"].append({"chapter": job["current_title"],
                                          **{k: it.get(k) for k in
                                             ("type", "detail", "quote")}})

    # ---------- 一段简述生成整本书框架（总纲→设定→伏笔→卷纲+细纲→章节落位） ----------

    def novel_generate_all(self, match, query, body):
        premise = str((body or {}).get("premise") or "").strip()[:2000]
        if not premise:
            raise ApiError(400, "请先写一段小说简述（题材/主角/核心冲突）")
        novel_uid = match.group(1)
        novel = self.storage.get_novel(novel_uid)
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        style = str((body or {}).get("style") or "").strip()
        length_type = str((body or {}).get("length_type") or "").strip()
        if style or length_type:
            self.storage.update_novel(
                novel_uid, style=style or None, length_type=length_type or None)
            novel = self.storage.get_novel(novel_uid)
        if self._novel_batch_jobs().get(novel_uid, {}).get("running"):
            raise ApiError(400, "这本书已有生成任务在进行")
        steps = ["生成总纲", "生成人物与世界观", "规划长线伏笔",
                 "生成分卷大纲与第一卷细纲", "章节落位"]
        job = {"kind": "gen", "running": True, "done": False, "error": None,
               "step_idx": 0, "steps": steps, "stop": False,
               "lock": threading.Lock(), "messages": [], "live": None}
        self._novel_batch_jobs()[novel_uid] = job
        cfg, scene = self._novel_llm()

        def _work():
            try:
                from . import reports as reports_mod

                def llm(label, action, prompt="", temperature=0.7, max_tokens=None):
                    """流式执行一步，实时内容写进 job 供对话泡展示。"""
                    system, user, temp = novels_mod.build_messages(
                        self.storage, novel_uid, None, action, prompt=prompt)
                    extra = str(scene.get("system_extra") or "").strip()
                    if extra:
                        system += "\n" + extra
                    st = scene.get("temperature")
                    if st is not None and st >= 0:
                        temperature = st
                    if max_tokens is None:
                        max_tokens = scene.get("max_tokens") or 16000
                    live = {"label": label, "text": "", "reasoning": ""}
                    with job["lock"]:
                        job["live"] = live

                    def on_delta(text, reasoning):
                        with job["lock"]:
                            live["text"] = text
                            live["reasoning"] = reasoning

                    text, reasoning, err = reports_mod.llm_call_stream(
                        [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
                        novels_mod.llm_cfg(cfg, action),
                        temperature=temperature, max_tokens=max_tokens,
                        on_delta=on_delta)
                    if err and not text:
                        raise RuntimeError(f"{label}失败：{err}")
                    with job["lock"]:
                        job["messages"].append(
                            {"label": label, "text": text, "reasoning": reasoning})
                        job["live"] = None
                    return text

                def llm_json(action, retries=1, temperature=0.7):
                    hint = ""
                    for attempt in range(retries + 1):
                        text = llm(action, prompt=hint, temperature=temperature)
                        data = novels_mod.parse_json_block(text)
                        if isinstance(data, dict):
                            return data
                        hint = ("上次输出无法解析为 JSON，请严格只输出一个 JSON 对象，"
                                "不要任何解释文字。")
                    return None

                # ① 总纲
                job["step_idx"] = 0
                syn = llm("生成总纲", "synopsis_draft", prompt=premise, temperature=0.7)
                self.storage.update_novel(novel_uid, synopsis=syn[:20000])

                # ② 人物与世界观
                job["step_idx"] = 1
                bible = None
                for attempt in range(2):
                    hint = "" if attempt == 0 else (
                        "上次输出无法解析为 JSON，请严格只输出一个 JSON 对象。")
                    bible_text = llm("生成人物与世界观", "bible_from_synopsis",
                                     prompt=hint, temperature=0.7)
                    bible = novels_mod.parse_json_block(bible_text)
                    if isinstance(bible, dict):
                        break
                if not isinstance(bible, dict):
                    raise RuntimeError("设定集生成解析失败，请重试")
                if not bible:
                    raise RuntimeError("设定集生成解析失败，请重试")
                for c in (bible.get("characters") or [])[:8]:
                    name = str(c.get("name") or "").strip()
                    if not name:
                        continue
                    self.storage.add_bible(
                        novel_uid, "character", name[:100],
                        str(c.get("desc") or "")[:4000],
                        {"role": str(c.get("role") or "配角"),
                         "aliases": [str(a)[:50] for a in (c.get("aliases") or [])][:6],
                         "goals": c.get("goals") if isinstance(c.get("goals"), dict) else {},
                         "secrets": str(c.get("secrets") or "")[:1000],
                         "weaknesses": str(c.get("weaknesses") or "")[:1000],
                         "speech": str(c.get("speech") or "")[:500]})
                for w in (bible.get("worlds") or [])[:6]:
                    wname = str(w.get("name") or "").strip()
                    if not wname:
                        continue
                    self.storage.add_bible(
                        novel_uid, "world", wname[:100],
                        str(w.get("content") or "")[:4000],
                        {"rules": str(w.get("rules") or "")[:1000]}
                        if w.get("rules") else {})

                # ③ 长线伏笔（规划态，未埋设）
                job["step_idx"] = 2
                for f in (bible.get("foreshadows") or [])[:8]:
                    fname = str(f.get("name") or "").strip()
                    if not fname:
                        continue
                    try:
                        strength = max(1, min(10, int(f.get("strength") or 5)))
                    except (TypeError, ValueError):
                        strength = 5
                    self.storage.add_bible(
                        novel_uid, "foreshadow", fname[:100],
                        str(f.get("content") or "")[:2000],
                        {"status": "planned",
                         "fb": novels_mod.next_fb_no(self.storage, novel_uid),
                         "strength": strength,
                         "suggest_pos": str(f.get("suggest_pos") or "")[:200]})

                # ④ 分卷大纲 + 第一卷细纲
                job["step_idx"] = 3
                plan = None
                for attempt in range(2):
                    hint = "" if attempt == 0 else (
                        "上次输出无法解析为 JSON，请严格只输出一个 JSON 对象。")
                    plan_text = llm("生成分卷大纲与第一卷细纲", "book_plan",
                                    prompt=hint, temperature=0.7)
                    plan = novels_mod.parse_json_block(plan_text)
                    if isinstance(plan, dict):
                        break
                if not plan or not isinstance(plan.get("chapters"), list):
                    raise RuntimeError("章节细纲生成解析失败，请重试")
                volumes = plan.get("volumes") or []
                if volumes:
                    self.storage.update_novel(novel_uid, volumes=volumes)

                # ⑤ 章节落位
                job["step_idx"] = 4
                created = self.storage.list_chapters(novel_uid)
                start_idx = len(created)
                for i, ch in enumerate(plan["chapters"][:40], 1):
                    vidx = int(ch.get("volume_idx") or 1)
                    title = str(ch.get("title") or f"第{start_idx + i}章")[:200]
                    new_ch = self.storage.add_chapter(
                        novel_uid, title=title,
                        outline=str(ch.get("outline") or "")[:500],
                        volume_idx=vidx)
                    card = {k: ch.get(k) for k in
                            ("characters", "scene", "conflict", "suspense",
                             "turn", "target_words", "foreshadow_ops", "time_place")
                            if ch.get(k) is not None}
                    self.storage.update_chapter(new_ch["id"], card=card)
            except Exception as e:   # noqa: BLE001 - 长任务兜底
                job["error"] = str(e)
            finally:
                job["running"] = False
                job["done"] = True

        threading.Thread(target=_work, name=f"novel-gen-{novel_uid[:6]}",
                         daemon=True).start()
        return 200, {"ok": True}

    def novel_plan_volume(self, match, query, body):
        """为本卷生成章节细纲并落位新章节（后台任务）。
        body: {volume_idx, count?}"""
        body = body or {}
        novel_uid = match.group(1)
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        cur = self._novel_batch_jobs().get(novel_uid, {})
        if cur.get("running"):
            raise ApiError(400, "这本书已有生成任务在进行")
        volume_idx = int(body.get("volume_idx") or 1)
        try:
            count = max(5, min(20, int(body.get("count") or 12)))
        except (TypeError, ValueError):
            count = 12
        job = {"kind": "plan", "running": True, "done": False, "error": None,
               "step_idx": 0, "steps": [f"生成第{volume_idx}卷章节细纲",
                                        "章节落位"], "stop": False,
               "volume_idx": volume_idx, "created": 0}
        self._novel_batch_jobs()[novel_uid] = job
        cfg, scene = self._novel_llm()

        def _work():
            try:
                from . import reports as reports_mod
                system, user, temp = novels_mod.build_messages(
                    self.storage, novel_uid, None, "volume_plan",
                    prompt=str(volume_idx))
                extra = str(scene.get("system_extra") or "").strip()
                if extra:
                    system += "\n" + extra
                st = scene.get("temperature")
                if st is not None and st >= 0:
                    temp = st
                job["step_idx"] = 0
                text, err = reports_mod.llm_call(
                    [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
                    novels_mod.llm_cfg(cfg, "volume_plan"),
                    temperature=temp,
                    max_tokens=scene.get("max_tokens") or 16000)
                if err and not text:
                    raise RuntimeError(f"细纲生成失败：{err}")
                data = novels_mod.parse_json_block(text)
                chapters = (data or {}).get("chapters")
                if not isinstance(chapters, list) or not chapters:
                    raise RuntimeError("细纲解析失败，请重试")
                job["step_idx"] = 1
                for ch in chapters[:count + 8]:
                    vidx = int(ch.get("volume_idx") or volume_idx)
                    title = str(ch.get("title") or "")[:200]
                    new_ch = self.storage.add_chapter(
                        novel_uid, title=title,
                        outline=str(ch.get("outline") or "")[:500],
                        volume_idx=vidx)
                    card = {k: ch.get(k) for k in
                            ("characters", "scene", "conflict", "suspense",
                             "turn", "target_words", "foreshadow_ops", "time_place")
                            if ch.get(k) is not None}
                    self.storage.update_chapter(new_ch["id"], card=card)
                    job["created"] += 1
            except Exception as e:   # noqa: BLE001
                job["error"] = str(e)
            finally:
                job["running"] = False
                job["done"] = True

        threading.Thread(target=_work, name=f"novel-plan-{novel_uid[:6]}",
                         daemon=True).start()
        return 200, {"ok": True}

    def novel_gen_status(self, match, query, body):
        job = self._novel_batch_jobs().get(match.group(1))
        if not job or job.get("kind") not in ("gen", "plan"):
            raise ApiError(404, "没有生成任务")
        out = {k: job.get(k) for k in
               ("running", "done", "error", "step_idx", "steps")}
        if job.get("kind") == "plan":
            out["created"] = job.get("created", 0)
        if job.get("kind") == "gen":
            # 对话泡内容：已完成步骤 + 正在生成的一步（各自截断控体积）
            out["messages"] = [
                {"label": m.get("label"),
                 "text": (m.get("text") or "")[:1600],
                 "reasoning": (m.get("reasoning") or "")[-1400:]}
                for m in (job.get("messages") or [])]
            live = job.get("live")
            out["live"] = live and {
                "label": live.get("label"),
                "text": (live.get("text") or "")[-1600:],
                "reasoning": (live.get("reasoning") or "")[-1400:]} or None
        return 200, {"ok": True, **out}

    def novel_batch_status(self, match, query, body):
        job = self._novel_batch_jobs().get(match.group(1))
        if not job:
            raise ApiError(404, "没有批量生成任务")
        return 200, {"ok": True, **{k: job.get(k) for k in
                                    ("running", "total", "done_ch", "current_id",
                                     "current_title", "chars", "phase", "issues",
                                     "error", "done", "live", "messages")}}

    def novel_batch_stop(self, match, query, body):
        job = self._novel_batch_jobs().get(match.group(1))
        if not job:
            raise ApiError(404, "没有批量生成任务")
        job["stop"] = True
        return 200, {"ok": True}
