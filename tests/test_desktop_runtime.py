"""desktop_runtime：主窗口尺寸自适应（fit_window 纯规则 + pick 兜底）。"""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.desktop.runtime import fit_window, pick_main_window_size


class FitWindowTest(unittest.TestCase):
    """fit_window：大屏顶格、小屏等比缩、下限抬升不超界。"""

    def test_large_screen_keeps_pref(self):
        # 2K 工作区：直接用期望 1600x1000
        self.assertEqual(fit_window(1600, 1000, 2560, 1360), (1600, 1000))

    def test_1080p_workarea(self):
        # 1920x1040 工作区（1080p 减任务栏）：宽够、高略收
        w, h = fit_window(1600, 1000, 1920, 1040)
        self.assertEqual(w, 1600)
        self.assertEqual(h, 977)          # 1040 × 0.94

    def test_small_768_screen_shrinks(self):
        # 1366x728 工作区：宽 92% 收、高低于下限 → 抬到 95% 而非死守 720
        w, h = fit_window(1600, 1000, 1366, 728)
        self.assertEqual(w, 1256)         # 1366 × 0.92
        self.assertEqual(h, 691)          # 728 × 0.95 < min_h(720)
        self.assertLessEqual(h, 728)

    def test_tiny_screen_never_overflows(self):
        # 超小工作区：下限也放不下 → 贴 95%，绝不超出工作区
        w, h = fit_window(1600, 1000, 1024, 600)
        self.assertLessEqual(w, 1024)
        self.assertLessEqual(h, 600)
        self.assertLessEqual(w, int(1024 * 0.95) + 1)
        self.assertLessEqual(h, int(600 * 0.95) + 1)

    def test_never_exceeds_workarea_any_size(self):
        for work_w, work_h in ((3840, 2000), (1920, 1040), (1366, 728),
                               (1280, 640), (1024, 600), (800, 500)):
            w, h = fit_window(1600, 1000, work_w, work_h)
            self.assertLessEqual(w, work_w, (work_w, work_h))
            self.assertLessEqual(h, work_h, (work_w, work_h))
            self.assertGreaterEqual(w, 640)
            self.assertGreaterEqual(h, 480)


class PickMainSizeTest(unittest.TestCase):
    def test_fallback_when_screen_unknown(self):
        with mock.patch("vigil.desktop.runtime._work_area_logical",
                        return_value=(0, 0)):
            self.assertEqual(pick_main_window_size(1600, 1000), (1600, 1000))

    def test_uses_workarea_when_available(self):
        with mock.patch("vigil.desktop.runtime._work_area_logical",
                        return_value=(1366, 728)):
            w, h = pick_main_window_size()
            self.assertEqual(w, 1256)
            self.assertEqual(h, 691)


if __name__ == "__main__":
    unittest.main()
