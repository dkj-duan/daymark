"""录制悬浮层 UI 线程：红框/悬浮条/按键气泡/点击高亮（单 Tk 线程纪律）。"""
from __future__ import annotations

import queue
import threading
import time

from ..tools.ocr_tools import _ensure_dpi_aware, _virtual_origin
from ._base import (_SNIP_FONT, log)
from .capture import REC_BORDER, _exclude_from_capture
from .windows import desktop_rect

# ---- 点击涟漪（录进成片的点击高亮）----
# 设计取向「只告诉看的人点了一下，不做动画表演」：小尺寸微涟漪 + 小圆点，
# 中性白配深色衬底（深底上衬底隐形、浅底上衬底提供对比，任意底色可见），
# PIL 预渲染抗锯齿（Tk canvas 的 create_oval 没有抗锯齿），全程约 240ms。
_FX_SIZE = 48       # 帧画布边长（物理 px）：最大环半径 15 + 羽化余量
_FX_STEPS = 8       # 帧数：8 × 30ms ≈ 240ms
_FX_STEP_MS = 30


def _click_ring_frame(step: int, total: int):
    """点击涟漪的第 step/total 帧（两色量化：纯白 / 纯深 / 全透明）。

    纯函数、不碰 Tk，可无头单测。环按缓出曲线（ease-out cubic）从 7 扩
    到 15、线宽 2.4→1.2 递减，圆点 3.4px 在前 55% 进度内缩到 0。

    为什么两色量化（没有中间亮度、没有部分 alpha）：注解层靠
    -transparentcolor 色键透明，Tk 抠键前会把 PhotoImage 的 alpha 与
    色键色（近黑 #010203）混合——任何部分透明的像素都会被混浊。细线
    条的抗锯齿恰恰全是部分透明像素（2026-10-25 两次真机验证：灰白环
    →黑渍→脏边，都是它）。所以只用不透明像素，中间亮度的过渡交给
    「深色包边」承担：白芯硬边 + 深色描边，边界位置由 4 倍超采样
    蒙版阈值决定（亚像素精度，肉眼平滑）。深底上白芯醒目、深边隐形；
    浅底上白芯隐去、深边是干净的单根细环——没有第三种颜色可发脏。"""
    import numpy as np
    from PIL import Image, ImageDraw
    t = 0.0 if total <= 1 else step / (total - 1)
    ease = 1.0 - (1.0 - t) ** 3
    size = _FX_SIZE
    s = 4                                  # 超采样倍数（决定边界定位精度）
    ss = size * s
    cx = cy = ss / 2

    def _mask(draw_rim, draw_core):
        rim_img = Image.new("L", (ss, ss), 0)
        core_img = Image.new("L", (ss, ss), 0)
        draw_rim(ImageDraw.Draw(rim_img))
        draw_core(ImageDraw.Draw(core_img))
        small = (size, size)
        rim_c = np.asarray(rim_img.resize(small, Image.LANCZOS)) / 255.0
        core_c = np.asarray(core_img.resize(small, Image.LANCZOS)) / 255.0
        return rim_c, core_c

    r = (7.0 + 8.0 * ease) * s
    ring_w = max(1.0, 2.4 - 1.2 * t) * s
    rim = 1.1 * s
    rr = r + rim
    dot_scale = max(0.0, 1.0 - t / 0.55)
    dr = 3.4 * s * dot_scale if dot_scale > 0 else 0.0

    def rim_shapes(d):
        d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=255,
                  width=int(round(ring_w + 2 * rim)))
        if dr >= 0.75 * s:
            d.ellipse([cx - dr - rim, cy - dr - rim,
                       cx + dr + rim, cy + dr + rim], outline=255,
                      width=int(round(2 * rim)))

    def core_shapes(d):
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=255,
                  width=int(round(ring_w)))
        if dr >= 0.75 * s:
            d.ellipse([cx - dr, cy - dr, cx + dr, cy + dr], fill=255)

    rim_c, core_c = _mask(rim_shapes, core_shapes)
    out = np.zeros((size, size, 4), np.uint8)
    white_px = core_c >= 0.55
    dark_px = (rim_c >= 0.5) & ~white_px
    out[white_px] = (245, 248, 252, 255)
    out[dark_px] = (24, 28, 36, 255)
    return Image.fromarray(out)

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
#     自己就在屏幕 (vx,vy)，子控件用相对坐标（见 `num.place` / `key_label.place`）。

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

    录制状态 = 录制区域四周的红色描边（呼吸动画）+ 小控制条（计时/停止/
    取消）。描边/悬浮条/倒计时遮罩都走 WDA_EXCLUDEFROMCAPTURE——用户看得见、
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
    blink = {"on": 0}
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
    _bf = [tk.Frame(border, bg="#e5484d", highlightthickness=0) for _ in range(4)]

    def _place_border(w, h):
        """四个 Frame 拼四周红框（canvas+transparentcolor 实测渲染异常）。"""
        B, w, h = REC_BORDER, max(32, int(w)), max(32, int(h))
        _bf[0].place(x=0, y=0, relwidth=1, height=B)               # 上
        _bf[1].place(x=0, rely=1, y=-B, relwidth=1, height=B)      # 下
        _bf[2].place(x=0, y=0, width=B, relheight=1)               # 左
        _bf[3].place(x=w - B, y=0, width=B, relheight=1)           # 右

    # ---- 控制条：红点计时 + 停止（不可录、可拖动） ----
    bar = tk.Toplevel(root)
    bar.overrideredirect(True)
    bar.attributes("-topmost", True)
    bar.configure(bg="#1d2129")
    BW, BH = 190, 40
    bar.withdraw()
    label = tk.Label(bar, text="", bg="#1d2129", fg="#e8eaed",
                     font=(_SNIP_FONT, 12, "bold"))
    label.place(x=34, y=8)
    dot = tk.Canvas(bar, width=14, height=14, bg="#1d2129", highlightthickness=0)
    dot.place(x=12, y=13)
    dot_item = dot.create_oval(2, 2, 12, 12, fill="#e5484d", outline="")
    stop_btn = tk.Button(bar, text="停止",
                         command=lambda: recorder.stop_record(False),
                         relief="flat", cursor="hand2", bg="#e5484d",
                         fg="#ffffff", activebackground="#c93a3f",
                         activeforeground="#ffffff",
                         font=(_SNIP_FONT, 9, "bold"), padx=8, bd=0)
    stop_btn.place(x=BW - 58, y=9)
    drag = {"x": 0, "y": 0}

    def start_drag(e):
        drag["x"], drag["y"] = e.x, e.y

    def do_drag(e):
        bar.geometry(f"+{bar.winfo_x() + e.x - drag['x']}"
                     f"+{bar.winfo_y() + e.y - drag['y']}")
    for _w in (bar, label):
        _w.bind("<Button-1>", start_drag)
        _w.bind("<B1-Motion>", do_drag)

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

    def _layered(_w):
        """WS_EX_LAYERED + WDA_EXCLUDEFROMCAPTURE：用户可见、录屏不采集。

        layered 单独不够——gdigrab 的 CAPTUREBLT 会把分层窗口采进画面（实测）；
        WDA_EXCLUDEFROMCAPTURE 才能把悬浮条/描边挡在成片外。"""
        hwnd = _toplevel_hwnd(_w)
        if not hwnd:
            return
        try:
            style = user32.GetWindowLongW(hwnd, -20)
            user32.SetWindowLongW(hwnd, -20, style | 0x00080000)
        except Exception as e:
            log.debug("窗口加分层样式失败（视觉效果缺失，不影响功能）：%s", e)
        _exclude_from_capture(hwnd)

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
        bx, by = _bar_screen_pos(rect, BW, BH)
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
    key_label = tk.Label(act, text="", bg="#1d2129", fg="#ffffff",
                         font=(_SNIP_FONT, 16, "bold"), padx=16, pady=8)


    pt = wintypes.POINT()
    # 修饰键集合：第二段普通键要排除它们，避免 "Alt + Alt"
    _MOD_VKS = {vk for vk, _ in _VK_MOD_ORDER} | {0x5B, 0x5C}

    def _hide_key_label():
        try:
            key_label.place_forget()
        except Exception as e:
            log.debug("隐藏热键提示标签失败（忽略）：%s", e)
        key_label.config(text="")
        ks["shown_at"] = 0.0

    _fx_frames_cache = {"frames": None}   # 涟漪帧（PhotoImage 绑定本线程 Tk，按会话缓存）

    def _fx_frames():
        """懒构建涟漪帧序列：PhotoImage 必须在本 UI 线程创建并保持引用，
        否则被 GC 后画布上的图像会消失。"""
        if _fx_frames_cache["frames"] is None:
            from PIL import ImageTk
            _fx_frames_cache["frames"] = [
                ImageTk.PhotoImage(_click_ring_frame(i, _FX_STEPS))
                for i in range(_FX_STEPS)]
        return _fx_frames_cache["frames"]

    def _show_click_ring(cx: int, cy: int) -> None:
        """点击高亮：白色涟漪（PIL 预渲染帧，抗锯齿 + 缓出淡出）。

        画在这里就会被录进画面（色键层是被合成进桌面的），所以收尾不需要
        再整条重编码贴光斑——那是长录像等几分钟的根源。"""
        try:
            frames = _fx_frames()
        except Exception:
            log.exception("点击涟漪帧渲染失败（本次点击无高亮）")
            return
        half = _FX_SIZE // 2
        try:
            item = canvas.create_image(cx - half, cy - half, anchor="nw",
                                       image=frames[0])
        except tk.TclError:
            return       # 点下的瞬间层正被销毁

        def step(i):
            if i >= len(frames):
                try:
                    canvas.delete(item)
                except tk.TclError:
                    return      # 层已随录制结束销毁
                return
            try:
                canvas.itemconfig(item, image=frames[i])
            except tk.TclError:
                return
            try:
                act.after(_FX_STEP_MS, lambda: step(i + 1))
            except tk.TclError:
                return      # 排下一帧时层已销毁
        step(0)

    def poll_action():
        """操作注解：点击高亮 + 按键气泡，都画在注解层上（会被录进成片）。

        - 点击环按**画面坐标**判定在不在录制范围内，按**屏幕坐标**画在
          注解层上（注解层铺满虚拟桌面，原点 vx,vy）——窗口模式下光标移出
          窗口就不该出现环；
        - 按键气泡只在有键按下时出现，松开后短暂停留再隐藏（不留空白框）。"""
        meta = st["meta"] or {}
        rect = st["rect"] or (0, 0, vw, vh)
        if meta.get("show_click"):
            for vk in (0x01, 0x02):
                down = bool(user32.GetAsyncKeyState(vk) & 0x8000)
                if down and not last_btn[vk]:
                    user32.GetCursorPos(ctypes.byref(pt))
                    t_rel = time.time() - st.get("t0") if st.get("t0") else -1.0
                    ox, oy = st.get("video_origin") or (rect[0], rect[1])
                    x, y = pt.x - ox, pt.y - oy
                    # 视频已开始、且光标落在录制画面内（环半径留余量）
                    if -0.05 <= t_rel and -30 <= x <= rect[2] + 30 \
                            and -30 <= y <= rect[3] + 30:
                        log.debug("点击环：屏幕(%d,%d) 画面(%d,%d) 层内(%d,%d)",
                                  pt.x, pt.y, x, y, pt.x - vx, pt.y - vy)
                        _show_click_ring(pt.x - vx, pt.y - vy)
                    else:
                        log.debug("点击未画环：t_rel=%.2f 画面坐标=(%d,%d) 画面=%dx%d",
                                  t_rel, x, y, rect[2], rect[3])
                last_btn[vk] = down
        if meta.get("show_keys"):
            down_now = {vk for vk in _VK_NAMES
                        if user32.GetAsyncKeyState(vk) & 0x8000}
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
                    key_label.config(text=" + ".join(parts))
                    # 这里减 vx 是**对的**：place() 用父窗口（act 遮罩，已在
                    # 屏幕原点 vx,vy）的相对坐标，rect 是屏幕坐标，故要折算。
                    # 别照抄到 Toplevel 的 geometry() 上——那里是屏幕坐标（见 _place_bar）。
                    key_label.place(x=(rect[0] - vx + rect[2] / 2),
                                    y=vh - 96, anchor="center")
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

    user32.GetKeyState.restype = ctypes.c_short
    f10 = {"down": False}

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
                    # 同 key_label：place() 相对 root 遮罩（已在 vx,vy），故减 vx/vy 折算
                    num.place(x=rect[0] - vx + rect[2] / 2,
                              y=rect[1] - vy + rect[3] / 2, anchor="center")
                    root.deiconify()
                    root.attributes("-alpha", 0.42)
                    # 遮罩只做视觉提示：鼠标必须能点到底下的软件——
                    # 倒计时期间用户要切窗口/点选录制对象
                    _clickthrough(root)
                    _place_bar(rect)
                    bar.deiconify()
                    _layered(bar)
                elif cmd == "hide-mask":
                    root.withdraw()
                elif cmd == "recording":
                    st.update({"phase": "rec", "t0": time.time(),
                               "meta": msg["meta"], "rect": msg["rect"],
                               "video_origin": msg.get("origin")})
                    st["hwnd"] = int((msg["meta"] or {}).get("window_hwnd") or 0)
                    rect = msg["rect"]
                    if not st["hwnd"]:
                        # 红框画在区域外圈；WDA_EXCLUDEFROMCAPTURE 保证不进成片。
                        # 屏幕坐标直接用，别减 vx/vy（见「坐标系约定」）。
                        border.geometry(_border_geometry(rect))
                        _place_border(rect[2], rect[3])
                        border.deiconify()
                        border.update_idletasks()
                        _clickthrough(border)
                    _place_bar(rect)
                    label.config(text="00:00", fg="#e8eaed")
                    meta = msg["meta"]
                    if meta.get("show_click") or meta.get("show_keys"):
                        # 按键气泡/点击高亮按需出现，这里不再预置空白框
                        act.deiconify()
                        # 注解层要录进画面：刻意不加 WDA 排除采集；
                        # 但必须点击穿透，否则环/气泡压住的地方用户点不动
                        _mouse_passthrough(act)
                elif cmd == "close":
                    cleanup_and_quit()
                    return
        except queue.Empty:
            pass
        now = time.time()
        if st["phase"] in ("countdown", "rec"):
            down = bool(user32.GetKeyState(0x79) & 0x8000)   # VK_F10
            if down and not f10["down"]:
                if st["phase"] == "rec":
                    recorder.stop_record(False)
                else:
                    abort.set()
            f10["down"] = down
        if st["phase"] == "countdown" and st["deadline"]:
            left = st["deadline"] - now
            num.config(text=str(max(1, int(left) + 1)))
            label.config(text=f"{max(1, int(left) + 1)}s 后开始", fg="#f5b609")
        elif st["phase"] == "rec":
            el = int(now - st["t0"])
            label.config(text=f"{el // 60:02d}:{el % 60:02d}")
            blink["on"] += 1
            on = (blink["on"] // 18) % 2       # ~0.6s 呼吸（33ms tick）
            dot.itemconfig(dot_item, fill="#e5484d" if on else "#7f1d1d")
            if act.state() == "normal":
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
        try:
            root.destroy()   # 会递归销毁 border/bar/act 及子控件
        except Exception as e:
            log.debug("销毁录制悬浮层失败（收尾兜底）：%s", e)
        root = bar = act = border = canvas = None
        num = label = key_label = dot = None
        _bf = None
        stop_btn = None
        dot_item = None
        # 点击涟漪的 PhotoImage 缓存同样绑本线程 Tk：不清掉的话线程退出后
        # 闭包变垃圾，被其它线程的 GC 回收就是 Tcl_AsyncDelete 闪退
        # （2026-10-25 真实事故：录完 7 秒后进程无声消失，日志无任何痕迹）
        _fx_frames_cache["frames"] = None
        # 嵌套函数本身引用上述单元格；先丢掉控件再 GC，确保 dealloc 落在本线程
        import gc as _gc
        _gc.collect()
