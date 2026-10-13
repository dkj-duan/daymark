"""IP 工具 API：信息（内网/公网/DNS）与站点延迟两条只读路由。"""
from __future__ import annotations

from .api_common import ApiError


class IpApiMixin:

    def ip_info(self, match, query, body):
        """GET /api/ip/info：内网 + 公网归属 + DNS 出口（网络失败降级在领域层）。"""
        from . import ip_tools
        try:
            return 200, ip_tools.info_report()
        except Exception as e:   # noqa: BLE001 - 探测页不因单点失败 500
            raise ApiError(502, f"IP 信息获取失败：{e}") from e

    def ip_latency(self, match, query, body):
        """GET /api/ip/latency：8 个站点并发 TCP 握手计时（约 0~3s）。"""
        from . import ip_tools
        try:
            return 200, {"targets": ip_tools.probe_latency()}
        except Exception as e:   # noqa: BLE001
            raise ApiError(502, f"延迟探测失败：{e}") from e
