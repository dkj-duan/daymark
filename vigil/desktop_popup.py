"""右上角桌面提醒弹窗。

scheduler 的提醒（待办到点 / 开发日志 / 监控告警）经 Notifier.dispatch 走到
DesktopPopupManager.notify：在鼠标所在显示器的工作区右上角弹出一个 pywebview
无边框小窗（加载前端 notify.html，用 antd notification 渲染提醒卡片）。
设计约束：
- 不抢键盘焦点：SetWindowPos 一律带 SWP_NOACTIVATE，绝不 SetForegroundWindow；
- 多条纵向堆叠（上限 4 张，超出关最旧），10 秒自动销毁；
- 点击卡片 = 唤回主面板并跳到对应页面（activate）；关闭按钮 / Esc = 只关卡片；
- 全程吞异常只记日志——通知不允许拖垮调度器；
- pywebview 不可用（CLI/浏览器模式）时 Notifier 根本拿不到回调，自动回退
  原 PowerShell 系统 Toast。
"""
import json
import logging
import threading
import urllib.parse

log = logging.getLogger("vigil.desktop_popup")

POPUP_WIDTH = 400
POPUP_HEIGHT = 200
MARGIN = 16           # 距工作区右/上边缘的留白
GAP = 12              # 多条堆叠的纵向间隔
MAX_STACK = 4         # 同时最多几张卡片
AUTO_CLOSE_SECS = 10.0


class NotifyPopupApi:
    """每张弹窗窗口各自的 js_api：前端点击/关闭时经 window.pywebview.api 调到这里。"""

    def __init__(self, manager, popup_id):
        self._manager = manager
        self._popup_id = popup_id

    def dismiss(self):
        self._manager.close(self._popup_id)

    def activate(self):
        self._manager.activate(self._popup_id)


class DesktopPopupManager:
    def __init__(self, base_url, win_holder, focus_main=None):
        self._base_url = base_url.rstrip("/")
        self._win_holder = win_holder          # {"win": 主窗口或 None}
        self._focus_main = focus_main          # 唤回主面板的回调（desktop.py 注入）
        self._lock = threading.Lock()
        self._popups = []                      # [{"id", "win", "link", "timer"}]
        self._seq = 0

    # ---------- 对外入口 ----------

    def notify(self, title, body, link=""):
        """给 Notifier 的回调。返回 True=弹窗已弹出；False=失败（调用方回退 Toast）。"""
        try:
            self._spawn(title, body, link)
            return True
        except Exception:
            log.exception("弹出桌面提醒失败")
            return False

    def close(self, popup_id):
        with self._lock:
            self._close_locked(popup_id)

    def activate(self, popup_id):
        """点击卡片：关掉自己，唤回主面板并跳到对应页面。"""
        with self._lock:
            entry = next((e for e in self._popups if e["id"] == popup_id), None)
            link = entry["link"] if entry else ""
        self.close(popup_id)
        win = (self._win_holder or {}).get("win")
        if win is not None:
            if self._focus_main:
                try:
                    self._focus_main()
                except Exception:
                    log.exception("唤回主面板失败")
            if link:
                try:
                    win.evaluate_js(f"window.location.hash = {json.dumps(link)}")
                except Exception:
                    log.exception("弹窗跳转 %s 失败", link)

    # ---------- 内部 ----------

    def _spawn(self, title, body, link):
        import webview

        with self._lock:
            while len(self._popups) >= MAX_STACK:  # 超出上限：关最旧
                self._close_locked(self._popups[0]["id"])
            self._seq += 1
            popup_id = f"notify-{self._seq}"
            params = urllib.parse.urlencode({
                "title": (title or "提醒")[:120],
                "body": (body or "")[:400],
                "link": link or "",
                "theme": self._main_theme(),
            })
            win = webview.create_window(
                "日迹提醒", f"{self._base_url}/static/notify.html?{params}",
                width=POPUP_WIDTH, height=POPUP_HEIGHT,
                resizable=False, frameless=True, on_top=True,
                hidden=True, js_api=NotifyPopupApi(self, popup_id),
                # 窗口底色跟随主题：内容渲染前/圆角边角处不再露白
                background_color="#0f1115" if self._main_theme() == "dark" else "#ffffff")
            entry = {"id": popup_id, "win": win, "link": link or "", "timer": None}
            self._popups.append(entry)

        timer = threading.Timer(AUTO_CLOSE_SECS, self.close, (popup_id,))
        timer.daemon = True
        with self._lock:
            entry["timer"] = timer
        timer.start()
        threading.Thread(target=self._place, args=(popup_id,),
                         name=f"vigil-notify-place-{popup_id}", daemon=True).start()

    def _main_theme(self):
        """主窗口 localStorage 里的主题（弹窗底色/URL 参数用）。取不到按浅色。"""
        main_win = (self._win_holder or {}).get("win")
        if main_win is None:
            return ""
        try:
            return str(main_win.evaluate_js("localStorage.getItem('vigil_theme') || ''") or "")
        except Exception:
            return ""

    def _content_metrics(self, win, timeout_secs=4.0):
        """等 antd 卡片渲染完，量卡片高度与 devicePixelRatio。量不到返回 (None, 1)。"""
        import time as _time
        deadline = _time.time() + timeout_secs
        while _time.time() < deadline:
            if not [e for e in self._popups if e.get("win") is win]:
                return None, 1  # 窗口已被关掉
            try:
                raw = win.evaluate_js(
                    "(function(){var n=document.querySelector('.ant-notification-notice');"
                    "return n ? Math.ceil(n.getBoundingClientRect().height)"
                    " + '|' + window.devicePixelRatio : '';})()")
                if raw and "|" in str(raw):
                    h, dpr = str(raw).split("|", 1)
                    if h.isdigit() and int(h) > 0:
                        return int(h) + 2, float(dpr or 1)  # +2：边框余量
            except Exception:
                pass
            _time.sleep(0.1)
        return None, 1

    def _place(self, popup_id):
        """等句柄就绪后把窗口摆到鼠标所在显示器工作区右上角（Win32，不抢焦点）。

        注意必须走 pywebview 的 win.show() 显示：hidden 窗口里 WebView2 的渲染
        是挂起的，用原生 ShowWindow 直接显示的话控制器 IsVisible 不会被同步，
        窗口会永远是白屏（DOM 已加载但不绘制）。show() 可能短暂抢走前台焦点，
        显示后立刻把焦点还给之前的窗口。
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

        from .desktop import window_hwnd  # 函数级导入：desktop 只在 run_desktop 里 import 本模块
        u32 = ctypes.windll.user32
        # 句柄型返回值必须显式声明 c_void_p，否则 ctypes 按 c_int 截断（同 _force_topmost）
        u32.MonitorFromPoint.restype = ctypes.c_void_p
        u32.GetForegroundWindow.restype = ctypes.c_void_p
        u32.GetMonitorInfoW.restype = ctypes.c_bool
        u32.GetWindowRect.restype = ctypes.c_bool
        for _ in range(400):  # 最多等 20 秒：覆盖 wv.start() 尚未执行的启动竞态
            if self._entry(popup_id) is None:
                return  # 已被关掉（自动销毁/上限淘汰）
            win = self._win_of(popup_id)
            raw = window_hwnd(win)
            if not raw:
                _time.sleep(0.05)
                continue
            hwnd = ctypes.c_void_p(raw)
            # 等卡片渲染完，把窗口精确缩到卡片高度：固定高度会在卡片下方留
            # 一大块空白；pywebview 的 resize() 对无边框窗口会多加标题栏高度，
            # 所以这里直接用 SetWindowPos 设物理像素（高 × devicePixelRatio）
            height_css, dpr = self._content_metrics(win)
            if self._entry(popup_id) is None:
                return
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
            index = self._index_of(popup_id)
            if index < 0:
                return
            w = int(POPUP_WIDTH * dpr)
            h = int(height_css * dpr) if height_css else rect.bottom - rect.top
            x = mi.rcWork.right - w - MARGIN
            y = mi.rcWork.top + MARGIN + index * (h + GAP)
            # 趁窗口还藏着先摆好位 + 设尺寸 + 压 TOPMOST（NOACTIVATE，不碰可见性）
            u32.SetWindowPos(hwnd, ctypes.c_void_p(-1), x, y, w, h,
                             0x0010)  # NOACTIVATE
            if self._entry(popup_id) is None:
                return  # 摆位期间被关掉
            fg = u32.GetForegroundWindow()
            try:
                win.show()  # pywebview 显示：同步 WebView2 可见性，渲染真正开始
            except Exception:
                log.exception("显示提醒弹窗失败")
                return
            # show() 内部用 SW_SHOW 会激活窗口；补一次 NOACTIVATE 置顶，再把焦点还给原窗口
            u32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0,
                             0x0001 | 0x0002 | 0x0010)  # NOSIZE|NOMOVE|NOACTIVATE
            if fg and fg != raw:
                cur_tid = ctypes.windll.kernel32.GetCurrentThreadId()
                fg_tid = u32.GetWindowThreadProcessId(ctypes.c_void_p(fg), None)
                if fg_tid and fg_tid != cur_tid and u32.AttachThreadInput(cur_tid, fg_tid, True):
                    try:
                        u32.SetForegroundWindow(ctypes.c_void_p(fg))
                    finally:
                        u32.AttachThreadInput(cur_tid, fg_tid, False)
                else:
                    u32.SetForegroundWindow(ctypes.c_void_p(fg))
            return

    def _entry(self, popup_id):
        with self._lock:
            return next((e for e in self._popups if e["id"] == popup_id), None)

    def _win_of(self, popup_id):
        entry = self._entry(popup_id)
        return entry["win"] if entry else None

    def _index_of(self, popup_id):
        with self._lock:
            for i, e in enumerate(self._popups):
                if e["id"] == popup_id:
                    return i
            return -1

    def _close_locked(self, popup_id):
        entry = next((e for e in self._popups if e["id"] == popup_id), None)
        if entry is None:
            return
        self._popups.remove(entry)
        if entry["timer"]:
            entry["timer"].cancel()
        try:
            entry["win"].destroy()
        except Exception:
            pass
