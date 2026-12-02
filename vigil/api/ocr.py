"""截图 OCR / 桌面钉图 API。

方法定义在 Mixin 上，由 vigil.api.Api 继承。
"""
from __future__ import annotations

import logging
import time

from .common import ApiError, _clamp_int

log = logging.getLogger("vigil.api.ocr")


def _log_ocr(tag: str, png: bytes, r: dict, t0: float) -> None:
    """页面侧 OCR 留痕（引擎/耗时/图大小）：截图页此前完全没有日志，
    「识字没效果」时无从判断是没识别、还是根本没跑到 OCR。"""
    log.info("%s：chars=%d engine=%s 耗时=%.2fs 图=%dB", tag,
             len(r.get("text") or ""), r.get("engine") or "?",
             time.perf_counter() - t0, len(png or b""))


def _q_str(query: dict, key: str, default: str = "") -> str:
    v = (query.get(key) or [default])[0]
    return str(v or default).strip()


def _excerpt(text: str, q: str, width: int = 72) -> str:
    """命中词附近的摘录；正文没命中（靠标题/应用名命中）就取开头。"""
    s = " ".join(str(text or "").split())
    if not s:
        return ""
    i = s.lower().find(str(q or "").strip().lower())
    if i < 0:
        return s[:width] + ("…" if len(s) > width else "")
    start = max(0, i - width // 3)
    out = s[start:start + width]
    head = "…" if start else ""
    tail = "…" if start + width < len(s) else ""
    return head + out + tail


class OcrApiMixin:

    def _save_ocr_capture(self, body, saver):
        import base64
        import binascii
        from .. import ocr_notes
        encoded = body.get("image")
        text = body.get("text", "")
        if not isinstance(encoded, str) or not isinstance(text, str):
            raise ApiError(400, "截图或识别文字格式无效")
        if len(encoded) > ((ocr_notes.MAX_IMAGE_BYTES + 2) // 3) * 4:
            raise ApiError(413, "截图超过 64 MB")
        try:
            image = base64.b64decode(encoded, validate=True)
            result = saver(self.storage, image, text)
        except (ValueError, binascii.Error) as exc:
            raise ApiError(400, str(exc) or "截图数据无效") from exc
        return result

    def ocr_save_note(self, match, query, body):
        from ..ocr_notes import save_ocr_note
        note = self._save_ocr_capture(body, save_ocr_note)
        return 200, {"note": self._note_full(note)}

    def ocr_save_inbox(self, match, query, body):
        from ..inbox import capture_ocr
        return 201, {"item": self._save_ocr_capture(body, capture_ocr)}

    def _format_ocr(self, result):
        from ..ocr_format import format_ocr_result
        try:
            return format_ocr_result(self.storage, result)
        except Exception:
            log.exception("AI 断句异常，保留本地识字结果")
            return {**result, "format_warning": "AI 断句失败，已保留本地结果"}

    def ocr_status(self, match, query, body):
        from ..tools import ocr_tools
        return 200, ocr_tools.ocr_status()

    def ocr_capture(self, match, query, body):
        """截全屏（可选区域），返回 PNG base64，并可顺带 OCR。"""
        from ..tools import ocr_tools
        region = body.get("region")
        do_ocr = bool(body.get("ocr", True))
        try:
            png = ocr_tools.capture_screen(region)
        except ocr_tools.OcrError as e:
            raise ApiError(e.status, e.message) from e
        out = {"ok": True, "image": ocr_tools.png_to_base64(png), "bytes": len(png)}
        if do_ocr:
            t0 = time.perf_counter()
            try:
                r = self._format_ocr(ocr_tools.ocr_image(png))
                _log_ocr("截全屏识字", png, r, t0)
                out.update({"text": r.get("text") or "", "engine": r.get("engine"),
                            "format_warning": r.get("format_warning") or ""})
            except ocr_tools.OcrError as e:
                log.warning("截全屏识字失败：%s", e.message)
                out.update({"text": "", "ocr_error": e.message})
        return 200, out

    def ocr_image(self, match, query, body):
        """对 base64 图片做 OCR。"""
        from ..tools import ocr_tools
        raw = body.get("image") or body.get("data") or ""
        try:
            png = ocr_tools.base64_to_bytes(raw)
            t0 = time.perf_counter()
            r = self._format_ocr(ocr_tools.ocr_image(png))
            _log_ocr("图片识字", png, r, t0)
        except ocr_tools.OcrError as e:
            raise ApiError(e.status, e.message) from e
        return 200, {"ok": True, **r}

    def ocr_pin(self, match, query, body):
        """把 base64 截图钉到桌面最顶层。"""
        from ..tools import ocr_tools
        raw = body.get("image") or body.get("data") or ""
        title = str(body.get("title") or "截图钉住")[:40]
        try:
            png = ocr_tools.base64_to_bytes(raw)
            r = ocr_tools.pin_image(png, title=title)
        except ocr_tools.OcrError as e:
            raise ApiError(e.status, e.message) from e
        return 200, r

    def ocr_snip_start(self, match, query, body):
        """呼出自由框选并长轮询等结果：完成返回截图 base64 + 识别文字。
        识别成功且「截图入库」开启时，把截图与文字存进截图库（失败不影响主流程）。"""
        from ..tools import ocr_tools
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
        t0 = time.perf_counter()
        try:
            rr = self._format_ocr(ocr_tools.ocr_image(png))
            _log_ocr("框选识字", png, rr, t0)
            out.update({"text": rr.get("text") or "",
                        "engine": rr.get("engine") or "",
                        "format_warning": rr.get("format_warning") or ""})
        except ocr_tools.OcrError as e:
            log.warning("框选识字失败：%s", e.message)
            out.update({"text": "", "ocr_error": e.message})
        return 200, out

    def ocr_translate(self, match, query, body):
        """AI 翻译一段文字（截图识字「翻译」按钮等，实现唯一在 vigil/translate.py）。

        目标语种 target 留空 = 跟随设置（翻译 AI 场景，auto = 中英互译）。"""
        from .. import translate as translate_mod
        text = str(body.get("text") or "")
        target = str(body.get("target") or "").strip()
        out, err = translate_mod.translate_text(self.storage, text, target)
        if err:
            raise ApiError(400, err)
        return 200, {"ok": True, "translation": out}

    def ocr_install(self, match, query, body):
        """一键安装本地识别引擎 rapidocr-onnxruntime（公共镜像链）。
        模型文件随 wheel 分发，装完即可用，无需重启应用。"""
        from ..tools import ocr_tools
        if "rapidocr" in ocr_tools.ocr_status()["engines"]:
            return 200, {"ok": True, "message": "本地识别引擎已就绪"}
        from .. import deps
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
        from ..tools import ocr_tools
        return 200, ocr_tools.close_all_pins()
