"""基于 mitmproxy 的抓包核心引擎：代理生命周期、Flow 存储、规则执行、断点协程、WS、重放与编排。

架构约束：
- 所有 mitmproxy 导入都在函数内部按需执行，未安装时整个日迹主路径完全不受影响，
  并可通过 API 一键安装。
- 独立后台线程运行 asyncio 事件循环与 DumpMaster；退出时强保证释放断点、关闭监听、
  恢复 Windows 系统代理。
- 列表摘要与大 Body 详情分离，配合单调递增 rev 增量游标，支持长时间高频抓包不卡顿。
"""
from __future__ import annotations

import asyncio
import atexit
import base64
import collections
import http.client
import json
import logging
import os
import re
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from . import proxy_har, proxy_rules, proxy_sys

log = logging.getLogger("vigil.proxy.engine")

MAX_BODY_STORE_BYTES = 2 * 1024 * 1024   # 单条请求/响应体最多缓存在内存 2MB
MAX_WS_FRAMES = 500                      # 单条 WS 连接最多保留 500 帧
BREAKPOINT_TIMEOUT_SEC = 300.0           # 单个断点最长挂起 5 分钟，防止永久泄漏

_TEXT_MIME_HINTS = (
    "text/", "application/json", "application/javascript", "application/x-javascript",
    "application/xml", "application/xhtml", "application/x-www-form-urlencoded",
    "application/graphql", "application/ld+json", "image/svg+xml",
)


def _patch_bcrypt_compat() -> None:
    """修复 passlib 1.7.4 在 bcrypt 4.x/5.x 下的兼容报错，确保 mitmproxy 导入静默稳定。"""
    try:
        import bcrypt  # type: ignore
    except ImportError:
        return
    if not hasattr(bcrypt, "__about__"):
        class _About:
            __version__ = getattr(bcrypt, "__version__", "4.0.0")
        bcrypt.__about__ = _About()  # type: ignore[attr-defined]
    # bcrypt 5.x 对超过 72 字节密码抛 ValueError，导致 passlib 初始化探测崩溃
    if not getattr(bcrypt, "_vigil_patched", False):
        orig_hashpw = bcrypt.hashpw
        def _safe_hashpw(password, salt):
            try:
                return orig_hashpw(password, salt)
            except ValueError as exc:
                if "72 bytes" in str(exc) and isinstance(password, (bytes, bytearray)):
                    return orig_hashpw(bytes(password[:72]), salt)
                raise
        bcrypt.hashpw = _safe_hashpw  # type: ignore[assignment]
        bcrypt._vigil_patched = True  # type: ignore[attr-defined]


def mitmproxy_available() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("mitmproxy") is not None
    except Exception:
        return False


def mitmproxy_version() -> str:
    if not mitmproxy_available():
        return ""
    try:
        _patch_bcrypt_compat()
        from mitmproxy.version import VERSION
        return str(VERSION)
    except Exception:
        return ""


def _is_text_content(content_type: str, raw: bytes) -> bool:
    ct = (content_type or "").split(";", 1)[0].strip().lower()
    if any(ct.startswith(h) or h in ct for h in _TEXT_MIME_HINTS):
        return True
    if ct.startswith(("image/", "audio/", "video/", "font/", "application/octet-stream",
                      "application/pdf", "application/zip", "application/gzip")):
        return False
    if not raw:
        return True
    sample = raw[:4096]
    if b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _decode_body(raw: bytes | None, content_type: str) -> dict:
    """将原始字节转为前端友好结构：文本解码或 base64 + 截断标记。"""
    if not raw:
        return {
            "size": 0,
            "body_text": "",
            "body_base64": "",
            "is_binary": False,
            "is_image": False,
            "truncated": False,
        }
    total_size = len(raw)
    truncated = total_size > MAX_BODY_STORE_BYTES
    data = raw[:MAX_BODY_STORE_BYTES] if truncated else raw
    ct = (content_type or "").split(";", 1)[0].strip().lower()
    is_image = ct.startswith("image/") and ct != "image/svg+xml"
    if _is_text_content(content_type, data) and not is_image:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("gb18030", "replace")
        return {
            "size": total_size,
            "body_text": text,
            "body_base64": "",
            "is_binary": False,
            "is_image": False,
            "truncated": truncated,
        }
    return {
        "size": total_size,
        "body_text": "",
        "body_base64": base64.b64encode(data).decode("ascii"),
        "is_binary": True,
        "is_image": is_image,
        "truncated": truncated,
    }


def _classify_resource(mime: str, url: str, is_ws: bool = False, is_sse: bool = False) -> str:
    if is_ws:
        return "ws"
    if is_sse:
        return "sse"
    m = (mime or "").lower()
    if "json" in m or "graphql" in m or "grpc" in m:
        return "json"
    if "javascript" in m or "ecmascript" in m:
        return "js"
    if "css" in m:
        return "css"
    if "html" in m or "xhtml" in m:
        return "doc"
    if m.startswith("image/"):
        return "img"
    if m.startswith(("audio/", "video/")):
        return "media"
    if m.startswith("font/") or "woff" in m or "ttf" in m:
        return "font"
    if "xml" in m or m.startswith("text/"):
        return "text"
    # 按扩展名补判
    path = urllib.parse.urlsplit(url or "").path.lower()
    if path.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".svg", ".avif")):
        return "img"
    if path.endswith((".js", ".mjs", ".cjs")):
        return "js"
    if path.endswith(".css"):
        return "css"
    if path.endswith((".woff", ".woff2", ".ttf", ".otf")):
        return "font"
    return "other"


def _summary_of(flow: dict) -> dict:
    """构建高频列表使用的轻量 Flow 摘要（不含 Body，保证列表万级流畅）。"""
    return {
        "id": flow["id"],
        "seq": flow["seq"],
        "rev": flow["rev"],
        "started_at": flow["started_at"],
        "duration_ms": flow["duration_ms"],
        "method": flow["method"],
        "scheme": flow["scheme"],
        "host": flow["host"],
        "port": flow["port"],
        "path": flow["path"],
        "url": flow["url"],
        "http_version": flow["http_version"],
        "status_code": flow["status_code"],
        "reason": flow["reason"],
        "content_type": flow["content_type"],
        "mime": flow["mime"],
        "category": flow["category"],
        "req_size": flow["req_size"],
        "res_size": flow["res_size"],
        "state": flow["state"],
        "error": flow["error"],
        "process": flow["process"],
        "tags": flow["tags"],
        "ws_count": len(flow.get("ws_messages") or []),
    }


def _extract_cookies_req(headers: list[list[str]]) -> list[dict]:
    out = []
    for k, v in headers:
        if k.lower() == "cookie":
            for part in v.split(";"):
                if "=" in part:
                    ck, cv = part.split("=", 1)
                    out.append({"name": ck.strip(), "value": cv.strip()})
    return out


def _extract_cookies_res(headers: list[list[str]]) -> list[dict]:
    out = []
    for k, v in headers:
        if k.lower() == "set-cookie":
            first = v.split(";", 1)[0]
            if "=" in first:
                ck, cv = first.split("=", 1)
                out.append({"name": ck.strip(), "value": cv.strip(), "raw": v})
    return out


def _calc_timings(mitm_flow) -> dict:
    """从 mitmproxy HTTPFlow 提取各阶段耗时（毫秒）。"""
    req = getattr(mitm_flow, "request", None)
    res = getattr(mitm_flow, "response", None)
    srv = getattr(mitm_flow, "server_conn", None)
    ts_start = getattr(req, "timestamp_start", None) or 0.0
    ts_req_end = getattr(req, "timestamp_end", None) or ts_start
    ts_res_start = getattr(res, "timestamp_start", None) or 0.0
    ts_res_end = getattr(res, "timestamp_end", None) or ts_res_start

    connect_ms = 0.0
    tls_ms = 0.0
    if srv is not None:
        sc_start = getattr(srv, "timestamp_start", None) or 0.0
        sc_tcp = getattr(srv, "timestamp_tcp_setup", None) or 0.0
        sc_tls = getattr(srv, "timestamp_tls_setup", None) or 0.0
        if sc_start and sc_tcp and sc_tcp >= sc_start:
            connect_ms = round((sc_tcp - sc_start) * 1000.0, 2)
        if sc_tcp and sc_tls and sc_tls >= sc_tcp:
            tls_ms = round((sc_tls - sc_tcp) * 1000.0, 2)

    send_ms = round(max(0.0, (ts_req_end - ts_start) * 1000.0), 2) if ts_start else 0.0
    wait_ms = round(max(0.0, (ts_res_start - ts_req_end) * 1000.0), 2) if ts_res_start and ts_req_end else 0.0
    recv_ms = round(max(0.0, (ts_res_end - ts_res_start) * 1000.0), 2) if ts_res_end and ts_res_start else 0.0
    end_ts = ts_res_end or ts_res_start or ts_req_end or ts_start
    total_ms = round(max(0.0, (end_ts - ts_start) * 1000.0), 2) if ts_start else 0.0
    return {
        "dns": 0.0,
        "connect": connect_ms,
        "tls": tls_ms,
        "send": send_ms,
        "wait": wait_ms,
        "receive": recv_ms,
        "total": total_ms,
    }


def _port_available(host: str, port: int) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind((host if host != "0.0.0.0" else "127.0.0.1", int(port)))
        return True
    except OSError:
        return False
    finally:
        s.close()


class ProxyService:
    """日迹抓包核心服务（单例归属 Api 实例管理，同时在进程表登记便于退出兜底）。"""

    def __init__(self, data_dir: str, storage=None, self_port: int = 0) -> None:
        self.data_dir = os.path.abspath(data_dir)
        self.storage = storage
        self.self_port = int(self_port or 0)
        self._lock = threading.RLock()
        self._resolver = proxy_sys.ProcessResolver()

        # 运行状态
        self._running = False
        self._starting = False
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._master = None
        self._last_error = ""
        self._sysproxy_active = False
        self._effective_upstream = ""
        self._started_at = 0

        # 注册为共享实例（供 AI @ 上下文与自动化只读查证工具读取脱敏抓包异常）
        global _SHARED_SERVICE
        _SHARED_SERVICE = self

        # 当前生效运行参数（从 settings.proxy 恢复上次持久化配置）
        saved_cfg = {}
        if self.storage is not None:
            try:
                saved_cfg = dict(self.storage.get_setting("proxy", {}) or {})
            except Exception:
                saved_cfg = {}
        raw_dmode = str(saved_cfg.get("decrypt_mode") or "").strip().lower()
        if raw_dmode in ("all", "allowlist", "off"):
            dmode = raw_dmode
        else:
            dmode = "all" if bool(saved_cfg.get("https_decrypt", True)) else "off"
        self._config = {
            "listen_host": str(saved_cfg.get("listen_host") or "0.0.0.0"),
            "port": int(saved_cfg.get("port") or 8888),
            "https_decrypt": dmode != "off",
            "decrypt_mode": dmode,
            "auto_sysproxy": bool(saved_cfg.get("auto_sysproxy", True)),
            "capture_lan": bool(saved_cfg.get("capture_lan", False)),
            "upstream_mode": str(saved_cfg.get("upstream_mode") or "auto"),
            "upstream_url": str(saved_cfg.get("upstream_url") or ""),
            "ssl_insecure": bool(saved_cfg.get("ssl_insecure", True)),
            "max_flows": max(200, min(20000, int(saved_cfg.get("max_flows") or 5000))),
            "throttle_preset": "none",
            "throttle_down_kbps": 0,
            "throttle_up_kbps": 0,
            "throttle_latency_ms": 0,
            "ignore_hosts": list(saved_cfg.get("ignore_hosts") or []),
            "allow_hosts": list(saved_cfg.get("allow_hosts") or []),
        }

        # Flow 存储：id -> flow dict（按插入顺序淘汰）
        self._flows: collections.OrderedDict[str, dict] = collections.OrderedDict()
        self._seq = 0
        self._rev = 0
        self._cleared_rev = 0

        # 规则缓存（从 SQLite 同步）
        self._rules: list[dict] = []

        # 挂起断点表：bp_id -> {"info": dict, "event": asyncio.Event, "decision": dict | None}
        self._breakpoints: dict[str, dict] = {}
        self._bp_enabled = True

        # 一键安装 mitmproxy 任务状态
        self._install_state = {"running": False, "ok": None, "log": "", "error": ""}

        # 启动时尝试自愈可能残留的系统代理备份
        try:
            proxy_sys.recover_orphaned_sysproxy(self.data_dir)
        except Exception:
            log.warning("启动自愈系统代理检查失败", exc_info=True)

        self.reload_rules()
        _ACTIVE_SERVICES.add(self)

    # ---------- 规则与配置同步 ----------

    @staticmethod
    def _compile_host_pattern(raw_pat: str, is_regex: bool = False) -> re.Pattern | None:
        p = str(raw_pat or "").strip()
        if not p:
            return None
        if is_regex or any(ch in p for ch in ("^", "$", "(", ")", "[", "]", "\\", "+", "?")):
            try:
                return re.compile(p, re.IGNORECASE)
            except re.error:
                return None
        # 支持纯域名（example.com）、带端口（example.com:8443）与通配符（*.apple.com 同时匹配子域与主域）
        if p.startswith("*.") and ":" not in p:
            base = re.escape(p[2:])
            rx = rf"^(?:[^.]+\.)*{base}(:\d+)?$"
        else:
            esc = re.escape(p).replace(r"\*", ".*")
            rx = rf"^{esc}(:\d+)?$" if ":" not in p else rf"^{esc}$"
        try:
            return re.compile(rx, re.IGNORECASE)
        except re.error:
            return None

    def should_decrypt_tls(self, host: str, port: int = 443) -> tuple[bool, str]:
        """实时判定某 TLS 连接是否应解密（供 tls_clienthello 调用，全模式即时热生效）。

        返回 (should_decrypt, reason)：
        - reason: 'self' | 'off' | 'bypass' | 'allowlist' | 'not_in_allowlist' | 'all'
        """
        h = str(host or "").strip().lower()
        p = int(port or 443)
        if self.self_port and p == self.self_port and h in ("127.0.0.1", "localhost", "::1"):
            return False, "self"
        target = f"{h}:{p}" if h else ""

        with self._lock:
            dmode = str(self._config.get("decrypt_mode") or "all").lower()
            if dmode not in ("all", "allowlist", "off"):
                dmode = "all" if self._config.get("https_decrypt", True) else "off"
            ignore_list = list(self._config.get("ignore_hosts") or [])
            allow_list = list(self._config.get("allow_hosts") or [])
            rules = list(self._rules)

        if dmode == "off":
            return False, "off"

        if not h:
            return (dmode == "all"), dmode

        # 显式透传名单（配置 + bypass 规则）在所有模式下都生效
        for pat in ignore_list:
            rx = self._compile_host_pattern(pat, is_regex=False)
            if rx and (rx.search(target) or rx.search(h)):
                return False, "bypass"
        for r in rules:
            if r.get("enabled") and r.get("rule_type") == "bypass" and r.get("pattern"):
                rx = self._compile_host_pattern(r["pattern"], is_regex=(r.get("match_mode") == "regex"))
                if rx and (rx.search(target) or rx.search(h)):
                    return False, "bypass"

        if dmode == "allowlist":
            for pat in allow_list:
                rx = self._compile_host_pattern(pat, is_regex=False)
                if rx and (rx.search(target) or rx.search(h)):
                    return True, "allowlist"
            return False, "not_in_allowlist"

        return True, "all"

    def reload_rules(self) -> list[dict]:
        rows: list[dict] = []
        if self.storage is not None and hasattr(self.storage, "list_proxy_rules"):
            try:
                rows = [proxy_rules.normalize_rule(r) for r in self.storage.list_proxy_rules()]
            except Exception:
                log.warning("加载抓包规则失败", exc_info=True)
        rows.sort(key=lambda r: (-int(r.get("priority") or 0), int(r.get("id") or 0)))
        with self._lock:
            self._rules = rows
        return rows

    def get_rules(self) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._rules]

    def update_runtime_options(self, patch: dict) -> dict:
        """热更新无需重启代理的运行选项（解密模式、白名单/透传域名、弱网模拟、最大保留条数、断点总开关等）。"""
        with self._lock:
            if "throttle_preset" in patch:
                preset = str(patch["throttle_preset"] or "none").lower()
                if preset in proxy_rules.THROTTLE_PRESETS:
                    p = proxy_rules.THROTTLE_PRESETS[preset]
                    self._config["throttle_preset"] = preset
                    self._config["throttle_down_kbps"] = p["down_kbps"]
                    self._config["throttle_up_kbps"] = p["up_kbps"]
                    self._config["throttle_latency_ms"] = p["latency_ms"]
                elif preset == "custom":
                    self._config["throttle_preset"] = "custom"
            for k in ("throttle_down_kbps", "throttle_up_kbps", "throttle_latency_ms"):
                if k in patch:
                    try:
                        self._config[k] = int(patch[k])
                    except (TypeError, ValueError):
                        pass
            if "max_flows" in patch:
                try:
                    self._config["max_flows"] = max(200, min(20000, int(patch["max_flows"])))
                except (TypeError, ValueError):
                    pass
                self._trim_flows_locked()
            if "bp_enabled" in patch:
                self._bp_enabled = bool(patch["bp_enabled"])
            capture_lan_changed = False
            if "capture_lan" in patch:
                new_cl = bool(patch["capture_lan"])
                capture_lan_changed = (new_cl != bool(self._config.get("capture_lan", False)))
                self._config["capture_lan"] = new_cl
            if "decrypt_mode" in patch:
                dm = str(patch["decrypt_mode"] or "all").strip().lower()
                if dm in ("all", "allowlist", "off"):
                    self._config["decrypt_mode"] = dm
                    self._config["https_decrypt"] = dm != "off"
            elif "https_decrypt" in patch:
                hd = bool(patch["https_decrypt"])
                self._config["https_decrypt"] = hd
                if not hd:
                    self._config["decrypt_mode"] = "off"
                elif self._config.get("decrypt_mode") == "off":
                    self._config["decrypt_mode"] = "all"
            if "ignore_hosts" in patch and isinstance(patch["ignore_hosts"], list):
                self._config["ignore_hosts"] = [str(x).strip() for x in patch["ignore_hosts"] if str(x).strip()]
            if "allow_hosts" in patch and isinstance(patch["allow_hosts"], list):
                self._config["allow_hosts"] = [str(x).strip() for x in patch["allow_hosts"] if str(x).strip()]
            cfg_out = dict(self._config)
            need_sysproxy_refresh = bool(
                capture_lan_changed and self._running and self._sysproxy_active
            )
            cur_port = int(self._config.get("port") or 8888)
            cur_cl = bool(self._config.get("capture_lan", False))
        if need_sysproxy_refresh:
            try:
                proxy_sys.enable_sysproxy(self.data_dir, cur_port, capture_lan=cur_cl)
            except Exception:
                log.warning("热更新局域网代理绕过表失败", exc_info=True)
        return cfg_out

    # ---------- 代理启停与状态 ----------

    def status(self) -> dict:
        with self._lock:
            running = self._running
            starting = self._starting
            cfg = dict(self._config)
            flow_count = len(self._flows)
            rev = self._rev
            bp_count = len(self._breakpoints)
            bp_enabled = self._bp_enabled
            last_error = self._last_error
            effective_upstream = self._effective_upstream
            started_at = self._started_at
            install_state = dict(self._install_state)
        sys_state = proxy_sys.read_sysproxy()
        sysproxy_on = bool(running and proxy_sys.is_sysproxy_pointing_to(cfg["port"]))
        with self._lock:
            self._sysproxy_active = sysproxy_on
        avail = mitmproxy_available()
        cert_info = proxy_sys.ensure_ca_cert(self.data_dir) if avail else {
            "exists": False, "trusted": False, "sha1": "", "subject": "", "not_after": "",
        }
        suggested_port = cfg["port"]
        if not running and not _port_available(cfg["listen_host"], cfg["port"]):
            suggested_port = proxy_sys.find_free_port(cfg["port"], exclude=self.self_port)
        return {
            "available": avail,
            "mitmproxy_version": mitmproxy_version() if avail else "",
            "running": running,
            "starting": starting,
            "started_at": started_at,
            "last_error": last_error,
            "config": cfg,
            "sysproxy_active": sysproxy_on,
            "sysproxy_raw": sys_state,
            "effective_upstream": effective_upstream,
            "tun_detected": proxy_sys.detect_clash_tun(),
            "suggested_port": suggested_port,
            "lan_ips": proxy_sys.lan_ipv4_list(),
            "cert": cert_info,
            "flow_count": flow_count,
            "rev": rev,
            "cleared_rev": self._cleared_rev,
            "breakpoint_count": bp_count,
            "bp_enabled": bp_enabled,
            "throttle_presets": proxy_rules.THROTTLE_PRESETS,
            "install": install_state,
            "self_port": self.self_port,
        }

    def start(self, overrides: dict | None = None) -> dict:
        if not mitmproxy_available():
            raise RuntimeError("未安装 mitmproxy 引擎，请先点击「一键安装引擎」")
        with self._lock:
            if self._running or self._starting:
                return self.status()
            if overrides:
                for k in ("listen_host", "port", "https_decrypt", "decrypt_mode", "auto_sysproxy",
                          "capture_lan", "upstream_mode", "upstream_url", "ssl_insecure",
                          "max_flows", "ignore_hosts", "allow_hosts"):
                    if k in overrides and overrides[k] is not None:
                        self._config[k] = overrides[k]
                if "decrypt_mode" not in overrides and "https_decrypt" in overrides:
                    self._config["decrypt_mode"] = "all" if overrides["https_decrypt"] else "off"
                elif "decrypt_mode" in overrides:
                    self._config["https_decrypt"] = str(self._config["decrypt_mode"]) != "off"
            port = int(self._config.get("port") or 8888)
            if not 1 <= port <= 65535:
                raise ValueError("监听端口范围必须是 1-65535")
            if self.self_port and port == self.self_port:
                raise ValueError(f"端口 {port} 与日迹自身服务端口冲突，请换用其他端口")
            listen_host = str(self._config.get("listen_host") or "0.0.0.0").strip() or "0.0.0.0"
            if not _port_available(listen_host, port):
                free_p = proxy_sys.find_free_port(port + 1 if port < 65535 else 8889, exclude=self.self_port)
                raise RuntimeError(f"端口 {port} 已被其他程序占用，建议在「配置」中改为 {free_p}")
            self._config["port"] = port
            self._config["listen_host"] = listen_host
            self._starting = True
            self._last_error = ""

        # 决定上游代理（先读取未接管前的系统代理快照，避免串接自己！）
        sys_before = proxy_sys.read_sysproxy()
        upstream_mode = str(self._config.get("upstream_mode") or "auto").lower()
        upstream_url = ""
        if upstream_mode == "auto":
            upstream_url = proxy_sys.parse_upstream_from_sysproxy(sys_before, own_port=port)
        elif upstream_mode == "custom":
            raw_u = str(self._config.get("upstream_url") or "").strip()
            if raw_u:
                upstream_url = raw_u if "://" in raw_u else f"http://{raw_u}"
        self._effective_upstream = upstream_url

        ready_ev = threading.Event()
        err_holder: list[str] = []
        cdir = proxy_sys.cert_dir(self.data_dir)
        cfg_snapshot = dict(self._config)

        def _worker():
            _patch_bcrypt_compat()
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                from mitmproxy import options
                from mitmproxy.tools.dump import DumpMaster

                mode_list = [f"upstream:{upstream_url}"] if upstream_url else ["regular"]
                opts = options.Options(
                    listen_host=cfg_snapshot["listen_host"],
                    listen_port=int(cfg_snapshot["port"]),
                    confdir=cdir,
                    mode=mode_list,
                    ssl_insecure=bool(cfg_snapshot.get("ssl_insecure", True)),
                )
                master = DumpMaster(opts, loop=loop, with_termlog=False, with_dumper=False)
                # stream_large_bodies 与 connection_strategy 由内置 addon 在 DumpMaster 装配后注册：
                # 1) stream_large_bodies=10m 防止大文件撑爆内存；
                # 2) connection_strategy=lazy 按需建立上游连接，大幅减少浏览器预连对 Clash 上游节点的并发冲击，
                #    同时让本地 Mock 规则在目标域名不可达时也能直接生效。
                for opt_k, opt_v in (("stream_large_bodies", "10m"), ("connection_strategy", "lazy")):
                    try:
                        master.options.update(**{opt_k: opt_v})
                    except KeyError:
                        pass
                addon = _VigilMitmAddon(self, ready_ev)
                master.addons.add(addon)

                with self._lock:
                    self._loop = loop
                    self._master = master

                loop.run_until_complete(master.run())
            except Exception as exc:
                log.exception("mitmproxy 运行异常")
                err_holder.append(str(exc))
                with self._lock:
                    self._last_error = str(exc)
                ready_ev.set()
            finally:
                try:
                    # 释放所有未决断点
                    self._release_all_breakpoints_sync()
                except Exception as _exc:
                    log.debug("忽略非致命异常（%s）", _exc)
                with self._lock:
                    self._running = False
                    self._starting = False
                    self._master = None
                    self._loop = None
                try:
                    pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                    for task in pending:
                        task.cancel()
                    if pending:
                        loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                    loop.run_until_complete(loop.shutdown_asyncgens())
                except Exception as _exc:
                    log.debug("忽略非致命异常（%s）", _exc)
                try:
                    loop.close()
                except Exception as _exc:
                    log.debug("忽略非致命异常（%s）", _exc)

        t = threading.Thread(target=_worker, name="vigil-mitmproxy", daemon=True)
        self._thread = t
        t.start()

        if not ready_ev.wait(timeout=10.0):
            self.stop()
            raise RuntimeError("代理引擎启动超时，请检查端口或证书目录权限")
        if err_holder:
            with self._lock:
                self._starting = False
                self._running = False
            raise RuntimeError(f"代理启动失败：{err_holder[0]}")

        with self._lock:
            self._starting = False
            self._running = True
            self._started_at = int(time.time() * 1000)

        # 按配置自动接管 Windows 系统代理
        if cfg_snapshot.get("auto_sysproxy", True):
            try:
                res = proxy_sys.enable_sysproxy(
                    self.data_dir,
                    int(cfg_snapshot["port"]),
                    capture_lan=bool(cfg_snapshot.get("capture_lan", False)),
                )
                if res.get("ok"):
                    with self._lock:
                        self._sysproxy_active = True
            except Exception:
                log.warning("自动接管系统代理失败", exc_info=True)

        log.info("抓包代理已启动：%s:%d（upstream=%s）",
                 cfg_snapshot["listen_host"], int(cfg_snapshot["port"]), upstream_url or "直连")
        return self.status()

    def stop(self) -> dict:
        # 无论代理当前是否运行，先确保系统代理已安全恢复
        try:
            proxy_sys.disable_sysproxy(self.data_dir)
        except Exception:
            log.warning("停止抓包时恢复系统代理失败", exc_info=True)
        with self._lock:
            self._sysproxy_active = False
            loop = self._loop
            master = self._master
            thread = self._thread

        self._release_all_breakpoints_sync()
        if loop is not None and master is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(master.shutdown)
            except Exception:
                log.debug("调用 master.shutdown 失败", exc_info=True)
        if thread is not None and thread.is_alive():
            thread.join(timeout=4.0)
        with self._lock:
            self._running = False
            self._starting = False
            self._master = None
            self._loop = None
            self._thread = None
        log.info("抓包代理已停止")
        return self.status()

    def set_sysproxy(self, enabled: bool) -> dict:
        with self._lock:
            port = int(self._config.get("port") or 8888)
            running = self._running
            capture_lan = bool(self._config.get("capture_lan", False))
        if enabled:
            if not running:
                raise RuntimeError("请先启动抓包代理，再开启系统代理接管")
            res = proxy_sys.enable_sysproxy(self.data_dir, port, capture_lan=capture_lan)
            if not res.get("ok"):
                raise RuntimeError(res.get("error") or "开启系统代理失败")
            with self._lock:
                self._sysproxy_active = True
        else:
            proxy_sys.disable_sysproxy(self.data_dir)
            with self._lock:
                self._sysproxy_active = False
        return self.status()

    # ---------- 一键安装 mitmproxy ----------

    def start_install_mitmproxy(self) -> dict:
        if getattr(sys, "frozen", False):
            raise RuntimeError("打包版本暂不支持运行时 pip 安装，请使用包含抓包组件的桌面包")
        with self._lock:
            if self._install_state["running"]:
                return dict(self._install_state)
            self._install_state = {"running": True, "ok": None, "log": "正在准备安装 mitmproxy...\n", "error": ""}

        def _run():
            import subprocess
            cmd = [sys.executable, "-m", "pip", "install", "mitmproxy", "bcrypt>=4.0,<5.0"]
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    creationflags=0x08000000 if sys.platform == "win32" else 0,
                )
                assert proc.stdout is not None
                for raw_line in proc.stdout:
                    try:
                        line = raw_line.decode("utf-8")
                    except UnicodeDecodeError:
                        line = raw_line.decode("gbk", "replace")
                    with self._lock:
                        cur = self._install_state["log"] + line
                        self._install_state["log"] = cur[-12000:]
                code = proc.wait()
                if code == 0 and mitmproxy_available():
                    with self._lock:
                        self._install_state["running"] = False
                        self._install_state["ok"] = True
                        self._install_state["log"] += "\n安装成功！现在可以启动抓包代理。"
                else:
                    with self._lock:
                        self._install_state["running"] = False
                        self._install_state["ok"] = False
                        self._install_state["error"] = f"安装失败（退出码 {code}）"
            except Exception as exc:
                with self._lock:
                    self._install_state["running"] = False
                    self._install_state["ok"] = False
                    self._install_state["error"] = str(exc)

        threading.Thread(target=_run, name="vigil-install-mitm", daemon=True).start()
        with self._lock:
            return dict(self._install_state)

    def install_status(self) -> dict:
        with self._lock:
            return {**self._install_state, "available": mitmproxy_available()}

    # ---------- Flow 存储与查询 ----------

    def _trim_flows_locked(self) -> None:
        limit = int(self._config.get("max_flows") or 5000)
        while len(self._flows) > limit:
            self._flows.popitem(last=False)

    def _upsert_flow(self, flow_id: str, updater) -> dict:
        with self._lock:
            self._rev += 1
            existing = self._flows.get(flow_id)
            if existing is None:
                self._seq += 1
                flow = {
                    "id": flow_id,
                    "seq": self._seq,
                    "rev": self._rev,
                    "started_at": int(time.time() * 1000),
                    "duration_ms": 0.0,
                    "method": "GET",
                    "scheme": "http",
                    "host": "",
                    "port": 80,
                    "path": "/",
                    "url": "",
                    "http_version": "HTTP/1.1",
                    "status_code": 0,
                    "reason": "",
                    "content_type": "",
                    "mime": "",
                    "category": "other",
                    "req_size": 0,
                    "res_size": 0,
                    "state": "pending",
                    "error": "",
                    "process": {"pid": 0, "name": "", "path": "", "remote": False},
                    "tags": [],
                    "timings": {"dns": 0, "connect": 0, "tls": 0, "send": 0, "wait": 0, "receive": 0, "total": 0},
                    "request": {
                        "headers": [], "query": [], "cookies": [], "content_type": "",
                        "body_text": "", "body_base64": "", "is_binary": False, "is_image": False, "truncated": False,
                    },
                    "response": {
                        "headers": [], "cookies": [], "content_type": "",
                        "body_text": "", "body_base64": "", "is_binary": False, "is_image": False, "truncated": False,
                    },
                    "ws_messages": [],
                }
                updater(flow)
                self._flows[flow_id] = flow
                self._trim_flows_locked()
            else:
                updater(existing)
                existing["rev"] = self._rev
                flow = existing
            return flow

    def list_flows(self, since_rev: int = 0) -> dict:
        """增量拉取：since_rev=0 返回全量摘要，>0 只返回 rev > since_rev 的新增/变更条目。"""
        with self._lock:
            reset = bool(since_rev > 0 and since_rev < self._cleared_rev)
            if reset or since_rev <= 0:
                items = [_summary_of(f) for f in self._flows.values()]
            else:
                items = [_summary_of(f) for f in self._flows.values() if f["rev"] > since_rev]
            bps = [dict(v["info"]) for v in self._breakpoints.values()]
            return {
                "rev": self._rev,
                "cleared_rev": self._cleared_rev,
                "reset": reset,
                "total": len(self._flows),
                "items": items,
                "breakpoints": bps,
                "running": self._running,
                "sysproxy_active": self._sysproxy_active,
            }

    def get_flow(self, flow_id: str) -> dict | None:
        with self._lock:
            f = self._flows.get(flow_id)
            return json.loads(json.dumps(f)) if f is not None else None

    def delete_flow(self, flow_id: str) -> bool:
        with self._lock:
            removed = self._flows.pop(flow_id, None) is not None
            if removed:
                self._rev += 1
            return removed

    def clear_flows(self) -> dict:
        with self._lock:
            self._flows.clear()
            self._rev += 1
            self._cleared_rev = self._rev
            return {"rev": self._rev, "cleared_rev": self._cleared_rev, "total": 0}

    def import_flows(self, flows: list[dict], replace: bool = False) -> dict:
        with self._lock:
            if replace:
                self._flows.clear()
                self._rev += 1
                self._cleared_rev = self._rev
            imported = 0
            for raw in flows:
                if not isinstance(raw, dict) or not raw.get("url"):
                    continue
                fid = uuid.uuid4().hex[:16]
                self._seq += 1
                self._rev += 1
                item = dict(raw)
                item["id"] = fid
                item["seq"] = self._seq
                item["rev"] = self._rev
                item["category"] = _classify_resource(
                    item.get("mime") or "", item.get("url") or "",
                    is_ws=("ws" in (item.get("tags") or [])),
                    is_sse=("sse" in (item.get("tags") or [])),
                )
                self._flows[fid] = item
                imported += 1
            self._trim_flows_locked()
            return {"imported": imported, "total": len(self._flows), "rev": self._rev}

    def export_flows_list(self, ids: list[str] | None = None) -> list[dict]:
        with self._lock:
            if ids:
                id_set = set(ids)
                return [json.loads(json.dumps(f)) for fid, f in self._flows.items() if fid in id_set]
            return [json.loads(json.dumps(f)) for f in self._flows.values()]

    # ---------- 断点挂起与放行 ----------

    def _register_breakpoint(self, flow_id: str, phase: str, payload: dict) -> tuple[str, asyncio.Event]:
        bp_id = uuid.uuid4().hex[:12]
        ev = asyncio.Event()
        info = {
            "id": bp_id,
            "flow_id": flow_id,
            "phase": phase,
            "created_at": int(time.time() * 1000),
            **payload,
        }
        with self._lock:
            self._breakpoints[bp_id] = {"info": info, "event": ev, "decision": None}
            self._rev += 1
        return bp_id, ev

    def _pop_breakpoint_decision(self, bp_id: str) -> dict | None:
        with self._lock:
            entry = self._breakpoints.pop(bp_id, None)
            self._rev += 1
            return entry.get("decision") if entry else None

    def list_breakpoints(self) -> list[dict]:
        with self._lock:
            return [dict(v["info"]) for v in self._breakpoints.values()]

    def resolve_breakpoint(self, bp_id: str, action: str = "resume", patch: dict | None = None) -> bool:
        with self._lock:
            entry = self._breakpoints.get(bp_id)
            if entry is None:
                return False
            entry["decision"] = {"action": str(action or "resume").lower(), "patch": patch or {}}
            loop = self._loop
            ev = entry["event"]
            self._rev += 1
        if loop is not None and not loop.is_closed():
            loop.call_soon_threadsafe(ev.set)
        else:
            ev.set()
        return True

    def _release_all_breakpoints_sync(self) -> None:
        with self._lock:
            entries = list(self._breakpoints.values())
            loop = self._loop
        for entry in entries:
            entry["decision"] = {"action": "passthrough", "patch": {}}
            if loop is not None and not loop.is_closed():
                try:
                    loop.call_soon_threadsafe(entry["event"].set)
                except Exception as _exc:
                    log.debug("忽略非致命异常（%s）", _exc)

    # ---------- 重放（Replay）与自由请求构造（Compose） ----------

    def send_request(self, method: str, url: str, headers: list | dict | None = None,
                     body: str = "", timeout: float = 30.0,
                     via_proxy: bool = True, tag: str = "compose") -> dict:
        """发送自定义 HTTP/HTTPS 请求；若代理正在运行且 via_proxy=True，经由本代理发出以便完整捕获。"""
        method = str(method or "GET").strip().upper()
        url = str(url or "").strip()
        if not url:
            raise ValueError("请输入请求 URL")
        if not url.startswith(("http://", "https://")):
            url = "http://" + url

        header_pairs: list[tuple[str, str]] = []
        if isinstance(headers, dict):
            for k, v in headers.items():
                if str(k).strip():
                    header_pairs.append((str(k).strip(), str(v)))
        elif isinstance(headers, list):
            for item in headers:
                if isinstance(item, (list, tuple)) and len(item) >= 2 and str(item[0]).strip():
                    header_pairs.append((str(item[0]).strip(), str(item[1])))
                elif isinstance(item, dict) and str(item.get("key") or "").strip():
                    header_pairs.append((str(item["key"]).strip(), str(item.get("value") or "")))

        skip = {"host", "content-length", "connection", "proxy-connection", "transfer-encoding"}
        clean_headers = {k: v for k, v in header_pairs if k.lower() not in skip}
        body_bytes = body.encode("utf-8") if body and method not in ("GET", "HEAD") else None

        with self._lock:
            running = self._running
            port = int(self._config.get("port") or 8888)

        t0 = time.perf_counter()
        status_code = 0
        reason = ""
        res_headers: list[list[str]] = []
        res_raw = b""
        err_msg = ""
        timeout_sec = max(2.0, min(120.0, float(timeout or 30.0)))
        try:
            if via_proxy and running:
                # 显式经由本机代理发送（避免 Windows urllib.request 对 127.0.0.1/localhost 触发 proxy_bypass 绕过代理）
                parts_u = urllib.parse.urlsplit(url)
                scheme = (parts_u.scheme or "http").lower()
                target_host = parts_u.hostname or ""
                target_port = parts_u.port or (443 if scheme == "https" else 80)
                if scheme == "https":
                    ctx = ssl.create_default_context()
                    ctx.check_hostname = False
                    ctx.verify_mode = ssl.CERT_NONE
                    conn = http.client.HTTPSConnection("127.0.0.1", port, timeout=timeout_sec, context=ctx)
                    conn.set_tunnel(target_host, target_port)
                    req_target = (parts_u.path or "/") + (f"?{parts_u.query}" if parts_u.query else "")
                else:
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout_sec)
                    req_target = url
                try:
                    conn.request(method, req_target, body=body_bytes, headers=clean_headers)
                    resp = conn.getresponse()
                    status_code = int(resp.status)
                    reason = str(resp.reason or "")
                    res_headers = [[k, v] for k, v in resp.getheaders()]
                    res_raw = resp.read(MAX_BODY_STORE_BYTES + 1)
                finally:
                    conn.close()
            else:
                ctx = ssl.create_default_context()
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
                opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx))
                req = urllib.request.Request(url, data=body_bytes, headers=clean_headers, method=method)
                with opener.open(req, timeout=timeout_sec) as resp:
                    status_code = int(resp.status)
                    reason = str(resp.reason or "")
                    res_headers = [[k, v] for k, v in resp.getheaders()]
                    res_raw = resp.read(MAX_BODY_STORE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            status_code = int(exc.code)
            reason = str(exc.reason or "")
            res_headers = [[k, v] for k, v in exc.headers.items()] if exc.headers else []
            try:
                res_raw = exc.read(MAX_BODY_STORE_BYTES + 1)
            except Exception:
                res_raw = b""
        except Exception as exc:
            err_msg = str(exc)

        dur_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        # 自动解压 gzip / br / deflate
        enc = ""
        ct = ""
        for k, v in res_headers:
            kl = k.lower()
            if kl == "content-encoding":
                enc = v.lower()
            elif kl == "content-type":
                ct = v
        if res_raw and "gzip" in enc:
            import gzip
            try:
                res_raw = gzip.decompress(res_raw)
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)
        elif res_raw and "deflate" in enc:
            import zlib
            try:
                res_raw = zlib.decompress(res_raw)
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)
        elif res_raw and "br" in enc:
            try:
                import brotli  # type: ignore
                res_raw = brotli.decompress(res_raw)
            except Exception as _exc:
                log.debug("忽略非致命异常（%s）", _exc)

        decoded_res = _decode_body(res_raw, ct)
        # 如果没走代理，也记一条到 Flow 列表里，方便用户统一在列表里回看
        flow_id = ""
        if not (via_proxy and running):
            parts = urllib.parse.urlsplit(url)
            req_ct = next((v for k, v in header_pairs if k.lower() == "content-type"), "")
            decoded_req = _decode_body(body_bytes, req_ct)
            fid = uuid.uuid4().hex[:16]
            flow_id = fid
            mime = ct.split(";", 1)[0].strip().lower()
            self._upsert_flow(fid, lambda f: f.update({
                "duration_ms": dur_ms,
                "method": method,
                "scheme": parts.scheme or "http",
                "host": parts.hostname or "",
                "port": parts.port or (443 if parts.scheme == "https" else 80),
                "path": (parts.path or "/") + (f"?{parts.query}" if parts.query else ""),
                "url": url,
                "status_code": status_code,
                "reason": reason,
                "content_type": ct,
                "mime": mime,
                "category": _classify_resource(mime, url),
                "req_size": decoded_req["size"],
                "res_size": decoded_res["size"],
                "state": "error" if err_msg else "done",
                "error": err_msg,
                "process": {"pid": os.getpid(), "name": "Daymark 发包器", "path": "", "remote": False},
                "tags": [tag],
                "timings": {"dns": 0, "connect": 0, "tls": 0, "send": 0, "wait": dur_ms, "receive": 0, "total": dur_ms},
                "request": {
                    "headers": [[k, v] for k, v in header_pairs],
                    "query": [[k, v] for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)],
                    "cookies": _extract_cookies_req([[k, v] for k, v in header_pairs]),
                    "content_type": req_ct,
                    "body_text": decoded_req["body_text"],
                    "body_base64": decoded_req["body_base64"],
                    "is_binary": decoded_req["is_binary"],
                    "is_image": decoded_req["is_image"],
                    "truncated": decoded_req["truncated"],
                },
                "response": {
                    "headers": res_headers,
                    "cookies": _extract_cookies_res(res_headers),
                    "content_type": ct,
                    "body_text": decoded_res["body_text"],
                    "body_base64": decoded_res["body_base64"],
                    "is_binary": decoded_res["is_binary"],
                    "is_image": decoded_res["is_image"],
                    "truncated": decoded_res["truncated"],
                },
            }))

        return {
            "ok": not bool(err_msg),
            "error": err_msg,
            "flow_id": flow_id,
            "status_code": status_code,
            "reason": reason,
            "duration_ms": dur_ms,
            "headers": res_headers,
            "content_type": ct,
            "size": decoded_res["size"],
            "body_text": decoded_res["body_text"],
            "body_base64": decoded_res["body_base64"],
            "is_binary": decoded_res["is_binary"],
            "is_image": decoded_res["is_image"],
            "truncated": decoded_res["truncated"],
        }


class _VigilMitmAddon:
    """挂入 mitmproxy DumpMaster 的核心插件：捕获、规则改写、断点拦截、弱网模拟、WS。"""

    def __init__(self, svc: ProxyService, ready_ev: threading.Event) -> None:
        self.svc = svc
        self.ready_ev = ready_ev
        self._flow_tags: dict[str, list[str]] = {}
        self._flow_proc: dict[str, dict] = {}
        self._bypass_seen: dict[str, float] = {}
        self._tls_err_seen: dict[str, float] = {}

    def running(self) -> None:
        self.ready_ev.set()

    def _resolve_client_peer(self, client_conn) -> dict:
        peer = getattr(client_conn, "peername", None)
        if peer and len(peer) >= 2:
            return self.svc._resolver.resolve(
                peer[0], int(peer[1]),
                proxy_port=int(self.svc._config.get("port") or 8888),
            )
        return {"pid": 0, "name": "", "path": "", "remote": False}

    def tls_clienthello(self, data) -> None:
        """TLS 握手前实时判定是否解密或原样透传（全模式热生效，无需重启代理）。"""
        sni = getattr(getattr(data, "client_hello", None), "sni", None) or ""
        srv_addr = getattr(getattr(data, "context", None), "server", None)
        addr_pair = getattr(srv_addr, "address", None) if srv_addr is not None else None
        host = str(sni or (addr_pair[0] if addr_pair else "") or "").strip()
        port = int(addr_pair[1]) if addr_pair and len(addr_pair) >= 2 else 443

        decrypt, reason = self.svc.should_decrypt_tls(host, port)
        if decrypt:
            return

        data.ignore_connection = True
        # 白名单模式下记录轻量的 CONNECT 透传条目（同域名 5 秒去重），便于用户一键点击「解密此域名」
        if reason == "not_in_allowlist" and host:
            now = time.monotonic()
            last = self._bypass_seen.get(host, 0.0)
            if now - last >= 5.0:
                self._bypass_seen[host] = now
                if len(self._bypass_seen) > 1024:
                    cutoff = now - 30.0
                    self._bypass_seen = {k: v for k, v in self._bypass_seen.items() if v >= cutoff}
                proc = self._resolve_client_peer(getattr(getattr(data, "context", None), "client", None))
                fid = f"tun-{uuid.uuid4().hex[:12]}"
                url = f"https://{host}" + (f":{port}" if port != 443 else "")
                self.svc._upsert_flow(fid, lambda f: f.update({
                    "method": "CONNECT",
                    "scheme": "https",
                    "host": host,
                    "port": port,
                    "path": "（白名单外 · HTTPS 原样透传）",
                    "url": url,
                    "http_version": "TLS",
                    "status_code": 200,
                    "reason": "Passthrough",
                    "content_type": "",
                    "mime": "",
                    "category": "tunnel",
                    "state": "tunnel",
                    "process": proc,
                    "tags": ["bypass"],
                }))

    def tls_failed_server(self, data) -> None:
        conn = getattr(data, "conn", None)
        sni = getattr(conn, "sni", None) or (conn.address[0] if getattr(conn, "address", None) else "?")
        err = str(getattr(conn, "error", "") or "TLS handshake failed")
        log.warning("上游 TLS 握手失败 [%s]：%s", sni, err)

    def tls_failed_client(self, data) -> None:
        conn = getattr(data, "conn", None)
        sni = str(getattr(conn, "sni", None) or "").strip()
        err = str(getattr(conn, "error", "") or "")
        # 忽略浏览器正常的预连接提前断开，只记录真正因证书不受信任 / SSL Pinning 导致的握手失败
        if not sni or "connection closed early" in err.lower():
            return
        now = time.monotonic()
        last = self._tls_err_seen.get(sni, 0.0)
        if now - last < 5.0:
            return
        self._tls_err_seen[sni] = now
        if len(self._tls_err_seen) > 512:
            cutoff = now - 30.0
            self._tls_err_seen = {k: v for k, v in self._tls_err_seen.items() if v >= cutoff}
        proc = self._resolve_client_peer(conn)
        fid = f"tlserr-{uuid.uuid4().hex[:12]}"
        self.svc._upsert_flow(fid, lambda f: f.update({
            "method": "CONNECT",
            "scheme": "https",
            "host": sni,
            "port": 443,
            "path": "（客户端拒绝代理证书 / SSL Pinning）",
            "url": f"https://{sni}",
            "http_version": "TLS",
            "status_code": 0,
            "state": "error",
            "error": f"客户端 TLS 握手失败（可能未信任根证书或应用启用了 SSL Pinning）：{err}",
            "category": "other",
            "process": proc,
            "tags": ["tls_err"],
        }))

    def _add_tag(self, fid: str, tag: str) -> list[str]:
        tags = self._flow_tags.setdefault(fid, [])
        if tag not in tags:
            tags.append(tag)
        return list(tags)

    def _resolve_proc(self, flow) -> dict:
        fid = flow.id
        cached = self._flow_proc.get(fid)
        if cached is not None:
            return cached
        peer = getattr(getattr(flow, "client_conn", None), "peername", None)
        proc = {"pid": 0, "name": "", "path": "", "remote": False}
        if peer and len(peer) >= 2:
            proc = self.svc._resolver.resolve(
                peer[0], int(peer[1]),
                proxy_port=int(self.svc._config.get("port") or 8888),
            )
        self._flow_proc[fid] = proc
        if len(self._flow_proc) > 8000:
            # 清理早期映射
            for k in list(self._flow_proc.keys())[:2000]:
                self._flow_proc.pop(k, None)
                self._flow_tags.pop(k, None)
        return proc

    def _sync_request(self, flow, state: str = "pending") -> None:
        req = flow.request
        fid = flow.id
        url = req.pretty_url
        headers = [[k, v] for k, v in req.headers.items(multi=True)]
        req_ct = req.headers.get("content-type", "")
        raw_req = req.get_content(strict=False) or b""
        decoded = _decode_body(raw_req, req_ct)
        parts = urllib.parse.urlsplit(url)
        proc = self._resolve_proc(flow)
        tags = list(self._flow_tags.get(fid) or [])
        started_ms = int((getattr(req, "timestamp_start", None) or time.time()) * 1000)

        def _upd(f: dict):
            f.update({
                "started_at": started_ms,
                "method": req.method,
                "scheme": req.scheme,
                "host": req.pretty_host,
                "port": int(req.port or (443 if req.scheme == "https" else 80)),
                "path": req.path,
                "url": url,
                "http_version": req.http_version,
                "req_size": decoded["size"],
                "state": state,
                "process": proc,
                "tags": tags,
                "request": {
                    "headers": headers,
                    "query": [[k, v] for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True)],
                    "cookies": _extract_cookies_req(headers),
                    "content_type": req_ct,
                    "body_text": decoded["body_text"],
                    "body_base64": decoded["body_base64"],
                    "is_binary": decoded["is_binary"],
                    "is_image": decoded["is_image"],
                    "truncated": decoded["truncated"],
                },
            })

        self.svc._upsert_flow(fid, _upd)

    def _sync_response(self, flow, state: str = "done") -> None:
        res = flow.response
        if res is None:
            return
        fid = flow.id
        headers = [[k, v] for k, v in res.headers.items(multi=True)]
        ct = res.headers.get("content-type", "")
        mime = ct.split(";", 1)[0].strip().lower()
        is_sse = "text/event-stream" in mime
        if is_sse:
            self._add_tag(fid, "sse")
        is_ws = getattr(flow, "websocket", None) is not None
        if is_ws:
            self._add_tag(fid, "ws")
        raw_res = res.get_content(strict=False) or b""
        decoded = _decode_body(raw_res, ct)
        timings = _calc_timings(flow)
        tags = list(self._flow_tags.get(fid) or [])

        def _upd(f: dict):
            f.update({
                "duration_ms": timings["total"],
                "status_code": int(res.status_code),
                "reason": str(res.reason or ""),
                "content_type": ct,
                "mime": mime,
                "category": _classify_resource(mime, f.get("url") or "", is_ws=is_ws, is_sse=is_sse),
                "res_size": decoded["size"],
                "state": state,
                "tags": tags,
                "timings": timings,
                "response": {
                    "headers": headers,
                    "cookies": _extract_cookies_res(headers),
                    "content_type": ct,
                    "body_text": decoded["body_text"],
                    "body_base64": decoded["body_base64"],
                    "is_binary": decoded["is_binary"],
                    "is_image": decoded["is_image"],
                    "truncated": decoded["truncated"],
                },
            })

        self.svc._upsert_flow(fid, _upd)

    async def _apply_throttle(self, is_response: bool, body_size: int) -> bool:
        """执行弱网延迟与限速，返回 False 表示断网模拟应中断连接。"""
        with self.svc._lock:
            preset = self.svc._config.get("throttle_preset", "none")
            down_kbps = int(self.svc._config.get("throttle_down_kbps") or 0)
            up_kbps = int(self.svc._config.get("throttle_up_kbps") or 0)
            latency_ms = int(self.svc._config.get("throttle_latency_ms") or 0)
        if preset == "offline" or down_kbps < 0:
            return False
        delay = 0.0
        if not is_response and latency_ms > 0:
            delay += latency_ms / 1000.0
        kbps = down_kbps if is_response else up_kbps
        if kbps > 0 and body_size > 0:
            delay += min(15.0, body_size / (kbps * 1024.0))
        if delay > 0:
            await asyncio.sleep(delay)
        return True

    def _is_self_traffic(self, flow) -> bool:
        """忽略日迹自身本地端口的内部轮询，防止抓包列表被自己刷屏。"""
        sp = self.svc.self_port
        if not sp:
            return False
        req = getattr(flow, "request", None)
        if req is None:
            return False
        return int(req.port or 0) == sp and str(req.pretty_host or "").lower() in ("127.0.0.1", "localhost", "::1")

    async def request(self, flow) -> None:
        from mitmproxy import http
        if self._is_self_traffic(flow):
            return
        fid = flow.id
        req = flow.request
        # 内置手机/局域网中文证书下载引导页：http://daymark.cert
        if str(req.pretty_host or "").lower() in ("daymark.cert", "ca.daymark"):
            info = proxy_sys.ensure_ca_cert(self.svc.data_dir)
            path = (req.path or "/").split("?", 1)[0].lower()
            if path.endswith((".pem", ".cer", ".crt")):
                src = info.get("cer_path") if path.endswith(".cer") else info.get("pem_path")
                if src and os.path.isfile(src):
                    with open(src, "rb") as f:
                        data = f.read()
                    flow.response = http.Response.make(
                        200,
                        data,
                        {
                            "Content-Type": "application/x-x509-ca-cert",
                            "Content-Disposition": f'attachment; filename="daymark-proxy-ca{os.path.splitext(path)[1]}"',
                        },
                    )
                    return
            html = (
                "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<title>日迹 Daymark 抓包证书安装</title>"
                "<style>body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;"
                "max-width:460px;margin:32px auto;padding:0 18px;color:#1e293b;line-height:1.6}"
                "h1{font-size:20px;margin:0 0 8px}a.btn{display:block;text-align:center;"
                "background:#2563eb;color:#fff;text-decoration:none;padding:12px 16px;"
                "border-radius:10px;font-weight:600;margin:14px 0}"
                ".card{background:#f8fafc;border:1px solid #e2e8f0;border-radius:12px;padding:14px 16px;font-size:14px}"
                "ol{padding-left:20px;margin:8px 0}</style></head><body>"
                "<h1>日迹 Daymark 抓包 CA 证书</h1>"
                "<p>下载并信任此根证书后，即可在当前设备上解密 HTTPS 流量。</p>"
                "<a class='btn' href='/daymark-ca.pem'>下载 iOS / 通用证书 (.pem)</a>"
                "<a class='btn' style='background:#0f766e' href='/daymark-ca.cer'>下载 Android / Windows 证书 (.cer)</a>"
                "<div class='card'><strong>安装步骤</strong><ol>"
                "<li><b>iOS</b>：下载描述文件 → 设置「已下载描述文件」安装 → 通用 → 关于本机 → 证书信任设置 → 开启完全信任。</li>"
                "<li><b>Android</b>：设置 → 安全 → 加密与凭据 → 安装证书 → 选择「CA 证书」并选中刚下载的文件。</li>"
                "</ol></div></body></html>"
            ).encode("utf-8")
            flow.response = http.Response.make(200, html, {"Content-Type": "text/html; charset=utf-8"})
            return
        url = req.pretty_url
        method = req.method
        rules = self.svc.get_rules()

        # 0. 弱网断网模拟
        raw_req = req.get_content(strict=False) or b""
        if not await self._apply_throttle(False, len(raw_req)):
            self._add_tag(fid, "offline")
            self._sync_request(flow, state="error")
            flow.response = http.Response.make(
                503,
                b"Daymark Proxy: Offline Throttle Enabled",
                {"Content-Type": "text/plain; charset=utf-8", "X-Daymark-Throttle": "offline"},
            )
            self._sync_response(flow, state="done")
            return

        # 1. Rewrite 请求阶段
        for r in rules:
            if r["rule_type"] != "rewrite" or not proxy_rules.rule_matches(r, url, method):
                continue
            cfg = r.get("config") or {}
            changed = False
            if cfg.get("req_query"):
                new_url = proxy_rules.apply_rewrite_query(req.pretty_url, cfg["req_query"])
                if new_url != req.pretty_url:
                    req.url = new_url
                    changed = True
            if cfg.get("req_headers"):
                cur_h = [(k, v) for k, v in req.headers.items(multi=True)]
                new_h = proxy_rules.apply_rewrite_headers(cur_h, cfg["req_headers"])
                req.headers.clear()
                for k, v in new_h:
                    req.headers.add(k, v)
                changed = True
            if cfg.get("req_body"):
                new_b, b_changed = proxy_rules.apply_rewrite_body(req.get_content(strict=False) or b"", cfg["req_body"])
                if b_changed:
                    req.set_content(new_b)
                    changed = True
            if changed:
                self._add_tag(fid, "rewrite")
                url = req.pretty_url

        # 2. Map Remote（远程转发）
        for r in rules:
            if r["rule_type"] != "map_remote" or not proxy_rules.rule_matches(r, url, method):
                continue
            new_url = proxy_rules.compute_map_remote_url(url, r)
            if new_url and new_url != url:
                parts = urllib.parse.urlsplit(new_url)
                if parts.scheme and parts.hostname:
                    req.scheme = parts.scheme
                    req.host = parts.hostname
                    req.port = parts.port or (443 if parts.scheme == "https" else 80)
                    req.path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
                    req.headers["Host"] = parts.netloc
                    self._add_tag(fid, "map_remote")
                    url = req.pretty_url
                    break

        # 3. Map Local（本地 Mock）
        for r in rules:
            if r["rule_type"] != "map_local" or not proxy_rules.rule_matches(r, url, method):
                continue
            mock = proxy_rules.build_map_local_response(r)
            self._add_tag(fid, "mock")
            self._sync_request(flow, state="pending")
            if mock["delay_ms"] > 0:
                await asyncio.sleep(mock["delay_ms"] / 1000.0)
            flow.response = http.Response.make(mock["status_code"], mock["body"], mock["headers"])
            self._sync_response(flow, state="done")
            return

        # 4. Breakpoint 请求阶段
        bp_hit = None
        if self.svc._bp_enabled:
            for r in rules:
                if r["rule_type"] != "breakpoint":
                    continue
                phase = str((r.get("config") or {}).get("phase") or "both").lower()
                if phase in ("request", "both") and proxy_rules.rule_matches(r, url, method):
                    bp_hit = r
                    break

        if bp_hit is not None:
            self._add_tag(fid, "breakpoint")
            self._sync_request(flow, state="paused")
            req_ct = req.headers.get("content-type", "")
            decoded = _decode_body(req.get_content(strict=False) or b"", req_ct)
            bp_id, ev = self.svc._register_breakpoint(fid, "request", {
                "rule_name": bp_hit.get("name") or "断点",
                "method": req.method,
                "url": req.pretty_url,
                "headers": [[k, v] for k, v in req.headers.items(multi=True)],
                "body_text": decoded["body_text"],
                "is_binary": decoded["is_binary"],
            })
            try:
                await asyncio.wait_for(ev.wait(), timeout=BREAKPOINT_TIMEOUT_SEC)
            except asyncio.TimeoutError:
                pass
            decision = self.svc._pop_breakpoint_decision(bp_id) or {}
            action = decision.get("action") or "passthrough"
            if action == "abort":
                flow.kill()
                self._sync_request(flow, state="error")
                return
            if action == "resume":
                patch = decision.get("patch") or {}
                if patch.get("method"):
                    req.method = str(patch["method"]).upper()
                if patch.get("url"):
                    req.url = str(patch["url"])
                if isinstance(patch.get("headers"), list):
                    req.headers.clear()
                    for pair in patch["headers"]:
                        if isinstance(pair, (list, tuple)) and len(pair) >= 2 and str(pair[0]).strip():
                            req.headers.add(str(pair[0]).strip(), str(pair[1]))
                if "body_text" in patch and not decoded["is_binary"]:
                    req.set_content(str(patch["body_text"]).encode("utf-8"))

        self._sync_request(flow, state="pending")

    async def response(self, flow) -> None:
        if self._is_self_traffic(flow):
            return
        res = flow.response
        if res is None:
            return
        fid = flow.id
        url = flow.request.pretty_url
        method = flow.request.method
        rules = self.svc.get_rules()

        # 1. Rewrite 响应阶段
        for r in rules:
            if r["rule_type"] != "rewrite" or not proxy_rules.rule_matches(r, url, method):
                continue
            cfg = r.get("config") or {}
            changed = False
            if cfg.get("res_status"):
                try:
                    code = int(cfg["res_status"])
                    if 100 <= code <= 599:
                        res.status_code = code
                        changed = True
                except (TypeError, ValueError):
                    pass
            res_header_actions = list(cfg.get("res_headers") or [])
            if cfg.get("inject_cors"):
                res_header_actions = proxy_rules.cors_headers_actions() + res_header_actions
            if res_header_actions:
                cur_h = [(k, v) for k, v in res.headers.items(multi=True)]
                new_h = proxy_rules.apply_rewrite_headers(cur_h, res_header_actions)
                res.headers.clear()
                for k, v in new_h:
                    res.headers.add(k, v)
                changed = True
            if cfg.get("res_body"):
                new_b, b_changed = proxy_rules.apply_rewrite_body(res.get_content(strict=False) or b"", cfg["res_body"])
                if b_changed:
                    res.set_content(new_b)
                    changed = True
            if changed:
                self._add_tag(fid, "rewrite")

        # 2. Breakpoint 响应阶段
        bp_hit = None
        if self.svc._bp_enabled:
            for r in rules:
                if r["rule_type"] != "breakpoint":
                    continue
                phase = str((r.get("config") or {}).get("phase") or "both").lower()
                if phase in ("response", "both") and proxy_rules.rule_matches(r, url, method):
                    bp_hit = r
                    break

        if bp_hit is not None:
            self._add_tag(fid, "breakpoint")
            self._sync_response(flow, state="paused")
            ct = res.headers.get("content-type", "")
            decoded = _decode_body(res.get_content(strict=False) or b"", ct)
            bp_id, ev = self.svc._register_breakpoint(fid, "response", {
                "rule_name": bp_hit.get("name") or "断点",
                "method": method,
                "url": url,
                "status_code": int(res.status_code),
                "headers": [[k, v] for k, v in res.headers.items(multi=True)],
                "body_text": decoded["body_text"],
                "is_binary": decoded["is_binary"],
            })
            try:
                await asyncio.wait_for(ev.wait(), timeout=BREAKPOINT_TIMEOUT_SEC)
            except asyncio.TimeoutError:
                pass
            decision = self.svc._pop_breakpoint_decision(bp_id) or {}
            action = decision.get("action") or "passthrough"
            if action == "abort":
                flow.kill()
                self._sync_response(flow, state="error")
                return
            if action == "resume":
                patch = decision.get("patch") or {}
                if patch.get("status_code"):
                    try:
                        res.status_code = max(100, min(599, int(patch["status_code"])))
                    except (TypeError, ValueError):
                        pass
                if isinstance(patch.get("headers"), list):
                    res.headers.clear()
                    for pair in patch["headers"]:
                        if isinstance(pair, (list, tuple)) and len(pair) >= 2 and str(pair[0]).strip():
                            res.headers.add(str(pair[0]).strip(), str(pair[1]))
                if "body_text" in patch and not decoded["is_binary"]:
                    res.set_content(str(patch["body_text"]).encode("utf-8"))

        # 3. 响应阶段弱网限速
        raw_res = res.get_content(strict=False) or b""
        await self._apply_throttle(True, len(raw_res))
        self._sync_response(flow, state="done")

    def error(self, flow) -> None:
        if self._is_self_traffic(flow):
            return
        fid = flow.id
        err_msg = str(getattr(flow.error, "msg", "") or flow.error or "连接错误")
        self.svc._upsert_flow(fid, lambda f: f.update({
            "state": "error",
            "error": err_msg,
        }))

    def websocket_start(self, flow) -> None:
        fid = flow.id
        self._add_tag(fid, "ws")
        self.svc._upsert_flow(fid, lambda f: f.update({
            "state": "ws",
            "category": "ws",
            "tags": list(self._flow_tags.get(fid) or ["ws"]),
        }))

    def websocket_message(self, flow) -> None:
        ws = getattr(flow, "websocket", None)
        if ws is None or not ws.messages:
            return
        msg = ws.messages[-1]
        fid = flow.id
        raw = msg.content or b""
        is_text = bool(getattr(msg, "is_text", True))
        if is_text:
            try:
                text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
            except UnicodeDecodeError:
                text = bytes(raw).decode("utf-8", "replace")
            b64 = ""
        else:
            text = ""
            b64 = base64.b64encode(bytes(raw[:65536])).decode("ascii")
        frame = {
            "from_client": bool(msg.from_client),
            "is_text": is_text,
            "size": len(raw),
            "timestamp": int((getattr(msg, "timestamp", None) or time.time()) * 1000),
            "text": text[:131072],
            "base64": b64,
        }

        def _append(f: dict):
            msgs = f.setdefault("ws_messages", [])
            msgs.append(frame)
            if len(msgs) > MAX_WS_FRAMES:
                del msgs[:len(msgs) - MAX_WS_FRAMES]
            f["category"] = "ws"
            if f.get("state") != "done":
                f["state"] = "ws"

        self.svc._upsert_flow(fid, _append)

    def websocket_end(self, flow) -> None:
        fid = flow.id
        self.svc._upsert_flow(fid, lambda f: f.update({"state": "done"}))


# ---------- 全局退出清理注册表 ----------

_ACTIVE_SERVICES: set[ProxyService] = set()
_SHARED_SERVICE: ProxyService | None = None


def get_shared() -> ProxyService | None:
    """返回最近创建的抓包服务实例（无则返回 None）。"""
    if _SHARED_SERVICE is not None:
        return _SHARED_SERVICE
    for svc in list(_ACTIVE_SERVICES):
        return svc
    return None


def shutdown_all() -> None:
    """进程退出时强制停止所有抓包实例并还原系统代理。"""
    for svc in list(_ACTIVE_SERVICES):
        try:
            svc.stop()
        except Exception:
            log.warning("退出时停止抓包服务失败", exc_info=True)


atexit.register(shutdown_all)
