"""悬浮控制条。所有坐标为逻辑像素，绘制和命中使用相同的缩放比例。"""
from __future__ import annotations

from functools import lru_cache

from . import layered
from ._base import log
from .capture import _real_hwnd, _exclude_from_capture

WIDTH, HEIGHT = 632, 52
MINI_WIDTH = 248
KEY = "#010203"
BUTTONS = {"zoom": (151, 220), "pause": (226, 301), "stop": (307, 384),
           "mic": (390, 441), "speaker": (445, 496), "pen": (500, 550),
           "undo": (554, 587), "fold": (591, 624)}
MINI = {"pause": (125, 160), "stop": (164, 199), "fold": (203, 240)}


def dock(x, y, width, height, screens, snap=18):
    """吸附到最近显示器的内边，支持负坐标和不同分辨率的副屏。"""
    def clamp(v, start, end):
        if v <= start + snap:
            return start
        if v >= end - snap:
            return max(start, end)
        return v
    candidates = [(clamp(x, m["x"]+8, m["x"]+m["w"]-width-8),
                   clamp(y, m["y"]+8, m["y"]+m["h"]-height-8)) for m in screens]
    return min(candidates, key=lambda p: (x-p[0])**2 + (y-p[1])**2)


def avoid(x, y, width, height, pointer, screens):
    """拖选或落笔时移到同屏另一边，普通悬停时仍能操作按钮。"""
    px, py = pointer
    if not (x-32 <= px <= x+width+32 and y-32 <= py <= y+height+32):
        return None
    screen = next((m for m in screens if m["x"] <= x < m["x"]+m["w"]
                   and m["y"] <= y < m["y"]+m["h"]), screens[0])
    new_y = screen["y"] if py > screen["y"] + screen["h"]/2 else screen["y"] + screen["h"]
    return dock(x, new_y, width, height, [screen])


def hit(x, y, mini=False):
    if 8 <= y < 44:
        for name, (left, right) in (MINI if mini else BUTTONS).items():
            if left <= x < right:
                return name
    return ""


@lru_cache(maxsize=48)
def _font(size, digits=False):
    from PIL import ImageFont
    names = ("seguisb.ttf", "segoeui.ttf") if digits else ("msyhbd.ttc", "msyh.ttc", "simhei.ttf")
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


class Surface:
    """按物理尺寸超采样，在预乘 alpha 空间缩小，圆角不会混入色键底色。"""

    def __init__(self, width, height, scale):
        from PIL import Image, ImageDraw
        self.size = round(width * scale), round(height * scale)
        self.factor = 4 if scale <= 1.25 else 3
        self.k = self.factor * scale
        self.image = Image.new("RGBA", tuple(i * self.factor for i in self.size))
        self.draw = ImageDraw.Draw(self.image)

    def rect(self, left, top, right, bottom, radius, color, edge=None):
        k = self.k
        self.draw.rounded_rectangle(
            (round(left*k), round(top*k), round(right*k)-1, round(bottom*k)-1),
            radius=round(radius*k), fill=color, outline=edge, width=max(1, round(k)))

    def circle(self, x, y, r, color):
        self.rect(x-r, y-r, x+r, y+r, r, color)

    def text(self, x, y, label, color, size=12, digits=False, center=False):
        k = self.k
        face = _font(round(size*k), digits)
        l, t, r, b = self.draw.textbbox((0, 0), label, font=face)
        dx = (l + r) / 2 if center else l
        self.draw.text((round(x*k - dx), round(y*k - (t+b)/2)), label, fill=color, font=face)

    def finish(self):
        from PIL import Image
        return self.image.resize(self.size, Image.Resampling.LANCZOS)


def palette(dark):
    return (
        ("#181818", "#eff1f5", "#929aa8", "#22262d", "#30353e", "#3b82f6", "#1d2b42")
        if dark else
        ("#ffffff", "#1d2129", "#657184", "#f7f9fc", "#e5eaf2", "#2563eb", "#eef4ff"))


def selection_controls(scale, dark):
    surface = Surface(208, 44, scale)
    bg, fg, _, soft, edge, primary, _ = palette(dark)
    surface.rect(0, 0, 208, 44, 12, bg, edge)
    targets = []
    for x, label, action in [(12, "开始录制", "done"), (108, "取消", "cancel")]:
        active = action == "done"
        surface.rect(x, 6, x+88, 38, 8, primary if active else soft, None if active else edge)
        surface.text(x+44, 22, label, "#ffffff" if active else fg, 13, center=True)
        targets.append((round(x*scale), round((x+88)*scale), action))
    return surface.finish(), targets


def badge(label, scale, size=14):
    face = _font(round(size*scale))
    l, _, r, _ = face.getbbox(label)
    width = round((r-l)/scale) + 32
    surface = Surface(width, size+16, scale)
    surface.rect(0, 0, width, size+16, 9, "#1d2129")
    surface.text(width/2, (size+16)/2, label, "#ffffff", size, center=True)
    return surface.finish()


def meter_level(meters):
    db = max((m["db"] for m in meters), default=-60)
    return sum(db > -60 + i*12 for i in range(5))


def render(scale, phase, seconds, percent, meters, hover, limit, zoom_available,
           dark=False, mini=False, pen=False):
    surface = Surface(MINI_WIDTH if mini else WIDTH, HEIGHT, scale)
    pill, text, circle = surface.rect, surface.text, surface.circle
    paused = phase == "paused"
    waiting = phase == "countdown"
    enabled = phase in ("recording", "paused")
    bg, fg, muted, soft, edge, primary, weak = palette(dark)
    accent = primary if phase == "recording" else muted
    pill(1, 1, (MINI_WIDTH if mini else WIDTH)-1, HEIGHT-1, 15, bg, edge)
    for x in (12, 17):
        for y in (20, 26, 32):
            circle(x, y, 1.25, muted)
    circle(35, 26, 8, weak)
    circle(35, 26, 4.5, accent)
    stamp = f"{seconds//3600:02}:{seconds//60%60:02}:{seconds%60:02}"
    if waiting:
        text(50, 26, f"{seconds} 秒后开始" if seconds else "准备录制", accent, 13)
    else:
        text(49, 26, stamp, accent if paused else fg, 15, digits=True)
        if limit:
            pill(49, 39, 115, 41, 1, edge)
            length = min(66, 66 * seconds / limit)
            if length > 1:
                pill(49, 39, 49 + length, 41, 1, accent)

    def button(name, label, selected=False, disabled=False, solid=False, checked=False):
        left, right = (MINI if mini else BUTTONS)[name]
        hot = not disabled and (selected or hover == name)
        fill = primary if solid else weak if hot else soft
        color = "#ffffff" if solid else muted if disabled else primary if hot else fg
        pill(left, 8, right, 44, 9, fill, primary if hot else edge)
        cx = (left+right)/2
        if checked:
            text(cx-7, 26, label, color, center=True)
            k = surface.k
            surface.draw.line([(round(k*(cx+dx)), round(k*y)) for dx, y in [(8, 26), (11, 29), (17, 23)]],
                              fill=color, width=round(1.7*k), joint="curve")
        elif mini and name == "pause":
            if paused:
                k = surface.k
                surface.draw.polygon([(k*(cx+x), k*y) for x, y in [(-4, 19), (6, 26), (-4, 33)]], fill=color)
            else:
                for dx in (-5, 2):
                    pill(cx+dx, 20, cx+dx+3, 32, 1, color)
        elif mini and name == "stop":
            pill(cx-5, 21, cx+5, 31, 1.5, color)
        else:
            text(cx, 26, label, color, center=True)

    if mini:
        button("pause", "", disabled=not enabled, solid=paused)
        button("stop", "", solid=not paused)
        button("fold", "展开")
    else:
        level = meter_level(meters)
        for i, h in enumerate((4, 8, 12, 16, 20)):
            color = primary if level > i else edge
            pill(124+i*4, 26-h/2, 126+i*4, 26+h/2, 1, color)
        button("zoom", f"跟随 {percent/100:g}×" if percent else "跟随", bool(percent),
               not enabled or not zoom_available)
        button("pause", "继续  F9" if paused else "暂停  F9", disabled=not enabled, solid=paused)
        button("stop", "取消 F10" if waiting else "停止 F10", solid=not paused)
        for kind, label in (("mic", "麦克"), ("speaker", "系统")):
            track = next((m for m in meters if m["kind"] == kind), None)
            suffix = " —" if not track else " ×" if track.get("muted") else ""
            if track and track["state"] in ("failed", "stalled"):
                suffix = " !"
            button(kind, label + suffix, bool(track and not track.get("muted")), not track, checked=not suffix)
        button("pen", "退出" if pen else "画笔", pen, phase != "recording")
        button("undo", "撤销", disabled=not enabled)
        button("fold", "收起")
    return surface.finish()


def paint(canvas, scale, *state):
    """Tk 管理拖动与点击，Windows 合成半透明像素。色键仅供不支持分层的环境。"""
    image = render(scale, *state)
    bar = canvas.master
    if not getattr(canvas, "_keyed", False):
        hwnd = _real_hwnd(bar)
        try:
            layered.set_layered(hwnd, True)
            layered.blit(hwnd, image)
            if not _exclude_from_capture(hwnd):
                raise OSError("控制条无法排除采集")
            return
        except (OSError, AttributeError):
            log.warning("逐像素合成不可用，控制条切换到色键模式", exc_info=True)
            canvas._keyed = True
            if hwnd:
                layered.set_layered(hwnd, False)
            bar.attributes("-transparentcolor", KEY)
            _exclude_from_capture(bar)

    from PIL import ImageTk
    image.putalpha(image.getchannel("A").point(lambda a: 255 if a >= 128 else 0))
    canvas._bar_image = ImageTk.PhotoImage(image, master=canvas)
    canvas.delete("all")
    canvas.create_image(0, 0, image=canvas._bar_image, anchor="nw")
