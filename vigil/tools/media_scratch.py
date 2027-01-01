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
AUDIO_CAPACITY = 8 * 1024**3
WAVE_CAPACITY = 64 * 1024**2
_LOCK = threading.RLock()
_FRAMES = threading.BoundedSemaphore(2)
_ACTIVE = {}
log = logging.getLogger(__name__)


def _prune(root, limit, needed, protected):
    now = time.time()
    entries = []
    total = sum(size for folder, size in _ACTIVE.items() if folder.parent == root)
    for folder in root.iterdir():
        if not folder.is_dir() or folder in _ACTIVE:
            continue
        stamp = folder.stat().st_mtime
        size = sum(file.stat().st_size for file in folder.iterdir() if file.is_file())
        total += size
        if folder not in protected:
            entries.append((stamp, folder, size))
    for stamp, folder, size in sorted(entries):
        if now - stamp < TTL and total + needed <= limit:
            break
        try:
            shutil.rmtree(folder)
        except OSError:
            log.debug("无法回收媒体临时目录 %s", folder, exc_info=True)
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
    path = Path(path)
    root = Path(root).resolve()
    if path.parent.parent == root:
        with _LOCK:
            if path.is_file():
                os.utime(path.parent, None)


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


def cleanup(tmp, protected=(), audio_outputs=()):
    """Scheduled cleanup also runs when neither media editor is open."""
    limits = {"vigil-import": IMPORT_CAPACITY, "video-frames": FRAME_CAPACITY,
              "audio-results": AUDIO_CAPACITY, "audio-waves": WAVE_CAPACITY}
    protected_folders = {Path(path).resolve().parent for path in protected}
    protected_folders.update(Path(path).resolve() for path in audio_outputs)
    with _LOCK:
        for name, limit in limits.items():
            root = (Path(tmp) / name).resolve()
            if root.is_dir():
                _prune(root, limit, 0, protected_folders)
