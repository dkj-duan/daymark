"""本地数据目录空间审计、安全清理与统一 ONNX 模型管理。"""
from __future__ import annotations

import logging
import os
import threading
import time

log = logging.getLogger("vigil.storage_audit")

CATEGORY_META = (
    ("db", "主数据库", "笔记、待办、监控、收件箱等结构化数据", False, "#2563eb"),
    ("file_index", "文件索引库", "本地文件快速检索独立索引", False, "#0ea5e9"),
    ("blobs", "笔记与收件附件", "笔记图片、文档附件与收件原图", False, "#6366f1"),
    ("models", "本地 AI 模型", "按需下载的视觉与音频 ONNX 模型权重", False, "#8b5cf6"),
    ("memory", "屏幕记忆", "后台截存画面与缩略图", False, "#10b981"),
    ("records", "录屏文件", "屏幕录制输出视频", False, "#14b8a6"),
    ("clipboard", "剪贴板图片", "剪贴板历史保存的本地图片", False, "#f59e0b"),
    ("backups", "本地备份快照", "每周自动备份的数据库和历史备份", False, "#ec4899"),
    ("tmp", "临时缓存", "导入暂存与媒体处理临时文件（可安全清理）", True, "#f97316"),
    ("other", "其他文件", "日志、配置与其余数据目录文件", False, "#64748b"),
)

_DIR_MAP = {
    "blobs": "blobs",
    "bin": "models",
    "memory": "memory",
    "frames": "memory",
    "records": "records",
    "clipboard": "clipboard",
    "backups": "backups",
    "tmp": "tmp",
    "media_tasks": "tmp",
}


def _data_dir(storage) -> str:
    return os.path.dirname(os.path.abspath(storage.path))


def _is_under(path: str, root: str) -> bool:
    rp = os.path.realpath(path)
    rr = os.path.realpath(root)
    return rp == rr or rp.startswith(rr + os.sep)


def _trash_or_unlink(path: str) -> bool:
    """优先移入回收站，缺失 send2trash 时回退删除（仅限数据目录内可控文件）。"""
    try:
        from send2trash import send2trash
        send2trash(path)
        return True
    except ImportError:
        os.unlink(path)
        return True
    except Exception as exc:
        log.warning("移入回收站失败，尝试直接移除 %s：%s", path, exc)
        os.unlink(path)
        return True


def _classify_top(name: str, is_dir: bool) -> str:
    low = name.lower()
    if not is_dir:
        if low.startswith("vigil.db"):
            return "db"
        if low.startswith("file_index.db"):
            return "file_index"
        if low.endswith(".onnx"):
            return "models"
        return "other"
    return _DIR_MAP.get(low, "other")


def _sqlite_freelist_bytes(db_path: str, conn=None, lock=None) -> int:
    """估算 SQLite 数据库可经 VACUUM 回收的空闲页字节数。"""
    import sqlite3

    try:
        if conn is not None:
            if lock is not None:
                with lock:
                    free_cnt = int(conn.execute("PRAGMA freelist_count").fetchone()[0] or 0)
                    page_sz = int(conn.execute("PRAGMA page_size").fetchone()[0] or 4096)
            else:
                free_cnt = int(conn.execute("PRAGMA freelist_count").fetchone()[0] or 0)
                page_sz = int(conn.execute("PRAGMA page_size").fetchone()[0] or 4096)
            return max(0, free_cnt * page_sz)
        if not db_path or not os.path.isfile(db_path):
            return 0
        c = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=2.0)
        try:
            free_cnt = int(c.execute("PRAGMA freelist_count").fetchone()[0] or 0)
            page_sz = int(c.execute("PRAGMA page_size").fetchone()[0] or 4096)
            return max(0, free_cnt * page_sz)
        finally:
            c.close()
    except Exception as exc:
        log.debug("读取 SQLite freelist 失败 %s：%s", db_path, exc)
        return 0


def _list_old_backups(base: str, keep: int = 2) -> list[tuple[str, int]]:
    """列出 backups/ 目录中超出保留份数（默认保留最新 2 份）的旧备份文件。"""
    root = os.path.join(base, "backups")
    if not os.path.isdir(root) or not _is_under(root, base):
        return []
    entries: list[tuple[float, str, int]] = []
    for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
        for fn in filenames:
            fp = os.path.join(dirpath, fn)
            if not _is_under(fp, root):
                continue
            try:
                st = os.lstat(fp)
                entries.append((st.st_mtime, fp, st.st_size))
            except OSError:
                continue
    entries.sort(key=lambda x: x[0], reverse=True)
    return [(fp, sz) for _mt, fp, sz in entries[max(1, keep):]]


def _list_aged_files(base: str, subdirs: tuple[str, ...], max_age_sec: float) -> list[tuple[str, int]]:
    """列出指定子目录下超过 max_age_sec 的文件列表。"""
    cutoff = time.time() - max_age_sec
    out: list[tuple[str, int]] = []
    for sub in subdirs:
        root = os.path.join(base, sub)
        if not os.path.isdir(root) or not _is_under(root, base):
            continue
        for dirpath, _dirnames, filenames in os.walk(root, followlinks=False):
            for fn in filenames:
                fp = os.path.join(dirpath, fn)
                if not _is_under(fp, root):
                    continue
                try:
                    st = os.lstat(fp)
                    if st.st_mtime < cutoff:
                        out.append((fp, st.st_size))
                except OSError:
                    continue
    return out


def _scan_tmp_files(base: str) -> list[tuple[str, int]]:
    """列出通用临时文件，保留由媒体工作台管理的草稿和导入。"""
    cutoff = time.time() - 600
    out: list[tuple[str, int]] = []
    for sub, min_age in (("tmp", False), ("media_tasks", True)):
        root = os.path.join(base, sub)
        if not os.path.isdir(root) or not _is_under(root, base):
            continue
        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            if sub == "tmp" and dirpath == root:
                dirnames[:] = [name for name in dirnames
                               if name not in {"image-work", "vigil-import", "video-frames", "audio-results", "audio-waves"}]
            for fn in filenames:
                fp = os.path.join(dirpath, fn)
                if not _is_under(fp, root):
                    continue
                try:
                    st = os.lstat(fp)
                    if min_age and st.st_mtime > cutoff:
                        continue
                    out.append((fp, st.st_size))
                except OSError:
                    continue
    return out


def _build_health(storage, base: str, total_bytes: int) -> dict:
    """计算空间体检报告：可安全释放项、数据库碎片、旧备份与过期截图估算。"""
    tmp_files = _scan_tmp_files(base)
    tmp_bytes = sum(sz for _, sz in tmp_files)

    old_bk = _list_old_backups(base, keep=2)
    old_bk_bytes = sum(sz for _, sz in old_bk)

    mem_days = 30
    try:
        mem_cfg = storage.get_setting("memory", {}) or {}
        cfg_days = int(mem_cfg.get("keep_days") or 30)
        if 7 <= cfg_days <= 365:
            mem_days = cfg_days
    except (TypeError, ValueError):
        mem_days = 30
    old_mem = _list_aged_files(base, ("memory", "frames"), mem_days * 86400)
    old_mem_bytes = sum(sz for _, sz in old_mem)

    old_clip = _list_aged_files(base, ("clipboard",), 30 * 86400)
    old_clip_bytes = sum(sz for _, sz in old_clip)

    main_free = _sqlite_freelist_bytes(os.path.abspath(storage.path), storage._db, storage._lock)
    idx_path = os.path.join(base, "file_index.db")
    idx_free = _sqlite_freelist_bytes(idx_path)
    db_free = main_free + idx_free

    safe_reclaim = tmp_bytes + old_bk_bytes + db_free
    ext_reclaim = safe_reclaim + old_mem_bytes + old_clip_bytes

    items = [
        {
            "key": "tmp",
            "action": "tmp",
            "label": "临时与媒体处理缓存",
            "desc": "导入暂存与 10 分钟前的媒体任务中间文件，清理无任何风险",
            "bytes": tmp_bytes,
            "files": len(tmp_files),
            "safe": True,
        },
        {
            "key": "vacuum",
            "action": "vacuum",
            "label": "数据库碎片（SQLite VACUUM）",
            "desc": "压缩 vigil.db 与 file_index.db 内部空闲页并整理索引",
            "bytes": db_free,
            "files": 0,
            "safe": True,
        },
        {
            "key": "old_backups",
            "action": "old_backups",
            "label": "较旧本地备份快照",
            "desc": "保留最近 2 份备份快照，其余更早备份移入回收站",
            "bytes": old_bk_bytes,
            "files": len(old_bk),
            "safe": True,
        },
        {
            "key": "old_memory",
            "action": "old_memory",
            "label": f"{mem_days} 天前的屏幕记忆画面",
            "desc": "将超过保留天数的历史截存图片移入回收站",
            "bytes": old_mem_bytes,
            "files": len(old_mem),
            "safe": False,
        },
        {
            "key": "old_clipboard",
            "action": "old_clipboard",
            "label": "30 天前的剪贴板本地图片",
            "desc": "将超过 30 天的剪贴板图片文件移入回收站",
            "bytes": old_clip_bytes,
            "files": len(old_clip),
            "safe": False,
        },
    ]

    if safe_reclaim >= 100 * 1024 * 1024 or total_bytes >= 5 * 1024 ** 3:
        grade = "heavy"
    elif safe_reclaim >= 10 * 1024 * 1024 or ext_reclaim >= 50 * 1024 * 1024:
        grade = "warn"
    else:
        grade = "good"

    return {
        "grade": grade,
        "db_freelist_bytes": db_free,
        "safe_reclaimable_bytes": safe_reclaim,
        "total_reclaimable_bytes": ext_reclaim,
        "items": items,
    }


def audit_data_dir(storage) -> dict:
    """扫描数据目录各分类占用字节数、文件数与空间体检建议。"""
    base = _data_dir(storage)
    stats = {k: {"bytes": 0, "files": 0} for k, *_ in CATEGORY_META}
    if os.path.isdir(base):
        try:
            top_entries = list(os.scandir(base))
        except OSError as exc:
            log.warning("扫描数据目录失败 %s：%s", base, exc)
            top_entries = []
        for entry in top_entries:
            try:
                is_dir = entry.is_dir(follow_symlinks=False)
            except OSError:
                continue
            cat = _classify_top(entry.name, is_dir)
            if not is_dir:
                try:
                    sz = entry.stat(follow_symlinks=False).st_size
                except OSError:
                    sz = 0
                stats[cat]["bytes"] += sz
                stats[cat]["files"] += 1
            else:
                for dirpath, _dirnames, filenames in os.walk(entry.path, followlinks=False):
                    for fn in filenames:
                        fp = os.path.join(dirpath, fn)
                        try:
                            st = os.lstat(fp)
                            stats[cat]["bytes"] += st.st_size
                            stats[cat]["files"] += 1
                        except OSError as exc:
                            log.debug("跳过无法读取文件 %s：%s", fp, exc)
    total = sum(v["bytes"] for v in stats.values())
    categories = []
    for key, label, desc, cleanable, color in CATEGORY_META:
        b = stats[key]["bytes"]
        f = stats[key]["files"]
        categories.append({
            "key": key,
            "label": label,
            "desc": desc,
            "bytes": b,
            "files": f,
            "cleanable": cleanable,
            "color": color,
            "pct": round(b * 100.0 / total, 1) if total > 0 else 0.0,
        })
    return {
        "data_dir": base,
        "total_bytes": total,
        "db_bytes": stats["db"]["bytes"],
        "file_index_bytes": stats["file_index"]["bytes"],
        "categories": categories,
        "health": _build_health(storage, base, total),
    }


def _vacuum_extra_db(path: str) -> int:
    """尝试对独立 SQLite 库（如 file_index.db）执行 VACUUM，返回释放字节数。"""
    import sqlite3

    if not path or not os.path.isfile(path):
        return 0
    before = os.path.getsize(path)
    try:
        conn = sqlite3.connect(path, timeout=5.0)
        try:
            conn.execute("VACUUM")
        finally:
            conn.close()
    except Exception as exc:
        log.warning("压缩附属数据库失败 %s：%s", path, exc)
        return 0
    after = os.path.getsize(path) if os.path.isfile(path) else before
    return max(0, before - after)


def _prune_empty_dirs(root: str) -> None:
    if not os.path.isdir(root):
        return
    for dirpath, _dirnames, _filenames in os.walk(root, topdown=False, followlinks=False):
        if dirpath == root:
            continue
        try:
            if not os.listdir(dirpath):
                os.rmdir(dirpath)
        except OSError:
            pass


def cleanup_storage(storage, action: str) -> dict:
    """执行空间清理：tmp / vacuum / old_backups / old_memory / old_clipboard / slim_all。"""
    action = str(action or "").strip().lower()
    base = _data_dir(storage)

    if action == "vacuum":
        db_path = os.path.abspath(storage.path)
        before = os.path.getsize(db_path) if os.path.isfile(db_path) else 0
        with storage._lock:
            storage._db.commit()
            storage._db.execute("VACUUM")
        after = os.path.getsize(db_path) if os.path.isfile(db_path) else 0
        idx_freed = _vacuum_extra_db(os.path.join(base, "file_index.db"))
        freed = max(0, before - after) + idx_freed
        return {
            "ok": True,
            "action": "vacuum",
            "before_bytes": before,
            "after_bytes": after,
            "freed_bytes": freed,
        }

    if action == "tmp":
        freed = 0
        removed = 0
        for fp, sz in _scan_tmp_files(base):
            try:
                _trash_or_unlink(fp)
                freed += sz
                removed += 1
            except OSError as exc:
                log.warning("清理临时文件失败 %s：%s", fp, exc)
        for sub in ("tmp", "media_tasks"):
            _prune_empty_dirs(os.path.join(base, sub))
        return {"ok": True, "action": "tmp", "removed_files": removed, "freed_bytes": freed}

    if action == "old_backups":
        freed = 0
        removed = 0
        for fp, sz in _list_old_backups(base, keep=2):
            try:
                _trash_or_unlink(fp)
                freed += sz
                removed += 1
            except OSError as exc:
                log.warning("清理旧备份失败 %s：%s", fp, exc)
        _prune_empty_dirs(os.path.join(base, "backups"))
        return {"ok": True, "action": "old_backups", "removed_files": removed, "freed_bytes": freed}

    if action == "old_memory":
        mem_days = 30
        try:
            mem_cfg = storage.get_setting("memory", {}) or {}
            cfg_days = int(mem_cfg.get("keep_days") or 30)
            if 7 <= cfg_days <= 365:
                mem_days = cfg_days
        except (TypeError, ValueError):
            mem_days = 30
        freed = 0
        removed = 0
        for fp, sz in _list_aged_files(base, ("memory", "frames"), mem_days * 86400):
            try:
                _trash_or_unlink(fp)
                freed += sz
                removed += 1
            except OSError as exc:
                log.warning("清理过期屏幕记忆文件失败 %s：%s", fp, exc)
        for sub in ("memory", "frames"):
            _prune_empty_dirs(os.path.join(base, sub))
        return {"ok": True, "action": "old_memory", "removed_files": removed, "freed_bytes": freed}

    if action == "old_clipboard":
        freed = 0
        removed = 0
        for fp, sz in _list_aged_files(base, ("clipboard",), 30 * 86400):
            try:
                _trash_or_unlink(fp)
                freed += sz
                removed += 1
            except OSError as exc:
                log.warning("清理过期剪贴板图片失败 %s：%s", fp, exc)
        _prune_empty_dirs(os.path.join(base, "clipboard"))
        return {"ok": True, "action": "old_clipboard", "removed_files": removed, "freed_bytes": freed}

    if action == "slim_all":
        r_tmp = cleanup_storage(storage, "tmp")
        r_bk = cleanup_storage(storage, "old_backups")
        r_vac = cleanup_storage(storage, "vacuum")
        return {
            "ok": True,
            "action": "slim_all",
            "removed_files": int(r_tmp.get("removed_files", 0)) + int(r_bk.get("removed_files", 0)),
            "freed_bytes": (
                int(r_tmp.get("freed_bytes", 0))
                + int(r_bk.get("freed_bytes", 0))
                + int(r_vac.get("freed_bytes", 0))
            ),
            "details": {"tmp": r_tmp, "old_backups": r_bk, "vacuum": r_vac},
        }

    raise ValueError("不支持的清理动作，仅支持 tmp / vacuum / old_backups / old_memory / old_clipboard / slim_all")


def _model_actual_path(key: str, data_dir: str) -> str:
    if key == "htdemucs":
        from .tools import separate_tools
        return separate_tools.model_path(data_dir)
    from .tools import vision_models
    if key == "colorize":
        from .tools import colorizer
        return colorizer.model_path(data_dir) if hasattr(colorizer, "model_path") else (
            vision_models.dest_model_path("colorize", data_dir)
            if vision_models.is_installed("colorize", data_dir) else ""
        )
    return vision_models._mod(key).model_path(data_dir)


def models_overview(storage) -> dict:
    """汇总全部本地 ONNX 模型（4 个视觉模型 + 1 个音频分离模型）状态。"""
    from .tools import separate_tools, vision_models
    data_dir = _data_dir(storage)
    user_bin = os.path.join(data_dir, "bin")
    items = []

    for key in vision_models.KEYS:
        st = vision_models.status(key, data_dir)
        actual = _model_actual_path(key, data_dir)
        actual_bytes = os.path.getsize(actual) if actual and os.path.isfile(actual) else 0
        can_delete = bool(actual and os.path.isfile(actual) and _is_under(actual, user_bin))
        items.append({
            **st,
            "group": "image",
            "group_label": "图像处理",
            "path": actual,
            "actual_bytes": actual_bytes,
            "can_delete": can_delete,
        })

    sep = separate_tools.status(data_dir)
    sep_path = separate_tools.model_path(data_dir)
    sep_bytes = os.path.getsize(sep_path) if sep_path and os.path.isfile(sep_path) else 0
    items.append({
        "key": "htdemucs",
        "group": "audio",
        "group_label": "音频处理",
        "model": sep["model"],
        "label": "HT-Demucs 人声/伴奏分离模型",
        "installed": bool(sep["installed"]),
        "size": sep["size"],
        "size_mb": round(sep["size"] / 1048576),
        "license": sep["license"],
        "source": sep["source"],
        "usage": "用于高质量四轨源分离，拆分人声与纯伴奏",
        "download": sep["download"],
        "path": sep_path,
        "actual_bytes": sep_bytes,
        "can_delete": bool(sep_path and os.path.isfile(sep_path) and _is_under(sep_path, user_bin)),
    })

    installed_bytes = sum(x["actual_bytes"] for x in items if x["installed"])
    return {
        "models_dir": user_bin,
        "installed_count": sum(1 for x in items if x["installed"]),
        "total_count": len(items),
        "installed_bytes": installed_bytes,
        "items": items,
    }


def start_model_download(storage, key: str) -> dict:
    """后台启动指定 ONNX 模型下载（复用原 ModelDownloader 状态机）。"""
    key = str(key or "").strip().lower()
    data_dir = _data_dir(storage)

    if key == "htdemucs":
        from .tools import separate_tools
        st = separate_tools.download_state()
        if st.get("status") == "downloading":
            return {"ok": True, "already": True, "download": st}
        separate_tools.mark_started("正在准备下载人声分离模型…")

        def _worker():
            try:
                separate_tools.download_model(data_dir=data_dir)
            except Exception as exc:
                log.warning("下载 htdemucs 模型失败：%s", exc)
                separate_tools.mark_failed(str(exc))

        threading.Thread(target=_worker, name="dl-model-htdemucs", daemon=True).start()
        return {"ok": True, "already": False, "download": separate_tools.download_state()}

    from .tools import vision_models
    if key not in vision_models.KEYS:
        raise ValueError(f"不支持的模型：{key or '(空)'}")
    st = vision_models.download_state(key)
    if st.get("status") == "downloading":
        return {"ok": True, "already": True, "download": st}
    vision_models.mark_started(key, f"正在准备下载 {key} 模型…")

    def _worker():
        try:
            vision_models.download_model(key, data_dir=data_dir)
        except Exception as exc:
            log.warning("下载视觉模型 %s 失败：%s", key, exc)
            vision_models.mark_failed(key, str(exc))

    threading.Thread(target=_worker, name=f"dl-model-{key}", daemon=True).start()
    return {"ok": True, "already": False, "download": vision_models.download_state(key)}


def delete_local_model(storage, key: str) -> dict:
    """删除用户数据目录 bin/ 下的本地 ONNX 权重，移入回收站并重置推理会话。"""
    key = str(key or "").strip().lower()
    data_dir = _data_dir(storage)
    user_bin = os.path.join(data_dir, "bin")

    if key == "htdemucs":
        from .tools import separate_tools
        target = separate_tools.dest_model_path(data_dir)
        if not os.path.isfile(target) or not _is_under(target, user_bin):
            raise ValueError("该模型未在数据目录安装，无法删除")
        sz = os.path.getsize(target)
        _trash_or_unlink(target)
        if hasattr(separate_tools, "_slot"):
            separate_tools._slot.reset()
        return {"ok": True, "key": key, "freed_bytes": sz}

    from .tools import vision_models
    if key not in vision_models.KEYS:
        raise ValueError(f"不支持的模型：{key or '(空)'}")
    target = vision_models.dest_model_path(key, data_dir)
    if not os.path.isfile(target) or not _is_under(target, user_bin):
        raise ValueError("该模型未在数据目录安装（或为随包只读权重），无法删除")
    sz = os.path.getsize(target)
    _trash_or_unlink(target)
    try:
        vision_models.reset_session(key)
    except Exception as exc:
        log.warning("重置模型会话 %s 失败：%s", key, exc)
    return {"ok": True, "key": key, "freed_bytes": sz}


def toolbox_deps(storage) -> dict:
    """快速探测工具箱各可选外部依赖与本地 ONNX 模型就绪度（不触发重模块导入）。"""
    import importlib.util
    from .tools import video_tools

    has_ffmpeg = bool(video_tools.find_ffmpeg())
    has_mitm = importlib.util.find_spec("mitmproxy") is not None
    has_ocr = (
        importlib.util.find_spec("rapidocr_onnxruntime") is not None
        or importlib.util.find_spec("rapidocr") is not None
    )
    has_pymupdf = importlib.util.find_spec("fitz") is not None

    ov = models_overview(storage)
    vision_items = [m for m in ov["items"] if m.get("group") == "image"]
    vision_ok = sum(1 for m in vision_items if m.get("installed"))
    vision_total = len(vision_items)
    sep_item = next((m for m in ov["items"] if m.get("key") == "htdemucs"), None)
    has_sep = bool(sep_item and sep_item.get("installed"))

    tools = {
        "videos": (
            {"level": "ready", "label": "FFmpeg 已就绪", "detail": "视频压缩、剪辑、转码与提音频可直接运行"}
            if has_ffmpeg else
            {"level": "missing", "label": "缺少 FFmpeg", "detail": "进入页面后可一键自动下载或指定本机 FFmpeg"}
        ),
        "record": (
            {"level": "ready", "label": "FFmpeg 已就绪", "detail": "屏幕录制与裁剪编码引擎已就绪"}
            if has_ffmpeg else
            {"level": "missing", "label": "缺少 FFmpeg", "detail": "录屏依赖 FFmpeg，进入后可一键安装"}
        ),
        "audio": (
            {"level": "missing", "label": "缺少 FFmpeg", "detail": "音频剪辑、转码与降噪需先安装 FFmpeg"}
            if not has_ffmpeg else (
                {"level": "ready", "label": "全部就绪", "detail": "FFmpeg 与人声分离 ONNX 模型均已就绪"}
                if has_sep else
                {"level": "partial", "label": "核心就绪 · 分离模型按需", "detail": "剪辑/转码/降噪可用；人声分离模型可在页面或设置页按需下载"}
            )
        ),
        "images": (
            {"level": "ready", "label": f"视觉模型已就绪 ({vision_ok}/{vision_total})", "detail": "去水印、人像抠图、清晰化与上色模型均已安装"}
            if vision_ok == vision_total and vision_total > 0 else
            {"level": "partial", "label": f"核心可用 · AI 模型 {vision_ok}/{vision_total}", "detail": "基础裁剪/压缩/调色可用，缺失的 AI 增强模型可按需下载"}
        ),
        "screenshot": (
            {"level": "ready", "label": "本地 OCR 已就绪", "detail": "离线截图识字与多引擎翻译可直接运行"}
            if has_ocr else
            {"level": "partial", "label": "截图可用 · 缺离线 OCR", "detail": "截图与标注正常；离线识字需安装 rapidocr_onnxruntime"}
        ),
        "proxy": (
            {"level": "ready", "label": "mitmproxy 已就绪", "detail": "HTTP/HTTPS/WS 抓包代理与发包重放可直接启动"}
            if has_mitm else
            {"level": "missing", "label": "缺少 mitmproxy", "detail": "进入抓包页后可按引导安装 mitmproxy 依赖"}
        ),
        "pdftools": (
            {"level": "ready", "label": "PyMuPDF 已就绪", "detail": "20 项本地 PDF 整理、转换与压缩工具可用"}
            if has_pymupdf else
            {"level": "missing", "label": "缺少 PyMuPDF", "detail": "PDF 渲染与拆分转换需安装 PyMuPDF"}
        ),
        "pdf2cad": (
            {"level": "ready", "label": "PyMuPDF 已就绪", "detail": "PDF 矢量抽取转 DXF 引擎已就绪"}
            if has_pymupdf else
            {"level": "missing", "label": "缺少 PyMuPDF", "detail": "PDF 转 CAD 需安装 PyMuPDF 依赖"}
        ),
    }

    return {
        "deps": {
            "ffmpeg": has_ffmpeg,
            "mitmproxy": has_mitm,
            "rapidocr": has_ocr,
            "pymupdf": has_pymupdf,
            "vision_models": {"installed": vision_ok, "total": vision_total},
            "separate_model": has_sep,
        },
        "tools": tools,
    }
