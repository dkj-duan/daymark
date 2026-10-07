"""小说 AI 的域逻辑：上下文装配、章节存档解析与写回、伏笔状态机。

防记忆错乱的三根支柱都在这里：
1. 上下文配方（build_messages）：正文原文只有上一章结尾 2000 字，其余全走
   设定集当前态 + 摘要链——状态从显式状态库来，不从原文猜；
2. 铁律 system：只用名册人物/标准名/不违反硬规则/时间衔接/伏笔按账本；
3. 存档写回（apply_archive）：AI 产出的结构化 JSON 经人审（或批量信任模式）
   后写回设定集，下一章的上下文来自这里。
"""
from __future__ import annotations

import json
import re

# 上下文预算（字符）；装配总量再设总闸，超了从尾部块开始砍
_BUDGET = {
    "rules": 1500,        # 世界观硬规则
    "outline": 2500,      # 总纲 + 本卷卷纲
    "roster": 1200,       # 人物名册（全员：标准名+别名+一句话）
    "char_card": 500,     # 每张出场人物详卡
    "foreshadow": 1200,   # 未收伏笔清单
    "timeline": 400,      # 时间线近况
    "prev_summary": 300,  # 每章摘要
    "prev_tail": 2000,    # 上一章结尾原文（唯一入上下文的原文）
    "card": 1000,         # 本章章节卡
    "digest": 3000,       # 全书大事记（已写章节的一行摘要链）
}
# 总闸：原 16000 时尾部的「章节卡/细纲」经常被裁掉（最该被看到的指令反而没了）
_TOTAL_BUDGET = 26000
_PREV_SUMMARY_CHAPTERS = 3

NOVEL_STYLE_PROMPTS = {
    "fanqie": {
        "label": "番茄爽文",
        "system": "你是顶级番茄网文作家，擅长创作病毒式传播的爆款小说。写作风格硬要求："
                  "在前 3 句话内引入情节冲突，开场段用生动、高冲击的视觉描写确立"
                  "背景、冲突、悬念三要素；主角具备身份、能力、道德的三维对比；"
                  "对话 70% 潜台词、30% 流行网络用语；每章引入一个记忆锚点"
                  "（一道伤疤、一句口头禅、一个标志性动作）；每 200 字左右一个独立的满足点；"
                  "关键转折用动作驱动的描写增强紧张感；每章以悬念钩子结尾提高留存；"
                  "制造强烈的期待、吸引、诱惑与对比；对话推动情节，对话标签自然；"
                  "减少 AI 腔（禁用「然而」「但是」「坚定地」这类填充词）；"
                  "叙事节奏不能缓慢，不留无意义的词句。",
    },
    "zhihu": {
        "label": "知乎短篇",
        "system": "你是顶级知乎风格短篇小说作家。写作风格硬要求：全文第一人称视角；"
                  "所有对话引号一律使用「」（角括号）而不是双引号；"
                  "极短段落——每段一句话，频繁换行，冷峻克制的短句节奏；"
                  "强情绪开场（一句话抛出命运级反转），信息一层层揭开，每段结尾留小钩子；"
                  "冷静叙述中埋强烈情感，结尾要有后劲；"
                  "对话简短锋利，叙述句与对话句交替推进。",
    },
    "literary": {
        "label": "通用文学",
        "system": "你是严肃文学与类型小说兼备的职业作家。"
                  "注重语言的准确与画面感，人物动机真实可信，情节服务于人物弧光；"
                  "节奏张弛有度，避免套路化与模板化表达。",
    },
}

NOVEL_LENGTH_PRESETS = {
    "short": {"label": "短篇", "volumes": "1 卷", "chapters": "6-10 章",
              "words": "每章 2000-3000 字", "total": "全书约 2-3 万字"},
    "medium": {"label": "中篇", "volumes": "2-3 卷", "chapters": "第一卷 12-15 章",
               "words": "每章 3000 字左右", "total": "全书 10-30 万字"},
    "long": {"label": "长篇", "volumes": "3-4 卷", "chapters": "第一卷 15 章",
             "words": "每章 3000-6000 字", "total": "全书 50 万字以上"},
}


def _style_system(style: str) -> str:
    return (NOVEL_STYLE_PROMPTS.get(style) or {}).get("system", "")


SYSTEM_RULES = (
    "你是职业长篇小说作家，正在写作用户的作品。以下铁律每一条都不可违反：\n"
    "1. 人物以【人物名册】为准；确需出场的名册外新角色，直接像既有角色一样"
    "自然写进正文即可，登记由系统在「本章存档」环节自动完成。\n"
    "2. 提到人物必须使用设定集里的标准名或其别名，不得自创称呼。\n"
    "3. 不得违反【世界观硬规则】。\n"
    "4. 故事时间必须衔接【时间线近况】给出的当前时间，不得跳跃或倒流。\n"
    "5. 伏笔只按【伏笔账本】处理：只能回收账本中登记的伏笔，不得凭空回收。\n"
    "6. 只输出正文本身，不要任何解释、前言或结语；"
    "正文写完即止，禁止追加任何元信息——存档块、新人物登记、设定补充、作者注、"
    "写作说明或形如【本章存档·…】的标记一律不许出现在正文里。"
    "排版遵循网文惯例：**短段高频换行**——一个动作、一句对话、一个画面、"
    "一个念头就独立成段（通常每段 1-2 句，绝不超过 3 句），写完一段立即换行，"
    "禁止把多个情节挤进同一个长段；段与段之间空一行；"
    "每段以两个全角空格（　　）开头缩进；"
    "不使用任何 Markdown 标题（#）、加粗、列表或代码块。")


def chapter_global_no(storage, novel_uid: str, chapter_id: int) -> int:
    """章节的全局序号（跨卷 1 起），用于伏笔账本的埋于/收于章号。"""
    rows = storage.list_chapters(novel_uid)
    for i, r in enumerate(rows, 1):
        if r["id"] == chapter_id:
            return i
    return 0


def _clip(text: str, limit: int) -> str:
    t = (text or "").strip()
    return t if len(t) <= limit else t[:limit] + "…"


# 模型偶尔会在正文末尾自己补一块「存档/登记」元信息——兜底裁掉
_META_TAIL_RE = re.compile(
    r"\s*\n?(?:【本章存档[^】]*】|【存档[^】]*】|【新人物登记】)[\s\S]*$")


def strip_meta_tail(text: str, limit: int = 4000) -> str:
    """只裁正文尾部、且块不太长的元信息尾巴：宁可漏留也不误删正文。"""
    t = text or ""
    m = _META_TAIL_RE.search(t)
    if not m or len(t) - m.start() > limit:
        return t
    return t[:m.start()].rstrip("\n")


def _bible_by_category(storage, novel_uid: str) -> dict:
    out = {}
    for c in ("character", "world", "plotline", "foreshadow", "timeline"):
        out[c] = storage.list_bible(novel_uid, c)
    return out


def _char_display(card: dict) -> str:
    """人物名册行：定位标签 + 标准名（别名）— 一句话定位。"""
    ex = card.get("extras") or {}
    role = ex.get("role") or ""
    aliases = "、".join(ex.get("aliases") or [])
    head = (f"[{role}]" if role else "") + card["name"]
    if aliases:
        head += f"（别名：{aliases}）"
    one = _clip(card.get("content") or "", 60).replace("\n", " ")
    return f"- {head}：{one}"


def _rules_text(world_cards: list) -> str:
    rules = []
    for c in world_cards:
        r = (c.get("extras") or {}).get("rules") or ""
        if r:
            rules.append(f"- {c['name']}：{_clip(r, 300)}")
    return "\n".join(rules)


def _volume_of(novel: dict, volume_idx: int) -> dict:
    for v in novel.get("volumes") or []:
        if int(v.get("idx", 0)) == int(volume_idx):
            return v
    return {}


def build_roster(storage, novel_uid: str) -> str:
    chars = storage.list_bible(novel_uid, "character")
    return "\n".join(_char_display(c) for c in chars)


def open_foreshadows(storage, novel_uid: str) -> list:
    out = []
    for c in storage.list_bible(novel_uid, "foreshadow"):
        ex = c.get("extras") or {}
        if ex.get("status", "open") not in ("paid",):
            out.append({"id": c["id"], "name": c["name"],
                        "content": c.get("content") or "",
                        "planted_ch": ex.get("planted_ch"),
                        "fb": ex.get("fb") or "",
                        "strength": ex.get("strength") or 5,
                        "suggest_pos": ex.get("suggest_pos") or ""})
    return out


def next_fb_no(storage, novel_uid: str) -> str:
    """下一个伏笔编号（FB01 起），已占位的取最大值 +1。"""
    mx = 0
    for c in storage.list_bible(novel_uid, "foreshadow"):
        m = re.match(r"FB(\d+)", (c.get("extras") or {}).get("fb") or "")
        if m:
            mx = max(mx, int(m.group(1)))
    return f"FB{mx + 1:02d}"


def build_messages(storage, novel_uid: str, chapter_id, action: str,
                   selection: str = "", prompt: str = "") -> tuple:
    """按动作装配 (system, user, temperature)。novel 场景共用一套铁律 system。"""
    novel = storage.get_novel(novel_uid)
    if not novel:
        raise ValueError("书不存在")
    b = _bible_by_category(storage, novel_uid)
    rules = _rules_text(b["world"])
    style_sys = _style_system(novel.get("style") or "")
    length_preset = NOVEL_LENGTH_PRESETS.get(
        novel.get("length_type") or "long", NOVEL_LENGTH_PRESETS["long"])

    parts = []   # (标签, 内容, 预算) 块，按优先级排列
    if action in ("gen_chapter", "chapter_card", "continue"):
        if rules:
            parts.append(("世界观硬规则（不可违反）", rules, _BUDGET["rules"]))
        vol = {}
        if chapter_id:
            ch = storage.get_chapter(chapter_id)
            vol = _volume_of(novel, (ch or {}).get("volume_idx", 1))
        outline = _clip(novel.get("synopsis") or "", _BUDGET["outline"])
        if vol.get("summary"):
            outline += f"\n\n【本卷纲】{_clip(vol['summary'], 800)}"
        parts.append(("总纲", outline, _BUDGET["outline"] + 900))
        parts.append(("人物名册（只允许使用其中的人物，称呼用标准名或别名）",
                      build_roster(storage, novel_uid), _BUDGET["roster"]))

    if action in ("gen_chapter", "continue", "chapter_card") and chapter_id:
        ch = storage.get_chapter(chapter_id)
        card = ch.get("card") or {}
        for name in (card.get("characters") or []):
            hit = next((c for c in b["character"]
                        if c["name"] == name
                        or name in (c.get("extras") or {}).get("aliases", [])), None)
            if hit:
                ex = hit.get("extras") or {}
                body = f"（基础）{_clip(hit.get('content') or '', _BUDGET['char_card'])}"
                goals = ex.get("goals") or {}
                tri = "；".join(filter(None, [
                    f"表面追求：{goals.get('surface', '')}" if goals.get("surface") else "",
                    f"深层渴望：{goals.get('deep', '')}" if goals.get("deep") else "",
                    f"灵魂需求：{goals.get('soul', '')}" if goals.get("soul") else "",
                ]))
                if tri:
                    body += f"\n（驱动力三角）{tri}"
                for key, label in (("secrets", "秘密"), ("weaknesses", "弱点"),
                                   ("speech", "台词风格")):
                    if ex.get(key):
                        body += f"\n（{label}）{_clip(ex[key], 200)}"
                if ex.get("state"):
                    body += f"\n（当前状态）{_clip(ex['state'], 400)}"
                parts.append((f"人物卡·{hit['name']}", body,
                              _BUDGET["char_card"] + 900))
        fo = open_foreshadows(storage, novel_uid)
        if fo:
            lines = "\n".join(
                f"- 【{f['fb'] or 'FB?'}】{f['name']}"
                f"（强度{f['strength']}/10，埋于第{f['planted_ch'] or '?'}章"
                + (f"，建议位置：{f['suggest_pos']}" if f['suggest_pos'] else "")
                + f"）：{_clip(f['content'], 150)}"
                for f in fo)
            parts.append(("未收伏笔账本（只可回收其中登记的伏笔）", lines,
                          _BUDGET["foreshadow"]))
        rows = storage.list_chapters(novel_uid)
        prevs = [r for r in rows if r["id"] != chapter_id and r.get("summary")]
        recent = prevs[-_PREV_SUMMARY_CHAPTERS:]
        if recent:
            chain = "\n".join(
                f"- 第{chapter_global_no(storage, novel_uid, r['id'])}章"
                f"《{r['title'] or '未命名'}》："
                f"{_clip(r['summary'], _BUDGET['prev_summary'])}" for r in recent)
            parts.append(("前情摘要", chain,
                          _BUDGET["prev_summary"] * _PREV_SUMMARY_CHAPTERS + 200))
        last_timeline = next((r.get("timeline") for r in reversed(rows)
                              if r["id"] != chapter_id and r.get("timeline")), "")
        if last_timeline:
            parts.append(("时间线近况（本章时间必须衔接）",
                          _clip(last_timeline, 200), _BUDGET["timeline"]))
        pos = next((i for i, r in enumerate(rows) if r["id"] == chapter_id), None)
        if pos is not None and pos > 0:
            prev = rows[pos - 1]
            tail = _clip((prev.get("body") or "")[-_BUDGET["prev_tail"]:],
                         _BUDGET["prev_tail"])
            if tail:
                parts.append((f"上一章《{prev['title'] or '未命名'}》结尾原文",
                              tail, _BUDGET["prev_tail"]))
        if ch.get("outline") or card:
            card_txt = _clip(ch.get("outline") or "", 300)
            if card:
                card_txt += "\n" + _clip(json.dumps(card, ensure_ascii=False),
                                         _BUDGET["card"])
            parts.append(("本章章节卡/细纲", card_txt, _BUDGET["card"] + 300))
        # 全书大事记：已写章节的事件链（一行一章）。放在最后——超总闸时最先被砍，
        # 保住前面的名册/伏笔/章节卡这些不能丢的块。
        digests = [r for r in rows if r["id"] != chapter_id and r.get("summary")]
        if digests:
            idx_of = {r["id"]: i + 1 for i, r in enumerate(rows)}
            lines, used = [], 0
            for r in reversed(digests):       # 新→旧凑够预算就停
                line = (f"- 第{idx_of.get(r['id'], 0)}章"
                        f"《{r['title'] or '未命名'}》：{_clip(r['summary'], 90)}")
                if used + len(line) > _BUDGET["digest"]:
                    break
                lines.append(line)
                used += len(line)
            if len(lines) < len(digests):
                lines.append("…（更早章节的摘要已省略）")
            lines.reverse()
            parts.append(("全书大事记（已写章节按章序）", "\n".join(lines),
                          _BUDGET["digest"] + 300))

    if action == "archive" and chapter_id:
        ch = storage.get_chapter(chapter_id)
        parts.append(("本章正文（存档对象）", _clip(ch.get("body") or "", 16000), 16000))
        states = []
        for c in b["character"]:
            ex = c.get("extras") or {}
            states.append(f"- {c['name']}：{_clip(ex.get('state') or '（无记录）', 200)}")
        if states:
            parts.append(("人物当前状态（写本章前的状态基线）",
                          "\n".join(states), 4000))
        fo = open_foreshadows(storage, novel_uid)
        if fo:
            lines = "\n".join(f"- {f['name']}（埋于第{f['planted_ch'] or '?'}章）"
                              for f in fo)
            parts.append(("当前未收伏笔", lines, 800))

    if action == "review" and chapter_id:
        ch = storage.get_chapter(chapter_id)
        parts.append(("待审查正文", _clip(ch.get("body") or "", 16000), 16000))
        parts.append(("人物名册", build_roster(storage, novel_uid), _BUDGET["roster"]))
        if rules:
            parts.append(("世界观硬规则", rules, _BUDGET["rules"]))
        fo = storage.list_bible(novel_uid, "foreshadow")
        if fo:
            lines = []
            for c in fo:
                ex = c.get("extras") or {}
                st = ("已收" if ex.get("status") == "paid"
                      else f"未收（埋于第{ex.get('planted_ch') or '?'}章）")
                lines.append(f"- {c['name']}：{st}")
            parts.append(("伏笔账本", "\n".join(lines), 1500))

    if action == "synopsis_draft":
        chars = "\n".join(_char_display(c) for c in b["character"])
        if chars:
            parts.append(("人物", chars, 3000))
        worlds = "\n".join(f"- {c['name']}：{_clip(c.get('content') or '', 200)}"
                           for c in b["world"])
        if worlds:
            parts.append(("世界观", worlds, 2000))
        if prompt:
            parts.append(("作者想法", _clip(prompt, 1000), 1000))

    if action == "volume_summary" and prompt:   # prompt = 卷号
        rows = [r for r in storage.list_chapters(novel_uid)
                if r["volume_idx"] == int(prompt) and r.get("summary")]
        chain = "\n".join(f"- 第{chapter_global_no(storage, novel_uid, r['id'])}章"
                          f"《{r['title'] or ''}》：{_clip(r['summary'], 200)}"
                          for r in rows)
        parts.append((f"第{prompt}卷各章摘要", chain, 6000))

    if action == "bible_from_synopsis":
        parts.append(("总纲", _clip(novel.get("synopsis") or "", 4000), 4000))
        if prompt:
            parts.append(("作者简述", _clip(prompt, 1000), 1000))

    if action == "book_plan":
        parts.append(("篇幅要求", f"{length_preset['total']}；分 {length_preset['volumes']}；"
                      f"细纲为第一卷 {length_preset['chapters']}；{length_preset['words']}",
                      300))
        parts.append(("总纲", _clip(novel.get("synopsis") or "", _BUDGET["outline"]), _BUDGET["outline"] + 900))
        parts.append(("人物名册", build_roster(storage, novel_uid), _BUDGET["roster"]))
        worlds = "\n".join(f"- {c['name']}：{_clip(c.get('content') or '', 100)}"
                           + (f"（硬规则：{_clip((c.get('extras') or {}).get('rules') or '', 80)}）"
                              if (c.get('extras') or {}).get('rules') else "")
                           for c in b["world"])
        if worlds:
            parts.append(("世界观", worlds, 1200))
        fo = open_foreshadows(storage, novel_uid)
        if fo:
            lines = "\n".join(f"- 【{f['fb'] or 'FB?'}】{f['name']}（强度{f['strength']}/10，"
                              + (f"建议位置：{f['suggest_pos']}）" if f['suggest_pos'] else "）")
                              for f in fo)
            parts.append(("伏笔规划", lines, 1200))

    if action == "volume_plan":
        vol_idx = int(prompt) if str(prompt).strip().isdigit() else 1
        vol = _volume_of(novel, vol_idx)
        parts.append(("总纲", _clip(novel.get("synopsis") or "", _BUDGET["outline"]),
                      _BUDGET["outline"] + 900))
        if vol.get("summary"):
            parts.append((f"第{vol_idx}卷卷纲（本次要细化的卷）",
                          _clip(vol["summary"], 1200), 1200))
        parts.append(("人物名册", build_roster(storage, novel_uid), _BUDGET["roster"]))
        fo = open_foreshadows(storage, novel_uid)
        if fo:
            lines = "\n".join(
                f"- 【{f['fb'] or 'FB?'}】{f['name']}（强度{f['strength']}/10，"
                f"埋于第{f['planted_ch'] or '?'}章"
                + (f"，建议位置：{f['suggest_pos']}" if f['suggest_pos'] else "")
                + f"）：{_clip(f['content'], 100)}" for f in fo)
            parts.append(("未收伏笔账本", lines, _BUDGET["foreshadow"]))
        rows = storage.list_chapters(novel_uid)
        prevs = [r for r in rows if r.get("summary")][-_PREV_SUMMARY_CHAPTERS:]
        if prevs:
            chain = "\n".join(
                f"- 第{chapter_global_no(storage, novel_uid, r['id'])}章"
                f"《{r['title'] or ''}》：{_clip(r['summary'], _BUDGET['prev_summary'])}"
                for r in prevs)
            parts.append(("前情摘要（新章节必须衔接）", chain,
                          _BUDGET["prev_summary"] * 3 + 200))
        last_timeline = next((r.get("timeline") for r in reversed(rows)
                              if r.get("timeline")), "")
        if last_timeline:
            parts.append(("时间线近况（本卷第一章必须衔接）",
                          _clip(last_timeline, 200), _BUDGET["timeline"]))
        if rows:
            # 上一卷/上一章结尾原文：无摘要链时的强关联兜底
            prev = rows[-1]
            tail = _clip((prev.get("body") or "")[-_BUDGET["prev_tail"]:],
                         _BUDGET["prev_tail"])
            if tail:
                parts.append((f"全书最后一章《{prev['title'] or '未命名'}》结尾原文"
                              "（新卷第一章必须自然衔接）", tail, _BUDGET["prev_tail"]))
        existing = [r for r in rows if r["volume_idx"] == vol_idx]
        if existing:
            names = "、".join(f"《{r['title'] or ''}》" for r in existing[:10])
            parts.append(("本卷已有章节（新细纲不得重复）",
                          _clip(names, 400), 400))

    if action == "fix_issue" and chapter_id:
        ch = storage.get_chapter(chapter_id)
        parts.append(("本章正文", _clip(ch.get("body") or "", 16000), 16000))
        parts.append(("人物名册", build_roster(storage, novel_uid), _BUDGET["roster"]))
        if rules:
            parts.append(("世界观硬规则", rules, _BUDGET["rules"]))
        fo_all = storage.list_bible(novel_uid, "foreshadow")
        if fo_all:
            stage_txt = {"planned": "规划中", "planted": "已埋设",
                         "reinforced": "已强化", "paid": "已回收"}
            lines = []
            for c in fo_all:
                ex2 = c.get("extras") or {}
                st2 = stage_txt.get(ex2.get("status", "planted"),
                                    ex2.get("status", ""))
                tail = (f"（埋于第{ex2.get('planted_ch') or '?'}章）"
                        if ex2.get("planted_ch") else "")
                lines.append(f"- 【{ex2.get('fb') or 'FB?'}】{c['name']}：{st2}{tail}")
            parts.append(("伏笔账本", "\n".join(lines), 1500))

    if action == "chapter_summary" and chapter_id:
        ch = storage.get_chapter(chapter_id)
        parts.append(("本章正文", _clip(ch.get("body") or "", 16000), 16000))

    # 组装（总闸裁剪：超预算从尾部块开始砍，保高优先级头部）
    used = 0
    kept = []
    for label, content, budget in parts:
        content = _clip(content, budget)
        if kept and used + len(content) > _TOTAL_BUDGET:
            break
        used += len(content)
        kept.append(f"【{label}】\n{content}")

    action_cfg = _ACTIONS.get(action)
    if action_cfg is None:
        raise ValueError(f"未知的小说 AI 动作：{action}")
    user = "\n\n".join(kept)
    if user:
        user += "\n\n"
    instruction = action_cfg["instruction"]
    if action == "restyle":
        instruction = (f"请改写选中文本的文风，让它{prompt or '更正式、书面化'}。"
                       "保持情节事实与人物语气，只输出改写后文本。")
    user += f"【任务】{instruction}"
    if selection:
        user += f"\n\n【用户选中的文本】\n{selection[:6000]}"
    if prompt and action == "fix_issue":
        # 指令里引用的就是这个标签，问题本体必须真的带上（否则模型只能瞎猜）
        user += f"\n\n【待修复问题】\n{prompt[:2000]}"
    elif prompt and action in ("gen_chapter", "continue", "polish", "shorten",
                               "expand", "review", "synopsis_draft"):
        user += f"\n\n【作者附加要求】\n{prompt[:2000]}"
    system = SYSTEM_RULES
    if style_sys:
        system = style_sys + "\n\n" + system
    return system, user, action_cfg.get("temperature", 0.7)


_ACTIONS = {
    "gen_chapter": {
        "instruction": "请按【本章章节卡/细纲】写出本章完整正文："
                       "以自然场景开场，衔接上一章结尾的情节与情绪；"
                       "3000-6000 字；人物言行符合其性格与当前状态；"
                       "本章的伏笔操作必须落实到正文：细纲要求埋设的要有清晰的"
                       "埋设描写，要求强化的要加深线索，要求回收的要完成揭示；"
                       "结尾留有推进后文的钩子。"
                       "排版为网文体：短段高频换行——每段只写 1-2 句"
                       "（一个动作/一句对话/一个画面），禁止长段落；"
                       "段首两个全角空格缩进，段间空一行，"
                       "不用 Markdown 标题、加粗、列表或代码块。"
                       "写到最后一段就结束，不要输出存档、登记、设定说明等任何正文之外的内容。",
        "temperature": 0.75,
    },
    "continue": {
        "instruction": "请从当前光标处继续写作：衔接已有内容的语气与节奏，"
                       "续写 500-1500 字即可停下，不要重复原文。"
                       "排版为网文体：每段 1-2 句、短段高频换行，"
                       "段首两个全角空格缩进、段间空一行，不用 Markdown 标记。",
        "temperature": 0.75,
    },
    "chapter_card": {
        "instruction": "请基于总纲、卷纲、前情与未收伏笔，起草下一章的章节卡。"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"title":"章名","outline":"一句话章纲","characters":["人物标准名"],'
                       '"scene":"场景","conflict":"目标/冲突/转折",'
                       '"suspense":1到10的悬念强度,"turn":"无|小|大|重大 之一的转折量级",'
                       '"target_words":目标字数数字,'
                       '"foreshadow_ops":{"plant":["要埋设的伏笔名"],"pay":["要回收的伏笔名，引用账本编号或名字"]},'
                       '"time_place":"时间地点（衔接前文时间）"}。'
                       "characters 只能选名册中的人物；pay 只能从未收伏笔账本里选；"
                       "悬念强度与转折量级按剧情节奏诚实评估。",
        "temperature": 0.6,
    },
    "archive": {
        "instruction": "请通读本章正文，对照人物当前状态基线与当前未收伏笔，"
                       "输出本章存档。只输出 JSON（不要代码块包裹），格式："
                       '{"summary":"本章事件摘要（200-300字，事件层面，供后文当前情）",'
                       '"timeline":"本章故事内时间推进（如：第3天夜→第4天晨）",'
                       '"character_updates":[{"name":"标准名","state":"本章结束后的完整当前状态"}],'
                       '"new_characters":[{"name":"名册外新人物","desc":"一句话设定"}],'
                       '"foreshadow_planted":[{"name":"伏笔名","content":"伏笔内容",'
                       '"strength":1到10,"suggest_pos":"建议回收位置"}],'
                       '"foreshadow_reinforced":[{"name":"账本中已有并本章强化的伏笔名"}],'
                       '"foreshadow_paid":[{"name":"回收的伏笔名"}],'
                       '"world_updates":[{"name":"设定名","content":"补充设定"}]}。'
                       "character_updates 覆盖名册内本章有状态变化的人物"
                       "（state 写全量现状）；没有变化的类别输出空数组；"
                       "不要臆造正文里没有的内容。",
        "temperature": 0.2,
    },
    "review": {
        "instruction": "请做一致性审查：对照人物名册、硬规则、伏笔账本与时间线，"
                       "逐条列出本章正文的问题。只输出 JSON（不要代码块包裹），格式："
                       '{"issues":[{"type":"unknown_character|timeline|rule|foreshadow",'
                       '"detail":"问题描述","quote":"正文原句"}]}。'
                       'foreshadow 类问题包括：回收了账本不存在的伏笔、'
                       '跳过强化直接回收长线伏笔、账本伏笔被提及但未按建议位置处理。'
                       '没有问题输出 {"issues":[]}。',
        "temperature": 0.2,
    },
    "fix_issue": {
        "instruction": "请针对【待修复问题】给出最小修复方案，不要扩大改动。"
                       "只输出 JSON（不要代码块包裹），按问题类型四选一："
                       '若问题是出现了名册外人物：'
                       '{"kind":"register_character","name":"人物标准名","desc":"依据正文的一句话人物设定"}；'
                       '若问题是伏笔与账本对不上（正文新埋了账本没有的伏笔）：'
                       '{"kind":"register_foreshadow","name":"伏笔名","content":"伏笔内容","strength":1到10}；'
                       '若问题是时间断裂或违反硬规则（正文写错了）：'
                       '{"kind":"rewrite","original":"需要修改的正文原句，一字不改照抄",'
                       '"text":"修复后的完整段落，保持排版与前后文衔接"}；'
                       '若以上都不适用：{"kind":"unfixable","reason":"原因"}。'
                       "rewrite 的 original 必须与正文完全一致以便定位。",
        "temperature": 0.2,
    },
    "synopsis_draft": {
        "instruction": "请基于人物与世界观设定（及作者想法，如有），起草本书三幕式总纲："
                       "第一幕（开端与激励）、第二幕（对抗与升级）、第三幕（决战与结局），"
                       "每幕一段，合计 600-1200 字。直接输出总纲正文。",
        "temperature": 0.7,
    },
    "volume_summary": {
        "instruction": "请把本卷各章摘要汇总成一段卷纲摘要（200-400 字：本卷主线推进、"
                       "关键转折、卷末状态）。直接输出摘要正文。",
        "temperature": 0.3,
    },
    "chapter_summary": {
        "instruction": "请为本章写事件摘要（200-300 字：谁做了什么、关键转折、"
                       "本章结束时人物与局势状态）。只输出摘要本身。",
        "temperature": 0.3,
    },
    "extract_bible": {
        "instruction": "请从本章正文中提取应当登记进设定集的内容。只输出 JSON"
                       "（不要代码块包裹），格式："
                       '{"suggestions":[{"category":"character|world|plotline|'
                       'foreshadow|timeline","name":"设定名","content":"设定内容"}]}。'
                       "只提取正文明确出现且现有设定未覆盖的；新人物一律 "
                       "category=character；疑似伏笔 category=foreshadow。",
        "temperature": 0.2,
    },
    "bible_from_synopsis": {
        "instruction": "请基于总纲为本书生成核心设定集。只输出 JSON（不要代码块包裹），格式："
                       '{"characters":[{"name":"标准名","role":"主角|配角|反派","desc":'
                       '"外貌/性格/背景一段话","aliases":["别名"],"goals":{"surface":"表面追求",'
                       '"deep":"深层渴望","soul":"灵魂需求"},"secrets":"秘密","weaknesses":"弱点",'
                       '"speech":"台词风格"}],"worlds":[{"name":"设定名","content":"设定内容",'
                       '"rules":"硬规则，可空"}],"foreshadows":[{"name":"伏笔名","content":"伏笔内容",'
                       '"strength":1到10,"suggest_pos":"建议埋设/回收位置"}]}。'
                       "characters 4-6 个（必须含 1 主角 1 反派，名字要有辨识度）；"
                       "worlds 2-4 个（至少 1 个带硬规则）；foreshadows 4-6 条长线伏笔。",
        "temperature": 0.7,
    },
    "book_plan": {
        "instruction": "请基于总纲与设定集，生成分卷大纲与第一卷细纲。只输出 JSON"
                       "（不要代码块包裹），格式："
                       '{"volumes":[{"idx":1,"title":"卷名","summary":"本卷主线100-200字"}],'
                       '"chapters":[{"volume_idx":1,"title":"第X章 章名","outline":"一句话章纲",'
                       '"characters":["出场人物标准名"],"scene":"场景","conflict":"目标/冲突/转折",'
                       '"suspense":1到10,"turn":"无|小|大|重大","target_words":3000,'
                       '"foreshadow_ops":{"plant":["新伏笔名"],"pay":["回收的伏笔名"]},'
                       '"time_place":"时间地点"}]}。'
                       "volumes 2-4 卷覆盖全书三幕；chapters 为第一卷前 10-15 章细纲，"
                       "其中第 1-3 章是黄金三章：强钩子开场、主角觉醒/核心事件爆发、章末必留钩；"
                       "characters 只能选名册人物；"
                       "伏笔排期是硬要求：伏笔账本中每条伏笔都必须有归宿——在章节的 "
                       "foreshadow_ops.plant 安排埋设、.pay 安排回收，"
                       "第一卷排不完的写入后续卷的卷纲摘要中注明；不得有条目被遗漏。",
        "temperature": 0.7,
    },
    "volume_plan": {
        "instruction": "请基于总纲、本卷卷纲、前情摘要与未收伏笔，为本卷生成章节细纲，"
                       "并与已有章节自然衔接（第一章必须接住前情与时间线）。"
                       "只输出 JSON（不要代码块包裹），格式："
                       '{"chapters":[{"volume_idx":本卷号,"title":"第X章 章名","outline":"一句话章纲",'
                       '"characters":["出场人物标准名"],"scene":"场景","conflict":"目标/冲突/转折",'
                       '"suspense":1到10,"turn":"无|小|大|重大","target_words":3000,'
                       '"foreshadow_ops":{"plant":["新伏笔名"],"pay":["回收的伏笔名"]},'
                       '"time_place":"时间地点"}]}。'
                       "章数按本卷卷纲体量给足；characters 只能选名册人物；"
                       "pay 只能回收未收伏笔账本里的；"
                       "伏笔排期是硬要求：未收伏笔账本中建议位置或剧情节奏落在本卷的伏笔，"
                       "必须逐条安排到具体章节的 foreshadow_ops（pay 回收 / reinforce 强化），"
                       "新埋的计入 plant；本卷末章应推进或回收至少一条长线伏笔。",
        "temperature": 0.7,
    },
    "polish": {
        "instruction": "请改进选中的正文：修正错别字与语病，让文字更有表现力，"
                       "保持叙事视角、人物语气与短段落排版（每段 1-2 句），"
                       "只输出改进后的文本。",
        "temperature": 0.5,
    },
    "shorten": {
        "instruction": "请把选中的正文改得更精炼：删冗余、保关键情节与信息，"
                       "只输出改写后文本。",
        "temperature": 0.3,
    },
    "expand": {
        "instruction": "请把选中的正文扩写得更细致：补充感官细节与人物微表情，"
                       "不改变情节事实，只输出改写后文本。",
        "temperature": 0.6,
    },
    "restyle": {
        "instruction": "",
        "temperature": 0.5,   # 运行时按 prompt 拼风格词
    },
    "translate": {
        "instruction": "请翻译选中文本：中文译英文，否则译成中文，只输出译文。",
        "temperature": 0.2,
    },
}

NOVEL_ACTIONS = _ACTIONS

# 正文类动作关思考（thinking.type=disabled 是该接口唯一生效的开关）：
# 思考不涨文笔、首字更慢，且与正文共享 max_tokens——长思考会把 3000-6000 字正文
# 挤成「只输出思考没有正文」。结构化动作（细纲/存档/审查/规划）保留默认思考。
_NO_THINKING_ACTIONS = frozenset({
    "gen_chapter", "continue", "polish", "shorten", "expand", "restyle",
    "translate",
})
for _a in _NO_THINKING_ACTIONS:
    if _a in _ACTIONS:
        _ACTIONS[_a]["thinking"] = False


def llm_cfg(cfg: dict, action: str) -> dict:
    """把该动作的思考开关注入 cfg（llm_call* 从 cfg 读，不改调用签名，
    既有调用方与测试零改动）。"""
    flag = (_ACTIONS.get(action) or {}).get("thinking")
    if flag is None:
        return cfg
    return {**(cfg or {}), "thinking": flag}


def parse_json_block(text: str):
    """从 LLM 输出里抠 JSON：剥 ```json 围栏 → 平衡花括号截取 → json.loads。"""
    if not text:
        return None
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", t, re.S)
    if m:
        try:
            return json.loads(m.group(1))
        except ValueError:
            pass
    start = t.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(t)):
        ch = t[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(t[start:i + 1])
                except ValueError:
                    return None
    return None


def _find_character(storage, novel_uid: str, name: str):
    if not name:
        return None
    for c in storage.list_bible(novel_uid, "character"):
        if c["name"] == name or name in (c.get("extras") or {}).get("aliases", []):
            return c
    return None


def apply_archive(storage, novel_uid: str, chapter_id: int, data: dict) -> dict:
    """把存档 JSON 写回状态库（人审后由前端调用；批量模式自动调用）。
    伏笔状态机：planted→open 记埋于章号；paid→记收于章号。返回应用摘要。"""
    applied = {"characters": [], "new_characters": [], "planted": [],
               "paid": [], "world": []}
    ch_no = chapter_global_no(storage, novel_uid, chapter_id)

    if data.get("summary"):
        storage.update_chapter(chapter_id, summary=str(data["summary"])[:2000])
    if data.get("timeline"):
        storage.update_chapter(chapter_id, timeline=str(data["timeline"])[:200])

    for u in data.get("character_updates") or []:
        card = _find_character(storage, novel_uid, u.get("name"))
        if card:
            ex = dict(card.get("extras") or {})
            ex["state"] = str(u.get("state") or "")[:1500]
            storage.update_bible(card["id"], extras=ex)
            applied["characters"].append(card["name"])
    for nc in data.get("new_characters") or []:
        name = str(nc.get("name") or "").strip()[:100]
        if not name or _find_character(storage, novel_uid, name):
            continue
        storage.add_bible(novel_uid, "character", name,
                          str(nc.get("desc") or "")[:2000], {})
        applied["new_characters"].append(name)

    for f in data.get("foreshadow_planted") or []:
        name = str(f.get("name") or "").strip()[:100]
        if not name:
            continue
        try:
            strength = max(1, min(10, int(f.get("strength") or 5)))
        except (TypeError, ValueError):
            strength = 5
        # 优先认领"规划中"的同名卡（向导/提炼预排的伏笔），不重复建卡
        planned = next((c for c in storage.list_bible(novel_uid, "foreshadow")
                        if c["name"] == name
                        and (c.get("extras") or {}).get("status") == "planned"), None)
        if planned:
            ex = dict(planned.get("extras") or {})
            ex["status"] = "planted"
            ex["planted_ch"] = ch_no
            if f.get("strength"):
                ex["strength"] = strength
            storage.update_bible(planned["id"], extras=ex)
            applied["planted"].append(name)
            continue
        storage.add_bible(novel_uid, "foreshadow", name,
                          str(f.get("content") or "")[:2000],
                          {"status": "planted", "fb": next_fb_no(storage, novel_uid),
                           "strength": strength,
                           "suggest_pos": str(f.get("suggest_pos") or "")[:200],
                           "planted_ch": ch_no})
        applied["planted"].append(name)
    if applied["planted"]:
        # 埋设补记进本章细纲的 plant 列表（细纲与实际保持一致）
        ch_row = storage.get_chapter(chapter_id)
        card = dict(ch_row.get("card") or {})
        ops = dict(card.get("foreshadow_ops") or {})
        plant = list(ops.get("plant") or [])
        for n in applied["planted"]:
            if n not in plant:
                plant.append(n)
        ops["plant"] = plant
        card["foreshadow_ops"] = ops
        storage.update_chapter(chapter_id, card=card)
    for f in data.get("foreshadow_reinforced") or []:
        name = f.get("name") if isinstance(f, dict) else str(f)
        card = next((c for c in storage.list_bible(novel_uid, "foreshadow")
                     if c["name"] == name
                     and (c.get("extras") or {}).get("status") == "planted"), None)
        if card:
            ex = dict(card.get("extras") or {})
            ex["status"] = "reinforced"
            ex["reinforced_ch"] = ch_no
            ex["strength"] = min(10, int(ex.get("strength") or 5) + 2)
            storage.update_bible(card["id"], extras=ex)
            applied.setdefault("reinforced", []).append(card["name"])
    for f in data.get("foreshadow_paid") or []:
        card = next((c for c in storage.list_bible(novel_uid, "foreshadow")
                     if c["name"] == f.get("name")
                     and (c.get("extras") or {}).get("status", "open")
                     in ("open", "planted", "reinforced")), None)
        if card:
            ex = dict(card.get("extras") or {})
            ex["status"] = "paid"
            ex["paid_ch"] = ch_no
            storage.update_bible(card["id"], extras=ex)
            applied["paid"].append(card["name"])

    for w in data.get("world_updates") or []:
        name = str(w.get("name") or "").strip()[:100]
        if not name:
            continue
        card = next((c for c in storage.list_bible(novel_uid, "world")
                     if c["name"] == name), None)
        if card:
            merged = _clip((card.get("content") or "") + "\n"
                           + str(w.get("content") or ""), 8000)
            storage.update_bible(card["id"], content=merged)
        else:
            storage.add_bible(novel_uid, "world", name,
                              str(w.get("content") or "")[:2000], {})
        applied["world"].append(name)
    return applied
