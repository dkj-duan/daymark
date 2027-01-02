"""手机传文件（LocalSend 极简版）：局域网二维码握手 + 浏览器上传/下载。

独立于主应用 HTTP 服务：主服务默认只绑 127.0.0.1（手机够不着，也不该把
主应用暴露出去），这里开启会话时才在 0.0.0.0 的临时端口起一个 ThreadingHTTPServer，
只服务三样东西——带随机 token 的手机页、上传、已共享文件的下载：
  GET  /m/<token>/          手机页（单文件内联 HTML/CSS/JS，无外部资源）
  GET  /m/<token>/list      共享文件清单（JSON）
  GET  /m/<token>/dl/<i>    下载第 i 个共享文件（流式，文件名走 Content-Disposition）
  POST /m/<token>/up        multipart 上传（流式落盘，单文件上限 500MB）

安全边界：路径 token 恒等比较；下载只认桌面端显式加入的清单（下标寻址，
不接受手机侧任何路径）；上传只落数据目录 mobile-inbox/日期/；会话到期全 410。
日志不落完整 URL（token 不进日志）。
"""
from __future__ import annotations

import ipaddress
import logging
import os
import re
import secrets
import shutil
import socket
import threading
import time
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

log = logging.getLogger("vigil.lan_share")

MAX_FILENAME_LEN = 120
DEFAULT_SESSION_MIN = 120          # 会话默认时长（分钟）

_BAD_NAME_RE = re.compile(r'[<>:"|?*\x00-\x1f]')
_PAGE_RE = re.compile(r"^/m/([A-Za-z0-9_-]+)")

_TUN_NET = ipaddress.IPv4Network("198.18.0.0/15")      # Clash / Mihomo / Sing-box TUN 常用假 IP 段
_CGNAT_NET = ipaddress.IPv4Network("100.64.0.0/10")    # Tailscale / ZeroTier / 运营商 CGNAT
_VIRTUAL_KEYWORDS = (
    "clash", "mihomo", "sing-box", "singbox", "flclash", "verge", "meta",
    "wintun", "utun", "tun", "tap-", "tap ", "tailscale", "zerotier",
    "wireguard", "openvpn", "vethernet", "wsl", "hyper-v", "docker",
    "vmware", "virtualbox", "vbox", "bluetooth", "蓝牙", "radmin",
    "hamachi", "npcap", "loopback", "pseudo", "sangfor", "easyconnect",
    "cisco anyconnect", "fortinet", "vpn",
)


def _is_tun_ip(ip: str) -> bool:
    try:
        return ipaddress.IPv4Address(ip) in _TUN_NET
    except ValueError:
        return False


def _is_usable_ipv4(ip: str) -> bool:
    try:
        addr = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    return not (addr.is_loopback or addr.is_link_local or addr.is_unspecified or addr.is_multicast)


def _is_virtual_adapter(name: str, desc: str, iftype: int, ip: str) -> bool:
    if _is_tun_ip(ip):
        return True
    if iftype == 53:  # IF_TYPE_PROP_VIRTUAL（常见于 TUN/虚拟网卡）
        return True
    hay = f"{name} {desc}".lower()
    return any(kw in hay for kw in _VIRTUAL_KEYWORDS)


def _udp_probe_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        return ""


def _win32_ipv4_adapters() -> list[dict]:
    """Windows 下零子进程枚举 UP 状态 IPv4 网卡（含名称、描述、类型与地址）。"""
    if os.name != "nt":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        class _SOCKADDR(ctypes.Structure):
            _fields_ = [("sa_family", ctypes.c_ushort), ("sa_data", ctypes.c_byte * 14)]

        class _SOCKET_ADDRESS(ctypes.Structure):
            _fields_ = [("lpSockaddr", ctypes.POINTER(_SOCKADDR)), ("iSockaddrLength", ctypes.c_int)]

        class _UNICAST(ctypes.Structure):
            pass

        _UNICAST._fields_ = [
            ("Length", wintypes.ULONG),
            ("Flags", wintypes.DWORD),
            ("Next", ctypes.POINTER(_UNICAST)),
            ("Address", _SOCKET_ADDRESS),
        ]

        class _ADAPTER(ctypes.Structure):
            pass

        _ADAPTER._fields_ = [
            ("Length", wintypes.ULONG),
            ("IfIndex", wintypes.DWORD),
            ("Next", ctypes.POINTER(_ADAPTER)),
            ("AdapterName", ctypes.c_char_p),
            ("FirstUnicastAddress", ctypes.POINTER(_UNICAST)),
            ("FirstAnycastAddress", ctypes.c_void_p),
            ("FirstMulticastAddress", ctypes.c_void_p),
            ("FirstDnsServerAddress", ctypes.c_void_p),
            ("DnsSuffix", ctypes.c_wchar_p),
            ("Description", ctypes.c_wchar_p),
            ("FriendlyName", ctypes.c_wchar_p),
            ("PhysicalAddress", ctypes.c_ubyte * 8),
            ("PhysicalAddressLength", wintypes.DWORD),
            ("Flags", wintypes.DWORD),
            ("Mtu", wintypes.DWORD),
            ("IfType", wintypes.DWORD),
            ("OperStatus", ctypes.c_int),
        ]

        iphlpapi = ctypes.WinDLL("iphlpapi")
        iphlpapi.GetAdaptersAddresses.argtypes = [
            wintypes.ULONG, wintypes.ULONG, ctypes.c_void_p,
            ctypes.c_void_p, ctypes.POINTER(wintypes.ULONG),
        ]
        iphlpapi.GetAdaptersAddresses.restype = wintypes.ULONG

        size = wintypes.ULONG(32768)
        buf = ctypes.create_string_buffer(size.value)
        res = iphlpapi.GetAdaptersAddresses(socket.AF_INET, 0x0010, None, buf, ctypes.byref(size))
        if res == 111:  # ERROR_BUFFER_OVERFLOW
            buf = ctypes.create_string_buffer(size.value)
            res = iphlpapi.GetAdaptersAddresses(socket.AF_INET, 0x0010, None, buf, ctypes.byref(size))
        if res != 0:
            return []

        rows: list[dict] = []
        ptr = ctypes.cast(buf, ctypes.POINTER(_ADAPTER))
        while ptr:
            a = ptr.contents
            if a.OperStatus == 1:  # IfOperStatusUp
                u = a.FirstUnicastAddress
                while u:
                    sa_ptr = u.contents.Address.lpSockaddr
                    if sa_ptr and sa_ptr.contents.sa_family == socket.AF_INET:
                        ip = socket.inet_ntoa(bytes(b & 0xFF for b in sa_ptr.contents.sa_data[2:6]))
                        rows.append({
                            "ip": ip,
                            "name": str(a.FriendlyName or ""),
                            "desc": str(a.Description or ""),
                            "iftype": int(a.IfType or 0),
                        })
                    u = u.contents.Next
            ptr = a.Next
        return rows
    except Exception as exc:
        log.debug("枚举 Windows 网卡失败，回退通用探测：%s", exc)
        return []


def _rank_lan_adapters(adapters: list[dict], udp_ip: str = "") -> dict:
    """对网卡候选集打分排序：自动避开 Clash TUN / 虚拟网卡，优先真实物理局域网 IP。"""
    tun_names: list[str] = []
    seen: set[str] = set()
    scored: list[tuple[int, dict]] = []

    for a in adapters:
        ip = str(a.get("ip") or "").strip()
        if not ip or ip in seen or not _is_usable_ipv4(ip):
            continue
        name = str(a.get("name") or "").strip()
        desc = str(a.get("desc") or "").strip()
        iftype = int(a.get("iftype") or 0)
        if _is_tun_ip(ip):
            if name and name not in tun_names:
                tun_names.append(name)
            elif not name and "TUN" not in tun_names:
                tun_names.append("TUN")
            continue
        seen.add(ip)
        virtual = _is_virtual_adapter(name, desc, iftype, ip)
        addr = ipaddress.IPv4Address(ip)

        if virtual:
            score = 20
        elif ip.startswith("192.168."):
            score = 300
        elif ip.startswith("10."):
            score = 260
        elif addr.is_private:
            score = 240
        elif addr in _CGNAT_NET:
            score = 110
        else:
            score = 160

        if not virtual:
            if iftype == 71:      # Wi-Fi
                score += 12
            elif iftype == 6:     # 有线以太网
                score += 10
            if udp_ip and ip == udp_ip:
                score += 15

        kind = "virtual" if virtual else ("wifi" if iftype == 71 else ("ethernet" if iftype == 6 else "lan"))
        scored.append((score, {
            "ip": ip,
            "name": name or ("局域网" if not virtual else "虚拟网卡"),
            "desc": desc,
            "kind": kind,
            "virtual": virtual,
            "recommended": False,
        }))

    # 补充兜底：非 Windows 或枚举为空时纳入 UDP 探测 / 主机名地址
    if not scored:
        fallbacks = []
        if udp_ip and _is_usable_ipv4(udp_ip) and not _is_tun_ip(udp_ip):
            fallbacks.append(udp_ip)
        elif udp_ip and _is_tun_ip(udp_ip) and "TUN" not in tun_names:
            tun_names.append("TUN")
        try:
            for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
                cand_ip = info[4][0]
                if cand_ip not in fallbacks and _is_usable_ipv4(cand_ip) and not _is_tun_ip(cand_ip):
                    fallbacks.append(cand_ip)
        except OSError as exc:
            log.debug("getaddrinfo 枚举本机地址失败：%s", exc)
        for cand_ip in fallbacks:
            score = 280 if cand_ip.startswith("192.168.") else (240 if cand_ip.startswith("10.") else 150)
            scored.append((score, {
                "ip": cand_ip,
                "name": "本机局域网",
                "desc": "",
                "kind": "lan",
                "virtual": False,
                "recommended": False,
            }))

    scored.sort(key=lambda pair: (-pair[0], pair[1]["ip"]))
    candidates = [item for _, item in scored]
    if candidates:
        candidates[0]["recommended"] = True
    best_ip = candidates[0]["ip"] if candidates else "127.0.0.1"
    return {
        "ip": best_ip,
        "candidates": candidates,
        "tun_detected": bool(tun_names),
        "tun_names": tun_names,
    }


def lan_network_info() -> dict:
    """返回推荐局域网 IP、候选网卡列表及是否检测到 Clash/TUN 虚拟网卡。"""
    udp_ip = _udp_probe_ip()
    adapters = _win32_ipv4_adapters()
    return _rank_lan_adapters(adapters, udp_ip=udp_ip)


def lan_candidates() -> list[dict]:
    return lan_network_info()["candidates"]


def lan_ip() -> str:
    """取最适合局域网手机/电脑直连的本机 IP（自动跳过 Clash TUN 与虚拟网卡）。"""
    return lan_network_info()["ip"]


def _safe_name(name: str) -> str:
    base = os.path.basename(str(name or "").replace("\\", "/")).strip()
    base = _BAD_NAME_RE.sub("_", base)[:MAX_FILENAME_LEN].strip(". ") or "文件"
    return base


def _dedupe_path(directory: str, name: str) -> str:
    dest = os.path.join(directory, name)
    stem, ext = os.path.splitext(name)
    n = 2
    while os.path.exists(dest):
        dest = os.path.join(directory, f"{stem}-{n}{ext}")
        n += 1
    return dest


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "DaymarkLAN/1.0"
    timeout = 600                # 读超时：异常客户端不挂线程

    def log_message(self, fmt, *args):   # noqa: N802 - token 不进日志
        pass

    # ---- 基础响应 ----

    def _send(self, status: int, body: bytes, ctype: str,
              extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError) as exc:
            if not _is_client_disconnect(exc):
                raise
            log.debug("手机端提前断开响应连接：%s", exc)

    def _json(self, obj, status: int = 200) -> None:
        import json
        self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    # ---- 会话 ----

    def _session(self):
        """校验 token + 有效期。失败时直接回响应并返回 None（外层只管 return）；
        错 token 回 404 与无此路由不可区分（不向扫描者泄露会话是否存在）。"""
        m = _PAGE_RE.match(self.path or "")
        share = getattr(self.server, "share", None)
        if not m or share is None:
            self._send(404, b"not found", "text/plain")
            return None
        if not secrets.compare_digest(m.group(1), share.token):
            self._send(404, b"not found", "text/plain")
            return None
        if time.time() > share.expires_at:
            # 注意：bytes 字面量不认 \uXXXX 转义（反斜杠会原样留下，手机上
            # 显示成 "\u4f1a\u8bdd…"）。中文必须走 str.encode("utf-8")。
            self._send(410, (
                "<meta charset='utf-8'><body style='font-family:system-ui;"
                "text-align:center;padding-top:18vh'><h2>会话已过期</h2>"
                "<p>请在电脑端重新开启「手机传文件」</p>").encode("utf-8"),
                "text/html; charset=utf-8")
            return None
        return share

    # ---- 路由 ----

    def do_GET(self):   # noqa: N802
        share = self._session()
        if share is None:
            return
        path = unquote(self.path)
        if re.search(r"^/m/[^/]+/?$", path):
            self._send(200, share.page_html().encode("utf-8"),
                       "text/html; charset=utf-8")
        elif re.search(r"^/m/[^/]+/list$", path):
            self._json({"ok": True, "files": share.shared_public(),
                        "app": "日迹 · 手机伴侣"})
        elif re.search(r"^/m/[^/]+/clips$", path):
            clips = share.recent_clips()
            self._json({"ok": True, "items": clips})
        elif (m := re.search(r"^/m/[^/]+/dl/(\d+)$", path)):
            self._send_shared(share, int(m.group(1)))
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):   # noqa: N802
        share = self._session()
        if share is None:
            return
        path = unquote(self.path)
        if re.search(r"^/m/[^/]+/up$", path):
            self._recv_upload(share)
            return
        if re.search(r"^/m/[^/]+/text$", path):
            self._recv_text(share)
            return
        self._send(404, b"not found", "text/plain")

    def _recv_text(self, share) -> None:
        import json as _json
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 64 * 1024:
            self._json({"ok": False, "error": "文本长度无效（需 1~64KB）"}, 400)
            return
        try:
            raw = self.rfile.read(length).decode("utf-8")
            body = _json.loads(raw)
        except (UnicodeDecodeError, ValueError):
            self._json({"ok": False, "error": "请求格式错误"}, 400)
            return
        text = str((body or {}).get("text") or "").strip()
        target = str((body or {}).get("target") or "clipboard").strip().lower()
        if not text:
            self._json({"ok": False, "error": "请先输入要发送的文字或链接"}, 400)
            return
        if target not in ("clipboard", "inbox", "todo"):
            target = "clipboard"
        try:
            res = share.handle_text(text, target)
            self._json({"ok": True, **res})
        except Exception as exc:
            self._json({"ok": False, "error": f"发送失败：{exc}"}, 400)

    def _send_shared(self, share, index: int) -> None:
        items = share.shared_snapshot()
        if index < 0 or index >= len(items):
            self._json({"ok": False, "error": "文件不存在或已被移除"}, 404)
            return
        path = items[index]["path"]
        if not os.path.isfile(path):
            self._json({"ok": False, "error": "文件不存在或已被移除"}, 404)
            return
        size = os.path.getsize(path)
        name = items[index]["name"]
        # 支持 Range 断点续传/分段探测（手机浏览器下载大文件常发 Range 请求）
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
                    suffix = int(m_rng.group(2))
                    start = max(0, size - suffix)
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
        # filename* 按 RFC 5987 编码，兼容中文
        from urllib.parse import quote
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Disposition",
                         f"attachment; filename*=UTF-8''{quote(name)}")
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
            log.debug("手机端中断文件下载（%s）：%s", name, exc)

    # ---- 上传：流式 multipart ----

    def _recv_upload(self, share) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self._json({"ok": False, "error": "请求体为空"}, 400)
            return
        out_dir = share.inbox_dir()
        # 磁盘余量预检：不限单文件大小，但开始传输前确认目标盘装得下
        # （体积 + 256MB 余量）。不足直接拒绝，绝不写一半撑爆磁盘。
        try:
            free = shutil.disk_usage(out_dir).free
        except OSError:
            free = None
        if free is not None and length + 256 * 1024 * 1024 > free:
            self._json({"ok": False,
                        "error": f"电脑磁盘空间不足：文件约 {length / 1024 ** 3:.1f}GB，"
                                 f"剩余 {free / 1024 ** 3:.1f}GB"}, 507)
            return
        ctype = self.headers.get("Content-Type") or ""
        m = re.search(r'boundary="?([^";]+)"?', ctype)
        if "multipart/form-data" not in ctype or not m:
            self._json({"ok": False, "error": "需要 multipart/form-data"}, 400)
            return
        boundary = m.group(1).encode("utf-8")
        try:
            saved = parse_multipart(self.rfile, length, boundary, out_dir)
        except Exception as e:   # noqa: BLE001 - 手机端只看得到一句错误
            self._json({"ok": False, "error": f"上传失败：{e}"}, 400)
            return
        if saved:
            share.notify_uploaded(saved)
        self._json({"ok": True, "saved": saved})


def parse_multipart(rfile, length: int, boundary: bytes,
                    out_dir: str) -> list[dict]:
    """边收边写的 multipart 解析：正文直接落盘，不占内存。
    实现是经典的"保留尾部窗口"扫描：缓冲区始终保留最后 len(delim)+3 字节，
    避免边界被块边界劈开。

    中断不许留半截：任何异常/早退都走 finally（关句柄 + 删掉没写完的 dest）——
    半截文件留在收件箱会被 received_list() 当成完整文件展示（2026-10 缺陷）。"""
    delim = b"--" + boundary
    saved: list[dict] = []
    os.makedirs(out_dir, exist_ok=True)

    remaining = length
    buf = b""
    state = {"fh": None, "name": "", "dest": "", "size": 0}

    def read_chunk(max_bytes: int) -> bytes:
        """读一块正文。声明长度没到却读空 = 客户端断了，直接判「上传数据不完整」
        （少了这个守卫，读空但 remaining>0 的循环会原地空转、线程永不返回）。"""
        nonlocal remaining
        chunk = rfile.read(min(max_bytes, remaining))
        if not chunk:
            raise ValueError("上传数据不完整")
        remaining -= len(chunk)
        return chunk

    def discard_part():
        """丢弃未收完的 part：关句柄 + 删半截文件（留痕写日志，不静默）。"""
        fh, dest = state["fh"], state.get("dest") or ""
        state["fh"] = None
        state["name"] = ""
        state["dest"] = ""
        state["size"] = 0
        if fh is not None:
            try:
                fh.close()
            except OSError as e:
                log.warning("上传临时文件关闭失败（%s）：%s", dest, e)
        if not dest:
            return
        try:
            os.remove(dest)
            log.warning("上传中断，已删除未完成文件：%s", os.path.basename(dest))
        except FileNotFoundError:
            pass
        except OSError as e:
            log.warning("上传中断，未完成文件删除失败：%s（%s）", dest, e)

    def open_part(headers: bytes):
        discard_part()   # 上一 part 没关就开新 part：先把半截丢掉，别让句柄流失
        cd = ""
        for line in headers.split(b"\r\n"):
            if line[:20].lower() == b"content-disposition:":
                cd = line.decode("utf-8", "replace")
        m = re.search(r'filename="([^"]*)"', cd) or \
            re.search(r"filename=([^;\r\n]+)", cd)
        fname = _safe_name(unquote(m.group(1).strip('"'))) if m else ""
        if fname:
            dest = _dedupe_path(out_dir, fname)
            state["name"] = fname
            state["dest"] = dest      # 先记 dest 再 open：open 失败也能清掉残文件
            state["size"] = 0
            state["fh"] = open(dest, "wb")

    def close_part():
        fh, dest = state["fh"], state["dest"]
        if fh is not None:
            fh.close()
            if dest:
                saved.append({"name": os.path.basename(dest), "size": state["size"],
                              "path": dest})
        state["fh"] = None
        state["name"] = ""
        state["dest"] = ""
        state["size"] = 0

    def write_body(data: bytes):
        if state["fh"] is None or not data:
            return
        state["fh"].write(data)
        state["size"] += len(data)

    try:
        # 先读出第一块，找首个边界
        buf = read_chunk(64 * 1024)
        idx = buf.find(delim)
        while idx < 0 and remaining > 0:
            buf += read_chunk(64 * 1024)
            idx = buf.find(delim)
        if idx < 0:
            raise ValueError("不是有效的 multipart 数据")
        buf = buf[idx + len(delim):]

        finished = False
        while not finished:
            # 边界后应是 --（结束）或 \r\n（新 part）
            while len(buf) < 4 and remaining > 0:
                buf += read_chunk(64 * 1024)
            if buf.startswith(b"--"):
                finished = True
                break
            if buf.startswith(b"\r\n"):
                buf = buf[2:]
            # 读 part 头（\r\n\r\n 截止）
            while b"\r\n\r\n" not in buf and remaining > 0:
                buf += read_chunk(64 * 1024)
            head, _, buf = buf.partition(b"\r\n\r\n")
            open_part(head)
            # 流式写正文，直到下一个 delim
            keep = len(delim) + 3
            while True:
                pos = buf.find(delim)
                if pos >= 0:
                    end = pos
                    if buf[end - 2:end] == b"\r\n":
                        end -= 2   # 正文结尾的 \r\n 属于边界编码（RFC 2046）
                    write_body(buf[:end])
                    buf = buf[pos + len(delim):]
                    close_part()
                    break
                # 没扫到边界：把除尾巴窗口以外的字节安全写出
                safe = len(buf) - keep
                if safe > 0:
                    write_body(buf[:safe])
                    buf = buf[safe:]
                if remaining <= 0:
                    raise ValueError("上传数据不完整")
                buf += read_chunk(256 * 1024)
    finally:
        discard_part()   # 成功路径上 part 都已 close_part，这里自然无事可做
    return saved


_PAGE = """<!DOCTYPE html>
<html lang="zh-CN"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="color-scheme" content="light dark">
<title>日迹 · 手机传文件</title>
<style>
:root {
  --bg:#f4f5f8; --surface:#ffffff; --surface-2:#eef1f6; --line:#e3e7ef; --line-strong:#cfd6e4;
  --txt:#141821; --txt2:#4d5668; --sub:#7a8499;
  --pri:#2563eb; --pri-hover:#1d4ed8; --pri-weak:#eaf1ff; --pri-ring:rgba(37,99,235,.18);
  --ok:#15803d; --ok-bg:#e9f8ef; --warn:#b45309; --warn-bg:#fef3c7;
  --red:#dc2626; --red-bg:#fee2e2;
  --ease-out:cubic-bezier(0.23, 1, 0.32, 1);
  --shadow-sm:0 1px 2px rgba(15,23,42,.05);
  --shadow-float:0 10px 28px rgba(15,23,42,.16);
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg:#121316; --surface:#1a1c21; --surface-2:#23262e; --line:#2c303a; --line-strong:#3b4150;
    --txt:#edf0f5; --txt2:#b4bccb; --sub:#848d9e;
    --pri:#3b82f6; --pri-hover:#60a5fa; --pri-weak:rgba(59,130,246,.16); --pri-ring:rgba(59,130,246,.28);
    --ok:#4ade80; --ok-bg:rgba(74,222,128,.14); --warn:#fbbf24; --warn-bg:rgba(251,191,36,.14);
    --red:#f87171; --red-bg:rgba(248,113,113,.14);
    --shadow-sm:0 1px 2px rgba(0,0,0,.3);
    --shadow-float:0 12px 32px rgba(0,0,0,.5);
  }
}
* { box-sizing:border-box; margin:0; -webkit-tap-highlight-color:transparent; }
::selection { background:var(--pri-weak); color:var(--pri); }
body {
  background:var(--bg); color:var(--txt);
  font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","HarmonyOS Sans SC","Microsoft YaHei",system-ui,sans-serif;
  min-height:100dvh; display:flex; flex-direction:column;
  -webkit-font-smoothing:antialiased;
}
.shell {
  width:100%; max-width:560px; margin:0 auto; flex:1;
  display:flex; flex-direction:column;
  padding:max(12px, env(safe-area-inset-top)) 16px calc(86px + env(safe-area-inset-bottom));
}

/* ---- 顶栏 ---- */
.topbar {
  position:sticky; top:0; z-index:20;
  margin:0 -16px 14px; padding:10px 16px 12px;
  background:color-mix(in srgb, var(--bg) 88%, transparent);
  backdrop-filter:blur(12px); -webkit-backdrop-filter:blur(12px);
  border-bottom:1px solid var(--line);
  display:flex; align-items:center; gap:12px;
}
.mark {
  width:38px; height:38px; border-radius:11px; flex:none;
  background:var(--pri); color:#fff;
  display:grid; place-items:center;
}
.mark svg { width:20px; height:20px; }
.title-col { flex:1; min-width:0; }
.title-col h1 { font-size:16px; font-weight:700; letter-spacing:-0.02em; line-height:1.25; }
.conn {
  display:inline-flex; align-items:center; gap:6px;
  margin-top:2px; font-size:12px; color:var(--sub);
}
.conn i {
  width:7px; height:7px; border-radius:50%; background:var(--ok); flex:none;
  transition:background-color 180ms var(--ease-out);
}
.conn.offline { color:var(--red); }
.conn.offline i { background:var(--red); }
.icon-btn {
  width:34px; height:34px; border-radius:10px; flex:none;
  border:1px solid var(--line); background:var(--surface); color:var(--txt2);
  display:grid; place-items:center; cursor:pointer;
  transition:transform 140ms var(--ease-out), border-color 150ms ease, color 150ms ease;
}
.icon-btn svg { width:16px; height:16px; }
.icon-btn:active { transform:scale(0.95); }
.icon-btn.spin svg { animation:spin 650ms linear infinite; }
@keyframes spin { to { transform:rotate(360deg); } }

/* ---- 视图面板 ---- */
.pane { display:none; flex-direction:column; gap:14px; }
.pane.on { display:flex; animation:paneIn 200ms var(--ease-out) both; }
@keyframes paneIn {
  from { opacity:0; transform:translateY(5px); }
  to { opacity:1; transform:none; }
}

/* ---- 卡片（单一层级，绝不嵌套） ---- */
.panel {
  background:var(--surface); border:1px solid var(--line);
  border-radius:16px; padding:16px;
}
.panel-head {
  display:flex; align-items:center; justify-content:space-between; gap:8px;
  margin-bottom:12px;
}
.panel-title {
  font-size:13.5px; font-weight:700; color:var(--txt);
  display:inline-flex; align-items:center; gap:7px;
}
.pill-num {
  min-width:20px; height:18px; padding:0 6px; border-radius:999px;
  background:var(--pri-weak); color:var(--pri);
  font-size:11px; font-weight:700; font-variant-numeric:tabular-nums;
  display:inline-flex; align-items:center; justify-content:center;
}
.sub-link {
  border:none; background:none; color:var(--pri); font-size:12.5px; font-weight:600;
  cursor:pointer; padding:4px 6px; border-radius:8px;
  transition:background-color 150ms ease, transform 140ms var(--ease-out);
}
.sub-link:active { transform:scale(0.97); background:var(--pri-weak); }

/* ---- 上传主区 ---- */
.dropzone {
  border:1.5px dashed var(--line-strong); border-radius:14px;
  padding:22px 14px 18px; text-align:center;
  background:var(--surface-2);
  transition:border-color 160ms ease, background-color 160ms ease;
}
.dropzone.drag { border-color:var(--pri); background:var(--pri-weak); }
.dz-ico {
  width:46px; height:46px; margin:0 auto 10px; border-radius:13px;
  background:var(--surface); border:1px solid var(--line); color:var(--pri);
  display:grid; place-items:center;
}
.dz-ico svg { width:22px; height:22px; }
.dz-title { font-size:15px; font-weight:700; color:var(--txt); }
.dz-sub { font-size:12.5px; color:var(--sub); margin-top:4px; }
.dz-acts {
  display:grid; grid-template-columns:1fr 1fr; gap:10px; margin-top:16px;
}
.btn {
  height:42px; padding:0 14px; border-radius:11px; border:1px solid var(--line);
  background:var(--surface); color:var(--txt); font:600 13.5px/1 inherit;
  display:inline-flex; align-items:center; justify-content:center; gap:7px;
  cursor:pointer; user-select:none;
  transition:transform 140ms var(--ease-out), background-color 150ms ease, border-color 150ms ease;
}
.btn svg { width:16px; height:16px; flex:none; }
.btn:active { transform:scale(0.97); }
.btn.pri { background:var(--pri); border-color:var(--pri); color:#fff; }
.btn.pri:disabled { opacity:.55; cursor:default; }
.btn.sm { height:32px; padding:0 12px; font-size:12.5px; border-radius:999px; }

/* ---- 列表行 ---- */
.list { display:flex; flex-direction:column; }
.row {
  display:flex; align-items:center; gap:11px;
  padding:11px 0; border-bottom:1px solid var(--line);
}
.row:last-child { border-bottom:none; padding-bottom:2px; }
.row:first-child { padding-top:2px; }
.ftile {
  width:38px; height:38px; border-radius:10px; flex:none;
  background:var(--surface-2); color:var(--txt2);
  display:grid; place-items:center;
}
.ftile svg { width:18px; height:18px; }
.ftile.img { background:var(--pri-weak); color:var(--pri); }
.ftile.vid { background:rgba(124,92,252,.13); color:#7c5cfc; }
.ftile.aud { background:var(--ok-bg); color:var(--ok); }
.rmain { flex:1; min-width:0; }
.rname {
  font-size:13.5px; font-weight:600; color:var(--txt);
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
}
.rmeta {
  margin-top:2px; font-size:12px; color:var(--sub);
  font-variant-numeric:tabular-nums;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
}
.rmeta.ok { color:var(--ok); font-weight:600; }
.rmeta.err { color:var(--red); }
.pbar {
  height:4px; border-radius:99px; background:var(--surface-2);
  margin-top:6px; overflow:hidden;
}
.pbar i {
  display:block; height:100%; width:0; background:var(--pri);
  border-radius:99px; transition:width 140ms linear;
}
.act-pill {
  flex:none; height:32px; padding:0 13px; border-radius:999px;
  border:1px solid var(--line); background:var(--surface); color:var(--pri);
  font:600 12.5px/30px inherit; text-decoration:none; cursor:pointer;
  display:inline-flex; align-items:center; gap:5px;
  transition:transform 140ms var(--ease-out), background-color 150ms ease, border-color 150ms ease;
}
.act-pill:active { transform:scale(0.96); background:var(--pri-weak); }
.act-pill.danger { color:var(--red); border-color:transparent; background:var(--red-bg); }
.act-pill.done { color:var(--ok); border-color:transparent; background:var(--ok-bg); }

/* ---- 文字快发 ---- */
.seg {
  display:grid; grid-template-columns:repeat(3,1fr); gap:4px;
  padding:4px; border-radius:11px; background:var(--surface-2);
  margin-bottom:10px;
}
.seg button {
  height:32px; border:none; border-radius:8px; background:transparent;
  color:var(--txt2); font:600 12.5px/1 inherit; cursor:pointer;
  transition:background-color 160ms var(--ease-out), color 160ms ease, box-shadow 160ms ease;
}
.seg button.on {
  background:var(--surface); color:var(--pri); box-shadow:var(--shadow-sm);
}
.txtarea {
  width:100%; min-height:104px; padding:12px; border-radius:12px;
  border:1px solid var(--line); background:var(--surface-2); color:var(--txt);
  font:400 14px/1.6 inherit; resize:vertical; outline:none;
  caret-color:var(--pri);
  transition:border-color 150ms ease, box-shadow 150ms ease, background-color 150ms ease;
}
.txtarea:focus {
  border-color:var(--pri); background:var(--surface);
  box-shadow:0 0 0 3px var(--pri-ring);
}
.txtarea::placeholder { color:var(--sub); }
.compose-foot {
  display:flex; align-items:center; justify-content:space-between; gap:10px;
  margin-top:10px;
}
.char-cnt { font-size:12px; color:var(--sub); font-variant-numeric:tabular-nums; }
.clip-txt {
  font-size:13.5px; line-height:1.5; color:var(--txt);
  display:-webkit-box; -webkit-line-clamp:2; -webkit-box-orient:vertical;
  overflow:hidden; word-break:break-word;
}

/* ---- 空态 ---- */
.empty {
  text-align:center; padding:26px 12px; color:var(--sub); font-size:13px; line-height:1.6;
}
.empty svg { width:28px; height:28px; opacity:.45; margin-bottom:8px; }

/* ---- 底部导航栏 ---- */
.tabbar {
  position:fixed; left:0; right:0; bottom:0; z-index:30;
  background:color-mix(in srgb, var(--surface) 92%, transparent);
  backdrop-filter:blur(14px); -webkit-backdrop-filter:blur(14px);
  border-top:1px solid var(--line);
  padding:6px 12px calc(6px + env(safe-area-inset-bottom));
}
.tabbar-in {
  max-width:560px; margin:0 auto;
  display:grid; grid-template-columns:repeat(3,1fr); gap:6px;
}
.tab {
  position:relative; height:48px; border:none; border-radius:12px;
  background:transparent; color:var(--sub); cursor:pointer;
  display:flex; flex-direction:column; align-items:center; justify-content:center; gap:3px;
  font:600 11.5px/1 inherit;
  transition:color 150ms ease, background-color 150ms ease, transform 140ms var(--ease-out);
}
.tab svg { width:19px; height:19px; }
.tab:active { transform:scale(0.96); }
.tab.on { color:var(--pri); background:var(--pri-weak); }
.tab .badge {
  position:absolute; top:4px; right:calc(50% - 22px);
  min-width:17px; height:17px; padding:0 5px; border-radius:999px;
  background:var(--pri); color:#fff; font-size:10.5px; font-weight:700;
  font-variant-numeric:tabular-nums;
  display:inline-flex; align-items:center; justify-content:center;
}
.tab .badge[hidden] { display:none; }

/* ---- 底部轻提示（transition 而非 keyframe，连点可平滑重目标） ---- */
.toast {
  position:fixed; left:50%; bottom:calc(74px + env(safe-area-inset-bottom)); z-index:40;
  transform:translate(-50%, 10px) scale(0.96); opacity:0; visibility:hidden;
  max-width:calc(100vw - 32px); padding:9px 16px; border-radius:999px;
  background:var(--txt); color:var(--surface); font-size:13px; font-weight:600;
  box-shadow:var(--shadow-float); pointer-events:none;
  transition:transform 220ms var(--ease-out), opacity 180ms ease, visibility 0s linear 220ms;
}
.toast.show {
  transform:translate(-50%, 0) scale(1); opacity:1; visibility:visible;
  transition:transform 220ms var(--ease-out), opacity 180ms ease, visibility 0s;
}
.toast.err { background:var(--red); color:#fff; }

@media (hover: hover) and (pointer: fine) {
  .btn:hover:not(:disabled) { border-color:var(--pri); }
  .btn.pri:hover:not(:disabled) { background:var(--pri-hover); border-color:var(--pri-hover); }
  .icon-btn:hover { border-color:var(--pri); color:var(--pri); }
  .act-pill:hover { background:var(--pri-weak); border-color:var(--pri); }
}
@media (prefers-reduced-motion: reduce) {
  .pane.on, .icon-btn.spin svg { animation:none; }
  .toast { transform:translate(-50%, 0); }
}
</style></head><body>
<div class="shell">
  <header class="topbar">
    <div class="mark" aria-hidden="true">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
        <rect x="6" y="3" width="12" height="18" rx="2.5"></rect>
        <path d="M10 17h4"></path>
      </svg>
    </div>
    <div class="title-col">
      <h1>日迹 · 手机传文件</h1>
      <div class="conn" id="conn"><i></i><span id="connTxt">局域网直连 · 不经云端</span></div>
    </div>
    <button type="button" class="icon-btn" id="refBtn" title="立即刷新" aria-label="刷新" onclick="manualRefresh()">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
        <path d="M21 12a9 9 0 1 1-2.64-6.36"></path>
        <path d="M21 3v6h-6"></path>
      </svg>
    </button>
  </header>

  <!-- Tab 1: 发给电脑 -->
  <section class="pane on" id="pane-send" role="tabpanel">
    <div class="panel">
      <div class="dropzone" id="dz">
        <div class="dz-ico" aria-hidden="true">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
            <path d="M12 16V4"></path><path d="m7 9 5-5 5 5"></path>
            <path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"></path>
          </svg>
        </div>
        <div class="dz-title">发送文件到电脑</div>
        <div class="dz-sub">直落电脑收件目录 · 不限单文件大小 · 支持多选</div>
        <div class="dz-acts">
          <button type="button" class="btn pri" onclick="pickFiles('f')">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
              <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
              <path d="M14 2v6h6"></path><path d="M12 18v-6"></path><path d="M9 15h6"></path>
            </svg>
            选择文件
          </button>
          <button type="button" class="btn" onclick="pickFiles('fm')">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">
              <rect x="3" y="5" width="18" height="14" rx="2"></rect>
              <circle cx="9" cy="10" r="1.5"></circle>
              <path d="m21 15-4.5-4.5a1.5 1.5 0 0 0-2.1 0L7 18"></path>
            </svg>
            相册 / 拍摄
          </button>
        </div>
        <input id="f" type="file" multiple hidden>
        <input id="fm" type="file" accept="image/*,video/*" multiple hidden>
      </div>
    </div>

    <div class="panel" id="upPanel" hidden>
      <div class="panel-head">
        <span class="panel-title">传输队列 <span class="pill-num" id="upCnt">0</span></span>
        <button type="button" class="sub-link" onclick="clearDone()">清除已完成</button>
      </div>
      <div class="list" id="ups"></div>
    </div>
  </section>

  <!-- Tab 2: 文字与剪贴板 -->
  <section class="pane" id="pane-text" role="tabpanel">
    <div class="panel">
      <div class="panel-head">
        <span class="panel-title">快发文字 / 链接到电脑</span>
      </div>
      <div class="seg" role="radiogroup" aria-label="发送目标">
        <button type="button" class="on" data-target="clipboard" onclick="setTarget('clipboard',this)">电脑剪贴板</button>
        <button type="button" data-target="inbox" onclick="setTarget('inbox',this)">存入收件箱</button>
        <button type="button" data-target="todo" onclick="setTarget('todo',this)">新建待办</button>
      </div>
      <textarea id="txt" class="txtarea" placeholder="粘贴链接、验证码、灵感或待办，一键直达电脑…" oninput="updateCount()"></textarea>
      <div class="compose-foot">
        <span class="char-cnt" id="charCnt">0 字</span>
        <div style="display:flex;gap:8px">
          <button type="button" class="btn sm" onclick="clearText()">清空</button>
          <button type="button" class="btn sm pri" id="sendTxtBtn" onclick="sendText()">立即发送</button>
        </div>
      </div>
    </div>

    <div class="panel">
      <div class="panel-head">
        <span class="panel-title">电脑最近剪贴板 <span class="pill-num" id="clipcnt" hidden>0</span></span>
        <button type="button" class="sub-link" onclick="refreshClips(true)">刷新</button>
      </div>
      <div class="list" id="clips"><div class="empty">暂无可复制文本</div></div>
    </div>
  </section>

  <!-- Tab 3: 从电脑接收 -->
  <section class="pane" id="pane-recv" role="tabpanel">
    <div class="panel">
      <div class="panel-head">
        <span class="panel-title">电脑共享文件 <span class="pill-num" id="dlcnt" hidden>0</span></span>
        <button type="button" class="sub-link" onclick="refresh(true)">刷新</button>
      </div>
      <div class="list" id="dls">
        <div class="empty">电脑端还没有添加共享文件<br>在电脑「发给手机」区域拖入或添加文件后即可下载</div>
      </div>
    </div>
  </section>
</div>

<nav class="tabbar" role="tablist" aria-label="功能切换">
  <div class="tabbar-in">
    <button type="button" class="tab on" data-tab="send" role="tab" aria-selected="true" onclick="switchTab('send')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 16V4"></path><path d="m7 9 5-5 5 5"></path>
        <path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"></path>
      </svg>
      <span>传文件</span>
      <span class="badge" id="bdg-send" hidden>0</span>
    </button>
    <button type="button" class="tab" data-tab="text" role="tab" aria-selected="false" onclick="switchTab('text')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">
        <rect x="8" y="2" width="8" height="4" rx="1"></rect>
        <path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"></path>
        <path d="M9 12h6"></path><path d="M9 16h4"></path>
      </svg>
      <span>文字剪贴板</span>
      <span class="badge" id="bdg-text" hidden>0</span>
    </button>
    <button type="button" class="tab" data-tab="recv" role="tab" aria-selected="false" onclick="switchTab('recv')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">
        <path d="M12 4v12"></path><path d="m7 11 5 5 5-5"></path>
        <path d="M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2"></path>
      </svg>
      <span>收文件</span>
      <span class="badge" id="bdg-recv" hidden>0</span>
    </button>
  </div>
</nav>

<div class="toast" id="toast" role="status" aria-live="polite"></div>

<script>
var textTarget='clipboard', toastTimer=null, activeUploads=0;
var SVG_FILE='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/></svg>';
var SVG_IMG='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="m21 15-4.5-4.5a1.5 1.5 0 0 0-2.1 0L6 19"/></svg>';
var SVG_VID='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="15" height="14" rx="2"/><path d="m17 10 5-3v10l-5-3z"/></svg>';
var SVG_AUD='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>';

function fmt(n){ if(n<1024)return n+' B'; if(n<1048576)return (n/1024).toFixed(1)+' KB';
  if(n<1073741824)return (n/1048576).toFixed(1)+' MB'; return (n/1073741824).toFixed(2)+' GB'; }
function kindOf(name){
  var e=(name||'').toLowerCase().replace(/^.*(?=\\.[^.]+$)/,'');
  if(['.png','.jpg','.jpeg','.webp','.gif','.bmp','.heic','.avif'].indexOf(e)>=0) return {cls:'img',svg:SVG_IMG};
  if(['.mp4','.mov','.m4v','.webm','.mkv','.avi'].indexOf(e)>=0) return {cls:'vid',svg:SVG_VID};
  if(['.mp3','.wav','.m4a','.flac','.aac','.ogg','.opus'].indexOf(e)>=0) return {cls:'aud',svg:SVG_AUD};
  return {cls:'',svg:SVG_FILE};
}
function toast(msg, isErr){
  var el=document.getElementById('toast');
  el.textContent=msg;
  el.className='toast show'+(isErr?' err':'');
  clearTimeout(toastTimer);
  toastTimer=setTimeout(function(){ el.className='toast'+(isErr?' err':''); }, 2200);
}
function setOnline(ok, expired){
  var el=document.getElementById('conn'), txt=document.getElementById('connTxt');
  if(ok){ el.className='conn'; txt.textContent='局域网直连 · 不经云端'; }
  else { el.className='conn offline'; txt.textContent=expired?'会话已过期，请在电脑端重新开启':'连接断开 · 请检查电脑端会话'; }
}
function switchTab(id){
  document.querySelectorAll('.pane').forEach(function(p){ p.classList.toggle('on', p.id==='pane-'+id); });
  document.querySelectorAll('.tab').forEach(function(t){
    var on=t.getAttribute('data-tab')===id;
    t.classList.toggle('on', on); t.setAttribute('aria-selected', on?'true':'false');
  });
}
function pickFiles(id){ document.getElementById(id).click(); }
function setTarget(t, btn){
  textTarget=t;
  document.querySelectorAll('.seg button').forEach(function(b){ b.classList.toggle('on', b===btn); });
}
function updateCount(){
  var v=document.getElementById('txt').value||'';
  document.getElementById('charCnt').textContent=v.length+' 字';
}
function clearText(){
  document.getElementById('txt').value=''; updateCount();
}
function sendText(){
  var el=document.getElementById('txt'), btn=document.getElementById('sendTxtBtn');
  var val=(el.value||'').trim();
  if(!val){ toast('请先输入文字或链接', true); return; }
  btn.disabled=true; btn.textContent='发送中…';
  fetch('text',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:val,target:textTarget})})
    .then(function(r){ if(r.status===410) setOnline(false,true); return r.json(); })
    .then(function(d){
      if(d&&d.ok){ el.value=''; updateCount(); toast(d.message||'已送达电脑'); refreshClips(); }
      else{ toast((d&&d.error)||'发送失败', true); }
    })
    .catch(function(){ setOnline(false,false); toast('网络连接失败', true); })
    .finally(function(){ btn.disabled=false; btn.textContent='立即发送'; });
}
function copyClip(text, btn){
  function done(){
    btn.textContent='已复制'; btn.className='act-pill done'; toast('已复制到手机剪贴板');
    setTimeout(function(){ btn.textContent='复制'; btn.className='act-pill'; }, 1500);
  }
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(text).then(done).catch(fallback);
  } else fallback();
  function fallback(){
    var ta=document.createElement('textarea'); ta.value=text; ta.style.position='fixed'; ta.style.opacity='0';
    document.body.appendChild(ta); ta.select();
    try{ document.execCommand('copy'); done(); }catch(e){ toast('复制失败', true); }
    ta.remove();
  }
}
function refreshClips(notify){
  return fetch('clips').then(function(r){
    if(r.status===410){ setOnline(false,true); return null; }
    setOnline(true); return r.json();
  }).then(function(d){
    if(!d) return;
    var box=document.getElementById('clips'), cnt=document.getElementById('clipcnt'), bdg=document.getElementById('bdg-text');
    box.innerHTML='';
    var items=d.items||[];
    if(!items.length){
      cnt.hidden=true; bdg.hidden=true;
      box.innerHTML='<div class="empty">电脑剪贴板暂无可复制文本</div>';
      if(notify) toast('已刷新');
      return;
    }
    cnt.textContent=items.length; cnt.hidden=false;
    bdg.textContent=items.length; bdg.hidden=false;
    items.forEach(function(x){
      var row=document.createElement('div'); row.className='row';
      var main=document.createElement('div'); main.className='rmain';
      var nm=document.createElement('div'); nm.className='clip-txt'; nm.textContent=x.preview||x.text;
      main.appendChild(nm);
      var btn=document.createElement('button'); btn.type='button'; btn.className='act-pill';
      btn.textContent='复制'; btn.onclick=function(){ copyClip(x.text, btn); };
      row.appendChild(main); row.appendChild(btn); box.appendChild(row);
    });
    if(notify) toast('已刷新剪贴板');
  }).catch(function(){ setOnline(false,false); });
}
function syncUploadBadge(){
  var list=document.getElementById('ups'), panel=document.getElementById('upPanel');
  var total=list.children.length;
  panel.hidden=total===0;
  document.getElementById('upCnt').textContent=total;
  var bdg=document.getElementById('bdg-send');
  if(activeUploads>0){ bdg.textContent=activeUploads; bdg.hidden=false; }
  else { bdg.hidden=true; }
}
function clearDone(){
  var list=document.getElementById('ups');
  [].slice.call(list.children).forEach(function(row){
    if(row.getAttribute('data-state')==='done') row.remove();
  });
  syncUploadBadge();
}
function up(file){
  var k=kindOf(file.name);
  var row=document.createElement('div'); row.className='row'; row.setAttribute('data-state','sending');
  var tile=document.createElement('span'); tile.className='ftile'+(k.cls?' '+k.cls:''); tile.innerHTML=k.svg;
  var main=document.createElement('div'); main.className='rmain';
  var nm=document.createElement('div'); nm.className='rname'; nm.textContent=file.name;
  var sz=document.createElement('div'); sz.className='rmeta'; sz.textContent=fmt(file.size)+' · 准备上传';
  var bar=document.createElement('div'); bar.className='pbar'; bar.innerHTML='<i></i>';
  main.appendChild(nm); main.appendChild(sz); main.appendChild(bar);
  var act=document.createElement('button'); act.type='button'; act.className='act-pill danger'; act.textContent='取消';
  row.appendChild(tile); row.appendChild(main); row.appendChild(act);
  var list=document.getElementById('ups');
  list.insertBefore(row, list.firstChild);
  activeUploads++; syncUploadBadge();

  var p=bar.querySelector('i'), started=Date.now(), xhr=new XMLHttpRequest();
  function finishState(st){
    if(row.getAttribute('data-state')==='sending'){ activeUploads=Math.max(0,activeUploads-1); }
    row.setAttribute('data-state', st);
    syncUploadBadge();
  }
  act.onclick=function(){
    if(row.getAttribute('data-state')==='sending'){
      xhr.abort(); bar.remove();
      sz.textContent='已取消上传'; sz.className='rmeta';
      act.textContent='重试'; act.className='act-pill';
      finishState('cancelled');
    } else {
      row.remove(); syncUploadBadge(); up(file);
    }
  };
  xhr.open('POST','up');
  xhr.upload.onprogress=function(e){
    if(!e.lengthComputable) return;
    var pct=(e.loaded/e.total*100);
    p.style.width=pct.toFixed(1)+'%';
    var sec=Math.max(0.2,(Date.now()-started)/1000);
    var spd=e.loaded/sec;
    sz.textContent=fmt(e.loaded)+' / '+fmt(e.total)+' · '+fmt(spd)+'/s';
  };
  xhr.onload=function(){
    bar.remove();
    var d=null; try{ d=JSON.parse(xhr.responseText); }catch(e){}
    if(xhr.status===200 && d && d.ok){
      sz.textContent=fmt(file.size)+' · 已到达电脑'; sz.className='rmeta ok';
      act.textContent='已送达'; act.className='act-pill done'; act.disabled=true;
      finishState('done');
      toast('已发送：'+file.name);
      refresh();
    } else {
      if(xhr.status===410) setOnline(false,true);
      var msg=(d&&d.error)?d.error:('失败 (HTTP '+xhr.status+')');
      sz.textContent=msg; sz.className='rmeta err';
      act.textContent='重试'; act.className='act-pill';
      finishState('err');
      toast(msg, true);
    }
  };
  xhr.onerror=function(){
    bar.remove(); setOnline(false,false);
    sz.textContent='网络连接中断'; sz.className='rmeta err';
    act.textContent='重试'; act.className='act-pill';
    finishState('err');
    toast('上传中断，请重试', true);
  };
  var fd=new FormData(); fd.append('file',file,file.name); xhr.send(fd);
}
function bindInput(id){
  var inp=document.getElementById(id);
  inp.onchange=function(){
    for(var i=0;i<inp.files.length;i++) up(inp.files[i]);
    inp.value='';
  };
}
bindInput('f'); bindInput('fm');

var dz=document.getElementById('dz');
dz.addEventListener('dragover',function(e){ e.preventDefault(); dz.classList.add('drag'); });
dz.addEventListener('dragleave',function(){ dz.classList.remove('drag'); });
dz.addEventListener('drop',function(e){
  e.preventDefault(); dz.classList.remove('drag');
  if(e.dataTransfer&&e.dataTransfer.files){
    for(var i=0;i<e.dataTransfer.files.length;i++) up(e.dataTransfer.files[i]);
  }
});

function refresh(notify){
  return fetch('list').then(function(r){
    if(r.status===410){ setOnline(false,true); return null; }
    setOnline(true); return r.json();
  }).then(function(d){
    if(!d) return;
    var box=document.getElementById('dls'), cnt=document.getElementById('dlcnt'), bdg=document.getElementById('bdg-recv');
    box.innerHTML='';
    var files=d.files||[];
    if(!files.length){
      cnt.hidden=true; bdg.hidden=true;
      box.innerHTML='<div class="empty">电脑端还没有添加共享文件<br>在电脑「发给手机」区域拖入或添加文件后即可下载</div>';
      if(notify) toast('已刷新');
      return;
    }
    cnt.textContent=files.length; cnt.hidden=false;
    bdg.textContent=files.length; bdg.hidden=false;
    files.forEach(function(x){
      var k=kindOf(x.n);
      var row=document.createElement('div'); row.className='row';
      var t=document.createElement('span'); t.className='ftile'+(k.cls?' '+k.cls:''); t.innerHTML=k.svg;
      var main=document.createElement('div'); main.className='rmain';
      var nm=document.createElement('div'); nm.className='rname'; nm.textContent=x.n;
      var sz=document.createElement('div'); sz.className='rmeta'; sz.textContent=fmt(x.s);
      main.appendChild(nm); main.appendChild(sz);
      var a=document.createElement('a'); a.className='act-pill'; a.href='dl/'+x.i; a.textContent='下载';
      row.appendChild(t); row.appendChild(main); row.appendChild(a); box.appendChild(row);
    });
    if(notify) toast('已刷新共享列表');
  }).catch(function(){ setOnline(false,false); });
}
function manualRefresh(){
  var btn=document.getElementById('refBtn');
  btn.classList.add('spin');
  Promise.all([refresh(), refreshClips()]).finally(function(){
    setTimeout(function(){ btn.classList.remove('spin'); }, 350);
  });
}
refresh(); refreshClips();
setInterval(function(){ if(!document.hidden){ refresh(); refreshClips(); } }, 5000);
</script>
</body></html>
"""


def _is_client_disconnect(exc: BaseException | None) -> bool:
    """手机/浏览器主动断开空闲 keep-alive 或取消下载（WinError 10053/10054）属常态，不刷红栈。"""
    if exc is None:
        return False
    if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ConnectionError, TimeoutError)):
        return True
    if isinstance(exc, OSError) and getattr(exc, "winerror", None) in (10053, 10054, 10058, 10038):
        return True
    return False


class _QuietLanServer(ThreadingHTTPServer):
    """局域网 HTTP 服务：屏蔽客户端常规断连（10053/10054）造成的 stderr 刷屏，异常仍走日志。"""

    def handle_error(self, request, client_address):
        import sys
        _, exc, _ = sys.exc_info()
        if _is_client_disconnect(exc):
            log.debug("局域网客户端断开连接 %s：%s", client_address, exc)
            return
        log.warning("局域网请求处理异常 %s", client_address, exc_info=True)


class LanShare:
    """一个「手机传文件 / 局域网伴侣」会话：启停服务、共享清单、收件目录与文本互传。"""

    def __init__(self, inbox_root: str, *, on_text=None, on_uploaded=None, get_clips=None):
        self.inbox_root = inbox_root            # 收件根目录（数据目录/mobile-inbox）
        self.token = ""
        self.port = 0
        self.host_ip = ""                       # 用户手动切换的局域网 IP（空则自动推荐）
        self.expires_at = 0.0
        self.qr_b64 = ""                        # 会话二维码（start 时生成并缓存）
        self._server: ThreadingHTTPServer | None = None
        self._lock = threading.RLock()   # 可重入：add/remove 内部会调 shared_public
        self._shared: list[dict] = []           # [{path, name, size}]
        self._on_text = on_text
        self._on_uploaded = on_uploaded
        self._get_clips = get_clips

    def handle_text(self, text: str, target: str) -> dict:
        if callable(self._on_text):
            return self._on_text(text, target) or {"message": "已送达电脑"}
        return {"message": "已接收文本"}

    def notify_uploaded(self, saved: list[dict]) -> None:
        if callable(self._on_uploaded):
            try:
                self._on_uploaded(saved)
            except Exception as exc:
                log.warning("手机上传后处理回调失败：%s", exc)

    def recent_clips(self) -> list[dict]:
        if callable(self._get_clips):
            try:
                return list(self._get_clips() or [])
            except Exception as exc:
                log.debug("读取电脑剪贴板摘要失败：%s", exc)
        return []

    # -- 生命周期 --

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

    def start(self, minutes: int = DEFAULT_SESSION_MIN, host_ip: str = "") -> dict:
        with self._lock:
            if host_ip:
                self.set_host_ip(host_ip)
            if self._server is not None:
                return {"ok": True, "url": self.url(), "expires_at": self.expires_at}
            self.token = secrets.token_urlsafe(12)
            self.expires_at = time.time() + max(5, int(minutes)) * 60
            server = _QuietLanServer(("0.0.0.0", 0), _Handler)
            server.daemon_threads = True
            server.share = self
            thread = threading.Thread(target=server.serve_forever,
                                      name="vigil-lan-share", daemon=True)
            thread.start()
            self._server = server
            self.port = server.server_address[1]
            return {"ok": True, "url": self.url(), "expires_at": self.expires_at}

    def extend(self, minutes: int = 60) -> float:
        with self._lock:
            if self._server is None:
                raise RuntimeError("会话未开启")
            base = max(time.time(), self.expires_at)
            self.expires_at = base + max(5, min(720, int(minutes))) * 60
            return self.expires_at

    def stop(self) -> None:
        with self._lock:
            server, self._server = self._server, None
            self.token = ""
            self.port = 0
            self.expires_at = 0.0
            self.qr_b64 = ""   # 关闭会话即作废
        if server is not None:
            server.shutdown()
            server.server_close()

    @property
    def running(self) -> bool:
        return self._server is not None

    def url(self) -> str:
        return f"http://{self.active_ip()}:{self.port}/m/{self.token}/"

    # -- 共享清单（电脑 → 手机） --

    def add_shared(self, paths: list[str]) -> list[dict]:
        with self._lock:
            for p in paths:
                ap = os.path.abspath(os.path.expanduser(str(p or "").strip().strip('"')))
                if not os.path.isfile(ap):
                    continue
                if any(x["path"] == ap for x in self._shared):
                    continue
                self._shared.append({
                    "path": ap, "name": os.path.basename(ap),
                    "size": os.path.getsize(ap)})
            return self.shared_public()

    def remove_shared(self, index: int) -> list[dict]:
        with self._lock:
            if 0 <= int(index) < len(self._shared):
                self._shared.pop(int(index))
            return self.shared_public()

    def clear_shared(self) -> list[dict]:
        with self._lock:
            self._shared.clear()
            return []

    def shared_snapshot(self) -> list[dict]:
        with self._lock:
            return list(self._shared)

    def shared_public(self) -> list[dict]:
        with self._lock:
            return [{"i": i, "n": x["name"], "s": x["size"]}
                    for i, x in enumerate(self._shared)]

    # -- 收件（手机 → 电脑） --

    def inbox_dir(self) -> str:
        d = os.path.join(self.inbox_root, f"{date.today().isoformat()}")
        os.makedirs(d, exist_ok=True)
        return d

    def received_list(self, limit: int = 100) -> list[dict]:
        out = []
        root = self.inbox_root
        if os.path.isdir(root):
            for dirpath, _dirs, files in os.walk(root):
                for fn in files:
                    fp = os.path.join(dirpath, fn)
                    try:
                        st = os.stat(fp)
                    except OSError:
                        continue
                    out.append({"name": fn, "path": fp, "size": st.st_size,
                                "ts": int(st.st_mtime * 1000)})
        out.sort(key=lambda x: x["ts"], reverse=True)
        return out[:max(1, int(limit))]

    # -- 手机页 --

    def page_html(self) -> str:
        return _PAGE
