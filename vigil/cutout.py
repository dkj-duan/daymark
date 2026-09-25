"""人像抠图引擎（可选）：U²-Net 人像分割 ONNX + onnxruntime CPU 推理。

模型 u2net_human_seg.onnx（约 176MB）专门针对人物分割训练，自动找出
画面中的人物并输出透明背景 PNG。查找顺序同 lama/restorer：
数据目录 bin/ → 打包资源 → 开发仓库 models/。

预处理遵循 rembg 的 u2net_human_seg 会话约定：
320×320 缩放 + ImageNet 均值方差归一化；输出取第一张显著图（d1），
回缩原图后经轻度平滑作为 alpha 通道。
"""
import os

import numpy as np

_MODEL_NAME = "u2net_human_seg.onnx"
_sess_obj = None

_MEAN = (0.485, 0.456, 0.406)
_STD = (0.229, 0.224, 0.225)


class CutoutUnavailable(Exception):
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
    if not model_path(data_dir):
        return False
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
            raise CutoutUnavailable("未找到人像分割模型文件")
        _sess_obj = onnxruntime.InferenceSession(
            path, providers=["CPUExecutionProvider"])
    return _sess_obj


def _infer_matte(arr_rgb):
    """U²-Net 推理：RGB ndarray → 0-1 alpha mat（原图尺寸，已平滑去噪）。"""
    import numpy as np
    import cv2
    from PIL import Image
    h, w = arr_rgb.shape[:2]
    pil = Image.fromarray(arr_rgb)
    pil = pil.resize((320, 320), Image.LANCZOS)
    x = np.array(pil, dtype=np.float32) / 255.0
    x = (x - np.array(_MEAN, dtype=np.float32)) / np.array(_STD, dtype=np.float32)
    x = x.transpose(2, 0, 1)[None]

    outs = _session().run(None, {"input.1": x})
    # 取第一张（最精细）显著图
    d1 = outs[0][0, 0]
    d1 = np.clip(d1, 0, 1)
    matte = cv2.resize(d1, (w, h), interpolation=cv2.INTER_LINEAR)
    matte = cv2.GaussianBlur(matte, (3, 3), 0)
    matte[matte < 0.08] = 0
    return matte


def cutout(arr_rgb, data_dir: str = ""):
    """人像抠图：RGB ndarray → 带透明背景的 RGBA ndarray。

    识别画面中的人物主体，背景透明化；alpha 边缘轻度平滑消除锯齿。"""
    matte = _infer_matte(arr_rgb)
    rgba = np.dstack([arr_rgb, (matte * 255).astype(np.uint8)])
    return rgba.astype(np.uint8)


def alpha_only(arr_rgb, data_dir: str = "") -> "object":
    """只返回人物 alpha 掩膜（0-255 uint8，原图尺寸），供前端预览与手动补充。"""
    import numpy as np
    matte = _infer_matte(arr_rgb)
    return (matte * 255).astype(np.uint8)
