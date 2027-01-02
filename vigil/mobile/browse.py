"""手机伴侣授权目录只读浏览（M19）：严格白名单、防穿越、防敏感文件泄露。

安全底线：
1. 仅允许访问用户在电脑端显式加入 `mobile.browse_roots` 白名单的目录；
2. 硬拦截系统目录（Windows / Program Files / ProgramData）、磁盘根目录、敏感凭据目录
   （.ssh / .gnupg / .aws / AppData 浏览器与 DPAPI 凭据）以及日迹自身数据目录（含 vigil.db）；
3. 所有子路径均经 Path.resolve() 校验 is_relative_to(root)，彻底杜绝 .. 与符号链接越界；
4. 严格只读：绝不提供写入、改名或删除接口，并自动过滤私钥 / .env / 密钥库等敏感文件名。
"""
from __future__ import annotations

import hashlib
import io
import os
import threading
from collections import OrderedDict
from pathlib import Path

MAX_BROWSE_ROOTS = 12
MAX_LIST_ITEMS = 200
MAX_TEXT_PREVIEW_BYTES = 128 * 1024

_IMAGE_PREVIEW_EXTS = frozenset({
    ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".ico",
})
_TEXT_PREVIEW_EXTS = frozenset({
    ".txt", ".md", ".markdown", ".json", ".log", ".csv", ".tsv",
    ".yml", ".yaml", ".toml", ".ini", ".cfg", ".conf", ".properties",
    ".xml", ".html", ".htm", ".css", ".scss", ".less",
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs",
    ".kt", ".kts", ".java", ".go", ".rs", ".c", ".h", ".cpp", ".hpp", ".cs",
    ".sh", ".bash", ".ps1", ".bat", ".cmd", ".sql", ".gradle", ".dockerfile",
})
_THUMB_CACHE_LOCK = threading.Lock()
_THUMB_CACHE: OrderedDict[tuple[str, int, int, int], tuple[bytes, str, str]] = OrderedDict()
_THUMB_CACHE_MAX = 160

_BLOCKED_DIR_NAMES = frozenset({
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "system volume information",
    "$recycle.bin",
    "recovery",
    "perflogs",
    ".ssh",
    ".gnupg",
    ".aws",
    ".kube",
    ".azure",
    ".docker",
})

_BLOCKED_FILE_NAMES = frozenset({
    "id_rsa",
    "id_ed25519",
    "id_ecdsa",
    "id_dsa",
    "known_hosts",
    "authorized_keys",
    "vigil.db",
    "vigil.db-wal",
    "vigil.db-shm",
    "signing.properties",
    "desktop.ini",
    "thumbs.db",
    "ntuser.dat",
    ".env",
    ".env.local",
    ".env.production",
    ".netrc",
    "credentials",
})

_BLOCKED_FILE_EXTS = frozenset({
    ".jks",
    ".keystore",
    ".p12",
    ".pfx",
    ".pem",
    ".key",
    ".kdbx",
    ".ppk",
})


def _norm(p: Path) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def is_sensitive_root(raw_path: str, *, data_dir: str = "") -> tuple[bool, str]:
    """校验目录是否允许加入手机端只读白名单。返回 (是否敏感被拦截, 原因)。"""
    text = str(raw_path or "").strip()
    if not text:
        return True, "目录路径不能为空"
    try:
        p = Path(text).expanduser().resolve()
    except OSError as exc:
        return True, f"无法解析目录路径：{exc}"
    if not p.exists() or not p.is_dir():
        return True, "目录不存在或不是文件夹"

    # 禁止整个磁盘根目录（如 C:\ / D:\）
    if p.parent == p:
        return True, "出于安全考虑，不能授权整个磁盘根目录，请选择具体子目录（如桌面或下载）"

    # 禁止系统目录与常见敏感目录
    lower_parts = [part.lower() for part in p.parts]
    for part in lower_parts[1:]:
        if part in _BLOCKED_DIR_NAMES:
            return True, f"禁止授权系统或敏感凭据目录：{part}"
    if "appdata" in lower_parts:
        return True, "禁止授权 AppData 系统应用数据目录"

    # 禁止日迹自身数据目录（内含加密库与配置）
    if data_dir:
        try:
            d = Path(data_dir).resolve()
            if p == d or p.is_relative_to(d) or d.is_relative_to(p):
                return True, "禁止授权包含日迹应用数据目录的路径"
        except OSError:
            pass

    return False, ""


def is_sensitive_filename(name: str) -> bool:
    low = str(name or "").strip().lower()
    if not low:
        return True
    if low in _BLOCKED_FILE_NAMES:
        return True
    if low.startswith(".env."):
        return True
    ext = os.path.splitext(low)[1]
    if ext in _BLOCKED_FILE_EXTS:
        return True
    return False


def sanitize_roots(raw_roots, *, data_dir: str = "") -> list[dict]:
    """整理合法白名单目录列表，附稳定索引 id 与展示名。"""
    out: list[dict] = []
    seen: set[str] = set()
    if not isinstance(raw_roots, list):
        return out
    for raw in raw_roots:
        if len(out) >= MAX_BROWSE_ROOTS:
            break
        path_str = raw.get("path") if isinstance(raw, dict) else raw
        label_str = raw.get("name") if isinstance(raw, dict) else ""
        blocked, _ = is_sensitive_root(str(path_str or ""), data_dir=data_dir)
        if blocked:
            continue
        resolved = Path(str(path_str)).expanduser().resolve()
        key = _norm(resolved)
        if key in seen:
            continue
        seen.add(key)
        name = str(label_str or resolved.name or str(resolved)).strip()[:60]
        out.append({
            "id": str(len(out)),
            "name": name,
            "path": str(resolved),
        })
    return out


def resolve_entry(roots: list[dict], root_id: str, rel: str = "") -> tuple[dict, Path, str]:
    """解析 (root_id, rel) 为绝对 Path，强制限制在授权目录内且防符号链接逃逸。"""
    rid = str(root_id or "").strip()
    root = next((r for r in roots if r["id"] == rid), None)
    if root is None:
        raise ValueError("授权目录不存在或已被移除")
    base = Path(root["path"]).resolve()
    clean_rel = str(rel or "").replace("\\", "/").strip("/")
    if not clean_rel:
        return root, base, ""
    parts = [seg for seg in clean_rel.split("/") if seg and seg != "."]
    if any(seg == ".." for seg in parts):
        raise PermissionError("路径包含非法越界段")
    target = (base.joinpath(*parts)).resolve()
    if target != base and not target.is_relative_to(base):
        raise PermissionError("拒绝访问授权目录之外的路径")
    # 拦截路径中任何敏感目录或敏感文件名
    for seg in target.relative_to(base).parts:
        if seg.lower() in _BLOCKED_DIR_NAMES:
            raise PermissionError("拒绝访问敏感系统子目录")
    if target.is_file() and is_sensitive_filename(target.name):
        raise PermissionError("出于安全策略，该敏感文件不可通过手机端读取")
    norm_rel = "/".join(target.relative_to(base).parts)
    return root, target, norm_rel


def list_directory(roots: list[dict], root_id: str, rel: str = "", query: str = "", limit: int = 120) -> dict:
    root, target, norm_rel = resolve_entry(roots, root_id, rel)
    if not target.exists() or not target.is_dir():
        raise FileNotFoundError("目录不存在")

    q = str(query or "").strip().lower()
    cap = max(1, min(MAX_LIST_ITEMS, int(limit or 120)))
    base = Path(root["path"]).resolve()

    dirs: list[dict] = []
    files: list[dict] = []
    try:
        entries = list(os.scandir(target))
    except PermissionError as exc:
        raise PermissionError(f"无权读取该目录：{exc}") from exc

    for ent in entries:
        name = ent.name
        if not name or name.startswith("~$"):
            continue
        if q and q not in name.lower():
            continue
        try:
            resolved = Path(ent.path).resolve()
            if not resolved.is_relative_to(base):
                continue
            is_dir = ent.is_dir(follow_symlinks=False)
            if is_dir:
                if name.lower() in _BLOCKED_DIR_NAMES:
                    continue
                st = ent.stat(follow_symlinks=False)
                dirs.append({
                    "name": name,
                    "rel": f"{norm_rel}/{name}" if norm_rel else name,
                    "is_dir": True,
                    "size": 0,
                    "mtime_ms": int(st.st_mtime * 1000),
                    "ext": "",
                })
            elif ent.is_file(follow_symlinks=False):
                if is_sensitive_filename(name):
                    continue
                st = ent.stat(follow_symlinks=False)
                files.append({
                    "name": name,
                    "rel": f"{norm_rel}/{name}" if norm_rel else name,
                    "is_dir": False,
                    "size": int(st.st_size),
                    "mtime_ms": int(st.st_mtime * 1000),
                    "ext": os.path.splitext(name)[1].lstrip(".").upper()[:8],
                })
        except OSError:
            continue

    dirs.sort(key=lambda x: x["name"].lower())
    files.sort(key=lambda x: x["mtime_ms"], reverse=True)
    combined = (dirs + files)[:cap]
    parent_rel = "/".join(norm_rel.split("/")[:-1]) if "/" in norm_rel else ""

    return {
        "ok": True,
        "root": {"id": root["id"], "name": root["name"]},
        "rel": norm_rel,
        "parent_rel": parent_rel if norm_rel else None,
        "total": len(dirs) + len(files),
        "truncated": (len(dirs) + len(files)) > cap,
        "items": combined,
    }


def render_image_preview(
    roots: list[dict],
    root_id: str,
    rel: str,
    *,
    max_side: int = 360,
) -> tuple[bytes, str, str]:
    """为授权目录中的图片生成高速缩放预览/缩略图（带 160 项内存 LRU 与 ETag）。"""
    _root, target, _norm_rel = resolve_entry(roots, root_id, rel)
    if not target.is_file():
        raise FileNotFoundError("目标图片不存在")
    ext = target.suffix.lower()
    if ext not in _IMAGE_PREVIEW_EXTS:
        raise TypeError("该文件不是支持预览的图片格式")

    side = max(120, min(1920, int(max_side or 360)))
    st = target.stat()
    cache_key = (str(target), int(st.st_mtime_ns), int(st.st_size), side)
    with _THUMB_CACHE_LOCK:
        hit = _THUMB_CACHE.get(cache_key)
        if hit is not None:
            _THUMB_CACHE.move_to_end(cache_key)
            return hit

    try:
        from PIL import Image, ImageOps
    except ImportError as exc:
        raise RuntimeError("当前环境未安装 Pillow，无法生成图片预览") from exc

    with Image.open(target) as raw_img:
        img = ImageOps.exif_transpose(raw_img)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            bg = Image.new("RGB", img.size, (255, 255, 255))
            rgba = img.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[-1])
            img = bg
        elif img.mode != "RGB":
            img = img.convert("RGB")

        if max(img.size) > side:
            img.thumbnail((side, side), Image.Resampling.LANCZOS)

        buf = io.BytesIO()
        quality = 84 if side >= 1000 else 78
        img.save(buf, format="JPEG", quality=quality)
        data = buf.getvalue()

    etag_raw = f"{target}|{st.st_mtime_ns}|{st.st_size}|{side}".encode("utf-8")
    etag = '"' + hashlib.sha256(etag_raw).hexdigest()[:24] + '"'
    result = (data, "image/jpeg", etag)
    with _THUMB_CACHE_LOCK:
        _THUMB_CACHE[cache_key] = result
        _THUMB_CACHE.move_to_end(cache_key)
        while len(_THUMB_CACHE) > _THUMB_CACHE_MAX:
            _THUMB_CACHE.popitem(last=False)
    return result


def read_text_preview(
    roots: list[dict],
    root_id: str,
    rel: str,
    *,
    max_bytes: int = MAX_TEXT_PREVIEW_BYTES,
) -> dict:
    """只读读取授权目录内文本/代码文件前 N 字节用于手机端内联预览。"""
    _root, target, norm_rel = resolve_entry(roots, root_id, rel)
    if not target.is_file():
        raise FileNotFoundError("目标文件不存在")
    ext = target.suffix.lower()
    if ext not in _TEXT_PREVIEW_EXTS:
        raise TypeError("该文件类型暂不支持文本预览")

    cap = max(4096, min(MAX_TEXT_PREVIEW_BYTES, int(max_bytes or MAX_TEXT_PREVIEW_BYTES)))
    st = target.stat()
    size = int(st.st_size)
    with open(target, "rb") as f:
        raw = f.read(cap + 1)
    truncated = len(raw) > cap
    if truncated:
        raw = raw[:cap]

    if b"\x00" in raw[:4096]:
        raise TypeError("检测到二进制内容，请直接下载查看")

    text = None
    for enc in ("utf-8", "utf-8-sig", "gb18030"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        text = raw.decode("utf-8", errors="replace")

    return {
        "ok": True,
        "name": target.name,
        "rel": norm_rel,
        "ext": ext.lstrip(".").upper()[:12],
        "size": size,
        "truncated": truncated,
        "lines": text.count("\n") + (1 if text else 0),
        "text": text,
    }
