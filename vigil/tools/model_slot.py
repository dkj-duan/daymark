"""模型会话槽：按需加载 + 空闲自动释放（各 ONNX 引擎共用，唯一实现）。

为什么要释放：上色/修补/抠图/人脸修复/老照片增强/人声分离的 ONNX 会话
加载后常驻数百 MB（实测 LaMa 208MB 模型：加载后 RSS +277MB，跑一次
512×512 推理峰值再 +313MB；显式丢弃并 gc 后回落到基线附近）。旧实现是
模块级全局对象、永不释放，用户用过一次就一直占着，直到退出应用。

怎么释放：调度器每 2 秒调 release_idle_all()，某会话「上一次推理结束」
超过该会话的空闲时限（默认 IDLE_RELEASE_SEC，10 秒）且没有推理在跑，就丢引用并
gc；下次 use() 时由 loader 重新建会话（大模型 1~3 秒，界面本来就有处理中态）。

并发约束：ONNX Runtime 的 run() 不能与「丢弃 session」并发，所以槽里维护
in_use 计数——推理区间必须用 `with slot.use(data_dir) as sess:` 包住；
busy 期间 release_idle() 一律不动它。
"""
import gc
import logging
import threading
import time
from contextlib import contextmanager

log = logging.getLogger("vigil.model_slot")

# 用户口径：用完 10 秒没有再操作就卸载，下次用时重新加载
IDLE_RELEASE_SEC = 10.0

_slots = []
_slots_lock = threading.Lock()


class ModelSlot:
    """一个惰性加载、可按空闲释放的模型会话。"""

    def __init__(self, name: str, loader, clock=time.monotonic, *,
                 idle_seconds: float = IDLE_RELEASE_SEC):
        self.name = name
        self._loader = loader
        self._clock = clock
        self._idle_seconds = idle_seconds
        self._lock = threading.RLock()
        self._sess = None
        self._in_use = 0
        self._last_used = 0.0
        self._force_release = False
        with _slots_lock:
            _slots.append(self)

    @property
    def loaded(self) -> bool:
        with self._lock:
            return self._sess is not None

    @contextmanager
    def use(self, data_dir: str = ""):
        """取会话并标记使用中；首次调用（或释放后）由 loader 重新加载。"""
        with self._lock:
            if self._sess is None:
                self._sess = self._loader(data_dir)
                self._force_release = False
            self._in_use += 1
            self._last_used = self._clock()
        try:
            yield self._sess
        finally:
            with self._lock:
                self._in_use -= 1
                self._last_used = self._clock()

    def release_idle(self, ttl: float | None = None) -> bool:
        timeout = self._idle_seconds if ttl is None else ttl
        with self._lock:
            if self._sess is None or self._in_use > 0:
                return False
            if not self._force_release and self._clock() - self._last_used < timeout:
                return False
            self._sess = None
            self._force_release = False
        gc.collect()
        log.info("模型会话已释放：%s（空闲超过 %.0f 秒）", self.name, timeout)
        return True

    def reset(self) -> bool:
        """换模型文件后强制丢弃旧权重；正在推理时推迟到它收尾后释放。"""
        with self._lock:
            if self._in_use > 0:
                self._force_release = True
                return False
            if self._sess is None:
                return False
            self._sess = None
            self._force_release = False
        gc.collect()
        return True


def release_idle_all(ttl: float | None = None) -> int:
    with _slots_lock:
        slots = list(_slots)
    released = 0
    for slot in slots:
        try:
            if slot.release_idle(ttl):
                released += 1
        except Exception:
            log.warning("释放模型会话失败：%s", slot.name, exc_info=True)
    return released
