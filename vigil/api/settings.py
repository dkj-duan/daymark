"""设置 / 头像 / 各域设置保存 / 通知测试。

方法定义在 Mixin 上，由 vigil.api.Api 组合，对外仍是 Api 实例方法。
设置键位与默认值契约见 settings_contract.py；图片处理 API 见 api_images.py。
"""
from __future__ import annotations

import json
import logging
import os
import re
import traceback
import uuid

from .common import (
    ApiError,
    _clamp_int,
)
from .settings_avatar import SettingsAvatarMixin
from .settings_domains import SettingsDomainsMixin
from ..settings_contract import (
    _ai_temperature,
    _reasoning_effort,
    _target_lang_val,
    _translate_engine_val,
    _translate_providers_val,
    _translate_thinking_val,
    _thinking_val,
    ai_view,
    app_view,
    domain_defaults,
    audio_view,
    clipboard_view,
    files_view,
    github_view,
    life_view,
    lan_view,
    llm_registry,
    llm_registry_view,
    model_catalog,
    pdfs_view,
    qr_view,
    images_view,
    llm_view,
    memory_view,
    record_view,
    todo_view,
    updater_view,
    videos_view,
)
from ..storage import now_ms

log = logging.getLogger("vigil.api.settings")


class SettingsApiMixin(SettingsAvatarMixin, SettingsDomainsMixin):

    def get_settings(self, match, query, body):
        from .. import reports as reports_mod
        from .. import devlog as devlog_mod
        from .. import autostart

        notify = json.loads(json.dumps(self.notifier.settings()))  # 深拷贝
        mail = notify.get("email") or {}
        if mail.get("password"):
            mail["has_password"] = True
            mail["password"] = ""
        report = dict(reports_mod.report_settings(self.storage) or {})
        if "hotkey_enabled" not in report:
            report["hotkey_enabled"] = True
        report.setdefault("hotkey", "ctrl+alt+d")
        profile = dict(self.storage.get_setting("profile", {}) or {})
        profile["avatar_url"] = self._avatar_url(profile)
        return 200, {
            "notify": notify,
            "retention_days": self.storage.get_setting("retention_days", 30),
            "ui_password_set": bool(self.storage.get_setting("ui_password_hash")),
            "report": {**report, "llm": llm_view(report.get("llm"))},
            "profile": profile,
            "autostart": {"enabled": autostart.is_enabled(),
                          "supported": autostart.supported()},
            "clipboard": clipboard_view(self.storage.get_setting("clipboard", {})),
            "todo": todo_view(self.storage.get_setting("todo", {})),
            "devlog": {
                **devlog_mod.settings(self.storage),
                "default_prompt": devlog_mod.DEFAULT_PROMPT,
                "default_draft_template": devlog_mod.DEFAULT_DRAFT_TEMPLATE,
                "hard_rule": devlog_mod.HARD_RULE,
                "placeholders": list(devlog_mod.PLACEHOLDERS),
                "draft_placeholders": list(devlog_mod.DRAFT_PLACEHOLDERS),
            },
            "sync": self._sync_settings_masked(),
            "app": app_view(self.storage.get_setting("app", {})),
            "updater": updater_view(self.storage.get_setting("updater", {})),
            "images": images_view(self.storage.get_setting("images", {})),
            "videos": videos_view(self.storage.get_setting("videos", {})),
            "record": record_view(self.storage.get_setting("record", {})),
            "ssh": {**domain_defaults("ssh"),
                    **(self.storage.get_setting("ssh", {}) or {})},
            "ip": {**domain_defaults("ip"),
                   **(self.storage.get_setting("ip", {}) or {})},
            "memory": memory_view(self.storage.get_setting("memory", {})),
            "audio": audio_view(self.storage.get_setting("audio", {})),
            "pdfs": pdfs_view(self.storage.get_setting("pdfs", {})),
            "qr": qr_view(self.storage.get_setting("qr", {})),
            "life": life_view(self.storage.get_setting("life", {})),
            "github": github_view(self.storage.get_setting("github", {})),
            "files": files_view(self.storage.get_setting("files", {})),
            "lan": lan_view(self.storage.get_setting("lan", {})),
            "ai": ai_view(self.storage.get_setting("ai", {})),
            "llm": llm_registry_view(llm_registry(self.storage)),
        }

    def save_settings(self, match, query, body):
        """设置保存入口：整体一个事务，中途任何校验失败都不落库。

        以前是顺序 set_setting，每条独立提交——后面的热键冲突校验一旦失败，
        前面十几个域已经写进去了，用户看到"保存失败"却不知道哪些改动生效了。
        现在 _apply_settings 里的写全在一个事务里，异常回滚成"什么都没改"。
        进程内副作用（ffmpeg 覆盖、热键热重载）一律推迟到提交之后，避免
        "内存改了、库里没改"的错位。
        """
        with self.storage.transaction():
            pending_ffmpeg = self._apply_settings(body)
        if pending_ffmpeg is not None:
            from ..tools import video_tools
            video_tools.set_ffmpeg_override(pending_ffmpeg)
        self._reload_hotkey_listeners()
        return 200, {"ok": True}

    def _apply_settings(self, body):
        """把请求体写进各设置域（事务内执行，只做校验与落库，不碰进程状态）。

        返回 None 表示 ffmpeg 路径未改动；返回字符串（可为空串 = 清除）表示
        提交成功后需要把该值应用到 video_tools 的内存覆盖。
        """
        pending_ffmpeg = None
        old = self.notifier.settings()
        new = dict(old)
        n = body.get("notify") or {}
        if "toast" in n:
            new["toast"] = bool(n["toast"])
        if "desktop_popup" in n:
            new["desktop_popup"] = bool(n["desktop_popup"])
        if "webhooks" in n and isinstance(n["webhooks"], list):
            webhooks = []
            for w in n["webhooks"][:10]:
                url = str(w.get("url") or "").strip()
                if not url:
                    continue
                if not url.lower().startswith(("http://", "https://")):
                    # 告警发信会直接 urlopen 这个地址：限死 http/https，
                    # 免得填成 file:// 之类把本机文件读出去
                    raise ApiError(400, f"Webhook 地址必须以 http:// 或 https:// 开头：{url[:60]}")
                webhooks.append({"type": w.get("type") or "generic", "url": url,
                                 "enabled": bool(w.get("enabled", True))})
            new["webhooks"] = webhooks
        if "email" in n and isinstance(n["email"], dict):
            mail = dict(old.get("email") or {})
            mail_in = n["email"]
            for k in ("enabled", "host", "port", "ssl", "user", "from", "to"):
                if k in mail_in:
                    mail[k] = mail_in[k]
            if "password" in mail_in:
                if mail_in["password"] is None:
                    mail.pop("password", None)
                elif str(mail_in["password"]):
                    mail["password"] = str(mail_in["password"])
            new["email"] = mail
        self.storage.set_setting("notify", new)

        if "retention_days" in body:
            self.storage.set_setting(
                "retention_days", _clamp_int(body["retention_days"], 1, 3650, 30))

        if "ui_password" in body:
            if body["ui_password"] is None:
                self.storage.set_setting("ui_password_hash", None)
                self.storage.set_setting("ui_salt", None)
                self._clear_sessions()
            elif str(body["ui_password"]):
                self._set_password(str(body["ui_password"]))

        # llm 连接注册表先落库：report / ai 的 connection_id 校验要用到新列表
        self._save_llm_settings(body.get("llm"))
        self._save_report_settings(body.get("report"))
        self._save_ai_settings(body.get("ai"))
        self._save_clipboard_settings(body.get("clipboard"))
        self._save_todo_settings(body.get("todo"))
        self._save_devlog_settings(body.get("devlog"))
        self._save_app_settings(body.get("app"))
        self._save_updater_settings(body.get("updater"))
        self._save_sync_settings(body.get("sync"))
        self._save_memory_settings(body.get("memory"))
        self._save_github_settings(body.get("github"))
        self._save_files_settings(body.get("files"))
        self._save_life_settings(body.get("life"))
        self._save_lan_settings(body.get("lan"))
        if isinstance(body.get("images"), dict):
            img_cfg = self.storage.get_setting("images", {}) or {}
            if "output_dir" in body["images"]:
                img_cfg["output_dir"] = str(body["images"].get("output_dir") or "").strip()[:500]
            if "draft_limit_gib" in body["images"]:
                img_cfg["draft_limit_gib"] = images_view(body["images"])["draft_limit_gib"]
            self.storage.set_setting("images", img_cfg)
        if isinstance(body.get("pdfs"), dict):
            p_cfg = self.storage.get_setting("pdfs", {}) or {}
            if "output_dir" in body["pdfs"]:
                p_cfg["output_dir"] = str(body["pdfs"].get("output_dir") or "").strip()[:500]
            self.storage.set_setting("pdfs", p_cfg)
        if isinstance(body.get("qr"), dict):
            q_cfg = self.storage.get_setting("qr", {}) or {}
            if "output_dir" in body["qr"]:
                q_cfg["output_dir"] = str(body["qr"].get("output_dir") or "").strip()[:500]
            self.storage.set_setting("qr", q_cfg)
        if isinstance(body.get("audio"), dict):
            aud_cfg = self.storage.get_setting("audio", {}) or {}
            if "output_dir" in body["audio"]:
                aud_cfg["output_dir"] = str(body["audio"].get("output_dir") or "").strip()[:500]
            self.storage.set_setting("audio", aud_cfg)
        if isinstance(body.get("videos"), dict):
            vid_cfg = self.storage.get_setting("videos", {}) or {}
            if "ffmpeg_path" in body["videos"]:
                raw_ff = str(body["videos"].get("ffmpeg_path") or "").strip()[:500]
                from ..tools import video_tools
                if raw_ff:
                    # 必须通过 validate：文件名含 ffmpeg 且能 -version，防任意可执行注入
                    try:
                        raw_ff = video_tools.validate_ffmpeg_path(raw_ff)
                    except video_tools.VideoToolsError as e:
                        raise ApiError(400, e.message) from e
                vid_cfg["ffmpeg_path"] = raw_ff
                # 内存里的 ffmpeg 覆盖等到事务提交后再生效：中途校验失败回滚时，
                # 进程内设置不能已经指向一个没落库的路径
                pending_ffmpeg = raw_ff
            if "output_dir" in body["videos"]:
                vid_cfg["output_dir"] = str(body["videos"].get("output_dir") or "").strip()[:500]
            self.storage.set_setting("videos", vid_cfg)
        if isinstance(body.get("record"), dict):
            rec_in = body["record"]
            rec = dict(self.storage.get_setting("record", {}) or {})
            if "output_dir" in rec_in:
                rec["output_dir"] = str(rec_in.get("output_dir") or "").strip()[:500]
            if "mode" in rec_in:
                m = rec_in.get("mode")
                rec["mode"] = m if m in ("screen", "region", "window") else "screen"
            if "monitor" in rec_in:
                try:
                    rec["monitor"] = max(-1, int(rec_in.get("monitor")))
                except (TypeError, ValueError):
                    pass
            if "fps" in rec_in:
                try:
                    rec["fps"] = int(rec_in.get("fps"))
                except (TypeError, ValueError):
                    pass
            if "max_mbps" in rec_in:
                rec["max_mbps"] = rec_in["max_mbps"]
            if "delay" in rec_in:
                try:
                    rec["delay"] = max(0, min(30, int(rec_in.get("delay"))))
                except (TypeError, ValueError):
                    pass
            if "mic" in rec_in:
                rec["mic"] = bool(rec_in.get("mic"))
            if "mic_device" in rec_in:
                rec["mic_device"] = str(rec_in.get("mic_device") or "").strip()[:200]
            if "speaker" in rec_in:
                rec["speaker"] = bool(rec_in.get("speaker"))
            for flag in ("show_cursor", "show_click", "show_keys"):
                if flag in rec_in:
                    rec[flag] = bool(rec_in.get(flag))
            for field in ("engine", "encoder", "quality"):
                if field in rec_in:
                    rec[field] = str(rec_in.get(field) or "").strip().lower()
            if "zoom_percent" in rec_in:
                from ..settings_contract import zoom_percent
                rec["zoom_percent"] = zoom_percent(rec_in["zoom_percent"])
            if "limit_sec" in rec_in:
                try:
                    rec["limit_sec"] = max(0, min(86400, int(rec_in["limit_sec"])))
                except (TypeError, ValueError, OverflowError):
                    raise ApiError(400, "录制时长应为秒数")
            if "segment_sec" in rec_in:
                try:
                    rec["segment_sec"] = int(rec_in.get("segment_sec"))
                except (TypeError, ValueError):
                    pass
            if "record_hotkey_enabled" in rec_in:
                rec["record_hotkey_enabled"] = bool(rec_in.get("record_hotkey_enabled"))
            if "record_hotkey" in rec_in:
                from ..hotkey import valid_combo
                combo = str(rec_in.get("record_hotkey") or "").strip().lower()
                if combo:
                    if not valid_combo(combo):
                        raise ApiError(400, f"无效热键：{combo}")
                    # 与主面板 / 命令面板 / 自由截图热键冲突时拒绝
                    app = self.storage.get_setting("app", {}) or {}
                    taken = {str(app.get("hotkey") or "ctrl+alt+h").strip().lower(),
                             str(app.get("palette_hotkey") or "ctrl+k").strip().lower(),
                             str(app.get("snip_hotkey") or "ctrl+shift+s").strip().lower()}
                    if combo in taken:
                        raise ApiError(400, "录制热键与已有功能热键冲突")
                    rec["record_hotkey"] = combo
            # 契约校验：非法值回落默认，防止前端形状漂移把状态机带偏
            rec = record_view(rec)
            self.storage.set_setting("record", rec)
        ssh_in = body.get("ssh") if isinstance(body.get("ssh"), dict) else None
        if ssh_in is not None:
            ssh = {**domain_defaults("ssh"),
                   **(self.storage.get_setting("ssh", {}) or {})}
            if "quick_hotkey_enabled" in ssh_in:
                ssh["quick_hotkey_enabled"] = bool(ssh_in.get("quick_hotkey_enabled"))
            if "quick_hotkey" in ssh_in:
                from ..hotkey import valid_combo
                combo = str(ssh_in.get("quick_hotkey") or "").strip().lower()
                if combo:
                    if not valid_combo(combo):
                        raise ApiError(400, f"无效热键：{combo}")
                    # 与其余功能热键冲突时拒绝（各自域里存什么就以什么为准）
                    taken = set()
                    for dom, key in (
                        ("app", "hotkey"), ("app", "palette_hotkey"),
                        ("app", "snip_hotkey"), ("report", "hotkey"),
                        ("clipboard", "hotkey"), ("todo", "hotkey"),
                        ("record", "record_hotkey"), ("ip", "hotkey"),
                    ):
                        # 域默认值 + 用户覆盖都要参与冲突判定（launcher 的
                        # ctrl+alt+d 默认存在 report 域默认里，库里可能还没存过）
                        cfg = {**domain_defaults(dom),
                               **(self.storage.get_setting(dom, {}) or {})}
                        taken.add(str(cfg.get(key) or "").strip().lower())
                    taken.discard("")
                    if combo in taken:
                        raise ApiError(400, "SSH 热键与已有功能热键冲突")
                    ssh["quick_hotkey"] = combo
            for key in (
                "external_mux_default",
                "external_skip_tofu",
                "external_legacy_algos",
                "external_focus_window",
            ):
                if key in ssh_in:
                    ssh[key] = bool(ssh_in.get(key))
            self.storage.set_setting("ssh", ssh)
        ip_in = body.get("ip") if isinstance(body.get("ip"), dict) else None
        if ip_in is not None:
            ip = {**domain_defaults("ip"),
                  **(self.storage.get_setting("ip", {}) or {})}
            if "hotkey_enabled" in ip_in:
                ip["hotkey_enabled"] = bool(ip_in.get("hotkey_enabled"))
            if "hotkey" in ip_in:
                from ..hotkey import valid_combo
                combo = str(ip_in.get("hotkey") or "").strip().lower()
                if combo:
                    if not valid_combo(combo):
                        raise ApiError(400, f"无效热键：{combo}")
                    taken = set()
                    for dom, key in (
                        ("app", "hotkey"), ("app", "palette_hotkey"),
                        ("app", "snip_hotkey"), ("report", "hotkey"),
                        ("clipboard", "hotkey"), ("todo", "hotkey"),
                        ("record", "record_hotkey"), ("ssh", "quick_hotkey"),
                    ):
                        cfg = {**domain_defaults(dom),
                               **(self.storage.get_setting(dom, {}) or {})}
                        taken.add(str(cfg.get(key) or "").strip().lower())
                    taken.discard("")
                    if combo in taken:
                        raise ApiError(400, "IP 工具热键与已有功能热键冲突")
                    ip["hotkey"] = combo
            self.storage.set_setting("ip", ip)
        if "autostart" in body:
            from .. import autostart
            if autostart.supported():
                autostart.set_enabled(bool(body["autostart"]))
        if isinstance(body.get("profile"), dict):
            profile = self.storage.get_setting("profile", {}) or {}
            name = str(body["profile"].get("name") or "").strip()[:30]
            profile["name"] = name
            self.storage.set_setting("profile", profile)
        return pending_ffmpeg

    def _save_app_settings(self, a_in):
        """主面板 / 命令面板等应用级热键（存 settings.app）。"""
        if not isinstance(a_in, dict):
            return
        old = self.storage.get_setting("app", {}) or {}
        new = dict(old)
        if "hotkey_enabled" in a_in:
            new["hotkey_enabled"] = bool(a_in["hotkey_enabled"])
        if "hotkey" in a_in:
            from ..hotkey import valid_combo
            combo = str(a_in["hotkey"] or "").strip().lower()
            if combo:
                if not valid_combo(combo):
                    raise ApiError(400, f"无效热键：{combo}")
                new["hotkey"] = combo
        if "snip_hotkey_enabled" in a_in:
            new["snip_hotkey_enabled"] = bool(a_in["snip_hotkey_enabled"])
        if "snip_hotkey" in a_in:
            from ..hotkey import valid_combo
            combo = str(a_in["snip_hotkey"] or "").strip().lower()
            if combo:
                if not valid_combo(combo):
                    raise ApiError(400, f"无效热键：{combo}")
                new["snip_hotkey"] = combo
        if "palette_hotkey_enabled" in a_in:
            new["palette_hotkey_enabled"] = bool(a_in["palette_hotkey_enabled"])
        if "palette_hotkey" in a_in:
            from ..hotkey import valid_combo
            combo = str(a_in["palette_hotkey"] or "").strip().lower()
            if combo:
                if not valid_combo(combo):
                    raise ApiError(400, f"无效热键：{combo}")
                # 与主面板热键冲突时拒绝
                main_combo = str(new.get("hotkey") or "ctrl+alt+h").strip().lower()
                if combo == main_combo:
                    raise ApiError(400, "命令面板热键不能与主面板热键相同")
                new["palette_hotkey"] = combo
        if "theme" in a_in:
            theme = str(a_in["theme"] or "").strip().lower()
            if theme not in ("dark", "light"):
                raise ApiError(400, "主题只能是 dark 或 light")
            new["theme"] = theme
        self.storage.set_setting("app", new)

    def _save_updater_settings(self, u_in):
        """应用自更新偏好（自动检查/自动下载/更新通道/安装模式/已跳过版本）。"""
        if not isinstance(u_in, dict):
            return
        old = updater_view(self.storage.get_setting("updater", {}))
        new = dict(old)
        if "auto_check" in u_in:
            new["auto_check"] = bool(u_in["auto_check"])
        if "auto_download" in u_in:
            new["auto_download"] = bool(u_in["auto_download"])
        if "channel" in u_in:
            ch = str(u_in["channel"] or "auto").strip().lower()
            if ch not in ("auto", "slim", "lite", "full"):
                raise ApiError(400, f"无效更新通道：{ch}")
            new["channel"] = ch
        if "include_prerelease" in u_in:
            new["include_prerelease"] = bool(u_in["include_prerelease"])
        if "install_mode" in u_in:
            mode = str(u_in["install_mode"] or "silent").strip().lower()
            if mode not in ("silent", "wizard"):
                raise ApiError(400, f"无效安装模式：{mode}")
            new["install_mode"] = mode
        if "skipped_version" in u_in:
            new["skipped_version"] = str(u_in["skipped_version"] or "").strip()[:40]
        self.storage.set_setting("updater", new)

    def _reload_hotkey_listeners(self):
        seen = set()
        for listener in list(self.hotkey_listeners or []) + [
            self.hotkey_listener, self.clipboard_hotkey_listener, self.todo_hotkey_listener
        ]:
            if not listener or id(listener) in seen:
                continue
            seen.add(id(listener))
            try:
                listener.reload()
            except Exception:
                traceback.print_exc()

    # ---------- 通知测试 / 登录 ----------

    def _notify_test_settings(self, body):
        """把设置页草稿并进已存通知配置（只在内存里用，不落库）。

        设置页只有一个全局保存键，用户填完 SMTP 往往先点「发测试」；
        直接用已存配置会测到旧服务器/旧地址。密码按掩码约定：请求里
        没带 password 就沿用已存的，null 表示草稿里已清除，非空覆盖。
        """
        saved = self.notifier.settings()
        draft = body.get("notify") if isinstance(body, dict) else None
        if not isinstance(draft, dict):
            return saved
        merged = dict(saved)
        if "toast" in draft:
            merged["toast"] = bool(draft["toast"])
        if "desktop_popup" in draft:
            merged["desktop_popup"] = bool(draft["desktop_popup"])
        if isinstance(draft.get("webhooks"), list):
            webhooks = []
            for w in draft["webhooks"][:10]:
                if not isinstance(w, dict):
                    continue
                url = str(w.get("url") or "").strip()
                if not url:
                    continue
                if not url.lower().startswith(("http://", "https://")):
                    raise ApiError(400, f"Webhook 地址必须以 http:// 或 https:// 开头：{url[:60]}")
                webhooks.append({"type": str(w.get("type") or "generic")[:32],
                                 "url": url[:2000],
                                 "enabled": bool(w.get("enabled", True))})
            merged["webhooks"] = webhooks
        if isinstance(draft.get("email"), dict):
            mail = dict(saved.get("email") or {})
            email_in = draft["email"]
            for k in ("enabled", "ssl"):
                if k in email_in:
                    mail[k] = bool(email_in[k])
            for k in ("host", "user", "from", "to"):
                if k in email_in:
                    mail[k] = str(email_in[k] or "").strip()[:500]
            if "port" in email_in:
                mail["port"] = email_in["port"]
            if "password" in email_in:
                if email_in["password"] is None:
                    mail.pop("password", None)
                elif str(email_in["password"]):
                    mail["password"] = str(email_in["password"])
            merged["email"] = mail
        return merged

    def notify_test(self, match, query, body):
        mon = {"id": 0, "name": "日迹 测试通知", "type": "http", "target": "-",
               "config": {}, "notify": True, "active": True}
        results = self.notifier.dispatch(
            mon, "test", "这是一条测试通知。收到它说明该渠道配置正确。", None,
            settings=self._notify_test_settings(body))
        return 200, {"results": results}

    # ---------- 日报 / 周报 ----------

