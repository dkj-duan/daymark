"""手机传文件（局域网）API：会话开关 / 二维码 / 共享清单 / 收件列表。

会话对象懒挂在 Api 实例上（self._lan_share）；收件根目录 = 数据目录/mobile-inbox。
二维码直接复用 qr_tools（segno 缺失时降级为只给 URL 文本）。
"""
from __future__ import annotations

import os
import time

from .common import ApiError


class LanApiMixin:

    def _lan(self):
        share = getattr(self, "_lan_share", None)
        if share is None:
            from ..lan_share import LanShare
            share = LanShare(os.path.join(self.images_data_base_dir(), "mobile-inbox"))
            self._lan_share = share
        return share

    def _lan_qr(self, url: str) -> str:
        """URL → base64 PNG；segno 缺失返回空串（前端降级只显示链接）。"""
        try:
            from ..tools import qr_tools
            return qr_tools.generate(url, scale=6, border=2, fmt="png")["data"]
        except Exception:
            return ""

    def lan_status(self, match, query, body):
        from ..lan_share import lan_ip
        share = self._lan()
        running = share.running
        return 200, {
            "running": running,
            "url": share.url() if running else "",
            "qr": share.qr_b64 if running else "",
            "port": share.port,
            "lan_ip": lan_ip(),
            "expires_at": share.expires_at,
            "remaining_sec": max(0, int(share.expires_at - time.time()))
                if running else 0,
            "shared": share.shared_public(),
            "received": share.received_list(100),
            "inbox": share.inbox_root,
        }

    def lan_start(self, match, query, body):
        body = body or {}
        try:
            minutes = int(body.get("minutes") or 120)
        except (TypeError, ValueError) as e:
            raise ApiError(400, "会话时长无效") from e
        share = self._lan()
        r = share.start(minutes=minutes)
        qr = self._lan_qr(r["url"])
        share.qr_b64 = qr
        return 200, {"ok": True, "url": r["url"], "port": share.port,
                     "expires_at": r["expires_at"], "qr": qr}

    def lan_stop(self, match, query, body):
        self._lan().stop()
        return 200, {"ok": True}

    def lan_received_delete(self, match, query, body):
        """删除收件箱里的文件：路径必须严格位于 mobile-inbox 根目录内（防任意删除）。"""
        body = body or {}
        target = str(body.get("path") or "").strip().strip('"')
        if not target:
            raise ApiError(400, "缺少文件路径")
        share = self._lan()
        root = os.path.abspath(share.inbox_root)
        full = os.path.abspath(os.path.expanduser(target))
        if full != root and not full.startswith(root + os.sep):
            raise ApiError(403, "只能删除收件目录内的文件")
        if not os.path.isfile(full):
            raise ApiError(404, "文件不存在或已被删除")
        try:
            os.remove(full)
        except OSError as e:
            raise ApiError(500, f"删除失败：{e}") from e
        return 200, {"ok": True, "received": share.received_list(100)}

    def lan_shared_add(self, match, query, body):
        body = body or {}
        paths = body.get("paths")
        if not isinstance(paths, list) or not paths:
            raise ApiError(400, "请先选择要共享的文件")
        shared = self._lan().add_shared([str(p) for p in paths])
        return 200, {"ok": True, "shared": shared}

    def lan_shared_remove(self, match, query, body):
        body = body or {}
        try:
            index = int(body.get("index"))
        except (TypeError, ValueError) as e:
            raise ApiError(400, "索引无效") from e
        shared = self._lan().remove_shared(index)
        return 200, {"ok": True, "shared": shared}
