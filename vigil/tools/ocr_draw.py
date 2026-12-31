"""截图工具标注 RGBA 渲染器（箭头 / 椭圆 / 矩形 / 路径 / 测量标尺 / 序号 / 聚光灯遮罩）。

从 vigil/tools/ocr_tools.py 拆分出来，对外仍由 ocr_tools 门面统一导出以保持所有调用与测试兼容。
"""
from __future__ import annotations

import logging
import math
import os

from .snip_annot import (
    ARROW_STROKE,
    MOSAIC_BRUSH,
    NUMBER_RADIUS,
    TEXT_FONT_PX,
    annot_bbox,
    arrow_polygon,
    measure_layout,
    shape_layer_bounds,
    text_line_px,
)
from .snip_sensitive import REDACTION_EDGE, REDACTION_FILL

log = logging.getLogger("vigil.ocr")
MOSAIC_BLOCK = 10          # 马赛克像素块边长（预览与导出同口径）

def _arrow_rgba(x0, y0, x1, y1, color: str, stroke: int = ARROW_STROKE,
                scale: int = 3):
    """箭头栅格化（超采样抗锯齿）→ (RGBA 图像, 左上角 x, y)。

    Tk 画布没有抗锯齿，直接画多边形在斜线上全是硬台阶；画布预览与成图导出
    都走这里，形状与边缘才能一致。图只覆盖箭头包围盒（含 2px 余量）。
    """
    from PIL import Image, ImageDraw
    pts = arrow_polygon(x0, y0, x1, y1, stroke=stroke)
    if not pts:
        return None, 0, 0
    pad = stroke + 2
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    left = int(math.floor(min(xs))) - pad
    top = int(math.floor(min(ys))) - pad
    w = int(math.ceil(max(xs))) + pad - left
    h = int(math.ceil(max(ys))) + pad - top
    # 超大箭头降倍率：拖动预览别为几百万像素做无效功（常见箭头远低于阈值）
    if w * h > 1_200_000:
        scale = 1
    elif w * h > 400_000:
        scale = min(scale, 2)
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    ImageDraw.Draw(layer).polygon(
        [((px - left) * scale, (py - top) * scale) for px, py in pts], fill=color)
    if scale == 1:   # 大图已降级到 1×：同尺寸再过一遍 LANCZOS 是白烧 CPU
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _ellipse_rgba(x0, y0, x1, y1, color: str, width: int = 3, scale: int = 3):
    """椭圆描边栅格化（超采样抗锯齿）→ (RGBA 图像, 左上角 x, y)。

    与箭头同一套思路：Tk 画布不做抗锯齿，圆形/椭圆的弧线全是硬台阶。
    只覆盖椭圆包围盒（含线宽余量）；太小/退化的框返回空。
    """
    from PIL import Image, ImageDraw
    # 拖动方向任意：PIL 的 ellipse 要求 x1>=x0、y1>=y0（从右往左拖会 ValueError）
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None, 0, 0
    pad = width + 1
    left = int(math.floor(x0)) - pad
    top = int(math.floor(y0)) - pad
    w = int(math.ceil(x1)) + pad - left
    h = int(math.ceil(y1)) + pad - top
    if w < 2 or h < 2:
        return None, 0, 0
    if w * h > 1_200_000:
        scale = 1
    elif w * h > 400_000:
        scale = min(scale, 2)
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    ImageDraw.Draw(layer).ellipse(
        [(x0 - left) * scale, (y0 - top) * scale,
         (x1 - left) * scale, (y1 - top) * scale],
        outline=color, width=max(1, width * scale))
    if scale == 1:   # 大图已降级到 1×：同尺寸再过一遍 LANCZOS 是白烧 CPU
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _rect_rgba(x0, y0, x1, y1, color: str, width: int = 3, scale: int = 3):
    """矩形描边栅格化（超采样抗锯齿）→ (RGBA 图像, 左上角 x, y)。"""
    from PIL import Image, ImageDraw
    # 拖动方向任意：PIL 的 rectangle/ellipse 要求 x1>=x0、y1>=y0，
    # 从右往左/从下往上拖时这里必须自己归一（2026-10 真实报错）
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None, 0, 0
    pad = width + 1
    left = int(math.floor(x0)) - pad
    top = int(math.floor(y0)) - pad
    w = int(math.ceil(x1)) + pad - left
    h = int(math.ceil(y1)) + pad - top
    if w * h > 1_200_000:
        scale = 1
    elif w * h > 400_000:
        scale = min(scale, 2)
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rectangle(
        [(x0 - left) * scale, (y0 - top) * scale,
         (x1 - left) * scale, (y1 - top) * scale],
        outline=color, width=max(1, width * scale))
    if scale == 1:   # 大图已降级到 1×：同尺寸再过一遍 LANCZOS 是白烧 CPU
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _path_rgba(points, color: str, width: int = 3, scale: int = 3):
    """自由笔迹栅格化（超采样抗锯齿）→ (RGBA 图像, 左上角 x, y)。

    与导出同一套画法（round join + 圆头）；单点退化成圆点。
    拖动预览按「小段」调用，笔迹再长也不会每帧重画整条。
    """
    from PIL import Image, ImageDraw
    if not points:
        return None, 0, 0
    pad = width + 1
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    left = int(math.floor(min(xs))) - pad
    top = int(math.floor(min(ys))) - pad
    w = int(math.ceil(max(xs))) + pad - left
    h = int(math.ceil(max(ys))) + pad - top
    if w < 2 or h < 2:
        return None, 0, 0
    if w * h > 1_200_000:
        scale = 1
    elif w * h > 400_000:
        scale = min(scale, 2)
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    pts = [((x - left) * scale, (y - top) * scale) for x, y in points]
    r = max(1.0, width * scale / 2.0)
    if len(pts) == 1:
        px, py = pts[0]
        d.ellipse([px - r, py - r, px + r, py + r], fill=color)
    else:
        d.line(pts, fill=color, width=max(1, width * scale), joint="curve")
        # 圆头：分段预览时相邻两段叠起来才不会有接缝
        for px, py in (pts[0], pts[-1]):
            d.ellipse([px - r, py - r, px + r, py + r], fill=color)
    if scale == 1:   # 大图已降级到 1×：同尺寸再过一遍 LANCZOS 是白烧 CPU
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _annot_font(size: int, bold: bool = False):
    """标注用字体（与工具条同一套 fallback：msyh 系 → PIL 默认）。"""
    from PIL import ImageFont
    names = ("msyhbd.ttc", "msyh.ttc") if bold else ("msyh.ttc", "msyhbd.ttc")
    for name in names:
        try:
            return ImageFont.truetype(name, max(8, int(size)))
        except Exception:
            log.debug("OCR 标注字体 %s 加载失败，尝试备用字体", name, exc_info=True)
            continue
    return ImageFont.load_default()


SPOTLIGHT_ALPHA = 118      # 聚光灯遮罩浓度（0~255）：亮区外压一层半透明黑


def _spotlight_shade(w, h, spots, sx, sy):
    """聚光灯遮罩：整块黑 + 若干透明矩形（坐标相对 sx,sy）。"""
    from PIL import Image, ImageDraw
    w, h = max(1, int(w)), max(1, int(h))
    alpha = Image.new("L", (w, h), SPOTLIGHT_ALPHA)
    d = ImageDraw.Draw(alpha)
    for a in spots:
        x0 = max(0, min(w, int(round(a["x0"] - sx))))
        x1 = max(0, min(w, int(round(a["x1"] - sx))))
        y0 = max(0, min(h, int(round(a["y0"] - sy))))
        y1 = max(0, min(h, int(round(a["y1"] - sy))))
        if x1 > x0 and y1 > y0:
            d.rectangle([x0, y0, x1, y1], fill=0)
    shade = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shade.putalpha(alpha)
    return shade


def _measure_rgba(x0, y0, x1, y1, color: str, width: int = 2,
                  scale: int = 3, downscale: bool = True):
    """测距标注（线 + 两端刻线 + 「N px」）：超采样抗锯齿。"""
    from PIL import Image, ImageDraw
    lay = measure_layout(x0, y0, x1, y1)
    if lay is None:
        return None, 0, 0
    label = f"{int(round(lay['length']))} px"
    font = _annot_font(12 * scale)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    tb = probe.textbbox((0, 0), label, font=font)
    tw, th = max(1, tb[2] - tb[0]), max(1, tb[3] - tb[1])
    tx, ty = lay["text"]
    pad = max(3, width + 1)
    xs = [x0, x1, tx - tw / (2.0 * scale), tx + tw / (2.0 * scale)]
    ys = [y0, y1, ty - th / float(scale), ty]
    for (ax, ay), (bx, by) in lay["ticks"]:
        xs += [ax, bx]
        ys += [ay, by]
    left = int(math.floor(min(xs))) - pad
    top = int(math.floor(min(ys))) - pad
    w = int(math.ceil(max(xs))) + pad - left
    h = int(math.ceil(max(ys))) + pad - top
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    def pt(x, y):
        return ((x - left) * scale, (y - top) * scale)

    line_w = max(1, int(round(width * scale)))
    d.line([pt(x0, y0), pt(x1, y1)], fill=color, width=line_w)
    for (ax, ay), (bx, by) in lay["ticks"]:
        d.line([pt(ax, ay), pt(bx, by)], fill=color, width=line_w)
    d.text(pt(tx, ty), label, font=font, fill=color, anchor="mb")
    if not downscale:
        return layer, left, top
    if scale == 1:
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _number_rgba(x, y, number, color: str = "#1f2328", scale: int = 3,
                 downscale: bool = True):
    """序号标记：实心圆 + 白色数字（超采样抗锯齿）。"""
    from PIL import Image, ImageDraw
    r = NUMBER_RADIUS
    pad = 2
    left = int(math.floor(x - r)) - pad
    top = int(math.floor(y - r)) - pad
    w = int(math.ceil(x + r)) + pad - left
    h = int(math.ceil(y + r)) + pad - top
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = (x - left) * scale, (y - top) * scale
    rr = r * scale
    d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=color)
    d.text((cx, cy), str(number), font=_annot_font(12 * scale, bold=True),
           fill="#ffffff", anchor="mm")
    if not downscale:
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _alpha_paste(dst, stamp, x, y):
    """把 RGBA 小图安全合成到 dst：越界（含负坐标）自动裁剪，不抛异常。"""
    x, y = int(round(x)), int(round(y))
    sx0, sy0 = max(0, -x), max(0, -y)
    sx1 = min(stamp.width, dst.width - x)
    sy1 = min(stamp.height, dst.height - y)
    if sx1 <= sx0 or sy1 <= sy0:
        return
    dst.alpha_composite(stamp.crop((sx0, sy0, sx1, sy1)), (x + sx0, y + sy0))


def _render_annotations(img, annots: list, ox: int, oy: int):
    """把画布上的标注烙进成图。annots 坐标为屏幕坐标，ox/oy 为裁剪原点。

    形状（矩形/椭圆/箭头/画笔）先画在 2~3 倍透明层再缩回：PIL 直接画也没有
    抗锯齿，斜线边缘全是硬台阶（2026-10 用户反馈箭头「没别人的好看」）。
    文字仍按 1 倍画（缩放会让字形发虚）；马赛克要取样原图，直接烙在底图上。
    """
    from PIL import Image, ImageDraw, ImageFont
    src = img.convert("RGB")
    out = src.copy()
    fonts = {}

    def text_font(size):
        size = max(8, int(size or TEXT_FONT_PX))
        f = fonts.get(size)
        if f is None:
            try:
                f = ImageFont.truetype("msyh.ttc", size)
            except Exception:
                f = ImageFont.load_default()
            fonts[size] = f
        return f

    for a in annots:
        if a["type"] != "mosaic":
            continue
        pts = [(x - ox, y - oy) for x, y in (a.get("pts") or [])]
        if not pts:
            continue
        w, h = out.size
        mask = Image.new("L", (w, h), 0)
        md = ImageDraw.Draw(mask)
        brush = max(2, int(a.get("size") or MOSAIC_BRUSH))
        r = brush / 2.0
        if len(pts) == 1:
            px, py = pts[0]
            md.ellipse([px - r, py - r, px + r, py + r], fill=255)
        else:
            md.line(pts, fill=255, width=brush, joint="curve")
            for px, py in (pts[0], pts[-1]):
                md.ellipse([px - r, py - r, px + r, py + r], fill=255)
        block = max(2, int(a.get("block") or MOSAIC_BLOCK))
        small = src.resize(
            (max(1, w // block), max(1, h // block)),
            Image.NEAREST)
        out.paste(small.resize((w, h), Image.NEAREST), (0, 0), mask)

    spots = [a for a in annots if a["type"] == "spotlight"]
    if spots:
        # 聚光灯：先把亮区外整体压暗，再画其它标注（标注保持明亮）
        out = Image.alpha_composite(
            out.convert("RGBA"),
            _spotlight_shade(out.width, out.height, spots, ox, oy)).convert("RGB")
    shapes = [a for a in annots
              if a["type"] in ("rect", "ellipse", "arrow", "pen",
                               "measure", "number")]
    bounds = shape_layer_bounds(shapes, out.size, ox, oy)
    if bounds:
        # 3 倍层在 2560×1440 上要 132MB——按画面大小降倍率；2 倍已足够平滑
        pixels = out.width * out.height
        ss = 1 if pixels > 8_000_000 else (2 if pixels > 1_500_000 else 3)
        left, top, right, bottom = bounds
        layer_size = (right - left, bottom - top)
        layer = Image.new("RGBA", (layer_size[0] * ss, layer_size[1] * ss), (0, 0, 0, 0))
        ox += left
        oy += top
        ld = ImageDraw.Draw(layer)
        for a in shapes:
            t, c = a["type"], a.get("color", "#e5484d")
            if t == "rect":
                ld.rectangle([(a["x0"] - ox) * ss, (a["y0"] - oy) * ss,
                              (a["x1"] - ox) * ss, (a["y1"] - oy) * ss],
                             outline=c, width=int(a.get("width") or 3) * ss)
            elif t == "ellipse":
                ld.ellipse([(a["x0"] - ox) * ss, (a["y0"] - oy) * ss,
                            (a["x1"] - ox) * ss, (a["y1"] - oy) * ss],
                           outline=c, width=int(a.get("width") or 3) * ss)
            elif t == "arrow":
                pts = arrow_polygon(a["x0"] - ox, a["y0"] - oy,
                                    a["x1"] - ox, a["y1"] - oy,
                                    stroke=int(a.get("width") or ARROW_STROKE))
                if pts:
                    ld.polygon([(px * ss, py * ss) for px, py in pts], fill=c)
            elif t == "pen":
                pts = [((x - ox) * ss, (y - oy) * ss) for x, y in a["pts"]]
                pen_w = int(a.get("width") or 3)
                if len(pts) > 1:
                    ld.line(pts, fill=c, width=pen_w * ss, joint="curve")
                    r = pen_w * ss / 2.0    # 圆头：与画布预览的分段笔迹同一画法
                    for px, py in (pts[0], pts[-1]):
                        ld.ellipse([px - r, py - r, px + r, py + r], fill=c)
            elif t == "measure":
                stamp, sx, sy = _measure_rgba(
                    a["x0"] - ox, a["y0"] - oy, a["x1"] - ox, a["y1"] - oy,
                    c, width=int(a.get("width") or 2),
                    scale=ss, downscale=False)
                if stamp is not None:
                    _alpha_paste(layer, stamp, sx * ss, sy * ss)
            elif t == "number":
                stamp, sx, sy = _number_rgba(
                    a["x"] - ox, a["y"] - oy, a.get("n", 1), c,
                    scale=ss, downscale=False)
                if stamp is not None:
                    _alpha_paste(layer, stamp, sx * ss, sy * ss)
        if ss != 1:
            layer = layer.resize(layer_size, Image.LANCZOS)
        region = out.crop(bounds).convert("RGBA")
        out.paste(Image.alpha_composite(region, layer).convert("RGB"), (left, top))
        ox -= left
        oy -= top

    d = ImageDraw.Draw(out)
    for a in annots:
        if a["type"] == "text":
            d.text((a["x"] - ox, a["y"] - oy), a.get("text", ""),
                   fill=a.get("color", "#e5484d"),
                   font=text_font(a.get("size")))
    # 不论标注顺序如何，实心遮挡必须最后绘制，避免后续标注暴露内容。
    for a in annots:
        if a["type"] == "redact":
            d.rectangle((a["x0"] - ox, a["y0"] - oy,
                         a["x1"] - ox - 1, a["y1"] - oy - 1),
                        fill=REDACTION_FILL, outline=REDACTION_EDGE)
    return out

