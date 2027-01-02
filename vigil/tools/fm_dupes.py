"""文件内容索引摘录与重复文件扫描（按大小初筛 → 采样哈希 → 全量 SHA-1）。"""
from __future__ import annotations

import hashlib
import logging
import os
import time
from collections import defaultdict

log = logging.getLogger("vigil.files")


def _fm():
    from . import file_manager
    return file_manager


CONTENT_SNIPPET_CHARS = 64 * 1024
DUPE_MIN_SIZE = 16 * 1024
MAX_DUPE_GROUPS = 100      # 查重下发给前端的组数上限（列表已按可回收空间降序）
_PARTIAL_CHUNK = 64 * 1024
_SCAN_ERR_MAX = 50
# 目录内每多少条查一次停止：十万级条目的目录要能及时收尾（2026-10 停止无响应反馈）
STOP_CHECK_EVERY = 200


def content_exts() -> frozenset:
    """内容索引可摄取的扩展名（不带点）——从预览注册表派生，别再抄一份。"""
    return frozenset(ext.lstrip(".") for ext in (_fm()._TEXT_EXTS | _fm()._MARKDOWN_EXTS))


def read_text_snippet(path, max_chars: int = CONTENT_SNIPPET_CHARS) -> str:
    """内容索引用：文本 / Markdown 文件的前 N 字符。

    二进制（含 NUL 嗅探）/ 超大（>2MB）/ 读失败都返回空串——索引摄取不能
    因为个别文件挂掉，这里刻意不抛异常；截断按字符数（不是字节数）。
    """
    if _fm().kind_of(path) not in ("text", "markdown", "table"):
        return ""
    try:
        if os.path.getsize(path) > 2 * 1024 * 1024:
            return ""
        with open(path, "rb") as f:
            raw = f.read(max_chars * 4)
    except OSError:
        return ""
    if raw[:2] not in (b"\xff\xfe", b"\xfe\xff") and b"\0" in raw[:8192]:
        return ""
    text, _enc = _fm()._decode_text(raw)
    return text[:max_chars]


def _file_sha1(path: str, head_tail: bool = False, should_stop=None) -> str:
    """算 SHA1；should_stop 命中时返回空串（空文件的 sha1 也非空，空串只能表示未算完）。
    全量哈希按 1MB 分块查停止，几 GB 的大文件也能在用户点停止后很快退出。"""
    import hashlib
    h = hashlib.sha1()
    with open(path, "rb") as f:
        if head_tail:
            size = os.fstat(f.fileno()).st_size
            h.update(f.read(_PARTIAL_CHUNK))
            if size > _PARTIAL_CHUNK * 2:
                f.seek(-_PARTIAL_CHUNK, os.SEEK_END)
                h.update(f.read(_PARTIAL_CHUNK))
            elif size > _PARTIAL_CHUNK:
                h.update(f.read())
        else:
            while True:
                if should_stop and should_stop():
                    return ""
                block = f.read(1024 * 1024)
                if not block:
                    break
                h.update(block)
    return h.hexdigest()


def scan_duplicates(directory, excludes=(), min_size: int = DUPE_MIN_SIZE,
                    on_progress=None, should_stop=None) -> dict:
    """重复文件扫描：按大小分组 → 头尾 64KB 部分哈希 → 全量哈希（sha1）。

    只处理 ≥ min_size 的普通文件（小文件重复没人关心）；excludes 是目录名
    小写集合（由调用方组合默认排除表）。结果按「可回收空间」降序，每组保留
    全部路径（组数与路径都由 api 层控制下传规模）。
    """
    root = _fm().resolve_dir(directory)
    names_excl = {str(x).strip().lower() for x in (excludes or []) if str(x).strip()}
    stats = {"scanned": 0, "hashed": 0, "errors": [], "stopped": False}
    by_size = {}
    stack = [root]
    while stack:
        if should_stop and should_stop():
            stats["stopped"] = True
            break
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError as e:
            if len(stats["errors"]) < _SCAN_ERR_MAX:
                stats["errors"].append(f"{current}：{e}")
            continue
        for pos, entry in enumerate(entries):
            # 目录边界之外再分段查停止：大目录不能整棵走完才响应（同索引扫描口径）
            if should_stop and pos and pos % STOP_CHECK_EVERY == 0 and should_stop():
                stats["stopped"] = True
                break
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.lower() not in names_excl:
                        stack.append(entry.path)
                    continue
                if entry.is_symlink():
                    continue
                size = entry.stat(follow_symlinks=False).st_size
            except OSError:
                continue
            stats["scanned"] += 1
            if size >= min_size:
                by_size.setdefault(size, []).append(entry.path)
            # 大目录的进度也要走（只在目录收尾时回报会让计数看着卡住）
            if on_progress and stats["scanned"] % 400 == 0:
                on_progress(stats["scanned"], current)
        if stats["stopped"]:
            break
        if on_progress:
            on_progress(stats["scanned"], current)
    groups = []
    for size, paths in by_size.items():
        if stats["stopped"] or (should_stop and should_stop()):
            stats["stopped"] = True
            break
        if len(paths) < 2:
            continue
        partial = {}
        for p in paths:
            if should_stop and should_stop():
                stats["stopped"] = True
                break
            try:
                digest = _file_sha1(p, head_tail=True)
                stats["hashed"] += 1
            except OSError:
                continue
            partial.setdefault(digest, []).append(p)
            if on_progress and stats["hashed"] % 50 == 0:
                on_progress(stats["scanned"], p)
        if stats["stopped"]:
            break
        for same in partial.values():
            if len(same) < 2:
                continue
            by_full = {}
            for p in same:
                if should_stop and should_stop():
                    stats["stopped"] = True
                    break
                try:
                    digest = _file_sha1(p, should_stop=should_stop)
                except OSError:
                    continue
                if not digest:          # 大文件哈希读到一半被停止
                    stats["stopped"] = True
                    break
                by_full.setdefault(digest, []).append(p)
            if stats["stopped"]:
                break
            for digest, dup_paths in by_full.items():
                if len(dup_paths) >= 2:
                    items = []
                    for dp in dup_paths:
                        try:
                            mt = int(os.path.getmtime(dp) * 1000)
                        except OSError:
                            mt = 0
                        items.append({"path": dp, "mtime": mt})
                    groups.append({"size": size, "hash": digest, "paths": dup_paths, "items": items})
        if stats["stopped"]:
            break
    groups.sort(key=lambda g: -(g["size"] * (len(g["paths"]) - 1)))
    wasted = sum(g["size"] * (len(g["paths"]) - 1) for g in groups)
    return {
        # 只下发头部：整盘查重动辄上万组（C:\ 这类多为系统 dll.mui 副本），
        # 前端全量渲染会拖死滚动（2026-10 真实反馈）；group_total 保留全量数
        "groups": groups[:MAX_DUPE_GROUPS],
        "group_total": len(groups),
        "wasted": wasted,
        "scanned": stats["scanned"],
        "hashed": stats["hashed"],
        "errors": stats["errors"],
        "stopped": stats["stopped"],
    }

