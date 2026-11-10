"""笔记导出任务门面：复用共享任务台账，归档逻辑在领域层。"""
import logging
import os
import threading
import time
import uuid

from .common import ApiError
from .jobs import job_get, job_put, job_update
from .. import note_export, notes

log = logging.getLogger("vigil.note_export")


def export_job(storage, job_id):
    job = job_get(job_id)
    if not job or job.get("tool") != "note_export" or job.get("owner") != os.path.abspath(storage.path):
        raise ApiError(404, "导出任务不存在或已过期")
    return job


def _cleanup_exports(directory):
    for name in os.listdir(directory):
        if not name.startswith("note-export-") or not name.endswith(".zip"):
            continue
        path = os.path.join(directory, name)
        try:
            if time.time() - os.path.getmtime(path) > 24 * 3600:
                os.remove(path)
        except OSError:
            log.warning("无法清理过期的笔记导出文件 %s", path, exc_info=True)


class NoteExportsApiMixin:
    def note_export_start(self, match, query, body):
        directory = os.path.join(notes.data_dir_of(self.storage), "notes", "exports")
        os.makedirs(directory, exist_ok=True)
        _cleanup_exports(directory)
        job_id = uuid.uuid4().hex
        path = os.path.join(directory, f"note-export-{job_id}.zip")
        stop = threading.Event()
        def work():
            try:
                result = note_export.export_notes(
                    self.storage, path, should_stop=stop.is_set,
                    progress=lambda done, total: job_update(
                        job_id, percent=min(99, int(done * 100 / max(total, 1)))))
                if stop.is_set():
                    raise InterruptedError("笔记导出已取消")
                job_update(job_id, status="done", percent=100, result=result)
                return
            except InterruptedError:
                job_update(job_id, status="cancelled")
            except Exception as exc:
                log.exception("笔记导出失败")
                job_update(job_id, status="error", error=str(exc) or "导出失败")
            try:
                if os.path.exists(path):
                    os.remove(path)
            except OSError:
                log.exception("无法清理未完成的笔记导出文件 %s", path)

        worker = threading.Thread(target=work, name=f"note-export-{job_id[:8]}", daemon=True)
        job_put(job_id, {"tool": "note_export", "owner": os.path.abspath(self.storage.path),
                         "status": "running", "percent": 0, "started": time.time(),
                         "path": path, "stop": stop, "thread": worker})
        worker.start()
        return 200, {"job_id": job_id}

    def note_export_status(self, match, query, body):
        job = export_job(self.storage, match.group(1))
        return 200, {key: job.get(key) for key in ("status", "percent", "result", "error")}

    def note_export_cancel(self, match, query, body):
        job = export_job(self.storage, match.group(1))
        if job["status"] == "running":
            job["stop"].set()
        return 200, {"status": job["status"]}
