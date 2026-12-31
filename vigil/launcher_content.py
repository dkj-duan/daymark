"""启动器的内容识别：剪贴板快照、文本类型判断、文件分组与本地暂存。

只做本地判断，不联网。识别结果里的动作都带临时文件路径（文本/图片）或
原始文件路径（资源管理器复制），由 execute_content 统一交接到目标工具。
临时文件落在系统 temp/vigil-import（既有的读放行目录），超过一天自动清理。
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.parse
import webbrowser

log = logging.getLogger("vigil.launcher.content")

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".ico", ".svg"}
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".flv", ".m4v", ".mpg",
              ".mpeg", ".ts", ".3gp", ".rmvb", ".rm"}
AUDIO_EXTS = {".mp3", ".wav", ".flac", ".aac", ".m4a", ".ogg", ".opus", ".wma", ".aiff", ".ape",
              ".ncm"}
JSON_EXTS = {".json", ".jsonl", ".ndjson", ".jsonc"}
COMPARE_EXTS = {".txt", ".md", ".log", ".csv", ".tsv", ".xml", ".yml", ".yaml", ".ini",
                ".html", ".htm", ".css", ".js", ".jsx", ".ts", ".tsx", ".py", ".java",
                ".go", ".rs", ".sql", ".sh", ".bat", ".ps1", ".docx", ".xlsx", ".pptx"}

TOOL_SPECS = {
    "images": {"label": "图片处理", "href": "#/images",
               "sub": "压缩 · 转格式 · 水印 · AI 增强", "unit": "张"},
    "videos": {"label": "视频处理", "href": "#/videos",
               "sub": "压缩 · 裁剪 · 转码 · GIF", "unit": "个"},
    "audio": {"label": "音频处理", "href": "#/audio",
              "sub": "剪辑 · 合并 · 降噪 · 转码", "unit": "个"},
    "pdf": {"label": "PDF 工具集", "href": "#/pdftools",
            "sub": "合并 · 拆分 · 压缩 · 提取文字", "unit": "个"},
    "json": {"label": "JSON 处理", "href": "#/json",
             "sub": "格式化 · 查询 · 转换 · 结构对比", "unit": "个"},
    "compare": {"label": "内容对比", "href": "#/compare",
                "sub": "文本 / 图片 / Office / PDF 对比", "unit": "个"},
}
_TOOL_ORDER = ("images", "videos", "audio", "pdf", "json", "compare")
_STAGE_PREFIX = "launcher-"
_STAGE_TTL_SEC = 24 * 3600
_STAGE_CLEAN_EVERY = 600
_last_clean = 0.0
_clip_lock = threading.Lock()
_clip_cache = {"seq": None, "content": None}


def _fmt_size(n: int) -> str:
    n = max(0, int(n or 0))
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 * 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    return f"{n / 1024 / 1024 / 1024:.2f} GB"


def _stage_dir() -> str:
    d = os.path.join(tempfile.gettempdir(), "vigil-import")
    os.makedirs(d, exist_ok=True)
    return d


def _clean_stage():
    global _last_clean
    now = time.time()
    if now - _last_clean < _STAGE_CLEAN_EVERY:
        return
    _last_clean = now
    try:
        for name in os.listdir(_stage_dir()):
            if not name.startswith(_STAGE_PREFIX):
                continue
            full = os.path.join(_stage_dir(), name)
            try:
                if os.path.isfile(full) and now - os.path.getmtime(full) > _STAGE_TTL_SEC:
                    os.remove(full)
            except OSError:
                continue
    except OSError:
        log.debug("启动器暂存目录清理失败", exc_info=True)


def _stage_text(text: str, ext: str = ".txt") -> str:
    _clean_stage()
    raw = str(text or "")
    if not raw:
        return ""
    ext = ext if re.match(r"^\.[a-z0-9]{1,10}$", ext or "") else ".txt"
    digest = hashlib.sha1(f"{ext}\0{raw}".encode("utf-8", "replace")).hexdigest()[:16]
    path = os.path.join(_stage_dir(), f"{_STAGE_PREFIX}{digest}{ext}")
    if not os.path.isfile(path):
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as fp:
                fp.write(raw)
        except OSError:
            log.warning("启动器文本暂存失败", exc_info=True)
            return ""
    return path


def _stage_clipboard_image(seq: int) -> str:
    from . import clipboard as clip
    try:
        if not (clip._has_format(clip.CF_DIB) or clip._has_format(clip.CF_DIBV5)
                or clip._has_format(clip._png_format_id())):
            return ""
        from PIL import ImageGrab
    except Exception:
        log.info("剪贴板图片识别跳过：缺少 Pillow 或当前平台不支持")
        return ""
    _clean_stage()
    path = os.path.join(_stage_dir(), f"{_STAGE_PREFIX}clip-{seq or int(time.time() * 1000)}.png")
    if os.path.isfile(path):
        return path
    try:
        img = ImageGrab.grabclipboard()
        if img is None or isinstance(img, list):
            return ""
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA")
        img.save(path, format="PNG")
        return path
    except Exception:
        log.warning("剪贴板图片暂存失败", exc_info=True)
        return ""


def _image_info(path: str):
    try:
        from PIL import Image
        with Image.open(path) as im:
            return im.size
    except Exception:
        return None


def _preview(text: str, limit: int = 180) -> str:
    s = str(text or "").strip()
    s = re.sub(r"\r\n?", "\n", s)
    if len(s) <= limit:
        return s
    return s[:limit] + "…"


def _action(tool: str, title: str, sub: str, **extra) -> dict:
    seed = f"{tool}|{title}|{extra.get('paths') or extra.get('url') or extra.get('qr_text') or ''}"
    return {
        "id": f"content-{tool}-{hashlib.sha1(seed.encode('utf-8', 'replace')).hexdigest()[:10]}",
        "kind": "content-open",
        "tool": tool,
        "title": title,
        "sub": sub,
        **extra,
    }


def _lan_targets(storage) -> list:
    """可作为发送目标的已配对设备（凭据版本对得上的才算）。

    凭据版本对不上 = 密钥已作废，发过去也连不上，那条设备由「局域网传输」
    页面提示重新配对，启动器这里直接不列。
    """
    if storage is None:
        return []
    try:
        from .lan_transfer import KEY_VER
        rows = storage.list_lan_peers() or []
    except Exception:
        log.debug("启动器读取局域网设备列表失败", exc_info=True)
        return []
    out = []
    for row in rows:
        try:
            if int(row.get("key_ver") or 0) != KEY_VER:
                continue
            did = str(row.get("device_id") or "").strip()
            if not did:
                continue
            port = int(row.get("last_port") or 0)
            out.append({
                "peer_id": did,
                "peer_name": str(row.get("name") or did),
                "addr": f"{row.get('last_ip') or '地址未知'}:{port}" if port
                        else str(row.get("last_ip") or "地址未知"),
            })
        except (AttributeError, TypeError, ValueError, OverflowError) as exc:
            log.debug("启动器跳过无效的局域网设备记录（%s）", type(exc).__name__)
            continue
    return out


def _tool_for_path(path: str):
    ext = os.path.splitext(str(path or ""))[1].lower()
    if ext in IMAGE_EXTS:
        return "images"
    if ext in VIDEO_EXTS:
        return "videos"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext == ".pdf":
        return "pdf"
    if ext in JSON_EXTS:
        return "json"
    if ext in COMPARE_EXTS:
        return "compare"
    return None


_FILE_TITLES = {
    "images": "图片", "videos": "视频", "audio": "音频", "pdf": "PDF",
    "json": "JSON", "compare": "文本文件",
}


def _file_content(storage, paths) -> dict | None:
    files = []
    for raw in paths or []:
        if not raw:
            continue
        try:
            full = os.path.abspath(os.path.expanduser(str(raw).strip().strip('"')))
        except (OSError, ValueError):
            continue
        if os.path.isfile(full):
            files.append(full)
    if not files:
        return None
    groups: dict[str, list] = {}
    unknown: list[str] = []
    for path in files:
        tool = _tool_for_path(path)
        if tool:
            groups.setdefault(tool, []).append(path)
        else:
            unknown.append(path)
    total_size = 0
    for path in files:
        try:
            total_size += os.path.getsize(path)
        except OSError:
            pass
    names = [os.path.basename(p) for p in files]
    image_path = ""
    if groups.get("images"):
        image_path = groups["images"][0]
    one = len(files) == 1
    if one:
        path = files[0]
        tool = _tool_for_path(path)
        title = _FILE_TITLES.get(tool or "", "文件")
        try:
            size = os.path.getsize(path)
        except OSError:
            size = 0
        dims = _image_info(path) if tool == "images" else None
        dim = f"{dims[0]}×{dims[1]} · " if dims else ""
        staged = names[0].startswith(_STAGE_PREFIX)
        sub = f"{dim}{_fmt_size(size)}" if (tool == "images" and staged) \
            else f"{names[0]} · {dim}{_fmt_size(size)}"
        preview = "剪贴板图片" if (tool == "images" and staged) else names[0]
        kind = "image" if tool == "images" else "file"
    else:
        parts = []
        for tool in _TOOL_ORDER:
            if groups.get(tool):
                unit = TOOL_SPECS[tool]["unit"]
                parts.append(f"{TOOL_SPECS[tool]['label']} {len(groups[tool])} {unit}")
        if unknown:
            parts.append(f"其它 {len(unknown)} 个")
        title = f"{len(files)} 个文件"
        if groups.get("images") and len(groups["images"]) == len(files):
            title = f"{len(files)} 张图片"
        sub = " · ".join(parts)
        preview = " / ".join(names[:3]) + ("…" if len(names) > 3 else "")
        kind = "images" if groups.get("images") and len(groups["images"]) == len(files) else "files"
    actions = []
    # 局域网直传排最前：它是「直接把文件送到另一台电脑」，比「发去某个工具处理」
    # 更贴近「我想把这个文件给对面」这个意图
    for target in _lan_targets(storage):
        actions.append(_action(
            "lan", f"局域网 · {target['peer_name']}",
            f"直传到 {target['peer_name']}（{target['addr']}）",
            paths=files, peer_id=target["peer_id"], peer_name=target["peer_name"]))
    for tool in _TOOL_ORDER:
        items = groups.get(tool) or []
        if not items:
            continue
        spec = TOOL_SPECS[tool]
        act_paths = items
        action_sub = spec["sub"]
        if tool == "compare" and len(items) > 2:
            act_paths = items[:2]
            action_sub = f"前 2 个 · 共 {len(items)} 个；{spec['sub']}"
        label = spec["label"]
        if tool == "compare" and len(items) > 2:
            label = f"{label}（前 2 个）"
        elif len(items) > 1:
            label = f"{label}（{len(items)} {spec['unit']}）"
        actions.append(_action(tool, label, action_sub, paths=act_paths))
        if tool == "compare" and len(items) == 1 and os.path.splitext(items[0])[1].lower() in (".csv", ".tsv"):
            delim = "\t" if os.path.splitext(items[0])[1].lower() == ".tsv" else ","
            actions.append(_action("json", "转成 JSON 打开", "按首行表头转成 JSON 数组",
                                   paths=[items[0]], convert="csv", delimiter=delim))
        if tool == "images":
            actions.append(_action(
                "qr", "二维码识别" + ("（第 1 张）" if len(items) > 1 else ""),
                "识别图片中的二维码", paths=[items[0]]))
        if tool == "pdf":
            actions.append(_action(
                "compare", "PDF 内容对比" + ("（前 2 个）" if len(items) > 1 else ""),
                "逐行/逐页查看 PDF 文本", paths=items[:2]))
    if unknown:
        actions.append(_action("open", "用默认应用打开", os.path.basename(unknown[0]),
                               paths=[unknown[0]]))
    if unknown and len(unknown) > 1:
        actions.append(_action("reveal", "在资源管理器中显示", f"{len(unknown)} 个未识别文件",
                               paths=[unknown[0]]))
    if files and not any(a["tool"] == "reveal" for a in actions):
        actions.append(_action("reveal", "在资源管理器中显示",
                               f"共 {len(files)} 个文件", paths=[files[0]]))
    return {
        "kind": kind,
        "title": title,
        "sub": sub,
        "preview": preview,
        "image_path": image_path,
        "size": total_size,
        "lines": 0,
        "file_count": len(files),
        "actions": actions,
    }


def _csv_info(text: str):
    lines = [ln for ln in text.splitlines() if ln.strip()][:8]
    if len(lines) < 2:
        return None
    for delim in (",", "\t", ";", "|"):
        counts = [ln.count(delim) for ln in lines[:5]]
        if not counts or counts[0] < 1 or len(set(counts)) != 1:
            continue
        try:
            rows = list(csv.reader(io.StringIO("\n".join(lines)), delimiter=delim))
        except csv.Error:
            continue
        width = counts[0] + 1
        if width < 2 or any(len(r) != width for r in rows):
            continue
        return delim, len(text.splitlines()), width
    return None


_CODE_RULES = (
    ("Python", ".py", r"(?m)^\s*(?:def |class |import \w|from [\w.]+\s+import )|^\s*#!.*python"),
    ("JavaScript", ".js",
     r"(?m)^\s*(?:const |let |var |function |import .+ from |export default |export const )|=>"),
    ("TypeScript", ".ts", r"(?m)^\s*(?:interface |type \w+ =|enum |import type )|:\s*(?:string|number|boolean)\b"),
    ("SQL", ".sql", r"(?im)^\s*(?:select|insert\s+into|update\s+\w+\s+set|create\s+table|alter\s+table)\b"),
    ("HTML", ".html", r"(?i)<!doctype\s+html|<html[\s>]"),
    ("CSS", ".css", r"(?m)^\s*[.#]?[\w-]+\s*\{[^}]*:[^}]*\}"),
    ("Shell", ".sh", r"(?m)^(?:#!.*\b(?:ba|z|fi)?sh\b|\s*(?:sudo|cd|ls|npm|git|pip)\s+[-\w])"),
    ("Java", ".java", r"(?m)^\s*(?:public|private|protected)\s+(?:static\s+)?(?:class|interface|void|int|String)"),
    ("Go", ".go", r"(?m)^\s*package\s+\w+|^\s*func\s+\w+\s*\("),
    ("Rust", ".rs", r"(?m)^\s*(?:fn |use |impl |pub fn )"),
)


def _code_hint(text: str):
    for label, ext, pattern in _CODE_RULES:
        try:
            if re.search(pattern, text):
                return label, ext
        except re.error:
            continue
    return None


def _text_actions(kind: str, path: str, extra: dict | None = None) -> list:
    actions = []
    if kind in ("json", "jsonl"):
        actions.append(_action("json", "用 JSON 处理打开",
                               "格式化 · 查询 · 转换 · 结构对比", paths=[path]))
        actions.append(_action("compare", "内容对比", "和另一份文本逐行对比", paths=[path]))
    elif kind in ("csv", "tsv"):
        actions.append(_action("json", "转成 JSON 打开", "按首行表头转成 JSON 数组",
                               paths=[path], convert="csv", delimiter=(extra or {}).get("delimiter")))
        actions.append(_action("compare", "内容对比", "逐行查看表格文本", paths=[path]))
    elif kind == "code":
        actions.append(_action("note", "新建笔记", "把代码存进笔记，继续编辑", paths=[path]))
        actions.append(_action("compare", "内容对比", "逐行查看代码", paths=[path]))
    elif kind == "url":
        actions = []  # url 不使用临时文件
    else:
        actions.append(_action("note", "新建笔记", "保存到笔记，继续编辑", paths=[path]))
        actions.append(_action("compare", "内容对比", "和另一份文本逐行对比", paths=[path]))
    return actions


def _text_content(storage, text: str) -> dict | None:
    raw = str(text or "").replace("\x00", "").strip("\r\n ")
    if not raw:
        return None
    size = len(raw.encode("utf-8", "replace"))
    lines = raw.count("\n") + 1
    preview = _preview(raw)
    if len(raw) > 8 * 1024 * 1024:
        path = _stage_text(raw, ".txt")
        return {
            "kind": "text", "title": "大段文本", "sub": f"{_fmt_size(size)} · {lines} 行",
            "preview": preview, "image_path": "", "size": size, "lines": lines,
            "actions": _text_actions("text", path),
        }

    # 路径文本：资源管理器复制文件时常同时写路径到剪贴板
    path_lines = [ln.strip().strip('"') for ln in raw.splitlines() if ln.strip()]
    if path_lines and all(os.path.isfile(p) for p in path_lines):
        got = _file_content(storage, path_lines)
        if got:
            return got

    # JSON / JSONL
    try:
        value = json.loads(raw)
        kind = "json"
        top = "对象" if isinstance(value, dict) else "数组" if isinstance(value, list) else (
            "字符串" if isinstance(value, str) else "数字" if isinstance(value, (int, float)) else "值")
        sub = f"{_fmt_size(size)} · {lines} 行 · {top}"
        path = _stage_text(raw, ".json")
        return {
            "kind": kind, "title": "JSON", "sub": sub, "preview": preview,
            "image_path": "", "size": size, "lines": lines,
            "actions": _text_actions(kind, path),
        }
    except (ValueError, TypeError):
        pass
    nonempty = [ln for ln in raw.splitlines() if ln.strip()]
    if len(nonempty) >= 2:
        try:
            for line in nonempty:
                json.loads(line)
            path = _stage_text(raw, ".jsonl")
            return {
                "kind": "jsonl", "title": "JSONL",
                "sub": f"{_fmt_size(size)} · {len(nonempty)} 行 · 逐行 JSON",
                "preview": preview, "image_path": "", "size": size, "lines": lines,
                "actions": _text_actions("jsonl", path),
            }
        except (ValueError, TypeError):
            pass

    # URL
    if re.fullmatch(r"https?://[^\s]+", raw):
        host = urllib.parse.urlparse(raw).netloc or "链接"
        return {
            "kind": "url", "title": "链接", "sub": f"{host} · {_fmt_size(size)}",
            "preview": raw, "image_path": "", "size": size, "lines": 1,
            "actions": [
                _action("url", "打开链接", host, url=raw),
                _action("qr", "生成二维码", "把链接生成二维码", qr_text=raw),
            ],
        }

    # CSV / TSV
    csv_info = _csv_info(raw)
    if csv_info:
        delim, rows, cols = csv_info
        kind = "tsv" if delim == "\t" else "csv"
        ext = ".tsv" if kind == "tsv" else ".csv"
        path = _stage_text(raw, ext)
        title = "TSV" if kind == "tsv" else "CSV"
        return {
            "kind": kind, "title": title, "sub": f"{_fmt_size(size)} · {rows} 行 × {cols} 列",
            "preview": preview, "image_path": "", "size": size, "lines": rows,
            "actions": _text_actions(kind, path, {"delimiter": delim}),
        }

    # 代码
    code = _code_hint(raw)
    if code and (lines > 1 or len(raw) >= 80):
        label, ext = code
        path = _stage_text(raw, ext)
        return {
            "kind": "code", "title": label, "sub": f"{_fmt_size(size)} · {lines} 行 · 代码",
            "preview": preview, "image_path": "", "size": size, "lines": lines,
            "actions": _text_actions("code", path),
        }

    # 长文本 / 多行文本
    if lines > 1 or len(raw) >= 80:
        path = _stage_text(raw, ".txt")
        return {
            "kind": "text", "title": "文本", "sub": f"{_fmt_size(size)} · {lines} 行",
            "preview": preview, "image_path": "", "size": size, "lines": lines,
            "actions": _text_actions("text", path),
        }
    return None


def detect_content(storage, text: str = "", paths=None) -> dict | None:
    if paths:
        got = _file_content(storage, paths)
    elif text:
        got = _text_content(storage, text)
    else:
        got = None
    if got:
        got["source"] = "paste"
    return got


def clipboard_content(storage) -> dict | None:
    """读取系统剪贴板并识别。按剪贴板序号缓存，图片只在变化时重新落盘。"""
    try:
        from . import clipboard as clip
        seq = clip._clipboard_seq()
    except Exception:
        return None
    with _clip_lock:
        if _clip_cache["seq"] == seq:
            return _clip_cache["content"]
    content = None
    try:
        if clip._has_format(clip.CF_HDROP):
            content = _file_content(storage, clip.read_files())
        elif clip._has_format(clip.CF_DIB) or clip._has_format(clip.CF_DIBV5) \
                or clip._has_format(clip._png_format_id()):
            image_path = _stage_clipboard_image(seq)
            if image_path:
                content = _file_content(storage, [image_path])
        if content is None and clip._has_format(clip.CF_UNICODETEXT):
            content = _text_content(storage, clip.read_text())
    except Exception:
        log.warning("启动器读取剪贴板失败（忽略）", exc_info=True)
    if content is not None:
        content["seq"] = seq
        content["source"] = "clipboard"
        # 剪贴板图片是暂存文件，不把 launcher-xxx.png 这种内部名字露给用户
        if content.get("kind") == "image" and content.get("image_path") and content.get("file_count") == 1:
            path = content["image_path"]
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            dims = _image_info(path)
            content["sub"] = (f"{dims[0]}×{dims[1]} · " if dims else "") + _fmt_size(size)
            content["preview"] = "剪贴板图片"
    with _clip_lock:
        _clip_cache["seq"] = seq
        _clip_cache["content"] = content
    return content


def _read_text_path(path: str) -> str:
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fp:
        return fp.read()


def _csv_to_json(path: str, delimiter=None) -> tuple[str, int]:
    delimiter = delimiter or ("\t" if os.path.splitext(path)[1].lower() == ".tsv" else ",")
    with open(path, "r", encoding="utf-8-sig", newline="") as fp:
        rows = list(csv.reader(fp, delimiter=delimiter))
    if not rows:
        raise ValueError("CSV 是空的")
    if len(rows) > 200000:
        raise ValueError("CSV 超过 20 万行，先拆分再处理")
    headers = [str(x).strip() or f"column_{i + 1}" for i, x in enumerate(rows[0])]
    data = []
    for row in rows[1:]:
        if not any(str(cell).strip() for cell in row):
            continue
        data.append({headers[i]: (row[i] if i < len(row) else "") for i in range(len(headers))})
    out = _stage_text(json.dumps(data, ensure_ascii=False, indent=2), ".json")
    if not out:
        raise ValueError("无法暂存转换结果")
    return out, len(data)


def _open_path(path: str) -> bool:
    try:
        if os.name == "nt":
            os.startfile(path)  # noqa: S606
        else:
            webbrowser.open(urllib.parse.urljoin("file:", path))
        return True
    except Exception:
        log.warning("启动器打开文件失败：%s", path, exc_info=True)
        return False


def _reveal_path(path: str) -> bool:
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])  # noqa: S603
        else:
            _open_path(os.path.dirname(path) or ".")
        return True
    except Exception:
        log.warning("启动器定位文件失败：%s", path, exc_info=True)
        return False


def _navigate_with_paths(href: str, paths: list[str]) -> str:
    qs = urllib.parse.urlencode([("in", p) for p in paths])
    return f"{href}?{qs}"


def execute_content(storage, item: dict) -> dict:
    """执行识别结果里的动作：URL / 笔记 / 默认打开 / 定位 / 文件工具。"""
    tool = str((item or {}).get("tool") or "")
    raw_paths = item.get("paths") or []
    paths = []
    for raw in raw_paths if isinstance(raw_paths, list) else [raw_paths]:
        try:
            full = os.path.abspath(os.path.expanduser(str(raw or "").strip().strip('"')))
        except (OSError, ValueError):
            continue
        if os.path.isfile(full):
            paths.append(full)

    if tool == "url":
        url = str(item.get("url") or "").strip()
        if not re.match(r"^https?://", url, re.I):
            return {"ok": False, "error": "只能打开 http/https 链接"}
        webbrowser.open(url, new=2)
        return {"ok": True, "message": "已在浏览器打开链接"}

    if tool == "note":
        if not paths:
            return {"ok": False, "error": "没有可保存的文本"}
        try:
            text = _read_text_path(paths[0])
        except OSError as e:
            return {"ok": False, "error": f"读取暂存文本失败：{e}"}
        first = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")[:80]
        note = storage.add_note(title=first or "启动器内容", body=text)
        return {"ok": True, "navigate": f"#/notes/{note['uid']}", "message": "已新建笔记"}

    if tool in ("open", "reveal"):
        if not paths:
            return {"ok": False, "error": "文件不存在"}
        ok = _open_path(paths[0]) if tool == "open" else _reveal_path(paths[0])
        return {"ok": True, "message": "已打开" if tool == "open" else "已在资源管理器中显示"} \
            if ok else {"ok": False, "error": "系统没有打开该文件"}

    if tool == "qr":
        if item.get("qr_text"):
            text = str(item.get("qr_text") or "")
            return {"ok": True, "navigate": f"#/qr?text={urllib.parse.quote(text)}",
                    "message": "已送到二维码工具"}
        if not paths:
            return {"ok": False, "error": "没有可识别的图片"}
        image = paths[0]
        try:
            from .web_streams import FileStreamsMixin
            FileStreamsMixin.allow_user_path(image)
        except Exception:
            log.debug("二维码图片路径放行失败（跳过）", exc_info=True)
        return {
            "ok": True,
            "navigate": f"#/qr?in={urllib.parse.quote(image)}",
            "message": "已送到二维码识别",
        }

    if not paths:
        return {"ok": False, "error": "没有可打开的文件"}

    if tool == "json" and item.get("convert") == "csv":
        try:
            json_path, row_count = _csv_to_json(paths[0], item.get("delimiter"))
        except (OSError, ValueError) as e:
            return {"ok": False, "error": f"CSV 转换失败：{e}"}
        paths = [json_path]
        message = f"CSV 已转成 JSON · {row_count} 行"
    else:
        message = f"已发送 {len(paths)} 个文件" if len(paths) > 1 else ""

    spec = TOOL_SPECS.get(tool)
    if not spec:
        return {"ok": False, "error": f"未知的内容工具：{tool}"}
    if tool == "compare":
        paths = paths[:2]
    if tool == "qr":
        paths = paths[:1]
    try:
        from .web_streams import FileStreamsMixin
        for path in paths:
            FileStreamsMixin.allow_user_path(path)
    except Exception:
        log.debug("启动器路径放行失败（跳过）", exc_info=True)
    return {
        "ok": True,
        "navigate": _navigate_with_paths(spec["href"], paths),
        **({"message": message} if message else {}),
    }
