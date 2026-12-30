"""截图 OCR 与桌面钉图。

- capture_screen：Pillow ImageGrab 截屏
- ocr_image：rapidocr → winocr → pytesseract → Windows.Media.Ocr(PS) 依次尝试
  （Windows.Media.Ocr 在部分机器上引擎可建但识别恒为空，只作兜底）
- pin_image：置顶悬浮窗显示截图（tkinter）
- SnipTool：微信式自由截图——全屏压暗、亮区框选、8 手柄缩放、区内拖动、
  悬浮工具条（标注/取色/撤销/钉住/识字/保存/完成/关闭）
- 识字结果窗：desktop GUI 注入的 antd 小窗优先（desktop_ocr_panel），
  pywebview 缺席/打开失败时回退 Tk 面板（_show_result_panel_tk）
"""
from __future__ import annotations

import base64
import io
import logging
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import Future

from .model_slot import ModelSlot
from .ocr_text import normalize_ocr_text
from .snip_sensitive import REDACTION_FILL, REDACTION_EDGE
from .snip_annot import (
    ARROW_STROKE, MOSAIC_BRUSH, NUMBER_RADIUS, TEXT_FONT_PX, annot_bbox,
    annot_hit, annot_move_to, annot_snapshot, arrow_polygon, measure_layout,
    shift_annot, shape_layer_bounds, text_commit_action, text_line_px, text_width)

log = logging.getLogger("vigil.ocr")


class OcrError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def capture_screen(region=None) -> bytes:
    try:
        from PIL import ImageGrab
    except ImportError as e:
        raise OcrError("截图需要 Pillow：pip install Pillow", 400) from e
    try:
        if region:
            x, y, w, h = [int(v) for v in region[:4]]
            img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
        else:
            img = ImageGrab.grab(all_screens=True)
    except Exception as e:
        raise OcrError(f"截图失败：{e}", 500) from e
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def png_to_base64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def base64_to_bytes(data: str) -> bytes:
    s = (data or "").strip()
    if "," in s and s.lower().startswith("data:"):
        s = s.split(",", 1)[1]
    try:
        raw = base64.b64decode(s)
    except Exception as e:
        raise OcrError("图片不是合法 Base64", 400) from e
    if len(raw) < 8:
        raise OcrError("图片数据为空", 400)
    return raw


def ocr_status() -> dict:
    engines = []
    try:
        import rapidocr_onnxruntime  # noqa: F401
        engines.append("rapidocr")
    except Exception as e:
        log.debug("rapidocr 引擎不可用：%s", e)
    try:
        import winocr  # noqa: F401
        engines.append("winocr")
    except Exception as e:
        log.debug("winocr 引擎不可用：%s", e)
    try:
        import pytesseract  # noqa: F401
        engines.append("pytesseract")
    except Exception as e:
        log.debug("pytesseract 引擎不可用：%s", e)
    if sys.platform.startswith("win"):
        engines.append("windows-media-ocr")
    return {"available": bool(engines), "engines": engines, "platform": sys.platform}


def _load_rapid_ocr(_data_dir):
    from rapidocr_onnxruntime import RapidOCR

    # 限制推理并行度，给前台操作留出 CPU。
    return RapidOCR(intra_op_num_threads=4)


# 截图、屏幕记忆和 PDF 共用模型。给连续识别留两分钟，空闲后由调度器释放。
_rapid_slot = ModelSlot("本地 OCR", _load_rapid_ocr, idle_seconds=120.0)
_rapid_lock = threading.Lock()


def _rapidocr_rows(png: bytes):
    """返回原始识别行，保留坐标；与全文识别共用模型和锁。"""
    with _rapid_slot.use() as engine:
        import numpy as np
        from PIL import Image

        img = Image.open(io.BytesIO(png)).convert("RGB")
        arr = np.asarray(img)[:, :, ::-1]      # RGB → BGR（cv2 口径）
        with _rapid_lock:
            # 关闭角度分类器，避免宽行英文被误判旋转 180°。
            result, _elapse = engine(arr, use_cls=False)
    return result or []


def _ocr_rapidocr(png: bytes) -> str:
    """PaddleOCR 模型 + onnxruntime，离线本地识别。"""
    return "\n".join(str(line[1]) for line in _rapidocr_rows(png) if len(line) > 1).strip()


def rapid_ocr_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return True
    except Exception:
        return False


def rapid_ocr_text(data: bytes) -> str:
    """只走 RapidOCR 单引擎的识别入口（后台批量场景用）：
    引擎缺失抛 ImportError，不串联慢引擎兜底——PowerShell 系统兜底一次几秒，
    放进采集线程会把节奏拖垮。"""
    return _ocr_rapidocr(data)


def warm_up() -> bool:
    """后台预热 RapidOCR（桌面启动后调一次）：首个识字不再等模型加载。

    冷启动首调用要 import onnxruntime + 建三个 session（实测约 1s，机械盘/杀软
    扫描时更久），而识字面板要等 OCR 完成才创建——启动早期第一次点识字会像
    「没反应」（2026-10 用户反馈）。这里提前把引擎建好。
    缺包/失败只记日志、返回 False，绝不触发系统引擎兜底（那会起 PowerShell）。"""
    if not rapid_ocr_available():
        log.info("未安装 RapidOCR，跳过 OCR 预热（首字仍会尝试系统引擎）")
        return False
    try:
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (12, 12), "white").save(buf, format="PNG")
        _ocr_rapidocr(buf.getvalue())
        log.info("OCR 引擎预热完成")
        return True
    except Exception:
        log.warning("OCR 引擎预热失败（首次识字可能变慢）", exc_info=True)
        return False


def _load_snip_ui():
    import tkinter as tk
    from PIL import Image, ImageDraw, ImageGrab, ImageTk

    from . import snip_toolbar, snip_windows

    return tk, Image, ImageDraw, ImageGrab, ImageTk, snip_toolbar, snip_windows


def warm_up_snip():
    """桌面后台预载截图依赖；不创建 Tk 解释器，也不读取屏幕。"""
    try:
        _load_snip_ui()
    except (ImportError, OSError):
        log.debug("截图依赖未能预载，呼出时会重新加载", exc_info=True)


def _ocr_winocr(png: bytes) -> str:
    import winocr
    from PIL import Image
    img = Image.open(io.BytesIO(png))
    res = winocr.recognize_pil(img, "zh-Hans")
    return (res.text or "").strip()


def _ocr_tesseract(png: bytes) -> str:
    import pytesseract
    from PIL import Image
    img = Image.open(io.BytesIO(png))
    try:
        return pytesseract.image_to_string(img, lang="chi_sim+eng").strip()
    except Exception:
        return pytesseract.image_to_string(img).strip()


def _ocr_windows_media(png: bytes) -> str:
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        with open(path, "wb") as f:
            f.write(png)
        ps = r'''
Add-Type -AssemblyName System.Runtime.WindowsRuntime
[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
[Windows.Storage.StorageFile, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
$null = [System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeSystemExtensions]
function Await($WinRtTask, $ResultType) {
  $asTask = [System.WindowsRuntimeSystemExtensions].GetMethods() | ? {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
  } | ? { $_.MakeGenericMethod($ResultType) }
  $netTask = $asTask.Invoke($null, @($WinRtTask))
  $netTask.Wait(-1) | Out-Null
  $netTask.Result
}
$path = {PATH}
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
# 引擎语言必须显式挑：TryCreateFromUserProfileLanguages 在部分机器上会给出
# 识别语言为空的坏引擎（能建但永远识别出空文本），且不能只写 zh-Hans
$langs = @([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | ForEach-Object { $_.LanguageTag })
$ordered = @($langs | Sort-Object { if ($_ -like 'zh*') { 0 } elseif ($_ -like 'en*') { 1 } else { 2 } }) + @('zh-Hans','en-US')
$engine = $null
foreach ($tag in $ordered | Select-Object -Unique) {
  try { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new($tag)) } catch { $engine = $null }
  if ($engine) { break }
}
if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if (-not $engine) { Write-Error 'OCR 引擎不可用：请在系统设置安装中文语言的可选功能（文本识别）'; exit 2 }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
Write-Output $result.Text
'''
        # 路径直接内联（{PATH} 占位符）：-Command 会把额外参数拼进命令文本，
        # $args 拿不到东西，之前系统 OCR 兜底实际一直喂的是空路径
        ps = ps.replace("{PATH}", _ps_quote(path))
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, timeout=60,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        out = (proc.stdout or b"").decode("utf-8", "replace").strip()
        if proc.returncode != 0:
            err = (proc.stderr or b"").decode("utf-8", "replace").strip()
            raise OcrError(f"系统 OCR 失败：{err or out or '未知错误'}", 500)
        return out
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def ocr_image(png: bytes) -> dict:
    if not png:
        raise OcrError("图片为空", 400)
    errors = []
    for name, fn in (
        ("rapidocr", lambda: _ocr_rapidocr(png)),
        ("winocr", lambda: _ocr_winocr(png)),
        ("pytesseract", lambda: _ocr_tesseract(png)),
        ("windows-media-ocr", lambda: _ocr_windows_media(png)),
    ):
        try:
            return {"ok": True, "text": normalize_ocr_text(fn() or ""),
                    "engine": name}
        except ImportError:
            continue
        except OcrError as e:
            errors.append(f"{name}: {e.message}")
        except Exception as e:
            errors.append(f"{name}: {e}")
    hint = "未检测到可用 OCR。可选：pip install rapidocr-onnxruntime（推荐），或安装 Tesseract + pytesseract。"
    if errors:
        hint += " 失败详情：" + "；".join(errors[:2])
    raise OcrError(hint, 503)


_pin_lock = threading.Lock()
_pin_windows: list = []


def pin_resize_box(w0, h0, rx, ry, dx, dy, aspect, corner, min_w, max_w):
    """钉图四角拖拽的纯几何：等比缩放、固定对角、按主轴取尺寸。

    w0/h0 是无边框窗口的图像尺寸，rx/ry 是窗口左上角；
    返回 (图像宽, 图像高, 窗口 x, 窗口 y)。Tk 闭包里只调它，便于单测。
    """
    if abs(dx) >= abs(dy):
        w = w0 + dx if corner in ("ne", "se") else w0 - dx
    else:
        h = h0 + dy if corner in ("sw", "se") else h0 - dy
        w = h * aspect
    w = max(min_w, min(max_w, int(round(w))))
    h = max(1, int(round(w / aspect)))
    x, y = rx, ry
    if corner in ("sw", "nw"):
        x = rx + w0 - w    # 右边固定
    if corner in ("ne", "nw"):
        y = ry + h0 - h    # 下边固定
    return w, h, x, y


PIN_MAX_PIXELS = 16_000_000    # 钉图单帧缩放上限（约 16MP），再大只是卡顿
PIN_SETTLE_MS = 120            # 滚轮停下后再做一次 LANCZOS 高质量重采样


def pin_max_scale(width, height, fit_scale, hard_max=4.0):
    """钉图滚轮最大倍率：硬顶 4×，且整帧不超过 PIN_MAX_PIXELS。

    4K 截图放到 4× 是 1.3 亿像素，PIL 一帧要几秒、PhotoImage 还要再复制
    几百 MB——表现为滚轮一顿一顿地闪。屏幕本来就看不全，按像素预算收窄
    比让用户卡在「假死」里更合理；至少保留初始适配倍率，不能比打开时还小。
    """
    if width <= 0 or height <= 0:
        return float(hard_max)
    cap = (PIN_MAX_PIXELS / float(width * height)) ** 0.5
    return max(float(fit_scale), min(float(hard_max), cap))


def _pin_edge_color(image):
    """取图像四角均色作为窗口底色：缩放露出的边缘与画面接近，不闪白。"""
    rgb = image.convert("RGB")
    w, h = rgb.size
    picks = ((0, 0), (max(0, w - 1), 0),
             (0, max(0, h - 1)), (max(0, w - 1), max(0, h - 1)))
    colors = [rgb.getpixel(p) for p in picks]
    return "#%02x%02x%02x" % tuple(
        sum(c[i] for c in colors) // max(1, len(colors)) for i in range(3))


def pin_copy_to_clipboard(image, *, png=None) -> bool:
    """钉图同时写进系统剪贴板（钉住后可直接粘到别的应用，也进剪贴板历史）。

    失败只记日志、不影响钉图本身；这里刻意不做「存文件兜底」——用户要的是
    钉在桌面，悄悄往 Pictures 多写一张反而是惊吓（截图确认路径才需要那个兜底）。
    """
    from .. import clipboard
    try:
        if clipboard.write_image(image, **({"png": png} if png is not None else {})):
            return True
        log.warning("钉图写入剪贴板失败（钉图不受影响）")
    except Exception:
        log.warning("钉图写入剪贴板异常（钉图不受影响）", exc_info=True)
    return False


def _pin_apply_frame(root, label, photo, box, previous_box):
    """一次事件中切图与落位，尺寸未变时不触发 Windows 重排。"""
    label.configure(image=photo)
    label.image = photo
    if box != previous_box:
        x, y, width, height = box
        root.geometry(f"{width}x{height}+{x}+{y}")


_pin_opener = None
_pin_closer = None


def set_pin_opener(opener, closer=None):
    """注入 WebView2 硬件加速钉图打开器与关闭器（桌面壳启动时注入）。

    未注入或 opener 返回 None 时自动回退到 Tk 钉图窗口。"""
    global _pin_opener, _pin_closer
    _pin_opener = opener
    _pin_closer = closer


def pin_image(png: bytes, title: str = "截图钉住") -> dict:
    try:
        from PIL import Image
    except ImportError as e:
        raise OcrError(f"钉图需要 Pillow：{e}", 400) from e

    orig = Image.open(io.BytesIO(png))
    # 产品口径：钉住 = 钉到桌面 + 进剪贴板（两个入口——截图页与框选工具条——共用这里）；
    # 剪贴板是否写成功回给界面，失败时别让用户以为复制好了
    if orig.format != "PNG":
        png = None
    copied = pin_copy_to_clipboard(orig, png=png)

    # 桌面端优先使用 WebView2 硬件加速钉图（GPU 缩放 + 原生圆角 + 无锯齿右键菜单）
    if _pin_opener is not None and png is not None:
        try:
            opened = _pin_opener(png, orig, title, copied)
            if isinstance(opened, dict) and opened.get("ok"):
                return opened
        except Exception:
            log.exception("WebView2 钉图打开失败，回退 Tk 钉图")

    try:
        import tkinter as tk
        from PIL import ImageTk
    except ImportError as e:
        raise OcrError(f"钉图需要 tkinter 与 Pillow：{e}", 400) from e
    try:
        import ctypes
        user32 = ctypes.windll.user32
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        # 虚拟桌面矩形（支持负坐标副屏，滚轮缩放绝不把副屏钉图拽回主屏）
        vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
        vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
        if vw <= 0 or vh <= 0:
            vx, vy, vw, vh = 0, 0, sw, sh
    except Exception:
        sw, sh = 1920, 1080
        vx, vy, vw, vh = 0, 0, sw, sh
    vrect = (vx, vy, vw, vh)
    # 滚动/拖拽缩放用的轻量代理图（原图长边 > 1280px 时预生成一次，单帧快 5~15 倍）
    fast_orig = orig
    if max(orig.width, orig.height) > 1280:
        fast_orig = orig.copy()
        fast_orig.thumbnail((1200, 1200), Image.Resampling.BILINEAR)
    # 钉图初始显示原始像素，尺寸超过屏幕时允许用户拖动或滚轮缩小。
    scale = 1.0
    img = orig
    # 滚轮缩放范围：相对原图 5%~400%；最长边至少 48px。
    min_scale = min(scale, max(0.05, 48.0 / max(orig.width, orig.height, 1)))
    max_scale = pin_max_scale(orig.width, orig.height, scale)

    # 注册表不持有任何 Tk 引用，关闭和释放都由创建窗口的线程执行。
    pin = {"stop": threading.Event(), "done": threading.Event()}
    ready = threading.Event()

    def _open():
        root = tk.Tk()
        try:
            root.title(title)
            # 无边框钉图：只留图片本体（微信钉图同款）。关闭走双击/右键/Esc
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.resizable(False, False)
            bg = _pin_edge_color(orig)
            root.configure(bg=bg)
            ph = ImageTk.PhotoImage(img, master=root)
            # 无边框：不加 highlightthickness，窗口与图片等大
            lbl = tk.Label(root, image=ph, cursor="fleur", bg=bg,
                           highlightthickness=0)
            lbl.image = ph
            root.geometry(f"{img.width}x{img.height}")
            root.pack_propagate(False)
            lbl.pack(fill="both", expand=True)
            state = {"scale": scale, "resize": None, "drag": None, "last": 0.0,
                     "box": None, "fast": False, "wheel_job": None,
                     "settle_job": None, "pending": None, "alpha": 1.0}

            def set_alpha(value: float):
                from .snip_prefs import PIN_ALPHA_MAX, PIN_ALPHA_MIN
                alpha = max(PIN_ALPHA_MIN, min(PIN_ALPHA_MAX, float(value)))
                state["alpha"] = alpha
                try:
                    root.attributes("-alpha", alpha)
                except Exception:
                    log.debug("钉图透明度设置失败", exc_info=True)

            def cancel(job_key):
                job = state.get(job_key)
                if not job:
                    return
                try:
                    root.after_cancel(job)
                except Exception:
                    log.debug("钉图定时器取消失败", exc_info=True)
                state[job_key] = None

            def render_size(nw, nh, x, y, fast=False):
                """重采样并落位，在同一轮界面事件中更新图片和窗口。

                fast=True（滚轮/拖拽过程）优先用轻量代理图缩放，单帧仅几毫秒；
                停手后 settle() 再从原图用 LANCZOS 补一拍锐利高清图。"""
                src = fast_orig if (fast and max(nw, nh) <= max(fast_orig.width, fast_orig.height) * 1.15) else orig
                resized = src.resize((max(1, nw), max(1, nh)),
                                     Image.BILINEAR if fast else Image.LANCZOS)
                pic = ImageTk.PhotoImage(resized, master=root)
                box = (x, y, nw, nh)
                # 先切换 image 再释放旧引用，避免 Tcl 引用已删除的图片。
                _pin_apply_frame(root, lbl, pic, box, state.get("box"))
                state["box"] = box
                state["scale"] = nw / max(1, orig.width)
                state["fast"] = bool(fast)

            def settle():
                """滚轮停下后补一拍 LANCZOS，把快速预览的毛边收干净。"""
                state["settle_job"] = None
                state["zoom_anchor"] = None
                if state["fast"]:
                    x, y, w, h = state["box"]
                    render_size(w, h, x, y)

            def schedule_settle():
                cancel("settle_job")
                state["settle_job"] = root.after(PIN_SETTLE_MS, settle)

            def render_scale(new_scale, fast=True):
                """按原图等比缩放：优先锚定鼠标指针位置，不脱离鼠标、不漂移。"""
                from .snip_prefs import pin_cursor_zoom_box
                new_scale = max(min_scale, min(max_scale, float(new_scale)))
                if abs(new_scale - state["scale"]) < 1e-4 and state["fast"] == fast:
                    return
                nw = max(1, int(round(orig.width * new_scale)))
                nh = max(1, int(round(orig.height * new_scale)))
                box = state.get("box")
                if box is None:
                    box = (root.winfo_rootx(), root.winfo_rooty(),
                           root.winfo_width(), root.winfo_height())
                anchor = state.get("zoom_anchor")
                if anchor is None:
                    cx = box[0] + box[2] // 2
                    cy = box[1] + box[3] // 2
                    anchor = (cx, cy, 0.5, 0.5)
                nx, ny, _, _ = pin_cursor_zoom_box(box, (nw, nh), anchor, vrect)
                render_size(nw, nh, nx, ny, fast=fast)

            def flush_wheel():
                state["wheel_job"] = None
                target = state["pending"]
                state["pending"] = None
                if target is None:
                    return
                render_scale(target, fast=True)
                # 注意别让 render_scale ↔ schedule_settle ↔ settle 互相引用：
                # 嵌套函数成环后 Tk 对象要等别的线程 GC，会在错误线程析构
                # Tcl 解释器（Tcl_AsyncDelete → 进程直接闪退）。
                if state["fast"]:
                    schedule_settle()

            def on_wheel(e):
                delta = getattr(e, "delta", 0)
                if not delta:   # X11 用 Button-4/5
                    n = getattr(e, "num", 0)
                    delta = 120 if n == 4 else -120 if n == 5 else 0
                if not delta:
                    return "break"
                # Ctrl + 滚轮：平滑调节钉图透明度（0.25 ~ 1.0）
                if getattr(e, "state", 0) & 0x4:
                    from .snip_prefs import step_pin_alpha
                    steps = max(1, abs(int(delta)) // 120)
                    set_alpha(step_pin_alpha(state["alpha"], steps if delta > 0 else -steps))
                    return "break"
                # 锁定光标锚点比例：鼠标没动过 (>3px) 就复用同一个浮点比例，连滚 20 格零漂移
                mx, my = int(getattr(e, "x_root", 0)), int(getattr(e, "y_root", 0))
                prev_anchor = state.get("zoom_anchor")
                if prev_anchor is None or abs(mx - prev_anchor[0]) > 3 or abs(my - prev_anchor[1]) > 3:
                    box = state.get("box")
                    if box is None:
                        box = (root.winfo_rootx(), root.winfo_rooty(),
                               max(1, root.winfo_width()), max(1, root.winfo_height()))
                    bw, bh = max(1, box[2]), max(1, box[3])
                    rx = (mx - box[0]) / float(bw)
                    ry = (my - box[1]) / float(bh)
                    # 指针在图内才锁鼠标点；否则回退到窗口中心
                    if 0.0 <= rx <= 1.0 and 0.0 <= ry <= 1.0:
                        state["zoom_anchor"] = (mx, my, rx, ry)
                    else:
                        state["zoom_anchor"] = (box[0] + bw / 2.0, box[1] + bh / 2.0, 0.5, 0.5)
                cancel("settle_job")
                steps = max(1, abs(int(delta)) // 120)
                factor = 1.12 ** steps if delta > 0 else 1.12 ** -steps
                # 合并同帧滚轮事件，10ms 刷新兼顾跟手与低 CPU 占用
                base = state["pending"] if state["pending"] is not None else state["scale"]
                state["pending"] = max(min_scale, min(max_scale, base * factor))
                if state["wheel_job"] is None:
                    state["wheel_job"] = root.after(10, flush_wheel)
                return "break"

            CORNER_PX = 14
            CORNER_CURSOR = {"nw": "size_nw_se", "se": "size_nw_se",
                             "ne": "size_ne_sw", "sw": "size_ne_sw"}

            def corner_at(e):
                """指针落在四角 14px 内就返回角名（用于边角拖拽缩放）。"""
                px = e.x_root - root.winfo_rootx()
                py = e.y_root - root.winfo_rooty()
                W, H = root.winfo_width(), root.winfo_height()
                if px <= CORNER_PX and py <= CORNER_PX:
                    return "nw"
                if px >= W - CORNER_PX and py <= CORNER_PX:
                    return "ne"
                if px <= CORNER_PX and py >= H - CORNER_PX:
                    return "sw"
                if px >= W - CORNER_PX and py >= H - CORNER_PX:
                    return "se"
                return ""

            def set_cursor(corner):
                if corner == state.get("cursor_corner", ""):
                    return
                try:
                    lbl.configure(cursor=CORNER_CURSOR.get(corner, "fleur"))
                    state["cursor_corner"] = corner
                except Exception:
                    log.debug("钉图光标切换失败", exc_info=True)

            def start(e):
                # Windows 把滚轮事件投给焦点窗口：点一下钉图后滚轮才稳定生效
                try:
                    root.focus_force()
                    lbl.focus_set()
                except Exception:
                    log.debug("钉图抢焦点失败", exc_info=True)
                cancel("wheel_job")
                cancel("settle_job")  # 大图的高质量重采样等松手后再补
                state["pending"] = None
                corner = corner_at(e)
                if corner:
                    state["resize"] = {
                        "corner": corner,
                        "x": e.x_root, "y": e.y_root,
                        "w": root.winfo_width(),
                        "h": root.winfo_height(),
                        "rx": root.winfo_rootx(), "ry": root.winfo_rooty(),
                    }
                    state["last"] = 0.0
                else:
                    # Tk 延后应用 geometry，移动中混用旧窗口位置和局部坐标会抖动。
                    x, y = root.winfo_rootx(), root.winfo_rooty()
                    state["drag"] = (e.x_root - x, e.y_root - y)
                    state["box"] = (x, y, root.winfo_width(), root.winfo_height())

            def on_motion(e):
                if state.get("resize") or state.get("drag"):
                    return
                set_cursor(corner_at(e))

            def on_drag(e, fast=True):
                r = state.get("resize")
                if r is None:
                    if state["drag"] is None:
                        return
                    dx, dy = state["drag"]
                    x, y = e.x_root - dx, e.y_root - dy
                    box = state["box"]
                    if (x, y) != box[:2]:
                        root.geometry(f"+{x}+{y}")
                        state["box"] = (x, y, box[2], box[3])
                    return
                now = time.monotonic()
                if fast and now - state["last"] < 0.03:
                    return          # 拖拽中 ~33fps；收尾那一下不限流
                state["last"] = now
                aspect = orig.width / max(1, orig.height)
                dx = e.x_root - r["x"]
                dy = e.y_root - r["y"]
                w, h, x, y = pin_resize_box(
                    r["w"], r["h"], r["rx"], r["ry"], dx, dy, aspect,
                    r["corner"],
                    max(1, int(orig.width * min_scale)),
                    max(1, int(orig.width * max_scale)))
                if (x, y, w, h) != state["box"]:
                    render_size(w, h, x, y, fast=fast)

            def end_drag(e):
                if state["resize"] or state["drag"] is not None:
                    state["last"] = 0.0
                    on_drag(e, fast=True)  # 松手位置可能比最后一条移动事件更新
                    if state["fast"]:
                        schedule_settle()
                    state["resize"] = None
                    state["drag"] = None
                set_cursor(corner_at(e))

            def close_pin_menu():
                m = state.pop("menu_win", None)
                if m is not None:
                    try:
                        m.destroy()
                    except Exception as _exc:
                        log.debug("忽略非致命异常（%s）", _exc)

            def open_pin_menu(e):
                """钉图自定义圆角右键菜单（替代老式 Win32/Tk 灰框菜单）。"""
                from . import snip_pin_menu as pm
                from . import snip_toolbar as tb
                close_pin_menu()
                scale = tb.dpi_scale()
                menu_win = tk.Toplevel(root)
                menu_win.overrideredirect(True)
                menu_win.attributes("-topmost", True)
                menu_win.configure(bg="#ffffff")
                state["menu_win"] = menu_win
                # Win11 DWM 原生硬件抗锯齿圆角 + 真实软阴影（无 1-bit 色键锯齿）
                native_round = False
                try:
                    menu_win.update_idletasks()
                    native_round = pm.apply_native_rounded_window(menu_win.winfo_id())
                except Exception:
                    native_round = False
                m_state = {"hover": None, "ph": None, "hits": [], "keyed": False}

                first_img, hits = pm.render_menu(
                    alpha=state["alpha"], hover=None, scale=scale,
                    key_bg=False, draw_border=not native_round)
                mw, mh = first_img.size
                sw_m = root.winfo_screenwidth()
                sh_m = root.winfo_screenheight()
                mx, my = pm.menu_position(e.x_root, e.y_root, mw, mh, sw_m, sh_m)
                menu_win.geometry(f"{mw}x{mh}+{mx}+{my}")
                ph0 = ImageTk.PhotoImage(first_img, master=menu_win)
                m_state["ph"] = ph0
                m_state["hits"] = hits
                mlbl = tk.Label(menu_win, image=ph0, bd=0, highlightthickness=0,
                                bg="#ffffff", cursor="hand2")
                mlbl.image = ph0
                mlbl.pack(fill="both", expand=True)

                def redraw(hover=None):
                    if state.get("menu_win") is not menu_win:
                        return
                    pic, new_hits = pm.render_menu(
                        alpha=state["alpha"], hover=hover, scale=scale,
                        key_bg=False, draw_border=not native_round)
                    ph_n = ImageTk.PhotoImage(pic, master=menu_win)
                    mlbl.configure(image=ph_n)
                    mlbl.image = ph_n
                    m_state["ph"] = ph_n
                    m_state["hits"] = new_hits
                    m_state["hover"] = hover

                def on_m_motion(ev):
                    act = pm.hit_test(m_state["hits"], ev.x, ev.y)
                    if act != m_state["hover"]:
                        redraw(act)

                def on_m_leave(_ev):
                    if m_state["hover"] is not None:
                        redraw(None)

                def on_m_click(ev):
                    act = pm.hit_test(m_state["hits"], ev.x, ev.y)
                    if not act:
                        return
                    if act.startswith("alpha:"):
                        set_alpha(float(act.split(":", 1)[1]))
                        redraw(act)
                        return
                    close_pin_menu()
                    if act == "copy":
                        _copy_image_clipboard(orig)
                    elif act == "save":
                        _save_image_file(orig)
                    elif act == "ocr":
                        def _run_ocr():
                            try:
                                r = ocr_image(_img_bytes(orig))
                                txt, err = r.get("text") or "", ""
                            except Exception as exc:
                                txt, err = "", str(exc)
                            _open_result_panel(
                                txt, err,
                                (root.winfo_rootx(), root.winfo_rooty(),
                                 root.winfo_width(), root.winfo_height()))
                        threading.Thread(target=_run_ocr, name="vigil-pin-ocr", daemon=True).start()
                    elif act == "ask_ai":
                        threading.Thread(
                            target=lambda: ask_ai_image(_img_bytes(orig), "钉图截图.png"),
                            name="vigil-pin-ask-ai", daemon=True,
                        ).start()
                    elif act == "close":
                        root.destroy()

                mlbl.bind("<Motion>", on_m_motion)
                mlbl.bind("<Leave>", on_m_leave)
                mlbl.bind("<ButtonRelease-1>", on_m_click)
                menu_win.bind("<Escape>", lambda _ev: close_pin_menu())
                menu_win.bind("<FocusOut>", lambda _ev: menu_win.after(10, close_pin_menu))
                try:
                    menu_win.lift()
                    menu_win.focus_force()
                except Exception as _exc:
                    log.debug("忽略非致命异常（%s）", _exc)

            lbl.bind("<Button-1>", lambda e: (close_pin_menu(), start(e)))
            lbl.bind("<Motion>", on_motion)
            lbl.bind("<B1-Motion>", on_drag)
            lbl.bind("<ButtonRelease-1>", end_drag)
            lbl.bind("<Double-Button-1>", lambda e: (close_pin_menu(), root.destroy()))
            lbl.bind("<Button-3>", open_pin_menu)
            root.bind("<Escape>", lambda e: root.destroy())
            for wdg in (lbl, root):   # 指针在图上还是边框上都能滚轮缩放
                wdg.bind("<MouseWheel>", on_wheel)
                wdg.bind("<Button-4>", on_wheel)
                wdg.bind("<Button-5>", on_wheel)

            from .snip_loop import OverlayLoop
            loop = OverlayLoop()

            def mapped(event):
                if event.widget is root:
                    loop.shown = True
                    ready.set()

            def destroyed(event):
                if event.widget is root:
                    pin["stop"].set()

            root.bind("<Map>", mapped)
            root.bind("<Destroy>", destroyed)

            def _ready():
                # 无边框窗不进任务栏，也常抢不到焦点——显式置顶抢焦，Esc 才有靶子
                if state.get("box") is None:
                    ww = max(1, root.winfo_width())
                    state["box"] = (root.winfo_x(), root.winfo_y(),
                                    ww, root.winfo_height())
                    state["scale"] = ww / max(1, orig.width)
                root.lift()
                root.focus_force()
                lbl.focus_set()
            root.after(50, _ready)
            loop.run(root, pin["stop"], idle_sec=0.016, wake_on_input=True)
            if not loop.shown:
                pin["error"] = "窗口未能显示"
        finally:
            _destroy_snip_root(root, log)
            lbl = ph = None

    def run_pin():
        import gc
        try:
            _open()
        except Exception as exc:
            pin["error"] = str(exc) or type(exc).__name__
            log.exception("钉图窗口异常")
        finally:
            # _open 的栈帧先退出，让本线程的 GC 看得到 Tk 控件环。
            gc.collect()
            with _pin_lock:
                _pin_windows.remove(pin)
            pin["done"].set()
            ready.set()

    worker = threading.Thread(target=run_pin, name="vigil-pin", daemon=True)
    with _pin_lock:
        _pin_windows.append(pin)
        try:
            worker.start()
        except RuntimeError as exc:
            _pin_windows.remove(pin)
            raise OcrError(f"钉图线程启动失败：{exc}", 500) from exc
    if not ready.wait(5):
        pin["stop"].set()
        raise OcrError("钉图窗口启动超时，请重试", 500)
    if pin.get("error"):
        raise OcrError(f"钉图窗口启动失败：{pin['error']}", 500)
    return {"ok": True, "w": img.size[0], "h": img.size[1], "clipboard": copied}


def close_all_pins() -> dict:
    wv_closed = 0
    if _pin_closer is not None:
        try:
            wv_closed = int(_pin_closer() or 0)
        except Exception:
            log.exception("关闭 WebView2 钉图窗失败")
    with _pin_lock:
        wins = list(_pin_windows)
    for pin in wins:
        pin["stop"].set()
    deadline = time.monotonic() + 1.5
    for pin in wins:
        pin["done"].wait(max(0, deadline - time.monotonic()))
    remaining = sum(not pin["done"].is_set() for pin in wins)
    if remaining:
        log.warning("仍有 %d 张钉图正在等待关闭", remaining)
    return {"ok": not remaining, "closed": wv_closed + len(wins) - remaining, "remaining": remaining}


# ============================ 微信式自由截图 ============================

# 全屏遮罩不做硬互斥，而是「最新一次呼出为准」：上一张收到 stop 后自行收尾，
# 新遮罩照常打开。硬锁的代价是旧会话一旦卡在 Win32/Tk 调用里就永远占着锁，
# 用户看到的是「热键没反应、日志一直说框选进行中」（2026-10-27 真实反馈）。
_snip_state_lock = threading.Lock()
_snip_seq = 0
_snip_current = None          # 当前框选会话：{gen, stop, done}
SNIP_PREEMPT_WAIT_SEC = 0.35  # 新呼出时给旧遮罩的收尾时间（超时也继续开新的）


def _clear_tk_python_refs(root, logger=None) -> None:
    """根窗 Tcl 已拆后，在**创建 Tk 的线程**清整棵控件树的 Python 引用。

    只 `children.clear()` 会丢掉子控件的 `_tclCommands`/绑定（Codex 注入
    Canvas.destroy 失败后实测残留）；必须先递归删 Tcl 命令再断引用。
    只在根窗确认已销毁后调用——窗口还活着时清 `_default_root` 会让默认父
    指向「以为死了其实还在」的窗。
    """
    lg = logger if logger is not None else log

    def clean_node(node):
        kids = getattr(node, "children", None)
        if kids:
            for child in list(kids.values()):
                clean_node(child)
            kids.clear()
        cmds = getattr(node, "_tclCommands", None)
        if cmds:
            for name in list(cmds):
                try:
                    node.tk.deletecommand(name)
                except Exception:
                    # 不许 pass：清理失败要留痕（AGENTS 禁止静默吞异常）
                    lg.debug("删除 Tcl 命令 %s 失败", name, exc_info=True)
            node._tclCommands = None

    try:
        clean_node(root)
    except Exception:
        lg.debug("清控件树 Tcl 命令失败", exc_info=True)
    try:
        import tkinter as _tk
        if getattr(_tk, "_default_root", None) is root:
            _tk._default_root = None
    except Exception:
        lg.debug("清 _default_root 失败", exc_info=True)


def _destroy_snip_root(root, logger=None) -> None:
    """销毁遮罩 Tk root。可重复调用，**绝不调用 quit()**。

    被新呼出顶替的会话若在收尾链里中途抛错，mainloop 会永远空转烧 CPU
    （2026-12 真实反馈：vigil-snip-N 卡在 Tcl_DoOneEvent，进程约 10% CPU）。

    **为什么没有 quit() 兜底**：`_tkinter` 的退出旗标是进程级的——一个线程
    quit 会把钉图/长截图等其它 Tk 线程的 mainloop 也提前停掉（Codex 双线程
    实测复现）。二次 destroy 的 TclError 是 finish 已拆过的预期路径，只记
    debug；窗口仍活着时按根路径 `"."` 拆当前解释器，**确认拆成功后**再清
    Python 引用。
    """
    lg = logger if logger is not None else log
    try:
        root.destroy()
        return
    except Exception as exc:
        destroy_err = exc          # Python 3 会在 except 结束后删掉 exc 名字
    try:
        alive = bool(root.winfo_exists())
    except Exception:
        # Tcl 命令已拆掉：finish 已销毁、finally 再拆，属预期重复收尾
        lg.debug("遮罩已销毁，跳过重复 destroy（%s）", destroy_err)
        return
    if not alive:
        lg.debug("遮罩已销毁，跳过重复 destroy（%s）", destroy_err)
        return
    # 窗口仍活着但 destroy 抛错：绝不能 quit（进程级旗标误停其它 Tk 线程）。
    # 根窗的 Tcl 路径恒为 "."（winfo_name() 返回的是 "tk"，按它 destroy 拆不掉根）。
    lg.warning("遮罩 destroy 失败且窗口仍存活: %s", destroy_err)
    try:
        root.tk.call("destroy", ".")
    except Exception:
        lg.debug("按路径 destroy 根窗也失败，保留 Python 引用（窗口仍活着）",
                 exc_info=True)
        return
    _clear_tk_python_refs(root, lg)


_SNIP_BORDER = "#10b981"
# 参考主流截图工具：白/灰/红/黄/绿/蓝/黑/粉，白与黑在浅色/深色内容上都能用
_SNIP_COLORS = ["#ffffff", "#9aa0a6", "#e5484d", "#f5b609",
                "#22c55e", "#3b82f6", "#1f2328", "#f472b6"]
_SNIP_DEFAULT_COLOR = "#e5484d"
_SNIP_TEXT_SIZES = [("小", 14), ("中", 18), ("大", 26)]
_SNIP_TEXT_SIZE = 18
# 线宽档位（矩形/椭圆/箭头/画笔/测距）与马赛克笔刷档位
_SNIP_WIDTH_SIZES = [("2", 2), ("3", 3), ("4", 4), ("6", 6)]
_SNIP_BRUSH_SIZES = [("16", 16), ("28", 28), ("40", 40)]
_TYPE_STROKE = {"rect": 3, "ellipse": 3, "arrow": 4, "pen": 3, "measure": 2}
_SNIP_FONT = "Microsoft YaHei UI"


def _rgb_parts(rgb) -> tuple:
    """取色结果归一成 0~255 的 (r, g, b)。

    ImageGrab 正常给 RGB 元组，但灰度图会返回单个整数；越界/坏值也不能让
    取色中断（宁可回到黑色，也不要抛异常把遮罩的事件回调打成引用环）。
    """
    if isinstance(rgb, (int, float)):
        v = max(0, min(255, int(rgb)))
        return v, v, v
    try:
        parts = list(rgb)[:3]
        if len(parts) < 3:
            raise ValueError("rgb")
        return tuple(max(0, min(255, int(v))) for v in parts)
    except (TypeError, ValueError):
        return 0, 0, 0


def pixel_hex(rgb) -> str:
    r, g, b = _rgb_parts(rgb)
    return f"#{r:02X}{g:02X}{b:02X}"


def pixel_css(rgb) -> str:
    r, g, b = _rgb_parts(rgb)
    return f"rgb({r}, {g}, {b})"


MOSAIC_BLOCK = 10          # 马赛克像素块边长（预览与导出同口径）

_SNIP_TOOLS = [("矩形", "rect"), ("椭圆", "ellipse"), ("箭头", "arrow"),
               ("画笔", "pen"), ("高亮（区域外压暗）", "highlight"),
               ("测距", "measure"), ("序号", "number"),
               ("马赛克", "mosaic"), ("矩形遮挡", "redact"), ("文字", "text"),
               ("取色", "color")]
_SNIP_ACTIONS = [("撤销", "undo"), ("钉住", "pin"), ("识字", "ocr"), ("问 AI", "ask_ai"),
                 ("长截图", "scroll"), ("敏感信息检测", "sensitive"), ("原位翻译 / 切换原文", "translate"),
                 ("保存", "save"), ("关闭", "close"), ("确认", "done")]

_HANDLE_CURSORS = ["top_left_corner", "top_side", "top_right_corner", "right_side",
                   "bottom_right_corner", "bottom_side", "bottom_left_corner", "left_side"]

_SNIP_LABELS = {act: label for label, act in _SNIP_TOOLS + _SNIP_ACTIONS}

# ---------- 识别结果窗：日迹设计令牌（对齐 frontend/src/styles/base.css） ----------
# 面板悬浮在压暗截图上，取 [data-theme="dark"] 令牌；改色两处一起改
# （契约测试锁定，见 tests/test_ocr_tools.py::OcrPanelDesignTokenTest）。
_PN_CARD = "#181818"           # --card
_PN_BORDER = "#30353e"         # --border
_PN_TEXT = "#eff1f5"           # --text
_PN_TEXT2 = "#bac1cd"          # --text2
_PN_TEXT3 = "#929aa8"          # --text3
_PN_PRIMARY = "#3b82f6"        # --primary
_PN_PRIMARY_HOVER = "#60a5fa"  # --primary-hover
_PN_HOVER = "#292e36"          # --hover
_PN_RADIUS = 12                # 卡片圆角（screenshot.css .card 12px）
_PN_KEY = "#010203"            # -transparentcolor 角料透传色，别与面板配色撞车


def _rrect(cv, x0, y0, x1, y1, r, **kw):
    """画布圆角矩形（smooth 八点近似，与工具条背景同一手法）。"""
    return cv.create_polygon(
        x0 + r, y0, x1 - r, y0, x1, y0 + r, x1, y1 - r,
        x1 - r, y1, x0 + r, y1, x0, y1 - r, x0, y0 + r,
        smooth=True, **kw)


def _snip_icon(cv, act, cx, cy, c):
    """在 (cx, cy) 画 18×18 线性图标（微信式），返回画布元素 id 列表。

    用画布原语手绘而非图标字体：不依赖 Segoe 图标字体是否装齐，
    且颜色随选中态即时切换。"""
    ids = []
    add = ids.append
    if act == "rect":
        add(cv.create_rectangle(cx - 8, cy - 6, cx + 8, cy + 6, outline=c, width=2))
    elif act == "ellipse":
        add(cv.create_oval(cx - 8, cy - 6, cx + 8, cy + 6, outline=c, width=2))
    elif act == "arrow":
        add(cv.create_line(cx - 8, cy + 7, cx + 5, cy - 5, fill=c, width=2))
        add(cv.create_polygon(cx + 8, cy - 8, cx, cy - 5, cx + 5, cy,
                              fill=c, outline=""))
    elif act == "pen":
        add(cv.create_line(cx - 8, cy + 8, cx + 3, cy - 3, fill=c, width=2))
        add(cv.create_polygon(cx + 8, cy - 8, cx + 1, cy - 5, cx + 5, cy - 1,
                              fill=c, outline=""))
    elif act == "mosaic":
        for gy in (-1, 0, 1):
            for gx in (-1, 0, 1):
                add(cv.create_rectangle(cx + gx * 5 - 2, cy + gy * 5 - 2,
                                        cx + gx * 5 + 2, cy + gy * 5 + 2,
                                        fill=c, outline=""))
    elif act == "text":
        add(cv.create_line(cx - 6, cy - 7, cx + 6, cy - 7, fill=c, width=2))
        add(cv.create_line(cx, cy - 7, cx, cy + 7, fill=c, width=2))
    elif act == "undo":
        add(cv.create_arc(cx - 7, cy - 6, cx + 7, cy + 8, style="arc",
                          outline=c, width=2, start=90, extent=250))
        add(cv.create_polygon(cx - 8, cy - 4, cx - 1, cy - 7, cx - 3, cy,
                              fill=c, outline=""))
    elif act == "pin":
        add(cv.create_oval(cx - 4, cy - 8, cx + 4, cy, fill=c, outline=""))
        add(cv.create_line(cx, cy, cx, cy + 4, fill=c, width=2))
        add(cv.create_line(cx - 5, cy + 7, cx + 5, cy + 7, fill=c, width=2))
    elif act == "ocr":
        # 四角取景框 + 文字 T：扫描识字
        for sx, sy, dx, dy in ((-8, -8, 1, 1), (8, -8, -1, 1),
                               (-8, 8, 1, -1), (8, 8, -1, -1)):
            add(cv.create_line(cx + sx, cy + sy, cx + sx + 4 * dx, cy + sy,
                               fill=c, width=2))
            add(cv.create_line(cx + sx, cy + sy, cx + sx, cy + sy + 4 * dy,
                               fill=c, width=2))
        add(cv.create_line(cx - 3, cy - 2, cx + 3, cy - 2, fill=c, width=2))
        add(cv.create_line(cx, cy - 2, cx, cy + 6, fill=c, width=2))
    elif act == "save":
        add(cv.create_line(cx, cy - 8, cx, cy + 1, fill=c, width=2))
        add(cv.create_polygon(cx, cy + 4, cx - 4, cy, cx + 4, cy,
                              fill=c, outline=""))
        add(cv.create_line(cx - 8, cy + 2, cx - 8, cy + 8, cx + 8, cy + 8,
                           cx + 8, cy + 2, fill=c, width=2))
    elif act == "done":
        add(cv.create_line(cx - 7, cy, cx - 2, cy + 6, cx + 8, cy - 6,
                           fill=c, width=2))
    elif act == "close":
        add(cv.create_line(cx - 6, cy - 6, cx + 6, cy + 6, fill=c, width=2))
        add(cv.create_line(cx + 6, cy - 6, cx - 6, cy + 6, fill=c, width=2))
    return ids


# ---------- 识别结果窗：antd 小窗（desktop.py 注入）优先，Tk 兜底 ----------

_panel_opener = None   # desktop GUI 启动时注入 webview 打开器；None = 走 Tk 兜底
_translator = None     # desktop GUI 注入 AI 翻译；None = 翻译不可用（按钮隐藏）
_segment_translator = None
_ocr_formatter = None


def set_ocr_formatter(fn):
    """注入桌面端可选的 OCR 文本整理函数。"""
    global _ocr_formatter
    _ocr_formatter = fn


_translate_engine_label = None


def set_segment_translator(fn, *, label_fn=None):
    """注入截图分段翻译，复用桌面端配置。"""
    global _segment_translator, _translate_engine_label
    _segment_translator = fn
    _translate_engine_label = label_fn


_ai_asker = None


def set_ai_asker(fn):
    """注入「截图 / 钉图一键问 AI」回调（桌面端注册，签名 fn(png_bytes, name)）。"""
    global _ai_asker
    _ai_asker = fn


def ask_ai_image(png: bytes, name: str = "截图.png") -> bool:
    """将截图字节交给主窗 AI 助手（桌面端拉起主窗并附带截图；未注册时安全返回 False）。"""
    fn = _ai_asker
    if not fn or not png:
        return False
    try:
        fn(png, name)
        return True
    except Exception:
        log.exception("截图一键问 AI 失败")
        return False


def set_panel_opener(fn):
    """注入识别结果窗打开器（桌面端用，见 desktop_ocr_panel.open_ocr_panel）。

    签名 fn(text, err, geom) -> 句柄（有 close()）或 None（打开失败）。
    geom 包含 x/y/w/h/parent 和识别时的 image 字节；x/y 已折算屏幕坐标。
    浏览器/CLI 模式不注入，识字面板自动走 Tk 兜底。"""
    global _panel_opener
    _panel_opener = fn


_ocr_note_saver = None
_ocr_inbox_saver = None


def set_ocr_note_saver(fn, *, inbox=None):
    """注入截图笔记保存器，结果窗与 Tk 兜底共用。"""
    global _ocr_note_saver, _ocr_inbox_saver
    _ocr_note_saver = fn
    _ocr_inbox_saver = inbox


def save_result_note(image, text):
    if _ocr_note_saver is None:
        raise RuntimeError("笔记保存功能不可用，请在桌面端使用")
    return _ocr_note_saver(image, text)


def save_result_inbox(image, text):
    if _ocr_inbox_saver is None:
        raise RuntimeError("收件箱保存功能不可用，请在桌面端使用")
    return _ocr_inbox_saver(image, text)


def set_translator(fn):
    """注入 AI 翻译函数 fn(text) -> (译文|None, 错误|None)（desktop 用，
    实现是 vigil/translate.translate_text）。不注入时识字面板不显示翻译入口。"""
    global _translator
    _translator = fn


def run_translate(text):
    """识字结果的翻译入口（唯一）：antd 小窗与 Tk 兜底共用。失败永远带文案。"""
    if _translator is None:
        return None, "翻译需要桌面端的 AI 连接（设置 → 报告与 AI → 翻译 AI）"
    try:
        return _translator(text)
    except Exception as e:
        log.exception("翻译调用失败")
        return None, f"翻译失败：{e}"


def _open_result_panel(text, err, geom):
    """识别结果窗唯一入口：优先 antd 小窗，失败/缺席回 Tk。返回句柄或 None。"""
    opener = _panel_opener
    if opener is not None:
        try:
            handle = opener(text, err, geom)
            if handle is not None:
                log.info("识别结果窗：antd 小窗已创建")
                return handle
        except Exception:
            log.exception("antd 识别结果窗打开失败")
    if "parent" in geom and geom["parent"] is None:
        # 遮罩已退出，OCR 线程不能借用其它线程的 Tk 默认根。
        return None
    try:
        handle = _show_result_panel_tk(text, err, geom)
        log.info("识别结果窗：Tk 兜底面板已创建")
        return handle
    except Exception:
        log.exception("识别结果窗显示失败")
    return None


def _show_result_panel_tk(text, err, geom):
    """识别结果窗 Tk 兜底（pywebview 小窗不可用时）。

    面板悬浮在压暗截图上，取 [data-theme="dark"] 令牌（_PN_*，与 base.css
    契约测试锁定）；主操作「复制全部」primary 实心、轻操作「关闭」text 幽灵
    按钮（AGENTS.md 按钮语义）。圆角用 -transparentcolor 把圆角外的角料透出
    去（Win10/11 都成立），不支持时退化为同配色的方角卡片。"""
    import tkinter as tk

    w, h = int(geom.get("w") or 480), int(geom.get("h") or 320)
    x, y = int(geom.get("x") or 0), int(geom.get("y") or 0)
    win = tk.Toplevel(geom.get("parent"))
    win.overrideredirect(True)
    win.attributes("-topmost", True)
    # x/y 由调用方折算成屏幕坐标（已含虚拟屏原点 vx,vy 偏移——多显示器下
    # 副屏在主屏左/上时虚拟原点为负，漏加偏移结果窗就被甩到另一块屏）
    win.geometry(f"{w}x{h}+{x}+{y}")

    shaped = True
    try:
        win.attributes("-transparentcolor", _PN_KEY)
    except Exception:
        shaped = False
    win.configure(bg=_PN_KEY if shaped else _PN_CARD)
    card = tk.Canvas(win, bg=_PN_KEY if shaped else _PN_CARD,
                     highlightthickness=0, bd=0)
    card.pack(fill="both", expand=True)
    _rrect(card, 1, 1, w - 2, h - 2, _PN_RADIUS,
           fill=_PN_CARD, outline=_PN_BORDER, width=1)

    # 子部件内缩 6px（≥ 半径的 0.29 倍）即可完全落在圆角内，不撑方角
    pane = tk.Frame(win, bg=_PN_CARD)
    pane.place(x=6, y=6, width=w - 12, height=h - 12)
    pane.pack_propagate(False)

    head = tk.Frame(pane, bg=_PN_CARD, height=46)
    head.pack(fill="x")
    head.pack_propagate(False)
    # 彩色圆角小图标块（全站签名元素）：品牌蓝底 + 识字取景框图标
    icv = tk.Canvas(head, width=24, height=24, bg=_PN_CARD,
                    highlightthickness=0, bd=0)
    icv.pack(side="left", padx=(14, 8), pady=11)
    _rrect(icv, 2, 2, 22, 22, 6, fill=_PN_PRIMARY, outline="")
    _snip_icon(icv, "ocr", 12, 12, "#ffffff")
    tk.Label(head, text="识别文字", bg=_PN_CARD, fg=_PN_TEXT,
             font=(_SNIP_FONT, 10, "bold")).pack(side="left")
    tk.Frame(head, bg=_PN_CARD).pack(side="left", expand=True)

    def mk(label, cmd, primary=False):
        idle = _PN_PRIMARY if primary else _PN_CARD
        hover = _PN_PRIMARY_HOVER if primary else _PN_HOVER
        b = tk.Button(head, text=label, command=cmd, relief="flat",
                      cursor="hand2", font=(_SNIP_FONT, 10),
                      bg=idle,
                      fg="#ffffff" if primary else _PN_TEXT2,
                      activebackground=hover,
                      activeforeground="#ffffff" if primary else _PN_TEXT,
                      bd=0, highlightthickness=0, padx=12, pady=3)
        b.bind("<Enter>", lambda _e, b=b, c=hover: b.configure(bg=c))
        b.bind("<Leave>", lambda _e, b=b, c=idle: b.configure(bg=c))
        b.pack(side="right", padx=(0, 12), pady=10)
        return b

    def copy_text():
        _copy_text_clipboard(txt.get("1.0", "end").strip())

    def do_translate():
        src = txt.get("1.0", "end").strip()
        if not src:
            return
        b_translate.configure(state="disabled", text="翻译中…")
        status.configure(text="翻译中…")

        reply = Future()

        def work():
            reply.set_result(run_translate(src))

        def poll():
            if not win.winfo_exists():
                return
            if not reply.done():
                win.master.after(50, poll)
                return
            out, err = reply.result()
            b_translate.configure(state="normal", text="翻译")
            if err:
                status.configure(text=err)
                return
            txt.insert("end", "\n\n——— 译文 ——\n" + out)
            status.configure(text="译文已追加在末尾 · Ctrl+A 全选可整体复制")

        threading.Thread(target=work, name="vigil-ocr-trans",
                         daemon=True).start()
        win.master.after(50, poll)

    mk("复制全部", copy_text, primary=True)      # 主操作：primary 最右
    mk("关闭", win.destroy)                      # 轻操作：text 幽灵按钮
    b_translate = (mk("翻译", do_translate)      # 没注入翻译器就不占位置
                   if _translator is not None else None)

    tk.Frame(pane, bg=_PN_BORDER, height=1).pack(fill="x")   # 头/身分隔线

    mid = tk.Frame(pane, bg=_PN_CARD)
    mid.pack(fill="both", expand=True)
    txt = tk.Text(mid, wrap="word", font=(_SNIP_FONT, 10),
                  bg=_PN_CARD, fg=_PN_TEXT, relief="flat", bd=0,
                  highlightthickness=0, insertbackground=_PN_TEXT,
                  selectbackground=_PN_PRIMARY,
                  selectforeground="#ffffff",
                  spacing1=3, spacing3=3, padx=14, pady=10)
    sb = tk.Scrollbar(mid, command=txt.yview, relief="flat", bd=0,
                      highlightthickness=0, width=10,
                      bg=_PN_TEXT3, troughcolor=_PN_BORDER,
                      activebackground=_PN_TEXT2)
    txt.configure(yscrollcommand=sb.set)
    txt.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y", padx=(2, 8), pady=8)

    tk.Frame(pane, bg=_PN_BORDER, height=1).pack(fill="x")   # 身/脚分隔线
    foot = tk.Frame(pane, bg=_PN_CARD, height=28)
    foot.pack(fill="x")
    foot.pack_propagate(False)
    tk.Label(foot, text="Ctrl+A 全选 · Ctrl+C 复制所选", bg=_PN_CARD,
             fg=_PN_TEXT3, font=(_SNIP_FONT, 9)).pack(side="left", padx=14)
    status = tk.Label(foot, text="", bg=_PN_CARD,
                      fg=_PN_TEXT3, font=(_SNIP_FONT, 9))
    status.pack(side="right", padx=14)

    if geom.get("image"):
        def save_capture(saver, label):
            value = txt.get("1.0", "end-1c")
            if not text and value == (f"[识别失败] {err}" if err else "未识别到文字"):
                value = ""
            try:
                saver(geom["image"], value)
                status.configure(text=f"已存入{label}")
            except Exception as exc:
                log.exception("识字结果保存失败：%s", label)
                status.configure(text=f"保存失败：{exc}")
        for available, saver, label in ((_ocr_note_saver, save_result_note, "笔记"),
                                        (_ocr_inbox_saver, save_result_inbox, "收件箱")):
            if available is not None:
                tk.Button(foot, text=f"存{label}", command=lambda fn=saver, title=label: save_capture(fn, title),
                          relief="flat", bg=_PN_CARD, fg=_PN_PRIMARY, cursor="hand2").pack(side="right")
    if text and err:
        status.configure(text=err)

    content = text if text else (f"[识别失败] {err}" if err else "未识别到文字")
    txt.insert("1.0", content)
    if not text:   # 失败/空态走次级文字色，语义同前端 placeholder
        txt.tag_add("dim", "1.0", "end")
        txt.tag_config("dim", foreground=_PN_TEXT3)
    txt.focus_force()
    # 与桌面结果窗共用 close 接口，成功展示时不触发剪贴板降级。
    from types import SimpleNamespace
    return SimpleNamespace(close=lambda: win.destroy() if win.winfo_exists() else None)


def _ensure_dpi_aware():
    """tk 坐标必须与 ImageGrab 的物理像素对齐，先抢 DPI 感知（已设置则静默跳过）。"""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception as e:
            log.debug("SetProcessDpiAwareness(2) 失败（回落旧 API）：%s", e)
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception as e2:
                log.debug("SetProcessDPIAware 也失败（保持默认 DPI 行为）：%s", e2)
    except Exception as e:
        log.debug("DPI 感知设置整体失败（保持默认行为）：%s", e)


def _virtual_origin():
    try:
        import ctypes
        u = ctypes.windll.user32
        return u.GetSystemMetrics(76), u.GetSystemMetrics(77)   # SM_X/YVIRTUALSCREEN
    except Exception:
        return 0, 0


def _arrow_rgba(x0, y0, x1, y1, color: str, stroke: int = ARROW_STROKE,
                scale: int = 3):
    """箭头栅格化（超采样抗锯齿）→ (RGBA 图像, 左上角 x, y)。

    Tk 画布没有抗锯齿，直接画多边形在斜线上全是硬台阶；画布预览与成图导出
    都走这里，形状与边缘才能一致。图只覆盖箭头包围盒（含 2px 余量）。
    """
    from PIL import Image, ImageDraw
    pts = arrow_polygon(x0, y0, x1, y1, stroke=stroke)
    if not pts:
        return None, 0, 0
    pad = stroke + 2
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    left = int(math.floor(min(xs))) - pad
    top = int(math.floor(min(ys))) - pad
    w = int(math.ceil(max(xs))) + pad - left
    h = int(math.ceil(max(ys))) + pad - top
    # 超大箭头降倍率：拖动预览别为几百万像素做无效功（常见箭头远低于阈值）
    if w * h > 1_200_000:
        scale = 1
    elif w * h > 400_000:
        scale = min(scale, 2)
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    ImageDraw.Draw(layer).polygon(
        [((px - left) * scale, (py - top) * scale) for px, py in pts], fill=color)
    if scale == 1:   # 大图已降级到 1×：同尺寸再过一遍 LANCZOS 是白烧 CPU
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _ellipse_rgba(x0, y0, x1, y1, color: str, width: int = 3, scale: int = 3):
    """椭圆描边栅格化（超采样抗锯齿）→ (RGBA 图像, 左上角 x, y)。

    与箭头同一套思路：Tk 画布不做抗锯齿，圆形/椭圆的弧线全是硬台阶。
    只覆盖椭圆包围盒（含线宽余量）；太小/退化的框返回空。
    """
    from PIL import Image, ImageDraw
    # 拖动方向任意：PIL 的 ellipse 要求 x1>=x0、y1>=y0（从右往左拖会 ValueError）
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None, 0, 0
    pad = width + 1
    left = int(math.floor(x0)) - pad
    top = int(math.floor(y0)) - pad
    w = int(math.ceil(x1)) + pad - left
    h = int(math.ceil(y1)) + pad - top
    if w < 2 or h < 2:
        return None, 0, 0
    if w * h > 1_200_000:
        scale = 1
    elif w * h > 400_000:
        scale = min(scale, 2)
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    ImageDraw.Draw(layer).ellipse(
        [(x0 - left) * scale, (y0 - top) * scale,
         (x1 - left) * scale, (y1 - top) * scale],
        outline=color, width=max(1, width * scale))
    if scale == 1:   # 大图已降级到 1×：同尺寸再过一遍 LANCZOS 是白烧 CPU
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _rect_rgba(x0, y0, x1, y1, color: str, width: int = 3, scale: int = 3):
    """矩形描边栅格化（超采样抗锯齿）→ (RGBA 图像, 左上角 x, y)。"""
    from PIL import Image, ImageDraw
    # 拖动方向任意：PIL 的 rectangle/ellipse 要求 x1>=x0、y1>=y0，
    # 从右往左/从下往上拖时这里必须自己归一（2026-10 真实报错）
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    if x1 - x0 < 1 or y1 - y0 < 1:
        return None, 0, 0
    pad = width + 1
    left = int(math.floor(x0)) - pad
    top = int(math.floor(y0)) - pad
    w = int(math.ceil(x1)) + pad - left
    h = int(math.ceil(y1)) + pad - top
    if w * h > 1_200_000:
        scale = 1
    elif w * h > 400_000:
        scale = min(scale, 2)
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    ImageDraw.Draw(layer).rectangle(
        [(x0 - left) * scale, (y0 - top) * scale,
         (x1 - left) * scale, (y1 - top) * scale],
        outline=color, width=max(1, width * scale))
    if scale == 1:   # 大图已降级到 1×：同尺寸再过一遍 LANCZOS 是白烧 CPU
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _path_rgba(points, color: str, width: int = 3, scale: int = 3):
    """自由笔迹栅格化（超采样抗锯齿）→ (RGBA 图像, 左上角 x, y)。

    与导出同一套画法（round join + 圆头）；单点退化成圆点。
    拖动预览按「小段」调用，笔迹再长也不会每帧重画整条。
    """
    from PIL import Image, ImageDraw
    if not points:
        return None, 0, 0
    pad = width + 1
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    left = int(math.floor(min(xs))) - pad
    top = int(math.floor(min(ys))) - pad
    w = int(math.ceil(max(xs))) + pad - left
    h = int(math.ceil(max(ys))) + pad - top
    if w < 2 or h < 2:
        return None, 0, 0
    if w * h > 1_200_000:
        scale = 1
    elif w * h > 400_000:
        scale = min(scale, 2)
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    pts = [((x - left) * scale, (y - top) * scale) for x, y in points]
    r = max(1.0, width * scale / 2.0)
    if len(pts) == 1:
        px, py = pts[0]
        d.ellipse([px - r, py - r, px + r, py + r], fill=color)
    else:
        d.line(pts, fill=color, width=max(1, width * scale), joint="curve")
        # 圆头：分段预览时相邻两段叠起来才不会有接缝
        for px, py in (pts[0], pts[-1]):
            d.ellipse([px - r, py - r, px + r, py + r], fill=color)
    if scale == 1:   # 大图已降级到 1×：同尺寸再过一遍 LANCZOS 是白烧 CPU
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _annot_font(size: int, bold: bool = False):
    """标注用字体（与工具条同一套 fallback：msyh 系 → PIL 默认）。"""
    from PIL import ImageFont
    names = ("msyhbd.ttc", "msyh.ttc") if bold else ("msyh.ttc", "msyhbd.ttc")
    for name in names:
        try:
            return ImageFont.truetype(name, max(8, int(size)))
        except Exception:
            continue
    return ImageFont.load_default()


SPOTLIGHT_ALPHA = 118      # 聚光灯遮罩浓度（0~255）：亮区外压一层半透明黑


def _spotlight_shade(w, h, spots, sx, sy):
    """聚光灯遮罩：整块黑 + 若干透明矩形（坐标相对 sx,sy）。"""
    from PIL import Image, ImageDraw
    w, h = max(1, int(w)), max(1, int(h))
    alpha = Image.new("L", (w, h), SPOTLIGHT_ALPHA)
    d = ImageDraw.Draw(alpha)
    for a in spots:
        x0 = max(0, min(w, int(round(a["x0"] - sx))))
        x1 = max(0, min(w, int(round(a["x1"] - sx))))
        y0 = max(0, min(h, int(round(a["y0"] - sy))))
        y1 = max(0, min(h, int(round(a["y1"] - sy))))
        if x1 > x0 and y1 > y0:
            d.rectangle([x0, y0, x1, y1], fill=0)
    shade = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    shade.putalpha(alpha)
    return shade


def _measure_rgba(x0, y0, x1, y1, color: str, width: int = 2,
                  scale: int = 3, downscale: bool = True):
    """测距标注（线 + 两端刻线 + 「N px」）：超采样抗锯齿。"""
    from PIL import Image, ImageDraw
    lay = measure_layout(x0, y0, x1, y1)
    if lay is None:
        return None, 0, 0
    label = f"{int(round(lay['length']))} px"
    font = _annot_font(12 * scale)
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    tb = probe.textbbox((0, 0), label, font=font)
    tw, th = max(1, tb[2] - tb[0]), max(1, tb[3] - tb[1])
    tx, ty = lay["text"]
    pad = max(3, width + 1)
    xs = [x0, x1, tx - tw / (2.0 * scale), tx + tw / (2.0 * scale)]
    ys = [y0, y1, ty - th / float(scale), ty]
    for (ax, ay), (bx, by) in lay["ticks"]:
        xs += [ax, bx]
        ys += [ay, by]
    left = int(math.floor(min(xs))) - pad
    top = int(math.floor(min(ys))) - pad
    w = int(math.ceil(max(xs))) + pad - left
    h = int(math.ceil(max(ys))) + pad - top
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    def pt(x, y):
        return ((x - left) * scale, (y - top) * scale)

    line_w = max(1, int(round(width * scale)))
    d.line([pt(x0, y0), pt(x1, y1)], fill=color, width=line_w)
    for (ax, ay), (bx, by) in lay["ticks"]:
        d.line([pt(ax, ay), pt(bx, by)], fill=color, width=line_w)
    d.text(pt(tx, ty), label, font=font, fill=color, anchor="mb")
    if not downscale:
        return layer, left, top
    if scale == 1:
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _number_rgba(x, y, number, color: str = "#1f2328", scale: int = 3,
                 downscale: bool = True):
    """序号标记：实心圆 + 白色数字（超采样抗锯齿）。"""
    from PIL import Image, ImageDraw
    r = NUMBER_RADIUS
    pad = 2
    left = int(math.floor(x - r)) - pad
    top = int(math.floor(y - r)) - pad
    w = int(math.ceil(x + r)) + pad - left
    h = int(math.ceil(y + r)) + pad - top
    layer = Image.new("RGBA", (w * scale, h * scale), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    cx, cy = (x - left) * scale, (y - top) * scale
    rr = r * scale
    d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=color)
    d.text((cx, cy), str(number), font=_annot_font(12 * scale, bold=True),
           fill="#ffffff", anchor="mm")
    if not downscale:
        return layer, left, top
    return layer.resize((w, h), Image.LANCZOS), left, top


def _alpha_paste(dst, stamp, x, y):
    """把 RGBA 小图安全合成到 dst：越界（含负坐标）自动裁剪，不抛异常。"""
    x, y = int(round(x)), int(round(y))
    sx0, sy0 = max(0, -x), max(0, -y)
    sx1 = min(stamp.width, dst.width - x)
    sy1 = min(stamp.height, dst.height - y)
    if sx1 <= sx0 or sy1 <= sy0:
        return
    dst.alpha_composite(stamp.crop((sx0, sy0, sx1, sy1)), (x + sx0, y + sy0))


def _render_annotations(img, annots: list, ox: int, oy: int):
    """把画布上的标注烙进成图。annots 坐标为屏幕坐标，ox/oy 为裁剪原点。

    形状（矩形/椭圆/箭头/画笔）先画在 2~3 倍透明层再缩回：PIL 直接画也没有
    抗锯齿，斜线边缘全是硬台阶（2026-10 用户反馈箭头「没别人的好看」）。
    文字仍按 1 倍画（缩放会让字形发虚）；马赛克要取样原图，直接烙在底图上。
    """
    from PIL import Image, ImageDraw, ImageFont
    src = img.convert("RGB")
    out = src.copy()
    fonts = {}

    def text_font(size):
        size = max(8, int(size or TEXT_FONT_PX))
        f = fonts.get(size)
        if f is None:
            try:
                f = ImageFont.truetype("msyh.ttc", size)
            except Exception:
                f = ImageFont.load_default()
            fonts[size] = f
        return f

    for a in annots:
        if a["type"] != "mosaic":
            continue
        pts = [(x - ox, y - oy) for x, y in (a.get("pts") or [])]
        if not pts:
            continue
        w, h = out.size
        mask = Image.new("L", (w, h), 0)
        md = ImageDraw.Draw(mask)
        brush = max(2, int(a.get("size") or MOSAIC_BRUSH))
        r = brush / 2.0
        if len(pts) == 1:
            px, py = pts[0]
            md.ellipse([px - r, py - r, px + r, py + r], fill=255)
        else:
            md.line(pts, fill=255, width=brush, joint="curve")
            for px, py in (pts[0], pts[-1]):
                md.ellipse([px - r, py - r, px + r, py + r], fill=255)
        block = max(2, int(a.get("block") or MOSAIC_BLOCK))
        small = src.resize(
            (max(1, w // block), max(1, h // block)),
            Image.NEAREST)
        out.paste(small.resize((w, h), Image.NEAREST), (0, 0), mask)

    spots = [a for a in annots if a["type"] == "spotlight"]
    if spots:
        # 聚光灯：先把亮区外整体压暗，再画其它标注（标注保持明亮）
        out = Image.alpha_composite(
            out.convert("RGBA"),
            _spotlight_shade(out.width, out.height, spots, ox, oy)).convert("RGB")
    shapes = [a for a in annots
              if a["type"] in ("rect", "ellipse", "arrow", "pen",
                               "measure", "number")]
    bounds = shape_layer_bounds(shapes, out.size, ox, oy)
    if bounds:
        # 3 倍层在 2560×1440 上要 132MB——按画面大小降倍率；2 倍已足够平滑
        pixels = out.width * out.height
        ss = 1 if pixels > 8_000_000 else (2 if pixels > 1_500_000 else 3)
        left, top, right, bottom = bounds
        layer_size = (right - left, bottom - top)
        layer = Image.new("RGBA", (layer_size[0] * ss, layer_size[1] * ss), (0, 0, 0, 0))
        ox += left
        oy += top
        ld = ImageDraw.Draw(layer)
        for a in shapes:
            t, c = a["type"], a.get("color", "#e5484d")
            if t == "rect":
                ld.rectangle([(a["x0"] - ox) * ss, (a["y0"] - oy) * ss,
                              (a["x1"] - ox) * ss, (a["y1"] - oy) * ss],
                             outline=c, width=int(a.get("width") or 3) * ss)
            elif t == "ellipse":
                ld.ellipse([(a["x0"] - ox) * ss, (a["y0"] - oy) * ss,
                            (a["x1"] - ox) * ss, (a["y1"] - oy) * ss],
                           outline=c, width=int(a.get("width") or 3) * ss)
            elif t == "arrow":
                pts = arrow_polygon(a["x0"] - ox, a["y0"] - oy,
                                    a["x1"] - ox, a["y1"] - oy,
                                    stroke=int(a.get("width") or ARROW_STROKE))
                if pts:
                    ld.polygon([(px * ss, py * ss) for px, py in pts], fill=c)
            elif t == "pen":
                pts = [((x - ox) * ss, (y - oy) * ss) for x, y in a["pts"]]
                pen_w = int(a.get("width") or 3)
                if len(pts) > 1:
                    ld.line(pts, fill=c, width=pen_w * ss, joint="curve")
                    r = pen_w * ss / 2.0    # 圆头：与画布预览的分段笔迹同一画法
                    for px, py in (pts[0], pts[-1]):
                        ld.ellipse([px - r, py - r, px + r, py + r], fill=c)
            elif t == "measure":
                stamp, sx, sy = _measure_rgba(
                    a["x0"] - ox, a["y0"] - oy, a["x1"] - ox, a["y1"] - oy,
                    c, width=int(a.get("width") or 2),
                    scale=ss, downscale=False)
                if stamp is not None:
                    _alpha_paste(layer, stamp, sx * ss, sy * ss)
            elif t == "number":
                stamp, sx, sy = _number_rgba(
                    a["x"] - ox, a["y"] - oy, a.get("n", 1), c,
                    scale=ss, downscale=False)
                if stamp is not None:
                    _alpha_paste(layer, stamp, sx * ss, sy * ss)
        if ss != 1:
            layer = layer.resize(layer_size, Image.LANCZOS)
        region = out.crop(bounds).convert("RGBA")
        out.paste(Image.alpha_composite(region, layer).convert("RGB"), (left, top))
        ox -= left
        oy -= top

    d = ImageDraw.Draw(out)
    for a in annots:
        if a["type"] == "text":
            d.text((a["x"] - ox, a["y"] - oy), a.get("text", ""),
                   fill=a.get("color", "#e5484d"),
                   font=text_font(a.get("size")))
    # 不论标注顺序如何，实心遮挡必须最后绘制，避免后续标注暴露内容。
    for a in annots:
        if a["type"] == "redact":
            d.rectangle((a["x0"] - ox, a["y0"] - oy,
                         a["x1"] - ox - 1, a["y1"] - oy - 1),
                        fill=REDACTION_FILL, outline=REDACTION_EDGE)
    return out


def _drag_target(base, press, cur, extent, limit):
    """拖动位移的绝对算法：新位置 = base + (cur − press)，再钳进 [0, limit−extent]。

    base/press 必须是「按下那一刻」记录的值，不随拖动更新——这样每个事件
    都从同一个基准算，拖多远走多远；若把增量累加到当前位置，选区会甩开
    鼠标越跑越偏。"""
    return max(0, min(base + cur - press, limit - extent))


def _begin_snip_session() -> dict:
    """登记新一代框选会话；旧会话收到 stop 后自己销毁窗口。

    互斥从「全局锁」换成「代号 + 停止旗标」：旧会话卡在 Win32 调用里时不可能
    响应 stop，但它醒来后会发现代号已过期并直接放弃——新遮罩不会因此打不开。
    这里只等一小会儿让还活着的旧遮罩先消失，避免两张遮罩叠着闪一下。
    """
    global _snip_seq, _snip_current
    with _snip_state_lock:
        prev = _snip_current
        _snip_seq += 1
        session = {"gen": _snip_seq, "stop": threading.Event(),
                   "done": threading.Event()}
        _snip_current = session
        if prev is not None:
            prev["stop"].set()
    if prev is not None and prev is not session:
        if prev["done"].wait(SNIP_PREEMPT_WAIT_SEC):
            log.info("截图：旧遮罩已收尾，打开最新一次呼出")
        else:
            log.warning("截图：旧遮罩 %.2fs 内未收尾（可能卡在系统调用），"
                        "先打开最新一次呼出", SNIP_PREEMPT_WAIT_SEC)
    return session


def _snip_is_current(session) -> bool:
    with _snip_state_lock:
        return _snip_current is session


class SnipTool:
    """微信式自由截图。

    全屏展示截图 → 外侧压暗、框选区保持高亮 → 8 手柄缩放、区内拖动移位、
    区外拖拽重选 → 选区旁悬浮工具条：矩形/椭圆/箭头/画笔/高亮（区域外压暗）/测距/序号/马赛克/文字/取色/撤销 +
    钉住/识字/保存/完成/关闭。标注随导出烙进成图，取色单击复制 HEX（Shift 复制 RGB）。
    Esc 先退出取色、再按才取消；右键始终直接取消。

    标注编辑对齐微信：点标注选中（虚线框）、拖动移动、Delete/Backspace 删除；
    文字点击别处即提交、Enter 提交、Esc 才丢弃、双击已有文字就地再编辑。
    几何判定（命中/包围盒/位移/文字收尾策略）在 snip_annot.py 纯函数里。
    """

    def __init__(self):
        self._lock = threading.Lock()   # 兼容旧字段；会话互斥见 _begin_snip_session
        self._initializing = threading.local()

    def show(self):
        """热键入口：立即返回，截图流程在后台线程跑。

        连按热键以最后一次为准：上一张遮罩收到 stop 自行收尾，新遮罩照常打开。
        """
        session = _begin_snip_session()
        threading.Thread(target=self._run, args=(None, None, session),
                         name=f"vigil-snip-{session['gen']}", daemon=True).start()

    def show_and_wait(self, timeout: float = 300) -> dict:
        """API 入口：阻塞到用户完成/取消。{ok,png} / {cancelled} / {timeout}。

        被热键或其他请求取代时，本会话按「取消」返回（不再有 busy 卡死）。
        """
        session = _begin_snip_session()
        done = threading.Event()
        holder = {}
        threading.Thread(target=self._run, args=(holder, done, session),
                         name=f"vigil-snip-{session['gen']}", daemon=True).start()
        if not done.wait(timeout):
            # 等待方已返回时主动通知遮罩收尾，避免留下一张无人管理的置顶窗口。
            session["stop"].set()
            return {"ok": False, "timeout": True}
        return holder.get("result") or {"ok": False, "cancelled": True}

    def _run(self, holder, done, session):
        try:
            if session["stop"].is_set() or not _snip_is_current(session):
                result = {"ok": False, "cancelled": True}
            else:
                result = self._snip_overlay(session)
            if holder is not None:
                holder["result"] = result
        except Exception:
            log.exception("截图失败")
            if holder is not None:
                holder["result"] = {"ok": False, "cancelled": True}
        finally:
            # 搭建画布或位图失败时还没进入遮罩自身的 finally。
            # 同一个工具实例可并发呼出，不能从别的线程取到旧根窗。
            if hasattr(self._initializing, "root"):
                _destroy_snip_root(self._initializing.root, log)
                del self._initializing.root
            # _snip_overlay 的栈帧已经释放：这时才看得见残留的 Tk 引用环。
            # 必须在**本线程**把它们收掉再放行下一张遮罩——否则新会话线程的
            # GC 会去 dealloc 旧 Tcl 解释器，Tcl_AsyncDelete 直接闪退
            # （2026-10-27 预取代实测：进程 0x80000003）。
            import gc
            gc.collect()
            global _snip_current
            with _snip_state_lock:
                if _snip_current is session:
                    _snip_current = None
            session["done"].set()
            if done is not None:
                done.set()

    # ---------- 主遮罩 ----------

    def _snip_overlay(self, session) -> dict:
        import gc

        from .snip_loop import OverlayLoop
        from .snip_preview import SelectionPreview, dim_screen

        started = time.perf_counter()
        result = {"ok": False, "cancelled": True}
        if session["stop"].is_set() or not _snip_is_current(session):
            log.info("框选遮罩：本次呼出已被更新的会话取代，跳过截屏")
            return result

        tk, Image, ImageDraw, ImageGrab, ImageTk, snip_toolbar, snip_windows = _load_snip_ui()
        _ensure_dpi_aware()
        ui_scale = snip_toolbar.dpi_scale()
        full = ImageGrab.grab(all_screens=True)
        vx, vy = _virtual_origin()
        vw, vh = full.size
        # 必须在创建遮罩前枚举：遮罩是全屏置顶窗口，WindowFromPoint 永远命中自己
        win_candidates = snip_windows.window_candidates(vx, vy, vw, vh)
        log.info("框选遮罩：截屏就绪 %sx%s（虚拟屏原点 %s,%s，窗口候选 %d 个）",
                 vw, vh, vx, vy, len(win_candidates))

        if session["stop"].is_set():
            return result
        loop = OverlayLoop()
        root = tk.Tk()
        self._initializing.root = root
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.geometry(f"{vw}x{vh}+{vx}+{vy}")
        root.configure(bg="black")
        canvas = tk.Canvas(root, width=vw, height=vh, bg="black",
                           highlightthickness=0, bd=0, cursor="crosshair")
        canvas.pack(fill="both", expand=True)

        dim = dim_screen(full)
        dim_ph = ImageTk.PhotoImage(dim, master=root)
        del dim
        selection_preview = SelectionPreview(root, full, tk, ImageTk)
        canvas.create_image(0, 0, image=dim_ph, anchor="nw")
        bright_item = canvas.create_image(0, 0, anchor="nw", state="hidden")
        border = canvas.create_rectangle(0, 0, 0, 0, outline=_SNIP_BORDER, width=2,
                                         state="hidden")
        size_t = canvas.create_text(0, 0, text="", fill="#ffffff",
                                    font=(_SNIP_FONT, 11, "bold"), anchor="nw",
                                    state="hidden")
        handle_items = [canvas.create_rectangle(0, 0, 0, 0, fill="#ffffff",
                                                outline=_SNIP_BORDER, state="hidden")
                        for _ in range(8)]
        # 窗口快选层：亮块（窗口原图）+ 绿框 + 标题胶囊；另外顶部一条操作提示
        win_bright = canvas.create_image(0, 0, anchor="nw", state="hidden")
        win_frame = canvas.create_rectangle(0, 0, 0, 0, outline=_SNIP_BORDER,
                                            width=2, state="hidden")
        win_tag_bg = canvas.create_rectangle(0, 0, 0, 0, fill=_SNIP_BORDER,
                                             outline="", state="hidden")
        win_tag = canvas.create_text(0, 0, text="", fill="#ffffff", anchor="nw",
                                     font=(_SNIP_FONT, 10, "bold"), state="hidden")
        hint_bg = canvas.create_rectangle(0, 0, 0, 0, fill="#1d2129",
                                          outline="#3a3f4b", state="hidden")
        hint_text = canvas.create_text(0, 0, text="", fill="#e8e8e8", anchor="nw",
                                       font=(_SNIP_FONT, 10), state="hidden")
        win_ph = {"ph": None}
        tb_items = {"items": [], "btns": [], "key": None,
                    "tip": None, "tip_act": None,
                    "ph": None, "img": None, "img_key": None,
                    "tip_ph": None, "bar": None}   # 画布元素 / 布局签名 / 悬停提示
        tb_cache = {"key": None, "tb": None}
        # 取色浮标：跟随鼠标的色块 + HEX/RGB；after 用于「已复制」提示回落后
        # 自动恢复成常驻预览（不复用工具条，鼠标在哪里都能看见取色结果）。
        pick_items = {"bg": canvas.create_rectangle(0, 0, 0, 0, fill="#1d2129",
                                                     outline="#3a3f4b", state="hidden"),
                      "sw": canvas.create_rectangle(0, 0, 0, 0, fill="#000000",
                                                     outline="#ffffff", width=1,
                                                     state="hidden"),
                      "text": canvas.create_text(0, 0, text="", anchor="nw",
                                                  fill="#f0f0f0",
                                                  font=(_SNIP_FONT, 9, "bold"),
                                                  state="hidden"),
                      "after": None, "rgb": None, "pos": None}

        # 每个工具各自记颜色/线宽/字号：启动时从本地偏好恢复，收尾时回写
        from . import snip_prefs as _snip_prefs
        _saved_prefs = _snip_prefs.load_prefs()
        _init_colors = {"rect": _SNIP_DEFAULT_COLOR, "ellipse": "#f5b609",
                        "arrow": "#3b82f6", "pen": _SNIP_DEFAULT_COLOR,
                        "highlight": "#f5b609", "measure": "#3b82f6",
                        "number": "#1f2328",
                        "mosaic": _SNIP_DEFAULT_COLOR,
                        "text": _SNIP_DEFAULT_COLOR}
        _init_colors.update(_saved_prefs.get("colors") or {})
        _init_strokes = {**_TYPE_STROKE, "mosaic": MOSAIC_BRUSH}
        _init_strokes.update(_saved_prefs.get("strokes") or {})
        _init_text_size = int(_saved_prefs.get("text_size") or _SNIP_TEXT_SIZE)

        st = {"sel": None, "mode": None, "anchor": None, "tool": None,
              "colors": _init_colors,
              "strokes": _init_strokes,
              "color_tool": "rect", "text_size": _init_text_size,
              "annots": [], "redo": [], "draw_start": None,
              "draw_item": None, "draw_ph": None, "pen_pts": None, "ocr_busy": False,
              "pen_preview": None,
              "spot_item": None, "spot_ph": None, "spot_last": 0.0,
              "bright_ph": None, "panel": None, "translation": None,
              "sensitive_confirm": None,
              "translation_visible": False,   # panel=识别结果窗句柄
              "text_prompt": None, "sel_annot": None, "sel_box": None,
              "move_base": None, "hover": None, "mosaic": None,
              "brush_ring": None, "hover_win": None}

        def tool_color(tool=None):
            return st["colors"].get(tool or st["tool"] or "rect",
                                    _SNIP_DEFAULT_COLOR)

        def active_color():
            """色板当前高亮色：选中标注时跟标注走，否则跟当前工具走。"""
            i = st.get("sel_annot")
            if i is not None and 0 <= i < len(st["annots"]):
                return st["annots"][i].get("color") or _SNIP_DEFAULT_COLOR
            return st["colors"].get(
                st.get("tool") or st.get("color_tool") or "rect",
                _SNIP_DEFAULT_COLOR)

        def active_text_size():
            i = st.get("sel_annot")
            if i is not None and 0 <= i < len(st["annots"]):
                a = st["annots"][i]
                if a.get("type") == "text":
                    return int(a.get("size") or _SNIP_TEXT_SIZE)
            return int(st.get("text_size") or _SNIP_TEXT_SIZE)

        def tool_stroke(tool=None):
            """当前工具的线宽/笔刷：按工具各自记忆（与颜色同一套思路）。"""
            t = tool or st.get("tool") or st.get("color_tool") or "rect"
            return int((st.get("strokes") or {}).get(t, _TYPE_STROKE.get(t, 3)))

        def active_stroke():
            i = st.get("sel_annot")
            if i is not None and 0 <= i < len(st["annots"]):
                a = st["annots"][i]
                t = a.get("type")
                if t in _TYPE_STROKE:
                    return int(a.get("width") or _TYPE_STROKE[t])
            return tool_stroke()

        def toolbar_context():
            """第二行：文字=字号+色板；可调线宽=线宽+色板；马赛克=笔刷；聚光灯不显示。"""
            i = st.get("sel_annot")
            selected = i is not None and 0 <= i < len(st["annots"])
            t = st["annots"][i].get("type") if selected else st.get("tool")
            if not t:
                return "none"
            if t == "text":
                return "text"
            if t == "mosaic":
                # 已画的马赛克块不重建像素化结果，笔刷档位只对之后涂抹生效
                return "none" if selected else "brush"
            if t in _TYPE_STROKE:
                return "width"
            if t == "number":
                return "color"
            return "none"

        # ---------- 窗口快选（悬停高亮，单击截整窗） ----------

        # 字体只用「字体描述 + 显式 root 的 Tcl font 命令」测量：tkfont.Font
        # 会创建具名字体对象，它的 __del__ 一旦在别的线程执行，同样会把进程
        # 打进 Tcl_AsyncDelete panic（与 release_tk_refs 里记的是同一类坑）。
        hover_font = (_SNIP_FONT, 10, "bold")
        hint_font = (_SNIP_FONT, 10)
        pick_font = (_SNIP_FONT, 9, "bold")

        def font_measure(spec, text):
            return int(root.tk.call("font", "measure", spec, text))

        def font_linespace(spec):
            return int(root.tk.call("font", "metrics", spec, "-linespace"))

        pick_line_h = font_linespace(pick_font)
        tag_h = font_linespace(hover_font) + 8
        hint_h = font_linespace(hint_font) + 8
        hint_pad = 8
        hint_y = 16
        base_hint_str = ("单击窗口快截 · 拖动框选 · C 取色" if win_candidates
                         else "拖动框选截图 · C 取色")
        color_hint_str = ("取色：移动预览 · 单击复制 HEX · Shift+单击复制 RGB"
                          " · C/Esc 退出")

        def set_hint(text):
            w = font_measure(hint_font, text) + hint_pad * 2
            x = max(8, (vw - w) // 2)
            canvas.coords(hint_bg, x, hint_y, x + w, hint_y + hint_h)
            canvas.coords(hint_text, x + hint_pad,
                          hint_y + (hint_h - font_linespace(hint_font)) // 2)
            canvas.itemconfig(hint_text, text=text)

        set_hint(base_hint_str)

        def _fit_title(title, max_w):
            text = " ".join(str(title or "").split())
            if not text:
                return ""
            if font_measure(hover_font, text) <= max_w:
                return text
            cut = text
            while cut and font_measure(hover_font, cut + "…") > max_w:
                cut = cut[:-1]
            return (cut + "…") if cut else ""

        def hide_window_hover():
            if st.get("hover_win") is None and win_ph["ph"] is None:
                return
            st["hover_win"] = None
            # 先把画布项藏掉再放 PhotoImage：反过来会先删掉 Tcl 图片，
            # 而 item 还引用它，itemconfig 立刻抛
            # `image "pyimageN" doesn't exist`——这个回调异常会把
            # Tk 控件/mainloop 帧连同 traceback 留成环（真踩，闪退源之一）。
            for item in (win_bright, win_frame, win_tag_bg, win_tag):
                canvas.itemconfig(item, state="hidden")
            win_ph["ph"] = None

        def hide_hint():
            canvas.itemconfig(hint_bg, state="hidden")
            canvas.itemconfig(hint_text, state="hidden")

        def show_hint(force=False):
            if not force and (st.get("sel") is not None
                              or st.get("hover_win") is not None):
                return
            canvas.itemconfig(hint_bg, state="normal")
            canvas.itemconfig(hint_text, state="normal")
            canvas.tag_raise(hint_bg)
            canvas.tag_raise(hint_text)

        # ---------- 取色 ----------

        def sample_color(x, y):
            """从原始截图取像素；坐标是画布坐标（与选区裁剪同一口径）。"""
            try:
                return full.getpixel((max(0, min(vw - 1, int(x))),
                                      max(0, min(vh - 1, int(y)))))
            except Exception:
                log.debug("截图取色取样失败", exc_info=True)
                return None

        def cancel_picker_toast():
            aid = pick_items.get("after")
            if aid is not None:
                try:
                    root.after_cancel(aid)
                except Exception:
                    log.debug("取色提示定时器已失效", exc_info=True)
                pick_items["after"] = None

        def hide_color_picker():
            cancel_picker_toast()
            for key in ("bg", "sw", "text"):
                canvas.itemconfig(pick_items[key], state="hidden")
            pick_items["rgb"] = None

        def show_color_picker(x, y, note="", rgb=None):
            """鼠标旁的小浮标：色块 + HEX + RGB；note 用于「已复制」反馈。"""
            if rgb is None:
                rgb = sample_color(x, y)
            if rgb is None:
                hide_color_picker()
                return
            hex_v, css_v = pixel_hex(rgb), pixel_css(rgb)
            label = f"{note} · {hex_v}  {css_v}" if note else f"{hex_v}  {css_v}"
            line_h = pick_line_h
            pad = max(4, int(round(7 * ui_scale)))
            gap = max(4, int(round(7 * ui_scale)))
            sw = max(10, int(round(16 * ui_scale)))
            panel_w = pad * 2 + sw + gap + font_measure(pick_font, label)
            panel_h = max(sw, line_h) + pad * 2
            off = max(12, int(round(18 * ui_scale)))
            px = x + off
            py = y + off
            if px + panel_w > vw - 4:
                px = x - off - panel_w
            if py + panel_h > vh - 4:
                py = y - off - panel_h
            px = max(4, min(px, max(4, vw - panel_w - 4)))
            py = max(4, min(py, max(4, vh - panel_h - 4)))
            canvas.coords(pick_items["bg"], px, py, px + panel_w, py + panel_h)
            canvas.coords(pick_items["sw"], px + pad, py + (panel_h - sw) // 2,
                          px + pad + sw, py + (panel_h - sw) // 2 + sw)
            canvas.coords(pick_items["text"], px + pad + sw + gap,
                          py + (panel_h - line_h) // 2)
            canvas.itemconfig(pick_items["sw"], fill=hex_v)
            canvas.itemconfig(pick_items["text"], text=label,
                              fill=("#34d399" if note.startswith("已复制")
                                    else "#f87171" if note else "#f0f0f0"))
            canvas.itemconfig(pick_items["bg"],
                              outline="#10b981" if note else "#3a3f4b")
            for key in ("bg", "sw", "text"):
                canvas.itemconfig(pick_items[key], state="normal")
                canvas.tag_raise(pick_items[key])
            pick_items["rgb"] = rgb
            pick_items["pos"] = (x, y)

        def pick_color_at(x, y, css=False):
            """单击取色：HEX（或 Shift+单击取 RGB），进系统剪贴板并留可见回执。"""
            rgb = sample_color(x, y)
            if rgb is None:
                return
            text = pixel_css(rgb) if css else pixel_hex(rgb)
            ok = _copy_text_clipboard(text)
            log.info("截图取色：%s @ (%s,%s)%s", text, x, y,
                     "" if ok else "（复制失败）")
            note = f"已复制 {'RGB' if css else 'HEX'}" if ok else "复制失败"
            show_color_picker(x, y, note=note, rgb=rgb)
            cancel_picker_toast()

            def restore():
                pick_items["after"] = None
                pos = pick_items.get("pos")
                if st.get("tool") == "color" and pos:
                    show_color_picker(pos[0], pos[1])

            pick_items["after"] = root.after(1500, restore)

        def enter_color_mode():
            hide_window_hover()
            hide_tooltip()
            update_brush_ring(0, 0, False)
            set_hint(color_hint_str)
            show_hint(force=True)
            canvas.configure(cursor="crosshair")
            try:
                px = root.winfo_pointerx() - vx
                py = root.winfo_pointery() - vy
            except Exception:
                px = py = -1
            if 0 <= px < vw and 0 <= py < vh:
                show_color_picker(px, py)

        def leave_color_mode():
            hide_color_picker()
            set_hint(base_hint_str)
            if st.get("sel") is None:
                show_hint()
            else:
                hide_hint()

        def exit_color_mode():
            """Esc / C 的第一段：只退出取色，不直接关掉整块遮罩。"""
            if st.get("tool") != "color":
                return False
            st["tool"] = None
            st["color_tool"] = None
            leave_color_mode()
            layout_toolbar()
            return True

        def toggle_color_mode():
            if exit_color_mode():
                return
            deselect_annot()
            st["tool"] = "color"
            st["color_tool"] = None
            enter_color_mode()
            layout_toolbar()

        def on_key_color(e=None):
            # 文字输入框里的 c 是普通字符；Ctrl+C 等组合键也不抢
            if st.get("text_prompt") or st.get("ocr_busy"):
                return
            if e is not None and (getattr(e, "state", 0) & 0x4):
                return
            try:
                focus = root.focus_get()
            except Exception:
                focus = None
            if isinstance(focus, (tk.Entry, tk.Text)):
                return
            toggle_color_mode()

        def show_window_hover(win):
            if st.get("sel") is not None or not win:
                hide_window_hover()
                show_hint()
                return
            if st.get("hover_win") is win:
                return
            x, y, w, h = win["x"], win["y"], win["w"], win["h"]
            try:
                crop = full.crop((x, y, x + w, y + h))
                ph = ImageTk.PhotoImage(crop, master=root)
            except Exception:
                log.debug("窗口亮块生成失败：%s", win.get("title"), exc_info=True)
                hide_window_hover()
                return
            st["hover_win"] = win
            # 先让画布切到新图，再替换引用（反过来会提前删掉旧 Tcl 图片，
            # item 短暂指向已不存在的 image，后续 itemconfig 直接炸）
            canvas.itemconfig(win_bright, image=ph, state="normal")
            win_ph["ph"] = ph
            canvas.coords(win_bright, x, y)
            canvas.coords(win_frame, x, y, x + w, y + h)
            canvas.itemconfig(win_frame, state="normal")

            size_text = f"{w} × {h}"
            title_width = max(0, min(w - 16, 420) - font_measure(hover_font, size_text + " · "))
            name = _fit_title(win["title"], title_width)
            title = f"{name} · {size_text}" if name else size_text
            tw = font_measure(hover_font, title) + 16
            lx = min(max(8, x + 8), max(8, vw - tw - 8))
            ly = y + 8
            if ly + tag_h > vh - 8:
                ly = max(8, y + h - tag_h - 8)
            canvas.coords(win_tag_bg, lx, ly, lx + tw, ly + tag_h)
            canvas.coords(win_tag, lx + 8, ly + 4)
            canvas.itemconfig(win_tag, text=title, state="normal")
            canvas.itemconfig(win_tag_bg, state="normal")
            for item in (win_bright, win_frame, win_tag_bg, win_tag):
                canvas.tag_raise(item)
            hide_hint()

        def update_window_hover(x, y):
            if st.get("sel") is not None:
                hide_window_hover()
                hide_hint()
                return
            win = snip_windows.window_at(win_candidates, x, y)
            if win:
                show_window_hover(win)
            else:
                hide_window_hover()
                show_hint()

        # ---------- 选区绘制 ----------

        def handle_pts(s):
            x, y, w, h = s["x"], s["y"], s["w"], s["h"]
            return [(x, y), (x + w / 2, y), (x + w, y), (x + w, y + h / 2),
                    (x + w, y + h), (x + w / 2, y + h), (x, y + h), (x, y + h / 2)]

        def update_selection():
            s = st["sel"]
            if s:
                hide_window_hover()
                hide_hint()
            else:
                hide_window_hover()
                show_hint()
            if not s:
                st["translation"] = None
                st["translation_visible"] = False
                canvas.itemconfig(bright_item, state="hidden")
                canvas.itemconfig(border, state="hidden")
                canvas.itemconfig(size_t, state="hidden")
                for it in handle_items:
                    canvas.itemconfig(it, state="hidden")
                refresh_spotlight(force=True)   # 选区没了，遮罩也收掉
                layout_toolbar()
                return
            if st["translation"] and st["translation"]["sel"] != s:
                st["translation"] = None
                st["translation_visible"] = False
            if st["translation"] and st["translation_visible"]:
                ph = ImageTk.PhotoImage(st["translation"]["image"], master=root)
            else:
                x, y = s["x"], s["y"]
                ph = selection_preview.render((x, y, x + s["w"], y + s["h"]))
            # 先切画布再替换引用：提前释放旧 PhotoImage 会让 bright_item
            # 短暂指向已删除的 Tcl 图片，后续任何 itemconfig 都可能报错。
            canvas.itemconfig(bright_item, image=ph, state="normal")
            st["bright_ph"] = ph
            canvas.coords(bright_item, s["x"], s["y"])
            canvas.coords(border, s["x"], s["y"],
                          s["x"] + s["w"], s["y"] + s["h"])
            canvas.itemconfig(border, state="normal")
            canvas.itemconfig(size_t, text=f"{s['w']} × {s['h']}", state="normal")
            canvas.coords(size_t, s["x"] + 6, max(4, s["y"] - 24))
            for it, (px, py) in zip(handle_items, handle_pts(s)):
                canvas.coords(it, px - 4, py - 4, px + 4, py + 4)
                canvas.itemconfig(it, state="normal")
            refresh_spotlight()   # 选区移动/缩放时遮罩跟着走（50ms 节流）
            layout_toolbar()

        from .snip_refresh import CoalescedRefresh
        # 合并同一轮事件队列里的过期坐标，不人为增加一帧等待。
        selection_refresh = CoalescedRefresh(root, update_selection, delay_ms=1)

        # ---------- 工具条 ----------

        def layout_toolbar():
            # 贴图只在视觉状态变化时重渲染；拖选区/缩放只移动已有图片——
            # 否则每个 mousemove 都过一次 PIL 超采样 + 阴影模糊，拖动会卡
            s = st["sel"]
            mode = st.get("mode")
            if not s or (mode and mode[0] in ("new", "move", "resize")):
                st["hover"] = None
                if not tb_items.get("items") and not tb_items.get("tip"):
                    return
                for it in tb_items["items"] + ([tb_items["tip"]] if tb_items.get("tip") else []):
                    canvas.delete(it)
                tb_items.update(items=[], btns=[], key=None, tip=None, tip_act=None,
                                tip_ph=None, ph=None, img=None, img_key=None,
                                bar=None)
                return

            undo_enabled = bool(st["annots"])
            color = active_color()
            context = toolbar_context()
            if context == "text":
                sizes, size_value = _SNIP_TEXT_SIZES, active_text_size()
            elif context == "width":
                sizes, size_value = _SNIP_WIDTH_SIZES, active_stroke()
            elif context == "brush":
                sizes = _SNIP_BRUSH_SIZES
                size_value = int(st["strokes"].get("mosaic", MOSAIC_BRUSH))
            else:
                sizes, size_value = None, None
            state_key = (st["tool"], color, st.get("hover"),
                         undo_enabled, round(ui_scale, 2), context, size_value)
            if state_key != tb_cache["key"] or tb_cache["tb"] is None:
                tb_cache["tb"] = snip_toolbar.build(
                    [act for _label, act in _SNIP_TOOLS],
                    _SNIP_COLORS,
                    [act for _label, act in _SNIP_ACTIONS
                     if act not in ("close", "done")],
                    selected_tool=st["tool"],
                    selected_color=color,
                    hover=st.get("hover"),
                    undo_enabled=undo_enabled,
                    scale=ui_scale,
                    context=context,
                    text_sizes=sizes,
                    text_size=size_value)
                tb_cache["key"] = state_key
            tb = tb_cache["tb"]

            margin = int(round(8 * ui_scale))
            gap = int(round(10 * ui_scale))
            tx, ty = snip_toolbar.toolbar_position(
                s, (tb["w"], tb["h"]), (vw, vh), margin, gap)
            key = (tx, ty, state_key)
            if key == tb_items.get("key") and tb_items.get("items"):
                return

            redraw = (tb_items.get("ph") is None
                      or tb_items.get("img_key") != state_key)
            if redraw:
                for it in tb_items["items"] + ([tb_items["tip"]] if tb_items.get("tip") else []):
                    canvas.delete(it)
                ph = ImageTk.PhotoImage(tb["image"], master=root)
                img_id = canvas.create_image(tx - tb["pad"], ty - tb["pad"],
                                             image=ph, anchor="nw")
                tb_items.update(items=[img_id], key=key, tip=None, tip_act=None,
                                tip_ph=None, ph=ph, img=img_id,
                                img_key=state_key)
            else:
                canvas.coords(tb_items["img"], tx - tb["pad"], ty - tb["pad"])
                canvas.tag_raise(tb_items["img"])
                if tb_items.get("tip"):
                    canvas.delete(tb_items["tip"])
                    tb_items["tip"], tb_items["tip_act"] = None, None
                    tb_items["tip_ph"] = None
                tb_items["key"] = key
            tb_items["btns"] = []
            for b in tb["buttons"]:
                x0, y0 = tx + b["x"], ty + b["y"]
                tb_items["btns"].append((x0, x0 + b["w"], y0, y0 + b["h"],
                                         b["act"], b["kind"]))
            tb_items["bar"] = (tx, ty, tx + tb["w"], ty + tb["h"])

        def hit_toolbar(x, y):
            for bx0, bx1, by0, by1, act, kind in tb_items["btns"]:
                if bx0 <= x <= bx1 and by0 <= y <= by1:
                    return act, kind, (bx0, bx1, by0, by1)
            bar = tb_items.get("bar")
            if bar and bar[0] <= x <= bar[2] and bar[1] <= y <= bar[3]:
                # 点在工具条底色/分隔缝上：吞掉，不能穿透成「重新框选」
                return "", "bar", (bar[0], bar[2], bar[1], bar[3])
            return None, None, None

        # ---------- 标注绘制 ----------

        def mosaic_px():
            """马赛克笔刷的物理像素（设置里存逻辑像素，画布/导出都是物理像素）。"""
            return max(8, int(round(tool_stroke("mosaic") * ui_scale)))
        mosaic_block = max(4, int(round(MOSAIC_BLOCK * ui_scale)))

        def mosaic_add(state, px, py):
            """往遮罩里画一段笔刷轨迹（局部坐标；超出选区的部分自然裁掉）。"""
            s = state["sel"]
            pts = state["pts"]
            prev = pts[-1] if pts else None
            pts.append((px, py))
            md = state["md"]
            r = state["brush"] / 2.0
            lx, ly = px - s[0], py - s[1]
            if prev is not None:
                qx, qy = prev[0] - s[0], prev[1] - s[1]
                md.line([(qx, qy), (lx, ly)], fill=255, width=state["brush"])
                md.ellipse([qx - r, qy - r, qx + r, qy + r], fill=255)
            md.ellipse([lx - r, ly - r, lx + r, ly + r], fill=255)

        def mosaic_render(state, force=False):
            """把遮罩区域替换成像素化底图；节流 35ms，且只渲染笔迹包围盒。

            整张选区做 RGBA 图在 4K 全屏选区上太重；裁剪到当前笔迹范围，
            选区底图/像素化网格仍然锚在选区原点，和导出结果同口径。
            """
            now = time.monotonic()
            if not force and now - state["last"] < 0.035:
                return None
            pts = state["pts"]
            s = state["sel"]
            r = state["brush"] / 2.0
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            bw, bh = state["base"].size
            x0 = max(0, int(min(xs) - r) - s[0])
            y0 = max(0, int(min(ys) - r) - s[1])
            x1 = min(bw, int(max(xs) + r) + 1 - s[0])
            y1 = min(bh, int(max(ys) + r) + 1 - s[1])
            if x1 <= x0 or y1 <= y0:
                return None
            box = (x0, y0, x1, y1)
            overlay = Image.new("RGBA", (x1 - x0, y1 - y0), (0, 0, 0, 0))
            overlay.paste(state["pix"].crop(box), (0, 0), state["mask"].crop(box))
            ph = ImageTk.PhotoImage(overlay, master=root)
            pos = (s[0] + x0, s[1] + y0)
            state["pos"] = pos
            if state["item"] is None:
                state["item"] = canvas.create_image(
                    pos[0], pos[1], image=ph, anchor="nw")
            else:
                canvas.coords(state["item"], pos[0], pos[1])
                canvas.itemconfig(state["item"], image=ph)
            state["ph"] = ph
            state["last"] = now
            return state["item"]

        def start_mosaic(x, y):
            s = st["sel"]
            base = full.crop((s["x"], s["y"],
                              s["x"] + s["w"], s["y"] + s["h"])).convert("RGB")
            w, h = base.size
            block = mosaic_block
            pix = base.resize((max(1, w // block), max(1, h // block)),
                              Image.NEAREST).resize((w, h), Image.NEAREST)
            mask = Image.new("L", (w, h), 0)
            state = {"pts": [], "sel": (s["x"], s["y"], s["w"], s["h"]),
                     "brush": mosaic_px(), "block": block,
                     "base": base, "pix": pix, "mask": mask,
                     "md": ImageDraw.Draw(mask), "item": None, "ph": None,
                     "last": 0.0}
            st["mosaic"] = state
            mosaic_add(state, x, y)
            st["draw_item"] = mosaic_render(state, force=True)
            # 预览图铺在亮块上；选区边框/手柄/工具条要重新抬到它上面
            canvas.tag_raise(border)
            for h_item in handle_items:
                canvas.tag_raise(h_item)
            if tb_items.get("img"):
                canvas.tag_raise(tb_items["img"])
            if tb_items.get("tip"):
                canvas.tag_raise(tb_items["tip"])

        def update_brush_ring(x, y, visible):
            """马赛克画笔大小提示：黑白双环，深浅内容上都看得见。"""
            ring = st.get("brush_ring")
            if ring is None:
                if not visible:
                    return
                ring = [
                    canvas.create_oval(0, 0, 0, 0, outline="#000000", width=1),
                    canvas.create_oval(0, 0, 0, 0, outline="#ffffff",
                                       width=1, dash=(3, 3)),
                ]
                st["brush_ring"] = ring
            r = mosaic_px() / 2.0
            for it in ring:
                if visible:
                    canvas.coords(it, x - r, y - r, x + r, y + r)
                    canvas.itemconfig(it, state="normal")
                    canvas.tag_raise(it)
                else:
                    canvas.itemconfig(it, state="hidden")

        def blank_photo():
            """1×1 透明占位图：位图标注在拿到第一个坐标前先占住画布 item。"""
            img = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
            return ImageTk.PhotoImage(img, master=root)

        def arrow_photo(x0, y0, x1, y1, color, stroke=ARROW_STROKE):
            """箭头位图（超采样抗锯齿）。返回 (PhotoImage, 左上角 x, y)。"""
            layer, px, py = _arrow_rgba(x0, y0, x1, y1, color, stroke=stroke)
            if layer is None:
                return None, 0, 0
            return ImageTk.PhotoImage(layer, master=root), px, py

        def ellipse_photo(x0, y0, x1, y1, color, width=3):
            """椭圆位图（超采样抗锯齿）。返回 (PhotoImage, 左上角 x, y)。"""
            layer, px, py = _ellipse_rgba(x0, y0, x1, y1, color, width=width)
            if layer is None:
                return None, 0, 0
            return ImageTk.PhotoImage(layer, master=root), px, py

        def rect_photo(x0, y0, x1, y1, color, width=3):
            """矩形位图（超采样抗锯齿）。返回 (PhotoImage, 左上角 x, y)。"""
            layer, px, py = _rect_rgba(x0, y0, x1, y1, color, width=width)
            if layer is None:
                return None, 0, 0
            return ImageTk.PhotoImage(layer, master=root), px, py

        def pen_photo(points, color, width=3):
            """自由笔迹位图（超采样抗锯齿）。返回 (PhotoImage, 左上角 x, y)。"""
            layer, px, py = _path_rgba(points, color, width=width)
            if layer is None:
                return None, 0, 0
            return ImageTk.PhotoImage(layer, master=root), px, py

        def measure_photo(x0, y0, x1, y1, color, width=2):
            layer, px, py = _measure_rgba(x0, y0, x1, y1, color, width=width)
            if layer is None:
                return None, 0, 0
            return ImageTk.PhotoImage(layer, master=root), px, py

        def number_photo(x, y, number, color):
            layer, px, py = _number_rgba(x, y, number, color)
            if layer is None:
                return None, 0, 0
            return ImageTk.PhotoImage(layer, master=root), px, py

        def refresh_spotlight(force=False):
            """聚光灯：亮区外整体压暗。遮罩置于底图上方、其它标注下方。"""
            spots = [a for a in (st.get("annots") or [])
                     if a.get("type") == "spotlight"]
            sel = st.get("sel")
            if not spots or not sel:
                if st.get("spot_item") is not None:
                    canvas.delete(st["spot_item"])
                    st["spot_item"] = None
                    st["spot_ph"] = None
                return
            now = time.monotonic()
            if not force and now - st.get("spot_last", 0.0) < 0.05:
                return
            st["spot_last"] = now
            shade = _spotlight_shade(sel["w"], sel["h"], spots,
                                     sel["x"], sel["y"])
            ph = ImageTk.PhotoImage(shade, master=root)
            it = st.get("spot_item")
            if it is None:
                it = canvas.create_image(sel["x"], sel["y"], image=ph,
                                         anchor="nw")
                st["spot_item"] = it
            else:
                canvas.coords(it, sel["x"], sel["y"])
                canvas.itemconfig(it, image=ph)
            st["spot_ph"] = ph
            canvas.tag_raise(it, bright_item)   # 底图之上、所有标注之下

        def set_raster(a, ph, px, py):
            """登记位图锚点：标注平移时只改画布坐标，不必重新栅格化。"""
            a["ph"] = ph
            a["ph_at"] = (px, py)
            if a.get("type") == "pen" and a.get("pts"):
                a["ph_ref"] = tuple(a["pts"][0])
            elif a.get("type") == "number":
                a["ph_ref"] = (a.get("x", 0), a.get("y", 0))
            else:
                a["ph_ref"] = (a.get("x0", 0), a.get("y0", 0))

        def rerender_raster(a):
            """重画位图标注（改色等会改变像素的场景）；纯平移不走这里。"""
            t = a["type"]
            color = a.get("color", _SNIP_DEFAULT_COLOR)
            if t == "arrow":
                ph, px, py = arrow_photo(a["x0"], a["y0"], a["x1"], a["y1"], color,
                                         a.get("width") or ARROW_STROKE)
            elif t == "ellipse":
                ph, px, py = ellipse_photo(a["x0"], a["y0"], a["x1"], a["y1"], color,
                                           a.get("width") or 3)
            elif t == "rect":
                ph, px, py = rect_photo(a["x0"], a["y0"], a["x1"], a["y1"], color,
                                        a.get("width") or 3)
            elif t == "measure":
                ph, px, py = measure_photo(a["x0"], a["y0"], a["x1"], a["y1"], color,
                                           a.get("width") or 2)
            elif t == "number":
                ph, px, py = number_photo(a["x"], a["y"], a.get("n", 1), color)
            else:
                ph, px, py = pen_photo(a.get("pts") or [], color,
                                       a.get("width") or 3)
            items = a.get("items") or []
            if ph is None or not items:
                return
            it = items[0]
            canvas.coords(it, px, py)
            canvas.itemconfig(it, image=ph)
            set_raster(a, ph, px, py)

        def place_number(x, y):
            """序号工具：点击即落一个编号（下一个号 = 已有最大号 + 1）。"""
            nums = [int(a.get("n") or 0) for a in st["annots"]
                    if a.get("type") == "number"]
            n = (max(nums) if nums else 0) + 1
            color = tool_color("number")
            ph, px, py = number_photo(x, y, n, color)
            if ph is None:
                return
            it = canvas.create_image(px, py, image=ph, anchor="nw")
            a = {"type": "number", "x": x, "y": y, "n": n,
                 "color": color, "items": [it]}
            set_raster(a, ph, px, py)
            st["annots"].append(a)
            layout_toolbar()

        def start_draw(x, y):
            st["draw_start"] = (x, y)
            st["pen_pts"] = [(x, y)]
            tool = st["tool"]
            if tool in ("rect", "ellipse", "arrow", "measure"):
                # 这几种标注走超采样位图：Tk 矢量的斜线/圆弧全是硬台阶
                blank = blank_photo()
                st["draw_item"] = canvas.create_image(
                    x, y, image=blank, anchor="nw")
                st["draw_ph"] = blank
            elif tool == "highlight":
                # 聚光灯：拖框时只画虚线预览，松手后才生成压暗遮罩
                st["draw_item"] = canvas.create_rectangle(
                    x, y, x, y, outline=_SNIP_BORDER, width=1, dash=(4, 4))
                st["draw_ph"] = None
            elif tool == "redact":
                st["draw_item"] = canvas.create_rectangle(
                    x, y, x, y, fill=REDACTION_FILL, outline=REDACTION_EDGE, width=1)
            elif tool == "pen":
                # 拖动中只更新固定长度的画布线段，松笔再生成抗锯齿位图。
                from .snip_pen import PenPreview, clamp_pen_point, pen_margin
                if min(st["sel"]["w"], st["sel"]["h"]) < 2 * pen_margin(tool_stroke("pen")):
                    st["draw_start"] = None
                    st["pen_pts"] = None
                    set_hint("选区太小，请放大选区后使用画笔")
                    show_hint(force=True)
                    return
                x, y = clamp_pen_point(x, y, st["sel"], tool_stroke("pen"))
                st["pen_pts"] = [(x, y)]
                st["draw_item"] = None
                st["pen_preview"] = PenPreview(canvas, (x, y), tool_color("pen"),
                                               tool_stroke("pen"))
            elif tool == "number":
                st["draw_item"] = None
                place_number(x, y)
            elif tool == "mosaic":
                start_mosaic(x, y)
            elif tool == "text":
                open_text_editor(x, y)

        def move_draw(x, y, shift=False):
            tool, it = st["tool"], st["draw_item"]
            if tool == "pen":
                from .snip_pen import clamp_pen_point
                x, y = clamp_pen_point(x, y, st["sel"], tool_stroke("pen"))
                st["pen_pts"].append((x, y))
                st["pen_preview"].append(x, y)
                return
            if not it:
                return
            x0, y0 = st["draw_start"]
            if shift:
                x, y = _snip_prefs.constrain_shape_point(tool, x0, y0, x, y, True)
            if tool == "mosaic":
                state = st.get("mosaic")
                if state:
                    mosaic_add(state, x, y)
                    mosaic_render(state)
            elif tool == "redact":
                s = st["sel"]
                x = max(s["x"], min(x, s["x"] + s["w"]))
                y = max(s["y"], min(y, s["y"] + s["h"]))
                canvas.coords(it, min(x0, x), min(y0, y), max(x0, x), max(y0, y))
            elif tool == "arrow":
                ph, px, py = arrow_photo(x0, y0, x, y, tool_color(tool), tool_stroke(tool))
                if ph is not None:
                    # 先换 item 的 image，再放掉旧的 Python 引用：反过来会先删
                    # Tcl 图片（image "pyimageN" doesn't exist）
                    canvas.coords(it, px, py)
                    canvas.itemconfig(it, image=ph)
                    st["draw_ph"] = ph
            elif tool == "ellipse":
                ph, px, py = ellipse_photo(x0, y0, x, y, tool_color(tool), tool_stroke(tool))
                if ph is not None:
                    canvas.coords(it, px, py)
                    canvas.itemconfig(it, image=ph)
                    st["draw_ph"] = ph
            elif tool == "rect":
                ph, px, py = rect_photo(x0, y0, x, y, tool_color(tool), tool_stroke(tool))
                if ph is not None:
                    canvas.coords(it, px, py)
                    canvas.itemconfig(it, image=ph)
                    st["draw_ph"] = ph
            elif tool == "highlight":
                canvas.coords(it, x0, y0, x, y)
            elif tool == "measure":
                ph, px, py = measure_photo(x0, y0, x, y, tool_color(tool), tool_stroke(tool))
                if ph is not None:
                    canvas.coords(it, px, py)
                    canvas.itemconfig(it, image=ph)
                    st["draw_ph"] = ph

        def commit_draw(x, y, shift=False):
            tool, it = st["tool"], st["draw_item"]
            st["draw_item"] = None
            if tool == "pen":
                from .snip_pen import clamp_pen_point
                x, y = clamp_pen_point(x, y, st["sel"], tool_stroke("pen"))
                pts = list(st["pen_pts"] or [])
                st["pen_pts"] = None
                if pts and pts[-1] != (x, y):
                    pts.append((x, y))
                preview = st.pop("pen_preview", None)
                if preview:
                    preview.clear()
                if len(pts) < 2:
                    return
                xs = [p[0] for p in pts]
                ys = [p[1] for p in pts]
                if max(xs) - min(xs) < 2 and max(ys) - min(ys) < 2:
                    return   # 原地点击不留一条不可见的标注
                ph, px, py = pen_photo(pts, tool_color("pen"), tool_stroke("pen"))
                if ph is None:
                    return
                it = canvas.create_image(px, py, image=ph, anchor="nw")
                a = {"type": "pen", "pts": pts, "color": tool_color("pen"),
                     "width": tool_stroke("pen"), "items": [it],
                     "_hit_bbox": (min(xs), min(ys), max(xs), max(ys))}
                set_raster(a, ph, px, py)
                st["redo"].clear()
                st["annots"].append(a)
                layout_toolbar()
                return
            if not it:
                return
            x0, y0 = st["draw_start"]
            if shift:
                x, y = _snip_prefs.constrain_shape_point(tool, x0, y0, x, y, True)
            st["redo"].clear()
            if tool == "mosaic":
                state = st.get("mosaic")
                st["mosaic"] = None
                st["pen_pts"] = None
                if not state:
                    canvas.delete(it)
                    return
                if not state["pts"] or state["pts"][-1] != (x, y):
                    mosaic_add(state, x, y)
                mosaic_render(state, force=True)
                pts = state["pts"]
                st["annots"].append({
                    "type": "mosaic", "pts": pts, "size": state["brush"],
                    "block": state["block"],
                    "origin": state.get("pos") or (state["sel"][0], state["sel"][1]),
                    "origin_pt": tuple(pts[0]),
                    "items": [it], "ph": state["ph"]})
            elif tool == "redact":
                s = st["sel"]
                x = max(s["x"], min(x, s["x"] + s["w"]))
                y = max(s["y"], min(y, s["y"] + s["h"]))
                box = (min(x0, x), min(y0, y), max(x0, x), max(y0, y))
                if box[2] - box[0] < 3 or box[3] - box[1] < 3:
                    canvas.delete(it)
                    return
                canvas.coords(it, *box)
                st["annots"].append(dict(type="redact", x0=box[0], y0=box[1],
                                         x1=box[2], y1=box[3], items=[it]))
                layout_toolbar()
                return
            elif tool == "text":
                return
            elif tool == "arrow":
                # 箭头按「长度」判误点（横/竖拖的 bbox 有一边是 0，用 bbox 会
                # 把水平箭头当无效删掉）；方向保留绘制方向，不做 bbox 归一
                if (x - x0) ** 2 + (y - y0) ** 2 < 36:
                    canvas.delete(it)
                    st["draw_ph"] = None
                    return
                ph, px, py = arrow_photo(x0, y0, x, y, tool_color(tool), tool_stroke(tool))
                if ph is not None:
                    canvas.coords(it, px, py)
                    canvas.itemconfig(it, image=ph)
                a = {"type": "arrow", "x0": x0, "y0": y0, "x1": x, "y1": y,
                     "color": tool_color(tool), "width": tool_stroke(tool),
                     "items": [it]}
                set_raster(a, ph or st.get("draw_ph"), px, py)
                st["annots"].append(a)
                st["draw_ph"] = None
            elif tool == "ellipse":
                if abs(x - x0) < 3 or abs(y - y0) < 3:
                    canvas.delete(it)
                    st["draw_ph"] = None
                    return
                bx0, by0, bx1, by1 = (min(x0, x), min(y0, y),
                                      max(x0, x), max(y0, y))
                ph, px, py = ellipse_photo(bx0, by0, bx1, by1, tool_color(tool), tool_stroke(tool))
                if ph is not None:
                    canvas.coords(it, px, py)
                    canvas.itemconfig(it, image=ph)
                a = {"type": "ellipse", "x0": bx0, "y0": by0,
                     "x1": bx1, "y1": by1,
                     "color": tool_color(tool), "width": tool_stroke(tool),
                     "items": [it]}
                set_raster(a, ph or st.get("draw_ph"), px, py)
                st["annots"].append(a)
                st["draw_ph"] = None
            elif tool == "rect":
                box = (min(x0, x), min(y0, y), max(x0, x), max(y0, y))
                if box[2] - box[0] < 3 or box[3] - box[1] < 3:
                    canvas.delete(it)
                    st["draw_ph"] = None
                    return
                ph, px, py = rect_photo(box[0], box[1], box[2], box[3],
                                        tool_color(tool), tool_stroke(tool))
                if ph is not None:
                    canvas.coords(it, px, py)
                    canvas.itemconfig(it, image=ph)
                a = {"type": "rect", "x0": box[0], "y0": box[1],
                     "x1": box[2], "y1": box[3],
                     "color": tool_color(tool), "width": tool_stroke(tool),
                     "items": [it]}
                set_raster(a, ph or st.get("draw_ph"), px, py)
                st["annots"].append(a)
                st["draw_ph"] = None
            elif tool == "highlight":
                canvas.delete(it)          # 虚线预览不进画布
                box = (min(x0, x), min(y0, y), max(x0, x), max(y0, y))
                if box[2] - box[0] < 3 or box[3] - box[1] < 3:
                    return
                a = {"type": "spotlight", "x0": box[0], "y0": box[1],
                     "x1": box[2], "y1": box[3], "items": []}
                st["annots"].append(a)
                refresh_spotlight(force=True)
                layout_toolbar()
                return
            elif tool == "measure":
                if (x - x0) ** 2 + (y - y0) ** 2 < 36:
                    canvas.delete(it)
                    st["draw_ph"] = None
                    return
                ph, px, py = measure_photo(x0, y0, x, y, tool_color(tool), tool_stroke(tool))
                if ph is not None:
                    canvas.coords(it, px, py)
                    canvas.itemconfig(it, image=ph)
                a = {"type": "measure", "x0": x0, "y0": y0, "x1": x, "y1": y,
                     "color": tool_color(tool), "width": tool_stroke(tool),
                     "items": [it]}
                set_raster(a, ph or st.get("draw_ph"), px, py)
                st["annots"].append(a)
                st["draw_ph"] = None
            layout_toolbar()   # 有标注后撤销按钮从灰变亮

        # ---------- 标注选中/移动/删除（微信手感） ----------

        def select_annot(i):
            if i is None or not (0 <= i < len(st["annots"])):
                return
            st["sel_annot"] = i
            a = st["annots"][i]
            t = a.get("type")
            if t == "text":
                st["text_size"] = int(a.get("size") or _SNIP_TEXT_SIZE)
                st["color_tool"] = "text"
            elif t and t != "mosaic":
                st["color_tool"] = t   # 色板跟着选中标注的类型走
            update_sel_box()
            layout_toolbar()           # 色板/字号切到这条标注自己的状态

        def deselect_annot():
            st["sel_annot"] = None
            update_sel_box()
            layout_toolbar()           # 色板回到当前工具的默认色

        def recolor_annot(a, color):
            """改已有标注的颜色（画布 item 与 dict 同步）；马赛克没有颜色，
            只记 dict 让色板有反馈，不影响最终像素化结果。"""
            t = a.get("type")
            if not t or a.get("color") == color:
                return
            a["color"] = color
            if t in ("mosaic", "spotlight"):
                return
            if t in ("arrow", "ellipse", "rect", "pen", "measure", "number"):
                rerender_raster(a)   # 位图不能 itemconfig 填充，按新颜色重画
                return
            opt = "fill" if t in ("pen", "text") else "outline"
            for it in a.get("items") or []:
                try:
                    canvas.itemconfig(it, **{opt: color})
                except tk.TclError:
                    log.debug("标注重着色失败（条目已不存在）", exc_info=True)

        def apply_stroke(value):
            """线宽：选中同类标注时直接改它，否则作为该工具下一次的默认。"""
            v = max(1, min(20, int(value or 3)))
            i = st.get("sel_annot")
            if i is not None and 0 <= i < len(st["annots"]):
                a = st["annots"][i]
                t = a.get("type")
                if t in _TYPE_STROKE:
                    a["width"] = v
                    st["strokes"][t] = v
                    rerender_raster(a)
                    update_sel_box()
                    return
            t = st.get("tool")
            if t in _TYPE_STROKE:
                st["strokes"][t] = v

        def apply_brush(value):
            """马赛克笔刷大小：只影响之后的涂抹（已画块的像素化结果不重建）。"""
            v = max(8, min(80, int(value or MOSAIC_BRUSH)))
            st["strokes"]["mosaic"] = v

        def apply_text_size(size):
            """字号只作用于文字：选中已有文字时直接改它，否则作为下次默认。"""
            size = max(8, min(96, int(size or _SNIP_TEXT_SIZE)))
            st["text_size"] = size
            i = st.get("sel_annot")
            if i is None or not (0 <= i < len(st["annots"])):
                return
            a = st["annots"][i]
            if a.get("type") != "text":
                return
            a["size"] = size
            for it in a.get("items") or []:
                try:
                    canvas.itemconfig(it, font=(_SNIP_FONT, size, "bold"))
                except tk.TclError:
                    log.debug("文字字号更新失败（条目已不存在）", exc_info=True)
            update_sel_box()

        def update_sel_box():
            it = st.get("sel_box")
            if it is not None:
                canvas.delete(it)
                st["sel_box"] = None
            i = st.get("sel_annot")
            if i is None or not (0 <= i < len(st["annots"])):
                st["sel_annot"] = None
                return
            bb = annot_bbox(st["annots"][i])
            if not bb:
                return
            st["sel_box"] = canvas.create_rectangle(
                bb[0] - 3, bb[1] - 3, bb[2] + 3, bb[3] + 3,
                outline=_SNIP_BORDER, width=1, dash=(3, 3))

        def sync_annot_canvas(a):
            """标注坐标写回画布——dict 与画布不同步会「人走了图没走」。"""
            if a.get("type") == "spotlight":
                refresh_spotlight()      # 遮罩是整块重绘，按 50ms 节流
                return
            items = a.get("items") or []
            if not items:
                return
            it = items[0]
            t = a["type"]
            if t in ("arrow", "ellipse", "rect", "pen", "measure", "number"):
                if t == "pen":
                    pts = a.get("pts") or []
                    if not pts:
                        return
                    cur = pts[0]
                elif t == "number":
                    cur = (a["x"], a["y"])
                else:
                    cur = (a["x0"], a["y0"])
                at = a.get("ph_at")
                ref = a.get("ph_ref")
                if at is not None and ref is not None:
                    # 纯平移：位图内容不变，只改画布坐标——长笔迹拖动也不重画
                    canvas.coords(it, at[0] + cur[0] - ref[0],
                                  at[1] + cur[1] - ref[1])
                else:
                    rerender_raster(a)
            elif t == "text":
                canvas.coords(it, a["x"], a["y"])
            elif t == "mosaic":
                pts = a.get("pts") or []
                origin = a.get("origin")
                origin_pt = a.get("origin_pt")
                if pts and origin and origin_pt:
                    canvas.coords(it,
                                  origin[0] + pts[0][0] - origin_pt[0],
                                  origin[1] + pts[0][1] - origin_pt[1])

        def restore_annot(a):
            """从 redo 栈恢复标注并重建画布图元（支持全部标注类型）。"""
            t = a.get("type")
            if t == "spotlight":
                a["items"] = []
                st["annots"].append(a)
                refresh_spotlight(force=True)
                layout_toolbar()
                return
            if t == "text":
                it = canvas.create_text(
                    a["x"], a["y"], text=a["text"], anchor="nw",
                    fill=a.get("color") or _SNIP_DEFAULT_COLOR,
                    font=(_SNIP_FONT, int(a.get("size") or _SNIP_TEXT_SIZE), "bold"))
                a["items"] = [it]
            elif t == "redact":
                from .snip_sensitive import REDACTION_EDGE, REDACTION_FILL
                it = canvas.create_rectangle(
                    a["x0"], a["y0"], a["x1"], a["y1"],
                    fill=REDACTION_FILL, outline=REDACTION_EDGE, width=1)
                a["items"] = [it]
            elif t == "mosaic" and a.get("ph") is not None:
                pts = a.get("pts") or []
                origin = a.get("origin") or (0, 0)
                origin_pt = a.get("origin_pt") or (pts[0] if pts else (0, 0))
                px = origin[0] + (pts[0][0] - origin_pt[0] if pts else 0)
                py = origin[1] + (pts[0][1] - origin_pt[1] if pts else 0)
                a["items"] = [canvas.create_image(px, py, image=a["ph"], anchor="nw")]
            elif t in ("rect", "ellipse", "arrow", "measure", "pen", "number"):
                ph = px = py = None
                w = int(a.get("width") or _TYPE_STROKE.get(t, 3))
                c = a.get("color") or _SNIP_DEFAULT_COLOR
                if t == "rect":
                    ph, px, py = rect_photo(a["x0"], a["y0"], a["x1"], a["y1"], c, w)
                elif t == "ellipse":
                    ph, px, py = ellipse_photo(a["x0"], a["y0"], a["x1"], a["y1"], c, w)
                elif t == "arrow":
                    ph, px, py = arrow_photo(a["x0"], a["y0"], a["x1"], a["y1"], c, w)
                elif t == "measure":
                    ph, px, py = measure_photo(a["x0"], a["y0"], a["x1"], a["y1"], c, w)
                elif t == "pen":
                    ph, px, py = pen_photo(a.get("pts") or [], c, w)
                elif t == "number":
                    ph, px, py = number_photo(a["x"], a["y"], a["n"], c)
                if ph is None:
                    return
                a["items"] = [canvas.create_image(px, py, image=ph, anchor="nw")]
                set_raster(a, ph, px, py)
            else:
                return
            st["annots"].append(a)
            layout_toolbar()

        def remove_annot(a, record_redo: bool = True):
            try:
                st["annots"].remove(a)
            except ValueError:
                return
            for it in a.get("items", []):
                canvas.delete(it)
            if record_redo:
                st["redo"].append(a)
            if a.get("type") == "spotlight":
                refresh_spotlight(force=True)
            deselect_annot()
            layout_toolbar()   # 撤到没有标注时按钮变灰

        # ---------- 文字标注 ----------

        def flush_text_prompt():
            """有正在输入的文字先落盘——点工具条/确认/保存前必调，文字绝不静默丢。

            commit 内部任何异常都只记日志、并清掉挂起的输入框：这是每次点击的
            必经路，一次 TclError（窗口已销毁之类的竞态）就能让整条工具条从此
            「点了没反应」（识字面板不出现的真凶类型）。"""
            pr = st.get("text_prompt")
            if not pr:
                return
            try:
                pr[2]()     # commit（自清 st["text_prompt"]，二次调用是 no-op）
            except Exception:
                log.exception("文字落盘失败（丢弃本次输入，不影响后续操作）")
                st["text_prompt"] = None

        def open_text_editor(x, y, annot=None):
            """就地文字编辑：透明色键 Toplevel 盖在文字位置，只留文字和光标。

            参考截图工具的做法——不再弹独立白色输入框；输入中的文字直接
            出现在画布位置上（底层文字先隐藏，避免双重影）。点击别处/失焦
            = 提交，Enter = 提交，Esc = 丢弃；annot 非空是双击再编辑。
            """
            flush_text_prompt()
            size = int(annot.get("size") if annot is not None
                       else st.get("text_size") or _SNIP_TEXT_SIZE)
            size = max(10, min(72, size))
            color = (annot.get("color") if annot is not None
                     else tool_color("text")) or _SNIP_DEFAULT_COLOR

            win = tk.Toplevel(root)
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            keyed = True
            try:
                win.attributes("-transparentcolor", _PN_KEY)
            except Exception:
                keyed = False       # 非 Windows/老 Tk：退回浅色小输入框
            win.configure(bg=_PN_KEY if keyed else "#ffffff")
            entry = tk.Text(
                win, font=(_SNIP_FONT, size, "bold"),
                bg=_PN_KEY if keyed else "#ffffff", fg=color,
                insertbackground=color, insertwidth=2,
                selectbackground="#d1fae5", relief="flat", bd=0,
                highlightthickness=0 if keyed else 1,
                highlightbackground="#d7dce2", width=10, height=1, wrap="none")
            entry.pack()
            if annot is not None:
                entry.insert("1.0", annot.get("text", ""))

            hidden = None
            if annot is not None and annot.get("items"):
                hidden = annot["items"][0]
                canvas.itemconfig(hidden, state="hidden")
            if st.get("sel_box") is not None:
                try:
                    canvas.itemconfig(st["sel_box"], state="hidden")
                except tk.TclError:
                    st["sel_box"] = None

            border = canvas.create_rectangle(
                x - 3, y - 3, x + 40, y + text_line_px(size) + 3,
                outline=_SNIP_BORDER, width=1, dash=(3, 3))
            done = {"v": False}

            def _read_text():
                return entry.get("1.0", "end-1c")

            def sync_editor(_e=None):
                text = _read_text()
                lines = text.split("\n")
                try:
                    char_w = max(1, int(root.tk.call(
                        "font", "measure", entry["font"], "0")))
                except Exception:
                    char_w = max(8, size // 2)
                cols = (max(8, min(80, int(text_width(text, size) / char_w) + 2))
                        if text else 8)
                rows = max(1, min(10, len(lines)))
                entry.configure(width=cols, height=rows)
                w = text_width(text, size) if text else 40
                canvas.coords(border, x - 3, y - 3,
                              x + w + 3, y + text_line_px(size) * rows + 3)

            def cleanup():
                canvas.delete(border)
                if hidden is not None:
                    try:
                        canvas.itemconfig(hidden, state="normal")
                    except tk.TclError:
                        log.debug("文字条目已不存在，跳过恢复", exc_info=True)
                update_sel_box()      # 恢复被临时隐藏的虚线选框

            def commit(_e=None):
                if done["v"]:
                    return "break"
                done["v"] = True
                if st.get("text_prompt") and st["text_prompt"][0] is win:
                    st["text_prompt"] = None
                text = _read_text()
                cleanup()
                win.destroy()
                action = text_commit_action(text, annot is not None)
                if action == "delete":
                    remove_annot(annot)
                elif action == "update":
                    annot["text"] = text.strip()
                    canvas.itemconfig(annot["items"][0], text=annot["text"])
                    update_sel_box()
                elif action == "create":
                    item = canvas.create_text(x, y, text=text.strip(), anchor="nw",
                                              fill=color,
                                              font=(_SNIP_FONT, size, "bold"))
                    st["redo"].clear()
                    st["annots"].append({
                        "type": "text", "x": x, "y": y,
                        "text": text.strip(), "color": color,
                        "size": size, "items": [item]})
                    layout_toolbar()
                return "break"

            def on_return(e):
                # Shift+Enter 插入换行；纯 Enter 提交
                if getattr(e, "state", 0) & 0x1:
                    win.after(1, sync_editor)
                    return None
                return commit(e)

            def discard(_e=None):
                if done["v"]:
                    return
                done["v"] = True
                if st.get("text_prompt") and st["text_prompt"][0] is win:
                    st["text_prompt"] = None
                cleanup()
                win.destroy()

            def on_focus_out(_e=None):
                # 点击别处 = 提交（微信同款）：文字只在显式 Esc 时才丢
                win.after(1, commit)

            entry.bind("<Return>", on_return)
            entry.bind("<FocusOut>", on_focus_out)
            entry.bind("<Escape>", discard)
            entry.bind("<KeyRelease>", sync_editor)
            entry.bind("<<Paste>>", lambda _e: win.after(1, sync_editor))
            entry.bind("<<Cut>>", lambda _e: win.after(1, sync_editor))
            st["text_prompt"] = (win, entry, commit)
            off = max(1, int(round(2 * ui_scale)))
            win.geometry(f"+{x + vx - off}+{y + vy - off}")
            entry.focus_force()
            sync_editor()

        # ---------- 导出与动作 ----------

        def render_final():
            s = st["sel"]
            translated = st.get("translation")
            crop = (translated["image"].copy() if translated and st["translation_visible"]
                    and translated["sel"] == s else
                    full.crop((s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"])))
            return _render_annotations(crop, st["annots"], s["x"], s["y"])

        def has_sel():
            return bool(st["sel"])

        def do_undo():
            a = st["annots"]
            if a:
                remove_annot(a[-1], record_redo=True)

        def do_redo():
            stack = st.get("redo")
            if stack:
                restore_annot(stack.pop())

        def do_sensitive():
            if st["ocr_busy"] or not has_sel():
                return
            import queue
            from . import snip_sensitive, snip_translate
            selected = dict(st["sel"])
            crop = full.crop((selected["x"], selected["y"],
                              selected["x"] + selected["w"], selected["y"] + selected["h"]))
            replies = queue.Queue(maxsize=1)
            st["ocr_busy"] = True
            canvas.itemconfig(size_t, text="检测敏感信息中…")

            def work():
                try:
                    if not rapid_ocr_available():
                        raise ValueError("需要安装 RapidOCR 才能检测")
                    rows = snip_translate.ocr_rows(_rapidocr_rows(_img_bytes(crop)), crop.size)
                    replies.put((snip_sensitive.sensitive_rows(rows), None))
                except Exception as exc:
                    log.exception("敏感信息检测失败")
                    replies.put((None, str(exc)))

            def poll():
                try:
                    boxes, error = replies.get_nowait()
                except queue.Empty:
                    root.after(100, poll)
                    return
                st["ocr_busy"] = False
                if st.get("sel") != selected:
                    log.info("选区已变更，丢弃过期的敏感信息检测结果")
                    return
                update_selection()
                if error or not boxes:
                    set_hint("检测失败：" + error if error else "未发现候选信息，请自行检查；可能存在漏检")
                    show_hint(force=True)
                    return
                confirm_sensitive_boxes(boxes, selected)

            threading.Thread(target=work, name="vigil-snip-sensitive", daemon=True).start()
            root.after(100, poll)

        def confirm_sensitive_boxes(boxes, selected):
            from .snip_sensitive import confirmation_position
            items = []
            x0, y0, width, height = (selected[k] for k in ("x", "y", "w", "h"))
            areas = [(x0 + max(0, a - 3), y0 + max(0, b - 3),
                      x0 + min(width, c + 3), y0 + min(height, d + 3))
                     for a, b, c, d in boxes]
            for area in areas:
                items.append(canvas.create_rectangle(*area, outline="#ff9f0a", width=2, dash=(5, 3)))
            w = min(vw, int(round(430 * ui_scale)))
            h = min(vh, int(round(146 * ui_scale)))
            px, py = confirmation_position(selected, (vw, vh), (w, h))
            # 卡片作为遮罩画布的一部分，避免独立置顶窗口在多屏/Z 序下被遮罩盖住。
            frame = tk.Frame(canvas, bg="#ffffff", highlightbackground="#dfe5ed", highlightthickness=1)
            card = canvas.create_window(px, py, anchor="nw", window=frame, width=w, height=h)
            tk.Label(frame, text="敏感信息检测", anchor="w", bg="#ffffff", fg="#1f2937",
                     font=(_SNIP_FONT, 11, "bold")).pack(fill="x", padx=18, pady=(12, 2))
            tk.Label(frame, text=f"发现 {len(areas)} 处候选，将遮挡对应整行。",
                     anchor="w", bg="#ffffff", fg="#334155",
                     font=(_SNIP_FONT, 10)).pack(fill="x", padx=18)
            tk.Label(frame, text="检测可能漏检，导出前请自行检查。", anchor="w",
                     bg="#ffffff", fg="#7c8798", font=(_SNIP_FONT, 9)).pack(fill="x", padx=18)
            actions = tk.Frame(frame, bg="#ffffff")
            actions.pack(side="bottom", fill="x", padx=14, pady=(4, 12))

            def complete(approved):
                st["sensitive_confirm"] = None
                canvas.delete(card)
                frame.destroy()
                for item in items:
                    canvas.delete(item)
                if approved and not session["stop"].is_set() and st.get("sel") == selected:
                    for a, b, c, d in areas:
                        item = canvas.create_rectangle(a, b, c, d, fill=REDACTION_FILL,
                                                       outline=REDACTION_EDGE, width=1)
                        st["annots"].append(dict(type="redact", x0=a, y0=b, x1=c, y1=d, items=[item]))
                    layout_toolbar()

            st["sensitive_confirm"] = complete

            tk.Button(actions, text="全部遮挡", command=lambda: complete(True),
                      bg="#2563eb", fg="#ffffff", activebackground="#1d4ed8",
                      activeforeground="#ffffff", relief="flat", bd=0,
                      font=(_SNIP_FONT, 10), padx=14, pady=4, cursor="hand2").pack(side="right")
            tk.Button(actions, text="取消", command=lambda: complete(False),
                      bg="#f1f5f9", fg="#334155", relief="flat", bd=0,
                      font=(_SNIP_FONT, 10), padx=14, pady=4, cursor="hand2").pack(side="right", padx=(0, 8))
            canvas.tag_raise(card)

        scan = {"after": None, "item": None, "photo": None}

        def stop_translate_glow():
            timer = scan.pop("after", None)
            if timer:
                try:
                    root.after_cancel(timer)
                except tk.TclError:
                    log.debug("翻译扫光计时器已停止", exc_info=True)
            item = scan.pop("item", None)
            if item:
                try:
                    canvas.delete(item)
                except tk.TclError:
                    log.debug("翻译扫光画布已销毁", exc_info=True)
            scan["photo"] = None

        def start_translate_glow(crop, selected):
            from .snip_translate import scan_glow, scan_position
            started = time.monotonic()
            glow = scan_glow(crop.size)
            scan["photo"] = ImageTk.PhotoImage(glow, master=root)
            scan["item"] = canvas.create_image(selected["x"], selected["y"],
                                               anchor="nw", image=scan["photo"])
            canvas.tag_lower(scan["item"], border)

            def tick():
                scan["after"] = None
                if not st["ocr_busy"] or st.get("sel") != selected:
                    stop_translate_glow()
                    return
                left = scan_position(crop.width, glow.width, time.monotonic() - started)
                canvas.coords(scan["item"], selected["x"] + left, selected["y"])
                scan["after"] = root.after(20, tick)

            tick()

        def do_inline_translate():
            if st["ocr_busy"] or not has_sel():
                return
            if st["translation"] and st["translation"]["sel"] == st["sel"]:
                st["translation_visible"] = not st["translation_visible"]
                update_selection()
                return
            if _segment_translator is None:
                set_hint("原位翻译需要桌面端 AI 连接，请先配置翻译 AI")
                show_hint(force=True)
                return
            import queue
            from . import snip_translate
            selected = dict(st["sel"])
            crop = full.crop((selected["x"], selected["y"],
                              selected["x"] + selected["w"], selected["y"] + selected["h"]))
            replies = queue.Queue(maxsize=1)
            phase = {"text": "1/2 识别文字…", "shown": "1/2 识别文字…"}
            st["ocr_busy"] = True
            eng_name = "AI"
            if _translate_engine_label is not None:
                try:
                    eng_name = _translate_engine_label() or "AI"
                except Exception:
                    eng_name = "AI"
            canvas.itemconfig(size_t, text=phase["text"])
            start_translate_glow(crop, selected)

            def work():
                try:
                    if not rapid_ocr_available():
                        raise ValueError("原位翻译需要 RapidOCR，请先安装截图识字依赖")
                    rows = snip_translate.ocr_rows(_rapidocr_rows(_img_bytes(crop)), crop.size)
                    if not rows:
                        raise ValueError("未识别到文字，请调整选区")
                    blocks = snip_translate.group_blocks(rows, crop)
                    phase["text"] = f"2/2 翻译中（{eng_name}）…"
                    raw, err = _segment_translator([block["source_text"] for block in blocks])
                    if err:
                        raise ValueError(err)
                    translations = snip_translate.parse_translations(raw, len(blocks))
                    image, overflow = snip_translate.render_blocks(crop, blocks, translations)
                    replies.put((image, translations, overflow, None))
                except Exception as exc:
                    log.exception("截图原位翻译失败")
                    replies.put((None, None, None, str(exc)))

            def poll():
                if phase["text"] != phase["shown"]:
                    phase["shown"] = phase["text"]
                    if st["ocr_busy"]:
                        canvas.itemconfig(size_t, text=phase["shown"])
                try:
                    image, translations, overflow, error = replies.get_nowait()
                except queue.Empty:
                    root.after(80, poll)
                    return
                st["ocr_busy"] = False
                stop_translate_glow()
                if st.get("sel") != selected:
                    log.info("选区已变更，丢弃过期的原位翻译结果")
                    return
                if error:
                    update_selection()
                    set_hint("原位翻译失败：" + error)
                    show_hint(force=True)
                    return
                st["translation"] = {"sel": selected, "image": image}
                st["translation_visible"] = True
                update_selection()
                if overflow:
                    set_hint(f"{len(overflow)} 处译文空间不足，已保留原文")
                    show_hint(force=True)

            threading.Thread(target=work, name="vigil-inline-translate", daemon=True).start()
            root.after(100, poll)

        def do_ocr():
            if st["ocr_busy"] or not has_sel():
                return
            st["ocr_busy"] = True
            canvas.itemconfig(size_t, text="识别中…")
            try:
                image = _img_bytes(render_final())
            except Exception:
                st["ocr_busy"] = False
                log.exception("截图生成失败，无法识字")
                set_hint("截图生成失败，请重试")
                show_hint(force=True)
                return

            # 后台只持有选区快照和结果，不得持有 root、st 或 Tk 回调。
            sel = dict(st["sel"])
            reply = Future()

            def work():
                t0 = time.perf_counter()
                try:
                    r = ocr_image(image)
                    if _ocr_formatter is not None:
                        try:
                            r = _ocr_formatter(r)
                        except Exception:
                            log.exception("AI 断句异常，保留本地识字结果")
                            r = {**r, "format_warning": "AI 断句失败，已保留本地结果"}
                    text, err = r.get("text") or "", r.get("format_warning") or ""
                    engine = r.get("engine") or "?"
                except Exception as e:
                    log.exception("识字识别失败")
                    text, err, engine = "", str(e), "-"
                # 引擎/耗时/选区尺寸都记上：只写 chars 时「为什么没字」无从排查
                # （2026-10 启动早期识字失败，日志只有一行 chars=0）
                log.info("识字完成：chars=%d engine=%s 耗时=%.2fs 选区=%sx%s%s",
                         len(text), engine, time.perf_counter() - t0,
                         sel.get("w", 0), sel.get("h", 0),
                         f"（{err}）" if err else "")
                reply.set_result((text, err))

            def deliver_detached(completed):
                text, err = completed.result()
                log.info("识字完成时遮罩已退出，改为直接开结果窗")
                panel = _open_result_panel(text, err, {
                    **panel_position(sel), "image": image, "parent": None})
                if panel is None and text:
                    _copy_text_clipboard(text)
                    log.warning("无桌面结果窗可用，识别文本已尝试放入剪贴板")

            def poll():
                if not reply.done():
                    root.after(50, poll)
                    return
                st.pop("pending_ocr")
                show_ocr_panel(*reply.result(), image)

            st["pending_ocr"] = (reply, deliver_detached)
            threading.Thread(target=work, name="vigil-ocr-snip",
                             daemon=True).start()
            root.after(50, poll)

        def panel_position(s):
            # 选区相对虚拟屏，结果窗用屏幕坐标，副屏的原点可以为负。
            w, h = 480, min(440, max(200, int(vh * 0.42)))
            px = min(max(8, s.get("x", vw // 2) + s.get("w", 0) + 16), vw - w - 8)
            py = max(8, min(s.get("y", 0), vh - h - 8))
            return {"x": px + vx, "y": py + vy, "w": w, "h": h}

        def show_ocr_panel(text, err, image):
            try:
                st["ocr_busy"] = False
                s = st["sel"]
                if s:
                    canvas.itemconfig(size_t,
                                      text=f"{s['w']} × {s['h']}")
                old = st.get("panel")
                if old is not None:
                    try:
                        old.close()
                    except Exception as e:
                        log.debug("关闭旧 OCR 面板失败（重开前兜底）：%s", e)
                st["panel"] = _open_result_panel(text, err, {
                    **panel_position(s or {}),
                    "image": image,
                    "parent": root})
                if st["panel"] is None and text:
                    # antd 小窗与 Tk 兜底都没成：文字放进剪贴板，绝不静默丢结果
                    _copy_text_clipboard(text)
                    log.warning("识字结果窗不可用，识别文本已放入剪贴板")
            except Exception:
                # Tk 回调里的异常会被 Tkinter 吞进 stderr（日志里什么都没有），
                # 用户看到的就是「点了识字没反应」——必须留痕并把文字兜底交付
                log.exception("识字结果窗显示失败")
                st["ocr_busy"] = False
                if text:
                    _copy_text_clipboard(text)

        def do_pin():
            if not has_sel():
                return
            try:
                png = _img_bytes(render_final())
                pin_image(png, title="截图钉住")
            except Exception:
                log.exception("钉住失败")
                set_hint("钉图失败，请重试或另存为")
                show_hint(force=True)
                return
            finish({"ok": True, "png": png})

        def do_ask_ai():
            if not has_sel():
                return
            try:
                png = _img_bytes(render_final())
            except Exception:
                log.exception("渲染截图失败")
                set_hint("截图渲染失败，请重试")
                show_hint(force=True)
                return
            finish({"ok": True, "png": png, "ask_ai": True})
            threading.Thread(
                target=lambda: ask_ai_image(png, "自由截图.png"),
                name="vigil-snip-ask-ai", daemon=True,
            ).start()

        def do_scroll_capture():
            if not has_sel() or st["ocr_busy"]:
                return
            if st["annots"] or st["translation_visible"]:
                set_hint("长截图请先撤销标注并切回原图，避免遗漏遮挡")
                show_hint(force=True)
                return
            from .snip_scroll import StitchError
            from .snip_scroll_window import start_scroll_capture
            s = st["sel"]
            first = full.crop((s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"]))
            box = (s["x"] + vx, s["y"] + vy,
                   s["x"] + s["w"] + vx, s["y"] + s["h"] + vy)

            def complete(png, _copied):
                finish({"ok": True, "png": png})

            try:
                start_scroll_capture(root, first, box, complete,
                                     lambda: finish({"ok": False, "cancelled": True}),
                                     copy_image=_copy_scroll_image)
            except (StitchError, tk.TclError) as exc:
                log.warning("长截图启动失败：%s", exc)
                root.deiconify()
                set_hint(f"长截图启动失败：{exc}")
                show_hint(force=True)

        def export_selection(save=False):
            if not has_sel() or st.get("exported"):
                return
            from .snip_save import choose_screenshot_save_path, write_screenshot_png
            try:
                path = choose_screenshot_save_path(root) if save else None
                if save and not path:
                    return
                img = render_final()
                png = _img_bytes(img)
                if save:
                    write_screenshot_png(path, png)
                else:
                    delivery = _copy_image_clipboard(img, png=png)
                    if not delivery:
                        set_hint("复制和备用保存均失败，请重试或另存为")
                        show_hint(force=True)
                        return
                    if isinstance(delivery, str):
                        set_hint(f"剪贴板不可用，已保存到 {delivery}")
                        show_hint(force=True)
                        st["exported"] = True
                        root.after(2300, lambda: finish({"ok": True, "png": png}))
                        return
            except Exception:
                log.exception("截图导出失败")
                set_hint("截图导出失败，请重试或选择其他保存路径")
                show_hint(force=True)
                return
            finish({"ok": True, "png": png})

        def finish(res):
            if loop.closed:
                return
            # 先停止分发，即使销毁失败也不再回到消息循环。
            loop.closed = True
            try:
                _snip_prefs.save_prefs(st.get("colors"), st.get("strokes"), st.get("text_size"))
            except Exception:
                log.debug("收尾：保存截图偏好失败", exc_info=True)
            try:
                stop_translate_glow()
            except Exception:
                log.debug("收尾：停止翻译扫光失败", exc_info=True)
            try:
                selection_refresh.cancel()
            except Exception:
                log.debug("收尾：取消选区刷新失败", exc_info=True)
            result.clear()
            result.update(res)
            panel = st.get("panel")     # 结果窗随遮罩收尾（旧 Tk 面板是 root 子窗）
            st["panel"] = None
            if panel is not None:
                try:
                    panel.close()
                except Exception as e:
                    log.debug("关闭 OCR 结果面板失败（收尾兜底）：%s", e)
            _destroy_snip_root(root, log)

        def on_action(act):
            flush_text_prompt()          # 正在输入的文字先落盘，再执行动作
            if act == "undo":
                do_undo()
            elif act == "pin":
                do_pin()
            elif act == "ocr":
                do_ocr()
            elif act == "ask_ai":
                do_ask_ai()
            elif act == "scroll":
                do_scroll_capture()
            elif act == "sensitive":
                do_sensitive()
            elif act == "translate":
                do_inline_translate()
            elif act == "save":
                export_selection(save=True)
            elif act == "done":
                export_selection()
            elif act == "close":
                finish({"ok": False, "cancelled": True})

        # ---------- 指针命中与拖拽 ----------

        def handle_at(x, y):
            s = st["sel"]
            if not s:
                return -1
            for i, (px, py) in enumerate(handle_pts(s)):
                if abs(x - px) <= 6 and abs(y - py) <= 6:
                    return i
            return -1

        def in_sel(x, y):
            s = st["sel"]
            return bool(s) and s["x"] <= x <= s["x"] + s["w"] and \
                s["y"] <= y <= s["y"] + s["h"]

        def resize_sel(s, i, x, y):
            x0, y0, x1, y1 = s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"]
            if i in (0, 6, 7):
                x0 = x
            if i in (0, 1, 2):
                y0 = y
            if i in (2, 3, 4):
                x1 = x
            if i in (4, 5, 6):
                y1 = y
            nx, ny = min(x0, x1), min(y0, y1)
            nw, nh = max(8, abs(x1 - x0)), max(8, abs(y1 - y0))
            nx = max(0, min(nx, vw - nw))
            ny = max(0, min(ny, vh - nh))
            return {"x": nx, "y": ny, "w": nw, "h": nh}

        def on_press(e):
            if st.get("sensitive_confirm"):
                return
            flush_text_prompt()          # 正在输入的文字先落盘，绝不静默丢
            act, kind, _bbox = hit_toolbar(e.x, e.y)
            if kind == "bar":
                if st.get("tool") == "color":
                    hide_color_picker()
                return                   # 工具条底色/分隔缝：吞掉，别开始新框选
            if act:
                if kind != "tool" and st.get("tool") == "color":
                    hide_color_picker()
                if kind == "tool":
                    prev = st.get("tool")
                    deselect_annot()
                    if prev == act:      # 再点一次 = 取消选中（回到只浏览）
                        st["tool"] = None
                        st["color_tool"] = None
                    else:
                        st["tool"] = act
                        st["color_tool"] = act
                    if prev == "color" and st.get("tool") != "color":
                        leave_color_mode()
                    if st.get("tool") == "color":
                        enter_color_mode()
                    layout_toolbar()
                elif kind == "chip":
                    color = act.split(":")[1]
                    i = st.get("sel_annot")
                    if i is not None and 0 <= i < len(st["annots"]):
                        a = st["annots"][i]
                        t = a.get("type")
                        if t:
                            recolor_annot(a, color)
                            st["colors"][t] = color
                    else:
                        st["colors"][st.get("tool")
                                     or st.get("color_tool") or "rect"] = color
                    layout_toolbar()
                elif kind == "size":
                    raw = act.split(":", 1)[1]
                    value = int(raw)
                    if act.startswith("width:"):
                        apply_stroke(value)
                    elif act.startswith("brush:"):
                        apply_brush(value)
                    else:
                        apply_text_size(value)
                    layout_toolbar()
                else:
                    deselect_annot()
                    on_action(act)
                return
            if st.get("tool") == "color":
                # 取色模式优先于框选/移动：屏幕任意位置单击都是一次取色
                pick_color_at(e.x, e.y, css=bool(e.state & 0x1))
                return
            win = (snip_windows.window_at(win_candidates, e.x, e.y)
                   if st["sel"] is None else None)
            if win:
                # 按下时锁定快选目标：短点击选中区域，拖开则自由框选。
                st["mode"] = ("window", win, e.x, e.y)
                st["anchor"] = (e.x, e.y)
                return
            i = handle_at(e.x, e.y)
            if i >= 0:
                deselect_annot()
                st["mode"] = ("resize", i)
                st["anchor"] = (e.x, e.y)
                layout_toolbar()
                return
            if in_sel(e.x, e.y):
                hit = annot_hit(st["annots"], e.x, e.y)
                if hit >= 0:
                    # 标注点选优先于画新标注（微信手感）：命中即选中、拖动即移动；
                    # 描边类只认边线，圈内空白照常画新标注。马赛克不参与命中。
                    select_annot(hit)
                    st["mode"] = ("move_annot", e.x, e.y)
                    st["move_base"] = annot_snapshot(st["annots"][hit])
                    return
                if st["tool"]:
                    deselect_annot()
                    canvas.configure(cursor="crosshair")
                    start_draw(e.x, e.y)
                    return
            deselect_annot()
            if in_sel(e.x, e.y):
                # 记下按下点 (e.x,e.y) 与按下时的选区原点——move 全程以这两点做
                # 绝对定位，绝不把增量累加到当前位置（否则选区越拖越快、不跟鼠标）
                s0 = st["sel"]
                st["mode"] = ("move", e.x, e.y, s0["x"], s0["y"])
            else:
                hide_window_hover()
                hide_hint()
                st["mode"] = ("new",)
                st["sel"] = {"x": e.x, "y": e.y, "w": 0, "h": 0}
            st["anchor"] = (e.x, e.y)
            layout_toolbar()

        def shift_annots(dx, dy):
            for a in st["annots"]:
                shift_annot(a, dx, dy)
                for it in a["items"]:
                    canvas.move(it, dx, dy)

        def on_drag(e):
            mode = st["mode"]
            if not mode:
                if st["tool"] and st["draw_start"]:
                    move_draw(e.x, e.y, shift=bool(getattr(e, "state", 0) & 0x1))
                return
            if mode[0] == "window":
                win, px, py = mode[1], mode[2], mode[3]
                if abs(e.x - px) <= 4 and abs(e.y - py) <= 4:
                    return
                # 在窗口上按下后拖开＝放弃整窗快选，回到自由框选
                st["mode"] = ("new",)
                st["anchor"] = (px, py)
                st["sel"] = {"x": min(px, e.x), "y": min(py, e.y),
                             "w": abs(e.x - px), "h": abs(e.y - py)}
                hide_window_hover()
                hide_hint()
                selection_refresh.request()
                return
            if mode[0] == "new":
                x0, y0 = st["anchor"]
                s = {"x": min(x0, e.x), "y": min(y0, e.y),
                     "w": abs(e.x - x0), "h": abs(e.y - y0)}
                st["sel"] = s
                selection_refresh.request()
            elif mode[0] == "move_annot":
                i = st["sel_annot"]
                if i is None or not (0 <= i < len(st["annots"])):
                    return
                a = st["annots"][i]
                annot_move_to(a, st["move_base"], e.x - mode[1], e.y - mode[2])
                sync_annot_canvas(a)
                update_sel_box()
            elif mode[0] == "move":
                s = st["sel"]
                # 绝对定位：新位置 = 按下时原点 + (当前指针 − 按下点)。
                # 曾经写成 s["x"] + (e.x − mode[1])——s["x"] 本身已被上次事件
                # 更新过，整段增量反复累加，选区会甩开鼠标越跑越偏（真 bug）
                nx = _drag_target(mode[3], mode[1], e.x, s["w"], vw)
                ny = _drag_target(mode[4], mode[2], e.y, s["h"], vh)
                dx, dy = nx - s["x"], ny - s["y"]
                if dx == 0 and dy == 0:
                    return
                s["x"], s["y"] = nx, ny
                shift_annots(dx, dy)
                selection_refresh.request()
            elif mode[0] == "resize":
                resized = resize_sel(st["sel"], mode[1], e.x, e.y)
                if resized == st["sel"]:
                    return
                st["sel"] = resized
                selection_refresh.request()

        def on_release(e):
            if st["draw_start"]:
                commit_draw(e.x, e.y, shift=bool(getattr(e, "state", 0) & 0x1))
                st["draw_start"] = None
                return
            mode = st["mode"]
            if mode and mode[0] in ("new", "move", "resize"):
                # 最后一条 Motion 可能被合并；以松手坐标更新后立即刷新。
                on_drag(e)
                selection_refresh.flush()
            st["mode"] = None
            st["move_base"] = None
            if mode and mode[0] in ("new", "move", "resize"):
                layout_toolbar()
            if mode and mode[0] == "window":
                win = mode[1]
                st["sel"] = {"x": win["x"], "y": win["y"],
                             "w": win["w"], "h": win["h"]}
                hide_window_hover()
                hide_hint()
                update_selection()
                refresh_spotlight(force=True)
                return
            if mode and mode[0] == "new":
                s = st["sel"]
                if s["w"] < 4 or s["h"] < 4:
                    st["sel"] = None
                    update_selection()
            refresh_spotlight(force=True)

        def show_tooltip(act, kind, bbox):
            """图标按钮悬停提示：深色圆角气泡浮在按钮上方（色板不提示）。"""
            if kind == "chip" or not bbox:
                hide_tooltip()
                return
            label = _SNIP_LABELS.get(act, "")
            if not label:
                hide_tooltip()
                return
            if tb_items.get("tip_act") == act and tb_items.get("tip"):
                return
            hide_tooltip()
            bx0, bx1, by0, by1 = bbox
            img = snip_toolbar.render_tooltip(label, ui_scale)
            ph = ImageTk.PhotoImage(img, master=root)
            tw, th = img.size
            cx = (bx0 + bx1) / 2
            ty_pos = by0 - th - 6 if by0 > th + 14 else by1 + 6
            tx_pos = min(max(4, cx - tw / 2), vw - tw - 4)
            tid = canvas.create_image(tx_pos, ty_pos, image=ph, anchor="nw")
            canvas.tag_raise(tid)
            tb_items["tip"] = tid
            tb_items["tip_ph"] = ph
            tb_items["tip_act"] = act

        def hide_tooltip():
            if tb_items.get("tip"):
                canvas.delete(tb_items["tip"])
            tb_items["tip"], tb_items["tip_act"] = None, None
            tb_items["tip_ph"] = None

        def on_motion(e):
            act, kind, bbox = hit_toolbar(e.x, e.y)
            update_brush_ring(
                e.x, e.y,
                bool(st.get("tool") == "mosaic" and in_sel(e.x, e.y)
                     and not act and kind != "bar"))
            if kind == "bar":
                canvas.configure(cursor="arrow")
                if st.get("hover") is not None:
                    st["hover"] = None
                    layout_toolbar()
                hide_tooltip()
                if st.get("tool") == "color":
                    hide_color_picker()
                return
            if act:
                canvas.configure(cursor="hand2")
                if st.get("hover") != act:
                    st["hover"] = act
                    layout_toolbar()
                if kind in ("chip", "size"):
                    hide_tooltip()
                else:
                    show_tooltip(act, kind, bbox)
                if st.get("tool") == "color":
                    hide_color_picker()
                return
            if st.get("tool") == "color":
                hide_window_hover()
                if st.get("hover") is not None:
                    st["hover"] = None
                    layout_toolbar()
                hide_tooltip()
                cancel_picker_toast()       # 移动即恢复常驻预览，别停在「已复制」
                canvas.configure(cursor="crosshair")
                show_color_picker(e.x, e.y)
                return
            if st.get("sel") is None:
                update_window_hover(e.x, e.y)
                canvas.configure(cursor="hand2" if st.get("hover_win") else "crosshair")
                return
            hide_window_hover()
            hide_hint()
            if st.get("hover") is not None:
                st["hover"] = None
                layout_toolbar()
            hide_tooltip()
            if in_sel(e.x, e.y) and annot_hit(st["annots"], e.x, e.y) >= 0:
                canvas.configure(cursor="fleur")   # 悬停标注：提示可拖动
                return
            if st["tool"] and in_sel(e.x, e.y):
                canvas.configure(cursor="crosshair")
                return
            i = handle_at(e.x, e.y)
            if i >= 0:
                canvas.configure(cursor=_HANDLE_CURSORS[i])
            elif in_sel(e.x, e.y):
                canvas.configure(cursor="fleur")
            else:
                canvas.configure(cursor="crosshair")

        def on_double(e):
            """双击已有文字 = 就地再编辑（微信同款）。

            双击第二下只触发 <Double-Button-1>、不会再走 on_press（同 bindtag
            最具体的序列独占，实测确认）——所以编辑器不会被 flush_text_prompt
            秒提交，可以放心在 press 里落盘。"""
            if st.get("tool") == "color":
                return
            hit = annot_hit(st["annots"], e.x, e.y) if in_sel(e.x, e.y) else -1
            if hit >= 0 and st["annots"][hit]["type"] == "text":
                a = st["annots"][hit]
                select_annot(hit)
                open_text_editor(a["x"], a["y"], annot=a)

        def on_delete(_e=None):
            """Delete/Backspace 删除选中标注。"""
            i = st.get("sel_annot")
            if i is not None and 0 <= i < len(st["annots"]):
                remove_annot(st["annots"][i])

        def on_cancel(_e=None):
            if st.get("sensitive_confirm"):
                st["sensitive_confirm"](False)
                return "break"
            flush_text_prompt()          # 失焦语义一致：点别处落盘的文字不随取消丢
            if exit_color_mode():
                return                   # 第一段 Esc 只退出取色，再按才关遮罩
            finish({"ok": False, "cancelled": True})

        def on_right_click(_e=None):
            # 右键保持「一键取消」的老手感，不跟着 Esc 走两段式
            flush_text_prompt()
            finish({"ok": False, "cancelled": True})

        def _hotkey_undo(_e=None):
            if st.get("text_prompt"):
                return
            do_undo()

        def _hotkey_redo(_e=None):
            if st.get("text_prompt"):
                return
            do_redo()

        def _hotkey_copy(_e=None):
            if st.get("text_prompt") or not has_sel() or st.get("tool") == "color":
                return
            export_selection()

        def _hotkey_save(_e=None):
            if st.get("text_prompt") or not has_sel():
                return
            export_selection(save=True)

        def _nudge_sel(dx: int, dy: int):
            if st.get("text_prompt") or not has_sel():
                return
            res = _snip_prefs.nudge_selection(st["sel"], dx, dy, vw, vh)
            if not res:
                return
            st["sel"], rdx, rdy = res
            shift_annots(rdx, rdy)
            selection_refresh.request()

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        canvas.bind("<Double-Button-1>", on_double)
        canvas.bind("<Motion>", on_motion)
        canvas.bind("<Button-3>", on_right_click)
        root.bind("<Escape>", on_cancel)
        root.bind("<Return>", lambda _e: st["sensitive_confirm"](True)
                  if st.get("sensitive_confirm") else None)
        root.bind("<KeyPress-c>", on_key_color)
        root.bind("<KeyPress-C>", on_key_color)
        root.bind("<Control-z>", _hotkey_undo)
        root.bind("<Control-Z>", _hotkey_undo)
        root.bind("<Control-y>", _hotkey_redo)
        root.bind("<Control-Y>", _hotkey_redo)
        root.bind("<Control-Shift-z>", _hotkey_redo)
        root.bind("<Control-Shift-Z>", _hotkey_redo)
        root.bind("<Control-c>", _hotkey_copy)
        root.bind("<Control-C>", _hotkey_copy)
        root.bind("<Control-s>", _hotkey_save)
        root.bind("<Control-S>", _hotkey_save)
        root.bind("<Left>", lambda _e: _nudge_sel(-1, 0))
        root.bind("<Right>", lambda _e: _nudge_sel(1, 0))
        root.bind("<Up>", lambda _e: _nudge_sel(0, -1))
        root.bind("<Down>", lambda _e: _nudge_sel(0, 1))
        root.bind("<Shift-Left>", lambda _e: _nudge_sel(-10, 0))
        root.bind("<Shift-Right>", lambda _e: _nudge_sel(10, 0))
        root.bind("<Shift-Up>", lambda _e: _nudge_sel(0, -10))
        root.bind("<Shift-Down>", lambda _e: _nudge_sel(0, 10))
        root.bind("<Delete>", on_delete)
        root.bind("<BackSpace>", on_delete)
        show_hint()

        def prime_window_hover():
            if (session["stop"].is_set() or st["sel"] is not None
                    or st["mode"] or st["tool"] == "color"):
                return
            try:
                px, py = root.winfo_pointerxy()
            except tk.TclError:
                log.debug("无法读取截图初始指针位置，等待鼠标移动", exc_info=True)
                return
            px, py = px - vx, py - vy
            if 0 <= px < vw and 0 <= py < vh:
                update_window_hover(px, py)

        def _shown():
            if session["stop"].is_set():
                return
            root.deiconify()
            root.lift()
            root.attributes("-topmost", True)
            root.focus_force()
            loop.shown = True
            log.info("框选遮罩：窗口已显示，等待框选（耗时 %.0f ms）",
                     (time.perf_counter() - started) * 1000)
            # 首帧先画出遮罩，窗口快选亮块在下一轮空闲时再准备。
            root.after_idle(prime_window_hover)
            root.after(50, retry_focus)

        def retry_focus():
            # 全屏游戏/控制台可能在首次映射时抢走焦点。
            if root.focus_displayof() is None:
                root.lift()
                root.attributes("-topmost", True)
                root.focus_force()

        def release_tk_refs():
            """断开 Tk 引用环，并在本线程把解释器回收掉。

            Tk 的控件/绑定/闭包很容易形成引用环；文字编辑器再把
            (win, entry, commit) 挂进 st、commit 闭包又引用 st，就是典型一环。
            root.destroy() 只删 Tcl 命令，不保证 Python 环都断干净。环若被
            主线程的 cycle GC 回收，_tkinter 就在非创建线程里 dealloc Tcl
            解释器，Tcl_AsyncDelete 直接 panic、进程 0x80000003 闪退（崩溃
            dump 落在 tcl86t!Tcl_PanicVA）——2026-10 真实故障，必须在截图
            线程收干净。
            """
            try:
                selection_refresh.cancel()
            except tk.TclError:
                log.debug("选区刷新计时器已停止", exc_info=True)
            stop_translate_glow()
            pr = st.get("text_prompt")
            st["text_prompt"] = None
            if pr:
                try:
                    if pr[0].winfo_exists():
                        pr[0].destroy()
                except tk.TclError:
                    log.debug("文字编辑窗已随遮罩销毁", exc_info=True)
            cancel_picker_toast()
            pick_items.update(after=None, rgb=None, pos=None)
            st.update(panel=None, sensitive_confirm=None, mosaic=None, draw_item=None, draw_ph=None,
                      pen_pts=None, pen_preview=None, spot_item=None, spot_ph=None,
                      annots=[], bright_ph=None, brush_ring=None,
                      sel=None, hover_win=None, sel_annot=None, sel_box=None)
            # 先清画布项再放掉 PhotoImage 引用：canvas 项还引用着 Tcl 图片时
            # 直接置 None，后续任何 itemconfig 都会报 image doesn't exist。
            try:
                canvas.delete("all")
            except tk.TclError:
                log.debug("画布已随遮罩销毁", exc_info=True)
            selection_preview.clear()
            win_ph["ph"] = None
            tb_items.update(items=[], btns=[], key=None, tip=None, tip_act=None,
                            tip_ph=None, ph=None, img=None, img_key=None,
                            bar=None)
            tb_cache.update(key=None, tb=None)

        def on_destroy(event):
            # 长截图和文字编辑器也会销毁子窗，只有根窗消失才停止整次框选。
            if event.widget is root:
                session["stop"].set()

        try:
            del self._initializing.root
            # 搭建期间可能已被再次呼出：这时绝不显示，直接把窗口收干净
            if session["stop"].is_set() or not _snip_is_current(session):
                log.info("框选遮罩：呼出已被更新的会话取代，跳过显示")
            else:
                root.bind("<Destroy>", on_destroy)
                root.protocol("WM_DELETE_WINDOW", on_right_click)
                root.after_idle(_shown)
                loop.run(root, session["stop"])
        finally:
            try:
                if not loop.closed:
                    finish({"ok": False, "cancelled": True})
            except Exception:
                log.exception("截图取消失败，强制收尾遮罩")
            # poll 与收尾都在本线程，只有一个能取走结果。Future 同时覆盖
            # 「刚完成但尚未派发」和「关窗后才完成」两种时序。
            pending = st.pop("pending_ocr", None)
            if pending is not None:
                reply, deliver = pending
                reply.add_done_callback(deliver)
            try:
                release_tk_refs()
            except Exception:
                log.exception("释放 Tk 引用失败（继续销毁遮罩）")
            _destroy_snip_root(root, log)
            gc.collect()
        return result


def _copy_text_clipboard(text: str) -> bool:
    """文字进系统剪贴板。原生直写（clipboard.write_text），不起 PowerShell
    子进程——shell 启动 0.5~1.5s，识字窗的「复制文字」会跟着卡。"""
    if not text:
        return False
    from .. import clipboard
    try:
        if clipboard.write_text(text):
            return True
        log.warning("复制文字失败：剪贴板写入未成功")
        return False
    except Exception as e:
        log.warning("复制文字失败：%s", e)
        return False


def root_screen_w():
    try:
        import ctypes
        return ctypes.windll.user32.GetSystemMetrics(0)
    except Exception:
        return 1920


def root_screen_h():
    try:
        import ctypes
        return ctypes.windll.user32.GetSystemMetrics(1)
    except Exception:
        return 1080


def _img_bytes(img) -> bytes:
    from .snip_scroll_compose import encode_frame
    return encode_frame(img)


def _ps_quote(path: str) -> str:
    """路径内联进 -Command 单引号字符串。不能用 $args 传：-Command 会把
    后续参数拼进命令文本，$args 恒为空、路径成悬空 token 直接解析报错。"""
    return "'" + path.replace("'", "''") + "'"


def _copy_scroll_image(img, *, png):
    # 长截图已有保留预览与重试机制，不在后台偷偷多写一份大图。
    from .. import clipboard
    return clipboard.write_image(img, png=png)


def _copy_image_clipboard(img, *, png=None) -> bool | str:
    """Windows：图片写入系统剪贴板（原生直写 CF_DIB + "PNG" 双格式，clipboard.write_image）。

    不起 PowerShell 子进程：截图确认卡的那 ~1s 就是 powershell.exe 启动 +
    加载 WinForms/Drawing（实测热启动 0.5s+，冷启动 1s+），且它阻塞 Tk 主线程。
    失败则保存文件兜底，绝不让截图静默丢失。"""
    from .. import clipboard
    options = {} if png is None else {"png": png}
    try:
        if clipboard.write_image(img, **options):
            return True
        log.warning("剪贴板写入失败，改存图片文件")
    except Exception as e:
        log.warning("写剪贴板异常：%s", e)
    try:
        return _save_image_file(img, **options)
    except Exception:
        log.exception("剪贴板不可用且存文件也失败")
    return False


def _save_image_file(img, *, png=None) -> str:
    import datetime as _dt
    from pathlib import Path as _P
    pics = _P.home() / "Pictures" / "Daymark"
    pics.mkdir(parents=True, exist_ok=True)
    from uuid import uuid4
    from .snip_save import write_screenshot_png
    name = f"snip-{_dt.datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:10]}.png"
    path = pics / name
    write_screenshot_png(path, png if png is not None else _img_bytes(img))
    return str(path)
