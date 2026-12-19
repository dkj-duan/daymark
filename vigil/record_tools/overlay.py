"""录制悬浮层 UI 线程：红框/悬浮条/按键气泡/点击高亮（单 Tk 线程纪律）。"""
from __future__ import annotations

import queue
import threading
import time

from ..tools.ocr_tools import _ensure_dpi_aware, _virtual_origin
from ._base import (_SNIP_FONT, log)
from .capture import REC_BORDER, _exclude_from_capture
from .windows import desktop_rect, window_frame_rect, monitors
from . import ink, layered, toolbar, zoom

# ---- 点击涟漪（录进成片的点击高亮）----
# 设计取向「只告诉看的人点了一下，不做动画表演」：小尺寸微涟漪 + 小圆点，
# 中性白配深色衬底（深底上衬底隐形、浅底上衬底提供对比，任意底色可见），
# PIL 预渲染抗锯齿（Tk canvas 的 create_oval 没有抗锯齿），全程约 240ms。
_FX_SIZE = 48       # 帧画布边长（物理 px）：最大环半径 15 + 羽化余量
_FX_STEPS = 8       # 帧数：8 × 30ms ≈ 240ms
_FX_STEP_MS = 30


def _click_ring_frame(step: int, total: int):
    """4 倍采样后保留边缘覆盖率，白芯与深色描边在任意底色上都可辨认。"""
    from PIL import Image, ImageDraw
    t = 0.0 if total <= 1 else step / (total - 1)
    k = 4
    im = Image.new("RGBA", (_FX_SIZE*k, _FX_SIZE*k))
    draw = ImageDraw.Draw(im)
    center = _FX_SIZE*k // 2

    def disk(radius, fill):
        r = round(radius*k)
        draw.ellipse((center-r, center-r, center+r-1, center+r-1), fill=fill)

    radius = 7 + 8 * (1 - (1-t)**3)
    width = 2.4 - 1.2*t
    dark, white = "#181c24", "#f5f8fc"
    disk(radius+1, dark)
    disk(radius, white)
    disk(radius-width, dark)
    disk(radius-width-1, (0, 0, 0, 0))
    dot = 3.4 * (1 - t / .55)
    if dot > .5:
        disk(dot+1, dark)
        disk(dot, white)
    return im.resize((_FX_SIZE, _FX_SIZE), Image.Resampling.BOX)


_VK_NAMES = {
    0x08: "Backspace", 0x09: "Tab", 0x0D: "Enter", 0x10: "Shift", 0x11: "Ctrl",
    0x12: "Alt", 0x13: "Pause", 0x14: "Caps", 0x1B: "Esc", 0x20: "Space",
    0x21: "PgUp", 0x22: "PgDn", 0x23: "End", 0x24: "Home",
    0x25: "←", 0x26: "↑", 0x27: "→", 0x28: "↓",
    0x2D: "Ins", 0x2E: "Del", 0x5B: "Win", 0x5C: "Win",
    0x6A: "×", 0x6B: "+", 0x6D: "-", 0x6E: ".", 0x6F: "/",
    0x90: "NumLock", 0x91: "Scroll",
    0xBA: ";", 0xBB: "=", 0xBC: ",", 0xBD: "-", 0xBE: ".", 0xBF: "/",
    0xC0: "`", 0xDB: "[", 0xDC: "\\", 0xDD: "]", 0xDE: "'",
}
for _i in range(10):
    _VK_NAMES[0x30 + _i] = chr(0x30 + _i)
    _VK_NAMES[0x60 + _i] = f"Num{_i}"
for _i in range(26):
    _VK_NAMES[0x41 + _i] = chr(0x41 + _i)
for _i in range(12):
    _VK_NAMES[0x70 + _i] = f"F{_i + 1}"

_VK_MOD_ORDER = [(0x11, "Ctrl"), (0x10, "Shift"), (0x12, "Alt"), (0x5B, "Win"), (0x5C, "Win")]


# ---------- 悬浮层几何（纯函数） ----------
#
# **坐标系约定**（2026-10 踩坑，别搞混）：
#   * `rect`（录制区域）是 **Win32 屏幕坐标**：原点 = 主屏左上角，副屏在主屏
#     左/上时该轴为负（`_resolve_rect` / `desktop_rect` / `monitors` 都按此口径）。
#   * Toplevel 的 `wm geometry()` **也吃屏幕坐标** → 直接用 rect，**不要**再减
#     虚拟原点 vx/vy。多减一次会整体平移出去：副屏在主屏左侧时 vx=-1920，
#     红框被推到 x=1920..3840、控制条到 x=3636，而虚拟桌面只到 x=1920 →
#     窗口 `IsWindowVisible` 仍为 True，**屏幕上却什么都看不见**（2026-10 反馈：
#     "录屏时没有红框和停止按钮"）。
#   * 只有 `place()`（父窗口**相对**坐标）才需要减 vx/vy 折算——遮罩 root/act
#     自己就在屏幕 (vx,vy)，子控件用相对坐标（见 `num.place`）。

def _border_geometry(rect: tuple[int, int, int, int]) -> str:
    """红框窗口的 geometry 串：与录制区域同尺寸同位置（屏幕坐标）。"""
    return f"{rect[2]}x{rect[3]}+{rect[0]}+{rect[1]}"


def _bar_screen_pos(rect: tuple[int, int, int, int],
                    bar_w: int, bar_h: int) -> tuple[int, int]:
    """控制条左上角的**屏幕坐标**：贴录制区域右上角外侧，并夹进虚拟桌面。

    夹取只为兜底：小区域贴着屏幕左/上边缘时，条会算到屏幕外，夹回来保证
    用户始终看得到「计时 + 停止」。
    """
    d = desktop_rect()
    left, top = d["x"] + 8, d["y"] + 8
    bx = rect[0] + rect[2] - bar_w - 14
    by = max(top, rect[1] - bar_h - 12)
    bx = min(max(bx, left), max(left, d["x"] + d["w"] - bar_w - 8))
    return bx, by


def _record_ui_thread(cmd_q: queue.Queue, abort: threading.Event):
    """录制全部 UI 的唯一线程。cmd：countdown / hide-mask / recording / close。

    录制状态由区域描边和悬浮控制条指示。描边/悬浮条/倒计时遮罩都走 WDA_EXCLUDEFROMCAPTURE——用户看得见、
    成片里没有（layered 挡不住 gdigrab 的 CAPTUREBLT，已实测）。
    操作注解层刻意不 exclude，要录进画面。"""
    import ctypes
    import tkinter as tk
    # 状态机在 recorder：懒导入避免 recorder→overlay→recorder 的 import 环；
    # 走模块属性访问，停止动作落到运行中的实现上
    from . import recorder
    from ctypes import wintypes

    _ensure_dpi_aware()
    user32 = ctypes.windll.user32
    vx, vy = _virtual_origin()
    vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)

    st = {"phase": "idle", "deadline": 0.0, "t0": 0.0,
          "meta": None, "rect": None, "hwnd": 0}
    ks = {"down": set(), "shown_at": 0.0}
    last_btn = {0x01: False, 0x02: False}

    # ---- 主窗：倒计时遮罩（录制中隐藏；也不进成片） ----
    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.geometry(f"{vw}x{vh}+{vx}+{vy}")
    root.configure(bg="black")
    root.withdraw()
    _exclude_from_capture(root)
    num = tk.Label(root, text="", bg="black", fg="#ffffff",
                   font=(_SNIP_FONT, 180, "bold"))

    # ---- 录制描边：贴录制区域四周的红框（Frame 拼边；WDA 排除后不进成片） ----
    border = tk.Toplevel(root)
    border.overrideredirect(True)
    border.attributes("-topmost", True)
    # 色键透明：窗口背景与 transparentcolor 同色，中间区域完全透明；
    # 四条红 Frame 铺边。geometry 必须一次带 WxH（只给 +x+y 时窗口
    # 尺寸未定义，place 的相对定位失效 → 整窗被红填满，已实翻车）
    border.attributes("-transparentcolor", "#010203")
    border.configure(bg="#010203")
    border.withdraw()
    _bf = [tk.Frame(border, bg="#2563eb", highlightthickness=0) for _ in range(4)]

    def _place_border(w, h):
        """四个 Frame 拼四周红框（canvas+transparentcolor 实测渲染异常）。"""
        B, w, h = REC_BORDER, max(32, int(w)), max(32, int(h))
        _bf[0].place(x=0, y=0, relwidth=1, height=B)               # 上
        _bf[1].place(x=0, rely=1, y=-B, relwidth=1, height=B)      # 下
        _bf[2].place(x=0, y=0, width=B, relheight=1)               # 左
        _bf[3].place(x=w - B, y=0, width=B, relheight=1)           # 右

    # 控制条使用同一 Tk 解释器，整体排除采集，所有按钮由同一画布绘制。
    bar = tk.Toplevel(root)
    bar.withdraw()
    bar.overrideredirect(True)
    bar.attributes("-topmost", True)
    scale = max(1, min(2, root.winfo_fpixels("1i") / 96))
    screens = monitors() or [desktop_rect()]
    scale = min(scale, (min(m["w"] for m in screens)-16) / toolbar.WIDTH)
    BW, BH = round(toolbar.WIDTH * scale), round(toolbar.HEIGHT * scale)
    panel = tk.Canvas(bar, width=BW, height=BH, highlightthickness=0, bg=toolbar.KEY)
    panel.pack()
    ui = dict(hover="", mini=False, pressed=None, last=None, preferred=200, available=zoom.available())

    def draw_panel(phase, seconds, percent, meters):
        if percent:
            ui["preferred"] = percent
        # 电平只有五档。分贝在同一档内变化时复用上一帧。
        signature = (toolbar.meter_level(meters), tuple(
            (m["kind"], m["state"], m.get("muted")) for m in meters))
        meta = st["meta"] or {}
        options = (ui["hover"], meta.get("limit_sec", 0), ui["available"],
                   meta.get("dark", False), ui["mini"], drawing.ink.active)
        key = (phase, seconds, percent, signature, options)
        if key != ui["last"]:
            toolbar.paint(panel, scale, phase, seconds, percent, meters, *options)
            ui["last"] = key

    def toggle_pause():
        phase, _ = recorder._clock_snapshot()
        if phase in ("recording", "paused") and not abort.is_set():
            try:
                recorder.set_paused(phase == "recording")
            except recorder.RecordError:
                pass  # 定时停止可能刚好先触发

    def hover(e):
        ui["hover"] = toolbar.hit(e.x / scale, e.y / scale, ui["mini"])
        panel.config(cursor="hand2" if ui["hover"] else "fleur")

    def press(e):
        hover(e)
        ui.update(pressed=ui["hover"], dx=e.x, dy=e.y)

    def drag(e):
        if ui["pressed"] == "":
            x = min(vx + vw - BW, max(vx, e.x_root - ui["dx"]))
            y = min(vy + vh - BH, max(vy, e.y_root - ui["dy"]))
            bar.geometry(f"+{x}+{y}")
            ui["moved"] = True

    def release(e):
        nonlocal BW
        button = ui["pressed"]
        ui["pressed"] = None
        if button == "":
            x, y = toolbar.dock(bar.winfo_x(), bar.winfo_y(), BW, BH, screens)
            bar.geometry(f"+{x}+{y}")
            return
        if abort.is_set() or button != toolbar.hit(e.x / scale, e.y / scale, ui["mini"]):
            return
        if button == "stop":
            recorder.stop_record()
        elif button == "pause":
            toggle_pause()
        elif button == "fold":
            ui["mini"] = not ui["mini"]
            x = bar.winfo_x() + BW
            BW = round((toolbar.MINI_WIDTH if ui["mini"] else toolbar.WIDTH) * scale)
            x, y = toolbar.dock(x - BW, bar.winfo_y(), BW, BH, screens)
            bar.geometry(f"{BW}x{BH}+{x}+{y}")
            panel.configure(width=BW)
        elif button in ("mic", "speaker"):
            _, _, _, meters = recorder._bar_status()
            track = next((m for m in meters if m["kind"] == button), None)
            if track:
                try:
                    recorder.set_muted(button, not track["muted"])
                except recorder.RecordError:
                    pass
        elif button == "pen" and recorder._clock_snapshot()[0] == "recording":
            drawing.enable(not drawing.ink.active)
        elif button == "undo":
            drawing.ink.undo()
            drawing.refresh()
        elif button == "zoom" and ui["available"]:
            phase, _, percent, _ = recorder._bar_status()
            if phase in ("recording", "paused"):
                try:
                    recorder.set_zoom(0 if percent else ui["preferred"])
                except recorder.RecordError:
                    pass

    panel.bind("<Motion>", hover)
    panel.bind("<Leave>", lambda e: ui.update(hover=""))
    panel.bind("<ButtonPress-1>", press)
    panel.bind("<B1-Motion>", drag)
    panel.bind("<ButtonRelease-1>", release)

    def _toplevel_hwnd(_w):
        """Tk 的 overrideredirect Toplevel：winfo_id 是 TkChild，要沿
        GetParent 链上到 TkTopLevel 才是能设 exstyle 的真窗口。"""
        try:
            h = _w.winfo_id()
            top = h
            while h:
                top = h
                h = user32.GetParent(h)
            return top
        except Exception:
            return None

    def _clickthrough(_w):
        hwnd = _toplevel_hwnd(_w)
        if not hwnd:
            return
        try:
            style = user32.GetWindowLongW(hwnd, -20)
            user32.SetWindowLongW(hwnd, -20,
                                  style | 0x00080000 | 0x00000020)
        except Exception as e:
            log.debug("窗口加分层/点击穿透样式失败（忽略）：%s", e)
        _exclude_from_capture(hwnd)

    def _mouse_passthrough(_w):
        """只加 WS_EX_TRANSPARENT（点击穿透），**不加** WDA 排除采集。

        注解层要能被录进画面，但环/气泡正好压在用户要点的东西上时，
        不能替用户吃掉那一笔点击。"""
        hwnd = _toplevel_hwnd(_w)
        if not hwnd:
            return
        try:
            style = user32.GetWindowLongW(hwnd, -20)
            user32.SetWindowLongW(hwnd, -20, style | 0x00080000 | 0x00000020)
        except Exception:
            log.warning("注解层设置点击穿透失败", exc_info=True)

    def _place_bar(rect):
        # 屏幕坐标直接用（见模块内「坐标系约定」）——曾经多减一次虚拟原点，
        # 副屏在主屏左侧时把控制条推到屏幕外，用户看不到计时与停止按钮。
        if ui.get("moved"):
            return
        bx, by = toolbar.dock(*_bar_screen_pos(rect, BW, BH), BW, BH, screens)
        bar.geometry(f"{BW}x{BH}+{bx}+{by}")

    # ---- 操作注解层（recording 且开启时；不加 LAYERED，会被录进画面） ----
    act = tk.Toplevel(root)
    act.overrideredirect(True)
    act.attributes("-topmost", True)
    act.geometry(f"{vw}x{vh}+{vx}+{vy}")
    key_bg = "#010203"
    act.configure(bg=key_bg)
    act.attributes("-transparentcolor", key_bg)
    act.withdraw()
    canvas = tk.Canvas(act, width=vw, height=vh, bg=key_bg, highlightthickness=0)
    canvas.pack()
    # 不画常驻鼠标圈；点击高亮 / 按键气泡按需出现
    key_label = layered.Annotation(canvas, (vx, vy))
    rings = set()
    frames = []

    drawing = ink.DrawingLayer(root, canvas, (vx, vy), bar)
    _exclude_from_capture(drawing.glass)
    panel.bind("<Button-3>", lambda _: (drawing.ink.clear(), drawing.refresh()))

    pt = wintypes.POINT()
    # 修饰键集合：第二段普通键要排除它们，避免 "Alt + Alt"
    _MOD_VKS = {vk for vk, _ in _VK_MOD_ORDER} | {0x5B, 0x5C}

    def _hide_key_label():
        key_label.close()
        ks["shown_at"] = 0.0

    def _clear_rings():
        for ring in rings:
            ring.close()
        rings.clear()

    def _show_click_ring(cx: int, cy: int):
        if not frames:
            frames.extend(_click_ring_frame(i, _FX_STEPS) for i in range(_FX_STEPS))
        half = _FX_SIZE // 2
        ring = layered.Annotation(canvas, (vx, vy))
        rings.add(ring)

        def step(i):
            if ring not in rings:
                return
            if i >= len(frames):
                ring.close()
                rings.remove(ring)
                return
            ring.show(frames[i], (cx-half, cy-half))
            act.after(_FX_STEP_MS, lambda: step(i+1))

        step(0)

    def poll_action():
        """操作注解：点击高亮 + 按键气泡，都画在注解层上（会被录进成片）。

        - 点击环按**画面坐标**判定在不在录制范围内，按**屏幕坐标**画在
          注解层上（注解层铺满虚拟桌面，原点 vx,vy）——窗口模式下光标移出
          窗口就不该出现环；
        - 按键气泡只在有键按下时出现，松开后短暂停留再隐藏（不留空白框）。"""
        meta = st["meta"] or {}
        rect = st["rect"]
        ox, oy = st.get("video_origin") or rect[:2]
        w, h = st["video_size"]
        visible_w, visible_h = w, h
        if st["hwnd"]:
            bounds = window_frame_rect(st["hwnd"])
            ox, oy = bounds["x"], bounds["y"]
            visible_w, visible_h = min(w, bounds["w"]), min(h, bounds["h"])
        drawing.position((ox, oy, visible_w, visible_h))
        user32.GetCursorPos(ctypes.byref(pt))
        x, y = pt.x - ox, pt.y - oy
        over_bar = (0 <= pt.x - bar.winfo_rootx() < BW and
                    0 <= pt.y - bar.winfo_rooty() < BH)
        inside = 0 <= x < visible_w and 0 <= y < visible_h and not over_bar and ui["pressed"] is None
        if inside and st["hwnd"]:
            hwnd = ctypes.c_void_p(st["hwnd"])
            # 遮挡窗口上的点击不属于录制目标。GA_ROOT 把子控件还原到顶层窗口。
            hit = user32.WindowFromPoint(pt)
            inside = (not user32.IsIconic(hwnd) and hit and
                      user32.GetAncestor(hit, 2) == st["hwnd"])
        clicked = False
        for vk in last_btn:
            down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
            if down and not last_btn[vk]:
                clicked = True
            last_btn[vk] = down
        # 只避让从条外开始的拖动，避免用户按下按钮时控制条突然移动。
        if not last_btn[1] or ui["pressed"] is not None:
            ui["dragging"] = False
        elif not over_bar or drawing.drawing:
            ui["dragging"] = True
        if ui.get("dragging") and time.monotonic() >= ui.get("avoid_after", 0):
            target = toolbar.avoid(bar.winfo_rootx(), bar.winfo_rooty(), BW, BH, (pt.x, pt.y), screens)
            if target:
                bar.geometry(f"+{target[0]}+{target[1]}")
                ui["avoid_after"] = time.monotonic() + 1
        if drawing.ink.active:
            if user32.GetAsyncKeyState(0x1B) & 0x8000:
                drawing.enable(False)
            recorder._sample_zoom(None, False, False)
            return
        recorder._sample_zoom((x / w, y / h) if inside else None, clicked, any(last_btn.values()))
        if clicked and inside and meta.get("show_click"):
            _show_click_ring(pt.x, pt.y)
        if meta.get("show_keys"):
            down_now = {vk for vk in _VK_NAMES
                        if vk not in (0x78, 0x79) and user32.GetAsyncKeyState(vk) & 0x8000}
            if down_now != ks["down"]:
                ks["down"] = set(down_now)
                ks["shown_at"] = time.time()
                if not ks["down"]:
                    # 全部松开：短暂停留后隐藏，避免闪烁
                    pass
                else:
                    parts = [name for vk, name in _VK_MOD_ORDER if vk in ks["down"]]
                    parts += [_VK_NAMES[vk] for vk in sorted(ks["down"])
                              if vk not in _MOD_VKS]
                    badge = toolbar.badge(" + ".join(parts), scale, 18)
                    key_label.show(badge, (ox+(visible_w-badge.width)//2,
                                           oy+max(0, visible_h-round(96*scale)-badge.height//2)))
            elif (not ks["down"]) and ks["shown_at"] and \
                    time.time() - ks["shown_at"] > 0.8:
                # 无键按下且停留够久 → 收掉气泡（不留空白框）
                _hide_key_label()

    def cleanup_and_quit():
        # 只 quit 退出 mainloop；destroy/清引用放在线程栈上做。
        # 在 after 回调里直接 destroy 会边执行边拆 Tcl 命令，且闭包残留的
        # 控件引用会让 Tk 解释器拖到其它线程 GC → Tcl_AsyncDelete abort。
        try:
            root.quit()
        except Exception as e:
            log.debug("退出录制悬浮层 mainloop 失败（可能已退出）：%s", e)

    user32.WindowFromPoint.argtypes = [wintypes.POINT]
    user32.WindowFromPoint.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    user32.GetAsyncKeyState.restype = ctypes.c_short
    held = {vk: bool(user32.GetAsyncKeyState(vk) & 0x8000) for vk in (0x78, 0x79)}

    def tick():
        if abort.is_set():
            cleanup_and_quit()
            return
        try:
            while True:
                msg = cmd_q.get_nowait()
                cmd = msg["cmd"]
                if cmd == "countdown":
                    st.update({"phase": "countdown",
                               "deadline": msg["deadline"],
                               "meta": msg["meta"], "rect": msg["rect"]})
                    st["hwnd"] = int((msg["meta"] or {}).get("window_hwnd") or 0)
                    rect = msg["rect"]
                    # place() 相对 root 遮罩（已在 vx,vy），故减 vx/vy 折算
                    num.place(x=rect[0] - vx + rect[2] / 2,
                              y=rect[1] - vy + rect[3] / 2, anchor="center")
                    root.deiconify()
                    root.attributes("-alpha", 0.42)
                    # 遮罩只做视觉提示：鼠标必须能点到底下的软件——
                    # 倒计时期间用户要切窗口/点选录制对象
                    _clickthrough(root)
                    _place_bar(rect)
                    bar.deiconify()
                    bar.update_idletasks()
                    draw_panel("countdown", int(max(0, st["deadline"] - time.time()) + 0.99), 0, [])
                elif cmd == "hide-mask":
                    root.withdraw()
                elif cmd == "recording":
                    st.update({"phase": "rec", "t0": time.time(),
                               "meta": msg["meta"], "rect": msg["rect"],
                               "video_origin": msg.get("origin")})
                    st["hwnd"] = int((msg["meta"] or {}).get("window_hwnd") or 0)
                    rect = msg["rect"]
                    if not st["hwnd"]:
                        # 描边画在区域外圈；WDA_EXCLUDEFROMCAPTURE 保证不进成片。
                        # 屏幕坐标直接用，别减 vx/vy（见「坐标系约定」）。
                        border.geometry(_border_geometry(rect))
                        _place_border(rect[2], rect[3])
                        border.deiconify()
                        border.update_idletasks()
                        _clickthrough(border)
                    _place_bar(rect)
                    st["video_size"] = msg.get("size") or rect[2:]
                    meta = msg["meta"]
                    drawing.ink = meta.get("ink") or drawing.ink
                    act.deiconify()
                    _mouse_passthrough(act)
                    bar.lift()
                elif cmd == "close":
                    cleanup_and_quit()
                    return
        except queue.Empty:
            pass
        now = time.time()
        if st["phase"] in ("countdown", "rec"):
            for vk in held:
                down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                if down and not held[vk]:
                    if vk == 0x79:
                        recorder.stop_record()
                    elif st["phase"] == "rec" and not any(
                            user32.GetAsyncKeyState(mod) & 0x8000 for mod in _MOD_VKS):
                        toggle_pause()
                held[vk] = down
        if st["phase"] == "countdown" and st["deadline"]:
            left = st["deadline"] - now
            num.config(text=str(int(left) + 1) if left > 0 else "")
            draw_panel("countdown", int(left)+1 if left > 0 else 0, 0, [])
        elif st["phase"] == "rec":
            phase, seconds, percent, meters = recorder._bar_status()
            running = phase == "recording"
            if st.get("last_phase") != phase:
                st["last_phase"] = phase
                for frame in _bf:
                    frame.config(bg="#2563eb" if running else "#929aa8")
                if not running:
                    _hide_key_label()
                    _clear_rings()
                    ks["down"].clear()
                    drawing.enable(False)
                    drawing.ink.clear()
                    drawing.refresh()
                    canvas.delete("all")
            draw_panel(phase, seconds, percent, meters)
            if running:
                poll_action()
        root.after(33, tick)

    root.after(80, tick)
    try:
        root.mainloop()
    finally:
        # 关键保险：在创建线程内销毁并清掉全部 Tk 引用，就地 GC 后再退出。
        # 任何残留给其它线程的控件/解释器引用，GC 时都会
        # Tcl_AsyncDelete（wrong thread）→ Tcl_Panic → abort 进程（已实翻车）。
        # 闭包通过单元格看到这些局部变量，置 None 即切断闭包侧引用。
        _clear_rings()
        key_label.close()
        drawing.close()
        try:
            root.destroy()   # 会递归销毁 border/bar/act 及子控件
        except Exception as e:
            log.debug("销毁录制悬浮层失败（收尾兜底）：%s", e)
        root = bar = act = border = canvas = None
        num = key_label = panel = None
        _bf = None
        # 嵌套函数本身引用上述单元格；先丢掉控件再 GC，确保 dealloc 落在本线程
        import gc as _gc
        _gc.collect()
