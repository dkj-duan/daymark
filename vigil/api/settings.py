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
    _clamp,
    _clamp_int,
)
from ..settings_contract import (
    _ai_temperature,
    _target_lang_val,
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
    pdfs_view,
    qr_view,
    images_view,
    llm_view,
    memory_view,
    record_view,
    todo_view,
    videos_view,
)
from ..storage import now_ms

log = logging.getLogger("vigil.api.settings")


class SettingsApiMixin:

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

    # ---------- 头像 ----------

    AVATAR_NAMES = ("avatar.png", "avatar.webp", "avatar.jpg", "avatar.jpeg")
    AVATAR_LARGE_SRC = 200 * 1024
    AVATAR_LARGE_PNG = 60 * 1024
    AVATAR_WEBP_Q = 82

    def _avatar_dir(self) -> str:
        base = os.path.dirname(os.path.abspath(self.storage.path))
        if base == ":memory:" or not base:
            base = os.path.join(os.path.expanduser("~"), ".daymark")
        path = os.path.join(base, "avatars")
        os.makedirs(path, exist_ok=True)
        return path

    def avatar_file_path(self, profile: dict = None) -> str:
        if profile is None:
            profile = self.storage.get_setting("profile", {}) or {}
        name = str(profile.get("avatar") or "avatar.png")
        if name not in self.AVATAR_NAMES:
            name = "avatar.png"
        return os.path.join(self._avatar_dir(), name)

    def _avatar_url(self, profile: dict) -> str:
        profile = profile or {}
        if not profile.get("avatar"):
            return ""
        rev = profile.get("avatar_rev") or 0
        return f"/api/profile/avatar.png?v={rev}"

    @classmethod
    def _process_avatar_bytes(cls, data: bytes) -> tuple:
        import io
        try:
            from PIL import Image
        except ImportError:
            return data, "png"
        try:
            im = Image.open(io.BytesIO(data))
            im = im.convert("RGBA")
            side = min(im.size)
            left = (im.width - side) // 2
            top = (im.height - side) // 2
            im = im.crop((left, top, left + side, top + side))
            im = im.resize((256, 256), Image.LANCZOS)
            png_buf = io.BytesIO()
            im.save(png_buf, format="PNG")
            png_data = png_buf.getvalue()
            need_webp = (
                len(data) > cls.AVATAR_LARGE_SRC
                or len(png_data) > cls.AVATAR_LARGE_PNG
            )
            if need_webp:
                try:
                    if im.mode == "RGBA":
                        flat = Image.new("RGB", im.size, (255, 255, 255))
                        flat.paste(im, mask=im.split()[-1])
                        save_im = flat
                    else:
                        save_im = im.convert("RGB")
                    webp_buf = io.BytesIO()
                    save_im.save(webp_buf, format="WEBP",
                                 quality=cls.AVATAR_WEBP_Q, method=6)
                    webp_data = webp_buf.getvalue()
                    if webp_data and len(webp_data) < len(png_data):
                        return webp_data, "webp"
                except Exception as e:
                    log.debug("头像转 WebP 失败（保留 PNG）：%s", e)
            return png_data, "png"
        except Exception:
            return data, "png"

    def _decode_avatar_image(self, raw: str) -> tuple:
        import base64
        s = (raw or "").strip()
        if not s:
            raise ApiError(400, "请选择头像图片")
        if "," in s and s.lower().startswith("data:"):
            s = s.split(",", 1)[1]
        s = "".join(s.split())
        try:
            data = base64.b64decode(s, validate=False)
        except Exception:
            raise ApiError(400, "图片数据不是合法的 Base64")
        if len(data) < 8:
            raise ApiError(400, "图片数据无效")
        if len(data) > 20_000_000:
            raise ApiError(400, "图片过大，请选择 20MB 以内的图片")
        if data[:8] == b"\x89PNG\r\n\x1a\n":
            pass
        elif data[:3] == b"\xff\xd8\xff":
            pass
        elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            pass
        elif data[:6] in (b"GIF87a", b"GIF89a"):
            pass
        else:
            raise ApiError(400, "仅支持 PNG / JPEG / WebP / GIF 头像")
        return self._process_avatar_bytes(data)

    def _clear_avatar_files(self):
        for name in self.AVATAR_NAMES:
            try:
                os.remove(os.path.join(self._avatar_dir(), name))
            except OSError:
                pass

    def upload_avatar(self, match, query, body):
        data, ext = self._decode_avatar_image(body.get("image") or body.get("data") or "")
        self._clear_avatar_files()
        filename = f"avatar.{ext}"
        path = os.path.join(self._avatar_dir(), filename)
        with open(path, "wb") as f:
            f.write(data)
        profile = self.storage.get_setting("profile", {}) or {}
        profile["avatar"] = filename
        profile["avatar_rev"] = now_ms()
        profile["avatar_bytes"] = len(data)
        self.storage.set_setting("profile", profile)
        profile["avatar_url"] = self._avatar_url(profile)
        return 200, {"ok": True, "format": ext, "bytes": len(data), "profile": profile}

    def delete_avatar(self, match, query, body):
        profile = self.storage.get_setting("profile", {}) or {}
        profile.pop("avatar", None)
        profile.pop("avatar_rev", None)
        profile.pop("avatar_bytes", None)
        self.storage.set_setting("profile", profile)
        self._clear_avatar_files()
        profile["avatar_url"] = ""
        return 200, {"ok": True, "profile": profile}

    def _valid_conn_id(self, value) -> str:
        """场景/报告选用的连接 id：空 = 默认连接。

        查不到的 id **回落空串 + WARNING**，不再 raise：连接被删后，各场景
        里残留的旧引用会让「保存设置」整个事务回滚——用户只是删了条连接，
        之后改任何设置都保存不了（死锁，2026-10 真实反馈）。回落语义与运行期
        `pick_connection` 对齐（找不到就用默认连接），前端 removeConn 也会
        联动清引用，这里兜住没清干净的旧数据。"""
        cid = str(value or "").strip()[:40]
        if not cid:
            return ""
        conns = llm_registry(self.storage).get("connections") or []
        if not any(str((c or {}).get("id") or "") == cid for c in conns):
            log.warning("场景引用的模型连接 %s 已不存在，回落默认连接", cid)
            return ""
        return cid

    def _save_llm_settings(self, l_in):
        """llm 域：多厂商多 key 的连接注册表 + 全局调用参数。

        连接列表是整表覆盖，api_key 走「密码掩码」约定：
        不传 = 保持原 key，传 null = 清除，传非空 = 覆盖。
        """
        if not isinstance(l_in, dict):
            return
        from .. import reports as reports_mod
        old = self.storage.get_setting("llm", {}) or {}
        old = old if isinstance(old, dict) else {}
        new = dict(old)
        if "temperature" in l_in and l_in["temperature"] is not None:
            new["temperature"] = _clamp(l_in["temperature"], 0.0, 1.5, 0.3)
        if "max_tokens" in l_in and l_in["max_tokens"] is not None:
            new["max_tokens"] = _clamp_int(l_in["max_tokens"], 256, 10 ** 9, 4096)
        if "timeout_sec" in l_in and l_in["timeout_sec"] is not None:
            # 超时不设上限（大输出要跑多久由用户定），只防误填成 0/负数
            new["timeout_sec"] = _clamp_int(l_in["timeout_sec"], 5, 10 ** 9, 60)
        for key in ("max_context", "compress_at"):
            if key in l_in and l_in[key] is not None:
                # 0 = 不压缩（长会话照旧直接发）；上限防到 10 亿 token 明显误填
                new[key] = _clamp_int(l_in[key], 0, 10 ** 9, 0)
        if "connections" in l_in and isinstance(l_in["connections"], list):
            prev = {str(c.get("id") or ""): c
                    for c in (old.get("connections") or []) if isinstance(c, dict)}
            conns, seen = [], set()
            for item in l_in["connections"][:20]:
                if not isinstance(item, dict):
                    continue
                provider = str(item.get("provider") or "custom").strip() or "custom"
                if provider not in reports_mod.LLM_PROVIDERS:
                    raise ApiError(400, "不支持的模型厂商")
                cid = str(item.get("id") or "").strip()[:40] or "c" + uuid.uuid4().hex[:8]
                if cid in seen:
                    continue
                seen.add(cid)
                old_conn = prev.get(cid) or {}
                name = str(item.get("name") or "").strip()[:60]
                if not name:
                    name = (reports_mod.LLM_PROVIDERS.get(provider) or {}).get("label") or provider
                api_key = str(old_conn.get("api_key") or "")
                if "api_key" in item:
                    if item["api_key"] is None:
                        api_key = ""
                    elif str(item["api_key"]).strip():
                        api_key = str(item["api_key"]).strip()
                conns.append({
                    "id": cid,
                    "name": name,
                    "provider": provider,
                    "base_url": str(item.get("base_url") or "").strip()[:300],
                    "model": str(item.get("model") or "").strip()[:100],
                    "thinking": _thinking_val(item.get("thinking")),
                    "enabled": bool(item.get("enabled", True)),
                    "api_key": api_key,
                })
            new["connections"] = conns
        if "default_id" in l_in:
            did = str(l_in.get("default_id") or "").strip()[:40]
            ids = {str((c or {}).get("id") or "")
                   for c in (new.get("connections") or [])}
            new["default_id"] = did if did in ids else ""
        self.storage.set_setting("llm", new)

    def _save_report_settings(self, r_in):
        from .. import reports as reports_mod
        if not isinstance(r_in, dict):
            return
        old = reports_mod.report_settings(self.storage)
        new = dict(old)
        for k in ("hotkey_enabled", "email_enabled", "weekly_enabled",
                  "monthly_enabled", "quarterly_enabled", "annual_enabled"):
            if k in r_in:
                new[k] = bool(r_in[k])
        if "hotkey" in r_in:
            from ..hotkey import valid_combo
            combo = str(r_in["hotkey"] or "").strip().lower()
            if not combo:
                combo = "ctrl+alt+d"
            if not valid_combo(combo):
                raise ApiError(400, "热键格式无效（组合键 / F1-F24 单键 / 双击修饰键如 double-ctrl）")
            new["hotkey"] = combo
        for k in ("daily_time", "weekly_time", "monthly_time",
                  "quarterly_time", "annual_time"):
            if k in r_in:
                v = str(r_in[k] or "").strip()
                if not re.fullmatch(r"\d{1,2}:\d{2}", v):
                    raise ApiError(400, f"{k} 格式应为 HH:MM")
                new[k] = v
        if "weekly_day" in r_in:
            new["weekly_day"] = _clamp_int(r_in["weekly_day"], 0, 6, 5)
        for k in ("weekly_template", "monthly_template",
                  "quarterly_template", "annual_template"):
            if k in r_in:
                new[k] = "" if r_in[k] is None else str(r_in[k])[:8000]
        if "llm" in r_in and isinstance(r_in["llm"], dict):
            llm = dict(old.get("llm") or {})
            llm_in = r_in["llm"]
            for k in ("enabled", "base_url", "model"):
                if k in llm_in:
                    llm[k] = llm_in[k]
            # 画像 / 可调参数：空串表示清除该字段
            for k in ("persona_role", "persona_audience", "persona_style",
                      "system_extra", "examples"):
                if k in llm_in:
                    if llm_in[k] is None:
                        llm.pop(k, None)
                    else:
                        llm[k] = str(llm_in[k]).strip()[:8000]
            if "temperature" in llm_in and llm_in["temperature"] is not None:
                llm["temperature"] = _clamp(llm_in["temperature"], 0.0, 1.5, 0.3)
            if "max_tokens" in llm_in and llm_in["max_tokens"] is not None:
                llm["max_tokens"] = _clamp_int(llm_in["max_tokens"], 256, 10 ** 9, 4096)
            if "timeout_sec" in llm_in and llm_in["timeout_sec"] is not None:
                # 超时不设上限（大输出要跑多久由用户定），只防误填成 0/负数
                llm["timeout_sec"] = _clamp_int(llm_in["timeout_sec"], 5, 10 ** 9, 60)
            if "segmented" in llm_in:
                llm["segmented"] = bool(llm_in["segmented"])
            if "provider" in llm_in:
                new_provider = str(llm_in["provider"] or "custom").strip()
                if new_provider not in reports_mod.LLM_PROVIDERS:
                    raise ApiError(400, "不支持的模型厂商")
                llm["provider"] = new_provider
            if "api_key" in llm_in:  # 空串/None = 保持不变或清除，同密码掩码约定
                if llm_in["api_key"] is None:
                    llm.pop("api_key", None)
                elif str(llm_in["api_key"]):
                    llm["api_key"] = str(llm_in["api_key"])
            if "connection_id" in llm_in:  # 报告场景（开发日志/周报）用哪条连接
                llm["connection_id"] = self._valid_conn_id(llm_in.get("connection_id"))
            new["llm"] = llm
        if "llm_by_kind" in r_in and isinstance(r_in["llm_by_kind"], dict):
            from ..report_llm import REPORT_LLM_KINDS, normalize_llm_overlay
            old_by = new.get("llm_by_kind")
            old_by = dict(old_by) if isinstance(old_by, dict) else {}
            for kind in REPORT_LLM_KINDS:
                if kind not in r_in["llm_by_kind"]:
                    continue
                patch = normalize_llm_overlay(r_in["llm_by_kind"][kind])
                if "connection_id" in patch:
                    patch["connection_id"] = self._valid_conn_id(patch.get("connection_id"))
                current = old_by.get(kind)
                old_by[kind] = {**(current if isinstance(current, dict) else {}),
                                **patch}
            new["llm_by_kind"] = old_by
        self.storage.set_setting("report", new)

    def _save_ai_settings(self, a_in):
        """各 AI 场景的设置：连接 / 模型 / 人设追加 / 温度 / 输出上限。"""
        if not isinstance(a_in, dict):
            return
        old = ai_view(self.storage.get_setting("ai", {}))
        new = {"ssh": dict(old["ssh"]), "notes": dict(old["notes"]),
               "novel": dict(old["novel"]), "github": dict(old["github"]),
               "files": dict(old["files"]), "translate": dict(old["translate"]),
               "auto": dict(old["auto"])}
        for scene in ("ssh", "notes", "novel", "github", "files", "translate", "auto"):
            s_in = a_in.get(scene)
            if not isinstance(s_in, dict):
                continue
            cur = new[scene]
            if "connection_id" in s_in:   # 该场景用哪条连接；空 = 默认连接
                cur["connection_id"] = self._valid_conn_id(s_in.get("connection_id"))
            if "model" in s_in:           # 模型覆盖；空 = 连接自带模型
                cur["model"] = str(s_in.get("model") or "").strip()[:100]
            if "system_extra" in s_in:
                cur["system_extra"] = str(s_in.get("system_extra") or "").strip()[:4000]
            if "temperature" in s_in and s_in["temperature"] is not None:
                cur["temperature"] = _ai_temperature(s_in["temperature"])
            if "max_tokens" in s_in and s_in["max_tokens"] is not None:
                cur["max_tokens"] = _clamp_int(s_in["max_tokens"], 256, 10 ** 9, 4000)
            if scene == "ssh":
                # 「附终端输出」上限（KB）
                if "screen_kb" in s_in and s_in["screen_kb"] is not None:
                    cur["screen_kb"] = _clamp_int(s_in["screen_kb"], 4, 256, 32)
            if scene == "translate":
                # 翻译目标语种：auto（中英互译）/ zh / en
                if "target_lang" in s_in:
                    cur["target_lang"] = _target_lang_val(s_in.get("target_lang"))
                if "thinking" in s_in:
                    cur["thinking"] = _translate_thinking_val(s_in.get("thinking"))
                if "ocr_format" in s_in:
                    cur["ocr_format"] = bool(s_in["ocr_format"])
            if scene == "auto":
                # 自动化 AI 的超时与几道上限（0 = 用引擎内置值，见 auto_engine.limit_of）
                if "timeout_sec" in s_in and s_in["timeout_sec"] is not None:
                    cur["timeout_sec"] = _clamp_int(s_in["timeout_sec"], 0, 600, 0)
                for key, hi in (("tool_calls", 100), ("tool_turns", 30),
                                ("flow_turns", 20), ("max_repairs", 10),
                                # 节点/连线数量闸：上限给得宽（用户点单「别怕
                                # token」），但留硬顶防误填天文数字
                                ("max_nodes", 200), ("max_edges", 400)):
                    if key in s_in and s_in[key] is not None:
                        cur[key] = _clamp_int(s_in[key], 0, hi, 0)
            if scene == "novel":
                # 智能体字段：评审连接/模型 / 思考开关 / 循环轮次 / 评审附加 / 润色与工具开关
                if "review_connection_id" in s_in:
                    cur["review_connection_id"] = self._valid_conn_id(
                        s_in.get("review_connection_id"))
                if "review_model" in s_in:
                    cur["review_model"] = str(s_in.get("review_model") or "").strip()[:100]
                if "thinking" in s_in:
                    cur["thinking"] = _thinking_val(s_in.get("thinking"))
                if "review_thinking" in s_in:
                    cur["review_thinking"] = _thinking_val(s_in.get("review_thinking"))
                if "loop_rounds" in s_in and s_in["loop_rounds"] is not None:
                    cur["loop_rounds"] = _clamp_int(s_in["loop_rounds"], 1, 10, 3)
                if "review_extra" in s_in:
                    cur["review_extra"] = str(s_in.get("review_extra") or "").strip()[:4000]
                if "auto_polish" in s_in:
                    cur["auto_polish"] = bool(s_in["auto_polish"])
                if "tools_enabled" in s_in:
                    cur["tools_enabled"] = bool(s_in["tools_enabled"])
                # 智能体调用上限（0 = 用内置值）
                if "tool_calls" in s_in and s_in["tool_calls"] is not None:
                    cur["tool_calls"] = _clamp_int(s_in["tool_calls"], 0, 60, 0)
                if "tool_turns" in s_in and s_in["tool_turns"] is not None:
                    cur["tool_turns"] = _clamp_int(s_in["tool_turns"], 0, 40, 0)
                if "max_actions" in s_in and s_in["max_actions"] is not None:
                    cur["max_actions"] = _clamp_int(s_in["max_actions"], 0, 40, 0)
                if "max_cheap_actions" in s_in and s_in["max_cheap_actions"] is not None:
                    cur["max_cheap_actions"] = _clamp_int(
                        s_in["max_cheap_actions"], 0, 200, 0)
                if "stage_per_turn" in s_in and s_in["stage_per_turn"] is not None:
                    cur["stage_per_turn"] = _clamp_int(
                        s_in["stage_per_turn"], 0, 8, 0)
        self.storage.set_setting("ai", new)

    def _save_clipboard_settings(self, c_in):
        """剪贴板历史设置：开关 / 热键 / 保留天数。"""
        if not isinstance(c_in, dict):
            return
        old = self.storage.get_setting("clipboard", {}) or {}
        new = dict(old)
        for k in ("enabled", "hotkey_enabled"):
            if k in c_in:
                new[k] = bool(c_in[k])
        if "hotkey" in c_in:
            from ..hotkey import valid_combo
            combo = str(c_in["hotkey"] or "").strip().lower()
            if not combo:
                combo = "ctrl+alt+v"
            if not valid_combo(combo):
                raise ApiError(400, "热键格式无效（组合键 / F1-F24 单键 / 双击修饰键如 double-ctrl）")
            new["hotkey"] = combo
        if "keep_days" in c_in:
            new["keep_days"] = _clamp_int(c_in["keep_days"], 1, 90, 7)
        self.storage.set_setting("clipboard", new)

    def _save_todo_settings(self, t_in):
        """待办设置：热键开关 / 组合。"""
        if not isinstance(t_in, dict):
            return
        old = self.storage.get_setting("todo", {}) or {}
        new = dict(old)
        if "hotkey_enabled" in t_in:
            new["hotkey_enabled"] = bool(t_in["hotkey_enabled"])
        if "hotkey" in t_in:
            from ..hotkey import valid_combo
            combo = str(t_in["hotkey"] or "").strip().lower()
            if not combo:
                combo = "ctrl+alt+t"
            if not valid_combo(combo):
                raise ApiError(400, "热键格式无效（组合键 / F1-F24 单键 / 双击修饰键如 double-ctrl）")
            new["hotkey"] = combo
        self.storage.set_setting("todo", new)

    def hotkeys_status(self, match, query, body):
        """热键实际注册状态（浏览器模式没有全局热键，返回空列表）。"""
        seen, out = set(), []
        listeners = list(self.hotkey_listeners or []) + [
            x for x in (self.hotkey_listener, self.clipboard_hotkey_listener,
                        self.todo_hotkey_listener) if x]
        for l in listeners:
            if not l or id(l) in seen:
                continue
            seen.add(id(l))
            state = getattr(l, "state", None)
            if not callable(state):
                continue
            try:
                out.append(state())
            except Exception as e:
                log.debug("热键监听器健康探针抛错（跳过该项）：%s", e)
        return 200, {"hotkeys": out}

    def _save_devlog_settings(self, d_in):
        """开发日志设置：提醒 / 草稿 / 成文 prompt / 日志自己的 AI 配置。"""
        from .. import devlog as devlog_mod
        patch = devlog_mod.normalize_settings(d_in)
        if not patch:
            return
        current = devlog_mod.settings(self.storage)
        if isinstance(d_in.get("llm"), dict):
            llm_patch = patch.get("llm") or {}
            if "connection_id" in llm_patch:
                llm_patch["connection_id"] = self._valid_conn_id(
                    llm_patch.get("connection_id"))
            patch["llm"] = {**(current.get("llm") or {}), **llm_patch}
        new = {**current, **patch}
        self.storage.set_setting("devlog", new)

    def _save_memory_settings(self, m_in):
        """屏幕记忆 / 时间追踪设置：只收认识的白名单键，数值经 memory_view 钳制；
        采集线程每轮重读设置，改完无需重启。"""
        if not isinstance(m_in, dict):
            return
        old = memory_view(self.storage.get_setting("memory", {}))
        new = dict(old)
        if "capture_scope" in m_in:
            if m_in["capture_scope"] not in ("desktop", "window"):
                raise ApiError(400, "无效的屏幕采集范围")
            new["capture_scope"] = m_in["capture_scope"]
        for k in ("screen_enabled", "activity_enabled", "paused", "idle_skip",
                  "ocr_enabled", "ocr_game_skip"):
            if k in m_in:
                new[k] = bool(m_in[k])
        for k in ("interval_sec", "idle_timeout_sec", "jpeg_quality", "max_width",
                  "dedupe_threshold", "image_keep_days", "text_keep_days",
                  "activity_interval_sec", "activity_keep_days"):
            if k in m_in:
                try:
                    new[k] = int(m_in[k])
                except (TypeError, ValueError):
                    pass  # 非数值忽略，保存后仍走 view 钳制
        if "excluded_apps" in m_in and isinstance(m_in["excluded_apps"], list):
            new["excluded_apps"] = [str(x).strip()[:60] for x in m_in["excluded_apps"][:50]
                                    if str(x).strip()]
        new = memory_view(new)
        self.storage.set_setting("memory", new)

    def _save_github_settings(self, g_in):
        """github 域：热榜抓取 Token（掩码约定）+ 每日自动落榜开关。

        Token 走「密码」约定：不传 = 保持、传 null = 清除、传非空 = 覆盖
        （同 LLM api_key）。**字段各自独立判定**——以前整块靠 `"token" in g_in`
        提前 return，面板只改 auto_fetch 时会被丢掉（保存了也不生效）。
        """
        if not isinstance(g_in, dict):
            return
        old = self.storage.get_setting("github", {}) or {}
        new = dict(old) if isinstance(old, dict) else {}
        changed = False
        if "token" in g_in:
            v = g_in.get("token")
            if v is None:
                new["token"] = ""
            elif str(v).strip():
                new["token"] = str(v).strip()[:200]
            changed = True
        if "auto_fetch" in g_in:
            new["auto_fetch"] = bool(g_in.get("auto_fetch"))
            changed = True
        if "fetch_time" in g_in:
            # TimePicker 给的是 "HH:mm"，宽容收 "H:MM"/"HH:MM:SS"，归一成 HH:MM 存
            m = re.match(r"^(\d{1,2}):(\d{2})(?::\d{2})?$",
                         str(g_in.get("fetch_time") or "").strip())
            if not m:
                raise ApiError(400, "落榜时间格式应为 HH:MM")
            new["fetch_time"] = (f"{min(23, int(m.group(1))):02d}"
                                 f":{min(59, int(m.group(2))):02d}")
            changed = True
        if changed:
            self.storage.set_setting("github", new)

    def _save_files_settings(self, f_in):
        """files 域（文件索引 + 搜索小窗热键）：经 files_view 钳制后整域落库。

        热键改动与 ssh/ip 同口径：valid_combo 校验 + 与其它功能热键冲突拒绝。
        """
        if not isinstance(f_in, dict):
            return
        new = files_view({
            **files_view(self.storage.get_setting("files", {})),
            **f_in,
        })
        if "hotkey" in f_in:
            combo = str(new.get("hotkey") or "").strip().lower()
            if combo:
                from ..hotkey import valid_combo
                if not valid_combo(combo):
                    raise ApiError(400, f"无效热键：{combo}")
                taken = set()
                for dom, key in (
                    ("app", "hotkey"), ("app", "palette_hotkey"),
                    ("app", "snip_hotkey"), ("report", "hotkey"),
                    ("clipboard", "hotkey"), ("todo", "hotkey"),
                    ("record", "record_hotkey"), ("ssh", "quick_hotkey"),
                    ("ip", "hotkey"),
                ):
                    cfg = {**domain_defaults(dom),
                           **(self.storage.get_setting(dom, {}) or {})}
                    taken.add(str(cfg.get(key) or "").strip().lower())
                taken.discard("")
                if combo in taken:
                    raise ApiError(400, "文件搜索热键与已有功能热键冲突")
        self.storage.set_setting("files", new)

    def _save_life_settings(self, l_in):
        """life 域（人生进度）：只接这四个字段，日期与岁数的校验钳制交给 life_view。

        编辑入口在 #/life 底部的参数条，不在设置页重复做一个面板（同一功能只留一处）。
        """
        if not isinstance(l_in, dict):
            return
        new = life_view({
            **life_view(self.storage.get_setting("life", {})),
            **l_in,
        })
        self.storage.set_setting("life", new)

    def _save_lan_settings(self, l_in):
        """lan 域（局域网设备直传）：设备名 / 收件目录 / 监听端口 / 随应用启动。

        device_id 是本机身份，首启生成后**不许被前端覆盖**——配对关系靠它认人，
        换掉等于所有已配对设备失效；pair_code 同理（配对码改了密钥就变了，
        只由服务端在「重置配对码」时改）。服务的开与关不在这里（那是运行态，
        由 /api/lan/service 起停）。
        """
        if not isinstance(l_in, dict):
            return
        stored = lan_view(self.storage.get_setting("lan", {}))
        new = {**stored}
        if "auto_start" in l_in:
            new["auto_start"] = bool(l_in.get("auto_start"))
        if "device_name" in l_in:
            new["device_name"] = str(l_in.get("device_name") or "").strip()[:60]
        if "inbox" in l_in:
            new["inbox"] = str(l_in.get("inbox") or "").strip()[:512]
        if "port" in l_in:
            new["port"] = lan_view({"port": l_in.get("port")})["port"]
        new["device_id"] = stored.get("device_id") or ""
        new["pair_code"] = stored.get("pair_code") or ""
        self.storage.set_setting("lan", new)
        # 正在跑的服务同步改名/改收件目录，不用重启
        svc = getattr(self, "_lan_transfer", None)
        if svc is not None:
            if new["device_name"]:
                svc.device_name = new["device_name"]
            if new["inbox"]:
                svc.inbox_root = os.path.abspath(new["inbox"])
            # 端口改了要重开服务才生效（关掉再开：端口与配对码都不变，
            # 配对关系照样活着）
            if svc.running and int(new.get("port") or 0) != int(svc.port):
                try:
                    svc.stop()
                    svc.start()
                except Exception as e:
                    log.warning("局域网传输：换端口后重启服务失败：%s", e)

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

