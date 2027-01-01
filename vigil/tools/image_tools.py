"""批量图片处理管线：缩放 / 转格式 / 压缩 / 去 EXIF / 水印 / 裁剪旋转等（可选 Pillow）。"""
from __future__ import annotations

import base64
import io
import math
from pathlib import Path
import logging
import os
import re
import zipfile
from datetime import date

from .video_tools import unique_output_path

# 单张失败降级进 failed 时留痕（静默吞错的失败迟早变成玄学 bug）
log = logging.getLogger("vigil.images")

MAX_FILES = 50
# 图片大小不设限：本机自用，文件多大给多大；
# 真正的物理上限在 HTTP 层（app.py 请求体上限）与内存
OUTPUT_FORMATS = ("keep", "png", "jpeg", "webp")
FLIPS = ("horizontal", "vertical", "both")
MERGE_TOOLS = ("merge_image", "merge_pdf", "merge_gif")
POSITIONS = (
    "top-left", "top-center", "top-right",
    "middle-left", "center", "middle-right",
    "bottom-left", "bottom-center", "bottom-right",
)
_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyh.ttf",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\arialbd.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/PingFang.ttc",
)


class ImageToolsError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def require_pillow():
    try:
        from PIL import Image  # noqa: F401
    except ImportError as e:
        raise ImageToolsError(503, "需要安装 Pillow 才能使用图片处理") from e


def decode_base64_image(raw: str) -> bytes:
    s = (raw or "").strip()
    if not s:
        raise ImageToolsError(400, "图片数据为空")
    if "," in s and s.lower().startswith("data:"):
        s = s.split(",", 1)[1]
    s = "".join(s.split())
    try:
        data = base64.b64decode(s, validate=False)
    except Exception as e:
        raise ImageToolsError(400, "图片数据不是合法的 Base64") from e
    if len(data) < 8:
        raise ImageToolsError(400, "图片数据无效")
    return data


def safe_output_name(name: str, out_format: str) -> str:
    base = os.path.basename(str(name or "").replace("\\", "/").split("/")[-1])
    base = re.sub(r"[^\w.\-一-鿿]+", "_", base).strip("._") or "image"
    stem, ext = os.path.splitext(base)
    if not stem:
        stem = "image"
    ext_map = {"keep": ext or ".png", "png": ".png", "jpeg": ".jpg", "webp": ".webp"}
    want = ext_map.get(out_format, ".png")
    if out_format == "keep" and not ext:
        want = ".png"
    return f"{stem}{want}"


def _load_font(size: int):
    from PIL import ImageFont
    for path in _FONT_CANDIDATES:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                log.debug("图片字体 %s 加载失败，尝试下一种", os.path.basename(path), exc_info=True)
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _wm_place(wm: dict, canvas_w: int, canvas_h: int, box_w: int, box_h: int, default_pos: str = "bottom-right"):
    """优先使用显式 x,y 像素坐标（拖拽定位）；否则回落 position 预设。"""
    if wm.get("x") is not None and wm.get("y") is not None:
        try:
            x = int(wm.get("x"))
            y = int(wm.get("y"))
        except (TypeError, ValueError):
            return _position_xy(str(wm.get("position") or default_pos),
                                canvas_w, canvas_h, box_w, box_h)
        x = max(0, min(x, max(0, canvas_w - box_w)))
        y = max(0, min(y, max(0, canvas_h - box_h)))
        return x, y
    return _position_xy(str(wm.get("position") or default_pos),
                        canvas_w, canvas_h, box_w, box_h)


def _position_xy(pos: str, canvas_w: int, canvas_h: int, box_w: int, box_h: int, margin: int = 8):
    pos = pos if pos in POSITIONS else "bottom-right"
    if pos == "center":
        x = (canvas_w - box_w) // 2
        y = (canvas_h - box_h) // 2
    else:
        if pos.endswith("-left"):
            x = margin
        elif pos.endswith("-right"):
            x = canvas_w - box_w - margin
        else:
            x = (canvas_w - box_w) // 2
        if pos.startswith("top"):
            y = margin
        elif pos.startswith("bottom"):
            y = canvas_h - box_h - margin
        else:
            y = (canvas_h - box_h) // 2
    return max(0, x), max(0, y)


def _apply_text_watermark(im, wm: dict):
    from PIL import Image, ImageDraw
    text = str(wm.get("content") or "").strip()
    if not text:
        return im
    opacity = float(wm.get("opacity", 0.45))
    opacity = max(0.0, min(1.0, opacity))
    font_size = int(wm.get("font_size") or 32)
    font_size = max(8, min(400, font_size))
    font = _load_font(font_size)
    # measure
    tmp = Image.new("RGBA", (1, 1))
    d0 = ImageDraw.Draw(tmp)
    bbox = d0.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    if tw <= 0 or th <= 0:
        return im
    layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    x, y = _wm_place(wm, im.width, im.height, tw, th)
    # draw with alpha
    alpha = int(round(255 * opacity))
    # shift by bbox origin for fonts with non-zero bearing
    draw.text((x - bbox[0], y - bbox[1]), text, font=font, fill=(255, 255, 255, alpha))
    # white text with slight dark outline for readability on light bg
    base = im.convert("RGBA")
    # optional dark shadow
    shadow = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ds = ImageDraw.Draw(shadow)
    ds.text((x - bbox[0] + 1, y - bbox[1] + 1), text, font=font, fill=(0, 0, 0, max(1, alpha // 2)))
    out = Image.alpha_composite(base, shadow)
    out = Image.alpha_composite(out, layer)
    return out


def _apply_image_watermark(im, wm: dict):
    from PIL import Image
    raw = wm.get("data")
    source = wm.get("path")
    source = source if isinstance(source, Path) else None
    if not raw and not source:
        return im
    try:
        mark = Image.open(source if source else io.BytesIO(decode_base64_image(raw)))
        mark.load()
    except Exception as e:
        raise ImageToolsError(400, "水印图片无法识别") from e
    mark = mark.convert("RGBA")
    # scale_self：相对水印自身原分辨率（1.0 = 原图 100%）
    # scale：旧语义，相对主图宽度（兼容）
    if wm.get("scale_self") is not None:
        try:
            s_self = float(wm.get("scale_self") or 1.0)
        except (TypeError, ValueError) as e:
            raise ImageToolsError(400, "水印缩放无效") from e
        s_self = max(0.05, min(4.0, s_self))
        s_self *= wm.get("preview_scale", 1.0) if source is not None else 1.0
        target_w = max(1, int(round(mark.width * s_self)))
        target_h = max(1, int(round(mark.height * s_self)))
        if (target_w, target_h) != mark.size:
            mark = mark.resize((target_w, target_h), Image.LANCZOS)
    else:
        scale = float(wm.get("scale") or 0.2)
        scale = max(0.01, min(1.0, scale))
        target_w = max(1, int(im.width * scale))
        if target_w != mark.width:
            ratio = target_w / mark.width
            target_h = max(1, int(mark.height * ratio))
            mark = mark.resize((target_w, target_h), Image.LANCZOS)
    opacity = float(wm.get("opacity", 0.8))
    opacity = max(0.0, min(1.0, opacity))
    if opacity < 1.0:
        alpha = mark.getchannel("A").point(lambda a: int(a * opacity))
        mark.putalpha(alpha)
    x, y = _wm_place(wm, im.width, im.height, mark.width, mark.height)
    base = im.convert("RGBA")
    base.paste(mark, (x, y), mark)
    return base


def _apply_watermark(im, watermark: dict):
    if not watermark or not watermark.get("enabled"):
        return im
    text = watermark.get("text") or {}
    image = watermark.get("image") or {}
    if text.get("content"):
        im = _apply_text_watermark(im, text)
    if image.get("data") or image.get("path"):
        im = _apply_image_watermark(im, image)
    return im


def resize_size(size, resize_cfg: dict):
    if not resize_cfg:
        return size
    mode = str(resize_cfg.get("mode") or "longest")
    try:
        value = float(resize_cfg.get("value") or 0)
    except (TypeError, ValueError):
        value = 0
    if value <= 0:
        return size
    no_upscale = bool(resize_cfg.get("no_upscale", True))
    w, h = size
    if mode == "percent":
        factor = value / 100.0
        if factor <= 0:
            return size
        if no_upscale and factor > 1:
            return size
        nw, nh = max(1, int(w * factor)), max(1, int(h * factor))
    else:
        longest = max(w, h)
        if longest == 0:
            return size
        if no_upscale and value >= longest:
            return size
        factor = value / float(longest)
        nw, nh = max(1, int(round(w * factor))), max(1, int(round(h * factor)))
    return nw, nh


def _resize(im, resize_cfg: dict):
    from PIL import Image
    size = resize_size(im.size, resize_cfg)
    return im if size == im.size else im.resize(size, Image.LANCZOS)


def _parse_color(value, default=(255, 255, 255, 255)):
    s = str(value or "").strip()
    if not s:
        return default
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) == 6:
            h += "ff"
        if len(h) == 8:
            try:
                return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4, 6))
            except ValueError:
                return default
    return default


def _apply_crop(im, crop_cfg: dict):
    if not crop_cfg:
        return im
    try:
        x = int(crop_cfg.get("x", 0))
        y = int(crop_cfg.get("y", 0))
        w = int(crop_cfg.get("w", 0))
        h = int(crop_cfg.get("h", 0))
    except (TypeError, ValueError) as e:
        raise ImageToolsError(400, "裁剪区域无效") from e
    if x < 0 or y < 0 or w < 1 or h < 1:
        raise ImageToolsError(400, "裁剪区域无效")
    if x + w > im.width or y + h > im.height:
        raise ImageToolsError(400, "裁剪区域超出图片范围")
    return im.crop((x, y, x + w, y + h))


def _apply_rotate(im, degrees: float):
    from PIL import Image
    try:
        deg = float(degrees)
    except (TypeError, ValueError) as e:
        raise ImageToolsError(400, "旋转角度无效") from e
    if deg == 0:
        return im
    # 约定：正角度 = 顺时针（与前端 CSS rotate / 「右转」一致）；Pillow 正角度为逆时针，故取负
    angle = -deg
    if im.mode in ("RGBA", "LA", "P"):
        base = im.convert("RGBA")
        return base.rotate(angle, resample=Image.BICUBIC, expand=True)
    return im.rotate(angle, resample=Image.BICUBIC, expand=True)


def _apply_flip(im, flip: str):
    from PIL import Image
    mode = str(flip or "").lower()
    if mode not in FLIPS:
        if mode in ("", "none", "false"):
            return im
        raise ImageToolsError(400, "翻转方向必须是 horizontal/vertical/both")
    if mode in ("horizontal", "both"):
        im = im.transpose(Image.FLIP_LEFT_RIGHT)
    if mode in ("vertical", "both"):
        im = im.transpose(Image.FLIP_TOP_BOTTOM)
    return im


def _apply_rounded(im, rounded_cfg: dict):
    from PIL import Image, ImageDraw
    if not rounded_cfg:
        return im
    try:
        radius = int(rounded_cfg.get("radius") or 0)
    except (TypeError, ValueError) as e:
        raise ImageToolsError(400, "圆角半径无效") from e
    if radius <= 0:
        return im
    rgba = im.convert("RGBA")
    w, h = rgba.size
    r = min(radius, w // 2, h // 2)
    if r <= 0:
        return rgba
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=r, fill=255)
    rgba.putalpha(mask)
    return rgba


def _apply_adjust(im, adjust_cfg: dict):
    """调色与滤镜：亮度/对比度/饱和度/锐度/模糊/灰度/怀旧/反色（保留透明通道）。"""
    if not adjust_cfg or not isinstance(adjust_cfg, dict):
        return im

    def _f(key, lo, hi, default):
        raw = adjust_cfg.get(key)
        if raw is None or raw == "":
            return default
        try:
            v = float(raw)
        except (TypeError, ValueError) as e:
            raise ImageToolsError(400, f"调色参数 {key} 无效") from e
        return max(lo, min(hi, v))

    brightness = _f("brightness", 0.2, 2.0, 1.0)
    contrast = _f("contrast", 0.2, 2.0, 1.0)
    saturation = _f("saturation", 0.0, 2.5, 1.0)
    sharpness = _f("sharpness", 0.0, 3.0, 1.0)
    blur = _f("blur", 0.0, 20.0, 0.0)
    grayscale = bool(adjust_cfg.get("grayscale"))
    sepia = bool(adjust_cfg.get("sepia"))
    invert = bool(adjust_cfg.get("invert"))

    if (
        abs(brightness - 1.0) < 0.005
        and abs(contrast - 1.0) < 0.005
        and abs(saturation - 1.0) < 0.005
        and abs(sharpness - 1.0) < 0.005
        and blur < 0.05
        and not grayscale
        and not sepia
        and not invert
    ):
        return im

    from PIL import Image, ImageEnhance, ImageFilter, ImageOps

    has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in (im.info or {}))
    alpha = None
    if has_alpha:
        rgba = im.convert("RGBA")
        alpha = rgba.getchannel("A")
        rgb = rgba.convert("RGB")
    else:
        rgb = im.convert("RGB")

    if abs(brightness - 1.0) >= 0.005:
        rgb = ImageEnhance.Brightness(rgb).enhance(brightness)
    if abs(contrast - 1.0) >= 0.005:
        rgb = ImageEnhance.Contrast(rgb).enhance(contrast)
    if abs(saturation - 1.0) >= 0.005:
        rgb = ImageEnhance.Color(rgb).enhance(saturation)
    if abs(sharpness - 1.0) >= 0.005:
        rgb = ImageEnhance.Sharpness(rgb).enhance(sharpness)
    if blur >= 0.05:
        rgb = rgb.filter(ImageFilter.GaussianBlur(radius=blur))
    if grayscale:
        rgb = ImageOps.grayscale(rgb).convert("RGB")
    if sepia:
        gray = ImageOps.grayscale(rgb)
        r = gray.point(lambda v: min(255, int(v * 1.12)))
        g = gray.point(lambda v: min(255, int(v * 0.96)))
        b = gray.point(lambda v: min(255, int(v * 0.78)))
        rgb = Image.merge("RGB", (r, g, b))
    if invert:
        rgb = ImageOps.invert(rgb)

    if alpha is not None:
        out = rgb.convert("RGBA")
        out.putalpha(alpha)
        return out
    return rgb


def _apply_pad(im, pad_cfg: dict):
    from PIL import Image
    if not pad_cfg:
        return im
    bg = _parse_color(pad_cfg.get("background"), (255, 255, 255, 255))
    src = im.convert("RGBA")

    # 四边外边距模式：原图不缩放，上下左右直接补边
    margins = pad_cfg.get("margins")
    if isinstance(margins, dict):
        def _m(key):
            try:
                v = int(margins.get(key) or 0)
            except (TypeError, ValueError) as e:
                raise ImageToolsError(400, "边距无效") from e
            if v < 0:
                raise ImageToolsError(400, "边距不能为负")
            return v
        left = _m("left")
        right = _m("right")
        top = _m("top")
        bottom = _m("bottom")
        tw = src.width + left + right
        th = src.height + top + bottom
        if tw < 1 or th < 1:
            raise ImageToolsError(400, "补边尺寸无效")
        canvas = Image.new("RGBA", (tw, th), bg)
        canvas.paste(src, (left, top), src)
        return canvas

    try:
        tw = int(pad_cfg.get("width") or 0)
        th = int(pad_cfg.get("height") or 0)
    except (TypeError, ValueError) as e:
        raise ImageToolsError(400, "补边尺寸无效") from e
    if tw < 1 or th < 1:
        raise ImageToolsError(400, "补边尺寸无效")
    fit = str(pad_cfg.get("fit") or "contain")
    align = str(pad_cfg.get("align") or "center")
    canvas = Image.new("RGBA", (tw, th), bg)
    if fit == "stretch":
        placed = src.resize((tw, th), Image.LANCZOS)
    elif fit == "cover":
        scale = max(tw / src.width, th / src.height)
        nw, nh = max(1, int(src.width * scale)), max(1, int(src.height * scale))
        resized = src.resize((nw, nh), Image.LANCZOS)
        left = max(0, (nw - tw) // 2)
        top = max(0, (nh - th) // 2)
        placed = resized.crop((left, top, left + tw, top + th))
    else:  # contain → 上下左右始终留外边距（图不贴边、不上采样）
        # 每边至少留 max(2, 短边/40) 像素背景
        m = max(2, min(tw, th) // 40)
        avail_w = max(1, tw - 2 * m)
        avail_h = max(1, th - 2 * m)
        scale = min(1.0, avail_w / src.width, avail_h / src.height)
        if scale >= 1.0:
            placed = src
        else:
            nw = max(1, int(round(src.width * scale)))
            nh = max(1, int(round(src.height * scale)))
            placed = src.resize((nw, nh), Image.LANCZOS)
    pw, ph = placed.size
    if align == "top-left":
        x, y = 0, 0
    elif align == "top-right":
        x, y = tw - pw, 0
    elif align == "bottom-left":
        x, y = 0, th - ph
    elif align == "bottom-right":
        x, y = tw - pw, th - ph
    elif align.startswith("top"):
        x, y = (tw - pw) // 2, 0
    elif align.startswith("bottom"):
        x, y = (tw - pw) // 2, th - ph
    elif align.endswith("left"):
        x, y = 0, (th - ph) // 2
    elif align.endswith("right"):
        x, y = tw - pw, (th - ph) // 2
    else:
        x, y = (tw - pw) // 2, (th - ph) // 2
    canvas.paste(placed, (max(0, x), max(0, y)), placed)
    return canvas


def _target_format(im, fmt: str, original_format: str | None) -> str:
    fmt = fmt if fmt in OUTPUT_FORMATS else "keep"
    if fmt != "keep":
        return fmt
    of = (original_format or "").upper()
    if of in ("JPEG", "JPG"):
        return "jpeg"
    if of == "WEBP":
        return "webp"
    return "png"


def jpeg_pixels(image):
    from PIL import Image
    if image.mode not in ("RGBA", "LA", "P"):
        return image.convert("RGB")
    background = Image.new("RGB", image.size, (255, 255, 255))
    rgba = image.convert("RGBA")
    background.paste(rgba, mask=rgba.getchannel("A"))
    return background


def _save_image(im, fmt: str, quality: int, exif: bytes = b"", *,
                fast=False, destination=None) -> bytes | None:
    from PIL import Image
    buf = destination if destination is not None else io.BytesIO()
    quality = max(1, min(100, int(quality or 85)))
    exif = exif or b""
    if fmt == "jpeg":
        out = jpeg_pixels(im)
        out.save(buf, format="JPEG", quality=quality, optimize=not fast, exif=exif)
    elif fmt == "webp":
        out = im if im.mode in ("RGB", "RGBA") else im.convert("RGBA")
        out.save(buf, format="WEBP", quality=quality, method=0 if fast else 4, exif=exif)
    else:  # png
        out = im if im.mode in ("RGB", "RGBA", "L", "P") else im.convert("RGBA")
        # PNG 的 exif 参数需 Pillow ≥ 8；失败时不带元数据写出
        params = {"compress_level": 1} if fast else {"optimize": True}
        try:
            out.save(buf, format="PNG", exif=exif, **params)
        except TypeError:
            out.save(buf, format="PNG", **params)
    if destination is not None:
        return None
    data = buf.getvalue()
    if not data:
        raise ImageToolsError(500, "图片编码失败")
    return data


def image_input(data):
    return io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else data


def _open_image(data):
    from PIL import Image
    try:
        im = Image.open(image_input(data))
        im.load()
    except Exception as e:
        raise ImageToolsError(422, "无法识别的图片") from e
    if getattr(im, "format", None) == "GIF":
        im.seek(0)
    return im


def transform_image(im, options, original_format, *, copy=True):
    options = options or {}
    # 默认 strip_exif=True：copy() 只留像素；关闭时挂回原 EXIF
    strip_exif = options.get("strip_exif", True)
    if strip_exif is None:
        strip_exif = True
    exif = b""
    if not strip_exif:
        raw_exif = (im.info or {}).get("exif") or b""
        if isinstance(raw_exif, bytes):
            exif = raw_exif
    pixels = im.copy() if copy else im
    pixels = _apply_crop(pixels, options.get("crop") or {})
    if options.get("rotate") is not None and options.get("rotate") != "":
        pixels = _apply_rotate(pixels, options.get("rotate"))
    if options.get("flip"):
        pixels = _apply_flip(pixels, options.get("flip"))
    pixels = _resize(pixels, options.get("resize") or {})
    pixels = _apply_adjust(pixels, options.get("adjust") or {})
    pixels = _apply_pad(pixels, options.get("pad") or {})
    pixels = _apply_rounded(pixels, options.get("rounded") or {})
    pixels = _apply_watermark(pixels, options.get("watermark") or {})
    # 圆角输出需透明：强制 png/webp，除非用户显式指定 webp
    fmt = _target_format(pixels, str(options.get("format") or "keep"), original_format)
    if (options.get("rounded") or {}).get("radius") and fmt == "jpeg":
        fmt = "png"
    quality = options.get("quality", 85)
    try:
        quality = int(quality)
    except (TypeError, ValueError):
        quality = 85
    quality = max(1, min(100, quality))
    return pixels, fmt, quality, exif


def process_one(data, name: str, options: dict, *, destination=None) -> tuple[str, bytes | None]:
    """处理单张图。提供目标文件时直接编码到磁盘。"""
    with _open_image(data) as source:
        pixels, fmt, quality, exif = transform_image(source, options, source.format)
        out_bytes = _save_image(pixels, fmt, quality, exif=exif, destination=destination)
    return safe_output_name(name, fmt), out_bytes


def _merge_meta(options: dict) -> dict:
    tool = str(options.get("tool") or "")
    merge = options.get("merge") or {}
    if not isinstance(merge, dict):
        raise ImageToolsError(400, "合并参数无效")
    if tool in MERGE_TOOLS:
        kind = tool.split("_", 1)[1]  # image | pdf | gif
    elif merge.get("kind") in ("image", "pdf", "gif"):
        kind = str(merge.get("kind"))
    elif options.get("merge"):
        kind = "image"
    else:
        kind = ""

    def _int(v, default, lo, hi, label):
        try:
            n = int(v) if v is not None and v != "" else default
        except (TypeError, ValueError) as e:
            raise ImageToolsError(400, f"{label}无效") from e
        return max(lo, min(hi, n))

    return {
        "kind": kind,
        "direction": str(merge.get("direction") or "vertical"),
        "gap": _int(merge.get("gap"), 0, 0, 64, "间距"),
        "background": _parse_color(merge.get("background"), (255, 255, 255, 255)),
        "delay_ms": _int(merge.get("delay_ms"), 120, 20, 5000, "帧间隔"),
        "format": str(options.get("format") or "keep"),
        "quality": _int(options.get("quality"), 85, 1, 100, "质量"),
    }


def _merge_images(ims: list, meta: dict, *, destination=None) -> tuple[str, bytes | None]:
    from PIL import Image
    kind = meta["kind"]
    rgba_list = [im.convert("RGBA") for im in ims]
    if kind == "pdf":
        # Pillow multi-page PDF
        pages = []
        for im in rgba_list:
            # flatten to RGB white for PDF compatibility
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            pages.append(bg)
        buf = destination if destination is not None else io.BytesIO()
        pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:])
        return "merged.pdf", buf.getvalue() if destination is None else None
    if kind == "gif":
        # GIF 逻辑屏必须统一：所有帧放到 max 宽×max 高画布并居中，
        # 否则后续不同尺寸帧在播放器里会错位/缩成角标小图
        cw = max(im.width for im in rgba_list)
        ch = max(im.height for im in rgba_list)
        gif_bg = meta["background"]
        frames = []
        for im in rgba_list:
            canvas = Image.new("RGBA", (cw, ch), gif_bg)
            canvas.paste(im, ((cw - im.width) // 2, (ch - im.height) // 2), im)
            frames.append(canvas.convert("P", palette=Image.ADAPTIVE))
        buf = destination if destination is not None else io.BytesIO()
        frames[0].save(
            buf, format="GIF", save_all=True, append_images=frames[1:],
            duration=meta["delay_ms"], loop=0, disposal=2,
        )
        return "merged.gif", buf.getvalue() if destination is None else None
    # image：等比对齐公共边（横拼统一高、竖拼统一宽）
    direction = "horizontal" if meta["direction"] == "horizontal" else "vertical"
    gap = meta["gap"]
    bg = meta["background"]
    if direction == "vertical":
        target_w = max(im.width for im in rgba_list)
        scaled = []
        for im in rgba_list:
            if im.width != target_w:
                nh = max(1, round(im.height * target_w / im.width))
                im = im.resize((target_w, nh), Image.LANCZOS)
            scaled.append(im)
        height = sum(im.height for im in scaled) + gap * (len(scaled) - 1)
        canvas = Image.new("RGBA", (target_w, height), bg)
        y = 0
        for im in scaled:
            canvas.paste(im, (0, y), im)
            y += im.height + gap
    else:
        target_h = max(im.height for im in rgba_list)
        scaled = []
        for im in rgba_list:
            if im.height != target_h:
                nw = max(1, round(im.width * target_h / im.height))
                im = im.resize((nw, target_h), Image.LANCZOS)
            scaled.append(im)
        width = sum(im.width for im in scaled) + gap * (len(scaled) - 1)
        canvas = Image.new("RGBA", (width, target_h), bg)
        x = 0
        for im in scaled:
            canvas.paste(im, (x, 0), im)
            x += im.width + gap
    fmt = meta["format"]
    if fmt == "keep":
        fmt = "jpeg" if bg[3] == 255 else "png"
    if fmt == "jpeg":
        out_fmt = "jpeg"
    elif fmt == "webp":
        out_fmt = "webp"
    else:
        out_fmt = "png"
    out_bytes = _save_image(canvas, out_fmt, meta["quality"], destination=destination)
    ext = {"jpeg": "jpg", "webp": "webp"}.get(out_fmt, "png")
    return f"merged.{ext}", out_bytes


def process_batch(files: list[tuple[str, bytes]], options: dict, *, merge_destination=None) -> tuple[list[tuple[str, bytes]], list[dict]]:
    outs: list[tuple[str, bytes]] = []
    failed: list[dict] = []
    meta = _merge_meta(options)
    # 请求级参数错误（裁剪越界等 400）不得被收集成 per-file 422
    crop_cfg = options.get("crop") or {}
    if not meta["kind"] and crop_cfg and files:
        try:
            preview = _open_image(files[0][1])
            _apply_crop(preview, crop_cfg)
        except ImageToolsError as e:
            if e.status == 400:
                raise
            # 无法识别的首图走 per-file 路径
    if meta["kind"]:
        # merge path: decode all, one output; bad files reported but merge uses good ones
        good = []
        for name, data in files:
            try:
                good.append(_open_image(data))
            except ImageToolsError as e:
                failed.append({"name": name, "error": e.message})
            except Exception as e:
                failed.append({"name": name, "error": str(e) or "处理失败"})
        if not good:
            raise ImageToolsError(422, f"全部 {len(failed)} 张图片处理失败：{failed[0]['error']}")
        # apply single-image ops then merge? Spec: merge is its own tool — only merge options
        try:
            out_name, out_bytes = _merge_images(good, meta, destination=merge_destination)
            outs.append((out_name, out_bytes))
        except ImageToolsError as e:
            raise e
        except Exception as e:
            raise ImageToolsError(422, f"合并失败：{e}") from e
        return outs, failed

    for name, data in files:
        try:
            out_name, out_bytes = process_one(data, name, options)
            # unique names within batch
            if any(out_name == n for n, _ in outs):
                stem, ext = os.path.splitext(out_name)
                k = 2
                while any(out_name == n for n, _ in outs):
                    out_name = f"{stem}-{k}{ext}"
                    k += 1
            outs.append((out_name, out_bytes))
        except ImageToolsError as e:
            # 请求级校验（裁剪越界 / 区域无效等）立即上抛 400
            if e.status == 400:
                raise
            failed.append({"name": name, "error": e.message})
        except Exception as e:
            failed.append({"name": name, "error": str(e) or "处理失败"})
    if files and not outs and failed:
        raise ImageToolsError(422, f"全部 {len(failed)} 张图片处理失败：{failed[0]['error']}")
    return outs, failed


def validate_request(body: dict, *, decode=True) -> tuple[list, dict, str, str]:
    files = body.get("files")
    if not isinstance(files, list) or not files:
        raise ImageToolsError(400, "请至少选择一张图片")
    if len(files) > MAX_FILES:
        raise ImageToolsError(400, f"单次最多处理 {MAX_FILES} 张图片")
    options = body.get("options") or {}
    if not isinstance(options, dict):
        raise ImageToolsError(400, "处理参数无效")
    fmt = options.get("format", "keep")
    if fmt not in OUTPUT_FORMATS:
        raise ImageToolsError(400, f"输出格式必须是 {'/'.join(OUTPUT_FORMATS)}")
    if options.get("flip") and str(options.get("flip")).lower() not in FLIPS:
        raise ImageToolsError(400, "翻转方向必须是 horizontal/vertical/both")
    if options.get("rotate") is not None and options.get("rotate") != "":
        try:
            if not math.isfinite(float(options.get("rotate"))):
                raise ValueError("non-finite rotation")
        except (TypeError, ValueError) as e:
            raise ImageToolsError(400, "旋转角度无效") from e
    crop = options.get("crop")
    if crop:
        if not isinstance(crop, dict):
            raise ImageToolsError(400, "裁剪区域无效")
        try:
            x, y = int(crop.get("x", 0)), int(crop.get("y", 0))
            w, h = int(crop.get("w", 0)), int(crop.get("h", 0))
        except (TypeError, ValueError) as e:
            raise ImageToolsError(400, "裁剪区域无效") from e
        if x < 0 or y < 0 or w < 1 or h < 1:
            raise ImageToolsError(400, "裁剪区域无效")
    delivery = str(body.get("delivery") or "zip")
    if delivery not in ("zip", "folder", "preview"):
        raise ImageToolsError(400, "交付方式必须是 zip、folder 或 preview")
    target_dir = str(body.get("target_dir") or "").strip().strip('"')
    if delivery == "folder":
        if not target_dir or not os.path.isdir(target_dir):
            raise ImageToolsError(400, "目标文件夹不存在，请重新选择")
    decoded = []
    for i, item in enumerate(files):
        if not isinstance(item, dict):
            raise ImageToolsError(400, "图片列表格式无效")
        name = str(item.get("name") or f"image-{i + 1}")
        data = decode_base64_image(item.get("data") or "") if decode else item.get("ref")
        decoded.append((name, data))
    return decoded, options, delivery, target_dir


def validate_watermark_image(options: dict) -> None:
    """请求级校验水印图，避免因水印损坏把整批打成 422。"""
    wm = options.get("watermark") or {}
    if not wm.get("enabled"):
        return
    img = wm.get("image") or {}
    path = img.get("path")
    path = path if isinstance(path, Path) else None
    if not img.get("data") and path is None:
        return
    from PIL import Image
    try:
        source = path or image_input(decode_base64_image(img.get("data") or ""))
        with Image.open(source) as mark:
            mark.verify()
    except Exception as e:
        raise ImageToolsError(400, "水印图片无法识别") from e


def build_zip(outputs: list[tuple[str, bytes]]) -> tuple[str, bytes]:
    day = date.today().isoformat()
    filename = f"daymark-images-{day}.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in outputs:
            zf.writestr(name, data)
    return filename, buf.getvalue()


def write_folder(target_dir: str, outputs: list[tuple[str, bytes]]) -> tuple[str, int]:
    """直接写入目标目录（不再每次导出建 daymark-images-日期 子目录）；
    同名文件自动加 -1 / -2，绝不覆盖已有结果。"""
    try:
        os.makedirs(target_dir, exist_ok=True)
        total = 0
        for name, data in outputs:
            path = os.path.join(target_dir, name)
            # re-sanitize against join tricks
            if os.path.dirname(os.path.abspath(path)) != os.path.abspath(target_dir):
                raise ImageToolsError(400, "非法输出文件名")
            path = unique_output_path(path)
            with open(path, "wb") as f:
                f.write(data)
            total += len(data)
    except ImageToolsError:
        raise
    except OSError as e:
        raise ImageToolsError(500, f"写入失败：{e.strerror or e}") from e
    return target_dir, total


def run(body: dict) -> dict:
    """入口：校验 → 处理 → 交付。返回 API JSON 可序列化 dict。"""
    # 先做与 Pillow 无关的请求校验（空列表等应 400 而非 503）
    files, options, delivery, target_dir = validate_request(body)
    require_pillow()
    validate_watermark_image(options)
    outputs, failed = process_batch(files, options)
    if delivery == "preview":
        return {
            "ok": True,
            "delivery": "preview",
            "count": len(outputs),
            "failed": failed,
            "results": [
                {
                    "name": name,
                    "data": base64.b64encode(data).decode("ascii"),
                    "size": len(data),
                }
                for name, data in outputs
            ],
        }
    if delivery == "folder":
        dest, total = write_folder(target_dir, outputs)
        return {
            "ok": True,
            "delivery": "folder",
            "count": len(outputs),
            "failed": failed,
            "zip": None,
            "filename": None,
            "path": dest,
            "saved_bytes": total,
        }
    filename, zdata = build_zip(outputs)
    return {
        "ok": True,
        "delivery": "zip",
        "count": len(outputs),
        "failed": failed,
        "zip": base64.b64encode(zdata).decode("ascii"),
        "filename": filename,
        "path": None,
        "saved_bytes": len(zdata),
    }


# ---------- 去水印（OpenCV inpaint，可选依赖） ----------

INPAINT_ALGOS = ("lama", "shiftmap", "telea", "ns")
INPAINT_MAX_SIDE = 4000        # 过大图先等比缩到该边长内再修补（性能保护）
INPAINT_SHIFTMAP_MAX_SIDE = 2000  # shiftmap 更慢，计算尺寸进一步收紧
INPAINT_FSR_MAX_SIDE = 1200    # FSR 复杂度爆炸，仅在小包围盒内全分辨率跑
INPAINT_MAX_AREAS = 50         # 单次最多 50 个选区
INPAINT_MASK_MAX_FRACTION = 0.6  # 掩膜超过画布 60% 判为误操作拒处理


def require_opencv():
    try:
        import cv2  # noqa: F401
    except ImportError as e:
        raise ImageToolsError(
            503,
            "去水印需要 OpenCV：在图片页点「一键安装」，或 pip install opencv-python-headless"
        ) from e


def cv2_available() -> bool:
    try:
        import cv2  # noqa: F401
        return True
    except ImportError:
        return False


def lama_available() -> bool:
    """AI 修补（LaMa）：需要 onnxruntime 与随包分发的模型文件。"""
    from . import lama
    return lama.available()


def cutout_available() -> bool:
    """人像抠图（U²-Net 人像分割）：需要 onnxruntime 与模型文件。"""
    from . import cutout
    return cutout.available()


def shiftmap_available() -> bool:
    """纹理修补（shiftmap）需要 contrib 版 OpenCV（xphoto 模块）。"""
    try:
        import cv2
        return hasattr(cv2, "xphoto") and hasattr(cv2.xphoto, "inpaint")
    except ImportError:
        return False


fsr_available = shiftmap_available  # 同在 xphoto 模块，可用性一致


def decode_mask(mask_b64: str, width: int, height: int) -> "object":
    """前端掩膜 PNG（base64，与原图同宽高，选区为白）→ cv2 灰度掩膜。

    前端按原图像素坐标绘制，这里只做尺寸校验与二值化，不猜坐标。"""
    import numpy as np
    from PIL import Image
    raw = base64.b64decode(mask_b64)
    m = Image.open(io.BytesIO(raw))
    if m.size != (width, height):
        m = m.resize((width, height), Image.NEAREST)
    arr = np.array(m.convert("L"))
    return (arr > 127).astype(np.uint8) * 255


def validate_inpaint_options(options: dict, sizes: list[tuple[int, int]]) -> list:
    """校验去水印请求：areas（矩形/画笔掩膜二选一或叠加）、算法、半径。

    sizes 为每张图的 (宽, 高)。返回归一化的 per-image 掩膜构造参数列表：
    [{rects: [(x,y,w,h)], strokes_b64: [str], ...}]。"""
    areas = (options or {}).get("areas")
    if not isinstance(areas, list) or (not areas and not (options or {}).get("brush")):
        raise ImageToolsError(400, "请先在图上框选或涂抹水印区域")
    if len(areas) > INPAINT_MAX_AREAS:
        raise ImageToolsError(400, f"选区最多 {INPAINT_MAX_AREAS} 个")
    algo = str((options or {}).get("algo") or "telea").lower()
    if algo not in INPAINT_ALGOS:
        raise ImageToolsError(400, "算法必须是 telea / ns")
    try:
        radius = int((options or {}).get("radius") or 4)
    except (TypeError, ValueError):
        radius = 4
    radius = max(2, min(20, radius))

    first_w, first_h = sizes[0]
    rects, strokes = [], []
    for a in areas:
        kind = str(a.get("type") or "rect")
        if kind == "rect":
            try:
                x, y = int(a["x"]), int(a["y"])
                w, h = int(a["w"]), int(a["h"])
            except (KeyError, TypeError, ValueError):
                raise ImageToolsError(400, "矩形选区参数无效")
            if w <= 0 or h <= 0:
                raise ImageToolsError(400, "矩形选区宽高需大于 0")
            rects.append((max(0, x), max(0, y), w, h))
        elif kind == "stroke":
            png = str(a.get("png") or "")
            if not png:
                raise ImageToolsError(400, "画笔选区缺少掩膜数据")
            strokes.append(png)
        else:
            raise ImageToolsError(400, f"未知选区类型：{kind}")
    if not rects and not strokes and not options.get("brush"):
        raise ImageToolsError(400, "请先在图上框选或涂抹水印区域")
    return [{
        "rects": rects,
        "strokes": strokes,
        "size": (first_w, first_h),
    }], algo, radius


def build_mask(width: int, height: int, rects: list, strokes: list, brush=None) -> "object":
    """矩形 ∪ 画笔 → 掩膜（cv2 uint8，0/255）。"""
    import numpy as np
    mask = np.zeros((height, width), np.uint8)
    for x, y, w, h in rects:
        mask[max(0, y):min(height, y + h), max(0, x):min(width, x + w)] = 255
    for png in strokes:
        s = decode_mask(png, width, height)
        mask[s > 0] = 255
    if brush:
        paint_strokes(mask, brush)
    return mask


def tighten_rect_mask(arr, mask, rects):
    """矩形选区自动收紧为水印笔画掩膜。

    shiftmap 搬运纹理时会把掩膜区内的字形块当素材抄回来——实心大矩形
    掩膜是它的灾难场景（输出黑白碎块）。这里在每个矩形内用 Otsu 自适应
    阈值分离"亮水印笔画 vs 背景"（白色/半透明白字水印的常见形态），
    只保留笔画并外扩盖住抗锯齿边缘与暗晕圈。
    守卫：分割出的笔画占比不在 2%–55%、或明暗差不足（Otsu 对无明显
    双峰的框必然乱分）时，该矩形保留原样回退，检测失败不劣化。"""
    import numpy as np
    import cv2
    if not rects:
        return mask
    H, W = mask.shape[:2]
    g = arr.mean(axis=2).astype(np.uint8)
    refined = np.zeros_like(mask)
    tightened = False
    for (x, y, rw, rh) in rects:
        x0, y0 = max(0, int(x)), max(0, int(y))
        x1, y1 = min(W, int(x) + int(rw)), min(H, int(y) + int(rh))
        if x1 - x0 < 16 or y1 - y0 < 16:
            continue
        sub = g[y0:y1, x0:x1]
        otsu, bw = cv2.threshold(sub, 0, 255,
                                 cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        frac = float((bw > 0).mean())
        mean_bright = float(sub[bw > 0].mean()) if (bw > 0).any() else 0.0
        mean_dark = float(sub[bw == 0].mean()) if (bw == 0).any() else 0.0
        # 双峰不明显（明暗差小）或占比异常 → 亮水印假设不成立，回退
        if not (0.02 <= frac <= 0.55) or mean_bright - mean_dark < 40:
            continue
        sm = bw.copy()
        sm = cv2.morphologyEx(sm, cv2.MORPH_CLOSE, np.ones((15, 15), np.uint8))
        sm = cv2.dilate(sm, np.ones((13, 13), np.uint8), iterations=2)
        refined[y0:y1, x0:x1] = np.maximum(refined[y0:y1, x0:x1], sm)
        tightened = True
    return refined if tightened else mask


def remove_watermark_one(arr, mask, algo: str, radius: int,
                         sharpen: int = 0, enhance=None) -> tuple[str, bytes]:
    """单张去水印（arr 为 RGB ndarray）：cv2 inpaint → PNG 字节。

    只对掩膜外扩 32px 的包围盒区域做修补（小区域全分辨率计算，比整图
    降采样快得多也精细得多）；掩膜边缘高斯羽化后与原图混合，消除矩形/
    涂抹选区的规则硬边。输出分辨率永远等于输入。"""
    import numpy as np
    import cv2
    from PIL import Image, ImageFilter
    h, w = arr.shape[:2]
    frac = float((mask > 0).mean())
    if frac <= 0 and sharpen <= 0:
        # 掩膜为空且无锐化：纯无操作，直接报错
        raise ImageToolsError(400, "掩膜为空：请框选或涂抹水印区域")
    if frac <= 0:
        # 无损伤但要求锐化：跳过修补，只做整图增强
        im = Image.fromarray(arr)
        if sharpen > 0:
            im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=int(sharpen),
                                                   threshold=3))
        buf = io.BytesIO()
        im.save(buf, "PNG")
        return f"nowm-{int(radius)}-{algo}.png", buf.getvalue()
    if frac > INPAINT_MASK_MAX_FRACTION:
        raise ImageToolsError(400, "选区超过画面 60%，疑似误操作；请缩小选区")

    ys, xs = np.where(mask > 0)
    # lama 吃上下文越多重建越好：给掩膜包围盒 25% 的边距（封顶 300px）
    if algo == "lama":
        margin = min(300, max(32, int(0.25 * max(
            int(ys.max()) - int(ys.min()), int(xs.max()) - int(xs.min())))))
    else:
        margin = 32
    y0 = max(0, int(ys.min()) - margin)
    y1 = min(h, int(ys.max()) + 1 + margin)
    x0 = max(0, int(xs.min()) - margin)
    x1 = min(w, int(xs.max()) + 1 + margin)
    crop = arr[y0:y1, x0:x1]
    cmask = mask[y0:y1, x0:x1].copy()
    ch, cw = cmask.shape[:2]

    # lama 模型固定 512×512 输入（缩放推理后放大回填），无需降采样保护；
    # 其余算法包围盒超限时才整体降采样计算
    if algo == "shiftmap":
        max_side = INPAINT_SHIFTMAP_MAX_SIDE
    else:
        max_side = INPAINT_MAX_SIDE
    scale = 1.0
    side = max(ch, cw)
    if side > max_side:
        scale = max_side / side
        small = cv2.resize(crop, (int(cw * scale), int(ch * scale)),
                           interpolation=cv2.INTER_AREA)
        small_mask = cv2.resize(cmask, (small.shape[1], small.shape[0]),
                                interpolation=cv2.INTER_NEAREST)
    else:
        small, small_mask = crop, cmask

    if algo == "lama":
        # LaMa AI 修补：全卷积网络重建，复杂纹理可达无痕（图二水平）
        from . import lama
        if not lama.available():
            raise ImageToolsError(
                503, "LaMa AI 修补模型未就绪：请在右侧「AI 修补」处点击下载模型（约 198 MB），或改用 Telea / 纹理修补算法")
        inpainted = lama.run(small, small_mask)
    elif algo == "shiftmap":
        # 碎片搬运修补：从画面其他区域搬真实纹理块拼合，纹理延续远好于
        # Telea/NS 的扩散涂抹（碎石/草地类背景差距尤其大）。xphoto 的掩膜
        # 语义相反：0=待修补，非 0=有效区域
        if not shiftmap_available():
            raise ImageToolsError(
                400, "纹理修补需要 opencv-contrib 版本：请重新一键安装去水印引擎")
        inpainted = np.zeros_like(small)
        cv2.xphoto.inpaint(small, cv2.bitwise_not(small_mask), inpainted,
                           cv2.xphoto.INPAINT_SHIFTMAP)
    else:
        algo_flag = cv2.INPAINT_TELEA if algo == "telea" else cv2.INPAINT_NS
        inpainted = cv2.inpaint(small, small_mask, radius, algo_flag)
    if scale < 1.0:
        inpainted = cv2.resize(inpainted, (cw, ch), interpolation=cv2.INTER_CUBIC)

    # 合成：修补时用外扩一圈的掩膜（把抗锯齿边缘/暗晕圈也吃进修补范围），
    # 合成时用原始二值掩膜——接缝恰好落在合成纹理内部，不可见。
    # 此前的"高斯羽化"是错误方案：核比笔画宽时笔画中心 alpha 到不了 1，
    # 白字会以半透明浓度残留（实测教训）。
    comp_mask = cv2.dilate(cmask, np.ones((9, 9), np.uint8), iterations=1)
    alpha = (comp_mask > 0).astype(np.float32)[:, :, None]
    blended = crop.astype(np.float32) * (1 - alpha) \
        + inpainted.astype(np.float32) * alpha
    arr[y0:y1, x0:x1] = np.clip(blended.round(), 0, 255).astype(np.uint8)

    if enhance is not None:
        # Real-ESRGAN 去噪+清晰化（输出缩回原尺寸），已含锐化效果
        arr = enhance(arr)
    im = Image.fromarray(arr)
    if sharpen > 0 and enhance is None:
        # 未走 ESRGAN 时用 UnsharpMask 锐化回退；走了则不再叠加
        im = im.filter(ImageFilter.UnsharpMask(radius=2, percent=int(sharpen),
                                               threshold=3))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return f"nowm-{int(radius)}-{algo}.png", buf.getvalue()


def restore_damage_mask(arr: "object", sensitivity: int = 28) -> "object":
    """旧照修复的自动损伤检测（细损伤专用）：白帽/黑帽形态学只提取
    "比背景细且亮/暗"的结构——亮划痕、暗折痕、霉点——大面积纹理与物体
    天然被忽略（这正是中值离差方案误伤游戏截图纹理的根因）。
    sensitivity 为灰度离群阈值，越大越保守。超过 4000px² 的连通域视为
    物体而非损伤，剔除。"""
    import numpy as np
    import cv2
    gray = arr.mean(axis=2).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (21, 21))
    wth = cv2.morphologyEx(gray, cv2.MORPH_TOPHAT, kernel)    # 亮损伤
    bth = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, kernel)  # 暗损伤
    th = max(8, int(sensitivity))
    mask = ((wth > th) | (bth > th)).astype(np.uint8) * 255
    # 大连通域 = 物体/纹理，不是损伤
    n, lab, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] > 4000:
            mask[lab == i] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    mask = cv2.dilate(mask, np.ones((5, 5), np.uint8), iterations=1)
    return mask


def apply_cutout_strokes(rgba, strokes) -> "object":
    """把补充/清除笔画叠到 AI alpha 上（原地修改并返回）。

    每笔按顺序生效：`erase=false` 强制保留（alpha=255），`erase=true`
    强制透明（alpha=0）——后者用于擦掉 AI 多识别的区域，与前端橡皮
    模式同一语义。strokes 为空时原样返回。"""
    paint_strokes(rgba[:, :, 3], strokes)
    return rgba


def paint_strokes(alpha, strokes):
    if not strokes:
        return
    import numpy as np
    import cv2
    h, w = alpha.shape
    for stroke in strokes:
        pts = stroke.get("points") or []
        if not pts:
            continue
        size = max(2, int(stroke.get("size") or 40))
        mask = np.zeros((h, w), np.uint8)
        for j, (px, py) in enumerate(pts):
            if 0 <= px < w and 0 <= py < h:
                cv2.circle(mask, (int(px), int(py)), size // 2, 255, -1)
            if j > 0:
                cv2.line(mask, (int(pts[j - 1][0]), int(pts[j - 1][1])),
                         (int(px), int(py)), 255, size, cv2.LINE_AA)
        alpha[mask > 0] = 0 if stroke.get("erase") else 255


def process_cutout(files: list[tuple[str, bytes]], strokes: list = None,
                   on_progress=None) -> tuple[list, list]:
    """人像抠图：自动识别人物主体，输出透明背景 PNG。批量逐张检测。

    strokes：前端画笔笔画（[{points:[[x,y],...], size:40, erase:bool}]，
    原图像素坐标）——逐张图：AI alpha 上按顺序叠笔画；补充笔画并入保留
    区，清除笔画（erase=true）从保留区减去（含 AI 多识别的区域）。
    on_progress(done, total)：每完成一张回调一次（API job 进度用，可不给）。"""
    import numpy as np
    from . import cutout
    if not cutout.available():
        raise ImageToolsError(
            503, "人像分割模型未就绪：请在右侧「人像抠图」面板点击下载模型（约 168 MB）后重试")
    strokes = strokes or []
    outputs, failed = [], []
    for i, (name, data) in enumerate(files):
        try:
            from PIL import Image
            arr = np.array(Image.open(image_input(data)).convert("RGB"))
            rgba = cutout.cutout(arr)
            apply_cutout_strokes(rgba, strokes)
            stem = os.path.splitext(os.path.basename(name))[0]
            buf = io.BytesIO()
            Image.fromarray(rgba, "RGBA").save(buf, "PNG")
            outputs.append((f"{stem}-cutout.png", buf.getvalue()))
        except ImageToolsError as e:
            if e.status and i == 0:
                raise
            failed.append({"name": os.path.basename(name), "error": e.message})
        except Exception as e:
            failed.append({"name": os.path.basename(name), "error": str(e) or "抠图失败"})
        if on_progress:
            on_progress(i + 1, len(files))
    if not outputs and failed:
        raise ImageToolsError(422, f"全部失败：{failed[0]['error']}")
    return outputs, failed


def process_watermark_remove(files: list[tuple[str, bytes]], options: dict,
                             on_progress=None) -> tuple[list, list]:
    """AI 消除/旧照修复共用的处理入口。

    - options.auto=true（旧照修复）：不接收选区，逐张自动检测损伤
      （划痕/折痕/污渍/霉点）生成掩膜并重建；随后按 options.mode 走增强：
        light    修补 + 清晰化（保持原色调）
        standard 修补 + 上色 + 清晰化（默认；灰度/棕调图才会真正上色）
        color    强制上色 + 清晰化（跳过损伤检测，适合已干净的黑白照）
      灵敏度 options.sensitivity，锐化 options.sharpen（无 ESRGAN 时用）。
    - 默认（去水印/物体消除）：首图上取的选区套用到全部图——相同坐标仅对
      同尺寸图有意义，尺寸不同的图明确失败（提示单独处理），不做静默错位修补。
    - on_progress(done, total)：每完成一张回调一次（API job 进度用，可不给）。"""
    # 用户输入校验优先于引擎可用性：缺选区应 400，而不是没装 OpenCV 的 503
    auto_mode = bool((options or {}).get("auto"))
    if not auto_mode:
        areas = (options or {}).get("areas")
        if not isinstance(areas, list) or (not areas and not (options or {}).get("brush")):
            raise ImageToolsError(400, "请先在图上框选或涂抹水印区域")
    require_opencv()
    import numpy as np
    from PIL import Image
    if auto_mode:
        algo = str((options or {}).get("algo") or "lama").lower()
        if algo not in INPAINT_ALGOS:
            raise ImageToolsError(400, f"未知修补算法：{algo}")
        mode = str((options or {}).get("mode") or "standard").lower()
        if mode not in ("light", "standard", "color"):
            raise ImageToolsError(400, f"未知修复模式：{mode}")
        do_repair = mode != "color"
        do_color = mode in ("standard", "color")
        try:
            sensitivity = int((options or {}).get("sensitivity") or 28)
        except (TypeError, ValueError):
            sensitivity = 28
        try:
            sharpen = int((options or {}).get("sharpen") if
                          (options or {}).get("sharpen") is not None else 80)
        except (TypeError, ValueError):
            sharpen = 80
        sharpen = max(0, min(150, sharpen))
        from . import restorer
        from . import colorizer
        from . import face_restorer
        restorer_enhance = (restorer.enhance if restorer.available() else None)
        colorize_fn = (colorizer.colorize if do_color else None)
        # 人脸修复：standard / color 默认开启；light 不开（保持原色调可关）
        do_face = bool((options or {}).get("face", mode != "light"))
        face_fn = (face_restorer.enhance_faces
                   if (do_face and face_restorer.available()) else None)
        outputs, failed = [], []
        for i, (name, data) in enumerate(files):
            try:
                arr = np.array(Image.open(image_input(data)).convert("RGB"))
                if do_repair:
                    mask = restore_damage_mask(arr, sensitivity)
                    frac = float((mask > 0).mean())
                    # 无事可做：没损伤、不锐化、且不需要/不能上色时明确报错
                    if frac <= 0.0005 and sharpen <= 0 and mode != "color":
                        need_color = False
                        if colorize_fn:
                            try:
                                from . import colorizer as _cz
                                need_color = bool(_cz._is_grayish(arr))
                            except Exception:
                                need_color = False
                        if not need_color:
                            raise ImageToolsError(
                                400, "未检测到明显的划痕或污渍，这张照片不需要修复")
                    # 修补：LaMa 修损伤（无选区时跳过修补只做后续增强）
                    if frac > 0.0005:
                        _out_name, repaired = remove_watermark_one(
                            arr, mask, algo, 4, sharpen=0, enhance=None)
                        arr = np.array(Image.open(
                            io.BytesIO(repaired)).convert("RGB"))
                # 上色：灰度/棕调注入色度（ONNX 或启发式；彩色图自动跳过）
                if colorize_fn:
                    arr = colorize_fn(arr)
                # 清晰化：Real-ESRGAN 去噪细节重建；缺模型时锐化回退
                stem = os.path.splitext(os.path.basename(name))[0]
                if restorer_enhance:
                    out_arr = restorer_enhance(arr)
                else:
                    from PIL import ImageFilter
                    im = Image.fromarray(arr)
                    if sharpen > 0:
                        im = im.filter(ImageFilter.UnsharpMask(
                            radius=2, percent=int(sharpen), threshold=3))
                    out_arr = np.array(im)
                # 人脸修复：放在超分之后，避免再次被全图增强糊掉
                if face_fn:
                    try:
                        out_arr = face_fn(out_arr)
                    except Exception as e:
                        # 人脸失败不拖垮整张修复（降级只丢人脸增强），但留痕
                        log.warning("人脸修复失败 %s：%s", name, e)
                im = Image.fromarray(out_arr)
                buf = io.BytesIO()
                im.save(buf, "PNG")
                out_data = buf.getvalue()
                suffix = {"light": "restore", "standard": "restored",
                          "color": "colorized"}[mode]
                outputs.append((f"{stem}-{suffix}.png", out_data))
            except ImageToolsError as e:
                if e.status == 400 and i == 0:
                    raise
                failed.append({"name": os.path.basename(name), "error": e.message})
            except Exception as e:
                # 坏图（PIL.UnidentifiedImageError 等 OSError）/ numpy·cv2 错误
                # 只废这一张：行级收进 failed，别让一张坏图毁掉整批
                log.warning("旧照修复单张失败 %s：%s", name, e)
                failed.append({"name": os.path.basename(name),
                               "error": str(e) or "处理失败"})
            if on_progress:
                on_progress(i + 1, len(files))
        if not outputs and failed:
            raise ImageToolsError(422, f"全部失败：{failed[0]['error']}")
        return outputs, failed

    require_opencv()
    import numpy as np
    from PIL import Image
    outputs, failed = [], []
    sizes = []
    for name, data in files:
        try:
            with Image.open(image_input(data)) as im:
                sizes.append(im.size)
        except Exception as e:
            # 坏图在预扫就可能炸（UnidentifiedImageError 是 OSError 子类）：
            # 摘出去记 failed、占位 None，别让它毁掉整批的其余图
            log.warning("读取图片尺寸失败 %s：%s", name, e)
            failed.append({"name": os.path.basename(name),
                           "error": str(e) or "无法识别的图片"})
            sizes.append(None)
    if sizes and sizes[0] is None:
        # 选区坐标锚定在首图上，首图读不出来就没有坐标基准，整单没法套用
        raise ImageToolsError(422, f"首图无法识别：{failed[0]['error']}")
    (spec,), algo, radius = validate_inpaint_options(options, sizes)
    for i, (name, data) in enumerate(files):
        if sizes[i] is None:
            if on_progress:
                on_progress(i + 1, len(files))
            continue    # 预扫已记 failed
        try:
            w, h = sizes[i]
            if (w, h) != spec["size"]:
                raise ImageToolsError(
                    400, f"尺寸与首图不同（{w}×{h}），选区无法套用，请单独处理")
            arr = np.array(Image.open(image_input(data)).convert("RGB"))
            raw = build_mask(w, h, spec["rects"], spec["strokes"], options.get("brush"))
            # 误操作防御以用户原始选区为准
            frac = float((raw > 0).mean())
            if frac > INPAINT_MASK_MAX_FRACTION:
                raise ImageToolsError(
                    400, "选区超过画面 60%，疑似误操作；请缩小选区")
            # tighten=去水印场景：矩形自动收紧为笔画掩膜（shiftmap 硬前提）。
            # erase（物体消除）场景用户涂哪消哪，掩膜原样使用——Otsu 的
            # "亮笔画"假设对任意物体不成立，收紧反而会漏掉目标
            if options.get("tighten") and spec["rects"]:
                mask = tighten_rect_mask(arr, raw, spec["rects"])
            else:
                mask = raw
            _out_name, out_data = remove_watermark_one(arr, mask, algo, radius)
            stem = os.path.splitext(os.path.basename(name))[0]
            suffix = "nowm" if options.get("tighten") else "erase"
            outputs.append((f"{stem}-{suffix}.png", out_data))
        except ImageToolsError as e:
            if e.status == 400 and i == 0:
                raise  # 首图的用户输入错误直接报出去
            failed.append({"name": os.path.basename(name), "error": e.message})
        except Exception as e:
            # 坏图 / numpy·cv2 错误只废这一张（与旧照修复链同口径）
            log.warning("去水印单张失败 %s：%s", name, e)
            failed.append({"name": os.path.basename(name),
                           "error": str(e) or "处理失败"})
        if on_progress:
            on_progress(i + 1, len(files))
    if not outputs and failed:
        raise ImageToolsError(422, f"全部失败：{failed[0]['error']}")
    return outputs, failed
