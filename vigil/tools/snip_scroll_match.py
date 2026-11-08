"""Locate scrolling displacement and fixed screen elements for long captures.

OpenCV is optional; callers retain the Pillow matcher when it is unavailable.
"""
from functools import lru_cache
import logging

log = logging.getLogger('vigil.snip_scroll')


@lru_cache(maxsize=1)
def _libraries():
    try:
        import cv2
        import numpy as np
        return cv2, np
    except (ImportError, OSError) as exc:
        log.warning('OpenCV 不可用，长截图退回基础拼接：%s', exc)
        return None, None


def edge_displacement(previous, current):
    """Compare whole-page edges, rejecting ambiguous repeated rows or blank pages."""
    cv2, np = _libraries()
    if cv2 is None:
        return None
    width = min(640, previous.width)
    height = min(400, max(80, round(previous.height * width / previous.width)))
    a = cv2.Canny(np.asarray(previous.convert('L').resize((width, height))), 40, 100) > 0
    b = cv2.Canny(np.asarray(current.convert('L').resize((width, height))), 40, 100) > 0
    scores = []
    for shift in range(max(2, height // 150), height * 9 // 10):
        upper, lower = a[shift:], b[:-shift]
        union = int(np.count_nonzero(upper | lower))
        if union < 40:
            continue
        score = np.count_nonzero(upper & lower) / union
        scores.append((score, shift))
    if not scores:
        return None
    score, shift = max(scores)
    alternate = max((s for s, n in scores if abs(n - shift) > 4), default=0)
    if score < .10 or score - alternate < .025:
        return None
    return round(shift * previous.height / height)


def _stationary_edge_band(cv2, np, first, second, from_bottom=False):
    """Find a completely stationary viewport edge, such as a sticky header."""
    if from_bottom:
        first, second = first[::-1], second[::-1]
    ratios = np.mean(cv2.absdiff(first, second) < 3, axis=1)
    last, misses = 0, 0
    for index, ratio in enumerate(ratios[:len(ratios) // 3]):
        if ratio >= .995:
            last, misses = index + 1, 0
        else:
            misses += 1
            if misses >= 3:
                break
    if last < 6 or np.count_nonzero(cv2.Canny(first[:last], 30, 80)) < 20:
        return 0
    return last


def fixed_regions(previous, current, displacement):
    """Find textured objects stationary in screen coordinates while content moves."""
    cv2, np = _libraries()
    if cv2 is None:
        return None
    width = min(640, previous.width)
    height = min(400, max(80, round(previous.height * width / previous.width)))
    a = np.asarray(previous.convert('L').resize((width, height)))
    b = np.asarray(current.convert('L').resize((width, height)))
    shift = max(1, round(displacement * height / previous.height))
    if shift >= height:
        return []
    stationary = cv2.absdiff(a, b) < 3
    changed = np.zeros_like(a, dtype=bool)
    # Top-of-viewport pixels have no overlapping earlier location to compare.
    # Treat stationary textured pixels there conservatively: they may be a
    # sticky header and must never be used to repair scrolling body text.
    changed[:shift] = True
    changed[shift:] = cv2.absdiff(a[shift:], b[:-shift]) > 8
    edges = cv2.Canny(a, 30, 80) > 0
    mask = (stationary & changed & edges).astype('uint8') * 255
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (21, 11))
    mask = cv2.dilate(mask, kernel, iterations=1)
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    boxes = []
    header = _stationary_edge_band(cv2, np, a, b)
    footer = _stationary_edge_band(cv2, np, a, b, from_bottom=True)
    if header:
        boxes.append((0, 0, previous.width, min(previous.height,
                                               round(header * previous.height / height) + 2)))
    if footer:
        boxes.append((0, max(0, previous.height - round(footer * previous.height / height) - 2),
                      previous.width, previous.height))
    for x, y, w, h, area in stats[1:]:
        # Small repeated table cells and labels can coincide at the same
        # screen position by chance; never treat them as fixed overlays.
        if area < 35 or w < width * .08 or h < height * .05:
            continue
        # The edge detector finds the card's contrasting interior; its pale
        # border and shadow can extend beyond those edges and leave seams.
        margin = max(4, width // 160)
        boxes.append((max(0, int((x - margin) * previous.width / width)),
                      max(0, int((y - margin) * previous.height / height)),
                      min(previous.width, int((x + w + margin + 1) * previous.width / width)),
                      min(previous.height, int((y + h + margin + 1) * previous.height / height))))
    return boxes
