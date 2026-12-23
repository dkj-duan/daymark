"""设置域：头像处理、上传、删除 Mixin。"""
from __future__ import annotations

import logging
import os

from .common import ApiError
from ..storage import now_ms

log = logging.getLogger("vigil.api.settings")


class SettingsAvatarMixin:
    """头像上传/裁剪/WebP 压缩/删除。由 SettingsApiMixin 继承。"""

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
        except Exception as e:
            log.debug("头像处理失败（保留原图）：%s", e)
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
        except Exception as exc:
            raise ApiError(400, "图片数据不是合法的 Base64") from exc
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
