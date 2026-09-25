"""LaMa AI 修补引擎（可选）：ONNX 模型 + onnxruntime CPU 推理。

模型文件 lama_fp32.onnx（约 208MB，Apache-2.0）查找顺序：
1. <data_dir>/bin/lama_fp32.onnx   —— 便于不换安装包更新模型
2. 打包资源（PyInstaller datas 解包目录 / exe 同目录）
3. 开发仓库 models/ 目录
模型输入固定 512×512：image 0-1 float32、mask {0,1}（1=待修补）；
输出为 0-255 浮点（该导出的约定，勿再按 0-1 假设缩放）。
"""
import os

_MODEL_NAME = "lama_fp32.onnx"
_sess_obj = None


class LamaUnavailable(Exception):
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
            raise LamaUnavailable("未找到 LaMa 模型文件")
        _sess_obj = onnxruntime.InferenceSession(
            path, providers=["CPUExecutionProvider"])
    return _sess_obj


def run(arr_rgb, mask, data_dir: str = ""):
    """对 RGB ndarray + 0/255 掩膜做 LaMa 修补，返回同尺寸 uint8 RGB。

    模型输入固定 512×512：裁剪区缩放推理后放大回填；bbox 裁剪与合成
    由调用方（image_tools）负责，本模块只做纯推理。"""
    import cv2
    import numpy as np
    h, w = arr_rgb.shape[:2]
    small = cv2.resize(arr_rgb, (512, 512), interpolation=cv2.INTER_AREA)
    smask = cv2.resize(mask, (512, 512), interpolation=cv2.INTER_NEAREST)
    x = small.astype(np.float32).transpose(2, 0, 1)[None] / 255.0
    m = (smask > 0).astype(np.float32)[None, None]
    out = _session(data_dir).run(None, {"image": x, "mask": m})[0][0]
    out = out.transpose(1, 2, 0)
    out = np.clip(out, 0, 255).astype(np.uint8)
    if (h, w) != (512, 512):
        out = cv2.resize(out, (w, h), interpolation=cv2.INTER_CUBIC)
    return out
