"""长截图缩略预览：增量更新和位置不遮挡选区。"""
import unittest
from PIL import Image
from vigil.tools.snip_scroll_preview import PreviewBuffer, preview_position


class PreviewTest(unittest.TestCase):
    def test_preview_grows_with_new_content(self):
        preview = PreviewBuffer(Image.new('RGB', (200, 300), 'red'))
        preview.append(Image.new('RGB', (200, 100), 'blue'))
        image = preview.image()
        self.assertEqual(image.size, (180, 360))
        self.assertEqual(image.getpixel((20, 20)), (255, 0, 0))
        self.assertEqual(image.getpixel((20, 340)), (0, 0, 255))

    def test_preview_memory_is_bounded(self):
        preview = PreviewBuffer(Image.new('RGB', (200, 300), 'red'))
        for _ in range(100):
            preview.append(Image.new('RGB', (200, 300), 'blue'))
        self.assertLessEqual(preview.image().height, 4096)

    def test_position_prefers_right_then_left(self):
        self.assertEqual(preview_position((100, 100, 400, 500), (180, 300),
                                          (0, 0, 1000, 800)), (410, 100))
        self.assertEqual(preview_position((600, 100, 950, 500), (180, 300),
                                          (0, 0, 1000, 800)), (410, 100))
