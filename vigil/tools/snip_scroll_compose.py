"""Compose captured scroll frames, repairing fixed objects from other frames.

Images are held as bounded compressed PNGs; only the output and one frame are
decoded at a time. No browser or window internals are needed.
"""
import io
from PIL import Image, ImageChops, ImageDraw


def encode_frame(image):
    buffer = io.BytesIO()
    image.save(buffer, format='PNG', compress_level=1)
    return buffer.getvalue()


def _decode(blob):
    with Image.open(io.BytesIO(blob)) as image:
        return image.convert('RGB')


def _mask(size, boxes, top, bottom):
    mask = Image.new('L', (size[0], bottom - top), 0)
    draw = ImageDraw.Draw(mask)
    for left, y0, right, y1 in boxes:
        if y0 < bottom and y1 > top:
            draw.rectangle((left, max(y0, top) - top, right - 1,
                            min(y1, bottom) - top - 1), fill=255)
    return mask


def _frame_boxes(regions, index, width, height):
    boxes = []
    if index:
        boxes.extend(regions[index - 1].boxes(width, height))
    if index < len(regions):
        boxes.extend(regions[index].boxes(width, height))
    return boxes


def _visible_background(source, needed):
    """Use only near-white observed pixels when a conservative mask blocks them.

    Never copy dark header text through the mask; the background must dominate
    the candidate area, otherwise its underlying content is unknowable.
    """
    bounds = needed.getbbox()
    if not bounds:
        return None
    sample = source.crop(bounds)
    sample.thumbnail((64, 64), Image.Resampling.NEAREST)
    colors = sample.getcolors(4096)
    if not colors:
        return None
    count, color = max(colors)
    if count < sample.width * sample.height * .95 or min(color) < 244:
        return None
    difference = ImageChops.difference(source, Image.new('RGB', source.size, color))
    red, green, blue = difference.split()
    maximum = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    background = maximum.point(lambda value: 255 if value <= 3 else 0)
    return ImageChops.multiply(needed, background)


def _stationary_pixels(target, same_screen):
    difference = ImageChops.difference(target, same_screen)
    red, green, blue = difference.split()
    maximum = ImageChops.lighter(ImageChops.lighter(red, green), blue)
    return maximum.point(lambda value: 255 if value <= 3 else 0)


def _has_unrepaired_evidence(remaining, local_top, frame_height, regions, index):
    if remaining.getbbox() is None:
        return False
    for detection in regions[max(0, index - 1):index + 1]:
        if not detection.evidence_bits:
            continue
        width, height = detection.evidence_size
        evidence = Image.frombytes('1', detection.evidence_size, detection.evidence_bits)
        scale = height / frame_height
        evidence = evidence.resize(remaining.size, Image.Resampling.NEAREST,
                                   box=(0, local_top * scale, width,
                                        (local_top + remaining.height) * scale))
        if ImageChops.multiply(remaining, evidence.convert('L')).getbbox():
            return True
    return False


def _repair_strip(strip, strip_top, captures, regions, index):
    """Replace stationary objects with pixels observed at another scroll offset."""
    height = strip.height
    frame_height = captures[index][2]
    local_top = strip_top - captures[index][0]
    boxes = _frame_boxes(regions, index, strip.width, frame_height)
    if not boxes:
        return 0
    remaining = _mask((strip.width, frame_height), boxes, local_top, local_top + height)
    if not index and regions[0].header:
        remaining.paste(0, (0, 0, strip.width, min(regions[0].header, height)))
    if remaining.getbbox() is None:
        return 0
    alternatives = sorted((j for j in range(len(captures)) if j != index),
                          key=lambda j: abs(j - index))
    for other in alternatives:
        offset, blob, other_height = captures[other]
        top, bottom = max(strip_top, offset), min(strip_top + height, offset + other_height)
        if top >= bottom:
            continue
        target_top, source_top = top - strip_top, top - offset
        target_box = (0, target_top, strip.width, target_top + bottom - top)
        needed = remaining.crop(target_box)
        if needed.getbbox() is None:
            continue
        other_image = _decode(blob)
        screen_top = local_top + target_top
        screen_region = other_image.crop((0, screen_top, strip.width, screen_top + bottom - top))
        needed = ImageChops.multiply(needed, _stationary_pixels(strip.crop(target_box), screen_region))
        if needed.getbbox() is None:
            continue
        blocked = _mask((strip.width, other_height), _frame_boxes(regions, other, strip.width, other_height),
                        source_top, source_top + bottom - top)
        usable = ImageChops.subtract(needed, blocked)
        source = other_image.crop((0, source_top, strip.width, source_top + bottom - top))
        blocked_needed = ImageChops.multiply(needed, blocked)
        background = _visible_background(source, blocked_needed)
        if background is not None:
            usable = ImageChops.lighter(usable, background)
        if usable.getbbox() is None:
            continue
        strip.paste(source, (0, target_top), usable)
        remaining.paste(ImageChops.subtract(remaining.crop(target_box), usable), target_box)
    return int(_has_unrepaired_evidence(remaining, local_top, frame_height, regions, index))


def _last_seam(top, offset, frame_height, width, boxes, displacement=0):
    """Keep a fixed card whole when the final seam would cut through it."""
    seam = top - offset
    for left, y0, right, y1 in boxes:
        if (y0 < frame_height * .2 or right - left >= width * .8
                or y1 - y0 >= frame_height * .4):
            continue
        # 最后一步很短时，同一浮层可能挡住两帧中的同一段正文。
        # 这种情况下用末帧保留完整浮层，避免中间留下一截。
        if y0 < seam and (seam < y1 or 0 < displacement < y1 - y0):
            seam = y0
    return offset + seam


def _final_overlays(regions):
    """最后一小步覆盖较多时，用上一对画面补全同一浮层的边界。"""
    current = regions[-1].floating
    if len(regions) < 2:
        return current
    previous = regions[-2].floating
    boxes = []
    for left, top, right, bottom in current:
        cx, cy = (left + right) // 2, (top + bottom) // 2
        match = next((box for box in previous
                      if box[0] <= cx < box[2] and box[1] <= cy < box[3]
                      and left <= (box[0] + box[2]) // 2 < right
                      and top <= (box[1] + box[3]) // 2 < bottom), None)
        if match is not None:
            left, top = min(left, match[0]), min(top, match[1])
            right, bottom = max(right, match[2]), max(bottom, match[3])
        boxes.append((left, top, right, bottom))
    return boxes


def _seams(captures, regions, width):
    """优先在两帧都露出正文的位置换帧，只在末尾保留固定页脚。"""
    seams = [0]
    for index, (previous_offset, _, previous_height) in enumerate(captures[:-1]):
        offset, _, frame_height = captures[index + 1]
        detection = regions[index]
        end = previous_offset + previous_height
        footer_top = end - detection.footer
        first_body_row = offset + detection.header
        seam = footer_top if footer_top >= first_body_row else end
        if index == len(captures) - 2:
            seam = max(first_body_row, _last_seam(
                seam, offset, frame_height, width, _final_overlays(regions),
                offset - previous_offset))
            seam = min(seam, end)
        seams.append(max(seams[-1], seam))
    return seams


def compose(captures, regions, width, height):
    output = Image.new('RGB', (width, height))
    unresolved = 0
    seams = _seams(captures, regions, width) + [height]
    for index, (offset, blob, frame_height) in enumerate(captures):
        top, bottom = seams[index:index + 2]
        if top >= bottom:
            continue
        image = _decode(blob)
        strip = image.crop((0, top - offset, width, bottom - offset))
        if regions and index != len(captures) - 1:
            unresolved += _repair_strip(strip, top, captures, regions, index)
        output.paste(strip, (0, top))
    return output, unresolved
