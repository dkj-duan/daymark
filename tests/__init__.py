import os

# 屏幕记忆 / 时间追踪的后台采集线程绝不在单测里真截屏、真读前台窗口：
# MemoryService.start() 看到这个标记直接不启线程（生产路径不受影响）
os.environ.setdefault("VIGIL_MEMORY_DISABLE", "1")
