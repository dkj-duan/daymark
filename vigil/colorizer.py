"""灰度老照片上色引擎（可选）：ONNX 语义上色，缺模型时用传统 Lab 启发式。

模型查找：数据目录 bin/colorize.onnx → 打包资源 → 开发仓库 models/colorize.onnx
优先放置官方/社区 ONNX（推荐 DDColor 或 Zhang colorization 导出），
旁放 colorize.onnx.LICENSE（打包脚本会带上）。

输入输出均为 RGB uint8 ndarray；上色只改色度，尽量保留亮度与修复结果。
"""
import os

_MODEL_NAME = "colorize.onnx"
_sess_obj = None


class ColorizerUnavailable(Exception):
    pass


def _candidates(data_dir: str = "") -> list:
    import sys
    out = []
    if data_dir:
        out.append(os.path.join(data_dir, "bin", _MODEL_NAME))
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        out.append(os.path.join(base, _MODEL_NAME))
        out.append(os.path.join(os.path.dirname(sys.executable), _MODEL_NAME))
    out.append(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "models", _MODEL_NAME))
    return out


def model_path(data_dir: str = "") -> str:
    for p in _candidates(data_dir):
        if os.path.isfile(p):
            return p
    return ""


def available(data_dir: str = "") -> bool:
    return bool(model_path(data_dir)) and _onnx_ok()


def _onnx_ok() -> bool:
    try:
        import onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def _session(data_dir: str = ""):
    global _sess_obj
    if _sess_obj is None:
        import onnxruntime
        path = model_path(data_dir)
        if not path:
            raise ColorizerUnavailable("未找到上色模型文件")
        so = onnxruntime.SessionOptions()
        so.log_severity_level = 3  # 屏蔽 constant folding 噪音
        _sess_obj = onnxruntime.InferenceSession(
            path, sess_options=so, providers=["CPUExecutionProvider"])
    return _sess_obj


def _is_grayish(arr_rgb) -> bool:
    """整图是否接近灰度/棕调（决定是否值得跑上色）。"""
    import numpy as np
    a = arr_rgb.astype("float32")
    if a.ndim == 2:
        return True
    chroma = a[:, :, :3].max(axis=2) - a[:, :, :3].min(axis=2)
    return float(chroma.mean()) < 18.0


def _colorize_onnx(arr_rgb, data_dir: str = ""):
    """ONNX 语义上色（DDColor 等）。

    兼容两类导出：
    1) 输入 RGB NCHW（常见 512×512），输出 ab 两通道（LAB，约 -110..110）
    2) 输入灰度 L，输出 ab 或 RGB
    自动按 shape 归一化；只把色度合回原图亮度，保留修复后的细节。
    """
    import numpy as np
    import cv2
    sess = _session(data_dir)
    inp = sess.get_inputs()[0]
    name = inp.name
    shape = [d if isinstance(d, int) else 512 for d in inp.shape]
    c = shape[1] if len(shape) == 4 else 1
    th, tw = (shape[2], shape[3]) if len(shape) == 4 else (512, 512)
    h, w = arr_rgb.shape[:2]

    if c == 1:
        gray = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2GRAY)
        x = cv2.resize(gray, (tw, th), interpolation=cv2.INTER_AREA)
        x = (x.astype("float32") / 255.0)[None, None]
    else:
        # DDColor 常见：0-1 RGB；少数导出用 ImageNet mean/std
        x = cv2.resize(arr_rgb, (tw, th), interpolation=cv2.INTER_AREA)
        x = (x.astype("float32") / 255.0).transpose(2, 0, 1)[None]

    out = sess.run(None, {name: x})[0]
    out = np.squeeze(out)

    def _ab_to_rgb(ab_hw2):
        # 模型 ab 多为 CIE a*b*（约 -128..127）；OpenCV LAB 的 a/b 以 128 为中性
        if abs(ab_hw2).max() > 3:
            ab = ab_hw2.astype("float32")
        else:
            ab = ab_hw2.astype("float32") * 220.0 - 110.0
        ab = cv2.resize(ab, (w, h), interpolation=cv2.INTER_CUBIC)
        lab_l = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2LAB)[:, :, 0]
        lab = np.zeros((h, w, 3), "float32")
        lab[:, :, 0] = lab_l
        lab[:, :, 1] = np.clip(ab[:, :, 0] + 128.0, 0, 255)
        lab[:, :, 2] = np.clip(ab[:, :, 1] + 128.0, 0, 255)
        return cv2.cvtColor(lab.astype("uint8"), cv2.COLOR_LAB2RGB)

    if out.ndim == 3 and out.shape[0] == 2:
        return _ab_to_rgb(out.transpose(1, 2, 0))
    if out.ndim == 3 and out.shape[0] == 3:
        rgb = out.transpose(1, 2, 0)
        if abs(rgb).max() <= 2.5:
            rgb = rgb * 255.0
        rgb = cv2.resize(np.clip(rgb, 0, 255), (w, h), interpolation=cv2.INTER_CUBIC)
        src_lab = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2LAB)
        dst_lab = cv2.cvtColor(rgb.astype("uint8"), cv2.COLOR_RGB2LAB)
        merged = src_lab.copy()
        merged[:, :, 1:] = dst_lab[:, :, 1:]
        return cv2.cvtColor(merged, cv2.COLOR_LAB2RGB)
    if out.ndim == 2 or (out.ndim == 3 and out.shape[-1] == 2):
        ab = out if out.ndim == 3 else out[:, :, None]
        return _ab_to_rgb(ab)
    raise ColorizerUnavailable("上色模型输出格式无法识别")


def _colorize_heuristic(arr_rgb):
    """无模型时的启发式上色：给灰度/棕调照片注入自然偏暖肤色与环境色度。

    不是语义上色，但比纯灰度更接近「已上色」的观感；有 ONNX 时不会走这里。
    """
    import numpy as np
    import cv2
    lab = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2LAB).astype("float32")
    l = lab[:, :, 0] / 255.0
    # 亮度分区：中间调偏暖（肤色/土），高光略冷（天空），暗部微暖
    a = np.zeros_like(l)
    b = np.zeros_like(l)
    mid = np.clip(1.0 - np.abs(l - 0.55) * 2.2, 0, 1)   # 中间调权重
    high = np.clip((l - 0.62) * 2.2, 0, 1)              # 高光
    dark = np.clip((0.28 - l) * 2.0, 0, 1)              # 阴影
    a += mid * 14.0          # 暖
    b += mid * 18.0          # 黄
    a += high * -6.0         # 高光略青
    b += high * -12.0        # 略蓝（天）
    a += dark * 6.0
    b += dark * 10.0
    # 轻度提升整体色度，避免仍然“死灰”
    chroma = np.sqrt(a * a + b * b).mean()
    scale = 1.0 + max(0.0, (22.0 - chroma) / 22.0) * 0.8
    lab[:, :, 1] = np.clip(lab[:, :, 1] + a * scale, -128, 127)
    lab[:, :, 2] = np.clip(lab[:, :, 2] + b * scale, -128, 127)
    out = cv2.cvtColor(lab.astype("uint8"), cv2.COLOR_LAB2RGB)
    return out


def colorize(arr_rgb, data_dir: str = "", progress_cb=None):
    """上色主入口：优先 ONNX 语义上色，否则启发式。

    返回 RGB uint8。已是彩色图（色度高）时原样返回，避免误改。
    """
    import numpy as np
    if arr_rgb is None or arr_rgb.size == 0:
        raise ColorizerUnavailable("空图像")
    if arr_rgb.ndim == 2:
        arr_rgb = np.stack([arr_rgb] * 3, axis=2)
    if arr_rgb.shape[2] == 4:
        arr_rgb = arr_rgb[:, :, :3]
    if not _is_grayish(arr_rgb):
        return arr_rgb
    if progress_cb:
        progress_cb(1, 3)
    if available(data_dir):
        try:
            out = _colorize_onnx(arr_rgb, data_dir)
            if progress_cb:
                progress_cb(3, 3)
            return np.clip(out, 0, 255).astype("uint8")
        except Exception:
            # 模型异常不让整条修复失败，回落启发式
            pass
    if progress_cb:
        progress_cb(2, 3)
    out = _colorize_heuristic(arr_rgb)
    if progress_cb:
        progress_cb(3, 3)
    return out


# ---------- 应用内下载 AI 上色模型 ----------

# 清单与默认下载地址（可指向 Gitee Release / 任意静态托管）。
# 项目方可上传 colorize.onnx 后更新 manifest；用户也可在界面粘贴自定义 URL。
MANIFEST_URLS = [
    "https://gitee.com/duan_kangjia/vigil/raw/master/models/colorize.manifest.json",
    "https://gitee.com/api/v5/repos/duan_kangjia/vigil/contents/models/colorize.manifest.json",
]

import hashlib
import json
import threading
import time
import urllib.request

_DL_LOCK = threading.Lock()
_DL = {
    "status": "idle",   # idle | downloading | done | error
    "percent": 0,
    "downloaded": 0,
    "total": 0,
    "error": "",
    "path": "",
    "message": "",
}


def download_state() -> dict:
    with _DL_LOCK:
        return dict(_DL)


def _dl_update(**kw) -> None:
    with _DL_LOCK:
        _DL.update(kw)


def fetch_manifest(url: str = "", timeout: int = 10) -> dict:
    """拉取上色模型清单：{url, sha256, size, source, license}。

    兼容：裸 JSON、Gitee/GitHub contents API（dict 含 base64 content）。
    """
    import base64 as _b64
    candidates = [url] if url.strip() else list(MANIFEST_URLS)
    last = None
    for u in candidates:
        try:
            req = urllib.request.Request(u, headers={"User-Agent": "Daymark-ModelDl"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read(262144)
            data = json.loads(raw.decode("utf-8", "replace"))
            # contents API 可能返回 list（目录）→ 取第一个 JSON 文件
            if isinstance(data, list):
                data = next((x for x in data if isinstance(x, dict)), {})
            if isinstance(data, dict) and data.get("encoding") == "base64" and "content" in data:
                data = json.loads(_b64.b64decode(data["content"]).decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("清单格式不是 JSON 对象")
            return {
                "url": str(data.get("url") or "").strip(),
                "sha256": str(data.get("sha256") or "").strip().lower(),
                "size": int(data.get("size") or 0),
                "source": str(data.get("source") or "").strip(),
                "license": str(data.get("license") or "").strip(),
                "notes": str(data.get("notes") or "").strip(),
            }
        except Exception as e:
            last = e
    raise ValueError(f"上色模型清单拉取失败：{last or '无可用地址'}")


def dest_model_path(data_dir: str = "") -> str:
    """下载目标：优先数据目录 bin/（免管理员权限）。"""
    if data_dir:
        return os.path.join(data_dir, "bin", _MODEL_NAME)
    return os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "models", _MODEL_NAME)


def reset_session() -> None:
    """换模型后必须清掉旧 session，否则仍加载旧权重。"""
    global _sess_obj
    _sess_obj = None


def download_model(url: str = "", sha256: str = "", data_dir: str = "",
                   progress_cb=None) -> str:
    """后台下载 colorize.onnx 到数据目录，可选 sha256 校验。

    url 为空时先拉清单。线程安全状态见 download_state()。
    """
    dest = dest_model_path(data_dir)
    url = (url or "").strip()
    sha = (sha256 or "").strip().lower()
    if not url:
        try:
            m = fetch_manifest()
        except Exception as e:
            _dl_update(status="error", error=str(e), message=str(e))
            raise
        url = m["url"]
        sha = sha or m["sha256"]
        if not url:
            err = "清单里没有可用下载地址，请粘贴模型直链"
            _dl_update(status="error", error=err, message=err)
            raise ValueError(err)

    _dl_update(status="downloading", percent=0, downloaded=0, total=0,
               error="", path="", message="正在下载上色模型…")
    part = dest + ".part"
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Daymark-ModelDl"})
        with urllib.request.urlopen(req, timeout=30) as resp, open(part, "wb") as f:
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
                done += len(chunk)
                if total > 0:
                    pct = min(100, int(done * 100 / total))
                else:
                    pct = 0
                _dl_update(percent=pct, downloaded=done, total=total)
                if progress_cb:
                    try:
                        progress_cb(done, total)
                    except Exception:
                        pass
        if sha:
            h = hashlib.sha256()
            with open(part, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(chunk)
            if h.hexdigest().lower() != sha:
                os.remove(part)
                err = "模型校验失败（sha256 不匹配），已删除下载文件"
                _dl_update(status="error", error=err, message=err)
                raise ValueError(err)
        # 原子替换
        if os.path.isfile(dest):
            os.remove(dest)
        os.replace(part, dest)
        reset_session()
        # 旁路写一份来源说明（便于用户知情；LICENSE 可另放）
        note = dest + ".SOURCE.txt"
        try:
            with open(note, "w", encoding="utf-8") as f:
                f.write(f"source_url: {url}\nsha256: {sha or '(未提供)'}\n"
                        f"downloaded_at: {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        except OSError:
            pass
        _dl_update(status="done", percent=100, path=dest, error="",
                   message="上色模型已就绪")
        return dest
    except Exception as e:
        try:
            if os.path.isfile(part):
                os.remove(part)
        except OSError:
            pass
        msg = str(e) or "下载失败"
        _dl_update(status="error", error=msg, message=msg)
        raise
