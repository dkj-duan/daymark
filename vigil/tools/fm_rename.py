"""文件管理批量重命名规则计算（纯函数，预览与应用同口径）。"""
from __future__ import annotations

import datetime
import logging
import os
import re
import time
import uuid

log = logging.getLogger("vigil.fm_rename")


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
    """预览侧的去重：与应用端 rename_batch 同口径——同批将移走的源路径不视作
    冲突（支持 A→B, B→C 链式与 A↔B 互换），其余磁盘重名和批内重名自动加「 (2)」；
    仅大小写变化不算冲突。"""
    taken: set[str] = set()
    vacated: set[str] = set()
    for row in rows:
        own_key = os.path.normcase(os.path.abspath(row["path"]))
        if row["error"] or not row["new"]:
            taken.add(own_key)
            continue
        folder = os.path.dirname(row["path"])
        tgt_key = os.path.normcase(os.path.abspath(os.path.join(folder, row["new"])))
        if tgt_key == own_key:
            taken.add(own_key)
        else:
            vacated.add(own_key)

    for row in rows:
        if row["error"] or not row["new"]:
            continue
        folder = os.path.dirname(row["path"])
        own_key = os.path.normcase(os.path.abspath(row["path"]))
        base = row["new"]
        tgt_key = os.path.normcase(os.path.abspath(os.path.join(folder, base)))
        if tgt_key == own_key:
            if row["new"] == row["old"]:
                row["unchanged"] = True
            continue
        stem, ext = os.path.splitext(base)

        def _conflict(cand: str) -> bool:
            full = os.path.abspath(os.path.join(folder, cand))
            key = os.path.normcase(full)
            if key in taken:
                return True
            if key != own_key and key not in vacated and os.path.lexists(full):
                return True
            return False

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


def rename_batch(plan: list[tuple[str, str]]) -> list[dict]:
    """两阶段批量重命名：先将目标与批内其他源路径重叠的项暂存到临时名，再统一落位，
    保证 A→B, B→C 链式改名与 A↔B 互换不产生误重名，失败时尽量回滚暂存项。"""
    fm = _fm()
    results: list[dict | None] = [None] * len(plan)
    active: list[dict] = []
    seen_src: set[str] = set()

    for idx, (orig_src, raw_name) in enumerate(plan):
        try:
            src = fm.clean_path(orig_src)
            if not os.path.lexists(src):
                raise fm.FileManagerError(404, f"路径不存在：{src}")
            name = fm.validate_name(raw_name)
            name = fm.validate_name(fm._ensure_orig_ext(name, src))
            parent = os.path.dirname(src)
            if not parent or parent == src:
                raise fm.FileManagerError(400, "不允许修改盘符根目录")
            src_norm = os.path.normcase(src)
            if src_norm in seen_src:
                raise fm.FileManagerError(400, "批次内存在重复源文件")
            seen_src.add(src_norm)
            target = os.path.join(parent, name)
            if target == src:
                results[idx] = {
                    "src": orig_src, "ok": True,
                    "name": os.path.basename(src), "path": src, "renamed": False,
                }
                continue
            active.append({
                "idx": idx,
                "orig_src": orig_src,
                "src": src,
                "parent": parent,
                "target": target,
                "src_norm": src_norm,
                "tgt_norm": os.path.normcase(target),
                "staged": "",
                "failed": False,
            })
        except fm.FileManagerError as e:
            results[idx] = {"src": orig_src, "ok": False, "error": e.message}

    # Phase 1：若某项源路径被同批另一项选作目标，先暂存到临时名释放原槽位
    active_tgt_norms = {it["tgt_norm"] for it in active}
    for it in active:
        if it["src_norm"] not in active_tgt_norms or it["src_norm"] == it["tgt_norm"]:
            continue
        tmp = os.path.join(it["parent"], f".vigil-rn-{uuid.uuid4().hex[:10]}")
        while os.path.lexists(tmp):
            tmp = os.path.join(it["parent"], f".vigil-rn-{uuid.uuid4().hex[:10]}")
        try:
            os.rename(it["src"], tmp)
            it["staged"] = tmp
        except OSError as e:
            it["failed"] = True
            results[it["idx"]] = {"src": it["orig_src"], "ok": False, "error": f"重命名失败：{e}"}

    # Phase 2：落位到最终目标（仅大小写变化直接改名，其余走 _unique_dest 兜底防覆盖）
    for it in active:
        if it["failed"]:
            continue
        cur_src = it["staged"] or it["src"]
        if it["src_norm"] == it["tgt_norm"]:
            dest = it["target"]
        else:
            dest = fm._unique_dest(it["target"])
        try:
            os.rename(cur_src, dest)
            results[it["idx"]] = {
                "src": it["orig_src"], "ok": True,
                "name": os.path.basename(dest), "path": dest,
                "renamed": dest != it["src"],
            }
        except OSError as e:
            if it["staged"] and not os.path.lexists(it["src"]):
                try:
                    os.rename(it["staged"], it["src"])
                except OSError as rb_err:
                    log.warning("批量重命名暂存回滚失败 %s → %s：%s", it["staged"], it["src"], rb_err)
            results[it["idx"]] = {"src": it["orig_src"], "ok": False, "error": f"重命名失败：{e}"}

    return [r for r in results if r is not None]


