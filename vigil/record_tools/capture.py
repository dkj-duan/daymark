"""ffmpeg 采集管线：命令组装/编码器选择/扬声器与麦克风采集/时长探测等工具。"""
from __future__ import annotations

import math
import os
import re
import subprocess
import threading
import time

from ..tools import record_capture as cap
from ..settings_contract import record_max_mbps
from ._base import log
from .windows import monitors
REC_BORDER = 4
REC_INSET = 0   # 历史：曾为挡红框内缩 B+2；WDA 排除后保留常量兼容旧测试/调用

# Win10 2004+：系统截图 / gdigrab / 多数录屏 API 都不采集带此亲和的窗口。
# 实测 gdigrab 会采走 WS_EX_LAYERED（CAPTUREBLT），只有 WDA 能把悬浮条挡在成片外。
WDA_EXCLUDEFROMCAPTURE = 0x00000011


def _real_hwnd(widget) -> int:
    """Tk 的 overrideredirect Toplevel：winfo_id 是 TkChild，要沿
    GetParent 链上到 TkTopLevel 才是能设 exstyle / affinity 的真窗口。"""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        h = int(widget.winfo_id())
        top = h
        while h:
            top = h
            h = user32.GetParent(h)
        return int(top)
    except Exception:
        return 0


def _exclude_from_capture(widget_or_hwnd) -> bool:
    """让窗口对录屏/截图不可见（用户仍看得见）。失败返回 False。"""
    try:
        import ctypes
        if isinstance(widget_or_hwnd, int):
            hwnd = widget_or_hwnd
        else:
            hwnd = _real_hwnd(widget_or_hwnd)
        if not hwnd:
            return False
        ok = ctypes.windll.user32.SetWindowDisplayAffinity(
            ctypes.c_void_p(hwnd), WDA_EXCLUDEFROMCAPTURE)
        return bool(ok)
    except Exception as e:
        log.debug("SetWindowDisplayAffinity 失败：%s", e)
        return False


# ============================ 参数组装（纯函数） ============================

def build_ffmpeg_cmd(ffmpeg: str, out_path: str, *, x: int = 0, y: int = 0,
                     w: int = 0, h: int = 0, fps: int = 30,
                     window_hwnd: int | None = None,
                     capture_size: tuple | None = None,
                     src: dict | None = None, encoder: str = "libx264",
                     quality: str = "balanced", segment_sec: int = 0,
                     start_number: int = 0, max_bps: int = 0) -> list[str]:
    """录制命令组装——真正的组装在 record_capture，这里只做新旧两套入参的映射。

    老调用（x/y/w/h + window_hwnd/capture_size）保持兼容：单文件、libx264。
    新链路传 src + encoder + quality + segment_sec（分段 + 硬件编码器）。

    引擎取舍更新（2026-10 实测，别再照旧注释回退）：
    - ddagrab（DXGI 桌面复制）升为主路径：静止桌面不产帧的老毛病出在
      dup_frames 的默认值上，现版本默认 true，实测 6 秒满 179 帧、时长正确；
      同场景 gdigrab 只有 168 帧（28fps，掉帧）。
    - 硬件编码器**必须探测**：本机 RTX 2060 的驱动只提供 NVENC API 13.0，
      ffmpeg 9 要求 13.1，直接不可用；探测不过就用 libx264。
    - 窗口模式仍走 PrintWindow 管道（要能跟住被移动的窗口），取不到尺寸时
      回落 gdigrab hwnd（GPU 合成窗口会黑，但总比录不到强）。"""
    if src is None:
        if window_hwnd and capture_size:
            src = cap.pipe_source(capture_size[0], capture_size[1])
        elif window_hwnd:
            src = cap.hwnd_source(window_hwnd)
        else:
            src = cap.gdigrab_source(x, y, w, h)
    return cap.build_record_cmd(ffmpeg, out_path, src, fps=fps, encoder=encoder,
                                quality=quality, segment_sec=segment_sec,
                                start_number=start_number, max_bps=max_bps)


def ddagrab_stub(output_idx: int) -> dict:
    """预热/探测用的小块 ddagrab 替身源（键种类真实、开销最小）。"""
    return cap.ddagrab_source(output_idx, 0, 0, 640, 360)


def gdigrab_stub() -> dict:
    """预热/探测用的小块 gdigrab 替身源。"""
    return cap.gdigrab_source(0, 0, 640, 360)


_probe_cache: dict = {"key": "", "dda_map": {}, "encoders": {}}


def _dda_map(ffmpeg: str) -> dict[int, int]:
    """显示器索引 → DDA 输出号。进程内缓存，屏幕布局变了才重探。"""
    ms = monitors()
    key = ffmpeg + "|" + ";".join(
        f"{m['x']},{m['y']},{m['w']}x{m['h']}" for m in ms)
    if _probe_cache["key"] != key:
        try:
            _probe_cache["dda_map"] = cap.probe_dda_map(ffmpeg, ms)
        except Exception:
            log.warning("桌面复制探测异常，本轮录制走 gdigrab", exc_info=True)
            _probe_cache["dda_map"] = {}
        _probe_cache["key"] = key
    return _probe_cache["dda_map"]


_PROBE_EVENTS: dict = {}
_PROBE_EVENTS_LOCK = threading.Lock()


def _probe_and_set(ffmpeg: str, src: dict, prefer: str, fps: int,
                   quality: str, key: tuple, ev: threading.Event) -> None:
    """后台探测并写缓存；无论如何都放行等待者（失败落 libx264）。"""
    try:
        _probe_cache["encoders"][key] = cap.pick_encoder(
            ffmpeg, src, prefer, fps, quality)
    except Exception:
        log.warning("编码器探测异常，用 libx264", exc_info=True)
        _probe_cache["encoders"][key] = "libx264"
    finally:
        ev.set()


def _pick_encoder(ffmpeg: str, src: dict, prefer: str, fps: int,
                  quality: str, block: bool = True, wait: float = 0.0) -> str:
    """编码器探测缓存：同一（偏好, 源类型, 帧率）只探一次（每个候选 1 秒）。

    画质档**不进缓存键**——硬件编码器可用性只取决于编码器与帧格式，与
    cq/crf 数值无关（2026-10-25 真实翻车：换画质档 = 冷缓存 = 开录先落
    libx264，一秒后探测才完成，N 卡全程没用上）。

    block=False 时**不等完整探测**：拿不到缓存就先用 libx264，同时把探测
    丢到后台线程——探测三个硬件候选要 3 秒，卡在开录前就是把用户开头几秒
    录丢了。但 wait>0 时会给在途探测一个短等待（开录路径传 2.5s，配合
    倒计时窗口里的预热，正常情况一进等待就有结论）。用户显式点名硬件
    编码器时（block=True）同步等到底，那是他选的。"""
    key = (prefer, src["kind"], int(fps))
    # 倒计时预热和实际开录可能重叠，避免同时启动两套高帧率采集探测。
    with _PROBE_EVENTS_LOCK:
        cached = _probe_cache["encoders"].get(key)
        if cached:
            return cached
        ev = _PROBE_EVENTS.get(key)
        owner = ev is None or ev.is_set()
        if owner:
            ev = _PROBE_EVENTS[key] = threading.Event()
    if not owner:
        # 预热进程若失去响应，开录不能无限等下去。
        ev.wait(5.0 if block else wait)
        return _probe_cache["encoders"].get(key) or "libx264"
    if not block:
        threading.Thread(target=_probe_and_set,
                         args=(ffmpeg, src, prefer, fps, quality, key, ev),
                         name="vigil-enc-probe", daemon=True).start()
        if wait > 0:
            ev.wait(wait)
            return _probe_cache["encoders"].get(key) or "libx264"
        return "libx264"
    _probe_and_set(ffmpeg, src, prefer, fps, quality, key, ev)
    return _probe_cache["encoders"].get(key) or "libx264"


def warm_capture_probe(ffmpeg: str, fps: int = 30) -> None:
    """录制页加载时预热探测：显示器映射 + 自动档编码器，都缓存起来。

    必须按**真实源种类与帧率**预热：ddagrab 与 gdigrab 是不同的缓存键
    （帧格式不同、探测结论不同），只探 gdigrab/30fps 的话，ddagrab 机器
    或 60fps 设置下真正开录那次仍是冷缓存。"""
    if not ffmpeg:
        return

    def _warm():
        try:
            mapped = _dda_map(ffmpeg)
            f = max(1, int(fps or 30))
            if mapped:
                src = ddagrab_stub(min(mapped.values()))
            else:
                src = cap.gdigrab_source(0, 0, 640, 360)
            _pick_encoder(ffmpeg, src, "auto", f, "balanced", block=True)
        except Exception:
            log.info("采集能力预热失败（录制时再按需探测）", exc_info=True)

    threading.Thread(target=_warm, name="vigil-cap-warm", daemon=True).start()


def capture_info(ffmpeg: str) -> dict:
    """录制页要显示的采集能力（探测结果进程内缓存，不重复花钱）。

    只报「这台机器有什么」，不报「这次用了什么」——后者在 status().pipeline。"""
    if not ffmpeg:
        return {"ffmpeg": False, "ddagrab": [], "encoders": ["libx264"]}
    try:
        mapped = _dda_map(ffmpeg)
    except Exception:
        log.warning("采集能力探测失败，界面按无桌面复制显示", exc_info=True)
        mapped = {}
    try:
        hw = cap.built_in_encoders(ffmpeg)
    except Exception:
        log.warning("编码器清单读取失败", exc_info=True)
        hw = []
    return {"ffmpeg": True,
            "ddagrab_monitors": sorted(mapped),
            "ddagrab_available": bool(mapped),
            "encoders": ["libx264"] + hw}


def _pipeline_for(ffmpeg: str, meta: dict, rect: tuple, capture_size) -> dict:
    """这一录的采集源 / 编码器 / 分段秒数。探测失败一律降级，绝不录不了。"""
    mode = str(meta.get("mode") or "screen")
    engine = str(meta.get("engine") or "auto")
    quality = str(meta.get("quality") or "balanced")
    prefer = str(meta.get("encoder") or "auto")
    fps = int(meta.get("fps") or 30)
    try:
        seg_sec = max(0, int(meta.get("segment_sec", cap.DEFAULT_SEGMENT_SEC)))
    except (TypeError, ValueError):
        seg_sec = cap.DEFAULT_SEGMENT_SEC
    if seg_sec and seg_sec < cap.MIN_SEGMENT_SEC:
        seg_sec = cap.MIN_SEGMENT_SEC
    if mode == "window":
        src = (cap.pipe_source(capture_size[0], capture_size[1])
               if capture_size else cap.hwnd_source(int(meta.get("window_hwnd") or 0)))
    else:
        src = cap.pick_source(mode, rect, monitors(),
                              {} if engine == "gdigrab" else _dda_map(ffmpeg),
                              engine=engine)
    encoder = _pick_encoder(ffmpeg, src, prefer, fps, quality,
                            block=(prefer != "auto"),
                            wait=(0.0 if prefer != "auto" else 2.5))
    w, h = capture_size or rect[2:]
    # 若编码器回退，仍沿用用户在设置页看到的空间预算。
    max_bps = cap.video_limit(w, h, fps, quality, prefer, record_max_mbps(meta.get("max_mbps")))
    info = {"source": src["kind"], "output_idx": src.get("output_idx"),
            "encoder": encoder, "quality": quality, "segment_sec": seg_sec,
            "fps": fps, "max_bps": max_bps,
            "fallback": prefer != "auto" and encoder != cap.encoder_candidates(prefer)[0]}
    log.info("采集链：%s", info)
    return {"src": src, "encoder": encoder, "quality": quality,
            "segment_sec": seg_sec, "max_bps": max_bps, "info": info}


def speaker_loopback() -> tuple | None:
    """默认输出设备的 WASAPI loopback 采样参数 (rate, channels)。

    未安装 pyaudiowpatch 或枚举失败返回 None。"""
    try:
        import pyaudiowpatch as pyaudio
    except ImportError:
        return None
    try:
        p = pyaudio.PyAudio()
        try:
            wasapi = p.get_host_api_info_by_type(pyaudio.paWASAPI)
            default_out = p.get_device_info_by_index(wasapi["defaultOutputDevice"])
            dev = None
            for lb in p.get_loopback_device_info_generator():
                if default_out["name"] in lb["name"]:
                    dev = lb
                    break
            if dev is None:
                for lb in p.get_loopback_device_info_generator():
                    dev = lb
                    break
            if dev is None:
                return None
            return int(dev["defaultSampleRate"]), max(1, int(dev["maxInputChannels"]))
        finally:
            p.terminate()
    except Exception as e:
        log.warning("loopback 枚举失败：%s", e)
        return None


def speaker_available() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("pyaudiowpatch") is not None
    except Exception:
        return False


def _audio_wav_writer(spec: dict, abort: threading.Event):
    """音频录制线程：系统声音（WASAPI loopback）或麦克风 → WAV 文件。

    预热期间打开设备，采集线程通过 take 控制哪些音频块允许写入。"""
    path, kind = spec["path"], spec["kind"]
    import wave
    try:
        import pyaudiowpatch as pyaudio
    except ImportError:
        log.warning("pyaudiowpatch 未安装，%s 不录制", kind)
        spec["ready"].set()
        return
    p = None
    wf = None
    stream = None
    try:
        p = pyaudio.PyAudio()
        if kind == "speaker":
            wasapi = p.get_host_api_info_by_type(pyaudio.paWASAPI)
            default_out = p.get_device_info_by_index(wasapi["defaultOutputDevice"])
            dev = None
            for lb in p.get_loopback_device_info_generator():
                if default_out["name"] in lb["name"]:
                    dev = lb
                    break
            if dev is None:
                for lb in p.get_loopback_device_info_generator():
                    dev = lb
                    break
        else:
            devices = _mic_inputs(p, pyaudio.paWASAPI)
            dev = devices.get(spec["device"]) if spec.get("device") else p.get_default_input_device_info()
        if dev is None:
            log.warning("未找到%s设备，%s 不录制", "loopback" if kind == "speaker" else "输入",
                        kind)
            spec["ready"].set()
            return
        rate = int(dev["defaultSampleRate"])
        ch = max(1, int(dev["maxInputChannels"]))
        wf = wave.open(path, "wb")
        wf.setnchannels(ch)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        stream = p.open(format=pyaudio.paInt16, channels=ch, rate=rate,
                        input=True, input_device_index=int(dev["index"]),
                        frames_per_buffer=1024)
        silence_stream = None
        if kind == "speaker":
            # 蓝牙等端点在静音时会休眠，loopback 一个包都不产（read 永久
            # 阻塞，已实翻车）。全程向默认输出喂静音，强制端点保持活跃——
            # WASAPI 共享模式混音，不影响用户正在听的内容
            out_idx = int(wasapi["defaultOutputDevice"])   # 默认输出设备索引
            try:
                silence_stream = p.open(
                    format=pyaudio.paInt16, channels=ch, rate=rate,
                    output=True, output_device_index=out_idx,
                    frames_per_buffer=1024)

                def _feed_silence():
                    zeros = bytes(1024 * ch * 2)
                    while not abort.is_set():
                        try:
                            silence_stream.write(zeros)
                        except Exception:
                            log.debug("录音静音流写入失败，结束静音馈入", exc_info=True)
                            break

                threading.Thread(target=_feed_silence,
                                 name="vigil-record-silence", daemon=True).start()
            except Exception as e:
                log.warning("静音馈入流打开失败（蓝牙设备静音期可能录不到）：%s", e)
        last_peak = -60.0
        spec["ready"].set()
        log.info("%s 采集：%s（%dHz %dch → %s）",
                 "系统声音" if kind == "speaker" else "麦克风",
                 dev["name"], rate, ch, os.path.basename(path) if isinstance(path, (str, os.PathLike)) else "试音")
        # 预热、暂停时只排空设备缓冲，不写文件。跨越暂停/继续边界的
        # 整个音频块都丢弃，避免把暂停期间的谈话拼进成片。
        while not abort.is_set():
            take = spec["take"]
            muted = spec.get("muted")
            data = stream.read(1024, exception_on_overflow=False)
            if take is None or take != spec["take"] or abort.is_set():
                last_peak = -60.0
                continue
            # 静音仍写等长 PCM，防止重新开麦时音画错位。跨边界的音频块也静音。
            if muted or spec.get("muted"):
                data = bytes(len(data))
                last_peak = -60.0
            wf.writeframes(data)
            # int16 PCM 峰值（dBFS），缓慢回落以便页面低频轮询也能看到短音。
            samples = memoryview(data).cast("h")
            peak = max(abs(min(samples, default=0)), max(samples, default=0))
            db = max(-60.0, 20 * math.log10(max(1, peak) / 32768))
            last_peak = max(db, last_peak - 40 * len(samples) / (ch * rate))
            spec["meter"] = (take, time.monotonic(), round(last_peak))
            spec["peak_db"] = max(spec.get("peak_db", -60), round(db))
    except Exception:
        spec["interrupted"] = True
        log.exception("%s 采集线程异常", kind)
    finally:
        spec["ready"].set()
        for closer in ((lambda: stream and stream.close()),
                       (lambda: wf and wf.close()),
                       (lambda: p and p.terminate())):
            try:
                closer()
            except Exception as e:
                log.debug("停止扬声器录制时清理资源失败（忽略）：%s", e)


def _mic_inputs(p, host_type) -> dict:
    """枚举与录制共用 WASAPI 设备名，排除扬声器回环并区分同名设备。"""
    host = p.get_host_api_info_by_type(host_type)
    devices = {}
    for i in range(host["deviceCount"]):
        d = p.get_device_info_by_host_api_device_index(host["index"], i)
        if not d.get("maxInputChannels") or d.get("isLoopbackDevice"):
            continue
        label = d["name"]
        if label in devices:
            label += f' ({d["index"]})'
        devices[label] = d
    # 未指定时优先选系统默认麦克风，与面板首项保持一致。
    default = host.get("defaultInputDevice")
    return dict(sorted(devices.items(), key=lambda item: item[1]["index"] != default))


def mic_devices(ffmpeg: str) -> list[str]:
    try:
        import pyaudiowpatch as pyaudio
        p = pyaudio.PyAudio()
        try:
            return list(_mic_inputs(p, pyaudio.paWASAPI))
        finally:
            p.terminate()
    except ImportError:
        return []
    except Exception as e:
        log.warning("麦克风设备枚举失败：%s", e)
        return []


# ---------- 点击高亮：录制时实时画在注解层上 ----------
#
# 以前只记事件、收尾用 ffmpeg overlay 烧进成片，代价是**整条视频重编码**
# （长录像要等几分钟）。现在采集走桌面复制合成后的画面，注解层（色键窗口）
# 本来就会被录进去——按键气泡就是这么进的成片，点击高亮同理，直接实时画，
# 收尾永远只做 concat + 流拷贝。见 _record_ui_thread 的 _show_click_ring。

def _probe_duration_ms(ffmpeg: str, path: str) -> int:
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", path],
            capture_output=True, timeout=30,
            creationflags=0x08000000 if os.name == "nt" else 0)
        m = re.search(r"Duration: (\d+):(\d+):(\d+)\.(\d+)",
                      proc.stderr.decode("gbk", "replace"))
        if m:
            h, mi, sec, cs = m.groups()
            return (int(h) * 3600 + int(mi) * 60 + int(sec)) * 1000 + int(cs) * 10
    except Exception as e:
        log.debug("ffprobe 时长探测失败（返回未知）：%s", e)
    return 0


def _validate_output(ffmpeg: str, out_path: str) -> dict:
    """核对视频、音轨和时长。短片完整解码，长片抽检首尾以免校验超时。"""
    import re as _re
    try:
        probe = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", out_path],
            capture_output=True, timeout=30,
            creationflags=0x08000000 if os.name == "nt" else 0)
        info = probe.stderr.decode("gbk", "replace")
        has_video = "Video:" in info
        has_audio = "Audio:" in info
        # FFmpeg 的 fps 为封装平均帧率，tbr 可能仍是目标帧率。两者都不能代表画面变化次数。
        rate = _re.search(r"Video:[^\r\n]*?\b(\d+(?:\.\d+)?) fps\b", info)
        m_dur = _re.search(r"Duration: (\d+):(\d+):(\d+)\.(\d+)", info)
        duration_ms = 0
        if m_dur:
            h, mi, sec, cs = m_dur.groups()
            duration_ms = (int(h) * 3600 + int(mi) * 60 + int(sec)) * 1000 + int(cs) * 10
        frames = 0
        if has_video:
            samples = [([], [])] if duration_ms <= 30000 else [
                ([], ["-frames:v", "30"]), (["-sseof", "-1"], [])]
            for seek, limit in samples:
                dec = subprocess.run(
                    [ffmpeg, "-hide_banner", "-xerror", *seek, "-i", out_path,
                     "-map", "0:v", *limit, "-f", "null", "-"],
                    capture_output=True, timeout=60,
                    creationflags=0x08000000 if os.name == "nt" else 0)
                counts = _re.findall(r"frame=\s*(\d+)", dec.stderr.decode("gbk", "replace"))
                if dec.returncode or not counts or int(counts[-1]) == 0:
                    frames = 0
                    break
                frames += int(counts[-1])
        return {"has_video": has_video, "has_audio": has_audio,
                "avg_fps": float(rate[1]) if rate else None,
                "video_frames": frames, "duration_ms": duration_ms,
                "ok": has_video and frames > 0}
    except Exception as e:
        return {"has_video": False, "has_audio": False, "video_frames": 0,
                "duration_ms": 0, "ok": False, "error": str(e)}


def _ffmpeg_errlog_path(out_path: str) -> str:
    """ffmpeg stderr 日志落在数据目录 logs/，绝不写进录像目录。"""
    # 调用时取 recorder 的当前绑定（bind_storage 之后才生效；capture 与
    # recorder 互相引用，这里只能懒导入避免 import 环）
    from .recorder import _storage
    name = os.path.splitext(os.path.basename(out_path))[0] + ".ffmpeg.log"
    try:
        if _storage is not None:
            base = os.path.join(os.path.dirname(_storage.path), "logs")
        else:
            base = os.path.join(
                os.environ.get("VIGIL_DATA_DIR",
                               os.path.join(os.path.expanduser("~"), ".vigil")),
                "logs")
        os.makedirs(base, exist_ok=True)
        return os.path.join(base, name)
    except Exception:
        import tempfile
        return os.path.join(tempfile.gettempdir(), name)


def _cleanup_temp_files(out_path: str, wav_specs=None, errlog_path=None) -> None:
    """删除录制中间产物：mp4/mux/段目录/历史 ffmpeg.log/WAV。路径不存在则忽略。"""
    if not out_path:
        return
    paths = [out_path, out_path + ".mux", out_path + ".ffmpeg.log"]
    if errlog_path:
        paths.append(errlog_path)
    for pth in paths:
        try:
            if pth and os.path.exists(pth):
                os.remove(pth)
        except OSError:
            log.warning("中间产物删除失败：%s", pth, exc_info=True)
    # 段目录名只由成品文件名推出（.seg-<stem>/），不必知道分段秒数
    stem = os.path.splitext(os.path.basename(out_path))[0]
    _remove_seg_dir(os.path.join(os.path.dirname(out_path), f".seg-{stem}"))
    for s in wav_specs or []:
        pth = s.get("path") if isinstance(s, dict) else str(s or "")
        try:
            if pth and os.path.exists(pth):
                os.remove(pth)
        except OSError:
            log.warning("临时 WAV 删除失败：%s", pth, exc_info=True)



def _remove_seg_dir(seg_dir: str) -> None:
    """成品写成就清掉段目录——留着就是双份磁盘占用，用户看得见。"""
    if not seg_dir or not os.path.isdir(seg_dir):
        return
    try:
        import shutil
        shutil.rmtree(seg_dir, ignore_errors=False)
    except OSError:
        log.warning("段目录清理失败（不影响成品）：%s", seg_dir, exc_info=True)
