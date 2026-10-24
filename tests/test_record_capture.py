"""采集核心 record_capture 的表驱动测试（不真起 ffmpeg，探测部分用假 _run）。"""
import os
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools import record_capture as rc

MON = [{"x": 0, "y": 0, "w": 1920, "h": 1080, "index": 0, "primary": True},
       {"x": -1920, "y": 0, "w": 1920, "h": 1080, "index": 1, "primary": False}]


class PickSourceTest(unittest.TestCase):
    def test_region_inside_monitor_uses_ddagrab_with_relative_offset(self):
        src = rc.pick_source("region", (-1900, 10, 800, 600), MON, {0: 1, 1: 0})
        self.assertEqual(src["kind"], "ddagrab")
        self.assertEqual(src["output_idx"], 0)          # 左屏对到输出 0
        self.assertEqual((src["offset_x"], src["offset_y"]), (20, 10))

    def test_cross_monitor_region_falls_back_to_gdigrab(self):
        src = rc.pick_source("screen", (-1920, 0, 3840, 1080), MON, {0: 0, 1: 1})
        self.assertEqual(src["kind"], "gdigrab")
        self.assertEqual((src["x"], src["w"]), (-1920, 3840))

    def test_no_dda_map_means_gdigrab(self):
        src = rc.pick_source("screen", (0, 0, 1920, 1080), MON, {})
        self.assertEqual(src["kind"], "gdigrab")

    def test_engine_gdigrab_forces_old_path(self):
        src = rc.pick_source("screen", (0, 0, 1920, 1080), MON, {0: 0},
                             engine="gdigrab")
        self.assertEqual(src["kind"], "gdigrab")

    def test_window_mode_keeps_pipe_source(self):
        pipe = rc.pipe_source(1280, 720)
        src = rc.pick_source("window", (100, 100, 1280, 720), MON, {0: 0},
                             window_src=pipe)
        self.assertEqual(src["kind"], "pipe")

    def test_one_pixel_dpi_slack_still_counts_as_inside(self):
        idx = rc.monitor_of((0, 0, 1921, 1080), MON)
        self.assertIsNotNone(idx)
        self.assertEqual(idx[0], 0)


class MatchOutputsTest(unittest.TestCase):
    def test_picks_closest_output_per_monitor(self):
        base = bytes([10] * 512)
        near = bytes([11] * 512)
        far = bytes([200] * 512)
        mapped = rc.match_outputs(MON, {0: far, 1: near}, {0: base})
        self.assertEqual(mapped, {0: 1})

    def test_rejects_when_nothing_matches(self):
        base = bytes([10] * 512)
        far = bytes([250] * 512)
        self.assertEqual(rc.match_outputs(MON, {0: far}, {0: base}), {})

    def test_length_mismatch_is_not_compared(self):
        self.assertEqual(rc.match_outputs(MON, {0: b"abc"}, {0: b"abcd"}), {})


class BuildCmdTest(unittest.TestCase):
    def test_ddagrab_input_and_download_filter(self):
        src = rc.ddagrab_source(1, 20, 10, 800, 600)
        cmd = rc.build_record_cmd("ffmpeg", "/tmp/a.mp4", src, fps=30,
                                  segment_sec=0)
        joined = " ".join(cmd)
        self.assertIn("ddagrab=output_idx=1", joined)
        self.assertIn("dup_frames=true", joined)       # 静止桌面也要满帧时长
        self.assertIn("hwdownload,format=bgra", joined)
        self.assertIn("crop=trunc(iw/2)*2:trunc(ih/2)*2", joined)
        self.assertIn("-fps_mode cfr", joined)
        self.assertEqual(cmd[-1], "/tmp/a.mp4")     # 输出路径永远在最后

    def test_gdigrab_needs_no_hwdownload(self):
        cmd = rc.build_record_cmd("ffmpeg", "/tmp/a.mp4",
                                  rc.gdigrab_source(-1920, 0, 1920, 1080))
        self.assertNotIn("hwdownload,format=bgra", " ".join(cmd))
        self.assertIn("-offset_x -1920", " ".join(cmd))

    def test_pipe_input_for_window_mode(self):
        cmd = rc.build_record_cmd("ffmpeg", "/tmp/a.mp4", rc.pipe_source(640, 360))
        self.assertIn("-pixel_format bgra", " ".join(cmd))
        self.assertIn("-video_size 640x360", " ".join(cmd))

    def test_hwnd_source_is_last_fallback(self):
        cmd = rc.build_record_cmd("ffmpeg", "w.mp4", rc.hwnd_source(198558), fps=30)
        joined = " ".join(cmd)
        self.assertIn("hwnd=198558", joined)
        self.assertNotIn("hwdownload", joined)
        self.assertNotIn("offset_x", joined)

    def test_segmentation_uses_fragmented_mp4(self):
        cmd = rc.build_record_cmd("ffmpeg", "/tmp/a.mp4",
                                  rc.gdigrab_source(0, 0, 1920, 1080),
                                  segment_sec=120)
        joined = " ".join(cmd)
        self.assertIn("-f segment", joined)
        self.assertIn("frag_keyframe+empty_moov+default_base_moof", joined)
        self.assertIn("-reset_timestamps 1", joined)
        self.assertIn("/tmp/.seg-a/seg-%03d.mp4", joined.replace("\\", "/"))

    def test_zero_segment_keeps_single_file(self):
        cmd = rc.build_record_cmd("ffmpeg", "/tmp/a.mp4",
                                  rc.gdigrab_source(0, 0, 1920, 1080),
                                  segment_sec=0)
        self.assertNotIn("-f segment", " ".join(cmd))
        self.assertIn("/tmp/a.mp4", cmd)

    def test_quality_maps_to_encoder_args(self):
        soft = rc.encoder_args("libx264", "high", 30)
        self.assertEqual(soft[:2], ["-c:v", "libx264"])
        self.assertIn("18", soft)   # 2026-10 提档：high = crf18/fast
        # NVENC 走恒定质量（-cq，ICQ），不再按固定码率
        nvenc_high = rc.encoder_args("h264_nvenc", "high", 30)
        self.assertIn("p6", nvenc_high)
        self.assertIn("-cq", nvenc_high)
        self.assertIn("20", nvenc_high)
        self.assertNotIn("maxrate", nvenc_high)
        self.assertIn("p4", rc.encoder_args("h264_nvenc", "balanced", 30))
        # 极致档：NVENC p7 + cq17；x264 medium + crf16；AMD/Intel 仍按码率
        self.assertIn("p7", rc.encoder_args("h264_nvenc", "ultra", 30))
        self.assertIn("17", rc.encoder_args("h264_nvenc", "ultra", 30))
        self.assertIn("16", rc.encoder_args("libx264", "ultra", 30))
        self.assertIn("medium", rc.encoder_args("libx264", "ultra", 30))
        self.assertIn("20000000", rc.encoder_args("h264_amf", "high", 30))
        # 不认识的编码器一律回落软件档，不能拼出跑不起来的命令
        self.assertEqual(rc.encoder_args("mystery", "fast", 30)[:2],
                         ["-c:v", "libx264"])

    def test_ddagrab_nvenc_uses_vram_direct_pipeline(self):
        """ddagrab+NVENC 显存直达：不过软件滤镜、不设 -pix_fmt（任一都会
        把帧拽回系统内存）；显式 hw_direct=False 或探测否决后回老管线。"""
        src = rc.ddagrab_source(0, 0, 0, 100, 101)   # 奇数高自动偶数化
        self.assertEqual((src["w"], src["h"]), (100, 100))
        cmd = rc.build_record_cmd("ffmpeg", "/tmp/a.mp4", src, fps=30,
                                  encoder="h264_nvenc", quality="high",
                                  segment_sec=0)
        joined = " ".join(cmd)
        self.assertNotIn("hwdownload", joined)
        self.assertNotIn("-vf", joined)
        self.assertNotIn("-pix_fmt", joined)
        self.assertIn("-cq", joined)
        # 显式回内存管线：滤镜 + pix_fmt 回来
        cmd2 = rc.build_record_cmd("ffmpeg", "/tmp/a.mp4", src, fps=30,
                                   encoder="h264_nvenc", quality="high",
                                   segment_sec=0, hw_direct=False)
        joined2 = " ".join(cmd2)
        self.assertIn("hwdownload", joined2)
        self.assertIn("-pix_fmt", joined2)
        # 探测否决（老 ffmpeg/驱动）后，自动判定也走回内存管线
        rc._HW_DIRECT["nvenc"] = False
        try:
            cmd3 = rc.build_record_cmd("ffmpeg", "/tmp/a.mp4", src, fps=30,
                                       encoder="h264_nvenc", quality="high",
                                       segment_sec=0)
            self.assertIn("hwdownload", " ".join(cmd3))
        finally:
            rc._HW_DIRECT["nvenc"] = None

    def test_other_encoders_keep_cpu_pipeline(self):
        """非 NVENC 编码器不直达（d3d11 帧只有 NVENC 消费最成熟），
        gdigrab/pipe 源与软件编码器维持 hwdownload 管线。"""
        dda = rc.ddagrab_source(0, 0, 0, 640, 360)
        self.assertIn("hwdownload", " ".join(
            rc.build_record_cmd("ffmpeg", "/tmp/a.mp4", dda, fps=30,
                                encoder="h264_amf", quality="high",
                                segment_sec=0)))
        self.assertIn("hwdownload", " ".join(
            rc.build_record_cmd("ffmpeg", "/tmp/a.mp4", dda, fps=30,
                                encoder="libx264", quality="high",
                                segment_sec=0)))
        gdi = rc.gdigrab_source(0, 0, 640, 360)
        self.assertIn("-pix_fmt", " ".join(
            rc.build_record_cmd("ffmpeg", "/tmp/a.mp4", gdi, fps=30,
                                encoder="h264_nvenc", quality="high",
                                segment_sec=0)))
        # 不认识的编码器一律回落软件档，不能拼出跑不起来的命令
        self.assertEqual(rc.encoder_args("mystery", "fast", 30)[:2],
                         ["-c:v", "libx264"])


class FinalizeTest(unittest.TestCase):
    def test_concat_copy_does_not_reencode_video(self):
        cmd = rc.build_finalize_cmd("ffmpeg", "/tmp/list.txt", "/tmp/out.mp4",
                                    [{"path": "/tmp/a.wav", "offset": 0.4,
                                      "tempo": 1.0}])
        joined = " ".join(cmd)
        self.assertIn("-c:v copy", joined)
        self.assertNotIn("libx264", joined)
        self.assertIn("-ss 0.400", joined)
        self.assertIn("-c:a aac", joined)
        self.assertIn("-map 0:v:0", joined)

    def test_no_audio_disables_audio_stream(self):
        cmd = rc.build_finalize_cmd("ffmpeg", "/tmp/list.txt", "/tmp/out.mp4", [])
        self.assertIn("-an", cmd)

    def test_multi_audio_mixes(self):
        af = rc.audio_filter_text([{"path": "a.wav", "offset": 0, "tempo": 1.0},
                                   {"path": "b.wav", "offset": 0, "tempo": 1.0}])
        self.assertIn("amix=inputs=2", af)
        self.assertIn("[aout]", af)

    def test_atempo_chain_stays_in_range(self):
        for t in (0.3, 0.9, 2.5, 4.0):
            for part in rc.atempo_chain(t):
                val = float(part.split("=")[1])
                self.assertTrue(0.5 <= val <= 2.0, (t, part))

    def test_concat_list_escapes_quotes_and_slashes(self):
        text = rc.concat_list_text([r"C:\tmp\it's.mp4"])
        self.assertIn("file 'C:/tmp/it'\\''s.mp4'", text)

    def test_list_segments_sorted_and_skips_gaps(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ("seg-010.mp4", "seg-002.mp4", "seg-001.mp4", "note.txt"):
                open(os.path.join(d, name), "wb").close()
            got = [os.path.basename(p) for p in rc.list_segments(d)]
            self.assertEqual(got, ["seg-001.mp4", "seg-002.mp4", "seg-010.mp4"])
            self.assertEqual(rc.list_segments(os.path.join(d, "nope")), [])


class ProbeTest(unittest.TestCase):
    def test_dda_probe_stops_after_enumeration_fails(self):
        probed = []

        def fake_run(args, binary_stdout=False):
            joined = " ".join(args)
            probed.append(joined)
            idx = int(joined.split("output_idx=")[1].split(":")[0])
            if idx < 2:
                return 0, bytes([idx + 1] * 512), ""
            return 1, b"", "Failed to enumerate DXGI output 2"

        with unittest.mock.patch.object(rc, "_run", fake_run):
            rc.probe_dda_map("ffmpeg", [])
        self.assertEqual(len(probed), 3)      # 0、1 成功，2 失败后不再试 3/4

    @staticmethod
    def _gdi_offset(args):
        joined = " ".join(args)
        return joined.split("-offset_x ")[1].split(" ")[0]

    def test_probe_maps_monitors(self):
        def fake_run(args, binary_stdout=False):
            joined = " ".join(args)
            if "ddagrab" in joined:
                idx = int(joined.split("output_idx=")[1].split(":")[0])
                return 0, bytes([200 if idx else 10] * 512), ""
            if "gdigrab" in joined:
                return 0, bytes([10 if self._gdi_offset(args) == "0" else 200] * 512), ""
            return 1, b"", "no"

        with unittest.mock.patch.object(rc, "_run", fake_run):
            mapped = rc.probe_dda_map("ffmpeg", MON)
        self.assertEqual(mapped, {0: 0, 1: 1})

    def test_probe_failure_returns_empty(self):
        with unittest.mock.patch.object(rc, "_run",
                                        lambda *a, **k: (1, b"", "unsupported")):
            self.assertEqual(rc.probe_dda_map("ffmpeg", MON), {})

    def test_pick_encoder_falls_back_to_software(self):
        with unittest.mock.patch.object(rc, "probe_encoder", lambda *a, **k: False):
            self.assertEqual(rc.pick_encoder("ffmpeg", rc.gdigrab_source(0, 0, 10, 10)),
                             "libx264")

    def test_pick_encoder_respects_x264_preference(self):
        with unittest.mock.patch.object(rc, "probe_encoder",
                                        side_effect=AssertionError("不该探测")):
            self.assertEqual(rc.pick_encoder("ffmpeg", rc.gdigrab_source(0, 0, 10, 10),
                                             prefer="x264"), "libx264")

    def test_pick_encoder_uses_first_working_hardware(self):
        with unittest.mock.patch.object(rc, "probe_encoder",
                                        lambda f, s, enc, *a, **k: enc == "h264_amf"):
            self.assertEqual(rc.pick_encoder("ffmpeg", rc.gdigrab_source(0, 0, 10, 10)),
                             "h264_amf")


class DiskGuardTest(unittest.TestCase):
    def test_bigger_frame_needs_more_time_to_fill_disk(self):
        with unittest.mock.patch.object(rc, "free_bytes", lambda p: 10 ** 10):
            small = rc.seconds_until_full_disk(rc.gdigrab_source(0, 0, 800, 600),
                                               30, "fast", "C:/")
            big = rc.seconds_until_full_disk(rc.gdigrab_source(0, 0, 3840, 2160),
                                             60, "high", "C:/")
        self.assertGreater(small, big)
        self.assertGreater(small, 0)

    def test_free_bytes_failure_is_not_a_block(self):
        with unittest.mock.patch.object(rc, "shutil_disk_usage",
                                        side_effect=OSError("no volume")):
            self.assertGreater(rc.free_bytes("Z:/nope"), 1 << 39)


if __name__ == "__main__":
    unittest.main()
