"""截图 OCR 与桌面钉图。

- capture_screen：Pillow ImageGrab 截屏
- ocr_image：rapidocr → winocr → pytesseract → Windows.Media.Ocr(PS) 依次尝试
  （Windows.Media.Ocr 在部分机器上引擎可建但识别恒为空，只作兜底）
- pin_image：置顶悬浮窗显示截图（tkinter）
- SnipTool：微信式自由截图——全屏压暗、亮区框选、8 手柄缩放、区内拖动、
  悬浮工具条（标注/撤销/钉住/识字/保存/完成/关闭）
- 识字结果窗：desktop GUI 注入的 antd 小窗优先（desktop_ocr_panel），
  pywebview 缺席/打开失败时回退 Tk 面板（_show_result_panel_tk）
"""
from __future__ import annotations

import base64
import io
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time

from .ocr_text import normalize_ocr_text
from .snip_annot import (
    MOSAIC_BRUSH, TEXT_FONT_PX, annot_bbox, annot_hit, annot_move_to,
    annot_snapshot, shift_annot, text_commit_action, text_line_px, text_width)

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
    except Exception:
        pass
    try:
        import winocr  # noqa: F401
        engines.append("winocr")
    except Exception:
        pass
    try:
        import pytesseract  # noqa: F401
        engines.append("pytesseract")
    except Exception:
        pass
    if sys.platform.startswith("win"):
        engines.append("windows-media-ocr")
    return {"available": bool(engines), "engines": engines, "platform": sys.platform}


def _ocr_rapidocr(png: bytes) -> str:
    """PaddleOCR 模型 + onnxruntime，离线本地识别，中英效果远好于系统引擎。"""
    from rapidocr_onnxruntime import RapidOCR
    global _rapid_ocr
    with _rapid_lock:
        if _rapid_ocr is None:
            # 限 4 线程：不设就是 onnxruntime 默认吃满全部核心，
            # 屏幕记忆后台 OCR 会把整机 CPU 打到 90%+（单帧全屏识别数秒）
            _rapid_ocr = RapidOCR(intra_op_num_threads=4)
    import numpy as np
    from PIL import Image
    img = Image.open(io.BytesIO(png)).convert("RGB")
    arr = np.asarray(img)[:, :, ::-1]          # RGB → BGR（cv2 口径）
    with _rapid_lock:
        result, _elapse = _rapid_ocr(arr)
    if not result:
        return ""
    return "\n".join(str(line[1]) for line in result if len(line) > 1).strip()


_rapid_ocr = None
# 屏幕记忆的后台 OCR 线程与截图 OCR 的请求线程共用一个引擎实例，
# onnxruntime 推理不保证并发安全：所有调用串行过这把锁
_rapid_lock = threading.Lock()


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


def pin_image(png: bytes, title: str = "截图钉住") -> dict:
    try:
        import tkinter as tk
        from PIL import Image, ImageTk
    except ImportError as e:
        raise OcrError(f"钉图需要 tkinter 与 Pillow：{e}", 400) from e

    img = Image.open(io.BytesIO(png))
    try:
        import ctypes
        user32 = ctypes.windll.user32
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    except Exception:
        sw, sh = 1920, 1080
    max_w, max_h = int(sw * 0.45), int(sh * 0.6)
    w, h = img.size
    scale = min(1.0, max_w / max(w, 1), max_h / max(h, 1))
    if scale < 1.0:
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)

    def _open():
        import gc
        root = tk.Tk()
        try:
            root.title(title)
            # 无边框钉图：只留图片本体（微信钉图同款）。关闭走双击/右键/Esc
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.resizable(False, False)
            ph = ImageTk.PhotoImage(img, master=root)
            lbl = tk.Label(root, image=ph, cursor="fleur",
                           highlightthickness=1, highlightbackground="#3a3f4b",
                           highlightcolor="#3a3f4b")
            lbl.image = ph
            lbl.pack()

            def start(e):
                root._dx, root._dy = e.x, e.y

            def drag(e):
                x = root.winfo_x() + (e.x - getattr(root, "_dx", 0))
                y = root.winfo_y() + (e.y - getattr(root, "_dy", 0))
                root.geometry(f"+{x}+{y}")

            lbl.bind("<Button-1>", start)
            lbl.bind("<B1-Motion>", drag)
            lbl.bind("<Double-Button-1>", lambda e: root.destroy())
            lbl.bind("<Button-3>", lambda e: root.destroy())
            root.bind("<Escape>", lambda e: root.destroy())
            with _pin_lock:
                _pin_windows.append(root)

            def _ready():
                # 无边框窗不进任务栏，也常抢不到焦点——显式置顶抢焦，Esc 才有靶子
                root.lift()
                root.focus_force()
                lbl.focus_set()
            root.after(50, _ready)
            root.mainloop()
        finally:
            with _pin_lock:
                try:
                    _pin_windows.remove(root)
                except ValueError:
                    pass
            try:
                root.destroy()
            except tk.TclError:
                log.debug("钉图已销毁，跳过重复 destroy", exc_info=True)
            lbl = ph = None
            # 与截图遮罩同一条纪律：Tk 控件/绑定容易残留 Python 引用环，必须
            # 在创建它的本线程回收；留给别的线程 → Tcl_AsyncDelete → 进程闪退。
            gc.collect()

    threading.Thread(target=_open, name="vigil-pin", daemon=True).start()
    return {"ok": True, "w": img.size[0], "h": img.size[1]}


def close_all_pins() -> dict:
    with _pin_lock:
        wins = list(_pin_windows)
        _pin_windows.clear()
    for w in wins:
        try:
            w.after(0, w.destroy)
        except Exception:
            pass
    return {"ok": True, "closed": len(wins)}


# ============================ 微信式自由截图 ============================

_snip_lock = threading.Lock()      # 全屏遮罩全局只允许一个（热键与 API 共用）

_SNIP_BORDER = "#10b981"
# 参考主流截图工具：白/灰/红/黄/绿/蓝/黑/粉，白与黑在浅色/深色内容上都能用
_SNIP_COLORS = ["#ffffff", "#9aa0a6", "#e5484d", "#f5b609",
                "#22c55e", "#3b82f6", "#1f2328", "#f472b6"]
_SNIP_DEFAULT_COLOR = "#e5484d"
_SNIP_TEXT_SIZES = [("小", 14), ("中", 18), ("大", 26)]
_SNIP_TEXT_SIZE = 18
_SNIP_FONT = "Microsoft YaHei UI"
MOSAIC_BLOCK = 10          # 马赛克像素块边长（预览与导出同口径）

_SNIP_TOOLS = [("矩形", "rect"), ("椭圆", "ellipse"), ("箭头", "arrow"),
               ("画笔", "pen"), ("马赛克", "mosaic"), ("文字", "text")]
_SNIP_ACTIONS = [("撤销", "undo"), ("钉住", "pin"), ("识字", "ocr"),
                 ("保存", "save"), ("关闭", "close"), ("确认", "done")]

_HANDLE_CURSORS = ["top_left_corner", "top_side", "top_right_corner", "right_side",
                   "bottom_right_corner", "bottom_side", "bottom_left_corner", "left_side"]

_SNIP_LABELS = {act: label for label, act in _SNIP_TOOLS + _SNIP_ACTIONS}

# ---------- 识别结果窗：日迹设计令牌（对齐 frontend/src/styles/base.css） ----------
# 面板悬浮在压暗截图上，取 [data-theme="dark"] 令牌；改色两处一起改
# （契约测试锁定，见 tests/test_ocr_tools.py::OcrPanelDesignTokenTest）。
_PN_CARD = "#171a21"           # --card
_PN_BORDER = "#2a2f3a"         # --border
_PN_TEXT = "#e8eaed"           # --text
_PN_TEXT2 = "#b0b6c1"          # --text2
_PN_TEXT3 = "#7d8590"          # --text3
_PN_PRIMARY = "#3b82f6"        # --primary
_PN_PRIMARY_HOVER = "#60a5fa"  # --primary-hover
_PN_HOVER = "#222733"          # --hover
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


def set_panel_opener(fn):
    """注入识别结果窗打开器（桌面端用，见 desktop_ocr_panel.open_ocr_panel）。

    签名 fn(text, err, geom) -> 句柄（有 close()）或 None（打开失败）。
    geom = {"x","y","w","h","parent"}：x/y 已折算屏幕坐标（含虚拟屏原点）。
    浏览器/CLI 模式不注入，识字面板自动走 Tk 兜底。"""
    global _panel_opener
    _panel_opener = fn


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
            log.exception("antd 识别结果窗打开失败，回退 Tk 面板")
    try:
        _show_result_panel_tk(text, err, geom)
        log.info("识别结果窗：Tk 兜底面板已创建")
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

        def work():
            out, err = run_translate(src)

            def done():
                if not win.winfo_exists():
                    return
                b_translate.configure(state="normal", text="翻译")
                if err:
                    status.configure(text=err)   # 失败必须留痕，不许静默
                    return
                txt.insert("end", "\n\n——— 译文 ——\n" + out)
                status.configure(text="译文已追加在末尾 · Ctrl+A 全选可整体复制")

            try:
                win.after(0, done)
            except Exception:
                pass   # 窗口已销毁，翻译结果丢弃（关闭即结束，不是失败）

        threading.Thread(target=work, name="vigil-ocr-trans",
                         daemon=True).start()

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

    content = text if text else (f"[识别失败] {err}" if err else "未识别到文字")
    txt.insert("1.0", content)
    if not text:   # 失败/空态走次级文字色，语义同前端 placeholder
        txt.tag_add("dim", "1.0", "end")
        txt.tag_config("dim", foreground=_PN_TEXT3)
    txt.focus_force()


def _ensure_dpi_aware():
    """tk 坐标必须与 ImageGrab 的物理像素对齐，先抢 DPI 感知（已设置则静默跳过）。"""
    if not sys.platform.startswith("win"):
        return
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
    except Exception:
        pass


def _virtual_origin():
    try:
        import ctypes
        u = ctypes.windll.user32
        return u.GetSystemMetrics(76), u.GetSystemMetrics(77)   # SM_X/YVIRTUALSCREEN
    except Exception:
        return 0, 0


def _render_annotations(img, annots: list, ox: int, oy: int):
    """把画布上的标注烙进成图。annots 坐标为屏幕坐标，ox/oy 为裁剪原点。"""
    from PIL import Image, ImageDraw, ImageFont
    src = img.convert("RGB")
    out = src.copy()
    d = ImageDraw.Draw(out)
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
        t, c = a["type"], a.get("color", "#e5484d")
        if t == "rect":
            d.rectangle([a["x0"] - ox, a["y0"] - oy, a["x1"] - ox, a["y1"] - oy],
                        outline=c, width=3)
        elif t == "ellipse":
            d.ellipse([a["x0"] - ox, a["y0"] - oy, a["x1"] - ox, a["y1"] - oy],
                      outline=c, width=3)
        elif t == "arrow":
            x0, y0, x1, y1 = a["x0"] - ox, a["y0"] - oy, a["x1"] - ox, a["y1"] - oy
            d.line([x0, y0, x1, y1], fill=c, width=3)
            import math
            ang = math.atan2(y1 - y0, x1 - x0)
            L, spread = 16, 0.5
            pts = [(x1, y1),
                   (x1 - L * math.cos(ang - spread), y1 - L * math.sin(ang - spread)),
                   (x1 - L * math.cos(ang + spread), y1 - L * math.sin(ang + spread))]
            d.polygon(pts, fill=c)
        elif t == "pen":
            pts = [(x - ox, y - oy) for x, y in a["pts"]]
            if len(pts) > 1:
                d.line(pts, fill=c, width=3, joint="curve")
        elif t == "mosaic":
            pts = [(x - ox, y - oy) for x, y in (a.get("pts") or [])]
            if pts:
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
        elif t == "text":
            d.text((a["x"] - ox, a["y"] - oy), a.get("text", ""), fill=c,
                   font=text_font(a.get("size")))
    return out


def _drag_target(base, press, cur, extent, limit):
    """拖动位移的绝对算法：新位置 = base + (cur − press)，再钳进 [0, limit−extent]。

    base/press 必须是「按下那一刻」记录的值，不随拖动更新——这样每个事件
    都从同一个基准算，拖多远走多远；若把增量累加到当前位置，选区会甩开
    鼠标越跑越偏。"""
    return max(0, min(base + cur - press, limit - extent))


class SnipTool:
    """微信式自由截图。

    全屏展示截图 → 外侧压暗、框选区保持高亮 → 8 手柄缩放、区内拖动移位、
    区外拖拽重选 → 选区旁悬浮工具条：矩形/椭圆/箭头/画笔/马赛克/文字/撤销 +
    钉住/识字/保存/完成/关闭。标注随导出烙进成图。Esc/右键取消。

    标注编辑对齐微信：点标注选中（虚线框）、拖动移动、Delete/Backspace 删除；
    文字点击别处即提交、Enter 提交、Esc 才丢弃、双击已有文字就地再编辑。
    几何判定（命中/包围盒/位移/文字收尾策略）在 snip_annot.py 纯函数里。
    """

    def __init__(self):
        self._lock = threading.Lock()   # 兼容旧字段；互斥实际用模块级 _snip_lock

    def show(self):
        """热键入口：立即返回，截图流程在后台线程跑。"""
        if not _snip_lock.acquire(blocking=False):
            log.info("截图框选已在进行中，忽略本次热键/呼出")
            return
        threading.Thread(target=self._run, args=(None, None),
                         name="vigil-snip", daemon=True).start()

    def show_and_wait(self, timeout: float = 300) -> dict:
        """API 入口：阻塞到用户完成/取消。{ok,png} / {cancelled} / {timeout} / {busy}。"""
        if not _snip_lock.acquire(blocking=False):
            return {"ok": False, "busy": True}
        done = threading.Event()
        holder = {}
        threading.Thread(target=self._run, args=(holder, done),
                         name="vigil-snip", daemon=True).start()
        if not done.wait(timeout):
            return {"ok": False, "timeout": True}
        return holder.get("result") or {"ok": False, "cancelled": True}

    def _run(self, holder, done):
        try:
            result = self._snip_overlay()
            if holder is not None:
                holder["result"] = result
        except Exception:
            log.exception("截图失败")
            if holder is not None:
                holder["result"] = {"ok": False, "cancelled": True}
        finally:
            _snip_lock.release()
            if done is not None:
                done.set()

    # ---------- 主遮罩 ----------

    def _snip_overlay(self) -> dict:
        import gc
        import tkinter as tk
        from PIL import Image, ImageDraw, ImageEnhance, ImageGrab, ImageTk

        from . import snip_toolbar, snip_windows

        _ensure_dpi_aware()
        ui_scale = snip_toolbar.dpi_scale()
        full = ImageGrab.grab(all_screens=True)
        vx, vy = _virtual_origin()
        vw, vh = full.size
        # 必须在创建遮罩前枚举：遮罩是全屏置顶窗口，WindowFromPoint 永远命中自己
        win_candidates = snip_windows.window_candidates(vx, vy, vw, vh)
        dim = ImageEnhance.Brightness(full).enhance(0.45)
        log.info("框选遮罩：截屏就绪 %sx%s（虚拟屏原点 %s,%s，窗口候选 %d 个）",
                 vw, vh, vx, vy, len(win_candidates))
        result = {"ok": False, "cancelled": True}

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.geometry(f"{vw}x{vh}+{vx}+{vy}")
        root.configure(bg="black")
        canvas = tk.Canvas(root, width=vw, height=vh, bg="black",
                           highlightthickness=0, bd=0, cursor="crosshair")
        canvas.pack(fill="both", expand=True)

        dim_ph = ImageTk.PhotoImage(dim, master=root)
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
        hint_text = canvas.create_text(0, 0, text="", fill="#e8eaed", anchor="nw",
                                       font=(_SNIP_FONT, 10), state="hidden")
        win_ph = {"ph": None}
        tb_items = {"items": [], "btns": [], "key": None,
                    "tip": None, "tip_act": None,
                    "ph": None, "img": None, "img_key": None,
                    "tip_ph": None, "bar": None}   # 画布元素 / 布局签名 / 悬停提示
        tb_cache = {"key": None, "tb": None}

        # 每个工具各自记颜色：文字/箭头/矩形互不影响（选中已有标注时色板
        # 改的是那条标注，同时记回该工具的下次默认色）
        st = {"sel": None, "mode": None, "anchor": None, "tool": None,
              "colors": {"rect": _SNIP_DEFAULT_COLOR, "ellipse": "#f5b609",
                         "arrow": "#3b82f6", "pen": _SNIP_DEFAULT_COLOR,
                         "mosaic": _SNIP_DEFAULT_COLOR,
                         "text": _SNIP_DEFAULT_COLOR},
              "color_tool": "rect", "text_size": _SNIP_TEXT_SIZE,
              "annots": [], "draw_start": None,
              "draw_item": None, "pen_pts": None, "ocr_busy": False,
              "bright_ph": None, "panel": None,   # panel=识别结果窗句柄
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

        def toolbar_context():
            """双行工具条第二行显示什么：文字=字号+色板，其它可着色=色板。"""
            i = st.get("sel_annot")
            if i is not None and 0 <= i < len(st["annots"]):
                t = st["annots"][i].get("type")
                if t == "text":
                    return "text"
                return "none" if t == "mosaic" else "color"
            t = st.get("tool") or st.get("color_tool") or "rect"
            if t == "text":
                return "text"
            return "none" if t == "mosaic" else "color"

        # ---------- 窗口快选（悬停高亮，单击截整窗） ----------

        # 字体只用「字体描述 + 显式 root 的 Tcl font 命令」测量：tkfont.Font
        # 会创建具名字体对象，它的 __del__ 一旦在别的线程执行，同样会把进程
        # 打进 Tcl_AsyncDelete panic（与 release_tk_refs 里记的是同一类坑）。
        hover_font = (_SNIP_FONT, 10, "bold")
        hint_font = (_SNIP_FONT, 10)

        def font_measure(spec, text):
            return int(root.tk.call("font", "measure", spec, text))

        def font_linespace(spec):
            return int(root.tk.call("font", "metrics", spec, "-linespace"))

        tag_h = font_linespace(hover_font) + 8
        hint_h = font_linespace(hint_font) + 8
        hint_pad = 8
        hint_str = ("单击窗口快截 · 拖动框选" if win_candidates
                    else "拖动框选截图")
        hint_w = font_measure(hint_font, hint_str) + hint_pad * 2
        hint_x = max(8, (vw - hint_w) // 2)
        hint_y = 16
        canvas.coords(hint_bg, hint_x, hint_y, hint_x + hint_w, hint_y + hint_h)
        canvas.coords(hint_text, hint_x + hint_pad,
                      hint_y + (hint_h - font_linespace(hint_font)) // 2)
        canvas.itemconfig(hint_text, text=hint_str)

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

        def show_hint():
            if st.get("sel") is not None or st.get("hover_win") is not None:
                return
            canvas.itemconfig(hint_bg, state="normal")
            canvas.itemconfig(hint_text, state="normal")
            canvas.tag_raise(hint_bg)
            canvas.tag_raise(hint_text)

        def show_window_hover(win):
            if st.get("sel") is not None or not win:
                hide_window_hover()
                show_hint()
                return
            if st.get("hover_win") and st["hover_win"].get("hwnd") == win.get("hwnd"):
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

            title = _fit_title(win["title"], max(120, min(w - 16, 420)))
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
                canvas.itemconfig(bright_item, state="hidden")
                canvas.itemconfig(border, state="hidden")
                canvas.itemconfig(size_t, state="hidden")
                for it in handle_items:
                    canvas.itemconfig(it, state="hidden")
                layout_toolbar()
                return
            crop = full.crop((s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"]))
            ph = ImageTk.PhotoImage(crop, master=root)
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
            layout_toolbar()

        # ---------- 工具条 ----------

        def layout_toolbar():
            # 贴图只在视觉状态变化时重渲染；拖选区/缩放只移动已有图片——
            # 否则每个 mousemove 都过一次 PIL 超采样 + 阴影模糊，拖动会卡
            s = st["sel"]
            if not s:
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
            text_size = active_text_size() if context == "text" else None
            state_key = (st["tool"], color, st.get("hover"),
                         undo_enabled, round(ui_scale, 2), context, text_size)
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
                    text_sizes=_SNIP_TEXT_SIZES if context == "text" else None,
                    text_size=text_size)
                tb_cache["key"] = state_key
            tb = tb_cache["tb"]

            margin = int(round(8 * ui_scale))
            gap = int(round(10 * ui_scale))
            # 工具条右对齐选区的右边缘（2026-10 用户要求「放最右边」，原来居中）：
            # 手在右下角收框时工具条不会横在选区正中挡内容；选区太窄/靠边时
            # 再夹到屏幕留白内，避免被裁出可视区
            tx = int(round(s["x"] + s["w"] - tb["w"]))
            tx = min(max(margin, tx), vw - tb["w"] - margin)
            # 优先贴在选区下方；下方放不下就贴屏幕底部，**不再翻到选区上方**
            # ——翻上去会挡住用户正在看的内容（2026-10 用户要求「尽量放下面」）
            ty = int(round(s["y"] + s["h"] + gap))
            if ty + tb["h"] > vh - margin:
                ty = vh - tb["h"] - margin
            ty = max(margin, ty)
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

        mosaic_brush = max(8, int(round(MOSAIC_BRUSH * ui_scale)))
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
                     "brush": mosaic_brush, "block": block,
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
            r = mosaic_brush / 2.0
            for it in ring:
                if visible:
                    canvas.coords(it, x - r, y - r, x + r, y + r)
                    canvas.itemconfig(it, state="normal")
                    canvas.tag_raise(it)
                else:
                    canvas.itemconfig(it, state="hidden")

        def start_draw(x, y):
            st["draw_start"] = (x, y)
            st["pen_pts"] = [(x, y)]
            tool = st["tool"]
            color = tool_color(tool)
            if tool == "rect":
                st["draw_item"] = canvas.create_rectangle(
                    x, y, x, y, outline=color, width=3)
            elif tool == "ellipse":
                st["draw_item"] = canvas.create_oval(
                    x, y, x, y, outline=color, width=3)
            elif tool == "arrow":
                st["draw_item"] = canvas.create_line(
                    x, y, x, y, fill=color, width=3, arrow="last",
                    arrowshape=(14, 16, 5))
            elif tool == "pen":
                st["draw_item"] = canvas.create_line(
                    x, y, x, y, fill=color, width=3, smooth=True,
                    splinesteps=18)
            elif tool == "mosaic":
                start_mosaic(x, y)
            elif tool == "text":
                open_text_editor(x, y)

        def move_draw(x, y):
            tool, it = st["tool"], st["draw_item"]
            if not it:
                return
            x0, y0 = st["draw_start"]
            if tool == "mosaic":
                state = st.get("mosaic")
                if state:
                    mosaic_add(state, x, y)
                    mosaic_render(state)
            elif tool == "pen":
                st["pen_pts"].append((x, y))
                flat = [c for p in st["pen_pts"] for c in p]
                canvas.coords(it, *flat)
            else:
                canvas.coords(it, x0, y0, x, y)

        def commit_draw(x, y):
            tool, it = st["tool"], st["draw_item"]
            st["draw_item"] = None
            if not it:
                return
            x0, y0 = st["draw_start"]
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
                select_annot(len(st["annots"]) - 1)
            elif tool == "pen":
                pts = list(st["pen_pts"])
                st["pen_pts"] = None
                if len(pts) < 2:
                    canvas.delete(it)
                    return
                st["annots"].append({"type": "pen", "pts": pts,
                                     "color": tool_color(tool), "items": [it]})
                select_annot(len(st["annots"]) - 1)
            elif tool == "text":
                return
            else:
                box = (min(x0, x), min(y0, y), max(x0, x), max(y0, y))
                if box[2] - box[0] < 3 or box[3] - box[1] < 3:
                    canvas.delete(it)
                    return
                st["annots"].append({"type": tool, "x0": box[0], "y0": box[1],
                                     "x1": box[2], "y1": box[3],
                                     "color": tool_color(tool), "items": [it]})
                select_annot(len(st["annots"]) - 1)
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
            if t == "mosaic":
                return
            opt = "fill" if t in ("pen", "text", "arrow") else "outline"
            for it in a.get("items") or []:
                try:
                    canvas.itemconfig(it, **{opt: color})
                except tk.TclError:
                    log.debug("标注重着色失败（条目已不存在）", exc_info=True)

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
            items = a.get("items") or []
            if not items:
                return
            it = items[0]
            t = a["type"]
            if t == "pen":
                flat = [c for p in a["pts"] for c in p]
                if len(flat) >= 4:
                    canvas.coords(it, *flat)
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
            else:
                canvas.coords(it, a["x0"], a["y0"], a["x1"], a["y1"])

        def remove_annot(a):
            try:
                st["annots"].remove(a)
            except ValueError:
                return
            for it in a.get("items", []):
                canvas.delete(it)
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
            entry = tk.Entry(
                win, font=(_SNIP_FONT, size, "bold"),
                bg=_PN_KEY if keyed else "#ffffff", fg=color,
                insertbackground=color, insertwidth=2,
                selectbackground="#d1fae5", relief="flat", bd=0,
                highlightthickness=0 if keyed else 1,
                highlightbackground="#d7dce2", width=10)
            entry.pack()
            if annot is not None:
                entry.insert(0, annot.get("text", ""))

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

            def sync_editor(_e=None):
                text = entry.get()
                try:
                    char_w = max(1, int(root.tk.call(
                        "font", "measure", entry["font"], "0")))
                except Exception:
                    char_w = max(8, size // 2)
                cols = (max(8, min(80, int(text_width(text, size) / char_w) + 2))
                        if text else 8)
                entry.configure(width=cols)
                w = text_width(text, size) if text else 40
                canvas.coords(border, x - 3, y - 3,
                              x + w + 3, y + text_line_px(size) + 3)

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
                    return
                done["v"] = True
                if st.get("text_prompt") and st["text_prompt"][0] is win:
                    st["text_prompt"] = None
                text = entry.get()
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
                    st["annots"].append({
                        "type": "text", "x": x, "y": y,
                        "text": text.strip(), "color": color,
                        "size": size, "items": [item]})
                    select_annot(len(st["annots"]) - 1)
                    layout_toolbar()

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

            entry.bind("<Return>", commit)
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
            crop = full.crop((s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"]))
            return _render_annotations(crop, st["annots"], s["x"], s["y"])

        def has_sel():
            return bool(st["sel"])

        def do_undo():
            a = st["annots"]
            if a:
                remove_annot(a[-1])

        def do_ocr():
            if st["ocr_busy"] or not has_sel():
                return
            st["ocr_busy"] = True
            canvas.itemconfig(size_t, text="识别中…")

            def work():
                try:
                    r = ocr_image(_img_bytes(render_final()))
                    text, err = r.get("text") or "", ""
                except Exception as e:
                    log.exception("识字识别失败")
                    text, err = "", str(e)
                log.info("识字完成：chars=%d%s", len(text),
                         f"（{err}）" if err else "")
                try:
                    root.after(0, lambda: show_ocr_panel(text, err))
                except Exception:
                    # 结果回不到主线程 = 结果窗永远不弹 + 按钮永久卡死：
                    # 必须自愈 ocr_busy 并留痕，绝不静默吞掉
                    log.exception("识字结果未能回到主线程，结果窗不会弹出")
                    st["ocr_busy"] = False
            threading.Thread(target=work, name="vigil-ocr-snip",
                             daemon=True).start()

        def show_ocr_panel(text, err):
            st["ocr_busy"] = False
            s = st["sel"]
            if s:
                canvas.itemconfig(size_t,
                                  text=f"{s['w']} × {s['h']}")
            w, h = 480, min(440, max(200, int(vh * 0.42)))
            px = min(max(8, (s or {}).get("x", vw // 2) + (s or {}).get("w", 0) + 16),
                     vw - w - 8)
            py = max(8, min((s or {}).get("y", 0), vh - h - 8))
            # 选区坐标是画布坐标（相对虚拟屏原点），结果窗要屏幕坐标——
            # 多显示器虚拟原点 (vx,vy) 可能为负（副屏在主屏左/上），漏加偏移
            # 结果窗就不跟着截图走，直接被甩到另一块屏（与 open_text_editor
            # 同一约定）。坐标在这一处折算，antd 小窗 / Tk 兜底两条路共用。
            old = st.get("panel")
            if old is not None:
                try:
                    old.close()
                except Exception:
                    pass
            st["panel"] = _open_result_panel(text, err, {
                "x": px + vx, "y": py + vy, "w": w, "h": h,
                "parent": root})

        def do_pin():
            if not has_sel():
                return
            png = _img_bytes(render_final())
            finish({"ok": True, "png": png})
            try:
                pin_image(png, title="截图钉住")
            except Exception:
                log.exception("钉住失败")

        def do_save():
            if not has_sel():
                return
            import datetime
            try:
                from tkinter import filedialog
                path = filedialog.asksaveasfilename(
                    parent=root, defaultextension=".png", initialfile=f"snip-{datetime.datetime.now():%Y%m%d-%H%M%S}.png",
                    filetypes=[("PNG 图片", "*.png")])
            except Exception:
                path = None
            if path:
                img = render_final()
                img.save(path, format="PNG")
                finish({"ok": True, "png": _img_bytes(img)})

        def finish(res):
            result.clear()
            result.update(res)
            panel = st.get("panel")     # 结果窗随遮罩收尾（旧 Tk 面板是 root 子窗）
            if panel is not None:
                try:
                    panel.close()
                except Exception:
                    pass
            root.destroy()

        def on_action(act):
            flush_text_prompt()          # 正在输入的文字先落盘，再执行动作
            if act == "undo":
                do_undo()
            elif act == "pin":
                do_pin()
            elif act == "ocr":
                do_ocr()
            elif act == "save":
                do_save()
            elif act == "done":
                if has_sel():
                    img = render_final()
                    _copy_image_clipboard(img)
                    finish({"ok": True, "png": _img_bytes(img)})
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
            flush_text_prompt()          # 正在输入的文字先落盘，绝不静默丢
            act, kind, _bbox = hit_toolbar(e.x, e.y)
            if kind == "bar":
                return                   # 工具条底色/分隔缝：吞掉，别开始新框选
            if act:
                if kind == "tool":
                    deselect_annot()
                    st["tool"] = act
                    st["color_tool"] = act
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
                    apply_text_size(int(act.split(":")[1]))
                    layout_toolbar()
                else:
                    deselect_annot()
                    on_action(act)
                return
            win = st.get("hover_win")
            if (st.get("sel") is None and win
                    and win["x"] <= e.x <= win["x"] + win["w"]
                    and win["y"] <= e.y <= win["y"] + win["h"]):
                # 单击/拖动由 release/drag 判定：原地松开=截整窗，拖开=自由框选
                st["mode"] = ("window", win, e.x, e.y)
                st["anchor"] = (e.x, e.y)
                return
            i = handle_at(e.x, e.y)
            if i >= 0:
                deselect_annot()
                st["mode"] = ("resize", i)
                st["anchor"] = (e.x, e.y)
                return
            if in_sel(e.x, e.y):
                hit = annot_hit(st["annots"], e.x, e.y)
                # 马赛克是画笔：落在旧标注上也要继续涂，不抢去拖动标注。
                # 想选中/移动马赛克时先换一个非画笔工具。
                if hit >= 0 and st.get("tool") != "mosaic":
                    # 标注点选优先于画新标注（微信手感）：命中即选中、拖动即移动，
                    # 描边类只认边线，圈内空白照常画新标注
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

        def shift_annots(dx, dy):
            for a in st["annots"]:
                shift_annot(a, dx, dy)
                for it in a["items"]:
                    canvas.move(it, dx, dy)

        def on_drag(e):
            mode = st["mode"]
            if not mode:
                if st["tool"] and st["draw_start"]:
                    move_draw(e.x, e.y)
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
                update_selection()
                return
            if mode[0] == "new":
                x0, y0 = st["anchor"]
                s = {"x": min(x0, e.x), "y": min(y0, e.y),
                     "w": abs(e.x - x0), "h": abs(e.y - y0)}
                st["sel"] = s
                update_selection()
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
                s["x"], s["y"] = nx, ny
                if dx or dy:
                    shift_annots(dx, dy)
                update_selection()
            elif mode[0] == "resize":
                st["sel"] = resize_sel(st["sel"], mode[1], e.x, e.y)
                update_selection()

        def on_release(e):
            if st["draw_start"]:
                commit_draw(e.x, e.y)
                st["draw_start"] = None
                return
            mode = st["mode"]
            st["mode"] = None
            st["move_base"] = None
            if mode and mode[0] == "window":
                win = mode[1]
                st["sel"] = {"x": win["x"], "y": win["y"],
                             "w": win["w"], "h": win["h"]}
                hide_window_hover()
                hide_hint()
                update_selection()
                return
            if mode and mode[0] == "new":
                s = st["sel"]
                if s["w"] < 4 or s["h"] < 4:
                    st["sel"] = None
                update_selection()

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
            flush_text_prompt()          # 失焦语义一致：点别处落盘的文字不随取消丢
            finish({"ok": False, "cancelled": True})

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        canvas.bind("<Double-Button-1>", on_double)
        canvas.bind("<Motion>", on_motion)
        canvas.bind("<Button-3>", on_cancel)
        root.bind("<Escape>", on_cancel)
        root.bind("<Delete>", on_delete)
        root.bind("<BackSpace>", on_delete)
        root.focus_force()
        try:
            px = root.winfo_pointerx() - vx
            py = root.winfo_pointery() - vy
        except Exception:
            px = py = -1
        if 0 <= px < vw and 0 <= py < vh:
            update_window_hover(px, py)
        else:
            show_hint()
        def _shown():
            # 全屏游戏/控制台在前时 focus_force 可能抢不到，再顶一次并留痕
            root.deiconify()
            root.lift()
            root.attributes("-topmost", True)
            root.focus_force()
            log.info("框选遮罩：窗口已显示，等待框选")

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
            pr = st.get("text_prompt")
            st["text_prompt"] = None
            if pr:
                try:
                    if pr[0].winfo_exists():
                        pr[0].destroy()
                except tk.TclError:
                    log.debug("文字编辑窗已随遮罩销毁", exc_info=True)
            st.update(panel=None, mosaic=None, draw_item=None, pen_pts=None,
                      annots=[], bright_ph=None, brush_ring=None, sel=None,
                      hover_win=None, sel_annot=None, sel_box=None)
            # 先清画布项再放掉 PhotoImage 引用：canvas 项还引用着 Tcl 图片时
            # 直接置 None，后续任何 itemconfig 都会报 image doesn't exist。
            try:
                canvas.delete("all")
            except tk.TclError:
                log.debug("画布已随遮罩销毁", exc_info=True)
            win_ph["ph"] = None
            tb_items.update(items=[], btns=[], key=None, tip=None, tip_act=None,
                            tip_ph=None, ph=None, img=None, img_key=None,
                            bar=None)
            tb_cache.update(key=None, tb=None)

        root.after(50, _shown)
        try:
            root.mainloop()
        finally:
            release_tk_refs()
            try:
                root.destroy()
            except tk.TclError:
                log.debug("遮罩已销毁，跳过重复 destroy", exc_info=True)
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
    import io as _io
    buf = _io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _ps_quote(path: str) -> str:
    """路径内联进 -Command 单引号字符串。不能用 $args 传：-Command 会把
    后续参数拼进命令文本，$args 恒为空、路径成悬空 token 直接解析报错。"""
    return "'" + path.replace("'", "''") + "'"


def _copy_image_clipboard(img) -> bool:
    """Windows：图片写入系统剪贴板（原生直写 CF_DIB + "PNG" 双格式，clipboard.write_image）。

    不起 PowerShell 子进程：截图确认卡的那 ~1s 就是 powershell.exe 启动 +
    加载 WinForms/Drawing（实测热启动 0.5s+，冷启动 1s+），且它阻塞 Tk 主线程。
    失败则保存文件兜底，绝不让截图静默丢失。"""
    from .. import clipboard
    try:
        if clipboard.write_image(img):
            return True
        log.warning("剪贴板写入失败，改存图片文件")
    except Exception as e:
        log.warning("写剪贴板异常：%s", e)
    try:
        _save_image_file(img)
    except Exception:
        log.exception("剪贴板不可用且存文件也失败")
    return False


def _save_image_file(img) -> str:
    import datetime as _dt
    from pathlib import Path as _P
    pics = _P.home() / "Pictures" / "Daymark"
    pics.mkdir(parents=True, exist_ok=True)
    name = f"snip-{_dt.datetime.now():%Y%m%d-%H%M%S}.png"
    path = pics / name
    img.save(path, format="PNG")
    return str(path)
