"""截图 OCR / 桌面钉图 API。

方法定义在 Mixin 上，由 vigil.api.Api 继承。
"""
from __future__ import annotations

from .api_common import ApiError


class OcrApiMixin:

    def ocr_status(self, match, query, body):
        from . import ocr_tools
        return 200, ocr_tools.ocr_status()

    def ocr_capture(self, match, query, body):
        """截全屏（可选区域），返回 PNG base64，并可顺带 OCR。"""
        from . import ocr_tools
        region = body.get("region")
        do_ocr = bool(body.get("ocr", True))
        try:
            png = ocr_tools.capture_screen(region)
        except ocr_tools.OcrError as e:
            raise ApiError(e.status, e.message) from e
        out = {"ok": True, "image": ocr_tools.png_to_base64(png), "bytes": len(png)}
        if do_ocr:
            try:
                r = ocr_tools.ocr_image(png)
                out.update({"text": r.get("text") or "", "engine": r.get("engine")})
            except ocr_tools.OcrError as e:
                out.update({"text": "", "ocr_error": e.message})
        return 200, out

    def ocr_image(self, match, query, body):
        """对 base64 图片做 OCR。"""
        from . import ocr_tools
        raw = body.get("image") or body.get("data") or ""
        try:
            png = ocr_tools.base64_to_bytes(raw)
            r = ocr_tools.ocr_image(png)
        except ocr_tools.OcrError as e:
            raise ApiError(e.status, e.message) from e
        return 200, {"ok": True, **r}

    def ocr_pin(self, match, query, body):
        """把 base64 截图钉到桌面最顶层。"""
        from . import ocr_tools
        raw = body.get("image") or body.get("data") or ""
        title = str(body.get("title") or "截图钉住")[:40]
        try:
            png = ocr_tools.base64_to_bytes(raw)
            r = ocr_tools.pin_image(png, title=title)
        except ocr_tools.OcrError as e:
            raise ApiError(e.status, e.message) from e
        return 200, r

    def ocr_snip_start(self, match, query, body):
        """呼出自由框选截图（与热键同一套）。"""
        from . import ocr_tools
        try:
            tool = ocr_tools.SnipTool()
            tool.show()
        except Exception as e:
            raise ApiError(500, f"无法启动截图：{e}")
        return 200, {"ok": True}

    def ocr_pin_close(self, match, query, body):
        from . import ocr_tools
        return 200, ocr_tools.close_all_pins()
