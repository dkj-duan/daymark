"""热键功能小窗与主面板唤起：WebviewFeaturePopup / MainPanelPopup / PalettePopup。

小窗关闭走"隐藏复用"而不是销毁——pywebview 的 destroy 会连 WebView2 控制器
一起拆掉，下次呼出要全额重建，细节见 WebviewFeaturePopup。force_topmost
一律构造注入（生产传 desktop_win32._force_topmost）。
"""
import logging
import threading
import time

from .win32 import (
    _any_mouse_button_down,
    _cursor_pos,
    _foreground_hwnd,
    _is_same_or_owned_hwnd,
    _restore_focus_and_paste,
    _steal_foreground,
    _window_rect,
    start_blur_watch,
    window_hwnd,
)

log = logging.getLogger("vigil.desktop")


class WebviewFeaturePopup:
    """三功能共用的热键小窗：按 HotkeyFeature 打开对应页面。

    关闭走"隐藏复用"而不是销毁：pywebview 的 destroy 会连 WebView2 控制器
    一起拆掉，下次呼出要全额重建（进程 + 渲染 + 首帧），那才是小窗慢的根源。
    隐藏后 HIDE_TTL 秒内再按热键几乎零等待；超时才真销毁，避免三个窗口
    长期占着内存。复用时必须给页面派发 vigil-reshow，让它自己刷新数据。
    """

    # 隐藏后保留窗口的时长：期间再按热键零等待；超时就真销毁，回收该窗口的
    # WebView2 渲染器（每个 60~130MB）。用户口径（2026-11-09）：别留 10 分钟
    # 那么久——3 分钟没再用就还内存，下次呼出重建（运行时已热，几百毫秒）。
    HIDE_TTL = 180.0
    LOAD_TIMEOUT = 8.0

    # 同一方向的重复触发去抖：热键「刚开就又被关」时窗口会闪一下（用户看到的是
    # 一个空白/近黑的窗一闪而过）。RegisterHotKey 的热键在长按/连发、以及某些
    # 输入法或宏软件注入按键时会连发；两次「呼出」间隔小于这个阈值不可能是有意
    # 的 Quake 切换（人类连按不会这么快），按重复信号丢弃。
    # 只去抖同方向的「再次呼出」——hide→show（想立刻唤回）不受影响。
    DUP_SHOW_MS = 260
    # 非常驻小窗点击外部/失焦自动收起的轮询周期与呼出保护期（秒）
    BLUR_POLL_SEC = 0.03
    BLUR_GRACE_SEC = 0.28
    # 常驻白名单：未显式声明 dismiss_on_blur 时按 key 兜底（仅 SSH 终端常驻）
    PERSISTENT_KEYS = frozenset(("ssh",))

    def __init__(self, base_url, feature, js_api_factory, force_topmost):
        self._url = base_url.rstrip("/") + feature.path
        self._feature = feature
        self._js_api_factory = js_api_factory
        self._force_topmost = force_topmost
        self._win = None
        self._onscreen = False   # 热键 Quake 切换的在屏标志
        self._lock = threading.Lock()
        self._idle = None
        self._load_timer = None
        self._shown_at = 0.0     # 上次「呼出」的单调时刻（同方向去抖用）
        self._blur_stop = None   # 当前在屏会话的失焦监听停止信号
        self._dismiss_on_blur = bool(
            getattr(feature, "dismiss_on_blur", feature.key not in self.PERSISTENT_KEYS)
        )
        # 剪贴板小窗：呼出前记下用户所在窗口；点条目复制后关窗时粘回去
        self._prev_hwnd = None
        self._pending_paste = False

    @property
    def key(self):
        return self._feature.key

    @property
    def label(self):
        return self._feature.label

    def copy_session(self):
        with self._lock:
            return self._shown_at if self._onscreen else None

    def mark_copied(self):
        """前端点条目写回剪贴板成功后打标；仅剪贴板小窗关窗时自动粘贴。"""
        with self._lock:
            if self._feature.key == "clipboard":
                self._pending_paste = True

    def show(self):
        # 抢前台之前记下"用户刚才在哪个窗口"——关窗粘贴要还回去
        cur_fg = _foreground_hwnd()
        with self._lock:
            if self._load_timer is not None:
                return  # 正在加载，热键连按不能去操作尚未就绪的 WebView2
            win = self._win
            own = window_hwnd(win) if win is not None else None
            if self._onscreen:
                elapsed_ms = (time.monotonic() - self._shown_at) * 1000.0
                if elapsed_ms < self.DUP_SHOW_MS:
                    log.info("忽略 %s 小窗的重复呼出（间隔 %.0fms < %dms，防闪窗）",
                             self.key, elapsed_ms, self.DUP_SHOW_MS)
                    return
            if cur_fg and cur_fg != own:
                self._prev_hwnd = cur_fg
            # 每次呼出是新一轮，上次的复制标记不能带过来（Esc 关窗不该粘贴）
            self._pending_paste = False
            if win is None:
                self._create_locked()
                return
            if self._onscreen:
                if self._feature.key == "clipboard" and own and cur_fg and cur_fg != own:
                    self._force_topmost(win)
                    self._shown_at = time.monotonic()
                    self._start_blur_watch_locked(win)
                    return
                self._onscreen = False
                self._cancel_blur_watch_locked()
                try:
                    win.hide()
                except Exception:
                    log.exception("隐藏 %s 小窗失败", self.key)
                self._arm_idle_locked(win)
                log.info("热键再按：隐藏 %s 小窗", self.key)
                return
            self._cancel_idle_locked()
            try:
                win.show()
            except Exception as e:
                log.debug("show() 唤起小窗失败（交给 _force_topmost 兜底）：%s", e)
            self._force_topmost(win)
            self._onscreen = True
            self._shown_at = time.monotonic()
            self._start_blur_watch_locked(win)
            self._notify_reshow(win)
            log.info("呼出 %s 小窗（复用已存在的窗口）", self.key)

    def _create_locked(self):
        import webview as wv

        feat = self._feature
        win = wv.create_window(
            feat.title, self._url, width=feat.width, height=feat.height,
            # 首帧就绪后交给 _force_topmost 显示，避免空白窗闪现。
            resizable=feat.resizable, on_top=True, hidden=True,
            frameless=bool(getattr(feat, "frameless", False)),
            # 整窗拖动会干扰终端选字，无边框窗只允许从页面指定区域拖动。
            easy_drag=False, shadow=bool(getattr(feat, "frameless", False)),
            js_api=self._js_api_factory())
        self._win = win
        wins = self._js_api_factory.feature_windows.setdefault(feat.key, [])
        wins.append(win)

        def _closed():
            with self._lock:
                if win in wins:
                    wins.remove(win)
                if self._win is win:
                    self._detach_locked()

        def _closing():
            # 销毁前已摘掉引用；另一个小窗即使同时创建也不会拦截这个旧窗。
            if self._win is win and self._load_timer is None:
                self.hide()
                return False

        def _loaded():
            self._finish_open(win)

        win.events.closed += _closed
        win.events.closing += _closing
        win.events.loaded += _loaded
        if win.events.loaded.is_set():
            self._show_loaded_locked(win)
            return
        timer = threading.Timer(self.LOAD_TIMEOUT, self._finish_open, (win, True))
        timer.daemon = True
        self._load_timer = timer
        timer.start()

    def _finish_open(self, win, timed_out=False):
        with self._lock:
            if self._win is not win or self._load_timer is None:
                return
            if not timed_out or win.events.loaded.is_set():
                self._cancel_load_locked()
                self._show_loaded_locked(win)
                return
            self._detach_locked()
        log.warning("%s 小窗在 %.0f 秒内未就绪，销毁后可重新呼出",
                    self.key, self.LOAD_TIMEOUT)
        self._destroy_win(win)

    def _show_loaded_locked(self, win):
        self._force_topmost(win)
        if getattr(self._feature, "frameless", False) and self._feature.resizable:
            hwnd = window_hwnd(win)
            if hwnd:
                from .win32 import install_frameless_resize
                install_frameless_resize(hwnd)
        self._onscreen = True
        self._shown_at = time.monotonic()
        self._start_blur_watch_locked(win)
        log.info("呼出 %s 小窗（新建窗口，页面已就绪）", self.key)

    def _cancel_blur_watch_locked(self):
        if self._blur_stop is not None:
            self._blur_stop.set()
            self._blur_stop = None

    def _start_blur_watch_locked(self, win):
        self._cancel_blur_watch_locked()
        if not self._dismiss_on_blur:
            return
        stop = threading.Event()
        self._blur_stop = stop
        shown_at = self._shown_at

        def _on_dismiss(reason: str):
            label = "点击窗外" if reason == "outside_click" else "失去焦点"
            log.info("%s：自动隐藏 %s 小窗", label, self.key)
            self.hide(session=shown_at)

        start_blur_watch(
            name=f"vigil-blur-{self.key}",
            get_hwnd=lambda: window_hwnd(win),
            on_dismiss=_on_dismiss,
            stop_event=stop,
            poll_sec=self.BLUR_POLL_SEC,
            grace_sec=self.BLUR_GRACE_SEC,
            shown_at=shown_at,
            get_foreground=lambda: _foreground_hwnd(),
            is_owned=lambda fg, own: _is_same_or_owned_hwnd(fg, own),
            is_mouse_down=lambda: _any_mouse_button_down(),
            get_cursor=lambda: _cursor_pos(),
            get_rect=lambda own: _window_rect(own),
        )

    def hide(self, *, paste_session=None, session=None) -> bool:
        """隐藏当前窗口并起超时销毁；没有窗口可隐藏时返回 False。

        剪贴板小窗若刚复制过，隐藏成功后在后台线程把焦点还给原窗口并
        发一次 Ctrl+V。合并结束或失焦自动隐藏时校验呼出代号，避免误关新一轮小窗。
        """
        with self._lock:
            win = self._win
            if win is None or self._load_timer is not None:
                return False
            expected = paste_session if paste_session is not None else session
            if expected is not None and (not self._onscreen or self._shown_at != expected):
                return False
            do_paste = self._feature.key == "clipboard" and (self._pending_paste or paste_session is not None)
            prev = self._prev_hwnd
            self._pending_paste = False
            self._cancel_blur_watch_locked()
            try:
                win.hide()
            except Exception:
                log.exception("隐藏 %s 小窗失败", self.key)
                return False
            self._onscreen = False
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
            self._detach_locked()
        if win is not None:
            self._destroy_win(win)

    def _detach_locked(self):
        # 热键可能与拆窗并发，先摘引用才能让下一次呼出安全地新建。
        self._win = None
        self._onscreen = False
        self._pending_paste = False
        self._cancel_blur_watch_locked()
        self._cancel_idle_locked()
        self._cancel_load_locked()

    def _cancel_load_locked(self):
        if self._load_timer is not None:
            self._load_timer.cancel()
            self._load_timer = None

    def _destroy_win(self, win):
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
        """隐藏超时：真销毁并回收 WebView2 渲染器；期间被呼出则让 show() 接管。"""
        with self._lock:
            if self._win is not win or self._idle is None:
                return          # 期间又被呼出了，不回收
            self._detach_locked()
        log.info("回收 %s 小窗（隐藏超过 %.0f 秒，释放 WebView2 渲染器）",
                 self.key, self.HIDE_TTL)
        self._destroy_win(win)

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
