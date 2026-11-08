"""长截图重叠定位与内存上限回归。"""
import random
import unittest
import importlib.util
from unittest import mock
from PIL import Image, ImageDraw
from vigil.tools.snip_scroll import ScrollStitcher, StitchError, find_overlap
from vigil.tools.snip_scroll_compose import _last_seam, compose, encode_frame

HAS_OPENCV = bool(importlib.util.find_spec('cv2') and importlib.util.find_spec('numpy'))


class ScrollTest(unittest.TestCase):
    def setUp(self):
        self.image = Image.new('RGB', (320, 900), 'white')
        draw = ImageDraw.Draw(self.image)
        rng = random.Random(88)
        for _ in range(500):
            x, y = rng.randrange(320), rng.randrange(900)
            draw.rectangle((x, y, x + 5, y + 3), fill=(rng.randrange(256), 20, 80))

    def test_scroll_stitches_exact_pixels(self):
        first = self.image.crop((0, 0, 320, 400))
        second = self.image.crop((0, 170, 320, 570))
        self.assertEqual(find_overlap(first, second), 230)
        stitch = ScrollStitcher(first)
        stitch.add(second)
        self.assertEqual(stitch.image().tobytes(), self.image.crop((0, 0, 320, 570)).tobytes())

    def test_last_seam_does_not_move_into_sticky_header(self):
        self.assertEqual(_last_seam(2002, 1759, 1270, 2560,
                                    [(1440, 0, 2024, 279)]), 2002)

    def test_background_can_repair_partly_occluded_card_without_copying_header_text(self):
        first = Image.new('RGB', (100, 120), 'white')
        draw = ImageDraw.Draw(first)
        draw.rectangle((10, 90, 50, 110), fill='red')
        second = Image.new('RGB', (100, 120), 'white')
        draw = ImageDraw.Draw(second)
        draw.rectangle((20, 14, 23, 18), fill='black')
        draw.rectangle((10, 90, 50, 110), fill='red')
        captures = [(0, encode_frame(first), 120), (80, encode_frame(second), 120)]
        result, _ = compose(captures, [[(10, 90, 51, 111), (0, 0, 100, 40)]], 100, 200)
        self.assertEqual(result.getpixel((12, 95)), (255, 255, 255))
        self.assertNotEqual(result.getpixel((21, 95)), (0, 0, 0))

    def test_overlap_ignores_fixed_sidebar(self):
        first = self.image.crop((0, 0, 320, 400))
        second = self.image.crop((0, 90, 320, 490))
        sidebar = Image.new('RGB', (240, 400), '#e7eaf0')
        draw = ImageDraw.Draw(sidebar)
        for y in range(0, 400, 25):
            draw.rectangle((5, y, 88, y + 3), fill='#8899aa')
        first.paste(sidebar, (0, 0))
        second.paste(sidebar, (0, 0))
        self.assertEqual(find_overlap(first, second), 310)
        stitch = ScrollStitcher(first)
        stitch.add(second)
        self.assertEqual(stitch.image().crop((240, 0, 320, 490)).tobytes(),
                         self.image.crop((240, 0, 320, 490)).tobytes())

    def test_overlap_with_fixed_header_keeps_body_contiguous(self):
        first = self.image.crop((0, 0, 320, 400))
        second = self.image.crop((0, 90, 320, 490))
        header = self.image.crop((0, 0, 320, 60))
        first.paste(header, (0, 0))
        second.paste(header, (0, 0))
        stitch = ScrollStitcher(first)
        stitch.add(second)
        self.assertEqual(stitch.image().tobytes(), self.image.crop((0, 0, 320, 490)).tobytes())

    @unittest.skipUnless(HAS_OPENCV, '固定浮层检测需要可选 OpenCV')
    def test_fixed_floating_card_does_not_repeat_in_long_image(self):
        page = Image.new('RGB', (320, 1000), 'white')
        draw = ImageDraw.Draw(page)
        rng = random.Random(13)
        for _ in range(900):
            x, y = rng.randrange(100, 310), rng.randrange(1000)
            draw.rectangle((x, y, x + 4, y + 2), fill=(30, 60, 100))
        frames = []
        for offset in (0, 80, 160, 240, 320):
            frame = page.crop((0, offset, 320, offset + 400))
            draw = ImageDraw.Draw(frame)
            draw.rectangle((9, 292, 86, 358), outline='#e9eaeb', width=1)
            draw.rectangle((15, 300, 80, 350), fill='#153958')
            draw.rectangle((22, 307, 73, 319), fill='#f17b38')
            frames.append(frame)
        stitch = ScrollStitcher(frames[0])
        for frame in frames[1:]:
            stitch.add(frame)
        output = stitch.image()
        self.assertEqual(output.size, (320, 720))
        self.assertEqual(output.crop((100, 0, 320, 720)).tobytes(),
                         page.crop((100, 0, 320, 720)).tobytes())
        # Keep the last visible card whole and remove all earlier fragments.
        expected = page.crop((0, 0, 100, 720))
        draw = ImageDraw.Draw(expected)
        draw.rectangle((9, 612, 86, 678), outline='#e9eaeb', width=1)
        draw.rectangle((15, 620, 80, 670), fill='#153958')
        draw.rectangle((22, 627, 73, 639), fill='#f17b38')
        self.assertEqual(output.crop((0, 0, 100, 720)).tobytes(), expected.tobytes())

    @unittest.skipUnless(HAS_OPENCV, '固定浮层检测需要可选 OpenCV')
    def test_sticky_header_never_replaces_scrolling_text(self):
        frames = []
        for offset in (0, 90, 180, 270):
            frame = self.image.crop((0, offset, 320, offset + 400))
            draw = ImageDraw.Draw(frame)
            draw.rectangle((0, 0, 319, 49), fill='#f2f2f2')
            draw.rectangle((120, 10, 230, 35), fill='#3480ef')
            draw.rectangle((10, 300, 75, 350), fill='#153958')
            frames.append(frame)
        stitch = ScrollStitcher(frames[0])
        for frame in frames[1:]:
            stitch.add(frame)
        result = stitch.image()
        self.assertEqual(result.crop((100, 50, 320, 670)).tobytes(),
                         self.image.crop((100, 50, 320, 670)).tobytes())

    @unittest.skipUnless(HAS_OPENCV, '固定浮层检测需要可选 OpenCV')
    def test_short_scroll_keeps_initial_header_unchanged(self):
        frames = []
        for offset in (0, 20, 40, 60):
            frame = self.image.crop((0, offset, 320, offset + 400))
            draw = ImageDraw.Draw(frame)
            draw.rectangle((0, 0, 319, 49), fill='#f2f2f2')
            draw.rectangle((120, 10, 124, 14), fill='#3480ef')
            frames.append(frame)
        stitch = ScrollStitcher(frames[0])
        for frame in frames[1:]:
            stitch.add(frame)
        self.assertEqual(stitch.image().crop((0, 0, 320, 50)).tobytes(),
                         frames[0].crop((0, 0, 320, 50)).tobytes())

    def test_rejects_static_and_ambiguous(self):
        first = self.image.crop((0, 0, 320, 400))
        with self.assertRaises(StitchError):
            find_overlap(first, first)
        with self.assertRaises(StitchError):
            find_overlap(Image.new('RGB', (320, 400), 'white'), Image.new('RGB', (320, 400), 'black'))

    def test_size_mismatch_rejected_without_changing_state(self):
        stitch = ScrollStitcher(self.image.crop((0, 0, 320, 400)))
        with self.assertRaises(StitchError):
            stitch.add(Image.new('RGB', (200, 300)))
        self.assertEqual(stitch.frames, 1)
        self.assertEqual(stitch.height, 400)

    def test_unrelated_view_does_not_append_a_guessed_seam(self):
        other = Image.new('RGB', (320, 400), 'white')
        draw = ImageDraw.Draw(other)
        rng = random.Random(919)
        for _ in range(300):
            x, y = rng.randrange(320), rng.randrange(400)
            draw.rectangle((x, y, x + 6, y + 3), fill=(20, 50, 90))
        stitch = ScrollStitcher(self.image.crop((0, 0, 320, 400)))
        with self.assertRaises(StitchError):
            stitch.add(other)
        self.assertEqual((stitch.frames, stitch.height), (1, 400))

    def test_compressed_frame_budget_preserves_previous_capture(self):
        stitch = ScrollStitcher(self.image.crop((0, 0, 320, 400)))
        with mock.patch('vigil.tools.snip_scroll.MAX_ENCODED_BYTES', stitch.encoded_bytes + 1):
            with self.assertRaises(StitchError):
                stitch.add(self.image.crop((0, 170, 320, 570)))
        self.assertEqual((stitch.frames, stitch.height), (1, 400))

    def test_plain_scrolling_still_works_without_optional_opencv(self):
        first = self.image.crop((0, 0, 320, 400))
        second = self.image.crop((0, 170, 320, 570))
        with mock.patch('vigil.tools.snip_scroll_match._libraries', return_value=(None, None)):
            stitch = ScrollStitcher(first)
            stitch.add(second)
            self.assertFalse(stitch.has_fixed_detection)
            self.assertEqual(stitch.image().tobytes(), self.image.crop((0, 0, 320, 570)).tobytes())

    def test_narrow_tall_selection_stitches(self):
        source = self.image.crop((100, 0, 132, 900))
        stitch = ScrollStitcher(source.crop((0, 0, 32, 500)))
        stitch.add(source.crop((0, 120, 32, 620)))
        self.assertEqual(stitch.image().tobytes(), source.crop((0, 0, 32, 620)).tobytes())

    def test_pixel_budget_rejects_growth_before_mutation(self):
        stitch = ScrollStitcher(self.image.crop((0, 0, 320, 400)))
        with mock.patch('vigil.tools.snip_scroll.MAX_PIXELS', 150_000):
            with self.assertRaises(StitchError):
                stitch.add(self.image.crop((0, 170, 320, 570)))
        self.assertEqual((stitch.frames, stitch.height), (1, 400))
