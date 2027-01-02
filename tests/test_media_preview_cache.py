from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tempfile
import threading
import time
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

    def test_audio_disk_cache_survives_memory_eviction_warms_memory_and_checks_version(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            waves_root = root / "waves"
            path = root / "recording.wav"
            path.write_bytes(b"audio")
            value = {"duration": 3, "peaks": [-0.25, 0.25]}
            with patch.object(audio_waveform, "_compute", return_value=value) as render:
                self.assertEqual(audio_waveform.waveform(str(path), waves_root), value)
                with audio_waveform._LOCK:
                    audio_waveform._CACHE.clear()
                self.assertEqual(audio_waveform.waveform(str(path), waves_root), value)
                # Disk hit should warm in-memory cache so deleting disk files still hits memory.
                for peaks in waves_root.rglob("peaks.json"):
                    peaks.unlink()
                self.assertEqual(audio_waveform.waveform(str(path), waves_root), value)
                self.assertEqual(render.call_count, 1)
                path.write_bytes(b"audio changed")
                self.assertEqual(audio_waveform.waveform(str(path), waves_root), value)
                self.assertEqual(render.call_count, 2)

    def test_audio_adaptive_column_count_scales_with_duration(self):
        self.assertEqual(audio_waveform._column_count(60), audio_waveform._COLUMNS)
        self.assertEqual(audio_waveform._column_count(600), 2400)
        self.assertEqual(audio_waveform._column_count(3600), audio_waveform._MAX_COLUMNS)

    def test_audio_shared_buckets_prune_per_file_not_whole_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            imports = tmp / "audio-results" / "imports"
            ncm = tmp / "audio-results" / "ncm"
            imports.mkdir(parents=True)
            ncm.mkdir(parents=True)

            expired_import = imports / "old.mp3"
            fresh_import = imports / "fresh.mp3"
            expired_ncm = ncm / "old-12345678.mp3"
            fresh_ncm = ncm / "fresh-87654321.mp3"
            for f in (expired_import, fresh_import, expired_ncm, fresh_ncm):
                f.write_bytes(b"audio-bytes")

            old = time.time() - media_scratch.TTL - 60
            os.utime(expired_import, (old, old))
            os.utime(expired_ncm, (old, old))
            os.utime(imports, (old, old))
            os.utime(ncm, (old, old))

            media_scratch.cleanup(tmp)
            self.assertFalse(expired_import.exists())
            self.assertFalse(expired_ncm.exists())
            self.assertTrue(fresh_import.exists())
            self.assertTrue(fresh_ncm.exists())

            # Touching a file inside imports refreshes its mtime so it survives cleanup.
            os.utime(fresh_import, (old, old))
            media_scratch.touch_source(tmp / "audio-results", fresh_import)
            media_scratch.cleanup(tmp)
            self.assertTrue(fresh_import.exists())
