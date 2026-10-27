"""全局启动器 API（浏览器模式降级路径；桌面模式走 pywebview 桥免鉴权直读）。

方法定义在 Mixin 上，由 vigil.api.Api 继承。
"""
from __future__ import annotations

from .common import ApiError


class LauncherApiMixin:

    def launcher_search(self, match, query, body):
        from .. import launcher
        q = str((query.get("q") or [""])[0]).strip()
        return 200, {"items": launcher.build_results(self.storage, q)}

    def launcher_exec(self, match, query, body):
        """执行结果。navigate 交由前端在浏览器里跳转（桌面模式桥内已处理）。"""
        from .. import launcher
        item = body.get("item")
        if not isinstance(item, dict):
            raise ApiError(400, "缺少 result 对象")
        return 200, launcher.execute(self.storage, item, scheduler=self.scheduler,
                                     lan_send=self._lan_send_files)

    def launcher_clipboard(self, match, query, body):
        """打开启动器时读一次系统剪贴板：返回识别后的内容卡与动作。"""
        from .. import launcher_content
        return 200, {"content": launcher_content.clipboard_content(self.storage)}

    def launcher_detect(self, match, query, body):
        """粘贴/拖放的内容识别（浏览器或桥拿不到系统剪贴板时用）。"""
        from .. import launcher_content
        text = str((body or {}).get("text") or "")
        paths = (body or {}).get("paths")
        if paths is not None and not isinstance(paths, list):
            raise ApiError(400, "paths 必须是数组")
        return 200, {"content": launcher_content.detect_content(
            self.storage, text=text, paths=paths)}
