"""手机伴侣独立 HTTP 服务与生命周期管理（默认固定端口 18689）。

复用 lan_share 的：
- `_QuietLanServer`（静默忽略手机切网导致的 WinError 10053/10054）
- `lan_network_info`（自动跳过 Clash TUN / 虚拟网卡）
- `parse_multipart`（边收边写零内存膨胀 + 异常自动删半截文件）
"""
from __future__ import annotations

import gzip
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
from .events import MobileEventBroker
from .handlers import MobileError, MobileRouter

log = logging.getLogger("vigil.mobile.bridge")

MAX_JSON_BODY_BYTES = 32 * 1024 * 1024  # 允许 OCR Base64 图最大 ~20MB 原图
SSE_EVENTS_HEARTBEAT_SEC = 20.0
SSE_AI_HEARTBEAT_SEC = 15.0
_TOUCH_THROTTLE_SEC = 30.0
_RECEIVED_CACHE_TTL_SEC = 2.0
_DOWNLOAD_RE = re.compile(r"^/mobile/v1/files/download/(\d+)$")
_NOTE_FILE_RE = re.compile(r"^/mobile/v1/notes/file/([a-f0-9]{64})$")
_AUDIO_EXTS = frozenset((".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".opus", ".wma"))
_SAFE_NOTE_IMAGE_MIMES = frozenset(("image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"))


class _MobileHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "DaymarkMobile/1.0"
    timeout = 600

    def log_message(self, fmt, *args):  # noqa: N802
        pass

    def _send_json(self, obj: dict, status: int = 200) -> None:
        raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        use_gzip = (
            len(raw) >= 1024
            and "gzip" in (self.headers.get("Accept-Encoding") or "").lower()
        )
        body = gzip.compress(raw, compresslevel=1) if use_gzip else raw
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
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
        bridge.touch_device_throttled(dev_id, ip=remote_ip, app_version=app_ver)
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

            if method == "GET" and path == "/mobile/v1/browse/thumb":
                if not (device.get("permissions") or {}).get("browse"):
                    raise MobileError(403, "PERMISSION_DENIED", "请在电脑端为当前设备开启「授权目录只读浏览」权限")
                self._send_browse_thumb(parts.query)
                return

            m_note_file = _NOTE_FILE_RE.match(path) if method == "GET" else None
            if m_note_file:
                if not (device.get("permissions") or {}).get("records"):
                    raise MobileError(403, "PERMISSION_DENIED", "当前设备未开启待办与记录权限")
                self._send_note_image(m_note_file.group(1))
                return

            # 4.5 实时推送 SSE 长连接（数据变更推送 / AI 逐 token 流式输出）
            if method == "GET" and path == "/mobile/v1/events":
                self._handle_events_sse(device)
                return

            if method == "GET" and path == "/mobile/v1/ai/stream":
                if not (device.get("permissions") or {}).get("ai"):
                    raise MobileError(403, "PERMISSION_DENIED", "请在电脑端为当前设备开启「AI 知识库问答」权限")
                self._handle_ai_stream(device, parts.query)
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
            if path == "/mobile/v1/pair":
                log.warning("手机配对请求被拒绝（%s）：%s", exc.code, exc.message)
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
            bridge.enqueue_uploaded(
                device["device_id"],
                saved,
                next_action=ticket.next_action,
                source=ticket.source,
                batch_id=ticket.batch_id,
                batch_total=ticket.batch_total,
            )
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

    def _send_browse_thumb(self, raw_query: str) -> None:
        """为授权目录图片提供高速缩略图与高清预览图（ETag/304 + 强安全头）。"""
        from . import browse as browse_mod

        bridge: MobileBridge = self.server.bridge  # type: ignore[attr-defined]
        q = parse_qs(raw_query)
        root_id = (q.get("root") or [""])[0]
        rel = (q.get("rel") or [""])[0]
        try:
            max_side = int((q.get("size") or ["360"])[0])
        except ValueError:
            max_side = 360
        roots = bridge.browse_roots()
        try:
            data, mime, etag = browse_mod.render_image_preview(roots, root_id, rel, max_side=max_side)
        except PermissionError as exc:
            raise MobileError(403, "PATH_DENIED", str(exc)) from exc
        except FileNotFoundError as exc:
            raise MobileError(404, "FILE_NOT_FOUND", str(exc)) from exc
        except ValueError as exc:
            raise MobileError(404, "ROOT_NOT_FOUND", str(exc)) from exc
        except TypeError as exc:
            raise MobileError(415, "UNSUPPORTED_MEDIA", str(exc)) from exc
        except Exception as exc:
            raise MobileError(500, "PREVIEW_FAILED", f"生成图片预览失败：{exc}") from exc

        if (self.headers.get("If-None-Match") or "").strip() == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "private, max-age=3600")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "sandbox")
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError) as exc:
            if not _is_client_disconnect(exc):
                raise
            log.debug("手机端中断拉取授权目录缩略图：%s", exc)

    def _send_note_image(self, sha: str) -> None:
        """仅允许读取未删除笔记引用的图片附件，带 ETag/304 与强安全头，绝不开放任意磁盘路径或可执行 MIME。"""
        from .. import notes as notes_mod

        bridge: MobileBridge = self.server.bridge  # type: ignore[attr-defined]
        row = bridge.storage._fetch_one(
            "SELECT 1 AS ok FROM attachments a JOIN notes n ON n.uid = a.note_uid "
            "WHERE a.sha256 = ? AND a.deleted_at IS NULL AND n.deleted_at IS NULL LIMIT 1",
            (sha,),
        )
        if not row:
            raise MobileError(404, "FILE_NOT_FOUND", "笔记附件不存在或已删除")
        blob = bridge.storage.get_blob(sha)
        if not blob:
            raise MobileError(404, "FILE_NOT_FOUND", "笔记附件尚未同步到本机")
        full = notes_mod.blob_abspath(bridge.storage, blob["rel_path"])
        if not full or not os.path.isfile(full):
            raise MobileError(404, "FILE_NOT_FOUND", "笔记附件文件尚未下载到本机")

        mime = str(blob.get("mime") or notes_mod.sniff_mime(b"", blob.get("ext") or "") or "").split(";")[0].strip().lower()
        if mime not in _SAFE_NOTE_IMAGE_MIMES:
            raise MobileError(403, "UNSUPPORTED_MEDIA", "移动端内联预览仅支持常见图片格式")

        etag = f'"{sha}"'
        if (self.headers.get("If-None-Match") or "").strip() == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        size = os.path.getsize(full)
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "private, max-age=86400")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "sandbox")
        self.end_headers()
        try:
            with open(full, "rb") as f:
                while True:
                    chunk = f.read(128 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError) as exc:
            if not _is_client_disconnect(exc):
                raise
            log.debug("手机端中断拉取笔记图片（%s）：%s", sha[:8], exc)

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

    # ---------- SSE 实时流（数据推送 + AI 逐字流式输出） ----------

    def _sse_begin(self) -> None:
        self.close_connection = True
        try:
            self.connection.settimeout(None)
        except OSError:
            pass
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache, no-store")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

    def _sse_write_raw(self, payload: bytes) -> bool:
        try:
            self.wfile.write(payload)
            self.wfile.flush()
            return True
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError) as exc:
            if not _is_client_disconnect(exc):
                log.debug("SSE 写入中断：%s", exc)
            return False

    def _sse_send(
        self,
        event: str | None = None,
        data: dict | str | None = None,
        *,
        event_id: str | int | None = None,
        comment: str | None = None,
    ) -> bool:
        lines: list[str] = []
        if comment is not None:
            lines.append(f": {comment}")
        if event_id is not None:
            lines.append(f"id: {event_id}")
        if event:
            lines.append(f"event: {event}")
        if data is not None:
            raw = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, separators=(",", ":"))
            for part in raw.splitlines() or [""]:
                lines.append(f"data: {part}")
        if not lines:
            return True
        buf = ("\n".join(lines) + "\n\n").encode("utf-8")
        return self._sse_write_raw(buf)

    def _handle_events_sse(self, device: dict) -> None:
        bridge: MobileBridge = self.server.bridge  # type: ignore[attr-defined]
        sub = bridge.events.subscribe(device["device_id"])
        self._sse_begin()
        try:
            if not self._sse_send(
                event="connected",
                event_id=bridge.events.seq,
                data={
                    "ok": True,
                    "seq": bridge.events.seq,
                    "ts": int(time.time() * 1000),
                    "heartbeat_sec": int(SSE_EVENTS_HEARTBEAT_SEC),
                },
            ):
                return
            while not bridge._closing:
                alive, seq, domains, alerts = sub.wait(timeout=SSE_EVENTS_HEARTBEAT_SEC)
                if not alive or bridge._closing:
                    break
                sent_any = False
                if domains:
                    if not self._sse_send(
                        event="change",
                        event_id=seq,
                        data={"domains": domains, "ts": int(time.time() * 1000)},
                    ):
                        break
                    sent_any = True
                for alert in alerts:
                    if not self._sse_send(
                        event="alert",
                        event_id=seq,
                        data=alert,
                    ):
                        return
                    sent_any = True
                if not sent_any:
                    if not self._sse_send(comment="ping"):
                        break
        finally:
            bridge.events.unsubscribe(sub)

    def _handle_ai_stream(self, device: dict, raw_query: str) -> None:
        bridge: MobileBridge = self.server.bridge  # type: ignore[attr-defined]
        q = parse_qs(raw_query)
        job_id = (q.get("job_id") or [""])[0].strip()
        job = bridge.router.get_ai_job(device, job_id)
        cond = job.get("cond")
        self._sse_begin()

        sent_text = ""
        sent_reasoning = ""
        sent_state_sig = ""
        sent_initial = False

        while not bridge._closing:
            with job["lock"]:
                snap = bridge.router.snapshot_ai_job_locked(job_id, job)
                if snap["done"] or not sent_initial:
                    pass
                else:
                    text_changed = snap["text"] != sent_text
                    reasoning_changed = snap["reasoning"] != sent_reasoning
                    state_obj = {
                        "activity": snap["activity"],
                        "events": snap["events"],
                        "proposals": snap["proposals"],
                        "citations": snap["citations"],
                        "model": snap["model"],
                    }
                    state_sig = json.dumps(state_obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
                    state_changed = state_sig != sent_state_sig
                    if not (text_changed or reasoning_changed or state_changed):
                        if cond is not None:
                            cond.wait(timeout=SSE_AI_HEARTBEAT_SEC)
                        else:
                            time.sleep(0.15)
                        if bridge._closing:
                            break
                        snap = bridge.router.snapshot_ai_job_locked(job_id, job)

            if bridge._closing:
                break

            state_obj = {
                "activity": snap["activity"],
                "events": snap["events"],
                "proposals": snap["proposals"],
                "citations": snap["citations"],
                "model": snap["model"],
            }
            state_sig = json.dumps(state_obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)

            if snap["done"]:
                self._sse_send(event="done", data=snap)
                break

            if not sent_initial:
                sent_initial = True
                sent_text = snap["text"]
                sent_reasoning = snap["reasoning"]
                sent_state_sig = state_sig
                if not self._sse_send(event="snapshot", data=snap):
                    break
                continue

            emitted = False
            cur_text = snap["text"]
            cur_reasoning = snap["reasoning"]

            if cur_text != sent_text or cur_reasoning != sent_reasoning:
                # 正常追加只推增量 delta；工具轮切换若重置了 text/reasoning 则回退整帧 snapshot
                text_appended = cur_text.startswith(sent_text)
                reason_appended = cur_reasoning.startswith(sent_reasoning)
                if text_appended and reason_appended:
                    delta_payload = {
                        "job_id": job_id,
                        "text_delta": cur_text[len(sent_text):],
                        "reasoning_delta": cur_reasoning[len(sent_reasoning):],
                    }
                    sent_text = cur_text
                    sent_reasoning = cur_reasoning
                    if not self._sse_send(event="delta", data=delta_payload):
                        break
                    emitted = True
                else:
                    sent_text = cur_text
                    sent_reasoning = cur_reasoning
                    sent_state_sig = state_sig
                    if not self._sse_send(event="snapshot", data=snap):
                        break
                    continue

            if state_sig != sent_state_sig:
                sent_state_sig = state_sig
                if not self._sse_send(event="state", data={"job_id": job_id, **state_obj}):
                    break
                emitted = True

            if not emitted:
                if not self._sse_send(comment="ping"):
                    break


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
        self.events = MobileEventBroker()
        self._closing = False
        self._touch_cache: dict[str, tuple[float, str, str]] = {}
        self._received_cache: tuple[float, list[dict]] | None = None
        self._batch_lock = threading.Lock()
        self._pending_batches: dict[tuple[str, str, str], dict] = {}
        self.router = MobileRouter(self)

    def _on_storage_change(self, domains: set[str]) -> None:
        if domains and not self._closing:
            self.events.publish(*domains)

    def _on_notifier_alert(self, alert: dict) -> None:
        if alert and not self._closing:
            self.events.publish_alert(alert)

    def touch_device_throttled(self, device_id: str, ip: str = "", app_version: str = "") -> None:
        """节流落库在线时间（每设备 30s 最多写 1 次 SQLite，IP/版本变化立即落库），消除并发写锁争抢。"""
        now = time.monotonic()
        with self._lock:
            prev = self._touch_cache.get(device_id)
            if (
                prev is not None
                and (now - prev[0]) < _TOUCH_THROTTLE_SEC
                and prev[1] == ip
                and (not app_version or prev[2] == app_version)
            ):
                return
            self._touch_cache[device_id] = (now, ip, app_version or (prev[2] if prev else ""))
        try:
            self.storage.touch_mobile_device(device_id, ip=ip, app_version=app_version)
        except Exception as exc:
            log.debug("更新手机在线时间跳过：%s", exc)

    def invalidate_received_cache(self) -> None:
        with self._lock:
            self._received_cache = None

    def publish_event(self, *domains: str) -> int:
        """手动广播非 SQLite 域变更（如共享文件清单、设备权限）。"""
        if "shared" in domains:
            self.invalidate_received_cache()
        if self._closing:
            return self.events.seq
        return self.events.publish(*domains)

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

            self._closing = False
            self.events.reset()
            if hasattr(self.storage, "add_change_listener"):
                self.storage.add_change_listener(self._on_storage_change)
            if self.notifier is not None and hasattr(self.notifier, "add_alert_listener"):
                self.notifier.add_alert_listener(self._on_notifier_alert)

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
            self._closing = True
            server, self._server = self._server, None
            udp, self._udp = self._udp, None
            self.port = 0
            self.discovery_port = 0
            self.pair_qr_b64 = ""
            self.pairing.cancel()
        if hasattr(self.storage, "remove_change_listener"):
            self.storage.remove_change_listener(self._on_storage_change)
        if self.notifier is not None and hasattr(self.notifier, "remove_alert_listener"):
            self.notifier.remove_alert_listener(self._on_notifier_alert)
        # 先关闭全部 SSE 长连接与等待中的 AI 流，防止 server.shutdown() 阻塞
        self._flush_all_pending_batches()
        self.events.close_all()
        self.router.notify_all_ai_jobs()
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
        now = time.monotonic()
        with self._lock:
            cached = self._received_cache
            if cached is not None and (now - cached[0]) < _RECEIVED_CACHE_TTL_SEC:
                return list(cached[1][: max(1, int(limit))])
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
        with self._lock:
            self._received_cache = (now, out[:200])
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

    def enqueue_uploaded(
        self,
        device_id: str,
        saved: list[dict],
        *,
        next_action: str = "inbox",
        source: str = "app",
        batch_id: str = "",
        batch_total: int = 1,
    ) -> None:
        """多文件批次合并入口：
        - 带 `batch_id` + `batch_total > 1` 时按精确批号聚合，凑齐最后一张即 0ms 立刻合并入工作台/收件箱并弹 1 张汇总通知；
        - 兜底 4.5s 超时（防止中途单张失败/取消导致已传文件卡住）；
        - 未带 `batch_id` 的连续多张工作台推送也做 1.4s 合并窗口，兼容旧版客户端。
        """
        if not saved:
            return
        act = str(next_action or "inbox").strip().lower()
        is_workbench = act in ("image_work", "pdf_work", "media_work")
        expected = max(1, int(batch_total or 1))
        bid = str(batch_id or "").strip()

        # 单文件且非工作台直通：直接立即走原逻辑，零延迟
        if not bid and expected <= 1 and not is_workbench:
            self.notify_uploaded(saved, next_action=act, source=source)
            return

        # 显式单文件批次（batch_total == 1）：无需等待，直接立即处理
        if bid and expected <= 1:
            self.notify_uploaded(saved, next_action=act, source=source)
            return

        key = (str(device_id or ""), act, bid or "_auto")
        delay_sec = 4.5 if (bid and expected > 1) else 1.4
        ready_batch = None

        with self._batch_lock:
            entry = self._pending_batches.get(key)
            if entry is None:
                entry = {
                    "saved": [],
                    "seen": set(),
                    "next_action": act,
                    "source": source,
                    "expected": expected if bid else 0,
                    "timer": None,
                }
                self._pending_batches[key] = entry
            for item in saved:
                p = str(item.get("path") or "")
                if p and p in entry["seen"]:
                    continue
                if p:
                    entry["seen"].add(p)
                entry["saved"].append(item)
            if entry["timer"] is not None:
                entry["timer"].cancel()
                entry["timer"] = None

            reached = (
                (entry["expected"] > 0 and len(entry["saved"]) >= entry["expected"])
                or len(entry["saved"]) >= 30
            )
            if reached:
                ready_batch = self._pending_batches.pop(key, None)
            else:
                timer = threading.Timer(delay_sec, self._flush_batch_key, args=(key,))
                timer.daemon = True
                entry["timer"] = timer
                timer.start()

        if ready_batch is not None:
            self.notify_uploaded(
                ready_batch["saved"],
                next_action=ready_batch["next_action"],
                source=ready_batch["source"],
            )

    def _flush_batch_key(self, key: tuple[str, str, str]) -> None:
        with self._batch_lock:
            entry = self._pending_batches.pop(key, None)
            if entry and entry.get("timer") is not None:
                entry["timer"].cancel()
        if entry and entry.get("saved"):
            self.notify_uploaded(
                entry["saved"],
                next_action=entry["next_action"],
                source=entry["source"],
            )

    def _flush_all_pending_batches(self) -> None:
        with self._batch_lock:
            entries = list(self._pending_batches.values())
            self._pending_batches.clear()
        for entry in entries:
            if entry.get("timer") is not None:
                entry["timer"].cancel()
            if entry.get("saved"):
                try:
                    self.notify_uploaded(
                        entry["saved"],
                        next_action=entry["next_action"],
                        source=entry["source"],
                    )
                except Exception as exc:
                    log.debug("关闭前刷新待合并上传批次跳过：%s", exc)

    def notify_uploaded(self, saved: list[dict], *, next_action: str = "inbox", source: str = "app") -> None:
        if not saved:
            return
        if next_action in ("screenshot", "clipboard"):
            # 新截图/剪贴板同步：写入系统剪贴板（图片或路径）
            first_path = str(saved[0].get("path") or "")
            if first_path and os.path.isfile(first_path):
                try:
                    from .. import clipboard as clip_mod

                    copied = False
                    if first_path.lower().endswith((".png", ".jpg", ".jpeg", ".webp", ".bmp")):
                        try:
                            from PIL import Image

                            with Image.open(first_path) as image:
                                copied = clip_mod.write_image(image)
                        except (ImportError, OSError, ValueError) as exc:
                            log.debug("手机图片无法写入剪贴板，改用文件路径：%s", exc)
                    if not copied:
                        clip_mod.write_text(first_path)
                except Exception as exc:
                    log.debug("同步手机文件写入剪贴板跳过：%s", exc)
        if next_action in ("image_work", "pdf_work", "media_work"):
            label_map = {
                "image_work": ("图片工作台", "image", "#/images"),
                "pdf_work": ("PDF 工具箱", "pdf", "#/pdftools"),
                "media_work": ("音视频工作台", "media", "#/videos"),
            }
            wb_label, wb_kind, wb_route = label_map[next_action]
            saved_paths = [str(x.get("path") or "") for x in saved[:20] if str(x.get("path") or "")]
            if next_action == "media_work" and saved_paths:
                if all(os.path.splitext(p)[1].lower() in _AUDIO_EXTS for p in saved_paths):
                    wb_route = "#/audio"
            # 预先授权上传文件白名单路径，点击电脑提醒卡直接打开对应工作台自动载入文件
            try:
                from ..web_streams import FileStreamsMixin

                for sp in saved_paths:
                    if os.path.isfile(sp):
                        FileStreamsMixin.allow_user_path(sp)
            except Exception as exc:
                log.debug("工作台直通路径授权跳过：%s", exc)
            wb_hash = (
                f"{wb_route}?" + "&".join(f"in={quote(p, safe='')}" for p in saved_paths)
                if saved_paths
                else wb_route
            )
            names = "、".join(str(x.get("name") or "") for x in saved[:3])
            if len(saved) > 3:
                names += f" 等 {len(saved)} 个文件"
            paths_text = "\n".join(saved_paths[:10])
            # 记录直通工作台事件与收件箱入口，并弹出桌面提示（仅本机弹窗，点击直达工作台）
            try:
                from .. import inbox as inbox_mod

                item = inbox_mod.capture_files(
                    self.storage,
                    source="mshare",
                    title=f"待处理（{wb_label}）：{names}"[:100],
                    files=saved,
                    text=f"目标工作台：{wb_label}\n文件路径：\n{paths_text}",
                    source_ref=saved_paths[0] if saved_paths else "",
                )
                self.fire_event(
                    "mobile.workbench_queued",
                    {
                        "kind": wb_kind,
                        "label": wb_label,
                        "url": wb_hash,
                        "inbox_id": item.get("id"),
                        "paths": saved_paths,
                    },
                )
            except Exception as exc:
                log.warning("手机文件直通 %s 记录失败：%s", wb_label, exc)
            if self.notifier is not None:
                try:
                    mon_stub = {"name": wb_label, "id": None, "url": wb_hash}
                    tip = f"手机发来待处理文件：{names}（点击直达{wb_label}）"
                    if hasattr(self.notifier, "send_local"):
                        self.notifier.send_local(mon_stub, "remind", tip)
                    elif hasattr(self.notifier, "send_state"):
                        self.notifier.send_state(mon_stub, "remind", tip, local_only=True)
                except Exception as exc:
                    log.debug("工作台桌面通知跳过：%s", exc)
            self.publish_event("shared")
            return
        if next_action == "files":
            # 仅存收件目录，不写入收件箱列表；仍通知手机刷新收件/统计
            self.publish_event("shared")
            return
        if callable(self._on_uploaded):
            try:
                self._on_uploaded(saved)
            except Exception as exc:
                log.warning("手机伴侣上传后处理失败：%s", exc)
        self.publish_event("shared")

    def fire_event(self, event_name: str, payload: dict) -> None:
        if callable(self._fire_event):
            try:
                self._fire_event(event_name, payload)
            except Exception as exc:
                log.debug("手机伴侣触发事件跳过（%s）：%s", event_name, exc)
