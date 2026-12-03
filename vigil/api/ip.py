"""IP 工具 API：信息（内网/公网/DNS）与站点延迟两条只读路由。"""
from __future__ import annotations

from .common import ApiError


class IpApiMixin:

    def ip_info(self, match, query, body):
        """GET /api/ip/info：内网 + 公网归属 + DNS 出口（网络失败降级在领域层）。"""
        from .. import ip_tools
        try:
            return 200, ip_tools.info_report()
        except Exception as e:   # noqa: BLE001 - 探测页不因单点失败 500
            raise ApiError(502, f"IP 信息获取失败：{e}") from e

    def ip_local(self, match, query, body):
        """GET /api/ip/local：只取本机地址，给首屏快速展示。"""
        from .. import ip_tools
        try:
            return 200, {"local": ip_tools.local_ips()}
        except Exception as e:  # noqa: BLE001 - 单块探测失败时让其他卡片照常加载
            raise ApiError(502, f"内网 IP 获取失败：{e}") from e

    def ip_domestic(self, match, query, body):
        """GET /api/ip/domestic：独立查询境内直连出口。"""
        from .. import ip_tools
        try:
            return 200, {"domestic": ip_tools.domestic_info()}
        except Exception as e:  # noqa: BLE001 - 单侧失败不阻塞另一出口
            raise ApiError(502, f"境内出口获取失败：{e}") from e

    def ip_foreign(self, match, query, body):
        """GET /api/ip/foreign：独立查询境外代理出口。"""
        from .. import ip_tools
        try:
            return 200, {"foreign": ip_tools.foreign_info()}
        except Exception as e:  # noqa: BLE001 - 单侧失败不阻塞另一出口
            raise ApiError(502, f"境外出口获取失败：{e}") from e

    def ip_dns(self, match, query, body):
        """GET /api/ip/dns：独立查询公共 DNS 看到的出口。"""
        from .. import ip_tools
        try:
            return 200, {"dns": ip_tools.dns_out()}
        except Exception as e:  # noqa: BLE001 - 单块探测失败时保留其他结果
            raise ApiError(502, f"DNS 出口获取失败：{e}") from e

    def ip_latency(self, match, query, body):
        """GET /api/ip/latency：8 个站点并发 TCP 握手计时（约 0~3s）。"""
        from .. import ip_tools
        try:
            return 200, {"targets": ip_tools.probe_latency()}
        except Exception as e:   # noqa: BLE001
            raise ApiError(502, f"延迟探测失败：{e}") from e
