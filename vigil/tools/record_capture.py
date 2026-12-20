"""录屏采集核心：DXGI 桌面复制（ddagrab）优先、编码器按机器实测探测、分段落盘。

职责只有两件：① 探测「这台机器上哪条采集/编码链真的能跑」；② 把选择结果拼成
ffmpeg 参数。进程管理、UI、混流收尾都在 record_tools，别反着依赖。

依赖方向：record_tools → record_capture →（探测时）subprocess ffmpeg。

三条降级都是真踩出来的，不是理论风险：
- 老 ffmpeg 没有 ddagrab 滤镜 → 探测失败回落 gdigrab；
- 虚拟显示器驱动（Oray/Todesk 这类）不支持桌面复制 → 该输出探测失败，只把
  能用它的显示器走 ddagrab；
- NVENC 驱动版本不够（实测 RTX 2060 + 驱动 API 13.0 对 ffmpeg 9 要求的 13.1）
  → 编码器探测失败，用 libx264。
探测一律「跑一帧看结果」，不看版本号猜；任何一次探测失败都不许让录制起不来。
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import time

log = logging.getLogger("vigil.record")

# 探测用缩略图：16x8 的 BGRA 裸帧（512 字节）足够区分两块同分辨率屏
_THUMB_SCALE = 16
_THUMB_H = 8
_PROBE_TIMEOUT = 20
# 硬件编码器候选：都输出 H.264，Windows 自带播放器直接能放
_HW_ENCODERS = ("h264_nvenc", "h264_amf", "h264_qsv")
_COMPACT_ENCODERS = ("av1_nvenc", "hevc_nvenc")
_NVENC = ("h264_nvenc", *_COMPACT_ENCODERS)
_SOFT_ENCODER = "libx264"
# 画质档：软件档给 crf；NVENC 给 cq（恒定质量，等价 x264 的 CRF——ShadowPlay
# 观感的关键：静止桌面不浪费码、快速滚动不欠码）；AMD/Intel 硬件档给码率
# （bps）——这两家对恒定质量的支持参差，码率是最大公约数。
# 2026-10 提档 + 新增极致档：屏幕内容以文字边缘/纯色块为主，crf/cq 23 在
# 文字边缘有可感知蚊噪，21 是体积与清晰的甜点位；high 到 18；ultra 到
# 16/17（x264 用 medium 压缩效率更好，现代桌面 CPU 实时跟得上，弱机别选）。
_QUALITY = {
    "fast": {"preset": "veryfast", "crf": 26, "cq": 28, "bitrate": 6_000_000},
    "balanced": {"preset": "veryfast", "crf": 21, "cq": 23, "bitrate": 12_000_000},
    "high": {"preset": "fast", "crf": 18, "cq": 20, "bitrate": 20_000_000},
    "ultra": {"preset": "medium", "crf": 16, "cq": 17, "bitrate": 28_000_000},
}
MIN_SEGMENT_SEC = 5
DEFAULT_SEGMENT_SEC = 300


def _run(args: list[str], binary_stdout: bool = False):
    """跑一条 ffmpeg：返回 (returncode, stdout_bytes, stderr_text)。超时按失败算。"""
    try:
        proc = subprocess.run(
            args, capture_output=True, timeout=_PROBE_TIMEOUT,
            creationflags=0x08000000 if os.name == "nt" else 0)
    except subprocess.TimeoutExpired:
        return 124, b"", "探测超时"
    except OSError as e:
        return 127, b"", str(e)
    out = proc.stdout if binary_stdout else b""
    return proc.returncode, out, (proc.stderr or b"").decode("utf-8", "replace")


def _ffmpeg(ffmpeg: str, *args: str) -> list[str]:
    return [ffmpeg, "-hide_banner", "-loglevel", "error", *args]


# ---------------- 采集源描述 ----------------

def ddagrab_source(output_idx: int, offset_x: int, offset_y: int,
                   w: int, h: int) -> dict:
    """宽高一律偶数化：显存直达路径不过软件滤镜，没有 crop=trunc(iw/2)*2
    兜底，而 NVENC 的 yuv420p 输出要求偶数（奇数直接打不开编码器）。"""
    return {"kind": "ddagrab", "output_idx": int(output_idx),
            "offset_x": int(offset_x), "offset_y": int(offset_y),
            "w": max(2, int(w) & ~1), "h": max(2, int(h) & ~1)}


def gdigrab_source(x: int, y: int, w: int, h: int) -> dict:
    return {"kind": "gdigrab", "x": int(x), "y": int(y),
            "w": int(w), "h": int(h)}


def pipe_source(w: int, h: int) -> dict:
    """窗口模式：Python 侧按墙钟抓帧写 stdin（PrintWindow 能跟住移动的窗口）。"""
    return {"kind": "pipe", "w": int(w), "h": int(h)}


def hwnd_source(hwnd: int) -> dict:
    """窗口模式的最后回落：gdigrab 按 hwnd 采集。GPU 合成窗口会全黑
    （Chrome/WebView2 实测），只在取不到窗口尺寸时用它——总比录不到强。"""
    return {"kind": "hwnd", "hwnd": int(hwnd), "w": 0, "h": 0}


def source_size(src: dict) -> tuple[int, int]:
    return int(src["w"]), int(src["h"])


def monitor_of(rect: tuple[int, int, int, int], monitors: list[dict]):
    """区域完整落在哪块屏内（返回 None 表示跨屏或整虚拟桌面）。

    允许 1px 误差：窗口边界与 EnumDisplayMonitors 的矩形在 DPI 缩放下会差一像素，
    卡太死会把本该走 ddagrab 的场景踢回 gdigrab。"""
    x, y, w, h = (int(v) for v in rect)
    for idx, m in enumerate(monitors or []):
        if (x >= int(m["x"]) - 1 and y >= int(m["y"]) - 1
                and x + w <= int(m["x"]) + int(m["w"]) + 1
                and y + h <= int(m["y"]) + int(m["h"]) + 1):
            return idx, m
    return None


def pick_source(mode: str, rect: tuple[int, int, int, int],
                monitors: list[dict], dda_map: dict[int, int],
                window_src=None, engine: str = "auto") -> dict:
    """选采集源。engine=gdigrab 强制老链路（用户在设置里关「硬件桌面复制」）。

    纯函数：dda_map（显示器索引→DDA 输出号）由探测给出，这里只做取舍。"""
    if mode == "window" and window_src is not None:
        return window_src
    if engine == "gdigrab":
        x, y, w, h = (int(v) for v in rect)
        return gdigrab_source(x, y, w, h)
    hit = monitor_of(rect, monitors)
    if not hit:
        x, y, w, h = (int(v) for v in rect)
        return gdigrab_source(x, y, w, h)
    idx, mon = hit
    out_idx = (dda_map or {}).get(idx)
    if out_idx is None:
        x, y, w, h = (int(v) for v in rect)
        return gdigrab_source(x, y, w, h)
    return ddagrab_source(out_idx, int(rect[0]) - int(mon["x"]),
                          int(rect[1]) - int(mon["y"]),
                          int(rect[2]), int(rect[3]))


# ---------------- 命令组装（纯函数，表驱动测试覆盖） ----------------

def _thumb_vf() -> str:
    # 缩到 16x9 再裁掉下半：留 16x8 足够区分两块同分辨率屏
    return (f"hwdownload,format=bgra,scale={_THUMB_SCALE}:9,"
            f"crop={_THUMB_SCALE}:{_THUMB_H}:0:0")


def thumb_cmd_ddagrab(ffmpeg: str, output_idx: int) -> list[str]:
    return _ffmpeg(ffmpeg, "-f", "lavfi",
                   "-i", f"ddagrab=output_idx={int(output_idx)}:framerate=30",
                   "-vf", _thumb_vf(), "-frames:v", "1",
                   "-f", "rawvideo", "-pix_fmt", "bgra", "-")


def thumb_cmd_gdigrab(ffmpeg: str, x: int, y: int, w: int, h: int) -> list[str]:
    return _ffmpeg(ffmpeg, "-f", "gdigrab", "-framerate", "30",
                   "-offset_x", str(int(x)), "-offset_y", str(int(y)),
                   "-video_size", f"{int(w)}x{int(h)}", "-i", "desktop",
                   "-vf", f"scale={_THUMB_SCALE}:9,crop={_THUMB_SCALE}:{_THUMB_H}:0:0",
                   "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "bgra", "-")


def match_outputs(monitors: list[dict], dda_thumbs: dict[int, bytes],
                  gdi_thumbs: dict[int, bytes]) -> dict[int, int]:
    """显示器索引 → DDA 输出号：拿缩略图逐字节比，取差异最小的输出。

    为什么不用序号直接对：DXGI 的适配器/输出枚举顺序和 EnumDisplayMonitors
    不保证一致（这台机器还插着两个虚拟显示器适配器），猜错就是把 A 屏录成 B 屏。"""
    out: dict[int, int] = {}
    for m_idx, thumb in (gdi_thumbs or {}).items():
        best, best_diff = None, None
        for o_idx, dthumb in sorted((dda_thumbs or {}).items()):
            diff = _thumb_diff(thumb, dthumb)
            if diff is None:
                continue
            if best_diff is None or diff < best_diff:
                best, best_diff = o_idx, diff
        # 阈值：同屏两帧的差异远小于跨屏（跨屏实测 3 万+），留足余量
        if best is not None and best_diff is not None and best_diff < 6000:
            out[m_idx] = best
    return out


def _thumb_diff(a: bytes, b: bytes):
    if not a or not b or len(a) != len(b):
        return None
    return sum(abs(x - y) for x, y in zip(a, b))


def probe_dda_map(ffmpeg: str, monitors: list[dict],
                  max_outputs: int = 4) -> dict[int, int]:
    """探测哪些 DDA 输出可用，并把它们对到具体显示器上。失败返回 {}（走 gdigrab）。"""
    dda: dict[int, bytes] = {}
    for idx in range(max_outputs):
        rc, out, err = _run(thumb_cmd_ddagrab(ffmpeg, idx), binary_stdout=True)
        if rc == 0 and out:
            dda[idx] = out
        elif rc != 0 and idx >= 2 and "enumerate" in (err or "").lower():
            break          # 输出枚举到头了，后面的序号不必再试
    if not dda:
        log.info("桌面复制（ddagrab）不可用，录制走 gdigrab")
        return {}
    gdi: dict[int, bytes] = {}
    for i, m in enumerate(monitors or []):
        rc, out, _e = _run(thumb_cmd_gdigrab(ffmpeg, m["x"], m["y"],
                                             m["w"], m["h"]), binary_stdout=True)
        if rc == 0 and out:
            gdi[i] = out
    mapped = match_outputs(monitors, dda, gdi)
    log.info("桌面复制探测：可用输出 %s，映射到显示器 %s",
             sorted(dda), {k: v for k, v in sorted(mapped.items())})
    return mapped


def video_limit(width, height, fps, quality, encoder, max_mbps):
    """视频 VBV 峰值（比特/秒）。智能档按面积和帧率次线性增长，避免高刷文件暴涨。"""
    if max_mbps < 0:
        return 0
    if max_mbps:
        return max_mbps * 1_000_000
    base = {"fast": 3.5, "balanced": 7, "high": 12, "ultra": 24}.get(quality, 7)
    efficiency = {"av1_nvenc": 0.65, "hevc_nvenc": 0.75}.get(encoder, 1)
    pixels = (width * height) or 1920 * 1080
    mbps = base * (pixels / (1920 * 1080)) ** 0.8 * (fps / 30) ** 0.5 * efficiency
    return max(1_000_000, min(200_000_000, round(mbps * 10) * 100_000))


def encoder_candidates(prefer):
    """自动档优先兼容 H.264。选用新编码失败时优先保留显卡加速。"""
    if prefer in _COMPACT_ENCODERS:
        return (prefer, "h264_nvenc", _SOFT_ENCODER)
    if prefer == "x264":
        return (_SOFT_ENCODER,)
    if prefer in ("nvenc", "amf", "qsv"):
        return (f"h264_{prefer}", _SOFT_ENCODER)
    return (*_HW_ENCODERS, _SOFT_ENCODER)


def encoder_args(encoder: str, quality: str, fps: int, *, max_bps: int = 0) -> list[str]:
    q = _QUALITY.get(quality) or _QUALITY["balanced"]
    vbv = ["-maxrate", str(max_bps), "-bufsize", str(max_bps * 2)] if max_bps else []
    if encoder in _NVENC:
        # 静止画面仍按质量目标分码，动态画面受两秒 VBV 缓冲约束。
        # 高刷优先留出实时编码余量。极致档仍用原 CQ，避免 p7 编码积压拖慢采集。
        if fps > 60:
            nvenc_preset = "p4" if fps <= 180 else "p3"
        else:
            nvenc_preset = {"high": "p6", "ultra": "p7"}.get(quality, "p4")
        cq = q["cq"] + (5 if encoder == "av1_nvenc" else 0)
        profile = ["-profile:v", "high"] if encoder == "h264_nvenc" else []
        return ["-c:v", encoder, "-preset", nvenc_preset, "-tune", "hq",
                "-rc", "vbr", "-cq", str(cq), "-b:v", "0", *profile, *vbv]
    target = min(q["bitrate"], int(max_bps * 0.8)) if max_bps else q["bitrate"]
    if encoder == "h264_amf":
        return ["-c:v", encoder, "-quality", "speed" if fps > 60 else "balanced",
                "-rc", "vbr_peak" if max_bps else "cbr",
                "-b:v", str(target), "-profile:v", "high", *vbv]
    if encoder == "h264_qsv":
        return ["-c:v", encoder, "-preset", "veryfast",
                "-b:v", str(target), "-profile:v", "high", *vbv]
    preset = ("ultrafast" if fps > 120 else "superfast") if fps > 60 else q["preset"]
    return ["-c:v", _SOFT_ENCODER, "-preset", preset, "-crf", str(q["crf"]), *vbv]


def source_input_args(src: dict, fps: int) -> list[str]:
    f = max(1, int(fps))
    if src["kind"] == "ddagrab":
        return ["-f", "lavfi", "-i",
                "ddagrab=output_idx={idx}:framerate={fps}:dup_frames=true"
                ":draw_mouse={mouse}:video_size={w}x{h}"
                ":offset_x={ox}:offset_y={oy}".format(
                    idx=int(src["output_idx"]), fps=f,
                    w=int(src["w"]), h=int(src["h"]),
                    ox=int(src["offset_x"]), oy=int(src["offset_y"]),
                    mouse=1)]
    if src["kind"] == "gdigrab":
        return ["-f", "gdigrab", "-framerate", str(f),
                "-offset_x", str(int(src["x"])), "-offset_y", str(int(src["y"])),
                "-video_size", f"{int(src['w'])}x{int(src['h'])}", "-i", "desktop"]
    # pipe：stdin 收 BGRA 裸帧（窗口模式由 Python 抓帧线程喂）
    if src["kind"] == "pipe":
        # 窗口抓取速度可能低于高帧率目标。用到达时间做时间戳，防止成片快进。
        timing = ["-use_wallclock_as_timestamps", "1"] if f > 60 else []
        return [*timing, "-f", "rawvideo", "-pixel_format", "bgra",
                "-video_size", f"{int(src['w'])}x{int(src['h'])}",
                "-framerate", str(f), "-i", "pipe:0"]
    return ["-f", "gdigrab", "-framerate", str(f), "-i", f"hwnd={int(src['hwnd'])}"]


def source_filter(src: dict) -> str:
    """DDA 帧在显存里，软件编码器吃不下，必须先 hwdownload 回内存；
    奇数宽高会让 yuv420p 打不开（窗口尺寸不可预知，实翻车过），一律偶数化。"""
    chain = []
    if src["kind"] == "ddagrab":
        chain.append("hwdownload,format=bgra")
    chain.append("crop=trunc(iw/2)*2:trunc(ih/2)*2")
    return ",".join(chain)


def segment_pattern(out_path: str, seg_sec: int) -> str:
    """成品路径 → 段文件模板。段文件放成品旁边的 .seg-<名>/ 目录，
    崩溃了也只剩最后一段不可用，前面的都能单独播。"""
    stem = os.path.splitext(os.path.basename(out_path))[0]
    return os.path.join(os.path.dirname(out_path), f".seg-{stem}",
                        "seg-%03d.mp4")


def segment_args(pattern: str, seg_sec: int, start_number: int = 0) -> list[str]:
    sec = max(MIN_SEGMENT_SEC, int(seg_sec or 0))
    return ["-f", "segment", "-segment_time", str(sec),
            "-segment_format", "mp4",
            # 碎片化 MP4：进程被杀时已写的片段照样可播可合成（普通 mp4 缺 moov 就是废文件）
            "-segment_format_options",
            "movflags=+frag_keyframe+empty_moov+default_base_moof",
            "-reset_timestamps", "1",
            "-segment_start_number", str(max(0, int(start_number))),
            pattern]


# NVENC 显存直达是否可用：None=未探测（默认按可用走，探测失败由
# probe_encoder 置 False 并回落回内存管线）。机器差异在探测期收口，
# 不进运行时。
_HW_DIRECT: dict = {"nvenc": None}


def hw_direct_allowed(encoder: str) -> bool:
    """该编码器当前是否允许显存直达（ddagrab 帧不下载回内存直接编码）。"""
    key = "nvenc" if encoder == "h264_nvenc" else encoder
    return encoder in _NVENC and _HW_DIRECT.get(key) is not False


def build_record_cmd(ffmpeg: str, out_path: str, src: dict, *, fps: int = 30,
                     encoder: str = _SOFT_ENCODER, quality: str = "balanced",
                     segment_sec: int = DEFAULT_SEGMENT_SEC,
                     start_number: int = 0,
                     hw_direct: bool | None = None, max_bps: int = 0) -> list[str]:
    """录制命令。segment_sec<=0 时退回单文件输出（老行为，便于对比与排障）。

    hw_direct=None 时自动判定：ddagrab 源 + NVENC 走**显存直达**——不过
    任何软件滤镜、不设 -pix_fmt（两者都会把帧拽回系统内存再传回去，
    ShadowPlay 观感的两根支柱之一）；其余编码器/源保持 hwdownload 回
    内存的管线。probe_encoder 会先用真实源试跑直达路径，这台机器跑不通
    就置 _HW_DIRECT 且回落——所以运行期拿到的自动判定总是探测过的。"""
    if hw_direct is None:
        hw_direct = hw_direct_allowed(encoder) and src["kind"] == "ddagrab"
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error"]
    f = max(1, int(fps))
    # DDA 按时间间隔轮询，刚好错过刷新时会重复上一帧。只在显存直达时
    # 增加采样机会，交给输出端按目标帧率选帧，避免成倍增加回读内存的开销。
    sample_fps = f
    if hw_direct and src["kind"] == "ddagrab" and f > 60:
        sample_fps = min(f * (3 if f > 120 else 2), 480)
    cmd += source_input_args(src, sample_fps)
    if f > 60:
        # 用目标帧间隔量化时间戳，同一时间格只写一帧。采集落后时保留时间差，
        # 不让 CFR 反复编码旧帧、进一步阻塞采集。VFR 与输出 -r 互斥。
        cmd += ["-fps_mode", "vfr", "-enc_time_base", f"1:{f}"]
    else:
        cmd += ["-fps_mode", "cfr", "-r", str(f)]
    if not hw_direct:
        cmd += ["-vf", source_filter(src)]
    cmd += encoder_args(encoder, quality, f, max_bps=max_bps)
    if not hw_direct:
        cmd += ["-pix_fmt", "yuv420p"]
    cmd += ["-g", str(f * 2)]
    if segment_sec and int(segment_sec) > 0:
        cmd += ["-y"] + segment_args(segment_pattern(out_path, segment_sec),
                                     segment_sec, start_number)
    else:
        cmd += ["-movflags", "+faststart", "-y", out_path]
    return cmd


def probe_source(src: dict) -> dict:
    """探测用的替身源：pipe 源的 stdin 没人喂会一直阻塞到超时，hwnd 源可能已经
    关了；两者都用一小块桌面代替——帧格式同为系统内存 BGRA，探测结论一样有效。"""
    if src["kind"] in ("pipe", "hwnd"):
        return gdigrab_source(0, 0, 320, 180)
    return src


def built_in_encoders(ffmpeg: str) -> list[str]:
    """这份 ffmpeg 编译进了哪些录屏硬件编码器（只看 -encoders 清单）。

    清单只说明「有这条路」，能不能真跑还要 probe_encoder——本机 NVENC 就是
    清单里有、驱动版本不够直接开不起来。UI 拿它列可选项。"""
    rc_code, _out, err = _run([ffmpeg, "-hide_banner", "-encoders"], binary_stdout=True)
    text = (_out or b"").decode("utf-8", "replace") + (err or "")
    if rc_code != 0 and not text.strip():
        log.info("编码器清单读取失败（ffmpeg 退出码 %s）", rc_code)
        return []
    found = [enc for enc in (*_HW_ENCODERS, *_COMPACT_ENCODERS)
             if re.search(rf"\b{enc}\b", text)]
    return found


def probe_encoder(ffmpeg: str, src: dict, encoder: str, fps: int = 30,
                  quality: str = "balanced") -> bool:
    """用**真实采集源**试跑约 1 秒。只试编码器是不够的：DDA 帧在显存里，
    不同硬件编码器对帧格式的要求不一样，跑一遍才知道这台机器行不行。"""
    import tempfile
    fd, path = tempfile.mkstemp(suffix=".mp4", prefix="vigil-enc-probe-")
    os.close(fd)
    try:
        # 探测覆盖限码率选项，避免驱动仅能启动默认配置，实际录制却失败。
        limit = video_limit(*source_size(src), fps, quality, encoder, 0)
        cmd = build_record_cmd(ffmpeg, path, probe_source(src), fps=fps,
                               encoder=encoder, quality=quality, segment_sec=0, max_bps=limit)
        rc_code, _o, err = _run(cmd[:-1] + ["-t", "1", cmd[-1]])
        if rc_code != 0 and src["kind"] == "ddagrab" and hw_direct_allowed(encoder):
            # 显存直达没跑通（老 ffmpeg / 驱动组合）：置回内存管线再试同
            # 一个编码器——别因为直达路径不行就把 NVENC 整个丢掉
            _HW_DIRECT["nvenc" if encoder == "h264_nvenc" else encoder] = False
            log.info("NVENC 显存直达试跑未通过，回落回内存管线重试")
            cmd = build_record_cmd(ffmpeg, path, probe_source(src), fps=fps,
                                   encoder=encoder, quality=quality,
                                   segment_sec=0, hw_direct=False, max_bps=limit)
            rc_code, _o, err = _run(cmd[:-1] + ["-t", "1", cmd[-1]])
        ok = rc_code == 0 and os.path.exists(path) and os.path.getsize(path) > 2048
        if not ok:
            log.info("编码器 %s 试跑未通过：%s", encoder,
                     [l for l in (err or "").splitlines() if l.strip()][-1:] or ["无输出"])
        return ok
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def pick_encoder(ffmpeg: str, src: dict, prefer: str = "auto",
                 fps: int = 30, quality: str = "balanced") -> str:
    """按偏好挑一个真能用的编码器，全不行返回 libx264（保底必能用）。"""
    for enc in encoder_candidates(prefer):
        if enc == _SOFT_ENCODER:
            return _SOFT_ENCODER
        if probe_encoder(ffmpeg, src, enc, fps, quality):
            log.info("采用硬件编码器 %s", enc)
            return enc
    return _SOFT_ENCODER


# ---------------- 收尾合成（不重编码） ----------------

def list_segments(seg_dir: str) -> list[str]:
    """按序号取已完成段（段号可能跳号：重启续录时接着编号）。"""
    if not os.path.isdir(seg_dir):
        return []
    try:
        names = os.listdir(seg_dir)
    except FileNotFoundError:  # 状态轮询可能恰逢收尾清理
        return []
    paths = [os.path.join(seg_dir, n) for n in names
             if n.startswith("seg-") and n.endswith(".mp4") and n[4:-4].isdigit()]
    return sorted(paths, key=segment_number)


def segment_number(path: str) -> int:
    return int(os.path.basename(path)[4:-4])


def next_segment_number(seg_dir: str) -> int:
    segments = list_segments(seg_dir)
    return segment_number(segments[-1]) + 1 if segments else 0


def concat_list_text(segments: list[str]) -> str:
    """concat demuxer 清单。路径里的单引号要按 ffmpeg 规则转义（'\''）。"""
    lines = []
    for p in segments or []:
        safe = os.path.abspath(p).replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{safe}'")
    return "\n".join(lines) + ("\n" if lines else "")


def audio_input_args(plan: list[dict]) -> list[str]:
    """每个 WAV 一路输入；offset>0 表示音频比视频早开始，用 -ss 裁掉开头。"""
    args: list[str] = []
    for item in plan or []:
        offset = float(item.get("offset") or 0.0)
        if offset > 0.05:
            args += ["-ss", f"{offset:.3f}"]
        args += ["-i", item["path"]]
    return args


def audio_filter_text(plan: list[dict]) -> str | None:
    """单路直通；多路 amix。tempo（丢帧漂移校正）用 atempo 链。"""
    chains = []
    for i, item in enumerate(plan or []):
        af = []
        offset = float(item.get("offset") or 0.0)
        if offset < -0.05:
            af.append(f"adelay={int(-offset * 1000)}:all=1")
        tempo = float(item.get("tempo") or 1.0)
        if abs(tempo - 1.0) >= 0.01:
            af += atempo_chain(tempo)
        af.append("aresample=48000,aformat=sample_fmts=s16:channel_layouts=stereo")
        chains.append(f"[{i + 1}:a]{','.join(af)}[a{i}]")
    if not chains:
        return None
    if len(chains) == 1:
        return chains[0].replace("[a0]", "[aout]")
    return (";".join(chains) + ";" +
            "".join(f"[a{i}]" for i in range(len(chains))) +
            f"amix=inputs={len(chains)}:duration=longest:normalize=0[aout]")


def atempo_chain(tempo: float) -> list[str]:
    """atempo 单级只接受 0.5~2.0，超出就串两级。"""
    t = max(0.25, min(4.0, float(tempo)))
    if 0.5 <= t <= 2.0:
        return [f"atempo={t:.4f}"]
    if t < 0.5:
        return [f"atempo={t * 2:.4f}", "atempo=0.5"]
    half = t ** 0.5
    return [f"atempo={half:.4f}", f"atempo={half:.4f}"]


def build_finalize_cmd(ffmpeg: str, video_input: str, out_path: str,
                       audio_plan: list[dict] | None = None, *,
                       concat: bool = True,
                       duration_sec: float = 0.0,
                       raw_video: tuple | None = None, max_bps: int = 0) -> list[str]:
    """默认拷贝视频流，启用跟随放大且产生镜头运动时编码渲染后的 BGR 帧。

    音频必须重编（WAV→AAC），但音频编码比视频快两个数量级，不构成等待。
    duration_sec>0 时按视频时长封口——音频线程停得比视频晚半秒是常态。"""
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "error"]
    if raw_video:
        w, h, fps, encoder, quality = raw_video
        cmd += ["-f", "rawvideo", "-pix_fmt", "bgr24", "-video_size", f"{w}x{h}",
                "-framerate", str(fps), "-i", video_input]
    elif concat:
        cmd += ["-f", "concat", "-safe", "0", "-i", video_input]
    else:
        cmd += ["-i", video_input]
    plan = [a for a in (audio_plan or []) if a.get("path")]
    cmd += audio_input_args(plan)
    af = audio_filter_text(plan)
    cmd += ["-map", "0:v:0"]
    if af:
        cmd += ["-filter_complex", af, "-map", "[aout]", "-c:a", "aac", "-b:a", "192k"]
    else:
        cmd += ["-an"]
    if raw_video:
        cmd += encoder_args(encoder, quality, fps, max_bps=max_bps) + ["-pix_fmt", "yuv420p"]
    else:
        cmd += ["-c:v", "copy"]
    cmd += ["-movflags", "+faststart", "-f", "mp4"]
    # ^ -f mp4 必须显式写：成品先写到 out_path+".mux" 再原子替换，
    # 那个文件名没有可识别扩展名，ffmpeg 会直接报「选不出输出格式」（实测）
    if duration_sec and float(duration_sec) > 0:
        cmd += ["-t", f"{float(duration_sec):.3f}"]
    cmd += ["-y", out_path]
    return cmd


def free_bytes(path: str) -> int:
    """目标盘剩余字节；探测失败返回一个足够大的值（不许因为查不到空间就不让录）。"""
    try:
        usage = shutil_disk_usage(path or os.curdir)
        return int(usage.free)
    except Exception:
        return 1 << 40


def shutil_disk_usage(path: str):
    import shutil
    drive = os.path.splitdrive(os.path.abspath(path))[0] or path
    return shutil.disk_usage(drive if os.name == "nt" else path)


def estimate_bitrate(src: dict, fps: int, quality: str) -> int:
    """按像素数与画质档估码率（bps）——磁盘守卫用，不是编码器参数。"""
    w, h = source_size(src)
    q = _QUALITY.get(quality) or _QUALITY["balanced"]
    base = int(q["bitrate"])
    scale = max(0.4, min(3.0, (w * h) / (1920 * 1080)))
    return int(base * scale * max(0.6, int(fps or 30) / 30))


def seconds_until_full_disk(src: dict, fps: int, quality: str, path: str) -> float:
    """还能录多少秒。负数表示空间已经不够。"""
    br = estimate_bitrate(src, fps, quality)
    return free_bytes(path) * 8.0 / max(1, br)


def now() -> float:
    return time.time()
