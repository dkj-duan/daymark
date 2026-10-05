"""二维码工具：生成（segno，可选依赖）与识别（OpenCV QRCodeDetector，可选依赖）。
支持文本 / Wi-Fi（segno.make_wifi 标准转义）两种内容，PNG / SVG 两种
输出（SVG 矢量印刷不糊），可选透明背景。

两个能力各自独立降级：缺 segno 只影响生成，缺 cv2 只影响识别，
状态接口分别回报并给中文安装提示。生成的 PNG 走 segno 自带的
zlib 编码器，不依赖 Pillow；识别直接吃图片字节，支持一张图里多个码。
"""
from __future__ import annotations

import base64
import io

ECC_LEVELS = ("l", "m", "q", "h")
OUTPUT_FORMATS = ("png", "svg")
WIFI_AUTHS = ("WPA", "WEP", "nopass")
MAX_TEXT_CHARS = 2000          # 二维码内容上限（版本 40 也装不下更多）
MAX_IMAGE_MB = 20              # 识别图片体积上限
SUPPORTED_IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".bmp")


class QrError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _segno():
    try:
        import segno
    except ImportError as e:
        raise QrError(
            400,
            "二维码生成需要安装 segno：点「一键安装」或执行 pip install segno"
            "（装好后无需重启即可重试）") from e
    return segno


def _cv2():
    try:
        import cv2
    except ImportError as e:
        raise QrError(
            400,
            "二维码识别需要安装 OpenCV：点「一键安装」或执行 "
            "pip install opencv-contrib-python-headless") from e
    return cv2


def segno_available() -> bool:
    try:
        _segno()
        return True
    except QrError:
        return False


def decode_available() -> bool:
    try:
        _cv2()
        return True
    except QrError:
        return False


# ---------- 生成 ----------

def _render(qr, scale: int, border: int, fmt: str, transparent: bool,
            dark: str, light: str) -> dict:
    """segno QR 对象 → base64 产物（PNG 位图 / SVG 矢量）。"""
    segno = _segno()
    try:
        buf = io.BytesIO()
        qr.save(buf, kind=fmt, scale=scale, border=border, dark=dark,
                light=None if transparent else light)
    except (ValueError, TypeError) as e:
        # segno 对色值非法等抛 ValueError
        raise QrError(400, f"无法生成二维码：{e}") from e
    return {
        "name": f"二维码.{fmt}",
        "data": base64.b64encode(buf.getvalue()).decode("ascii"),
        "size": buf.tell(),
        "version": getattr(qr, "version", None),
        "fmt": fmt,
    }


def _common_params(scale, border, ecc=None) -> tuple[int, int, str]:
    try:
        scale = int(scale)
        border = int(border)
    except (TypeError, ValueError) as e:
        raise QrError(400, "尺寸参数无效") from e
    if not 1 <= scale <= 16:
        raise QrError(400, "单元格大小取值 1-16")
    if not 0 <= border <= 10:
        raise QrError(400, "留白边框取值 0-10")
    ecc_l = str(ecc or "m").lower()
    if ecc_l not in ECC_LEVELS:
        raise QrError(400, f"容错等级必须是 {'/'.join(ECC_LEVELS).upper()}")
    return scale, border, ecc_l


def generate(text: str, scale: int = 8, border: int = 2, ecc: str = "m",
             dark: str = "#000000", light: str = "#FFFFFF",
             fmt: str = "png", transparent: bool = False) -> dict:
    """文本 → 二维码。dark/light 支持任意 CSS 色值（segno 校验）；
    fmt=png/svg；transparent 时背景不写色（PNG alpha / SVG 无底矩形）。"""
    segno = _segno()
    text = str(text or "")
    if not text.strip():
        raise QrError(400, "请输入二维码内容")
    if len(text) > MAX_TEXT_CHARS:
        raise QrError(400, f"内容过长（上限 {MAX_TEXT_CHARS} 字符）")
    scale, border, ecc_l = _common_params(scale, border, ecc)
    fmt_l = str(fmt or "png").lower().lstrip(".")
    if fmt_l not in OUTPUT_FORMATS:
        raise QrError(400, f"输出格式必须是 {'/'.join(OUTPUT_FORMATS)}")
    try:
        qr = segno.make(text, error=ecc_l)
    except (ValueError, TypeError) as e:
        # 内容超出该容错等级可编码的版本范围
        raise QrError(400, f"无法生成二维码：{e}") from e
    res = _render(qr, scale, border, fmt_l, transparent,
                  str(dark or "#000000"), str(light or "#FFFFFF"))
    res["ecc"] = ecc_l
    return res


def _wifi_escape(value: str) -> str:
    """WIFI: 载荷转义：\ ; , : " 五个字符前加反斜杠（Wi-Fi Alliance 规范）。"""
    out = []
    for ch in value:
        out.append("\\" + ch if ch in '\;,:"' else ch)
    return "".join(out)


def _wifi_payload(ssid: str, password: str, auth: str, hidden: bool) -> str:
    """/Android 与 Wi-Fi Alliance 通行的 Wi-Fi 二维码格式。
    nopass 不带 P 字段；hidden 默认省略（H:true 仅在隐藏时出现）。"""
    parts = [f"WIFI:T:{auth}", f"S:{_wifi_escape(ssid)}"]
    if auth != "nopass":
        parts.append(f"P:{_wifi_escape(password)}")
    if hidden:
        parts.append("H:true")
    return ";".join(parts) + ";;"


def generate_wifi(ssid: str, password: str = "", auth: str = "WPA",
                  hidden: bool = False, scale: int = 8, border: int = 2,
                  fmt: str = "png", transparent: bool = False,
                  dark: str = "#000000", light: str = "#FFFFFF") -> dict:
    """Wi-Fi 模板 → 标准 WIFI: 字符串二维码（segno.make_wifi 负责转义）。"""
    segno = _segno()
    ssid = str(ssid or "").strip()
    if not ssid:
        raise QrError(400, "请输入 Wi-Fi 名称（SSID）")
    if len(ssid) > 32:
        raise QrError(400, "Wi-Fi 名称最长 32 字符")
    auth_u = str(auth or "WPA").upper()
    if auth_u not in WIFI_AUTHS:
        raise QrError(400, f"加密方式必须是 {'/'.join(WIFI_AUTHS)}")
    password = str(password or "")
    if auth_u in ("WPA", "WEP") and not password:
        raise QrError(400, "该加密方式需要填写密码")
    if len(password) > 64:
        raise QrError(400, "Wi-Fi 密码最长 64 字符")
    scale, border, _ecc = _common_params(scale, border, "m")
    fmt_l = str(fmt or "png").lower().lstrip(".")
    if fmt_l not in OUTPUT_FORMATS:
        raise QrError(400, f"输出格式必须是 {'/'.join(OUTPUT_FORMATS)}")
    qr = segno.make(_wifi_payload(ssid, password, auth_u, bool(hidden)),
                    error="m")
    return _render(qr, scale, border, fmt_l, transparent,
                   str(dark or "#000000"), str(light or "#FFFFFF"))


# ---------- 识别 ----------

def decode(image_b64: str) -> dict:
    """base64 图片 → 识别到的内容列表（一张图可含多个码）。"""
    cv2 = _cv2()
    try:
        raw = base64.b64decode(str(image_b64 or ""))
    except Exception as e:
        raise QrError(400, "图片数据不是合法的 Base64") from e
    if not raw:
        raise QrError(400, "请先提供图片")
    if len(raw) > MAX_IMAGE_MB * 1024 * 1024:
        raise QrError(400, f"图片超过 {MAX_IMAGE_MB}MB 上限")
    import numpy as np
    arr = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8),
                       cv2.IMREAD_COLOR)
    if arr is None:
        raise QrError(400, "图片无法识别（格式不支持或已损坏）")
    detector = cv2.QRCodeDetector()
    try:
        retval, decoded, _points, _straight = (
            detector.detectAndDecodeMulti(arr))
    except cv2.error as e:
        raise QrError(400, f"识别失败：{e}") from e
    texts = [t for t in (decoded or []) if t]
    if not retval or not texts:
        # detectAndDecodeMulti 对单码大图偶发漏检，补一次单码检测
        text, _points, _straight = detector.detectAndDecode(arr)
        texts = [text] if text else []
    return {"count": len(texts), "texts": texts}
