"""桌面端运行基座：数据目录定位、单实例锁、端口挑选。无 GUI 依赖。"""
import logging
import os
import socket

from ..paths import app_dir

log = logging.getLogger("vigil.desktop")


# ---------- 数据目录与单实例 ----------

def app_base_dir() -> str:
    """应用基目录，用于定位旧版数据 `<基目录>/data/vigil.db`。

    打包态 = exe 所在目录；开发态 = 仓库根。走 `paths` 统一推算——本文件从
    `vigil/desktop_runtime.py` 搬进子包后深了一层，自己数 `__file__` 层数会
    算成 `vigil/`，让旧数据迁移静默不触发（2026-10 与托盘图标同批踩到）。
    """
    return app_dir()


def default_data_dir() -> str:
    """桌面模式数据目录：设置里更换过则读标记，否则 %APPDATA%/vigil，旧数据自动迁移。"""
    from ..storage import read_data_dir_marker
    custom = read_data_dir_marker()
    if custom:
        return custom
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    target = os.path.join(base, "vigil")
    legacy_db = os.path.join(app_base_dir(), "data", "vigil.db")
    target_db = os.path.join(target, "vigil.db")
    if os.path.isfile(legacy_db) and not os.path.isfile(target_db):
        os.makedirs(target, exist_ok=True)
        try:
            import shutil
            shutil.copy2(legacy_db, target_db)
            for ext in ("-wal", "-shm"):  # WAL 伴生文件一并带走
                src = legacy_db + ext
                if os.path.isfile(src):
                    shutil.copy2(src, target_db + ext)
            log.info("已迁移历史数据：%s -> %s", legacy_db, target_db)
        except OSError as e:
            log.warning("数据迁移失败（将使用新库）：%s", e)
    return target


class SingleInstance:
    """用数据目录下的锁文件保证只有一个桌面实例。"""

    def __init__(self, data_dir: str):
        self._path = os.path.join(data_dir, "desktop.lock")
        self._fh = None

    def acquire(self) -> bool:
        try:
            self._fh = open(self._path, "a+")
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.lockf(self._fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if self._fh:
                self._fh.close()
                self._fh = None
            return False

    def release(self):
        if self._fh:
            try:
                if os.name == "nt":
                    import msvcrt
                    self._fh.seek(0)
                    msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
                self._fh.close()
            except OSError:
                pass
            self._fh = None


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def can_bind(port: int, host: str = "127.0.0.1") -> bool:
    """能否在 host:port 上真正 bind。

    比 connect 探测可靠：Windows 排除端口段（Hyper-V/WSL）connect 连不上，
    但 bind 会抛 PermissionError [WinError 10013]；已被 listen 的端口则是 10048。
    """
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        excl = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if excl is not None:
            try:
                s.setsockopt(socket.SOL_SOCKET, excl, 1)
            except OSError:
                pass
        s.bind((host, int(port)))
        return True
    except OSError:
        return False
    finally:
        try:
            s.close()
        except OSError:
            pass


def free_port(preferred: int = 0) -> int:
    """优先复用上次使用的端口（重启后窗口 URL 不变），能真正 bind 才采用。"""
    if preferred and preferred > 0 and can_bind(preferred):
        return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _persist_port(port_file: str, port: int) -> None:
    try:
        with open(port_file, "w", encoding="utf-8") as f:
            f.write(str(port))
    except OSError:
        pass


# ---------- 主窗口默认尺寸（按屏幕工作区自适应） ----------

def fit_window(pref_w: int, pref_h: int, work_w: int, work_h: int,
               min_w: int = 1120, min_h: int = 720) -> tuple[int, int]:
    """把期望尺寸收进工作区（逻辑像素）：大屏用大窗、小屏等比缩、绝不超界。

    规则：min(期望, 工作区×比例)；不足下限时抬到下限，
    但下限本身也不超过工作区的 95%（超小屏宁可小也不裁切）。
    """
    w = min(pref_w, int(work_w * 0.92))
    h = min(pref_h, int(work_h * 0.94))
    if w < min_w:
        w = min(min_w, int(work_w * 0.95))
    if h < min_h:
        h = min(min_h, int(work_h * 0.95))
    return max(w, 640), max(h, 480)


def _system_dpi() -> int:
    """**当前**主屏 DPI（96=100%，120=125%…）。

    不能用 GetDpiForSystem——那是「登录时」DPI，运行中改缩放（100%→125%）
    不会更新，会把物理像素当逻辑算、窗口照样超界（2026-10 真实反馈）。
    优先 GetDpiForMonitor(主屏)，失败才逐级退系统 DPI / 96。
    """
    try:
        import ctypes

        class _Point(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        u32 = ctypes.windll.user32
        u32.MonitorFromPoint.restype = ctypes.c_void_p
        # (0,0) 点所在的监视器 = 主屏（虚拟桌面原点在主屏左上）
        mon = u32.MonitorFromPoint(_Point(0, 0), 2)  # MONITOR_DEFAULTTONEAREST
        dpi_x = ctypes.c_uint(0)
        dpi_y = ctypes.c_uint(0)
        hr = ctypes.windll.shcore.GetDpiForMonitor(
            ctypes.c_void_p(mon), 0,  # MDT_EFFECTIVE_DPI = 实时有效 DPI
            ctypes.byref(dpi_x), ctypes.byref(dpi_y))
        if hr == 0 and dpi_x.value:
            return int(dpi_x.value)
    except Exception as e:   # noqa: BLE001 - 老系统无 shcore 导出
        log.debug("shcore 取 DPI 失败（回落旧 API）：%s", e)
    try:
        import ctypes
        dpi = ctypes.windll.user32.GetDpiForSystem()
        if dpi and int(dpi) > 0:
            return int(dpi)
    except Exception as e:   # noqa: BLE001
        log.debug("GetDpiForSystem 失败（回落 GDI）：%s", e)
    try:
        import ctypes
        hdc = ctypes.windll.user32.GetDC(0)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
        ctypes.windll.user32.ReleaseDC(0, hdc)
        if dpi and int(dpi) > 0:
            return int(dpi)
    except Exception as e:   # noqa: BLE001
        log.debug("GDI 取 DPI 失败（用默认缩放）：%s", e)
    return 96


def _work_area_logical() -> tuple[int, int]:
    """主屏工作区（不含任务栏）的**逻辑**像素尺寸；失败返回 (0, 0)。

    本进程是 PerMonitor-V2 DPI aware：SPI_GETWORKAREA 返回物理像素，
    而 pywebview（WinForms）窗体尺寸单位是逻辑像素——按系统 DPI 换算。
    """
    try:
        import ctypes

        class _Rect(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        rc = _Rect()
        # SPI_GETWORKAREA = 0x0030：工作区矩形（排除任务栏/停靠条）
        ok = ctypes.windll.user32.SystemParametersInfoW(
            0x0030, 0, ctypes.byref(rc), 0)
        if not ok:
            return 0, 0
        phys_w = int(rc.right - rc.left)
        phys_h = int(rc.bottom - rc.top)
        dpi = _system_dpi()
        return int(phys_w * 96 / dpi), int(phys_h * 96 / dpi)
    except Exception:   # noqa: BLE001 - 非 Windows / API 失败
        return 0, 0


def pick_main_window_size(pref_w: int = 1600, pref_h: int = 1000) -> tuple[int, int]:
    """主窗默认尺寸：按当前屏工作区与 DPI 自适应；任何失败回落期望值。"""
    work_w, work_h = _work_area_logical()
    if work_w <= 0 or work_h <= 0:
        return pref_w, pref_h
    w, h = fit_window(pref_w, pref_h, work_w, work_h)
    log.info("主窗默认尺寸 %dx%d（工作区逻辑 %dx%d，DPI %d）",
             w, h, work_w, work_h, _system_dpi())
    return w, h
