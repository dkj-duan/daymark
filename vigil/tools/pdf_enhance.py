"""PDF 工具集扩展引擎：水印 / 页码页眉 / OCR（双层可搜索 PDF 与识字）/ 转 Excel / 转 Markdown。

全部基于项目已装依赖：PyMuPDF 1.28+（内置 find_tables / china-s 字体）、
rapidocr_onnxruntime（复用 ocr_tools._rapidocr_rows）、openpyxl。
独立拆分以保持 pdf_tools.py 清晰可读。
"""
from __future__ import annotations
import logging
_log = logging.getLogger("vigil.pdf_enhance")

import io
import os
import re


def ocr_available() -> bool:
    """RapidOCR 本地识字可用性。"""
    try:
        from . import ocr_tools
        return ocr_tools.rapid_ocr_available()
    except Exception:
        return False


def excel_available() -> bool:
    """openpyxl Excel 导出可用性。"""
    try:
        import openpyxl  # noqa: F401
        return True
    except ImportError:
        return False


def _hex_to_rgb(color: str | None, fallback=(0.55, 0.55, 0.55)) -> tuple[float, float, float]:
    s = str(color or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return fallback
    try:
        return (int(s[0:2], 16) / 255.0,
                int(s[2:4], 16) / 255.0,
                int(s[4:6], 16) / 255.0)
    except ValueError:
        return fallback


def _clamp_float(val, lo: float, hi: float, default: float) -> float:
    try:
        v = float(val if val not in (None, "") else default)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _clamp_int(val, lo: int, hi: int, default: int) -> int:
    try:
        v = int(float(val if val not in (None, "") else default))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _cjk_fontname(fitz) -> str:
    """优先使用内置 china-s（支持简体中文，无需额外字体文件）。"""
    try:
        fitz.Font("china-s")
        return "china-s"
    except Exception:
        return "helv"


def _measure_text_width(fitz, text: str, fontname: str, fontsize: float) -> float:
    try:
        font = fitz.Font(fontname)
        return float(font.text_length(text, fontsize=fontsize))
    except Exception:
        return sum(fontsize if ord(ch) > 127 else fontsize * 0.55 for ch in text)


def _image_watermark_bytes(path: str, opacity: float, angle: float) -> tuple[bytes, int, int]:
    """预处理图片水印：应用 EXIF 方向、透明通道、旋转。"""
    from PIL import Image, ImageOps
    if not path or not os.path.isfile(path):
        raise ValueError("水印图片不存在")
    img = Image.open(path)
    img = ImageOps.exif_transpose(img).convert("RGBA")
    if opacity < 0.999:
        alpha = img.getchannel("A").point(lambda a: int(a * opacity))
        img.putalpha(alpha)
    if abs(angle) > 0.01:
        img = img.rotate(angle, expand=True, resample=Image.BICUBIC)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue(), img.width, img.height


def do_watermark(fitz, doc, options: dict, out_path: str, parse_pages,
                 progress=None) -> int:
    """给指定页面添加文字或图片水印（平铺 / 居中 / 角标，支持置于文字下方）。"""
    kind = str(options.get("kind") or "text").lower()
    pages = parse_pages(options.get("ranges"), doc.page_count)
    opacity = _clamp_float(options.get("opacity"), 0.05, 1.0, 0.22)
    angle = _clamp_float(options.get("angle"), -90.0, 90.0, -30.0)
    overlay = options.get("overlay", True) is not False
    layout = str(options.get("layout") or "tile").lower()
    if layout not in ("tile", "center", "corner"):
        layout = "tile"

    fontname = _cjk_fontname(fitz)
    if kind == "image":
        wm_raw, wm_w, wm_h = _image_watermark_bytes(
            str(options.get("image_path") or "").strip().strip('"'), opacity, angle)
        scale = _clamp_float(options.get("scale"), 0.05, 1.0, 0.25)
    else:
        text = str(options.get("text") or "").strip()
        if not text:
            raise ValueError("请输入水印文字")
        font_size = _clamp_float(options.get("font_size"), 10.0, 140.0, 36.0)
        color = _hex_to_rgb(options.get("color"), (0.45, 0.45, 0.45))

    total = len(pages)
    for idx, pno in enumerate(pages):
        page = doc.load_page(pno)
        rect = page.rect
        if kind == "image":
            target_w = max(20.0, rect.width * scale)
            target_h = target_w * (wm_h / max(1.0, wm_w))
            if layout == "tile":
                step_x = target_w * 1.6
                step_y = target_h * 1.8
                y = target_h * 0.2
                while y < rect.height + target_h:
                    x = target_w * 0.1
                    while x < rect.width + target_w:
                        box = fitz.Rect(x, y, x + target_w, y + target_h)
                        page.insert_image(box, stream=wm_raw, keep_proportion=True, overlay=overlay)
                        x += step_x
                    y += step_y
            elif layout == "corner":
                margin = 24.0
                box = fitz.Rect(
                    rect.width - margin - target_w,
                    rect.height - margin - target_h,
                    rect.width - margin,
                    rect.height - margin,
                )
                page.insert_image(box, stream=wm_raw, keep_proportion=True, overlay=overlay)
            else:
                cx, cy = rect.width / 2, rect.height / 2
                box = fitz.Rect(cx - target_w / 2, cy - target_h / 2,
                                cx + target_w / 2, cy + target_h / 2)
                page.insert_image(box, stream=wm_raw, keep_proportion=True, overlay=overlay)
        else:
            tw = _measure_text_width(fitz, text, fontname, font_size)
            mat = fitz.Matrix(angle) if abs(angle) > 0.01 else None
            if layout == "tile":
                step_x = max(tw * 1.45, font_size * 4.5, 160.0)
                step_y = max(font_size * 3.8, 120.0)
                row = 0
                y = step_y * 0.45
                while y < rect.height + step_y * 0.5:
                    offset = (step_x * 0.5) if (row % 2 == 1) else 0.0
                    x = -step_x * 0.2 + offset
                    while x < rect.width + step_x * 0.5:
                        pt = fitz.Point(x, y)
                        morph = (pt, mat) if mat is not None else None
                        page.insert_text(
                            pt, text,
                            fontname=fontname, fontsize=font_size,
                            color=color, fill_opacity=opacity,
                            morph=morph, overlay=overlay,
                        )
                        x += step_x
                    row += 1
                    y += step_y
            elif layout == "corner":
                margin = 32.0
                pt = fitz.Point(max(margin, rect.width - margin - tw),
                                rect.height - margin)
                page.insert_text(
                    pt, text,
                    fontname=fontname, fontsize=min(font_size, 28.0),
                    color=color, fill_opacity=opacity, overlay=overlay,
                )
            else:
                pt = fitz.Point((rect.width - tw) / 2, (rect.height + font_size * 0.35) / 2)
                center = fitz.Point(rect.width / 2, rect.height / 2)
                morph = (center, mat) if mat is not None else None
                page.insert_text(
                    pt, text,
                    fontname=fontname, fontsize=font_size,
                    color=color, fill_opacity=opacity,
                    morph=morph, overlay=overlay,
                )
        if progress:
            progress((idx + 1) / max(1, total))

    doc.save(out_path, garbage=4, deflate=True)
    return total


def do_pagenum(fitz, doc, options: dict, src_name: str, out_path: str,
               parse_pages, progress=None) -> int:
    """添加页码和可选页眉。支持模板变量：{page} {total} {name}。"""
    pages = parse_pages(options.get("ranges"), doc.page_count)
    template = str(options.get("template") if options.get("template") is not None
                   else "第 {page} / {total} 页")
    header_text = str(options.get("header_text") or "").strip()
    position = str(options.get("position") or "bottom-center").lower()
    font_size = _clamp_float(options.get("font_size"), 7.0, 28.0, 10.0)
    color = _hex_to_rgb(options.get("color"), (0.35, 0.35, 0.35))
    margin_mm = _clamp_float(options.get("margin_mm"), 4.0, 40.0, 12.0)
    margin = margin_mm * 72.0 / 25.4
    start_num = _clamp_int(options.get("start_page"), 1, 99999, 1)
    skip_first = bool(options.get("skip_first", False))

    fontname = _cjk_fontname(fitz)
    total_display = start_num + doc.page_count - 1
    stem = os.path.splitext(src_name)[0]

    def _draw_line(page, text: str, pos: str):
        if not text:
            return
        rect = page.rect
        tw = _measure_text_width(fitz, text, fontname, font_size)
        if pos.endswith("left"):
            x = margin
        elif pos.endswith("right"):
            x = max(margin, rect.width - margin - tw)
        else:
            x = max(margin, (rect.width - tw) / 2)
        if pos.startswith("top"):
            y = margin + font_size
        else:
            y = rect.height - margin
        page.insert_text(fitz.Point(x, y), text, fontname=fontname,
                         fontsize=font_size, color=color, overlay=True)

    applied = 0
    for idx, pno in enumerate(pages):
        if skip_first and pno == 0:
            if progress:
                progress((idx + 1) / max(1, len(pages)))
            continue
        page = doc.load_page(pno)
        ctx = {"page": start_num + pno, "total": total_display, "name": stem}
        if template.strip():
            try:
                line = template.format(**ctx)
            except Exception:
                line = template
            _draw_line(page, line, position)
        if header_text:
            try:
                hdr = header_text.format(**ctx)
            except Exception:
                hdr = header_text
            hdr_pos = "top-center" if not position.startswith("top") else "bottom-center"
            _draw_line(page, hdr, hdr_pos)
        applied += 1
        if progress:
            progress((idx + 1) / max(1, len(pages)))

    doc.save(out_path, garbage=4, deflate=True)
    return applied


def ocr_page_rows(fitz, page, dpi: int = 180) -> tuple[list, int, int]:
    """把单页渲染为 PNG 并用 RapidOCR 识别，返回 (rows, img_w, img_h)。"""
    from . import ocr_tools
    zoom = dpi / 72.0
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    png = pix.tobytes("png")
    rows = ocr_tools._rapidocr_rows(png)
    return rows, pix.width, pix.height


def ocr_page_text(fitz, page, dpi: int = 180) -> str:
    rows, _w, _h = ocr_page_rows(fitz, page, dpi=dpi)
    lines = [str(r[1]).strip() for r in rows if len(r) > 1 and str(r[1]).strip()]
    return "\n".join(lines).strip()


def do_ocr(fitz, doc, options: dict, out_dir: str, stem: str,
           parse_pages, progress=None) -> dict:
    """OCR 工具：mode=searchable 生成可搜索双层 PDF；mode=text 提取文字并可导出 txt/md。"""
    if not ocr_available():
        raise RuntimeError(
            "OCR 功能需要 rapidocr-onnxruntime 组件：请先安装 pip install rapidocr-onnxruntime")
    mode = str(options.get("mode") or "searchable").lower()
    dpi = _clamp_int(options.get("dpi"), 100, 260, 180)
    pages = parse_pages(options.get("ranges"), doc.page_count)
    export_format = str(options.get("export_format") or "txt").lower()
    if export_format not in ("none", "txt", "md"):
        export_format = "txt"

    if mode == "text":
        out_pages = []
        total_chars = 0
        for idx, pno in enumerate(pages):
            txt = ocr_page_text(fitz, doc.load_page(pno), dpi=dpi)
            total_chars += len(txt)
            out_pages.append({"page": pno + 1, "text": txt})
            if progress:
                progress((idx + 1) / max(1, len(pages)))
        files = []
        if export_format in ("txt", "md"):
            ext = export_format
            out_path = os.path.join(out_dir, f"{stem}-OCR.{ext}")
            if ext == "md":
                content = "\n\n".join(
                    f"## 第 {p['page']} 页\n\n{p['text'] or '（本页未识别到文字）'}"
                    for p in out_pages
                )
            else:
                content = "\n\n".join(
                    f"===== 第 {p['page']} 页 =====\n{p['text'] or '（本页未识别到文字）'}"
                    for p in out_pages
                )
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(content)
            files.append((os.path.basename(out_path), out_path))
        return {
            "mode": "text",
            "pages": out_pages,
            "count": len(out_pages),
            "chars": total_chars,
            "produced": files,
        }

    # mode == "searchable"：保留原始页面视觉效果 + 叠加透明可搜索文字层
    fontname = _cjk_fontname(fitz)
    out = fitz.open()
    try:
        for idx, pno in enumerate(pages):
            out.insert_pdf(doc, from_page=pno, to_page=pno)
            src_page = doc.load_page(pno)
            dst_page = out[-1]
            rows, img_w, img_h = ocr_page_rows(fitz, src_page, dpi=dpi)
            sx = dst_page.rect.width / max(1.0, img_w)
            sy = dst_page.rect.height / max(1.0, img_h)
            for row in rows:
                if len(row) < 2:
                    continue
                box, text = row[0], str(row[1] or "").strip()
                if not text or not box or len(box) < 4:
                    continue
                xs = [pt[0] for pt in box]
                ys = [pt[1] for pt in box]
                x0, y0 = min(xs) * sx, min(ys) * sy
                y1 = max(ys) * sy
                box_h = max(6.0, y1 - y0)
                fontsize = max(5.0, min(72.0, box_h * 0.85))
                try:
                    dst_page.insert_text(
                        fitz.Point(x0, y1 - box_h * 0.12),
                        text,
                        fontname=fontname,
                        fontsize=fontsize,
                        render_mode=3,   # 3 = 不可见，仅可搜索/复制
                        overlay=True,
                    )
                except Exception as exc:
                    _log.debug("PDF 第 %d 页跳过无法叠加的 OCR 文本行（%s）", pno + 1, type(exc).__name__)
                    continue
            if progress:
                progress((idx + 1) / max(1, len(pages)))
        out_path = os.path.join(out_dir, f"{stem}-可搜索.pdf")
        out.save(out_path, garbage=4, deflate=True)
    finally:
        out.close()
    return {
        "mode": "searchable",
        "pages": len(pages),
        "produced": [(os.path.basename(out_path), out_path)],
    }


def _clean_cell(val) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def _safe_sheet_title(name: str, used: set[str]) -> str:
    clean = re.sub(r'[\\/*?:\[\]]', "_", name).strip() or "Sheet"
    base = clean[:28]
    title = base
    n = 2
    while title in used:
        title = f"{base[:24]}_{n}"
        n += 1
    used.add(title)
    return title


def do_to_excel(fitz, doc, options: dict, out_path: str, parse_pages,
                progress=None) -> dict:
    """使用 PyMuPDF 1.28+ find_tables() 提取表格并导出为 .xlsx。"""
    if not excel_available():
        raise RuntimeError("转 Excel 需要 openpyxl 组件：pip install openpyxl")
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    pages = parse_pages(options.get("ranges"), doc.page_count)
    sheet_mode = str(options.get("sheet_mode") or "per-table").lower()
    if sheet_mode not in ("per-table", "per-page", "single"):
        sheet_mode = "per-table"
    strategy = str(options.get("strategy") or "lines").lower()
    if strategy not in ("lines", "lines_strict", "text"):
        strategy = "lines"

    extracted: list[tuple[int, int, list[list[str]]]] = []
    for idx, pno in enumerate(pages):
        page = doc.load_page(pno)
        try:
            finder = page.find_tables(strategy=strategy)
        except TypeError:
            finder = page.find_tables()
        tables = getattr(finder, "tables", None) or []
        for t_idx, tb in enumerate(tables, start=1):
            rows = tb.extract() or []
            cleaned = [[_clean_cell(c) for c in row] for row in rows
                       if any(_clean_cell(c) for c in row)]
            if cleaned:
                extracted.append((pno + 1, t_idx, cleaned))
        if progress:
            progress((idx + 1) / max(1, len(pages)))

    if not extracted:
        raise ValueError("未在选中页面检测到表格（扫描件或纯文本无框线页可能无法自动识别）")

    wb = Workbook()
    default_ws = wb.active
    wb.remove(default_ws)
    used_titles: set[str] = set()
    header_fill = PatternFill(start_color="EEF4FF", end_color="EEF4FF", fill_type="solid")
    header_font = Font(bold=True)
    wrap_align = Alignment(vertical="center", wrap_text=True)

    def _write_table(ws, start_row: int, rows: list[list[str]]) -> int:
        max_cols = max((len(r) for r in rows), default=0)
        for r_i, row in enumerate(rows):
            excel_row = start_row + r_i
            for c_i in range(max_cols):
                val = row[c_i] if c_i < len(row) else ""
                cell = ws.cell(row=excel_row, column=c_i + 1, value=val)
                cell.alignment = wrap_align
                if r_i == 0:
                    cell.fill = header_fill
                    cell.font = header_font
        return start_row + len(rows)

    def _auto_width(ws):
        for col in ws.columns:
            max_len = 0
            col_idx = col[0].column
            for cell in col:
                text = str(cell.value or "")
                # 中文字符按 2 宽估算
                w = sum(2 if ord(ch) > 127 else 1 for ch in text)
                if w > max_len:
                    max_len = w
            ws.column_dimensions[get_column_letter(col_idx)].width = min(max(10, max_len + 3), 48)

    if sheet_mode == "single":
        ws = wb.create_sheet(title=_safe_sheet_title("全部表格", used_titles))
        cursor = 1
        for pno, t_idx, rows in extracted:
            ws.cell(row=cursor, column=1, value=f"第 {pno} 页 · 表 {t_idx}").font = Font(bold=True, color="2563EB")
            cursor = _write_table(ws, cursor + 1, rows) + 1
        _auto_width(ws)
    elif sheet_mode == "per-page":
        by_page: dict[int, list[tuple[int, list[list[str]]]]] = {}
        for pno, t_idx, rows in extracted:
            by_page.setdefault(pno, []).append((t_idx, rows))
        for pno, items in by_page.items():
            ws = wb.create_sheet(title=_safe_sheet_title(f"第{pno}页", used_titles))
            cursor = 1
            for t_idx, rows in items:
                if len(items) > 1:
                    ws.cell(row=cursor, column=1, value=f"表 {t_idx}").font = Font(bold=True, color="2563EB")
                    cursor += 1
                cursor = _write_table(ws, cursor, rows) + 1
            _auto_width(ws)
    else:
        for pno, t_idx, rows in extracted:
            ws = wb.create_sheet(title=_safe_sheet_title(f"P{pno}-表{t_idx}", used_titles))
            _write_table(ws, 1, rows)
            _auto_width(ws)

    wb.save(out_path)
    return {"tables": len(extracted), "sheets": len(wb.sheetnames), "pages": len(pages)}


def _md_escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _rows_to_md(rows: list[list[str]]) -> str:
    if not rows:
        return ""
    cols = max(len(r) for r in rows)
    norm = [([_md_escape(_clean_cell(r[i] if i < len(r) else "")) for i in range(cols)]) for r in rows]
    lines = [
        "| " + " | ".join(norm[0]) + " |",
        "| " + " | ".join(["---"] * cols) + " |",
    ]
    for r in norm[1:]:
        lines.append("| " + " | ".join(r) + " |")
    return "\n".join(lines)


def do_to_markdown(fitz, doc, options: dict, out_path: str, parse_pages,
                   progress=None) -> dict:
    """将 PDF 转为结构化 Markdown（段落 + 自动识别表格 + 可选 OCR 兜底）。"""
    pages = parse_pages(options.get("ranges"), doc.page_count)
    ocr_fallback = bool(options.get("ocr_fallback", False)) and ocr_available()
    md_sections: list[str] = []
    table_count = 0
    ocr_pages = 0

    for idx, pno in enumerate(pages):
        page = doc.load_page(pno)
        # 先检测表格区域，避免表格文字重复出现在正文块里
        table_bboxes = []
        table_blocks: list[tuple[float, str]] = []
        try:
            finder = page.find_tables()
            for tb in getattr(finder, "tables", None) or []:
                rows = tb.extract() or []
                cleaned = [[_clean_cell(c) for c in row] for row in rows
                           if any(_clean_cell(c) for c in row)]
                if cleaned:
                    bbox = fitz.Rect(tb.bbox)
                    table_bboxes.append(bbox)
                    table_blocks.append((bbox.y0, _rows_to_md(cleaned)))
                    table_count += 1
        except Exception as _exc:
            _log.debug("忽略非致命异常（%s）", _exc)

        items: list[tuple[float, str]] = list(table_blocks)
        raw_text_len = 0
        for blk in page.get_text("blocks"):
            # blk = (x0, y0, x1, y1, text, block_no, block_type)
            if len(blk) < 7 or blk[6] != 0:
                continue
            rect = fitz.Rect(blk[:4])
            if any(rect.intersects(tb) and rect.get_area() > 0
                   and (rect & tb).get_area() / rect.get_area() > 0.55
                   for tb in table_bboxes):
                continue
            txt = str(blk[4] or "").strip()
            if not txt:
                continue
            raw_text_len += len(txt)
            # 单行短文本去掉内部换行
            norm = re.sub(r"\n{2,}", "\n\n", txt).strip()
            items.append((rect.y0, norm))

        if raw_text_len < 15 and not table_blocks and ocr_fallback and page.get_images():
            ocr_txt = ocr_page_text(fitz, page, dpi=180)
            if ocr_txt:
                ocr_pages += 1
                items = [(0.0, ocr_txt)]

        items.sort(key=lambda pair: pair[0])
        body = "\n\n".join(text for _y, text in items if text).strip()
        if len(pages) > 1:
            md_sections.append(f"## 第 {pno + 1} 页\n\n{body or '（本页无文字）'}")
        else:
            md_sections.append(body or "（本页无文字）")

        if progress:
            progress((idx + 1) / max(1, len(pages)))

    full_md = "\n\n---\n\n".join(md_sections).strip() + "\n"
    with open(out_path, "w", encoding="utf-8") as f:
        f.write(full_md)
    return {
        "markdown": full_md,
        "chars": len(full_md),
        "pages": len(pages),
        "tables": table_count,
        "ocr_pages": ocr_pages,
    }
