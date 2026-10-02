"""屏幕录制 API（工具箱 → 屏幕录制）。

方法定义在 Mixin 上，由 vigil.api.Api 继承。
"""
from __future__ import annotations

import os
import subprocess

from .api_common import ApiError
from .settings_contract import record_view


class RecordApiMixin:

    def record_config(self, match, query, body):
        """参数面板数据：ffmpeg 状态 / 显示器列表 / 麦克风设备 / 当前设置。"""
        from . import record_tools as rt
        from . import video_tools
        custom = str((self.storage.get_setting("videos", {}) or {}).get("ffmpeg_path") or "")
        ff_ok = video_tools.ffmpeg_available(custom)
        ff_path = ""
        if ff_ok:
            try:
                ff_path = video_tools.find_ffmpeg(custom)
            except video_tools.VideoToolsError:
                ff_ok = False
        return 200, {
            "ffmpeg": {"ok": ff_ok, "path": ff_path},
            "monitors": rt.monitors() if os.name == "nt" else [],
            "mic_devices": rt.mic_devices(ff_path) if (ff_ok and ff_path) else [],
            "speaker_available": rt.speaker_available(),
            "record": record_view(self.storage.get_setting("record", {})),
            # storage.path 是 db 文件，默认目录取其所在的数据目录
            "default_dir": os.path.join(os.path.dirname(self.storage.path), "records"),
            "state": rt.status(),
        }

    def record_install_speaker(self, match, query, body):
        """一键安装扬声器采集组件 pyaudiowpatch（公共镜像链，无需管理员）。
        WASAPI loopback 直采系统声音，装完即可用。"""
        from . import record_tools as rt
        if rt.speaker_available():
            return 200, {"ok": True, "message": "扬声器采集组件已就绪"}
        from . import deps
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
        from . import record_tools as rt
        try:
            return 200, {"monitors": rt.monitor_previews()}
        except Exception as e:
            raise ApiError(500, f"截取屏幕预览失败：{e}") from e

    def record_windows(self, match, query, body):
        """可见窗口列表（窗口录制候选）。"""
        from . import record_tools as rt
        return 200, {"windows": rt.list_windows()}

    def record_start(self, match, query, body):
        """开始录制。mode=region 且无 region 时后端弹框选遮罩（状态 selecting）。"""
        from . import record_tools as rt
        from . import video_tools
        cfg = {
            "mode": body.get("mode") if body.get("mode") in (
                "screen", "region", "window") else "screen",
            "window_hwnd": int(body.get("window_hwnd") or 0),
            "monitor": body.get("monitor"),
            "region": body.get("region") if isinstance(body.get("region"), list) else None,
            "fps": body.get("fps"),
            "delay": body.get("delay"),
            "mic": bool(body.get("mic")),
            "mic_device": str(body.get("mic_device") or ""),
            "speaker": bool(body.get("speaker")),
            "show_cursor": bool(body.get("show_cursor", True)),
            "show_click": bool(body.get("show_click", True)),
            "show_keys": bool(body.get("show_keys", True)),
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

    def record_stop(self, match, query, body):
        from . import record_tools as rt
        r = rt.stop_record(discard=bool(body.get("discard")))
        return 200, r

    def record_status(self, match, query, body):
        from . import record_tools as rt
        return 200, rt.status()

    def record_list(self, match, query, body):
        return 200, {"files": self.storage.list_captures(100)}

    def record_delete(self, match, query, body):
        """删除历史记录；body.file=true 连同 mp4 文件一起删。"""
        cid = str(body.get("id") or "")
        row = self.storage.get_capture(cid) if cid else None
        if not row:
            raise ApiError(404, "记录不存在")
        self.storage.delete_capture(cid)
        removed_file = False
        if body.get("file") and row.get("path") and os.path.exists(row["path"]):
            try:
                os.remove(row["path"])
                removed_file = True
            except OSError as e:
                raise ApiError(500, f"文件删除失败：{e}") from e
        return 200, {"ok": True, "file_removed": removed_file}








    def record_reveal(self, match, query, body):
        """在资源管理器中定位文件（桌面端也可走 pywebview 的 open_path）。"""
        path = str(body.get("path") or "")
        if not path or not os.path.exists(path):
            raise ApiError(404, "文件不存在")
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)],
                             creationflags=0x08000000)
        return 200, {"ok": True}
