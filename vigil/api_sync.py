"""云同步。

方法定义在 Mixin 上，由 vigil.api.Api 继合，对外仍是 Api 实例方法。
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import traceback

from .api_common import (
    ApiError,
    MONITOR_TYPES,
    HTTP_METHODS,
    RANGES,
    SESSION_TTL_MS,
    SEVERITY as _SEVERITY,
    _clamp,
    _clamp_int,
)
from .checker import check, parse_headers, split_host_port
from .storage import now_ms


class SyncApiMixin:

    # ---------- 云同步 ----------

    def _sync_settings_masked(self) -> dict:
        from . import sync as sync_mod
        from . import cloud as cloud_mod
        cfg = sync_mod.settings(self.storage)
        out = {k: cfg[k] for k in ("enabled", "provider", "region", "bucket",
                                   "prefix", "space_id", "image_pull_max_mb",
                                   "auto_sync", "auto_sync_sec")}
        out["has_ak"] = bool(cfg.get("access_key_id"))
        out["has_sk"] = bool(cfg.get("access_key_secret"))
        out["access_key_id"] = ""
        out["access_key_secret"] = ""
        out["available"] = cloud_mod.sdk_available()
        return out

    def _save_sync_settings(self, s_in):
        from . import sync as sync_mod
        from . import cloud as cloud_mod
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
        # AK/SK：缺键不动、None 清除、非空覆盖（与邮件授权码同一套约定）
        for k in ("access_key_id", "access_key_secret"):
            if k in s_in:
                v = s_in[k]
                if v is None:
                    new.pop(k, None)
                elif str(v).strip():
                    new[k] = str(v).strip()
        self.storage.set_setting("sync", new)

    def _sync_cfg_or_400(self):
        from . import sync as sync_mod
        cfg = sync_mod.settings(self.storage)
        ok, err = sync_mod.cfg_ready(cfg)
        if not ok:
            raise ApiError(400, err)
        return cfg

    def sync_status(self, match, query, body):
        from . import sync as sync_mod
        cfg = sync_mod.settings(self.storage)
        st = lambda k, d=None: self.storage.get_sync_state(k, d)
        try:
            conflicts = json.loads(st("conflict_notice", "") or "[]")
        except ValueError:
            conflicts = []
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

    def sync_push(self, match, query, body):
        cfg = self._sync_cfg_or_400()
        queued = self._submit_sync_job("push")
        if not queued:
            return 200, {"ok": True, "queued": False, "message": "已有同步任务在进行"}
        return 200, {"ok": True, "queued": True}

    def sync_pull(self, match, query, body):
        cfg = self._sync_cfg_or_400()
        queued = self._submit_sync_job("pull")
        if not queued:
            return 200, {"ok": True, "queued": False, "message": "已有同步任务在进行"}
        return 200, {"ok": True, "queued": True}

    def sync_progress(self, match, query, body):
        from . import sync as sync_mod
        return 200, sync_mod.get_progress()

    def sync_discover(self, match, query, body):
        """列出云端已有空间（新设备一键恢复的第一步）。凭证可临时传入。"""
        from . import sync as sync_mod
        from . import cloud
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
        from . import sync as sync_mod
        from . import cloud
        if str(body.get("confirm") or "").strip() != "daymark":
            raise ApiError(400, "请输入 daymark 确认清空云端")
        cfg = self._sync_cfg_or_400()
        try:
            client = cloud.build_client(cfg)
        except cloud.CloudError as e:
            raise ApiError(400, str(e))
        n = sync_mod.clean_cloud(client, cfg)
        return 200, {"ok": True, "deleted": n}

    def _submit_sync_job(self, kind: str) -> bool:
        """交给调度器的单飞同步线程。CLI 直跑模式没有调度器时同步执行。"""
        runner = getattr(self.scheduler, "submit_sync", None)
        if runner is not None:
            return runner(kind)
        from . import sync as sync_mod
        sync_mod.run_once(self.storage, kind)
        return True
