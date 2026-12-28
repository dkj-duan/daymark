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


def lan_ip() -> str:
    """尽力取局域网 IP：UDP connect 不发包，只为让内核选出口网卡。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
        finally:
            s.close()
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    try:
        return socket.gethostbyname(socket.gethostname())
    except OSError:
        return "127.0.0.1"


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
        except (BrokenPipeError, ConnectionResetError):
            pass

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
        # filename* 按 RFC 5987 编码，兼容中文
        from urllib.parse import quote
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(size))
        self.send_header("Content-Disposition",
                         f"attachment; filename*=UTF-8''{quote(name)}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            with open(path, "rb") as f:
                while True:
                    chunk = f.read(256 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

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
  --bg:#f2f3f7; --card:#ffffff; --line:#e8ecf4; --sub:#86909c; --txt:#1d2129;
  --txt2:#4e5969; --pri:#2563eb; --pri-weak:#eef4ff; --ok:#16a34a; --red:#e5484d;
  --brand:linear-gradient(135deg,#60a5fa,#7c5cfc);
}
@media (prefers-color-scheme: dark) {
  :root { --bg:#181818; --card:#1f1f1f; --line:#2e2e2e; --sub:#8a8a8a; --txt:#e8e8e8;
    --txt2:#b3b3b3; --pri:#3b82f6; --pri-weak:#1a2740; }
}
* { box-sizing:border-box; margin:0; -webkit-tap-highlight-color:transparent; }
body { background:var(--bg); color:var(--txt);
  font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",system-ui,sans-serif;
  min-height:100vh; padding:max(16px, env(safe-area-inset-top)) 16px 44px; }
/* ---- 头部：品牌块 + 标题 + 状态 ---- */
.head { display:flex; align-items:center; gap:12px; margin-bottom:4px; }
.brand { width:44px; height:44px; border-radius:13px; background:var(--brand);
  display:flex; align-items:center; justify-content:center;
  color:#fff; font-size:20px; font-weight:700;
  box-shadow:0 4px 14px rgba(96,165,250,.35); }
.head .t { flex:1; min-width:0; }
.head h1 { font-size:18px; font-weight:700; letter-spacing:-0.02em; }
.status { display:flex; align-items:center; gap:6px;
  font-size:12px; color:var(--sub); margin-top:2px; }
.status .dot { width:7px; height:7px; border-radius:50%; background:var(--ok);
  animation:breath 2s ease-in-out infinite; }
@keyframes breath {
  0%,100% { box-shadow:0 0 0 0 rgba(22,163,115,.4); }
  50% { box-shadow:0 0 0 4px rgba(22,163,115,.15); }
}
/* ---- 卡片 ---- */
.card { background:var(--card); border:1px solid var(--line); border-radius:16px;
  padding:14px; margin-top:14px; box-shadow:0 1px 2px rgba(16,24,40,.04); }
.card h2 { font-size:13px; font-weight:600; color:var(--txt2);
  display:flex; align-items:center; gap:8px; margin-bottom:12px; }
.card h2 .cnt { min-width:20px; height:18px; padding:0 6px; border-radius:999px;
  background:var(--pri-weak); color:var(--pri); font-size:11px;
  display:inline-flex; align-items:center; justify-content:center; }
/* ---- 上传热区 ---- */
#pick { display:block; width:100%; padding:24px 10px; border:1.5px dashed var(--line);
  border-radius:14px; text-align:center; color:var(--sub); font-size:14px;
  background:transparent; cursor:pointer; transition:border-color .15s, background .15s; }
#pick:active { border-color:var(--pri); color:var(--pri);
  background:rgba(37,99,235,.05); }
#pick .plus { display:inline-flex; align-items:center; justify-content:center;
  width:44px; height:44px; border-radius:14px; margin-bottom:8px;
  background:var(--pri-weak); color:var(--pri); font-size:24px; font-weight:600; }
#pick .hint2 { display:block; font-size:12px; opacity:.7; margin-top:3px; }
/* ---- 文件行 ---- */
.item { display:flex; align-items:center; gap:10px; padding:10px 2px;
  border-bottom:1px solid var(--line); }
.item:last-child { border-bottom:none; }
.item .tile { flex:none; width:36px; height:36px; border-radius:10px;
  display:flex; align-items:center; justify-content:center; font-size:18px;
  background:var(--pri-weak); }
.item .main { flex:1; min-width:0; }
.item .nm { font-size:13.5px; font-weight:600; overflow:hidden;
  text-overflow:ellipsis; white-space:nowrap; }
.item .sz { color:var(--sub); font-size:11.5px; margin-top:2px;
  font-variant-numeric:tabular-nums; overflow:hidden; text-overflow:ellipsis; }
.item .sz.err { color:var(--red); }
.bar { height:4px; border-radius:2px; background:var(--line);
  margin-top:6px; overflow:hidden; }
.bar i { display:block; height:100%; width:0; background:var(--pri);
  border-radius:2px; transition:width .2s; }
.done { color:var(--ok); font-size:12px; font-weight:600; flex:none; }
a.dl { flex:none; color:var(--pri); font-size:13px; font-weight:600;
  text-decoration:none; padding:6px 14px; border:1px solid var(--line);
  border-radius:999px; background:var(--card); }
a.dl:active { background:var(--pri-weak); }
.empty { color:var(--sub); font-size:13px; text-align:center; padding:16px 0; }
.foot { text-align:center; color:var(--sub); font-size:11.5px;
  margin-top:20px; opacity:.7; line-height:1.8; }
@media (prefers-color-scheme: dark) {
  .item .tile { background:rgba(255,255,255,.08); }
}
</style></head><body>
<div class="head">
  <div class="brand">日</div>
  <div class="t">
    <h1>手机传文件</h1>
    <div class="status"><span class="dot"></span>已连接 · 局域网直传 · 不经云端</div>
  </div>
</div>

<div class="card">
  <h2>发送到电脑</h2>
  <button id="pick" onclick="document.getElementById('f').click()">
    <span class="plus">＋</span><br>
    点这里选择文件
    <span class="hint2">可多选 · 直传电脑，不限大小</span>
  </button>
  <input id="f" type="file" multiple hidden>
  <div id="ups" style="margin-top:8px"></div>
</div>

<div class="card">
  <h2>快发文字 / 链接到电脑</h2>
  <textarea id="txt" rows="3" placeholder="粘贴链接、灵感、验证码或待办，一键直达电脑…" style="width:100%;box-sizing:border-box;border:1px solid var(--bd);border-radius:10px;padding:10px;background:var(--bg);color:var(--fg);font:inherit;resize:vertical"></textarea>
  <div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap">
    <button type="button" class="dl" style="border:none;cursor:pointer;flex:1" onclick="sendText('clipboard')">发到电脑剪贴板</button>
    <button type="button" class="dl" style="border:none;cursor:pointer;flex:1;opacity:.92" onclick="sendText('inbox')">存入收件箱</button>
    <button type="button" class="dl" style="border:none;cursor:pointer;flex:1;opacity:.85" onclick="sendText('todo')">新建待办</button>
  </div>
  <div id="txtmsg" class="sz" style="margin-top:6px"></div>
</div>

<div class="card">
  <h2>电脑最近剪贴板 <span class="cnt" id="clipcnt" hidden>0</span></h2>
  <div id="clips"><div class="empty">暂无可复制文本</div></div>
</div>

<div class="card">
  <h2>从电脑接收 <span class="cnt" id="dlcnt" hidden>0</span></h2>
  <div id="dls"><div class="empty">电脑端还没有共享文件</div></div>
</div>

<div class="foot">日迹 Daymark · 局域网伴侣<br>传输不经任何云端 · 关闭电脑端会话即失效</div>
<script>
function fmt(n){ if(n<1024)return n+' B'; if(n<1048576)return (n/1024).toFixed(1)+' KB';
  if(n<1073741824)return (n/1048576).toFixed(1)+' MB'; return (n/1073741824).toFixed(2)+' GB'; }
function tile(name){ var e=name.toLowerCase().replace(/^.*(?=\\.[^.]+$)/,'');
  if(['.png','.jpg','.jpeg','.webp','.gif','.bmp','.heic'].indexOf(e)>=0) return '🖼️';
  if(['.mp4','.mov','.m4v','.webm','.mkv','.avi'].indexOf(e)>=0) return '🎬';
  if(['.mp3','.wav','.m4a','.flac','.aac','.ogg'].indexOf(e)>=0) return '🎵';
  return '📄'; }
function sendText(target){
  var el=document.getElementById('txt'), msg=document.getElementById('txtmsg');
  var val=(el.value||'').trim();
  if(!val){ msg.textContent='请先输入文字或链接'; msg.className='sz err'; return; }
  msg.textContent='发送中…'; msg.className='sz';
  fetch('text',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({text:val,target:target})})
    .then(function(r){return r.json()}).then(function(d){
      if(d&&d.ok){ el.value=''; msg.textContent='✓ '+(d.message||'已送达电脑'); msg.className='sz done'; refreshClips(); }
      else{ msg.textContent=(d&&d.error)||'发送失败'; msg.className='sz err'; }
    }).catch(function(){ msg.textContent='网络错误'; msg.className='sz err'; });
}
function copyClip(text, btn){
  function done(){ var old=btn.textContent; btn.textContent='已复制'; setTimeout(function(){btn.textContent=old;},1400); }
  if(navigator.clipboard&&navigator.clipboard.writeText){ navigator.clipboard.writeText(text).then(done).catch(fallback); }
  else fallback();
  function fallback(){ var ta=document.createElement('textarea'); ta.value=text; document.body.appendChild(ta); ta.select();
    try{ document.execCommand('copy'); done(); }catch(e){} ta.remove(); }
}
function refreshClips(){
  fetch('clips').then(function(r){return r.json()}).then(function(d){
    var box=document.getElementById('clips'); box.innerHTML='';
    var cnt=document.getElementById('clipcnt');
    if(!d.items||!d.items.length){ if(cnt) cnt.hidden=true; box.innerHTML='<div class="empty">暂无可复制文本</div>'; return; }
    if(cnt){ cnt.textContent=d.items.length; cnt.hidden=false; }
    d.items.forEach(function(x){
      var row=document.createElement('div'); row.className='item';
      var main=document.createElement('div'); main.className='main';
      var nm=document.createElement('div'); nm.className='nm'; nm.textContent=x.preview||x.text;
      main.appendChild(nm);
      var btn=document.createElement('button'); btn.type='button'; btn.className='dl'; btn.style.border='none'; btn.style.cursor='pointer';
      btn.textContent='复制'; btn.onclick=function(){ copyClip(x.text, btn); };
      row.appendChild(main); row.appendChild(btn); box.appendChild(row);
    });
  }).catch(function(){});
}
var f=document.getElementById('f');
f.onchange=function(){ for (var i=0;i<f.files.length;i++) up(f.files[i]); f.value=''; };
function up(file){
  var row=document.createElement('div'); row.className='item';
  var t=document.createElement('span'); t.className='tile'; t.textContent=tile(file.name);
  var main=document.createElement('div'); main.className='main';
  var nm=document.createElement('div'); nm.className='nm'; nm.textContent=file.name;
  var sz=document.createElement('div'); sz.className='sz';
  sz.textContent=fmt(file.size)+' \u00b7 等待上传';
  main.appendChild(nm); main.appendChild(sz);
  var bar=document.createElement('div'); bar.className='bar'; bar.innerHTML='<i></i>';
  row.appendChild(t); row.appendChild(main); row.appendChild(bar);
  document.getElementById('ups').appendChild(row);
  var p=bar.querySelector('i');
  var xhr=new XMLHttpRequest(); xhr.open('POST','up');
  xhr.upload.onprogress=function(e){ if(e.lengthComputable){
    p.style.width=(e.loaded/e.total*100).toFixed(1)+'%';
    sz.textContent=fmt(e.loaded)+' / '+fmt(e.total); } };
  xhr.onload=function(){ bar.remove();
    var d=null; try{ d=JSON.parse(xhr.responseText); }catch(e){}
    if(xhr.status===200 && d && d.ok){
      sz.textContent=fmt(file.size)+' \u00b7 完成';
      var ok=document.createElement('span'); ok.className='done';
      ok.textContent='\u2713 已到达电脑'; row.appendChild(ok); refresh(); }
    else { var msg=(d&&d.error)?d.error:('失败(HTTP '+xhr.status+')');
      sz.textContent=msg; sz.title=msg; sz.className='sz err'; } };
  xhr.onerror=function(){ bar.remove();
    sz.textContent='网络错误'; sz.className='sz err'; };
  var fd=new FormData(); fd.append('file',file,file.name); xhr.send(fd);
}
function refresh(){
  fetch('list').then(function(r){return r.json()}).then(function(d){
    var box=document.getElementById('dls'); box.innerHTML='';
    var cnt=document.getElementById('dlcnt');
    if(!d.files||!d.files.length){
      if(cnt) cnt.hidden=true;
      box.innerHTML='<div class="empty">电脑端还没有共享文件</div>'; return; }
    if(cnt){ cnt.textContent=d.files.length; cnt.hidden=false; }
    d.files.forEach(function(x){
      var row=document.createElement('div'); row.className='item';
      var t=document.createElement('span'); t.className='tile'; t.textContent=tile(x.n);
      var main=document.createElement('div'); main.className='main';
      var nm=document.createElement('div'); nm.className='nm'; nm.textContent=x.n;
      var sz=document.createElement('div'); sz.className='sz'; sz.textContent=fmt(x.s);
      main.appendChild(nm); main.appendChild(sz);
      var a=document.createElement('a'); a.className='dl'; a.href='dl/'+x.i; a.textContent='下载';
      row.appendChild(t); row.appendChild(main); row.appendChild(a); box.appendChild(row);
    });
  }).catch(function(){});
}
refresh(); refreshClips(); setInterval(function(){ refresh(); refreshClips(); }, 5000);
</script>
</body></html>
"""


class LanShare:
    """一个「手机传文件 / 局域网伴侣」会话：启停服务、共享清单、收件目录与文本互传。"""

    def __init__(self, inbox_root: str, *, on_text=None, on_uploaded=None, get_clips=None):
        self.inbox_root = inbox_root            # 收件根目录（数据目录/mobile-inbox）
        self.token = ""
        self.port = 0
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

    def start(self, minutes: int = DEFAULT_SESSION_MIN) -> dict:
        with self._lock:
            if self._server is not None:
                return {"ok": True, "url": self.url(), "expires_at": self.expires_at}
            self.token = secrets.token_urlsafe(12)
            self.expires_at = time.time() + max(5, int(minutes)) * 60
            server = ThreadingHTTPServer(("0.0.0.0", 0), _Handler)
            server.daemon_threads = True
            server.share = self
            thread = threading.Thread(target=server.serve_forever,
                                      name="vigil-lan-share", daemon=True)
            thread.start()
            self._server = server
            self.port = server.server_address[1]
            return {"ok": True, "url": self.url(), "expires_at": self.expires_at}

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
        return f"http://{lan_ip()}:{self.port}/m/{self.token}/"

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
