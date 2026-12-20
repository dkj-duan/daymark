"""录前检查、短音频样本与成片裁剪。检查只用合成帧，不提前采集桌面。"""
from __future__ import annotations

import base64
import io
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
from pathlib import Path

from ..tools import record_capture as cap, video_tools
from ..settings_contract import RECORD_FRAME_RATES, record_fps, record_max_mbps
from . import capture
from ._base import _MIN_FREE_BYTES, _MIN_FREE_SEC, RecordError


def size_estimate(cfg):
    """按持续使用目标码率估算成片大小。音频最终混为一条 AAC 音轨。"""
    width = max(32, min(16384, int(cfg.get("width") or 1920)))
    height = max(32, min(16384, int(cfg.get("height") or 1080)))
    fps = record_fps(cfg.get("fps"))
    quality = str(cfg.get("quality") or "balanced")
    limit = cap.video_limit(width, height, fps, quality, str(cfg.get("encoder") or "auto"),
                            record_max_mbps(cfg.get("max_mbps")))
    video = limit or cap.estimate_bitrate(cap.pipe_source(width, height), fps, quality)
    audio = 192000 if cfg.get("speaker") or cfg.get("mic") else 0
    return {"width": width, "height": height, "max_bps": limit,
            "video_bps": video, "bytes_per_minute": (video + audio) * 60 // 8}


def _high_fps_check(ffmpeg, encoder, width, height, fps, quality, max_bps):
    """用动态测试图短测编码吞吐，不采集用户桌面。"""
    frames = min(fps, 180)
    args = [ffmpeg, "-hide_banner", "-nostats", "-benchmark", "-f", "lavfi",
            "-i", f"testsrc2=size={width & ~1}x{height & ~1}:rate={fps}",
            "-frames:v", str(frames), *cap.encoder_args(encoder, quality, fps, max_bps=max_bps),
            "-f", "null", "-"]
    code, _, log = cap._run(args)
    timing = re.search(r"\brtime=(\d+(?:\.\d+)?)s", log)
    seconds = float(timing[1]) if timing else 0
    if code or seconds <= 0:
        return False, "未能测得编码速度，建议先短录确认"
    speed = frames / seconds
    detail = f"动态测试图约 {speed:.0f} fps，目标 {fps} fps"
    # 测试不含采集、游戏渲染和写盘，为实际运行预留约 20% 余量。
    if speed < fps * 1.2:
        safe = max((f for f in RECORD_FRAME_RATES if f * 1.2 <= speed), default=0)
        suggestion = f"建议试用 {safe} fps" if safe else "建议缩小录制区域"
        return False, detail + "，编码余量不足，" + suggestion
    return True, detail


def preflight(cfg, ffmpeg, directory):
    checks = []

    def report(name, ok, detail):
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    fps = record_fps(cfg.get("fps"))
    quality = str(cfg.get("quality") or "balanced")
    budget = size_estimate(cfg)
    width, height = budget["width"], budget["height"]
    max_bps = budget["max_bps"]
    try:
        os.makedirs(directory, exist_ok=True)
        with tempfile.TemporaryFile(dir=directory):
            free = shutil.disk_usage(directory).free
        # 原素材和导出文件共用目标盘，额外估算两路 PCM 的占用。
        audio = sum(bool(cfg.get(k)) for k in ("mic", "speaker"))
        per_sec = budget["video_bps"] / 4 + audio * 192000
        remaining = int(max(0, free - _MIN_FREE_BYTES) / per_sec)
        wanted = max(_MIN_FREE_SEC, min(86400, int(cfg.get("limit_sec") or 0)))
        report("保存目录", remaining >= wanted,
               f"可写 · 剩余 {free / 2**30:.1f} GB · 预计可录 {remaining // 60} 分钟"
               + ("，建议更换目录" if remaining < wanted else ""))
    except OSError:
        report("保存目录", False, "无法写入，请检查路径和权限")

    if not ffmpeg:
        report("编码器", False, "请先安装 FFmpeg")
    else:
        prefer = str(cfg.get("encoder") or "auto")
        candidates = cap.encoder_candidates(prefer)
        for encoder in candidates:
            args = [ffmpeg, "-hide_banner", "-loglevel", "error", "-f", "lavfi",
                    "-i", f"color=size={width & ~1}x{height & ~1}:rate={fps}",
                    "-frames:v", "2", *cap.encoder_args(encoder, quality, fps, max_bps=max_bps),
                    "-f", "null", "-"]
            if cap._run(args)[0] == 0:
                fallback = prefer != "auto" and encoder != candidates[0]
                report("编码器", not fallback, ("所选编码不可用，可回退到 " if fallback else "")
                       + f"{encoder} · {width & ~1} × {height & ~1} · {fps} fps 编码初始化通过")
                if fps > 60:
                    report("编码速度", *_high_fps_check(ffmpeg, encoder, width, height, fps, quality, max_bps))
                break
        else:
            report("编码器", False, "编码测试失败，请切换为自动或 x264")
    if cfg.get("mic"):
        devices = capture.mic_devices(ffmpeg)
        dev = cfg.get("mic_device") or next(iter(devices), "")
        report("麦克风", dev in devices, dev if dev in devices else "未找到所选设备")
    if cfg.get("speaker"):
        info = capture.speaker_loopback()
        report("扬声器", info, f"{info[0]} Hz · {info[1]} 声道" if info else "无法采集系统声音")
    return checks


def audio_sample(kind, device, seconds=3):
    """只在用户点击试录后运行。使用正式录制同一设备与 PCM 路径。"""
    if kind not in ("speaker", "mic"):
        raise RecordError("请选择麦克风或扬声器")
    if kind == "mic" and not device:
        devices = capture.mic_devices("")
        if not devices:
            raise RecordError("未找到可用的麦克风")
        device = devices[0]
    buffer = io.BytesIO()
    stop = threading.Event()
    spec = dict(kind=kind, device=device, take=None, ready=threading.Event(), path=buffer)
    worker = threading.Thread(target=capture._audio_wav_writer, args=(spec, stop),
                              name="vigil-audio-check", daemon=True)
    worker.start()
    try:
        if not spec["ready"].wait(6) or not worker.is_alive():
            raise RecordError("设备未就绪，请检查声音采集组件和设备权限")
        spec["take"] = time.monotonic()
        worker.join(seconds)
    finally:
        stop.set()
        worker.join(2)
    if worker.is_alive() or spec.get("interrupted") or buffer.tell() <= 44:
        raise RecordError("未收到声音数据，请检查设备是否被占用")
    return {"wav": base64.b64encode(buffer.getvalue()).decode("ascii"),
            "peak_db": spec.get("peak_db", -60)}


def trim_capture(storage, row, start, end, ffmpeg):
    """时间单位毫秒。仍由视频工具构建精确裁剪命令，成功校验后才将副本入库。"""
    src = Path(row["path"])
    if not src.is_file() or src.suffix.lower() != ".mp4":
        raise RecordError("找不到录制文件", 404)
    if type(start) is not int or type(end) is not int or not (
            0 <= start < end <= row["duration_ms"] and end - start >= 100):
        raise RecordError("请选择有效片段，时长至少 0.1 秒")
    dst = src.with_name(f"{src.stem}-clip-{uuid.uuid4().hex[:10]}.mp4")
    with tempfile.TemporaryDirectory(dir=src.parent, prefix=".trim-") as work:
        temp = str(Path(work) / "clip.mp4")
        args = video_tools.build_args("trim", {"start": start / 1000, "end": end / 1000},
                                      [str(src)], temp, ffmpeg)
        video_tools.run_ffmpeg(args)
        check = capture._validate_output(ffmpeg, temp)
        if not check["ok"] or abs(check["duration_ms"] - (end - start)) > 150:
            raise RecordError("裁剪结果校验失败，原片未修改")
        os.rename(temp, dst)
    return storage.add_capture(dst.name, str(dst), dst.stat().st_size,
                               check["duration_ms"], row.get("mode") or "screen")
