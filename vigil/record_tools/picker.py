"""录制区域框选（微信式亮区遮罩，Tk 线程内自洽）。"""
from __future__ import annotations

import threading
import time

from ..tools.ocr_tools import _ensure_dpi_aware, _virtual_origin
from ._base import (_BORDER, _SNIP_FONT, RecordError, log)
from .capture import _exclude_from_capture

_pick_lock = threading.Lock()
_MIN_REGION = 32


def pick_region(timeout: float = 180,
                abort: threading.Event | None = None) -> tuple[int, int, int, int] | None:
    """全屏压暗 + 亮区框选。返回 (x, y, w, h) 虚拟桌面物理坐标；取消/超时返回 None。

    视觉语言与截图遮罩一致：压暗底图、亮区、蓝框、尺寸标签、深色操作条。
    确认：操作条「开始录制」/ 回车 / 双击；取消：Esc / 右键 / 「取消」。
    与录制 UI 同款收尾纪律：只在本线程 quit → destroy → 清引用 → GC。"""
    if not _pick_lock.acquire(blocking=False):
        log.info("区域框选已在进行中")
        return None
    try:
        return _pick_region_overlay(timeout=timeout, abort=abort)
    except Exception:
        log.exception("区域框选失败")
        return None
    finally:
        try:
            _pick_lock.release()
        except RuntimeError:
            pass


def _pick_region_overlay(timeout: float,
                         abort: threading.Event | None) -> tuple[int, int, int, int] | None:
    import tkinter as tk
    from PIL import ImageEnhance, ImageGrab, ImageTk

    _ensure_dpi_aware()
    full = ImageGrab.grab(all_screens=True)
    vx, vy = _virtual_origin()
    vw, vh = full.size
    dim = ImageEnhance.Brightness(full).enhance(0.45)

    out: dict = {"rect": None}
    st = {"sel": None, "mode": None, "anchor": None}

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{vw}x{vh}+{vx}+{vy}")
    root.configure(bg="black")
    _exclude_from_capture(root)
    canvas = tk.Canvas(root, width=vw, height=vh, bg="black",
                       highlightthickness=0, bd=0, cursor="crosshair")
    canvas.pack(fill="both", expand=True)
    dim_ph = ImageTk.PhotoImage(dim, master=root)
    canvas.create_image(0, 0, image=dim_ph, anchor="nw")
    bright = canvas.create_image(0, 0, anchor="nw", state="hidden")
    bright_ph = {"img": None}
    border = canvas.create_rectangle(0, 0, 0, 0, outline=_BORDER, width=2,
                                     state="hidden")
    size_t = canvas.create_text(0, 0, text="", fill="#ffffff",
                                font=(_SNIP_FONT, 11, "bold"), anchor="nw",
                                state="hidden")
    hint = canvas.create_text(
        vw // 2, 36, text="拖动框选录制区域 · 回车确认 · Esc 取消",
        fill="#ffffff", font=(_SNIP_FONT, 13, "bold"))

    # 操作条：画布元素（与截图工具条同语言），带命中表
    tb = {"items": [], "btns": [], "key": None}

    def _finish(rect):
        out["rect"] = rect
        try:
            root.quit()
        except Exception as e:
            log.debug("退出选区 mainloop 失败（可能已退出）：%s", e)

    def layout_toolbar():
        s = st["sel"]
        key = (s["x"], s["y"], s["w"], s["h"]) if s else None
        if key == tb["key"] and tb["items"]:
            return
        for it in tb["items"]:
            canvas.delete(it)
        tb.update(items=[], btns=[], key=key)
        if not s:
            return
        pad, gap, btn_w, btn_h = 12, 8, 88, 34
        spec = [("开始录制", "done"), ("取消", "cancel")]
        tb_w = pad * 2 + btn_w * 2 + gap
        tx = min(max(8, s["x"] + s["w"] - tb_w), max(8, vw - tb_w - 8))
        ty = s["y"] + s["h"] + 10
        if ty + btn_h > vh - 8:
            ty = s["y"] - btn_h - 10
        ty = max(8, ty)
        bg = canvas.create_polygon(
            tx, ty + 8, tx + 8, ty, tx + tb_w - 8, ty, tx + tb_w, ty + 8,
            tx + tb_w, ty + btn_h - 8, tx + tb_w - 8, ty + btn_h,
            tx + 8, ty + btn_h, tx, ty + btn_h - 8,
            fill="#1d2129", outline="#3a3f4b", smooth=True, width=1)
        tb["items"].append(bg)
        x = tx + pad
        for label, act in spec:
            primary = act == "done"
            if primary:
                oid = canvas.create_rectangle(
                    x, ty + 5, x + btn_w, ty + btn_h - 5,
                    fill=_BORDER, outline="")
                tb["items"].append(oid)
            tid = canvas.create_text(
                x + btn_w / 2, ty + btn_h / 2, text=label,
                fill="#ffffff", font=(_SNIP_FONT, 10, "bold"))
            tb["items"].append(tid)
            tb["btns"].append((x, x + btn_w, ty, ty + btn_h, act))
            x += btn_w + gap

    def update_selection():
        s = st["sel"]
        if not s or s["w"] < 1 or s["h"] < 1:
            canvas.itemconfig(bright, state="hidden")
            canvas.itemconfig(border, state="hidden")
            canvas.itemconfig(size_t, state="hidden")
            layout_toolbar()
            return
        crop = full.crop((s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"]))
        bright_ph["img"] = ImageTk.PhotoImage(crop, master=root)
        canvas.itemconfig(bright, image=bright_ph["img"], state="normal")
        canvas.coords(bright, s["x"], s["y"])
        canvas.coords(border, s["x"], s["y"], s["x"] + s["w"], s["y"] + s["h"])
        canvas.itemconfig(border, state="normal")
        canvas.itemconfig(size_t, text=f"{s['w']} × {s['h']}", state="normal")
        canvas.coords(size_t, s["x"] + 6, max(4, s["y"] - 24))
        layout_toolbar()

    def norm_sel(x0, y0, x1, y1):
        x, y = min(x0, x1), min(y0, y1)
        w, h = abs(x1 - x0), abs(y1 - y0)
        x = max(0, min(x, vw - 1))
        y = max(0, min(y, vh - 1))
        w = min(w, vw - x)
        h = min(h, vh - y)
        return {"x": int(x), "y": int(y), "w": int(w), "h": int(h)}

    def hit_toolbar(x, y):
        for x0, x1, y0, y1, act in tb["btns"]:
            if x0 <= x <= x1 and y0 <= y <= y1:
                return act
        return None

    def confirm():
        s = st["sel"]
        if not s or s["w"] < _MIN_REGION or s["h"] < _MIN_REGION:
            return
        _finish((vx + s["x"], vy + s["y"], s["w"], s["h"]))

    def on_press(e):
        act = hit_toolbar(e.x, e.y)
        if act == "done":
            confirm()
            return
        if act == "cancel":
            _finish(None)
            return
        s = st["sel"]
        if s and s["x"] <= e.x <= s["x"] + s["w"] and s["y"] <= e.y <= s["y"] + s["h"]:
            st["mode"] = "move"
            st["anchor"] = (e.x, e.y, s["x"], s["y"])
        else:
            st["mode"] = "new"
            st["anchor"] = (e.x, e.y)
            st["sel"] = {"x": e.x, "y": e.y, "w": 0, "h": 0}

    def on_drag(e):
        if not st["mode"] or not st["anchor"]:
            return
        if st["mode"] == "new":
            ax, ay = st["anchor"]
            st["sel"] = norm_sel(ax, ay, e.x, e.y)
        elif st["mode"] == "move":
            ax, ay, sx, sy = st["anchor"]
            s = st["sel"]
            if not s:
                return
            st["sel"] = norm_sel(sx + (e.x - ax), sy + (e.y - ay),
                                 sx + (e.x - ax) + s["w"], sy + (e.y - ay) + s["h"])
        update_selection()

    def on_release(_e):
        st["mode"] = None
        s = st["sel"]
        if s and (s["w"] < _MIN_REGION or s["h"] < _MIN_REGION):
            st["sel"] = None
            update_selection()

    def on_cancel(_e=None):
        _finish(None)

    def on_confirm_key(_e=None):
        confirm()

    def on_dbl(_e=None):
        confirm()

    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)
    canvas.bind("<Button-3>", on_cancel)
    canvas.bind("<Double-Button-1>", on_dbl)
    root.bind("<Escape>", on_cancel)
    root.bind("<Return>", on_confirm_key)

    started = time.time()

    def tick():
        if abort is not None and abort.is_set():
            _finish(None)
            return
        if time.time() - started >= float(timeout):
            log.info("区域框选超时")
            _finish(None)
            return
        root.after(100, tick)

    root.after(50, lambda: (root.lift(), root.focus_force()))
    root.after(100, tick)
    result_rect = None
    try:
        root.mainloop()
        result_rect = out["rect"]
    finally:
        try:
            root.destroy()
        except Exception as e:
            log.debug("销毁选区窗口失败（收尾兜底）：%s", e)
        # 与录制 UI 同款保险：本线程切断全部 Tk/闭包引用后 GC。
        # 残留给其它线程回收 → Tcl_AsyncDelete → 进程 abort。
        root = canvas = None
        dim_ph = None
        bright_ph["img"] = None
        border = size_t = hint = bright = None
        st.clear()
        tb["items"] = []
        tb["btns"] = []
        tb["key"] = None
        out.clear()
        try:
            del _finish, layout_toolbar, update_selection, norm_sel, hit_toolbar, \
                confirm, on_press, on_drag, on_release, on_cancel, \
                on_confirm_key, on_dbl, tick
        except NameError:
            pass
        import gc as _gc
        _gc.collect()
    return result_rect


def _pick_region_flow():
    # 状态机在 recorder：懒导入避免 recorder→picker→recorder 的 import 环；
    # 走模块属性访问，测试的 monkeypatch 才能替换到运行中的引用
    from . import recorder
    abort = recorder._st.get("abort")
    try:
        rect = pick_region(timeout=180, abort=abort)
    except Exception:
        log.exception("区域选择失败")
        rect = None
    with recorder._record_lock:
        if recorder._st["state"] != "selecting":
            return
        if not rect:
            recorder._st["state"] = "idle"
            return
        try:
            recorder._begin_countdown(
                rect, int((recorder._st.get("meta") or {}).get("delay") or 0))
        except RecordError as e:
            log.warning("区域录制启动失败：%s", e.message)
            recorder._st["state"] = "idle"

