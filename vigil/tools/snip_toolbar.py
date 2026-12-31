"""截图工具条的视觉渲染（PIL 纯函数，不依赖 Tk）。

参考主流截图工具的做法：**双行浮动面板**——第一行工具 + 操作，第二行是
上下文面板（文字小/中/大 + 颜色板），工具条浅色、圆角、带阴影；图标由
PIL 超采样绘制，Tk 侧只贴图和接线。

布局/颜色/命中盒都收在这里，ocr_tools 不再用 Tk 原语硬画工具条。
依赖方向：ocr_tools → snip_toolbar → Pillow（截图链路才导入）。
"""
from __future__ import annotations

import logging
import os
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..paths import static_dir

_log = logging.getLogger("vigil.snip_toolbar")

# ---------- 逻辑尺寸（会再乘 DPI scale） ----------
TB_H = 46              # 主工具条高度
CTX_H = 34             # 第二行上下文面板高度
CTX_GAP = 6            # 两行之间的间距
PAD = 8
BTN = 34
GAP = 2
SEP_GAP = 8
SEP_W = 1
SEP_H = 20
CHIP_BOX = 24          # 色板点击盒
CHIP_R = 8             # 色板圆点半径
SIZE_W = 32            # 「小 / 中 / 大」按钮
SIZE_H = 26
DONE_W = 42
RADIUS = 12
CTX_RADIUS = 10
MARGIN = 12            # 阴影留白
SS = 2                 # 超采样倍数

# ---------- 浅色面板（参考图的白色工具条） ----------
BG = (255, 255, 255, 250)
BORDER = (215, 220, 226, 255)
HOVER = (243, 246, 249, 255)
TEXT = (31, 35, 40, 255)
TEXT2 = (71, 78, 89, 255)
MUTED = (176, 182, 193, 255)
ACCENT = (16, 185, 129, 255)          # #10b981
ACCENT_HOVER = (52, 211, 153, 255)
ACCENT_WEAK = (209, 250, 229, 255)
DANGER = (229, 72, 77, 255)
DANGER_HOVER = (254, 226, 226, 255)
SEP = (232, 235, 239, 255)
WHITE = (255, 255, 255, 255)
SWATCH_BORDER = (0, 0, 0, 40)
SHADOW = (15, 23, 42, 45)


def toolbar_position(selection, toolbar_size, screen_size, margin, gap):
    """优先放选区下方，否则放上方；无足够空白时尽量保持在屏幕内。"""
    x, y, w, h = (selection[k] for k in ("x", "y", "w", "h"))
    tw, th = toolbar_size
    sw, sh = screen_size
    tx = max(margin, min(round(x + w - tw), max(margin, sw - tw - margin)))
    below = round(y + h + gap)
    above = round(y - th - gap)
    if below + th <= sh - margin:
        ty = below
    elif above >= margin:
        ty = above
    else:
        # 选区几乎占满屏幕时不可避免重叠，沿用贴底的操作习惯。
        ty = max(margin, sh - th - margin)
    return tx, ty


def dpi_scale() -> float:
    """系统 DPI / 96，限制在 1.0~2.5；拿不到就按 100%。"""
    try:
        import ctypes
        dpi = int(ctypes.windll.user32.GetDpiForSystem())
        return max(1.0, min(2.5, dpi / 96.0))
    except Exception:
        return 1.0


def _rgb(hex_color: str) -> tuple:
    s = str(hex_color or "").lstrip("#")
    if len(s) != 6:
        return ACCENT
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16), 255)
    except ValueError:
        return ACCENT


def _font(size: int, bold: bool = False):
    names = ("msyhbd.ttc", "msyh.ttc") if bold else ("msyh.ttc", "msyhbd.ttc")
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except Exception:
            _log.debug("截图工具条字体 %s 加载失败，尝试备用字体", name, exc_info=True)
            continue
    return ImageFont.load_default()


_ICON_FONTS: dict = {}
_GLYPH_INK_CACHE: dict = {}
# 字形按墨迹最长边统一到字号的 84%：Material 字形在同一字号下墨迹宽度从
# 10px 到 18px 不等（关闭/勾选很小、扫描框很大），只居中不缩放会看起来
# 大小不一（用户反馈）。取 84% 是 34px 按钮里留出均匀呼吸感的经验值。
_ICON_INK_RATIO = 0.84
# 现成图标：Material Symbols Outlined（Apache-2.0）子集。
# 实例化参数 FILL=0 / wght=300 / opsz=24，源文件在
# frontend/public/fonts/snip-icons.ttf（构建时复制到 vigil/static/fonts）。
# 只子集化用到的 16 个字形（约 3.4KB），缺文件时回退到手绘线稿。
_ICON_FONT_REL = ("fonts", "snip-icons.ttf")
_ICON_GLYPHS = {
    "rect": 0xEB36,       # square
    "ellipse": 0xEF4A,    # circle
    "arrow": 0xF8CE,      # arrow_outward
    "pen": 0xF097,        # edit（铅笔）
    "highlight": 0xE3DC,  # filter_center_focus（聚光灯）
    "measure": 0xE41C,    # straighten（标尺）
    "number": 0xE242,     # format_list_numbered
    "mosaic": 0xE3EC,     # grid_on
    "text": 0xE262,       # text_fields
    "color": 0xE3B8,      # colorize（吸管取色）
    "undo": 0xE166,
    "pin": 0xF10D,        # push_pin
    "ocr": 0xE5FA,        # document_scanner
    "save": 0xF090,       # download
    "close": 0xE5CD,
    "done": 0xE668,
}
# X / 勾选墨迹的视觉重量偏大，等比归一后会压过工具图标，略收；
# 标尺与图钉本身又窄又扁，略放。其余统一按 _ICON_INK_RATIO。
_ICON_INK_RATIOS = {
    _ICON_GLYPHS["close"]: 0.74,
    _ICON_GLYPHS["done"]: 0.78,
    _ICON_GLYPHS["measure"]: 0.90,
    _ICON_GLYPHS["pin"]: 0.90,
}


def _icon_font(size: int):
    """加载随包的 Material Symbols 子集；缺文件返回 None（调用方回退手绘）。"""
    key = max(8, int(size))
    if key in _ICON_FONTS:
        return _ICON_FONTS[key] or None
    path = os.path.join(static_dir(), *_ICON_FONT_REL)
    try:
        font = ImageFont.truetype(path, key)
    except Exception:
        font = None
    _ICON_FONTS[key] = font or False
    return font


def _glyph_ink(code: int, s):
    """取字形墨迹图，最长边缩放到字号的固定比例；字体缺席返回 None。"""
    ratio = _ICON_INK_RATIOS.get(code, _ICON_INK_RATIO)
    target = max(1, int(round(s * ratio)))
    key = (code, target)
    cached = _GLYPH_INK_CACHE.get(key)
    if cached is not None:
        return cached
    render_px = max(16, int(round(s * 2)))
    font = _icon_font(render_px)
    if font is None:
        return None
    box = render_px * 2
    raw = Image.new("L", (box, box), 0)
    ImageDraw.Draw(raw).text((render_px * 0.4, render_px * 0.4), chr(code),
                             font=font, fill=255)
    bbox = raw.getbbox()
    if not bbox:
        return None
    ink = raw.crop(bbox)
    ratio = target / max(ink.size)
    size = (max(1, round(ink.width * ratio)), max(1, round(ink.height * ratio)))
    if size != ink.size:
        ink = ink.resize(size, Image.LANCZOS)
    _GLYPH_INK_CACHE[key] = ink
    return ink


def _draw_glyph(d, code: int, cx, cy, s, color) -> bool:
    """用随包图标字体画一枚字形（墨迹等比归一后居中）；字体缺席返回 False。"""
    ink = _glyph_ink(code, s)
    if ink is None:
        return False
    x = int(round(cx - ink.width / 2))
    y = int(round(cy - ink.height / 2))
    d.bitmap((x, y), ink, fill=color)
    return True


def _draw_icon(d, act, cx, cy, s, color):
    """在 (cx, cy) 画 s×s 的图标（坐标已乘超采样倍率）。

    通用动作优先用系统 Fluent 图标字体（造型成熟统一），字体缺席/无对应
    字形时回退到手绘线稿（圆头线帽、统一描边）。
    """
    glyph = _ICON_GLYPHS.get(act)
    if glyph and _draw_glyph(d, glyph, cx, cy, s, color):
        return
    w = max(1, int(round(s * 0.068)))

    def p(x, y):
        return (cx + x * s, cy + y * s)

    def seg(a, b, width=None, fill=None):
        """圆头线段：PIL 的 line 是方头，端点补圆才不显生硬。"""
        c = fill or color
        wd = width or w
        d.line([a, b], fill=c, width=wd)
        r = wd / 2.0
        for x, y in (a, b):
            d.ellipse([x - r, y - r, x + r, y + r], fill=c)

    if act == "rect":
        d.rounded_rectangle([cx - .42 * s, cy - .32 * s, cx + .42 * s, cy + .32 * s],
                            radius=.1 * s, outline=color, width=w)
    elif act == "ellipse":
        d.ellipse([cx - .42 * s, cy - .34 * s, cx + .42 * s, cy + .34 * s],
                  outline=color, width=w)
    elif act == "arrow":
        seg(p(-.4, .36), p(.2, -.2))
        d.polygon([p(.44, -.44), p(.04, -.24), p(.26, .0)], fill=color)
    elif act == "pen":
        # 线稿铅笔：笔身轮廓 + 实心笔尖（斜向右上）
        a, b = p(-.16, .32), p(-.30, .18)      # 笔尖一侧的两角
        c, dd = p(.30, -.18), p(.16, -.32)     # 尾部两角
        d.polygon([a, c, dd, b], outline=color, width=w)
        d.polygon([b, a, p(-.46, .46)], fill=color)
    elif act == "highlight":
        # 聚光灯：外圈框 + 中间亮块
        d.rounded_rectangle([cx - .42 * s, cy - .3 * s, cx + .42 * s, cy + .3 * s],
                            radius=.08 * s, outline=color, width=w)
        d.rectangle([cx - .18 * s, cy - .12 * s, cx + .18 * s, cy + .12 * s],
                    fill=color)
    elif act == "measure":
        seg(p(-.42, -.08), p(.42, -.08))
        seg(p(-.42, -.3), p(-.42, .14))
        seg(p(.42, -.3), p(.42, .14))
    elif act == "number":
        d.ellipse([cx - .3 * s, cy - .3 * s, cx + .3 * s, cy + .3 * s],
                  fill=color)
        seg(p(-.08, -.11), p(.01, -.19), fill=WHITE)
        seg(p(.01, -.19), p(.01, .15), fill=WHITE)
        seg(p(-.08, .15), p(.1, .15), fill=WHITE)   # 数字 1 的底座
    elif act == "mosaic":
        cell, step = .075 * s, .24 * s
        for gy in (-1, 0, 1):
            for gx in (-1, 0, 1):
                x, y = cx + gx * step, cy + gy * step
                d.rectangle([x - cell, y - cell, x + cell, y + cell], fill=color)
    elif act == "redact":
        d.rounded_rectangle([cx - .4 * s, cy - .27 * s, cx + .4 * s, cy + .27 * s],
                            radius=.08 * s, fill=color)
    elif act == "sensitive":
        d.rounded_rectangle([cx - .35 * s, cy - .15 * s, cx + .35 * s, cy + .36 * s],
                            radius=.08 * s, outline=color, width=w)
        d.arc([cx - .21 * s, cy - .43 * s, cx + .21 * s, cy + .08 * s],
              start=180, end=360, fill=color, width=w)
    elif act == "scroll":
        d.rounded_rectangle([cx - .27 * s, cy - .4 * s, cx + .27 * s, cy + .4 * s],
                            radius=.08 * s, outline=color, width=w)
        seg(p(0, -.24), p(0, .18))
        seg(p(-.12, .06), p(0, .18))
        seg(p(.12, .06), p(0, .18))
    elif act == "text":
        # 带衬线的 T
        seg(p(-.36, -.32), p(.36, -.32))
        seg(p(0, -.32), p(0, .36))
        seg(p(-.14, .36), p(.14, .36))
    elif act == "undo":
        d.arc([cx - .4 * s, cy - .32 * s, cx + .4 * s, cy + .42 * s],
              start=40, end=320, fill=color, width=w)
        d.polygon([p(-.46, -.2), p(-.12, -.36), p(-.12, -.02)], fill=color)
    elif act == "pin":
        # 图钉：顶帽 + 颈 + 底盘 + 针
        seg(p(-.2, -.34), p(.2, -.34))
        seg(p(-.13, -.34), p(-.13, -.08))
        seg(p(.13, -.34), p(.13, -.08))
        seg(p(-.24, -.08), p(.24, -.08))
        seg(p(0, -.08), p(0, .4))
    elif act == "ocr":
        for sx, sy, dx, dy in ((-.4, -.4, 1, 1), (.4, -.4, -1, 1),
                               (-.4, .4, 1, -1), (.4, .4, -1, -1)):
            seg(p(sx, sy), p(sx + .18 * dx, sy))
            seg(p(sx, sy), p(sx, sy + .18 * dy))
        seg(p(-.14, .12), p(0, -.14))
        seg(p(0, -.14), p(.14, .12))
        seg(p(-.08, .02), p(.08, .02))
    elif act == "ask_ai":
        # 四角星芒 + 右上小星：问 AI（高辨识度，不依赖外部图标字形）
        star = [
            p(-.06, -.42), p(.05, -.11), p(.36, 0), p(.05, .11),
            p(-.06, .42), p(-.17, .11), p(-.46, 0), p(-.17, -.11),
        ]
        d.polygon(star, outline=color, width=w)
        small = [
            p(.30, -.40), p(.34, -.29), p(.45, -.25), p(.34, -.21),
            p(.30, -.10), p(.26, -.21), p(.15, -.25), p(.26, -.29),
        ]
        d.polygon(small, fill=color)
    elif act == "translate":
        seg(p(-.42, -.25), p(.12, -.25))
        seg(p(-.15, -.4), p(-.15, -.25))
        seg(p(-.35, -.12), p(.05, .18))
        seg(p(.03, -.22), p(-.32, .18))
        seg(p(.08, .38), p(.25, -.08))
        seg(p(.25, -.08), p(.43, .38))
        seg(p(.15, .2), p(.35, .2))
    elif act == "color":
        # 取色吸管（随包图标子集没有 colorize 字形）：右上胶头 + 斜置管身 + 左下针尖。
        # 管身画成四边形而不是细线：18px 下细线+圆头会被读成「图钉」。
        d.ellipse([cx + .14 * s, cy - .44 * s, cx + .40 * s, cy - .18 * s],
                  fill=color)
        d.polygon([p(.10, -.20), p(.20, -.10), p(-.24, .24), p(-.34, .14)],
                  fill=color)
        d.polygon([p(-.50, .50), p(-.24, .32), p(-.32, .24)], fill=color)
    elif act == "save":
        seg(p(0, -.38), p(0, .1))
        d.polygon([p(0, .28), p(-.2, .02), p(.2, .02)], fill=color)
        seg(p(-.36, .14), p(-.36, .36))
        seg(p(-.36, .36), p(.36, .36))
        seg(p(.36, .36), p(.36, .14))
    elif act == "close":
        seg(p(-.3, -.3), p(.3, .3))
        seg(p(.3, -.3), p(-.3, .3))
    elif act == "done":
        seg(p(-.36, 0), p(-.08, .28))
        seg(p(-.08, .28), p(.38, -.3))


def _main_items(tools, actions, caption):
    # 状态变化时保持动作图标的位置，避免鼠标落在移动的按钮上。
    items = [("caption", "caption", 236, None)] if caption else []
    items += [(act, "tool", BTN, None) for act in tools]
    if tools or not caption:
        items.append(("sep", "sep", 0, None))
    items += [(act, "action", BTN, None) for act in actions]
    items.append(("sep", "sep", 0, None))
    items.append(("close", "action", BTN, None))
    items.append(("done", "action", DONE_W, None))
    return items


def _ctx_items(colors, text_sizes, context):
    items = []
    prefix = {"text": "size", "width": "width", "brush": "brush"}.get(context)
    if prefix:
        for label, value in text_sizes or []:
            items.append((f"{prefix}:{int(value)}", "size", SIZE_W, str(label)))
        items.append(("sep", "sep", 0, None))
    if context != "brush":      # 马赛克只有笔刷大小，颜色对它没有意义
        for color in colors:
            items.append((f"chip:{color}", "chip", CHIP_BOX, color))
    return items


def _layout(items, height):
    x = PAD
    out = []
    for act, kind, w, label in items:
        if kind == "sep":
            out.append({"kind": "sep", "x": x + SEP_GAP,
                        "y": (height - SEP_H) / 2})
            x += SEP_GAP * 2 + SEP_W
            continue
        h = SIZE_H if kind == "size" else (CHIP_BOX if kind == "chip" else BTN)
        out.append({"act": act, "kind": kind, "label": label,
                    "color": label if kind == "chip" else None,
                    "x": x, "y": (height - h) / 2, "w": w, "h": h})
        x += w + GAP
    return x - GAP + PAD, out


def _text_center(d, text, cx, cy, font, fill):
    box = d.textbbox((0, 0), text, font=font)
    d.text((cx - (box[2] - box[0]) / 2 - box[0],
            cy - (box[3] - box[1]) / 2 - box[1]), text, font=font, fill=fill)


def _draw_caption(draw, caption, x, cy, width, scale):
    font = _font(round(11 * scale))
    limit = width - 12 * scale
    lines = caption.splitlines()[:2]
    spacing = round(15 * scale)
    for index, line in enumerate(lines):
        if draw.textlength(line, font=font) > limit:
            while line and draw.textlength(line + "…", font=font) > limit:
                line = line[:-1]
            line += "…"
        y = cy + (index - (len(lines) - 1) / 2) * spacing
        box = draw.textbbox((0, 0), line, font=font)
        draw.text((x + 6 * scale, y - (box[1] + box[3]) / 2),
                  line, font=font, fill=TEXT)


def _size_dot_radius(kind, value):
    """宽度/笔刷档位的圆点半径（逻辑 px）：点径随粗细放大，代替数字。"""
    if kind == "brush":
        return max(2.5, min(9.0, float(value) * 0.225))
    return max(2.0, min(7.5, float(value) + 0.5))


@lru_cache(maxsize=1)
def _panel_background(size, pad, scale, main_panel, context_panel):
    """同一布局的按钮高亮共用阴影和底色，只保留最近一张超采样底图。"""
    main_x, main_w = main_panel
    canvas = Image.new("RGBA", size, (0, 0, 0, 0))
    shadow = Image.new("RGBA", size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([(pad + main_x * scale) * SS,
                          (pad + 2 * scale) * SS,
                          (pad + (main_x + main_w) * scale) * SS,
                          (pad + (TB_H + 2 * scale)) * SS],
                         radius=RADIUS * scale * SS, fill=SHADOW)
    if context_panel:
        ctx_x, ctx_y, ctx_w = context_panel
        sd.rounded_rectangle([(pad + ctx_x * scale) * SS,
                              (pad + (ctx_y + 2 * scale)) * SS,
                              (pad + (ctx_x + ctx_w) * scale) * SS,
                              (pad + (ctx_y + CTX_H + 2 * scale)) * SS],
                             radius=CTX_RADIUS * scale * SS, fill=SHADOW)
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(2, 5 * scale * SS)))
    canvas.alpha_composite(shadow)

    d = ImageDraw.Draw(canvas)
    d.rounded_rectangle([(pad + main_x * scale) * SS, pad * SS,
                         (pad + (main_x + main_w) * scale) * SS,
                         (pad + TB_H * scale) * SS],
                        radius=RADIUS * scale * SS, fill=BG, outline=BORDER,
                        width=max(1, int(round(scale * SS))))
    if context_panel:
        d.rounded_rectangle([(pad + ctx_x * scale) * SS,
                             (pad + ctx_y * scale) * SS,
                             (pad + (ctx_x + ctx_w) * scale) * SS,
                             (pad + (ctx_y + CTX_H) * scale) * SS],
                            radius=CTX_RADIUS * scale * SS, fill=BG,
                            outline=BORDER,
                            width=max(1, int(round(scale * SS))))
    return canvas


def build(tools, colors, actions, *, selected_tool=None, selected_color=None,
          hover=None, undo_enabled=True, scale=1.0, context="color",
          text_sizes=None, text_size=None, caption="", disabled_actions=()):
    """渲染单行或双行截图工具条。

    context: text = 第二行「小中大 + 色板」；color = 只有色板；none = 不显示
    第二行。返回 {w, h, pad, image, buttons}，buttons 坐标相对整体左上角。
    """
    scale = max(1.0, min(2.5, float(scale or 1.0)))
    main_w, main_items = _layout(_main_items(tools, actions, caption), TB_H)
    has_ctx = context in ("text", "color", "width", "brush")
    ctx_w, ctx_items = (_layout(_ctx_items(colors, text_sizes, context), CTX_H)
                        if has_ctx else (0, []))
    width_l = max(main_w, ctx_w)
    height_l = TB_H + (CTX_GAP + CTX_H if has_ctx else 0)
    main_x = (width_l - main_w) / 2
    ctx_x = (width_l - ctx_w) / 2
    ctx_y = TB_H + CTX_GAP

    width = max(1, int(round(width_l * scale)))
    height = max(1, int(round(height_l * scale)))
    pad = max(1, int(round(MARGIN * scale)))

    def phys(v):
        return int(round(v * scale))

    buttons = []
    draw_main, draw_ctx = [], []
    for it in main_items:
        if it["kind"] == "sep":
            draw_main.append({"kind": "sep", "x": phys(main_x + it["x"]),
                              "y": phys(it["y"])})
            continue
        item = {"act": it["act"], "kind": it["kind"],
                "x": phys(main_x + it["x"]), "y": phys(it["y"]),
                "w": phys(it["w"]), "h": phys(it["h"])}
        draw_main.append(item)
        if it["kind"] != "caption":
            buttons.append(dict(item))
    for it in ctx_items:
        if it["kind"] == "sep":
            draw_ctx.append({"kind": "sep", "x": phys(ctx_x + it["x"]),
                             "y": phys(ctx_y + it["y"])})
            continue
        item = {"act": it["act"], "kind": it["kind"], "label": it["label"],
                "color": it["color"],
                "x": phys(ctx_x + it["x"]), "y": phys(ctx_y + it["y"]),
                "w": phys(it["w"]), "h": phys(it["h"])}
        draw_ctx.append(item)
        buttons.append({k: item[k] for k in ("act", "kind", "x", "y", "w", "h")})

    image_size = (width + pad * 2, height + pad * 2)
    render_size = tuple(side * SS for side in image_size)
    context_panel = (ctx_x, ctx_y, ctx_w) if has_ctx else None
    background = _panel_background(render_size, pad, scale,
                                   (main_x, main_w), context_panel)
    canvas = background.copy()  # 悬停与选中态只画在副本上
    d = ImageDraw.Draw(canvas)

    icon_size = 18 * scale * SS
    for it in draw_main:
        if it["kind"] == "sep":
            sx = (pad + it["x"]) * SS
            y0 = (pad + it["y"]) * SS
            y1 = (pad + it["y"] + SEP_H * scale) * SS
            d.line([sx, y0, sx, y1], fill=SEP, width=max(1, int(round(SS))))
            continue
        act, kind = it["act"], it["kind"]
        bx = (pad + it["x"]) * SS
        by = (pad + it["y"]) * SS
        bw, bh = it["w"] * SS, it["h"] * SS
        cx, cy = bx + bw / 2, by + bh / 2
        if kind == "caption":
            _draw_caption(d, caption, bx, cy, bw, scale * SS)
            continue
        is_hover = hover == act
        is_selected = (kind == "tool" and selected_tool == act)
        is_done = act == "done"
        is_close = act == "close"
        disabled = act in disabled_actions or (act == "undo" and not undo_enabled)

        if is_selected and not disabled:
            d.rounded_rectangle([bx, by, bx + bw, by + bh],
                                radius=9 * scale * SS, fill=ACCENT_WEAK)
        elif is_hover and not disabled:
            fill = ACCENT_WEAK if is_done else DANGER_HOVER if is_close else HOVER
            d.rounded_rectangle([bx, by, bx + bw, by + bh],
                                radius=9 * scale * SS, fill=fill)

        if disabled:
            icon_color = MUTED
        elif is_selected or is_done:
            icon_color = ACCENT
        elif is_close:
            icon_color = DANGER      # 关闭固定红、确认固定绿（参考主流截图工具）
        else:
            icon_color = TEXT2
        _draw_icon(d, act, cx, cy, icon_size, icon_color)

    size_font = _font(max(9, int(round(12 * scale * SS))), bold=True)
    for it in draw_ctx:
        if it["kind"] == "sep":
            sx = (pad + it["x"]) * SS
            y0 = (pad + it["y"]) * SS
            y1 = (pad + it["y"] + SEP_H * scale) * SS
            d.line([sx, y0, sx, y1], fill=SEP, width=max(1, int(round(SS))))
            continue
        act, kind = it["act"], it["kind"]
        bx = (pad + it["x"]) * SS
        by = (pad + it["y"]) * SS
        bw, bh = it["w"] * SS, it["h"] * SS
        cx, cy = bx + bw / 2, by + bh / 2
        is_hover = hover == act
        if kind == "chip":
            color = _rgb(it["color"])
            r = CHIP_R * scale * SS
            selected = act == f"chip:{selected_color}"
            if selected or is_hover:
                ring = ACCENT if selected else TEXT2
                d.ellipse([cx - r - 3 * scale * SS, cy - r - 3 * scale * SS,
                           cx + r + 3 * scale * SS, cy + r + 3 * scale * SS],
                          outline=ring,
                          width=max(1, int(round(
                              (2 if selected else 1) * scale * SS))))
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=color,
                      outline=SWATCH_BORDER,
                      width=max(1, int(round(scale * SS))))
            continue

        value = int(act.split(":", 1)[1])
        selected = text_size is not None and int(text_size) == value
        if selected:
            d.rounded_rectangle([bx, by, bx + bw, by + bh],
                                radius=7 * scale * SS, fill=ACCENT_WEAK)
            fill = ACCENT
        elif is_hover:
            d.rounded_rectangle([bx, by, bx + bw, by + bh],
                                radius=7 * scale * SS, fill=HOVER)
            fill = TEXT
        else:
            fill = TEXT2
        if act.startswith(("width:", "brush:")):
            prefix = act.split(":", 1)[0]
            r = _size_dot_radius(prefix, value) * scale * SS
            d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill,
                      outline=SWATCH_BORDER,
                      width=max(1, int(round(scale * SS))))
        else:
            _text_center(d, it["label"], cx, cy, size_font, fill)

    image = canvas.resize(image_size, Image.LANCZOS)
    return {"w": width, "h": height, "pad": pad, "image": image,
            "buttons": buttons}


def render_tooltip(text: str, scale: float = 1.0) -> Image.Image:
    """悬停提示：浅色圆角小气泡（抗锯齿），返回带阴影留白的 RGBA 图。"""
    scale = max(1.0, min(2.5, float(scale or 1.0)))
    text = str(text or "")
    if not text:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    S = 4
    font = _font(max(9, int(round(11 * scale * S))))
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    bbox = probe.textbbox((0, 0), text, font=font)
    tw, th = max(1, bbox[2] - bbox[0]), max(1, bbox[3] - bbox[1])
    px, py = int(round(8 * scale * S)), int(round(5 * scale * S))
    margin = int(round(6 * scale * S))
    bw, bh = tw + px * 2, th + py * 2
    img = Image.new("RGBA", (bw + margin * 2, bh + margin * 2), (0, 0, 0, 0))
    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([margin, margin + 2 * scale * S,
                          margin + bw, margin + bh + 2 * scale * S],
                         radius=7 * scale * S, fill=(15, 23, 42, 55))
    shadow = shadow.filter(ImageFilter.GaussianBlur(max(1, 3 * scale * S)))
    img.alpha_composite(shadow)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([margin, margin, margin + bw, margin + bh],
                        radius=7 * scale * S, fill=BG, outline=BORDER,
                        width=max(1, int(round(scale * S))))
    d.text((margin + px - bbox[0], margin + py - bbox[1]), text,
           font=font, fill=TEXT)
    out_w = max(1, int(round(img.width / S)))
    out_h = max(1, int(round(img.height / S)))
    return img.resize((out_w, out_h), Image.LANCZOS)
