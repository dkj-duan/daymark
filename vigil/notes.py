"""笔记附件：内容寻址存储（sha256 即身份）与摄取流水线。

- ingest_*()：流式 hash → 命中即去重（refs++，零流量）→ os.replace 落到
  notes/files/<aa>/<bb>/<sha><ext> → 建/补 blob 行。2GB 视频全程不整读进内存。
- 同一份数据目录只有一个事实来源：DB 存相对路径，取文件时 safe_abspath 做越界防护。
- 云同步相关（上传/下载队列）在 vigil/sync.py，这里只管"字节怎么进本地库"。
"""
import hashlib
import logging
import mimetypes
import os
import re
import threading

from .clipboard import VIDEO_EXTS

log = logging.getLogger("vigil.notes")
attachment_import_lock = threading.RLock()  # 摄取到关联之间，孤儿清理不能抢先删掉文件。

NOTE_FILE_MAX = 2 * 1024 * 1024 * 1024        # 单附件上限 2GiB（流量费的大头由拉取侧控制）
AUTO_IMAGE_PULL_MAX = 20 * 1024 * 1024        # 图片自动补拉上限，超过/视频都要手动
HASH_CHUNK = 4 * 1024 * 1024
WEBP_MIN_BYTES = 512 * 1024                   # 大图阈值：超过才默认转 WebP，小图转了没收益
WEBP_MAX_BYTES = 64 * 1024 * 1024             # 超大图解码占内存，罕见，不转
WEBP_QUALITY = 75                             # 有损压缩质量；尺寸像素一律保持原图不变

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg", ".ico", ".avif"}

_TMP_NAME_RE = re.compile(r"^[A-Za-z0-9._\-]{1,120}$")


def data_dir_of(storage) -> str:
    """数据目录 = SQLite 库所在目录。"""
    return os.path.dirname(os.path.abspath(storage.path))


def safe_abspath(base_dir: str, rel: str) -> str:
    """数据目录内相对路径 -> 绝对路径；越界（路径穿越）返回空串。"""
    rel = (rel or "").replace("\\", "/").lstrip("/")
    base = os.path.abspath(base_dir)
    full = os.path.abspath(os.path.join(base, rel))
    return full if full.startswith(base + os.sep) else ""


def blob_rel_path(sha256: str, ext: str) -> str:
    """notes/files/<aa>/<bb>/<sha><ext>：无扩展名约定俗成的前缀分桶。"""
    ext = sanitize_ext(ext)
    return f"notes/files/{sha256[:2]}/{sha256[2:4]}/{sha256}{ext}"


def sanitize_ext(ext: str) -> str:
    ext = (ext or "").strip().lower()
    if not ext:
        return ""
    if not ext.startswith("."):
        ext = "." + ext
    ext = re.sub(r"[^a-z0-9.]", "", ext)
    return ext[:10] if ext != "." else ""


def ext_of(name: str) -> str:
    return os.path.splitext(str(name or ""))[1]


def sniff_mime(head: bytes, name: str = "") -> str:
    """常见格式的魔数识别，认不出再按扩展名猜。"""
    head = head or b""
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"%PDF"):
        return "application/pdf"
    if head[:4] == b"\x1aE\xdf\xa3":
        return "video/webm"
    if head[4:8] == b"ftyp":
        return "video/quicktime" if head[8:10] == b"qt" else "video/mp4"
    if head[:3] == b"ID3" or head[:2] == b"\xff\xfb":
        return "audio/mpeg"
    if head[:2] == b"PK":
        return "application/zip"
    return mimetypes.guess_type(str(name or ""))[0] or "application/octet-stream"


def kind_of(name: str, mime: str = "") -> str:
    """image / video / file：图片按扩展名+mime，视频以扩展名优先（.rmvb 之类 mime 猜不出）。"""
    ext = ext_of(name).lower()
    if ext in VIDEO_EXTS or str(mime or "").startswith("video/"):
        return "video"
    if ext in IMAGE_EXTS or str(mime or "").startswith("image/"):
        return "image"
    return "file"


def hash_file(path: str, chunk: int = HASH_CHUNK) -> str:
    """流式 sha256：4MB 一块，2GB 文件内存占用恒定。"""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            block = f.read(chunk)
            if not block:
                break
            h.update(block)
    return h.hexdigest()


def blob_abspath(storage, rel_or_blob) -> str:
    rel = rel_or_blob["rel_path"] if isinstance(rel_or_blob, dict) else rel_or_blob
    return safe_abspath(data_dir_of(storage), rel)


def orphan_stats(storage) -> dict:
    """本机未引用附件的数量与体积，供设置页展示。"""
    rows = storage.unreferenced_blobs()
    return {"count": len(rows), "bytes": sum(int(r["size"] or 0) for r in rows)}


def purge_orphans(storage) -> dict:
    """清掉本机 refs 归零的附件字节与 blob 行——只动本机，云端对象一个不碰。

    同一份内容日后从别的设备同步回来时 ensure_blob 会重新建行，远端键由
    sha256 推出来，不依赖这里被删掉的行，所以清完不会让云端变成孤儿。
    """
    freed, removed = 0, []
    # 防止扫描后、删文件前，另一线程恢复笔记或重新引用同一附件。
    with attachment_import_lock, storage._lock:
        for r in storage.unreferenced_blobs():
            path = blob_abspath(storage, r)
            try:
                if path and os.path.isfile(path):
                    freed += os.path.getsize(path)
                    os.remove(path)
            except OSError:
                log.exception("删除未引用附件失败：%s", path)
                continue          # 文件没删成就别把行也删了，否则下次再也扫不到
            removed.append(r["sha256"])
        return {"count": storage.delete_blobs(removed), "bytes": freed}


def tmp_dir(storage) -> str:
    d = os.path.join(data_dir_of(storage), "notes", "tmp")
    os.makedirs(d, exist_ok=True)
    return d


def md_excerpt(body: str, limit: int = 160) -> str:
    """正文摘要：剥掉 Markdown 语法记号（#/列表/粗体/行内码/链接/表格…），
    卡片上展示纯文本；剥完为空（如整篇是代码块）就回退原文截断。"""
    s = str(body or "")
    s = re.sub(r"```.*?```", " ", s, flags=re.S)           # 围栏代码块整体跳过
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", s)            # 图片
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)         # 链接只留文字
    s = re.sub(r"^[ \t]*#{1,6}[ \t]+", "", s, flags=re.M)  # 标题
    s = re.sub(r"^[ \t]*[-*+][ \t]+", "", s, flags=re.M)   # 无序列表
    s = re.sub(r"^[ \t]*\d+[.)][ \t]+", "", s, flags=re.M)  # 有序列表
    s = re.sub(r"^[ \t]*>[ \t]?", "", s, flags=re.M)       # 引用
    s = re.sub(r"^[ \t]*[-*_]{3,}[ \t]*$", "", s, flags=re.M)  # 分隔线
    s = re.sub(r"^\s*\|[-: |]+\|\s*$", "", s, flags=re.M)  # 表格分隔行
    s = s.replace("|", " ")
    s = re.sub(r"\*\*([^*]*)\*\*", r"\1", s)               # 粗体
    s = re.sub(r"\*([^*\n]+)\*", r"\1", s)                 # 斜体
    s = re.sub(r"`([^`]*)`", r"\1", s)                     # 行内码
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{2,}", "\n", s).strip()
    return s[:limit] or str(body or "")[:limit]


def _webp_eligible(path: str, name: str = "") -> bool:
    """大图转 WebP 的门槛：PNG/JPG 且体积在阈值内。
    GIF（可能动图，转了会丢帧）、WebP（已是目标格式）及其余类型不动。"""
    try:
        size = os.path.getsize(path)
    except OSError:
        return False
    if not (WEBP_MIN_BYTES <= size <= WEBP_MAX_BYTES):
        return False
    with open(path, "rb") as f:
        mime = sniff_mime(f.read(64), name)
    return mime in ("image/png", "image/jpeg")


def _convert_webp_inplace(tmp_path: str, name: str) -> str:
    """把 tmp 里的 PNG/JPG 转成 WebP：**只压体积，尺寸像素保持原图不变**。
    转换产物先写兄弟临时文件、成功才 replace 回去；任何失败保留原字节原样。
    返回（可能更新扩展名的）文件名。"""
    from PIL import Image
    out = f"{tmp_path}.webp"
    try:
        with Image.open(tmp_path) as im:
            kw = {"exif": im.info["exif"]} if im.info.get("exif") else {}
            im.save(out, "WEBP", quality=WEBP_QUALITY, method=6, **kw)  # method=6 最优压缩
        os.replace(out, tmp_path)
    except Exception:
        log.exception("图片转 WebP 失败，保留原图：%s", name)
        try:
            if os.path.isfile(out):
                os.remove(out)
        except OSError:
            pass
        return name
    root, _ = os.path.splitext(name or "")
    return f"{root or 'image'}.webp"


def ingest_tmp(storage, tmp_path: str, name: str = "", convert_images=True) -> tuple:
    """把 app.py 流式落盘的临时文件收进库：hash -> 去重 -> os.replace 归位。
    返回 (blob_dict, created)。tmp 是服务自己写的临时文件，replace 搬走没有副作用。"""
    name = os.path.basename(str(name or ""))[:255]
    if convert_images and _webp_eligible(tmp_path, name):
        name = _convert_webp_inplace(tmp_path, name)
    size = os.path.getsize(tmp_path)
    sha = hash_file(tmp_path)
    exist = storage.get_blob(sha)
    ext = sanitize_ext(ext_of(name))
    with open(tmp_path, "rb") as f:
        head = f.read(64)
    mime = sniff_mime(head, name)
    rel = blob_rel_path(sha, ext)
    full = safe_abspath(data_dir_of(storage), rel)
    if exist and exist["rel_path"]:
        rel = exist["rel_path"]
        full = safe_abspath(data_dir_of(storage), rel)
    if not full:
        raise ValueError("附件路径无效")
    if not os.path.isfile(full):
        os.makedirs(os.path.dirname(full), exist_ok=True)
        os.replace(tmp_path, full)   # 已登记但缺字节时也要恢复文件
    blob = storage.ensure_blob(sha, size=size, mime=mime, ext=ext, rel_path=rel,
                               download_state="present")
    if blob["download_state"] != "present":
        storage.set_blob_download(sha, "present")
        blob = storage.get_blob(sha)
    if os.path.isfile(tmp_path):
        try:
            os.remove(tmp_path)   # 命中去重时 tmp 还在，清掉
        except OSError:
            pass
    created = exist is None
    log.info("附件入库 %s %s（%s，%s 字节）", sha[:12], name or "(未命名)",
             "新建" if created else "已存在", size)
    return blob, created


def ingest_bytes(storage, data: bytes, name: str = "", convert_images=True) -> tuple:
    """内存里的小文件（测试 / 桥接口）：先落 tmp 再走统一管道。"""
    import uuid
    tmp = os.path.join(tmp_dir(storage), f"up-{uuid.uuid4().hex}.part")
    with open(tmp, "wb") as f:
        f.write(data)
    return ingest_tmp(storage, tmp, name, convert_images=convert_images)


def ingest_path(storage, path: str, name: str = None) -> tuple:
    """桌面端原生选文件直读磁盘：hash 直接读原文件，归位只做一次拷贝，
    全程不整读进内存，也不动用户的原始文件（绝不能把用户文件搬走）。"""
    import shutil
    path = str(path or "")
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    name = os.path.basename(name or path)
    size = os.path.getsize(path)
    if size > NOTE_FILE_MAX:
        raise ValueError(f"文件 {size / (1024**3):.2f}GB 超过单附件上限 2GB")
    if _webp_eligible(path, name):
        # 大图转 WebP：复制到服务自己的 tmp 上转换再走统一管道，用户原文件一个字节不动
        import uuid
        tmp = os.path.join(tmp_dir(storage), f"cv-{uuid.uuid4().hex}.part")
        shutil.copyfile(path, tmp)
        name = _convert_webp_inplace(tmp, name)
        return ingest_tmp(storage, tmp, name)
    sha = hash_file(path)
    exist = storage.get_blob(sha)
    ext = sanitize_ext(ext_of(name))
    with open(path, "rb") as f:
        head = f.read(64)
    mime = sniff_mime(head, name)
    rel = blob_rel_path(sha, ext)
    full = safe_abspath(data_dir_of(storage), rel)
    if not exist or not exist["rel_path"]:
        os.makedirs(os.path.dirname(full), exist_ok=True)
        if not os.path.isfile(full):
            shutil.copyfile(path, full)
    blob = storage.ensure_blob(sha, size=size, mime=mime, ext=ext, rel_path=rel,
                               download_state="present")
    return blob, exist is None


def attach_to_note(storage, note_uid: str, blob: dict, name: str = "",
                   position: int = 0) -> dict:
    """blob 挂到笔记上成为附件（去重键 note_uid+sha256）。"""
    kind = kind_of(name or blob.get("ext") or "", blob.get("mime") or "")
    return storage.add_attachment(
        note_uid, blob["sha256"], kind=kind,
        name=name or (f"file{blob.get('ext') or ''}"),
        position=position if position is not None else 0)


def queue_policy_for(storage, sha256: str, size: int,
                     limit_bytes: int = AUTO_IMAGE_PULL_MAX) -> str:
    """同步合并后新 blob 的补拉策略：小图自动 pending，其余（大图/视频/文件）missing 等手动。"""
    with storage._lock:
        row = storage._db.execute(
            "SELECT GROUP_CONCAT(DISTINCT kind) AS kinds FROM attachments "
            "WHERE sha256 = ?", (sha256,)).fetchone()
        # 倒数日封面也是图片：没有 attachment 行，不单独判一次就会被当成
        # "非图片"→ missing，换设备后封面永远要手动拉（2026-10-17 发现并补上）
        cover = storage._db.execute(
            "SELECT COUNT(*) AS n FROM countdowns WHERE cover_sha = ? AND deleted_at IS NULL",
            (sha256,)).fetchone()
    kinds = set((row["kinds"] or "").split(",")) if row and row["kinds"] else set()
    if cover and cover["n"]:
        kinds.add("image")
    if "image" in kinds and size and size <= limit_bytes:
        return "pending"
    if "image" in kinds:
        return "missing"   # 大图也不自动拉，省下行费
    return "missing"


def cleanup_tmp(storage, max_age_ms: int = 24 * 3600_000) -> int:
    """清掉上传中断残留的临时分片（>24h）。"""
    import time
    now = time.time() * 1000
    n = 0
    d = os.path.join(data_dir_of(storage), "notes", "tmp")
    if not os.path.isdir(d):
        return 0
    for fn in os.listdir(d):
        p = os.path.join(d, fn)
        try:
            if now - os.path.getmtime(p) > max_age_ms:
                os.remove(p)
                n += 1
        except OSError:
            pass
    return n
