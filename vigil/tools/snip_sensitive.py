"""截图敏感信息候选检测：仅本地匹配，输出需确认的整行坐标。"""
import ipaddress
import re

# 完全不透明：浅色边缘只是装饰，绝不能把原图混进遮挡区域。
REDACTION_FILL = '#273548'
REDACTION_EDGE = '#607089'

_PATTERNS = (
    re.compile(r'(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)+', re.I),
    re.compile(r'(?<!\d)1[3-9]\d{9}(?!\d)'),
    re.compile(r'(?<!\d)\d{17}[\dXx](?!\w)'),
)
_IP = re.compile(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])')


def confirmation_position(selection, screen, size):
    """优先放选区上方，其次下方；空间不足时夹在虚拟桌面内。"""
    width, height = size
    sw, sh = screen
    x = selection['x'] + (selection['w'] - width) // 2
    x = max(0, min(x, sw - width))
    above = selection['y'] - height - 12
    below = selection['y'] + selection['h'] + 12
    y = above if above >= 0 else below
    return x, max(0, min(y, sh - height))


def sensitive_rows(rows):
    """以 OCR 行为遮挡单位，避免字符坐标估算导致部分敏感信息泄露。"""
    found = []
    for row in rows:
        text = row.get('text', '')
        matched = any(pattern.search(text) for pattern in _PATTERNS)
        if not matched:
            for match in _IP.finditer(text):
                try:
                    ipaddress.IPv4Address(match.group())
                    matched = True
                    break
                except ipaddress.AddressValueError:
                    continue
        if matched:
            found.append(row['box'])
    return found
