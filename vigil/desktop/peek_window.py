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

    def show(self):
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
                self._inner.hide()       # 同文件再按一次空格 = 收起（Quake 切换）
                return
            # 换了文件：不经过 show()（它对在屏窗口是切换语义），直接让页面
            # 重取当前目标；evaluate_js 不可用时退回 hide+show（webview 还
            # 活着，重显接近零等待）
            try:
                self._inner._win.evaluate_js(
                    "window.dispatchEvent(new Event('vigil-reshow'))")
                self._inner._force_topmost()
                return
            except Exception:
                self._inner.hide()
        self._inner.show()

    def __getattr__(self, name):
        # HotkeyListener / 桌面收尾只认 show()，但保险起见其余属性全部
        # 透传内层（hide / stop / force_close 等如果被调用到）
        return getattr(self._inner, name)
