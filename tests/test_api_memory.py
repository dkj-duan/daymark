"""api_memory 路由契约：状态形状、暂停开关、检索分页、活动日视图、清空、设置往返。"""
import datetime
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage, now_ms


class MemoryApiTest(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self._td.name, "v.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        self._td.cleanup()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def _frame(self, i, app="chrome", title="文档", text="", ts=None):
        ts = ts or (now_ms() - i * 1000)
        fid = self.storage.add_screen_frame(ts, "2026-10-03", app, title, "", f"{i:016x}")
        if text:
            self.storage.update_frame_ocr(fid, text, 3, "done")
        return fid

    def test_status_shape(self):
        status, data = self.call("GET", "/api/memory/status")
        self.assertEqual(status, 200)
        for key in ("screen_enabled", "activity_enabled", "paused", "interval_sec",
                    "excluded_apps", "image_keep_days"):
            self.assertIn(key, data["config"])
        for key in ("screen_running", "activity_running", "stats", "pending_ocr"):
            self.assertIn(key, data["runtime"])
        self.assertIn("frames", data)
        self.assertIn("ocr_available", data)

    def test_pause_roundtrip(self):
        _, data = self.call("GET", "/api/memory/status")
        self.assertFalse(data["config"]["paused"])
        status, data = self.call("POST", "/api/memory/pause", {"paused": True})
        self.assertEqual((status, data["paused"]), (200, True))
        _, data = self.call("GET", "/api/memory/status")
        self.assertTrue(data["config"]["paused"])
        self.call("POST", "/api/memory/pause", {"paused": False})

    def test_search_snippet_and_paging(self):
        t0 = now_ms()
        self._frame(1, text="今天讨论了屏幕记忆的存储方案与检索口径")
        self._frame(2, app="code", title="memory_tools.py")
        status, data = self.call("GET", "/api/memory/search",
                                 query={"q": ["屏幕记忆"], "days": ["7"]})
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 1)
        item = data["items"][0]
        self.assertIn("snippet", item)
        self.assertIn("屏幕记忆", item["snippet"])
        self.assertFalse(item["has_image"])
        # 浏览模式（q 为空）按时间倒序
        _, data = self.call("GET", "/api/memory/search", query={"q": [""]})
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["items"][0]["ts"], t0 - 1000)
    def test_frame_detail_and_404(self):
        fid = self._frame(1, text="完整文本")
        status, data = self.call("GET", f"/api/memory/frame/{fid}")
        self.assertEqual(status, 200)
        self.assertEqual(data["frame"]["text"], "完整文本")
        with self.assertRaises(ApiError):
            self.call("GET", "/api/memory/frame/9999")

    def test_apps_endpoint(self):
        self._frame(1, app="chrome")
        self._frame(2, app="chrome")
        _, data = self.call("GET", "/api/memory/apps")
        self.assertEqual(data["apps"][0]["app"], "chrome")

    def test_activity_day_and_range(self):
        day = datetime.date.today().strftime("%Y-%m-%d")
        self.storage.add_activity_events([
            {"day": day, "start_ts": now_ms() - 3600000, "end_ts": now_ms() - 3000000,
             "app": "code", "title": "a.py", "seconds": 600},
        ])
        status, data = self.call("GET", "/api/memory/activity/day", query={"date": [day]})
        self.assertEqual(status, 200)
        self.assertEqual(data["total_ms"], 600000)
        self.assertEqual(data["apps"][0]["app"], "code")
        self.assertEqual(len(data["hourly"]), 24)
        self.assertEqual(sum(data["hourly"]), 600000)
        _, data = self.call("GET", "/api/memory/activity/range", query={"days": ["7"]})
        self.assertEqual(len(data["days"]), 7)
        self.assertEqual(data["days"][-1]["seconds"], 600)

    def test_clear_scopes(self):
        self._frame(1)
        day = datetime.date.today().strftime("%Y-%m-%d")
        self.storage.add_activity_events([
            {"day": day, "start_ts": 1000, "end_ts": 2000, "app": "a", "title": "", "seconds": 1},
        ])
        with self.assertRaises(ApiError):
            self.call("POST", "/api/memory/clear", {"scope": "nope"})
        status, data = self.call("POST", "/api/memory/clear", {"scope": "all"})
        self.assertEqual((status, data["frames"], data["activity"]), (200, 1, 1))

    def test_settings_roundtrip_and_clamps(self):
        _, data = self.call("GET", "/api/settings")
        self.assertIn("memory", data)
        self.assertEqual(data["memory"]["interval_sec"], 120)      # 默认 2 分钟
        self.assertFalse(data["memory"]["screen_enabled"])         # 两项采集默认都关
        self.assertFalse(data["memory"]["activity_enabled"])
        self.assertEqual(data["memory"]["image_keep_days"], 1)     # 默认只留 1 天
        self.assertEqual(data["memory"]["text_keep_days"], 1)
        self.assertEqual(data["memory"]["activity_keep_days"], 1)
        status, _ = self.call("POST", "/api/settings", {"memory": {
            "screen_enabled": False,
            "interval_sec": 999,          # 越界 → 钳到 300
            "ocr_game_skip": False,
            "excluded_apps": ["1Password", "  ", "银行"],
            "paused": True,
        }})
        self.assertEqual(status, 200)
        _, data = self.call("GET", "/api/settings")
        self.assertFalse(data["memory"]["screen_enabled"])
        self.assertTrue(data["memory"]["paused"])
        self.assertFalse(data["memory"]["ocr_game_skip"])
        self.assertEqual(data["memory"]["interval_sec"], 300)
        self.assertEqual(data["memory"]["excluded_apps"], ["1Password", "银行"])


if __name__ == "__main__":
    unittest.main()
