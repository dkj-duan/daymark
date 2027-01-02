"""手机伴侣独立 HTTP 服务与生命周期管理（默认固定端口 18689）。

复用 lan_share 的：
- `_QuietLanServer`（静默忽略手机切网导致的 WinError 10053/10054）
- `lan_network_info`（自动跳过 Clash TUN / 虚拟网卡）
- `parse_multipart`（边收边写零内存膨胀 + 异常自动删半截文件）
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler
from typing import Callable
from urllib.parse import parse_qs, quote, urlsplit

from .. import __version__
from ..lan_share import (
    _QuietLanServer,
    _is_client_disconnect,
    _is_usable_ipv4,
    lan_ip,
    parse_multipart,
)
from ..settings_contract import mobile_settings
from .auth import (
    TIMESTAMP_SKEW_SEC,
    NonceCache,
    PairingManager,
    UploadTicketStore,
    sha256_hex,
    verify_signature,
)
from .discovery import UdpDiscoveryResponder
from .handlers import MobileError, MobileRouter

log = logging.getLogger("vigil.mobile.bridge")

MAX_JSON_BODY_BYTES = 32 * 1024 * 1024  # 允许 OCR Base64 图最大 ~20MB 原图
_DOWNLOAD_RE = re.compile(r"^/mobile/v1/files/download/(\d+)$")


class _MobileHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "DaymarkMobile/1.0"
    timeout = 600

    def log_message(self, fmt, *args):  # noqa: N802
        pass

    def _send_json(self, obj: dict, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError) as exc:
            if not _is_client_disconnect(exc):
                raise
            log.debug("手机伴侣提前断开连接：%s", exc)

    def _send_error(self, status: int, code: str, message: str) -> None:
        self._send_json({"ok": False, "code": code, "error": message}, status=status)

    def _read_body(self) -> bytes:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return b""
        if length > MAX_JSON_BODY_BYTES:
            raise MobileError(413, "PAYLOAD_TOO_LARGE", "请求体过大")
        data = self.rfile.read(length)
        if len(data) != length:
            raise MobileError(400, "INCOMPLETE_BODY", "请求体读取不完整")
        return data

    def _authenticate(self, method: str, raw_path: str, body_bytes: bytes) -> dict:
        bridge: MobileBridge = self.server.bridge  # type: ignore[attr-defined]
        dev_id = (self.headers.get("X-Daymark-Device") or "").strip()
        ts_raw = (self.headers.get("X-Daymark-Ts") or "").strip()
        nonce = (self.headers.get("X-Daymark-Nonce") or "").strip()
        sign = (self.headers.get("X-Daymark-Sign") or "").strip()

        if not dev_id or not ts_raw or not nonce or not sign:
            raise MobileError(401, "AUTH_MISSING", "缺少设备鉴权头")
        try:
            ts_val = int(ts_raw)
        except ValueError as exc:
            raise MobileError(401, "AUTH_BAD_TS", "时间戳格式无效") from exc
        if abs(time.time() - ts_val) > TIMESTAMP_SKEW_SEC:
            raise MobileError(401, "AUTH_TS_SKEW", "手机与电脑时钟偏差过大（超过 120 秒）")

        device = bridge.storage.get_mobile_device(dev_id, include_secret=True)
        if not device or not device.get("secret"):
            raise MobileError(401, "AUTH_REVOKED", "设备未配对或已被电脑端撤销，请重新配对")

        body_hash = sha256_hex(body_bytes)
        if not verify_signature(device["secret"], method, raw_path, ts_raw, nonce, body_hash, sign):
            raise MobileError(401, "AUTH_BAD_SIGN", "请求签名校验失败")

        if not bridge.nonces.check_and_store(dev_id, nonce):
            raise MobileError(401, "AUTH_REPLAY", "检测到重复请求（Nonce 重放）")

        remote_ip = self.client_address[0] if self.client_address else ""
        app_ver = (self.headers.get("X-Daymark-App-Ver") or "").strip()[:32]
        try:
            bridge.storage.touch_mobile_device(dev_id, ip=remote_ip, app_version=app_ver)
        except Exception as exc:
            log.debug("更新手机在线时间跳过：%s", exc)
        # 剔除明文 secret 再交给业务层
        device.pop("secret", None)
        return device

    def do_GET(self):  # noqa: N802
        self._handle("GET")

    def do_POST(self):  # noqa: N802
        self._handle("POST")

    def do_DELETE(self):  # noqa: N802
        self._handle("DELETE")

    def _handle(self, method: str) -> None:
        bridge: MobileBridge = self.server.bridge  # type: ignore[attr-defined]
        raw_path = self.path or "/"
        parts = urlsplit(raw_path)
        path = parts.path

        try:
            # 1. 免签名公开接口
            if method == "GET" and path == "/mobile/v1/ping":
                self._send_json(bridge.router.handle_ping(), 200)
                return

            if method == "POST" and path == "/mobile/v1/pair":
                body_bytes = self._read_body()
                try:
                    payload = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
                except (UnicodeDecodeError, ValueError) as exc:
                    raise MobileError(400, "INVALID_JSON", "请求体不是合法 JSON") from exc
                remote_ip = self.client_address[0] if self.client_address else ""
                res = bridge.router.handle_pair(payload, remote_ip)
                self._send_json(res, 200)
                return

            # 2. 流式 multipart 上传（凭一次性 upload_ticket 鉴权，不把大文件读进内存）
            if method == "POST" and path == "/mobile/v1/files/upload":
                self._handle_stream_upload(parts.query)
                return

            # 3. 常规 HMAC-SHA256 鉴权接口
            body_bytes = self._read_body() if method == "POST" else b""
            device = self._authenticate(method, raw_path, body_bytes)

            # 4. 流式文件下载（支持 HTTP Range 206 断点续传：共享清单 + 授权只读目录）
            m_dl = _DOWNLOAD_RE.match(path) if method == "GET" else None
            if m_dl:
                if not (device.get("permissions") or {}).get("files"):
                    raise MobileError(403, "PERMISSION_DENIED", "当前设备未开启文件互传权限")
                self._send_shared_file(int(m_dl.group(1)))
                return

            if method == "GET" and path == "/mobile/v1/browse/download":
                if not (device.get("permissions") or {}).get("browse"):
                    raise MobileError(403, "PERMISSION_DENIED", "请在电脑端为当前设备开启「授权目录只读浏览」权限")
                self._send_browse_file(parts.query)
                return

            payload = None
            if body_bytes:
                try:
                    payload = json.loads(body_bytes.decode("utf-8"))
                except (UnicodeDecodeError, ValueError) as exc:
                    raise MobileError(400, "INVALID_JSON", "请求体不是合法 JSON") from exc

            res = bridge.router.dispatch(method, raw_path, payload, device)
            self._send_json(res, 200)
        except MobileError as exc:
            self._send_error(exc.status, exc.code, exc.message)
        except Exception as exc:  # noqa: BLE001
            log.exception("手机伴侣接口异常 %s %s", method, path)
            self._send_error(500, "INTERNAL_ERROR", f"服务端内部错误：{exc}")

    def _handle_stream_upload(self, raw_query: str) -> None:
        bridge: MobileBridge = self.server.bridge  # type: ignore[attr-defined]
        q = parse_qs(raw_query)
        tok = (self.headers.get("X-Daymark-Ticket") or (q.get("ticket") or [""])[0] or "").strip()
        ticket = bridge.tickets.pop(tok)
        if ticket is None:
            raise MobileError(401, "INVALID_TICKET", "上传票据无效或已过期，请重试")
        device = bridge.storage.get_mobile_device(ticket.device_id, include_secret=False)
        if not device:
            raise MobileError(401, "AUTH_REVOKED", "设备已被撤销")
        if not (device.get("permissions") or {}).get("files"):
            raise MobileError(403, "PERMISSION_DENIED", "当前设备未开启文件互传权限")

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            raise MobileError(400, "EMPTY_UPLOAD", "上传文件为空")

        out_dir = bridge.inbox_dir()
        try:
            free = shutil.disk_usage(out_dir).free
        except OSError:
            free = None
        if free is not None and length + 256 * 1024 * 1024 > free:
            raise MobileError(
                507,
                "DISK_FULL",
                f"电脑磁盘空间不足：约 {length / 1024 ** 3:.1f}GB，剩余 {free / 1024 ** 3:.1f}GB",
            )

        ctype = self.headers.get("Content-Type") or ""
        m = re.search(r'boundary="?([^";]+)"?', ctype)
        if "multipart/form-data" not in ctype or not m:
            raise MobileError(400, "INVALID_MULTIPART", "上传需要 multipart/form-data")
        boundary = m.group(1).encode("utf-8")

        try:
            saved = parse_multipart(self.rfile, length, boundary, out_dir)
        except Exception as exc:
            raise MobileError(400, "UPLOAD_FAILED", f"文件接收失败：{exc}") from exc

        remote_ip = self.client_address[0] if self.client_address else ""
        try:
            bridge.storage.touch_mobile_device(device["device_id"], ip=remote_ip)
        except Exception as exc:
            log.debug("更新上传设备在线时间跳过：%s", exc)

        if saved:
            bridge.notify_uploaded(saved, next_action=ticket.next_action, source=ticket.source)
        self._send_json({"ok": True, "saved": saved, "next_action": ticket.next_action}, 200)

    def _send_shared_file(self, index: int) -> None:
        bridge: MobileBridge = self.server.bridge  # type: ignore[attr-defined]
        items = bridge.shared_snapshot()
        if index < 0 or index >= len(items):
            raise MobileError(404, "FILE_NOT_FOUND", "共享文件不存在或已被移除")
        path = items[index]["path"]
        if not os.path.isfile(path):
            raise MobileError(404, "FILE_NOT_FOUND", "共享文件已从磁盘移除")
        self._stream_disk_file(path, items[index]["name"])

    def _send_browse_file(self, raw_query: str) -> None:
        from . import browse as browse_mod

        bridge: MobileBridge = self.server.bridge  # type: ignore[attr-defined]
        q = parse_qs(raw_query)
        root_id = (q.get("root") or [""])[0]
        rel = (q.get("rel") or [""])[0]
        roots = bridge.browse_roots()
        try:
            _root, target, _norm_rel = browse_mod.resolve_entry(roots, root_id, rel)
        except PermissionError as exc:
            raise MobileError(403, "PATH_DENIED", str(exc)) from exc
        except ValueError as exc:
            raise MobileError(404, "ROOT_NOT_FOUND", str(exc)) from exc
        if not target.is_file():
            raise MobileError(404, "FILE_NOT_FOUND", "目标文件不存在")
        self._stream_disk_file(str(target), target.name)

    def _stream_disk_file(self, path: str, name: str) -> None:
        size = os.path.getsize(path)
        start, end = 0, max(0, size - 1)
        partial = False
        rng = (self.headers.get("Range") or "").strip()
        if rng.startswith("bytes=") and size > 0:
            spec = rng[6:].split(",", 1)[0].strip()
            m_rng = re.fullmatch(r"(\d*)-(\d*)", spec)
            if m_rng and (m_rng.group(1) or m_rng.group(2)):
                if m_rng.group(1):
                    start = int(m_rng.group(1))
                    end = int(m_rng.group(2)) if m_rng.group(2) else size - 1
                else:
                    start = max(0, size - int(m_rng.group(2)))
                    end = size - 1
                if start >= size or start > end:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                end = min(end, size - 1)
                partial = True

        length = (end - start + 1) if size > 0 else 0
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Disposition", f"attachment; filename*=UTF-8''{quote(name)}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if length <= 0:
            return
        try:
            with open(path, "rb") as f:
                if start:
                    f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(256 * 1024, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError) as exc:
            if not _is_client_disconnect(exc):
                raise
            log.debug("手机端中断下载（%s）：%s", name, exc)


class MobileBridge:
    """手机伴侣常驻服务（固定端口 HTTP + UDP 18688 自动发现）。"""

    def __init__(
        self,
        storage,
        inbox_root: str,
        *,
        data_dir: str = "",
        get_shared: Callable[[], list[dict]] | None = None,
        get_clips: Callable[[], list[dict]] | None = None,
        on_uploaded: Callable[[list[dict]], None] | None = None,
        fire_event: Callable[[str, dict], None] | None = None,
        notifier=None,
        scheduler=None,
    ) -> None:
        self.storage = storage
        self.inbox_root = os.path.abspath(inbox_root)
        self.data_dir = os.path.abspath(data_dir) if data_dir else os.path.dirname(self.inbox_root)
        self._get_shared = get_shared
        self._get_clips = get_clips
        self._on_uploaded = on_uploaded
        self._fire_event = fire_event
        self.notifier = notifier
        self.scheduler = scheduler

        self._lock = threading.RLock()
        self._server: _QuietLanServer | None = None
        self._thread: threading.Thread | None = None
        self._udp: UdpDiscoveryResponder | None = None
        self.port: int = 0
        self.discovery_port: int = 0
        self.host_ip: str = ""
        self.pair_qr_b64: str = ""

        self.pairing = PairingManager()
        self.nonces = NonceCache()
        self.tickets = UploadTicketStore()
        self.router = MobileRouter(self)

    @property
    def running(self) -> bool:
        return self._server is not None

    def active_ip(self) -> str:
        with self._lock:
            if self.host_ip and _is_usable_ipv4(self.host_ip):
                return self.host_ip
        return lan_ip()

    def set_host_ip(self, ip: str) -> str:
        clean = str(ip or "").strip()
        if clean and not _is_usable_ipv4(clean):
            raise ValueError(f"无效的局域网 IP：{clean}")
        with self._lock:
            self.host_ip = clean
            return self.active_ip()

    def start(self, port: int | None = None, discovery_port: int | None = None) -> dict:
        with self._lock:
            cfg = mobile_settings(self.storage)
            target_port = int(port if port is not None else cfg["port"])
            disc_port = int(discovery_port if discovery_port is not None else cfg["discovery_port"])
            if self._server is not None:
                if self.port == target_port:
                    return {"ok": True, "port": self.port, "host": self.active_ip()}
                self.stop()

            server = _QuietLanServer(("0.0.0.0", target_port), _MobileHandler)
            server.daemon_threads = True
            server.bridge = self  # type: ignore[attr-defined]
            t = threading.Thread(target=server.serve_forever, name="vigil-mobile-bridge", daemon=True)
            t.start()
            self._server = server
            self._thread = t
            self.port = int(server.server_address[1])
            self.discovery_port = disc_port

            if disc_port > 0:
                udp = UdpDiscoveryResponder(disc_port, self._discovery_info)
                udp.start()
                self._udp = udp

            log.info("手机伴侣服务已启动：http://%s:%d（UDP 发现 %d）", self.active_ip(), self.port, disc_port)
            return {"ok": True, "port": self.port, "host": self.active_ip()}

    def stop(self) -> None:
        with self._lock:
            server, self._server = self._server, None
            udp, self._udp = self._udp, None
            self.port = 0
            self.discovery_port = 0
            self.pair_qr_b64 = ""
            self.pairing.cancel()
        if udp is not None:
            udp.stop()
        if server is not None:
            server.shutdown()
            server.server_close()

    def _discovery_info(self) -> dict:
        cfg = mobile_settings(self.storage)
        return {
            "pc_id": cfg["pc_id"],
            "pc_name": cfg["device_name"],
            "ip": self.active_ip(),
            "port": self.port,
            "version": __version__,
        }

    # ---------- 共享清单 / 收件目录 / 回调桥接 ----------

    def inbox_dir(self) -> str:
        d = os.path.join(self.inbox_root, date.today().isoformat())
        os.makedirs(d, exist_ok=True)
        return d

    def shared_snapshot(self) -> list[dict]:
        if callable(self._get_shared):
            try:
                return list(self._get_shared() or [])
            except Exception as exc:
                log.debug("读取共享文件清单失败：%s", exc)
        return []

    def shared_public(self) -> list[dict]:
        return [
            {"i": i, "n": x["name"], "s": x["size"]}
            for i, x in enumerate(self.shared_snapshot())
        ]

    def received_list(self, limit: int = 50) -> list[dict]:
        out = []
        if os.path.isdir(self.inbox_root):
            for dirpath, _dirs, files in os.walk(self.inbox_root):
                for fn in files:
                    fp = os.path.join(dirpath, fn)
                    try:
                        st = os.stat(fp)
                    except OSError:
                        continue
                    out.append({
                        "name": fn,
                        "path": fp,
                        "size": st.st_size,
                        "ts": int(st.st_mtime * 1000),
                    })
        out.sort(key=lambda x: x["ts"], reverse=True)
        return out[: max(1, int(limit))]

    def recent_clips(self) -> list[dict]:
        if callable(self._get_clips):
            try:
                return list(self._get_clips() or [])
            except Exception as exc:
                log.debug("读取剪贴板摘要失败：%s", exc)
        return []

    def browse_roots(self) -> list[dict]:
        from . import browse as browse_mod

        cfg = mobile_settings(self.storage)
        return browse_mod.sanitize_roots(cfg.get("browse_roots") or [], data_dir=self.data_dir)

    def notify_uploaded(self, saved: list[dict], *, next_action: str = "inbox", source: str = "app") -> None:
        if not saved:
            return
        if next_action in ("screenshot", "clipboard"):
            # 新截图/剪贴板同步：写入系统剪贴板（图片或路径）
            first_path = str(saved[0].get("path") or "")
            if first_path and os.path.isfile(first_path):
                try:
                    from .. import clipboard as clip_mod

                    if hasattr(clip_mod, "write_image_file") and first_path.lower().endswith(
                        (".png", ".jpg", ".jpeg", ".webp", ".bmp")
                    ):
                        clip_mod.write_image_file(first_path)
                    else:
                        clip_mod.write_text(first_path)
                except Exception as exc:
                    log.debug("同步手机文件写入剪贴板跳过：%s", exc)
        if next_action in ("image_work", "pdf_work", "media_work"):
            label_map = {
                "image_work": ("图片工作台", "image"),
                "pdf_work": ("PDF 工具箱", "pdf"),
                "media_work": ("音视频工作台", "media"),
            }
            wb_label, wb_kind = label_map[next_action]
            names = "、".join(str(x.get("name") or "") for x in saved[:3])
            if len(saved) > 3:
                names += f" 等 {len(saved)} 个文件"
            paths_text = "\n".join(str(x.get("path") or "") for x in saved[:10])
            # 记录直通工作台事件与收件箱入口，并弹出桌面提示
            try:
                from .. import inbox as inbox_mod

                item = inbox_mod.capture_external(
                    self.storage,
                    source="mshare",
                    title=f"待处理（{wb_label}）：{names}"[:100],
                    text=f"目标工作台：{wb_label}\n文件路径：\n{paths_text}",
                    source_ref=str(saved[0].get("path") or ""),
                )
                self.fire_event(
                    "mobile.workbench_queued",
                    {
                        "kind": wb_kind,
                        "label": wb_label,
                        "inbox_id": item.get("id"),
                        "paths": [str(x.get("path") or "") for x in saved[:20]],
                    },
                )
            except Exception as exc:
                log.warning("手机文件直通 %s 记录失败：%s", wb_label, exc)
            if self.notifier is not None and hasattr(self.notifier, "send_state"):
                try:
                    self.notifier.send_state({"name": wb_label, "id": None}, "remind", f"手机发来待处理文件：{names}")
                except Exception as exc:
                    log.debug("工作台桌面通知跳过：%s", exc)
            return
        if next_action == "files":
            # 仅存收件目录，不写入收件箱列表
            return
        if callable(self._on_uploaded):
            try:
                self._on_uploaded(saved)
            except Exception as exc:
                log.warning("手机伴侣上传后处理失败：%s", exc)

    def fire_event(self, event_name: str, payload: dict) -> None:
        if callable(self._fire_event):
            try:
                self._fire_event(event_name, payload)
            except Exception as exc:
                log.debug("手机伴侣触发事件跳过（%s）：%s", event_name, exc)
