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
    """全局热键召唤的速记小窗页面（桌面端 pywebview 加载；保存走 js_api 免鉴权）。"""
    return """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>Vigil 速记</title>
<style>
  html, body { height: 100%; }
  body { margin: 0; font-family: system-ui, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
         background: #f6f8fb; overflow: hidden; user-select: none; }
  .app { display: flex; flex-direction: column; height: 100vh; }
  header { flex: none; background: linear-gradient(135deg, #3b82f6, #2563eb); color: #fff;
           padding: 12px 18px; display: flex; align-items: center; gap: 9px;
           box-shadow: 0 2px 10px rgba(37, 99, 235, .25); }
  header .logo { width: 26px; height: 26px; border-radius: 8px; background: rgba(255, 255, 255, .22);
                 display: grid; place-items: center; font-size: 13px; }
  header b { font-size: 14px; letter-spacing: .5px; }
  header .sub { font-size: 10.5px; opacity: .82; margin-left: auto; }
  .body { flex: 1; min-height: 0; padding: 14px 18px; display: flex; flex-direction: column; gap: 10px; }
  .fld { width: 100%; border: 1px solid #e3e9f2; outline: none; background: #fff;
         font-family: inherit; font-size: 13px; color: #1d2129; border-radius: 9px;
         padding: 9px 12px; transition: border-color .15s, box-shadow .15s; user-select: text; }
  .fld:focus { border-color: #93b4f5; box-shadow: 0 0 0 3px rgba(37, 99, 235, .10); }
  textarea.fld { flex: 1; min-height: 0; resize: none; font-size: 13.5px; line-height: 1.7; }
  .tags { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
  .tags .tl { font-size: 11.5px; color: #86909c; margin-right: 2px; }
  .chip { font-size: 11.5px; padding: 3px 12px; border-radius: 99px; cursor: pointer;
          background: #fff; border: 1px solid #e3e9f2; color: #4e5969; user-select: none;
          transition: all .12s; }
  .chip:hover { border-color: #93b4f5; }
  .chip.on { background: #eef4ff; border-color: #2563eb; color: #2563eb; font-weight: 600; }
  footer { flex: none; display: flex; align-items: center; gap: 10px; padding: 0 18px 14px; }
  .count { font-size: 11px; color: #86909c; margin-right: auto; font-variant-numeric: tabular-nums; }
  .done { font-size: 12px; color: #16a34a; font-weight: 600; display: none; }
  .hint { font-size: 11px; color: #9aa5b5; }
  button { border: none; cursor: pointer; color: #fff; font-family: inherit;
           background: linear-gradient(135deg, #3b82f6, #2563eb); font-size: 13px;
           font-weight: 600; padding: 8px 26px; border-radius: 9px; }
  button:disabled { opacity: .5; cursor: default; }
</style></head><body><div class="app">
  <header><span class="logo">📝</span><b>速记</b><span class="sub">记录每一天的成长</span></header>
  <div class="body">
    <input id="title" class="fld" maxlength="100" placeholder="今天的工作主题（可留空）" />
    <textarea id="t" class="fld" maxlength="2000"
      placeholder="今天做了什么？记下来…"></textarea>
    <div class="tags" id="tags">
      <span class="tl">标签</span>
      <span class="chip">#开发</span><span class="chip">#需求</span><span class="chip">#bug</span>
      <span class="chip">#优化</span><span class="chip">#其他</span>
    </div>
  </div>
  <footer>
    <span class="count" id="c">0/2000</span>
    <span class="done" id="d">✓ 已记录</span>
    <span class="hint">Ctrl+Enter 保存 · Esc 关闭</span>
    <button id="s">保存</button>
  </footer>
</div>
<script>
const $ = (id) => document.getElementById(id);
const title = $('title'), t = $('t'), c = $('c'), s = $('s'), d = $('d');
t.addEventListener('input', () => { c.textContent = t.value.length + '/2000'; });
document.querySelectorAll('.chip').forEach((chip) => {
  chip.addEventListener('click', () => chip.classList.toggle('on'));
});
const pickedTags = () =>
  [...document.querySelectorAll('.chip.on')].map((el) => el.textContent.slice(1)).join(',');
function closeWin() {
  if (window.pywebview && window.pywebview.api && window.pywebview.api.close_quick)
    window.pywebview.api.close_quick();
  else window.close();
}
async function save() {
  const content = t.value.trim();
  if (!content) { t.focus(); return; }
  s.disabled = true;
  try {
    if (window.pywebview && window.pywebview.api && window.pywebview.api.save_quick) {
      const ok = await window.pywebview.api.save_quick(title.value.trim(), content, pickedTags());
      if (!ok) { s.disabled = false; t.focus(); return; }
    } else {
      const res = await fetch('/api/report/entries', { method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: title.value.trim(), content, tags: pickedTags().split(',').filter(Boolean) }) });
      if (!res.ok) throw new Error('http ' + res.status);
    }
    d.style.display = 'inline';
    title.value = ''; t.value = ''; c.textContent = '0/2000';
    document.querySelectorAll('.chip.on').forEach((el) => el.classList.remove('on'));
    setTimeout(closeWin, 600);
  } catch (e) { alert('保存失败，请重试'); }
  s.disabled = false;
  t.focus();
}
s.addEventListener('click', save);
document.addEventListener('keydown', (e) => {
  if (e.ctrlKey && e.key === 'Enter') save();
  if (e.key === 'Escape') closeWin();
});
window.addEventListener('pywebviewready', () => title.focus());
setTimeout(() => title.focus(), 300);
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
