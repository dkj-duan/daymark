"""内容对比 API：文本 diff 与图片像素 diff。"""
from __future__ import annotations

import os

from .api_common import ApiError
from . import compare


class CompareApiMixin:
    def _compare_base_dir(self) -> str:
        data_dir = os.path.dirname(os.path.abspath(self.storage.path))
        return os.path.join(data_dir, "tmp", "compare")

    def _compare_content(self, value) -> str:
        """对比源：{text: ...} 粘贴内容 或 {path: ...} 本地文件。"""
        if isinstance(value, str):
            return value
        if not isinstance(value, dict):
            raise ApiError(400, "对比源格式无效")
        path = str(value.get("path") or "").strip().strip('"')
        if path:
            p = os.path.abspath(os.path.expanduser(path))
            if not os.path.isfile(p):
                raise ApiError(400, f"文件不存在：{path}")
            try:
                return compare.read_text_file(p)
            except compare.CompareError as e:
                raise ApiError(e.status, e.message) from e
        return str(value.get("text") or "")

    def compare_install_pdf(self, match, query, body):
        """一键安装 PDF 对比支持（PyMuPDF，走国内镜像链，约 1-3 分钟）。
        已就绪时直接返回。装完无需重启：下次对比时按需 import 即可生效。"""
        import importlib.util
        if importlib.util.find_spec("fitz"):
            return 200, {"ok": True, "message": "PDF 支持已就绪"}
        from . import deps
        log: list[str] = []
        ok = deps.pip_install(
            "pymupdf",
            check=lambda: importlib.util.find_spec("fitz") is not None,
            on_log=log.append)
        return 200, {
            "ok": ok,
            "log": "\n".join(log)[-2000:],
            "message": "PDF 支持安装成功" if ok else "安装失败，请手动执行：pip install pymupdf",
        }

    def compare_text(self, match, query, body):
        """文本/粘贴对比：两个源各自是 {text} 或 {path}。"""
        body = body or {}
        left = self._compare_content(body.get("left"))
        right = self._compare_content(body.get("right"))
        if not left.strip() and not right.strip():
            raise ApiError(400, "两侧内容都为空")
        try:
            return 200, compare.diff_text(left, right)
        except compare.CompareError as e:
            raise ApiError(e.status, e.message) from e

    def compare_image(self, match, query, body):
        """图片像素对比：两个源都是本地路径。"""
        body = body or {}
        paths = []
        for key in ("left", "right"):
            v = body.get(key) or {}
            p = str((v or {}).get("path") or "").strip().strip('"') if isinstance(v, dict) else ""
            if not p:
                raise ApiError(400, "请先选择两张图片")
            p = os.path.abspath(os.path.expanduser(p))
            if not os.path.isfile(p):
                raise ApiError(400, f"文件不存在：{p}")
            ext = os.path.splitext(p)[1].lower()
            if ext not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"):
                raise ApiError(400, f"不支持的图片格式：{ext or '（无扩展名）'}")
            paths.append(p)
        try:
            res = compare.diff_images(paths[0], paths[1], self._compare_base_dir())
        except compare.CompareError as e:
            raise ApiError(e.status, e.message) from e
        # 前端三视图要回显原图：把两个源路径带回给响应
        res["left"] = {"path": paths[0]}
        res["right"] = {"path": paths[1]}
        return 200, res
