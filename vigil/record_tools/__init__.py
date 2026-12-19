"""屏幕录制：DXGI 桌面复制（ddagrab）优先 → H.264 MP4，分段落盘 + 秒级收尾。

2026-10 拆包（纯搬家，逻辑零改动；原名 vigil/record_tools.py）：
- windows：显示器/窗口枚举与逐窗口抓取（DWM/Win32 探测与工具函数）
- capture：ffmpeg 采集管线（命令组装/编码器/扬声器麦克风/时长探测/清理）
- picker：录制区域框选（微信式亮区遮罩，Tk 线程内自洽）
- recorder：状态机与编排（start/stop、分段、自动续段、收尾混流、历史落库）
- overlay：红框/悬浮条/注解层 UI 线程（单 Tk 线程纪律）
- _base：共享常量与 RecordError

门面导出名与拆包前的模块顶层完全一致（含测试引用的下划线名），
`from vigil import record_tools` / `mock.patch("vigil.record_tools.…")`
全部照旧。互引方向：recorder → picker/overlay/capture/windows 单向；
picker/overlay/capture 对 recorder 的引用走函数内懒导入（防 import 环）。

长录制的三条硬要求（都是设计约束，别再改回去）：
① 分段写盘（默认 5 分钟一段，碎片化 MP4）——进程被杀最多丢当前段；
② ffmpeg 意外退出自动续段重启，并在状态里留痕（不许静默变短）；
③ 普通收尾直接拷贝视频流，只有实际触发跟随放大时才渲染。

录制与截图 OCR 互不持锁，但同一时刻全局只允许一个录制任务（_record_lock）。
"""
from ._base import (_BORDER, _DISK_CHECK_SEC, _MAX_RESTARTS, _MIN_FREE_BYTES,
                    _MIN_FREE_SEC, _SNIP_FONT, RecordError, log)
from .capture import (REC_BORDER, REC_INSET, WDA_EXCLUDEFROMCAPTURE,
                      _audio_wav_writer, _cleanup_temp_files, _dda_map,
                      _exclude_from_capture, _ffmpeg_errlog_path,
                      _pick_encoder, _pipeline_for, _probe_cache,
                      _probe_duration_ms, _real_hwnd, _remove_seg_dir,
                      _validate_output, build_ffmpeg_cmd, capture_info,
                      mic_devices, speaker_available, speaker_loopback,
                      warm_capture_probe)
from .overlay import _VK_MOD_ORDER, _VK_NAMES, _bar_screen_pos, _border_geometry, _record_ui_thread
from .picker import (_MIN_REGION, _pick_lock, _pick_region_flow,
                     _pick_region_overlay, pick_region)
from .recorder import (RecordHotkey, _begin_countdown, _collect_wavs,
                       _content_ready, _default_records_dir, _disk_watch,
                       _finalize_record, _graceful_stop, _launch_capture,
                       _output_path, _record_lock, _resolve_rect, _run_capture,
                       _last_cfg, _seg_dir_of, _start_cap_thread, _st, _storage,
                       _validate_rect, bind_storage, hotkey_cfg,
                       remember_last_cfg, reveal_in_explorer, start_record,
                       status, stop_record, set_paused, set_zoom)
from .windows import (_DWMWA_CLOAKED, _DWMWA_EXTENDED_FRAME_BOUNDS,
                      _PW_RENDERFULLCONTENT, _WindowFrameGrabber,
                      _dwm_frame_bounds, _is_cloaked, _window_capture_size,
                      _window_capture_thread, _window_icon_b64, desktop_rect,
                      list_windows, monitor_previews, monitors,
                      window_frame_rect, window_rect)

__all__ = [
    "RecordError", "RecordHotkey", "bind_storage", "build_ffmpeg_cmd",
    "capture_info", "desktop_rect", "hotkey_cfg", "list_windows",
    "mic_devices", "monitor_previews", "monitors", "pick_region",
    "remember_last_cfg", "reveal_in_explorer", "speaker_available",
    "speaker_loopback", "start_record", "status", "stop_record", "set_paused", "set_zoom",
    "warm_capture_probe", "window_frame_rect", "window_rect",
]
