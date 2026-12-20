"""录制状态机与编排：start/stop、分段、自动续段、收尾混流、历史落库。"""
from __future__ import annotations

import os
import queue
import subprocess
import threading
import time

from ..tools import record_capture as cap
from ._base import (_DISK_CHECK_SEC, _MAX_RESTARTS, _MIN_FREE_BYTES, _MIN_FREE_SEC,
                    RecordError, log)
from . import ink, picker, preview, services, zoom
from ..settings_contract import record_fps, record_max_mbps, zoom_percent
from .capture import (_audio_wav_writer, build_ffmpeg_cmd, mic_devices,
                      speaker_available, _cleanup_temp_files, _ffmpeg_errlog_path,
                      _pipeline_for, _probe_duration_ms,
                      _remove_seg_dir, _validate_output)
from .overlay import _record_ui_thread
from .windows import (desktop_rect, monitors, window_rect, _dwm_frame_bounds,
                      _window_capture_size, _window_capture_thread)


_record_lock = threading.RLock()
_st: dict = {"state": "idle", "proc": None, "out_path": "", "active_since": None, "elapsed": 0.0,
             "abort": None, "ui_q": None, "ui_thread": None, "meta": {},
             "wav_specs": [], "errlog_path": None,
             "last_check": None,
             # 长录制守护用：段目录、重启次数、是否收到停止请求
             "seg_dir": "", "restarts": 0, "stopping": False,
             "pipeline": {}, "note": ""}
_storage = None


def bind_storage(storage) -> None:
    """api 装配时注入存储句柄（录制结束异步落历史）。"""
    global _storage
    _storage = storage


_LIVE = ("recording", "pausing", "paused", "resuming")


def _elapsed(st: dict) -> float:
    start = st.get("active_since")
    return st.get("elapsed", 0.0) + (time.monotonic() - start if start is not None else 0)


def _freeze(st: dict) -> None:
    if st.get("active_since") is not None and st.get("tracks"):
        st["tracks"][-1].duration = time.monotonic() - st["active_since"]
    st["elapsed"] = _elapsed(st)
    st["active_since"] = None
    for spec in st.get("wav_specs") or []:
        spec["take"] = None


def _clock_snapshot() -> tuple[str, int]:
    """悬浮条每帧读取，不扫描磁盘。"""
    with _record_lock:
        return _st["state"], int(_elapsed(_st) * 1000)


def set_zoom(percent) -> dict:
    with _record_lock:
        if _st["state"] not in _LIVE:
            raise RecordError("当前没有正在录制的任务", 409)
        if percent != zoom_percent(percent):
            raise RecordError("请选择支持的放大倍数")
        if percent and not _st["zoom_available"]:
            raise RecordError("智能放大需要 OpenCV 和 NumPy")
        _st["zoom_percent"] = int(percent)
        return {"ok": True, "zoom_percent": int(percent)}


def _sample_zoom(pos, clicked, held):
    with _record_lock:
        if _st["state"] == "recording" and _st.get("tracks"):
            track = _st["tracks"][-1]
            if _st["zoom_percent"] or track.view != zoom.FULL:
                track.sample(time.monotonic() - _st["active_since"],
                             _st["zoom_percent"], pos, clicked, held)


def _bar_status():
    with _record_lock:
        phase = _st["state"]
        meters = [_audio_status(s, phase) for s in _st.get("wav_specs") or []]
        return (phase, int(_elapsed(_st)), _st.get("zoom_percent", 0), meters)


def set_paused(paused: bool) -> dict:
    """只提交状态变更。进程的启停始终由采集线程串行执行。"""
    with _record_lock:
        st = _st
        if st["state"] not in _LIVE:
            raise RecordError("当前没有正在录制的任务", 409)
        if paused and st["state"] == "recording":
            _freeze(st)
            st["state"] = "pausing"
        elif not paused and st["state"] == "paused":
            st["state"] = "resuming"
        st["wake"].set()
        return {"ok": True, "state": st["state"]}


def test_sound(kind, device):
    with _record_lock:
        if _st["state"] != "idle" or _st.get("testing"):
            raise RecordError("正在录制或试音，请稍后再试", 409)
        _st["testing"] = True
    try:
        return services.audio_sample(kind, device)
    finally:
        with _record_lock:
            _st["testing"] = False


def set_muted(kind, muted):
    if not isinstance(muted, bool):
        raise RecordError("请指定静音状态")
    with _record_lock:
        if _st["state"] not in _LIVE:
            raise RecordError("当前没有正在录制的任务", 409)
        for spec in _st["wav_specs"]:
            if spec["kind"] == kind:
                spec["muted"] = muted
                return {"ok": True, "muted": muted}
        raise RecordError("本次未开启该音源")


def live_image():
    with _record_lock:
        source = _st.get("preview") if _st["state"] == "recording" else None
    return source.image() if source else None


def _audio_status(spec, phase):
    take, updated, db = spec.get("meter", (None, 0, -60))
    if not spec["thread"].is_alive():
        state = "failed"
    elif spec.get("muted"):
        state = "muted"
    elif phase != "recording":
        state = "paused"
    elif take == spec["take"] and time.monotonic() - updated < 2:
        state = "active"
    elif time.monotonic() - spec["take"] < 2:
        state = "starting"
    else:
        state = "stalled"
    return {"kind": spec["kind"], "state": state, "muted": bool(spec.get("muted")),
            "db": db if state == "active" else -60}


def status() -> dict:
    with _record_lock:
        st = _st["state"]
        out = {"state": st, "elapsed_ms": int(_elapsed(_st) * 1000) if st in _LIVE else 0,
               "zoom_percent": _st.get("zoom_percent", 0),
               "frame_size": _st.get("frame_size") if st in _LIVE else None,
               "zoom_available": _st["zoom_available"] if st in _LIVE else zoom.available(),
               "zoom_progress": _st.get("zoom_progress") if st == "finalizing" else None,
               "viewport": (_st["tracks"][-1].view if st == "recording" and _st.get("tracks")
                            else zoom.FULL),
               "limit_sec": (_st.get("meta") or {}).get("limit_sec", 0),
               "result": _st.get("result"),
               "saved_file": _st.get("saved_file") if st == "idle" else None,
               "preview_enabled": bool(_st.get("preview")) and st in _LIVE,
               "audio": [_audio_status(spec, st) for spec in _st.get("wav_specs") or []]
                        if st in _LIVE else [],
               "output": _st["out_path"] if st in (*_LIVE, "finalizing") else "",
               "mode": (_st.get("meta") or {}).get("mode", ""),
               "check": _st.get("last_check"),
               # 采集链与守护状态：用户要能看见「现在用的是哪条链、断过没有」，
               # 不许出问题时只能靠猜
               "pipeline": _st.get("pipeline") or {},
               "segment_bytes": _st.get("segment_bytes", 0) if st in _LIVE else 0,
               "segments": len(_st.get("seg_dir") and
                               cap.list_segments(_st["seg_dir"]) or []),
               "restarts": int(_st.get("restarts") or 0),
               "note": _st.get("note") or ""}
        if st == "countdown":
            out["countdown_left_ms"] = max(
                0, int((_st["countdown_until"] - time.time()) * 1000))
        return out


def _validate_rect(rect: dict) -> tuple[int, int, int, int]:
    try:
        x, y, w, h = int(rect["x"]), int(rect["y"]), int(rect["w"]), int(rect["h"])
    except Exception as e:
        raise RecordError("区域参数不完整") from e
    d = desktop_rect()
    if w < 32 or h < 32:
        raise RecordError("区域太小（至少 32×32）")
    # 夹到虚拟桌面内
    x = max(d["x"], min(x, d["x"] + d["w"] - 32))
    y = max(d["y"], min(y, d["y"] + d["h"] - 32))
    w = min(w, d["x"] + d["w"] - x)
    h = min(h, d["y"] + d["h"] - y)
    return x, y, w, h


def _resolve_rect(cfg: dict) -> tuple[int, int, int, int]:
    """mode=screen 按 monitor 索引取屏（None=整个虚拟桌面）；region 用给定框；
    window 用目标窗口当前矩形（倒计时数字/特效定位用，采集由 gdigrab 跟踪）。"""
    if cfg.get("mode") == "window":
        hwnd = int(cfg.get("window_hwnd") or 0)
        r = window_rect(hwnd)
        return r["x"], r["y"], r["w"], r["h"]
    if cfg.get("mode") == "region":
        region = cfg.get("region")
        if not region:
            raise RecordError("缺少区域坐标")
        return _validate_rect({"x": region[0], "y": region[1],
                               "w": region[2], "h": region[3]})
    idx = cfg.get("monitor")
    if idx is None or int(idx) < 0:
        d = desktop_rect()
        return d["x"], d["y"], d["w"], d["h"]
    ms = monitors()
    if not ms:
        raise RecordError("无法枚举显示器")
    if int(idx) >= len(ms):
        raise RecordError(f"显示器 {idx} 不存在（共 {len(ms)} 块）")
    m = ms[int(idx)]
    return m["x"], m["y"], m["w"], m["h"]


def _output_path(output_dir: str) -> str:
    import datetime
    d = output_dir or _default_records_dir()
    os.makedirs(d, exist_ok=True)
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    path = os.path.join(d, f"daymark-rec-{ts}.mp4")
    i = 2
    while os.path.exists(path) or os.path.exists(_seg_dir_of(path, 0)) or os.path.exists(path + ".mux"):
        path = os.path.join(d, f"daymark-rec-{ts}-{i}.mp4")
        i += 1
    return path


def _warm_encoder_for_start(ffmpeg: str, cfg: dict) -> None:
    """倒计时/框选窗口里把编码器探测跑掉（2026-10-25 竞态修复的第三道保险）。

    冷缓存时开录路径的口径是「先落 libx264、探测丢后台」；这里在用户还
    没真正开录时就把这次要用的键（偏好/源种类/帧率）探完，开录一刻
    直接命中缓存拿到 NVENC。"""
    try:
        from . import capture as cap_mod
        prefer = str(cfg.get("encoder") or "auto")
        fps = record_fps(cfg.get("fps"))
        if cfg.get("mode") == "window":
            src = cap.pipe_source(640, 360)
        elif cfg.get("engine") != "gdigrab" and (mapping := cap_mod._dda_map(ffmpeg)):
            src = cap_mod.ddagrab_stub(mapping.get(cfg.get("monitor"), min(mapping.values())))
        else:
            src = cap_mod.gdigrab_stub()
        cap_mod._pick_encoder(ffmpeg, src, prefer, fps, "balanced", block=True)
    except Exception:
        log.debug("开录前编码器预热失败（开录时按需探测兜底）", exc_info=True)


def start_record(cfg: dict, ffmpeg: str) -> dict:
    """开始录制。mode=region 且未带 region 时先弹框选遮罩（返回 selecting）。"""
    with _record_lock:
        if _st["state"] != "idle" or _st.get("testing"):
            raise RecordError("已有录制或试音任务进行中", 409)
        if not ffmpeg:
            raise RecordError("未找到 FFmpeg：请到「视频处理」页一键安装")
        threading.Thread(target=_warm_encoder_for_start,
                         args=(ffmpeg, dict(cfg or {})),
                         name="vigil-enc-warm", daemon=True).start()
        fps = record_fps(cfg.get("fps"))
        delay = max(0, min(30, int(cfg.get("delay") or 0)))
        mic = bool(cfg.get("mic"))
        mic_device = str(cfg.get("mic_device") or "").strip()
        if mic:
            devs = mic_devices(ffmpeg)
            if not devs:
                raise RecordError("未找到麦克风，请检查设备或安装声音采集组件")
            if mic_device and mic_device not in devs:
                raise RecordError("所选麦克风不可用，请重新选择")
            mic_device = mic_device or devs[0]
        speaker = bool(cfg.get("speaker"))
        if speaker and not speaker_available():
            raise RecordError("扬声器采集组件未安装：录制页勾选「扬声器」会自动安装")
        window_hwnd = int(cfg.get("window_hwnd") or 0)
        if str(cfg.get("mode") or "") == "window":
            import ctypes
            if not window_hwnd or not ctypes.windll.user32.IsWindow(
                    ctypes.c_void_p(window_hwnd)):
                raise RecordError("目标窗口已关闭，请重新选择窗口")
        try:
            limit = max(0, min(86400, int(cfg.get("limit_sec") or 0)))
        except (ValueError, TypeError, OverflowError) as e:
            raise RecordError("录制时长应为秒数") from e
        percent = zoom_percent(cfg.get("zoom_percent"))
        if percent and not zoom.available():
            raise RecordError("智能放大需要 OpenCV 和 NumPy，请安装组件或关闭放大")
        meta = {"limit_sec": limit, "mode": str(cfg.get("mode") or "screen"), "fps": fps,
                "delay": delay, "mic": mic, "mic_device": mic_device,
                "window_hwnd": window_hwnd,
                "speaker": speaker,
                "live_preview": bool(cfg.get("live_preview", False)),
                "review": bool(cfg.get("review", False)),
                "dark": bool(cfg.get("dark", False)),
                "show_cursor": bool(cfg.get("show_cursor", True)),
                "show_click": bool(cfg.get("show_click", True)),
                "show_keys": bool(cfg.get("show_keys", True)),
                "engine": str(cfg.get("engine") or "auto"),
                "encoder": str(cfg.get("encoder") or "auto"),
                "quality": str(cfg.get("quality") or "balanced"),
                "max_mbps": record_max_mbps(cfg.get("max_mbps")),
                "segment_sec": max(0, int(cfg.get("segment_sec", cap.DEFAULT_SEGMENT_SEC))),
                "output_dir": str(cfg.get("output_dir") or "")}
        meta["ink"] = ink.Ink()
        _st.update(meta=meta, last_check=None, result=None, saved_file=None, preview=None, note="", pipeline={},
                   segment_bytes=0,
                   seg_dir="", restarts=0, errlog_path=None, wav_specs=[],
                   out_path="", proc=None, cap_thread=None, cap_stop=None,
                   video_pipe=False, elapsed=0.0, active_since=None, stopping=False,
                   zoom_percent=percent, zoom_available=zoom.available(), zoom_progress=None,
                   tracks=[], wake=threading.Event(), discard=False)
        _st["ffmpeg"] = ffmpeg

        if meta["mode"] == "region" and not cfg.get("region"):
            # 先弹框选遮罩，确认后由 _pick_region_flow 继续
            _st["state"] = "selecting"
            _st["abort"] = threading.Event()
            threading.Thread(target=picker._pick_region_flow, args=(_st["abort"],), name="vigil-record-pick",
                             daemon=True).start()
            return {"ok": True, "state": "selecting"}

        return _begin_countdown(_resolve_rect(cfg), delay)


# ============================ 区域框选（微信式亮区） ============================


def _seg_dir_of(out_path: str, segment_sec: int) -> str:
    return os.path.dirname(cap.segment_pattern(out_path, segment_sec))


def _launch_capture(ffmpeg: str, out_path: str, meta: dict, pipeline: dict,
                    seg_start: int, errlog) -> subprocess.Popen:
    """起一个采集进程；分段模式下从 seg_start 号接着写。"""
    # 关闭定时分段时，每次暂停或重启仍单独写一段，不能覆盖前面录好的内容。
    target = out_path if pipeline["segment_sec"] else os.path.join(
        _seg_dir_of(out_path, 0), f"seg-{seg_start:03d}.mp4")
    cmd = build_ffmpeg_cmd(ffmpeg, target, src=pipeline["src"],
                           encoder=pipeline["encoder"],
                           quality=pipeline["quality"],
                           max_bps=pipeline.get("max_bps", 0),
                           fps=int(meta.get("fps") or 30),
                           segment_sec=pipeline["segment_sec"],
                           start_number=seg_start)
    if meta.get("live_preview"):
        cmd += preview.output_args(pipeline["src"])
    log.debug("采集命令：%s", subprocess.list2cmdline(cmd))
    return subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stderr=errlog,
        stdout=subprocess.PIPE if meta.get("live_preview") else subprocess.DEVNULL,
        creationflags=0x08000000 if os.name == "nt" else 0)


def _start_cap_thread(pipeline: dict, meta: dict, proc, st) -> None:
    """窗口模式：Python 抓帧线程按墙钟喂 BGRA 帧（PrintWindow 能跟住移动窗口）。"""
    if pipeline["src"]["kind"] != "pipe":
        return
    st["video_pipe"] = True
    st["cap_stop"] = threading.Event()
    hwnd = int(meta.get("window_hwnd") or 0)
    st["cap_thread"] = threading.Thread(
        target=_window_capture_thread,
        args=(hwnd, pipeline["src"]["w"], pipeline["src"]["h"],
              int(meta.get("fps") or 30), proc.stdin, st["cap_stop"],
              threading.Event()),
        kwargs={"ink": meta.get("ink")},
        name="vigil-rec-cap", daemon=True)
    st["cap_thread"].start()


def _disk_watch(out_path: str, meta: dict, pipeline: dict,
                stop_ev: threading.Event, low_ev: threading.Event) -> None:
    """预留一份成片的空间，避免录完才发现无法合并。"""
    fps = int(meta.get("fps") or 30)
    bitrate = pipeline.get("max_bps") or cap.estimate_bitrate(pipeline["src"], fps, pipeline["quality"])
    while not stop_ev.is_set():
        free = cap.free_bytes(os.path.dirname(out_path))
        reserve = 0
        for path in cap.list_segments(_seg_dir_of(out_path, 0)):
            try:
                reserve += os.path.getsize(path)
            except OSError:
                continue
        if _st.get("out_path") == out_path:
            _st["segment_bytes"] = reserve
        if meta.get("speaker") or meta.get("mic"):
            reserve += int(_elapsed(_st) * 24000)
        free -= reserve
        audio_tracks = sum(bool(meta.get(k)) for k in ("mic", "speaker"))
        sec = free / max(1, bitrate / 4 + audio_tracks * 192000)
        if free >= _MIN_FREE_BYTES and sec >= _MIN_FREE_SEC:
            stop_ev.wait(_DISK_CHECK_SEC)
            continue
        log.warning("磁盘空间不足（剩余 %.1f MB，约够录 %.0f 秒），主动收尾",
                    free / 1048576, sec)
        low_ev.set()
        return


def _graceful_stop(proc, st) -> None:
    """优雅收尾：管道输入下 'q' 只是像素字节，要关 stdin；其余发 'q'。"""
    try:
        if st.get("video_pipe"):
            st["cap_stop"].set()  # 抓帧线程退出时关闭 stdin，避免与写入抢锁
        else:
            proc.stdin.write(b"q")
            proc.stdin.flush()
        proc.wait(timeout=10)
    except Exception:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                log.warning("采集进程 terminate 也失败，已 kill", exc_info=True)


def _content_ready(out_path: str, st, seg_sec: int) -> bool:
    return bool(cap.list_segments(st.get("seg_dir") or ""))


def _start_take(ffmpeg, out_path, meta, pipeline, errlog, st):
    """持锁启动一段，共享同一套采集源和编码参数。"""
    number = cap.next_segment_number(st["seg_dir"])
    proc = _launch_capture(ffmpeg, out_path, meta, pipeline, number, errlog)
    st["proc"] = proc
    st["preview"] = None
    if meta.get("live_preview"):
        st["preview"] = preview.LivePreview()
        st["preview"].start(proc.stdout)
    _start_cap_thread(pipeline, meta, proc, st)
    st["tracks"].append(zoom.ZoomTrack(number))
    st["active_since"] = time.monotonic()
    for spec in st["wav_specs"]:
        spec["take"] = st["active_since"]
    st["state"] = "recording"


def _end_take(st):
    proc = st["proc"]
    if proc is None:
        return
    if proc.poll() is None:
        if st["discard"]:
            try:
                proc.kill()
                proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                log.warning("丢弃时未能确认采集进程退出", exc_info=True)
        else:
            _graceful_stop(proc, st)
    if st.get("cap_thread"):
        st["cap_stop"].set()
        st["cap_thread"].join(2)
    st["proc"] = None


def _run_capture(ffmpeg: str, out_path: str, meta: dict, pipeline: dict,
                 errlog, st) -> tuple[float, int, str]:
    """采集线程独占子进程。主动暂停、停止和异常退出分开处理。"""
    t0 = time.time()
    stop_ev, low_ev = threading.Event(), threading.Event()
    threading.Thread(target=_disk_watch, args=(out_path, meta, pipeline, stop_ev, low_ev),
                     name="vigil-record-disk", daemon=True).start()
    limit = meta.get("limit_sec", 0)
    try:
        while True:
            with _record_lock:
                st["wake"].clear()
                if st["stopping"]:
                    break
                if low_ev.is_set():
                    st["note"] = "磁盘空间不足，已提前停止录制"
                    break
                if limit and _elapsed(st) >= limit:
                    st["note"] = (st["note"] + " 已达到设定时长，自动停止录制").strip()
                    break
                phase = st["state"]
                if phase == "recording" and st["proc"].poll() is not None:
                    _freeze(st)
                    if st["restarts"] >= _MAX_RESTARTS:
                        st["note"] = "采集反复中断，已停止重试"
                        break
                    st["restarts"] += 1
                    st["note"] = f'采集中断过 {st["restarts"]} 次，已自动续录'
                    if meta.get("live_preview"):
                        meta["live_preview"] = False
                        st["note"] += "，已关闭实时预览以保护录制"
                    log.warning(st["note"])
                    phase = "resuming"
                    st["state"] = phase
            if phase in ("pausing", "resuming"):
                _end_take(st)
                with _record_lock:
                    if st["stopping"]:
                        break
                    if phase == "pausing":
                        st["state"] = "paused"
                    else:
                        try:
                            _start_take(ffmpeg, out_path, meta, pipeline, errlog, st)
                        except OSError:
                            log.exception("采集进程重启失败")
                            st["note"] = "无法继续录制，已停止"
                            break
                continue
            st["wake"].wait(0.1)
    finally:
        stop_ev.set()
        with _record_lock:
            _freeze(st)
            st["state"] = "finalizing"
            st["abort"].set()
        _end_take(st)
    return t0, int(st["elapsed"] * 1000), st["note"]


def _collect_wavs(st, t0: float, vdur: float) -> list[dict]:
    """按有效视频时长校正 WAV 的漂移，设备中断时保留原音速。"""
    import wave as _wave
    out: list[dict] = []
    for spec in st.get("wav_specs") or []:
        path = spec["path"]
        if spec["thread"].is_alive() or not (os.path.exists(path) and os.path.getsize(path) > 44):
            log.warning("音轨缺失或为空，成片将不带这一路：%s", path)
            continue
        offset = 0.0  # 预热和暂停期间不写入 WAV
        try:
            with _wave.open(path, "rb") as w:
                wdur = w.getnframes() / max(1, w.getframerate())
        except Exception:
            log.warning("WAV 头读不了，跳过漂移校正：%s", path, exc_info=True)
            wdur = 0.0
        tempo = 1.0
        content = wdur - offset
        if spec.get("interrupted"):
            st["note"] = (st["note"] + " 录制中音频设备断开，声音可能不完整").strip()
        elif content > 0.5 and vdur > 0.5:
            tempo = max(0.25, min(4.0, content / max(0.1, vdur)))
        out.append({"path": path, "offset": offset, "tempo": tempo})
    return out


def _finalize_record(ffmpeg: str, out_path: str, st, meta: dict, t0: float,
                     duration: int, pipeline: dict) -> bool:
    """只有镜头实际移动时才渲染。渲染失败回退原画，复用同一份音轨。"""
    segments = []
    timings = []
    vdur = 0.0
    dropped = 0
    for seg in cap.list_segments(st["seg_dir"]):
        ms = _probe_duration_ms(ffmpeg, seg)
        if ms > 0:
            segments.append(seg)
            timings.append((seg, ms / 1000))
            vdur += ms / 1000
        else:
            dropped += 1
    if not segments:
        return False
    if dropped:
        st["note"] = f"已跳过 {dropped} 个无法读取的片段"
    st["expected_ms"] = int(vdur * 1000)
    wavs = _collect_wavs(st, t0, vdur)
    st["expect_audio"] = bool(wavs)
    tmp_out = out_path + ".mux"
    if len(wavs) < len(st.get("wav_specs") or []):
        st["note"] = (st["note"] + " 部分声音未录入，请检查音频设备").strip()
    list_path = os.path.join(st["seg_dir"], "concat.txt")
    with open(list_path, "w", encoding="utf-8") as fh:
        fh.write(cap.concat_list_text(segments))
    needs_zoom = any(track.frames for track in st.get("tracks", []))
    if needs_zoom and dropped:
        st["note"] += "，时间轴不完整，已回退到原画"
    if needs_zoom and not dropped:
        st["zoom_progress"] = 0
        try:
            zoom.render(ffmpeg, timings, st["tracks"], tmp_out, wavs, pipeline, meta["fps"],
                        lambda value: st.update(zoom_progress=value))
            check = _validate_output(ffmpeg, tmp_out)
            if (not check["ok"] or check["duration_ms"] + 500 < st["expected_ms"]
                    or (wavs and not check["has_audio"])):
                raise RecordError("放大成片校验失败")
            os.replace(tmp_out, out_path)
            st["last_check"] = check
            return True
        except Exception:
            log.exception("智能放大失败，回退到原画")
            st["note"] = (st["note"] + " 智能放大失败，已回退到原画").strip()
        finally:
            st["zoom_progress"] = None
    cmd = cap.build_finalize_cmd(ffmpeg, list_path, tmp_out, wavs, duration_sec=vdur)
    log.info("收尾合成：%d 段 / %d 路音频，视频流 copy（不重编码）",
             len(segments) or 1, len(wavs))
    rem = subprocess.run(cmd, capture_output=True, timeout=600,
                         creationflags=0x08000000 if os.name == "nt" else 0)
    if rem.returncode == 0 and os.path.exists(tmp_out):
        os.replace(tmp_out, out_path)
        return True
    log.warning("收尾合成失败（%s）：%s", rem.returncode,
                (rem.stderr or b"").decode("gbk", "replace")[:300])
    # 保留完整素材和 concat 清单，不能用单段冒充合并成功。
    return False


def _join_audio(st):
    for spec in st.get("wav_specs") or []:
        spec["thread"].join(3)
        if spec["thread"].is_alive():
            log.warning("音频线程未及时退出：%s", spec["kind"])


def _report_frame_rate(st, target, avg):
    if target <= 60 or not avg:
        return
    log.info("录制完成，目标 %d fps，成片平均 %.1f fps", target, avg)
    if avg < target * 0.9:
        note = f"成片平均 {avg:.1f} fps，低于目标 {target} fps，建议降低目标帧率或减小录制区域"
        st["note"] = (st["note"] + " " + note).strip()


def _begin_countdown(rect: tuple[int, int, int, int], delay: int) -> dict:
    """持锁调用。起唯一 UI 线程（倒计时遮罩 + 悬浮条 + 操作注解层共用一个
    Tcl 解释器），到点拉起 ffmpeg。"""
    meta = _st["meta"]
    try:
        out_path = _output_path(meta.get("output_dir"))
        seg_dir = _seg_dir_of(out_path, meta["segment_sec"])
        os.makedirs(seg_dir, exist_ok=False)
    except OSError as e:
        raise RecordError(f"无法创建录制目录，请检查保存位置和权限（{e}）") from e
    _st["seg_dir"] = seg_dir
    deadline = time.time() + delay
    _st.update({"out_path": out_path, "rect": rect, "state": "countdown",
                "countdown_until": deadline, "discard": False,
                "abort": threading.Event()})
    # 等上一轮 UI 线程完全退出（含线程内 gc）：两个 Tcl 解释器重叠会 abort
    prev_ui = _st.get("ui_thread")
    if prev_ui is not None and prev_ui.is_alive() and prev_ui is not threading.current_thread():
        prev_ui.join(timeout=2.0)
    cmd_q: queue.Queue = queue.Queue()
    _st["ui_q"] = cmd_q
    abort = _st["abort"]
    ui_t = threading.Thread(target=_record_ui_thread, args=(cmd_q, abort),
                            name="vigil-record-ui", daemon=True)
    _st["ui_thread"] = ui_t
    ui_t.start()
    cmd_q.put({"cmd": "countdown", "rect": rect, "deadline": deadline,
               "meta": meta})
    # 音频随倒计时并行录制到 WAV（pyaudio 初始化 2~3s，倒计时正好盖住）；
    # 停止后 worker 将视频与 WAV 混流成成品
    wav_specs = []
    for kind, want in (("speaker", meta.get("speaker")),
                       ("mic", meta.get("mic"))):
        if not want:
            continue
        spec = {"kind": kind, "take": None, "device": meta.get("mic_device")}
        spec["path"] = os.path.join(seg_dir, f"{kind}.wav")
        spec["ready"] = threading.Event()
        spec["thread"] = threading.Thread(target=_audio_wav_writer,
                                          args=(spec, abort),
                                          name=f"vigil-record-audio-{kind}",
                                          daemon=True)
        wav_specs.append(spec)
    for spec in wav_specs:
        spec["thread"].start()
    _st["wav_specs"] = wav_specs

    def worker():
        st = _st
        errlog = None
        result = "cancelled"
        try:
            for spec in wav_specs:
                spec["ready"].wait(3)
            if abort.wait(max(0, deadline - time.time())):
                return
            cmd_q.put({"cmd": "hide-mask"})
            if delay > 0 and abort.wait(0.35):
                return
            # 拉起 ffmpeg（音频 WAV 已在倒计时期间并行录制）。
            # 描边/悬浮条走 WDA_EXCLUDEFROMCAPTURE，采集整框原生分辨率（2K/4K 不缩水）
            ffmpeg = st.get("ffmpeg")
            meta = st["meta"] or {}
            x, y, w, h = st["rect"]
            hwnd = int(meta.get("window_hwnd") or 0)
            capture_size = None
            video_origin = (x, y)
            if hwnd:
                try:
                    capture_size = _window_capture_size(hwnd)
                    eb = _dwm_frame_bounds(hwnd)
                    if eb:
                        video_origin = (eb[0], eb[1])   # 成片 (0,0) 的屏幕坐标
                    log.info("窗口模式：PrintWindow 管道采集 %dx%d", *capture_size)
                except Exception as e:
                    log.warning("取窗口尺寸失败（%s），回落 gdigrab hwnd", e)
            pipeline = _pipeline_for(ffmpeg, meta, st["rect"], capture_size)
            with _record_lock:
                if abort.is_set():
                    return
                result = "failed"
                st["pipeline"] = pipeline["info"]
                st["frame_size"] = tuple(v & ~1 for v in (capture_size or (w, h)))
                st["errlog_path"] = _ffmpeg_errlog_path(out_path)
                errlog = open(st["errlog_path"], "w", encoding="utf-8")
                _start_take(ffmpeg, out_path, meta, pipeline, errlog, st)
            # UI：撤遮罩、条转计时，并按设置叠操作注解层（同一解释器）
            cmd_q.put({"cmd": "recording", "meta": meta,
                       "rect": (x, y, w, h), "origin": video_origin, "size": capture_size or (w, h)})
            t0, duration, _ = _run_capture(ffmpeg, out_path, meta, pipeline, errlog, st)
            _join_audio(st)
            discard = st["discard"]
            if discard:
                result = "cancelled"
                return
            ok = _content_ready(out_path, st, pipeline["segment_sec"])
            if not ok or not _finalize_record(ffmpeg, out_path, st, meta, t0, duration, pipeline):
                return
            check = st.get("last_check") or _validate_output(ffmpeg, out_path)
            st["last_check"] = check
            ok = (check["ok"] and check["duration_ms"] + 500 >= st["expected_ms"]
                  and (not st["expect_audio"] or check["has_audio"]))
            if ok and not discard:
                result = "saved"
                _report_frame_rate(st, meta["fps"], check.get("avg_fps"))
                if not meta["review"]:
                    reveal_in_explorer(out_path)
                if _storage is not None:
                    try:
                        st["saved_file"] = _storage.add_capture(
                            os.path.basename(out_path), out_path, os.path.getsize(out_path),
                            check.get("duration_ms") or duration, meta["mode"])
                    except Exception:
                        log.exception("录制历史落库失败")
                        st["note"] = "成片已保存，但未能写入录制文件列表"
            else:
                st["note"] = "成片校验未通过"
        except Exception:
            result = "failed"
            log.exception("录制线程异常")
        finally:
            abort.set()
            cmd_q.put({"cmd": "close"})
            if st.get("proc") is not None:
                _end_take(st)
            if result == "failed":
                _join_audio(st)
            if errlog:
                errlog.close()
            if result == "cancelled":
                if not errlog:
                    _join_audio(st)
                _cleanup_temp_files(out_path, wav_specs, st.get("errlog_path"))
            elif result == "saved":
                _remove_seg_dir(seg_dir)
                try:
                    os.remove(st["errlog_path"])
                except OSError:
                    pass
            else:
                st["note"] = (st["note"] + f" 未能生成完整录像，请检查素材目录 {seg_dir}").strip()
            meta_ink = st["meta"].get("ink")
            if meta_ink:
                meta_ink.clear()
            with _record_lock:
                st.update(state="idle", proc=None, result=result, seg_dir="", active_since=None, tracks=[], preview=None)

    threading.Thread(target=worker, name="vigil-record", daemon=True).start()
    return {"ok": True, "state": "countdown", "delay": delay}




def reveal_in_explorer(path: str) -> bool:
    """在资源管理器中打开 path 所在目录并选中该文件（Windows）。

    录制成功保存后自动调用（页面录制与热键录制都走这条），也供
    /api/record/reveal 复用。失败只记日志返回 False，绝不影响录制收尾。"""
    if not path or not os.path.exists(path):
        return False
    if os.name != "nt":
        return False
    try:
        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)],
                         creationflags=0x08000000)
        return True
    except Exception:
        log.warning("打开所在目录失败：%s", path, exc_info=True)
        return False


def stop_record(discard: bool = False) -> dict:
    """提交停止请求，暂停期间也能保存。由 worker 完成退出和清理再释放任务。"""
    with _record_lock:
        st = _st
        state = st["state"]
        if state in ("idle", "finalizing"):
            return {"ok": True, "state": state}
        if st.get("abort"):
            st["abort"].set()
        if state == "selecting" or (state == "countdown" and not st.get("abort")):
            if state == "countdown":
                _cleanup_temp_files(st["out_path"], st.get("wav_specs"), st.get("errlog_path"))
            st.update(state="idle", result="cancelled")
            return {"ok": True, "state": "idle", "file": ""}
        _freeze(st)
        st["discard"] = discard or state == "countdown"
        st["stopping"] = True
        st["state"] = "finalizing"
        if st.get("wake"):
            st["wake"].set()
        return {"ok": True, "state": "finalizing",
                "file": "" if st["discard"] else st["out_path"]}


def _default_records_dir() -> str:
    """默认保存目录 = 数据目录 records/。storage 未绑定时才走 env/~ 兜底。"""
    if _storage is not None:
        try:
            return os.path.join(os.path.dirname(_storage.path), "records")
        except Exception as e:
            log.warning("从 storage 推导 records 目录失败（回落兜底位置）：%s", e)
    return os.path.join(
        os.environ.get("VIGIL_DATA_DIR", os.path.join(os.path.expanduser("~"), ".vigil")),
        "records")


def hotkey_cfg() -> dict:
    """热键启动参数 = 设置里的 record 域（含保存目录）+ 页面上次的临时覆盖。"""
    from ..settings_contract import record_view
    base = record_view(_storage.get_setting("record", {})) if _storage is not None else {}
    cfg = {
        "mode": base.get("mode") or "screen",
        "dark": bool(_storage and (_storage.get_setting("app", {}) or {}).get("theme") == "dark"),
        "monitor": base.get("monitor"),
        "window_hwnd": base.get("window_hwnd") or 0,
        "fps": base.get("fps") or 30,
        "delay": base.get("delay") or 0,
        "zoom_percent": base.get("zoom_percent", 0),
        "limit_sec": base.get("limit_sec", 0),
        "mic": bool(base.get("mic")),
        "mic_device": base.get("mic_device") or "",
        "speaker": bool(base.get("speaker")),
        "show_cursor": base.get("show_cursor", True),
        "show_click": base.get("show_click", True),
        "show_keys": base.get("show_keys", True),
        "engine": base.get("engine") or "auto",
        "encoder": base.get("encoder") or "auto",
        "quality": base.get("quality") or "balanced",
        "max_mbps": base.get("max_mbps", 0),
        "segment_sec": base.get("segment_sec", cap.DEFAULT_SEGMENT_SEC),
        "output_dir": base.get("output_dir") or _default_records_dir(),
    }
    # 仅模式和所选目标属于页面临时状态，声音、时长等设置可能已再次更改。
    cfg.update({k: v for k, v in _last_cfg.items()
                if k in ("mode", "monitor", "window_hwnd")})
    if cfg.get("mode") == "region":
        cfg.pop("region", None)   # 热键触发时重新框选
    return cfg


class RecordHotkey:
    """热键适配器：开始（设置里的参数，区域模式弹框选）/ 再按停止。"""

    def show(self):
        if _st["state"] == "idle":
            cfg = hotkey_cfg()
            from ..tools import video_tools
            try:
                ffmpeg = video_tools.find_ffmpeg()
            except Exception as e:
                log.warning("录制热键：FFmpeg 未就绪 %s", e)
                return
            try:
                start_record(cfg, ffmpeg)
            except RecordError as e:
                log.warning("录制热键：%s", e.message)
        else:
            # 录制中 = 停止并保存；倒计时/框选 = 放弃启动（否则会残留 WAV）
            stop_record()


_last_cfg: dict = {}


def remember_last_cfg(cfg: dict) -> None:
    """页面每次开始录制时同步一份，热键直接复用。"""
    global _last_cfg
    _last_cfg = {k: v for k, v in (cfg or {}).items() if k != "region"}


# ============================ 录制 UI（唯一 Tk 线程） ============================
#
# 崩溃教训（tcl86t.dll abort，事件查看器实锤）：悬浮条/倒计时遮罩/操作注解层
# 曾各自开线程建独立 Tcl 解释器——Tk 对象被其它线程 GC 回收时触发
# Tcl_AsyncDelete → Tcl_Panic → 整个进程 abort。现在一次录制只起一个 UI
# 线程：一个 Tk root 挂遮罩窗体 + 悬浮条/注解层两个 Toplevel，全部 Tk 对象
# 只在此线程创建与销毁；worker/stop 只通过 cmd 队列指挥，绝不触碰 Tk。
