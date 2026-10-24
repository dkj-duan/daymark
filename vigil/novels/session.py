"""小说会话智能体（MiMoCode 式）：一本书多个持久会话，自然语言下指令，
AI 自己定位章节/阶段，读工具查证 + 动作执行（写/改/续/评/档）。

模型最终一轮输出 JSON：{"reply": "给用户的话", "actions": [{kind, ...}]}。
动作由本模块顺序执行（每步 llm_call/直写库），结果摘要拼进回复与 events；
不再追加第二轮 LLM（控成本，摘要机械生成）。
"""
from __future__ import annotations

import json
import logging
import re
import time

from ..context_budget import (estimate_tokens, fit_history, msg_tokens,
                              summary_block)

log = logging.getLogger("vigil.novel_session")

# 单回合动作上限（防止一次塞一打生成任务烧预算）
# 重活（LLM 生成/评审/存档）与手术刀分开计数：改十处正文不挤占写章额度。
MAX_ACTIONS = 6
MAX_CHEAP_ACTIONS = 20
# 本地字符串运算的正文手术刀动作（不调 LLM，可一轮连改多处）
CHEAP_ACTION_KINDS = frozenset({
    "edit_chapter", "insert_text", "delete_text",
    # 设定集增删改：没有这些 kind 时模型说「改设定」却 actions=[]，一条也落不了
    "upsert_bible", "delete_bible", "replace_foreshadows",
    # 章节/书级结构写：完全权限（建章/删章/改元数据/调序/改书信息）
    "create_chapter", "delete_chapter", "set_chapter", "move_chapter",
    "set_novel", "set_volume", "set_summary", "set_facts",
    # 自动续写引擎与偏好记忆（本身不调 LLM）
    "start_run", "stop_run", "note_preference",
})

# 框架搭建的四个大件（动作名 → 阶段）：与工具层共用一张闸
# （novels_agent.FRAMEWORK_STAGES），一回合只推进一个，做完停下给用户过目。
from . import agent as _na
FRAMEWORK_ACTION_STAGES = _na.FRAMEWORK_STAGES
_FRAMEWORK_OVERRIDE = re.compile(
    r"一口气|一次搞定|一起生成|全部生成|连着做|不用停|直接走完|一起做了")


def book_context(storage, novel_uid: str) -> str:
    """紧凑书况：模型自己定位用（章节全表 + 总纲/卷纲概要 + 阶段）。"""
    novel = storage.get_novel(novel_uid) or {}
    rows = storage.list_chapters(novel_uid, with_body=False)
    _title = (novel.get("title") or "").strip()
    lines = [f"书名：{_title or '（未命名）'}"
             + ("（可改：更贴大纲的名字就直接 set_novel 落库）" if _title
                else "（作者未定名：生成总纲时拟一个并用 set_novel 落库）"),
             f"题材：{novel.get('genre') or '（未定）'}  风格：{novel.get('style') or '通用'}",
             f"篇幅档位：{novel.get('length_type') or 'long'}"]
    _sr = ""
    try:
        from .. import novels as _nm
        _sr = _nm.style_ref_text(storage, novel)
    except Exception:                     # 风格库缺失/异常不该拖垮会话上下文
        _sr = ""
    if _sr:
        lines.append("参考风格（写作时必须贴合）：" + _sr[:600])
    try:
        _styles = storage.list_styles() or []
    except AttributeError:
        _styles = []
    if _styles:
        lines.append("风格库（set_novel 的 style_ref 只能填这里的 uid）："
                     + "；".join(f"{s.get('name') or '未命名'}={s.get('uid')}"
                                 for s in _styles[:8]))
    syn = (novel.get("synopsis") or "").strip()
    lines.append("总纲："
                 + (syn[:600] + ("…" if len(syn) > 600 else "") if syn
                    else "（还没写）"))
    vols = novel.get("volumes") or []
    if vols:
        lines.append("卷纲：" + "；".join(
            f"卷{v.get('idx')}《{v.get('title') or ''}》"
            f"{str(v.get('summary') or '')[:60]}" for v in vols[:6]))
    lines.append(f"章节（全局序号）共 {len(rows)} 章：")
    for i, r in enumerate(rows, 1):
        wc = r.get("word_count") or 0
        state = "空" if not wc else f"{wc}字"
        lines.append(f"  第{i}章 id={r['id']} 卷{r.get('volume_idx')}《"
                     f"{r.get('title') or '（无题）'}》[{state}] "
                     f"{str(r.get('outline') or '')[:40]}")
    if not rows:
        lines.append("  （还没有章节）")
    plan = novel.get("agent_plan") or []
    if plan:
        lines.append("任务计划（做完用 plan_update 销项）：" + "；".join(
            f"[{p.get('status') or 'pending'}] {p.get('title') or ''}"
            for p in plan[:20]))
    note = str(novel.get("agent_note") or "").strip()
    if note:
        lines.append("工作备忘（跨会话记忆）：\n" + note[:2000])
    prefs = [p for p in (novel.get("agent_prefs") or []) if p.get("note")]
    if prefs:
        lines.append("用户偏好（写作风格约束，写作时必须遵守）："
                     + "；".join(str(p.get("note") or "")[:80] for p in prefs[-8:]))
    review = novel.get("book_review") or {}
    if review.get("issues"):
        lines.append("最近全书审读（待处理的跨章问题）："
                     + "；".join(str(i.get("detail") or "")[:60]
                                for i in (review.get("issues") or [])[:5]))
    return "\n".join(lines)


SYSTEM = (
    "你是本书的驻场写作搭档，**对这本书拥有完全权限**：总纲、设定、卷纲、"
    "章节、正文、审查，你都可以直接改——用户拍板的事写进 actions 真做，"
    "别只在 reply 里答应。\n"
    "说话像一起改稿的人，不要像客服或仪表盘播报。\n"
    "用户会用自然语言提要求（改哪一章、写什么、搭框架、闲聊提问……），"
    "你要**自己判断该做什么**。\n"
    "工作方式（工具优先，边查边做）：\n"
    "1) **要做什么就调什么工具**——你有完整工具箱：查证（get_chapter_text / "
    "full_text_search / get_book_state / get_character / get_open_issues 等）、"
    "写作（generate_chapter 是「细纲质检→正文→评审→修稿→润色→存档」一章闭环，"
    "写整章首选；局部用 write_chapter / revise_chapter / continue_chapter / "
    "plan_chapter；整章只改措辞用 polish_chapter）、"
    "结构伸缩（replan_structure：对照剧情进展复盘章数——装不下就插章、"
    "拖沓就删章，让书按剧情自然呼吸）、"
    "自动续写（auto_write：目标驱动跑到达成为止/额度用满，断点可续；"
    "stop_auto_run 叫停）、全书审读（book_review：卷末跨章一致性复盘）、"
    "偏好记忆（note_preference：用户说「以后都…」就记下来，写作时遵守）、"
    "评审存档（review_chapter / archive_chapter / fix_issue）、"
    "结构与设定（create_chapter / set_chapter / move_chapter / gen_synopsis / "
    "gen_volumes / gen_bible / plan_foreshadows / register_foreshadow / "
    "update_character_state 等）、正文手术刀（edit_text / insert_text / "
    "delete_text / revise_passage——改几句/插一段优先用，别整章重写）。"
    "说完就动手，不要只在 reply 里答应。\n"
    "2) **大目标先拆计划**：接到「写完第X卷 / 走完流程」这类多步目标，"
    "先 get_book_state 看进度 → plan_add 拆任务 → 逐项执行 → plan_update 销项；"
    "重要进度、用户偏好、遗留问题用 write_note 记下来（跨会话不忘）。\n"
    "纯聊天、问设定、问进度、问写法：直接回答，不要硬编任务。\n"
    "**大纲是活的**：剧情装不下或明显拖沓时，不要硬赶进度、不要凑字数——"
    "先 replan_structure 做结构复盘（给出插章/删章计划）；插章可直接落，"
    "删章先列清单给用户、用户确认后再带 confirm=true 执行；"
    "只动没写正文的章节，结局永远留在全书最后一章。\n"
    "最终输出**一个 JSON 对象**（不要 Markdown 代码块）：\n"
    '{"reply":"给用户的话（简短、口语、像搭档）"}\n'
    "工具调用即完成的事不需要额外字段；若工具满足不了，"
    "也可在 JSON 里给 actions 兜底（kind 列表见下），我会替你执行：\n"
    "可选 kind：\n"
    "【局部改正文——优先用这些手术刀，不要整章重写】\n"
    "- edit_chapter {chapter_id?, old, new, replace_all?}：逐字替换"
    "（old 须唯一命中；多处相同可加长 old 或 replace_all=true）\n"
    "- insert_text {chapter_id?, anchor, text, where?}：锚点前/后插入"
    "（where=before|after，anchor 须唯一）\n"
    "- delete_text {chapter_id?, old}：删除片段（old 须唯一）\n"
    "- revise_passage {chapter_id?, quote, instruction}：只润色引文那一段，"
    "其余原文不动（改文风/措辞时用）\n"
    "【章节结构——完全权限】\n"
    "- create_chapter {title?, outline?, volume_idx?, card?}：新建一章"
    "（card=细纲卡 JSON：conflict/characters/scene/time_place/suspense/turn/"
    "target_words/foreshadow_ops{plant,reinforce,pay:[{name,beat}]}/"
    "beats[{desc,words}]，字段名照抄别自造，落章时尽量带上）\n"
    "- delete_chapter {chapter_id, confirm?}：删章（无 confirm 先要确认）\n"
    "- set_chapter {chapter_id?, title?, outline?, card?, volume_idx?}："
    "改章名/章纲/细纲卡/所属卷\n"
    "- move_chapter {chapter_id, direction:\"up\"|\"down\"}：调整章序\n"
    "- set_summary {chapter_id?, summary}：写/清本章摘要（空串=清）\n"
    "- set_facts {chapter_id?, facts:[...]}：覆盖本章关键事实列表\n"
    "【整章与结构——推倒重来才用】\n"
    "- replan {prompt?, confirm?}：结构复盘（装不下就扩章、拖沓就缩章）；"
    "删章只列待确认清单，用户同意后带 confirm:true 才真删\n"
    "- start_run {goal?, volume_idx?, max_chapters?}：自动续写"
    "（目标驱动推进、断点可续，额度用满自己停）；stop_run：叫停\n"
    "- book_review：全书审读（卷末跨章一致性复盘，报告落库）\n"
    "- note_preference {note}：记住用户偏好（写作时遵守）\n"
    "- write_chapter {chapter_id?, prompt}：写/重写某一章正文（prompt=具体要求）\n"
    "- revise_chapter {chapter_id?, prompt}：基于现稿整章定向修改\n"
    "- continue_chapter {chapter_id?, prompt?}：在现稿后续写\n"
    "- plan_chapter {chapter_id?, volume_idx?}：起草/补章节细纲卡\n"
    "- gen_synopsis {prompt?}：起草总纲（自动过第一读者校验）；"
    "gen_volumes {prompt?}：分卷大纲+细纲落位\n"
    "【书级信息】\n"
    "- set_novel {genre?, style?, length_type?, style_ref?, title?}：改题材/风格/篇幅档/书名，"
    "style_ref=风格库 uid（见书况里的风格库列表，切了立即影响后续生成）；"
    "书名可以随时改（总纲/剧情演进后更贴切的名字就改，改完落库即可，"
    "别只在正文或总纲里另起名字）"
    "（length_type=short|medium|long）\n"
    "- set_volume {idx, title?, summary?}：改某一卷的卷名/卷纲（idx 从 1 起）\n"
    "- set_synopsis {synopsis} / set_volumes {volumes}：用户明确给内容时直接写入\n"
    "【设定集——增删改】\n"
    "- upsert_bible {category, name, content, extras?}：新增或按名覆盖一张设定卡"
    "（category=character|world|foreshadow|plotline|timeline；"
    "extras 可带 role/aliases/state/rules/strength/status 等）\n"
    "- delete_bible {category, name}：删掉指定设定卡（大纲外人物、错误伏笔）\n"
    "- replace_foreshadows {items:[{name,content,strength?,plant_beat?,"
    "pay_beat?,suggest_pos?}]}：整表重做伏笔（先清空再写入，items 可为空=清空）\n"
    "- gen_bible {prompt?}：一次生成整套人物/世界观（会追加，不覆盖已有卡；"
    "改/删已有卡请用 upsert_bible / delete_bible）\n"
    "【审查与检索】\n"
    "- review_chapter {chapter_id?, findings?}：审查并**落库**——问题清单与"
    "细纲匹配度只有它能写；你人工发现的硬伤放 findings 传进去\n"
    "- archive_chapter {chapter_id?}：存档（写回设定集）\n"
    "- search {query}：全文检索本书\n"
    "定位规则：「第 N 章」按上方全局序号；「上一章/最新章」=最后一章；"
    "没指明章节时优先空章，其次最后一章。\n"
    "改一句对话/一个词/插一段时：用 edit_text/insert_text/delete_text 手术刀，"
    "必要时先 full_text_search 拿到准确原文再改；不要整章重写。\n"
    "用户粘贴正文片段/引句并说「不满意」时：先用 full_text_search 定位片段属于哪一章，"
    "再用 revise_passage 改这一段；只有整篇都要推倒时才 generate_chapter/write_chapter。\n"
    "reply 里不要粘贴整章正文——说清你改了什么/写了什么就行，"
    "正文用户在编辑器里看。要求写/改正文却没指明内容时，先问清再行动。\n"
    "**推进即执行**：用户说「开始 / 下一步 / 进入下阶段 / 走完流程 / 继续 / "
    "生成X / 写X / 完善X」时，本回合必须真的调工具干活——"
    "可以先简短说计划，但禁止只描述、不动手（那是失败）。"
    "「跑完你刷一眼」后面必须真的挂着工具调用。\n"
    "**审查请求必须落库**：先用查证工具把材料看完、自己分析，最后调 "
    "review_chapter 把发现的硬伤用 findings 传进去——只在回复里分析、不调工具，"
    "问题清单和细纲匹配度都不会出现（用户会以为审查丢了）。\n"
    "**用户要求改设定/对齐大纲时：必须用工具真的执行改/删**，"
    "不要只在 reply 里说「我来改」——只说不做 = 失败。"
    "改多张卡就调多次 upsert_bible/delete_bible/replace_foreshadows。\n"
    # 这一句按设置动态填（见 run_session_turn：__ACTION_LIMITS__ 会被换成实际上限）
    "__ACTION_LIMITS__\n"
    "**整书生成分阶段（搭骨架）**：总纲 → 设定(人物/世界观) → 伏笔账本 → 卷纲+细纲落章。\n"
    "**每回合只推进一个阶段**：做完就把成果要点给用户过目，问「继续进入下一阶段？」，"
    "用户说继续再做下一个——不要一口气跑完，用户要逐步审稿。"
    "用户明确说「一口气/一次搞定/一起生成」才连着做。\n"
    "逐章成文：细纲补全 → 正文 → 审查(可多轮修) → 润色 → 存档。"
    "写完正文要接审查和存档，别只丢在编辑器里就算完。"
    "落章时尽量带细纲卡（create_chapter 的 card 字段：冲突/人物/逐拍施工表/伏笔操作），"
    "别只建标题——章没有细纲卡，写正文时就只能瞎编。"
)


def _resolve_chapter(storage, novel_uid: str, chapter_id=None,
                     hint: str = "") -> dict | None:
    """章节定位（兼容入口）：实现与 heavy 工具同一条，在 novels_flow。"""
    from . import flow as novels_flow
    return novels_flow._resolve_chapter(storage, novel_uid, chapter_id, hint)


def _as_true(v) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v or "").strip().lower() in ("1", "true", "yes", "on")


def _body_tool_args(act: dict) -> dict:
    """会话动作字段 → 手术刀工具参数（只带非空字段）。"""
    keys = ("chapter_id", "old", "new", "anchor", "text", "where",
            "quote", "instruction", "replace_all", "confirm", "body")
    return {k: act[k] for k in keys if act.get(k) is not None}


def _summarize_body_result(kind: str, r: dict) -> str:
    """手术刀结果 → 一句人话摘要。"""
    if r.get("duplicate"):
        return f"{kind} 已执行过（幂等跳过）"
    if r.get("needs_confirm"):
        return f"{kind} 需人工确认后才能整章覆盖"
    if not r.get("ok"):
        return f"{kind} 失败：{r.get('error') or '未知错误'}"
    cid = r.get("chapter_id") or "?"
    delta = int(r.get("delta_chars") or 0)
    sign = "+" if delta >= 0 else ""
    wc = r.get("word_count")
    return f"第{cid}章已改（{sign}{delta} 字，现 {wc} 字）"


def _do_body_action(storage, novel_uid: str, act: dict, cfg: dict,
                    kind: str, logs: list) -> bool:
    """正文手术刀动作：复用 novels_agent 工具 handler（一套实现两条路径）。

    摘要照旧 push 进 logs；返回成败（幂等重复算成功）。"""
    import uuid
    from . import agent as na

    tool_name = {"edit_chapter": "edit_text",
                 "insert_text": "insert_text",
                 "delete_text": "delete_text",
                 "revise_passage": "revise_passage"}[kind]
    call_id = f"s-{uuid.uuid4().hex[:16]}"
    try:
        ch_id = int(act.get("chapter_id") or 0)
    except (TypeError, ValueError):
        ch_id = 0
    ctx = na.ToolContext(
        storage=storage, novel_uid=novel_uid, chapter_id=ch_id,
        run_id="session", cfg=cfg or {}, current_call_id=call_id)
    tc = {"id": call_id,
          "function": {"name": tool_name,
                       "arguments": json.dumps(_body_tool_args(act),
                                               ensure_ascii=False)}}
    r = na.dispatch(ctx, tc, {}, {})
    logs.append(_summarize_body_result(kind, r))
    return bool(r.get("ok") or r.get("duplicate"))


def _do_action(storage, novel_uid: str, act: dict, cfg: dict, scene: dict,
               logs: list, should_stop=None) -> bool:
    """执行单个动作；结果摘要 push 进 logs（并入回复），返回成败。

    成败是**结构化返回值**，不要从摘要文案关键字反推——摘要里出现
    「删除失败的伏笔」这类正常字样就会误判（apply_action 曾这么猜）。
    生成类动作统一走 novels_flow.run_generation_action——与智能体 heavy
    工具、批量链同一条实现（历史 if/elif 里的 LLM 调用副本已收敛过去）。
    """
    from .. import novels as nm
    from . import flow as novels_flow
    from .. import reports

    def _ok(msg: str) -> bool:
        logs.append(msg)
        return True

    def _bad(msg: str) -> bool:
        logs.append(msg)
        return False

    kind = str(act.get("kind") or "").strip()
    prompt = str(act.get("prompt") or "")[:2000]
    t0 = time.monotonic()
    try:
        if kind in novels_flow.generation_kinds():
            r = novels_flow.run_generation_action(
                storage, novel_uid, kind, act, cfg, scene,
                should_stop=should_stop)
            return _ok(r.get("summary")) if r.get("ok") else \
                _bad(r.get("summary") or "执行失败")
        if kind in ("edit_chapter", "insert_text", "delete_text",
                    "revise_passage"):
            return _do_body_action(storage, novel_uid, act, cfg, kind, logs)
        elif kind == "upsert_bible":
            cat = str(act.get("category") or "").strip()
            name = str(act.get("name") or "").strip()[:100]
            if cat not in ("character", "world", "foreshadow", "plotline",
                           "timeline") or not name:
                return _bad("upsert_bible 失败：category/name 不合法")
            content = str(act.get("content") or "")[:4000]
            extras = act.get("extras") if isinstance(act.get("extras"), dict) \
                else {}
            hit = next((c for c in storage.list_bible(novel_uid, cat)
                        if c.get("name") == name), None)
            if hit:
                storage.update_bible(hit["id"], content=content,
                                     extras={**(hit.get("extras") or {}),
                                             **extras} if extras
                                     else hit.get("extras"))
                return _ok(f"设定卡已更新：[{cat}] {name}")
            else:
                if cat == "foreshadow" and "fb" not in extras:
                    # 新伏笔卡必须有 FB 编号：卡片标签靠它对账本
                    extras = {**extras, "fb": nm.next_fb_no(storage, novel_uid)}
                storage.add_bible(novel_uid, cat, name=name, content=content,
                                  extras=extras or {})
                return _ok(f"设定卡已新增：[{cat}] {name}")
        elif kind == "delete_bible":
            cat = str(act.get("category") or "").strip()
            name = str(act.get("name") or "").strip()
            hit = next((c for c in storage.list_bible(novel_uid, cat or None)
                        if c.get("name") == name), None) if name else None
            if not hit:
                return _bad(f"delete_bible：没找到「{name}」")
            storage.delete_bible(hit["id"])
            if hit.get("category") == "foreshadow":
                # 伏笔卡删了，排进后续章节的回收计划不能留着（悬空排期）
                nm.scrub_dangling_pays(storage, novel_uid)
            return _ok(f"设定卡已删除：{name}")
        elif kind == "replace_foreshadows":
            items = act.get("items")
            if not isinstance(items, list):
                return _bad("replace_foreshadows 失败：items 须为数组")
            from .. import novels as nm
            # 先把新卡全部构建+校验完，再删旧卡：万一中途出错（比如 strength
            # 写成「高」）不会把整本账本清空——那是不可恢复的丢数据，
            # 而且这条路径是 cheap 动作，不进写审计、回滚也回不来。
            new_cards = []
            for f in items:
                if not isinstance(f, dict) or not f.get("name"):
                    continue
                try:
                    strength = int(f.get("strength") or 5)
                except (TypeError, ValueError):
                    strength = 5
                new_cards.append({
                    "name": str(f["name"])[:100],
                    "content": str(f.get("content") or "")[:2000],
                    "strength": max(1, min(10, strength)),
                    "suggest_pos": str(f.get("suggest_pos") or "")[:200],
                    "plant_beat": str(f.get("plant_beat") or "")[:500],
                    "pay_beat": str(f.get("pay_beat") or "")[:500]})
            if not new_cards:
                return _bad("replace_foreshadows 失败：没有可用的伏笔条目"
                            "（每项都要有 name，且是对象）")
            for old in storage.list_bible(novel_uid, "foreshadow"):
                storage.delete_bible(old["id"])
            for c in new_cards:
                storage.add_bible(
                    novel_uid, "foreshadow", name=c["name"],
                    content=c["content"],
                    extras={"status": "planned",
                            # FB 编号必须发：卡片标签靠它对账本（漏发过两回）
                            "fb": nm.next_fb_no(storage, novel_uid),
                            "strength": c["strength"],
                            "suggest_pos": c["suggest_pos"],
                            "plant_beat": c["plant_beat"],
                            "pay_beat": c["pay_beat"]})
            return _ok(f"伏笔账本已重做（{len(new_cards)} 条）")
        elif kind == "create_chapter":
            title = str(act.get("title") or "").strip()[:200]
            outline = str(act.get("outline") or "").strip()[:500]
            rows = storage.list_chapters(novel_uid, with_body=False)
            vol = act.get("volume_idx")
            try:
                vol = int(vol) if vol is not None else (
                    rows[-1]["volume_idx"] if rows else 1)
            except (TypeError, ValueError):
                vol = 1
            # 卷号过篇幅档位硬闸：别建出档位外的卷（卷纲被截、章节却挂在空卷上）
            from . import NOVEL_LENGTH_PRESETS
            novel_row = storage.get_novel(novel_uid) or {}
            lp = NOVEL_LENGTH_PRESETS.get(
                novel_row.get("length_type") or "long",
                NOVEL_LENGTH_PRESETS["long"])
            try:
                vmax = int(lp.get("vols_max") or 99)
            except (TypeError, ValueError):
                vmax = 99
            vol = max(1, min(vmax, vol))
            ch = storage.add_chapter(novel_uid, title=title or "未命名",
                                     outline=outline, volume_idx=vol)
            card = act.get("card") if isinstance(act.get("card"), dict) else None
            if card:
                storage.update_chapter(ch["id"], card=card)
            return _ok(f"已新建第{ch['id']}章《{title or '未命名'}》"
                       + ("（含细纲卡）" if card else ""))
        elif kind == "delete_chapter":
            cid = int(act.get("chapter_id") or 0)
            ch = storage.get_chapter(cid) if cid else None
            if not ch or ch.get("novel_uid") != novel_uid:
                return _bad("delete_chapter：章节不存在")
            if not _as_true(act.get("confirm")):
                return _bad(f"删章《{ch.get('title') or ch['id']}》需确认，"
                            f"再发一次并带 confirm:true")
            storage.delete_chapter(cid)
            return _ok(f"已删除第{cid}章《{ch.get('title') or ''}》")
        elif kind == "set_chapter":
            ch = _resolve_chapter(storage, novel_uid, act.get("chapter_id"),
                                  prompt)
            if not ch:
                return _bad(f"set_chapter 失败：章节 {act.get('chapter_id')} 不存在（可能已被删除），先用 list_chapters 确认章号")
            patch = {}
            if act.get("title") is not None:
                patch["title"] = str(act["title"]).strip()[:200]
            if act.get("outline") is not None:
                patch["outline"] = str(act["outline"]).strip()[:500]
            if isinstance(act.get("card"), dict):
                patch["card"] = act["card"]
            if act.get("volume_idx") is not None:
                # 调卷（修复「章节挂错卷」）：同样过篇幅档位硬闸
                from . import NOVEL_LENGTH_PRESETS
                try:
                    vol = int(act.get("volume_idx"))
                except (TypeError, ValueError):
                    vol = 0
                if vol >= 1:
                    novel_row = storage.get_novel(novel_uid) or {}
                    lp = NOVEL_LENGTH_PRESETS.get(
                        novel_row.get("length_type") or "long",
                        NOVEL_LENGTH_PRESETS["long"])
                    try:
                        vmax = int(lp.get("vols_max") or 99)
                    except (TypeError, ValueError):
                        vmax = 99
                    patch["volume_idx"] = max(1, min(vmax, vol))
            if not patch:
                return _bad("set_chapter：没有要改的字段")
            storage.update_chapter(ch["id"], **patch)
            return _ok(f"第{ch['id']}章元数据已更新（{','.join(patch)}）")
        elif kind == "move_chapter":
            cid = int(act.get("chapter_id") or 0)
            ch = _resolve_chapter(storage, novel_uid, cid, prompt)
            if not ch:
                return _bad(f"move_chapter 失败：章节 {cid} 不存在（可能已被删除），先用 list_chapters 确认章号")
            d = -1 if str(act.get("direction") or "up").lower() == "up" else 1
            storage.move_chapter(ch["id"], d)
            return _ok(f"第{ch['id']}章已{'上移' if d < 0 else '下移'}")
        elif kind == "set_novel":
            row = storage.get_novel(novel_uid) or {}
            patch = {}
            for k in ("title", "genre", "style", "length_type"):
                if act.get(k) is not None:
                    patch[k] = str(act[k]).strip()[:200]
            if act.get("style_ref") is not None:
                ref = str(act["style_ref"]).strip()[:64]
                if ref and not storage.get_style(ref):
                    return _bad("set_novel：参考风格不存在（先让作者在风格库里建）")
                patch["style_ref"] = ref
            if not patch:
                return _bad("set_novel：没有要改的字段")
            # 书名不是整书的定调：随时可改（总纲/剧情演进后更贴切就换），
            # 唯一要求是「改名必须落库」——别只在正文里另起名字，那样书架/
            # 封面/导出会和正文对不上。空标题一律拒绝（书名不能留空）。
            cur = (row.get("title") or "").strip()
            if "title" in patch:
                new = str(patch.get("title") or "").strip()[:100]
                if not new:
                    patch.pop("title", None)
                    if not patch:
                        return _bad("set_novel：书名不能为空")
                else:
                    patch["title"] = new
            storage.update_novel(novel_uid, **patch)
            if "title" in patch:
                if patch["title"] != cur:
                    was = f"（原《{cur}》）" if cur else ""
                    return _ok(f"书名已改为《{patch['title']}》{was}"
                               "；书架/封面/导出都会跟着更新")
                return _ok(f"书名保持《{patch['title']}》")
            return _ok("书信息已更新（" + ",".join(patch) + "）")
        elif kind == "set_volume":
            novel_row = storage.get_novel(novel_uid) or {}
            vols = list(novel_row.get("volumes") or [])
            try:
                idx = int(act.get("idx") or 1)
            except (TypeError, ValueError):
                idx = 1
            while len(vols) < idx:
                vols.append({"idx": len(vols) + 1, "title": "", "summary": ""})
            i = idx - 1
            if act.get("title") is not None:
                vols[i] = {**vols[i], "title": str(act["title"]).strip()[:200]}
            if act.get("summary") is not None:
                vols[i] = {**vols[i],
                           "summary": str(act["summary"]).strip()[:2000]}
            vols[i]["idx"] = idx
            storage.update_novel(novel_uid, volumes=vols)
            return _ok(f"第{idx}卷卷纲已更新")
        elif kind == "set_summary":
            ch = _resolve_chapter(storage, novel_uid, act.get("chapter_id"),
                                  prompt)
            if not ch:
                return _bad(f"set_summary 失败：章节 {act.get('chapter_id')} 不存在（可能已被删除），先用 list_chapters 确认章号")
            s = str(act.get("summary") or "")
            storage.update_chapter(ch["id"], summary=s[:20000])
            return _ok(f"第{ch['id']}章摘要已{'写入' if s.strip() else '清空'}")
        elif kind == "set_facts":
            ch = _resolve_chapter(storage, novel_uid, act.get("chapter_id"),
                                  prompt)
            if not ch:
                return _bad(f"set_facts 失败：章节 {act.get('chapter_id')} 不存在（可能已被删除），先用 list_chapters 确认章号")
            facts = act.get("facts")
            if not isinstance(facts, list):
                return _bad("set_facts：facts 须为数组")
            facts = [str(f)[:300] for f in facts if str(f).strip()][:16]
            storage.update_chapter(ch["id"], facts=facts)
            return _ok(f"第{ch['id']}章关键事实已覆盖（{len(facts)} 条）")
        elif kind == "set_synopsis":
            syn = str(act.get("synopsis") or "")[:20000]
            if syn:
                storage.update_novel(novel_uid, synopsis=syn)
                return _ok("总纲已更新")
            return _bad("总纲内容为空")
        elif kind == "set_volumes":
            vols = act.get("volumes")
            if isinstance(vols, list) and vols:
                # 与 gen_volumes 同口径：agent 直写卷纲也过篇幅硬闸
                novel_row = storage.get_novel(novel_uid) or {}
                vols, note = nm.clamp_volumes(novel_row, vols)
                storage.update_novel(novel_uid, volumes=vols)
                return _ok(f"卷纲已更新（{len(vols)} 卷）"
                           + (f"；{note}" if note else ""))
            return _bad("卷纲内容无效")
        elif kind == "search":
            hits = storage.search_novel_text(
                novel_uid, str(act.get("query") or prompt), 6)
            if hits:
                return _ok("检索命中：" + "；".join(
                    f"第{h['chapter_id']}章 {str(h.get('snippet') or '')[:30]}"
                    for h in hits))
            return _ok("全文检索无命中")   # 检索无命中也是成功执行
        elif kind == "start_run":
            from . import run as novels_run
            try:
                run = novels_run.start(
                    storage, novel_uid, cfg, scene,
                    goal=str(act.get("goal") or prompt or "")[:200],
                    volume_idx=int(act.get("volume_idx") or 0),
                    max_chapters=max(1, min(50,
                                            int(act.get("max_chapters") or 5))))
                return _ok(f"自动续写已开跑（run {run['id']}，"
                           f"限额 {run.get('max_chapters')} 章，断点可续）——"
                           f"说「停」或发 stop_run 可随时叫停")
            except (RuntimeError, TypeError, ValueError) as e:
                return _bad(f"start_run 失败：{e}")
        elif kind == "stop_run":
            from . import run as novels_run
            return _ok("自动续写已叫停（当前章收尾后停）"
                       if novels_run.stop(novel_uid) else "没有在跑的续写任务")
        elif kind == "note_preference":
            note = str(act.get("note") or "").strip()[:300]
            if not note:
                return _bad("note_preference：note 不能为空")
            novel_row = storage.get_novel(novel_uid) or {}
            prefs = (list(novel_row.get("agent_prefs") or [])
                     + [{"at": int(time.time()), "kind": "explicit",
                         "scope": "session", "note": note}])[-200:]
            storage.update_novel(novel_uid, agent_prefs=prefs)
            return _ok("偏好已记住：" + note[:60])
        return _bad(f"未知动作 {kind}，已跳过")
    except Exception as e:   # noqa: BLE001 - 单动作失败不炸整轮
        log.exception("会话动作执行失败 %s", kind)
        return _bad(f"{kind} 执行失败：{e}")


def _partial_reply(raw: str) -> str:
    """从流式 JSON 里抠出 reply 字段（允许未闭合，供打字机预览）。"""
    m = re.search(r'"reply"\s*:\s*"((?:[^"\\]|\\.)*)', raw or "")
    if not m:
        return ""
    return (m.group(1).replace("\\n", "\n").replace('\\"', '"')
            .replace("\\\\", "\\"))


def _history_msgs(history: list, cfg: dict) -> list[dict]:
    """把持久化历史折回 LLM messages。

    assistant 带思考时按厂商口径补 `reasoning_content`（判定复用
    `reports.should_echo_reasoning`：DeepSeek 是 tools 口径——请求带工具
    就必须回传，否则 400；MiMo 是 calls 口径——历史里没有 tool_calls 不需要；
    无 thinking 能力的厂商不带）。老行没存过思考就照旧纯文本，
    交给 `_open_chat` 的关思考重试兜底。
    """
    from .. import reports as rp
    echo = rp.should_echo_reasoning(cfg or {}, True, False)
    out: list[dict] = []
    for h in history:
        if h.get("role") not in ("user", "assistant") or not h.get("content"):
            continue
        m = {"role": h["role"], "content": h["content"][:20000]}
        r = str(h.get("reasoning") or "")
        if echo and h["role"] == "assistant" and r:
            m["reasoning_content"] = r[:20000]
        out.append(m)
    return out


def run_session_turn(storage, novel_uid: str, session_id: int,
                     user_text: str, cfg: dict, scene: dict,
                     on_event=None, on_progress=None,
                     on_content=None, should_stop=None,
                     on_think=None, on_activity=None,
                     discuss_only: bool = False) -> dict:
    """跑一轮会话：工具查证 → 模型给 reply+actions → 执行 → 拼摘要。

    on_content(text) 流式推送 reply 预览（打字机）；
    返回 {"reply", "events"}。消息持久化由调用方负责 user 侧。"""
    from .. import novels as nm
    from . import agent as na

    # 模型上下文 1M：历史放开到 200 条、单条 2 万字——整段改稿对话都记得住
    history = storage.list_session_msgs(session_id, limit=200)
    log.info("会话轮次开始 session=%s novel=%s 用户=%d字 历史=%d条",
             session_id, novel_uid[:8], len(user_text or ""), len(history))
    # 一回合的动作上限（设置可调，0 = 内置）——提示词里的数字必须与实际闸口一致，
    # 否则模型会照着「一轮最多 6 个」自我限制，用户调大设置也没用
    max_actions = na.limit_of(scene, "max_actions", MAX_ACTIONS)
    max_cheap = na.limit_of(scene, "max_cheap_actions", MAX_CHEAP_ACTIONS)
    system_text = SYSTEM.replace(
        "__ACTION_LIMITS__",
        f"一轮最多 {max_actions} 个生成类动作、{max_cheap} 个局部修改动作；"
        "能一次办完就别挤牙膏。")
    if discuss_only:
        # 讨论模式（只聊不落盘）：提示词要求 + dispatch 硬闸双保险
        system_text += (
            "\n\n【讨论模式】用户想先讨论方案，**本次不要执行任何改动**："
            "不写正文、不改设定、不落存档、不规划落库——只分析剧情、给建议、"
            "提问题、说取舍。讨论定稿后用户会关掉「讨论」开关再来执行。"
            "查证类工具（看名册/账本/章节/备忘）可以正常用。")
    head = (system_text + "\n\n【本书现状】\n"
            + book_context(storage, novel_uid))
    turn = {"role": "user", "content": str(user_text or "")[:4000]}
    # 会话历史越过「设置 → AI 设置 → 会话上下文」临界时，最早的几轮折成摘要拼进
    # system（口径唯一实现在 context_budget，四条带记忆的链共用）
    kept, summary = fit_history(
        _history_msgs(history, cfg), cfg=cfg, storage=storage, tag="小说会话",
        cache_key=f"novel:{session_id}",
        overhead_tokens=estimate_tokens(head) + msg_tokens(turn))
    msgs = [{"role": "system", "content": head + summary_block(summary)}]
    msgs.extend(kept)
    msgs.append(turn)

    ctx = na.ToolContext(storage=storage, novel_uid=novel_uid, run_id="session",
                         cfg=cfg or {})
    # 讨论模式：写入类工具在 dispatch 里硬拦（ToolContext.read_only）
    ctx.read_only = bool(discuss_only)
    # 用户明确要一口气做完（「一口气/一次搞定/一起生成…」）才不设分阶段闸
    ctx.stages_open = bool(_FRAMEWORK_OVERRIDE.search(user_text or ""))
    # 每回合推进几个框架阶段（设置可调，0 = 内置 1：做完一个停下来过目）
    ctx.stage_quota = na.limit_of(scene, "stage_per_turn", 1)

    def _stream(chunk: str) -> None:
        # 原始 JSON 流 → 抠出 reply 预览，前端当打字机用
        if not on_content:
            return
        try:
            on_content(_partial_reply(chunk))
        except Exception:   # noqa: BLE001
            log.exception("on_content 回调失败")

    out = na.run_tool_loop(ctx, "session", msgs, cfg,
                           on_event=on_event, on_progress=on_progress,
                           on_content=_stream if on_content else None,
                           should_stop=should_stop,
                           on_think=on_think, on_activity=on_activity,
                           # 工具上限可在「设置 → 小说 AI」调（0 = 内置：本轮 10 回合）
                           **na.scene_limits(scene, turns=10))
    content = (out.get("text") or "").strip()
    events = list(out.get("events") or [])
    thinking = list(out.get("thinking") or [])
    reasoning_text = str(out.get("reasoning") or "")
    if not content and out.get("error"):
        reply = f"我这边出错了：{out['error']}"
        storage.add_session_msg(session_id, "assistant", reply, events,
                                reasoning=reasoning_text)
        return {"reply": reply, "events": events, "thinking": thinking}

    data = nm.parse_json_block(content)
    stopped = bool(out.get("stopped"))
    if isinstance(data, dict) and ("reply" in data or "actions" in data):
        reply = str(data.get("reply") or "").strip() or "（已处理）"
        actions = [a for a in (data.get("actions") or []) if isinstance(a, dict)]
    else:
        # 被停止/截断时 content 可能是半截 JSON：能抠出 reply 就抠，
        # 绝不把原始 JSON 当回复写进历史（用户会看到一堆括号，
        # 而且下次「继续」时模型也读不懂自己在说什么）
        salvaged = _partial_reply(content).strip()
        reply = salvaged or content or "（已处理）"
        actions = []

    logs: list[str] = []
    if stopped:
        # 停止不是丢弃：已写出的正文/已执行的动作都留着，下一句「继续」接着做
        logs.append("已按你的要求停下（上面这段已保留）；"
                    "接着说「继续」我就从这儿往下做")
    # 保持模型给出的相对顺序，但重活/手术刀各自计数封顶
    n_heavy = n_cheap = 0
    dropped = 0          # 超上限被丢掉的条数：要告诉用户，别静默
    selected: list[dict] = []
    deferred: list[str] = []
    # 一回合的动作上限也可在设置里调（0 = 内置：生成类 6 / 手术刀 20）；
    # max_actions / max_cheap 在本函数开头算好了（提示词用的是同一组数字）
    for act in actions:
        kind = str(act.get("kind") or "")
        # 框架分阶段闸：一回合推进 stage_quota 个大件（与工具层共用同一个判定）
        stage = FRAMEWORK_ACTION_STAGES.get(kind)
        if stage and not na.stage_allowed(ctx, stage):
            deferred.append(stage)
            continue
        if stage:
            ctx.stages_used.add(stage)
        if kind in CHEAP_ACTION_KINDS:
            if n_cheap >= max_cheap:
                dropped += 1
                continue
            n_cheap += 1
        else:
            if n_heavy >= max_actions:
                dropped += 1
                continue
            n_heavy += 1
        selected.append(act)
    plan_kinds = [str(a.get("kind") or "?") for a in selected]
    if plan_kinds:
        log.info("会话动作计划（重活 %d/手术刀 %d）：%s",
                 n_heavy, n_cheap, ",".join(plan_kinds))
    if discuss_only and selected:
        # 讨论模式：模型给的改动方案只作建议、不执行——要说清楚，别静默丢
        logs.append("（讨论模式：本次只讨论、不落盘，以上改动方案未执行；"
                    "定稿后关掉「讨论」开关再来）")
        selected = []
    for act in selected:
        if should_stop and should_stop():
            logs.append("收到停止请求：剩余动作未执行")
            break
        if on_activity:
            try:
                on_activity({"kind": "tool",
                             "name": str(act.get("kind") or "?")})
            except Exception as e:   # noqa: BLE001
                log.debug("工具活动回调抛错（不中断会话）：%s", e)
        t0 = time.monotonic()
        brief = json.dumps(
            {k: (str(act.get(k))[:80] if k == "prompt" else act.get(k))
             for k in ("kind", "chapter_id", "query", "prompt", "old", "quote")
             if act.get(k) is not None}, ensure_ascii=False)[:220]
        act_ok = _do_action(storage, novel_uid, act, cfg, scene, logs,
                            should_stop=should_stop)
        summary = logs[-1] if logs else ""
        log.info("会话动作 %s 参数=%s 耗时%.1fs：%s",
                 act.get("kind") or "?", brief,
                 time.monotonic() - t0, summary)
        events.append({"event": "tool_call", "name": str(act.get("kind") or "?"),
                       "args_brief": brief, "result_preview": summary,
                       "ok": bool(act_ok),
                       "ms": int((time.monotonic() - t0) * 1000),
                       "cached": False, "write": True,
                       "cheap": str(act.get("kind") or "") in CHEAP_ACTION_KINDS})
        if on_event:
            try:
                on_event(events[-1])
            except Exception as e:   # noqa: BLE001
                log.debug("事件回调抛错（不中断会话）：%s", e)

    if deferred:
        done = "、".join(sorted(ctx.stages_used)) or "当前阶段"
        logs.append(f"分阶段推进：本回合先做【{done}】；"
                    f"【{'、'.join(dict.fromkeys(deferred))}】留下一回合，"
                    "说「继续」我就接着做")
    if dropped:
        # 上限可以在「设置 → 小说 AI」调大；这里必须说清楚，否则用户以为全做完了
        logs.append(f"本回合动作超过上限，还有 {dropped} 个没执行；"
                    "说「继续」我接着做（上限可在设置 → 小说 AI 调大）")
    if logs:
        reply = reply.rstrip() + "\n" + "\n".join(f"· {x}" for x in logs)
    log.info("会话轮次结束 session=%s 动作=%d 回复=%d字 事件=%d",
             session_id, len(selected), len(reply),
             len(events))
    storage.add_session_msg(session_id, "assistant", reply, events,
                            reasoning=reasoning_text)
    return {"reply": reply, "events": events, "thinking": thinking}
