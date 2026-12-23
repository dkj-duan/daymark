"""云同步。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import logging
import re

from .common import (
    ApiError,
    _clamp_int,
)

log = logging.getLogger("vigil.syncapi")


class SyncApiMixin:

    # ---------- 云同步 ----------

    def _sync_settings_masked(self) -> dict:
        from .. import sync as sync_mod
        from .. import cloud as cloud_mod
        cfg = sync_mod.settings(self.storage)
        out = {k: cfg[k] for k in ("enabled", "provider", "region", "bucket",
                                   "prefix", "space_id", "image_pull_max_mb",
                                   "auto_sync", "auto_sync_sec",
                                   "webdav_url", "webdav_user", "modules")}
        out["has_ak"] = bool(cfg.get("access_key_id"))
        out["has_sk"] = bool(cfg.get("access_key_secret"))
        out["has_webdav_password"] = bool(cfg.get("webdav_password"))
        out["access_key_id"] = ""
        out["access_key_secret"] = ""
        out["webdav_password"] = ""
        out["available"] = cloud_mod.sdk_available() or cfg.get("provider") == "webdav"
        return out

    def _save_sync_settings(self, s_in):
        from .. import sync as sync_mod
        from .. import cloud as cloud_mod
        if not isinstance(s_in, dict):
            return
        old = sync_mod.settings(self.storage)
        new = dict(old)
        if "enabled" in s_in:
            new["enabled"] = bool(s_in["enabled"])
        if "provider" in s_in and s_in["provider"] in cloud_mod.PROVIDERS:
            new["provider"] = s_in["provider"]
        if "region" in s_in:
            new["region"] = str(s_in["region"] or "").strip()[:64]
        if "bucket" in s_in:
            new["bucket"] = str(s_in["bucket"] or "").strip()[:128]
        if "prefix" in s_in:
            p = str(s_in["prefix"] or "").strip().strip("/")
            new["prefix"] = p if re.fullmatch(r"[\w\-/]{1,60}", p or "") else "daymark"
        if "space_id" in s_in:
            sp = str(s_in["space_id"] or "").strip().strip("/")
            if sp and not re.fullmatch(r"[\w\-]{1,40}", sp):
                raise ApiError(400, "空间 ID 只能包含字母、数字、- 和 _")
            new["space_id"] = sp or "default"
        if "image_pull_max_mb" in s_in:
            new["image_pull_max_mb"] = _clamp_int(s_in["image_pull_max_mb"], 0, 2048, 20)
        if "auto_sync" in s_in:
            new["auto_sync"] = bool(s_in["auto_sync"])
        if "auto_sync_sec" in s_in:
            new["auto_sync_sec"] = _clamp_int(s_in["auto_sync_sec"], 60, 3600, 300)
        if "webdav_url" in s_in:
            new["webdav_url"] = str(s_in["webdav_url"] or "").strip()[:300]
        if "webdav_user" in s_in:
            new["webdav_user"] = str(s_in["webdav_user"] or "").strip()[:120]
        if "modules" in s_in and isinstance(s_in["modules"], list):
            allowed = set(sync_mod.ALL_SYNC_MODULES)
            new["modules"] = [m for m in s_in["modules"] if m in allowed]
        # AK/SK/WebDAV 密码：缺键不动、None 清除、非空覆盖（与邮件授权码同一套约定）
        for k in ("access_key_id", "access_key_secret", "webdav_password"):
            if k in s_in:
                v = s_in[k]
                if v is None:
                    new.pop(k, None)
                elif str(v).strip():
                    new[k] = str(v).strip()
        self.storage.set_setting("sync", new)

    def _sync_cfg_or_400(self):
        from .. import sync as sync_mod
        cfg = sync_mod.settings(self.storage)
        ok, err = sync_mod.cfg_ready(cfg)
        if not ok:
            raise ApiError(400, err)
        return cfg

    def sync_status(self, match, query, body):
        from .. import sync as sync_mod
        cfg = sync_mod.settings(self.storage)
        st = lambda k, d=None: self.storage.get_sync_state(k, d)
        conflicts = self.storage.sync_conflicts()
        return 200, {
            **self._sync_settings_masked(),
            "device_id": sync_mod.device_id(self.storage),
            "configured": sync_mod.cfg_ready(cfg)[0],
            "last_push_at": int(st("last_push_at") or 0),
            "last_pull_at": int(st("last_pull_at") or 0),
            "last_push_count": int(st("last_push_count") or 0),
            "last_pull_count": int(st("last_pull_count") or 0),
            "last_push_at_cloud": int(st("last_push_at_cloud") or 0),
            "last_error": st("last_error", ""),
            "conflicts": conflicts if isinstance(conflicts, list) else [],
            "progress": sync_mod.get_progress(),
            "blob_states": self.storage.blob_state_counts(),
            "dirty": sync_mod.is_dirty(self.storage),
        }

    def sync_conflict_ack(self, match, query, body):
        self.storage.ack_sync_conflict(int(match.group(1)))
        return 200, {"conflicts": self.storage.sync_conflicts()}

    def sync_push(self, match, query, body):
        self._sync_cfg_or_400()
        queued = self._submit_sync_job("push")
        if not queued:
            return 200, {"ok": True, "queued": False, "message": "已有同步任务在进行"}
        return 200, {"ok": True, "queued": True}

    def sync_pull(self, match, query, body):
        self._sync_cfg_or_400()
        queued = self._submit_sync_job("pull")
        if not queued:
            return 200, {"ok": True, "queued": False, "message": "已有同步任务在进行"}
        return 200, {"ok": True, "queued": True}

    def sync_progress(self, match, query, body):
        from .. import sync as sync_mod
        return 200, sync_mod.get_progress()

    def sync_discover(self, match, query, body):
        """列出云端已有空间（新设备一键恢复的第一步）。凭证可临时传入。"""
        from .. import sync as sync_mod
        from .. import cloud
        cfg = sync_mod.settings(self.storage)
        if isinstance(body.get("access_key_id"), str) and body["access_key_id"].strip():
            cfg["access_key_id"] = body["access_key_id"].strip()
        if isinstance(body.get("access_key_secret"), str) and body["access_key_secret"].strip():
            cfg["access_key_secret"] = body["access_key_secret"].strip()
        for k in ("region", "bucket", "prefix"):
            if isinstance(body.get(k), str) and body[k].strip():
                cfg[k] = body[k].strip()
        ok, err = sync_mod.cfg_ready(cfg)
        if not ok:
            raise ApiError(400, err)
        try:
            client = cloud.build_client(cfg)
            spaces = sync_mod.discover_spaces(client, cfg)
        except cloud.CloudError as e:
            raise ApiError(400, str(e))
        except Exception as e:
            raise ApiError(500, f"连接云端失败：{e}")
        return 200, {"spaces": spaces}

    def sync_clean_cloud(self, match, query, body):
        """清空云端（危险）：删除本空间下全部对象。需输入确认词 daymark。
        只删云端，本机数据不动；误删保护由周备份兜底。"""
        from .. import sync as sync_mod
        from .. import cloud
        if str(body.get("confirm") or "").strip() != "daymark":
            raise ApiError(400, "请输入 daymark 确认清空云端")
        cfg = self._sync_cfg_or_400()
        try:
            client = cloud.build_client(cfg)
        except cloud.CloudError as e:
            raise ApiError(400, str(e))
        n = sync_mod.clean_cloud(client, cfg)
        return 200, {"ok": True, "deleted": n}

    def sync_blobs_cleanup(self, match, query, body):
        """把「补拉 404」的失效附件记录标记为 gone（不再重试/不再传染）。

        只动元数据不动任何用户内容：这些 blob 的字节在云端已不存在，
        补拉永远失败；gone 行在附件卡片显示「云端已不存在」，手动点
        「拉取」仍可救回。"""
        from .. import sync as sync_mod
        cfg = sync_mod.settings(self.storage)
        if not sync_mod.cfg_ready(cfg)[0]:
            raise ApiError(400, "请先配置云同步")
        n = self.storage.blob_give_up_missing()
        return 200, {"ok": True, "marked": n}

    def sync_devices(self, match, query, body):
        """云端设备快照列表（本机标注），供同步页的设备管理。"""
        from .. import cloud
        from .. import sync as sync_mod
        cfg = self._sync_cfg_or_400()
        try:
            client = cloud.build_client(cfg)
        except cloud.CloudError as e:
            raise ApiError(400, str(e))
        prefix = f"{sync_mod.root_prefix(cfg)}/devices/"
        items = []
        try:
            for k in client.list_keys(prefix, limit=200):
                device = k[len(prefix):]
                items.append({
                    "device": device,
                    "self": device == sync_mod.device_id(self.storage),
                })
        except cloud.CloudError as e:
            raise ApiError(502, f"列举云端设备失败：{e}")
        items.sort(key=lambda x: (not x["self"], x["device"]))
        return 200, {"ok": True, "devices": items}

    def sync_device_delete(self, match, query, body):
        """删除某台设备的云端快照（设备报废/重装后清册用）。本机快照不可删——
        删了会在下次 push 重建，且本机同步游标会混乱。"""
        from .. import cloud
        from .. import sync as sync_mod
        cfg = self._sync_cfg_or_400()
        device = str(body.get("device") or "").strip()
        if not device or "/" in device or ".." in device:
            raise ApiError(400, "设备名无效")
        if device == sync_mod.device_id(self.storage):
            raise ApiError(400, "不能删除本机设备（先在其它设备上操作，或直接清空云端）")
        try:
            client = cloud.build_client(cfg)
        except cloud.CloudError as e:
            raise ApiError(400, str(e))
        key = sync_mod.device_key(cfg, device)
        try:
            client.delete_object(key)
        except cloud.CloudError as e:
            raise ApiError(502, f"删除云端快照失败：{e}")
        log.info("已删除云端设备快照：%s", device)
        return 200, {"ok": True}

    def _submit_sync_job(self, kind: str) -> bool:
        """交给调度器的单飞同步线程。CLI 直跑模式没有调度器时同步执行。"""
        runner = getattr(self.scheduler, "submit_sync", None)
        if runner is not None:
            return runner(kind)
        from .. import sync as sync_mod
        sync_mod.run_once(self.storage, kind)
        return True
