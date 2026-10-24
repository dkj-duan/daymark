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
from . import picker
from .capture import (_audio_wav_writer, build_ffmpeg_cmd, mic_devices,
                      speaker_available, _cleanup_temp_files, _ffmpeg_errlog_path,
                      _pipeline_for, _probe_duration_ms,
                      _remove_seg_dir, _validate_output)
from .overlay import _record_ui_thread
from .windows import (desktop_rect, monitors, window_rect, _dwm_frame_bounds,
                      _window_capture_size, _window_capture_thread)


_record_lock = threading.RLock()
_st: dict = {"state": "idle", "proc": None, "out_path": "", "started_at": 0,
             "abort": None, "ui_q": None, "ui_thread": None, "meta": {},
             "tmp_path": "", "errlog": None, "errlog_path": None,
             "last_check": None,
             # 长录制守护用：段目录、下一段序号、重启次数、是否收到停止请求
             "seg_dir": "", "seg_next": 0, "restarts": 0, "stopping": False,
             "pipeline": {}, "note": ""}
_storage = None


def bind_storage(storage) -> None:
    """api 装配时注入存储句柄（录制结束异步落历史）。"""
    global _storage
    _storage = storage


def status() -> dict:
    with _record_lock:
        st = _st["state"]
        out = {"state": st, "elapsed_ms": 0,
               "output": _st["out_path"] if st in ("recording", "finalizing") else "",
               "mode": (_st.get("meta") or {}).get("mode", ""),
               "check": _st.get("last_check"),
               # 采集链与守护状态：用户要能看见「现在用的是哪条链、断过没有」，
               # 不许出问题时只能靠猜
               "pipeline": _st.get("pipeline") or {},
               "segments": len(_st.get("seg_dir") and
                               cap.list_segments(_st["seg_dir"]) or []),
               "restarts": int(_st.get("restarts") or 0),
               "note": _st.get("note") or ""}
        if st == "countdown":
            out["countdown_left_ms"] = max(
                0, int((_st["countdown_until"] - time.time()) * 1000))
        elif st == "recording" and _st["started_at"]:
            out["elapsed_ms"] = int((time.time() - _st["started_at"]) * 1000)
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
    while os.path.exists(path):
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
        fps = int(cfg.get("fps") or 30)
        if str(cfg.get("mode") or "screen") != "window" and cap_mod._dda_map(ffmpeg):
            out = sorted(cap_mod._dda_map(ffmpeg))[0]
            src = cap_mod.ddagrab_stub(out)
        else:
            src = cap_mod.gdigrab_stub()
        cap_mod._pick_encoder(ffmpeg, src, prefer, fps, "balanced", block=True)
    except Exception:
        log.debug("开录前编码器预热失败（开录时按需探测兜底）", exc_info=True)


def start_record(cfg: dict, ffmpeg: str) -> dict:
    """开始录制。mode=region 且未带 region 时先弹框选遮罩（返回 selecting）。"""
    with _record_lock:
        if _st["state"] != "idle":
            raise RecordError("已有录制任务进行中", 409)
        if not ffmpeg:
            raise RecordError("未找到 FFmpeg：请到「视频处理」页一键安装")
        threading.Thread(target=_warm_encoder_for_start,
                         args=(ffmpeg, dict(cfg or {})),
                         name="vigil-enc-warm", daemon=True).start()
        fps = int(cfg.get("fps") or 30)
        if fps not in (15, 24, 25, 30, 60):
            fps = 30
        delay = max(0, min(30, int(cfg.get("delay") or 0)))
        mic = bool(cfg.get("mic"))
        mic_device = str(cfg.get("mic_device") or "").strip()
        if mic and not mic_device:
            devs = mic_devices(ffmpeg)
            if not devs:
                raise RecordError("未枚举到麦克风设备（dshow）")
            mic_device = devs[0]
        speaker = bool(cfg.get("speaker"))
        if speaker and not speaker_available():
            raise RecordError("扬声器采集组件未安装：录制页勾选「扬声器」会自动安装")
        window_hwnd = int(cfg.get("window_hwnd") or 0)
        if str(cfg.get("mode") or "") == "window":
            import ctypes
            if not window_hwnd or not ctypes.windll.user32.IsWindow(
                    ctypes.c_void_p(window_hwnd)):
                raise RecordError("目标窗口已关闭，请重新选择窗口")
        meta = {"mode": str(cfg.get("mode") or "screen"), "fps": fps,
                "delay": delay, "mic": mic, "mic_device": mic_device,
                "window_hwnd": window_hwnd,
                "speaker": speaker,
                "show_cursor": bool(cfg.get("show_cursor", True)),
                "show_click": bool(cfg.get("show_click", True)),
                "show_keys": bool(cfg.get("show_keys", True)),
                "engine": str(cfg.get("engine") or "auto"),
                "encoder": str(cfg.get("encoder") or "auto"),
                "quality": str(cfg.get("quality") or "balanced"),
                "segment_sec": int(cfg.get("segment_sec") or
                                   cap.DEFAULT_SEGMENT_SEC),
                "output_dir": str(cfg.get("output_dir") or "")}
        _st["meta"] = meta
        _st["ffmpeg"] = ffmpeg

        if meta["mode"] == "region" and not cfg.get("region"):
            # 先弹框选遮罩，确认后由 _pick_region_flow 继续
            _st["state"] = "selecting"
            _st["abort"] = threading.Event()
            threading.Thread(target=picker._pick_region_flow, name="vigil-record-pick",
                             daemon=True).start()
            return {"ok": True, "state": "selecting"}

        return _begin_countdown(_resolve_rect(cfg), delay)


# ============================ 区域框选（微信式亮区） ============================


def _seg_dir_of(out_path: str, segment_sec: int) -> str:
    return os.path.dirname(cap.segment_pattern(out_path, segment_sec))


def _launch_capture(ffmpeg: str, out_path: str, meta: dict, pipeline: dict,
                    seg_start: int, errlog) -> subprocess.Popen:
    """起一个采集进程；分段模式下从 seg_start 号接着写。"""
    cmd = build_ffmpeg_cmd(ffmpeg, out_path, src=pipeline["src"],
                           encoder=pipeline["encoder"],
                           quality=pipeline["quality"],
                           fps=int(meta.get("fps") or 30),
                           segment_sec=pipeline["segment_sec"],
                           start_number=seg_start)
    log.debug("采集命令：%s", subprocess.list2cmdline(cmd))
    return subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=errlog,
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
        name="vigil-rec-cap", daemon=True)
    st["cap_thread"].start()


def _disk_watch(out_path: str, meta: dict, pipeline: dict,
                stop_ev: threading.Event, low_ev: threading.Event) -> None:
    """磁盘守卫：剩余空间撑不到下一秒就提前收尾，别把成片写成半个坏文件。"""
    fps = int(meta.get("fps") or 30)
    while not stop_ev.wait(_DISK_CHECK_SEC):
        free = cap.free_bytes(out_path)
        sec = cap.seconds_until_full_disk(pipeline["src"], fps,
                                          pipeline["quality"], out_path)
        if free >= _MIN_FREE_BYTES and sec >= _MIN_FREE_SEC:
            continue
        log.warning("磁盘空间不足（剩余 %.1f MB，约够录 %.0f 秒），主动收尾",
                    free / 1048576, sec)
        low_ev.set()
        return


def _graceful_stop(proc, st) -> None:
    """优雅收尾：管道输入下 'q' 只是像素字节，要关 stdin；其余发 'q'。"""
    try:
        if st.get("video_pipe"):
            proc.stdin.close()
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
    """有没有可交付的内容：分段看段数，单文件看大小。"""
    if seg_sec:
        return bool(cap.list_segments(st.get("seg_dir") or ""))
    return os.path.exists(out_path) and os.path.getsize(out_path) > 1024


def _run_capture(ffmpeg: str, out_path: str, meta: dict, pipeline: dict,
                 errlog, st) -> tuple[float, int, str]:
    """采集主循环：跑完返回 (t0, 录制毫秒, 需要告诉用户的说明)。

    两条长录制保障都在这里：
    ① 进程意外退出（驱动抽风、DDA 被别的程序抢走、OOM）→ 自动重启接着录，
       段号往后排；重启上限内都不算失败，但说明会挂到状态上（不许静默变短）；
    ② 磁盘不足 → 守卫线程置标记，这里主动收尾保已有内容。"""
    t0 = time.time()
    st["started_at"] = t0
    restarts = 0
    note = ""
    stop_ev = threading.Event()
    low_ev = threading.Event()
    guard = threading.Thread(target=_disk_watch,
                             args=(out_path, meta, pipeline, stop_ev, low_ev),
                             name="vigil-record-disk", daemon=True)
    guard.start()
    proc = st["proc"]
    try:
        while True:
            code = proc.wait()
            if st.get("stopping") or st.get("discard"):
                break
            if low_ev.is_set():
                note = "磁盘空间不足，已提前收尾保存"
                break
            if restarts >= _MAX_RESTARTS:
                note = f"采集进程反复退出（已重试 {restarts} 次），已保存此前内容"
                log.error("采集进程反复退出，停止重试：退出码 %s", code)
                break
            restarts += 1
            st["restarts"] = restarts
            # 当场就把话挂到状态上：用户正在录，"刚才断过一次"不能等收尾才说
            note = f"采集中断过 {restarts} 次，已自动续录"
            st["note"] = note
            log.warning("采集进程意外退出（码 %s），第 %d 次自动续录", code, restarts)
            seg_start = len(cap.list_segments(st.get("seg_dir") or ""))
            try:
                proc = _launch_capture(ffmpeg, out_path, meta, pipeline,
                                       seg_start, errlog)
                st["proc"] = proc
                _start_cap_thread(pipeline, meta, proc, st)
            except OSError:
                log.exception("采集进程重启失败，按已录内容收尾")
                break
    finally:
        stop_ev.set()
    duration = int((time.time() - t0) * 1000)
    return t0, duration, note


def _collect_wavs(st, t0: float, vdur: float) -> list[dict]:
    """量出各路 WAV 的开头偏移与漂移倍率（收尾对齐用）。"""
    import wave as _wave
    out: list[dict] = []
    for spec in st.get("wav_specs") or []:
        path = spec["path"]
        if not (os.path.exists(path) and os.path.getsize(path) > 44):
            log.warning("音轨缺失或为空，成片将不带这一路：%s", path)
            continue
        first_ts = spec.get("first_ts") or (t0 - 0.001)
        offset = round(max(0.0, t0 - first_ts), 3)     # >0：音频比视频早开始
        try:
            with _wave.open(path, "rb") as w:
                wdur = w.getnframes() / max(1, w.getframerate())
        except Exception:
            log.warning("WAV 头读不了，跳过漂移校正：%s", path, exc_info=True)
            wdur = 0.0
        tempo = 1.0
        content = wdur - offset
        if content > 0.5 and vdur > 0.5:
            tempo = max(0.25, min(4.0, content / max(0.1, vdur)))
        out.append({"path": path, "offset": offset, "tempo": tempo})
    return out


def _finalize_record(ffmpeg: str, out_path: str, st, meta: dict, t0: float,
                     duration: int, pipeline: dict) -> bool:
    """段文件 + WAV → 成品：**视频流 copy，不重编码**，一小时的录像也是秒级。

    点击高亮/按键气泡改到录制过程中实时画在注解层上（见 _record_ui_thread），
    以前收尾 overlay 要整条重编码，长录像等几分钟——那条路已经删了。"""
    seg_sec = int(pipeline.get("segment_sec") or 0)
    segments: list[str] = []
    dropped: list[str] = []
    if seg_sec:
        # 逐段探一次时长：被 kill 的那一段往往连 fragment 头都没写完，
        # 留着它 concat 会整体失败（实测），必须当场挑出去
        for seg in cap.list_segments(st.get("seg_dir") or _seg_dir_of(out_path, seg_sec)):
            dur_ms = _probe_duration_ms(ffmpeg, seg)
            if dur_ms > 100:
                segments.append(seg)
            else:
                dropped.append(seg)
    for spec in st.get("wav_specs") or []:
        try:
            spec["thread"].join(3)      # WAV 关掉才有正确头
        except Exception:
            log.warning("音频线程未在 3 秒内退出，继续收尾", exc_info=True)
    cap_thread = st.get("cap_thread")
    if cap_thread is not None:
        if st.get("cap_stop"):
            st["cap_stop"].set()
        cap_thread.join(2)
    if dropped:
        log.warning("中断导致 %d 段不可用（已跳过）：%s",
                    len(dropped), [os.path.basename(p) for p in dropped])
        with _record_lock:
            st["note"] = (f"中断丢了 {len(dropped)} 段（约 "
                          f"{len(dropped) * int(seg_sec)} 秒内），其余已保存")
    # 视频总时长：分段就逐段累加（也是漂移校正的分母），单文件直接探
    if segments:
        vdur = sum(_probe_duration_ms(ffmpeg, s) for s in segments) / 1000.0
    else:
        vdur = _probe_duration_ms(ffmpeg, out_path) / 1000.0
    wavs = _collect_wavs(st, t0, vdur)
    tmp_out = out_path + ".mux"
    if segments:
        list_path = os.path.join(st.get("seg_dir") or os.path.dirname(out_path),
                                 "concat.txt")
        with open(list_path, "w", encoding="utf-8") as fh:
            fh.write(cap.concat_list_text(segments))
        cmd = cap.build_finalize_cmd(ffmpeg, list_path, tmp_out, wavs,
                                     duration_sec=vdur)
    else:
        cmd = cap.build_finalize_cmd(ffmpeg, out_path, tmp_out, wavs,
                                     concat=False, duration_sec=vdur)
    log.info("收尾合成：%d 段 / %d 路音频，视频流 copy（不重编码）",
             len(segments) or 1, len(wavs))
    rem = subprocess.run(cmd, capture_output=True, timeout=600,
                         creationflags=0x08000000 if os.name == "nt" else 0)
    if rem.returncode == 0 and os.path.exists(tmp_out):
        os.replace(tmp_out, out_path)
        for wv in wavs:
            try:
                os.remove(wv["path"])
            except OSError:
                log.warning("临时 WAV 清理失败：%s", wv["path"], exc_info=True)
        _remove_seg_dir(st.get("seg_dir") or "")
        return True
    log.warning("收尾合成失败（%s）：%s", rem.returncode,
                (rem.stderr or b"").decode("gbk", "replace")[:300])
    if segments:
        # 合成失败也不能丢内容：挑**最大**那段直接当成品交还给用户
        # （丢帧/重启后段大小差很多，第一段往往不是最长的那段）
        biggest = max(segments, key=lambda p: os.path.getsize(p))
        try:
            os.replace(biggest, out_path)
            _remove_seg_dir(st.get("seg_dir") or "")
            with _record_lock:
                st["note"] = "分段合并失败，已保留其中最长的一段"
            return True
        except OSError:
            log.exception("段文件转存成品失败：%s", biggest)
    return False


def _begin_countdown(rect: tuple[int, int, int, int], delay: int) -> dict:
    """持锁调用。起唯一 UI 线程（倒计时遮罩 + 悬浮条 + 操作注解层共用一个
    Tcl 解释器），到点拉起 ffmpeg。"""
    meta = _st["meta"]
    out_path = _output_path(meta.get("output_dir"))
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
        spec = {"kind": kind, "first_ts": None}
        spec["path"] = os.path.join(os.path.dirname(out_path),
                                    f"daymark-rec-audio-{kind}.wav")
        spec["ready"] = threading.Event()
        spec["thread"] = threading.Thread(target=_audio_wav_writer,
                                          args=(spec, abort),
                                          name=f"vigil-record-audio-{kind}",
                                          daemon=True)
        wav_specs.append(spec)
    for spec in wav_specs:
        spec["thread"].start()
    for spec in wav_specs:
        spec["ready"].wait(3)   # 预热等待（init 慢也不阻塞视频启动）
    _st["wav_specs"] = wav_specs

    def worker():
        st = _st
        try:
            # 倒计时（可被取消打断）；UI 线程按 deadline 走字
            while time.time() < deadline:
                if abort.is_set():
                    break
                time.sleep(0.1)
            if abort.is_set():
                _cleanup_temp_files(out_path, st.get("wav_specs"),
                                    st.get("errlog_path"))
                with _record_lock:
                    st["state"] = "idle"
                cmd_q.put({"cmd": "close"})
                return
            # 先收全屏遮罩再起采集，避免录进去一两帧遮罩
            cmd_q.put({"cmd": "hide-mask"})
            if delay > 0:
                time.sleep(0.35)
                if abort.is_set():
                    _cleanup_temp_files(out_path, st.get("wav_specs"),
                                        st.get("errlog_path"))
                    with _record_lock:
                        st["state"] = "idle"
                    cmd_q.put({"cmd": "close"})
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
            seg_sec = int(pipeline["segment_sec"] or 0)
            with _record_lock:
                st["pipeline"] = pipeline["info"]
                st["seg_dir"] = _seg_dir_of(out_path, seg_sec) if seg_sec else ""
                st["seg_next"] = 0
                st["restarts"] = 0
                st["note"] = ""
                st["stopping"] = False
            if seg_sec:
                os.makedirs(st["seg_dir"], exist_ok=True)
            errlog_path = _ffmpeg_errlog_path(out_path)
            errlog = open(errlog_path, "w", encoding="utf-8")
            auds = [s2 for s2 in st.get("wav_specs") or [] if s2["ready"].is_set()]
            log.info("开始录制：%dx%d @%d,%d → %s（音频 %s 路，采集链 %s）",
                     w, h, x, y, out_path, len(auds), pipeline["info"])
            proc = _launch_capture(ffmpeg, out_path, meta, pipeline, 0, errlog)
            with _record_lock:
                st["proc"] = proc
                st["errlog"] = errlog
                st["errlog_path"] = errlog_path
                st["state"] = "recording"
                _start_cap_thread(pipeline, meta, proc, st)
            # UI：撤遮罩、条转计时，并按设置叠操作注解层（同一解释器）
            cmd_q.put({"cmd": "recording", "meta": meta,
                       "rect": (x, y, w, h), "origin": video_origin})
            t0, duration, note = _run_capture(ffmpeg, out_path, meta, pipeline,
                                              errlog, st)
            with _record_lock:
                st["note"] = note
            # stop_record 会与这里并发清状态：时长/落库判断只用本地值，
            # started_at 被清零不能当"没录过"
            discard = bool(st.get("discard"))
            ok = _content_ready(out_path, st, seg_sec)
            log.info("收尾：内容就绪=%s discard=%s", ok, discard)
            if ok and not discard:
                ok = _finalize_record(ffmpeg, out_path, st, meta, t0, duration,
                                      pipeline)
            elif discard:
                errlog = st.get("errlog")
                if errlog:
                    try:
                        errlog.close()
                    except Exception as e:
                        log.debug("关闭 ffmpeg errlog 失败（忽略）：%s", e)
                    st["errlog"] = None
                _cleanup_temp_files(out_path, st.get("wav_specs"),
                                    st.get("errlog_path"))
                st["errlog_path"] = None
            log.info("收尾完成：ok=%s", ok)
            errlog = st.get("errlog")
            if errlog:
                try:
                    errlog.close()
                except Exception as e:
                    log.debug("关闭 ffmpeg errlog 失败（忽略）：%s", e)
                st["errlog"] = None
            with _record_lock:
                st["state"], st["proc"] = "idle", None
                st["started_at"] = 0
            # 成功保存 → 立刻自动打开所在目录（不等产物校验：校验要解码
            # 整条片子，长录像会拖十几秒，目录早开早见文件）
            if ok and not discard:
                reveal_in_explorer(out_path)
            # 产物校验：视频帧数/音轨——有声音没画面的事故必须当场暴露
            check = None
            if ok and not discard:
                check = _validate_output(ffmpeg, out_path)
                if check.get("ok"):
                    log.info("录制校验通过：%s（%d 帧）",
                             out_path, check.get("video_frames", 0))
                    # 成功则不留 ffmpeg 日志（在 logs/，也不污染录像目录）
                    elp = st.get("errlog_path")
                    if elp and os.path.exists(elp):
                        try:
                            os.remove(elp)
                        except OSError:
                            pass
                    st["errlog_path"] = None
                else:
                    log.warning("录制产物异常：%s（stderr 日志 %s）",
                                check, st.get("errlog_path"))
                with _record_lock:
                    st["last_check"] = check
            cmd_q.put({"cmd": "close"})
            if ok and not discard:
                if _storage is not None:
                    try:
                        _storage.add_capture(
                            os.path.basename(out_path), out_path,
                            os.path.getsize(out_path), duration,
                            (st["meta"] or {}).get("mode") or "screen")
                    except Exception:
                        log.exception("录制历史落库失败")
                    log.info("录制完成：%s（%s）", out_path, f"{duration/1000:.1f}s")
        except Exception:
            log.exception("录制线程异常")
            with _record_lock:
                st["state"] = "idle"
            cmd_q.put({"cmd": "close"})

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
    """停止/取消。recording 状态：向 stdin 发 'q' 让 ffmpeg 优雅收尾写 mp4
    尾帧——纯视频管线（音频已分离为 WAV）下 'q' 可靠；失效再 kill 兜底。

    discard 语义：countdown/selecting 阶段 = 放弃启动；recording 阶段 =
    丢弃已录内容（kill 进程并删文件）。"""
    with _record_lock:
        st = _st
        state = st["state"]
        if state == "idle":
            return {"ok": True, "state": "idle"}
        if state == "finalizing":
            # 混流收尾中，忽略再次停止，避免删掉半成品
            return {"ok": True, "state": "finalizing"}
        st["discard"] = discard
        if st.get("abort"):
            st["abort"].set()
        proc = st.get("proc")
        out_path = st.get("out_path") or ""
        if state == "recording" and proc is not None:
            # 先立 stopping 标记：worker 的重启守护靠它区分「用户停」与
            # 「进程抽风」，漏了就会在停止后又被拉起一段
            st["stopping"] = True
            if discard:
                try:
                    proc.kill()
                except Exception:
                    log.warning("丢弃时 kill 采集进程失败", exc_info=True)
            else:
                _graceful_stop(proc, st)
        st["proc"] = None
        if discard or state != "recording":
            st["state"] = "idle"
            st["started_at"] = 0
            if st.get("ui_q"):
                st["ui_q"].put({"cmd": "close"})
            # 取消/丢弃，或尚未真正开录（倒计时/框选）→ 清中间产物
            _cleanup_temp_files(out_path, st.get("wav_specs"),
                                st.get("errlog_path"))
            st["errlog_path"] = None
            log.info("录制%s", "已取消" if discard else "已放弃启动")
            return {"ok": True, "state": "idle", "file": ""}
        # 正在录制且保留：进入混流收尾，由 worker 完成后再 idle
        # （过早 idle 会让前端以为成品已就绪，音轨还没混上）
        st["state"] = "finalizing"
        if st.get("ui_q"):
            st["ui_q"].put({"cmd": "close"})
        log.info("录制已停止，正在混流收尾")
        return {"ok": True, "state": "finalizing", "file": out_path}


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
        "monitor": base.get("monitor"),
        "window_hwnd": base.get("window_hwnd") or 0,
        "fps": base.get("fps") or 30,
        "delay": base.get("delay") or 0,
        "mic": bool(base.get("mic")),
        "mic_device": base.get("mic_device") or "",
        "speaker": bool(base.get("speaker")),
        "show_cursor": base.get("show_cursor", True),
        "show_click": base.get("show_click", True),
        "show_keys": base.get("show_keys", True),
        "engine": base.get("engine") or "auto",
        "encoder": base.get("encoder") or "auto",
        "quality": base.get("quality") or "balanced",
        "segment_sec": base.get("segment_sec") or cap.DEFAULT_SEGMENT_SEC,
        "output_dir": base.get("output_dir") or _default_records_dir(),
    }
    cfg.update({k: v for k, v in _last_cfg.items() if v not in (None, "", 0)})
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
            stop_record(discard=_st["state"] != "recording")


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
