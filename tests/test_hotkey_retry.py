"""热键注册失败自动重试 + 状态上报 + 冲突跳过仍可经设置救回。"""
import os
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import hotkey
from vigil.hotkey import HotkeyListener
from vigil.storage import Storage


class _FakeImpl:
    """可控的注册实现：fail_times 次内 start() 返回失败。"""

    def __init__(self, combo, on_fire, fails=None):
        self.combo, self.on_fire = combo, on_fire
        self.stopped = 0
        self._fails = fails if fails is not None else {}

    def start(self):
        n = self._fails.get("n", 0)
        self._fails["n"] = n + 1
        return n >= self._fails.get("times", 0)

    def stop(self):
        self.stopped += 1


@unittest.skipIf(os.name != "nt", "仅 Windows（重试调度本身平台无关，但注册桩走 win 分支）")
class RetryTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self._td.name, "v.db"))
        self.storage.set_setting("app", {"hotkey": "ctrl+alt+h"})
        self._old_delays = HotkeyListener.RETRY_DELAYS
        HotkeyListener.RETRY_DELAYS = (0.05, 0.05, 0.1)

    def tearDown(self):
        HotkeyListener.RETRY_DELAYS = self._old_delays
        self.storage.close()
        self._td.cleanup()

    def _listener(self, fails):
        holder = {"fails": fails}
        return HotkeyListener(
            self.storage,
            config_fn=lambda s: (True, "ctrl+alt+h"),
            feature=hotkey.FEATURE_MAIN,
        ), holder

    def test_retry_until_registered(self):
        fails = {"times": 2}
        with patch.object(hotkey, "_WinHotkeyThread",
                          side_effect=lambda c, f: _FakeImpl(c, f, fails)):
            listener, _ = self._listener(fails)
            listener.start()
            self.assertFalse(listener.registered)      # 首次失败
            self.assertIsNotNone(listener._retry_timer)  # 已排重试
            deadline = time.time() + 3
            while not listener.registered and time.time() < deadline:
                time.sleep(0.02)
            self.assertTrue(listener.registered)        # 第 3 次成功
            self.assertEqual(listener.combo, "ctrl+alt+h")
            listener.stop()
            self.assertFalse(listener.registered)

    def test_disabled_never_retries(self):
        listener = HotkeyListener(self.storage, config_fn=lambda s: (False, "ctrl+alt+h"))
        with patch.object(hotkey, "_WinHotkeyThread") as mk:
            listener.start()
            mk.assert_not_called()
            self.assertIsNone(listener._retry_timer)

    def test_state_shape(self):
        st = HotkeyListener(self.storage, config_fn=lambda s: (True, "ctrl+alt+h"),
                            feature=hotkey.FEATURE_MAIN).state()
        self.assertEqual(st["label"], "主面板")
        self.assertEqual(st["combo"], "ctrl+alt+h")
        self.assertIn(st["registered"], (True, False))
        self.assertFalse(st["retrying"])
        self.assertTrue(st["enabled"])


class ApiStatusTest(unittest.TestCase):
    def setUp(self):
        import threading as _th
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        self._td = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self._td.name, "v.db"))
        self.scheduler = Scheduler(self.storage, Notifier(self.storage), _th.Event())
        self.api = Api(self.storage, self.scheduler, Notifier(self.storage), self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        self._td.cleanup()

    def test_status_endpoint(self):
        class FakeListener:
            def state(self):
                return {"label": "主面板", "combo": "ctrl+alt+h", "enabled": True,
                        "registered": False, "retrying": True}

        self.api.hotkey_listeners = [FakeListener()]
        status, data = self.api.handle("GET", "/api/hotkeys/status", {}, {})
        self.assertEqual(status, 200)
        self.assertEqual(len(data["hotkeys"]), 1)
        self.assertFalse(data["hotkeys"][0]["registered"])
        self.assertTrue(data["hotkeys"][0]["retrying"])
        # 没有全局热键注入（浏览器模式）返回空
        self.api.hotkey_listeners = []
        status, data = self.api.handle("GET", "/api/hotkeys/status", {}, {})
        self.assertEqual(data["hotkeys"], [])


if __name__ == "__main__":
    unittest.main()
