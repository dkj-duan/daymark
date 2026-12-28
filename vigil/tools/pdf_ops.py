"""PDF 原生高级操作：真脱敏（Redaction）/ 元数据编辑与清理 / 白边裁剪 / 电子签章盖章。

全部基于 PyMuPDF 原生能力 + Pillow，零额外依赖。
"""
from __future__ import annotations
import logging
_log = logging.getLogger("vigil.pdf_ops")

import io
import os
import re

from .pdf_enhance import _clamp_float, _hex_to_rgb

# 常用敏感信息正则预设
REDACT_PATTERNS = {
    "phone": re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    "idcard": re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
    "bankcard": re.compile(r"(?<!\d)(?:\d{4}[-\s]?){3,4}\d{1,4}(?!\d)"),
}


def do_redact(fitz, doc, options: dict, out_path: str, parse_pages,
              progress=None) -> dict:
    """不可逆真脱敏：匹配预设正则与关键词，应用 redaction 彻底删除底层文本。"""
    pages = parse_pages(options.get("ranges"), doc.page_count)
    patterns = options.get("patterns") or []
    if isinstance(patterns, str):
        patterns = [p.strip() for p in patterns.split(",") if p.strip()]
    active_res = [REDACT_PATTERNS[p] for p in patterns if p in REDACT_PATTERNS]

    raw_kw = str(options.get("keywords") or "")
    keywords = [k.strip() for k in re.split(r"[\r\n,;，；]+", raw_kw) if k.strip()]
    if not active_res and not keywords:
        raise ValueError("请选择至少一项脱敏规则或输入关键词")

    fill_rgb = _hex_to_rgb(options.get("fill_color"), (0.0, 0.0, 0.0))
    total_hits = 0
    for idx, pno in enumerate(pages):
        page = doc.load_page(pno)
        page_hits = 0
        # 关键词精确检索
        for kw in keywords:
            for rect in page.search_for(kw):
                page.add_redact_annot(rect, fill=fill_rgb)
                page_hits += 1
        # 正则匹配（在整页提取文本上找匹配字符串，再用 search_for 定位）
        if active_res:
            text = page.get_text("text") or ""
            matched: set[str] = set()
            for rx in active_res:
                for m in rx.finditer(text):
                    s = m.group(0).strip()
                    if len(s) >= 4:
                        matched.add(s)
            for s in matched:
                for rect in page.search_for(s):
                    page.add_redact_annot(rect, fill=fill_rgb)
                    page_hits += 1
        if page_hits > 0:
            page.apply_redactions()
            total_hits += page_hits
        if progress:
            progress((idx + 1) / max(1, len(pages)))

    doc.save(out_path, garbage=4, deflate=True, clean=True)
    return {"pages": len(pages), "redactions": total_hits}


def do_metadata(fitz, doc, options: dict, out_path: str, progress=None) -> dict:
    """编辑或清空 PDF 元数据，并可选移除全部批注。"""
    clear_all = bool(options.get("clear_all", False))
    scrub_annots = bool(options.get("scrub_annots", False))
    if progress:
        progress(0.25)

    if clear_all:
        new_meta = {
            "title": "", "author": "", "subject": "",
            "keywords": "", "creator": "", "producer": "",
        }
    else:
        cur = doc.metadata or {}
        new_meta = {
            "title": str(options.get("title") if "title" in options else cur.get("title") or ""),
            "author": str(options.get("author") if "author" in options else cur.get("author") or ""),
            "subject": str(options.get("subject") if "subject" in options else cur.get("subject") or ""),
            "keywords": str(options.get("keywords") if "keywords" in options else cur.get("keywords") or ""),
            "creator": str(options.get("creator") if "creator" in options else cur.get("creator") or ""),
            "producer": str(options.get("producer") if "producer" in options else cur.get("producer") or ""),
        }
    doc.set_metadata(new_meta)

    removed_annots = 0
    if scrub_annots:
        for page in doc:
            annot = page.first_annot
            while annot is not None:
                nxt = annot.next
                try:
                    page.delete_annot(annot)
                    removed_annots += 1
                except Exception as _exc:
                    _log.debug("忽略非致命异常（%s）", _exc)
                annot = nxt

    if progress:
        progress(0.8)
    doc.save(out_path, garbage=4, deflate=True, clean=True)
    if progress:
        progress(1.0)
    return {"pages": doc.page_count, "metadata": new_meta, "removed_annots": removed_annots}


def _auto_content_bbox(fitz, page) -> tuple[float, float, float, float] | None:
    """通过低分辨率渲染检测非白像素包围盒，兼顾文字、矢量与扫描图像。"""
    rect = page.rect
    scale = min(1.0, 220.0 / max(rect.width, rect.height, 1.0))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False)
    w, h = pix.width, pix.height
    if w < 4 or h < 4:
        return None
    samples = pix.samples
    threshold = 248
    min_x, min_y = w, h
    max_x, max_y = -1, -1
    for y in range(h):
        row_off = y * w
        row = samples[row_off:row_off + w]
        # 快速跳过全白行
        if min(row) >= threshold:
            continue
        if y < min_y:
            min_y = y
        if y > max_y:
            max_y = y
        for x in range(min_x):
            if row[x] < threshold:
                min_x = x
                break
        for x in range(w - 1, max_x, -1):
            if row[x] < threshold:
                max_x = x
                break
    if max_x < min_x or max_y < min_y:
        return None
    return (
        rect.x0 + min_x / scale,
        rect.y0 + min_y / scale,
        rect.x0 + (max_x + 1) / scale,
        rect.y0 + (max_y + 1) / scale,
    )


def do_crop(fitz, doc, options: dict, out_path: str, parse_pages,
            progress=None) -> dict:
    """裁剪页面白边（自动内容检测）或按四边 mm 手动裁剪。"""
    mode = str(options.get("mode") or "auto").lower()
    pages = parse_pages(options.get("ranges"), doc.page_count)
    mm2pt = 72.0 / 25.4
    margin_pt = _clamp_float(options.get("margin_mm"), 0.0, 40.0, 4.0) * mm2pt
    top_pt = _clamp_float(options.get("top_mm"), 0.0, 120.0, 0.0) * mm2pt
    right_pt = _clamp_float(options.get("right_mm"), 0.0, 120.0, 0.0) * mm2pt
    bottom_pt = _clamp_float(options.get("bottom_mm"), 0.0, 120.0, 0.0) * mm2pt
    left_pt = _clamp_float(options.get("left_mm"), 0.0, 120.0, 0.0) * mm2pt

    cropped = 0
    for idx, pno in enumerate(pages):
        page = doc.load_page(pno)
        rect = page.rect
        if mode == "manual":
            box = fitz.Rect(
                rect.x0 + left_pt,
                rect.y0 + top_pt,
                rect.x1 - right_pt,
                rect.y1 - bottom_pt,
            )
        else:
            bbox = _auto_content_bbox(fitz, page)
            if bbox is None:
                if progress:
                    progress((idx + 1) / max(1, len(pages)))
                continue
            box = fitz.Rect(
                bbox[0] - margin_pt,
                bbox[1] - margin_pt,
                bbox[2] + margin_pt,
                bbox[3] + margin_pt,
            )
        # 与页面原边界求交，防止越界或空矩形
        box = box & rect
        if box.width >= 36 and box.height >= 36:
            page.set_cropbox(box)
            cropped += 1
        if progress:
            progress((idx + 1) / max(1, len(pages)))

    doc.save(out_path, garbage=4, deflate=True)
    return {"pages": len(pages), "cropped": cropped}


def do_stamp(fitz, doc, options: dict, out_path: str, progress=None) -> dict:
    """在指定页面精准叠加电子签名 / 印章（支持透明 PNG 与归一化坐标）。"""
    from PIL import Image, ImageOps

    image_path = str(options.get("image_path") or "").strip().strip('"')
    if not image_path or not os.path.isfile(image_path):
        raise ValueError("请选择签名或印章图片")

    opacity = _clamp_float(options.get("opacity"), 0.1, 1.0, 0.92)
    width_pct = _clamp_float(options.get("width_pct"), 0.05, 0.7, 0.22)
    pos_x = _clamp_float(options.get("pos_x"), 0.0, 1.0, 0.78)
    pos_y = _clamp_float(options.get("pos_y"), 0.0, 1.0, 0.82)
    target = str(options.get("target") or "last").lower()

    img = Image.open(image_path)
    img = ImageOps.exif_transpose(img).convert("RGBA")
    if opacity < 0.999:
        alpha = img.getchannel("A").point(lambda a: int(a * opacity))
        img.putalpha(alpha)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    raw = buf.getvalue()
    iw, ih = img.width, img.height

    total = doc.page_count
    if total == 0:
        raise ValueError("PDF 无页面")
    if target == "all":
        page_indices = list(range(total))
    elif target == "first":
        page_indices = [0]
    elif target == "last":
        page_indices = [total - 1]
    else:
        try:
            pno = int(target) - 1
        except ValueError as e:
            raise ValueError("盖章页码无效") from e
        if not 0 <= pno < total:
            raise ValueError(f"页码超出范围（共 {total} 页）")
        page_indices = [pno]

    for idx, pno in enumerate(page_indices):
        page = doc.load_page(pno)
        rect = page.rect
        tw = max(24.0, rect.width * width_pct)
        th = tw * (ih / max(1.0, iw))
        cx = rect.x0 + rect.width * pos_x
        cy = rect.y0 + rect.height * pos_y
        # 夹紧在页面内，防止印章被裁半
        x0 = max(rect.x0, min(rect.x1 - tw, cx - tw / 2))
        y0 = max(rect.y0, min(rect.y1 - th, cy - th / 2))
        box = fitz.Rect(x0, y0, x0 + tw, y0 + th)
        page.insert_image(box, stream=raw, keep_proportion=True, overlay=True)
        if progress:
            progress((idx + 1) / max(1, len(page_indices)))

    doc.save(out_path, garbage=4, deflate=True)
    return {"pages": len(page_indices)}
