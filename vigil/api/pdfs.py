"""PDF 工具集 API：状态探测 / 一键安装 / 异步处理 / 进度 / 页面缩略图 / 结果保存。

处理与保存分离（对齐图片 AI / 音频工具）：处理产物只落临时目录
<data>/tmp/pdf-results/<job>/，前端预览走 /api/videos/file（数据目录内
天然放行）；用户点「保存」时经 /api/pdfs/save 复制进保存位置的
daymark-pdfs-日期 子文件夹。处理为异步任务（job_id + 轮询，与
视频/音频同款），页面缩略图（页级编辑）是同步端点。
"""
from __future__ import annotations

import os
import re
import shutil
import threading
import time
import uuid
from datetime import date

from .common import ApiError

_RESULT_TTL_SEC = 24 * 3600     # 临时结果保留一天，超期在下次处理前清理

# job_id -> {status, percent, error, result, tool, started}
_JOBS: dict = {}
_JOBS_LOCK = threading.Lock()
_JOB_TTL = 3600 * 6


def _job_put(job_id: str, data: dict) -> None:
    with _JOBS_LOCK:
        now = time.time()
        dead = [k for k, v in _JOBS.items() if now - v.get("started", now) > _JOB_TTL]
        for k in dead:
            _JOBS.pop(k, None)
        _JOBS[job_id] = data


def _job_get(job_id: str):
    with _JOBS_LOCK:
        return _JOBS.get(job_id)


def _job_update(job_id: str, **kw) -> None:
    with _JOBS_LOCK:
        if job_id in _JOBS:
            _JOBS[job_id].update(kw)


class PdfsApiMixin:

    def _pdfs_default_output_dir(self) -> str:
        """保存位置默认目录：<data_dir>/pdfs（与 images/videos/audio 同级）。"""
        path = getattr(self.storage, "path", "") or ""
        base = (os.path.dirname(os.path.abspath(path))
                if path != ":memory:" else os.path.join(os.path.expanduser("~"), ".daymark"))
        out = os.path.join(base, "pdfs")
        os.makedirs(out, exist_ok=True)
        return out

    def _pdfs_tmp_root(self) -> str:
        """临时结果根目录：<data>/tmp/pdf-results（含缩略图 thumbs-*）。"""
        return os.path.join(self.images_data_base_dir(), "tmp", "pdf-results")

    def _pdfs_cleanup_tmp(self) -> None:
        """清理超期临时结果目录。失败不打扰主流程。"""
        try:
            root = self._pdfs_tmp_root()
            if not os.path.isdir(root):
                return
            now = time.time()
            for name in os.listdir(root):
                full = os.path.join(root, name)
                try:
                    if now - os.path.getmtime(full) > _RESULT_TTL_SEC:
                        shutil.rmtree(full, ignore_errors=True)
                except OSError:
                    continue
        except Exception:
            pass

    def pdfs_status(self, match, query, body):
        """PyMuPDF 可用性 + 安装提示（页面据此显示一键安装条）。"""
        from ..tools import pdf_tools
        available = pdf_tools.fitz_available()
        version = ""
        if available:
            try:
                import pymupdf
                version = getattr(pymupdf, "__version__", "") or ""
            except Exception:
                version = ""
        return 200, {
            "available": available,
            "version": version,
            "word": pdf_tools.word_available(),
            "ppt": pdf_tools.ppt_available(),
            "hint": ("PyMuPDF 已就绪" if available
                     else "未安装 PyMuPDF，点「一键安装」后即可使用（无需重启）"),
        }

    def pdfs_install(self, match, query, body):
        """一键安装 PDF 组件（国内镜像链）：base=PyMuPDF；
        word=pdf2docx（转 Word）；ppt=python-pptx（转 PPT）。装完无需重启。"""
        import importlib.util
        from ..tools import pdf_tools
        target = str((body or {}).get("target") or "base")
        spec = {
            "base": ("pymupdf",
                     lambda: bool(importlib.util.find_spec("pymupdf")
                                  or importlib.util.find_spec("fitz")),
                     "PDF 支持已就绪", "pip install pymupdf"),
            "word": ("pdf2docx",
                     pdf_tools.word_available,
                     "转 Word 组件安装成功", "pip install pdf2docx"),
            "ppt": ("python-pptx",
                    pdf_tools.ppt_available,
                    "转 PPT 组件安装成功", "pip install python-pptx"),
        }.get(target)
        if spec is None:
            raise ApiError(400, f"未知的安装目标：{target}")
        pkg, check, ok_msg, manual = spec
        if check():
            return 200, {"ok": True, "message": ok_msg}
        from .. import deps
        log: list[str] = []
        ok = deps.pip_install(pkg, check=check, on_log=log.append)
        return 200, {
            "ok": ok,
            "log": "\n".join(log)[-2000:],
            "message": (ok_msg if ok
                        else f"安装失败，请手动执行：{manual}"),
        }

    def pdfs_process(self, match, query, body):
        """启动异步任务；立即返回 job_id。参数级错误同步 4xx。"""
        from ..tools import pdf_tools
        body = body or {}
        tool = str(body.get("tool") or "").strip()
        if tool not in pdf_tools.TOOLS:
            raise ApiError(400, f"不支持的工具：{tool}")
        paths = body.get("paths")
        if not isinstance(paths, list) or not paths:
            min_files = 2 if tool == "merge" else 1
            raise ApiError(400, f"请至少选择 {min_files} 个文件")
        self._pdfs_cleanup_tmp()
        out_dir = os.path.join(self._pdfs_tmp_root(), uuid.uuid4().hex)
        os.makedirs(out_dir, exist_ok=True)
        job_id = uuid.uuid4().hex
        _job_put(job_id, {
            "status": "running", "percent": 5, "error": None,
            "result": None, "tool": tool, "started": time.time(),
            "path": out_dir,
        })

        def _worker():
            def on_progress(frac):
                pct = int(max(15, min(95, 15 + 80.0 * max(0.0, min(1.0, frac)))))
                _job_update(job_id, percent=pct)

            try:
                result = pdf_tools.run(body, out_dir, progress=on_progress)
                _job_update(job_id, status="done", percent=100, result=result)
            except pdf_tools.PdfToolsError as e:
                shutil.rmtree(out_dir, ignore_errors=True)
                _job_update(job_id, status="error", percent=100, error=e.message)
            except Exception as e:  # noqa: BLE001
                shutil.rmtree(out_dir, ignore_errors=True)
                _job_update(job_id, status="error", percent=100,
                            error=str(e) or "处理失败")

        threading.Thread(target=_worker, name=f"pdf-job-{job_id[:8]}",
                         daemon=True).start()
        return 200, {"job_id": job_id, "status": "running",
                     "percent": 5, "async": True, "path": out_dir}

    def pdfs_progress(self, match, query, body):
        job_id = (query.get("job_id") or [""])[0]
        if not job_id:
            raise ApiError(400, "缺少 job_id")
        job = _job_get(job_id)
        if not job:
            raise ApiError(404, "任务不存在或已过期")
        out = {
            "job_id": job_id,
            "status": job.get("status"),
            "percent": job.get("percent", 0),
            "path": job.get("path"),
        }
        if job.get("error"):
            out["error"] = job["error"]
        if job.get("result") is not None:
            out["result"] = job["result"]
        return 200, out

    def pdfs_thumbs(self, match, query, body):
        """页级编辑缩略图：逐页渲染 JPEG 落临时目录，返回路径清单（同步）。"""
        from ..tools import pdf_tools
        body = body or {}
        src = body.get("src") or ""
        try:
            paths = pdf_tools._validate_paths([src])
            thumbs = pdf_tools.page_thumbs(
                paths[0], os.path.join(self._pdfs_tmp_root(), f"thumbs-{uuid.uuid4().hex}"))
        except pdf_tools.PdfToolsError as e:
            raise ApiError(e.status, e.message) from e
        return 200, {"ok": True, "count": len(thumbs), "pages": thumbs}

    def pdfs_save(self, match, query, body):
        """把临时处理结果真正写入保存位置：items[].path 必须位于
        tmp/pdf-results 之下（防任意文件复制），落到
        保存位置/daymark-pdfs-日期/ 子文件夹，同名自动加序号。"""
        body = body or {}
        items = body.get("items")
        if not isinstance(items, list) or not items:
            raise ApiError(400, "没有可保存的结果")
        tmp_root = os.path.abspath(self._pdfs_tmp_root())
        target_dir = str(body.get("target_dir") or "").strip().strip('"')
        if not target_dir:
            target_dir = self._pdfs_default_output_dir()
        if not os.path.isdir(target_dir):
            try:
                os.makedirs(target_dir, exist_ok=True)
            except OSError as e:
                raise ApiError(500, f"无法创建保存位置：{e}") from e
        dest_dir = os.path.join(target_dir, f"daymark-pdfs-{date.today().isoformat()}")
        os.makedirs(dest_dir, exist_ok=True)

        saved = []
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                raise ApiError(400, "结果列表格式无效")
            src = os.path.abspath(os.path.expanduser(str(item.get("path") or "")))
            if not src.startswith(tmp_root + os.sep):
                raise ApiError(400, f"第 {i + 1} 项不是本次处理的临时结果")
            if not os.path.isfile(src):
                raise ApiError(404, f"临时结果已过期或不存在：{os.path.basename(src)}")
            name = re.sub(r'[<>:"|?*\x00-\x1f]', "_",
                          os.path.basename(str(item.get("name") or os.path.basename(src))))
            stem, ext = os.path.splitext(name)
            dest = os.path.join(dest_dir, name)
            n = 2
            while os.path.exists(dest):
                dest = os.path.join(dest_dir, f"{stem}-{n}{ext}")
                n += 1
            shutil.copyfile(src, dest)
            saved.append({"name": os.path.basename(dest), "path": dest})
        return 200, {"ok": True, "path": dest_dir, "saved": saved,
                     "saved_bytes": sum(os.path.getsize(s["path"]) for s in saved)}
