"""剪贴板历史：后台监听 + 写回剪贴板（Windows，纯标准库 + 可选 Pillow）。

监听：daemon 线程轮询 GetClipboardSequenceNumber（0.5s，开销可忽略），
序号变化即按 文件 > 图片 > 文本 的优先级捕获（复制文件时资源管理器会同时
放入文字路径，靠优先级正确归为文件类；文件/视频只记路径，不复制内容）。
图片存 PNG 副本到数据目录 clipboard/ 下。

写回：文字 -> CF_UNICODETEXT；文件 -> CF_HDROP（DROPFILES 结构）；
图片 -> CF_DIB（PIL 现转）+ 注册格式 "PNG"（微信/QQ/Office 兼容）。

仅桌面模式启动监听；自身写入的剪贴板变化会被抑制，避免把刚复制的历史再记一遍。
"""
import hashlib
import json
import logging
import os
import threading
import time

log = logging.getLogger("vigil.clipboard")

CF_UNICODETEXT, CF_DIB, CF_DIBV5, CF_HDROP = 13, 8, 17, 15
GMEM_MOVEABLE = 0x0002
TEXT_MAX_CHARS = 100_000
FILES_MAX = 100

# 视频扩展名：文件选择里含视频时单独归类为 video（展示/筛选更直观）
VIDEO_EXTS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".wmv", ".flv",
              ".m4v", ".mpg", ".mpeg", ".ts", ".3gp", ".rmvb", ".rm"}


def classify_files(paths: list) -> str:
    """文件选择分类：全是图片 -> image；含视频扩展名 -> video；否则 files。

    图片文件不论多大都算 image（预览图是另一回事，生成失败也不改分类）；
    混合复制（图片+文档）仍归 files，避免一张卡片里语义打架。
    """
    exts = [os.path.splitext(str(p))[1].lower() for p in paths]
    if exts and all(e in _IMAGE_EXTS for e in exts):
        return "image"
    for e in exts:
        if e in VIDEO_EXTS:
            return "video"
    return "files"

_active_monitor = None
_active_lock = threading.Lock()


def data_dir_of(storage) -> str:
    """数据目录 = SQLite 库所在目录（桌面模式默认 %APPDATA%/vigil）。"""
    return os.path.dirname(os.path.abspath(storage.path))


def clipboard_file_abspath(storage, rel: str) -> str:
    """相对路径 -> 数据目录内绝对路径；越界（路径穿越）返回空串。"""
    rel = (rel or "").replace("\\", "/").lstrip("/")
    base = os.path.abspath(data_dir_of(storage))
    full = os.path.abspath(os.path.join(base, rel))
    return full if full.startswith(base + os.sep) else ""


def remove_clipboard_file(storage, rel: str):
    """删除数据目录下的剪贴板图片文件（带越界防护，静默容错）。"""
    full = clipboard_file_abspath(storage, rel)
    if full and os.path.isfile(full):
        try:
            os.remove(full)
        except OSError:
            log.warning("剪贴板图片删除失败：%s", rel)


def content_hash(kind: str, content: str) -> str:
    return hashlib.sha1(f"{kind}:{content}".encode("utf-8", "replace")).hexdigest()


# ---------- 读取（ctypes） ----------

def _win():
    """声明 64 位安全的函数签名（句柄超 32 位时默认 c_int 转换会截断）。"""
    import ctypes
    u = ctypes.windll.user32
    k = ctypes.windll.kernel32
    u.OpenClipboard.argtypes = [ctypes.c_void_p]
    u.CloseClipboard.restype = ctypes.c_int
    u.EmptyClipboard.restype = ctypes.c_int
    u.IsClipboardFormatAvailable.argtypes = [ctypes.c_uint]
    u.IsClipboardFormatAvailable.restype = ctypes.c_int
    u.GetClipboardSequenceNumber.restype = ctypes.c_uint
    u.GetClipboardData.argtypes = [ctypes.c_uint]
    u.GetClipboardData.restype = ctypes.c_void_p
    u.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    u.SetClipboardData.restype = ctypes.c_void_p
    k.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    k.GlobalAlloc.restype = ctypes.c_void_p
    k.GlobalLock.argtypes = [ctypes.c_void_p]
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalUnlock.argtypes = [ctypes.c_void_p]
    k.GlobalFree.argtypes = [ctypes.c_void_p]
    return u, k


def _user32():
    return _win()[0]


def _clipboard_seq() -> int:
    return int(_win()[0].GetClipboardSequenceNumber())


def _has_format(fmt: int) -> bool:
    return bool(_user32().IsClipboardFormatAvailable(fmt))


def _open_clipboard(retries: int = 10) -> bool:
    """打开剪贴板；被其他程序占用时重试。"""
    for _ in range(retries):
        if _win()[0].OpenClipboard(None):
            return True
        time.sleep(0.05)
    return False


def read_text() -> str:
    """CF_UNICODETEXT -> 字符串（读不到返回空串）。"""
    import ctypes
    u, k = _win()
    if not _open_clipboard():
        return ""
    try:
        h = u.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return ""
        p = k.GlobalLock(h)
        if not p:
            return ""
        try:
            return ctypes.wstring_at(p)
        finally:
            k.GlobalUnlock(h)
    finally:
        u.CloseClipboard()


def read_files() -> list:
    """CF_HDROP -> 路径列表（DragQueryFileW 直接消费剪贴板句柄，逐个取）。"""
    import ctypes
    u, _k = _win()
    shell32 = ctypes.windll.shell32
    shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, ctypes.c_uint,
                                       ctypes.c_wchar_p, ctypes.c_uint]
    shell32.DragQueryFileW.restype = ctypes.c_uint
    if not _open_clipboard():
        return []
    try:
        h = u.GetClipboardData(CF_HDROP)
        if not h:
            return []
        count = shell32.DragQueryFileW(h, 0xFFFFFFFF, None, 0)
        out = []
        for i in range(min(count, FILES_MAX)):
            n = shell32.DragQueryFileW(h, i, None, 0)
            buf = ctypes.create_unicode_buffer(n + 1)
            shell32.DragQueryFileW(h, i, buf, n + 1)
            if buf.value:
                out.append(buf.value)
        return out
    finally:
        u.CloseClipboard()


def _capture_image_png(data_dir: str):
    """DIB/PNG 剪贴板 -> 数据目录下 PNG 文件，返回 (相对路径, 字节数)；失败返回 None。"""
    try:
        from PIL import ImageGrab
    except ImportError:
        log.warning("未安装 Pillow，本次图片复制不入历史（文字/文件不受影响）")
        return None
    try:
        img = ImageGrab.grabclipboard()
        if img is None or isinstance(img, list):
            return None
        sub = os.path.join(data_dir, "clipboard")
        os.makedirs(sub, exist_ok=True)
        rel = "clipboard/clip_%d.png" % int(time.time() * 1000)
        full = os.path.join(data_dir, rel)
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGBA")
        img.save(full, format="PNG")
        return rel, os.path.getsize(full)
    except Exception:
        log.exception("剪贴板图片捕获失败")
        return None


def hdrop_bytes(paths: list) -> bytes:
    """路径列表 -> CF_HDROP 的 DROPFILES 结构字节串（双 \\0 结尾宽字符）。"""
    import struct
    # DROPFILES: pFiles(DWORD) + pt(LONG,LONG) + fNC(BOOL) + fWide(BOOL) = 20 字节
    header = struct.pack("IiiiI", 20, 0, 0, 0, 1)
    wide = "".join(p + "\x00" for p in paths) + "\x00"
    return header + wide.encode("utf-16-le")


_THUMB_MAX = 480                      # 预览图最长边（px）
_THUMB_SRC_MAX = 50 * 1024 * 1024     # 源图片超过 50MB 不生成预览（罕见）
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}


def _make_thumb(data_dir: str, src_path: str) -> str:
    """为图片文件生成小预览图（PNG，最长边 480px），返回数据目录内相对路径；
    失败返回空串。同名同改动时间的源文件复用同一张预览，避免磁盘无限涨。"""
    try:
        import hashlib
        st = os.stat(src_path)
        key = hashlib.sha1(
            f"{os.path.abspath(src_path).lower()}|{st.st_size}|{st.st_mtime_ns}".encode()
        ).hexdigest()[:16]
        sub = os.path.join(data_dir, "clipboard")
        os.makedirs(sub, exist_ok=True)
        rel = f"clipboard/thumb-{key}.png"
        full = os.path.join(data_dir, rel)
        if os.path.isfile(full):
            return rel
        preview_bytes = thumbnail_bytes(src_path, (_THUMB_MAX, _THUMB_MAX))
        with open(full, "wb") as f:
            f.write(preview_bytes)
        return rel
    except Exception:
        log.exception("剪贴板图片预览生成失败")
        return ""


def thumbnail_bytes(path, size=(360, 240)):
    """为小窗列表生成有界缩略图，避免下载剪贴板原图。"""
    import io
    from PIL import Image

    try:
        with Image.open(path) as image:
            image.thumbnail(size)
            stream = io.BytesIO()
            image.convert("RGBA" if "A" in image.getbands() or "transparency" in image.info
                          else "RGB").save(stream, "PNG")
            return stream.getvalue()
    except Image.DecompressionBombError as exc:
        raise ValueError("图片过大，无法生成缩略图") from exc


def dib_bytes_from_image(img) -> bytes:
    """PIL Image -> CF_DIB 字节串（40 字节 BITMAPINFOHEADER + 自下而上 BGR(A) 像素，行 4 字节对齐）。"""
    import struct
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA")
    w, h = img.size
    bpp = 4 if img.mode == "RGBA" else 3
    stride = (w * bpp + 3) // 4 * 4
    raw_mode = "BGRA" if bpp == 4 else "BGR"
    # Pillow 的原始编码器一次完成通道顺序、行对齐和 DIB 自下而上的行序。
    pixels = img.tobytes("raw", raw_mode, stride, -1)
    header = struct.pack("<IiiHHIIiiII", 40, w, h, 1, bpp * 8, 0, len(pixels), 0, 0, 0, 0)
    return header + pixels


def dib_bytes_from_png(png_path: str) -> bytes:
    """PNG -> CF_DIB 字节串。"""
    from PIL import Image
    with Image.open(png_path) as img:
        return dib_bytes_from_image(img)


# ---------- 写回 ----------

def _set_clip_data(user32, kernel32, ctypes, fmt, data: bytes) -> bool:
    h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h:
        return False
    p = kernel32.GlobalLock(h)
    if not p:
        kernel32.GlobalFree(h)
        return False
    ctypes.memmove(p, data, len(data))
    kernel32.GlobalUnlock(h)
    if not user32.SetClipboardData(fmt, h):
        kernel32.GlobalFree(h)
        return False
    return True


def _png_format_id() -> int:
    import ctypes
    return int(ctypes.windll.user32.RegisterClipboardFormatW("PNG"))


def _path_payload(item: dict):
    """条目是"文件型"（content 为 JSON 路径数组）就返回路径列表，否则 None。

    回写方式由载荷决定而不是由分类决定：图片文件现在归为 image，但粘贴时
    必须仍是 CF_HDROP 文件列表（拖给资源管理器/微信的是文件），不能退化成
    把预览位图贴上去。
    """
    try:
        paths = json.loads(item.get("content") or "")
    except ValueError:
        return None
    if isinstance(paths, list) and paths and all(str(p).strip() for p in paths):
        return [str(p) for p in paths]
    return None


def write_to_clipboard(item: dict, data_dir: str = None) -> bool:
    """把历史条目写回系统剪贴板。成功后抑制监听一次（避免把刚复制的内容再记一遍）。"""
    import ctypes
    u, k = _win()
    kind = item.get("kind")
    paths = _path_payload(item)

    if paths is not None:
        payload = hdrop_bytes(paths)
    elif kind == "text":
        payload = (item.get("content") or "").encode("utf-16-le") + b"\x00\x00"
    elif kind == "image":
        rel = item.get("file") or ""
        full = os.path.join(data_dir, rel) if data_dir else rel
        if not rel or not os.path.isfile(full):
            return False
        with open(full, "rb") as f:
            payload = f.read()
    else:
        return False

    mon = _active_monitor_ref()
    if mon:
        mon.suppress_next()

    if not _open_clipboard():
        # 剪贴板被别的进程占着，一次都没写：撤掉抑制，否则用户下一次真复制会被静默吞掉
        if mon:
            mon.cancel_suppress()
        return False
    try:
        u.EmptyClipboard()
        if paths is not None:
            ok = _set_clip_data(u, k, ctypes, CF_HDROP, payload)
        elif kind == "text":
            ok = _set_clip_data(u, k, ctypes, CF_UNICODETEXT, payload)
        else:
            ok = _set_clip_data(u, k, ctypes, _png_format_id(), payload)
            try:
                dib = dib_bytes_from_png(full)
                if dib and ok:
                    _set_clip_data(u, k, ctypes, CF_DIB, dib)
            except Exception:
                log.debug("CF_DIB 转换失败，仅 PNG 格式可用", exc_info=True)
        return ok
    finally:
        u.CloseClipboard()


def _active_monitor_ref():
    with _active_lock:
        return _active_monitor


def _put_formats(*pairs, required=None) -> bool:
    """清空剪贴板后依次写入 (格式, 字节) 组；至少一组写成功返回 True。

    指定 required 时以该格式写入为准。全失败时剪贴板是空的，调用方必须降级兜底，
    别让用户以为复制成功了。"""
    import ctypes
    u, k = _win()
    if not _open_clipboard():
        return False
    try:
        u.EmptyClipboard()
        written = set()
        for fmt, data in pairs:
            if _set_clip_data(u, k, ctypes, fmt, data):
                written.add(fmt)
        return required in written if required is not None else bool(written)
    finally:
        u.CloseClipboard()


def write_text(text: str) -> bool:
    """文字 -> 系统剪贴板（CF_UNICODETEXT）。原生直写、无子进程。

    新内容写入，不抑制监听——该进剪贴板历史（与历史回写 write_to_clipboard 不同）。"""
    if os.name != "nt" or not text:
        return False
    return _put_formats((CF_UNICODETEXT, text.encode("utf-16-le") + b"\x00\x00"))


def _win_secret_exclude_pairs() -> list:
    """Windows 剪贴板隐私标记：排除系统 Win+V 历史与云剪贴板同步。"""
    import ctypes
    import struct
    u = ctypes.windll.user32
    zero = struct.pack("<I", 0)
    pairs = []
    for name in (
        "ExcludeClipboardContentFromMonitorProcessing",
        "CanIncludeInClipboardHistory",
        "CanUploadToCloudClipboard",
    ):
        fmt = int(u.RegisterClipboardFormatW(name))
        if fmt:
            pairs.append((fmt, zero))
    return pairs


def write_secret_text(text: str) -> tuple[bool, int]:
    """敏感文本（密码/2FA）写入系统剪贴板：
    - 抑制本应用剪贴板历史监听（不落盘历史库）；
    - 附带 Windows 隐私格式标记（排除 Win+V 历史与云剪贴板）；
    - 返回 (ok, clipboard_seq)，用于定时清空时校验用户是否已复制其他内容。
    """
    if os.name != "nt" or not text:
        return False, 0
    mon = _active_monitor_ref()
    if mon:
        mon.suppress_next()
    pairs = [(CF_UNICODETEXT, text.encode("utf-16-le") + b"\x00\x00"),
             *_win_secret_exclude_pairs()]
    ok = _put_formats(*pairs, required=CF_UNICODETEXT)
    if not ok:
        if mon:
            mon.cancel_suppress()
        return False, 0
    return True, _clipboard_seq()


def clear_clipboard(expected_seq: int = 0) -> tuple[bool, bool]:
    """真正清空 Windows 系统剪贴板（EmptyClipboard），不依赖浏览器用户手势或窗口焦点。

    若传入 expected_seq > 0 且当前剪贴板序号已变化（说明用户已复制了别的内容），
    则跳过清空，避免误删用户新复制的内容。返回 (cleared, skipped)。
    """
    if os.name != "nt":
        return False, False
    if expected_seq and _clipboard_seq() != expected_seq:
        return False, True
    mon = _active_monitor_ref()
    if mon:
        mon.suppress_next()
    u, _k = _win()
    if not _open_clipboard():
        if mon:
            mon.cancel_suppress()
        return False, False
    try:
        if expected_seq and _clipboard_seq() != expected_seq:
            if mon:
                mon.cancel_suppress()
            return False, True
        ok = bool(u.EmptyClipboard())
        return ok, False
    finally:
        u.CloseClipboard()


def write_image(img, *, png=None) -> bool:
    """PIL Image -> 系统剪贴板（CF_DIB + 注册 "PNG" 双格式，微信/QQ/Office 兼容）。

    与历史回写 write_to_clipboard 共用 _set_clip_data 原语；不抑制监听（截图/OCR
    复制是新内容，该进历史）。刻意不起 PowerShell 子进程：截图确认卡 1s 就是它。"""
    if os.name != "nt":
        return False
    if png is None:
        import io
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        png = buf.getvalue()
    pairs = []
    try:
        dib = dib_bytes_from_image(img)
        if dib:
            pairs.append((CF_DIB, dib))
    except Exception:
        log.debug("CF_DIB 转换失败，仅 PNG 格式可用", exc_info=True)
    pairs.append((_png_format_id(), png))
    return _put_formats(*pairs)


# ---------- 监听线程 ----------

class ClipboardMonitor:
    """轮询剪贴板序号，变化时捕获入库。随 stop_event 优雅退出。"""

    POLL = 0.5
    PURGE_EVERY = 3600.0

    def __init__(self, storage, data_dir: str, stop_event: threading.Event):
        self.storage = storage
        self.data_dir = data_dir
        self.stop_event = stop_event
        self._suppress = threading.Event()
        self._last_seq = None
        self._next_purge = time.time() + self.PURGE_EVERY
        self._thread = None

    @staticmethod
    def active():
        with _active_lock:
            return _active_monitor

    def suppress_next(self):
        """抑制下一次变化（用于自身写回剪贴板后不重复入库）。"""
        self._suppress.set()

    def cancel_suppress(self):
        """写回没成功时撤销抑制，别把用户下一次真实复制吞掉。"""
        self._suppress.clear()

    def start(self):
        global _active_monitor
        if os.name != "nt":
            return False
        self._thread = threading.Thread(target=self._run, name="vigil-clipboard", daemon=True)
        self._thread.start()
        with _active_lock:
            _active_monitor = self
        return True

    def _run(self):
        self._last_seq = _clipboard_seq()
        log.info("剪贴板监听已启动（每 %.1f 秒轮询）", self.POLL)
        while not self.stop_event.wait(self.POLL):
            try:
                seq = _clipboard_seq()
                if seq == self._last_seq:
                    self._maybe_purge()
                    continue
                self._last_seq = seq
                if self._suppress.is_set():
                    self._suppress.clear()
                    continue  # 自身写回造成的变化
                if not self._enabled():
                    continue
                time.sleep(0.12)  # 等写入方把多个格式放完
                self._capture()
            except Exception:
                log.exception("剪贴板监听异常")

    def _enabled(self) -> bool:
        cfg = self.storage.get_setting("clipboard", {}) or {}
        return bool(cfg.get("enabled", True))

    def _capture(self):
        if _has_format(CF_HDROP):
            self._store_files()
            return
        if _has_format(CF_DIB) or _has_format(CF_DIBV5) or _has_format(_png_format_id()):
            if self._store_image():
                return
        if _has_format(CF_UNICODETEXT):
            self._store_text()

    def _store_text(self):
        text = read_text().strip("\r\n\x00 ")
        if not text:
            return
        text = text[:TEXT_MAX_CHARS]
        self.storage.add_clipboard_item(
            "text", text, size=len(text.encode("utf-8")),
            hash=content_hash("text", text))

    def _store_files(self):
        paths = read_files()
        if not paths:
            return
        total = 0
        thumb = ""
        for p in paths:
            try:
                if not os.path.isfile(p):
                    continue
                total += os.path.getsize(p)
                # 复制的是图片文件时顺手生成预览图：历史列表里能直接看到内容，
                # 不用再靠文件路径猜（thumb 记在 file 字段，随条目一起清理）
                if not thumb and os.path.splitext(p)[1].lower() in _IMAGE_EXTS \
                        and os.path.getsize(p) <= _THUMB_SRC_MAX:
                    thumb = _make_thumb(self.data_dir, p)
            except OSError:
                pass
        norm = json.dumps(paths, ensure_ascii=False)
        kind = classify_files(paths)
        self.storage.add_clipboard_item(
            kind, norm,
            file=thumb,
            text_preview="\n".join(os.path.basename(p) for p in paths)[:300],
            size=total, hash=content_hash(kind, norm.lower()))

    def _store_image(self) -> bool:
        got = _capture_image_png(self.data_dir)
        if not got:
            return False
        rel, size = got
        with open(os.path.join(self.data_dir, rel), "rb") as f:
            digest = hashlib.sha1(f.read()).hexdigest()
        self.storage.add_clipboard_item(
            "image", "", file=rel, text_preview="图片 %dx%d" % self._image_size(rel),
            size=size, hash=digest)
        return True

    def _image_size(self, rel):
        try:
            from PIL import Image
            with Image.open(os.path.join(self.data_dir, rel)) as im:
                return im.size
        except Exception:
            return (0, 0)

    def _maybe_purge(self):
        if time.time() < self._next_purge:
            return
        self._next_purge = time.time() + self.PURGE_EVERY
        cfg = self.storage.get_setting("clipboard", {}) or {}
        keep_days = int(cfg.get("keep_days", 7) or 7)
        before = int((time.time() - keep_days * 86400) * 1000)
        files = self.storage.purge_clipboard(before)
        # 孤儿 PNG：库里已无引用的文件一并清理
        referenced = set(self.storage.clipboard_files())
        sub = os.path.join(self.data_dir, "clipboard")
        try:
            for name in os.listdir(sub):
                rel = "clipboard/" + name
                if rel not in referenced:
                    files.append(rel)
        except OSError:
            pass
        for rel in files:
            full = clipboard_file_abspath(self.storage, rel)
            if full and os.path.isfile(full):
                try:
                    os.remove(full)
                except OSError:
                    pass
        if files:
            log.info("剪贴板历史已清理 %d 条（保留 %d 天）", len(files), keep_days)
