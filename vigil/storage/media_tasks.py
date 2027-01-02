"""Persistent media task state used by the queue and the task center."""
import json
import logging

from .util import now_ms

log = logging.getLogger('vigil.media_tasks')


def _task_row(row) -> dict:
    task = dict(row)
    for key in ('request', 'result'):
        raw = task.get(key)
        try:
            task[key] = json.loads(raw) if raw else None
        except (TypeError, ValueError):
            log.warning('媒体任务 %s 的 %s 无法读取', task['id'], key, exc_info=True)
            task[key] = None
    return task


class MediaTaskStorageMixin:
    def add_media_task(self, task_id: str, kind: str, tool: str, request: dict, path: str):
        self._execute(
            'INSERT INTO media_tasks (id, kind, tool, request, path, created_at) VALUES (?, ?, ?, ?, ?, ?)',
            (task_id, kind, tool, json.dumps(request, ensure_ascii=False), path or '', now_ms()))
        self._emit_change('dashboard')

    def get_media_task(self, task_id: str):
        return self._fetch_one('SELECT * FROM media_tasks WHERE id = ?', (task_id,), _task_row)

    def link_media_retry(self, task_id: str, retry_id: str):
        self._execute('UPDATE media_tasks SET retry_id = ? WHERE id = ?', (retry_id, task_id))

    def delete_media_task(self, task_id: str) -> bool:
        return self._erase_media_history(' AND id = ?', (task_id,)) == 1

    def clear_media_task_history(self, before: int | None) -> int:
        if before is None:
            return self._erase_media_history('', ())
        return self._erase_media_history(' AND finished_at < ?', (before,))

    def _erase_media_history(self, predicate: str, args: tuple) -> int:
        where = "status IN ('done', 'error', 'cancelled', 'interrupted')" + predicate
        with self.transaction():
            # 清掉指向已删重试任务的入口，同时保留仍在列表里的原任务。
            self._execute('UPDATE media_tasks SET retry_id = NULL WHERE retry_id IN '
                          f'(SELECT id FROM media_tasks WHERE {where})', args)
            return self._execute(f'DELETE FROM media_tasks WHERE {where}', args).rowcount

    def list_media_tasks(self, status: str | None, limit: int, offset: int, *, kind: str | None = None) -> dict:
        clauses, args = [], []
        if status == 'active':
            clauses.append("status IN ('queued', 'running')")
        elif status:
            clauses.append('status = ?')
            args.append(status)
        if kind:
            clauses.append('kind = ?')
            args.append(kind)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ''
        projection = 'id, kind, tool, status, percent, path, error, created_at, started_at, finished_at, retry_id'
        items = self._fetch_all(f'SELECT {projection} FROM media_tasks{where} '
                                'ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?', (*args, limit, offset))
        total = self._fetch_one(f'SELECT COUNT(*) FROM media_tasks{where}', tuple(args), lambda row: row[0])
        return {'items': items, 'total': total}

    def claim_media_task(self, task_id: str) -> bool:
        row = self._execute("UPDATE media_tasks SET status = 'running', started_at = ?, percent = 5 "
                            "WHERE id = ? AND status = 'queued'", (now_ms(), task_id))
        ok = row.rowcount == 1
        if ok:
            self._emit_change('dashboard')
        return ok

    def active_media_inputs(self):
        rows = self._fetch_all(
            "SELECT request FROM media_tasks WHERE kind IN ('audio', 'video') AND status IN ('queued', 'running')",
            (), lambda row: row[0])
        paths = set()
        for raw in rows:
            request = json.loads(raw)
            paths.update(request.get("srcs") or ())
            options = request.get("options") or {}
            if request.get("tool") == "cover" and isinstance(options.get("image"), str):
                paths.add(options["image"])
        return paths

    def active_media_paths(self, kind: str) -> set:
        return set(self._fetch_all(
            "SELECT path FROM media_tasks WHERE kind = ? AND status IN ('queued', 'running')",
            (kind,), lambda row: row[0]))

    def update_media_task_progress(self, task_id: str, percent: int):
        self._execute("UPDATE media_tasks SET percent = MAX(percent, ?) WHERE id = ? AND status = 'running'",
                      (max(0, min(99, int(percent))), task_id))

    def finish_media_task(self, task_id: str, *, result=None, error=None, path=None) -> bool:
        status = 'error' if error is not None else 'done'
        payload = json.dumps(result, ensure_ascii=False) if result is not None else None
        row = self._execute(
            "UPDATE media_tasks SET status = ?, result = ?, error = ?, path = COALESCE(?, path), "
            "finished_at = ?, percent = CASE WHEN ? = 'done' THEN 100 ELSE percent END "
            "WHERE id = ? AND (status = 'running' OR (status = 'queued' AND ? = 'error'))",
            (status, payload, error, path, now_ms(), status, task_id, status))
        ok = row.rowcount == 1
        if ok:
            self._emit_change('dashboard')
        return ok

    def cancel_queued_media_task(self, task_id: str) -> bool:
        row = self._execute("UPDATE media_tasks SET status = 'cancelled', finished_at = ? "
                            "WHERE id = ? AND status = 'queued'", (now_ms(), task_id))
        ok = row.rowcount == 1
        if ok:
            self._emit_change('dashboard')
        return ok

    def cancel_running_media_task(self, task_id: str, *, result=None):
        self._execute(
            "UPDATE media_tasks SET status = 'cancelled', finished_at = ?, result = ? "
            "WHERE id = ? AND status = 'running'",
            (now_ms(), json.dumps(result, ensure_ascii=False) if result is not None else None, task_id))
        self._emit_change('dashboard')

    def interrupt_media_tasks(self) -> int:
        row = self._execute("UPDATE media_tasks SET status = 'interrupted', finished_at = ?, error = ? "
                            "WHERE status IN ('queued', 'running')", (now_ms(), '任务因应用退出而中断，可重试'))
        return row.rowcount
