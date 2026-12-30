"""全局 AI 对话附件与文件解析器（敏感名拦截、Office/PDF 文本提取、图片 OCR 与多模态组装）。"""
from __future__ import annotations

import io
import logging
import os
import re
import xml.etree.ElementTree as ET
import zipfile

log = logging.getLogger("vigil.history_qa")

_PLAIN_TEXT_EXTS = {
    ".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".ini", ".conf", ".cfg",
    ".log", ".sql", ".csv", ".xml", ".html", ".htm", ".css",
    ".py", ".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java", ".sh", ".bat", ".ps1",
}
_RICH_DOC_EXTS = {".docx", ".pptx", ".xlsx", ".pdf"}
_BLOCKED_FILE_PATTERNS = (
    re.compile(r"(?i)(?:^|[\\/])\.env(?:\.|$)"),
    re.compile(r"(?i)\.(?:pem|key|p12|pfx|jks|kdbx)$"),
    re.compile(r"(?i)(?:^|[\\/])id_(?:rsa|ed25519|ecdsa)"),
)


def _hqa():
    from . import history_qa
    return history_qa


def _is_sensitive_filename(path: str) -> bool:
    s = str(path or "")
    return any(p.search(s) for p in _BLOCKED_FILE_PATTERNS)


def _extract_docx_bytes(raw: bytes, max_chars: int) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        lines: list[str] = []
        total = 0
        for para in root.iter():
            if para.tag.endswith("}p") or para.tag == "p":
                txt = "".join(t.text for t in para.iter() if (t.tag.endswith("}t") or t.tag == "t") and t.text)
                txt = txt.strip()
                if txt:
                    lines.append(txt)
                    total += len(txt) + 1
                    if total >= max_chars:
                        break
        return "\n".join(lines)[:max_chars]
    except Exception as exc:  # noqa: BLE001
        log.debug("docx 文本抽取跳过：%s", exc)
        return ""


def _extract_pptx_bytes(raw: bytes, max_chars: int) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            slides = sorted(
                n for n in zf.namelist()
                if n.startswith("ppt/slides/slide") and n.endswith(".xml")
            )
            chunks: list[str] = []
            total = 0
            for idx, name in enumerate(slides[:40], start=1):
                root = ET.fromstring(zf.read(name))
                texts = [t.text.strip() for t in root.iter() if (t.tag.endswith("}t") or t.tag == "t") and t.text and t.text.strip()]
                if texts:
                    seg = f"[第 {idx} 页] " + " ".join(texts)
                    chunks.append(seg)
                    total += len(seg) + 1
                    if total >= max_chars:
                        break
        return "\n".join(chunks)[:max_chars]
    except Exception as exc:  # noqa: BLE001
        log.debug("pptx 文本抽取跳过：%s", exc)
        return ""


def _extract_xlsx_bytes(raw: bytes, max_chars: int) -> str:
    try:
        import openpyxl  # type: ignore
        wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        lines: list[str] = []
        total = 0
        try:
            for name in wb.sheetnames[:6]:
                ws = wb[name]
                lines.append(f"## 工作表：{name}")
                for ri, row in enumerate(ws.iter_rows(values_only=True)):
                    if ri >= 120:
                        break
                    cells = [str(c).strip() for c in row if c is not None and str(c).strip()]
                    if cells:
                        line = " | ".join(cells[:16])
                        lines.append(line)
                        total += len(line) + 1
                        if total >= max_chars:
                            break
                if total >= max_chars:
                    break
        finally:
            wb.close()
        return "\n".join(lines)[:max_chars]
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.debug("openpyxl 抽取失败，回退 sharedStrings：%s", exc)

    # 零依赖兜底：读取 sharedStrings.xml
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            if "xl/sharedStrings.xml" not in zf.namelist():
                return ""
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
        vals = [t.text.strip() for t in root.iter() if (t.tag.endswith("}t") or t.tag == "t") and t.text and t.text.strip()]
        return " | ".join(vals)[:max_chars]
    except Exception as exc:  # noqa: BLE001
        log.debug("xlsx 兜底抽取跳过：%s", exc)
        return ""


def _extract_pdf_bytes(raw: bytes, max_chars: int) -> str:
    try:
        import fitz  # type: ignore
        doc = fitz.open(stream=raw, filetype="pdf")
        chunks: list[str] = []
        total = 0
        try:
            for i in range(min(len(doc), 25)):
                txt = (doc[i].get_text("text") or "").strip()
                if txt:
                    chunks.append(txt)
                    total += len(txt) + 1
                    if total >= max_chars:
                        break
        finally:
            doc.close()
        return "\n".join(chunks)[:max_chars]
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.debug("PyMuPDF 抽取 PDF 失败：%s", exc)

    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(io.BytesIO(raw))
        chunks = []
        total = 0
        for page in reader.pages[:25]:
            txt = (page.extract_text() or "").strip()
            if txt:
                chunks.append(txt)
                total += len(txt) + 1
                if total >= max_chars:
                    break
        return "\n".join(chunks)[:max_chars]
    except Exception as exc:  # noqa: BLE001
        log.debug("pypdf 抽取 PDF 跳过：%s", exc)
        return ""


IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


def is_image_filename(filename: str) -> bool:
    ext = os.path.splitext(str(filename or ""))[1].lower()
    return ext in IMAGE_EXTS


def _sniff_image_bytes(raw: bytes) -> bool:
    if not raw or len(raw) < 12:
        return False
    return (
        raw.startswith(b"\x89PNG\r\n\x1a\n")
        or raw.startswith(b"\xff\xd8\xff")
        or raw.startswith(b"GIF87a")
        or raw.startswith(b"GIF89a")
        or raw.startswith(b"BM")
        or (raw[:4] == b"RIFF" and raw[8:12] == b"WEBP")
    )


def _extract_image_attachment(
    filename: str,
    raw: bytes,
    *,
    max_edge: int = 1600,
    max_ocr_chars: int = 4000,
) -> dict:
    """校验并适度压缩图片为轻量 data URL，同时尝试本机 OCR 抽取文字作为纯文本模型降级依据。"""
    import base64
    import io

    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise ValueError("当前环境缺少 Pillow，无法处理图片附件") from exc

    try:
        with Image.open(io.BytesIO(raw)) as im0:
            im = ImageOps.exif_transpose(im0)
            orig_w, orig_h = im.size
            if orig_w <= 0 or orig_h <= 0:
                raise ValueError("图片尺寸无效")
            if max(orig_w, orig_h) > max_edge:
                ratio = max_edge / float(max(orig_w, orig_h))
                new_size = (max(1, int(round(orig_w * ratio))), max(1, int(round(orig_h * ratio))))
                im = im.resize(new_size, Image.Resampling.LANCZOS)
            w, h = im.size

            # OCR 优先用无损 PNG 字节，保证终端小字识别率
            ocr_buf = io.BytesIO()
            im.convert("RGB").save(ocr_buf, format="PNG")
            ocr_png = ocr_buf.getvalue()

            # 发给视觉模型的 data URL：保留轻量压缩，控制体积在几百 KB 内
            out_buf = io.BytesIO()
            has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
            if has_alpha and len(ocr_png) <= 900 * 1024:
                im.convert("RGBA").save(out_buf, format="PNG", optimize=True)
                mime = "image/png"
            else:
                rgb = im.convert("RGB")
                rgb.save(out_buf, format="JPEG", quality=86, optimize=True)
                mime = "image/jpeg"
                if out_buf.tell() > 900 * 1024:
                    out_buf = io.BytesIO()
                    rgb.save(out_buf, format="JPEG", quality=72, optimize=True)
            data_url = f"data:{mime};base64,{base64.b64encode(out_buf.getvalue()).decode('ascii')}"
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"无法识别图片格式或文件已损坏：{exc}") from exc

    ocr_text = ""
    try:
        from .tools import ocr_tools
        res = ocr_tools.ocr_image(ocr_png)
        raw_ocr = str((res or {}).get("text") or "").strip()
        if raw_ocr:
            ocr_text = _hqa().redact_secrets(raw_ocr)[:max_ocr_chars].strip()
    except Exception as exc:  # noqa: BLE001 - 本机无 OCR 或识字失败时仍可走视觉模型
        log.debug("图片附件本机 OCR 跳过（%s）：%s", filename, exc)

    return {
        "kind": "image",
        "name": str(filename or "image.png")[:200],
        "mime": mime,
        "width": w,
        "height": h,
        "data_url": data_url,
        "ocr_text": ocr_text,
        "text": ocr_text,
        "chars": len(ocr_text),
    }


def extract_attachment_bytes(filename: str, raw: bytes, *, max_chars: int = 8000) -> dict:
    """统一解析 AI 对话附件：支持图片（压缩 data URL + OCR）与文本/代码/Office/PDF 文档。"""
    if is_image_filename(filename) or _sniff_image_bytes(raw):
        return _extract_image_attachment(filename, raw)
    text = extract_file_text_bytes(filename, raw, max_chars=max_chars)
    if not text:
        raise ValueError("未能从该文件提取到可读文本（不支持扫描图片 PDF 或未知二进制文件）")
    return {
        "kind": "file",
        "name": str(filename or "附件")[:200],
        "text": text,
        "chars": len(text),
    }


def build_multimodal_user_content(
    text_prompt: str,
    attachments: list[dict] | None,
    *,
    include_files: bool = True,
) -> str | list[dict]:
    """把文档与图片附件装配为纯文本或 OpenAI Vision 兼容的多模态 content。

    - 无图片附件：返回纯 str，与传统模型 100% 一致；
    - 含图片附件：返回 [{"type": "text", ...}, {"type": "image_url", ...}]，
      并把本机 OCR 结果作为辅助参考写入文本块（纯文本模型降级时也能读懂截图内容）。
    """
    extra_sections: list[str] = []
    image_parts: list[dict] = []

    for att in (attachments or [])[:4]:
        if not isinstance(att, dict):
            continue
        name = str(att.get("name") or "附件")[:120]
        kind = str(att.get("kind") or "").strip().lower()
        data_url = str(att.get("data_url") or "").strip()
        is_img = kind == "image" or data_url.startswith("data:image/")
        if is_img:
            ocr_text = _hqa().redact_secrets(str(att.get("ocr_text") or att.get("text") or ""))[:4000].strip()
            w = int(att.get("width") or 0)
            h = int(att.get("height") or 0)
            dim = f"（{w}x{h}）" if w > 0 and h > 0 else ""
            if ocr_text:
                extra_sections.append(
                    f"【用户附带图片：{name}{dim}｜本机 OCR 识别参考（请结合图片原貌核实）】\n{ocr_text}"
                )
            else:
                extra_sections.append(f"【用户附带图片：{name}{dim}】")
            if data_url.startswith("data:image/") and len(data_url) <= 3 * 1024 * 1024:
                image_parts.append({"type": "image_url", "image_url": {"url": data_url}})
        elif include_files:
            atext = _hqa().redact_secrets(str(att.get("text") or ""))[:6000].strip()
            if atext:
                extra_sections.append(f"【用户附带文件：{name}】\n{atext}")

    combined = "\n\n".join(extra_sections + ([text_prompt] if text_prompt else []))
    if image_parts:
        return [{"type": "text", "text": combined}, *image_parts]
    return combined


def extract_file_text_bytes(filename: str, raw: bytes, *, max_chars: int = 12000) -> str:
    """从文本/代码/DOCX/PPTX/XLSX/PDF 字节流中安全抽取可读文本并脱敏。"""
    ext = os.path.splitext(str(filename or ""))[1].lower()
    if ext == ".docx":
        text = _extract_docx_bytes(raw, max_chars)
    elif ext == ".pptx":
        text = _extract_pptx_bytes(raw, max_chars)
    elif ext == ".xlsx":
        text = _extract_xlsx_bytes(raw, max_chars)
    elif ext == ".pdf":
        text = _extract_pdf_bytes(raw, max_chars)
    else:
        sample = raw[: max_chars * 3]
        text = ""
        for enc in ("utf-8", "gb18030", "utf-16"):
            try:
                text = sample.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if not text:
            text = sample.decode("utf-8", errors="ignore")
        text = text[:max_chars]
    return _hqa().redact_secrets(text).strip()


