"""对比引擎：任意内容先解析成规范结构，再进唯一的 diff 引擎。

- 文本：行级 LCS 对齐（difflib，关 autojunk）+ 成对变更行的字符级行内高亮
  （CJK 没有空格，"词级"就是字符级）；返回结构化 IR 供前端渲染。
- 图片：Pillow 像素差分——差异热区图（红罩标出改动像素）+ 变更占比。

diff 引擎只认 IR；加新格式 = 只写一个解析函数，不动本文件的比对逻辑。
"""
import difflib
import hashlib
import os

MAX_TEXT_CHARS = 2_000_000     # 单侧字符上限（约一本小说）
MAX_TEXT_LINES = 50_000        # 单侧行数上限
MAX_INLINE_CHARS = 300         # 超过此长度的行不做行内高亮（性能与可读性）
DIFF_PIXEL_THRESHOLD = 24      # 灰度差超过该值才算"变化"（抗压缩噪声）


class CompareError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _char_segments(a: str, b: str):
    """成对两行的字符级差异 → (a_segs, b_segs)，seg = [text, kind]，kind: eq/add/del。
    任一行过长返回 (None, None)，前端整行标色。"""
    if len(a) > MAX_INLINE_CHARS or len(b) > MAX_INLINE_CHARS:
        return None, None
    sm = difflib.SequenceMatcher(None, list(a), list(b), autojunk=False)
    a_segs, b_segs = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        at, bt = a[i1:i2], b[j1:j2]
        if tag == "equal":
            if at:
                a_segs.append([at, "eq"])
                b_segs.append([bt, "eq"])
        else:
            if at:
                a_segs.append([at, "del"])
            if bt:
                b_segs.append([bt, "add"])
    return a_segs or None, b_segs or None


def diff_text(left: str, right: str) -> dict:
    """两段文本 → 渲染 IR。

    blocks[].type:
      equal   左右逐行相同（长块前端可折叠）
      delete  左有右无；insert 右有左无
      replace 成对变更：行内带字符级 segs（[text, kind]），多出的行退化为纯删/纯增
    """
    if len(left) > MAX_TEXT_CHARS or len(right) > MAX_TEXT_CHARS:
        raise CompareError(400, "文本过大（单侧超过 200 万字符）")
    ll, rl = left.splitlines(), right.splitlines()
    if len(ll) > MAX_TEXT_LINES or len(rl) > MAX_TEXT_LINES:
        raise CompareError(400, f"文本过大（单侧超过 {MAX_TEXT_LINES} 行）")

    sm = difflib.SequenceMatcher(None, ll, rl, autojunk=False)
    blocks: list[dict] = []
    stats = {"added": 0, "removed": 0, "changed": 0}
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            blocks.append({
                "type": "equal",
                "left": [[i + 1, ll[i]] for i in range(i1, i2)],
                "right": [[j + 1, rl[j]] for j in range(j1, j2)],
            })
        elif tag == "delete":
            blocks.append({"type": "delete",
                           "left": [[i + 1, ll[i]] for i in range(i1, i2)]})
            stats["removed"] += i2 - i1
        elif tag == "insert":
            blocks.append({"type": "insert",
                           "right": [[j + 1, rl[j]] for j in range(j1, j2)]})
            stats["added"] += j2 - j1
        else:  # replace
            left_rows, right_rows = [], []
            for k in range(max(i2 - i1, j2 - j1)):
                a = ll[i1 + k] if i1 + k < i2 else None
                b = rl[j1 + k] if j1 + k < j2 else None
                if a is not None and b is not None:
                    sa, sb = _char_segments(a, b)
                    left_rows.append([i1 + k + 1, a, sa])
                    right_rows.append([j1 + k + 1, b, sb])
                    stats["changed"] += 1
                elif a is not None:
                    left_rows.append([i1 + k + 1, a, None])
                    stats["removed"] += 1
                else:
                    right_rows.append([j1 + k + 1, b, None])
                    stats["added"] += 1
            blocks.append({"type": "replace", "left": left_rows, "right": right_rows})

    same = not (stats["added"] or stats["removed"] or stats["changed"])
    return {"type": "text", "blocks": blocks, "stats": stats, "same": same}


def read_text_file(path: str) -> str:
    """读本地文本文件：utf-8-sig → utf-8 → gbk 逐级尝试，最后容错替换。
    中文环境常见的 GBK 导出文件也能直接比。"""
    try:
        size = os.path.getsize(path)
    except OSError as e:
        raise CompareError(400, f"文件不存在：{path}") from e
    if size > 16 * 1024 * 1024:
        raise CompareError(400, "文本文件超过 16MB，不支持对比")
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "utf-8", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def cache_key(*paths: str) -> str:
    """对比缓存键：两个文件的路径+大小+修改时间指纹。"""
    parts = []
    for p in paths:
        try:
            st = os.stat(p)
            parts.append(f"{os.path.abspath(p)}|{st.st_size}|{st.st_mtime}")
        except OSError:
            parts.append(f"{os.path.abspath(p)}|?")
    return hashlib.sha1("|".join(parts).encode("utf-8", "replace")).hexdigest()[:16]


def diff_images(left_path: str, right_path: str, base_dir: str) -> dict:
    """图片像素对比：差异热区图（红罩标出变化像素）落盘到
    <base_dir>/<两文件指纹>/diff.png，返回的 diff_url 与之一一对应。
    需要 Pillow（桌面端已随装）。"""
    try:
        from PIL import Image, ImageChops
    except ImportError as e:
        raise CompareError(
            503, "图片对比需要 Pillow：pip install -r requirements-desktop.txt") from e

    try:
        a = Image.open(left_path)
        b = Image.open(right_path)
        a.load()
        b.load()
    except Exception as e:
        raise CompareError(400, f"图片无法读取：{e}") from e

    key = cache_key(left_path, right_path)
    same_size = a.size == b.size
    identical = False
    changed_ratio = None
    diff_url = None
    if same_size:
        ra, rb = a.convert("RGB"), b.convert("RGB")
        d = ImageChops.difference(ra, rb).convert("L")
        if d.getbbox() is None:
            identical = True
        else:
            mask = d.point(lambda v: 255 if v > DIFF_PIXEL_THRESHOLD else 0)
            hist = mask.histogram()
            total = ra.size[0] * ra.size[1]
            changed_ratio = round(hist[255] / total, 4) if total else 0.0
            overlay = Image.new("RGBA", ra.size, (239, 68, 68, 120))
            blank = Image.new("RGBA", ra.size, (0, 0, 0, 0))
            heat = Image.composite(overlay, blank, mask)
            out = Image.alpha_composite(ra.convert("RGBA"), heat).convert("RGB")
            out_dir = os.path.join(base_dir, key)
            os.makedirs(out_dir, exist_ok=True)
            out.save(os.path.join(out_dir, "diff.png"))
            diff_url = f"/api/compare/file/{key}/diff.png"

    return {
        "same_size": same_size,
        "size_a": list(a.size),
        "size_b": list(b.size),
        "identical": identical,
        "changed_ratio": changed_ratio,
        "diff_url": diff_url,
    }
