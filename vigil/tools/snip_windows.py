"""截图窗口快速选择：从录屏的窗口和显示器枚举生成候选范围。

截图遮罩是全屏置顶的，不能用 WindowFromPoint（永远命中遮罩自己）；所以在
遮罩创建前采集一次窗口和 Chromium 内容区，命中时先判断顶层窗口的遮挡顺序。
窗口矩形统一换算成**遮罩画布坐标**（虚拟屏原点为 0,0），与选区/裁剪同口径。
"""
from __future__ import annotations

import logging
import sys

log = logging.getLogger("vigil.snip_windows")

MIN_WINDOW_SIZE = 24       # 小于这个尺寸的窗口不参与快选（多是系统小控件）
_CHROMIUM_WINDOWS = {"Chrome_WidgetWin_0", "Chrome_WidgetWin_1"}
_CHROMIUM_CONTENT = "Chrome_RenderWidgetHostHWND"


def _candidate(rect, bounds, hwnd, title):
    vx, vy, right, bottom = bounds
    x0, y0 = max(rect["x"], vx), max(rect["y"], vy)
    x1 = min(rect["x"] + rect["w"], right)
    y1 = min(rect["y"] + rect["h"], bottom)
    if x1 - x0 < MIN_WINDOW_SIZE or y1 - y0 < MIN_WINDOW_SIZE:
        return None
    return {"hwnd": hwnd, "title": title, "x": x0 - vx, "y": y0 - vy,
            "w": x1 - x0, "h": y1 - y0}


def _chromium_viewports(hwnd):
    """只取原生浏览器渲染窗口，避开按钮、浮层和页面内部控件。"""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    buffer = ctypes.create_unicode_buffer(256)

    def class_name(window):
        size = user32.GetClassNameW(window, buffer, len(buffer))
        return buffer.value[:size]

    if class_name(hwnd) not in _CHROMIUM_WINDOWS:
        return []
    handles = []
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @callback_type
    def visit(child, _):
        if user32.IsWindowVisible(child) and class_name(child) == _CHROMIUM_CONTENT:
            handles.append(child)
        return True

    user32.EnumChildWindows.argtypes = (wintypes.HWND, callback_type, wintypes.LPARAM)
    user32.EnumChildWindows(hwnd, visit, 0)
    return handles


def _content_candidates(record_tools, window, desktop):
    x, y = desktop[0] + window["x"], desktop[1] + window["y"]
    bounds = (x, y, x + window["w"], y + window["h"])
    children = []
    for hwnd in _chromium_viewports(window["hwnd"]):
        child = _candidate(record_tools.window_rect(hwnd), bounds, hwnd,
                           f'内容区 · {window["title"]}')
        if not child:
            continue
        # 全尺寸 WebView 仍选整窗。只把有独立页眉且占主要面积的渲染区当目标。
        if (child["y"] >= MIN_WINDOW_SIZE and child["w"] * 2 >= window["w"]
                and child["h"] * 2 >= window["h"]):
            child["x"] += window["x"]
            child["y"] += window["y"]
            children.append(child)
    return children


def window_candidates(vx: int, vy: int, vw: int, vh: int) -> list[dict]:
    """可见窗口 → [{hwnd,title,x,y,w,h}]（画布坐标，Z 序上到下）。

    每个窗口可带独立内容区，末尾是无窗口命中时使用的显示器范围。
    """
    from .. import record_tools
    try:
        wins = record_tools.list_windows(with_icons=False)
    except Exception:
        log.warning("截图窗口枚举失败，保留显示器快选和手动框选", exc_info=True)
        wins = []

    bounds = (vx, vy, vx + vw, vy + vh)
    out = []
    for win in wins:
        try:
            rect = record_tools.window_frame_rect(win["hwnd"])
        except Exception:
            log.debug("读取窗口矩形失败：%s", win.get("title"), exc_info=True)
            continue
        candidate = _candidate(rect, bounds, win["hwnd"], str(win.get("title") or "")[:120])
        if not candidate:
            continue
        try:
            children = _content_candidates(record_tools, candidate, bounds)
        except Exception:
            log.debug("读取截图内容区失败，保留整窗", exc_info=True)
        else:
            if children:
                candidate["children"] = children
        out.append(candidate)
    if sys.platform == "win32":
        for index, monitor in enumerate(record_tools.monitors(), 1):
            candidate = _candidate(monitor, bounds, None, f"显示器 {index}")
            if candidate:
                out.append(candidate)
    return out


def _contains(rect, x, y):
    return (rect["x"] <= x < rect["x"] + rect["w"]
            and rect["y"] <= y < rect["y"] + rect["h"])


def window_at(wins: list[dict], x: int, y: int) -> dict | None:
    """先命中最上层窗口，再在该窗口内寻找独立内容区。"""
    for win in wins or []:
        if _contains(win, x, y):
            return next((child for child in win.get("children", ()) if _contains(child, x, y)), win)
    return None
