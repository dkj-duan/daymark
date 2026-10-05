"""二维码工具 API：状态 / 生成 / 识别 / 一键安装。

方法定义在 Mixin 上，由 vigil.api.Api 继承；业务在 qr_tools.py。
"""
from __future__ import annotations

from .api_common import ApiError


class QrApiMixin:

    def qr_status(self, match, query, body):
        """生成 / 识别两条能力独立回报，前端据此各自显示安装引导。"""
        from . import qr_tools
        return 200, {
            "generate": qr_tools.segno_available(),
            "decode": qr_tools.decode_available(),
            "generate_hint": "" if qr_tools.segno_available()
            else "生成需要 segno（pip install segno），可一键安装",
            "decode_hint": "" if qr_tools.decode_available()
            else "识别需要 OpenCV，可一键安装",
        }

    def qr_install(self, match, query, body):
        """一键安装 segno；cv2 缺失时连带装 OpenCV（与去水印同包名防冲突）。"""
        import importlib.util
        from . import qr_tools
        if qr_tools.segno_available() and qr_tools.decode_available():
            return 200, {"ok": True, "message": "二维码能力已就绪"}
        from . import deps
        log: list[str] = []
        ok = True
        if not qr_tools.segno_available():
            ok = deps.pip_install(
                "segno",
                check=lambda: importlib.util.find_spec("segno") is not None,
                on_log=log.append)
        if ok and not qr_tools.decode_available():
            ok = deps.pip_install(
                "opencv-contrib-python-headless",
                check=lambda: importlib.util.find_spec("cv2") is not None,
                on_log=log.append)
        return 200, {
            "ok": ok,
            "log": "\n".join(log)[-2000:],
            "message": ("二维码能力安装成功" if ok
                        else "安装失败，请手动执行：pip install segno "
                             "opencv-contrib-python-headless"),
        }

    def qr_generate(self, match, query, body):
        """文本 / Wi-Fi 模板 → PNG / SVG（base64），可选透明背景。"""
        from . import qr_tools
        body = body or {}
        try:
            common = {
                "scale": body.get("scale", 8),
                "border": body.get("border", 2),
                "fmt": body.get("fmt", "png"),
                "transparent": bool(body.get("transparent")),
                "dark": body.get("dark") or "#000000",
                "light": body.get("light") or "#FFFFFF",
            }
            if str(body.get("mode") or "text") == "wifi":
                data = qr_tools.generate_wifi(
                    ssid=body.get("ssid"),
                    password=body.get("password") or "",
                    auth=body.get("auth") or "WPA",
                    hidden=body.get("hidden"),
                    **common)
            else:
                data = qr_tools.generate(
                    text=body.get("text"),
                    ecc=body.get("ecc", "m"),
                    **common)
            return 200, {"ok": True, **data}
        except qr_tools.QrError as e:
            raise ApiError(e.status, e.message) from e

    def qr_decode(self, match, query, body):
        """base64 图片 → 识别内容列表。"""
        from . import qr_tools
        body = body or {}
        try:
            return 200, {"ok": True, **qr_tools.decode(body.get("image"))}
        except qr_tools.QrError as e:
            raise ApiError(e.status, e.message) from e
