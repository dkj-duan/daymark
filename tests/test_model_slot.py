"""模型会话槽的契约测试。

用户口径：图片/音频模型「用完 10 秒没再用就释放，下次用时重新加载」。
这里锁住惰性加载、TTL 到期才释放、推理中绝不释放、释放后可重载、
换模型时 reset（推理中则推迟）。时钟注入 fake，不依赖真实等待。
"""
import unittest

from vigil.tools import model_slot


class FakeClock:
    def __init__(self, now: float = 1000.0):
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, sec: float) -> None:
        self.now += sec


class _Sess:
    def __init__(self, tag):
        self.tag = tag


class ModelSlotTest(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.loads = []
        self.slot = model_slot.ModelSlot("测试", self._load, clock=self.clock)

    def tearDown(self):
        with model_slot._slots_lock:
            try:
                model_slot._slots.remove(self.slot)
            except ValueError:
                pass

    def _load(self, data_dir=""):
        self.loads.append(data_dir)
        return _Sess(len(self.loads))

    def test_idle_ttl_is_ten_seconds(self):
        self.assertEqual(model_slot.IDLE_RELEASE_SEC, 10.0)

    def test_lazy_load_and_reuse(self):
        self.assertEqual(self.loads, [])
        with self.slot.use("d1") as a:
            with self.slot.use() as b:
                self.assertIs(a, b)
        self.assertEqual(self.loads, ["d1"])
        self.assertTrue(self.slot.loaded)

    def test_release_only_after_ttl(self):
        with self.slot.use() as first:
            pass
        self.clock.advance(model_slot.IDLE_RELEASE_SEC - 0.5)
        self.assertFalse(self.slot.release_idle())
        self.assertTrue(self.slot.loaded)
        self.clock.advance(1.0)
        self.assertTrue(self.slot.release_idle())
        self.assertFalse(self.slot.loaded)
        with self.slot.use() as second:
            self.assertIsNot(first, second)
        self.assertEqual(len(self.loads), 2)

    def test_inference_never_released(self):
        with self.slot.use():
            self.clock.advance(3600)
            self.assertFalse(self.slot.release_idle())
            self.assertTrue(self.slot.loaded)
        # 空闲从推理结束开始算：刚退出时还没到 10 秒
        self.clock.advance(model_slot.IDLE_RELEASE_SEC + 1)
        self.assertTrue(self.slot.release_idle())

    def test_reset_drops_and_reloads(self):
        with self.slot.use():
            pass
        self.assertTrue(self.slot.reset())
        self.assertFalse(self.slot.loaded)
        with self.slot.use():
            pass
        self.assertEqual(len(self.loads), 2)

    def test_reset_during_inference_deferred(self):
        with self.slot.use():
            self.assertFalse(self.slot.reset())
            self.assertTrue(self.slot.loaded)
        self.assertTrue(self.slot.release_idle())

    def test_loader_failure_keeps_slot_retryable(self):
        def boom(_=""):
            raise RuntimeError("model missing")

        slot = model_slot.ModelSlot("坏模型", boom, clock=self.clock)
        try:
            with self.assertRaises(RuntimeError):
                with slot.use():
                    pass
            self.assertFalse(slot.loaded)
            with self.assertRaises(RuntimeError):
                with slot.use():
                    pass
        finally:
            with model_slot._slots_lock:
                model_slot._slots.remove(slot)

    def test_release_idle_all_covers_registry(self):
        with self.slot.use():
            pass
        self.clock.advance(model_slot.IDLE_RELEASE_SEC + 1)
        self.assertGreaterEqual(model_slot.release_idle_all(), 1)
        self.assertFalse(self.slot.loaded)

    def test_registry_respects_per_model_timeout(self):
        longer = model_slot.ModelSlot("OCR", self._load, clock=self.clock,
                                      idle_seconds=120.0)
        try:
            with self.slot.use(), longer.use():
                pass
            self.clock.advance(model_slot.IDLE_RELEASE_SEC)
            model_slot.release_idle_all()
            self.assertFalse(self.slot.loaded)
            self.assertTrue(longer.loaded)
            self.clock.advance(110.0)
            model_slot.release_idle_all()
            self.assertFalse(longer.loaded)
        finally:
            with model_slot._slots_lock:
                model_slot._slots.remove(longer)


class EngineWiringTest(unittest.TestCase):
    """源码契约：本地模型引擎共用 ModelSlot，调度器负责定时检查空闲。

    行为断言需要真加载 200~450MB 模型、并等调度线程跑满 10 秒，测试成本远高于
    收益；这里锁的是「接线」——模块里出现 ModelSlot(、调度循环里出现释放调用，
    防止以后又把全局 _sess_obj 写回去。
    """

    def test_engines_use_shared_slot(self):
        import inspect

        from vigil.tools import (colorizer, cutout, face_restorer, lama,
                                 ocr_tools, restorer, separate_tools)
        for mod in (colorizer, cutout, face_restorer, lama, ocr_tools, restorer,
                    separate_tools):
            src = inspect.getsource(mod)
            self.assertIn("ModelSlot(", src, mod.__name__)
            self.assertNotIn("_sess_obj = None", src, mod.__name__)

    def test_scheduler_checks_idle_models(self):
        import inspect

        from vigil import scheduler
        loop = inspect.getsource(scheduler.Scheduler._loop)
        self.assertIn("_release_idle_models", loop)
        sweep = inspect.getsource(scheduler.Scheduler._release_idle_models)
        self.assertIn("release_idle_all", sweep)


if __name__ == "__main__":
    unittest.main()
