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
MAX_ACTIONS = 6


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
    "你是本书的驻场写作智能体，像一个懂上下文的搭档。用户会用自然语言提要求"
    "（改哪一章、写什么、搭框架、调整设定……），你要**自己判断该做什么**。\n"
    "先用工具查证（章节列表/摘要/正文检索/设定），再行动。\n"
    "最终输出**一个 JSON 对象**（不要 Markdown 代码块）：\n"
    '{"reply":"给用户的话（简短、像搭档说话）",'
    '"actions":[{"kind":"..."}]}\n'
    "actions 可为空（纯聊天/答疑）。可选 kind：\n"
    "- write_chapter {chapter_id?, prompt}：写/重写某一章正文（prompt=具体要求）\n"
    "- revise_chapter {chapter_id?, prompt}：基于现稿定向修改\n"
    "- continue_chapter {chapter_id?, prompt?}：在现稿后续写\n"
    "- plan_chapter {chapter_id?, volume_idx?}：起草/补章节细纲卡\n"
    "- gen_synopsis {prompt?}：起草总纲；gen_volumes {prompt?}：分卷大纲\n"
    "- gen_bible {prompt?}：生成人物/世界观/伏笔设定\n"
    "- review_chapter {chapter_id?}：评审出问题清单\n"
    "- archive_chapter {chapter_id?}：存档（写回设定集）\n"
    "- set_synopsis {synopsis} / set_volumes {volumes}：用户明确给内容时直接写入\n"
    "- search {query}：全文检索本书\n"
    "定位规则：「第 N 章」按上方全局序号；「上一章/最新章」=最后一章；"
    "没指明章节时优先空章，其次最后一章。\n"
    "用户粘贴正文片段/引句并说「不满意」时：先用 search 定位片段属于哪一章，"
    "再用 revise_chapter 带上该片段与修改要求定向修（不要泛泛重写全书）。\n"
    "要求写/改正文却没指明内容时，在 reply 里先问清再行动（actions 留空）。"
    "一轮最多 6 个动作；能一次办完就别挤牙膏。\n"
    "搭建整书流程（用户说「搭框架/生成大纲」时）：按 总纲→设定→卷纲→细纲 "
    "分步出动作，每步完成后在 reply 里让用户确认再走下一步（actions 只放当前步）。"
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


def _apply_bible(storage, novel_uid: str, data: dict) -> str:
    """人物/世界观/伏笔 JSON → 落设定集（与搭建向导同口径）。"""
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
    return f"设定集：人物 {n_c} · 世界观 {n_w} · 伏笔 {n_f}"


def _do_action(storage, novel_uid: str, act: dict, cfg: dict, scene: dict,
               logs: list) -> None:
    """执行单个动作；结果摘要 push 进 logs（并入回复）。"""
    from . import novels as nm
    from . import reports

    kind = str(act.get("kind") or "").strip()
    prompt = str(act.get("prompt") or "")[:2000]
    t0 = time.monotonic()
    try:
        if kind in ("write_chapter", "revise_chapter", "continue_chapter"):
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
                logs.append(f"设定生成失败：{err}")
                return
            data = nm.parse_json_block(text) or {}
            if not (data.get("characters") or data.get("worlds")):
                logs.append("设定解析失败")
                return
            if not data.get("foreshadows"):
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
                    data["foreshadows"] = fd.get("foreshadows") or []
            logs.append(_apply_bible(storage, novel_uid, data))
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


def run_session_turn(storage, novel_uid: str, session_id: int,
                     user_text: str, cfg: dict, scene: dict,
                     on_event=None, on_progress=None,
                     on_content=None) -> dict:
    """跑一轮会话：工具查证 → 模型给 reply+actions → 执行 → 拼摘要。

    返回 {"reply", "events"}。消息持久化由调用方（API 层）负责 user 侧，
    本函数负责 assistant 侧落库。"""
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

    ctx = na.ToolContext(storage=storage, novel_uid=novel_uid, run_id="session")
    out = na.run_tool_loop(ctx, "session", msgs, cfg,
                           on_event=on_event, on_progress=on_progress)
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
    plan_kinds = [str(a.get("kind") or "?") for a in actions[:MAX_ACTIONS]]
    if plan_kinds:
        log.info("会话动作计划：%s", ",".join(plan_kinds))
    for act in actions[:MAX_ACTIONS]:
        t0 = time.monotonic()
        brief = json.dumps(
            {k: (str(act.get(k))[:80] if k == "prompt" else act.get(k))
             for k in ("kind", "chapter_id", "query", "prompt")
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
                       "cached": False, "write": True})
        if on_event:
            try:
                on_event(events[-1])
            except Exception:   # noqa: BLE001
                pass

    if logs:
        reply = reply.rstrip() + "\n" + "\n".join(f"· {x}" for x in logs)
    log.info("会话轮次结束 session=%s 动作=%d 回复=%d字 事件=%d",
             session_id, min(len(actions), MAX_ACTIONS), len(reply),
             len(events))
    storage.add_session_msg(session_id, "assistant", reply, events)
    return {"reply": reply, "events": events}
