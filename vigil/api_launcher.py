"""全局启动器 API（浏览器模式降级路径；桌面模式走 pywebview 桥免鉴权直读）。

方法定义在 Mixin 上，由 vigil.api.Api 继承。
"""
from __future__ import annotations

from .api_common import ApiError


class LauncherApiMixin:

    def launcher_search(self, match, query, body):
        from . import launcher
        q = str((query.get("q") or [""])[0]).strip()
        return 200, {"items": launcher.build_results(self.storage, q)}

    def launcher_exec(self, match, query, body):
        """执行结果。navigate 交由前端在浏览器里跳转（桌面模式桥内已处理）。"""
        from . import launcher
        item = body.get("item")
        if not isinstance(item, dict):
            raise ApiError(400, "缺少 result 对象")
        return 200, launcher.execute(self.storage, item)
