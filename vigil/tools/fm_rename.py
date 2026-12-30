"""文件管理批量重命名规则计算（纯函数，预览与应用同口径）。"""
from __future__ import annotations

import datetime
import os
import re
import time


def _fm():
    from . import file_manager
    return file_manager


RENAME_TOKENS = ("{name}", "{ext}", "{n}", "{date}", "{parent}")


def _int_or(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _render_template(tpl: str, stem: str, ext: str, num: str,
                     date_str: str, parent: str) -> str:
    if "{ext}" in tpl:
        return (tpl.replace("{name}", stem).replace("{n}", num)
                .replace("{date}", date_str).replace("{parent}", parent)
                .replace("{ext}", ext.lstrip(".")))
    # 模板不含 {ext} 时自动保留原扩展名——防止手滑把后缀改丢
    return (tpl.replace("{name}", stem).replace("{n}", num)
            .replace("{date}", date_str).replace("{parent}", parent)) + ext


def plan_renames(entries, rule) -> dict:
    """批量重命名的预览计划：entries=[{path, name, mtime?}]，rule：
    {mode: template|replace, template, find, replace, use_regex, start, step, pad}。

    纯计算不落盘；批内与磁盘重名按「顺序模拟应用端」处理（应用端逐项落到
    磁盘后再处理下一项，先落盘者自动加「 (2)」），两端口径在
    _dedupe_plan 与 rename/_unique_dest 之间对齐，保证预览所见即应用所得。
    """
    rule = rule if isinstance(rule, dict) else {}
    mode = str(rule.get("mode") or "template")
    template = str(rule.get("template") or "{name}_{n}")
    find = str(rule.get("find") or "")
    repl = str(rule.get("replace") or "")
    use_regex = bool(rule.get("use_regex"))
    num = _int_or(rule.get("start"), 1)
    step = _int_or(rule.get("step"), 1) or 1
    pad = max(0, min(8, _int_or(rule.get("pad"), 2)))
    rows = []
    for item in entries or []:
        path = str((item or {}).get("path") or "")
        name = str((item or {}).get("name") or os.path.basename(path))
        stem, ext = os.path.splitext(name)
        row = {"path": path, "old": name, "new": "", "error": ""}
        try:
            if mode == "replace":
                if not find:
                    raise _fm().FileManagerError(400, "请填写要查找的内容")
                if use_regex:
                    try:
                        new_stem = re.sub(find, repl, stem)
                    except re.error as e:
                        # 非法正则是行级输入错误，报这一行就好——穿透成 500
                        # 只会让人看到「服务器内部错误」，不知道是哪填错了
                        raise _fm().FileManagerError(400, f"正则表达式无效：{e}") from e
                else:
                    new_stem = stem.replace(find, repl)
                new_name = new_stem + ext
            else:
                date_str = time.strftime(
                    "%Y-%m-%d", time.localtime((item.get("mtime") or 0) / 1000))
                parent = os.path.basename(os.path.dirname(path))
                new_name = _render_template(template, stem, ext,
                                            str(num).zfill(pad), date_str, parent)
                num += step
            # 与 rename() 同一份补后缀规则：预览名 = 最终落盘名（见 _fm()._ensure_orig_ext）
            new_name = _fm()._ensure_orig_ext(new_name, name)
            _fm().validate_name(new_name)
            row["new"] = new_name
        except _fm().FileManagerError as e:
            row["error"] = e.message
        rows.append(row)
    return _dedupe_plan(rows)


def _dedupe_plan(rows) -> dict:
    """预览侧的顺序去重：与应用端一致——磁盘已有的目标名、批内已占用的目标名
    都自动加「 (2)」；仅大小写变化不算冲突（rename 会直接改）。"""
    taken = set()
    for row in rows:
        if row["error"] or not row["new"]:
            continue
        folder = os.path.dirname(row["path"])
        own_key = os.path.normcase(os.path.abspath(row["path"]))
        base = row["new"]
        stem, ext = os.path.splitext(base)

        def _conflict(cand: str) -> bool:
            full = os.path.abspath(os.path.join(folder, cand))
            key = os.path.normcase(full)
            if key == own_key:
                return key in taken    # 仅大小写变化：只防批内占用
            return os.path.lexists(full) or key in taken

        cand, k = base, 2
        while _conflict(cand):
            cand = f"{stem} ({k}){ext}"
            k += 1
        if cand != base:
            row["new"] = cand
            row["adjusted"] = True
        if row["new"] == row["old"]:
            row["unchanged"] = True
        taken.add(os.path.normcase(os.path.abspath(os.path.join(folder, row["new"]))))
    return {"rows": rows}


