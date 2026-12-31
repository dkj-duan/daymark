"""钉图自定义右键菜单（PIL 渲染 + 布局纯函数，替代老式 Win32/Tk 灰框菜单）。

设计语言对齐 snip_toolbar.py 与主界面浅色令牌：
- 圆角白卡 + 细边框 + 悬停圆角高亮 + 右侧快捷键提示；
- 透明度改为内联药丸档位（100% / 85% / 70% / 50% / 35%），一次点击即生效，
  无需二级级联菜单；
- 关闭项悬停淡红高亮；
- 外角使用色键透传时不做外圈半透明阴影，避免 Windows 下出现黑边毛刺。
"""
from __future__ import annotations
import logging
_log = logging.getLogger("vigil.snip_pin_menu")

from PIL import Image, ImageDraw, ImageFont

MENU_W = 240
PAD_X = 6
PAD_Y = 6
ROW_H = 34
ALPHA_ROW_H = 58
SEP_H = 9
RADIUS = 10
ITEM_RADIUS = 7
SS = 3
KEY_COLOR = "#010203"

BG = (255, 255, 255, 255)
BORDER = (215, 220, 226, 255)
SEP = (232, 236, 242, 255)
HOVER = (242, 245, 250, 255)
DANGER_HOVER = (254, 226, 226, 255)
DANGER_TEXT = (229, 72, 77, 255)
PRIMARY = (37, 99, 235, 255)
PRIMARY_WEAK = (238, 244, 255, 255)
TEXT = (29, 33, 41, 255)
TEXT2 = (82, 96, 121, 255)
MUTED = (134, 144, 156, 255)

ALPHA_OPTIONS = (1.0, 0.85, 0.70, 0.50, 0.35)


def _font(size: int, bold: bool = False):
    names = ("msyhbd.ttc", "msyh.ttc") if bold else ("msyh.ttc", "msyhbd.ttc")
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            _log.debug("钉图菜单字体 %s 加载失败，尝试备用字体", name, exc_info=True)
            continue
    return ImageFont.load_default()


def menu_position(px: int, py: int, mw: int, mh: int,
                  sw: int, sh: int, margin: int = 8) -> tuple[int, int]:
    """智能避边定位：优先右下弹出，超界时自动向左上翻转。"""
    x = px if px + mw <= sw - margin else max(margin, px - mw)
    y = py if py + mh <= sh - margin else max(margin, py - mh)
    return int(x), int(y)


def menu_layout(scale: float = 1.0) -> tuple[int, int, list[dict]]:
    """计算菜单逻辑×DPI尺寸及所有可点击命中盒。"""
    s = max(1.0, min(2.5, float(scale or 1.0)))
    w = int(round(MENU_W * s))
    px = int(round(PAD_X * s))
    y = int(round(PAD_Y * s))
    hits: list[dict] = []

    def add_row(act: str, label: str, hint: str = "", danger: bool = False):
        nonlocal y
        h = int(round(ROW_H * s))
        hits.append({"kind": "row", "act": act, "label": label, "hint": hint,
                     "danger": danger, "x": px, "y": y, "w": w - px * 2, "h": h})
        y += h

    def add_sep():
        nonlocal y
        sh = int(round(SEP_H * s))
        hits.append({"kind": "sep", "y": y + sh // 2})
        y += sh

    add_row("copy", "复制图片")
    add_row("save", "另存为 PNG…")
    add_row("ocr", "OCR 识字")
    add_row("ask_ai", "发给 AI 分析")
    add_sep()

    ah = int(round(ALPHA_ROW_H * s))
    hits.append({"kind": "alpha_label", "label": "透明度（Ctrl+滚轮）",
                 "x": px + int(round(10 * s)), "y": y + int(round(6 * s))})
    chip_top = y + int(round(26 * s))
    chip_h = int(round(22 * s))
    gap = int(round(4 * s))
    inner_w = w - px * 2 - int(round(12 * s))
    chip_w = (inner_w - gap * (len(ALPHA_OPTIONS) - 1)) // len(ALPHA_OPTIONS)
    cx = px + int(round(6 * s))
    for val in ALPHA_OPTIONS:
        pct = int(round(val * 100))
        hits.append({"kind": "alpha", "act": f"alpha:{val:.2f}", "value": val,
                     "label": f"{pct}%", "x": cx, "y": chip_top,
                     "w": chip_w, "h": chip_h})
        cx += chip_w + gap
    y += ah

    add_sep()
    add_row("close", "关闭钉图", "双击 / Esc", danger=True)
    y += int(round(PAD_Y * s))
    return w, y, hits


def hit_test(hits: list[dict], x: int, y: int) -> str | None:
    for item in hits:
        if item["kind"] in ("row", "alpha"):
            if item["x"] <= x <= item["x"] + item["w"] and item["y"] <= y <= item["y"] + item["h"]:
                return item["act"]
    return None


def apply_native_rounded_window(hwnd) -> bool:
    """开启 Win11 DWM 原生硬件抗锯齿圆角与阴影（失败返回 False，Win10 退回直角细边框）。"""
    if not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        dwmapi = ctypes.windll.dwmapi
        u32 = ctypes.windll.user32
        u32.GetParent.argtypes = [wintypes.HWND]
        u32.GetParent.restype = wintypes.HWND
        target = int(hwnd)
        # Tk overrideredirect Toplevel 的 winfo_id() 可能是子容器，优先取顶层父句柄
        parent = u32.GetParent(wintypes.HWND(target))
        if parent:
            target = int(parent)
        # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
        val = ctypes.c_uint(2)
        res = dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(target), ctypes.c_uint(33),
            ctypes.byref(val), ctypes.sizeof(val))
        if res == 0:
            # 同步原生圆角细边框颜色 DWMWA_BORDER_COLOR = 34 (COLORREF 0x00BBGGRR)
            bcol = ctypes.c_uint((226 << 16) | (220 << 8) | 215)
            dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(target), ctypes.c_uint(34),
                ctypes.byref(bcol), ctypes.sizeof(bcol))
            return True
    except Exception as _exc:
        _log.debug("忽略非致命异常（%s）", _exc)
    return False


def _draw_row_icon(d: ImageDraw.ImageDraw, act: str, cx: float, cy: float, s: float, color):
    lw = max(2, int(round(1.45 * s)))
    r = 6.2 * s
    if act == "copy":
        d.rounded_rectangle([cx - r * 0.72, cy - r * 0.35, cx + r * 0.42, cy + r * 0.85],
                            radius=2 * s, outline=color, width=lw)
        d.rounded_rectangle([cx - r * 0.32, cy - r * 0.82, cx + r * 0.82, cy + r * 0.38],
                            radius=2 * s, fill=BG, outline=color, width=lw)
    elif act == "save":
        d.line([(cx, cy - r * 0.75), (cx, cy + r * 0.25)], fill=color, width=lw)
        d.line([(cx - r * 0.45, cy - r * 0.12), (cx, cy + r * 0.32), (cx + r * 0.45, cy - r * 0.12)],
               fill=color, width=lw)
        d.line([(cx - r * 0.72, cy + r * 0.38), (cx - r * 0.72, cy + r * 0.78),
                (cx + r * 0.72, cy + r * 0.78), (cx + r * 0.72, cy + r * 0.38)],
               fill=color, width=lw)
    elif act == "ocr":
        k = r * 0.78
        arm = r * 0.36
        for sx, sy, dx, dy in ((-1, -1, 1, 1), (1, -1, -1, 1), (-1, 1, 1, -1), (1, 1, -1, -1)):
            d.line([(cx + sx * k, cy + sy * k), (cx + sx * k + dx * arm, cy + sy * k)], fill=color, width=lw)
            d.line([(cx + sx * k, cy + sy * k), (cx + sx * k, cy + sy * k + dy * arm)], fill=color, width=lw)
        d.line([(cx - r * 0.35, cy), (cx + r * 0.35, cy)], fill=color, width=lw)
    elif act == "close":
        k = r * 0.52
        d.line([(cx - k, cy - k), (cx + k, cy + k)], fill=color, width=lw)
        d.line([(cx + k, cy - k), (cx - k, cy + k)], fill=color, width=lw)


def render_menu(alpha: float = 1.0, hover: str | None = None,
                scale: float = 1.0, key_bg: bool = False,
                draw_border: bool = True) -> tuple[Image.Image, list[dict]]:
    """3× 超采样渲染菜单图片（LANCZOS 下采样），彻底消除圆角药丸、图标与文字锯齿。

    默认配合 Win11 DWM 原生圆角与阴影（key_bg=False, draw_border=False，无 1-bit 色键锯齿）；
    老环境若需自绘外边框可通过 key_bg=True 回退。"""
    s = max(1.0, min(2.5, float(scale or 1.0)))
    w, h, hits = menu_layout(s)
    rs = s * SS
    rw, rh = w * SS, h * SS

    bg_fill = (1, 2, 3, 255) if key_bg else BG
    img = Image.new("RGBA", (rw, rh), bg_fill)
    d = ImageDraw.Draw(img)

    if key_bg:
        rad = int(round(RADIUS * rs))
        d.rounded_rectangle([0, 0, rw - 1, rh - 1], radius=rad,
                            fill=BG, outline=BORDER, width=max(2, int(round(rs))))
    elif draw_border:
        d.rectangle([0, 0, rw - 1, rh - 1], fill=BG,
                    outline=BORDER, width=max(1, int(round(rs))))

    f_main = _font(max(12, int(round(12.5 * rs))))
    f_sub = _font(max(10, int(round(10.5 * rs))))
    f_chip = _font(max(10, int(round(10.5 * rs))), bold=True)

    for it in hits:
        kind = it["kind"]
        if kind == "sep":
            pad = int(round(12 * rs))
            sy = it["y"] * SS
            d.line([(pad, sy), (rw - pad, sy)], fill=SEP, width=max(1, int(round(rs))))
        elif kind == "alpha_label":
            d.text((it["x"] * SS, it["y"] * SS), it["label"], font=f_sub, fill=MUTED)
        elif kind == "alpha":
            selected = abs(float(alpha) - it["value"]) < 0.04
            hovered = hover == it["act"]
            fill = PRIMARY_WEAK if selected else (HOVER if hovered else BG)
            outline = PRIMARY if selected else (BORDER if not hovered else TEXT2)
            tcol = PRIMARY if selected else (TEXT if hovered else TEXT2)
            ix0, iy0 = it["x"] * SS, it["y"] * SS
            ix1, iy1 = (it["x"] + it["w"]) * SS, (it["y"] + it["h"]) * SS
            d.rounded_rectangle(
                [ix0, iy0, ix1, iy1],
                radius=int(round(6 * rs)), fill=fill, outline=outline,
                width=max(2, int(round((1.2 if selected else 1.0) * rs))),
            )
            bb = d.textbbox((0, 0), it["label"], font=f_chip)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            d.text((ix0 + (ix1 - ix0 - tw) / 2 - bb[0],
                    iy0 + (iy1 - iy0 - th) / 2 - bb[1]),
                   it["label"], font=f_chip, fill=tcol)
        elif kind == "row":
            hovered = hover == it["act"]
            danger = it["danger"]
            ix0, iy0 = it["x"] * SS, it["y"] * SS
            ix1, iy1 = (it["x"] + it["w"]) * SS, (it["y"] + it["h"]) * SS
            if hovered:
                d.rounded_rectangle(
                    [ix0, iy0, ix1, iy1],
                    radius=int(round(ITEM_RADIUS * rs)),
                    fill=DANGER_HOVER if danger else HOVER,
                )
            fg = DANGER_TEXT if danger else TEXT
            ic_col = DANGER_TEXT if danger else (PRIMARY if hovered else TEXT2)
            ic_cx = ix0 + 18 * rs
            ic_cy = (iy0 + iy1) / 2
            _draw_row_icon(d, it["act"], ic_cx, ic_cy, rs, ic_col)

            bb = d.textbbox((0, 0), it["label"], font=f_main)
            th = bb[3] - bb[1]
            tx = ix0 + 36 * rs
            d.text((tx, iy0 + (iy1 - iy0 - th) / 2 - bb[1]),
                   it["label"], font=f_main, fill=fg)
            if it["hint"]:
                hb = d.textbbox((0, 0), it["hint"], font=f_sub)
                hw, hh = hb[2] - hb[0], hb[3] - hb[1]
                d.text((ix1 - hw - 10 * rs - hb[0],
                        iy0 + (iy1 - iy0 - hh) / 2 - hb[1]),
                       it["hint"], font=f_sub, fill=MUTED)

    smooth = img.resize((w, h), Image.LANCZOS)
    return smooth.convert("RGB"), hits
