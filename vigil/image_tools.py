"""批量图片处理管线：缩放 / 转格式 / 压缩 / 去 EXIF / 水印（可选 Pillow）。"""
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
    x, y = _position_xy(str(wm.get("position") or "bottom-right"),
                        im.width, im.height, tw, th)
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
    x, y = _position_xy(str(wm.get("position") or "bottom-right"),
                        im.width, im.height, mark.width, mark.height)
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


def process_one(data: bytes, name: str, options: dict) -> tuple[str, bytes]:
    """处理单张图，返回 (输出文件名, 字节)。"""
    from PIL import Image
    options = options or {}
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
    except Exception as e:
        raise ImageToolsError(422, "无法识别的图片") from e
    # GIF first frame only
    if getattr(im, "format", None) == "GIF":
        im.seek(0)
    original_format = im.format
    # 默认 strip_exif=True：copy() 只留像素，不带元数据；关闭时再挂回原 EXIF
    strip_exif = options.get("strip_exif", True)
    if strip_exif is None:
        strip_exif = True
    exif = b""
    if not strip_exif:
        raw_exif = (im.info or {}).get("exif") or b""
        if isinstance(raw_exif, bytes):
            exif = raw_exif
    pixels = im.copy()
    pixels = _resize(pixels, options.get("resize") or {})
    pixels = _apply_watermark(pixels, options.get("watermark") or {})
    fmt = _target_format(pixels, str(options.get("format") or "keep"), original_format)
    quality = options.get("quality", 85)
    try:
        quality = int(quality)
    except (TypeError, ValueError):
        quality = 85
    quality = max(1, min(100, quality))
    out_bytes = _save_image(pixels, fmt, quality, exif=exif)
    return safe_output_name(name, fmt), out_bytes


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


def process_batch(files: list[tuple[str, bytes]], options: dict) -> tuple[list[tuple[str, bytes]], list[dict]]:
    outs: list[tuple[str, bytes]] = []
    failed: list[dict] = []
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
            failed.append({"name": name, "error": e.message})
        except Exception as e:
            failed.append({"name": name, "error": str(e) or "处理失败"})
    if files and not outs and failed:
        raise ImageToolsError(422, f"全部 {len(failed)} 张图片处理失败：{failed[0]['error']}")
    return outs, failed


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
