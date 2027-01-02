"""HTTP 流式/文件路由：剪贴板图、笔记附件、视频、对比上传、头像、徽章、静态资源。

从 app.py Handler 抽出为 Mixin，保持方法名不变，Handler 继合后 _api/_dispatch 调用方式不变。
语义约束（Range/206、411/413、close_connection、缓存头）必须与抽出前完全一致。
"""
from __future__ import annotations

import logging
import io
import os
import re
import shutil
import tempfile
import threading
import time
from urllib.parse import quote

from .api import ApiError
from .monitor_rules import overall_state
from .web_pages import CONTENT_TYPES, STATIC_DIR, badge_svg

log = logging.getLogger("vigil.web")

# ---- 用户内容响应的统一安全头（应用源内 XSS 面，2026-10 修复）----
# 用户可控内容（笔记附件 / 文件流 / 上传件）从应用同源内联返回：顶层导航到
# .svg/.xml/.html 直链时，脚本会在 127.0.0.1 源内执行，可 fetch('/api/settings')
# 取明文 Key 外发——绕过整套鉴权/跨站防线。所以这类响应一律加
# X-Content-Type-Options: nosniff + Content-Security-Policy: sandbox，可执行
# MIME/扩展名再强制 Content-Disposition: attachment（<img src> 渲染不受
# attachment 影响，图片内嵌预览不坏；坏的只是顶层导航 = 攻击面）。
# /badge*.svg 是自家生成的，不在此列；API 的 JSON 响应也不动。
_EXECUTABLE_MIMES = frozenset((
    "image/svg+xml", "text/xml", "application/xml", "text/xsl",
    "application/xslt+xml", "text/html", "application/xhtml+xml",
    "text/javascript", "application/javascript", "application/x-javascript",
    "text/vbscript", "application/x-vbs", "application/hta",
))
# 扩展名兜底：有的分支按扩展名给 text/plain（file_manager.mime_for 的 .xml/.html），
# 光看 MIME 会漏，顶层导航时浏览器照样按扩展名当 HTML/XML 解析
_EXECUTABLE_EXTS = frozenset((
    ".svg", ".svgz", ".xml", ".xsl", ".xslt", ".html", ".htm", ".xhtml",
    ".xht", ".mhtml", ".mht", ".shtml", ".js", ".mjs", ".hta",
))


def _is_executable_content(ctype: str, name: str) -> bool:
    mime = str(ctype or "").split(";")[0].strip().lower()
    if mime in _EXECUTABLE_MIMES:
        return True
    return os.path.splitext(str(name or ""))[1].lower() in _EXECUTABLE_EXTS


# Vite 产物形如 main-CODhFZ02.js / useBreakpoint-C6NxL4-W.js：文件名带内容 hash，
# 内容一变名字就变。只认 assets/ 下的——手写静态文件（favicon、logo）是**同名覆盖**，
# 用 immutable 会让用户发版后一年都看不到新图标。hash 段按 8 位宽松匹配（可能含 - _）。
_HASHED_ASSET = re.compile(r"^assets/.+-[A-Za-z0-9_-]{8}\.[A-Za-z0-9]+$")


def _static_cache_policy(rel: str, ext: str) -> tuple:
    """静态资源的 (Cache-Control, 是否支持 ETag/304)。

    三档，对应三种失效语义：
    - HTML 入口 no-store：绝不能缓存，否则发版后旧 HTML 会继续引用已删除的
      hash 资源，表现成「改了没生效」或白屏。
    - 带 hash 的产物 immutable：名字即内容指纹，可以缓存到天荒地老。
    - 其余 no-cache：每次用 ETag 回源校验，没变就 304，而不是每次重传。
    """
    if ext == ".html":
        return "no-store", False
    if _HASHED_ASSET.match(rel):
        return "public, max-age=31536000, immutable", True
    return "no-cache", True


def _image_content_type(data: bytes) -> str:
    """Return a safe image MIME type from its file signature."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "application/octet-stream"


class FileStreamsMixin:
    """文件与二进制响应路由；依赖 Handler 提供的 send_response/end_headers/wfile/_send_html 等。"""

    def _media_task_download(self, task_id, index):
        from .api.media_tasks import media_result_entry

        task = self.app.storage.get_media_task(task_id)
        entry = media_result_entry(task, index) if task else None
        if entry is None or not entry[0].is_file():
            return self._send_json(404, {'error': '任务文件已过期或不存在'})
        return self._attachment_download(entry[0], entry[1])

    def _inbox_asset_download(self, item_id, position):
        from .inbox import attachment_file
        asset = attachment_file(self.app.storage, item_id, position)
        if asset is None:
            return self._send_json(404, {'error': '收件图片已不存在'})
        return self._attachment_download(*asset)

    def _proxy_cert_download(self, query):
        from pathlib import Path
        from .tools import proxy_sys
        data_dir = os.path.dirname(os.path.abspath(self.app.storage.path))
        info = proxy_sys.ensure_ca_cert(data_dir)
        fmt = str((query.get("fmt") or ["pem"])[0] or "pem").strip().lower()
        target = info.get("cer_path") if fmt == "cer" else info.get("pem_path")
        if not target or not os.path.isfile(target):
            return self._send_json(404, {"error": info.get("error") or "CA 证书尚未生成"})
        ext = ".cer" if fmt == "cer" else ".pem"
        return self._attachment_download(Path(target), f"daymark-proxy-ca{ext}")

    def _attachment_download(self, path, name):
        try:
            source = path.open('rb')
        except OSError:
            log.debug('打开下载文件失败：%s', path, exc_info=True)
            return self._send_json(404, {'error': '文件无法读取'})
        with source:
            self.send_response(200)
            self.send_header('Content-Type', 'application/octet-stream')
            self.send_header('Content-Length', str(os.fstat(source.fileno()).st_size))
            self.send_header('Content-Disposition', self._user_content_headers(
                'application/octet-stream', name, force_attachment=True))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            shutil.copyfileobj(source, self.wfile, 1024 * 1024)

    def _note_export_download(self, job_id):
        from .api.note_exports import export_job
        try:
            job = export_job(self.app.storage, job_id)
        except ApiError as exc:
            return self._send_json(exc.status, {"error": exc.message})
        path = job["path"]
        if job["status"] != "done" or not os.path.isfile(path):
            return self._send_json(404, {"error": "导出文件尚未完成或已过期"})
        self.send_response(200)
        self.send_header("Content-Type", "text/markdown; charset=utf-8" if job.get("single") else "application/zip")
        self.send_header("Content-Length", str(os.path.getsize(path)))
        filename = job["result"]["filename"] if job.get("single") else "daymark-notes.zip"
        self.send_header("Content-Disposition", self._attachment_header(filename))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with open(path, "rb") as source:
            while True:
                block = source.read(1024 * 1024)
                if not block:
                    break
                self.wfile.write(block)

    # ---------- 用户内容安全头（唯一实现，各分支调用）----------

    @staticmethod
    def _attachment_header(name: str) -> str:
        """Content-Disposition: attachment 的值。HTTP 头只允许 latin-1，中文名走
        RFC 5987 filename*；去掉 CR/LF 等控制字符防头注入（全仓唯一实现）。"""
        safe = "".join(ch for ch in str(name or "")
                       if ch.isprintable() and ch not in '"\\')
        ascii_name = safe.encode("ascii", "ignore").decode() or "file"
        return (f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''"
                f"{quote(safe)}")

    def _user_content_headers(self, ctype: str, name: str = "",
                              force_attachment: bool = False) -> str:
        """用户内容响应的统一安全头，返回要设的 Content-Disposition 值（空串 = 内联）。
        为什么加这两个头见模块头 _EXECUTABLE_MIMES 的注释。"""
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "sandbox")
        if force_attachment or _is_executable_content(ctype, name):
            return self._attachment_header(name or "file")
        return ""

    # ---------- 剪贴板图片 ----------

    def _clipboard_image(self, cid: int, variant=""):
        item = self.app.storage.get_clipboard_item(cid)
        # kind=image 是捕获的图片副本；files/video 条目的 file 字段是图片文件的预览图
        if not item or not item["file"]:
            return self._send_html(404, "not found")
        from .clipboard import _path_payload, clipboard_file_abspath, thumbnail_bytes
        full = clipboard_file_abspath(self.app.storage, item["file"])
        mime = "image/png"
        if variant == "original" and item["kind"] == "image":
            import mimetypes
            paths = _path_payload(item)
            if paths and len(paths) == 1:
                original = paths[0]
                original_mime = mimetypes.guess_type(original)[0]
                if (original_mime in {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"}
                        and os.path.isabs(original) and os.path.isfile(original)):
                    full, mime = original, original_mime
        if not full or not os.path.isfile(full):
            return self._send_html(404, "not found")
        if variant == "thumb":
            try:
                data = thumbnail_bytes(full)
            except (ImportError, OSError, ValueError):
                log.debug("剪贴板缩略图不可用，使用已有预览", exc_info=True)
            else:
                return self._send_clipboard_preview(io.BytesIO(data), len(data), mime)
        with open(full, "rb") as f:
            return self._send_clipboard_preview(f, os.fstat(f.fileno()).st_size, mime)

    def _send_clipboard_preview(self, stream, length, mime):
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self._user_content_headers(mime)
        self.end_headers()
        shutil.copyfileobj(stream, self.wfile)

    def _memory_frame(self, fid: int):
        """屏幕记忆帧 JPEG。帧文件不可变（清理只会整文件删除），
        允许长缓存——浏览时间线时缩略图不再回源。"""
        from . import memory_tools
        full = memory_tools.frame_abspath(self.app.storage, fid)
        if not full:
            return self._send_html(404, "not found")
        try:
            with open(full, "rb") as f:
                data = f.read()
        except OSError:
            return self._send_html(404, "not found")
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=86400")
        self._user_content_headers("image/jpeg")
        self.end_headers()
        self.wfile.write(data)

    def _image_draft_upload(self, query):
        from .tools import image_workspace as draft
        from .tools.image_tools import ImageToolsError

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length，无法接收图片"})
        try:
            with draft.workspace(self.app.api.image_workspace_root(),
                                 (query.get("session") or [""])[0], create=True) as folder:
                result = draft.upload(folder, (query.get("name") or [""])[0], self.rfile, length)
            return self._send_json(200, result)
        except ImageToolsError as exc:
            self.close_connection = True
            return self._send_json(exc.status, {"error": exc.message})

    def _image_draft_file(self, query):
        from datetime import date
        from .tools import image_workspace as draft
        from .tools.image_tools import ImageToolsError

        ref = (query.get("ref") or [""])[0]
        kind = (query.get("kind") or ["preview"])[0]
        try:
            with draft.workspace(self.app.api.image_workspace_root(), (query.get("session") or [""])[0]) as folder:
                draft._key(ref)
                ctype, name = "image/png", "preview.png"
                if kind == "zip":
                    path = folder / f"{ref}.zip"
                    ctype, name = "application/zip", f"daymark-images-{date.today().isoformat()}.zip"
                elif kind == "alpha":
                    path = folder / f"preview-alpha-{ref}.png"
                elif kind == "animation":
                    node = draft._node(folder, ref)
                    if not draft.describe(folder, ref, node)["url"].endswith("&kind=animation"):
                        raise ImageToolsError(400, "该图片没有动画预览")
                    path = draft._source(folder, node)
                    ctype, name = "image/gif", "preview.gif"
                elif kind in ("preview", "thumb"):
                    path = draft.preview(folder, ref, thumb=kind == "thumb")
                else:
                    raise ImageToolsError(400, "未知预览类型")
                with path.open("rb") as stream:
                    self.send_response(200)
                    self.send_header("Content-Type", ctype)
                    self.send_header("Content-Length", str(os.fstat(stream.fileno()).st_size))
                    self.send_header("Cache-Control", "private, max-age=1800" if kind != "zip" else "no-store")
                    self._user_content_headers(ctype, name)
                    if kind == "zip":
                        self.send_header("Content-Disposition", self._attachment_header(name))
                    self.end_headers()
                    shutil.copyfileobj(stream, self.wfile, 256 * 1024)
        except FileNotFoundError:
            self._send_json(404, {"error": "临时文件已过期，请重新生成"})
        except ImageToolsError as exc:
            self._send_json(exc.status, {"error": exc.message})

    def _video_import(self, query: dict):
        """POST /api/videos/import?name=clip.mp4 — body 为裸字节，流式落盘。
        桌面拖放拿不到绝对路径时，前端把 File 传到本机服务换回 path。
        写入系统临时目录，避免在输出 videos/ 下留下 _import。"""
        from .tools import video_tools
        name = (query.get("name") or [""])[0]
        try:
            safe = video_tools.safe_import_name(name)
        except video_tools.VideoToolsError as e:
            # body 可能已在途，不读完必须断链
            self.close_connection = True
            return self._send_json(e.status, {"error": e.message})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length，无法接收文件"})
        if length > video_tools.VIDEO_IMPORT_MAX:
            self.close_connection = True
            gb = video_tools.VIDEO_IMPORT_MAX // (1024 ** 3)
            return self._send_json(413, {"error": f"视频超过导入上限 {gb}GB"})
        from pathlib import Path
        from .tools import media_scratch

        root = Path(self._data_dir()) / "tmp" / "vigil-import"
        received = 0
        try:
            with media_scratch.import_file(root, safe, length, self.app.storage.active_media_inputs()) as final:
                part = final.with_suffix(final.suffix + ".part")
                with part.open("wb") as out:
                    while received < length:
                        block = self.rfile.read(min(1024 * 1024, length - received))
                        if not block:
                            raise ConnectionError("客户端中断了上传")
                        out.write(block)
                        received += len(block)
                os.replace(part, final)
        except video_tools.VideoToolsError as exc:
            self.close_connection = True
            return self._send_json(exc.status, {"error": exc.message})
        except (ConnectionError, OSError) as exc:
            self.close_connection = True
            status = 400 if isinstance(exc, ConnectionError) else 500
            return self._send_json(status, {"error": f"导入接收失败：{exc}"})
        return self._send_json(200, {
            "ok": True, "path": str(final), "name": final.name, "bytes": received,
        })

    def _video_frame_file(self, query):
        from pathlib import Path
        from .tools import media_scratch

        key = (query.get("key") or [""])[0]
        name = (query.get("name") or [""])[0]
        if not re.fullmatch(r"[0-9a-f]{64}", key) or not re.fullmatch(r"[0-9]+[.]jpg", name):
            return self._send_json(400, {"error": "视频缩略图引用无效"})
        try:
            with media_scratch.open_frame(Path(self._data_dir()) / "tmp" / "video-frames", key, name) as stream:
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(os.fstat(stream.fileno()).st_size))
                self.send_header("Cache-Control", "private, max-age=1800")
                self._user_content_headers("image/jpeg", name)
                self.end_headers()
                shutil.copyfileobj(stream, self.wfile, 64 * 1024)
        except FileNotFoundError:
            return self._send_json(404, {"error": "视频缩略图已过期"})

    def _note_file_put(self, query: dict):
        """笔记附件上传：body 是文件裸字节，1MiB 块流式落盘到 notes/tmp 再交入库。
        必须自己处理 Content-Length 缺失/超限——keep-alive 下没读完的 body 会
        打乱下一个请求的解析，表现成偶发 400 或连接挂死。"""
        from . import notes as notes_mod
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length，无法接收文件"})
        if length > notes_mod.NOTE_FILE_MAX:
            self.close_connection = True   # 不读完就关连接，避免残留字节污染后续请求
            return self._send_json(413, {"error": "文件超过单附件上限 2GB"})
        import uuid
        tmp = os.path.join(notes_mod.tmp_dir(self.app.storage),
                           f"up-{uuid.uuid4().hex}.part")
        received = 0
        try:
            with open(tmp, "wb") as f:
                while received < length:
                    block = self.rfile.read(min(1024 * 1024, length - received))
                    if not block:
                        raise ConnectionError("客户端中断了上传")
                    f.write(block)
                    received += len(block)
        except (ConnectionError, OSError) as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            self.close_connection = True
            code = 400 if isinstance(e, ConnectionError) else 500
            return self._send_json(code, {"error": f"上传接收失败：{e}"})
        try:
            status, data = self.app.api.note_file_save(query, tmp)
        except ApiError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return self._send_json(e.status, {"error": e.message})
        except Exception:
            log.exception("附件入库失败")
            try:
                os.remove(tmp)
            except OSError:
                pass
            return self._send_json(500, {"error": "附件入库失败"})
        self._send_json(status, data)

    def _note_file(self, sha: str, query: dict):
        """笔记附件读取。Range/206 必须实现，否则 WebView2 的 <video> 拖进度条
        会发 Range 请求拿到 200 全量，表现成"一拖就从头下载"。
        内容寻址文件可以永久缓存（immutable + ETag=sha），别学剪贴板图的 no-store。"""
        from . import notes as notes_mod
        blob = self.app.storage.get_blob(sha)
        if not blob:
            return self._send_json(404, {"error": "附件不存在"})
        full = notes_mod.blob_abspath(self.app.storage, blob["rel_path"])
        if not full or not os.path.isfile(full):
            return self._send_json(404, {
                "error": "文件还没有下载到本机，请在附件卡片上点「拉取」",
                "download_state": blob["download_state"], "size": blob["size"]})
        size = os.path.getsize(full)

        if self.headers.get("If-None-Match") == f'"{sha}"':
            self.send_response(304)
            self.send_header("ETag", f'"{sha}"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        start, end, partial = 0, size - 1, False
        rng = re.match(r"bytes=(\d*)-(\d*)$", (self.headers.get("Range") or "").strip())
        if rng and size > 0:
            a, b = rng.group(1), rng.group(2)
            if a:
                start = int(a)
                if b:
                    end = min(int(b), size - 1)
            elif b:   # bytes=-N：最后 N 字节
                start = max(0, size - int(b))
            partial = True
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

        ctype = blob["mime"] or notes_mod.sniff_mime(b"", blob["ext"])
        name = os.path.basename(str((query.get("name") or [""])[0]))[:120]
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(end - start + 1))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", f'"{sha}"')
        self.send_header("Cache-Control", "private, max-age=31536000, immutable")
        # 用户附件（含 .svg 这类合法图片附件）统一安全头；可执行内容强制 attachment
        force_dl = (query.get("download") or [""])[0] in ("1", "true")
        disp = self._user_content_headers(
            ctype, name or ("file" + str(blob.get("ext") or "")),
            force_attachment=force_dl)
        if disp:
            self.send_header("Content-Disposition", disp)
        self.end_headers()
        try:
            with open(full, "rb") as f:
                f.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    block = f.read(min(1024 * 1024, remaining))
                    if not block:
                        break
                    self.wfile.write(block)
                    remaining -= len(block)
        except Exception as e:
            if self._is_client_abort(e):
                self._client_abort = True
                self.close_connection = True   # 播放器拿着够用的分片就走了，属正常
                return
            raise

    _VIDEO_MIME = {
        ".mp4": "video/mp4",
        ".m4v": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".mkv": "video/x-matroska",
        ".avi": "video/x-msvideo",
        ".ts": "video/mp2t",
        ".flv": "video/x-flv",
        ".wmv": "video/x-ms-wmv",
        # 封面图预览复用同一路径流（Range 对图片无害）
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
        # 音频（剪辑 BGM 预览）
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".wav": "audio/wav",
        ".aac": "audio/aac",
        ".flac": "audio/flac",
        ".opus": "audio/ogg",
        ".ogg": "audio/ogg",
        ".wma": "audio/x-ms-wma",
        # 文档（对比页预览：docx-preview 直接取 URL 渲染）
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".txt": "text/plain; charset=utf-8",
        ".md": "text/plain; charset=utf-8",
        ".csv": "text/plain; charset=utf-8",
        ".log": "text/plain; charset=utf-8",
        ".json": "application/json",
        ".xml": "text/xml; charset=utf-8",
    }

    # 会话级允许文件：用户通过原生对话框/拖放**主动选择的单个文件**。
    # 只登记文件本身、不登记父目录——目录级白名单等于把该目录下所有白名单
    # 扩展名（含 .txt/.json/.log 等文本类）的文件一并开放读，一次点击就换走
    # 一个目录的读权限，暴露面太大。
    # 进程生命周期内有效，重启即清空（不持久放宽任意读）；另加 TTL 与容量
    # 上限，避免长期运行后无限累积。
    _user_files: dict = {}          # normcase(abspath) -> 登记时刻(ms)
    _user_files_lock = threading.Lock()
    _USER_FILES_MAX = 256
    _USER_FILE_TTL_MS = 6 * 3600 * 1000

    @staticmethod
    def _path_key(path: str) -> str:
        """白名单键：绝对路径 + normcase（Windows 上统一大小写与分隔符）。"""
        return os.path.normcase(os.path.realpath(os.path.expanduser(path)))

    @classmethod
    def allow_user_path(cls, path: str):
        """前端拿到用户主动选择的本地路径后调用：该文件进入本会话媒体白名单。

        只收已存在的文件；目录/不存在的路径一律忽略（拒绝"登记一个目录、
        再读目录下任意文件"的用法）。
        """
        try:
            p = os.path.abspath(os.path.expanduser(
                str(path or "").strip().strip('"')))
            if not p or not os.path.isfile(p):
                return
            key = cls._path_key(p)
            now = time.time() * 1000
            with cls._user_files_lock:
                cls._user_files[key] = now
                if len(cls._user_files) > cls._USER_FILES_MAX:
                    alive = {k: v for k, v in cls._user_files.items()
                             if now - v <= cls._USER_FILE_TTL_MS}
                    cls._user_files = alive
                    if len(alive) > cls._USER_FILES_MAX:
                        # 仍超限：丢最早登记的那些（dict 保持插入序）
                        for k in list(alive)[:len(alive) - cls._USER_FILES_MAX]:
                            cls._user_files.pop(k, None)
        except OSError:
            pass

    @classmethod
    def _user_file_allowed(cls, full: str) -> bool:
        with cls._user_files_lock:
            seen = cls._user_files.get(cls._path_key(full))
        return seen is not None and time.time() * 1000 - seen <= cls._USER_FILE_TTL_MS

    def _video_file_allowed(self, full: str) -> bool:
        """媒体流只开放：数据目录 / 系统临时导入目录 / 用户本会话主动选择的
        **具体文件**（原生对话框/拖放）。防的是路径探测，不拦用户亲手选的文件。"""
        try:
            base = os.path.dirname(os.path.abspath(self.app.storage.path))
        except Exception:
            return False
        if not base or base == ":memory:":
            return False
        base = os.path.abspath(base)
        full = os.path.abspath(full)
        if full == base or full.startswith(base + os.sep):
            return True
        for extra in (
            os.path.join(base, "videos"),
            os.path.join(base, "images"),
            os.path.join(tempfile.gettempdir(), "vigil-import"),
        ):
            extra = os.path.abspath(extra)
            if full == extra or full.startswith(extra + os.sep):
                return True
        return self._user_file_allowed(full)

    def _record_file(self, query: dict):
        """仅凭录制库 ID 读取，支持自定义输出目录，不放开目录权限。"""
        row = self.app.storage.get_capture((query.get("id") or [""])[0])
        if not row or not str(row["path"]).lower().endswith(".mp4"):
            return self._send_json(404, {"error": "录像不存在"})
        return self._stream_video(row["path"])

    def _video_file(self, query: dict):
        """按本地绝对路径流式返回视频/封面图（Range/206）。仅限应用数据目录内。"""
        raw = str((query.get("path") or [""])[0] or "").strip().strip('"')
        if not raw:
            return self._send_json(400, {"error": "缺少 path"})
        full = os.path.abspath(os.path.expanduser(raw))
        if not self._video_file_allowed(full):
            return self._send_json(403, {"error": "只允许读取应用数据目录内的文件"})
        return self._stream_video(full)

    def _stream_video(self, full):
        from pathlib import Path
        from .tools import media_scratch
        tmp = Path(self._data_dir()) / "tmp"
        media_scratch.touch_source(tmp / "vigil-import", full)
        media_scratch.touch_source(tmp / "audio-results", full)
        if not os.path.isfile(full):
            return self._send_json(404, {"error": "文件不存在"})
        ext = os.path.splitext(full)[1].lower()
        if ext not in self._VIDEO_MIME:
            return self._send_json(400, {"error": f"不支持的视频格式：{ext or '无扩展名'}"})
        size = os.path.getsize(full)
        if size <= 0:
            return self._send_json(422, {"error": "视频文件为空"})

        start, end, partial = 0, size - 1, False
        range_hdr = (self.headers.get("Range") or "").strip()
        if range_hdr:
            rng = re.match(r"bytes=(\d*)-(\d*)$", range_hdr)
            if not rng:
                return self._send_json(400, {"error": "无效的 Range 请求"})
            a, b = rng.group(1), rng.group(2)
            try:
                if a:
                    start = int(a)
                    if b:
                        end = min(int(b), size - 1)
                elif b:
                    start = max(0, size - int(b))
            except ValueError:
                return self._send_json(400, {"error": "无效的 Range 请求"})
            partial = True
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", self._VIDEO_MIME[ext])
        self.send_header("Content-Length", str(end - start + 1))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Accept-Ranges", "bytes")
        # 本地路径会变（换文件/重命名），不要长缓存
        self.send_header("Cache-Control", "no-store")
        # 媒体流也是用户内容（_VIDEO_MIME 里有 .xml 这类可执行 MIME）→ 统一安全头
        disp = self._user_content_headers(self._VIDEO_MIME[ext],
                                          os.path.basename(full))
        if disp:
            self.send_header("Content-Disposition", disp)
        self.end_headers()
        try:
            with open(full, "rb") as f:
                f.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    block = f.read(min(1024 * 1024, remaining))
                    if not block:
                        break
                    self.wfile.write(block)
                    remaining -= len(block)
        except Exception as e:
            # 播放器拖进度/关预览会掐连接（WinError 10053 等）——预期行为
            if self._is_client_abort(e):
                self._client_abort = True
                self.close_connection = True
                return
            raise

    # ---------- 文件管理（FilesPage）：原始流 / PDF 页渲染 ----------

    # 本会话浏览过的目录：文件页每列一个目录就登记一次，预览接口据此放行。
    # 比 _user_files（逐文件白名单）宽一档——「浏览目录」本身就是用户主动选择；
    # 仍挡跨站探测：恶意页面拿不到用户没在应用里看过的路径。同样带 TTL 与上限。
    _fm_dirs: dict = {}             # normcase(目录) -> 登记时刻(ms)
    _fm_dirs_lock = threading.Lock()
    _FM_DIRS_MAX = 512
    _FM_DIR_TTL_MS = 6 * 3600 * 1000

    @classmethod
    def allow_fm_dir(cls, path: str):
        """登记浏览过的目录（只收存在的目录；登记是尽力而为，失败只留痕）。
        键去掉结尾分隔符（盘根 C:\\ 与 C: 归一），前缀匹配才不会漏。"""
        try:
            p = os.path.abspath(os.path.expanduser(str(path or "").strip().strip('"')))
            if not p or not os.path.isdir(p):
                return
            key = os.path.normcase(p.rstrip("\\/"))
            now = time.time() * 1000
            with cls._fm_dirs_lock:
                cls._fm_dirs[key] = now
                if len(cls._fm_dirs) > cls._FM_DIRS_MAX:
                    alive = {k: v for k, v in cls._fm_dirs.items()
                             if now - v <= cls._FM_DIR_TTL_MS}
                    cls._fm_dirs = alive
                    if len(alive) > cls._FM_DIRS_MAX:
                        for k in list(alive)[:len(alive) - cls._FM_DIRS_MAX]:
                            cls._fm_dirs.pop(k, None)
        except OSError as e:
            log.debug("文件页目录登记跳过（%s）：%s", path, e)

    @classmethod
    def fm_dir_allowed(cls, full: str) -> bool:
        fk = os.path.normcase(os.path.abspath(full).rstrip("\\/"))
        now = time.time() * 1000
        with cls._fm_dirs_lock:
            dirs = [d for d, t in cls._fm_dirs.items() if now - t <= cls._FM_DIR_TTL_MS]
        return any(fk == d or fk.startswith(d + os.sep) for d in dirs)

    @classmethod
    def files_read_allowed(cls, full: str, data_dir: str = "") -> bool:
        """文件管理读放行：数据目录 / 导入临时目录 / 用户选过的单个文件 /
        本会话浏览过的目录（files API 与流式分支共用这一处判定）。"""
        full = cls._path_key(full)
        if data_dir:
            base = cls._path_key(data_dir)
            if full == base or full.startswith(base + os.sep):
                return True
        imp = cls._path_key(os.path.join(tempfile.gettempdir(), "vigil-import"))
        if full.startswith(imp + os.sep):
            return True
        if cls._user_file_allowed(full):
            return True
        return cls.fm_dir_allowed(full)

    def _data_dir(self) -> str:
        path = str(getattr(self.app.storage, "path", "") or "")
        if not path or path == ":memory:":
            return ""
        return os.path.dirname(os.path.abspath(path))

    def _files_raw(self, query: dict):
        """文件页按绝对路径流式返回文件（Range/206；图片/音视频/PDF 内嵌预览都走它）。

        与 /api/videos/file 的差别在放行口径：允许「本会话浏览过的目录」下的
        文件——文件页的核心就是任意浏览，逐文件白名单会让预览不可用；放行名单
        仍挡跨站探测。缓存一律 no-store：本地路径会随改名/移动失效。"""
        from .tools import file_manager
        raw = str((query.get("path") or [""])[0] or "").strip().strip('"')
        if not raw:
            return self._send_json(400, {"error": "缺少 path"})
        full = os.path.abspath(os.path.expanduser(raw))
        if not self.files_read_allowed(full, self._data_dir()):
            return self._send_json(403, {"error": "路径未放行：请先在文件页浏览该文件所在目录"})
        if not os.path.isfile(full):
            return self._send_json(404, {"error": "文件不存在"})
        if query.get("preview") == ["office"]:
            try:
                file_manager.check_office_budget(full, rich=True)
            except file_manager.FileManagerError as exc:
                return self._send_json(exc.status, {"error": exc.message})
        if query.get("preview") == ["image"]:
            from .tools.preview_data import image_preview
            try:
                data = image_preview(full)
            except Exception as exc:
                return self._send_json(400, {"error": f"图片预览失败：{exc}"})
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self._user_content_headers("image/png")
            self.end_headers()
            self.wfile.write(data)
            return
        size = os.path.getsize(full)

        start, end, partial = 0, size - 1, False
        range_hdr = (self.headers.get("Range") or "").strip()
        if range_hdr and size > 0:
            rng = re.match(r"bytes=(\d*)-(\d*)$", range_hdr)
            if not rng:
                return self._send_json(400, {"error": "无效的 Range 请求"})
            a, b = rng.group(1), rng.group(2)
            try:
                if a:
                    start = int(a)
                    if b:
                        end = min(int(b), size - 1)
                elif b:
                    start = max(0, size - int(b))
            except ValueError:
                return self._send_json(400, {"error": "无效的 Range 请求"})
            partial = True
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

        self.send_response(206 if partial else 200)
        ctype = file_manager.mime_for(os.path.basename(full))
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(max(0, end - start + 1)))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        # 文件页任意文件流 = 最大的用户内容面：.svg/.xml/.html 一律强制 attachment
        disp = self._user_content_headers(ctype, os.path.basename(full))
        if disp:
            self.send_header("Content-Disposition", disp)
        self.end_headers()
        remaining = end - start + 1
        if remaining <= 0:
            return
        try:
            with open(full, "rb") as f:
                f.seek(start)
                while remaining > 0:
                    block = f.read(min(1024 * 1024, remaining))
                    if not block:
                        break
                    self.wfile.write(block)
                    remaining -= len(block)
        except Exception as e:
            # 播放器/图片预览中途掐连接是预期行为（与 _video_file 同款处理）
            if self._is_client_abort(e):
                self._client_abort = True
                self.close_connection = True
                return
            raise

    def _files_thumb(self, query: dict):
        """文件页图片缩略图（磁盘缓存 256MB，避免网格与检视栏加载全尺寸原图）。"""
        from pathlib import Path
        from .tools import media_scratch

        raw = str((query.get("path") or [""])[0] or "").strip().strip('"')
        if not raw:
            return self._send_json(400, {"error": "缺少 path"})
        full = os.path.abspath(os.path.expanduser(raw))
        if not self.files_read_allowed(full, self._data_dir()):
            return self._send_json(403, {"error": "路径未放行：请先在文件页浏览该文件所在目录"})
        if not os.path.isfile(full):
            return self._send_json(404, {"error": "文件不存在"})
        ext = os.path.splitext(full)[1].lower()
        if ext in (".svg", ".ico"):
            return self._files_raw(query)
        try:
            size = int((query.get("size") or ["256"])[0])
        except ValueError:
            size = 256
        thumb_root = Path(self._data_dir()) / "tmp" / "file-thumbs"
        try:
            path, ctype = media_scratch.file_thumb(thumb_root, full, size=size)
            with path.open("rb") as stream:
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(os.fstat(stream.fileno()).st_size))
                self.send_header("Cache-Control", "private, max-age=3600")
                self._user_content_headers(ctype, "thumb.webp")
                self.end_headers()
                shutil.copyfileobj(stream, self.wfile, 256 * 1024)
        except Exception as exc:
            if self._is_client_abort(exc):
                self._client_abort = True
                self.close_connection = True
                return
            log.debug("缩略图生成失败，回退原图流 %s: %s", full, exc)
            return self._files_raw(query)

    def _files_upload(self, query: dict):
        """文件页外部拖放导入：裸字节流式写入目标目录（完整三层写闸 + 防覆盖）。"""
        import uuid as _uuid
        from .api.common import ApiError
        from .tools import file_manager as fm

        raw_dir = str((query.get("dir") or [""])[0] or "").strip().strip('"')
        raw_name = str((query.get("name") or [""])[0] or "").strip()
        try:
            base = fm.resolve_dir(raw_dir)
            safe_name = fm.validate_name(os.path.basename(raw_name.replace("\\", "/")))
            self.app.api._reject_write(os.path.join(base, safe_name))
        except (fm.FileManagerError, ApiError) as exc:
            self.close_connection = True
            return self._send_json(exc.status, {"error": exc.message})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length < 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少有效的 Content-Length"})
        if length > 2 * 1024 * 1024 * 1024:
            self.close_connection = True
            return self._send_json(413, {"error": "单个文件上传上限为 2 GB"})
        part = os.path.join(base, f".vigil-up-{_uuid.uuid4().hex}.part")
        received = 0
        try:
            with open(part, "wb") as out:
                while received < length:
                    block = self.rfile.read(min(1024 * 1024, length - received))
                    if not block:
                        raise ConnectionError("客户端中断了上传")
                    out.write(block)
                    received += len(block)
            final = fm._unique_dest(os.path.join(base, safe_name))
            os.replace(part, final)
        except (ConnectionError, OSError) as exc:
            self.close_connection = True
            try:
                os.remove(part)
            except OSError:
                log.debug("清理上传临时文件失败 %s", part, exc_info=True)
            status = 400 if isinstance(exc, ConnectionError) else 500
            return self._send_json(status, {"error": f"导入文件失败：{exc}"})
        self.app.api._index_touch("拖放导入", added=[final])
        return self._send_json(200, {
            "ok": True, "path": final, "name": os.path.basename(final), "bytes": received,
        })

    def _files_pdf_page(self, query: dict):
        """文件页 PDF 预览：渲染指定页为 PNG（PyMuPDF 可选依赖，缺包给安装提示）。
        总页数走 X-Pdf-Pages 响应头（图片响应没处塞 JSON）。"""
        from .tools import file_manager
        raw = str((query.get("path") or [""])[0] or "").strip().strip('"')
        if not raw:
            return self._send_json(400, {"error": "缺少 path"})
        full = os.path.abspath(os.path.expanduser(raw))
        if not self.files_read_allowed(full, self._data_dir()):
            return self._send_json(403, {"error": "路径未放行：请先在文件页浏览该文件所在目录"})
        if not os.path.isfile(full):
            return self._send_json(404, {"error": "文件不存在"})
        try:
            page = int((query.get("page") or ["1"])[0])
        except ValueError:
            page = 1
        try:
            zoom = float((query.get("zoom") or ["1.5"])[0])
        except ValueError:
            zoom = 1.5
        try:
            data, pages = file_manager.render_pdf_page(full, page=page, zoom=zoom)
        except file_manager.FileManagerError as e:
            return self._send_json(e.status, {"error": e.message})
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Pdf-Pages", str(pages))
        self.send_header("Cache-Control", "no-store")
        self._user_content_headers("image/png")   # 用户 PDF 渲染出的图，同口径加头
        self.end_headers()
        self.wfile.write(data)

    def _files_media_sheet(self, query: dict):
        """文件页非浏览器视频兜底：FFmpeg 抽帧生成 3×2 缩略图拼图 JPEG。"""
        from .tools import file_manager
        raw = str((query.get("path") or [""])[0] or "").strip().strip('"')
        if not raw:
            return self._send_json(400, {"error": "缺少 path"})
        full = os.path.abspath(os.path.expanduser(raw))
        if not self.files_read_allowed(full, self._data_dir()):
            return self._send_json(403, {"error": "路径未放行：请先在文件页浏览该文件所在目录"})
        if not os.path.isfile(full):
            return self._send_json(404, {"error": "文件不存在"})
        try:
            data = file_manager.render_media_sheet(full)
        except file_manager.FileManagerError as e:
            return self._send_json(e.status, {"error": e.message})
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._user_content_headers("image/jpeg")
        self.end_headers()
        self.wfile.write(data)

    # ---------- 对比差异图 ----------

    def _compare_file(self, h: str, name: str):
        """对比差异图：hash 限 16 位十六进制、文件名白名单，无路径穿越面。"""
        compare_base = os.path.join(
            os.path.dirname(os.path.abspath(self.app.storage.path)), "tmp", "compare")
        full = os.path.abspath(os.path.join(compare_base, h, f"{name}.png"))
        if not full.startswith(os.path.abspath(compare_base) + os.sep):
            return self._send_html(404, "not found")
        if not os.path.isfile(full):
            return self._send_html(404, "not found")
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=86400")
        self._user_content_headers("image/png")   # 上传件比对出的差异图，同口径加头
        self.end_headers()
        self.wfile.write(data)

    # ---------- PDF 转 CAD / 对比页拖放上传 ----------

    _UPLOAD_EXTS = {
        ".txt", ".md", ".log", ".json", ".xml", ".csv", ".yml", ".yaml", ".ini",
        ".html", ".css", ".js", ".py",
        ".docx", ".xlsx", ".pptx", ".pdf",
        ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp",
    }

    def _pdf2cad_upload(self, query: dict):
        """PDF 转 CAD / DXF 降级：上传 PDF/DXF/DWG 落临时目录换回路径。"""
        import uuid as _uuid
        name = os.path.basename(str((query.get("name") or [""])[0]).replace("\\", "/")).strip()
        if not name.lower().endswith((".pdf", ".dxf", ".dwg")):
            return self._send_json(400, {"error": "仅支持 PDF、DXF 或 DWG 文件"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length"})
        # 不限大小：本机回环传输无滥用面，大图纸（装配图数百 MB）照常转换。
        # 剩余磁盘空间是天然上限；1MiB 块流式落盘内存占用恒定。
        data_dir = os.path.dirname(os.path.abspath(self.app.storage.path))
        updir = os.path.join(data_dir, "tmp", "pdf2cad")
        os.makedirs(updir, exist_ok=True)
        final = os.path.join(updir, f"{_uuid.uuid4().hex[:10]}-{name}")
        received = 0
        try:
            with open(final, "wb") as f:
                while received < length:
                    block = self.rfile.read(min(1024 * 1024, length - received))
                    if not block:
                        raise ConnectionError("客户端中断了上传")
                    f.write(block)
                    received += len(block)
        except (ConnectionError, OSError) as e:
            self.close_connection = True
            try:
                os.remove(final)
            except OSError:
                pass
            return self._send_json(400, {"error": f"上传接收失败：{e}"})
        self._send_json(200, {"ok": True, "path": final, "name": name})

    def _pdf2cad_file(self, name: str):
        """下载转换结果 DXF（1MiB 分块流式）。

        大图纸可达数百 MB，不能整包 read 进内存（峰值 = 文件大小 ×2）；
        与上传侧 _pdf2cad_upload 的恒定内存设计对称。"""
        safe = os.path.basename(str(name))
        data_dir = os.path.dirname(os.path.abspath(self.app.storage.path))
        full = os.path.join(data_dir, "tmp", "pdf2cad", safe)
        if not os.path.isfile(full):
            return self._send_html(404, "not found")
        size = os.path.getsize(full)
        self.send_response(200)
        self.send_header("Content-Type", "application/dxf")
        self.send_header("Content-Length", str(size))
        # 转换结果是下载语义（强制 attachment）；文件名走共用的 RFC 5987 编码
        self.send_header(
            "Content-Disposition",
            self._user_content_headers("application/dxf", safe,
                                       force_attachment=True))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            with open(full, "rb") as f:
                remaining = size
                while remaining > 0:
                    block = f.read(min(1024 * 1024, remaining))
                    if not block:
                        break
                    self.wfile.write(block)
                    remaining -= len(block)
        except Exception as e:
            if self._is_client_abort(e):
                self._client_abort = True
                self.close_connection = True   # 用户取消下载属正常
                return
            raise

    def _launcher_import(self, query: dict):
        """启动器拖放：任意文件落 temp/vigil-import，返回路径。

        WebView2 的 drop 事件拿不到绝对路径；这里流式落盘，目标工具随后按
        `?in=` 读取（该目录已在文件/媒体流白名单内）。
        """
        import uuid as _uuid
        raw_name = str((query.get("name") or [""])[0]).replace("\\", "/")
        name = os.path.basename(raw_name).strip().strip(" .")
        name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name)[:160]
        if not name:
            name = "clipboard.bin"
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length"})
        if length > 2 * 1024 * 1024 * 1024:
            self.close_connection = True
            return self._send_json(413, {"error": "文件超过 2GB 导入上限"})
        out_dir = os.path.join(tempfile.gettempdir(), "vigil-import")
        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError as e:
            self.close_connection = True
            return self._send_json(500, {"error": f"无法创建导入目录：{e}"})
        final = os.path.join(out_dir, f"launcher-{_uuid.uuid4().hex[:10]}-{name}")
        received = 0
        try:
            with open(final, "wb") as f:
                while received < length:
                    block = self.rfile.read(min(1024 * 1024, length - received))
                    if not block:
                        raise ConnectionError("客户端中断了上传")
                    f.write(block)
                    received += len(block)
        except (ConnectionError, OSError) as e:
            self.close_connection = True
            try:
                os.remove(final)
            except OSError:
                pass
            return self._send_json(400, {"error": f"导入接收失败：{e}"})
        return self._send_json(200, {
            "ok": True, "path": final, "name": name, "bytes": received,
        })

    def _ssh_sftp_stage(self, query: dict):
        """POST /api/ssh/sftp/stage?root=<hex>&name=<rel> — SFTP 面板拖放暂存。

        WebView2 的 drop 事件不暴露本机路径（File.path 恒 undefined，Electron
        才有），前端按 webkitGetAsEntry 的相对结构把每个文件字节流上来，
        这里落到 <数据目录>/tmp/ssh-drop/<root>/<rel> 换回真实路径，随后走
        既有批量上传 job；job 收尾（或前端 DELETE）会整棵删掉暂存树。
        """
        from .ssh_tools import SSH_STAGE_MAX_FILE, safe_stage_rel, ssh_stage_root
        root = str((query.get("root") or [""])[0]).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{8,32}", root):
            self.close_connection = True
            return self._send_json(400, {"error": "暂存会话标识不合法"})
        rel = safe_stage_rel(str((query.get("name") or [""])[0]))
        if not rel:
            self.close_connection = True
            return self._send_json(400, {"error": "缺少文件名"})
        if "Content-Length" not in self.headers:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length > SSH_STAGE_MAX_FILE:
            self.close_connection = True
            return self._send_json(
                413, {"error": "单个文件超过 2GB，请用「选择文件」按钮上传"})
        data_dir = os.path.dirname(os.path.abspath(self.app.storage.path))
        base = os.path.join(ssh_stage_root(data_dir), root)
        final = os.path.join(base, *rel.split("/"))
        try:
            os.makedirs(os.path.dirname(final), exist_ok=True)
        except OSError as e:
            self.close_connection = True
            return self._send_json(500, {"error": f"无法创建暂存目录：{e}"})
        received = 0
        try:
            with open(final, "wb") as f:
                while received < length:
                    block = self.rfile.read(min(1024 * 1024, length - received))
                    if not block:
                        raise ConnectionError("客户端中断了上传")
                    f.write(block)
                    received += len(block)
        except (ConnectionError, OSError) as e:
            self.close_connection = True
            try:
                os.remove(final)
            except OSError:
                pass
            return self._send_json(400, {"error": f"暂存接收失败：{e}"})
        return self._send_json(200, {
            "ok": True, "path": final, "root_dir": base,
            "name": rel, "bytes": received,
        })

    def _ssh_sftp_stage_cleanup(self, query: dict):
        """DELETE /api/ssh/sftp/stage?root=<hex> — 放弃拖放时清掉暂存树。

        前端在暂存中途失败（超过文件数上限 / 网络错误）时调用，避免半棵
        目录留在数据目录里；root 只接受 8~32 位十六进制，防路径穿越。
        """
        import shutil
        from .ssh_tools import ssh_stage_root
        root = str((query.get("root") or [""])[0]).strip().lower()
        if not re.fullmatch(r"[0-9a-f]{8,32}", root):
            self.close_connection = True
            return self._send_json(400, {"error": "暂存会话标识不合法"})
        data_dir = os.path.dirname(os.path.abspath(self.app.storage.path))
        target = os.path.join(ssh_stage_root(data_dir), root)
        try:
            shutil.rmtree(target)
        except FileNotFoundError:
            pass
        except OSError as e:
            return self._send_json(500, {"error": f"清理暂存失败：{e}"})
        return self._send_json(200, {"ok": True})

    def _compare_upload(self, query: dict):
        """拖放上传：WebView2 的 drop 事件拿不到文件路径，前端把文件字节
        流上来，落盘到数据目录换回路径供对比使用。"""
        import uuid as _uuid
        name = os.path.basename(str((query.get("name") or [""])[0]).replace("\\", "/")).strip()
        ext = os.path.splitext(name)[1].lower()
        if ext not in self._UPLOAD_EXTS:
            return self._send_json(400, {"error": f"不支持的文件类型：{ext or '（无扩展名）'}"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length"})
        if length > 200 * 1024 * 1024:
            self.close_connection = True
            return self._send_json(413, {"error": "文件超过 200MB"})
        data_dir = os.path.dirname(os.path.abspath(self.app.storage.path))
        updir = os.path.join(data_dir, "tmp", "compare", "uploads")
        os.makedirs(updir, exist_ok=True)
        final = os.path.join(updir, f"{_uuid.uuid4().hex[:12]}-{name}")
        received = 0
        try:
            with open(final, "wb") as f:
                while received < length:
                    block = self.rfile.read(min(1024 * 1024, length - received))
                    if not block:
                        raise ConnectionError("客户端中断了上传")
                    f.write(block)
                    received += len(block)
        except (ConnectionError, OSError) as e:
            self.close_connection = True
            try:
                os.remove(final)
            except OSError:
                pass
            return self._send_json(400, {"error": f"上传接收失败：{e}"})
        self._send_json(200, {"ok": True, "path": final, "name": name})

    def _pdfs_upload(self, query: dict):
        """PDF 工具集专用流式上传（PDF 最大 500MB，图片最大 100MB），
        落盘到 <data>/tmp/pdf-results/uploads/ 供预览与异步任务共用。"""
        import re as _re
        import uuid as _uuid
        from .tools import pdf_tools
        raw_name = os.path.basename(str((query.get("name") or [""])[0]).replace("\\", "/")).strip()
        name = _re.sub(r'[<>:"|?*\x00-\x1f]', "_", raw_name) or "upload.pdf"
        ext = os.path.splitext(name)[1].lower()
        allowed = {".pdf", *pdf_tools.IMAGE_INPUT_EXTS}
        if ext not in allowed:
            return self._send_json(400, {"error": f"不支持的文件类型：{ext or '（无扩展名）'}"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length"})
        limit_mb = pdf_tools.MAX_SINGLE_MB if ext == ".pdf" else pdf_tools.MAX_IMAGE_MB
        if length > limit_mb * 1024 * 1024:
            self.close_connection = True
            return self._send_json(413, {"error": f"文件超过 {limit_mb:g}MB 上限"})
        data_dir = os.path.dirname(os.path.abspath(self.app.storage.path))
        updir = os.path.join(data_dir, "tmp", "pdf-results", "uploads")
        os.makedirs(updir, exist_ok=True)
        final = os.path.join(updir, f"{_uuid.uuid4().hex[:12]}-{name}")
        received = 0
        try:
            with open(final, "wb") as f:
                while received < length:
                    block = self.rfile.read(min(1024 * 1024, length - received))
                    if not block:
                        raise ConnectionError("客户端中断了上传")
                    f.write(block)
                    received += len(block)
        except (ConnectionError, OSError) as e:
            self.close_connection = True
            try:
                os.remove(final)
            except OSError:
                pass
            return self._send_json(400, {"error": f"上传接收失败：{e}"})
        self._send_json(200, {"ok": True, "path": final, "name": name, "size": received})

    # ---------- 文件上传到 OSS ----------

    def _upload_file_put(self, query: dict):
        """POST /api/upload/file?name=xxx — 裸字节流式落数据目录 tmp/upload，
        成功后交给 api.upload_begin 起后台线程转存 OSS。
        与 _note_file_put 同款约束：Content-Length 必带、超限必须断链，
        否则没读完的 body 会污染 keep-alive 的下一个请求。"""
        from .api.common import ApiError
        from .api.upload import UPLOAD_MAX
        # 配置门禁在读 body 之前：请求还在飞，拒绝必须关连接
        try:
            self.app.api.upload_precheck()
        except ApiError as e:
            self.close_connection = True
            return self._send_json(e.status, {"error": e.message})
        name = os.path.basename(
            str((query.get("name") or [""])[0]).replace("\\", "/")).strip()
        if not name:
            self.close_connection = True
            return self._send_json(400, {"error": "缺少文件名 name"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length，无法接收文件"})
        if length > UPLOAD_MAX:
            self.close_connection = True
            gb = UPLOAD_MAX // (1024 ** 3)
            return self._send_json(413, {"error": f"文件超过上传上限 {gb}GB"})
        data_dir = os.path.dirname(os.path.abspath(self.app.storage.path))
        updir = os.path.join(data_dir, "tmp", "upload")
        try:
            os.makedirs(updir, exist_ok=True)
        except OSError as e:
            self.close_connection = True
            return self._send_json(500, {"error": f"无法创建上传目录：{e}"})
        import uuid as _uuid
        tmp = os.path.join(updir, f"up-{_uuid.uuid4().hex}.part")
        received = 0
        try:
            with open(tmp, "wb") as f:
                while received < length:
                    block = self.rfile.read(min(1024 * 1024, length - received))
                    if not block:
                        raise ConnectionError("客户端中断了上传")
                    f.write(block)
                    received += len(block)
        except (ConnectionError, OSError) as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            self.close_connection = True
            code = 400 if isinstance(e, ConnectionError) else 500
            return self._send_json(code, {"error": f"上传接收失败：{e}"})
        try:
            status, data = self.app.api.upload_begin(query, tmp)
        except ApiError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return self._send_json(e.status, {"error": e.message})
        except Exception:
            log.exception("上传任务启动失败")
            try:
                os.remove(tmp)
            except OSError:
                pass
            return self._send_json(500, {"error": "上传任务启动失败"})
        self._send_json(status, data)

    # ---------- 头像 ----------

    def _profile_avatar(self):
        path = self.app.api.avatar_file_path()
        profile = self.app.storage.get_setting("profile", {}) or {}
        if not profile.get("avatar") or not os.path.isfile(path):
            return self._send_html(404, "no avatar")
        with open(path, "rb") as f:
            data = f.read()
        ctype = "image/png"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            ctype = "image/webp"
        elif data[:3] == b"\xff\xd8\xff":
            ctype = "image/jpeg"
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            ctype = "image/gif"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=60")
        self._user_content_headers(ctype)   # 用户上传头像，同口径加安全头
        self.end_headers()
        self.wfile.write(data)

    # ---------- 倒数日封面 ----------

    def _countdown_cover(self, uid: str):
        """倒数日封面：blob 内容寻址，sha 变了 URL 就变 → 可按 sha 长缓存。"""
        from . import notes as notes_mod
        row = self.app.storage.get_countdown(uid)
        blob = self.app.storage.get_blob(row["cover_sha"]) if row and row.get("cover_sha") else None
        if not blob or not blob.get("rel_path"):
            return self._send_html(404, "no cover")
        path = notes_mod.blob_abspath(self.app.storage, blob)
        if not os.path.isfile(path):
            return self._send_html(404, "no cover")
        with open(path, "rb") as f:
            data = f.read()
        self.send_response(200)
        ctype = _image_content_type(data)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=31536000, immutable")
        self._user_content_headers(ctype)   # 用户上传封面
        self.end_headers()
        self.wfile.write(data)

    # ---------- 徽章 ----------

    def _badge(self, monitor_id):
        if monitor_id is None:
            monitors = self.app.storage.list_monitors()
            active = [m for m in monitors if m["active"]]
            states = [self.app.scheduler.get_state(m["id"])["state"] for m in active]
            state = overall_state(states)
            label = "vigil"
        else:
            mon = self.app.storage.get_monitor(monitor_id)
            if mon is None:
                return self._send_html(404, "no such monitor")
            state = self.app.scheduler.get_state(monitor_id)["state"]
            label = mon["name"]
        svg = badge_svg(label, state).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
        self.send_header("Content-Length", str(len(svg)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(svg)

    # ---------- 静态资源 ----------

    def _static_file(self, rel: str):
        rel = rel.lstrip("/").replace("\\", "/")
        base = os.path.abspath(STATIC_DIR)
        full = os.path.abspath(os.path.join(base, rel))
        if not full.startswith(base + os.sep) or not os.path.isfile(full):
            return self._send_html(404, "not found")

        ext = os.path.splitext(full)[1].lower()
        cache, use_etag = _static_cache_policy(rel, ext)
        st = os.stat(full)
        etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
        if use_etag and self.headers.get("If-None-Match") == etag:
            # 内容没变就别再传一遍：本地回环虽然快，16MB 资源全量重发 + 重新解析
            # 依然是每次启动实打实的等待。304 不带 body，Content-Length 发 0 与
            # _note_file 保持一致（个别客户端会按它等数据）。
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", cache)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type",
                         CONTENT_TYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", cache)
        if use_etag:
            self.send_header("ETag", etag)
        self.end_headers()
        self.wfile.write(data)


# 历史导入兼容
__all__ = ["FileStreamsMixin"]
