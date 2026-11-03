"""剪辑页胶片条：抽帧时间点 / 命令拼装 / 真实抽帧（有 ffmpeg 才跑）。

改这段的原因：以前在前端另开一个 <video> 对文件 seek 十几次，大视频
等于让 WebView 反复解码整段，渲染线程被按住。现在解码交给 ffmpeg。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest

from vigil.tools import video_tools


class FrameTimestampsTest(unittest.TestCase):
    def test_midpoints_and_count(self):
        ts = video_tools.frame_timestamps(120, 4)
        self.assertEqual(len(ts), 4)
        self.assertAlmostEqual(ts[0], 15.0, places=2)
        self.assertAlmostEqual(ts[-1], 105.0, places=2)

    def test_bad_duration_is_empty(self):
        self.assertEqual(video_tools.frame_timestamps(0, 8), [])
        self.assertEqual(video_tools.frame_timestamps(None, 8), [])
        self.assertEqual(video_tools.frame_timestamps("abc", 8), [])

    def test_count_is_clamped(self):
        self.assertEqual(len(video_tools.frame_timestamps(60, 999)), 24)
        self.assertEqual(len(video_tools.frame_timestamps(60, 0)), 1)


class FrameArgsTest(unittest.TestCase):
    def test_input_seek_before_i(self):
        """-ss 必须在 -i 之前（输入定位），否则大文件会从头解码到目标位置。"""
        args = video_tools.build_frame_args("ffmpeg", "a.mp4", 12.5, 96)
        self.assertLess(args.index("-ss"), args.index("-i"))
        self.assertIn("scale=96:-2", args)
        self.assertEqual(args[args.index("-frames:v") + 1], "1")

    def test_width_clamped(self):
        args = video_tools.build_frame_args("ffmpeg", "a.mp4", 1, 5)
        self.assertIn("scale=32:-2", args)
        args = video_tools.build_frame_args("ffmpeg", "a.mp4", 1, 9999)
        self.assertIn("scale=480:-2", args)


@unittest.skipUnless(video_tools.find_ffmpeg(), "环境没有 ffmpeg")
class ExtractFramesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="vigil-frames-")
        cls.clip = os.path.join(cls.tmp, "clip.mp4")
        ffmpeg = video_tools.find_ffmpeg()
        subprocess.run(
            [ffmpeg, "-v", "error", "-y",
             "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
             "-pix_fmt", "yuv420p", cls.clip],
            capture_output=True, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_extracts_expected_count(self):
        frames = video_tools.extract_frames(self.clip, count=4, width=64)
        self.assertEqual(len(frames), 4)
        for f in frames:
            self.assertTrue(f["url"].startswith("data:image/jpeg;base64,"))
            self.assertGreater(len(f["url"]), 200)      # 真有一张图
        ts = [f["t"] for f in frames]
        self.assertEqual(ts, sorted(ts))

    def test_missing_file_returns_empty(self):
        frames = video_tools.extract_frames(
            os.path.join(self.tmp, "nope.mp4"), count=2)
        self.assertEqual(frames, [])


if __name__ == "__main__":
    unittest.main()
