"""笔记导出任务门面：复用共享任务台账，归档逻辑在领域层。"""
import logging
import os
import shutil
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
        if not name.startswith("note-export-") or not name.endswith((".zip", ".md")):
            continue
        path = os.path.join(directory, name)
        try:
            if time.time() - os.path.getmtime(path) > 24 * 3600:
                os.remove(path)
        except OSError:
            log.warning("无法清理过期的笔记导出文件 %s", path, exc_info=True)


def _save_export(path, single, result, target):
    filename = result["filename"] if single else f"日迹笔记-{uuid.uuid4().hex[:12]}.zip"
    stem, ext = os.path.splitext(filename)
    destination = os.path.join(target, f"{stem}-{uuid.uuid4().hex[:8]}{ext}")
    created = False
    try:
        with open(path, "rb") as source, open(destination, "xb") as output:
            created = True
            shutil.copyfileobj(source, output)
    except OSError:
        if created:
            try:
                os.remove(destination)
            except OSError:
                log.warning("无法清理未完成的导出文件 %s", destination, exc_info=True)
        raise
    return destination


class NoteExportsApiMixin:
    def note_export_start(self, match, query, body):
        note_uids = (body or {}).get("note_uids")
        if note_uids is not None:
            if not isinstance(note_uids, list) or not note_uids or any(
                    not isinstance(uid, str) or not uid for uid in note_uids):
                raise ApiError(400, "请选择要导出的笔记")
            if any(not (note := self.storage.get_note(uid)) or note["deleted"] for uid in note_uids):
                raise ApiError(404, "所选笔记不存在或已删除")
        single = (body or {}).get("format") == "markdown"
        if single and (not note_uids or len(note_uids) != 1):
            raise ApiError(400, "单篇 Markdown 导出需要选择一篇笔记")
        target = str((body or {}).get("target_dir") or "").strip().strip('"')
        if target and not os.path.isdir(target):
            raise ApiError(400, "目标文件夹不存在，请重新选择")
        directory = os.path.join(notes.data_dir_of(self.storage), "notes", "exports")
        os.makedirs(directory, exist_ok=True)
        _cleanup_exports(directory)
        job_id = uuid.uuid4().hex
        path = os.path.join(directory, f"note-export-{job_id}.{'md' if single else 'zip'}")
        stop = threading.Event()
        def work():
            try:
                if single:
                    result = note_export.export_single_note(self.storage, path, note_uids[0])
                else:
                    export_options = {"note_uids": note_uids} if note_uids is not None else {}
                    result = note_export.export_notes(
                        self.storage, path, should_stop=stop.is_set, **export_options,
                        progress=lambda done, total: job_update(
                            job_id, percent=min(99, int(done * 100 / max(total, 1)))))
                if stop.is_set():
                    raise InterruptedError("笔记导出已取消")
                if target:
                    result["path"] = _save_export(path, single, result, target)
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
                         "path": path, "single": single, "stop": stop, "thread": worker})
        worker.start()
        return 200, {"job_id": job_id}

    def note_export_status(self, match, query, body):
        job = export_job(self.storage, match.group(1))
        return 200, {key: job.get(key) for key in ("status", "percent", "result", "error")}

    def note_export_save(self, match, query, body):
        job = export_job(self.storage, match.group(1))
        if job["status"] != "done" or not os.path.isfile(job["path"]):
            raise ApiError(409, "导出文件尚未准备好")
        target = str((body or {}).get("target_dir") or "").strip().strip('"')
        if not os.path.isdir(target):
            raise ApiError(400, "目标文件夹不存在，请重新选择")
        try:
            path = _save_export(job["path"], job.get("single"), job["result"], target)
        except OSError as exc:
            log.exception("保存笔记导出文件失败")
            raise ApiError(500, f"保存失败：{exc.strerror or exc}") from exc
        return 200, {"path": path}

    def note_export_cancel(self, match, query, body):
        job = export_job(self.storage, match.group(1))
        if job["status"] == "running":
            job["stop"].set()
        return 200, {"status": job["status"]}
