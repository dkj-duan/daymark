"""截图工具条的视觉渲染（PIL 纯函数，不依赖 Tk）。

参考主流截图工具的做法：**双行浮动面板**——第一行工具 + 操作，第二行是
上下文面板（文字小/中/大 + 颜色板），工具条浅色、圆角、带阴影；图标由
PIL 超采样绘制，Tk 侧只贴图和接线。

布局/颜色/命中盒都收在这里，ocr_tools 不再用 Tk 原语硬画工具条。
依赖方向：ocr_tools → snip_toolbar → Pillow（截图链路才导入）。
"""
from __future__ import annotations

from PIL import Image, ImageDraw, ImageFilter, ImageFont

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
            continue
    return ImageFont.load_default()


def _draw_icon(d, act, cx, cy, s, color):
    """在 (cx, cy) 画 s×s 的线性图标（坐标已乘超采样倍率）。"""
    w = max(1, int(round(s * 0.105)))

    def p(x, y):
        return (cx + x * s, cy + y * s)

    if act == "rect":
        d.rounded_rectangle([cx - .42 * s, cy - .32 * s, cx + .42 * s, cy + .32 * s],
                            radius=.09 * s, outline=color, width=w)
    elif act == "ellipse":
        d.ellipse([cx - .42 * s, cy - .33 * s, cx + .42 * s, cy + .33 * s],
                  outline=color, width=w)
    elif act == "arrow":
        d.line([p(-.42, .36), p(.22, -.22)], fill=color, width=w)
        d.polygon([p(.44, -.44), p(.04, -.22), p(.28, .02)], fill=color)
    elif act == "pen":
        # 铅笔剪影：粗笔身 + 圆锥笔尖 + 分界线
        a = p(.435, -.265)
        b = p(.265, -.435)
        c = p(-.165, -.005)
        dd = p(.005, .165)
        d.polygon([a, b, c, dd], fill=color)
        d.polygon([dd, c, p(-.45, .45)], fill=color)
        d.line([dd, c], fill=(255, 255, 255, 130),
               width=max(1, int(round(.06 * s))))
    elif act == "mosaic":
        cell = .09 * s
        for gy in (-1, 0, 1):
            for gx in (-1, 0, 1):
                x, y = cx + gx * .25 * s, cy + gy * .25 * s
                d.rectangle([x - cell, y - cell, x + cell, y + cell], fill=color)
    elif act == "text":
        d.line([p(-.38, -.34), p(.38, -.34)], fill=color, width=w)
        d.line([p(0, -.34), p(0, .38)], fill=color, width=w)
    elif act == "undo":
        d.arc([cx - .38 * s, cy - .3 * s, cx + .38 * s, cy + .42 * s],
              start=35, end=320, fill=color, width=w)
        d.polygon([p(-.44, -.2), p(-.12, -.36), p(-.12, -.02)], fill=color)
    elif act == "pin":
        d.rounded_rectangle([cx - .29 * s, cy - .42 * s,
                             cx + .29 * s, cy - .15 * s],
                            radius=.07 * s, fill=color)
        d.line([p(0, -.15), p(0, .28)], fill=color, width=w)
        d.polygon([p(0, .44), p(-.09, .28), p(.09, .28)], fill=color)
    elif act == "ocr":
        for sx, sy, dx, dy in ((-.42, -.42, 1, 1), (.42, -.42, -1, 1),
                               (-.42, .42, 1, -1), (.42, .42, -1, -1)):
            d.line([p(sx, sy), p(sx + .2 * dx, sy)], fill=color, width=w)
            d.line([p(sx, sy), p(sx, sy + .2 * dy)], fill=color, width=w)
        d.line([p(-.18, -.08), p(.18, -.08)], fill=color, width=w)
        d.line([p(0, -.08), p(0, .3)], fill=color, width=w)
    elif act == "save":
        d.line([p(0, -.4), p(0, .1)], fill=color, width=w)
        d.polygon([p(0, .28), p(-.22, .04), p(.22, .04)], fill=color)
        d.line([p(-.38, .16), p(-.38, .38), p(.38, .38), p(.38, .16)],
               fill=color, width=w)
    elif act == "close":
        d.line([p(-.3, -.3), p(.3, .3)], fill=color, width=w)
        d.line([p(.3, -.3), p(-.3, .3)], fill=color, width=w)
    elif act == "done":
        d.line([p(-.36, 0), p(-.08, .3), p(.38, -.3)], fill=color, width=w,
               joint="curve")


def _main_items(tools, actions):
    items = [(act, "tool", BTN, None) for act in tools]
    items.append(("sep", "sep", 0, None))
    items += [(act, "action", BTN, None) for act in actions]
    items.append(("sep", "sep", 0, None))
    items.append(("close", "action", BTN, None))
    items.append(("done", "action", DONE_W, None))
    return items


def _ctx_items(colors, text_sizes, context):
    items = []
    if context == "text":
        for label, value in text_sizes or []:
            items.append((f"size:{int(value)}", "size", SIZE_W, str(label)))
        items.append(("sep", "sep", 0, None))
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


def build(tools, colors, actions, *, selected_tool=None, selected_color=None,
          hover=None, undo_enabled=True, scale=1.0, context="color",
          text_sizes=None, text_size=None):
    """渲染双行工具条。

    context: text = 第二行「小中大 + 色板」；color = 只有色板；none = 不显示
    第二行。返回 {w, h, pad, image, buttons}，buttons 坐标相对整体左上角。
    """
    scale = max(1.0, min(2.5, float(scale or 1.0)))
    main_w, main_items = _layout(_main_items(tools, actions), TB_H)
    has_ctx = context in ("text", "color")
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

    W = (width + pad * 2) * SS
    H = (height + pad * 2) * SS
    canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([(pad + main_x * scale) * SS,
                          (pad + 2 * scale) * SS,
                          (pad + (main_x + main_w) * scale) * SS,
                          (pad + (TB_H + 2 * scale)) * SS],
                         radius=RADIUS * scale * SS, fill=SHADOW)
    if has_ctx:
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
    if has_ctx:
        d.rounded_rectangle([(pad + ctx_x * scale) * SS,
                             (pad + ctx_y * scale) * SS,
                             (pad + (ctx_x + ctx_w) * scale) * SS,
                             (pad + (ctx_y + CTX_H) * scale) * SS],
                            radius=CTX_RADIUS * scale * SS, fill=BG,
                            outline=BORDER,
                            width=max(1, int(round(scale * SS))))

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
        is_hover = hover == act
        is_selected = (kind == "tool" and selected_tool == act)
        is_done = act == "done"
        is_close = act == "close"
        disabled = act == "undo" and not undo_enabled

        if is_selected:
            d.rounded_rectangle([bx, by, bx + bw, by + bh],
                                radius=9 * scale * SS, fill=ACCENT_WEAK)
        elif is_done:
            if is_hover:
                d.rounded_rectangle([bx, by, bx + bw, by + bh],
                                    radius=9 * scale * SS, fill=ACCENT_WEAK)
        elif is_hover and not disabled:
            fill = DANGER_HOVER if is_close else HOVER
            d.rounded_rectangle([bx, by, bx + bw, by + bh],
                                radius=9 * scale * SS, fill=fill)

        if is_selected or is_done:
            icon_color = ACCENT
        elif is_close and is_hover:
            icon_color = DANGER
        elif disabled:
            icon_color = MUTED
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
        _text_center(d, it["label"], cx, cy, size_font, fill)

    image = canvas.resize((width + pad * 2, height + pad * 2), Image.LANCZOS)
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
