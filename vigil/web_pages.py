"""小窗兜底页与状态徽章：构建产物缺失时的内联 HTML、SVG 徽章生成。

从 app.py 抽出，便于 HTTP 层只关心路由与流式 I/O。
"""
from __future__ import annotations

import html
import logging
import os

from .paths import static_dir

log = logging.getLogger("vigil.web")

STATIC_DIR = static_dir()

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
              "pending": ("INIT", "#2563eb"), "retrying": ("RETRY", "#d97706"),
              "stale": ("STALE", "#d97706")}

def quick_page_html() -> str:
    """全局热键速记页：优先后端构建产物 static/quick.html（Ant Design）。"""
    return _page_html("quick.html", _FALLBACK_QUICK_HTML)


def preview_page_html() -> str:
    """Quick Look 文件预览小窗：优先构建产物 static/preview.html。"""
    return _page_html("preview.html", _FALLBACK_PREVIEW_HTML)


def clipboard_page_html() -> str:
    """剪贴板历史小窗页：优先后端构建产物 static/clipboard.html（Ant Design）。"""
    return _page_html("clipboard.html", _FALLBACK_CLIPBOARD_HTML)


def ssh_quick_page_html() -> str:
    """SSH 快捷终端小窗页：优先后端构建产物 static/ssh-quick.html。"""
    return _page_html("ssh-quick.html", _FALLBACK_SSH_QUICK_HTML)


def todo_quick_page_html() -> str:
    """待办小窗页：优先后端构建产物 static/todo-quick.html（Ant Design）。"""
    return _page_html("todo-quick.html", _FALLBACK_TODO_QUICK_HTML)


def ip_quick_page_html() -> str:
    """IP 工具小窗页：优先读取构建产物 static/ip-quick.html。"""
    return _page_html("ip-quick.html", _FALLBACK_IP_QUICK_HTML)


def search_quick_page_html() -> str:
    """文件搜索小窗页：优先读取构建产物 static/search-quick.html。"""
    return _page_html("search-quick.html", _FALLBACK_SEARCH_QUICK_HTML)


def _page_html(name: str, fallback: str) -> str:
    """读构建产物页面 HTML，按 (mtime, size) 签名做进程内缓存。

    这些页面是热键小窗入口，呼出即读；文件本身是构建产物、进程内基本
    不变，每次读盘纯属浪费。签名变化（升级/重新构建）自动重读。缓存
    写入不做锁——最坏情况两个线程各读一次，结果一致，无害。"""
    path = os.path.join(STATIC_DIR, name)
    try:
        st = os.stat(path)
    except OSError:
        return fallback
    sig = (st.st_mtime_ns, st.st_size)
    cached = _PAGE_CACHE.get(name)
    if cached is not None and cached[0] == sig:
        return cached[1]
    try:
        with open(path, "r", encoding="utf-8") as f:
            html_text = f.read()
    except OSError:
        log.warning("读取 %s 失败，回退内联页", name)
        return fallback
    _PAGE_CACHE[name] = (sig, html_text)
    return html_text


_PAGE_CACHE: dict = {}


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

# 构建产物缺失时的极简兜底（正常运行读 static/ip-quick.html，不会走到这里）
_FALLBACK_IP_QUICK_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>日迹 · IP 工具</title>
<style>
html, body { height: 100%; margin: 0; background: #f6f7f9; color: #64748b;
  font: 13px/1.6 system-ui, "Microsoft YaHei", sans-serif; }
body { display: grid; place-items: center; }
</style></head><body><div>IP 工具小窗 · 前端尚未构建（npm run build）</div></body></html>"""

_FALLBACK_SEARCH_QUICK_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>日迹 · 文件搜索</title>
<style>
html, body { height: 100%; margin: 0; background: #f6f7f9; color: #64748b;
  font: 13px/1.6 system-ui, "Microsoft YaHei", sans-serif; }
body { display: grid; place-items: center; }
</style></head><body><div>文件搜索小窗 · 前端尚未构建（npm run build）</div></body></html>"""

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


_FALLBACK_SSH_QUICK_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>日迹 · SSH 终端</title><body style="font-family:system-ui;padding:24px">
SSH 快捷终端需要更新版本的构建产物（static/ssh-quick.html 缺失）。</body></html>"""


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


_FALLBACK_PREVIEW_HTML = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>日迹 · 预览</title>
<style>body{font-family:system-ui,sans-serif;background:#fff;color:#1d2129;
display:flex;align-items:center;justify-content:center;height:100vh;margin:0}
.p{color:#86909c;font-size:13px}</style></head>
<body><div class="p">预览组件未就绪（重新安装或重启应用）</div></body></html>"""
