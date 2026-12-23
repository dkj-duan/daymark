"""Local capture and routing for the inbox, on top of the existing note/blob storage."""
import re
from datetime import date, timedelta
from pathlib import Path

from . import clipboard_merge, notes, ocr_notes

MAX_BODY_CHARS = 100_000
CAPTURE_SOURCES = frozenset({'quick', 'clipboard', 'proxy', 'ssh', 'trending', 'lan', 'site', 'mshare'})
DESTINATIONS = frozenset({'note', 'todo', 'report', 'countdown'})
_DAY_RE = re.compile(r'\b(20\d{2})-(\d{2})-(\d{2})\b')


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


def capture_external(storage, source: str, title: str, text: str, source_ref: str = '') -> dict:
    if source not in CAPTURE_SOURCES or source == 'clipboard':
        raise ValueError('不支持的收件来源')
    body = _validated_text(text if text is not None else '')
    clean_title = str(title or '').strip()[:100]
    if not clean_title and not body:
        raise ValueError('请输入要存入收件箱的内容')
    if not clean_title:
        clean_title = _title(body, '未命名收件')
    if not body:
        body = clean_title
    return storage.add_inbox_item(source, clean_title, body, str(source_ref or '')[:200], [])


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
        elif target == 'countdown':
            m = _DAY_RE.search(f"{row['title']} {row['body'] or ''}")
            day_str = (m.group(0) if m else (date.today() + timedelta(days=7)).isoformat())
            cd = storage.add_countdown(title=row['title'], day=day_str, note=content)
            entity_id = cd['uid'] if isinstance(cd, dict) else cd
        else:
            entity_id = storage.add_report_entry(date.today().isoformat(), content,
                                                 title=row['title'], ref=f'inbox:{item_id}')
        if entity_id is None or not storage.finish_inbox_item(item_id, 'processed', target, str(entity_id)):
            raise ValueError('保存整理结果失败')
        return {'target_kind': target, 'target_id': str(entity_id)}


def ai_classify(storage, item_id: str) -> dict:
    """调用当前默认 LLM 对收件箱条目生成简短摘要与归类建议（note/todo/report/countdown）。"""
    import json
    import logging
    from . import reports
    log = logging.getLogger('vigil.inbox')
    row = storage.get_inbox_item(item_id)
    if row is None:
        raise LookupError('收件记录不存在')
    cfg = reports.llm_config(storage)
    if not cfg or not (cfg.get('api_key') or cfg.get('is_local')):
        raise ValueError('尚未配置可用的 AI 模型连接，请先到「设置 → AI 设置」配置')
    text = f"标题：{row.get('title', '')}\n来源：{row.get('source', '')}\n内容：\n{str(row.get('body') or '')[:4000]}"
    system = (
        '你是本地效率工具的收件箱整理助手。请阅读条目后只输出一个 JSON 对象（不要代码围栏）：\n'
        '{"target": "note|todo|report|countdown", "summary": "不超过60字的摘要", '
        '"suggested_title": "更清晰的短标题", "reason": "一句话说明推荐理由"}'
    )
    out, err = reports.llm_call(
        [{'role': 'system', 'content': system}, {'role': 'user', 'content': text}],
        cfg, temperature=0.2, max_tokens=400, json_mode=True,
    )
    if err:
        log.warning('收件箱 AI 归类失败：%s', err)
        raise RuntimeError(f'AI 归类失败：{err}')
    raw = str(out or '').strip()
    if raw.startswith('```'):
        raw = raw.strip('`').lstrip('json').strip()
    try:
        parsed = json.loads(raw)
    except ValueError:
        s_idx, e_idx = raw.find('{'), raw.rfind('}')
        if s_idx >= 0 and e_idx > s_idx:
            parsed = json.loads(raw[s_idx:e_idx + 1])
        else:
            parsed = {'target': 'note', 'summary': raw[:100], 'suggested_title': row.get('title', ''), 'reason': ''}
    target = str(parsed.get('target') or 'note').strip()
    if target not in DESTINATIONS:
        target = 'note'
    return {
        'target': target,
        'summary': str(parsed.get('summary') or '').strip()[:200],
        'suggested_title': str(parsed.get('suggested_title') or row.get('title', '')).strip()[:100],
        'reason': str(parsed.get('reason') or '').strip()[:160],
    }
