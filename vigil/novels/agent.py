"""小说工具调用智能体：TOOL_REGISTRY + 角色内工具循环 + 写审计。

设计要点（见 .mimocode/plans/1791508849386-brave-engine.md）：
- 工具循环内嵌于单次 AI 动作执行（api_novels 的生成线程内），不新增状态机；
- 静态给索引与约束（build_messages），工具给细节与证据——描述里写清何时用/何时不用；
- 写工具 handler 自行取 before/写后 ctx.audit 落 novel_tool_writes，
  幂等键 = tool_call_id（断点/重放不重复写），按 run 可整体回滚；
- 预算硬闸：每角色 run 调用上限 + 结果截断 + 同类失败熔断；缓存命中不计费。
"""
from __future__ import annotations

import hashlib
import json
import logging
import time
from dataclasses import dataclass, field

from ..settings_contract import int_limit

log = logging.getLogger("vigil.novel_agent")

# 角色 → 单次 run 的工具调用上限（每章总闸由调用方预算再收一层）
DEFAULT_BUDGET = {"planner": 6, "writer": 8, "critic": 12,
                  "archivist": 6, "researcher": 10, "session": 12}
MAX_TURNS = 6                 # 工具轮次（含最后一轮产出）
RESULT_CHARS = 8000           # 单条工具结果截断（模型上下文 1M，放宽给足证据）
THINK_CHARS = 6000            # 单轮思考的展示截断（按轮分段，前端时间线用）
PREVIEW_CHARS = 200           # 事件预览长度
FAIL_CIRCUIT = 3              # 同工具连续失败熔断


def limit_of(scene, key: str, default: int) -> int:
    """场景设置里的一个智能体上限；**0 / 缺省 = 用 default（内置值）**。

    薄委托到 `settings_contract.int_limit`（全仓同一份口径，自动化 AI 也用它）：
    默认行为必须和没有这个设置时一模一样，用户想放开或收紧再填数字
    （设置页 → 小说 AI）。
    """
    return int_limit(scene, key, default)


def scene_limits(scene, *, turns: int = MAX_TURNS) -> dict:
    """run_tool_loop 的两个上限参数：每回合工具调用次数 + 工具轮次。

    tool_calls 设了就覆盖各角色默认预算（规划 6 / 写手 8 / 评审 12…），
    tool_turns 设了就覆盖 max_turns（写章 6、会话 10）。"""
    calls = limit_of(scene, "tool_calls", 0)
    return {"max_calls": calls or None,
            "max_turns": limit_of(scene, "tool_turns", turns)}

# 人物命运级变更：工具拒绝直接写，返回提案要求人工确认（HITL）。
# 「死」单字也拦（撞死/病死/战死都算），但先把「死守/死磕」这类固定搭配
# 剥掉再匹配——误伤太多人工确认就成了噪音。「消失/退出」误伤面太大
# （消失在门口/退出房间），不再算命运级，退场/身亡这类明确词才拦。
_FATE_KEYS = ("死", "杀死", "杀了", "牺牲", "重伤", "残废", "断绝", "决裂",
              "退场", "身亡", "去世", "自尽", "殉", "毙", "没命")
_FATE_BENIGN = ("死守", "死撑", "死磕", "死盯", "死寂", "誓死", "宁死",
                "死不", "死心", "死地", "死角", "死机", "死气", "死板",
                "死样", "拼死", "抵死", "死党", "死结", "死局", "死路")


def _is_fate_change(state: str) -> bool:
    """状态文本是否涉及命运级变更（去误伤后再匹配）。"""
    s = str(state or "")
    for b in _FATE_BENIGN:
        s = s.replace(b, "")
    return any(k in s for k in _FATE_KEYS)

# 正文手术刀：直接改 novel_chapters.body，审计 target_kind="body"。
# cheap=True 表示不计入工具预算（本地字符串运算，可一轮连改多处）。
BODY_EDIT_TOOLS = frozenset(
    {"edit_text", "insert_text", "delete_text", "set_body", "revise_passage"})

# 会话动作 kind（在 novels_session._do_action 执行，不是 function tool）。
# 模型偶尔把它们当工具调用，dispatch 时给出可执行纠错提示。
_SESSION_ACTION_KINDS = frozenset({
    "write_chapter", "revise_chapter", "continue_chapter", "plan_chapter",
    "gen_synopsis", "gen_volumes", "gen_bible", "review_chapter",
    "archive_chapter", "set_synopsis", "set_volumes", "search", "replan",
    "start_run", "stop_run", "book_review", "note_preference",
    "edit_chapter", "insert_text", "delete_text", "revise_passage",
})

# 框架搭建的四个大件（工具名 / 会话动作名 → 阶段）：工具层与动作层共用一张闸，
# 一回合只推进一个阶段，做完停下给用户过目——用户抱怨过「一口气跑完没停顿」。
# apply_action {kind:…} 也查这张表，堵住绕闸的小路。
FRAMEWORK_STAGES = {
    "gen_synopsis": "总纲", "set_synopsis": "总纲",
    "gen_bible": "设定",
    "plan_foreshadows": "伏笔", "foreshadow_plan": "伏笔",
    "replace_foreshadows": "伏笔",
    "gen_volumes": "卷纲与细纲", "set_volumes": "卷纲与细纲",
    "set_volume": "卷纲与细纲",
}


# ---------- 注册表 ----------

@dataclass
class Tool:
    name: str
    description: str
    parameters: dict                      # JSON Schema（object）
    roles: frozenset                      # 可见角色
    handler: object                       # handler(ctx, **args) -> dict
    is_write: bool = False
    cheap: bool = False                   # 不耗 calls 预算（手术刀等本地运算）


TOOL_REGISTRY: dict[str, Tool] = {}


def tool(name: str, description: str, parameters: dict,
         roles=("writer", "critic", "planner", "archivist", "researcher"),
         is_write: bool = False, cheap: bool = False):
    def deco(fn):
        TOOL_REGISTRY[name] = Tool(
            name=name, description=description, parameters=parameters,
            roles=frozenset(roles), handler=fn, is_write=is_write,
            cheap=cheap)
        return fn
    return deco


def visible_tools_schema(role: str) -> list[dict]:
    """角色可见工具 → OpenAI function calling 格式。

    session（会话智能体）是「全权作者」：可见全部工具（查证 + 手术刀 +
    生成类 heavy 工具 + 记忆/计划）。管线角色只看自己那层——writer/critic
    看不到 generate_chapter 等 heavy 工具，避免工具循环里再开生成循环。"""
    out = []
    for t in TOOL_REGISTRY.values():
        if role in t.roles or role == "session":
            out.append({"type": "function", "function": {
                "name": t.name, "description": t.description,
                "parameters": t.parameters}})
    return out


# ---------- 运行时 ----------

@dataclass
class ToolContext:
    storage: object
    novel_uid: str
    chapter_id: int = 0
    run_id: str = ""
    current_call_id: str = ""
    cfg: dict = field(default_factory=dict)   # revise_passage 等需调 LLM 的写工具
    events: list = field(default_factory=list)
    stages_used: set = field(default_factory=set)  # 本回合已推进的框架阶段
    stages_open: bool = False                      # 用户要一口气做完：不设闸
    # 每回合最多推进几个框架阶段（设置页可调，默认 1 = 逐步审稿）
    stage_quota: int = 1
    # 停止钩子：run_tool_loop 注入，heavy 工具（写整章/审读）把它转成
    # FlowReporter.stopped()，否则点了停止也要等整章闭环（6-10 次调用）跑完
    should_stop: object = None
    # 讨论模式（只聊不落盘）：True 时写入类工具一律拦下（dispatch 里硬闸），
    # 只允许查证类工具——用户只想聊剧情时，不该聊着聊着稿子被改了
    read_only: bool = False

    def audit(self, tool_name: str, target_kind: str, target_id,
              before, after, *, chapter_id: int | None = None) -> None:
        """落写审计。chapter_id 覆盖：正文可能改的是非 ctx.chapter_id 的章。"""
        try:
            self.storage.add_tool_write(
                self.novel_uid, self.current_call_id or "", tool_name,
                target_kind=target_kind, target_id=str(target_id or ""),
                before_json=json.dumps(before, ensure_ascii=False)
                if before is not None else "",
                after_json=json.dumps(after, ensure_ascii=False)
                if after is not None else "",
                chapter_id=self.chapter_id if chapter_id is None
                else int(chapter_id or 0),
                run_id=self.run_id)
        except Exception:   # noqa: BLE001 - 审计失败不打断生成
            log.exception("工具写审计落库失败（%s）", tool_name)


def _parse_args(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        d = json.loads(raw or "{}")
        return d if isinstance(d, dict) else {}
    except ValueError:
        return {}


def _cache_key(name: str, args: dict) -> str:
    blob = json.dumps(args, sort_keys=True, ensure_ascii=False)
    return name + ":" + hashlib.sha1(blob.encode("utf-8")).hexdigest()


def stage_allowed(ctx, stage: str) -> bool:
    """框架阶段闸：本回合还能不能再推进这个阶段（True = 放行）。

    一回合最多推进 `ctx.stage_quota` 个**不同**阶段（默认 1：做完总纲就停下来
    给用户过目）；同一阶段的重复调用永远放行（继续落章节、补卡都算），
    用户说「一口气做完」（`stages_open`）则完全不设闸。
    想一次搭完骨架 → 设置页「每回合阶段数」调大，或让用户说那句话。
    """
    if not stage or getattr(ctx, "stages_open", False):
        return True
    if stage in (getattr(ctx, "stages_used", None) or ()):
        return True
    try:
        quota = int(getattr(ctx, "stage_quota", 1) or 1)
    except (TypeError, ValueError):
        quota = 1
    return len(getattr(ctx, "stages_used", ()) or ()) < max(1, quota)


# 讨论模式（只聊不落盘）下仍然放行的查证类工具；其余全是写入类，一律拦。
# 新增工具时想清楚：它会改内容吗？会 → 别加进这个表。
_READ_ONLY_TOOLS = frozenset({
    "get_character", "get_world_rules", "get_foreshadows", "get_timeline",
    "get_plotline", "list_chapters", "get_chapter_summary", "get_chapter_text",
    "full_text_search", "get_open_issues", "get_note", "plan_list",
    "get_book_state", "run_quality_checks", "web_search",
})


def dispatch(ctx: ToolContext, tc: dict, cache: dict,
             failures: dict) -> dict:
    """执行一次 tool_call：解析参数→缓存→幂等→handler，全程不抛。"""
    fn = tc.get("function") or {}
    name = str(fn.get("name") or "")
    tool_def = TOOL_REGISTRY.get(name)
    if tool_def is None:
        # 会话模型常把 actions 的 kind（gen_bible/write_chapter…）误当工具调用
        action_hint = ""
        if name in _SESSION_ACTION_KINDS:
            action_hint = ("——这是动作名：请改用 apply_action 工具执行"
                           "（apply_action {\"kind\":\"...\"}），"
                           "或写进最终 JSON 的 \"actions\":[{\"kind\":\"...\"}]")
        return {"ok": False, "error": f"未知工具 {name}{action_hint}"}
    # 讨论模式硬闸：只聊不落盘——写入类工具一律拦下（不靠提示词自律）
    if getattr(ctx, "read_only", False) and name not in _READ_ONLY_TOOLS:
        return {"ok": False, "error":
                f"讨论模式：本次只讨论、不落盘，「{name}」是写入类工具，已拦下。"
                "先把方案聊定；要执行改动请关掉「讨论」开关再发。"}
    # 框架分阶段闸：一回合推进 stage_quota 个大件，做完停下给用户过目
    stage = FRAMEWORK_STAGES.get(name)
    if name == "apply_action":
        stage = FRAMEWORK_STAGES.get(
            str(_parse_args(fn.get("arguments")).get("kind") or ""), stage)
    if stage and not stage_allowed(ctx, stage):
        done = "、".join(sorted(ctx.stages_used))
        return {"ok": False, "deferred": True,
                "error": (f"框架分阶段推进：本回合已经做了【{done}】，"
                          f"【{stage}】请留到下一回合——先把做完的给用户过目，"
                          "问「继续进入下一阶段？」，用户说继续再做"
                          "（要一次做完：让用户说「一口气做完」，"
                          "或把「设置 → 小说 AI → 每回合阶段数」调大）")}
    if stage:
        ctx.stages_used.add(stage)
    args = _parse_args(fn.get("arguments"))
    if failures.get(name, 0) >= FAIL_CIRCUIT:
        return {"ok": False, "error": f"{name} 连续失败已禁用（本轮）"}
    key = _cache_key(name, args)
    if key in cache:
        return {**cache[key], "cached": True}
    # 写工具幂等：同 tool_call_id 已应用过（断点重放）直接返回
    tcid = str(tc.get("id") or "")
    if tool_def.is_write and tcid:
        prev = ctx.storage.get_tool_write(tcid)
        if prev:
            return {"ok": True, "duplicate": True,
                    "target_kind": prev.get("target_kind"),
                    "target_id": prev.get("target_id")}
    try:
        t0 = time.monotonic()
        ctx.current_call_id = tcid
        result = tool_def.handler(ctx, **args)
    except TypeError as e:
        result = {"ok": False, "error": f"参数错误：{e}"}
    except Exception as e:   # noqa: BLE001 - 工具异常不炸生成
        log.exception("工具执行失败 %s", name)
        result = {"ok": False, "error": f"工具执行失败：{e}"}
    if not isinstance(result, dict):
        result = {"ok": True, "data": str(result)[:RESULT_CHARS]}
    if result.get("ok"):
        failures[name] = 0
        if not tool_def.is_write:
            cache[key] = result
    else:
        failures[name] = failures.get(name, 0) + 1
    log.info("工具 %s args=%s → ok=%s%s 耗时%.0fms%s",
             name, json.dumps(args, ensure_ascii=False)[:200],
             bool(result.get("ok")), " cached" if result.get("cached") else "",
             (time.monotonic() - t0) * 1000,
             "" if result.get("ok") else f" err={str(result.get('error') or '')[:120]}")
    return result


def run_tool_loop(ctx: ToolContext, role: str, messages: list, cfg: dict,
                  *, temperature=None, max_tokens=None, max_calls=None,
                  max_turns: int = MAX_TURNS, on_event=None,
                  on_progress=None, on_content=None, should_stop=None,
                  on_think=None, on_activity=None,
                  llm_meta: dict | None = None) -> dict:
    """角色内工具循环：LLM→tool_calls→dispatch→回填→…→产出正文。

    返回 {"text", "events", "calls", "body_writes", "degraded", "error",
    "reasoning", "thinking"}。body_writes = 本轮成功落库的正文手术刀次数
    （调用方据此判断是否还要用最终文本覆盖 body）。cheap 工具不占 calls 预算。
    on_event(ev) 每次工具调用触发（ev 带 turn 轮次）；on_progress(reasoning)
    每轮 LLM 返回后触发（兼容旧接口）；on_content(text) 终稿逐块实时推送；
    on_think(turn, 累计思考) 思考逐块实时推送——思考是流出来的，别让界面像卡死；
    on_activity({"kind":"think"|"tool", ...}) 每轮开始/每次工具执行前触发，
    供界面显示「正在做什么」。tools 不可用/角色无工具时退化为单次 llm_call。"""
    from .. import reports

    schemas = visible_tools_schema(role)
    if not schemas:
        text, err = reports.llm_call(messages, cfg, temperature=temperature,
                                     max_tokens=max_tokens)
        return {"text": text or "", "events": [], "calls": 0, "body_writes": 0,
                "degraded": False, "error": err, "reasoning": "",
                "thinking": []}

    budget = int(max_calls if max_calls is not None
                 else DEFAULT_BUDGET.get(role, 8))
    log.info("工具循环开始 role=%s 工具=[%s] 预算=%d 轮次≤%d",
             role, ",".join((s.get("function") or {}).get("name") or "?"
                            for s in schemas), budget, max_turns)
    # 把停止钩子交给工具：heavy 工具（写整章/审读）要么转成 reporter、
    # 要么自己查，否则「点停止」只在轮次边界生效，整章闭环照跑
    ctx.should_stop = should_stop
    msgs = list(messages)
    events: list[dict] = []
    cache: dict = {}
    failures: dict = {}
    think_parts: list[str] = []
    think_rounds: list[dict] = []
    calls = 0
    body_writes = 0
    degraded = False

    def _emit(ev: dict) -> None:
        events.append(ev)
        if on_event:
            try:
                on_event(ev)
            except Exception:   # noqa: BLE001
                log.exception("on_event 回调失败")

    def _progress() -> None:
        if on_progress:
            try:
                on_progress("".join(think_parts))
            except Exception:   # noqa: BLE001
                log.exception("on_progress 回调失败")

    def _activity(a: dict) -> None:
        if on_activity:
            try:
                on_activity(a)
            except Exception as e:   # noqa: BLE001
                log.debug("活动回调抛错（不中断工具循环）：%s", e)

    for _turn in range(max_turns):
        if should_stop and should_stop():
            log.info("工具循环收到停止请求 role=%s 调用=%d，收尾", role, calls)
            return {"text": "", "events": events, "calls": calls,
                    "body_writes": body_writes, "degraded": True,
                    "error": None, "reasoning": "".join(think_parts),
                    "thinking": think_rounds, "stopped": True}
        _activity({"kind": "think", "turn": _turn + 1})
        turn_kw = {}
        if on_content:
            turn_kw["on_content"] = on_content
        if on_think:
            turn_kw["on_reasoning"] = (
                lambda r, _t=_turn + 1: on_think(_t, r))
        msg, err = reports.llm_tool_turn(
            msgs, cfg, tools=schemas,
            temperature=temperature, max_tokens=max_tokens, meta=llm_meta,
            **turn_kw)
        if err:
            return {"text": "", "events": events, "calls": calls,
                    "body_writes": body_writes, "degraded": True, "error": err,
                    "reasoning": "".join(think_parts),
                    "thinking": think_rounds}
        if msg.get("reasoning"):
            rtext = str(msg["reasoning"])
            think_parts.append(rtext)
            think_rounds.append({"turn": _turn + 1, "text": rtext[:THINK_CHARS]})
            _progress()
        tcs = msg.get("tool_calls") or []
        if not tcs:
            log.info("工具循环结束 role=%s 调用=%d body写=%d degraded=%s 正文=%d字",
                     role, calls, body_writes, degraded,
                     len(msg.get("content") or ""))
            return {"text": msg.get("content") or "", "events": events,
                    "calls": calls, "body_writes": body_writes,
                    "degraded": degraded, "error": None,
                    "reasoning": "".join(think_parts),
                    "thinking": think_rounds}
        msgs.append(msg)
        for tc in tcs:
            if should_stop and should_stop():
                log.info("工具循环收到停止请求 role=%s，跳过剩余工具并收尾", role)
                return {"text": "", "events": events, "calls": calls,
                        "body_writes": body_writes, "degraded": True,
                        "error": None, "reasoning": "".join(think_parts),
                        "thinking": think_rounds, "stopped": True}
            name = ((tc.get("function") or {}).get("name") or "?")
            _activity({"kind": "tool", "turn": _turn + 1, "name": name})
            t0 = time.monotonic()
            td = TOOL_REGISTRY.get(name)
            is_cheap = bool(td is not None and td.cheap)
            # cheap 工具不占预算：一轮可随手改十处；仍受轮次与熔断约束
            if not is_cheap and calls >= budget:
                degraded = True
                result = {"ok": False, "error": "本角色工具预算已用尽，禁止继续调用"}
                cached = False
            else:
                result = dispatch(ctx, tc, cache, failures)
                cached = bool(result.get("cached"))
                if not cached and not is_cheap:
                    calls += 1
                if (result.get("ok") and not result.get("duplicate")
                        and name in BODY_EDIT_TOOLS):
                    body_writes += 1
            ev = {
                "event": "tool_call", "role": role, "turn": _turn + 1,
                "tool_call_id": str(tc.get("id") or ""),
                "name": name,
                "args_brief": json.dumps(
                    _parse_args((tc.get("function") or {}).get("arguments")),
                    ensure_ascii=False)[:PREVIEW_CHARS],
                "result_preview": json.dumps(
                    result, ensure_ascii=False)[:PREVIEW_CHARS],
                "ok": bool(result.get("ok")),
                "ms": round((time.monotonic() - t0) * 1000),
                "cached": cached,
                "write": bool(td is not None and td.is_write),
                "cheap": is_cheap,
            }
            _emit(ev)
            msgs.append({"role": "tool", "tool_call_id": str(tc.get("id") or ""),
                         "content": json.dumps(result, ensure_ascii=False)
                         [:RESULT_CHARS]})

    # 轮次用尽：不带 tools 强制收尾（degraded，调用方据此提示）
    degraded = True
    log.warning("工具循环轮次用尽 role=%s 调用=%d，强制收尾", role, calls)
    msgs.append({"role": "user",
                  "content": "（工具轮次已用尽：请基于已有信息直接输出最终结果，"
                             "不要再调用任何工具。）"})
    text, err = reports.llm_call(msgs, cfg, temperature=temperature,
                                 max_tokens=max_tokens)
    return {"text": text or "", "events": events, "calls": calls,
            "body_writes": body_writes, "degraded": degraded, "error": err,
            "reasoning": "".join(think_parts), "thinking": think_rounds}


def revert_tool_writes(storage, novel_uid: str, chapter_id: int) -> int:
    """撤销本章的工具写回（重写正文前调用，与 revert_archive 同时机）。

    按审计倒序逆向应用 before_json：bible 增→删、改→还原；facts 还原；
    body 按 before.body 还原正文（update_chapter 重算字数/清陈旧 issues）。
    返回本次回滚条数。"""
    rows = [r for r in storage.list_tool_writes(novel_uid, status="applied")
            if int(r.get("chapter_id") or 0) == int(chapter_id or 0)]
    n = 0
    for r in rows:   # list_tool_writes 按 id DESC：倒序回放即从最新往回退
        before = r.get("before")
        kind = r.get("target_kind") or ""
        tid = r.get("target_id") or ""
        try:
            if kind == "bible":
                card = storage.get_bible(int(tid)) if str(tid).isdigit() else None
                if before is None:
                    if card:
                        storage.delete_bible(card["id"])
                elif isinstance(before, dict) and card:
                    ex = dict(card.get("extras") or {})
                    if "state" in before:
                        ex["state"] = before.get("state") or ""
                        storage.update_bible(card["id"], extras=ex)
                    if "content" in before:
                        storage.update_bible(card["id"],
                                             content=before.get("content") or "")
            elif kind == "facts" and str(tid).isdigit():
                facts = (before or {}).get("facts") if isinstance(before, dict) \
                    else None
                storage.update_chapter(int(tid),
                                       facts=facts if isinstance(facts, list) else [])
            elif kind == "body" and str(tid).isdigit():
                body = (before or {}).get("body") if isinstance(before, dict) \
                    else None
                if body is not None:
                    storage.update_chapter(int(tid), body=body)
            storage.mark_tool_write_reverted(r["tool_call_id"])
            n += 1
        except Exception:   # noqa: BLE001 - 单条回滚失败不阻断其余
            log.exception("工具写回滚失败（%s #%s）", r.get("tool_name"), r.get("id"))
    return n


def diff_hunk(before: str, after: str, keep: int = 60) -> dict:
    """前后文本公共前后缀裁剪，给出可渲染的最小改动块。

    手术刀改动通常只动一句，完整 body 对比又长又没用——只留
    prefix 尾部 / del / ins / suffix 头部。"""
    b = before or ""
    a = after or ""
    s = 0
    while s < len(b) and s < len(a) and b[s] == a[s]:
        s += 1
    e = 0
    while (e < len(b) - s and e < len(a) - s
           and b[len(b) - 1 - e] == a[len(a) - 1 - e]):
        e += 1
    return {
        "prefix": b[max(0, s - keep):s],
        "del": b[s:len(b) - e],
        "ins": a[s:len(a) - e],
        "suffix": b[len(b) - e:len(b) - e + keep],
        "prefix_clipped": s > keep,
        "suffix_clipped": (len(b) - e + keep) < len(b),
    }


def revert_one_tool_write(storage, novel_uid: str, tool_call_id: str) -> dict:
    """撤销单条工具写回（正文类按 LIFO：该条及其后所有 body 写一起退）。

    返回 {"ok", "reverted", "chapter_id"} 或 {"ok": False, "error"}。"""
    row = storage.get_tool_write(tool_call_id or "")
    if not row or row.get("novel_uid") != novel_uid:
        return {"ok": False, "error": "找不到该条改动记录"}
    if row.get("status") != "applied":
        return {"ok": False, "error": "该改动已回滚"}
    kind = row.get("target_kind") or ""
    if kind != "body":
        # 非正文：单条逆向 before（与 revert_tool_writes 同语义）
        try:
            if kind == "facts" and str(row.get("target_id") or "").isdigit():
                before = row.get("before")
                facts = (before or {}).get("facts") if isinstance(before, dict) \
                    else None
                storage.update_chapter(int(row["target_id"]),
                                       facts=facts if isinstance(facts, list)
                                       else [])
            elif kind == "bible":
                before = row.get("before")
                tid = row.get("target_id") or ""
                card = storage.get_bible(int(tid)) if str(tid).isdigit() else None
                if before is None:
                    if card:
                        storage.delete_bible(card["id"])
                elif isinstance(before, dict) and card:
                    ex = dict(card.get("extras") or {})
                    if "state" in before:
                        ex["state"] = before.get("state") or ""
                        storage.update_bible(card["id"], extras=ex)
                    if "content" in before:
                        storage.update_bible(card["id"],
                                             content=before.get("content") or "")
            else:
                return {"ok": False, "error": f"暂不支持单独回滚 {kind}"}
            storage.mark_tool_write_reverted(row["tool_call_id"])
            return {"ok": True, "reverted": 1,
                    "chapter_id": int(row.get("chapter_id") or 0),
                    "target_kind": kind}
        except Exception as e:   # noqa: BLE001
            log.exception("单条工具写回滚失败 %s", tool_call_id)
            return {"ok": False, "error": f"回滚失败：{e}"}

    # body：回到该条 before，并连同其后所有 applied body 写一起标回滚
    before = row.get("before")
    if not (isinstance(before, dict) and "body" in before):
        return {"ok": False, "error": "改动记录缺少原文快照，无法回滚"}
    cid = int(row.get("chapter_id") or row.get("target_id") or 0)
    ch = storage.get_chapter(cid) if cid else None
    if not ch or ch.get("novel_uid") != novel_uid:
        return {"ok": False, "error": "章节不存在，无法回滚"}
    # 同章、id >= 本条、applied 的 body 写：本条 + 其后，一起作废
    later = [r for r in storage.list_tool_writes(novel_uid, status="applied")
             if (r.get("target_kind") == "body"
                 and int(r.get("chapter_id") or 0) == cid
                 and int(r.get("id") or 0) >= int(row.get("id") or 0))]
    storage.update_chapter(cid, body=before.get("body") or "")
    n = 0
    for r in later:
        storage.mark_tool_write_reverted(r["tool_call_id"])
        n += 1
    log.info("单条回滚 %s → 第%s章正文，连同其后 %d 条 body 写作废",
             tool_call_id, cid, n - 1)
    return {"ok": True, "reverted": n, "chapter_id": cid, "target_kind": "body"}


# ---------- 读工具：只给细节与证据，索引与约束在静态上下文 ----------

def _clip(v, n: int) -> str:
    s = str(v or "")
    return s if len(s) <= n else s[:n] + "…"


def _find_character(storage, novel_uid: str, name: str) -> dict | None:
    name = str(name or "").strip()
    if not name:
        return None
    for c in storage.list_bible(novel_uid, "character"):
        ex = c.get("extras") or {}
        if c.get("name") == name or name in (ex.get("aliases") or []):
            return c
    for c in storage.list_bible(novel_uid, "character"):
        if name in (c.get("name") or ""):
            return c
    return None


@tool("get_character",
      "查人物卡完整设定（驱动力/秘密/弱点/台词风格/当前状态）。"
      "只在需要该人物的具体细节时调用；人物一行式名册已在上下文里，"
      "不要为了列名单调用本工具。",
      {"type": "object", "properties": {
          "name": {"type": "string", "description": "人物标准名或别名；留空返回名单索引"}},
       "required": []},
      roles=("writer", "critic", "planner", "archivist"))
def _t_get_character(ctx: ToolContext, name: str = "", **_):
    chars = ctx.storage.list_bible(ctx.novel_uid, "character")
    if not name:
        return {"ok": True, "characters": [
            {"id": c["id"], "name": c.get("name") or "",
             "role": _clip((c.get("extras") or {}).get("role") or "", 40),
             "one_liner": _clip(c.get("content") or "", 80)}
            for c in chars[:200]]}
    hit = _find_character(ctx.storage, ctx.novel_uid, name)
    if not hit:
        return {"ok": False, "error": f"名册中没有「{name}」——正文只能用名册人物"}
    ex = hit.get("extras") or {}
    return {"ok": True, "character": {
        "id": hit["id"], "name": hit.get("name") or "",
        "content": _clip(hit.get("content") or "", 2000),
        "aliases": ex.get("aliases") or [], "role": ex.get("role") or "",
        "goals": ex.get("goals") or {}, "secrets": ex.get("secrets") or "",
        "weaknesses": ex.get("weaknesses") or "",
        "speech": ex.get("speech") or "", "state": ex.get("state") or ""}}


@tool("get_world_rules",
      "查世界观硬规则全文（不可违背项）。静态上下文里只有 Top 摘要，"
      "需要核对某条规则的完整表述时调用。",
      {"type": "object", "properties": {}},
      roles=("writer", "critic", "planner"))
def _t_get_world_rules(ctx: ToolContext, **_):
    out = []
    for c in ctx.storage.list_bible(ctx.novel_uid, "world"):
        ex = c.get("extras") or {}
        out.append({"name": c.get("name") or "",
                    "rules": _clip(ex.get("rules") or "", 1500),
                    "content": _clip(c.get("content") or "", 800)})
    return {"ok": True, "world": out[:50]}


@tool("get_foreshadows",
      "查伏笔账本（planted/hinted/paid 状态与埋设/回收 beat）。"
      "上下文只带未收伏笔摘要，需要完整账本或已回收伏笔的细节时调用。",
      {"type": "object", "properties": {
          "status": {"type": "string", "enum": ["open", "all"],
                     "description": "open=未回收（默认），all=全部"}},
       "required": []},
      roles=("writer", "critic", "planner", "archivist"))
def _t_get_foreshadows(ctx: ToolContext, status: str = "open", **_):
    from . import open_foreshadows
    if str(status or "open") == "all":
        rows = []
        for c in ctx.storage.list_bible(ctx.novel_uid, "foreshadow"):
            ex = c.get("extras") or {}
            rows.append({"id": c["id"], "fb": ex.get("fb") or "",
                         "name": c.get("name") or "",
                         "content": _clip(c.get("content") or "", 500),
                         "status": ex.get("status", "planted"),
                         "strength": ex.get("strength") or 5,
                         "planted_ch": ex.get("planted_ch"),
                         "plant_beat": _clip(ex.get("plant_beat") or "", 300),
                         "pay_beat": _clip(ex.get("pay_beat") or "", 300)})
        return {"ok": True, "foreshadows": rows[:80]}
    return {"ok": True, "foreshadows": open_foreshadows(ctx.storage, ctx.novel_uid)}


@tool("get_timeline",
      "查时间线设定卡（故事内时间锚点）。上下文只带最近一章的时间推进，"
      "需要全书时间线或某段时间的细节时调用。",
      {"type": "object", "properties": {}},
      roles=("writer", "critic", "archivist"))
def _t_get_timeline(ctx: ToolContext, **_):
    rows = [{"name": c.get("name") or "",
             "content": _clip(c.get("content") or "", 800),
             "extras": c.get("extras") or {}}
            for c in ctx.storage.list_bible(ctx.novel_uid, "timeline")]
    return {"ok": True, "timeline": rows[:60]}


@tool("get_plotline",
      "查剧情线卡（节拍/目标/进度）。需要某条剧情线的完整规划时调用。",
      {"type": "object", "properties": {
          "name": {"type": "string", "description": "剧情线名；留空返回全部"}},
       "required": []},
      roles=("writer", "critic", "planner"))
def _t_get_plotline(ctx: ToolContext, name: str = "", **_):
    out = []
    for c in ctx.storage.list_bible(ctx.novel_uid, "plotline"):
        if name and name not in (c.get("name") or ""):
            continue
        out.append({"name": c.get("name") or "",
                    "content": _clip(c.get("content") or "", 1500),
                    "extras": c.get("extras") or {}})
    return {"ok": True, "plotlines": out[:30]}


@tool("list_chapters",
      "查章节列表（id/卷内序号/标题/状态/字数）。要按 id 拉正文或摘要前先调它拿 chapter_id。",
      {"type": "object", "properties": {}},
      roles=("writer", "critic", "planner", "archivist", "researcher"))
def _t_list_chapters(ctx: ToolContext, **_):
    rows = [{"chapter_id": r["id"], "volume_idx": r.get("volume_idx"),
             "idx": r.get("idx"), "title": r.get("title") or "",
             "status": r.get("status") or "",
             "word_count": r.get("word_count") or 0,
             "outline": _clip(r.get("outline") or "", 80),
             "has_summary": bool(r.get("summary"))}
            for r in ctx.storage.list_chapters(ctx.novel_uid, with_body=False)]
    return {"ok": True, "chapters": rows[:300]}


@tool("get_chapter_summary",
      "查某章存档摘要 + 关键事实（facts）+ 时间推进。上下文只带最近 30 章摘要，"
      "更早章节的前情细节从这里补。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"}},
       "required": ["chapter_id"]},
      roles=("writer", "critic", "planner", "archivist"))
def _t_get_chapter_summary(ctx: ToolContext, chapter_id: int = 0, **_):
    ch = ctx.storage.get_chapter(int(chapter_id or 0))
    if not ch or ch.get("novel_uid") != ctx.novel_uid:
        return {"ok": False, "error": "章节不存在"}
    return {"ok": True, "chapter_id": ch["id"], "title": ch.get("title") or "",
            "summary": _clip(ch.get("summary") or "", 2000),
            "facts": (ch.get("facts") or [])[:16],
            "timeline": _clip(ch.get("timeline") or "", 300)}


@tool("get_chapter_text",
      "取某章正文切片（offset/length 定位）。需要引用/核对具体原文措辞时调用；"
      "只为了解剧情梗概不要调——摘要已在上下文。全文检索请用 full_text_search。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"},
          "offset": {"type": "integer", "description": "字符偏移，默认 0"},
          "length": {"type": "integer", "description": "本片长度，默认 3000，上限 16000"}},
       "required": ["chapter_id"]},
      roles=("writer", "critic", "archivist"))
def _t_get_chapter_text(ctx: ToolContext, chapter_id: int = 0,
                        offset: int = 0, length: int = 3000, **_):
    ch = ctx.storage.get_chapter(int(chapter_id or 0))
    if not ch or ch.get("novel_uid") != ctx.novel_uid:
        return {"ok": False, "error": "章节不存在"}
    body = ch.get("body") or ""
    try:
        off = max(0, int(offset))
    except (TypeError, ValueError):
        off = 0
    try:
        ln = max(50, min(16000, int(length)))
    except (TypeError, ValueError):
        ln = 3000
    piece = body[off:off + ln]
    if not piece:
        return {"ok": False, "error": "该偏移无内容（章节可能为空）"}
    return {"ok": True, "chapter_id": ch["id"], "offset": off,
            "returned": len(piece), "has_more": off + ln < len(body),
            "text": piece}


@tool("full_text_search",
      "全文检索本书章标题/章纲/摘要/正文（Critic 取证主路径）。"
      "返回命中章与片段，拿 chapter_id 后再用 get_chapter_text 取上下文。",
      {"type": "object", "properties": {
          "query": {"type": "string"},
          "limit": {"type": "integer", "description": "默认 8，上限 20"}},
       "required": ["query"]},
      roles=("writer", "critic", "archivist"))
def _t_full_text_search(ctx: ToolContext, query: str = "", limit: int = 8, **_):
    try:
        lim = max(1, min(20, int(limit)))
    except (TypeError, ValueError):
        lim = 8
    hits = ctx.storage.search_novel_text(ctx.novel_uid, str(query or ""), lim)
    if not hits:
        return {"ok": True, "results": [],
                "notice": "无命中——不要臆造原文，改用已确认的事实"}
    return {"ok": True, "results": hits}


@tool("get_open_issues",
      "查本章未销的评审问题列表（Revise 修稿时逐条销项用）。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"}},
       "required": ["chapter_id"]},
      roles=("writer", "critic"))
def _t_get_open_issues(ctx: ToolContext, chapter_id: int = 0, **_):
    ch = ctx.storage.get_chapter(int(chapter_id or 0))
    if not ch or ch.get("novel_uid") != ctx.novel_uid:
        return {"ok": False, "error": "章节不存在"}
    return {"ok": True, "issues": ch.get("issues") or []}


# ---------- 写回登记：自动落库 + novel_tool_writes 审计（可按 run 回滚） ----------

@tool("register_foreshadow",
      "登记新伏笔。**先过定义**（novels.FORESHADOW_RULE）：先埋疑问/线索、"
      "后文必须交代、交代后影响剧情——三条自检全过才算；环境陈设、氛围描写、"
      "一次性道具、路人台词、只在本章了结的小悬念**都不要登记**，"
      "它们就当普通正文写。强度 <5 的会自动进「候选池」（不排期、不强制回收），"
      "后文真回来了才升格；宁缺毋滥。",
      {"type": "object", "properties": {
          "name": {"type": "string", "description": "伏笔名（简短）"},
          "content": {"type": "string", "description": "伏笔内容（物件/人物/秘密/规则）"},
          "plant_beat": {"type": "string", "description": "本章的埋设画面（物件/动作/台词）"},
          "pay_beat": {"type": "string", "description": "建议的回收揭示（说不清怎么收就别登记）"},
          "strength": {"type": "integer",
                       "description": "1-10：卷级 5-7 / 全书级 8-10；<5 视为点缀，进候选池"},
          "suggest_pos": {"type": "string", "description": "建议回收位置，如「10-15章后」"}},
       "required": ["name", "content"]},
      roles=("writer", "planner", "archivist"), is_write=True)
def _t_register_foreshadow(ctx: ToolContext, name: str = "", content: str = "",
                           plant_beat: str = "", pay_beat: str = "",
                           strength: int = 5, suggest_pos: str = "", **_):
    from . import chapter_global_no, next_fb_no
    name = str(name or "").strip()[:100]
    if not name:
        return {"ok": False, "error": "伏笔名不能为空"}
    fb = next_fb_no(ctx.storage, ctx.novel_uid)
    ch_no = chapter_global_no(ctx.storage, ctx.novel_uid, ctx.chapter_id) \
        if ctx.chapter_id else 0
    try:
        s = max(1, min(10, int(strength)))
    except (TypeError, ValueError):
        s = 5
    # 强度 < 必收门槛 = 点缀性：落候选池（不排期、不强制回收、不报悬空），
    # 后文真回来了才升格。用户口径：无关紧要的当普通正文，不必刻意埋/收。
    from . import FB_MUST_PAY_STRENGTH
    status = "planted" if s >= FB_MUST_PAY_STRENGTH else "candidate"
    extras = {"status": status, "fb": fb, "strength": s,
              "planted_ch": ch_no or None,
              "plant_beat": str(plant_beat or "")[:500],
              "pay_beat": str(pay_beat or "")[:500],
              "suggest_pos": str(suggest_pos or "")[:100]}
    if status == "candidate":
        extras["candidate_ch"] = ch_no or 0
    card = ctx.storage.add_bible(ctx.novel_uid, "foreshadow",
                                 name=name, content=str(content or "")[:2000],
                                 extras=extras)
    ctx.audit("register_foreshadow",
              "bible", card.get("id"), None,
              {"category": "foreshadow", "name": name, "extras": extras})
    return {"ok": True, "foreshadow": {"id": card.get("id"), "fb": fb,
                                       "name": name, "strength": s}}


@tool("update_character_state",
      "更新人物当前状态（本章结束后的全量现状）。"
      "涉及命运级变更（死亡/决裂/退场等）工具会拒绝并返回提案，需人工确认。",
      {"type": "object", "properties": {
          "name": {"type": "string"},
          "state": {"type": "string", "description": "更新后的完整当前状态"}},
       "required": ["name", "state"]},
      roles=("writer", "archivist"), is_write=True)
def _t_update_character_state(ctx: ToolContext, name: str = "", state: str = "",
                              **_):
    hit = _find_character(ctx.storage, ctx.novel_uid, name)
    if not hit:
        return {"ok": False, "error": f"名册中没有「{name}」"}
    state = str(state or "").strip()[:800]
    if not state:
        return {"ok": False, "error": "状态内容不能为空"}
    if _is_fate_change(state):
        return {"ok": False, "needs_confirm": True,
                "error": "涉及人物命运级变更，需人工确认后写入",
                "proposed": {"name": hit.get("name"), "state": state}}
    ex = dict(hit.get("extras") or {})
    before = {"state": ex.get("state") or ""}
    ex["state"] = state
    ctx.storage.update_bible(hit["id"], extras=ex)
    ctx.audit("update_character_state",
              "bible", hit["id"], before, {"state": state})
    return {"ok": True, "name": hit.get("name"), "state": state}


@tool("upsert_lore",
      "新增或更新设定卡（world 世界观 / plotline 剧情线 / timeline 时间线）。"
      "人物用 update_character_state，伏笔用 register_foreshadow，不要混用。",
      {"type": "object", "properties": {
          "category": {"type": "string", "enum": ["world", "plotline", "timeline"]},
          "name": {"type": "string"},
          "content": {"type": "string"}},
       "required": ["category", "name", "content"]},
      roles=("writer", "planner", "archivist"), is_write=True)
def _t_upsert_lore(ctx: ToolContext, category: str = "", name: str = "",
                   content: str = "", **_):
    if category not in ("world", "plotline", "timeline"):
        return {"ok": False, "error": "category 必须是 world/plotline/timeline"}
    name = str(name or "").strip()[:100]
    if not name:
        return {"ok": False, "error": "name 不能为空"}
    content = str(content or "")[:4000]
    hit = next((c for c in ctx.storage.list_bible(ctx.novel_uid, category)
                if c.get("name") == name), None)
    if hit:
        before = {"content": hit.get("content") or ""}
        ctx.storage.update_bible(hit["id"], content=content)
        target_id = hit["id"]
    else:
        before = None
        card = ctx.storage.add_bible(ctx.novel_uid, category,
                                     name=name, content=content)
        target_id = card.get("id")
    ctx.audit("upsert_lore", "bible",
              target_id, before, {"category": category, "name": name,
                                  "content": content})
    return {"ok": True, "id": target_id, "category": category, "name": name}


@tool("write_key_fact",
      "登记「本章之后必须记住的关键事实」（1-3 条/次，一句话可独立核对）："
      "人物状态变化、时间锚点、新立规则、伏笔进展。只写本章新增，已有事实不要重复。",
      {"type": "object", "properties": {
          "fact": {"type": "string", "description": "事实陈述，祈使/陈述句"},
          "confidence": {"type": "number", "description": "0-1，默认 1"}},
       "required": ["fact"]},
      roles=("writer", "archivist", "researcher"), is_write=True)
def _t_write_key_fact(ctx: ToolContext, fact: str = "", confidence: float = 1.0,
                      **_):
    if not ctx.chapter_id:
        return {"ok": False, "error": "当前上下文没有章节，无法登记事实"}
    ch = ctx.storage.get_chapter(ctx.chapter_id)
    if not ch or ch.get("novel_uid") != ctx.novel_uid:
        return {"ok": False, "error": "章节不存在"}
    fact = str(fact or "").strip()[:300]
    if not fact:
        return {"ok": False, "error": "fact 不能为空"}
    facts = list(ch.get("facts") or [])
    if any(fact in f or f in fact for f in facts):
        return {"ok": True, "duplicate": True, "facts": facts[:16]}
    try:
        conf = max(0.0, min(1.0, float(confidence)))
    except (TypeError, ValueError):
        conf = 1.0
    entry = fact if conf >= 1.0 else f"{fact}（可信度{conf:.1f}）"
    facts.append(entry)
    facts = facts[:16]
    ctx.storage.update_chapter(ctx.chapter_id, facts=facts)
    ctx.audit("write_key_fact", "facts",
              ctx.chapter_id, {"facts": ch.get("facts") or []},
              {"facts": facts})
    return {"ok": True, "facts": facts}


# ---------- 正文手术刀：改一句不必整章重写 ----------
# 语义对齐 Edit：old/anchor/quote 必须唯一命中（replace_all 除外），
# 0 命中或多处命中直接报错，不做半截修改。写库统一走 _commit_body（审计可回滚）。

def _as_bool(v, default: bool = False) -> bool:
    """JSON/LLM 参数里布尔可能是字符串，统一收敛。"""
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    return str(v).strip().lower() in ("1", "true", "yes", "on")


def _body_target(ctx: ToolContext, chapter_id=0, quote: str = "") -> dict:
    """定位要改的章：显式 id → ctx.chapter_id → 全书唯一命中 quote。

    成功返回章节行；失败返回 {"ok": False, "error": ...}。"""
    try:
        cid = int(chapter_id or 0) or int(ctx.chapter_id or 0)
    except (TypeError, ValueError):
        cid = 0
    if cid:
        ch = ctx.storage.get_chapter(cid)
        if not ch or ch.get("novel_uid") != ctx.novel_uid:
            return {"ok": False, "error": f"章节 {cid} 不存在"}
        return ch
    q = str(quote or "")
    if not q:
        return {"ok": False, "error": "缺少 chapter_id，且无引文可定位章节"}
    hits = [c for c in ctx.storage.list_chapters(ctx.novel_uid)
            if q in (c.get("body") or "")]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        return {"ok": False, "error": "未指定章节，且引文在全书正文中未命中"}
    return {"ok": False, "error":
            f"引文在 {len(hits)} 章中命中（{', '.join(str(c['id']) for c in hits)}），"
            "请指定 chapter_id"}


def _ok_chapter(ch: dict) -> bool:
    return isinstance(ch, dict) and ch.get("ok") is not False and "id" in ch


def _commit_body(ctx: ToolContext, tool_name: str, ch: dict,
                 old_body: str, new_body: str) -> dict:
    """落库正文 + 审计（target_kind=body，可按章回滚）。"""
    ctx.storage.update_chapter(ch["id"], body=new_body)
    ctx.audit(tool_name, "body", ch["id"],
              {"body": old_body}, {"body": new_body},
              chapter_id=ch["id"])
    wc = int((ctx.storage.get_chapter(ch["id"]) or {}).get("word_count") or 0)
    return {"ok": True, "chapter_id": ch["id"], "word_count": wc,
            "delta_chars": len(new_body) - len(old_body)}


def _unique_hit(body: str, needle: str, *, allow_multi: bool = False) -> dict:
    """唯一命中检查。返回 {ok, count} 或 {ok:False, error}。"""
    if not needle:
        return {"ok": False, "error": "匹配片段不能为空"}
    n = body.count(needle)
    if n == 0:
        return {"ok": False, "error": "未命中：正文中找不到该片段，请核对原文"}
    if n > 1 and not allow_multi:
        return {"ok": False, "error":
                f"命中 {n} 处，请加长片段使唯一，或对 edit_text 声明 replace_all"}
    return {"ok": True, "count": n}


@tool("edit_text",
      "正文精确替换（手术刀）。old 必须在正文中唯一命中，改完即落库。"
      "改一句对话/一个词时优先用它，不要整章重写。"
      "多处相同时加长 old 使之唯一，或 replace_all=true 全部替换。"
      "注意：本工具直接改正文；若你同时在输出完整整章正文，以最终全文为准覆盖。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer",
                         "description": "缺省用当前章；跨章须指定"},
          "old": {"type": "string", "description": "原文片段（须唯一）"},
          "new": {"type": "string", "description": "替换后的文本，可空串=删掉该段"},
          "replace_all": {"type": "boolean",
                          "description": "true 时替换所有命中，默认 false"}},
       "required": ["old", "new"]},
      roles=("writer",), is_write=True, cheap=True)
def _t_edit_text(ctx: ToolContext, chapter_id: int = 0, old: str = "",
                 new: str = "", replace_all: bool = False, **_):
    ch = _body_target(ctx, chapter_id, quote=old)
    if not _ok_chapter(ch):
        return ch
    body = ch.get("body") or ""
    hit = _unique_hit(body, old, allow_multi=_as_bool(replace_all))
    if not hit["ok"]:
        return hit
    new_body = body.replace(old, new) if _as_bool(replace_all) \
        else body.replace(old, new, 1)
    return _commit_body(ctx, "edit_text", ch, body, new_body)


@tool("insert_text",
      "在锚点前后插入文本（手术刀）。anchor 必须唯一命中。"
      "补一句旁白、插一段对话时用它，不要整章重写。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"},
          "anchor": {"type": "string", "description": "定位锚点（须唯一）"},
          "text": {"type": "string", "description": "要插入的文本"},
          "where": {"type": "string", "enum": ["before", "after"],
                    "description": "插在锚点前/后，默认 before"}},
       "required": ["anchor", "text"]},
      roles=("writer",), is_write=True, cheap=True)
def _t_insert_text(ctx: ToolContext, chapter_id: int = 0, anchor: str = "",
                   text: str = "", where: str = "before", **_):
    ch = _body_target(ctx, chapter_id, quote=anchor)
    if not _ok_chapter(ch):
        return ch
    body = ch.get("body") or ""
    hit = _unique_hit(body, anchor)
    if not hit["ok"]:
        return hit
    if not str(text or ""):
        return {"ok": False, "error": "插入内容不能为空"}
    side = str(where or "before").lower()
    if side not in ("before", "after"):
        return {"ok": False, "error": "where 必须是 before 或 after"}
    piece = (str(text) + anchor) if side == "before" else (anchor + str(text))
    new_body = body.replace(anchor, piece, 1)
    return _commit_body(ctx, "insert_text", ch, body, new_body)


@tool("delete_text",
      "删除正文中的片段（手术刀）。old 必须唯一命中。删一句废对话/赘述时用它。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"},
          "old": {"type": "string", "description": "要删除的片段（须唯一）"}},
       "required": ["old"]},
      roles=("writer",), is_write=True, cheap=True)
def _t_delete_text(ctx: ToolContext, chapter_id: int = 0, old: str = "", **_):
    ch = _body_target(ctx, chapter_id, quote=old)
    if not _ok_chapter(ch):
        return ch
    body = ch.get("body") or ""
    hit = _unique_hit(body, old)
    if not hit["ok"]:
        return hit
    new_body = body.replace(old, "", 1)
    return _commit_body(ctx, "delete_text", ch, body, new_body)


@tool("set_body",
      "整章覆盖正文（推倒重来时才用）。无 confirm 时只返回预览提案，"
      "人工确认后再带 confirm=true 调用。日常改动用 edit_text/insert_text/"
      "delete_text/revise_passage。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"},
          "body": {"type": "string", "description": "新的完整正文"},
          "confirm": {"type": "boolean",
                      "description": "确认覆盖；默认 false 返回 needs_confirm"}},
       "required": ["chapter_id", "body"]},
      roles=("writer",), is_write=True, cheap=True)
def _t_set_body(ctx: ToolContext, chapter_id: int = 0, body: str = "",
                confirm: bool = False, **_):
    ch = _body_target(ctx, chapter_id)
    if not _ok_chapter(ch):
        return ch
    new_body = str(body or "")
    if not new_body.strip():
        return {"ok": False, "error": "body 不能为空"}
    old_body = ch.get("body") or ""
    if not _as_bool(confirm):
        return {"ok": False, "needs_confirm": True,
                "error": "整章覆盖需人工确认",
                "proposed": {"chapter_id": ch["id"],
                             "title": ch.get("title") or "",
                             "old_len": len(old_body),
                             "new_len": len(new_body),
                             "preview": new_body[:200]}}
    return _commit_body(ctx, "set_body", ch, old_body, new_body)


_REVISE_SYS = ("你是网文润色助手。只输出改写后的文本，"
               "不要解释、不要代码块、不要外层引号。")


@tool("revise_passage",
      "定向润色正文中的引文（只改这一段，其余原文不动）。"
      "quote 必须唯一命中；instruction 说明怎么改（更口语/更紧张/去掉 AI 味…）。"
      "比整章 revise 便宜得多，改文风/措辞优先用它。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"},
          "quote": {"type": "string", "description": "原文引文（须唯一）"},
          "instruction": {"type": "string", "description": "润色要求"}},
       "required": ["quote", "instruction"]},
      roles=("writer",), is_write=True)
def _t_revise_passage(ctx: ToolContext, chapter_id: int = 0, quote: str = "",
                      instruction: str = "", **_):
    ch = _body_target(ctx, chapter_id, quote=quote)
    if not _ok_chapter(ch):
        return ch
    body = ch.get("body") or ""
    hit = _unique_hit(body, quote)
    if not hit["ok"]:
        return hit
    instruction = str(instruction or "").strip()[:1000]
    if not instruction:
        return {"ok": False, "error": "instruction 不能为空"}
    cfg = ctx.cfg or {}
    if not (cfg.get("api_key") or cfg.get("has_key")):
        return {"ok": False, "error": "未配置 LLM，无法润色；请在设置里填 API Key"}
    from .. import reports
    # 额度与设置页对齐：全局/场景是下限，引文长度只再抬高（同 action_max_tokens 规则）
    try:
        global_tokens = int(cfg.get("max_tokens") or 0)
    except (TypeError, ValueError):
        global_tokens = 0
    text, err = reports.llm_call(
        [{"role": "system", "content": _REVISE_SYS},
         {"role": "user", "content":
          f"【修改要求】{instruction}\n【原文】{quote}"}],
        cfg, temperature=0.6,
        max_tokens=max(global_tokens, 2000, len(quote) * 4 + 2000))
    if err and not text:
        return {"ok": False, "error": f"润色调用失败：{err}"}
    rewritten = _clean_llm_piece(text or "")
    if not rewritten:
        return {"ok": False, "error": "润色返回为空"}
    new_body = body.replace(quote, rewritten, 1)
    out = _commit_body(ctx, "revise_passage", ch, body, new_body)
    out["rewritten"] = rewritten[:500]
    return out


# ---------- 生成类 heavy 工具：会话智能体的完整写作能力 ----------
# 与批量链、会话 actions 共用 novels_flow 同一条实现；只对 session 角色可见，
# 管线角色（writer/critic/…）不可见——避免「写章工具里再开写章循环」的递归。
# is_write=True 走调用预算与写审计（body 类可整体回滚）；记账类标 cheap。


def _stopper_reporter(novels_flow, should_stop):
    """run_chapter_flow 的停止出口：把 ToolContext.should_stop 变成 reporter。

    没有它时 run_chapter_flow 用基类 reporter（`stopped()` 恒 False），
    会话里点停止对「写整章」完全无效——整章闭环会一路跑完再收尾。"""
    class _StopReporter(novels_flow.FlowReporter):
        def stopped(self) -> bool:
            try:
                return bool(should_stop and should_stop())
            except Exception:   # noqa: BLE001 - 停止判定不能反过来炸掉生成
                return False
    return _StopReporter()


def _run_and_audit(ctx: ToolContext, tool_name: str, kind: str,
                   args: dict) -> dict:
    """跑一个生成类动作，并把正文变化登记进写审计（可回滚）。"""
    from . import flow as novels_flow

    wanted = args.get("chapter_id")
    ch = novels_flow._resolve_chapter(
        ctx.storage, ctx.novel_uid, wanted,
        str(args.get("prompt") or ""))
    if wanted and not ch:
        # 显式章号查不到：宁可报错，也别把这一章写到别的章去
        return {"ok": False,
                "error": f"章节 {wanted} 不存在（可能已被删除）："
                         "先用 list_chapters 确认章号再动手"}
    before = (ch or {}).get("body") or ""
    r = novels_flow.run_generation_action(
        ctx.storage, ctx.novel_uid, kind, args, ctx.cfg or {},
        should_stop=ctx.should_stop)
    if r.get("chapter_id"):
        after_row = ctx.storage.get_chapter(int(r["chapter_id"])) or {}
        after = after_row.get("body") or ""
        if (before or "") != (after or ""):
            ctx.audit(tool_name, "body", int(r["chapter_id"]),
                      {"body": before or ""}, {"body": after},
                      chapter_id=int(r["chapter_id"]))
    return r


@tool("generate_chapter",
      "一章完整闭环（首选写章方式）：细纲质检→写正文→自动评审→按缺口修稿→"
      "润色→终审→存档写回。写整章/推倒重来用它；改几句用 edit_text 等手术刀。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer",
                         "description": "缺省自动定位（空章优先，其次最后一章）"},
          "prompt": {"type": "string", "description": "具体写作要求"},
          "revise": {"type": "boolean",
                     "description": "true=基于现稿定向修正（按 prompt 的评审意见）"}},
       "required": []},
      roles=("session",), is_write=True)
def _t_generate_chapter(ctx: ToolContext, chapter_id: int = 0,
                        prompt: str = "", revise: bool = False, **_):
    from . import flow as novels_flow

    ch = novels_flow._resolve_chapter(ctx.storage, ctx.novel_uid,
                                      chapter_id, prompt)
    if not ch:
        if chapter_id:
            return {"ok": False,
                    "error": f"章节 {chapter_id} 不存在（可能已被删除）："
                             "先用 list_chapters 确认章号"}
        return {"ok": False, "error": "还没有章节，先用 create_chapter 建章"}
    before = ch.get("body") or ""
    if _as_bool(revise) and not before.strip():
        return {"ok": False, "error": "本章还是空的，无法定向修正（revise=false 开写）"}
    out = novels_flow.run_chapter_flow(
        ctx.storage, ctx.novel_uid, ch["id"], ctx.cfg or {}, None,
        prompt=str(prompt or "")[:2000], revise=_as_bool(revise),
        reporter=_stopper_reporter(novels_flow, ctx.should_stop))
    after = (ctx.storage.get_chapter(ch["id"]) or {}).get("body") or ""
    if (before or "") != (after or ""):
        ctx.audit("generate_chapter", "body", ch["id"],
                  {"body": before}, {"body": after}, chapter_id=ch["id"])
    return {"ok": not out.get("error"), "chapter_id": ch["id"],
            "body_chars": len(after), "issues": len(out.get("issues") or []),
            "stopped": out.get("stopped"),
            "error": out.get("error"),
            "data": {"issues": (out.get("issues") or [])[:8]}}


@tool("write_chapter",
      "写/重写某一章正文，落定后自动终审（出细纲匹配度与问题清单）；"
      "不带修稿/润色循环，比 generate_chapter 快。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"},
          "prompt": {"type": "string", "description": "具体写作要求"}},
       "required": ["prompt"]},
      roles=("session",), is_write=True)
def _t_write_chapter(ctx: ToolContext, chapter_id: int = 0, prompt: str = "", **_):
    return _run_and_audit(ctx, "write_chapter", "write_chapter",
                          {"chapter_id": chapter_id, "prompt": prompt})


@tool("revise_chapter",
      "基于现稿整章定向修改（按 prompt 给的修改要求，保留达标段落）。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"},
          "prompt": {"type": "string", "description": "修改要求"}},
       "required": ["prompt"]},
      roles=("session",), is_write=True)
def _t_revise_chapter(ctx: ToolContext, chapter_id: int = 0, prompt: str = "", **_):
    return _run_and_audit(ctx, "revise_chapter", "revise_chapter",
                          {"chapter_id": chapter_id, "prompt": prompt})


@tool("continue_chapter",
      "在某章现稿后续写一段（衔接语气与节奏，不重复原文）。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"},
          "prompt": {"type": "string", "description": "续写方向（可空）"}},
       "required": []},
      roles=("session",), is_write=True)
def _t_continue_chapter(ctx: ToolContext, chapter_id: int = 0,
                        prompt: str = "", **_):
    return _run_and_audit(ctx, "continue_chapter", "continue_chapter",
                          {"chapter_id": chapter_id, "prompt": prompt})


@tool("plan_chapter",
      "起草/补某章的章节细纲卡（章纲/冲突/人物/逐拍施工表/伏笔排期）。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"},
          "prompt": {"type": "string", "description": "特别要求（可空）"}},
       "required": []},
      roles=("session",), is_write=True)
def _t_plan_chapter(ctx: ToolContext, chapter_id: int = 0, prompt: str = "", **_):
    return _run_and_audit(ctx, "plan_chapter", "plan_chapter",
                          {"chapter_id": chapter_id, "prompt": prompt})


@tool("gen_synopsis", "起草本书总纲（覆盖主题/世界观/人物弧线/结构分段/结局）。",
      {"type": "object", "properties": {
          "prompt": {"type": "string", "description": "作者想法/方向（可空）"}},
       "required": []},
      roles=("session",), is_write=True)
def _t_gen_synopsis(ctx: ToolContext, prompt: str = "", **_):
    return _run_and_audit(ctx, "gen_synopsis", "gen_synopsis", {"prompt": prompt})


@tool("gen_volumes", "生成分卷大纲与细纲并落位新章节（卷纲 + 细纲卡一起落，"
      "按篇幅档位硬截断、同名章不重复落）。",
      {"type": "object", "properties": {
          "prompt": {"type": "string", "description": "特别要求（可空）"}},
       "required": []},
      roles=("session",), is_write=True)
def _t_gen_volumes(ctx: ToolContext, prompt: str = "", **_):
    return _run_and_audit(ctx, "gen_volumes", "gen_volumes", {"prompt": prompt})


@tool("gen_bible",
      "生成整套人物/世界观设定（同名卡跳过不重复；可顺带规划伏笔）。",
      {"type": "object", "properties": {
          "prompt": {"type": "string", "description": "特别要求（可空）"}},
       "required": []},
      roles=("session",), is_write=True)
def _t_gen_bible(ctx: ToolContext, prompt: str = "", **_):
    return _run_and_audit(ctx, "gen_bible", "gen_bible", {"prompt": prompt})


@tool("plan_foreshadows", "规划全书长线伏笔账本（埋设/回收画面、强度分级）。",
      {"type": "object", "properties": {
          "prompt": {"type": "string", "description": "特别要求（可空）"}},
       "required": []},
      roles=("session",), is_write=True)
def _t_plan_foreshadows(ctx: ToolContext, prompt: str = "", **_):
    return _run_and_audit(ctx, "plan_foreshadows", "foreshadow_plan",
                          {"prompt": prompt})


@tool("replan_structure",
      "结构复盘（活的大纲）：对照剧情进展判断剩余章数装不装得下——"
      "装不下就插章、拖沓就删章，让书按剧情自然伸缩。删章是破坏性的："
      "先复盘拿到待删清单，跟用户确认后再次调用并带 confirm=true 执行；"
      "只动没写正文的章节。剧情装不下时优先用它，别硬赶进度。",
      {"type": "object", "properties": {
          "prompt": {"type": "string", "description": "特别关注点（可空）"},
          "confirm": {"type": "boolean",
                      "description": "确认执行待删清单（先跟用户确认）"}},
       "required": []},
      roles=("session",), is_write=True)
def _t_replan_structure(ctx: ToolContext, prompt: str = "",
                        confirm: bool = False, **_):
    return _run_and_audit(ctx, "replan_structure", "replan",
                          {"prompt": prompt, "confirm": _as_bool(confirm)})


@tool("review_chapter",
      "审查某章并**落库**（问题清单 + 细纲匹配度都由它写，别的工具写不了）。"
      "审查类请求必须以本工具收尾：先用查证工具把材料看完、自己分析，"
      "再把发现的硬伤通过 findings 传进来——只在回复里分析不落库 = 只说不做。"
      "findings 为空时它自己跑一遍评审。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"},
          "findings": {"type": "array",
                       "description": "人工发现的问题：[{type: unknown_character|"
                                      "timeline|rule|foreshadow|missed_plant|"
                                      "missed_pay|card_mismatch|text|other, "
                                      "detail, quote}]", "items": {"type": "object"}}},
       "required": []},
      roles=("session",), is_write=True)
def _t_review_chapter(ctx: ToolContext, chapter_id: int = 0, findings=None, **_):
    return _run_and_audit(ctx, "review_chapter", "review_chapter",
                          {"chapter_id": chapter_id, "findings": findings})


@tool("archive_chapter",
      "把本章存档写回设定集（摘要/关键事实/时间线/人物状态/伏笔状态机）。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"}},
       "required": []},
      roles=("session",), is_write=True)
def _t_archive_chapter(ctx: ToolContext, chapter_id: int = 0, **_):
    return _run_and_audit(ctx, "archive_chapter", "archive_chapter",
                          {"chapter_id": chapter_id})


@tool("polish_chapter",
      "整章润色（去 AI 味）：只改句式与措辞，不改情节事实/人物/时间/对话语义。"
      "落定后自动终审（匹配度跟着终稿走）。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"}},
       "required": []},
      roles=("session",), is_write=True)
def _t_polish_chapter(ctx: ToolContext, chapter_id: int = 0, **_):
    return _run_and_audit(ctx, "polish_chapter", "polish_chapter",
                          {"chapter_id": chapter_id})


@tool("fix_issue",
      "对某个评审问题做最小修复（登记名册外人物/登记漏账伏笔/手术刀重写段落）。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"},
          "issue": {"type": "string", "description": "问题描述（含证据原句更佳）"}},
       "required": ["issue"]},
      roles=("session",), is_write=True, cheap=True)
def _t_fix_issue(ctx: ToolContext, chapter_id: int = 0, issue: str = "", **_):
    return _run_and_audit(ctx, "fix_issue", "fix_issue",
                          {"chapter_id": chapter_id,
                           "prompt": str(issue or "")[:2000]})


@tool("apply_action",
      "结构类动作的统一执行口（工具面兜底，一个动作一次调用）："
      "create_chapter / delete_chapter（带 confirm）/ set_chapter / move_chapter / "
      "set_novel / set_volume / set_summary / set_facts / set_synopsis / "
      "set_volumes / upsert_bible / delete_bible / replace_foreshadows / search，"
      "以及 write_chapter 等生成类动作。kind 是动作名，其余字段随动作取用。"
      "card=细纲卡 JSON 时字段名必须用规范英文键（别自造，中文键会被忽略）："
      "{title, outline, characters:[], scene, conflict, suspense, turn, "
      "target_words, time_place, "
      "foreshadow_ops:{plant|reinforce|pay:[{name, beat}]}, beats:[{desc, words}]}。",
      {"type": "object", "properties": {
          "kind": {"type": "string", "description": "动作名（如 create_chapter）"},
          "chapter_id": {"type": "integer"},
          "volume_idx": {"type": "integer", "description": "所属卷（建章/调卷用）"},
          "title": {"type": "string"}, "outline": {"type": "string"},
          "name": {"type": "string"}, "category": {"type": "string"},
          "content": {"type": "string"}, "query": {"type": "string"},
          "direction": {"type": "string"}, "confirm": {"type": "boolean"},
          "summary": {"type": "string"}, "facts": {"type": "array"},
          "synopsis": {"type": "string"}, "volumes": {"type": "array"},
          "items": {"type": "array"}, "extras": {"type": "object"},
          "card": {"type": "object", "description": "细纲卡 JSON（create_chapter 可带）"},
          "prompt": {"type": "string"}},
       "required": ["kind"]},
      roles=("session",), is_write=True)
def _t_apply_action(ctx: ToolContext, kind: str = "", **args):
    from . import session as novels_session

    logs: list = []
    # 成败走 _do_action 的结构化返回值——别再从摘要文案关键字反推；
    # should_stop 必须接上 ctx 的钩子（对照 _run_and_audit）——漏传时会话里
    # 点停止对 apply_action 跑的 write_chapter 等重活完全无效
    ok = novels_session._do_action(ctx.storage, ctx.novel_uid,
                                   {"kind": str(kind or ""), **args},
                                   ctx.cfg or {}, None, logs,
                                   should_stop=ctx.should_stop)
    return {"ok": bool(ok), "summary": "；".join(logs) or "已执行"}


# ---------- 记忆与计划：跨会话的智能体自我管理 ----------

@tool("write_note",
      "写工作备忘（跨会话记忆）：当前进度、用户偏好、遗留问题、下一步打算。"
      "append=true 追加到备忘尾部，默认整体覆盖。",
      {"type": "object", "properties": {
          "note": {"type": "string"},
          "append": {"type": "boolean"}},
       "required": ["note"]},
      roles=("session",), is_write=True, cheap=True)
def _t_write_note(ctx: ToolContext, note: str = "", append: bool = False, **_):
    note = str(note or "").strip()[:5000]
    if not note:
        return {"ok": False, "error": "备忘内容不能为空"}
    novel = ctx.storage.get_novel(ctx.novel_uid) or {}
    old = str(novel.get("agent_note") or "")
    new = (old.rstrip() + "\n" + note) if (_as_bool(append) and old) else note
    ctx.storage.update_novel(ctx.novel_uid, agent_note=new)
    return {"ok": True, "note": new[:1500]}


@tool("get_note", "读工作备忘（跨会话记忆）。", {"type": "object", "properties": {},
      "required": []}, roles=("session",))
def _t_get_note(ctx: ToolContext, **_):
    novel = ctx.storage.get_novel(ctx.novel_uid) or {}
    return {"ok": True, "note": str(novel.get("agent_note") or "")[:8000] or "（还没有备忘）"}


@tool("plan_add",
      "往本书生成计划加一条任务。接到「写完第X卷」这类大目标时：先用它拆计划，"
      "再逐项执行、逐项 plan_update 销项。",
      {"type": "object", "properties": {
          "title": {"type": "string", "description": "任务标题（一句话）"},
          "detail": {"type": "string", "description": "验收标准/补充说明（可空）"}},
       "required": ["title"]},
      roles=("session",), is_write=True, cheap=True)
def _t_plan_add(ctx: ToolContext, title: str = "", detail: str = "", **_):
    title = str(title or "").strip()[:200]
    if not title:
        return {"ok": False, "error": "任务标题不能为空"}
    novel = ctx.storage.get_novel(ctx.novel_uid) or {}
    plan = list(novel.get("agent_plan") or [])
    tid = f"{len(plan) + 1}-{int(time.time()) % 100000}"
    plan.append({"id": tid, "title": title,
                 "detail": str(detail or "")[:500], "status": "pending"})
    ctx.storage.update_novel(ctx.novel_uid, agent_plan=plan)
    return {"ok": True, "id": tid, "plan": plan}


@tool("plan_update",
      "更新计划任务状态：pending（在做/待做）/ done（完成）/ dropped（放弃）。",
      {"type": "object", "properties": {
          "id": {"type": "string", "description": "plan_add 返回的任务 id"},
          "status": {"type": "string", "enum": ["pending", "done", "dropped"]}},
       "required": ["id", "status"]},
      roles=("session",), is_write=True, cheap=True)
def _t_plan_update(ctx: ToolContext, id: str = "", status: str = "", **_):
    st = str(status or "").strip()
    if st not in ("pending", "done", "dropped"):
        return {"ok": False, "error": "status 必须是 pending/done/dropped"}
    novel = ctx.storage.get_novel(ctx.novel_uid) or {}
    plan = list(novel.get("agent_plan") or [])
    hit = next((p for p in plan if str(p.get("id")) == str(id)), None)
    if not hit:
        return {"ok": False, "error": f"找不到任务 {id}"}
    hit["status"] = st
    ctx.storage.update_novel(ctx.novel_uid, agent_plan=plan)
    return {"ok": True, "plan": plan}


@tool("plan_list", "读本书生成计划（含状态）。",
      {"type": "object", "properties": {}, "required": []}, roles=("session",))
def _t_plan_list(ctx: ToolContext, **_):
    novel = ctx.storage.get_novel(ctx.novel_uid) or {}
    return {"ok": True, "plan": novel.get("agent_plan") or []}


@tool("get_book_state",
      "查本书全局进度与风险：未写章节、遗留审查问题、悬空伏笔、备忘与计划。"
      "接大目标/开工前先查它，别凭印象猜进度。",
      {"type": "object", "properties": {}, "required": []}, roles=("session",))
def _t_get_book_state(ctx: ToolContext, **_):
    from .. import novels as nm

    rows = ctx.storage.list_chapters(ctx.novel_uid, with_body=False)
    novel = ctx.storage.get_novel(ctx.novel_uid) or {}
    open_fbs = nm.open_foreshadows(ctx.storage, ctx.novel_uid)
    must = [f for f in open_fbs if nm.fb_must_pay(f.get("strength"))]
    return {
        "ok": True,
        "title": novel.get("title") or "",
        "chapters": len(rows),
        "unwritten": [{"chapter_id": r["id"], "title": r.get("title") or ""}
                      for r in rows if not (r.get("word_count") or 0)][:30],
        "chapters_with_issues": [
            {"chapter_id": r["id"], "count": len(r.get("issues") or [])}
            for r in rows if r.get("issues")][:30],
        "open_foreshadows": [f["name"] for f in open_fbs][:30],
        "must_pay_foreshadows": [f["name"] for f in must][:30],
        "plan": novel.get("agent_plan") or [],
        "note": str(novel.get("agent_note") or "")[:2000] or "（还没有备忘）",
    }


@tool("auto_write",
      "目标驱动自动续写：交给引擎逐章闭环推进（细纲→正文→评审→存档），"
      "断点可续、额度用满自己停、卷末跑全书审读再停。接到「继续写/写完这卷」"
      "这类目标就调它，别一章一章手动催。",
      {"type": "object", "properties": {
          "goal": {"type": "string", "description": "目标，如「写完第一卷」"},
          "volume_idx": {"type": "integer", "description": "只写某卷（0=不限）"},
          "max_chapters": {"type": "integer",
                           "description": "本轮最多推进几章，默认 5"}},
       "required": []},
      roles=("session",), is_write=True, cheap=True)
def _t_auto_write(ctx: ToolContext, goal: str = "", volume_idx: int = 0,
                  max_chapters: int = 5, **_):
    from . import run as novels_run
    try:
        run = novels_run.start(
            ctx.storage, ctx.novel_uid, ctx.cfg or {}, None,
            goal=str(goal or "")[:200],
            volume_idx=int(volume_idx or 0),
            max_chapters=max(1, min(50, int(max_chapters or 5))))
    except (RuntimeError, TypeError, ValueError) as e:
        return {"ok": False, "error": str(e)}
    return {"ok": True, "run_id": run["id"],
            "summary": f"自动续写已开跑（run {run['id']}，"
                       f"限额 {run.get('max_chapters')} 章，断点可续）"}


@tool("stop_auto_run", "叫停自动续写（当前章收尾后停，不撕烂正在写的章）。",
      {"type": "object", "properties": {}, "required": []},
      roles=("session",), cheap=True)
def _t_stop_auto_run(ctx: ToolContext, **_):
    from . import run as novels_run
    stopped = novels_run.stop(ctx.novel_uid)
    return {"ok": True, "stopped": stopped,
            "summary": "自动续写已叫停（当前章收尾后停）" if stopped
                       else "没有在跑的续写任务"}


@tool("book_review",
      "全书审读（卷末复盘）：跨章一致性检查（时间线/人物漂移/伏笔埋收顺序/"
      "硬规则/赶结局或拖戏），报告落库、健康度可见。卷末或用户说「帮我看看全书」时用。",
      {"type": "object", "properties": {}, "required": []},
      roles=("session",), is_write=True)
def _t_book_review(ctx: ToolContext, **_):
    return _run_and_audit(ctx, "book_review", "book_review", {})


@tool("note_preference",
      "记住用户偏好（写作风格/禁忌/习惯）——用户说「以后都…」「别再…」时调它，"
      "记下后每次写作都会带上。",
      {"type": "object", "properties": {
          "note": {"type": "string", "description": "偏好一句话"}},
       "required": ["note"]},
      roles=("session",), is_write=True, cheap=True)
def _t_note_preference(ctx: ToolContext, note: str = "", **_):
    note = str(note or "").strip()[:300]
    if not note:
        return {"ok": False, "error": "note 不能为空"}
    novel = ctx.storage.get_novel(ctx.novel_uid) or {}
    prefs = (list(novel.get("agent_prefs") or [])
             + [{"at": int(time.time()), "kind": "explicit",
                 "scope": "tool", "note": note}])[-200:]
    ctx.storage.update_novel(ctx.novel_uid, agent_prefs=prefs)
    return {"ok": True, "summary": "偏好已记住：" + note[:60]}


def _clean_llm_piece(text: str) -> str:
    """剥掉模型可能加的围栏/外层引号，只留改写正文。"""
    t = (text or "").strip()
    if t.startswith("```"):
        t = t.split("\n", 1)[-1]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    t = t.strip()
    if len(t) >= 2 and t[0] == t[-1] and t[0] in ("「", "『", '"', "'"):
        t = t[1:-1].strip()
    return t


# ---------- 确定性质量检查（零 LLM）：状态机闸门 + 只读工具双暴露 ----------

def quality_checks(storage, novel_uid: str, chapter_id: int) -> dict:
    """黑名单/字数/长段/Markdown 结构的确定性体检。

    返回 {"ok": bool, "issues": [{type,detail,evidence}]}——issue 形状与
    评审 misses 对齐，可直接并入 verdict。"""
    import re as _re
    ch = storage.get_chapter(int(chapter_id or 0))
    if not ch or ch.get("novel_uid") != novel_uid:
        return {"ok": False, "issues": [{"type": "text", "detail": "章节不存在",
                                         "evidence": ""}]}
    body = ch.get("body") or ""
    issues: list[dict] = []
    if len(body.strip()) < 50:
        issues.append({"type": "text", "detail": "正文为空或过短（<50字）",
                       "evidence": body.strip()[:100]})
    card = ch.get("card") or {}
    try:
        target = int(card.get("target_words") or 0)
    except (TypeError, ValueError):
        target = 0
    wc = int(ch.get("word_count") or 0)
    if target > 0 and wc and (wc < target * 0.9 or wc > target * 1.1):
        issues.append({"type": "outline",
                       "detail": f"字数 {wc} 超出目标 {target} 的 ±10%",
                       "evidence": f"当前 {wc} 字 / 目标 {target} 字"})
    # 网文排版：单段超过 240 字（两个换行分段）= 长段违规，最多报 3 条
    long_seen = 0
    for para in _re.split(r"\n\s*\n|\n(?![　 ])", body):
        p = para.strip()
        if len(p) > 240:
            long_seen += 1
            if long_seen <= 3:
                issues.append({"type": "text",
                               "detail": "存在超长段落（>240字），网文要求短段高频换行",
                               "evidence": p[:120] + "…"})
    if _re.search(r"(?m)^#{1,3} |^\s*\*\*", body):
        m = _re.search(r"(?m)^.{0,40}$", body)
        issues.append({"type": "text", "detail": "正文含 Markdown 标题/加粗（禁用）",
                       "evidence": (m.group(0) if m else "")[:80]})
    # 陈词黑名单（与铁律 7 同口径，评审漏报也兜住）
    from . import scan_ai_cliches, scan_repetition
    issues.extend(scan_ai_cliches(body))
    issues.extend(scan_repetition(body))
    return {"ok": not issues, "issues": issues[:16]}


@tool("run_quality_checks",
      "跑确定性体检报告（陈词黑名单/字数±10%/长段/Markdown违规）。"
      "评审前先跑它拿硬指标，可节省你逐项肉眼核对；只读报告，不改正文。",
      {"type": "object", "properties": {
          "chapter_id": {"type": "integer"}},
       "required": ["chapter_id"]},
      roles=("critic", "writer"))
def _t_run_quality_checks(ctx: ToolContext, chapter_id: int = 0, **_):
    cid = int(chapter_id or 0) or ctx.chapter_id
    return quality_checks(ctx.storage, ctx.novel_uid, cid)


# ---------- 联网检索：仅 Researcher；未配置自动降级不阻塞 ----------

@tool("web_search",
      "联网搜索（仅资料研究角色）。返回 [{title,url,snippet}]；"
      "未配置或失败时返回空结果+提示，此时按离线写作继续，不要臆造来源。",
      {"type": "object", "properties": {
          "query": {"type": "string"},
          "k": {"type": "integer", "description": "返回条数，默认 5"}},
       "required": ["query"]},
      roles=("researcher",))
def _t_web_search(ctx: ToolContext, query: str = "", k: int = 5, **_):
    import urllib.error
    import urllib.request
    query = str(query or "").strip()[:200]
    if not query:
        return {"ok": False, "error": "query 不能为空"}
    cfg = ctx.storage.get_setting("search") or {}
    provider = str(cfg.get("provider") or "").lower()
    api_key = str(cfg.get("api_key") or "")
    if not api_key:
        return {"ok": True, "results": [],
                "notice": "检索不可用：未配置搜索 API（设置里填写 provider/api_key）"}
    try:
        k = max(1, min(10, int(k)))
    except (TypeError, ValueError):
        k = 5
    if provider == "tavily":
        req = urllib.request.Request(
            "https://api.tavily.com/search",
            data=json.dumps({"api_key": api_key, "query": query,
                             "max_results": k}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read(400_000).decode("utf-8", "replace"))
        results = [{"title": r.get("title") or "", "url": r.get("url") or "",
                    "snippet": _clip(r.get("content") or "", 400)}
                   for r in (data.get("results") or [])[:k]]
    else:   # 默认 serper（Google）
        req = urllib.request.Request(
            "https://serper.dev/search",
            data=json.dumps({"q": query, "num": k}).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "X-API-KEY": api_key}, method="POST")
        with urllib.request.urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read(400_000).decode("utf-8", "replace"))
        results = [{"title": r.get("title") or "", "url": r.get("link") or "",
                    "snippet": _clip(r.get("snippet") or "", 400)}
                   for r in (data.get("organic") or [])[:k]]
    return {"ok": True, "results": results, "provider": provider or "serper"}

