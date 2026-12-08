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
        task["_file_index"] = _index_files(task.get("files", []))
        if task.get('status') in _TERMINAL:
            task.setdefault('finished_at', now)
        _JOBS[job_id] = task


def job_get(job_id: str):
    with _LOCK:
        _prune_finished(time.time())
        task = _JOBS.get(job_id)
        if task is None:
            return None
        snapshot = {key: value for key, value in task.items()
                    if key != "_file_index"}
        if isinstance(snapshot.get("files"), list):
            snapshot["files"] = [dict(item) for item in snapshot["files"]]
        return snapshot


def job_update(job_id: str, **kw) -> None:
    with _LOCK:
        task = _JOBS.get(job_id)
        if task is None:
            return
        task.update(kw)
        if "files" in kw:
            task["_file_index"] = _index_files(task.get("files", []))
        if task.get('status') in _TERMINAL:
            task.setdefault('finished_at', time.time())


def job_update_file(job_id: str, file_state: dict) -> None:
    """原位更新单个文件状态，避免每个传输块复制整份任务清单。"""
    if not isinstance(file_state, dict):
        return
    name = str(file_state.get("name") or "")
    if not name:
        return
    with _LOCK:
        task = _JOBS.get(job_id)
        candidates = task.get("_file_index", {}).get(name, []) if task else []
        file_item = next((item for item in candidates
                          if item.get("status") == "running"), None)
        if file_item is None:
            file_item = next((item for item in candidates
                              if item.get("status") == "queued"), None)
        if file_item is not None:
            file_item.update(file_state)


def _index_files(files):
    index = {}
    for item in files if isinstance(files, list) else []:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        index.setdefault(str(item["name"]), []).append(item)
    return index
