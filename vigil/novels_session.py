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
})


def book_context(storage, novel_uid: str) -> str:
    """紧凑书况：模型自己定位用（章节全表 + 总纲/卷纲概要 + 阶段）。"""
    novel = storage.get_novel(novel_uid) or {}
    rows = storage.list_chapters(novel_uid)
    lines = [f"书名：{novel.get('title') or '（未命名）'}",
             f"题材：{novel.get('genre') or '（未定）'}  风格：{novel.get('style') or '通用'}",
             f"篇幅档位：{novel.get('length_type') or 'long'}"]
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
    return "\n".join(lines)


SYSTEM = (
    "你是本书的驻场写作搭档，**对这本书拥有完全权限**：总纲、设定、卷纲、"
    "章节、正文、审查，你都可以直接改——用户拍板的事写进 actions 真做，"
    "别只在 reply 里答应。\n"
    "说话像一起改稿的人，不要像客服或仪表盘播报。\n"
    "用户会用自然语言提要求（改哪一章、写什么、搭框架、闲聊提问……），"
    "你要**自己判断该做什么**。\n"
    "工作方式（严格区分两层，别混）：\n"
    "1) **工具 tool_call 只用来查证**：get_chapter_text / full_text_search / "
    "get_character 等只读工具。查完就停。\n"
    "2) **真正要做的事写进最终 JSON 的 actions**——不要把 write_chapter、"
    "gen_bible、gen_synopsis、edit_chapter 等动作名当工具调用（会报「未知工具」）。"
    "没有 tool_call 能执行写操作。\n"
    "纯聊天、问设定、问进度、问写法：直接回答，actions 留空——"
    "无关小说的问题也要认真答，不要硬编任务。\n"
    "最终输出**一个 JSON 对象**（不要 Markdown 代码块）：\n"
    '{"reply":"给用户的话（简短、口语、像搭档）",'
    '"actions":[{"kind":"..."}]}\n'
    "actions 可为空（纯聊天/答疑）。"
    "但只要用户在推进流程/要求干活，actions 就不能为空——只说不做 = 失败。\n"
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
    "- create_chapter {title?, outline?, volume_idx?}：新建一章\n"
    "- delete_chapter {chapter_id, confirm?}：删章（无 confirm 先要确认）\n"
    "- set_chapter {chapter_id?, title?, outline?, card?}：改章名/章纲/细纲卡\n"
    "- move_chapter {chapter_id, direction:\"up\"|\"down\"}：调整章序\n"
    "- set_summary {chapter_id?, summary}：写/清本章摘要（空串=清）\n"
    "- set_facts {chapter_id?, facts:[...]}：覆盖本章关键事实列表\n"
    "【整章与结构——推倒重来才用】\n"
    "- write_chapter {chapter_id?, prompt}：写/重写某一章正文（prompt=具体要求）\n"
    "- revise_chapter {chapter_id?, prompt}：基于现稿整章定向修改\n"
    "- continue_chapter {chapter_id?, prompt?}：在现稿后续写\n"
    "- plan_chapter {chapter_id?, volume_idx?}：起草/补章节细纲卡\n"
    "- gen_synopsis {prompt?}：起草总纲；gen_volumes {prompt?}：分卷大纲\n"
    "【书级信息】\n"
    "- set_novel {title?, genre?, style?, length_type?}：改书名/题材/风格/篇幅档"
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
    "- review_chapter {chapter_id?}：评审出问题清单\n"
    "- archive_chapter {chapter_id?}：存档（写回设定集）\n"
    "- search {query}：全文检索本书\n"
    "定位规则：「第 N 章」按上方全局序号；「上一章/最新章」=最后一章；"
    "没指明章节时优先空章，其次最后一章。\n"
    "改一句对话/一个词/插一段时：用 edit_chapter/insert_text/delete_text，"
    "必要时先 search 拿到准确原文再改；不要 write_chapter 整章重写。\n"
    "用户粘贴正文片段/引句并说「不满意」时：先用 search 定位片段属于哪一章，"
    "再用 revise_passage 改这一段；只有整篇都要推倒时才 write_chapter。\n"
    "reply 里不要粘贴整章正文——说清你改了什么/写了什么就行，"
    "正文用户在编辑器里看。要求写/改正文却没指明内容时，先问清再行动。\n"
    "**推进即执行**：用户说「开始 / 下一步 / 进入下阶段 / 走完流程 / 继续 / "
    "生成X / 写X / 完善X」时，**本回合的 actions 里必须有对应动作**——"
    "可以先简短说计划，但禁止只描述、actions 却为空（那是失败）。"
    "「跑完你刷一眼」后面必须真的挂着动作。\n"
    "**用户要求改设定/对齐大纲时：必须把改/删写进 actions 真的执行**，"
    "不要只在 reply 里说「我来改」——只说不做 = 失败。"
    "改多张卡就拆多条 upsert_bible/delete_bible/replace_foreshadows。\n"
    "一轮最多 6 个生成类动作、20 个局部修改动作；能一次办完就别挤牙膏。\n"
    "**整书生成步骤（两段，按序推进）**：\n"
    "搭骨架：总纲 → 设定(人物/世界观) → 伏笔账本 → 卷纲 → 细纲/落章；\n"
    "逐章成文：细纲补全 → 正文 → 审查(可多轮修) → 润色 → 存档。\n"
    "用户说继续/下阶段/走完时**直接执行下一阶段动作**，不要空谈计划。"
    "写完正文要接审查和存档，别只丢在编辑器里就算完。"
)


def _resolve_chapter(storage, novel_uid: str, chapter_id=None,
                     hint: str = "") -> dict | None:
    rows = storage.list_chapters(novel_uid)
    if not rows:
        return None
    if chapter_id:
        hit = next((r for r in rows if r["id"] == int(chapter_id)), None)
        if hit:
            return hit
    m = re.search(r"第\s*(\d+)\s*章", str(hint or ""))
    if m:
        n = int(m.group(1))
        if 1 <= n <= len(rows):
            return rows[n - 1]
    empty = [r for r in rows if not (r.get("word_count") or 0)]
    return empty[0] if empty else rows[-1]


def _norm_body(text: str) -> str:
    from . import novels as nm
    t = re.sub(r"(?<!\n)\n(?!\n)", "\n\n", (text or "").strip())
    return nm.strip_meta_tail(t)


def _canon_names(storage, novel_uid: str) -> set:
    """当前书的合法专名：人物标准名/别名 + 世界观名 + 书名。"""
    names = set()
    for c in storage.list_bible(novel_uid, "character"):
        if c.get("name"):
            names.add(c["name"])
        names.update(str(a) for a in (c.get("extras") or {}).get("aliases") or [])
    for w in storage.list_bible(novel_uid, "world"):
        if w.get("name"):
            names.add(w["name"])
    novel = storage.get_novel(novel_uid) or {}
    if novel.get("title"):
        names.add(novel["title"])
    return {n for n in names if n}


def _apply_bible(storage, novel_uid: str, data: dict) -> str:
    """人物/世界观/伏笔 JSON → 落设定集（与搭建向导同口径）。
    返回摘要；若伏笔里出现名册外专名，追加一致性警告。"""
    n_c = n_w = n_f = 0
    for c in data.get("characters") or []:
        if not c.get("name"):
            continue
        storage.add_bible(novel_uid, "character",
                          name=str(c["name"])[:100],
                          content=str(c.get("desc") or "")[:4000],
                          extras={"role": str(c.get("role") or "配角"),
                                  "aliases": [str(a)[:50]
                                              for a in (c.get("aliases") or [])],
                                  "goals": c.get("goals") or {},
                                  "secrets": str(c.get("secrets") or "")[:1000],
                                  "weaknesses": str(c.get("weaknesses") or "")[:1000],
                                  "speech": str(c.get("speech") or "")[:500]})
        n_c += 1
    for w in data.get("worlds") or []:
        if not w.get("name"):
            continue
        storage.add_bible(novel_uid, "world", name=str(w["name"])[:100],
                          content=str(w.get("content") or "")[:4000],
                          extras={"rules": str(w.get("rules") or "")[:1000]}
                          if w.get("rules") else {})
        n_w += 1
    for f in data.get("foreshadows") or []:
        if not f.get("name"):
            continue
        storage.add_bible(novel_uid, "foreshadow", name=str(f["name"])[:100],
                          content=str(f.get("content") or "")[:2000],
                          extras={"status": "planned",
                                  "strength": max(1, min(10, int(f.get("strength") or 5))),
                                  "suggest_pos": str(f.get("suggest_pos") or "")[:200],
                                  "plant_beat": str(f.get("plant_beat") or "")[:500],
                                  "pay_beat": str(f.get("pay_beat") or "")[:500]})
        n_f += 1
    summary = f"设定集：人物 {n_c} · 世界观 {n_w} · 伏笔 {n_f}"
    if n_f:
        warn = _name_mismatch_note(storage, novel_uid, data.get("foreshadows") or [])
        if warn:
            summary += "；" + warn
    return summary


def _name_mismatch_note(storage, novel_uid: str, foreshadows: list) -> str:
    """伏笔文本里若出现名册外专名，点出来（防止江迟/尘埃两套设定）。"""
    import re
    canon = _canon_names(storage, novel_uid)
    if not canon:
        return ""
    # 只扫中文 2-3 字「像人名」的片段里、与 canon 同姓的可疑改名
    # 例：canon 有「尘埃」→ 文中「江迟」不报；有「苏清月」→「苏晚」报「苏*」
    suspects: set = set()
    texts = [str(f.get("name") or "") + str(f.get("content") or "")
             + str(f.get("plant_beat") or "") + str(f.get("pay_beat") or "")
             for f in foreshadows]
    blob = "\n".join(texts)
    # 书名/游戏名：《X》形式，与世界观名对比
    for tag in set(re.findall(r"《([^》]{2,8})》", blob)):
        if tag not in canon and not any(tag in n or n in tag for n in canon):
            suspects.add(f"《{tag}》")
    return (f"注意：伏笔中出现疑似名册外专名 {sorted(suspects)[:6]}"
            if suspects else "")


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
                    kind: str, logs: list) -> None:
    """正文手术刀动作：复用 novels_agent 工具 handler（一套实现两条路径）。"""
    import uuid
    from . import novels_agent as na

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


def _do_action(storage, novel_uid: str, act: dict, cfg: dict, scene: dict,
               logs: list) -> None:
    """执行单个动作；结果摘要 push 进 logs（并入回复）。"""
    from . import novels as nm
    from . import reports

    kind = str(act.get("kind") or "").strip()
    prompt = str(act.get("prompt") or "")[:2000]
    t0 = time.monotonic()
    try:
        if kind in ("edit_chapter", "insert_text", "delete_text",
                    "revise_passage"):
            _do_body_action(storage, novel_uid, act, cfg, kind, logs)
        elif kind == "upsert_bible":
            cat = str(act.get("category") or "").strip()
            name = str(act.get("name") or "").strip()[:100]
            if cat not in ("character", "world", "foreshadow", "plotline",
                           "timeline") or not name:
                logs.append("upsert_bible 失败：category/name 不合法")
                return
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
                logs.append(f"设定卡已更新：[{cat}] {name}")
            else:
                storage.add_bible(novel_uid, cat, name=name, content=content,
                                  extras=extras or {})
                logs.append(f"设定卡已新增：[{cat}] {name}")
        elif kind == "delete_bible":
            cat = str(act.get("category") or "").strip()
            name = str(act.get("name") or "").strip()
            hit = next((c for c in storage.list_bible(novel_uid, cat or None)
                        if c.get("name") == name), None) if name else None
            if not hit:
                logs.append(f"delete_bible：没找到「{name}」")
                return
            storage.delete_bible(hit["id"])
            logs.append(f"设定卡已删除：{name}")
        elif kind == "replace_foreshadows":
            items = act.get("items")
            if not isinstance(items, list):
                logs.append("replace_foreshadows 失败：items 须为数组")
                return
            for old in storage.list_bible(novel_uid, "foreshadow"):
                storage.delete_bible(old["id"])
            n = 0
            for f in items:
                if not isinstance(f, dict) or not f.get("name"):
                    continue
                storage.add_bible(
                    novel_uid, "foreshadow", name=str(f["name"])[:100],
                    content=str(f.get("content") or "")[:2000],
                    extras={"status": "planned",
                            "strength": max(1, min(10, int(f.get("strength") or 5))),
                            "suggest_pos": str(f.get("suggest_pos") or "")[:200],
                            "plant_beat": str(f.get("plant_beat") or "")[:500],
                            "pay_beat": str(f.get("pay_beat") or "")[:500]})
                n += 1
            logs.append(f"伏笔账本已重做（{n} 条）")
        elif kind == "create_chapter":
            title = str(act.get("title") or "").strip()[:200]
            outline = str(act.get("outline") or "").strip()[:500]
            rows = storage.list_chapters(novel_uid)
            vol = act.get("volume_idx")
            try:
                vol = int(vol) if vol is not None else (
                    rows[-1]["volume_idx"] if rows else 1)
            except (TypeError, ValueError):
                vol = 1
            ch = storage.add_chapter(novel_uid, title=title or "未命名",
                                     outline=outline, volume_idx=max(1, vol))
            logs.append(f"已新建第{ch['id']}章《{title or '未命名'}》")
        elif kind == "delete_chapter":
            cid = int(act.get("chapter_id") or 0)
            ch = storage.get_chapter(cid) if cid else None
            if not ch or ch.get("novel_uid") != novel_uid:
                logs.append("delete_chapter：章节不存在")
                return
            if not _as_true(act.get("confirm")):
                logs.append(f"删章《{ch.get('title') or ch['id']}》需确认，"
                            f"再发一次并带 confirm:true")
                return
            storage.delete_chapter(cid)
            logs.append(f"已删除第{cid}章《{ch.get('title') or ''}》")
        elif kind == "set_chapter":
            ch = _resolve_chapter(storage, novel_uid, act.get("chapter_id"),
                                  prompt)
            if not ch:
                logs.append("set_chapter：没有可改的章节")
                return
            patch = {}
            if act.get("title") is not None:
                patch["title"] = str(act["title"]).strip()[:200]
            if act.get("outline") is not None:
                patch["outline"] = str(act["outline"]).strip()[:500]
            if isinstance(act.get("card"), dict):
                patch["card"] = act["card"]
            if not patch:
                logs.append("set_chapter：没有要改的字段")
                return
            storage.update_chapter(ch["id"], **patch)
            logs.append(f"第{ch['id']}章元数据已更新（{','.join(patch)}）")
        elif kind == "move_chapter":
            cid = int(act.get("chapter_id") or 0)
            ch = _resolve_chapter(storage, novel_uid, cid, prompt)
            if not ch:
                logs.append("move_chapter：章节不存在")
                return
            d = -1 if str(act.get("direction") or "up").lower() == "up" else 1
            storage.move_chapter(ch["id"], d)
            logs.append(f"第{ch['id']}章已{'上移' if d < 0 else '下移'}")
        elif kind == "set_novel":
            patch = {}
            for k in ("title", "genre", "style", "length_type"):
                if act.get(k) is not None:
                    patch[k] = str(act[k]).strip()[:200]
            if not patch:
                logs.append("set_novel：没有要改的字段")
                return
            storage.update_novel(novel_uid, **patch)
            logs.append("书信息已更新（" + ",".join(patch) + "）")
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
            logs.append(f"第{idx}卷卷纲已更新")
        elif kind == "set_summary":
            ch = _resolve_chapter(storage, novel_uid, act.get("chapter_id"),
                                  prompt)
            if not ch:
                logs.append("set_summary：没有可改的章节")
                return
            s = str(act.get("summary") or "")
            storage.update_chapter(ch["id"], summary=s[:20000])
            logs.append(f"第{ch['id']}章摘要已{'写入' if s.strip() else '清空'}")
        elif kind == "set_facts":
            ch = _resolve_chapter(storage, novel_uid, act.get("chapter_id"),
                                  prompt)
            if not ch:
                logs.append("set_facts：没有可改的章节")
                return
            facts = act.get("facts")
            if not isinstance(facts, list):
                logs.append("set_facts：facts 须为数组")
                return
            facts = [str(f)[:300] for f in facts if str(f).strip()][:16]
            storage.update_chapter(ch["id"], facts=facts)
            logs.append(f"第{ch['id']}章关键事实已覆盖（{len(facts)} 条）")
        elif kind in ("write_chapter", "revise_chapter", "continue_chapter"):
            ch = _resolve_chapter(storage, novel_uid, act.get("chapter_id"),
                                  prompt or str(act.get("hint") or ""))
            if not ch:
                logs.append("还没有章节，先让我建章/写细纲")
                return
            action = {"write_chapter": "gen_chapter",
                      "revise_chapter": "gen_chapter",
                      "continue_chapter": "continue"}[kind]
            revise = kind == "revise_chapter"
            if revise and not (ch.get("body") or "").strip():
                logs.append(f"第{ch['id']}章还是空的，无法定向修改")
                return
            system, user, temp = nm.build_messages(
                storage, novel_uid, ch["id"], action, prompt=prompt,
                revise=revise)
            extra = str(scene.get("system_extra") or "").strip()
            if extra:
                system += "\n" + extra
            st = scene.get("temperature")
            if st is not None and st >= 0:
                temp = st
            tw = (ch.get("card") or {}).get("target_words")
            text, err = reports.llm_call(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}],
                nm.llm_cfg(cfg, action), temperature=temp,
                max_tokens=nm.action_max_tokens(
                    action, scene.get("max_tokens"), cfg.get("max_tokens"),
                    target_words=tw))
            if err and not text:
                logs.append(f"写正文失败：{err}")
                return
            body = _norm_body(text)
            storage.update_chapter(ch["id"], body=body)
            logs.append(f"已{'改写' if kind == 'write_chapter' else '修改'}"
                        f"第{ch['id']}章《{ch.get('title') or ''}》（{len(body)} 字）")
        elif kind == "plan_chapter":
            ch = _resolve_chapter(storage, novel_uid, act.get("chapter_id"),
                                  prompt)
            system, user, temp = nm.build_messages(
                storage, novel_uid, ch["id"] if ch else None, "chapter_card",
                prompt=prompt)
            text, err = reports.llm_call(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}],
                nm.llm_cfg(cfg, "chapter_card"), temperature=0.6,
                max_tokens=nm.action_max_tokens("chapter_card",
                                                scene.get("max_tokens"),
                                                cfg.get("max_tokens")))
            if err and not text:
                logs.append(f"起草细纲失败：{err}")
                return
            card = nm.parse_json_block(text)
            if isinstance(card, dict) and card.get("characters") and ch:
                storage.update_chapter(
                    ch["id"],
                    title=str(card.get("title") or ch["title"])[:200],
                    outline=str(card.get("outline") or ch["outline"])[:500],
                    card=card)
                logs.append(f"第{ch['id']}章细纲已更新："
                            f"{str(card.get('outline') or '')[:40]}")
            else:
                logs.append("细纲解析失败")
        elif kind == "gen_synopsis":
            system, user, temp = nm.build_messages(
                storage, novel_uid, None, "synopsis_draft", prompt=prompt)
            text, err = reports.llm_call(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}],
                nm.llm_cfg(cfg, "synopsis_draft"), temperature=0.75,
                max_tokens=nm.action_max_tokens("synopsis_draft",
                                                scene.get("max_tokens"),
                                                cfg.get("max_tokens")))
            if err and not text:
                logs.append(f"总纲生成失败：{err}")
                return
            storage.update_novel(novel_uid, synopsis=text[:20000])
            logs.append(f"总纲已写入（{len(text)} 字）")
        elif kind == "gen_volumes":
            system, user, temp = nm.build_messages(
                storage, novel_uid, None, "book_plan", prompt=prompt)
            text, err = reports.llm_call(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}],
                nm.llm_cfg(cfg, "book_plan"), temperature=0.7,
                max_tokens=nm.action_max_tokens("book_plan",
                                                scene.get("max_tokens"),
                                                cfg.get("max_tokens")))
            if err and not text:
                logs.append(f"卷纲生成失败：{err}")
                return
            data = nm.parse_json_block(text)
            vols = (data or {}).get("volumes")
            if not isinstance(vols, list) or not vols:
                logs.append("卷纲解析失败")
                return
            # 提示词是软约束：按篇幅档位硬截断（短篇=1 卷），超档主线并入末卷
            novel_row = storage.get_novel(novel_uid) or {}
            vols, note = nm.clamp_volumes(novel_row, vols)
            storage.update_novel(novel_uid, volumes=vols)
            logs.append(f"卷纲已写入（{len(vols)} 卷）"
                        + (f"；{note}" if note else ""))
        elif kind == "gen_bible":
            system, user, temp = nm.build_messages(
                storage, novel_uid, None, "bible_from_synopsis", prompt=prompt)
            text, err = reports.llm_call(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}],
                nm.llm_cfg(cfg, "bible_from_synopsis"), temperature=0.4,
                max_tokens=nm.action_max_tokens("bible_from_synopsis",
                                                scene.get("max_tokens"),
                                                cfg.get("max_tokens")))
            if err and not text:
                if "timed out" in str(err) or "timeout" in str(err).lower():
                    logs.append(
                        "设定生成超时（输出太长，服务端等不到完整 JSON）。"
                        "已自动抬高读超时；若仍失败，可在 设置→AI 调大「超时秒数」，"
                        "或让我拆成「先人物、再世界观」分批生成")
                else:
                    logs.append(f"设定生成失败：{err}")
                return
            data = nm.parse_json_block(text) or {}
            if not (data.get("characters") or data.get("worlds")):
                logs.append("设定解析失败")
                return
            # 先落人物/世界观，再出伏笔——否则 foreshadow_plan 看不到名册，
            # 会自创「江迟/九鼎/苏晚」和人物卡的「尘埃/王座」对不上
            fo = data.get("foreshadows")
            logs.append(_apply_bible(storage, novel_uid,
                                     {k: v for k, v in data.items()
                                      if k != "foreshadows"}))
            if not fo:
                s2, u2, _t = nm.build_messages(storage, novel_uid, None,
                                               "foreshadow_plan")
                t2, e2 = reports.llm_call(
                    [{"role": "system", "content": s2},
                     {"role": "user", "content": u2}],
                    nm.llm_cfg(cfg, "foreshadow_plan"), temperature=0.5,
                    max_tokens=nm.action_max_tokens(
                        "foreshadow_plan", scene.get("max_tokens"),
                        cfg.get("max_tokens")))
                if t2 and not e2:
                    fd = nm.parse_json_block(t2) or {}
                    fo = fd.get("foreshadows") or []
            if fo:
                logs.append(_apply_bible(storage, novel_uid,
                                         {"foreshadows": fo}))
        elif kind == "review_chapter":
            ch = _resolve_chapter(storage, novel_uid, act.get("chapter_id"),
                                  prompt)
            if not ch:
                logs.append("没有可评审的章节")
                return
            system, user, temp = nm.build_messages(
                storage, novel_uid, ch["id"], "review")
            text, err = reports.llm_call(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}],
                nm.llm_cfg(cfg, "review"), temperature=0.2,
                max_tokens=nm.action_max_tokens("review",
                                                scene.get("max_tokens"),
                                                cfg.get("max_tokens")))
            data = nm.parse_json_block(text or "") or {}
            its = data.get("issues") or []
            storage.update_chapter(ch["id"], issues=its)
            logs.append(f"评审完成：{len(its)} 个问题"
                        + ("（详见右侧「审查」）" if its else "，未发现问题"))
        elif kind == "archive_chapter":
            ch = _resolve_chapter(storage, novel_uid, act.get("chapter_id"),
                                  prompt)
            if not ch:
                logs.append("没有可存档的章节")
                return
            system, user, temp = nm.build_messages(
                storage, novel_uid, ch["id"], "archive")
            text, err = reports.llm_call(
                [{"role": "system", "content": system},
                 {"role": "user", "content": user}],
                nm.llm_cfg(cfg, "archive"), temperature=0.2,
                max_tokens=nm.action_max_tokens("archive",
                                                scene.get("max_tokens"),
                                                cfg.get("max_tokens")))
            data = nm.parse_json_block(text or "")
            if isinstance(data, dict) and data.get("summary"):
                nm.apply_archive(storage, novel_uid, ch["id"], data)
                logs.append(f"第{ch['id']}章已存档写回设定集")
            else:
                logs.append("存档解析失败")
        elif kind == "set_synopsis":
            syn = str(act.get("synopsis") or "")[:20000]
            if syn:
                storage.update_novel(novel_uid, synopsis=syn)
                logs.append("总纲已更新")
            else:
                logs.append("总纲内容为空")
        elif kind == "set_volumes":
            vols = act.get("volumes")
            if isinstance(vols, list) and vols:
                # 与 gen_volumes 同口径：agent 直写卷纲也过篇幅硬闸
                novel_row = storage.get_novel(novel_uid) or {}
                vols, note = nm.clamp_volumes(novel_row, vols)
                storage.update_novel(novel_uid, volumes=vols)
                logs.append(f"卷纲已更新（{len(vols)} 卷）"
                            + (f"；{note}" if note else ""))
            else:
                logs.append("卷纲内容无效")
        elif kind == "search":
            hits = storage.search_novel_text(
                novel_uid, str(act.get("query") or prompt), 6)
            if hits:
                logs.append("检索命中：" + "；".join(
                    f"第{h['chapter_id']}章 {str(h.get('snippet') or '')[:30]}"
                    for h in hits))
            else:
                logs.append("全文检索无命中")
        else:
            logs.append(f"未知动作 {kind}，已跳过")
    except Exception as e:   # noqa: BLE001 - 单动作失败不炸整轮
        log.exception("会话动作执行失败 %s", kind)
        logs.append(f"{kind} 执行失败：{e}")


def _partial_reply(raw: str) -> str:
    """从流式 JSON 里抠出 reply 字段（允许未闭合，供打字机预览）。"""
    m = re.search(r'"reply"\s*:\s*"((?:[^"\\]|\\.)*)', raw or "")
    if not m:
        return ""
    return (m.group(1).replace("\\n", "\n").replace('\\"', '"')
            .replace("\\\\", "\\"))


def run_session_turn(storage, novel_uid: str, session_id: int,
                     user_text: str, cfg: dict, scene: dict,
                     on_event=None, on_progress=None,
                     on_content=None) -> dict:
    """跑一轮会话：工具查证 → 模型给 reply+actions → 执行 → 拼摘要。

    on_content(text) 流式推送 reply 预览（打字机）；
    返回 {"reply", "events"}。消息持久化由调用方负责 user 侧。"""
    from . import novels as nm
    from . import novels_agent as na

    history = storage.list_session_msgs(session_id, limit=24)
    log.info("会话轮次开始 session=%s novel=%s 用户=%d字 历史=%d条",
             session_id, novel_uid[:8], len(user_text or ""), len(history))
    msgs = [{"role": "system", "content": SYSTEM + "\n\n【本书现状】\n"
             + book_context(storage, novel_uid)}]
    for h in history:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            msgs.append({"role": h["role"], "content": h["content"][:6000]})
    msgs.append({"role": "user", "content": str(user_text or "")[:4000]})

    ctx = na.ToolContext(storage=storage, novel_uid=novel_uid, run_id="session",
                         cfg=cfg or {})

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
                           on_content=_stream if on_content else None)
    content = (out.get("text") or "").strip()
    events = list(out.get("events") or [])
    if not content and out.get("error"):
        reply = f"我这边出错了：{out['error']}"
        storage.add_session_msg(session_id, "assistant", reply, events)
        return {"reply": reply, "events": events}

    data = nm.parse_json_block(content)
    if isinstance(data, dict) and ("reply" in data or "actions" in data):
        reply = str(data.get("reply") or "").strip() or "（已处理）"
        actions = [a for a in (data.get("actions") or []) if isinstance(a, dict)]
    else:
        reply = content or "（已处理）"
        actions = []

    logs: list[str] = []
    # 保持模型给出的相对顺序，但重活/手术刀各自计数封顶
    n_heavy = n_cheap = 0
    selected: list[dict] = []
    for act in actions:
        kind = str(act.get("kind") or "")
        if kind in CHEAP_ACTION_KINDS:
            if n_cheap >= MAX_CHEAP_ACTIONS:
                continue
            n_cheap += 1
        else:
            if n_heavy >= MAX_ACTIONS:
                continue
            n_heavy += 1
        selected.append(act)
    plan_kinds = [str(a.get("kind") or "?") for a in selected]
    if plan_kinds:
        log.info("会话动作计划（重活 %d/手术刀 %d）：%s",
                 n_heavy, n_cheap, ",".join(plan_kinds))
    for act in selected:
        t0 = time.monotonic()
        brief = json.dumps(
            {k: (str(act.get(k))[:80] if k == "prompt" else act.get(k))
             for k in ("kind", "chapter_id", "query", "prompt", "old", "quote")
             if act.get(k) is not None}, ensure_ascii=False)[:220]
        _do_action(storage, novel_uid, act, cfg, scene, logs)
        summary = logs[-1] if logs else ""
        log.info("会话动作 %s 参数=%s 耗时%.1fs：%s",
                 act.get("kind") or "?", brief,
                 time.monotonic() - t0, summary)
        events.append({"event": "tool_call", "name": str(act.get("kind") or "?"),
                       "args_brief": brief, "result_preview": summary,
                       "ok": not ("失败" in summary or "无法" in summary),
                       "ms": int((time.monotonic() - t0) * 1000),
                       "cached": False, "write": True,
                       "cheap": str(act.get("kind") or "") in CHEAP_ACTION_KINDS})
        if on_event:
            try:
                on_event(events[-1])
            except Exception:   # noqa: BLE001
                pass

    if logs:
        reply = reply.rstrip() + "\n" + "\n".join(f"· {x}" for x in logs)
    log.info("会话轮次结束 session=%s 动作=%d 回复=%d字 事件=%d",
             session_id, len(selected), len(reply),
             len(events))
    storage.add_session_msg(session_id, "assistant", reply, events)
    return {"reply": reply, "events": events}
