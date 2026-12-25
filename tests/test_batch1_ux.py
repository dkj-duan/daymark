"""Tests for Batch 1 UX upgrades: Focus DND, recording auto-silence, and nav-badges."""
import unittest
from unittest.mock import patch

from vigil import notify
from vigil.api import Api, ApiError
from vigil.storage import Storage


class Batch1UxTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.addCleanup(self.storage.close)
        self.api = Api(self.storage, None, None)
        notify.set_dnd(0)
        self.addCleanup(lambda: notify.set_dnd(0))

    def test_dnd_api_and_dispatch_silencing(self):
        st, d = self.api.handle("GET", "/api/notices/dnd", {}, {})
        self.assertEqual(st, 200)
        self.assertFalse(d["active"])

        st, d = self.api.handle("POST", "/api/notices/dnd", {}, {"minutes": 30})
        self.assertEqual(st, 200)
        self.assertTrue(d["active"])
        self.assertTrue(d["silenced"])
        self.assertGreater(d["remaining_sec"], 1700)

        with self.assertRaises(ApiError) as err:
            self.api.handle("POST", "/api/notices/dnd", {}, {"minutes": 9999})
        self.assertEqual(err.exception.status, 400)

        called = []
        n = notify.Notifier(self.storage, desktop_popup=lambda *a, **kw: called.append(a) or True)
        res = n.dispatch({"name": "任务"}, "remind", "测试静默", settings={"desktop_popup": True, "toast": True})
        self.assertEqual(called, [])
        self.assertEqual(res[0], ("popup", "silenced:dnd"))

        # Test notifications bypass DND so settings verification still works
        res_test = n.dispatch({"name": "测试"}, "test", "", settings={"desktop_popup": True, "toast": True})
        self.assertEqual(len(called), 1)
        self.assertEqual(res_test[0], ("popup", "ok"))

    def test_recording_auto_silences_desktop_popup(self):
        called = []
        n = notify.Notifier(self.storage, desktop_popup=lambda *a, **kw: called.append(a) or True)
        with patch.object(notify, "_is_recording", return_value=True):
            st = notify.dnd_status()
            self.assertTrue(st["recording_silent"])
            self.assertTrue(st["silenced"])
            res = n.dispatch({"name": "站"}, "down", "timeout", settings={"desktop_popup": True, "toast": True})
        self.assertEqual(called, [])
        self.assertEqual(res[0], ("popup", "silenced:recording"))

    def test_nav_badges_aggregates_counts(self):
        self.storage.add_inbox_item("quick", "待整理条目", "内容", "", [])
        self.storage.add_todo("今日任务")
        self.storage.add_media_task("a" * 32, "video", "compress", {}, "demo.mp4")
        st, d = self.api.handle("GET", "/api/nav-badges", {}, {})
        self.assertEqual(st, 200)
        self.assertEqual(d["inbox_pending"], 1)
        self.assertEqual(d["media_active"], 1)
        self.assertIn("dnd", d)
        self.assertIn("incidents", d)


if __name__ == "__main__":
    unittest.main()
