"""桌面模式：原生窗口 + 托盘常驻 + 全局热键。

与 CLI 模式（vigil.py）共用同一套 storage/scheduler/notifier 装配，
区别在于：
- 数据目录默认 %APPDATA%/vigil（首次启动自动迁移旧位置的 data/vigil.db）；
- 端口自动挑选空闲端口；
- 关闭窗口 = 隐藏到托盘，监控继续；托盘菜单"退出"才真正停止；
- 全局热键（默认 Ctrl+Alt+D）弹出日报速记小窗；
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


def port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0


def free_port(preferred: int = 0) -> int:
    """优先复用上次使用的端口（重启后窗口 URL 不变），被占用则另挑。"""
    if preferred and preferred > 0 and not port_in_use(preferred):
        return preferred
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---------- 托盘图标 ----------

def tray_icon_image():
    """程序化生成托盘图标（渐变底 + 心电波纹），无需素材文件。"""
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None
    size = 64
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    dr = ImageDraw.Draw(img)
    for y in range(size):  # 品牌渐变 #0ea5e9 -> #6366f1
        t = y / (size - 1)
        dr.line([(0, y), (size, y)],
                fill=(int(0x0e + (0x63 - 0x0e) * t),
                      int(0xa5 + (0x66 - 0xa5) * t),
                      int(0xe9 + (0xf1 - 0xe9) * t), 255))
    dr.rounded_rectangle([0, 0, size - 1, size - 1], radius=14,
                         outline=(255, 255, 255, 60), width=1)
    pts = [(2, 36), (16, 36), (22, 16), (32, 50), (40, 28), (46, 36), (62, 36)]
    dr.line(pts, fill=(255, 255, 255, 255), width=5, joint="curve")
    return img


# ---------- 主入口 ----------

def run_desktop(host: str = "127.0.0.1", port: int = 0, data_dir: str = None,
                start_hidden: bool = False) -> int:
    """桌面模式主流程。返回退出码。"""
    import webbrowser

    import vigil.app as app_mod
    from vigil.notify import Notifier
    from vigil.scheduler import Scheduler
    from vigil.storage import Storage

    if os.name == "nt":
        # 命名互斥体：安装器（Inno Setup AppMutex）靠它检测正在运行的实例
        import ctypes
        ctypes.windll.kernel32.CreateMutexW(None, False, "VigilDesktopMutex")

    data_dir = data_dir or default_data_dir()
    os.makedirs(data_dir, exist_ok=True)
    lock = SingleInstance(data_dir)
    if not lock.acquire():
        log.error("Vigil 桌面端已在运行（数据目录 %s 被锁定）。", data_dir)
        return 1

    storage = Storage(os.path.join(data_dir, "vigil.db"))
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

    # 可选依赖：缺哪个降级哪个
    deps = {}
    for name in ("webview", "pystray", "keyboard"):
        try:
            deps[name] = __import__(name)
        except ImportError:
            deps[name] = None
            log.warning("未安装 %s，相关桌面能力不可用（pip install -r requirements-desktop.txt）", name)

    hotkey = None
    if os.name == "nt" or deps["keyboard"]:  # Windows 用原生 API，无需第三方库
        from vigil.hotkey import HotkeyListener
        hotkey = HotkeyListener(storage)
        hotkey.start()

    # 剪贴板历史：第二个全局热键 + 后台监听（仅 Windows 桌面模式）
    clip_hotkey, clip_monitor = None, None
    if os.name == "nt":
        from vigil.clipboard import ClipboardMonitor
        from vigil.hotkey import HotkeyListener as _HL, _clipboard_hotkey_config
        clip_hotkey = HotkeyListener(storage, config_fn=_clipboard_hotkey_config)
        clip_hotkey.start()
        clip_monitor = ClipboardMonitor(storage, data_dir, stop_event)
        clip_monitor.start()

    # 待办速览：第三个全局热键（仅 Windows 桌面模式）
    todo_hotkey = None
    if os.name == "nt":
        from vigil.hotkey import _todo_hotkey_config
        todo_hotkey = HotkeyListener(storage, config_fn=_todo_hotkey_config)
        todo_hotkey.start()

    cleanup_done = []
    quitting = []  # 真退出标记：升级/托盘退出时置位，on_closing 不再把关闭拦截成隐藏

    def cleanup(server=None):
        if cleanup_done:
            return
        cleanup_done.append(True)
        stop_event.set()
        if server is not None:
            server.shutdown()
        scheduler.stop()
        if hotkey:
            hotkey.stop()
        if clip_hotkey:
            clip_hotkey.stop()
        if todo_hotkey:
            todo_hotkey.stop()
        storage.close()
        lock.release()
        log.info("已退出，数据已保存。")

    if deps["webview"] is None:
        # ---------- 降级：无 GUI 依赖，等同 CLI ----------
        log.warning("未安装 pywebview，降级为浏览器模式。")
        app = app_mod.VigilApp(storage, scheduler, notifier, self_port=port)
        try:
            server = app_mod.VigilServer((host, port), app)
        except OSError as e:
            log.error("监听失败：%s", e)
            cleanup()
            return 1
        scheduler.start()
        log.info("Vigil 已启动：%s（数据目录 %s）", url, data_dir)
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

    class _JsApi:
        """暴露给前端 window.pywebview.api 的桌面能力。"""

        _quick_windows = []    # 打开中的速记小窗
        _clip_windows = []     # 打开中的剪贴板小窗
        _todo_windows = []     # 打开中的待办小窗

        def pick_folder(self):
            """原生文件夹选择对话框，返回绝对路径（取消返回空串）。"""
            try:
                win = wv.windows[0] if wv.windows else None
                if not win:
                    return ""
                result = win.create_file_dialog(wv.FOLDER_DIALOG)
                return result[0] if result else ""
            except Exception:
                log.exception("文件夹选择失败")
                return ""

        def save_quick(self, title, content, tags=""):
            """速记小窗保存条目（免鉴权，写库由本地进程完成）。"""
            from datetime import datetime
            content = (content or "").strip()
            if not content:
                return False
            self._storage.add_report_entry(
                day=datetime.now().strftime("%Y-%m-%d"),
                content=content[:2000], source="manual",
                title=(title or "").strip()[:100],
                tags=(tags or "").strip()[:200])
            return True

        def close_quick(self):
            """关闭速记小窗。"""
            for w in list(_JsApi._quick_windows):
                try:
                    w.destroy()
                except Exception:
                    pass
            _JsApi._quick_windows.clear()

        # ---------- 剪贴板历史小窗 ----------

        def list_clipboard(self, q="", kind="", limit=60):
            """小窗读历史（免鉴权，本地进程直读）。"""
            limit = max(1, min(int(limit or 60), 200))
            items = self._storage.clipboard_items(
                kind=(kind or "").strip() or None,
                q=(q or "").strip() or None, limit=limit)
            return {"items": items}

        def copy_clipboard_item(self, cid):
            """小窗点击条目：写回系统剪贴板。返回 {"ok": bool, "error": str}。"""
            from vigil.clipboard import data_dir_of, write_to_clipboard
            try:
                item = self._storage.get_clipboard_item(int(cid))
            except (TypeError, ValueError):
                return {"ok": False, "error": "无效的条目"}
            if not item:
                return {"ok": False, "error": "条目不存在或已被清理"}
            ok = write_to_clipboard(item, data_dir_of(self._storage))
            return {"ok": bool(ok), "error": "" if ok else "剪贴板被占用，请重试"}

        def close_clipboard(self):
            """关闭剪贴板小窗。"""
            for w in list(_JsApi._clip_windows):
                try:
                    w.destroy()
                except Exception:
                    pass
            _JsApi._clip_windows.clear()

        # ---------- 待办小窗 ----------

        def close_todo(self):
            """关闭待办小窗。"""
            for w in list(_JsApi._todo_windows):
                try:
                    w.destroy()
                except Exception:
                    pass
            _JsApi._todo_windows.clear()

        def todo_list_today(self):
            """待办小窗：今日（含逾期）+ 即将到来列表（免鉴权，本地进程直读）。"""
            import datetime
            now = datetime.datetime.now()
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            day_end = int((start + datetime.timedelta(days=1)).timestamp() * 1000)
            return {
                "items": self._storage.todos("today", limit=50, day_end=day_end),
                "upcoming": self._storage.todos("upcoming", limit=10, day_end=day_end),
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

            tid = self._storage.add_todo(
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
                item = self._storage.toggle_todo(int(tid))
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
                return self._storage.todo_today_summary(int(day_end.timestamp() * 1000))
            except Exception:
                return {"today": 0, "overdue": 0, "next": None}

    _JsApi._storage = storage

    class _WebviewQuickPopup:
        """热键召唤的速记小窗：加载 /quick 页面，视觉与主界面一致。"""

        def __init__(self, url):
            self._url = url.rstrip("/") + "/quick"
            self._win = None
            self._lock = threading.Lock()

        def show(self):
            with self._lock:
                if self._win is not None:
                    try:  # 已打开：置顶聚焦即可
                        self._win.show()
                        _force_topmost(self._win)
                        return
                    except Exception:
                        self._win = None
                self._win = wv.create_window(
                    "日报助手 · 速记", self._url, width=480, height=560,
                    resizable=False, on_top=True, js_api=_JsApi())

                def _closed():
                    if self._win in _JsApi._quick_windows:
                        _JsApi._quick_windows.remove(self._win)
                    self._win = None
                self._win.events.closed += _closed
                _JsApi._quick_windows.append(self._win)
                _force_topmost(self._win)

    class _WebviewClipboardPopup:
        """热键召唤的剪贴板历史小窗：加载 /clipboard 页面，点击条目重新复制。"""

        def __init__(self, url):
            self._url = url.rstrip("/") + "/clipboard"
            self._win = None
            self._lock = threading.Lock()

        def show(self):
            with self._lock:
                if self._win is not None:
                    try:  # 已打开：置顶聚焦即可
                        self._win.show()
                        _force_topmost(self._win)
                        return
                    except Exception:
                        self._win = None
                self._win = wv.create_window(
                    "日报助手 · 剪贴板历史", self._url, width=460, height=680,
                    resizable=True, on_top=True, js_api=_JsApi())

                def _closed():
                    if self._win in _JsApi._clip_windows:
                        _JsApi._clip_windows.remove(self._win)
                    self._win = None
                self._win.events.closed += _closed
                _JsApi._clip_windows.append(self._win)
                _force_topmost(self._win)

    class _WebviewTodoPopup:
        """热键召唤的待办小窗：加载 /todo-quick 页面，快速记录与勾选今日待办。"""

        def __init__(self, url):
            self._url = url.rstrip("/") + "/todo-quick"
            self._win = None
            self._lock = threading.Lock()

        def show(self):
            with self._lock:
                if self._win is not None:
                    try:  # 已打开：置顶聚焦即可
                        self._win.show()
                        _force_topmost(self._win)
                        return
                    except Exception:
                        self._win = None
                self._win = wv.create_window(
                    "日报助手 · 待办", self._url, width=480, height=640,
                    resizable=True, on_top=True, js_api=_JsApi())

                def _closed():
                    if self._win in _JsApi._todo_windows:
                        _JsApi._todo_windows.remove(self._win)
                    self._win = None
                self._win.events.closed += _closed
                _JsApi._todo_windows.append(self._win)
                _force_topmost(self._win)

    server_holder = {}

    def _force_topmost(win_target):
        """热键呼出的小窗：屏幕居中 + 置顶 + 抢到前台键盘焦点。

        做三件事（缺一不可）：
        - 居中：pywebview 的 CenterScreen 只在主屏生效，这里按「鼠标所在
          显示器的工作区」显式居中，多显示器下窗口出现在正在用的屏幕上；
        - 置顶：pywebview 的 on_top 在窗口 show/hide 往返后可能失效，每次
          都用 SetWindowPos(HWND_TOPMOST) 再压一次；
        - 激活：呼出时焦点通常在别的应用，SetForegroundWindow 有前台锁，
          用 AttachThreadInput 借前台线程的权限把焦点抢过来——这样输入框
          不用鼠标点击就能直接打字。
        """
        import ctypes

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
            for _ in range(60):  # 最多等 3 秒句柄就绪
                try:
                    hwnd = ctypes.c_void_p(int(win_target.native.Handle))
                except Exception:
                    import time as _time
                    _time.sleep(0.05)
                    continue
                rect = RECT()
                if not u32.GetWindowRect(hwnd, ctypes.byref(rect)):
                    return
                # 鼠标所在显示器的工作区（去掉任务栏）
                pt = POINT()
                u32.GetCursorPos(ctypes.byref(pt))
                mon = u32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if not u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                    return
                w, h = rect.right - rect.left, rect.bottom - rect.top
                x = mi.rcWork.left + ((mi.rcWork.right - mi.rcWork.left) - w) // 2
                y = mi.rcWork.top + ((mi.rcWork.bottom - mi.rcWork.top) - h) // 2
                # HWND_TOPMOST + NOSIZE|NOACTIVATE|SHOWWINDOW，移动到居中位置
                u32.SetWindowPos(hwnd, ctypes.c_void_p(-1), x, y, 0, 0,
                                 0x0001 | 0x0002 | 0x0010 | 0x0040)
                # 抢前台：附加到前台线程的输入队列，绕过 SetForegroundWindow 限制
                fg = u32.GetForegroundWindow()
                if fg:
                    pid = ctypes.c_uint(0)
                    fg_tid = u32.GetWindowThreadProcessId(fg, ctypes.byref(pid))
                    cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
                    if fg_tid and fg_tid != cur_tid:
                        if u32.AttachThreadInput(cur_tid, fg_tid, True):
                            u32.SetForegroundWindow(hwnd)
                            u32.AttachThreadInput(cur_tid, fg_tid, False)
                            return
                u32.SetForegroundWindow(hwnd)
                return
        threading.Thread(target=_poll, name="vigil-popup-summon", daemon=True).start()

    def serve():
        app = app_mod.VigilApp(storage, scheduler, notifier, self_port=port)
        if hotkey:
            app.api.hotkey_listener = hotkey  # 设置保存后热重载热键
        if clip_hotkey:
            app.api.clipboard_hotkey_listener = clip_hotkey
        if todo_hotkey:
            app.api.todo_hotkey_listener = todo_hotkey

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
                pass

        app.api.app_exit_callback = _exit_for_update
        server_holder["s"] = app_mod.VigilServer((host, port), app)
        server_holder["s"].serve_forever()

    scheduler.start()
    threading.Thread(target=serve, name="vigil-http", daemon=True).start()
    log.info("Vigil 桌面端已启动：%s（数据目录 %s）", url, data_dir)

    # --tray / 开机自启动：托盘可用时启动即隐藏到托盘
    tray_ready = deps["pystray"] is not None and tray_icon_image() is not None
    win = wv.create_window("日报助手", url, width=1280, height=860,
                           min_size=(980, 640), js_api=_JsApi(),
                           hidden=bool(start_hidden and tray_ready))

    # 热键弹窗升级为 webview 速记小窗（视觉与主界面一致）
    if hotkey:
        hotkey.popup = _WebviewQuickPopup(url)

    clip_popup_holder = {"popup": None}
    if clip_hotkey:
        clip_popup_holder["popup"] = _WebviewClipboardPopup(url)
        clip_hotkey.popup = clip_popup_holder["popup"]

    todo_popup_holder = {"popup": None}
    if todo_hotkey:
        todo_popup_holder["popup"] = _WebviewTodoPopup(url)
        todo_hotkey.popup = todo_popup_holder["popup"]

    def clip_popup_show():
        if clip_popup_holder["popup"]:
            clip_popup_holder["popup"].show()

    def todo_popup_show():
        if todo_popup_holder["popup"]:
            todo_popup_holder["popup"].show()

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

            tray = pystray.Icon("vigil", image, "日报助手",
                                menu=pystray.Menu(
                                    pystray.MenuItem("打开面板", open_panel, default=True),
                                    pystray.MenuItem("剪贴板历史",
                                                     lambda icon, item: clip_popup_show()),
                                    pystray.MenuItem("今日待办",
                                                     lambda icon, item: todo_popup_show()),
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
