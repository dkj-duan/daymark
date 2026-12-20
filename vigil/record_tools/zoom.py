"""智能跟随。录制中只保留画框关键帧，收尾时才对有放大的录像做一次渲染。"""
from __future__ import annotations

import bisect
import importlib.util
import math
import os
import subprocess
import tempfile

from ..tools import record_capture as cap

FULL = (0.0, 0.0, 1.0)  # 左、上、宽高比例，均相对于原画
HOLD = 2.0


def available():
    return all(importlib.util.find_spec(m) is not None for m in ("cv2", "numpy"))


def _clip(x, lo, hi):
    return min(hi, max(lo, x))


class ZoomTrack:
    """一次连续采集对应一条轨道。暂停/重启后从全景开始。"""

    def __init__(self, number):
        self.number = number
        self.duration = 0.0
        self.frames = []
        self.view = FULL
        self._until = -1
        self._outside = None
        self._click = -10.0
        self._last = 0
        self._target = (0.5, 0.5)
        self._transition = (0, 1, 1, 1)

    def sample(self, t, percent, pos, clicked, held=False):
        """pos 为画面内归一化坐标。点击触发，移动续时，空闲或离开后平滑复位。"""
        dt = _clip(t - self._last, 0, 0.1)
        self._last = t
        x, y, size = self.view
        # 短暂擦过录制边界时保持构图。连续点击共用一个推近过程，避免双击抖动。
        if pos is not None:
            self._outside = None
        elif self._outside is None:
            self._outside = t
        if not percent or (self._outside is not None and t - self._outside >= 0.18):
            self._until = -1
        elif pos is not None and (clicked or t < self._until):
            dx, dy = pos[0] - self._target[0], pos[1] - self._target[1]
            distance = math.hypot(dx, dy) / size
            repeated = clicked and t - self._click < .45 and distance < .06
            if clicked:
                self._click = t
            if clicked or held or distance > .035:
                self._until = t + HOLD
            if not repeated and (clicked or distance > .035):
                self._target = pos
        goal = 100 / percent if percent and t < self._until else 1.0
        start, initial, end, span = self._transition
        if end != goal:
            start, initial, end, span = self._transition = (
                t, size, goal, 0.38 if goal < size else 0.52)
        u = _clip((t - start) / span, 0, 1)
        ease = u**3 * (10 + u * (6*u - 15))  # 首尾速度及加速度均为零
        new_size = initial + (end - initial) * ease
        if u == 1:
            new_size = end
        # 插值裁剪框的左上角而非直接跳到指针。相机接近边缘时沿画面边界滑动。
        def pan(origin, target):
            limit = 1 - new_size
            dest = _clip(target - new_size / 2, 0, limit)
            if size == 1:
                return dest
            prev = origin * limit / (1 - size)
            # 小范围操作缓慢跟随，快速跨区时加速追上指针。
            speed = min(21, 9 + abs(dest - prev) / new_size * 18)
            value = dest + (prev - dest) * math.exp(-dt * speed)
            return _clip(dest if abs(value - dest) < 1e-5 else value, 0, limit)

        view = (pan(x, self._target[0]), pan(y, self._target[1]), new_size)
        if view != self.view:
            # 长时间静止只保留起止点，避免两次点击间的全景被插值成慢推镜头。
            if not self.frames or t - self.frames[-1][0] > dt + 0.001:
                self.frames.append((max(0, t - dt), self.view))
            self.frames.append((t, view))
            self.view = view

    def at(self, t):
        i = bisect.bisect_right(self.frames, t, key=lambda f: f[0])
        if not i:
            return FULL
        t0, a = self.frames[i - 1]
        if i == len(self.frames):
            return a
        t1, b = self.frames[i]
        k = (t - t0) / (t1 - t0)
        return tuple(v + (w - v) * k for v, w in zip(a, b))


def _timeline(segments, tracks):
    """将每次采集的单调时钟映射到该次所有有效片段的实际时长。"""
    starts = [track.number for track in tracks]
    totals = [0.0] * len(tracks)
    parts = []
    for path, seconds in segments:
        i = bisect.bisect_right(starts, cap.segment_number(path)) - 1
        parts.append((path, seconds, i, totals[i]))
        totals[i] += seconds
    for path, seconds, i, offset in parts:
        track = tracks[i]
        yield path, seconds, track, offset, track.duration / totals[i]


def _render_frames(reader, fps, seconds):
    """高刷素材按显示时间还原为渲染管道需要的等间隔帧，最多缓存上一帧。"""
    import cv2

    previous = None
    emitted = 0
    while True:
        ok, frame = reader.read()
        if not ok:
            break
        if fps > 60:
            timestamp = reader.get(cv2.CAP_PROP_POS_MSEC)
            if previous is None:
                start = timestamp
            index = round((timestamp - start) * fps / 1000)
            if index < emitted or index > seconds * fps + 4:
                raise ValueError("高帧率分段时间戳异常")
            while emitted < index:
                yield previous
                emitted += 1
            previous = frame
            emitted += 1
        yield frame


def render(ffmpeg, segments, tracks, output, wavs, pipeline, fps, progress):
    """逐帧仿射缩放，边解码边送 FFmpeg，音频沿用普通录制的混音和漂移校正。"""
    import cv2
    import numpy as np

    total = sum(d for _, d in segments)
    proc = None
    written = 0
    with tempfile.TemporaryFile() as errors:
        try:
            for path, seconds, track, offset, rate in _timeline(segments, tracks):
                reader = cv2.VideoCapture(path, cv2.CAP_FFMPEG)
                count = 0
                try:
                    for frame in _render_frames(reader, fps, seconds):
                        h, w = frame.shape[:2]
                        if proc is None:
                            shape = frame.shape
                            cmd = cap.build_finalize_cmd(
                                ffmpeg, "pipe:0", output, wavs, duration_sec=total,
                                max_bps=pipeline.get("max_bps", 0),
                                raw_video=(w, h, fps, pipeline["encoder"], pipeline["quality"]))
                            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=errors,
                                                    stdout=subprocess.DEVNULL,
                                                    creationflags=0x08000000 if os.name == "nt" else 0)
                        if frame.shape != shape:
                            raise ValueError("录制分段尺寸发生变化")
                        x, y, size = track.at((offset + count / fps) * rate)
                        if size < 1:
                            transform = np.array([[size, 0, x * w], [0, size, y * h]], np.float32)
                            frame = cv2.warpAffine(frame, transform, (w, h),
                                                   flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                                                   borderMode=cv2.BORDER_REPLICATE)
                        proc.stdin.write(memoryview(frame).cast("B"))
                        count += 1
                        written += 1
                        progress(min(99, int(written * 100 / (total * fps))))
                finally:
                    reader.release()
                if not count or abs(count - seconds * fps) > max(4, fps * 0.25):
                    raise ValueError("解码帧数与录制时长不匹配")
            proc.stdin.close()
            if proc.wait(timeout=120):
                errors.seek(0)
                raise RuntimeError(errors.read(500).decode("utf8", "replace"))
        finally:
            if proc is not None:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                if not proc.stdin.closed:
                    proc.stdin.close()
