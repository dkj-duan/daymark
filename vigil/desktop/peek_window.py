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

log = logging.getLogger("vigil.desktop.peek")


class PeekPopup:
    """HotkeyListener 的 popup 口子（show）；_JsApi 的 hide 口子（dismiss）。"""

    def __init__(self, base_url, feature, js_api_factory, force_topmost):
        self._url = base_url.rstrip("/") + feature.path
        self._feature = feature
        self._js_api_factory = js_api_factory
        self._force_topmost = force_topmost
        self._win = None
        self._lock = threading.Lock()
        # HTTP 关闭通道（api/peek_dismiss → peek.dismiss）：预览页 Esc 的
        # 独立保险，绕开 WebView 输入焦点与 pywebview 桥
        peek_mod.set_dismiss(self.dismiss)

    @property
    def key(self):
        return self._feature.key

    def show(self, foreground=None):
        # 注册自己的句柄：peek_context 据此放行「前台是预览窗」的空格
        # （媒体播放暂停归页面，钩子绝不吃）
        self._register_own_hwnd()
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
            onscreen = self._win is not None
        if onscreen and same:
            # 同文件且在屏：空格在 Explorer 侧本无副作用，吞掉即止
            # （收起只留 Esc；换文件才刷新）
            return
        self._rebuild()

    def _rebuild(self):
        """全新建预览窗；旧窗（换文件/过期场景）先真销毁。"""
        with self._lock:
            self._destroy_locked()
            import webview as wv
            win = wv.create_window(
                self._feature.title, self._url,
                width=self._feature.width, height=self._feature.height,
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
                if win in wins:
                    wins.remove(win)
                if self._win is win:
                    self._win = None
                    peek_mod.set_own_hwnd(None)

            def _loaded():
                if not self._feature.resizable:
                    return
                from .win32 import install_frameless_resize, window_hwnd
                hwnd = window_hwnd(win)
                if hwnd:
                    install_frameless_resize(hwnd)

            win.events.closed += _closed
            win.events.loaded += _loaded
        # show/居中/置顶/前台焦点都在 _force_topmost 的线程里做
        self._force_topmost(win)

    def _register_own_hwnd(self):
        try:
            from .win32 import window_hwnd
            peek_mod.set_own_hwnd(
                window_hwnd(self._win) if self._win else None)
        except Exception:
            log.debug("注册预览窗句柄失败", exc_info=True)

    def _destroy_locked(self):
        win = self._win
        self._win = None
        peek_mod.set_own_hwnd(None)
        if win is not None:
            try:
                win.destroy()
            except Exception:
                log.exception("销毁预览窗失败")

    def dismiss(self):
        """真销毁：窗口与内嵌媒体一起终止（Esc 的唯一关闭语义）。"""
        with self._lock:
            win = self._win
            self._win = None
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
