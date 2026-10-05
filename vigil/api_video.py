"""视频处理 API：FFmpeg 探测/路径/安装、probe、异步 process。"""
from __future__ import annotations

import os
import threading
import time
import uuid

from .api_common import ApiError
from . import video_tools

# job_id -> {status, percent, error, result, tool, started}
_JOBS: dict = {}
_JOBS_LOCK = threading.Lock()
_JOB_TTL = 3600 * 6

# 安装状态（同步轮询 GET /api/videos/ffmpeg）
_INSTALL_LOCK = threading.Lock()
_INSTALL = {"status": "idle", "message": "", "method": "", "log": "", "started": 0}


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


class VideoApiMixin:
    def _videos_ffmpeg_path_setting(self) -> str:
        return str((self.storage.get_setting("videos", {}) or {}).get("ffmpeg_path") or "")

    def _videos_save_ffmpeg_path(self, path: str) -> None:
        cfg = self.storage.get_setting("videos", {}) or {}
        cfg["ffmpeg_path"] = str(path or "").strip()[:500]
        self.storage.set_setting("videos", cfg)
        video_tools.set_ffmpeg_override(cfg["ffmpeg_path"])

    def _videos_sync_ffmpeg_override(self) -> str:
        custom = self._videos_ffmpeg_path_setting()
        video_tools.set_ffmpeg_override(custom)
        return custom

    def _install_snapshot(self) -> dict:
        with _INSTALL_LOCK:
            return dict(_INSTALL)

    def videos_ffmpeg(self, match, query, body):
        """探测 FFmpeg；含自定义路径与安装状态。"""
        custom = self._videos_sync_ffmpeg_override()
        path = video_tools.find_ffmpeg(custom)
        snap = self._install_snapshot()
        installing = snap.get("status") == "installing"
        available = bool(path)
        hint = (
            f"FFmpeg 已就绪（{path}）" if available
            else "未找到 FFmpeg。点「一键安装」或「选择本地 ffmpeg.exe」。"
        )
        if installing:
            hint = "正在安装 FFmpeg…请稍候"
        return 200, {
            "available": available,
            "path": path,
            "custom_path": custom,
            "version": video_tools.ffmpeg_version(path) if path else "",
            "hint": hint,
            "installing": installing,
            "install": snap,
            "can_winget": bool(
                __import__("shutil").which("winget")
                or __import__("shutil").which("winget.exe")
            ),
            "can_pip": True,
        }

    def videos_ffmpeg_set_path(self, match, query, body):
        """保存/清除本地 ffmpeg 路径。path 为空字符串表示清除自定义。"""
        body = body or {}
        raw = str(body.get("path") or "")
        if not raw.strip():
            self._videos_save_ffmpeg_path("")
            path = video_tools.find_ffmpeg("")
            return 200, {
                "ok": True,
                "cleared": True,
                "available": bool(path),
                "path": path,
                "custom_path": "",
                "hint": "已清除自定义路径" if not path else f"已清除自定义，回退到 {path}",
            }
        try:
            path = video_tools.validate_ffmpeg_path(raw)
        except video_tools.VideoToolsError as e:
            raise ApiError(e.status, e.message) from e
        self._videos_save_ffmpeg_path(path)
        return 200, {
            "ok": True,
            "cleared": False,
            "available": True,
            "path": path,
            "custom_path": path,
            "version": video_tools.ffmpeg_version(path),
            "hint": f"已保存：{path}",
        }

    def videos_ffmpeg_install(self, match, query, body):
        """后台一键安装 FFmpeg（winget / pip imageio-ffmpeg）。"""
        body = body or {}
        method = str(body.get("method") or "auto").lower()
        if method not in ("auto", "winget", "pip"):
            raise ApiError(400, "method 必须是 auto / winget / pip")
        with _INSTALL_LOCK:
            if _INSTALL.get("status") == "installing":
                raise ApiError(409, "已在安装中，请稍候")
            _INSTALL.update({
                "status": "installing",
                "message": "正在安装 FFmpeg…",
                "method": method,
                "log": "",
                "started": time.time(),
            })

        def _worker():
            try:
                # 数据目录传给安装器：pip 装完把 ffmpeg.exe 复制进 <data_dir>/bin，
                # 路径覆盖也指向它——不跟着 Python 环境走，升级/卸载包都不影响
                data_dir = os.path.dirname(os.path.abspath(self.storage.path))
                result = video_tools.run_install(method, data_dir=data_dir)
                with _INSTALL_LOCK:
                    _INSTALL.update({
                        "status": "done" if result.get("ok") else "error",
                        "message": (
                            "安装成功" if result.get("ok")
                            else "安装失败，请改用「选择本地 ffmpeg.exe」"
                        ),
                        "log": result.get("log") or "",
                        "path": result.get("path") or "",
                    })
                if result.get("ok") and result.get("path"):
                    # winget 装完在系统 PATH 里；pip/数据目录这份写进设置覆盖，
                    # 换了 Python 环境也能直接找到
                    if result.get("method") == "pip":
                        self._videos_save_ffmpeg_path(result["path"])
            except Exception as e:
                with _INSTALL_LOCK:
                    _INSTALL.update({
                        "status": "error",
                        "message": str(e) or "安装失败",
                        "log": "",
                    })

        threading.Thread(target=_worker, name="vid-ffmpeg-install", daemon=True).start()
        return 200, {"ok": True, "status": "installing", "method": method,
                     "message": "已开始安装，可刷新探测状态"}

    def videos_probe(self, match, query, body):
        self._videos_sync_ffmpeg_override()
        body = body or {}
        src = str(body.get("src") or "").strip()
        try:
            # probe 是通用元信息入口：音频文件（音频转码的前置）同样放行
            paths = video_tools.validate_srcs([src], allow_audio=True)
        except video_tools.VideoToolsError as e:
            raise ApiError(e.status, e.message) from e
        meta = video_tools.ffprobe_meta(paths[0])
        try:
            meta["size"] = os.path.getsize(paths[0])
        except OSError:
            meta["size"] = 0
        return 200, {"src": paths[0], **meta}

    def _resolve_out_dir(self, body, kind: str = "videos") -> str:
        """每次处理在目标目录下新建子文件夹，避免覆盖历史结果（对齐图片 daymark-images-日期）。
        kind 是产出域标识（videos / audio），只影响子目录命名与默认落点。"""
        target_dir = str((body or {}).get("target_dir") or "").strip().strip('"')
        if not target_dir:
            target_dir = os.path.join(self.images_data_base_dir(), kind)
        if not os.path.isdir(target_dir):
            try:
                os.makedirs(target_dir, exist_ok=True)
            except OSError as e:
                raise ApiError(500, f"无法创建输出目录：{e}") from e
        from datetime import datetime
        # 同一秒多次处理时加序号，保证目录唯一
        stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
        out = os.path.join(target_dir, f"daymark-{kind}-{stamp}")
        n = 1
        while os.path.isdir(out):
            out = os.path.join(target_dir, f"daymark-{kind}-{stamp}-{n}")
            n += 1
        try:
            os.makedirs(out, exist_ok=True)
        except OSError as e:
            raise ApiError(500, f"无法创建输出子目录：{e}") from e
        return out

    def videos_process(self, match, query, body):
        """启动异步任务；立即返回 job_id。校验错误仍同步 4xx。"""
        body = body or {}
        self._videos_sync_ffmpeg_override()
        tool = str(body.get("tool") or "").strip()
        srcs = body.get("srcs")
        options = body.get("options") or {}
        if not isinstance(options, dict):
            raise ApiError(400, "处理参数无效")
        delivery = str(body.get("delivery") or "folder")
        if delivery not in ("folder",):
            raise ApiError(400, "视频仅支持另存到文件夹（delivery=folder）")
        try:
            # 工具先行解析：音频文件只允许进音频转码工具（其余工具的视频参数对纯音频源不成立）
            allow_audio = tool == "audio"
            paths = video_tools.validate_srcs(srcs or [], allow_audio=allow_audio)
            video_tools.require_ffmpeg()
            if tool not in video_tools.MVP_TOOLS:
                raise video_tools.VideoToolsError(400, f"暂不支持的工具：{tool}")
            if tool == "merge" and len(paths) < 2:
                raise video_tools.VideoToolsError(400, "合并至少需要两个视频")
        except video_tools.VideoToolsError as e:
            raise ApiError(e.status, e.message) from e
        out_dir = self._resolve_out_dir(body)
        job_id = uuid.uuid4().hex
        _job_put(job_id, {
            "status": "running",
            "percent": 5,
            "error": None,
            "result": None,
            "tool": tool,
            "started": time.time(),
            "path": out_dir,
        })

        def _worker():
            _job_update(job_id, percent=15)
            total = max(1, len(paths))
            last = {"p": 15}

            def on_progress(i, n, frac):
                # 15% 起步 → 95% 封顶，避免与 done=100 抢跳变
                base = 15 + (80.0 * i) / n
                span = 80.0 / n
                pct = int(max(15, min(95, base + span * max(0.0, min(1.0, frac)))))
                if pct >= last["p"] + 1 or pct >= 95:
                    last["p"] = pct
                    _job_update(job_id, percent=pct)

            try:
                result = video_tools.run(
                    tool, options, paths, out_dir, progress_cb=on_progress,
                )
                _job_update(job_id, status="done", percent=100, result=result,
                            path=result.get("path") or out_dir)
            except video_tools.VideoToolsError as e:
                _job_update(job_id, status="error", percent=100, error=e.message)
            except Exception as e:
                _job_update(job_id, status="error", percent=100,
                            error=str(e) or "处理失败")

        threading.Thread(target=_worker, name=f"vid-job-{job_id[:8]}", daemon=True).start()
        return 200, {
            "job_id": job_id,
            "status": "running",
            "percent": 5,
            "async": True,
            "path": out_dir,
        }

    def videos_progress(self, match, query, body):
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
