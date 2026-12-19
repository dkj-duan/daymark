"""Windows 逐像素透明叠层。只在创建窗口的 UI 线程调用，Pillow 提供预乘 BGRA。"""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
from functools import lru_cache

from ._base import log

_LAYERED = 0x80000
_EXSTYLE = -20


class _Blend(ct.Structure):
    _fields_ = [(key, ct.c_ubyte) for key in ("op", "flags", "opacity", "alpha")]


class _BitmapInfo(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("width", wt.LONG), ("height", wt.LONG),
                ("planes", wt.WORD), ("bits", wt.WORD), ("compression", wt.DWORD),
                ("image_size", wt.DWORD), ("xppm", wt.LONG), ("yppm", wt.LONG),
                ("colors", wt.DWORD), ("important", wt.DWORD)]


@lru_cache(maxsize=1)
def _api():
    # 私有 DLL 实例，不改其他组件经 windll 使用的 ctypes 函数签名。
    user = ct.WinDLL("user32", use_last_error=True)
    gdi = ct.WinDLL("gdi32", use_last_error=True)

    def bind(fn, result, *args):
        fn.argtypes, fn.restype = args, result

    ptr = ct.c_void_p
    bind(gdi.CreateCompatibleDC, wt.HDC, wt.HDC)
    bind(gdi.CreateDIBSection, wt.HBITMAP, wt.HDC, ptr, wt.UINT, ptr, wt.HANDLE, wt.DWORD)
    bind(gdi.SelectObject, wt.HANDLE, wt.HDC, wt.HANDLE)
    bind(gdi.DeleteObject, wt.BOOL, wt.HANDLE)
    bind(gdi.DeleteDC, wt.BOOL, wt.HDC)
    bind(user.UpdateLayeredWindow, wt.BOOL, wt.HWND, wt.HDC, ptr, ptr, wt.HDC, ptr,
         wt.DWORD, ptr, wt.DWORD)
    bind(user.GetWindowLongW, wt.LONG, wt.HWND, ct.c_int)
    bind(user.SetWindowLongW, wt.LONG, wt.HWND, ct.c_int, wt.LONG)
    bind(user.CreateWindowExW, wt.HWND, wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
         ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, ptr)
    bind(user.ShowWindow, wt.BOOL, wt.HWND, ct.c_int)
    bind(user.DestroyWindow, wt.BOOL, wt.HWND)
    return user, gdi


def set_layered(hwnd, enabled):
    user, _ = _api()
    style = user.GetWindowLongW(hwnd, _EXSTYLE)
    user.SetWindowLongW(hwnd, _EXSTYLE, style | _LAYERED if enabled else style & ~_LAYERED)


def blit(hwnd, image, pos=None):
    """一次上传一张实际像素大小的 RGBA 图。pos 省略时保留 Tk 维护的位置。"""
    user, gdi = _api()
    w, h = image.size
    pixels = image.tobytes("raw", "BGRa")
    info = _BitmapInfo(ct.sizeof(_BitmapInfo), w, -h, 1, 32)
    dst = wt.POINT(*pos) if pos is not None else None
    bits = ct.c_void_p()
    dc = gdi.CreateCompatibleDC(None)
    if not dc:
        raise ct.WinError(ct.get_last_error())
    bitmap = old = None
    try:
        bitmap = gdi.CreateDIBSection(dc, ct.byref(info), 0, ct.byref(bits), None, 0)
        if not bitmap or not bits:
            raise ct.WinError(ct.get_last_error())
        ct.memmove(bits, pixels, len(pixels))
        old = gdi.SelectObject(dc, bitmap)
        if not old or not user.UpdateLayeredWindow(
                hwnd, None, ct.byref(dst) if dst is not None else None,
                ct.byref(wt.SIZE(w, h)), dc, ct.byref(wt.POINT()), 0,
                ct.byref(_Blend(0, 0, 255, 1)), 2):
            raise ct.WinError(ct.get_last_error())
    finally:
        if old:
            gdi.SelectObject(dc, old)
        if bitmap:
            gdi.DeleteObject(bitmap)
        gdi.DeleteDC(dc)


class Annotation:
    """无焦点、穿透鼠标的合成层。与控制条不同，笔迹和点击提示应进入成片。"""

    def __init__(self, canvas, origin):
        self.canvas = canvas
        self.origin = origin
        self.hwnd = None
        self.photo = self.item = None

    def show(self, image, pos):
        if self.item is None:
            try:
                user, _ = _api()
                if not self.hwnd:
                    # WS_EX_NOACTIVATE | TOOLWINDOW | TOPMOST | TRANSPARENT
                    self.hwnd = user.CreateWindowExW(_LAYERED | 0x080000A8, "STATIC", None,
                                                     0x80000000, 0, 0, 0, 0, None, None, None, None)
                    if not self.hwnd:
                        raise ct.WinError(ct.get_last_error())
                blit(self.hwnd, image, pos)
                user.ShowWindow(self.hwnd, 8)  # SW_SHOWNA
                return
            except (OSError, AttributeError):
                log.warning("透明合成不可用，注解回退到色键画布", exc_info=True)
                self.close()

        from PIL import ImageTk
        # Tk 色键层不能混合半透明边缘，否则会在浅色背景上产生黑边。
        keyed = image.copy()
        keyed.putalpha(image.getchannel("A").point(lambda a: 255 if a >= 128 else 0))
        self.photo = ImageTk.PhotoImage(keyed, master=self.canvas)
        x, y = pos[0] - self.origin[0], pos[1] - self.origin[1]
        if self.item is None:
            self.item = self.canvas.create_image(x, y, image=self.photo, anchor="nw")
        else:
            self.canvas.coords(self.item, x, y)
            self.canvas.itemconfig(self.item, image=self.photo)

    def close(self):
        if self.hwnd:
            _api()[0].DestroyWindow(self.hwnd)
            self.hwnd = None
        if self.item is not None:
            self.canvas.delete(self.item)
            self.item = self.photo = None
