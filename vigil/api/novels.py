"""小说（AI 长篇写作）的 HTTP 层：书/章节/设定集 CRUD + AI 动作 + 批量成书队列。

AI 动作走统一 job 机制（复用 AiApiMixin 的 _ai_jobs，前端照旧轮询
/api/ai/chat/result）；批量成书是独立的长任务（逐章串行：细纲→正文→存档→审查）。
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
import uuid

from .common import ApiError
from .. import novels as novels_mod

log = logging.getLogger("vigil.novels")

# 正文改动后的自动重评：防抖时长 + 每章一个待跑定时器（同一章连续改只跑最后一次）
_AUTO_REVIEW_DELAY = 15.0
_AUTO_REVIEW_TIMERS: dict = {}
_AUTO_REVIEW_LOCK = threading.Lock()


def _pref_key(text: str) -> str:
    """偏好的去重键：抹掉空白与标点，同一句话的写法变体只算一条。"""
    return re.sub(r"[\s，。、,.!！?？;；:：\"'“”‘’()（）【】\[\]《》<>—-]+",
                  "", str(text or "")).lower()

# 封面图片魔数 → 扩展名（与头像同一套判定；GIF 不压缩，保留动图）
_COVER_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "png"),
    (b"\xff\xd8\xff", "jpg"),
    (b"GIF87a", "gif"),
    (b"GIF89a", "gif"),
)


def cover_ext_of(data: bytes) -> str:
    """按文件头认图片类型；认不出返回空串（调用方报错）。"""
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    for magic, ext in _COVER_MAGIC:
        if data.startswith(magic):
            return ext
    return ""


def cover_ctype_of(data: bytes) -> str:
    """按文件头给 Content-Type（流式回图用）。"""
    ext = cover_ext_of(data)
    return {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif",
            "webp": "image/webp"}.get(ext, "application/octet-stream")


def _ch_no(chapters: list, ch: dict) -> int:
    for i, r in enumerate(chapters, 1):
        if r["id"] == ch["id"]:
            return i
    return 0


def _as_int(v, default=1):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


# 批量生成的阶段 → 对话泡里的标签
_PHASE_LABEL = {"chapter_card": "细纲", "archive": "存档", "review": "审查",
                "chapter_summary": "摘要", "verify_chapter": "评审",
                "polish_chapter": "润色"}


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
            style_ref=str(body.get("style_ref") or ""),
            pov=str(body.get("pov") or ""),
            length_type=str(body.get("length_type") or ""))
        return 200, {"novel": novel}

    def novel_get(self, match, query, body):
        novel = self.storage.get_novel(match.group(1))
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        query = query or {}
        if "chapter" in query:
            # 轻量模式（前端默认走这里）：正文只带 ?chapter=章id 指定的那一章，
            # 其余章节是轻量行——全书正文整包回传是 MB 级 JSON，不划算。
            # 不带 chapter 参数 = 老契约，全量返回（兼容旧调用与测试）。
            raw = (query.get("chapter") or [""])[0]
            try:
                keep = int(str(raw).strip())
            except (TypeError, ValueError):
                keep = 0
            chapters = self.storage.list_chapters(novel["uid"], with_body=False)
            full = self.storage.get_chapter(keep) if keep else None
            if full and full.get("novel_uid") == novel["uid"]:
                chapters = [full if c["id"] == keep else c for c in chapters]
        else:
            chapters = self.storage.list_chapters(novel["uid"])
        return 200, {"novel": novel, "chapters": chapters,
                     "bible": self.storage.list_bible(novel["uid"])}

    def novel_health(self, match, query, body):
        """工作台总览：统计数据 + 风险清单（悬空伏笔/低匹配/未归档…）。"""
        novel_uid = match.group(1)
        novel = self.storage.get_novel(novel_uid)
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        chapters = self.storage.list_chapters(novel_uid, with_body=False)
        bible = self.storage.list_bible(novel_uid)
        fbs = novels_mod.open_foreshadows(self.storage, novel_uid)
        # 空章的 pay 名单（排期表）
        scheduled = set()
        for r in chapters:
            ops = (r.get("card") or {}).get("foreshadow_ops") or {}
            for n in novels_mod._fb_names(ops.get("pay") or []):
                scheduled.add(n)

        words = sum(int(r.get("word_count") or 0) for r in chapters)
        empty = sum(1 for r in chapters if not (r.get("word_count") or 0))
        no_card = sum(1 for r in chapters if not (r.get("card") or {}).get("characters"))
        no_summary = sum(1 for r in chapters
                         if (r.get("word_count") or 0)
                         and not (r.get("summary") or "").strip())
        # 匹配度：只统计「不是陈旧分」的章；改过正文的那些单列待重评
        matches, match_stale = [], 0
        for r in chapters:
            cd = r.get("card") or {}
            m = cd.get("match_score")
            if not isinstance(m, (int, float)):
                continue
            if cd.get("match_score_stale"):
                match_stale += 1
            else:
                matches.append(m)
        issue_n = sum(len(r.get("issues") or []) for r in chapters)
        chars = sum(1 for c in bible if c.get("category") == "character")
        worlds = sum(1 for c in bible if c.get("category") == "world")

        risks = []
        for f in fbs:
            if not novels_mod.fb_must_pay(f.get("strength")):
                # 点缀性钩子：允许只埋不收，不报悬空/陈旧
                continue
            if f["name"] not in scheduled:
                risks.append({
                    "level": "high" if (f.get("strength") or 5) >= 7 else "mid",
                    "kind": "orphan_fb",
                    "text": f"伏笔「{f['name']}」未排进任何空章的回收计划，悬空风险",
                })
            else:
                # 已排期但埋设章号很久以前
                p = f.get("planted_ch")
                if p and len(chapters) - int(p) >= 10:
                    risks.append({
                        "level": "mid", "kind": "stale_fb",
                        "text": f"伏笔「{f['name']}」已埋 {len(chapters) - int(p)} 章未收",
                    })
        # 时间死线：逼近/到期未兑现都要报——死线是张力源，不能静默过期
        written = sum(1 for r in chapters if (r.get("word_count") or 0))
        for a in novels_mod.timeline_anchors(self.storage, novel_uid):
            if a.get("done") or not a.get("by_chapter"):
                continue
            left = int(a["by_chapter"]) - written
            if left <= 0:
                risks.append({
                    "level": "high", "kind": "deadline",
                    "text": f"时间死线「{a['name']}」已到期（第 {a['by_chapter']} 章前须兑现）"
                            f"仍未标记兑现",
                })
            elif left <= 3:
                risks.append({
                    "level": "mid", "kind": "deadline",
                    "text": f"时间死线「{a['name']}」逼近：距兑现只剩 {left} 章",
                })
        # 候选池：一次性细节本就该沉底；堆积太多说明存档登记太滥，提示清理
        cands = [c for c in self.storage.list_bible(novel_uid, "foreshadow")
                 if (c.get("extras") or {}).get("status") == "candidate"]
        if len(cands) >= 6:
            risks.append({
                "level": "low", "kind": "candidate_pool",
                "text": f"候选伏笔 {len(cands)} 条从未被再提起——"
                        f"一次性的细节本就该沉底，可在设定里清理",
            })
        # 细纲跑道：坑没收完又快没章可写 → 提示扩容
        # （自动补位只兜「无章可写」死锁，扩几章由结构复盘决定）
        unwritten = len(chapters) - written
        if str(novel.get("status") or "drafting") == "drafting" \
                and unwritten <= 2 \
                and any(novels_mod.fb_must_pay(f.get("strength")) for f in fbs):
            risks.append({
                "level": "mid", "kind": "runway",
                "text": f"细纲将尽：只剩 {unwritten} 章可写，必收伏笔还没收完"
                        f"——说「结构复盘」扩几章",
            })
        # 全书审读报告：跨章问题直接进风险清单（卷末复盘的产出不能躺在库里睡觉）
        review = novel.get("book_review") or {}
        for it in (review.get("issues") or [])[:6]:
            chs = "、".join(f"第{x}章" for x in (it.get("chapters") or [])[:4])
            risks.append({
                "level": "high" if it.get("type") in ("timeline", "rule") else "mid",
                "kind": "book_review",
                "text": f"全书审读：{chs}{chs and '：' or ''}"
                        f"{str(it.get('detail') or '')[:80]}",
            })
        for i, r in enumerate(chapters, 1):
            cd = r.get("card") or {}
            sc = cd.get("match_score")
            stale = bool(cd.get("match_score_stale"))
            if isinstance(sc, (int, float)) and stale:
                # 陈旧分不报「匹配度低」（那版正文已经不在了），只提醒该重评
                risks.append({
                    "level": "mid", "kind": "match_stale",
                    "text": f"第{i}章《{r.get('title') or ''}》正文改过，"
                            f"匹配度 {int(sc)}% 是改动前的——重新审查可刷新",
                })
            elif isinstance(sc, (int, float)) and sc < 70:
                risks.append({
                    "level": "high" if sc < 50 else "mid",
                    "kind": "low_match",
                    "text": f"第{i}章《{r.get('title') or ''}》细纲匹配度仅 {int(sc)}%",
                })
            n_iss = len(r.get("issues") or [])
            if n_iss:
                risks.append({
                    "level": "mid", "kind": "open_issues",
                    "text": f"第{i}章《{r.get('title') or ''}》还有 {n_iss} 个审查问题待处理",
                })
            if (r.get("word_count") or 0) and not (r.get("summary") or "").strip():
                risks.append({
                    "level": "low", "kind": "unarchived",
                    "text": f"第{i}章《{r.get('title') or ''}》有正文但未归档（缺摘要/时间线）",
                })
        if empty and words == 0:
            risks.append({"level": "mid", "kind": "all_empty",
                          "text": f"{empty} 章均为空，先生成或导入正文"})

        return 200, {"ok": True, "stats": {
            "chapters": len(chapters), "words": words, "empty": empty,
            "no_card": no_card, "no_summary": no_summary,
            "match_avg": round(sum(matches) / len(matches), 1) if matches else None,
            "match_n": len(matches), "match_stale": match_stale,
            "issues": issue_n,
            "characters": chars, "worlds": worlds,
            "open_fb": len(fbs), "scheduled_fb": len(scheduled),
        }, "risks": risks[:30]}

    def novel_update(self, match, query, body):
        body = body or {}
        uid = match.group(1)
        note = None
        volumes = body.get("volumes") if "volumes" in body else None
        if isinstance(volumes, list):
            # 篇幅档位硬闸：短篇=1 卷……模型/前端给超了都在这里截（提示词只是软约束）
            cur = self.storage.get_novel(uid) or {}
            length_type = (body.get("length_type")
                           if "length_type" in body else None) \
                or cur.get("length_type")
            vols, note = novels_mod.clamp_volumes(
                {"length_type": length_type}, volumes)
            if note:
                log.info("novel_update %s：%s", uid[:8], note)
            volumes = vols
        if "style_ref" in body:
            ref = str(body.get("style_ref") or "").strip()
            if ref and not self.storage.get_style(ref):
                raise ApiError(400, "参考风格不存在或已删除")
        novel = self.storage.update_novel(
            uid,
            title=body.get("title") if "title" in body else None,
            author=body.get("author") if "author" in body else None,
            genre=body.get("genre") if "genre" in body else None,
            style=body.get("style") if "style" in body else None,
            style_ref=body.get("style_ref") if "style_ref" in body else None,
            length_type=body.get("length_type") if "length_type" in body else None,
            pov=body.get("pov") if "pov" in body else None,
            synopsis=body.get("synopsis") if "synopsis" in body else None,
            volumes=volumes,
            status=body.get("status") if "status" in body else None)
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        return 200, {"novel": novel, "clamp_note": note}

    def novel_delete(self, match, query, body):
        novel = self.storage.delete_novel(match.group(1))
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        return 200, {"ok": True}

    # ---------- 参考风格库（上传范文 → AI 总结 / 自己定；书可引用） ----------

    def novel_style_list(self, match, query, body):
        return 200, {"items": self.storage.list_styles()}

    def novel_style_create(self, match, query, body):
        body = body or {}
        name = str(body.get("name") or "").strip()
        if not name:
            raise ApiError(400, "请先给这份风格起个名字")
        row = self.storage.add_style(
            name=name, card=str(body.get("card") or ""),
            note=str(body.get("note") or ""), samples=body.get("samples") or [])
        return 200, {"style": row}

    def novel_style_update(self, match, query, body):
        body = body or {}
        uid = match.group(1)
        if not self.storage.get_style(uid):
            raise ApiError(404, "风格不存在或已删除")
        row = self.storage.update_style(
            uid,
            name=body.get("name") if "name" in body else None,
            card=body.get("card") if "card" in body else None,
            note=body.get("note") if "note" in body else None,
            samples=body.get("samples") if "samples" in body else None)
        return 200, {"style": row}

    def novel_style_delete(self, match, query, body):
        if not self.storage.delete_style(match.group(1)):
            raise ApiError(404, "风格不存在或已删除")
        return 200, {"ok": True}

    def novel_style_digest(self, match, query, body):
        """范文 → 风格说明书（只总结不落库：UI 里可改完再保存）。

        connection_id / thinking 可选：这一次总结用哪条连接、要不要开思考
        （不传就跟随「设置 → 小说 AI」）。"""
        body = body or {}
        samples = body.get("samples") or []
        if not samples:
            raise ApiError(400, "请先上传或粘贴参考文章")
        info: dict = {}
        card, err = novels_mod.digest_style(
            self.storage, samples, str(body.get("note") or ""),
            connection_id=str(body.get("connection_id") or ""),
            thinking=str(body.get("thinking") or ""), meta=info)
        if not card:
            raise ApiError(400, f"风格总结失败：{err or '模型没有返回内容'}")
        return 200, {"card": card, "skipped": info.get("skipped") or []}

    # ---------- 封面（JSON 上传 base64 → 落盘，图片走独立流路由） ----------

    COVER_MAX_BYTES = 20_000_000        # 原图上限（本机自用，够大但别失控）
    COVER_MAX_SIDE = (720, 960)         # 有 Pillow 就压到这个上限内（封面不用原图）

    def _cover_dir(self) -> str:
        base = os.path.dirname(os.path.abspath(self.storage.path))
        if base == ":memory:" or not base:
            base = os.path.join(os.path.expanduser("~"), ".daymark")
        path = os.path.join(base, "novels", "covers")
        os.makedirs(path, exist_ok=True)
        return path

    def novel_cover_file(self, novel) -> str:
        """封面绝对路径（只认文件名，挡目录穿越）；没有/非法返回空串。"""
        name = str((novel or {}).get("cover") or "")
        if not name or "/" in name or "\\" in name or name.startswith("."):
            return ""
        return os.path.join(self._cover_dir(), name)

    @classmethod
    def _process_cover_bytes(cls, data: bytes, ext: str) -> tuple:
        """有 Pillow 就等比压到 COVER_MAX_SIDE 内转 JPEG；没有/失败就原样存。"""
        if ext == "gif":
            return data, ext                    # 动图保留原样，压缩会丢帧
        try:
            from PIL import Image
        except ImportError:
            return data, ext
        import io
        try:
            im = Image.open(io.BytesIO(data))
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            im.thumbnail(cls.COVER_MAX_SIDE, Image.LANCZOS)
            buf = io.BytesIO()
            im.save(buf, format="JPEG", quality=88, optimize=True)
            out = buf.getvalue()
            if len(out) >= len(data):
                return data, ext                # 压不小就保留原图
            return out, "jpg"
        except Exception:
            return data, ext

    def _decode_cover_image(self, raw: str) -> tuple:
        import base64
        s = (raw or "").strip()
        if not s:
            raise ApiError(400, "请选择封面图片")
        if "," in s and s.lower().startswith("data:"):
            s = s.split(",", 1)[1]
        s = "".join(s.split())
        try:
            data = base64.b64decode(s, validate=False)
        except Exception:
            raise ApiError(400, "图片数据不是合法的 Base64")
        if len(data) < 8:
            raise ApiError(400, "图片数据无效")
        if len(data) > self.COVER_MAX_BYTES:
            raise ApiError(400, "图片过大，请选择 20MB 以内的图片")
        ext = cover_ext_of(data)
        if not ext:
            raise ApiError(400, "仅支持 PNG / JPEG / WebP / GIF 封面")
        return self._process_cover_bytes(data, ext)

    def _drop_cover_file(self, novel):
        path = self.novel_cover_file(novel)
        if path:
            try:
                os.remove(path)
            except OSError:
                pass

    def novel_cover_upload(self, match, query, body):
        """换封面：写新文件 → 更新列 → 删旧文件（旧文件名带令牌，删干净不留垃圾）。"""
        uid = match.group(1)
        novel = self.storage.get_novel(uid)
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        data, ext = self._decode_cover_image((body or {}).get("image") or "")
        name = f"cover-{uuid.uuid4().hex[:12]}.{ext}"
        with open(os.path.join(self._cover_dir(), name), "wb") as f:
            f.write(data)
        old = novel
        updated = self.storage.update_novel(uid, cover=name)
        self._drop_cover_file(old)
        return 200, {"ok": True, "bytes": len(data), "novel": updated}

    def novel_cover_delete(self, match, query, body):
        uid = match.group(1)
        novel = self.storage.get_novel(uid)
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        updated = self.storage.update_novel(uid, cover="")
        self._drop_cover_file(novel)
        return 200, {"ok": True, "novel": updated}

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
        ch_id = int(match.group(1))
        # 空正文写入保护：这章还有正文时拒绝把 body 写成空——那一定是前端拿着
        # 空编辑器来保存的故障态（历史上真把整章写没过），写下去就是丢稿。
        # 真要清空走「重写」（prepare_rewrite 有明确清场 + 回滚），别用普通保存。
        new_body = body.get("body") if "body" in body else None
        if isinstance(new_body, str) and not new_body.strip():
            cur = self.storage.get_chapter(ch_id)
            if cur and str(cur.get("body") or "").strip():
                raise ApiError(
                    409,
                    "这次保存会把整章正文写成空的，已拦下（服务端正文保持原样）。"
                    "确实要清空这一章的话，请用「重写」走清场流程。")
        # 套话（零 LLM）确定性并入问题清单：产品要求「正文不能有 AI 味」，
        # 不能只靠评审模型报。两条链（前端写整章闭环 / 服务端）的结论都从这里落，
        # 所以放在这一层最省事：查一遍黑名单，命中就并入（同条目去重）。
        its_in = body.get("issues") if "issues" in body else None
        if isinstance(its_in, list):
            try:
                seen = {(str(x.get("type") or ""), str(x.get("item") or x.get("detail") or ""))
                        for x in its_in if isinstance(x, dict)}
                scan_now = novels_mod.scan_ai_cliches(
                    (self.storage.get_chapter(ch_id) or {}).get("body") or "")
                scan_now += novels_mod.scan_repetition(
                    (self.storage.get_chapter(ch_id) or {}).get("body") or "")
                extra = [x for x in scan_now
                    if (str(x.get("type") or ""),
                        str(x.get("item") or x.get("detail") or "")) not in seen]
                if extra:
                    its_in = list(its_in) + extra
            except Exception as e:   # noqa: BLE001 - 扫描失败不影响保存
                log.debug("保存时扫描套话/重复失败（跳过）：%s", e)
        ch = self.storage.update_chapter(
            ch_id,
            title=body.get("title") if "title" in body else None,
            outline=body.get("outline") if "outline" in body else None,
            card=body.get("card") if "card" in body else None,
            summary=body.get("summary") if "summary" in body else None,
            timeline=body.get("timeline") if "timeline" in body else None,
            body=body.get("body") if "body" in body else None,
            status=body.get("status") if "status" in body else None,
            volume_idx=body.get("volume_idx") if "volume_idx" in body else None,
            issues=its_in)
        if not ch:
            raise ApiError(404, "章节不存在")
        if "issues" in body and isinstance(body.get("issues"), list):
            # 细纲匹配度统一由服务端按最终结论计算——前端各算一份会漂移。
            # 前端若把评审模型的自评一并回传（verify_chapter 的 score），
            # 就存下来做交叉校验；不传就把上一版自评清掉。
            cno = novels_mod.chapter_global_no(
                self.storage, ch["novel_uid"], ch["id"]) or None
            card = dict(ch.get("card") or {})
            card["match_score"] = novels_mod.card_match_score(
                card, ch.get("issues") or [], cno)
            card.pop("match_score_stale", None)
            try:
                ai = int(body.get("match_score_ai"))
            except (TypeError, ValueError):
                ai = None
            if ai is None or not (0 <= ai <= 100):
                card.pop("match_score_ai", None)
            else:
                card["match_score_ai"] = ai
            ch = self.storage.update_chapter(ch["id"], card=card)
        # 正文真变了（stale 只会因真实改动产生）且这次没回传评审结论 →
        # 排一次「防抖自动重评」：连续编辑只跑最后一次，分数自动回到最新，
        # 用户不必手动点「审查」；没变的话上面根本没标 stale，也就不会排队。
        if body.get("body") is not None and "issues" not in body \
                and (ch.get("card") or {}).get("match_score_stale"):
            self._schedule_auto_review(ch["novel_uid"], ch["id"])
        return 200, {"chapter": ch}

    # ---- 正文改动后的防抖自动重评（让「待重评」自己恢复成最新分）----
    def _schedule_auto_review(self, novel_uid: str, chapter_id: int,
                             delay: float = _AUTO_REVIEW_DELAY):
        """同章连续改动只保留最后一次定时（防抖）。

        没配 AI（无 Key）直接不排队——省得每次保存都起个必然失败的线程；
        书正在跑任务（novels_run 占用）时也不排，那边的收尾终审会刷新分。"""
        try:
            self._novel_llm("review")      # 只做「配没配」检查，失败就不排
        except Exception:                  # noqa: BLE001
            return
        with _AUTO_REVIEW_LOCK:
            old = _AUTO_REVIEW_TIMERS.get(chapter_id)
            if old:
                old.cancel()
            t = threading.Timer(delay, self._auto_review_now,
                                args=(novel_uid, chapter_id))
            t.daemon = True
            _AUTO_REVIEW_TIMERS[chapter_id] = t
            t.start()

    def _auto_review_now(self, novel_uid: str, chapter_id: int):
        """真正跑一次静默重评（分数自动回到最新；失败只写日志）。"""
        try:
            from ..novels import flow as novels_flow, run as novels_run
            if novels_run.busy(novel_uid):
                log.info("自动重评跳过（书在跑任务）novel=%s", novel_uid[:8])
                return
            cur = self.storage.get_chapter(chapter_id) or {}
            if not (cur.get("card") or {}).get("match_score_stale"):
                return              # 已被别的路径刷新过
            cfg, scene = self._novel_llm("review")
            r = novels_flow._review_and_persist(
                self.storage, novel_uid, chapter_id, cfg, scene,
                label="自动重评")
            log.info("正文改动后自动重评 chapter=%s → %s%%（%d 个问题）",
                     chapter_id, r.get("score"), len(r.get("issues") or []))
        except Exception as e:   # noqa: BLE001 - 自动重评失败不打扰用户
            log.warning("自动重评失败 chapter=%s：%s", chapter_id, e)
        finally:
            with _AUTO_REVIEW_LOCK:
                _AUTO_REVIEW_TIMERS.pop(chapter_id, None)

    def novel_chapter_delete(self, match, query, body):
        self.storage.delete_chapter(int(match.group(1)))
        return 200, {"ok": True}

    def novel_chapter_restore_prev(self, match, query, body):
        """还原「生成前的正文」：body ↔ body_prev 互换（再点一次就换回来）。

        生成中每 2.5s 会把半截正文写进 body（打字机效果），崩溃/强退后库里
        可能只是半章——上一版正文一直留在 body_prev，这里一键还原。"""
        ch_id = int(match.group(1))
        ch = self.storage.get_chapter(ch_id)
        if not ch:
            raise ApiError(404, "章节不存在")
        prev = ch.get("body_prev") or ""
        if not prev.strip():
            raise ApiError(400, "没有可还原的上一版正文")
        cur = ch.get("body") or ""
        # 互换而不是清空：还原错了还能再点一次换回去
        self.storage.update_chapter(ch_id, body=prev, body_prev=cur)
        return 200, {"ok": True, "chapter": self.storage.get_chapter(ch_id)}

    def novel_chapter_move(self, match, query, body):
        ch = self.storage.move_chapter(
            int(match.group(1)),
            -1 if str((body or {}).get("direction")) == "up" else 1)
        if not ch:
            raise ApiError(404, "章节不存在")
        return 200, {"chapter": ch,
                     "chapters": self.storage.list_chapters(ch["novel_uid"])}

    def novel_chapter_prepare_rewrite(self, match, query, body):
        """重写前清场：回滚本章存档侧效应 + 清空正文/审查/匹配度。"""
        ch = self.storage.get_chapter(int(match.group(1)))
        if not ch:
            raise ApiError(404, "章节不存在")
        novel_uid = ch["novel_uid"]
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        reverted = novels_mod.revert_archive(self.storage, novel_uid, ch["id"])
        # 工具写回同机回滚（登记的伏笔/人物态/事实随重写一起撤销）
        try:
            from ..novels import agent as novels_agent
            n_tools = novels_agent.revert_tool_writes(self.storage, novel_uid,
                                                      ch["id"])
        except Exception:   # noqa: BLE001 - 回滚工具写失败不阻断重写
            log.exception("revert_tool_writes 失败")
            n_tools = 0
        card = dict(self.storage.get_chapter(ch["id"]).get("card") or {})
        card.pop("match_score", None)
        self.storage.update_chapter(
            ch["id"], body="", issues=[], card=card, archive_log=[])
        return 200, {"ok": True, "reverted": reverted, "tool_writes_reverted": n_tools,
                     "chapter": self.storage.get_chapter(ch["id"])}

    # ---------- 正文改动审计（diff 查看 / 单条回滚） ----------

    def novel_tool_writes(self, match, query, body):
        """本章工具写审计列表（正文手术刀改动历史）。GET /api/novels/chapters/{id}/tool-writes"""
        ch = self.storage.get_chapter(int(match.group(1)))
        if not ch:
            raise ApiError(404, "章节不存在")
        from ..novels import agent as na
        rows = self.storage.list_tool_writes(ch["novel_uid"])
        items = []
        for r in rows:
            if int(r.get("chapter_id") or 0) != int(ch["id"]):
                continue
            before = r.get("before") if isinstance(r.get("before"), dict) else {}
            after = r.get("after") if isinstance(r.get("after"), dict) else {}
            b_body = before.get("body")
            a_body = after.get("body")
            item = {
                "id": r.get("id"),
                "tool_call_id": r.get("tool_call_id"),
                "tool_name": r.get("tool_name"),
                "target_kind": r.get("target_kind"),
                "status": r.get("status"),
                "run_id": r.get("run_id"),
                "created_at": r.get("created_at"),
                "reverted_at": r.get("reverted_at"),
            }
            if isinstance(b_body, str) and isinstance(a_body, str):
                item["hunk"] = na.diff_hunk(b_body, a_body)
                item["delta_chars"] = len(a_body) - len(b_body)
            items.append(item)
        # 列表按 id 正序（改动发生顺序），前端展示「后来的在上」可反转
        items.sort(key=lambda x: int(x.get("id") or 0))
        return 200, {"ok": True, "chapter_id": ch["id"], "writes": items,
                     "chapter": {"id": ch["id"], "title": ch.get("title") or "",
                                 "word_count": ch.get("word_count") or 0,
                                 "body": ch.get("body") or ""}}

    def novel_tool_write_revert(self, match, query, body):
        """回滚一条（或全部）正文改动。POST /api/novels/chapters/{id}/tool-writes/revert
        body: {tool_call_id} 单条 LIFO 回滚；{all: true} 本章全部工具写回滚。"""
        ch = self.storage.get_chapter(int(match.group(1)))
        if not ch:
            raise ApiError(404, "章节不存在")
        from ..novels import agent as na
        body = body or {}
        if body.get("all"):
            n = na.revert_tool_writes(self.storage, ch["novel_uid"], ch["id"])
            return 200, {"ok": True, "reverted": n,
                         "chapter": self.storage.get_chapter(ch["id"])}
        tcid = str(body.get("tool_call_id") or "").strip()
        if not tcid:
            raise ApiError(400, "缺少 tool_call_id")
        r = na.revert_one_tool_write(self.storage, ch["novel_uid"], tcid)
        if not r.get("ok"):
            raise ApiError(400, r.get("error") or "回滚失败")
        return 200, {"ok": True, "reverted": r.get("reverted") or 1,
                     "chapter": self.storage.get_chapter(ch["id"])}

    # ---------- 导出 TXT ----------

    def _export_txt(self, novel_uid: str, chapter_ids=None) -> tuple:
        """选中章节 → 纯文本。返回 (正文, 文件名)。"""
        novel = self.storage.get_novel(novel_uid)
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        chapters = self.storage.list_chapters(novel_uid)
        if chapter_ids:
            want = {int(x) for x in chapter_ids}
            chapters = [c for c in chapters if c["id"] in want]
        parts = []
        if novel.get("title"):
            parts.append(novel["title"])
        if novel.get("author"):
            parts.append(f"作者：{novel['author']}")
        if novel.get("synopsis"):
            parts.append("")
            parts.append("【总纲】")
            parts.append(novel["synopsis"])
        volumes = novel.get("volumes") or []
        for i, ch in enumerate(chapters, 1):
            parts.append("")
            parts.append("=" * 36)
            vol = next((v for v in volumes if v.get("idx") == ch.get("volume_idx")),
                       None)
            head = ch.get("title") or f"第{i}章"
            if vol:
                parts.append(f"{vol.get('title') or ''}  ·  {head}")
            else:
                parts.append(head)
            parts.append("=" * 36)
            parts.append("")
            body = (ch.get("body") or "").strip()
            # 纯文本：去掉 Markdown 强调/标题记号，段落留空行
            for line in body.split("\n"):
                line = line.strip()
                if not line:
                    parts.append("")
                    continue
                line = line.lstrip("#").strip()
                for mark in ("**", "__", "*", "_", "`"):
                    line = line.replace(mark, "")
                parts.append(line)
        text = "\n".join(parts).strip() + "\n"
        title = re.sub(r'[\\/:*?"<>|]', "_", novel.get("title") or "novel")
        return text, f"{title}.txt"

    def novel_export(self, match, query, body):
        """返回 TXT 内容（浏览器下载路径）。body: {chapter_ids?: []}"""
        ids = (body or {}).get("chapter_ids")
        text, filename = self._export_txt(match.group(1), ids)
        return 200, {"content": text, "filename": filename,
                     "content_type": "text/plain; charset=utf-8"}

    def novel_export_save(self, match, query, body):
        """桌面端：选目录后把 TXT 写进去（参考 /api/export/save）。"""
        import datetime
        import os
        ids = (body or {}).get("chapter_ids")
        text, filename = self._export_txt(match.group(1), ids)
        target = str((body or {}).get("target_dir") or "").strip().strip('"')
        if not target or not os.path.isdir(target):
            raise ApiError(400, "目标文件夹不存在，请重新选择")
        # 文件名服务端生成，避免越权写路径
        stem = os.path.splitext(filename)[0] or "novel"
        path = os.path.join(
            target, f"{stem}-{datetime.date.today().isoformat()}.txt")
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        except OSError as e:
            raise ApiError(500, f"写入失败：{e.strerror or e}") from e
        return 200, {"ok": True, "path": path,
                     "bytes": len(text.encode("utf-8"))}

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
        card = self.storage.get_bible(int(match.group(1)))
        self.storage.delete_bible(int(match.group(1)))
        if card and card.get("category") == "foreshadow":
            # 伏笔卡删了，排进后续章节的回收计划不能留着（悬空排期）
            novels_mod.scrub_dangling_pays(self.storage, card["novel_uid"])
        return 200, {"ok": True}

    # ---------- AI 动作（单次，流式 job） ----------

    def _novel_llm(self, action: str = ""):
        """(cfg, scene_cfg)：novel 场景设置 + 选用的模型连接。

        分角色连接/模型：评审类动作（verify/review/review_chapter）可用
        review_connection_id / review_model 异源评审，避免写手自评盲区；
        都留空则回落写手连接，再回落默认连接。"""
        from ..settings_contract import ai_scene_settings, llm_config
        review = str(action or "") in ("verify_chapter", "review", "review_chapter")
        cfg = llm_config(self.storage, "novel_review" if review else "novel")
        cfg["enabled"] = True
        if not cfg.get("api_key"):
            raise ApiError(400, "未配置 AI：请到「设置 → AI 设置」添加模型连接并填写 API Key")
        return cfg, ai_scene_settings(self.storage, "novel")

    @staticmethod
    def _scene_loop_rounds(scene) -> int:
        """写手→评审→修稿循环上限（实现只有一份，在 novels_flow）。"""
        from ..novels import flow as novels_flow
        return novels_flow._scene_loop_rounds(scene)

    def _ai_job_id(self) -> str:
        import uuid
        return uuid.uuid4().hex

    def _job_start(self, messages, cfg, temperature, max_tokens, name="novel",
                   agent=None, meta=None):
        """起后台 job。agent={"role","ctx"} 时走工具循环（非流式）：
        工具活动实时写进 reasoning 供对话泡展示，最终文本一次性入 job。
        meta 记归属（哪本书/哪章/什么动作）：切页回来靠它重新挂上任务。"""
        from .. import reports as reports_mod
        job_id = self._ai_job_id()
        job = {"text": "", "reasoning": "", "done": False, "error": None,
               "stop": False, "created": time.time(), "thinking": [],
               "activity": None, "lock": threading.Lock(),
               "meta": dict(meta or {})}
        self._ai_jobs()[job_id] = job
        t0 = time.monotonic()
        seen = {"think": False, "text": False}
        model = str((cfg or {}).get("model") or "?")
        log.info("AI job %s 开始调用（%s，模型=%s，max_tokens=%s%s）",
                 job_id[:8], name, model, max_tokens,
                 "，工具循环" if agent else "")

        def _run():
            if agent:
                from ..novels import agent as novels_agent
                evs: list = []
                got_live = {"text": False}

                def on_event(ev):
                    # 工具轨迹只进 events（前端渲染成胶囊），
                    # 不再塞 reasoning——否则会与 events 重复展示
                    evs.append(ev)
                    with job["lock"]:
                        job["events"] = evs[-200:]

                def on_progress(reasoning):
                    if not reasoning:
                        return
                    with job["lock"]:
                        job["reasoning"] = reasoning[-8000:]

                def on_content(chunk):
                    # 终稿流式边生成边推（SSE 已实时收）→ 前端打字机效果
                    got_live["text"] = True
                    with job["lock"]:
                        job["text"] = chunk

                def on_think(turn, text):
                    # 思考按轮实时推：别让思考框看起来卡死/挤成一坨
                    with job["lock"]:
                        rounds = job.get("thinking") or []
                        if rounds and rounds[-1].get("turn") == turn:
                            rounds[-1] = {"turn": turn,
                                          "text": (text or "")[:6000]}
                        else:
                            rounds = (rounds + [
                                {"turn": turn, "text": (text or "")[:6000]}])[-24:]
                        job["thinking"] = rounds

                def on_activity(a):
                    with job["lock"]:
                        job["activity"] = {**a, "at": time.time()}

                out = novels_agent.run_tool_loop(
                    agent["ctx"], agent["role"], messages, cfg,
                    temperature=temperature, max_tokens=max_tokens,
                    on_event=on_event, on_progress=on_progress,
                    on_content=on_content,
                    should_stop=lambda: bool(job.get("stop")),
                    on_think=on_think, on_activity=on_activity,
                    # 工具上限来自「设置 → 小说 AI」（0 = 用角色内置预算）
                    **(agent.get("limits") or {}))
                final_text = out.get("text") or ""
                if not got_live["text"]:
                    # 无流式内容（如模型只回工具后由强制收尾）：分片推入
                    step = 700
                    for i in range(0, len(final_text), step):
                        with job["lock"]:
                            job["text"] = final_text[:i + step]
                        time.sleep(0.05)
                with job["lock"]:
                    job["text"] = final_text
                    job["reasoning"] = (out.get("reasoning") or "")[-8000:] \
                        or job["reasoning"]
                    job["thinking"] = (out.get("thinking")
                                       or job.get("thinking") or [])
                    job["activity"] = None
                    job["events"] = (out.get("events") or evs)[-200:]
                    # 手术刀次数：前端可据此决定是否把短终稿当正文落库
                    job["body_writes"] = int(out.get("body_writes") or 0)
                    if out.get("error") and not job["text"]:
                        job["error"] = out["error"]
                    job["done"] = True
                log.info("AI job %s 工具循环完成：耗时 %.1fs，正文 %d 字，"
                         "工具调用 %d 次，body写=%d，degraded=%s，err=%s",
                         job_id[:8], time.monotonic() - t0, len(job["text"]),
                         out.get("calls") or 0, out.get("body_writes") or 0,
                         out.get("degraded"), out.get("error") or "-")
                return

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
                    if reasoning:
                        job["thinking"] = [
                            {"turn": 1, "text": reasoning[:6000]}]
            _, _, err = reports_mod.llm_call_stream(
                messages, cfg, temperature=temperature, max_tokens=max_tokens,
                on_delta=on_delta)
            with job["lock"]:
                if err and not job["text"]:
                    job["error"] = err
                job["activity"] = None
                job["done"] = True
                n_text, n_think = len(job["text"]), len(job["reasoning"])
            log.info("AI job %s 完成：耗时 %.1fs，正文 %d 字，思考 %d 字，err=%s",
                     job_id[:8], time.monotonic() - t0, n_text, n_think,
                     err or "-")

        def _work():
            # 兜底：任何未捕获异常都必须把 job 置 done，
            # 否则前端永久轮询、_ai_jobs 也收不走（对照 _session_job 同款）
            try:
                _run()
            except Exception as e:   # noqa: BLE001 - 任务线程兜底
                log.exception("AI job %s 线程异常", job_id[:8])
                with job["lock"]:
                    if not job.get("text"):
                        job["error"] = f"任务异常终止：{e}"
            finally:
                with job["lock"]:
                    job["done"] = True

        # 线程句柄存进 job：僵尸清理靠它判「还在跑」（只判龄会误杀长任务）
        job["thread"] = threading.Thread(target=_work, name=f"{name}-{job_id[:6]}",
                                        daemon=True)
        job["thread"].start()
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
        # 后台流程（批量/续写/审读…）在写这本书时，别再插一个单动作进来：
        # 两边都写同一章正文，谁后写谁赢，用户那一笔会被静默吞掉
        busy = self._novel_busy(novel_uid)
        if busy:
            raise ApiError(409, f"这本书正在{busy}，等它跑完再操作"
                                "（同时写同一章会互相覆盖）")
        # 写正文前先填坑排期：未收伏笔落到本章/后续空章细纲（与批量同一套）
        if action in ("gen_chapter", "continue") and chapter_id:
            novels_mod.schedule_foreshadow_pays(
                self.storage, novel_uid, prefer_chapter_id=chapter_id)
        revise = bool(body.get("revise")) and action == "gen_chapter"
        system, user, temperature = novels_mod.build_messages(
            self.storage, novel_uid, chapter_id, action,
            selection=str(body.get("selection") or "")[:6000],
            prompt=str(body.get("prompt") or "")[:2000],
            revise=revise)
        cfg, scene = self._novel_llm(action)
        cfg = novels_mod.llm_cfg(cfg, action)   # 注入动作级思考开关（默认全开）
        extra = str(scene.get("system_extra") or "").strip()
        if extra:
            system += "\n" + extra
        if action in ("verify_chapter", "review"):
            # 评审附加要求（独立调优：不改代码即可调评审严格度）
            rx = str(scene.get("review_extra") or "").strip()
            if rx:
                system += "\n" + rx
        st = scene.get("temperature")
        if st is not None and st >= 0:
            temperature = st
        # 角色可见工具：写手/评审/存档/规划按角色查证（场景可整体关）
        role = novels_mod.ACTION_ROLES.get(action)
        agent = None
        if role and scene.get("tools_enabled", True):
            from ..novels import agent as novels_agent
            agent = {"role": role, "ctx": novels_agent.ToolContext(
                storage=self.storage, novel_uid=novel_uid,
                chapter_id=chapter_id or 0, run_id=self._ai_job_id(),
                cfg=cfg,
                # 每回合推进几个框架阶段（设置可调，0 = 内置 1）
                stage_quota=novels_agent.limit_of(scene, "stage_per_turn", 1)),
                # 工具调用次数/轮次上限走设置（0 = 角色内置）
                "limits": novels_agent.scene_limits(scene)}
        job_id = self._job_start(
            [{"role": "system", "content": system},
             {"role": "user", "content": user}],
            cfg, temperature,
            novels_mod.action_max_tokens(action, scene.get("max_tokens"),
                                         cfg.get("max_tokens")),
            name=f"novel-{action[:12]}", agent=agent,
            meta={"kind": "novel_ai", "novel_uid": novel_uid,
                  "chapter_id": chapter_id, "action": action})
        log.info("POST /api/novels/ai → action=%s novel=%s chapter=%s job=%s "
                 "（system %d 字 + user %d 字，revise=%s，tools=%s）",
                 action, novel_uid[:8], chapter_id, job_id[:8],
                 len(system), len(user), revise, bool(agent))
        return 200, {"ok": True, "job_id": job_id,
                     "loop_rounds": self._scene_loop_rounds(scene),
                     "auto_polish": bool(scene.get("auto_polish", True)),
                     "tools_enabled": bool(scene.get("tools_enabled", True))}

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

    def novel_ai_active(self, match, query, body):
        """切页回来「重新挂上」用：这本书正在跑的 AI 任务快照。

        jobs = 单次动作 / 会话回合（继续轮询 /api/ai/chat/result 即可恢复气泡）；
        flow = 批量 / 整书 / 自动续写 / 全书审读（按 kind 轮询 batch-status）。"""
        q = query or {}
        uid = q.get("uid")
        uid = str((uid[0] if isinstance(uid, list) else uid) or "").strip()
        jobs = []
        for jid, j in (self._ai_jobs() or {}).items():
            meta = j.get("meta") if isinstance(j.get("meta"), dict) else {}
            if not meta or meta.get("novel_uid") != uid or j.get("done"):
                continue
            jobs.append({
                "job_id": jid, "meta": meta,
                "chars": len(j.get("text") or ""),
                "think_chars": len(j.get("reasoning") or ""),
                "activity": j.get("activity"),
                "created": j.get("created"),
            })
        flow = None
        f = self._novel_batch_jobs().get(uid)
        if f and f.get("running") and not f.get("done"):
            # running 必须带上：前端 `if (!f?.running) return` 靠它判断要不要重挂
            flow = {"running": True, "kind": f.get("kind"),
                    "total": f.get("total", 0),
                    "done_ch": f.get("done_ch", 0), "phase": f.get("phase", ""),
                    "current_title": f.get("current_title", "")}
        else:
            # 智能体在对话里用 auto_write 起的续写**没有批量 job**：状态在
            # novels_run 的内存镜像里。不带上它，切页回来就看不到「自动续写中」，
            # 用户会以为根本没在写（真实反馈）。
            from ..novels import run as novels_run
            if novels_run.is_running(uid):
                live = novels_run.progress(uid) or {}
                run = self.storage.latest_run(uid) or {}
                flow = {"running": True, "kind": "run",
                        "total": live.get("total") or run.get("max_chapters") or 0,
                        "done_ch": live.get("done_ch") or run.get("cursor") or 0,
                        "phase": live.get("phase") or "",
                        "current_title": live.get("current_title") or ""}
        return 200, {"ok": True, "jobs": jobs, "flow": flow}

    # ---------- 批量成书（逐章串行：细纲→正文→存档→审查） ----------

    def _novel_batch_jobs(self) -> dict:
        jobs = getattr(self, "_novel_batch_store", None)
        if jobs is None:
            jobs = {}
            self._novel_batch_store = jobs
        return jobs

    def _start_novel_job(self, novel_uid: str, work, name: str) -> None:
        """启动已登记的后台任务；启动失败要把槽位清掉。

        **登记 job 之前必须把所有可能抛错的准备做完**（`_novel_llm()` 在未配
        Key 时会抛 `ApiError`）：占位后再抛会在槽里留下 `running=True` 的僵尸
        job，这本书的批量/续写/细纲/审读/补齐入口会被永久 400 锁死，只能重启。"""
        try:
            threading.Thread(target=work, name=name, daemon=True).start()
        except Exception:
            self._novel_batch_jobs().pop(novel_uid, None)
            raise

    def _novel_busy(self, novel_uid: str) -> str:
        """这本书在忙什么（'' = 空闲）。互斥判定只走这一个入口。

        占用登记在 `novels_run.claim`（进程级带锁），所以会话里让智能体开的
        「自动续写」也算数——以前两边各查一张表，互相看不见。"""
        from ..novels import run as novels_run
        return novels_run.busy(novel_uid)

    def _claim_novel_job(self, novel_uid: str, job: dict, who: str) -> str:
        """原子「检查在忙 + 占位 + 登记 job」。返回 '' 成功，否则返回占用者描述。

        以前是「先 if 查 running、再在 20 行后赋值」，HTTP 层又是多线程，
        双击按钮就能起两个任务写同一批章。"""
        from ..novels import run as novels_run
        cur = novels_run.claim(novel_uid, who)
        if cur:
            return cur
        self._novel_batch_jobs()[novel_uid] = job
        return ""

    def _release_novel_job(self, novel_uid: str) -> None:
        """任务收尾释放占用。任何退出路径都要走到，否则这本书的 AI 入口被挡死。"""
        from ..novels import run as novels_run
        novels_run.release(novel_uid)

    def novel_batch_start(self, match, query, body):
        body = body or {}
        novel_uid = match.group(1)
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        chapters = self.storage.list_chapters(novel_uid, with_body=False)
        if not chapters:
            raise ApiError(400, "还没有章节，先建章再批量生成")
        frm = int(body.get("from") or 1)
        to = int(body.get("to") or len(chapters))
        frm, to = max(1, frm), min(max(1, to), len(chapters))
        if frm > to:
            raise ApiError(400, "章节范围无效")
        auto_review = bool(body.get("auto_review", True))
        rewrite = bool(body.get("rewrite", False))
        targets = chapters[frm - 1:to]
        # 配置解析必须在占用任务槽位之前：未配 Key 会抛错，
        # 占位后再抛会留下僵尸 job，把这本书的 AI 入口永久锁死
        cfg, scene = self._novel_llm()
        job = {
            "novel_uid": novel_uid, "running": True, "stop": False,
            "total": len(targets), "done_ch": 0, "current_id": None,
            "current_title": "", "chars": 0, "phase": "", "issues": [],
            "error": None, "done": False, "rewrite": rewrite,
            # 生成过程（对话泡展示）：live=当前阶段的流式输出，messages=已完成步骤
            "live": None, "messages": [],
        }
        cur = self._claim_novel_job(novel_uid, job, "批量生成")
        if cur:
            raise ApiError(400, f"这本书已有任务在进行（{cur}）")

        def _work():
            fails = 0
            reviewed_vols: set = set()   # 卷末复盘过的卷（一卷只跑一次全书审读）
            runway_rounds = 0            # 伏笔缺口补位轮数（最多两轮，别越写越多）
            initial_ids = {c["id"] for c in chapters}   # 范围外的老章绝不碰
            try:
                queue = list(targets)   # 可增长：伏笔缺口补位会往后追加待写章
                qi = 0
                while qi < len(queue):
                    ch = queue[qi]
                    qi += 1
                    if job["stop"]:
                        break
                    job["current_id"] = ch["id"]
                    job["current_title"] = ch["title"] or f"第{_ch_no(chapters, ch)}章"
                    job["chars"] = 0
                    err = None
                    rolled = False
                    # 单章失败重试 1 次；LLM 瞬时故障是常态，别一章报废整批
                    for attempt in (1, 2):
                        try:
                            if rewrite and not rolled:
                                # 重写：先回滚本章存档侧效应与工具写，再走生成链
                                job["phase"] = "回滚"
                                novels_mod.revert_archive(self.storage, novel_uid, ch["id"])
                                try:
                                    from ..novels import agent as novels_agent
                                    novels_agent.revert_tool_writes(
                                        self.storage, novel_uid, ch["id"])
                                except Exception:   # noqa: BLE001
                                    log.exception("批量回滚工具写失败")
                                rolled = True   # 重试同一章时不重复回滚
                            self._batch_one_chapter(job, novel_uid, ch["id"], cfg,
                                                    scene, auto_review)
                            err = None
                            break
                        except Exception as e:   # noqa: BLE001 - 单章失败不报废整批
                            err = e
                            log.exception("批量章节失败（第 %d 次）：novel=%s chapter=%s",
                                          attempt, novel_uid[:8], ch["id"])
                            if job["stop"]:
                                break
                    if err is not None:
                        fails += 1
                        job["issues"].append({
                            "chapter": job["current_title"], "type": "chapter_failed",
                            "detail": f"生成失败：{err}", "quote": ""})
                        if fails >= 2:
                            # 连续失败熔断：多半是 API 挂了，别继续烧钱
                            job["error"] = (f"连续 {fails} 章失败，已中止批量"
                                            f"（最近错误：{err}）")
                            break
                    else:
                        fails = 0
                        job["done_ch"] += 1
                        # ① 卷末复盘点（与自动续写同一套：本卷写完顺手全书审读）
                        self._batch_volume_review(job, novel_uid, ch, queue, qi,
                                                  reviewed_vols, cfg, scene)
                        # ② 伏笔缺口补位（与自动续写同一套：必收伏笔没归宿 → 补章接着写）
                        if (qi >= len(queue) and runway_rounds < 2
                                and not job["stop"]):
                            newly = self._batch_runway_fill(
                                job, novel_uid, {c["id"] for c in queue},
                                initial_ids)
                            if newly:
                                queue.extend(newly)
                                job["total"] = len(queue)
                                runway_rounds += 1
            except Exception as e:   # noqa: BLE001 - 批量长任务兜底
                job["error"] = str(e)
                log.exception("批量%s失败：novel=%s chapter=%s",
                              "重写" if rewrite else "生成",
                              novel_uid[:8], ch.get("id") if ch else "-")
            finally:
                job["running"] = False
                job["done"] = True
                # 收尾汇总：补位/复盘这两条早期消息会被 8 条上限挤掉，最后再报一次
                tail = []
                if job.get("runway_fills"):
                    tail.append(f"伏笔缺口补位 {len(job['runway_fills'])} 章")
                if job.get("volume_reviews"):
                    tail.append("卷末复盘 "
                                + "、".join(f"第{v}卷" for v in job["volume_reviews"]))
                if tail:
                    _push_batch_msg(job, "批量收尾", "；".join(tail))
                self._release_novel_job(novel_uid)

        self._start_novel_job(novel_uid, _work, f"novel-batch-{novel_uid[:6]}")
        return 200, {"ok": True}

    def _batch_volume_review(self, job, novel_uid, ch, queue, qi, reviewed,
                             cfg, scene):
        """卷末复盘点：本卷正文全部写完、且本批在本卷的目标也跑完了 → 全书审读。

        与自动续写同样的走停策略（那边写在 novels_run 的「卷末复盘点」）。
        审读失败绝不挡收尾——只记一条轨迹。"""
        vol = int(ch.get("volume_idx") or 0)
        if not vol or vol in reviewed:
            return
        # 本批在这个卷里还有没跑完的目标：等写完再复盘
        if any(int(c.get("volume_idx") or 0) == vol for c in queue[qi:]):
            return
        rows = self.storage.list_chapters(novel_uid, with_body=False)
        vol_rows = [c for c in rows if int(c.get("volume_idx") or 0) == vol]
        if any(not (c.get("word_count") or 0) for c in vol_rows):
            return          # 本卷还有空章 → 还没到卷末
        reviewed.add(vol)
        job["phase"] = "卷末复盘"
        try:
            from ..novels import flow as novels_flow
            r = novels_flow.run_generation_action(
                self.storage, novel_uid, "book_review", {}, cfg, scene)
            note = (r or {}).get("summary") or "全书审读已完成"
        except Exception as e:   # noqa: BLE001 - 审读失败不挡收尾
            log.exception("批量卷末全书审读失败：novel=%s vol=%s",
                          novel_uid[:8], vol)
            note = f"全书审读失败（不影响正文）：{e}"
        _push_batch_msg(job, f"卷末复盘·第{vol}卷", note)
        job["volume_reviews"] = (job.get("volume_reviews") or []) + [vol]
        log.info("批量卷末复盘完成 novel=%s vol=%s", novel_uid[:8], vol)

    def _batch_runway_fill(self, job, novel_uid, queued_ids, initial_ids) -> list:
        """伏笔缺口补位：必收伏笔还没归宿 → 把「本批跑中新补的待写章」接着写。

        与自动续写同一套兜底（`novels.ensure_outline_runway`，章节存档链里也会调）：
        **只认本批开始后新建的空章**——绝不会去写用户指定范围之外的老章；
        没有新的就自己补一次跑道（书里还有别的空章时它不会补，也就不会越界）。
        返回要追加到队列的章行。"""
        from .. import novels as nm

        def _new_empty() -> list:
            return [c for c in
                    self.storage.list_chapters(novel_uid, with_body=False)
                    if not (c.get("word_count") or 0)
                    and c["id"] not in initial_ids
                    and c["id"] not in queued_ids]

        if not nm.has_must_pay(self.storage, novel_uid):
            return []
        new = _new_empty()
        if not new:
            made = nm.ensure_outline_runway(self.storage, novel_uid)
            if made:
                new = _new_empty()
        if not new:
            return []
        job["phase"] = "伏笔补位"
        titles = [str(c.get("title") or c["id"]) for c in new]
        # 留一份持久记录：消息轨迹只留最近 8 条，补位这条会被后续步骤挤掉
        job["runway_fills"] = (job.get("runway_fills") or []) + titles
        _push_batch_msg(job, "伏笔缺口补位",
                        f"还有必收伏笔没归宿，已补 {len(new)} 章待写章并接着写："
                        + "、".join(titles))
        log.info("批量伏笔缺口补位 novel=%s 新增=%d", novel_uid[:8], len(new))
        return new

    def _batch_one_chapter(self, job, novel_uid, chapter_id, cfg, scene,
                           auto_review):
        """单章完整链：统一走 novels_flow.run_chapter_flow（与智能体
        generate_chapter 工具同一条实现），job 只做进度出口。"""
        from ..novels import flow as novels_flow

        class _JobReporter(novels_flow.FlowReporter):
            def phase(self, label):
                job["phase"] = label
                job["live"] = None   # 非流式步骤：泡里只留阶段标签

            def live(self, label, text="", reasoning=""):
                if text:
                    job["chars"] = len(text)
                job["live"] = {"label": label,
                               "text": (text or "")[-1600:],
                               "reasoning": (reasoning or "")[-1400:]}

            def done_msg(self, label, text):
                job["live"] = None
                _push_batch_msg(job, label, text)

            def issue(self, item):
                job["issues"].append({"chapter": job["current_title"],
                                      **{k: item.get(k) for k in
                                         ("type", "detail", "quote")}})

            def stopped(self):
                return bool(job.get("stop"))

        return novels_flow.run_chapter_flow(
            self.storage, novel_uid, chapter_id, cfg, scene,
            reporter=_JobReporter(), auto_review=auto_review)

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
        steps = ["生成总纲", "生成人物与世界观", "规划长线伏笔",
                 "生成分卷大纲与第一卷细纲", "章节落位"]
        cfg, scene = self._novel_llm()      # 先解析配置：失败不留僵尸 job
        job = {"kind": "gen", "running": True, "done": False, "error": None,
               "step_idx": 0, "steps": steps, "stop": False,
               "lock": threading.Lock(), "messages": [], "live": None}
        cur = self._claim_novel_job(novel_uid, job, "整书生成")
        if cur:
            raise ApiError(400, f"这本书已有任务在进行（{cur}）")

        def _work():
            try:
                from ..novels import flow as novels_flow

                def run_step(idx, label, kind, args=None):
                    """一步 = 执行核的一个动作：与会话/智能体工具同一条实现，
                    解析重试、总纲第一读者校验、篇幅硬闸、落位都内置。"""
                    if job["stop"]:
                        return None
                    job["step_idx"] = idx
                    with job["lock"]:
                        job["live"] = {"label": label, "text": "",
                                       "reasoning": ""}
                    r = novels_flow.run_generation_action(
                        self.storage, novel_uid, kind, args or {}, cfg, scene,
                        should_stop=lambda: bool(job.get("stop")))
                    with job["lock"]:
                        job["messages"].append(
                            {"label": label,
                             "text": (r.get("summary") or "")[:1600],
                             "reasoning": ""})
                        job["live"] = None
                    if not r.get("ok"):
                        raise RuntimeError(r.get("summary") or f"{label}失败")
                    return r

                # ① 总纲（含第一读者校验门：挑刺→定向修订→复审）
                run_step(0, "生成总纲", "gen_synopsis", {"prompt": premise})
                # ② 人物/世界观/剧情线/时间线（缺伏笔时它会自动补规划）
                run_step(1, "生成人物与世界观", "gen_bible", {"prompt": ""})
                # ③ 长线伏笔：gen_bible 自动补录没覆盖时才单独跑
                if self.storage.list_bible(novel_uid, "foreshadow"):
                    job["step_idx"] = 2
                else:
                    run_step(2, "规划长线伏笔", "foreshadow_plan", {"prompt": ""})
                # ④ 分卷大纲 + 细纲（篇幅硬闸在内）；⑤ 章节落位与填坑排期
                #    都在 gen_volumes 的同一条落位实现里完成
                r4 = run_step(3, "生成分卷大纲与第一卷细纲", "gen_volumes",
                              {"prompt": ""})
                job["step_idx"] = 4
                placed = len(((r4 or {}).get("data") or {}).get("chapters") or [])
                with job["lock"]:
                    job["messages"].append({
                        "label": "章节落位",
                        "text": f"已落位 {placed} 章细纲（含填坑排期）",
                        "reasoning": ""})
            except Exception as e:   # noqa: BLE001 - 长任务兜底
                job["error"] = str(e)
            finally:
                job["running"] = False
                job["done"] = True
                self._release_novel_job(novel_uid)

        self._start_novel_job(novel_uid, _work, f"novel-gen-{novel_uid[:6]}")
        return 200, {"ok": True}

    def novel_plan_volume(self, match, query, body):
        """为本卷生成章节细纲并落位新章节（后台任务）。
        body: {volume_idx, count?}"""
        body = body or {}
        novel_uid = match.group(1)
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        volume_idx = int(body.get("volume_idx") or 1)
        try:
            count = max(5, min(20, int(body.get("count") or 12)))
        except (TypeError, ValueError):
            count = 12
        cfg, scene = self._novel_llm()      # 先解析配置：失败不留僵尸 job
        job = {"kind": "plan", "running": True, "done": False, "error": None,
               "step_idx": 0, "steps": [f"生成第{volume_idx}卷章节细纲",
                                        "章节落位"], "stop": False,
               "volume_idx": volume_idx, "created": 0}
        cur = self._claim_novel_job(novel_uid, job, "分卷细纲")
        if cur:
            raise ApiError(400, f"这本书已有任务在进行（{cur}）")

        def _work():
            try:
                from .. import reports as reports_mod
                system, user, temp = novels_mod.build_messages(
                    self.storage, novel_uid, None, "volume_plan",
                    prompt=str(volume_idx))
                extra = str(scene.get("system_extra") or "").strip()
                if extra:
                    system += "\n" + extra
                st = scene.get("temperature")
                if st is not None and st >= 0:
                    temp = st
                if job["stop"]:
                    return
                job["step_idx"] = 0
                text, err = reports_mod.llm_call(
                    [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
                    novels_mod.llm_cfg(cfg, "volume_plan"),
                    temperature=temp,
                    max_tokens=novels_mod.action_max_tokens(
                        "volume_plan", scene.get("max_tokens"),
                        cfg.get("max_tokens")))
                if err and not text:
                    raise RuntimeError(f"细纲生成失败：{err}")
                data = novels_mod.parse_json_block(text)
                chapters = (data or {}).get("chapters")
                if not isinstance(chapters, list) or not chapters:
                    raise RuntimeError("细纲解析失败，请重试")
                job["step_idx"] = 1
                # 落位只走一份实现（篇幅硬闸/标题去重/细纲卡/填坑排期内置）
                from ..novels import flow as novels_flow
                placed = novels_flow.place_plan_chapters(
                    self.storage, novel_uid, chapters[:count])
                job["created"] = len(placed)
            except Exception as e:   # noqa: BLE001
                job["error"] = str(e)
            finally:
                job["running"] = False
                job["done"] = True
                self._release_novel_job(novel_uid)

        self._start_novel_job(novel_uid, _work, f"novel-plan-{novel_uid[:6]}")
        return 200, {"ok": True}

    def novel_bible_fill(self, match, query, body):
        """AI 补全已有设定卡缺的结构化字段（人物性别/年龄、剧情线目标与节拍、
        时间线跨度与死线）。后台任务，进度与结果走 /gen-status。"""
        novel_uid = match.group(1)
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        missing = novels_mod.bible_missing_fields(self.storage, novel_uid)
        if not missing["total"]:
            return 200, {"ok": True, "nothing": True,
                         "summary": "设定字段已经齐了，无需补齐"}
        cfg, scene = self._novel_llm()      # 先解析配置：失败不留僵尸 job
        job = {"kind": "fill", "running": True, "done": False, "error": None,
               "step_idx": 0, "steps": ["AI 补全设定字段"], "stop": False,
               "created": 0, "filled": 0, "summary": ""}
        cur = self._claim_novel_job(novel_uid, job, "设定补齐")
        if cur:
            raise ApiError(400, f"这本书已有任务在进行（{cur}）")

        def _work():
            try:
                from ..novels import flow as novels_flow
                r = novels_flow.run_generation_action(
                    self.storage, novel_uid, "bible_fill", {}, cfg, scene,
                    should_stop=lambda: bool(job.get("stop")))
                counts = r.get("data") or {}
                job["filled"] = sum(counts.values()) if counts else 0
                job["created"] = job["filled"]
                job["summary"] = r.get("summary") or ""
                if not r.get("ok"):
                    job["error"] = r.get("summary") or "补全失败"
            except Exception as e:   # noqa: BLE001
                job["error"] = str(e)
            finally:
                job["running"] = False
                job["done"] = True
                self._release_novel_job(novel_uid)

        self._start_novel_job(novel_uid, _work, f"novel-fill-{novel_uid[:6]}")
        return 200, {"ok": True, "missing": {
            "characters": len(missing["characters"]),
            "plotlines": len(missing["plotlines"]),
            "timelines": len(missing["timelines"])}}

    def novel_gen_status(self, match, query, body):
        job = self._novel_batch_jobs().get(match.group(1))
        if not job or job.get("kind") not in ("gen", "plan", "fill"):
            raise ApiError(404, "没有生成任务")
        out = {k: job.get(k) for k in
               ("running", "done", "error", "step_idx", "steps")}
        if job.get("kind") in ("plan", "fill"):
            out["created"] = job.get("created", 0)
            out["filled"] = job.get("filled", 0)
            out["summary"] = job.get("summary") or ""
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
                                    ("kind", "running", "total", "done_ch",
                                     "current_id", "current_title", "chars",
                                     "phase", "issues", "error", "done",
                                     "rewrite", "stop", "stop_reason",
                                     "volume_reviews", "runway_fills",
                                     "live", "messages")}}

    def novel_batch_stop(self, match, query, body):
        job = self._novel_batch_jobs().get(match.group(1))
        if not job:
            raise ApiError(404, "没有批量生成任务")
        job["stop"] = True
        return 200, {"ok": True}

    # ---------- 目标驱动续写（novels_run：断点可续）+ 全书审读 + 偏好沉淀 ----------

    def novel_run_start(self, match, query, body):
        body = body or {}
        novel_uid = match.group(1)
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        from ..novels import run as novels_run
        busy = self._novel_busy(novel_uid)
        if busy:
            # 只是快筛（省掉无谓的配置解析）；互斥由下面 _claim_novel_job 原子把关
            raise ApiError(400, f"这本书已有任务在进行（{busy}）")
        try:
            volume_idx = int(body.get("volume_idx") or 0)
        except (TypeError, ValueError):
            volume_idx = 0
        try:
            max_ch = max(0, min(50, int(body.get("max_chapters") or 5)))
        except (TypeError, ValueError):
            max_ch = 5
        goal = str(body.get("goal") or "").strip()[:200]
        # 配置解析必须在占位之前：未配 Key 会抛，占位后再抛会留僵尸镜像
        cfg, scene = self._novel_llm()
        # 进度镜像复用批量 job 的形状：batch-status / batch-stop / 批量面板直接可用
        job = {"kind": "run", "running": True, "done": False, "error": None,
               "stop": False, "rewrite": False, "total": max_ch, "done_ch": 0,
               "current_id": None, "current_title": "", "chars": 0,
               "phase": "", "issues": [], "live": None, "messages": [],
               "stop_reason": ""}
        # 原子「占位 + 登记镜像」（与批量/整书/细纲/补齐/审读五个入口同一把锁）。
        # 以前这里先登记镜像、再让 run.start 内部 claim，两步不原子：并发双发时
        # 败者的 except 会 pop 掉胜者的镜像（正在跑的任务 batch-status 404）、
        # release 掉胜者的占用（互斥失效，两个线程写同一批章）。
        cur = self._claim_novel_job(novel_uid, job, novels_run.CLAIM_RUN)
        if cur:
            raise ApiError(400, f"这本书已有任务在进行（{cur}）")
        try:
            run = novels_run.start(self.storage, novel_uid, cfg, scene,
                                   goal=goal, volume_idx=volume_idx,
                                   max_chapters=max_ch, job=job,
                                   claimed=True)
        except Exception as e:
            # 占位是本入口自己拿的（claimed=True），失败只释放自己刚占的位
            self._novel_batch_jobs().pop(novel_uid, None)   # 起不来别留镜像
            self._release_novel_job(novel_uid)
            if isinstance(e, RuntimeError):
                raise ApiError(400, str(e)) from e
            raise
        return 200, {"ok": True, "run": run}

    def novel_run_stop(self, match, query, body):
        novel_uid = match.group(1)
        from ..novels import run as novels_run
        job = self._novel_batch_jobs().get(novel_uid)
        if job:
            job["stop"] = True
        novels_run.stop(novel_uid)
        return 200, {"ok": True}

    def novel_run_status(self, match, query, body):
        novel_uid = match.group(1)
        from ..novels import run as novels_run
        run = self.storage.latest_run(novel_uid)
        if not run:
            raise ApiError(404, "没有续写任务")
        live = novels_run.progress(novel_uid) or {}
        return 200, {"ok": True, "run": run,
                     "running": novels_run.is_running(novel_uid),
                     "live": {k: live.get(k) for k in
                              ("phase", "current_title", "done_ch", "total",
                               "chars", "issues", "live", "messages",
                               "stop_reason")}}

    def novel_book_review(self, match, query, body):
        """全书审读（跨章一致性）：后台跑，报告落 novels.book_review。"""
        novel_uid = match.group(1)
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        cfg, scene = self._novel_llm()
        job = {"kind": "review", "running": True, "done": False, "error": None,
               "stop": False, "rewrite": False, "total": 1, "done_ch": 0,
               "current_id": None, "current_title": "全书审读", "chars": 0,
               "phase": "全书审读", "issues": [], "live": None, "messages": []}
        cur = self._claim_novel_job(novel_uid, job, "全书审读")
        if cur:
            raise ApiError(400, f"这本书已有任务在进行（{cur}）")

        def _work():
            try:
                from ..novels import flow as novels_flow
                r = novels_flow.run_generation_action(
                    self.storage, novel_uid, "book_review", {}, cfg, scene,
                    should_stop=lambda: bool(job.get("stop")))
                with_ = r.get("data") or {}
                job["issues"] = with_.get("issues") or []
                job["messages"].append({"label": "全书审读",
                                        "text": (r.get("summary") or "")[:1600],
                                        "reasoning": ""})
                if not r.get("ok"):
                    job["error"] = r.get("summary") or "全书审读失败"
                else:
                    job["done_ch"] = 1
            except Exception as e:   # noqa: BLE001 - 长任务兜底
                log.exception("全书审读失败 novel=%s", novel_uid[:8])
                job["error"] = str(e)
            finally:
                job["running"] = False
                job["done"] = True
                self._release_novel_job(novel_uid)

        threading.Thread(target=_work, name=f"novel-review-{novel_uid[:6]}",
                         daemon=True).start()
        return 200, {"ok": True}

    def novel_feedback(self, match, query, body):
        """偏好沉淀：前端把采纳/撤销/显式声明发过来，进 agent_prefs。"""
        body = body or {}
        uid = str(body.get("novel_uid") or "")
        novel = self.storage.get_novel(uid)
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        entry = {"at": int(time.time()),
                 "kind": str(body.get("kind") or "accept").strip()[:20],
                 "scope": str(body.get("scope") or "agent").strip()[:40],
                 "note": str(body.get("note") or "").strip()[:300]}
        prefs = (list(novel.get("agent_prefs") or []) + [entry])[-200:]
        self.storage.update_novel(uid, agent_prefs=prefs)
        return 200, {"ok": True, "count": len(prefs)}

    # ---------- 作者偏好（会注入每次生成的提示词）:页面上要能看、能改 ----------

    def _prefs_of(self, uid: str):
        novel = self.storage.get_novel(uid)
        if not novel:
            raise ApiError(404, "书不存在或已删除")
        prefs = [p for p in (novel.get("agent_prefs") or [])
                 if isinstance(p, dict)]
        return novel, prefs

    def novel_prefs(self, match, query, body):
        """偏好列表 + 工作备忘（「作品总览 → 偏好」页签）。"""
        novel, prefs = self._prefs_of(match.group(1))
        return 200, {"prefs": prefs, "note": novel.get("agent_note") or ""}

    def novel_pref_add(self, match, query, body):
        """手动加一条偏好；同一句话（归一化后）只留一条，重复就刷新时间。"""
        uid = match.group(1)
        _novel, prefs = self._prefs_of(uid)
        text = str((body or {}).get("note") or "").strip()[:300]
        if not text:
            raise ApiError(400, "偏好内容不能为空")
        key = _pref_key(text)
        hit = next((i for i, p in enumerate(prefs)
                    if _pref_key(p.get("note") or "") == key), None)
        entry = {"at": int(time.time()), "kind": "manual", "scope": "author",
                 "note": text}
        prefs = list(prefs)
        if hit is None:
            prefs = (prefs + [entry])[-200:]
        else:
            prefs[hit] = {**prefs[hit], **entry}
        self.storage.update_novel(uid, agent_prefs=prefs)
        return 200, {"ok": True, "prefs": prefs, "count": len(prefs),
                     "novel": self.storage.get_novel(uid)}

    def novel_pref_update(self, match, query, body):
        uid, idx = match.group(1), int(match.group(2))
        _novel, prefs = self._prefs_of(uid)
        if idx < 0 or idx >= len(prefs):
            raise ApiError(404, "这条偏好不存在（可能已被删除）")
        text = str((body or {}).get("note") or "").strip()[:300]
        if not text:
            raise ApiError(400, "偏好内容不能为空")
        prefs = list(prefs)
        prefs[idx] = {**prefs[idx], "note": text, "at": int(time.time()),
                      "kind": prefs[idx].get("kind") or "manual"}
        self.storage.update_novel(uid, agent_prefs=prefs)
        return 200, {"ok": True, "prefs": prefs,
                     "novel": self.storage.get_novel(uid)}

    def novel_pref_delete(self, match, query, body):
        uid, idx = match.group(1), int(match.group(2))
        _novel, prefs = self._prefs_of(uid)
        if idx < 0 or idx >= len(prefs):
            raise ApiError(404, "这条偏好不存在（可能已被删除）")
        prefs = list(prefs)
        gone = prefs.pop(idx)
        self.storage.update_novel(uid, agent_prefs=prefs)
        return 200, {"ok": True, "prefs": prefs,
                     "removed": str(gone.get("note") or "")[:60],
                     "novel": self.storage.get_novel(uid)}

    def novel_note_set(self, match, query, body):
        """工作备忘（智能体的跨会话记忆）：作者也能直接改。"""
        uid = match.group(1)
        self._prefs_of(uid)
        note = str((body or {}).get("note") or "")[:20000]
        self.storage.update_novel(uid, agent_note=note)
        return 200, {"ok": True, "note": note,
                     "novel": self.storage.get_novel(uid)}

    # ---------- 对话会话（MiMoCode 式：一本书多个持久会话） ----------

    def novel_sessions(self, match, query, body):
        """会话列表；一本书还没有会话时自动建「主会话」（进入即有会话可聊）。"""
        novel_uid = match.group(1)
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        sessions = self.storage.list_sessions(novel_uid)
        if not sessions:
            sessions = [self.storage.add_session(novel_uid, "主会话")]
        return 200, {"ok": True, "sessions": sessions}

    def novel_session_create(self, match, query, body):
        novel_uid = match.group(1)
        if not self.storage.get_novel(novel_uid):
            raise ApiError(404, "书不存在或已删除")
        title = str((body or {}).get("title") or "").strip()
        return 200, {"ok": True,
                     "session": self.storage.add_session(novel_uid, title)}

    def novel_session_delete(self, match, query, body):
        if not self.storage.delete_session(int(match.group(1))):
            raise ApiError(404, "会话不存在")
        return 200, {"ok": True}

    def novel_session_msgs(self, match, query, body):
        sid = int(match.group(1))
        if not self.storage.get_session(sid):
            raise ApiError(404, "会话不存在")
        return 200, {"ok": True,
                     "messages": self.storage.list_session_msgs(sid, limit=300)}

    def novel_session_say(self, match, query, body):
        """发一条消息 → 后台 agent 轮次（工具查证+动作执行），job 轮询取结果。"""
        sid = int(match.group(1))
        sess = self.storage.get_session(sid)
        if not sess:
            raise ApiError(404, "会话不存在")
        text = str((body or {}).get("text") or "").strip()[:4000]
        if not text:
            raise ApiError(400, "消息不能为空")
        if not self.storage.get_novel(sess["novel_uid"]):
            raise ApiError(404, "书不存在或已删除")
        # 同一会话同一时刻只跑一轮：并发双发会交错写消息历史
        busy = getattr(self, "_session_busy", None)
        if busy is None:
            busy = {}
            self._session_busy = busy
        if busy.get(sid):
            raise ApiError(409, "本会话上一轮还在进行，请等它结束或先停止")
        self.storage.add_session_msg(sid, "user", text)
        # 首条用户消息自动起会话名
        if (sess.get("title") or "") in ("", "新会话", "主会话"):
            self.storage.touch_session(sid, title=text[:24])
        # 讨论模式（只聊不落盘）：前端「讨论」开关打开时随消息带上
        discuss_only = bool((body or {}).get("discuss_only"))
        job_id = self._session_job(sid, sess["novel_uid"], text,
                                   discuss_only=discuss_only)
        busy[sid] = job_id
        return 200, {"ok": True, "job_id": job_id}

    def _session_job(self, session_id: int, novel_uid: str, text: str,
                     discuss_only: bool = False) -> str:
        from ..novels import session as novels_session
        # 配置解析必须在登记 job 之前（对照 novel_ai 的顺序）：未配 Key 时
        # _novel_llm 抛 ApiError，先登记会在 _ai_jobs 留下 done:False 的僵尸，
        # /api/novels/ai/active 永远吐「进行中」
        cfg, scene = self._novel_llm()
        job_id = self._ai_job_id()
        job = {"text": "", "reasoning": "", "done": False, "error": None,
               "events": [], "stop": False, "created": time.time(),
               "thinking": [], "activity": None, "lock": threading.Lock(),
               "meta": {"kind": "session", "novel_uid": novel_uid,
                        "session_id": session_id}}
        self._ai_jobs()[job_id] = job

        def _work():
            try:
                def on_event(ev):
                    with job["lock"]:
                        evs = job.get("events") or []
                        evs.append(ev)
                        job["events"] = evs[-200:]

                def on_progress(r):
                    if r:
                        with job["lock"]:
                            job["reasoning"] = r[-8000:]

                def on_content(chunk):
                    # 流式 reply 预览（打字机）；动作摘要在结束后再拼上
                    with job["lock"]:
                        job["text"] = chunk or job.get("text") or ""

                def on_think(turn, text):
                    with job["lock"]:
                        rounds = job.get("thinking") or []
                        if rounds and rounds[-1].get("turn") == turn:
                            rounds[-1] = {"turn": turn,
                                          "text": (text or "")[:6000]}
                        else:
                            rounds = (rounds + [
                                {"turn": turn, "text": (text or "")[:6000]}])[-24:]
                        job["thinking"] = rounds

                def on_activity(a):
                    with job["lock"]:
                        job["activity"] = {**a, "at": time.time()}

                out = novels_session.run_session_turn(
                    self.storage, novel_uid, session_id, text, cfg, scene,
                    on_event=on_event, on_progress=on_progress,
                    on_content=on_content,
                    should_stop=lambda: bool(job.get("stop")),
                    on_think=on_think, on_activity=on_activity,
                    discuss_only=discuss_only)
                with job["lock"]:
                    job["text"] = out.get("reply") or ""
                    job["thinking"] = (out.get("thinking")
                                       or job.get("thinking") or [])
                    job["activity"] = None
                    job["events"] = (out.get("events") or [])[-200:]
                    job["done"] = True
            except Exception as e:   # noqa: BLE001
                log.exception("会话轮次失败 session=%s", session_id)
                with job["lock"]:
                    job["error"] = str(e)
                    job["done"] = True
            finally:
                busy = getattr(self, "_session_busy", None)
                if busy is not None:
                    busy.pop(session_id, None)

        # 会话回合也可能跑很久（多轮工具）：线程句柄给僵尸清理判活
        job["thread"] = threading.Thread(target=_work,
                                         name=f"novel-session-{session_id}",
                                         daemon=True)
        job["thread"].start()
        return job_id
