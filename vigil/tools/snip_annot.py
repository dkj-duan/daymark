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


def text_line_px(size=None) -> int:
    """按字号换算行高；默认字号保持旧的 22px 行为。"""
    s = int(size or TEXT_FONT_PX)
    return max(1, int(round(TEXT_LINE_PX * s / TEXT_FONT_PX)))


def text_width(text: str, size=None) -> int:
    """文字标注估宽：CJK 按整字号、ASCII 按 0.6 字号（命中用，误差靠 pad 吸收）。"""
    s = float(size or TEXT_FONT_PX)
    w = 0.0
    for ch in str(text or ""):
        w += s if ord(ch) > 0x2E80 else s * 0.6
    return int(w) + 4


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
    if t == "text":
        x, y = a["x"], a["y"]
        size = a.get("size") or TEXT_FONT_PX
        return (x, y, x + text_width(a.get("text", ""), size),
                y + text_line_px(size))
    if t == "mosaic":
        pts = a.get("pts") or []
        if not pts:
            return None
        r = (a.get("size") or MOSAIC_BRUSH) / 2.0
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        return (min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r)
    if t in ("rect", "ellipse", "arrow"):
        return (min(a["x0"], a["x1"]), min(a["y0"], a["y1"]),
                max(a["x0"], a["x1"]), max(a["y0"], a["y1"]))
    return None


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
    if t in ("pen", "mosaic"):
        pts = a.get("pts") or []
        r = pad + (a.get("size") or MOSAIC_BRUSH) / 2.0 if t == "mosaic" else pad + 2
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
    # rect / ellipse：只认边框（内部点不算命中）——否则一个大框会把圈住的整片
    # 区域都挡住，里面既画不了新标注、也点不到被压在下面的那个（微信同款手感）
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
    elif a.get("type") == "text":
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
    if t == "text":
        return {"type": "text", "x": a["x"], "y": a["y"]}
    return {"type": t, "x0": a["x0"], "y0": a["y0"], "x1": a["x1"], "y1": a["y1"]}


def annot_move_to(a, base, dx, dy) -> None:
    """把标注移动到 base + (dx, dy) 的绝对位置。

    base 是按下那一刻的快照，每次事件都从同一个基准算（同 _drag_target 的
    教训）：把增量累计到当前位置会越拖越快、甩开鼠标。"""
    if base.get("type") in ("pen", "mosaic"):
        a["pts"] = [tuple(p) for p in (base.get("pts") or [])]
    elif base.get("type") == "text":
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
