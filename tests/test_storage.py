"""存储层单元测试。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.storage import STATUS_DOWN, STATUS_UP, Storage


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.db = Storage(":memory:")

    def tearDown(self):
        self.db.close()

    def test_monitor_crud(self):
        mid = self.db.add_monitor("百度", "http", "https://www.baidu.com",
                                  {"interval": 30, "keyword": "baidu"})
        m = self.db.get_monitor(mid)
        self.assertEqual(m["name"], "百度")
        self.assertEqual(m["config"]["interval"], 30)
        self.assertTrue(m["notify"] and m["active"])

        self.db.update_monitor(mid, name="Baidu", config={"interval": 10}, notify=False, active=False)
        m = self.db.get_monitor(mid)
        self.assertEqual(m["name"], "Baidu")
        self.assertEqual(m["config"]["interval"], 10)
        self.assertFalse(m["notify"] or m["active"])

        self.db.insert_heartbeat(mid, 1000, STATUS_UP, 12.0, "ok")
        self.db.open_incident(mid, 1000, "x")
        self.db.delete_monitor(mid)
        self.assertIsNone(self.db.get_monitor(mid))
        self.assertEqual(self.db.recent_beats(mid, 10), [])
        self.assertEqual(self.db.incidents(mid), [])

    def test_list_monitors(self):
        self.db.add_monitor("a", "http", "http://a/", {})
        self.db.add_monitor("b", "tcp", "b:80", {})
        names = [m["name"] for m in self.db.list_monitors()]
        self.assertEqual(names, ["a", "b"])

    def test_heartbeats_range_and_order(self):
        mid = self.db.add_monitor("m", "http", "http://x/", {})
        for t, st in [(100, STATUS_UP), (200, STATUS_DOWN), (300, STATUS_UP), (400, STATUS_UP)]:
            self.db.insert_heartbeat(mid, t, st, 10.0, "")
        rows = self.db.get_heartbeats(mid, since=150, until=350)
        self.assertEqual([r["time"] for r in rows], [200, 300])
        self.assertEqual(rows[0]["status"], STATUS_DOWN)
        recent = self.db.recent_beats(mid, 2)
        self.assertEqual([r["time"] for r in recent], [300, 400])  # 升序

    def test_uptime(self):
        mid = self.db.add_monitor("m", "http", "http://x/", {})
        for t, st in [(100, STATUS_UP), (200, STATUS_UP), (300, STATUS_UP), (400, STATUS_DOWN)]:
            self.db.insert_heartbeat(mid, t, st, 10.0, "")
        self.assertAlmostEqual(self.db.uptime_map(0)[mid], 75.0)

    def test_incidents(self):
        mid = self.db.add_monitor("m", "http", "http://x/", {})
        self.db.open_incident(mid, 1000, "挂了")
        inc = self.db.incidents(mid)[0]
        self.assertIsNone(inc["end_time"])
        self.assertEqual(self.db.open_incident_map(), {mid: 1000})
        dur = self.db.close_incidents(mid, 4000)
        self.assertEqual(dur, 3000)
        self.assertIsNone(self.db.close_incidents(mid, 5000))  # 没有进行中的了

    def test_recent_beats_all(self):
        a = self.db.add_monitor("a", "http", "http://a/", {})
        b = self.db.add_monitor("b", "tcp", "b:1", {})
        for t in range(5):
            self.db.insert_heartbeat(a, t, STATUS_UP, 1.0, "")
        for t in range(3):
            self.db.insert_heartbeat(b, t, STATUS_DOWN, 0.0, "x")
        grouped = self.db.recent_beats_all(2)
        self.assertEqual([r["time"] for r in grouped[a]], [3, 4])
        self.assertEqual([r["time"] for r in grouped[b]], [1, 2])

    def test_prune(self):
        mid = self.db.add_monitor("m", "http", "http://x/", {})
        self.db.insert_heartbeat(mid, 100, STATUS_UP, 1.0, "")
        self.db.insert_heartbeat(mid, 10_000, STATUS_UP, 1.0, "")
        n = self.db.prune_heartbeats(1000)
        self.assertEqual(n, 1)
        self.assertEqual(len(self.db.recent_beats(mid, 10)), 1)

    def test_settings(self):
        self.assertIsNone(self.db.get_setting("nope"))
        self.assertEqual(self.db.get_setting("nope", 42), 42)
        self.db.set_setting("notify", {"toast": True, "webhooks": []})
        self.assertEqual(self.db.get_setting("notify"), {"toast": True, "webhooks": []})
        self.db.set_setting("retention_days", 7)
        self.assertEqual(self.db.get_setting("retention_days"), 7)


if __name__ == "__main__":
    unittest.main()
