"""桌面端 Win32 辅助：句柄读取、前台抢焦点、置顶居中、关窗自动粘贴。

涉及 user32/kernel32 的函数都留了 u32/k32/sleep 注入参数，供单元测试打假件。
"""
import logging
import os
import threading
import time

log = logging.getLogger("vigil.desktop")

# 程序自身合成按键的时刻（monotonic）。小窗抢前台会点一下 Alt、剪贴板回粘会点
# Ctrl+V，这些注入事件同样会进低级键盘钩子与 RegisterHotKey 的判定：如果用户刚好
# 在打字（比如敲 s），就会凑出 Ctrl+Alt+S 这类组合，把热键小窗「自己」弹出来
# （真实反馈：没按热键却闪出黑色终端小窗）。这里记一笔，供 hotkey/_fire 与
# 双击钩子忽略紧随其后的「非用户本意」触发。
_synthetic_at = 0.0


def note_synthetic_input():
    """标记：刚刚注入了合成按键。"""
    global _synthetic_at
    _synthetic_at = time.monotonic()


def synthetic_input_age_ms():
    """距上次合成按键的毫秒数；从未注入返回一个很大的值。"""
    if not _synthetic_at:
        return float("inf")
    return (time.monotonic() - _synthetic_at) * 1000.0


def synthetic_input_recently(ms=350.0) -> bool:
    """最近的合成按键是否近到可能污染热键判定。"""
    return synthetic_input_age_ms() < ms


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
                log.debug("窗口句柄 %s 转换失败，尝试其他转换方式", name, exc_info=True)
                continue
    return None


def _dpi_for_monitor(hmon) -> int:
    """该显示器的有效 DPI（96=100%，120=125%…）。

    优先 shcore.GetDpiForMonitor（PMv2 下每个屏可能不同），
    失败退 GetDpiForSystem，再退 96。
    """
    try:
        import ctypes
        dpi_x = ctypes.c_uint(0)
        dpi_y = ctypes.c_uint(0)
        hr = ctypes.windll.shcore.GetDpiForMonitor(
            ctypes.c_void_p(hmon), 0,  # MDT_EFFECTIVE_DPI
            ctypes.byref(dpi_x), ctypes.byref(dpi_y))
        if hr == 0 and dpi_x.value:
            return int(dpi_x.value)
    except Exception as e:   # noqa: BLE001 - 老系统无 shcore 导出
        log.debug("shcore 取 DPI 失败（回落旧 API）：%s", e)
    try:
        import ctypes
        d = ctypes.windll.user32.GetDpiForSystem()
        if d and int(d) > 0:
            return int(d)
    except Exception as e:   # noqa: BLE001
        log.debug("GetDpiForSystem 失败（用默认缩放）：%s", e)
    return 96


def _monitor_work_area_logical(hwnd=None) -> tuple[int, int, int, int]:
    """返回显示器工作区的逻辑坐标 (left, top, width, height)；失败返回 (0, 0, 0, 0)。

    传入 hwnd 时取窗口所在屏；否则取鼠标所在屏。"""
    if os.name != "nt":
        return 0, 0, 0, 0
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
        if hwnd:
            u32.MonitorFromWindow.restype = ctypes.c_void_p
            mon = u32.MonitorFromWindow(ctypes.c_void_p(int(hwnd)), 2)
        else:
            u32.MonitorFromPoint.restype = ctypes.c_void_p
            pt = POINT()
            u32.GetCursorPos(ctypes.byref(pt))
            mon = u32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
        mi = MONITORINFO()
        mi.cbSize = ctypes.sizeof(MONITORINFO)
        if not mon or not u32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(mi)):
            return 0, 0, 0, 0
        work = mi.rcWork
        dpi = _dpi_for_monitor(mon)
        return (
            int(work.left * 96 / dpi),
            int(work.top * 96 / dpi),
            int((work.right - work.left) * 96 / dpi),
            int((work.bottom - work.top) * 96 / dpi),
        )
    except Exception:
        log.debug("读取显示器逻辑工作区失败", exc_info=True)
        return 0, 0, 0, 0


def cursor_work_area_logical() -> tuple[int, int, int, int]:
    """鼠标所在显示器工作区的逻辑坐标 (left, top, width, height)。"""
    return _monitor_work_area_logical(None)


def window_work_area_logical(hwnd) -> tuple[int, int, int, int]:
    """指定窗口所在显示器工作区的逻辑坐标 (left, top, width, height)。"""
    return _monitor_work_area_logical(hwnd)


def _center_xy(width: int, height: int):
    """主窗口在鼠标所在显示器工作区居中的左上角坐标；失败返回 (None, None)。

    pywebview 不传 x/y 时 Windows 会用级联默认位置，启动看起来“没居中”；
    这里在 create_window 前算好坐标，与小窗 _force_topmost 的居中口径一致。

    单位（2026-10 真踩）：GetMonitorInfo 的 rcWork 在 PMv2 进程返回**物理像素**，
    而窗体 width/height（以及 x/y）是**逻辑像素**——>100% 缩放下直接拿物理
    工作区减逻辑宽高会把窗口算得偏右/偏下，必须先按该显示器 DPI 换算。
    """
    work_l, work_t, work_w, work_h = cursor_work_area_logical()
    if work_w <= 0 or work_h <= 0:
        return None, None
    x = work_l + (work_w - width) // 2
    y = work_t + (work_h - height) // 2
    return x, y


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


def set_caption_title(win, title: str = "日迹 Daymark") -> bool:
    """给主窗原生标题栏写回品牌名（保留系统窗口图标）。

    标题栏是 Windows 原生绘制的，CSS 改不到；创建窗口时仍用空串避免启动
    闪出默认标题，loaded/shown 事件里再调用这里写回「日迹 Daymark」
    （2026-11-13 用户口径：只显示一个图标太单调）。
    事件回调可能不在 GUI 线程，WinForms 属性要用 Invoke 回国 UI 线程。
    无边框主窗没有可见标题栏，但 native.Text 仍是任务栏 / Alt+Tab 的窗口名，
    所以同样要写。
    """
    native = getattr(win, "native", None)
    if native is None:
        return False

    def apply():
        native.ShowIcon = True
        native.Text = str(title or "")

    try:
        if getattr(native, "InvokeRequired", False):
            from System import Action
            native.Invoke(Action(apply))
        else:
            apply()
        return True
    except Exception:  # noqa: BLE001 - 非 Windows / 窗口已销毁时保留默认标题栏
        log.warning("设置主窗口标题栏品牌失败（保留默认标题栏）", exc_info=True)
        return False


# ── 无边框主窗：边缘缩放（WM_NCHITTEST 子类）─────────────────────────────
# FormBorderStyle.None 没有原生缩放边框；主窗必须能拖边改尺寸，只能自己
# 在 WndProc 里对窗口矩形边缘返回 HTLEFT/HTRIGHT/…（WinForms 限制，AGENTS 同口径）。
# 标题栏区域保持 HTCLIENT，交给页面自己接拖动/按钮——返回 HTCAPTION 会让
# HTML 按钮收不到鼠标。
_RESIZE_BORDER_PX = 6
_resize_procs: dict = {}   # hwnd -> 原 WndProc 指针（防 GC / 还原）
_resize_cbs: dict = {}     # hwnd -> 回调对象（必须钉住，否则被 GC 后窗口消息炸）

# WM_NCHITTEST 命中码（与 winuser.h 一致）
HTCLIENT = 1
HTLEFT, HTRIGHT = 10, 11
HTTOP, HTTOPLEFT, HTTOPRIGHT = 12, 13, 14
HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT = 15, 16, 17


def _maximized_workarea_bounds(monitor_rect, work_rect):
    """返回相对显示器原点的最大化位置与工作区尺寸（排除任务栏）。"""
    left, top, right, bottom = monitor_rect
    work_left, work_top, work_right, work_bottom = work_rect
    return ((work_left - left, work_top - top),
            (work_right - work_left, work_bottom - work_top))


def _apply_maximized_workarea(user32, hwnd, lparam):
    """让无边框窗口最大化到当前显示器工作区，避免覆盖 Windows 任务栏。"""
    import ctypes
    from ctypes import wintypes

    class _Point(ctypes.Structure):
        _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

    class _Rect(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class _MonitorInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", _Rect),
                    ("rcWork", _Rect), ("dwFlags", wintypes.DWORD)]

    class _MinMaxInfo(ctypes.Structure):
        _fields_ = [("ptReserved", _Point), ("ptMaxSize", _Point),
                    ("ptMaxPosition", _Point), ("ptMinTrackSize", _Point),
                    ("ptMaxTrackSize", _Point)]

    try:
        user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.MonitorFromWindow.restype = ctypes.c_void_p
        user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p,
                                           ctypes.POINTER(_MonitorInfo)]
        user32.GetMonitorInfoW.restype = wintypes.BOOL
        monitor = user32.MonitorFromWindow(hwnd, 2)  # MONITOR_DEFAULTTONEAREST
        info = _MonitorInfo()
        info.cbSize = ctypes.sizeof(_MonitorInfo)
        if not monitor or not user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            log.warning("读取最大化显示器工作区失败，系统将使用默认窗口区域")
            return False
        monitor_rect = info.rcMonitor
        work_rect = info.rcWork
        pos, size = _maximized_workarea_bounds(
            (monitor_rect.left, monitor_rect.top,
             monitor_rect.right, monitor_rect.bottom),
            (work_rect.left, work_rect.top, work_rect.right, work_rect.bottom),
        )
        bounds = ctypes.cast(lparam, ctypes.POINTER(_MinMaxInfo)).contents
        bounds.ptMaxPosition.x, bounds.ptMaxPosition.y = pos
        bounds.ptMaxSize.x, bounds.ptMaxSize.y = size
        return True
    except Exception:  # noqa: BLE001 - 读取失败时保留系统默认最大化行为
        log.warning("设置最大化工作区失败，保留系统默认窗口区域", exc_info=True)
        return False


def _enable_frameless_resize_style(user32, hwnd, get_ptr, set_ptr):
    """恢复无边框 Form 被清掉的系统缩放样式。"""
    import ctypes
    from ctypes import wintypes

    style_index = -16  # GWL_STYLE
    thick_frame = 0x00040000  # WS_THICKFRAME
    window = wintypes.HWND(hwnd)
    style = int(get_ptr(window, style_index) or 0)
    if style & thick_frame:
        return True
    ctypes.set_last_error(0)
    previous_style = set_ptr(window, style_index,
                             ctypes.c_void_p(style | thick_frame))
    style_error = ctypes.get_last_error()
    if previous_style is None and style_error:
        raise ctypes.WinError(style_error)
    if user32.SetWindowPos(window, None, 0, 0, 0, 0,
                           0x0001 | 0x0002 | 0x0004 | 0x0020):
        return True
    log.warning("应用主窗缩放样式失败（WinError %d）", ctypes.get_last_error())
    return False


def _nchittest_hit(x: int, y: int, rect, border: int, maximized: bool = False) -> int:
    """按光标屏幕坐标与窗口矩形算 WM_NCHITTEST 返回值（纯函数，可单测）。

    rect = (left, top, right, bottom)；maximized 时恒 HTCLIENT（与系统一致）。
    border 已按当前 DPI 换算成物理像素。
    """
    if maximized:
        return HTCLIENT
    left, top, right, bottom = rect
    on_left = x <= left + border
    on_right = x >= right - border
    on_top = y <= top + border
    on_bottom = y >= bottom - border
    if on_top and on_left:
        return HTTOPLEFT
    if on_top and on_right:
        return HTTOPRIGHT
    if on_bottom and on_left:
        return HTBOTTOMLEFT
    if on_bottom and on_right:
        return HTBOTTOMRIGHT
    if on_left:
        return HTLEFT
    if on_right:
        return HTRIGHT
    if on_top:
        return HTTOP
    if on_bottom:
        return HTBOTTOM
    return HTCLIENT


def _dpi_scale(hwnd) -> float:
    """取窗口当前 DPI 相对 96 的倍数（1.0 = 100% 缩放）。"""
    try:
        import ctypes
        dpi = ctypes.windll.user32.GetDpiForWindow(int(hwnd))
        if dpi and int(dpi) > 0:
            return int(dpi) / 96.0
    except Exception as _exc:  # noqa: BLE001 - 旧系统无 GetDpiForWindow
        log.debug("忽略非致命异常（%s）", _exc)
    return 1.0


def install_frameless_resize(hwnd, border: int = _RESIZE_BORDER_PX) -> bool:
    """给无边框窗口装边缘缩放命中；失败返回 False（保留可启动，只是拖不了边）。"""
    if not hwnd or os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        # 私有绑定：绝不能改 windll.user32 的全局 argtypes——那是整进程共享的，
        # _poll 等处用自定义 RECT + byref 会被 POINTER(wintypes.RECT) 的类型检查
        # 打回（2026-11-26 真机：ArgumentError expected LP_RECT …）。
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        GWLP_WNDPROC = -4
        WM_NCHITTEST = 0x0084
        WM_GETMINMAXINFO = 0x0024
        WM_DESTROY = 0x0002

        # 64 位下必须钉 restype/argtypes：默认 c_int 会把句柄/函数指针截成 32 位
        # （GetWindowLongPtrW 截断后 CallWindowProc 必炸或静默走错 proc）。
        try:
            get_ptr = user32.GetWindowLongPtrW
            set_ptr = user32.SetWindowLongPtrW
        except AttributeError:
            get_ptr, set_ptr = user32.GetWindowLongW, user32.SetWindowLongW
        get_ptr.argtypes = [wintypes.HWND, ctypes.c_int]
        get_ptr.restype = ctypes.c_void_p
        set_ptr.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        set_ptr.restype = ctypes.c_void_p
        user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND,
                                           ctypes.c_uint, wintypes.WPARAM,
                                           wintypes.LPARAM]
        user32.CallWindowProcW.restype = ctypes.c_ssize_t
        user32.IsZoomed.argtypes = [wintypes.HWND]
        user32.IsZoomed.restype = wintypes.BOOL
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND,
                                        ctypes.c_int, ctypes.c_int,
                                        ctypes.c_int, ctypes.c_int, wintypes.UINT]
        user32.SetWindowPos.restype = wintypes.BOOL

        hwnd_i = int(hwnd)
        if hwnd_i in _resize_procs:
            return True

        # FormBorderStyle.None 会清掉 WS_THICKFRAME，影响拖边缩放和任务栏区域。
        if not _enable_frameless_resize_style(user32, hwnd_i, get_ptr, set_ptr):
            return False

        orig = get_ptr(wintypes.HWND(hwnd_i), GWLP_WNDPROC)
        if not orig:
            return False

        WM_DPICHANGED = 0x02E0

        @ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND,
                            ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM)
        def _proc(h, msg, wparam, lparam):
            if msg == WM_GETMINMAXINFO:
                result = user32.CallWindowProcW(orig, h, msg, wparam, lparam)
                _apply_maximized_workarea(user32, h, lparam)
                return result
            if msg == WM_DPICHANGED:
                # DPI 变化（移屏 / 系统缩放调整）：先放行给原 WndProc
                # （WinForms/WebView2 自己也处理），再按 DPI 比例校正窗口尺寸。
                # 不用系统建议矩形——无边框窗 + WinForms 下它可能给出错误高度
                # （2026-12 真机：窗口塌成一条）；改为读当前矩形 × DPI 比例。
                result = user32.CallWindowProcW(orig, h, msg, wparam, lparam)
                try:
                    if not user32.IsZoomed(h):
                        old_dpi = wparam & 0xFFFF
                        new_dpi = (wparam >> 16) & 0xFFFF
                        if old_dpi > 0 and new_dpi > 0 and old_dpi != new_dpi:
                            ratio = new_dpi / old_dpi
                            rect = wintypes.RECT()
                            user32.GetWindowRect(h, ctypes.byref(rect))
                            cur_w = rect.right - rect.left
                            cur_h = rect.bottom - rect.top
                            new_w = int(round(cur_w * ratio))
                            new_h = int(round(cur_h * ratio))
                            # 最小尺寸保护：别把窗口缩成一条
                            if new_w >= 400 and new_h >= 300:
                                user32.SetWindowPos(
                                    h, None,
                                    rect.left, rect.top, new_w, new_h,
                                    0x0004 | 0x0010,  # SWP_NOZORDER | SWP_NOACTIVATE
                                )
                except Exception:  # noqa: BLE001 - 失败保留原尺寸，不打断消息
                    log.debug("WM_DPICHANGED 处理失败", exc_info=True)
                return result
            if msg == WM_NCHITTEST:
                try:
                    rect = wintypes.RECT()
                    user32.GetWindowRect(h, ctypes.byref(rect))
                    # WM_NCHITTEST 的 lparam 低/高字是**屏幕坐标**（MSDN），
                    # 直接与 GetWindowRect 比；不要再 ClientToScreen（会二次偏移）
                    x = ctypes.c_short(lparam & 0xFFFF).value
                    y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                    # 边框按当前 DPI 换算：150% 缩放时 6 逻辑 px → 9 物理 px
                    scaled_border = max(4, int(round(border * _dpi_scale(h))))
                    return _nchittest_hit(
                        x, y,
                        (rect.left, rect.top, rect.right, rect.bottom),
                        scaled_border,
                        maximized=bool(user32.IsZoomed(h)),
                    )
                except Exception:  # noqa: BLE001 - 判定失败退回客户区，不打断消息
                    log.debug("无边框缩放命中判定失败", exc_info=True)
                return HTCLIENT
            if msg == WM_DESTROY:
                _resize_procs.pop(int(h), None)
                _resize_cbs.pop(int(h), None)
            return user32.CallWindowProcW(orig, h, msg, wparam, lparam)

        # 先钉回调再子类化，避免中间被 GC。
        # cast 的第二参必须是指针类型：c_ssize_t 会 TypeError（2026-11-26 真机日志），
        # SetWindowLongPtrW 收 LONG_PTR，用 c_void_p 传函数指针。
        # user32 与 _proc 一起钉在 _resize_cbs，防止 WinDLL 被 GC 后消息里用到死库。
        proc_ptr = ctypes.cast(_proc, ctypes.c_void_p)
        _resize_cbs[hwnd_i] = (_proc, user32)
        _resize_procs[hwnd_i] = orig
        previous = None
        try:
            ctypes.set_last_error(0)
            previous = set_ptr(wintypes.HWND(hwnd_i), GWLP_WNDPROC, proc_ptr)
        finally:
            if not previous:
                _resize_procs.pop(hwnd_i, None)
                _resize_cbs.pop(hwnd_i, None)
        if not previous:
            log.warning("安装无边框缩放回调失败（WinError %d）", ctypes.get_last_error())
            return False
        return True
    except Exception:  # noqa: BLE001 - 非 Windows / 权限不足：主窗仍可用，只是不能拖边
        log.warning("安装无边框缩放失败（窗口仍可使用）", exc_info=True)
        return False


def is_window_zoomed(hwnd) -> bool:
    """窗口是否处于最大化（IsZoomed）；取不到句柄返回 False。"""
    if not hwnd or os.name != "nt":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.user32.IsZoomed(int(hwnd)))
    except Exception:  # noqa: BLE001
        return False


def post_close(win) -> bool:
    """从任意线程请求关闭窗口（WM_CLOSE），不经过 pywebview 的 Control.Invoke。

    Window.destroy() 靠 Invoke 把关闭投给 GUI 线程；消息泵已退出/正在退出时
    Invoke 会永久阻塞。退出路径需要一条不依赖消息泵**投递**的兜底：WM_CLOSE
    由 WinForms 自己在泵里处理，同样会走 closing 事件（quitting 标记已置位时放行）。
    """
    hwnd = window_hwnd(win)
    if not hwnd:
        return False
    try:
        import ctypes
        return bool(ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0))  # WM_CLOSE
    except Exception:  # noqa: BLE001 - 非 Windows / 句柄失效按失败返回
        log.debug("PostMessage(WM_CLOSE) 失败", exc_info=True)
        return False


# ── 原生标题栏深浅（DWM immersive dark mode）─────────────────────────────
# 标题栏是 Windows 画的，页面 CSS 令牌管不到：浅色主题下是白条，深色主题下
# 如果不设这个属性就**还是白条**（真实反馈：深色模式"上面的工具条不会变"）。
# 只能通过 DwmSetWindowAttribute 告诉 DWM。属性号 20 是 20H1+，更老的 build 用 19。
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19
# Win11 起还能直接给标题栏/文字/边框上色——不加这三条的话系统给的是近黑色，
# 比项目深色底（--bg #181818）更黑，看着就不是一套（真实反馈："窗口更黑"）。
_DWMWA_BORDER_COLOR = 34
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36
# Win11 DWM 默认自适应边框：避免对 WinForms/WebView2 客户端与原生标题栏接缝处
# 绘出 2px -> 1px 的实色边框阶梯（左右边缘会出现明显错位）。
_DWMWA_COLOR_DEFAULT = 0xFFFFFFFF


def _colorref(hex_color: str):
    """'#RRGGBB' → COLORREF(0x00BBGGRR)；不合法返回 None。"""
    s = str(hex_color or "").strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except ValueError:
        return None
    return (b << 16) | (g << 8) | r


def _dwm_set(hwnd, attr: int, value: int) -> bool:
    import ctypes
    from ctypes import wintypes

    v = ctypes.c_uint(value)
    try:
        res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
            wintypes.HWND(hwnd), ctypes.c_uint(attr), ctypes.byref(v), ctypes.sizeof(v),
        )
    except Exception:  # noqa: BLE001 - 属性号不被支持
        return False
    return res == 0


def set_titlebar_theme(hwnd, dark: bool, caption: str = "", text: str = "", border: str = "") -> bool:
    """把某个窗口的原生标题栏切成深/浅色（尽量连颜色也对齐项目令牌）。

    `caption`/`text`/`border` 是 `#RRGGBB`：Win11 支持就直接上色，让标题栏和
    `--bg` 一致；Win10 只认 immersive dark（近黑），此时退化成系统深色。
    非 Windows 或调用失败返回 False。
    """
    if not hwnd:
        return False
    try:
        ok = False
        for attr in (_DWMWA_USE_IMMERSIVE_DARK_MODE, _DWMWA_USE_IMMERSIVE_DARK_MODE_OLD):
            if _dwm_set(hwnd, attr, 1 if dark else 0):
                ok = True
                break
        for hex_color, attr in ((caption, _DWMWA_CAPTION_COLOR),
                                (text, _DWMWA_TEXT_COLOR)):
            ref = _colorref(hex_color)
            if ref is not None:
                ok = _dwm_set(hwnd, attr, ref) or ok
        border_ref = _colorref(border)
        if border_ref is not None:
            ok = _dwm_set(hwnd, _DWMWA_BORDER_COLOR, border_ref) or ok
        else:
            ok = _dwm_set(hwnd, _DWMWA_BORDER_COLOR, _DWMWA_COLOR_DEFAULT) or ok
        return ok
    except Exception:  # noqa: BLE001 - 非 Windows / ctypes 不可用
        log.debug("设置标题栏主题失败 hwnd=%s dark=%s", hwnd, dark, exc_info=True)
        return False


def apply_theme_to_windows(theme: str, colors: dict | None = None) -> int:
    """把主题应用到**所有已打开的窗口**的原生标题栏，返回处理成功的窗口数。

    `colors` 形如 `{"caption": "#181818", "text": "#e8e8e8", "border": "#2e2e2e"}`
    （前端从 CSS 令牌里读出来，保证标题栏与页面同一套颜色）。
    浏览器模式（没有 pywebview）直接返回 0，调用方不需要分支。
    """
    dark = str(theme or "").strip().lower() == "dark"
    c = colors or {}
    try:
        import webview  # 只在桌面模式存在
    except Exception:  # noqa: BLE001
        return 0
    done = 0
    try:
        windows = list(getattr(webview, "windows", None) or [])
    except Exception:  # noqa: BLE001
        return 0
    for win in windows:
        if set_titlebar_theme(window_hwnd(win), dark,
                              caption=str(c.get("caption") or ""),
                              text=str(c.get("text") or ""),
                              border=str(c.get("border") or "")):
            done += 1
    return done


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


def _focus_webview_child(raw):
    """把 Win32 键盘焦点显式设到 WebView2 的子控件（Chrome_WidgetWin_*）。

    顶层窗抢到前台 ≠ 浏览器控件有键盘焦点：hide→show 复用后 WebView2
    的焦点会丢，按键停在顶层窗不进页面——页面的键盘监听（Esc/空格/
    打字）全部哑掉（2026-10-25 文件预览窗真机：第一次新建好用（初始化
    自带焦点），复用后全失灵）。跨线程 SetFocus 必须 AttachThreadInput
    借前台线程的输入队列。失败静默——最坏退回「点一下窗口才有焦点」。"""
    if os.name != "nt":
        return
    import ctypes
    u32 = ctypes.windll.user32
    k32 = ctypes.windll.kernel32
    try:
        found = []

        @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
        def _cb(hwnd_child, _lparam):
            buf = ctypes.create_unicode_buffer(64)
            u32.GetClassNameW(ctypes.c_void_p(hwnd_child), buf, 64)
            if buf.value.startswith("Chrome_WidgetWin"):
                found.append(hwnd_child)
                return 0            # 找到即停
            return 1
        EnumChildWindows = u32.EnumChildWindows
        EnumChildWindows.argtypes = [ctypes.c_void_p,
                                     type(_cb), ctypes.c_void_p]
        EnumChildWindows(ctypes.c_void_p(raw), _cb, None)
        if not found:
            return
        fg = u32.GetForegroundWindow()
        fg_tid = u32.GetWindowThreadProcessId(ctypes.c_void_p(fg), None) if fg else 0
        cur_tid = k32.GetCurrentThreadId()
        attached = bool(fg_tid and fg_tid != cur_tid
                        and u32.AttachThreadInput(cur_tid, fg_tid, True))
        try:
            u32.SetFocus(ctypes.c_void_p(found[0]))
        finally:
            if attached:
                u32.AttachThreadInput(cur_tid, fg_tid, False)
    except Exception:
        log.debug("WebView2 子控件聚焦失败（键盘可能需要点一下窗口）", exc_info=True)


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


def _is_same_or_owned_hwnd(fg_hwnd, own_hwnd) -> bool:
    """判断前台窗口是否是本窗口或其自有弹窗/子窗口。"""
    if not fg_hwnd or not own_hwnd:
        return False
    try:
        fg = int(fg_hwnd)
        own = int(own_hwnd)
    except (TypeError, ValueError):
        return False
    if fg == own:
        return True
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        # 使用私有 WinDLL 实例，避免污染 windll.user32 全局 argtypes
        u32 = ctypes.WinDLL("user32", use_last_error=False)
        u32.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
        u32.GetAncestor.restype = ctypes.c_void_p
        u32.GetWindow.argtypes = [wintypes.HWND, ctypes.c_uint]
        u32.GetWindow.restype = ctypes.c_void_p
        root_owner = u32.GetAncestor(wintypes.HWND(fg), 3)  # GA_ROOTOWNER
        if root_owner and int(root_owner) == own:
            return True
        owner = u32.GetWindow(wintypes.HWND(fg), 4)         # GW_OWNER
        return bool(owner and int(owner) == own)
    except Exception:
        log.debug("校验窗口归属失败 fg=%s own=%s", fg_hwnd, own_hwnd, exc_info=True)
        return False


def _any_mouse_button_down() -> bool:
    """当前是否有鼠标左/右/中键处于按下状态（用于检测点击窗外）。"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        u32 = ctypes.windll.user32
        return any(bool(u32.GetAsyncKeyState(vk) & 0x8000) for vk in (0x01, 0x02, 0x04))
    except Exception:
        log.debug("读取鼠标按键状态失败", exc_info=True)
        return False


def _cursor_pos():
    """当前光标物理屏幕坐标 (x, y)；失败返回 None。"""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        pt = wintypes.POINT()
        if ctypes.windll.user32.GetCursorPos(ctypes.byref(pt)):
            return int(pt.x), int(pt.y)
    except Exception:
        log.debug("读取光标坐标失败", exc_info=True)
    return None


def _window_rect(hwnd):
    """窗口物理屏幕矩形 (left, top, right, bottom)；失败返回 None。"""
    if os.name != "nt" or not hwnd:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        if ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(int(hwnd)), ctypes.byref(rect)):
            return int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
    except Exception:
        log.debug("读取窗口矩形失败 hwnd=%s", hwnd, exc_info=True)
    return None


def start_blur_watch(
    *,
    name: str,
    get_hwnd,
    on_dismiss,
    stop_event: threading.Event,
    poll_sec: float = 0.03,
    grace_sec: float = 0.28,
    shown_at: float | None = None,
    get_foreground=None,
    is_owned=None,
    is_mouse_down=None,
    get_cursor=None,
    get_rect=None,
) -> threading.Thread:
    """监听窗口失焦或窗外鼠标点击，触发 on_dismiss(reason) 后退出。

    使用 stop_event.wait(poll_sec) 便于关闭/隐藏时零延迟退出；同时覆盖
    「获焦后切到外部窗口」与「未抢到前台时鼠标在窗外新按下」两类场景。
    """
    import time as _time

    fg_fn = get_foreground or _foreground_hwnd
    owned_fn = is_owned or _is_same_or_owned_hwnd
    mouse_fn = is_mouse_down or _any_mouse_button_down
    cursor_fn = get_cursor or _cursor_pos
    rect_fn = get_rect or _window_rect
    start_ts = _time.monotonic() if shown_at is None else shown_at

    def _run():
        had_focus = False
        prev_down = mouse_fn()
        own = None
        while not stop_event.wait(poll_sec):
            if not own:
                own = get_hwnd()
                if not own:
                    if _time.monotonic() - start_ts > 3.0:
                        return
                    continue
            fg = fg_fn()
            active = owned_fn(fg, own)
            if active:
                had_focus = True

            down_now = mouse_fn()
            fresh_click = down_now and not prev_down
            prev_down = down_now

            if _time.monotonic() - start_ts < grace_sec:
                continue

            if fresh_click:
                pt = cursor_fn()
                rect = rect_fn(own)
                if pt is not None and rect is not None:
                    x, y = pt
                    left, top, right, bottom = rect
                    if not (left <= x < right and top <= y < bottom):
                        on_dismiss("outside_click")
                        return

            if had_focus and not active:
                on_dismiss("blur")
                return

    thread = threading.Thread(target=_run, name=name, daemon=True)
    thread.start()
    return thread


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
        note_synthetic_input()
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
                note_synthetic_input()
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


def _raise_popup(u32, hwnd):
    # 层级与前台激活分开设置，避免激活请求使 HWND_TOPMOST 被忽略。
    import ctypes
    if not u32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0013):
        log.debug("设置热键小窗置顶失败")


def _force_topmost(win_target, *, focus_after_show=None, is_current=None):
    """热键呼出的小窗：屏幕居中 + 置顶 + 抢到前台键盘焦点。

    做三件事（缺一不可）：
    - 居中：pywebview 的 CenterScreen 只在主屏生效，这里按「鼠标所在
      显示器的工作区」显式居中，多显示器下窗口出现在正在用的屏幕上；
    - 置顶：pywebview 的 on_top 在窗口 show/hide 往返后可能失效，每次
      都用 SetWindowPos(HWND_TOPMOST) 再压一次；
    - 激活：呼出时焦点通常在别的应用，交给 _steal_foreground 抢前台键盘
      焦点（前台锁下 SetForegroundWindow 静默失败是常态，它带校验与重试），
      再由 _focus_page_input 把 DOM 焦点钉到输入框——这样输入框不用鼠标
      点击就能直接打字。无默认输入框的窗口可传 focus_after_show，在显示后
      自行聚焦。is_current 用于取消已经关闭或被替换的窗口的唤起任务。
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
        revealed = False

        def _reveal():
            """用 pywebview 的 show() 显示（不能靠原生 SW_SHOW/SWP_SHOWWINDOW）。

            小窗现在是 hidden 创建的：hidden 窗里 WebView2 的渲染是挂起的，
            原生显示不会同步控制器可见性，窗口会停在空白/近黑不绘制
            （同 desktop_popup._place / desktop_ocr_panel 的说明）。
            """
            nonlocal revealed
            if revealed:
                return
            revealed = True
            try:
                win_target.show()
            except Exception:
                log.debug("显示小窗失败（窗口可能已销毁）", exc_info=True)

        for _ in range(60):  # 最多等 3 秒句柄就绪
            if is_current and not is_current():
                return
            raw = window_hwnd(win_target)
            if not raw:
                _time.sleep(0.05)
                continue
            hwnd = ctypes.c_void_p(raw)
            rect = RECT()
            pt = POINT()
            has_cursor = u32.GetCursorPos(ctypes.byref(pt))
            mon = u32.MonitorFromPoint(pt, 2)  # MONITOR_DEFAULTTONEAREST
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if (has_cursor and u32.GetWindowRect(hwnd, ctypes.byref(rect))
                    and u32.GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(mi))):
                w, h = rect.right - rect.left, rect.bottom - rect.top
                x = mi.rcWork.left + ((mi.rcWork.right - mi.rcWork.left) - w) // 2
                y = mi.rcWork.top + ((mi.rcWork.bottom - mi.rcWork.top) - h) // 2
                # 先移动隐藏窗；显示必须走 pywebview，才能唤醒 WebView2。
                u32.SetWindowPos(hwnd, ctypes.c_void_p(-1), x, y, 0, 0, 0x0011)
            _reveal()
            if is_current and not is_current():
                return
            _raise_popup(u32, hwnd)
            # 前台锁下 SetForegroundWindow 静默失败是常态（窗口弹出来了、打字还
            # 落在别的程序上），必须校验重试，见 _steal_foreground
            if not _steal_foreground(raw):
                log.debug("小窗未抢到前台焦点（前台可能被高权限/全屏程序锁住）")
            if is_current and not is_current():
                return
            _raise_popup(u32, hwnd)
            if focus_after_show:
                focus_after_show(win_target, raw)
                return
            # 顶层前台 ≠ 浏览器控件有焦点：hide→show 复用后 WebView2 焦点
            # 丢失，按键停在顶层窗，页面键盘监听全哑——必须推进子控件
            _focus_webview_child(raw)
            _focus_page_input(win_target)  # DOM 焦点再钉一次输入框
            return
        # 3 秒还没等到句柄：兜底也要把窗显示出来，别让热键看起来毫无反应
        if not is_current or is_current():
            _reveal()

    threading.Thread(target=_poll, name="vigil-popup-summon", daemon=True).start()
