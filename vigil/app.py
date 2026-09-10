"""HTTP 服务：静态资源、API 分发、访问密码会话、公开状态页与状态徽章。"""
import html
import json
import logging
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from .api import Api, ApiError
from .storage import now_ms

log = logging.getLogger("vigil.web")

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}
HB_CLASS = {0: "down", 1: "up", 2: "degraded"}
BADGE_TEXT = {"up": ("UP", "#16a34a"), "degraded": ("SLOW", "#d97706"),
              "down": ("DOWN", "#dc2626"), "paused": ("PAUSED", "#64748b"),
              "pending": ("INIT", "#2563eb")}


def fmt_latency(ms) -> str:
    if ms is None:
        return "—"
    return f"{ms / 1000:.1f}s" if ms >= 10000 else f"{ms:.0f}ms"


def pct(v) -> str:
    return "—" if v is None else f"{v:.2f}%".replace(".00%", "%")


def beat_title(b: dict) -> str:
    import time as _t
    t = _t.strftime("%m-%d %H:%M:%S", _t.localtime(b["time"] / 1000))
    if b["status"] == 0:
        return f"{t} · 失败 · {b['msg']}"
    return f"{t} · {'缓慢' if b['status'] == 2 else '正常'} · {fmt_latency(b['latency'])}"


def render_status_page(storage, scheduler) -> str:
    """服务端渲染的公开只读状态页（30 秒自动刷新）。"""
    monitors = storage.list_monitors()
    beats_map = storage.recent_beats_all(60)
    up24 = storage.uptime_map(now_ms() - 86_400_000)
    up7 = storage.uptime_map(now_ms() - 7 * 86_400_000)
    active = [m for m in monitors if m["active"]]
    states = {m["id"]: scheduler.get_state(m["id"]) for m in active}

    n_down = sum(1 for s in states.values() if s["state"] == "down")
    n_deg = sum(1 for s in states.values() if s["state"] == "degraded")
    overall = "down" if n_down else ("degraded" if n_deg else "up")
    overall_text = {"up": "所有系统运行正常", "degraded": "部分服务响应缓慢",
                    "down": f"{n_down} 个服务故障"}[overall]
    color = {"up": "#16a34a", "degraded": "#d97706", "down": "#dc2626"}[overall]

    rows = []
    for m in active:
        st = states[m["id"]]
        beats = beats_map.get(m["id"], [])[-60:]
        dots = "".join(
            f'<i class="b {HB_CLASS.get(b["status"], "pending")}" title="{html.escape(beat_title(b))}"></i>'
            for b in beats)
        rows.append(f"""
    <div class="mon">
      <div class="mon-head">
        <span class="dot {st['state']}"></span>
        <b>{html.escape(m["name"])}</b>
        <span class="lat">{fmt_latency(st.get("latency"))}</span>
        <span class="upx">24h {pct(up24.get(m["id"]))}</span>
        <span class="upx">7d {pct(up7.get(m["id"]))}</span>
      </div>
      <div class="strip">{dots or '<span class="muted">暂无数据</span>'}</div>
    </div>""")

    return f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="30">
<title>Vigil · 服务状态</title>
<style>
:root {{ --bg:#f4f6f9; --border:#e7ebf1; --text:#17212b; --muted:#667085;
  --up:#16a34a; --degraded:#d97706; --down:#dc2626; --paused:#94a3b8; --pending:#2563eb; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; color:var(--text);
  font-family:system-ui,"Segoe UI","Microsoft YaHei",sans-serif;
  background:
    radial-gradient(900px 420px at 75% -10%, rgba(37,99,235,.07), transparent 60%),
    radial-gradient(760px 400px at 12% -12%, rgba(14,165,233,.08), transparent 60%),
    var(--bg);
  background-attachment:fixed; }}
.wrap {{ max-width:880px; margin:0 auto; padding:36px 20px 60px; }}
h1 {{ font-size:22px; margin:0 0 18px; display:flex; align-items:center; gap:10px; }}
h1 .mark {{ width:32px; height:32px; border-radius:9px; display:inline-block;
  background:linear-gradient(135deg,#0ea5e9,#6366f1); box-shadow:0 4px 14px rgba(37,99,235,.3); }}
.banner {{ padding:20px 24px; border-radius:14px; font-size:17px; font-weight:700; color:var(--text);
  border:1px solid var(--border); background:#fff;
  border-left:4px solid var(--c,var(--up));
  box-shadow:0 1px 3px rgba(16,24,40,.06); }}
.muted {{ color:var(--muted); font-size:13px; }}
.mon {{ background:#fff; border:1px solid var(--border); border-radius:14px;
  padding:16px 20px; margin-top:14px; box-shadow:0 1px 2px rgba(16,24,40,.04); }}
.mon-head {{ display:flex; align-items:center; gap:11px; flex-wrap:wrap; }}
.dot {{ width:10px; height:10px; border-radius:50%; display:inline-block; flex:none; }}
.dot.up {{ background:var(--up); box-shadow:0 0 0 3px rgba(22,163,74,.14); }}
.dot.degraded {{ background:var(--degraded); box-shadow:0 0 0 3px rgba(217,119,6,.14); }}
.dot.down {{ background:var(--down); animation:pulse 1.4s infinite; }}
.dot.paused {{ background:var(--paused); }} .dot.pending {{ background:var(--pending); }}
@keyframes pulse {{
  0% {{ box-shadow:0 0 0 0 rgba(220,38,38,.3); }}
  70% {{ box-shadow:0 0 0 8px rgba(220,38,38,0); }}
  100% {{ box-shadow:0 0 0 0 rgba(220,38,38,0); }} }}
.lat {{ color:var(--muted); font-size:13px; font-variant-numeric:tabular-nums; }}
.upx {{ color:var(--muted); font-size:13px; margin-left:auto; font-variant-numeric:tabular-nums; }}
.upx + .upx {{ margin-left:0; }}
.strip {{ display:flex; gap:3px; margin-top:12px; }}
.strip .b {{ flex:1; height:24px; border-radius:4px; min-width:3px; }}
.b.up {{ background:#22c55e; }}
.b.degraded {{ background:#f59e0b; }}
.b.down {{ background:#ef4444; }}
.b.pending {{ background:#2563eb; }}
footer {{ margin-top:30px; text-align:center; }}
</style></head><body><div class="wrap">
<h1><span class="mark"></span>服务状态</h1>
<div class="banner" style="--c:{color}">{overall_text}</div>
{''.join(rows) or '<p class="muted">暂无监控</p>'}
<footer><p class="muted">由 Vigil 哨兵驱动 · 每 30 秒自动刷新</p></footer>
</div></body></html>"""


def badge_svg(label: str, state: str) -> str:
    text, color = BADGE_TEXT.get(state, ("INIT", "#2563eb"))
    label = label[:28]
    name_w = 7 * len(label) + 16
    status_w = 7 * len(text) + 14
    dot_x, name_x, status_x = 16, 28, 28 + name_w + 6
    w = status_x + status_w + 12
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="28" role="img">'
            f'<rect width="{w}" height="28" rx="14" fill="#ffffff"/>'
            f'<rect x="0.5" y="0.5" width="{w - 1}" height="27" rx="13.5" fill="none" stroke="#d8dee8"/>'
            f'<circle cx="{dot_x}" cy="14" r="5" fill="{color}"/>'
            f'<text x="{name_x}" y="18" font-family="system-ui,Segoe UI,sans-serif" font-size="12" '
            f'fill="#344054">{html.escape(label)}</text>'
            f'<text x="{status_x}" y="18" font-family="system-ui,Segoe UI,sans-serif" font-size="12" '
            f'font-weight="600" fill="{color}">{text}</text></svg>')


class VigilApp:
    """把 storage/scheduler/notifier 组装起来，供 Handler 访问。"""

    def __init__(self, storage, scheduler, notifier, self_port: int = 0):
        self.storage = storage
        self.scheduler = scheduler
        self.notifier = notifier
        self.api = Api(storage, scheduler, notifier, self_port=self_port)

    def auth_required(self) -> bool:
        return bool(self.storage.get_setting("ui_password_hash"))

    def is_authed(self, headers) -> bool:
        cookies = headers.get("Cookie") or ""
        m = re.search(r"vigil_session=([A-Za-z0-9_\-]+)", cookies)
        return bool(m and m.group(1) in self.api.sessions)


class VigilServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, app: VigilApp):
        super().__init__(address, Handler)
        self.app = app


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Vigil/1.0"

    @property
    def app(self) -> VigilApp:
        return self.server.app

    def log_message(self, fmt, *args):  # 安静模式：正常请求不打日志
        pass

    def do_GET(self):
        self._route("GET")

    def do_POST(self):
        self._route("POST")

    def do_PUT(self):
        self._route("PUT")

    def do_DELETE(self):
        self._route("DELETE")

    # ---------- 路由 ----------

    def _route(self, method: str):
        try:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            query = parse_qs(parsed.query)
            if path.startswith("/api/"):
                return self._api(method, path, query)
            if method != "GET":
                return self._send_json(405, {"error": "方法不允许"})
            if path == "/badge.svg":
                return self._badge(None)
            m = re.match(r"^/badge/(\d+)\.svg$", path)
            if m:
                return self._badge(int(m.group(1)))
            if path == "/status":
                return self._send_html(200, render_status_page(self.app.storage, self.app.scheduler))
            if path in ("/", "/index.html"):
                return self._static_file("index.html")
            if path == "/favicon.svg":
                return self._static_file("favicon.svg")
            if path.startswith("/static/"):
                return self._static_file(path[len("/static/"):])
            self._send_html(404, "<h1>404 Not Found</h1>")
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            log.exception("处理请求失败: %s %s", method, self.path)
            try:
                self._send_json(500, {"error": "服务器内部错误"})
            except Exception:
                pass

    # ---------- API ----------

    def _api(self, method: str, path: str, query: dict):
        authed = (not self.app.auth_required()) or self.app.is_authed(self.headers)
        if path == "/api/session":
            return self._send_json(200, {"auth_required": self.app.auth_required(), "authed": authed})
        if not authed and path != "/api/login":
            return self._send_json(401, {"error": "需要登录"})
        try:
            body = self._read_json() if method in ("POST", "PUT", "DELETE") else {}
            if body is None:
                return self._send_json(400, {"error": "请求体不是合法 JSON"})
            status, data = self.app.api.handle(method, path, query, body)
        except ApiError as e:
            return self._send_json(e.status, {"error": e.message})
        if path == "/api/login" and status == 200 and data.get("token"):
            token = data["token"]
            cookie = f"vigil_session={token}; Path=/; HttpOnly; SameSite=Lax"
            return self._send_json(status, data, extra_headers=[("Set-Cookie", cookie)])
        self._send_json(status, data)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        if length > 1_000_000:
            raise ApiError(413, "请求体太大")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    # ---------- 徽章 ----------

    def _badge(self, monitor_id):
        if monitor_id is None:
            monitors = self.app.storage.list_monitors()
            active = [m for m in monitors if m["active"]]
            states = [self.app.scheduler.get_state(m["id"])["state"] for m in active]
            state = "down" if "down" in states else ("degraded" if "degraded" in states else "up")
            label = "vigil"
        else:
            mon = self.app.storage.get_monitor(monitor_id)
            if mon is None:
                return self._send_html(404, "no such monitor")
            state = self.app.scheduler.get_state(monitor_id)["state"]
            label = mon["name"]
        svg = badge_svg(label, state).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "image/svg+xml; charset=utf-8")
        self.send_header("Content-Length", str(len(svg)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(svg)

    # ---------- 静态资源 ----------

    def _static_file(self, rel: str):
        rel = rel.lstrip("/").replace("\\", "/")
        base = os.path.abspath(STATIC_DIR)
        full = os.path.abspath(os.path.join(base, rel))
        if not full.startswith(base + os.sep):
            return self._send_html(404, "not found")
        if not os.path.isfile(full):
            return self._send_html(404, "not found")
        with open(full, "rb") as f:
            data = f.read()
        ext = os.path.splitext(full)[1].lower()
        self.send_response(200)
        self.send_header("Content-Type",
                         CONTENT_TYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(data)

    # ---------- 响应 ----------

    def _send_json(self, status: int, data, extra_headers=None):
        payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        for k, v in extra_headers or []:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(payload)

    def _send_html(self, status: int, text: str):
        payload = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
