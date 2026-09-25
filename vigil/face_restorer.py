"""人脸修复引擎（可选）：YuNet 检测 + GFPGAN 逐脸增强。

模型查找同 lama/colorizer：
  数据目录 bin/ → 打包资源 → 开发仓库 models/
    gfpgan_v1.4.onnx   人脸增强（Apache-2.0，TencentARC）
    yunet_face.onnx    人脸检测（Apache-2.0，OpenCV）

GFPGAN 输入输出均为 1×3×512×512 RGB float（0-1）。检测后按框裁剪对齐，
增强再羽化贴回，保留原图背景与光照。
"""
import os

_GFP_NAME = "gfpgan_v1.4.onnx"
_YU_NAME = "yunet_face.onnx"
_gfp_sess = None
_yu_sess = None


class FaceRestoreUnavailable(Exception):
    pass


def _candidates(name: str, data_dir: str = "") -> list:
    import sys
    out = []
    if data_dir:
        out.append(os.path.join(data_dir, "bin", name))
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        out.append(os.path.join(base, name))
        out.append(os.path.join(os.path.dirname(sys.executable), name))
    out.append(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "models", name))
    return out


def gfpgan_path(data_dir: str = "") -> str:
    for p in _candidates(_GFP_NAME, data_dir):
        if os.path.isfile(p):
            return p
    return ""


def yunet_path(data_dir: str = "") -> str:
    for p in _candidates(_YU_NAME, data_dir):
        if os.path.isfile(p):
            return p
    return ""


def available(data_dir: str = "") -> bool:
    return bool(gfpgan_path(data_dir)) and _onnx_ok()


def _onnx_ok() -> bool:
    try:
        import onnxruntime  # noqa: F401
        return True
    except ImportError:
        return False


def _gfp_session(data_dir: str = ""):
    global _gfp_sess
    if _gfp_sess is None:
        import onnxruntime
        path = gfpgan_path(data_dir)
        if not path:
            raise FaceRestoreUnavailable("未找到 GFPGAN 模型文件")
        so = onnxruntime.SessionOptions()
        so.log_severity_level = 3  # 屏蔽 constant folding 噪音
        _gfp_sess = onnxruntime.InferenceSession(
            path, sess_options=so, providers=["CPUExecutionProvider"])
    return _gfp_sess


def _detect_faces(arr_rgb, data_dir: str = "", conf: float = 0.65):
    """返回人脸框列表 [(x,y,w,h), ...]（原图像素）。优先 YuNet，缺失用 Haar 兜底。"""
    import cv2
    import numpy as np
    yp = yunet_path(data_dir)
    h, w = arr_rgb.shape[:2]
    if yp:
        try:
            det = cv2.FaceDetectorYN.create(
                yp, "", (w, h), score_threshold=float(conf))
            bgr = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2BGR)
            _, faces = det.detect(bgr)
            boxes = []
            if faces is not None:
                for f in faces:
                    x, y, fw, fh = f[:4]
                    boxes.append((int(x), int(y), int(fw), int(fh)))
            return boxes
        except Exception:
            pass
    # OpenCV Haar 兜底（无额外模型，召回略低）
    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    cascade = cv2.CascadeClassifier(cascade_path)
    gray = cv2.cvtColor(arr_rgb, cv2.COLOR_RGB2GRAY)
    faces = cascade.detectMultiScale(gray, 1.1, 5, minSize=(48, 48))
    return [(int(x), int(y), int(w), int(h)) for (x, y, w, h) in faces]


def _restore_face_crop(face_rgb):
    """单张人脸 512×512 → 增强后 512×512 RGB uint8。"""
    import numpy as np
    import cv2
    sess = _gfp_session()
    name = sess.get_inputs()[0].name
    x = cv2.resize(face_rgb, (512, 512), interpolation=cv2.INTER_CUBIC)
    x = (x.astype("float32") / 255.0).transpose(2, 0, 1)[None]
    out = sess.run(None, {name: x})[0][0]
    out = np.clip(out.transpose(1, 2, 0) * 255.0, 0, 255).astype("uint8")
    return out


def enhance_faces(arr_rgb, data_dir: str = "", max_faces: int = 12,
                  expand: float = 0.18, progress_cb=None) -> "object":
    """整图人脸增强：检测 → 逐脸 GFPGAN → 羽化贴回。无人脸则原样返回。

    expand 为裁剪外扩比例（含头发/下巴）。返回 RGB uint8。
    """
    import numpy as np
    import cv2
    if arr_rgb is None or arr_rgb.size == 0:
        raise FaceRestoreUnavailable("空图像")
    if arr_rgb.ndim == 2:
        arr_rgb = np.stack([arr_rgb] * 3, axis=2)
    if arr_rgb.shape[2] == 4:
        arr_rgb = arr_rgb[:, :, :3].copy()
    else:
        arr_rgb = arr_rgb.copy()
    if not available(data_dir):
        raise FaceRestoreUnavailable("人脸修复引擎未就绪（缺 GFPGAN/onnxruntime）")

    boxes = _detect_faces(arr_rgb, data_dir)
    if not boxes:
        return arr_rgb
    if progress_cb:
        progress_cb(0, len(boxes))

    h, w = arr_rgb.shape[:2]
    out = arr_rgb.copy()
    for i, (x, y, bw, bh) in enumerate(boxes[:max_faces]):
        # 外扩方形裁剪
        cx, cy = x + bw / 2.0, y + bh / 2.0
        side = max(bw, bh) * (1.0 + expand * 2)
        x0 = int(max(0, cx - side / 2))
        y0 = int(max(0, cy - side / 2))
        x1 = int(min(w, cx + side / 2))
        y1 = int(min(h, cy + side / 2))
        if x1 - x0 < 24 or y1 - y0 < 24:
            continue
        crop = arr_rgb[y0:y1, x0:x1]
        try:
            restored = _restore_face_crop(crop)
        except Exception:
            continue
        restored = cv2.resize(restored, (x1 - x0, y1 - y0),
                              interpolation=cv2.INTER_CUBIC)
        # 羽化贴回：中心全强度，边缘淡出，避免硬边
        fh, fw = y1 - y0, x1 - x0
        mask = np.ones((fh, fw), "float32")
        feather = max(4, int(min(fh, fw) * 0.08))
        ramp = np.linspace(0, 1, feather, dtype="float32")
        mask[:feather, :] *= ramp[:, None]
        mask[-feather:, :] *= ramp[::-1][:, None]
        mask[:, :feather] *= ramp[None, :]
        mask[:, -feather:] *= ramp[::-1][None, :]
        mask3 = mask[:, :, None]
        out[y0:y1, x0:x1] = (
            restored.astype("float32") * mask3
            + out[y0:y1, x0:x1].astype("float32") * (1.0 - mask3)
        ).astype("uint8")
        if progress_cb:
            try:
                progress_cb(i + 1, min(len(boxes), max_faces))
            except Exception:
                pass
    return out
