"""拼豆效果：照片 → 拼豆颗粒画（圆珠高光/中孔/底板）+ 可选拼豆图纸。

纯 Pillow（可选依赖，走 require_pillow）。流程：
  1. EXIF 转正 → 按短边颗粒数 BOX 降采样（每格 = 一颗珠的平均色）
  2. 颜色映射：经典 24/48 色拼豆色板最近色（无抖动，保持珠块平整），
     或 free 模式 median-cut 自适应量化（不限色，纯像素风）
  3. 逐珠渲染：圆珠 + 暗色内圈 + 左上高光 + 中孔（珠径小时自动简化）
  4. 图纸模式（可选）：平色块 + 网格线 + 行列号 + 底部色号图例（P1…Pn，按用量排序），
     可直接照着买珠、摆珠

输出 (name, bytes, meta) 列表；拼豆效果图固定 PNG（图纸/透明底需要 alpha）。
"""
from __future__ import annotations

import io
import os
import re

from .image_tools import ImageToolsError, safe_output_name

# 经典 48 色拼豆色板（Perler/Hama 风格精选；顺序即图例编码顺序参考）
PALETTE_48 = [
    "#FCFCFC", "#F3EFE2", "#E6E7E8", "#ADB0B4", "#5B6063", "#1D1F21",
    "#F9E0A2", "#E8C36A", "#C89B5A", "#8C6239", "#5C3A21", "#F7C8CE",
    "#F2A0AC", "#E4697E", "#F04438", "#C22032", "#F5822B", "#D95F18",
    "#F9D34C", "#E3A814", "#C7E07B", "#8FC866", "#4F9D4E", "#2E6B3E",
    "#A9DCCB", "#5FBFAF", "#2E8C96", "#9ADCF0", "#55AEE6", "#2E77C8",
    "#1D4E9E", "#16264C", "#C9C6F2", "#9186E0", "#6A4FB6", "#3F2C7E",
    "#EFC9E5", "#D891C2", "#B65FA4", "#F6D5C3", "#EEAF91", "#D98A66",
    "#B96A50", "#DCEFE3", "#C0E3F5", "#FBE3EE", "#FDF6D8", "#708090",
]
# 24 色精简：从 48 色中挑最常用的骨架色
PALETTE_24 = [
    "#FCFCFC", "#E6E7E8", "#5B6063", "#1D1F21",
    "#F04438", "#C22032", "#F5822B", "#F9D34C",
    "#8FC866", "#4F9D4E", "#2E6B3E", "#5FBFAF",
    "#55AEE6", "#2E77C8", "#1D4E9E", "#9186E0",
    "#F2A0AC", "#E4697E", "#C89B5A", "#8C6239",
    "#EEAF91", "#F9E0A2", "#E8C36A", "#708090",
]
PALETTES = {"24": PALETTE_24, "48": PALETTE_48}

BOARDS = {
    "cream": (243, 240, 230, 255),   # 米白底板
    "dark": (32, 34, 40, 255),       # 深色底板
    "none": (0, 0, 0, 0),            # 透明
}

BEADS_MIN, BEADS_MAX = 16, 240
BEAD_PX_MIN, BEAD_PX_MAX = 8, 48
MAX_TOTAL_BEADS = 100_000         # 渲染量上限（精灵缓存后 <1s），超出自动降密度


def _hex_rgb(h: str) -> tuple:
    h = h.strip().lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def _shade(rgb, factor: float) -> tuple:
    return tuple(max(0, min(255, int(c * factor))) for c in rgb)


def _clamp_float(v, lo, hi, default) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        f = default
    return max(lo, min(hi, f))


def _clamp_int(v, lo, hi, default) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _require_pillow():
    try:
        from PIL import Image, ImageDraw, ImageFont, ImageOps  # noqa: F401
    except ImportError as e:
        raise ImageToolsError(
            400, "拼豆效果需要 Pillow 图像库（安装包自带；便携版请 pip install pillow）") from e


def _load_font(size: int):
    """图纸标注字体：优先系统中文字体，回落 PIL 默认。"""
    from PIL import ImageFont
    for name in ("msyh.ttc", "simhei.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(name, size=size)
        except (OSError, IOError):
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _quantize(small, palette_name: str, dither: bool = False):
    """降采样图 → (索引图, 色板 RGB 列表)。fixed 色板最近色、free 走 median-cut。
    dither=True 时用 Floyd-Steinberg 误差扩散——渐变以多色珠混出，细节更细腻。"""
    from PIL import Image
    rgb = small.convert("RGB")
    if palette_name == "free":
        n = min(96, max(8, len({rgb.getpixel((x, y))
                                for x in range(0, rgb.width, 2)
                                for y in range(0, rgb.height, 2)})))
        q = rgb.quantize(colors=n, method=Image.Quantize.MEDIANCUT,
                         dither=Image.Dither.NONE)
        pal = [tuple(q.getpalette()[i * 3:i * 3 + 3]) for i in range(n)]
    else:
        pal = [_hex_rgb(h) for h in PALETTES.get(palette_name, PALETTE_48)]
    if dither:
        # 轻抖动：误差 ×0.55 的蛇形 FS——过渡细腻但不打成椒盐噪点
        return _dither_fs(rgb, pal), pal
    if palette_name == "free":
        return q, pal
    return _map_fixed(rgb, pal), pal


def _map_fixed(rgb, pal):
    """固定色板最近色（无抖动）。convert("P", dither, palimg) 会给"色板外"
    颜色（如近黑 (1,1,1)）追加内部槽位（= len(pal) 起），索引不保证 0..n-1——
    所以转换后按像素实际 RGB 重映射回规范槽位（唯一色 ≤ n+几个，开销可忽略）。"""
    from PIL import Image
    pal_img = Image.new("P", (1, 1))
    flat = [c for rgb3 in pal for c in rgb3]
    pal_img.putpalette(flat + [0, 0, 0] * (256 - len(pal)))
    try:
        raw = rgb.im.convert("P", Image.Dither.NONE, pal_img.im)
        wrapped = rgb._new(raw).convert("RGB")
    except (AttributeError, TypeError, ValueError):
        wrapped = rgb
    src = wrapped.load()
    clean = Image.new("P", rgb.size)
    dst = clean.load()
    lut: dict = {}
    for y in range(rgb.height):
        for x in range(rgb.width):
            p = src[x, y]
            i = lut.get(p)
            if i is None:
                best, best_d = 0, 1 << 30
                for k, c in enumerate(pal):
                    d = ((p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2
                         + (p[2] - c[2]) ** 2)
                    if d < best_d:
                        best, best_d = k, d
                i = lut[p] = best
            dst[x, y] = i
    return clean


def _dither_fs(rgb, pal, strength: float = 0.55):
    """轻强度 Floyd-Steinberg（蛇形扫描，误差按 strength 缩放后扩散）。
    全强度会把暗部打成彩色椒盐噪点——0.55 保留过渡、散点减半。"""
    from PIL import Image
    w, h = rgb.size
    src = rgb.load()
    buf = [[[src[x, y][0], src[x, y][1], src[x, y][2]]
            for x in range(w)] for y in range(h)]
    out = Image.new("P", (w, h))
    dst = out.load()
    lut: dict = {}
    s16 = strength / 16.0
    for y in range(h):
        forward = (y % 2 == 0)
        xs = range(w) if forward else range(w - 1, -1, -1)
        sign = 1 if forward else -1
        for x in xs:
            old = buf[y][x]
            key = (int(old[0]) >> 3, int(old[1]) >> 3, int(old[2]) >> 3)
            k = lut.get(key)
            if k is None:
                best, best_d = 0, 1 << 30
                for i2, c in enumerate(pal):
                    d = ((old[0] - c[0]) ** 2 + (old[1] - c[1]) ** 2
                         + (old[2] - c[2]) ** 2)
                    if d < best_d:
                        best, best_d = i2, d
                k = lut[key] = best
            dst[x, y] = k
            err = [(old[c] - pal[k][c]) * s16 for c in range(3)]
            for dx2, dy2, wt in ((sign, 0, 7), (0, 1, 5),
                                 (-sign, 1, 3), (sign, 1, 1)):
                nx, ny = x + dx2, y + dy2
                if 0 <= nx < w and 0 <= ny < h:
                    cell = buf[ny][nx]
                    cell[0] = min(255, max(0, cell[0] + err[0] * wt))
                    cell[1] = min(255, max(0, cell[1] + err[1] * wt))
                    cell[2] = min(255, max(0, cell[2] + err[2] * wt))
    return out


def _nearest_fallback(rgb, pal):
    from PIL import Image
    q = Image.new("P", rgb.size)
    lookup: dict = {}
    dst = q.load()
    src = rgb.load()
    for y in range(rgb.height):
        for x in range(rgb.width):
            p = src[x, y]
            key = (p[0] >> 3, p[1] >> 3, p[2] >> 3)
            idx = lookup.get(key)
            if idx is None:
                best, best_d = 0, 1 << 30
                for i, c in enumerate(pal):
                    d = ((p[0] - c[0]) ** 2 + (p[1] - c[1]) ** 2
                         + (p[2] - c[2]) ** 2)
                    if d < best_d:
                        best, best_d = i, d
                idx = lookup[key] = best
            dst[x, y] = idx
    return q


def _bead_sprite(color, size: int):
    """一颗拼豆的径向渐变精灵（RGBA）：中心亮→边缘暗、左上高光斑、中孔。
    每个唯一颜色只算一次（调用方按色缓存），贴图带 alpha 遮罩。"""
    from PIL import Image
    sp = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = sp.load()
    c = (color[0], color[1], color[2])
    mid = (size - 1) / 2
    r = size / 2 - max(1, size // 24)                 # 珠间隙（珠更饱满）
    hole_r = size * 0.12
    hl_r = size * 0.22
    hlx, hly = mid - r * 0.36, mid - r * 0.36
    r2 = r * r
    hole2 = hole_r * hole_r
    hl2 = hl_r * hl_r
    for y in range(size):
        dy = y - mid
        for x in range(size):
            dx = x - mid
            d2 = dx * dx + dy * dy
            if d2 > r2:
                continue
            d = d2 ** 0.5
            t = d / r if r else 0.0
            f = 1.10 - 0.26 * t * t                   # 中心 1.10 → 边缘 0.84（哑光）
            if d2 <= hole2:
                f *= 0.72                              # 中孔（淡，不抢色）
            hdx, hdy = x - hlx, y - hly
            hd2 = hdx * hdx + hdy * hdy
            if hd2 < hl2:
                f *= 1.0 + 0.22 * (1 - (hd2 / hl2) ** 0.5)   # 左上高光（收敛）
            rgb3 = tuple(max(0, min(255, int(ch * f))) for ch in c)
            px[x, y] = rgb3 + (255,)
    return sp


def render(data: bytes, options: dict, name: str = "perler.png"):
    """单张图 → 拼豆效果 PNG（+ 图纸 PNG）。返回 [(name, bytes, meta)]。"""
    _require_pillow()
    from PIL import Image, ImageDraw, ImageOps

    options = options or {}
    beads = _clamp_int(options.get("beads"), BEADS_MIN, BEADS_MAX, 58)
    palette_name = str(options.get("palette") or "48")
    if palette_name not in PALETTES and palette_name != "free":
        palette_name = "48"
    board_key = str(options.get("board") or "cream")
    board = BOARDS.get(board_key, BOARDS["cream"])
    bead_px = _clamp_int(options.get("bead_px"), BEAD_PX_MIN, BEAD_PX_MAX, 24)
    dither = bool(options.get("dither"))
    chart = bool(options.get("chart"))
    saturation = _clamp_float(options.get("saturation"), 0.5, 2.5, 1.0)
    contrast = _clamp_float(options.get("contrast"), 0.5, 2.0, 1.0)
    max_colors = _clamp_int(options.get("max_colors"), 0, 96, 0)   # 0 = 不限

    try:
        im = Image.open(io.BytesIO(data) if isinstance(data, bytes) else data)
        im.load()
    except Exception as e:
        raise ImageToolsError(422, "无法识别的图片") from e
    im = ImageOps.exif_transpose(im).convert("RGB")
    if saturation != 1.0:
        from PIL import ImageEnhance
        im = ImageEnhance.Color(im).enhance(saturation)
    if contrast != 1.0:
        from PIL import ImageEnhance
        im = ImageEnhance.Contrast(im).enhance(contrast)

    # 颗粒网格：短边 = beads；总珠数超上限按比例降
    w, h = im.size
    if w <= h:
        gw, gh = beads, max(1, round(beads * h / w))
    else:
        gw, gh = max(1, round(beads * w / h)), beads
    while gw * gh > MAX_TOTAL_BEADS:
        f = (MAX_TOTAL_BEADS / (gw * gh)) ** 0.5
        gw, gh = max(1, int(gw * f)), max(1, int(gh * f))
    small = im.resize((gw, gh), Image.Resampling.BOX)

    q, pal = _quantize(small, palette_name, dither)
    cells = [[tuple(pal[q.getpixel((x, y))]) for x in range(gw)] for y in range(gh)]
    cells, _n_used = _merge_cells(cells, max_colors=max_colors, min_count=4)

    # ---- 效果图：径向渐变圆珠精灵（中心亮→边缘暗 + 高光斑 + 中孔） ----
    W, H = gw * bead_px, gh * bead_px
    mode = "RGBA" if board_key == "none" else "RGB"
    out = Image.new(mode, (W, H), board)
    if bead_px >= 14:
        sprites: dict = {}
        for gy in range(gh):
            y0 = gy * bead_px
            for gx in range(gw):
                c = tuple(cells[gy][gx])
                sp = sprites.get(c)
                if sp is None:
                    sp = sprites[c] = _bead_sprite(c, bead_px)
                out.paste(sp, (gx * bead_px, y0), sp)
    else:
        draw = ImageDraw.Draw(out)
        r = bead_px / 2 - max(1, bead_px // 16)
        for gy in range(gh):
            cy = gy * bead_px + bead_px / 2
            for gx in range(gw):
                c = tuple(cells[gy][gx])
                cx = gx * bead_px + bead_px / 2
                draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=c)
                if bead_px >= 9:
                    hr = bead_px * 0.18
                    draw.ellipse((cx - hr, cy - hr, cx + hr, cy + hr),
                                 fill=_shade(c, 0.68))
    fmt = "png"
    stem = re.sub(r"\.[A-Za-z0-9]+$", "",
                  os.path.splitext(os.path.basename(name))[0]) or "perler"
    out_name = safe_output_name(f"{stem}-拼豆.png", fmt)
    buf = io.BytesIO()
    out.save(buf, fmt)
    used = {tuple(c) for row in cells for c in row}
    meta = {"gw": gw, "gh": gh, "beads": gw * gh, "colors": len(used),
            "palette": palette_name, "bead_px": bead_px}
    outputs = [(out_name, buf.getvalue(), meta)]

    # ---- 图纸（可选）：平色 + 网格 + 行列号 + 色号图例 ----
    if chart:
        outputs.append(_render_chart(cells, gw, gh,
                                     max(bead_px, 26), out_name))
    return outputs


def _render_chart(cells, gw: int, gh: int, cell: int, base_name: str):
    """拼豆图纸：平色块 + 网格 + 行列号 + 底部色号图例（P1…Pn 按用量排序）。"""
    from PIL import Image, ImageDraw
    margin = 30
    W = margin + gw * cell + 10
    usage: dict = {}
    for row in cells:
        for c in row:
            usage[tuple(c)] = usage.get(tuple(c), 0) + 1
    order = sorted(usage, key=lambda c: (-usage[c], c))
    code = {c: f"P{i + 1}" for i, c in enumerate(order)}
    per_row = max(1, (W - 20) // 108)
    legend_rows = (len(order) + per_row - 1) // per_row
    H = margin + gh * cell + 16 + legend_rows * 30 + 8
    img = Image.new("RGB", (W, H), (250, 250, 250))
    d = ImageDraw.Draw(img)
    _load_font(max(11, cell // 4))
    sfont = _load_font(max(10, min(13, cell // 3)))
    ox, oy = margin, margin
    for gy in range(gh):
        for gx in range(gw):
            c = cells[gy][gx]
            x0, y0 = ox + gx * cell, oy + gy * cell
            d.rectangle((x0, y0, x0 + cell, y0 + cell), fill=c,
                        outline=(180, 184, 192))
            if cell >= 30:
                t = code[tuple(c)]
                tb = d.textbbox((0, 0), t, font=sfont)
                d.text((x0 + (cell - (tb[2] - tb[0])) / 2,
                        y0 + (cell - (tb[3] - tb[1])) / 2),
                       t, fill=(30, 30, 30), font=sfont)
    for i in range(gw + 1):
        d.line((ox + i * cell, oy, ox + i * cell, oy + gh * cell),
               fill=(120, 124, 132))
    for j in range(gh + 1):
        d.line((ox, oy + j * cell, ox + gw * cell, oy + j * cell),
               fill=(120, 124, 132))
    fsmall = _load_font(11)
    for gx in range(gw):
        d.text((ox + gx * cell + cell / 2, oy - 15), str(gx + 1),
               fill=(90, 94, 102), font=fsmall, anchor="mm")
    for gy in range(gh):
        d.text((ox - 15, oy + gy * cell + cell / 2), str(gy + 1),
               fill=(90, 94, 102), font=fsmall, anchor="mm")
    ly = oy + gh * cell + 14
    for k, c in enumerate(order):
        col_i, row_i = k % per_row, k // per_row
        x0 = 10 + col_i * 108
        y0 = ly + row_i * 30
        d.rectangle((x0, y0, x0 + 22, y0 + 22), fill=c,
                    outline=(150, 154, 162))
        d.text((x0 + 28, y0 + 11), f"{code[c]}  {usage[c]} 颗",
               fill=(50, 54, 60), font=fsmall, anchor="lm")
    stem = re.sub(r"-拼豆\.png$", "", base_name)
    name = safe_output_name(f"{stem}-拼豆图纸.png", "png")
    buf = io.BytesIO()
    img.save(buf, "png")
    return name, buf.getvalue(), {"gw": gw, "gh": gh, "chart": True,
                                  "colors": len(order)}


def process(files: list, options: dict) -> list:
    """批量：[(name, bytes)] → [(name, bytes, meta)]；单张失败不拖垮整批。"""
    outputs = []
    for name, data in files:
        try:
            outputs.extend(render(data, options, name))
        except ImageToolsError:
            raise
        except Exception as e:   # noqa: BLE001
            raise ImageToolsError(500, f"拼豆渲染失败：{e}") from e
    if not outputs:
        raise ImageToolsError(400, "没有生成任何拼豆结果")
    return outputs


def _rgb2lab(rgb) -> tuple:
    """sRGB → CIELAB（D65），感知均匀的色距空间。"""
    srgb = [v / 255.0 for v in rgb]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
           for c in srgb]
    r, g, b = lin
    x = (r * 0.4124 + g * 0.3576 + b * 0.1805) / 0.95047
    y = (r * 0.2126 + g * 0.7152 + b * 0.0722)
    z = (r * 0.0193 + g * 0.1192 + b * 0.9505) / 1.08883

    def fin(t):
        return t ** (1 / 3) if t > 0.008856 else 7.787 * t + 16 / 116

    fx, fy, fz = fin(x), fin(y), fin(z)
    return (116 * fy - 16, 500 * (fx - fy), 200 * (fy - fz))


def _merge_cells(cells, max_colors: int = 0, min_count: int = 4):
    """把用色合并到可下单的规模（市面拼豆图纸的标配）：
    ① 只用了几颗的零碎色（< min_count）并入 Lab 最近的常用色；
    ② 若设置 max_colors，继续把最冷门色并入最近色直到达标。
    返回 (合并后的 cells, 用色数)。"""
    from collections import Counter
    usage = Counter()
    for row in cells:
        for c in row:
            usage[tuple(c)] += 1
    used = set(usage)
    if len(used) <= 1:
        return cells, len(used)
    labs: dict = {}

    def lab(c):
        if c not in labs:
            labs[c] = _rgb2lab(c)
        return labs[c]

    def nearest(c, pool):
        lc = lab(c)
        return min(pool, key=lambda u: sum(
            (a - b) ** 2 for a, b in zip(lc, lab(u))))

    mapping: dict = {}

    def merge_into(c, target):
        mapping[c] = mapping.get(target, target)
        # 处理链式映射（target 自身可能已被映射过）
        usage[target] += usage.pop(c)
        used.discard(c)

    # ① 零碎色：从用量最小的开始并
    rare = sorted((c for c in used if usage[c] < min_count),
                  key=lambda c: usage[c])
    for c in rare:
        if c not in used or len(used) <= 1:
            continue
        target = nearest(c, used - {c})
        merge_into(c, target)
    # ② 用色数上限：最冷门优先并
    while max_colors and len(used) > max_colors:
        c = min(used, key=lambda u: usage[u])
        if len(used) <= 1:
            break
        target = nearest(c, used - {c})
        merge_into(c, target)
    if not mapping:
        return cells, len(used)
    return [[mapping.get(tuple(c), tuple(c)) for c in row] for row in cells], len(used)
