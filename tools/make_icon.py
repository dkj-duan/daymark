#!/usr/bin/env python3
"""生成日迹 Daymark 应用图标与 favicon（几何品牌标，无 AI 依赖）。

视觉语言：
  圆角磁贴 + 天蓝→靛紫对角渐变；
  白色单线「每日轨迹」自左下升向右上；
  三枚日签点（过去实心 / 过程环 / 今日高亮），呼应「留下每天的轨迹」。

产出：
  assets/daymark-icon.png   1024 主图
  assets/vigil.ico          Windows / 打包
  vigil/static/daymark-icon.png
  vigil/static/favicon.png  (64)
  vigil/static/favicon.svg
  frontend/public/daymark-icon.png
  frontend/public/favicon.png
  frontend/public/favicon.svg

用法：
    "$MIMO_PYTHON" tools/make_icon.py
"""
from __future__ import annotations

import math
import os

from PIL import Image, ImageDraw, ImageFilter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIZE = 1024
SS = SIZE / 64.0  # 设计稿 64 网格

# 品牌渐变：天蓝 → 靛紫（与前端 --primary / --purple 同族）
TOP = (0x00, 0xA6, 0xF0)      # sky
BOTTOM = (0x5B, 0x5B, 0xEA)   # indigo-violet
# 今日日签
ACCENT = (0x7D, 0xF9, 0xC4)   # mint
ACCENT_DEEP = (0x2D, 0xD4, 0xA7)


def _lerp(a, b, t: float):
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))


def _bezier(p0, p1, p2, p3, n=48):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        x = u**3 * p0[0] + 3 * u**2 * t * p1[0] + 3 * u * t**2 * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u**2 * t * p1[1] + 3 * u * t**2 * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def draw_master() -> Image.Image:
    """1024 超采样主图。设计坐标系 64×64。"""
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))

    # ---- 磁贴渐变 ----
    tile = Image.new("RGBA", (SIZE, SIZE), (*BOTTOM, 255))
    td = ImageDraw.Draw(tile)
    for y in range(SIZE):
        t = y / (SIZE - 1)
        # 对角：稍微偏向左上→右下
        td.line([(0, y), (SIZE, y)], fill=_lerp(TOP, BOTTOM, t) + (255,))
    # 对角再叠一层靛，强化立体
    diag = Image.new("L", (SIZE, SIZE), 0)
    dd = ImageDraw.Draw(diag)
    for i in range(SIZE):
        a = int(40 * (i / SIZE))
        dd.line([(i, 0), (i, SIZE)], fill=a)
    indigo = Image.new("RGBA", (SIZE, SIZE), (0x4C, 0x3B, 0xD4, 255))
    indigo.putalpha(diag.filter(ImageFilter.GaussianBlur(2)))
    tile = Image.alpha_composite(tile, indigo)

    # 左上高光
    glow = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(glow).ellipse(
        [-SIZE * 0.2, -SIZE * 0.25, SIZE * 0.7, SIZE * 0.55], fill=64
    )
    glow = glow.filter(ImageFilter.GaussianBlur(radius=SIZE * 0.07))
    white = Image.new("RGBA", (SIZE, SIZE), (255, 255, 255, 255))
    white.putalpha(glow)
    tile = Image.alpha_composite(tile, white)

    m = int(SIZE * 0.045)
    r = int((SIZE - 2 * m) * 0.22)
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [m, m, SIZE - m, SIZE - m], radius=r, fill=255
    )
    tile.putalpha(mask)
    img = Image.alpha_composite(img, tile)

    # ---- 每日轨迹：三次贝塞尔 + 三枚日签 ----
    # 设计点（64 空间）：自左下升向右上
    P0 = (11.5, 47.5)
    P1 = (22, 46)
    P2 = (30, 40)
    P3 = (36, 30)          # 中段
    P4 = (44, 22)
    P5 = (52.5, 15.5)      # 今日
    path = _bezier(P0, P1, P2, P3, 28) + _bezier(P3, P4, (48, 18), P5, 28)[1:]

    trail = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    tr = ImageDraw.Draw(trail)
    pts = [(x * SS, y * SS) for x, y in path]
    width = int(2.6 * SS)
    tr.line(pts, fill=(255, 255, 255, 235), width=width, joint="curve")
    # 圆帽
    for x, y in (pts[0], pts[-1]):
        rr = width / 2
        tr.ellipse([x - rr, y - rr, x + rr, y + rr], fill=(255, 255, 255, 235))
    img = Image.alpha_composite(img, trail)

    def dot(cx, cy, rad, fill, ring=None, ring_w=0):
        px, py = cx * SS, cy * SS
        pr = rad * SS
        d = ImageDraw.Draw(img)
        if ring and ring_w:
            rw = ring_w * SS
            d.ellipse(
                [px - pr - rw, py - pr - rw, px + pr + rw, py + pr + rw],
                fill=ring,
            )
        d.ellipse([px - pr, py - pr, px + pr, py + pr], fill=fill)

    # 过去：实心白
    dot(11.5, 47.5, 3.4, (255, 255, 255, 245))
    # 过程：白环
    # 先画稍大的白底再挖出内圈色？磁贴上直接画白环：外白内透明不可行，
    # 改用「实心白 + 内圆渐变色近似」——用更小的半透明深色叠出环感
    dot(36, 30, 3.8, (255, 255, 255, 250))
    # 内点用磁贴附近色压暗成环
    inner = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    idr = ImageDraw.Draw(inner)
    ipx, ipy, ipr = 36 * SS, 30 * SS, 1.7 * SS
    idr.ellipse([ipx - ipr, ipy - ipr, ipx + ipr, ipy + ipr], fill=(*_lerp(TOP, BOTTOM, 0.45), 255))
    img = Image.alpha_composite(img, inner)

    # 今日：薄荷高亮 + 白晕
    halo = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    hd = ImageDraw.Draw(halo)
    hx, hy, hr = 52.5 * SS, 15.5 * SS, 6.2 * SS
    hd.ellipse([hx - hr, hy - hr, hx + hr, hy + hr], fill=(255, 255, 255, 55))
    halo = halo.filter(ImageFilter.GaussianBlur(radius=SS * 1.2))
    img = Image.alpha_composite(img, halo)

    # 白晕环
    ring = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    rd = ImageDraw.Draw(ring)
    rr = 5.0 * SS
    rd.ellipse([hx - rr, hy - rr, hx + rr, hy + rr], fill=(255, 255, 255, 255))
    img = Image.alpha_composite(img, ring)

    # 实心今日点
    today = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    tdr = ImageDraw.Draw(today)
    tr_ = 3.5 * SS
    tdr.ellipse([hx - tr_, hy - tr_, hx + tr_, hy + tr_], fill=(*ACCENT, 255))
    # 顶部微高光
    hl = 1.2 * SS
    tdr.ellipse(
        [hx - hl, hy - tr_ * 0.55 - hl * 0.2, hx + hl, hy - tr_ * 0.2 + hl * 0.3],
        fill=(255, 255, 255, 90),
    )
    img = Image.alpha_composite(img, today)

    return img


def _svg_body(size: int = 512) -> str:
    """品牌 SVG（favicon / 源文件）。viewBox 64。"""
    # 与位图同构的简化轨迹（手调三次贝塞尔，保证清晰）
    d = "M11.5 47.5 C 22 46, 30 40, 36 30 S 48 18, 52.5 15.5"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" width="{size}" height="{size}" role="img" aria-label="日迹 Daymark">
  <defs>
    <linearGradient id="tile" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#00A6F0"/>
      <stop offset="55%" stop-color="#3B7BF5"/>
      <stop offset="100%" stop-color="#5B5BEA"/>
    </linearGradient>
    <linearGradient id="sheen" x1="0" y1="0" x2="0.3" y2="1">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity=".28"/>
      <stop offset="55%" stop-color="#FFFFFF" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <rect x="3" y="3" width="58" height="58" rx="13.5" fill="url(#tile)"/>
  <rect x="3" y="3" width="58" height="58" rx="13.5" fill="url(#sheen)"/>
  <path d="{d}" fill="none" stroke="#FFFFFF" stroke-opacity=".92" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="11.5" cy="47.5" r="3.4" fill="#FFFFFF" fill-opacity=".96"/>
  <circle cx="36" cy="30" r="3.8" fill="#FFFFFF" fill-opacity=".98"/>
  <circle cx="36" cy="30" r="1.7" fill="#2E5FD9"/>
  <circle cx="52.5" cy="15.5" r="5" fill="#FFFFFF"/>
  <circle cx="52.5" cy="15.5" r="3.5" fill="#7DF9C4"/>
</svg>
'''


def _png_to_ico(master: Image.Image, ico_path: str) -> None:
    sizes = [256, 64, 48, 32, 24, 16]
    rendered = [master.resize((s, s), Image.LANCZOS) for s in sizes]
    os.makedirs(os.path.dirname(ico_path), exist_ok=True)
    rendered[0].save(
        ico_path,
        format="ICO",
        append_images=rendered[1:],
        sizes=[(s, s) for s in sizes],
    )


def _save(path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)


def main() -> None:
    master = draw_master()

    paths = {
        "master": os.path.join(ROOT, "assets", "daymark-icon.png"),
        "ico": os.path.join(ROOT, "assets", "vigil.ico"),
        "static_icon": os.path.join(ROOT, "vigil", "static", "daymark-icon.png"),
        "public_icon": os.path.join(ROOT, "frontend", "public", "daymark-icon.png"),
        "static_fav": os.path.join(ROOT, "vigil", "static", "favicon.png"),
        "public_fav": os.path.join(ROOT, "frontend", "public", "favicon.png"),
        "static_svg": os.path.join(ROOT, "vigil", "static", "favicon.svg"),
        "public_svg": os.path.join(ROOT, "frontend", "public", "favicon.svg"),
    }

    for k in ("master", "static_icon", "public_icon"):
        _save(paths[k])
        master.save(paths[k], "PNG")
        print("png:", paths[k])

    _png_to_ico(master, paths["ico"])
    print("ico:", paths["ico"])

    fav = master.resize((64, 64), Image.LANCZOS)
    for k in ("static_fav", "public_fav"):
        _save(paths[k])
        fav.save(paths[k], "PNG")
        print("favicon png:", paths[k])

    svg = _svg_body(64)
    for k in ("static_svg", "public_svg"):
        _save(paths[k])
        with open(paths[k], "w", encoding="utf-8") as f:
            f.write(svg)
        print("favicon svg:", paths[k])

    # 同时落一份 SVG 主源，便于设计迭代
    brand_svg = os.path.join(ROOT, "assets", "daymark-icon.svg")
    with open(brand_svg, "w", encoding="utf-8") as f:
        f.write(_svg_body(512))
    print("svg source:", brand_svg)


if __name__ == "__main__":
    main()
