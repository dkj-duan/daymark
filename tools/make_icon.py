#!/usr/bin/env python3
"""生成应用图标 assets/vigil.ico。

视觉与 vigil/desktop.py:tray_icon_image() 保持一致：
日迹 Daymark —— 品牌渐变磁贴 + 白色「每日轨迹」（路径与三个日点）。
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

    # 圆角磁贴
    m = int(SIZE * 0.04)
    r = int((SIZE - 2 * m) * 0.21)
    for y in range(m, SIZE - m):
        t = (y - m) / (SIZE - 2 * m - 1)
        color = tuple(int(a + (b - a) * t) for a, b in zip(TOP, BOTTOM)) + (255,)
        dr.line([(m, y), (SIZE - m, y)], fill=color)

    # 日迹轨迹：路径 + 三个日签点
    trail = [(10, 46), (22, 38), (34, 42), (46, 22), (56, 16)]
    pts = [(int(x * SS), int(y * SS)) for x, y in trail]
    width = max(2, int(3 * SS))
    dr.line(pts, fill=(255, 255, 255, 230), width=width, joint="curve")
    for cx, cy, rad in ((10, 46, 4), (34, 42, 4.5), (56, 16, 5)):
        pr = rad * SS
        px, py = int(cx * SS), int(cy * SS)
        dr.ellipse([px - pr, py - pr, px + pr, py + pr], fill=(255, 255, 255, 255))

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
    print(f"已生成：{out}")


if __name__ == "__main__":
    main()
