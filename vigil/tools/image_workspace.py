"""Disk-backed image recipes. Only derived previews may be evicted independently."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import logging
import math
from itertools import chain
import os
from pathlib import Path
import re
import shutil
import threading
import time
import uuid
import warnings

from ..settings_contract import DEFAULTS
from . import image_tools as im

TTL = 24 * 3600
ORPHAN_PART_TTL = 60

CAPACITY = DEFAULTS["images"]["draft_limit_gib"] * 1024**3
UPLOAD_LIMIT = 128 * 1024**2
PREVIEW_EDGE = 1920
THUMB_EDGE = 224
MAX_PIXELS = 90_000_000
_KEY = re.compile(r"[0-9a-f]{32,64}")
_LOCK = threading.RLock()
_PREVIEW_SLOTS = threading.BoundedSemaphore(2)
_THUMB_SLOTS = threading.BoundedSemaphore(2)
_PREVIEW_LOCKS = tuple(threading.Lock() for _ in range(64))
_ACTIVE = {}
_RESERVED = {}
_CAPACITIES = {}
_USAGE = {}
log = logging.getLogger(__name__)


def _key(value):
    if not isinstance(value, str) or not _KEY.fullmatch(value):
        raise im.ImageToolsError(400, "图片草稿引用无效")
    return value


def _remove(path):
    try:
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink(missing_ok=True)
    except OSError:
        log.debug("无法回收临时图片文件 %s", path, exc_info=True)


def configure(root, limit_gib):
    root = Path(root).resolve()
    with _LOCK:
        _CAPACITIES[root] = limit_gib * 1024**3
    return root


def _has_room(root, needed, *, include_workspaces=True):
    allowance = _CAPACITIES.get(root, CAPACITY)
    if root in _USAGE and _USAGE[root] + _RESERVED.get(root, 0) + needed <= allowance:
        return True
    return _collect(root, needed, include_workspaces=include_workspaces)


def _collect(root, needed=0, *, include_workspaces=True):
    now = time.time()
    sessions, proxies = [], []
    reserved = _RESERVED.get(root, 0)
    used = reserved
    allowance = _CAPACITIES.get(root, CAPACITY)
    for folder in root.iterdir() if root.exists() else ():
        if not folder.is_dir() or not _KEY.fullmatch(folder.name):
            continue
        stamp = folder.stat().st_mtime
        active = folder in _ACTIVE
        if not active and now - stamp >= TTL:
            _remove(folder)
            if not folder.exists():
                continue
        total = 0
        for path in folder.iterdir():
            if not path.is_file():
                continue
            stat = path.stat()
            if path.suffix == ".part":
                if not active and now - stat.st_mtime >= ORPHAN_PART_TTL:
                    _remove(path)
                continue
            total += stat.st_size
            if path.name.startswith(("preview-", "thumb-")) and not active:
                proxies.append((stat.st_mtime, path, stat.st_size))
        used += total
        if not active and now - stamp > 10 * 60:
            sessions.append((stamp, folder, total))
    # Remove derived images first. Referenced recipes can regenerate them.
    for _, path, size in sorted(proxies):
        if used + needed <= allowance:
            break
        _remove(path)
        if not path.exists():
            used -= size
    if include_workspaces:
        for _, folder, _ in sorted(sessions):
            if used + needed <= allowance:
                break
            remaining = sum(p.stat().st_size for p in folder.iterdir() if p.is_file() and p.suffix != ".part")
            _remove(folder)
            if not folder.exists():
                used -= remaining
    _USAGE[root] = used - reserved
    return used + needed <= allowance


@contextmanager
def workspace(root, session, *, create=False):
    root = Path(root).resolve()
    folder = root / _key(session)
    with _LOCK:
        if not folder.is_dir() or (folder not in _ACTIVE and time.time() - folder.stat().st_mtime >= TTL):
            if not create:
                raise im.ImageToolsError(410, "图片草稿已过期或被回收，请重新导入")
            _remove(folder)
            folder.mkdir(parents=True, exist_ok=True)
        _ACTIVE[folder] = _ACTIVE.get(folder, 0) + 1
        os.utime(folder, None)
    try:
        yield folder
    finally:
        with _LOCK:
            count = _ACTIVE[folder] - 1
            if count:
                _ACTIVE[folder] = count
            else:
                del _ACTIVE[folder]
            os.utime(folder, None)


def cleanup(root):
    with _LOCK:
        _collect(Path(root).resolve())


def discard(root, session):
    folder = Path(root).resolve() / _key(session)
    with _LOCK:
        if folder in _ACTIVE:
            raise im.ImageToolsError(409, "请等待图片任务结束后再清空草稿")
        _remove(folder)
        if folder.exists():
            raise im.ImageToolsError(409, "图片草稿正在使用，请稍后重试")
        _USAGE.pop(folder.parent, None)


def _publish(path, writer, *, reserve=0, budgeted=False, reuse_existing=False):
    part = path.parent / f"{uuid.uuid4().hex}.part"
    root = path.parent.parent
    reserved = 0

    def extend(amount):
        nonlocal reserved
        with _LOCK:
            if not _has_room(root, amount):
                raise im.ImageToolsError(507, "图片草稿空间已满，请清空不用的草稿")
            reserved += amount
            _RESERVED[root] = _RESERVED.get(root, 0) + amount

    if reserve:
        extend(reserve)
    try:
        if budgeted:
            writer(part, extend)
        else:
            writer(part)
        with _LOCK:
            if reuse_existing and path.is_file():
                return
            size = part.stat().st_size
            needed = max(0, size - reserved)
            if not _has_room(root, needed, include_workspaces=not path.name.startswith(("preview-", "thumb-"))):
                # Derived images in this workspace can be recreated from their recipes.
                candidates = (*path.parent.glob("preview-*.png"), *path.parent.glob("thumb-*.png"))
                for old in sorted(candidates, key=lambda p: p.stat().st_mtime):
                    _remove(old)
                    if _collect(root, needed, include_workspaces=False):
                        break
                else:
                    raise im.ImageToolsError(507, "图片草稿空间已满，请清空不用的草稿")
            old_size = path.stat().st_size if path.exists() else 0
            try:
                os.replace(part, path)
            except PermissionError:
                if not reuse_existing or not path.is_file():
                    raise
                # A concurrent publisher filled this immutable cache entry.
                return
            _USAGE[root] += size - old_size
    finally:
        with _LOCK:
            _remove(part)
            if reserved:
                _RESERVED[root] -= reserved
                if not _RESERVED[root]:
                    del _RESERVED[root]


def _node(folder, key):
    try:
        return json.loads((folder / f"{_key(key)}.json").read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise im.ImageToolsError(404, "图片版本不存在或已过期") from exc


def _put(folder, key, node):
    raw = json.dumps(node, ensure_ascii=False, sort_keys=True, allow_nan=False)
    _publish(folder / f"{key}.json", lambda path: path.write_text(raw, encoding="utf-8"), reuse_existing=True)


def _inspect(path):
    from PIL import Image
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(path) as image:
                if image.format not in {"JPEG", "PNG", "WEBP", "GIF", "BMP", "TIFF", "ICO", "AVIF", "MPO"}:
                    raise im.ImageToolsError(422, "不支持的图片格式")
                _size_guard(image.size)
                return image.size, image.format
    except (OSError, Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
        raise im.ImageToolsError(422, "图片无法识别或尺寸过大") from exc


def _size_guard(size):
    if min(size) < 1 or max(size) > 65535 or math.prod(size) > MAX_PIXELS:
        raise im.ImageToolsError(422, "图片尺寸超过处理上限")


def _signature(path):
    try:
        stat = path.stat()
    except OSError as exc:
        raise im.ImageToolsError(409, "原图已移动或删除，请重新导入") from exc
    return [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino]


def _name(name):
    return (re.split(r"[/\\]", str(name or "image"))[-1] or "image")[:240]


def _register(folder, key, path, name, *, source=False, original_bytes=None):
    signature = _signature(path)
    size, fmt = _inspect(path)
    node = {"name": _name(name), "width": size[0], "height": size[1], "format": fmt,
            "size": signature[0], "path": str(path) if source else path.name}
    if source:
        node["signature"] = signature
    node["originalBytes"] = signature[0] if original_bytes is None else original_bytes
    _put(folder, key, node)
    return describe(folder, key, node)


def register_path(folder, path):
    path = Path(path)
    return _register(folder, uuid.uuid4().hex, path, path.name, source=True)


def upload(folder, name, stream, length):
    if not 0 < length <= UPLOAD_LIMIT:
        raise im.ImageToolsError(413, "图片导入上限为 128 MB")
    key = uuid.uuid4().hex
    path = folder / f"{key}.source"

    def write(part):
        left = length
        with part.open("wb") as out:
            while left:
                chunk = stream.read(min(left, 1024**2))
                if not chunk:
                    raise im.ImageToolsError(400, "图片上传中断")
                out.write(chunk)
                left -= len(chunk)
        _inspect(part)

    _publish(path, write, reserve=length)
    try:
        return _register(folder, key, path, name)
    except Exception:
        _remove(path)
        raise


def describe(folder, key, node=None):
    node = node or _node(folder, key)
    base = f"/api/images/draft-file?session={folder.name}&ref={key}"
    animated = ("path" in node and node["format"] == "GIF"
                and max(node["width"], node["height"]) <= PREVIEW_EDGE and node["size"] <= 32 * 1024**2)
    return {"ref": key, **{field: node[field] for field in ("name", "width", "height", "size")},
            "url": f"{base}&kind=animation" if animated else base, "thumbUrl": f"{base}&kind=thumb"}


def _source(folder, node):
    if "signature" not in node:
        return folder / node["path"]
    path = Path(node["path"])
    if _signature(path) != node["signature"]:
        raise im.ImageToolsError(409, "原图已被修改，请重新导入")
    return path


def _load_proxy(path, edge=PREVIEW_EDGE):
    from PIL import Image
    with Image.open(path) as image:
        image.draft(image.mode, (edge, edge))
        image.thumbnail((edge, edge), Image.Resampling.LANCZOS, reducing_gap=2)
        return image.copy()


def _resize_box(size, cfg):
    return im.resize_size(size, cfg)


def _rotated_size(size, angle):
    w, h = size
    radians = math.radians(float(angle) % 360)
    sine, cosine = round(math.sin(radians), 15), round(math.cos(radians), 15)
    # Pillow expands about the center and rounds both bounds separately.
    rw, rh = abs(w * cosine) + abs(h * sine), abs(w * sine) + abs(h * cosine)
    if cosine == 0:
        return h, w
    if sine != 0:
        return (math.ceil((w + rw) / 2) - math.floor((w - rw) / 2),
                math.ceil((h + rh) / 2) - math.floor((h - rh) / 2))
    return w, h


def _preview_options(options, size, proxy, folder, edge):
    """Map pixel-based parameters from the logical input to proxy coordinates."""
    options = _options(folder, options)
    sx, sy = proxy.width / size[0], proxy.height / size[1]
    logical_size = size
    if crop := options.get("crop"):
        logical_size = (crop["w"], crop["h"])
        x = min(proxy.width - 1, round(crop["x"] * sx))
        y = min(proxy.height - 1, round(crop["y"] * sy))
        crop.update(x=x, y=y, w=max(1, round((crop["x"] + crop["w"]) * sx) - x),
                    h=max(1, round((crop["y"] + crop["h"]) * sy) - y))
    if angle := options.get("rotate"):
        logical_size = _rotated_size(logical_size, angle)
    if cfg := options.get("resize"):
        width, height = _resize_box(logical_size, cfg)
        target_longest = min(edge, max(1, max(width, height)))
        options["resize"] = {"mode": "longest", "value": target_longest, "no_upscale": False}
        if max(width, height) > 0:
            sx = sy = target_longest / max(width, height)
    if pad := options.get("pad"):
        margins = pad["margins"]
        virtual_w = proxy.width + (margins["left"] + margins["right"]) * sx
        virtual_h = proxy.height + (margins["top"] + margins["bottom"]) * sy
        cap = min(1, edge / max(virtual_w, virtual_h))
        if cap < 1:
            proxy.thumbnail((max(1, int(proxy.width * cap)), max(1, int(proxy.height * cap))))
        for side in margins:
            margins[side] = round(margins[side] * (sx if side in ("left", "right") else sy) * cap)
    if cfg := options.get("rounded"):
        cfg["radius"] = round(cfg["radius"] * min(sx, sy))
    if cfg := options.get("adjust"):
        if "blur" in cfg:
            cfg["blur"] *= min(sx, sy)
    if cfg := options.get("watermark"):
        for mark in (cfg.get("text") or {}, cfg.get("image") or {}):
            if "x" in mark:
                mark["x"] = round(mark["x"] * sx)
            if "y" in mark:
                mark["y"] = round(mark["y"] * sy)
            if "font_size" in mark:
                mark["font_size"] = max(1, round(mark["font_size"] * min(sx, sy)))
            if "scale_self" in mark:
                mark["preview_scale"] = min(sx, sy)
    return options


def _options(folder, options):
    options = json.loads(json.dumps(options))
    mark = (options.get("watermark") or {}).get("image") or {}
    if mark.get("data") or mark.get("path"):
        raise im.ImageToolsError(400, "请先导入水印图片")
    if mark.get("ref"):
        asset = _node(folder, mark["ref"])
        if "path" not in asset:
            raise im.ImageToolsError(400, "请重新导入水印图片")
        mark["path"] = _source(folder, asset)
    return options


def _chain(folder, key):
    chain = []
    while True:
        node = _node(folder, key)
        chain.append((key, node))
        if "parent" not in node:
            return reversed(chain)
        key = node["parent"]


def preview(folder, key, thumb=False):
    path = folder / f"{'thumb' if thumb else 'preview'}-{_key(key)}.png"
    lock = _PREVIEW_LOCKS[hash(path) % len(_PREVIEW_LOCKS)]
    with lock:
        with _LOCK:
            if path.is_file():
                os.utime(path, None)
                return path
        with (_THUMB_SLOTS if thumb else _PREVIEW_SLOTS):
            if thumb:
                try:
                    pixels = _load_proxy(folder / f"preview-{key}.png", THUMB_EDGE)
                except FileNotFoundError:
                    pixels = _render_preview(folder, key, THUMB_EDGE)
            else:
                pixels = _render_preview(folder, key)
            _publish_preview(path, pixels)
        return path


def _publish_preview(path, pixels):
    _publish(path, lambda part: im._save_image(pixels, "png", 85, fast=True, destination=part),
             reuse_existing=True)


def _render_preview(folder, key, edge=PREVIEW_EDGE):
    from PIL import Image
    pending = []
    while True:
        node = _node(folder, key)
        cached = folder / f"{'thumb' if edge == THUMB_EDGE else 'preview'}-{key}.png"
        try:
            pixels = _load_proxy(cached, edge)
            break
        except FileNotFoundError:
            if "path" in node:
                pixels = _load_proxy(_source(folder, node), edge)
                break
        pending.append(node)
        key = node["parent"]
    parent = node
    for node in reversed(pending):
        size = parent["width"], parent["height"]
        opts = _preview_options(node["options"], size, pixels, folder, edge)
        pixels, fmt, quality, _ = im.transform_image(pixels, opts, parent["format"], copy=False)
        pixels.thumbnail((edge, edge), Image.Resampling.LANCZOS)
        if fmt in ("jpeg", "webp") and opts.get("format") not in (None, "keep"):
            pixels = im._open_image(im._save_image(pixels, fmt, quality, fast=True))
        elif fmt == "jpeg" and pixels.mode != "RGB":
            pixels = im.jpeg_pixels(pixels)
        parent = node
    return pixels


def _logical_size(size, options):
    w, h = size
    if cfg := options.get("crop"):
        x, y, cw, ch = (cfg[k] for k in ("x", "y", "w", "h"))
        if min(x, y) < 0 or min(cw, ch) < 1 or x + cw > w or y + ch > h:
            raise im.ImageToolsError(400, "裁剪区域超出图片范围")
        w, h = cw, ch
    if angle := options.get("rotate"):
        w, h = _rotated_size((w, h), angle)
    w, h = _resize_box((w, h), options.get("resize") or {})
    _size_guard((w, h))
    if cfg := options.get("pad"):
        margins = cfg.get("margins")
        if not isinstance(margins, dict):
            raise im.ImageToolsError(400, "请提供补边边距")
        margins = {side: int(margins.get(side) or 0) for side in ("left", "right", "top", "bottom")}
        if min(margins.values()) < 0:
            raise im.ImageToolsError(400, "边距不能为负")
        cfg["margins"] = margins
        w += margins["left"] + margins["right"]
        h += margins["top"] + margins["bottom"]
    _size_guard((w, h))
    return w, h


def edit(folder, parent_key, options, basis=None, *, eager_preview=True):
    parent = _node(folder, parent_key)
    options = json.loads(json.dumps(options, allow_nan=False))
    for field in ("crop", "resize", "adjust", "pad", "rounded", "watermark"):
        if options.get(field) and not isinstance(options[field], dict):
            raise im.ImageToolsError(400, "图片处理参数无效")
    if cfg := options.get("crop"):
        cfg.update({key: int(cfg.get(key, 0)) for key in ("x", "y", "w", "h")})
        if basis and tuple(basis) != (parent["width"], parent["height"]):
            # Multi-selection maps the focused crop proportionally to each image.
            x, y, w, h = (cfg[k] for k in ("x", "y", "w", "h"))
            sx, sy = parent["width"] / basis[0], parent["height"] / basis[1]
            nx, ny = round(x * sx), round(y * sy)
            cfg.update(x=nx, y=ny, w=max(1, round((x + w) * sx) - nx),
                       h=max(1, round((y + h) * sy) - ny))
    if basis and (basis[0], basis[1]) != (parent["width"], parent["height"]):
        cfg = options.get("watermark") or {}
        for mark in (cfg.get("text") or {}, cfg.get("image") or {}):
            if "x" in mark:
                mark["x"] = round(mark["x"] * parent["width"] / basis[0])
            if "y" in mark:
                mark["y"] = round(mark["y"] * parent["height"] / basis[1])
    w, h = _logical_size((parent["width"], parent["height"]), options)
    fmt = im._target_format(None, options.get("format") or "keep", parent["format"])
    if (options.get("rounded") or {}).get("radius") and fmt == "jpeg":
        fmt = "png"
    key = hashlib.sha256(json.dumps([parent_key, options], sort_keys=True).encode()).hexdigest()
    node = {"parent": parent_key, "options": options, "width": w, "height": h,
            "format": fmt.upper(), "name": im.safe_output_name(parent["name"], fmt), "size": 0}
    node["originalBytes"] = parent["originalBytes"] if "originalBytes" in parent else original_size(folder, parent_key)
    if not (folder / f"{key}.json").exists():
        _put(folder, key, node)
    if eager_preview:
        preview(folder, key)
    return describe(folder, key, node)


@contextmanager
def scratch_file(folder):
    import tempfile
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as handle:
        path = Path(handle.name)
    try:
        yield path
    finally:
        _remove(path)


@contextmanager
def full_source(folder, key, extra_options=None):
    """Apply the recipe to full-resolution pixels and encode the final version once."""
    steps = iter(_chain(folder, key))
    _, first = next(steps)
    source = _source(folder, first)
    if extra_options:
        steps = chain(steps, [(None, {"options": extra_options})])
    step = next(steps, None)
    if step is None:
        yield source
        return
    with scratch_file(folder) as output:
        pixels = im._open_image(source)
        fmt = pixels.format
        quality = 85
        try:
            while step is not None:
                _, node = step
                options = _options(folder, node["options"])
                previous = pixels
                pixels, fmt, _, exif = im.transform_image(pixels, options, fmt, copy=False)
                if pixels is not previous:
                    previous.close()
                if "quality" in options:
                    try:
                        quality = int(options["quality"])
                    except (ValueError, TypeError):
                        quality = 85
                # Carry the metadata policy and opaque JPEG canvas into later steps.
                pixels.info["exif"] = exif
                if fmt == "jpeg" and pixels.mode != "RGB":
                    previous = pixels
                    pixels = im.jpeg_pixels(previous)
                    pixels.info["exif"] = exif
                    previous.close()
                step = next(steps, None)
            im._save_image(pixels, fmt, quality, exif=exif, destination=output)
        finally:
            pixels.close()
        yield output


def original_size(folder, key):
    node = _node(folder, key)
    if "originalBytes" in node:
        return node["originalBytes"]
    _, original = next(iter(_chain(folder, key)))
    return original.get("originalBytes", original["size"])


def checkpoint(folder, name, data, *, original_bytes=None):
    key = uuid.uuid4().hex
    path = folder / f"{key}.source"
    _publish(path, lambda part: part.write_bytes(data), reserve=len(data))
    try:
        return _register(folder, key, path, name, original_bytes=original_bytes)
    except Exception:
        _remove(path)
        raise
