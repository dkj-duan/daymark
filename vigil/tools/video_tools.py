"""视频处理：FFmpeg 探测与参数构建（可选依赖，非零依赖桌面能力）。

约定：
- 不经 shell，argv 列表交给 subprocess
- 输入为本地绝对路径，不走 base64
- 缺 ffmpeg → ImageTools 风格 VideoToolsError
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
import logging
from datetime import date

from ..paths import package_root

log = logging.getLogger("vigil.video")

MAX_SRCS = 20
VIDEO_EXTS = (".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".flv", ".wmv", ".ts")
# 音频文件可作为输入（仅音频转码工具）：同一条 -vn + 编码器链对纯音频源成立
AUDIO_EXTS = (".mp3", ".m4a", ".aac", ".wav", ".flac", ".opus", ".ogg", ".wma")
# 网易云加密容器：ffmpeg 解不了，进音频处理链前先由 tools/ncm_tools 解密，
# 所以它只算「可接受的输入」，不算 ffmpeg 能直接吃的音频格式
NCM_EXT = ".ncm"
AUDIO_INPUT_EXTS = AUDIO_EXTS + (NCM_EXT,)
# 封面图 / 拖放导入也可带图片
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp")
IMPORT_EXTS = VIDEO_EXTS + IMAGE_EXTS
# 拖放导入上限（WebView2 无 file.path，整文件流到本机）
VIDEO_IMPORT_MAX = 8 * 1024 * 1024 * 1024
MVP_TOOLS = (
    "compress", "trim", "crop", "format", "resize", "transform", "cover", "merge",
    "audio", "frames", "gif",
)
FORMATS = ("mp4", "mov", "webm", "mkv", "avi")
AUDIO_FORMATS = ("mp3", "m4a", "wav", "opus", "aac", "flac")
FRAME_FORMATS = ("jpg", "png")


class VideoToolsError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# 设置里保存的 ffmpeg 路径（API 每次读 storage 后注入）
_FFMPEG_OVERRIDE = ""


def set_ffmpeg_override(path: str) -> None:
    global _FFMPEG_OVERRIDE
    _FFMPEG_OVERRIDE = str(path or "").strip().strip('"')


def get_ffmpeg_override() -> str:
    return _FFMPEG_OVERRIDE


# Windows 打包 exe 后 spawn ffmpeg/ffprobe 会闪黑控制台；统一 CREATE_NO_WINDOW
CREATE_NO_WINDOW = 0x08000000


def _child_kwargs() -> dict:
    """subprocess 公共 kwargs：Windows 不弹控制台。"""
    if os.name == "nt":
        return {"creationflags": CREATE_NO_WINDOW}
    return {}


def find_ffmpeg(custom: str = "") -> str:
    """优先显式参数 → 设置覆盖 → PATH → 包内/数据目录 → 常见位置 → imageio_ffmpeg。"""
    for cand in (custom, _FFMPEG_OVERRIDE):
        if cand:
            p = os.path.abspath(os.path.expanduser(str(cand).strip().strip('"')))
            if os.path.isfile(p):
                return p
    p = shutil.which("ffmpeg")
    if p:
        return p
    # 打包后的查找顺序：exe 旁 bin/（spec 捆绑）→ 数据目录 bin/（一键安装落点）
    frozen_dirs = []
    if getattr(sys, "frozen", False):
        exe_dir = os.path.dirname(os.path.abspath(sys.executable))
        frozen_dirs += [
            os.path.join(exe_dir, "bin"),
            os.path.join(exe_dir, "_internal", "bin"),
            os.path.join(exe_dir, "_internal"),
        ]
    data_home = os.environ.get("VIGIL_DATA_DIR") or os.path.join(
        os.path.expanduser("~"), ".vigil")
    candidates = frozen_dirs + [
        os.path.join(data_home, "bin", "ffmpeg.exe"),
        # 包内 bin/：本文件从 vigil/video_tools.py 搬进 vigil/tools/ 后，
        # 自己数 __file__ 层数会算成 vigil/tools/bin（不存在）——统一走 paths。
        os.path.join(package_root(), "bin", "ffmpeg.exe"),
        os.path.join(os.path.expanduser("~"), "scoop", "shims", "ffmpeg.exe"),
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        r"C:\ProgramData\chocolatey\bin\ffmpeg.exe",
    ]
    for c in candidates:
        # frozen_dirs 里可能直接是目录（含 ffmpeg.exe）
        if os.path.isdir(c):
            cand = os.path.join(c, "ffmpeg.exe")
            if os.path.isfile(cand):
                return cand
            continue
        if os.path.isfile(c):
            return c
    local = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Packages")
    if os.path.isdir(local):
        try:
            for root, dirs, files in os.walk(local):
                if "ffmpeg.exe" in files and "ffmpeg" in root.lower():
                    return os.path.join(root, "ffmpeg.exe")
                if root.count(os.sep) - local.count(os.sep) > 4:
                    dirs.clear()
        except OSError:
            pass
    try:
        from imageio_ffmpeg import get_ffmpeg_exe  # type: ignore
        cand = get_ffmpeg_exe()
        if cand and os.path.isfile(cand):
            return cand
    except Exception as e:
        log.debug("imageio_ffmpeg 自带的 ffmpeg 不可用：%s", e)
    return ""


def find_ffprobe(custom: str = "") -> str:
    p = shutil.which("ffprobe")
    if p:
        return p
    ff = find_ffmpeg(custom)
    if ff:
        d = os.path.dirname(ff)
        for name in ("ffprobe.exe", "ffprobe"):
            cand = os.path.join(d, name)
            if os.path.isfile(cand):
                return cand
        cand2 = os.path.splitext(ff)[0] + "probe.exe"
        if os.path.isfile(cand2):
            return cand2
    return ""


def ffmpeg_available(custom: str = "") -> bool:
    return bool(find_ffmpeg(custom))


def require_ffmpeg(custom: str = "") -> str:
    path = find_ffmpeg(custom)
    if not path:
        raise VideoToolsError(
            503,
            "未检测到 FFmpeg。可在视频页点「一键安装」，"
            "或选择本地 ffmpeg.exe，或运行 winget install Gyan.FFmpeg。",
        )
    return path


def ffmpeg_version(path: str = "") -> str:
    exe = path or find_ffmpeg()
    if not exe:
        return ""
    try:
        out = subprocess.run(
            [exe, "-version"],
            capture_output=True,
            text=True,
            timeout=8,
            encoding="utf-8",
            errors="replace",
            **_child_kwargs(),
        )
        line = (out.stdout or out.stderr or "").splitlines()
        return line[0] if line else ""
    except Exception:
        return ""


def validate_ffmpeg_path(path: str) -> str:
    """校验用户选择的 ffmpeg 路径；失败 → 400。"""
    p = str(path or "").strip().strip('"')
    if not p:
        raise VideoToolsError(400, "路径不能为空")
    p = os.path.abspath(os.path.expanduser(p))
    if not os.path.isfile(p):
        raise VideoToolsError(400, f"文件不存在：{p}")
    if "ffmpeg" not in os.path.basename(p).lower():
        raise VideoToolsError(400, "请选择文件名含 ffmpeg 的可执行文件")
    try:
        r = subprocess.run(
            [p, "-version"],
            capture_output=True,
            text=True,
            timeout=8,
            encoding="utf-8",
            errors="replace",
            **_child_kwargs(),
        )
        if r.returncode != 0:
            raise VideoToolsError(400, "该文件无法作为 FFmpeg 运行")
    except VideoToolsError:
        raise
    except Exception as e:
        raise VideoToolsError(400, f"无法执行该文件：{e}") from e
    return p


def run_install(method: str = "auto", data_dir: str = "") -> dict:
    """自动安装 FFmpeg。返回 {ok, path, log, version}。

    auto 顺序：pip imageio-ffmpeg（约 30MB，国内走镜像源）→ winget 完整构建
    （gyan.dev/GitHub 下载，国内网络经常失败，只当兜底）。pip 成功率远高于
    winget 的原因：镜像源在国内可达，wheel 里自带 ffmpeg 二进制，装完即用。
    method 报告的是实际成功的那条路，供 API 层决定是否把路径写进设置覆盖。

    pip 装的二进制住在 Python 的 site-packages 里，跟着解释器环境走；给了
    data_dir 就把它复制一份到 <data_dir>/bin/ffmpeg.exe 并作为 path 返回，
    设置覆盖指向数据目录这份——之后升级/卸载 Python 包都不影响应用用。
    """
    method = str(method or "auto").lower()
    logs: list[str] = []
    existing = find_ffmpeg()
    if existing:
        return {"ok": True, "method": "skip", "path": existing,
                "log": "已检测到 FFmpeg，无需安装", "version": ffmpeg_version(existing)}

    def _winget() -> str:
        w = shutil.which("winget") or shutil.which("winget.exe")
        if not w:
            logs.append("未找到 winget")
            return ""
        logs.append("winget install Gyan.FFmpeg …（下载源在海外，失败属预期，等 pip 镜像兜底）")
        try:
            r = subprocess.run(
                [w, "install", "--id", "Gyan.FFmpeg", "-e",
                 "--accept-package-agreements", "--accept-source-agreements",
                 "--disable-interactivity"],
                capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=600,
                **_child_kwargs(),
            )
            logs.append((r.stdout or r.stderr or "")[-600:])
            if r.returncode == 0 or find_ffmpeg():
                return find_ffmpeg()
            logs.append(f"winget exit {r.returncode}")
        except Exception as e:
            logs.append(f"winget 失败：{e}")
        return ""

    def _pip() -> str:
        """镜像链安装 imageio-ffmpeg（公共逻辑在 deps.pip_install），
        每轮成功与否以 ffmpeg 二进制是否出现为准。"""
        from .. import deps
        found = {"path": ""}

        def _check():
            found["path"] = find_ffmpeg()
            return bool(found["path"])

        if deps.pip_install("imageio-ffmpeg", check=_check, on_log=logs.append):
            return found["path"]
        return ""

    used = ""
    got = ""
    if method in ("auto", "pip"):
        got = _pip()
        used = "pip" if got else ""
    if not got and method in ("auto", "winget"):
        got = _winget()
        used = "winget" if got else ""

    if got and data_dir:
        try:
            bin_dir = os.path.join(data_dir, "bin")
            os.makedirs(bin_dir, exist_ok=True)
            dest = os.path.join(bin_dir, "ffmpeg.exe")
            if not (os.path.isfile(dest)
                    and os.path.getsize(dest) == os.path.getsize(got)):
                shutil.copy2(got, dest)
            if os.path.isfile(dest):
                logs.append(f"已复制到数据目录：{dest}")
                got = dest
        except OSError as e:
            # 复制失败不致命：继续用 site-packages 里那份
            logs.append(f"复制到数据目录失败（继续用 {got}）：{e}")

    path = got or find_ffmpeg()
    return {
        "ok": bool(path),
        "method": used or method,
        "path": path,
        "log": "\n".join(logs)[-2000:],
        "version": ffmpeg_version(path) if path else "",
    }


def validate_srcs(srcs, allow_audio: bool = False) -> list[str]:
    """校验输入路径。allow_audio 时同时接受音频扩展名（音频转码工具）。"""
    if not isinstance(srcs, list) or not srcs:
        raise VideoToolsError(400, "请至少选择一个视频文件")
    if len(srcs) > MAX_SRCS:
        raise VideoToolsError(400, f"单次最多 {MAX_SRCS} 个视频")
    allowed = VIDEO_EXTS + AUDIO_EXTS if allow_audio else VIDEO_EXTS
    kind = "视频/音频" if allow_audio else "视频"
    out = []
    for s in srcs:
        p = str(s or "").strip().strip('"')
        if not p:
            raise VideoToolsError(400, f"{kind}路径不能为空")
        p = os.path.abspath(os.path.expanduser(p))
        if not os.path.isfile(p):
            raise VideoToolsError(400, f"文件不存在：{p}")
        ext = os.path.splitext(p)[1].lower()
        if ext not in allowed:
            raise VideoToolsError(400, f"不支持的{kind}格式：{ext or '（无扩展名）'}")
        out.append(p)
    return out


def safe_import_name(name: str) -> str:
    """拖放导入的落盘文件名：basename + 白名单扩展名，防路径穿越。
    允许视频、音频与封面用图片扩展名。"""
    raw = str(name or "").strip().replace("\\", "/")
    base = os.path.basename(raw)
    base = re.sub(r'[<>:"|?*\x00-\x1f]', "_", base).strip(" .")
    if not base:
        raise VideoToolsError(400, "缺少文件名")
    ext = os.path.splitext(base)[1].lower()
    if ext not in IMPORT_EXTS and ext not in AUDIO_INPUT_EXTS:
        raise VideoToolsError(400, f"不支持的格式：{ext or '（无扩展名）'}")
    stem = os.path.splitext(base)[0][:120] or "import"
    return f"{stem}{ext}"


def default_output_dir(data_dir: str) -> str:
    base = os.path.abspath(data_dir or os.path.expanduser("~"))
    out = os.path.join(base, "videos")
    os.makedirs(out, exist_ok=True)
    return out


def _num(v, default, lo, hi):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, x))


def _atempo_chain(speed: float) -> list[str]:
    """FFmpeg atempo 单节点仅接受 [0.5, 2.0]，通过串联支持 0.25×–4.0×。"""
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


def _parse_media_fx(options: dict) -> tuple[float, bool, float]:
    """解析通用的视频输出增强参数：(speed, mute, volume_db)。"""
    speed_raw = options.get("speed")
    speed = 1.0
    if speed_raw not in (None, ""):
        speed = _num(speed_raw, 1.0, 0.25, 4.0)
    mute = bool(options.get("mute"))
    vol_raw = options.get("volume")
    volume_db = 0.0
    if vol_raw not in (None, ""):
        volume_db = _num(vol_raw, 0.0, -24.0, 24.0)
    return speed, mute, volume_db


def _sec(v, default=0.0):
    """支持秒或 HH:MM:SS.mmm"""
    if v is None or v == "":
        return default
    if isinstance(v, (int, float)):
        return max(0.0, float(v))
    s = str(v).strip()
    if re.fullmatch(r"\d+(\.\d+)?", s):
        return float(s)
    parts = s.split(":")
    try:
        parts = [float(p) for p in parts]
    except ValueError as e:
        raise VideoToolsError(400, f"时间格式无效：{v}") from e
    if len(parts) == 3:
        return parts[0] * 3600 + parts[1] * 60 + parts[2]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    raise VideoToolsError(400, f"时间格式无效：{v}")


def build_args(tool: str, options: dict, srcs: list[str], out_path: str, ffmpeg: str) -> list[str]:
    """生成完整 ffmpeg argv（含可执行文件）。禁止 shell 字符串拼接。"""
    if tool not in MVP_TOOLS:
        raise VideoToolsError(400, f"暂不支持的工具：{tool}")
    if not srcs:
        raise VideoToolsError(400, "缺少输入视频")
    options = options or {}
    args = [ffmpeg, "-y", "-hide_banner", "-nostdin"]

    if tool == "merge":
        if len(srcs) < 2:
            raise VideoToolsError(400, "合并至少需要两个视频")
        # 简单 concat：重编码统一后拼（兼容性优先）
        # 使用 concat demuxer 文本需要临时文件——改为 filter_complex 更稳但长；
        # MVP：逐个解码到中间不行。用 concat protocol 对 mp4 有限制。
        # 采用 filter_complex vstack 不适合任意数量。
        # 实用：生成 concat 列表由调用方传入 list_file 在 options["_concat"] 或用 -f concat -safe 0
        # 这里用 filter 复杂度控制：仅当同为 mp4 且用户未要求时仍走 concat demuxer 文本。
        list_file = options.get("concat_list")
        if list_file and os.path.isfile(list_file):
            args += ["-f", "concat", "-safe", "0", "-i", list_file]
            args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                     "-c:a", "aac", out_path]
            return args
        # 无列表：两路以上用 concat filter（限制数量过多时仍可用）
        for s in srcs:
            args += ["-i", s]
        len(srcs)
        # 统一分辨率取第一路——复杂；MVP 用 concat demuxer 要求调用方建 list。
        # 回退：仅支持通过 options.concat_list；否则报错提示内部错误
        raise VideoToolsError(400, "合并需要内部 concat 列表参数（请通过 API 正常调用）")

    # 单输入工具
    src = srcs[0]
    vf_parts: list[str] = []
    af_parts: list[str] = []
    vcodec = "libx264"
    acodec = "aac"
    crf = 23
    preset = "veryfast"
    extra_out: list[str] = []
    speed, mute, volume_db = _parse_media_fx(options)
    if tool in ("compress", "format", "trim", "resize", "transform", "crop"):
        if abs(speed - 1.0) > 0.005:
            vf_parts.append(f"setpts=PTS/{speed:.4g}")
            if not mute:
                af_parts.extend(_atempo_chain(speed))
        if not mute and abs(volume_db) > 0.05:
            af_parts.append(f"volume={volume_db:.1f}dB")

    if tool == "trim":
        start = _sec(options.get("start"), 0.0)
        end = options.get("end")
        duration = options.get("duration")
        # 输入侧 seek 更快
        if start > 0:
            args += ["-ss", f"{start:.3f}"]
        args += ["-i", src]
        if end is not None and end != "":
            to = _sec(end)
            # end <= start 以前被静默跳过 → 输出 [start→文件尾]，用户看到的
            # 是「裁剪没生效」；与音频 _trim_windows 同口径直接报错
            if to <= start:
                raise VideoToolsError(400, "结束时间必须大于开始时间")
            out_dur = (to - start) / speed if abs(speed - 1.0) > 0.005 else (to - start)
            args += ["-t", f"{out_dur:.3f}"]
        elif duration is not None and duration != "":
            dur = _sec(duration)
            out_dur = dur / speed if abs(speed - 1.0) > 0.005 else dur
            args += ["-t", f"{out_dur:.3f}"]
        else:
            raise VideoToolsError(400, "时长裁剪需要 end 或 duration")
    elif tool == "crop":
        args += ["-i", src]
        # 兼容 FE 的 w/h 与文档 width/height
        w = int(_num(options.get("width", options.get("w")), 0, 2, 100000))
        h = int(_num(options.get("height", options.get("h")), 0, 2, 100000))
        x = int(_num(options.get("x"), 0, 0, 100000))
        y = int(_num(options.get("y"), 0, 0, 100000))
        if w < 2 or h < 2:
            raise VideoToolsError(400, "画面裁剪需要有效的宽高")
        vf_parts.append(f"crop={w}:{h}:{x}:{y}")
    elif tool == "resize":
        args += ["-i", src]
        mode = str(options.get("mode") or "longest")
        rw = int(_num(options.get("width", options.get("w")), 0, 0, 100000))
        rh = int(_num(options.get("height", options.get("h")), 0, 0, 100000))
        # 显式宽高 = 目标画布：等比缩进 + 黑边铺满（letterbox）
        if mode == "wh" or (rw >= 2 and rh >= 2 and mode != "percent"):
            if rw < 2 or rh < 2:
                raise VideoToolsError(400, "修改尺寸需要有效的宽高")
            # force_original_aspect_ratio=decrease 保持比例装入
            # pad 居中补黑边到精确 WxH
            vf_parts.append(
                f"scale={rw}:{rh}:force_original_aspect_ratio=decrease,"
                f"pad={rw}:{rh}:(ow-iw)/2:(oh-ih)/2:black"
            )
        else:
            val = _num(options.get("value"), 0, 1, 100000)
            if val <= 0:
                raise VideoToolsError(400, "修改尺寸需要有效的数值")
            if mode == "percent":
                vf_parts.append(f"scale=iw*{val / 100.0:.4f}:ih*{val / 100.0:.4f}")
            else:
                vf_parts.append(
                    f"scale='if(gt(iw,ih),{int(val)},-2)':'if(gt(iw,ih),-2,{int(val)})'"
                )
    elif tool == "transform":
        args += ["-i", src]
        rot = int(_num(options.get("rotate"), 0, -360, 360))
        flip = str(options.get("flip") or "")
        if flip == "horizontal":
            vf_parts.append("hflip")
        elif flip == "vertical":
            vf_parts.append("vflip")
        elif flip == "both":
            vf_parts.extend(["hflip", "vflip"])
        elif flip:
            raise VideoToolsError(400, "翻转方向无效")
        # 90 度倍数用 transpose；其它用 rotate 弧度
        if rot:
            r = rot % 360
            if r in (90, -270):
                vf_parts.append("transpose=1")  # 90 CW
            elif r in (270, -90):
                vf_parts.append("transpose=2")  # 90 CCW
            elif r in (180, -180):
                vf_parts.append("transpose=1,transpose=1")
            else:
                import math
                vf_parts.append(f"rotate={math.radians(r)}:ow=rotw({math.radians(r)}):oh=roth({math.radians(r)})")
        if not vf_parts:
            raise VideoToolsError(400, "变换需要旋转或翻转参数")
    elif tool == "cover":
        # 给视频嵌入封面图（不是从视频截帧）
        image = str(options.get("image") or options.get("cover_image") or "").strip().strip('"')
        if not image:
            raise VideoToolsError(400, "请选择封面图片")
        image = os.path.abspath(os.path.expanduser(image))
        if not os.path.isfile(image):
            raise VideoToolsError(400, f"封面图片不存在：{image}")
        iext = os.path.splitext(image)[1].lower()
        if iext not in IMAGE_EXTS:
            raise VideoToolsError(400, f"封面需是图片：{iext or '（无扩展名）'}")
        out_ext = os.path.splitext(out_path)[1].lower()
        # mkv：附件流；mp4/mov/m4v：attached_pic；其它容器不稳 → 要求输出 mp4
        if out_ext == ".mkv":
            mime = "image/png" if iext == ".png" else (
                "image/webp" if iext == ".webp" else "image/jpeg"
            )
            args += [
                "-i", src,
                "-attach", image,
                "-metadata:s:t", f"mimetype={mime}",
                "-metadata:s:t", f"filename={os.path.basename(image)}",
                "-c", "copy",
            ]
            return args + [out_path]
        if out_ext not in (".mp4", ".m4v", ".mov"):
            raise VideoToolsError(400, "嵌入封面请输出 mp4/mov/mkv")
        # 第二路视频流 = 封面；mjpeg 是 MP4 attached_pic 常见编码
        args += [
            "-i", src, "-i", image,
            "-map", "0:v:0", "-map", "0:a?",
            "-map", "1:v:0",
            "-c:v", "copy", "-c:a", "copy",
            "-c:v:1", "mjpeg",
            "-disposition:v:1", "attached_pic",
            "-id3v2_version", "3",
            "-metadata:s:v", "title=Album cover",
            "-metadata:s:v", "comment=Cover (front)",
        ]
        return args + [out_path]
    elif tool == "audio":
        # 提取音轨 → 单文件音频（-vn 去掉视频）
        args += ["-i", src, "-vn"]
        target = str(options.get("format") or options.get("audio_format") or "mp3").lower()
        if target.startswith("."):
            target = target[1:]
        if target not in AUDIO_FORMATS:
            raise VideoToolsError(400, f"音频格式必须是 {'/'.join(AUDIO_FORMATS)}")
        bitrate = str(options.get("bitrate") or "").strip()
        if target == "mp3":
            extra = ["-codec:a", "libmp3lame", "-b:a", bitrate or "192k"]
        elif target in ("m4a", "aac"):
            extra = ["-codec:a", "aac", "-b:a", bitrate or "192k"]
        elif target == "opus":
            extra = ["-codec:a", "libopus", "-b:a", bitrate or "128k"]
        elif target == "flac":
            extra = ["-codec:a", "flac"]
        else:  # wav
            extra = ["-codec:a", "pcm_s16le"]
        return args + extra + [out_path]
    elif tool == "frames":
        # 抽帧到序列文件（out_path 形如 dir/frame-%04d.jpg）
        args += ["-i", src]
        mode = str(options.get("mode") or "fps")
        val = _num(options.get("value"), 0, 0.01, 10000)
        if val <= 0:
            raise VideoToolsError(400, "帧提取需要有效的数值")
        if mode == "fps":
            vf = f"fps={val:.6g}"
        elif mode == "interval":
            # 每 val 秒 1 帧
            vf = f"fps=1/{val:.6g}"
        elif mode == "count":
            # process_one 注入 _fps（按时长均分）
            fps = float(options.get("_fps") or 0)
            if fps <= 0:
                raise VideoToolsError(400, "均匀抽帧需要有效时长")
            vf = f"fps={fps:.6g}"
        else:
            raise VideoToolsError(400, "帧提取模式必须是 fps / interval / count")
        args += ["-vf", vf]
        ext = os.path.splitext(out_path)[1].lower().lstrip(".") or "jpg"
        if ext == "png":
            args += ["-c:v", "png"]
        else:
            # mjpeg 质量 q:v 2 最好、9 最差
            q = int(_num(options.get("quality"), 2, 2, 31))
            args += ["-q:v", str(q)]
        # 序列：不写 -c:a
        return args + [out_path]
    elif tool == "gif":
        # 视频 → GIF：帧率 + 目标宽度（高度等比）
        args += ["-i", src, "-an"]
        fps = int(_num(options.get("fps"), 10, 1, 30))
        width = int(_num(options.get("width"), 0, 0, 4096))
        if width >= 2:
            if width % 2:
                width += 1
            scale = f"scale={width}:-2:flags=lanczos"
        else:
            # 未指定宽度：默认最长边不超过 480，避免 GIF 过大
            scale = "scale='min(480,iw)':-2:flags=lanczos"
        vf = f"fps={fps},{scale}"
        args += ["-vf", vf, "-loop", "0"]
        # GIF 专用编码，不走 libx264/aac
        return args + [out_path]
    elif tool == "compress":
        args += ["-i", src]
        crf = int(_num(options.get("crf"), 23, 0, 51))
        preset = str(options.get("preset") or "veryfast")
        if preset not in ("ultrafast", "superfast", "veryfast", "faster",
                          "fast", "medium", "slow", "slower", "veryslow"):
            preset = "veryfast"
        max_h = int(_num(options.get("max_height"), 0, 0, 4320))
        if max_h > 0:
            vf_parts.append(f"scale=-2:'min({max_h},ih)'")
        extra_out = ["-crf", str(crf), "-preset", preset]
    elif tool == "format":
        args += ["-i", src]
        target = str(options.get("target") or options.get("format") or "mp4").lower()
        if target not in FORMATS:
            raise VideoToolsError(400, f"输出格式必须是 {'/'.join(FORMATS)}")
        crf = int(_num(options.get("crf"), 23, 0, 51))
        # 按容器选编码，避免 webm 写 aac/libx264 非法组合
        if target == "webm":
            vcodec = "libvpx-vp9"
            acodec = "libopus"
            # VP9 CRF 过低（如 1）会慢到像卡死；实用区间 15–50
            crf = max(15, min(crf, 50))
            extra_out = [
                "-b:v", "0", "-crf", str(crf),
                "-deadline", "good", "-cpu-used", "2", "-row-mt", "1",
            ]
        elif target == "avi":
            vcodec = "mpeg4"
            acodec = "mp3"
            extra_out = ["-qscale:v", str(max(2, min(31, crf)))]
        else:
            extra_out = ["-crf", str(crf), "-preset", "veryfast"]
    else:
        args += ["-i", src]

    if vf_parts:
        args += ["-vf", ",".join(vf_parts)]
    if mute:
        audio_tail = ["-an"]
    else:
        audio_tail = (["-af", ",".join(af_parts)] if af_parts else []) + ["-c:a", acodec]

    # 统一重编码（trim 可能流拷，但为兼容统一编码）
    if tool == "trim":
        # 有 filter 或需要精确时重编码；无 filter 流拷更快
        if vf_parts:
            args += ["-c:v", vcodec, *extra_out, *audio_tail, out_path]
        else:
            # 精确裁剪仍重编码保证可播
            args += ["-c:v", vcodec, *extra_out, "-crf", str(crf), "-preset", preset,
                     *audio_tail, out_path]
        return args

    args += ["-c:v", vcodec, *extra_out, *audio_tail, out_path]
    return args


def build_merge_args(
    ffmpeg: str,
    srcs: list[str],
    out_path: str,
    metas: list[dict] | None = None,
) -> list[str]:
    """多路 filter_complex 拼接：统一分辨率/帧率/音频，避免 concat demuxer
    在参数不一致时只播得动第一段。"""
    if not srcs:
        raise VideoToolsError(400, "合并至少需要两个视频")
    metas = metas or [ffprobe_meta(p) for p in srcs]
    widths = [int(m.get("width") or 0) for m in metas]
    heights = [int(m.get("height") or 0) for m in metas]
    w = max([x for x in widths if x > 0], default=1280)
    h = max([x for x in heights if x > 0], default=720)
    # yuv420p 要求偶数
    w = w + (w % 2)
    h = h + (h % 2)
    fps = 30.0
    for m in metas:
        try:
            fr = float(m.get("fps") or 0)
            if 1 <= fr <= 120:
                fps = fr
                break
        except (TypeError, ValueError):
            pass

    args = [ffmpeg, "-y", "-hide_banner", "-nostdin", "-fflags", "+genpts"]
    for p in srcs:
        args += ["-i", p]

    fc: list[str] = []
    n = len(srcs)
    for i, m in enumerate(metas):
        dur = float(m.get("duration") or 0)
        if dur <= 0:
            dur = 5.0
        # 等比装入统一画布 + 补黑边，保证 concat 输入一致
        fc.append(
            f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
            f"fps={fps:.6g},format=yuv420p,setsar=1[v{i}]"
        )
        if m.get("audio"):
            fc.append(
                f"[{i}:a]aresample=44100,"
                f"asetpts=PTS-STARTPTS,"
                f"apad=whole_dur={dur:.3f},"
                f"atrim=duration={dur:.3f},asetpts=PTS-STARTPTS[a{i}]"
            )
        else:
            # 无音轨：垫等长静音，否则 concat 音视频长度对不齐
            fc.append(
                f"anullsrc=channel_layout=stereo:sample_rate=44100,"
                f"atrim=duration={dur:.3f},asetpts=PTS-STARTPTS[a{i}]"
            )
    ins = "".join(f"[v{i}][a{i}]" for i in range(n))
    fc.append(f"{ins}concat=n={n}:v=1:a=1[outv][outa]")

    args += [
        "-filter_complex", ";".join(fc),
        "-map", "[outv]", "-map", "[outa]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart",
        out_path,
    ]
    return args


def write_concat_list(paths: list[str], list_path: str) -> str:
    """兼容保留：concat demuxer 文本列表（当前合并已改 filter_complex）。"""
    lines = []
    for p in paths:
        esc = p.replace("'", "'\\''")
        lines.append(f"file '{esc}'")
    os.makedirs(os.path.dirname(list_path) or ".", exist_ok=True)
    with open(list_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return list_path


def unique_output_path(out_path: str) -> str:
    """输出路径唯一化：目标已存在则 stem 后加 -1/-2…，绝不覆盖已有文件。

    ffmpeg argv 带 -y，同名输出会无声覆盖——视频 process_one 与音频批量
    （同名不同目录的源 → 同一输出名）共用这一份，别再各写一份。与文件
    管理的 plan_renames/_unique_dest 不是同一语义（那边是改名计划表），
    不必合并。"""
    if not os.path.exists(out_path):
        return out_path
    stem, ext = os.path.splitext(out_path)
    i = 1
    while os.path.exists(f"{stem}-{i}{ext}"):
        i += 1
    return f"{stem}-{i}{ext}"


def output_name(src: str, tool: str, out_format: str = "mp4") -> str:
    stem = os.path.splitext(os.path.basename(src))[0]
    stem = re.sub(r"[^\w.\-一-鿿]+", "_", stem).strip("._") or "video"
    if tool == "cover":
        # 嵌入封面 → 仍是视频容器（默认 mp4）
        ext = str(out_format or "mp4").lower().lstrip(".")
        if ext not in ("mp4", "mov", "m4v", "mkv"):
            ext = "mp4"
        return f"{stem}-cover.{ext}"
    if tool == "audio":
        ext = str(out_format or "mp3").lower().lstrip(".")
        if ext not in AUDIO_FORMATS:
            ext = "mp3"
        return f"{stem}-audio.{ext}"
    if tool == "frames":
        # 输出目录名（内部是 frame-%04d.jpg 序列）
        return f"{stem}-frames"
    if tool == "gif":
        return f"{stem}.gif"
    ext = str(out_format or "mp4").lower().lstrip(".")
    if ext not in FORMATS:
        ext = "mp4"
    return f"{stem}-{tool}.{ext}"


def _progress_out_seconds(line: str):
    """解析 ffmpeg -progress 行 → 已编码秒数；无则 None。"""
    line = (line or "").strip()
    if line.startswith("out_time_us="):
        try:
            return max(0.0, int(line.split("=", 1)[1]) / 1_000_000.0)
        except ValueError:
            return None
    if line.startswith("out_time_ms="):
        # 历史行为：部分构建的 out_time_ms 实际是微秒
        try:
            return max(0.0, int(line.split("=", 1)[1]) / 1_000_000.0)
        except ValueError:
            return None
    if line.startswith("out_time="):
        raw = line.split("=", 1)[1].strip()
        if raw.startswith("-"):
            return None
        m = re.match(r"(\d+):(\d+):(\d+(?:\.\d+)?)", raw)
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    return None


def run_ffmpeg(
    argv: list[str],
    timeout: int = 3600,
    progress_cb=None,
    duration: float = 0.0,
) -> None:
    """跑 ffmpeg；非零退出 → 422 + stderr 尾部。
    progress_cb(0..1) 经 -progress pipe:1 上报（可选）。"""
    cmd = list(argv)
    want_progress = bool(progress_cb and duration > 0)
    if want_progress:
        # 输出文件是最后一项；-progress 写在输出前
        out_path = cmd[-1]
        cmd = cmd[:-1] + ["-progress", "pipe:1", "-nostats", out_path]
    stderr_tail: list[str] = []

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE if want_progress else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            **_child_kwargs(),
        )
    except FileNotFoundError as e:
        raise VideoToolsError(503, "FFmpeg 不可用") from e

    import threading

    def _drain_stderr():
        try:
            for line in proc.stderr:
                stderr_tail.append(line)
                if len(stderr_tail) > 40:
                    del stderr_tail[: len(stderr_tail) - 40]
        except Exception as e:
            log.debug("读取 ffmpeg stderr 失败（进程可能已退出）：%s", e)
        finally:
            if proc.stderr:
                proc.stderr.close()

    t_err = threading.Thread(target=_drain_stderr, daemon=True)
    t_err.start()

    # 超时必须独立于读循环：进度模式下 `for line in proc.stdout` 是阻塞读，
    # ffmpeg 卡死时它永不返回，排在后面的 proc.wait(timeout) 根本排不上队
    # ——timeout_sec 曾因此形同虚设。watchdog 到点 kill，管道随进程死亡关闭，
    # 读循环收到 EOF 退出，主流程按超时收尾（kill + 500）。
    finished = threading.Event()
    deadline_hit = threading.Event()

    def _watchdog():
        if finished.wait(timeout):
            return          # 正常收尾，不打扰
        if proc.poll() is None:
            deadline_hit.set()
            try:
                proc.kill()
            except OSError:
                pass

    if timeout and timeout > 0:
        threading.Thread(target=_watchdog, daemon=True).start()

    last_pct = -1
    try:
        if want_progress and proc.stdout:
            for line in proc.stdout:
                sec = _progress_out_seconds(line)
                if sec is None:
                    continue
                pct = max(0.0, min(1.0, sec / float(duration)))
                ip = int(pct * 100)
                if ip != last_pct:
                    last_pct = ip
                    try:
                        progress_cb(pct)
                    except Exception as e:
                        log.debug("进度回调抛错（不中断编码）：%s", e)
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired as e:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except Exception as e:
            log.debug("kill 后等待 ffmpeg 退出失败（忽略）：%s", e)
        raise VideoToolsError(500, f"处理超时（{timeout}s）") from e
    finally:
        finished.set()
        if proc.stdout:
            try:
                proc.stdout.close()
            except Exception as e:
                log.debug("关闭 ffmpeg stdout 失败（收尾兜底）：%s", e)
        t_err.join(timeout=1)

    if deadline_hit.is_set():
        # watchdog 到点杀的进程：读循环与 wait 都"正常"返回，
        # 超时只能在这里报（收尾语义与 TimeoutExpired 分支一致）
        raise VideoToolsError(500, f"处理超时（{timeout}s）")

    if proc.returncode != 0:
        msg = "\n".join(x.rstrip("\n") for x in stderr_tail[-8:]).strip()
        if not msg:
            msg = f"ffmpeg exit {proc.returncode}"
        raise VideoToolsError(422, f"处理失败：{msg}")


def _parse_ffmpeg_info(text: str, out: dict) -> None:
    """解析 `ffmpeg -i` 的 stderr（纯函数便于测试）：时长/编码/分辨率/fps/音轨。"""
    m = re.search(r"Duration:\s*(\d+):(\d{2}):(\d{2}(?:\.\d+)?)", text)
    if m and out.get("duration") is None:
        h, mi, s = m.groups()
        out["duration"] = int(h) * 3600 + int(mi) * 60 + float(s)
    for line in text.splitlines():
        if " Video: " in line and out.get("width") is None:
            out["video"] = re.split(r"[ (,]", line.split("Video:", 1)[1].strip(),
                                    maxsplit=1)[0] or None
            mres = re.search(r"(\d{2,5})x(\d{2,5})", line)
            if mres:
                out["width"], out["height"] = int(mres.group(1)), int(mres.group(2))
            mfps = re.search(r"([\d.]+)\s*fps", line)
            if mfps and out.get("fps") is None:
                try:
                    out["fps"] = float(mfps.group(1))
                except ValueError:
                    pass
        elif " Audio: " in line and out.get("audio") is None:
            out["audio"] = re.split(r"[ (,]", line.split("Audio:", 1)[1].strip(),
                                    maxsplit=1)[0] or None
            rate = re.search(r"(\d+) Hz", line)
            if rate:
                out["sample_rate"] = int(rate.group(1))


def _ffmpeg_info_meta(src: str, out: dict) -> None:
    """无 ffprobe 的兜底探测：imageio-ffmpeg 只带 ffmpeg 不带 ffprobe，
    而 `ffmpeg -i` 的 stderr 里有同样的流信息。"""
    ff = find_ffmpeg()
    if not ff:
        return
    try:
        r = subprocess.run(
            [ff, "-hide_banner", "-i", src],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            **_child_kwargs(),
        )
    except Exception:
        return
    _parse_ffmpeg_info(r.stderr or "", out)


def ffprobe_meta(src: str) -> dict:
    """时长/分辨率/编码/音轨/帧率/体积。ffprobe 缺失或失败时用 ffmpeg -i 兜底，
    否则 imageio-ffmpeg 这类只带 ffmpeg 的安装方式会让"有没有音轨"永远测不准。"""
    out = {
        "duration": None, "width": None, "height": None,
        "video": None, "audio": None, "size": 0, "fps": None,
    }
    try:
        out["size"] = os.path.getsize(src)
    except OSError:
        pass
    fp = find_ffprobe()
    if not fp:
        _ffmpeg_info_meta(src, out)
        return out
    try:
        r = subprocess.run(
            [fp, "-v", "error",
             "-show_entries",
             "format=duration,size:stream=codec_name,codec_type,width,height,avg_frame_rate,r_frame_rate,sample_rate",
             "-of", "json", src],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            **_child_kwargs(),
        )
        import json
        data = json.loads(r.stdout or "{}")
    except Exception:
        _ffmpeg_info_meta(src, out)
        return out
    try:
        if (data.get("format") or {}).get("duration"):
            out["duration"] = float(data["format"]["duration"])
    except (TypeError, ValueError):
        pass
    try:
        if (data.get("format") or {}).get("size"):
            out["size"] = int(data["format"]["size"])
    except (TypeError, ValueError):
        pass
    for st in data.get("streams") or []:
        ctype = st.get("codec_type")
        if ctype == "video" and out["width"] is None:
            out["width"] = st.get("width")
            out["height"] = st.get("height")
            out["video"] = st.get("codec_name")
            if out["fps"] is None:
                out["fps"] = _parse_rate(st.get("avg_frame_rate")) or _parse_rate(
                    st.get("r_frame_rate")
                )
        elif ctype == "audio" and out["audio"] is None:
            out["audio"] = st.get("codec_name")
            if str(st.get("sample_rate", "")).isdigit():
                out["sample_rate"] = int(st["sample_rate"])
    return out


def frame_timestamps(duration: float, count: int = 12) -> list[float]:
    """把时长均分成 count 段，取每段中点作为抽帧时间点（秒）。

    用中点而不是起点：起点常是黑场/片头，中点采样更能代表这一段画面。"""
    try:
        dur = float(duration or 0)
    except (TypeError, ValueError):
        return []
    if dur <= 0:
        return []
    n = max(1, min(24, int(count or 1)))
    return [round(dur * (i + 0.5) / n, 3) for i in range(n)]


def build_frame_args(ffmpeg: str, src: str, ts: float, width: int = 96) -> list[str]:
    """单帧抽取命令：-ss 放在 -i 之前（输入定位，走索引，大文件也快）。"""
    w = max(32, min(480, int(width or 96)))
    return [
        ffmpeg, "-v", "error",
        "-ss", f"{max(0.0, float(ts)):.3f}",
        "-i", src,
        "-frames:v", "1",
        "-vf", f"scale={w}:-2",
        "-f", "image2pipe", "-vcodec", "mjpeg", "-",
    ]


def extract_frames(src: str, count: int = 12, width: int = 96,
                   duration: float | None = None, *, store=None) -> list[dict]:
    """按时间轴均匀抽 N 帧缩略图（JPEG data URL），给剪辑页的胶片条用。

    以前这一步在浏览器里做：再开一个 <video> 对它 seek 十几次——大视频
    等于让 WebView 整段解码，主线程直接被拖死。改由 ffmpeg 用输入定位
    逐帧抓，既不占渲染线程，也不依赖浏览器能不能解这个编码。
    单帧失败跳过（不因某一段抓不到就让整条胶片空掉）。"""
    import base64
    ffmpeg = require_ffmpeg()
    if duration is None:
        duration = ffprobe_meta(src).get("duration") or 0
    out: list[dict] = []
    # 总预算：个别容器没有关键帧索引时，-ss 可能退化成「从头解码」，一次
    # 就要几十秒；与其让入口一直转圈，不如抓到几帧就先返回（够做胶片了）。
    deadline = time.monotonic() + 8.0
    for ts in frame_timestamps(duration, count):
        if time.monotonic() > deadline:
            break
        try:
            r = subprocess.run(
                build_frame_args(ffmpeg, src, ts, width),
                capture_output=True, timeout=8, **_child_kwargs())
        except Exception as exc:
            log.debug("跳过无法提取的视频帧，时间点 %s（%s）", ts, type(exc).__name__)
            continue
        if r.returncode != 0 or not r.stdout:
            continue
        out.append({
            "t": ts,
            "url": store(ts, r.stdout) if store else "data:image/jpeg;base64," + base64.b64encode(r.stdout).decode("ascii"),
        })
    return out


def _parse_rate(s):
    """ffprobe '30000/1001' 或 '30' → float fps；无效返回 None。"""
    if not s:
        return None
    s = str(s).strip()
    if s in ("0/0", "0"):
        return None
    try:
        if "/" in s:
            a, b = s.split("/", 1)
            b = float(b)
            if b == 0:
                return None
            return float(a) / b
        return float(s)
    except (TypeError, ValueError, ZeroDivisionError):
        return None


def process_one(
    tool: str,
    options: dict,
    src: str,
    out_dir: str,
    progress_cb=None,
) -> dict:
    """单文件处理（merge 请走 run）。progress_cb(0..1) 单文件内进度。"""
    ffmpeg = require_ffmpeg()
    options = options or {}
    src_meta = ffprobe_meta(src)
    try:
        duration = float(src_meta.get("duration") or 0)
    except (TypeError, ValueError):
        duration = 0.0

    if tool == "audio" and not src_meta.get("audio"):
        raise VideoToolsError(400, f"该视频没有音轨：{os.path.basename(src)}")

    if tool == "frames" and str(options.get("mode") or "fps") == "count":
        n = int(_num(options.get("value"), 0, 1, 10000))
        if n < 1:
            raise VideoToolsError(400, "抽帧数量需 ≥ 1")
        if duration <= 0:
            raise VideoToolsError(400, "无法读取时长，不能按数量均匀抽帧")
        options = {**options, "_fps": n / duration}

    fmt = "mp4"
    if tool == "cover":
        src_ext = os.path.splitext(src)[1].lower().lstrip(".")
        fmt = src_ext if src_ext in ("mp4", "mov", "mkv") else "mp4"
    elif tool == "audio":
        fmt = str(options.get("format") or "mp3").lower().lstrip(".")
        if fmt not in AUDIO_FORMATS:
            fmt = "mp3"
    elif tool == "frames":
        fmt = str(options.get("format") or "jpg").lower().lstrip(".")
        if fmt not in FRAME_FORMATS:
            fmt = "jpg"
    elif tool == "gif":
        fmt = "gif"
    elif options.get("format"):
        fmt = str(options["format"]).lower()

    if tool == "frames":
        name = output_name(src, tool)
        frame_dir = os.path.join(out_dir, name)
        # 同日多次：目录已存在则加序号，避免覆盖
        base_dir = frame_dir
        n = 1
        while os.path.isdir(frame_dir) and os.listdir(frame_dir):
            frame_dir = f"{base_dir}-{n}"
            n += 1
        os.makedirs(frame_dir, exist_ok=True)
        pattern = os.path.join(frame_dir, f"frame-%04d.{fmt}")
        argv = build_args(tool, options, [src], pattern, ffmpeg)
        run_ffmpeg(
            argv,
            timeout=int(options.get("timeout_sec") or 3600),
            progress_cb=progress_cb,
            duration=duration,
        )
        files = sorted(
            f for f in os.listdir(frame_dir)
            if f.lower().endswith(f".{fmt}")
        )
        if not files:
            raise VideoToolsError(422, "未抽出任何帧（视频过短或参数无效）")
        total = sum(
            os.path.getsize(os.path.join(frame_dir, f)) for f in files
        )
        return {
            "name": os.path.basename(frame_dir),
            "path": frame_dir,
            "bytes": total,
            "src": src,
            "tool": tool,
            "count": len(files),
            "format": fmt,
            **{k: src_meta.get(k) for k in ("duration", "width", "height", "video", "audio")},
        }

    name = output_name(
        src, tool,
        fmt if tool in ("cover", "audio", "gif") else options.get("format", ""),
    )
    out_path = os.path.join(out_dir, name)
    if os.path.abspath(out_path) == os.path.abspath(src):
        stem, ext = os.path.splitext(out_path)
        out_path = f"{stem}-out{ext}"
    # 所有导出共用一个目录：同名已存在就加 -1/-2，绝不覆盖上一批
    out_path = unique_output_path(out_path)
    name = os.path.basename(out_path)
    os.makedirs(out_dir, exist_ok=True)
    argv = build_args(tool, options, [src], out_path, ffmpeg)
    run_ffmpeg(
        argv,
        timeout=int(options.get("timeout_sec") or 3600),
        progress_cb=progress_cb,
        duration=duration,
    )
    size = os.path.getsize(out_path)
    if size <= 0:
        raise VideoToolsError(422, "输出文件为空")
    if tool == "audio":
        # 音频无视频流，ffprobe 的 width 为空是正常的
        return {
            "name": name, "path": out_path, "bytes": size,
            "src": src, "tool": tool,
            "duration": src_meta.get("duration"),
            "audio": src_meta.get("audio"),
        }
    meta = ffprobe_meta(out_path)
    return {
        "name": name, "path": out_path, "bytes": size,
        "src": src, "tool": tool, **meta,
    }


def process_merge(options: dict, srcs: list[str], out_dir: str, progress_cb=None) -> dict:
    ffmpeg = require_ffmpeg()
    if len(srcs) < 2:
        raise VideoToolsError(400, "合并至少需要两个视频")
    os.makedirs(out_dir, exist_ok=True)
    stamp = date.today().strftime("%Y%m%d")
    # 同日同一秒的两次合并也要唯一，不覆盖已有结果
    out_path = unique_output_path(
        os.path.join(out_dir, f"merged-{stamp}-{int(time.time())}.mp4"))
    metas = [ffprobe_meta(p) for p in srcs]
    duration = 0.0
    for m in metas:
        try:
            duration += float(m.get("duration") or 0)
        except (TypeError, ValueError):
            pass
    argv = build_merge_args(ffmpeg, srcs, out_path, metas=metas)
    run_ffmpeg(
        argv,
        timeout=int((options or {}).get("timeout_sec") or 7200),
        progress_cb=progress_cb,
        duration=duration,
    )
    if not os.path.isfile(out_path) or os.path.getsize(out_path) <= 0:
        raise VideoToolsError(422, "合并输出文件为空")
    meta = ffprobe_meta(out_path)
    # 拼接失败常见表现：有文件但无视频流 → 后面播不动
    if not meta.get("width"):
        raise VideoToolsError(422, "合并结果无法解析（编码失败或无视频流）")
    return {
        "name": os.path.basename(out_path),
        "path": out_path,
        "bytes": os.path.getsize(out_path),
        "tool": "merge",
        "srcs": srcs,
        **meta,
    }


def run(
    tool: str,
    options: dict,
    srcs: list[str],
    out_dir: str,
    progress_cb=None,
) -> dict:
    """API 入口：校验 → 分发 → 结果列表。
    progress_cb(i, n, file_frac)：第 i 个文件（0-based）、共 n 个、该文件 0..1。"""
    require_ffmpeg()
    paths = validate_srcs(srcs)
    options = options or {}
    if tool not in MVP_TOOLS:
        raise VideoToolsError(400, f"暂不支持的工具：{tool}")
    if tool == "merge":
        def _merge_prog(frac):
            if progress_cb:
                progress_cb(0, 1, frac)
        results = [process_merge(options, paths, out_dir, progress_cb=_merge_prog)]
        return {
            "ok": True, "tool": tool, "count": 1, "failed": [],
            "results": results, "path": out_dir,
        }
    results = []
    failed = []
    n = len(paths)
    for i, p in enumerate(paths):
        def _one_prog(frac, _i=i, _n=n):
            if progress_cb:
                progress_cb(_i, _n, frac)
        try:
            results.append(process_one(tool, options, p, out_dir, progress_cb=_one_prog))
        except VideoToolsError as e:
            if e.status == 400:
                raise
            failed.append({"name": os.path.basename(p), "error": e.message})
        except Exception as e:
            failed.append({"name": os.path.basename(p), "error": str(e) or "处理失败"})
    if not results and failed:
        raise VideoToolsError(422, f"全部失败：{failed[0]['error']}")
    return {
        "ok": True,
        "tool": tool,
        "count": len(results),
        "failed": failed,
        "results": results,
        "path": out_dir,
    }
