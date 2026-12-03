"""PDF → DXF 转换器（矢量 PDF 图纸还原为可编辑 CAD 几何）。

只处理矢量 PDF：页面内容是路径/文字对象（CAD 软件导出的图纸）。
扫描件（页面仅含图片）在 detect 阶段直接拒绝——图像转矢量是另一门
学科，硬转只能产出垃圾，明确拒绝本身就是效果承诺的一部分。

管线四阶段，每阶段独立可测：
1. extract   —— fitz 抽取路径/文字/变换，统一到「页面坐标（磅，原点左下）」；
2. fit       —— 贝塞尔链 → 图元识别：圆/圆弧最小二乘拟合（CAD 导出的
                圆和圆弧在 PDF 里全是贝塞尔段，不拟合就退化成几百段折线，
                这是「能用」与「还原」的分水岭），直线合并共线段；
3. semantic  —— 颜色/线宽/虚线 → DXF 图层与线型；裁剪框剔除不可见几何；
4. emit      —— ezdxf 写 DXF（单位换算、y 轴翻转）。

文字双模式：tt（TrueType，位置+ToUnicode 还原字符 → TEXT 实体）/
path（SHX 描边或编码不可靠时，路径已进几何管线，文字整体跳过）。
"""
from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass, field

log = logging.getLogger("vigil.pdf2cad")

MM_PER_PT = 25.4 / 72.0          # 1 磅 = 0.3527…mm
DEFAULT_TOLERANCE = 0.35          # 拟合容差（mm）——CAD 图纸公差量级
MIN_FIT_POINTS = 4
ARC_FULL_TAU = math.tau

# DXF 目标版本白名单（ezdxf.new / 降级均只接受这些发布名）
DXF_VERSIONS = ("R12", "R2000", "R2004", "R2007", "R2010", "R2013", "R2018")
DEFAULT_DXF_VERSION = "R2010"
# true_color（420 组码）自 R2004 起才有；更老版本必须映射为索引色
_NO_TRUE_COLOR = ("R12", "R2000")


class Pdf2CadError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def normalize_dxf_version(v) -> str:
    """校验 DXF 目标版本；空 → 默认 R2010；非法抛 400。"""
    s = str(v or "").strip().upper() or DEFAULT_DXF_VERSION
    if s not in DXF_VERSIONS:
        raise Pdf2CadError(
            f"不支持的 DXF 版本：{v}（可选 {'/'.join(DXF_VERSIONS)}）", 400)
    return s


def ezdxf_available() -> bool:
    try:
        import ezdxf  # noqa: F401
        return True
    except ImportError:
        return False


# ============================================================
# 数据模型：中间图元（页面坐标，磅，y 向上）
# ============================================================

@dataclass
class Seg:
    """直线段或贝塞尔链。bezier=True 时 pts = [p0, c1, c2, p1, c1, c2, p1, ...]
    （每 3 个控制点接一个锚点，链长 ≡ 1 mod 3；闭合尾线后 +1）。"""
    pts: list
    color: tuple            # 0-1 RGB
    width: float            # 磅；0 = hairline
    dashes: str             # PDF dash 数组文本，'' = 实线
    filled: bool
    clip: tuple | None = None   # 页面坐标裁剪矩形 (x0, y0, x1, y1)
    bezier: bool = False


@dataclass
class PdfText:
    x: float
    y: float                # 基线左端（页面坐标）
    size: float             # 字高（磅）
    text: str
    color: tuple
    rot_deg: float = 0.0
    font: str = ""
    bbox: tuple = (0.0, 0.0, 0.0, 0.0)   # 页面坐标 (x0, y0, x1, y1)


@dataclass
class PageContent:
    segs: list = field(default_factory=list)
    texts: list = field(default_factory=list)
    clips: list = field(default_factory=list)
    images: int = 0
    page_w: float = 0.0
    page_h: float = 0.0


@dataclass
class Primitive:
    """拟合后的 CAD 图元（已换算到目标坐标系的 DXF 语义）。"""
    kind: str               # LINE / CIRCLE / ARC / POLYLINE
    layer: str
    color: tuple
    width_mm: float
    linetype: str           # 样式线型（虚线样式 = DASHn）
    entity_linetype: str = "BYLAYER"   # 实体线型覆盖：预切虚线段用 CONTINUOUS
    # 几何字段（按 kind 取用，坐标均为目标单位）
    p1: tuple | None = None
    p2: tuple | None = None
    center: tuple | None = None
    radius: float = 0.0
    a0: float = 0.0         # 弧起始角（deg，CCW）
    a1: float = 0.0         # 弧终止角
    pts: list = field(default_factory=list)
    closed: bool = False


# ============================================================
# 阶段 1：抽取
# ============================================================

def detect_scan(path: str) -> bool:
    """页面是否为扫描件：内容流里没有矢量路径，只有整页图片。"""
    import fitz
    with fitz.open(path) as doc:
        for page in doc:
            drawings = page.get_drawings(extended=True)
            if drawings:
                return False
            texts = page.get_text("words")
            if texts:
                return False
        return True


def extract_page(page) -> PageContent:
    """抽取一页：路径 → Seg，文字 → PdfText。坐标统一为页面坐标
    （fitz 的 rect 原点在左上，翻 y 到左下，页高用 page.rect.height）。"""
    content = PageContent(page_w=page.rect.width, page_h=page.rect.height)
    H = page.rect.height

    def to_page(pt):
        return (pt.x, H - pt.y)

    for d in page.get_drawings(extended=True):
        clip = None
        r = d.get("scissor")
        if r is not None and not r.is_empty:
            clip = (r.x0, H - r.y1, r.x1, H - r.y0)
        # 单遍按序拼接：连续 c 延长当前链；l 回到链头则封口（闭合圆链），
        # 否则断链独立成线段。CAD 圆 = 4 段 90° 贝塞尔、弧 = 多段 c，
        # 必须拼成整链才能做整圆/整弧拟合（逐段拟合会把圆拆成 4 个 90° 弧）
        chains: list = []          # [pts, closed]
        cur: list | None = None

        def _flush():
            nonlocal cur
            if cur is not None and len(cur) >= 4:
                chains.append([cur, False])
            cur = None

        for item in d["items"]:
            kind = item[0]
            if kind == "c":
                p0, p1, p2, p3 = (to_page(item[1]), to_page(item[2]),
                                  to_page(item[3]), to_page(item[4]))
                if cur is None:
                    cur = [p0, p1, p2, p3]
                elif _same_pt(cur[-1], p0):
                    cur += [p1, p2, p3]
                else:
                    _flush()
                    cur = [p0, p1, p2, p3]
            elif kind == "l":
                p1, p2 = to_page(item[1]), to_page(item[2])
                if math.dist(p1, p2) < 1e-9:
                    continue
                if cur is not None and _same_pt(cur[-1], p1) \
                        and _same_pt(p2, cur[0]):
                    chains.append([cur + [p2], True])   # 闭合尾线
                    cur = None
                else:
                    _flush()
                    content.segs.append(Seg(
                        pts=[p1, p2], color=_color_of(d), width=_width_of(d),
                        dashes=_dash_of(d), filled=False, clip=clip))
            elif kind == "qu":
                _flush()
                q = item[1]
                pts = [to_page(q.ul), to_page(q.ur), to_page(q.lr), to_page(q.ll)]
                content.segs.append(Seg(
                    pts=pts + [pts[0]], color=_color_of(d), width=_width_of(d),
                    dashes=_dash_of(d), filled=False, clip=clip))
            elif kind == "re":
                _flush()
                r2 = item[1]
                x0, y0 = to_page(r2.tl)
                x1, y1 = to_page(r2.br)
                pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
                content.segs.append(Seg(
                    pts=pts, color=_color_of(d), width=_width_of(d),
                    dashes=_dash_of(d), filled=False, clip=clip))
        _flush()
        for pts_, closed in chains:
            content.segs.append(Seg(
                pts=pts_, color=_color_of(d), width=_width_of(d),
                dashes=_dash_of(d), filled=False, clip=clip, bezier=True))

    tp = page.get_text("rawdict")
    for block in tp.get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                text = "".join(ch.get("c", "") for ch in span.get("chars", []))
                text = text.strip()
                if not text:
                    continue
                x0, y0, x1, y1 = span["bbox"]
                # fitz bbox 原点左上；基线 ≈ bbox 底部略上移（descender 的
                # 一半经验值），旋转取行方向
                dir_x, dir_y = line.get("dir", (1, 0))
                rot = math.degrees(math.atan2(dir_y, dir_x)) % 360.0
                baseline_y = H - (y1 - (y1 - y0) * 0.18)
                content.texts.append(PdfText(
                    x=x0, y=baseline_y, size=span["size"], text=text,
                    color=_color_of(span), rot_deg=rot,
                    font=str(span.get("font") or ""),
                    bbox=(x0, H - y1, x1, H - y0)))
    content.images = len(page.get_images())
    return content


def _same_pt(a, b, eps: float = 0.01) -> bool:
    """端点衔接判断。fitz 坐标经 float32/内部变换，相邻段共享端点实测有
    ~1e-2pt 抖动；eps=0.01pt（3.5μm）仍远小于最小拟合公差 0.05mm。"""
    return abs(a[0] - b[0]) <= eps and abs(a[1] - b[1]) <= eps


def _color_of(d) -> tuple:
    c = d.get("color")
    if isinstance(c, (tuple, list)) and len(c) == 3:
        return tuple(c)
    if isinstance(c, (int, float)):          # 灰度
        return (c, c, c)
    return (0.0, 0.0, 0.0)


def _width_of(d) -> float:
    w = d.get("width")
    try:
        return max(0.0, float(w or 0))
    except (TypeError, ValueError):
        return 0.0


def _dash_of(d) -> str:
    dashes = d.get("dashes") or ""
    return "" if str(dashes).strip() in ("", "[] 0") else str(dashes)


# ============================================================
# 阶段 2：图元拟合（质量的分水岭）
# ============================================================

def _flatten_chain(chain: list, steps: int = 24) -> list:
    """贝塞尔链采样为点列。链结构 [p0, c1, c2, p1, c1, c2, p1, ...]，
    锚点在索引 0,3,6,...；闭合链可能多一个回起点的尾点，剥掉。
    逐段独立采样（段数 = (len-1)//3，余数尾点忽略）。"""
    pts = []
    n_curve = (len(chain) - 1) // 3
    for i in range(n_curve):
        seg4 = chain[i * 3: i * 3 + 4]
        if len(seg4) < 4:
            break
        p0, c1, c2, p1 = seg4
        for s in range(steps):
            t = s / steps
            mt = 1 - t
            x = (mt ** 3 * p0[0] + 3 * mt * mt * t * c1[0]
                 + 3 * mt * t * t * c2[0] + t ** 3 * p1[0])
            y = (mt ** 3 * p0[1] + 3 * mt * mt * t * c1[1]
                 + 3 * mt * t * t * c2[1] + t ** 3 * p1[1])
            pts.append((x, y))
    pts.append(chain[n_curve * 3])   # 最后一段的终点锚点
    return pts


def _sample_seg(seg: Seg, scale: float = 1.0) -> list:
    """Seg → 采样点列。直线段直接端点；贝塞尔链按曲率采样。"""
    if len(seg.pts) == 2:
        return list(seg.pts)
    return _flatten_chain(seg.pts)


def fit_circle(points: list):
    """最小二乘圆拟合（Kasa 代数解 + 几何精化）。
    返回 (center, radius, rms) 或 None（退化/拟合差）。"""
    n = len(points)
    if n < MIN_FIT_POINTS:
        return None
    sx = sum(p[0] for p in points)
    sy = sum(p[1] for p in points)
    sz = sum(p[0] * p[0] + p[1] * p[1] for p in points)
    sxx = sum(p[0] * p[0] for p in points)
    syy = sum(p[1] * p[1] for p in points)
    sxy = sum(p[0] * p[1] for p in points)
    sxz = sum(p[0] * (p[0] * p[0] + p[1] * p[1]) for p in points)
    syz = sum(p[1] * (p[0] * p[0] + p[1] * p[1]) for p in points)
    # 解线性方程组 [sxx sxy sx; sxy syy sy; sx sy n] · [A B C] = [sxz syz sz]
    det = (sxx * syy * n + sxy * sy * sx + sx * sxy * sy
           - sx * syy * sx - sxy * sxy * n - sxx * sy * sy)
    if abs(det) < 1e-12:
        return None
    a = ((sxz * syy * n + syz * sy * sx + sz * sxy * sy
          - sz * syy * sx - syz * sxy * n - sxz * sy * sy) / det)
    b = ((sxx * syz * n + sxy * sz * sx + sx * sxz * sy
          - sx * syz * sx - sxy * sxz * n - sxx * sz * sy) / det)
    c = ((sxx * syy * sz + sxy * sy * sxz + sx * sxy * syz
          - sx * syy * sxz - sxy * sxy * sz - sxx * sy * syz) / det)
    if abs(c + a * a / 2 + b * b / 2) < 1e-12:
        return None
    cx, cy = a / 2, b / 2
    r2 = c + cx * cx + cy * cy
    if r2 <= 0:
        return None
    r = math.sqrt(r2)
    # RMS 残差（几何距离）
    sse = sum((math.hypot(p[0] - cx, p[1] - cy) - r) ** 2 for p in points)
    rms = math.sqrt(sse / n)
    return (cx, cy), r, rms


def _angular_span(points: list, center: tuple) -> tuple:
    """点列绕圆心的角度范围。返回 (a0_deg, span_deg)，span>360 视为整圆。"""
    angles = []
    for p in points:
        ang = math.degrees(math.atan2(p[1] - center[1], p[0] - center[0]))
        angles.append(ang)
    # 累计展开（处理 ±180 跳变）
    unwrapped = [angles[0]]
    for a in angles[1:]:
        d = (a - unwrapped[-1] + 180) % 360 - 180
        unwrapped.append(unwrapped[-1] + d)
    total = unwrapped[-1] - unwrapped[0]
    a0 = angles[0] % 360
    if abs(total) >= 355:
        return 0.0, 360.0
    if total >= 0:
        return a0, total
    # 顺时针点列：DXF ARC 固定 CCW，换算为从终止角起的逆时针弧
    a1 = angles[-1] % 360
    return a1, -total


def _is_closed(points: list, tol: float) -> bool:
    return len(points) >= 3 and math.dist(points[0], points[-1]) <= tol


def _fit_arc_from_chain(chain_pts: list, tol_mm: float, scale: float):
    """贝塞尔链 → 圆/圆弧。tol 单位 mm，chain 单位磅。
    返回 ("circle", cx, cy, r) / ("arc", cx, cy, r, a0, span) / None。"""
    pts = chain_pts
    if len(pts) < MIN_FIT_POINTS:
        return None
    fit = fit_circle(pts)
    if fit is None:
        return None
    (cx, cy), r, rms = fit
    tol_pts = tol_mm / MM_PER_PT
    if rms > tol_pts * 0.5:      # 拟合残差过半容差：不是圆弧
        return None
    a0, span = _angular_span(pts, (cx, cy))
    if span >= 359.0:
        return ("circle", cx, cy, r)
    return ("arc", cx, cy, r, a0, span)


def _merge_collinear(pts: list, tol_pts: float) -> list:
    """共线点合并：连续方向变化小于阈值的中点删除。"""
    if len(pts) <= 2:
        return pts
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        ax, ay = out[-1]
        bx, by = pts[i]
        cx_, cy_ = pts[i + 1]
        v1 = (bx - ax, by - ay)
        v2 = (cx_ - bx, cy_ - by)
        n1 = math.hypot(*v1) or 1e-12
        n2 = math.hypot(*v2) or 1e-12
        cross = (v1[0] * v2[1] - v1[1] * v2[0]) / (n1 * n2)
        if abs(cross) > 1e-4 or abs(math.atan2(v1[1], v1[0])
                                    - math.atan2(v2[1], v2[0])) > 0.3:
            out.append(pts[i])
    out.append(pts[-1])
    return out


def _visible(seg: Seg) -> bool:
    """裁剪框剔除：段完全在 scissor 外（不可见）返回 False。
    简化策略：取段包围盒与裁剪框相交即保留（局部相交按整段保留，
    CAD 图纸里裁剪多为整组隐藏，逐段布尔裁剪的复杂度不值得）。"""
    if seg.clip is None:
        return True
    x0, y0, x1, y1 = seg.clip
    sx0 = min(p[0] for p in seg.pts)
    sy0 = min(p[1] for p in seg.pts)
    sx1 = max(p[0] for p in seg.pts)
    sy1 = max(p[1] for p in seg.pts)
    return not (sx1 < x0 or sx0 > x1 or sy1 < y0 or sy0 > y1)


# ============================================================
# 阶段 3：语义（图层/线型/颜色）
# ============================================================

class _LayerTable:
    """样式 → 图层名/线型 去重表。颜色用真彩色画在对应图层上；
    虚线样式绑定到图层线型（图层不挂线型 = 中心线变实线，已翻车）。"""

    def __init__(self):
        self._styles: dict = {}      # style key -> (layer name, linetype)
        self._lt: dict = {}

    def layer(self, color: tuple, width: float, dashes: str) -> tuple:
        key = (tuple(round(c, 3) for c in color), round(width, 2),
               dashes or "")
        if key not in self._styles:
            name = f"P{len(self._styles) + 1:02d}_{_color_name(color)}"
            self._styles[key] = (name, self.linetype(dashes))
        return self._styles[key]

    def layer_linetype(self, layer: str) -> str:
        for name, lt in self._styles.values():
            if name == layer:
                return lt
        return "CONTINUOUS"

    def linetype(self, dashes: str) -> str:
        if not dashes:
            return "CONTINUOUS"
        if dashes in self._lt:
            return self._lt[dashes]
        name = f"DASH{len(self._lt) + 1}"
        self._lt[dashes] = name
        return name

    def cycle(self, linetype: str) -> float:
        """线型图案周期（mm）：一段虚线+一段空隙的总长。"""
        for dashes, name in self._lt.items():
            if name == linetype:
                import re
                nums = [abs(float(x)) for x in
                        re.findall(r"-?\d+\.?\d*", dashes)]
                return sum(nums) * MM_PER_PT or 1.0
        return 1.0

    @property
    def linetypes(self) -> dict:
        return dict(self._lt)


def _color_name(color: tuple) -> str:
    r, g, b = (int(round(c * 255)) for c in color)
    if r < 40 and g < 40 and b < 40:
        return "黑"
    if r > 200 and g > 200 and b > 200:
        return "白"
    if r > 150 and g < 100 and b < 100:
        return "红"
    if g > 120 and r < 120 and b < 120:
        return "绿"
    if b > 150 and r < 100 and g < 150:
        return "蓝"
    if r > 150 and g > 120 and b < 100:
        return "黄"
    return f"{r:02X}{g:02X}{b:02X}"


def _dash_to_pattern(dashes: str, width_mm: float) -> list:
    """PDF dash 数组 '[3 2] 0' → DXF 线型 pattern（落笔/抬笔交替，单位 mm）。
    开头若有负段（间隙先行）归一化为落笔先行。"""
    import re
    nums = [float(x) for x in re.findall(r"-?\d+\.?\d*", dashes)]
    if not nums:
        return [2.0, 1.0]
    pattern = [abs(v) for v in nums if v != 0] or [2.0, 1.0]
    # 相位（末尾单独的数）通常为 0，忽略；长度太小（hairline 虚线）放大到可渲染
    scale = max(1.0, 0.5 / max(pattern)) if min(pattern) < 0.5 else 1.0
    pattern = [round(v * scale * MM_PER_PT, 3) for v in pattern]
    return pattern if len(pattern) % 2 == 0 else pattern + pattern[:1]


# ============================================================
# 阶段 4：组装与写出
# ============================================================

def _emit_primitive(prim: Primitive, msp, true_colors: dict,
                    dxf_version: str = DEFAULT_DXF_VERSION):
    lay = prim.layer
    attrs = {"layer": lay, "linetype": prim.entity_linetype}
    if prim.kind == "LINE":
        e = msp.add_line(prim.p1, prim.p2, dxfattribs=attrs)
    elif prim.kind == "CIRCLE":
        e = msp.add_circle(prim.center, prim.radius, dxfattribs=attrs)
    elif prim.kind == "ARC":
        e = msp.add_arc(prim.center, prim.radius, prim.a0,
                        (prim.a0 + prim.a1) % 360.0 if prim.a1 < 360 else 360.0,
                        dxfattribs=attrs)
        a1 = prim.a0 + prim.a1
        e.dxf.end_angle = a1 % 360.0 if a1 % 360.0 else 360.0
    elif prim.kind == "POLYLINE":
        if dxf_version == "R12":
            # R12 无 LWPOLYLINE：写旧式 POLYLINE（PDF 采样点无凸度）
            e = msp.add_polyline2d(prim.pts, format="xy", dxfattribs=attrs,
                                   close=prim.closed)
        else:
            e = msp.add_lwpolyline(prim.pts, format="xy", dxfattribs=attrs,
                                   close=prim.closed)
    else:
        return
    r, g, b = (int(round(c * 255)) for c in prim.color)
    true_colors[e.dxf.handle] = (r << 16) | (g << 8) | b


def convert_pdf_to_dxf(path: str, out_path: str,
                       unit: str = "mm",
                       text_mode: str = "auto",
                       tolerance_mm: float = DEFAULT_TOLERANCE,
                       pages: list | None = None,
                       dxf_version: str = DEFAULT_DXF_VERSION) -> dict:
    """转换主入口。返回统计 {pages, entities, circles, arcs, lines,
    polylines, texts, skipped_scan}。pages 为 1-based 页码列表（None=全部）。"""
    import fitz
    try:
        import ezdxf
    except ImportError as e:
        raise Pdf2CadError(
            "DXF 写出组件未安装：请到设置或依赖页执行 pip install ezdxf", 503) from e
    ver = normalize_dxf_version(dxf_version)

    if not os.path.isfile(path):
        raise Pdf2CadError("文件不存在", 404)
    if detect_scan(path):
        raise Pdf2CadError(
            "这是扫描件/图片型 PDF（页面只有图像，没有矢量线条），无法还原为"
            "可编辑的 CAD 图形。请改用矢量 PDF（CAD 软件另存/导出的 PDF）。", 422)

    if unit == "mm":
        scale = MM_PER_PT
        insunits = 4            # mm
    elif unit == "cm":
        scale = MM_PER_PT / 10
        insunits = 5
    elif unit == "inch":
        scale = 1.0 / 72.0
        insunits = 1
    else:
        scale = 1.0             # pt 原样
        insunits = 0
    tol = max(0.05, min(5.0, float(tolerance_mm)))

    layers = _LayerTable()
    prims: list[Primitive] = []
    n_text = 0
    page_rows = []

    with fitz.open(path) as doc:
        page_ids = range(1, doc.page_count + 1) if not pages else pages
        for pno in page_ids:
            if not (1 <= pno <= doc.page_count):
                continue
            page = doc[pno - 1]
            content = extract_page(page)

            for seg in content.segs:
                if not _visible(seg):
                    continue
                pts = _sample_seg(seg)
                if len(pts) < 2:
                    continue
                layer, lt = layers.layer(seg.color, seg.width, seg.dashes)
                w_mm = seg.width * scale
                # 导出器把点画线拆成片段、每片段自带相位 0 的完整虚线数组，
                # 实体跟随图层 DASH 线型即可与 PDF 渲染逐段一致
                # —— 曲线拟合：贝塞尔链尝试圆/圆弧（闭合链拟合达标=整圆）——
                if seg.bezier and len(seg.pts) > 2:
                    flat = _flatten_chain(seg.pts)
                    fit = _fit_arc_from_chain(flat, tol, scale)
                    if fit is not None:
                        if fit[0] == "circle":
                            _, cx, cy, r = fit
                            prims.append(Primitive(
                                "CIRCLE", layer, seg.color, w_mm, lt,
                                center=(cx * scale, cy * scale), radius=r * scale))
                        else:
                            _, cx, cy, r, a0, span = fit
                            prims.append(Primitive(
                                "ARC", layer, seg.color, w_mm, lt,
                                center=(cx * scale, cy * scale), radius=r * scale,
                                a0=a0, a1=span))
                        continue
                # —— 折线/直线：共线合并后按闭合与否输出 ——
                if seg.bezier and len(seg.pts) > 2:
                    flat = _flatten_chain(seg.pts)
                else:
                    flat = list(seg.pts)
                merged = _merge_collinear(flat, tol / MM_PER_PT)
                closed = _is_closed(merged, tol / MM_PER_PT * 2)
                coords = [(px_ * scale, py_ * scale) for px_, py_ in merged]
                if len(coords) == 2:
                    prims.append(Primitive(
                        "LINE", layer, seg.color, w_mm, lt,
                        p1=coords[0], p2=coords[1]))
                else:
                    prims.append(Primitive(
                        "POLYLINE", layer, seg.color, w_mm, lt,
                        pts=coords, closed=closed))

            # —— 文字 ——
            mode = text_mode
            if mode == "auto":
                # 有 ToUnicode 可靠映射（rawdict 能拿到字符）即 tt 模式
                mode = "tt" if content.texts else "path"
            if mode in ("tt", "text") and content.texts:
                layer, _ = layers.layer((0, 0, 0), 0, "")
                for t in content.texts:
                    prims.append(Primitive(
                        "TEXT", layer, t.color, 0, "CONTINUOUS"))
                    p = prims[-1]
                    p.kind = "TEXT"
                    p.p1 = (t.x * scale, t.y * scale)
                    p.pts = [t.text]
                    p.radius = t.size * scale * 0.75     # 近似文字高度
                    p.a0 = t.rot_deg
                    n_text += 1

            page_rows.append({
                "page": pno, "segs": len(content.segs),
                "texts": len(content.texts), "images": content.images,
            })

    # —— 写 DXF ——
    doc = ezdxf.new(ver, setup=True)
    if ver != "R12":                    # R12 无这些头变量，写了只会告警
        doc.header["$INSUNITS"] = insunits
        doc.header["$LWDISPLAY"] = 1
    msp = doc.modelspace()
    # 图层与线型表
    seen_layers = {p.layer for p in prims} | {"P00_默认"}
    doc.layers.add("P00_默认", color=7)
    for name in sorted(seen_layers - {"P00_默认"}):
        # 线型必须挂到图层：DXF 实体线型默认 BYLAYER，
        # 图层全是 CONTINUOUS 时中心线/虚线一律变实线（已翻车）
        doc.layers.add(name, color=7, linetype=layers.layer_linetype(name))
    for dash, lt in layers.linetypes.items():
        try:
            pattern = _dash_to_pattern(dash, 0.0)
            elems = []
            for i, v in enumerate(pattern):
                if i % 2 == 0:
                    elems += [v]               # 落笔
                else:
                    elems += [-v]              # 抬笔
            doc.linetypes.add(lt, pattern=elems, description="来自 PDF dash")
        except Exception:
            log.debug("线型 %s 创建失败", lt, exc_info=True)

    true_colors: dict = {}
    counts = {"LINE": 0, "CIRCLE": 0, "ARC": 0, "POLYLINE": 0, "TEXT": 0}
    for prim in prims:
        if prim.kind == "TEXT":
            msp.add_text(
                str(prim.pts[0])[:255],
                dxfattribs={"layer": prim.layer, "height": max(0.1, prim.radius),
                            "rotation": prim.a0}).set_placement(prim.p1)
            counts["TEXT"] += 1
            continue
        _emit_primitive(prim, msp, true_colors, ver)
        counts[prim.kind] = counts.get(prim.kind, 0) + 1
    # 真彩色：第二遍按句柄上色（add_* 不直接收 true_color 的旧版兼容写法）
    # R12/R2000 无 420 组码 → 映射最近索引色，老软件可读、颜色不丢
    legacy = ver in _NO_TRUE_COLOR
    for e in msp:
        tc = true_colors.get(e.dxf.handle)
        if not tc:
            continue
        if legacy:
            e.dxf.color = _nearest_aci((tc >> 16) & 255, (tc >> 8) & 255, tc & 255)
        else:
            e.dxf.true_color = tc

    doc.saveas(out_path)
    return {
        "pages": len(page_rows),
        "entities": sum(counts.values()),
        "lines": counts["LINE"],
        "circles": counts["CIRCLE"],
        "arcs": counts["ARC"],
        "polylines": counts["POLYLINE"],
        "texts": counts["TEXT"],
        "layers": len(seen_layers),
        "dxf_version": ver,
        "detail": page_rows,
    }


# ============================================================
# DXF 版本转换：读入已有 DXF → 目标版本重写
# ============================================================

_ACI_CACHE: list | None = None


def _nearest_aci(r: int, g: int, b: int) -> int:
    """RGB → 最近 ACI 索引色（1-255）。近黑/近白归 7（前景色，随背景反色）。"""
    if max(r, g, b) < 48 or min(r, g, b) > 240:
        return 7
    global _ACI_CACHE
    if _ACI_CACHE is None:
        from ezdxf.colors import aci2rgb
        pal = []
        for aci in range(1, 256):
            try:
                cr, cg, cb = aci2rgb(aci)
                pal.append((aci, int(cr), int(cg), int(cb)))
            except Exception as e:
                log.debug("索引色 %s 解析失败（跳过该色）：%s", aci, e)
        _ACI_CACHE = pal
    best, bestd = 7, None
    for aci, cr, cg, cb in _ACI_CACHE:
        d = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
        if bestd is None or d < bestd:
            best, bestd = aci, d
            if d == 0:
                break
    return best


def _iter_spaces(doc):
    """遍历所有含实体的空间：布局（模型/图纸）+ 用户块（布局块由 layouts 覆盖，按名去重）。"""
    seen = set()
    for layout in doc.layouts:
        seen.add(layout.block_record.dxf.name)
        yield layout
    for block in doc.blocks:
        if block.name in seen:
            continue
        yield block


def _entity_attribs(e, extra: dict | None = None) -> dict:
    """搬运 layer/color/linetype 等常用属性到新实体的 dxfattribs。"""
    attrs: dict = {}
    if e.dxf.hasattr("layer"):
        attrs["layer"] = e.dxf.layer
    for k in ("color", "linetype"):
        if e.dxf.hasattr(k):
            attrs[k] = getattr(e.dxf, k)
    if extra:
        attrs.update(extra)
    return attrs


def _copy_true_color(src, dst):
    if src.dxf.hasattr("true_color"):
        dst.dxf.true_color = src.dxf.true_color


def _convert_entities_r12(doc) -> dict:
    """R12 目标：把 R13+ 才有的实体就地转成旧格式。返回 {类型: 转换数}。"""
    stats: dict = {}
    for space in _iter_spaces(doc):
        for e in list(space):                 # 快照：循环中会删除原实体
            t = e.dxftype()
            try:
                if t == "LWPOLYLINE":
                    raw = list(e.get_points("xyseb"))   # x,y,起宽,止宽,凸度
                    cw = e.dxf.const_width if e.dxf.hasattr("const_width") else 0.0
                    pl = space.add_polyline2d(
                        [(p[0], p[1], p[4]) for p in raw], format="xyb",
                        dxfattribs=_entity_attribs(e), close=e.closed)
                    for i, p in enumerate(raw):         # 线宽：顶点优先，退 const_width
                        sw = p[2] or cw
                        ew = p[3] or cw
                        if sw or ew:
                            pl.vertices[i].dxf.start_width = sw
                            pl.vertices[i].dxf.end_width = ew
                    _copy_true_color(e, pl)
                    space.delete_entity(e)
                    stats[t] = stats.get(t, 0) + 1
                elif t == "MTEXT":
                    lines = e.plain_text().replace("\x0b", "\n").split("\n")
                    h = e.dxf.char_height
                    rot = e.dxf.rotation if e.dxf.hasattr("rotation") else 0.0
                    ap = e.dxf.attachment_point if e.dxf.hasattr("attachment_point") else 1
                    factor = e.dxf.line_spacing_factor    # 未写盘时取 ezdxf 默认 1
                    row_h = h * 1.6 * factor              # 近似行距
                    n = len(lines)
                    x0, y0 = e.dxf.insert[0], e.dxf.insert[1]
                    row, col = divmod(ap - 1, 3)          # 0上/1中/2下 · 0左/1中/2右
                    rad = math.radians(rot)
                    made = 0
                    for i, ln in enumerate(lines):
                        if not ln:
                            continue
                        if row == 0:                     # 顶部：块顶在 insert
                            dy = -(i * row_h + h)
                        elif row == 2:                   # 底部：块底在 insert
                            dy = (n - 1 - i) * row_h
                        else:                            # 中部：块心在 insert
                            dy = (n * row_h) / 2 - i * row_h - h
                        # 局部偏移 (0, dy) 绕 insert 旋转 rot 后加到 insert
                        t2 = space.add_text(
                            ln, height=h, rotation=rot,
                            dxfattribs=_entity_attribs(e, {"halign": col}))
                        t2.set_placement((x0 - dy * math.sin(rad),
                                          y0 + dy * math.cos(rad)))
                        _copy_true_color(e, t2)
                        made += 1
                    space.delete_entity(e)
                    if made:
                        stats[t] = stats.get(t, 0) + 1
                elif t in ("SPLINE", "ELLIPSE"):
                    from ezdxf import bbox as _bbox
                    box = _bbox.extents([e], fast=True)
                    if not box.has_data:
                        continue
                    span = max(box.size.x, box.size.y, 1e-9)
                    pts = [(p[0], p[1]) for p in e.flattening(max(span * 1e-4, 1e-9))]
                    if len(pts) < 2:
                        continue
                    if t == "ELLIPSE":
                        s = abs(e.dxf.end_param - e.dxf.start_param) % (2 * math.pi)
                        closed = s < 1e-6 or abs(s - 2 * math.pi) < 1e-6
                        if closed and math.dist(pts[0], pts[-1]) < 1e-9:
                            pts = pts[:-1]
                    else:
                        closed = bool(e.closed)
                    pl = space.add_polyline2d(
                        pts, format="xy", dxfattribs=_entity_attribs(e),
                        close=closed)
                    _copy_true_color(e, pl)
                    space.delete_entity(e)
                    stats[t] = stats.get(t, 0) + 1
            except Exception:
                log.debug("%s 转换失败", t, exc_info=True)
    return stats


def _map_true_colors_aci(doc) -> int:
    """真彩色（420）→ 最近索引色；R12/R2000 老软件不认 420 组码。返回处理数。"""
    n = 0
    for space in _iter_spaces(doc):
        for e in space:
            if not e.dxf.hasattr("true_color"):
                continue
            tc = e.dxf.true_color
            if isinstance(tc, int):
                r, g, b = (tc >> 16) & 255, (tc >> 8) & 255, tc & 255
            else:
                r, g, b = tc[0], tc[1], tc[2]
            e.dxf.color = _nearest_aci(r, g, b)
            e.dxf.discard("true_color")
            n += 1
    for lay in doc.layers:
        if not lay.dxf.hasattr("true_color"):
            continue
        tc = lay.dxf.true_color
        if isinstance(tc, int):
            r, g, b = (tc >> 16) & 255, (tc >> 8) & 255, tc & 255
        else:
            r, g, b = tc[0], tc[1], tc[2]
        lay.dxf.color = _nearest_aci(r, g, b)
        lay.dxf.discard("true_color")
        n += 1
    return n


# ---- DWG 输入支持（DWG 是 AutoCAD 专有二进制格式，ezdxf 读不了）----
# 走可选外部转换器：优先 ODA File Converter（ezdxf 自带 odafc 封装，装完
# 自动识别），退回 LibreDWG 的 dwg2dxf（PATH 里有就用）。都没有时降级为
# 中文可执行提示，不拖垮 DXF 主路径。

_DWG_HINT = (
    "DWG 是 AutoCAD 专有格式，需要先转成 DXF 才能重写版本："
    "安装免费的 ODA File Converter（opendesign.com 官网下载，装完自动识别），"
    "或把 LibreDWG 的 dwg2dxf 加入 PATH 后重试；也可以先在 CAD 里另存为 DXF 再降级")


def is_dwg_file(path) -> bool:
    """DWG 判定：文件头签名 AC10xx（二进制格式，偏移 0 即版本签名），扩展名兜底。"""
    try:
        with open(path, "rb") as f:
            head = f.read(6)
        if head:
            return head.startswith(b"AC10")
    except OSError:
        return False
    return str(path).lower().endswith(".dwg")


def dwg_converter() -> str | None:
    """可用的 DWG→DXF 转换器："odafc" / "libredwg" / None（都没有＝降级提示）。"""
    if not ezdxf_available():
        return None
    try:
        from ezdxf.addons import odafc
        if odafc.is_installed():
            return "odafc"
    except Exception as e:
        log.debug("ODA 转换器探测失败（不启用 odafc）：%s", e)
    import shutil
    return "libredwg" if shutil.which("dwg2dxf") else None


def _read_dwg(path):
    """DWG → ezdxf 文档（外部转换器）；没有转换器抛 503 中文可执行提示。"""
    conv = dwg_converter()
    if conv is None:
        raise Pdf2CadError(_DWG_HINT, 503)
    try:
        if conv == "odafc":
            from ezdxf.addons import odafc
            return odafc.readfile(path)
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "conv.dxf")
            r = subprocess.run(["dwg2dxf", "-o", out, path],
                               capture_output=True, text=True, timeout=600,
                               creationflags=0x08000000 if os.name == "nt" else 0)
            if r.returncode != 0 or not os.path.isfile(out):
                raise Pdf2CadError(
                    f"DWG 转换失败：{(r.stderr or r.stdout or '').strip()[:200]}", 422)
            import ezdxf
            return ezdxf.readfile(out)
    except Pdf2CadError:
        raise
    except Exception as e:
        raise Pdf2CadError(f"DWG 读取失败：{e}", 422) from e


def _read_drawing(path):
    """读入 DXF 或 DWG → ezdxf 文档（按文件头自动分流）。"""
    import ezdxf
    if is_dwg_file(path):
        return _read_dwg(path)
    try:
        return ezdxf.readfile(path)
    except Exception as e:
        raise Pdf2CadError(f"不是有效的 DXF/DWG 文件：{e}", 422) from e


def downgrade_dxf(path: str, out_path: str,
                  dxf_version: str = DEFAULT_DXF_VERSION) -> dict:
    """读入已有 DXF/DWG → 按目标版本重写（必要时转换实体），回读校验后落盘。
    返回 {source_format, source_version, target_version, entities, converted, dropped}；
    converted/dropped 按实体类型计数，dropped 为目标版本写盘时被移除的实体。"""
    ver = normalize_dxf_version(dxf_version)
    if not ezdxf_available():
        raise Pdf2CadError(
            "DXF 写出组件未安装：请到设置或依赖页执行 pip install ezdxf", 503)
    if not os.path.isfile(path):
        raise Pdf2CadError("文件不存在", 404)
    import ezdxf
    from collections import Counter
    src_format = "dwg" if is_dwg_file(path) else "dxf"
    doc = _read_drawing(path)
    try:
        src_rel = doc.acad_release
    except Exception:
        src_rel = doc.dxfversion

    converted = _convert_entities_r12(doc) if ver == "R12" else {}
    if ver in _NO_TRUE_COLOR:
        _map_true_colors_aci(doc)

    before: Counter = Counter()
    for space in _iter_spaces(doc):
        for e in space:
            before[e.dxftype()] += 1

    try:
        doc.dxfversion = ver
        doc.saveas(out_path)
    except Exception as e:
        raise Pdf2CadError(f"写出失败：{e}", 500) from e
    try:
        chk = ezdxf.readfile(out_path)      # 回读校验 + 丢弃统计
    except Exception as e:
        raise Pdf2CadError(f"写出的文件校验失败：{e}", 500) from e
    after: Counter = Counter()
    for space in _iter_spaces(chk):
        for e in space:
            after[e.dxftype()] += 1
    dropped = {t: before[t] - after[t] for t in before if after[t] < before[t]}
    log.info("DXF 版本转换 %s(%s)→%s：实体 %d，转换 %s，移除 %s",
             src_rel, src_format, ver, sum(after.values()), converted or "无",
             dropped or "无")
    return {
        "source_format": src_format,
        "source_version": src_rel,
        "target_version": ver,
        "entities": sum(after.values()),
        "converted": {k: v for k, v in converted.items() if v},
        "dropped": dropped,
    }


def render_preview(path: str, page: int = 1, zoom: float = 1.5) -> str:
    """首页 PNG（base64）供前端预览。"""
    import base64
    import fitz
    with fitz.open(path) as doc:
        page = doc[max(0, min(page - 1, doc.page_count - 1))]
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        return base64.b64encode(pix.tobytes("png")).decode("ascii")
