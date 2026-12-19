"""录制画笔。Tk 线程维护画布，窗口采集线程只读取不可变的笔画快照。"""
from __future__ import annotations

from . import layered


BLUE = "#2563eb"
STROKE = 4


class StrokeMask:
    """只重绘落笔处的局部蒙版。窗口抓帧和桌面合成各自缓存，不跨线程共享图片。"""

    TILE = 256

    def __init__(self):
        self.lines = ()
        self.size = None
        self.tiles = {}

    def update(self, lines, size):
        if self.lines is lines and self.size == size:
            return set()
        before = self.lines
        old_size = self.size
        self.lines, self.size = lines, size
        changed = set()
        if before and old_size == size and len(lines) >= len(before) and (
                before[:-1] == lines[:len(before)-1]
                and lines[len(before)-1][:len(before[-1])] == before[-1]):
            # 上次之后可能跨过多个鼠标事件，保留前一段的终点使接缝连续。
            start = len(before) - 1
            tail = lines[start][len(before[-1])-1:]
            lines = ((tail,) if len(tail) > 1 else ()) + lines[start+1:]
        else:
            changed.update(self.tiles)
            self.tiles.clear()
        for line in lines:
            for a, b in zip(line, line[1:]):
                self._segment(a, b, changed)
        return changed

    def _segment(self, a, b, changed):
        from PIL import Image, ImageChops, ImageDraw
        radius = STROKE // 2
        pad = radius + 2
        x0, x1 = sorted((a[0], b[0]))
        y0, y1 = sorted((a[1], b[1]))
        # 限制快速划过大屏时的临时位图尺寸，长线段分块绘制。
        step = self.TILE
        for y in range(max(0, y0-pad)//step*step, min(self.size[1], y1+pad+1), step):
            for x in range(max(0, x0-pad)//step*step, min(self.size[0], x1+pad+1), step):
                w, h = min(step, self.size[0]-x), min(step, self.size[1]-y)
                l, t = max(x, x0-pad), max(y, y0-pad)
                r, d = min(x+w, x1+pad+1), min(y+h, y1+pad+1)
                mask = Image.new("L", ((r-l)*4, (d-t)*4))
                draw = ImageDraw.Draw(mask)
                pts = [((px-l)*4+2, (py-t)*4+2) for px, py in (a, b)]
                draw.line(pts, fill=255, width=STROKE*4)
                rad = radius*4
                for cx, cy in pts:
                    draw.ellipse((cx-rad, cy-rad, cx+rad-1, cy+rad-1), fill=255)
                if mask.getbbox() is None:
                    continue
                # BOX 直接算像素覆盖率，笔迹周围不产生锐化光晕。
                patch = mask.resize((r-l, d-t), Image.Resampling.BOX)
                if (x, y) not in self.tiles:
                    self.tiles[x, y] = Image.new("L", (w, h))
                tile = self.tiles[x, y]
                prev = tile.crop((l-x, t-y, r-x, d-y))
                tile.paste(ImageChops.lighter(prev, patch), (l-x, t-y))
                changed.add((x, y))


class Ink:
    def __init__(self):
        self.strokes = ()
        self.active = False
        self._mask = StrokeMask()

    def start(self, point):
        self.strokes += ((point, point),)

    def extend(self, point):
        if not self.strokes:
            return
        line = self.strokes[-1]
        x, y = line[-1]
        if abs(point[0] - x) + abs(point[1] - y) >= 2:
            self.strokes = self.strokes[:-1] + (line + (point,),)

    def undo(self):
        self.strokes = self.strokes[:-1]

    def clear(self):
        self.strokes = ()
        self._mask = StrokeMask()

    def apply(self, data, width, height):
        """PrintWindow 不会捕获桌面注解层，直接把笔画合到原始 BGRA 帧。"""
        strokes = self.strokes
        if not strokes:
            return data
        from PIL import Image
        mask = self._mask
        mask.update(strokes, (width, height))
        image = Image.frombytes("RGBA", (width, height), data)
        for (x, y), tile in mask.tiles.items():
            image.paste((235, 99, 37, 255), (x, y, x+tile.width, y+tile.height), tile)
        return image.tobytes()


class DrawingLayer:
    """只在画笔模式拦截录制区域内的鼠标，右键或 Esc 退出并保留笔迹。"""

    def __init__(self, root, canvas, origin, bar):
        import tkinter as tk
        self.ink = Ink()
        self.canvas = canvas
        self.origin = origin
        self.bar = bar
        self.rect = None
        self.last = None
        self.drawing = False
        self.mask = StrokeMask()
        self.layers = {}
        glass = self.glass = tk.Toplevel(root)
        glass.withdraw()
        glass.overrideredirect(True)
        glass.attributes("-topmost", True)
        glass.attributes("-alpha", 0.01)
        glass.configure(cursor="crosshair")
        glass.bind("<ButtonPress-1>", self.begin)
        glass.bind("<B1-Motion>", self.move)
        glass.bind("<ButtonRelease-1>", self.end)
        glass.bind("<ButtonPress-3>", lambda _: self.enable(False))

    def position(self, rect):
        if rect != self.rect:
            self.rect = rect
            x, y, w, h = rect
            self.glass.geometry(f"{w}x{h}+{x}+{y}")
        self.refresh()

    def enable(self, enabled):
        self.ink.active = enabled
        self.drawing = False
        if enabled:
            self.glass.deiconify()
            self.glass.lift()
            self.bar.lift()
        else:
            self.glass.withdraw()

    def begin(self, event):
        self.drawing = True
        self.ink.start((event.x, event.y))
        self.refresh()

    def move(self, event):
        if self.drawing:
            w, h = self.rect[2:]
            self.ink.extend((max(0, min(w-1, event.x)), max(0, min(h-1, event.y))))
            self.refresh()

    def end(self, event):
        self.move(event)
        self.drawing = False

    def refresh(self):
        lines = self.ink.strokes
        if self.last and self.last[0] == self.rect and self.last[1] is lines:
            return
        moved = self.last is None or self.last[0] != self.rect
        self.last = self.rect, lines
        if not self.rect:
            return
        ox, oy, width, height = self.rect
        from PIL import Image
        dirty = self.mask.update(lines, (width, height))
        if moved:
            dirty.update(self.mask.tiles)
        for key in dirty:
            if key not in self.mask.tiles:
                if key in self.layers:
                    self.layers.pop(key).close()
                continue
            tile = self.mask.tiles[key]
            image = Image.new("RGBA", tile.size, BLUE)
            image.putalpha(tile)
            if key not in self.layers:
                self.layers[key] = layered.Annotation(self.canvas, self.origin)
            self.layers[key].show(image, (ox+key[0], oy+key[1]))
        if dirty:
            self.bar.lift()

    def _close_layers(self):
        for layer in self.layers.values():
            layer.close()
        self.layers.clear()

    def close(self):
        self._close_layers()
        # 显式切断控件引用，避免 Tcl 对象被其他线程回收。
        self.canvas = self.glass = self.bar = None
