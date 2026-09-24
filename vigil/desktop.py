"""桌面模式：原生窗口 + 托盘常驻 + 全局热键。

与 CLI 模式（vigil.py）共用同一套 storage/scheduler/notifier 装配，
区别在于：
- 数据目录默认 %APPDATA%/vigil（首次启动自动迁移旧位置的 data/vigil.db）；
- 端口自动挑选空闲端口；
- 关闭窗口 = 隐藏到托盘，监控继续；托盘菜单"退出"才真正停止；
- 三个功能小窗各绑一个全局热键（速记 Ctrl+Alt+D / 剪贴板 V / 待办 T）；
- pywebview / pystray / keyboard 缺任一时自动降级为 CLI 行为（开浏览器）。
"""
import logging
import os
import socket
import sys
import threading

log = logging.getLogger("vigil.desktop")


# ---------- 数据目录与单实例 ----------

def app_base_dir() -> str:
    """exe / 脚本所在目录（用于定位旧版数据）。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.argv[0]))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_data_dir() -> str:
    """桌面模式数据目录：设置里更换过则读标记，否则 %APPDATA%/vigil，旧数据自动迁移。"""
    from .storage import read_data_dir_marker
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


def _file_dialog_kind(wv, folder: bool = False):
    """pywebview 对话框常量：优先新 API FileDialog.*，回退旧 OPEN_DIALOG/FOLDER_DIALOG。"""
    fd = getattr(wv, "FileDialog", None)
    if folder:
        if fd is not None and hasattr(fd, "FOLDER"):
            return fd.FOLDER
        return getattr(wv, "FOLDER_DIALOG", 2)
    if fd is not None and hasattr(fd, "OPEN"):
        return fd.OPEN
    return getattr(wv, "OPEN_DIALOG", 10)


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


# ---------- 托盘图标 ----------

def _daymark_icon_path():
    """定位日迹应用图标（开发目录 / 打包目录 / static 兜底）。"""
    names = ("daymark-icon.png", "vigil.ico")
    roots = []
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.argv[0]))
        meipass = getattr(sys, "_MEIPASS", exe_dir)
        roots += [
            os.path.join(exe_dir, "assets"),
            os.path.join(meipass, "assets"),
            os.path.join(exe_dir, "vigil", "static"),
            os.path.join(meipass, "vigil", "static"),
        ]
    here = os.path.dirname(os.path.abspath(__file__))
    roots += [
        os.path.join(os.path.dirname(here), "assets"),
        os.path.join(here, "static"),
    ]
    for root in roots:
        for name in names:
            path = os.path.join(root, name)
            if os.path.isfile(path):
                return path
    return None


def tray_icon_image():
    """托盘图标：使用日迹 AI 应用图标（去水印版）。"""
    try:
        from PIL import Image
    except ImportError:
        return None
    path = _daymark_icon_path()
    if not path:
        return None
    try:
        im = Image.open(path).convert("RGBA")
        return im.resize((64, 64), Image.LANCZOS)
    except OSError:
        return None


def _handle_to_int(handle):
    """pythonnet 的 IntPtr 不能直接 int()，要走 ToInt64/ToInt32。"""
    try:
        return int(handle)
    except (TypeError, ValueError):
        pass
    for name in ("ToInt64", "ToInt32"):
        conv = getattr(handle, name, None)
        if callable(conv):
            try:
                return int(conv())
            except Exception:
                continue
    return None


def _center_xy(width: int, height: int):
    """主窗口在鼠标所在显示器工作区居中的左上角坐标；失败返回 (None, None)。

    pywebview 不传 x/y 时 Windows 会用级联默认位置，启动看起来“没居中”；
    这里在 create_window 前算好坐标，与小窗 _force_topmost 的居中口径一致。
    """
    if os.name != "nt":
        return None, None
    import ctypes

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("rcMonitor", RECT),
                    ("rcWork", RECT), ("dwFlags", ctypes.c_uint)]

    try:
        u32 = ctypes.windll.user32
        # 句柄型返回值显式声明 c_void_p，避免 ctypes 按 c_int 截断
        u32.MonitorFromPoint.restype = ctypes.c_void_p
        pt = POINT()
        u32.GetCursorPos(ctypes.byref(pt))
        mon = u32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not u32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(mi)):
            return None, None
        work = mi.rcWork
        x = work.left + ((work.right - work.left) - width) // 2
        y = work.top + ((work.bottom - work.top) - height) // 2
        return x, y
    except Exception:
        log.debug("计算主窗口居中坐标失败", exc_info=True)
        return None, None


def window_hwnd(win):
    """取 pywebview 窗口的 Win32 句柄；取不到返回 None。

    pythonnet 未必把 WinForms 的 Control.Handle 暴露成属性（这版只有
    get_Handle() 访问器），两种形态都要试，否则恒为 None，所有 Win32
    分支都会形同虚设。
    """
    if win is None:
        return None
    native = getattr(win, "native", None)
    if native is None:
        return None
    handle = getattr(native, "Handle", None)
    if handle is None:
        getter = getattr(native, "get_Handle", None)
        if callable(getter):
            try:
                handle = getter()
            except Exception:
                handle = None
    if not handle:
        return None
    return _handle_to_int(handle)


_FOCUS_INPUT_JS = (
    "(function(){var d=document;"
    "var e=d.querySelector('textarea')"
    "||d.querySelector('input[type=\"text\"],input[type=\"search\"],input:not([type])');"
    "if(e&&e.focus&&e!==d.activeElement){try{e.focus();}catch(x){}}})()"
)


def _focus_page_input(win):
    """把小窗页面的 DOM 焦点钉到主输入框；失败只记日志。

    页面自己也监听 window focus 来聚焦，但 WebView2 隐藏/复用后浏览器控件
    有时拿不回键盘焦点（DOM 的 focus 事件根本不来），打字就"掉进虚空"。
    element.focus() 会把键盘焦点拉回 WebView，是第二道保险；只聚焦不改内容。
    """
    try:
        win.evaluate_js(_FOCUS_INPUT_JS)
    except Exception:
        log.debug("小窗输入框聚焦失败", exc_info=True)


def _foreground_hwnd():
    """当前前台窗口句柄；非 Windows / 失败返回 None。"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        u32 = ctypes.windll.user32
        u32.GetForegroundWindow.restype = ctypes.c_void_p
        raw = u32.GetForegroundWindow()
        return int(raw) if raw else None
    except Exception:
        log.debug("读取前台窗口句柄失败", exc_info=True)
        return None


def _send_ctrl_v(u32=None, sleep=None) -> bool:
    """向前台窗口发一次 Ctrl+V；u32/sleep 可注入假件单测。"""
    import time as _time
    if u32 is None:
        if os.name != "nt":
            return False
        import ctypes
        u32 = ctypes.windll.user32
    sleep = sleep or _time.sleep
    VK_CONTROL, VK_V, KEYUP = 0x11, 0x56, 0x0002
    try:
        u32.keybd_event(VK_CONTROL, 0, 0, 0)
        u32.keybd_event(VK_V, 0, 0, 0)
        u32.keybd_event(VK_V, 0, KEYUP, 0)
        u32.keybd_event(VK_CONTROL, 0, KEYUP, 0)
        return True
    except Exception:
        log.debug("发送 Ctrl+V 失败", exc_info=True)
        return False


def _restore_focus_and_paste(hwnd, *, steal=None, send=None, sleep=None) -> bool:
    """把焦点还给呼出小窗前的窗口，再发一次 Ctrl+V。

    剪贴板历史的主路径是：点条目 → 写回系统剪贴板 → 关窗 → 粘回原输入处。
    没有这一步用户还要自己按一次 Ctrl+V，省不掉那次操作。抢前台失败时
    绝不能盲发按键——会把内容粘进错误的窗口。
    """
    import time as _time
    if os.name != "nt" or not hwnd:
        return False
    steal = steal or _steal_foreground
    send = send or _send_ctrl_v
    sleep = sleep or _time.sleep
    try:
        if not steal(hwnd):
            log.debug("自动粘贴跳过：焦点交不回 hwnd=%s", hwnd)
            return False
        # hide 之后窗口系统要一拍才把键盘焦点真正交出去，立刻发键会丢进虚空
        sleep(0.05)
        ok = bool(send())
        if ok:
            log.debug("已自动粘贴回 hwnd=%s", hwnd)
        return ok
    except Exception:
        log.debug("自动粘贴失败", exc_info=True)
        return False


def _steal_foreground(raw, u32=None, k32=None, sleep=None, attempts=6):
    """把窗口抢到前台并拿到键盘焦点，返回是否确认抢到（u32/k32 可注入假件单测）。

    SetForegroundWindow 受前台锁限制，静默失败是常态——窗口弹出来了，但
    打字还落在原来的程序上。逐轮组合三种手段，并读回 GetForegroundWindow 校验：
    - AttachThreadInput 借前台线程的输入队列后 SetForegroundWindow（常规绕锁）；
    - 前两轮不动键盘，之后每轮先模拟一次 Alt 敲击（让本线程拿到"最近输入"
      资格，对全屏程序/游戏在前台时尤其有效）；
    - 一轮内仍不成用 SwitchToThisWindow 兜底（未公开 API，Win10/11 一直有效）。
    校验加重试是因为热键按下瞬间用户往往还压着修饰键，前台切换会被输入系统
    压住一小会儿——"一次不成"是常态而不是意外。
    """
    import ctypes
    import time as _time
    if u32 is None:
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        # 句柄型返回值显式声明 c_void_p，否则 ctypes 按 c_int 截断
        u32.GetForegroundWindow.restype = ctypes.c_void_p
    sleep = sleep or _time.sleep
    hwnd = ctypes.c_void_p(raw)

    for i in range(max(1, attempts)):
        fg = u32.GetForegroundWindow()
        if fg == raw:
            return True
        fg_tid = u32.GetWindowThreadProcessId(ctypes.c_void_p(fg), None) if fg else 0
        cur_tid = k32.GetCurrentThreadId()
        attached = bool(fg_tid and fg_tid != cur_tid
                        and u32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            if i >= 2:
                u32.keybd_event(0x12, 0, 0, 0)       # VK_MENU 按下
                u32.keybd_event(0x12, 0, 0x0002, 0)  # KEYEVENTF_KEYUP 抬起
            u32.SetForegroundWindow(hwnd)
            u32.BringWindowToTop(hwnd)
        finally:
            if attached:
                u32.AttachThreadInput(cur_tid, fg_tid, False)
        if u32.GetForegroundWindow() == raw:
            return True
        u32.SwitchToThisWindow(hwnd, True)
        if u32.GetForegroundWindow() == raw:
            return True
        if i + 1 < attempts:
            sleep(0.03)
    return False


def _force_topmost(win_target):
    """热键呼出的小窗：屏幕居中 + 置顶 + 抢到前台键盘焦点。

    做三件事（缺一不可）：
    - 居中：pywebview 的 CenterScreen 只在主屏生效，这里按「鼠标所在
      显示器的工作区」显式居中，多显示器下窗口出现在正在用的屏幕上；
    - 置顶：pywebview 的 on_top 在窗口 show/hide 往返后可能失效，每次
      都用 SetWindowPos(HWND_TOPMOST) 再压一次；
    - 激活：呼出时焦点通常在别的应用，交给 _steal_foreground 抢前台键盘
      焦点（前台锁下 SetForegroundWindow 静默失败是常态，它带校验与重试），
      再由 _focus_page_input 把 DOM 焦点钉到输入框——这样输入框不用鼠标
      点击就能直接打字。
    """
    import ctypes
    import time as _time

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class POINT(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("rcMonitor", RECT),
                    ("rcWork", RECT), ("dwFlags", ctypes.c_uint)]

    def _poll():
        u32 = ctypes.windll.user32
        # 句柄型返回值必须显式声明 c_void_p，否则 ctypes 按 c_int 截断，
        # 副屏（句柄常落在 32 位以上）上就会拿到错的 HMONITOR / HWND
        u32.MonitorFromPoint.restype = ctypes.c_void_p
        for _ in range(60):  # 最多等 3 秒句柄就绪
            raw = window_hwnd(win_target)
            if not raw:
                _time.sleep(0.05)
                continue
            hwnd = ctypes.c_void_p(raw)
            rect = RECT()
            if not u32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return
            pt = POINT()
            u32.GetCursorPos(ctypes.byref(pt))
            mon = u32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if not u32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(mi)):
                return
            w, h = rect.right - rect.left, rect.bottom - rect.top
            x = mi.rcWork.left + ((mi.rcWork.right - mi.rcWork.left) - w) // 2
            y = mi.rcWork.top + ((mi.rcWork.bottom - mi.rcWork.top) - h) // 2
            # NOSIZE|SHOWWINDOW —— 不能带 SWP_NOMOVE，否则算好的居中坐标会被
            # Windows 忽略，双屏下小窗永远停在创建时那块屏；也不要 NOACTIVATE：
            # 热键小窗就是要抢激活，显示时顺手激活比事后补更可靠
            u32.SetWindowPos(hwnd, ctypes.c_void_p(-1), x, y, 0, 0,
                             0x0001 | 0x0040)
            # 前台锁下 SetForegroundWindow 静默失败是常态（窗口弹出来了、打字还
            # 落在别的程序上），必须校验重试，见 _steal_foreground
            if not _steal_foreground(raw):
                log.debug("小窗未抢到前台焦点（前台可能被高权限/全屏程序锁住）")
            _focus_page_input(win_target)  # DOM 焦点再钉一次输入框
            return

    threading.Thread(target=_poll, name="vigil-popup-summon", daemon=True).start()


class WebviewFeaturePopup:
    """三功能共用的热键小窗：按 HotkeyFeature 打开对应页面。

    关闭走"隐藏复用"而不是销毁：pywebview 的 destroy 会连 WebView2 控制器
    一起拆掉，下次呼出要全额重建（进程 + 渲染 + 首帧），那才是小窗慢的根源。
    隐藏后 HIDE_TTL 秒内再按热键几乎零等待；超时才真销毁，避免三个窗口
    长期占着内存。复用时必须给页面派发 vigil-reshow，让它自己刷新数据。
    """

    HIDE_TTL = 600.0

    def __init__(self, base_url, feature, js_api_factory, force_topmost):
        self._url = base_url.rstrip("/") + feature.path
        self._feature = feature
        self._js_api_factory = js_api_factory
        self._force_topmost = force_topmost
        self._win = None
        self._lock = threading.Lock()
        self._idle = None
        self._force_close = False
        # 剪贴板小窗：呼出前记下用户所在窗口；点条目复制后关窗时粘回去
        self._prev_hwnd = None
        self._pending_paste = False

    @property
    def key(self):
        return self._feature.key

    @property
    def label(self):
        return self._feature.label

    def mark_copied(self):
        """前端点条目写回剪贴板成功后打标；仅剪贴板小窗关窗时自动粘贴。"""
        if self._feature.key == "clipboard":
            self._pending_paste = True

    def show(self):
        import webview as wv
        feat = self._feature
        # 抢前台之前记下"用户刚才在哪个窗口"——关窗粘贴要还回去
        cur_fg = _foreground_hwnd()
        own = window_hwnd(self._win) if self._win is not None else None
        with self._lock:
            if cur_fg and cur_fg != own:
                self._prev_hwnd = cur_fg
            # 每次呼出是新一轮，上次的复制标记不能带过来（Esc 关窗不该粘贴）
            self._pending_paste = False
            if self._win is not None:
                win = self._win
                self._cancel_idle_locked()
                try:  # 已打开/藏着：ShowWindow 由 _force_topmost 兜底，跨线程更可靠
                    win.show()
                except Exception:
                    pass
                self._force_topmost(win)
                self._notify_reshow(win)
                return
            windows_registry = self._js_api_factory.feature_windows
            self._force_close = False   # 新建的窗口要重新拦截 X（上一次的销毁标记不能带过来）
            win = wv.create_window(
                feat.title, self._url, width=feat.width, height=feat.height,
                resizable=feat.resizable, on_top=True,
                js_api=self._js_api_factory())
            self._win = win

            # 闭包必须捕获这一个窗口：热键连按时旧窗的 closed 若读 self._win，
            # 会把刚建好的新窗引用抹掉，导致后续 show/destroy 找不到它
            def _closed():
                wins = windows_registry.get(feat.key, [])
                if win in wins:
                    wins.remove(win)
                if self._win is win:
                    self._win = None
            win.events.closed += _closed

            def _closing(_event=None):
                # 点标题栏 X 与前端 close_* 走同一条路：隐藏而不是销毁。
                # 程序化销毁（退出、_close_feature）会先置 _force_close 放行。
                if self._force_close:
                    return None
                self.hide()
                return False
            win.events.closing += _closing

            windows_registry.setdefault(feat.key, []).append(win)
            self._force_topmost(win)

    def hide(self) -> bool:
        """隐藏当前窗口并起超时销毁；没有窗口可隐藏时返回 False。

        剪贴板小窗若刚复制过，隐藏成功后在后台线程把焦点还给原窗口并
        发一次 Ctrl+V，省掉用户再按一次粘贴。
        """
        with self._lock:
            win = self._win
            if win is None:
                return False
            do_paste = bool(self._pending_paste) and self._feature.key == "clipboard"
            prev = self._prev_hwnd
            self._pending_paste = False
            try:
                win.hide()
            except Exception:
                log.exception("隐藏 %s 小窗失败", self.key)
                return False
            self._arm_idle_locked(win)
        if do_paste:
            threading.Thread(
                target=_restore_focus_and_paste, args=(prev,),
                name="vigil-clipboard-paste", daemon=True).start()
        return True

    def destroy(self):
        """真正销毁（退出或超时回收时用）。"""
        with self._lock:
            win = self._win
            self._force_close = True
            self._pending_paste = False
            self._cancel_idle_locked()
        if win is None:
            return
        try:
            win.destroy()
        except Exception:
            log.exception("销毁 %s 小窗失败", self.key)

    def _arm_idle_locked(self, win):
        self._cancel_idle_locked()
        timer = threading.Timer(self.HIDE_TTL, self._reclaim, (win,))
        timer.daemon = True
        self._idle = timer
        timer.start()

    def _cancel_idle_locked(self):
        if self._idle is not None:
            self._idle.cancel()
            self._idle = None

    def _reclaim(self, win):
        with self._lock:
            if self._win is not win or self._idle is None:
                return          # 期间又被呼出了，不回收
            self._idle = None
        self.destroy()

    @staticmethod
    def _notify_reshow(win):
        try:
            win.evaluate_js(
                "window.dispatchEvent(new Event('vigil-reshow'))")
        except Exception:
            log.debug("小窗 vigil-reshow 派发失败", exc_info=True)


class MainPanelPopup:
    """热键呼出主面板。

    热键回调跑在 RegisterHotKey 的消息线程上，pywebview 的 win.show()
    在非主线程经常无效——这里用 Win32 ShowWindow/SetForegroundWindow 直接唤回。
    """

    def __init__(self, win_holder, force_topmost, url=""):
        self._win_holder = win_holder
        self._force_topmost = force_topmost
        self._url = url or ""
        self.key = "main"
        self.label = "主面板"

    @staticmethod
    def _win32_show(win_target, hwnd: int) -> bool:
        """跨线程把窗口显示到前台。返回是否成功操作了句柄。"""
        import ctypes
        u32 = ctypes.windll.user32
        SW_SHOW = 5

        class _PT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        class _RC(ctypes.Structure):
            _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                        ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

        class WINDOWPLACEMENT(ctypes.Structure):
            _fields_ = [("length", ctypes.c_uint), ("flags", ctypes.c_uint),
                        ("showCmd", ctypes.c_uint),
                        ("ptMinPosition", _PT), ("ptMaxPosition", _PT),
                        ("rcNormalPosition", _RC)]

        try:
            if u32.IsIconic(hwnd):
                # 不能跨线程 ShowWindow(SW_RESTORE)：窗框恢复了，但 WebView2
                # 在最小化期间暂停合成出帧，不会自行恢复，内容区就是一片白
                # （实测 RedrawWindow 无效，只有真实 resize 能唤醒）。走
                # restore()/maximize() 把 WindowState 改动经 Invoke 丢回 UI
                # 线程执行，等价于点任务栏恢复，WebView2 正常出帧。
                wp = WINDOWPLACEMENT()
                wp.length = ctypes.sizeof(WINDOWPLACEMENT)
                to_maximized = bool(u32.GetWindowPlacement(hwnd, ctypes.byref(wp))) \
                    and bool(wp.flags & 0x2)  # WPF_RESTORETOMAXIMIZED：最小化前是最大化
                win_target.restore()
                if to_maximized:
                    win_target.maximize()
            else:
                u32.ShowWindow(hwnd, SW_SHOW)
            # HWND_NOTOPMOST：把窗口提到普通窗口最前，同时清掉可能残留的置顶样式
            # —— 主面板不该永久浮在所有软件上面，只有小窗才需要真置顶
            u32.SetWindowPos(
                hwnd, ctypes.c_void_p(-2), 0, 0, 0, 0,
                0x0001 | 0x0002 | 0x0010 | 0x0040,  # NOSIZE|NOMOVE|NOACTIVATE|SHOWWINDOW
            )
            # 抢前台 + 键盘焦点：前台锁下一次 SetForegroundWindow 经常静默失败
            # （表现为主面板弹出来了、打字还落在别的程序），校验重试见 _steal_foreground
            if not _steal_foreground(hwnd):
                log.debug("主面板未抢到前台焦点（前台可能被高权限/全屏程序锁住）")
            return True
        except Exception:
            log.exception("Win32 唤起主面板失败 hwnd=%s", hwnd)
            return False

    @staticmethod
    def _is_visible(hwnd) -> bool:
        """窗口可见且非最小化；最小化仍算「没显示」，要走恢复。"""
        if not hwnd:
            return False
        try:
            import ctypes
            u32 = ctypes.windll.user32
            return bool(u32.IsWindowVisible(hwnd)) and not bool(u32.IsIconic(hwnd))
        except Exception:
            return False

    def _hide_if_shown(self, win, hwnd) -> bool:
        """已显示则隐藏，返回是否执行了隐藏。热键线程里优先走 Win32。"""
        if not self._is_visible(hwnd):
            return False
        try:
            import ctypes
            ctypes.windll.user32.ShowWindow(hwnd, 0)  # SW_HIDE
            return True
        except Exception:
            log.exception("Win32 隐藏主面板失败，回退 pywebview")
        try:
            win.hide()
            return True
        except Exception:
            log.exception("隐藏主面板失败")
            return False

    def show(self):
        win = (self._win_holder or {}).get("win")
        log.info("热键触发：呼出主面板 win=%s", "ok" if win else "None")
        if win is None:
            if self._url:
                try:
                    import webbrowser
                    webbrowser.open(self._url)
                    log.info("主面板窗口未创建，已打开浏览器 %s", self._url)
                except Exception:
                    log.exception("打开主面板 URL 失败")
            else:
                log.warning("主面板窗口尚未创建")
            return
        hwnd = window_hwnd(win)
        log.info("主面板原生句柄 hwnd=%s", hwnd)
        # 主面板热键是「显示/隐藏」开关；命令面板复用本类，不做开关
        if self.key == "main" and self._hide_if_shown(win, hwnd):
            log.info("主面板已显示 → 隐藏")
            return
        # 1) 优先 Win32（热键线程可靠）；_win32_show 内部已提前台并抢焦点，
        #    不再走 _force_topmost —— 那是给小窗用的（居中 + 真置顶）
        if hwnd and self._win32_show(win, hwnd):
            return
        # 2) 回退 pywebview API
        try:
            if hasattr(win, "restore"):
                win.restore()
            win.show()
            if hasattr(win, "focus"):
                win.focus()
        except Exception:
            log.exception("热键呼出主面板失败")


class PalettePopup(MainPanelPopup):
    """命令面板：先唤起主窗口，再向前端派发打开事件。"""

    def __init__(self, win_holder, force_topmost, url=""):
        super().__init__(win_holder, force_topmost, url=url)
        self.key = "palette"
        self.label = "命令面板"

    def show(self):
        super().show()
        win = (self._win_holder or {}).get("win")
        if win is None:
            return
        js = "window.dispatchEvent(new CustomEvent('vigil-open-palette'))"
        try:
            evaluate = getattr(win, "evaluate_js", None)
            if callable(evaluate):
                evaluate(js)
        except Exception:
            log.exception("命令面板事件派发失败")


def _make_js_api_class(storage, api_holder=None):
    """暴露给前端 window.pywebview.api 的桌面能力（闭包绑定 storage）。"""
    if api_holder is None:
        api_holder = {}

    class _JsApi:
        feature_windows = {}  # feature.key -> [打开中的窗口]
        popups = {}           # feature.key -> WebviewFeaturePopup（run_desktop 注入）

        @classmethod
        def _dismiss_feature(cls, key):
            """小窗的"关闭"= 隐藏复用；没有 popup 句柄时才退回真销毁。"""
            popup = cls.popups.get(key)
            if popup is None or not popup.hide():
                cls._close_feature(key)

        @classmethod
        def _close_feature(cls, key):
            wins = list(cls.feature_windows.get(key, []))
            for w in wins:
                try:
                    w.destroy()
                except Exception:
                    # 销毁失败会留下"窗口还在但注册表已清空"的孤儿窗，
                    # 下次热键看起来就是没反应，必须留痕
                    log.exception("关闭 %s 小窗失败（窗口可能残留）", key)
            cls.feature_windows[key] = []

        def pick_folder(self):
            """原生文件夹选择对话框，返回绝对路径（取消返回空串）。"""
            try:
                import webview as wv
                win = wv.windows[0] if wv.windows else None
                if not win:
                    return ""
                kind = _file_dialog_kind(wv, folder=True)
                result = win.create_file_dialog(kind)
                return result[0] if result else ""
            except Exception:
                log.exception("文件夹选择失败")
                return ""

        def open_path(self, path):
            """在系统资源管理器中打开目录；若为文件则定位到该文件。"""
            import subprocess
            p = str(path or "").strip().strip('"')
            if not p:
                return {"ok": False, "error": "路径为空"}
            p = os.path.abspath(os.path.expanduser(p))
            try:
                if os.name == "nt":
                    if os.path.isdir(p):
                        os.startfile(p)  # noqa: S606
                    else:
                        # 选中文件所在文件夹
                        folder = os.path.dirname(p) if os.path.isfile(p) else p
                        if os.path.isdir(folder):
                            subprocess.Popen(["explorer", "/select,", os.path.normpath(p)])  # noqa: S603
                        else:
                            return {"ok": False, "error": "路径不存在"}
                else:
                    target = p if os.path.isdir(p) else os.path.dirname(p)
                    subprocess.Popen(["xdg-open", target])  # noqa: S603
                return {"ok": True, "path": p}
            except Exception as e:
                log.exception("打开路径失败: %s", p)
                return {"ok": False, "error": str(e)}

        def pick_avatar_file(self):
            """原生图片选择对话框，返回绝对路径（取消返回空串）。"""
            try:
                import webview as wv
                win = wv.windows[0] if wv.windows else None
                if not win:
                    return ""
                open_dialog = _file_dialog_kind(wv)
                file_types = (
                    "图片 (*.png;*.jpg;*.jpeg;*.webp;*.gif)",
                    "所有文件 (*.*)",
                )
                try:
                    result = win.create_file_dialog(open_dialog, file_types=file_types)
                except TypeError:
                    result = win.create_file_dialog(open_dialog)
                return result[0] if result else ""
            except Exception:
                log.exception("选择头像图片失败")
                return ""

        def pick_ffmpeg_file(self):
            """选择本地 ffmpeg 可执行文件。"""
            try:
                import webview as wv
                win = wv.windows[0] if wv.windows else None
                if not win:
                    return ""
                open_dialog = _file_dialog_kind(wv)
                file_types = (
                    "FFmpeg (ffmpeg.exe;ffmpeg)",
                    "所有文件 (*.*)",
                )
                try:
                    result = win.create_file_dialog(open_dialog, file_types=file_types)
                except TypeError:
                    result = win.create_file_dialog(open_dialog)
                return result[0] if result else ""
            except Exception:
                log.exception("选择 FFmpeg 失败")
                return ""

        def upload_avatar_from_path(self, path):
            """桌面端上传头像：读本地文件并走 API（超过 20MB 直接拒绝）。"""
            import base64
            path = str(path or "").strip()
            if not path or not os.path.isfile(path):
                return {"ok": False, "error": "未选择文件或文件不存在"}
            max_bytes = 20 * 1024 * 1024
            try:
                size = os.path.getsize(path)
            except OSError as e:
                return {"ok": False, "error": f"无法读取文件：{e}"}
            if size > max_bytes:
                mb = size / (1024 * 1024)
                return {
                    "ok": False,
                    "error": f"图片 {mb:.1f}MB 超过 20MB 限制，无法上传，请压缩后再试",
                    "size": size,
                    "limit": max_bytes,
                }
            api = (api_holder or {}).get("api")
            if api is None:
                return {"ok": False, "error": "服务尚未就绪，请稍后重试"}
            try:
                with open(path, "rb") as f:
                    raw = f.read()
            except OSError as e:
                return {"ok": False, "error": f"读取图片失败：{e}"}
            try:
                status, data = api.handle(
                    "POST", "/api/profile/avatar", {},
                    {"image": base64.b64encode(raw).decode("ascii")},
                )
            except Exception as e:
                log.exception("桌面端头像上传失败")
                return {"ok": False, "error": str(e) or "上传失败"}
            if status != 200 or not isinstance(data, dict):
                err = data.get("error") if isinstance(data, dict) else None
                return {"ok": False, "error": err or "上传失败"}
            return {"ok": True, **data}

        def save_quick(self, title, content, tags=""):
            """速记小窗保存条目（免鉴权，写库由本地进程完成）。"""
            from datetime import datetime
            content = (content or "").strip()
            if not content:
                return False
            storage.add_report_entry(
                day=datetime.now().strftime("%Y-%m-%d"),
                content=content[:2000], source="manual",
                title=(title or "").strip()[:100],
                tags=(tags or "").strip()[:200])
            return True

        def close_quick(self):
            _JsApi._dismiss_feature("quick")

        def list_clipboard(self, q="", kind="", limit=60, offset=0):
            """小窗读历史（免鉴权，本地进程直读）。"""
            limit = max(1, min(int(limit or 60), 200))
            offset = max(0, int(offset or 0))
            items = storage.clipboard_items(
                kind=(kind or "").strip() or None,
                q=(q or "").strip() or None, limit=limit, offset=offset)
            return {"items": items}

        def copy_clipboard_item(self, cid):
            """小窗点击条目：写回系统剪贴板。返回 {"ok": bool, "error": str}。"""
            from vigil.clipboard import data_dir_of, write_to_clipboard
            try:
                item = storage.get_clipboard_item(int(cid))
            except (TypeError, ValueError):
                return {"ok": False, "error": "无效的条目"}
            if not item:
                return {"ok": False, "error": "条目不存在或已被清理"}
            ok = write_to_clipboard(item, data_dir_of(storage))
            if ok:
                # 写回时监听被抑制，这里显式把该条刷到最新
                storage.touch_clipboard_item(item["id"])
                popup = type(self).popups.get("clipboard")
                if popup is not None:
                    popup.mark_copied()  # 关窗时自动粘回呼出前的窗口
            return {"ok": bool(ok), "error": "" if ok else "剪贴板被占用，请重试"}

        def close_clipboard(self):
            _JsApi._dismiss_feature("clipboard")

        def close_todo(self):
            _JsApi._dismiss_feature("todo")

        def todo_list_today(self):
            """待办小窗：今日（含逾期）+ 即将到来列表（免鉴权，本地进程直读）。"""
            import datetime
            now = datetime.datetime.now()
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            day_end = int((start + datetime.timedelta(days=1)).timestamp() * 1000)
            return {
                "items": storage.todos("today", limit=50, day_end=day_end),
                "upcoming": storage.todos("upcoming", limit=10, day_end=day_end),
            }

        def todo_add(self, title, due_at=None, priority=1, remind_at=None, notes=""):
            """快捷添加：支持截止/提醒时间与优先级（热键小窗用）。"""
            title = str(title or "").strip()
            if not title:
                return {"ok": False, "error": "标题不能为空"}

            def _ms(v):
                if v in (None, "", 0, "0"):
                    return None
                try:
                    n = int(v)
                    return n if n > 0 else None
                except (TypeError, ValueError):
                    return None

            try:
                pri = int(priority or 1)
            except (TypeError, ValueError):
                pri = 1
            if pri not in (0, 1, 2):
                pri = 1

            tid = storage.add_todo(
                title[:200],
                notes=str(notes or "")[:2000],
                priority=pri,
                due_at=_ms(due_at),
                remind_at=_ms(remind_at),
                source="quick",
            )
            return {"ok": True, "id": tid}

        def todo_toggle(self, tid):
            try:
                item = storage.toggle_todo(int(tid))
            except (TypeError, ValueError):
                return {"ok": False, "error": "无效的待办"}
            if item is None:
                return {"ok": False, "error": "待办不存在"}
            return {"ok": True, "item": item}

        def todo_today_summary(self):
            """热键小窗速览：今日待办数量 / 逾期 / 最近一条（免鉴权，本地进程直读）。"""
            import datetime
            now = datetime.datetime.now()
            day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            day_end = day_start + datetime.timedelta(days=1)
            try:
                return storage.todo_today_summary(int(day_end.timestamp() * 1000))
            except Exception:
                return {"today": 0, "overdue": 0, "next": None}

        # ---------- 笔记附件 ----------

        def pick_note_files(self):
            """原生多选文件对话框（视频/任意文件）。图片走正文「图片」按钮或
            直接粘贴/拖入，以 Markdown 原生嵌入，不再从附件入口进来。"""
            try:
                import webview as wv
                win = wv.windows[0] if wv.windows else None
                if not win:
                    return []
                open_dialog = _file_dialog_kind(wv)
                file_types = (
                    "视频文件 (*.mp4;*.mov;*.webm;*.mkv;*.avi;*.m4v)",
                    "所有文件 (*.*)",
                )
                try:
                    result = win.create_file_dialog(open_dialog, allow_multiple=True,
                                                    file_types=file_types)
                except TypeError:
                    result = win.create_file_dialog(open_dialog)
                return [str(p) for p in (result or [])]
            except Exception:
                log.exception("选择笔记附件失败")
                return []

        def add_note_files(self, note_uid, paths):
            """导入本地文件为笔记附件。桥方法跑在 JS 线程上，hash+拷贝一个
            2GB 视频会把窗口假死——必须起后台线程；前端轮询 /api/notes/<uid>
            看新附件出现。"""
            paths = [str(p) for p in (paths or []) if str(p).strip()]
            if not paths:
                return {"ok": False, "error": "没有选择文件"}
            note_uid = str(note_uid or "").strip()
            note = storage.get_note(note_uid)
            if not note or note["deleted"]:
                return {"ok": False, "error": "笔记不存在，先保存笔记再上传"}

            def _work():
                from vigil import notes as notes_mod
                done = 0
                for p in paths:
                    try:
                        blob, _ = notes_mod.ingest_path(storage, p)
                        if storage.attachment_by_sha(note_uid, blob["sha256"]) is None:
                            notes_mod.attach_to_note(storage, note_uid, blob,
                                                     os.path.basename(p))
                        done += 1
                    except Exception:
                        log.exception("笔记附件导入失败：%s", p)
                log.info("笔记附件导入完成 %s/%s", done, len(paths))

            threading.Thread(target=_work, name="vigil-note-files", daemon=True).start()
            return {"ok": True, "queued": len(paths)}

        def open_note_file(self, sha):
            """用系统默认程序打开附件。WebView2 里 <a download> 对本地大文件
            静默不落盘，系统播放器才是播不了 H.265/mkv 时的正解。"""
            from vigil import notes as notes_mod
            blob = storage.get_blob(str(sha or ""))
            if not blob:
                return {"ok": False, "error": "附件不存在"}
            full = notes_mod.blob_abspath(storage, blob["rel_path"])
            if not full or not os.path.isfile(full):
                return {"ok": False, "error": "文件还没下载到本机，请先拉取"}
            try:
                if os.name == "nt":
                    os.startfile(full)  # noqa: S606
                else:
                    import subprocess
                    subprocess.Popen(["xdg-open", full])  # noqa: S603
                return {"ok": True}
            except Exception as e:
                return {"ok": False, "error": str(e)}

    return _JsApi


# ---------- 主入口 ----------

def run_desktop(host: str = "127.0.0.1", port: int = 0, data_dir: str = None,
                start_hidden: bool = False) -> int:
    """桌面模式主流程。返回退出码。"""
    import webbrowser

    import vigil.app as app_mod
    from vigil.hotkey import FEATURES, HotkeyListener, QuickEntryPopup
    from vigil.notify import Notifier
    from vigil.scheduler import Scheduler
    from vigil.storage import Storage

    if os.name == "nt":
        # 命名互斥体：安装器（Inno Setup AppMutex）靠它检测正在运行的实例
        import ctypes
        ctypes.windll.kernel32.CreateMutexW(None, False, "VigilDesktopMutex")

    data_dir = data_dir or default_data_dir()
    os.makedirs(data_dir, exist_ok=True)
    # windowed exe 没有 stderr，文件日志是唯一的排查入口；要在拿单实例锁之前挂上，
    # 否则"已在运行"这条最该留痕的失败只会打到看不见的地方
    from . import vigil_logging
    log_file = vigil_logging.setup(data_dir)
    lock = SingleInstance(data_dir)
    if not lock.acquire():
        log.error("日迹 桌面端已在运行（数据目录 %s 被锁定）。", data_dir)
        return 1

    storage = Storage(os.path.join(data_dir, "vigil.db"))
    # 旧版自启命令带 --tray（隐藏启动）：若开关仍开着，按当前格式重写为打开主窗口
    try:
        from . import autostart
        if autostart.is_enabled():
            autostart.set_enabled(True)
    except Exception:
        log.debug("刷新开机自启命令失败", exc_info=True)
    # 端口：记住上次使用的，重启后窗口地址不变；被占用才换新的
    port_file = os.path.join(data_dir, "port.txt")
    preferred = 0
    try:
        with open(port_file, encoding="utf-8") as f:
            preferred = int(f.read().strip())
    except (OSError, ValueError):
        pass
    port = port or free_port(preferred)
    try:
        with open(port_file, "w", encoding="utf-8") as f:
            f.write(str(port))
    except OSError:
        pass
    notifier = Notifier(storage, dashboard_url=f"http://{host}:{port}")
    stop_event = threading.Event()
    scheduler = Scheduler(storage, notifier, stop_event)
    url = f"http://{host}:{port}"

    deps = {}
    for name in ("webview", "pystray", "keyboard"):
        try:
            deps[name] = __import__(name)
        except ImportError:
            deps[name] = None
            log.warning("未安装 %s，相关桌面能力不可用（pip install -r requirements-desktop.txt）", name)

    # 剪贴板历史监听（与热键解耦：有 Windows 就监听，热键可在设置里关）
    if os.name == "nt":
        from vigil.clipboard import ClipboardMonitor
        ClipboardMonitor(storage, data_dir, stop_event).start()

    api_holder = {"api": None}
    _JsApi = _make_js_api_class(storage, api_holder)
    use_webview_gui = deps["webview"] is not None

    # 功能热键：主面板呼出 + 三个小窗；popup 先于 start 注入
    hotkey_listeners = []
    feature_popups = {}
    win_holder = {"win": None}
    for feature in FEATURES:
        if os.name != "nt":
            if feature.key != "quick" or not deps.get("keyboard"):
                continue
        if feature.key == "palette":
            popup = PalettePopup(win_holder, _force_topmost, url=url)
        elif feature.is_main_panel:
            popup = MainPanelPopup(win_holder, _force_topmost, url=url)
        elif use_webview_gui:
            popup = WebviewFeaturePopup(url, feature, _JsApi, _force_topmost)
        elif feature.key == "quick":
            popup = QuickEntryPopup(storage)
        else:
            continue
        feature_popups[feature.key] = popup
        listener = HotkeyListener(storage, popup=popup, feature=feature)
        listener.start()
        hotkey_listeners.append(listener)
        log.info("功能热键已准备：%s → %s（默认 %s）",
                 feature.label, listener.combo or "未注册", feature.default_hotkey)

    # 让小窗的 close_* 能走"隐藏复用"而不是销毁（见 _JsApi._dismiss_feature）
    _JsApi.popups = {k: p for k, p in feature_popups.items()
                     if isinstance(p, WebviewFeaturePopup)}

    # 桌面提醒弹窗：提醒触发时在屏幕右上角弹卡片（弹窗不可用时 Notifier 自行回退系统 Toast）
    def _focus_main_panel():
        w = win_holder.get("win")
        hwnd = window_hwnd(w) if w is not None else None
        if hwnd:
            try:
                MainPanelPopup._win32_show(w, hwnd)
            except Exception:
                log.exception("唤回主面板失败")

    from .desktop_popup import DesktopPopupManager
    notifier.desktop_popup = DesktopPopupManager(
        url, win_holder, focus_main=_focus_main_panel).notify

    cleanup_done = []
    quitting = []  # 真退出标记：升级/托盘退出时置位，on_closing 不再把关闭拦截成隐藏

    def cleanup(server=None):
        if cleanup_done:
            return
        cleanup_done.append(True)
        stop_event.set()
        for popup in feature_popups.values():
            if isinstance(popup, WebviewFeaturePopup):
                popup.destroy()   # 退出要真销毁：别让"关闭=隐藏"的拦截卡住收尾
        if server is not None:
            server.shutdown()
        scheduler.stop()
        for listener in hotkey_listeners:
            try:
                listener.stop()
            except Exception:
                log.exception("退出时注销热键失败（可能残留 Win32 线程）")
        storage.close()
        lock.release()
        log.info("已退出，数据已保存。")

    if not use_webview_gui:
        # ---------- 降级：无 GUI 依赖，等同 CLI ----------
        log.warning("未安装 pywebview，降级为浏览器模式。")
        try:
            app = app_mod.VigilApp(storage, scheduler, notifier, self_port=port)
            server = app_mod.VigilServer((host, port), app)
        except OSError as e:
            new_port = free_port(0)
            log.warning("绑定 %s:%s 失败（%s），改用端口 %s", host, port, e, new_port)
            port = new_port
            try:
                with open(port_file, "w", encoding="utf-8") as f:
                    f.write(str(port))
            except OSError:
                pass
            url = f"http://{host}:{port}"
            notifier.dashboard_url = url
            try:
                app = app_mod.VigilApp(storage, scheduler, notifier, self_port=port)
                server = app_mod.VigilServer((host, port), app)
            except OSError as e2:
                log.error("监听失败：%s", e2)
                cleanup()
                return 1
        app.api.hotkey_listeners = hotkey_listeners
        api_holder["api"] = app.api
        scheduler.start()
        log.info("日迹 已启动：%s（数据目录 %s）", url, data_dir)
        threading.Timer(0.8, webbrowser.open, (url,)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            cleanup(server)
        return 0

    # ---------- 桌面模式 ----------
    import webview as wv

    server_holder = {}

    def serve():
        nonlocal port, url
        app = app_mod.VigilApp(storage, scheduler, notifier, self_port=port)
        app.api.hotkey_listeners = hotkey_listeners  # 设置保存后热重载
        api_holder["api"] = app.api

        def _do_restart():
            lock.release()  # 释放单实例锁，避免新进程抢锁失败
            if getattr(sys, "frozen", False):
                os.execv(sys.argv[0], sys.argv)
            os.execv(sys.executable, [sys.executable] + sys.argv)

        app.api.restart_callback = _do_restart

        def _exit_for_update():
            """自更新：本应用完全退出，升级脚本随后弹出安装向导。"""
            quitting.append(True)  # 否则 destroy 触发 closing 事件被 on_closing 拦成隐藏
            stop_event.set()
            try:
                win.destroy()
            except Exception:
                # 旧进程赖着不走，安装器就会去覆盖正在运行的 exe —— 这是最难复现的
                # 升级故障，销毁失败必须强退兜底
                log.exception("自更新：主窗口销毁失败，1.5 秒后强制退出")
                threading.Timer(1.5, lambda: os._exit(0)).start()

        app.api.app_exit_callback = _exit_for_update
        try:
            server = app_mod.VigilServer((host, port), app)
        except OSError as e:
            # free_port 到 bind 之间端口被抢 / 排除段竞态：换端口重试一次
            new_port = free_port(0)
            log.warning("绑定 %s:%s 失败（%s），改用端口 %s", host, port, e, new_port)
            port = new_port
            url = f"http://{host}:{port}"
            try:
                with open(port_file, "w", encoding="utf-8") as f:
                    f.write(str(port))
            except OSError:
                pass
            notifier.dashboard_url = url
            app = app_mod.VigilApp(storage, scheduler, notifier, self_port=port)
            app.api.hotkey_listeners = hotkey_listeners
            api_holder["api"] = app.api
            app.api.restart_callback = _do_restart
            app.api.app_exit_callback = _exit_for_update
            server = app_mod.VigilServer((host, port), app)
            w = win_holder.get("win")
            if w is not None:
                try:
                    w.load_url(url)
                except Exception:
                    log.exception("切换端口后刷新窗口失败，请手动打开 %s", url)
        server_holder["s"] = server
        server.serve_forever()

    scheduler.start()
    threading.Thread(target=serve, name="vigil-http", daemon=True).start()
    log.info("日迹 桌面端已启动：%s（数据目录 %s；日志 %s）",
             url, data_dir, log_file or "仅 stderr")

    tray_ready = deps["pystray"] is not None and tray_icon_image() is not None
    # 启动时在屏幕工作区居中：不传 x/y 时 Windows 会给级联默认位置
    main_w, main_h = 1280, 860
    cx, cy = _center_xy(main_w, main_h)
    pos = {}
    if cx is not None and cy is not None:
        pos = {"x": cx, "y": cy}
    win = wv.create_window("日迹 Daymark", url, width=main_w, height=main_h,
                           min_size=(980, 640), js_api=_JsApi(),
                           hidden=bool(start_hidden and tray_ready),
                           **pos)
    win_holder["win"] = win
    log.info("主窗口已创建，功能热键可呼出主面板")
    for f, l in zip(FEATURES, hotkey_listeners):
        log.info("  · %s：%s", f.label, l.combo or "未注册")

    def feature_popup_show(key):
        popup = feature_popups.get(key)
        if popup is not None:
            try:
                popup.show()
            except Exception:
                log.exception("打开 %s 小窗失败", key)

    def on_closing():  # 返回 False 取消关闭 -> 隐藏到托盘
        if quitting:
            return None
        if tray_holder.get("tray") is not None:
            try:
                win.hide()
                return False
            except Exception:
                return None
        return None  # 无托盘：允许正常关闭退出

    win.events.closing += on_closing

    tray_holder = {"tray": None}
    if deps["pystray"]:
        import pystray

        image = tray_icon_image()
        if image is not None:
            def open_panel(icon, item):
                try:
                    win.show()
                except Exception:
                    pass

            def quit_app(icon, item):
                quitting.append(True)
                try:
                    win.destroy()
                except Exception:
                    pass
                icon.stop()

            tray = pystray.Icon("daymark", image, "日迹 Daymark",
                                menu=pystray.Menu(
                                    pystray.MenuItem("打开面板", open_panel, default=True),
                                    pystray.MenuItem("主面板",
                                                     lambda icon, item: feature_popup_show("main")),
                                    pystray.MenuItem("日报速记",
                                                     lambda icon, item: feature_popup_show("quick")),
                                    pystray.MenuItem("剪贴板历史",
                                                     lambda icon, item: feature_popup_show("clipboard")),
                                    pystray.MenuItem("今日待办",
                                                     lambda icon, item: feature_popup_show("todo")),
                                    pystray.MenuItem("退出", quit_app)))
            tray_holder["tray"] = tray
            threading.Thread(target=tray.run, name="vigil-tray", daemon=True).start()
            log.info("托盘已启动：关闭窗口即最小化到托盘。")
    if tray_holder["tray"] is None:
        log.warning("托盘不可用：关闭窗口即退出。")

    try:
        wv.start(gui=None)
    finally:
        cleanup(server_holder.get("s"))
    return 0
