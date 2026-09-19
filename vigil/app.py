"""HTTP 服务：静态资源、API 分发、访问密码会话、状态徽章。"""
import html
import json
import logging
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__
from .api import Api, ApiError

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
BADGE_TEXT = {"up": ("UP", "#16a34a"), "degraded": ("SLOW", "#d97706"),
              "down": ("DOWN", "#dc2626"), "paused": ("PAUSED", "#64748b"),
              "pending": ("INIT", "#2563eb")}


def quick_page_html() -> str:
    """全局热键速记页：优先后端构建产物 static/quick.html（Ant Design）。"""
    path = os.path.join(STATIC_DIR, "quick.html")
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except OSError:
            log.warning("读取 quick.html 失败，回退内联页")
    return _FALLBACK_QUICK_HTML


# 构建产物缺失时的兜底（仍可用，样式从简）
_FALLBACK_QUICK_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>日报助手 · 速记</title>
<style>
  html, body { height: 100%; margin: 0; }
  body { font-family: system-ui, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
         background: #f4f6fb; color: #1d2129; overflow: hidden; }
  .app { height: 100vh; display: flex; flex-direction: column; }
  header { padding: 14px 16px; background: #fff; border-bottom: 1px solid #e8ecf4; font-weight: 700; }
  .body { flex: 1; padding: 16px; display: flex; flex-direction: column; gap: 12px; min-height: 0; }
  input, textarea { font: inherit; border: 1px solid #e8ecf4; border-radius: 10px; padding: 9px 12px; outline: none; }
  input:focus, textarea:focus { border-color: #2563eb; box-shadow: 0 0 0 3px rgba(37,99,235,.12); }
  textarea { flex: 1; resize: none; }
  footer { padding: 12px 16px; display: flex; justify-content: space-between; background: #fff; border-top: 1px solid #e8ecf4; }
  button { background: #2563eb; color: #fff; border: none; border-radius: 9px; padding: 8px 22px; font-weight: 600; cursor: pointer; }
</style></head><body><div class="app">
  <header>速记</header>
  <div class="body">
    <input id="title" maxlength="100" placeholder="今天的工作主题（可留空）" />
    <textarea id="t" maxlength="2000" placeholder="今天做了什么？记下来…"></textarea>
  </div>
  <footer><span>Ctrl+Enter 保存 · Esc 关闭</span><button id="s">保存</button></footer>
</div>
<script>
const $ = (id) => document.getElementById(id);
const title = $('title'), t = $('t'), s = $('s');
function closeWin() {
  if (window.pywebview?.api?.close_quick) window.pywebview.api.close_quick();
  else window.close();
}
async function save() {
  const content = t.value.trim();
  if (!content) { t.focus(); return; }
  s.disabled = true;
  try {
    if (window.pywebview?.api?.save_quick) {
      await window.pywebview.api.save_quick(title.value.trim(), content, '');
    } else {
      const res = await fetch('/api/report/entries', { method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: title.value.trim(), content, tags: [] }) });
      if (!res.ok) throw new Error('http');
    }
    setTimeout(closeWin, 400);
  } catch (e) { alert('保存失败'); }
  s.disabled = false;
}
s.onclick = save;
document.addEventListener('keydown', (e) => {
  if (e.ctrlKey && e.key === 'Enter') save();
  if (e.key === 'Escape') closeWin();
});
setTimeout(() => title.focus(), 200);
</script></body></html>"""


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
            if path == "/quick":
                return self._send_html(200, quick_page_html())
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
            return self._send_json(200, {"auth_required": self.app.auth_required(),
                                         "authed": authed, "version": __version__})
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
