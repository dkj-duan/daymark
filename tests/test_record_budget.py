"""录制空间预算与编码格式的契约。无需桌面或真实显卡。"""
import unittest
from unittest.mock import Mock, patch

from vigil.api.record import RecordApiMixin
from vigil.record_tools import capture, recorder, services
from vigil.settings_contract import record_view
from vigil.tools import record_capture as cap


class RecordBudgetTest(unittest.TestCase):
    def test_smart_scales_by_format_size_and_fps(self):
        cfg = dict(width=2560, height=1440, fps=120, quality="balanced")
        def rate(**changes):
            return services.size_estimate({**cfg, **changes})["max_bps"]

        self.assertLess(rate(encoder="av1_nvenc"), rate(encoder="hevc_nvenc"))
        self.assertLess(rate(encoder="hevc_nvenc"), rate())
        self.assertLess(rate(width=1920, height=1080), rate())
        self.assertLess(rate(), rate(fps=240))
        self.assertLess(rate(fps=240), 2 * rate())
        self.assertLess(rate(quality="fast"), rate())
        self.assertLess(rate(), rate(quality="high"))
        self.assertEqual(rate(max_mbps=-1), 0)

    def test_manual_limit_and_audio(self):
        api = RecordApiMixin()
        _, estimate = api.record_estimate(None, {}, dict(max_mbps=10))
        self.assertEqual(estimate["bytes_per_minute"], 75_000_000)
        for mic in (True, False):
            result = services.size_estimate(dict(max_mbps=10, mic=mic, speaker=True))
            self.assertEqual(result["bytes_per_minute"], 76_440_000)
        for bad in (None, -10, 201, "bad", float("inf")):
            self.assertEqual(record_view({"max_mbps": bad})["max_mbps"], 0)

    def test_hotkey_and_api_keep_preferences(self):
        api = RecordApiMixin()
        api.storage = Mock(path="db")
        api.storage.get_setting.return_value = {"max_mbps": 12, "encoder": "av1_nvenc", "fps": 144,
                                                "output_dir": "records"}
        with patch.object(recorder, "_storage", api.storage), \
                patch("vigil.tools.video_tools.find_ffmpeg", return_value="ffmpeg"), \
                patch("vigil.record_tools.start_record") as start, \
                patch("vigil.record_tools.remember_last_cfg"):
            api.record_start(None, {}, {})
            for cfg in (start.call_args.args[0], recorder.hotkey_cfg()):
                self.assertEqual((cfg["max_mbps"], cfg["encoder"], cfg["fps"]), (12, "av1_nvenc", 144))
            api.record_start(None, {}, {"max_mbps": 0})
            self.assertEqual(start.call_args.args[0]["max_mbps"], 0)

    def test_fallback_keeps_requested_budget(self):
        cfg = dict(mode="window", encoder="av1_nvenc", fps=120, width=1280, height=720)
        with patch.object(capture, "_pick_encoder", return_value="h264_nvenc"):
            pipeline = capture._pipeline_for("ffmpeg", cfg, (0, 0, 1300, 750), (1280, 720))
        self.assertTrue(pipeline["info"]["fallback"])
        self.assertEqual(pipeline["max_bps"], services.size_estimate(cfg)["max_bps"])
        with patch.object(cap, "probe_encoder", side_effect=[False, True]):
            self.assertEqual(cap.pick_encoder("ffmpeg", pipeline["src"], "hevc_nvenc"), "h264_nvenc")

    def test_rate_control_survives_recording_and_zoom_export(self):
        for enc in ["av1_nvenc", "hevc_nvenc", "h264_nvenc", "h264_qsv", "h264_amf", "libx264"]:
            with self.subTest(encoder=enc):
                cmd = capture.build_ffmpeg_cmd("ffmpeg", "record.mp4", src=cap.pipe_source(640, 360),
                                               encoder=enc, fps=120, max_bps=8_000_000)
                zoom = cap.build_finalize_cmd("ffmpeg", "pipe:0", "export.mp4", max_bps=8_000_000,
                                              raw_video=(640, 360, 120, enc, "balanced"))
                for args in (cmd, zoom):
                    self.assertEqual(args[args.index("-maxrate") + 1], "8000000")
                    self.assertEqual(args[args.index("-c:v") + 1], enc)
                self.assertNotIn("-maxrate", cap.encoder_args(enc, "balanced", 120))
        mux = cap.build_finalize_cmd("ffmpeg", "concat.txt", "output.mp4")
        self.assertEqual(mux[mux.index("-c:v") + 1], "copy")
