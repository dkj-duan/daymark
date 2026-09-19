#!/usr/bin/env python3
"""生成应用图标 assets/vigil.ico。

视觉与 vigil/desktop.py:tray_icon_image() 保持一致：
品牌渐变（#0ea5e9 -> #6366f1）+ 白色心电波纹。
先以 4 倍超采样绘制，再缩到各尺寸，保证 16px 下清晰。

用法：
    python tools/make_icon.py
"""
import os

from PIL import Image, ImageDraw

SIZE = 1024          # 主画布（超采样）
SS = SIZE / 64.0     # 与 64px 托盘画法的比例系数

# 品牌色（与 tray_icon_image / 前端一致）
TOP = (0x0E, 0xA5, 0xE9)    # sky-500
BOTTOM = (0x63, 0x66, 0xF1) # indigo-500


def draw_master() -> Image.Image:
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)

    # 圆角磁贴：留 4% 边距，圆角约 21%（与托盘一致），在任意背景上都能看出圆角
    m = int(SIZE * 0.04)
    r = int((SIZE - 2 * m) * 0.21)
    for y in range(m, SIZE - m):
        t = (y - m) / (SIZE - 2 * m - 1)
        color = tuple(int(a + (b - a) * t) for a, b in zip(TOP, BOTTOM)) + (255,)
        dr.line([(m, y), (SIZE - m, y)], fill=color)

    # 心电波纹：点位与托盘画法同比例，端点补圆头
    pts = [(int(x * SS), int(y * SS)) for x, y in
           [(2, 36), (16, 36), (22, 16), (32, 50), (40, 28), (46, 36), (62, 36)]]
    width = max(2, int(5 * SS))
    dr.line(pts, fill=(255, 255, 255, 255), width=width, joint="curve")
    rad = width / 2
    for px, py in (pts[0], pts[-1]):
        dr.ellipse([px - rad, py - rad, px + rad, py + rad], fill=(255, 255, 255, 255))

    # 圆角蒙版最后统一裁剪：渐变和波纹都不得越出磁贴
    mask = Image.new("L", (SIZE, SIZE), 0)
    ImageDraw.Draw(mask).rounded_rectangle([m, m, SIZE - m, SIZE - m], radius=r, fill=255)
    img.putalpha(mask)
    return img


def main():
    out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "assets", "vigil.ico")
    os.makedirs(os.path.dirname(out), exist_ok=True)

    master = draw_master()
    sizes = [256, 64, 48, 32, 24, 16]
    rendered = [master.resize((s, s), Image.LANCZOS) for s in sizes]
    rendered[0].save(out, format="ICO",
                     append_images=rendered[1:], sizes=[(s, s) for s in sizes])
    print("已生成:", out)


if __name__ == "__main__":
    main()
