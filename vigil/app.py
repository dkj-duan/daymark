"""HTTP 服务：静态资源、API 分发、访问密码会话、状态徽章。"""
import ipaddress
import json
import logging
import re
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__
from .api import Api, ApiError
from .web_pages import (  # noqa: F401  历史导入路径仍从 vigil.app 可用
    BADGE_TEXT,
    CONTENT_TYPES,
    STATIC_DIR,
    badge_svg,
    clipboard_page_html,
    ip_quick_page_html,
    preview_page_html,
    quick_page_html,
    todo_quick_page_html,
    ssh_quick_page_html,
    search_quick_page_html,)
from .web_streams import FileStreamsMixin


log = logging.getLogger("vigil.web")

# 对比缓存文件路由：diff.png / p1-a.png / p12-b.png 这类名字（含连字符）
COMPARE_FILE_RE = re.compile(r"^/api/compare/file/([0-9a-f]{16})/([A-Za-z0-9_-]+)\.png$")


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


class Handler(FileStreamsMixin, BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Daymark/1.0"
    SLOW_MS = 800          # 本地服务，慢请求本身就是异常信号
    # socket 超时：默认 None 时 self.rfile.read(length) 会对「只发一半
    # Content-Length 就停住」的连接永久阻塞，ThreadingHTTPServer 一线程一请求，
    # 停滞客户端会把线程挂死（lan_share 的 Handler 同款设了 600）。
    # 语义：超时只作用于阻塞的读/写调用本身，不掐处理耗时——长轮询是服务端
    # 处理完才写，写发生在调用瞬间；每 1MiB 一块的上传读也各有 300s 余量。
    timeout = 300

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

    @staticmethod
    def _host_name(header: str) -> str:
        """Host 头 → 主机名部分（去端口；IPv6 字面量去方括号）。"""
        h = str(header or "").strip().lower()
        if h.startswith("["):
            return h[1:h.index("]")] if "]" in h else h
        return h.rsplit(":", 1)[0] if h.count(":") == 1 else h

    def _host_allowed(self) -> bool:
        """Host 头是否指向本机。

        跨站判定靠「Origin/Referer 与 Host 是否一致」，而 DNS rebinding 下两者
        都是攻击者的域名、天然一致，拦不住。浏览器一定会带 Host，且页面只能让
        自己源里的主机名出现在 Host 里——所以把 Host 限定在「localhost / IP
        字面量 / 本机名」就能把 rebinding 的请求挡在入口（否则恶意网页可以
        POST /api/launcher/import 落一个 exe 再 POST /api/files/open 执行）。
        非浏览器客户端不带 Host 时放行：它们没有「源」，跨站判定本来就另有口径。
        局域网模式（--host）不受影响：IP 字面量、本机名与 <本机名>.local 都认。
        """
        raw = (self.headers.get("Host") or "").strip()
        if not raw:
            return True
        name = self._host_name(raw)
        if name == "localhost":
            return True
        try:
            ipaddress.ip_address(name)
            return True
        except ValueError:
            pass
        try:
            local = socket.gethostname().strip().lower()
        except OSError:
            return False
        short = local.split(".", 1)[0]
        return name in (local, short) or (name.endswith(".local") and name[:-6] == short)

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
            # 自由框选是长轮询（等用户拖完框）、一键装引擎 / 模型下载 /
            # 自更新下载本来就要跑几分钟——耗时都是设计内的，不刷慢日志
            # （错误码照常记录，不受这条白名单影响）
            slow_by_design = (
                self.path.startswith("/api/ocr/")
                or self.path.startswith("/api/ssh/output")
                # 系统信息卡要在远端 exec 一条采集命令，1 秒上下是常态
                or self.path.startswith("/api/ssh/info")
                # 去水印 POST 要先把几张图的 base64 JSON 解完才起后台 job，秒级是常态
                or self.path.startswith("/api/images/remove-watermark")
                # 更新检查要出网问更新服务器；数据目录体检要遍历整个数据目录
                or self.path.startswith("/api/update/check")
                or self.path.startswith("/api/data-dir/audit")
                or "/install" in self.path
                or "/download" in self.path
            )
            if code >= 400 or (ms >= self.SLOW_MS and not slow_by_design):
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
            # 全部请求（API / 页面 / 静态 / 字节流）先过 Host 白名单，详见 _host_allowed
            if not self._host_allowed():
                log.info("拒绝非本机 Host 的请求：%s %s Host=%s", method,
                         str(self.path or "")[:80], (self.headers.get("Host") or "")[:80])
                return self._send_json(403, {"error": "Host 不在允许名单内（疑似 DNS rebinding），已拒绝"})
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
            if path == "/ssh-quick":
                return self._send_html(200, ssh_quick_page_html())
            if path == "/ip-quick":
                return self._send_html(200, ip_quick_page_html())
            if path == "/search-quick":
                return self._send_html(200, search_quick_page_html())
            if path == "/preview":
                return self._send_html(200, preview_page_html())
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

    @staticmethod
    def _is_loopback(host: str) -> bool:
        host = str(host or "")
        return (host == "::1" or host.startswith("127.")
                or host.startswith("::ffff:127."))

    def _api(self, method: str, path: str, query: dict):
        # 密码库只允许本机访问：即使开了 --host 0.0.0.0 / 局域网访问，
        # 也不能让同网段的人读到已解锁会话里的秘密（主密码只保护解锁动作）。
        if path.startswith("/api/passwords"):
            client = self.client_address[0] if self.client_address else ""
            if not self._is_loopback(client):
                return self._send_json(403, {"error": "密码库只允许本机访问"})
        repo_eval = path.startswith("/api/trending/eval/")
        if repo_eval or path.startswith((
            "/api/trending/github/my-repos",
            "/api/trending/github/device-",
            "/api/trending/github/star",
            "/api/trending/github/fork",
            "/api/trending/github/watch",
        )):
            client = self.client_address[0] if self.client_address else ""
            host = (self.headers.get("Host") or "").lower()
            if not self._is_loopback(client) or not re.fullmatch(
                    r"(?:localhost|127(?:\.\d{1,3}){3}|\[::1\])(?::\d+)?", host):
                error = "项目评测仅支持本机访问" if repo_eval else "GitHub 授权与仓库管理只允许本机访问"
                return self._send_json(403, {"error": error})
            if method == "GET" and self._cross_site():
                return self._send_json(403, {"error": "跨站请求被拒绝"})
        if method != "GET" and self._cross_site():
            return self._send_json(403, {"error": "跨站请求被拒绝"})
        authed = (not self.app.auth_required()) or self.app.is_authed(self.headers)
        if path == "/api/session":
            return self._send_json(200, {"auth_required": self.app.auth_required(),
                                         "authed": authed, "version": __version__})
        is_renew_cb = method == "POST" and bool(re.fullmatch(r"/api/monitors/\d+/renew-callback", path))
        is_ssh_ipc = method == "POST" and path == "/api/ssh/external/enqueue"
        is_auto_webhook = method == "POST" and bool(re.fullmatch(r"/api/auto/webhook/[A-Za-z0-9_-]{12,80}", path))
        if is_ssh_ipc and not self._is_loopback(self.client_address[0] if self.client_address else ""):
            return self._send_json(403, {"error": "外部 SSH 交棒只允许本机回环访问"})
        if not authed and path != "/api/login" and not is_renew_cb and not is_ssh_ipc and not is_auto_webhook:
            return self._send_json(401, {"error": "需要登录"})
        m = re.fullmatch(r"/api/media-tasks/([a-f0-9]{32})/files/(\d{1,7})", path)
        if m and method == 'GET':
            return self._media_task_download(m.group(1), int(m.group(2)))
        m = re.fullmatch(r"/api/inbox/([a-f0-9]{32})/assets/([0-9]{1,7})/download", path)
        if m and method == 'GET':
            return self._inbox_asset_download(m.group(1), int(m.group(2)))
        m = re.match(r"^/api/clipboard/image/(\d+)\.png$", path)
        if m and method == "GET":
            variant = (query.get("size") or [""])[0]
            return self._clipboard_image(int(m.group(1)), variant)
        # 屏幕记忆帧 JPEG（内容不可变，允许缓存）
        m = re.match(r"^/api/memory/frame/(\d+)\.jpg$", path)
        if m and method == "GET":
            return self._memory_frame(int(m.group(1)))
        if path == "/api/profile/avatar.png" and method == "GET":
            return self._profile_avatar()
        # 倒数日封面（blob 内容寻址，URL 带 v=sha 片段 → 可按 sha 长缓存）
        m = re.match(r"^/api/countdowns/([\w\-]{8,64})/cover$", path)
        if m and method == "GET":
            return self._countdown_cover(m.group(1))
        m = re.match(r"^/api/notes/file/([0-9a-f]{64})$", path)
        if m and method == "GET":
            return self._note_file(m.group(1), query)
        if path == "/api/notes/file" and method == "PUT":
            return self._note_file_put(query)   # 裸字节流式分支，不走 _read_json
        m = re.match(r"^/api/notes/export/([0-9a-f]{32})/download$", path)
        if m and method == "GET":
            return self._note_export_download(m.group(1))
        if path == "/api/record/file" and method == "GET":
            return self._record_file(query)
        # 本地视频预览：按绝对路径流式返回（含 Range，WebView2 拖进度条需要）
        if path == "/api/videos/file" and method == "GET":
            return self._video_file(query)
        # 文件管理：任意文件流式预览（Range）+ PDF/电子书页渲染 + 视频抽帧缩略图
        if path == "/api/files/raw" and method == "GET":
            return self._files_raw(query)
        if path == "/api/files/thumb" and method == "GET":
            return self._files_thumb(query)
        if path == "/api/files/upload" and method == "POST":
            return self._files_upload(query)
        if path == "/api/files/pdf-page" and method == "GET":
            return self._files_pdf_page(query)
        if path == "/api/files/media-sheet" and method == "GET":
            return self._files_media_sheet(query)
        # 对比差异图 / PDF 页渲染图（compare 落盘缓存）
        m = COMPARE_FILE_RE.match(path)
        if m and method == "GET":
            return self._compare_file(m.group(1), m.group(2))
        # 拖放导入：WebView2 不暴露 file.path，整文件流到系统临时目录（不污染 videos/）
        if path == "/api/images/draft-upload" and method == "POST":
            return self._image_draft_upload(query)
        if path == "/api/images/draft-file" and method == "GET":
            return self._image_draft_file(query)
        if path == "/api/videos/frame-file" and method == "GET":
            return self._video_frame_file(query)
        if path == "/api/videos/import" and method == "POST":
            return self._video_import(query)
        # PDF 工具集专用拖放上传：支持单文件最大 500MB，落 tmp/pdf-results/uploads/
        if path == "/api/pdfs/upload" and method == "POST":
            return self._pdfs_upload(query)
        # 对比页拖放上传：把前端拿不到路径的文件落盘换回路径
        if path == "/api/compare/upload" and method == "POST":
            return self._compare_upload(query)
        # 启动器拖放：任意文件流式落到临时导入目录，换回可交给各工具读取的路径
        if path == "/api/launcher/import" and method == "POST":
            return self._launcher_import(query)
        # SSH 文件面板拖放：WebView2 不暴露 file.path，字节流到暂存目录换真实路径；
        # DELETE 用于暂存中途放弃时清掉半棵目录
        if path == "/api/ssh/sftp/stage" and method == "POST":
            return self._ssh_sftp_stage(query)
        if path == "/api/ssh/sftp/stage" and method == "DELETE":
            return self._ssh_sftp_stage_cleanup(query)
        # PDF 转 CAD：PDF 上传与 DXF 结果下载（裸字节流分支）
        if path == "/api/pdf2cad/upload" and method == "POST":
            return self._pdf2cad_upload(query)
        m = re.match(r"^/api/pdf2cad/file/([\w\-.]+)$", path)
        if m and method == "GET":
            return self._pdf2cad_file(m.group(1))
        # 文件上传到 OSS：裸字节流式落 tmp 后转后台任务（未配置 OSS 先拒）
        if path == "/api/upload/file" and method == "POST":
            return self._upload_file_put(query)
        # 网络抓包 CA 根证书文件下载（.pem / .cer）
        if path == "/api/proxy/cert/download" and method == "GET":
            return self._proxy_cert_download(query)
        try:
            body = self._read_json() if method in ("POST", "PUT", "DELETE") else {}
            if body is None:
                return self._send_json(400, {"error": "请求体不是合法 JSON"})
            if is_renew_cb and isinstance(body, dict):
                body["_auth_header"] = str(self.headers.get("Authorization") or "")
                body["_token_header"] = str(self.headers.get("X-Daymark-Token") or "")
            if is_ssh_ipc and isinstance(body, dict):
                body["_ipc_header"] = str(self.headers.get("X-Daymark-IPC") or "")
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
        # 本机自用，图片大小不设限；这里只防明显的失控请求（2GB 请求体
        # ≈ 1.5GB 原图 base64）。超限必须断链，否则残留体会被当成下一条
        # keep-alive 请求
        if length > 2_000_000_000:
            self.close_connection = True
            raise ApiError(413, "请求体太大（超过 2GB 上限）")
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None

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
        self.send_header("Cache-Control", "no-store")
        # 无缓存头时 WebView2 的磁盘缓存会留旧版页面（启发式），发版后
        # 小窗可能跑旧 JS——/preview 的「空格=关闭」旧代码就是这样复活的
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)
