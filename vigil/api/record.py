"""屏幕录制 API（工具箱 → 屏幕录制）。

方法定义在 Mixin 上，由 vigil.api.Api 继承。
"""
from __future__ import annotations

import os

from .common import ApiError
from ..settings_contract import RECORD_FRAME_RATES, record_fps, record_max_mbps, record_view


class RecordApiMixin:

    def record_config(self, match, query, body):
        """参数面板数据：ffmpeg 状态 / 显示器列表 / 麦克风设备 / 当前设置。"""
        from .. import record_tools as rt
        from ..tools import video_tools
        custom = str((self.storage.get_setting("videos", {}) or {}).get("ffmpeg_path") or "")
        ff_ok = video_tools.ffmpeg_available(custom)
        ff_path = ""
        if ff_ok:
            try:
                ff_path = video_tools.find_ffmpeg(custom)
            except video_tools.VideoToolsError:
                ff_ok = False
        saved = record_view(self.storage.get_setting("record", {}))
        if ff_ok and ff_path:
            # 打开录制页就把探测预热（显示器映射 / 硬件编码器）：这些每次要
            # 一两秒，留在「点开始录制」那一刻做，等于把用户开头几秒录丢了
            rt.warm_capture_probe(ff_path, fps=saved["fps"])
        return 200, {
            "ffmpeg": {"ok": ff_ok, "path": ff_path},
            "monitors": rt.monitors() if os.name == "nt" else [],
            "mic_devices": rt.mic_devices(ff_path) if (ff_ok and ff_path) else [],
            "speaker_available": rt.speaker_available(),
            "record": saved,
            "frame_rates": RECORD_FRAME_RATES,
            # 这台机器的采集能力（桌面复制可用屏、编译进的编码器）；
            # 探测结果进程内缓存，页面刷新不会重复付代价
            "capture": rt.capture_info(ff_path) if ff_ok else {},
            # storage.path 是 db 文件，默认目录取其所在的数据目录
            "default_dir": os.path.join(os.path.dirname(self.storage.path), "records"),
            "state": rt.status(),
        }

    def record_install_speaker(self, match, query, body):
        """一键安装扬声器采集组件 pyaudiowpatch（公共镜像链，无需管理员）。
        WASAPI loopback 直采系统声音，装完即可用。"""
        from .. import record_tools as rt
        if rt.speaker_available():
            return 200, {"ok": True, "message": "扬声器采集组件已就绪"}
        from .. import deps
        import importlib.util
        log_lines = []
        ok = deps.pip_install(
            "pyaudiowpatch",
            check=lambda: importlib.util.find_spec("pyaudiowpatch") is not None,
            on_log=log_lines.append)
        return 200, {
            "ok": ok,
            "log": "\n".join(log_lines)[-2000:],
            "message": ("扬声器采集组件安装成功" if ok
                        else "安装失败，请手动执行：pip install pyaudiowpatch"),
        }

    def record_monitors(self, match, query, body):
        """屏幕列表（带每块屏的真实预览缩略图），供录制页展示与选择。"""
        from .. import record_tools as rt
        try:
            return 200, {"monitors": rt.monitor_previews()}
        except Exception as e:
            raise ApiError(500, f"截取屏幕预览失败：{e}") from e

    def record_windows(self, match, query, body):
        """可见窗口列表（窗口录制候选）。"""
        from .. import record_tools as rt
        return 200, {"windows": rt.list_windows()}

    def record_start(self, match, query, body):
        """开始录制。mode=region 且无 region 时后端弹框选遮罩（状态 selecting）。"""
        from .. import record_tools as rt
        from ..tools import video_tools
        saved = record_view(self.storage.get_setting("record", {}))
        cfg = {
            "mode": body.get("mode") if body.get("mode") in (
                "screen", "region", "window") else "screen",
            "window_hwnd": int(body.get("window_hwnd") or 0),
            "monitor": body.get("monitor"),
            "region": body.get("region") if isinstance(body.get("region"), list) else None,
            "fps": record_fps(body.get("fps", saved["fps"])),
            "max_mbps": record_max_mbps(body.get("max_mbps", saved["max_mbps"])),
            "delay": body.get("delay"),
            "zoom_percent": body.get("zoom_percent", saved.get("zoom_percent", 0)),
            "limit_sec": body.get("limit_sec", saved.get("limit_sec", 0)),
            "mic": bool(body.get("mic")),
            "mic_device": str(body.get("mic_device") or ""),
            "speaker": bool(body.get("speaker")),
            "live_preview": bool(body.get("live_preview")),
            "review": bool(body.get("review")),
            "dark": bool(body.get("dark")),
            "show_cursor": bool(body.get("show_cursor", True)),
            "show_click": bool(body.get("show_click", True)),
            "show_keys": bool(body.get("show_keys", True)),
            # 采集链：请求没带就用设置里的值（设置是唯一真源）
            "engine": str(body.get("engine") or saved.get("engine") or "auto"),
            "encoder": str(body.get("encoder") or saved.get("encoder") or "auto"),
            "quality": str(body.get("quality") or saved.get("quality") or "balanced"),
            "segment_sec": int(body.get("segment_sec")
                               if body.get("segment_sec") is not None
                               else saved.get("segment_sec", 300)),
            "output_dir": str(body.get("output_dir") or "").strip()[:500],
        }
        if not cfg["output_dir"]:
            cfg["output_dir"] = os.path.join(os.path.dirname(self.storage.path), "records")
        if cfg["mode"] == "region" and cfg["region"] is not None:
            if len(cfg["region"]) != 4:
                raise ApiError(400, "区域坐标必须是 [x, y, w, h]")
        try:
            ffmpeg = video_tools.find_ffmpeg(
                str((self.storage.get_setting("videos", {}) or {}).get("ffmpeg_path") or ""))
        except video_tools.VideoToolsError as e:
            raise ApiError(400, f"FFmpeg 未就绪：{e.message}（可到「视频处理」页一键安装）") from e
        try:
            r = rt.start_record(cfg, ffmpeg)
        except rt.RecordError as e:
            raise ApiError(e.status, e.message) from e
        # 热键记住本次参数（区域坐标除外，热键触发时重新框选）
        rt.remember_last_cfg(cfg)
        return 200, r

    def _record_ffmpeg(self):
        from ..tools import video_tools
        custom = str((self.storage.get_setting("videos", {}) or {}).get("ffmpeg_path") or "")
        try:
            return video_tools.find_ffmpeg(custom)
        except video_tools.VideoToolsError:
            return ""

    def record_estimate(self, match, query, body):
        from ..record_tools.services import size_estimate
        try:
            return 200, size_estimate(body)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ApiError(400, "录制参数无效") from exc

    def record_preflight(self, match, query, body):
        from ..record_tools.services import preflight
        directory = str(body.get("output_dir") or "").strip() or os.path.join(
            os.path.dirname(self.storage.path), "records")
        try:
            body = {**record_view(self.storage.get_setting("record", {})), **body}
            return 200, {"checks": preflight(body, self._record_ffmpeg(), directory)}
        except (ValueError, TypeError, OverflowError) as exc:
            raise ApiError(400, "录制参数无效") from exc

    def record_audio_test(self, match, query, body):
        from ..record_tools import recorder
        try:
            return 200, recorder.test_sound(body.get("kind"), str(body.get("device") or ""))
        except recorder.RecordError as exc:
            raise ApiError(exc.status, exc.message) from exc

    def record_mute(self, match, query, body):
        from ..record_tools import recorder
        try:
            return 200, recorder.set_muted(body.get("kind"), body.get("muted"))
        except recorder.RecordError as exc:
            raise ApiError(exc.status, exc.message) from exc

    def record_preview(self, match, query, body):
        from ..record_tools import recorder
        return 200, {"jpeg": recorder.live_image()}

    def record_trim(self, match, query, body):
        from ..record_tools import services, RecordError
        from ..tools.video_tools import VideoToolsError
        row = self._capture_or_404(body)
        ffmpeg = self._record_ffmpeg()
        if not ffmpeg:
            raise ApiError(400, "未找到 FFmpeg")
        try:
            return 200, services.trim_capture(self.storage, row, body.get("start_ms"),
                                              body.get("end_ms"), ffmpeg)
        except (RecordError, VideoToolsError) as exc:
            raise ApiError(exc.status, exc.message) from exc
        except OSError as exc:
            raise ApiError(500, f"裁剪失败，请检查保存目录和可用空间（{exc}）") from exc

    def record_zoom(self, match, query, body):
        from .. import record_tools as rt
        try:
            return 200, rt.set_zoom(body.get("zoom_percent"))
        except rt.RecordError as e:
            raise ApiError(e.status, e.message) from e

    def record_pause(self, match, query, body):
        from .. import record_tools as rt
        if not isinstance(body.get("paused"), bool):
            raise ApiError(400, "请指定暂停或继续")
        try:
            return 200, rt.set_paused(body["paused"])
        except rt.RecordError as e:
            raise ApiError(e.status, e.message) from e

    def record_stop(self, match, query, body):
        from .. import record_tools as rt
        r = rt.stop_record(discard=bool(body.get("discard")))
        return 200, r

    def record_status(self, match, query, body):
        from .. import record_tools as rt
        return 200, rt.status()

    def record_list(self, match, query, body):
        """录制文件库：列表只回最近 100 条，总数/总大小按全表算（页头用）。"""
        return 200, {"files": self.storage.list_captures(100),
                     **self.storage.capture_stats()}

    def _capture_or_404(self, body):
        cid = str((body or {}).get("id") or "")
        row = self.storage.get_capture(cid) if cid else None
        if not row:
            raise ApiError(404, "记录不存在")
        return row

    def record_open(self, match, query, body):
        """用系统播放器打开录像。只认库里的 id，不接受任意路径。"""
        row = self._capture_or_404(body)
        path = str(row.get("path") or "")
        if not path or not os.path.exists(path):
            raise ApiError(404, "录像文件已不在磁盘上，可在列表里移除这条记录")
        from ..tools import file_manager as fm
        try:
            fm.open_default(path)
        except fm.FileManagerError as e:
            raise ApiError(e.status, e.message) from e
        return 200, {"ok": True}

    def record_delete(self, match, query, body):
        """删除历史记录；body.file=true 连同 mp4 一起删（默认进回收站）。

        文件所在卷不支持回收站时返回 blocked，由前端确认后带 permanent=true
        重发——与文件管理同一套删除语义，不做「删一半」。
        """
        row = self._capture_or_404(body)
        removed_file = False
        path = str(row.get("path") or "")
        if (body or {}).get("file") and path and os.path.exists(path):
            from ..tools import file_manager as fm
            try:
                out = fm.delete_items([path], permanent=bool((body or {}).get("permanent")))
            except fm.FileManagerError as e:
                raise ApiError(e.status, e.message) from e
            if out.get("blocked"):
                return 200, {"ok": False, "file_removed": False,
                             "blocked": out["blocked"]}
            failed = out.get("failed") or []
            if failed:
                raise ApiError(500, f"文件删除失败：{failed[0].get('error') or '未知错误'}")
            removed_file = bool(out.get("deleted"))
        self.storage.delete_capture(row["id"])
        return 200, {"ok": True, "file_removed": removed_file, "blocked": []}








    def record_reveal(self, match, query, body):
        """在资源管理器中定位文件（与录制完成后的自动打开同一实现）。"""
        from .. import record_tools as rt
        path = str(body.get("path") or "")
        if not path or not os.path.exists(path):
            raise ApiError(404, "文件不存在")
        rt.reveal_in_explorer(path)
        return 200, {"ok": True}
