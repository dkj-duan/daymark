"""小说生成执行核：会话动作 / 批量管线 / 智能体 heavy 工具共用的一条执行路径。

抽出三条历史路径里重复的「build_messages → 温度/额度 → 工具循环或 LLM 直调
→ 解析落库」链（原 api_novels._batch_one_chapter.call/gen_body、
novels_session._do_action 的生成类分支）：

- invoke()               单次 AI 动作（可带工具循环 / 流式），供各处复用；
- run_generation_action() 单个生成类动作（写章/细纲/总纲/卷纲/设定/评审/存档），
                          会话 actions 与智能体 heavy 工具同一条实现；
- run_chapter_flow()     单章完整闭环（细纲质检→正文→评审修稿→润色→存档→结论），
                          批量一章与智能体 generate_chapter 工具同一条实现。

进度出口统一走 FlowReporter（批量挂 job、工具挂事件、测试挂列表）；
停止检查走 reporter.stopped()，各宿主把自己的 stop 标志接进来。
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time

log = logging.getLogger("vigil.novel_flow")

# 生成类动作 → 温度（沿用两条历史路径各自调出来的值，不改行为）
_ACTION_TEMPERATURE = {
    "write_chapter": None,        # None = 用 build_messages 返回的动作温度
    "revise_chapter": None,
    "continue_chapter": None,
    "plan_chapter": 0.6,
    "gen_synopsis": 0.75,
    "gen_volumes": 0.7,
    "gen_bible": 0.4,
    "bible_fill": 0.5,
    "foreshadow_plan": 0.5,
    "replan": 0.4,
    "review_chapter": 0.2,
    "archive_chapter": 0.2,
    "book_review": 0.2,
    "polish_chapter": 0.4,
    "fix_issue": 0.2,
}

# 会话动作 kind → build_messages 的 action 名
_BUILD_ACTION = {
    "write_chapter": "gen_chapter",
    "revise_chapter": "gen_chapter",
    "continue_chapter": "continue",
    "plan_chapter": "chapter_card",
    "gen_synopsis": "synopsis_draft",
    "gen_volumes": "book_plan",
    "gen_bible": "bible_from_synopsis",
    "bible_fill": "bible_fill",
    "foreshadow_plan": "foreshadow_plan",
    "replan": "replan",
    "review_chapter": "review",
    "archive_chapter": "archive",
    "book_review": "book_review",
    "polish_chapter": "polish_chapter",
    "fix_issue": "fix_issue",
}


def generation_kinds() -> tuple:
    """run_generation_action 支持的生成类动作 kind（会话 actions 兼容层用）。"""
    return tuple(_BUILD_ACTION)


class FlowReporter:
    """单章生成链的进度出口；宿主覆写需要的钩子。"""

    def phase(self, label: str) -> None:
        pass

    def live(self, label: str, text: str = "", reasoning: str = "") -> None:
        pass

    def done_msg(self, label: str, text: str) -> None:
        pass

    def issue(self, item: dict) -> None:
        pass

    def stopped(self) -> bool:
        return False


def _scene(storage, scene) -> dict:
    if scene:   # 空 dict 视为未传，回落存储里的场景设置
        return scene
    from ..settings_contract import ai_scene_settings
    return ai_scene_settings(storage, "novel")


def _target_words(storage, chapter_id) -> int:
    if not chapter_id:
        return 0
    ch = storage.get_chapter(int(chapter_id))
    try:
        return int(((ch or {}).get("card") or {}).get("target_words") or 0)
    except (TypeError, ValueError):
        return 0


def resolve_cfg(cfg: dict, action: str, scene: dict, storage=None) -> dict:
    """动作级连接配置：评审类动作换异源连接 + 评审模型/思考开关 + 思考开关注入。"""
    from .. import novels as nm

    acfg = dict(cfg or {})
    if action in ("verify_chapter", "review", "review_chapter"):
        if storage is not None:
            # 异源评审：整条连接（厂商/接口/密钥/模型）+ 评审角色的思考开关，
            # 按评审角色整套重算（评审 review_thinking=auto 时跟随评审连接，
            # 不继承写手场景的显式设置）
            from ..settings_contract import llm_config
            rcfg = llm_config(storage, "novel_review", scene_cfg=scene or None)
            for k in ("provider", "base_url", "api_key", "model", "thinking"):
                if k in rcfg:
                    acfg[k] = rcfg[k]
        else:
            rm = str((scene or {}).get("review_model") or "").strip()
            if rm:
                acfg["model"] = rm
    return nm.llm_cfg(acfg, _BUILD_ACTION.get(action, action))


def invoke(storage, novel_uid: str, chapter_id, action: str, cfg: dict,
           scene=None, *, prompt: str = "", revise: bool = False,
           use_tools: bool = True, temperature=None, max_tokens=None,
           on_event=None, on_progress=None, on_content=None, on_delta=None,
           should_stop=None, json_mode: bool = False) -> tuple:
    """单次 AI 动作。返回 (text, err, meta)；meta 含 tool_out（走工具循环时）。

    on_delta 给流式直调路径（累计正文/思考）；工具循环路径用
    on_event/on_progress/on_content。二者按需传，互不干扰。
    """
    from .. import novels as nm, reports

    scene = _scene(storage, scene)
    system, user, temp = nm.build_messages(
        storage, novel_uid, chapter_id, action, prompt=prompt, revise=revise)
    extra = str(scene.get("system_extra") or "").strip()
    if extra:
        system += "\n" + extra
    if action in ("verify_chapter", "review"):
        rx = str(scene.get("review_extra") or "").strip()
        if rx:
            system += "\n" + rx
    st = scene.get("temperature")
    if temperature is None:
        temperature = temp
    if st is not None and st >= 0:
        temperature = st
    if max_tokens is None:
        max_tokens = nm.action_max_tokens(
            action, scene.get("max_tokens"), cfg.get("max_tokens"),
            target_words=_target_words(storage, chapter_id))
    acfg = resolve_cfg(cfg, action, scene, storage)
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": user}]
    # 截断检测：finish_reason=length 时正文是半成品，调用方必须看得见
    llm_meta: dict = {}
    role = nm.ACTION_ROLES.get(action)
    if use_tools and role and scene.get("tools_enabled", True):
        from . import agent as novels_agent

        ctx = novels_agent.ToolContext(
            storage=storage, novel_uid=novel_uid,
            chapter_id=int(chapter_id or 0),
            run_id=f"flow-{action[:12]}", cfg=acfg,
            # 每回合推进几个框架阶段（设置可调，0 = 内置 1）
            stage_quota=novels_agent.limit_of(scene, "stage_per_turn", 1))
        out = novels_agent.run_tool_loop(
            ctx, role, messages, acfg, temperature=temperature,
            max_tokens=max_tokens, on_event=on_event,
            on_progress=on_progress, on_content=on_content,
            should_stop=should_stop, llm_meta=llm_meta,
            **novels_agent.scene_limits(scene))
        return out.get("text") or "", out.get("error"), {
            "tool_out": out, **llm_meta}
    if on_delta is not None:
        text, _reasoning, err = reports.llm_call_stream(
            messages, acfg, temperature=temperature, max_tokens=max_tokens,
            on_delta=on_delta, meta=llm_meta)
        return text or "", err, dict(llm_meta)
    text, err = reports.llm_call(
        messages, acfg, temperature=temperature, max_tokens=max_tokens,
        meta=llm_meta, json_mode=json_mode)
    return text or "", err, dict(llm_meta)


def norm_body(text: str) -> str:
    """正文归一：单换行升双换行（Markdown 渲染不合并段）+ 裁元信息尾巴。"""
    from .. import novels as nm

    t = re.sub(r"(?<!\n)\n(?!\n)", "\n\n", (text or "").strip())
    return nm.strip_meta_tail(t)


def _guarded_overwrite(storage, chapter_id, body: str, expect: str,
                       *, rep=None) -> tuple:
    """整章覆盖统一过并发闸。返回 (库里现在的正文, 本次是否已覆盖)。

    expect = 本链路最后写进库的值；库里与它不一致 ＝ 生成期间有第三方改动
    （用户保存 / 别的任务 / 工具手术刀）→ **不覆盖**，保留库里现值并记一条
    concurrent_edit（rep 给了才记，不许静默）。以前只有 run_chapter_flow 终稿
    一处有闸：写整章/润色收尾的 `update_chapter(body=…)` 全是无条件覆盖，
    用户在编辑器里的并发保存会被静默盖掉。
    返回的正文与写库的是**同一变换后的值**（strip 元尾巴）——记两套值会让
    后续比对恒不相等（截断续写丢稿就是这么来的）。
    """
    from .. import novels as nm

    cur = (storage.get_chapter(chapter_id) or {}).get("body") or ""
    if expect is not None and cur != expect:
        log.warning("终稿未覆盖：正文生成期间被外部改动（库里 %d 字 / 新稿 %d 字）",
                    len(cur), len(body or ""))
        if rep is not None:
            rep.issue({
                "type": "concurrent_edit",
                "detail": "正文在生成期间被外部改动，AI 终稿未覆盖（已保留现有版本）",
                "evidence": cur[:120]})
        return cur, False
    written = nm.strip_meta_tail(body or "")
    storage.update_chapter(chapter_id, body=written)
    return written, True


def _continue_truncated(storage, novel_uid: str, chapter_id, cfg: dict, scene,
                        body: str, rep) -> tuple:
    """截断后的自动续写：只接着末尾往下写并拼接，返回 (正文, 是否已补齐)。

    护栏：续稿太短、或开头与已有结尾重叠（像是重写）一律不拼——宁可把缺口
    报出来，也不把两段接不上的字拼成一章；末尾不是句末标点同样算没补齐。"""
    ask = ("上面这段正文写到一半就被输出上限截断了。请**只输出接下去的内容**："
           "不要重复已写部分、不要总结、不要重写前文，直接从断点往下写，"
           "直到本章自然收尾（末句必须完整）。")
    more, err, _m = invoke(
        storage, novel_uid, chapter_id, "continue", cfg, scene,
        prompt=ask, should_stop=rep.stopped)
    more = norm_body(more or "").strip()
    if err or len(more) < 120:
        log.warning("截断续写无有效产出（%s）", err or f"{len(more)} 字")
        return body, False
    # 基底先剥掉元信息尾巴再拼：尾巴留在拼接处的话，norm_body 的
    # strip_meta_tail 会从【本章存档…】一路裁到尾，续稿连着尾巴一起被吃掉
    from .. import novels as nm
    base = nm.strip_meta_tail((body or "").rstrip())
    if len(more) >= 40 and more[:40] in base[-80:]:
        log.warning("截断续写疑似重写前文，放弃拼接")
        return body, False
    merged = norm_body(base + "\n\n" + more)
    return merged, merged[-1:] in "。！？…”』」）.!?~"


def _body_fp(text: str) -> str:
    """正文指纹：评审是 10~60s 的 LLM 调用，落库前靠它确认「审的还是这一版」。"""
    return hashlib.sha1((text or "").encode("utf-8")).hexdigest()


def _persist_review(storage, novel_uid: str, chapter_id: int, its: list,
                    ai_score=None, body_fp=None):
    """评审结论 + 细纲匹配度一起落库；返回匹配度（正文被改过时不落、返回 None）。

    正文落定的每条路径都走这里——匹配度不该只有点「审查」才有。
    `ai_score` = 评审模型的自评（0-100，可空）：**只作诊断**，分数仍按清单核算；
    两者差 ≥20 会写一条日志，方便发现「模型说很好、清单说没做到」的偏差。
    `body_fp` = 评审发起时的正文指纹（`_body_fp`）：**落库前比对**——评审期间
    正文又被保存过就什么都不写（分数/问题清单/stale 全不动）。这轮结论对应的是
    上一版正文，写进去就会「旧评审清掉 stale、旧分标新鲜」：防抖重评的定时看到
    stale 已清直接 return，新正文永远挂着旧分（2026-10 真实竞态）。「写分但保留
    stale」也不行——并发的前端保存可能刚给新正文算过**新鲜分**并清了 stale，
    被这轮旧分覆盖后界面反而把旧分当新分。"""
    from .. import novels as nm

    ch = storage.get_chapter(chapter_id) or {}
    if body_fp is not None and _body_fp(ch.get("body") or "") != body_fp:
        log.warning("评审结论未落库：正文在评审期间被改动 chapter=%s"
                    "（保留「待重评」，等自动重评或人工重审）", chapter_id)
        return None
    card = dict(ch.get("card") or {})
    score = nm.card_match_score(
        card, its, nm.chapter_global_no(storage, novel_uid, chapter_id) or None)
    card["match_score"] = score
    card.pop("match_score_stale", None)          # 这一版正文已经重新核算过
    try:
        ai = int(ai_score) if ai_score is not None else None
    except (TypeError, ValueError):
        ai = None
    if ai is None or not (0 <= ai <= 100):
        card.pop("match_score_ai", None)
    else:
        card["match_score_ai"] = ai
        if abs(ai - score) >= 20:
            logging.getLogger("vigil.novels").info(
                "章节 %s 匹配度：清单核算 %s%% / 模型自评 %s%%（差 %s）",
                chapter_id, score, ai, abs(ai - score))
    storage.update_chapter(chapter_id, issues=its, card=card)
    return score


def _review_and_persist(storage, novel_uid: str, chapter_id: int, cfg: dict,
                        scene, should_stop=None, label: str = "终审") -> dict:
    """对终稿做一次轻量评审（只审不改）→ 落 issues + 匹配度。

    写正文/润色落定后自动跑：正文与细纲的匹配度不点「审查」也要有。"""
    from .. import novels as nm

    # 停止在步骤边界收尾：正文/润色已落库就到此为止，别再补一次终审 LLM
    # （run_chapter_flow 的 ②d/④ 同一口径——「停止不是丢弃」但不再开新调用）
    if should_stop and should_stop():
        return {"ok": True, "issues": [], "score": None, "score_ai": None,
                "note": "",
                "summary": "收到停止请求：终审未执行（已写入的正文保留）"}
    # 评审发起时记正文指纹：期间用户再保存 → 这轮结论作废（见 _persist_review）
    body_fp = _body_fp(
        (storage.get_chapter(chapter_id) or {}).get("body") or "")
    text, err, _m = invoke(storage, novel_uid, chapter_id, "review", cfg,
                           scene, use_tools=False, temperature=0.2,
                           should_stop=should_stop)
    if err and not text:
        return {"ok": False,
                "summary": f"评审失败：{err}（已有问题清单未改动）"}
    data = nm.parse_json_block(text or "") or {}
    if not isinstance(data, dict) or "issues" not in data:
        return {"ok": False,
                "summary": "评审结果解析失败（已有问题清单未改动）"}
    its = data.get("issues") or []
    score = _persist_review(storage, novel_uid, chapter_id, its,
                            ai_score=data.get("score"), body_fp=body_fp)
    if score is None:
        return {"ok": True, "issues": [], "score": None, "score_ai": None,
                "note": "",
                "summary": "评审完成，但正文在评审期间被改动——本轮结论对应的是"
                           "上一版正文，未落库（「待重评」保留，会由防抖自动重评"
                           "或手动「审查」对新正文重算）"}
    ai = None
    try:
        ai = int(data.get("score")) if data.get("score") is not None else None
    except (TypeError, ValueError):
        ai = None
    summary = f"{label}完成：{len(its)} 个问题，匹配度 {score}%"
    if ai is not None and 0 <= ai <= 100 and abs(ai - score) >= 10:
        summary += f"（模型自评 {ai}%）"
    note = str(data.get("note") or "").strip()
    if note:
        # 创作说明：评审模型给的"本章最主要的取舍"——只进消息/通知，
        # 绝不写进正文（正文带元信息是铁律明令禁止的）
        summary += f"\n创作说明：{nm._clip(note, 120)}"
        out_note = note
    else:
        out_note = ""
    return {"ok": True, "issues": its, "score": score, "score_ai": ai,
            "note": out_note,
            "summary": summary
                       + ("（详见右侧「审查」）" if its else "，未发现问题")}


def _resolve_chapter(storage, novel_uid: str, chapter_id=None,
                     hint: str = ""):
    """章节定位：显式 id → 「第 N 章」→ 最后一个空章 → 最后一章。

    **显式给了 id 却查不到时返回 None，绝不回落**：回落到「第一个空章/末章」
    会把正文/摘要/事实写进另一章——静默改错章等于丢稿（模型幻觉章号、
    章被删掉后旧 id 都会走到这里）。id 为空才用后面的兜底链。
    """
    import re as _re

    rows = storage.list_chapters(novel_uid)
    if not rows:
        return None
    if chapter_id:
        try:
            want = int(chapter_id)
        except (TypeError, ValueError):
            return None
        return next((r for r in rows if r["id"] == want), None)
    m = _re.search(r"第\s*(\d+)\s*章", str(hint or ""))
    if m:
        n = int(m.group(1))
        if 1 <= n <= len(rows):
            return rows[n - 1]
    empty = [r for r in rows if not (r.get("word_count") or 0)]
    return empty[0] if empty else rows[-1]


# ---------- 生成类动作：会话 actions 与智能体 heavy 工具共用 ----------

def place_plan_chapters(storage, novel_uid: str, chapters, novel_row=None) -> list:
    """细纲落位：篇幅硬闸 + 标题去重 + 细纲卡落库 + 填坑排期。返回新建章名。

    落位只此一份实现（生成全书 / 会话 gen_volumes / 智能体工具 / 按卷规划
    共用）——历史上三条路径各写一份，字段与截断口径迟早漂移。"""
    from . import NOVEL_LENGTH_PRESETS, schedule_foreshadow_pays

    novel_row = novel_row if novel_row is not None \
        else (storage.get_novel(novel_uid) or {})
    lp = NOVEL_LENGTH_PRESETS.get(novel_row.get("length_type") or "long",
                                  NOVEL_LENGTH_PRESETS["long"])

    def _int(v, d):
        try:
            return int(v)
        except (TypeError, ValueError):
            return d

    vols_max = max(1, _int(lp.get("vols_max"), 99))
    chs_max = max(1, _int(lp.get("chs_max"), 99))
    keep = set(range(1, vols_max + 1))     # 篇幅硬闸：超档的卷不落章
    rows = storage.list_chapters(novel_uid, with_body=False)
    have = {c.get("title") for c in rows if c.get("title")}
    placed: list = []
    for ch in chapters or []:
        if not isinstance(ch, dict) or len(placed) >= chs_max:
            continue
        vidx = max(1, _int(ch.get("volume_idx"), 1))
        if vidx not in keep:
            continue
        title = str(ch.get("title") or "").strip()[:200] \
            or f"第{len(rows) + len(placed) + 1}章"
        if title in have:
            continue                       # 重跑不重复落同名章
        new_ch = storage.add_chapter(novel_uid, title=title,
                                     outline=str(ch.get("outline") or "")[:500],
                                     volume_idx=vidx)
        card = {k: ch.get(k) for k in
                ("characters", "scene", "conflict", "suspense", "turn",
                 "target_words", "foreshadow_ops", "time_place", "beats")
                if ch.get(k) is not None}
        if card:
            storage.update_chapter(new_ch["id"], card=card)
        have.add(title)
        placed.append(title)
    if placed:
        # 落位校验：plan 漏排的必收伏笔补进空章，别让坑悬空
        schedule_foreshadow_pays(storage, novel_uid)
    return placed


def _clean_title(text: str) -> str:
    """从模型输出里取书名：优先书名号内，其次第一行，去掉前缀与标点。"""
    raw = (text or "").strip()
    if not raw:
        return ""
    m = re.search(r"《([^》]{1,40})》", raw)
    if m:
        return m.group(1).strip()[:40]
    line = raw.splitlines()[0].strip()
    for pre in ("书名：", "书名:", "书名", "标题：", "标题:"):
        if line.startswith(pre):
            line = line[len(pre):].strip()
    line = line.strip("《》\"'“”‘’「」【】 ·-—").strip()
    # 像解释而不是书名（太长/带句号）就放弃，宁可留空等作者自己起
    if not line or len(line) > 24 or "。" in line or "，" in line:
        return ""
    return line[:40]


def auto_title(storage, novel_uid: str, premise: str, cfg: dict, scene=None, *,
               should_stop=None) -> str:
    """书名还是空的时候，按简述拟一个并落库；已有书名绝不覆盖。

    这条只负责「补空」：要换名走 `set_novel {title}`（书名不是整书的定调，
    随时可改，只要落库），别让生成流程偷改作者看着满意的名字。
    返回落库的书名（没拟/失败返回空串）。只有一条 4-8 字的短输出，
    额度与温度都在 novels._ACTIONS['novel_title'] 里定死。"""
    row = storage.get_novel(novel_uid) or {}
    if (row.get("title") or "").strip():
        return ""
    s = _scene(storage, scene)
    text, _err, _m = invoke(
        storage, novel_uid, None, "novel_title", cfg, s,
        prompt=f"作者简述：{(premise or '').strip()[:1200]}",
        use_tools=False, temperature=0.9, should_stop=should_stop)
    title = _clean_title(text or "")
    if not title:
        return ""
    row = storage.get_novel(novel_uid) or {}   # 双保险：期间被定名就不写
    if (row.get("title") or "").strip():
        return ""
    storage.update_novel(novel_uid, title=title)
    return title


def synopsis_gate(storage, novel_uid: str, prompt: str, cfg: dict, scene=None,
                  should_stop=None, call=None) -> dict:
    """总纲第一读者校验：挑刺 → 定向修订 → 复审，最多两轮。

    校验器本身出错/解析不了 → fail-open（放行初稿）——绝不把总纲卡死在门里。
    修订直接写回 novel.synopsis（build_messages 的 revise 模式从库里取上一版）。
    call(action, prompt, revise) 可注入宿主调用（生成全书要自己的展示管道）。
    返回 {"summary": 人话结论, "issues": [...]}。"""
    from .. import novels as nm

    def _call(action, pr="", revise=False):
        if call is not None:
            return call(action, pr, revise)
        text, err, _m = invoke(storage, novel_uid, None, action, cfg, scene,
                               prompt=pr, revise=revise, use_tools=False,
                               should_stop=should_stop)
        return text or "", err

    issues: list = []
    rounds = 0
    passed = False
    for _ in range(2):
        v_text, _v_err = _call("verify_synopsis", pr=prompt)
        data = nm.parse_json_block(v_text) if v_text else None
        if not isinstance(data, dict) or "ok" not in data:
            return {"summary": "第一读者校验器不可用，已按初稿存档",
                    "issues": issues}
        if data.get("ok"):
            passed = True
            break
        misses = [m for m in (data.get("misses") or [])
                  if isinstance(m, dict) and (m.get("detail") or m.get("item"))]
        if not misses:
            passed = True
            break
        issues = misses
        fix_pr = ("请按以下第一读者意见修订总纲：\n" + "\n".join(
            f"{i + 1}. [{str(m.get('item') or '总纲')}] "
            f"{str(m.get('detail') or '')}" for i, m in enumerate(misses[:8])))
        r_text, _r_err = _call("synopsis_draft", pr=fix_pr, revise=True)
        if not (r_text or "").strip():
            break   # 修订没产出：保留上一版，绝不丢稿
        storage.update_novel(novel_uid, synopsis=r_text[:20000])
        rounds += 1
    if passed and not rounds:
        summary = "第一读者校验通过"
    elif passed:
        summary = (f"第一读者校验发现 {len(issues)} 处缺口，"
                   f"定向修订 {rounds} 轮后通过")
    else:
        summary = (f"第一读者仍有 {len(issues)} 处保留意见"
                   f"（已按修订稿存档，可在总纲里手动调）")
    return {"summary": summary, "issues": issues}

def run_generation_action(storage, novel_uid: str, kind: str, args: dict,
                          cfg: dict, scene=None, *, reporter=None,
                          should_stop=None) -> dict:
    """执行单个生成类动作。返回 {ok, summary, chapter_id?, data?}。

    kind：write_chapter / revise_chapter / continue_chapter / plan_chapter /
    gen_synopsis / gen_volumes / gen_bible / foreshadow_plan /
    review_chapter / archive_chapter / fix_issue。
    """
    from .. import novels as nm

    args = args or {}
    scene = _scene(storage, scene)
    prompt = str(args.get("prompt") or args.get("hint") or "")[:2000]
    kind = str(kind or "").strip()
    if kind not in _BUILD_ACTION:
        return {"ok": False, "summary": f"未知动作 {kind}"}
    action = _BUILD_ACTION[kind]
    # 停止在动作/轮次边界收尾（不硬砍 socket）：钩子已置位就不再开新动作。
    # 钩子是 callable，要**问一次**——直接 `not should_stop` 对 callable 恒 False
    if should_stop and should_stop():
        return {"ok": False, "stopped": True,
                "summary": "收到停止请求：动作未执行"}

    def _llm(ch_id=None, revise=False, pr="", want_json=False):
        temp_override = _ACTION_TEMPERATURE.get(kind)
        # 单动作不嵌套工具循环：外层会话/智能体已有查证工具，
        # 嵌套只会翻倍延迟；需要闭环查证时走 generate_chapter（run_chapter_flow）
        return invoke(storage, novel_uid, ch_id, action, cfg, scene,
                      prompt=pr, revise=revise, use_tools=False,
                      temperature=temp_override,
                      should_stop=should_stop, json_mode=want_json)

    def _llm_json(retries=1, pr="", ch_id=None):
        """JSON 动作统一解析重试：解析不了带「只输出 JSON」提示再试一次。

        ① 第一次带 response_format=json_object（支持的厂商语法必合法）；
        ② 重试时**去掉** JSON 模式——DeepSeek 的 JSON Output 有概率返回空 content，
           一直带着它会一直空；顺带把校验/解析问题写进提示（文档建议的"强化提示词"）。
        字段结构仍由提示词约束；schema 只做诊断（不通过也用，但会记日志）。"""
        from .. import reports
        schema = reports.json_schema_for(action)
        hint = pr
        problem = ""
        for _i in range(retries + 1):
            text, err, _m = _llm(ch_id, pr=hint, want_json=(_i == 0))
            if err and not text:
                return None, err
            data = nm.parse_json_block(text)
            if isinstance(data, dict):
                bad = reports.validate_json(data, schema)
                if bad:
                    log.warning("JSON 动作 %s 未过结构校验（照用）：%s", kind, bad)
                return data, None
            problem = "（模型返回了空内容）" if not (text or "").strip() else ""
            hint = ("上次输出无法解析为 JSON，请严格只输出一个 json 对象，"
                    "不要任何解释文字。" + problem)
        return None, "输出无法解析为 JSON"

    # —— 整章正文类 ——
    if kind in ("write_chapter", "revise_chapter", "continue_chapter"):
        ch = _resolve_chapter(storage, novel_uid, args.get("chapter_id"),
                              prompt or str(args.get("hint") or ""))
        if not ch:
            want = args.get("chapter_id")
            if want:
                return {"ok": False,
                        "summary": f"章节 {want} 不存在（可能已被删除）——"
                                   "先用 list_chapters 确认章号，别写到别的章"}
            return {"ok": False, "summary": "还没有章节，先建章/写细纲"}
        prev_body = ch.get("body") or ""
        if kind == "revise_chapter" and not prev_body.strip():
            return {"ok": False,
                    "summary": f"第{ch['id']}章还是空的，无法定向修改"}
        text, err, meta = _llm(ch["id"], revise=(kind == "revise_chapter"),
                               pr=prompt)
        if err and not text:
            return {"ok": False, "summary": f"写正文失败：{err}"}
        tool_out = (meta or {}).get("tool_out") or {}
        body_writes = int(tool_out.get("body_writes") or 0)
        body = norm_body(text)
        # 手术刀已落库时：短回复是状态说明，不要覆盖正文；长文本视为完整终稿
        if body_writes and len(body) < 400:
            log.info("写正文：工具已改 %d 处，跳过短终稿覆盖（%d 字）",
                     body_writes, len(body))
            return {"ok": True, "chapter_id": ch["id"],
                    "summary": f"第{ch['id']}章已按工具修改更新（终稿 {len(body)} 字）",
                    "body": prev_body}
        if kind == "continue_chapter":
            # 续写 = 现稿 + 新增段落拼接：模型只产出续写片段，
            # 直接整章覆盖会把旧正文吞掉（真实会话踩过）
            base = prev_body.rstrip()
            body = (base + "\n\n" + body) if (base and body) else (body or base)
        cut_note = ""
        stashed = {"done": False}
        # 并发闸的比对基准：本链路最后写进库的值（截断半稿落库后要跟上）
        mine = {"v": prev_body}

        def stash_prev_once():
            """覆盖前留一份上一版正文（一次动作只留一份，供一键还原）。"""
            if stashed["done"] or not (prev_body or "").strip():
                return
            storage.update_chapter(ch["id"], body_prev=prev_body)
            stashed["done"] = True

        def _conflict_note(kept_body: str, note: str) -> dict:
            """被并发闸拦下：不覆盖、回执说清（绝不能静默当成写成功）。"""
            return {"ok": True, "chapter_id": ch["id"],
                    "body": kept_body,
                    "data": {"issues": [], "match_score": None},
                    "summary": f"第{ch['id']}章正文在生成期间被外部改动——"
                               f"{note}（已保留现有版本）"}

        if (meta or {}).get("truncated") and body.strip():
            # 撞输出上限：先落已有部分（续写要看得见现稿），再自动补一次；
            # 补不齐就在摘要里明说，别让用户以为这就是完整一章
            log.warning("写正文被输出上限截断（%d 字），自动续写补全", len(body))
            stash_prev_once()
            written, wrote = _guarded_overwrite(
                storage, ch["id"], norm_body(body), mine["v"], rep=reporter)
            if not wrote:
                return _conflict_note(written, "截断草稿未覆盖")
            mine["v"] = written
            body, complete = _continue_truncated(
                storage, novel_uid, ch["id"], cfg, scene, written,
                reporter or FlowReporter())
            if not complete:
                cut_note = "；⚠正文被输出上限截断且未能补齐，" \
                           "建议调大 Max Tokens 后重写本章"
        stash_prev_once()
        final, wrote = _guarded_overwrite(
            storage, ch["id"], body, mine["v"], rep=reporter)
        if not wrote:
            return _conflict_note(final, "AI 终稿未覆盖")
        verb = {"write_chapter": "改写", "revise_chapter": "修改",
                "continue_chapter": "续写"}[kind]
        summary = (f"已{verb}第{ch['id']}章《{ch.get('title') or ''}》"
                   f"（现 {len(final)} 字）")
        # 正文落定即终审：匹配度与审查结论不点「审查」也得有
        rev = _review_and_persist(storage, novel_uid, ch["id"], cfg, scene,
                                  should_stop=should_stop)
        return {"ok": True, "chapter_id": ch["id"], "body": final,
                "data": {"issues": rev.get("issues") or [],
                         "match_score": rev.get("score")},
                "summary": summary + cut_note + "；" + rev["summary"]}

    # —— 细纲 ——
    if kind == "plan_chapter":
        ch = _resolve_chapter(storage, novel_uid, args.get("chapter_id"),
                              prompt)
        card, err = _llm_json(ch_id=ch["id"] if ch else None)
        if card is None:
            return {"ok": False, "summary": f"细纲解析失败：{err}"}
        if card.get("characters") and ch:
            storage.update_chapter(
                ch["id"],
                title=str(card.get("title") or ch["title"])[:200],
                outline=str(card.get("outline") or ch["outline"])[:500],
                card=card)
            return {"ok": True, "chapter_id": ch["id"], "data": card,
                    "summary": f"第{ch['id']}章细纲已更新："
                               f"{str(card.get('outline') or '')[:40]}"}
        return {"ok": False, "summary": "细纲解析失败"}

    # —— 总纲（第一读者校验门：挑刺→定向修订→复审，最多两轮）——
    if kind == "gen_synopsis":
        text, err, _m = _llm(pr=prompt)
        if err and not text:
            return {"ok": False, "summary": f"总纲生成失败：{err}"}
        storage.update_novel(novel_uid, synopsis=text[:20000])
        named = auto_title(storage, novel_uid, prompt, cfg, scene,
                           should_stop=should_stop)
        gate = synopsis_gate(storage, novel_uid, prompt, cfg, scene,
                             should_stop=should_stop)
        final = (storage.get_novel(novel_uid) or {}).get("synopsis") or text
        head = f"书名已自动拟为《{named}》；" if named else ""
        return {"ok": True,
                "data": {"synopsis": final, "gate": gate.get("issues") or [],
                         "title": named},
                "summary": f"{head}总纲已写入（{len(final)} 字）；{gate['summary']}"}

    # —— 卷纲 + 细纲落位（写卷纲的三条路径共用一份落位实现）——
    if kind in ("gen_volumes",):
        data, err = _llm_json()
        if data is None:
            return {"ok": False, "summary": f"卷纲生成失败：{err}"}
        novel_row = storage.get_novel(novel_uid) or {}
        notes = []
        vols = data.get("volumes")
        if isinstance(vols, list) and vols:
            vols, note = nm.clamp_volumes(novel_row, vols)
            storage.update_novel(novel_uid, volumes=vols)
            notes.append(f"卷纲已写入（{len(vols)} 卷）"
                         + (f"；{note}" if note else ""))
        placed = place_plan_chapters(storage, novel_uid,
                                     data.get("chapters"), novel_row)
        if placed:
            notes.append(f"细纲落位 {len(placed)} 章")
        if not notes:
            return {"ok": False, "summary": "卷纲/细纲解析失败"}
        return {"ok": True,
                "data": {"volumes":
                         (storage.get_novel(novel_uid) or {}).get("volumes") or [],
                         "chapters": placed},
                "summary": "；".join(notes)}

    # —— 设定集（人物/世界观/伏笔）——
    if kind in ("gen_bible", "foreshadow_plan"):
        data, err = _llm_json()
        if data is None:
            if "timed out" in str(err) or "timeout" in str(err).lower():
                return {"ok": False, "summary": (
                    "设定生成超时（输出太长，服务端等不到完整 JSON）。"
                    "已自动抬高读超时；若仍失败，可在 设置→AI 调大「超时秒数」，"
                    "或拆成「先人物、再世界观」分批生成")}
            return {"ok": False, "summary": f"设定生成失败：{err}"}
        if kind == "foreshadow_plan":
            fo = data.get("foreshadows")
            if not isinstance(fo, list) or not fo:
                return {"ok": False, "summary": "伏笔规划解析失败"}
            applied = nm.ingest_bible_json(storage, novel_uid,
                                           {"foreshadows": fo})
            return {"ok": True, "data": applied,
                    "summary": f"伏笔账本已写入（{applied['foreshadow']} 条）"}
        if not (data.get("characters") or data.get("worlds")):
            return {"ok": False, "summary": "设定解析失败"}
        # 先落人物/世界观，再出伏笔——否则 foreshadow_plan 看不到名册
        fo = data.get("foreshadows")
        applied = nm.ingest_bible_json(
            storage, novel_uid,
            {k: v for k, v in data.items() if k != "foreshadows"})
        notes = [f"设定集：人物 {applied['character']} · "
                 f"世界观 {applied['world']} · 伏笔 {applied['foreshadow']}"]
        if applied.get("plotline") or applied.get("timeline"):
            notes[0] += (f" · 剧情线 {applied.get('plotline', 0)}"
                         f" · 时间线 {applied.get('timeline', 0)}")
        if not fo:
            t2, e2, _m2 = invoke(storage, novel_uid, None, "foreshadow_plan",
                                 cfg, scene, use_tools=False,
                                 should_stop=should_stop)
            if t2 and not e2:
                fd = nm.parse_json_block(t2) or {}
                fo = fd.get("foreshadows") or []
        if fo:
            ap2 = nm.ingest_bible_json(storage, novel_uid, {"foreshadows": fo})
            if ap2["foreshadow"]:
                notes.append(f"伏笔补录 {ap2['foreshadow']} 条")
            warn = nm.name_mismatch_note(storage, novel_uid, fo)
            if warn:
                notes.append(warn)
        # 完整性兜底：模型常漏「人物性别年龄 / 剧情线目标节拍 / 时间线跨度死线」，
        # 缺了立刻补一轮（只填空字段、不新增卡）——设定页签空着就是这里漏的
        miss = nm.bible_missing_fields(storage, novel_uid)
        # should_stop 是**钩子**不是旗子：`not should_stop` 对 callable 恒 False，
        # 真实调用链全都传 callable → 这个兜底从不执行（得调用一次问「停没停」）
        if miss["total"] and not (should_stop and should_stop()):
            t3, e3, _m3 = invoke(storage, novel_uid, None, "bible_fill",
                                 cfg, scene, use_tools=False,
                                 prompt=nm.bible_fill_todo(storage, novel_uid),
                                 should_stop=should_stop)
            d3 = nm.parse_json_block(t3) if (t3 and not e3) else None
            if d3:
                ap3 = nm.apply_bible_fill(storage, novel_uid, d3)
                if sum(ap3.values()):
                    notes.append(f"字段补全：人物 {ap3['character']} · "
                                 f"剧情线 {ap3['plotline']} · "
                                 f"时间线 {ap3['timeline']}")
        return {"ok": True, "data": applied, "summary": "；".join(notes)}

    # —— 设定补齐（只补已有卡缺的结构化字段：人物性别年龄 / 剧情线目标节拍 /
    #     时间线跨度死线）——生成向导与面板「AI 补全」共用这一条 ——
    if kind == "bible_fill":
        todo = nm.bible_fill_todo(storage, novel_uid)
        if "（无需补齐）" in todo:
            return {"ok": True, "data": {}, "summary": "设定字段已经齐了，无需补齐"}
        data, err = _llm_json(pr=todo)
        if data is None:
            return {"ok": False, "summary": f"设定补齐失败：{err}"}
        applied = nm.apply_bible_fill(storage, novel_uid, data)
        total = sum(applied.values())
        if not total:
            return {"ok": False,
                    "summary": "没有可合并的补齐结果（卡片名对不上或字段已齐），可重试"}
        return {"ok": True, "data": applied,
                "summary": f"已补齐：人物 {applied['character']} · "
                           f"剧情线 {applied['plotline']} · "
                           f"时间线 {applied['timeline']}"}

    # —— 结构复盘（活的大纲）：扩/缩判断 → 只动未写章；删章需 confirm ——
    if kind == "replan":
        data, err = _llm_json()
        if data is None:
            return {"ok": False, "summary": f"结构复盘失败：{err}"}
        return _apply_replan(storage, novel_uid, data,
                             confirm=bool(args.get("confirm")))

    # —— 全书审读（卷末复盘）：跨章一致性 → 报告落库（健康度/会话都读它）——
    if kind == "book_review":
        data, err = _llm_json()
        if data is None:
            return {"ok": False, "summary": f"全书审读失败：{err}"}
        issues = [m for m in (data.get("issues") or [])
                  if isinstance(m, dict) and (m.get("detail") or m.get("item"))]
        report = {"at": int(time.time()),
                  "ok": bool(data.get("ok")) and not issues,
                  "summary": str(data.get("summary") or "")[:500],
                  "issues": [{
                      "type": str(m.get("type") or "text")[:40],
                      "chapters": [int(x) for x in (m.get("chapters") or [])[:8]
                                   if str(x).strip().isdigit()]
                      if isinstance(m.get("chapters"), list) else [],
                      "detail": str(m.get("detail") or m.get("item") or "")[:500],
                      "evidence": str(m.get("evidence") or "")[:300],
                  } for m in issues[:50]]}
        storage.update_novel(novel_uid, book_review=report)
        if not issues:
            return {"ok": True, "data": report,
                    "summary": "全书审读通过："
                               + (report["summary"] or "未见跨章矛盾")}
        return {"ok": True, "data": report,
                "summary": f"全书审读发现 {len(issues)} 处跨章问题（报告已落库）："
                           + (report["summary"] or "")[:100]}

    # —— 评审（注意：失败绝不覆盖已有 issues；结论 + 匹配度一起落）——
    if kind == "review_chapter":
        ch = _resolve_chapter(storage, novel_uid, args.get("chapter_id"),
                              prompt)
        if not ch:
            return {"ok": False, "summary": "没有可评审的章节"}
        # findings：智能体人工发现的硬伤直接落库（不必再跑一次评审 LLM）
        findings = args.get("findings")
        if isinstance(findings, list) and findings:
            its = []
            for f in findings[:20]:
                if not isinstance(f, dict):
                    continue
                detail = str(f.get("detail") or f.get("item") or "").strip()
                if not detail:
                    continue
                its.append({
                    "type": str(f.get("type") or "text").strip() or "text",
                    "detail": detail[:500],
                    "quote": str(f.get("quote") or f.get("evidence")
                                 or "")[:300]})
            if its:
                score = _persist_review(storage, novel_uid, ch["id"], its)
                return {"ok": True, "chapter_id": ch["id"],
                        "data": {"issues": its, "match_score": score},
                        "summary": f"审查完成：已记录 {len(its)} 条问题"
                                   f"（含人工发现），匹配度 {score}%"
                                   "（详见右侧「审查」）"}
        r = _review_and_persist(storage, novel_uid, ch["id"], cfg, scene,
                                should_stop=should_stop, label="评审")
        return {"ok": r["ok"], "chapter_id": ch["id"],
                "data": {"issues": r.get("issues") or [],
                         "match_score": r.get("score")},
                "summary": r["summary"]}

    # —— 存档写回 ——
    if kind == "archive_chapter":
        ch = _resolve_chapter(storage, novel_uid, args.get("chapter_id"),
                              prompt)
        if not ch:
            return {"ok": False, "summary": "没有可存档的章节"}
        text, err, _m = _llm(ch["id"])
        if err and not text:
            return {"ok": False, "summary": f"存档失败：{err}"}
        data = nm.parse_json_block(text or "")
        if isinstance(data, dict) and data.get("summary"):
            applied = nm.apply_archive(storage, novel_uid, ch["id"], data)
            return {"ok": True, "chapter_id": ch["id"], "data": applied,
                    "summary": f"第{ch['id']}章已存档写回设定集"}
        return {"ok": False, "summary": "存档解析失败"}

    # —— 整章润色（只改措辞锁事实）——
    if kind == "polish_chapter":
        ch = _resolve_chapter(storage, novel_uid, args.get("chapter_id"),
                              prompt)
        if not ch:
            return {"ok": False, "summary": "没有可润色的章节"}
        if not (ch.get("body") or "").strip():
            return {"ok": False, "summary": f"第{ch['id']}章还是空的，先写正文"}
        text, err, _m = _llm(ch["id"])
        if err and not text:
            return {"ok": False, "summary": f"润色失败：{err}（已保留原正文）"}
        txt = norm_body(text)
        orig_body = ch.get("body") or ""
        if len(txt) < max(200, int(len(orig_body) * 0.5)):
            return {"ok": False,
                    "summary": "润色输出过短/异常，已保留原正文"}
        final, wrote = _guarded_overwrite(storage, ch["id"], txt, orig_body,
                                          rep=reporter)
        if not wrote:
            return {"ok": True, "chapter_id": ch["id"], "body": final,
                    "data": {"issues": [], "match_score": None},
                    "summary": f"第{ch['id']}章正文在生成期间被外部改动——"
                               "润色结果未覆盖（已保留现有版本）"}
        # 润色也是改正文：落定即终审，匹配度跟着终稿走
        rev = _review_and_persist(storage, novel_uid, ch["id"], cfg, scene,
                                  should_stop=should_stop)
        return {"ok": True, "chapter_id": ch["id"], "body": final,
                "data": {"issues": rev.get("issues") or [],
                         "match_score": rev.get("score")},
                "summary": f"第{ch['id']}章已润色（{len(final)} 字，只改措辞不改情节）"
                           "；" + rev["summary"]}

    # —— 最小修复（评审缺口 → 登记人物/登记伏笔/手术刀重写）——
    if kind == "fix_issue":
        return _fix_issue(storage, novel_uid, args, cfg, scene,
                          should_stop=should_stop)

    return {"ok": False, "summary": f"未知动作 {kind}"}


def _apply_replan(storage, novel_uid: str, data: dict,
                  confirm: bool = False) -> dict:
    """结构复盘结果落地：插章直接落（卷尾，带细纲卡）；删章需 confirm。

    安全底线：**只动没写正文的章节**——有正文的章是人工重写的范围，
    复盘碰都不许碰。deletes 不带 confirm 时只列出待确认清单。"""
    from .. import novels as nm
    from . import NOVEL_LENGTH_PRESETS

    rows = storage.list_chapters(novel_uid, with_body=False)
    by_id = {r["id"]: r for r in rows}
    novel_row = storage.get_novel(novel_uid) or {}
    lp = NOVEL_LENGTH_PRESETS.get(novel_row.get("length_type") or "long",
                                  NOVEL_LENGTH_PRESETS["long"])
    try:
        vmax = int(lp.get("vols_max") or 99)
    except (TypeError, ValueError):
        vmax = 99
    last_vol = rows[-1]["volume_idx"] if rows else 1

    created, deleted, pending, skipped = [], [], [], []
    for it in (data.get("inserts") or [])[:6]:
        if not isinstance(it, dict):
            continue
        try:
            vol = int(it.get("volume_idx") or 0)
        except (TypeError, ValueError):
            vol = 0
        vol = max(1, min(vmax, vol or last_vol))
        title = str(it.get("title") or "").strip()[:200] or "细纲待补"
        outline = str(it.get("outline") or "").strip()[:500]
        ch = storage.add_chapter(novel_uid, title=title, outline=outline,
                                 volume_idx=vol)
        card = it.get("card") if isinstance(it.get("card"), dict) else None
        if card:
            storage.update_chapter(ch["id"], card=card)
        created.append(f"《{title}》（卷{vol}）")
    for it in (data.get("deletes") or [])[:6]:
        if not isinstance(it, dict):
            continue
        try:
            cid = int(it.get("chapter_id") or 0)
        except (TypeError, ValueError):
            continue
        row = by_id.get(cid)
        if not row:
            continue
        if row.get("word_count") or 0:
            skipped.append(f"《{row.get('title') or cid}》已有正文，不删")
            continue
        reason = str(it.get("reason") or "").strip()[:120]
        if confirm:
            storage.delete_chapter(cid)
            deleted.append(f"《{row.get('title') or cid}》")
        else:
            pending.append(f"《{row.get('title') or cid}》"
                           + (f"（{reason}）" if reason else ""))
    note_bits = []
    vols_in = [v for v in (data.get("volume_updates") or [])
               if isinstance(v, dict)]
    if vols_in:
        cur = list(novel_row.get("volumes") or [])
        for u in vols_in:
            try:
                idx = int(u.get("idx") or 0)
            except (TypeError, ValueError):
                continue
            if idx < 1 or not str(u.get("summary") or "").strip():
                continue
            while len(cur) < idx:
                cur.append({"idx": len(cur) + 1, "title": "", "summary": ""})
            cur[idx - 1] = {**cur[idx - 1], "idx": idx,
                            "summary": str(u["summary"]).strip()[:2000]}
        if cur:
            cur, clamp_note = nm.clamp_volumes(novel_row, cur)
            storage.update_novel(novel_uid, volumes=cur)
            note_bits.append("卷纲已修订"
                             + (f"（{clamp_note}）" if clamp_note else ""))

    bits = []
    if created:
        bits.append("新增 " + "、".join(created))
    if deleted:
        bits.append("已删 " + "、".join(deleted))
    if pending:
        bits.append("待确认删除：" + "；".join(pending)
                    + "（确认后我再带 confirm 执行）")
    if skipped:
        bits.append("；".join(skipped))
    bits.extend(note_bits)
    if not bits:
        bits.append("结论：{0}——{1}".format(
            data.get("verdict") or "ok",
            data.get("reason") or "现状合适，无需调整"))
    return {"ok": True,
            "summary": "结构复盘：" + "；".join(bits),
            "data": {"verdict": data.get("verdict"),
                     "reason": data.get("reason"),
                     "created": created, "deleted": deleted,
                     "pending_confirm": pending, "skipped": skipped}}


def _fix_issue(storage, novel_uid: str, args: dict, cfg: dict, scene: dict,
               should_stop=None) -> dict:
    """fix_issue：让 LLM 给最小修复方案并直接落地（工具路径可闭环）。"""
    from .. import novels as nm
    from . import agent as na

    issue = args.get("issue")
    prompt = str(args.get("prompt") or
                 (json.dumps(issue, ensure_ascii=False) if issue else ""))[:2000]
    ch_id = args.get("chapter_id") or (issue or {}).get("chapter_id")
    ch = _resolve_chapter(storage, novel_uid, ch_id, prompt)
    text, err, _m = invoke(storage, novel_uid, ch["id"] if ch else None,
                           "fix_issue", cfg, scene, prompt=prompt,
                           use_tools=False, temperature=0.2,
                           should_stop=should_stop)
    if err and not text:
        return {"ok": False, "summary": f"修复方案生成失败：{err}"}
    data = nm.parse_json_block(text) or {}
    kind_fix = str(data.get("kind") or "")
    if kind_fix == "register_character":
        name = str(data.get("name") or "").strip()[:100]
        if not name:
            return {"ok": False, "summary": "修复方案缺少人物名"}
        card = na._find_character(storage, novel_uid, name)
        if card:
            return {"ok": True, "summary": f"「{name}」已在名册中，无需登记"}
        storage.add_bible(novel_uid, "character", name,
                          str(data.get("desc") or "")[:2000], {})
        return {"ok": True, "summary": f"已登记新人物「{name}」"}
    if kind_fix == "register_foreshadow":
        name = str(data.get("name") or "").strip()[:100]
        if not name:
            return {"ok": False, "summary": "修复方案缺少伏笔名"}
        applied = nm.ingest_bible_json(storage, novel_uid,
                                       {"foreshadows": [{
                                           "name": name,
                                           "content": data.get("content") or "",
                                           "strength": data.get("strength") or 4,
                                       }]})
        return {"ok": True,
                "summary": f"已登记伏笔「{name}」（{applied['foreshadow']} 条）"}
    if kind_fix == "rewrite" and ch:
        original = str(data.get("original") or "")
        repl = str(data.get("text") or "")
        body = ch.get("body") or ""
        if not original or body.count(original) != 1:
            return {"ok": False,
                    "summary": "修复段落在正文中非唯一命中，未改动（请人工修）"}
        ctx = na.ToolContext(storage=storage, novel_uid=novel_uid,
                             chapter_id=ch["id"], run_id="flow-fix",
                             cfg=cfg)
        import uuid
        tc = {"id": f"s-{uuid.uuid4().hex[:16]}",
              "function": {"name": "edit_text",
                           "arguments": json.dumps(
                               {"chapter_id": ch["id"], "old": original,
                                "new": repl}, ensure_ascii=False)}}
        r = na.dispatch(ctx, tc, {}, {})
        if r.get("ok"):
            return {"ok": True, "chapter_id": ch["id"],
                    "summary": f"第{ch['id']}章修复段落已替换"}
        return {"ok": False, "summary": f"修复失败：{r.get('error') or '未知错误'}"}
    return {"ok": True,
            "summary": f"该问题暂不适用自动修复：{data.get('reason') or '请人工处理'}"}


# ---------- 单章完整闭环：批量一章与 generate_chapter 工具共用 ----------

def run_chapter_flow(storage, novel_uid: str, chapter_id: int, cfg: dict,
                     scene=None, *, reporter=None, auto_review: bool = True,
                     prompt: str = "", revise: bool = False) -> dict:
    """细纲质检 → 正文 → 评审修稿循环 → 润色 → 存档 → 评审结论落库。

    返回 {"ok", "body", "issues", "verdict", "stopped", "error"}。
    结论落库必须在存档之后（写 body 会清 issues，见 storage 的三态语义）。
    """
    from .. import novels as nm
    from . import agent as novels_agent

    scene = _scene(storage, scene)
    rep = reporter or FlowReporter()
    out = {"ok": True, "body": "", "issues": [], "verdict": None,
           "stopped": False, "error": None}

    _PHASE = {"chapter_card": "细纲", "archive": "存档",
              "review": "审查", "chapter_summary": "摘要",
              "verify_chapter": "评审", "polish_chapter": "润色",
              "gen_chapter": "正文"}

    def _call(action, temperature=None, pr="", revise=False, label=None):
        name = label or _PHASE.get(action, action)
        rep.phase(name)
        text, err, meta = invoke(
            storage, novel_uid, chapter_id, action, cfg, scene,
            prompt=pr, revise=revise, temperature=temperature,
            on_event=lambda ev: rep.live(
                name, reasoning=f"工具 {ev.get('name')} {ev.get('args_brief')}"[:400]),
            # 工具循环路径的产出走 on_content（on_delta 在该路径不生效），
            # 不接上的话进度泡要憋到终稿才动
            on_content=lambda t: rep.live(name, text=(t or "")[-1600:]),
            should_stop=rep.stopped)
        if err and not text:
            raise RuntimeError(f"{action} 失败：{err}")
        rep.done_msg(name, text)
        return text, (meta or {}).get("tool_out") or {}

    # ① 章节卡质检：缺项（章纲/冲突/人物）先自动补全再开写
    if rep.stopped():
        out["stopped"] = True
        return out
    ch = storage.get_chapter(chapter_id)
    rep.phase("细纲")
    gaps = nm.card_gaps(ch.get("card") or {}, str(ch.get("outline") or ""))
    if gaps:
        hint = ""
        for attempt in range(2):
            if rep.stopped():
                out["stopped"] = True
                return out
            card_txt, _ = _call("chapter_card", 0.6, pr=hint)
            card = nm.parse_json_block(card_txt)
            if not isinstance(card, dict) or not card.get("characters"):
                hint = "上次输出不是有效章节卡 JSON，请严格只输出一个 JSON 对象。"
                continue
            got = nm.card_gaps(card, str(ch.get("outline") or ""))
            if not got or attempt:
                # 首次合格或重试后仍缺项（放行，别卡死批量）
                storage.update_chapter(
                    chapter_id,
                    title=str(card.get("title") or ch["title"])[:200],
                    outline=str(card.get("outline") or ch["outline"])[:500],
                    card=card)
                break
            hint = (f"上次细纲缺项：{'、'.join(got)}。"
                    "请在 JSON 中补全这些字段后重新输出。")
        ch = storage.get_chapter(chapter_id)   # 正文/自检用最新卡
    # ①b 填坑排期：未收伏笔补进本章/后续空章细纲
    nm.schedule_foreshadow_pays(storage, novel_uid, prefer_chapter_id=chapter_id)

    # ② 正文
    def gen_body(pr="", rev=False):
        rep.phase("修正" if rev else "正文")
        box = {"text": ""}
        # 边生成边落库（2.5 秒一拍）：正文在库里一点点长出来，页面跟写轮询
        # 就能看到字在长，而不是憋到整章写完才一次性出现。
        # 若有别的写入者（工具）动过正文就收手，别用草稿盖住它；
        # 收尾那次 update_chapter 也要过同一道闸（见下面的终稿保护）。
        live = {"t": 0.0, "mine": None, "stashed": False}
        start_body = (storage.get_chapter(chapter_id) or {}).get("body") or ""

        def _mine():
            """并发闸的比对基准：本链路最后写进库的值；一次没写过就是生成前现稿
            （快生成/短正文从不触发 live_write，也要有基准才拦得住并发保存）。"""
            return live["mine"] if live["mine"] is not None else start_body

        def stash_prev_once():
            """覆盖前把「生成前的正文」留一份 body_prev（一次生成只留一份）。

            生成中每 2.5s 就会写一次库：崩溃/强退/误覆盖后 body 可能只是半章，
            有 body_prev 才能一键还原。"""
            if live["stashed"] or not start_body.strip():
                return
            storage.update_chapter(chapter_id, body_prev=start_body)
            live["stashed"] = True

        def live_write(text):
            t = (text or "").strip()
            if len(t) < 200 or (t[:1] in "{[" and t[-1:] in "}]"):
                return                      # 太短 / 像 JSON（结构化产物）不落正文
            now = time.monotonic()
            if now - live["t"] < 2.5:
                return
            cur = (storage.get_chapter(chapter_id) or {}).get("body") or ""
            if live["mine"] is not None and cur != live["mine"]:
                return                      # 工具改过正文，别盖
            body = norm_body(text)
            if body == (live["mine"] or ""):
                return
            stash_prev_once()
            storage.update_chapter(chapter_id, body=body)
            live["t"] = now
            live["mine"] = body

        def on_delta(text, _reasoning):
            box["text"] = text
            rep.live("修正" if rev else "正文", text=(text or "")[-1600:],
                     reasoning=(_reasoning or "")[-1400:])
            live_write(text)

        def on_content(t):
            rep.live("修正" if rev else "正文", text=(t or "")[-1600:])
            live_write(t)

        text, err, meta = invoke(
            storage, novel_uid, chapter_id, "gen_chapter", cfg, scene,
            prompt=pr, revise=rev,
            on_event=lambda ev: rep.live(
                "修正" if rev else "正文",
                reasoning=f"工具 {ev.get('name')} {ev.get('args_brief')}"[:400]),
            on_delta=on_delta,
            on_content=on_content,
            should_stop=rep.stopped)
        tool_out = meta.get("tool_out") or {}
        body_writes = int(tool_out.get("body_writes") or 0)
        body_text = (text or (box["text"] if not tool_out else "") or "").strip()
        if not body_text:
            raise RuntimeError(f"正文生成失败：{err or 'LLM 返回为空'}")
        rep.done_msg("修正" if rev else "正文", body_text)
        body_text = re.sub(r"(?<!\n)\n(?!\n)", "\n\n", body_text)
        # 撞输出上限被截断：半章绝不静默当完整稿落库——先把已有部分落库
        # （续写要看得见现稿），再自动要一次「只接着写」；仍不完整就报成
        # issue 让人看见，而不是让用户读到断在半句的章节。
        if meta.get("truncated"):
            log.warning("正文被输出上限截断（finish_reason=length，%d 字），"
                        "自动续写补全", len(body_text))
            rep.phase("补全截断正文")
            stash_prev_once()
            # 半稿落库也过并发闸；written 是 strip 元尾巴后的值，live["mine"]
            # 与续写基底都用**同一个**值（记两套值会让终稿闸恒不相等 →
            # _continue_truncated 拼好的续稿被丢掉，带【本章存档…】尾巴时必现）
            written, wrote = _guarded_overwrite(
                storage, chapter_id, body_text, _mine(), rep=rep)
            if not wrote:
                return written      # 生成期间被外部改动：半稿与续写都不盖
            live["mine"] = written
            merged, complete = _continue_truncated(
                storage, novel_uid, chapter_id, cfg, scene, written, rep)
            body_text = merged
            if complete:
                log.info("截断补全成功：%d 字", len(body_text))
            else:
                log.warning("截断补全后仍不完整，记 issue")
                rep.issue({
                    "type": "truncated",
                    "detail": "正文被输出上限截断，自动续写仍不完整——"
                              "建议到「设置 → 小说 AI」调大 Max Tokens 后重写本章",
                    "evidence": body_text[-120:]})
        if body_writes and len(body_text) < 400:
            log.info("正文：工具已改 %d 处，跳过短终稿覆盖（%d 字）",
                     body_writes, len(body_text))
            return body_text
        # 终稿保护（统一走 _guarded_overwrite）：生成期间若正文被「别人」改过
        # （用户保存、别的任务、工具手术刀），不用这次的终稿盖掉它——live 写入
        # 早有这道闸，定稿不能没有。stash 放在写前：留「生成前的正文」是写盘
        # 前的安全动作，被闸拦下时留着也无害（还能拿来回滚误编辑）。
        stash_prev_once()
        final, _wrote = _guarded_overwrite(
            storage, chapter_id, body_text, _mine(), rep=rep)
        return final

    if rep.stopped():
        out["stopped"] = True
        return out
    body_text = gen_body(pr=prompt, rev=revise)
    out["body"] = body_text

    # ②b 写手→评审→修稿循环
    loop_rounds = _scene_loop_rounds(scene)

    review_box: dict = {}      # 评审原始输出（解析失败时给人看）
    degraded: list = []        # 评审/存档降级的痕迹（收尾统一落章节 + 面板）

    def critic_verdict(label=None):
        raw_v = _call("verify_chapter", 0.2, label=label)[0]
        review_box["raw"] = raw_v or ""
        v = nm.parse_json_block(raw_v)
        if not isinstance(v, dict):
            return None
        qc = novels_agent.quality_checks(storage, novel_uid, chapter_id)
        if qc.get("issues"):
            v["misses"] = list(v.get("misses") or []) + qc["issues"]
            v["ok"] = False
        return v

    def valid_misses(v):
        return [m for m in (v.get("misses") or [])
                if isinstance(m, dict)
                and (m.get("detail") or m.get("item"))
                and m.get("evidence")]

    last_verdict = None
    rep.phase("评审")
    for round_i in range(loop_rounds):
        if rep.stopped():
            out["stopped"] = True
            break
        verdict = critic_verdict()
        log.info("评审轮次 %d/%d verdict=%s 缺口=%d",
                 round_i + 1, loop_rounds,
                 "ok" if (verdict or {}).get("ok") else
                 ("解析失败" if verdict is None else "miss"),
                 len(valid_misses(verdict or {})))
        if verdict is None:
            break   # 解析不了：别死磕，放行
        last_verdict = verdict
        misses = valid_misses(verdict)
        # 放行口径：只剩小问题（伏笔小缺口/语病/套话）就直接过——
        # 用户要的是"剧情连贯、没有大影响就放行"，不该卡在细枝末节上；
        # 套话由后面的「润色（去 AI 味）」那一拍收拾。
        blocking = nm.blocking_issues(misses)
        if verdict.get("ok") or not blocking:
            if misses and not verdict.get("ok"):
                out["passed_lenient"] = True
                log.info("评审只剩 %d 处小问题，按放行口径通过（无拦放行项）",
                         len(misses))
            break
        if round_i >= loop_rounds - 1:
            out["passed_lenient"] = True
            break   # 轮次用尽：放行（结论在循环外落库）
        fix = ("上一版正文未通过评审，基于【上一版正文】定向修正，"
               "逐条修复以下缺口，其余情节保持连贯：\n" + "\n".join(
                   f"{i + 1}. [{m.get('type') or 'outline'}] "
                   f"{str(m.get('item') or '')}——{str(m.get('detail') or '')}\n"
                   f"   证据：{str(m.get('evidence') or '')[:200]}"
                   for i, m in enumerate(misses[:8])))
        body_text = gen_body(pr=fix, rev=True)
        out["body"] = body_text

    # ②c 过检后自动润色（只改措辞锁死事实；输出过短/异常则丢弃）
    polished_applied = False
    if bool(scene.get("auto_polish", True)) and not rep.stopped():
        rep.phase("润色")
        cur_body = (storage.get_chapter(chapter_id) or {}).get("body") or ""
        orig_len = len(cur_body)
        try:
            polished, _ = _call("polish_chapter", 0.4)
        except Exception:   # noqa: BLE001 - 润色是锦上添花，绝不许砸锅
            polished = ""
        txt = re.sub(r"(?<!\n)\n(?!\n)", "\n\n", (polished or "").strip())
        if len(txt) >= max(200, int(orig_len * 0.5)):
            # 润色拍也要过并发闸：基线＝润色开始时的现稿（=polish 的输入版本）
            final, wrote = _guarded_overwrite(
                storage, chapter_id, txt, cur_body, rep=rep)
            if wrote:
                out["body"] = final
                polished_applied = True

    # ②d 终审：润色改过正文 → 对终稿再审一遍（只审不改）。
    # 审查结论必须对应最终文本；终审发现的缺口落「审查」页签待人工处理
    if polished_applied and not rep.stopped():
        try:
            final_v = critic_verdict(label="终审")
            if final_v is not None:
                last_verdict = final_v
        except RuntimeError as e:
            out["error"] = str(e)
    out["verdict"] = last_verdict

    # ③ 存档（解析失败兜底补章摘要，摘要链不断）
    if rep.stopped():
        out["stopped"] = True
        return out
    rep.phase("存档")
    try:
        archive_txt, _ = _call("archive", 0.2)
        data = nm.parse_json_block(archive_txt)
        if isinstance(data, dict) and data.get("summary"):
            nm.apply_archive(storage, novel_uid, chapter_id, data)
        else:
            # 存档 JSON 不可解析/缺 summary：只能退化成写摘要——**没有归档记录**。
            # 以前这里完全静默，用户看到的就是「批量生成之后没有归档」（真实反馈）。
            summary_txt, _ = _call("chapter_summary", 0.3)
            storage.update_chapter(chapter_id, summary=summary_txt[:2000])
            degraded.append({"type": "archive_unparsed",
                             "detail": "存档没有返回可解析数据（缺 summary），已退化为"
                                       "只写摘要——本章没有归档记录，可重跑一次存档",
                             "quote": str(archive_txt or "")[:120]})
            log.warning("存档结论解析失败，退化为只写摘要 chapter=%s raw=%r",
                        chapter_id, str(archive_txt or "")[:60])
            out["archive_unparsed"] = True
    except RuntimeError as e:
        out["error"] = str(e)

    # ④ 评审结论落库（写 body 会清 issues，必须在存档之后）；
    # auto_review=False 则只生成不落结论
    if auto_review and last_verdict is not None and not rep.stopped():
        its = [{"type": m.get("type") or "text",
                "detail": str(m.get("detail") or m.get("item") or ""),
                "quote": str(m.get("evidence") or "")}
               for m in valid_misses(last_verdict)]
        out["match_score"] = _persist_review(storage, novel_uid, chapter_id,
                                             its)
        out["issues"] = its
        for it in its:
            rep.issue(it)
    elif auto_review and last_verdict is None and not rep.stopped():
        # 评审没给出可解析结论：**不许静默**，但也不能让"整章写完没有匹配度"。
        # 用零 LLM 的确定性检查（套话黑名单 + 细纲缺项）算一个真实的分落库，
        # 同时记一条 review_unparsed 让人知道这次评审降级了、可重跑审查。
        raw = str(review_box.get("raw") or "")[:120]
        ch_now = storage.get_chapter(chapter_id) or {}
        card_now = dict(ch_now.get("card") or {})
        det = nm.scan_ai_cliches(ch_now.get("body") or "")
        gaps = nm.card_gaps(card_now, str(ch_now.get("outline") or ""))
        det += [{"item": f"细纲缺项：{g}", "type": "card_mismatch",
                 "detail": f"细纲缺少「{g}」，无法逐条核对落实",
                 "evidence": ""} for g in gaps]
        try:
            score = _persist_review(storage, novel_uid, chapter_id, det)
            out["match_score"] = score
            out["review_fallback_score"] = score
        except Exception:   # noqa: BLE001 - 兜底算分失败不挡结果
            score = None
            log.warning("评审降级兜底算分失败 chapter=%s", chapter_id)
        degraded.append({"type": "review_unparsed",
                         "detail": "评审没有返回可解析的结论（JSON 解析失败），"
                                   + (f"已按确定性检查给出匹配度 {score}%"
                                      if score is not None else "本章未生成匹配度")
                                   + "；如需更准的分可重跑一次审查",
                         "quote": raw})
        log.warning("评审结论解析失败，已用确定性检查兜底算分 chapter=%s score=%s",
                    chapter_id, score)
        out["review_unparsed"] = True

    # 降级痕迹落库：必须在这里写（写 body 会清 issues，收尾之后才安全），
    # 只落到面板等于没落——用户是在章节的「审查」里找它的
    if degraded and not rep.stopped():
        try:
            cur_its = (storage.get_chapter(chapter_id) or {}).get("issues") or []
            storage.update_chapter(chapter_id, issues=list(cur_its) + degraded)
        except Exception:   # noqa: BLE001 - 落痕失败不挡结果
            log.exception("降级痕迹落库失败 chapter=%s", chapter_id)
        for it in degraded:
            rep.issue(it)
    return out


def _scene_loop_rounds(scene) -> int:
    """写手→评审→修稿循环上限（含首轮评审），钳 1-10，默认 3。"""
    try:
        n = int((scene or {}).get("loop_rounds") or 3)
    except (TypeError, ValueError):
        n = 3
    return max(1, min(10, n))
