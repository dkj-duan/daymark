"""截图窗口快选：窗口矩形裁剪/坐标换算与 Z 序命中（不真枚举窗口）。"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import record_tools as RT
from vigil.tools import snip_windows as SW


class WindowCandidatesTest(unittest.TestCase):
    def _candidates(self, wins, rects, vx=0, vy=0, *, children=None, monitors=()):
        children = children or {}
        with mock.patch.object(RT, "list_windows", return_value=wins), \
                mock.patch.object(RT, "window_frame_rect", side_effect=rects.__getitem__), \
                mock.patch.object(RT, "window_rect", side_effect=rects.__getitem__), \
                mock.patch.object(RT, "monitors", return_value=monitors), \
                mock.patch.object(SW.sys, "platform", "win32"), \
                mock.patch.object(SW, "_chromium_viewports",
                                  side_effect=lambda hwnd: children.get(hwnd, [])):
            return SW.window_candidates(vx, vy, 1000, 800)

    def test_clip_offscreen_and_tiny(self):
        wins = [{"hwnd": 1, "title": "A"}, {"hwnd": 2, "title": "B"},
                {"hwnd": 3, "title": "off"}, {"hwnd": 4, "title": "tiny"}]
        rects = {
            1: {"x": 100, "y": 50, "w": 300, "h": 200},
            2: {"x": -50, "y": -20, "w": 100, "h": 100},
            3: {"x": 1200, "y": 0, "w": 100, "h": 100},
            4: {"x": 10, "y": 10, "w": 10, "h": 10},
        }
        out = self._candidates(wins, rects)
        self.assertEqual([w["hwnd"] for w in out], [1, 2])
        self.assertEqual(out[0], {"hwnd": 1, "title": "A",
                                  "x": 100, "y": 50, "w": 300, "h": 200})
        self.assertEqual(out[1], {"hwnd": 2, "title": "B",
                                  "x": 0, "y": 0, "w": 50, "h": 80})

    def test_virtual_origin_offset(self):
        # 副屏在主屏左侧/上方：vx/vy 为负，窗口矩形要换算成画布坐标
        out = self._candidates([{"hwnd": 1, "title": "A"}],
                               {1: {"x": -80, "y": -30, "w": 200, "h": 100}},
                               vx=-100, vy=-50)
        self.assertEqual((out[0]["x"], out[0]["y"]), (20, 20))

    def test_enumeration_failure_is_soft(self):
        with mock.patch.object(RT, "list_windows", side_effect=OSError("no")), \
                mock.patch.object(RT, "monitors", return_value=[]):
            self.assertEqual(SW.window_candidates(0, 0, 100, 100), [])

    def test_nested_viewport_is_clipped_and_full_window_webview_is_ignored(self):
        wins = [{"hwnd": 10, "title": "Browser"}, {"hwnd": 20, "title": "App"}]
        rects = {
            10: {"x": -90, "y": -20, "w": 500, "h": 400},
            11: {"x": -90, "y": 80, "w": 520, "h": 300},
            20: {"x": 0, "y": 450, "w": 300, "h": 300},
            21: {"x": 0, "y": 450, "w": 300, "h": 300},
        }
        browser, app = self._candidates(wins, rects, vx=-50, vy=-25,
                                        children={10: [11], 20: [21]})
        self.assertEqual(browser["children"], [{"hwnd": 11, "title": "内容区 · Browser",
                                                "x": 0, "y": 105, "w": 460, "h": 300}])
        self.assertNotIn("children", app)

    def test_desktop_hits_the_monitor_under_pointer(self):
        monitors = [{"x": -500, "y": 0, "w": 500, "h": 800},
                    {"x": 0, "y": 0, "w": 500, "h": 800}]
        candidates = self._candidates([], {}, vx=-500, monitors=monitors)
        primary = SW.window_at(candidates, 500, 790)
        secondary = SW.window_at(candidates, 499, 790)
        self.assertEqual((primary["x"], primary["w"]), (500, 500))
        self.assertEqual((secondary["x"], secondary["w"]), (0, 500))


class WindowAtTest(unittest.TestCase):
    def test_browser_content_cannot_steal_the_foreground_window(self):
        content = {"hwnd": 2, "x": 0, "y": 80, "w": 400, "h": 280}
        browser = {"hwnd": 1, "x": 0, "y": 0, "w": 400, "h": 360, "children": [content]}
        floating = {"hwnd": 3, "x": 70, "y": 130, "w": 200, "h": 100}
        screen = {"hwnd": None, "x": 0, "y": 0, "w": 400, "h": 400}
        wins = [floating, browser, screen]
        self.assertIs(SW.window_at(wins, 100, 160), floating)
        self.assertIs(SW.window_at(wins, 50, 80), content)
        self.assertIs(SW.window_at(wins, 50, 79), browser)
        self.assertIs(SW.window_at(wins, 50, 360), screen)

    def test_topmost_wins(self):
        top = {"hwnd": 1, "x": 0, "y": 0, "w": 100, "h": 100}
        bottom = {"hwnd": 2, "x": 0, "y": 0, "w": 200, "h": 200}
        wins = [top, bottom]
        self.assertIs(SW.window_at(wins, 50, 50), top)
        self.assertIs(SW.window_at(wins, 150, 150), bottom)
        self.assertIsNone(SW.window_at(wins, 500, 500))
