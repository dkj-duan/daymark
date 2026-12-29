"""文件管理工具的业务层：目录浏览、文件操作与预览读取。

职责：文件系统只读浏览（驱动器 / 目录 / 预览数据）与写操作（新建 / 改名 /
复制 / 移动 / 回收站删除），外加「用默认程序打开」壳动作。不含 HTTP、会话
放行名单与 UI 逻辑（分别在 vigil/api/files.py / vigil/web_streams.py / 前端）。

依赖方向：api/files.py、web_streams.py → tools/file_manager.py → 标准库。
可选依赖：PyMuPDF（PDF 页渲染，装载与安装提示复用 tools/pdf_tools._fitz）；
py7zr（7z 清单预览，缺包给安装提示）；Office 文本提取复用 tools/compare.py
的纯标准库 OOXML 解析，零新依赖。

安全口径：
- 写操作先过 refuse_reason()（盘根 / 系统目录 / 回收站这些结构拒写区，
  规则只加不松）；凭据区与日迹数据目录根的拦截由 API 层组合（写路径只有
  api/files.py 一个入口，两层合起来才是完整闸门）。
- 删除默认走回收站（SHFileOperationW + FOF_ALLOWUNDO，可还原）；网络位置
  等无法回收的目标先整单拦下让人确认，永久删除必须显式二次确认。
- 复制 / 移动 / 改名遇重名自动加「 (2)」后缀，绝不覆盖任何现有文件。
"""
import csv
import logging
import lzma
import os
import re
import shutil
import tarfile
import time
import zipfile
import xml.etree.ElementTree as ET

from . import preview_data

log = logging.getLogger("vigil.files")

MAX_LIST_ENTRIES = 5000            # 单目录返回条数上限（超出截断并报告）
TEXT_MAX_BYTES = 512 * 1024        # 文本预览读取上限（读前 512KB，不整读大日志）
OFFICE_MAX_BYTES = 20 * 1024 * 1024    # Office 文本提取的源文件大小上限
OFFICE_PREVIEW_MAX_CHARS = 200_000     # Office 提取结果字符上限
ZIP_ENTRY_MAX = 20000              # 压缩包清单条数上限（元数据极轻，完整展示大型 SDK 目录树）
TABLE_MAX_BYTES = 20 * 1024 * 1024    # CSV/TSV 表格预览的源文件大小上限
TABLE_PREVIEW_ROWS = 300              # 表格预览最多行数
TABLE_PREVIEW_COLS = 40               # 表格预览最多列数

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

# 8.3 短名段的形态：词干（4-7 字符）+ ~ + 数字（如 PROGRA~1 / RECYC~1）。
# 词干下限 4 字符：太短的（w~1 这种）当用户目录放行，别把短名兜底做成误伤源。
_SHORT_NAME_RE = re.compile(r"^(.{4,7})~\d+$")


def expand_long_path(path: str) -> str:
    """把 8.3 短名展开成长路径——拒写判定前必须过它（C:\\PROGRA~1\\x 直接按
    字面段匹配不到「program files」，等于系统目录全裸奔，2026-10 缺陷）。

    路径可能还不存在（预检发生在操作之前）：realpath 非严格模式会展开已有前缀段、
    把不存在的尾段原样拼回，正好够用；realpath 不可用时兜底走
    GetLongPathNameW 的「最长存在前缀展开」。展开不出来就返回原路径——
    少拦不误伤（下面 _seg_is_short_of_system 还有一层短名形态兜底）。"""
    text = str(path or "")
    if not text:
        return text
    try:
        long_path = os.path.realpath(text)
    except OSError as e:
        log.debug("长路径展开失败（%s）：%s", text, e)
        long_path = text
    if "~" in long_path and os.name == "nt":
        walked = _long_path_prefix_walk(long_path)
        if walked:
            long_path = walked
    return long_path


def _long_path_prefix_walk(path: str) -> str:
    """GetLongPathNameW 只认存在的路径：按「最长存在前缀」逐段展开，尾段原样拼回。"""
    try:
        import ctypes
        drive, tail = os.path.splitdrive(path)
        segs = [s for s in tail.split(os.sep) if s]
        out, prefix = [], drive + os.sep if drive else ""
        for seg in segs:
            candidate = os.path.join(prefix, seg) if prefix else seg
            buf = ctypes.create_unicode_buffer(max(520, len(candidate) + 2))
            n = ctypes.windll.kernel32.GetLongPathNameW(candidate, buf, len(buf))
            if n and n < len(buf):
                candidate = buf.value
            out.append(os.path.basename(candidate.rstrip("\\/")) or seg)
            prefix = candidate
        return os.path.join(drive + os.sep, *out) if drive else os.path.join(*out)
    except (OSError, AttributeError, TypeError, ValueError) as e:
        log.debug("短名前缀展开失败（%s）：%s", path, e)
        return ""


def _seg_is_short_of_system(seg: str) -> bool:
    """形如 PROGRA~1 的 8.3 短名段：展开不出来时的兜底判定（规则只加不松）。

    取 ~ 前的词干（去扩展名）对系统目录名（去空格）做前缀匹配——
    progra~N 命中 program files / program files (x86) / programdata，
    recove~1 命中 recovery、systemv~1 命中 system volume information。
    短名即使展开不了（卷没启用 8.3 时它压根不是别名），长得像系统短名的
    目录也照拦：误伤一个「progra~1」用户目录，远好过放行一次系统目录写入。"""
    stem = seg.split(".")[0]
    m = _SHORT_NAME_RE.match(stem)
    if not m:
        return False
    word = m.group(1)
    for name in _SYSTEM_ROOT_DIRS | _SYSTEM_ANY_DIRS:
        if name.replace(" ", "").startswith(word):
            return True
    return False


def refuse_reason(path) -> str:
    """结构拒写区：命中返回中文原因，可写返回空串。规则只加不松。"""
    try:
        full = clean_path(path)
    except FileManagerError:
        return ""   # 路径本身不合法交给后续校验报具体错
    full = expand_long_path(full)   # 8.3 短名先展开，否则 C:\PROGRA~1\ 绕过匹配
    tail = os.path.splitdrive(full)[1]
    dirs = [seg.lower() for seg in tail.split(os.sep) if seg]
    if not dirs:
        return "不允许修改盘符根目录"
    if dirs[0] in _SYSTEM_ROOT_DIRS or _seg_is_short_of_system(dirs[0]):
        return f"「{dirs[0]}」是系统目录，不允许修改"
    for seg in dirs:
        if seg in _SYSTEM_ANY_DIRS or _seg_is_short_of_system(seg):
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

_IMAGE_EXTS = frozenset((
    ".jpg", ".jpeg", ".jfif", ".png", ".gif", ".webp", ".bmp",
    ".svg", ".ico", ".avif", ".tif", ".tiff", ".psd", ".tga",
    ".heic", ".heif",
    ".cr2", ".nef", ".arw", ".dng", ".orf", ".rw2", ".pef", ".raf",
))
_VIDEO_EXTS = frozenset((
    ".mp4", ".m4v", ".webm", ".mov", ".mkv", ".avi",
    ".flv", ".wmv", ".rmvb", ".rm", ".3gp", ".mpg", ".mpeg", ".vob", ".ogv",
))
_AUDIO_EXTS = frozenset((
    ".mp3", ".m4a", ".wav", ".aac", ".flac", ".opus", ".ogg",
    ".wma", ".ape", ".aiff", ".aif", ".amr",
))
_MARKDOWN_EXTS = frozenset((".md", ".markdown"))
_PAGED_DOC_EXTS = frozenset((".pdf", ".epub", ".xps", ".oxps", ".cbz", ".fb2"))
_OFFICE_EXTS = frozenset((
    ".docx", ".xlsx", ".pptx", ".xls", ".ods", ".odt", ".odp", ".rtf", ".doc",
))
_ZIP_LIKE_ARCHIVE_EXTS = frozenset((
    ".zip", ".jar", ".war", ".whl", ".apk", ".vsix", ".xpi", ".ipa", ".nupkg", ".egg",
))
_ARCHIVE_EXTS = frozenset((
    *_ZIP_LIKE_ARCHIVE_EXTS,
    ".tar", ".gz", ".tgz", ".bz2", ".tbz", ".tbz2", ".xz", ".txz", ".7z", ".rar",
))
_TABLE_EXTS = frozenset((".csv", ".tsv", ".tab", ".jsonl", ".ndjson"))
_SQLITE_EXTS = frozenset((".db", ".sqlite", ".sqlite3", ".db3"))
_FONT_EXTS = frozenset((".ttf", ".otf", ".woff", ".woff2"))
_CERT_EXTS = frozenset((".pem", ".crt", ".cer", ".der"))
_EMAIL_EXTS = frozenset((".eml", ".msg"))
_NOTEBOOK_EXTS = frozenset((".ipynb",))
_CAD_EXTS = frozenset((".dxf",))
_MODEL3D_EXTS = frozenset((".stl", ".obj", ".glb", ".gltf"))
_PARQUET_EXTS = frozenset((".parquet",))
_CHM_EXTS = frozenset((".chm",))
# 注意：.ts 在这里按「代码」走（文件页里 TypeScript 比 mpegts 常见得多），
# 与视频处理页的媒体注册表口径不同——两处服务的场景不同，各自为准。
_TEXT_EXTS = frozenset((
    ".txt", ".log", ".csv", ".tsv", ".tab", ".ini", ".cfg", ".conf", ".yml", ".yaml",
    ".toml", ".json", ".xml", ".html", ".htm", ".css", ".js", ".mjs", ".cjs", ".jsx",
    ".ts", ".tsx", ".vue", ".svelte", ".astro", ".mdx", ".py", ".java", ".kt", ".kts",
    ".c", ".cpp", ".h", ".hpp", ".cs", ".go", ".rs", ".php", ".rb", ".swift", ".scala",
    ".dart", ".lua", ".pl", ".pm", ".r", ".sql", ".sh", ".zsh", ".fish", ".bat", ".ps1",
    ".psm1", ".psd1", ".cmd", ".properties", ".gradle", ".groovy", ".tex", ".graphql",
    ".gql", ".proto", ".srt", ".ass", ".ssa", ".vtt", ".eml", ".ipynb", ".diff", ".patch",
    ".cmake", ".mk", ".reg", ".nfo", ".env", ".gitignore",
    ".jsonc", ".har", ".ics", ".http", ".rest", ".rst",
    ".tf", ".tfvars", ".hcl", ".less", ".scss", ".sass",
))
# splitext 对「纯点文件」返回空扩展（".env" / ".gitignore"），无扩展名的
# Dockerfile / LICENSE 同理——这些只能按 basename 认，别指望 _TEXT_EXTS。
_TEXT_BASENAMES = frozenset((
    "dockerfile", "makefile", "gnumakefile", "cmakelists.txt", "procfile",
    "gemfile", "rakefile", "vagrantfile", "brewfile", "justfile", "codeowners",
    "license", "licence", "readme", "changelog", "authors", "notice", "copying",
    ".env", ".gitignore", ".gitattributes", ".gitmodules", ".gitconfig",
    ".editorconfig", ".npmrc", ".yarnrc", ".prettierrc", ".eslintrc", ".babelrc",
    ".dockerignore", ".htaccess", ".bashrc", ".zshrc", ".profile", ".vimrc",
    ".nvmrc", ".python-version", ".tool-versions",
))
_TEXT_NAME_PREFIXES = (".env.", "dockerfile.", "makefile.", "license.", "licence.",
                       "license-", "licence-", "copying.", "readme.", "changelog.")

# 流式预览的 Content-Type（媒体类与 web_streams._VIDEO_MIME 同口径，
# 文档 / 代码类是文件页的补充；.ts 按代码给 text/plain）
_MIME = {
    ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".jfif": "image/jpeg",
    ".png": "image/png", ".gif": "image/gif", ".webp": "image/webp",
    ".bmp": "image/bmp", ".svg": "image/svg+xml", ".ico": "image/x-icon",
    ".avif": "image/avif", ".heic": "image/heic", ".heif": "image/heif",
    ".tif": "image/tiff", ".tiff": "image/tiff", ".tga": "image/x-tga",
    ".psd": "image/vnd.adobe.photoshop",
    ".mp4": "video/mp4", ".m4v": "video/mp4", ".webm": "video/webm",
    ".mov": "video/quicktime", ".mkv": "video/x-matroska", ".avi": "video/x-msvideo",
    ".flv": "video/x-flv", ".wmv": "video/x-ms-wmv",
    ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".wav": "audio/wav",
    ".aac": "audio/aac", ".flac": "audio/flac", ".opus": "audio/ogg",
    ".ogg": "audio/ogg", ".wma": "audio/x-ms-wma",
    ".pdf": "application/pdf",
    ".epub": "application/epub+zip",
    ".ttf": "font/ttf", ".otf": "font/otf", ".woff": "font/woff", ".woff2": "font/woff2",
    ".stl": "model/stl", ".obj": "text/plain; charset=utf-8",
    ".glb": "model/gltf-binary", ".gltf": "model/gltf+json",
    ".parquet": "application/octet-stream",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xls": "application/vnd.ms-excel",
    ".doc": "application/msword",
    ".rtf": "application/rtf",
    ".odt": "application/vnd.oasis.opendocument.text",
    ".ods": "application/vnd.oasis.opendocument.spreadsheet",
    ".odp": "application/vnd.oasis.opendocument.presentation",
    ".zip": "application/zip",
    ".jar": "application/java-archive", ".war": "application/java-archive",
    ".apk": "application/vnd.android.package-archive",
    ".whl": "application/zip", ".vsix": "application/zip", ".xpi": "application/zip",
    ".ipa": "application/zip", ".nupkg": "application/zip", ".egg": "application/zip",
    ".rar": "application/vnd.rar",
    ".tar": "application/x-tar",
    ".gz": "application/gzip",
    ".tgz": "application/gzip",
    ".bz2": "application/x-bzip2",
    ".tbz": "application/x-bzip2",
    ".tbz2": "application/x-bzip2",
    ".xz": "application/x-xz",
    ".txz": "application/x-xz",
    ".7z": "application/x-7z-compressed",
}
_TEXT_MIMES = frozenset((".txt", ".log", ".csv", ".tsv", ".ini", ".cfg", ".conf",
                         ".yml", ".yaml", ".toml", ".md", ".markdown", ".json", ".xml",
                         ".ts"))


def _base_lower(name: str) -> str:
    return os.path.basename(str(name or "")).lower()


def _is_archive_name(name: str) -> bool:
    lower = _base_lower(name)
    if lower.endswith((".tar.gz", ".tar.bz2", ".tar.xz")):
        return True
    return os.path.splitext(lower)[1] in _ARCHIVE_EXTS


def _is_text_name(name: str) -> bool:
    base = _base_lower(name)
    if not base:
        return False
    ext = os.path.splitext(base)[1].lower()
    if ext in _TEXT_EXTS:
        return True
    if base in _TEXT_BASENAMES:
        return True
    return any(base.startswith(prefix) for prefix in _TEXT_NAME_PREFIXES)


def _archive_mime(name: str) -> str:
    lower = _base_lower(name)
    if lower.endswith((".tar.gz", ".tgz")):
        return "application/gzip"
    if lower.endswith((".tar.bz2", ".tbz", ".tbz2")):
        return "application/x-bzip2"
    if lower.endswith((".tar.xz", ".txz")):
        return "application/x-xz"
    return _MIME.get(os.path.splitext(lower)[1], "application/octet-stream")


def mime_for(name: str) -> str:
    ext = os.path.splitext(_base_lower(name))[1]
    if _is_archive_name(name):
        return _archive_mime(name)
    if ext in _TABLE_EXTS:
        if ext == ".csv":
            return "text/csv; charset=utf-8"
        return "text/tab-separated-values; charset=utf-8"
    if ext in _MIME:
        return _MIME[ext]
    if ext in _TEXT_MIMES or _is_text_name(name):
        return "text/plain; charset=utf-8"
    return "application/octet-stream"


def kind_of(name: str) -> str:
    """预览类型注册表：image / video / audio / markdown / office / pdf /
    archive / table / sqlite / font / cert / email / notebook / cad /
    model3d / parquet / text / unknown。
    pdf 含 epub/xps/cbz/fb2（共用 PyMuPDF 分页渲染）；archive 含 zip/jar/apk/whl/tar/7z/rar；
    table 含 csv/tsv/jsonl。"""
    base = _base_lower(name)
    ext = os.path.splitext(base)[1]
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
    if ext in _PAGED_DOC_EXTS:
        return "pdf"
    if ext in _SQLITE_EXTS:
        return "sqlite"
    if ext in _FONT_EXTS:
        return "font"
    if ext in _CERT_EXTS:
        return "cert"
    if ext in _EMAIL_EXTS:
        return "email"
    if ext in _NOTEBOOK_EXTS:
        return "notebook"
    if ext in _CAD_EXTS:
        return "cad"
    if ext in _MODEL3D_EXTS:
        return "model3d"
    if ext in _PARQUET_EXTS:
        return "parquet"
    if ext in _CHM_EXTS:
        return "chm"
    if _is_archive_name(base):
        return "archive"
    if ext in _TABLE_EXTS:
        return "table"
    if _is_text_name(base):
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


def _plain_text_preview(full: str, tail: bool = False) -> dict:
    try:
        text, encoding, size = preview_data.text_window(full, TEXT_MAX_BYTES, tail, _decode_text)
    except (OSError, ValueError) as e:
        raise FileManagerError(400, f"读取失败：{e}") from e
    return {"kind": kind_of(full), "text": text, "encoding": encoding,
            "truncated": size > TEXT_MAX_BYTES, "size": size, "note": ""}


def check_office_budget(full, *, rich=False):
    """在前端排版或后端 XML 解析之前，按解压后的大小限制工作量。"""
    if os.path.getsize(full) > 30 * 1024 * 1024:
        raise FileManagerError(400, "文件超过排版预览上限")
    try:
        with zipfile.ZipFile(full) as archive:
            parts = archive.infolist()
            xml_size = sum(i.file_size for i in parts if i.filename.lower().endswith((".xml", ".rels")))
            if (len(parts) > 5000 or xml_size > 16 * 1024 * 1024
                    or sum(i.file_size for i in parts) > 128 * 1024 * 1024):
                raise FileManagerError(400, "文档解压后过大，请用默认程序打开")
            if rich and (xml_size > 4 * 1024 * 1024 or sum(
                    i.filename.startswith("ppt/slides/slide") and i.filename.endswith(".xml")
                    for i in parts) > 60):
                raise FileManagerError(400, "复杂文档仅显示提取文本")
    except (OSError, zipfile.BadZipFile) as exc:
        raise FileManagerError(400, "文档格式无效或已加密") from exc


def _office_text_preview(full: str) -> dict:
    from . import preview_extra
    from .compare import (
        CompareError, extract_docx_text, extract_pptx_text, extract_xlsx_text)
    size = os.path.getsize(full)
    if size > OFFICE_MAX_BYTES:
        mb = OFFICE_MAX_BYTES // (1024 * 1024)
        raise FileManagerError(400, f"文档超过 {mb}MB，暂不支持预览")
    ext = os.path.splitext(full)[1].lower()
    try:
        if ext == ".rtf":
            return preview_extra.read_rtf_preview(full, max_chars=OFFICE_PREVIEW_MAX_CHARS)
        if ext in (".odt", ".odp"):
            return preview_extra.read_odf_text_preview(full, max_chars=OFFICE_PREVIEW_MAX_CHARS)
        if ext == ".doc":
            return preview_extra.read_doc_preview(full, max_chars=OFFICE_PREVIEW_MAX_CHARS)
    except preview_extra.PreviewExtraError as e:
        raise FileManagerError(e.status, e.message) from e
    extractor = {".docx": extract_docx_text, ".pptx": extract_pptx_text,
                 ".xlsx": extract_xlsx_text}.get(ext)
    if extractor is None:
        raise FileManagerError(400, f"暂不支持 {ext} 的文本提取预览")
    check_office_budget(full)
    try:
        text = extractor(full)
    except CompareError as e:
        raise FileManagerError(e.status, e.message) from e
    truncated = len(text) > OFFICE_PREVIEW_MAX_CHARS
    return {"kind": "office", "text": text[:OFFICE_PREVIEW_MAX_CHARS], "encoding": "",
            "truncated": truncated, "size": size,
            "note": "提取文本预览（非原始排版），完整内容请用默认程序打开"}


def read_text_preview(path, *, tail=False) -> dict:
    """文本类预览：纯文本 / Markdown / CSV / SVG / 源码切原文直接读，Office 走提取。"""
    full = resolve_file(path)
    kind = kind_of(full)
    ext = os.path.splitext(full)[1].lower()
    if kind == "office":
        return _office_text_preview(full)
    if kind not in ("text", "markdown", "table", "email", "notebook", "cert") and ext != ".svg":
        raise FileManagerError(400, "该文件类型不支持文本预览")
    return _plain_text_preview(full, tail)


XLSX_RENDER_MAX = 20 * 1024 * 1024   # xlsx 网格预览的源文件大小上限
XLSX_PREVIEW_ROWS = 300              # 每表最多预览行数
XLSX_PREVIEW_COLS = 40               # 每行最多预览列数
XLSX_PREVIEW_SHEETS = 8              # 最多预览的工作表数


def read_xlsx_preview(path) -> dict:
    """表格网格预览：支持 .xlsx（OOXML）、.xls（xlrd）、.ods（OpenDocument）。"""
    full = resolve_file(path)
    ext = os.path.splitext(full)[1].lower()
    if ext in (".xls", ".ods"):
        from . import preview_extra
        try:
            return preview_extra.read_xls_preview(full) if ext == ".xls" else preview_extra.read_ods_preview(full)
        except preview_extra.PreviewExtraError as e:
            raise FileManagerError(e.status, e.message) from e
    size = os.path.getsize(full)
    if size > XLSX_RENDER_MAX:
        mb = XLSX_RENDER_MAX // (1024 * 1024)
        raise FileManagerError(400, f"表格超过 {mb}MB，暂不支持网格预览，可「打开」查看")
    from .compare import CompareError, xlsx_sheets
    check_office_budget(full)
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


def _sniff_delimiter(text: str, full: str) -> str:
    """嗅探分隔符；样本不足/无法判定时按扩展名回落（.tsv/.tab → 制表符）。"""
    ext = os.path.splitext(full)[1].lower()
    default = "\t" if ext in (".tsv", ".tab") else ","
    sample = text[:65536]
    if not sample.strip():
        return default
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return default


def read_table_preview(path, *, sample=False) -> dict:
    """界面仅解析前缀。需要准确总行数的 CSV 调用方保留原来的整表计数。"""
    full = resolve_file(path)
    if kind_of(full) != "table":
        raise FileManagerError(400, "该文件类型不支持表格预览")
    json_lines = full.lower().endswith((".jsonl", ".ndjson"))
    count_all = not sample and not json_lines
    limit = TABLE_MAX_BYTES if count_all else preview_data.TABLE_SAMPLE
    if count_all and os.path.getsize(full) > limit:
        raise FileManagerError(400, f"表格超过 {limit // (1024 * 1024)}MB，无法统计全部行数")
    try:
        text, encoding, size = preview_data.text_window(full, limit, False, _decode_text)
        delimiter = None if json_lines else _sniff_delimiter(text, full)
        sheet = preview_data.table_sample(text, delimiter, size > limit, TABLE_PREVIEW_ROWS,
                                          TABLE_PREVIEW_COLS, count_all=count_all)
    except (csv.Error, OSError, ValueError, RecursionError) as exc:
        raise FileManagerError(400, f"表格解析失败：{exc}") from exc
    return {"sheets": [sheet], "sheet_total": 1, "delimiter": delimiter, "encoding": encoding}


# ---------- 压缩包清单（zip / tar 系 / gz / bz2 / xz / 7z） ----------

def _archive_format(full: str) -> str:
    lower = full.lower()
    ext = os.path.splitext(lower)[1]
    if ext in _ZIP_LIKE_ARCHIVE_EXTS:
        return ext.lstrip(".").upper()
    if lower.endswith((".tar.gz", ".tgz")):
        return "TAR.GZ"
    if lower.endswith((".tar.bz2", ".tbz2", ".tbz")):
        return "TAR.BZ2"
    if lower.endswith((".tar.xz", ".txz")):
        return "TAR.XZ"
    if lower.endswith(".tar"):
        return "TAR"
    if lower.endswith(".7z"):
        return "7Z"
    if lower.endswith(".rar"):
        return "RAR"
    if lower.endswith(".gz"):
        return "GZ"
    if lower.endswith(".bz2"):
        return "BZ2"
    if lower.endswith(".xz"):
        return "XZ"
    return "压缩包"


def _zip_entries(full: str) -> tuple:
    from .preview_extra import decode_zip_name
    try:
        with zipfile.ZipFile(full) as zf:
            infos = zf.infolist()
            total = len(infos)
            entries = []
            for info in infos[:ZIP_ENTRY_MAX]:
                decoded = decode_zip_name(info)
                entries.append({
                    "name": decoded,
                    "is_dir": decoded.endswith("/"),
                    "size": info.file_size,
                    "compressed": info.compress_size,
                })
    except (zipfile.BadZipFile, OSError) as e:
        raise FileManagerError(400, f"不是有效的 zip 压缩包：{e}") from e
    return total, entries


def _tar_entries(full: str) -> tuple:
    """tar / tar.gz / tar.bz2 / tar.xz 共用：只读成员元数据，不解压任何内容。"""
    total = 0
    entries = []
    try:
        with tarfile.open(full, "r:*") as tf:
            for info in tf:
                total += 1
                if len(entries) >= ZIP_ENTRY_MAX:
                    continue
                name = info.name
                if info.isdir() and not name.endswith("/"):
                    name += "/"
                entries.append({"name": name, "is_dir": info.isdir(),
                                "size": None if info.isdir() else info.size,
                                "compressed": None})
    except (tarfile.TarError, OSError, EOFError, lzma.LZMAError) as e:
        raise FileManagerError(400, f"不是有效的 tar 压缩包：{e}") from e
    return total, entries


def _gzip_original_name(head: bytes) -> str:
    """读 gzip 头里的 FNAME（原始文件名）；没有就返回空串。"""
    if len(head) < 10 or head[:2] != b"\x1f\x8b":
        return ""
    flags = head[3]
    pos = 10
    if flags & 0x04:   # FEXTRA
        if pos + 2 > len(head):
            return ""
        xlen = head[pos] | (head[pos + 1] << 8)
        pos += 2 + xlen
    if not flags & 0x08:   # FNAME
        return ""
    end = head.find(b"\x00", pos)
    if end <= pos:
        return ""
    raw_name = head[pos:end]
    for enc in ("utf-8", "gb18030", "latin-1"):
        try:
            return raw_name.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw_name.decode("latin-1", "replace")


def _gzip_entries(full: str) -> tuple:
    size = os.path.getsize(full)
    try:
        with open(full, "rb") as f:
            head = f.read(4096)
            tail = b""
            if size >= 4:
                f.seek(-4, os.SEEK_END)
                tail = f.read(4)
    except OSError as e:
        raise FileManagerError(400, f"读取压缩包失败：{e}") from e
    if len(head) < 10 or head[:2] != b"\x1f\x8b":
        raise FileManagerError(400, "不是有效的 gzip 压缩包")
    name = (_gzip_original_name(head) or os.path.basename(full)[:-3]
            or os.path.basename(full))
    # ISIZE 是解压后大小对 2^32 取模：>4GB 的条目会不准，但不影响列表预览
    raw_size = int.from_bytes(tail, "little") if len(tail) == 4 else None
    return 1, [{"name": name, "is_dir": False, "size": raw_size, "compressed": size}]


def _single_compressed_entries(full: str, suffix: str) -> tuple:
    """单文件 bz2/xz：没有可靠的原始文件名与大小，按去掉后缀的名字展示。"""
    try:
        with open(full, "rb") as f:
            head = f.read(6)
    except OSError as e:
        raise FileManagerError(400, f"读取压缩包失败：{e}") from e
    if suffix == ".bz2":
        valid = len(head) >= 4 and head[:3] == b"BZh" and 0x31 <= head[3] <= 0x39
    else:
        valid = head == b"\xfd7zXZ\x00"
    if not valid:
        raise FileManagerError(400, f"不是有效的 {suffix[1:]} 压缩包")
    name = os.path.basename(full)
    if name.lower().endswith(suffix):
        name = name[:-len(suffix)]
    return 1, [{"name": name or os.path.basename(full), "is_dir": False,
                "size": None, "compressed": os.path.getsize(full)}]


def _seven_zip_entries(full: str) -> tuple:
    try:
        import py7zr
    except ImportError as e:
        raise FileManagerError(
            400, "7z 预览需要安装 py7zr：pip install py7zr（装完重开日迹）") from e
    try:
        with py7zr.SevenZipFile(full, mode="r") as zf:
            infos = zf.list()
    except Exception as e:   # py7zr 的异常层级随版本变动，统一转中文 4xx 并留日志
        log.warning("7z 清单读取失败：%s（%s）", full, e)
        if e.__class__.__name__ == "PasswordRequired":
            raise FileManagerError(400, "7z 压缩包已加密，暂不支持预览") from e
        raise FileManagerError(400, f"不是有效的 7z 压缩包：{e}") from e
    total = len(infos)
    entries = []
    for info in infos[:ZIP_ENTRY_MAX]:
        name = info.filename
        if info.is_directory and not name.endswith("/"):
            name += "/"
        entries.append({"name": name, "is_dir": bool(info.is_directory),
                        "size": None if info.is_directory else info.uncompressed,
                        "compressed": info.compressed})
    return total, entries


def list_archive(path) -> dict:
    """压缩包清单：文件名 / 原大小 / 压缩后大小（只读元数据，不涉解压炸弹）。"""
    full = resolve_file(path)
    lower = full.lower()
    ext = os.path.splitext(lower)[1]
    can_peek = False
    if ext in _ZIP_LIKE_ARCHIVE_EXTS:
        total, entries = _zip_entries(full)
        can_peek = True
    elif lower.endswith(".7z"):
        total, entries = _seven_zip_entries(full)
        can_peek = True
    elif lower.endswith(".rar"):
        from . import preview_extra
        try:
            total, entries = preview_extra.list_rar_entries(full, max_entries=ZIP_ENTRY_MAX)
        except preview_extra.PreviewExtraError as e:
            raise FileManagerError(e.status, e.message) from e
        can_peek = preview_extra._find_rar_cli()[0] == "7z"
    elif lower.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tbz",
                         ".tar.xz", ".txz")):
        total, entries = _tar_entries(full)
        can_peek = True
    elif lower.endswith(".gz"):
        total, entries = _gzip_entries(full)
    elif lower.endswith(".bz2"):
        total, entries = _single_compressed_entries(full, ".bz2")
    elif lower.endswith(".xz"):
        total, entries = _single_compressed_entries(full, ".xz")
    else:
        raise FileManagerError(400, "该压缩格式暂不支持预览")
    for item in entries:
        item["kind"] = "dir" if item.get("is_dir") else kind_of(item.get("name") or "")
    return {"format": _archive_format(full), "entries": entries, "total": total,
            "truncated": max(0, total - len(entries)), "can_peek": can_peek}


def _call_extra(fn, *args, **kwargs):
    from . import preview_extra
    try:
        return fn(*args, **kwargs)
    except preview_extra.PreviewExtraError as e:
        raise FileManagerError(e.status, e.message) from e


def read_sqlite_preview(path, table: str = "") -> dict:
    from . import preview_extra
    return _call_extra(preview_extra.read_sqlite_preview, resolve_file(path), table=table)


def read_cert_preview(path) -> dict:
    from . import preview_extra
    return _call_extra(preview_extra.read_cert_preview, resolve_file(path))


def read_eml_preview(path) -> dict:
    from . import preview_extra
    return _call_extra(preview_extra.read_eml_preview, resolve_file(path))


def read_ipynb_preview(path) -> dict:
    from . import preview_extra
    return _call_extra(preview_extra.read_ipynb_preview, resolve_file(path))


def render_dxf_preview(path) -> dict:
    from . import preview_extra
    return _call_extra(preview_extra.render_dxf_preview, resolve_file(path))


def read_archive_entry(path, entry: str, page: str = "") -> dict:
    from . import preview_extra
    return _call_extra(preview_extra.read_archive_entry, resolve_file(path), entry, page=page)


def stage_archive_entry(path, entry: str) -> str:
    from . import preview_extra
    return _call_extra(preview_extra.stage_archive_entry, resolve_file(path), entry)


def read_chm_preview(path, page: str = "") -> dict:
    from . import preview_extra
    return _call_extra(preview_extra.read_chm_preview, resolve_file(path), page=page)


def read_image_meta(path) -> dict:
    from . import preview_extra
    return _call_extra(preview_extra.read_image_meta, resolve_file(path))


def read_media_probe(path) -> dict:
    from . import preview_extra
    return _call_extra(preview_extra.read_media_probe, resolve_file(path))


def render_media_sheet(path) -> bytes:
    from . import preview_extra
    return _call_extra(preview_extra.render_media_sheet, resolve_file(path))


def read_dir_summary(path) -> dict:
    from . import preview_extra
    return _call_extra(preview_extra.read_dir_summary, resolve_dir(path), kind_of)


def read_binary_preview(path, offset: int = 0) -> dict:
    from . import preview_extra
    return _call_extra(preview_extra.read_binary_preview, resolve_file(path), offset=offset)


def list_zip(path) -> dict:
    """旧名兼容：压缩包清单统一走 list_archive（/api/files/zip 路径仍可用）。"""
    return list_archive(path)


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
        zoom = max(0.5, min(4.0, float(zoom or 1.5)))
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
        target = doc.load_page(page - 1)
        width, height = max(target.rect.width, 1), max(target.rect.height, 1)
        zoom = min(zoom, (8000000 / (width * height)) ** 0.5, 8192 / max(width, height))
        pix = target.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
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


def touch_file(base_dir, name: str, content: str = "") -> dict:
    """在指定目录新建空白/文本文件（重名自动加 (2)，绝不覆盖）。"""
    base = resolve_dir(base_dir)
    dest = _unique_dest(os.path.join(base, validate_name(name)))
    try:
        with open(dest, "w", encoding="utf-8") as f:
            if content:
                f.write(content)
    except OSError as e:
        raise FileManagerError(400, f"新建文件失败：{e}") from e
    return {"path": dest, "name": os.path.basename(dest)}


def _safe_extract_member(base_dir: str, rel_name: str) -> str:
    """校验解压成员目标路径，严格阻断 zip-slip 路径穿越与盘符绝对路径。"""
    norm = str(rel_name or "").replace("\\", "/").lstrip("/")
    if not norm or "\x00" in norm:
        raise FileManagerError(400, "压缩包包含非法文件名")
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if any(p == ".." or ":" in p for p in parts):
        raise FileManagerError(400, f"压缩包包含不安全路径：{rel_name}")
    dest = os.path.abspath(os.path.join(base_dir, *parts))
    if not _is_under(dest, base_dir):
        raise FileManagerError(400, f"压缩包路径越界：{rel_name}")
    return dest


def _archive_stem(path: str) -> str:
    name = os.path.basename(path)
    low = name.lower()
    for suf in (".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tbz2", ".txz", ".zip", ".tar", ".7z"):
        if low.endswith(suf):
            return name[: -len(suf)] or "extracted"
    return os.path.splitext(name)[0] or "extracted"


def extract_archive(path, mode: str = "subfolder", dst_dir: str | None = None,
                    check_dest=None) -> dict:
    """安全解压 zip / tar 系 / 7z（可选 py7zr）。mode=subfolder 解压到同名新文件夹；here 解压到当前目录。
    check_dest(abs_path) 为可选写闸回调，用于在盘符根等场景逐项拦截系统/凭据目录。"""
    src = resolve_file(path)
    parent = resolve_dir(dst_dir) if dst_dir else os.path.dirname(src)
    if mode == "subfolder":
        target = _unique_dest(os.path.join(parent, validate_name(_archive_stem(src))))
        if check_dest:
            check_dest(target)
        os.makedirs(target, exist_ok=True)
    else:
        target = parent

    def _guard(dest_path: str):
        if check_dest:
            check_dest(dest_path)

    low = src.lower()
    extracted_paths: list[str] = []
    max_files = 10000
    try:
        if zipfile.is_zipfile(src):
            from .preview_extra import decode_zip_name
            with zipfile.ZipFile(src, "r") as zf:
                infos = zf.infolist()
                if len(infos) > max_files:
                    raise FileManagerError(400, f"压缩包文件过多（超过 {max_files} 项）")
                for info in infos:
                    out_p = _safe_extract_member(target, decode_zip_name(info))
                    _guard(out_p)
                    if info.is_dir():
                        os.makedirs(out_p, exist_ok=True)
                        continue
                    os.makedirs(os.path.dirname(out_p), exist_ok=True)
                    final_p = _unique_dest(out_p) if mode == "here" else out_p
                    with zf.open(info, "r") as rf, open(final_p, "wb") as wf:
                        shutil.copyfileobj(rf, wf, length=1024 * 1024)
                    extracted_paths.append(final_p)
        elif low.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")):
            with tarfile.open(src, "r:*") as tf:
                members = tf.getmembers()
                if len(members) > max_files:
                    raise FileManagerError(400, f"压缩包文件过多（超过 {max_files} 项）")
                for m in members:
                    if m.issym() or m.islnk() or m.isdev():
                        continue  # 跳过符号链接/设备节点，防逃逸
                    out_p = _safe_extract_member(target, m.name)
                    _guard(out_p)
                    if m.isdir():
                        os.makedirs(out_p, exist_ok=True)
                    elif m.isfile():
                        os.makedirs(os.path.dirname(out_p), exist_ok=True)
                        final_p = _unique_dest(out_p) if mode == "here" else out_p
                        rf = tf.extractfile(m)
                        if rf is not None:
                            with rf, open(final_p, "wb") as wf:
                                shutil.copyfileobj(rf, wf, length=1024 * 1024)
                            extracted_paths.append(final_p)
        elif low.endswith(".7z"):
            try:
                import py7zr
            except ImportError as e:
                raise FileManagerError(400, "解压 7z 需要 py7zr：pip install py7zr") from e
            with py7zr.SevenZipFile(src, mode="r") as z:
                names = z.getnames()
                if len(names) > max_files:
                    raise FileManagerError(400, f"压缩包文件过多（超过 {max_files} 项）")
                for nm in names:
                    _guard(_safe_extract_member(target, nm))
                z.extractall(path=target)
                extracted_paths = [os.path.join(target, nm) for nm in names[:200]]
        else:
            raise FileManagerError(400, "暂仅支持解压 zip / tar(.gz/.bz2/.xz) / 7z 格式")
    except FileManagerError:
        raise
    except RuntimeError as e:
        raise FileManagerError(400, f"解压失败（可能已加密或损坏）：{e}") from e
    except Exception as e:
        if type(e).__name__ == "ApiError":
            raise
        raise FileManagerError(400, f"解压失败：{e}") from e

    return {
        "ok": True,
        "dest": target,
        "count": len(extracted_paths),
        "paths": extracted_paths[:200],
    }


def _ensure_orig_ext(name: str, src: str) -> str:
    """没填后缀就自动补回原后缀（2026-10 用户口径：防止手滑把 .txt/.md 改丢）；
    显式给了后缀则尊重用户。plan_renames 的预览渲染完也过这一遍——预览名必须
    就是最终落盘名（2026-10 缺陷：report{ext} 模板预览 reporttxt、实改却落盘
    reporttxt.txt，两端各写一份「补后缀」就是这么分叉的）。"""
    orig_ext = os.path.splitext(os.path.basename(src))[1]
    if orig_ext and not os.path.splitext(name)[1]:
        return name + orig_ext
    return name


def rename(path, new_name: str) -> dict:
    src = clean_path(path)
    if not os.path.lexists(src):
        raise FileManagerError(404, f"路径不存在：{src}")
    name = validate_name(new_name)
    # 校验先行：空名 / 尾点照旧报错，不会被补成 ".txt" 洗成合法名。
    name = validate_name(_ensure_orig_ext(name, src))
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
    {mode: template|replace, template, find, replace, use_regex, start, step, pad}。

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
            if mode == "replace":
                if not find:
                    raise FileManagerError(400, "请填写要查找的内容")
                if use_regex:
                    try:
                        new_stem = re.sub(find, repl, stem)
                    except re.error as e:
                        # 非法正则是行级输入错误，报这一行就好——穿透成 500
                        # 只会让人看到「服务器内部错误」，不知道是哪填错了
                        raise FileManagerError(400, f"正则表达式无效：{e}") from e
                else:
                    new_stem = stem.replace(find, repl)
                new_name = new_stem + ext
            else:
                date_str = time.strftime(
                    "%Y-%m-%d", time.localtime((item.get("mtime") or 0) / 1000))
                parent = os.path.basename(os.path.dirname(path))
                new_name = _render_template(template, stem, ext,
                                            str(num).zfill(pad), date_str, parent)
                num += step
            # 与 rename() 同一份补后缀规则：预览名 = 最终落盘名（见 _ensure_orig_ext）
            new_name = _ensure_orig_ext(new_name, name)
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


# FOF_* 位：ALLOWUNDO 进回收站 | NOCONFIRMATION 不逐项问 | SILENT 不显示进度 |
# NOERRORUI 不弹错误 | WANTNUKEWARNING（0x2000）必须加——ALLOWUNDO 的语义是
# 「可能才进回收站」：回收站放不下 / 超配额时 shell 会直接销毁文件，而
# NOCONFIRMATION 会把「是否永久删除」的警告吞掉；0x2000 正是为此存在（文档注明
# 它 partially overrides FOF_NOCONFIRMATION），让用户还有一次拦住销毁的机会。
# 真机超配额时的具体表现留给用户验收。
_RECYCLE_FLAGS = 0x40 | 0x10 | 0x4 | 0x400 | 0x2000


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
    op.fFlags = _RECYCLE_FLAGS
    res = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if res != 0:
        raise FileManagerError(400, f"无法移入回收站（错误码 {res & 0xFFFF}）")
    # WANTNUKEWARNING 下用户点「否」就走这里：报「已取消」，绝不假装删除成功
    if op.fAnyOperationsAborted:
        raise FileManagerError(400, "回收站操作被取消（未删除）")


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
# 目录内每多少条查一次停止：十万级条目的目录要能及时收尾（2026-10 停止无响应反馈）
STOP_CHECK_EVERY = 200


def content_exts() -> frozenset:
    """内容索引可摄取的扩展名（不带点）——从预览注册表派生，别再抄一份。"""
    return frozenset(ext.lstrip(".") for ext in (_TEXT_EXTS | _MARKDOWN_EXTS))


def read_text_snippet(path, max_chars: int = CONTENT_SNIPPET_CHARS) -> str:
    """内容索引用：文本 / Markdown 文件的前 N 字符。

    二进制（含 NUL 嗅探）/ 超大（>2MB）/ 读失败都返回空串——索引摄取不能
    因为个别文件挂掉，这里刻意不抛异常；截断按字符数（不是字节数）。
    """
    if kind_of(path) not in ("text", "markdown", "table"):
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


def _file_sha1(path: str, head_tail: bool = False, should_stop=None) -> str:
    """算 SHA1；should_stop 命中时返回空串（空文件的 sha1 也非空，空串只能表示未算完）。
    全量哈希按 1MB 分块查停止，几 GB 的大文件也能在用户点停止后很快退出。"""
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
                if should_stop and should_stop():
                    return ""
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
        for pos, entry in enumerate(entries):
            # 目录边界之外再分段查停止：大目录不能整棵走完才响应（同索引扫描口径）
            if should_stop and pos and pos % STOP_CHECK_EVERY == 0 and should_stop():
                stats["stopped"] = True
                break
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
            # 大目录的进度也要走（只在目录收尾时回报会让计数看着卡住）
            if on_progress and stats["scanned"] % 400 == 0:
                on_progress(stats["scanned"], current)
        if stats["stopped"]:
            break
        if on_progress:
            on_progress(stats["scanned"], current)
    groups = []
    for size, paths in by_size.items():
        if stats["stopped"] or (should_stop and should_stop()):
            stats["stopped"] = True
            break
        if len(paths) < 2:
            continue
        partial = {}
        for p in paths:
            if should_stop and should_stop():
                stats["stopped"] = True
                break
            try:
                digest = _file_sha1(p, head_tail=True)
                stats["hashed"] += 1
            except OSError:
                continue
            partial.setdefault(digest, []).append(p)
            if on_progress and stats["hashed"] % 50 == 0:
                on_progress(stats["scanned"], p)
        if stats["stopped"]:
            break
        for same in partial.values():
            if len(same) < 2:
                continue
            by_full = {}
            for p in same:
                if should_stop and should_stop():
                    stats["stopped"] = True
                    break
                try:
                    digest = _file_sha1(p, should_stop=should_stop)
                except OSError:
                    continue
                if not digest:          # 大文件哈希读到一半被停止
                    stats["stopped"] = True
                    break
                by_full.setdefault(digest, []).append(p)
            if stats["stopped"]:
                break
            for digest, dup_paths in by_full.items():
                if len(dup_paths) >= 2:
                    groups.append({"size": size, "hash": digest, "paths": dup_paths})
        if stats["stopped"]:
            break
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
