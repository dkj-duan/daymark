"""对比引擎：任意内容先解析成规范结构，再进唯一的 diff 引擎。

- 文本：行级 LCS 对齐（difflib，关 autojunk）+ 成对变更行的字符级行内高亮
  （CJK 没有空格，"词级"就是字符级）；返回结构化 IR 供前端渲染。
- 图片：Pillow 像素差分——差异热区图（红罩标出改动像素）+ 变更占比。

diff 引擎只认 IR；加新格式 = 只写一个解析函数，不动本文件的比对逻辑。
"""
import difflib
import hashlib
import os
import re
import zipfile
import xml.etree.ElementTree as ET

MAX_TEXT_CHARS = 2_000_000     # 单侧字符上限（约一本小说）
MAX_TEXT_LINES = 50_000        # 单侧行数上限
MAX_INLINE_CHARS = 300         # 超过此长度的行不做行内高亮（性能与可读性）
DIFF_PIXEL_THRESHOLD = 24      # 灰度差超过该值才算"变化"（抗压缩噪声）

# 文本类可解析扩展名（含 OOXML；各自走 extract_* 抽成行文本再进 diff）
DOC_EXTS = {
    ".txt", ".md", ".log", ".json", ".xml", ".csv", ".yml", ".yaml", ".ini",
    ".html", ".htm", ".css", ".js", ".py", ".ts", ".jsx", ".tsx", ".java",
    ".c", ".cpp", ".h", ".go", ".rs", ".sql", ".sh", ".bat", ".toml",
    ".docx", ".xlsx", ".pptx", ".pdf",
}


class CompareError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _char_segments(a: str, b: str):
    """成对两行的字符级差异 → (a_segs, b_segs)，seg = [text, kind]，kind: eq/add/del。
    任一行过长返回 (None, None)，前端整行标色。"""
    if len(a) > MAX_INLINE_CHARS or len(b) > MAX_INLINE_CHARS:
        return None, None
    sm = difflib.SequenceMatcher(None, list(a), list(b), autojunk=False)
    a_segs, b_segs = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        at, bt = a[i1:i2], b[j1:j2]
        if tag == "equal":
            if at:
                a_segs.append([at, "eq"])
                b_segs.append([bt, "eq"])
        else:
            if at:
                a_segs.append([at, "del"])
            if bt:
                b_segs.append([bt, "add"])
    return a_segs or None, b_segs or None


def diff_text(left: str, right: str) -> dict:
    """两段文本 → 渲染 IR。

    blocks[].type:
      equal   左右逐行相同（长块前端可折叠）
      delete  左有右无；insert 右有左无
      replace 成对变更：行内带字符级 segs（[text, kind]），多出的行退化为纯删/纯增
    """
    if len(left) > MAX_TEXT_CHARS or len(right) > MAX_TEXT_CHARS:
        raise CompareError(400, "文本过大（单侧超过 200 万字符）")
    ll, rl = left.splitlines(), right.splitlines()
    if len(ll) > MAX_TEXT_LINES or len(rl) > MAX_TEXT_LINES:
        raise CompareError(400, f"文本过大（单侧超过 {MAX_TEXT_LINES} 行）")

    sm = difflib.SequenceMatcher(None, ll, rl, autojunk=False)
    blocks: list[dict] = []
    stats = {"added": 0, "removed": 0, "changed": 0}
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            blocks.append({
                "type": "equal",
                "left": [[i + 1, ll[i]] for i in range(i1, i2)],
                "right": [[j + 1, rl[j]] for j in range(j1, j2)],
            })
        elif tag == "delete":
            blocks.append({"type": "delete",
                           "left": [[i + 1, ll[i]] for i in range(i1, i2)]})
            stats["removed"] += i2 - i1
        elif tag == "insert":
            blocks.append({"type": "insert",
                           "right": [[j + 1, rl[j]] for j in range(j1, j2)]})
            stats["added"] += j2 - j1
        else:  # replace
            left_rows, right_rows = [], []
            for k in range(max(i2 - i1, j2 - j1)):
                a = ll[i1 + k] if i1 + k < i2 else None
                b = rl[j1 + k] if j1 + k < j2 else None
                if a is not None and b is not None:
                    sa, sb = _char_segments(a, b)
                    left_rows.append([i1 + k + 1, a, sa])
                    right_rows.append([j1 + k + 1, b, sb])
                    stats["changed"] += 1
                elif a is not None:
                    left_rows.append([i1 + k + 1, a, None])
                    stats["removed"] += 1
                else:
                    right_rows.append([j1 + k + 1, b, None])
                    stats["added"] += 1
            blocks.append({"type": "replace", "left": left_rows, "right": right_rows})

    same = not (stats["added"] or stats["removed"] or stats["changed"])
    return {"type": "text", "blocks": blocks, "stats": stats, "same": same}


def read_text_file(path: str) -> str:
    """读本地文本文件：按扩展名分发到格式解析器；纯文本 utf-8-sig → utf-8
    → gbk 逐级尝试（中文环境常见的 GBK 导出文件也能直接比）。"""
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        return extract_docx_text(path)
    if ext == ".pptx":
        return extract_pptx_text(path)
    if ext == ".xlsx":
        return extract_xlsx_text(path)
    if ext == ".pdf":
        return extract_pdf_text(path)
    if ext and ext not in DOC_EXTS:
        raise CompareError(400, f"暂不支持对比 {ext} 文件（支持文本/图片/docx/xlsx/pptx/pdf）")
    try:
        size = os.path.getsize(path)
    except OSError as e:
        raise CompareError(400, f"文件不存在：{path}") from e
    if size > 16 * 1024 * 1024:
        raise CompareError(400, "文本文件超过 16MB，不支持对比")
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


# ---------- OOXML 解析（纯标准库：zipfile + ElementTree，零新依赖） ----------

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_A_NS = "{http://schemas.openxmlformats.org/drawingml/2006/main}"


def _zip_read(zf: zipfile.ZipFile, name: str) -> bytes:
    return zf.read(name)


def _xml(xml_bytes: bytes):
    return ET.fromstring(xml_bytes)


def extract_docx_text(path: str) -> str:
    """docx → 行文本：段落逐行；表格按 `行内单元格 | 单元格` 抽成行。"""
    try:
        with zipfile.ZipFile(path) as zf:
            root = _xml(_zip_read(zf, "word/document.xml"))
    except (zipfile.BadZipFile, KeyError) as e:
        raise CompareError(400, f"无法解析 docx（文件损坏或不是有效 Word 文档）：{e}") from e
    body = root.find(f"{_W_NS}body")
    if body is None:
        raise CompareError(400, "docx 缺少正文（document.xml 无 body）")
    lines: list[str] = []

    def para_text(p) -> str:
        return "".join(t.text or "" for t in p.iter(f"{_W_NS}t"))

    def walk(el):
        for child in el:
            tag = child.tag
            if tag == f"{_W_NS}p":
                lines.append(para_text(child))
            elif tag == f"{_W_NS}tbl":
                for tr in child.iter(f"{_W_NS}tr"):
                    cells = []
                    for tc in tr.findall(f"{_W_NS}tc"):
                        cells.append(" ".join(
                            para_text(p) for p in tc.iter(f"{_W_NS}p")).strip())
                    lines.append("| " + " | ".join(cells) + " |")
            else:
                walk(child)

    walk(body)
    return "\n".join(lines)


def extract_pptx_text(path: str) -> str:
    """pptx → 行文本：按页分节，抽出每页文本框内容。"""
    try:
        with zipfile.ZipFile(path) as zf:
            slide_names = sorted(
                (n for n in zf.namelist()
                 if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                key=lambda n: int(re.search(r"(\d+)", n).group(1)))
            if not slide_names:
                raise CompareError(400, "pptx 中没有幻灯片页")
            lines: list[str] = []
            for idx, name in enumerate(slide_names, 1):
                lines.append(f"══ 第 {idx} 页 ══")
                root = _xml(_zip_read(zf, name))
                for t in root.iter(f"{_A_NS}t"):
                    if t.text and t.text.strip():
                        lines.append(t.text)
            return "\n".join(lines)
    except zipfile.BadZipFile as e:
        raise CompareError(400, f"无法解析 pptx（不是有效文件）：{e}") from e


def _xlsx_cells_stdlib(path: str) -> list[tuple[str, list[list[str]]]]:
    """标准库解析 xlsx：sharedStrings + 每个 sheet 的行列。"""
    import html
    with zipfile.ZipFile(path) as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = _xml(_zip_read(zf, "xl/sharedStrings.xml"))
            for si in root:
                shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
        sheet_names = sorted(
            (n for n in zf.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
            key=lambda n: int(re.search(r"(\d+)", n).group(1)))
        sheets = []
        for name in sheet_names:
            root = _xml(_zip_read(zf, name))
            grid: list[list[str]] = []
            for row in root.iter():
                if not row.tag.endswith("}row"):
                    continue
                cells: dict[int, str] = {}
                for c in row:
                    if not c.tag.endswith("}c"):
                        continue
                    ref = c.get("r") or ""
                    col = re.match(r"[A-Z]+", ref).group(0) if ref else ""
                    col_idx = 0
                    for ch in col:
                        col_idx = col_idx * 26 + (ord(ch) - 64)
                    col_idx = max(0, col_idx - 1)
                    t = c.get("t")
                    val = ""
                    v = c.find("{http://schemas.openxmlformats.org/spreadsheetml/2006/main}v")
                    if t == "s" and v is not None:
                        idx = int(v.text or 0)
                        val = shared[idx] if idx < len(shared) else ""
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter()
                                      if x.tag.endswith("}t"))
                    elif v is not None:
                        val = v.text or ""
                    cells[col_idx] = html.unescape(val)
                if cells:
                    width = max(cells) + 1
                    grid.append([cells.get(i, "") for i in range(width)])
            sheets.append((name, grid))
        return sheets


def extract_xlsx_text(path: str) -> str:
    """xlsx → 行文本：优先 openpyxl（值+公式标记），无则标准库兜底。
    单元格行按 `值 | 值 | 值` 串联，进 diff 后即得"哪行哪格"变了。"""
    lines: list[str] = []
    try:
        import openpyxl  # noqa: F401
        has_openpyxl = True
    except ImportError:
        has_openpyxl = False

    if has_openpyxl:
        try:
            import openpyxl
            wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
            for ws in wb.worksheets:
                lines.append(f"══ 工作表：{ws.title} ══")
                for row in ws.iter_rows(values_only=True):
                    if any(v is not None and str(v) != "" for v in row):
                        lines.append(" | ".join("" if v is None else str(v) for v in row))
            wb.close()
            if lines:
                return "\n".join(lines)
        except Exception:
            lines = []  # openpyxl 失败（损坏/加密）→ 落到标准库兜底

    try:
        sheets = _xlsx_cells_stdlib(path)
    except (zipfile.BadZipFile, ET.ParseError) as e:
        raise CompareError(400, f"无法解析 xlsx（损坏或加密）：{e}") from e
    if not sheets:
        raise CompareError(400, "xlsx 中没有工作表")
    for name, grid in sheets:
        lines.append(f"══ {name} ══")
        for row in grid:
            if any(c != "" for c in row):
                lines.append(" | ".join(row))
    return "\n".join(lines)


def extract_pdf_text(path: str) -> str:
    """pdf → 行文本：PyMuPDF 按页抽取（可选依赖，未装时明确引导）。"""
    try:  # 新版包名 pymupdf；旧版/兼容别名 fitz
        import pymupdf as fitz_mod
    except ImportError:
        try:
            import fitz as fitz_mod
        except ImportError as e:
            raise CompareError(
                400,
                "对比 PDF 需要安装 PyMuPDF：pip install pymupdf"
                "（装好后无需重启页面即可重试）") from e
    try:
        doc = fitz_mod.open(path)
    except Exception as e:
        raise CompareError(400, f"无法打开 PDF：{e}") from e
    lines: list[str] = []
    for i, page in enumerate(doc, 1):
        lines.append(f"══ 第 {i} 页 ══")
        text = page.get_text("text") or ""
        lines.extend(text.splitlines())
    doc.close()
    return "\n".join(lines)


def cache_key(*paths: str) -> str:
    """对比缓存键：两个文件的路径+大小+修改时间指纹。"""
    parts = []
    for p in paths:
        try:
            st = os.stat(p)
            parts.append(f"{os.path.abspath(p)}|{st.st_size}|{st.st_mtime}")
        except OSError:
            parts.append(f"{os.path.abspath(p)}|?")
    return hashlib.sha1("|".join(parts).encode("utf-8", "replace")).hexdigest()[:16]


def diff_images(left_path: str, right_path: str, base_dir: str) -> dict:
    """图片像素对比：差异热区图（红罩标出变化像素）落盘到
    <base_dir>/<两文件指纹>/diff.png，返回的 diff_url 与之一一对应。
    需要 Pillow（桌面端已随装）。"""
    try:
        from PIL import Image, ImageChops
    except ImportError as e:
        raise CompareError(
            503, "图片对比需要 Pillow：pip install -r requirements-desktop.txt") from e

    try:
        a = Image.open(left_path)
        b = Image.open(right_path)
        a.load()
        b.load()
    except Exception as e:
        raise CompareError(400, f"图片无法读取：{e}") from e

    key = cache_key(left_path, right_path)
    same_size = a.size == b.size
    identical = False
    changed_ratio = None
    diff_url = None
    if same_size:
        ra, rb = a.convert("RGB"), b.convert("RGB")
        d = ImageChops.difference(ra, rb).convert("L")
        if d.getbbox() is None:
            identical = True
        else:
            mask = d.point(lambda v: 255 if v > DIFF_PIXEL_THRESHOLD else 0)
            hist = mask.histogram()
            total = ra.size[0] * ra.size[1]
            changed_ratio = round(hist[255] / total, 4) if total else 0.0
            overlay = Image.new("RGBA", ra.size, (239, 68, 68, 120))
            blank = Image.new("RGBA", ra.size, (0, 0, 0, 0))
            heat = Image.composite(overlay, blank, mask)
            out = Image.alpha_composite(ra.convert("RGBA"), heat).convert("RGB")
            out_dir = os.path.join(base_dir, key)
            os.makedirs(out_dir, exist_ok=True)
            out.save(os.path.join(out_dir, "diff.png"))
            diff_url = f"/api/compare/file/{key}/diff.png"

    return {
        "same_size": same_size,
        "size_a": list(a.size),
        "size_b": list(b.size),
        "identical": identical,
        "changed_ratio": changed_ratio,
        "diff_url": diff_url,
    }
