"""截图库跨库搜索 / OCR 回填候选测试。

愿景：所有截图、屏幕记忆帧自动 OCR 进 FTS——"凭记忆搜图里的一句话能找到那张图"。
这里验证两个焊接点：
1. /api/snips?q= 同时命中截图与屏幕记忆帧（frames 伴随载荷）；
2. ocr_backlog_ids 只挑 off/pending/error 且仍有文件的帧（game/skip 是有意跳过）。
"""
import os
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.storage import Storage  # noqa: E402

TOKEN = "quarterly-bugdet-Q7"     # 跨库检索用词（足够独特）
NOW_MS = 1_760_000_000_000


class SnipsCrossSearchTest(unittest.TestCase):
    """一句话同时找到截图与记忆帧。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        self.tmp.cleanup()

    def test_search_hits_both_snips_and_frames(self):
        fid = self.storage.add_screen_frame(
            NOW_MS, "2026-10-05", "chrome", "季度预算表 - 网页",
            "memory/frames/x.jpg", "0" * 16, "pending")
        self.storage.update_frame_ocr(fid, f"会议纪要提到 {TOKEN} 的口径", 30, "done")
        self.storage.add_snip(NOW_MS + 1, "snip-1.png", "snips/a.png", 123,
                              f"截图里有 {TOKEN} 字样", 20, "done")

        status, data = self.api.handle("GET", "/api/snips", {"q": [TOKEN]}, {})
        self.assertEqual(status, 200)
        self.assertEqual(data["total"], 1)
        self.assertIn(TOKEN, data["items"][0]["text"])
        # 跨库载荷：记忆帧也命中，且给到命中摘录
        self.assertIn("frames", data)
        self.assertGreaterEqual(data["frames"]["total"], 1)
        hit = data["frames"]["items"][0]
        self.assertEqual(hit["id"], fid)
        self.assertIn(TOKEN, hit["excerpt"])
        self.assertEqual(hit["app"], "chrome")

    def test_browse_mode_has_no_frames_payload(self):
        self.storage.add_snip(NOW_MS, "s.png", "snips/b.png", 1, "别的文字", 0)
        status, data = self.api.handle("GET", "/api/snips", {"q": [""]}, {})
        self.assertEqual(status, 200)
        self.assertNotIn("frames", data)


class OcrBacklogTest(unittest.TestCase):
    """回填候选：只挑 off / pending / error 且仍有文件的帧。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.storage.close()
        self.tmp.cleanup()

    def test_backlog_filters_states_and_missing_files(self):
        def frame(state, file="memory/frames/f.jpg"):
            fid = self.storage.add_screen_frame(
                NOW_MS, "2026-10-05", "app", "t", file, "0" * 16, state)
            return fid

        done = frame("done")
        game = frame("game")
        skip = frame("skip")
        nofile = frame("off", file="")            # 文件已被保留期清理
        off = frame("off")
        pending = frame("pending")
        error = frame("error")

        got = {r["id"] for r in self.storage.ocr_backlog_ids(50)}
        self.assertIn(off, got)
        self.assertIn(pending, got)
        self.assertIn(error, got)
        self.assertNotIn(done, got)
        self.assertNotIn(game, got)     # 有意跳过（游戏帧），不回填
        self.assertNotIn(skip, got)     # 用户关了 OCR，不回填
        self.assertNotIn(nofile, got)   # 无文件可识别

    def test_backlog_limit_ordered_newest_first(self):
        for i in range(6):
            self.storage.add_screen_frame(
                NOW_MS + i, "2026-10-05", "app", "t", f"memory/frames/{i}.jpg",
                "0" * 16, "off")
        got = [r["id"] for r in self.storage.ocr_backlog_ids(4)]
        self.assertEqual(len(got), 4)
        self.assertEqual(got, sorted(got, reverse=True))   # ts 倒序 → id 倒序


if __name__ == "__main__":
    unittest.main()
