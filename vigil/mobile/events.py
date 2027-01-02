"""手机伴侣实时推送（SSE）事件中心。

采用「Condition + 合并域集合」而不是有界队列：
- 电脑端批量写 20 条待办或同步笔记时，自动去重合并为一次 `{"domains": ["todos"]}` 推送，
  不会因为瞬时高频写入塞满队列或触发手机端雪崩刷新；
- `close_all()` 立即唤醒全部长连接线程，确保 `MobileBridge.stop()` / 桌面退出零卡顿。
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("vigil.mobile.events")

MAX_SSE_SUBSCRIBERS = 16


class EventSubscription:
    """单个手机 SSE 客户端的订阅句柄。"""

    def __init__(self, broker: "MobileEventBroker", device_id: str, initial_seq: int) -> None:
        self._broker = broker
        self.device_id = str(device_id or "")
        self.connected_at = time.time()
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._pending: set[str] = set()
        self._pending_alerts: list[dict] = []
        self._seq = int(initial_seq)
        self._closed = False

    def notify(self, seq: int, domains: set[str]) -> None:
        with self._cond:
            if self._closed:
                return
            self._pending.update(domains)
            if seq > self._seq:
                self._seq = seq
            self._cond.notify_all()

    def notify_alert(self, seq: int, alert: dict) -> None:
        with self._cond:
            if self._closed:
                return
            self._pending_alerts.append(dict(alert))
            if len(self._pending_alerts) > 16:
                self._pending_alerts = self._pending_alerts[-16:]
            if seq > self._seq:
                self._seq = seq
            self._cond.notify_all()

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    def wait(self, timeout: float = 20.0) -> tuple[bool, int, list[str], list[dict]]:
        """等待新变更、告警或心跳超时。

        返回 `(alive, seq, domains, alerts)`：
        - `alive=False` 表示订阅已关闭（服务端停止或被淘汰），应立即结束 SSE 连接；
        - `domains` 非空表示有数据域变更需要推送；
        - `alerts` 非空表示有实时通知告警需要推送；
        - 二者均为空表示等待超时，调用方应发送心跳保活注释 `: ping`。
        """
        with self._cond:
            if self._closed:
                return False, self._seq, [], []
            if not self._pending and not self._pending_alerts:
                self._cond.wait(timeout=max(0.5, float(timeout)))
            if self._closed:
                return False, self._seq, [], []
            if not self._pending and not self._pending_alerts:
                return True, self._seq, [], []
            domains = sorted(self._pending)
            self._pending.clear()
            alerts = list(self._pending_alerts)
            self._pending_alerts.clear()
            return True, self._seq, domains, alerts


class MobileEventBroker:
    """线程安全的手机伴侣 SSE 域变更广播器。"""

    def __init__(self, max_subscribers: int = MAX_SSE_SUBSCRIBERS) -> None:
        self._lock = threading.Lock()
        self._subs: list[EventSubscription] = []
        self._seq = 0
        self._closed = False
        self._max_subscribers = max(2, int(max_subscribers))

    @property
    def seq(self) -> int:
        with self._lock:
            return self._seq

    def active_count(self) -> int:
        with self._lock:
            return len(self._subs)

    def reset(self) -> None:
        with self._lock:
            self._closed = False

    def subscribe(self, device_id: str) -> EventSubscription:
        evicted: list[EventSubscription] = []
        with self._lock:
            sub = EventSubscription(self, device_id, self._seq)
            if self._closed:
                sub.close()
                return sub
            # 同一台设备保留最多 2 条并发连接（允许无缝重连切换），超出淘汰最旧连接
            same = [s for s in self._subs if s.device_id == sub.device_id]
            while len(same) >= 2:
                old = same.pop(0)
                if old in self._subs:
                    self._subs.remove(old)
                    evicted.append(old)
            while len(self._subs) >= self._max_subscribers:
                evicted.append(self._subs.pop(0))
            self._subs.append(sub)
        for old in evicted:
            old.close()
        return sub

    def unsubscribe(self, sub: EventSubscription) -> None:
        with self._lock:
            if sub in self._subs:
                self._subs.remove(sub)
        sub.close()

    def publish(self, *domains: str) -> int:
        clean = {str(d).strip().lower() for d in domains if str(d or "").strip()}
        if not clean:
            return self.seq
        with self._lock:
            if self._closed:
                return self._seq
            self._seq += 1
            seq = self._seq
            subs = list(self._subs)
        for sub in subs:
            try:
                sub.notify(seq, clean)
            except Exception as exc:  # noqa: BLE001
                log.debug("SSE 订阅推送跳过：%s", exc)
        return seq

    def publish_alert(self, alert: dict) -> int:
        """广播实时告警/提醒事件给全部在线手机 SSE 客户端。"""
        if not isinstance(alert, dict):
            return self.seq
        title = str(alert.get("title") or "").strip()[:120]
        if not title:
            return self.seq
        clean = {
            "key": str(alert.get("key") or f"al_{int(time.time() * 1000)}")[:120],
            "level": str(alert.get("level") or "info")[:16],
            "kind": str(alert.get("kind") or "notice")[:32],
            "title": title,
            "detail": str(alert.get("detail") or "")[:240],
            "ts": int(alert.get("ts") or int(time.time() * 1000)),
        }
        with self._lock:
            if self._closed:
                return self._seq
            self._seq += 1
            seq = self._seq
            subs = list(self._subs)
        for sub in subs:
            try:
                sub.notify_alert(seq, clean)
            except Exception as exc:  # noqa: BLE001
                log.debug("SSE 告警推送跳过：%s", exc)
        return seq

    def close_device(self, device_id: str) -> None:
        """撤销设备时立即断开该设备的全部活跃 SSE 连接。"""
        target = str(device_id or "")
        if not target:
            return
        with self._lock:
            matched = [s for s in self._subs if s.device_id == target]
            for s in matched:
                self._subs.remove(s)
        for s in matched:
            s.close()

    def close_all(self) -> None:
        with self._lock:
            self._closed = True
            subs = list(self._subs)
            self._subs.clear()
        for sub in subs:
            sub.close()
