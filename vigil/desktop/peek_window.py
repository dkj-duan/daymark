"""Space 文件预览窗：**真销毁**生命周期（不做隐藏复用）。

为什么放弃隐藏复用（其余小窗仍是复用，peek 是刻意的例外）：
- 预览内嵌媒体（视频/音频），隐藏复用时 WebView2 还活着——Esc「关闭」
  后视频继续出声（2026-10-25 用户实测）；用户要的关闭是整个没了；
- 复用窗的焦点丢失 / evaluate_js 丢包 / 状态残留是连环坑（本窗连修
  三轮的真机记录），真销毁一次清零；
- 成本：每次空格全新建——WebView2 运行时已热（进程池共享），单窗
  重建几百毫秒，Quick Look「看完就走」的场景完全可接受。

关闭语义：Esc（HTTP /api/peek/dismiss）与标题栏 X 都是真销毁；空格
永不关闭（前台是预览窗时钩子放行给页面做媒体播放暂停，见 peek.py）。
"""
from __future__ import annotations

import logging
import threading
import time

from .. import peek as peek_mod
from . import win32

log = logging.getLogger("vigil.desktop.peek")


def _focus_control(win, hwnd):
    """在拥有控件的 WinForms 线程把键盘交给 WebView2。"""
    native = win.native

    def apply():
        if not native.IsDisposed and native.Visible and win32._foreground_hwnd() == hwnd:
            native.webview.Focus()

    if native.InvokeRequired:
        from System import Action
        native.Invoke(Action(apply))
    else:
        apply()


class PeekPopup:
    """HotkeyListener 的 popup 口子（show）；_JsApi 的 hide 口子（dismiss）。"""

    BLUR_POLL_SEC = 0.03
    BLUR_GRACE_SEC = 0.28

    def __init__(self, base_url, feature, js_api_factory, force_topmost):
        self._url = base_url.rstrip("/") + feature.path
        self._feature = feature
        self._js_api_factory = js_api_factory
        self._force_topmost = force_topmost
        self._win = None
        self._expanded = False
        self._normal_rect = None
        self._blur_stop = None
        self._dismiss_on_blur = bool(getattr(feature, "dismiss_on_blur", True))
        self._lock = threading.Lock()
        # HTTP 关闭通道（api/peek_dismiss → peek.dismiss）：预览页 Esc 的
        # 独立保险，绕开 WebView 输入焦点与 pywebview 桥
        peek_mod.set_dismiss(self.dismiss)

    @property
    def key(self):
        return self._feature.key

    def show(self, foreground=None):
        paths = peek_mod.selected_files(foreground)
        if not paths:
            # 钩子层已确认在资源管理器文件列表里——这里拿不到多半是选中为空
            # 或 comtypes 缺席；静默但留痕，不打扰用户
            log.info("文件预览：未取到选中文件（选中为空或 comtypes 未安装）")
            return
        path = paths[0]
        with self._lock:
            same = (peek_mod.CURRENT.get("path") == path
                    and peek_mod.CURRENT.get("paths", []) == paths)
            peek_mod.CURRENT.update(path=path, paths=paths, index=0, at=time.time())
            win = self._win
        if win is not None and same:
            # 用户回到资源管理器再次呼出同一文件，保留原来的播放位置。
            hwnd = win32.window_hwnd(win)
            if hwnd and self._win is win and win32._steal_foreground(hwnd):
                self._focus_preview(win, hwnd)
            return
        self._rebuild(path)

    def _pick_size(self, path: str) -> tuple[int, int]:
        try:
            _, _, work_w, work_h = win32.cursor_work_area_logical()
            return peek_mod.preferred_window_size(path, work_w, work_h)
        except Exception:
            log.debug("计算预览窗自适应尺寸失败，回退默认尺寸", exc_info=True)
            return int(self._feature.width), int(self._feature.height)

    def toggle_expand(self) -> dict:
        """在当前显示器工作区最大化与原尺寸间切换（不遮挡任务栏）。"""
        with self._lock:
            win = self._win
            if win is None:
                return {"ok": False, "error": "窗口已关闭"}
            hwnd = win32.window_hwnd(win)
            if not hwnd:
                return {"ok": False, "error": "读不到窗口句柄"}
            if not self._expanded:
                try:
                    self._normal_rect = (int(win.x), int(win.y), int(win.width), int(win.height))
                except Exception:
                    self._normal_rect = None
                wl, wt, ww, wh = win32.window_work_area_logical(hwnd)
                if ww <= 0 or wh <= 0:
                    return {"ok": False, "error": "读不到工作区"}
                pad = 8
                win.move(wl + pad, wt + pad)
                win.resize(max(460, ww - pad * 2), max(340, wh - pad * 2))
                self._expanded = True
            else:
                rect = self._normal_rect
                if rect and rect[2] > 0 and rect[3] > 0:
                    win.move(rect[0], rect[1])
                    win.resize(rect[2], rect[3])
                else:
                    w, h = self._pick_size(peek_mod.CURRENT.get("path") or "")
                    wl, wt, ww, wh = win32.window_work_area_logical(hwnd)
                    win.resize(w, h)
                    if ww > 0 and wh > 0:
                        win.move(wl + (ww - w) // 2, wt + (wh - h) // 2)
                self._expanded = False
            self._js_api_factory.drag_pos.pop(self._feature.key, None)
            self._js_api_factory.drag_at.pop(self._feature.key, None)
            return {"ok": True, "expanded": self._expanded}

    def _rebuild(self, path: str = ""):
        """全新建预览窗；旧窗（换文件/过期场景）先真销毁。"""
        win_w, win_h = self._pick_size(path)
        with self._lock:
            self._destroy_locked()
            self._expanded = False
            self._normal_rect = None
            import webview as wv
            win = wv.create_window(
                self._feature.title, self._url,
                width=win_w, height=win_h,
                min_size=(min(460, win_w), min(340, win_h)),
                resizable=self._feature.resizable, on_top=True,
                hidden=True, frameless=True, shadow=True, easy_drag=False,
                # text_select 必须显式开：pywebview 默认 False 时往页面注入
                # body{user-select:none}，预览的文本/Markdown 全都选不中、
                # 复制不了——「看」之外用户还要摘内容，这是预览窗的高频动作。
                text_select=True,
                js_api=self._js_api_factory())
            self._win = win
            wins = self._js_api_factory.feature_windows.setdefault(
                self._feature.key, [])
            wins.append(win)

            def _closed():
                with self._lock:
                    if win in wins:
                        wins.remove(win)
                    if self._win is win:
                        self._win = None
                        self._cancel_blur_watch_locked()
                        peek_mod.set_own_hwnd(None)

            def _loaded():
                if self._win is not win or not self._feature.resizable:
                    return
                hwnd = win32.window_hwnd(win)
                if hwnd:
                    win32.install_frameless_resize(hwnd)

            win.events.closed += _closed
            win.events.loaded += _loaded
        # show/居中/置顶/前台焦点都在 _force_topmost 的线程里做
        self._force_topmost(win, focus_after_show=self._focus_preview,
                            is_current=lambda: self._win is win)

    def _cancel_blur_watch_locked(self):
        if self._blur_stop is not None:
            self._blur_stop.set()
            self._blur_stop = None

    def _start_blur_watch(self, win, hwnd):
        with self._lock:
            self._cancel_blur_watch_locked()
            if not self._dismiss_on_blur or self._win is not win:
                return
            stop = threading.Event()
            self._blur_stop = stop

        def _on_dismiss(reason: str):
            label = "点击窗外" if reason == "outside_click" else "失去焦点"
            log.info("%s：自动关闭预览窗", label)
            self._dismiss_if_current(win)

        win32.start_blur_watch(
            name="vigil-blur-peek",
            get_hwnd=lambda: hwnd or win32.window_hwnd(win),
            on_dismiss=_on_dismiss,
            stop_event=stop,
            poll_sec=self.BLUR_POLL_SEC,
            grace_sec=self.BLUR_GRACE_SEC,
            get_foreground=lambda: win32._foreground_hwnd(),
            is_owned=lambda fg, own: win32._is_same_or_owned_hwnd(fg, own),
            is_mouse_down=lambda: win32._any_mouse_button_down(),
            get_cursor=lambda: win32._cursor_pos(),
            get_rect=lambda own: win32._window_rect(own),
        )

    def _dismiss_if_current(self, win) -> bool:
        with self._lock:
            if self._win is not win:
                return False
        return self.dismiss()

    def _focus_preview(self, win, hwnd):
        """显示和导航完成的顺序不固定。只在本窗仍处于前台时校验键盘焦点。"""
        if self._win is not win:
            return
        self._start_blur_watch(win, hwnd)

        def active():
            return self._win is win and win32._foreground_hwnd() == hwnd

        if not active():
            return
        peek_mod.set_own_hwnd(hwnd)
        # pywebview 创建隐藏窗时会先 Show 再 Hide，首次 Shown 的焦点可能已丢失。
        # 等待只发生在唤起线程，不能在 WinForms 线程同步执行 JS。
        for delay in (0, 0.05, 0.12, 0.25):
            if delay:
                time.sleep(delay)
            if not active():
                return
            try:
                _focus_control(win, hwnd)
            except Exception:
                log.debug("无法聚焦原生 WebView 控件", exc_info=True)
                if active():
                    win32._focus_webview_child(hwnd)
            # 首次导航慢时不提前耗尽重试次数。
            if not win.events.loaded.wait(5) or not active():
                return
            try:
                if win.evaluate_js("document.hasFocus()"):
                    return
            except Exception:
                log.debug("校验预览页焦点失败", exc_info=True)
        log.debug("预览页未确认键盘焦点")

    def _destroy_locked(self):
        win = self._win
        self._win = None
        self._cancel_blur_watch_locked()
        peek_mod.set_own_hwnd(None)
        if win is not None:
            try:
                win.destroy()
            except Exception:
                log.exception("销毁预览窗失败")

    def dismiss(self):
        """真销毁：窗口与内嵌媒体一起终止（Esc 或点击外部自动关闭）。"""
        with self._lock:
            win = self._win
            self._win = None
            self._cancel_blur_watch_locked()
            peek_mod.set_own_hwnd(None)
        if win is None:
            return False
        try:
            win.destroy()
            log.info("预览窗已销毁（媒体随窗终止）")
            return True
        except Exception:
            log.exception("销毁预览窗失败")
            return False

    # _JsApi._dismiss_feature 调 hide()；返回 True 即不走真销毁兜底
    hide = dismiss
    # 桌面退出收尾（force_close_popups）与热键重载的口子
    force_close = dismiss
    destroy = dismiss
    stop = dismiss
