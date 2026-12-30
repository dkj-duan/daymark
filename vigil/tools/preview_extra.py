"""扩展文件预览解析器：SQLite / SSL 证书 / 邮件 / Notebook / 老版表格与文档 /
DXF 矢量图纸 / 压缩包内预览 / RAR / 图像 EXIF 与 RAW / FFmpeg 媒体探测与缩略图 /
文件夹速览 / 二进制 Hex 与 PE 头检测。

设计约束：
- 所有外部第三方库（cryptography / xlrd / olefile / ezdxf / pillow_heif / py7zr）
  一律在函数内按需 import 并优雅降级；
- 所有文件读取严格有界（字节上限 / 行列上限 / 图元上限 / 超时控制），只读不写原文件；
- 本模块仅处理调用方（file_manager / files API / web_streams）已完成路径读闸校验的文件。
"""
from __future__ import annotations

import atexit
import base64
from collections import OrderedDict
from datetime import datetime, timezone
import email
from email import policy as email_policy
import html as html_lib
import io
import json
import logging
import math
import os
import re
import shutil
import sqlite3
import struct
import subprocess
import tarfile
import tempfile
import threading
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import quote

log = logging.getLogger("vigil.preview_extra")

# ---------- 通用常量 ----------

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

_MEDIA_SHEET_CACHE: OrderedDict = OrderedDict()
_MEDIA_SHEET_LOCK = threading.Lock()
_MEDIA_SHEET_MAX_ITEMS = 16

_CHM_CACHE: OrderedDict = OrderedDict()
_CHM_LOCK = threading.Lock()
_CHM_MAX_ITEMS = 4
CHM_MAX_BYTES = 48 * 1024 * 1024

_STAGE_CACHE: OrderedDict = OrderedDict()   # key -> (staged_file_path, holder_dir, size)
_STAGE_LOCK = threading.Lock()
_STAGE_MAX_ITEMS = 16
_STAGE_MAX_TOTAL_BYTES = 160 * 1024 * 1024
ARCHIVE_STAGE_MAX_BYTES = 64 * 1024 * 1024


def _cleanup_chm_cache():
    with _CHM_LOCK:
        for _, tmp_dir in list(_CHM_CACHE.values()):
            shutil.rmtree(tmp_dir, ignore_errors=True)
        _CHM_CACHE.clear()
    with _STAGE_LOCK:
        for _, holder_dir, _ in list(_STAGE_CACHE.values()):
            shutil.rmtree(holder_dir, ignore_errors=True)
        _STAGE_CACHE.clear()


atexit.register(_cleanup_chm_cache)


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


# ---------- 1. SQLite 数据库只读预览 ----------

def _sqlite_uri(full: str, *, immutable: bool = False) -> str:
    norm = os.path.abspath(full).replace("\\", "/")
    if not norm.startswith("/"):
        norm = "/" + norm
    uri = "file:" + quote(norm, safe="/:")
    return uri + ("?mode=ro&immutable=1" if immutable else "?mode=ro")


def _connect_sqlite_ro(full: str) -> sqlite3.Connection:
    try:
        conn = sqlite3.connect(_sqlite_uri(full, immutable=False), uri=True, timeout=2.0)
        conn.execute("PRAGMA query_only = ON")
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1")
        return conn
    except sqlite3.Error:
        conn = sqlite3.connect(_sqlite_uri(full, immutable=True), uri=True, timeout=2.0)
        conn.execute("PRAGMA query_only = ON")
        conn.execute("SELECT 1 FROM sqlite_master LIMIT 1")
        return conn


def _quote_ident(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def read_sqlite_preview(full: str, table: str = "") -> dict:
    """只读打开 SQLite 数据库，返回表清单、表结构与选中表的前 300 行网格数据。"""
    size = os.path.getsize(full)
    try:
        with open(full, "rb") as f:
            head = f.read(16)
    except OSError as e:
        raise PreviewExtraError(400, f"无法读取数据库：{e}") from e
    if head != b"SQLite format 3\x00" and size > 0:
        raise PreviewExtraError(400, "不是有效的 SQLite 3 数据库文件")
    try:
        conn = _connect_sqlite_ro(full)
    except sqlite3.Error as e:
        raise PreviewExtraError(400, f"无法以只读方式打开数据库：{e}") from e
    try:
        cur = conn.cursor()
        rows = cur.execute(
            "SELECT name, type FROM sqlite_master "
            "WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%' "
            "ORDER BY CASE type WHEN 'table' THEN 0 ELSE 1 END, name COLLATE NOCASE"
        ).fetchall()
        tables = []
        for tname, ttype in rows[:SQLITE_MAX_TABLES]:
            qt = _quote_ident(tname)
            row_count = None
            rows_capped = False
            try:
                cnt = cur.execute(
                    f"SELECT COUNT(*) FROM (SELECT 1 FROM {qt} LIMIT 100001)"
                ).fetchone()[0]
                if cnt > 100000:
                    row_count = 100000
                    rows_capped = True
                else:
                    row_count = int(cnt)
            except sqlite3.Error:
                row_count = None
            cols_meta = []
            try:
                for col in cur.execute(f"PRAGMA table_info({qt})").fetchall():
                    cols_meta.append({
                        "name": str(col[1]),
                        "type": str(col[2] or ""),
                        "pk": bool(col[5]),
                    })
            except sqlite3.Error:
                cols_meta = []
            tables.append({
                "name": str(tname),
                "type": str(ttype),
                "rows": row_count,
                "rows_capped": rows_capped,
                "columns": cols_meta,
            })

        table_names = [t["name"] for t in tables]
        active = table if table in table_names else (table_names[0] if table_names else "")
        sheet = None
        if active:
            qt = _quote_ident(active)
            meta = next((t for t in tables if t["name"] == active), None)
            try:
                qcur = conn.execute(f"SELECT * FROM {qt} LIMIT ?", (SQLITE_PREVIEW_ROWS + 1,))
                col_names = [d[0] for d in (qcur.description or [])]
                fetched = qcur.fetchmany(SQLITE_PREVIEW_ROWS + 1)
                has_more = len(fetched) > SQLITE_PREVIEW_ROWS
                data_rows = fetched[:SQLITE_PREVIEW_ROWS]
                col_count = min(len(col_names), SQLITE_PREVIEW_COLS)
                grid_rows = [{"n": 1, "cells": col_names[:col_count]}]
                for idx, row in enumerate(data_rows, start=2):
                    grid_rows.append({
                        "n": idx,
                        "cells": [_fmt_cell(v) for v in row[:col_count]],
                    })
                total_rows = (meta["rows"] + 1) if (meta and meta["rows"] is not None) else len(grid_rows)
                sheet = {
                    "name": active,
                    "cols": col_count,
                    "rows": grid_rows,
                    "total_rows": total_rows,
                    "partial": bool(has_more or (meta and meta["rows_capped"])),
                    "truncated": bool(has_more or len(col_names) > SQLITE_PREVIEW_COLS),
                }
            except sqlite3.Error as e:
                raise PreviewExtraError(400, f"读取数据表「{active}」失败：{e}") from e
        return {
            "size": size,
            "table_total": len(rows),
            "tables": tables,
            "active_table": active,
            "sheets": [sheet] if sheet else [],
        }
    finally:
        conn.close()


# ---------- 2. SSL / X.509 证书解析 ----------

def _x509_name_dict(name) -> dict:
    from cryptography.x509.oid import NameOID
    mapping = [
        ("CN", NameOID.COMMON_NAME),
        ("O", NameOID.ORGANIZATION_NAME),
        ("OU", NameOID.ORGANIZATIONAL_UNIT_NAME),
        ("C", NameOID.COUNTRY_NAME),
        ("ST", NameOID.STATE_OR_PROVINCE_NAME),
        ("L", NameOID.LOCALITY_NAME),
    ]
    out = {}
    for label, oid in mapping:
        attrs = name.get_attributes_for_oid(oid)
        if attrs:
            out[label] = ", ".join(str(a.value) for a in attrs)
    out["rfc4514"] = name.rfc4514_string()
    return out


def _key_summary(pub) -> str:
    cls = pub.__class__.__name__
    size = getattr(pub, "key_size", None)
    curve = getattr(getattr(pub, "curve", None), "name", None)
    if curve:
        return f"EC ({curve})"
    if "RSA" in cls and size:
        return f"RSA {size} bit"
    if "Ed25519" in cls:
        return "Ed25519"
    if "Ed448" in cls:
        return "Ed448"
    return f"{cls} {size}" if size else cls


def _cert_to_dict(cert) -> dict:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    now = datetime.now(timezone.utc)
    nb = getattr(cert, "not_valid_before_utc", None) or cert.not_valid_before.replace(tzinfo=timezone.utc)
    na = getattr(cert, "not_valid_after_utc", None) or cert.not_valid_after.replace(tzinfo=timezone.utc)
    days_left = int((na - now).total_seconds() // 86400)
    if now < nb:
        status = "not_yet_valid"
    elif now > na:
        status = "expired"
    elif days_left <= 30:
        status = "expiring"
    else:
        status = "valid"

    sans = []
    try:
        ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        for dns in ext.get_values_for_type(x509.DNSName):
            sans.append(f"DNS:{dns}")
        for ip in ext.get_values_for_type(x509.IPAddress):
            sans.append(f"IP:{ip}")
        for mail in ext.get_values_for_type(x509.RFC822Name):
            sans.append(f"Email:{mail}")
    except x509.ExtensionNotFound:
        pass

    is_ca = False
    try:
        bc = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
        is_ca = bool(bc.ca)
    except x509.ExtensionNotFound:
        pass

    sha256 = ":".join(f"{b:02X}" for b in cert.fingerprint(hashes.SHA256()))
    sha1 = ":".join(f"{b:02X}" for b in cert.fingerprint(hashes.SHA1()))
    sig = getattr(getattr(cert, "signature_hash_algorithm", None), "name", "") or ""
    return {
        "subject": _x509_name_dict(cert.subject),
        "issuer": _x509_name_dict(cert.issuer),
        "sans": sans[:120],
        "serial_hex": format(cert.serial_number, "X"),
        "not_before": nb.strftime("%Y-%m-%d %H:%M UTC"),
        "not_after": na.strftime("%Y-%m-%d %H:%M UTC"),
        "days_left": days_left,
        "status": status,
        "is_ca": is_ca,
        "self_signed": cert.subject == cert.issuer,
        "key": _key_summary(cert.public_key()),
        "sig_alg": sig.upper() if sig else "—",
        "sha256": sha256,
        "sha1": sha1,
    }


def read_cert_preview(full: str) -> dict:
    """解析 PEM / DER 证书（含多证书链），返回结构化证书卡片与原始 PEM。"""
    size = os.path.getsize(full)
    if size > CERT_MAX_BYTES:
        raise PreviewExtraError(400, "证书文件过大，请使用文本查看")
    try:
        with open(full, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise PreviewExtraError(400, f"读取证书失败：{e}") from e
    try:
        from cryptography import x509
    except ImportError as e:
        raise PreviewExtraError(
            400, "证书解析需要 cryptography：pip install cryptography") from e

    certs = []
    pem_blocks = re.findall(
        rb"-----BEGIN CERTIFICATE-----[\s\S]+?-----END CERTIFICATE-----", raw)
    if pem_blocks:
        for blk in pem_blocks[:12]:
            try:
                certs.append(x509.load_pem_x509_certificate(blk))
            except Exception as e:
                log.debug("跳过无法解析的 PEM 证书块：%s", e)
        fmt = "PEM"
        raw_text = raw.decode("utf-8", "replace")[:32768]
    else:
        try:
            certs.append(x509.load_der_x509_certificate(raw))
            fmt = "DER"
            from cryptography.hazmat.primitives import serialization
            raw_text = certs[0].public_bytes(serialization.Encoding.PEM).decode("ascii", "replace")
        except Exception as e:
            # 可能是私钥 / CSR PEM 文件
            txt = raw.decode("utf-8", "replace")
            if "-----BEGIN " in txt:
                m = re.search(r"-----BEGIN ([A-Z0-9 ]+)-----", txt)
                kind_label = m.group(1) if m else "PEM"
                return {
                    "format": "PEM",
                    "pem_kind": kind_label,
                    "certs": [],
                    "raw_text": txt[:32768],
                    "note": f"该文件为「{kind_label}」PEM 文件（非 X.509 公钥证书）",
                }
            raise PreviewExtraError(400, f"无法解析证书：{e}") from e

    if not certs:
        raise PreviewExtraError(400, "未在文件中找到有效的 X.509 证书")
    return {
        "format": fmt,
        "pem_kind": "CERTIFICATE",
        "certs": [_cert_to_dict(c) for c in certs],
        "raw_text": raw_text,
        "note": "",
    }


# ---------- 3. 邮件预览（.eml / .msg） ----------

def _read_msg_preview(full: str) -> dict:
    try:
        import olefile
    except ImportError as e:
        raise PreviewExtraError(400, "MSG 邮件预览需要安装 olefile：pip install olefile") from e
    try:
        ole = olefile.OleFileIO(full)
    except Exception as e:
        raise PreviewExtraError(400, f"无法打开 MSG 邮件：{e}") from e

    def _read_prop(code: str) -> str:
        # Unicode UTF-16LE (001F) 优先，其次 ANSI (001E)
        for suffix, enc in (("001F", "utf-16-le"), ("001E", "gbk")):
            name = f"__substg1.0_{code}{suffix}"
            if ole.exists(name):
                try:
                    return ole.openstream(name).read().decode(enc, "replace").rstrip("\x00")
                except Exception:
                    continue
        return ""

    try:
        subject = _read_prop("0037") or os.path.basename(full)
        sender_name = _read_prop("0C1A")
        sender_addr = _read_prop("0C1F")
        sender = f"{sender_name} <{sender_addr}>" if (sender_name and sender_addr) else (sender_name or sender_addr)
        to_addr = _read_prop("0E04")
        cc_addr = _read_prop("0E03")
        text_body = _read_prop("1000")
        html_body = ""
        for hname in ("__substg1.0_10130102", "__substg1.0_1013001F", "__substg1.0_1013001E"):
            if ole.exists(hname):
                raw = ole.openstream(hname).read()
                if hname.endswith("001F"):
                    html_body = raw.decode("utf-16-le", "replace")
                else:
                    html_body, _ = _decode_bytes(raw)
                break
        attachments = []
        seen_attach = set()
        for entry in ole.listdir(streams=True, storages=False):
            if entry and entry[0].startswith("__attach_version1.0_") and entry[0] not in seen_attach:
                seen_attach.add(entry[0])
                prefix = entry[0]
                aname = ""
                for prop in ("3707001F", "3704001F", "3707001E", "3704001E"):
                    p = [prefix, f"__substg1.0_{prop}"]
                    if ole.exists(p):
                        raw = ole.openstream(p).read()
                        aname = raw.decode("utf-16-le" if prop.endswith("001F") else "gbk", "replace").rstrip("\x00")
                        break
                asize = 0
                data_path = [prefix, "__substg1.0_37010102"]
                if ole.exists(data_path):
                    try:
                        asize = int(ole.get_size(data_path))
                    except Exception:
                        asize = 0
                attachments.append({"name": aname or prefix, "content_type": "", "size": asize})
        meta_date = ""
        try:
            m = ole.get_metadata()
            dt = getattr(m, "create_time", None) or getattr(m, "last_saved_time", None)
            if dt:
                meta_date = dt.strftime("%Y-%m-%d %H:%M")
        except Exception:
            meta_date = ""
        return {
            "format": "MSG",
            "subject": subject,
            "from": sender,
            "to": to_addr,
            "cc": cc_addr,
            "date": meta_date,
            "html": html_body[:400000],
            "text": text_body[:200000],
            "attachments": attachments[:50],
        }
    finally:
        ole.close()


def read_eml_preview(full: str) -> dict:
    """解析 .eml / .msg 邮件：发件人/收件人/主题/时间/HTML 与纯文本正文/附件列表。"""
    size = os.path.getsize(full)
    if size > EML_MAX_BYTES:
        raise PreviewExtraError(400, "邮件超过 20MB，暂不支持预览")
    if full.lower().endswith(".msg"):
        return _read_msg_preview(full)
    try:
        with open(full, "rb") as f:
            msg = email.parser.BytesParser(policy=email_policy.default).parse(f)
    except Exception as e:
        raise PreviewExtraError(400, f"解析 EML 邮件失败：{e}") from e

    html_parts, text_parts, attachments = [], [], []
    if msg.is_multipart():
        for part in msg.walk():
            if part.is_multipart():
                continue
            disp = str(part.get_content_disposition() or "").lower()
            ctype = str(part.get_content_type() or "").lower()
            fname = part.get_filename()
            if disp == "attachment" or fname:
                payload = part.get_payload(decode=True) or b""
                attachments.append({
                    "name": str(fname or "未命名附件"),
                    "content_type": ctype,
                    "size": len(payload),
                })
                continue
            if ctype == "text/html":
                try:
                    html_parts.append(part.get_content())
                except Exception:
                    raw = part.get_payload(decode=True) or b""
                    html_parts.append(_decode_bytes(raw)[0])
            elif ctype == "text/plain":
                try:
                    text_parts.append(part.get_content())
                except Exception:
                    raw = part.get_payload(decode=True) or b""
                    text_parts.append(_decode_bytes(raw)[0])
    else:
        ctype = str(msg.get_content_type() or "").lower()
        try:
            body_txt = msg.get_content()
        except Exception:
            raw = msg.get_payload(decode=True) or b""
            body_txt = _decode_bytes(raw)[0]
        if ctype == "text/html":
            html_parts.append(str(body_txt))
        else:
            text_parts.append(str(body_txt))

    return {
        "format": "EML",
        "subject": str(msg.get("Subject") or "(无主题)"),
        "from": str(msg.get("From") or ""),
        "to": str(msg.get("To") or ""),
        "cc": str(msg.get("Cc") or ""),
        "date": str(msg.get("Date") or ""),
        "html": "\n".join(html_parts)[:400000],
        "text": "\n".join(text_parts)[:200000],
        "attachments": attachments[:50],
    }


# ---------- 4. Jupyter Notebook (.ipynb) 结构化预览 ----------

def _join_src(val) -> str:
    if isinstance(val, list):
        return "".join(str(x) for x in val)
    return str(val or "")


def read_ipynb_preview(full: str) -> dict:
    """解析 Jupyter Notebook 单元格与输出（文本 / 错误 / 内嵌 PNG 图片）。"""
    size = os.path.getsize(full)
    if size > IPYNB_MAX_BYTES:
        raise PreviewExtraError(400, "Notebook 超过 20MB，暂不支持结构化预览")
    try:
        with open(full, "r", encoding="utf-8-sig") as f:
            doc = json.load(f)
    except Exception as e:
        raise PreviewExtraError(400, f"解析 Notebook JSON 失败：{e}") from e
    if not isinstance(doc, dict) or not isinstance(doc.get("cells"), list):
        raise PreviewExtraError(400, "不是有效的 Jupyter Notebook 文件")

    meta = doc.get("metadata") or {}
    ks = meta.get("kernelspec") or {}
    li = meta.get("language_info") or {}
    raw_cells = doc["cells"]
    cells = []
    for raw_c in raw_cells[:150]:
        if not isinstance(raw_c, dict):
            continue
        ctype = str(raw_c.get("cell_type") or "code")
        source = _join_src(raw_c.get("source"))[:60000]
        outputs = []
        for out in (raw_c.get("outputs") or [])[:16]:
            if not isinstance(out, dict):
                continue
            otype = out.get("output_type")
            if otype == "stream":
                outputs.append({
                    "kind": "stream",
                    "name": str(out.get("name") or "stdout"),
                    "text": _join_src(out.get("text"))[:24000],
                })
            elif otype == "error":
                tb = "\n".join(str(x) for x in (out.get("traceback") or []))
                tb_clean = re.sub(r"\x1b\[[0-9;]*m", "", tb)
                outputs.append({
                    "kind": "error",
                    "ename": str(out.get("ename") or "Error"),
                    "evalue": str(out.get("evalue") or ""),
                    "text": tb_clean[:24000],
                })
            elif otype in ("execute_result", "display_data"):
                data = out.get("data") or {}
                if "image/png" in data:
                    b64 = _join_src(data["image/png"]).replace("\n", "").strip()
                    if len(b64) <= 2_800_000:
                        outputs.append({"kind": "image", "src": f"data:image/png;base64,{b64}"})
                        continue
                if "image/jpeg" in data:
                    b64 = _join_src(data["image/jpeg"]).replace("\n", "").strip()
                    if len(b64) <= 2_800_000:
                        outputs.append({"kind": "image", "src": f"data:image/jpeg;base64,{b64}"})
                        continue
                if "text/plain" in data:
                    outputs.append({"kind": "text", "text": _join_src(data["text/plain"])[:24000]})
        cells.append({
            "cell_type": ctype,
            "execution_count": raw_c.get("execution_count"),
            "source": source,
            "outputs": outputs,
        })
    return {
        "kernel": str(ks.get("display_name") or ks.get("name") or ""),
        "language": str(li.get("name") or ks.get("language") or "python"),
        "cell_total": len(raw_cells),
        "truncated": len(raw_cells) > 150,
        "cells": cells,
    }


# ---------- 5. 老版 Excel (.xls) 与 OpenDocument 表格 (.ods) ----------

def read_xls_preview(full: str) -> dict:
    """使用 xlrd 读取老版二进制 .xls，输出与 SheetGrid 完全同构的数据。"""
    size = os.path.getsize(full)
    if size > XLS_MAX_BYTES:
        raise PreviewExtraError(400, f"表格超过 {XLS_MAX_BYTES // (1024 * 1024)}MB，请用默认程序打开")
    try:
        import xlrd
    except ImportError as e:
        raise PreviewExtraError(400, "XLS 预览需要安装 xlrd：pip install xlrd") from e
    try:
        wb = xlrd.open_workbook(full, on_demand=True)
    except Exception as e:
        raise PreviewExtraError(400, f"无法打开 XLS 表格：{e}") from e
    try:
        sheets = []
        total_sheets = wb.nsheets
        for si in range(min(total_sheets, XLS_PREVIEW_SHEETS)):
            sh = wb.sheet_by_index(si)
            nrows = sh.nrows
            ncols = min(sh.ncols, XLS_PREVIEW_COLS)
            out_rows = []
            for r in range(min(nrows, XLS_PREVIEW_ROWS)):
                cells = []
                for c in range(ncols):
                    cell = sh.cell(r, c)
                    if cell.ctype == xlrd.XL_CELL_EMPTY:
                        cells.append("")
                    elif cell.ctype == xlrd.XL_CELL_DATE:
                        try:
                            dt = xlrd.xldate_as_tuple(cell.value, wb.datemode)
                            if dt[3:] == (0, 0, 0):
                                cells.append(f"{dt[0]:04d}-{dt[1]:02d}-{dt[2]:02d}")
                            else:
                                cells.append(f"{dt[0]:04d}-{dt[1]:02d}-{dt[2]:02d} {dt[3]:02d}:{dt[4]:02d}:{dt[5]:02d}")
                        except Exception:
                            cells.append(str(cell.value))
                    elif cell.ctype == xlrd.XL_CELL_NUMBER:
                        v = cell.value
                        cells.append(str(int(v)) if float(v).is_integer() else str(v))
                    elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                        cells.append("TRUE" if cell.value else "FALSE")
                    else:
                        cells.append(_fmt_cell(cell.value))
                out_rows.append({"n": r + 1, "cells": cells})
            sheets.append({
                "name": sh.name,
                "cols": ncols,
                "rows": out_rows,
                "total_rows": nrows,
                "truncated": nrows > XLS_PREVIEW_ROWS or sh.ncols > XLS_PREVIEW_COLS,
            })
        if not sheets:
            raise PreviewExtraError(400, "XLS 中没有工作表")
        return {"sheets": sheets, "sheet_total": total_sheets}
    finally:
        wb.release_resources()


def read_ods_preview(full: str) -> dict:
    """标准库解析 OpenDocument .ods 表格（content.xml），输出与 SheetGrid 同构。"""
    size = os.path.getsize(full)
    if size > XLS_MAX_BYTES:
        raise PreviewExtraError(400, "ODS 表格过大，请用默认程序打开")
    try:
        with zipfile.ZipFile(full) as zf:
            xml_bytes = zf.read("content.xml")
    except (zipfile.BadZipFile, KeyError, OSError) as e:
        raise PreviewExtraError(400, f"无法解析 ODS 表格：{e}") from e
    if len(xml_bytes) > 16 * 1024 * 1024:
        raise PreviewExtraError(400, "ODS 内容过大，请用默认程序打开")
    ns_tbl = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
    ns_txt = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise PreviewExtraError(400, f"ODS XML 解析失败：{e}") from e

    tables = root.findall(f".//{ns_tbl}table")
    sheets = []
    for tbl in tables[:XLS_PREVIEW_SHEETS]:
        name = tbl.attrib.get(f"{ns_tbl}name") or f"Sheet{len(sheets) + 1}"
        out_rows = []
        max_cols = 0
        total_rows = 0
        truncated = False
        for tr in tbl.findall(f"{ns_tbl}table-row"):
            row_repeat = int(tr.attrib.get(f"{ns_tbl}number-rows-repeated") or 1)
            row_cells = []
            for tc in tr:
                if tc.tag not in (f"{ns_tbl}table-cell", f"{ns_tbl}covered-table-cell"):
                    continue
                rep = int(tc.attrib.get(f"{ns_tbl}number-columns-repeated") or 1)
                text = " ".join("".join(p.itertext()) for p in tc.findall(f".//{ns_txt}p")).strip()
                if not text and rep > 64:
                    # 尾部大量空单元格占位直接跳过
                    break
                take = min(rep, XLS_PREVIEW_COLS - len(row_cells))
                if take > 0:
                    row_cells.extend([_fmt_cell(text)] * take)
                if len(row_cells) >= XLS_PREVIEW_COLS:
                    if rep > take:
                        truncated = True
                    break
            # 去掉行尾空白单元格
            while row_cells and row_cells[-1] == "":
                row_cells.pop()
            if not row_cells and row_repeat > 32:
                continue
            actual_repeat = min(row_repeat, 20) if not row_cells else min(row_repeat, XLS_PREVIEW_ROWS - len(out_rows))
            total_rows += row_repeat
            for _ in range(max(0, actual_repeat)):
                if len(out_rows) >= XLS_PREVIEW_ROWS:
                    truncated = True
                    break
                max_cols = max(max_cols, len(row_cells))
                out_rows.append({"n": len(out_rows) + 1, "cells": list(row_cells)})
            if len(out_rows) >= XLS_PREVIEW_ROWS:
                truncated = True
                break
        sheets.append({
            "name": name,
            "cols": max(1, min(max_cols, XLS_PREVIEW_COLS)),
            "rows": out_rows,
            "total_rows": min(total_rows, 999999),
            "truncated": truncated,
        })
    if not sheets:
        raise PreviewExtraError(400, "ODS 中没有工作表")
    return {"sheets": sheets, "sheet_total": len(tables)}


# ---------- 6. RTF / ODT / ODP / 老版 DOC 文本提取 ----------

_RTF_SKIP_DESTS = frozenset((
    "fonttbl", "colortbl", "stylesheet", "info", "pict", "object", "datafield",
    "fldinst", "header", "footer", "headerl", "headerr", "headerf",
    "footerl", "footerr", "footerf", "listtable", "listoverridetable",
    "themedata", "colorschememapping", "latentstyles", "datastore", "xmlnstbl",
))


def read_rtf_preview(full: str, max_chars: int = 120000) -> dict:
    """纯 Python 解码 RTF 控制字、\\uN Unicode 与 \\'xx 本地编码（支持中文 GBK/CP936）。"""
    size = os.path.getsize(full)
    if size > 15 * 1024 * 1024:
        raise PreviewExtraError(400, "RTF 文件超过 15MB，请用默认程序打开")
    with open(full, "rb") as f:
        raw = f.read()
    text = raw.decode("latin-1")
    cpg_m = re.search(r"\\ansicpg(\d+)", text[:2048])
    cpg = int(cpg_m.group(1)) if cpg_m else 936
    enc = "gb18030" if cpg in (936, 54936) else f"cp{cpg}"

    out = []
    hex_buf = bytearray()
    stack = []
    uc_skip = 1
    skip_group = False
    i, n = 0, len(text)

    def _flush_hex():
        if hex_buf:
            try:
                out.append(hex_buf.decode(enc, "replace"))
            except LookupError:
                out.append(hex_buf.decode("cp1252", "replace"))
            hex_buf.clear()

    while i < n and len(out) < max_chars:
        ch = text[i]
        if ch == "{":
            _flush_hex()
            stack.append((uc_skip, skip_group))
            i += 1
        elif ch == "}":
            _flush_hex()
            if stack:
                uc_skip, skip_group = stack.pop()
            i += 1
        elif ch == "\\":
            i += 1
            if i >= n:
                break
            nxt = text[i]
            if nxt in ("\\", "{", "}"):
                _flush_hex()
                if not skip_group:
                    out.append(nxt)
                i += 1
            elif nxt == "*":
                skip_group = True
                i += 1
            elif nxt == "'":
                if i + 2 < n:
                    try:
                        b = int(text[i + 1:i + 3], 16)
                        if not skip_group:
                            hex_buf.append(b)
                    except ValueError:
                        pass
                    i += 3
                else:
                    i += 1
            elif nxt in ("\r", "\n"):
                _flush_hex()
                if not skip_group:
                    out.append("\n")
                i += 1
            elif nxt == "~":
                _flush_hex()
                if not skip_group:
                    out.append(" ")
                i += 1
            elif nxt.isalpha():
                j = i
                while j < n and text[j].isalpha():
                    j += 1
                word = text[i:j]
                k = j
                if k < n and text[k] == "-":
                    k += 1
                while k < n and text[k].isdigit():
                    k += 1
                param = text[j:k]
                i = k + (1 if k < n and text[k] == " " else 0)
                if word in _RTF_SKIP_DESTS:
                    skip_group = True
                elif word == "uc" and param:
                    try:
                        uc_skip = max(0, int(param))
                    except ValueError:
                        pass
                elif word == "u" and param:
                    _flush_hex()
                    if not skip_group:
                        try:
                            cp = int(param)
                            if cp < 0:
                                cp += 65536
                            out.append(chr(cp))
                        except ValueError:
                            pass
                    # 跳过 \u 后的替代字符（通常是 ? 或 \'xx）
                    skipped = 0
                    while skipped < uc_skip and i < n:
                        if text[i:i + 2] == "\\'":
                            i += 4
                        else:
                            i += 1
                        skipped += 1
                elif not skip_group:
                    _flush_hex()
                    if word in ("par", "line"):
                        out.append("\n")
                    elif word == "tab":
                        out.append("\t")
                    elif word == "emdash":
                        out.append("—")
                    elif word == "endash":
                        out.append("–")
            else:
                i += 1
        elif ch in ("\r", "\n"):
            i += 1
        else:
            _flush_hex()
            if not skip_group:
                out.append(ch)
            i += 1
    _flush_hex()
    joined = "".join(out)
    return {
        "kind": "office",
        "text": joined[:max_chars],
        "encoding": enc.upper(),
        "truncated": len(joined) > max_chars,
        "size": size,
        "note": "RTF 文本提取预览，完整排版请用默认程序打开",
    }


def read_odf_text_preview(full: str, max_chars: int = 120000) -> dict:
    """标准库解析 OpenDocument .odt / .odp 文本与幻灯片大纲。"""
    size = os.path.getsize(full)
    if size > 24 * 1024 * 1024:
        raise PreviewExtraError(400, "文档超过 24MB，请用默认程序打开")
    ext = os.path.splitext(full)[1].lower()
    try:
        with zipfile.ZipFile(full) as zf:
            xml_bytes = zf.read("content.xml")
    except (zipfile.BadZipFile, KeyError, OSError) as e:
        raise PreviewExtraError(400, f"无法解析 OpenDocument 文档：{e}") from e
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise PreviewExtraError(400, f"OpenDocument XML 解析失败：{e}") from e

    ns_txt = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
    ns_draw = "{urn:oasis:names:tc:opendocument:xmlns:drawing:1.0}"
    lines = []
    if ext == ".odp":
        for idx, page in enumerate(root.findall(f".//{ns_draw}page"), start=1):
            pname = page.attrib.get(f"{ns_draw}name") or f"第 {idx} 页"
            lines.append(f"=== {pname} ===")
            for el in page.iter():
                if el.tag in (f"{ns_txt}p", f"{ns_txt}h"):
                    t = "".join(el.itertext()).strip()
                    if t:
                        lines.append(t)
            lines.append("")
    else:
        for el in root.iter():
            if el.tag in (f"{ns_txt}p", f"{ns_txt}h"):
                t = "".join(el.itertext()).strip()
                if t:
                    lines.append(t)
    joined = "\n".join(lines)
    return {
        "kind": "office",
        "text": joined[:max_chars],
        "encoding": "UTF-8",
        "truncated": len(joined) > max_chars,
        "size": size,
        "note": f"{ext.upper().lstrip('.')} 文本提取预览，完整排版请用默认程序打开",
    }


def read_doc_preview(full: str, max_chars: int = 120000) -> dict:
    """老版二进制 .doc 预览（olefile 提取摘要元数据与可读正文段落）。"""
    size = os.path.getsize(full)
    if size > 24 * 1024 * 1024:
        raise PreviewExtraError(400, "DOC 文档超过 24MB，请用默认程序打开")
    # 某些 .doc 实际是 RTF 或 DOCX 改名
    with open(full, "rb") as f:
        head = f.read(8)
    if head.startswith(b"{\\rtf"):
        return read_rtf_preview(full, max_chars=max_chars)
    if head.startswith(b"PK\x03\x04"):
        from .compare import extract_docx_text
        txt = extract_docx_text(full)
        return {"kind": "office", "text": txt[:max_chars], "encoding": "",
                "truncated": len(txt) > max_chars, "size": size,
                "note": "该 .doc 文件实际为 DOCX 格式，已提取文本预览"}
    try:
        import olefile
    except ImportError as e:
        raise PreviewExtraError(400, "老版 DOC 预览需要安装 olefile：pip install olefile") from e
    if not olefile.isOleFile(full):
        raise PreviewExtraError(400, "不是有效的 Word .doc 文件")
    try:
        ole = olefile.OleFileIO(full)
    except Exception as e:
        raise PreviewExtraError(400, f"无法打开 DOC 文件：{e}") from e
    try:
        header_lines = []
        try:
            meta = ole.get_metadata()
            for label, attr in (("标题", "title"), ("作者", "author"), ("主题", "subject")):
                v = getattr(meta, attr, None)
                if v:
                    s = v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)
                    if s.strip():
                        header_lines.append(f"{label}：{s.strip()}")
        except Exception as exc:
            log.debug("读取 OLE Word 元数据跳过：%s", exc)
        if not ole.exists("WordDocument"):
            raise PreviewExtraError(400, "该 OLE 文件不是标准 Word 文档")
        raw = ole.openstream("WordDocument").read()
        # 从 WordDocument 流提取连续的 UTF-16LE 中文/英文段落，过滤控制块
        chunks = []
        if len(raw) >= 12:
            # Word FIB 偏移 0x0B 的 bit 0x01 表示加密
            if raw[11] & 0x01:
                raise PreviewExtraError(400, "该 DOC 文档已加密，无法预览")
        # 提取较长的 UTF-16LE 可打印串
        u16 = raw.decode("utf-16-le", "ignore")
        for m in re.finditer(r"[\u4e00-\u9fff\u3000-\u303f\uff00-\uffefA-Za-z0-9 ,.;:!?()\[\]\"'/\-_\t\r\n]{6,}", u16):
            seg = m.group(0).replace("\r", "\n").strip()
            if len(seg) >= 6 and not seg.startswith(("Root Entry", "WordDocument", "Normal", "Times New Roman")):
                chunks.append(seg)
            if sum(len(x) for x in chunks) >= max_chars:
                break
        body = "\n\n".join(chunks)
        if not body.strip():
            # 回退 ASCII 连续文本
            asc = re.findall(rb"[\x20-\x7e\r\n\t]{12,}", raw)
            body = "\n".join(b.decode("ascii", "ignore").strip() for b in asc[:400])
        prefix = ("\n".join(header_lines) + "\n\n" + "—" * 32 + "\n\n") if header_lines else ""
        full_text = (prefix + body).strip()
        if not full_text:
            raise PreviewExtraError(400, "未能从老版 DOC 提取到可读正文，请用 Word / WPS 打开")
        return {
            "kind": "office",
            "text": full_text[:max_chars],
            "encoding": "OLE2",
            "truncated": len(full_text) > max_chars,
            "size": size,
            "note": "老版 .doc 提取文本预览（非原始排版），完整版式请用默认程序打开",
        }
    finally:
        ole.close()


# ---------- 7. CAD 图纸 (.dxf) 轻量化 SVG 矢量渲染 ----------

_ACI_COLORS = {
    1: "#ef4444", 2: "#eab308", 3: "#22c55e", 4: "#06b6d4",
    5: "#3b82f6", 6: "#d946ef", 7: "currentColor", 8: "#94a3b8", 9: "#cbd5e1",
}


def _dxf_color(entity, layer_colors: dict) -> str:
    aci = getattr(entity.dxf, "color", 256)
    if aci == 256:   # BYLAYER
        aci = layer_colors.get(getattr(entity.dxf, "layer", "0"), 7)
    return _ACI_COLORS.get(aci, "currentColor")


def render_dxf_preview(full: str) -> dict:
    """用 ezdxf 解析 DXF 模型空间，生成分图层 SVG 路径（支持前端缩放、平移、开关图层）。"""
    size = os.path.getsize(full)
    if size > DXF_MAX_BYTES:
        raise PreviewExtraError(400, f"DXF 图纸超过 {DXF_MAX_BYTES // (1024 * 1024)}MB，请用 CAD 软件打开")
    try:
        import ezdxf
    except ImportError as e:
        raise PreviewExtraError(400, "DXF 预览需要安装 ezdxf：pip install ezdxf") from e
    try:
        doc = ezdxf.readfile(full)
    except Exception as e:
        raise PreviewExtraError(400, f"无法解析 DXF 图纸：{e}") from e

    msp = doc.modelspace()
    layer_colors = {}
    for layer in doc.layers:
        layer_colors[layer.dxf.name] = getattr(layer.dxf, "color", 7)

    layers_map: dict = {}
    xs, ys = [], []
    entity_total = 0
    rendered = 0
    truncated = False

    def _bucket(lname: str, color: str) -> dict:
        b = layers_map.get(lname)
        if b is None:
            b = {"name": lname, "color": color, "count": 0, "cmds": [], "texts": []}
            layers_map[lname] = b
        return b

    def _pt(x: float, y: float):
        if math.isfinite(x) and math.isfinite(y):
            xs.append(x)
            ys.append(y)

    def _emit_poly(bucket: dict, pts: list, closed: bool = False):
        if len(pts) < 2:
            return
        parts = []
        for idx, (x, y) in enumerate(pts):
            _pt(x, y)
            parts.append(f"{'M' if idx == 0 else 'L'}{x:.3f},{-y:.3f}")
        if closed:
            parts.append("Z")
        bucket["cmds"].append("".join(parts))

    def _visit(entities, depth: int = 0):
        nonlocal entity_total, rendered, truncated
        for e in entities:
            entity_total += 1
            if rendered >= DXF_MAX_ENTITIES:
                truncated = True
                return
            etype = e.dxftype()
            lname = str(getattr(e.dxf, "layer", "0") or "0")
            col = _dxf_color(e, layer_colors)
            bucket = _bucket(lname, col)
            try:
                if etype == "LINE":
                    s, t = e.dxf.start, e.dxf.end
                    _emit_poly(bucket, [(s.x, s.y), (t.x, t.y)])
                    bucket["count"] += 1
                    rendered += 1
                elif etype == "LWPOLYLINE":
                    pts = [(p[0], p[1]) for p in e.get_points("xy")]
                    _emit_poly(bucket, pts, closed=bool(e.closed))
                    bucket["count"] += 1
                    rendered += 1
                elif etype == "POLYLINE":
                    pts = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
                    _emit_poly(bucket, pts, closed=bool(e.is_closed))
                    bucket["count"] += 1
                    rendered += 1
                elif etype == "CIRCLE":
                    c = e.dxf.center
                    r = float(e.dxf.radius)
                    if r > 0 and math.isfinite(r):
                        pts = [(c.x + r * math.cos(a), c.y + r * math.sin(a))
                               for a in (i * math.tau / 36 for i in range(36))]
                        _emit_poly(bucket, pts, closed=True)
                        bucket["count"] += 1
                        rendered += 1
                elif etype == "ARC":
                    c = e.dxf.center
                    r = float(e.dxf.radius)
                    a0 = float(e.dxf.start_angle)
                    a1 = float(e.dxf.end_angle)
                    if a1 <= a0:
                        a1 += 360.0
                    steps = max(8, int((a1 - a0) / 10))
                    pts = []
                    for i in range(steps + 1):
                        rad = math.radians(a0 + (a1 - a0) * i / steps)
                        pts.append((c.x + r * math.cos(rad), c.y + r * math.sin(rad)))
                    _emit_poly(bucket, pts)
                    bucket["count"] += 1
                    rendered += 1
                elif etype == "ELLIPSE":
                    pts = [(p.x, p.y) for p in e.flattening(distance=0.5)]
                    _emit_poly(bucket, pts[:180])
                    bucket["count"] += 1
                    rendered += 1
                elif etype == "SPLINE":
                    pts = [(p.x, p.y) for p in e.flattening(distance=0.5)]
                    _emit_poly(bucket, pts[:180])
                    bucket["count"] += 1
                    rendered += 1
                elif etype in ("SOLID", "3DFACE"):
                    pts = []
                    for k in ("vtx0", "vtx1", "vtx2", "vtx3"):
                        v = getattr(e.dxf, k, None)
                        if v is not None:
                            pts.append((v.x, v.y))
                    _emit_poly(bucket, pts, closed=True)
                    bucket["count"] += 1
                    rendered += 1
                elif etype in ("TEXT", "MTEXT") and len(bucket["texts"]) < 400:
                    pos = getattr(e.dxf, "insert", None)
                    raw_t = e.plain_text() if etype == "MTEXT" else str(getattr(e.dxf, "text", "") or "")
                    txt = raw_t.strip().replace("\n", " ")[:120]
                    if pos is not None and txt:
                        _pt(pos.x, pos.y)
                        h = float(getattr(e.dxf, "height", 0) or getattr(e.dxf, "char_height", 0) or 2.5)
                        bucket["texts"].append({
                            "x": round(pos.x, 3), "y": round(-pos.y, 3),
                            "h": round(max(h, 0.5), 3), "text": txt,
                        })
                        bucket["count"] += 1
                        rendered += 1
                elif etype == "INSERT" and depth < 2:
                    _visit(e.virtual_entities(), depth + 1)
            except Exception:
                continue

    _visit(msp)
    if not xs or not ys:
        raise PreviewExtraError(400, "DXF 图纸模型空间为空或无可绘制实体")

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    w = max(max_x - min_x, 1.0)
    h = max(max_y - min_y, 1.0)
    pad = max(w, h) * 0.04
    vb_x = min_x - pad
    vb_y = -max_y - pad
    vb_w = w + pad * 2
    vb_h = h + pad * 2

    layers = []
    for item in sorted(layers_map.values(), key=lambda x: -x["count"]):
        if not item["cmds"] and not item["texts"]:
            continue
        layers.append({
            "name": item["name"],
            "color": item["color"],
            "count": item["count"],
            "d": " ".join(item["cmds"]),
            "texts": item["texts"],
        })
    return {
        "dxf_version": str(getattr(doc, "dxfversion", "") or ""),
        "viewBox": f"{vb_x:.3f} {vb_y:.3f} {vb_w:.3f} {vb_h:.3f}",
        "strokeWidth": round(max(vb_w, vb_h) * 0.0016, 4),
        "entity_total": entity_total,
        "rendered_count": rendered,
        "truncated": truncated,
        "layers": layers,
    }


# ---------- 8. RAR 清单与压缩包内文件点击预览 ----------

def _find_rar_cli() -> tuple:
    """探测本机已安装的 7z / UnRAR / WinRAR（只读列表，零额外依赖）。"""
    candidates = [
        ("7z", shutil.which("7z")),
        ("7z", r"C:\Program Files\7-Zip\7z.exe"),
        ("7z", r"C:\Program Files (x86)\7-Zip\7z.exe"),
        ("unrar", shutil.which("unrar")),
        ("unrar", r"C:\Program Files\WinRAR\UnRAR.exe"),
        ("unrar", r"C:\Program Files (x86)\WinRAR\UnRAR.exe"),
    ]
    for kind, exe in candidates:
        if exe and os.path.isfile(exe):
            return kind, exe
    return "", ""


def list_rar_entries(full: str, max_entries: int = 500) -> tuple:
    kind, exe = _find_rar_cli()
    if not exe:
        raise PreviewExtraError(
            400, "RAR 预览需本机安装 7-Zip 或 WinRAR（未检测到 7z.exe / UnRAR.exe）")
    try:
        if kind == "7z":
            proc = subprocess.run(
                [exe, "l", "-slt", "-ba", "--", full],
                capture_output=True, timeout=10, creationflags=_NO_WINDOW,
            )
            if proc.returncode != 0:
                err = _decode_bytes(proc.stderr or proc.stdout)[0].strip()[:200]
                raise PreviewExtraError(400, f"无法读取 RAR 清单：{err or '文件可能已加密或损坏'}")
            out = _decode_bytes(proc.stdout)[0]
            entries = []
            cur = {}
            for line in out.splitlines():
                if not line.strip():
                    if cur.get("Path"):
                        is_dir = cur.get("Folder") == "+" or str(cur.get("Attributes", "")).startswith("D")
                        name = cur["Path"].replace("\\", "/")
                        if is_dir and not name.endswith("/"):
                            name += "/"
                        try:
                            sz = None if is_dir else int(cur.get("Size") or 0)
                        except ValueError:
                            sz = None
                        try:
                            csz = None if is_dir else int(cur.get("Packed Size") or 0)
                        except ValueError:
                            csz = None
                        entries.append({"name": name, "is_dir": is_dir, "size": sz, "compressed": csz})
                    cur = {}
                    continue
                if " = " in line:
                    k, v = line.split(" = ", 1)
                    cur[k.strip()] = v.strip()
            total = len(entries)
            return total, entries[:max_entries]
        else:
            proc = subprocess.run(
                [exe, "vt", "-p-", "--", full],
                capture_output=True, timeout=10, creationflags=_NO_WINDOW,
            )
            if proc.returncode != 0:
                raise PreviewExtraError(400, "无法读取 RAR 清单（可能已加密或损坏）")
            out = _decode_bytes(proc.stdout)[0]
            entries = []
            cur = {}
            for line in out.splitlines():
                s = line.strip()
                if not s:
                    if cur.get("Name"):
                        is_dir = cur.get("Type") == "Directory"
                        name = cur["Name"].replace("\\", "/")
                        if is_dir and not name.endswith("/"):
                            name += "/"
                        try:
                            sz = None if is_dir else int(cur.get("Size") or 0)
                        except ValueError:
                            sz = None
                        entries.append({"name": name, "is_dir": is_dir, "size": sz, "compressed": None})
                    cur = {}
                    continue
                if ":" in s:
                    k, v = s.split(":", 1)
                    cur[k.strip()] = v.strip()
            total = len(entries)
            return total, entries[:max_entries]
    except PreviewExtraError:
        raise
    except subprocess.TimeoutExpired as e:
        raise PreviewExtraError(400, "读取 RAR 目录超时") from e
    except OSError as e:
        raise PreviewExtraError(400, f"调用 RAR 工具失败：{e}") from e


_INLINE_IMG_MIMES = {
    ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
    ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
    ".ico": "image/x-icon", ".svg": "image/svg+xml",
}


def decode_zip_name(info: zipfile.ZipInfo) -> str:
    """还原 Windows/传统工具生成的 ZIP 文件名编码（未置 UTF-8 标志位时 Python 按 cp437 错解）。"""
    name = info.filename
    if info.flag_bits & 0x800:
        return name
    try:
        raw = name.encode("cp437")
    except UnicodeEncodeError:
        return name
    if raw.isascii():
        return name
    for enc in ("utf-8", "gb18030", "big5", "shift_jis", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return name


def _decompile_chm(full: str) -> str:
    """将 .chm 解包到受控临时目录（按文件指纹缓存最多 4 份，退出自动清理）。"""
    size = os.path.getsize(full)
    if size > CHM_MAX_BYTES:
        raise PreviewExtraError(400, f"CHM 文档超过 {CHM_MAX_BYTES // (1024 * 1024)}MB，请用默认程序打开")
    st = os.stat(full)
    key = (os.path.abspath(full), st.st_mtime_ns, size)
    with _CHM_LOCK:
        hit = _CHM_CACHE.get(key)
        if hit is not None and os.path.isdir(hit[1]):
            _CHM_CACHE.move_to_end(key)
            return hit[1]

    out_dir = tempfile.mkdtemp(prefix="vigil-chm-")
    ok = False
    try:
        # 优先 7z（纯控制台且支持任意编码），回退 Windows 内置 hh.exe -decompile
        kind, exe = _find_rar_cli()
        if kind == "7z" and exe:
            proc = subprocess.run(
                [exe, "x", "-y", f"-o{out_dir}", "--", full],
                capture_output=True, timeout=15, creationflags=_NO_WINDOW,
            )
            ok = proc.returncode == 0
        if not ok and os.name == "nt":
            hh = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "hh.exe")
            if os.path.isfile(hh):
                subprocess.run(
                    [hh, "-decompile", out_dir, full],
                    capture_output=True, timeout=15, creationflags=_NO_WINDOW,
                )
                # hh.exe 返回码不恒为 0，以是否解出文件为准
                ok = any(os.scandir(out_dir))
    except subprocess.TimeoutExpired as e:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise PreviewExtraError(400, "CHM 帮助文档解析超时") from e
    except OSError as e:
        shutil.rmtree(out_dir, ignore_errors=True)
        raise PreviewExtraError(400, f"CHM 解析失败：{e}") from e

    if not ok or not any(os.scandir(out_dir)):
        shutil.rmtree(out_dir, ignore_errors=True)
        raise PreviewExtraError(400, "未能解包该 CHM 文档，请用默认程序打开")

    with _CHM_LOCK:
        _CHM_CACHE[key] = (key, out_dir)
        _CHM_CACHE.move_to_end(key)
        while len(_CHM_CACHE) > _CHM_MAX_ITEMS:
            _, (_, old_dir) = _CHM_CACHE.popitem(last=False)
            shutil.rmtree(old_dir, ignore_errors=True)
    return out_dir


def _parse_chm_toc(root_dir: str) -> list:
    """解析 CHM 中的 .hhc 目录树；无 .hhc 时列出解包出的 HTML 页面。"""
    hhc_path = ""
    html_files = []
    for dp, _, fns in os.walk(root_dir):
        for fn in fns:
            low = fn.lower()
            full_p = os.path.join(dp, fn)
            rel = os.path.relpath(full_p, root_dir).replace("\\", "/")
            if low.endswith(".hhc") and not hhc_path:
                hhc_path = full_p
            elif low.endswith((".htm", ".html")) and not fn.startswith("#"):
                html_files.append(rel)

    items = []
    seen = set()
    if hhc_path:
        try:
            with open(hhc_path, "rb") as f:
                txt, _ = _decode_bytes(f.read(2 * 1024 * 1024))
            for obj_m in re.finditer(r"<object\b[^>]*>([\s\S]*?)</object>", txt, re.I):
                blk = obj_m.group(1)
                name_m = re.search(r'<param\s+name=["\']Name["\']\s+value=["\']([^"\']*)["\']', blk, re.I)
                loc_m = re.search(r'<param\s+name=["\']Local["\']\s+value=["\']([^"\']*)["\']', blk, re.I)
                if not name_m or not loc_m:
                    continue
                title = html_lib.unescape(name_m.group(1)).strip()
                loc = html_lib.unescape(loc_m.group(1)).strip().split("#", 1)[0].replace("\\", "/").lstrip("/")
                if not loc or loc in seen:
                    continue
                target = os.path.abspath(os.path.join(root_dir, loc))
                if target.startswith(os.path.abspath(root_dir) + os.sep) and os.path.isfile(target):
                    seen.add(loc)
                    items.append({"title": title or os.path.basename(loc), "path": loc})
                if len(items) >= 400:
                    break
        except Exception as e:
            log.debug("解析 CHM 目录失败，回退页面清单：%s", e)

    if not items:
        html_files.sort(key=lambda s: (0 if s.lower().startswith(("index", "default", "main", "cover")) else 1, s.lower()))
        for rel in html_files[:400]:
            items.append({"title": os.path.splitext(os.path.basename(rel))[0], "path": rel})
    return items


def _inline_chm_html(root_dir: str, rel_page: str) -> str:
    base_root = os.path.abspath(root_dir)
    target = os.path.abspath(os.path.join(base_root, rel_page))
    if not target.startswith(base_root + os.sep) or not os.path.isfile(target):
        raise PreviewExtraError(404, f"CHM 中未找到页面：{rel_page}")
    with open(target, "rb") as f:
        raw = f.read(1024 * 1024)
    text, _ = _decode_bytes(raw)
    # 去掉旧 charset 声明，统一 UTF-8，避免中文乱码
    text = re.sub(r"<meta[^>]+charset[^>]*>", "", text, flags=re.I)
    page_dir = os.path.dirname(target)

    # 内联相对路径图片（最多 24 张，每张 <= 512KB）
    inlined = [0]

    def _repl_img(m):
        if inlined[0] >= 24:
            return m.group(0)
        prefix, src, suffix = m.group(1), m.group(2).strip(), m.group(3)
        if not src or src.startswith(("data:", "http://", "https://", "//")):
            return m.group(0)
        clean_src = src.split("?", 1)[0].split("#", 1)[0]
        img_p = os.path.abspath(os.path.join(page_dir, clean_src))
        if not img_p.startswith(base_root + os.sep) or not os.path.isfile(img_p):
            return m.group(0)
        ext = os.path.splitext(img_p)[1].lower()
        mime = _INLINE_IMG_MIMES.get(ext)
        if not mime or os.path.getsize(img_p) > 512 * 1024:
            return m.group(0)
        try:
            with open(img_p, "rb") as imf:
                b64 = base64.b64encode(imf.read()).decode("ascii")
            inlined[0] += 1
            return f"{prefix}data:{mime};base64,{b64}{suffix}"
        except OSError:
            return m.group(0)

    text = re.sub(r'(<img\b[^>]*?\bsrc=["\'])([^"\']+)(["\'])', _repl_img, text, flags=re.I)
    style = (
        '<meta charset="utf-8"><style>'
        'body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif;'
        'line-height:1.7;padding:18px 24px;color:#1e293b;background:#fff;max-width:960px;margin:0 auto;}'
        'img{max-width:100%;height:auto;}table{border-collapse:collapse;max-width:100%;}'
        'td,th{border:1px solid #e2e8f0;padding:6px 10px;}pre,code{background:#f1f5f9;border-radius:4px;}'
        '</style>'
    )
    if re.search(r"<head\b[^>]*>", text, re.I):
        text = re.sub(r"(<head\b[^>]*>)", r"\1" + style, text, count=1, flags=re.I)
    else:
        text = style + text
    return text[:600000]


def read_chm_preview(full: str, page: str = "") -> dict:
    """解析 Windows .chm 帮助文档：返回章节目录与选中页的沙箱安全 HTML。"""
    root_dir = _decompile_chm(full)
    pages = _parse_chm_toc(root_dir)
    if not pages:
        raise PreviewExtraError(400, "该 CHM 文档中没有可预览的 HTML 章节")
    valid_paths = {p["path"] for p in pages}
    req = str(page or "").replace("\\", "/").lstrip("/")
    active = req if req in valid_paths else pages[0]["path"]
    html_content = _inline_chm_html(root_dir, active)
    return {
        "pages": pages,
        "page_total": len(pages),
        "active_page": active,
        "html": html_content,
    }


def _safe_stage_basename(entry_path: str) -> str:
    base = os.path.basename(entry_path.replace("\\", "/").rstrip("/"))
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", base).strip(" .")
    if not cleaned:
        return "entry.bin"
    stem, ext = os.path.splitext(cleaned)
    return (stem[:120] or "entry") + ext[:24]


def _copy_bounded(src_stream, dst_path: str, limit: int) -> int:
    written = 0
    with open(dst_path, "wb") as out:
        while True:
            buf = src_stream.read(262144)
            if not buf:
                break
            written += len(buf)
            if written > limit:
                raise PreviewExtraError(
                    400, f"包内文件超过 {limit // (1024 * 1024)}MB 在线预览上限，请先解压查看")
            out.write(buf)
    return written


def stage_archive_entry(full: str, entry_name: str) -> str:
    """将压缩包内单个文件流式暂存到受控临时目录（带解压炸弹上限与 LRU 自动清理），
    返回可直接交给通用 FmPreview 各渲染插件读取的本地文件路径。"""
    target = str(entry_name or "").replace("\\", "/").lstrip("/")
    if not target or target.endswith("/") or ".." in target.split("/"):
        raise PreviewExtraError(400, "无效的压缩包条目路径")

    st = os.stat(full)
    ckey = (os.path.abspath(full), st.st_mtime_ns, st.st_size, target)
    with _STAGE_LOCK:
        hit = _STAGE_CACHE.get(ckey)
        if hit is not None and os.path.isfile(hit[0]):
            _STAGE_CACHE.move_to_end(ckey)
            return hit[0]

    lower = full.lower()
    holder = tempfile.mkdtemp(prefix="vigil-arcstage-")
    staged = os.path.join(holder, _safe_stage_basename(target))
    written = 0
    try:
        if zipfile.is_zipfile(full):
            with zipfile.ZipFile(full) as zf:
                try:
                    info = zf.getinfo(target)
                except KeyError:
                    info = next(
                        (i for i in zf.infolist()
                         if decode_zip_name(i).replace("\\", "/").lstrip("/") == target),
                        None,
                    )
                    if info is None:
                        raise PreviewExtraError(404, f"压缩包中未找到：{target}")
                if info.is_dir():
                    raise PreviewExtraError(400, "该条目是文件夹")
                if info.file_size > ARCHIVE_STAGE_MAX_BYTES:
                    raise PreviewExtraError(
                        400, f"包内文件超过 {ARCHIVE_STAGE_MAX_BYTES // (1024 * 1024)}MB 在线预览上限，请先解压查看")
                try:
                    with zf.open(info, "r") as stream:
                        written = _copy_bounded(stream, staged, ARCHIVE_STAGE_MAX_BYTES)
                except RuntimeError as e:
                    raise PreviewExtraError(400, f"该条目已加密或无法读取：{e}") from e
        elif lower.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz", ".tbz2", ".tar.xz", ".txz")):
            with tarfile.open(full, "r:*") as tf:
                member = None
                for m in tf:
                    norm = m.name.replace("\\", "/").lstrip("./")
                    if norm == target.lstrip("./") or m.name == target:
                        member = m
                        break
                if member is None or member.isdir():
                    raise PreviewExtraError(404, f"压缩包中未找到文件：{target}")
                if member.issym() or member.islnk() or not member.isfile():
                    raise PreviewExtraError(400, "该条目不是常规文件，暂不支持预览")
                if member.size > ARCHIVE_STAGE_MAX_BYTES:
                    raise PreviewExtraError(
                        400, f"包内文件超过 {ARCHIVE_STAGE_MAX_BYTES // (1024 * 1024)}MB 在线预览上限，请先解压查看")
                stream = tf.extractfile(member)
                if stream is None:
                    raise PreviewExtraError(400, "该条目不支持直接读取")
                with stream:
                    written = _copy_bounded(stream, staged, ARCHIVE_STAGE_MAX_BYTES)
        elif lower.endswith(".7z"):
            try:
                import py7zr
            except ImportError as e:
                raise PreviewExtraError(400, "7z 预览需要安装 py7zr") from e
            with py7zr.SevenZipFile(full, mode="r") as zf:
                info = next(
                    (i for i in zf.list()
                     if i.filename.replace("\\", "/").lstrip("/") == target and not i.is_directory),
                    None,
                )
                if info is None:
                    raise PreviewExtraError(404, f"7z 中未找到：{target}")
                if info.uncompressed > ARCHIVE_STAGE_MAX_BYTES:
                    raise PreviewExtraError(
                        400, f"包内文件超过 {ARCHIVE_STAGE_MAX_BYTES // (1024 * 1024)}MB 在线预览上限，请先解压查看")
                res = zf.read([info.filename])
                bio = res.get(info.filename)
                if bio is None:
                    raise PreviewExtraError(400, "未能读取 7z 条目内容")
                written = _copy_bounded(bio, staged, ARCHIVE_STAGE_MAX_BYTES)
        elif lower.endswith(".rar"):
            kind, exe = _find_rar_cli()
            if kind != "7z" or not exe:
                raise PreviewExtraError(400, "RAR 包内预览需要本机安装 7-Zip")
            proc = subprocess.Popen(
                [exe, "e", "-so", "-p-", "--", full, target],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=_NO_WINDOW,
            )
            try:
                assert proc.stdout is not None
                written = _copy_bounded(proc.stdout, staged, ARCHIVE_STAGE_MAX_BYTES)
                _, err_b = proc.communicate(timeout=10)
            except Exception:
                proc.kill()
                proc.wait()
                raise
            if proc.returncode != 0:
                err_s = _decode_bytes(err_b)[0].strip()[:180]
                raise PreviewExtraError(400, f"读取 RAR 条目失败：{err_s or '可能已加密或损坏'}")
        else:
            raise PreviewExtraError(400, "当前压缩格式暂不支持在线打开内部文件")
    except PreviewExtraError:
        shutil.rmtree(holder, ignore_errors=True)
        raise
    except Exception as e:
        shutil.rmtree(holder, ignore_errors=True)
        raise PreviewExtraError(400, f"提取压缩包条目失败：{e}") from e

    with _STAGE_LOCK:
        _STAGE_CACHE[ckey] = (staged, holder, written)
        _STAGE_CACHE.move_to_end(ckey)
        total_b = sum(item[2] for item in _STAGE_CACHE.values())
        while len(_STAGE_CACHE) > _STAGE_MAX_ITEMS or total_b > _STAGE_MAX_TOTAL_BYTES:
            _, (_, old_dir, old_sz) = _STAGE_CACHE.popitem(last=False)
            total_b -= old_sz
            shutil.rmtree(old_dir, ignore_errors=True)
    return staged


def read_archive_entry(full: str, entry_name: str, page: str = "") -> dict:
    """读取压缩包内单个成员（不落盘），支持文本/代码/图片/CHM/Hex 预览。"""
    target = str(entry_name or "").replace("\\", "/").lstrip("/")
    if not target or target.endswith("/") or ".." in target.split("/"):
        raise PreviewExtraError(400, "无效的压缩包条目路径")

    lower = full.lower()
    ext = os.path.splitext(target)[1].lower()
    want_img = ext in _INLINE_IMG_MIMES
    want_chm = ext == ".chm"
    limit = CHM_MAX_BYTES if want_chm else (ARCHIVE_ENTRY_IMG_MAX if want_img else ARCHIVE_ENTRY_TEXT_MAX)

    raw = None
    total_size = 0
    if zipfile.is_zipfile(full):
        try:
            with zipfile.ZipFile(full) as zf:
                try:
                    info = zf.getinfo(target)
                except KeyError:
                    info = next(
                        (i for i in zf.infolist()
                         if decode_zip_name(i).replace("\\", "/").lstrip("/") == target),
                        None,
                    )
                    if info is None:
                        raise KeyError(target)
                if info.is_dir():
                    raise PreviewExtraError(400, "该条目是文件夹")
                total_size = info.file_size
                if want_chm and total_size > CHM_MAX_BYTES:
                    raise PreviewExtraError(400, f"包内 CHM 超过 {CHM_MAX_BYTES // (1024 * 1024)}MB，请先解压查看")
                with zf.open(info, "r") as stream:
                    raw = stream.read(limit + 1)
        except KeyError as e:
            raise PreviewExtraError(404, f"压缩包中未找到：{target}") from e
        except RuntimeError as e:
            raise PreviewExtraError(400, f"该条目已加密或无法读取：{e}") from e
        except (zipfile.BadZipFile, OSError) as e:
            raise PreviewExtraError(400, f"读取压缩包失败：{e}") from e
    elif lower.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz", ".tbz2", ".tar.xz", ".txz")):
        try:
            with tarfile.open(full, "r:*") as tf:
                member = None
                for m in tf:
                    if m.name.lstrip("./") == target.lstrip("./") or m.name == target:
                        member = m
                        break
                if member is None or member.isdir():
                    raise PreviewExtraError(404, f"压缩包中未找到文件：{target}")
                total_size = member.size
                extracted = tf.extractfile(member)
                if extracted is None:
                    raise PreviewExtraError(400, "该条目不支持直接读取")
                raw = extracted.read(limit + 1)
        except PreviewExtraError:
            raise
        except Exception as e:
            raise PreviewExtraError(400, f"读取 TAR 条目失败：{e}") from e
    elif lower.endswith(".7z"):
        try:
            import py7zr
        except ImportError as e:
            raise PreviewExtraError(400, "7z 预览需要安装 py7zr") from e
        try:
            with py7zr.SevenZipFile(full, mode="r") as zf:
                info = next((i for i in zf.list() if i.filename == target and not i.is_directory), None)
                if info is None:
                    raise PreviewExtraError(404, f"7z 中未找到：{target}")
                if info.uncompressed > limit:
                    raise PreviewExtraError(400, f"该条目超过 {limit // 1024}KB 在线预览上限，请先解压查看")
                total_size = info.uncompressed
                res = zf.read([target])
                bio = res.get(target)
                raw = bio.read(limit + 1) if bio is not None else b""
        except PreviewExtraError:
            raise
        except Exception as e:
            raise PreviewExtraError(400, f"读取 7z 条目失败：{e}") from e
    else:
        raise PreviewExtraError(400, "当前压缩格式暂不支持在线打开内部文件")

    if raw is None:
        raise PreviewExtraError(400, "未能读取条目内容")
    truncated = len(raw) > limit
    raw = raw[:limit]

    if want_chm and not truncated:
        # 缓存包内提取出的临时 .chm，直接复用 CHM 章节阅读器
        st = os.stat(full)
        ckey = (os.path.abspath(full), st.st_mtime_ns, st.st_size, target)
        with _CHM_LOCK:
            hit = _CHM_CACHE.get(ckey)
            tmp_chm = hit[0] if (hit and os.path.isfile(hit[0])) else ""
        if not tmp_chm:
            holder = tempfile.mkdtemp(prefix="vigil-chmzip-")
            tmp_chm = os.path.join(holder, "entry.chm")
            with open(tmp_chm, "wb") as tf_out:
                tf_out.write(raw)
            with _CHM_LOCK:
                _CHM_CACHE[ckey] = (tmp_chm, holder)
                _CHM_CACHE.move_to_end(ckey)
                while len(_CHM_CACHE) > _CHM_MAX_ITEMS:
                    _, (_, old_dir) = _CHM_CACHE.popitem(last=False)
                    shutil.rmtree(old_dir, ignore_errors=True)
        chm_data = read_chm_preview(tmp_chm, page=page)
        return {
            "kind": "chm",
            "name": os.path.basename(target),
            "entry": target,
            "size": total_size or len(raw),
            **chm_data,
        }

    if want_img and not truncated:
        mime = _INLINE_IMG_MIMES[ext]
        b64 = base64.b64encode(raw).decode("ascii")
        out = {
            "kind": "image",
            "name": os.path.basename(target),
            "entry": target,
            "mime": mime,
            "size": total_size or len(raw),
            "data_url": f"data:{mime};base64,{b64}",
        }
        if ext == ".svg":
            out["text"] = _decode_bytes(raw)[0]
        return out

    # 检查是否为二进制
    is_bin = bool(raw and not raw.startswith((b"\xff\xfe", b"\xfe\xff")) and b"\x00" in raw[:4096])
    if is_bin:
        return {
            "kind": "binary",
            "name": os.path.basename(target),
            "entry": target,
            "size": total_size or len(raw),
            "magic": _detect_magic(raw[:64]),
            "lines": _format_hex_lines(raw[:4096], 0),
        }
    text, encoding = _decode_bytes(raw)
    return {
        "kind": "text",
        "name": os.path.basename(target),
        "entry": target,
        "size": total_size or len(raw),
        "encoding": encoding,
        "truncated": truncated,
        "text": text,
    }


# ---------- 9. 图像 EXIF 与相机 RAW 内嵌预览 ----------

_HEIF_READY = False
_HEIF_LOCK = threading.Lock()

RAW_IMAGE_EXTS = frozenset((".cr2", ".nef", ".arw", ".dng", ".orf", ".rw2", ".pef", ".raf"))
HEIF_IMAGE_EXTS = frozenset((".heic", ".heif"))


def ensure_heif_registered() -> bool:
    """按需注册 pillow-heif（线程安全、幂等，缺包静默返回 False）。"""
    global _HEIF_READY
    if _HEIF_READY:
        return True
    with _HEIF_LOCK:
        if _HEIF_READY:
            return True
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
            _HEIF_READY = True
            return True
        except ImportError:
            return False
        except Exception as e:
            log.warning("注册 pillow-heif 失败：%s", e)
            return False


def extract_raw_jpeg_bytes(full: str) -> bytes:
    """从单反/微单 RAW 文件（CR2/NEF/ARW/DNG 等）提取最大内嵌 JPEG 预览图。"""
    max_scan = 48 * 1024 * 1024
    with open(full, "rb") as f:
        data = f.read(max_scan)
    best = b""
    pos = 0
    found = 0
    while found < 12:
        start = data.find(b"\xff\xd8\xff", pos)
        if start < 0:
            break
        # 找对应的 EOI，内嵌预览图一般 20KB ~ 8MB
        search_end = min(len(data), start + 12 * 1024 * 1024)
        end = data.find(b"\xff\xd9", start + 1024, search_end)
        if end < 0:
            pos = start + 3
            continue
        cand = data[start:end + 2]
        if len(cand) > len(best) and len(cand) >= 8192:
            best = cand
        pos = end + 2
        found += 1
    if not best:
        raise ValueError("未在 RAW 文件中找到内嵌 JPEG 预览图")
    return best


def _ratio_val(v):
    if v is None:
        return None
    try:
        return float(v)
    except Exception:
        if isinstance(v, tuple) and len(v) == 2 and v[1]:
            return float(v[0]) / float(v[1])
    return None


def read_image_meta(full: str) -> dict:
    """读取图片尺寸、色彩模式与精选 EXIF 拍摄信息（不加载全量像素）。"""
    ext = os.path.splitext(full)[1].lower()
    if ext == ".svg":
        return {"width": None, "height": None, "format": "SVG", "mode": "Vector", "exif": {}}
    if ext in HEIF_IMAGE_EXTS:
        ensure_heif_registered()
    from PIL import Image, ExifTags
    try:
        if ext in RAW_IMAGE_EXTS:
            # 尝试用 Pillow 直接读 TIFF/EXIF 头，否则从内嵌 JPEG 读
            try:
                im = Image.open(full)
            except Exception:
                im = Image.open(io.BytesIO(extract_raw_jpeg_bytes(full)))
        else:
            im = Image.open(full)
    except Exception as e:
        raise PreviewExtraError(400, f"读取图片元信息失败：{e}") from e

    with im:
        exif_out = {}
        try:
            exif = im.getexif()
            if exif:
                tag_map = {ExifTags.TAGS.get(k, k): v for k, v in exif.items()}
                # 读取 Exif 子 IFD（光圈/快门/ISO/焦距都在 0x8769）
                try:
                    sub = exif.get_ifd(0x8769)
                    if isinstance(sub, dict):
                        for k, v in sub.items():
                            tag_map[ExifTags.TAGS.get(k, k)] = v
                except Exception as exc:
                    log.debug("读取 Exif 子 IFD 跳过：%s", exc)
                make = str(tag_map.get("Make") or "").strip().strip("\x00")
                model = str(tag_map.get("Model") or "").strip().strip("\x00")
                if model:
                    exif_out["camera"] = model if (not make or make.lower() in model.lower()) else f"{make} {model}"
                lens = str(tag_map.get("LensModel") or "").strip().strip("\x00")
                if lens:
                    exif_out["lens"] = lens
                fl = _ratio_val(tag_map.get("FocalLength"))
                if fl:
                    exif_out["focal"] = f"{fl:.0f}mm" if abs(fl - round(fl)) < 0.05 else f"{fl:.1f}mm"
                fn = _ratio_val(tag_map.get("FNumber"))
                if fn:
                    exif_out["aperture"] = f"f/{fn:.1f}".rstrip("0").rstrip(".")
                exp = _ratio_val(tag_map.get("ExposureTime"))
                if exp and exp > 0:
                    exif_out["shutter"] = f"1/{round(1 / exp)}s" if exp < 0.5 else f"{exp:.2g}s"
                iso = tag_map.get("ISOSpeedRatings") or tag_map.get("PhotographicSensitivity")
                if isinstance(iso, (list, tuple)) and iso:
                    iso = iso[0]
                if iso:
                    exif_out["iso"] = f"ISO {iso}"
                dt = str(tag_map.get("DateTimeOriginal") or tag_map.get("DateTime") or "").strip().strip("\x00")
                if dt:
                    exif_out["taken_at"] = dt
                sw = str(tag_map.get("Software") or "").strip().strip("\x00")
                if sw:
                    exif_out["software"] = sw[:60]
                try:
                    gps = exif.get_ifd(0x8825)
                    if gps:
                        exif_out["has_gps"] = True
                except Exception as exc:
                    log.debug("读取 Exif 子 IFD 跳过：%s", exc)
        except Exception as e:
            log.debug("读取 EXIF 跳过：%s", e)

        return {
            "width": int(im.width),
            "height": int(im.height),
            "format": str(im.format or ext.lstrip(".").upper()),
            "mode": str(im.mode or ""),
            "exif": exif_out,
        }


# ---------- 10. FFmpeg 音视频探测与多帧缩略图网格 ----------

def _get_ffmpeg() -> str:
    try:
        from .video_tools import find_ffmpeg
        return find_ffmpeg() or ""
    except Exception:
        return shutil.which("ffmpeg") or ""


def read_media_probe(full: str) -> dict:
    """用项目内置 FFmpeg 解析任意音视频文件的时长、编码、分辨率、帧率与音轨。"""
    ff = _get_ffmpeg()
    if not ff:
        raise PreviewExtraError(400, "未检测到 FFmpeg，请前往「视频处理」页一键安装")
    try:
        proc = subprocess.run(
            [ff, "-hide_banner", "-i", full],
            capture_output=True, timeout=8, creationflags=_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as e:
        raise PreviewExtraError(400, "媒体信息探测超时") from e
    except OSError as e:
        raise PreviewExtraError(400, f"调用 FFmpeg 失败：{e}") from e

    stderr = _decode_bytes(proc.stderr)[0]
    dur_sec = 0.0
    dur_str = ""
    m_dur = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
    if m_dur:
        h, mi, s = int(m_dur.group(1)), int(m_dur.group(2)), float(m_dur.group(3))
        dur_sec = h * 3600 + mi * 60 + s
        dur_str = f"{h:02d}:{mi:02d}:{int(s):02d}" if h else f"{mi:02d}:{int(s):02d}"
    m_br = re.search(r"bitrate:\s*(\d+\s*\w+/s)", stderr)
    bitrate = m_br.group(1) if m_br else ""

    video_streams, audio_streams, sub_streams = [], [], []
    for line in stderr.splitlines():
        s = line.strip()
        if "Stream #" not in s:
            continue
        if "Video:" in s:
            part = s.split("Video:", 1)[1].strip()
            codec = part.split(",")[0].strip().split()[0]
            res_m = re.search(r"(\d{2,5})x(\d{2,5})", part)
            fps_m = re.search(r"(\d+(?:\.\d+)?)\s*fps", part)
            video_streams.append({
                "codec": codec,
                "resolution": f"{res_m.group(1)}×{res_m.group(2)}" if res_m else "",
                "fps": f"{fps_m.group(1)} fps" if fps_m else "",
                "raw": part[:120],
            })
        elif "Audio:" in s:
            part = s.split("Audio:", 1)[1].strip()
            codec = part.split(",")[0].strip().split()[0]
            hz_m = re.search(r"(\d+)\s*Hz", part)
            audio_streams.append({
                "codec": codec,
                "sample_rate": f"{hz_m.group(1)} Hz" if hz_m else "",
                "raw": part[:120],
            })
        elif "Subtitle:" in s:
            part = s.split("Subtitle:", 1)[1].strip()
            sub_streams.append(part.split(",")[0].strip()[:40])

    return {
        "duration_sec": round(dur_sec, 2),
        "duration": dur_str or "—",
        "bitrate": bitrate or "—",
        "video": video_streams,
        "audio": audio_streams,
        "subtitles": sub_streams,
        "has_video": bool(video_streams),
        "size": os.path.getsize(full),
    }


def render_media_sheet(full: str) -> bytes:
    """为浏览器无法直接播放的视频生成 3×2 关键帧缩略图拼图（JPEG，带内存缓存）。"""
    st = os.stat(full)
    key = (os.path.abspath(full), st.st_mtime_ns, st.st_size)
    with _MEDIA_SHEET_LOCK:
        hit = _MEDIA_SHEET_CACHE.get(key)
        if hit is not None:
            _MEDIA_SHEET_CACHE.move_to_end(key)
            return hit

    ff = _get_ffmpeg()
    if not ff:
        raise PreviewExtraError(400, "未检测到 FFmpeg")
    probe = read_media_probe(full)
    if not probe["has_video"]:
        raise PreviewExtraError(400, "该文件没有视频轨道")

    dur = max(float(probe["duration_sec"] or 0), 1.0)
    cols, rows = 3, 2
    count = cols * rows
    times = [dur * (i + 0.5) / count for i in range(count)] if dur > 2.0 else [0.0]

    from PIL import Image
    frames = []
    with tempfile.TemporaryDirectory(prefix="vigil-sheet-") as td:
        for idx, ts in enumerate(times):
            out_jpg = os.path.join(td, f"f{idx}.jpg")
            cmd = [ff, "-hide_banner", "-loglevel", "error", "-y"]
            if ts > 0.1:
                cmd += ["-ss", f"{ts:.2f}"]
            cmd += ["-i", full, "-frames:v", "1", "-vf", "scale=480:-2", "-q:v", "4", out_jpg]
            try:
                subprocess.run(cmd, capture_output=True, timeout=6, creationflags=_NO_WINDOW)
                if os.path.isfile(out_jpg) and os.path.getsize(out_jpg) > 0:
                    with Image.open(out_jpg) as im:
                        frames.append(im.convert("RGB"))
            except Exception as e:
                log.debug("视频抽帧失败（t=%.2fs）：%s", ts, e)
        if not frames:
            raise PreviewExtraError(400, "视频抽帧失败，请使用默认播放器查看")
        fw, fh = frames[0].size
        pad = 8
        use_cols = min(cols, len(frames))
        use_rows = math.ceil(len(frames) / use_cols)
        canvas = Image.new("RGB", (use_cols * fw + (use_cols + 1) * pad,
                                   use_rows * fh + (use_rows + 1) * pad), (18, 22, 28))
        for idx, im in enumerate(frames):
            r, c = divmod(idx, use_cols)
            if im.size != (fw, fh):
                im = im.resize((fw, fh))
            canvas.paste(im, (pad + c * (fw + pad), pad + r * (fh + pad)))
        buf = io.BytesIO()
        canvas.save(buf, "JPEG", quality=86)
        data = buf.getvalue()

    with _MEDIA_SHEET_LOCK:
        _MEDIA_SHEET_CACHE[key] = data
        _MEDIA_SHEET_CACHE.move_to_end(key)
        while len(_MEDIA_SHEET_CACHE) > _MEDIA_SHEET_MAX_ITEMS:
            _MEDIA_SHEET_CACHE.popitem(last=False)
    return data


# ---------- 11. 文件夹快速概览 ----------

def read_dir_summary(full: str, kind_of_fn) -> dict:
    """快速非递归扫描文件夹（最多 1000 项），用于空格预览文件夹时展示概览卡。"""
    if not os.path.isdir(full):
        raise PreviewExtraError(400, "路径不是文件夹")
    file_count = 0
    dir_count = 0
    total_size = 0
    truncated = False
    cat_counts: dict = {}
    items = []
    try:
        with os.scandir(full) as it:
            for idx, entry in enumerate(it):
                if idx >= 1000:
                    truncated = True
                    break
                try:
                    is_dir = entry.is_dir(follow_symlinks=False)
                    st = entry.stat(follow_symlinks=False)
                    sz = 0 if is_dir else int(st.st_size)
                    mtime = int(st.st_mtime * 1000)
                except OSError:
                    is_dir, sz, mtime = False, 0, 0
                if is_dir:
                    dir_count += 1
                    cat = "dir"
                    ext = ""
                else:
                    file_count += 1
                    total_size += sz
                    ext = os.path.splitext(entry.name)[1].lower()
                    cat = kind_of_fn(entry.name)
                c = cat_counts.get(cat)
                if c is None:
                    c = {"kind": cat, "count": 0, "size": 0}
                    cat_counts[cat] = c
                c["count"] += 1
                c["size"] += sz
                if len(items) < 200:
                    items.append({
                        "name": entry.name,
                        "is_dir": is_dir,
                        "size": None if is_dir else sz,
                        "mtime": mtime,
                        "ext": ext,
                        "kind": cat,
                    })
    except PermissionError as e:
        raise PreviewExtraError(403, f"没有权限读取文件夹：{full}") from e
    except OSError as e:
        raise PreviewExtraError(400, f"读取文件夹失败：{e}") from e

    items.sort(key=lambda x: (0 if x["is_dir"] else 1, -(x["size"] or 0), x["name"].casefold()))
    categories = sorted(cat_counts.values(), key=lambda x: (-x["count"], -x["size"]))
    return {
        "path": full,
        "name": os.path.basename(full.rstrip("\\/")) or full,
        "file_count": file_count,
        "dir_count": dir_count,
        "total_size": total_size,
        "truncated": truncated,
        "categories": categories[:8],
        "items": items[:36],
    }


# ---------- 12. 二进制 Hex 查看器与 PE 可执行文件检测 ----------

_MAGIC_SIGS = (
    (b"MZ", "Windows PE 可执行文件 / DLL"),
    (b"\x7fELF", "Linux ELF 可执行文件 / 共享库"),
    (b"\xcf\xfa\xed\xfe", "macOS Mach-O (64-bit)"),
    (b"\xca\xfe\xba\xbe", "Java Class / Mach-O Universal"),
    (b"SQLite format 3\x00", "SQLite 3 数据库"),
    (b"PAR1", "Apache Parquet 列式数据"),
    (b"PK\x03\x04", "ZIP / OOXML / JAR / APK 容器"),
    (b"Rar!\x1a\x07", "RAR 压缩包"),
    (b"7z\xbc\xaf\x27\x1c", "7-Zip 压缩包"),
    (b"%PDF-", "PDF 文档"),
    (b"ITSF", "Microsoft CHM 帮助文档"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "Microsoft OLE2 复合文档"),
    (b"\x00\x61\x73\x6d", "WebAssembly (WASM) 模块"),
    (b"glTF", "glTF Binary (GLB) 3D 模型"),
    (b"wOF2", "WOFF2 字体"),
    (b"wOFF", "WOFF 字体"),
    (b"OTTO", "OpenType (OTF) 字体"),
    (b"\x00\x01\x00\x00", "TrueType (TTF) 字体 / ICO"),
)

_PE_MACHINES = {
    0x014c: "x86 (32-bit)",
    0x8664: "x64 (AMD64)",
    0xaa64: "ARM64",
    0x01c4: "ARMv7",
}
_PE_SUBSYSTEMS = {
    1: "原生驱动 (Native)",
    2: "Windows 图形界面 (GUI)",
    3: "Windows 控制台 (CUI)",
    10: "EFI 应用",
}


def _detect_magic(head: bytes) -> str:
    for sig, desc in _MAGIC_SIGS:
        if head.startswith(sig):
            return desc
    return "未知二进制格式"


def _inspect_pe(full: str, head: bytes):
    """用标准库 struct 安全解析 Windows PE 头（架构、子系统、编译时间、节表）。"""
    if len(head) < 64 or not head.startswith(b"MZ"):
        return None
    try:
        pe_off = struct.unpack_from("<I", head, 0x3C)[0]
        if pe_off <= 0 or pe_off > 4 * 1024 * 1024:
            return None
        with open(full, "rb") as f:
            f.seek(pe_off)
            pe_buf = f.read(512)
        if len(pe_buf) < 24 or pe_buf[:4] != b"PE\x00\x00":
            return None
        machine, num_sec, ts, _, _, opt_size, chars = struct.unpack_from("<HHIIIHH", pe_buf, 4)
        is_dll = bool(chars & 0x2000)
        opt_off = 24
        pe_type = "PE"
        subsystem = ""
        if opt_size >= 70 and len(pe_buf) >= opt_off + 70:
            magic = struct.unpack_from("<H", pe_buf, opt_off)[0]
            pe_type = "PE32+ (64-bit)" if magic == 0x20b else ("PE32 (32-bit)" if magic == 0x10b else "PE")
            sub_id = struct.unpack_from("<H", pe_buf, opt_off + 68)[0]
            subsystem = _PE_SUBSYSTEMS.get(sub_id, f"Subsystem {sub_id}")
        sections = []
        sec_off = pe_off + 24 + opt_size
        with open(full, "rb") as f:
            f.seek(sec_off)
            sec_raw = f.read(min(num_sec, 24) * 40)
        for i in range(len(sec_raw) // 40):
            sname = sec_raw[i * 40:i * 40 + 8].split(b"\x00", 1)[0].decode("ascii", "ignore")
            vsize = struct.unpack_from("<I", sec_raw, i * 40 + 8)[0]
            if sname:
                sections.append({"name": sname, "size": vsize})
        built_at = ""
        if 946684800 <= ts <= 2524608000:   # 2000 ~ 2050 年合理时间戳
            built_at = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        return {
            "kind": "DLL 动态库" if is_dll else "EXE 可执行程序",
            "arch": _PE_MACHINES.get(machine, f"0x{machine:04X}"),
            "format": pe_type,
            "subsystem": subsystem,
            "built_at": built_at,
            "sections": sections,
        }
    except Exception:
        return None


def _format_hex_lines(raw: bytes, base_offset: int) -> list:
    lines = []
    for i in range(0, len(raw), 16):
        chunk = raw[i:i + 16]
        hex_left = " ".join(f"{b:02X}" for b in chunk[:8])
        hex_right = " ".join(f"{b:02X}" for b in chunk[8:])
        hex_str = f"{hex_left:<23}  {hex_right:<23}".rstrip()
        asc = "".join(chr(b) if 0x20 <= b <= 0x7E else "." for b in chunk)
        lines.append({
            "addr": f"{base_offset + i:08X}",
            "hex": hex_str,
            "ascii": asc,
        })
    return lines


def read_binary_preview(full: str, offset: int = 0) -> dict:
    """读取任意二进制文件的分页 Hex 视图 + 魔数签名 + Windows PE 元信息。"""
    size = os.path.getsize(full)
    off = max(0, (int(offset or 0) // 16) * 16)
    if size > 0 and off >= size:
        off = max(0, ((size - 1) // HEX_WINDOW_BYTES) * HEX_WINDOW_BYTES)
    try:
        with open(full, "rb") as f:
            head = f.read(64)
            f.seek(off)
            chunk = f.read(HEX_WINDOW_BYTES)
    except OSError as e:
        raise PreviewExtraError(400, f"读取文件失败：{e}") from e
    return {
        "size": size,
        "offset": off,
        "window_bytes": HEX_WINDOW_BYTES,
        "magic": _detect_magic(head) if head else "空文件",
        "pe": _inspect_pe(full, head),
        "lines": _format_hex_lines(chunk, off),
    }
