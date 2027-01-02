"""Bounded execution and lifecycle for persisted audio, video and PDF work."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable
import logging
from pathlib import Path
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
    cooperative_cancel: bool = False
    on_finish: Callable[[], None] | None = None


class MediaQueueUnavailable(RuntimeError):
    """The queue cannot accept another job now."""


class MediaTaskMissing(LookupError):
    """A retry source was removed before the replacement could be queued."""


class MediaTaskCancelled(Exception):
    """A running job reached a safe cancellation point."""
    result = None


def run_media_files(paths, output, process, progress, *, file_error):
    """Run independent source files under one job and preserve per-file results."""
    result = {"count": 0, "results": [], "items": [], "failed": [], "path": output}
    for index, path in enumerate(paths):
        source = Path(path)
        item = {"inputPath": path, "name": source.name}

        def report(fraction, *, check_cancel=False):
            progress(int(5 + 94 * (index + max(0, min(1, fraction))) / len(paths)), check_cancel=check_cancel)

        try:
            report(0, check_cancel=True)
            item["inputBytes"] = source.stat().st_size
            processed = process(path, report)
            if processed.get("failed"):
                result["failed"].append({**item, "error": processed["failed"][0]["error"]})
            for file in processed.get("results") or ():
                result["results"].append(file)
                dest = Path(file["path"])
                try:
                    output_bytes = file.get("bytes")
                    if output_bytes is None and dest.is_file():
                        output_bytes = dest.stat().st_size
                except OSError:
                    output_bytes = None
                result["items"].append({**item, "outputName": file["name"], "outputBytes": output_bytes})
            result["count"] = len(result["results"])
        except (OSError, file_error) as exc:
            result["failed"].append({**item, "error": getattr(exc, "message", str(exc))})
        except MediaTaskCancelled as exc:
            exc.result = result
            raise
        try:
            report(1, check_cancel=True)
        except MediaTaskCancelled as exc:
            exc.result = result
            raise
    if not result["count"] and result["failed"]:
        result["error"] = result["failed"][0]["error"]
    return result


class MediaTaskRunner:
    def __init__(self, storage, *, max_workers=2, capacity=24, notifier=None):
        self.storage = storage
        self.notifier = notifier
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix='vigil-media')
        self._lock = threading.RLock()
        self._capacity = capacity
        self._futures = {}
        self._cancellations = {}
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
            cancelled = threading.Event() if work.cooperative_cancel else None
            try:
                future = self._pool.submit(self._run, work, operation, cancelled)
            except RuntimeError as exc:
                log.exception('媒体任务 %s 未能进入工作线程', work.id)
                self.storage.finish_media_task(work.id, error='任务未能启动，可重试')
                raise MediaQueueUnavailable('任务未能启动，可重试') from exc
            self._futures[work.id] = future
            if cancelled is not None:
                self._cancellations[work.id] = cancelled
            future.add_done_callback(lambda _: self._release(work))
            return work.id

    def _release(self, work):
        try:
            if work.on_finish is not None:
                work.on_finish()
        finally:
            with self._lock:
                self._futures.pop(work.id, None)
                self._cancellations.pop(work.id, None)

    def cancel(self, task_id):
        with self._lock:
            self.ensure_ready()
            if self._closed:
                return False
            if self.storage.cancel_queued_media_task(task_id):
                future = self._futures.get(task_id)
                if future is not None:
                    future.cancel()
                return True
            requested = self._cancellations.get(task_id)
            task = self.storage.get_media_task(task_id) if requested is not None else None
            if task and task["status"] == "running":
                requested.set()
                return True
            return False

    def _run(self, work, operation, cancelled):
        with self._lock:
            if self._closed or not self.storage.claim_media_task(work.id):
                return

        def progress(percent, *, check_cancel=True):
            if check_cancel and cancelled is not None and cancelled.is_set():
                raise MediaTaskCancelled()
            with self._lock:
                if not self._closed:
                    self.storage.update_media_task_progress(work.id, percent)

        try:
            result = operation(progress)
            err = (result or {}).get("error")
            with self._lock:
                if not self._closed:
                    self.storage.finish_media_task(work.id, result=result, error=err)
            if self.notifier is not None and hasattr(self.notifier, "emit_alert"):
                kind_label = {"image": "图片处理", "video": "视频处理", "audio": "音频处理", "pdf": "PDF 工具"}.get(work.kind, work.kind)
                if err:
                    self.notifier.emit_alert(
                        "media",
                        f"{kind_label}失败：{work.tool}",
                        str(err)[:160],
                        level="warning",
                        key=f"media_err:{work.id}",
                    )
                else:
                    cnt = int((result or {}).get("count") or len((result or {}).get("results") or []))
                    detail = f"已产出 {cnt} 个文件" if cnt > 0 else "任务处理完成"
                    self.notifier.emit_alert(
                        "media",
                        f"{kind_label}已完成：{work.tool}",
                        detail,
                        level="info",
                        key=f"media_done:{work.id}",
                    )
        except MediaTaskCancelled as exc:
            with self._lock:
                if not self._closed:
                    self.storage.cancel_running_media_task(work.id, result=exc.result)
        except Exception as exc:
            log.exception('媒体任务失败：%s/%s', work.kind, work.id)
            err_msg = (getattr(exc, 'message', None) or str(exc) or '处理失败')[:1000]
            with self._lock:
                if not self._closed:
                    self.storage.finish_media_task(work.id, error=err_msg)
            if self.notifier is not None and hasattr(self.notifier, "emit_alert"):
                kind_label = {"image": "图片处理", "video": "视频处理", "audio": "音频处理", "pdf": "PDF 工具"}.get(work.kind, work.kind)
                self.notifier.emit_alert(
                    "media",
                    f"{kind_label}失败：{work.tool}",
                    err_msg[:160],
                    level="warning",
                    key=f"media_err:{work.id}",
                )

    def shutdown(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._ready:
                self.storage.interrupt_media_tasks()
        self._pool.shutdown(wait=False, cancel_futures=True)
