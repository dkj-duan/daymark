"""AI 批量重命名引擎（参考 NameQuick / Renamer.ai / PowerRename / Hazel 最佳实践）。

能力：
- 多源上下文提取：文件名 + 父目录 + 修改时间 + 文本/代码/PDF/DOCX/PPTX/XLSX 正文摘要
  + 图片纯字节头尺寸（零 PIL 阻塞）/ JPEG EXIF 日期 / 本地 RapidOCR 识字 / 可选 Vision 缩略图；
- 严格隐私与安全：凭据区文件（auto_graph.path_is_sensitive）绝不读取正文或发送图片；
  强制保留原扩展名、清理 Windows 非法字符、拒绝系统保留名；
- 混合模板槽位：{date}_{ai}_{n} 等确定性字段由程序锁死，AI 只填语义槽位；
- 跨批风格一致性 + 有界并发：首批产出样例注入后续批次，其余批次 2 并发加速；
- 支持多轮润色（refine_note + current_names）、单行重生成（style_examples）、
  上下文透明度预览、以及可取消的后台进度任务。
"""
from __future__ import annotations

import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
import io
import json
import logging
import os
import re
import struct
import threading
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile

from ..auto_graph import path_is_sensitive
from .. import peek as peek_mod
from . import file_manager as fm

log = logging.getLogger("vigil.ai_rename")

CHUNK_SIZE = 20
MAX_FILES = 100
SNIPPET_CHARS = 1200
MAX_VISION_PER_BATCH = 8
MAX_WORKERS = 2

_INVALID_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f]+')
_MULTI_SPACE_RE = re.compile(r"\s+")
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)
_TPL_SEQ_RE = re.compile(r"\{n(?::0?(\d+)d?)?\}")

_TEXT_EXTS = frozenset((
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".jsonl", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".conf", ".properties", ".log", ".xml", ".html", ".htm",
    ".css", ".scss", ".less", ".sass", ".vue", ".svelte",
    ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".kt", ".gradle", ".go", ".rs",
    ".c", ".cpp", ".h", ".hpp", ".swift", ".dart", ".rb", ".php", ".lua", ".r",
    ".sql", ".sh", ".bat", ".ps1", ".diff", ".patch", ".proto", ".graphql",
))
_IMG_EXTS = frozenset((
    ".jpg", ".jpeg", ".jfif", ".png", ".webp", ".gif", ".bmp",
    ".tif", ".tiff", ".heic", ".heif", ".avif",
))
_MEDIA_EXTS = frozenset((".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v",
                         ".mp3", ".flac", ".wav", ".m4a", ".aac", ".ogg", ".opus"))

CASE_STYLES = ("keep", "lower", "kebab", "snake")
LANG_MODES = ("auto", "zh", "en")

# 后台任务注册表（最多保留最近 12 条，防止内存累积）
_JOBS: dict[str, dict] = {}
_JOBS_LOCK = threading.Lock()
_MAX_JOBS = 12


def _fmt_mtime(ts_ms: int | None) -> str:
    if not ts_ms:
        return ""
    try:
        return datetime.fromtimestamp(ts_ms / 1000.0).strftime("%Y-%m-%d")
    except (OSError, ValueError, OverflowError):
        return ""


def _estimate_tokens(text: str) -> int:
    if not text:
        return 0
    ascii_chars = sum(1 for ch in text if ord(ch) < 128)
    non_ascii = len(text) - ascii_chars
    return max(1, int(ascii_chars / 3.8 + non_ascii * 1.15))


def _extract_pdf_snippet(path: str, limit: int = SNIPPET_CHARS) -> str:
    try:
        import pymupdf
        with pymupdf.open(path) as doc:
            if doc.needs_pass:
                return ""
            parts = []
            total = 0
            for i in range(min(2, doc.page_count)):
                txt = (doc[i].get_text("text") or "").strip()
                if txt:
                    parts.append(txt)
                    total += len(txt)
                if total >= limit:
                    break
            return _MULTI_SPACE_RE.sub(" ", " ".join(parts)).strip()[:limit]
    except Exception as exc:
        log.debug("PDF 摘要提取跳过 %s：%s", path, exc)
        return ""


def _extract_pptx_snippet(path: str, limit: int = SNIPPET_CHARS) -> str:
    """零重依赖快速提取 PPTX 前 3 页幻灯片文字标题。"""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            slides = sorted(
                n for n in zf.namelist()
                if re.match(r"^ppt/slides/slide\d+\.xml$", n)
            )
            # 按数字页号排序
            slides.sort(key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)))
            parts = []
            total = 0
            for name in slides[:3]:
                root = ET.fromstring(zf.read(name))
                texts = [el.text.strip() for el in root.iter()
                         if el.tag.endswith("}t") and el.text and el.text.strip()]
                if texts:
                    seg = " ".join(texts)
                    parts.append(seg)
                    total += len(seg)
                if total >= limit:
                    break
            return _MULTI_SPACE_RE.sub(" ", " | ".join(parts)).strip()[:limit]
    except Exception as exc:
        log.debug("PPTX 摘要提取跳过 %s：%s", path, exc)
        return ""


def _extract_xlsx_snippet(path: str, limit: int = SNIPPET_CHARS) -> str:
    """只读流式提取 Excel 工作表名与首张表前 5 行表头/样本。"""
    try:
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            sheet_names = list(wb.sheetnames)[:6]
            ws = wb[sheet_names[0]] if sheet_names else None
            rows_txt = []
            if ws is not None:
                for i, row in enumerate(ws.iter_rows(values_only=True)):
                    if i >= 5:
                        break
                    cells = [str(c).strip()[:40] for c in row[:10] if c is not None and str(c).strip()]
                    if cells:
                        rows_txt.append(", ".join(cells))
            parts = []
            if sheet_names:
                parts.append("工作表: " + "/".join(sheet_names))
            if rows_txt:
                parts.append("内容: " + " ; ".join(rows_txt))
            return _MULTI_SPACE_RE.sub(" ", " | ".join(parts)).strip()[:limit]
        finally:
            wb.close()
    except Exception as exc:
        log.debug("XLSX 摘要提取跳过 %s：%s", path, exc)
        return ""


def _extract_jpeg_exif_date(path: str) -> str:
    """只读 JPEG 头部 APP1 尝试取拍摄日期（不扫图像数据）。"""
    try:
        with open(path, "rb") as f:
            data = f.read(64 * 1024)
        if not data.startswith(b"\xff\xd8"):
            return ""
        m = re.search(rb"(20\d{2}|19\d{2}):(0[1-9]|1[0-2]):([0-2]\d|3[01]) [0-2]\d:[0-5]\d", data)
        if m:
            return f"{m.group(1).decode()}-{m.group(2).decode()}-{m.group(3).decode()}"
    except Exception as _exc:
        log.debug("忽略非致命异常（%s）", _exc)
    return ""


def _encode_vision_thumb(path: str, max_side: int = 512) -> str:
    """生成轻量 base64 JPEG 缩略图 Data URL 供支持多模态视觉的模型识图。"""
    try:
        if os.path.getsize(path) > 40 * 1024 * 1024:
            return ""
        from PIL import Image, ImageOps
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((max_side, max_side), Image.Resampling.BILINEAR)
            rgb = img.convert("RGB")
            buf = io.BytesIO()
            rgb.save(buf, "JPEG", quality=78)
            raw = buf.getvalue()
            if len(raw) > 220 * 1024:
                buf = io.BytesIO()
                img.thumbnail((384, 384), Image.Resampling.BILINEAR)
                img.convert("RGB").save(buf, "JPEG", quality=70)
                raw = buf.getvalue()
            b64 = base64.b64encode(raw).decode("ascii")
            return f"data:image/jpeg;base64,{b64}"
    except Exception as e:
        log.debug("Vision 缩略图生成跳过 %s：%s", path, e)
        return ""


def _extract_image_meta(path: str, use_ocr: bool = False,
                        use_vision: bool = False) -> tuple[str, str, str, str]:
    """返回 (摘要文本, 来源标签 'vision'|'ocr'|'exif'|'filename', vision_data_url, taken_date)。"""
    parts = []
    source = "filename"
    vision_url = ""
    taken_date = ""

    # 微秒级纯字节头读尺寸，彻底避免 Pillow 扫描整张 PNG
    dims = peek_mod._probe_image_size(path)
    if dims:
        parts.append(f"尺寸 {dims[0]}x{dims[1]}")

    ext_l = os.path.splitext(path)[1].lower()
    if ext_l in (".jpg", ".jpeg", ".jfif"):
        dt = _extract_jpeg_exif_date(path)
        if dt:
            taken_date = dt
            parts.append(f"拍摄日期 {dt}")
            source = "exif"

    if use_ocr:
        try:
            from . import ocr_tools
            if ocr_tools.rapid_ocr_available():
                with open(path, "rb") as f:
                    raw = f.read(12 * 1024 * 1024)
                txt = ocr_tools.rapid_ocr_text(raw)
                txt = _MULTI_SPACE_RE.sub(" ", str(txt or "")).strip()[:600]
                if txt:
                    parts.append(f"图片OCR文字: {txt}")
                    source = "ocr"
        except Exception as e:
            log.debug("图片 OCR 跳过 %s：%s", path, e)

    if use_vision:
        vision_url = _encode_vision_thumb(path)
        if vision_url:
            source = "vision"

    return "；".join(parts), source, vision_url, taken_date


def _find_ffprobe() -> str:
    """优先复用应用内已发现的 ffmpeg 同目录 ffprobe，再回退系统 PATH。"""
    import shutil
    try:
        from . import video_tools
        ffmpeg = video_tools.find_ffmpeg()
        if ffmpeg:
            probe_name = "ffprobe.exe" if os.name == "nt" else "ffprobe"
            cand = os.path.join(os.path.dirname(ffmpeg), probe_name)
            if os.path.isfile(cand):
                return cand
    except Exception as exc:
        log.debug("定位内置 ffprobe 失败：%s", exc)
    return shutil.which("ffprobe") or ""


def _extract_media_meta(path: str) -> str:
    """尝试快速用 ffprobe 提取音视频标题/时长/分辨率（失败静默回退）。"""
    import subprocess
    ffprobe = _find_ffprobe()
    if not ffprobe:
        return ""
    try:
        proc = subprocess.run(
            [ffprobe, "-v", "error", "-print_format", "json",
             "-show_format", "-show_streams", path],
            capture_output=True, text=True, timeout=2.0,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        if proc.returncode != 0 or not proc.stdout:
            return ""
        info = json.loads(proc.stdout)
        parts = []
        fmt = info.get("format") or {}
        tags = {str(k).lower(): str(v).strip() for k, v in (fmt.get("tags") or {}).items() if v}
        for key, label in (("title", "标题"), ("artist", "作者"), ("album", "专辑")):
            if tags.get(key):
                parts.append(f"{label} {tags[key][:60]}")
        dur = float(fmt.get("duration") or 0)
        if dur > 0:
            mins, secs = divmod(int(round(dur)), 60)
            parts.append(f"时长 {mins}分{secs:02d}秒" if mins else f"时长 {secs}秒")
        for s in (info.get("streams") or []):
            if s.get("codec_type") == "video" and s.get("width") and s.get("height"):
                parts.append(f"分辨率 {s['width']}x{s['height']}")
                break
        return "；".join(parts)
    except Exception as exc:
        log.debug("ffprobe 元数据提取跳过 %s：%s", path, exc)
        return ""


def _gather_context(path: str, read_content: bool, read_image_ocr: bool,
                    use_vision: bool = False) -> dict:
    """采集单个文件的命名上下文（严格遵守凭据区不读正文/不发图片规则）。"""
    name = os.path.basename(path)
    stem, ext = os.path.splitext(name)
    is_dir = os.path.isdir(path)
    parent = os.path.basename(os.path.dirname(path.rstrip("\\/")))
    try:
        st = os.stat(path)
        size = 0 if is_dir else int(st.st_size)
        mtime = int(st.st_mtime * 1000)
    except OSError:
        size, mtime = 0, 0

    snippet = ""
    source = "filename"
    vision_url = ""
    taken_date = ""
    if not is_dir and (read_content or read_image_ocr or use_vision):
        if path_is_sensitive(path):
            source = "sensitive"
        else:
            ext_l = ext.lower()
            if read_content and ext_l in _TEXT_EXTS:
                raw = fm.read_text_snippet(path)
                snippet = _MULTI_SPACE_RE.sub(" ", str(raw or "")).strip()[:SNIPPET_CHARS]
                if snippet:
                    source = "content"
            elif read_content and ext_l == ".pdf":
                snippet = _extract_pdf_snippet(path)
                if snippet:
                    source = "content"
            elif read_content and ext_l == ".docx":
                try:
                    prev = fm.read_text_preview(path)
                    snippet = _MULTI_SPACE_RE.sub(" ", str(prev.get("text") or "")).strip()[:SNIPPET_CHARS]
                    if snippet:
                        source = "content"
                except Exception as _exc:
                    log.debug("忽略非致命异常（%s）", _exc)
            elif read_content and ext_l == ".pptx":
                snippet = _extract_pptx_snippet(path)
                if snippet:
                    source = "content"
            elif read_content and ext_l == ".xlsx":
                snippet = _extract_xlsx_snippet(path)
                if snippet:
                    source = "content"
            elif ext_l in _IMG_EXTS:
                snippet, source, vision_url, taken_date = _extract_image_meta(
                    path, use_ocr=read_image_ocr, use_vision=use_vision)
            elif read_content and ext_l in _MEDIA_EXTS:
                snippet = _extract_media_meta(path)
                if snippet:
                    source = "media"

    mtime_date = _fmt_mtime(mtime)
    return {
        "path": path,
        "old": name,
        "stem": stem,
        "ext": "" if is_dir else ext,
        "is_dir": is_dir,
        "parent": parent,
        "size": size,
        "date": taken_date or mtime_date,
        "mtime_date": mtime_date,
        "snippet": snippet,
        "source": source,
        "vision_url": vision_url,
    }


def _gather_contexts_parallel(paths: list[str], read_content: bool,
                              read_image_ocr: bool, use_vision: bool = False,
                              on_progress=None,
                              cancel_event: threading.Event | None = None) -> list[dict] | None:
    """有界并发采集文件上下文，严格保持原顺序并及时响应取消信号。"""
    total = len(paths)
    if total == 0:
        return []
    if total == 1:
        if cancel_event and cancel_event.is_set():
            return None
        ctx = _gather_context(
            paths[0], read_content=read_content,
            read_image_ocr=read_image_ocr, use_vision=use_vision,
        )
        if on_progress:
            on_progress(25, "正在分析文件上下文 1/1", 0, 1, None)
        return [ctx]

    contexts: list[dict | None] = [None] * total
    workers = min(4, total)

    def _job(idx: int, p: str):
        if cancel_event and cancel_event.is_set():
            return idx, None
        return idx, _gather_context(
            p, read_content=read_content,
            read_image_ocr=read_image_ocr, use_vision=use_vision,
        )

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = [pool.submit(_job, i, p) for i, p in enumerate(paths)]
        for fut in as_completed(futs):
            if cancel_event and cancel_event.is_set():
                return None
            idx, ctx = fut.result()
            if ctx is None:
                return None
            contexts[idx] = ctx
            done += 1
            if on_progress and (done == 1 or done % 5 == 0 or done == total):
                pct = int(round(done / total * 25))
                on_progress(pct, f"正在分析文件上下文 {done}/{total}", 0, total, None)
    return contexts  # type: ignore[return-value]


def _make_chunks(contexts: list[dict], chunk_size: int = CHUNK_SIZE,
                 max_vision: int = MAX_VISION_PER_BATCH) -> list[tuple[int, list[dict]]]:
    """动态分批：单批不超过 chunk_size，且带视觉缩略图的图片不超过 max_vision 张。"""
    chunks: list[tuple[int, list[dict]]] = []
    cur: list[dict] = []
    cur_start = 0
    cur_vision = 0
    for i, ctx in enumerate(contexts):
        has_v = bool(ctx.get("vision_url"))
        if cur and (len(cur) >= chunk_size or (has_v and cur_vision >= max_vision)):
            chunks.append((cur_start, cur))
            cur = []
            cur_start = i
            cur_vision = 0
        cur.append(ctx)
        if has_v:
            cur_vision += 1
    if cur:
        chunks.append((cur_start, cur))
    return chunks


def _apply_template_slot(template: str, ai_value: str, ctx: dict, seq: int) -> str:
    """混合模式：将 AI 生成的语义值填入模板 {ai}，确定性字段由程序锁定。"""
    tpl = str(template or "").strip()
    if not tpl or "{ai}" not in tpl:
        return ai_value

    def _repl_seq(m):
        pad = int(m.group(1) or 0)
        return str(seq).zfill(pad) if pad > 0 else str(seq)

    out = _TPL_SEQ_RE.sub(_repl_seq, tpl)
    out = out.replace("{date}", ctx.get("date") or "")
    out = out.replace("{parent}", ctx.get("parent") or "")
    out = out.replace("{name}", ctx.get("stem") or "")
    out = out.replace("{ai}", ai_value)
    # 清理空占位产生的多余连续分隔符
    out = re.sub(r"([_\-\s])\1+", r"\1", out).strip(" _-.")
    return out


def _build_messages(chunk: list[dict], instruction: str, options: dict,
                    system_extra: str = "",
                    style_examples: list[tuple[str, str]] | None = None,
                    current_names: dict[str, str] | None = None,
                    refine_note: str = "") -> list[dict]:
    lang = str(options.get("lang") or "auto").lower()
    case = str(options.get("case") or "keep").lower()
    include_date = bool(options.get("include_date", False))
    template = str(options.get("template") or "").strip()
    hybrid = bool(template and "{ai}" in template)
    max_len = max(12, min(120, int(options.get("max_len") or 60)))

    lang_hint = {
        "zh": "新名称优先使用简洁自然的简体中文。",
        "en": "新名称统一使用简洁自然的英文。",
        "auto": "新名称语言跟随原文件或正文主要语言。",
    }.get(lang, "")
    case_hint = {
        "lower": "英文字母全部小写。",
        "kebab": "英文单词之间使用短横线 - 连接，并全部小写。",
        "snake": "单词或语义片段之间使用下划线 _ 连接。",
        "keep": "保持自然可读的大小写与分隔方式。",
    }.get(case, "")

    sys_parts = [
        "你是专业的文件批量重命名助手。请严格根据用户的命名规则与每个文件提供的上下文信息，",
        "为每个文件生成清晰、准确、简洁、易于检索的命名文本（不要包含扩展名和路径分隔符）。",
        "规则要求：",
        "1. 必须输出合法 JSON 对象，格式为：{\"items\": [{\"id\": 0, \"name\": \"新文本\", \"reason\": \"简短理由\"}]}。",
        "2. 每个输入 id 必须原样返回一条记录，不要遗漏或新增。",
        "3. 新文本禁止包含 \\ / : * ? \" < > | 等 Windows 非法字符，不要加引号，不要带扩展名。",
        f"4. 新文本长度尽量不超过 {max_len} 个字符。",
    ]
    if hybrid:
        sys_parts.append(
            f"5. 当前处于「模板填槽」模式，最终文件名将按 `{template}` 拼接，"
            "你只需输出 `{ai}` 槽位对应的核心主题短语（不要重复包含日期/序号/父目录）。"
        )
    else:
        if lang_hint:
            sys_parts.append("5. " + lang_hint)
        if case_hint:
            sys_parts.append("6. " + case_hint)
        if include_date:
            sys_parts.append("7. 若上下文有日期（拍摄/文档/修改日期），请在名称开头或合适位置体现 YYYY-MM-DD。")
    if hybrid and lang_hint:
        sys_parts.append("6. " + lang_hint)
    if system_extra:
        sys_parts.append("用户附加偏好：\n" + system_extra.strip())

    payload_items = []
    vision_parts = []
    for idx, item in enumerate(chunk):
        rec = {
            "id": idx,
            "old_name": item["old"],
            "is_dir": item["is_dir"],
            "parent_dir": item["parent"],
            "date": item["date"],
        }
        if item["ext"]:
            rec["ext"] = item["ext"]
        if item["snippet"]:
            rec["content_preview"] = item["snippet"]
        if current_names and item["path"] in current_names:
            rec["current_draft"] = current_names[item["path"]]
        if item.get("vision_url") and len(vision_parts) < MAX_VISION_PER_BATCH:
            rec["has_image"] = True
            vision_parts.append((idx, item["old"], item["vision_url"]))
        payload_items.append(rec)

    user_lines = [
        f"用户命名要求：{instruction.strip() or '清理无意义的编号、乱码与多余后缀，提炼清晰易读的主题名'}"
    ]
    if refine_note and refine_note.strip():
        user_lines.append(f"多轮调整要求（请基于各条 current_draft 进一步优化）：{refine_note.strip()}")
    if style_examples:
        ex_text = "\n".join(f"- {o} → {n}" for o, n in style_examples[:3])
        user_lines.append(f"请严格保持与以下已生成示例一致的命名结构、粒度与风格：\n{ex_text}")
    user_lines.append(f"待重命名文件清单（JSON）：\n{json.dumps(payload_items, ensure_ascii=False)}")
    user_text = "\n\n".join(user_lines)

    if vision_parts:
        content: list | str = [{"type": "text", "text": user_text}]
        for idx, old_name, url in vision_parts:
            content.append({"type": "text", "text": f"[图片 id={idx} 文件={old_name}]"})
            content.append({"type": "image_url", "image_url": {"url": url, "detail": "low"}})
    else:
        content = user_text

    return [
        {"role": "system", "content": "\n".join(sys_parts)},
        {"role": "user", "content": content},
    ]


def _parse_ai_json(raw: str) -> dict[int, tuple[str, str]]:
    """解析模型返回的 JSON 对象，容错 Markdown 代码围栏。返回 {id: (name, reason)}。"""
    text = _FENCE_RE.sub("", str(raw or "").strip()).strip()
    if not text:
        return {}
    if not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            text = text[start:end + 1]
    data = json.loads(text)
    items = data.get("items") if isinstance(data, dict) else (data if isinstance(data, list) else [])
    out: dict[int, tuple[str, str]] = {}
    for entry in items or []:
        if not isinstance(entry, dict):
            continue
        try:
            idx = int(entry.get("id"))
        except (TypeError, ValueError):
            continue
        name = str(entry.get("name") or "").strip()
        reason = str(entry.get("reason") or "").strip()[:120]
        if name:
            out[idx] = (name, reason)
    return out


def _sanitize_stem(raw_stem: str, orig_ext: str, case: str, max_len: int) -> str:
    """安全清洗模型输出的主干名：去非法字符、去误带的重复扩展名、应用大小写风格、截断长度。"""
    s = _INVALID_RE.sub("_", str(raw_stem or "")).strip(" .")
    if orig_ext and s.lower().endswith(orig_ext.lower()):
        s = s[: -len(orig_ext)].strip(" .")
    s = _MULTI_SPACE_RE.sub(" ", s).strip(" .")
    if case == "lower":
        s = s.lower()
    elif case == "kebab":
        s = re.sub(r"[\s_]+", "-", s).lower().strip("-")
    elif case == "snake":
        s = re.sub(r"[\s-]+", "_", s).strip("_")
    if len(s) > max_len:
        s = s[:max_len].rstrip(" .-_")
    return s


def _dedup_name(parent: str, candidate: str, src_path: str, reserved: set[str],
                vacated_sources: set[str] | None = None) -> tuple[str, bool]:
    """批内 + 磁盘双重去重（与两阶段 rename_batch 对齐：同批将移走的源路径不视作冲突）。"""
    stem, ext = os.path.splitext(candidate)
    src_norm = os.path.normcase(os.path.abspath(src_path))
    vacated = vacated_sources or set()

    def _taken(name: str) -> bool:
        target = os.path.normcase(os.path.abspath(os.path.join(parent, name)))
        if target in reserved:
            return True
        if target != src_norm and target not in vacated and os.path.lexists(os.path.join(parent, name)):
            return True
        return False

    if not _taken(candidate):
        reserved.add(os.path.normcase(os.path.abspath(os.path.join(parent, candidate))))
        return candidate, False
    n = 2
    while _taken(f"{stem} ({n}){ext}"):
        n += 1
    final = f"{stem} ({n}){ext}"
    reserved.add(os.path.normcase(os.path.abspath(os.path.join(parent, final))))
    return final, True


def _build_rows(contexts: list[dict], suggested: dict[int, tuple[str, str]],
                options: dict) -> list[dict]:
    case = str(options.get("case") or "keep").lower()
    if case not in CASE_STYLES:
        case = "keep"
    max_len = max(12, min(120, int(options.get("max_len") or 60)))
    template = str(options.get("template") or "").strip()
    start_n = int(options.get("start") if options.get("start") is not None else 1)
    step_n = max(1, int(options.get("step") if options.get("step") is not None else 1))
    seq_map = options.get("seq_map") if isinstance(options.get("seq_map"), dict) else {}

    reserved: set[str] = set()
    # 局部重生成 / 局部微调时把未改动的同批目标名预占，避免与兄弟行重名
    existing_names = options.get("existing_names")
    if isinstance(existing_names, list):
        for ex in existing_names:
            if isinstance(ex, dict) and ex.get("path") and ex.get("name"):
                ex_parent = os.path.dirname(str(ex["path"]))
                reserved.add(os.path.normcase(os.path.abspath(os.path.join(ex_parent, str(ex["name"])))))

    # Pass 1：清洗与校验候选名，区分「原位不动」与「将移走（vacated）」项
    prelim: list[dict] = []
    vacated_sources: set[str] = set()
    for idx, ctx in enumerate(contexts):
        src_norm = os.path.normcase(os.path.abspath(ctx["path"]))
        pair = suggested.get(idx)
        if not pair:
            reserved.add(src_norm)
            prelim.append({"kind": "pending", "ctx": ctx})
            continue
        raw_stem, reason = pair
        clean_ai = _sanitize_stem(raw_stem, ctx["ext"], case=case, max_len=max_len)
        if template and "{ai}" in template:
            seq_val = int(seq_map[ctx["path"]]) if ctx["path"] in seq_map else (start_n + idx * step_n)
            clean_stem = _sanitize_stem(
                _apply_template_slot(template, clean_ai, ctx, seq_val),
                ctx["ext"], case="keep", max_len=max_len,
            )
        else:
            clean_stem = clean_ai
        if not clean_stem:
            reserved.add(src_norm)
            prelim.append({"kind": "error", "ctx": ctx, "reason": reason, "error": "建议名称清洗后为空"})
            continue
        candidate = clean_stem + ctx["ext"]
        try:
            fm.validate_name(candidate)
        except fm.FileManagerError as e:
            reserved.add(src_norm)
            prelim.append({"kind": "error", "ctx": ctx, "reason": reason, "error": e.message})
            continue
        parent = os.path.dirname(ctx["path"])
        tgt_norm = os.path.normcase(os.path.abspath(os.path.join(parent, candidate)))
        if tgt_norm == src_norm:
            reserved.add(src_norm)
            prelim.append({
                "kind": "same_slot", "ctx": ctx, "reason": reason,
                "candidate": candidate, "parent": parent,
            })
        else:
            vacated_sources.add(src_norm)
            prelim.append({
                "kind": "move", "ctx": ctx, "reason": reason,
                "candidate": candidate, "parent": parent,
            })

    # Pass 2：按 vacated_sources + reserved 去重，链式 A→B, B→C 与互换 A↔B 不再误加 (2)
    rows = []
    for item in prelim:
        ctx = item["ctx"]
        kind = item["kind"]
        if kind == "pending":
            rows.append({
                "path": ctx["path"], "old": ctx["old"], "new": ctx["old"],
                "new_stem": ctx["stem"], "ext": ctx["ext"],
                "unchanged": True, "adjusted": False, "source": ctx["source"],
                "reason": "", "error": "",
                "pending": True,
            })
            continue
        if kind == "error":
            rows.append({
                "path": ctx["path"], "old": ctx["old"], "new": ctx["old"],
                "new_stem": ctx["stem"], "ext": ctx["ext"],
                "unchanged": True, "adjusted": False, "source": ctx["source"],
                "reason": item["reason"], "error": item["error"],
            })
            continue
        if kind == "same_slot":
            final_name = item["candidate"]
            adjusted = False
        else:
            final_name, adjusted = _dedup_name(
                item["parent"], item["candidate"], ctx["path"], reserved,
                vacated_sources=vacated_sources,
            )
        final_stem = final_name[:-len(ctx["ext"])] if ctx["ext"] and final_name.endswith(ctx["ext"]) else final_name
        rows.append({
            "path": ctx["path"],
            "old": ctx["old"],
            "new": final_name,
            "new_stem": final_stem,
            "ext": ctx["ext"],
            "unchanged": (final_name == ctx["old"]),
            "adjusted": adjusted,
            "source": ctx["source"],
            "reason": item["reason"],
            "error": "",
        })
    return rows


def preview_contexts(paths: list[str], options: dict | None = None) -> dict:
    """只采集并预览将要发送给 AI 的安全上下文与估算 Token（零模型调用）。"""
    if not paths:
        raise fm.FileManagerError(400, "请先选择文件")
    if len(paths) > MAX_FILES:
        raise fm.FileManagerError(400, f"单次最多预览 {MAX_FILES} 项")
    options = options or {}
    read_content = options.get("read_content", True) is not False
    read_image_ocr = bool(options.get("read_image_ocr", False))
    use_vision = bool(options.get("use_vision", False))
    contexts = _gather_contexts_parallel(
        paths, read_content=read_content,
        read_image_ocr=read_image_ocr, use_vision=False,
    ) or []
    items = []
    total_tokens = 260  # system prompt 固定底数
    for ctx in contexts:
        p = ctx["path"]
        if use_vision and ctx["source"] != "sensitive" and os.path.splitext(p)[1].lower() in _IMG_EXTS:
            # 仅预览阶段不真的转码 base64，只标注将附加缩略图并按低分辨率图估算 token
            ctx["source"] = "vision"
            tok = _estimate_tokens(ctx["old"] + ctx["snippet"]) + 120
        else:
            tok = _estimate_tokens(ctx["old"] + ctx["parent"] + ctx["snippet"]) + 24
        total_tokens += tok
        items.append({
            "path": ctx["path"],
            "old": ctx["old"],
            "source": ctx["source"],
            "date": ctx["date"],
            "preview": ctx["snippet"][:260] if ctx["snippet"] else "",
            "tokens_est": tok,
        })
    return {"ok": True, "items": items, "tokens_est": total_tokens}


def plan_ai_renames(paths: list[str], instruction: str, options: dict,
                    llm_cfg: dict, system_extra: str = "",
                    llm_fn=None, on_progress=None,
                    cancel_event: threading.Event | None = None) -> dict:
    """入口：并发采集上下文 → 动态分批（视觉≤8/批）→ 首批定风格 → 剩余批次有界并发 → 安全清洗 & 去重模拟。"""
    if not paths:
        raise fm.FileManagerError(400, "请先选择要重命名的文件")
    if len(paths) > MAX_FILES:
        raise fm.FileManagerError(400, f"AI 批量重命名单次最多 {MAX_FILES} 项")
    if llm_fn is None and not (llm_cfg and llm_cfg.get("api_key")):
        raise fm.FileManagerError(400, "未配置 AI 模型或 API Key，请先在右上角「AI 设置」中配置")

    options = options or {}
    read_content = options.get("read_content", True) is not False
    read_image_ocr = bool(options.get("read_image_ocr", False))
    use_vision = bool(options.get("use_vision", False))
    refine_note = str(options.get("refine_note") or "")
    current_names = options.get("current_names") if isinstance(options.get("current_names"), dict) else {}
    raw_examples = options.get("style_examples")
    initial_examples: list[tuple[str, str]] = []
    if isinstance(raw_examples, list):
        for pair in raw_examples[:4]:
            if isinstance(pair, (list, tuple)) and len(pair) == 2 and pair[0] and pair[1]:
                initial_examples.append((str(pair[0]), str(pair[1])))
            elif isinstance(pair, dict) and pair.get("old") and pair.get("new"):
                initial_examples.append((str(pair["old"]), str(pair["new"])))

    if llm_fn is None:
        from ..reports import llm_call
        llm_fn = llm_call

    total = len(paths)
    contexts = _gather_contexts_parallel(
        paths, read_content=read_content,
        read_image_ocr=read_image_ocr, use_vision=use_vision,
        on_progress=on_progress, cancel_event=cancel_event,
    )
    if contexts is None:
        return {"ok": True, "cancelled": True, "rows": [], "warnings": [], "model": ""}

    chunks = _make_chunks(contexts, chunk_size=CHUNK_SIZE, max_vision=MAX_VISION_PER_BATCH)
    suggested: dict[int, tuple[str, str]] = {}
    errors: list[str] = []
    completed_items = 0
    style_examples = list(initial_examples)

    def _run_chunk(start: int, chunk: list[dict], examples: list[tuple[str, str]]):
        if cancel_event and cancel_event.is_set():
            return start, chunk, {}, None
        msgs = _build_messages(
            chunk, instruction, options,
            system_extra=system_extra,
            style_examples=examples,
            current_names=current_names,
            refine_note=refine_note,
        )
        text, err = llm_fn(msgs, llm_cfg, temperature=0.2, json_mode=True)
        if err or not text:
            return start, chunk, {}, f"第 {start + 1}-{start + len(chunk)} 项调用失败：{err or '模型未返回内容'}"
        parse_err: Exception | None = None
        try:
            parsed = _parse_ai_json(text)
            if parsed or not chunk:
                return start, chunk, parsed, None
        except Exception as e:
            parse_err = e

        # JSON 解析失败或返回空 items 时自动纠错重试一次
        if cancel_event and cancel_event.is_set():
            return start, chunk, {}, None
        log.warning("AI 重命名第 %d-%d 项 JSON 解析异常（%s），自动重试一次",
                    start + 1, start + len(chunk), parse_err or "items 为空")
        retry_msgs = list(msgs) + [
            {"role": "assistant", "content": str(text)[:800]},
            {
                "role": "user",
                "content": (
                    '上一次输出无法解析为有效 JSON 或缺少 items。请严格仅返回一个合法 JSON 对象，'
                    '不要附带任何解释或 Markdown 代码块，格式如下：'
                    '{"items": [{"id": 0, "name": "新文本", "reason": "简短理由"}]}'
                ),
            },
        ]
        text2, err2 = llm_fn(retry_msgs, llm_cfg, temperature=0.1, json_mode=True)
        if err2 or not text2:
            return start, chunk, {}, f"第 {start + 1}-{start + len(chunk)} 项解析失败（重试未果）：{err2 or parse_err or '空返回'}"
        try:
            parsed2 = _parse_ai_json(text2)
            if parsed2 or not chunk:
                return start, chunk, parsed2, None
            return start, chunk, {}, f"第 {start + 1}-{start + len(chunk)} 项解析失败：模型未返回有效 items"
        except Exception as e2:
            return start, chunk, {}, f"第 {start + 1}-{start + len(chunk)} 项解析失败：{e2}"

    def _emit_batch(start: int, chunk: list[dict], parsed: dict, err: str | None):
        nonlocal completed_items
        completed_items += len(chunk)
        if err:
            errors.append(err)
        else:
            for local_i, pair in parsed.items():
                if 0 <= local_i < len(chunk):
                    suggested[start + local_i] = pair
        if on_progress:
            pct = 25 + int(round(completed_items / max(1, total) * 73))
            partial = _build_rows(contexts, suggested, options)
            on_progress(
                min(98, pct),
                f"已完成 {completed_items}/{total} 项",
                completed_items,
                total,
                partial,
            )

    # 第 1 批先跑：拿到 2~3 条样例喂给后续批次，保证跨批命名风格一致
    first_start, first_chunk = chunks[0]
    if on_progress:
        on_progress(28, f"正在生成第 1/{len(chunks)} 批…", 0, total, None)
    s0, c0, p0, e0 = _run_chunk(first_start, first_chunk, style_examples)
    _emit_batch(s0, c0, p0, e0)
    if not style_examples and p0:
        for local_i in sorted(p0.keys()):
            if 0 <= local_i < len(c0):
                style_examples.append((c0[local_i]["old"], p0[local_i][0]))
            if len(style_examples) >= 3:
                break

    # 剩余批次：有界并发（最多 2 路），显著缩短大批量等待时间
    rest = chunks[1:]
    if rest and not (cancel_event and cancel_event.is_set()):
        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(rest))) as pool:
            futs = [pool.submit(_run_chunk, st, ck, style_examples) for st, ck in rest]
            for fut in as_completed(futs):
                if cancel_event and cancel_event.is_set():
                    break
                st, ck, parsed, err = fut.result()
                _emit_batch(st, ck, parsed, err)

    cancelled = bool(cancel_event and cancel_event.is_set())
    if not suggested and errors and not cancelled:
        raise fm.FileManagerError(502, errors[0])

    rows = _build_rows(contexts, suggested, options)
    for row in rows:
        if row.pop("pending", False) and not row.get("error"):
            row["error"] = "已取消" if cancelled else "模型未返回建议名称"

    tokens_est = sum(_estimate_tokens(c["old"] + c["snippet"]) + 28 for c in contexts) + 260
    return {
        "ok": True,
        "cancelled": cancelled,
        "rows": rows,
        "warnings": errors,
        "model": str((llm_cfg or {}).get("model") or ""),
        "tokens_est": tokens_est,
    }


def _prune_jobs_locked():
    if len(_JOBS) <= _MAX_JOBS:
        return
    ordered = sorted(_JOBS.items(), key=lambda kv: kv[1].get("created_at", 0))
    for jid, job in ordered[:-_MAX_JOBS]:
        if job.get("status") != "running":
            _JOBS.pop(jid, None)


def start_ai_job(paths: list[str], instruction: str, options: dict,
                 llm_cfg: dict, system_extra: str = "", llm_fn=None) -> str:
    """启动后台 AI 批量重命名任务，返回 job_id 供前端轮询进度与局部结果。"""
    if not paths:
        raise fm.FileManagerError(400, "请先选择要重命名的文件")
    if len(paths) > MAX_FILES:
        raise fm.FileManagerError(400, f"AI 批量重命名单次最多 {MAX_FILES} 项")
    if llm_fn is None and not (llm_cfg and llm_cfg.get("api_key")):
        raise fm.FileManagerError(400, "未配置 AI 模型或 API Key，请先在右上角「AI 设置」中配置")

    job_id = uuid.uuid4().hex[:12]
    cancel_ev = threading.Event()
    job = {
        "id": job_id,
        "status": "running",
        "percent": 2,
        "stage": "正在准备分析…",
        "done": 0,
        "total": len(paths),
        "rows": [],
        "warnings": [],
        "error": "",
        "model": str((llm_cfg or {}).get("model") or ""),
        "tokens_est": 0,
        "cancel_event": cancel_ev,
        "created_at": time.time(),
    }
    with _JOBS_LOCK:
        _prune_jobs_locked()
        _JOBS[job_id] = job

    def _progress(pct: int, stage: str, done: int, total: int, partial_rows):
        with _JOBS_LOCK:
            j = _JOBS.get(job_id)
            if not j:
                return
            j["percent"] = max(j["percent"], int(pct))
            j["stage"] = stage
            j["done"] = int(done)
            j["total"] = int(total)
            if partial_rows is not None:
                j["rows"] = partial_rows

    def _worker():
        try:
            out = plan_ai_renames(
                paths, instruction, options, llm_cfg,
                system_extra=system_extra, llm_fn=llm_fn,
                on_progress=_progress, cancel_event=cancel_ev,
            )
            with _JOBS_LOCK:
                j = _JOBS.get(job_id)
                if not j:
                    return
                j["rows"] = out.get("rows") or []
                j["warnings"] = out.get("warnings") or []
                j["tokens_est"] = out.get("tokens_est") or 0
                j["model"] = out.get("model") or j["model"]
                j["percent"] = 100
                j["done"] = len(paths) if not out.get("cancelled") else j["done"]
                j["status"] = "cancelled" if out.get("cancelled") else "done"
                j["stage"] = "已取消" if out.get("cancelled") else "生成完成"
        except fm.FileManagerError as e:
            with _JOBS_LOCK:
                j = _JOBS.get(job_id)
                if j:
                    j["status"] = "error"
                    j["error"] = e.message
                    j["stage"] = e.message
        except Exception as e:
            log.exception("AI 重命名后台任务失败")
            with _JOBS_LOCK:
                j = _JOBS.get(job_id)
                if j:
                    j["status"] = "error"
                    j["error"] = str(e) or "AI 生成失败"
                    j["stage"] = j["error"]

    threading.Thread(target=_worker, name=f"vigil-ai-rename-{job_id}", daemon=True).start()
    return job_id


def get_ai_job(job_id: str) -> dict | None:
    with _JOBS_LOCK:
        j = _JOBS.get(str(job_id or ""))
        if not j:
            return None
        return {k: v for k, v in j.items() if k != "cancel_event"}


def cancel_ai_job(job_id: str) -> bool:
    with _JOBS_LOCK:
        j = _JOBS.get(str(job_id or ""))
        if not j:
            return False
        j["cancel_event"].set()
        if j["status"] == "running":
            j["stage"] = "正在取消…"
        return True
