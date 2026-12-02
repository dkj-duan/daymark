"""屏幕记忆 + 自动时间追踪（memory 域的采集侧）。

- 屏幕记忆：后台每 interval 秒静默截一帧，感知哈希（dhash）去重——画面没变
  不落盘；变化帧存 JPEG（数据目录 memory/frames/）+ 一行 screen_frames，
  RapidOCR 异步回填文字（引擎缺失时仍记录画面与前台应用/标题）。
- 时间追踪：采样前台窗口（进程 + 标题），相同则合并成一段 activity_events；
  空闲（无键鼠输入超时）或排除应用期间不计时。
- 隐私控制：设置里一键暂停、按进程名排除应用、保留期清理、页面一键清空；
  所有数据只落本机，不参与云同步。

线程模型：MemoryService 持三条 daemon 线程（capture / activity / ocr），
由 scheduler 启停；每轮都重读设置，改配置无需重启。
纯逻辑部分（ActivityTracker / 聚合 / dhash）不碰系统，可单测。
"""
from __future__ import annotations

import collections
import datetime
import io
import logging
import os
import threading
import time

from .storage.util import now_ms

log = logging.getLogger("vigil.memory")

DAY_MS = 86_400_000


def settings(storage) -> dict:
    """memory 域完整配置（DEFAULTS 兜底）。"""
    from .settings_contract import merge_defaults
    return merge_defaults("memory", storage.get_setting("memory"))


def day_of_ts(ts_ms: int) -> str:
    """Unix 毫秒 → 本地日期 YYYY-MM-DD。"""
    return datetime.datetime.fromtimestamp(ts_ms / 1000).strftime("%Y-%m-%d")


# ---------- 目录与文件 ----------

def data_dir_of(storage) -> str:
    """数据目录（库文件所在目录）；内存库回落 ~/.daymark。"""
    if str(storage.path).endswith(":memory:"):
        return os.path.join(os.path.expanduser("~"), ".daymark")
    return os.path.dirname(os.path.abspath(storage.path))


def memory_root(storage) -> str:
    return os.path.join(data_dir_of(storage), "memory")


def frames_root(storage) -> str:
    return os.path.join(memory_root(storage), "frames")


def frame_rel_path(ts_ms: int) -> str:
    """帧的库内相对路径（相对 memory/）：frames/YYYYMM/<ts>.jpg。"""
    return f"frames/{datetime.datetime.fromtimestamp(ts_ms / 1000):%Y%m}/{ts_ms}.jpg"


def frame_abspath(storage, fid: int) -> str | None:
    """帧行 id → JPEG 绝对路径；行没图 / 路径越界 / 文件缺失都返回 None。"""
    row = storage.get_screen_frame(fid)
    if not row or not row.get("file"):
        return None
    rel = str(row["file"]).replace("\\", "/")
    if ".." in rel.split("/"):
        return None
    root = os.path.normpath(memory_root(storage))
    full = os.path.normpath(os.path.join(root, *rel.split("/")))
    if not full.startswith(root + os.sep):
        return None
    return full if os.path.isfile(full) else None


def _safe_unlink(path: str):
    try:
        os.remove(path)
    except OSError:
        pass


def _remove_empty_dirs(root: str):
    """自底向上删空月份目录（frames/ 本身保留）。"""
    for dirpath, _dirnames, _files in os.walk(root, topdown=False):
        if dirpath == root:
            continue
        try:
            os.rmdir(dirpath)  # 非空会抛错，正好跳过
        except OSError:
            pass


# ---------- 前台窗口 / 空闲（ctypes，零第三方依赖） ----------

_win32_cache: tuple | None = None


def win32_available() -> bool:
    """采集依赖的前台/空闲 API 是否可用（api 状态页展示用）。"""
    return _win32() is not None


def _win32():
    """预绑定的 (user32, kernel32)；非 Windows 或加载失败返回 None。"""
    global _win32_cache
    if _win32_cache is not None:
        return _win32_cache or None
    if os.name != "nt":
        _win32_cache = (None, None)
        return None
    try:
        import ctypes
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        u32.GetForegroundWindow.restype = ctypes.c_void_p
        u32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
        u32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint)]
        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.QueryFullProcessImageNameW.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_uint32)]
        k32.QueryFullProcessImageNameW.restype = ctypes.c_uint32
        k32.GetTickCount.restype = ctypes.c_uint32
        u32.MonitorFromWindow.restype = ctypes.c_void_p
        u32.MonitorFromWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        u32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        u32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        u32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u32.GetWindowLongW.restype = ctypes.c_long
        u32.GetShellWindow.restype = ctypes.c_void_p
        _win32_cache = (u32, k32)
        return _win32_cache
    except Exception:
        log.warning("win32 API 加载失败，屏幕记忆与时间追踪不可用", exc_info=True)
        _win32_cache = (None, None)
        return None


_lastinput_cls = None
_winstructs_cache = None


def _last_input_info_cls():
    """GetLastInputInfo 的结构体，惰性构建（ctypes 仅 Windows 路径需要）。"""
    global _lastinput_cls
    if _lastinput_cls is None:
        import ctypes

        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

        _lastinput_cls = LASTINPUTINFO
    return _lastinput_cls


def _winstructs():
    """RECT / MONITORINFO，全屏判定用，惰性构建。"""
    global _winstructs_cache
    if _winstructs_cache is None:
        import ctypes

        class RECT(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("rcMonitor", RECT),
                        ("rcWork", RECT), ("dwFlags", ctypes.c_uint)]

        _winstructs_cache = (RECT, MONITORINFO)
    return _winstructs_cache


def rect_covers(win_rect: tuple, mon_rect: tuple) -> bool:
    """窗口矩形是否盖满整块显示器（全屏判定之一，纯函数可单测）。"""
    return (win_rect[0] <= mon_rect[0] and win_rect[1] <= mon_rect[1]
            and win_rect[2] >= mon_rect[2] and win_rect[3] >= mon_rect[3])


# 游戏平台安装目录特征：进程路径命中即按「游戏进程」对待。
# 只用于跳过该帧 OCR（误伤代价=少一帧文字），宁可保守也不维护 exe 白名单。
GAME_PATH_MARKERS = (
    "steamapps", "epic games", "wegame", "gog galaxy",
    "xbox games", "riot games", "battle.net",
)


def game_process(exe_path: str) -> bool:
    p = str(exe_path or "").replace("/", "\\").lower()
    return any(m in p for m in GAME_PATH_MARKERS)


def foreground_info() -> dict | None:
    """当前前台窗口 {process, title, pid, fullscreen, game}；非 Windows / 无前台返回 None。

    fullscreen：窗口盖满所在显示器且无标题栏（无边框全屏与独占全屏都算），
    排除桌面壳窗口与本应用自己——最大化窗口因任务栏占位/保留标题栏天然不会命中。
    game：进程可执行文件来自游戏平台目录。
    """
    pair = _win32()
    if not pair:
        return None
    u32, k32 = pair
    try:
        import ctypes
        hwnd = u32.GetForegroundWindow()
        if not hwnd:
            return None
        buf = ctypes.create_unicode_buffer(512)
        u32.GetWindowTextW(hwnd, buf, 512)
        title = " ".join(buf.value.split())[:300]
        pid = ctypes.c_uint(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        exe_path = ""
        h = k32.OpenProcess(0x1000, 0, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if h:
            try:
                size = ctypes.c_uint32(1024)
                path_buf = ctypes.create_unicode_buffer(1024)
                if k32.QueryFullProcessImageNameW(h, 0, path_buf, ctypes.byref(size)):
                    exe_path = path_buf.value
            finally:
                k32.CloseHandle(h)
        process = os.path.basename(exe_path).lower() if exe_path else ""
        fullscreen = False
        RECT, MONITORINFO = _winstructs()
        rect = RECT()
        mon = u32.MonitorFromWindow(hwnd, 1)  # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if mon and u32.GetWindowRect(hwnd, ctypes.byref(rect)) \
                and u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            m = mi.rcMonitor
            style = u32.GetWindowLongW(hwnd, -16)  # GWL_STYLE
            fullscreen = (
                pid.value != os.getpid()
                and hwnd != u32.GetShellWindow()
                and not (style & 0x00C00000)      # WS_CAPTION：最大化窗口保留标题栏
                and rect_covers((rect.left, rect.top, rect.right, rect.bottom),
                                (m.left, m.top, m.right, m.bottom))
            )
        return {"process": process, "title": title, "pid": pid.value, "hwnd": hwnd,
                "fullscreen": fullscreen, "game": game_process(exe_path)}
    except Exception:
        log.debug("读取前台窗口失败", exc_info=True)
        return None


def idle_seconds() -> float | None:
    """距最近一次键鼠输入的秒数；不可用时返回 None。"""
    pair = _win32()
    if not pair:
        return None
    u32, k32 = pair
    try:
        import ctypes
        cls = _last_input_info_cls()
        info = cls()
        info.cbSize = ctypes.sizeof(cls)
        if not u32.GetLastInputInfo(ctypes.byref(info)):
            return None
        return max(0.0, (k32.GetTickCount() - info.dwTime) / 1000.0)
    except Exception:
        log.debug("读取空闲时间失败", exc_info=True)
        return None


def app_excluded(process: str, cfg: dict) -> bool:
    """排除应用匹配：进程名子串、不区分大小写（如 1password、银行客户端）。"""
    p = str(process or "").lower()
    for pat in cfg.get("excluded_apps") or []:
        s = str(pat).strip().lower()
        if s and s in p:
            return True
    return False


# ---------- 感知哈希（dhash）与截帧 ----------

def dhash(img) -> int:
    """64 位差值哈希：9x8 灰度每行相邻像素比较。同步静态画面哈希稳定，
    鼠标光标 / 任务栏时钟这类小动作只会翻动个把比特。"""
    gray = img.convert("L").resize((9, 8))
    px = list(gray.getdata())
    bits = 0
    for r in range(8):
        row = r * 9
        for c in range(8):
            bits = (bits << 1) | (1 if px[row + c] > px[row + c + 1] else 0)
    return bits


def hamming_hex(a: str, b: str) -> int:
    try:
        return bin(int(a, 16) ^ int(b, 16)).count("1")
    except ValueError:
        return 64  # 坏值当成完全不同，宁可多存一帧


def capture_and_hash(max_width: int = 1680, jpeg_quality: int = 45, *, window: int | None = None) -> tuple:
    """截指定窗口或虚拟桌面，返回缩放后的 JPEG 和感知哈希。"""
    from PIL import ImageGrab
    options = {"window": window} if window else {"all_screens": True}
    with ImageGrab.grab(**options) as image, io.BytesIO() as buffer:
        ph = f"{dhash(image):016x}"
        with image.convert("RGB") as scaled:
            scaled.thumbnail((max_width, scaled.height))
            scaled.save(buffer, format="JPEG", quality=int(jpeg_quality))
        return buffer.getvalue(), ph


# ---------- 时间区间合并（纯逻辑，可单测） ----------

class ActivityTracker:
    """前台区间状态机：相同 (进程, 标题) 的连续采样合并为一段；
    切换 / 空闲 / 排除应用时关闭当前段并返回待落库区间。"""

    MIN_INTERVAL_MS = 1000  # 短于 1 秒的碎片不落库

    def __init__(self):
        self._cur: dict | None = None

    def observe(self, process: str, title: str, ts_ms: int) -> list[dict]:
        """一次前台采样：与当前段同键则延长，否则关闭旧段、开新段。"""
        if self._cur and self._cur["app"] == process and self._cur["title"] == title:
            self._cur["end_ts"] = ts_ms
            return []
        closed = self.close(ts_ms)
        self._cur = {"day": day_of_ts(ts_ms), "start_ts": ts_ms, "end_ts": ts_ms,
                     "app": process, "title": title}
        return closed

    def close(self, _ts_ms: int = 0) -> list[dict]:
        """关闭当前段（空闲 / 切走 / 停机时调用）。"""
        cur, self._cur = self._cur, None
        if not cur or cur["end_ts"] - cur["start_ts"] < self.MIN_INTERVAL_MS:
            return []
        cur["seconds"] = max(1, round((cur["end_ts"] - cur["start_ts"]) / 1000))
        return [cur]


def _hour_segments(start_ms: int, end_ms: int) -> list:
    """把区间按本地小时边界切片：[(hour, ms), ...]，供 24 小时分布图。"""
    out = []
    cur = start_ms
    while cur < end_ms:
        dt = datetime.datetime.fromtimestamp(cur / 1000)
        boundary = int((dt.replace(minute=0, second=0, microsecond=0)
                        + datetime.timedelta(hours=1)).timestamp() * 1000)
        seg_end = min(boundary, end_ms)
        out.append((dt.hour, seg_end - cur))
        cur = seg_end
    return out


def aggregate_activity(rows: list[dict]) -> dict:
    """一天的区间 → 汇总形状（总览 / 按应用 / 24 小时分布 / 前六应用逐小时）。"""
    total_ms = 0
    first_ts = last_ts = 0
    apps: dict = {}
    hourly = [0] * 24
    for r in rows or []:
        s, e = int(r["start_ts"]), int(r["end_ts"])
        ms = min(e - s, 12 * 3600 * 1000)  # 防御：异常长的区间按 12 小时封顶
        if ms <= 0:
            continue
        total_ms += ms
        first_ts = s if not first_ts else min(first_ts, s)
        last_ts = max(last_ts, e)
        name = (r["app"] or "").strip() or "（未知应用）"
        app = apps.setdefault(name, {"app": name, "ms": 0, "titles": {}})
        app["ms"] += ms
        title = (r["title"] or "").strip() or "（无标题）"
        app["titles"][title] = app["titles"].get(title, 0) + ms
        for hour, hms in _hour_segments(s, e):
            hourly[hour] += hms
    ranked = sorted(apps.values(), key=lambda a: -a["ms"])
    out_apps = []
    for a in ranked:
        titles = sorted(a["titles"].items(), key=lambda kv: -kv[1])[:6]
        out_apps.append({
            "app": a["app"], "ms": a["ms"],
            "pct": round(a["ms"] * 100 / total_ms, 1) if total_ms else 0,
            "titles": [{"title": t, "ms": m} for t, m in titles],
        })
    hourly_apps = {}
    for a in ranked[:6]:
        hourly_apps[a["app"]] = [0] * 24
    if hourly_apps:
        for r in rows or []:
            name = (r["app"] or "").strip() or "（未知应用）"
            if name not in hourly_apps:
                continue
            for hour, hms in _hour_segments(int(r["start_ts"]), int(r["end_ts"])):
                hourly_apps[name][hour] += hms
    return {"total_ms": total_ms, "first_ts": first_ts, "last_ts": last_ts,
            "segments": len(rows or []), "apps": out_apps,
            "hourly": hourly, "hourly_apps": hourly_apps}


# ---------- 采集服务 ----------

class MemoryService:
    """三条后台线程：capture（截屏+去重+落盘）、activity（前台区间）、ocr（回填文字）。"""

    POLL_SEC = 0.5
    ERROR_BACKOFF_SEC = 30.0
    OCR_QUEUE_MAX = 4   # OCR 跟不上时丢最旧的帧（画面仍保留，只是那帧没文字）
    OCR_IDLE_SECONDS = 5.0
    OCR_PROBE_SECONDS = 30.0

    def __init__(self, storage):
        self.storage = storage
        self._stop = threading.Event()
        self._threads: list = []
        self._ocr_cond = threading.Condition()
        self._ocr_queue = collections.deque(maxlen=self.OCR_QUEUE_MAX)
        self._last_phash = ""
        self._last_capture_at = 0.0
        self._last_activity_at = 0.0
        self._stats_lock = threading.Lock()
        self.stats = {"frames": 0, "ocr_done": 0, "events": 0, "last_frame_ts": 0}
        self._ocr_available: bool | None = None
        self._ocr_probe_after = 0.0
        self._backfill_before = None
        self._started = False

    # -- 生命周期 --

    def start(self):
        if self._started:
            return
        # 测试环境（tests/__init__ 会置位）：绝不在单测里真截屏 / 读前台窗口
        if os.environ.get("VIGIL_MEMORY_DISABLE") == "1":
            log.info("VIGIL_MEMORY_DISABLE=1，屏幕记忆采集线程未启动")
            return
        self._started = True
        cfg = settings(self.storage)
        for name, target in (
            ("vigil-memory-capture", self._capture_loop),
            ("vigil-memory-activity", self._activity_loop),
            ("vigil-memory-ocr", self._ocr_loop),
        ):
            t = threading.Thread(target=target, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        on = "屏幕记忆已开启（数据只存本机，可在设置或页面随时暂停）" \
            if cfg["screen_enabled"] or cfg["activity_enabled"] else "屏幕记忆未启用"
        log.info("%s", on)

    def stop(self):
        self._stop.set()
        with self._ocr_cond:
            self._ocr_cond.notify_all()

    def status(self) -> dict:
        cfg = settings(self.storage)
        with self._stats_lock:
            stats = dict(self.stats)
        return {
            "screen_running": bool(cfg["screen_enabled"] and not cfg["paused"]),
            "activity_running": bool(cfg["activity_enabled"] and not cfg["paused"]),
            "paused": bool(cfg["paused"]),
            "platform_ok": _win32() is not None,
            "interval_sec": cfg["interval_sec"],
            "stats": stats,
            "pending_ocr": len(self._ocr_queue),
        }

    def _bump(self, key: str, delta: int = 1, **fields):
        with self._stats_lock:
            self.stats[key] = self.stats.get(key, 0) + delta
            for k, v in fields.items():
                self.stats[k] = v

    # -- 截屏 --

    def _capture_loop(self):
        backoff_until = 0.0
        while not self._stop.is_set():
            try:
                now = time.time()
                if now < backoff_until:
                    self._stop.wait(1.0)
                    continue
                cfg = settings(self.storage)
                if not cfg["screen_enabled"] or cfg["paused"] or _win32() is None:
                    self._stop.wait(2.0)
                    continue
                interval = min(300.0, max(2.0, float(cfg["interval_sec"])))
                if now - self._last_capture_at >= interval:
                    self._last_capture_at = now
                    self._capture_once(cfg)
            except Exception:
                log.exception("屏幕记忆采集异常，退避 %.0f 秒", self.ERROR_BACKOFF_SEC)
                backoff_until = time.time() + self.ERROR_BACKOFF_SEC
            self._stop.wait(self.POLL_SEC)

    def _capture_once(self, cfg: dict):
        if cfg["idle_skip"]:
            idle = idle_seconds()
            if idle is not None and idle >= float(cfg["idle_timeout_sec"]):
                self._last_phash = ""  # 空闲回来第一帧必存（画面多半已大变）
                return
        info = foreground_info() or {}
        if app_excluded(info.get("process", ""), cfg):
            return
        window = None
        if cfg["capture_scope"] == "window":
            window = info.get("hwnd")
            if not window or not info.get("process"):
                return  # 无法确定窗口身份时跳过，窗口模式不得回退到全屏。
        jpeg, phash = capture_and_hash(int(cfg["max_width"]), int(cfg["jpeg_quality"]), window=window)
        if self._last_phash and hamming_hex(self._last_phash, phash) <= int(cfg["dedupe_threshold"]):
            return
        ts = now_ms()
        rel = frame_rel_path(ts)
        full = os.path.join(memory_root(self.storage), *rel.split("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        tmp = full + ".part"
        with open(tmp, "wb") as f:
            f.write(jpeg)
        os.replace(tmp, full)
        state = "pending" if cfg["ocr_enabled"] else "skip"
        if state == "pending" and cfg.get("ocr_game_skip", True) \
                and (info.get("fullscreen") or info.get("game")):
            # 全屏 / 游戏进程：画面照存、标题照搜，但跳过文字识别——
            # 游戏帧每帧都变，OCR 会变成持续多核推理，这是打游戏时最重的开销
            state = "game"
        fid = self.storage.add_screen_frame(
            ts, day_of_ts(ts), info.get("process", ""), info.get("title", ""),
            rel, phash, state)
        self._last_phash = phash
        self._bump("frames", last_frame_ts=ts)
        if state == "pending":
            with self._ocr_cond:
                self._ocr_queue.append((fid, full))
                self._ocr_cond.notify()

    # -- OCR --

    def _ocr_loop(self):
        while not self._stop.is_set():
            item = None
            with self._ocr_cond:
                self._ocr_cond.wait_for(
                    lambda: self._ocr_queue or self._stop.is_set(), self.OCR_IDLE_SECONDS)
                if self._stop.is_set():
                    return
                if self._ocr_queue:
                    item = self._ocr_queue.popleft()
            if item:
                fid, path = item
                self._ocr_frame(fid, path)
                continue
            # 队列空闲：低频回填历史帧（引擎装好前的 off / 失败 error / 遗留 pending），
            # 把 memory_fts 里的"哑帧"补成可搜的全文
            self._backfill_pass()

    def _ocr_engine_ready(self) -> bool:
        if self._ocr_available:
            return True
        now = time.monotonic()
        if now < self._ocr_probe_after:
            return False
        from .tools import ocr_tools
        self._ocr_probe_after = now + self.OCR_PROBE_SECONDS
        try:
            available = ocr_tools.rapid_ocr_available()
        except (ImportError, OSError):
            log.warning("屏幕记忆 OCR 引擎探测失败，稍后重试", exc_info=True)
            available = False
        if not available and self._ocr_available is None:
            log.info("RapidOCR 未安装：屏幕记忆只记录画面与窗口标题")
        self._ocr_available = available
        return available

    def _backfill_pass(self, batch: int = 16):
        """一轮回填：新帧永远优先（此处只在实时队列为空时被调）。
        游标越过坏图，避免最新几张坏图长期阻挡旧帧。"""
        cfg = settings(self.storage)
        if cfg["paused"] or not cfg["ocr_enabled"] or not self._ocr_engine_ready():
            return
        try:
            rows = self.storage.ocr_backlog_ids(batch, before_id=self._backfill_before)
        except Exception:
            log.exception("OCR 回填取帧失败")
            return
        if not rows:
            self._backfill_before = None
            return
        for row in rows:
            with self._ocr_cond:
                if self._stop.is_set() or self._ocr_queue:
                    return
            cfg = settings(self.storage)
            if cfg["paused"] or not cfg["ocr_enabled"]:
                return
            fid = int(row["id"])
            self._backfill_before = fid
            full = frame_abspath(self.storage, fid)
            if full:
                self._ocr_frame(fid, full)
            self._stop.wait(0.25)

    def _ocr_allowed(self) -> bool:
        if self._stop.is_set():
            return False
        cfg = settings(self.storage)
        return cfg["ocr_enabled"] and not cfg["paused"]

    def _ocr_frame(self, fid: int, path: str) -> str | None:
        """识别一帧并回填。暂停时保留原状态，启用后可以继续回填。"""
        from .tools import ocr_tools
        if not self._ocr_allowed():
            return None
        if not os.path.isfile(path):
            self.storage.update_frame_ocr(fid, "", 0, "error")
            return "error"
        if not self._ocr_engine_ready():
            self.storage.update_frame_ocr(fid, "", 0, "off")
            return "off"
        t0 = time.perf_counter()
        try:
            with open(path, "rb") as f:
                data = f.read()
            text = ocr_tools.rapid_ocr_text(data)
        except Exception:
            log.exception("帧 OCR 失败（id=%s）", fid)
            if self._ocr_allowed():
                self.storage.update_frame_ocr(fid, "", 0, "error")
                return "error"
            return None
        with self.storage.transaction():
            # 推理期间可能切换隐私设置，写入前与设置更新用同一把数据库锁。
            if not self._ocr_allowed():
                return None
            self.storage.update_frame_ocr(
                fid, text, int((time.perf_counter() - t0) * 1000), "done")
        self._bump("ocr_done")
        return "done"

    # -- 时间追踪 --

    def _activity_loop(self):
        tracker = ActivityTracker()
        backoff_until = 0.0
        while not self._stop.is_set():
            try:
                now = time.time()
                if now < backoff_until:
                    self._stop.wait(1.0)
                    continue
                cfg = settings(self.storage)
                if not cfg["activity_enabled"] or cfg["paused"] or _win32() is None:
                    self._flush_tracker(tracker)
                    self._stop.wait(2.0)
                    continue
                interval = min(300.0, max(2.0, float(cfg["activity_interval_sec"])))
                if now - self._last_activity_at >= interval:
                    self._last_activity_at = now
                    self._activity_sample(tracker, cfg)
            except Exception:
                log.exception("时间追踪采样异常，退避 %.0f 秒", self.ERROR_BACKOFF_SEC)
                backoff_until = time.time() + self.ERROR_BACKOFF_SEC
                self._flush_tracker(tracker)
            self._stop.wait(self.POLL_SEC)

    def _activity_sample(self, tracker: ActivityTracker, cfg: dict):
        ts = now_ms()
        info = foreground_info()
        idle = idle_seconds()
        paused = (cfg["idle_skip"] and idle is not None
                  and idle >= float(cfg["idle_timeout_sec"]))
        if paused or not info or app_excluded(info.get("process", ""), cfg):
            events = tracker.close(ts)
        else:
            events = tracker.observe(info["process"], info["title"], ts)
        if events:
            self.storage.add_activity_events(events)
            self._bump("events", delta=len(events))

    def _flush_tracker(self, tracker: ActivityTracker):
        events = tracker.close(now_ms())
        if events:
            self.storage.add_activity_events(events)
            self._bump("events", delta=len(events))


# ---------- 保留期清理（scheduler 每小时调用） ----------

def cleanup(storage) -> dict:
    """按保留期清图片 / 清行 / 清活动区间，顺带回收孤儿 JPEG。"""
    cfg = settings(storage)
    now = now_ms()
    out = {"images": 0, "frames": 0, "activity": 0, "orphans": 0}
    root = memory_root(storage)
    if not os.path.isdir(root):
        return out

    # 1) 图片保留期外：行保留、图片释放
    freed = storage.clear_frame_images(now - int(cfg["image_keep_days"]) * DAY_MS)
    for rel in freed:
        _safe_unlink(os.path.join(root, *rel.replace("\\", "/").split("/")))
    out["images"] = len(freed)

    # 2) 文本保留期外：整行删除（FTS 由触发器联动）
    n, files = storage.delete_frames(now - int(cfg["text_keep_days"]) * DAY_MS)
    for rel in files:
        _safe_unlink(os.path.join(root, *rel.replace("\\", "/").split("/")))
    out["frames"] = n

    # 3) 孤儿文件：写盘后进程崩了没插上行——不在引用集合且超过一天的直接回收
    try:
        referenced = set(storage.frame_files())
        froot = frames_root(storage)
        for dirpath, _dirs, names in os.walk(froot):
            for name in names:
                full = os.path.join(dirpath, name)
                rel = os.path.relpath(full, root).replace("\\", "/")
                if rel in referenced:
                    continue
                try:
                    if time.time() - os.path.getmtime(full) > 86400:
                        _safe_unlink(full)
                        out["orphans"] += 1
                except OSError:
                    pass
        _remove_empty_dirs(froot)
    except OSError:
        log.debug("帧目录清理失败", exc_info=True)

    # 4) 活动区间保留期
    out["activity"] = storage.prune_activity(
        day_of_ts(now - int(cfg["activity_keep_days"]) * DAY_MS))
    return out


def clear_all(storage, scope: str) -> dict:
    """隐私清空（页面按钮）：scope = frames / activity / all。"""
    root = memory_root(storage)
    out = {"frames": 0, "images": 0, "activity": 0}
    if scope in ("frames", "all"):
        n, files = storage.delete_frames(None)
        for rel in files:
            _safe_unlink(os.path.join(root, *rel.replace("\\", "/").split("/")))
        if scope == "all" and os.path.isdir(frames_root(storage)):
            _remove_empty_dirs(frames_root(storage))
        out["frames"] = n
        out["images"] = len(files)
    if scope in ("activity", "all"):
        out["activity"] = storage.clear_activity()
    return out
