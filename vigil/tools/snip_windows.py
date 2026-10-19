"""截图窗口快速选择：复用录屏的窗口枚举，生成可点击的窗口矩形。

截图遮罩是全屏置顶的，不能用 WindowFromPoint（永远命中遮罩自己）；所以在
遮罩创建前枚举一次可见窗口，按 EnumWindows 的 Z 序判断鼠标下是哪个窗口。
窗口矩形统一换算成**遮罩画布坐标**（虚拟屏原点为 0,0），与选区/裁剪同口径。
"""
from __future__ import annotations

import logging

log = logging.getLogger("vigil.snip_windows")

MIN_WINDOW_SIZE = 24       # 小于这个尺寸的窗口不参与快选（多是系统小控件）


def window_candidates(vx: int, vy: int, vw: int, vh: int) -> list[dict]:
    """可见窗口 → [{hwnd,title,x,y,w,h}]（画布坐标，Z 序上到下）。

    枚举失败只记日志并返回空列表——截图仍可手动框选，不许因此呼不出遮罩。
    """
    from .. import record_tools
    try:
        wins = record_tools.list_windows(with_icons=False)
    except Exception:
        log.warning("截图窗口枚举失败，这轮只能手动框选", exc_info=True)
        return []

    out = []
    for win in wins:
        try:
            rect = record_tools.window_frame_rect(win["hwnd"])
        except Exception:
            log.debug("读取窗口矩形失败：%s", win.get("title"), exc_info=True)
            continue
        x0 = max(int(rect["x"]), int(vx))
        y0 = max(int(rect["y"]), int(vy))
        x1 = min(int(rect["x"]) + int(rect["w"]), int(vx) + int(vw))
        y1 = min(int(rect["y"]) + int(rect["h"]), int(vy) + int(vh))
        if x1 - x0 < MIN_WINDOW_SIZE or y1 - y0 < MIN_WINDOW_SIZE:
            continue
        out.append({
            "hwnd": win["hwnd"],
            "title": str(win.get("title") or "")[:120],
            "x": x0 - int(vx), "y": y0 - int(vy),
            "w": x1 - x0, "h": y1 - y0,
        })
    return out


def window_at(wins: list[dict], x: int, y: int) -> dict | None:
    """鼠标下的窗口：按传入顺序（Z 序）返回第一个命中的。"""
    for win in wins or []:
        if (win["x"] <= x <= win["x"] + win["w"]
                and win["y"] <= y <= win["y"] + win["h"]):
            return win
    return None
