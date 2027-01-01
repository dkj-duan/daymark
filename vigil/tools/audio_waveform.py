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
import threading

from . import video_tools as video
from .media_preview_work import shared_preview


_RATE = 8000
_COLUMNS = 1200
_CACHE = OrderedDict()
_LOCK = threading.Lock()
_SLOTS = threading.BoundedSemaphore(2)
log = logging.getLogger(__name__)


def waveform(path, root=None):
    stat = os.stat(path)
    key = (path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    cache_file = None
    if root:
        version = hashlib.sha256(json.dumps(["wave-v1", _RATE, _COLUMNS, *key]).encode()).hexdigest()
        cache_file = Path(root) / version / "peaks.json"
    return shared_preview(("audio-wave", root, key), lambda: _cached_waveform(path, (root, key), cache_file))


def _cached_waveform(path, key, cache_file):
    with _LOCK:
        hit = _CACHE.get(key)
        if hit is not None:
            _CACHE.move_to_end(key)
            return hit
    if cache_file is not None:
        try:
            if cache_file.is_file():
                result = json.loads(cache_file.read_text(encoding="utf-8"))
                os.utime(cache_file.parent, None)
                return result
        except (OSError, ValueError):
            log.debug("读取磁盘波形缓存失败 %s", cache_file, exc_info=True)
    if not _SLOTS.acquire(timeout=5):
        raise video.VideoToolsError(503, "波形生成繁忙，请稍后重试")
    try:
        with _LOCK:
            hit = _CACHE.get(key)
            if hit is not None:
                _CACHE.move_to_end(key)
                return hit
        result = _compute(path)
        if cache_file is not None:
            try:
                cache_file.parent.mkdir(parents=True, exist_ok=True)
                part = cache_file.with_suffix(".part")
                part.write_text(json.dumps(result, separators=(",", ":")), encoding="utf-8")
                os.replace(part, cache_file)
            except OSError:
                log.debug("写入磁盘波形缓存失败 %s", cache_file, exc_info=True)
        with _LOCK:
            _CACHE[key] = result
            if len(_CACHE) > 64:
                _CACHE.popitem(last=False)
        return result
    finally:
        _SLOTS.release()


def _compute(path):
    ffmpeg = video.require_ffmpeg()
    meta = video.ffprobe_meta(path)
    duration = meta.get("duration") or 0
    if duration <= 0 or not math.isfinite(duration):
        raise video.VideoToolsError(422, "无法读取音频时长")
    frames_per_column = max(1, math.ceil(duration * _RATE / _COLUMNS))
    peaks = []
    cmd = [ffmpeg, "-nostdin", "-v", "error", "-protocol_whitelist", "file,pipe",
           "-i", path, "-map", "0:a:0", "-vn", "-ac", "2", "-ar", str(_RATE),
           "-f", "s16le", "pipe:1"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          **video._child_kwargs()) as process:
        deadline = threading.Timer(30, process.kill)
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
                if len(peaks) >= 2 * _COLUMNS:
                    process.stdout.close()
                    if process.poll() is None:
                        process.kill()
                    process.wait()
                    return {"duration": duration, "peaks": peaks[:2 * _COLUMNS]}
            if count:
                peaks.extend((round(lo / 32768, 4), round(hi / 32768, 4)))
            if process.wait() or not peaks:
                raise video.VideoToolsError(422, "无法生成波形或音频解码超时")
            wanted = min(_COLUMNS, math.ceil(duration * _RATE / frames_per_column)) * 2
            peaks.extend([0] * max(0, wanted - len(peaks)))
            return {"duration": duration, "peaks": peaks}
        finally:
            deadline.cancel()
            if process.poll() is None:
                process.kill()
