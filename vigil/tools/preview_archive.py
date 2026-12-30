"""压缩包与帮助文档预览解析器：RAR / ZIP 文件名解码 / CHM / 压缩包内文件暂存与读取。"""
from __future__ import annotations

import atexit
import base64
from collections import OrderedDict
import html as html_lib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import threading
import zipfile

from .preview_common import (
    ARCHIVE_ENTRY_IMG_MAX,
    ARCHIVE_ENTRY_TEXT_MAX,
    PreviewExtraError,
    _NO_WINDOW,
    _decode_bytes,
    log,
)
from .preview_media import _detect_magic, _format_hex_lines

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


