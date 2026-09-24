"""HTTP 服务：静态资源、API 分发、访问密码会话、状态徽章。"""
import html
import json
import logging
import os
import re
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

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

# 对比缓存文件路由：diff.png / p1-a.png / p12-b.png 这类名字（含连字符）
COMPARE_FILE_RE = re.compile(r"^/api/compare/file/([0-9a-f]{16})/([A-Za-z0-9_-]+)\.png$")


def quick_page_html() -> str:
    """全局热键速记页：优先后端构建产物 static/quick.html（Ant Design）。"""
    return _page_html("quick.html", _FALLBACK_QUICK_HTML)


def clipboard_page_html() -> str:
    """剪贴板历史小窗页：优先后端构建产物 static/clipboard.html（Ant Design）。"""
    return _page_html("clipboard.html", _FALLBACK_CLIPBOARD_HTML)


def todo_quick_page_html() -> str:
    """待办小窗页：优先后端构建产物 static/todo-quick.html（Ant Design）。"""
    return _page_html("todo-quick.html", _FALLBACK_TODO_QUICK_HTML)


def _page_html(name: str, fallback: str) -> str:
    path = os.path.join(STATIC_DIR, name)
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except OSError:
            log.warning("读取 %s 失败，回退内联页", name)
    return fallback


# 构建产物缺失时的兜底（仍可用，样式从简）
_FALLBACK_QUICK_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>日迹 · 速记</title>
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

_FALLBACK_TODO_QUICK_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>日迹 · 待办</title>
<style>
  html, body { height: 100%; margin: 0; }
  body { font-family: system-ui, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
         background: #f4f6fb; color: #1d2129; overflow: hidden; }
  .app { height: 100vh; display: flex; flex-direction: column; }
  header { padding: 14px 16px; background: #fff; border-bottom: 1px solid #e8ecf4; font-weight: 700; }
  .body { flex: 1; overflow: auto; padding: 12px 16px; }
  input { width: 100%; box-sizing: border-box; font: inherit; border: 1px solid #e8ecf4;
          border-radius: 10px; padding: 8px 12px; outline: none; }
  .row { display: flex; align-items: center; gap: 8px; padding: 8px 2px; border-bottom: 1px solid #eef1f6; }
  .row .t { flex: 1; }
  .row.done .t { color: #98a2b3; text-decoration: line-through; }
  .row .due { color: #d97706; font-size: 12px; }
  .row .due.overdue { color: #dc2626; }
  label { display: flex; align-items: center; gap: 8px; flex: 1; }
  footer { padding: 10px 16px; border-top: 1px solid #e8ecf4; color: #667085; font-size: 12px; }
</style></head><body><div class="app">
  <header>今日待办</header>
  <div class="body"><input id="new" placeholder="要做什么？回车添加…" />
    <div id="list"></div>
    <div id="up"></div>
  </div>
  <footer>勾选完成 · Esc 关闭</footer>
</div>
<script>
const list = document.getElementById('list'), up = document.getElementById('up'),
      newInput = document.getElementById('new');
function closeWin() {
  if (window.pywebview?.api?.close_todo) window.pywebview.api.close_todo();
  else window.close();
}
function esc(s) { const d = document.createElement('div'); d.textContent = s; return d.innerHTML; }
function fmt(ms) {
  const d = new Date(ms || 0), now = new Date();
  return (d.toDateString() === now.toDateString() ? '今天 ' : (d.getMonth()+1)+'-'+(d.getDate())+' ')
         + String(d.getHours()).padStart(2,'0') + ':' + String(d.getMinutes()).padStart(2,'0');
}
function row(t) {
  return '<div class="row' + (t.done ? ' done' : '') + '" data-id="' + t.id + '">'
    + '<label><input type="checkbox" data-toggle="' + t.id + '"' + (t.done ? ' checked' : '') + '/>'
    + '<span class="t">' + esc(t.title) + '</span></label>'
    + (t.due_at ? '<span class="due' + (t.due_at < Date.now() && !t.done ? ' overdue' : '') + '">'
       + fmt(t.due_at) + '</span>' : '')
    + '</div>';
}
async function load() {
  let items = [], upItems = [];
  if (window.pywebview?.api?.todo_list_today) {
    const r = await window.pywebview.api.todo_list_today();
    items = (r && r.items) || []; upItems = (r && r.upcoming) || [];
  } else {
    try {
      const res = await fetch('/api/todos?view=today&page_size=50');
      if (res.ok) items = (await res.json()).items || [];
      const res2 = await fetch('/api/todos?view=upcoming&page_size=10');
      if (res2.ok) upItems = (await res2.json()).items || [];
    } catch (e) {}
  }
  list.innerHTML = items.map(row).join('') || '<p style="color:#98a2b3">今天没有待办</p>';
  up.innerHTML = upItems.length ? '<p style="color:#98a2b3;font-size:12px;margin:10px 0 4px">即将到来</p>'
    + upItems.map(row).join('') : '';
}
async function toggle(id) {
  if (window.pywebview?.api?.todo_toggle) await window.pywebview.api.todo_toggle(id);
  else await fetch('/api/todos/' + id + '/toggle', { method: 'POST' }).catch(() => {});
  load();
}
newInput.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && newInput.value.trim()) {
    const v = newInput.value.trim();
    if (window.pywebview?.api?.todo_add) window.pywebview.api.todo_add(v);
    else fetch('/api/todos', { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ title: v }) }).catch(() => {});
    newInput.value = '';
    setTimeout(load, 200);
  }
});
document.addEventListener('change', (e) => {
  const id = e.target.getAttribute && e.target.getAttribute('data-toggle');
  if (id) toggle(id);
});
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeWin(); });
load();
</script></body></html>"""


# 剪贴板小窗兜底页（构建产物缺失时仍可用：列表 + 点击复制 + Esc 关闭）
_FALLBACK_CLIPBOARD_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>日迹 · 剪贴板历史</title>
<style>
  html, body { height: 100%; margin: 0; }
  body { font-family: system-ui, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
         background: #f4f6fb; color: #1d2129; overflow: hidden; }
  header { padding: 12px 16px; background: #fff; border-bottom: 1px solid #e8ecf4; font-weight: 700; }
  #list { height: calc(100vh - 94px); overflow-y: auto; padding: 10px 12px; box-sizing: border-box; }
  .it { padding: 10px 12px; border: 1px solid #e8ecf4; border-radius: 10px; margin-bottom: 8px;
        cursor: pointer; background: #fff; word-break: break-all; }
  .it:hover { border-color: #2563eb; }
  .it .k { font-size: 11px; color: #8a94a6; }
  footer { padding: 10px 16px; background: #fff; border-top: 1px solid #e8ecf4; font-size: 12px; color: #667488; }
  input { width: 100%; box-sizing: border-box; font: inherit; border: 1px solid #e8ecf4;
          border-radius: 10px; padding: 8px 12px; margin: 8px 0 0; outline: none; }
</style></head><body><div>
  <header>剪贴板历史</header>
  <input id="q" placeholder="搜索…" />
  <div id="list"></div>
  <footer>点击条目复制并粘回原窗口 · Esc 关闭</footer>
</div>
<script>
const list = document.getElementById('list'), q = document.getElementById('q');
let timer = null;
function closeWin() {
  if (window.pywebview?.api?.close_clipboard) window.pywebview.api.close_clipboard();
  else window.close();
}
function esc(s) { const d = document.createElement('div'); d.textContent = s; return d.innerHTML; }
async function load() {
  const kw = encodeURIComponent(q.value.trim());
  let items = [];
  try {
    const res = await fetch('/api/clipboard/list?page_size=60' + (kw ? '&q=' + kw : ''));
    if (res.ok) items = (await res.json()).items || [];
  } catch (e) {}
  if (!items.length && window.pywebview?.api?.list_clipboard) {
    const r = await window.pywebview.api.list_clipboard(q.value.trim());
    items = (r && r.items) || [];
  }
  list.innerHTML = items.map(it => {
    const label = { text: '文本', image: '图片', files: '文件', video: '视频' }[it.kind] || it.kind;
    const body = it.kind === 'image' ? '<img src="/api/clipboard/image/' + it.id + '.png" style="max-width:100%">'
      : '<div>' + esc(it.kind === 'files' ? (it.text_preview || '') : (it.content || '').slice(0, 300)) + '</div>';
    return '<div class="it" data-id="' + it.id + '"><div class="k">' + label + '</div>' + body + '</div>';
  }).join('') || '<p style="color:#8a94a6">暂无记录</p>';
}
list.onclick = async (e) => {
  const it = e.target.closest('.it');
  if (!it) return;
  // 必须等写回完成再关窗：mark_copied 在 copy_clipboard_item 成功路径上，
  // 提前 hide 会丢掉"关窗自动粘贴"标记
  try {
    if (window.pywebview?.api?.copy_clipboard_item) {
      await window.pywebview.api.copy_clipboard_item(it.dataset.id);
    } else {
      await fetch('/api/clipboard/' + it.dataset.id + '/copy', { method: 'POST' });
    }
  } catch (err) {}
  closeWin();
};
q.oninput = () => { clearTimeout(timer); timer = setTimeout(load, 250); };
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeWin(); });
load();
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
        return bool(m and self.api.session_touch(m.group(1)))


class VigilServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, app: VigilApp):
        super().__init__(address, Handler)
        self.app = app


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Daymark/1.0"
    SLOW_MS = 800          # 本地服务，慢请求本身就是异常信号

    @property
    def app(self) -> VigilApp:
        return self.server.app

    def send_response(self, code, message=None):
        self._status = code
        super().send_response(code, message)

    def log_message(self, fmt, *args):  # 正常 2xx 不刷屏；异常/慢请求由 _route 记录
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
        t0 = time.perf_counter()
        self._status = 0
        self._client_abort = False
        try:
            self._dispatch(method)
        finally:
            ms = (time.perf_counter() - t0) * 1000
            code = self._status or 0
            # 客户端主动掐断（视频拖进度/换源）不是服务错误，不进 WARNING
            if getattr(self, "_client_abort", False):
                return
            if code >= 400 or ms >= self.SLOW_MS:
                log.warning("%s %s → %s（%.0fms）",
                            method, self.path, code or "无响应", ms)

    @staticmethod
    def _is_client_abort(exc: BaseException) -> bool:
        """播放器/浏览器中途掐连接：BrokenPipe/Reset/Abort、Windows 10053/10054。"""
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError)):
            return True
        if isinstance(exc, OSError):
            winerror = getattr(exc, "winerror", None)
            if winerror in (10053, 10054, 10058, 10038):
                return True
            # ConnectionError 覆盖 abort/reset
            if isinstance(exc, ConnectionError):
                return True
        return False

    def _dispatch(self, method: str):
        try:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            query = parse_qs(parsed.query, keep_blank_values=True)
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
            if path == "/clipboard":
                return self._send_html(200, clipboard_page_html())
            if path == "/todo-quick":
                return self._send_html(200, todo_quick_page_html())
            if path in ("/", "/index.html"):
                return self._static_file("index.html")
            if path == "/favicon.svg":
                return self._static_file("favicon.svg")
            if path.startswith("/static/"):
                return self._static_file(path[len("/static/"):])
            self._send_html(404, "<h1>404 Not Found</h1>")
        except Exception as e:
            if self._is_client_abort(e):
                self._client_abort = True
                self.close_connection = True
                log.debug("客户端中断连接（预期内）: %s %s", method, getattr(self, "path", ""))
                return
            log.exception("处理请求失败: %s %s", method, self.path)
            try:
                self._send_json(500, {"error": "服务器内部错误"})
            except Exception:
                self.close_connection = True
                pass

    # ---------- API ----------

    def _cross_site(self) -> bool:
        """这个写请求是不是别的网页发过来的（本机端口被 drive-by 网页 POST 是真实风险）。

        只采信浏览器必带、而非浏览器客户端不会带错的信号：Sec-Fetch-Site 明确
        cross-site，或 Origin/Referer 的 host 与本机 Host 不一致，或来源是
        file:// 这类不透明源（Origin: null）。这些头都不带（curl、命令行）一律
        放行，避免误伤桌面端与脚本。
        """
        if (self.headers.get("Sec-Fetch-Site") or "").strip().lower() == "cross-site":
            return True
        host = (self.headers.get("Host") or "").strip().lower()
        for name in ("Origin", "Referer"):
            v = (self.headers.get(name) or "").strip().lower()
            if not v:
                continue
            if v == "null":
                return True
            netloc = (urlparse(v).netloc or "").lower()
            if netloc and host and netloc != host:
                return True
        return False

    def _api(self, method: str, path: str, query: dict):
        if method != "GET" and self._cross_site():
            return self._send_json(403, {"error": "跨站请求被拒绝"})
        authed = (not self.app.auth_required()) or self.app.is_authed(self.headers)
        if path == "/api/session":
            return self._send_json(200, {"auth_required": self.app.auth_required(),
                                         "authed": authed, "version": __version__})
        if not authed and path != "/api/login":
            return self._send_json(401, {"error": "需要登录"})
        m = re.match(r"^/api/clipboard/image/(\d+)\.png$", path)
        if m and method == "GET":
            return self._clipboard_image(int(m.group(1)))
        if path == "/api/profile/avatar.png" and method == "GET":
            return self._profile_avatar()
        m = re.match(r"^/api/notes/file/([0-9a-f]{64})$", path)
        if m and method == "GET":
            return self._note_file(m.group(1), query)
        if path == "/api/notes/file" and method == "PUT":
            return self._note_file_put(query)   # 裸字节流式分支，不走 _read_json
        # 本地视频预览：按绝对路径流式返回（含 Range，WebView2 拖进度条需要）
        if path == "/api/videos/file" and method == "GET":
            return self._video_file(query)
        # 对比差异图 / PDF 页渲染图（compare 落盘缓存）
        m = COMPARE_FILE_RE.match(path)
        if m and method == "GET":
            return self._compare_file(m.group(1), m.group(2))
        # 拖放导入：WebView2 不暴露 file.path，整文件流到系统临时目录（不污染 videos/）
        if path == "/api/videos/import" and method == "POST":
            return self._video_import(query)
        # 对比页拖放上传：把前端拿不到路径的文件落盘换回路径
        if path == "/api/compare/upload" and method == "POST":
            return self._compare_upload(query)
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
        # 本机批处理图片：base64 后可达数百 MB（上限对齐 image_tools.MAX_TOTAL 展开）
        # 28MB 会导致多图 413；本地服务可放开
        if length > 400_000_000:
            # 不读完这些字节就回 413，必须断链，否则残留体会被当成下一条 keep-alive 请求
            self.close_connection = True
            raise ApiError(413, "请求体太大（单次建议 ≤200MB 原图）")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

    # ---------- 剪贴板图片 ----------

    def _clipboard_image(self, cid: int):
        item = self.app.storage.get_clipboard_item(cid)
        # kind=image 是捕获的图片副本；files/video 条目的 file 字段是图片文件的预览图
        if not item or not item["file"]:
            return self._send_html(404, "not found")
        from .clipboard import clipboard_file_abspath
        full = clipboard_file_abspath(self.app.storage, item["file"])
        if not full or not os.path.isfile(full):
            return self._send_html(404, "not found")
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    # ---------- 笔记附件（流式上传 / Range 下载） ----------

    def _video_import(self, query: dict):
        """POST /api/videos/import?name=clip.mp4 — body 为裸字节，流式落盘。
        桌面拖放拿不到绝对路径时，前端把 File 传到本机服务换回 path。
        写入系统临时目录，避免在输出 videos/ 下留下 _import。"""
        from . import video_tools
        name = (query.get("name") or [""])[0]
        try:
            safe = video_tools.safe_import_name(name)
        except video_tools.VideoToolsError as e:
            # body 可能已在途，不读完必须断链
            self.close_connection = True
            return self._send_json(e.status, {"error": e.message})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length，无法接收文件"})
        if length > video_tools.VIDEO_IMPORT_MAX:
            self.close_connection = True
            gb = video_tools.VIDEO_IMPORT_MAX // (1024 ** 3)
            return self._send_json(413, {"error": f"视频超过导入上限 {gb}GB"})
        out_dir = os.path.join(tempfile.gettempdir(), "vigil-import")
        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError as e:
            self.close_connection = True
            return self._send_json(500, {"error": f"无法创建导入目录：{e}"})
        stem, ext = os.path.splitext(safe)
        final = os.path.join(out_dir, safe)
        n = 1
        while os.path.exists(final):
            final = os.path.join(out_dir, f"{stem}-{n}{ext}")
            n += 1
        part = f"{final}.part"
        received = 0
        try:
            with open(part, "wb") as f:
                while received < length:
                    block = self.rfile.read(min(1024 * 1024, length - received))
                    if not block:
                        raise ConnectionError("客户端中断了上传")
                    f.write(block)
                    received += len(block)
            os.replace(part, final)
        except (ConnectionError, OSError) as e:
            try:
                if os.path.isfile(part):
                    os.remove(part)
            except OSError:
                pass
            self.close_connection = True
            code = 400 if isinstance(e, ConnectionError) else 500
            return self._send_json(code, {"error": f"导入接收失败：{e}"})
        return self._send_json(200, {
            "ok": True,
            "path": final,
            "name": os.path.basename(final),
            "bytes": received,
        })

    def _note_file_put(self, query: dict):
        """笔记附件上传：body 是文件裸字节，1MiB 块流式落盘到 notes/tmp 再交入库。
        必须自己处理 Content-Length 缺失/超限——keep-alive 下没读完的 body 会
        打乱下一个请求的解析，表现成偶发 400 或连接挂死。"""
        from . import notes as notes_mod
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length，无法接收文件"})
        if length > notes_mod.NOTE_FILE_MAX:
            self.close_connection = True   # 不读完就关连接，避免残留字节污染后续请求
            return self._send_json(413, {"error": "文件超过单附件上限 2GB"})
        import uuid
        tmp = os.path.join(notes_mod.tmp_dir(self.app.storage),
                           f"up-{uuid.uuid4().hex}.part")
        received = 0
        try:
            with open(tmp, "wb") as f:
                while received < length:
                    block = self.rfile.read(min(1024 * 1024, length - received))
                    if not block:
                        raise ConnectionError("客户端中断了上传")
                    f.write(block)
                    received += len(block)
        except (ConnectionError, OSError) as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            self.close_connection = True
            code = 400 if isinstance(e, ConnectionError) else 500
            return self._send_json(code, {"error": f"上传接收失败：{e}"})
        try:
            status, data = self.app.api.note_file_save(query, tmp)
        except ApiError as e:
            try:
                os.remove(tmp)
            except OSError:
                pass
            return self._send_json(e.status, {"error": e.message})
        except Exception:
            log.exception("附件入库失败")
            try:
                os.remove(tmp)
            except OSError:
                pass
            return self._send_json(500, {"error": "附件入库失败"})
        self._send_json(status, data)

    def _note_file(self, sha: str, query: dict):
        """笔记附件读取。Range/206 必须实现，否则 WebView2 的 <video> 拖进度条
        会发 Range 请求拿到 200 全量，表现成"一拖就从头下载"。
        内容寻址文件可以永久缓存（immutable + ETag=sha），别学剪贴板图的 no-store。"""
        from . import notes as notes_mod
        blob = self.app.storage.get_blob(sha)
        if not blob:
            return self._send_json(404, {"error": "附件不存在"})
        full = notes_mod.blob_abspath(self.app.storage, blob["rel_path"])
        if not full or not os.path.isfile(full):
            return self._send_json(404, {
                "error": "文件还没有下载到本机，请在附件卡片上点「拉取」",
                "download_state": blob["download_state"], "size": blob["size"]})
        size = os.path.getsize(full)

        if self.headers.get("If-None-Match") == f'"{sha}"':
            self.send_response(304)
            self.send_header("ETag", f'"{sha}"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        start, end, partial = 0, size - 1, False
        rng = re.match(r"bytes=(\d*)-(\d*)$", (self.headers.get("Range") or "").strip())
        if rng and size > 0:
            a, b = rng.group(1), rng.group(2)
            if a:
                start = int(a)
                if b:
                    end = min(int(b), size - 1)
            elif b:   # bytes=-N：最后 N 字节
                start = max(0, size - int(b))
            partial = True
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

        ctype = blob["mime"] or notes_mod.sniff_mime(b"", blob["ext"])
        name = os.path.basename(str((query.get("name") or [""])[0]))[:120]
        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(end - start + 1))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", f'"{sha}"')
        self.send_header("Cache-Control", "private, max-age=31536000, immutable")
        if (query.get("download") or [""])[0] in ("1", "true"):
            ascii_name = name.encode("ascii", "ignore").decode() or "file"
            self.send_header(
                "Content-Disposition",
                f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''"
                f"{quote(name)}")
        self.end_headers()
        try:
            with open(full, "rb") as f:
                f.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    block = f.read(min(1024 * 1024, remaining))
                    if not block:
                        break
                    self.wfile.write(block)
                    remaining -= len(block)
        except Exception as e:
            if self._is_client_abort(e):
                self._client_abort = True
                self.close_connection = True   # 播放器拿着够用的分片就走了，属正常
                return
            raise

    _VIDEO_MIME = {
        ".mp4": "video/mp4",
        ".m4v": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
        ".mkv": "video/x-matroska",
        ".avi": "video/x-msvideo",
        ".ts": "video/mp2t",
        ".flv": "video/x-flv",
        ".wmv": "video/x-ms-wmv",
        # 封面图预览复用同一路径流（Range 对图片无害）
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".png": "image/png",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
        # 音频（剪辑 BGM 预览）
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".wav": "audio/wav",
        ".aac": "audio/aac",
        ".flac": "audio/flac",
        ".opus": "audio/ogg",
        ".ogg": "audio/ogg",
        ".wma": "audio/x-ms-wma",
        # 文档（对比页预览：docx-preview 直接取 URL 渲染）
        ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        ".txt": "text/plain; charset=utf-8",
        ".md": "text/plain; charset=utf-8",
        ".csv": "text/plain; charset=utf-8",
        ".log": "text/plain; charset=utf-8",
        ".json": "application/json",
        ".xml": "text/xml; charset=utf-8",
    }

    def _video_file(self, query: dict):
        """按本地绝对路径流式返回视频/封面图（Range/206）。"""
        raw = str((query.get("path") or [""])[0] or "").strip().strip('"')
        if not raw:
            return self._send_json(400, {"error": "缺少 path"})
        full = os.path.abspath(os.path.expanduser(raw))
        if not os.path.isfile(full):
            return self._send_json(404, {"error": "文件不存在"})
        ext = os.path.splitext(full)[1].lower()
        if ext not in self._VIDEO_MIME:
            return self._send_json(400, {"error": f"不支持的视频格式：{ext or '无扩展名'}"})
        size = os.path.getsize(full)
        if size <= 0:
            return self._send_json(422, {"error": "视频文件为空"})

        start, end, partial = 0, size - 1, False
        range_hdr = (self.headers.get("Range") or "").strip()
        if range_hdr:
            rng = re.match(r"bytes=(\d*)-(\d*)$", range_hdr)
            if not rng:
                return self._send_json(400, {"error": "无效的 Range 请求"})
            a, b = rng.group(1), rng.group(2)
            try:
                if a:
                    start = int(a)
                    if b:
                        end = min(int(b), size - 1)
                elif b:
                    start = max(0, size - int(b))
            except ValueError:
                return self._send_json(400, {"error": "无效的 Range 请求"})
            partial = True
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

        self.send_response(206 if partial else 200)
        self.send_header("Content-Type", self._VIDEO_MIME[ext])
        self.send_header("Content-Length", str(end - start + 1))
        if partial:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Accept-Ranges", "bytes")
        # 本地路径会变（换文件/重命名），不要长缓存
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            with open(full, "rb") as f:
                f.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    block = f.read(min(1024 * 1024, remaining))
                    if not block:
                        break
                    self.wfile.write(block)
                    remaining -= len(block)
        except Exception as e:
            # 播放器拖进度/关预览会掐连接（WinError 10053 等）——预期行为
            if self._is_client_abort(e):
                self._client_abort = True
                self.close_connection = True
                return
            raise

    # ---------- 对比差异图 ----------

    def _compare_file(self, h: str, name: str):
        """对比差异图：hash 限 16 位十六进制、文件名白名单，无路径穿越面。"""
        compare_base = os.path.join(
            os.path.dirname(os.path.abspath(self.app.storage.path)), "tmp", "compare")
        full = os.path.abspath(os.path.join(compare_base, h, f"{name}.png"))
        if not full.startswith(os.path.abspath(compare_base) + os.sep):
            return self._send_html(404, "not found")
        if not os.path.isfile(full):
            return self._send_html(404, "not found")
        with open(full, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=86400")
        self.end_headers()
        self.wfile.write(data)

    # ---------- 对比差异图 ----------

    _UPLOAD_EXTS = {
        ".txt", ".md", ".log", ".json", ".xml", ".csv", ".yml", ".yaml", ".ini",
        ".html", ".css", ".js", ".py",
        ".docx", ".xlsx", ".pptx", ".pdf",
        ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp",
    }

    def _compare_upload(self, query: dict):
        """拖放上传：WebView2 的 drop 事件拿不到文件路径，前端把文件字节
        流上来，落盘到数据目录换回路径供对比使用。"""
        import uuid as _uuid
        name = os.path.basename(str((query.get("name") or [""])[0]).replace("\\", "/")).strip()
        ext = os.path.splitext(name)[1].lower()
        if ext not in self._UPLOAD_EXTS:
            return self._send_json(400, {"error": f"不支持的文件类型：{ext or '（无扩展名）'}"})
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0:
            self.close_connection = True
            return self._send_json(411, {"error": "缺少 Content-Length"})
        if length > 200 * 1024 * 1024:
            self.close_connection = True
            return self._send_json(413, {"error": "文件超过 200MB"})
        data_dir = os.path.dirname(os.path.abspath(self.app.storage.path))
        updir = os.path.join(data_dir, "tmp", "compare", "uploads")
        os.makedirs(updir, exist_ok=True)
        final = os.path.join(updir, f"{_uuid.uuid4().hex[:12]}-{name}")
        received = 0
        try:
            with open(final, "wb") as f:
                while received < length:
                    block = self.rfile.read(min(1024 * 1024, length - received))
                    if not block:
                        raise ConnectionError("客户端中断了上传")
                    f.write(block)
                    received += len(block)
        except (ConnectionError, OSError) as e:
            self.close_connection = True
            try:
                os.remove(final)
            except OSError:
                pass
            return self._send_json(400, {"error": f"上传接收失败：{e}"})
        self._send_json(200, {"ok": True, "path": final, "name": name})

    # ---------- 头像 ----------

    def _profile_avatar(self):
        path = self.app.api.avatar_file_path()
        profile = self.app.storage.get_setting("profile", {}) or {}
        if not profile.get("avatar") or not os.path.isfile(path):
            return self._send_html(404, "no avatar")
        with open(path, "rb") as f:
            data = f.read()
        ctype = "image/png"
        if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            ctype = "image/webp"
        elif data[:3] == b"\xff\xd8\xff":
            ctype = "image/jpeg"
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            ctype = "image/gif"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=60")
        self.end_headers()
        self.wfile.write(data)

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
        if ext == ".html":
            # 页面入口绝不缓存：发版后 WebView2/浏览器必须拿到新 HTML，
            # 否则会引用旧的 hash 资源，用户看到的就是"改了没生效"
            self.send_header("Cache-Control", "no-store")
        else:
            # 带 hash 的构建产物可长期缓存；未带 hash 的其它静态文件每次校验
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
