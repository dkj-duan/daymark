"""截图标注几何模型：命中检测 / 包围盒 / 位移 / 文字收尾策略。

固定输入 → 输出的纯函数测试；遮罩交互接线在 ocr_tools（Tk 闭环，无头测不了），
那里只留源码契约（tests/test_ocr_tools.py::SnipTextCommitContractTest）。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools.snip_annot import (
    TEXT_LINE_PX, annot_bbox, annot_hit, annot_move_to, annot_snapshot,
    shift_annot, text_commit_action, text_line_px, text_width)


def _rect(x0=10, y0=10, x1=100, y1=80):
    return {"type": "rect", "x0": x0, "y0": y0, "x1": x1, "y1": y1}


class AnnotBboxTest(unittest.TestCase):
    def test_rect_coords_normalized(self):
        bb = annot_bbox(_rect(x0=100, y0=80, x1=10, y1=10))
        self.assertEqual(bb, (10, 10, 100, 80))

    def test_pen_extents(self):
        a = {"type": "pen", "pts": [(5, 30), (50, 3), (20, 60)]}
        self.assertEqual(annot_bbox(a), (5, 3, 50, 60))

    def test_pen_empty_is_none(self):
        self.assertIsNone(annot_bbox({"type": "pen", "pts": []}))

    def test_text_box_scales_with_content(self):
        a = {"type": "text", "x": 100, "y": 50, "text": "你好"}
        bb = annot_bbox(a)
        self.assertEqual(bb[0], 100)
        self.assertEqual(bb[3] - bb[1], TEXT_LINE_PX)
        wide = annot_bbox({"type": "text", "x": 100, "y": 50,
                           "text": "你好世界你好世界"})
        self.assertGreater(wide[2], bb[2])

    def test_text_width_cjk_wider_than_ascii(self):
        self.assertGreater(text_width("中文"), text_width("ab"))

    def test_text_size_scales_box(self):
        small = annot_bbox({"type": "text", "x": 0, "y": 0,
                            "text": "你好", "size": 14})
        large = annot_bbox({"type": "text", "x": 0, "y": 0,
                            "text": "你好", "size": 26})
        self.assertGreater(large[3] - large[1], small[3] - small[1])
        self.assertGreater(large[2] - large[0], small[2] - small[0])
        self.assertGreater(text_line_px(26), text_line_px(14))


class AnnotHitTest(unittest.TestCase):
    def test_empty_miss(self):
        self.assertEqual(annot_hit([], 0, 0), -1)

    def test_rect_border_only(self):
        # 大框内部不算命中：否则圈住的区域画不了新标注、也点不到底下那个
        a = [_rect()]
        self.assertEqual(annot_hit(a, 10, 45), 0)      # 左边线上
        self.assertEqual(annot_hit(a, 55, 80), 0)      # 下边线上
        self.assertEqual(annot_hit(a, 55, 45), -1)     # 内部空白
        self.assertEqual(annot_hit(a, 300, 300), -1)

    def test_thin_rect_counts_as_filled(self):
        # 厚度 ≤ 2×pad 没有"内部"，整体都算命中区
        a = [_rect(x0=10, y0=10, x1=16, y1=16)]
        self.assertEqual(annot_hit(a, 13, 13), 0)

    def test_topmost_wins(self):
        a = [_rect(0, 0, 50, 50), {"type": "text", "x": 0, "y": 0, "text": "abc"}]
        self.assertEqual(annot_hit(a, 10, 10), 1)      # 后画的文字在上层

    def test_text_filled_box(self):
        a = [{"type": "text", "x": 0, "y": 0, "text": "hello"}]
        self.assertEqual(annot_hit(a, 20, 10), 0)
        self.assertEqual(annot_hit(a, 500, 10), -1)

    def test_arrow_hits_near_line_only(self):
        a = [{"type": "arrow", "x0": 0, "y0": 0, "x1": 100, "y1": 0}]
        self.assertEqual(annot_hit(a, 50, 3), 0)       # 贴线
        self.assertEqual(annot_hit(a, 50, 40), -1)     # 线上方远处

    def test_pen_hits_between_sparse_points(self):
        # 快速拖动画笔时点很稀，命中要按线段算而不是逐点
        a = [{"type": "pen", "pts": [(0, 0), (100, 0)]}]
        self.assertEqual(annot_hit(a, 50, 3), 0)
        self.assertEqual(annot_hit(a, 50, 30), -1)

    def test_mosaic_brush_path(self):
        a = [{"type": "mosaic", "pts": [(10, 10), (60, 60)], "size": 20}]
        self.assertEqual(annot_hit(a, 35, 35), 0)     # 笔刷轨迹上
        self.assertEqual(annot_hit(a, 35, 80), -1)    # 远离轨迹
        bb = annot_bbox(a[0])
        self.assertEqual(bb, (0, 0, 70, 70))          # 路径外扩笔刷半径


class AnnotMoveTest(unittest.TestCase):
    def test_shift_moves_each_type(self):
        pen = {"type": "pen", "pts": [(0, 0), (10, 10)]}
        txt = {"type": "text", "x": 5, "y": 5, "text": "t"}
        box = _rect()
        for a in (pen, txt, box):
            shift_annot(a, 7, -3)
        self.assertEqual(pen["pts"], [(7, -3), (17, 7)])
        self.assertEqual((txt["x"], txt["y"]), (12, 2))
        self.assertEqual((box["x0"], box["y0"], box["x1"], box["y1"]),
                         (17, 7, 107, 77))

    def test_move_to_is_absolute_from_base(self):
        # 同一基准 + 不同位移：来回拖不能累计漂移（拖动甩开鼠标的教训）
        a = _rect()
        base = annot_snapshot(a)
        annot_move_to(a, base, 5, 5)
        annot_move_to(a, base, 5, 5)
        self.assertEqual((a["x0"], a["y0"]), (15, 15))
        annot_move_to(a, base, -100, 20)
        self.assertEqual((a["x0"], a["y0"]), (-90, 30))
        self.assertEqual((a["x1"], a["y1"]), (0, 100))

    def test_snapshot_copies_pen_pts(self):
        a = {"type": "pen", "pts": [(1, 1)]}
        base = annot_snapshot(a)
        a["pts"][0] = (9, 9)
        self.assertEqual(base["pts"], [(1, 1)])

    def test_mosaic_path_shift_and_snapshot(self):
        a = {"type": "mosaic", "pts": [(0, 0), (10, 10)], "size": 20,
             "origin": (0, 0), "origin_pt": (0, 0)}
        base = annot_snapshot(a)
        shift_annot(a, 5, -3)
        self.assertEqual(a["pts"], [(5, -3), (15, 7)])
        # origin/origin_pt 是画笔贴图的创建基准，不参与单次位移
        self.assertEqual(a["origin"], (0, 0))
        annot_move_to(a, base, 0, 0)
        self.assertEqual(a["pts"], [(0, 0), (10, 10)])


class TextCommitActionTest(unittest.TestCase):
    """「文字点击后消失」的修复语义：失焦=提交，只有 Esc 才丢。"""

    def test_new_text(self):
        self.assertEqual(text_commit_action("你好", is_edit=False), "create")
        self.assertEqual(text_commit_action("  ", is_edit=False), "noop")
        self.assertEqual(text_commit_action("", is_edit=False), "noop")

    def test_edit_text(self):
        self.assertEqual(text_commit_action("改", is_edit=True), "update")
        # 双击再编辑时清空 = 删掉这条标注（微信同款）
        self.assertEqual(text_commit_action("", is_edit=True), "delete")
        self.assertEqual(text_commit_action("   ", is_edit=True), "delete")


if __name__ == "__main__":
    unittest.main()
