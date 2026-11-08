"""合并截图拖动的高频刷新；只在 Tk 创建线程调用。"""


class CoalescedRefresh:
    def __init__(self, scheduler, callback, delay_ms=25):
        self.scheduler = scheduler
        self.callback = callback
        self.delay_ms = delay_ms
        self.timer = None

    def request(self):
        if self.timer is None:
            self.timer = self.scheduler.after(self.delay_ms, self._run)

    def _run(self):
        self.timer = None
        self.callback()

    def cancel(self):
        if self.timer is not None:
            self.scheduler.after_cancel(self.timer)
            self.timer = None

    def flush(self):
        self.cancel()
        self.callback()
