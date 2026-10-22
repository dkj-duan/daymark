"""SQLite 持久层门面：域实现在 storage_*.py 的 Mixin 上，本文件组装 Storage。

约定：
- 所有时间字段均为 Unix 毫秒时间戳（对端/本机脏值过 `to_int` 归一，唯一闸）；
- 心跳状态：0=故障 1=正常 2=降级（慢但可用）；
- 线程安全：单连接 + 可重入锁串行化所有访问（本工具读写频率很低，足够）。
历史导入路径（from vigil.storage import Storage / now_ms / ...）保持可用。
"""
from .schema import SCHEMA, STATUS_DEGRADED, STATUS_DOWN, STATUS_UP
from .util import (
    _like_token,
    data_dir_marker,
    like_all,
    next_repeat_due,
    normalize_author_filter,
    now_ms,
    parse_author_filter,
    read_data_dir_marker,
    to_int,
    write_data_dir_marker,
)
from .core import Storage
from .report import PROJECT_CATEGORIES, normalize_project_category

# 保持 from vigil.storage import <名字> 与拆分前完全一致
__all__ = [
    "Storage",
    "SCHEMA",
    "STATUS_DOWN", "STATUS_UP", "STATUS_DEGRADED",
    "now_ms", "to_int", "normalize_author_filter", "parse_author_filter",
    "PROJECT_CATEGORIES", "normalize_project_category",
    "_like_token", "like_all", "next_repeat_due",
    "data_dir_marker", "read_data_dir_marker", "write_data_dir_marker",
]
