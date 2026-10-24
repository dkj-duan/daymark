"""人声 / 伴奏分离（HT-Demucs ONNX 源分离模型）。

**为什么不用相位抵消**：中置/侧声道提取在数学上只能拆出「中间声」和「两侧声」——
人声轨里必然带着鼓和贝斯，伴奏轨只剩混响残响（用户实测：人声带伴奏、伴奏没声音）。
要真把人声与伴奏拆开，只能用训练过的源分离模型。

模型：HT-Demucs 四轨（drums / bass / other / vocals）ONNX 导出，MIT。
  · 一次吃 7.8 秒（343980 采样 @44.1kHz）立体声，输出四轨同长
  · 长音频按 25% 重叠切块、线性渐变加权 overlap-add（对齐上游参考实现 infer.py）
  · 「人声」= vocals 轨；「伴奏」= drums + bass + other

依赖：numpy + onnxruntime（桌面端已装；缺了这条能力不可用，界面如实提示）。
模型 158MB：应用内按需下载（与上色模型共用 tools/model_download.py 那套流程），
也可放进 models/ 随安装包分发。
"""
from __future__ import annotations

import os
import wave

from ..paths import model_dirs, models_dir
from .model_download import ModelDownloader
from .video_tools import VideoToolsError, find_ffmpeg, run_ffmpeg, unique_output_path

MODEL_NAME = "htdemucs.onnx"
MODEL_SIZE = 165_612_636
MODEL_SHA256 = "d05c269d0178d2a72ad484b10b11dd370193fc923201c3b27a99f848745db70a"
# 直链（hf-mirror 镜像；直连 huggingface.co 在国内不通，镜像才拉得动）
DEFAULT_MODEL_URL = ("https://hf-mirror.com/Best-Practice/htdemucs-onnx/"
                     "resolve/main/htdemucs_fp16weights.onnx")
MANIFEST_URLS = [
    "https://gitee.com/duan_kangjia/vigil/raw/master/models/htdemucs.manifest.json",
    "https://gitee.com/api/v5/repos/duan_kangjia/vigil/contents/models/htdemucs.manifest.json",
]

SAMPLE_RATE = 44100
SEGMENT = 343_980            # 7.8 秒 @44.1kHz（模型固定输入长度）
SOURCES = ("drums", "bass", "other", "vocals")

_DL = ModelDownloader(MODEL_NAME, MANIFEST_URLS, label="分离模型")
_sess_obj = None


# ---------- 可用性 ----------

def _candidates(data_dir: str = "") -> list:
    return [os.path.join(d, MODEL_NAME) for d in model_dirs(data_dir)]


def model_path(data_dir: str = "") -> str:
    for p in _candidates(data_dir):
        if os.path.isfile(p):
            return p
    return ""


def engine_ready() -> bool:
    """推理引擎（numpy + onnxruntime）在不在。"""
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def available(data_dir: str = "") -> bool:
    return bool(model_path(data_dir)) and engine_ready()


def status(data_dir: str = "") -> dict:
    """给界面用：模型在不在、引擎在不在、下载到哪了。"""
    return {
        "installed": bool(model_path(data_dir)),
        "engine": engine_ready(),
        "model": MODEL_NAME,
        "size": MODEL_SIZE,
        "sha256": MODEL_SHA256,
        "source": "https://huggingface.co/Best-Practice/htdemucs-onnx",
        "license": "MIT",
        "download": download_state(),
    }


def download_state() -> dict:
    return _DL.state()


def mark_started(message: str = "") -> None:
    """线程启动前先置 downloading（让接口返回的快照就是"正在下载"）。"""
    _DL.mark_started(message)


def mark_failed(message: str = "") -> None:
    """下载线程兜底：download_model 在进入 _DL.download 之前抛错
    （如清单没地址）时把状态从 downloading 捞出来，界面才有错误出口。"""
    _DL.mark_failed(message)


def default_manifest() -> dict:
    """内置清单（项目仓库那份没推上去时的兜底，界面照样拿得到信息）。"""
    return {
        "url": DEFAULT_MODEL_URL,
        "sha256": MODEL_SHA256,
        "size": MODEL_SIZE,
        "source": "https://huggingface.co/Best-Practice/htdemucs-onnx",
        "license": "MIT",
        "notes": ("HT-Demucs 四轨（鼓/贝斯/其它/人声）ONNX 导出（fp16 权重）。"
                  "本地推理，音频不上传。需 numpy + onnxruntime。"),
    }


def fetch_manifest(url: str = "", timeout: int = 10) -> dict:
    """拉清单；拉不到就用内置的（模型直链固定，用户少一次失败重试）。"""
    try:
        return _DL.fetch_manifest(url, timeout)
    except Exception:
        return default_manifest()


def dest_model_path(data_dir: str = "") -> str:
    """下载目标：优先数据目录 bin/（免管理员权限）。"""
    if data_dir:
        return os.path.join(data_dir, "bin", MODEL_NAME)
    return os.path.join(models_dir(), MODEL_NAME)


def reset_session() -> None:
    """换模型后清掉旧 session，否则仍用旧权重。"""
    global _sess_obj
    _sess_obj = None


def download_model(url: str = "", sha256: str = "", data_dir: str = "",
                   progress_cb=None) -> str:
    """下载分离模型。清单拉不到时回落内置直链（hf-mirror）。

    清单在项目仓库（models/htdemucs.manifest.json），用户还没推上去时
    也能直接下载——不然这条能力在发版前是死的。
    """
    url = str(url or "").strip()
    sha = str(sha256 or "").strip().lower()
    if not url:
        try:
            m = fetch_manifest()
            url = m.get("url") or ""
            sha = sha or m.get("sha256") or ""
        except Exception:
            url = DEFAULT_MODEL_URL
            sha = MODEL_SHA256
    if not url:
        raise ValueError("清单里没有可用下载地址")
    return _DL.download(dest_model_path(data_dir), url, sha or MODEL_SHA256,
                        progress_cb=progress_cb, after_install=reset_session)


# ---------- 推理 ----------

def _session(data_dir: str = ""):
    global _sess_obj
    if _sess_obj is None:
        try:
            import onnxruntime
        except ImportError as e:
            raise VideoToolsError(
                400, "缺少推理引擎 onnxruntime，无法做 AI 人声分离"
                     "（桌面版随包安装；命令行环境请 pip install onnxruntime）") from e
        path = model_path(data_dir)
        if not path:
            raise VideoToolsError(400, "未找到人声分离模型，请先在界面下载模型")
        so = onnxruntime.SessionOptions()
        so.log_severity_level = 3
        so.graph_optimization_level = (
            onnxruntime.GraphOptimizationLevel.ORT_ENABLE_ALL)
        _sess_obj = onnxruntime.InferenceSession(
            path, sess_options=so, providers=["CPUExecutionProvider"])
    return _sess_obj


def _ramp(n: int, overlap: int):
    """首尾各做一段线性渐变（重叠区交叉淡入淡出）。"""
    import numpy as np
    w = np.ones(n, dtype=np.float32)
    fade = np.linspace(0, 1, overlap, dtype=np.float32)
    w[:overlap] = fade
    w[-overlap:] = fade[::-1]
    return w


def separate_stems(mix, progress_cb=None, data_dir: str = ""):
    """mix: [2, N] float32 @44.1kHz → {"drums": [2,N], ..., "vocals": [2,N]}。

    分块推理 + 加权 overlap-add（对齐上游参考实现）。
    """
    import numpy as np
    sess = _session(data_dir)
    mix = np.asarray(mix, dtype=np.float32)
    if mix.ndim != 2 or mix.shape[0] not in (1, 2):
        raise VideoToolsError(400, "分离输入必须是单声道或立体声")
    if mix.shape[0] == 1:
        mix = np.repeat(mix, 2, axis=0)

    total = mix.shape[1]
    overlap = SEGMENT // 4
    stride = SEGMENT - overlap
    n_chunks = max(1, (total + stride - 1) // stride)
    window = _ramp(SEGMENT, overlap)
    out = np.zeros((len(SOURCES), 2, total), dtype=np.float32)
    weight = np.zeros(total, dtype=np.float32)

    for i in range(n_chunks):
        start = i * stride
        end = min(start + SEGMENT, total)
        chunk = mix[:, start:end]
        if chunk.shape[1] < SEGMENT:
            chunk = np.pad(chunk, ((0, 0), (0, SEGMENT - chunk.shape[1])),
                           mode="constant")
        stems = sess.run(["stems"], {"mix": chunk[np.newaxis, ...]
                                     .astype(np.float32, copy=False)})[0][0]
        clen = end - start
        w = window[:clen]
        out[:, :, start:end] += stems[:, :, :clen] * w
        weight[start:end] += w
        if progress_cb:
            progress_cb((i + 1) / n_chunks)

    out /= np.maximum(weight, 1e-8)
    return {name: out[i] for i, name in enumerate(SOURCES)}


# ---------- 文件层 ----------

def _read_wav(path: str):
    """读 16bit PCM WAV → [2, N] float32（多声道取前两声道）。"""
    import numpy as np
    with wave.open(path, "rb") as w:
        n_ch = w.getnchannels()
        width = w.getsampwidth()
        sr = w.getframerate()
        frames = w.readframes(w.getnframes())
    if width != 2:
        raise VideoToolsError(500, f"中间音频位深异常：{width * 8} bit")
    data = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
    data = data.reshape(-1, n_ch)
    if n_ch == 1:
        data = np.repeat(data, 2, axis=1)
    return data[:, :2].T.copy(), sr


def _write_wav(path: str, arr) -> None:
    """写 16bit PCM 立体声 WAV。"""
    import numpy as np
    a = np.asarray(arr, dtype=np.float32)
    if a.ndim == 1:
        a = np.stack([a, a])
    clipped = np.clip(a.T, -1.0, 1.0)
    pcm = (clipped * 32767.0).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())


def separate(src: str, out_dir: str, mode: str = "both", fmt: str = "mp3",
             bitrate: str = "", data_dir: str = "", progress_cb=None,
             name_hint: str = "") -> dict:
    """分离一个音频文件 → 人声 / 伴奏。返回 {"count", "results": [...]}。

    mode: vocal（只要人声）| instrumental（只要伴奏）| both（两条都要）
    name_hint: 产物名用哪个文件名（.ncm 场景要用原始名，别带解密哈希）
    """
    if mode not in ("vocal", "instrumental", "both"):
        raise VideoToolsError(400, "分离方式必须是 vocal / instrumental / both")
    if not engine_ready():
        raise VideoToolsError(
            400, "缺少推理引擎（numpy / onnxruntime），无法做 AI 人声分离")
    if not model_path(data_dir):
        raise VideoToolsError(400, "未找到人声分离模型，请先在界面下载模型")

    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise VideoToolsError(400, "未找到 FFmpeg，无法读取音频")

    work = os.path.join(out_dir, "_sep_work")
    os.makedirs(work, exist_ok=True)
    wav = os.path.join(work, "input.wav")
    run_ffmpeg([ffmpeg, "-y", "-hide_banner", "-nostdin", "-i", src,
                "-ac", "2", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", wav])

    try:
        mix, sr = _read_wav(wav)
        if sr != SAMPLE_RATE:
            raise VideoToolsError(500, f"中间音频采样率异常：{sr}")
        stems = separate_stems(mix, progress_cb=progress_cb, data_dir=data_dir)
    finally:
        try:
            os.remove(wav)
        except OSError:
            pass

    vocals = stems["vocals"]
    instrumental = stems["drums"] + stems["bass"] + stems["other"]

    stem = name_hint or os.path.splitext(os.path.basename(src))[0]
    wanted = []
    if mode in ("vocal", "both"):
        wanted.append(("人声", vocals))
    if mode in ("instrumental", "both"):
        wanted.append(("伴奏", instrumental))

    results = []
    for label, arr in wanted:
        raw = os.path.join(work, f"{label}.wav")
        _write_wav(raw, arr)
        name = f"{stem}-{label}.{fmt}"
        # 不同目录的同名源会撞名，argv 又带 -y 会无声互覆——统一唯一化
        out_path = unique_output_path(os.path.join(out_dir, name))
        name = os.path.basename(out_path)
        argv = [ffmpeg, "-y", "-hide_banner", "-nostdin", "-i", raw]
        if fmt == "mp3":
            argv += ["-codec:a", "libmp3lame", "-b:a", bitrate or "192k"]
        elif fmt in ("m4a", "aac"):
            argv += ["-codec:a", "aac", "-b:a", bitrate or "192k"]
        elif fmt == "opus":
            argv += ["-codec:a", "libopus", "-b:a", bitrate or "128k"]
        elif fmt == "flac":
            argv += ["-codec:a", "flac"]
        elif fmt == "wav":
            argv += ["-codec:a", "pcm_s16le"]
        else:
            raise VideoToolsError(400, f"不支持的输出格式：{fmt}")
        argv += [out_path]
        run_ffmpeg(argv)
        results.append({"name": os.path.basename(out_path),
                        "path": out_path,
                        "bytes": os.path.getsize(out_path)})
        try:
            os.remove(raw)
        except OSError:
            pass

    try:
        os.rmdir(work)
    except OSError:
        pass
    return {"count": len(results), "results": results, "path": out_dir}
