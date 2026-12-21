"""截图原位翻译：段落聚合、列表识别、统一排版与分隔线保护。

只依赖 Pillow；OCR 和翻译由调用方注入，缺失能力时由调用方提示降级。
"""
import json
import math
import re
from statistics import median

_NO_START = frozenset('，。、：；！？）》】」』”’.,:;!?)]}%…·')
_NO_END = frozenset('（《【「『“‘([')
_TOKEN_RE = re.compile(r"[A-Za-z0-9_.\-+/:@]+|\s+|.")
# 仅匹配明确的项目符号前缀；避免误伤 `-2c4d638`、`v1.4.316` 这类版本号/哈希。
_BULLET_RE = re.compile(r"^([•·▪▫◦‣●○■□◆◇])\s*|^([-–—*])\s+")
_CJK_RE = re.compile(r"[\u3000-\u303f\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff00-\uffef]")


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


def _split_bullet(text):
    """剥离行首项目符号，返回 (bullet_glyph_or_None, clean_text)。"""
    raw = str(text or '').strip()
    m = _BULLET_RE.match(raw)
    if not m:
        return None, raw
    glyph = m.group(1) or m.group(2)
    rest = raw[m.end():].strip()
    if not rest:
        return None, raw
    return glyph, rest


def _join_lines(prev_text, curr_text):
    """拼接同段相邻 OCR 行：中文紧接，英文/混排补单个空格。"""
    a = prev_text.rstrip()
    b = curr_text.lstrip()
    if not a:
        return b
    if not b:
        return a
    if _CJK_RE.search(a[-1]) and _CJK_RE.search(b[0]):
        return a + b
    return a + ' ' + b


def _split_overlong_token(draw, token, width, font):
    parts, cur = [], ''
    for ch in token:
        if cur and draw.textlength(cur + ch, font=font) > width:
            parts.append(cur)
            cur = ch
        else:
            cur += ch
    if cur:
        parts.append(cur)
    return parts


def _wrap_text(draw, text, width, font, first_line_width=None):
    """按词换行 + 中文避头尾标点，避免劈开英文单词或让逗号落在行首。

    first_line_width 用于首行左侧有 emoji/图标的场景：首行更窄，续行回到全文宽。
    """
    normalized = text.replace('\r\n', ' ').replace('\n', ' ').strip()
    if not normalized:
        return []
    raw_tokens = _TOKEN_RE.findall(normalized)
    lines = []
    cur = ''
    cur_tokens = []

    def _cur_limit():
        if not lines and first_line_width is not None:
            return first_line_width
        return width

    for tok in raw_tokens:
        limit = _cur_limit()
        if tok.isspace():
            if not cur:
                continue
            cand = cur + ' '
            if draw.textlength(cand, font=font) <= limit:
                cur = cand
                cur_tokens.append(' ')
            continue
        if draw.textlength(cur + tok, font=font) <= limit:
            cur += tok
            cur_tokens.append(tok)
            continue
        # 标点尽量避免落在下一行开头：能拉回上一行末尾的字符就一起换行。
        if tok in _NO_START and cur:
            trimmed = cur.rstrip()
            if draw.textlength(trimmed + tok, font=font) <= limit + 1:
                cur = trimmed + tok
                cur_tokens.append(tok)
                continue
            while cur_tokens and cur_tokens[-1].isspace():
                cur_tokens.pop()
            if len(cur_tokens) >= 2:
                carried = cur_tokens.pop()
                lines.append(''.join(cur_tokens).rstrip())
                cur_tokens = [carried, tok]
                cur = carried + tok
                continue
            lines.append(trimmed)
            cur = tok
            cur_tokens = [tok]
            continue
        if cur:
            # 行尾若是开括号，连同下一个词一起推到下一行。
            prefix = ''
            while cur_tokens and cur_tokens[-1].isspace():
                cur_tokens.pop()
            if cur_tokens and cur_tokens[-1] in _NO_END:
                prefix = cur_tokens.pop()
            lines.append(''.join(cur_tokens).rstrip())
            cur = prefix
            cur_tokens = [prefix] if prefix else []
        limit = _cur_limit()
        if draw.textlength(cur + tok, font=font) <= limit:
            cur += tok
            cur_tokens.append(tok)
        else:
            # 单个超长英文/URL 词才退回按字符切分。
            for chunk in _split_overlong_token(draw, cur + tok, limit, font):
                if draw.textlength(chunk, font=font) <= limit or not lines:
                    if lines and draw.textlength(lines[-1] + chunk, font=font) <= width:
                        lines[-1] += chunk
                    else:
                        lines.append(chunk)
            cur = ''
            cur_tokens = []
    if cur.strip():
        lines.append(cur.rstrip())
    return [ln for ln in lines if ln]


def _fit(draw, text, width, height, max_font_size, bold=False, single_line=False,
         line_spacing_ratios=(0.34, 0.24, 0.16, 0.08), first_line_indent=0):
    """按原文字高度限制字号；长文本优先收紧行距保持统一字号，避免忽大忽小。"""
    max_sz = min(height, max_font_size, 80)
    if max_sz < 8:
        return None
    if single_line:
        ratios = (0.12,)
    elif isinstance(line_spacing_ratios, (int, float)):
        ratios = (line_spacing_ratios,)
    else:
        ratios = tuple(line_spacing_ratios)
    first_w = max(8, width - first_line_indent) if first_line_indent > 0 else None
    # 优先保住目标字号：同一字号先从舒适行距逐级收紧到紧凑行距，放不下再降字号。
    for size in range(max_sz, 7, -1):
        font = _font(size, bold)
        if single_line:
            clean = text.replace('\n', ' ').strip()
            lines = [clean] if clean else []
        else:
            lines = _wrap_text(draw, text, width, font, first_line_width=first_w)
        if not lines:
            continue
        joined = '\n'.join(lines)
        for ratio in ratios:
            spacing = max(1, round(size * ratio))
            bounds = draw.multiline_textbbox((0, 0), joined, font=font, spacing=spacing)
            line_max_w = max(
                (draw.textlength(ln, font=font) + (first_line_indent if i == 0 else 0)
                 for i, ln in enumerate(lines)),
                default=0,
            )
            if line_max_w <= width and bounds[3] - bounds[1] <= height:
                return font, joined, spacing, bounds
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


def _has_same_line_right(row, rows):
    """右侧紧邻同一行其他框时，说明不是可自由向右折行的正文。"""
    x0, y0, x1, y1 = row['box']
    h = y1 - y0
    for other in rows:
        if other is row:
            continue
        ox0, oy0, _, oy1 = other['box']
        overlap = min(y1, oy1) - max(y0, oy0)
        if ox0 >= x1 and overlap >= h * 0.4:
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


def _sample_edge_background(image, boxes):
    edge = []
    for x0, y0, x1, y1 in boxes:
        step = max(1, (x1 - x0) // 64)
        for x in range(max(0, x0 - 2), min(image.width, x1 + 2), step):
            for y in (max(0, y0 - 2), min(image.height - 1, y1 + 1)):
                edge.append(image.getpixel((x, y))[:3])
    if not edge:
        return (255, 255, 255)
    return tuple(int(median(p[c] for p in edge)) for c in range(3))


def _find_horizontal_divider(image, x0, x1, y_top, y_bot, background=None):
    """检测两个文本块之间的水平细分割线（如 GitHub Release 标题下方的灰线）。

    为避免把紧贴文字下缘的链接下划线误判为分割线，只扫描距离上下框有
    足够间隙且连续覆盖 ≥ 75% 宽度的低方差对比行。
    """
    if image is None or y_bot - y_top < 3:
        return None
    left = max(0, x0)
    right = min(image.width, x1)
    span = right - left
    if span < 40:
        return None
    if background is None:
        bg_rows = []
        for y in (max(0, y_top), min(image.height - 1, y_bot - 1)):
            for x in range(left, right, max(1, span // 32)):
                bg_rows.append(image.getpixel((x, y))[:3])
        if not bg_rows:
            return None
        background = tuple(int(median(p[c] for p in bg_rows)) for c in range(3))
    step = max(1, span // 80)
    samples = list(range(left, right, step))
    for y in range(max(0, y_top + 1), min(image.height, y_bot)):
        diffs = 0
        for x in samples:
            p = image.getpixel((x, y))[:3]
            if sum((p[c] - background[c]) ** 2 for c in range(3)) > 14 ** 2:
                diffs += 1
        if diffs / len(samples) >= 0.78:
            # 确认不是整块色块（上下至少一侧回归背景色）
            def _matches_bg(check_y):
                if check_y < 0 or check_y >= image.height:
                    return True
                same = 0
                for x in samples:
                    p = image.getpixel((x, check_y))[:3]
                    if sum((p[c] - background[c]) ** 2 for c in range(3)) <= 12 ** 2:
                        same += 1
                return same / len(samples) >= 0.78

            if _matches_bg(y - 2) or _matches_bg(y + 2):
                return y
    return None


def _global_font_heights(rows):
    """全选区按字高聚类，让所有正文/列表行共享同一基准字号（对齐微信排版）。

    旧逻辑只看近邻同列行，长截图里一旦遇到缩进、emoji 偏移或跨度较大的列表，
    就会出现一段 18px、下一段 13px 的忽大忽小。标题等显著更高/更小的层级仍独立保留。
    """
    local = _consistent_text_heights(rows)
    if len(rows) < 2:
        return local
    clusters = []
    for h in sorted(local):
        placed = False
        for c in clusters:
            ref = median(c)
            if abs(h - ref) <= max(2, ref * 0.16):
                c.append(h)
                placed = True
                break
        if not placed:
            clusters.append([h])
    # 找出主导正文簇（行数最多；平手取较小字号）
    body = max(clusters, key=lambda c: (len(c), -median(c)))
    body_h = round(median(body))
    result = []
    for h in local:
        if abs(h - body_h) <= max(2, body_h * 0.16):
            result.append(body_h)
        else:
            # 其它层级也用各自簇的中位数稳定字号（保留标题/备注层级差异）
            matched = min(clusters, key=lambda c: abs(h - median(c)))
            result.append(round(median(matched)))
    return result


def _measure_ink_height(image, box):
    """测量 OCR 框内真实墨水字高，剥离 RapidOCR 框上下多余的检测留白。

    实测英文网页正文：真实字高 12~17px，但 RapidOCR 框高可达 21~24px。
    直接拿框高当字号会让译文比原文大 1.5 倍；改用真实墨水高度后字号才能对齐原文。
    """
    if image is None:
        return box[3] - box[1]
    x0, y0, x1, y1 = box
    bh = y1 - y0
    if bh <= 0 or x1 <= x0:
        return bh
    bg = _sample_edge_background(image, [box])
    x_step = max(1, (x1 - x0) // 160)
    samples = range(x0, x1, x_step)
    active = []
    for y in range(y0, y1):
        hits = 0
        for x in samples:
            p = image.getpixel((x, y))[:3]
            if sum((p[c] - bg[c]) ** 2 for c in range(3)) > 36 ** 2:
                hits += 1
        # 至少需要 2 个采样点或 1.5% 行宽，滤掉零星压缩噪点
        if hits >= max(2, len(samples) // 60):
            active.append(y)
    if len(active) < 4:
        return bh
    ink_h = active[-1] - active[0] + 1
    # 防止局部弱对比/标点行测得过小：下限不低于框高的 50%。
    return max(round(bh * 0.5), min(bh, ink_h))


_DESCENDER_RE = re.compile(r"[gjpqy,;()\[\]{}|_]")


def _compensated_line_height(row, ink_h):
    """无下沉字母的纯英文行（如标题 `New in this release` 或短尾行）只测到了大写字高。

    补回下沉部高度（≈ 1.25×），让标题正确脱离正文簇并保留层级、短尾行归回正文簇。
    """
    text = str(row.get('text') or '')
    if not text or _CJK_RE.search(text):
        return ink_h
    if re.search(r"[A-Za-z]", text) and not _DESCENDER_RE.search(text):
        return ink_h * 1.25
    return ink_h


def _row_target_heights(rows, image=None):
    """全选区按真实字高聚类，保留标题层级并让所有正文/列表共享同一基准字号。

    同时对齐原位翻译的视觉体量：墨水高度已剥离 OCR 框上下留白，因此英文取
    1.06 × 墨水高、中文取 1.02 × 墨水高，与微信原位翻译及原文体量基本一致。
    """
    raw_h = [
        _compensated_line_height(r, _measure_ink_height(image, r['box']))
        if image is not None else (r['box'][3] - r['box'][1])
        for r in rows
    ]
    if image is None:
        return _global_font_heights(rows)
    if len(rows) < 2:
        h = raw_h[0]
        is_cjk = bool(_CJK_RE.search(rows[0]['text']))
        return [max(8, round(h * (1.02 if is_cjk else 1.06)))]
    # 先聚类真实墨水高度（不含 OCR 留白）
    clusters = []
    for h in sorted(raw_h):
        placed = False
        for c in clusters:
            ref = median(c)
            if abs(h - ref) <= max(2, ref * 0.14):
                c.append(h)
                placed = True
                break
        if not placed:
            clusters.append([h])
    body = max(clusters, key=lambda c: (len(c), -median(c)))
    body_h = median(body)
    result = []
    for r, h in zip(rows, raw_h):
        if abs(h - body_h) <= max(2, body_h * 0.14):
            use_h = body_h
        else:
            use_h = median(min(clusters, key=lambda c: abs(h - median(c))))
        is_cjk = bool(_CJK_RE.search(r['text']))
        scale = 1.02 if is_cjk else 1.06
        result.append(max(8, round(use_h * scale)))
    return result


def _detect_leading_marker(image, box, background):
    """检测 OCR 框左侧是否有项目符号圆点或「圆点 + emoji」图标。

    与 _detect_leading_dot 不同，这里允许更宽的「圆点 + 小图标」组合（如 GitHub Release
    的 `• 🐧`），同时通过检查上下边界回归背景来排除贯穿整页的竖向边框线。
    """
    if image is None:
        return None
    x0, y0, _, y1 = box
    h = y1 - y0
    if h < 8 or x0 < 8:
        return None
    search_left = max(0, x0 - max(30, int(h * 2.2)))
    search_right = max(search_left, x0 - 2)
    if search_right - search_left < 4:
        return None
    # 逐列扫描，跳过紧贴左侧的竖向页面分割线（在框上下外侧仍然有墨水）。
    valid_cols = []
    top_chk = max(0, y0 - 4)
    bot_chk = min(image.height - 1, y1 + 3)
    for x in range(search_left, search_right):
        tp = image.getpixel((x, top_chk))[:3]
        bp = image.getpixel((x, bot_chk))[:3]
        top_is_line = sum((tp[c] - background[c]) ** 2 for c in range(3)) > 20 ** 2
        bot_is_line = sum((bp[c] - background[c]) ** 2 for c in range(3)) > 20 ** 2
        if top_is_line and bot_is_line:
            continue
        hits = 0
        for y in range(max(0, y0 + 1), min(image.height, y1 - 1)):
            p = image.getpixel((x, y))[:3]
            if sum((p[c] - background[c]) ** 2 for c in range(3)) > 25 ** 2:
                hits += 1
        if hits >= 2:
            valid_cols.append((x, hits))
    if not valid_cols:
        return None
    # 至少有 2 列存在有界墨水（过滤单像素噪点）
    if len(valid_cols) < 2:
        return None
    return (valid_cols[0][0], y0, valid_cols[-1][0] + 1, y1)
def _typical_line_gap(rows):
    """估算选区内典型的段内行距，避免把间距稍大的独立列表项误合在一起。"""
    ordered = sorted(rows, key=lambda r: (r['box'][1], r['box'][0]))
    gaps = []
    for prev, curr in zip(ordered, ordered[1:]):
        ph = prev['box'][3] - prev['box'][1]
        ch = curr['box'][3] - curr['box'][1]
        if abs(ph - ch) > max(3, max(ph, ch) * 0.25):
            continue
        gap = curr['box'][1] - prev['box'][3]
        if 0 <= gap <= max(ph, ch) * 0.9:
            gaps.append(gap)
    return median(gaps) if len(gaps) >= 3 else None


def _detect_leading_dot(image, box, background):
    """检测 OCR 框左侧独立的小圆点（列表项目符号），返回其像素范围或 None。"""
    if image is None:
        return None
    x0, y0, _, y1 = box
    h = y1 - y0
    if h < 8 or x0 < 5:
        return None
    search_left = max(0, x0 - max(24, int(h * 2.1)))
    search_right = max(search_left, x0 - 1)
    if search_right - search_left < 3:
        return None
    ys_hit, xs_hit = [], []
    # GitHub 等浅色界面的圆点常是偏灰的 #8b949e，对比度阈值放宽到 25²。
    for y in range(max(0, y0 + 1), min(image.height, y1)):
        for x in range(search_left, search_right):
            p = image.getpixel((x, y))[:3]
            if sum((p[c] - background[c]) ** 2 for c in range(3)) > 25 ** 2:
                xs_hit.append(x)
                ys_hit.append(y)
    if not xs_hit:
        return None
    dx0, dx1 = min(xs_hit), max(xs_hit) + 1
    dy0, dy1 = min(ys_hit), max(ys_hit) + 1
    dw, dh = dx1 - dx0, dy1 - dy0
    max_dot = max(8, int(h * 0.65))
    if dw < 2 or dh < 2 or dw > max_dot or dh > max_dot:
        return None
    if abs(dw - dh) > max(3, int(max(dw, dh) * 0.5)):
        return None
    dot_cy = (dy0 + dy1) / 2
    line_cy = (y0 + y1) / 2
    if abs(dot_cy - line_cy) > h * 0.35:
        return None
    fill_ratio = len(xs_hit) / max(1, dw * dh)
    if fill_ratio < 0.32:
        return None
    return (dx0, dy0, dx1, dy1)


def _should_merge_rows(prev_row, curr_row, prev_bullet, curr_bullet,
                       block_text_x0, prev_is_label, curr_is_label,
                       image, all_rows, max_gap_limit=None):
    if prev_is_label or curr_is_label:
        return False
    # 新出现的项目符号/视觉圆点永远开启新的列表项。
    if curr_bullet is not None:
        return False
    px0, py0, px1, py1 = prev_row['box']
    cx0, cy0, cx1, cy1 = curr_row['box']
    ph, ch = py1 - py0, cy1 - cy0
    max_h = max(ph, ch)
    gap = cy0 - py1
    # 高度差异过大说明是标题与正文、或正文与小号备注；
    # 若紧贴前一行（gap 很小）且无左侧项目符号，允许因「无下沉字母/框高抖动」产生稍大差异。
    h_tol = max(3, max_h * (0.36 if gap <= max(3, min(ph, ch) * 0.2) else 0.25))
    if abs(ph - ch) > h_tol:
        return False
    gap_cap = max(6, max_h * 0.78)
    if max_gap_limit is not None:
        gap_cap = min(gap_cap, max_gap_limit)
    if gap < -max_h * 0.25 or gap > gap_cap:
        return False
    # 若前一行右侧紧邻另一列文字，不强行合并成段落。
    if _has_same_line_right(prev_row, all_rows) or _has_same_line_right(curr_row, all_rows):
        return False
    # 左对齐容忍度：普通段落同列对齐；若首行带 emoji 图标，续行向左回到正文起点（最多 2 倍行高）。
    left_tol = max(10, int(max_h * 1.25))
    hang_shift = px0 - cx0
    emoji_wrap_ok = 0 < hang_shift <= max(22, int(max_h * 2.0))
    if not emoji_wrap_ok and abs(cx0 - block_text_x0) > left_tol and abs(cx0 - px0) > left_tol:
        return False
    # 列表项结尾已经是冒号/短引导行时，不把后续独立项并进来。
    if prev_bullet is None and prev_row['text'].rstrip().endswith((':', '：')) and gap > max_h * 0.45:
        return False
    # 若两行之间存在水平分割线（如标题下划线），严禁跨越合并。
    if image is not None:
        bg = _sample_edge_background(image, [prev_row['box'], curr_row['box']])
        if _find_horizontal_divider(image, min(px0, cx0), max(px1, cx1), py1, cy0, bg) is not None:
            return False
    return True


def group_blocks(rows, image=None):
    """把 OCR 单行聚合成段落/列表项/独立标签块。

    每个 block 包含：
      - indices: 原始 rows 下标列表（按阅读序）
      - rows: 对应 row 字典列表
      - box: 合并后的包围盒 (x0, y0, x1, y1)
      - source_text: 拼接后的完整文本（已剥离列表项目符号）
      - bullet: 'glyph' | 'visual' | None
      - bullet_box: 视觉圆点范围（仅 'visual'）
      - is_label: 是否为紧凑短标签
      - is_paragraph: 是否为多行合并段落
    """
    if not rows:
        return []
    indexed = list(enumerate(rows))
    indexed.sort(key=lambda item: (item[1]['box'][1], item[1]['box'][0]))
    heights = _row_target_heights(rows, image)
    typical_gap = _typical_line_gap(rows)
    max_gap_limit = max(5, typical_gap * 1.45) if typical_gap is not None else None
    blocks = []
    for idx, row in indexed:
        text_bullet, clean_text = _split_bullet(row['text'])
        is_label = _is_compact_label(row, rows)
        bullet_box = None
        marker_box = None
        if not is_label and image is not None:
            bg = _sample_edge_background(image, [row['box']])
            bullet_box = _detect_leading_dot(image, row['box'], bg)
            if bullet_box is None:
                marker_box = _detect_leading_marker(image, row['box'], bg)
        # 若原图左侧已经存在可见圆点或「圆点 + emoji」图标，一律保留原标记（避免 `• •` 和误合段）。
        if bullet_box is not None or marker_box is not None:
            bullet_kind = 'visual'
        elif text_bullet:
            bullet_kind = 'glyph'
        else:
            bullet_kind = None

        merged = False
        if blocks and not is_label:
            cand = blocks[-1]
            prev_row = cand['rows'][-1]
            prev_bullet = cand['bullet']
            if _should_merge_rows(
                prev_row, row, prev_bullet, bullet_kind,
                cand['box'][0], cand['is_label'], is_label, image, rows,
                max_gap_limit=max_gap_limit,
            ):
                cand['indices'].append(idx)
                cand['rows'].append(row)
                cand['heights'].append(heights[idx])
                cand['source_text'] = _join_lines(cand['source_text'], clean_text)
                bx0, by0, bx1, by1 = cand['box']
                rx0, ry0, rx1, ry1 = row['box']
                cand['box'] = (min(bx0, rx0), min(by0, ry0), max(bx1, rx1), max(by1, ry1))
                cand['is_paragraph'] = len(cand['rows']) > 1
                merged = True
        if not merged:
            blocks.append({
                'indices': [idx],
                'rows': [row],
                'heights': [heights[idx]],
                'box': tuple(row['box']),
                'source_text': clean_text if text_bullet else row['text'].strip(),
                'bullet': bullet_kind,
                'bullet_glyph': text_bullet,
                'bullet_box': bullet_box or marker_box,
                'is_label': is_label,
                'is_paragraph': False,
            })
    return blocks


def scan_glow(size):
    """多段极光柔光扫描带（紫蓝 → 冰青 → 高光锋线），一次生成、动画期零重绘。"""
    from PIL import Image

    width, height = size
    band = min(width, max(28, min(220, int(width * 0.42))))
    row = Image.new('RGBA', (band, 1))
    px = row.load()
    denom = max(1, band - 1)
    for x in range(band):
        t = x / denom
        env = math.sin(math.pi * t) ** 1.65
        crest = math.exp(-((t - 0.72) / 0.14) ** 2)
        alpha = int(min(138, round(env * 58 + crest * 64)))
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


def _estimate_ink_style(pixels, background):
    default = (31, 35, 40) if sum(background) > 380 else (245, 245, 245)
    distances = [sum((p[i] - background[i]) ** 2 for i in range(3)) for p in pixels]
    ink = [(distance, pixel) for distance, pixel in zip(distances, pixels) if distance > 35 ** 2]
    if len(ink) < max(6, len(pixels) // 200):
        return {'background': background, 'color': default, 'bold': False}
    ink.sort(key=lambda item: item[0], reverse=True)
    solid = [pixel for _, pixel in ink[:max(1, len(ink) // 3)]]
    color = tuple(int(median(p[c] for p in solid)) for c in range(3))
    # 抗锯齿细笔画很容易被拉成浅灰：中性墨色取实心段分位值，避免同段深浅不一。
    spread = max(color) - min(color)
    bg_sum = sum(background)
    if spread < 32 and solid:
        luma_sorted = sorted(solid, key=lambda p: p[0] + p[1] + p[2])
        if bg_sum > 540:
            color = luma_sorted[min(len(luma_sorted) - 1, len(luma_sorted) // 4)]
        elif bg_sum < 200:
            color = luma_sorted[max(0, (len(luma_sorted) * 3) // 4)]
    # 用核心实心像素占比判粗体（避开抗锯齿光晕和窄框误判）：常规体通常 0.25~0.32，粗体 >0.36。
    peak_dist = ink[0][0]
    core_thresh = max(70 ** 2, peak_dist * 0.45)
    core_count = sum(1 for dist, _ in ink if dist >= core_thresh)
    return {'background': background, 'color': color, 'bold': core_count / len(pixels) > 0.36}


def _extract_region_pixels(image, box, max_pixels=12000):
    region = image.crop(box).convert('RGB')
    data = list(region.get_flattened_data() if hasattr(region, 'get_flattened_data')
                else region.getdata())
    # 等步长抽样而非 thumbnail 缩放，避免小字横线被重采样糊成一片灰而虚高墨水覆盖率。
    if len(data) > max_pixels:
        step = max(2, len(data) // max_pixels)
        data = data[::step]
    return data


def sample_style(image, box):
    """从 OCR 行周围估算底色与墨色；颜色不足时回退到高对比深灰/浅白。"""
    background = _sample_edge_background(image, [box])
    pixels = _extract_region_pixels(image, box)
    return _estimate_ink_style(pixels, background)


def sample_block_style(image, block):
    """合并整个段落的所有行一起采样，保证同一段颜色与字重完全一致。"""
    boxes = [r['box'] for r in block['rows']]
    background = _sample_edge_background(image, boxes)
    per_row = max(2000, 18000 // max(1, len(boxes)))
    pixels = []
    for b in boxes:
        pixels.extend(_extract_region_pixels(image, b, max_pixels=per_row))
    return _estimate_ink_style(pixels, background)


def _find_vertical_divider(image, x_left, x_right, y0, y1, background=None):
    """检测右侧贯穿当前块的竖向边框线（如 GitHub Release 卡片右边框），避免译文撞线。"""
    if image is None or x_right - x_left < 3 or y1 - y0 < 12:
        return None
    if background is None:
        background = _sample_edge_background(image, [(x_left, y0, min(image.width, x_left + 8), y1)])
    top_pad = max(0, y0 - 8)
    bot_pad = min(image.height, y1 + 8)
    step = max(1, (bot_pad - top_pad) // 48)
    ys = range(top_pad, bot_pad, step)
    for x in range(max(0, x_left), min(image.width, x_right)):
        hits = 0
        for y in ys:
            p = image.getpixel((x, y))[:3]
            if sum((p[c] - background[c]) ** 2 for c in range(3)) > 14 ** 2:
                hits += 1
        if hits / len(ys) >= 0.85:
            return x
    return None


def _block_bounds(block, all_rows, size, image=None, background=None):
    """计算块可用排版区域：不覆盖相邻块，也不跨越水平/竖向分割线。"""
    bx0, by0, bx1, by1 = block['box']
    own_indices = set(block['indices'])
    right, bottom = size
    for idx, other in enumerate(all_rows):
        if idx in own_indices:
            continue
        ox0, oy0, ox1, oy1 = other['box']
        if oy0 < by1 and oy1 > by0 and ox0 >= bx1:
            right = min(right, ox0)
        if oy0 >= by1 and ox1 > bx0 and ox0 < right:
            bottom = min(bottom, oy0)
    if image is not None and right > bx1 + 2:
        vdiv_x = _find_vertical_divider(image, bx1 + 1, right, by0, by1, background)
        if vdiv_x is not None:
            right = max(bx1, vdiv_x - max(4, (by1 - by0) // 4))
    if image is not None and bottom > by1 + 3:
        # 紧贴文字框底缘的 1~2px 通常是链接下划线而非分割线，跳过后再探测横线。
        underline_guard = max(2, (by1 - by0) // 5)
        divider_y = _find_horizontal_divider(
            image, bx0, min(right, bx1), by1 + underline_guard, bottom, background)
        if divider_y is not None:
            bottom = divider_y - 1
    return bx0, by0, max(bx1, right), max(by1, bottom)


def _clear_block_background(draw, image, block, background, max_bottom):
    """清理块内每行文字（含链接下划线）及段内行间空白，保留外部像素与分割线。"""
    rows_sorted = sorted(block['rows'], key=lambda r: r['box'][1])
    for i, row in enumerate(rows_sorted):
        x0, y0, x1, y1 = row['box']
        h = y1 - y0
        clear_bottom = min(max_bottom, image.height, y1 + max(2, h // 5))
        draw.rectangle((x0, y0, x1 - 1, clear_bottom - 1), fill=background)
        if i + 1 < len(rows_sorted):
            nx0, ny0, nx1, _ = rows_sorted[i + 1]['box']
            if ny0 > clear_bottom:
                band_x0 = min(x0, nx0)
                band_x1 = max(x1, nx1)
                draw.rectangle((band_x0, clear_bottom, band_x1 - 1, ny0 - 1), fill=background)


def _draw_bullet_dot(draw, x0, y0, line_height, font_size, color):
    radius = max(2, round(font_size * 0.14))
    cx = x0 + radius + max(2, font_size // 5)
    cy = y0 + line_height // 2
    draw.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=color)


def _render_block_list(image, blocks, all_rows, translations):
    from PIL import ImageDraw
    result = image.convert('RGB').copy()
    source = image.convert('RGB')
    draw = ImageDraw.Draw(result)
    overflow = []
    for block, text in zip(blocks, translations):
        bx0, by0, bx1, by1 = block['box']
        style = sample_block_style(source, block)
        right, bottom = _block_bounds(block, all_rows, image.size, source, style['background'])[2:]
        is_label = block['is_label']
        if is_label:
            right, bottom = bx1, by1
        target_height = round(median(block['heights'])) if block['heights'] else (by1 - by0)
        # msyh 在字号 N 时汉字实高约等于 N；上限收紧到 1.0×，避免译文反向比原文大一圈。
        max_font_size = max(8, round(target_height * 1.0))

        bullet_indent = 0
        draw_glyph_bullet = (block['bullet'] == 'glyph'
                             and _detect_leading_dot(source, block['box'], style['background']) is None)
        if draw_glyph_bullet:
            bullet_indent = max(12, round(max_font_size * 0.9))

        draw_x0 = bx0 + bullet_indent
        # 首行若因左侧 emoji/图标而向右缩进，首行避开图标，续行回到正文左边距。
        first_row_x0 = block['rows'][0]['box'][0]
        first_line_indent = (max(0, first_row_x0 - bx0)
                             if block['is_paragraph'] and not draw_glyph_bullet and first_row_x0 > bx0
                             else 0)
        avail_w = right - draw_x0
        avail_h = bottom - by0
        if avail_w < 8 or avail_h < 8:
            overflow.extend(block['indices'])
            continue

        # 密集长段（≥ 3 行或较长译文）优先使用更紧凑的行距以维持全页统一字号，对齐微信视觉。
        is_dense = len(block['rows']) >= 3 or len(text) >= 110
        spacing_ratios = (0.24, 0.16, 0.08) if is_dense else (0.34, 0.24, 0.16, 0.08)
        fit = _fit(draw, text, avail_w, avail_h, max_font_size, style['bold'],
                   single_line=is_label, line_spacing_ratios=spacing_ratios,
                   first_line_indent=first_line_indent)
        if not fit:
            overflow.extend(block['indices'])
            continue

        font, wrapped, spacing, bounds = fit
        _clear_block_background(draw, source, block, style['background'], bottom)

        rendered_h = bounds[3] - bounds[1]
        is_single_visual_line = '\n' not in wrapped
        if is_single_visual_line and not block['is_paragraph']:
            # 单行标签/元信息/小标题垂直居中于原文字框，告别贴顶。
            draw_y = by0 + max(0, (by1 - by0 - rendered_h) // 2) - bounds[1]
            first_line_h = by1 - by0
        else:
            draw_y = by0 - bounds[1]
            first_line_h = max(8, round(font.size * 1.15))

        if draw_glyph_bullet:
            _draw_bullet_dot(draw, bx0, by0, first_line_h, font.size, style['color'])

        if first_line_indent > 0:
            lines = wrapped.split('\n')
            first_line = lines[0]
            rest_lines = '\n'.join(lines[1:])
            draw.text((draw_x0 + first_line_indent, draw_y), first_line,
                      font=font, fill=style['color'])
            if rest_lines:
                first_bbox = draw.textbbox((0, 0), first_line, font=font)
                # 与 PIL multiline_text 保持相同行推进：单行高取字形度量加行距。
                line_step = max(font.size, first_bbox[3] - first_bbox[1]) + spacing
                draw.multiline_text((draw_x0, draw_y + line_step), rest_lines,
                                    font=font, fill=style['color'], spacing=spacing)
        else:
            draw.multiline_text((draw_x0, draw_y), wrapped, font=font,
                                fill=style['color'], spacing=spacing)
    return result, overflow


def render_blocks(image, blocks, translations):
    """按段落/列表块统一排版渲染，返回 (结果图, 溢出原始行下标列表)。"""
    all_rows = [None] * sum(len(b['indices']) for b in blocks)
    for b in blocks:
        for idx, row in zip(b['indices'], b['rows']):
            all_rows[idx] = row
    return _render_block_list(image, blocks, all_rows, translations)


def render_translation(image, rows, translations):
    """逐行接口（保留兼容）：内部复用块渲染器，自动剥离项目符号与统一样式。"""
    heights = _consistent_text_heights(rows)
    blocks = []
    cleaned = list(translations)
    for idx, (row, text) in enumerate(zip(rows, translations)):
        bullet_glyph, clean = _split_bullet(text)
        blocks.append({
            'indices': [idx],
            'rows': [row],
            'heights': [heights[idx]],
            'box': tuple(row['box']),
            'source_text': row['text'].strip(),
            'bullet': 'glyph' if bullet_glyph else None,
            'bullet_glyph': bullet_glyph,
            'bullet_box': None,
            'is_label': _is_compact_label(row, rows),
            'is_paragraph': False,
        })
        cleaned[idx] = clean if bullet_glyph else text
    return _render_block_list(image, blocks, rows, cleaned)
