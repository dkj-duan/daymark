"""Small waveform envelopes for range-streamed audio playback."""
from array import array
from collections import OrderedDict
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading

from . import media_scratch
from . import video_tools as video
from .media_preview_work import shared_preview


_RATE = 8000
_COLUMNS = 1200
_MAX_COLUMNS = 6000
_CACHE = OrderedDict()
_LOCK = threading.Lock()
_SLOTS = threading.BoundedSemaphore(2)
log = logging.getLogger(__name__)


def _remember(key, result):
    with _LOCK:
        _CACHE[key] = result
        _CACHE.move_to_end(key)
        if len(_CACHE) > 64:
            _CACHE.popitem(last=False)


def _column_count(duration):
    return min(_MAX_COLUMNS, max(_COLUMNS, int(duration * 4)))


def waveform(path, root=None):
    stat = os.stat(path)
    key = (path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    version = None
    if root:
        version = hashlib.sha256(json.dumps(["wave-v2", _RATE, _COLUMNS, _MAX_COLUMNS, *key]).encode()).hexdigest()
    return shared_preview(("audio-wave", root, key), lambda: _cached_waveform(path, (root, key), root, version))


def _cached_waveform(path, key, root, version):
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit
    if root is not None and version is not None:
        disk_hit = media_scratch.read_wave_cache(root, version)
        if disk_hit is not None:
            _remember(key, disk_hit)
            return disk_hit
    if not _SLOTS.acquire(timeout=5):
        raise video.VideoToolsError(503, "波形生成繁忙，请稍后重试")
    try:
        with _LOCK:
            hit = _CACHE.get(key)
            if hit is not None:
                _CACHE.move_to_end(key)
                return hit
        result = _compute(path)
        if root is not None and version is not None:
            media_scratch.write_wave_cache(root, version, result)
        _remember(key, result)
        return result
    finally:
        _SLOTS.release()


def _compute(path):
    ffmpeg = video.require_ffmpeg()
    meta = video.ffprobe_meta(path)
    duration = meta.get("duration") or 0
    if duration <= 0 or not math.isfinite(duration):
        raise video.VideoToolsError(422, "无法读取音频时长")
    columns = _column_count(duration)
    frames_per_column = max(1, math.ceil(duration * _RATE / columns))
    timeout = max(30, min(180, int(duration * 0.05) + 30))
    peaks = []
    cmd = [ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
           "-i", path, "-map", "0:a:0", "-vn", "-ac", "2", "-ar", str(_RATE),
           "-f", "s16le", "pipe:1"]
    timed_out = False
    with tempfile.TemporaryFile() as err_file:
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err_file,
                              **video._child_kwargs()) as process:
            def kill_on_timeout():
                nonlocal timed_out
                timed_out = True
                process.kill()

            deadline = threading.Timer(timeout, kill_on_timeout)
            deadline.daemon = True
            deadline.start()
            try:
                count, lo, hi = 0, 0, 0
                while data := process.stdout.read(min(64 * 1024, max(4, frames_per_column * 4))):
                    samples = array("h")
                    samples.frombytes(data[:len(data) // 4 * 4])
                    if sys.byteorder != "little":
                        samples.byteswap()
                    offset = 0
                    while offset < len(samples):
                        end = min(len(samples), offset + (frames_per_column - count) * 2)
                        window = samples[offset:end]
                        lo, hi = min(lo, min(window)), max(hi, max(window))
                        count += len(window) // 2
                        offset = end
                        if count == frames_per_column:
                            peaks.extend((round(lo / 32768, 4), round(hi / 32768, 4)))
                            count, lo, hi = 0, 0, 0
                    if len(peaks) >= 2 * columns:
                        process.stdout.close()
                        if process.poll() is None:
                            process.kill()
                        process.wait()
                        return {"duration": duration, "peaks": peaks[:2 * columns]}
                if count:
                    peaks.extend((round(lo / 32768, 4), round(hi / 32768, 4)))
                rc = process.wait()
                if rc or not peaks:
                    err_file.seek(0)
                    err_text = err_file.read(1024).decode("utf-8", errors="replace").strip()
                    if err_text:
                        log.warning("生成波形失败 %s (rc=%s): %s", path, rc, err_text)
                    msg = "音频波形解码超时，请稍后重试" if timed_out else "无法生成波形或音频不含音轨"
                    raise video.VideoToolsError(422, msg)
                wanted = min(columns, math.ceil(duration * _RATE / frames_per_column)) * 2
                peaks.extend([0] * max(0, wanted - len(peaks)))
                return {"duration": duration, "peaks": peaks}
            finally:
                deadline.cancel()
                if process.poll() is None:
                    process.kill()
