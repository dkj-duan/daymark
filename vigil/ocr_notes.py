"""将截图与识别文字保存为笔记；复用本地附件管道，不依赖可选组件。"""
from . import notes

MAX_IMAGE_BYTES = 64 * 1024 * 1024


def _image_name(image):
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        return "截图.png"
    if image.startswith(b"\xff\xd8\xff"):
        return "截图.jpg"
    if image.startswith((b"GIF87a", b"GIF89a")):
        return "截图.gif"
    if image.startswith(b"RIFF") and image[8:12] == b"WEBP":
        return "截图.webp"
    if image.startswith(b"BM"):
        return "截图.bmp"
    raise ValueError("图片格式不受支持，请使用 PNG、JPEG、GIF、WebP 或 BMP")


def ingest_capture(storage, image):
    if not image or len(image) > MAX_IMAGE_BYTES:
        raise ValueError("截图为空或超过 64 MB")
    name = _image_name(image)
    # 保留原始字节，避免细小文字与标注被有损转码。
    blob, _ = notes.ingest_bytes(storage, image, name, convert_images=False)
    return blob, name


def save_ocr_note(storage, image, text):
    body_text = str(text or "")
    title = next((line.strip() for line in body_text.splitlines() if line.strip()), "截图识字")[:80]
    # 物理文件先入内容寻址库；随后笔记和关联在同一事务中提交。
    # 失败时未引用的 blob 可由既有孤儿清理回收，不能删除可能被其他笔记引用的文件。
    with notes.attachment_import_lock:
        blob, name = ingest_capture(storage, image)
        body = (body_text + "\n\n" if body_text else "") + f"![截图](/api/notes/file/{blob['sha256']})"
        with storage.transaction():
            note = storage.add_note(title=title, body=body)
            notes.attach_to_note(storage, note["uid"], blob, name)
    return storage.get_note(note["uid"])
