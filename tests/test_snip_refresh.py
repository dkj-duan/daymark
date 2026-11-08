"""截图拖动刷新：合并事件、松手落点及取消。"""
import unittest
from vigil.tools.snip_refresh import CoalescedRefresh


class Scheduler:
    def __init__(self):
        self.jobs = {}
        self.next = 0

    def after(self, delay, callback):
        self.next += 1
        self.jobs[self.next] = callback
        return self.next

    def after_cancel(self, timer):
        del self.jobs[timer]

    def run(self):
        jobs, self.jobs = self.jobs, {}
        for job in jobs.values():
            job()


class RefreshTest(unittest.TestCase):
    def test_bursts_render_latest_and_flush_final(self):
        root = Scheduler()
        selection = {'x': 0}
        rendered = []
        refresh = CoalescedRefresh(root, lambda: rendered.append(selection['x']))
        for x in range(100):
            selection['x'] = x
            refresh.request()
        self.assertEqual(len(root.jobs), 1)
        root.run()
        self.assertEqual(rendered, [99])
        selection['x'] = 120
        refresh.request()
        refresh.flush()
        self.assertEqual(rendered, [99, 120])
        self.assertFalse(root.jobs)

    def test_cancel_prevents_callback(self):
        root = Scheduler()
        rendered = []
        refresh = CoalescedRefresh(root, lambda: rendered.append(1))
        refresh.request()
        refresh.cancel()
        root.run()
        self.assertEqual(rendered, [])
