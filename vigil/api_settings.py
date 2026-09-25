"""设置 / 头像 / 图片处理 / 通知测试 / 各域设置保存。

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


class SettingsApiMixin:

    def get_settings(self, match, query, body):
        from . import reports as reports_mod
        from . import devlog as devlog_mod
        notify = json.loads(json.dumps(self.notifier.settings()))  # 深拷贝
        mail = notify.get("email") or {}
        if mail.get("password"):
            mail["has_password"] = True
            mail["password"] = ""
        report = dict(reports_mod.report_settings(self.storage) or {})
        if "hotkey_enabled" not in report:
            report["hotkey_enabled"] = True
        report.setdefault("hotkey", "ctrl+alt+d")
        llm = dict(report.get("llm") or {})
        if llm.get("api_key"):
            llm["has_key"] = True
            llm["api_key"] = ""
        # 前端表单默认值（未存过设置的字段给稳定初值）
        llm.setdefault("temperature", 0.3)
        llm.setdefault("max_tokens", 4096)
        llm.setdefault("timeout_sec", 30)
        llm.setdefault("segmented", False)
        llm.setdefault("persona_role", "")
        llm.setdefault("persona_audience", "")
        llm.setdefault("persona_style", "")
        llm.setdefault("system_extra", "")
        llm.setdefault("examples", "")
        from . import autostart
        clip_cfg = self.storage.get_setting("clipboard", {}) or {}
        todo_cfg = self.storage.get_setting("todo", {}) or {}
        app_cfg = self.storage.get_setting("app", {}) or {}
        profile = dict(self.storage.get_setting("profile", {}) or {})
        profile["avatar_url"] = self._avatar_url(profile)
        return 200, {
            "notify": notify,
            "retention_days": self.storage.get_setting("retention_days", 30),
            "ui_password_set": bool(self.storage.get_setting("ui_password_hash")),
            "report": {**report, "llm": llm},
            "profile": profile,
            "autostart": {"enabled": autostart.is_enabled(),
                          "supported": autostart.supported()},
            "clipboard": {
                "enabled": bool(clip_cfg.get("enabled", True)),
                "hotkey_enabled": bool(clip_cfg.get("hotkey_enabled", True)),
                "hotkey": str(clip_cfg.get("hotkey") or "ctrl+alt+v"),
                "keep_days": int(clip_cfg.get("keep_days", 7) or 7),
            },
            "todo": {
                "hotkey_enabled": bool(todo_cfg.get("hotkey_enabled", True)),
                "hotkey": str(todo_cfg.get("hotkey") or "ctrl+alt+t"),
            },
            "devlog": {
                **devlog_mod.settings(self.storage),
                "default_prompt": devlog_mod.DEFAULT_PROMPT,
                "hard_rule": devlog_mod.HARD_RULE,
                "placeholders": list(devlog_mod.PLACEHOLDERS),
            },
            "sync": self._sync_settings_masked(),
            "app": {
                "hotkey_enabled": bool(app_cfg.get("hotkey_enabled", True)),
                "hotkey": str(app_cfg.get("hotkey") or "ctrl+alt+h"),
                "palette_hotkey_enabled": bool(app_cfg.get("palette_hotkey_enabled", True)),
                "palette_hotkey": str(app_cfg.get("palette_hotkey") or "ctrl+k"),
            },
            "images": {
                "output_dir": str((self.storage.get_setting("images", {}) or {}).get("output_dir") or ""),
            },
            "videos": {
                "ffmpeg_path": str((self.storage.get_setting("videos", {}) or {}).get("ffmpeg_path") or ""),
                "output_dir": str((self.storage.get_setting("videos", {}) or {}).get("output_dir") or ""),
            },
        }

    def save_settings(self, match, query, body):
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
                self.sessions.clear()
            elif str(body["ui_password"]):
                self._set_password(str(body["ui_password"]))

        self._save_report_settings(body.get("report"))
        self._save_clipboard_settings(body.get("clipboard"))
        self._save_todo_settings(body.get("todo"))
        self._save_devlog_settings(body.get("devlog"))
        self._save_app_settings(body.get("app"))
        self._save_sync_settings(body.get("sync"))
        if isinstance(body.get("images"), dict):
            img_cfg = self.storage.get_setting("images", {}) or {}
            if "output_dir" in body["images"]:
                img_cfg["output_dir"] = str(body["images"].get("output_dir") or "").strip()[:500]
            self.storage.set_setting("images", img_cfg)
        if isinstance(body.get("videos"), dict):
            vid_cfg = self.storage.get_setting("videos", {}) or {}
            if "ffmpeg_path" in body["videos"]:
                vid_cfg["ffmpeg_path"] = str(body["videos"].get("ffmpeg_path") or "").strip()[:500]
                from . import video_tools
                video_tools.set_ffmpeg_override(vid_cfg["ffmpeg_path"])
            if "output_dir" in body["videos"]:
                vid_cfg["output_dir"] = str(body["videos"].get("output_dir") or "").strip()[:500]
            self.storage.set_setting("videos", vid_cfg)
        if "autostart" in body:
            from . import autostart
            if autostart.supported():
                autostart.set_enabled(bool(body["autostart"]))
        if isinstance(body.get("profile"), dict):
            profile = self.storage.get_setting("profile", {}) or {}
            name = str(body["profile"].get("name") or "").strip()[:30]
            profile["name"] = name
            self.storage.set_setting("profile", profile)
        self._reload_hotkey_listeners()
        return 200, {"ok": True}

    def _save_app_settings(self, a_in):
        """主面板 / 命令面板等应用级热键（存 settings.app）。"""
        if not isinstance(a_in, dict):
            return
        old = self.storage.get_setting("app", {}) or {}
        new = dict(old)
        if "hotkey_enabled" in a_in:
            new["hotkey_enabled"] = bool(a_in["hotkey_enabled"])
        if "hotkey" in a_in:
            from .hotkey import valid_combo
            combo = str(a_in["hotkey"] or "").strip().lower()
            if combo:
                if not valid_combo(combo):
                    raise ApiError(400, f"无效热键：{combo}")
                new["hotkey"] = combo
        if "palette_hotkey_enabled" in a_in:
            new["palette_hotkey_enabled"] = bool(a_in["palette_hotkey_enabled"])
        if "palette_hotkey" in a_in:
            from .hotkey import valid_combo
            combo = str(a_in["palette_hotkey"] or "").strip().lower()
            if combo:
                if not valid_combo(combo):
                    raise ApiError(400, f"无效热键：{combo}")
                # 与主面板热键冲突时拒绝
                main_combo = str(new.get("hotkey") or "ctrl+alt+h").strip().lower()
                if combo == main_combo:
                    raise ApiError(400, "命令面板热键不能与主面板热键相同")
                new["palette_hotkey"] = combo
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
                except Exception:
                    pass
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

    def images_process(self, match, query, body):
        """批量图片处理：缩放/转格式/压缩/去 EXIF/水印 → ZIP 或另存目录。"""
        from . import image_tools
        body = dict(body or {})
        if str(body.get("delivery") or "") == "folder":
            t = str(body.get("target_dir") or "").strip().strip('"')
            if not t:
                # 留空 → 默认 <data_dir>/images
                body["target_dir"] = self.images_default_output_dir()
            elif not os.path.isdir(t) and self._path_under_data_dir(t):
                # 数据目录下尚不存在的子目录（如 images/）自动创建
                try:
                    os.makedirs(t, exist_ok=True)
                except OSError:
                    pass
        try:
            return 200, image_tools.run(body)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e

    def images_remove_watermark(self, match, query, body):
        """AI 去水印/物体消除/旧照修复共用的处理端点。

        处理与保存分离：只返回内联结果（base64），不落盘——
        用户在页面上确认效果后，再调 /api/images/save-results 保存。"""
        import base64
        from . import image_tools
        body = dict(body or {})
        files, options, _delivery, _target_dir = image_tools.validate_request(body)
        try:
            outputs, failed = image_tools.process_watermark_remove(files, options)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e
        return 200, {
            "ok": True,
            "count": len(outputs),
            "failed": failed,
            "results": [
                {"name": name, "data": base64.b64encode(data).decode("ascii")}
                for name, data in outputs
            ],
        }

    def images_cutout(self, match, query, body):
        """人像抠图：自动识别人物，输出透明背景 PNG（处理与保存分离）。

        options.strokes 为前端手动补充的笔画（点数组，原图像素坐标）——
        逐张图：AI alpha ∪ 手动笔画 = 最终保留区。"""
        import base64
        from . import image_tools
        body = dict(body or {})
        options = body.get("options") or {}
        if not isinstance(options, dict):
            raise ApiError(400, "处理参数无效")
        strokes = options.get("strokes")
        if strokes is not None and not isinstance(strokes, list):
            raise ApiError(400, "笔画参数无效")
        try:
            files, _o, _dl, _td = image_tools.validate_request(body)
            outputs, failed = image_tools.process_cutout(files, strokes)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e
        return 200, {
            "ok": True,
            "count": len(outputs),
            "failed": failed,
            "results": [
                {"name": name, "data": base64.b64encode(data).decode("ascii")}
                for name, data in outputs
            ],
        }

    def images_cutout_preview(self, match, query, body):
        """人像分割预览：单图 U²-Net alpha 掩膜（base64 PNG），
        供前端进入工具时叠加显示自动识别的区域。"""
        import base64
        import io
        import cv2
        import numpy as np

        from . import image_tools
        from . import cutout as cutout_mod
        body = dict(body or {})
        files = body.get("files")
        if not isinstance(files, list) or not files or not isinstance(files[0], dict):
            raise ApiError(400, "请先添加图片")
        try:
            data = image_tools.decode_base64_image(
                str(files[0].get("data") or ""))
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e
        try:
            from PIL import Image
            arr = np.array(Image.open(io.BytesIO(data)).convert("RGB"))
            alpha = cutout_mod.alpha_only(arr)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e
        ok, png = cv2.imencode(".png", alpha)
        return 200, {
            "ok": bool(ok),
            "alpha_png": base64.b64encode(png.tobytes()).decode("ascii"),
        }

    def images_save_results(self, match, query, body):
        """保存 AI 工具的处理结果到目录（处理与保存分离的保存端点）。
        空目录默认数据目录/images；写入 daymark-images-日期 子目录防覆盖。"""
        import base64
        from . import image_tools
        body = dict(body or {})
        files = body.get("files")
        if not isinstance(files, list) or not files:
            raise ApiError(400, "没有可保存的结果")
        target_dir = str(body.get("target_dir") or "").strip().strip('"')
        if not target_dir:
            target_dir = self.images_default_output_dir()
        elif not os.path.isdir(target_dir) and self._path_under_data_dir(target_dir):
            try:
                os.makedirs(target_dir, exist_ok=True)
            except OSError:
                pass
        outputs = []
        for i, item in enumerate(files):
            if not isinstance(item, dict):
                raise ApiError(400, "结果列表格式无效")
            name = str(item.get("name") or f"result-{i + 1}.png")
            try:
                data = base64.b64decode(str(item.get("data") or ""))
            except Exception as e:
                raise ApiError(400, "结果数据不是合法的 Base64") from e
            if not data:
                raise ApiError(400, f"第 {i + 1} 项结果数据为空")
            outputs.append((name, data))
        try:
            dest, saved = image_tools.write_folder(target_dir, outputs)
        except image_tools.ImageToolsError as e:
            raise ApiError(e.status, e.message) from e
        return 200, {"ok": True, "count": len(outputs),
                     "path": dest, "saved_bytes": saved}

    def images_cv_status(self, match, query, body):
        """去水印/旧照修复引擎可用性：OpenCV、LaMa、上色、清晰化。"""
        from . import image_tools
        from . import colorizer as colorizer_mod
        from . import restorer as restorer_mod
        from . import face_restorer as face_mod
        return 200, {
            "available": image_tools.cv2_available(),
            "shiftmap": image_tools.shiftmap_available(),
            "lama": image_tools.lama_available(),
            "cutout": image_tools.cutout_available(),
            "restore": image_tools.lama_available() or image_tools.cv2_available(),
            "colorize": colorizer_mod.available(),
            "colorize_heuristic": True,  # 无 ONNX 时仍有启发式上色
            "enhance": restorer_mod.available(),
            "face": face_mod.available(),
            "colorize_dl": colorizer_mod.download_state(),
        }

    def images_colorize_manifest(self, match, query, body):
        """查询上色模型清单（下载地址/校验/来源）。query.manifest_url 可选。"""
        from . import colorizer as colorizer_mod
        url = self._q1(query, "manifest_url", "").strip()
        try:
            m = colorizer_mod.fetch_manifest(url)
        except Exception as e:
            raise ApiError(502, str(e)) from e
        return 200, {"ok": True, "manifest": m,
                     "installed": colorizer_mod.available(),
                     "download": colorizer_mod.download_state()}

    def images_colorize_download(self, match, query, body):
        """应用内下载上色模型（后台线程 + 进度轮询）。

        body.url / body.sha256 可选：自定义直链（用户粘贴）；
        缺省走 colorize.manifest.json。重复点击仅当空闲/失败时启动。"""
        import threading
        from . import colorizer as colorizer_mod
        body = dict(body or {})
        st = colorizer_mod.download_state()
        if st.get("status") == "downloading":
            return 200, {"ok": True, "started": False,
                         "message": "已在下载中", "download": st}
        if colorizer_mod.available() and not body.get("force"):
            return 200, {"ok": True, "started": False,
                         "message": "上色模型已就绪", "download": st}
        url = str(body.get("url") or "").strip()
        sha = str(body.get("sha256") or "").strip()
        data_dir = self.images_data_base_dir()

        def _work():
            try:
                colorizer_mod.download_model(url, sha, data_dir=data_dir)
            except Exception:
                pass  # 状态里已有 error

        t = threading.Thread(target=_work, daemon=True)
        t.start()
        return 200, {"ok": True, "started": True,
                     "message": "开始下载上色模型…",
                     "download": colorizer_mod.download_state()}

    def images_colorize_progress(self, match, query, body):
        from . import colorizer as colorizer_mod
        return 200, {"ok": True, "download": colorizer_mod.download_state(),
                     "installed": colorizer_mod.available()}

    def images_cv_install(self, match, query, body):
        """一键安装去水印依赖（contrib 版 OpenCV + onnxruntime，国内镜像链）。
        模型文件随安装包分发，不在安装期下载。装完无需重启。"""
        from . import image_tools
        if image_tools.cv2_available() and image_tools.shiftmap_available():
            return 200, {"ok": True, "message": "去水印引擎已就绪"}
        from . import deps
        import importlib.util
        log = []
        ok = deps.pip_install(
            "opencv-contrib-python-headless",
            check=lambda: importlib.util.find_spec("cv2") is not None
            and "xphoto" in dir(__import__("cv2")),
            on_log=log.append)
        if ok:
            ok = deps.pip_install(
                "onnxruntime",
                check=lambda: importlib.util.find_spec("onnxruntime") is not None,
                on_log=log.append)
        return 200, {
            "ok": ok,
            "log": "\n".join(log)[-2000:],
            "message": ("去水印引擎安装成功" if ok
                        else "安装失败，请手动执行：pip install opencv-contrib-python-headless onnxruntime"),
        }

    def images_data_base_dir(self) -> str:
        path = getattr(self.storage, "path", "") or ""
        sp = str(path)
        if sp == ":memory:" or sp.endswith(os.sep + ":memory:") or sp.endswith("/:memory:"):
            return os.path.join(os.path.expanduser("~"), ".daymark")
        return os.path.dirname(os.path.abspath(path)) or os.path.join(
            os.path.expanduser("~"), ".daymark")

    def _path_under_data_dir(self, target: str) -> bool:
        base = os.path.abspath(self.images_data_base_dir())
        path = os.path.abspath(target)
        try:
            rel = os.path.relpath(path, base)
        except ValueError:
            return False
        return rel != "." and not rel.startswith("..") and not os.path.isabs(rel)

    def images_default_output_dir(self) -> str:
        """图片另存默认目录：<data_dir>/images（与 clipboard/notes 同级）。"""
        out = os.path.join(self.images_data_base_dir(), "images")
        os.makedirs(out, exist_ok=True)
        return out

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

    def _save_report_settings(self, r_in):
        from . import reports as reports_mod
        if not isinstance(r_in, dict):
            return
        old = reports_mod.report_settings(self.storage)
        new = dict(old)
        for k in ("hotkey_enabled", "email_enabled"):
            if k in r_in:
                new[k] = bool(r_in[k])
        if "hotkey" in r_in:
            from .hotkey import valid_combo
            combo = str(r_in["hotkey"] or "").strip().lower()
            if not combo:
                combo = "ctrl+alt+d"
            if not valid_combo(combo):
                raise ApiError(400, "热键格式无效（组合键 / F1-F24 单键 / 双击修饰键如 double-ctrl）")
            new["hotkey"] = combo
        for k in ("daily_time", "weekly_time"):
            if k in r_in:
                v = str(r_in[k] or "").strip()
                if not re.fullmatch(r"\d{1,2}:\d{2}", v):
                    raise ApiError(400, f"{k} 格式应为 HH:MM")
                new[k] = v
        if "weekly_day" in r_in:
            new["weekly_day"] = _clamp_int(r_in["weekly_day"], 0, 6, 5)
        if "weekly_template" in r_in:
            if r_in["weekly_template"] is None:
                new["weekly_template"] = ""
            else:
                new["weekly_template"] = str(r_in["weekly_template"])[:8000]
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
                llm["max_tokens"] = _clamp_int(llm_in["max_tokens"], 256, 16000, 4096)
            if "timeout_sec" in llm_in and llm_in["timeout_sec"] is not None:
                llm["timeout_sec"] = _clamp_int(llm_in["timeout_sec"], 5, 120, 30)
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
            new["llm"] = llm
        self.storage.set_setting("report", new)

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
            from .hotkey import valid_combo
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
            from .hotkey import valid_combo
            combo = str(t_in["hotkey"] or "").strip().lower()
            if not combo:
                combo = "ctrl+alt+t"
            if not valid_combo(combo):
                raise ApiError(400, "热键格式无效（组合键 / F1-F24 单键 / 双击修饰键如 double-ctrl）")
            new["hotkey"] = combo
        self.storage.set_setting("todo", new)

    def _save_devlog_settings(self, d_in):
        """开发日志设置：提醒开关 / 提醒时刻（HH:mm:ss）/ 是否自动生成草稿。"""
        from . import devlog as devlog_mod
        patch = devlog_mod.normalize_settings(d_in)
        if not patch:
            return
        new = {**devlog_mod.settings(self.storage), **patch}
        self.storage.set_setting("devlog", new)

    # ---------- 通知测试 / 登录 ----------

    def notify_test(self, match, query, body):
        mon = {"id": 0, "name": "日迹 测试通知", "type": "http", "target": "-",
               "config": {}, "notify": True, "active": True}
        results = self.notifier.dispatch(mon, "test", "这是一条测试通知。收到它说明该渠道配置正确。", None)
        return 200, {"results": results}

    # ---------- 日报 / 周报 ----------

