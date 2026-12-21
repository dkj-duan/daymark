"""截图原位翻译：坐标校验、译文对应和纯色背景排版。

只依赖 Pillow；OCR 和翻译由调用方注入，缺失能力时由调用方提示降级。
"""
import json
import math
from statistics import median


def parse_translations(raw, count):
    try:
        raw = raw.strip()
        if raw.startswith('```') and raw.endswith('```'):
            raw = raw.split('\n', 1)[1].rsplit('```', 1)[0].strip()
        rows = json.loads(raw)
        if not isinstance(rows, list) or len(rows) != count:
            raise ValueError('译文段落数量不匹配')
        result = {}
        for row in rows:
            key = row['id']
            text = row['text']
            if type(key) is not int or key in result or not isinstance(text, str) or not text.strip():
                raise ValueError('译文编号或内容无效')
            result[key] = text.strip()
        if set(result) != set(range(count)):
            raise ValueError('译文编号不匹配')
        return [result[i] for i in range(count)]
    except (AttributeError, IndexError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError('译文格式无效') from exc


def ocr_rows(rows, size):
    result = []
    for row in rows:
        try:
            points, text = row[0], str(row[1]).strip()
            xs, ys = zip(*points)
            box = (max(0, math.floor(min(xs))), max(0, math.floor(min(ys))),
                   min(size[0], math.ceil(max(xs))), min(size[1], math.ceil(max(ys))))
            if text and box[2] > box[0] and box[3] > box[1]:
                result.append({'box': box, 'text': text})
        except (ValueError, TypeError, IndexError):
            continue
    return result


def _font(size, bold=False):
    from PIL import ImageFont
    names = (('msyhbd.ttc', 'simhei.ttf', 'DejaVuSans-Bold.ttf') if bold else
             ('msyh.ttc', 'simhei.ttf', 'DejaVuSans.ttf'))
    for name in names:
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    raise ValueError('找不到可用的翻译字体')


def _fit(draw, text, width, height, max_font_size, bold=False, single_line=False):
    """按原文字高度限制字号；空白区域只能用来换行，不能放大文字。"""
    for size in range(min(height, max_font_size, 80), 7, -1):
        font = _font(size, bold)
        lines, line = [], ''
        for ch in text.replace('\n', ' '):
            if line and draw.textlength(line + ch, font=font) > width:
                if single_line:
                    line = ''
                    break
                lines.append(line)
                line = ch
            else:
                line += ch
        if line:
            lines.append(line)
        if not lines:
            continue
        spacing = max(1, size // 8)
        bounds = draw.multiline_textbbox((0, 0), '\n'.join(lines), font=font, spacing=spacing)
        if bounds[2] <= width and bounds[3] - bounds[1] <= height:
            return font, '\n'.join(lines), spacing, bounds
    return None


def _is_compact_label(row, rows):
    """短词后紧接同行正文时，按独立标签排版，防止译文换行撞到下一行。"""
    x0, y0, x1, y1 = row['box']
    height = y1 - y0
    text = row['text'].strip()
    if not text or len(text) > 16 or any(ch.isspace() for ch in text):
        return False
    if x1 - x0 > height * 5:
        return False
    for other in rows:
        if other is row:
            continue
        ox0, oy0, _, oy1 = other['box']
        overlap = min(y1, oy1) - max(y0, oy0)
        if x1 <= ox0 <= x1 + max(24, height * 2) and overlap >= height / 2:
            return True
    return False


def _layout_bounds(row, rows, size):
    """借用同一行后方及下一行之前的空白，不覆盖相邻识别框。"""
    x0, y0, x1, y1 = row['box']
    right, bottom = size
    for other in rows:
        if other is row:
            continue
        ox0, oy0, ox1, oy1 = other['box']
        if oy0 < y1 and oy1 > y0 and ox0 >= x1:
            right = min(right, ox0)
        if oy0 >= y1 and ox1 > x0 and ox0 < right:
            bottom = min(bottom, oy0)
    return x0, y0, max(x1, right), max(y1, bottom)


def _consistent_text_heights(rows):
    """用同列相近文字的中位高度抑制 OCR 框抖动，保留明显不同的标题层级。"""
    result = []
    for row in rows:
        x0, y0, _, y1 = row['box']
        height = y1 - y0
        peers = []
        for other in rows:
            ox, oy, _, oy1 = other['box']
            other_height = oy1 - oy
            if abs(ox - x0) > max(6, height):
                continue
            if abs(oy - y0) > max(120, height * 8):
                continue
            if abs(other_height - height) <= max(3, max(height, other_height) * .25):
                peers.append(other_height)
        result.append(round(median(peers)) if peers else height)
    return result


def scan_glow(size):
    """多段极光柔光扫描带（紫蓝 → 冰青 → 高光锋线），一次生成、动画期零重绘。"""
    from PIL import Image

    width, height = size
    band = min(width, max(28, min(220, int(width * 0.42))))
    # 沿 x 轴构造 RGB 渐变与柔和双峰包络透明度（前锋更亮，尾迹更柔）
    row = Image.new('RGBA', (band, 1))
    px = row.load()
    denom = max(1, band - 1)
    for x in range(band):
        t = x / denom  # 0=左尾, 1=右锋
        # 柔和羽化包络 + 前锋略偏亮
        env = math.sin(math.pi * t) ** 1.65
        crest = math.exp(-((t - 0.72) / 0.14) ** 2)
        alpha = int(min(138, round(env * 58 + crest * 64)))
        # 三色渐变：紫靛 (129,140,248) → 天青 (56,189,248) → 冰白高光 (224,247,255)
        if t < 0.62:
            k = t / 0.62
            r = int(round(129 + (56 - 129) * k))
            g = int(round(140 + (189 - 140) * k))
            b = int(round(248 + (248 - 248) * k))
        else:
            k = (t - 0.62) / 0.38
            r = int(round(56 + (224 - 56) * k))
            g = int(round(189 + (247 - 189) * k))
            b = int(round(248 + (255 - 248) * k))
        px[x, 0] = (r, g, b, alpha)
    glow = row.resize((band, max(1, height)), Image.Resampling.NEAREST)
    # 顶部与底部叠加一条极细的冰青扫光线，视觉层次更高级
    if height >= 12:
        from PIL import ImageDraw
        d = ImageDraw.Draw(glow)
        for x in range(band):
            t = x / denom
            ea = int(min(185, round((math.sin(math.pi * t) ** 2) * 165)))
            d.point((x, 0), fill=(96, 210, 255, ea))
            d.point((x, height - 1), fill=(129, 140, 248, ea))
    return glow


def scan_position(width, band, elapsed):
    """丝滑往返缓动（2.0s 一趟），按实际时间定位避免掉帧漂移。"""
    phase = (1 - math.cos(math.pi * elapsed / 2.0)) / 2
    return round(max(0, width - band) * phase)


def sample_style(image, box):
    """从 OCR 行周围估算底色与墨色；颜色不足时回退到高对比黑白。"""
    x0, y0, x1, y1 = box
    edge = []
    for x in range(max(0, x0 - 2), min(image.width, x1 + 2)):
        for y in (max(0, y0 - 2), min(image.height - 1, y1 + 1)):
            edge.append(image.getpixel((x, y))[:3])
    background = tuple(int(median(p[c] for p in edge)) for c in range(3))
    default = (25, 25, 25) if sum(background) > 380 else (245, 245, 245)
    region = image.crop(box).convert('RGB')
    region.thumbnail((512, 128))
    pixels = list(region.get_flattened_data() if hasattr(region, 'get_flattened_data')
                  else region.getdata())
    distances = [sum((p[i] - background[i]) ** 2 for i in range(3)) for p in pixels]
    ink = [(distance, pixel) for distance, pixel in zip(distances, pixels) if distance > 35 ** 2]
    if len(ink) < max(6, len(pixels) // 200):
        return {'background': background, 'color': default, 'bold': False}
    ink.sort(key=lambda item: item[0], reverse=True)
    solid = [pixel for _, pixel in ink[:max(1, len(ink) // 3)]]
    color = tuple(int(median(p[c] for p in solid)) for c in range(3))
    # 像素覆盖率只能粗略估重，低置信度保持常规字重。
    return {'background': background, 'color': color, 'bold': len(ink) / len(pixels) > .42}


def render_translation(image, rows, translations):
    from PIL import ImageDraw
    result = image.convert('RGB').copy()
    source = image.convert('RGB')
    draw = ImageDraw.Draw(result)
    overflow = []
    font_heights = _consistent_text_heights(rows)
    for index, (row, text) in enumerate(zip(rows, translations)):
        x0, y0, x1, y1 = row['box']
        _, _, right, bottom = _layout_bounds(row, rows, image.size)
        original_height = y1 - y0
        style = sample_style(source, row['box'])
        is_label = _is_compact_label(row, rows)
        if is_label:
            right, bottom = x1, y1
        fit = _fit(draw, text, right - x0, bottom - y0,
                   max(8, round(font_heights[index] * (1 if is_label else 1.2))),
                   style['bold'], single_line=is_label)
        if not fit:
            overflow.append(index)
            continue
        # OCR 框通常只覆盖字形，网页链接的下划线会落在框外。
        # 清除范围仅向下扩少量像素，且不能进入下一条识别框。
        clear_bottom = min(bottom, image.height, y1 + max(2, original_height // 5))
        draw.rectangle((x0, y0, x1 - 1, clear_bottom - 1), fill=style['background'])
        font, wrapped, spacing, bounds = fit
        draw.multiline_text((x0, y0 - bounds[1]), wrapped, font=font, fill=style['color'], spacing=spacing)
    return result, overflow
