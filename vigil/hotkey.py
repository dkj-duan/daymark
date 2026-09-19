"""全局热键：快捷记录日报速记条目。

Windows 用原生 RegisterHotKey API（ctypes，纯标准库）——系统级注册，
不依赖低级键盘钩子，不受杀软"键盘防护"影响，可靠性远高于 keyboard 库。
非 Windows 平台若装了 keyboard 库则用它，否则热键不可用。

触发后弹出置顶的 tkinter 速记小窗：输入一句话、Ctrl+Enter 保存、Esc 关闭。
保存的条目 source=manual，与 git 自动收集的条目同表展示。
"""
import os
import threading
import time
import traceback
from datetime import datetime


def _get_hotkey_config(storage) -> tuple:
    """(enabled, combo)，读设置表。"""
    cfg = storage.get_setting("report", {}) or {}
    enabled = bool(cfg.get("hotkey_enabled", True))
    combo = str(cfg.get("hotkey", "ctrl+alt+d") or "ctrl+alt+d").strip().lower()
    return enabled, combo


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
            root.title("Vigil 速记 · 工作日报")
            root.attributes("-topmost", True)
            root.resizable(False, False)
            root.geometry("+{}+{}".format(
                max(0, root.winfo_screenwidth() // 2 - 210),
                max(0, root.winfo_screenheight() // 3)))
            frame = tk.Frame(root, padx=12, pady=10, bg="#f4f6f9")
            frame.pack(fill="both", expand=True)
            tk.Label(frame, text="记录一条工作内容", bg="#f4f6f9", fg="#17212b",
                     font=("Microsoft YaHei", 10, "bold")).pack(anchor="w")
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
            traceback.print_exc()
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

    @property
    def ok(self) -> bool:
        # 单键（mods=0）与组合键都合法
        return bool(self._vk)

    def start(self) -> bool:
        if not self.ok:
            return False
        t = threading.Thread(target=self._run, name="vigil-hotkey", daemon=True)
        t.start()
        for _ in range(50):  # 等消息线程就绪并确认注册结果
            if self._tid is not None:
                break
            time.sleep(0.02)
        return self._tid is not None and not self._failed

    def _run(self):
        ct = self._ct
        from ctypes import wintypes
        self._tid = self._kernel32.GetCurrentThreadId()
        hotkey_id = 0xB00B
        if not self._user32.RegisterHotKey(None, hotkey_id, self._mods, self._vk):
            self._failed = True
            return
        self._failed = False
        m = wintypes.MSG()
        lpmsg = ct.byref(m)
        while self._user32.GetMessageW(lpmsg, None, 0, 0) > 0:
            if m.message == self.WM_HOTKEY:
                try:
                    self._on_fire()
                except Exception:
                    traceback.print_exc()

    def stop(self):
        if self._tid:
            self._user32.PostThreadMessageW(self._tid, self.WM_QUIT, 0, 0)


class HotkeyListener:
    """注册/重注册全局热键，触发速记弹窗。对外接口与桌面模式约定一致。"""

    def __init__(self, storage, popup=None):
        self.storage = storage
        self.popup = popup or QuickEntryPopup(storage)  # 桌面模式注入 webview 弹窗
        self._impl = None       # 当前实现（_WinHotkeyThread 或 keyboard 句柄）
        self._combo = None
        self._lock = threading.Lock()

    def start(self):
        self.reload()

    def _fire(self):
        """热键触发入口：间接引用当前弹窗，运行中替换弹窗实现也生效。"""
        self.popup.show()

    def reload(self):
        """按最新设置重新注册（设置保存后调用）。"""
        with self._lock:
            self._unregister()
            enabled, combo = _get_hotkey_config(self.storage)
            if not enabled:
                print("[vigil] 全局热键未启用（设置里可开启）")
                return
            if os.name == "nt":
                impl = _WinHotkeyThread(combo, self._fire)
                if impl.start():
                    self._impl, self._combo = impl, combo
                    print(f"[vigil] 全局热键已注册：{combo}")
                else:
                    print(f"[vigil] 热键 {combo} 注册失败（可能被其他程序占用）")
            else:
                self._register_keyboard_lib(combo)

    def _register_keyboard_lib(self, combo):
        try:
            import keyboard
        except ImportError:
            print("[vigil] 非 Windows 平台需 pip install keyboard 才能用全局热键")
            return
        try:
            handle = keyboard.add_hotkey(combo, self._fire)
            self._impl, self._combo = ("keyboard", handle), combo
            print(f"[vigil] 全局热键已注册：{combo}")
        except Exception as e:
            print(f"[vigil] 热键 {combo} 注册失败：{e}")

    def _unregister(self):
        impl = self._impl
        if not impl:
            return
        try:
            if isinstance(impl, _WinHotkeyThread):
                impl.stop()
            else:
                impl[1].remove_hotkey(impl[0][1])
        except Exception:
            pass
        self._impl = None
        self._combo = None

    def stop(self):
        with self._lock:
            self._unregister()
