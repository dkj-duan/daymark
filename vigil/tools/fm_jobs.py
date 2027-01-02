"""文件管理异步操作任务台账（复制 / 移动 / 解压 / 压缩打包，支持进度与取消）。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
import threading
import time
import uuid

log = logging.getLogger("vigil.files.jobs")

_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="vigil-fm-op")
_LOCK = threading.Lock()
_JOBS: dict[str, dict] = {}
_JOB_TTL = 3600


class FmJobCancelled(Exception):
    """任务在安全边界响应了取消请求。"""


def _prune_old():
    now = time.time()
    stale = [
        jid for jid, job in _JOBS.items()
        if job["status"] not in ("queued", "running") and now - job["updated_at"] > _JOB_TTL
    ]
    for jid in stale:
        _JOBS.pop(jid, None)


def start_job(op: str, runner) -> str:
    """启动异步文件任务。runner(report, should_stop) 返回结果 dict。"""
    job_id = uuid.uuid4().hex
    cancel_evt = threading.Event()
    now = time.time()
    state = {
        "id": job_id,
        "op": op,
        "status": "queued",
        "percent": 0,
        "done": 0,
        "total": 0,
        "current": "",
        "error": "",
        "result": None,
        "created_at": now,
        "updated_at": now,
        "_cancel": cancel_evt,
    }
    with _LOCK:
        _prune_old()
        _JOBS[job_id] = state

    def report(*, percent=None, done=None, total=None, current=None):
        with _LOCK:
            job = _JOBS.get(job_id)
            if not job:
                return
            if percent is not None:
                job["percent"] = max(0, min(99, int(percent)))
            if done is not None:
                job["done"] = int(done)
            if total is not None:
                job["total"] = int(total)
            if current is not None:
                job["current"] = str(current)
            job["updated_at"] = time.time()

    def should_stop() -> bool:
        return cancel_evt.is_set()

    def _work():
        with _LOCK:
            job = _JOBS.get(job_id)
            if not job:
                return
            if cancel_evt.is_set():
                job["status"] = "cancelled"
                job["updated_at"] = time.time()
                return
            job["status"] = "running"
            job["updated_at"] = time.time()
        try:
            res = runner(report, should_stop)
            with _LOCK:
                job = _JOBS.get(job_id)
                if job:
                    if cancel_evt.is_set() and (res or {}).get("cancelled"):
                        job["status"] = "cancelled"
                    else:
                        job["status"] = "done"
                        job["percent"] = 100
                    job["result"] = res
                    job["current"] = ""
                    job["updated_at"] = time.time()
        except FmJobCancelled as exc:
            with _LOCK:
                job = _JOBS.get(job_id)
                if job:
                    job["status"] = "cancelled"
                    job["result"] = getattr(exc, "result", None)
                    job["current"] = ""
                    job["updated_at"] = time.time()
        except Exception as exc:
            log.warning("文件异步任务失败 (%s/%s): %s", op, job_id, exc, exc_info=True)
            with _LOCK:
                job = _JOBS.get(job_id)
                if job:
                    job["status"] = "error"
                    job["error"] = getattr(exc, "message", None) or str(exc) or "操作失败"
                    job["current"] = ""
                    job["updated_at"] = time.time()

    _POOL.submit(_work)
    return job_id


def get_job(job_id: str) -> dict | None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return None
        return {k: v for k, v in job.items() if not k.startswith("_")}


def cancel_job(job_id: str) -> bool:
    with _LOCK:
        job = _JOBS.get(job_id)
        if not job or job["status"] not in ("queued", "running"):
            return False
        job["_cancel"].set()
        job["updated_at"] = time.time()
        return True
