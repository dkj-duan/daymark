"""全局热键：快捷记录日报速记条目。

Windows 用原生 RegisterHotKey API（ctypes，纯标准库）——系统级注册，
不依赖低级键盘钩子，不受杀软"键盘防护"影响，可靠性远高于 keyboard 库。
非 Windows 平台若装了 keyboard 库则用它，否则热键不可用。

触发后弹出置顶的 tkinter 速记小窗：输入一句话、Ctrl+Enter 保存、Esc 关闭。
保存的条目 source=manual，与 git 自动收集的条目同表展示。
"""
import logging
import os
import re
import threading
import time
from datetime import datetime

log = logging.getLogger("vigil.hotkey")


def _get_hotkey_config(storage) -> tuple:
    """(enabled, combo)，读设置表。"""
    cfg = storage.get_setting("report", {}) or {}
    enabled = bool(cfg.get("hotkey_enabled", True))
    combo = str(cfg.get("hotkey", "ctrl+alt+d") or "ctrl+alt+d").strip().lower()
    return enabled, combo


def _clipboard_hotkey_config(storage) -> tuple:
    """剪贴板历史热键的配置（默认 Ctrl+Alt+V）。"""
    cfg = storage.get_setting("clipboard", {}) or {}
    enabled = bool(cfg.get("hotkey_enabled", True))
    combo = str(cfg.get("hotkey", "ctrl+alt+v") or "ctrl+alt+v").strip().lower()
    return enabled, combo


def _todo_hotkey_config(storage) -> tuple:
    """待办速览热键的配置（默认 Ctrl+Alt+T）。"""
    cfg = storage.get_setting("todo", {}) or {}
    enabled = bool(cfg.get("hotkey_enabled", True))
    combo = str(cfg.get("hotkey", "ctrl+alt+t") or "ctrl+alt+t").strip().lower()
    return enabled, combo


def _palette_hotkey_config(storage) -> tuple:
    """命令面板热键的配置（默认 Ctrl+K，应用内/全局均可改）。"""
    cfg = storage.get_setting("app", {}) or {}
    enabled = bool(cfg.get("palette_hotkey_enabled", True))
    combo = str(cfg.get("palette_hotkey", "ctrl+k") or "ctrl+k").strip().lower()
    return enabled, combo


def _snip_hotkey_config(storage) -> tuple:
    """自由截图热键的配置（默认 Ctrl+Shift+S，避开 Ctrl+Alt+S 等常用组合）。"""
    cfg = storage.get_setting("app", {}) or {}
    enabled = bool(cfg.get("snip_hotkey_enabled", True))
    combo = str(cfg.get("snip_hotkey") or "ctrl+shift+s").strip().lower()
    return enabled, combo


def _record_hotkey_config(storage) -> tuple:
    """屏幕录制热键（默认 Ctrl+Alt+R）：开始上次参数 / 录制中再按即停止。"""
    cfg = storage.get_setting("record", {}) or {}
    enabled = bool(cfg.get("record_hotkey_enabled", True))
    combo = str(cfg.get("record_hotkey") or "ctrl+alt+r").strip().lower()
    return enabled, combo


def _peek_hotkey_config(storage) -> tuple:
    """文件预览热键（固定 Space，不可改组合——Space 就是 Quick Look 的肌肉
    记忆；可关）。开关在「设置 → 文件」里。"""
    cfg = storage.get_setting("files", {}) or {}
    enabled = bool(cfg.get("peek_enabled", True))
    return enabled, "space"


def _ssh_hotkey_config(storage) -> tuple:
    """SSH 快捷终端热键的配置（默认 Ctrl+Alt+S，存 ssh 域）。"""
    cfg = storage.get_setting("ssh", {}) or {}
    enabled = bool(cfg.get("quick_hotkey_enabled", True))
    combo = str(cfg.get("quick_hotkey") or "ctrl+alt+s").strip().lower()
    return enabled, combo


def _ip_hotkey_config(storage) -> tuple:
    """IP 工具小窗热键的配置（默认 Ctrl+Alt+I，存 ip 域）。"""
    cfg = storage.get_setting("ip", {}) or {}
    enabled = bool(cfg.get("hotkey_enabled", True))
    combo = str(cfg.get("hotkey") or "ctrl+alt+i").strip().lower()
    return enabled, combo


def _files_hotkey_config(storage) -> tuple:
    """文件搜索小窗热键的配置（默认 Ctrl+Alt+F，存 files 域）。"""
    cfg = storage.get_setting("files", {}) or {}
    enabled = bool(cfg.get("hotkey_enabled", True))
    combo = str(cfg.get("hotkey") or "ctrl+alt+f").strip().lower()
    return enabled, combo


def _main_hotkey_config(storage) -> tuple:
    """主面板呼出热键的配置（默认 Ctrl+Alt+H）。"""
    cfg = storage.get_setting("app", {}) or {}
    enabled = bool(cfg.get("hotkey_enabled", True))
    combo = str(cfg.get("hotkey", "ctrl+alt+h") or "ctrl+alt+h").strip().lower()
    return enabled, combo


class HotkeyFeature:
    """功能热键元数据：设置读取 + 默认热键 + 小窗参数。

    path 为 None 表示「呼出主窗口」而非弹出小窗。
    """

    __slots__ = ("key", "label", "config_fn", "default_hotkey",
                 "path", "title", "width", "height", "resizable", "frameless",
                 "dismiss_on_blur")

    def __init__(self, key, label, config_fn, default_hotkey,
                 path, title, width, height, resizable=False, frameless=True,
                 dismiss_on_blur=True):
        self.key = key
        self.label = label
        self.config_fn = config_fn
        self.default_hotkey = default_hotkey
        self.path = path
        self.title = title
        self.width = width
        self.height = height
        self.resizable = resizable
        # 功能小窗统一去掉原生标题栏；页面负责关闭，窗口尺寸仍由各功能配置。
        self.frameless = frameless
        # 点击小窗外部或切走焦点时是否自动隐藏（仅 SSH 终端小窗常驻）。
        self.dismiss_on_blur = bool(dismiss_on_blur)

    @property
    def is_main_panel(self) -> bool:
        return self.path is None


FEATURE_MAIN = HotkeyFeature(
    "main", "主面板", _main_hotkey_config, "ctrl+alt+h",
    None, "日迹 Daymark", 0, 0, True)
FEATURE_QUICK = HotkeyFeature(
    "quick", "全局启动器", _get_hotkey_config, "ctrl+alt+d",
    # uTools / Raycast 式启动器：700×600 并可自由调宽，剪贴板卡片 + 识别结果 + 继续搜索一屏完整呈现
    "/quick", "日迹 · 启动器", 700, 600, True)
FEATURE_CLIPBOARD = HotkeyFeature(
    "clipboard", "剪贴板历史", _clipboard_hotkey_config, "ctrl+alt+v",
    "/clipboard", "日迹 · 剪贴板历史", 600, 680, False, True)
FEATURE_TODO = HotkeyFeature(
    "todo", "今日待办", _todo_hotkey_config, "ctrl+alt+t",
    # 560 宽是下限：截止时间用 antd 的日期+时间合并面板，实测 510px，
    # 距左边 25px 起，480 的窗口会把时分列裁掉
    "/todo-quick", "日迹 · 待办", 560, 680, True)
FEATURE_PALETTE = HotkeyFeature(
    "palette", "命令面板", _palette_hotkey_config, "ctrl+k",
    None, "日迹 Daymark", 0, 0, True)
FEATURE_SNIP = HotkeyFeature(
    "snip", "自由截图", _snip_hotkey_config, "ctrl+shift+s",
    None, "日迹 · 截图", 0, 0, True)
FEATURE_RECORD = HotkeyFeature(
    "record", "屏幕录制", _record_hotkey_config, "ctrl+alt+r",
    None, "日迹 · 屏幕录制", 0, 0, True)

FEATURE_SSH = HotkeyFeature(
    "ssh", "SSH 终端", _ssh_hotkey_config, "ctrl+alt+s",
    # 快捷终端：单会话小窗，连上即用。760×500 被用户反馈"太小了"——
    # 终端是宽度敏感的东西（一行命令 + 日志），给到 1060×660。
    # 并且**无边框**：原生标题栏那条（含窗口按钮）在纯终端窗口里只是浪费一行高度，
    # 拖动交给页面里标了 .pywebview-drag-region 的空档区。
    "/ssh-quick", "日迹 · SSH 终端", 1060, 660, True, True, dismiss_on_blur=False)

FEATURE_IP = HotkeyFeature(
    "ip", "IP 工具", _ip_hotkey_config, "ctrl+alt+i",
    # 880 高：实测 760 仍溢出约一行 DNS——内容压紧后总高约 830，外框 880
    # （内容区 ≈ 848）保证双出口 + 内网 + 8 站延迟 + 4 行 DNS 一屏全显、无滚动条
    "/ip-quick", "日迹 · IP 工具", 560, 880, True)

FEATURE_SEARCH = HotkeyFeature(
    "search", "文件搜索", _files_hotkey_config, "ctrl+alt+f",
    # 搜索小窗：左侧列表 + 右侧实时文件预览（图片/PDF/Office/代码/音视频/压缩包）。
    # 1180×760 并支持自由缩放，点击文件即可直接完整预览。
    "/search-quick", "日迹 · 文件搜索", 1180, 760, True)

FEATURE_PEEK = HotkeyFeature(
    "peek", "文件预览", _peek_hotkey_config, "space",
    # 资源管理器里选中文件按空格 = Quick Look 预览（PowerToys Peek 同款）。
    # 1200×840 为兜底默认值；PeekPopup 会按文件类型与屏幕工作区自适应尺寸。
    # ?v=2：URL 带版本破 WebView2 磁盘缓存——/preview 曾无缓存头，旧版
    # 页面（空格=关闭）被缓存复活过（2026-10-25）；页面本身已补 no-store
    "/preview?v=2", "日迹 · 预览", 1200, 840, True)

FEATURES = (FEATURE_MAIN, FEATURE_QUICK, FEATURE_CLIPBOARD, FEATURE_TODO,
            FEATURE_PALETTE, FEATURE_SNIP, FEATURE_RECORD, FEATURE_SSH,
            FEATURE_IP, FEATURE_SEARCH, FEATURE_PEEK)


class QuickEntryPopup:
    """置顶速记小窗。每次触发在独立线程里跑一个单窗 mainloop。"""

    def __init__(self, storage):
        self.storage = storage
        self._lock = threading.Lock()

    def show(self):
        if not self._lock.acquire(blocking=False):
            return  # 已有弹窗，不重复弹
        threading.Thread(target=self._run, name="vigil-quick-entry", daemon=True).start()

    def _run(self):
        try:
            import tkinter as tk
            root = tk.Tk()
            root.overrideredirect(True)
            root.configure(bg="#e5eaf2")
            root.attributes("-topmost", True)
            root.resizable(False, False)
            root.geometry("+{}+{}".format(
                max(0, root.winfo_screenwidth() // 2 - 210),
                max(0, root.winfo_screenheight() // 3)))
            shell = tk.Frame(root, padx=1, pady=1, bg="#e5eaf2")
            shell.pack(fill="both", expand=True)
            frame = tk.Frame(shell, padx=12, pady=9, bg="#FDFDFC")
            frame.pack(fill="both", expand=True)
            head = tk.Frame(frame, bg="#FDFDFC")
            head.pack(fill="x")
            title = tk.Label(head, text="记录一条工作内容", bg="#FDFDFC", fg="#17212b",
                             font=("Microsoft YaHei", 10, "bold"), cursor="fleur")
            title.pack(side="left", anchor="w")

            def start_drag(event):
                head.drag_offset = (event.x_root - root.winfo_x(), event.y_root - root.winfo_y())

            def move_drag(event):
                offset = getattr(head, "drag_offset", None)
                if offset:
                    root.geometry(f"+{event.x_root - offset[0]}+{event.y_root - offset[1]}")

            for grip in (head, title):
                grip.bind("<Button-1>", start_drag)
                grip.bind("<B1-Motion>", move_drag)
            tk.Button(head, text="×", command=root.destroy, relief="flat", bd=0,
                      bg="#FDFDFC", fg="#657184", activebackground="#f1f4f9",
                      font=("Segoe UI", 12), cursor="hand2").pack(side="right")
            text = tk.Text(frame, width=52, height=4, font=("Microsoft YaHei", 10),
                           relief="solid", bd=1, wrap="word")
            text.pack(pady=8)
            text.focus_set()
            hint = tk.Label(frame, text="Ctrl+Enter 保存 · Esc 关闭", bg="#f4f6f9",
                            fg="#667488", font=("Microsoft YaHei", 8))
            hint.pack(anchor="e")

            def save(event=None):
                content = text.get("1.0", "end").strip()
                if content:
                    self.storage.add_report_entry(
                        day=datetime.now().strftime("%Y-%m-%d"),
                        content=content[:500], source="manual")
                root.destroy()

            def close(event=None):
                root.destroy()

            text.bind("<Control-Return>", save)
            root.bind("<Escape>", close)
            root.protocol("WM_DELETE_WINDOW", close)
            root.mainloop()
        except Exception:
            log.exception("速记小窗 Tk 循环异常")
        finally:
            self._lock.release()


# ---------- Windows 原生热键 ----------

_WIN_MODIFIERS = {"ctrl": 0x0002, "control": 0x0002, "alt": 0x0001,
                  "shift": 0x0004, "win": 0x0008, "super": 0x0008}
_WIN_SPECIAL = {"space": 0x20, "enter": 0x0D, "return": 0x0D, "tab": 0x09,
                "esc": 0x1B, "escape": 0x1B, "backspace": 0x08,
                "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
                "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
                "insert": 0x2D, "delete": 0x2E,
                "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD,
                "\\": 0xDC, ";": 0xBA, "'": 0xDE, ",": 0xBC, ".": 0xBE, "/": 0xBF}


def _parse_combo(combo: str) -> tuple:
    """"ctrl+alt+d" / "f9" -> (modifiers, virtual_key)。单键允许 mods=0；失败返回 (0, 0)。"""
    parts = [p.strip().lower() for p in combo.replace(",", "+").split("+") if p.strip()]
    if not parts:
        return 0, 0
    mods, key = 0, ""
    for p in parts:
        if p in _WIN_MODIFIERS:
            mods |= _WIN_MODIFIERS[p]
        else:
            key = p
    if not key:
        return 0, 0
    if len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit():
        n = int(key[1:])
        if not 1 <= n <= 24:
            return 0, 0
        vk = 0x6F + n
    else:
        vk = _WIN_SPECIAL.get(key, 0)
    if not vk:
        return 0, 0
    return mods, vk


# ---------- 双击修饰键触发（double-ctrl / double-alt / double-shift / double-win） ----------
#
# RegisterHotKey 只认组合键，双击检测需要低级键盘钩子（_WinDoubleTapThread）。
# 只允许修饰键：字母/数字双击（如 "vv"）会在打字时误触发，不允许录制。

# 双击的判定窗口：两次「按下-松开-再按下」必须挤在 300ms 内才算一次双击。
# 以前是 500ms——用户反馈「两次单击隔了挺久还能呼出」，500ms 对连续敲修饰键的
# 手感来说太长（随手点两下就会误触发小窗）。300ms 是双击的常规手感阈值。
DOUBLE_TAP_WINDOW_MS = 300

_DOUBLE_TAP_RE = re.compile(r"^double[-_](ctrl|control|alt|shift|win|super)$")
_MOD_VARIANTS = {
    "ctrl": (0xA2, 0xA3, 0x11),   # Left/Right Control 及通用 VK_CONTROL
    "alt": (0xA4, 0xA5, 0x12),
    "shift": (0xA0, 0xA1, 0x10),
    "win": (0x5B, 0x5C),          # Left/Right Win
}


def is_double_combo(combo: str) -> bool:
    return bool(_DOUBLE_TAP_RE.match((combo or "").strip().lower()))


def double_tap_vks(combo: str) -> tuple:
    """"double-ctrl" -> 该修饰键的全部虚拟键码（含左右键变体）；非法返回空。"""
    m = _DOUBLE_TAP_RE.match((combo or "").strip().lower())
    if not m:
        return ()
    name = m.group(1)
    name = {"control": "ctrl", "super": "win"}.get(name, name)
    return _MOD_VARIANTS[name]


def valid_combo(combo: str) -> bool:
    """组合键 / F1-F24 等单键 / 双击修饰键三种格式统一校验（保存设置时用）。"""
    c = (combo or "").strip().lower()
    if is_double_combo(c):
        return bool(double_tap_vks(c))
    return _parse_combo(c)[1] != 0


class _WinHotkeyThread:
    """RegisterHotKey + 消息泵，跑在独立线程。"""

    WM_HOTKEY, WM_QUIT = 0x0312, 0x0012

    def __init__(self, combo: str, on_fire):
        import ctypes
        self._ct = ctypes
        self._user32 = ctypes.windll.user32
        self._kernel32 = ctypes.windll.kernel32
        self._mods, self._vk = _parse_combo(combo)
        self._on_fire = on_fire
        self._tid = None
        self._failed = False
        # 注册结果落定事件：start() 必须等到 RegisterHotKey 的确定成败，
        # 只等线程起来会把「即将失败」误报成注册成功
        self._ready = threading.Event()

    @property
    def ok(self) -> bool:
        # 单键（mods=0）与组合键都合法
        return bool(self._vk)

    def start(self) -> bool:
        if not self.ok:
            return False
        t = threading.Thread(target=self._run, name="vigil-hotkey", daemon=True)
        t.start()
        if not self._ready.wait(3.0):
            self._failed = True
            log.warning("热键线程 3 秒未就绪，按注册失败处理")
        return not self._failed

    def _run(self):
        ct = self._ct
        from ctypes import wintypes
        self._tid = self._kernel32.GetCurrentThreadId()
        hotkey_id = 0xB00B
        if not self._user32.RegisterHotKey(None, hotkey_id, self._mods, self._vk):
            self._failed = True
            self._ready.set()
            return
        self._ready.set()
        m = wintypes.MSG()
        lpmsg = ct.byref(m)
        while self._user32.GetMessageW(lpmsg, None, 0, 0) > 0:
            if m.message == self.WM_HOTKEY:
                try:
                    self._on_fire()
                except Exception:
                    log.exception("热键消息处理回调异常")

    def stop(self):
        if self._tid:
            self._user32.PostThreadMessageW(self._tid, self.WM_QUIT, 0, 0)


class _WinPeekThread:
    """WH_KEYBOARD_LL 低级键盘钩子：Space 触发文件预览（ctypes，免 keyboard 库）。

    空格是打字键，**条件吞键**：只有「前台是资源管理器且焦点在文件列表」
    （peek_context 的微秒级判定）才吞掉并触发；其余场景一律
    CallNextHookEx 原样放行——全局吞键是灾难。钩子回调里绝不碰 COM/磁盘
    （阻塞钩子 = 拖慢全系统键盘）：取选中项与开窗都在工作线程。
    长按空格的自动重复按 400ms 去抖（PowerToys Peek 是按住预览，我们是
    点按切换，连发不该连触发）。
    """

    WH_KEYBOARD_LL = 13
    WM_KEYDOWN = 0x0100
    WM_SYSKEYDOWN = 0x0104
    WM_QUIT = 0x0012
    VK_SPACE = 0x20
    LLKHF_INJECTED = 0x10
    FIRE_DEBOUNCE = 0.4

    def __init__(self, on_fire):
        import ctypes
        self._ct = ctypes
        self._on_fire = on_fire
        self._tid = None
        self._failed = False
        self._ready = threading.Event()
        self._proc = None
        self._last_fire = 0.0

    @property
    def ok(self) -> bool:
        return True

    def start(self) -> bool:
        t = threading.Thread(target=self._run, name="vigil-hotkey-peek", daemon=True)
        t.start()
        if not self._ready.wait(3.0):
            self._failed = True
            log.warning("文件预览空格钩子 3 秒未就绪，按注册失败处理")
        return not self._failed

    def stop(self):
        if self._tid:
            self._ct.windll.user32.PostThreadMessageW(self._tid, self.WM_QUIT, 0, 0)

    def _run(self):
        ct = self._ct
        from ctypes import wintypes
        from . import peek as peek_mod
        u32 = ct.windll.user32
        k32 = ct.windll.kernel32
        self._tid = k32.GetCurrentThreadId()

        LRESULT = ct.c_ssize_t
        HOOKPROC = ct.WINFUNCTYPE(LRESULT, ct.c_int, wintypes.WPARAM, wintypes.LPARAM)

        class KBDLLHOOKSTRUCT(ct.Structure):
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ct.c_size_t)]

        u32.SetWindowsHookExW.restype = ct.c_void_p
        u32.SetWindowsHookExW.argtypes = [ct.c_int, HOOKPROC, ct.c_void_p, wintypes.DWORD]
        u32.UnhookWindowsHookEx.argtypes = [ct.c_void_p]
        u32.CallNextHookEx.restype = LRESULT
        u32.CallNextHookEx.argtypes = [ct.c_void_p, ct.c_int, wintypes.WPARAM, wintypes.LPARAM]

        def _fire_async(foreground):
            threading.Thread(target=self._safe_fire, args=(foreground,), daemon=True,
                             name="vigil-peek-fire").start()

        def proc(n_code, w_param, l_param):
            try:
                if n_code >= 0 and w_param in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN):
                    kb = ct.cast(l_param, ct.POINTER(KBDLLHOOKSTRUCT)).contents
                    if kb.vkCode == self.VK_SPACE and not (kb.flags & self.LLKHF_INJECTED):
                        foreground = peek_mod.foreground_hwnd()
                        if foreground and peek_mod.peek_context(foreground):
                            log.info("空格触发文件预览（判定吞键：fg=%s）",
                                     foreground)
                            now = time.monotonic()
                            if now - self._last_fire >= self.FIRE_DEBOUNCE:
                                self._last_fire = now
                                _fire_async(foreground)
                            return 1          # 吞掉：Explorer 列表里空格无原生行为
                return u32.CallNextHookEx(None, n_code, w_param, l_param)
            except Exception:
                # 钩子回调异常绝不能外抛（外抛 = 键盘全僵），放行并留痕
                log.debug("空格预览钩子回调异常（放行本次按键）", exc_info=True)
                return u32.CallNextHookEx(None, n_code, w_param, l_param)

        self._proc = HOOKPROC(proc)
        # hMod 传 None（与双击热键同款）：LL 钩子不依赖模块句柄；而
        # GetModuleHandleW 不设 restype 会被 ctypes 按 32 位截断，传出去的
        # 非法句柄让钩子必装失败（2026-10-25 真机翻车，别再传它）
        hook = u32.SetWindowsHookExW(self.WH_KEYBOARD_LL, self._proc, None, 0)
        if not hook:
            self._failed = True
            self._ready.set()
            log.warning("文件预览空格钩子安装失败（错误码 %s）",
                        k32.GetLastError())
            return
        self._ready.set()

        class _MSG(ct.Structure):
            _fields_ = [("hwnd", wintypes.HANDLE), ("message", wintypes.UINT),
                        ("wParam", wintypes.WPARAM), ("lParam", wintypes.LPARAM),
                        ("time", wintypes.DWORD),
                        ("pt", wintypes.POINT), ("lPrivate", wintypes.LONG)]
        msg = _MSG()
        while u32.GetMessageW(ct.byref(msg), None, 0, 0) > 0:
            pass
        u32.UnhookWindowsHookEx(hook)

    def _safe_fire(self, foreground):
        try:
            self._on_fire(foreground)
        except Exception:
            log.exception("文件预览触发失败")


class _WinDoubleTapThread:
    """WH_KEYBOARD_LL 低级键盘钩子：监测同一修饰键在窗口期内"按下-松开-再按下"。

    钩子被动观察（始终 CallNextHookEx，不吞键），只允许修饰键——
    字母/数字双击会在打字时误触发。要求两次按下之间有松开事件，
    长按产生的连发（无 keyup）不会触发。

    窗口 = DOUBLE_TAP_WINDOW_MS（300ms）：从**第一次按下**算到**第二次按下**，
    超过就重新开始计数（长间隔的两下单击绝不呼出）。
    """

    WH_KEYBOARD_LL = 13
    WM_KEYDOWN, WM_KEYUP = 0x0100, 0x0101
    WM_SYSKEYDOWN, WM_SYSKEYUP = 0x0104, 0x0105
    WM_QUIT = 0x0012

    def __init__(self, combo: str, on_fire, window_ms: int = DOUBLE_TAP_WINDOW_MS):
        import ctypes
        self._ct = ctypes
        self._vks = frozenset(double_tap_vks(combo))
        self._on_fire = on_fire
        self._window_ms = window_ms
        self._tid = None
        self._failed = False
        self._ready = threading.Event()   # 钩子安装结果落定（防误报成功）
        self._proc = None    # 持有钩子回调引用，防止被 GC
        self._state = None   # None / (vk, 首次按下时刻, 已松开)

    @property
    def ok(self) -> bool:
        return bool(self._vks)

    def start(self) -> bool:
        if not self.ok:
            return False
        t = threading.Thread(target=self._run, name="vigil-hotkey-double", daemon=True)
        t.start()
        if not self._ready.wait(3.0):
            self._failed = True
            log.warning("双击热键钩子 3 秒未就绪，按注册失败处理")
        return not self._failed

    def stop(self):
        if self._tid:
            self._ct.windll.user32.PostThreadMessageW(self._tid, self.WM_QUIT, 0, 0)

    def _run(self):
        ct = self._ct
        from ctypes import wintypes
        u32 = ct.windll.user32
        k32 = ct.windll.kernel32
        self._tid = k32.GetCurrentThreadId()

        LRESULT = ct.c_ssize_t  # wintypes 无 LRESULT，用指针同宽的有符号类型
        HOOKPROC = ct.WINFUNCTYPE(LRESULT, ct.c_int, wintypes.WPARAM, wintypes.LPARAM)

        class KBDLLHOOKSTRUCT(ct.Structure):
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                        ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                        ("dwExtraInfo", ct.c_size_t)]

        u32.SetWindowsHookExW.restype = ct.c_void_p
        u32.SetWindowsHookExW.argtypes = [ct.c_int, HOOKPROC, ct.c_void_p, wintypes.DWORD]
        u32.UnhookWindowsHookEx.argtypes = [ct.c_void_p]
        u32.CallNextHookEx.restype = LRESULT
        u32.CallNextHookEx.argtypes = [ct.c_void_p, ct.c_int, wintypes.WPARAM, wintypes.LPARAM]

        def proc(n_code, w_param, l_param):
            try:
                if n_code == 0:  # HC_ACTION
                    kb = ct.cast(l_param, ct.POINTER(KBDLLHOOKSTRUCT)).contents
                    self._observe(w_param, kb)
            except Exception:
                log.exception("键盘钩子回调异常")
            return u32.CallNextHookEx(None, n_code, w_param, l_param)

        self._proc = HOOKPROC(proc)
        hook = u32.SetWindowsHookExW(self.WH_KEYBOARD_LL, self._proc, None, 0)
        if not hook:
            self._failed = True
            self._ready.set()
            return
        self._ready.set()
        m = wintypes.MSG()
        while u32.GetMessageW(ct.byref(m), None, 0, 0) > 0:
            pass  # 钩子回调经由本线程消息循环投递；WM_QUIT 结束
        u32.UnhookWindowsHookEx(hook)

    def _observe(self, w_param, kb):
        down = w_param in (self.WM_KEYDOWN, self.WM_SYSKEYDOWN)
        up = w_param in (self.WM_KEYUP, self.WM_SYSKEYUP)
        if not (down or up):
            return
        # 合成（注入）按键不算用户手势：程序自己抢前台会点 Alt、剪贴板回粘会点
        # Ctrl+V，低级钩子同样收得到——不排除的话，两次自身注入就会凑成
        # 「双击修饰键」把剪贴板/待办小窗自己弹出来（LLKHF_INJECTED = 0x10）。
        if getattr(kb, "flags", 0) & 0x10:
            return
        vk, t = kb.vkCode, kb.time
        if down:
            if vk in self._vks:
                st = self._state
                if st and st[0] == vk and st[2]:
                    # kb.time 是 32 位系统毫秒计数（约 49.7 天回绕），差值可能是负数：
                    # 必须要求 0 <= delta <= 窗口，否则回绕那一下会被当成「刚刚双击」误触发。
                    delta = t - st[1]
                    if 0 <= delta <= self._window_ms:
                        self._state = None
                        threading.Thread(target=self._on_fire, name="vigil-hotkey-fire",
                                         daemon=True).start()
                        return
                self._state = (vk, t, False)
            else:
                self._state = None  # 中间按了别的键：重置
        else:  # keyup
            st = self._state
            if st and st[0] == vk:
                self._state = (vk, st[1], True)  # 标记已松开，等待窗口期内的第二次按下


class HotkeyListener:
    """注册/重注册全局热键，触发弹窗。一个实例对应一个功能小窗热键。

    config_fn / feature 决定从哪份设置读组合键；popup 由桌面端在 start()
    之前注入（webview 小窗或 tkinter 兜底）。popup 为 None 时触发安全空转，
    避免剪贴板/待办热键误弹速记窗。

    注册失败会自动重试（升级/重装后旧进程尚未退出、开机期组合键被其他
    程序短暂占用，都是启动时刻的常见冲突）：2s→5s→10s→…→60s 退避，
    之后每 60s 一次，直到注册成功或设置改成其他组合。以前失败即静止，
    用户只能重新保存设置触发 reload 才能恢复。
    """

    RETRY_DELAYS = (2.0, 5.0, 10.0, 20.0, 30.0, 60.0)
    # 连续失败到这个次数（≈17 秒）才升一次 WARNING：启动/重装瞬间旧进程还没放掉
    # 组合键，全部热键同时失败又在几秒内自愈是常态，不值得每次都刷一屏告警
    ESCALATE_AFTER = 3

    def __init__(self, storage, popup=None, config_fn=None, feature=None):
        self.storage = storage
        self.feature = feature
        self.popup = popup
        self.config_fn = config_fn or (feature.config_fn if feature else _get_hotkey_config)
        self._impl = None       # 当前实现（_WinHotkeyThread / _WinPeekThread / _WinDoubleTapThread 或 keyboard 句柄）
        self._combo = None
        self._lock = threading.Lock()
        self._retry_timer = None
        self._retry_n = 0
        self._escalated = False  # 本轮连续失败是否已经升过一次 WARNING

    @property
    def combo(self):
        return self._combo

    @property
    def label(self):
        return self.feature.label if self.feature else "全局热键"

    @property
    def registered(self) -> bool:
        return self._impl is not None

    def state(self) -> dict:
        """设置页热键状态行：enabled/combo 读当前设置，registered 看实际。"""
        try:
            enabled, combo = self.config_fn(self.storage)
        except Exception:
            enabled, combo = True, ""
        return {"label": self.label, "combo": self._combo or combo,
                "enabled": bool(enabled), "registered": self.registered,
                "retrying": self._retry_timer is not None}

    def _fire(self, *args):
        """热键触发入口：间接引用当前弹窗，运行中替换弹窗实现也生效。"""
        popup = self.popup
        combo = self._combo or (self.config_fn(self.storage)[1] if self.config_fn else "?")
        if popup is None:
            log.warning("热键 %s 已触发但目标未就绪：%s", combo, self.label)
            return
        # 程序自身刚注入过合成按键（抢前台要点 Alt、剪贴板回粘要点 Ctrl+V）：
        # 此时若用户正在打字，键盘状态可能凑出本热键的组合，窗口就会「自己」
        # 弹出来。与自身注入贴这么近的触发一律当噪声丢掉。
        try:
            from .desktop import win32 as _dw
            if _dw.synthetic_input_recently():
                log.info("忽略热键 %s → %s：与程序自身合成按键过近（防误弹出）",
                         combo, self.label)
                return
        except Exception as e:  # noqa: BLE001 - 非桌面模式/导入失败都不该拦住热键
            log.debug("合成按键检测不可用（跳过防误弹判定）：%s", e)
        log.info("热键触发：%s → %s", combo, self.label)
        try:
            popup.show(*args)
        except Exception:
            log.exception("热键呼出目标窗口失败：%s", self.label)

    def start(self):
        self.reload()

    def reload(self):
        """按最新设置重新注册（设置保存后调用）。失败自动排重试。"""
        with self._lock:
            self._cancel_retry_locked()
            self._unregister()
            enabled, combo = self.config_fn(self.storage)
            if not enabled:
                self._retry_n = 0
                log.info("全局热键未启用（设置里可开启）")
                return
            if os.name == "nt":
                if combo == "space":
                    # Space 不是组合键（RegisterHotKey 会全局吞键），走专用钩子
                    impl = _WinPeekThread(self._fire)
                    ok = impl.start()
                    verb = "空格触发"
                elif is_double_combo(combo):
                    impl = _WinDoubleTapThread(combo, self._fire)
                    ok = impl.start()
                    verb = "双击触发"
                else:
                    impl = _WinHotkeyThread(combo, self._fire)
                    ok = impl.start()
                    verb = "组合键"
            else:
                if is_double_combo(combo):
                    log.warning("双击触发热键暂仅支持 Windows")
                    self._retry_n = 0
                    return
                impl, ok = self._register_keyboard_lib(combo)
                verb = "keyboard 库"
            if ok:
                self._impl, self._combo = impl, combo
                self._retry_n = 0
                self._escalated = False
                log.info("全局热键已注册：%s（%s）· %s", combo, verb, self.label)
            else:
                # 记住目标组合：重试日志与状态页都能看出在等什么
                self._combo = combo
                if self._retry_n == 0:
                    log.info("热键 %s 注册失败（可能被其他程序或退出的旧进程占用），"
                             "开始自动重试 · %s", combo, self.label)
                elif self._retry_n >= self.ESCALATE_AFTER and not self._escalated:
                    self._escalated = True
                    log.warning("热键 %s 连续 %d 次注册失败（可能被其他程序占用），"
                                "之后每分钟重试一次 · %s", combo, self._retry_n, self.label)
                self._schedule_retry_locked()

    def _schedule_retry_locked(self):
        if self._retry_timer is not None:
            return
        delay = self.RETRY_DELAYS[min(self._retry_n, len(self.RETRY_DELAYS) - 1)]
        self._retry_n += 1
        timer = threading.Timer(delay, self._retry_fire)
        timer.daemon = True
        self._retry_timer = timer
        timer.start()
        log.info("热键 %s 将在 %.0f 秒后第 %d 次重试 · %s",
                 self._combo, delay, self._retry_n, self.label)

    def _retry_fire(self):
        with self._lock:
            self._retry_timer = None
        self.reload()

    def _cancel_retry_locked(self):
        if self._retry_timer is not None:
            self._retry_timer.cancel()
            self._retry_timer = None

    def _register_keyboard_lib(self, combo):
        try:
            import keyboard
        except ImportError:
            log.warning("非 Windows 平台需 pip install keyboard 才能用全局热键")
            return None, False
        try:
            handle = keyboard.add_hotkey(combo, self._fire)
            return ("keyboard", handle), True
        except Exception as e:
            log.warning("热键 %s 注册失败：%s", combo, e)
            return None, False

    def _unregister(self):
        impl = self._impl
        if not impl:
            return
        try:
            # 三种 Win32 线程实现都靠 stop() 收尾。_WinPeekThread（文件预览的空格
            # 钩子）以前漏在这里：落到下面的 else 被当 keyboard 句柄做下标，必抛
            # TypeError，随后 _impl 置空——旧线程带着钩子继续跑，每次重载多泄漏一个
            if isinstance(impl, (_WinHotkeyThread, _WinPeekThread, _WinDoubleTapThread)):
                impl.stop()
            else:
                impl[1].remove_hotkey(impl[0][1])
        except Exception:
            log.exception("注销热键失败（重载后可能新旧注册冲突）")
        self._impl = None
        self._combo = None

    def stop(self):
        with self._lock:
            self._cancel_retry_locked()
            self._retry_n = 0
            self._unregister()
