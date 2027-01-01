"""HTTP facade for media jobs and the task center."""
import os
from pathlib import Path

from .common import ApiError, _clamp_int
from ..media_tasks import MediaQueueUnavailable, MediaTaskMissing, RETRYABLE
from ..storage import now_ms


_FILTERS = frozenset({'all', 'active', 'queued', 'running', 'done', *RETRYABLE})
_PDF_SECRETS = {'protect': ('user_pwd', 'owner_pwd'), 'unlock': ('password',)}
_HISTORY_DAYS = frozenset({7, 30, 90})


def public_media_task(task: dict) -> dict:
    fields = ('id', 'kind', 'tool', 'status', 'percent', 'path', 'error', 'created_at', 'started_at',
              'finished_at', 'retry_id')
    cancellable = task['status'] == 'queued' or (
        task['status'] == 'running' and task['kind'] in ('image', 'audio', 'video')
        and not (task['kind'] != 'image' and task['tool'] == 'merge'))
    return {**{field: task[field] for field in fields}, 'password_fields': _password_fields(task),
            'cancellable': cancellable}


def _password_fields(task):
    return _PDF_SECRETS.get(task['tool'], ()) if task['kind'] == 'pdf' else ()


def _results(task):
    result = task.get('result') or {}
    return result.get('files' if task['kind'] == 'pdf' else 'results') or []


def media_result_path(task, index):
    root = task.get('path')
    items = _results(task)
    if task['status'] not in ('done', 'cancelled') or not root or not 0 <= index < len(items):
        return None
    raw = items[index].get('path')
    if not raw or not os.path.isabs(raw):
        return None
    try:
        path = Path(raw).resolve()
        return path if path.is_relative_to(Path(root).resolve()) and path.exists() else None
    except OSError:
        return None


class MediaTasksApiMixin:
    def _submit_media_work(self, work, operation, *, retry_of=None):
        try:
            task_id = self._media_tasks.submit(work, operation, retry_of=retry_of)
        except MediaQueueUnavailable as exc:
            raise ApiError(503, str(exc)) from exc
        except MediaTaskMissing as exc:
            raise ApiError(404, str(exc)) from exc
        if task_id != work.id:
            return self._media_retry_link(task_id)
        return 200, {'job_id': work.id, 'status': 'queued', 'percent': 0, 'async': True, 'path': work.output}

    def _media_retry_link(self, task_id):
        task = self._require_media_task(task_id)
        return 200, {'job_id': task_id, 'status': task['status'], 'percent': task['percent'],
                     'async': True, 'path': task['path'], 'existing': True}

    def _require_media_task(self, task_id, kind=None):
        self._media_tasks.ensure_ready()
        task = self.storage.get_media_task(task_id)
        if task is None or (kind is not None and task['kind'] != kind):
            raise ApiError(404, '任务不存在')
        return task

    def _media_progress(self, query, kind):
        task_id = (query.get('job_id') or [''])[0]
        if not task_id:
            raise ApiError(400, '缺少 job_id')
        task = self._require_media_task(task_id, kind)
        payload = {key: task[key] for key in ('status', 'percent', 'path', 'error', 'result')}
        return 200, {'job_id': task_id, 'cancellable': public_media_task(task)['cancellable'], **payload}

    def media_tasks_list(self, match, query, body):
        state = (query.get('status') or ['all'])[0]
        if state not in _FILTERS:
            raise ApiError(400, '无效的任务状态')
        page = _clamp_int((query.get('page') or [1])[0], 1, 10000, 1)
        self._media_tasks.ensure_ready()
        result = self.storage.list_media_tasks(None if state == 'all' else state, 30, (page - 1) * 30)
        return 200, {**result, 'items': [public_media_task(task) for task in result['items']]}

    def media_task_detail(self, match, query, body):
        task = self._require_media_task(match.group(1))
        files = []
        for index, record in enumerate(_results(task)):
            path = media_result_path(task, index)
            files.append({'index': index, 'name': record.get('name') or f'文件 {index + 1}',
                          'available': path is not None, 'directory': path is not None and path.is_dir(),
                          'path': os.fspath(path) if path is not None else ''})
        result = task.get('result') or {}
        extracted = None
        if task['kind'] == 'pdf' and task['tool'] == 'text' and task['status'] == 'done':
            extracted = '\n\n'.join(page['text'] for page in result.get('pages') or [])
        return 200, {'task': public_media_task(task), 'files': files, 'text': extracted,
                     'failed': result.get('failed') or [], 'items': result.get('items') or [],
                     'can_retry_failed': bool(self._failed_media_request(task))}

    def media_task_cancel(self, match, query, body):
        task = self._require_media_task(match.group(1))
        if task['status'] != 'cancelled' and not self._media_tasks.cancel(task['id']):
            raise ApiError(409, '此任务当前无法取消')
        return 200, {'ok': True}

    def media_task_delete(self, match, query, body):
        task_id = match.group(1)
        self._media_tasks.ensure_ready()
        with self.storage.transaction():
            deleted = self.storage.delete_media_task(task_id)
            if not deleted and self.storage.get_media_task(task_id) is not None:
                raise ApiError(409, '排队中和执行中的任务不能删除')
        return 200, {'deleted': int(deleted)}

    def media_task_clear_history(self, match, query, body):
        scope, days = body.get('scope'), body.get('days')
        if scope == 'all' and days is None:
            before = None
        elif scope is None and type(days) is int and days in _HISTORY_DAYS:
            before = now_ms() - days * 86_400_000
        else:
            raise ApiError(400, '请选择要清理的历史范围')
        self._media_tasks.ensure_ready()
        return 200, {'deleted': self.storage.clear_media_task_history(before)}

    def media_task_retry(self, match, query, body):
        task = self._require_media_task(match.group(1))
        if task['retry_id']:
            return self._media_retry_link(task['retry_id'])
        if (body or {}).get('failed_only'):
            payload = self._failed_media_request(task)
        else:
            payload = task['request'] if task['status'] in RETRYABLE else None
            if payload and task['status'] == 'cancelled' and task.get('result'):
                payload = self._unfinished_media_request(task)
        if not payload:
            raise ApiError(409, '这个任务没有可重试的文件')
        fields = _password_fields(task)
        if fields:
            password = body.get(fields[0])
            if not isinstance(password, str) or not password:
                raise ApiError(400, '请重新输入 PDF 密码')
            options = dict(payload.get('options') or {})
            options.update({key: body[key] for key in fields if isinstance(body.get(key), str)})
            payload = {**payload, 'options': options}
        process = {'audio': self.audio_process, 'video': self.videos_process, 'pdf': self.pdfs_process,
                   'image': self.images_draft_retry}
        return process[task['kind']](None, {}, payload, retry_of=task['id'])

    @staticmethod
    def _failed_media_request(task):
        if task['status'] not in ('done', 'error', 'cancelled') or not task['request']:
            return None
        failed = (task.get('result') or {}).get('failed') or []
        payload = task['request']
        if task['kind'] == 'image':
            refs = {entry.get('inputRef') for entry in failed if entry.get('inputRef')}
            body = payload.get('body') or {}
            files = [file for file in body.get('files', ()) if file.get('ref') in refs]
            return {**payload, 'body': {**body, 'files': files}} if files else None
        if task['kind'] in ('audio', 'video') and task['tool'] != 'merge':
            paths = {entry.get('inputPath') for entry in failed if entry.get('inputPath')}
            srcs = [path for path in payload.get('srcs', ()) if path in paths]
            return {**payload, 'srcs': srcs} if srcs else None
        return None

    @staticmethod
    def _unfinished_media_request(task):
        payload = task['request']
        result = task['result']
        if task['kind'] == 'image':
            exported = set(result.get('exported') or ())
            if exported:
                body = payload['body']
                remaining = [file for file in body['files'] if file.get('ref') not in exported]
                return {**payload, 'body': {**body, 'files': remaining}} if remaining else None
        elif task['kind'] in ('audio', 'video'):
            complete = {item.get('inputPath') for item in result.get('items') or ()}
            failed = {item.get('inputPath') for item in result.get('failed') or ()}
            remaining = [path for path in payload.get('srcs', ()) if path not in complete or path in failed]
            return {**payload, 'srcs': remaining} if remaining else None
        return payload

    def media_task_save(self, match, query, body):
        task = self._require_media_task(match.group(1))
        saver = {'audio': self.audio_save, 'pdf': self.pdfs_save}.get(task['kind'])
        if saver is None or task['status'] not in ('done', 'cancelled'):
            raise ApiError(409, '该任务没有可另存的结果')
        items = []
        for index, record in enumerate(_results(task)):
            path = media_result_path(task, index)
            if path is None or not path.is_file():
                raise ApiError(404, '任务结果已过期或不存在')
            items.append({'path': os.fspath(path), 'name': record.get('name') or path.name})
        return saver(None, {}, {'items': items, 'target_dir': body.get('target_dir')})

    def media_task_file_save(self, match, query, body):
        task = self._require_media_task(match.group(1))
        path = media_result_path(task, int(match.group(2)))
        if path is None or not path.is_file():
            raise ApiError(404, '任务文件已过期或不存在')
        domain = {'audio': 'audio', 'video': 'videos', 'pdf': 'pdfs', 'image': 'images'}.get(task['kind'])
        if domain is None:
            raise ApiError(400, '不支持的任务类型')
        return self.save_download_output(domain, path, path.name)
