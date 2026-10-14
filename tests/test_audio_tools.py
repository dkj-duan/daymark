"""音频处理工具测试：滤镜链/参数校验（纯逻辑）+ 真 FFmpeg 端到端 + API 契约。

本机无 ffmpeg 时端到端用例 skip（与视频工具测试同口径）。
"""
import importlib.util
import os
import shutil
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import audio_tools as at  # noqa: E402
from vigil.api import Api, ApiError  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.storage import Storage  # noqa: E402
from vigil.tools.video_tools import VideoToolsError, find_ffmpeg  # noqa: E402

HAS_FFMPEG = find_ffmpeg() is not None


def _make_wav(path: str, seconds: float = 1.0) -> str:
    """用 ffmpeg 生成正弦波测试音频（440Hz，单声道 wav）。"""
    import subprocess
    ffmpeg = find_ffmpeg()
    subprocess.run(
        [ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}",
         "-ac", "2", "-ar", "44100", path],
        check=True, capture_output=True)
    return path


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.wav = os.path.join(self.tmp.name, "demo.wav")
        with open(self.wav, "wb") as f:
            f.write(b"\x00")

    def test_audio_only_allowlist(self):
        self.assertEqual(at.validate_srcs([self.wav]), [self.wav])
        with self.assertRaises(VideoToolsError):
            at.validate_srcs([self.wav.replace(".wav", ".mp4")])
        with self.assertRaises(VideoToolsError):
            at.validate_srcs([])
        # 去重：同一路径传两次只留一个（normcase 比对，Windows 大小写不敏感）
        self.assertEqual(len(at.validate_srcs([self.wav, self.wav])), 1)

    def test_min_files(self):
        with self.assertRaises(VideoToolsError):
            at.validate_srcs([self.wav], min_files=2)


class BuildArgsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.wav = os.path.join(self.tmp.name, "demo.wav")
        with open(self.wav, "wb") as f:
            f.write(b"\x00")

    def test_convert_codec_args(self):
        argv = at.build_args("convert", {"format": "mp3", "bitrate": "128k"},
                             [self.wav], "o.mp3", "ffmpeg")
        self.assertIn("-vn", argv)
        self.assertIn("libmp3lame", argv)
        self.assertIn("128k", argv)

    def test_fade_chain_and_empty_rejected(self):
        argv = at.build_args(
            "fade", {"fade_in": 2, "fade_out": 3, "gain": -6, "format": "wav"},
            [self.wav], "o.wav", "ffmpeg")
        af = argv[argv.index("-af") + 1]
        self.assertIn("afade=t=in:st=0:d=2.00", af)
        self.assertIn("afade=t=out:st=", af)
        self.assertIn("volume=-6.0dB", af)
        with self.assertRaises(VideoToolsError):
            at.build_args("fade", {"format": "wav"}, [self.wav], "o.wav", "ffmpeg")

    def test_eq_chain_and_validation(self):
        argv = at.build_args("eq", {"gains": [6, 0, 0, -3, 0, 4], "format": "mp3"},
                             [self.wav], "o.mp3", "ffmpeg")
        af = argv[argv.index("-af") + 1]
        self.assertIn("equalizer=f=60:t=q:w=1.0:g=6.0", af)
        self.assertIn("equalizer=f=1000:t=q:w=1.0:g=-3.0", af)
        self.assertEqual(af.count("equalizer="), 3)
        with self.assertRaises(VideoToolsError):   # 段数不对
            at.build_args("eq", {"gains": [1, 2, 3], "format": "mp3"},
                          [self.wav], "o.mp3", "ffmpeg")
        with self.assertRaises(VideoToolsError):   # 全 0 无需处理
            at.build_args("eq", {"gains": [0] * 6, "format": "mp3"},
                          [self.wav], "o.mp3", "ffmpeg")

    def test_denoise_chain(self):
        argv = at.build_args("denoise", {"strength": 30, "rumble": True, "format": "flac"},
                             [self.wav], "o.flac", "ffmpeg")
        af = argv[argv.index("-af") + 1]
        self.assertTrue(af.startswith("highpass=f=80,"))
        self.assertIn("afftdn=nr=30:tn=1", af)

    def test_edit_middle_cut_keeps_gain_and_eq(self):
        """回归：留中间剪切时音量/EQ 滤镜不能被丢掉（曾只在留两边分支挂 -af）。"""
        argv = at.build_args(
            "edit", {"keep": "middle", "start": 0.5, "end": 1.5, "gain": 6,
                     "gains": [0, 0, 4, 0, 0, 0], "format": "wav"},
            [self.wav], "o.wav", "ffmpeg")
        af = argv[argv.index("-af") + 1]
        self.assertIn("volume=6.0dB", af)
        self.assertIn("equalizer=f=400:t=q:w=1.0:g=4.0", af)

    def test_trim_range(self):
        argv = at.build_args("trim", {"mode": "range", "start": 1.5, "end": 4,
                                      "format": "mp3"},
                             [self.wav], "o.mp3", "ffmpeg")
        self.assertIn("-ss", argv)
        self.assertIn("-t", argv)
        with self.assertRaises(VideoToolsError):   # end <= start
            at.build_args("trim", {"mode": "range", "start": 3, "end": 3,
                                   "format": "mp3"},
                          [self.wav], "o.mp3", "ffmpeg")

    def test_trim_windows_split(self):
        wins = at._trim_windows({"mode": "split", "segment_by": "time",
                                 "segment_time": 2}, 5.0)
        self.assertEqual(len(wins), 3)   # 2+2+1
        wins = at._trim_windows({"mode": "split", "segment_by": "count",
                                 "segments": 4}, 8.0)
        self.assertEqual(len(wins), 4)

    def test_separate_modes(self):
        self.assertEqual(set(at._separate_filters("vocal")), {"vocal"})
        self.assertEqual(set(at._separate_filters("instrumental")), {"instrumental"})
        self.assertEqual(set(at._separate_filters("both")), {"vocal", "instrumental"})


@unittest.skipUnless(HAS_FFMPEG, "本机未安装 ffmpeg")
class EndToEndTest(unittest.TestCase):
    """真 FFmpeg 跑通：裁剪 / 合并 / 渐变 / 分离。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.wav_a = _make_wav(os.path.join(cls.tmp.name, "a.wav"), 2.0)
        cls.wav_b = _make_wav(os.path.join(cls.tmp.name, "b.wav"), 2.0)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _out(self):
        d = os.path.join(self.tmp.name, f"out-{id(self)}-{len(os.listdir(self.tmp.name))}")
        os.makedirs(d, exist_ok=True)
        return d

    def test_convert_and_trim(self):
        out = self._out()
        res = at.run("convert", {"format": "mp3", "bitrate": "128k"},
                     [self.wav_a], out)
        self.assertEqual(res["count"], 1)
        self.assertTrue(os.path.isfile(res["results"][0]["path"]))

        out = self._out()
        res = at.run("trim", {"mode": "range", "start": 0.5, "end": 1.5,
                              "format": "wav"}, [self.wav_a], out)
        meta_path = res["results"][0]["path"]
        from vigil.tools.video_tools import ffprobe_meta
        meta = ffprobe_meta(meta_path)
        self.assertAlmostEqual(float(meta["duration"]), 1.0, delta=0.15)

    def test_merge(self):
        out = self._out()
        res = at.run("merge", {"format": "wav"}, [self.wav_a, self.wav_b], out)
        self.assertEqual(res["count"], 1)
        from vigil.tools.video_tools import ffprobe_meta
        meta = ffprobe_meta(res["results"][0]["path"])
        self.assertAlmostEqual(float(meta["duration"]), 4.0, delta=0.2)

    def test_fade_and_denoise(self):
        out = self._out()
        res = at.run("fade", {"fade_in": 0.5, "fade_out": 0.5, "gain": -3,
                              "format": "wav"}, [self.wav_a], out)
        self.assertEqual(res["count"], 1)
        out = self._out()
        res = at.run("denoise", {"strength": 24, "rumble": True, "format": "wav"},
                     [self.wav_a], out)
        self.assertEqual(res["count"], 1)

    def test_edit_keep_sides_and_middle(self):
        out = self._out()
        res = at.run("edit", {"start": 1, "end": 2, "keep": "sides", "format": "wav"},
                     [self.wav_a], out)   # 2s 源剪掉 1-2s → ~1s
        from vigil.tools.video_tools import ffprobe_meta
        d = float(ffprobe_meta(res["results"][0]["path"])["duration"])
        self.assertAlmostEqual(d, 1.0, delta=0.2)

        out = self._out()
        res = at.run("edit", {"start": 0.5, "end": 1.5, "keep": "middle",
                              "format": "wav"}, [self.wav_a], out)
        d = float(ffprobe_meta(res["results"][0]["path"])["duration"])
        self.assertAlmostEqual(d, 1.0, delta=0.15)

    def test_edit_gain_eq_without_cut(self):
        out = self._out()
        res = at.run("edit", {"gain": -6, "gains": [4, 0, 0, 0, 0, 0],
                              "format": "wav"}, [self.wav_a], out)
        from vigil.tools.video_tools import ffprobe_meta
        d = float(ffprobe_meta(res["results"][0]["path"])["duration"])
        self.assertAlmostEqual(d, 2.0, delta=0.2)

    def test_edit_middle_cut_loudness_applies(self):
        """回归（端到端）：留中间 + 选区 + 音量增益，输出响度必须真的变化。
        用 0.2 幅度自造源，+12dB 后不削波，RMS 比应精确落在 +12dB 附近。"""
        import array as _array
        import math
        import wave as _wave

        def rms_of(path):
            with _wave.open(path, "rb") as w:
                raw = w.readframes(w.getnframes())
            xs = _array.array("h")
            xs.frombytes(raw)
            return math.sqrt(sum(x * x for x in xs) / len(xs)) / 32767

        src = os.path.join(self.tmp.name, "quiet.wav")
        sr, sec, amp = 44100, 2.0, 0.2
        frames = _array.array("h", (
            int(amp * 32767 * math.sin(2 * math.pi * 440 * i / sr))
            for i in range(int(sr * sec))))
        with _wave.open(src, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(frames.tobytes())

        out = self._out()
        res = at.run("edit", {"keep": "middle", "start": 0.5, "end": 1.5,
                              "gain": 12, "format": "wav"}, [src], out)
        ratio_db = 20 * math.log10(rms_of(res["results"][0]["path"]) / rms_of(src))
        self.assertAlmostEqual(ratio_db, 12.0, delta=1.0)

    def test_edit_requires_something_to_do(self):
        with self.assertRaises(VideoToolsError):
            at.run("edit", {"format": "wav"}, [self.wav_a], self._out())

    def test_merge_overlap_starts(self):
        out = self._out()
        res = at.run("merge", {"starts": [0, 0.5], "format": "wav"},
                     [self.wav_a, self.wav_b], out)   # 2s + 2s 错开 0.5s → 2.5s
        from vigil.tools.video_tools import ffprobe_meta
        d = float(ffprobe_meta(res["results"][0]["path"])["duration"])
        self.assertAlmostEqual(d, 2.5, delta=0.2)

    def test_convert_sample_rate(self):
        out = self._out()
        res = at.run("convert", {"format": "mp3", "sample_rate": 22050},
                     [self.wav_a], out)
        self.assertTrue(os.path.isfile(res["results"][0]["path"]))
        with self.assertRaises(VideoToolsError):
            at.run("convert", {"format": "mp3", "sample_rate": 12345},
                   [self.wav_a], self._out())

    def test_separate_both(self):
        out = self._out()
        res = at.run("separate", {"mode": "both", "format": "wav"},
                     [self.wav_a], out)
        self.assertEqual(res["count"], 2)
        names = {r["name"] for r in res["results"]}
        self.assertTrue(any("人声" in n for n in names))
        self.assertTrue(any("伴奏" in n for n in names))


class AudioApiTest(unittest.TestCase):
    """路由契约：校验错误 4xx / 进度任务存在性。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "test.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        shutil.rmtree(self.tmp.name, ignore_errors=True)

    def _call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_process_validation(self):
        with self.assertRaises(ApiError):
            self._call("POST", "/api/audio/process", {"tool": "convert", "srcs": []})
        with self.assertRaises(ApiError):
            self._call("POST", "/api/audio/process",
                       {"tool": "nope", "srcs": ["C:\\a.mp3"]})
        with self.assertRaises(ApiError):
            self._call("POST", "/api/audio/process",
                       {"tool": "merge", "srcs": ["C:\\a.mp3"]})

    def test_progress_unknown_job(self):
        with self.assertRaises(ApiError):
            self._call("GET", "/api/audio/progress", query={"job_id": ["missing"]})

    def test_extract_audio_validation(self):
        """从视频提取音频（/api/audio/extract）：缺路径 / 不存在 / 非视频扩展名都同步 4xx。

        刻意在 require_ffmpeg 之前做输入校验，所以这条测试不依赖本机有没有 FFmpeg。
        顺带锁住路由：拿到的报错必须是 audio_extract 自己的文案（否则说明没打到该 handler）。"""
        with self.assertRaises(ApiError) as cm:
            self._call("POST", "/api/audio/extract", {})
        self.assertIn("视频路径", cm.exception.message)
        with self.assertRaises(ApiError):
            self._call("POST", "/api/audio/extract", {"src": "C:\\不存在的视频.mp4"})
        # 音频/任意文件不该从这里进（音频走「添加音频」那条路）
        with self.assertRaises(ApiError):
            self._call("POST", "/api/audio/extract", {"src": __file__})

    def test_save_copies_tmp_results_into_output_dir(self):
        """保存模型：处理产物先在临时目录，/api/audio/save 才写入数据目录。"""
        import os
        root = self.api._audio_tmp_root()
        job_dir = os.path.join(root, "job-x")
        os.makedirs(job_dir, exist_ok=True)
        src = os.path.join(job_dir, "demo-人声.mp3")
        with open(src, "wb") as f:
            f.write(b"fake mp3")
        status, data = self._call("POST", "/api/audio/save", {
            "items": [{"name": "demo-人声.mp3", "path": src}],
        })
        self.assertEqual(status, 200)
        self.assertIn("daymark-audio-", data["path"])
        import os as _os
        saved = data["saved"][0]
        self.assertTrue(_os.path.isfile(saved["path"]))

        # 同名再保存自动加序号，不覆盖
        status, data2 = self._call("POST", "/api/audio/save", {
            "items": [{"name": "demo-人声.mp3", "path": src}],
        })
        self.assertEqual(data2["saved"][0]["name"], "demo-人声-2.mp3")

        # 安全校验：临时目录之外的路径拒绝
        from vigil.api import ApiError as _E
        with self.assertRaises(_E):
            self._call("POST", "/api/audio/save", {
                "items": [{"name": "x.mp3", "path": "C:/Windows/notepad.exe"}],
            })

    def test_output_dir_settings_roundtrip(self):
        """音频输出目录设置与 videos/images 同款：POST /api/settings 落库、GET 回读。"""
        status, _ = self._call("POST", "/api/settings",
                               {"audio": {"output_dir": "D:\audio-out"}})
        self.assertEqual(status, 200)
        _, view = self._call("GET", "/api/settings")
        self.assertEqual(view["audio"]["output_dir"], "D:\audio-out")
        # 空串清除 → 回默认（数据目录/audio）
        self._call("POST", "/api/settings", {"audio": {"output_dir": ""}})
        _, view = self._call("GET", "/api/settings")
        self.assertEqual(view["audio"]["output_dir"], "")

    def test_probe_missing_file(self):
        with self.assertRaises(ApiError):
            self._call("POST", "/api/audio/probe", {"src": "C:\\不存在的音频.mp3"})


if __name__ == "__main__":
    unittest.main()
