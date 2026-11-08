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


def _frame_boxes(regions, index):
    boxes = []
    if index:
        boxes.extend(regions[index - 1])
    if index < len(regions):
        boxes.extend(regions[index])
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


def _repair_strip(strip, strip_top, captures, regions, index):
    """Replace stationary objects with pixels observed at another scroll offset."""
    height = strip.height
    frame_height = captures[index][2]
    local_top = strip_top - captures[index][0]
    remaining = _mask((strip.width, frame_height), _frame_boxes(regions, index),
                      local_top, local_top + height)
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
        blocked = _mask((strip.width, other_height), _frame_boxes(regions, other),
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
    return 1 if remaining.getbbox() else 0


def _last_seam(top, offset, frame_height, width, boxes):
    """Keep a fixed card whole when the final seam would cut through it."""
    seam = top - offset
    for left, y0, right, y1 in boxes:
        if (y0 < frame_height * .2 or right - left >= width * .8
                or y1 - y0 >= frame_height * .4):
            continue
        if y0 < seam < y1:
            seam = y0
    return offset + seam


def compose(captures, regions, width, height):
    output = Image.new('RGB', (width, height))
    unresolved = 0
    for index, (offset, blob, frame_height) in enumerate(captures):
        prior_bottom = 0 if not index else captures[index - 1][0] + captures[index - 1][2]
        top = max(offset, prior_bottom)
        if index and index == len(captures) - 1:
            top = _last_seam(top, offset, frame_height, width, _frame_boxes(regions, index))
        bottom = min(height, offset + frame_height)
        if top >= bottom:
            continue
        image = _decode(blob)
        strip = image.crop((0, top - offset, width, bottom - offset))
        if regions and index != len(captures) - 1:
            missing = _repair_strip(strip, top, captures, regions, index)
            if index:
                unresolved += missing
        output.paste(strip, (0, top))
    return output, unresolved
