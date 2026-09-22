#!/usr/bin/env python3
"""把 AI 日迹图标处理成四角一致的干净应用图标，并铺到全部图标位。

步骤：
  1. 在原图上硬清右下平台水印（暗胶囊 + 白字），用对角渐变重建；
  2. 内容外接盒取正方形，四边等距居中（4 个方位留白一致）；
  3. 四角同一圆角半径遮罩（角上 RGBA 全 0）；
  4. 导出 png / ico / favicon，并输出四角对照图。

源图：assets/daymark-icon-ai.png
用法：  "$MIMO_PYTHON" tools/apply_daymark_icon.py
"""
from __future__ import annotations

import os

from PIL import Image, ImageDraw, ImageEnhance

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "assets", "daymark-icon-ai.png")

EDGE_INSET_RATIO = 0.05
CORNER_RADIUS_RATIO = 0.2237

# 原图（1024）上水印大致范围：右下暗胶囊 + 字样
WATERMARK_BOX = (740, 900, 1024, 1024)


def _is_canvas(px: tuple[int, int, int, int]) -> bool:
    r, g, b, a = px
    return a < 16 or (r >= 248 and g >= 248 and b >= 248)


def content_bbox(im: Image.Image) -> tuple[int, int, int, int]:
    W, H = im.size
    px = im.load()
    xs, ys = [], []
    step = 4
    for y in range(0, H, step):
        for x in range(0, W, step):
            if not _is_canvas(px[x, y]):
                xs.append(x)
                ys.append(y)
    if not xs:
        return (0, 0, W, H)
    return (min(xs), min(ys), max(xs) + step, max(ys) + step)


def kill_watermark_raw(im: Image.Image) -> Image.Image:
    """在原图坐标系清掉右下水印。先写满重建，只在左/上内缘羽化。"""
    W, H = im.size
    x0, y0, x1, y1 = WATERMARK_BOX
    x0 = max(0, min(x0, W - 8))
    y0 = max(0, min(y0, H - 8))
    x1, y1 = W, H

    # 用重建区以外的背景渐变采样两端色
    samples = []
    for y in range(0, H, 5):
        for x in range(0, W, 5):
            if x0 <= x < x1 and y0 <= y < y1:
                continue
            r, g, b, a = im.getpixel((x, y))
            if a < 200 or (r > 245 and g > 245 and b > 245):
                continue
            # 跳过象牙卡 / 白轨迹 / 薄荷珠 / 浅蓝珠
            if r > 200 and g > 185 and b > 155:
                continue
            if g >= r and g > 180:
                continue
            if r > 220 and g > 220 and b > 215:
                continue
            t = (x / max(1, W - 1) + y / max(1, H - 1)) * 0.5
            samples.append((t, (r, g, b)))
    if len(samples) < 30:
        c0, c1 = (0x1A, 0x8F, 0xD8), (0x5B, 0x5B, 0xEA)
    else:
        samples.sort(key=lambda s: s[0])
        n = max(1, len(samples) // 12)
        c0 = tuple(sum(s[1][i] for s in samples[:n]) // n for i in range(3))
        c1 = tuple(sum(s[1][i] for s in samples[-n:]) // n for i in range(3))

    px = im.load()
    for y in range(y0, y1):
        for x in range(x0, x1):
            t = (x / (W - 1) + y / (H - 1)) * 0.5
            col = tuple(int(c0[i] + (c1[i] - c0[i]) * t) for i in range(3))
            dist_in = min(x - x0, y - y0)
            if dist_in < 18:
                mix = dist_in / 18.0
                r, g, b, a = px[x, y]
                # 原像素像水印（暗胶囊/白字）则少保留
                lum = (r + g + b) / 3
                if lum < 90 or lum > 235:
                    mix *= 0.1
                px[x, y] = (
                    int(r * (1 - mix) + col[0] * mix),
                    int(g * (1 - mix) + col[1] * mix),
                    int(b * (1 - mix) + col[2] * mix),
                    255,
                )
            else:
                px[x, y] = (col[0], col[1], col[2], 255)
    return im


def center_square(im: Image.Image) -> Image.Image:
    W, H = im.size
    x0, y0, x1, y1 = content_bbox(im)
    pad = int(max(W, H) * 0.015)
    x0 = max(0, x0 - pad)
    y0 = max(0, y0 - pad)
    x1 = min(W, x1 + pad)
    y1 = min(H, y1 + pad)
    side = max(x1 - x0, y1 - y0)
    # 不超过原图
    side = min(side, W, H)
    cx = (x0 + x1) / 2
    cy = (y0 + y1) / 2
    left = int(round(cx - side / 2))
    top = int(round(cy - side / 2))
    left = max(0, min(left, W - side))
    top = max(0, min(top, H - side))
    return im.crop((left, top, left + side, top + side))


def apply_uniform_corners(im: Image.Image) -> Image.Image:
    W, H = im.size
    inset = int(min(W, H) * EDGE_INSET_RATIO)
    radius = int((min(W, H) - 2 * inset) * CORNER_RADIUS_RATIO)
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [inset, inset, W - inset, H - inset], radius=radius, fill=255
    )
    r, g, b, _ = im.split()
    out = Image.merge("RGBA", (r, g, b, mask))
    px = out.load()
    mpx = mask.load()
    for y in range(H):
        for x in range(W):
            if mpx[x, y] == 0:
                px[x, y] = (0, 0, 0, 0)
    return out


def to_ico(master: Image.Image, ico_path: str) -> None:
    sizes = [256, 128, 64, 48, 32, 24, 16]
    rendered = []
    for s in sizes:
        r = master.resize((s, s), Image.LANCZOS)
        if s <= 32:
            r = ImageEnhance.Contrast(r).enhance(1.08)
            r = ImageEnhance.Sharpness(r).enhance(1.25)
        rendered.append(r)
    os.makedirs(os.path.dirname(ico_path), exist_ok=True)
    rendered[0].save(
        ico_path, format="ICO", append_images=rendered[1:], sizes=[(s, s) for s in sizes]
    )


def favicon_svg() -> str:
    return '''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" role="img" aria-label="日迹 Daymark">
  <defs>
    <linearGradient id="t" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#00A6F0"/>
      <stop offset="55%" stop-color="#3B7BF5"/>
      <stop offset="100%" stop-color="#5B5BEA"/>
    </linearGradient>
  </defs>
  <rect width="64" height="64" rx="14" fill="url(#t)"/>
  <rect x="16" y="18" width="28" height="30" rx="5" fill="#F5EFE0" transform="rotate(-6 30 33)"/>
  <rect x="20" y="16" width="28" height="30" rx="5" fill="#FFF8EA" transform="rotate(4 34 31)"/>
  <path d="M14 46 C28 44 34 36 40 28 S50 18 54 16" fill="none" stroke="#E8FFF6" stroke-width="3" stroke-linecap="round"/>
  <circle cx="14" cy="46" r="3" fill="#8ec8f0"/>
  <circle cx="40" cy="28" r="3.5" fill="#7eb6ef"/>
  <circle cx="54" cy="16" r="5" fill="#7DF9C4"/>
</svg>
'''


def save_png(im: Image.Image, path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    im.save(path, "PNG")
    print("png:", path)


def corner_montage(master: Image.Image) -> None:
    """调试用四角对照：仅当 DAYMARK_DEBUG=1 时写出。"""
    if os.environ.get("DAYMARK_DEBUG") != "1":
        return
    W = master.size[0]
    tile = 180
    gap = 20
    out = Image.new("RGB", (tile * 2 + gap * 3, tile * 2 + gap * 3), (28, 28, 34))
    coords = [(0, 0), (W - tile, 0), (0, W - tile), (W - tile, W - tile)]
    for i, (x, y) in enumerate(coords):
        c = master.crop((x, y, x + tile, y + tile)).convert("RGBA")
        bg = Image.new("RGBA", c.size, (28, 28, 34, 255))
        bg = Image.alpha_composite(bg, c).convert("RGB")
        ox = gap + (i % 2) * (tile + gap)
        oy = gap + (i // 2) * (tile + gap)
        out.paste(bg, (ox, oy))
    p = os.path.join(ROOT, "tools", "_corners-check.png")
    out.save(p, "PNG")
    print("四角对照:", p)


def verify_no_wm(im: Image.Image) -> bool:
    """右下区不应再出现暗胶囊或近白字块。"""
    W, H = im.size
    dark = white = 0
    for y in range(int(H * 0.88), H, 3):
        for x in range(int(W * 0.75), W, 3):
            r, g, b, a = im.getpixel((x, y))
            if a < 20:
                continue
            lum = (r + g + b) / 3
            if lum < 85:
                dark += 1
            if lum > 245:
                white += 1
    ok = dark < 8 and white < 8
    print(f"水印残留检查: dark={dark} white={white} → {'通过' if ok else '仍需清理'}")
    return ok


def main() -> None:
    if not os.path.isfile(SRC):
        raise SystemExit(f"源图不存在：{SRC}")

    im = Image.open(SRC).convert("RGBA")
    im = kill_watermark_raw(im)   # 先在原图坐标清
    im = center_square(im)        # 再四边等距居中
    master = apply_uniform_corners(im)
    verify_no_wm(master)

    save_png(master, os.path.join(ROOT, "assets", "daymark-icon.png"))
    ico = os.path.join(ROOT, "assets", "vigil.ico")
    to_ico(master, ico)
    print("ico :", ico)

    for p in (
        os.path.join(ROOT, "vigil", "static", "daymark-icon.png"),
        os.path.join(ROOT, "frontend", "public", "daymark-icon.png"),
    ):
        save_png(master, p)

    fav = master.resize((64, 64), Image.LANCZOS)
    fav = ImageEnhance.Sharpness(fav).enhance(1.2)
    for p in (
        os.path.join(ROOT, "vigil", "static", "favicon.png"),
        os.path.join(ROOT, "frontend", "public", "favicon.png"),
    ):
        save_png(fav, p)

    svg = favicon_svg()
    for p in (
        os.path.join(ROOT, "vigil", "static", "favicon.svg"),
        os.path.join(ROOT, "frontend", "public", "favicon.svg"),
        os.path.join(ROOT, "assets", "daymark-icon.svg"),
    ):
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(svg)
        print("svg:", p)

    corner_montage(master)
    if os.environ.get("DAYMARK_DEBUG") == "1":
        bg = Image.new("RGBA", master.size, (255, 255, 255, 255))
        Image.alpha_composite(bg, master).convert("RGB").save(
            os.path.join(ROOT, "tools", "_icon-clean.png"), "PNG"
        )
        print("预览: tools/_icon-clean.png")
    print("完成：四角一致，全部图标位已替换。")


if __name__ == "__main__":
    main()
