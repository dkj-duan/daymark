"""Space 文件预览的热键弹窗适配器：取选中项 → 记 CURRENT → 委托隐藏复用小窗。

包一层 WebviewFeaturePopup（隐藏复用 + Quake 切换 + vigil-reshow 都是它
的既定语义）：HotkeyListener 只会 popup.show()，预览特有的「取资源管理器
选中项 / 同文件再按收起 / 换文件刷新」都收在这个适配器里。
"""
from __future__ import annotations

import logging
import threading
import time

from .. import peek as peek_mod

log = logging.getLogger("vigil.desktop.peek")


class PeekPopup:

    def __init__(self, base_url, feature, js_api_factory, force_topmost):
        from .feature_windows import WebviewFeaturePopup
        self._inner = WebviewFeaturePopup(base_url, feature, js_api_factory,
                                          force_topmost)
        self._lock = threading.Lock()
        # HTTP 关闭通道（api/peek_dismiss → peek.dismiss）：预览页 Esc/空格
        # 的独立保险，绕开复用窗焦点丢失时的桥失效
        peek_mod.set_dismiss(self._inner.hide)

    def show(self):
        # 注册自己的窗口句柄：peek_context 据此放行「前台是预览窗」的
        # 空格（媒体播放暂停归页面，钩子绝不吃）。
        try:
            from ..desktop.win32 import window_hwnd
            peek_mod.set_own_hwnd(
                window_hwnd(self._inner._win) if self._inner._win else None)
        except Exception:
            log.debug("注册预览窗句柄失败", exc_info=True)
        path = peek_mod.selected_file()
        if not path:
            # 钩子层已确认在资源管理器文件列表里——这里拿不到多半是选中为空
            # 或 comtypes 缺席；静默但留痕，不打扰用户
            log.info("文件预览：未取到选中文件（选中为空或 comtypes 未安装）")
            return
        with self._lock:
            same = peek_mod.CURRENT.get("path") == path
            peek_mod.CURRENT.update(path=path, at=time.time())
        if self._inner._onscreen:
            if same:
                return       # 同文件：空格在 Explorer 侧本无副作用，吞掉即止
                             # （收起只留 Esc——空格是媒体播放暂停，用户口径）
            # 换了文件：不经过 show()（它对在屏窗口是切换语义）。**不走
            # evaluate_js 派发事件**——pywebview 隐藏/复用窗上 evaluate_js
            # 可能丢包或永不返回（96bb6617 同族事故），第二次换文件就会
            # 表现成「Esc 也没反应」（页面还停在旧文件/旧监听状态）。
            # 统一退回 hide + show：窗还活着，重显接近零等待，页面走完整
            # 的 reshow 流程重新拉数据。
            self._inner.hide()
            time.sleep(0.05)             # 让 hide 的 ShowWindow 落定，避免闪烁竞态
        self._inner.show()

    def __getattr__(self, name):
        # HotkeyListener / 桌面收尾只认 show()，但保险起见其余属性全部
        # 透传内层（hide / stop / force_close 等如果被调用到）
        return getattr(self._inner, name)
