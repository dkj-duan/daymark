"""record_tools 包的共享常量与异常（2026-10 拆包前在模块顶层）。

依赖方向：_base ← windows / capture / picker / recorder / overlay ← __init__（门面）。
录制的编排、状态机与收尾在 recorder；ffmpeg 参数与采集在 capture；
区域框选在 picker；红框/悬浮条 UI 线程在 overlay；窗口枚举在 windows。
"""
from __future__ import annotations

import logging

log = logging.getLogger("vigil.record")

_SNIP_FONT = "Microsoft YaHei UI"
_BORDER = "#2e7cf6"
# 采集进程意外退出的自动重启上限（超过就说明不是偶发，别死磕）
_MAX_RESTARTS = 3
# 磁盘守卫：剩余空间不够再录 60 秒，或不足 300MB，就优雅收尾保住已有内容
_MIN_FREE_SEC = 60
_MIN_FREE_BYTES = 300 * 1024 * 1024
_DISK_CHECK_SEC = 15


class RecordError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status
