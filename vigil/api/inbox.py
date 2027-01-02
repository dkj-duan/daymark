"""HTTP entry points for the local inbox."""
from .. import inbox
from .common import ApiError, _clamp_int


class InboxApiMixin:
    def inbox_list(self, match, query, body):
        state = (query.get('state') or ['pending'])[0]
        if state not in ('pending', 'processed', 'archived'):
            raise ApiError(400, '无效的收件状态')
        text = (query.get('q') or [''])[0].strip()[:200]
        page = _clamp_int((query.get('page') or [1])[0], 1, 1_000_000, 1)
        return 200, self.storage.list_inbox_items(state, text, 30, (page - 1) * 30)

    def inbox_detail(self, match, query, body):
        item = self.storage.get_inbox_item(match.group(1))
        if item is None:
            raise ApiError(404, '收件记录不存在')
        local_files = inbox.extract_local_files(item)
        if local_files:
            from urllib.parse import quote
            from ..web_streams import FileStreamsMixin

            enriched = []
            for f in local_files:
                entry = dict(f)
                if entry.get('exists') and entry.get('path'):
                    FileStreamsMixin.allow_user_path(entry['path'])
                    entry['preview_url'] = '/api/files/raw?path=' + quote(entry['path'])
                enriched.append(entry)
            item = {**item, 'local_files': enriched}
        return 200, {'item': item}

    def inbox_create(self, match, query, body):
        source = str(body.get('source') or '').strip()
        if source not in inbox.CAPTURE_SOURCES:
            raise ApiError(400, '不支持的收件来源')
        try:
            if source == 'quick':
                item = inbox.capture_text(self.storage, body.get('text'))
            elif source == 'clipboard':
                item = inbox.capture_clipboard(self.storage, body.get('ids'))
            else:
                item = inbox.capture_external(
                    self.storage,
                    source=source,
                    title=body.get('title') or '',
                    text=body.get('text') or '',
                    source_ref=body.get('source_ref') or '',
                )
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        sched = getattr(self, "scheduler", None)
        if sched is not None and hasattr(sched, "fire_event"):
            sched.fire_event("inbox.created", {
                "id": item.get("id"),
                "source": item.get("source") or source,
                "title": item.get("title") or "",
                "body": str(item.get("body") or "")[:400],
            })
        return 201, {'item': item}

    def inbox_convert(self, match, query, body):
        b = body or {}
        try:
            result = inbox.convert(self.storage, match.group(1), b.get('target'), title=b.get('title') or '')
        except LookupError as exc:
            raise ApiError(404, str(exc)) from exc
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, result

    def inbox_archive(self, match, query, body):
        item_id = match.group(1)
        with self.storage.transaction():
            item = self.storage.get_inbox_item(item_id)
            if item is None:
                raise ApiError(404, '收件记录不存在')
            if item['state'] == 'processed':
                raise ApiError(409, '这条记录已转存')
            if item['state'] == 'pending':
                self.storage.finish_inbox_item(item_id, 'archived')
        return 200, {'ok': True}

    def inbox_delete(self, match, query, body):
        self.storage.delete_inbox_item(match.group(1))
        return 200, {'ok': True}

    def inbox_batch(self, match, query, body):
        b = body or {}
        try:
            result = inbox.batch_action(self.storage, b.get('ids') or [], str(b.get('action') or '').strip())
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        return 200, result

    def inbox_asset_save(self, match, query, body):
        asset = inbox.attachment_file(self.storage, match.group(1), int(match.group(2)))
        if asset is None:
            raise ApiError(404, '收件图片已不存在')
        return self.save_download_output('images', *asset)

    def inbox_ai_summary(self, match, query, body):
        try:
            result = inbox.ai_classify(self.storage, match.group(1))
        except LookupError as exc:
            raise ApiError(404, str(exc)) from exc
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        except RuntimeError as exc:
            raise ApiError(502, str(exc)) from exc
        return 200, result

    def inbox_batch_ai_classify(self, match, query, body):
        b = body or {}
        ids = b.get('ids') if isinstance(b.get('ids'), list) else None
        try:
            limit = int(b.get('limit') or 15)
        except (TypeError, ValueError):
            limit = 15
        try:
            result = inbox.batch_ai_classify(self.storage, ids=ids, limit=limit)
        except ValueError as exc:
            raise ApiError(400, str(exc)) from exc
        except RuntimeError as exc:
            raise ApiError(502, str(exc)) from exc
        return 200, result
