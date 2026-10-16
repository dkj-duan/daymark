"""文件管理工具的业务层：目录浏览、文件操作与预览读取。

职责：文件系统只读浏览（驱动器 / 目录 / 预览数据）与写操作（新建 / 改名 /
复制 / 移动 / 回收站删除），外加「用默认程序打开」壳动作。不含 HTTP、会话
放行名单与 UI 逻辑（分别在 vigil/api/files.py / vigil/web_streams.py / 前端）。

依赖方向：api/files.py、web_streams.py → tools/file_manager.py → 标准库。
可选依赖：PyMuPDF（PDF 页渲染，装载与安装提示复用 tools/pdf_tools._fitz）；
Office 文本提取复用 tools/compare.py 的纯标准库 OOXML 解析，零新依赖。

安全口径：
- 写操作先过 refuse_reason()（盘根 / 系统目录 / 回收站这些结构拒写区，
  规则只加不松）；凭据区与日迹数据目录根的拦截由 API 层组合（写路径只有
  api/files.py 一个入口，两层合起来才是完整闸门）。
- 删除默认走回收站（SHFileOperationW + FOF_ALLOWUNDO，可还原）；网络位置
  等无法回收的目标先整单拦下让人确认，永久删除必须显式二次确认。
- 复制 / 移动 / 改名遇重名自动加「 (2)」后缀，绝不覆盖任何现有文件。
"""
import logging
import os
import re
import shutil
import time
import zipfile
import xml.etree.ElementTree as ET

log = logging.getLogger("vigil.files")

MAX_LIST_ENTRIES = 5000            # 单目录返回条数上限（超出截断并报告）
TEXT_MAX_BYTES = 512 * 1024        # 文本预览读取上限（读前 512KB，不整读大日志）
OFFICE_MAX_BYTES = 20 * 1024 * 1024    # Office 文本提取的源文件大小上限
OFFICE_PREVIEW_MAX_CHARS = 200_000     # Office 提取结果字符上限
ZIP_ENTRY_MAX = 2000               # zip 清单条数上限

# 文件属性位（st_file_attributes）
_ATTR_HIDDEN = 0x2
_ATTR_SYSTEM = 0x4


class FileManagerError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ---------- 名称与路径校验 ----------

_INVALID_NAME_CHARS = frozenset('<>:"/\\|?*')
_RESERVED_NAMES = frozenset(
    ["con", "prn", "aux", "nul"]
    + [f"com{i}" for i in range(1, 10)]
    + [f"lpt{i}" for i in range(1, 10)])


def clean_path(raw) -> str:
    """用户给的路径 → 规范化绝对路径；相对路径直接拒绝（服务端 cwd 不可预期）。"""
    text = str(raw or "").strip().strip('"')
    if not text:
        raise FileManagerError(400, "缺少路径")
    full = os.path.abspath(os.path.expanduser(text))
    if not os.path.isabs(os.path.expanduser(text)):
        raise FileManagerError(400, "请输入完整路径（如 D:\\下载）")
    return full


def resolve_dir(path) -> str:
    full = clean_path(path)
    if not os.path.isdir(full):
        raise FileManagerError(404, f"目录不存在：{full}")
    return full


def resolve_file(path) -> str:
    full = clean_path(path)
    if not os.path.isfile(full):
        raise FileManagerError(404, f"文件不存在：{full}")
    return full


def validate_name(name: str) -> str:
    """校验将要创建 / 改名出的单段名称，通过则返回去空白后的名字。"""
    clean = str(name or "").strip()
    if not clean:
        raise FileManagerError(400, "名称不能为空")
    if clean in (".", "..") or any(ch in _INVALID_NAME_CHARS for ch in clean) \
            or any(ord(ch) < 32 for ch in clean):
        raise FileManagerError(400, '名称不能包含 \\ / : * ? " < > | 等字符')
    if clean.endswith((".", " ")):
        raise FileManagerError(400, "名称不能以点或空格结尾")
    if len(clean) > 255:
        raise FileManagerError(400, "名称过长（最多 255 个字符）")
    if clean.split(".")[0].lower() in _RESERVED_NAMES:
        raise FileManagerError(400, f"「{clean}」是系统保留名称")
    return clean


# ---------- 结构拒写区 ----------

# 盘根一级目录：按「相对盘符的第一段」匹配（C:\Windows 拦、C:\WindowsOld 不误伤）
_SYSTEM_ROOT_DIRS = frozenset(
    ("windows", "program files", "program files (x86)", "programdata", "recovery"))
# 任意层级出现即拦（每个卷根都有，出现在别处也几乎不可能是用户数据）
_SYSTEM_ANY_DIRS = frozenset(("$recycle.bin", "system volume information"))


def refuse_reason(path) -> str:
    """结构拒写区：命中返回中文原因，可写返回空串。规则只加不松。"""
    try:
        full = clean_path(path)
    except FileManagerError:
        return ""   # 路径本身不合法交给后续校验报具体错
    tail = os.path.splitdrive(full)[1]
    dirs = [seg.lower() for seg in tail.split(os.sep) if seg]
    if not dirs:
        return "不允许修改盘符根目录"
    if dirs[0] in _SYSTEM_ROOT_DIRS:
        return f"「{dirs[0]}」是系统目录，不允许修改"
    for seg in dirs:
        if seg in _SYSTEM_ANY_DIRS:
            return f"「{seg}」是系统目录，不允许修改"
    return ""


# ---------- 驱动器与快捷目录 ----------

_DRIVE_TYPE_LABELS = {2: "可移动磁盘", 3: "本地磁盘", 4: "网络位置", 5: "光驱", 6: "内存盘"}

_FOLDER_SPECS = (
    ("桌面", "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}", "Desktop"),
    ("文档", "{FDD39AD0-238F-46AF-ADB4-6C85480369C7}", "Documents"),
    ("下载", "{374DE290-123F-4565-9164-39C4925E467B}", "Downloads"),
)


def _known_folder(guid_text: str) -> str:
    """SHGetKnownFolderPath：拿到重定向后的真实路径（OneDrive / 中文系统都准）。
    失败返回空串，调用方回落到 ~ 下的同名目录。"""
    try:
        import ctypes
        import ctypes.wintypes as wt

        class _GUID(ctypes.Structure):
            _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD),
                        ("Data4", ctypes.c_byte * 8)]

        guid = _GUID()
        if ctypes.windll.ole32.CLSIDFromString(guid_text, ctypes.byref(guid)):
            return ""
        ptr = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None,
                                                      ctypes.byref(ptr)):
            return ""
        path = ptr.value or ""
        ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(ptr, ctypes.c_void_p))
        return path
    except (OSError, AttributeError) as e:
        log.info("读取系统已知目录失败（%s）：%s", guid_text, e)
        return ""


def quick_roots() -> list:
    """左栏「快捷」组：桌面 / 文档 / 下载（存在的才给）。"""
    out = []
    for label, guid_text, fallback in _FOLDER_SPECS:
        path = _known_folder(guid_text) if os.name == "nt" else ""
        if not path:
            path = os.path.expanduser(os.path.join("~", fallback))
        if os.path.isdir(path):
            out.append({"name": label, "path": path})
    return out


def _volume_meta(k32, root: str):
    """(卷标, 总字节, 可用字节)；任何一项失败都降级为空/0，不挡驱动器列表。"""
    import ctypes
    label, total, free = "", 0, 0
    try:
        name_buf = ctypes.create_unicode_buffer(260)
        if k32.GetVolumeInformationW(root, name_buf, 260, None, None, None, None, 0):
            label = name_buf.value
    except OSError as e:
        log.debug("读取卷标失败 %s：%s", root, e)
    try:
        free_avail, total_b = ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if k32.GetDiskFreeSpaceExW(root, ctypes.byref(free_avail),
                                   ctypes.byref(total_b), None):
            total, free = int(total_b.value), int(free_avail.value)
    except OSError as e:
        log.debug("读取磁盘空间失败 %s：%s", root, e)
    return label, total, free


def list_drives() -> list:
    """驱动器列表（盘符 / 卷标 / 类型 / 容量）。非 Windows 给单个根目录占位。"""
    if os.name != "nt":
        return [{"path": "/", "label": "", "type": "本地磁盘", "total": 0, "free": 0}]
    import ctypes
    k32 = ctypes.windll.kernel32
    mask = int(k32.GetLogicalDrives())
    out = []
    for i in range(26):
        if not mask & (1 << i):
            continue
        root = f"{chr(65 + i)}:\\"
        dtype = int(k32.GetDriveTypeW(root))
        if dtype not in _DRIVE_TYPE_LABELS:
            continue    # 无根目录 / 未知类型：不进列表
        label, total, free = _volume_meta(k32, root)
        out.append({"path": root, "label": label,
                    "type": _DRIVE_TYPE_LABELS[dtype], "total": total, "free": free})
    return out


# ---------- 目录浏览 ----------

def _entry_info(entry) -> dict:
    """scandir 条目 → 前端要的形状；单个成员无权 stat 也不丢条目（size/mtime 为 None）。"""
    try:
        st = entry.stat(follow_symlinks=False)
        size, mtime = st.st_size, int(st.st_mtime * 1000)
        attrs = int(getattr(st, "st_file_attributes", 0))
    except OSError:
        size, mtime, attrs = None, None, 0
    try:
        is_link = entry.is_symlink()
        is_dir = entry.is_dir(follow_symlinks=False) or (is_link and entry.is_dir())
    except OSError:
        is_link, is_dir = False, False
    return {
        "name": entry.name,
        "is_dir": is_dir,
        "is_link": is_link,
        "size": None if is_dir else size,
        "mtime": mtime,
        "ext": "" if is_dir else os.path.splitext(entry.name)[1].lower(),
        "kind": "dir" if is_dir else kind_of(entry.name),
        "hidden": bool(attrs & _ATTR_HIDDEN) or bool(attrs & _ATTR_SYSTEM),
    }


def list_dir(path) -> dict:
    """列目录：目录在前按名排序；隐藏/系统文件带标记返回（过滤在前端）。
    超过 MAX_LIST_ENTRIES 截断并回报实际截断条数（不静默）。"""
    full = resolve_dir(path)
    entries = []
    try:
        with os.scandir(full) as it:
            for entry in it:
                entries.append(_entry_info(entry))
    except PermissionError as e:
        raise FileManagerError(403, f"没有权限读取目录：{full}") from e
    except OSError as e:
        raise FileManagerError(400, f"无法读取目录：{e}") from e
    for info in entries:
        info["path"] = os.path.join(full, info["name"])
    entries.sort(key=lambda x: (0 if x["is_dir"] else 1, x["name"].casefold()))
    truncated = 0
    if len(entries) > MAX_LIST_ENTRIES:
        truncated = len(entries) - MAX_LIST_ENTRIES
        entries = entries[:MAX_LIST_ENTRIES]
    tail = os.path.splitdrive(full)[1]
    parent = os.path.dirname(full) if tail.strip("\\/") else None
    if parent == full:
        parent = None
    return {"path": full, "parent": parent, "entries": entries, "truncated": truncated}


# ---------- 预览：类型注册表与读取 ----------

_IMAGE_EXTS = frozenset((".jpg", ".jpeg", ".jfif", ".png", ".gif", ".webp", ".bmp",
                         ".svg", ".ico", ".avif"))
_VIDEO_EXTS = frozenset((".mp4", ".m4v", ".webm", ".mov", ".mkv", ".avi",
                         ".flv", ".wmv"))
_AUDIO_EXTS = frozenset((".mp3", ".m4a", ".wav", ".aac", ".flac", ".opus", ".ogg",
                         ".wma"))
_MARKDOWN_EXTS = frozenset((".md", ".markdown"))
_OFFICE_EXTS = frozenset((".docx", ".xlsx", ".pptx"))
_ARCHIVE_EXTS = frozenset((".zip",))
# 注意：.ts 在这里按「代码」走（文件页里 TypeScript 比 mpegts 常见得多），
# 与视频处理页的媒体注册表口径不同——两处服务的场景不同，各自为准。
_TEXT_EXTS = frozenset((
    ".txt", ".log", ".csv", ".tsv", ".ini", ".cfg", ".conf", ".env", ".yml", ".yaml",
    ".toml", ".json", ".xml", ".html", ".htm", ".css", ".js", ".mjs", ".jsx", ".ts",
    ".tsx", ".vue", ".py", ".java", ".c", ".cpp", ".h", ".hpp", ".go", ".rs", ".cs",
    ".php", ".rb", ".sql", ".sh", ".bat", ".ps1", ".cmd", ".gitignore", ".properties",
))

# 流式预览的 Content-Type（媒体类与 web_streams._VIDEO_MIME 同口径，
# 文档 / 代码类是文件页的补充；.ts 按代码给 text/plain）
_MIME = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".jfif": "image/jpeg",
    ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
    ".bmp": "image/bmp", ".svg": "image/svg+xml", ".ico": "image/x-icon",
    ".avif": "image/avif",
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm",
    ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
    ".flv": "video/x-flv", ".wmv": "video/x-ms-wmv",
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav",
    ".aac": "audio/aac", ".flac": "audio/flac", ".opus": "audio/ogg",
    ".ogg": "audio/ogg", ".wma": "audio/x-ms-wma",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".zip": "application/zip",
}
_TEXT_MIMES = frozenset((".txt", ".log", ".csv", ".tsv", ".ini", ".cfg", ".conf",
                         ".yml", ".yaml", ".toml", ".md", ".markdown", ".json", ".xml",
                         ".ts"))


def mime_for(name: str) -> str:
    ext = os.path.splitext(str(name or ""))[1].lower()
    if ext in _MIME:
        return _MIME[ext]
    if ext in _TEXT_MIMES:
        return "text/plain; charset=utf-8"
    if ext in _TEXT_EXTS:
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


def kind_of(name: str) -> str:
    """预览类型注册表：image / video / audio / markdown / office / pdf / zip / text / unknown。"""
    ext = os.path.splitext(str(name or ""))[1].lower()
    if ext in _IMAGE_EXTS:
        return "image"
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _MARKDOWN_EXTS:
        return "markdown"
    if ext in _OFFICE_EXTS:
        return "office"
    if ext == ".pdf":
        return "pdf"
    if ext in _ARCHIVE_EXTS:
        return "zip"
    if ext in _TEXT_EXTS:
        return "text"
    return "unknown"


def path_info(path) -> dict:
    """单个路径的元信息（预览头部与信息面板用）。"""
    full = clean_path(path)
    if not os.path.exists(full):
        raise FileManagerError(404, f"路径不存在：{full}")
    st = os.stat(full)
    is_dir = os.path.isdir(full)
    return {
        "path": full,
        "name": os.path.basename(full.rstrip("\\/")) or full,
        "ext": "" if is_dir else os.path.splitext(full)[1].lower(),
        "kind": "dir" if is_dir else kind_of(full),
        "mime": "" if is_dir else mime_for(full),
        "size": None if is_dir else st.st_size,
        "mtime": int(st.st_mtime * 1000),
    }


def _decode_text(raw: bytes) -> tuple:
    """字节 → (文本, 编码名)。BOM 优先；utf-8-sig → utf-8 → gbk 逐级尝试
    （与 tools/compare.read_text_file 同口径），全败走 utf-8 replace。"""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace"), "utf-16"
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8"


def _plain_text_preview(full: str) -> dict:
    size = os.path.getsize(full)
    try:
        with open(full, "rb") as f:
            raw = f.read(TEXT_MAX_BYTES + 4)
    except OSError as e:
        raise FileManagerError(400, f"读取失败：{e}") from e
    truncated = len(raw) > TEXT_MAX_BYTES or size > TEXT_MAX_BYTES
    raw = raw[:TEXT_MAX_BYTES]
    # 二进制嗅探：UTF-16（有其 BOM）的 ASCII 文本满是 \0，必须放行 BOM 开头的
    if raw[:2] not in (b"\xff\xfe", b"\xfe\xff") and b"\0" in raw[:8192]:
        raise FileManagerError(400, "这是一个二进制文件，无法按文本预览")
    text, encoding = _decode_text(raw)
    return {"kind": kind_of(full), "text": text, "encoding": encoding,
            "truncated": truncated, "size": size, "note": ""}


def _office_text_preview(full: str) -> dict:
    from .compare import (
        CompareError, extract_docx_text, extract_pptx_text, extract_xlsx_text)
    size = os.path.getsize(full)
    if size > OFFICE_MAX_BYTES:
        mb = OFFICE_MAX_BYTES // (1024 * 1024)
        raise FileManagerError(400, f"文档超过 {mb}MB，暂不支持预览")
    ext = os.path.splitext(full)[1].lower()
    extractor = {".docx": extract_docx_text, ".pptx": extract_pptx_text,
                 ".xlsx": extract_xlsx_text}[ext]
    try:
        text = extractor(full)
    except CompareError as e:
        raise FileManagerError(e.status, e.message) from e
    truncated = len(text) > OFFICE_PREVIEW_MAX_CHARS
    return {"kind": "office", "text": text[:OFFICE_PREVIEW_MAX_CHARS], "encoding": "",
            "truncated": truncated, "size": size,
            "note": "提取文本预览（非原始排版），完整内容请用默认程序打开"}


def read_text_preview(path) -> dict:
    """文本类预览：纯文本 / Markdown 直接读，Office 走 OOXML 提取。"""
    full = resolve_file(path)
    kind = kind_of(full)
    if kind == "office":
        return _office_text_preview(full)
    if kind not in ("text", "markdown"):
        raise FileManagerError(400, "该文件类型不支持文本预览")
    return _plain_text_preview(full)


XLSX_RENDER_MAX = 20 * 1024 * 1024   # xlsx 网格预览的源文件大小上限
XLSX_PREVIEW_ROWS = 300              # 每表最多预览行数
XLSX_PREVIEW_COLS = 40               # 每行最多预览列数
XLSX_PREVIEW_SHEETS = 8              # 最多预览的工作表数


def read_xlsx_preview(path) -> dict:
    """xlsx 网格预览：复用 compare.xlsx_sheets（与表格对比同一份提取），加展示上限。"""
    full = resolve_file(path)
    size = os.path.getsize(full)
    if size > XLSX_RENDER_MAX:
        mb = XLSX_RENDER_MAX // (1024 * 1024)
        raise FileManagerError(400, f"表格超过 {mb}MB，暂不支持网格预览，可「打开」查看")
    from .compare import CompareError, xlsx_sheets
    try:
        sheets = xlsx_sheets(full)
    except (zipfile.BadZipFile, ET.ParseError) as e:
        raise FileManagerError(400, f"无法解析 xlsx（损坏或加密）：{e}") from e
    except CompareError as e:
        raise FileManagerError(e.status, e.message) from e
    if not sheets:
        raise FileManagerError(400, "xlsx 中没有工作表")
    out = []
    for name, rows in sheets[:XLSX_PREVIEW_SHEETS]:
        cols = max([len(c) for _, c in rows] or [0])
        out.append({
            "name": name,
            "cols": min(cols, XLSX_PREVIEW_COLS),
            "rows": [{"n": n, "cells": c[:XLSX_PREVIEW_COLS]}
                     for n, c in rows[:XLSX_PREVIEW_ROWS]],
            "total_rows": len(rows),
            "truncated": len(rows) > XLSX_PREVIEW_ROWS or cols > XLSX_PREVIEW_COLS,
        })
    return {"sheets": out, "sheet_total": len(sheets)}


def list_zip(path) -> dict:
    """zip 清单：文件名 / 原大小 / 压缩后大小（不读内容，不涉压缩炸弹）。"""
    full = resolve_file(path)
    try:
        with zipfile.ZipFile(full) as zf:
            infos = zf.infolist()
            total = len(infos)
            entries = [{
                "name": info.filename,
                "is_dir": info.filename.endswith("/"),
                "size": info.file_size,
                "compressed": info.compress_size,
            } for info in infos[:ZIP_ENTRY_MAX]]
    except (zipfile.BadZipFile, OSError) as e:
        raise FileManagerError(400, f"不是有效的 zip 压缩包：{e}") from e
    return {"entries": entries, "total": total,
            "truncated": max(0, total - ZIP_ENTRY_MAX)}


def render_pdf_page(path, page: int = 1, zoom: float = 1.5) -> tuple:
    """PDF 指定页 → (PNG 字节, 总页数)。PyMuPDF 为可选依赖，缺包给安装提示。"""
    full = resolve_file(path)
    from .pdf_tools import PdfToolsError, _fitz
    try:
        fitz = _fitz()
    except PdfToolsError as e:
        raise FileManagerError(e.status, "PDF 预览需要安装 PyMuPDF：点「PDF 工具集」页的一键安装，"
                                        "或执行 pip install pymupdf") from e
    try:
        zoom = max(0.5, min(3.0, float(zoom or 1.5)))
    except (TypeError, ValueError):
        zoom = 1.5
    try:
        doc = fitz.open(full)
    except Exception as e:      # PyMuPDF 的异常层级繁杂（FileDataError 等），统一转中文 4xx
        log.warning("PDF 打开失败：%s（%s）", full, e)
        raise FileManagerError(400, f"无法打开 PDF：{e}") from e
    try:
        pages = int(doc.page_count or 0)
        if pages <= 0:
            raise FileManagerError(400, "PDF 没有可渲染的页面")
        page = max(1, min(int(page or 1), pages))
        pix = doc.load_page(page - 1).get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        return pix.tobytes("png"), pages
    except FileManagerError:
        raise
    except Exception as e:
        log.warning("PDF 页渲染失败：%s 第 %s 页（%s）", full, page, e)
        raise FileManagerError(400, f"PDF 页渲染失败：{e}") from e
    finally:
        doc.close()


# ---------- 写操作：唯一化 / 新建 / 改名 / 复制 / 移动 / 删除 ----------

def _unique_dest(dest: str) -> str:
    """重名自动加「 (2)」后缀，绝不覆盖（与资源管理器同款命名）。"""
    if not os.path.lexists(dest):
        return dest
    stem, ext = os.path.splitext(dest)
    n = 2
    while os.path.lexists(f"{stem} ({n}){ext}"):
        n += 1
    return f"{stem} ({n}){ext}"


def _is_under(child: str, parent: str) -> bool:
    c = os.path.normcase(os.path.abspath(child)).rstrip("\\/")
    p = os.path.normcase(os.path.abspath(parent)).rstrip("\\/")
    return c == p or c.startswith(p + os.sep)


def _prepare_dest(src: str, dst_dir: str) -> str:
    if os.path.isdir(src) and _is_under(dst_dir, src):
        raise FileManagerError(400, "不能把文件夹放进它自己的内部")
    return _unique_dest(os.path.join(dst_dir, os.path.basename(src)))


def mkdir(base_dir, name: str) -> dict:
    base = resolve_dir(base_dir)
    dest = _unique_dest(os.path.join(base, validate_name(name)))
    try:
        os.makedirs(dest)
    except OSError as e:
        raise FileManagerError(400, f"新建文件夹失败：{e}") from e
    return {"path": dest, "name": os.path.basename(dest)}


def rename(path, new_name: str) -> dict:
    src = clean_path(path)
    if not os.path.lexists(src):
        raise FileManagerError(404, f"路径不存在：{src}")
    name = validate_name(new_name)
    # 没填后缀就自动补回原后缀（2026-10 用户口径：防止手滑把 .txt/.md 改丢）；
    # 显式给了后缀则尊重用户（与 plan_renames 的 ai 模式同口径）。校验先行：
    # 空名 / 尾点照旧报错，不会被补成 ".txt" 洗成合法名。
    orig_ext = os.path.splitext(os.path.basename(src))[1]
    if orig_ext and not os.path.splitext(name)[1]:
        name = validate_name(name + orig_ext)
    parent = os.path.dirname(src)
    if not parent or parent == src:
        raise FileManagerError(400, "不允许修改盘符根目录")
    target = os.path.join(parent, name)
    if os.path.normcase(target) == os.path.normcase(src):
        if target == src:
            return {"path": src, "name": os.path.basename(src), "renamed": False}
        dest = target    # 仅大小写变化：直接改，不能被唯一化当成重名
    else:
        dest = _unique_dest(target)
    try:
        os.rename(src, dest)
    except OSError as e:
        raise FileManagerError(400, f"重命名失败：{e}") from e
    return {"path": dest, "name": os.path.basename(dest), "renamed": dest != src}


# ---------- 批量重命名：规则 → 计划（纯计算，预览与应用同口径） ----------

RENAME_TOKENS = ("{name}", "{ext}", "{n}", "{date}", "{parent}")


def _int_or(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _render_template(tpl: str, stem: str, ext: str, num: str,
                     date_str: str, parent: str) -> str:
    if "{ext}" in tpl:
        return (tpl.replace("{name}", stem).replace("{n}", num)
                .replace("{date}", date_str).replace("{parent}", parent)
                .replace("{ext}", ext.lstrip(".")))
    # 模板不含 {ext} 时自动保留原扩展名——防止手滑把后缀改丢
    return (tpl.replace("{name}", stem).replace("{n}", num)
            .replace("{date}", date_str).replace("{parent}", parent)) + ext


def plan_renames(entries, rule) -> dict:
    """批量重命名的预览计划：entries=[{path, name, mtime?}]，rule：
    {mode: template|replace|ai, template, find, replace, use_regex,
     names: {path: 新名字段}, start, step, pad}。

    纯计算不落盘；批内与磁盘重名按「顺序模拟应用端」处理（应用端逐项落到
    磁盘后再处理下一项，先落盘者自动加「 (2)」），两端口径在
    _dedupe_plan 与 rename/_unique_dest 之间对齐，保证预览所见即应用所得。
    """
    rule = rule if isinstance(rule, dict) else {}
    mode = str(rule.get("mode") or "template")
    template = str(rule.get("template") or "{name}_{n}")
    find = str(rule.get("find") or "")
    repl = str(rule.get("replace") or "")
    use_regex = bool(rule.get("use_regex"))
    ai_names = rule.get("names") if isinstance(rule.get("names"), dict) else {}
    num = _int_or(rule.get("start"), 1)
    step = _int_or(rule.get("step"), 1) or 1
    pad = max(0, min(8, _int_or(rule.get("pad"), 2)))
    rows = []
    for item in entries or []:
        path = str((item or {}).get("path") or "")
        name = str((item or {}).get("name") or os.path.basename(path))
        stem, ext = os.path.splitext(name)
        row = {"path": path, "old": name, "new": "", "error": ""}
        try:
            if mode == "ai":
                new_name = str(ai_names.get(path) or "").strip()
                if not new_name:
                    raise FileManagerError(400, "AI 未给出这个文件的名称")
                if not os.path.splitext(new_name)[1] and ext:
                    new_name += ext
            elif mode == "replace":
                if not find:
                    raise FileManagerError(400, "请填写要查找的内容")
                new_stem = (re.sub(find, repl, stem) if use_regex
                            else stem.replace(find, repl))
                new_name = new_stem + ext
            else:
                date_str = time.strftime(
                    "%Y-%m-%d", time.localtime((item.get("mtime") or 0) / 1000))
                parent = os.path.basename(os.path.dirname(path))
                new_name = _render_template(template, stem, ext,
                                            str(num).zfill(pad), date_str, parent)
                num += step
            validate_name(new_name)
            row["new"] = new_name
        except FileManagerError as e:
            row["error"] = e.message
        rows.append(row)
    return _dedupe_plan(rows)


def _dedupe_plan(rows) -> dict:
    """预览侧的顺序去重：与应用端一致——磁盘已有的目标名、批内已占用的目标名
    都自动加「 (2)」；仅大小写变化不算冲突（rename 会直接改）。"""
    taken = set()
    for row in rows:
        if row["error"] or not row["new"]:
            continue
        folder = os.path.dirname(row["path"])
        own_key = os.path.normcase(os.path.abspath(row["path"]))
        base = row["new"]
        stem, ext = os.path.splitext(base)

        def _conflict(cand: str) -> bool:
            full = os.path.abspath(os.path.join(folder, cand))
            key = os.path.normcase(full)
            if key == own_key:
                return key in taken    # 仅大小写变化：只防批内占用
            return os.path.lexists(full) or key in taken

        cand, k = base, 2
        while _conflict(cand):
            cand = f"{stem} ({k}){ext}"
            k += 1
        if cand != base:
            row["new"] = cand
            row["adjusted"] = True
        if row["new"] == row["old"]:
            row["unchanged"] = True
        taken.add(os.path.normcase(os.path.abspath(os.path.join(folder, row["new"]))))
    return {"rows": rows}


def _is_drive_root(full: str) -> bool:
    return not os.path.splitdrive(full)[1].strip("\\/")


def _run_items(paths, dst_dir, op_name, action):
    dst = resolve_dir(dst_dir)
    results = []
    for raw in paths:
        src = clean_path(raw)
        if _is_drive_root(src):
            results.append({"src": src, "ok": False, "error": "不支持整盘复制/移动"})
            continue
        if not os.path.lexists(src):
            results.append({"src": src, "ok": False, "error": "路径不存在"})
            continue
        try:
            dest = _prepare_dest(src, dst)
            action(src, dest)
            results.append({"src": src, "dest": dest, "ok": True})
        except FileManagerError as e:
            results.append({"src": src, "ok": False, "error": e.message})
        except (OSError, shutil.Error) as e:
            log.warning("%s失败：%s → %s（%s）", op_name, src, dst, e)
            results.append({"src": src, "ok": False, "error": str(e)})
    return {"results": results}


def _copy_one(src: str, dest: str):
    if os.path.isdir(src) and not os.path.islink(src):
        shutil.copytree(src, dest)
    else:
        shutil.copy2(src, dest)


def copy_items(paths, dst_dir) -> dict:
    return _run_items(paths, dst_dir, "复制", _copy_one)


def move_items(paths, dst_dir) -> dict:
    return _run_items(paths, dst_dir, "移动", shutil.move)


def _delete_permanent(full: str):
    """永久删除。只读成员先去只读位再删（与资源管理器一致）。"""
    import sys

    def _force(func, path, _exc=None):
        os.chmod(path, 0o700)
        func(path)

    if not (os.path.isdir(full) and not os.path.islink(full)):
        try:
            os.remove(full)
        except PermissionError:
            os.chmod(full, 0o700)
            os.remove(full)
        return
    if sys.version_info >= (3, 12):
        shutil.rmtree(full, onexc=_force)
    else:
        shutil.rmtree(full, onerror=_force)


def _recycle_unavailable_reason(path: str) -> str:
    """光驱 / 网络位置不能进回收站（SHFileOperation 会直接永久删或失败）。"""
    if os.name != "nt":
        return ""
    import ctypes
    drive = os.path.splitdrive(path)[0]
    root = drive or ""
    if root and not root.endswith(("\\", "/")):
        root += "\\"
    if not root:
        return ""
    try:
        dtype = int(ctypes.windll.kernel32.GetDriveTypeW(root))
    except OSError:
        return ""
    if dtype == 4:
        return "网络位置不支持回收站"
    if dtype == 5:
        return "光驱位置不支持回收站"
    return ""


def _recycle(full: str):
    """SHFileOperationW + FOF_ALLOWUNDO：移入回收站（可还原）。
    返回非零即报错，绝不静默转成永久删除。"""
    if os.name != "nt":
        raise FileManagerError(400, "回收站仅支持 Windows")
    import ctypes
    import ctypes.wintypes as wt

    class _SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [("hwnd", wt.HWND),
                    ("wFunc", wt.UINT),
                    ("pFrom", wt.LPCWSTR),
                    ("pTo", wt.LPCWSTR),
                    ("fFlags", ctypes.c_ushort),
                    ("fAnyOperationsAborted", wt.BOOL),
                    ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wt.LPCWSTR)]

    # 路径列表要求「双 NUL 结尾」：单路径 = 路径 + \0（字符串终止）+ \0（列表终止）
    buf = ctypes.create_unicode_buffer(full, len(full) + 2)
    op = _SHFILEOPSTRUCTW()
    op.wFunc = 3          # FO_DELETE
    op.pFrom = ctypes.cast(buf, wt.LPCWSTR)
    op.fFlags = 0x40 | 0x10 | 0x4 | 0x400   # ALLOWUNDO|NOCONFIRMATION|SILENT|NOERRORUI
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if res != 0:
        raise FileManagerError(400, f"无法移入回收站（错误码 {res & 0xFFFF}）")
    if op.fAnyOperationsAborted:
        raise FileManagerError(400, "回收站操作被取消")


def delete_items(paths, permanent: bool = False) -> dict:
    """删除（默认回收站）。

    先全量预检、要么全删要么不动：任一项是结构拒写区 → 整个请求报错；
    任一项所在卷不支持回收站且未确认永久删除 → **一项都不删**，返回
    blocked 清单由调用方展示再确认（不做「删一半」）。永久删除只处理
    调用方显式列出的路径，不隐式扩大范围。
    """
    items = []
    for raw in paths:
        full = clean_path(raw)
        reason = refuse_reason(full)
        if reason:
            raise FileManagerError(403, f"{os.path.basename(full)}：{reason}")
        if not os.path.lexists(full):
            raise FileManagerError(404, f"路径不存在：{full}")
        items.append(full)
    if not items:
        raise FileManagerError(400, "没有可删除的路径")
    if not permanent:
        blocked = []
        for p in items:
            reason = _recycle_unavailable_reason(p)
            if reason:
                blocked.append({"path": p, "reason": reason})
        if blocked:
            return {"deleted": [], "failed": [], "blocked": blocked}
    deleted, failed = [], []
    for full in items:
        try:
            if permanent:
                _delete_permanent(full)
            else:
                _recycle(full)
            deleted.append(full)
        except (OSError, FileManagerError) as e:
            log.warning("删除失败：%s（%s）", full, e)
            failed.append({"path": full, "error": str(e)})
    return {"deleted": deleted, "failed": failed, "blocked": []}


# ---------- 系统剪贴板（CF_HDROP：复制到资源管理器也能粘贴） ----------

CF_HDROP = 15
CF_UNICODETEXT = 13
DROPEFFECT_COPY = 1
DROPEFFECT_MOVE = 2


def _pack_dropfiles(paths) -> bytes:
    """按 DROPFILES 结构打包文件列表（纯函数，单测覆盖）。

    结构 = 20 字节头（pFiles=20, pt={0,0}, fNC=0, fWide=1）+ UTF-16LE 路径
    + 双重 NUL 收尾。fWide=1 让资源管理器按宽字符读（中文路径必须）。"""
    import struct
    header = struct.pack("<IiiII", 20, 0, 0, 0, 1)
    body = "\0".join(str(p) for p in paths)
    return header + (body + "\0\0").encode("utf-16-le")


def _clip_libs():
    """带正确原型的剪贴板 API 组——x64 下句柄必须按 c_void_p 走，
    否则 ctypes 默认按 c_int 截断 64 位句柄（GlobalLock 会拿到野指针）。"""
    import ctypes
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    shell32 = ctypes.windll.shell32
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.GetClipboardData.restype = ctypes.c_void_p
    user32.GetClipboardData.argtypes = [ctypes.c_uint]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.RegisterClipboardFormatW.restype = ctypes.c_uint
    user32.RegisterClipboardFormatW.argtypes = [ctypes.c_wchar_p]
    user32.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint]
    shell32.DragQueryFileW.restype = ctypes.c_uint
    shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                       ctypes.c_wchar_p, ctypes.c_uint]
    return user32, kernel32, shell32


def _open_clipboard_retry(user32) -> bool:
    """剪贴板常被其它进程占着（浏览器、输入法都碰它）——重试一小会儿再放弃。"""
    import time
    for _ in range(12):
        if user32.OpenClipboard(None):
            return True
        time.sleep(0.05)
    return False


def set_file_clipboard(paths, move: bool = False) -> dict:
    """把文件放进系统剪贴板：CF_HDROP + Preferred DropEffect（复制/移动语义）。

    另带 CF_UNICODETEXT（换行连接的完整路径）——和资源管理器复制行为一致，
    也让日迹自己的剪贴板历史能记到这次复制。"""
    if os.name != "nt":
        raise FileManagerError(400, "系统剪贴板写入仅支持 Windows")
    items = [clean_path(p) for p in paths]
    if not items:
        raise FileManagerError(400, "没有要复制的路径")
    import ctypes
    import struct as _struct
    user32, kernel32, _ = _clip_libs()
    gm = 0x0002      # GMEM_MOVEABLE

    def _alloc(data: bytes):
        h = kernel32.GlobalAlloc(gm, max(1, len(data)))
        if not h:
            raise FileManagerError(500, "剪贴板内存分配失败")
        p = kernel32.GlobalLock(h)
        if not p:
            kernel32.GlobalFree(h)
            raise FileManagerError(500, "剪贴板内存锁定失败")
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        return h

    h_drop = _alloc(_pack_dropfiles(items))
    h_text = _alloc("\r\n".join(items).encode("utf-16-le") + b"\0\0")
    fmt_effect = user32.RegisterClipboardFormatW("Preferred DropEffect")
    h_effect = _alloc(_struct.pack("<I", DROPEFFECT_MOVE if move else DROPEFFECT_COPY))
    if not _open_clipboard_retry(user32):
        for h in (h_drop, h_text, h_effect):
            kernel32.GlobalFree(h)
        raise FileManagerError(503, "系统剪贴板正被其它程序占用，稍后再试")
    try:
        user32.EmptyClipboard()
        # SetClipboardData 成功后内存归系统所有，不能再 GlobalFree
        if not user32.SetClipboardData(CF_HDROP, h_drop):
            kernel32.GlobalFree(h_drop)
            raise FileManagerError(500, "系统剪贴板写入失败")
        user32.SetClipboardData(CF_UNICODETEXT, h_text)
        user32.SetClipboardData(fmt_effect, h_effect)
    finally:
        user32.CloseClipboard()
    return {"ok": True, "count": len(items), "effect": "move" if move else "copy"}


def clear_file_clipboard() -> dict:
    """清空系统剪贴板（剪切粘贴完成后用——和资源管理器一致）。"""
    if os.name != "nt":
        return {"ok": True}
    user32, _, _ = _clip_libs()
    if not _open_clipboard_retry(user32):
        raise FileManagerError(503, "系统剪贴板正被其它程序占用，稍后再试")
    try:
        user32.EmptyClipboard()
    finally:
        user32.CloseClipboard()
    return {"ok": True}


def get_file_clipboard() -> dict:
    """读系统剪贴板里的文件列表（资源管理器里复制过来的也能粘贴进日迹）。

    只认 CF_HDROP；没有文件时 files 为空（文本/图片剪贴板不算）。"""
    if os.name != "nt":
        return {"files": [], "effect": "copy"}
    import ctypes
    user32, kernel32, shell32 = _clip_libs()
    if not _open_clipboard_retry(user32):
        raise FileManagerError(503, "系统剪贴板正被其它程序占用，稍后再试")
    try:
        if not user32.IsClipboardFormatAvailable(CF_HDROP):
            return {"files": [], "effect": "copy"}
        h = user32.GetClipboardData(CF_HDROP)
        if not h:
            return {"files": [], "effect": "copy"}
        count = shell32.DragQueryFileW(h, 0xFFFFFFFF, None, 0)
        files = []
        for i in range(count):
            need = shell32.DragQueryFileW(h, i, None, 0)
            buf = ctypes.create_unicode_buffer(need + 1)
            shell32.DragQueryFileW(h, i, buf, need + 1)
            files.append(buf.value)
        effect = "copy"
        fmt = user32.RegisterClipboardFormatW("Preferred DropEffect")
        if fmt:
            he = user32.GetClipboardData(fmt)
            if he:
                p = kernel32.GlobalLock(he)
                if p:
                    effect = ("move" if ctypes.c_uint32.from_address(p).value
                              & DROPEFFECT_MOVE else "copy")
                    kernel32.GlobalUnlock(he)
        return {"files": files, "effect": effect}
    finally:
        user32.CloseClipboard()


# ---------- 壳动作 ----------

def open_default(path):
    """用系统默认程序打开（文件夹则由资源管理器打开）。"""
    full = clean_path(path)
    if not os.path.lexists(full):
        raise FileManagerError(404, f"路径不存在：{full}")
    if os.name != "nt":
        raise FileManagerError(400, "仅支持 Windows")
    try:
        os.startfile(os.path.normpath(full))  # noqa: S606 —— 打开的是用户自己浏览到的路径
    except OSError as e:
        raise FileManagerError(400, f"无法打开：{e}") from e


# ---------- 内容索引（文本/代码前 N 字符）与重复文件扫描 ----------

CONTENT_SNIPPET_CHARS = 64 * 1024
DUPE_MIN_SIZE = 16 * 1024
MAX_DUPE_GROUPS = 100      # 查重下发给前端的组数上限（列表已按可回收空间降序）
_PARTIAL_CHUNK = 64 * 1024
_SCAN_ERR_MAX = 50


def content_exts() -> frozenset:
    """内容索引可摄取的扩展名（不带点）——从预览注册表派生，别再抄一份。"""
    return frozenset(ext.lstrip(".") for ext in (_TEXT_EXTS | _MARKDOWN_EXTS))


def read_text_snippet(path, max_chars: int = CONTENT_SNIPPET_CHARS) -> str:
    """内容索引用：文本 / Markdown 文件的前 N 字符。

    二进制（含 NUL 嗅探）/ 超大（>2MB）/ 读失败都返回空串——索引摄取不能
    因为个别文件挂掉，这里刻意不抛异常；截断按字符数（不是字节数）。
    """
    if kind_of(path) not in ("text", "markdown"):
        return ""
    try:
        if os.path.getsize(path) > 2 * 1024 * 1024:
            return ""
        with open(path, "rb") as f:
            raw = f.read(max_chars * 4)
    except OSError:
        return ""
    if raw[:2] not in (b"\xff\xfe", b"\xfe\xff") and b"\0" in raw[:8192]:
        return ""
    text, _enc = _decode_text(raw)
    return text[:max_chars]


def _file_sha1(path: str, head_tail: bool = False) -> str:
    import hashlib
    h = hashlib.sha1()
    with open(path, "rb") as f:
        if head_tail:
            size = os.fstat(f.fileno()).st_size
            h.update(f.read(_PARTIAL_CHUNK))
            if size > _PARTIAL_CHUNK * 2:
                f.seek(-_PARTIAL_CHUNK, os.SEEK_END)
                h.update(f.read(_PARTIAL_CHUNK))
            elif size > _PARTIAL_CHUNK:
                h.update(f.read())
        else:
            while True:
                block = f.read(1024 * 1024)
                if not block:
                    break
                h.update(block)
    return h.hexdigest()


def scan_duplicates(directory, excludes=(), min_size: int = DUPE_MIN_SIZE,
                    on_progress=None, should_stop=None) -> dict:
    """重复文件扫描：按大小分组 → 头尾 64KB 部分哈希 → 全量哈希（sha1）。

    只处理 ≥ min_size 的普通文件（小文件重复没人关心）；excludes 是目录名
    小写集合（由调用方组合默认排除表）。结果按「可回收空间」降序，每组保留
    全部路径（组数与路径都由 api 层控制下传规模）。
    """
    root = resolve_dir(directory)
    names_excl = {str(x).strip().lower() for x in (excludes or []) if str(x).strip()}
    stats = {"scanned": 0, "hashed": 0, "errors": [], "stopped": False}
    by_size = {}
    stack = [root]
    while stack:
        if should_stop and should_stop():
            stats["stopped"] = True
            break
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError as e:
            if len(stats["errors"]) < _SCAN_ERR_MAX:
                stats["errors"].append(f"{current}：{e}")
            continue
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    if entry.name.lower() not in names_excl:
                        stack.append(entry.path)
                    continue
                if entry.is_symlink():
                    continue
                size = entry.stat(follow_symlinks=False).st_size
            except OSError:
                continue
            stats["scanned"] += 1
            if size >= min_size:
                by_size.setdefault(size, []).append(entry.path)
        if on_progress:
            on_progress(stats["scanned"], current)
    groups = []
    for size, paths in by_size.items():
        if should_stop and should_stop():
            stats["stopped"] = True
            break
        if len(paths) < 2:
            continue
        partial = {}
        for p in paths:
            try:
                digest = _file_sha1(p, head_tail=True)
                stats["hashed"] += 1
            except OSError:
                continue
            partial.setdefault(digest, []).append(p)
            if on_progress and stats["hashed"] % 50 == 0:
                on_progress(stats["scanned"], p)
        for same in partial.values():
            if len(same) < 2:
                continue
            by_full = {}
            for p in same:
                try:
                    by_full.setdefault(_file_sha1(p), []).append(p)
                except OSError:
                    continue
            for digest, dup_paths in by_full.items():
                if len(dup_paths) >= 2:
                    groups.append({"size": size, "hash": digest, "paths": dup_paths})
    groups.sort(key=lambda g: -(g["size"] * (len(g["paths"]) - 1)))
    wasted = sum(g["size"] * (len(g["paths"]) - 1) for g in groups)
    return {
        # 只下发头部：整盘查重动辄上万组（C:\ 这类多为系统 dll.mui 副本），
        # 前端全量渲染会拖死滚动（2026-10 真实反馈）；group_total 保留全量数
        "groups": groups[:MAX_DUPE_GROUPS],
        "group_total": len(groups),
        "wasted": wasted,
        "scanned": stats["scanned"],
        "hashed": stats["hashed"],
        "errors": stats["errors"],
        "stopped": stats["stopped"],
    }
