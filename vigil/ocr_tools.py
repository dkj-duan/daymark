"""截图 OCR 与桌面钉图。

- capture_screen：Pillow ImageGrab 截屏
- ocr_image：winocr → pytesseract → Windows.Media.Ocr(PS) 依次尝试
- pin_image：置顶悬浮窗显示截图（tkinter）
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
$path = $args[0]
$file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
$stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if (-not $engine) { $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language]::new('zh-Hans')) }
if (-not $engine) { Write-Error 'OCR 引擎不可用'; exit 2 }
$result = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
Write-Output $result.Text
'''
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps, path],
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
        ("winocr", lambda: _ocr_winocr(png)),
        ("pytesseract", lambda: _ocr_tesseract(png)),
        ("windows-media-ocr", lambda: _ocr_windows_media(png)),
    ):
        try:
            return {"ok": True, "text": fn() or "", "engine": name}
        except ImportError:
            continue
        except OcrError as e:
            errors.append(f"{name}: {e.message}")
        except Exception as e:
            errors.append(f"{name}: {e}")
    hint = "未检测到可用 OCR。可选：pip install winocr，或安装 Tesseract + pytesseract。"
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
        root = tk.Tk()
        root.title(title)
        root.attributes("-topmost", True)
        root.resizable(False, False)
        ph = ImageTk.PhotoImage(img)
        lbl = tk.Label(root, image=ph, cursor="fleur")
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
        with _pin_lock:
            _pin_windows.append(root)
        root.mainloop()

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


class SnipTool:
    """微信/Flameshot 风格自由截图。

    全屏展示截图 → 拖框选区（外侧压暗）→ 选区下沿弹出深色工具条：
    钉住 / 识字 / 复制 / 保存 / 关闭。识字结果可在文本框内直接选中复制。
    """

    TOOL_H = 40
    BTN_PAD = 10

    def __init__(self):
        self._lock = threading.Lock()

    def show(self):
        if not self._lock.acquire(blocking=False):
            return
        threading.Thread(target=self._run, name="vigil-snip", daemon=True).start()

    def _run(self):
        try:
            self._snip_once()
        except Exception:
            log.exception("截图失败")
        finally:
            self._lock.release()

    # ---------- 框选 ----------

    def _snip_once(self):
        import tkinter as tk
        from PIL import Image, ImageGrab, ImageTk

        full = ImageGrab.grab(all_screens=True)
        sw, sh = full.size
        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.geometry(f"{sw}x{sh}+0+0")
        photo = ImageTk.PhotoImage(full)
        canvas = tk.Canvas(root, width=sw, height=sh, highlightthickness=0, cursor="cross")
        canvas.pack(fill="both", expand=True)
        canvas.create_image(0, 0, image=photo, anchor="nw")

        # 压暗层：选区用 canvas 切掉一块很难，改用「四块半透明遮罩」
        # tkinter 无真正 alpha 矩形，用 stipple 近似；同时选区画亮边框
        masks = {
            "n": canvas.create_rectangle(0, 0, sw, sh, fill="black", stipple="gray50", outline=""),
            "s": canvas.create_rectangle(0, 0, 0, 0, fill="black", stipple="gray50", outline=""),
            "w": canvas.create_rectangle(0, 0, 0, 0, fill="black", stipple="gray50", outline=""),
            "e": canvas.create_rectangle(0, 0, 0, 0, fill="black", stipple="gray50", outline=""),
        }
        border = canvas.create_rectangle(0, 0, 0, 0, outline="#3b82f6", width=2)
        size_t = canvas.create_text(0, 0, text="", fill="#3b82f6",
                                    font=("Segoe UI", 11, "bold"), anchor="nw")
        state = {"x0": 0, "y0": 0, "drag": False}

        def update_mask(x, y, w, h):
            canvas.coords(masks["n"], 0, 0, sw, y)
            canvas.coords(masks["s"], 0, y + h, sw, sh)
            canvas.coords(masks["w"], 0, y, x, y + h)
            canvas.coords(masks["e"], x + w, y, sw, y + h)
            canvas.coords(border, x, y, x + w, y + h)
            canvas.itemconfig(size_t, text=f"{w}×{h}")
            canvas.coords(size_t, min(x + 6, sw - 60), max(y - 22, 4))

        def on_press(e):
            state["x0"], state["y0"], state["drag"] = e.x, e.y, True
            update_mask(e.x, e.y, 0, 0)

        def on_drag(e):
            if not state["drag"]:
                return
            x = min(state["x0"], e.x)
            y = min(state["y0"], e.y)
            w = abs(e.x - state["x0"])
            h = abs(e.y - state["y0"])
            update_mask(x, y, w, h)

        def on_release(e):
            state["drag"] = False
            x = min(state["x0"], e.x)
            y = min(state["y0"], e.y)
            w = abs(e.x - state["x0"])
            h = abs(e.y - state["y0"])
            if w < 5 or h < 5:
                root.destroy()
                return
            crop = full.crop((x, y, x + w, y + h))
            root.destroy()
            self._result_window(crop, box=(x, y, w, h))

        def on_esc(_e=None):
            root.destroy()

        canvas.bind("<ButtonPress-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_release)
        root.bind("<Escape>", on_esc)
        root.focus_force()
        root.mainloop()

    # ---------- 结果窗：图 + 工具条（微信式） ----------

    def _result_window(self, img, box=None):
        import tkinter as tk
        from PIL import Image, ImageTk

        # 过大图等比缩小，工具条永远露出来
        max_w = int(root_screen_w() * 0.72)
        max_h = int(root_screen_h() * 0.72)
        disp = img.copy()
        disp.thumbnail((max_w, max_h), Image.LANCZOS)

        root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        # PhotoImage 必须在 root 创建之后，否则 RuntimeError: no default root window
        ph = ImageTk.PhotoImage(disp)
        pad = 3
        tool_h = 42
        width = disp.size[0] + pad * 2
        height = disp.size[1] + pad * 2 + tool_h
        if box:
            sx = min(box[0], root.winfo_screenwidth() - width - 8)
            sy = min(box[1] + box[3] + 8, root.winfo_screenheight() - height - 8)
        else:
            sx = (root.winfo_screenwidth() - width) // 2
            sy = (root.winfo_screenheight() - height) // 2
        root.geometry(f"{width}x{height}+{sx}+{sy}")
        root.configure(bg="#111111")

        canvas = tk.Canvas(root, width=width, height=height, bg="#111111",
                           highlightthickness=0, bd=0)
        canvas.pack()
        canvas.create_image(pad, pad, image=ph, anchor="nw")
        # 底部工具条
        ty = pad + disp.size[1]
        canvas.create_rectangle(pad, ty, width - pad, ty + tool_h,
                                fill="#1e1e1e", outline="#333")

        actions = [
            ("钉住", "#3b82f6"),
            ("识字", "#2a2a2a"),
            ("复制", "#2a2a2a"),
            ("保存", "#2a2a2a"),
            ("×", "#2a2a2a"),
        ]
        bw, gap = 64, 8
        total = len(actions) * bw + (len(actions) - 1) * gap
        x0 = (width - total) // 2
        btns = []
        for i, (label, color) in enumerate(actions):
            bx = x0 + i * (bw + gap)
            r = canvas.create_rectangle(bx, ty + 6, bx + bw, ty + tool_h - 6,
                                        fill=color, outline="#444", tags=f"b{i}")
            tx = canvas.create_text(bx + bw / 2, ty + tool_h / 2, text=label,
                                    fill="#fff", font=("Microsoft YaHei UI", 10, "bold"),
                                    tags=f"b{i}")
            btns.append((bx, bx + bw, label))

        drag = {"moved": False, "x": 0, "y": 0}

        def hit(x, y):
            if not (ty <= y <= ty + tool_h):
                return None
            for bx0, bx1, label in btns:
                if bx0 <= x <= bx1:
                    return label
            return None

        def do_action(label):
            if label == "钉住":
                root.destroy()
                try:
                    pin_image(_img_bytes(img), title="截图钉住")
                except Exception as e:
                    log.exception("钉住失败：%s", e)
            elif label == "识字":
                self._ocr_panel(img)
            elif label == "复制":
                _copy_image_clipboard(img)
                root.destroy()
            elif label == "保存":
                _save_image_file(img)
            elif label == "×":
                root.destroy()

        def on_move(e):
            lbl = hit(e.x, e.y)
            for i, (_a, _b, name) in enumerate(btns):
                canvas.itemconfig(f"b{i}", fill="#3b82f6" if name == lbl else ("#3b82f6" if name == "钉住" and i == 0 else "#2a2a2a"))
            canvas.configure(cursor="hand2" if lbl else "fleur")

        def on_press(e):
            drag["moved"] = False
            drag["x"], drag["y"] = e.x, e.y

        def on_drag(e):
            if abs(e.x - drag["x"]) + abs(e.y - drag["y"]) > 6:
                drag["moved"] = True
            if drag["moved"]:
                root.geometry(f"+{root.winfo_x() + e.x - drag['x']}+{root.winfo_y() + e.y - drag['y']}")

        def on_click(e):
            if drag["moved"]:
                return
            lbl = hit(e.x, e.y)
            if lbl:
                do_action(lbl)

        canvas.bind("<Motion>", on_move)
        canvas.bind("<Button-1>", on_press)
        canvas.bind("<B1-Motion>", on_drag)
        canvas.bind("<ButtonRelease-1>", on_click)
        root.bind("<Escape>", lambda e: root.destroy())
        root._img_ref = ph
        root.mainloop()

    def _ocr_panel(self, img):
        """识别文字：右侧文本框，内容可直接选中复制。"""
        import tkinter as tk
        from tkinter import scrolledtext

        def work():
            try:
                png = _img_bytes(img)
                r = ocr_image(png)
                text = r.get("text") or ""
                err = ""
            except Exception as e:
                text, err = "", str(e)
            try:
                win = tk.Tk()
                win.title("OCR 文字 · 可复制")
                win.attributes("-topmost", True)
                win.geometry("520x360")
                txt = scrolledtext.ScrolledText(win, wrap="word", font=("Microsoft YaHei UI", 11))
                txt.pack(fill="both", expand=True, padx=8, pady=8)
                txt.insert("1.0", text if text else (f"[识别失败] {err}" if err else "未识别到文字"))
                txt.focus_force()
                # 选中全部，Ctrl+C 即可复制
                txt.tag_add("sel", "1.0", "end")
                win.mainloop()
            except Exception:
                log.exception("OCR 面板失败")

        threading.Thread(target=work, name="vigil-ocr-panel", daemon=True).start()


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


def _copy_image_clipboard(img) -> bool:
    """Windows：图片写入系统剪贴板。失败则保存文件。"""
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        img.save(path, format="PNG")
        ps = (
            "Add-Type -AssemblyName System.Windows.Forms;"
            "$img = [System.Drawing.Image]::FromFile($args[0]);"
            "[System.Windows.Forms.Clipboard]::SetImage($img);$img.Dispose()"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps, path],
            capture_output=True, timeout=15,
            creationflags=0x08000000 if os.name == "nt" else 0,
        )
        if proc.returncode == 0:
            return True
        log.warning("剪贴板写入失败: %s", (proc.stderr or b"")[:200])
        _save_image_file(img)
        return False
    except Exception as e:
        log.warning("写剪贴板异常：%s", e)
        try:
            _save_image_file(img)
        except Exception:
            pass
        return False
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def _save_image_file(img) -> str:
    import datetime as _dt
    from pathlib import Path as _P
    pics = _P.home() / "Pictures" / "Daymark"
    pics.mkdir(parents=True, exist_ok=True)
    name = f"snip-{_dt.datetime.now():%Y%m%d-%H%M%S}.png"
    path = pics / name
    img.save(path, format="PNG")
    return str(path)


def _show_text_window(text: str):
    import tkinter as tk
    from tkinter import scrolledtext
    win = tk.Tk()
    win.title("OCR 结果 · 可复制")
    win.attributes("-topmost", True)
    win.geometry("520x360")
    txt = scrolledtext.ScrolledText(win, wrap="word")
    txt.pack(fill="both", expand=True)
    txt.insert("1.0", text)
    txt.focus_force()
    win.mainloop()

