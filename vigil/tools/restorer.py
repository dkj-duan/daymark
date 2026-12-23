"""Real-ESRGAN 老照片增强引擎（可选）：分块推理实现全图去噪 + 清晰化。

模型 realesrgan_x4.onnx（约 64MB，动态 H/W 输入，BSD-3）：输入 0-1 RGB
float32，输出 4 倍分辨率。为避免大图内存爆炸与超长耗时，按 192px 瓦片
（16px 重叠）分块推理，输出缩回原尺寸——净效果 = 去噪 + 锐化的"高清化"。
模型查找顺序同 lama：数据目录 bin/ → 打包资源 → 开发仓库 models/。
"""
import os

from ..paths import model_dirs
from .model_slot import ModelSlot

_MODEL_NAME = "realesrgan_x4.onnx"

_TILE = 192        # 瓦片边长（输入像素）
_OVERLAP = 16      # 相邻瓦片重叠，消除接缝


class RestorerUnavailable(Exception):
    pass


def _candidates(data_dir: str = "") -> list:
    """模型候选绝对路径，顺序即优先级（候选目录见 paths.model_dirs）。"""
    return [os.path.join(d, _MODEL_NAME) for d in model_dirs(data_dir)]


def model_path(data_dir: str = "") -> str:
    for p in _candidates(data_dir):
        if os.path.isfile(p):
            return p
    return ""


def available(data_dir: str = "") -> bool:
    if not model_path(data_dir):
        return False
    try:
        import onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def _load_session(data_dir: str = ""):
    import onnxruntime
    path = model_path(data_dir)
    if not path:
        raise RestorerUnavailable("未找到 Real-ESRGAN 模型文件，可在图片处理页面按需下载")
    return onnxruntime.InferenceSession(
        path, providers=["CPUExecutionProvider"])


_slot = ModelSlot("老照片增强", _load_session)


def _run_tile(session, tile: "object") -> "object":
    """瓦片 0-1 float RGB → 模型 4x 输出（0-1，已裁剪）。"""
    import numpy as np
    x = tile.astype(np.float32).transpose(2, 0, 1)[None]
    out = session.run(None, {"input": x})[0][0]
    return np.clip(out.transpose(1, 2, 0), 0, 1)


def enhance(arr_rgb, data_dir: str = "", progress_cb=None):
    """全图增强：去噪 + 细节重建，输出与输入同尺寸。

    分块 4x 推理（瓦片带重叠防接缝），块结果缩回原尺寸后按重叠区羽化拼回。
    progress_cb(done, total) 可选。"""
    with _slot.use(data_dir) as sess:
        return _enhance_with_session(arr_rgb, sess, progress_cb)


def _enhance_with_session(arr_rgb, sess, progress_cb=None):
    import numpy as np
    import cv2
    h, w = arr_rgb.shape[:2]
    f = arr_rgb.astype(np.float32) / 255.0

    t = _TILE
    ov = _OVERLAP
    step = t - ov
    ny = (h + step - 1) // step
    nx = (w + step - 1) // step
    # 瓦片只写"内部区"（首行/列与末行/列例外），相邻瓦片无缝拼合
    acc = np.zeros((h, w, 3), np.float32)

    total = ny * nx
    done = 0
    for iy in range(ny):
        for ix in range(nx):
            y0 = min(iy * step, max(0, h - t))
            x0 = min(ix * step, max(0, w - t))
            th = min(t, h - y0)
            tw = min(t, w - x0)
            tile = f[y0:y0 + th, x0:x0 + tw]   # 全卷积动态尺寸，任意边角可用
            out = _run_tile(sess, tile)
            up = cv2.resize(out, (tw, th), interpolation=cv2.INTER_CUBIC)
            # 只取瓦片"内部"区域写回（边缘 _OVERLAP/2 留给相邻瓦片的重叠平均）
            iy0 = y0 + (ov // 2 if iy > 0 else 0)
            ix0 = x0 + (ov // 2 if ix > 0 else 0)
            iy1 = y0 + th - (ov // 2 if iy < ny - 1 else 0)
            ix1 = x0 + tw - (ov // 2 if ix < nx - 1 else 0)
            iy1 = max(iy1, iy0 + 1)
            ix1 = max(ix1, ix0 + 1)
            acc[iy0:iy1, ix0:ix1] = up[iy0 - y0:iy1 - y0, ix0 - x0:ix1 - x0]
            done += 1
            if progress_cb:
                progress_cb(done, total)

    return np.clip(acc * 255.0 + 0.5, 0, 255).astype(np.uint8)
