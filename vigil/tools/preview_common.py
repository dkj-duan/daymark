"""扩展文件预览公共常量、异常与解码辅助函数。"""
from __future__ import annotations

import logging
import subprocess

log = logging.getLogger("vigil.preview_extra")

SQLITE_MAX_TABLES = 200
SQLITE_PREVIEW_ROWS = 300
SQLITE_PREVIEW_COLS = 40
SQLITE_CELL_LIMIT = 1024

XLS_MAX_BYTES = 24 * 1024 * 1024
XLS_PREVIEW_SHEETS = 8
XLS_PREVIEW_ROWS = 300
XLS_PREVIEW_COLS = 40

EML_MAX_BYTES = 20 * 1024 * 1024
IPYNB_MAX_BYTES = 20 * 1024 * 1024
CERT_MAX_BYTES = 512 * 1024
DXF_MAX_BYTES = 32 * 1024 * 1024
DXF_MAX_ENTITIES = 25000

ARCHIVE_ENTRY_TEXT_MAX = 256 * 1024
ARCHIVE_ENTRY_IMG_MAX = 6 * 1024 * 1024
HEX_WINDOW_BYTES = 8192       # 512 行 × 16 字节，清晰且秒开

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class PreviewExtraError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _decode_bytes(raw: bytes) -> tuple:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", "replace"), "utf-16"
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace"), "utf-8"


def _fmt_cell(val) -> str:
    if val is None:
        return ""
    if isinstance(val, (bytes, bytearray, memoryview)):
        n = len(val)
        return f"<BLOB {n:,} B>"
    s = str(val)
    return s if len(s) <= SQLITE_CELL_LIMIT else s[:SQLITE_CELL_LIMIT] + "…"
