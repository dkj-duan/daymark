"""对比引擎：任意内容先解析成规范结构，再进唯一的 diff 引擎。

- 文本：行级 LCS 对齐（difflib，关 autojunk）+ 成对变更行的字符级行内高亮
  （CJK 没有空格，"词级"就是字符级）；返回结构化 IR 供前端渲染。
- 图片：Pillow 像素差分——差异热区图（红罩标出改动像素）+ 变更占比。

diff 引擎只认 IR；加新格式 = 只写一个解析函数，不动本文件的比对逻辑。
"""
import logging
import difflib
import hashlib
import os
import re
import zipfile
import xml.etree.ElementTree as ET

log = logging.getLogger("vigil.compare")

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


def diff_text(left: str, right: str, *, ignore_ws: bool = False,
              ignore_case: bool = False) -> dict:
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

    if ignore_ws or ignore_case:
        def _norm(line: str) -> str:
            s = " ".join(line.split()) if ignore_ws else line
            return s.lower() if ignore_case else s
        cmp_l = [_norm(x) for x in ll]
        cmp_r = [_norm(x) for x in rl]
    else:
        cmp_l, cmp_r = ll, rl

    sm = difflib.SequenceMatcher(None, cmp_l, cmp_r, autojunk=False)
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


PEEK_MAX_CHARS = 200_000   # 选中即预览的单侧字符上限（完整对比不受此限）


def peek_text(path: str) -> dict:
    """选中即预览：单侧文件抽成文本给输入卡片看。

    与 diff 走同一条解析链（read_text_file，唯一实现）——预览里看到的就是
    对比将使用的文本；只截前 PEEK_MAX_CHARS 字符（收尾到行边界），避免
    整本小说灌进卡片。行数按全文报，截断与否用 truncated 标明。
    行数口径 = 编辑器行号口径：结尾换行不算新行（"a\\nb\\n" 是 2 行）。"""
    full = read_text_file(path)

    def _lines(text: str) -> int:
        if not text:
            return 0
        return text.count("\n") + (0 if text.endswith("\n") else 1)

    total_lines = _lines(full)
    text = full
    truncated = len(full) > PEEK_MAX_CHARS
    if truncated:
        cut = full[:PEEK_MAX_CHARS]
        nl = cut.rfind("\n")
        text = cut[:nl] if nl > 0 else cut
    return {
        "text": text,
        "truncated": truncated,
        "shown_lines": _lines(text),
        "total_lines": total_lines,
    }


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


def extract_xlsx_text(path: str) -> str:
    """xlsx → 行文本（标准库 diff 通道）：每表 `══ 表名 ══` + `值 | 值` 行。"""
    lines: list[str] = []
    try:
        for name, rows in xlsx_sheets(path):
            lines.append(f"══ {name} ══")
            lines.extend(" | ".join(cells) for _, cells in rows)
    except (zipfile.BadZipFile, ET.ParseError) as e:
        raise CompareError(400, f"无法解析 xlsx（损坏或加密）：{e}") from e
    if not lines:
        raise CompareError(400, "xlsx 中没有工作表")
    return "\n".join(lines)


def xlsx_sheets(path: str) -> list[tuple[str, list[tuple[int, list[str]]]]]:
    """每个工作表 → (表名, [(原始行号, [单元格文本])])。保留真实行号，
    跳过全空行；优先 openpyxl，未装/解析失败用标准库兜底（表名取自 workbook.xml）。

    公开给文件预览（file_manager.read_xlsx_preview）——表格提取全项目只此一份。"""
    try:
        import openpyxl
    except ImportError:
        openpyxl = None
    if openpyxl is not None:
        try:
            wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
            out = []
            for ws in wb.worksheets:
                rows = []
                for i, row in enumerate(ws.iter_rows(values_only=True), 1):
                    cells = ["" if v is None else str(v) for v in row]
                    while cells and cells[-1] == "":
                        cells.pop()
                    if any(c != "" for c in cells):
                        rows.append((i, cells))
                out.append((ws.title, rows))
            wb.close()
            return out
        except Exception as e:
            # 损坏/加密等：落标准库兜底
            log.debug("openpyxl 读 xlsx 失败（标准库兜底）：%s", e)
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = _xml(_zip_read(zf, "xl/sharedStrings.xml"))
            for si in root:
                shared.append("".join(t.text or "" for t in si.iter() if t.tag.endswith("}t")))
        # 工作表显示名在 workbook.xml，实际内容按 rels 映射到 worksheets/sheetN.xml
        rels: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rroot = _xml(_zip_read(zf, "xl/_rels/workbook.xml.rels"))
            for rel in rroot:
                target = (rel.get("Target") or "").lstrip("/")
                if not target.startswith("xl/"):
                    target = "xl/" + target
                rels[rel.get("Id")] = target
        wb_root = None
        if "xl/workbook.xml" in names:
            try:
                wb_root = _xml(_zip_read(zf, "xl/workbook.xml"))
            except ET.ParseError:
                wb_root = None
        sheet_files = []
        if wb_root is not None:
            for sh in wb_root.iter():
                if sh.tag.endswith("}sheet"):
                    rid = sh.get("{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id")
                    target = rels.get(rid)
                    if target and target in names:
                        sheet_files.append((sh.get("name") or target, target))
        if not sheet_files:  # 极简包：rels/workbook 缺失时按编号扫描
            sheet_files = [(f"Sheet{i + 1}", n) for i, n in enumerate(sorted(
                (n for n in names if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n)),
                key=lambda n: int(re.search(r"(\d+)", n).group(1))))]
        out = []
        for display, name in sheet_files:
            root = _xml(_zip_read(zf, name))
            rows = []
            for row in root.iter():
                if not row.tag.endswith("}row"):
                    continue
                try:
                    rnum = int(row.get("r") or 0)
                except ValueError:
                    rnum = 0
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
                        sidx = int(v.text or 0)
                        val = shared[sidx] if sidx < len(shared) else ""
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter() if x.tag.endswith("}t"))
                    elif v is not None:
                        val = v.text or ""
                    cells[col_idx] = val
                if not cells:
                    continue
                width = max(cells) + 1
                vals = [cells.get(i, "") for i in range(width)]
                while vals and vals[-1] == "":
                    vals.pop()
                if any(v != "" for v in vals):
                    rows.append((rnum, vals))
            out.append((display, rows))
        return out


def col_letter(idx0: int) -> str:
    """0 → A，1 → B …（表格列头用）。"""
    s = ""
    idx0 += 1
    while idx0:
        idx0, r = divmod(idx0 - 1, 26)
        s = chr(65 + r) + s
    return s


def diff_xlsx(left_path: str, right_path: str) -> dict:
    """表格网格对比：按工作表名配对，行用内容签名 LCS 对齐；
    对齐行逐格比较 → 变更列精确描色；整行增删单独标记。"""
    ls = xlsx_sheets(left_path)
    rs = xlsx_sheets(right_path)
    lmap, rmap = dict(ls), dict(rs)
    names = [n for n, _ in ls] + [n for n, _ in rs if n not in lmap]
    sheets = []
    stats = {"added": 0, "removed": 0, "changed": 0}

    def emit_rows(rows_out, cols, L, R, i1, i2, j1, j2):
        pairs = max(i2 - i1, j2 - j1)
        for k in range(pairs):
            a = L[i1 + k] if i1 + k < i2 else None
            b = R[j1 + k] if j1 + k < j2 else None
            if a and b:
                if a[1] == b[1]:
                    rows_out.append({"t": "eq", "nl": a[0], "nr": b[0], "l": a[1]})
                else:
                    w = max(len(a[1]), len(b[1]), 1)
                    d = [(a[1][i] if i < len(a[1]) else "")
                         != (b[1][i] if i < len(b[1]) else "") for i in range(w)]
                    rows_out.append({"t": "mod", "nl": a[0], "nr": b[0],
                                     "l": a[1], "r": b[1], "d": d})
                    stats["changed"] += 1
            elif a:
                rows_out.append({"t": "del", "nl": a[0], "l": a[1]})
                stats["removed"] += 1
            else:
                rows_out.append({"t": "add", "nr": b[0], "r": b[1]})
                stats["added"] += 1
        _ = cols

    for name in names:
        L = lmap.get(name) or []
        R = rmap.get(name) or []
        cols = max([len(c) for _, c in L + R] or [0])
        rows_out: list[dict] = []
        if not L or not R:
            for rn, cells in (R if not L else L):
                t = "add" if not L else "del"
                item = {"t": t}
                if t == "add":
                    item.update({"nr": rn, "r": cells})
                else:
                    item.update({"nl": rn, "l": cells})
                rows_out.append(item)
                if t == "add":
                    stats["added"] += 1
                else:
                    stats["removed"] += 1
        else:
            sm = difflib.SequenceMatcher(
                None, [tuple(c) for _, c in L], [tuple(c) for _, c in R],
                autojunk=False)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                emit_rows(rows_out, cols, L, R, i1, i2, j1, j2)
        sheets.append({"name": name, "cols": cols, "rows": rows_out})
    same = not (stats["added"] or stats["removed"] or stats["changed"])
    return {"type": "grid", "sheets": sheets, "stats": stats, "same": same}


def docx_blocks(path: str) -> list[tuple[str, str]]:
    """docx 正文块序列（与渲染顺序一致）：(kind, text)，kind: p / table。"""
    try:
        with zipfile.ZipFile(path) as zf:
            root = _xml(_zip_read(zf, "word/document.xml"))
    except (zipfile.BadZipFile, KeyError) as e:
        raise CompareError(400, f"无法解析 docx（文件损坏或不是有效 Word 文档）：{e}") from e
    body = root.find(f"{_W_NS}body")
    if body is None:
        raise CompareError(400, "docx 缺少正文（document.xml 无 body）")
    blocks: list[tuple[str, str]] = []

    def para_text(p) -> str:
        return "".join(t.text or "" for t in p.iter(f"{_W_NS}t"))

    def walk(el):
        for child in el:
            tag = child.tag
            if tag == f"{_W_NS}p":
                blocks.append(("p", para_text(child)))
            elif tag == f"{_W_NS}tbl":
                rows = []
                for tr in child.iter(f"{_W_NS}tr"):
                    cells = []
                    for tc in tr.findall(f"{_W_NS}tc"):
                        cells.append(" ".join(
                            para_text(p) for p in tc.iter(f"{_W_NS}p")).strip())
                    rows.append("| " + " | ".join(cells) + " |")
                blocks.append(("table", "\n".join(rows)))
            else:
                walk(child)

    walk(body)
    return blocks


def diff_docx(left_path: str, right_path: str) -> dict:
    """docx 块级对齐：给前端文档预览做改动描色（same/mod/del/add）。"""
    lb = docx_blocks(left_path)
    rb = docx_blocks(right_path)
    sm = difflib.SequenceMatcher(None, [t for _, t in lb], [t for _, t in rb],
                                 autojunk=False)
    left_items = [{"status": "same", "text": t} for _, t in lb]
    right_items = [{"status": "same", "text": t} for _, t in rb]
    stats = {"added": 0, "removed": 0, "changed": 0}
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        pairs = max(i2 - i1, j2 - j1)
        for k in range(pairs):
            a = i1 + k < i2
            b = j1 + k < j2
            if a and b:
                left_items[i1 + k]["status"] = "mod"
                right_items[j1 + k]["status"] = "mod"
                stats["changed"] += 1
            elif a:
                left_items[i1 + k]["status"] = "del"
                stats["removed"] += 1
            else:
                right_items[j1 + k]["status"] = "add"
                stats["added"] += 1
    same = not (stats["added"] or stats["removed"] or stats["changed"])
    return {"left": left_items, "right": right_items, "stats": stats, "same": same}


def pdf_pages_preview(left_path: str, right_path: str, base_dir: str) -> dict:
    """PDF 逐页渲染成位图（预览用），并给出每页文本是否一致。"""
    fitz_mod = _pdf_module()
    key = cache_key(left_path, right_path)
    out_dir = os.path.join(base_dir, key)
    os.makedirs(out_dir, exist_ok=True)
    try:
        dl = fitz_mod.open(left_path)
        dr = fitz_mod.open(right_path)
    except Exception as e:
        raise CompareError(400, f"无法打开 PDF：{e}") from e
    zoom = fitz_mod.Matrix(1.6, 1.6)
    pages = []
    for i in range(max(len(dl), len(dr))):
        a_url = b_url = None
        same = False
        tl = dl[i].get_text() if i < len(dl) else None
        tr = dr[i].get_text() if i < len(dr) else None
        if i < len(dl):
            dl[i].get_pixmap(matrix=zoom).save(
                os.path.join(out_dir, f"p{i + 1}-a.png"))
            a_url = f"/api/compare/file/{key}/p{i + 1}-a.png"
        if i < len(dr):
            dr[i].get_pixmap(matrix=zoom).save(
                os.path.join(out_dir, f"p{i + 1}-b.png"))
            b_url = f"/api/compare/file/{key}/p{i + 1}-b.png"
        if tl is not None and tr is not None:
            same = tl == tr
        pages.append({"n": i + 1, "a": a_url, "b": b_url, "same": same})
    dl.close()
    dr.close()
    return {"key": key, "pages": pages}


def _pdf_module():
    try:
        import pymupdf as fitz_mod
    except ImportError:
        try:
            import fitz as fitz_mod
        except ImportError as e:
            raise CompareError(
                400,
                "对比 PDF 需要安装 PyMuPDF：pip install pymupdf"
                "（装好后无需重启页面即可重试）") from e
    return fitz_mod


def extract_pdf_text(path: str) -> str:
    """pdf → 行文本：PyMuPDF 按页抽取（可选依赖，未装时明确引导）。"""
    fitz_mod = _pdf_module()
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




# ---------- 目录对比：先文件树对齐（快路径），差异文件再进既有 diff 通道 ----------

MAX_DIR_FILES = 50_000        # 单侧文件数上限（防误选整盘把请求拖死）
MAX_DIR_HASH_FILES = 5_000    # 大文件内容哈希的文件对上限
MAX_DIR_HASH_BYTES = 2 * 1024 ** 3   # 哈希总字节数上限（2GB 量级 IO），超出拒绝
DIR_ENTRY_LIMIT = 2_000       # 每组返回的明细条数上限，超出截断但总数精确
_HASH_CHUNK = 1024 * 1024
SMALL_HASH_MAX = 64 * 1024    # 小文件一律内容校验：同 tick 写入的不同文件可能
                              # 共享 mtime，mtime 快路径只对大文件可靠


def _scan_dir(root: str) -> dict:
    """相对路径 casefold 键 → (rel, size, mtime_ns)。os.scandir 手写栈递归：
    不跟符号链接/联接点（防环），rel 统一 '/' 分隔。"""
    files: dict = {}
    base = os.path.abspath(root)
    stack = [""]
    while stack:
        rel = stack.pop()
        cur = os.path.join(base, rel) if rel else base
        try:
            it = os.scandir(cur)
        except OSError as e:
            if not rel:   # 根目录读不动在调用方已报 400，这里兜底
                raise CompareError(400, f"无法读取目录：{e}") from e
            continue      # 子目录无权限：跳过，不算整体失败
        with it:
            for entry in it:
                try:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(f"{rel}/{entry.name}" if rel else entry.name)
                    elif entry.is_file(follow_symlinks=False):
                        st = entry.stat(follow_symlinks=False)
                        r = f"{rel}/{entry.name}" if rel else entry.name
                        files[r.casefold()] = (r, st.st_size, st.st_mtime_ns)
                except OSError:
                    continue  # 竞态删除/权限：跳过单个条目
                if len(files) > MAX_DIR_FILES:
                    raise CompareError(
                        400, f"单侧文件数超过 {MAX_DIR_FILES}，请选择更具体的子目录")
    return files


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(_HASH_CHUNK)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def diff_dirs(left_dir: str, right_dir: str) -> dict:
    """两目录对比：size+mtime 相同直接判等（不读文件）；仅 size 相同而
    mtime 不同的文件对才哈希原文，哈希预算（对数/字节数）有硬上限，
    超出部分记入 unknown 供前端提示"待确认"。三组明细各最多
    DIR_ENTRY_LIMIT 条，总数始终精确——几万文件的树也不会撑爆 JSON。
    changed 文件的逐个内容对比由前端复用 compare_text 通道完成。"""
    left_dir = os.path.abspath(os.path.expanduser(str(left_dir or "").strip().strip('"')))
    right_dir = os.path.abspath(os.path.expanduser(str(right_dir or "").strip().strip('"')))
    if not os.path.isdir(left_dir):
        raise CompareError(400, f"目录不存在：{left_dir}")
    if not os.path.isdir(right_dir):
        raise CompareError(400, f"目录不存在：{right_dir}")
    if os.path.normcase(left_dir) == os.path.normcase(right_dir):
        raise CompareError(400, "两个目录是同一个路径，无需对比")

    import time
    t0 = time.perf_counter()
    left = _scan_dir(left_dir)
    right = _scan_dir(right_dir)

    changed: list[dict] = []
    left_only: list[dict] = []
    right_only: list[dict] = []
    same_count = 0
    changed_total = 0
    left_only_total = 0
    right_only_total = 0
    unknown_count = 0        # 超出哈希预算、无法定同异的文件对
    to_hash: list[tuple[str, int, int]] = []   # (lrel, lsize, rrel)

    for key, (lrel, lsize, lmtime) in left.items():
        r = right.get(key)
        if r is None:
            left_only_total += 1
            if len(left_only) < DIR_ENTRY_LIMIT:
                left_only.append({"rel": lrel, "size": lsize})
            continue
        rrel, rsize, rmtime = r
        if lsize != rsize:
            changed_total += 1
            if len(changed) < DIR_ENTRY_LIMIT:
                changed.append({"rel": lrel, "how": "size",
                                "size_l": lsize, "size_r": rsize})
        elif lsize > SMALL_HASH_MAX and lmtime == rmtime:
            same_count += 1       # 大文件 mtime 未动：不读内容直接判等
        else:
            to_hash.append((lrel, lsize, rrel))
    for key, (rrel, rsize, _rmtime) in right.items():
        if key not in left:
            right_only_total += 1
            if len(right_only) < DIR_ENTRY_LIMIT:
                right_only.append({"rel": rrel, "size": rsize})

    hashed = 0
    hash_bytes = 0
    big_hashed = 0
    for lrel, lsize, rrel in to_hash:
        small = lsize <= SMALL_HASH_MAX
        # 小文件哈希极廉价，只受总字节约束；大文件另受"对数"预算约束
        if hash_bytes > MAX_DIR_HASH_BYTES                 or (not small and big_hashed >= MAX_DIR_HASH_FILES):
            unknown_count += 1
            continue
        try:
            if _file_sha256(os.path.join(left_dir, lrel)) \
                    == _file_sha256(os.path.join(right_dir, rrel)):
                same_count += 1
            else:
                changed_total += 1
                if len(changed) < DIR_ENTRY_LIMIT:
                    changed.append({"rel": lrel, "how": "content",
                                    "size_l": lsize, "size_r": rsize})
        except OSError:
            # 一侧读不动（权限/竞态删除）：按"内容不同"报，不让整次对比失败
            changed_total += 1
            if len(changed) < DIR_ENTRY_LIMIT:
                changed.append({"rel": lrel, "how": "content",
                                "size_l": lsize, "size_r": rsize})
        hashed += 1
        if not small:
            big_hashed += 1
        hash_bytes += lsize * 2

    key = lambda r: r["rel"].casefold()  # noqa: E731
    stats = {
        "left_files": len(left),
        "right_files": len(right),
        "same": same_count,
        "changed_total": changed_total,
        "left_only_total": left_only_total,
        "right_only_total": right_only_total,
        "hash_compared": hashed,
        "hash_unknown": unknown_count,
        "ms": int((time.perf_counter() - t0) * 1000),
    }
    return {
        "type": "dir",
        "left": left_dir,
        "right": right_dir,
        "stats": stats,
        "changed": sorted(changed, key=key),
        "left_only": sorted(left_only, key=key),
        "right_only": sorted(right_only, key=key),
        "truncated": {
            "changed": changed_total > len(changed),
            "left_only": left_only_total > len(left_only),
            "right_only": right_only_total > len(right_only),
        },
    }
