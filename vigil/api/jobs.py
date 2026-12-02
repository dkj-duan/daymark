"""进程内临时任务注册表，供图片、文件传输和笔记导出共用。"""
from __future__ import annotations

import threading
import time

JOB_TTL = 3600 * 6
_TERMINAL = frozenset({'done', 'error', 'failed', 'cancelled'})

_JOBS: dict = {}
_LOCK = threading.Lock()


def _prune_finished(now):
    expired = [key for key, task in _JOBS.items()
               if task.get('finished_at') is not None and now - task['finished_at'] >= JOB_TTL]
    for key in expired:
        _JOBS.pop(key)


def job_put(job_id: str, data: dict) -> None:
    with _LOCK:
        now = time.time()
        _prune_finished(now)
        task = dict(data)
        if task.get('status') in _TERMINAL:
            task.setdefault('finished_at', now)
        _JOBS[job_id] = task


def job_get(job_id: str):
    with _LOCK:
        _prune_finished(time.time())
        task = _JOBS.get(job_id)
        return dict(task) if task is not None else None


def job_update(job_id: str, **kw) -> None:
    with _LOCK:
        task = _JOBS.get(job_id)
        if task is None:
            return
        task.update(kw)
        if task.get('status') in _TERMINAL:
            task.setdefault('finished_at', time.time())
