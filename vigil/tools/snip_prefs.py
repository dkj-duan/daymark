"""截图交互偏好与几何约束辅助（纯函数，无 Tk 依赖，便于单测）。

收口：
- 记住上次使用的标注颜色 / 线宽 / 字号（写盘失败静默回退默认，绝不阻断截图）；
- Shift 正方/正圆/45°对齐约束（rect / ellipse / highlight / redact / arrow / measure）；
- 方向键 1px / 10px 选区微调（严格钳制在虚拟桌面内）；
- 钉图透明度档位与步进（0.25 ~ 1.0）。
"""
from __future__ import annotations

import json
import logging
import math
import os
import tempfile

log = logging.getLogger("vigil.ocr")

PIN_ALPHA_MIN = 0.25
PIN_ALPHA_MAX = 1.0
PIN_ALPHA_STEP = 0.08
PIN_ALPHA_PRESETS = (1.0, 0.85, 0.70, 0.50, 0.35)


def _default_prefs_path() -> str:
    env = os.environ.get("VIGIL_DATA_DIR")
    if env:
        return os.path.join(env, "snip_prefs.json")
    return os.path.join(tempfile.gettempdir(), "vigil-snip-prefs.json")


def load_prefs(path: str | None = None) -> dict:
    """读取上次截图标注偏好；缺失或损坏返回空字典。"""
    target = path or _default_prefs_path()
    try:
        with open(target, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_prefs(colors: dict, strokes: dict, text_size: int,
               path: str | None = None) -> bool:
    """原子保存标注偏好；失败仅记 debug 日志。"""
    target = path or _default_prefs_path()
    try:
        parent = os.path.dirname(os.path.abspath(target))
        if parent:
            os.makedirs(parent, exist_ok=True)
        payload = {
            "colors": {str(k): str(v) for k, v in (colors or {}).items()
                       if isinstance(v, str) and v.startswith("#") and len(v) == 7},
            "strokes": {str(k): int(v) for k, v in (strokes or {}).items()
                        if isinstance(v, (int, float)) and 1 <= int(v) <= 80},
            "text_size": max(10, min(72, int(text_size or 16))),
        }
        tmp = f"{target}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, target)
        return True
    except Exception:
        log.debug("保存截图偏好失败：%s", target, exc_info=True)
        return False


def constrain_shape_point(tool: str, x0: int, y0: int, x: int, y: int,
                          shift: bool = False) -> tuple[int, int]:
    """Shift 按住时约束形状终点：
    - rect / ellipse / highlight / redact → 正方形 / 正圆；
    - arrow / measure → 水平 / 垂直 / 45° 对齐。"""
    if not shift:
        return x, y
    dx, dy = x - x0, y - y0
    if tool in ("rect", "ellipse", "highlight", "redact"):
        side = max(abs(dx), abs(dy))
        sx = 1 if dx >= 0 else -1
        sy = 1 if dy >= 0 else -1
        return x0 + sx * side, y0 + sy * side
    if tool in ("arrow", "measure"):
        length = math.hypot(dx, dy)
        if length < 1e-6:
            return x, y
        angle = math.atan2(dy, dx)
        snapped = round(angle / (math.pi / 4.0)) * (math.pi / 4.0)
        return int(round(x0 + math.cos(snapped) * length)), int(round(y0 + math.sin(snapped) * length))
    return x, y


def nudge_selection(sel: dict | None, dx: int, dy: int,
                    vw: int, vh: int) -> tuple[dict, int, int] | None:
    """按 (dx, dy) 微调选区并钳制在虚拟桌面内，返回 (新选区, 实际dx, 实际dy)。"""
    if not sel or (not dx and not dy):
        return None
    nx = max(0, min(int(sel["x"]) + int(dx), max(0, int(vw) - int(sel["w"]))))
    ny = max(0, min(int(sel["y"]) + int(dy), max(0, int(vh) - int(sel["h"]))))
    rdx, rdy = nx - int(sel["x"]), ny - int(sel["y"])
    if rdx == 0 and rdy == 0:
        return None
    return {**sel, "x": nx, "y": ny}, rdx, rdy


def step_pin_alpha(current: float, steps: int) -> float:
    """按滚轮步数调节钉图透明度（钳制 0.25 ~ 1.0）。"""
    nxt = float(current) + float(steps) * PIN_ALPHA_STEP
    return round(max(PIN_ALPHA_MIN, min(PIN_ALPHA_MAX, nxt)), 2)


def pin_cursor_zoom_box(box: tuple[int, int, int, int],
                        new_size: tuple[int, int],
                        anchor: tuple[int, int, float, float],
                        vrect: tuple[int, int, int, int],
                        keep_px: int = 24) -> tuple[int, int, int, int]:
    """光标锚定缩放：保持鼠标所指的图片相对点纹丝不动，并钳制在虚拟桌面内。

    box   = (x, y, w, h) 当前矩形（多屏虚拟桌面坐标）
    anchor = (mx, my, rx, ry) 鼠标屏幕坐标 + 鼠标在原图内的相对比例 (0..1)
    vrect = (vx, vy, vw, vh) 虚拟桌面矩形（支持负坐标副屏）
    """
    nw, nh = max(1, int(new_size[0])), max(1, int(new_size[1]))
    mx, my, rx, ry = anchor
    vx, vy, vw, vh = vrect
    nx = int(round(mx - rx * nw))
    ny = int(round(my - ry * nh))
    # 至少保留 keep_px 可见在虚拟桌面内，绝不把副屏钉图拽回主屏
    nx = max(vx + keep_px - nw, min(nx, vx + vw - keep_px))
    ny = max(vy + keep_px - nh, min(ny, vy + vh - keep_px))
    return (nx, ny, nw, nh)
