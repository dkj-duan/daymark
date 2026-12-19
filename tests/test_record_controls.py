"""录制控制与收尾回归。合成输入测试无需桌面、麦克风或显卡。"""
from __future__ import annotations

from contextlib import ExitStack
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

from vigil.api.common import ApiError
from vigil.api.record import RecordApiMixin
from vigil.record_tools import capture, recorder as rec
from vigil.settings_contract import record_view
from vigil.tools import record_capture as cap


class RecordingControlsTest(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.st = dict(rec._st, state="idle", ui_thread=None, abort=None)
        self.stack.enter_context(patch.object(rec, "_st", self.st))

    def test_invalid_pause(self):
        for body, status in [({}, 400), ({"paused": "no"}, 400), ({"paused": True}, 409)]:
            with self.assertRaises(ApiError) as err:
                RecordApiMixin().record_pause(None, None, body)
            self.assertEqual(err.exception.status, status)

    def test_limit_settings(self):
        self.assertEqual(record_view({})["limit_sec"], 0)
        self.assertEqual(record_view({"limit_sec": -1})["limit_sec"], 0)
        self.assertEqual(record_view({"limit_sec": 999999})["limit_sec"], 86400)

    def test_next_number_survives_gap_and_rollover(self):
        for name in ("seg-000.mp4", "seg-999.mp4", "seg-1000.mp4", "seg-other.mp4"):
            (self.root / name).touch()
        self.assertEqual(cap.next_segment_number(str(self.root)), 1001)

    def test_mux_failure_preserves_all_inputs(self):
        self.st.update(seg_dir=str(self.root), wav_specs=[])
        for n in ("001", "002"):
            (self.root / f"seg-{n}.mp4").write_bytes(b"video")
        out = str(self.root / "out.mp4")
        with patch.object(rec, "_probe_duration_ms", return_value=1000), patch.object(
                subprocess, "run", return_value=Mock(returncode=1, stderr=b"mux error")):
            self.assertFalse(rec._finalize_record("ffmpeg", out, self.st, {}, 0, 0, {}))
        self.assertEqual(len(cap.list_segments(str(self.root))), 2)
        self.assertFalse(os.path.exists(out))

    def test_audio_gate_and_device(self):
        pa = Mock()
        driver = pa.PyAudio.return_value
        driver.get_host_api_info_by_type.return_value = {"index": 0, "deviceCount": 2}
        driver.get_device_info_by_host_api_device_index.side_effect = lambda _, n: {
            "name": f"mic{n}", "index": n, "defaultSampleRate": 48000, "maxInputChannels": 1}
        stop = threading.Event()
        path = str(self.root / "a.wav")
        spec = dict(kind="mic", path=path, device="mic1", take=None, ready=threading.Event())
        steps = iter([1, 1, None, None, 2, 2, "end"])

        def read(*args, **kwargs):
            current = spec["take"]
            spec["take"] = next(steps)
            if spec["take"] == "end":
                stop.set()
            return bytes([current or 99, 0])

        driver.open.return_value.read.side_effect = read
        with patch.dict(sys.modules, {"pyaudiowpatch": pa}):
            capture._audio_wav_writer(spec, stop)
        self.assertEqual(driver.open.call_args.kwargs["input_device_index"], 1)
        with wave.open(path, "rb") as f:
            self.assertEqual(f.readframes(100), bytes([1, 0, 2, 0]))

    def test_disk_guard_interrupts_live_process(self):
        proc = Mock()
        proc.poll.return_value = None
        self.st.update(wake=threading.Event(), abort=threading.Event(), state="recording",
                       active_since=time.monotonic(), elapsed=0, stopping=False, discard=False,
                       wav_specs=[], proc=proc, video_pipe=False, cap_thread=None)
        with patch.object(cap, "free_bytes", return_value=1):
            t = threading.Thread(target=rec._run_capture, args=(
                "", str(self.root / "a.mp4"), {}, {"src": cap.pipe_source(64, 64),
                "quality": "balanced"}, None, self.st), daemon=True)
            t.start()
            t.join(2)
            self.assertFalse(t.is_alive())
        proc.stdin.write.assert_called_once_with(b"q")
        self.assertIn("磁盘", self.st["note"])
        self.assertTrue(self.st["abort"].is_set())

    def wait_for(self, phase, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            status = rec.status()
            if status["state"] == phase:
                return status
            time.sleep(0.02)
        self.fail(f"等待 {phase} 超时，当前 {rec.status()}")

    def synthetic_capture(self, segment_sec, limit=0, delay=0, mic=False, preview=False):
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
        except ImportError:
            self.skipTest("没有 imageio-ffmpeg")
        pipeline = dict(src=cap.pipe_source(128, 72), encoder="libx264",
                        quality="balanced", segment_sec=segment_sec, info={})
        storage = Mock(path=str(self.root / "db"))
        self.stack.enter_context(patch.multiple(
            rec, _storage=storage, _pipeline_for=Mock(return_value=pipeline),
            _warm_encoder_for_start=Mock(), _record_ui_thread=Mock(),
            _resolve_rect=Mock(return_value=(0, 0, 128, 72)), reveal_in_explorer=Mock()))
        self.stack.enter_context(patch.object(cap, "free_bytes", return_value=2**40))
        grabber = Mock()
        grabber.grab.return_value = bytes([0, 0, 255, 255]) * 128 * 72
        original = rec._window_capture_thread
        self.stack.enter_context(patch.object(rec, "_window_capture_thread",
                                      lambda *a, **kw: original(*a, grabber=grabber, **kw)))
        rec.start_record(dict(output_dir=str(self.root), delay=delay, fps=30,
                              segment_sec=segment_sec, limit_sec=limit, mic=mic, live_preview=preview), get_ffmpeg_exe())
        return storage, grabber

    def test_preview_does_not_interrupt_recording(self):
        storage, _ = self.synthetic_capture(300, preview=True)
        self.wait_for("recording")
        try:
            deadline = time.monotonic() + 4
            while not rec.live_image() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue((rec.live_image() or "").startswith("/9j/"))
        finally:
            rec.stop_record()
            end = self.wait_for("idle")
        self.assertIsNone(rec.live_image())
        self.assertEqual(end["result"], "saved", end)
        storage.add_capture.assert_called_once()

    def test_window_pen_survives_encoding_and_undo(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("需要 Pillow")
        storage, grabber = self.synthetic_capture(300)
        self.wait_for("recording")
        try:
            pen = self.st["meta"]["ink"]
            pen.start((4, 36))
            pen.extend((124, 36))
            deadline = time.monotonic() + 4
            while grabber.grab.call_count < 12 and time.monotonic() < deadline:
                time.sleep(.03)
            pen.undo()
            time.sleep(.3)
        finally:
            rec.stop_record()
            end = self.wait_for("idle")
        self.assertEqual(end["result"], "saved", end)
        path = storage.add_capture.call_args.args[1]
        rgb = subprocess.check_output(
            [self.st["ffmpeg"], "-loglevel", "error", "-i", path, "-vf",
             "crop=40:2:44:36,scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
            creationflags=0x08000000 if os.name == "nt" else 0)
        self.assertGreater(max(rgb[2::3]), 150)  # 曾有蓝色笔迹
        self.assertGreater(rgb[-3], 200)         # 撤销后恢复红色原画

    def test_real_ffmpeg_pause_resume_timed_save(self):
        self.check_timed_save(False)

    @unittest.skipUnless(rec.zoom.available(), "需要 OpenCV 和 NumPy")
    def test_real_zoom_with_audio_across_pause(self):
        self.check_timed_save(True)

    def check_timed_save(self, zoom):
        pa = Mock()
        driver = pa.PyAudio.return_value
        driver.get_host_api_info_by_type.return_value = {"index": 0, "deviceCount": 1}
        driver.get_device_info_by_host_api_device_index.return_value = {
            "name": "test", "index": 0, "defaultSampleRate": 48000, "maxInputChannels": 1}
        tone = bytes([0, 32, 0, 224]) * 8 + bytes(32)
        def audio_read(n, **kwargs):
            time.sleep(n / 48000)
            return tone * (n // 32)
        driver.open.return_value.read.side_effect = audio_read
        self.stack.enter_context(patch.dict(sys.modules, {"pyaudiowpatch": pa}))
        storage, grabber = self.synthetic_capture(300, limit=2, mic=True)
        self.wait_for("recording")
        if zoom:
            rec.set_zoom(200)
            for n in range(21):
                rec._sample_zoom((.15, .25), n == 0, False)
                time.sleep(.033)
            self.assertEqual(rec.status()["viewport"][2], .5)
        else:
            time.sleep(0.7)
        self.assertGreater(rec.status()["audio"][0]["db"], -60)
        rec.set_paused(True)
        paused = self.wait_for("paused")
        self.assertEqual(paused["segments"], 1)
        self.assertEqual(paused["audio"][0]["state"], "paused")
        calls = grabber.grab.call_count
        time.sleep(1.5)
        self.assertEqual(rec.status()["elapsed_ms"], paused["elapsed_ms"])
        self.assertEqual(grabber.grab.call_count, calls)
        grabber.grab.return_value = bytes([255, 0, 0, 255]) * 128 * 72
        rec.set_paused(False)
        resumed = self.wait_for("recording")
        self.assertEqual(resumed["viewport"], rec.zoom.FULL)
        end = self.wait_for("idle")
        self.assertEqual(end["result"], "saved", end)
        self.assertIn("设定时长", end["note"])
        self.assertNotIn("回退", end["note"])
        self.assertTrue(end["check"]["has_audio"])
        self.assertEqual(end["restarts"], 0)
        self.assertAlmostEqual(end["check"]["duration_ms"], 2000, delta=350)
        storage.add_capture.assert_called_once()
        path = storage.add_capture.call_args.args[1]
        rgb = subprocess.check_output([self.st["ffmpeg"], "-loglevel", "error", "-i", path,
                                       "-vf", "scale=1:1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"],
                                      creationflags=0x08000000 if os.name == "nt" else 0)
        self.assertGreater(rgb[0], 200)   # 红色开头
        self.assertGreater(rgb[-1], 200)  # 蓝色结尾

    def test_real_ffmpeg_stop_while_paused_without_periodic_segments(self):
        storage, _ = self.synthetic_capture(0)
        self.wait_for("recording")
        time.sleep(0.6)
        rec.set_paused(True)
        self.wait_for("paused")
        rec.RecordHotkey().show()
        end = self.wait_for("idle")
        self.assertEqual(end["result"], "saved", end)
        storage.add_capture.assert_called_once()

    def test_countdown_cancel(self):
        storage, _ = self.synthetic_capture(300, delay=5)
        rec.stop_record(True)
        self.assertEqual(self.wait_for("idle")["result"], "cancelled")
        storage.add_capture.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipUnless(rec.zoom.available(), "需要 OpenCV 和 NumPy")
    def test_real_zoom_frame(self):
        self.check_zoom(False)

    @unittest.skipUnless(rec.zoom.available(), "需要 OpenCV 和 NumPy")
    def test_real_zoom_fallback(self):
        self.check_zoom(True)

    def check_zoom(self, fail):
        import cv2
        storage, grabber = self.synthetic_capture(300)
        grabber.grab.return_value = ((bytes([0, 0, 255, 255]) * 64 +
                                     bytes([255, 0, 0, 255]) * 64) * 72)
        self.wait_for("recording")
        rec.set_zoom(200)
        for i in range(26):
            rec._sample_zoom((.95, .5), i == 0, False)
            time.sleep(.033)
        self.assertAlmostEqual(rec.status()["viewport"][2], .5, places=3)
        if fail:
            self.stack.enter_context(patch.object(rec.zoom, "render", side_effect=ValueError("test")))
        rec.stop_record()
        end = self.wait_for("idle", 15)
        self.assertEqual(end["result"], "saved", end)
        self.assertEqual("回退" in end["note"], fail, end)
        reader = cv2.VideoCapture(storage.add_capture.call_args.args[1])
        try:
            frames = []
            while True:
                ok, frame = reader.read()
                if not ok:
                    break
                frames.append(frame)
            self.assertGreater(len(frames), 15)
            self.assertEqual(frames[-1].shape[:2], (72, 128))
            self.assertGreater(frames[2][36, 12, 2], 200)
            self.assertGreater(frames[-2][36, 12, 2 if fail else 0], 200)
        finally:
            reader.release()
