"""二维码工具 API：状态 / 生成 / 识别 / 保存 / 一键安装。

方法定义在 Mixin 上，由 vigil.api.Api 继承；业务在 qr_tools.py。
"""
from __future__ import annotations

import base64
import os
import re
from datetime import date

from .common import ApiError

MAX_SAVE_ITEM_MB = 20          # 单个保存产物上限（base64 解码后）


class QrApiMixin:

    def qr_status(self, match, query, body):
        """生成 / 识别两条能力独立回报，前端据此各自显示安装引导。"""
        from ..tools import qr_tools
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
        from ..tools import qr_tools
        if qr_tools.segno_available() and qr_tools.decode_available():
            return 200, {"ok": True, "message": "二维码能力已就绪"}
        from .. import deps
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
        from ..tools import qr_tools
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
        from ..tools import qr_tools
        body = body or {}
        try:
            return 200, {"ok": True, **qr_tools.decode(body.get("image"))}
        except qr_tools.QrError as e:
            raise ApiError(e.status, e.message) from e

    def qr_save(self, match, query, body):
        """保存生成的二维码到保存位置：处理与保存分离（与音频/PDF 页统一）。
        items 为 base64 产物（data + name），落 target_dir/daymark-qr-日期/，
        同名自动加序号。响应形状与 /api/audio/save、/api/pdfs/save 一致。"""
        body = body or {}
        items = body.get("items")
        if not isinstance(items, list) or not items:
            raise ApiError(400, "没有可保存的结果")
        target_dir = str(body.get("target_dir") or "").strip().strip('"')
        if not target_dir:
            raise ApiError(400, "请先设置保存位置")
        if not os.path.isdir(target_dir):
            try:
                os.makedirs(target_dir, exist_ok=True)
            except OSError as e:
                raise ApiError(500, f"无法创建输出目录：{e}") from e
        dest_dir = os.path.join(target_dir, f"daymark-qr-{date.today().isoformat()}")
        os.makedirs(dest_dir, exist_ok=True)

        saved = []
        for i, item in enumerate(items):
            if not isinstance(item, dict):
                raise ApiError(400, "结果列表格式无效")
            try:
                raw = base64.b64decode(str(item.get("data") or ""))
            except Exception as e:
                raise ApiError(400, f"第 {i + 1} 项不是合法的 Base64 数据") from e
            if not raw:
                raise ApiError(400, f"第 {i + 1} 项内容为空")
            if len(raw) > MAX_SAVE_ITEM_MB * 1024 * 1024:
                raise ApiError(400, f"第 {i + 1} 项超过 {MAX_SAVE_ITEM_MB}MB 上限")
            name = re.sub(r'[<>:"|?*\x00-\x1f]', "_",
                          os.path.basename(str(item.get("name") or "二维码.png")))
            stem, ext = os.path.splitext(name)
            dest = os.path.join(dest_dir, name)
            n = 2
            while os.path.exists(dest):
                dest = os.path.join(dest_dir, f"{stem}-{n}{ext}")
                n += 1
            with open(dest, "wb") as f:
                f.write(raw)
            saved.append({"name": os.path.basename(dest), "path": dest})
        return 200, {"ok": True, "path": dest_dir, "saved": saved,
                     "saved_bytes": sum(os.path.getsize(s["path"]) for s in saved)}
