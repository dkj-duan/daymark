"""Bounded, disposable video and audio imports and video contact sheets."""
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import shutil
import threading
import time
import uuid

from . import video_tools as video
from .media_preview_work import shared_preview

TTL = 24 * 3600
IMPORT_CAPACITY = 16 * 1024**3
FRAME_CAPACITY = 256 * 1024**2
THUMB_CAPACITY = 256 * 1024**2
AUDIO_CAPACITY = 8 * 1024**3
WAVE_CAPACITY = 64 * 1024**2
_LOCK = threading.RLock()
_FRAMES = threading.BoundedSemaphore(2)
_THUMBS = threading.BoundedSemaphore(4)
_ACTIVE = {}
log = logging.getLogger(__name__)


_AUDIO_SHARED_BUCKETS = frozenset({"imports", "ncm"})


def _prune(root, limit, needed, protected, *, per_file_buckets=(), protected_files=()):
    now = time.time()
    entries = []
    total = sum(size for folder, size in _ACTIVE.items() if folder.parent == root)
    for folder in root.iterdir():
        if not folder.is_dir() or folder in _ACTIVE:
            continue
        if folder.name in per_file_buckets:
            for file in folder.iterdir():
                if not file.is_file():
                    continue
                stat = file.stat()
                total += stat.st_size
                if file.resolve() not in protected_files:
                    entries.append((stat.st_mtime, file, stat.st_size))
            continue
        stamp = folder.stat().st_mtime
        size = sum(file.stat().st_size for file in folder.iterdir() if file.is_file())
        total += size
        if folder not in protected:
            entries.append((stamp, folder, size))
    for stamp, target, size in sorted(entries):
        if now - stamp < TTL and total + needed <= limit:
            break
        try:
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink(missing_ok=True)
        except OSError:
            log.debug("无法回收媒体临时文件 %s", target, exc_info=True)
        else:
            total -= size
    return total + needed <= limit


@contextmanager
def import_file(root, name, size, protected=()):
    root = Path(root).resolve()
    with _LOCK:
        root.mkdir(parents=True, exist_ok=True)
        if not _prune(root, IMPORT_CAPACITY, size, {Path(path).parent for path in protected}):
            raise video.VideoToolsError(507, "视频和音频导入缓存已满，请等待任务完成")
        folder = root / uuid.uuid4().hex
        folder.mkdir()
        _ACTIVE[folder] = size
    try:
        yield folder / name
    except Exception:
        try:
            shutil.rmtree(folder)
        except OSError:
            log.debug("无法清理导入残留 %s", folder, exc_info=True)
        raise
    finally:
        with _LOCK:
            del _ACTIVE[folder]


def touch_source(root, path):
    path = Path(path).resolve()
    root = Path(root).resolve()
    if path.parent.parent == root:
        with _LOCK:
            if path.is_file():
                os.utime(path, None)
                if path.parent.name not in _AUDIO_SHARED_BUCKETS:
                    os.utime(path.parent, None)


def read_wave_cache(root, version):
    root = Path(root).resolve()
    folder = root / version
    cache_file = folder / "peaks.json"
    with _LOCK:
        if not cache_file.is_file():
            return None
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            os.utime(folder, None)
            return data
        except (OSError, ValueError):
            log.debug("读取磁盘波形缓存失败 %s", cache_file, exc_info=True)
            return None


def write_wave_cache(root, version, payload):
    root = Path(root).resolve()
    folder = root / version
    raw = json.dumps(payload, separators=(",", ":"))
    with _LOCK:
        root.mkdir(parents=True, exist_ok=True)
        _ACTIVE[folder] = len(raw)
        folder.mkdir(exist_ok=True)
    part = folder / f"{uuid.uuid4().hex}.part"
    try:
        part.write_text(raw, encoding="utf-8")
        os.replace(part, folder / "peaks.json")
    except OSError:
        log.debug("写入磁盘波形缓存失败 %s", folder / "peaks.json", exc_info=True)
    finally:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            log.debug("无法清理波形临时文件 %s", part, exc_info=True)
        with _LOCK:
            _ACTIVE.pop(folder, None)
            if folder.is_dir():
                os.utime(folder, None)
            _prune(root, WAVE_CAPACITY, 0, {folder})


def frames(root, source, count):
    root = Path(root).resolve()
    stat = os.stat(source)
    key = hashlib.sha256(json.dumps([source, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, count]).encode()).hexdigest()
    folder = root / key
    return shared_preview(folder, lambda: _generate_frames(folder, source, count))


def _generate_frames(folder, source, count):
    root = folder.parent
    index = folder / "index.json"
    with _LOCK:
        root.mkdir(parents=True, exist_ok=True)
        if index.is_file():
            os.utime(folder, None)
            return json.loads(index.read_text(encoding="utf-8"))
    if not _FRAMES.acquire(timeout=5):
        raise video.VideoToolsError(503, "视频缩略图生成繁忙，请稍后重试")
    try:
        with _LOCK:
            if index.is_file():
                os.utime(folder, None)
                return json.loads(index.read_text(encoding="utf-8"))
            _ACTIVE[folder] = 0
            folder.mkdir(exist_ok=True)
        try:
            def store(ts, data):
                filename = f"{int(round(ts * 1000))}.jpg"
                (folder / filename).write_bytes(data)
                return f"/api/videos/frame-file?key={folder.name}&name={filename}"

            items = video.extract_frames(source, count=count, store=store)
            if items:
                index.write_text(json.dumps(items), encoding="utf-8")
            return items
        finally:
            with _LOCK:
                del _ACTIVE[folder]
                os.utime(folder, None)
                _prune(root, FRAME_CAPACITY, 0, {folder})
    finally:
        _FRAMES.release()


@contextmanager
def open_frame(root, key, name):
    folder = Path(root).resolve() / key
    with _LOCK:
        if time.time() - folder.stat().st_mtime >= TTL:
            raise FileNotFoundError(folder)
        stream = (folder / name).open("rb")
        os.utime(folder, None)
    with stream:
        yield stream


def file_thumb(root, source, size=256):
    """Return a disk-cached thumbnail (Path, mime) for a local image file."""
    root = Path(root).resolve()
    edge = max(64, min(640, int(size or 256)))
    stat = os.stat(source)
    key = hashlib.sha256(
        json.dumps(["thumb-v1", str(source), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, edge]).encode()
    ).hexdigest()
    folder = root / key
    return shared_preview(("file-thumb", folder), lambda: _generate_file_thumb(folder, source, edge))


def _generate_file_thumb(folder, source, edge):
    from PIL import Image, ImageOps

    root = folder.parent
    target = folder / "thumb.webp"
    with _LOCK:
        root.mkdir(parents=True, exist_ok=True)
        if target.is_file():
            os.utime(folder, None)
            return target, "image/webp"
    if not _THUMBS.acquire(timeout=10):
        raise OSError("缩略图生成繁忙，请稍后重试")
    try:
        with _LOCK:
            if target.is_file():
                os.utime(folder, None)
                return target, "image/webp"
            _ACTIVE[folder] = 0
            folder.mkdir(exist_ok=True)
        part = folder / f"{uuid.uuid4().hex}.part"
        try:
            with Image.open(source) as img:
                if getattr(img, "format", None) == "GIF":
                    img.seek(0)
                img.draft(img.mode, (edge * 2, edge * 2))
                img = ImageOps.exif_transpose(img)
                img.thumbnail((edge, edge), Image.Resampling.LANCZOS, reducing_gap=2)
                out = img if img.mode in ("RGB", "RGBA") else img.convert("RGBA" if "A" in img.getbands() else "RGB")
                out.save(part, format="WEBP", quality=80, method=0)
            os.replace(part, target)
            return target, "image/webp"
        finally:
            try:
                part.unlink(missing_ok=True)
            except OSError:
                log.debug("无法清理缩略图临时文件 %s", part, exc_info=True)
            with _LOCK:
                _ACTIVE.pop(folder, None)
                if folder.is_dir():
                    os.utime(folder, None)
                _prune(root, THUMB_CAPACITY, 0, {folder})
    finally:
        _THUMBS.release()


def cleanup(tmp, protected=(), audio_outputs=()):
    """Scheduled cleanup also runs when neither media editor is open."""
    limits = {"vigil-import": IMPORT_CAPACITY, "video-frames": FRAME_CAPACITY,
              "file-thumbs": THUMB_CAPACITY,
              "audio-results": AUDIO_CAPACITY, "audio-waves": WAVE_CAPACITY}
    protected_files = {Path(path).resolve() for path in protected}
    protected_folders = {path.parent for path in protected_files}
    protected_folders.update(Path(path).resolve() for path in audio_outputs)
    with _LOCK:
        for name, limit in limits.items():
            root = (Path(tmp) / name).resolve()
            if root.is_dir():
                buckets = _AUDIO_SHARED_BUCKETS if name == "audio-results" else ()
                _prune(root, limit, 0, protected_folders,
                       per_file_buckets=buckets, protected_files=protected_files)
