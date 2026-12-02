"""Locate scrolling displacement and fixed screen elements for long captures.

Pillow 负责位移匹配。缺少 OpenCV 时仍可拼接，固定区域检测降级。
"""
from functools import lru_cache
import logging
from typing import NamedTuple

log = logging.getLogger('vigil.snip_scroll')
_EDGE_LEVELS = tuple(level // 24 * 24 for level in range(256))


class FixedRegions(NamedTuple):
    """固定边缘走拼接接缝，独立浮层按重叠画面修补。"""

    header: int = 0
    footer: int = 0
    floating: tuple[tuple[int, int, int, int], ...] = ()
    evidence_size: tuple[int, int] = (0, 0)
    evidence_bits: bytes = b''

    def boxes(self, width, height):
        boxes = list(self.floating)
        if self.header:
            boxes.append((0, 0, width, self.header))
        if self.footer:
            boxes.append((0, height - self.footer, width, height))
        return boxes


@lru_cache(maxsize=1)
def _libraries():
    try:
        import cv2
        import numpy as np
        return cv2, np
    except (ImportError, OSError) as exc:
        log.warning('OpenCV 不可用，长截图退回基础拼接：%s', exc)
        return None, None


def _unique_anchors(band):
    width, height = band.size
    pixels = band.tobytes()
    anchors = {}
    for y in range(height - 4):
        center = pixels[(y + 2) * width:(y + 3) * width]
        if max(center) - min(center) < 12:
            continue
        patch = pixels[y * width:(y + 5) * width]
        anchors[patch] = -1 if patch in anchors else y
    return anchors


def anchor_displacement(previous, current):
    """各栏的独特纹理投票，排除重复卡片边框和固定遮挡造成的位移别名。"""
    from PIL import ImageFilter

    width, height = min(112, previous.width), previous.height
    first = previous.convert('L').resize((width, height))
    second = current.convert('L').resize((width, height))
    shift = _anchor_votes(first, second)
    if shift is not None or width < 10 or height < 7:
        return shift
    # 对齐的文字可能因亮度、轻微淡入而改变。量化边缘保留形状，
    # 同样要求多行独有片段投出一致的位移。
    box = (1, 1, width - 1, height - 1)
    first = first.filter(ImageFilter.FIND_EDGES).point(_EDGE_LEVELS).crop(box)
    second = second.filter(ImageFilter.FIND_EDGES).point(_EDGE_LEVELS).crop(box)
    return _anchor_votes(first, second)


def _anchor_votes(first, second):
    width, height = first.size
    columns = min(4, max(1, width // 8))
    votes = {}
    max_shift = height - max(16, height // 8)
    for column in range(columns):
        box = (column * width // columns, 0, (column + 1) * width // columns, height)
        before = _unique_anchors(first.crop(box))
        after = _unique_anchors(second.crop(box))
        for patch, y in before.items():
            other_y = after.get(patch, -1)
            shift = y - other_y
            if y >= 0 and other_y >= 0 and 0 < abs(shift) <= max_shift:
                votes.setdefault(shift, set()).add(y // 12)
    if not votes:
        return None
    shift = max(votes, key=lambda candidate: len(votes[candidate]))
    support = len(votes[shift])
    alternative = max((len(rows) for candidate, rows in votes.items() if candidate != shift), default=0)
    if support >= 4 and support >= alternative * 2:
        return shift
    return None


def _stationary_edge_band(cv2, np, first, stationary, changed, from_bottom=False):
    """Find a completely stationary viewport edge, such as a sticky header."""
    if from_bottom:
        first, stationary, changed = first[::-1], stationary[::-1], changed[::-1]
    ratios = np.mean(stationary, axis=1)
    last, misses = 0, 0
    for index, ratio in enumerate(ratios[:len(ratios) // 3]):
        if ratio >= .995:
            last, misses = index + 1, 0
        else:
            misses += 1
            if misses >= 3:
                break
    if last < 6 or not np.any(changed[:last]):
        return 0
    if np.count_nonzero(cv2.Canny(first[:last], 30, 80)) < 12:
        return 0
    return last


def _screen_changes(cv2, np, differing, displacement, size, body=None):
    height, width = differing.shape
    overlaps = np.zeros((height + displacement, width), dtype='uint8')
    header, footer = body or (0, 0)
    if header < height - footer:
        visible = differing[header:height - footer]
        before = slice(header + displacement, height - footer + displacement)
        after = slice(header, height - footer)
        overlaps[before] = visible
        overlaps[after] |= visible
        if body is not None:
            # 普通内容在任一方向与对齐画面吻合时，另一帧的浮层不应投下假候选。
            overlaps[before] &= visible
            overlaps[after] &= visible
    return cv2.resize(overlaps * 255, size, interpolation=cv2.INTER_AREA) >= 96


def fixed_regions(previous, current, displacement):
    """Find textured objects stationary in screen coordinates while content moves."""
    cv2, np = _libraries()
    if cv2 is None:
        return None
    width = min(640, previous.width)
    height = min(400, max(80, round(previous.height * width / previous.width)))
    if displacement <= 0 or displacement >= previous.height:
        return FixedRegions()
    full_height = previous.height
    first = np.asarray(previous.resize((width, full_height)))
    second = np.asarray(current.resize((width, full_height)))
    size = (width, height)
    # Exact row alignment prevents thumbnail rounding from creating false movement.
    differing = cv2.absdiff(first[displacement:], second[:-displacement]).max(axis=2) > 8
    changed = _screen_changes(cv2, np, differing, displacement, size)
    a = cv2.resize(first, size, interpolation=cv2.INTER_AREA)
    b = cv2.resize(second, size, interpolation=cv2.INTER_AREA)
    stationary = cv2.absdiff(a, b).max(axis=2) <= 1
    band_changes = changed & stationary
    gray = cv2.cvtColor(a, cv2.COLOR_RGB2GRAY)
    header = _stationary_edge_band(cv2, np, gray, stationary, changed)
    footer = _stationary_edge_band(cv2, np, gray, stationary, changed, from_bottom=True)
    sy = full_height / height
    header = round(header * sy) + 2 if header else 0
    footer = round(footer * sy) + 2 if footer else 0
    # 比较的两侧都必须在固定页头和页脚之外，防止边栏在位移后留下假候选。
    changed = _screen_changes(cv2, np, differing, displacement, size, (header, footer))
    # 重复列表的边线经常恰好对齐。邻域也保持不动才可能属于固定浮层。
    support = cv2.boxFilter(stationary.astype('float32'), -1, (7, 7))
    mask = ((support >= .94) & changed).astype('uint8') * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 7))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    evidence = np.zeros((height, width), dtype=bool)
    header_rows = round(header / sy)
    footer_rows = round(footer / sy)
    evidence[:header_rows] = band_changes[:header_rows]
    evidence[height - footer_rows:] = band_changes[height - footer_rows:]
    boxes = []
    for label, (x, y, w, h, area) in enumerate(stats[1:], 1):
        # Small repeated table cells and labels can coincide at the same
        # screen position by chance; never treat them as fixed overlays.
        if area < 35 or w < width * .08 or h < height * .05:
            continue
        if np.mean(stationary[y:y + h, x:x + w]) < .65:
            continue
        # 浅色边框与阴影可能超出可信遮挡范围，修补时留少量余量。
        margin = max(4, width // 160)
        boxes.append((max(0, int((x - margin) * previous.width / width)),
                      max(0, int((y - margin) * previous.height / height)),
                      min(previous.width, int((x + w + margin + 1) * previous.width / width)),
                      min(previous.height, int((y + h + margin + 1) * previous.height / height))))
        window = np.s_[y:y + h, x:x + w]
        evidence[window] |= (labels[window] == label) & changed[window] & stationary[window]
    # 每帧只留 1-bit 的可信遮挡证据。外扩矩形用于修补边缘，不能作为残影预警。
    if not (header or footer or boxes):
        return FixedRegions()
    return FixedRegions(header, footer, tuple(boxes), size, np.packbits(evidence, axis=1).tobytes())
