"""解析笔记正文中的内部 Markdown 链接；不依赖可选包或 API 层。"""
import re

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_PART = re.compile(
    r"(?P<code>(?P<ticks>`+)[^\n]*?(?P=ticks))(?!`)"
    r"|(?P<link>(?<!!)\[(?:\\.|[^\]\\])*\]\(#/notes/(?P<uid>[\w-]{8,64})\))")


def transform_links(body, replace):
    """跳过代码围栏与行内代码，只转换实际链接；replace 接收链接和目标 UID。"""
    fence_char, fence_len = '', 0
    output = []
    for line in str(body or '').splitlines(keepends=True):
        match = _FENCE.match(line)
        if match:
            marker, tail = match.groups()
            if not fence_char:
                fence_char, fence_len = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not tail.strip():
                fence_char, fence_len = '', 0
            output.append(line)
            continue
        if fence_char:
            output.append(line)
            continue
        output.append(_PART.sub(lambda m: replace(m.group('link'), m.group('uid'))
                                if m.group('link') else m.group(0), line))
    return ''.join(output)


def linked_note_ids(body):
    found = set()
    def collect(link, uid):
        found.add(uid)
        return link
    transform_links(body, collect)
    return found
