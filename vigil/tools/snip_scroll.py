"""滚动截图拼接：使用 Pillow 的低分辨率匹配，内存按输出像素设限。"""
from PIL import Image, ImageChops, ImageStat
from .snip_scroll_compose import compose, encode_frame
from .snip_scroll_match import edge_displacement, fixed_regions

MAX_PIXELS = 16_000_000
MAX_FRAMES = 120
MAX_ENCODED_BYTES = 32 * 1024 * 1024


class StitchError(ValueError):
    """画面不适合可靠拼接。"""


def _thumbnail(image):
    return image.convert('L').resize((64, 160), Image.Resampling.BILINEAR)


def _candidate_overlap(a, b):
    """只对有变化的纵向区域匹配，固定侧栏不会压低整个画面的匹配度。"""
    if ImageChops.difference(a, b).getbbox() is None:
        return None
    if ImageStat.Stat(a).stddev[0] < 5 or ImageStat.Stat(b).stddev[0] < 5:
        return None
    width, height = a.size
    scores = []
    for overlap in range(24, height - 1):
        diff = ImageChops.difference(a.crop((0, height - overlap, width, height)),
                                     b.crop((0, 0, width, overlap)))
        scores.append((ImageStat.Stat(diff).mean[0], overlap))
    score, overlap = min(scores)
    alternatives = [s for s, n in scores if abs(n - overlap) > 3]
    if score > 12 or min(alternatives, default=255) - score < 1:
        return None
    return score, overlap


def find_overlap(previous, current):
    """检测向下滚动的重叠高度；纹理不足或结果不明确时拒绝拼接。"""
    if previous.size != current.size:
        raise StitchError('画面尺寸变化，请重新开始')
    a, b = _thumbnail(previous), _thumbnail(current)
    if ImageChops.difference(a, b).getbbox() is None:
        raise StitchError('画面没有变化，请先向下滚动')
    height = previous.height
    shift = edge_displacement(previous, current)
    if shift is not None:
        coarse = height - shift
        x0, x1 = 0, previous.width
    else:
        candidates = []
        for left, right in ((0, 64), (0, 16), (16, 32), (32, 48), (48, 64)):
            match = _candidate_overlap(a.crop((left, 0, right, 160)),
                                       b.crop((left, 0, right, 160)))
            if match is not None:
                candidates.append((*match, left, right))
        if not candidates:
            raise StitchError('拼接位置不明确，请放慢滚动并保留重叠内容')
        _, overlap, left, right = min(candidates)
        coarse = round(overlap * height / 160)
        x0 = previous.width * left // 64
        x1 = max(x0 + 1, previous.width * right // 64)
    a = previous.crop((x0, 0, x1, height)).convert('L').resize((96, height), Image.Resampling.BILINEAR)
    b = current.crop((x0, 0, x1, height)).convert('L').resize((96, height), Image.Resampling.BILINEAR)
    radius = max(3, height // 160 + 2)
    candidates = range(max(1, coarse - radius), min(height - 1, coarse + radius) + 1)
    def difference(n):
        return ImageStat.Stat(ImageChops.difference(
            a.crop((0, height - n, 96, height)), b.crop((0, 0, 96, n)))).mean[0]
    return min(candidates, key=difference)


class ScrollStitcher:
    def __init__(self, first):
        if first.width * first.height > MAX_PIXELS:
            raise StitchError('截图区域过大，请缩小选区')
        self.previous = first.convert('RGB')
        encoded = encode_frame(self.previous)
        if len(encoded) > MAX_ENCODED_BYTES:
            raise StitchError('选区图像过大，请缩小选区')
        self.captures = [(0, encoded, first.height)]
        self.regions = []
        self.encoded_bytes = len(encoded)
        self.unresolved = 0
        self.has_fixed_detection = True
        self.height = first.height
        self.width = first.width
        self.frames = 1

    def add(self, frame):
        if self.frames >= MAX_FRAMES:
            raise StitchError('已达到截图帧数上限，请完成并保存')
        overlap = find_overlap(self.previous, frame)
        new_height = self.height + frame.height - overlap
        if self.width * new_height > MAX_PIXELS:
            raise StitchError('已达到长图尺寸上限，请完成并保存')
        current = frame.convert('RGB')
        encoded = encode_frame(current)
        if self.encoded_bytes + len(encoded) > MAX_ENCODED_BYTES:
            raise StitchError('长截图已达到内存上限，请完成并保存')
        regions = fixed_regions(self.previous, current, current.height - overlap)
        if regions is None:
            self.has_fixed_detection = False
            regions = []
        self.regions.append(regions)
        self.captures.append((self.height - overlap, encoded, current.height))
        self.encoded_bytes += len(encoded)
        self.previous = current
        self.height = new_height
        self.frames += 1

    def image(self):
        image, self.unresolved = compose(self.captures, self.regions, self.width, self.height)
        return image
