"""画笔实时预览的分段、连续性与清理。"""
import unittest
from vigil.tools.snip_pen import PenPreview, clamp_pen_point


class CanvasStub:
    def __init__(self):
        self.lines = {}
        self.next_id = 0

    def create_line(self, *coords, **options):
        self.next_id += 1
        self.lines[self.next_id] = list(coords)
        return self.next_id

    def coords(self, item, *coords):
        self.lines[item] = list(coords)

    def delete(self, item):
        del self.lines[item]


class PenPreviewTest(unittest.TestCase):
    def test_points_and_stroke_stay_inside_selection(self):
        selection = {'x': 100, 'y': 50, 'w': 200, 'h': 100}
        self.assertEqual(clamp_pen_point(-30, 400, selection, 6), (107, 143))
        self.assertEqual(clamp_pen_point(200, 90, selection, 6), (200, 90))
        self.assertEqual(clamp_pen_point(10, 10, {'x': 10, 'y': 10, 'w': 4, 'h': 4}, 6), (12, 12))

    def test_antialiased_line_does_not_paint_outside_selection(self):
        from vigil.tools.ocr_tools import _path_rgba
        selection = {'x': 100, 'y': 50, 'w': 200, 'h': 100}
        points = [clamp_pen_point(-20, -20, selection, 6),
                  clamp_pen_point(900, 900, selection, 6)]
        image, left, top = _path_rgba(points, '#ff0000', width=6)
        bounds = image.getchannel('A').getbbox()
        self.assertGreaterEqual(left + bounds[0], selection['x'])
        self.assertGreaterEqual(top + bounds[1], selection['y'])
        self.assertLessEqual(left + bounds[2], selection['x'] + selection['w'])
        self.assertLessEqual(top + bounds[3], selection['y'] + selection['h'])

    def test_long_stroke_stays_bounded_and_contiguous(self):
        canvas = CanvasStub()
        preview = PenPreview(canvas, (0, 0), '#f00', 3)
        for x in range(1, 301):
            preview.append(x, x % 13)
        lines = list(canvas.lines.values())
        self.assertGreater(len(lines), 1)
        self.assertTrue(all(len(line) <= 2 * preview.MAX_POINTS for line in lines))
        self.assertTrue(all(a[-2:] == b[:2] for a, b in zip(lines, lines[1:])))
        self.assertEqual(lines[-1][-2:], [300, 300 % 13])
        preview.clear()
        self.assertEqual(canvas.lines, {})

    def test_repeated_point_does_not_create_item(self):
        canvas = CanvasStub()
        preview = PenPreview(canvas, (2, 3), '#f00', 3)
        preview.append(2, 3)
        self.assertEqual(canvas.lines, {})
