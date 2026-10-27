"""手机传文件（局域网）API：会话开关 / 二维码 / 共享清单 / 收件列表。

会话对象懒挂在 Api 实例上（self._lan_share）；收件根目录 = 数据目录/mobile-inbox。
二维码直接复用 qr_tools（segno 缺失时降级为只给 URL 文本）。
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid

from ..settings_contract import lan_settings
from .common import ApiError
from .jobs import job_get, job_put, job_update

log = logging.getLogger("vigil.api.lan")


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


class LanTransferApiMixin:
    """局域网设备直传（设备 ↔ 设备）的 API。

    与上面 LanApiMixin（手机传文件）是两条链路：这边对端是另一台电脑，
    走配对码 + HMAC 签名互认，文件流式直传。**服务的开与关是运行态**，
    不落库——用户要求「不用就关」，所以关掉是真关（不留监听端口）。
    """

    def _lan_svc(self):
        """取（并按需创建）传输服务；auto_start 开着时随应用启动自动拉起。"""
        svc = getattr(self, "_lan_transfer", None)
        if svc is None:
            from ..lan_transfer import LanTransfer
            cfg = lan_settings(self.storage)
            inbox = (cfg.get("inbox")
                     or os.path.join(self.images_data_base_dir(), "lan-inbox"))
            name = (cfg.get("device_name")
                    or os.environ.get("COMPUTERNAME") or "日迹设备")
            svc = LanTransfer(self.storage, inbox, name,
                              on_received=self._lan_on_received)
            self._lan_transfer = svc
            if cfg.get("auto_start"):
                try:
                    svc.start()
                except Exception as e:
                    log.warning("局域网传输：随应用启动失败：%s", e)
        return svc

    def _lan_on_received(self, file_name: str, peer_name: str, path: str):
        """收到文件：桌面弹一张提醒（浏览器模式没有桌面弹窗就跳过）。"""
        popup = getattr(self.notifier, "desktop_popup", None)
        if not popup:
            return
        try:
            popup(f"收到局域网文件 · {file_name}", f"来自 {peer_name}", "", "remind")
        except Exception as e:
            log.warning("局域网传输：收件提醒失败：%s", e)

    def _lan_payload(self) -> dict:
        svc = self._lan_svc()
        st = svc.status()
        st["peers"] = svc.peers()
        st["transfers"] = self.storage.list_lan_transfers(50)
        st["settings"] = lan_settings(self.storage)
        return st

    # ---- 服务开关 ----

    def lan_service(self, match, query, body):
        return 200, self._lan_payload()

    def lan_service_set(self, match, query, body):
        """开启/关闭传输服务。关闭 = 释放监听端口（真关闭，不是「不响应」）。"""
        body = body or {}
        svc = self._lan_svc()
        want = bool(body.get("enabled"))
        if want and not svc.running:
            cfg = lan_settings(self.storage)
            if cfg.get("device_name"):
                svc.device_name = cfg["device_name"]
            svc.start()
        elif not want and svc.running:
            svc.stop()
        return 200, self._lan_payload()

    # ---- 配对 ----

    def lan_pair(self, match, query, body):
        body = body or {}
        svc = self._lan_svc()
        if not svc.running:
            raise ApiError(400, "请先开启局域网传输")
        try:
            port = int(body.get("port") or 0)
        except (TypeError, ValueError):
            port = 0
        try:
            r = svc.pair_with(str(body.get("ip") or ""), port,
                              str(body.get("code") or ""))
        except ValueError as e:
            raise ApiError(400, str(e)) from e
        except ConnectionError as e:
            raise ApiError(502, str(e)) from e
        except OSError as e:
            raise ApiError(502, f"连不上对方：{e}") from e
        return 200, {**r, "peers": svc.peers()}

    def lan_peers_remove(self, match, query, body):
        body = body or {}
        svc = self._lan_svc()
        svc.remove_peer(str(body.get("device_id") or ""))
        return 200, {"ok": True, "peers": svc.peers()}

    # ---- 发送 ----

    def lan_send(self, match, query, body):
        body = body or {}
        svc = self._lan_svc()
        if not svc.running:
            raise ApiError(400, "请先开启局域网传输")
        peer_id = str(body.get("peer_id") or "").strip()
        path = str(body.get("path") or "").strip().strip('"')
        if not peer_id:
            raise ApiError(400, "请选择要发送到的设备")
        if not path or not os.path.isfile(path):
            raise ApiError(400, "文件不存在或已被移动")
        peer = self.storage.get_lan_peer(peer_id) or {}
        size = os.path.getsize(path)
        tid = uuid.uuid4().hex[:12]
        job_put(tid, {"status": "running", "percent": 0, "sent": 0, "size": size,
                       "file_name": os.path.basename(path), "peer_id": peer_id,
                       "peer_name": str(peer.get("name") or peer_id),
                       "started": time.time(), "error": ""})
        self.storage.add_lan_transfer(
            tid, "out", peer_id, str(peer.get("name") or peer_id),
            os.path.basename(path), size, "sending")
        threading.Thread(target=self._lan_send_worker,
                         args=(tid, peer_id, path),
                         name=f"vigil-lan-send-{tid}", daemon=True).start()
        return 200, {"ok": True, "tid": tid}

    def _lan_send_worker(self, tid: str, peer_id: str, path: str):
        svc = getattr(self, "_lan_transfer", None)
        if svc is None:
            return

        def on_progress(sent: int, size: int):
            job_update(tid, sent=sent, size=size,
                       percent=int(sent * 100 / size) if size else 0)

        try:
            r = svc.send_file(peer_id, path, tid, on_progress=on_progress)
            job_update(tid, status="done", percent=100, sent=int(r.get("sent") or 0),
                       path=str(r.get("saved_path") or ""))
            self.storage.update_lan_transfer(tid, state="done",
                                             local_path=str(r.get("saved_path") or ""))
        except InterruptedError:
            job_update(tid, status="cancelled")
            self.storage.update_lan_transfer(tid, state="cancelled")
        except Exception as e:
            log.warning("局域网传输：发送失败：%s", e)
            job_update(tid, status="failed", error=str(e))
            self.storage.update_lan_transfer(tid, state="failed", error=str(e))

    def lan_transfer_status(self, match, query, body):
        tid = str(match.group(1) or "")
        job = job_get(tid) or {}
        row = self.storage.get_lan_transfer(tid) or {}
        return 200, {"ok": True, "job": job, "row": row}

    def lan_transfer_cancel(self, match, query, body):
        body = body or {}
        tid = str(body.get("tid") or "").strip()
        if not tid:
            raise ApiError(400, "缺少传输编号")
        svc = self._lan_svc()
        # 已经传完的别再标成「已取消」——对方文件都收到了（2026-10-27 用户实撞：
        # 页面卡在进行中，用户点了取消，对面其实早就收好了）
        job = job_get(tid) or {}
        row = self.storage.get_lan_transfer(tid) or {}
        current = str(job.get("status") or row.get("state") or "")
        if current in ("done", "failed", "cancelled"):
            return 200, {"ok": True, "tid": tid, "status": current, "already": True}
        svc.cancel(tid)
        job_update(tid, status="cancelled")
        self.storage.update_lan_transfer(tid, state="cancelled")
        return 200, {"ok": True, "tid": tid, "status": "cancelled", "already": False}

    def lan_transfers(self, match, query, body):
        return 200, {"ok": True,
                     "transfers": self.storage.list_lan_transfers(100)}

