"""PDF → CAD（DXF）转换 API。

方法定义在 Mixin 上，由 vigil.api.Api 继承。
文件上传走 app.py 的裸字节流分支（/api/pdf2cad/upload），转换输入为
服务端路径；输出 DXF 落数据目录 tmp/pdf2cad/ 并在响应里给下载链接。
"""
from __future__ import annotations

import os
import re
import uuid

from .common import ApiError


_PDF_RE = re.compile(r"\.pdf$", re.IGNORECASE)
_RESULT_TTL_MS = 3600 * 1000     # 结果文件保留 1 小时


def _work_dir(storage) -> str:
    d = os.path.join(os.path.dirname(os.path.abspath(storage.path)),
                     "tmp", "pdf2cad")
    os.makedirs(d, exist_ok=True)
    return d


def _gc_dir(d: str):
    """清理过期结果（简单 TTL）。"""
    import time
    now = time.time() * 1000
    try:
        for name in os.listdir(d):
            p = os.path.join(d, name)
            if os.path.isfile(p) and now - os.path.getmtime(p) * 1000 > _RESULT_TTL_MS:
                os.remove(p)
    except OSError:
        pass


class Pdf2CadApiMixin:

    def paths_allow(self, match, query, body):
        """注册用户主动选择的本地路径（该文件进入本会话媒体白名单）。
        桌面端桥选择/拖放落盘后由前端调用；服务端校验文件存在。
        只登记这一个文件、不登记其父目录——避免一次点击把整个目录的
        读权限都交出去（详见 web_streams.allow_user_path）。"""
        from ..web_streams import FileStreamsMixin
        path = str(body.get("path") or "").strip().strip('"')
        if not path or not os.path.isfile(os.path.abspath(os.path.expanduser(path))):
            raise ApiError(400, "路径无效")
        FileStreamsMixin.allow_user_path(path)
        return 200, {"ok": True}

    def pdf2cad_status(self, match, query, body):
        """组件探测：前端据此显示状态标签与安装条。
        dwg = DWG→DXF 转换器（odafc/libredwg/None，DWG 降级依赖它）。"""
        from ..tools import pdf2cad
        return 200, {"ok": True, "ezdxf": pdf2cad.ezdxf_available(),
                     "dwg": pdf2cad.dwg_converter()}

    def pdf2cad_convert(self, match, query, body):
        from ..tools import pdf2cad
        path = str(body.get("path") or "").strip()
        if not path or not _PDF_RE.search(path):
            raise ApiError(400, "请上传 PDF 文件")
        if not os.path.isfile(path):
            raise ApiError(404, "文件不存在或已过期，请重新上传")
        if not pdf2cad.ezdxf_available():
            raise ApiError(503, "DXF 写出组件未安装，请点「安装组件」")
        unit = str(body.get("unit") or "mm")
        text_mode = str(body.get("text_mode") or "auto")
        dxf_version = str(body.get("dxf_version") or "")
        try:
            tol = float(body.get("tolerance") or pdf2cad.DEFAULT_TOLERANCE)
        except (TypeError, ValueError):
            tol = pdf2cad.DEFAULT_TOLERANCE
        out_dir = _work_dir(self.storage)
        _gc_dir(out_dir)
        stem = os.path.splitext(os.path.basename(path))[0][:60] or "drawing"
        out_path = os.path.join(out_dir, f"{uuid.uuid4().hex[:10]}-{stem}.dxf")
        try:
            stat = pdf2cad.convert_pdf_to_dxf(
                path, out_path, unit=unit, text_mode=text_mode, tolerance_mm=tol,
                dxf_version=dxf_version)
        except pdf2cad.Pdf2CadError as e:
            raise ApiError(e.status, e.message) from e
        from urllib.parse import quote
        fname = os.path.basename(out_path)
        return 200, {
            "ok": True,
            "file": fname,
            "download": f"/api/pdf2cad/file/{quote(fname)}",
            **stat,
        }

    def pdf2cad_downgrade(self, match, query, body):
        """上传的 DXF/DWG 按目标版本重写（降级/规范化），源文件不动。
        DWG 先经可选转换器（ODA File Converter / dwg2dxf）读入，缺了报可执行提示。"""
        from ..tools import pdf2cad
        path = str(body.get("path") or "").strip()
        if not path or not path.lower().endswith((".dxf", ".dwg")):
            raise ApiError(400, "请选择 DXF 或 DWG 文件")
        if not os.path.isfile(path):
            raise ApiError(404, "文件不存在或已过期，请重新上传")
        if not pdf2cad.ezdxf_available():
            raise ApiError(503, "DXF 写出组件未安装，请点「安装组件」")
        out_dir = _work_dir(self.storage)
        _gc_dir(out_dir)
        stem = os.path.splitext(os.path.basename(path))[0][:60] or "drawing"
        stem = re.sub(r"^[0-9a-f]{10}-", "", stem) or "drawing"   # 去上传 uuid 前缀
        out_path = os.path.join(out_dir, f"{uuid.uuid4().hex[:10]}-{stem}.dxf")
        try:
            stat = pdf2cad.downgrade_dxf(
                path, out_path, str(body.get("dxf_version") or ""))
        except pdf2cad.Pdf2CadError as e:
            raise ApiError(e.status, e.message) from e
        from urllib.parse import quote
        fname = os.path.basename(out_path)
        return 200, {
            "ok": True,
            "file": fname,
            "download": f"/api/pdf2cad/file/{quote(fname)}",
            **stat,
        }

    def pdf2cad_preview(self, match, query, body):
        """首页渲染预览（base64 PNG）。"""
        from ..tools import pdf2cad
        path = str(body.get("path") or "").strip()
        if not path or not _PDF_RE.search(path):
            raise ApiError(400, "请先上传 PDF 文件")
        if not os.path.isfile(path):
            raise ApiError(404, "文件不存在或已过期，请重新上传")
        try:
            page = int(body.get("page") or 1)
        except (TypeError, ValueError):
            page = 1
        try:
            b64 = pdf2cad.render_preview(path, page=max(1, page))
        except Exception as e:
            raise ApiError(500, f"预览渲染失败：{e}") from e
        return 200, {"ok": True, "image": b64}

    def pdf2cad_save(self, match, query, body):
        """桌面端落盘：把已生成的 DXF 复制进用户选定的目录。
        WebView2 里 location.href/<a download> 不会真正落盘（见导出功能同款注释）。"""
        safe = os.path.basename(str(body.get("file") or ""))
        if not safe.endswith(".dxf"):
            raise ApiError(400, "无效的结果文件")
        data_dir = _work_dir(self.storage)
        src = os.path.join(data_dir, safe)
        if not os.path.isfile(src):
            raise ApiError(404, "结果文件不存在或已过期，请重新转换")
        target = str(body.get("target_dir") or "").strip().strip('"')
        if not target or not os.path.isdir(target):
            raise ApiError(400, "目标文件夹不存在，请重新选择")
        # 名字还原：去 uuid 前缀
        stem = re.sub(r"^[0-9a-f]{10}-", "", os.path.splitext(safe)[0])
        dest = os.path.join(target, f"{stem}.dxf")
        n = 1
        while os.path.exists(dest):
            dest = os.path.join(target, f"{stem}-{n}.dxf")
            n += 1
        try:
            import shutil
            shutil.copy2(src, dest)
        except OSError as e:
            raise ApiError(500, f"保存失败：{e}") from e
        return 200, {"ok": True, "path": dest}

    def pdf2cad_install(self, match, query, body):
        """一键安装 DXF 写出组件 ezdxf（国内镜像链）。"""
        from ..tools import pdf2cad
        if pdf2cad.ezdxf_available():
            return 200, {"ok": True, "message": "DXF 组件已就绪"}
        from .. import deps
        import importlib.util
        log: list = []
        ok = deps.pip_install(
            "ezdxf",
            check=lambda: importlib.util.find_spec("ezdxf") is not None,
            on_log=log.append)
        return 200, {
            "ok": ok,
            "log": "\n".join(log)[-2000:],
            "message": "DXF 组件安装成功" if ok else "安装失败，请手动执行：pip install ezdxf",
        }
