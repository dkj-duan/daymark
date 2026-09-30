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
        """呼出自由框选并长轮询等结果：完成返回截图 base64 + 识别文字。"""
        from . import ocr_tools
        try:
            r = ocr_tools.SnipTool().show_and_wait(timeout=300)
        except Exception as e:
            raise ApiError(500, f"无法启动截图：{e}")
        if r.get("busy"):
            raise ApiError(409, "已有截图框选进行中")
        if r.get("timeout"):
            return 200, {"ok": False, "timeout": True}
        if r.get("cancelled") or not r.get("png"):
            return 200, {"ok": False, "cancelled": True}
        png = r["png"]
        out = {"ok": True, "image": ocr_tools.png_to_base64(png), "bytes": len(png)}
        try:
            rr = ocr_tools.ocr_image(png)
            out.update({"text": rr.get("text") or "", "engine": rr.get("engine")})
        except ocr_tools.OcrError as e:
            out.update({"text": "", "ocr_error": e.message})
        return 200, out

    def ocr_install(self, match, query, body):
        """一键安装本地识别引擎 rapidocr-onnxruntime（公共镜像链）。
        模型文件随 wheel 分发，装完即可用，无需重启应用。"""
        from . import ocr_tools
        if "rapidocr" in ocr_tools.ocr_status()["engines"]:
            return 200, {"ok": True, "message": "本地识别引擎已就绪"}
        from . import deps
        import importlib.util
        log = []
        ok = deps.pip_install(
            "rapidocr-onnxruntime",
            check=lambda: importlib.util.find_spec("rapidocr_onnxruntime") is not None,
            on_log=log.append)
        return 200, {
            "ok": ok,
            "log": "\n".join(log)[-2000:],
            "message": ("本地识别引擎安装成功" if ok
                        else "安装失败，请手动执行：pip install rapidocr-onnxruntime"),
        }

    def ocr_pin_close(self, match, query, body):
        from . import ocr_tools
        return 200, ocr_tools.close_all_pins()
