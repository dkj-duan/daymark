"""自动长截图的采样节奏和滚轮参数，测试不移动真实鼠标。"""
import ctypes
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from vigil.tools.snip_scroll_auto import AutoScroll, _wheel_params, bind_scroll_target


class AutoScrollTest(unittest.TestCase):
    def setUp(self):
        self.auto = AutoScroll()
        self.scroll = Mock()
        self.auto.start()

    def test_waits_for_baseline_and_confirmation_between_steps(self):
        self.assertEqual(self.auto.prepare_capture(self.scroll), 0)
        self.scroll.assert_not_called()
        self.auto.observe("ok")
        self.assertGreater(self.auto.prepare_capture(self.scroll), 0)
        self.assertEqual(self.auto.prepare_capture(self.scroll), 0)
        self.scroll.assert_called_once()
        self.auto.observe("ok")
        self.assertGreater(self.auto.prepare_capture(self.scroll), 0)
        self.assertEqual(self.scroll.call_count, 2)

    def test_same_picture_is_sampled_again_without_more_wheel_events(self):
        self.auto.observe("unchanged")
        self.auto.prepare_capture(self.scroll)
        for _ in range(2):
            delay, hint = self.auto.observe("unchanged")
            self.assertGreater(delay, 0)
            self.assertIsNone(hint)
            self.assertEqual(self.auto.prepare_capture(self.scroll), 0)
        delay, hint = self.auto.observe("unchanged")
        self.assertFalse(self.auto.is_running)
        self.assertIsNone(delay)
        self.assertIn("画面已停止滚动", hint)
        self.scroll.assert_called_once()

    def test_transient_still_frame_can_catch_up(self):
        self.auto.observe("unchanged")
        self.auto.prepare_capture(self.scroll)
        self.auto.observe("unchanged")
        self.auto.observe("ok")
        self.assertGreater(self.auto.prepare_capture(self.scroll), 0)
        self.assertTrue(self.auto.is_running)
        self.assertEqual(self.scroll.call_count, 2)

    def test_rejected_frame_pauses_and_requires_a_new_baseline_to_resume(self):
        self.auto.observe("ok")
        self.auto.prepare_capture(self.scroll)
        self.auto.observe("error")
        self.assertFalse(self.auto.is_running)
        self.auto.start()
        self.assertEqual(self.auto.prepare_capture(self.scroll), 0)
        self.scroll.assert_called_once()

    def test_pausing_prevents_a_prepared_step_from_scrolling(self):
        self.auto.observe("ok")
        self.auto.pause()
        self.assertEqual(self.auto.prepare_capture(self.scroll), 0)
        self.scroll.assert_not_called()


class WheelParameterTest(unittest.TestCase):
    def test_negative_coordinates_and_wheel_direction_are_preserved(self):
        wparam, lparam = _wheel_params(-1200, -44)
        self.assertEqual(wparam, 0xFF880000)
        self.assertEqual(lparam & 0xFFFFFFFF, 0xFFD4FB50)

    def test_coordinate_out_of_range_is_reported(self):
        with self.assertRaises(OSError):
            _wheel_params(40000, 200)


@unittest.skipUnless(sys.platform == "win32", "需要 Win32 类型")
class WheelTargetTest(unittest.TestCase):
    def test_replacement_window_does_not_receive_wheel_message(self):
        user32 = SimpleNamespace(WindowFromPoint=Mock(side_effect=(40, 40, 70)),
                                 GetWindowThreadProcessId=Mock(return_value=29),
                                 PostMessageW=Mock(return_value=True))
        with patch.object(ctypes, "windll", SimpleNamespace(user32=user32)):
            scroll = bind_scroll_target((-1200, 80, -1000, 280))
        scroll()
        with self.assertRaisesRegex(OSError, "窗口已变化"):
            scroll()
        wparam, lparam = _wheel_params(-1100, 180)
        user32.PostMessageW.assert_called_once_with(40, 0x020A, wparam, lparam)
