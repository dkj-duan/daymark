"""长截图重叠定位与内存上限回归。"""
import random
import unittest
import importlib.util
from unittest import mock
from PIL import Image, ImageDraw
from vigil.tools.snip_scroll import ScrollStitcher, StitchError, find_overlap
from vigil.tools.snip_scroll_compose import _last_seam, compose, encode_frame
from vigil.tools.snip_scroll_match import FixedRegions

HAS_OPENCV = bool(importlib.util.find_spec('cv2') and importlib.util.find_spec('numpy'))


def _card_page(width=420, height=1050):
    page = Image.new('RGB', (width, height), '#f8fbff')
    draw = ImageDraw.Draw(page)
    rng = random.Random(523)
    for index, y in enumerate(range(18, height - 52, 58)):
        draw.rounded_rectangle((10, y, width - 12, y + 49), radius=7,
                               fill=(207, 224 + index % 18, 241))
        draw.text((22, y + 9), f'Section {index:02d}', fill='#183859')
        for _ in range(60):
            x, row = rng.randrange(20, width - 18), y + rng.randrange(5, 44)
            draw.line((x, row, x + 5, row), fill=(44, 75, rng.randrange(112, 192)))
    return page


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

    def test_first_frame_is_not_encoded_before_a_second_frame_is_confirmed(self):
        first = self.image.crop((0, 0, 320, 400))
        with mock.patch('vigil.tools.snip_scroll.encode_frame') as encode:
            stitch = ScrollStitcher(first)
            self.assertEqual(stitch.image().tobytes(), first.tobytes())
            encode.assert_not_called()

    def test_scroll_displacement_uses_body_instead_of_repeated_card_spacing(self):
        page = _card_page(820, 1660)
        offsets = (0, 200, 400, 600, 800, 1000, 1059)
        frames = []
        for y in offsets:
            frame = page.crop((72, 94 + y, 687, 593 + y))
            draw = ImageDraw.Draw(frame)
            draw.rectangle((0, 0, 614, 44), fill='#173a61')
            draw.rectangle((0, 456, 614, 498), fill='#214355')
            draw.rectangle((469, 363, 591, 406), fill='#a72740')
            draw.text((12, 12), 'Fixed heading', fill='white')
            draw.text((12, 466), 'Fixed footer', fill='white')
            draw.text((482, 372), 'Floating action', fill='white')
            frames.append(frame)
        for index, (first, second) in enumerate(zip(frames, frames[1:])):
            with self.subTest(offset=offsets[index + 1]):
                expected = offsets[index + 1] - offsets[index]
                self.assertEqual(first.height - find_overlap(first, second), expected)

    def test_scrolling_up_does_not_append_rows(self):
        first = self.image.crop((0, 150, 320, 550))
        second = self.image.crop((0, 80, 320, 480))
        with self.assertRaisesRegex(StitchError, '反向滚动'):
            find_overlap(first, second)

    def test_fast_jump_cannot_join_non_overlapping_repeated_sections(self):
        page = _card_page(820, 1800)
        first = page.crop((72, 94, 687, 593))
        for offset in (600, 800, 1000, 1120):
            current = page.crop((72, 94 + offset, 687, 593 + offset))
            with self.subTest(offset=offset), self.assertRaisesRegex(StitchError, '可靠重叠'):
                find_overlap(first, current)

    def test_edge_anchors_can_match_after_a_brightness_change(self):
        first = self.image.crop((0, 0, 320, 400)).point(lambda value: max(0, value - 25))
        current = self.image.crop((0, 130, 320, 530)).point(lambda value: max(0, value - 30))
        self.assertEqual(find_overlap(first, current), 270)

    def test_last_seam_does_not_move_into_sticky_header(self):
        self.assertEqual(_last_seam(2002, 1759, 1270, 2560,
                                    [(1440, 0, 2024, 279)]), 2002)

    @unittest.skipUnless(HAS_OPENCV, '固定区域检测需要可选 OpenCV')
    def test_repeated_card_layout_is_not_reported_as_unrepaired(self):
        page = _card_page()
        frames = [page.crop((0, offset, 420, offset + 480))
                  for offset in (0, 116, 232, 348, 464, 522)]
        stitch = ScrollStitcher(frames[0])
        for frame in frames[1:]:
            stitch.add(frame)
        self.assertEqual(stitch.image().tobytes(), page.crop((0, 0, 420, 1002)).tobytes())
        self.assertEqual(stitch.unresolved, 0)

    @unittest.skipUnless(HAS_OPENCV, '固定区域检测需要可选 OpenCV')
    def test_fixed_footer_is_kept_only_at_end_without_losing_body_rows(self):
        self._assert_fixed_layout_is_exact(has_floating=False)

    @unittest.skipUnless(HAS_OPENCV, '固定区域检测需要可选 OpenCV')
    def test_short_last_step_keeps_fixed_card_whole_with_header_and_footer(self):
        self._assert_fixed_layout_is_exact(has_floating=True)

    def _assert_fixed_layout_is_exact(self, has_floating):
        page = _card_page()
        width, frame_height = 420, 480
        header = Image.new('RGB', (width, 53), '#123d67')
        footer = Image.new('RGB', (width, 49), '#243c44')
        floating = Image.new('RGB', (117, 77), '#a72740')
        floating_mask = Image.new('L', floating.size)
        ImageDraw.Draw(floating_mask).rounded_rectangle((0, 0, 116, 76), radius=9, fill=255)
        ImageDraw.Draw(header).text((14, 14), 'Fixed Header', fill='white')
        ImageDraw.Draw(footer).text((14, 14), 'Fixed Footer', fill='white')
        ImageDraw.Draw(floating).text((12, 20), 'Floating card', fill='white')
        frames = []
        for offset in (0, 116, 232, 348, 464, 522):
            frame = page.crop((0, offset, width, offset + frame_height))
            frame.paste(header, (0, 0))
            frame.paste(footer, (0, frame_height - footer.height))
            if has_floating:
                frame.paste(floating, (288, 290), floating_mask)
            frames.append(frame)
        stitch = ScrollStitcher(frames[0])
        for frame in frames[1:]:
            stitch.add(frame)
        expected = page.crop((0, 0, width, 1002))
        expected.paste(header, (0, 0))
        expected.paste(footer, (0, expected.height - footer.height))
        if has_floating:
            expected.paste(floating, (288, 812), floating_mask)
        self.assertEqual(stitch.image().tobytes(), expected.tobytes())
        self.assertEqual(stitch.unresolved, 0)

    def test_report_when_body_is_hidden_by_fixed_regions_in_every_frame(self):
        frame = Image.new('RGB', (100, 120), 'white')
        draw = ImageDraw.Draw(frame)
        draw.rectangle((0, 0, 99, 29), fill='blue')
        draw.rectangle((0, 100, 99, 119), fill='red')
        captures = [(offset, encode_frame(frame), 120) for offset in (0, 90, 180)]
        # The same document rows are behind the earlier footer and later header.
        evidence = bytes(100) + bytes([128]) * 20
        regions = [FixedRegions(header=30, footer=20, evidence_size=(1, 120),
                                evidence_bits=evidence)] * 2
        output, unresolved = compose(captures, regions, 100, 300)
        self.assertEqual(output.size, (100, 300))
        self.assertGreater(unresolved, 0)

    def test_background_can_repair_partly_occluded_card_without_copying_header_text(self):
        first = Image.new('RGB', (100, 120), 'white')
        draw = ImageDraw.Draw(first)
        draw.rectangle((10, 90, 50, 110), fill='red')
        second = Image.new('RGB', (100, 120), 'white')
        draw = ImageDraw.Draw(second)
        draw.rectangle((20, 14, 23, 18), fill='black')
        draw.rectangle((10, 90, 50, 110), fill='red')
        captures = [(0, encode_frame(first), 120), (80, encode_frame(second), 120)]
        regions = [FixedRegions(header=40, floating=((10, 90, 51, 111),))]
        result, _ = compose(captures, regions, 100, 200)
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
