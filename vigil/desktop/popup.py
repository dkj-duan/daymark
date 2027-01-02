"""右上角桌面提醒弹窗。

scheduler 的提醒（待办到点 / 开发日志 / 监控告警）经 Notifier.dispatch 走到
DesktopPopupManager.notify：在鼠标所在显示器的工作区右上角弹出一个 pywebview
无边框小窗（加载前端 notify.html，渲染自绘提醒卡片，事件类型决定配色）。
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

log = logging.getLogger("vigil.desktop.popup")

POPUP_WIDTH = 368
POPUP_HEIGHT = 148
MARGIN = 18           # 距工作区右/上边缘的留白
GAP = 10              # 多条堆叠的纵向间隔
MAX_STACK = 4         # 同时最多几张卡片
AUTO_CLOSE_SECS = 7.0

# Win32 窗口样式常量：无任务栏图标 + 绝不抢占前台焦点/不打断输入法 + 始终置顶
_GWL_EXSTYLE = -20
_WS_EX_TOPMOST = 0x00000008
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_APPWINDOW = 0x00040000
_WS_EX_NOACTIVATE = 0x08000000
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020
_SWP_SHOWWINDOW = 0x0040
_SW_SHOWNA = 8
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWCP_ROUND = 2


def stack_layout(plan: list, margin: int = MARGIN, gap: int = GAP) -> list:
    """把 [(id, 宽, 高, (工作区右, 工作区上))] 按顺序排成各自右上角的一列。

    纯函数，便于单测。整列重算而不是只摆新来的那张，才能保证关闭/淘汰后
    下面的卡片立刻补位；尺寸还没量出来（渲染中）的条目直接跳过，它自己
    量完会再触发一次重排。跨屏时按各自工作区分组堆叠。
    返回 [(id, x, y, 宽, 高)]。
    """
    used: dict = {}
    out = []
    for popup_id, w, h, work in plan:
        if not w or not h or not work:
            continue
        right, top = work
        offset = used.get(work, 0)
        used[work] = offset + h + gap
        out.append((popup_id, int(right - w - margin), int(top + margin + offset),
                    int(w), int(h)))
    return out


def hash_target(link: str) -> str:
    """把通知链接归一成主窗可用的 hash 路由。

    Notifier 的 dashboard_url 拼出来的是完整地址（http://127.0.0.1:8686/#/todo），
    直接赋给 location.hash 会把整串 URL 塞进 hash、路由解析不到——只取 fragment；
    没有 fragment 的首页地址落到 "#/"。
    """
    raw = str(link or "").strip()
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return "#" + (parsed.fragment or "/")
    return raw


class NotifyPopupApi:
    """每张弹窗窗口各自的 js_api：前端点击/关闭/快捷动作时经 window.pywebview.api 调到这里。"""

    def __init__(self, manager, popup_id):
        self._manager = manager
        self._popup_id = popup_id

    def dismiss(self):
        self._manager.close(self._popup_id)

    def activate(self):
        self._manager.activate(self._popup_id)

    def run_action(self, action_id):
        return self._manager.run_action(self._popup_id, str(action_id or ""))

    def pause_timer(self):
        self._manager.pause_timer(self._popup_id)

    def resume_timer(self):
        self._manager.resume_timer(self._popup_id)


class DesktopPopupManager:
    def __init__(self, base_url, win_holder, focus_main=None):
        self._base_url = base_url.rstrip("/")
        self._win_holder = win_holder          # {"win": 主窗口或 None}
        self._focus_main = focus_main          # 唤回主面板的回调（desktop.py 注入）
        self._lock = threading.Lock()
        self._popups = []                      # [{"id", "win", "link", "timer"}]
        self._seq = 0

    # ---------- 对外入口 ----------

    def notify(self, title, body, link="", event="remind", actions=None):
        """给 Notifier 的回调。event: down/up/todo/remind/test，决定卡片配色。
        actions 可选传入 [{"id": "...", "label": "..."}]（最多 2 个轻量就地动作）。
        返回 True=弹窗已弹出；False=失败（调用方回退 Toast）。"""
        try:
            if actions is None:
                self._spawn(title, body, link, event)
            else:
                self._spawn(title, body, link, event, actions=actions)
            return True
        except Exception:
            log.exception("弹出桌面提醒失败")
            return False

    def close(self, popup_id):
        with self._lock:
            self._close_locked(popup_id)
        self._relayout()   # 下面那张立刻补上来，别在屏幕上留空洞

    def pause_timer(self, popup_id):
        """鼠标悬停卡片时暂停自动关闭倒计时，移出后继续。"""
        import time as _time
        with self._lock:
            e = self._find(popup_id)
            if e is None:
                return
            if e.get("timer"):
                e["timer"].cancel()
                e["timer"] = None
            deadline = float(e.get("deadline") or 0.0)
            rem = max(2.5, deadline - _time.monotonic()) if deadline else AUTO_CLOSE_SECS
            e["remaining"] = min(AUTO_CLOSE_SECS, rem)

    def resume_timer(self, popup_id):
        import time as _time
        with self._lock:
            e = self._find(popup_id)
            if e is None or e.get("timer") is not None:
                return
            rem = float(e.get("remaining") or 3.5)
            timer = threading.Timer(rem, self.close, (popup_id,))
            timer.daemon = True
            e["timer"] = timer
            e["deadline"] = _time.monotonic() + rem
        timer.start()

    def close_all(self):
        """退出前关掉全部提醒卡片。

        卡片也是 pywebview 窗口，算在 BrowserView.instances 里；主窗销毁时
        只要还有一张卡片在，Application.Exit 就不会触发（进程退不出去）。
        """
        with self._lock:
            ids = [e["id"] for e in self._popups]
        for popup_id in ids:
            self.close(popup_id)

    def _find(self, popup_id):
        """不加锁的查找，供已持锁或需要避免重入的地方使用（_lock 非可重入）。"""
        return next((e for e in self._popups if e["id"] == popup_id), None)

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
            target = hash_target(link) if link else ""
            if target:
                try:
                    win.evaluate_js(f"window.location.hash = {json.dumps(target)}")
                except Exception:
                    log.exception("弹窗跳转 %s 失败", target)

    def run_action(self, popup_id, action_id: str) -> bool:
        """执行提醒卡片上的轻量就地动作，无需强行切换当前全屏工作窗。"""
        act = str(action_id or "").strip()
        self.close(popup_id)
        if not act:
            return False
        if act.startswith("goto:"):
            target = hash_target(act[5:])
            win = (self._win_holder or {}).get("win")
            if win is not None:
                if self._focus_main:
                    try:
                        self._focus_main()
                    except Exception:
                        log.exception("唤回主面板失败")
                if target:
                    try:
                        win.evaluate_js(f"window.location.hash = {json.dumps(target)}")
                    except Exception:
                        log.exception("弹窗动作跳转 %s 失败", target)
            return True
        if act.startswith("todo_done:") or act.startswith("todo_snooze:"):
            import urllib.request
            tid = act.split(":", 1)[1].strip()
            if not tid.isdigit():
                return False
            try:
                if act.startswith("todo_done:"):
                    req = urllib.request.Request(
                        f"{self._base_url}/api/todos/{tid}/toggle",
                        data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
                else:
                    import time as _t
                    next_ms = int((_t.time() + 3600) * 1000)
                    body = json.dumps({"remind_at": next_ms}).encode("utf-8")
                    req = urllib.request.Request(
                        f"{self._base_url}/api/todos/{tid}",
                        data=body, headers={"Content-Type": "application/json"}, method="PUT")
                with urllib.request.urlopen(req, timeout=4):
                    pass
                return True
            except Exception as exc:
                log.warning("桌面提醒快捷动作失败（%s）：%s", act, exc)
                return False
        return False

    @staticmethod
    def _default_actions(event: str, link: str) -> list[dict]:
        """按事件与链接推导最多 2 个轻量动作按钮。"""
        import re as _re
        ev = str(event or "").strip().lower()
        target = hash_target(link)
        if ev == "todo":
            m = _re.search(r"[?&]focus=(\d+)", target)
            if m:
                tid = m.group(1)
                return [
                    {"id": f"todo_done:{tid}", "label": "✓ 完成"},
                    {"id": f"todo_snooze:{tid}", "label": "推迟 1h"},
                ]
        if ev == "down":
            return [{"id": "goto:#/ssh", "label": "SSH 排障"}]
        return []

    # ---------- 内部 ----------

    def _spawn(self, title, body, link, event="remind", actions=None):
        import inspect
        import webview

        eff_actions = list(actions)[:2] if isinstance(actions, list) else self._default_actions(event, link)
        with self._lock:
            while len(self._popups) >= MAX_STACK:  # 超出上限：关最旧
                self._close_locked(self._popups[0]["id"])
            self._seq += 1
            popup_id = f"notify-{self._seq}"
            qs_obj = {
                "title": (title or "提醒")[:120],
                "body": (body or "")[:400],
                "link": link or "",
                "event": str(event or "remind")[:32],
                "theme": self._main_theme(),
                "ttl": str(int(AUTO_CLOSE_SECS)),
            }
            if eff_actions:
                qs_obj["actions"] = json.dumps(eff_actions, ensure_ascii=False)
            params = urllib.parse.urlencode(qs_obj)
            # 提醒弹窗绝不抢键盘焦点：focus=False + 纯 Win32 WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
            # + SW_SHOWNA 无激活显示（严禁改 WinForms ShowInTaskbar 避免 RecreateHandle 毁掉 WebView2）。
            extra = {}
            if "focus" in inspect.signature(webview.create_window).parameters:
                extra["focus"] = False
            win = webview.create_window(
                "日迹提醒", f"{self._base_url}/static/notify.html?{params}",
                width=POPUP_WIDTH, height=POPUP_HEIGHT,
                resizable=False, frameless=True, on_top=True,
                hidden=True, js_api=NotifyPopupApi(self, popup_id),
                # 窗口底色跟随主题：内容渲染前/圆角边角处不再露白
                background_color="#16181d" if self._main_theme() == "dark" else "#ffffff",
                **extra)
            import time as _time
            entry = {
                "id": popup_id,
                "win": win,
                "link": link or "",
                "timer": None,
                "deadline": _time.monotonic() + AUTO_CLOSE_SECS,
                "remaining": AUTO_CLOSE_SECS,
            }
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
        """等提醒卡片渲染完，量卡片的高/宽与 devicePixelRatio。量不到返回 (None, 1, None)。

        宽度也要量：窗口尺寸必须贴着卡片走，卡片比窗口窄就会露出窗底白边
        （前端卡片自身 100% 铺满，这里是第二道保险）。
        """
        import time as _time
        deadline = _time.time() + timeout_secs
        while _time.time() < deadline:
            if not [e for e in self._popups if e.get("win") is win]:
                return None, 1, None  # 窗口已被关掉
            try:
                raw = win.evaluate_js(
                    "(function(){var n=document.querySelector('.notify-card');"
                    "if(!n)return '';"
                    "var r=n.getBoundingClientRect();"
                    "return Math.ceil(r.height) + '|' + window.devicePixelRatio"
                    " + '|' + Math.ceil(r.width);})()")
                if raw and str(raw).count("|") == 2:
                    h, dpr, w = str(raw).split("|")
                    if h.isdigit() and int(h) > 0:
                        # +2：边框余量
                        return (int(h) + 2, float(dpr or 1),
                                int(w) + 2 if w.isdigit() and int(w) > 0 else None)
            except Exception as e:
                log.debug("解析弹出窗截图尺寸失败（用原始尺寸）：%s", e)
            _time.sleep(0.1)
        return None, 1, None

    @staticmethod
    def _apply_stealth_styles(win, raw_hwnd: int) -> None:
        """隐藏任务栏图标、施加 WS_EX_NOACTIVATE（永不激活/不打断 IME）并开启 Win11 原生圆角阴影。

        严禁在窗口创建后修改 WinForms `form.ShowInTaskbar = False`：该属性会触发
        `Control.RecreateHandle()` 销毁底层 HWND，直接打断正在初始化或运行中的 WebView2
        控制器（导致 0x80004004 报错与弹窗不可见）。纯 Win32 `WS_EX_TOOLWINDOW` +
        清除 `WS_EX_APPWINDOW` 即可在不重建句柄的前提下彻底隐藏任务栏图标。
        """
        import ctypes

        u32 = ctypes.WinDLL("user32", use_last_error=False)
        hwnd = ctypes.c_void_p(raw_hwnd)
        # 64 位 Windows 必须走 GetWindowLongPtrW / SetWindowLongPtrW
        get_wl = getattr(u32, "GetWindowLongPtrW", u32.GetWindowLongW)
        set_wl = getattr(u32, "SetWindowLongPtrW", u32.SetWindowLongW)
        get_wl.argtypes = [ctypes.c_void_p, ctypes.c_int]
        get_wl.restype = ctypes.c_ssize_t
        set_wl.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
        set_wl.restype = ctypes.c_ssize_t
        u32.SetWindowPos.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
        ]
        u32.SetWindowPos.restype = ctypes.c_bool

        try:
            ex = int(get_wl(hwnd, _GWL_EXSTYLE))
            next_ex = (ex | _WS_EX_TOOLWINDOW | _WS_EX_NOACTIVATE | _WS_EX_TOPMOST) & ~_WS_EX_APPWINDOW
            if next_ex != ex:
                set_wl(hwnd, _GWL_EXSTYLE, next_ex)
                u32.SetWindowPos(
                    hwnd,
                    ctypes.c_void_p(-1),
                    0, 0, 0, 0,
                    _SWP_NOSIZE | _SWP_NOMOVE | _SWP_NOACTIVATE | _SWP_FRAMECHANGED,
                )
        except Exception as exc:
            log.debug("设置提醒弹窗无感扩展样式跳过：%s", exc)

        # Windows 11 原生硬件圆角 + DWM 柔和浮层阴影（Win10 上返回错误码自动忽略）
        try:
            dwm = ctypes.WinDLL("dwmapi", use_last_error=False)
            pref = ctypes.c_int(_DWMWCP_ROUND)
            dwm.DwmSetWindowAttribute(
                hwnd,
                ctypes.c_uint(_DWMWA_WINDOW_CORNER_PREFERENCE),
                ctypes.byref(pref),
                ctypes.sizeof(pref),
            )
        except Exception as exc:
            log.debug("设置提醒弹窗 Win11 圆角跳过：%s", exc)

    @staticmethod
    def _show_without_activate(win, raw_hwnd: int) -> None:
        """无感显示提醒窗口：走 Win32 ShowWindow(SW_SHOWNA) + 同步 WebView2 可见性，
        绝不调用 Form.Show()/Form.Activate()/ShowInTaskbar，零句柄重建、零焦点抢占、
        零输入法打断、零任务栏图标。"""
        import ctypes

        u32 = ctypes.WinDLL("user32", use_last_error=False)
        u32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        u32.ShowWindow.restype = ctypes.c_bool
        u32.SetWindowPos.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
        ]
        u32.SetWindowPos.restype = ctypes.c_bool
        hwnd = ctypes.c_void_p(raw_hwnd)
        form = getattr(win, "native", None)
        if form is not None:
            try:
                from System import Func, Type  # type: ignore

                def _silent_show():
                    # SW_SHOWNA(8) 在 Win32 内核层保证绝不激活窗口（即使同进程主窗正处前台）
                    u32.ShowWindow(hwnd, _SW_SHOWNA)
                    u32.SetWindowPos(
                        hwnd,
                        ctypes.c_void_p(-1),
                        0, 0, 0, 0,
                        _SWP_NOSIZE | _SWP_NOMOVE | _SWP_NOACTIVATE | _SWP_SHOWWINDOW,
                    )
                    browser = getattr(form, "browser", None)
                    wv = getattr(browser, "webview", None) if browser is not None else None
                    if wv is not None and not getattr(wv, "Visible", True):
                        wv.Visible = True

                if getattr(form, "InvokeRequired", False):
                    form.Invoke(Func[Type](_silent_show))
                else:
                    _silent_show()
                return
            except Exception as exc:
                log.debug("WinForms 无感显示降级到纯 Win32 SW_SHOWNA：%s", exc)
        # 兜底：纯 Win32 无激活显示，绝不退化到会抢焦点的 win.show()
        u32.ShowWindow(hwnd, _SW_SHOWNA)
        u32.SetWindowPos(
            hwnd,
            ctypes.c_void_p(-1),
            0, 0, 0, 0,
            _SWP_NOSIZE | _SWP_NOMOVE | _SWP_NOACTIVATE | _SWP_SHOWWINDOW,
        )

    def _place(self, popup_id):
        """等 WebView2 渲染就绪后把窗口无感摆到鼠标所在显示器工作区右上角（零焦点抢占、零任务栏图标、零输入法打断）。"""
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

        from .win32 import window_hwnd
        u32 = ctypes.WinDLL("user32", use_last_error=False)
        u32.MonitorFromPoint.restype = ctypes.c_void_p
        u32.GetMonitorInfoW.restype = ctypes.c_bool
        u32.GetWindowRect.restype = ctypes.c_bool
        for _ in range(400):  # 最多等 20 秒：覆盖 wv.start() 尚未执行的启动竞态
            if self._entry(popup_id) is None:
                return
            win = self._win_of(popup_id)
            raw = window_hwnd(win)
            if not raw:
                _time.sleep(0.05)
                continue
            # 先等 WebView2 完成初始化与卡片首帧渲染（此时窗口仍 hidden，不会露面也不进任务栏）
            height_css, dpr, width_css = self._content_metrics(win)
            if self._entry(popup_id) is None:
                return
            raw = window_hwnd(win) or raw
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
            if self._entry(popup_id) is None:
                return
            w = int((width_css or POPUP_WIDTH) * dpr)
            h = int(height_css * dpr) if height_css else rect.bottom - rect.top
            with self._lock:
                e = self._find(popup_id)
                if e is None:
                    return
                e["w"], e["h"] = w, h
                e["work"] = (mi.rcWork.right, mi.rcWork.top)
            # 先挂无任务栏 + NOACTIVATE 样式，再摆位，最后 SW_SHOWNA 无感亮出
            self._apply_stealth_styles(win, raw)
            self._relayout()
            if self._entry(popup_id) is None:
                return
            try:
                self._show_without_activate(win, raw)
            except Exception:
                log.exception("显示提醒弹窗失败")
                return
            return

    def _entry(self, popup_id):
        with self._lock:
            return self._find(popup_id)

    def _relayout(self):
        """按当前顺序把整列卡片重排到工作区右上角。

        新卡片插入、旧卡片关闭都要重跑：每张只在自己那一次摆位的话，
        关掉中间那张会在屏幕上留一个空洞，淘汰最旧那张则整列错位重叠。
        """
        import ctypes

        from .win32 import window_hwnd
        u32 = ctypes.WinDLL("user32", use_last_error=False)
        u32.SetWindowPos.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint,
        ]
        u32.SetWindowPos.restype = ctypes.c_bool
        with self._lock:
            plan = [(e["id"], e.get("w"), e.get("h"), e.get("work")) for e in self._popups]
        for popup_id, x, y, w, h in stack_layout(plan):
            win = self._win_of(popup_id)
            if win is None:
                continue
            raw = window_hwnd(win)
            if not raw:
                continue
            # NOACTIVATE：重排绝不抢焦点；HWND_TOPMOST 保持压过全屏程序
            u32.SetWindowPos(ctypes.c_void_p(raw), ctypes.c_void_p(-1), x, y, w, h, 0x0010)

    def _win_of(self, popup_id):
        entry = self._entry(popup_id)
        return entry["win"] if entry else None

    def _close_locked(self, popup_id):
        entry = next((e for e in self._popups if e["id"] == popup_id), None)
        if entry is None:
            return
        self._popups.remove(entry)
        if entry["timer"]:
            entry["timer"].cancel()
        try:
            entry["win"].destroy()
        except Exception as e:
            log.debug("销毁弹窗失败（收尾兜底）：%s", e)
