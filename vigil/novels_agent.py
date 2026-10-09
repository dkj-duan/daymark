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

log = logging.getLogger("vigil.novel_agent")

# 角色 → 单次 run 的工具调用上限（每章总闸由调用方预算再收一层）
DEFAULT_BUDGET = {"planner": 6, "writer": 8, "critic": 12,
                  "archivist": 6, "researcher": 10, "session": 8}
MAX_TURNS = 6                 # 工具轮次（含最后一轮产出）
RESULT_CHARS = 4000           # 单条工具结果截断（≈2k token）
PREVIEW_CHARS = 200           # 事件预览长度
FAIL_CIRCUIT = 3              # 同工具连续失败熔断

# 人物命运级变更：工具拒绝直接写，返回提案要求人工确认（HITL）。
# 「死」单字也拦（撞死/病死/战死都算）；误伤（如「死守」）由人工确认兜底。
_FATE_KEYS = ("死", "杀死", "杀了", "牺牲", "重伤", "残废", "断绝", "决裂",
              "退场", "消失", "退出")

# 正文手术刀：直接改 novel_chapters.body，审计 target_kind="body"。
# cheap=True 表示不计入工具预算（本地字符串运算，可一轮连改多处）。
BODY_EDIT_TOOLS = frozenset(
    {"edit_text", "insert_text", "delete_text", "set_body", "revise_passage"})

# 会话动作 kind（在 novels_session._do_action 执行，不是 function tool）。
# 模型偶尔把它们当工具调用，dispatch 时给出可执行纠错提示。
_SESSION_ACTION_KINDS = frozenset({
    "write_chapter", "revise_chapter", "continue_chapter", "plan_chapter",
    "gen_synopsis", "gen_volumes", "gen_bible", "review_chapter",
    "archive_chapter", "set_synopsis", "set_volumes", "search",
    "edit_chapter", "insert_text", "delete_text", "revise_passage",
})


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

    session（会话智能体）可见全部只读工具——它自己定位查证，
    写操作走动作（action）而非原始写工具。"""
    out = []
    for t in TOOL_REGISTRY.values():
        if role in t.roles or (role == "session" and not t.is_write):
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
            action_hint = ("——这是动作名，不是工具：请写进最终 JSON 的 "
                           '"actions":[{"kind":"..."}]，不要 tool_call')
        return {"ok": False, "error": f"未知工具 {name}{action_hint}"}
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
                  on_progress=None, on_content=None) -> dict:
    """角色内工具循环：LLM→tool_calls→dispatch→回填→…→产出正文。

    返回 {"text", "events", "calls", "body_writes", "degraded", "error",
    "reasoning"}。body_writes = 本轮成功落库的正文手术刀次数（调用方据此
    判断是否还要用最终文本覆盖 body）。cheap 工具不占 calls 预算。
    on_event(ev) 每次工具调用触发；on_progress(reasoning) 每轮 LLM 返回后
    触发（思考流实时推送）；on_content(text) 终稿逐块实时推送（流式打字）。
    tools 不可用/角色无工具时退化为单次 llm_call。"""
    from . import reports

    schemas = visible_tools_schema(role)
    if not schemas:
        text, err = reports.llm_call(messages, cfg, temperature=temperature,
                                     max_tokens=max_tokens)
        return {"text": text or "", "events": [], "calls": 0, "body_writes": 0,
                "degraded": False, "error": err, "reasoning": ""}

    budget = int(max_calls if max_calls is not None
                 else DEFAULT_BUDGET.get(role, 8))
    log.info("工具循环开始 role=%s 工具=[%s] 预算=%d 轮次≤%d",
             role, ",".join((s.get("function") or {}).get("name") or "?"
                            for s in schemas), budget, max_turns)
    msgs = list(messages)
    events: list[dict] = []
    cache: dict = {}
    failures: dict = {}
    think_parts: list[str] = []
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

    for _turn in range(max_turns):
        turn_kw = {}
        if on_content:
            turn_kw["on_content"] = on_content
        msg, err = reports.llm_tool_turn(
            msgs, cfg, tools=schemas,
            temperature=temperature, max_tokens=max_tokens, **turn_kw)
        if err:
            return {"text": "", "events": events, "calls": calls,
                    "body_writes": body_writes, "degraded": True, "error": err,
                    "reasoning": "".join(think_parts)}
        if msg.get("reasoning"):
            think_parts.append(str(msg["reasoning"]))
            _progress()
        tcs = msg.get("tool_calls") or []
        if not tcs:
            log.info("工具循环结束 role=%s 调用=%d body写=%d degraded=%s 正文=%d字",
                     role, calls, body_writes, degraded,
                     len(msg.get("content") or ""))
            return {"text": msg.get("content") or "", "events": events,
                    "calls": calls, "body_writes": body_writes,
                    "degraded": degraded, "error": None,
                    "reasoning": "".join(think_parts)}
        msgs.append(msg)
        for tc in tcs:
            name = ((tc.get("function") or {}).get("name") or "?")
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
                "event": "tool_call", "role": role,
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
            "reasoning": "".join(think_parts)}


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
    from .novels import open_foreshadows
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
            for r in ctx.storage.list_chapters(ctx.novel_uid)]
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
          "length": {"type": "integer", "description": "本片长度，默认 1500，上限 3000"}},
       "required": ["chapter_id"]},
      roles=("writer", "critic", "archivist"))
def _t_get_chapter_text(ctx: ToolContext, chapter_id: int = 0,
                        offset: int = 0, length: int = 1500, **_):
    ch = ctx.storage.get_chapter(int(chapter_id or 0))
    if not ch or ch.get("novel_uid") != ctx.novel_uid:
        return {"ok": False, "error": "章节不存在"}
    body = ch.get("body") or ""
    try:
        off = max(0, int(offset))
    except (TypeError, ValueError):
        off = 0
    try:
        ln = max(50, min(3000, int(length)))
    except (TypeError, ValueError):
        ln = 1500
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
      "登记新伏笔（自动分配 FB 编号并置 planted）。只登记后文还会回来牵动剧情的钩子；"
      "一次性道具/只影响本章的悬念不要登记。",
      {"type": "object", "properties": {
          "name": {"type": "string", "description": "伏笔名（简短）"},
          "content": {"type": "string", "description": "伏笔内容"},
          "plant_beat": {"type": "string", "description": "本章的埋设画面（物件/动作/台词）"},
          "pay_beat": {"type": "string", "description": "建议的回收揭示（可空）"},
          "strength": {"type": "integer", "description": "1-10：点缀1-4/卷级5-7/主线8-10"},
          "suggest_pos": {"type": "string", "description": "建议回收位置，如「10-15章后」"}},
       "required": ["name", "content"]},
      roles=("writer", "planner", "archivist"), is_write=True)
def _t_register_foreshadow(ctx: ToolContext, name: str = "", content: str = "",
                           plant_beat: str = "", pay_beat: str = "",
                           strength: int = 5, suggest_pos: str = "", **_):
    from .novels import chapter_global_no, next_fb_no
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
    extras = {"status": "planted", "fb": fb, "strength": s,
              "planted_ch": ch_no or None,
              "plant_beat": str(plant_beat or "")[:500],
              "pay_beat": str(pay_beat or "")[:500],
              "suggest_pos": str(suggest_pos or "")[:100]}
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
    if any(k in state for k in _FATE_KEYS):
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
    from . import reports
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
    from .novels import scan_ai_cliches
    issues.extend(scan_ai_cliches(body))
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

