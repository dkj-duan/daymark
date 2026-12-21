"""截图标注的几何模型（纯函数，不依赖 Tk/PIL）。

SnipTool 遮罩（ocr_tools._snip_overlay）是 Tk 交互闭环、没法单测，所以几何
判定与文字收尾策略全部收在这里（tests/test_snip_annot.py 固定输入锁输出），
遮罩只做事件接线与画布绘制。

坐标都是画布坐标：全屏物理像素，原点 = 虚拟屏左上（见 ocr_tools._virtual_origin）。
"""
from __future__ import annotations

TEXT_FONT_PX = 16          # 默认文字字号（与 ocr_tools._render_annotations 同源）
TEXT_LINE_PX = 22          # 默认行高（bold 16 的实际行高）
MOSAIC_BRUSH = 28          # 马赛克画笔直径（像素）

# 箭头几何：画布与成图导出共用（旧实现 Tk 用 arrowshape、导出另用 atan2 三角）。
# 观感对齐主流截图工具：杆身略粗、三角头「长而尖」；渲染时超采样抗锯齿
# （Tk 画布本身不做 AA，直接画矢量斜线全是硬台阶）。
ARROW_STROKE = 4           # 箭头杆宽（比矩形/椭圆略粗，主流截图工具同款）
ARROW_HEAD_LEN = 22        # 满长时的三角头长度
ARROW_HEAD_RATIO = 0.32    # 三角半宽 / 头长（头长 > 头宽，比旧版更尖）

NUMBER_RADIUS = 11         # 序号圆半径
MEASURE_TICK = 7.0         # 测距两端刻线半长
MEASURE_LABEL_GAP = 14.0   # 「N px」文字离线的距离


def measure_layout(x0, y0, x1, y1,
                   tick: float = MEASURE_TICK,
                   label_gap: float = MEASURE_LABEL_GAP) -> dict | None:
    """测距线布局：像素长度、两端刻线、文字锚点（始终在线条上方）。

    法线统一朝上（ny<=0），否则从右往左量时文字会倒过来。
    """
    import math
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length < 1e-6:
        return None
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    if ny > 0:
        nx, ny = -nx, -ny
    return {
        "length": length,
        "normal": (nx, ny),
        "ticks": [
            ((x0 - nx * tick, y0 - ny * tick), (x0 + nx * tick, y0 + ny * tick)),
            ((x1 - nx * tick, y1 - ny * tick), (x1 + nx * tick, y1 + ny * tick)),
        ],
        "text": ((x0 + x1) / 2.0 + nx * label_gap,
                 (y0 + y1) / 2.0 + ny * label_gap),
    }


def measure_bbox(x0, y0, x1, y1) -> tuple | None:
    """测距标注的包围盒（含刻线与文字，文字宽度按 12px 字号估）。"""
    lay = measure_layout(x0, y0, x1, y1)
    if lay is None:
        return None
    xs, ys = [x0, x1], [y0, y1]
    for (ax, ay), (bx, by) in lay["ticks"]:
        xs += [ax, bx]
        ys += [ay, by]
    tx, ty = lay["text"]
    label = f"{int(round(lay['length']))} px"
    tw = len(label) * 7
    xs += [tx - tw / 2.0, tx + tw / 2.0]
    ys += [ty - 16, ty]
    return (min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2)


def arrow_polygon(x0, y0, x1, y1, stroke=ARROW_STROKE) -> list[tuple[float, float]]:
    """箭头轮廓（7 点、闭合多边形，从尾到头依次是：尾右/肩右/三角右/尖/三角左/肩左/尾左）。

    方向严格保留绘制方向（不做 bbox 归一）——归一会让「从右下往左上拖」
    变成朝右下；长度 < 1px 返回空。
    """
    import math
    dx, dy = x1 - x0, y1 - y0
    length = math.hypot(dx, dy)
    if length < 1.0:
        return []
    ux, uy = dx / length, dy / length
    nx, ny = -uy, ux
    half = stroke / 2.0
    # 头随线宽等比放大：粗箭头配小头会像根棍子
    head_scale = max(0.5, stroke / float(ARROW_STROKE))
    head_len = min(ARROW_HEAD_LEN * head_scale, max(6.0, length * 0.6))
    head_half = max(half * 1.8, head_len * ARROW_HEAD_RATIO)
    bx, by = x1 - ux * head_len, y1 - uy * head_len
    return [
        (x0 + nx * half, y0 + ny * half),
        (bx + nx * half, by + ny * half),
        (bx + nx * head_half, by + ny * head_half),
        (x1, y1),
        (bx - nx * head_half, by - ny * head_half),
        (bx - nx * half, by - ny * half),
        (x0 - nx * half, y0 - ny * half),
    ]


def text_line_px(size=None) -> int:
    """按字号换算行高；默认字号保持旧的 22px 行为。"""
    s = int(size or TEXT_FONT_PX)
    return max(1, int(round(TEXT_LINE_PX * s / TEXT_FONT_PX)))


def text_width(text: str, size=None) -> int:
    """文字标注估宽：支持多行（取最长行），CJK 按整字号、ASCII 按 0.6 字号。"""
    s = float(size or TEXT_FONT_PX)
    lines = str(text or "").split("\n")
    best = 0.0
    for line in lines:
        w = 0.0
        for ch in line:
            w += s if ord(ch) > 0x2E80 else s * 0.6
        if w > best:
            best = w
    return int(best) + 4


def annot_bbox(a) -> tuple | None:
    """标注包围盒 (x0, y0, x1, y1)（坐标已归一）；空标注返回 None。"""
    t = a.get("type")
    if t == "pen":
        pts = a.get("pts") or []
        if not pts:
            return None
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))
    if t in ("rect", "ellipse", "spotlight"):
        return (min(a["x0"], a["x1"]), min(a["y0"], a["y1"]),
                max(a["x0"], a["x1"]), max(a["y0"], a["y1"]))
    if t == "text":
        x, y = a["x"], a["y"]
        size = a.get("size") or TEXT_FONT_PX
        raw_text = str(a.get("text", "") or "")
        line_cnt = max(1, raw_text.count("\n") + 1)
        return (x, y, x + text_width(raw_text, size),
                y + text_line_px(size) * line_cnt)
    if t == "mosaic":
        pts = a.get("pts") or []
        if not pts:
            return None
        r = (a.get("size") or MOSAIC_BRUSH) / 2.0
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r)
    if t == "arrow":
        pts = arrow_polygon(a["x0"], a["y0"], a["x1"], a["y1"],
                            stroke=a.get("width") or ARROW_STROKE)
        if not pts:
            return None
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs), min(ys), max(xs), max(ys))
    if t == "measure":
        return measure_bbox(a["x0"], a["y0"], a["x1"], a["y1"])
    if t == "number":
        x, y = a["x"], a["y"]
        return (x - NUMBER_RADIUS, y - NUMBER_RADIUS,
                x + NUMBER_RADIUS, y + NUMBER_RADIUS)
    return None


def shape_layer_bounds(shapes, size, ox, oy):
    """求标注联合区域并裁到图片，给粗线及文字留安全边距。"""
    import math
    boxes = [(annot_bbox(shape), max(32, int(shape.get('width') or 0) + 4))
             for shape in shapes]
    boxes = [(box, pad) for box, pad in boxes if box is not None]
    if not boxes:
        return None
    x0 = max(0, math.floor(min(box[0] - pad for box, pad in boxes) - ox))
    y0 = max(0, math.floor(min(box[1] - pad for box, pad in boxes) - oy))
    x1 = min(size[0], math.ceil(max(box[2] + pad for box, pad in boxes) - ox))
    y1 = min(size[1], math.ceil(max(box[3] + pad for box, pad in boxes) - oy))
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else None


def _seg_dist(x0, y0, x1, y1, x, y) -> float:
    """点到线段的距离。"""
    import math
    dx, dy = x1 - x0, y1 - y0
    if dx == 0 and dy == 0:
        return math.hypot(x - x0, y - y0)
    t = ((x - x0) * dx + (y - y0) * dy) / (dx * dx + dy * dy)
    t = max(0.0, min(1.0, t))
    return math.hypot(x - (x0 + t * dx), y - (y0 + t * dy))


def _annot_hit_one(a, x, y, pad) -> bool:
    t = a.get("type")
    if t in ("mosaic", "redact"):
        # 打码是破坏性操作：不参与选中/拖动（否则误拖会把已抹掉的内容又露出来）。
        # 撤销仍然按标注栈回退，不受影响。
        return False
    if t == "pen":
        pts = a.get("pts") or []
        r = pad + 2
        if not pts:
            return False
        # 笔迹落笔后不变；移动时清除缓存，避免每次鼠标悬停都遍历整条路径。
        bounds = a.get("_hit_bbox")
        if bounds is None:
            bounds = annot_bbox(a)
            a["_hit_bbox"] = bounds
        if not (bounds[0] - r <= x <= bounds[2] + r and
                bounds[1] - r <= y <= bounds[3] + r):
            return False
        for i in range(len(pts) - 1):
            if _seg_dist(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], x, y) <= r:
                return True
        return len(pts) == 1 and abs(pts[0][0] - x) <= r and abs(pts[0][1] - y) <= r
    bb = annot_bbox(a)
    if bb is None:
        return False
    x0, y0, x1, y1 = bb
    if t == "text":
        return x0 - pad <= x <= x1 + pad and y0 - pad <= y <= y1 + pad
    if t == "arrow":
        return _seg_dist(a["x0"], a["y0"], a["x1"], a["y1"], x, y) <= pad + 2
    if t == "measure":
        return _seg_dist(a["x0"], a["y0"], a["x1"], a["y1"], x, y) <= pad + 3
    if t == "number":
        dx, dy = x - a["x"], y - a["y"]
        r = NUMBER_RADIUS + pad
        return dx * dx + dy * dy <= r * r
    # rect / ellipse / spotlight：只认边框（内部点不算命中）——否则一个大框会把
    # 圈住的整片区域都挡住，里面既画不了新标注、也点不到被压在下面的那个
    # （微信同款手感）。聚光灯的「边」就是压暗和亮区的分界，点边缘即可选中。
    return (x0 - pad <= x <= x1 + pad and y0 - pad <= y <= y1 + pad
            and not (x0 + pad <= x <= x1 - pad and y0 + pad <= y <= y1 - pad))


def annot_hit(annots, x, y, pad: int = 4) -> int:
    """命中检测：返回最上层（后画的优先）标注下标；没中返回 -1。"""
    for i in range(len(annots) - 1, -1, -1):
        if _annot_hit_one(annots[i], x, y, pad):
            return i
    return -1


def shift_annot(a, dx, dy) -> None:
    """标注整体相对位移（选区拖动时整批平移用）。"""
    if not dx and not dy:
        return
    if a.get("type") in ("pen", "mosaic"):
        # 马赛克的画布贴图由 ocr_tools 单独 move；这里只改路径点。
        # origin/origin_pt 保持创建时的基准，sync_annot_canvas 用它算绝对位移。
        a["pts"] = [(px + dx, py + dy) for px, py in (a.get("pts") or [])]
        a.pop("_hit_bbox", None)
    elif a.get("type") in ("text", "number"):
        a["x"] += dx
        a["y"] += dy
    else:
        a["x0"] += dx
        a["x1"] += dx
        a["y0"] += dy
        a["y1"] += dy


def annot_snapshot(a) -> dict:
    """按下那一刻的几何快照，作 annot_move_to 的 base。"""
    t = a.get("type")
    if t in ("pen", "mosaic"):
        return {"type": t, "pts": [tuple(p) for p in (a.get("pts") or [])]}
    if t == "text" or t == "number":
        return {"type": t, "x": a["x"], "y": a["y"]}
    return {"type": t, "x0": a["x0"], "y0": a["y0"], "x1": a["x1"], "y1": a["y1"]}


def annot_move_to(a, base, dx, dy) -> None:
    """把标注移动到 base + (dx, dy) 的绝对位置。

    base 是按下那一刻的快照，每次事件都从同一个基准算（同 _drag_target 的
    教训）：把增量累计到当前位置会越拖越快、甩开鼠标。"""
    if base.get("type") in ("pen", "mosaic"):
        a["pts"] = [tuple(p) for p in (base.get("pts") or [])]
        a.pop("_hit_bbox", None)
    elif base.get("type") in ("text", "number"):
        a["x"], a["y"] = base["x"], base["y"]
    else:
        a["x0"], a["y0"] = base["x0"], base["y0"]
        a["x1"], a["y1"] = base["x1"], base["y1"]
    shift_annot(a, dx, dy)


def text_commit_action(text, is_edit: bool) -> str:
    """文字输入框收尾动作：create / update / delete / noop。

    「输入文字点击后消失」的修复点：失焦也走这里落盘，文字只在显式 Esc 时
    丢弃；双击再编辑（is_edit）时清空 = 删掉这条标注（微信同款）。"""
    text = str(text or "").strip()
    if not text:
        return "delete" if is_edit else "noop"
    return "update" if is_edit else "create"
