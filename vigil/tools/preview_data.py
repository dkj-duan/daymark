"""有界文件预览。仅消费已通过文件管理器读取检查的输入。"""
from collections import OrderedDict
import csv
import io
import json
import os
import threading

# 使用字节预算限制解码、表格回包和图像并发占用。
TABLE_SAMPLE = 1024 * 1024
CELL_LIMIT = 2048
_IMAGE_SLOTS = threading.BoundedSemaphore(2)
_IMAGE_CACHE: OrderedDict = OrderedDict()
_IMAGE_CACHE_LOCK = threading.Lock()
_IMAGE_CACHE_MAX_BYTES = 48 * 1024 * 1024
_IMAGE_CACHE_MAX_ITEMS = 12


def text_window(full, limit, tail, decode):
    """按需 seek 文件末尾，避免读完整日志，截断时兼顾 UTF-8 和 UTF-16 边界。"""
    with open(full, "rb") as stream:
        size = os.fstat(stream.fileno()).st_size
        head = stream.read(min(8192, limit))
        if not head.startswith((b"\xff\xfe", b"\xfe\xff")) and b"\0" in head:
            raise ValueError("这是一个二进制文件，无法按文本预览")
        offset = max(0, size - limit) if tail else 0
        if offset:
            stream.seek(offset)
            raw = stream.read(limit)
        else:
            raw = head + stream.read(limit - len(head))
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        if offset:
            raw = head[:2] + raw[offset % 2:]
        if size > limit:
            raw = raw[:len(raw) // 2 * 2]
            order = "little" if head[:2] == b"\xff\xfe" else "big"
            if offset and 0xdc00 <= int.from_bytes(raw[2:4], order) <= 0xdfff:
                raw = raw[:2] + raw[4:]
            if not offset and 0xd800 <= int.from_bytes(raw[-2:], order) <= 0xdbff:
                raw = raw[:-2]
        return raw.decode("utf-16", "replace"), "utf-16", size
    if size > limit:
        # 被截断的 UTF-8 多字节字符不应导致整段被误判为 GBK。
        try:
            head.decode("utf-8-sig")
            utf8 = True
        except UnicodeDecodeError as exc:
            utf8 = exc.reason == "unexpected end of data"
        if utf8:
            sample = raw.lstrip(bytes(range(128, 192))) if offset else raw
            try:
                return sample.decode("utf-8-sig"), "utf-8", size
            except UnicodeDecodeError as exc:
                if exc.reason == "unexpected end of data":
                    return sample[:exc.start].decode("utf-8-sig"), "utf-8", size
    text, encoding = decode(raw)
    return text, encoding, size


def _records(text, row_limit, col_limit):
    keys = {}
    records = []
    for line in io.StringIO(text):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict):
            record = {"值": record}
        for key in record:
            if len(keys) < col_limit + 1:
                keys[key] = None
        records.append(record)
        if len(records) >= row_limit:
            break
    if not records:
        return
    yield list(keys)
    for record in records:
        yield [v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
               for v in (record.get(key, "") for key in keys)]


def table_sample(text, delimiter, partial, row_limit, col_limit, *, count_all=False):
    if partial:
        text = text.rpartition("\n")[0]
        if not text:
            raise ValueError("首行过长，请切换到文本预览")
    records = (_records(text, row_limit, col_limit) if delimiter is None else
               csv.reader(io.StringIO(text), delimiter=delimiter))
    rows, cols, clipped, total = [], 0, False, 0
    for cells in records:
        if len(rows) >= row_limit and not count_all:
            partial = True
            break
        total += 1
        cols = max(cols, len(cells))
        if len(rows) >= row_limit:
            continue
        clipped |= any(len(c) > CELL_LIMIT for c in cells[:col_limit])
        rows.append({"n": len(rows) + 1,
                     "cells": [c if len(c) <= CELL_LIMIT else c[:CELL_LIMIT] + "…"
                               for c in cells[:col_limit]]})
    return {"name": {None: "JSON Lines", ",": "CSV", "\t": "TSV"}.get(delimiter, "表格"),
            "cols": min(cols, col_limit), "rows": rows, "partial": partial,
            "total_rows": total, "truncated": partial or clipped or cols > col_limit or total > row_limit}


def image_preview(full):
    """TIFF/TGA 首帧、PSD 合成图、大图适配预览，始终输出静态 PNG。

    按 (abspath, mtime_ns, size) 做有界内存缓存：来回翻图时二次打开 <1ms。"""
    size = os.path.getsize(full)
    if size > 128 * 1024 * 1024:
        raise ValueError("图片超过 128 MB，请使用原程序查看")
    st = os.stat(full)
    key = (os.path.abspath(full), st.st_mtime_ns, size)
    with _IMAGE_CACHE_LOCK:
        hit = _IMAGE_CACHE.get(key)
        if hit is not None:
            _IMAGE_CACHE.move_to_end(key)
            return hit
    from PIL import Image, ImageOps
    from . import preview_extra
    ext = os.path.splitext(full)[1].lower()
    if ext in preview_extra.HEIF_IMAGE_EXTS:
        if not preview_extra.ensure_heif_registered():
            raise ValueError("HEIC/HEIF 预览需要安装 pillow-heif：pip install pillow-heif")
    if not _IMAGE_SLOTS.acquire(timeout=2):
        raise ValueError("图片处理较忙，请稍后刷新")
    try:
        if ext in preview_extra.RAW_IMAGE_EXTS:
            raw_jpg = preview_extra.extract_raw_jpeg_bytes(full)
            im_ctx = Image.open(io.BytesIO(raw_jpg))
        elif ext in preview_extra.HEIF_IMAGE_EXTS:
            im_ctx = Image.open(full)
        else:
            im_ctx = Image.open(full, formats=("TIFF", "PSD", "TGA", "JPEG", "PNG", "BMP", "WEBP", "ICO", "GIF"))
        with im_ctx as im:
            if im.width * im.height > 40000000:
                raise ValueError("图片超过 4000 万像素，请使用原程序查看")
            im.thumbnail((2560, 2560), Image.Resampling.BILINEAR)
            frame = ImageOps.exif_transpose(im)
            with io.BytesIO() as out:
                frame.convert("RGBA" if "A" in frame.getbands() or "transparency" in frame.info else "RGB").save(
                    out, "PNG", compress_level=1)
                data = out.getvalue()
        if len(data) <= _IMAGE_CACHE_MAX_BYTES // 2:
            with _IMAGE_CACHE_LOCK:
                _IMAGE_CACHE[key] = data
                _IMAGE_CACHE.move_to_end(key)
                total = sum(len(v) for v in _IMAGE_CACHE.values())
                while len(_IMAGE_CACHE) > _IMAGE_CACHE_MAX_ITEMS or total > _IMAGE_CACHE_MAX_BYTES:
                    _, old = _IMAGE_CACHE.popitem(last=False)
                    total -= len(old)
        return data
    finally:
        _IMAGE_SLOTS.release()
