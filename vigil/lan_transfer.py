"""局域网设备直传：独立传输服务 + 配对 + 流式推送。

与「手机传文件」（vigil/lan_share.py）是两条并列链路：那边对端是手机浏览器，
扫码走网页；这边对端是**另一台电脑**，双方用配对码互认后，文件从发送方磁盘
直读、经 socket 流式送到接收方磁盘，全程不落中间、不经云端、不做 base64。

三条硬纪律：
1. **关闭是真关闭**：stop() 关掉监听 socket，不是「不响应」——不用的时候不留
   任何对外端口（这是用户提的「不用就关」要求）。
2. **传输端口永不提供读本机文件的能力**：只收不读，落地路径严格限制在收件
   根目录内。对方就算拿到签名也拿不到本机任何文件。
3. **速度靠流式换**：单请求整传（Content-Length 已知）+ 1MB 大缓冲 +
   TCP_NODELAY，不做 multipart 分块、不做 JSON 包裹、不做压缩——这几处是
   局域网传输慢的头号来源。

协议（路径前缀 /lt）：
    GET  /lt/ping            → {device_id, name}（只暴露身份，不暴露配对码）
    POST /lt/pair            → 用配对码互认，body {code, device_id, name}
    POST /lt/push            → 流式收文件（头 X-Lan-Dev/Tid/File/Size/Sig/Ts）
    GET  /lt/status          → 收件进度（?tid=）
    POST /lt/cancel          → 取消收件（body {tid}）

鉴权：配对成功后双方派生同一把密钥（由配对码 + 两端 device_id 决定），
之后每个请求带 `X-Lan-Sig = HMAC-SHA256(密钥, ts:method:path)` 与 `X-Lan-Ts`，
接收方按已配对设备查密钥并校验时间偏移（±SIG_SKEW_SEC）。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets as _secrets
import socket
import threading
import time
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote

log = logging.getLogger("vigil.lan_transfer")

PROTO = "daymark-lan-v1"
SIG_SKEW_SEC = 300          # 签名时间戳允许的偏移（秒）
CHUNK = 1 << 20             # 1MB：读写块越大，Python 层调用越少
SOCK_BUF = 4 << 20          # socket 收发缓冲（Windows 默认 64KB 是慢的主因）
PUSH_TIMEOUT = 3600         # 单次推送超时（秒）：大文件慢也要给足
DEFAULT_PORT = 45301        # 固定监听端口：配对关系要跨重启活着，端口就不能变
KEY_VER = 1                 # 凭据推导版本：推导方式变了就 +1，老 peer 需重新配对

# Windows 保留名 + 危险字符：落地文件名一律过这一道
_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def gen_code() -> str:
    """6 位配对码：够短好手输，够长挡住随手试。"""
    return f"{_secrets.randbelow(1000000):06d}"


def pair_key(code: str, id_a: str, id_b: str) -> str:
    """配对码 + 两端 device_id → 共享密钥（两端各自算出同一把）。

    密钥不经过网络：双方各自用「配对码 + 对方 device_id」推导。
    device_id 排序后参与，保证两端算出同一值。
    """
    raw = f"{PROTO}:{str(code or '').strip()}:{min(id_a, id_b)}:{max(id_a, id_b)}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def sign_key(key: str, ts_ms: int, method: str, path: str) -> str:
    msg = f"{int(ts_ms)}:{str(method).upper()}:{path}".encode("utf-8")
    return hmac.new(str(key or "").encode("utf-8"), msg, hashlib.sha256).hexdigest()


def verify_sign(key: str, ts_ms: int, method: str, path: str,
                sig: str, skew_sec: int = SIG_SKEW_SEC) -> bool:
    """校验签名 + 时间偏移；任何一项不过就 False（不抛异常）。"""
    try:
        ts = int(ts_ms)
    except (TypeError, ValueError):
        return False
    if abs(time.time() - ts / 1000.0) > skew_sec:
        return False
    if not key or not sig:
        return False
    expect = sign_key(key, ts, method, path)
    return hmac.compare_digest(expect, str(sig))


def safe_name(name: str, fallback: str = "file") -> str:
    """文件名净化：去路径分隔符与控制字符、挡 Windows 保留名、限长。"""
    text = _BAD_CHARS.sub("_", str(name or "")).strip().strip(".")
    text = text.replace("..", "_")
    if not text:
        text = fallback
    stem, dot, ext = text.rpartition(".")
    if dot and stem.upper() in _RESERVED:
        text = f"_{text}"
    elif text.upper() in _RESERVED:
        text = f"_{text}"
    return text[:180] or fallback


def _dedupe(path: str) -> str:
    """同名加 (1)(2)：与文件管理的重命名口径一致。"""
    if not os.path.exists(path):
        return path
    stem, ext = os.path.splitext(path)
    for i in range(1, 1000):
        cand = f"{stem} ({i}){ext}"
        if not os.path.exists(cand):
            return cand
    return f"{stem} ({int(time.time())}){ext}"


class LanTransfer:
    """一台设备的传输服务：监听、收件、配对、推送。"""

    def __init__(self, storage, inbox_root: str, device_name: str = "",
                 on_received=None, bind_host: str = "0.0.0.0"):
        self.storage = storage
        self.inbox_root = os.path.abspath(inbox_root)
        self.device_name = device_name or os.environ.get("COMPUTERNAME") or "日迹设备"
        self.device_id = self._device_id()
        self.code = ""
        self.port = 0
        self.bind_host = bind_host       # 测试走 127.0.0.1，正式走 0.0.0.0
        self.on_received = on_received          # 收到文件后的回调（通知用）
        self._server: ThreadingHTTPServer | None = None
        self._lock = threading.RLock()
        self._recv: dict = {}                 # tid → 收件状态
        self._cancelled: set = set()          # 被取消的 tid

    # ---------- 身份 ----------

    def _lan_ip(self) -> str:
        """本机的局域网 IP（与 lan_share.lan_ip 同一口径）。"""
        from .lan_share import lan_ip
        try:
            return lan_ip()
        except Exception:
            return ""

    def _device_id(self) -> str:
        """设备号：首次生成后落 settings，重启不变（配对关系靠它认人）。"""
        try:
            stored = self.storage.get_setting("lan", {}) or {}
        except Exception:
            stored = {}
        did = str(stored.get("device_id") or "").strip()
        if not did:
            did = _secrets.token_hex(6)
            try:
                self.storage.set_setting("lan", {**(stored or {}), "device_id": did})
            except Exception as e:
                log.warning("局域网传输：设备号落库失败（本次运行内仍可用）：%s", e)
        return did

    # ---------- 长期凭据 ----------

    def _cfg(self) -> dict:
        """跨重启要记住的项：固定端口 + 固定配对码。

        这两个必须是**长期**的。对方重启后若端口或码变了，本机存的地址与
        密钥就全废了——而地址只在「传输成功后」才刷新，连不上就永远更新
        不了（死锁，不是降级）。固定之后，对方重启后地址与密钥都不变，
        配对关系自动延续。
        """
        try:
            from .settings_contract import lan_settings
            return lan_settings(self.storage)
        except Exception as e:
            log.warning("局域网传输：读取设置失败，用默认端口：%s", e)
            return {"port": DEFAULT_PORT, "pair_code": ""}

    def _store_setting(self, patch: dict) -> None:
        try:
            stored = self.storage.get_setting("lan", {}) or {}
            self.storage.set_setting("lan", {**(stored or {}), **patch})
        except Exception as e:
            log.warning("局域网传输：设置落库失败：%s", e)

    def _pair_code(self) -> str:
        """取配对码：没有就生成一个并落库，之后一直复用（不再每次启动换）。"""
        code = str(self._cfg().get("pair_code") or "").strip()
        if len(code) == 6 and code.isdigit():
            return code
        code = gen_code()
        self._store_setting({"pair_code": code})
        return code

    def reset_code(self) -> str:
        """重置配对码：旧码立刻失效，已配对设备需要重新配对一次。"""
        code = gen_code()
        self._store_setting({"pair_code": code})
        self.code = code
        log.info("局域网传输：配对码已重置")
        return code

    # ---------- 生命周期 ----------

    def start(self) -> dict:
        with self._lock:
            if self._server is not None:
                return self.status()
            os.makedirs(self.inbox_root, exist_ok=True)
            self.code = self._pair_code()
            port = int(self._cfg().get("port") or DEFAULT_PORT)
            try:
                from .lan_share import _QuietLanServer
                server = _QuietLanServer((self.bind_host, port), _Handler)
            except OSError as e:
                # 端口被占：明确报出来，**不静默回退随机端口**——
                # 回退就等于又回到「每次重启都失效」的老问题
                raise OSError(
                    f"端口 {port} 被占用，无法开启局域网传输。"
                    "请关掉占用它的程序，或到「设置 → 局域网传输」换一个端口"
                ) from e
            server.daemon_threads = True
            server.transfer = self
            thread = threading.Thread(target=server.serve_forever,
                                      name="vigil-lan-transfer", daemon=True)
            thread.start()
            self._server = server
            self.port = server.server_address[1]
            log.info("局域网传输：已开启（端口 %s，配对码 %s）", self.port, self.code)
            return self.status()

    def stop(self) -> dict:
        """真关闭：关监听 socket、停线程、清配对码（不留对外端口）。"""
        with self._lock:
            server, self._server = self._server, None
            self.code = ""
            self.port = 0
        if server is not None:
            try:
                server.shutdown()
            finally:
                server.server_close()
            log.info("局域网传输：已关闭（监听端口已释放）")
        return self.status()

    @property
    def running(self) -> bool:
        return self._server is not None

    def status(self) -> dict:
        from .lan_share import lan_ip
        with self._lock:
            running = self._server is not None
            code, port = self.code, self.port
            # 正在收的文件（前端要显示「接收中 + 进度」）；
            # 终态条目留 10 分钟让 /lt/status 还能查到，之后清掉，别让字典无限长
            now = time.time()
            for tid in [k for k, v in self._recv.items()
                        if v.get("state") != "receiving"
                        and now - float(v.get("at") or 0) > 600]:
                self._recv.pop(tid, None)
            receiving = [
                {"tid": tid, "file_name": v.get("file_name") or "",
                 "size": int(v.get("size") or 0),
                 "received": int(v.get("received") or 0),
                 "peer_name": v.get("peer_name") or "",
                 "peer_id": v.get("peer_id") or ""}
                for tid, v in self._recv.items()
                if v.get("state") == "receiving"
            ]
        return {
            "running": running,
            "port": port,
            "ip": lan_ip(),
            "code": code,
            "device_id": self.device_id,
            "device_name": self.device_name,
            "inbox": self.inbox_root,
            "proto": PROTO,
            "receiving": receiving,
        }

    # ---------- 配对 ----------

    def pair_with(self, ip: str, port: int, code: str,
                  name: str = "") -> dict:
        """向对方发起配对：先 ping 拿 device_id，再用配对码互认。

        端口是**必填**的：服务监听的是随机端口（对方页面顶部写着），
        留空等于连一个没人听的端口，报 10061「积极拒绝」很难懂。
        """
        host = str(ip or "").strip()
        if not host:
            raise ValueError("请填写对方 IP")
        code = str(code or "").strip()
        if len(code) != 6 or not code.isdigit():
            raise ValueError("配对码是 6 位数字")
        try:
            target_port = int(port or 0)
        except (TypeError, ValueError):
            target_port = 0
        if not (1 <= target_port <= 65535):
            raise ValueError("请填写对方端口（对方页面顶部有 IP 和端口）")
        try:
            ping = self._request(host, target_port, "GET", "/lt/ping")
        except OSError as e:
            raise ConnectionError(
                f"连不上对方 {host}:{target_port}（{e}）。"
                "请确认对方已开启局域网传输、端口填的是它页面上的那个，"
                "并检查防火墙是否放行") from e
        peer_id = str(ping.get("device_id") or "")
        if not peer_id:
            raise ValueError("对方没有响应，可能地址或端口不对")
        body = {"code": code, "device_id": self.device_id,
                "name": self.device_name,
                # 带上自己的监听端口：对方是「被配对方」，它只看到我这条连接的
                # 临时端口，不报这个数就没法回传给我（发了也只会发给自己）
                "port": self.port}
        resp = self._request(host, target_port, "POST", "/lt/pair", body=body)
        if not resp.get("ok"):
            raise ValueError(str(resp.get("error") or "配对失败：配对码不正确"))
        peer_name = str(resp.get("name") or name or peer_id)
        # 双方各自推导同一把密钥（不经过网络）
        key = pair_key(code, self.device_id, peer_id)
        self._save_peer(peer_id, peer_name, key, host, target_port)
        return {"ok": True, "peer": self._peer_row(peer_id)}

    def _save_peer(self, peer_id: str, name: str, key: str,
                   ip: str = "", port: int = 0) -> None:
        from . import secrets as secret_box
        try:
            self.storage.save_lan_peer(peer_id, name, secret_box.protect(key),
                                       ip, port, key_ver=KEY_VER)
        except Exception as e:
            log.warning("局域网传输：配对信息落库失败：%s", e)

    def _peer_row(self, peer_id: str) -> dict:
        row = self.storage.get_lan_peer(peer_id) or {}
        return {
            "device_id": peer_id,
            "name": str(row.get("name") or peer_id),
            "last_ip": str(row.get("last_ip") or ""),
            "last_port": int(row.get("last_port") or 0),
            "paired_at": int(row.get("paired_at") or 0),
            "last_seen": int(row.get("last_seen") or 0),
            # 凭据版本对不上 = 这行是按老规则配的，密钥已经用不了了
            "needs_repair": int(row.get("key_ver") or 0) != KEY_VER,
        }

    def peers(self) -> list:
        rows = self.storage.list_lan_peers() or []
        return [self._peer_row(str(r.get("device_id") or "")) for r in rows]

    def remove_peer(self, peer_id: str) -> dict:
        self.storage.delete_lan_peer(str(peer_id or ""))
        return {"ok": True}

    def _peer_key(self, peer_id: str) -> str:
        from . import secrets as secret_box
        row = self.storage.get_lan_peer(str(peer_id or "")) or {}
        raw = str(row.get("secret") or "")
        if not raw:
            return ""
        try:
            return secret_box.unprotect(raw)
        except Exception as e:
            log.warning("局域网传输：设备密钥解密失败：%s", e)
            return ""

    # ---------- 推送（发送方） ----------

    def send_file(self, peer_id: str, path: str, tid: str = "",
                  on_progress=None) -> dict:
        """把一个文件流式推给对方；进度由 on_progress(sent, size) 回调回报。"""
        peer = self.storage.get_lan_peer(str(peer_id or "")) or {}
        key = self._peer_key(peer_id)
        if not key:
            raise ValueError("设备未配对")
        if int(peer.get("key_ver") or 0) != KEY_VER:
            raise ValueError("对方需要重新配对（凭据已升级），点「重新配对」再来一次")
        src = os.path.abspath(os.path.expanduser(str(path or "").strip().strip('"')))
        if not os.path.isfile(src):
            raise ValueError("文件不存在或已被移动")
        size = os.path.getsize(src)
        tid = tid or _secrets.token_hex(8)
        host = str(peer.get("last_ip") or "")
        port = int(peer.get("last_port") or 0)
        if not host or not port:
            raise ValueError("对方地址不可用，请重新配对")
        # 防呆：地址指向自己 = 配对时把对方端口记成了自己的（老坑），
        # 这种情况下发出去只会被自己的 403 打断，表现为「传了 1MB 就断」
        if port == self.port and host in (self._lan_ip(), "127.0.0.1", "localhost"):
            raise ValueError("对方地址指向了本机，请让对方重新发起一次配对")
        name = os.path.basename(src)
        headers = {
            "Content-Type": "application/octet-stream",
            "X-Lan-Dev": self.device_id,
            "X-Lan-Tid": tid,
            # 文件名走百分号编码：HTTP 头只能装 latin-1，中文名直接 putheader 会炸
            "X-Lan-File": quote(name, safe=""),
            "X-Lan-Size": str(size),
        }
        conn = HTTPConnection(host, port, timeout=PUSH_TIMEOUT)
        try:
            conn.putrequest("POST", "/lt/push")
            for k, v in headers.items():
                conn.putheader(k, v)
            conn.putheader("Content-Length", str(size))
            ts = int(time.time() * 1000)
            conn.putheader("X-Lan-Ts", str(ts))
            conn.putheader("X-Lan-Sig", sign_key(key, ts, "POST", "/lt/push"))
            conn.endheaders()
            sent = 0
            last_report = 0.0
            with open(src, "rb", buffering=0) as fh:
                while True:
                    if tid in self._cancelled:
                        raise InterruptedError("已取消")
                    chunk = fh.read(CHUNK)
                    if not chunk:
                        break
                    conn.send(chunk)
                    sent += len(chunk)
                    if on_progress and time.monotonic() - last_report > 0.2:
                        last_report = time.monotonic()
                        try:
                            on_progress(sent, size)
                        except Exception as e:
                            log.debug("局域网传输：进度回调失败：%s", e)
            resp = conn.getresponse()
            body = resp.read().decode("utf-8", "replace")
            try:
                data = json.loads(body or "{}")
            except ValueError:
                data = {}
            if resp.status != 200 or not data.get("ok"):
                raise ValueError(str(data.get("error") or f"对方返回 {resp.status}"))
            self.storage.touch_lan_peer(str(peer_id), host, port)
            return {"ok": True, "tid": tid, "sent": sent, "size": size,
                    "saved_path": str(data.get("path") or ""),
                    "peer_name": str(data.get("peer_name") or peer.get("name") or "")}
        finally:
            try:
                conn.close()
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)

    def cancel(self, tid: str) -> dict:
        """取消传输：本地置旗标（推送线程下一块就退出），并通知对方丢弃。"""
        tid = str(tid or "")
        self._cancelled.add(tid)
        row = self.storage.get_lan_transfer(tid) or {}
        peer_id = str(row.get("peer_id") or "")
        peer = self.storage.get_lan_peer(peer_id) or {}
        host = str(peer.get("last_ip") or "")
        port = int(peer.get("last_port") or 0)
        if host and port:
            try:
                self._request(host, port, "POST", "/lt/cancel", body={"tid": tid},
                              key=self._peer_key(peer_id))
            except Exception as e:
                log.info("局域网传输：通知对方取消失败（本地已取消）：%s", e)
        return {"ok": True}

    # ---------- HTTP 客户端小工具 ----------

    def _request(self, host: str, port: int, method: str, path: str,
                 body: dict | None = None, key: str = "") -> dict:
        """带签名的 JSON 请求（配对请求本身不签名）。"""
        payload = json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
        conn = HTTPConnection(host, port, timeout=30)
        try:
            conn.request(method, path, body=payload,
                         headers={"Content-Type": "application/json",
                                  "Content-Length": str(len(payload))})
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", "replace")
            try:
                return json.loads(raw or "{}")
            except ValueError:
                return {"ok": False, "error": raw[:200] or f"HTTP {resp.status}"}
        finally:
            try:
                conn.close()
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "DaymarkLANTransfer/1.0"
    timeout = PUSH_TIMEOUT
    disable_nagle_algorithm = True      # 小包直发，别等 Nagle 攒数据

    def log_message(self, fmt, *args):   # noqa: N802 - 配对码/密钥不进日志
        pass

    @property
    def svc(self) -> LanTransfer:
        return getattr(self.server, "transfer", None)

    # ---- 响应 ----

    def _json(self, obj, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError) as exc:
            log.debug("局域网对端断开响应连接：%s", exc)

    def _error(self, status: int, message: str) -> None:
        self._json({"ok": False, "error": message}, status)

    # ---- 鉴权 ----

    def _auth(self, path: str) -> str:
        """校验签名；返回对方 device_id（失败返回空串）。"""
        svc = self.svc
        peer_id = str(self.headers.get("X-Lan-Dev") or "")
        ts = self.headers.get("X-Lan-Ts") or ""
        sig = self.headers.get("X-Lan-Sig") or ""
        if not peer_id:
            self._error(401, "缺少设备标识")
            return ""
        key = svc._peer_key(peer_id)
        if not key:
            self._error(403, "设备未配对")
            return ""
        if not verify_sign(key, ts, self.command, path, sig):
            self._error(401, "签名校验失败")
            return ""
        return peer_id

    # ---- 路由 ----

    def do_GET(self):   # noqa: N802
        svc = self.svc
        if svc is None:
            self._error(503, "服务未就绪")
            return
        path = self.path.split("?")[0]
        if path == "/lt/ping":
            self._json({"ok": True, "device_id": svc.device_id,
                        "name": svc.device_name, "proto": PROTO})
            return
        if path == "/lt/status":
            if not self._auth(path):
                return
            tid = self._query("tid")
            with svc._lock:
                st = dict(svc._recv.get(tid) or {})
            if not st:
                self._error(404, "没有这条传输")
                return
            self._json({"ok": True, **st})
            return
        self._error(404, "not found")

    def do_POST(self):   # noqa: N802
        svc = self.svc
        if svc is None:
            self._error(503, "服务未就绪")
            return
        path = self.path.split("?")[0]
        if path == "/lt/pair":
            self._pair()
            return
        if path == "/lt/push":
            self._push()
            return
        if path == "/lt/cancel":
            if not self._auth(path):
                return
            body = self._read_json()
            tid = str(body.get("tid") or "")
            with svc._lock:
                st = svc._recv.get(tid)
                if st is not None:
                    st["cancel"] = True
                    st["state"] = "cancelled"
            svc._cancelled.add(tid)
            self._json({"ok": True})
            return
        self._error(404, "not found")

    # ---- 具体动作 ----

    def _query(self, key: str) -> str:
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(self.path or "").query)
        return (q.get(key) or [""])[0]

    def _read_json(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return {}
        return data if isinstance(data, dict) else {}

    def _pair(self) -> None:
        """配对：对方报来的配对码与本机一致才认。双方各自推导同一把密钥。"""
        svc = self.svc
        body = self._read_json()
        code = str(body.get("code") or "").strip()
        peer_id = str(body.get("device_id") or "").strip()
        peer_name = str(body.get("name") or "").strip()[:60]
        if not code or code != svc.code:
            self._error(403, "配对码不正确")
            return
        if not peer_id:
            self._error(400, "缺少设备标识")
            return
        key = pair_key(code, svc.device_id, peer_id)
        from . import secrets as secret_box
        # 对方（发起方）的监听端口由它在请求里报上来——连接本身的源端口是
        # 临时端口，不是它对外服务的那一个（2026-10-27 踩过：这里写成自己端口
        # → 发送方把文件发回自己，403 关连接 → 发送端报 10053）
        try:
            peer_port = int(body.get("port") or 0)
        except (TypeError, ValueError):
            peer_port = 0
        try:
            svc.storage.save_lan_peer(peer_id, peer_name or peer_id,
                                      secret_box.protect(key),
                                      str(self.client_address[0]), peer_port,
                                      key_ver=KEY_VER)
        except Exception as e:
            log.warning("局域网传输：保存配对设备失败：%s", e)
        log.info("局域网传输：已与设备 %s（%s）配对", peer_id, peer_name or peer_id)
        self._json({"ok": True, "device_id": svc.device_id,
                    "name": svc.device_name, "peer_name": peer_name})

    def _push(self) -> None:
        """收件：流式落盘，.part 临时文件 + 完成后改名。"""
        svc = self.svc
        path = self.path.split("?")[0]
        if not self._auth(path):
            return
        peer_id = str(self.headers.get("X-Lan-Dev") or "")
        tid = str(self.headers.get("X-Lan-Tid") or "")[:40] or _secrets.token_hex(8)
        raw_name = unquote(str(self.headers.get("X-Lan-File") or "file"))
        try:
            total = int(self.headers.get("X-Lan-Size") or 0)
        except (TypeError, ValueError):
            total = 0
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except (TypeError, ValueError):
            length = 0
        peer = svc.storage.get_lan_peer(peer_id) or {}
        peer_name = safe_name(str(peer.get("name") or peer_id), "设备")
        folder = os.path.abspath(os.path.join(svc.inbox_root, peer_name))
        os.makedirs(folder, exist_ok=True)
        final = _dedupe(os.path.join(folder, safe_name(raw_name)))
        part = final + ".part"
        state = {"tid": tid, "size": total or length, "received": 0,
                 "state": "receiving", "peer_id": peer_id,
                 "peer_name": peer_name, "file_name": os.path.basename(final),
                 "path": "", "error": "", "cancel": False,
                 "at": time.time()}
        with svc._lock:
            svc._recv[tid] = state
        svc.storage.add_lan_transfer(
            tid, "in", peer_id, peer_name, os.path.basename(final),
            state["size"], "receiving", "", "")
        received = 0
        try:
            with open(part, "wb", buffering=0) as fh:
                remaining = length
                while remaining > 0:
                    if state.get("cancel"):
                        raise InterruptedError("对方已取消")
                    chunk = self.rfile.read(min(CHUNK, remaining))
                    if not chunk:
                        break
                    fh.write(chunk)
                    received += len(chunk)
                    remaining -= len(chunk)
                    state["received"] = received
                fh.flush()
            os.replace(part, final)
            state["state"] = "done"
            state["path"] = final
            svc.storage.update_lan_transfer(tid, state="done", local_path=final)
            log.info("局域网传输：收到 %s（来自 %s，%s 字节）",
                     os.path.basename(final), peer_name, received)
            if svc.on_received:
                try:
                    svc.on_received(os.path.basename(final), peer_name, final)
                except Exception as e:
                    log.warning("局域网传输：收件通知失败：%s", e)
            self._json({"ok": True, "path": final, "size": received,
                        "peer_name": peer_name})
        except InterruptedError:
            _silent_remove(part)
            state["state"] = "cancelled"
            svc.storage.update_lan_transfer(tid, state="cancelled")
            self._error(499, "传输已取消")
        except Exception as e:
            _silent_remove(part)
            state["state"] = "failed"
            state["error"] = str(e)
            svc.storage.update_lan_transfer(tid, state="failed", error=str(e))
            log.exception("局域网传输：收件失败")
            self._error(500, f"收件失败：{e}")


def _silent_remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
