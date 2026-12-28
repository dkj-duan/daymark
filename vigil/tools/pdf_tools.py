"""PDF 工具集：合并 / 拆分 / 压缩 / 转图片 / 提取文字 / 加解密 / 页级编辑 /
图片转 PDF / 转 Word / 转 PPT / 水印 / 页码页眉 / OCR / 转 Excel / 转 Markdown。

PyMuPDF 是可选依赖（对比页 PDF 通道共用）：缺失时抛带安装提示的 4xx，
不影响主路径；装好后无需重启，下次调用按需 import 即可。

输入一律是本机路径（桌面端原生对话框 / 拖放上传换路径）。
处理与保存分离（对齐图片 AI / 音频工具）：本模块只负责把产物写进
调用方（API 层）指定的临时目录并返回文件清单；"保存"由 API 的
save 端点复制进数据目录。绝不把产物 base64 塞进 JSON——单文件上限
500MB，base64 会把内存打爆。

进度统一口径：progress(frac) frac ∈ 0..1。
"""
from __future__ import annotations
import logging
_log = logging.getLogger("vigil.pdf_tools")

import io
import os
import re
import shutil
import zipfile

from . import pdf_enhance, pdf_ops

MAX_FILES = 30                # 合并/转图片单次最多 30 个文件
MAX_SINGLE_MB = 500           # 单 PDF 体积上限
MAX_IMAGE_MB = 100            # 单图片体积上限
MAX_PAGES_OUT = 1000          # 转图片/页级编辑单次最多页数
MAX_TEXT_CHARS = 2_000_000    # 提取文字总量上限（超过提示分段提取）
ROTATIONS = (0, 90, 180, 270)

TOOLS = (
    "merge", "split", "compress", "to-images", "text", "protect", "unlock",
    "pages", "images", "to-word", "to-ppt",
    "watermark", "pagenum", "ocr", "to-excel", "to-md",
    "redact", "metadata", "crop", "stamp",
)
IMAGE_FORMATS = ("png", "jpg")
# 图片转 PDF 接受的输入（webp/bmp/gif/tif 经 Pillow 转 PNG 再嵌）
IMAGE_INPUT_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp")

# 标准纸张尺寸（pt，1 inch = 72pt = 25.4mm）
PAPER_SIZES_PT = {
    "a4": (595.28, 841.89),
    "a3": (841.89, 1190.55),
    "letter": (612.0, 792.0),
}


class PdfToolsError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _fitz():
    """优先新包名 pymupdf（1.24+），回退旧入口 fitz，缺失抛 4xx 安装提示。"""
    try:
        import pymupdf as fitz_mod
    except ImportError:
        try:
            import fitz as fitz_mod
        except ImportError as e:
            raise PdfToolsError(
                400,
                "PDF 工具需要安装 PyMuPDF：点「一键安装」或执行 pip install pymupdf"
                "（装好后无需重启即可重试）") from e
    return fitz_mod


def word_available() -> bool:
    """转 Word（pdf2docx）可用性：缺组件时给一键安装提示。"""
    try:
        import pdf2docx  # noqa: F401
        return True
    except ImportError:
        return False


def ppt_available() -> bool:
    """转 PPT（python-pptx）可用性。"""
    try:
        import pptx  # noqa: F401
        return True
    except ImportError:
        return False


def ocr_available() -> bool:
    return pdf_enhance.ocr_available()


def excel_available() -> bool:
    return pdf_enhance.excel_available()


def fitz_available() -> bool:
    try:
        _fitz()
        return True
    except PdfToolsError:
        return False


# ---------- 输入校验 ----------

def _check_size(path: str, limit_mb: float, label: str) -> None:
    try:
        size_mb = os.path.getsize(path) / (1024 * 1024)
    except OSError as e:
        raise PdfToolsError(400, f"无法读取文件：{e}") from e
    if size_mb > limit_mb:
        raise PdfToolsError(400, f"{label}超过 {limit_mb:g}MB 上限：{os.path.basename(path)}")


def _validate_paths(paths, min_files: int = 1) -> list[str]:
    if not isinstance(paths, list) or len(paths) < min_files:
        raise PdfToolsError(400, f"请至少选择 {min_files} 个 PDF 文件")
    if len(paths) > MAX_FILES:
        raise PdfToolsError(400, f"单次最多处理 {MAX_FILES} 个 PDF")
    out = []
    for i, p in enumerate(paths):
        s = str(p or "").strip().strip('"')
        if not s:
            raise PdfToolsError(400, f"第 {i + 1} 个文件路径为空")
        ap = os.path.abspath(os.path.expanduser(s))
        if not os.path.isfile(ap):
            raise PdfToolsError(400, f"文件不存在：{s}")
        if os.path.splitext(ap)[1].lower() != ".pdf":
            raise PdfToolsError(400, f"仅支持 PDF 文件：{os.path.basename(ap)}")
        _check_size(ap, MAX_SINGLE_MB, "PDF")
        out.append(ap)
    return out


def _validate_image_paths(paths, min_files: int = 1) -> list[str]:
    if not isinstance(paths, list) or len(paths) < min_files:
        raise PdfToolsError(400, f"请至少选择 {min_files} 张图片")
    if len(paths) > MAX_FILES:
        raise PdfToolsError(400, f"单次最多 {MAX_FILES} 张图片")
    out = []
    for i, p in enumerate(paths):
        s = str(p or "").strip().strip('"')
        if not s:
            raise PdfToolsError(400, f"第 {i + 1} 个文件路径为空")
        ap = os.path.abspath(os.path.expanduser(s))
        if not os.path.isfile(ap):
            raise PdfToolsError(400, f"文件不存在：{s}")
        if os.path.splitext(ap)[1].lower() not in IMAGE_INPUT_EXTS:
            raise PdfToolsError(400,
                                f"不支持的图片格式：{os.path.splitext(ap)[1] or '（无扩展名）'}")
        _check_size(ap, MAX_IMAGE_MB, "图片")
        out.append(ap)
    return out


def _open(src: str):
    """打开并预检：口令加密的 PDF 直接给出可执行提示。"""
    doc = _fitz().open(src)
    if doc.needs_pass:
        doc.close()
        raise PdfToolsError(400,
                            f"PDF 已加密，请先用「解密」工具移除口令：{os.path.basename(src)}")
    return doc


def _out_stem(src: str) -> str:
    """输出文件名主干：保留中文名，只清掉路径与文件名非法字符。"""
    stem = os.path.splitext(os.path.basename(src))[0]
    return re.sub(r'[\\/:*?"<>|]+', "-", stem).strip() or "pdf"


def _parse_pages(spec: str | None, page_count: int) -> list[int]:
    """'1-3,5' → 有序去重的 0-based 页号；空串 → 全部页。1 起算、闭区间。"""
    spec = str(spec or "").strip()
    if not spec:
        return list(range(page_count))
    picked: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:\s*-\s*(\d+))?", part)
        if not m:
            raise PdfToolsError(400, f"页码格式不正确：{part}（示例：1-3,5）")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if a < 1 or b < a:
            raise PdfToolsError(400, f"页码格式不正确：{part}（示例：1-3,5）")
        picked.update(range(a - 1, min(b, page_count)))
    out = sorted(p for p in picked if 0 <= p < page_count)
    if not out:
        raise PdfToolsError(400, f"页码超出范围（该文件共 {page_count} 页）")
    return out


def _dpi_of(options: dict, default: int = 150) -> int:
    dpi = options.get("dpi")
    try:
        dpi = int(dpi if dpi not in (None, "") else default)
    except (TypeError, ValueError) as e:
        raise PdfToolsError(400, "DPI 必须是数字") from e
    if not 72 <= dpi <= 300:
        raise PdfToolsError(400, "DPI 取值 72-300")
    return dpi


def _quality_of(options: dict, default: int = 90) -> int:
    q = options.get("quality")
    try:
        q = int(q if q not in (None, "") else default)
    except (TypeError, ValueError) as e:
        raise PdfToolsError(400, "图片质量必须是数字") from e
    if not 30 <= q <= 100:
        raise PdfToolsError(400, "图片质量取值 30-100")
    return q


# ---------- 元信息探测（用于右舞台即时预览） ----------

def inspect_pdf(src: str) -> dict:
    """轻量探测 PDF 信息：页数 / 尺寸 / 加密状态 / 是否有文字层 / 书签数 / 元数据。"""
    paths = _validate_paths([src])
    ap = paths[0]
    fitz = _fitz()
    size = os.path.getsize(ap)
    doc = fitz.open(ap)
    try:
        encrypted = bool(doc.needs_pass)
        if encrypted:
            return {
                "ok": True,
                "name": os.path.basename(ap),
                "path": ap,
                "size": size,
                "encrypted": True,
                "pages": 0,
                "width_mm": 0,
                "height_mm": 0,
                "has_text": False,
                "scanned_likely": False,
                "toc_count": 0,
                "title": "",
                "author": "",
            }
        pages = doc.page_count
        w_pt = h_pt = 0.0
        if pages > 0:
            rect = doc[0].rect
            w_pt, h_pt = float(rect.width), float(rect.height)
        # 抽样前 3 页判断是否包含文字层
        sample_n = min(pages, 3)
        text_chars = sum(len(doc[i].get_text("text").strip()) for i in range(sample_n))
        img_count = sum(len(doc[i].get_images()) for i in range(sample_n))
        annot_count = 0
        for i in range(min(pages, 50)):
            if doc[i].first_annot is not None:
                a = doc[i].first_annot
                while a is not None:
                    annot_count += 1
                    a = a.next
        has_text = text_chars > 10
        scanned_likely = (text_chars < 15) and img_count > 0
        toc = doc.get_toc(simple=True) or []
        meta = doc.metadata or {}
        return {
            "ok": True,
            "name": os.path.basename(ap),
            "path": ap,
            "size": size,
            "encrypted": False,
            "pages": pages,
            "width_mm": round(w_pt * 25.4 / 72.0, 1),
            "height_mm": round(h_pt * 25.4 / 72.0, 1),
            "has_text": has_text,
            "scanned_likely": scanned_likely,
            "image_count": img_count,
            "has_images": img_count > 0,
            "annot_count": annot_count,
            "toc_count": len(toc),
            "title": str(meta.get("title") or "").strip(),
            "author": str(meta.get("author") or "").strip(),
            "subject": str(meta.get("subject") or "").strip(),
            "keywords": str(meta.get("keywords") or "").strip(),
            "creator": str(meta.get("creator") or "").strip(),
            "producer": str(meta.get("producer") or "").strip(),
        }
    finally:
        doc.close()


# ---------- 各工具实现（输入已校验的路径，写入 out_dir） ----------

def _insert_scaled_page(fitz, out_doc, src_doc, pno: int, target_w: float, target_h: float):
    """按比例居中缩放插入页面，保持内容不被拉伸。"""
    src_rect = src_doc[pno].rect
    sw, sh = max(1.0, src_rect.width), max(1.0, src_rect.height)
    # 自动适配横竖方向
    tw, th = target_w, target_h
    if (sw > sh) != (tw > th):
        tw, th = th, tw
    page = out_doc.new_page(width=tw, height=th)
    scale = min(tw / sw, th / sh)
    dw, dh = sw * scale, sh * scale
    dest = fitz.Rect((tw - dw) / 2, (th - dh) / 2, (tw + dw) / 2, (th + dh) / 2)
    page.show_pdf_page(dest, src_doc, pno)


def _do_merge(doc_paths: list[str], out_path: str, options: dict | None = None,
              progress=None) -> int:
    fitz = _fitz()
    options = options or {}
    add_bookmarks = bool(options.get("add_bookmarks", False))
    normalize_size = str(options.get("normalize_size") or "keep").lower()
    ranges_map = options.get("ranges_map") if isinstance(options.get("ranges_map"), dict) else {}

    out = fitz.open()
    toc: list[list] = []
    target_size: tuple[float, float] | None = PAPER_SIZES_PT.get(normalize_size)
    total_pages = 0
    try:
        n = len(doc_paths)
        for i, p in enumerate(doc_paths):
            with _open(p) as src:
                if normalize_size == "first" and target_size is None and src.page_count > 0:
                    r0 = src[0].rect
                    target_size = (float(r0.width), float(r0.height))
                spec = ranges_map.get(p) or ranges_map.get(os.path.basename(p)) or ""
                pages = _parse_pages(spec, src.page_count)
                start_page_1b = out.page_count + 1
                if target_size is not None:
                    for pno in pages:
                        _insert_scaled_page(fitz, out, src, pno, target_size[0], target_size[1])
                else:
                    for pno in pages:
                        out.insert_pdf(src, from_page=pno, to_page=pno)
                if add_bookmarks:
                    toc.append([1, _out_stem(p), start_page_1b])
                total_pages += len(pages)
            if progress:
                progress((i + 1) / n)
        if add_bookmarks and toc:
            out.set_toc(toc)
        out.save(out_path, garbage=4, deflate=True)
    finally:
        out.close()
    return total_pages


def _extract_pages_to_pdf(fitz, src_doc, pages: list[int], out_path: str) -> None:
    one = fitz.open()
    try:
        for pno in pages:
            one.insert_pdf(src_doc, from_page=pno, to_page=pno)
        one.save(out_path, garbage=4, deflate=True)
    finally:
        one.close()


def _do_split(src: str, options: dict, out_dir: str,
              progress=None) -> list[tuple[str, str]]:
    """支持 range / each / every / groups / odd_even / toc 六种拆分方式。"""
    fitz = _fitz()
    with _open(src) as doc:
        n = doc.page_count
        mode = str(options.get("mode") or "range").lower()
        stem = _out_stem(src)
        files: list[tuple[str, str]] = []

        if mode == "each":
            if n > MAX_PAGES_OUT:
                raise PdfToolsError(400, f"该文件 {n} 页，超过单次 {MAX_PAGES_OUT} 页上限")
            for pno in range(n):
                name = f"{stem}-第{pno + 1}页.pdf"
                path = os.path.join(out_dir, name)
                _extract_pages_to_pdf(fitz, doc, [pno], path)
                files.append((name, path))
                if progress:
                    progress((pno + 1) / n)
            return files

        if mode == "every":
            try:
                step = int(options.get("step") or 1)
            except (TypeError, ValueError) as e:
                raise PdfToolsError(400, "每份页数必须是数字") from e
            if step < 1:
                raise PdfToolsError(400, "每份页数至少为 1")
            chunks = [list(range(i, min(i + step, n))) for i in range(0, n, step)]
            if len(chunks) > MAX_PAGES_OUT:
                raise PdfToolsError(400, f"拆分份数超过 {MAX_PAGES_OUT} 份上限")
            for idx, ch in enumerate(chunks, start=1):
                label = (f"第{ch[0] + 1}页" if len(ch) == 1
                         else f"第{ch[0] + 1}-{ch[-1] + 1}页")
                name = f"{stem}-{label}.pdf"
                path = os.path.join(out_dir, name)
                _extract_pages_to_pdf(fitz, doc, ch, path)
                files.append((name, path))
                if progress:
                    progress(idx / len(chunks))
            return files

        if mode == "groups":
            raw_groups = str(options.get("ranges") or "").replace("；", ";")
            parts = [g.strip() for g in raw_groups.split(";") if g.strip()]
            if not parts:
                raise PdfToolsError(400, "请输入拆分分组，示例：1-3; 4-6; 7-10")
            if len(parts) > MAX_PAGES_OUT:
                raise PdfToolsError(400, f"分组数超过 {MAX_PAGES_OUT} 上限")
            for idx, part in enumerate(parts, start=1):
                pages = _parse_pages(part, n)
                safe_part = re.sub(r'[\\/:*?"<>|\s]+', "_", part)
                name = f"{stem}-组{idx}-{safe_part}.pdf"
                path = os.path.join(out_dir, name)
                _extract_pages_to_pdf(fitz, doc, pages, path)
                files.append((name, path))
                if progress:
                    progress(idx / len(parts))
            return files

        if mode == "odd_even":
            odds = [p for p in range(n) if (p + 1) % 2 == 1]
            evens = [p for p in range(n) if (p + 1) % 2 == 0]
            if odds:
                name = f"{stem}-奇数页.pdf"
                path = os.path.join(out_dir, name)
                _extract_pages_to_pdf(fitz, doc, odds, path)
                files.append((name, path))
            if evens:
                name = f"{stem}-偶数页.pdf"
                path = os.path.join(out_dir, name)
                _extract_pages_to_pdf(fitz, doc, evens, path)
                files.append((name, path))
            if progress:
                progress(1.0)
            return files

        if mode == "toc":
            toc = doc.get_toc(simple=True) or []
            top = [(str(item[1] or "").strip(), max(1, min(n, int(item[2]))))
                   for item in toc if len(item) >= 3 and item[0] == 1]
            if not top:
                raise PdfToolsError(400, "该 PDF 没有一级书签目录，请改用按页码或每 N 页拆分")
            # 按起始页去重排序
            seen: set[int] = set()
            entries = []
            for title, start in sorted(top, key=lambda x: x[1]):
                if start not in seen:
                    seen.add(start)
                    entries.append((title, start))
            for idx, (title, start) in enumerate(entries):
                end = entries[idx + 1][1] - 1 if idx + 1 < len(entries) else n
                if end < start:
                    continue
                pages = list(range(start - 1, end))
                safe_title = re.sub(r'[\\/:*?"<>|]+', "-", title).strip()[:40] or f"章节{idx + 1}"
                name = f"{idx + 1:02d}-{safe_title}.pdf"
                path = os.path.join(out_dir, name)
                _extract_pages_to_pdf(fitz, doc, pages, path)
                files.append((name, path))
                if progress:
                    progress((idx + 1) / len(entries))
            return files

        # 默认：range 抽取为单个 PDF
        pages = _parse_pages(options.get("ranges"), n)
        name = (f"{stem}-第{pages[0] + 1}-{pages[-1] + 1}页.pdf"
                if pages == list(range(pages[0], pages[-1] + 1))
                else f"{stem}-抽取{len(pages)}页.pdf")
        path = os.path.join(out_dir, name)
        _extract_pages_to_pdf(fitz, doc, pages, path)
        files.append((name, path))
        if progress:
            progress(1.0)
        return files


def _do_compress(src: str, out_path: str, options: dict | None = None,
                 progress=None) -> tuple[int, int]:
    """真实压缩：支持轻度/均衡/强力/自定义档位，含字体子集化、图片重采样与元数据清理。"""
    options = options or {}
    level = str(options.get("level") or "balanced").lower()
    grayscale = bool(options.get("grayscale", False))
    strip_metadata = bool(options.get("strip_metadata", False))
    subset_fonts = options.get("subset_fonts", True) is not False

    presets = {
        "light": (200, 150, 85),
        "balanced": (150, 110, 72),
        "strong": (120, 72, 50),
    }
    if level == "custom":
        dpi_target = _dpi_of({"dpi": options.get("image_dpi", 110)}, 110)
        dpi_threshold = max(dpi_target, int(options.get("dpi_threshold") or dpi_target))
        quality = _quality_of({"quality": options.get("image_quality", 70)}, 70)
        do_rewrite = True
    elif level in presets:
        dpi_threshold, dpi_target, quality = presets[level]
        do_rewrite = True
    else:
        dpi_threshold = dpi_target = 0
        quality = 85
        do_rewrite = False

    before = os.path.getsize(src)
    with _open(src) as doc:
        if progress:
            progress(0.2)
        if strip_metadata:
            try:
                doc.set_metadata({})
            except Exception as _exc:
                _log.debug("忽略非致命异常（%s）", _exc)
        if subset_fonts:
            try:
                doc.subset_fonts()
            except Exception as _exc:
                _log.debug("忽略非致命异常（%s）", _exc)
        if progress:
            progress(0.45)
        if do_rewrite and hasattr(doc, "rewrite_images"):
            try:
                doc.rewrite_images(
                    dpi_threshold=dpi_threshold,
                    dpi_target=dpi_target,
                    quality=quality,
                    lossy=True,
                    lossless=True,
                    bitonal=False,
                    color=True,
                    gray=True,
                    set_to_gray=grayscale,
                )
            except Exception as _exc:
                # 若个别 PDF 内部图像结构特殊，退回结构压缩不中断任务
                _log.debug("忽略非致命异常（%s）", _exc)
        if progress:
            progress(0.8)
        doc.save(out_path, garbage=4, deflate=True, clean=True)

    after = os.path.getsize(out_path)
    # 若压缩后反而变大（如极小纯文字 PDF），保留原文件保证体积不膨胀
    if after > before:
        shutil.copyfile(src, out_path)
        after = before
    if progress:
        progress(1.0)
    return before, after


def _do_to_images(src: str, options: dict, out_dir: str,
                  progress=None) -> list[tuple[str, str]]:
    """逐页渲染为图片文件，支持 JPG 质量控制和可选打包 ZIP。"""
    fitz = _fitz()
    dpi = _dpi_of(options)
    fmt = str(options.get("format") or "png").lower().lstrip(".")
    if fmt not in IMAGE_FORMATS:
        raise PdfToolsError(400, f"图片格式必须是 {'/'.join(IMAGE_FORMATS)}")
    quality = _quality_of(options, 90)
    make_zip = bool(options.get("zip", False))

    with _open(src) as doc:
        pages = _parse_pages(options.get("ranges"), doc.page_count)
        if len(pages) > MAX_PAGES_OUT:
            raise PdfToolsError(400, f"选中 {len(pages)} 页，超过单次 {MAX_PAGES_OUT} 页上限")
        zoom = fitz.Matrix(dpi / 72, dpi / 72)
        stem = _out_stem(src)
        files: list[tuple[str, str]] = []
        for i, pno in enumerate(pages):
            pix = doc.load_page(pno).get_pixmap(matrix=zoom, alpha=False)
            name = f"{stem}-第{pno + 1:04d}页.{fmt}"
            path = os.path.join(out_dir, name)
            if fmt == "jpg":
                try:
                    pix.save(path, jpg_quality=quality)
                except TypeError:
                    from PIL import Image
                    Image.frombytes("RGB", [pix.width, pix.height], pix.samples).save(
                        path, format="JPEG", quality=quality)
            else:
                pix.save(path)
            files.append((name, path))
            if progress:
                progress((i + 1) / len(pages) * (0.9 if make_zip else 1.0))

        if make_zip and files:
            zip_name = f"{stem}-图片-{len(files)}张.zip"
            zip_path = os.path.join(out_dir, zip_name)
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                for fname, fpath in files:
                    zf.write(fpath, arcname=fname)
            files.append((zip_name, zip_path))
            if progress:
                progress(1.0)
        return files


def _do_text(src: str, options: dict, out_dir: str, progress=None) -> dict:
    fitz = _fitz()
    ocr_fallback = bool(options.get("ocr_fallback", False)) and ocr_available()
    export_format = str(options.get("export_format") or "none").lower()
    if export_format not in ("none", "txt", "md"):
        export_format = "none"

    with _open(src) as doc:
        pages = _parse_pages(options.get("ranges"), doc.page_count)
        out_pages = []
        total = 0
        ocr_pages = 0
        for idx, pno in enumerate(pages):
            page = doc.load_page(pno)
            text = page.get_text("text").strip()
            used_ocr = False
            if len(text) < 15 and ocr_fallback and page.get_images():
                try:
                    ocr_text = pdf_enhance.ocr_page_text(fitz, page, dpi=180)
                    if ocr_text:
                        text = ocr_text
                        used_ocr = True
                        ocr_pages += 1
                except Exception as _exc:
                    _log.debug("忽略非致命异常（%s）", _exc)
            total += len(text)
            if total > MAX_TEXT_CHARS:
                raise PdfToolsError(400,
                                    f"文字总量超过 {MAX_TEXT_CHARS // 10000} 万字符，请分页段提取")
            out_pages.append({"page": pno + 1, "text": text, "ocr": used_ocr})
            if progress:
                progress((idx + 1) / max(1, len(pages)))

    files = []
    if export_format in ("txt", "md"):
        stem = _out_stem(src)
        out_name = f"{stem}-文字.{export_format}"
        out_path = os.path.join(out_dir, out_name)
        if export_format == "md":
            content = "\n\n".join(
                f"## 第 {p['page']} 页\n\n{p['text'] or '（本页无文字）'}"
                for p in out_pages
            )
        else:
            content = "\n\n".join(
                f"===== 第 {p['page']} 页 =====\n{p['text'] or '（本页无文字）'}"
                for p in out_pages
            )
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(content)
        files.append({"name": out_name, "path": out_path, "size": os.path.getsize(out_path)})

    return {
        "pages": out_pages,
        "count": len(out_pages),
        "chars": total,
        "ocr_pages": ocr_pages,
        "name": os.path.basename(src),
        "files": files,
    }


def _parse_page_spec(raw, page_count: int) -> list[dict]:
    """页级编辑规格：[{page, rotate}] 或 {blank: true, width?, height?}。"""
    if not isinstance(raw, list) or not raw:
        raise PdfToolsError(400, "页面规格无效：请至少保留一页")
    if len(raw) > MAX_PAGES_OUT:
        raise PdfToolsError(400, f"页面数超过 {MAX_PAGES_OUT} 上限")
    out: list[dict] = []
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise PdfToolsError(400, f"第 {i + 1} 项页面规格无效")
        if entry.get("blank"):
            w = float(entry.get("width") or PAPER_SIZES_PT["a4"][0])
            h = float(entry.get("height") or PAPER_SIZES_PT["a4"][1])
            out.append({"blank": True, "width": max(72.0, min(4000.0, w)),
                        "height": max(72.0, min(4000.0, h))})
            continue
        try:
            pno = int(entry.get("page"))
        except (TypeError, ValueError) as e:
            raise PdfToolsError(400, f"第 {i + 1} 项页码无效") from e
        if not 0 <= pno < page_count:
            raise PdfToolsError(400, f"第 {i + 1} 项页码超出范围（共 {page_count} 页）")
        try:
            rot = int(entry.get("rotate") or 0)
        except (TypeError, ValueError) as e:
            raise PdfToolsError(400, f"第 {i + 1} 项旋转角度无效") from e
        if rot not in ROTATIONS:
            raise PdfToolsError(400, "旋转角度必须是 0/90/180/270")
        out.append({"blank": False, "page": pno, "rotate": rot})
    return out


def _do_pages(src: str, options: dict, out_dir: str, progress=None) -> list[tuple[str, str]]:
    """页级编辑：重排/删除/旋转/复制/插入空白页，输出新 PDF。"""
    fitz = _fitz()
    with _open(src) as doc:
        spec = _parse_page_spec(options.get("pages"), doc.page_count)
        out = fitz.open()
        try:
            for idx, item in enumerate(spec):
                if item["blank"]:
                    out.new_page(width=item["width"], height=item["height"])
                else:
                    pno, rot = item["page"], item["rotate"]
                    out.insert_pdf(doc, from_page=pno, to_page=pno)
                    if rot:
                        page = out[out.page_count - 1]
                        page.set_rotation((doc[pno].rotation + rot) % 360)
                if progress:
                    progress((idx + 1) / max(1, len(spec)))
            name = f"{_out_stem(src)}-页面.pdf"
            path = os.path.join(out_dir, name)
            out.save(path, garbage=4, deflate=True)
        finally:
            out.close()
        return [(name, path)]


def _image_bytes_for_pdf(path: str) -> tuple[bytes, int, int]:
    """读图片 → (可直接内嵌的字节, 宽px, 高px)。

    自动应用 EXIF 方向（修复手机竖拍横躺）；无旋转/EXIF 修正的 JPEG/PNG 原字节直嵌，
    其余格式（BMP/GIF/TIFF/WEBP）单次解码转 PNG。"""
    try:
        from PIL import Image, ImageOps
    except ImportError as e:
        raise PdfToolsError(400, "图片转 PDF 需要 Pillow：pip install pillow") from e

    with open(path, "rb") as f:
        raw = f.read()
    head = raw[:4]
    is_jpeg = head.startswith(b"\xff\xd8")
    is_png = head.startswith(b"\x89PNG")
    try:
        with Image.open(io.BytesIO(raw)) as img:
            exif = img.getexif() if hasattr(img, "getexif") else None
            orientation = exif.get(274, 1) if exif else 1
            if (is_jpeg or is_png) and orientation in (None, 1):
                return raw, img.width, img.height
            fixed = ImageOps.exif_transpose(img)
            buf = io.BytesIO()
            if is_jpeg and fixed.mode in ("RGB", "L"):
                fixed.save(buf, format="JPEG", quality=92)
            else:
                if fixed.mode not in ("RGB", "RGBA", "L", "LA"):
                    fixed = fixed.convert("RGBA" if "A" in fixed.mode else "RGB")
                fixed.save(buf, format="PNG")
            return buf.getvalue(), fixed.width, fixed.height
    except OSError as e:
        raise PdfToolsError(400, f"图片无法识别：{os.path.basename(path)}") from e


def _do_images_to_pdf(image_paths: list[str], options: dict, out_path: str,
                      progress=None) -> None:
    """图片合成为 PDF：支持原图尺寸 / A4 / A3 / Letter、方向、边距、适应方式。"""
    fitz = _fitz()
    dpi = _dpi_of(options)
    page_size = str(options.get("page_size") or "image").lower()
    orientation = str(options.get("orientation") or "auto").lower()
    fit_mode = str(options.get("fit") or "contain").lower()
    try:
        margin_mm = max(0.0, min(40.0, float(options.get("margin_mm") or 0.0)))
    except (TypeError, ValueError):
        margin_mm = 0.0
    margin_pt = margin_mm * 72.0 / 25.4

    doc = fitz.open()
    try:
        n = len(image_paths)
        for i, p in enumerate(image_paths):
            raw, w, h = _image_bytes_for_pdf(p)
            if page_size in PAPER_SIZES_PT:
                pw, ph = PAPER_SIZES_PT[page_size]
                if orientation == "landscape":
                    pw, ph = max(pw, ph), min(pw, ph)
                elif orientation == "portrait":
                    pw, ph = min(pw, ph), max(pw, ph)
                elif w > h:
                    pw, ph = max(pw, ph), min(pw, ph)
                page = doc.new_page(width=pw, height=ph)
                inner_w = max(20.0, pw - margin_pt * 2)
                inner_h = max(20.0, ph - margin_pt * 2)
                if fit_mode == "cover":
                    scale = max(inner_w / max(1, w), inner_h / max(1, h))
                    dw, dh = w * scale, h * scale
                    # 用 clip 裁剪居中区域实现铺满
                    clip = fitz.Rect(margin_pt, margin_pt,
                                     margin_pt + inner_w, margin_pt + inner_h)
                    draw = fitz.Rect((pw - dw) / 2, (ph - dh) / 2,
                                     (pw + dw) / 2, (ph + dh) / 2)
                    page.insert_image(draw, stream=raw, clip=clip, keep_proportion=False)
                else:
                    scale = min(inner_w / max(1, w), inner_h / max(1, h))
                    dw, dh = w * scale, h * scale
                    rect = fitz.Rect((pw - dw) / 2, (ph - dh) / 2,
                                     (pw + dw) / 2, (ph + dh) / 2)
                    page.insert_image(rect, stream=raw)
            else:
                page = doc.new_page(width=w * 72 / dpi, height=h * 72 / dpi)
                page.insert_image(page.rect, stream=raw)
            if progress:
                progress((i + 1) / n)
        doc.save(out_path, deflate=True)
    finally:
        doc.close()


def _perm_flags(fitz, allow_print: bool, allow_copy: bool, allow_annot: bool = False) -> int:
    """权限位：始终保留无障碍访问。"""
    flags = getattr(fitz, "PDF_PERM_ACCESSIBILITY", 0)
    if allow_print:
        flags |= getattr(fitz, "PDF_PERM_PRINT", 0) | getattr(fitz, "PDF_PERM_PRINT_HQ", 0)
    if allow_copy:
        flags |= getattr(fitz, "PDF_PERM_COPY", 0)
    if allow_annot:
        flags |= getattr(fitz, "PDF_PERM_ANNOTATE", 0)
    return flags


def _do_protect(src: str, options: dict, out_path: str) -> None:
    user_pwd = str(options.get("user_pwd") or "")
    owner_pwd = str(options.get("owner_pwd") or "")
    if not user_pwd:
        raise PdfToolsError(400, "请设置打开密码")
    if len(user_pwd) < 4:
        raise PdfToolsError(400, "打开密码至少 4 位")
    fitz = _fitz()
    with _open(src) as doc:
        doc.save(
            out_path,
            encryption=fitz.PDF_ENCRYPT_AES_256,
            user_pw=user_pwd,
            owner_pw=owner_pwd or user_pwd,
            permissions=_perm_flags(
                fitz,
                options.get("allow_print", True) is not False,
                options.get("allow_copy", True) is not False,
                bool(options.get("allow_annot", False))),
        )


def _do_unlock(src: str, options: dict, out_path: str) -> None:
    pwd = str(options.get("password") or "")
    if not pwd:
        raise PdfToolsError(400, "请输入该 PDF 的打开密码")
    doc = _fitz().open(src)
    try:
        if not doc.needs_pass:
            raise PdfToolsError(400, "该 PDF 未加密，无需解密")
        if not doc.authenticate(pwd):
            raise PdfToolsError(400, "密码不正确")
        doc.save(out_path, encryption=_fitz().PDF_ENCRYPT_NONE)
    finally:
        doc.close()


def _do_to_word(src: str, out_path: str, options: dict | None = None,
                progress=None) -> int:
    """PDF → 可编辑 Word（pdf2docx）。支持可选页码范围。"""
    if not word_available():
        raise PdfToolsError(
            400, "转 Word需要 pdf2docx 组件：点「一键安装」或 pip install pdf2docx")
    options = options or {}
    total = _page_count(src)
    pages = None
    if options.get("ranges") and total > 0:
        pages = _parse_pages(options.get("ranges"), total)
    from pdf2docx import Converter
    if progress:
        progress(0.1)
    cv = Converter(src)
    try:
        if pages is not None:
            cv.convert(out_path, pages=pages)
        else:
            cv.convert(out_path)
    finally:
        cv.close()
    if progress:
        progress(1.0)
    return len(pages) if pages is not None else total


def _do_to_ppt(src: str, out_path: str, options: dict, progress=None) -> int:
    """PDF → PPTX：支持页码范围与 DPI；横竖混排按比例居中放入幻灯片不拉伸。"""
    fitz = _fitz()
    if not ppt_available():
        raise PdfToolsError(
            400, "转 PPT需要 python-pptx 组件：点「一键安装」或 pip install python-pptx")
    from pptx import Presentation
    from pptx.util import Emu
    doc = _open(src)
    dpi = _dpi_of(options, 150)
    zoom = dpi / 72
    EMU_PER_IN = 914400
    tmp_png = out_path + ".pg.png"
    try:
        pages = _parse_pages(options.get("ranges"), doc.page_count)
        prs = Presentation()
        page0 = doc[pages[0]]
        prs.slide_width = Emu(int(page0.rect.width / 72 * EMU_PER_IN))
        prs.slide_height = Emu(int(page0.rect.height / 72 * EMU_PER_IN))
        sw, sh = int(prs.slide_width), int(prs.slide_height)
        blank = prs.slide_layouts[6]
        for i, pno in enumerate(pages):
            page = doc[pno]
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            pix.save(tmp_png)
            # 按比例居中贴合，避免横竖混排拉伸
            pw_emu = page.rect.width / 72 * EMU_PER_IN
            ph_emu = page.rect.height / 72 * EMU_PER_IN
            scale = min(sw / max(1.0, pw_emu), sh / max(1.0, ph_emu))
            dw, dh = int(pw_emu * scale), int(ph_emu * scale)
            left, top = (sw - dw) // 2, (sh - dh) // 2
            slide = prs.slides.add_slide(blank)
            slide.shapes.add_picture(tmp_png, left, top, width=dw, height=dh)
            if os.path.exists(tmp_png):
                os.remove(tmp_png)
            if progress:
                progress((i + 1) / max(1, len(pages)))
        prs.save(out_path)
        return len(pages)
    finally:
        if os.path.exists(tmp_png):
            try:
                os.remove(tmp_png)
            except OSError:
                pass
        doc.close()


def _page_count(path: str) -> int:
    try:
        with _open(path) as doc:
            return doc.page_count
    except PdfToolsError:
        return 0


def page_thumbs(src: str, out_dir: str, count_cap: int = 300,
                zoom: float = 0.45) -> list[dict]:
    """页级编辑缩略图：逐页渲染 JPEG 落盘。返回 [{page, path, width, height}]。"""
    os.makedirs(out_dir, exist_ok=True)
    with _open(src) as doc:
        if doc.page_count > count_cap:
            raise PdfToolsError(400,
                                f"该文件 {doc.page_count} 页，页面编辑最多支持 {count_cap} 页")
        fitz = _fitz()
        matrix = fitz.Matrix(zoom, zoom)
        thumbs = []
        for pno in range(doc.page_count):
            pix = doc.load_page(pno).get_pixmap(matrix=matrix)
            path = os.path.join(out_dir, f"p{pno + 1:05d}.jpg")
            pix.save(path)
            thumbs.append({"page": pno + 1, "path": path,
                           "width": pix.width, "height": pix.height})
        return thumbs


def run(body: dict, out_dir: str, progress=None) -> dict:
    """入口：校验 → 处理 → 把产物写进 out_dir（API 层管理的临时目录）。"""
    body = body or {}
    tool = str(body.get("tool") or "").strip()
    if tool not in TOOLS:
        raise PdfToolsError(400, f"不支持的工具：{tool}")
    options = body.get("options") or {}
    if not isinstance(options, dict):
        raise PdfToolsError(400, "处理参数无效")

    if tool == "images":
        image_paths = _validate_image_paths(body.get("paths"))
        os.makedirs(out_dir, exist_ok=True)
        first_stem = _out_stem(image_paths[0])
        out_path = os.path.join(
            out_dir,
            f"{first_stem}-图片.pdf" if len(image_paths) == 1 else "图片合并.pdf")
        _do_images_to_pdf(image_paths, options, out_path, progress=progress)
        files = [{"name": os.path.basename(out_path), "path": out_path,
                  "size": os.path.getsize(out_path)}]
        return {"ok": True, "tool": tool, "count": len(files), "files": files,
                "pages": len(image_paths)}

    min_files = 2 if tool == "merge" else 1
    paths = _validate_paths(body.get("paths"), min_files=min_files)
    if tool == "merge" and len({os.path.normcase(p) for p in paths}) != len(paths):
        raise PdfToolsError(400, "合并列表里有重复文件")

    os.makedirs(out_dir, exist_ok=True)
    if tool == "text":
        res = _do_text(paths[0], options, out_dir, progress=progress)
        return {"ok": True, "tool": tool, **res}

    stem = _out_stem(paths[0])
    extra: dict = {}
    produced: list[tuple[str, str]] = []
    out_path = ""
    try:
        if tool == "merge":
            out_path = os.path.join(out_dir, f"{stem}-合并.pdf")
            merged_pages = _do_merge(paths, out_path, options=options, progress=progress)
            extra = {"pages": merged_pages}
        elif tool == "split":
            produced = _do_split(paths[0], options, out_dir, progress=progress)
        elif tool == "compress":
            out_path = os.path.join(out_dir, f"{stem}-压缩.pdf")
            before, after = _do_compress(paths[0], out_path, options=options, progress=progress)
            extra = {"before": before, "after": after,
                     "ratio": round((1 - after / before) * 100, 1) if before else 0}
        elif tool == "to-images":
            produced = _do_to_images(paths[0], options, out_dir, progress=progress)
        elif tool == "pages":
            produced = _do_pages(paths[0], options, out_dir, progress=progress)
        elif tool == "protect":
            out_path = os.path.join(out_dir, f"{stem}-加密.pdf")
            _do_protect(paths[0], options, out_path)
        elif tool == "unlock":
            out_path = os.path.join(out_dir, f"{stem}-解密.pdf")
            _do_unlock(paths[0], options, out_path)
        elif tool == "to-word":
            out_path = os.path.join(out_dir, f"{stem}.docx")
            extra = {"pages": _do_to_word(paths[0], out_path, options=options, progress=progress)}
        elif tool == "to-ppt":
            out_path = os.path.join(out_dir, f"{stem}.pptx")
            extra = {"pages": _do_to_ppt(paths[0], out_path, options, progress=progress)}
        elif tool == "watermark":
            out_path = os.path.join(out_dir, f"{stem}-水印.pdf")
            with _open(paths[0]) as doc:
                n = pdf_enhance.do_watermark(_fitz(), doc, options, out_path, _parse_pages, progress=progress)
            extra = {"pages": n}
        elif tool == "pagenum":
            out_path = os.path.join(out_dir, f"{stem}-页码.pdf")
            with _open(paths[0]) as doc:
                n = pdf_enhance.do_pagenum(
                    _fitz(), doc, options, os.path.basename(paths[0]), out_path,
                    _parse_pages, progress=progress)
            extra = {"pages": n}
        elif tool == "ocr":
            with _open(paths[0]) as doc:
                res = pdf_enhance.do_ocr(_fitz(), doc, options, out_dir, stem, _parse_pages, progress=progress)
            if res["mode"] == "text":
                files = [{"name": name, "path": path, "size": os.path.getsize(path)}
                         for name, path in res["produced"]]
                return {
                    "ok": True, "tool": tool, "mode": "text",
                    "pages": res["pages"], "count": res["count"],
                    "chars": res["chars"], "files": files,
                }
            produced = res["produced"]
            extra = {"mode": "searchable", "pages": res["pages"]}
        elif tool == "to-excel":
            out_path = os.path.join(out_dir, f"{stem}.xlsx")
            with _open(paths[0]) as doc:
                extra = pdf_enhance.do_to_excel(_fitz(), doc, options, out_path, _parse_pages, progress=progress)
        elif tool == "to-md":
            out_path = os.path.join(out_dir, f"{stem}.md")
            with _open(paths[0]) as doc:
                extra = pdf_enhance.do_to_markdown(_fitz(), doc, options, out_path, _parse_pages, progress=progress)
        elif tool == "redact":
            out_path = os.path.join(out_dir, f"{stem}-脱敏.pdf")
            with _open(paths[0]) as doc:
                extra = pdf_ops.do_redact(_fitz(), doc, options, out_path, _parse_pages, progress=progress)
        elif tool == "metadata":
            out_path = os.path.join(out_dir, f"{stem}-属性.pdf")
            with _open(paths[0]) as doc:
                extra = pdf_ops.do_metadata(_fitz(), doc, options, out_path, progress=progress)
        elif tool == "crop":
            out_path = os.path.join(out_dir, f"{stem}-裁剪.pdf")
            with _open(paths[0]) as doc:
                extra = pdf_ops.do_crop(_fitz(), doc, options, out_path, _parse_pages, progress=progress)
        elif tool == "stamp":
            out_path = os.path.join(out_dir, f"{stem}-盖章.pdf")
            with _open(paths[0]) as doc:
                extra = pdf_ops.do_stamp(_fitz(), doc, options, out_path, progress=progress)
    except (ValueError, RuntimeError) as e:
        raise PdfToolsError(400, str(e)) from e

    if tool in ("merge", "compress", "protect", "unlock", "to-word", "to-ppt",
                "watermark", "pagenum", "to-excel", "to-md",
                "redact", "metadata", "crop", "stamp"):
        produced = [(os.path.basename(out_path), out_path)]
    files = [{"name": name, "path": path, "size": os.path.getsize(path)}
             for name, path in produced]
    return {"ok": True, "tool": tool, "count": len(files), "files": files, **extra}
