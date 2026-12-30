"""媒体与二进制文件预览解析器：EXIF / RAW / HEIF / FFmpeg 探测与缩略图 / 目录概览 / PE 与 Hex。"""
from __future__ import annotations

from collections import OrderedDict
from datetime import datetime, timezone
import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading

from .preview_common import (
    HEX_WINDOW_BYTES,
    PreviewExtraError,
    _NO_WINDOW,
    _decode_bytes,
    log,
)

_MEDIA_SHEET_CACHE: OrderedDict = OrderedDict()
_MEDIA_SHEET_LOCK = threading.Lock()
_MEDIA_SHEET_MAX_ITEMS = 16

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
