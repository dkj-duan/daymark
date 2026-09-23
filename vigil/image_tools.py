"""批量图片处理管线：缩放 / 转格式 / 压缩 / 去 EXIF / 水印 / 裁剪旋转等（可选 Pillow）。"""
from __future__ import annotations

import base64
import io
import os
import re
import zipfile
from datetime import date

MAX_FILES = 50
MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_TOTAL_BYTES = 200 * 1024 * 1024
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
    if len(data) > MAX_FILE_BYTES:
        raise ImageToolsError(400, "单张图片超过 20MB 限制")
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
    if not raw:
        return im
    data = decode_base64_image(raw)
    try:
        mark = Image.open(io.BytesIO(data))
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
    if image.get("data"):
        im = _apply_image_watermark(im, image)
    return im


def _resize(im, resize_cfg: dict):
    if not resize_cfg:
        return im
    mode = str(resize_cfg.get("mode") or "longest")
    try:
        value = float(resize_cfg.get("value") or 0)
    except (TypeError, ValueError):
        value = 0
    if value <= 0:
        return im
    no_upscale = bool(resize_cfg.get("no_upscale", True))
    from PIL import Image
    w, h = im.size
    if mode == "percent":
        factor = value / 100.0
        if factor <= 0:
            return im
        if no_upscale and factor > 1:
            return im
        nw, nh = max(1, int(w * factor)), max(1, int(h * factor))
    else:
        longest = max(w, h)
        if longest == 0:
            return im
        if no_upscale and value >= longest:
            return im
        factor = value / float(longest)
        nw, nh = max(1, int(round(w * factor))), max(1, int(round(h * factor)))
    if nw == w and nh == h:
        return im
    return im.resize((nw, nh), Image.LANCZOS)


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


def _save_image(im, fmt: str, quality: int, exif: bytes = b"") -> bytes:
    from PIL import Image
    buf = io.BytesIO()
    quality = max(1, min(100, int(quality or 85)))
    exif = exif or b""
    if fmt == "jpeg":
        if im.mode in ("RGBA", "LA", "P"):
            background = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            background.paste(rgba, mask=rgba.split()[-1])
            out = background
        else:
            out = im.convert("RGB")
        out.save(buf, format="JPEG", quality=quality, optimize=True, exif=exif)
    elif fmt == "webp":
        out = im if im.mode in ("RGB", "RGBA") else im.convert("RGBA")
        out.save(buf, format="WEBP", quality=quality, method=4, exif=exif)
    else:  # png
        out = im if im.mode in ("RGB", "RGBA", "L", "P") else im.convert("RGBA")
        # PNG 的 exif 参数需 Pillow ≥ 8；失败时不带元数据写出
        try:
            out.save(buf, format="PNG", optimize=True, exif=exif)
        except TypeError:
            out.save(buf, format="PNG", optimize=True)
    data = buf.getvalue()
    if not data:
        raise ImageToolsError(500, "图片编码失败")
    return data


def _open_image(data: bytes):
    from PIL import Image
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as e:
        raise ImageToolsError(422, "无法识别的图片") from e
    if getattr(im, "format", None) == "GIF":
        im.seek(0)
    return im


def process_one(data: bytes, name: str, options: dict) -> tuple[str, bytes]:
    """处理单张图，返回 (输出文件名, 字节)。"""
    from PIL import Image  # noqa: F401
    options = options or {}
    im = _open_image(data)
    original_format = im.format
    # 默认 strip_exif=True：copy() 只留像素；关闭时挂回原 EXIF
    strip_exif = options.get("strip_exif", True)
    if strip_exif is None:
        strip_exif = True
    exif = b""
    if not strip_exif:
        raw_exif = (im.info or {}).get("exif") or b""
        if isinstance(raw_exif, bytes):
            exif = raw_exif
    pixels = im.copy()
    pixels = _apply_crop(pixels, options.get("crop") or {})
    if options.get("rotate") is not None and options.get("rotate") != "":
        pixels = _apply_rotate(pixels, options.get("rotate"))
    if options.get("flip"):
        pixels = _apply_flip(pixels, options.get("flip"))
    pixels = _resize(pixels, options.get("resize") or {})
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
    out_bytes = _save_image(pixels, fmt, quality, exif=exif)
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


def _merge_images(ims: list, meta: dict) -> tuple[str, bytes]:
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
        buf = io.BytesIO()
        pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:])
        return "merged.pdf", buf.getvalue()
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
        buf = io.BytesIO()
        frames[0].save(
            buf, format="GIF", save_all=True, append_images=frames[1:],
            duration=meta["delay_ms"], loop=0, disposal=2,
        )
        return "merged.gif", buf.getvalue()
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
    out_bytes = _save_image(canvas, out_fmt, meta["quality"])
    ext = {"jpeg": "jpg", "webp": "webp"}.get(out_fmt, "png")
    return f"merged.{ext}", out_bytes


def process_batch(files: list[tuple[str, bytes]], options: dict) -> tuple[list[tuple[str, bytes]], list[dict]]:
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
            out_name, out_bytes = _merge_images(good, meta)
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


def validate_request(body: dict) -> tuple[list, dict, str, str]:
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
            float(options.get("rotate"))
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
    if delivery not in ("zip", "folder"):
        raise ImageToolsError(400, "交付方式必须是 zip 或 folder")
    target_dir = str(body.get("target_dir") or "").strip().strip('"')
    if delivery == "folder":
        if not target_dir or not os.path.isdir(target_dir):
            raise ImageToolsError(400, "目标文件夹不存在，请重新选择")
    total = 0
    decoded = []
    for i, item in enumerate(files):
        if not isinstance(item, dict):
            raise ImageToolsError(400, "图片列表格式无效")
        name = str(item.get("name") or f"image-{i + 1}")
        data = decode_base64_image(item.get("data") or "")
        total += len(data)
        if total > MAX_TOTAL_BYTES:
            raise ImageToolsError(400, f"单次总大小不能超过 {MAX_TOTAL_BYTES // (1024 * 1024)}MB")
        decoded.append((name, data))
    return decoded, options, delivery, target_dir


def validate_watermark_image(options: dict) -> None:
    """请求级校验水印图，避免因水印损坏把整批打成 422。"""
    wm = options.get("watermark") or {}
    if not wm.get("enabled"):
        return
    img = wm.get("image") or {}
    if not img.get("data"):
        return
    from PIL import Image
    data = decode_base64_image(img.get("data") or "")
    try:
        mark = Image.open(io.BytesIO(data))
        mark.load()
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
    day = date.today().isoformat()
    sub = f"daymark-images-{day}"
    dest = os.path.join(target_dir, sub)
    # avoid clobber: if exists, append counter
    base_dest = dest
    n = 2
    while os.path.isdir(dest):
        dest = f"{base_dest}-{n}"
        n += 1
    try:
        os.makedirs(dest, exist_ok=True)
        total = 0
        for name, data in outputs:
            path = os.path.join(dest, name)
            # re-sanitize against join tricks
            if os.path.dirname(os.path.abspath(path)) != os.path.abspath(dest):
                raise ImageToolsError(400, "非法输出文件名")
            with open(path, "wb") as f:
                f.write(data)
            total += len(data)
    except ImageToolsError:
        raise
    except OSError as e:
        raise ImageToolsError(500, f"写入失败：{e.strerror or e}") from e
    return dest, total


def run(body: dict) -> dict:
    """入口：校验 → 处理 → 交付。返回 API JSON 可序列化 dict。"""
    # 先做与 Pillow 无关的请求校验（空列表等应 400 而非 503）
    files, options, delivery, target_dir = validate_request(body)
    require_pillow()
    validate_watermark_image(options)
    outputs, failed = process_batch(files, options)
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
