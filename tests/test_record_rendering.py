"""无桌面绘制回归，检查实际像素、局部刷新和透明边缘。"""
import unittest

from vigil.record_tools import ink, overlay, toolbar

try:
    from PIL import Image
except ImportError:
    Image = None


@unittest.skipUnless(Image, "需要 Pillow")
class RenderTest(unittest.TestCase):
    def assert_smooth(self, image):
        self.assertEqual(image.mode, "RGBA")
        alpha = image.getchannel("A").histogram()
        self.assertGreater(alpha[0], 0)
        self.assertGreater(alpha[255], 0)
        self.assertGreater(sum(alpha[16:240]), 10)

    def test_scaled_toolbar_and_picker(self):
        meters = [{"kind": "mic", "db": -12, "state": "active"}]
        for scale in (1, 1.25, 1.5, 2):
            for dark, mini in ((False, False), (True, True)):
                with self.subTest(scale=scale, dark=dark):
                    bar = toolbar.render(scale, "recording", 42, 150, meters, "",
                                         600, True, dark=dark, mini=mini)
                    w = toolbar.MINI_WIDTH if mini else toolbar.WIDTH
                    self.assertEqual(bar.size, (round(w*scale), round(toolbar.HEIGHT*scale)))
                    self.assert_smooth(bar)
                    self.assertEqual(bar.getpixel((0, 0))[3], 0)
                    # 控件中心与命中区使用相同缩放因子。
                    left, right = (toolbar.MINI if mini else toolbar.BUTTONS)["stop"]
                    x = round((left+right)*scale/2)
                    self.assertEqual(toolbar.hit(x/scale, 26, mini), "stop")
                    self.assertEqual(bar.getpixel((x, round(26*scale)))[3], 255)
                    strip, targets = toolbar.selection_controls(scale, dark)
                    self.assert_smooth(strip)
                    self.assertEqual([it[2] for it in targets], ["done", "cancel"])
                    self.assertLess(targets[0][1], targets[1][0])
                    self.assertLess(targets[1][1], strip.width)

    def test_ripple_and_badge_use_translucent_edges(self):
        self.assert_smooth(overlay._click_ring_frame(0, overlay._FX_STEPS))
        self.assert_smooth(toolbar.badge("Ctrl + Enter", 1.25))

    def test_ink_matches_single_bitmap_at_tile_seams(self):
        size = (790, 330)
        mask = ink.StrokeMask()
        pen = ink.Ink()
        pen.start((5, 6))
        for point in [(254, 88), (258, 92), (455, 257), (785, 120)]:
            pen.extend(point)
            mask.update(pen.strokes, size)
        self.assertEqual(mask.update(pen.strokes, size), set())
        actual = Image.new("L", size)
        for pos, tile in mask.tiles.items():
            actual.paste(tile, pos)
        reference = ink.StrokeMask()
        reference.TILE = max(size)
        reference.update(pen.strokes, size)
        self.assertEqual(actual.tobytes(), reference.tiles[0, 0].tobytes())
        self.assertGreater(sum(actual.histogram()[16:240]), 100)
        pen.extend((785, 130))
        self.assertEqual(mask.update(pen.strokes, size), {(768, 0)})
        previous = set(mask.tiles)
        pen.undo()
        self.assertEqual(mask.update(pen.strokes, size), previous)
        self.assertFalse(mask.tiles)
