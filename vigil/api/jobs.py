"""媒体处理任务注册表：audio / pdfs / video 共用的唯一实现。

历史上这三份是逐字复制粘贴的 `_JOBS + _job_put/_job_get/_job_update`，
改 TTL 或淘汰口径要同步三处，漏一处就是「任务状态偶尔查不到」的玄学
bug——2026-10 收口成这一份。语义与原实现完全一致：

- job_id -> dict（status / percent / error / result / tool / started 等字段，
  字段集合由各域自己约定，这里只管存取）；
- ``job_put`` 插入前先淘汰「started 距今超 TTL」的旧任务（活跃任务不踢，
  靠 done 标记之外的口径请走 api/ai.py 那套带线程句柄的注册表）；
- 三个入口都持锁线程安全。

新增长任务域时**必须用这里**，不许再复制第四份；需要更精细的淘汰
（线程存活 / 心跳判僵尸）时在本模块上加，别回各自域里分叉。
"""
from __future__ import annotations

import threading
import time

JOB_TTL = 3600 * 6

_JOBS: dict = {}
_LOCK = threading.Lock()


def job_put(job_id: str, data: dict) -> None:
    """登记任务；顺手清掉超 TTL 的旧任务（6 小时前的陈年台账）。"""
    with _LOCK:
        now = time.time()
        dead = [k for k, v in _JOBS.items()
                if now - v.get("started", now) > JOB_TTL]
        for k in dead:
            _JOBS.pop(k, None)
        _JOBS[job_id] = data


def job_get(job_id: str):
    with _LOCK:
        return _JOBS.get(job_id)


def job_update(job_id: str, **kw) -> None:
    """部分更新；任务已不在台账（被 TTL 淘汰）时静默跳过。"""
    with _LOCK:
        if job_id in _JOBS:
            _JOBS[job_id].update(kw)
