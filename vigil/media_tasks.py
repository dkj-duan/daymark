"""Bounded execution and lifecycle for persisted audio, video and PDF work."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import logging
import threading


log = logging.getLogger('vigil.media_tasks')
RETRYABLE = frozenset({'error', 'cancelled', 'interrupted'})


@dataclass(frozen=True)
class MediaWork:
    id: str
    kind: str
    tool: str
    request: dict
    output: str


class MediaQueueUnavailable(RuntimeError):
    """The queue cannot accept another job now."""


class MediaTaskMissing(LookupError):
    """A retry source was removed before the replacement could be queued."""


class MediaTaskRunner:
    def __init__(self, storage, *, max_workers=2, capacity=24):
        self.storage = storage
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix='vigil-media')
        self._lock = threading.RLock()
        self._capacity = capacity
        self._futures = {}
        self._closed = False
        self._ready = False

    def ensure_ready(self):
        with self._lock:
            if not self._ready and not self._closed:
                self.storage.interrupt_media_tasks()
                self._ready = True

    def submit(self, work: MediaWork, operation, *, retry_of=None) -> str:
        with self._lock:
            self.ensure_ready()
            with self.storage.transaction():
                if retry_of:
                    original = self.storage.get_media_task(retry_of)
                    if original is None:
                        raise MediaTaskMissing('原任务记录已被删除')
                    if original['retry_id']:
                        return original['retry_id']
                if self._closed or len(self._futures) >= self._capacity:
                    raise MediaQueueUnavailable('后台任务队列已满或正在关闭')
                self.storage.add_media_task(work.id, work.kind, work.tool, work.request, work.output)
                if retry_of:
                    self.storage.link_media_retry(retry_of, work.id)
            try:
                future = self._pool.submit(self._run, work, operation)
            except RuntimeError as exc:
                log.exception('媒体任务 %s 未能进入工作线程', work.id)
                self.storage.finish_media_task(work.id, error='任务未能启动，可重试')
                raise MediaQueueUnavailable('任务未能启动，可重试') from exc
            self._futures[work.id] = future
            future.add_done_callback(lambda _: self._release(work.id))
            return work.id

    def _release(self, task_id):
        with self._lock:
            self._futures.pop(task_id, None)

    def cancel(self, task_id):
        with self._lock:
            self.ensure_ready()
            if self._closed or not self.storage.cancel_queued_media_task(task_id):
                return False
            future = self._futures.get(task_id)
            if future is not None:
                future.cancel()
            return True

    def _run(self, work, operation):
        with self._lock:
            if self._closed or not self.storage.claim_media_task(work.id):
                return

        def progress(percent):
            with self._lock:
                if not self._closed:
                    self.storage.update_media_task_progress(work.id, percent)

        try:
            result = operation(progress)
            with self._lock:
                if not self._closed:
                    self.storage.finish_media_task(work.id, result=result)
        except Exception as exc:
            log.exception('媒体任务失败：%s/%s', work.kind, work.id)
            with self._lock:
                if not self._closed:
                    self.storage.finish_media_task(work.id, error=(getattr(exc, 'message', None) or str(exc) or '处理失败')[:1000])

    def shutdown(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._ready:
                self.storage.interrupt_media_tasks()
        self._pool.shutdown(wait=False, cancel_futures=True)
