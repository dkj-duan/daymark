"""Local capture and routing for the inbox, on top of the existing note/blob storage."""
import re
from datetime import date, timedelta
from pathlib import Path

from . import clipboard_merge, notes, ocr_notes

MAX_BODY_CHARS = 100_000
CAPTURE_SOURCES = frozenset({'quick', 'clipboard', 'proxy', 'ssh', 'trending', 'community', 'lan', 'site', 'mshare'})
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


_IMAGE_FILE_EXTS = frozenset({'.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'})
_VIDEO_FILE_EXTS = frozenset({'.mp4', '.mov', '.mkv', '.webm', '.avi', '.m4v'})
_AUDIO_FILE_EXTS = frozenset({'.mp3', '.wav', '.m4a', '.flac', '.ogg', '.aac', '.opus'})
_PDF_FILE_EXTS = frozenset({'.pdf'})
_MAX_INBOX_IMAGE_BYTES = 15 * 1024 * 1024


def _file_kind(name: str) -> str:
    ext = Path(str(name or '')).suffix.lower()
    if ext in _IMAGE_FILE_EXTS:
        return 'image'
    if ext in _VIDEO_FILE_EXTS:
        return 'video'
    if ext in _AUDIO_FILE_EXTS:
        return 'audio'
    if ext in _PDF_FILE_EXTS:
        return 'pdf'
    return 'file'


def capture_files(
    storage,
    source: str,
    title: str,
    files: list[dict],
    *,
    text: str = '',
    source_ref: str = '',
) -> dict:
    """将手机/局域网传来的文件存入收件箱：图片自动附带为可预览附件，并保留完整文件路径供工作台直通。"""
    if source not in CAPTURE_SOURCES or source == 'clipboard':
        raise ValueError('不支持的收件来源')
    valid_paths: list[str] = []
    seen = set()
    for f in (files or [])[:20]:
        p = str((f or {}).get('path') or '').strip()
        if p and p not in seen:
            seen.add(p)
            valid_paths.append(p)
    body = _validated_text(text if text else '\n'.join(valid_paths))
    clean_title = str(title or '').strip()[:100] or _title(body, '收到文件')
    ref = str(source_ref or (valid_paths[0] if valid_paths else ''))[:200]

    assets: list[tuple[str, str]] = []
    img_paths = [p for p in valid_paths if _file_kind(p) == 'image'][:6]
    if img_paths:
        with notes.attachment_import_lock:
            for p in img_paths:
                fp = Path(p)
                try:
                    if not fp.is_file() or fp.stat().st_size > _MAX_INBOX_IMAGE_BYTES:
                        continue
                    data = fp.read_bytes()
                    blob, _ = notes.ingest_bytes(storage, data, fp.name, convert_images=False)
                    assets.append((blob['sha256'], fp.name))
                except OSError:
                    continue
    return storage.add_inbox_item(source, clean_title, body, ref, assets)


def extract_local_files(item: dict) -> list[dict]:
    """从 mshare/lan 收件记录的 source_ref 与正文中提取本机文件路径元数据（兼容历史记录）。"""
    if not isinstance(item, dict):
        return []
    if str(item.get('source') or '') not in ('mshare', 'lan'):
        return []
    candidates: list[str] = []
    seen = set()

    def _add(raw: str):
        s = str(raw or '').strip().strip('"').strip("'")
        if not s or len(s) > 400 or s in seen:
            return
        # 仅识别绝对路径（Windows 盘符或 POSIX 根）
        is_win = len(s) >= 3 and s[1] == ':' and s[2] in ('\\', '/')
        is_posix = s.startswith('/') and not s.startswith('//')
        if not (is_win or is_posix):
            return
        seen.add(s)
        candidates.append(s)

    _add(item.get('source_ref') or '')
    for line in str(item.get('body') or '').splitlines():
        clean = line.strip()
        if clean.startswith('文件路径：'):
            clean = clean[5:].strip()
        _add(clean)

    out: list[dict] = []
    for raw in candidates[:20]:
        fp = Path(raw)
        exists = False
        size = 0
        try:
            if fp.is_file():
                exists = True
                size = int(fp.stat().st_size)
        except OSError:
            exists = False
        name = fp.name or raw
        ext = fp.suffix.lstrip('.').upper()[:8]
        out.append({
            'name': name,
            'path': str(fp),
            'size': size,
            'ext': ext,
            'kind': _file_kind(name),
            'exists': exists,
        })
    return out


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


def _create_note(storage, row, origin, title=None):
    images = [f"![{asset['name']}](/api/notes/file/{asset['sha256']})" for asset in row['assets']]
    body = '\n\n'.join(block for block in [row['body'], *images, origin] if block)
    note = storage.add_note(title=(title or row['title']), body=body)
    for position, asset in enumerate(row['assets']):
        notes.attach_to_note(storage, note['uid'], asset, asset['name'], position)
    return note['uid']


def convert(storage, item_id: str, target: str, title: str = '') -> dict:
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
        use_title = str(title or '').strip()[:100] or row['title']
        origin = f"[收件箱原件](#/inbox/{item_id})"
        content = '\n\n'.join(block for block in [row['body'] or use_title, origin] if block)
        if target == 'note':
            entity_id = _create_note(storage, row, origin, title=use_title)
        elif target == 'todo':
            entity_id = storage.add_todo(use_title, notes=content, source='inbox')
        elif target == 'countdown':
            m = _DAY_RE.search(f"{use_title} {row['body'] or ''}")
            day_str = (m.group(0) if m else (date.today() + timedelta(days=7)).isoformat())
            cd = storage.add_countdown(title=use_title, day=day_str, note=content)
            entity_id = cd['uid'] if isinstance(cd, dict) else cd
        else:
            entity_id = storage.add_report_entry(date.today().isoformat(), content,
                                                 title=use_title, ref=f'inbox:{item_id}')
        if entity_id is None or not storage.finish_inbox_item(item_id, 'processed', target, str(entity_id)):
            raise ValueError('保存整理结果失败')
        return {'target_kind': target, 'target_id': str(entity_id)}


def batch_action(storage, ids: list, action: str) -> dict:
    """批量整理收件箱条目：archive / todo / merge-note / delete。"""
    if not isinstance(ids, list) or not ids:
        raise ValueError('请先勾选至少一条收件记录')
    clean_ids = list(dict.fromkeys(str(i).strip() for i in ids if str(i).strip()))[:50]
    if not clean_ids:
        raise ValueError('请先勾选有效的收件记录')
    if action not in ('archive', 'todo', 'merge-note', 'delete'):
        raise ValueError('不支持的批量整理操作')

    if action == 'delete':
        count = 0
        for item_id in clean_ids:
            if storage.get_inbox_item(item_id) is not None:
                storage.delete_inbox_item(item_id)
                count += 1
        return {'ok': True, 'action': action, 'count': count}

    if action == 'archive':
        count = 0
        with storage.transaction():
            for item_id in clean_ids:
                row = storage.get_inbox_item(item_id)
                if row and row['state'] == 'pending':
                    if storage.finish_inbox_item(item_id, 'archived'):
                        count += 1
        return {'ok': True, 'action': action, 'count': count}

    if action == 'todo':
        created = []
        for item_id in clean_ids:
            row = storage.get_inbox_item(item_id)
            if not row or row['state'] != 'pending':
                continue
            res = convert(storage, item_id, 'todo')
            created.append(res['target_id'])
        return {'ok': True, 'action': action, 'count': len(created), 'target_ids': created}

    # merge-note：按勾选顺序把多条待整理收件合成一篇笔记（保留全部图片附件）
    with storage.transaction():
        rows = []
        for item_id in clean_ids:
            row = storage.get_inbox_item(item_id)
            if row and row['state'] == 'pending':
                rows.append(row)
        if not rows:
            raise ValueError('所选条目中没有可合并的待整理记录')
        title = (f"{rows[0]['title']} 等 {len(rows)} 条整理" if len(rows) > 1 else rows[0]['title'])[:100]
        sections = []
        all_assets = []
        for idx, row in enumerate(rows, 1):
            imgs = [f"![{a['name']}](/api/notes/file/{a['sha256']})" for a in (row.get('assets') or [])]
            all_assets.extend(row.get('assets') or [])
            part = [f"## {idx}. {row['title']}"]
            if row.get('body') and row['body'].strip() != row['title'].strip():
                part.append(row['body'].strip())
            if imgs:
                part.extend(imgs)
            part.append(f"[收件箱原件](#/inbox/{row['id']})")
            sections.append('\n\n'.join(part))
        note = storage.add_note(title=title, body='\n\n---\n\n'.join(sections), tags='收件整理')
        for pos, asset in enumerate(all_assets):
            notes.attach_to_note(storage, note['uid'], asset, asset['name'], pos)
        for row in rows:
            storage.finish_inbox_item(row['id'], 'processed', 'note', str(note['uid']))
        return {'ok': True, 'action': action, 'count': len(rows), 'note_uid': note['uid']}


def ai_classify(storage, item_id: str) -> dict:
    """调用当前默认 LLM 对收件箱条目生成简短摘要与归类建议（note/todo/report/countdown）。"""
    import json
    import logging
    from . import reports, settings_contract
    log = logging.getLogger('vigil.inbox')
    row = storage.get_inbox_item(item_id)
    if row is None:
        raise LookupError('收件记录不存在')
    cfg = settings_contract.llm_config(storage, 'inbox')
    if not reports._has_key_or_local(cfg):
        cfg = settings_contract.llm_config(storage, 'report')
    if not reports._has_key_or_local(cfg):
        raise ValueError('尚未配置可用的 AI 模型连接，请先到「设置 → AI 设置」配置')
    assets = row.get('assets') or []
    parts = [
        f"标题：{row.get('title', '')}",
        f"来源：{row.get('source', '')}",
    ]
    if assets:
        parts.append(f"附带图片：{len(assets)} 张")
    parts.append(f"内容：\n{str(row.get('body') or '')[:4000]}")
    text = '\n'.join(parts)
    system = (
        '你是本地效率工具的收件箱整理助手。请阅读条目后只输出一个合法 JSON 对象（不要代码围栏或额外说明）：\n'
        '{"target": "note|todo|report|countdown", "summary": "不超过60字的摘要", '
        '"suggested_title": "更清晰的短标题", "reason": "一句话说明推荐理由"}\n'
        '判定参考：需要执行的任务选 todo；资料/代码/接口/灵感选 note；工作进展/记录选 report；带明确日期的事件/截止日选 countdown。'
    )
    extra = str(settings_contract.ai_scene_settings(storage, 'inbox').get('system_extra') or '').strip()
    if extra:
        system = f'{system}\n\n用户附加要求：\n{extra}'
    temp, max_tok = settings_contract.scene_llm_params(
        storage, 'inbox', temp_fallback=0.2, tokens_fallback=600,
    )
    out, err = reports.llm_call(
        [{'role': 'system', 'content': system}, {'role': 'user', 'content': text}],
        cfg, temperature=temp, max_tokens=max_tok, json_mode=True,
    )
    if err:
        log.warning('收件箱 AI 归类失败：%s', err)
        raise RuntimeError(f'AI 归类失败：{err}')
    raw = reports.strip_code_fence(str(out or '').strip())
    parsed = None
    try:
        parsed = json.loads(raw)
    except ValueError:
        s_idx, e_idx = raw.find('{'), raw.rfind('}')
        if s_idx >= 0 and e_idx > s_idx:
            try:
                parsed = json.loads(raw[s_idx:e_idx + 1])
            except ValueError:
                parsed = None
    if not isinstance(parsed, dict):
        parsed = {'target': 'note', 'summary': raw[:120], 'suggested_title': row.get('title', ''), 'reason': ''}
    target = str(parsed.get('target') or 'note').strip().lower()
    if target not in DESTINATIONS:
        target = 'note'
    return {
        'target': target,
        'summary': str(parsed.get('summary') or '').strip()[:200],
        'suggested_title': str(parsed.get('suggested_title') or row.get('title', '')).strip()[:100],
        'reason': str(parsed.get('reason') or '').strip()[:160],
        'model': str(cfg.get('model') or '').strip(),
    }


def batch_ai_classify(storage, ids: list[str] | None = None, limit: int = 15) -> dict:
    """批量 AI 预审多条待整理收件：一次 LLM 调用返回每条的建议目标、标题与归类理由。"""
    import json
    import logging
    from . import reports, settings_contract
    log = logging.getLogger('vigil.inbox')

    rows = []
    if isinstance(ids, list) and ids:
        for item_id in list(dict.fromkeys(str(i).strip() for i in ids if str(i).strip()))[:max(1, min(int(limit), 20))]:
            r = storage.get_inbox_item(item_id)
            if r and r.get('state') == 'pending':
                rows.append(r)
    else:
        res = storage.list_inbox_items('pending', '', max(1, min(int(limit), 20)), 0) or {}
        rows = list(res.get('items') or [])
    if not rows:
        return {'ok': True, 'items': [], 'model': ''}

    cfg = settings_contract.llm_config(storage, 'inbox')
    if not reports._has_key_or_local(cfg):
        cfg = settings_contract.llm_config(storage, 'report')
    if not reports._has_key_or_local(cfg):
        raise ValueError('尚未配置可用的 AI 模型连接，请先到「设置 → AI 设置」配置')

    brief = [
        {
            'id': r['id'],
            'source': r.get('source', ''),
            'title': str(r.get('title') or '')[:80],
            'body': str(r.get('body') or '')[:260],
            'assets': len(r.get('assets') or []),
        }
        for r in rows
    ]
    system = (
        '你是本地效率工具的收件箱批量整理助手。对以下多条收件记录逐条给出最合适的落点，'
        '只输出合法 JSON：{"items": [{"id": "原id", "target": "note|todo|report|countdown|archive", '
        '"suggested_title": "清晰短标题", "reason": "不超过30字推荐理由"}]}\n'
        '规则：必须逐字保留原 id；待办事项选 todo，资料/灵感/代码选 note，工作进展选 report，日期节点选 countdown，无价值碎片选 archive。'
    )
    temp, max_tok = settings_contract.scene_llm_params(
        storage, 'inbox', temp_fallback=0.2, tokens_fallback=1600,
    )
    out, err = reports.llm_call(
        [{'role': 'system', 'content': system},
         {'role': 'user', 'content': json.dumps(brief, ensure_ascii=False)}],
        cfg, temperature=temp, max_tokens=max(int(max_tok or 1600), 1200), json_mode=True,
    )
    if err:
        log.warning('收件箱批量 AI 预审失败：%s', err)
        raise RuntimeError(f'批量 AI 预审失败：{err}')

    raw = reports.strip_code_fence(str(out or '').strip())
    parsed = None
    try:
        parsed = json.loads(raw)
    except ValueError:
        s_idx, e_idx = raw.find('{'), raw.rfind('}')
        if s_idx >= 0 and e_idx > s_idx:
            try:
                parsed = json.loads(raw[s_idx:e_idx + 1])
            except ValueError:
                parsed = None
    by_id = {r['id']: r for r in rows}
    valid_targets = set(DESTINATIONS) | {'archive'}
    out_items = []
    seen = set()
    for it in ((parsed or {}).get('items') if isinstance(parsed, dict) else []) or []:
        if not isinstance(it, dict):
            continue
        iid = str(it.get('id') or '').strip()
        if not iid or iid in seen or iid not in by_id:
            continue
        seen.add(iid)
        tgt = str(it.get('target') or 'note').strip().lower()
        if tgt not in valid_targets:
            tgt = 'note'
        out_items.append({
            'id': iid,
            'target': tgt,
            'suggested_title': str(it.get('suggested_title') or by_id[iid].get('title', '')).strip()[:100],
            'reason': str(it.get('reason') or '').strip()[:120],
        })
    return {'ok': True, 'items': out_items, 'model': str(cfg.get('model') or '').strip()}
