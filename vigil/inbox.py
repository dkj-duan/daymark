"""Local capture and routing for the inbox, on top of the existing note/blob storage."""
from datetime import date
from pathlib import Path

from . import clipboard_merge, notes, ocr_notes

MAX_BODY_CHARS = 100_000
DESTINATIONS = frozenset({'note', 'todo', 'report'})


def attachment_file(storage, item_id: str, position: int):
    asset = storage.get_inbox_asset(item_id, position)
    full = notes.blob_abspath(storage, asset['rel_path']) if asset else None
    if not full or not Path(full).is_file():
        return None
    return Path(full), asset['name']


def _validated_text(text) -> str:
    if not isinstance(text, str):
        raise ValueError('收件内容需要是文本')
    clean = text.strip()
    if len(clean) > MAX_BODY_CHARS:
        raise ValueError('文字超过 10 万字，建议分开存入收件箱')
    return clean


def _title(body, fallback):
    return next((line.strip() for line in body.splitlines() if line.strip()), fallback)[:100]


def capture_text(storage, text) -> dict:
    body = _validated_text(text)
    if not body:
        raise ValueError('请输入要整理的内容')
    return storage.add_inbox_item('quick', _title(body, ''), body, '', [])


def capture_ocr(storage, image: bytes, text: str) -> dict:
    body = _validated_text(text)
    with notes.attachment_import_lock:
        blob, name = ocr_notes.ingest_capture(storage, image)
        return storage.add_inbox_item('ocr', _title(body, '截图识字'), body, '', [(blob['sha256'], name)])


def capture_clipboard(storage, ids: list) -> dict:
    items = clipboard_merge.load_items(storage, ids)
    parts = clipboard_merge.read_parts(storage, items)
    body = _validated_text('\n\n'.join(clipboard_merge.plain_part(kind, value)
                                        for kind, value in parts if kind != 'image'))
    assets = []
    with notes.attachment_import_lock:
        for kind, value in parts:
            if kind == 'image':
                name = f'剪贴板图片 {len(assets) + 1}.png'
                blob, _ = notes.ingest_bytes(storage, value, name, convert_images=False)
                assets.append((blob['sha256'], name))
        reference = ','.join(str(item['id']) for item in items)
        return storage.add_inbox_item('clipboard', _title(body, '剪贴板图片'), body, reference, assets)


def _create_note(storage, row, origin):
    images = [f"![{asset['name']}](/api/notes/file/{asset['sha256']})" for asset in row['assets']]
    body = '\n\n'.join(block for block in [row['body'], *images, origin] if block)
    note = storage.add_note(title=row['title'], body=body)
    for position, asset in enumerate(row['assets']):
        notes.attach_to_note(storage, note['uid'], asset, asset['name'], position)
    return note['uid']


def convert(storage, item_id: str, target: str) -> dict:
    if not isinstance(target, str) or target not in DESTINATIONS:
        raise ValueError('不支持的整理目标')
    with storage.transaction():
        row = storage.get_inbox_item(item_id)
        if row is None:
            raise LookupError('收件记录不存在')
        if row['state'] == 'processed' and row['target_kind'] == target:
            return {'target_kind': target, 'target_id': row['target_id']}
        if row['state'] != 'pending':
            raise ValueError('这条记录已整理')
        origin = f"[收件箱原件](#/inbox/{item_id})"
        content = '\n\n'.join(block for block in [row['body'] or row['title'], origin] if block)
        if target == 'note':
            entity_id = _create_note(storage, row, origin)
        elif target == 'todo':
            entity_id = storage.add_todo(row['title'], notes=content, source='inbox')
        else:
            entity_id = storage.add_report_entry(date.today().isoformat(), content,
                                                 title=row['title'], ref=f'inbox:{item_id}')
        if entity_id is None or not storage.finish_inbox_item(item_id, 'processed', target, str(entity_id)):
            raise ValueError('保存整理结果失败')
        return {'target_kind': target, 'target_id': str(entity_id)}
