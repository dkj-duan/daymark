"""memory_tools 纯逻辑单测：dhash 去重、区间合并、聚合、排除匹配、保留期清理。"""
import importlib.util
import os
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 缺可选依赖时整文件 skip（详见 test_face_restorer 的说明）
if importlib.util.find_spec("PIL") is None:
    raise unittest.SkipTest("本机未安装 Pillow")

from PIL import Image  # noqa: E402

from vigil import memory_tools as mt
from vigil.storage import Storage


def _solid(w, h, color):
    return Image.new("RGB", (w, h), color)


class DhashTest(unittest.TestCase):
    def test_same_image_same_hash(self):
        a = _solid(200, 120, (10, 20, 30))
        self.assertEqual(mt.dhash(a), mt.dhash(a))

    def test_gradient_direction(self):
        """梯度方向相反的两张图哈希应完全翻转（距离 64，远超去重阈值）：
        dhash 只比水平相邻像素，纵向渐变与纯色一样全 0，不能拿来当对照。"""
        w, h = 64, 64
        inc = Image.new("RGB", (w, h))
        dec = Image.new("RGB", (w, h))
        for x in range(w):
            for y in range(h):
                inc.putpixel((x, y), (x * 4, x * 4, x * 4))
                dec.putpixel((x, y), (255 - x * 4,) * 3)
        self.assertEqual(mt.hamming_hex(f"{mt.dhash(inc):016x}",
                                        f"{mt.dhash(dec):016x}"), 64)

    def test_tiny_change_below_threshold(self):
        """纯色画面上一个小色块：与原图距离应在常见阈值内（判定未变）。"""
        base = _solid(300, 200, (80, 80, 80))
        tweaked = base.copy()
        for x in range(10, 30):
            for y in range(10, 20):
                tweaked.putpixel((x, y), (120, 120, 120))
        d = mt.hamming_hex(f"{mt.dhash(base):016x}", f"{mt.dhash(tweaked):016x}")
        self.assertLessEqual(d, 8)

    def test_hamming_bad_value(self):
        self.assertEqual(mt.hamming_hex("zz", "00"), 64)


class ActivityTrackerTest(unittest.TestCase):
    def test_merge_and_close(self):
        t = mt.ActivityTracker()
        ev = t.observe("chrome", "文档 A", 1000)
        self.assertEqual(ev, [])
        ev = t.observe("chrome", "文档 A", 6000)
        self.assertEqual(ev, [])           # 同键延长，不关闭
        ev = t.observe("code", "a.py", 7000)
        self.assertEqual(len(ev), 1)       # 换应用 → 关闭上一段
        self.assertEqual(ev[0]["app"], "chrome")
        self.assertEqual(ev[0]["seconds"], 5)
        # close 用最后一次采样时刻收尾（空闲检测晚于真实活动，不能把空闲也计时）
        ev = t.observe("code", "a.py", 8000)
        self.assertEqual(ev, [])
        ev = t.close(30000)
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["app"], "code")
        self.assertEqual(ev[0]["seconds"], 1)

    def test_short_fragment_dropped(self):
        t = mt.ActivityTracker()
        t.observe("a", "x", 1000)
        ev = t.observe("b", "y", 1500)     # a 段只有 0.5s，不落库
        self.assertEqual(ev, [])
        self.assertEqual(t.close(), [])

    def test_title_change_splits(self):
        t = mt.ActivityTracker()
        t.observe("chrome", "页 1", 1000)
        t.observe("chrome", "页 1", 2000)
        ev = t.observe("chrome", "页 2", 3000)
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["title"], "页 1")
        self.assertEqual(ev[0]["seconds"], 1)


class AggregateTest(unittest.TestCase):
    def _row(self, s, e, app, title="t"):
        import datetime
        return {"day": datetime.datetime.fromtimestamp(s / 1000).strftime("%Y-%m-%d"),
                "start_ts": s, "end_ts": e, "app": app, "title": title, "seconds": (e - s) // 1000}

    def test_basic(self):
        base = 1760000000000  # 整分起点
        rows = [
            self._row(base, base + 600000, "code"),
            self._row(base + 600000, base + 900000, "chrome", "搜索"),
            self._row(base + 3600000, base + 3900000, "chrome", "搜索"),
        ]
        agg = mt.aggregate_activity(rows)
        self.assertEqual(agg["total_ms"], 600000 + 300000 + 300000)
        self.assertEqual(agg["apps"][0]["app"], "code")     # 10 分钟排第一
        self.assertEqual(len(agg["apps"]), 2)
        self.assertEqual(agg["apps"][1]["pct"], 50.0)
        # 跨小时边界拆分：600s 在起始小时、0s 溢出
        self.assertEqual(sum(agg["hourly"]), agg["total_ms"])
        # 前二应用逐小时矩阵存在且总量对得上
        for name, arr in agg["hourly_apps"].items():
            self.assertEqual(len(arr), 24)

    def test_empty(self):
        agg = mt.aggregate_activity([])
        self.assertEqual(agg["total_ms"], 0)
        self.assertEqual(agg["apps"], [])
        self.assertEqual(agg["hourly"], [0] * 24)


class ExcludedTest(unittest.TestCase):
    CFG = {"excluded_apps": ["1Password", "bank.exe"]}

    def test_match_case_insensitive_substring(self):
        self.assertTrue(mt.app_excluded("1password.exe", self.CFG))
        self.assertTrue(mt.app_excluded("MyBank.EXE", self.CFG))
        self.assertFalse(mt.app_excluded("chrome", self.CFG))
        self.assertFalse(mt.app_excluded("", self.CFG))


class FullscreenGameTest(unittest.TestCase):
    MON = (0, 0, 1920, 1080)

    def test_rect_covers(self):
        self.assertTrue(mt.rect_covers((0, 0, 1920, 1080), self.MON))       # 无边框全屏
        self.assertTrue(mt.rect_covers((-8, -8, 1928, 1088), self.MON))     # 略溢出也算
        self.assertFalse(mt.rect_covers((0, 0, 1920, 1040), self.MON))      # 任务栏占位（最大化）
        self.assertFalse(mt.rect_covers((100, 100, 1820, 980), self.MON))   # 窗口化

    def test_game_process_markers(self):
        self.assertTrue(mt.game_process(r"D:\SteamLibrary\steamapps\common\CS2\cs2.exe"))
        self.assertTrue(mt.game_process(r"C:\Program Files (x86)\Epic Games\GAME\game.exe"))
        self.assertTrue(mt.game_process(r"E:\WeGame\games\some\game.exe"))
        self.assertFalse(mt.game_process(r"C:\Program Files\Google\Chrome\Application\chrome.exe"))
        self.assertFalse(mt.game_process(r"C:\Users\a\Documents\notes.txt"))
        self.assertFalse(mt.game_process(""))


class GameSkipCaptureTest(unittest.TestCase):
    """_capture_once：全屏/游戏进程时帧照存但状态为 game，不进 OCR 队列。"""

    def _capture(self, storage, info, cfg_patch=None):
        from unittest.mock import patch
        svc = mt.MemoryService(storage)
        cfg = mt.settings(storage)
        cfg.update(cfg_patch or {})
        with patch.object(mt, "foreground_info", return_value=info), \
                patch.object(mt, "idle_seconds", return_value=None), \
                patch.object(mt, "capture_and_hash",
                             lambda *a, **k: (b"\xff\xd8\xff\xe0fake", "ab" * 8)):
            svc._capture_once(cfg)
        fid = storage.frames_stats()["last_ts"]
        rows, _ = storage.search_frames()
        row = [r for r in rows if r["ts"] == fid][0]
        return row, svc

    def test_fullscreen_marks_game_state(self):
        with tempfile.TemporaryDirectory() as td:
            storage = Storage(os.path.join(td, "v.db"))
            try:
                row, svc = self._capture(storage, {
                    "process": "cs2", "title": "Counter-Strike 2",
                    "pid": 1234, "fullscreen": True, "game": False,
                })
                self.assertEqual(row["ocr_state"], "game")
                self.assertNotEqual(row["file"], "")       # 画面照存
                self.assertEqual(len(svc._ocr_queue), 0)   # 不识别
            finally:
                storage.close()

    def test_game_platform_marks_game_state(self):
        with tempfile.TemporaryDirectory() as td:
            storage = Storage(os.path.join(td, "v.db"))
            try:
                row, svc = self._capture(storage, {
                    "process": "game", "title": "窗口化游戏",
                    "pid": 1234, "fullscreen": False, "game": True,
                })
                self.assertEqual(row["ocr_state"], "game")
                self.assertEqual(len(svc._ocr_queue), 0)
            finally:
                storage.close()

    def test_normal_still_pending_and_switch_off(self):
        with tempfile.TemporaryDirectory() as td:
            storage = Storage(os.path.join(td, "v.db"))
            try:
                row, svc = self._capture(storage, {
                    "process": "chrome", "title": "文档",
                    "pid": 1234, "fullscreen": False, "game": False,
                })
                self.assertEqual(row["ocr_state"], "pending")
                self.assertEqual(len(svc._ocr_queue), 1)
                # 关掉开关后全屏也照常识别
                row2, svc2 = self._capture(storage, {
                    "process": "cs2", "title": "游戏",
                    "pid": 1234, "fullscreen": True, "game": True,
                }, cfg_patch={"ocr_game_skip": False})
                self.assertEqual(row2["ocr_state"], "pending")
                self.assertEqual(len(svc2._ocr_queue), 1)
            finally:
                storage.close()


class OcrBackfillTest(unittest.TestCase):
    def test_pause_during_recognition_keeps_frame_pending(self):
        with tempfile.TemporaryDirectory() as root:
            storage = Storage(":memory:")
            self.addCleanup(storage.close)
            service = mt.MemoryService(storage)
            storage.set_setting("memory", {"ocr_enabled": True})
            path = os.path.join(root, "frame.jpg")
            with open(path, "wb") as frame:
                frame.write(b"fixture")
            frame_id = storage.add_screen_frame(1, "2026-12-02", "app", "", "frame.jpg", "")

            def pause_capture(_image):
                storage.set_setting("memory", {"ocr_enabled": True, "paused": True})
                return "不能写入的文字"

            with patch.object(service, "_ocr_engine_ready", return_value=True), \
                    patch("vigil.tools.ocr_tools.rapid_ocr_text", side_effect=pause_capture):
                service._ocr_frame(frame_id, path)
            self.assertEqual(storage.get_screen_frame(frame_id)["ocr_state"], "pending")

    def test_idle_queue_runs_backfill(self):
        service = mt.MemoryService(Mock())
        service._backfill_pass = Mock(side_effect=service.stop)
        with patch.object(service._ocr_cond, 'wait_for', return_value=False), \
                patch.object(service._ocr_cond, 'wait', side_effect=lambda _: service.stop()):
            service._ocr_loop()
        service._backfill_pass.assert_called_once_with()

    def test_rechecks_engine_after_installing(self):
        service = mt.MemoryService(Mock())
        with patch('vigil.tools.ocr_tools.rapid_ocr_available', side_effect=[False, True]) as available, \
                patch('vigil.memory_tools.time.monotonic', side_effect=[0, 1, 31]):
            self.assertFalse(service._ocr_engine_ready())
            self.assertFalse(service._ocr_engine_ready())
            self.assertTrue(service._ocr_engine_ready())
        self.assertEqual(available.call_count, 2)

    def test_window_capture_passes_only_the_window_handle_to_pillow(self):
        with patch('PIL.ImageGrab.grab', return_value=_solid(20, 12, 'white')) as grab:
            mt.capture_and_hash(window=123)
        grab.assert_called_once_with(window=123)


class CleanupTest(unittest.TestCase):
    def _mkframe(self, storage, root, ts, text="x"):
        day = mt.day_of_ts(ts)
        rel = mt.frame_rel_path(ts)
        full = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "wb") as f:
            f.write(b"fake-jpeg")
        fid = storage.add_screen_frame(ts, day, "app", "t", rel, "0" * 16)
        if text:
            storage.update_frame_ocr(fid, text, 1, "done")
        return fid, full

    def test_retention_and_orphans(self):
        with tempfile.TemporaryDirectory() as td:
            storage = Storage(os.path.join(td, "v.db"))
            try:
                # 显式钉住两档保留期：图片 1 天、帧行 30 天。
                # 不能吃 DEFAULTS（那里两档都是 1 天）——那样 10 天的帧行也会被删，
                # 就分不出「释放图片」与「删除整行」两种清理，本用例的意图落空。
                storage.set_setting("memory", {
                    "image_keep_days": 1, "text_keep_days": 30,
                    "activity_keep_days": 1})
                root = mt.memory_root(storage)
                now = int(time.time() * 1000)
                day_ms = mt.DAY_MS
                old_img, _ = self._mkframe(storage, root, now - 10 * day_ms)   # 图片过期（行未过期）
                old_row, old_file = self._mkframe(storage, root, now - 400 * day_ms)  # 行也过期
                self._mkframe(storage, root, now - 1000)                        # 新鲜帧
                out = mt.cleanup(storage)
                # 两帧老图的图片都被释放（含行将删除的那帧），行只删过文本期的
                self.assertEqual(out["images"], 2)
                self.assertEqual(out["frames"], 1)
                self.assertTrue(storage.get_screen_frame(old_img)["file"] == "")
                self.assertIsNone(storage.get_screen_frame(old_row))
                self.assertFalse(os.path.exists(old_file))
                # 再跑一次：无新增可清理
                out2 = mt.cleanup(storage)
                self.assertEqual(out2["frames"], 0)
            finally:
                storage.close()

    def test_clear_all_scopes(self):
        with tempfile.TemporaryDirectory() as td:
            storage = Storage(os.path.join(td, "v.db"))
            try:
                root = mt.memory_root(storage)
                now = int(time.time() * 1000)
                self._mkframe(storage, root, now)
                storage.add_activity_events([{"day": mt.day_of_ts(now), "start_ts": now,
                                              "end_ts": now + 60000, "app": "a",
                                              "title": "t", "seconds": 60}])
                out = mt.clear_all(storage, "frames")
                self.assertEqual(out["frames"], 1)
                self.assertEqual(storage.clear_activity(), 1)
            finally:
                storage.close()

    def test_frame_abspath_containment(self):
        with tempfile.TemporaryDirectory() as td:
            storage = Storage(os.path.join(td, "v.db"))
            try:
                root = mt.memory_root(storage)
                now = int(time.time() * 1000)
                rel = mt.frame_rel_path(now)
                full = os.path.join(root, *rel.split("/"))
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, "wb") as f:
                    f.write(b"x")
                fid = storage.add_screen_frame(now, mt.day_of_ts(now), "a", "t", rel, "0" * 16)
                self.assertEqual(mt.frame_abspath(storage, fid), os.path.normpath(full))
                # 越界路径拒绝
                evil = storage.add_screen_frame(now, mt.day_of_ts(now), "a", "t",
                                                "frames/../../evil.jpg", "0" * 16)
                self.assertIsNone(mt.frame_abspath(storage, evil))
                # 不存在的帧
                self.assertIsNone(mt.frame_abspath(storage, 999))
            finally:
                storage.close()


if __name__ == "__main__":
    unittest.main()
