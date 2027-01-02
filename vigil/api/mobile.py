"""手机伴侣（原生 Android App）桌面管理 API Mixin。

提供给桌面端「手机传文件 → App 永久配对」面板调用：
- GET    /api/mobile/status
- POST   /api/mobile/service
- POST   /api/mobile/pair/start
- POST   /api/mobile/pair/cancel
- POST   /api/mobile/devices/<id>/permissions
- DELETE /api/mobile/devices/<id>
"""
from __future__ import annotations

import json
import logging
import os
import time

from ..settings_contract import mobile_settings
from .common import ApiError

log = logging.getLogger("vigil.api.mobile")


class MobileApiMixin:

    def _mobile_bridge(self, auto_boot: bool = False):
        bridge = getattr(self, "_mobile_svc", None)
        if bridge is None:
            from ..mobile import MobileBridge

            inbox_root = os.path.join(self.images_data_base_dir(), "mobile-inbox")
            bridge = MobileBridge(
                self.storage,
                inbox_root,
                data_dir=self.images_data_base_dir(),
                get_shared=lambda: self._lan().shared_snapshot(),
                get_clips=self._mshare_recent_clips,
                on_uploaded=self._mshare_on_uploaded,
                fire_event=self._mobile_fire_event,
                notifier=getattr(self, "notifier", None),
                scheduler=getattr(self, "scheduler", None),
            )
            self._mobile_svc = bridge
            if auto_boot:
                cfg = mobile_settings(self.storage)
                if cfg.get("auto_start"):
                    try:
                        bridge.start(port=cfg["port"], discovery_port=cfg["discovery_port"])
                    except OSError as exc:
                        log.warning("手机伴侣自启动端口 %d 被占用：%s", cfg["port"], exc)
        return bridge

    def _mobile_fire_event(self, event_name: str, payload: dict) -> None:
        sched = getattr(self, "scheduler", None)
        if sched is not None and hasattr(sched, "fire_event"):
            sched.fire_event(event_name, payload)

    def _mobile_qr(self, payload_str: str) -> str:
        try:
            from ..tools import qr_tools

            return qr_tools.generate(payload_str, scale=6, border=2, fmt="png")["data"]
        except Exception:
            return ""

    def mobile_status(self, match, query, body):
        from ..lan_share import lan_network_info
        from ..mobile import browse as browse_mod

        bridge = self._mobile_bridge()
        cfg = mobile_settings(self.storage)
        net = lan_network_info()
        data_dir = self.images_data_base_dir()
        roots = browse_mod.sanitize_roots(cfg.get("browse_roots") or [], data_dir=data_dir)
        suggested = []
        home = os.path.expanduser("~")
        for label, sub in (("桌面", "Desktop"), ("下载", "Downloads"), ("文档", "Documents")):
            cand = os.path.join(home, sub)
            blocked, _ = browse_mod.is_sensitive_root(cand, data_dir=data_dir)
            if not blocked:
                suggested.append({"name": label, "path": os.path.abspath(cand)})
        pair = bridge.pairing.current()
        pair_info = None
        if pair is not None and bridge.running:
            host = pair.host_ip or bridge.active_ip()
            payload = {
                "v": 1,
                "host": host,
                "port": bridge.port,
                "code": pair.code,
                "pc_name": cfg["device_name"],
                "pc_id": cfg["pc_id"],
            }
            pair_info = {
                "code": pair.code,
                "host": host,
                "port": bridge.port,
                "expires_at": pair.expires_at,
                "remaining_sec": max(0, int(pair.expires_at - time.time())),
                "payload": json.dumps(payload, ensure_ascii=False),
                "qr": bridge.pair_qr_b64,
            }
        return 200, {
            "ok": True,
            "running": bridge.running,
            "port": bridge.port if bridge.running else cfg["port"],
            "discovery_port": bridge.discovery_port if bridge.running else cfg["discovery_port"],
            "host_ip": bridge.active_ip(),
            "lan_ip": net["ip"],
            "lan_ips": net["candidates"],
            "tun_detected": net["tun_detected"],
            "tun_names": net["tun_names"],
            "pc_id": cfg["pc_id"],
            "pc_name": cfg["device_name"],
            "auto_start": cfg["auto_start"],
            "devices": self.storage.list_mobile_devices(),
            "browse_roots": roots,
            "suggested_roots": suggested,
            "pairing": pair_info,
        }

    def mobile_service_set(self, match, query, body):
        body = body or {}
        bridge = self._mobile_bridge()
        raw = self.storage.get_setting("mobile", {}) or {}
        stored = dict(raw) if isinstance(raw, dict) else {}

        if "port" in body:
            try:
                p = int(body["port"])
            except (TypeError, ValueError) as exc:
                raise ApiError(400, "端口号无效") from exc
            if not (1024 <= p <= 65535):
                raise ApiError(400, "端口号须在 1024~65535 之间")
            stored["port"] = p
        if "auto_start" in body:
            stored["auto_start"] = bool(body["auto_start"])
        if "device_name" in body:
            dn = str(body["device_name"] or "").strip()[:40]
            if dn:
                stored["device_name"] = dn
        if stored != raw:
            self.storage.set_setting("mobile", stored)

        cfg = mobile_settings(self.storage)
        if "ip" in body:
            try:
                bridge.set_host_ip(str(body.get("ip") or ""))
            except ValueError as exc:
                raise ApiError(400, str(exc)) from exc

        if "enabled" in body:
            want = bool(body["enabled"])
            if want:
                try:
                    bridge.start(port=cfg["port"], discovery_port=cfg["discovery_port"])
                except OSError as exc:
                    raise ApiError(409, f"启动伴侣服务失败（端口 {cfg['port']} 可能被占用）：{exc}") from exc
            else:
                bridge.stop()
        elif bridge.running and bridge.port != cfg["port"]:
            try:
                bridge.start(port=cfg["port"], discovery_port=cfg["discovery_port"])
            except OSError as exc:
                raise ApiError(409, f"切换端口失败：{exc}") from exc

        return self.mobile_status(match, query, body)

    def mobile_pair_start(self, match, query, body):
        body = body or {}
        bridge = self._mobile_bridge()
        cfg = mobile_settings(self.storage)
        host_ip = str(body.get("ip") or "").strip()
        if host_ip:
            try:
                bridge.set_host_ip(host_ip)
            except ValueError as exc:
                raise ApiError(400, str(exc)) from exc
        if not bridge.running:
            try:
                bridge.start(port=cfg["port"], discovery_port=cfg["discovery_port"])
            except OSError as exc:
                raise ApiError(409, f"启动伴侣服务失败：{exc}") from exc

        try:
            ttl_sec = int(body.get("ttl_sec") or 180)
        except (TypeError, ValueError):
            ttl_sec = 180
        host = bridge.active_ip()
        pair = bridge.pairing.start(host_ip=host, ttl_sec=ttl_sec)
        payload = {
            "v": 1,
            "host": host,
            "port": bridge.port,
            "code": pair.code,
            "pc_name": cfg["device_name"],
            "pc_id": cfg["pc_id"],
        }
        payload_str = json.dumps(payload, ensure_ascii=False)
        qr = self._mobile_qr(payload_str)
        bridge.pair_qr_b64 = qr
        return 200, {
            "ok": True,
            "code": pair.code,
            "host": host,
            "port": bridge.port,
            "pc_name": cfg["device_name"],
            "pc_id": cfg["pc_id"],
            "expires_at": pair.expires_at,
            "remaining_sec": max(0, int(pair.expires_at - time.time())),
            "payload": payload_str,
            "qr": qr,
        }

    def mobile_pair_cancel(self, match, query, body):
        bridge = self._mobile_bridge()
        bridge.pairing.cancel()
        bridge.pair_qr_b64 = ""
        return 200, {"ok": True}

    def mobile_device_permissions(self, match, query, body):
        device_id = match.group(1)
        patch = body if isinstance(body, dict) else {}
        updated = self.storage.update_mobile_device_permissions(device_id, patch)
        if not updated:
            raise ApiError(404, "设备不存在或已被撤销")
        bridge = self._mobile_bridge()
        if bridge.running:
            bridge.publish_event("status")
        return 200, {"ok": True, "device": updated}

    def mobile_device_delete(self, match, query, body):
        device_id = match.group(1)
        bridge = self._mobile_bridge()
        bridge.tickets.revoke_device(device_id)
        bridge.events.close_device(device_id)
        if not self.storage.delete_mobile_device(device_id):
            raise ApiError(404, "设备不存在")
        return 200, {"ok": True, "devices": self.storage.list_mobile_devices()}

    def mobile_browse_roots_set(self, match, query, body):
        from ..mobile import browse as browse_mod

        body = body or {}
        action = str(body.get("action") or "add").strip().lower()
        data_dir = self.images_data_base_dir()
        raw = self.storage.get_setting("mobile", {}) or {}
        stored = dict(raw) if isinstance(raw, dict) else {}
        current = browse_mod.sanitize_roots(stored.get("browse_roots") or [], data_dir=data_dir)

        if action == "add":
            path_str = str(body.get("path") or "").strip()
            name_str = str(body.get("name") or "").strip()[:60]
            blocked, reason = browse_mod.is_sensitive_root(path_str, data_dir=data_dir)
            if blocked:
                raise ApiError(400, reason or "该目录不允许加入手机只读白名单")
            if len(current) >= browse_mod.MAX_BROWSE_ROOTS:
                raise ApiError(400, f"最多配置 {browse_mod.MAX_BROWSE_ROOTS} 个授权目录")
            resolved = os.path.abspath(os.path.expanduser(path_str))
            if not any(os.path.normcase(r["path"]) == os.path.normcase(resolved) for r in current):
                current.append({
                    "name": name_str or os.path.basename(resolved) or resolved,
                    "path": resolved,
                })
        elif action == "remove":
            target_path = str(body.get("path") or "").strip()
            current = [
                r for r in current
                if os.path.normcase(r["path"]) != os.path.normcase(target_path)
            ]
        else:
            raise ApiError(400, "action 必须是 add 或 remove")

        stored["browse_roots"] = [{"name": r["name"], "path": r["path"]} for r in current]
        self.storage.set_setting("mobile", stored)
        bridge = self._mobile_bridge()
        if bridge.running:
            bridge.publish_event("status")
        return self.mobile_status(match, query, body)
