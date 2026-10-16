"""截图 OCR / 桌面钉图 / 截图库 API。

方法定义在 Mixin 上，由 vigil.api.Api 继承。
截图库（snips）检索与清理是纯查询/删除；截图 PNG 本体走 app.py 的
二进制分支（/api/snips/<id>.png）。
"""
from __future__ import annotations

from .common import ApiError, _clamp_int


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
            try:
                r = ocr_tools.ocr_image(png)
                out.update({"text": r.get("text") or "", "engine": r.get("engine")})
            except ocr_tools.OcrError as e:
                out.update({"text": "", "ocr_error": e.message})
        return 200, out

    def ocr_image(self, match, query, body):
        """对 base64 图片做 OCR。"""
        from ..tools import ocr_tools
        raw = body.get("image") or body.get("data") or ""
        try:
            png = ocr_tools.base64_to_bytes(raw)
            r = ocr_tools.ocr_image(png)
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
        text, engine, ocr_ms = "", "", 0
        try:
            rr = ocr_tools.ocr_image(png)
            text, engine = rr.get("text") or "", rr.get("engine") or ""
            out.update({"text": text, "engine": engine})
        except ocr_tools.OcrError as e:
            out.update({"text": "", "ocr_error": e.message})
        self._snip_archive(png, text, ocr_ms)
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

    # ---------- 截图库（snips） ----------

    def _snip_archive(self, png: bytes, text: str, ocr_ms: int) -> None:
        """截图入库开关收敛在这里：关着/失败都静默，绝不拖累截图主流程。"""
        try:
            from ..settings_contract import snips_view
            cfg = snips_view(self.storage.get_setting("snips", {}))
            if not cfg["enabled"]:
                return
            from .. import snip_tools
            snip_tools.archive(self.storage, png, text=text, ocr_ms=ocr_ms)
        except Exception:
            pass  # 入库是锦上添花，主流程不受影响

    def snips_list(self, match, query, body):
        """截图库列表/检索：q 走全文索引，days 过滤时间窗。
        q 非空时附带屏幕记忆帧命中——跨库搜索：一句话同时找到截图与记忆帧。"""
        q = _q_str(query, "q")
        days = _clamp_int(_q_str(query, "days", "0") or "0", 0, 3650, 0)
        limit = _clamp_int(_q_str(query, "limit", "50") or "50", 1, 200, 50)
        offset = _clamp_int(_q_str(query, "offset", "0") or "0", 0, 100000, 0)
        rows, total = self.storage.list_snips(q=q, days=days,
                                              limit=limit, offset=offset)
        payload = {"total": total, "items": [
            {"id": r["id"], "ts": r["ts"], "name": r["name"], "size": r["size"],
             "ocr_state": r["ocr_state"], "ocr_ms": r["ocr_ms"],
             "text": (r["text"] or "")[:400], "text_len": len(r["text"] or ""),
             "has_image": bool(r["file"])}
            for r in rows], "limit": limit, "offset": offset, "q": q}
        if q:
            try:
                frames, f_total = self.storage.search_frames(q=q, limit=24)
            except Exception:
                frames, f_total = [], 0
            payload["frames"] = {"total": f_total, "items": [
                {"id": f["id"], "ts": f["ts"], "app": f["app"],
                 "title": f["title"], "excerpt": _excerpt(f["text"], q)}
                for f in frames]}
        return 200, payload

    def snip_get(self, match, query, body):
        """截图详情：完整 OCR 文本 + 元信息（图片本体走 .png 二进制路由）。"""
        r = self.storage.get_snip(int(match.group(1)))
        if not r:
            raise ApiError(404, "截图不存在或已删除")
        return 200, {"snip": {
            "id": r["id"], "ts": r["ts"], "name": r["name"], "size": r["size"],
            "ocr_state": r["ocr_state"], "ocr_ms": r["ocr_ms"],
            "text": (r["text"] or "")[:20000],
        }}

    def snip_delete(self, match, query, body):
        """删除一张入库截图（行 + 文件一起清）。"""
        from .. import snip_tools
        row = self.storage.delete_snip(int(match.group(1)))
        if not row:
            raise ApiError(404, "截图不存在或已删除")
        snip_tools.remove_file(self.storage, row.get("file"))
        return 200, {"ok": True, "id": row["id"]}

    def snips_clear(self, match, query, body):
        """清空截图库（行 + 文件一起清，危险操作由前端二次确认）。"""
        from .. import snip_tools
        rows = self.storage.purge_snips()
        for r in rows:
            snip_tools.remove_file(self.storage, r.get("file"))
        return 200, {"ok": True, "removed": len(rows)}

    def snips_stats(self, match, query, body):
        from .. import snip_tools
        return 200, {"ok": True, **self.storage.snips_stats(),
                     "path": snip_tools.snips_root(self.storage)}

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
