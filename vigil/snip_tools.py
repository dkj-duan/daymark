"""截图库（snips）：SnipTool 截图 OCR 后的存档与保留期清理。

设计约束：
- 入库绝不影响截图主流程——任何异常只打日志，截图结果照常返回；
- 文件按 snips/YYYY-MM/ 分目录，避免单目录文件数失控；
- 清理由 scheduler 周期调用，只动过期的 PNG 文件与对应行。
"""
from __future__ import annotations

import logging
import os

from .storage_util import now_ms

log = logging.getLogger("vigil.snips")


def snips_root(storage) -> str:
    """截图库存根目录：<data_dir>/snips。"""
    path = getattr(storage, "path", "") or ""
    if path == ":memory:":
        # 测试/内存库：与 api_images.images_data_base_dir 同一口径
        data_dir = os.path.join(os.path.expanduser("~"), ".daymark")
    else:
        data_dir = os.path.dirname(os.path.abspath(path))
    return os.path.join(data_dir, "snips")


def _rel_path(ts_ms: int, rand: str) -> str:
    """相对 snips 根目录的存放路径：2026-10/snip-20261005-142301-a1b2.png。
    按月分目录，避免单目录文件数失控。"""
    import datetime
    dt = datetime.datetime.fromtimestamp(ts_ms / 1000)
    return f"{dt:%Y-%m}/snip-{dt:%Y%m%d-%H%M%S}-{rand}.png"


def archive(storage, png: bytes, text: str = "", ocr_ms: int = 0,
            ocr_state: str = "done") -> int | None:
    """截图入库：写文件 + 落库。返回 snip id；失败返回 None（不抛）。"""
    import uuid
    ts = now_ms()
    rel = _rel_path(ts, uuid.uuid4().hex[:4])
    full = os.path.join(snips_root(storage), *rel.split("/"))
    tmp = full + ".part"
    try:
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(tmp, "wb") as f:
            f.write(png)
        os.replace(tmp, full)
        return storage.add_snip(
            ts, os.path.basename(full), rel, len(png),
            text or "", ocr_ms, ocr_state)
    except Exception:
        log.exception("截图入库失败（不影响截图本身）")
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        return None


def file_abspath(storage, rel: str) -> str | None:
    """相对路径 → 绝对路径；越界（路径穿越）与不存在返回 None。"""
    rel = str(rel or "").replace("\\", "/")
    root = os.path.abspath(snips_root(storage))
    full = os.path.abspath(os.path.join(root, rel))
    if not full.startswith(root + os.sep) and full != root:
        return None
    if not os.path.isfile(full):
        return None
    return full


def _unlink_quiet(storage, rel: str) -> None:
    full = file_abspath(storage, rel)
    if not full:
        return
    try:
        os.remove(full)
    except OSError:
        log.warning("截图文件删除失败：%s", full)
    try:
        os.removedirs(os.path.dirname(full))
    except OSError:
        pass  # 目录非空是常态


def remove_file(storage, rel: str) -> None:
    """单条删除时连文件一起清。"""
    _unlink_quiet(storage, rel)


def cleanup(storage, keep_days: int) -> dict:
    """保留期清理：keep_days=0 表示永久保留。由 scheduler 周期调用。"""
    try:
        keep_days = int(keep_days or 0)
    except (TypeError, ValueError):
        keep_days = 180
    if keep_days <= 0:
        return {"snips": 0}
    before = now_ms() - keep_days * 86_400_000
    rows = storage.purge_snips(before_ts=before)
    for r in rows:
        _unlink_quiet(storage, r.get("file"))
    return {"snips": len(rows)}
