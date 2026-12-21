"""PDF 工具集 API：状态探测 / 一键安装 / 异步处理 / 进度 / 页面缩略图 / 结果保存。

处理与保存分离（对齐图片 AI / 音频工具）：处理产物只落临时目录
<data>/tmp/pdf-results/<job>/，前端预览走 /api/videos/file（数据目录内
天然放行）；用户点「保存」时经 /api/pdfs/save 复制进保存位置的
daymark-pdfs-日期 子文件夹。处理为异步任务（job_id + 轮询，与
视频/音频同款），页面缩略图（页级编辑）是同步端点。
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import time
import uuid
from datetime import date

from .common import ApiError
from ..media_tasks import MediaWork

log = logging.getLogger("vigil.pdfs")

_RESULT_TTL_SEC = 24 * 3600     # 临时结果保留一天，超期在下次处理前清理


class PdfsApiMixin:

    def _pdfs_default_output_dir(self) -> str:
        """保存位置默认目录：<data_dir>/pdfs（与 images/videos/audio 同级）。"""
        out = self.configured_output_dir("pdfs")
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
            active = self.storage.active_media_paths('pdf')
            for name in os.listdir(root):
                full = os.path.join(root, name)
                try:
                    if full not in active and now - os.path.getmtime(full) > _RESULT_TTL_SEC:
                        shutil.rmtree(full, ignore_errors=True)
                except OSError:
                    continue
        except Exception as e:
            log.debug("清理 PDF 临时结果目录失败（忽略）：%s", e)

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
            "ocr": pdf_tools.ocr_available(),
            "excel": pdf_tools.excel_available(),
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
            "ocr": ("rapidocr-onnxruntime",
                    pdf_tools.ocr_available,
                    "OCR 组件安装成功", "pip install rapidocr-onnxruntime"),
            "excel": ("openpyxl",
                      pdf_tools.excel_available,
                      "转 Excel 组件安装成功", "pip install openpyxl"),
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

    def pdfs_process(self, match, query, body, *, retry_of=None):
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
        options = body.get("options") or {}
        if not isinstance(options, dict):
            raise ApiError(400, "处理参数无效")
        self._pdfs_cleanup_tmp()
        job_id = uuid.uuid4().hex
        out_dir = os.path.join(self._pdfs_tmp_root(), job_id)
        work_body = {"tool": tool, "paths": paths, "options": options}
        secret_keys = {"user_pwd", "owner_pwd", "password"}
        safe_options = {key: value for key, value in options.items()
                        if key not in secret_keys}
        request = {**work_body, "options": safe_options}

        def process(progress):
            try:
                return pdf_tools.run(work_body, out_dir, progress=lambda frac: progress(int(15 + 80 * frac)))
            except Exception:
                if os.path.isdir(out_dir):
                    try:
                        shutil.rmtree(out_dir)
                    except OSError:
                        log.warning("无法清理失败的 PDF 任务目录 %s", out_dir, exc_info=True)
                raise

        return self._submit_media_work(MediaWork(job_id, "pdf", tool, request, out_dir), process, retry_of=retry_of)

    def pdfs_progress(self, match, query, body):
        return self._media_progress(query, "pdf")

    def pdfs_inspect(self, match, query, body):
        """轻量探测 PDF 元信息（页数/尺寸/加密/是否有文字层/书签数），供右舞台预览前展示。"""
        from ..tools import pdf_tools
        body = body or {}
        src = body.get("src") or ""
        try:
            info = pdf_tools.inspect_pdf(src)
        except pdf_tools.PdfToolsError as e:
            raise ApiError(e.status, e.message) from e
        return 200, info

    def pdfs_thumbs(self, match, query, body):
        """页级编辑缩略图：逐页渲染 JPEG 落临时目录，返回路径清单（同步）。"""
        from ..tools import pdf_tools
        body = body or {}
        src = body.get("src") or ""
        self._pdfs_cleanup_tmp()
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
