"""全局文件预览（Quick Look）：资源管理器选中文件按空格即预览。

依赖方向：hotkey / api / desktop → peek →（可选）comtypes。
comtypes 缺失时 selected_file() 返回 None（热键空转），主路径不受影响。

三段职责：
- classify / info_payload：纯函数，预览类型判定与信息载荷（API 与桌面共用）；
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

log = logging.getLogger("vigil.peek")

CURRENT: dict = {"path": "", "at": 0.0}

# 前台窗口类 → 是不是资源管理器（主窗口 / 旧式窗口两种）
_EXPLORER_CLASSES = {"CabinetWClass", "ExploreWClass"}
# 焦点控件是这些「编辑类」时空格是在打字（搜索框/重命名/地址栏），别抢
_EDIT_CLASSES = {"Edit", "RICHEDIT50W", "SEARCHBOX", "msctls_textbox32"}

_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".ico",
               ".avif", ".tif", ".tiff", ".svg"}
_VIDEO_EXTS = {".mp4", ".webm", ".mkv", ".mov", ".m4v", ".avi", ".ts"}
_AUDIO_EXTS = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".opus", ".ogg", ".wma"}
_TEXT_EXTS = {".txt", ".log", ".md", ".markdown", ".json", ".py", ".js", ".jsx",
              ".ts", ".tsx", ".html", ".htm", ".css", ".xml", ".yml", ".yaml",
              ".ini", ".toml", ".cfg", ".conf", ".csv", ".tsv", ".bat", ".cmd",
              ".ps1", ".sh", ".java", ".c", ".h", ".cpp", ".hpp", ".cs", ".go",
              ".rs", ".rb", ".php", ".sql", ".vue", ".dart", ".lua"}
_TEXT_MAX = 512 * 1024


def classify(path: str) -> str:
    """文件 → 预览类型：image/video/audio/pdf/text/office/other。纯函数。"""
    ext = os.path.splitext(path)[1].lower()
    if ext in _IMAGE_EXTS:
        return "image"
    if ext == ".pdf":
        return "pdf"
    if ext in _VIDEO_EXTS:
        return "video"
    if ext in _AUDIO_EXTS:
        return "audio"
    if ext in _TEXT_EXTS:
        return "text"
    if ext in (".docx", ".xlsx", ".pptx"):
        return "office"
    return "other"


def info_payload(path: str) -> dict:
    """预览信息载荷（API 与桌面共用的唯一拼装处）。文本类顺带读出内容
    （限 512KB——超过就只给元信息，前端按大文件提示）。"""
    st = os.stat(path)
    kind = classify(path)
    out = {"path": path, "name": os.path.basename(path),
           "ext": os.path.splitext(path)[1].lower(),
           "size": st.st_size, "mtime": int(st.st_mtime), "kind": kind}
    if kind == "text" and st.st_size <= _TEXT_MAX:
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                out["text"] = f.read()
        except OSError as e:
            log.debug("读文本预览失败 %s：%s", path, e)
    return out


class _GUI_THREAD_INFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("flags", ctypes.c_ulong),
                ("hwndActive", ctypes.c_void_p), ("hwndFocus", ctypes.c_void_p),
                ("hwndCapture", ctypes.c_void_p), ("hwndMenuOwner", ctypes.c_void_p),
                ("hwndMoveSize", ctypes.c_void_p), ("hwndCaret", ctypes.c_void_p),
                ("rcCaret", ctypes.c_long * 4)]


def peek_context() -> bool:
    """Space 该不该触发预览：前台是资源管理器，且焦点在文件列表。

    只做 ctypes 级判定（微秒级）——这个函数跑在低级键盘钩子回调里，
    阻塞会拖慢全系统的键盘响应；COM 取选中项在触发后的工作线程做。
    拿不到焦点细节时按「前台是资源管理器」放行（宁可多触发一次空预览，
    也不能因为判定失败让 Space 永远没反应）。"""
    if os.name != "nt":
        return False
    try:
        u32 = ctypes.windll.user32
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return False
        cls = ctypes.create_unicode_buffer(64)
        u32.GetClassNameW(hwnd, cls, 64)
        if cls.value not in _EXPLORER_CLASSES:
            return False
        gti = _GUI_THREAD_INFO()
        gti.cbSize = ctypes.sizeof(gti)
        tid = u32.GetWindowThreadProcessId(hwnd, None)
        if not u32.GetGUIThreadInfo(tid, ctypes.byref(gti)) or not gti.hwndFocus:
            return True
        fcls = ctypes.create_unicode_buffer(64)
        u32.GetClassNameW(gti.hwndFocus, fcls, 64)
        return fcls.value not in _EDIT_CLASSES
    except Exception:
        return False


def selected_file() -> str | None:
    """前台资源管理器里选中的第一个文件（多选取第一个）。

    comtypes 懒加载（缺包 → None，热键安全空转）；只在触发后的工作线程
    调用——COM 调用有毫秒级开销，不进键盘钩子回调。"""
    if os.name != "nt":
        return None
    try:
        import comtypes
        import comtypes.client
        # 逐线程 COM 公寓：comtypes 只在 import 它的线程自动 CoInitialize，
        # 触发路径每次都是新工作线程——不显式初始化 CoCreateInstance 必炸
        # CO_E_NOTINITIALIZED（2026-10-25 真机线程场景复现）。幂等可重入。
        comtypes.CoInitialize()
    except ImportError:
        log.debug("comtypes 未安装，文件预览取不到选中项（pip install comtypes）")
        return None
    try:
        u32 = ctypes.windll.user32
        fg = u32.GetForegroundWindow()
        shell = comtypes.client.CreateObject("Shell.Application")
        for w in shell.Windows():
            try:
                if int(w.HWND) != fg:
                    continue
                for item in w.Document.SelectedItems():
                    p = str(item.Path)
                    if p and os.path.isfile(p):
                        return p
            except Exception:
                continue        # 桌面/无 Document 的窗口直接跳过
        return None
    except Exception:
        log.debug("读取资源管理器选中项失败", exc_info=True)
        return None
