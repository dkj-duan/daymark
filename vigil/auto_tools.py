"""自动化 AI 的工具箱与确定性执行器：
1. 变量模板渲染（{{today}} / {{upstream}} / {{n1.json.data.count}}）；
2. 零 Token 规则型条件分支（contains / regex / http_ok / json_equals / json_gt …）；
3. 数据处理节点（transform：JSON 提取 / 正则提取 / 行过滤 / HTML 去标签 / 模板拼装）；
4. 批量循环节点（foreach：按行或 JSON 数组逐项执行模板/待办/收件箱/HTTP GET/AI）；
5. 统一业务只读数据源格式化（local_fetch 预设与 AI 查证工具共用唯一实现）；
6. 运行期只读工具（11 个）与编排/对话期只读探测工具（7 个）；
7. Token 用量统计（优先取接口返回的真实 usage，缺省时按字符估算）。

安全边界：
- 所有只读文件/Git 操作一律走调用方传入的 path_reject_reason + guard_dirs；
- 所有 SQL 查询一律走 auto_sql（单条 SELECT，屏蔽凭据表）；
- 抓包异常读取只输出 method / status / host / path / error，绝不输出敏感头或凭据；
- probe_http_get 仅支持 http(s)、超时 8s、响应截断，禁止携带本机密钥。
"""
from __future__ import annotations

import datetime as _dt
import html
import json
import logging
import re
import subprocess
import urllib.error
import urllib.request
from typing import Any

from . import auto_sql
from .context_budget import estimate_tokens

log = logging.getLogger("vigil.auto_tools")

_CREATE_NO_WINDOW = 0x08000000 if __import__("os").name == "nt" else 0

_WEEKDAYS_ZH = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_RE_TEMPLATE = re.compile(r"\{\{\s*([^{}\n]{1,120}?)\s*\}\}")
_RE_HTTP_PREFIX = re.compile(r"^HTTP\s+(\d{3})\s*\r?\n", re.I)
_RE_SCRIPT_STYLE = re.compile(r"(?is)<(script|style)\b[^>]*>.*?</\1>")
_RE_HTML_TAG = re.compile(r"<[^>]+>")


# ==================== JSON / 模板渲染 ====================


def _strip_fence(text: str) -> str:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", raw)
        raw = re.sub(r"\s*```\s*$", "", raw).strip()
    return raw


def extract_http_status(text: str) -> int | None:
    """从 http_fetch 产出前缀（HTTP 200\\n...）中提取状态码。"""
    match = _RE_HTTP_PREFIX.match(str(text or "").strip())
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def extract_json_payload(text: str) -> Any:
    """尽量把上游文本解析为 JSON（自动跳过 HTTP 状态码前缀与代码围栏）。"""
    raw = str(text or "").strip()
    if not raw:
        return None
    raw = _RE_HTTP_PREFIX.sub("", raw, count=1).strip()
    raw = _strip_fence(raw)
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (ValueError, TypeError):
        pass
    # 容忍前后夹杂说明文字：尝试从第一个 { 或 [ 解出完整对象
    for idx, ch in enumerate(raw):
        if ch in "{[":
            try:
                val, _ = json.JSONDecoder().raw_decode(raw, idx)
                return val
            except ValueError:
                continue
    return None


def lookup_json_path(obj: Any, path: str) -> tuple[bool, Any]:
    """点号 + 下标路径取值，例如 `data.items.0.title` 或 `items[0].name`。"""
    expr = str(path or "").strip()
    if not expr:
        return True, obj
    if expr.startswith("$."):
        expr = expr[2:]
    elif expr == "$":
        return True, obj
    tokens = [t for t in re.split(r"\.|\[|\]", expr) if t != ""]
    cur = obj
    for tok in tokens:
        if isinstance(cur, dict):
            if tok not in cur:
                return False, None
            cur = cur[tok]
        elif isinstance(cur, list):
            try:
                idx = int(tok)
            except ValueError:
                return False, None
            if idx < -len(cur) or idx >= len(cur):
                return False, None
            cur = cur[idx]
        else:
            return False, None
    return True, cur


def _stringify_val(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, (dict, list)):
        return json.dumps(val, ensure_ascii=False)
    return str(val)


def _resolve_vault_ref(storage, expr: str) -> str | None:
    """解析 `vault.<条目名或ID>` / `vault.<条目名或ID>.username` / `.password`。

    密码库未解锁时抛出明确 RuntimeError；解析结果绝不落盘，仅在当次运行内存使用。
    """
    if storage is None:
        return None
    ref = expr[len("vault."):].strip()
    if not ref:
        return None
    field = "password"
    if ref.endswith(".username"):
        field, ref = "username", ref[:-len(".username")].strip()
    elif ref.endswith(".password"):
        field, ref = "password", ref[:-len(".password")].strip()
    elif ref.endswith(".url"):
        field, ref = "url", ref[:-len(".url")].strip()
    if not ref:
        return None
    from . import passwords as pw_mod
    try:
        listed = pw_mod.list_entries(storage)
    except pw_mod.PasswordError as exc:
        if exc.code == "locked":
            raise RuntimeError(f"引用了密码库凭据 {{{{{expr}}}}}，请先解锁「密码管理」后再执行") from exc
        raise RuntimeError(f"读取密码库失败：{exc.message}") from exc
    target_id = ""
    for it in listed.get("items") or []:
        if str(it.get("id") or "") == ref or str(it.get("title") or "").strip() == ref:
            target_id = str(it["id"])
            break
    if not target_id:
        raise RuntimeError(f"密码库中未找到条目「{ref}」")
    entry = pw_mod.get_entry(storage, target_id)
    return str(entry.get(field) or "")


def mask_secrets_with_bag(text: str, secret_bag: set[str] | None) -> str:
    """把运行期从密码库解析出来的明文凭据统一脱敏为 ***，绝不进入步骤日志与产出。"""
    s = str(text or "")
    if not s or not secret_bag:
        return s
    for sec in sorted(secret_bag, key=len, reverse=True):
        if sec and len(sec) >= 3 and sec in s:
            s = s.replace(sec, "***")
    return s


def render_templates(text: str, *, outputs: dict | None = None,
                     upstream: str = "", extra: dict | None = None,
                     now: _dt.datetime | None = None,
                     storage=None, secret_bag: set[str] | None = None) -> str:
    """渲染安全变量模板。未识别的占位符原样保留，避免误伤 JSON/正则/代码。

    支持：
      - {{today}} / {{yesterday}} / {{now}} / {{weekday}}
      - {{upstream}}
      - {{n1}} / {{n1.text}}
      - {{n1.json.a.b.0}} / {{upstream.json.data.count}}
      - {{vault.<条目标题或ID>}} / {{vault.<条目>.username}}（运行期解出并自动登记脱敏）
      - extra 里的自定义变量（如 foreach 中的 {{item}} / {{index}} / {{item.field}}）
    """
    raw = str(text or "")
    if "{{" not in raw:
        return raw
    dt = now or _dt.datetime.now()
    outs = outputs if isinstance(outputs, dict) else {}
    ext = extra if isinstance(extra, dict) else {}
    builtin = {
        "today": dt.date().isoformat(),
        "yesterday": (dt.date() - _dt.timedelta(days=1)).isoformat(),
        "now": dt.strftime("%Y-%m-%d %H:%M:%S"),
        "date": dt.date().isoformat(),
        "time": dt.strftime("%H:%M"),
        "weekday": _WEEKDAYS_ZH[dt.weekday()],
    }

    def _replace(match: re.Match) -> str:
        expr = match.group(1).strip()
        if not expr:
            return match.group(0)
        if expr in builtin:
            return builtin[expr]
        if expr in ext:
            return _stringify_val(ext[expr])
        if expr.startswith("vault.") and storage is not None:
            val = _resolve_vault_ref(storage, expr)
            if val is not None:
                if secret_bag is not None and val and not expr.endswith(".url"):
                    secret_bag.add(val)
                return val
        if expr.startswith("item.") and "item" in ext:
            item_obj = ext["item"]
            if not isinstance(item_obj, (dict, list)):
                item_obj = extract_json_payload(str(item_obj))
            if item_obj is not None:
                found, val = lookup_json_path(item_obj, expr[5:])
                return _stringify_val(val) if found else ""
        if expr == "upstream":
            return str(upstream or "")
        if expr.startswith("upstream.json"):
            path = expr[len("upstream.json"):].lstrip(".")
            obj = extract_json_payload(upstream)
            if obj is None:
                return ""
            found, val = lookup_json_path(obj, path)
            return _stringify_val(val) if found else ""
        if expr in outs:
            return _stringify_val(outs[expr])
        if ".text" in expr:
            nid, _, suffix = expr.partition(".text")
            if not suffix and nid in outs:
                return _stringify_val(outs[nid])
        if ".json" in expr:
            nid, _, rest = expr.partition(".json")
            if nid in outs:
                path = rest.lstrip(".")
                obj = extract_json_payload(outs[nid])
                if obj is None:
                    return ""
                found, val = lookup_json_path(obj, path)
                return _stringify_val(val) if found else ""
        return match.group(0)

    return _RE_TEMPLATE.sub(_replace, raw)


# ==================== 规则型条件分支 ====================


def _to_number(val: Any) -> float | None:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    text = str(val or "").strip().replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def eval_rule_condition(params: dict, data: str) -> tuple[bool, str]:
    """零 Token 确定性条件判断。返回 (是否满足, 简洁说明)。"""
    op = str((params or {}).get("operator") or "not_empty").strip()
    expected = str((params or {}).get("value") or "")
    field_path = str((params or {}).get("field_path") or "").strip()
    text = str(data or "")

    if op == "is_empty":
        ok = not text.strip() or text.strip() in (
            "（查询无结果）", "（该时间范围内没有提交记录）",
            "当前没有未完成的待办。", "收件箱为空（没有待整理条目）。",
        )
        return ok, "上游数据为空" if ok else f"上游数据非空（{len(text)} 字）"
    if op == "not_empty":
        empty = not text.strip() or text.strip() in (
            "（查询无结果）", "（该时间范围内没有提交记录）",
            "当前没有未完成的待办。", "收件箱为空（没有待整理条目）。",
        )
        return not empty, f"上游数据非空（{len(text)} 字）" if not empty else "上游数据为空"
    if op == "contains":
        ok = bool(expected) and expected in text
        return ok, f"包含「{expected[:40]}」" if ok else f"未包含「{expected[:40]}」"
    if op == "not_contains":
        ok = (not expected) or (expected not in text)
        return ok, f"不包含「{expected[:40]}」" if ok else f"命中了排除词「{expected[:40]}」"
    if op == "regex":
        if not expected:
            return False, "未填写正则表达式"
        try:
            hit = re.search(expected, text, re.S)
        except re.error as exc:
            raise RuntimeError(f"正则表达式无效：{exc}") from None
        return bool(hit), (f"正则命中：{hit.group(0)[:60]}" if hit else f"正则未命中：{expected[:40]}")
    if op == "http_ok":
        code = extract_http_status(text)
        ok = code is not None and 200 <= code < 300
        return ok, f"HTTP 状态码 {code}" if code is not None else "未检测到 HTTP 状态码"
    if op == "http_not_2xx":
        code = extract_http_status(text)
        ok = code is None or code < 200 or code >= 300
        return ok, f"HTTP 状态码异常（{code}）" if code is not None else "未检测到正常 HTTP 2xx 响应"

    if op in ("json_equals", "json_gt", "json_lt", "json_exists"):
        obj = extract_json_payload(text)
        if obj is None:
            return False, "上游数据不是合法 JSON"
        found, val = lookup_json_path(obj, field_path)
        label = field_path or "$"
        if op == "json_exists":
            ok = found and val is not None and val != ""
            return ok, f"字段 {label} 存在（{_stringify_val(val)[:40]}）" if ok else f"字段 {label} 不存在或为空"
        if not found:
            return False, f"JSON 中找不到字段 {label}"
        if op == "json_equals":
            ok = _stringify_val(val).strip() == expected.strip()
            return ok, f"{label} = {_stringify_val(val)[:40]}（期望 {expected[:40]}）"
        num_v = _to_number(val)
        num_e = _to_number(expected)
        if num_v is None or num_e is None:
            return False, f"{label} 或阈值不是数字（{val!r} vs {expected!r}）"
        if op == "json_gt":
            return num_v > num_e, f"{label} = {num_v:g} {'>' if num_v > num_e else '<='} {num_e:g}"
        return num_v < num_e, f"{label} = {num_v:g} {'<' if num_v < num_e else '>='} {num_e:g}"

    raise RuntimeError(f"未知的规则操作符：{op}")


# ==================== 数据处理节点（transform） ====================


def exec_transform(params: dict, data: str, *, outputs: dict | None = None,
                   now: _dt.datetime | None = None) -> tuple[str, str]:
    """零 Token 数据处理节点。返回 (输出文本, 摘要)。"""
    mode = str((params or {}).get("mode") or "template").strip()
    expr = str((params or {}).get("expression") or "")
    limit = max(200, min(200_000, int((params or {}).get("max_chars") or 8000)))
    text = str(data or "")

    if mode == "template":
        out = render_templates(expr, outputs=outputs, upstream=text, now=now)
        return out[:limit], f"模板渲染 {len(out)} 字"

    if mode == "json_extract":
        obj = extract_json_payload(text)
        if obj is None:
            raise RuntimeError("上游内容不是合法 JSON，无法按路径提取")
        found, val = lookup_json_path(obj, expr)
        if not found:
            return "", f"未找到路径 {expr}"
        out = json.dumps(val, ensure_ascii=False, indent=2) if isinstance(val, (dict, list)) else str(val)
        return out[:limit], f"提取 {expr or '$'}（{len(out)} 字）"

    if mode == "regex_extract":
        if not expr:
            raise RuntimeError("请填写正则表达式")
        try:
            hits = re.findall(expr, text, re.S)
        except re.error as exc:
            raise RuntimeError(f"正则表达式无效：{exc}") from None
        if not hits:
            return "", "正则未匹配到内容"
        lines = []
        for h in hits[:500]:
            if isinstance(h, tuple):
                lines.append(" | ".join(str(x) for x in h))
            else:
                lines.append(str(h))
        out = "\n".join(lines)
        return out[:limit], f"匹配 {len(hits)} 条"

    if mode == "filter_lines":
        if not expr:
            return text[:limit], "未填过滤条件，原样透传"
        try:
            pat = re.compile(expr, re.I)
        except re.error:
            pat = re.compile(re.escape(expr), re.I)
        lines = [ln for ln in text.splitlines() if pat.search(ln)]
        out = "\n".join(lines)
        return out[:limit], f"保留 {len(lines)}/{len(text.splitlines())} 行"

    if mode == "count_lines":
        non_empty = [ln for ln in text.splitlines() if ln.strip()]
        out = json.dumps({"lines": len(non_empty), "chars": len(text)}, ensure_ascii=False)
        return out, f"{len(non_empty)} 行 / {len(text)} 字"

    if mode == "strip_html":
        cleaned = _RE_SCRIPT_STYLE.sub("", text)
        cleaned = _RE_HTML_TAG.sub(" ", cleaned)
        cleaned = html.unescape(cleaned)
        lines = [" ".join(ln.split()) for ln in cleaned.splitlines()]
        out = "\n".join(ln for ln in lines if ln)
        return out[:limit], f"去标签后 {len(out)} 字"

    if mode == "pretty_json":
        obj = extract_json_payload(text)
        if obj is None:
            raise RuntimeError("上游内容不是合法 JSON")
        out = json.dumps(obj, ensure_ascii=False, indent=2)
        return out[:limit], f"JSON 格式化 {len(out)} 字"

    raise RuntimeError(f"未知的处理模式：{mode}")


# ==================== 批量循环节点（foreach） ====================


def split_batch_items(data: str, split_mode: str, json_path: str, max_items: int) -> list:
    cap = max(1, min(30, int(max_items or 10)))
    if split_mode == "json_array":
        obj = extract_json_payload(data)
        if obj is None:
            raise RuntimeError("上游内容不是合法 JSON，无法按数组拆分")
        found, val = lookup_json_path(obj, json_path)
        if not found or not isinstance(val, list):
            raise RuntimeError(f"路径「{json_path or '$'}」不是 JSON 数组")
        return val[:cap]
    lines = [ln.strip() for ln in str(data or "").splitlines() if ln.strip()]
    return lines[:cap]


def exec_foreach(params: dict, data: str, *, outputs: dict | None = None,
                 storage=None, cfg: dict | None = None, scene: dict | None = None,
                 http_get_fn=None, llm_call_fn=None,
                 now: _dt.datetime | None = None) -> tuple[str, str, dict]:
    """逐项执行批量动作，返回 (合并输出, 摘要, token统计)。"""
    split_mode = str((params or {}).get("split_mode") or "lines").strip()
    json_path = str((params or {}).get("json_path") or "").strip()
    max_items = max(1, min(30, int((params or {}).get("max_items") or 10)))
    action = str((params or {}).get("action") or "template").strip()
    template = str((params or {}).get("template") or "{{item}}").strip()
    items = split_batch_items(data, split_mode, json_path, max_items)
    if not items:
        return "（没有可批处理的条目）", "0 条", {"tokens_in": 0, "tokens_out": 0, "tokens": 0}

    results: list[str] = []
    t_in = t_out = t_tot = 0
    dt = now or _dt.datetime.now()

    for idx, item in enumerate(items, 1):
        extra = {"item": item, "index": idx}
        rendered = render_templates(template, outputs=outputs, upstream=data, extra=extra, now=dt)
        if action == "template":
            results.append(rendered)
        elif action == "create_todo":
            if storage is None:
                raise RuntimeError("storage 不可用，无法创建待办")
            title = rendered.splitlines()[0].strip()[:120] or f"批量待办 {idx}"
            tid = storage.add_todo(title, notes=_stringify_val(item)[:2000],
                                   due_at=dt.date().isoformat(), source="auto")
            results.append(f"#{tid} {title}")
        elif action == "write_inbox":
            if storage is None:
                raise RuntimeError("storage 不可用，无法写入收件箱")
            from . import inbox as _inbox
            title = rendered.splitlines()[0].strip()[:100] or f"批量条目 {idx}"
            _inbox.capture_external(storage, "quick", title,
                                    rendered if len(rendered) > len(title) else _stringify_val(item),
                                    source_ref="auto")
            results.append(f"已收录：{title}")
        elif action == "http_get":
            url = rendered.strip()
            if not url.lower().startswith(("http://", "https://")):
                results.append(f"[{idx}] 跳过无效地址：{url[:80]}")
                continue
            if http_get_fn is None:
                raise RuntimeError("HTTP 客户端不可用")
            try:
                body = http_get_fn(url)
                results.append(f"[{idx}] {url}\n{body[:800]}")
            except Exception as exc:
                results.append(f"[{idx}] {url} 失败：{exc}")
        elif action == "ai_each":
            if llm_call_fn is None or cfg is None:
                raise RuntimeError("AI 模型不可用")
            meta: dict = {}
            out, err = llm_call_fn(
                [{"role": "system", "content": "简洁准确地处理单条输入，直接输出结果。"},
                 {"role": "user", "content": rendered}],
                cfg, temperature=0.3, max_tokens=800, meta=meta)
            if err:
                results.append(f"[{idx}] AI 失败：{err}")
            else:
                usage = extract_usage(meta, rendered, out)
                t_in += usage["tokens_in"]
                t_out += usage["tokens_out"]
                t_tot += usage["tokens"]
                results.append(f"[{idx}] {str(out or '').strip()[:1500]}")
        else:
            raise RuntimeError(f"未知的批处理动作：{action}")

    joined = "\n\n".join(results) if action in ("http_get", "ai_each") else "\n".join(results)
    return joined, f"已处理 {len(items)} 条（{action}）", {
        "tokens_in": t_in, "tokens_out": t_out, "tokens": t_tot,
    }


# ==================== Token 用量统计 ====================


def extract_usage(meta: dict | None, prompt_text: str = "", output_text: str = "") -> dict:
    """优先使用接口返回的真实 usage，没有时按文本估算 token。"""
    usage = (meta or {}).get("usage") if isinstance(meta, dict) else None
    if isinstance(usage, dict):
        p = int(usage.get("prompt_tokens") or usage.get("input_tokens") or 0)
        c = int(usage.get("completion_tokens") or usage.get("output_tokens") or 0)
        tot = int(usage.get("total_tokens") or (p + c))
        if tot > 0:
            return {"tokens_in": p, "tokens_out": c, "tokens": tot, "estimated": False}
    est_in = estimate_tokens(prompt_text) if prompt_text else 0
    est_out = estimate_tokens(output_text) if output_text else 0
    return {"tokens_in": est_in, "tokens_out": est_out, "tokens": est_in + est_out, "estimated": True}


# ==================== 业务只读数据源（唯一真源） ====================


def format_todos(storage, view: str = "open", limit: int = 80, max_chars: int = 8000) -> str:
    all_rows = storage.todos(view="all", limit=max(limit, 120)) or []
    v = str(view or "open").strip().lower()
    if v == "open":
        rows = [t for t in all_rows if not t.get("done")]
        label = "未完成待办"
    elif v == "done":
        rows = [t for t in all_rows if t.get("done")]
        label = "已完成待办"
    else:
        rows = list(all_rows)
        label = "全部待办"
    if not rows:
        return f"当前没有{label}。"
    lines = []
    for t in rows[:limit]:
        mark = "[x] " if t.get("done") else "[ ] "
        due = f"（截止 {t.get('due_at')}）" if t.get("due_at") else ""
        prio = f"[{t.get('priority')}] " if t.get("priority") and t.get("priority") != "normal" else ""
        lines.append(f"- {mark}{prio}{t.get('title')}{due}")
    return (f"{label}（共 {len(rows)} 条）：\n" + "\n".join(lines))[:max_chars]


def format_inbox(storage, status: str = "pending", source: str = "",
                 limit: int = 50, max_chars: int = 8000) -> str:
    st = str(status or "pending").strip().lower()
    if st not in ("pending", "done", "archived", "all"):
        st = "pending"
    res = storage.list_inbox_items("" if st == "all" else st, str(source or ""), limit, 0) or {}
    items = res.get("items") or []
    if not items:
        return "收件箱为空（没有匹配条目）。"
    lines = [
        f"- [{it.get('source')}] {it.get('title')}：{str(it.get('preview') or '')[:120]}"
        for it in items
    ]
    return (f"收件箱（共 {res.get('total', len(items))} 条）：\n" + "\n".join(lines))[:max_chars]


def format_monitors(storage, limit: int = 50, inc_limit: int = 12, max_chars: int = 8000) -> str:
    mons = storage.list_monitors() or []
    if not mons:
        return "还没有配置站点监控。"
    incs = storage.incidents(limit=inc_limit) or []
    lines = [
        f"- {m.get('name') or m.get('target')} | {m.get('type')} | {m.get('target')} | "
        f"{'启用' if m.get('active') else '暂停'}"
        for m in mons[:limit]
    ]
    if incs:
        lines.append("\n最近告警事件：")
        for inc in incs[:inc_limit]:
            who = inc.get("monitor_name") or inc.get("name") or inc.get("monitor_id")
            what = inc.get("detail") or inc.get("message") or inc.get("state")
            lines.append(f"- {who}：{what}")
    return "\n".join(lines)[:max_chars]


def format_screen_memory(storage, day_offset: int = 0, limit: int = 20, max_chars: int = 8000) -> str:
    offset = max(-30, min(0, int(day_offset or 0)))
    day_s = (_dt.date.today() + _dt.timedelta(days=offset)).isoformat()
    rows = storage.activity_day(day_s) or []
    totals: dict[str, int] = {}
    for r in rows:
        app_name = str(r.get("app") or r.get("process") or "未知应用")
        sec = int(r.get("duration_sec") or r.get("seconds") or r.get("dur") or 0)
        totals[app_name] = totals.get(app_name, 0) + sec
    if not totals:
        return f"{day_s} 暂无屏幕活动记录。"
    ranked = sorted(totals.items(), key=lambda x: -x[1])[:limit]
    total_min = round(sum(totals.values()) / 60)
    lines = [f"- {k}：{round(v / 60)} 分钟" for k, v in ranked if v >= 30]
    return (f"{day_s} 屏幕使用汇总（共 {total_min} 分钟）：\n" + "\n".join(lines))[:max_chars]


def format_trending(storage, keyword: str = "", limit: int = 25, max_chars: int = 8000) -> str:
    items: list[dict] = []
    if hasattr(storage, "gh_trending_recent"):
        try:
            snaps = storage.gh_trending_recent(limit=3) or []
            seen: set[str] = set()
            for snap in snaps:
                payload = snap.get("payload") or {}
                rows = payload.get("items") or payload.get("repos") or []
                for r in rows:
                    if not isinstance(r, dict):
                        continue
                    repo = str(r.get("repo") or r.get("full_name") or r.get("name") or "").strip()
                    if repo and repo not in seen:
                        seen.add(repo)
                        items.append(r)
        except Exception as exc:
            log.warning("读取 GitHub 热榜快照失败：%s", exc)
    if not items and hasattr(storage, "gh_fav_list"):
        try:
            items = storage.gh_fav_list() or []
        except Exception as exc:
            log.warning("读取 GitHub 收藏失败：%s", exc)
    if not items:
        return "暂无本地 GitHub 热榜快照。"
    kw = str(keyword or "").strip().lower()
    if kw:
        items = [
            it for it in items
            if kw in str(it.get("repo") or it.get("full_name") or it.get("name") or "").lower()
            or kw in str(it.get("desc") or it.get("description") or "").lower()
            or kw in str(it.get("lang") or it.get("language") or "").lower()
        ]
    if not items:
        return f"本地 GitHub 热榜中没有匹配「{keyword}」的仓库。"
    lines = []
    for it in items[:limit]:
        name = it.get("repo") or it.get("full_name") or it.get("name") or ""
        stars = it.get("stars") or it.get("stargazers_count") or 0
        lang = it.get("lang") or it.get("language") or ""
        desc = str(it.get("desc") or it.get("description") or "")[:120]
        lines.append(f"- {name} (★{stars}{f' · {lang}' if lang else ''})：{desc}")
    return ("GitHub 热榜快照：\n" + "\n".join(lines))[:max_chars]


def format_notes(storage, query: str = "", limit: int = 10, max_chars: int = 4000) -> str:
    q = str(query or "").strip()
    if q and hasattr(storage, "search_notes"):
        rows = storage.search_notes(q, limit=limit) or []
    elif hasattr(storage, "recent_notes"):
        rows = storage.recent_notes(limit=limit) or []
    else:
        return "笔记模块不可用。"
    if not rows:
        return f"未找到匹配「{q}」的笔记。" if q else "还没有任何笔记。"
    lines = []
    for n in rows[:limit]:
        title = n.get("title") or "未命名"
        body = " ".join(str(n.get("body") or n.get("snippet") or "").split())[:180]
        lines.append(f"- {title}（{n.get('word_count', 0)} 字）：{body}")
    return "\n".join(lines)[:max_chars]


def format_proxy_errors(limit: int = 15, max_chars: int = 4000) -> str:
    """只读取脱敏摘要（method/status/host/path/error），绝不暴露请求头/Cookie/Token。"""
    try:
        from .tools import proxy_engine
        svc = proxy_engine.get_shared()
        if svc is None:
            return "网络抓包服务未启动或暂无记录。"
        flows = (svc.list_flows(0) or {}).get("items") or []
    except Exception as exc:
        log.warning("读取抓包异常摘要失败：%s", exc)
        return f"暂时无法读取抓包记录：{exc}"
    bad = [
        f for f in flows
        if f.get("state") == "error" or int(f.get("status_code") or 0) >= 400
    ][-limit:]
    if not bad:
        return "当前抓包记录中没有 4xx/5xx 或连接异常。"
    lines = [
        f"- {f.get('method')} {f.get('status_code') or 'ERR'} "
        f"{f.get('host')}{str(f.get('path') or '')[:100]} "
        f"{str(f.get('error') or '')[:80]}".strip()
        for f in bad
    ]
    return ("最近抓包异常（已脱敏）：\n" + "\n".join(lines))[:max_chars]


def format_git_projects(storage) -> str:
    try:
        rows = storage.list_report_projects() or []
    except Exception as exc:
        log.warning("读取 Git 项目列表失败：%s", exc)
        return f"读取 Git 项目失败：{exc}"
    lines = []
    for row in rows:
        path = str(row.get("path") or "").strip()
        if not path:
            continue
        tail = f"（默认作者：{row['author_filter']}）" if row.get("author_filter") else ""
        lines.append(f"- {row.get('name') or '（未命名）'}：{path}{tail}")
    return "\n".join(lines) or "（尚未配置 Git 项目）"


# ==================== 工具清单定义 ====================


def runtime_readonly_tools() -> list[dict]:
    """ai_generate 工具模式（with_tools='on'）：11 个只读查证工具。"""
    return [
        {"type": "function", "function": {
            "name": "query_db",
            "description": "只读查询本应用 SQLite 数据库（单条 SELECT，凭据表不可查）",
            "parameters": {"type": "object", "properties": {
                "sql": {"type": "string", "description": "一条完整的只读 SELECT"}},
                "required": ["sql"]}}},
        {"type": "function", "function": {
            "name": "read_file",
            "description": "读取本机一个文本文件（凭据类路径、日迹数据目录会被拒绝）",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string", "description": "文件绝对路径"}},
                "required": ["path"]}}},
        {"type": "function", "function": {
            "name": "git_log",
            "description": "读取一个 Git 仓库的提交记录",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string", "description": "仓库路径"},
                "since": {"type": "string", "description": "如 7d / 30d，留空不限"},
                "author": {"type": "string", "description": "作者，留空不限"}}}}},
        {"type": "function", "function": {
            "name": "list_git_projects",
            "description": "列出用户已配置的 Git 项目名称、真实路径和默认作者",
            "parameters": {"type": "object", "properties": {}}}},
        {"type": "function", "function": {
            "name": "get_todos",
            "description": "读取待办列表（open=未完成 / done=已完成 / all=全部）",
            "parameters": {"type": "object", "properties": {
                "view": {"type": "string", "enum": ["open", "done", "all"]},
                "limit": {"type": "integer", "description": "最多返回条数，默认 50"}}}}},
        {"type": "function", "function": {
            "name": "get_inbox",
            "description": "读取统一收件箱条目（支持按状态和来源过滤）",
            "parameters": {"type": "object", "properties": {
                "status": {"type": "string", "enum": ["pending", "done", "archived", "all"]},
                "source": {"type": "string", "description": "来源：quick/proxy/site/ssh/trending/lan/mshare/clipboard"},
                "limit": {"type": "integer"}}}}},
        {"type": "function", "function": {
            "name": "get_monitors",
            "description": "读取站点监控列表和最近告警事件",
            "parameters": {"type": "object", "properties": {
                "limit": {"type": "integer"}}}}},
        {"type": "function", "function": {
            "name": "get_screen_memory",
            "description": "读取屏幕记忆的应用使用时长汇总（day_offset: 0=今天, -1=昨天）",
            "parameters": {"type": "object", "properties": {
                "day_offset": {"type": "integer", "description": "0 表示今天，-1 表示昨天"}}}}},
        {"type": "function", "function": {
            "name": "get_trending",
            "description": "读取本地缓存的 GitHub 热榜快照（可选关键词过滤）",
            "parameters": {"type": "object", "properties": {
                "keyword": {"type": "string"},
                "limit": {"type": "integer"}}}}},
        {"type": "function", "function": {
            "name": "search_notes",
            "description": "搜索本机 Markdown 笔记（留空返回最近笔记）",
            "parameters": {"type": "object", "properties": {
                "query": {"type": "string"},
                "limit": {"type": "integer"}}}}},
        {"type": "function", "function": {
            "name": "get_proxy_errors",
            "description": "读取最近抓包中的 4xx/5xx 或连接异常摘要（已脱敏，无请求头和密钥）",
            "parameters": {"type": "object", "properties": {
                "limit": {"type": "integer"}}}}},
    ]


def probe_tools() -> list[dict]:
    """编排/对话期只读探测工具（先探后编，避免盲猜表结构、路径或接口字段）。"""
    return [
        {"type": "function", "function": {
            "name": "list_git_projects",
            "description": "列出已配置的 Git 项目真实路径和默认作者，避免编造路径",
            "parameters": {"type": "object", "properties": {}}}},
        {"type": "function", "function": {
            "name": "list_monitors",
            "description": "列出已配置的站点监控和最近告警",
            "parameters": {"type": "object", "properties": {}}}},
        {"type": "function", "function": {
            "name": "sample_table",
            "description": "查看数据库某张非敏感表的列定义与最多 5 行样本数据",
            "parameters": {"type": "object", "properties": {
                "table": {"type": "string", "description": "表名"}},
                "required": ["table"]}}},
        {"type": "function", "function": {
            "name": "preview_file",
            "description": "预览本机文本文件前 N 行（凭据路径与日迹数据目录会被拒绝）",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string"},
                "lines": {"type": "integer", "description": "预览行数，默认 40，最多 120"}},
                "required": ["path"]}}},
        {"type": "function", "function": {
            "name": "probe_git",
            "description": "探测 Git 仓库当前分支、最近标签与最近 5 条提交",
            "parameters": {"type": "object", "properties": {
                "path": {"type": "string"}},
                "required": ["path"]}}},
        {"type": "function", "function": {
            "name": "probe_http_get",
            "description": "安全只读探测一个 http(s) GET 接口，返回状态码、JSON 顶层键和正文前 1200 字",
            "parameters": {"type": "object", "properties": {
                "url": {"type": "string"}},
                "required": ["url"]}}},
        {"type": "function", "function": {
            "name": "query_db",
            "description": "执行单条只读 SELECT 探查本项目 SQLite 数据分布（凭据表不可查）",
            "parameters": {"type": "object", "properties": {
                "sql": {"type": "string"}},
                "required": ["sql"]}}},
    ]


TOOL_LABELS = {
    "query_db": "查询数据库",
    "read_file": "读取文件",
    "git_log": "读取提交记录",
    "list_git_projects": "列出 Git 项目",
    "get_todos": "读取待办",
    "get_inbox": "读取收件箱",
    "get_monitors": "读取监控",
    "list_monitors": "列出监控",
    "get_screen_memory": "读取屏幕记忆",
    "get_trending": "读取 GitHub 热榜",
    "search_notes": "搜索笔记",
    "get_proxy_errors": "读取抓包异常",
    "sample_table": "抽样表数据",
    "preview_file": "预览文件",
    "probe_git": "探测 Git 仓库",
    "probe_http_get": "探测 HTTP 接口",
}


def dispatch_tool(storage, name: str, args: dict, *,
                  resolve_path, guard_dirs, read_text_file,
                  read_git_log, format_rows, max_chars: int = 4000) -> str:
    """统一分发只读查证 / 探测工具；异常转可读文本喂回模型。"""
    args = args if isinstance(args, dict) else {}
    try:
        if name == "query_db":
            sql = str(args.get("sql") or "").strip()
            if not sql:
                return "错误：sql 不能为空"
            result = auto_sql.query(storage.path, sql)
            return format_rows(result)[:max_chars]

        if name == "sample_table":
            table = str(args.get("table") or "").strip()
            if not table or not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", table):
                return "错误：非法表名"
            allowed = set(auto_sql.list_tables(storage.path))
            if table not in allowed:
                return f"错误：表 {table} 不存在或属于敏感/受限表"
            info = auto_sql.describe_table(storage.path, table)
            cols = ", ".join(f"{c.get('name')}({c.get('type')})" for c in info.get("columns") or [])
            rows = auto_sql.query(storage.path, f"SELECT * FROM {table} LIMIT 5")
            return (f"表 {table} 列：{cols}\n\n样本：\n" + format_rows(rows))[:max_chars]

        if name in ("read_file", "preview_file"):
            path = resolve_path(args.get("path"))
            if not path:
                return "错误：path 不能为空"
            reason = _check_path(path, guard_dirs)
            if reason:
                return f"错误：{reason}不可读取：{path}"
            if name == "preview_file":
                lines_cap = max(5, min(120, int(args.get("lines") or 40)))
                content = read_text_file(path, max_chars * 2)
                head = "\n".join(content.splitlines()[:lines_cap])
                return head[:max_chars]
            return read_text_file(path, max_chars)

        if name == "git_log":
            path = resolve_path(args.get("path"))
            if not path:
                return "错误：path 不能为空"
            reason = _check_path(path, guard_dirs)
            if reason:
                return f"错误：{reason}不可读取：{path}"
            return read_git_log(path, args.get("since"), args.get("author"), max_chars)

        if name == "probe_git":
            path = resolve_path(args.get("path"))
            if not path:
                return "错误：path 不能为空"
            reason = _check_path(path, guard_dirs)
            if reason:
                return f"错误：{reason}不可读取：{path}"
            branch = _run_git_short(path, ["rev-parse", "--abbrev-ref", "HEAD"])
            tags = _run_git_short(path, ["tag", "--sort=-creatordate"])
            tag_head = "、".join(tags.splitlines()[:5]) or "（无）"
            recent = read_git_log(path, "", "", 1500)
            return f"分支：{branch or '（未知）'}\n最近标签：{tag_head}\n最近提交：\n{recent}"[:max_chars]

        if name == "probe_http_get":
            url = str(args.get("url") or "").strip()
            if not url.lower().startswith(("http://", "https://")):
                return "错误：仅支持 http(s) 地址"
            req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Daymark-AutoProbe/1.0"})
            try:
                with urllib.request.urlopen(req, timeout=8) as resp:
                    code = getattr(resp, "status", 200)
                    ctype = str(resp.headers.get("Content-Type") or "")
                    raw = resp.read(20_000).decode("utf-8", "replace")
            except urllib.error.HTTPError as exc:
                detail = exc.read(400).decode("utf-8", "replace") if hasattr(exc, "read") else ""
                return f"HTTP {exc.code}：{detail[:300]}"
            keys_note = ""
            obj = extract_json_payload(raw)
            if isinstance(obj, dict):
                keys_note = f"\nJSON 顶层键：{', '.join(list(obj.keys())[:20])}"
            elif isinstance(obj, list):
                keys_note = f"\nJSON 数组长度：{len(obj)}"
            return f"HTTP {code}（{ctype}）{keys_note}\n正文前段：\n{raw[:1200]}"[:max_chars]

        if name == "list_git_projects":
            return format_git_projects(storage)[:max_chars]
        if name == "get_todos":
            return format_todos(storage, str(args.get("view") or "open"),
                                int(args.get("limit") or 50), max_chars)
        if name == "get_inbox":
            return format_inbox(storage, str(args.get("status") or "pending"),
                                str(args.get("source") or ""),
                                int(args.get("limit") or 30), max_chars)
        if name in ("get_monitors", "list_monitors"):
            return format_monitors(storage, int(args.get("limit") or 50), 12, max_chars)
        if name == "get_screen_memory":
            return format_screen_memory(storage, int(args.get("day_offset") or 0), 20, max_chars)
        if name == "get_trending":
            return format_trending(storage, str(args.get("keyword") or ""),
                                   int(args.get("limit") or 20), max_chars)
        if name == "search_notes":
            return format_notes(storage, str(args.get("query") or ""),
                                int(args.get("limit") or 10), max_chars)
        if name == "get_proxy_errors":
            return format_proxy_errors(int(args.get("limit") or 15), max_chars)
        return f"未知工具：{name}"
    except Exception as exc:  # noqa: BLE001 - 工具错误喂回模型，不中断生成
        return f"工具错误：{exc}"


def _check_path(path: str, guard_dirs) -> str:
    from . import auto_graph
    return auto_graph.path_reject_reason(path, guard_dirs)


def _run_git_short(path: str, git_args: list[str]) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", path, *git_args],
            capture_output=True, timeout=8, check=False,
            creationflags=_CREATE_NO_WINDOW,
        )
        if proc.returncode != 0:
            return ""
        return proc.stdout.decode("utf-8", "replace").strip()
    except Exception as exc:
        log.debug("probe_git 子命令失败 %s: %s", git_args, exc)
        return ""


def pad_unanswered_tool_calls(messages: list, assistant_msg: dict, *,
                              note: str = "已跳过：本轮工具调用预算已用完或已停止，未执行。") -> int:
    """给 assistant 消息里没人应答的 tool_call 补一条占位 tool 消息，返回补了几条。

    OpenAI 兼容接口要求 assistant.tool_calls 里的每个 id 后面都紧跟一条同 id 的
    tool 消息，缺一个下一轮请求就 400（且 400 不在可重试名单里，整节点/整轮直接
    失败）。并行调用超过每轮上限、预算中途用尽、用户点停止、对话编排同一回合
    既探测又出图——这些路径都会「msg 整条入历史却只应答了前几个」，必须在循环
    之后收口。history 里有同 id 的 tool 消息就算已应答。
    """
    calls = (assistant_msg or {}).get("tool_calls") or []
    wanted: list[str] = []
    seen: set[str] = set()
    for call in calls:
        cid = str((call or {}).get("id") or "")
        if cid and cid not in seen:
            seen.add(cid)
            wanted.append(cid)
    if not wanted:
        return 0
    answered = {str(m.get("tool_call_id") or "") for m in messages
                if isinstance(m, dict) and m.get("role") == "tool"}
    padded = 0
    for cid in wanted:
        if cid not in answered:
            messages.append({"role": "tool", "tool_call_id": cid, "content": note})
            padded += 1
    if padded:
        log.info("为 %d 个未应答的 tool_call 补了占位结果（避免下一轮 400）", padded)
    return padded
