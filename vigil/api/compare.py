"""内容对比 API：文本 diff 与图片像素 diff。"""
from __future__ import annotations

import os

from .common import ApiError
from ..tools import compare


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
        from .. import deps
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
        """对比总入口：按双侧文件扩展名路由到 结构化/文档/纯文本 通道。
        返回的 type 决定前端渲染器：text / grid / docx / pdf。"""
        body = body or {}
        left = body.get("left") or {}
        right = body.get("right") or {}
        lp = str(left.get("path") or "").strip().strip('"') if isinstance(left, dict) else ""
        rp = str(right.get("path") or "").strip().strip('"') if isinstance(right, dict) else ""

        if lp and rp:
            la, ra = os.path.abspath(os.path.expanduser(lp)), os.path.abspath(os.path.expanduser(rp))
            el, er = os.path.splitext(la)[1].lower(), os.path.splitext(ra)[1].lower()
            try:
                if el == er == ".xlsx":
                    return 200, compare.diff_xlsx(la, ra)
                if el == er == ".docx":
                    res = compare.diff_docx(la, ra)
                    res["type"] = "docx"
                    res["text"] = compare.diff_text(
                        compare.extract_docx_text(la), compare.extract_docx_text(ra))
                    res["stats"] = res["text"]["stats"]
                    res["same"] = res["text"]["same"]
                    return 200, res
                if el == er == ".pdf":
                    res = compare.pdf_pages_preview(la, ra, self._compare_base_dir())
                    res["type"] = "pdf"
                    res["text"] = compare.diff_text(
                        compare.extract_pdf_text(la), compare.extract_pdf_text(ra))
                    res["stats"] = res["text"]["stats"]
                    res["same"] = res["text"]["same"]
                    return 200, res
            except compare.CompareError as e:
                raise ApiError(e.status, e.message) from e

        ignore_ws = bool(body.get("ignore_ws"))
        ignore_case = bool(body.get("ignore_case"))
        lt = self._compare_content(left)
        rt = self._compare_content(right)
        if not lt.strip() and not rt.strip():
            raise ApiError(400, "两侧内容都为空")
        try:
            return 200, compare.diff_text(
                lt, rt, ignore_ws=ignore_ws, ignore_case=ignore_case)
        except compare.CompareError as e:
            raise ApiError(e.status, e.message) from e

    def compare_peek(self, match, query, body):
        """选中即预览：单侧文件抽成文本给输入卡片看（与对比同一条解析链）。"""
        body = body or {}
        path = str(body.get("path") or "").strip().strip('"')
        if not path:
            raise ApiError(400, "缺少文件路径")
        p = os.path.abspath(os.path.expanduser(path))
        if not os.path.isfile(p):
            raise ApiError(400, f"文件不存在：{path}")
        try:
            return 200, compare.peek_text(p)
        except compare.CompareError as e:
            raise ApiError(e.status, e.message) from e

    def compare_dirs(self, match, query, body):
        """目录树对比：文件清单对齐 + size/mtime 快路径 + 按需内容哈希。
        明细条数有上限，总数精确；changed 文件的逐个 diff 由前端
        复用 /api/compare/text（双侧传绝对路径）完成。"""
        body = body or {}
        try:
            return 200, compare.diff_dirs(
                str(body.get("left") or ""), str(body.get("right") or ""))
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
