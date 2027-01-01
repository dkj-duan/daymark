"""像素图：照片 → 复古像素画（方块栅格 + 可选限色/误差扩散/网格线）。

纯 Pillow。与拼豆同族但渲染不同：像素图是**实心方块 + NEAREST 硬边放大**，
无珠间隙、无高光——经典 8-bit 像素风。流程：
  1. EXIF 转正 → 饱和度预增强 → 按短边块数 BOX 降采样（一格 = 一块像素）
  2. 可选限色（median-cut 8/16/32/64 色）+ 可选 Floyd-Steinberg 误差扩散
  3. NEAREST 整数倍放大（保持硬边）→ 可选网格线叠加
"""
from __future__ import annotations

import io
import os
import re

from .image_tools import ImageToolsError, safe_output_name

BLOCKS_MIN, BLOCKS_MAX = 24, 512
CELL_MIN, CELL_MAX = 2, 32
COLOR_CHOICES = (8, 16, 32, 64)
MAX_TOTAL_BLOCKS = 200_000


def _clamp_int(v, lo, hi, default) -> int:
    try:
        n = int(v)
    except (TypeError, ValueError):
        n = default
    return max(lo, min(hi, n))


def _clamp_float(v, lo, hi, default) -> float:
    try:
        f = float(v)
    except (TypeError, ValueError):
        f = default
    return max(lo, min(hi, f))


def _auto_levels(im, clip: float = 0.005):
    """自动色阶：按亮度直方图两端各裁 clip 比例后线性拉伸到全幅。
    暗/灰照片不过这一步，限色会直接塌成几个大色块。"""
    gray = im.convert("L")
    hist = gray.histogram()
    total = sum(hist)
    lo_acc = hi_acc = 0
    lo = 0
    hi = 255
    for v in range(256):
        lo_acc += hist[v]
        if lo_acc > total * clip:
            lo = v
            break
    for v in range(255, -1, -1):
        hi_acc += hist[v]
        if hi_acc > total * clip:
            hi = v
            break
    if hi - lo < 8 or hi >= 255:
        return im
    table = [max(0, min(255, int((v - lo) * 255 / (hi - lo)))) for v in range(256)]
    return im.point(table * 3)


def render(data: bytes, options: dict, name: str = "pixel.png"):
    """单张图 → 像素图 PNG。返回 [(name, bytes, meta)]。"""
    try:
        from PIL import Image, ImageDraw, ImageEnhance, ImageOps
    except ImportError as e:
        raise ImageToolsError(
            400, "像素图需要 Pillow 图像库（安装包自带；便携版请 pip install pillow）") from e

    options = options or {}
    blocks = _clamp_int(options.get("blocks"), BLOCKS_MIN, BLOCKS_MAX, 128)
    colors_opt = str(options.get("colors") or "free")
    n_colors = _clamp_int(colors_opt, 2, 64, 0)   # 'free' → 0 = 不限色
    dither = bool(options.get("dither")) and n_colors > 0   # 不限色时抖动无意义
    grid = bool(options.get("grid"))
    cell = _clamp_int(options.get("cell"), CELL_MIN, CELL_MAX, 8)
    saturation = _clamp_float(options.get("saturation"), 0.5, 2.5, 1.1)
    auto_levels = options.get("auto_levels")
    auto_levels = True if auto_levels is None else bool(auto_levels)
    kmeans = 8 if n_colors > 0 else 0

    try:
        im = Image.open(io.BytesIO(data) if isinstance(data, bytes) else data)
        im.load()
    except Exception as e:
        raise ImageToolsError(422, "无法识别的图片") from e
    im = ImageOps.exif_transpose(im).convert("RGB")
    if auto_levels:
        im = _auto_levels(im)
    if saturation != 1.0:
        im = ImageEnhance.Color(im).enhance(saturation)

    # 块网格：短边 = blocks；总块数超上限按比例降
    w, h = im.size
    if w <= h:
        bw, bh = blocks, max(1, round(blocks * h / w))
    else:
        bw, bh = max(1, round(blocks * w / h)), blocks
    while bw * bh > MAX_TOTAL_BLOCKS:
        f = (MAX_TOTAL_BLOCKS / (bw * bh)) ** 0.5
        bw, bh = max(1, int(bw * f)), max(1, int(bh * f))
    small = im.resize((bw, bh), Image.Resampling.BOX)

    if n_colors > 0:
        small = small.quantize(
            colors=n_colors,
            method=Image.Quantize.MEDIANCUT,
            kmeans=kmeans,
            dither=Image.Dither.FLOYDSTEINBERG if dither else Image.Dither.NONE,
        ).convert("RGB")

    # NEAREST 整数倍放大：保持硬边像素
    out = small.resize((bw * cell, bh * cell), Image.Resampling.NEAREST)

    if grid:
        overlay = Image.new("RGBA", out.size, (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)
        for i in range(1, bw):
            d.line(((i * cell, 0), (i * cell, out.height)), fill=(0, 0, 0, 60))
        for j in range(1, bh):
            d.line(((0, j * cell), (out.width, j * cell)), fill=(0, 0, 0, 60))
        out = Image.alpha_composite(out.convert("RGBA"), overlay).convert("RGB")

    stem = re.sub(r"\.[A-Za-z0-9]+$", "",
                  os.path.splitext(os.path.basename(name))[0]) or "pixel"
    out_name = safe_output_name(f"{stem}-像素图.png", "png")
    buf = io.BytesIO()
    out.save(buf, "png")
    meta = {"bw": bw, "bh": bh, "blocks": bw * bh, "cell": cell,
            "colors": n_colors if n_colors > 0 else 0}
    return [(out_name, buf.getvalue(), meta)]


def process(files: list, options: dict) -> list:
    """批量：[(name, bytes)] → [(name, bytes, meta)]。"""
    outputs = []
    for name, data in files:
        try:
            outputs.extend(render(data, options, name))
        except ImageToolsError:
            raise
        except Exception as e:   # noqa: BLE001
            raise ImageToolsError(500, f"像素图生成失败：{e}") from e
    if not outputs:
        raise ImageToolsError(400, "没有生成任何像素图结果")
    return outputs
