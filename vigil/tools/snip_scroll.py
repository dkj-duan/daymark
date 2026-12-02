"""滚动截图拼接：按独特图像片段确认重叠，内存按输出像素设限。"""
from .snip_scroll_compose import compose, encode_frame
from .snip_scroll_match import FixedRegions, anchor_displacement, fixed_regions

# 独立限制每帧和最终像素。48 MP 可保存近六个 4K 视口，内存仍可预估。
MAX_FRAME_PIXELS = 16_000_000
MAX_PIXELS = 48_000_000
MAX_FRAMES = 120
MAX_ENCODED_BYTES = 64 * 1024 * 1024


class StitchError(ValueError):
    """画面不适合可靠拼接。"""


class StitchLimitError(StitchError):
    """长图已触及采集预算，已确认的内容仍可导出。"""


def find_overlap(previous, current):
    """检测向下滚动的重叠高度；纹理不足或结果不明确时拒绝拼接。"""
    if previous.size != current.size:
        raise StitchError('画面尺寸变化，请重新开始')
    displacement = anchor_displacement(previous, current)
    if displacement is None:
        if previous == current:
            raise StitchError('画面没有变化，请先向下滚动')
        raise StitchError('找不到可靠重叠，请回滚后小步继续')
    if displacement < 0:
        raise StitchError('检测到反向滚动，请回到已拼接位置后向下滚动')
    return previous.height - displacement


class ScrollStitcher:
    def __init__(self, first):
        if first.width * first.height > MAX_FRAME_PIXELS:
            raise StitchError('截图区域过大，请缩小选区')
        self.previous = first.convert('RGB')
        # 首屏已经持有原图。等后台确认下一帧时再压缩，提高控制条出现速度。
        self.captures = []
        self.regions = []
        self.encoded_bytes = 0
        self.unresolved = 0
        self.has_fixed_detection = True
        self.height = first.height
        self.width = first.width
        self.frames = 1

    def add(self, frame):
        if self.frames >= MAX_FRAMES:
            raise StitchLimitError('达到帧数上限，可导出已拼接部分')
        overlap = find_overlap(self.previous, frame)
        new_height = self.height + frame.height - overlap
        if self.width * new_height > MAX_PIXELS:
            raise StitchLimitError('达到尺寸上限，可导出已拼接部分')
        current = frame.convert('RGB')
        encoded = encode_frame(current)
        first_encoded = encode_frame(self.previous) if self.frames == 1 else b''
        new_size = self.encoded_bytes + len(first_encoded) + len(encoded)
        if new_size > MAX_ENCODED_BYTES:
            raise StitchLimitError('达到内存上限，可导出已拼接部分')
        regions = fixed_regions(self.previous, current, current.height - overlap)
        if regions is None:
            self.has_fixed_detection = False
            regions = FixedRegions()
        self.regions.append(regions)
        if first_encoded:
            self.captures.append((0, first_encoded, self.previous.height))
        self.captures.append((self.height - overlap, encoded, current.height))
        self.encoded_bytes = new_size
        self.previous = current
        self.height = new_height
        self.frames += 1

    def image(self):
        if self.frames == 1:
            return self.previous.copy()
        image, self.unresolved = compose(self.captures, self.regions, self.width, self.height)
        return image
