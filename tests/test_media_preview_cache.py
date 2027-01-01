from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from vigil.tools import audio_waveform, media_scratch


class MediaPreviewCacheTest(unittest.TestCase):
    def test_simultaneous_video_requests_share_frames(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "clip.mp4"
            source.write_bytes(b"fixture")
            start = threading.Barrier(2)
            generating = threading.Event()
            release = threading.Event()

            def extract(_source, *, count, store):
                generating.set()
                release.wait(timeout=3)
                return [{"t": 1, "url": store(1, b"jpeg")}]

            def load():
                start.wait(timeout=3)
                return media_scratch.frames(root / "frames", str(source), 2)

            with patch.object(media_scratch.video, "extract_frames", side_effect=extract) as render, \
                 ThreadPoolExecutor(max_workers=2) as pool:
                first, second = pool.submit(load), pool.submit(load)
                try:
                    self.assertTrue(generating.wait(timeout=3))
                    self.assertFalse(first.done() or second.done())
                finally:
                    release.set()
                self.assertEqual(first.result(timeout=3), second.result(timeout=3))
            self.assertEqual(render.call_count, 1)

    def test_audio_disk_cache_survives_memory_eviction_and_checks_file_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "recording.wav"
            path.write_bytes(b"audio")
            value = {"duration": 3, "peaks": [-0.25, 0.25]}
            with patch.object(audio_waveform, "_compute", return_value=value) as render:
                self.assertEqual(audio_waveform.waveform(str(path), root / "waves"), value)
                with audio_waveform._LOCK:
                    audio_waveform._CACHE.clear()
                self.assertEqual(audio_waveform.waveform(str(path), root / "waves"), value)
                path.write_bytes(b"audio changed")
                self.assertEqual(audio_waveform.waveform(str(path), root / "waves"), value)
                self.assertEqual(render.call_count, 2)
