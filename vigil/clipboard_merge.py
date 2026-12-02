"""剪贴板多选合并，复用系统写入和笔记附件。仅图片拼图需要可选 Pillow。"""
from __future__ import annotations

import base64
import html
import io
import logging
import os
from contextlib import ExitStack

from . import clipboard, notes

log = logging.getLogger("vigil.clipboard")
MAX_ITEMS = 30
MAX_BYTES = 64 * 1024 * 1024
MAX_PIXELS = 24_000_000


def load_items(storage, ids):
    if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_ITEMS:
        raise ValueError(f"请选择 1 至 {MAX_ITEMS} 条记录")
    if any(type(cid) is not int or not 0 < cid < 2**63 for cid in ids):
        raise ValueError("无效的剪贴板记录")
    items = [storage.get_clipboard_item(cid) for cid in dict.fromkeys(ids)]
    if any(item is None for item in items):
        raise ValueError("有记录已被清理，请刷新后重选")
    return items


def read_parts(storage, items):
    parts = []
    total = 0
    for item in items:
        paths = None if item["kind"] == "text" else clipboard._path_payload(item)
        if paths is not None:
            part = ("files", paths)
            size = sum(len(path.encode("utf-8")) for path in paths)
        elif item["kind"] == "text":
            part = ("text", item["content"])
            size = len(item["content"].encode("utf-8"))
        elif item["kind"] == "image":
            path = clipboard.clipboard_file_abspath(storage, item["file"])
            if not path:
                raise ValueError("图片原件已不存在")
            try:
                with open(path, "rb") as stream:
                    image = stream.read(MAX_BYTES - total + 1)
            except OSError as exc:
                log.warning("读取合并剪贴板图片失败", exc_info=True)
                raise ValueError("图片原件无法读取") from exc
            if not image.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("剪贴板图片无效")
            part, size = ("image", image), len(image)
        else:
            raise ValueError("有条目不支持合并")
        total += size
        if total > MAX_BYTES:
            raise ValueError("合并内容超过 64 MB，请减少选择")
        parts.append(part)
    return parts


def _join_images(parts):
    try:
        from PIL import Image
    except ImportError as exc:
        log.info("多图合并缺少 Pillow")
        raise ValueError("合并多张图片需要安装 Pillow") from exc
    try:
        with ExitStack() as stack:
            images = [stack.enter_context(Image.open(io.BytesIO(part))) for _, part in parts]
            width = max(image.width for image in images)
            height = sum(image.height for image in images)
            if width * height > MAX_PIXELS:
                raise ValueError("合并图片尺寸过大，请减少选择")
            combined = Image.new("RGBA", (width, height))
            y = 0
            for image in images:
                with image.convert("RGBA") as layer:
                    combined.paste(layer, (0, y))
                y += image.height
            return combined
    except (OSError, Image.DecompressionBombError) as exc:
        log.warning("合并剪贴板图片失败", exc_info=True)
        raise ValueError("有图片无法解码或尺寸过大") from exc


def plain_part(kind, content):
    if kind == "files":
        return "\n".join(content)
    return "（图片）" if kind == "image" else content


def _html_bytes(fragment):
    template = "Version:1.0\r\nStartHTML:{:010d}\r\nEndHTML:{:010d}\r\nStartFragment:{:010d}\r\nEndFragment:{:010d}\r\n"
    opening = b"<html><body><!--StartFragment-->"
    closing = b"<!--EndFragment--></body></html>"
    content = fragment.encode("utf-8")
    start_html = len(template.format(0, 0, 0, 0))
    start_fragment = start_html + len(opening)
    end_fragment = start_fragment + len(content)
    header = template.format(start_html, end_fragment + len(closing), start_fragment, end_fragment)
    return header.encode("ascii") + opening + content + closing + b"\0"


def _rich_parts(parts):
    output = []
    for kind, part in parts:
        if kind == "image":
            encoded = base64.b64encode(part).decode("ascii")
            output.append(f'<p><img src="data:image/png;base64,{encoded}" alt="剪贴板图片"></p>')
        else:
            output.append('<p style="white-space:pre-wrap">' + html.escape(plain_part(kind, part)) + "</p>")
    return _html_bytes("".join(output))


def paste_items(storage, ids):
    items = load_items(storage, ids)
    if os.name != "nt":
        raise ValueError("系统剪贴板写入需要 Windows")
    parts = read_parts(storage, items)
    kinds = {kind for kind, _ in parts}
    if kinds == {"files"}:
        paths = list(dict.fromkeys(path for _, group in parts for path in group))
        return clipboard._put_formats((clipboard.CF_HDROP, clipboard.hdrop_bytes(paths)))
    if kinds == {"image"}:
        if len(parts) == 1:
            return clipboard.write_to_clipboard(items[0], clipboard.data_dir_of(storage))
        with _join_images(parts) as combined:
            return clipboard.write_image(combined)
    text = "\n\n".join(plain_part(kind, part) for kind, part in parts)
    formats = [(clipboard.CF_UNICODETEXT, text.encode("utf-16-le") + b"\0\0")]
    if "image" in kinds:
        rich = clipboard._win()[0].RegisterClipboardFormatW("HTML Format")
        if not rich:
            raise ValueError("无法准备富文本剪贴板，请分开粘贴图片和文字")
        return clipboard._put_formats((rich, _rich_parts(parts)), *formats, required=rich)
    return clipboard._put_formats(*formats)


def save_note(storage, ids):
    parts = read_parts(storage, load_items(storage, ids))
    blocks, attachments = [], {}
    for kind, part in parts:
        if kind != "image":
            blocks.append(plain_part(kind, part))
            continue
        name = f"剪贴板图片 {len(attachments) + 1}.png"
        blob, _ = notes.ingest_bytes(storage, part, name, convert_images=False)
        sha = blob["sha256"]
        attachments.setdefault(sha, (blob, name))
        blocks.append(f"![{attachments[sha][1]}](/api/notes/file/{sha})")
    body = "\n\n".join(blocks)
    with storage.transaction():
        note = storage.add_note(title="剪贴板摘录", body=body)
        for blob, name in attachments.values():
            notes.attach_to_note(storage, note["uid"], blob, name)
    return storage.get_note(note["uid"])
