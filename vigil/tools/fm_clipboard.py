"""Windows 系统文件剪贴板（CF_HDROP：与资源管理器双向复制/粘贴）。"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
import time

log = logging.getLogger("vigil.files")


def _fm():
    from . import file_manager
    return file_manager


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
        raise _fm().FileManagerError(400, "系统剪贴板写入仅支持 Windows")
    items = [_fm().clean_path(p) for p in paths]
    if not items:
        raise _fm().FileManagerError(400, "没有要复制的路径")
    import ctypes
    import struct as _struct
    user32, kernel32, _ = _clip_libs()
    gm = 0x0002      # GMEM_MOVEABLE

    def _alloc(data: bytes):
        h = kernel32.GlobalAlloc(gm, max(1, len(data)))
        if not h:
            raise _fm().FileManagerError(500, "剪贴板内存分配失败")
        p = kernel32.GlobalLock(h)
        if not p:
            kernel32.GlobalFree(h)
            raise _fm().FileManagerError(500, "剪贴板内存锁定失败")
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
        raise _fm().FileManagerError(503, "系统剪贴板正被其它程序占用，稍后再试")
    try:
        user32.EmptyClipboard()
        # SetClipboardData 成功后内存归系统所有，不能再 GlobalFree
        if not user32.SetClipboardData(CF_HDROP, h_drop):
            kernel32.GlobalFree(h_drop)
            raise _fm().FileManagerError(500, "系统剪贴板写入失败")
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
        raise _fm().FileManagerError(503, "系统剪贴板正被其它程序占用，稍后再试")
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
        raise _fm().FileManagerError(503, "系统剪贴板正被其它程序占用，稍后再试")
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


