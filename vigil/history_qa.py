"""全站「全局 AI 对话」本地多源检索增强引擎（Local RAG）。

支持 12 类本机知识库源 + 按项目过滤（project_id）：
- 核心默认组：notes（笔记）/ devlog（开发日志）/ report（周期报告）/
  inbox（统一收件箱）/ todo（待办与子任务）/ git（Git 提交与随手记）
- 扩展按需组：github_favs（GitHub 收藏与 AI 解读）/ ssh_ops（SSH 命令片段、
  主机记忆、巡检历史与排障对话，绝不读取密码与私钥）/ clipboard（脱敏剪贴板文本）/
  monitors（站点监控与故障事件）/ memory（屏幕记忆 OCR，按天+窗口去重）/
  local_files（本机文档索引 file_index.db）

绝不读取密码库（password_entries）、SSH 凭据（password/key_passphrase）或系统密钥；
发往外部模型前对常见 API Key / Token / 私钥 / 密码赋值做强制脱敏。
"""
from __future__ import annotations

import datetime
import io
import json
import logging
import os
import re
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile

log = logging.getLogger("vigil.history_qa")

CORE_SCOPES = ("notes", "devlog", "report", "inbox", "todo", "git")
EXTRA_SCOPES = ("github_favs", "ssh_ops", "clipboard", "monitors", "memory", "local_files")
VALID_SCOPES = CORE_SCOPES + EXTRA_SCOPES

SCOPE_LABELS = {
    "notes": "笔记",
    "devlog": "开发日志",
    "report": "周期报告",
    "inbox": "收件箱",
    "todo": "待办",
    "git": "Git/随手记",
    "github_favs": "GitHub 收藏",
    "ssh_ops": "SSH 运维",
    "clipboard": "剪贴板",
    "monitors": "站点监控",
    "memory": "屏幕记忆",
    "local_files": "本机文档",
}

REPORT_KIND_LABELS = {
    "daily": "日报",
    "weekly": "周报",
    "monthly": "月报",
    "quarterly": "季报",
    "yearly": "年报",
}
INBOX_STATE_LABELS = {
    "pending": "待整理",
    "converted": "已转存",
    "archived": "已归档",
}
PRIORITY_LABELS = {0: "低优先", 1: "中优先", 2: "高优先"}

_STOP_PHRASES = (
    "请问", "帮我", "帮忙", "查一下", "找一下", "看一下", "搜一下", "总结一下",
    "是什么", "为什么", "怎么样", "怎么", "如何", "哪些", "哪里", "哪个", "什么",
    "有没有", "是不是", "能不能", "可以", "需要", "应该", "关于", "上次", "之前",
    "以前", "当时", "那个", "这个", "这些", "那些", "我的", "你的", "我们", "一下",
    "还是", "或者", "以及", "但是", "因为", "所以", "如果", "就是", "已经", "通过",
    "怎么解决的", "怎么处理的", "是怎么", "做的", "写的", "记过", "记录过", "提到过",
)

_RECENCY_HINTS = (
    "最近", "近期", "这周", "本周", "上周", "本月", "这个月", "今天", "昨天",
    "近两周", "近一周", "近一个月", "主要做了", "完成了哪些", "工作进展", "总结",
    "待办", "没做完", "未完成", "告警", "挂过", "故障",
)

_CLIP_SECRET_HINTS = (
    "password", "passwd", "secret", "token=", "bearer ", "-----begin ",
    "api_key", "apikey", "sk-", "ghp_", "akia", "authorization:",
)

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

_SYNONYM_RULES = (
    (("挂了", "崩溃", "宕机", "报错"), ("oom", "502", "504", "error", "timeout", "重启", "异常")),
    (("证书", "续签"), ("ssl", "tls", "cert", "https", "acme")),
    (("卡顿", "变慢", "太慢"), ("超时", "延迟", "timeout", "cpu", "内存", "泄漏")),
    (("鉴权", "认证", "授权"), ("jwt", "token", "auth", "oauth")),
    (("反代", "反向代理", "网关"), ("proxy", "upstream", "gateway")),
    (("容器", "镜像"), ("docker", "compose", "dockerfile")),
)

_SECRET_PATTERNS = (
    (re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"), "[私钥已脱敏]"),
    (re.compile(r"\b(?:sk|pk|rk)-[A-Za-z0-9_-]{16,}\b"), "[API-Key已脱敏]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"), "[GitHub-Token已脱敏]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[AccessKey已脱敏]"),
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|api_key|apikey|access_token|authorization)\s*[:=]\s*['\"]?([^\s'\",;]{6,})['\"]?"),
     r"\1=[已脱敏]"),
)


def redact_secrets(text: str) -> str:
    """发给外部模型前对常见密钥 / 私钥 / 密码赋值做保守脱敏。"""
    out = str(text or "")
    for pat, repl in _SECRET_PATTERNS:
        out = pat.sub(repl, out)
    return out


def extract_terms(question: str) -> list[str]:
    """从自然语言提问中提取中英文检索关键词（兼顾技术词与中文短语）。"""
    raw = str(question or "").strip()
    if not raw:
        return []

    terms: list[str] = []
    seen: set[str] = set()

    def _add(tok: str) -> None:
        t = tok.strip().lower()
        if not t or t in seen:
            return
        if len(t) == 1 and ord(t) < 128:
            return
        seen.add(t)
        terms.append(t)

    # 1. 英文 / 数字 / 技术标识符（如 nginx, redis, 502, ssl, docker-compose）
    for m in re.findall(r"[A-Za-z0-9][A-Za-z0-9._:/+-]{1,31}", raw):
        clean = m.strip("._:/+-")
        if len(clean) >= 2:
            _add(clean)
            if "/" in clean or "-" in clean or "_" in clean:
                for sub in re.split(r"[/_.-]+", clean):
                    if len(sub) >= 2:
                        _add(sub)

    # 2. 去掉常见口语停用词后切分中文连续片段
    zh_clean = raw
    for sp in sorted(_STOP_PHRASES, key=len, reverse=True):
        zh_clean = zh_clean.replace(sp, " ")

    for seg in re.findall(r"[\u4e00-\u9fff]+", zh_clean):
        n = len(seg)
        if n < 2:
            continue
        if n <= 4:
            _add(seg)
            if n >= 3:
                _add(seg[:2])
                _add(seg[-2:])
        else:
            if n <= 8:
                _add(seg)
            for size in (3, 2):
                for i in range(0, n - size + 1):
                    _add(seg[i:i + size])
                    if len(terms) >= 28:
                        break
                if len(terms) >= 28:
                    break
        if len(terms) >= 28:
            break

    return terms[:28]


def expand_terms(terms: list[str]) -> list[str]:
    """基于单向意图同义词规则生成低权重扩展召回词，避免具体产品名互相串扰。"""
    base = set(terms)
    extra: list[str] = []
    seen = set(base)
    for triggers, aliases in _SYNONYM_RULES:
        if any(tr in base or any(tr in b for b in base) for tr in triggers):
            for cand in aliases:
                if cand not in seen:
                    seen.add(cand)
                    extra.append(cand)
                    if len(extra) >= 16:
                        return extra
    return extra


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
            ocr_text = redact_secrets(raw_ocr)[:max_ocr_chars].strip()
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
            ocr_text = redact_secrets(str(att.get("ocr_text") or att.get("text") or ""))[:4000].strip()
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
            atext = redact_secrets(str(att.get("text") or ""))[:6000].strip()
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
    return redact_secrets(text).strip()


def answer_citations(answer: str, candidates: list[dict]) -> list[dict]:
    """只解析本轮正文中的引用，保留原编号，忽略代码、链接与不存在的编号。"""
    text = re.sub(r"(?ms)^[ \t]*(\x60{3,}|~{3,})[^\n]*\n.*?(?:^[ \t]*\1[ \t]*$|\Z)", " ", answer or "")
    text = re.sub(r"(?s)(\x60+).*?\1|!?\[[^\]\n]*\]\([^)\n]*\)", " ", text)
    cited = {int(n) for n in re.findall(r"(?<![\\!a-zA-Z0-9_])\[([1-9][0-9]?)\](?![\(:])", text)}
    return [c for c in candidates if c.get("index") in cited]


def _has_recency_intent(question: str) -> bool:
    q = str(question or "")
    if not any(h in q for h in _RECENCY_HINTS):
        return False
    # 仅无具体主题的近况概览允许补近期记录。“最近 Redis 报错”不能混入无关笔记。
    for phrase in sorted((*_RECENCY_HINTS, *_STOP_PHRASES, "工作", "进度", "情况", "做了", "记录",
                          "事项", "内容", "帮忙", "整理", "列出", "回顾", "任务"), key=len, reverse=True):
        q = q.replace(phrase, " ")
    return not extract_terms(q)


def _fmt_date_ms(ms: int | float | None) -> str:
    try:
        v = int(ms or 0)
        if v <= 0:
            return ""
        ts = v / 1000.0 if v > 1e11 else float(v)
        return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")
    except (ValueError, OSError, OverflowError):
        return ""


def _date_to_ts(day_str: str, fallback_ms: int = 0) -> float:
    if day_str:
        m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(day_str))
        if m:
            try:
                return datetime.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).timestamp()
            except ValueError:
                pass
    if fallback_ms:
        return fallback_ms / 1000.0 if fallback_ms > 1e11 else float(fallback_ms)
    return 0.0


def _score_doc(title: str, body: str, extra: str, terms: list[str],
               raw_query: str, doc_ts: float, now_ts: float,
               syn_terms: list[str] | None = None) -> tuple[float, list[str]]:
    t_low = title.lower()
    b_low = body.lower()
    e_low = extra.lower()
    matched: list[str] = []
    score = 0.0

    for tok in terms:
        in_title = tok in t_low
        in_extra = tok in e_low
        cnt_body = b_low.count(tok) if tok else 0
        if in_title or in_extra or cnt_body > 0:
            matched.append(tok)
            if in_title:
                score += 4.5
            if in_extra:
                score += 2.0
            if cnt_body > 0:
                score += 1.6 + min(cnt_body - 1, 5) * 0.35

    # 同义词扩展召回：权重低于原词，避免抢占精确命中，但能捞回“换个说法”的笔记
    if syn_terms:
        syn_hits = 0
        for tok in syn_terms:
            if tok in t_low or tok in b_low or tok in e_low:
                syn_hits += 1
                if tok not in matched:
                    matched.append(tok)
                score += 2.0 if tok in t_low else 0.9
                if syn_hits >= 4:
                    break

    if not matched:
        return 0.0, []

    coverage = len(matched) / max(1, min(len(terms), 6))
    score += coverage * 6.5

    q_short = raw_query.strip().lower()
    if 2 <= len(q_short) <= 24:
        if q_short in t_low:
            score += 6.0
        elif q_short in b_low:
            score += 3.0

    if doc_ts > 0:
        age_days = max(0.0, (now_ts - doc_ts) / 86400.0)
        score += max(0.0, 1.5 * (1.0 - min(age_days, 365.0) / 365.0))

    return round(score, 2), matched


def _extract_window(text: str, matched_terms: list[str], max_len: int) -> str:
    clean = re.sub(r"\r\n?", "\n", str(text or "")).strip()
    if not clean:
        return ""
    if len(clean) <= max_len:
        return clean

    low = clean.lower()
    best_pos = -1
    if matched_terms:
        positions = []
        for tok in matched_terms[:8]:
            idx = low.find(tok)
            if idx >= 0:
                positions.append(idx)
        if positions:
            positions.sort()
            best_pos = positions[0]
            best_hits = 1
            for p in positions:
                hits = sum(1 for q in positions if p <= q <= p + max_len)
                if hits > best_hits:
                    best_hits = hits
                    best_pos = p

    if best_pos < 0:
        return clean[:max_len].rstrip() + "…"

    start = max(0, best_pos - max_len // 4)
    if start > 0:
        nl = clean.rfind("\n", max(0, start - 60), start + 20)
        if nl > 0:
            start = nl + 1
    end = min(len(clean), start + max_len)
    chunk = clean[start:end].strip()
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(clean) else ""
    return f"{prefix}{chunk}{suffix}"


def _clean_preview(text: str, max_len: int = 220) -> str:
    s = re.sub(r"[#*_`>]+", " ", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    if len(s) > max_len:
        return s[:max_len].rstrip() + "…"
    return s


def _load_project_filter(db, project_id: int) -> dict | None:
    if not project_id or project_id <= 0:
        return None
    row = db.execute("SELECT id, name FROM report_projects WHERE id = ?", (project_id,)).fetchone()
    if not row:
        return None
    return {
        "id": int(row["id"]),
        "name": str(row["name"] or ""),
        "note_uids": {r[0] for r in db.execute(
            "SELECT note_uid FROM project_note_links WHERE project_id = ?", (project_id,)
        ).fetchall()},
        "devlog_days": {r[0] for r in db.execute(
            "SELECT devlog_day FROM project_devlog_links WHERE project_id = ?", (project_id,)
        ).fetchall()},
        "todo_ids": {int(r[0]) for r in db.execute(
            "SELECT todo_id FROM project_todo_links WHERE project_id = ?", (project_id,)
        ).fetchall()},
        "monitor_ids": {int(r[0]) for r in db.execute(
            "SELECT monitor_id FROM project_monitor_links WHERE project_id = ?", (project_id,)
        ).fetchall()},
        "ssh_host_ids": {int(r[0]) for r in db.execute(
            "SELECT ssh_host_id FROM project_ssh_links WHERE project_id = ?", (project_id,)
        ).fetchall()},
    }


def _read_local_text_sample(path: str, max_bytes: int = 12288) -> str:
    """安全读取已索引文本/代码/DOCX/PPTX/XLSX/PDF 文档前段，屏蔽 .env 与私钥文件。"""
    if not path or _is_sensitive_filename(path):
        return ""
    ext = os.path.splitext(path)[1].lower()
    if ext not in _PLAIN_TEXT_EXTS and ext not in _RICH_DOC_EXTS:
        return ""
    try:
        if not os.path.isfile(path):
            return ""
        size = os.path.getsize(path)
        size_limit = 10 * 1024 * 1024 if ext in _RICH_DOC_EXTS else 2 * 1024 * 1024
        if size <= 0 or size > size_limit:
            return ""
        with open(path, "rb") as f:
            raw = f.read(size_limit if ext in _RICH_DOC_EXTS else max_bytes)
        return extract_file_text_bytes(path, raw, max_chars=max_bytes)
    except OSError:
        return ""


def _retrieve_local_files(storage, terms: list[str], raw_query: str,
                          cutoff_ms: int, now_ts: float,
                          proj: dict | None) -> tuple[list[dict], int]:
    """通过独立索引库 file_index.db 的官方门面方法召回本机已索引文档。"""
    if not terms and not raw_query:
        return [], 0
    try:
        if storage.file_index_count() <= 0:
            return [], 0
    except Exception as exc:  # noqa: BLE001
        log.debug("本机文档索引计数跳过：%s", exc)
        return [], 0

    toks = [t for t in terms if len(t) >= 2][:4]
    if not toks:
        toks = [raw_query.strip()[:24]]
    if proj and proj.get("name"):
        toks = [proj["name"].lower(), *toks[:3]]

    seen_paths: set[str] = set()
    rows: list[dict] = []

    try:
        # 1. 优先内容 FTS 召回（如果已建立内容索引）
        if storage.file_index_content_available():
            where_c, args_c = storage.file_index_content_cond(toks[:2])
            if where_c:
                for r in storage.file_index_query(f"fi.is_dir = 0 AND {where_c}", args_c, limit=12) or []:
                    p = str(r.get("path") or "")
                    if p and p not in seen_paths:
                        seen_paths.add(p)
                        rows.append({**r, "_hit_content": True})

        # 2. 补充文件名 FTS 召回
        where_n, args_n = storage.file_index_name_cond(toks[:2])
        if where_n:
            for r in storage.file_index_query(f"fi.is_dir = 0 AND {where_n}", args_n, limit=12) or []:
                p = str(r.get("path") or "")
                if p and p not in seen_paths:
                    seen_paths.add(p)
                    rows.append({**r, "_hit_content": False})
    except Exception as exc:  # noqa: BLE001
        log.warning("本机文档索引召回降级跳过：%s", exc)
        return [], 0

    out: list[dict] = []
    for r in rows:
        path = str(r.get("path") or "")
        name = str(r.get("name") or os.path.basename(path))
        directory = str(r.get("dir") or os.path.dirname(path))
        mtime = int(r.get("mtime") or 0)
        mtime_ms = mtime * 1000 if 0 < mtime < 1e11 else mtime
        if cutoff_ms > 0 and mtime_ms > 0 and mtime_ms < cutoff_ms:
            continue
        date_str = _fmt_date_ms(mtime_ms)
        doc_ts = _date_to_ts(date_str, mtime_ms)
        sample = _read_local_text_sample(path)
        body = sample or f"路径：{path}\n类型：{r.get('ext') or '文件'} · 大小：{r.get('size') or 0} 字节"
        score, matched = _score_doc(name, body, directory, terms, raw_query, doc_ts, now_ts)
        if r.get("_hit_content") and score < 4.0:
            score = round(max(score, 5.2), 2)
        if score <= 0:
            score = 2.5
        out.append({
            "source": "local_files",
            "source_label": SCOPE_LABELS["local_files"],
            "title": name,
            "date": date_str,
            "meta": f"本机文件 · {directory}",
            "href": "#/files",
            "file_path": path,
            "body": body,
            "matched_terms": matched,
            "score": score,
            "ts": doc_ts,
        })
    return out, len(rows)


def _select_diverse(candidates: list[dict], limit: int, chosen_count: int) -> list[dict]:
    """按相关度择优，同时在多源并查时限制单一高噪音源霸屏。"""
    candidates.sort(key=lambda item: (-item["score"], -item["ts"]))
    if chosen_count <= 1 or len(candidates) <= limit:
        return candidates[:limit]

    per_src_cap = {
        "memory": 3,
        "clipboard": 3,
        "git": 4,
        "local_files": 3,
    }
    picked: list[dict] = []
    overflow: list[dict] = []
    counts: dict[str, int] = {}

    for item in candidates:
        src = item["source"]
        cap = per_src_cap.get(src, limit)
        if counts.get(src, 0) < cap:
            picked.append(item)
            counts[src] = counts.get(src, 0) + 1
            if len(picked) >= limit:
                break
        else:
            overflow.append(item)

    if len(picked) < limit:
        picked.extend(overflow[: limit - len(picked)])
    return picked


def retrieve_history(storage, question: str, *,
                     scopes: list[str] | None = None,
                     days: int = 0,
                     project_id: int = 0,
                     limit: int = 10,
                     budget_chars: int = 11500) -> dict:
    """多源检索本机历史知识库，返回排序后的引用条目与脱敏上下文。"""
    q = str(question or "").strip()
    if not q:
        return {"query": "", "terms": [], "citations": [], "context": "",
                "total_scanned": 0, "total_matched": 0, "project_name": ""}

    chosen = [s for s in (scopes or CORE_SCOPES) if s in VALID_SCOPES]
    if not chosen:
        chosen = list(CORE_SCOPES)
    limit = max(1, min(20, int(limit or 10)))
    budget = max(2000, min(24000, int(budget_chars or 11500)))
    days = max(0, min(3650, int(days or 0)))
    project_id = int(project_id or 0)

    terms = extract_terms(q)
    syn_terms = expand_terms(terms)
    recency_mode = _has_recency_intent(q)
    overview = recency_mode or not terms
    now_ts = time.time()
    cutoff_ms = int((now_ts - days * 86400) * 1000) if days > 0 else 0
    cutoff_day = (datetime.date.today() - datetime.timedelta(days=days)).isoformat() if days > 0 else ""

    candidates: list[dict] = []
    total_scanned = 0
    proj: dict | None = None

    with storage._lock:
        db = storage._db
        proj = _load_project_filter(db, project_id)

        # 1. 笔记
        if "notes" in chosen:
            if cutoff_ms > 0:
                rows = db.execute(
                    "SELECT uid, title, body, tags, folder, day, updated_at, created_at "
                    "FROM notes WHERE deleted_at IS NULL AND updated_at >= ? "
                    "ORDER BY updated_at DESC LIMIT 800", (cutoff_ms,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT uid, title, body, tags, folder, day, updated_at, created_at "
                    "FROM notes WHERE deleted_at IS NULL ORDER BY updated_at DESC LIMIT 800",
                ).fetchall()
            for r in rows:
                if proj and r["uid"] not in proj["note_uids"]:
                    continue
                total_scanned += 1
                title = str(r["title"] or "无标题笔记")
                body = str(r["body"] or "")
                folder = str(r["folder"] or "")
                tags = str(r["tags"] or "")
                extra = f"{folder} {tags}"
                date_str = str(r["day"] or "") or _fmt_date_ms(r["updated_at"] or r["created_at"])
                doc_ts = _date_to_ts(date_str, int(r["updated_at"] or r["created_at"] or 0))
                score, matched = _score_doc(title, body, extra, terms, q, doc_ts, now_ts, syn_terms)
                if score <= 0 and not ((recency_mode or (proj and overview)) and len(body.strip()) >= 20):
                    continue
                if score <= 0:
                    score = round(0.5 + max(0.0, 1.0 - max(0.0, (now_ts - doc_ts) / 86400.0) / 90.0), 2)
                meta_parts = []
                if folder:
                    meta_parts.append(f"分组：{folder}")
                if tags:
                    meta_parts.append(f"标签：{tags}")
                candidates.append({
                    "source": "notes",
                    "source_label": SCOPE_LABELS["notes"],
                    "title": title,
                    "date": date_str,
                    "meta": " · ".join(meta_parts) or "未分组笔记",
                    "href": f"#/notes/{r['uid']}",
                    "body": body,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

        # 2. 开发日志
        if "devlog" in chosen:
            if cutoff_day:
                rows = db.execute(
                    "SELECT id, day, title, content, source, updated_at "
                    "FROM devlogs WHERE day >= ? ORDER BY day DESC LIMIT 400", (cutoff_day,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, day, title, content, source, updated_at "
                    "FROM devlogs ORDER BY day DESC LIMIT 400",
                ).fetchall()
            for r in rows:
                day_str = str(r["day"] or "")
                if proj and day_str not in proj["devlog_days"]:
                    continue
                total_scanned += 1
                title = str(r["title"] or "").strip() or f"{day_str} 开发日志"
                body = str(r["content"] or "")
                doc_ts = _date_to_ts(day_str, int(r["updated_at"] or 0))
                score, matched = _score_doc(title, body, day_str, terms, q, doc_ts, now_ts, syn_terms)
                if score <= 0 and not ((recency_mode or (proj and overview)) and len(body.strip()) >= 10):
                    continue
                if score <= 0:
                    score = round(0.7 + max(0.0, 1.0 - max(0.0, (now_ts - doc_ts) / 86400.0) / 60.0), 2)
                candidates.append({
                    "source": "devlog",
                    "source_label": SCOPE_LABELS["devlog"],
                    "title": title,
                    "date": day_str,
                    "meta": f"开发日志 · {day_str}",
                    "href": f"#/records?tab=devlog&day={day_str}",
                    "body": body,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

        # 3. 周期报告
        if "report" in chosen:
            if cutoff_ms > 0:
                rows = db.execute(
                    "SELECT id, kind, period, content_md, created_at "
                    "FROM reports WHERE created_at >= ? ORDER BY created_at DESC LIMIT 200", (cutoff_ms,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, kind, period, content_md, created_at "
                    "FROM reports ORDER BY created_at DESC LIMIT 200",
                ).fetchall()
            for r in rows:
                body = str(r["content_md"] or "")
                if proj and proj["name"] and proj["name"].lower() not in body.lower():
                    continue
                total_scanned += 1
                kind = str(r["kind"] or "weekly")
                period = str(r["period"] or "")
                klabel = REPORT_KIND_LABELS.get(kind, kind)
                title = f"{klabel} · {period}"
                date_str = _fmt_date_ms(r["created_at"]) or period
                doc_ts = _date_to_ts(date_str, int(r["created_at"] or 0))
                score, matched = _score_doc(title, body, f"{klabel} {period}", terms, q, doc_ts, now_ts, syn_terms)
                if score <= 0 and not (recency_mode and len(body.strip()) >= 20):
                    continue
                if score <= 0:
                    score = round(0.65 + max(0.0, 1.0 - max(0.0, (now_ts - doc_ts) / 86400.0) / 90.0), 2)
                candidates.append({
                    "source": "report",
                    "source_label": SCOPE_LABELS["report"],
                    "title": title,
                    "date": date_str,
                    "meta": f"{klabel}归档",
                    "href": f"#/reports?kind={kind}&period={period}",
                    "body": body,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

        # 4. 统一收件箱
        if "inbox" in chosen and not proj:
            if cutoff_ms > 0:
                rows = db.execute(
                    "SELECT id, source, title, body, state, created_at, updated_at "
                    "FROM inbox_items WHERE updated_at >= ? ORDER BY updated_at DESC LIMIT 400", (cutoff_ms,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, source, title, body, state, created_at, updated_at "
                    "FROM inbox_items ORDER BY updated_at DESC LIMIT 400",
                ).fetchall()
            for r in rows:
                total_scanned += 1
                title = str(r["title"] or "无标题收件")
                body = str(r["body"] or "")
                state = str(r["state"] or "pending")
                date_str = _fmt_date_ms(r["updated_at"] or r["created_at"])
                doc_ts = _date_to_ts(date_str, int(r["updated_at"] or r["created_at"] or 0))
                score, matched = _score_doc(title, body, str(r["source"] or ""), terms, q, doc_ts, now_ts)
                if score <= 0 and not (recency_mode and state == "pending"):
                    continue
                if score <= 0:
                    score = round(0.45 + max(0.0, 1.0 - max(0.0, (now_ts - doc_ts) / 86400.0) / 60.0), 2)
                candidates.append({
                    "source": "inbox",
                    "source_label": SCOPE_LABELS["inbox"],
                    "title": title,
                    "date": date_str,
                    "meta": f"收件箱 · {INBOX_STATE_LABELS.get(state, state)}",
                    "href": f"#/inbox/{r['id']}",
                    "body": body,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

        # 5. 待办与子任务
        if "todo" in chosen:
            if cutoff_ms > 0:
                rows = db.execute(
                    "SELECT id, title, notes, subtasks, done, priority, tags, due_at, completed_at, updated_at "
                    "FROM todos WHERE updated_at >= ? ORDER BY done ASC, updated_at DESC LIMIT 400", (cutoff_ms,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, title, notes, subtasks, done, priority, tags, due_at, completed_at, updated_at "
                    "FROM todos ORDER BY done ASC, updated_at DESC LIMIT 400",
                ).fetchall()
            for r in rows:
                tid = int(r["id"])
                if proj and tid not in proj["todo_ids"]:
                    continue
                total_scanned += 1
                title = str(r["title"] or "无标题待办")
                notes = str(r["notes"] or "")
                tags = str(r["tags"] or "")
                done = bool(r["done"])
                sub_lines = []
                try:
                    subs = json.loads(r["subtasks"] or "[]")
                    if isinstance(subs, list):
                        for s in subs:
                            if isinstance(s, dict) and s.get("title"):
                                sub_lines.append(f"[{'x' if s.get('done') else ' '}] {s['title']}")
                except (ValueError, TypeError):
                    pass
                due_str = _fmt_date_ms(r["due_at"])
                status_txt = "已完成" if done else "未完成"
                prio_txt = PRIORITY_LABELS.get(int(r["priority"] or 1), "中优先")
                body_parts = [f"状态：{status_txt} · {prio_txt}"]
                if due_str:
                    body_parts.append(f"截止：{due_str}")
                if notes:
                    body_parts.append(notes)
                if sub_lines:
                    body_parts.append("子任务：\n" + "\n".join(sub_lines))
                body = "\n".join(body_parts)
                date_str = due_str or _fmt_date_ms(r["updated_at"])
                doc_ts = _date_to_ts(date_str, int(r["updated_at"] or 0))
                score, matched = _score_doc(title, body, f"{tags} {status_txt} {prio_txt}", terms, q, doc_ts, now_ts)
                if score <= 0 and not ((recency_mode or (proj and overview)) and not done):
                    continue
                if score <= 0:
                    score = round(0.55 + (0.4 if not done else 0.0), 2)
                candidates.append({
                    "source": "todo",
                    "source_label": SCOPE_LABELS["todo"],
                    "title": title,
                    "date": date_str,
                    "meta": f"{status_txt} · {prio_txt}" + (f" · {tags}" if tags else ""),
                    "href": f"#/todo?focus={tid}",
                    "body": body,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

        # 6. Git 提交与随手记
        if "git" in chosen:
            if cutoff_day:
                rows = db.execute(
                    "SELECT e.id, e.day, e.project_id, e.source, e.title, e.content, e.detail, "
                    "e.tags, e.author, e.created_at, p.name AS project_name "
                    "FROM report_entries e LEFT JOIN report_projects p ON p.id = e.project_id "
                    "WHERE e.day >= ? ORDER BY e.day DESC, e.id DESC LIMIT 600", (cutoff_day,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT e.id, e.day, e.project_id, e.source, e.title, e.content, e.detail, "
                    "e.tags, e.author, e.created_at, p.name AS project_name "
                    "FROM report_entries e LEFT JOIN report_projects p ON p.id = e.project_id "
                    "ORDER BY e.day DESC, e.id DESC LIMIT 600",
                ).fetchall()
            for r in rows:
                if proj and int(r["project_id"] or 0) != proj["id"]:
                    continue
                total_scanned += 1
                day_str = str(r["day"] or "")
                pname = str(r["project_name"] or "")
                content = str(r["content"] or "")
                detail = str(r["detail"] or "")
                first_line = content.splitlines()[0][:64] if content else ""
                title = str(r["title"] or "").strip() or first_line or f"{day_str} 记录"
                body = "\n".join(x for x in (content, detail) if x)
                src_tag = "Git 提交" if r["source"] == "git" else "日报随手记"
                extra = f"{pname} {r['tags'] or ''} {r['author'] or ''} {src_tag}"
                doc_ts = _date_to_ts(day_str, int(r["created_at"] or 0))
                score, matched = _score_doc(title, body, extra, terms, q, doc_ts, now_ts, syn_terms)
                if score <= 0 and not (recency_mode or (proj and overview)):
                    continue
                if score <= 0:
                    score = round(0.5 + max(0.0, 1.0 - max(0.0, (now_ts - doc_ts) / 86400.0) / 30.0), 2)
                href = (f"#/git?view=project&project_id={r['project_id']}"
                        if r["source"] == "git" and r["project_id"]
                        else f"#/records?tab=daily&day={day_str}&focus=entry-{r['id']}")
                candidates.append({
                    "source": "git",
                    "source_label": SCOPE_LABELS["git"],
                    "title": f"[{pname}] {title}" if pname else title,
                    "date": day_str,
                    "meta": f"{src_tag}" + (f" · {pname}" if pname else ""),
                    "href": href,
                    "body": body,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

        # 7. GitHub 收藏项目与 AI 解读
        if "github_favs" in chosen and not proj:
            if cutoff_ms > 0:
                rows = db.execute(
                    "SELECT repo, name, desc, url, stars, lang, topics, ai, tags, note, updated_at, created_at "
                    "FROM gh_favs WHERE deleted_at IS NULL AND updated_at >= ? "
                    "ORDER BY updated_at DESC LIMIT 400", (cutoff_ms,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT repo, name, desc, url, stars, lang, topics, ai, tags, note, updated_at, created_at "
                    "FROM gh_favs WHERE deleted_at IS NULL ORDER BY updated_at DESC LIMIT 400",
                ).fetchall()
            for r in rows:
                total_scanned += 1
                repo = str(r["repo"] or r["name"] or "")
                desc = str(r["desc"] or "")
                ai_txt = str(r["ai"] or "")
                note = str(r["note"] or "")
                lang = str(r["lang"] or "")
                topics = str(r["topics"] or "")
                tags = str(r["tags"] or "")
                body = "\n".join(x for x in (
                    f"仓库：{repo}（★{r['stars'] or 0} · {lang or '未知语言'}）",
                    desc,
                    f"AI 解读：{ai_txt}" if ai_txt else "",
                    f"个人备注：{note}" if note else "",
                ) if x)
                date_str = _fmt_date_ms(r["updated_at"] or r["created_at"])
                doc_ts = _date_to_ts(date_str, int(r["updated_at"] or r["created_at"] or 0))
                score, matched = _score_doc(repo, body, f"{lang} {topics} {tags}", terms, q, doc_ts, now_ts)
                if score <= 0:
                    continue
                candidates.append({
                    "source": "github_favs",
                    "source_label": SCOPE_LABELS["github_favs"],
                    "title": repo,
                    "date": date_str,
                    "meta": f"★{r['stars'] or 0}" + (f" · {lang}" if lang else ""),
                    "href": "#/trending?tab=favs",
                    "body": body,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

        # 8. SSH 运维知识（快捷命令 / 主机记忆 / 巡检历史 / 排障对话，绝不读凭据）
        if "ssh_ops" in chosen:
            allowed_keys = {f"h{hid}" for hid in proj["ssh_host_ids"]} if proj else None

            # 8a. SSH 快捷命令片段
            if not proj:
                for r in db.execute("SELECT id, name, command FROM ssh_snips ORDER BY sort ASC LIMIT 200").fetchall():
                    total_scanned += 1
                    title = str(r["name"] or "SSH 命令片段")
                    cmd = str(r["command"] or "")
                    score, matched = _score_doc(title, cmd, "ssh 命令", terms, q, now_ts, now_ts)
                    if score <= 0:
                        continue
                    candidates.append({
                        "source": "ssh_ops",
                        "source_label": SCOPE_LABELS["ssh_ops"],
                        "title": f"命令片段：{title}",
                        "date": "",
                        "meta": "SSH 快捷命令",
                        "href": "#/ssh",
                        "body": f"命令：\n```bash\n{cmd}\n```",
                        "matched_terms": matched,
                        "score": score,
                        "ts": now_ts,
                    })

            # 8b. SSH 主机记忆画像
            for r in db.execute(
                "SELECT id, scope, content, updated_at FROM ssh_ai_memory ORDER BY updated_at DESC LIMIT 100"
            ).fetchall():
                sc = str(r["scope"] or "")
                if allowed_keys is not None and sc != "*" and sc not in allowed_keys:
                    continue
                total_scanned += 1
                body = str(r["content"] or "")
                title = "SSH 全局运维偏好" if sc == "*" else f"SSH 主机画像 ({sc})"
                date_str = _fmt_date_ms(r["updated_at"])
                doc_ts = _date_to_ts(date_str, int(r["updated_at"] or 0))
                score, matched = _score_doc(title, body, sc, terms, q, doc_ts, now_ts)
                if score <= 0 and not proj:
                    continue
                if score <= 0:
                    score = 0.6
                candidates.append({
                    "source": "ssh_ops",
                    "source_label": SCOPE_LABELS["ssh_ops"],
                    "title": title,
                    "date": date_str,
                    "meta": "SSH 主机记忆",
                    "href": "#/ssh",
                    "body": body,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

            # 8c. SSH 批量巡检历史
            if not proj:
                for r in db.execute(
                    "SELECT id, source, preset_label, total, ok_count, warn_count, crit_count, "
                    "err_count, summary, created_at FROM ssh_inspect_runs "
                    "ORDER BY created_at DESC LIMIT 30"
                ).fetchall():
                    if cutoff_ms > 0 and int(r["created_at"] or 0) < cutoff_ms:
                        continue
                    total_scanned += 1
                    date_str = _fmt_date_ms(r["created_at"])
                    title = f"SSH 巡检 · {r['preset_label'] or '综合体检'} ({date_str})"
                    body = (
                        f"共 {r['total']} 台（正常 {r['ok_count']} / 警告 {r['warn_count']} / "
                        f"严重 {r['crit_count']} / 失败 {r['err_count']}）\n{r['summary'] or ''}"
                    )
                    doc_ts = _date_to_ts(date_str, int(r["created_at"] or 0))
                    score, matched = _score_doc(title, body, "ssh 巡检 告警 磁盘 内存", terms, q, doc_ts, now_ts)
                    if score <= 0 and not (recency_mode and (int(r["warn_count"] or 0) + int(r["crit_count"] or 0) > 0)):
                        continue
                    if score <= 0:
                        score = 0.8
                    candidates.append({
                        "source": "ssh_ops",
                        "source_label": SCOPE_LABELS["ssh_ops"],
                        "title": title,
                        "date": date_str,
                        "meta": f"巡检 · {r['total']} 台主机",
                        "href": "#/ssh",
                        "body": body,
                        "matched_terms": matched,
                        "score": score,
                        "ts": doc_ts,
                    })

            # 8d. SSH AI 排障会话
            for r in db.execute(
                "SELECT s.id, s.host_key, s.host_label, s.title, s.updated_at, "
                "GROUP_CONCAT(m.content, '\n') AS transcript "
                "FROM ssh_ai_sessions s JOIN ssh_ai_messages m ON m.session_id = s.id "
                "WHERE m.error = 0 GROUP BY s.id ORDER BY s.updated_at DESC LIMIT 60"
            ).fetchall():
                if allowed_keys is not None and str(r["host_key"] or "") not in allowed_keys:
                    continue
                if cutoff_ms > 0 and int(r["updated_at"] or 0) < cutoff_ms:
                    continue
                total_scanned += 1
                hlabel = str(r["host_label"] or r["host_key"] or "SSH")
                title = f"SSH 排障：{r['title'] or hlabel}"
                body = str(r["transcript"] or "")
                date_str = _fmt_date_ms(r["updated_at"])
                doc_ts = _date_to_ts(date_str, int(r["updated_at"] or 0))
                score, matched = _score_doc(title, body, hlabel, terms, q, doc_ts, now_ts)
                if score <= 0:
                    continue
                candidates.append({
                    "source": "ssh_ops",
                    "source_label": SCOPE_LABELS["ssh_ops"],
                    "title": title,
                    "date": date_str,
                    "meta": f"SSH AI 存档 · {hlabel}",
                    "href": "#/ssh",
                    "body": body,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

        # 9. 剪贴板文本（跳过疑似凭据）
        if "clipboard" in chosen and not proj:
            if cutoff_ms > 0:
                rows = db.execute(
                    "SELECT id, content, pinned, created_at FROM clipboard_items "
                    "WHERE kind = 'text' AND created_at >= ? ORDER BY created_at DESC LIMIT 300", (cutoff_ms,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, content, pinned, created_at FROM clipboard_items "
                    "WHERE kind = 'text' ORDER BY created_at DESC LIMIT 300",
                ).fetchall()
            for r in rows:
                content = str(r["content"] or "").strip()
                if not content:
                    continue
                low_c = content.lower()
                if any(h in low_c for h in _CLIP_SECRET_HINTS):
                    continue
                total_scanned += 1
                first_line = content.splitlines()[0][:54]
                date_str = _fmt_date_ms(r["created_at"])
                doc_ts = _date_to_ts(date_str, int(r["created_at"] or 0))
                score, matched = _score_doc(first_line, content, "剪贴板", terms, q, doc_ts, now_ts)
                if score <= 0:
                    continue
                candidates.append({
                    "source": "clipboard",
                    "source_label": SCOPE_LABELS["clipboard"],
                    "title": first_line,
                    "date": date_str,
                    "meta": "剪贴板置顶" if r["pinned"] else "剪贴板历史",
                    "href": "#/clipboard",
                    "body": content,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

        # 10. 站点监控与故障事件
        if "monitors" in chosen:
            mon_rows = db.execute(
                "SELECT id, name, type, target, active, updated_at FROM monitors ORDER BY id ASC LIMIT 200"
            ).fetchall()
            inc_by_mon: dict[int, list[str]] = {}
            for inc in db.execute(
                "SELECT monitor_id, start_time, end_time, message FROM incidents "
                "ORDER BY start_time DESC LIMIT 200"
            ).fetchall():
                if cutoff_ms > 0 and int(inc["start_time"] or 0) < cutoff_ms:
                    continue
                mid = int(inc["monitor_id"])
                st = _fmt_date_ms(inc["start_time"])
                ed = _fmt_date_ms(inc["end_time"]) if inc["end_time"] else "持续中"
                inc_by_mon.setdefault(mid, []).append(f"- [{st} ~ {ed}] {inc['message'] or '探测异常'}")

            for m in mon_rows:
                mid = int(m["id"])
                if proj and mid not in proj["monitor_ids"]:
                    continue
                total_scanned += 1
                name = str(m["name"] or m["target"] or f"站点 #{mid}")
                incs = inc_by_mon.get(mid) or []
                body = (
                    f"目标：{m['target']}（协议 {m['type']} · {'监控中' if m['active'] else '已暂停'}）\n"
                    + ("近期故障事件：\n" + "\n".join(incs[:8]) if incs else "近期无故障记录。")
                )
                date_str = _fmt_date_ms(m["updated_at"])
                doc_ts = _date_to_ts(date_str, int(m["updated_at"] or 0))
                score, matched = _score_doc(name, body, f"{m['target']} 站点 监控 证书 故障", terms, q, doc_ts, now_ts)
                if score <= 0 and not ((recency_mode or (proj and overview)) and incs):
                    continue
                if score <= 0:
                    score = 0.75
                candidates.append({
                    "source": "monitors",
                    "source_label": SCOPE_LABELS["monitors"],
                    "title": name,
                    "date": date_str,
                    "meta": f"{m['type'].upper()} · {len(incs)} 条故障记录",
                    "href": f"#/m/{mid}",
                    "body": body,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

        # 11. 屏幕记忆 OCR（按 day + app + title 去重防刷屏）
        if "memory" in chosen and not proj:
            if cutoff_day:
                rows = db.execute(
                    "SELECT id, ts, day, app, title, text FROM screen_frames "
                    "WHERE ocr_state = 'done' AND text != '' AND day >= ? "
                    "ORDER BY ts DESC LIMIT 600", (cutoff_day,),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT id, ts, day, app, title, text FROM screen_frames "
                    "WHERE ocr_state = 'done' AND text != '' ORDER BY ts DESC LIMIT 600",
                ).fetchall()
            seen_win: set[tuple[str, str, str]] = set()
            for r in rows:
                day_str = str(r["day"] or "")
                app_name = str(r["app"] or "")
                win_title = str(r["title"] or app_name or "屏幕画面")
                key_win = (day_str, app_name.lower(), win_title[:40].lower())
                if key_win in seen_win:
                    continue
                total_scanned += 1
                text = str(r["text"] or "")
                doc_ts = _date_to_ts(day_str, int(r["ts"] or 0))
                score, matched = _score_doc(win_title, text, app_name, terms, q, doc_ts, now_ts)
                if score <= 0:
                    continue
                seen_win.add(key_win)
                candidates.append({
                    "source": "memory",
                    "source_label": SCOPE_LABELS["memory"],
                    "title": win_title[:64],
                    "date": day_str,
                    "meta": f"屏幕记忆 · {app_name or '桌面'}",
                    "href": "#/memory",
                    "body": text,
                    "matched_terms": matched,
                    "score": score,
                    "ts": doc_ts,
                })

    # 12. 本机文档索引（使用独立 file_index.db 连接，放主锁外执行避免持主锁）
    if "local_files" in chosen:
        file_cands, f_scanned = _retrieve_local_files(
            storage, terms, q, cutoff_ms, now_ts, proj,
        )
        candidates.extend(file_cands)
        total_scanned += f_scanned

    selected = _select_diverse(candidates, limit, len(chosen))

    citations: list[dict] = []
    context_blocks: list[str] = []
    used = 0
    per_doc_cap = max(500, min(1400, budget // max(1, min(len(selected), 8))))

    for item in selected:
        idx = len(citations) + 1
        safe_body = redact_secrets(item["body"])
        excerpt = _extract_window(safe_body, item["matched_terms"], per_doc_cap)
        snippet = _clean_preview(_extract_window(safe_body, item["matched_terms"], 260), 220)
        cit = {
            "index": idx,
            "source": item["source"],
            "source_label": item["source_label"],
            "title": item["title"],
            "date": item["date"],
            "meta": item["meta"],
            "snippet": snippet,
            "href": item["href"],
            "matched_terms": item["matched_terms"][:6],
            "score": item["score"],
        }
        if item.get("file_path"):
            cit["file_path"] = item["file_path"]
        block = (
            f"[{idx}] 【{cit['source_label']}】{cit['title']}"
            + (f"（{cit['date']}）" if cit["date"] else "")
            + f"\n{excerpt}"
        )
        remaining = budget - used - (len("\n\n---\n\n") if context_blocks else 0)
        if len(block) > remaining and context_blocks:
            continue
        block = block[:remaining]
        citations.append(cit)
        context_blocks.append(block)
        used = budget - remaining + len(block)

    return {
        "query": q,
        "terms": terms,
        "citations": citations,
        "context": "\n\n---\n\n".join(context_blocks),
        "total_scanned": total_scanned,
        "total_matched": len(candidates),
        "project_name": proj["name"] if proj else "",
    }


def list_global_memory(storage) -> list[dict]:
    raw = storage.get_setting("ai_global_memory")
    if isinstance(raw, list):
        return [x for x in raw if isinstance(x, dict) and str(x.get("text") or "").strip()][:20]
    return []


def add_global_memory(storage, text: str) -> dict:
    clean = str(text or "").strip()[:300]
    if not clean:
        raise ValueError("记忆内容不能为空")
    items = list_global_memory(storage)
    item = {
        "id": uuid.uuid4().hex[:10],
        "text": clean,
        "created_at": int(time.time() * 1000),
    }
    items = [item, *items][:20]
    storage.set_setting("ai_global_memory", items)
    return {"item": item, "items": items}


def delete_global_memory(storage, mem_id: str) -> dict:
    mid = str(mem_id or "").strip()
    items = [x for x in list_global_memory(storage) if str(x.get("id") or "") != mid]
    storage.set_setting("ai_global_memory", items)
    return {"ok": True, "items": items}


def build_page_context(storage, active_page: dict | None) -> dict | None:
    """根据用户当前打开的页面路由读取该条记录正文（脱敏后）供 AI 直接解读。"""
    if not isinstance(active_page, dict):
        return None
    page = str(active_page.get("page") or "").strip()
    if not page:
        return None

    with storage._lock:
        db = storage._db
        if page == "notes" and active_page.get("uid"):
            r = db.execute(
                "SELECT uid, title, body, tags, folder FROM notes WHERE uid = ? AND deleted_at IS NULL",
                (str(active_page["uid"]),),
            ).fetchone()
            if r:
                body = redact_secrets(str(r["body"] or ""))[:3600]
                return {
                    "label": f"笔记《{r['title'] or '无标题'}》",
                    "content": f"标题：{r['title'] or '无标题'}\n分组：{r['folder'] or '未分组'} · 标签：{r['tags'] or '无'}\n\n{body}",
                }

        if page == "records":
            day = str(active_page.get("day") or datetime.date.today().isoformat())
            r = db.execute("SELECT title, content FROM devlogs WHERE day = ?", (day,)).fetchone()
            entries = db.execute(
                "SELECT source, title, content FROM report_entries WHERE day = ? ORDER BY id DESC LIMIT 20",
                (day,),
            ).fetchall()
            parts = []
            if r and str(r["content"] or "").strip():
                parts.append(f"### {day} 开发日志：{r['title'] or ''}\n" + redact_secrets(str(r["content"]))[:2600])
            if entries:
                lines = [f"- [{e['source']}] {e['title'] or ''} {str(e['content'] or '')[:160]}".strip() for e in entries]
                parts.append(f"### {day} 日报/Git 记录\n" + redact_secrets("\n".join(lines))[:1200])
            if parts:
                return {"label": f"{day} 记录", "content": "\n\n".join(parts)}

        if page == "reports" and active_page.get("kind") and active_page.get("period"):
            r = db.execute(
                "SELECT kind, period, content_md FROM reports WHERE kind = ? AND period = ?",
                (str(active_page["kind"]), str(active_page["period"])),
            ).fetchone()
            if r:
                kl = REPORT_KIND_LABELS.get(str(r["kind"]), str(r["kind"]))
                return {
                    "label": f"{kl} {r['period']}",
                    "content": redact_secrets(str(r["content_md"] or ""))[:3600],
                }

        if page == "inbox" and active_page.get("id"):
            r = db.execute(
                "SELECT title, body, source, state FROM inbox_items WHERE id = ?",
                (str(active_page["id"]),),
            ).fetchone()
            if r:
                return {
                    "label": f"收件《{r['title'] or '无标题'}》",
                    "content": redact_secrets(f"标题：{r['title']}\n来源：{r['source']}\n\n{r['body'] or ''}")[:3200],
                }

        if page == "monitor" and active_page.get("monitor_id"):
            mid = int(active_page["monitor_id"])
            m = db.execute("SELECT name, type, target, active FROM monitors WHERE id = ?", (mid,)).fetchone()
            if m:
                incs = db.execute(
                    "SELECT start_time, end_time, message FROM incidents WHERE monitor_id = ? "
                    "ORDER BY start_time DESC LIMIT 8", (mid,),
                ).fetchall()
                inc_txt = "\n".join(
                    f"- [{_fmt_date_ms(i['start_time'])}] {i['message'] or '异常'}"
                    for i in incs
                ) or "近期无故障"
                return {
                    "label": f"站点《{m['name'] or m['target']}》",
                    "content": f"站点：{m['name']} ({m['type']} {m['target']})\n近期事件：\n{inc_txt}",
                }

        if page == "git" and active_page.get("project_id"):
            pid = int(active_page["project_id"])
            p = db.execute("SELECT name, path FROM report_projects WHERE id = ?", (pid,)).fetchone()
            if p:
                commits = db.execute(
                    "SELECT day, title, content FROM report_entries WHERE project_id = ? "
                    "ORDER BY day DESC, id DESC LIMIT 15", (pid,),
                ).fetchall()
                txt = "\n".join(f"- {c['day']} {c['title'] or str(c['content'] or '')[:120]}" for c in commits)
                return {
                    "label": f"项目《{p['name']}》",
                    "content": f"项目：{p['name']}（{p['path']}）\n最近提交：\n{txt}",
                }
    return None


def build_qa_messages(question: str, retrieval: dict,
                      history: list[dict] | None = None,
                      *, use_history: bool = True,
                      page_context: str = "",
                      page_doc: dict | None = None,
                      attachments: list[dict] | None = None,
                      memories: list[dict] | None = None) -> list[dict]:
    """构建带严格溯源约束（或通用全局对话）的系统提示与多轮对话消息。"""
    if use_history:
        system = (
            "你是「日迹 Daymark」的全局个人 AI 助手。你可以结合用户本机存储的笔记、"
            "开发日志、周期报告、收件箱、待办、Git 记录、GitHub 收藏、SSH 运维记录、"
            "站点监控、屏幕记忆与本机文档回答问题，也支持日常技术研发与写作协助。\n"
            "请遵守以下规则：\n"
            "1. 若下方【检索到的历史资料】或【当前页面内容 / 用户附带文件】与问题相关，优先依据资料作答，严禁编造用户未记录过的历史事实。\n"
            "2. 引用【检索到的历史资料】中的某条事实时，必须在对应位置使用方括号标注编号，"
            "如 [1] 或 [1][3]（仅用方括号加纯数字，不要写成【1】或[来源1]）。\n"
            "仅引用本轮资料和工具返回的 ref，引用内容必须由相应片段支持。无依据时不要标号，不要照抄历史轮次的编号。\n"
            "3. 若用户问的是通用技术/日常问题且历史资料未涉及，直接给出准确简洁的解答；"
            "若用户明确在查自己的历史记录但未命中，请如实说明未找到相关记载。\n"
            "4. 回答结构清晰、重点前置，使用简洁中文 Markdown，代码块请注明语言标签。"
        )
    else:
        system = (
            "你是「日迹 Daymark」的全局个人 AI 助手，擅长研发排障、写作梳理、代码与方案讨论。\n"
            "请用清晰、克制、结构化的中文 Markdown 作答，直接给结论与可执行步骤，代码块请注明语言标签。"
        )

    if page_context:
        system += f"\n当前用户所在界面：{page_context[:120]}"
    if retrieval.get("project_name"):
        system += f"\n当前限定项目范围：{retrieval['project_name']}"
    if memories:
        mem_lines = [f"- {m.get('text')}" for m in memories[:15] if m.get("text")]
        if mem_lines:
            system += "\n\n【用户长期偏好与背景记忆】\n" + "\n".join(mem_lines)

    messages: list[dict] = [{"role": "system", "content": system}]

    for turn in (history or [])[-8:]:
        role = str(turn.get("role") or "")
        content = str(turn.get("content") or "").strip()
        if role in ("user", "assistant") and content:
            if role == "assistant":
                # 不让旧轮编号在本轮指向另一份资料。
                content = re.sub(r"(?<![\\!a-zA-Z0-9_])\[[1-9][0-9]?\](?![\(:])", "", content)
            messages.append({"role": role, "content": content[:2000]})

    sections: list[str] = []
    if page_doc and page_doc.get("content"):
        sections.append(f"【当前正在查看的页面内容：{page_doc.get('label', '')}】\n{page_doc['content']}")
    if attachments:
        for att in attachments[:4]:
            if not isinstance(att, dict):
                continue
            if str(att.get("kind") or "").lower() == "image" or str(att.get("data_url") or "").startswith("data:image/"):
                continue
            aname = str(att.get("name") or "附件")[:120]
            atext = redact_secrets(str(att.get("text") or ""))[:6000]
            if atext:
                sections.append(f"【用户附带文件：{aname}】\n{atext}")
    if use_history:
        ctx = str(retrieval.get("context") or "").strip()
        if ctx:
            sections.append(
                f"【检索到的历史资料（共 {len(retrieval.get('citations') or [])} 条）】\n{ctx}"
            )
        elif not sections and not attachments:
            sections.append("【检索到的历史资料】\n（本次在所选范围的本机历史记录中未命中相关片段）")

    if sections:
        user_msg = "\n\n".join(sections) + f"\n\n【用户问题】\n{question}"
    else:
        user_msg = question

    content = build_multimodal_user_content(user_msg, attachments, include_files=False)
    messages.append({"role": "user", "content": content})
    return messages
