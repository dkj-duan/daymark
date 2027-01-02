"""局域网 UDP 发现应答器（默认端口 18688）。

手机端向局域网广播 `{"type":"daymark_discover"}` 时，电脑端自动回复当前物理局域网 IP、
伴侣端口、电脑名和 `pc_id`（复用 lan_share.lan_network_info 跳过 Clash TUN 假 IP）。
"""
from __future__ import annotations

import json
import logging
import socket
import threading
from typing import Callable

from .auth import PROTOCOL_VERSION

log = logging.getLogger("vigil.mobile.discovery")

DISCOVER_MAGIC = "daymark_discover"


class UdpDiscoveryResponder:
    """后台 UDP 应答线程，异常时只记日志绝不拖垮主 HTTP 服务。"""

    def __init__(self, port: int, info_provider: Callable[[], dict]) -> None:
        self.port = int(port)
        self._info_provider = info_provider
        self._sock: socket.socket | None = None
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> bool:
        if self._thread is not None and self._thread.is_alive():
            return True
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", self.port))
            sock.settimeout(0.8)
        except OSError as exc:
            log.warning("手机伴侣 UDP 发现端口 %d 绑定失败（降级为手动/扫码连接）：%s", self.port, exc)
            try:
                sock.close()
            except OSError:
                pass
            return False
        self._sock = sock
        self._stop_evt.clear()
        self._thread = threading.Thread(
            target=self._serve_loop,
            name="vigil-mobile-udp",
            daemon=True,
        )
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop_evt.set()
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        t, self._thread = self._thread, None
        if t is not None and t.is_alive():
            t.join(timeout=1.5)

    def _serve_loop(self) -> None:
        while not self._stop_evt.is_set():
            sock = self._sock
            if sock is None:
                break
            try:
                data, addr = sock.recvfrom(2048)
            except socket.timeout:
                continue
            except OSError:
                break
            if not self._is_discover_packet(data):
                continue
            try:
                info = self._info_provider() or {}
                reply = {
                    "type": "daymark_pc",
                    "v": PROTOCOL_VERSION,
                    "pc_id": str(info.get("pc_id") or ""),
                    "pc_name": str(info.get("pc_name") or "日迹电脑"),
                    "ip": str(info.get("ip") or ""),
                    "port": int(info.get("port") or 0),
                    "version": str(info.get("version") or ""),
                }
                sock.sendto(json.dumps(reply, ensure_ascii=False).encode("utf-8"), addr)
            except Exception as exc:
                log.debug("手机伴侣 UDP 发现应答失败：%s", exc)

    @staticmethod
    def _is_discover_packet(data: bytes) -> bool:
        if not data:
            return False
        raw = data.decode("utf-8", "ignore").strip()
        if raw.upper() == "DAYMARK_DISCOVER":
            return True
        if raw.startswith("{"):
            try:
                obj = json.loads(raw)
                return isinstance(obj, dict) and obj.get("type") == DISCOVER_MAGIC
            except ValueError:
                return False
        return False
