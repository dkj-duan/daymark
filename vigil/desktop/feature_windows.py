"""热键功能小窗与主面板唤起：WebviewFeaturePopup / MainPanelPopup / PalettePopup。

小窗关闭走"隐藏复用"而不是销毁——pywebview 的 destroy 会连 WebView2 控制器
一起拆掉，下次呼出要全额重建，细节见 WebviewFeaturePopup。force_topmost
一律构造注入（生产传 desktop_win32._force_topmost）。
"""
import logging
import threading
import time

from .win32 import (
    _foreground_hwnd,
    _restore_focus_and_paste,
    _steal_foreground,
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

    # 同一方向的重复触发去抖：热键「刚开就又被关」时窗口会闪一下（用户看到的是
    # 一个空白/近黑的窗一闪而过）。RegisterHotKey 的热键在长按/连发、以及某些
    # 输入法或宏软件注入按键时会连发；两次「呼出」间隔小于这个阈值不可能是有意
    # 的 Quake 切换（人类连按不会这么快），按重复信号丢弃。
    # 只去抖同方向的「再次呼出」——hide→show（想立刻唤回）不受影响。
    DUP_SHOW_MS = 260

    def __init__(self, base_url, feature, js_api_factory, force_topmost):
        self._url = base_url.rstrip("/") + feature.path
        self._feature = feature
        self._js_api_factory = js_api_factory
        self._force_topmost = force_topmost
        self._win = None
        self._onscreen = False   # 热键 Quake 切换的在屏标志
        self._lock = threading.Lock()
        self._idle = None
        self._force_close = False
        self._shown_at = 0.0     # 上次「呼出」的单调时刻（同方向去抖用）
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
                # 热键再按一次 = 隐藏（Quake 式切换）：在屏时呼出即收起，
                # 会话在服务端保活，收起不影响运行中的终端。
                # 注意必须内联隐藏、不能调 self.hide()——它会同线程重入
                # 这把 _lock 直接死锁（热键线程冻结、窗口永远关不上）。
                if self._onscreen:
                    # 去抖：刚呼出就又来一发「呼出」＝热键连发/注入的重复信号，
                    # 不是用户想收起。直接忽略，否则窗口开一下就被关（闪黑窗）。
                    now = time.monotonic()
                    if (now - self._shown_at) * 1000.0 < self.DUP_SHOW_MS:
                        log.info("忽略 %s 小窗的重复呼出（间隔 %.0fms < %dms，防闪窗）",
                                 self.key, (now - self._shown_at) * 1000.0, self.DUP_SHOW_MS)
                        return
                    self._onscreen = False
                    try:
                        win.hide()
                    except Exception:
                        log.exception("隐藏 %s 小窗失败", self.key)
                    self._arm_idle_locked(win)
                    log.info("热键再按：隐藏 %s 小窗", self.key)
                    return
                self._cancel_idle_locked()
                try:  # 已打开/藏着：ShowWindow 由 _force_topmost 兜底，跨线程更可靠
                    win.show()
                except Exception as e:
                    log.debug("show() 唤起小窗失败（交给 _force_topmost 兜底）：%s", e)
                self._force_topmost(win)
                self._onscreen = True
                self._shown_at = time.monotonic()
                self._notify_reshow(win)
                log.info("呼出 %s 小窗（复用已存在的窗口）", self.key)
                return
            # 复用路径不碰 webview；只有真要新建窗口才 import（缺包时也只影响新建）
            import webview as wv
            windows_registry = self._js_api_factory.feature_windows
            self._force_close = False   # 新建的窗口要重新拦截 X（上一次的销毁标记不能带过来）
            win = wv.create_window(
                feat.title, self._url, width=feat.width, height=feat.height,
                resizable=feat.resizable, on_top=True,
                # 先隐藏创建、由 _force_topmost 在 WebView2 就绪后调 pywebview 的
                # show() 显示：可见创建的窗在首帧绘制前就已在屏上，用户看到的是一块
                # 空白/近黑的窗一闪（本文件顶注与 desktop_popup._place 都记着这个坑：
                # hidden 窗里 WebView2 渲染挂起，也绝不能靠原生 ShowWindow 显示）。
                hidden=True,
                frameless=bool(getattr(feat, "frameless", False)),
                # easy_drag 会把整窗都变成拖动区（终端里选字就废了）；无边框窗改由
                # 页面里标了 .pywebview-drag-region 的元素拖动，见前端的 .sshq-bar。
                easy_drag=False,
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
            self._onscreen = True
            self._shown_at = time.monotonic()
            log.info("呼出 %s 小窗（新建窗口，隐藏创建后由 _force_topmost 显示）", self.key)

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
        self._onscreen = False
        if do_paste:
            threading.Thread(
                target=_restore_focus_and_paste, args=(prev,),
                name="vigil-clipboard-paste", daemon=True).start()
        return True

    def destroy(self):
        """真正销毁（退出或超时回收时用）。"""
        with self._lock:
            win = self._win
            # 先摘掉引用再销毁：销毁与热键呼出并发时，show() 绝不能拿到
            # 一个正在拆的窗口去 show()/evaluate_js（会抛「窗口已销毁」）
            self._win = None
            self._force_close = True
            self._pending_paste = False
            self._cancel_idle_locked()
        if win is not None:
            self._destroy_win(win)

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
            self._idle = None
            self._win = None
            self._onscreen = False
            self._force_close = True
            self._pending_paste = False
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
