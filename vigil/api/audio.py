"""音频处理 API：probe / 异步处理任务 / 进度轮询 / 结果保存。

处理与保存分离（对齐图片 AI 工具）：处理产物只落临时目录
<data>/tmp/audio-results/<job>/ 供前端试听预览；用户点「保存」时
经 /api/audio/save 直接复制进输出目录（不按日期建子文件夹，同名加序号），
"下载才真正落入数据目录"。任务台账与 api_video 同款（job_id+线程+TTL）。
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import threading
import uuid

from .common import ApiError
from ..media_tasks import MediaWork, run_media_files
from ..tools import audio_tools
from ..tools import ncm_tools
from ..tools import video_tools

log = logging.getLogger("vigil.audio")

class AudioApiMixin:

    def _audio_tmp_root(self) -> str:
        """临时结果根目录：<data>/tmp/audio-results。"""
        base = self.images_data_base_dir()
        return os.path.join(base, "tmp", "audio-results")

    def _audio_ncm_dir(self) -> str:
        """网易云 .ncm 解密后的中间音频目录（按源文件缓存，不重复解密）。"""
        return os.path.join(self._audio_tmp_root(), "ncm")

    def _audio_cleanup_tmp(self, inputs=()) -> None:
        """清理超期临时结果目录（mtime 早于 TTL）。失败不打扰主流程。"""
        from pathlib import Path
        from ..tools import media_scratch

        try:
            media_scratch.cleanup(Path(self._audio_tmp_root()).parent,
                                  self.storage.active_media_inputs().union(inputs),
                                  self.storage.active_media_paths("audio"))
        except OSError:
            log.debug("清理音频临时结果目录失败", exc_info=True)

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
        self._touch_audio_scratch(probe_path)
        if ncm_tools.is_ncm(probe_path):
            try:
                info = ncm_tools.decode(probe_path, self._audio_ncm_dir())
            except video_tools.VideoToolsError as e:
                raise ApiError(e.status, e.message) from e
            probe_path = info["path"]
            play_path = info["path"]
            self._touch_audio_scratch(play_path)
        try:
            meta = video_tools.ffprobe_meta(probe_path)
        except Exception as e:
            raise ApiError(422, f"无法读取音频信息：{e}") from e
        return 200, {"src": paths[0], "play_path": play_path, **meta}

    def _touch_audio_scratch(self, path: str) -> None:
        from pathlib import Path
        from ..tools import media_scratch

        try:
            tmp_dir = Path(self._audio_tmp_root()).parent
            media_scratch.touch_source(tmp_dir / "audio-results", path)
            media_scratch.touch_source(tmp_dir / "vigil-import", path)
        except OSError:
            log.debug("刷新音频临时文件访问时间失败 %s", path, exc_info=True)

    def audio_waveform(self, match, query, body):
        from ..web_streams import FileStreamsMixin
        from ..tools import audio_waveform
        from pathlib import Path

        path = str(Path(str((body or {}).get("path") or "")).expanduser().resolve())
        if not FileStreamsMixin.files_read_allowed(path, self.images_data_base_dir()):
            raise ApiError(403, "请先授权读取所选音频")
        try:
            paths = audio_tools.validate_srcs([path])
            self._touch_audio_scratch(paths[0])
            cache_root = Path(self._audio_tmp_root()).parent / "audio-waves"
            return 200, audio_waveform.waveform(paths[0], cache_root)
        except video_tools.VideoToolsError as exc:
            raise ApiError(exc.status, exc.message) from exc
        except FileNotFoundError as exc:
            raise ApiError(404, "音频文件已移动或过期") from exc

    def audio_process(self, match, query, body, *, retry_of=None):
        """启动异步任务；立即返回 job_id。校验错误仍同步 4xx。"""
        body = body or {}
        tool = str(body.get("tool") or "").strip()
        options = body.get("options") or {}
        if not isinstance(options, dict):
            raise ApiError(400, "处理参数无效")
        file_options = body.get("file_options") or {}
        if not isinstance(file_options, dict) or (file_options and tool != "convert") or any(
                not isinstance(value, dict) for value in file_options.values()):
            raise ApiError(400, "逐文件转换参数无效")
        try:
            paths = audio_tools.validate_srcs(
                body.get("srcs") or [],
                min_files=2 if tool == "merge" else 1)
            video_tools.require_ffmpeg()
            if tool not in audio_tools.TOOLS:
                raise video_tools.VideoToolsError(400, f"暂不支持的工具：{tool}")
        except video_tools.VideoToolsError as e:
            raise ApiError(e.status, e.message) from e
        self._audio_cleanup_tmp(paths)
        job_id = uuid.uuid4().hex
        out_dir = os.path.join(self._audio_tmp_root(), job_id)
        request = {"tool": tool, "srcs": paths, "options": options,
                   "file_options": {path: file_options[path] for path in paths if path in file_options}}

        def process(progress):
            os.makedirs(out_dir, exist_ok=True)
            ctx = {"work_dir": self._audio_ncm_dir(), "data_dir": self.images_data_base_dir()}
            if tool == "merge":
                return audio_tools.run(tool, options, paths, out_dir, ctx=ctx,
                                       progress_cb=lambda frac: progress(int(15 + 80 * frac)))

            def convert(path, report):
                opts = {**options, **request["file_options"].get(path, {})}
                return audio_tools.run(tool, opts, [path], out_dir, progress_cb=report, ctx=ctx)

            return run_media_files(paths, out_dir, convert, progress, file_error=video_tools.VideoToolsError)

        work = MediaWork(job_id, "audio", tool, request, out_dir, cooperative_cancel=tool != "merge")
        return self._submit_media_work(work, process, retry_of=retry_of)

    def audio_save(self, match, query, body):
        """把临时处理结果真正写入数据目录：items[].path 必须位于
        tmp/audio-results 之下（防任意文件复制），直接写入输出目录，
        同名自动加 -1/-2 序号。"""
        body = body or {}
        items = body.get("items")
        if not isinstance(items, list) or not items:
            raise ApiError(400, "没有可保存的结果")
        tmp_root = os.path.abspath(self._audio_tmp_root())
        target_dir = str(body.get("target_dir") or "").strip().strip('"')
        if not target_dir:
            target_dir = self.configured_output_dir("audio")
        if not os.path.isdir(target_dir):
            try:
                os.makedirs(target_dir, exist_ok=True)
            except OSError as e:
                raise ApiError(500, f"无法创建输出目录：{e}") from e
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
            dest = video_tools.unique_output_path(os.path.join(target_dir, name))
            shutil.copyfile(src, dest)
            saved.append({"name": os.path.basename(dest), "path": dest})
        return 200, {"ok": True, "path": target_dir, "saved": saved,
                     "saved_bytes": sum(os.path.getsize(s["path"]) for s in saved)}

    def audio_progress(self, match, query, body):
        return self._media_progress(query, "audio")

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
            except Exception as e:
                # download() 内部各失败路径都写 error 状态；这里兜的是
                # wrapper 在进入 download() 之前抛错的口子——不捞出来的话
                # 界面永远停在"正在下载"且无错误出口
                separate_tools.mark_failed(str(e) or "下载失败")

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
