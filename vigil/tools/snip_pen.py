"""截图画笔的增量画布预览，不依赖 Tk；最终抗锯齿成图由截图层负责。"""
import math


def pen_margin(width):
    return math.ceil(width / 2) + 4


def clamp_pen_point(x, y, selection, width):
    """留出笔刷半径和抗锯齿边缘，画布预览与最终笔迹都不越过选区。"""
    margin = pen_margin(width)
    x0, y0 = selection['x'], selection['y']
    w, h = selection['w'], selection['h']
    mx, my = min(margin, w / 2), min(margin, h / 2)
    return (max(x0 + mx, min(x, x0 + w - mx)),
            max(y0 + my, min(y, y0 + h - my)))


class PenPreview:
    """每段限制点数，避免每次鼠标事件重绘整条不断增长的路径。"""

    MAX_POINTS = 32

    def __init__(self, canvas, start, color, width):
        self.canvas = canvas
        self.points = [tuple(start)]
        self.items = []
        self.color = color
        self.width = width

    def append(self, x, y):
        point = (x, y)
        if point == self.points[-1]:
            return
        if len(self.points) >= self.MAX_POINTS:
            self.points = [self.points[-1]]
        self.points.append(point)
        coords = [coordinate for pair in self.points for coordinate in pair]
        if len(self.points) == 2:
            self.items.append(self.canvas.create_line(
                *coords, fill=self.color, width=self.width,
                capstyle='round', joinstyle='round'))
        else:
            self.canvas.coords(self.items[-1], *coords)

    def clear(self):
        for item in self.items:
            self.canvas.delete(item)
        self.items.clear()
