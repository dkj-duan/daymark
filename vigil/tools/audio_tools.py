"""音频处理工具链：转码导出 / 分段裁剪 / 合并 / 渐变音量 / 均衡器 / 降噪 / 人声伴奏分离。

全部基于 FFmpeg 滤镜（可选依赖，沿用视频处理的探测与安装链），不引第三方包。
人声/伴奏分离用中置声道相位抵消（非 AI 模型）：居中人声效果最好，
宽立体声混音会有残留——界面如实说明，不要许诺"AI 分离"。

输入仅音频文件；处理入参先经本模块校验（数值钳制 + 白名单），argv 列表
交给 video_tools.run_ffmpeg（不经 shell），输出直接落 API 层建好的新目录。
"""
from __future__ import annotations

import os
import re

from .video_tools import (
    AUDIO_INPUT_EXTS,
    AUDIO_FORMATS,
    VideoToolsError,
    ffprobe_meta,
    run_ffmpeg,
    unique_output_path,
)

MAX_SRCS = 20                 # 合并单次最多 20 个音频
MAX_MERGE_FILES = 20
EQ_BANDS = (60, 150, 400, 1000, 2400, 6000)   # 六段 peaking EQ（Hz）
LOSSLESS = ("wav", "flac")    # 无损容器不吃码率参数

TOOLS = ("convert", "trim", "merge", "fade", "eq", "denoise", "separate", "edit")


def _clamp_num(v, lo, hi, default, label="参数"):
    try:
        if v is None or v == "":
            return default
        f = float(v)
    except (TypeError, ValueError) as e:
        raise VideoToolsError(400, f"{label}无效") from e
    return max(lo, min(hi, f))


def validate_srcs(srcs, min_files: int = 1) -> list[str]:
    """仅音频扩展名（含需先解密的 .ncm）；去重保序。"""
    if not isinstance(srcs, list) or len(srcs) < min_files:
        raise VideoToolsError(400, f"请至少选择 {min_files} 个音频文件")
    if len(srcs) > MAX_SRCS:
        raise VideoToolsError(400, f"单次最多 {MAX_SRCS} 个音频")
    out = []
    for i, s in enumerate(srcs):
        p = str(s or "").strip().strip('"')
        if not p:
            raise VideoToolsError(400, f"第 {i + 1} 个音频路径为空")
        p = os.path.abspath(os.path.expanduser(p))
        if not os.path.isfile(p):
            raise VideoToolsError(400, f"文件不存在：{p}")
        ext = os.path.splitext(p)[1].lower()
        if ext not in AUDIO_INPUT_EXTS:
            raise VideoToolsError(400, f"不支持的音频格式：{ext or '（无扩展名）'}")
        if os.path.normcase(p) not in {os.path.normcase(x) for x in out}:
            out.append(p)
    return out


def _prepare_sources(srcs: list[str], work_dir: str) -> list[tuple[str, str]]:
    """网易云 .ncm 先解密成普通音频。

    返回 [(交给 ffmpeg 的路径, 原始路径)]：解密产物名带哈希，产物名要用
    原始文件名（不然输出会变成「歌名-8位哈希-转码.mp3」）。
    """
    from .ncm_tools import NCM_EXT, decode
    items: list[tuple[str, str]] = []
    for src in srcs:
        if os.path.splitext(src)[1].lower() == NCM_EXT:
            info = decode(src, work_dir)
            items.append((info["path"], src))
        else:
            items.append((src, src))
    return items


def _out_name(src: str, suffix: str, ext: str) -> str:
    stem = os.path.splitext(os.path.basename(src))[0]
    stem = re.sub(r"[^\w.\-一-鿿]+", "_", stem).strip("._") or "audio"
    return f"{stem}-{suffix}.{ext}"


def _codec_args(fmt: str, bitrate: str) -> list[str]:
    """编码器参数（与视频页音频提取同一套映射）。"""
    if fmt == "mp3":
        return ["-codec:a", "libmp3lame", "-b:a", bitrate or "192k"]
    if fmt in ("m4a", "aac"):
        return ["-codec:a", "aac", "-b:a", bitrate or "192k"]
    if fmt == "opus":
        return ["-codec:a", "libopus", "-b:a", bitrate or "128k"]
    if fmt == "flac":
        return ["-codec:a", "flac"]
    if fmt == "wav":
        return ["-codec:a", "pcm_s16le"]
    raise VideoToolsError(400, f"输出格式必须是 {'/'.join(AUDIO_FORMATS)}")


SAMPLE_RATES = (8000, 11025, 16000, 22050, 32000, 44100, 48000, 88200, 96000)
LOUDNORM_TARGETS = ("-14", "-16", "-23")


def _atempo_chain(speed: float) -> list[str]:
    """FFmpeg atempo 单节点范围 [0.5, 2.0]，串联支持 0.25×–4.0×。"""
    s = max(0.25, min(4.0, float(speed)))
    parts: list[str] = []
    while s > 2.0 + 1e-6:
        parts.append("atempo=2.0")
        s /= 2.0
    while s < 0.5 - 1e-6:
        parts.append("atempo=0.5")
        s /= 0.5
    if abs(s - 1.0) > 0.005:
        parts.append(f"atempo={s:.4g}")
    return parts


def _loudnorm_filter(options: dict) -> str:
    raw = str(options.get("loudnorm") or "").strip()
    if not raw or raw in ("off", "none", "0"):
        return ""
    if raw not in LOUDNORM_TARGETS:
        raise VideoToolsError(400, f"响度标准必须是 {' / '.join(LOUDNORM_TARGETS)} LUFS")
    return f"loudnorm=I={raw}:TP=-1.5:LRA=11"


def _sample_rate(options: dict) -> int:
    """0 = 保留原采样率；否则必须命中白名单。"""
    try:
        sr = int(options.get("sample_rate") or 0)
    except (TypeError, ValueError) as e:
        raise VideoToolsError(400, "采样率无效") from e
    if sr and sr not in SAMPLE_RATES:
        raise VideoToolsError(400, f"采样率必须是 {'/'.join(map(str, SAMPLE_RATES))}")
    return sr


def _eq_chain(gains) -> str:
    """六段 peaking EQ 滤镜串；全 0 返回空串。"""
    if not isinstance(gains, list) or len(gains) != len(EQ_BANDS):
        raise VideoToolsError(400, f"均衡器需要 {len(EQ_BANDS)} 段增益")
    parts = []
    for freq, g in zip(EQ_BANDS, gains):
        gg = _clamp_num(g, -12, 12, 0, "均衡增益")
        if abs(gg) > 0.05:
            parts.append(f"equalizer=f={freq}:t=q:w=1.0:g={gg:.1f}")
    return ",".join(parts)


def _fmt(options: dict, default: str = "mp3") -> str:
    fmt = str(options.get("format") or default).lower().lstrip(".")
    if fmt not in AUDIO_FORMATS:
        raise VideoToolsError(400, f"输出格式必须是 {'/'.join(AUDIO_FORMATS)}")
    return fmt


def _filter_chain(tool: str, options: dict, duration: float) -> str:
    """滤镜链：各工具的音频滤镜都拼在这里，逗号级联，顺序即处理顺序。"""
    parts: list[str] = []
    if tool == "fade":
        fade_in = _clamp_num(options.get("fade_in"), 0, 60, 0, "淡入时长")
        fade_out = _clamp_num(options.get("fade_out"), 0, 60, 0, "淡出时长")
        gain = _clamp_num(options.get("gain"), -24, 12, 0, "音量增益")
        if fade_in > 0:
            parts.append(f"afade=t=in:st=0:d={fade_in:.2f}")
        if fade_out > 0:
            start = max(0.0, duration - fade_out)
            parts.append(f"afade=t=out:st={start:.2f}:d={fade_out:.2f}")
        if abs(gain) > 0.05:
            parts.append(f"volume={gain:.1f}dB")
        if not parts:
            raise VideoToolsError(400, "淡入/淡出/音量至少设置一项")
    elif tool == "eq":
        chain = _eq_chain(options.get("gains"))
        if not chain:
            raise VideoToolsError(400, "所有频段都是 0，无需处理")
        parts.append(chain)
    elif tool == "denoise":
        nr = _clamp_num(options.get("strength"), 3, 60, 24, "降噪强度")
        if options.get("rumble"):
            parts.append("highpass=f=80")
        parts.append(f"afftdn=nr={nr:.0f}:tn=1")
    return ",".join(parts)


def _trim_windows(options: dict, duration: float) -> list[tuple[float, float]]:
    """分段裁剪：mode=range 单区间；mode=split 按段长/段数切开（末段可短）。"""
    mode = str(options.get("mode") or "range")
    if mode == "range":
        start = _clamp_num(options.get("start"), 0, 86_400, 0, "开始时间")
        end = options.get("end")
        end = _clamp_num(end, 0, 86_400, 0, "结束时间") if end not in (None, "") else duration
        if end <= start:
            raise VideoToolsError(400, "结束时间必须大于开始时间")
        if duration and end > duration + 0.5:
            end = duration
        return [(start, end - start)]
    # split：segment_by = time（每段秒数）/ count（平均 N 段）
    by = str(options.get("segment_by") or "time")
    if not duration:
        raise VideoToolsError(400, "无法读取音频时长，不能分段")
    if by == "count":
        n = int(_clamp_num(options.get("segments"), 2, 50, 2, "段数"))
        seg = duration / n
        return [(i * seg, seg) for i in range(n)]
    seg = _clamp_num(options.get("segment_time"), 1, 3600, 60, "每段时长")
    n = max(1, int(duration / seg + 0.999))
    return [(i * seg, min(seg, duration - i * seg)) for i in range(n)]


def _segment_args(windows: list[tuple[float, float]]) -> list[str]:
    """分段窗口（(起点, 段长) 列表）→ segment muxer 的分段参数。

    均匀段（末段允许是余数、偏短）用 -segment_time=段长；不均匀段用
    -segment_times=分割点时刻表——注意它是「在哪些时刻切开」（各段的
    结束时刻），不是段长列表，这是 ffmpeg segment muxer 的语义。
    这两个参数以前根本没进 argv，ffmpeg 吃默认 segment_time=2，
    「每段 5 分钟」会切出上千个 2 秒碎片。"""
    if not windows:
        raise VideoToolsError(400, "没有可分段的区间")
    lengths = [max(0.0, float(ln)) for _, ln in windows]
    head = lengths[:-1]
    if not head:
        # 只有一段 = 整段不切：显式给不小于全长的段长，别吃默认 2 秒
        return ["-segment_time", f"{max(lengths[0], 0.001):.3f}"]
    if all(abs(x - head[0]) <= 0.005 for x in head):
        return ["-segment_time", f"{head[0]:.3f}"]
    cuts = []
    acc = 0.0
    for ln in head:
        acc += ln
        cuts.append(f"{acc:.3f}")
    return ["-segment_times", ",".join(cuts)]


def _separate_filters(mode: str) -> dict:
    """中置声道相位抵消：人声≈中置（L+R），伴奏≈两侧（L-R）。
    返回 mode -> 滤镜链（both 时两条都跑）。"""
    vocal = {"filter": "pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1",
             "suffix": "人声"}
    instrumental = {"filter": "pan=stereo|c0=0.5*c0-0.5*c1|c1=0.5*c1-0.5*c0",
                    "suffix": "伴奏"}
    if mode == "vocal":
        return {"vocal": vocal}
    if mode == "instrumental":
        return {"instrumental": instrumental}
    return {"vocal": vocal, "instrumental": instrumental}


def build_args(tool: str, options: dict, srcs: list[str], out_path: str,
               ffmpeg: str) -> list[str]:
    """生成 ffmpeg argv（含可执行文件）。禁止 shell 拼接。"""
    if tool not in TOOLS:
        raise VideoToolsError(400, f"不支持的工具：{tool}")
    options = options or {}
    args = [ffmpeg, "-y", "-hide_banner", "-nostdin"]

    if tool == "merge":
        if len(srcs) < 2:
            raise VideoToolsError(400, "合并至少需要两个音频")
        fmt = _fmt(options)
        # 各轨开始时间（秒）：缺省按顺序首尾相接；允许重叠 → 混音语义
        starts = options.get("starts")
        if not isinstance(starts, list) or len(starts) != len(srcs):
            starts = []
            cursor = 0.0
            for s in srcs:
                starts.append(cursor)
                try:
                    cursor += float(ffprobe_meta(s).get("duration") or 0)
                except (TypeError, ValueError):
                    cursor += 0.0
        clamped = [_clamp_num(x, 0, 86_400, 0, "开始时间") for x in starts]
        ar = 44100
        steps, refs = [], []
        for i, st in enumerate(clamped):
            ms = int(round(st * 1000))
            steps.append(
                f"[{i}:a]aformat=sample_rates={ar}:channel_layouts=stereo,"
                f"adelay={ms}:all=1[a{i}]")
            refs.append(f"[a{i}]")
        steps.append("".join(refs)
                     + f"amix=inputs={len(srcs)}:normalize=0:duration=longest[out]")
        for s in srcs:
            args += ["-i", s]
        args += ["-filter_complex", ";".join(steps), "-map", "[out]"]
        args += _codec_args(fmt, str(options.get("bitrate") or ""))
        return args + [out_path]

    src = srcs[0]
    fmt = _fmt(options)
    meta = ffprobe_meta(src)
    duration = 0.0
    try:
        duration = float(meta.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0

    if tool == "convert":
        args += ["-i", src, "-vn"]
        sr = _sample_rate(options)
        if sr:
            args += ["-ar", str(sr)]
        ln = _loudnorm_filter(options)
        if ln:
            args += ["-af", ln]
        args += _codec_args(fmt, str(options.get("bitrate") or ""))
        return args + [out_path]
    if tool == "trim":
        windows = _trim_windows(options, duration)
        if str(options.get("mode") or "range") == "split":
            # segment muxer：输出名必须是 %03d 模式（out_path 已由 run() 准备好）
            args += ["-i", src, "-f", "segment", "-reset_timestamps", "1"]
            # 段长/段数必须进 argv（_segment_args），否则吃默认 2 秒一段
            args += _segment_args(windows)
        else:
            start, dur = windows[0]
            if start > 0:
                args += ["-ss", f"{start:.3f}"]
            args += ["-i", src, "-t", f"{dur:.3f}"]
        args += ["-vn"]
        args += _codec_args(fmt, str(options.get("bitrate") or ""))
        return args + [out_path]
    if tool == "edit":
        # 音频编辑单趟完成：剪切（留中间/留两边）+ 去静音 + 音量 + 均衡器 + 淡入淡出 + 响度 + 倍速
        start = _clamp_num(options.get("start"), 0, 86_400, 0, "开始时间")
        end_raw = options.get("end")
        end = _clamp_num(end_raw, 0, 86_400, 0, "结束时间") if end_raw not in (None, "") else 0.0
        keep = str(options.get("keep") or "middle")
        if keep not in ("middle", "sides"):
            raise VideoToolsError(400, "剪切方式必须是 middle / sides")
        gain = _clamp_num(options.get("gain"), -24, 12, 0, "音量增益")
        fade_in = _clamp_num(options.get("fade_in"), 0, 60, 0, "淡入时长")
        fade_out = _clamp_num(options.get("fade_out"), 0, 60, 0, "淡出时长")
        speed = _clamp_num(options.get("speed"), 0.5, 2.0, 1.0, "倍速")
        trim_silence = bool(options.get("trim_silence"))
        loudnorm = _loudnorm_filter(options)
        has_cut = end > start
        eff_dur = (end - start) if (has_cut and keep == "middle") else (
            max(0.0, duration - (end - start)) if has_cut else duration
        )
        chain_parts = []
        if trim_silence:
            chain_parts.append(
                "silenceremove=start_periods=1:start_threshold=-45dB:"
                "stop_periods=-1:stop_threshold=-45dB:stop_duration=0.4"
            )
        if abs(gain) > 0.05:
            chain_parts.append(f"volume={gain:.1f}dB")
        # EQ 可选：只有明确给了六段增益才应用
        eq = _eq_chain(options["gains"]) if isinstance(options.get("gains"), list) else ""
        if eq:
            chain_parts.append(eq)
        if fade_in > 0:
            chain_parts.append(f"afade=t=in:st=0:d={fade_in:.2f}")
        if fade_out > 0 and eff_dur > 0:
            fo_start = max(0.0, eff_dur - fade_out)
            chain_parts.append(f"afade=t=out:st={fo_start:.2f}:d={fade_out:.2f}")
        if loudnorm:
            chain_parts.append(loudnorm)
        if abs(speed - 1.0) > 0.005:
            chain_parts.extend(_atempo_chain(speed))
        if not has_cut and not chain_parts:
            raise VideoToolsError(400, "请先框选区间，或调整音量 / 均衡器 / 增强参数")
        if has_cut and keep == "middle":
            args += ["-ss", f"{start:.3f}", "-i", src,
                     "-t", f"{end - start:.3f}"]
            if chain_parts:
                args += ["-af", ",".join(chain_parts)]
        else:
            args += ["-i", src]
            if has_cut:
                # 剪掉所选区间、保留两侧：aselect 剔除后重排时间戳
                chain_parts.insert(0,
                    rf"aselect=not(between(t\,{start:.3f}\,{end:.3f})),asetpts=N/SR/TB")
            args += ["-af", ",".join(chain_parts)]
        args += ["-vn"]
        args += _codec_args(fmt, str(options.get("bitrate") or ""))
        return args + [out_path]
    if tool in ("fade", "eq", "denoise"):
        chain = _filter_chain(tool, options, duration)
        if tool == "denoise":
            ln = _loudnorm_filter(options)
            if ln:
                chain = f"{chain},{ln}"
        args += ["-i", src, "-af", chain, "-vn"]
        args += _codec_args(fmt, str(options.get("bitrate") or ""))
        return args + [out_path]
    # separate：单模式由 run() 逐条驱动
    mode = str(options.get("mode") or "both")
    spec = _separate_filters(mode)
    first = next(iter(spec.values()))
    args += ["-i", src, "-af", first["filter"], "-vn"]
    args += _codec_args(fmt, str(options.get("bitrate") or ""))
    return args + [out_path]


def _suffix_of(tool: str, options: dict) -> str:
    return {
        "convert": "转码", "fade": "渐变", "eq": "均衡",
        "denoise": "降噪", "trim": "裁剪", "merge": "合并", "edit": "编辑",
    }.get(tool, "处理")


def run(tool: str, options: dict, srcs: list[str], out_dir: str,
        progress_cb=None, ctx: dict | None = None) -> dict:
    """入口：校验 → 逐文件处理 → 返回落盘清单。out_dir 由 API 层保证存在且唯一。

    ctx: {"work_dir": 中间产物目录（.ncm 解密后的中间音频）,
          "data_dir": 数据目录（找模型用）}
    """
    ctx = ctx or {}
    work_dir = ctx.get("work_dir") or out_dir
    data_dir = ctx.get("data_dir") or ""
    if tool not in TOOLS:
        raise VideoToolsError(400, f"不支持的工具：{tool}")
    options = options or {}
    min_files = 2 if tool == "merge" else 1
    srcs = validate_srcs(srcs, min_files=min_files)
    items = _prepare_sources(srcs, work_dir)
    fmt = _fmt(options)
    from .video_tools import require_ffmpeg
    ffmpeg = require_ffmpeg()
    if tool == "merge" and len(items) > MAX_MERGE_FILES:
        raise VideoToolsError(400, f"合并最多 {MAX_MERGE_FILES} 个音频")

    total = len(srcs) if tool != "separate" \
        else len(srcs) * (2 if str(options.get("mode") or "both") == "both" else 1)
    done = 0
    files: list[dict] = []

    def _bump():
        nonlocal done
        done += 1
        if progress_cb:
            progress_cb(done / max(1, total))

    def _encode(argv: list[str], name: str):
        run_ffmpeg(argv)
        files.append({"name": name,
                      "path": os.path.join(out_dir, name)})
        _bump()

    if tool == "trim" and str(options.get("mode") or "range") == "split":
        # 分段：segment muxer 一次跑完，按 pattern 收割结果
        src, origin = items[0]
        stem = os.path.splitext(os.path.basename(origin))[0]
        stem = re.sub(r"[^\w.\-一-鿿]+", "_", stem).strip("._") or "audio"
        pattern = os.path.join(out_dir, f"{stem}-%03d.{fmt}")
        argv = build_args(tool, options, [src], pattern, ffmpeg)
        run_ffmpeg(argv)
        segs = sorted(f for f in os.listdir(out_dir)
                      if f.startswith(f"{stem}-") and f.endswith(f".{fmt}")
                      and re.search(r"-\d{3}\.", f))
        for name in segs:
            files.append({"name": name, "path": os.path.join(out_dir, name)})
            _bump()
    elif tool == "merge":
        first_stem = os.path.splitext(os.path.basename(items[0][1]))[0]
        first_stem = re.sub(r"[^\w.\-一-鿿]+", "_", first_stem).strip("._") or "audio"
        name = f"{first_stem}-合并.{fmt}"
        out_path = unique_output_path(os.path.join(out_dir, name))
        name = os.path.basename(out_path)
        argv = build_args(tool, options, [s for s, _ in items], out_path, ffmpeg)
        run_ffmpeg(argv)
        files.append({"name": name, "path": out_path})
        _bump()
    elif tool == "separate":
        mode = str(options.get("mode") or "both")
        method = str(options.get("method") or "model")
        if method == "model":
            # 真分离（AI 源分离模型）：人声与伴奏真的拆开
            from . import separate_tools
            if not separate_tools.available(data_dir):
                raise VideoToolsError(
                    400, "未找到人声分离模型，请在「人声伴奏分离」页签下载模型后重试")
            for idx, (src, origin) in enumerate(items):
                stem = os.path.splitext(os.path.basename(origin))[0]

                def _frac(frac, _idx=idx):
                    # 分块进度按「第几个文件 + 该文件进度」折算成整体比例
                    if progress_cb:
                        progress_cb((_idx + max(0.0, min(1.0, frac))) / len(items))

                res = separate_tools.separate(
                    src, out_dir, mode=mode, fmt=fmt,
                    bitrate=str(options.get("bitrate") or ""),
                    data_dir=data_dir, progress_cb=_frac,
                    name_hint=stem)
                for item in res.get("results") or []:
                    files.append(item)
                if progress_cb:
                    progress_cb((idx + 1) / len(items))
        else:
            # 相位抵消兜底：只拆得开中置/侧向声道，分不出人声与伴奏
            spec = _separate_filters(mode)
            for src, origin in items:
                for item in spec.values():
                    name = _out_name(origin, item["suffix"], fmt)
                    # 输出名只带源 basename：不同目录同名源会撞名，argv 又带 -y
                    # 会无声互覆——统一走 video_tools.unique_output_path 唯一化
                    out_path = unique_output_path(os.path.join(out_dir, name))
                    name = os.path.basename(out_path)
                    argv = [ffmpeg, "-y", "-hide_banner", "-nostdin",
                            "-i", src, "-af", item["filter"], "-vn"]
                    argv += _codec_args(fmt, str(options.get("bitrate") or ""))
                    argv += [out_path]
                    _encode(argv, name)
    else:
        for src, origin in items:
            name = _out_name(origin, _suffix_of(tool, options), fmt)
            # 同上：批量里同名源的输出不许互覆
            out_path = unique_output_path(os.path.join(out_dir, name))
            name = os.path.basename(out_path)
            argv = build_args(tool, options, [src], out_path, ffmpeg)
            _encode(argv, name)

    if not files:
        raise VideoToolsError(500, "处理完成但没有产出文件")
    return {"count": len(files), "results": files, "path": out_dir}
