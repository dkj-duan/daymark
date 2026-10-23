"""音频处理 API：probe / 异步处理任务 / 进度轮询 / 结果保存。

处理与保存分离（对齐图片 AI 工具）：处理产物只落临时目录
<data>/tmp/audio-results/<job>/ 供前端试听预览；用户点「保存」时
经 /api/audio/save 复制进输出目录的 daymark-audio-日期 子文件夹，
"下载才真正落入数据目录"。任务台账与 api_video 同款（job_id+线程+TTL）。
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
from ..tools import audio_tools
from ..tools import ncm_tools
from ..tools import video_tools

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


class AudioApiMixin:

    def _audio_tmp_root(self) -> str:
        """临时结果根目录：<data>/tmp/audio-results。"""
        base = self.images_data_base_dir()
        return os.path.join(base, "tmp", "audio-results")

    def _audio_ncm_dir(self) -> str:
        """网易云 .ncm 解密后的中间音频目录（按源文件缓存，不重复解密）。"""
        return os.path.join(self._audio_tmp_root(), "ncm")

    def _audio_cleanup_tmp(self) -> None:
        """清理超期临时结果目录（mtime 早于 TTL）。失败不打扰主流程。"""
        try:
            root = self._audio_tmp_root()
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

    def audio_probe(self, match, query, body):
        """音频元信息（时长/编码/体积），供前端裁剪/渐变的默认值。

        .ncm 是加密容器，ffmpeg 探不了：先解密再探，并把解密后的路径
        作为 play_path 回前端——浏览器也解不了 .ncm，波形/试听要用它。
        """
        body = body or {}
        src = str(body.get("src") or "").strip()
        try:
            paths = audio_tools.validate_srcs([src])
        except video_tools.VideoToolsError as e:
            raise ApiError(e.status, e.message) from e
        probe_path = paths[0]
        play_path = ""
        if ncm_tools.is_ncm(probe_path):
            try:
                info = ncm_tools.decode(probe_path, self._audio_ncm_dir())
            except video_tools.VideoToolsError as e:
                raise ApiError(e.status, e.message) from e
            probe_path = info["path"]
            play_path = info["path"]
        try:
            meta = video_tools.ffprobe_meta(probe_path)
        except Exception as e:
            raise ApiError(422, f"无法读取音频信息：{e}") from e
        return 200, {"src": paths[0], "play_path": play_path, **meta}

    def audio_process(self, match, query, body):
        """启动异步任务；立即返回 job_id。校验错误仍同步 4xx。"""
        body = body or {}
        tool = str(body.get("tool") or "").strip()
        options = body.get("options") or {}
        if not isinstance(options, dict):
            raise ApiError(400, "处理参数无效")
        try:
            paths = audio_tools.validate_srcs(
                body.get("srcs") or [],
                min_files=2 if tool == "merge" else 1)
            video_tools.require_ffmpeg()
            if tool not in audio_tools.TOOLS:
                raise video_tools.VideoToolsError(400, f"暂不支持的工具：{tool}")
        except video_tools.VideoToolsError as e:
            raise ApiError(e.status, e.message) from e
        self._audio_cleanup_tmp()
        job_id = uuid.uuid4().hex
        out_dir = os.path.join(self._audio_tmp_root(), job_id)
        os.makedirs(out_dir, exist_ok=True)
        _job_put(job_id, {
            "status": "running", "percent": 5, "error": None,
            "result": None, "tool": tool, "started": time.time(),
            "path": out_dir,
        })

        def _worker():
            _job_update(job_id, percent=15)

            def on_progress(frac):
                pct = int(max(15, min(95, 15 + 80.0 * frac)))
                _job_update(job_id, percent=pct)

            try:
                result = audio_tools.run(
                    tool, options, paths, out_dir, progress_cb=on_progress,
                    ctx={"work_dir": self._audio_ncm_dir(),
                         "data_dir": self.images_data_base_dir()})
                _job_update(job_id, status="done", percent=100,
                            result=result, path=result.get("path") or out_dir)
            except video_tools.VideoToolsError as e:
                _job_update(job_id, status="error", percent=100, error=e.message)
            except Exception as e:
                _job_update(job_id, status="error", percent=100,
                            error=str(e) or "处理失败")

        threading.Thread(target=_worker, name=f"aud-job-{job_id[:8]}",
                         daemon=True).start()
        return 200, {"job_id": job_id, "status": "running",
                     "percent": 5, "async": True, "path": out_dir}

    def audio_save(self, match, query, body):
        """把临时处理结果真正写入数据目录：items[].path 必须位于
        tmp/audio-results 之下（防任意文件复制），落到输出目录的
        daymark-audio-日期/ 子文件夹，同名自动加序号。"""
        body = body or {}
        items = body.get("items")
        if not isinstance(items, list) or not items:
            raise ApiError(400, "没有可保存的结果")
        tmp_root = os.path.abspath(self._audio_tmp_root())
        target_dir = str(body.get("target_dir") or "").strip().strip('"')
        if not target_dir:
            target_dir = os.path.join(self.images_data_base_dir(), "audio")
        if not os.path.isdir(target_dir):
            try:
                os.makedirs(target_dir, exist_ok=True)
            except OSError as e:
                raise ApiError(500, f"无法创建输出目录：{e}") from e
        dest_dir = os.path.join(target_dir, f"daymark-audio-{date.today().isoformat()}")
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

    def audio_progress(self, match, query, body):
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

    # ---------- 人声分离模型（应用内下载，与上色模型同一套流程） ----------

    def audio_separate_status(self, match, query, body):
        """分离模型状态：装没装、引擎在不在、下载到哪了。"""
        from ..tools import separate_tools
        return 200, {"ok": True, **separate_tools.status(self.images_data_base_dir())}

    def audio_separate_manifest(self, match, query, body):
        """分离模型清单（下载地址/校验/来源/协议）。"""
        from ..tools import separate_tools
        url = str((query.get("manifest_url") or [""])[0] or "").strip()
        try:
            m = separate_tools.fetch_manifest(url)
        except Exception as e:
            raise ApiError(502, str(e)) from e
        return 200, {"ok": True, "manifest": m,
                     **separate_tools.status(self.images_data_base_dir())}

    def audio_separate_download(self, match, query, body):
        """应用内下载人声分离模型（后台线程 + 进度轮询）。"""
        from ..tools import separate_tools
        body = dict(body or {})
        st = separate_tools.download_state()
        if st.get("status") == "downloading":
            return 200, {"ok": True, "started": False,
                         "message": "已在下载中", **separate_tools.status(
                             self.images_data_base_dir())}
        if separate_tools.available(self.images_data_base_dir()) and not body.get("force"):
            return 200, {"ok": True, "started": False,
                         "message": "分离模型已就绪", **separate_tools.status(
                             self.images_data_base_dir())}
        url = str(body.get("url") or "").strip()
        sha = str(body.get("sha256") or "").strip()
        data_dir = self.images_data_base_dir()
        # 先同步置成 downloading 再起线程：接口返回的快照才是"正在下载"，
        # 前端据此显示进度条（否则快照还是上一轮 idle，界面看着像没反应）
        separate_tools.mark_started("正在下载分离模型…")

        def _work():
            try:
                separate_tools.download_model(url, sha, data_dir=data_dir)
            except Exception:
                pass  # 状态里已有 error

        threading.Thread(target=_work, daemon=True).start()
        return 200, {"ok": True, "started": True,
                     "message": "开始下载分离模型…",
                     **separate_tools.status(data_dir)}

    def audio_separate_progress(self, match, query, body):
        from ..tools import separate_tools
        return 200, {"ok": True, **separate_tools.status(self.images_data_base_dir())}

    def audio_extract(self, match, query, body):
        """从视频里抽出音轨 → 落到**临时工作目录**，直接当音频页的素材用。

        与 /api/videos/process（另存到用户输出目录）刻意分开：这里不需要用户先选保存位置，
        提取只是「把视频变成音频页能处理的源」，同步返回文件路径，前端塞进源列表即可，
        随后照常 probe / 画波形 / 走五种处理模式。产物在 <data>/tmp/audio-results/imports，
        随临时结果一起按 TTL 清理（那是工作副本，不是用户的成品）。"""
        body = body or {}
        src = str(body.get("src") or "").strip().strip('"')
        if not src:
            raise ApiError(400, "缺少视频路径")
        fmt = str(body.get("format") or "mp3").lower().lstrip(".")
        if fmt not in video_tools.AUDIO_FORMATS:
            fmt = "mp3"
        options = {"format": fmt}
        if fmt in ("mp3", "m4a", "aac", "opus"):
            options["bitrate"] = str(body.get("bitrate") or "192k")
        self._audio_cleanup_tmp()
        out_dir = os.path.join(self._audio_tmp_root(), "imports")
        try:
            # 只收视频扩展名：音频文件本身走「添加音频」，别在这里绕一圈
            paths = video_tools.validate_srcs([src])
            video_tools.require_ffmpeg()
            os.makedirs(out_dir, exist_ok=True)
            res = video_tools.run("audio", options, paths, out_dir)
        except video_tools.VideoToolsError as e:
            raise ApiError(e.status, e.message) from e
        except OSError as e:
            raise ApiError(500, f"无法创建临时目录：{e}") from e
        first = next(iter(res.get("results") or []), None)
        if not first or not first.get("path"):
            raise ApiError(422, "提取失败：没有产出音频（视频里可能没有音轨）")
        return 200, {
            "ok": True,
            "path": first["path"],
            "name": first.get("name") or os.path.basename(first["path"]),
            "bytes": first.get("bytes") or 0,
            "duration": first.get("duration"),
            "format": fmt,
            "failed": res.get("failed") or [],
        }
