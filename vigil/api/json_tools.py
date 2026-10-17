"""JSON 工作台的大文件接口（唯一一个：流式格式化/压缩/校验）。

小文件全在前端解析；只有用户在桌面端选了超过前端上限的文件，才走这里。
输入路径必须已由前端调用 /api/paths/allow 登记；输出路径与文件管理工具
共用同一套写闸（结构拒写区 / 凭据区 / 数据目录根）。
"""
from __future__ import annotations

import os

from .common import ApiError


class JsonToolsApiMixin:
    def json_large(self, match, query, body):
        from ..tools import json_tools
        from ..web_streams import FileStreamsMixin

        raw = str((body or {}).get("path") or "").strip().strip('"')
        if not raw:
            raise ApiError(400, "缺少文件路径")
        full = os.path.abspath(os.path.expanduser(raw))
        data_dir = ""
        try:
            path = getattr(self.storage, "path", "")
            if path and path != ":memory:":
                data_dir = os.path.dirname(os.path.abspath(path))
        except (AttributeError, TypeError):
            data_dir = ""
        if not FileStreamsMixin.files_read_allowed(full, data_dir):
            raise ApiError(403, "路径未放行：请先在文件页浏览该文件所在目录")
        if not os.path.isfile(full):
            raise ApiError(404, "文件不存在")

        action = str((body or {}).get("action") or "format").strip().lower()
        if action not in ("format", "minify", "validate"):
            raise ApiError(400, "处理方式只能是 format / minify / validate")
        output_path = str((body or {}).get("output_path") or "").strip().strip('"')
        if output_path:
            self._reject_write(os.path.abspath(os.path.expanduser(output_path)))
        overwrite = bool((body or {}).get("overwrite"))
        jsonl = bool((body or {}).get("jsonl"))
        try:
            indent = int((body or {}).get("indent") if (body or {}).get("indent") is not None else 2)
        except (TypeError, ValueError) as e:
            raise ApiError(400, "缩进必须是数字") from e
        try:
            result = json_tools.process_file(
                full,
                action=action,
                indent=indent,
                output_path=output_path,
                jsonl=jsonl,
                overwrite=overwrite,
            )
        except json_tools.JsonStreamError as e:
            raise ApiError(422, f"第 {e.line} 行第 {e.column} 列：{e.message}") from e
        except FileNotFoundError as e:
            raise ApiError(404, str(e)) from e
        except PermissionError as e:
            raise ApiError(403, f"没有权限读写该路径：{e.filename or full}") from e
        except OSError as e:
            raise ApiError(500, f"处理文件失败：{e}") from e
        return 200, {"ok": True, **result}
