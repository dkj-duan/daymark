"""跟随轨迹、状态、边界及真实成片回归。"""
import unittest
from unittest.mock import patch

from vigil.record_tools import recorder, toolbar, zoom
from vigil.settings_contract import record_view


class FollowZoomTest(unittest.TestCase):
    def test_no_click_no_zoom(self):
        track = zoom.ZoomTrack(0)
        for i in range(30):
            track.sample(i/30, 200, (i/30, .3), False)
        track.sample(1, 200, None, True)
        track.sample(2, 0, (.5, .5), True)
        self.assertEqual(track.frames, [])
        self.assertEqual(track.at(3), zoom.FULL)

    def test_click_smooth_follow_and_idle_return(self):
        track = zoom.ZoomTrack(0)
        for i in range(160):
            pos = (.1, .1) if i < 30 else (.97, .98)
            track.sample(i/30, 200, pos, i == 0)
            x, y, size = track.view
            self.assertGreaterEqual(min(x, y), 0)
            self.assertLessEqual(max(x, y)+size, 1.000001)
        self.assertTrue(.5 < track.at(.17)[2] < 1)
        self.assertEqual(track.at(.9), (0, 0, .5))
        self.assertTrue(0 < track.at(1.04)[0] < .5)
        self.assertAlmostEqual(track.at(2)[0], .5, places=4)
        self.assertEqual(track.at(4), zoom.FULL)
        track.sample(99, 250, (.5, .5), True)
        track.sample(99.4, 250, (.5, .5), False)
        self.assertEqual(track.at(60), zoom.FULL)

    def test_settings_and_live_api(self):
        self.assertEqual(record_view({"zoom_percent": 250})["zoom_percent"], 250)
        self.assertEqual(record_view({"zoom_percent": 400})["zoom_percent"], 0)
        with patch.object(recorder, "_st", dict(state="paused", zoom_available=True)):
            self.assertEqual(recorder.set_zoom(150)["zoom_percent"], 150)
            with self.assertRaises(recorder.RecordError):
                recorder.set_zoom(-1)
            recorder._st["state"] = "idle"
            with self.assertRaises(recorder.RecordError):
                recorder.set_zoom(200)

    def test_resume_resets_and_maps_media_time(self):
        first, second = zoom.ZoomTrack(0), zoom.ZoomTrack(2)
        first.duration, second.duration = 6, 2
        times = list(zoom._timeline([("seg-000.mp4", 3), ("seg-001.mp4", 1),
                                     ("seg-002.mp4", 2)], [first, second]))
        self.assertEqual(times[1][2:], (first, 3.0, 1.5))
        self.assertEqual(times[2][2:], (second, 0.0, 1.0))

    def test_toolbar_hits_do_not_overlap(self):
        self.assertEqual(toolbar.hit(60, 26), "")
        self.assertEqual(toolbar.hit(180, 26), "zoom")
        self.assertEqual(toolbar.hit(250, 26), "pause")
        self.assertEqual(toolbar.hit(341, 26), "stop")
        self.assertEqual(toolbar.hit(341, 3), "")
