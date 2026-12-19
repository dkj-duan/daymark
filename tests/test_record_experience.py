"""录制体验回归测试。仅使用合成画面和虚拟 WASAPI，不访问真实桌面或音源。"""
import base64
import io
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

from vigil.record_tools import RecordError, capture, ink, recorder, services, toolbar, zoom


class RecordingExperienceTest(unittest.TestCase):
    def test_toolbar_snap_avoid_and_mini(self):
        displays = [dict(x=-1200, y=0, w=1200, h=800), dict(x=0, y=0, w=1920, h=1080)]
        self.assertEqual(toolbar.dock(-1181, 14, 632, 52, displays), (-1192, 8))
        self.assertEqual(toolbar.avoid(-900, 8, 632, 52, (-800, 64), displays), (-900, 740))
        self.assertIsNone(toolbar.avoid(-900, 8, 632, 52, (-500, 400), displays))
        self.assertEqual(toolbar.hit(174, 24, True), "stop")
        self.assertEqual(toolbar.hit(174, 24, False), "zoom")
        for button, (left, right) in toolbar.BUTTONS.items():
            self.assertEqual(toolbar.hit((left + right) / 2, 25), button)

    def test_short_excursion_and_double_click_stay_stable(self):
        track = zoom.ZoomTrack(0)
        for i in range(46):
            track.sample(i / 60, 200, (.5, .5), i == 0)
        stable = track.view
        track.sample(.80, 200, (.5, .5), True)
        track.sample(.86, 200, (.508, .5), True)
        track.sample(.90, 200, None, False)
        track.sample(1, 200, (.5, .5), False)
        self.assertEqual(track.view, stable)
        for i in range(1, 60):
            track.sample(1 + i / 60, 200, None, False)
        self.assertEqual(track.view, zoom.FULL)

    def test_window_ink_composited_in_bgra_and_reversible(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("需要 Pillow")
        pen = ink.Ink()
        raw = bytes(32 * 32 * 4)
        pen.start((4, 6))
        pen.extend((20, 6))
        first = pen.apply(raw, 32, 32)
        offset = (6 * 32 + 12) * 4
        self.assertEqual(first[offset:offset+4], bytes((235, 99, 37, 255)))
        pen.start((4, 23))
        pen.extend((20, 25))
        self.assertNotEqual(pen.apply(raw, 32, 32), first)
        pen.undo()
        self.assertEqual(pen.apply(raw, 32, 32), first)
        pen.clear()
        self.assertIs(pen.apply(raw, 32, 32), raw)

    def fake_audio(self):
        pa = Mock()
        driver = pa.PyAudio.return_value
        driver.get_host_api_info_by_type.return_value = {"index": 0, "deviceCount": 1}
        driver.get_device_info_by_host_api_device_index.return_value = {
            "name": "fake", "index": 0, "defaultSampleRate": 48000, "maxInputChannels": 1}
        return pa, driver.open.return_value

    def test_trial_uses_real_wav_writer_in_memory(self):
        pa, stream = self.fake_audio()

        def read_audio(n, **kwargs):
            time.sleep(.004)
            return bytes((0, 64)) * n

        stream.read.side_effect = read_audio
        with patch.dict(sys.modules, {"pyaudiowpatch": pa}):
            result = services.audio_sample("mic", "", seconds=.1)
        self.assertEqual(result["peak_db"], -6)
        with wave.open(io.BytesIO(base64.b64decode(result["wav"]))) as sample:
            self.assertEqual(sample.getframerate(), 48000)
            self.assertGreater(sample.getnframes(), 0)
        stream.close.assert_called_once()

    def test_mute_preserves_duration_and_silences_boundary_blocks(self):
        pa, stream = self.fake_audio()
        done = threading.Event()
        output = io.BytesIO()
        spec = dict(path=output, kind="mic", device="fake", take=1, ready=threading.Event())
        other = dict(kind="speaker", muted=False)
        blocks = iter([False, True, True, False, False, None])

        def read_audio(n, **kwargs):
            mute = next(blocks)
            if mute is None:
                done.set()
            else:
                recorder.set_muted("mic", mute)
            return bytes((0, 64)) * n

        stream.read.side_effect = read_audio
        with patch.dict(sys.modules, {"pyaudiowpatch": pa}), patch.object(
                recorder, "_st", dict(state="recording", wav_specs=[spec, other])):
            capture._audio_wav_writer(spec, done)
        self.assertFalse(other["muted"])
        output.seek(0)
        with wave.open(output) as sample:
            self.assertEqual(sample.getnframes(), 5 * 1024)
            self.assertEqual([any(sample.readframes(1024)) for _ in range(5)],
                             [True, False, False, False, True])

    def test_trial_lock_released_on_error(self):
        with patch.object(recorder, "_st", {"state": "idle"}):
            with self.assertRaises(RecordError):
                recorder.test_sound("other", "")
            self.assertFalse(recorder._st["testing"])
            recorder._st["state"] = "recording"
            with self.assertRaises(RecordError) as err:
                recorder.test_sound("mic", "")
            self.assertEqual(err.exception.status, 409)

    def test_preflight_missing_hardware_and_no_sound_capture(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(
                capture, "mic_devices", return_value=[]), patch.object(
                capture, "speaker_loopback", return_value=None), patch.object(
                capture, "_audio_wav_writer") as writer:
            checks = services.preflight(dict(mic=True, speaker=True), "", directory)
            self.assertEqual([c["ok"] for c in checks[1:]], [False, False, False])
            self.assertFalse(list(Path(directory).iterdir()))
            writer.assert_not_called()

    def test_synthetic_encoder_and_audio_trim_keep_source(self):
        try:
            from imageio_ffmpeg import get_ffmpeg_exe
        except ImportError:
            self.skipTest("需要 imageio-ffmpeg")
        ffmpeg = get_ffmpeg_exe()
        with tempfile.TemporaryDirectory() as directory:
            checks = services.preflight(dict(width=128, height=72, encoder="x264"), ffmpeg, directory)
            self.assertTrue(checks[1]["ok"], checks)
            src = Path(directory) / "original.mp4"
            subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=128x72:r=30",
                            "-f", "lavfi", "-i", "sine=frequency=300", "-t", "2",
                            "-c:v", "libx264", "-c:a", "aac", str(src)], check=True,
                           creationflags=0x08000000 if os.name == "nt" else 0)
            original = src.read_bytes()
            row = dict(path=str(src), duration_ms=2000, mode="region")
            storage = Mock()
            for a, b in [(-1, 900), (900, 910), (0, 2001), (900, 800), (True, 500)]:
                with self.assertRaises(RecordError):
                    services.trim_capture(storage, row, a, b, ffmpeg)
            storage.add_capture.assert_not_called()
            services.trim_capture(storage, row, 550, 1600, ffmpeg)
            name, path, size, duration, mode = storage.add_capture.call_args.args
            self.assertNotEqual(path, str(src))
            self.assertEqual(Path(path).name, name)
            self.assertEqual(mode, "region")
            self.assertGreater(size, 0)
            self.assertAlmostEqual(duration, 1050, delta=80)
            self.assertTrue(capture._validate_output(ffmpeg, path)["has_audio"])
            self.assertEqual(src.read_bytes(), original)
            self.assertEqual(len(list(Path(directory).iterdir())), 2)
