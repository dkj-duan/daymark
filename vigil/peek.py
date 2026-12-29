"""全局文件预览（Quick Look）：资源管理器选中文件按空格即预览。

依赖方向：hotkey / api / desktop → peek →（可选）comtypes。
comtypes 缺失时 selected_file() 返回 None（热键空转），主路径不受影响。

三段职责：
- classify：预览类型判定（纯函数）；
- peek_context：Space 该不该触发的**微秒级**前台判定（ctypes，跑在低级
  键盘钩子回调里，绝不许碰 COM/磁盘——阻塞钩子会拖慢全系统键盘）；
- selected_file：COM 读资源管理器选中项（comtypes 懒加载，只在触发后的
  工作线程里调用）。

CURRENT 是进程内共享的「当前预览目标」：桌面壳按 Space 时写入，
预览页加载 / vigil-reshow 重显时经 /api/peek/current 读出。
"""
from __future__ import annotations

import ctypes
import logging
import os
import threading
import time

log = logging.getLogger("vigil.peek")

CURRENT: dict = {"path": "", "paths": [], "index": 0, "at": 0.0}
_SEQUENCE_LOCK = threading.RLock()
_SEQUENCE_LIMIT = 20000
_sequence_cache = None

# 关闭回调：桌面壳注入（PeekPopup 的隐藏复用 hide）；预览页的 Esc/空格
# 走 HTTP /api/peek/dismiss → 这里 → hide——fetch 不经过 WebView 输入
# 焦点与 pywebview 桥，是复用窗焦点丢失时仍然可靠的独立通道。
_dismiss_cb = None

# 自己预览窗的句柄（PeekPopup 注册）：前台是它时空格必须放行给页面
# （视频/音频的播放暂停）——不注册这条，预览悬浮在资源管理器上方时
# 钩子会按「前台是 Explorer」吞键触发 Quake 收起（2026-10-25 真机）。
_OWN_HWND = {"hwnd": None}

# 预览窗是否活着（desktop 注入）：活着时空格无条件放行——预览在屏期间
# 钩子完全不参与空格，媒体控制 100% 归页面，物理消除「空格关窗」。
_alive_fn = None


def set_alive_fn(fn) -> None:
    global _alive_fn
    _alive_fn = fn


def set_own_hwnd(hwnd) -> None:
    _OWN_HWND["hwnd"] = hwnd


def set_dismiss(fn) -> None:
    global _dismiss_cb
    _dismiss_cb = fn


def dismiss() -> bool:
    fn = _dismiss_cb
    if fn is None:
        return False
    try:
        return bool(fn())
    except Exception:
        log.exception("关闭预览窗失败")
        return False

# 前台窗口类 → 是不是资源管理器（主窗口 / 旧式窗口两种）
_EXPLORER_CLASSES = {"CabinetWClass", "ExploreWClass"}
# 焦点控件是这些「编辑类」时空格是在打字（搜索框/重命名/地址栏），别抢
_EDIT_CLASSES = {"Edit", "RICHEDIT50W", "SEARCHBOX", "msctls_textbox32"}

# 这些修饰键按着时空格是组合键的一部分（Ctrl+Alt+Space 召唤启动器、
# Ctrl+Space 输入法中英切换、Shift+Space 全半角、Alt+Space 窗口菜单），
# 钩子必须放行：低级键盘钩子先于 RegisterHotKey 看到按键，吞掉空格后
# 组合永远凑不齐，对方的快捷键就废了（2026-10-28 用户实撞：设置了
# Ctrl+Alt+Space 呼出启动器，在资源管理器里按它弹出的是预览）。
_MODIFIER_VKS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift Ctrl Alt LWin RWin


def modifier_keys_down() -> bool:
    """任一修饰键（Shift/Ctrl/Alt/Win）正处于物理按下状态。

    GetAsyncKeyState 是纳秒级查询，跑在低级键盘钩子回调里安全
    （与 peek_context 的 GetGUIThreadInfo 同级别，不碰 COM/磁盘）。"""
    if os.name != "nt":
        return False
    try:
        u32 = ctypes.windll.user32
        for vk in _MODIFIER_VKS:
            if u32.GetAsyncKeyState(vk) & 0x8000:
                return True
    except Exception:
        # 查询失败按「未按下」处理：宁可误触发预览，不能让空格在
        # 资源管理器里彻底没反应（与 should_swallow 拿不到焦点细节同口径）
        log.debug("修饰键状态查询失败（按未按下处理）", exc_info=True)
    return False

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico",
               ".avif", ".tif", ".tiff", ".svg", ".heic", ".heif",
               ".cr2", ".nef", ".arw", ".dng", ".orf", ".rw2", ".pef", ".raf"}
_VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".m4v", ".avi", ".ts",
               ".flv", ".wmv", ".rmvb", ".rm", ".3gp", ".mpg", ".mpeg"}
_AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".opus", ".ogg",
               ".wma", ".ape", ".aiff", ".aif"}
_TEXT_EXTS = {".txt", ".log", ".md", ".markdown", ".json", ".py", ".js", ".jsx",
              ".ts", ".tsx", ".html", ".htm", ".css", ".xml", ".yml", ".yaml",
              ".ini", ".toml", ".cfg", ".conf", ".csv", ".tsv", ".bat", ".cmd",
              ".ps1", ".sh", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".go",
              ".rs", ".rb", ".php", ".sql", ".vue", ".dart", ".lua",
              ".diff", ".patch"}


_ARCHIVE_EXTS = {".zip", ".rar", ".7z", ".tar", ".gz", ".tgz", ".bz2", ".tbz2",
                 ".xz", ".txz", ".zst", ".cab", ".iso", ".jar", ".war", ".whl",
                 ".apk", ".vsix", ".xpi", ".ipa", ".nupkg", ".egg"}
_TABLE_EXTS = {".csv", ".tsv", ".tab", ".jsonl", ".ndjson", ".parquet"}
_DOC_EXTS = {".docx", ".doc", ".rtf", ".odt", ".chm"}
_SLIDE_EXTS = {".pptx", ".ppt", ".odp"}
_SHEET_EXTS = {".xlsx", ".xls", ".ods"}
_PAGED_EXTS = {".pdf", ".epub", ".xps", ".oxps", ".cbz", ".fb2"}
_SQLITE_EXTS = {".db", ".sqlite", ".sqlite3", ".db3"}
_FONT_EXTS = {".ttf", ".otf", ".woff", ".woff2"}
_CERT_EXTS = {".pem", ".crt", ".cer", ".der"}
_EMAIL_EXTS = {".eml", ".msg"}
_NOTEBOOK_EXTS = {".ipynb"}
_CAD_EXTS = {".dxf"}
_MODEL3D_EXTS = {".stl", ".obj", ".glb", ".gltf"}

# 各文件类型的默认预览逻辑尺寸（参考 macOS Quick Look / PowerToys Peek）：
# 大画幅看图/看表/3D/CAD、偏高看 PDF/Word/电子书、16:9 看视频/PPT、紧凑卡片听音频/看证书。
_DEFAULT_SIZES = {
    "image": (1240, 860),
    "video": (1280, 780),
    "pdf": (1160, 920),
    "docx": (1080, 880),
    "pptx": (1280, 820),
    "xlsx": (1340, 840),
    "table": (1340, 840),
    "sqlite": (1360, 860),
    "cad": (1320, 860),
    "model3d": (1240, 840),
    "notebook": (1200, 880),
    "email": (1080, 820),
    "font": (1020, 720),
    "cert": (920, 700),
    "text": (1140, 840),
    "archive": (1060, 760),
    "audio": (680, 380),
    "other": (820, 620),
}
_PEEK_CHROME_W = 28
_PEEK_CHROME_H = 132   # 标题栏 + 工具栏 + 底栏占用的逻辑高度


def classify(path: str) -> str:
    """文件 → 预览粗类型：image/video/audio/pdf/text/office/other。

    钩子侧粗判用（决定 CURRENT 是否值得记）；预览页的真实分类以
    file_manager.kind_of 为准（载荷里给，FmPreview 的注册表）。text
    吸收 fm 的 markdown/table——空格触发不需要区分渲染形态。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in _IMAGE_EXTS or ext in (".tif", ".tiff", ".psd", ".tga"):
        return "image"
    if ext in _PAGED_EXTS:
        return "pdf"
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _TEXT_EXTS or ext in (".csv", ".tsv", ".srt", ".ass", ".jsonl", ".ndjson",
                                     ".ipynb", ".eml", ".jsonc", ".har", ".ics", ".http"):
        return "text"
    if ext in _DOC_EXTS or ext in _SLIDE_EXTS or ext in _SHEET_EXTS:
        return "office"
    return "other"


def preview_profile(path: str) -> str:
    """预览窗尺寸档位（比 classify 更细，区分 Word/PPT/Excel/压缩包/数据库/CAD/3D 等）。"""
    ext = os.path.splitext(path or "")[1].lower()
    if ext in _SHEET_EXTS:
        return "xlsx"
    if ext in _SLIDE_EXTS:
        return "pptx"
    if ext in _DOC_EXTS:
        return "docx"
    if ext in _TABLE_EXTS:
        return "table"
    if ext in _SQLITE_EXTS:
        return "sqlite"
    if ext in _CAD_EXTS:
        return "cad"
    if ext in _MODEL3D_EXTS:
        return "model3d"
    if ext in _NOTEBOOK_EXTS:
        return "notebook"
    if ext in _EMAIL_EXTS:
        return "email"
    if ext in _FONT_EXTS:
        return "font"
    if ext in _CERT_EXTS:
        return "cert"
    if ext in _ARCHIVE_EXTS:
        return "archive"
    kind = classify(path or "")
    if kind == "office":
        return "docx"
    return kind


def _read_jpeg_size(f) -> tuple[int, int] | None:
    """只扫描 JPEG 头部 SOF 段获取宽高（遇 SOS 立即停止，不读像素数据）。"""
    import struct
    read_budget = 128 * 1024
    consumed = 2
    while consumed < read_budget:
        byte = f.read(1)
        if not byte:
            return None
        consumed += 1
        while byte == b"\xff":
            byte = f.read(1)
            if not byte:
                return None
            consumed += 1
        marker = byte[0]
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            continue
        if marker == 0xDA:  # SOS：后面是压缩图像流，停止扫描
            return None
        seg_len_b = f.read(2)
        if len(seg_len_b) < 2:
            return None
        consumed += 2
        seg_len = struct.unpack(">H", seg_len_b)[0]
        if seg_len < 2:
            return None
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                      0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            data = f.read(5)
            if len(data) < 5:
                return None
            h, w = struct.unpack(">HH", data[1:5])
            return (w, h) if w > 0 and h > 0 else None
        f.seek(seg_len - 2, os.SEEK_CUR)
        consumed += seg_len - 2
    return None


def _probe_image_size(path: str):
    """微秒级纯字节头解析图片宽高（零 PIL 导入、绝不扫整文件或解码像素）。

    支持 PNG / GIF / BMP / WebP / JPEG；其他格式直接返回 None 走默认大窗，
    绝不拖慢空格呼出速度。"""
    if not path or not os.path.isfile(path):
        return None
    import struct
    try:
        with open(path, "rb") as f:
            head = f.read(32)
            if len(head) < 10:
                return None
            # PNG：IHDR 紧跟 8 字节签名
            if head[:8] == b"\x89PNG\r\n\x1a\n" and len(head) >= 24 and head[12:16] == b"IHDR":
                w, h = struct.unpack(">II", head[16:24])
                return (int(w), int(h)) if w > 0 and h > 0 else None
            # GIF
            if head[:6] in (b"GIF87a", b"GIF89a"):
                w, h = struct.unpack("<HH", head[6:10])
                return (int(w), int(h)) if w > 0 and h > 0 else None
            # BMP
            if head[:2] == b"BM" and len(head) >= 26:
                w, h = struct.unpack("<ii", head[18:26])
                w, h = abs(w), abs(h)
                return (int(w), int(h)) if w > 0 and h > 0 else None
            # WebP
            if head[:4] == b"RIFF" and head[8:12] == b"WEBP" and len(head) >= 30:
                chunk = head[12:16]
                if chunk == b"VP8X":
                    w = 1 + int.from_bytes(head[24:27], "little")
                    h = 1 + int.from_bytes(head[27:30], "little")
                    return (w, h) if w > 0 and h > 0 else None
                if chunk == b"VP8 " and len(head) >= 30:
                    w = struct.unpack("<H", head[26:28])[0] & 0x3FFF
                    h = struct.unpack("<H", head[28:30])[0] & 0x3FFF
                    return (w, h) if w > 0 and h > 0 else None
                if chunk == b"VP8L" and len(head) >= 25:
                    bits = struct.unpack("<I", head[21:25])[0]
                    w = (bits & 0x3FFF) + 1
                    h = ((bits >> 14) & 0x3FFF) + 1
                    return (w, h) if w > 0 and h > 0 else None
            # JPEG
            if head[:2] == b"\xff\xd8":
                f.seek(2)
                return _read_jpeg_size(f)
    except Exception:
        log.debug("读取图片头尺寸失败：%s", path, exc_info=True)
    return None


def preferred_window_size(path: str, work_w: int = 0, work_h: int = 0,
                          *, image_size=None) -> tuple[int, int]:
    """根据文件类型与屏幕可用工作区（逻辑像素）计算独立预览窗的初始尺寸。

    图片会尽量按原始宽高比贴合屏幕（竖图高、横图宽、小图不过度留白）；
    所有类型最终都会收进工作区安全比例，防止越界或遮挡任务栏。"""
    profile = preview_profile(path)
    pref_w, pref_h = _DEFAULT_SIZES.get(profile, (1200, 840))
    max_w = int(work_w * 0.88) if work_w > 0 else 1520
    max_h = int(work_h * 0.90) if work_h > 0 else 960
    min_w = min(560, max_w)
    min_h = min(340, max_h)

    if profile == "image":
        dims = image_size if image_size is not None else _probe_image_size(path)
        if dims and dims[0] > 0 and dims[1] > 0:
            iw, ih = float(dims[0]), float(dims[1])
            avail_w = max(420.0, max_w - _PEEK_CHROME_W)
            avail_h = max(320.0, max_h - _PEEK_CHROME_H)
            # 大图缩进工作区；中等图尽量按 1:1；极小图至少给一个不挤按钮的画布
            scale = min(1.0, avail_w / iw, avail_h / ih)
            target_w = int(round(iw * scale)) + _PEEK_CHROME_W
            target_h = int(round(ih * scale)) + _PEEK_CHROME_H
            # 普通截图/照片希望视野足够舒展，但保留原始比例
            floor_w = min(820, max_w)
            floor_h = min(560, max_h)
            if target_w < floor_w and target_h < floor_h and max(iw, ih) >= 480:
                boost = min(floor_w / max(1.0, iw), floor_h / max(1.0, ih), 1.6)
                target_w = int(round(iw * boost)) + _PEEK_CHROME_W
                target_h = int(round(ih * boost)) + _PEEK_CHROME_H
            pref_w = max(min(640, max_w), min(max_w, target_w))
            pref_h = max(min(480, max_h), min(max_h, target_h))
            return pref_w, pref_h

    w = max(min_w, min(pref_w, max_w))
    h = max(min_h, min(pref_h, max_h))
    return int(w), int(h)



class _GUI_THREAD_INFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("flags", ctypes.c_ulong),
                ("hwndActive", ctypes.c_void_p), ("hwndFocus", ctypes.c_void_p),
                ("hwndCapture", ctypes.c_void_p), ("hwndMenuOwner", ctypes.c_void_p),
                ("hwndMoveSize", ctypes.c_void_p), ("hwndCaret", ctypes.c_void_p),
                ("rcCaret", ctypes.c_long * 4)]


def should_swallow(fg: int, fg_class: str, focus_class: str,
                   modifier_down: bool = False) -> bool:
    """钩子侧吞键判定（纯函数，peek_context 组装实参）。

    吞掉空格 = 触发预览，只在「前台是资源管理器文件列表」且
    **预览窗不在屏** 时成立：
    - 修饰键按着（modifier_down）：无条件放行——空格在打组合键
      （Ctrl+Alt+Space 召唤启动器 / Ctrl+Space 输入法切换 / Alt+Space
      窗口菜单），吞掉 = 对方快捷键永远触发不了；
    - 预览窗活着：无条件放行——预览在屏期间空格 100% 归页面（媒体
      播放暂停/翻页），物理消除「空格关窗」；刷新/换文件走 Esc 关掉
      再按空格（macOS Quick Look 同交互）；
    - 焦点控件是编辑类（搜索框/重命名/地址栏）：放行——空格在打字；
    - 拿不到焦点细节：按前台是资源管理器吞（宁可多触发一次空预览，
      也不能让 Space 永远没反应）。"""
    if modifier_down:
        return False
    alive = _alive_fn
    if alive is not None:
        try:
            if alive():
                return False
        except Exception:
            log.debug("预览存活探测失败（按不在屏处理）", exc_info=True)
    if fg_class not in _EXPLORER_CLASSES:
        return False
    if fg and fg == _OWN_HWND["hwnd"]:
        return False
    if focus_class and focus_class in _EDIT_CLASSES:
        return False
    return True


def foreground_hwnd() -> int | None:
    """读取完整宽度的前台 HWND，供钩子捕获触发窗口。"""
    if os.name != "nt":
        return None
    try:
        u32 = ctypes.windll.user32
        u32.GetForegroundWindow.restype = ctypes.c_void_p
        hwnd = u32.GetForegroundWindow()
        return int(hwnd) if hwnd else None
    except Exception:
        log.debug("读取预览触发窗口失败", exc_info=True)
        return None


def peek_context(hwnd: int | None = None) -> bool:
    """Space 该不该触发预览：前台是资源管理器，且焦点在文件列表。

    只做 ctypes 级判定（微秒级）——这个函数跑在低级键盘钩子回调里，
    阻塞会拖慢全系统的键盘响应；COM 取选中项在触发后的工作线程做。"""
    if os.name != "nt":
        return False
    try:
        u32 = ctypes.windll.user32
        u32.GetClassNameW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p,
                                      ctypes.c_int]
        u32.GetClassNameW.restype = ctypes.c_int
        u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        u32.GetWindowThreadProcessId.restype = ctypes.c_ulong
        hwnd = hwnd or foreground_hwnd()
        if not hwnd:
            return False
        cls = ctypes.create_unicode_buffer(64)
        u32.GetClassNameW(hwnd, cls, 64)
        gti = _GUI_THREAD_INFO()
        gti.cbSize = ctypes.sizeof(gti)
        tid = u32.GetWindowThreadProcessId(hwnd, None)
        focus_cls = ""
        if u32.GetGUIThreadInfo(tid, ctypes.byref(gti)) and gti.hwndFocus:
            fcls = ctypes.create_unicode_buffer(64)
            u32.GetClassNameW(gti.hwndFocus, fcls, 64)
            focus_cls = fcls.value
        return should_swallow(hwnd, cls.value, focus_cls,
                              modifier_down=modifier_keys_down())
    except Exception:
        return False


def _active_shell_tab(foreground: int) -> int | None:
    """取 Explorer 前台窗口里可见的标签页 HWND；无标签页时返回 None。"""
    try:
        u32 = ctypes.windll.user32
        u32.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p,
                                      ctypes.c_wchar_p, ctypes.c_wchar_p]
        u32.FindWindowExW.restype = ctypes.c_void_p
        u32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        u32.IsWindowVisible.restype = ctypes.c_int
        child = None
        first = None
        while True:
            raw = u32.FindWindowExW(foreground, child, "ShellTabWindowClass", None)
            if not raw:
                return first
            child = int(raw)
            first = first or child
            if u32.IsWindowVisible(child):
                return child
    except Exception:
        log.debug("识别 Explorer 当前标签页失败", exc_info=True)
        return None


def _shell_tab_hwnd(window) -> int | None:
    """从 ShellWindows 的一个 COM 项查询它对应的标签页 HWND。"""
    from ctypes import POINTER, c_void_p
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class IOleWindow(IUnknown):
        _iid_ = GUID("{00000114-0000-0000-C000-000000000046}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetWindow",
                      (['out', 'retval'], POINTER(c_void_p), "phwnd")),
            COMMETHOD([], HRESULT, "ContextSensitiveHelp",
                      (['in'], ctypes.c_int, "fEnterMode")),
        ]

    class IServiceProvider(IUnknown):
        _iid_ = GUID("{6D5140C1-7436-11CE-8034-00AA006009FA}")
        _methods_ = [
            COMMETHOD([], HRESULT, "QueryService",
                      (['in'], POINTER(GUID), "guidService"),
                      (['in'], POINTER(GUID), "riid"),
                      (['out', 'retval'], POINTER(POINTER(IOleWindow)), "ppvObject")),
        ]

    try:
        provider = window.QueryInterface(IServiceProvider)
        service = GUID("{4C96BE40-915C-11CF-99D3-00AA004AE837}")
        iid = GUID(str(IOleWindow._iid_))
        browser = provider.QueryService(ctypes.byref(service), ctypes.byref(iid))
        hwnd = browser.GetWindow()
        return int(hwnd.value if hasattr(hwnd, "value") else hwnd) if hwnd else None
    except Exception:
        log.debug("Shell COM 项未提供标签页句柄", exc_info=True)
        return None


def _window_selected_files(window) -> list[str]:
    """读取一个 ShellWindows 项的选中文件路径。"""
    paths = []
    for item in window.Document.SelectedItems():
        path = str(item.Path)
        if path and os.path.isfile(path):
            paths.append(os.path.abspath(path))
    return paths


def neighbor(path: str, listing: list[str], direction: int) -> str | None:
    """当前文件在目录清单里的邻项（纯函数，可单测）。

    listing 应为已排序的文件名清单；首尾停住不循环（Quick Look 同款）。
    当前文件不在清单里（刚被改名/删除）时按字母序就近定位，保证能继续切。"""
    if not listing or not path:
        return None
    import os as _os
    name = _os.path.basename(path)
    names = sorted(_os.path.basename(x) for x in listing)
    try:
        i = names.index(name)
    except ValueError:
        # 当前文件不在清单（刚被改名/删除）：next 取第一个字母序靠后的，
        # prev 取最后一个靠前的——就近定位本身就是目标，不再 ±1
        later = [n for n in names if n > name]
        earlier = [n for n in names if n < name]
        if direction > 0:
            return _os.path.join(_os.path.dirname(path), later[0]) if later else None
        return _os.path.join(_os.path.dirname(path), earlier[-1]) if earlier else None
    j = i + (1 if direction > 0 else -1)
    if j < 0 or j >= len(names):
        return None
    return _os.path.join(_os.path.dirname(path), names[j])


def file_sequence() -> list[str]:
    """多选只浏览选中项。单选复用目录快照，切换时不再逐文件 stat。"""
    global _sequence_cache
    path = CURRENT.get("path") or ""
    if not path:
        return []
    paths = CURRENT.get("paths", [])
    if len(paths) > 1:
        return list(paths)
    parent = os.path.dirname(path)
    try:
        key = (parent, os.stat(parent).st_mtime_ns)
        with _SEQUENCE_LOCK:
            if _sequence_cache and _sequence_cache[0] == key:
                return _sequence_cache[1]
            listing = []
            with os.scandir(parent) as entries:
                for index, entry in enumerate(entries):
                    if index >= _SEQUENCE_LIMIT:
                        # 不展示不完整的目录顺序。仍允许用户多选后浏览指定文件。
                        _sequence_cache = key, []
                        return []
                    try:
                        if entry.is_file(follow_symlinks=False):
                            listing.append(entry.path)
                    except OSError:
                        continue
            listing.sort(key=str.casefold)
            _sequence_cache = key, listing
            return listing
    except OSError:
        log.warning("读取预览目录失败：%s", parent, exc_info=True)
        return [path]


def step_file(direction: int, distance: int = 1) -> str | None:
    """相邻连按合并成一次移动，只给最终选中的文件登记读取权限。"""
    with _SEQUENCE_LOCK:
        path = CURRENT.get("path") or ""
        paths = file_sequence()
        if path != CURRENT.get("path") or path not in paths:
            return None
        index = paths.index(path)
        step = 1 if direction > 0 else -1
        target = max(0, min(len(paths) - 1, index + step * distance))
        while 0 <= target < len(paths) and not os.path.isfile(paths[target]):
            target += step
        if not 0 <= target < len(paths) or target == index or CURRENT.get("path") != path:
            return None
        CURRENT.update(index=target, path=paths[target], at=time.time())
        return paths[target]


def selected_files(foreground: int | None = None) -> list[str]:
    """前台资源管理器里选中的文件（排除文件夹）。

    comtypes 懒加载（缺包 → None，热键安全空转）；只在触发后的工作线程
    调用——COM 调用有毫秒级开销，不进键盘钩子回调。"""
    if os.name != "nt":
        return []
    try:
        import comtypes
        import comtypes.client
        # 逐线程 COM 公寓：comtypes 只在 import 它的线程自动 CoInitialize，
        # 触发路径每次都是新工作线程——不显式初始化 CoCreateInstance 必炸
        # CO_E_NOTINITIALIZED（2026-10-25 真机线程场景复现）。幂等可重入。
        comtypes.CoInitialize()
    except ImportError:
        log.debug("comtypes 未安装，文件预览取不到选中项（pip install comtypes）")
        return []
    try:
        fg = foreground or foreground_hwnd()
        if not fg:
            return []
        shell = comtypes.client.CreateObject("Shell.Application")
        active_tab = _active_shell_tab(fg)
        candidates = []
        for w in shell.Windows():
            try:
                if int(w.HWND) == fg:
                    candidates.append((w, _shell_tab_hwnd(w)))
            except Exception:
                log.debug("枚举 Explorer 窗口失败", exc_info=True)
        known_tabs = any(tab is not None for _, tab in candidates)
        if active_tab and known_tabs:
            candidates = [(window, tab) for window, tab in candidates
                          if tab == active_tab]
        for window, _ in candidates:
            try:
                paths = _window_selected_files(window)
                if paths:
                    return paths
            except Exception:
                log.debug("读取 Explorer 标签页选中项失败", exc_info=True)
        return []
    except Exception:
        log.debug("读取资源管理器选中项失败", exc_info=True)
        return []


def selected_file() -> str | None:
    """兼容旧调用方：返回当前 Explorer 选中的首个文件。"""
    paths = selected_files()
    return paths[0] if paths else None
