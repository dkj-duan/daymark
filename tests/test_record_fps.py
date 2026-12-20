"""高帧率配置、采集时基和录前检查。测试不读取用户桌面。"""
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from vigil.api.record import RecordApiMixin
from vigil.record_tools import capture, recorder, services, zoom
from vigil.settings_contract import RECORD_FRAME_RATES, record_view
from vigil.tools import record_capture as cap


class FrameRateTest(unittest.TestCase):
    def test_settings_to_recorder(self):
        with patch.object(recorder, "_st", {"state": "idle"}) as state, \
                patch.object(recorder.threading, "Thread"):
            for fps in RECORD_FRAME_RATES:
                with self.subTest(fps=fps):
                    cfg = record_view({"fps": str(fps), "mode": "region"})
                    self.assertEqual(cfg["fps"], fps)
                    recorder.start_record(cfg, "ffmpeg")
                    self.assertEqual(state["meta"]["fps"], fps)
                    state["state"] = "idle"
        for bad in (None, 0, -1, "bad", 9999, float("inf")):
            self.assertEqual(record_view({"fps": bad})["fps"], 30)

    def test_start_uses_saved_rate_when_omitted(self):
        api = RecordApiMixin()
        api.storage = Mock(path="storage.db")
        api.storage.get_setting.return_value = {"fps": 144}
        with patch("vigil.tools.video_tools.find_ffmpeg", return_value="ffmpeg"), \
                patch("vigil.record_tools.start_record") as start, \
                patch("vigil.record_tools.remember_last_cfg"):
            api.record_start(None, {}, {})
            self.assertEqual(start.call_args.args[0]["fps"], 144)
            api.record_start(None, {}, {"fps": 240})
            self.assertEqual(start.call_args.args[0]["fps"], 240)

    def test_direct_sampling_and_output_timing_are_separate(self):
        src = cap.ddagrab_source(0, 0, 0, 2560, 1440)
        for fps, sample in [(60, 60), (120, 240), (144, 432), (180, 480), (320, 480)]:
            args = cap.build_record_cmd("ffmpeg", "a.mp4", src, fps=fps,
                                        encoder="h264_nvenc", hw_direct=True)
            self.assertIn(f"framerate={sample}:", args[args.index("-i") + 1])
            if fps > 60:
                self.assertNotIn("-r", args)
                self.assertEqual(args[args.index("-fps_mode") + 1], "vfr")
                self.assertEqual(args[args.index("-enc_time_base") + 1], f"1:{fps}")
            else:
                self.assertEqual(args[args.index("-fps_mode") + 1], "cfr")
                self.assertEqual(args[args.index("-r") + 1], str(fps))
            self.assertEqual(args[args.index("-g") + 1], str(2 * fps))
        fallback = cap.build_record_cmd("ffmpeg", "a.mp4", src, fps=120, hw_direct=False)
        self.assertIn("framerate=120:", fallback[fallback.index("-i") + 1])

    def test_realtime_presets_keep_quality_and_budget(self):
        for encoder in ("h264_nvenc", "hevc_nvenc", "av1_nvenc"):
            for fps, preset in [(60, "p7"), (120, "p4"), (180, "p4"), (240, "p3")]:
                args = cap.encoder_args(encoder, "ultra", fps, max_bps=93200000)
                self.assertEqual(args[args.index("-preset") + 1], preset)
                self.assertEqual(args[args.index("-cq") + 1], "22" if encoder == "av1_nvenc" else "17")
                self.assertEqual(args[args.index("-maxrate") + 1], "93200000")
        self.assertIn("speed", cap.encoder_args("h264_amf", "ultra", 180))
        self.assertIn("ultrafast", cap.encoder_args("libx264", "ultra", 180))

    @unittest.skipUnless(zoom.available(), "需要 OpenCV")
    def test_zoom_uses_segment_timestamps_only_during_export(self):
        reader = Mock()
        reader.read.side_effect = [(True, "a"), (True, "b"), (True, "c"), (False, None)]
        reader.get.side_effect = [20, 20 + 3000 / 180, 20 + 4000 / 180]
        self.assertEqual(list(zoom._render_frames(reader, 180, 1)), list("aaabc"))

    @unittest.skipUnless(zoom.available(), "需要 OpenCV")
    def test_sparse_source_keeps_duration_through_zoom(self):
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
        except ImportError:
            self.skipTest("没有 imageio-ffmpeg")
        ff = get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "seg-000.mp4")
            output = str(Path(directory) / "zoom.mp4")
            cmd = cap.build_record_cmd(ff, path, cap.pipe_source(160, 90), fps=180, segment_sec=0)
            # 用有规律地缺帧的输入模拟采集掉速，避免依赖设备与墙钟。
            cmd[cmd.index("-use_wallclock_as_timestamps"):cmd.index("-fps_mode")] = [
                "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=180:duration=1,select='not(mod(n,3))'"]
            subprocess.run(cmd, check=True, capture_output=True, timeout=10)
            check = capture._validate_output(ff, path)
            self.assertTrue(check["ok"])
            self.assertAlmostEqual(check["duration_ms"], 1000, delta=30)
            self.assertAlmostEqual(check["avg_fps"], 60, delta=2)
            track = zoom.ZoomTrack(0)
            track.duration = 1
            track.frames = [(0, (0.1, 0.1, 0.8))]
            zoom.render(ff, [(path, 1)], [track], output, [],
                        {"encoder": "libx264", "quality": "high"}, 180, lambda _: None)
            rendered = capture._validate_output(ff, output)
            self.assertTrue(rendered["ok"])
            self.assertAlmostEqual(rendered["duration_ms"], 1000, delta=30)
            self.assertAlmostEqual(rendered["avg_fps"], 180, delta=1)

    def test_validation_uses_average_fps_instead_of_stream_timebase(self):
        info = b"Duration: 00:00:03.20\nStream #0:0: Video: h264, 128.44 fps, 180 tbr, 11520 tbn"
        with patch.object(capture.subprocess, "run", side_effect=[
                Mock(stderr=info), Mock(returncode=0, stderr=b"frame= 411")]):
            self.assertEqual(capture._validate_output("ffmpeg", "film.mp4")["avg_fps"], 128.44)

    def test_preflight_reserves_headroom_and_recommends_supported_rate(self):
        with patch.object(cap, "_run", return_value=(0, b"", "bench: rtime=0.950s")):
            ok, detail = services._high_fps_check("ffmpeg", "h264_nvenc", 2560, 1440, 180, "ultra", 0)
        self.assertFalse(ok)
        self.assertIn("144 fps", detail)

    def test_low_output_rate_warning_preserves_previous_notes(self):
        st = {"note": "部分声音未录入"}
        for target, rate in [(180, None), (60, 30), (180, 163)]:
            recorder._report_frame_rate(st, target, rate)
        self.assertEqual(st["note"], "部分声音未录入")
        recorder._report_frame_rate(st, 180, 129.2)
        self.assertIn("部分声音未录入 成片平均 129.2 fps", st["note"])

    def test_slow_window_uses_wall_clock_and_disk_estimate_grows(self):
        src = cap.pipe_source(1920, 1080)
        cmd = cap.build_record_cmd("ffmpeg", "a.mp4", src, fps=120)
        self.assertLess(cmd.index("-use_wallclock_as_timestamps"), cmd.index("-i"))
        self.assertNotIn("-use_wallclock_as_timestamps", cap.source_input_args(src, 60))
        self.assertGreater(cap.estimate_bitrate(src, 144, "high"), cap.estimate_bitrate(src, 60, "high"))

    def test_encoders_list_on_stdout_is_read(self):
        with patch.object(cap.subprocess, "run", return_value=Mock(
                returncode=0, stdout=b" V....D h264_nvenc", stderr=b"")):
            self.assertEqual(cap.built_in_encoders("ffmpeg"), ["h264_nvenc"])

    def test_preflight_warns_on_low_throughput_without_reading_desktop(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
                cap, "_run", side_effect=[(0, b"", ""), (0, b"", "bench: rtime=2.000s")]) as run:
            checks = services.preflight({"fps": "120", "encoder": "nvenc"}, "ffmpeg", directory)
        self.assertTrue(checks[1]["ok"])
        self.assertFalse(checks[2]["ok"])
        self.assertIn("60 fps", checks[2]["detail"])
        self.assertIn("testsrc2=size=1920x1080:rate=120", run.call_args.args[0])

    def test_probe_and_start_share_one_encoder_test(self):
        entered, release = threading.Event(), threading.Event()
        def probe(*args):
            entered.set()
            release.wait(2)
            return "h264_nvenc"

        args = ("ffmpeg", capture.ddagrab_stub(0), "auto", 144, "balanced")
        with patch.object(capture, "_PROBE_EVENTS", {}), \
                patch.object(capture, "_probe_cache", {"encoders": {}}), \
                patch.object(cap, "pick_encoder", side_effect=probe) as pick:
            capture._pick_encoder(*args, block=False)
            try:
                self.assertTrue(entered.wait(1))
                capture._pick_encoder(*args, block=False)
            finally:
                release.set()
            self.assertEqual(capture._pick_encoder(*args, block=True), "h264_nvenc")
            pick.assert_called_once()
