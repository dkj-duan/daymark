"""PDF 工具集：合并 / 拆分 / 压缩 / 转图片 / 提取文字 / 加密解密 / 页级编辑 / 图片转 PDF。

PyMuPDF 是可选依赖（对比页 PDF 通道共用）：缺失时抛带安装提示的 4xx，
不影响主路径；装好后无需重启，下次调用按需 import 即可。

输入一律是本机路径（桌面端原生对话框 / 拖放上传换路径）。
处理与保存分离（对齐图片 AI / 音频工具）：本模块只负责把产物写进
调用方（API 层）指定的临时目录并返回文件清单；"保存"由 API 的
save 端点复制进数据目录。绝不把产物 base64 塞进 JSON——单文件上限
500MB，base64 会把内存打爆（重估修掉的缺陷）。

进度统一口径：progress(frac) frac ∈ 0..1，长任务（合并/拆分/转图片/
图片转 PDF）按处理单位上报；短任务不上报。
"""
from __future__ import annotations

import os
import re

MAX_FILES = 30                # 合并/转图片单次最多 30 个文件
MAX_SINGLE_MB = 500           # 单 PDF 体积上限
MAX_IMAGE_MB = 100            # 单图片体积上限
MAX_PAGES_OUT = 1000          # 转图片/页级编辑单次最多页数
MAX_TEXT_CHARS = 2_000_000    # 提取文字总量上限（超过提示分段提取）
ROTATIONS = (0, 90, 180, 270)

TOOLS = ("merge", "split", "compress", "to-images", "text", "protect", "unlock",
         "pages", "images", "to-word", "to-ppt")
IMAGE_FORMATS = ("png", "jpg")
# 图片转 PDF 接受的输入（webp 依赖 Pillow 兜底转 PNG）
IMAGE_INPUT_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp")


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


def _parse_pages(spec: str, page_count: int) -> list[int]:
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


# ---------- 各工具实现（输入已校验的路径，写入 out_dir） ----------

def _do_merge(doc_paths: list[str], out_path: str, progress=None) -> None:
    out = _fitz().open()
    try:
        n = len(doc_paths)
        for i, p in enumerate(doc_paths):
            with _open(p) as src:
                out.insert_pdf(src)
            if progress:
                progress((i + 1) / n)
        out.save(out_path, garbage=4, deflate=True)
    finally:
        out.close()


def _do_split(src: str, options: dict, out_dir: str,
              progress=None) -> list[tuple[str, str]]:
    """mode=range 按页码区间抽出一份；mode=each 每页一份。返回落盘文件列表。"""
    with _open(src) as doc:
        n = doc.page_count
        mode = str(options.get("mode") or "range")
        stem = _out_stem(src)
        files: list[tuple[str, str]] = []
        if mode == "each":
            if n > MAX_PAGES_OUT:
                raise PdfToolsError(400, f"该文件 {n} 页，超过单次 {MAX_PAGES_OUT} 页上限")
            for pno in range(n):
                one = _fitz().open()
                one.insert_pdf(doc, from_page=pno, to_page=pno)
                name = f"{stem}-第{pno + 1}页.pdf"
                path = os.path.join(out_dir, name)
                one.save(path, garbage=4, deflate=True)
                one.close()
                files.append((name, path))
                if progress:
                    progress((pno + 1) / n)
            return files
        pages = _parse_pages(options.get("ranges"), n)
        one = _fitz().open()
        one.insert_pdf(doc, from_page=pages[0], to_page=pages[0])
        for pno in pages[1:]:
            one.insert_pdf(doc, from_page=pno, to_page=pno)
        # 页码连续才叫「第x-y页」，否则列出首尾
        name = (f"{stem}-第{pages[0] + 1}-{pages[-1] + 1}页.pdf"
                if pages == list(range(pages[0], pages[-1] + 1))
                else f"{stem}-抽取{len(pages)}页.pdf")
        path = os.path.join(out_dir, name)
        one.save(path, garbage=4, deflate=True)
        one.close()
        files.append((name, path))
        if progress:
            progress(1.0)
        return files


def _do_compress(src: str, out_path: str) -> tuple[int, int]:
    with _open(src) as doc:
        before = os.path.getsize(src)
        doc.save(out_path, garbage=4, deflate=True, clean=True)
    return before, os.path.getsize(out_path)


def _do_to_images(src: str, options: dict, out_dir: str,
                  progress=None) -> list[tuple[str, str]]:
    """逐页渲染为图片文件（先落盘，不整本驻留内存）。返回落盘文件列表。"""
    fitz = _fitz()
    dpi = _dpi_of(options)
    fmt = str(options.get("format") or "png").lower().lstrip(".")
    if fmt not in IMAGE_FORMATS:
        raise PdfToolsError(400, f"图片格式必须是 {'/'.join(IMAGE_FORMATS)}")
    with _open(src) as doc:
        pages = _parse_pages(options.get("ranges"), doc.page_count)
        if len(pages) > MAX_PAGES_OUT:
            raise PdfToolsError(400, f"选中 {len(pages)} 页，超过单次 {MAX_PAGES_OUT} 页上限")
        zoom = fitz.Matrix(dpi / 72, dpi / 72)
        stem = _out_stem(src)
        files: list[tuple[str, str]] = []
        for i, pno in enumerate(pages):
            pix = doc.load_page(pno).get_pixmap(matrix=zoom)
            name = f"{stem}-第{pno + 1:04d}页.{fmt}"
            path = os.path.join(out_dir, name)
            pix.save(path)
            files.append((name, path))
            if progress:
                progress((i + 1) / len(pages))
        return files


def _do_text(src: str, options: dict) -> dict:
    with _open(src) as doc:
        pages = _parse_pages(options.get("ranges"), doc.page_count)
        out_pages = []
        total = 0
        for pno in pages:
            text = doc.load_page(pno).get_text("text").strip()
            total += len(text)
            if total > MAX_TEXT_CHARS:
                raise PdfToolsError(400,
                                    f"文字总量超过 {MAX_TEXT_CHARS // 10000} 万字符，请分页段提取")
            out_pages.append({"page": pno + 1, "text": text})
    return {"pages": out_pages, "count": len(out_pages),
            "chars": total, "name": os.path.basename(src)}


def _parse_page_spec(raw, page_count: int) -> list[tuple[int, int]]:
    """页级编辑规格：[{page, rotate}] → [(0-based 页号, 附加旋转)]。

    删除 = 该页不在列表里；重排 = 列表顺序；旋转 = 在原显示方向上叠加。
    """
    if not isinstance(raw, list) or not raw:
        raise PdfToolsError(400, "页面规格无效：请至少保留一页")
    if len(raw) > MAX_PAGES_OUT:
        raise PdfToolsError(400, f"页面数超过 {MAX_PAGES_OUT} 上限")
    out: list[tuple[int, int]] = []
    for i, entry in enumerate(raw):
        if not isinstance(entry, dict):
            raise PdfToolsError(400, f"第 {i + 1} 项页面规格无效")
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
        out.append((pno, rot))
    return out


def _do_pages(src: str, options: dict, out_dir: str) -> list[tuple[str, str]]:
    """页级编辑：按规格重排/删除/旋转页面，输出新 PDF。"""
    with _open(src) as doc:
        spec = _parse_page_spec(options.get("pages"), doc.page_count)
        out = _fitz().open()
        try:
            for pno, rot in spec:
                out.insert_pdf(doc, from_page=pno, to_page=pno)
                if rot:
                    page = out[out.page_count - 1]
                    # 缩略图按原显示方向渲染，用户旋转是叠加在显示方向上
                    page.set_rotation((doc[pno].rotation + rot) % 360)
            name = f"{_out_stem(src)}-页面.pdf"
            path = os.path.join(out_dir, name)
            out.save(path, garbage=4, deflate=True)
        finally:
            out.close()
        return [(name, path)]


def _image_bytes_for_pdf(path: str) -> tuple[bytes, int, int]:
    """读图片 → (可直接内嵌的字节, 宽px, 高px)。

    JPEG/PNG 原字节直嵌（不再重编码，保画质）；其余格式（BMP/GIF/TIFF/
    WEBP）经 Pillow 转成 PNG 再嵌——MuPDF 不认 webp，Pillow 桌面端必装。"""
    with open(path, "rb") as f:
        raw = f.read()
    head = raw[:4]
    is_jpeg = head.startswith(b"\xff\xd8")
    is_png = head.startswith(b"\x89PNG")
    if is_jpeg or is_png:
        fmt = "jpg" if is_jpeg else "png"
    else:
        try:
            from PIL import Image
            import io as _io
            img = Image.open(_io.BytesIO(raw))
            img.load()
            buf = _io.BytesIO()
            img.save(buf, format="PNG")
            raw, fmt = buf.getvalue(), "png"
        except ImportError as e:
            raise PdfToolsError(400,
                                f"该格式（{os.path.splitext(path)[1]}）需要 Pillow 转码："
                                "pip install pillow") from e
        except OSError as e:
            raise PdfToolsError(400, f"图片无法识别：{os.path.basename(path)}") from e
    # 尺寸：JPEG/PNG 直接从字节解析（Pillow 也在，但省一次解码）
    try:
        from PIL import Image
        import io as _io
        with Image.open(_io.BytesIO(raw)) as img:
            w, h = img.size
    except Exception as e:  # noqa: BLE001
        raise PdfToolsError(400, f"图片无法识别：{os.path.basename(path)}") from e
    return raw, w, h


def _do_images_to_pdf(image_paths: list[str], options: dict, out_path: str,
                      progress=None) -> None:
    """图片合成为 PDF：每图一页，页尺寸 = 像素 / DPI（默认 150，可调）。"""
    fitz = _fitz()
    dpi = _dpi_of(options)
    doc = fitz.open()
    try:
        n = len(image_paths)
        for i, p in enumerate(image_paths):
            raw, w, h = _image_bytes_for_pdf(p)
            page = doc.new_page(width=w * 72 / dpi, height=h * 72 / dpi)
            page.insert_image(page.rect, stream=raw)
            if progress:
                progress((i + 1) / n)
        doc.save(out_path, deflate=True)
    finally:
        doc.close()


def _perm_flags(fitz, allow_print: bool, allow_copy: bool) -> int:
    """权限位：始终保留无障碍访问，修改类权限一律不授予。"""
    flags = getattr(fitz, "PDF_PERM_ACCESSIBILITY", 0)
    if allow_print:
        flags |= getattr(fitz, "PDF_PERM_PRINT", 0) | getattr(fitz, "PDF_PERM_PRINT_HQ", 0)
    if allow_copy:
        flags |= getattr(fitz, "PDF_PERM_COPY", 0)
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
                options.get("allow_copy", True) is not False),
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


def _require(module: str, install_name: str, feature: str):
    try:
        return __import__(module)
    except ImportError as e:
        raise PdfToolsError(
            400, f"{feature}需要 {install_name} 组件：点「一键安装」"
                 f"或 pip install {install_name}") from e


def _do_to_word(src: str, out_path: str) -> int:
    """PDF → 可编辑 Word（pdf2docx，基于 PyMuPDF 解析文本与版面）。
    扫描件无文字层无法转出内容——如需 OCR 请先走截图 OCR / 其它工具。"""
    if not word_available():
        raise PdfToolsError(
            400, "转 Word需要 pdf2docx 组件：点「一键安装」或 pip install pdf2docx")
    from pdf2docx import Converter
    cv = Converter(src)
    try:
        cv.convert(out_path)
    finally:
        cv.close()
    return _page_count(src)


def _do_to_ppt(src: str, out_path: str, options: dict, progress=None) -> int:
    """PDF → PPTX：每页高清渲染为整页位图插入幻灯片（轻量离线方案里
    保真度最高——文字转 PPT 的版面还原度在无商用引擎时不可用）。"""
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
    try:
        prs = Presentation()
        page0 = doc[0]
        # 幻灯片尺寸取首页（英寸），整份保持 PDF 页面纵横比
        prs.slide_width = Emu(int(page0.rect.width / 72 * EMU_PER_IN))
        prs.slide_height = Emu(int(page0.rect.height / 72 * EMU_PER_IN))
        blank = prs.slide_layouts[6]
        tmp_png = out_path + ".pg.png"
        for i, page in enumerate(doc):
            pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            pix.save(tmp_png)
            slide = prs.slides.add_slide(blank)
            slide.shapes.add_picture(tmp_png, 0, 0,
                                     width=prs.slide_width,
                                     height=prs.slide_height)
            os.remove(tmp_png)
            if progress:
                progress((i + 1) / max(1, len(doc)))
        prs.save(out_path)
        return len(doc)
    finally:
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
    """入口：校验 → 处理 → 把产物写进 out_dir（API 层管理的临时目录）。

    返回 API JSON 可序列化 dict：files=[{name, path, size}] + 工具统计。
    text 工具无产物文件，直接返回 pages/chars。"""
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
        res = _do_text(paths[0], options)
        return {"ok": True, "tool": tool, **res}

    stem = _out_stem(paths[0])
    extra: dict = {}
    if tool == "merge":
        out_path = os.path.join(out_dir, f"{stem}-合并.pdf")
        _do_merge(paths, out_path, progress=progress)
        extra = {"pages": sum(_page_count(p) for p in paths)}
    elif tool == "split":
        produced = _do_split(paths[0], options, out_dir, progress=progress)
    elif tool == "compress":
        out_path = os.path.join(out_dir, f"{stem}-压缩.pdf")
        before, after = _do_compress(paths[0], out_path)
        extra = {"before": before, "after": after,
                 "ratio": round((1 - after / before) * 100, 1) if before else 0}
    elif tool == "to-images":
        produced = _do_to_images(paths[0], options, out_dir, progress=progress)
    elif tool == "pages":
        produced = _do_pages(paths[0], options, out_dir)
    elif tool == "protect":
        out_path = os.path.join(out_dir, f"{stem}-加密.pdf")
        _do_protect(paths[0], options, out_path)
    elif tool == "unlock":
        out_path = os.path.join(out_dir, f"{stem}-解密.pdf")
        _do_unlock(paths[0], options, out_path)
    elif tool == "to-word":
        out_path = os.path.join(out_dir, f"{stem}.docx")
        extra = {"pages": _do_to_word(paths[0], out_path)}
    elif tool == "to-ppt":
        out_path = os.path.join(out_dir, f"{stem}.pptx")
        extra = {"pages": _do_to_ppt(paths[0], out_path, options, progress=progress)}

    if tool in ("merge", "compress", "protect", "unlock", "to-word", "to-ppt"):
        produced = [(os.path.basename(out_path), out_path)]
    files = [{"name": name, "path": path, "size": os.path.getsize(path)}
             for name, path in produced]
    return {"ok": True, "tool": tool, "count": len(files), "files": files, **extra}
