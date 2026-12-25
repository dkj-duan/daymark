"""统一 AI @ 上下文引用装配器：按需抓取本机只读摘要并严格裁剪预算。

绝不输出 API Key / 密码 / 私钥 / 抓包 Authorization 或 Cookie 头。
"""
from __future__ import annotations

import datetime
import logging

log = logging.getLogger("vigil.ai_context")

SOURCES = (
    ("todos", "未完成待办"),
    ("inbox", "待整理收件箱"),
    ("notes", "最近笔记"),
    ("git", "今日 Git / 日报记录"),
    ("devlog", "近期开发日志"),
    ("monitors", "站点监控状态"),
    ("memory", "今日屏幕活动"),
    ("proxy_errors", "最近抓包异常"),
    ("github_favs", "GitHub 关注仓库"),
    ("clipboard", "最近剪贴板文本"),
)


def list_sources() -> list[dict]:
    return [{"key": k, "label": label} for k, label in SOURCES]


def build_context(storage, keys: list[str], budget_chars: int = 6000) -> dict:
    """把勾选的 @ 上下文源拼装成 Markdown 片段，总量受 budget_chars 限制。"""
    budget = max(500, min(24000, int(budget_chars or 6000)))
    chosen = [str(k).strip() for k in (keys or []) if str(k).strip()]
    blocks = []
    used = 0
    per_source = max(400, budget // max(1, len(chosen)))
    today = datetime.date.today().isoformat()

    for key in chosen:
        if used >= budget:
            break
        text = ""
        try:
            if key == "todos":
                rows = [t for t in (storage.todos(view="all", limit=80) or []) if not t.get("done")]
                if rows:
                    text = "### @未完成待办\n" + "\n".join(
                        f"- {t.get('title')}" + (f"（截止 {t.get('due_at')}）" if t.get("due_at") else "")
                        for t in rows[:30]
                    )
            elif key == "inbox":
                res = storage.list_inbox_items("pending", "", 20, 0) or {}
                items = res.get("items") or []
                if items:
                    text = "### @待整理收件箱\n" + "\n".join(
                        f"- [{it.get('source')}] {it.get('title')}：{str(it.get('preview') or '')[:80]}"
                        for it in items
                    )
            elif key == "notes":
                rows = storage.recent_notes(limit=10) or []
                if rows:
                    text = "### @最近笔记\n" + "\n".join(
                        f"- {n.get('title') or '未命名'}（{n.get('word_count', 0)} 字）"
                        for n in rows
                    )
            elif key == "git":
                rows = storage.report_entries(day=today, order="desc", limit=40) or []
                if rows:
                    text = f"### @今日记录与提交（{today}）\n" + "\n".join(
                        f"- [{e.get('source')}] {e.get('title') or str(e.get('content') or '')[:90]}"
                        for e in rows
                    )
            elif key == "devlog":
                rows = storage.list_devlogs(limit=5) or []
                if rows:
                    text = "### @近期开发日志\n" + "\n".join(
                        f"- {d.get('day')} {d.get('title') or ''}：{str(d.get('excerpt') or d.get('body') or '')[:160]}"
                        for d in rows
                    )
            elif key == "github_favs":
                favs = storage.gh_fav_list() or []
                if favs:
                    text = "### @GitHub 关注仓库\n" + "\n".join(
                        f"- {f.get('repo')}（★{f.get('stars') or 0}"
                        + (f"，{f.get('latest_release')}" if f.get("latest_release") else "")
                        + f"）：{str(f.get('desc') or '')[:90]}"
                        for f in favs[:15]
                    )
            elif key == "clipboard":
                clips = storage.clipboard_items(limit=12) or []
                texts = [
                    str(c.get("content") or c.get("text_preview") or "").strip()
                    for c in clips if c.get("kind") == "text"
                ]
                safe_texts = [
                    t[:120].replace("\n", " ") for t in texts
                    if t and not any(k in t.lower() for k in ("password", "secret", "token=", "bearer ", "-----begin "))
                ][:8]
                if safe_texts:
                    text = "### @最近剪贴板文本\n" + "\n".join(f"- {t}" for t in safe_texts)
            elif key == "monitors":
                mons = storage.list_monitors() or []
                incs = storage.incidents(limit=10) or []
                parts = [f"- {m.get('name') or m.get('target')} ({m.get('target')})" for m in mons[:20]]
                if incs:
                    parts.append("最近告警：" + "；".join(
                        f"{i.get('monitor_name') or i.get('monitor_id')}={i.get('detail') or i.get('state')}"
                        for i in incs[:6]
                    ))
                if parts:
                    text = "### @站点监控\n" + "\n".join(parts)
            elif key == "memory":
                rows = storage.activity_day(today) or []
                totals = {}
                for r in rows:
                    app = str(r.get("app") or r.get("process") or "未知应用")
                    totals[app] = totals.get(app, 0) + int(r.get("duration_sec") or r.get("seconds") or 0)
                if totals:
                    ranked = sorted(totals.items(), key=lambda x: -x[1])[:10]
                    text = f"### @今日屏幕活动（{today}）\n" + "\n".join(
                        f"- {k}：{round(v / 60)} 分钟" for k, v in ranked if v >= 30
                    )
            elif key == "proxy_errors":
                from .tools import proxy_engine
                svc = getattr(proxy_engine, "get_shared", None)
                flows = svc().list_flows(0).get("items", []) if svc else []
                bad = [f for f in flows if f.get("state") == "error" or (f.get("status_code") or 0) >= 400][-15:]
                if bad:
                    text = "### @最近抓包异常\n" + "\n".join(
                        f"- {f.get('method')} {f.get('status_code') or 'ERR'} {f.get('host')}{f.get('path')} {f.get('error') or ''}".strip()
                        for f in bad
                    )
        except Exception as exc:
            log.warning("AI 上下文源 %s 读取失败：%s", key, exc)
        if text:
            clipped = text[: min(per_source, budget - used)]
            blocks.append(clipped)
            used += len(clipped)

    merged = "\n\n".join(blocks)
    return {
        "context": merged,
        "chars": len(merged),
        "sources": list_sources(),
    }
