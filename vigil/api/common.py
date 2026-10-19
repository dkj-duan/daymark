"""API 共享常量、异常与工具。

各域 mixin 从本模块导入；`Api` 聚合所有 mixin 后仍从 vigil.api 导出。
"""
from __future__ import annotations


from ..checker import split_host_port  # noqa: F401  # monitor 校验使用

MONITOR_TYPES = ("http", "tcp", "ping", "domain")
HTTP_METHODS = ("GET", "HEAD", "POST", "PUT", "DELETE", "OPTIONS")
RANGES = {"1h": 3_600_000, "24h": 86_400_000, "7d": 7 * 86_400_000}
SAMPLE_MONITORS = None  # 延迟初始化（需要 self_port）
SEVERITY = {0: 0, 2: 1, 1: 2}
SESSION_TTL_MS = 30 * 24 * 3600 * 1000


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _clamp(value, lo, hi, default):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, v))


def _clamp_int(value, lo, hi, default):
    return int(_clamp(value, lo, hi, default))
