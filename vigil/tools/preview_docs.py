"""文档 / 数据类文件预览解析器：SQLite / SSL 证书 / 邮件 / Notebook / 老版表格与文档 / DXF。"""
from __future__ import annotations

import base64
from datetime import datetime, timezone
import email
from email import policy as email_policy
import html as html_lib
import io
import json
import math
import os
import re
import sqlite3
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import quote

from .preview_common import (
    CERT_MAX_BYTES,
    DXF_MAX_BYTES,
    DXF_MAX_ENTITIES,
    EML_MAX_BYTES,
    IPYNB_MAX_BYTES,
    PreviewExtraError,
    SQLITE_MAX_TABLES,
    SQLITE_PREVIEW_COLS,
    SQLITE_PREVIEW_ROWS,
    XLS_MAX_BYTES,
    XLS_PREVIEW_COLS,
    XLS_PREVIEW_ROWS,
    XLS_PREVIEW_SHEETS,
    _decode_bytes,
    _fmt_cell,
    log,
)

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
                except Exception as exc:
                    log.debug("邮件属性 %s 读取失败，尝试备用编码（%s）", name, type(exc).__name__)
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
            except Exception as exc:
                log.debug("DXF 预览跳过无法解析的实体 %s（%s）", etype, type(exc).__name__)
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


