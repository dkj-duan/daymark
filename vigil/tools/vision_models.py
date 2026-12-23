"""图片工具大模型按需下载注册表（LaMa 修补 / U²-Net 抠图 / Real-ESRGAN 清晰化 + 上色）。

精简包不再捆绑这些 ONNX 权重（合计约 860MB），首次使用时在应用内下载到
`<数据目录>/bin/`；`paths.set_model_data_dir` 已让各推理引擎的 `model_dirs()`
自动搜索该目录，下载完成重置 ModelSlot 后立即生效，无需重启。

下载顺序：Gitee 仓库 manifest → 内置直链（hf-mirror → huggingface.co），
统一 sha256 校验；内置直链固定用内置 sha256，避免清单被改后校验值跟着被改。
"""
from __future__ import annotations

import importlib
import os

from ..paths import model_data_dir, models_dir
from .model_download import ModelDownloader

KEYS = ("lama", "cutout", "enhance", "colorize")

_SPECS = {
    "lama": {
        "model_name": "lama_fp32.onnx",
        "label": "LaMa AI 修补模型",
        "module": "lama",
        "size": 208044816,
        "sha256": "1faef5301d78db7dda502fe59966957ec4b79dd64e16f03ed96913c7a4eb68d6",
        "source": "https://huggingface.co/Carve/LaMa-ONNX",
        "license": "Apache-2.0",
        "manifest": "lama_fp32.manifest.json",
        "default_sources": [
            "https://hf-mirror.com/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx",
            "https://huggingface.co/Carve/LaMa-ONNX/resolve/main/lama_fp32.onnx",
        ],
        "usage": "用于去水印 / 物体消除 / 旧照划痕修复的 AI 修补（未下载时仍可用 Telea 等传统算法）",
    },
    "cutout": {
        "model_name": "u2net_human_seg.onnx",
        "label": "人像抠图模型",
        "module": "cutout",
        "size": 175997641,
        "sha256": "01eb6a29a5c4d8edb30b56adad9bb3a2a0535338e480724a213e0acfd2d1c73c",
        "source": "https://huggingface.co/f5aiteam/rembg",
        "license": "Apache-2.0",
        "manifest": "u2net_human_seg.manifest.json",
        "default_sources": [
            "https://hf-mirror.com/f5aiteam/rembg/resolve/main/u2net_human_seg.onnx",
            "https://huggingface.co/f5aiteam/rembg/resolve/main/u2net_human_seg.onnx",
        ],
        "usage": "用于人像抠图的自动主体识别（未下载时可用画笔手动涂抹保留区域）",
    },
    "enhance": {
        "model_name": "realesrgan_x4.onnx",
        "label": "Real-ESRGAN 清晰化模型",
        "module": "restorer",
        "size": 67051616,
        "sha256": "1c0fc21d1d6d7df7f39c1fa23c73138a87a01ea0b3ac56ebd0ea943e62e12800",
        "source": "https://huggingface.co/anakhiu/realesrgan-onnx",
        "license": "BSD-3-Clause",
        "manifest": "realesrgan_x4.manifest.json",
        "default_sources": [
            "https://hf-mirror.com/anakhiu/realesrgan-onnx/resolve/main/realesrgan_x4plus.onnx",
            "https://huggingface.co/anakhiu/realesrgan-onnx/resolve/main/realesrgan_x4plus.onnx",
        ],
        "usage": "用于旧照修复 / 图片清晰化的细节重建（未下载时退回普通锐化）",
    },
}

_DOWNLOADERS = {
    key: ModelDownloader(
        spec["model_name"],
        [
            f"https://gitee.com/duan_kangjia/vigil/raw/master/models/{spec['manifest']}",
            f"https://gitee.com/api/v5/repos/duan_kangjia/vigil/contents/models/{spec['manifest']}",
        ],
        label=spec["label"],
        default_sources=spec["default_sources"],
        default_sha256=spec["sha256"],
    )
    for key, spec in _SPECS.items()
}


def _check_key(key: str) -> str:
    key = str(key or "").strip().lower()
    if key not in KEYS:
        raise ValueError(f"不支持的模型标识：{key or '(空)'}")
    return key


def _mod(key: str):
    mod_name = "colorizer" if key == "colorize" else _SPECS[key]["module"]
    return importlib.import_module(f".{mod_name}", __package__)


def model_name(key: str) -> str:
    key = _check_key(key)
    if key == "colorize":
        return "colorize.onnx"
    return _SPECS[key]["model_name"]


def download_state(key: str) -> dict:
    key = _check_key(key)
    if key == "colorize":
        return _mod("colorize").download_state()
    return _DOWNLOADERS[key].state()


def mark_started(key: str, message: str = "") -> None:
    key = _check_key(key)
    if key == "colorize":
        _mod("colorize")._DL.mark_started(message)
        return
    _DOWNLOADERS[key].mark_started(message)


def mark_failed(key: str, message: str = "") -> None:
    key = _check_key(key)
    if key == "colorize":
        _mod("colorize").mark_failed(message)
        return
    _DOWNLOADERS[key].mark_failed(message)


def dest_model_path(key: str, data_dir: str = "") -> str:
    key = _check_key(key)
    if key == "colorize":
        return _mod("colorize").dest_model_path(data_dir or model_data_dir())
    data_dir = data_dir or model_data_dir()
    base = os.path.join(data_dir, "bin") if data_dir else models_dir()
    return os.path.join(base, _SPECS[key]["model_name"])


def reset_session(key: str) -> None:
    _mod(key)._slot.reset()


def download_model(key: str, url: str = "", sha256: str = "",
                   data_dir: str = "", progress_cb=None) -> str:
    key = _check_key(key)
    if key == "colorize":
        return _mod("colorize").download_model(
            url, sha256, data_dir=data_dir or model_data_dir(),
            progress_cb=progress_cb)
    spec = _SPECS[key]
    return _DOWNLOADERS[key].download(
        dest_model_path(key, data_dir), str(url or "").strip(),
        str(sha256 or "").strip(), progress_cb=progress_cb,
        after_install=lambda: reset_session(key))


def is_installed(key: str, data_dir: str = "") -> bool:
    key = _check_key(key)
    if key == "colorize":
        return bool(_mod("colorize").available(data_dir or model_data_dir()))
    return bool(_mod(key).model_path(data_dir))


def status(key: str, data_dir: str = "") -> dict:
    key = _check_key(key)
    if key == "colorize":
        spec = {
            "model_name": "colorize.onnx", "label": "AI 上色模型",
            "size": 456540318, "license": "Apache-2.0",
            "source": "https://huggingface.co/Diogo122333/ddcolor-512-fp16",
            "usage": "用于黑白/老照片语义上色（未下载时可用内置启发式上色）",
        }
    else:
        spec = _SPECS[key]
    size = spec["size"]
    return {
        "key": key,
        "model": spec["model_name"],
        "label": spec["label"],
        "installed": is_installed(key, data_dir),
        "size": size,
        "size_mb": round(size / 1048576),
        "license": spec["license"],
        "source": spec["source"],
        "usage": spec["usage"],
        "download": download_state(key),
    }


def all_status(data_dir: str = "") -> dict:
    return {key: status(key, data_dir) for key in KEYS}
