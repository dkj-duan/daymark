"""截图标注几何模型：命中检测 / 包围盒 / 位移 / 文字收尾策略。

固定输入 → 输出的纯函数测试；遮罩交互接线在 ocr_tools（Tk 闭环，无头测不了），
那里只留源码契约（tests/test_ocr_tools.py::SnipTextCommitContractTest）。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.tools.snip_annot import (
    ARROW_STROKE, NUMBER_RADIUS, TEXT_LINE_PX, annot_bbox, annot_hit,
    annot_move_to, annot_snapshot, arrow_polygon, measure_layout, shift_annot,
    text_commit_action, text_line_px, text_width, shape_layer_bounds)


def _rect(x0=10, y0=10, x1=100, y1=80):
    return {"type": "rect", "x0": x0, "y0": y0, "x1": x1, "y1": y1}


class AnnotBboxTest(unittest.TestCase):
    def test_shape_layer_bounds_are_local_and_clipped(self):
        shapes = [{'type': 'pen', 'pts': [(110, 110), (120, 120)], 'width': 3}]
        self.assertEqual(shape_layer_bounds(shapes, (4000, 3000), 100, 100), (0, 0, 52, 52))
        self.assertIsNone(shape_layer_bounds(shapes, (50, 50), 1000, 1000))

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

    def test_pen_hit_bounds_follow_shift_and_absolute_move(self):
        a = {"type": "pen", "pts": [(0, 0), (100, 0)]}
        self.assertEqual(annot_hit([a], 50, 0), 0)
        shift_annot(a, 1000, 30)
        self.assertEqual(annot_hit([a], 50, 0), -1)
        self.assertEqual(annot_hit([a], 1050, 30), 0)
        base = annot_snapshot(a)
        annot_move_to(a, base, -500, 20)
        self.assertEqual(annot_hit([a], 550, 50), 0)
        self.assertEqual(annot_hit([a], 1050, 30), -1)

    def test_pen_far_hit_skips_segment_distance(self):
        from unittest import mock
        with mock.patch('vigil.tools.snip_annot._seg_dist') as distance:
            self.assertEqual(annot_hit([{"type": "pen", "pts": [(0, 0), (100, 0)]}], 500, 500), -1)
        distance.assert_not_called()

    def test_mosaic_is_not_selectable(self):
        # 打码是破坏性操作：轨迹上也不能被点中/拖动（撤销仍可用）
        a = [{"type": "mosaic", "pts": [(10, 10), (60, 60)], "size": 20}]
        self.assertEqual(annot_hit(a, 35, 35), -1)
        self.assertEqual(annot_hit(a, 35, 80), -1)
        bb = annot_bbox(a[0])
        self.assertEqual(bb, (0, 0, 70, 70))          # 路径外扩笔刷半径


class ArrowGeometryTest(unittest.TestCase):
    """箭头外观：实心三角头 + 直杆；画布与成图导出共用同一份几何。"""

    def test_polygon_is_seven_points_tip_at_end(self):
        pts = arrow_polygon(0, 0, 120, 0)
        self.assertEqual(len(pts), 7)
        self.assertEqual(pts[3], (120, 0))
        # 三角比杆身宽（实心头的可见轮廓）
        self.assertGreater(abs(pts[2][1]), ARROW_STROKE / 2)
        self.assertGreater(abs(pts[2][1]), abs(pts[0][1]))

    def test_direction_is_kept(self):
        pts = arrow_polygon(100, 100, 20, 30)
        # 从右下往左上拖：尖端仍在终点，不能被 bbox 归一翻个方向
        self.assertEqual(pts[3], (20, 30))

    def test_short_arrow_scales_head(self):
        pts = arrow_polygon(0, 0, 9, 0)
        self.assertEqual(len(pts), 7)
        self.assertGreater(pts[2][0], 0)
        self.assertLess(pts[2][0], 9)    # 头基落在杆身内，短箭头不会被头吃光

    def test_bbox_covers_head_width(self):
        bb = annot_bbox({"type": "arrow", "x0": 0, "y0": 0, "x1": 100, "y1": 0})
        self.assertEqual(bb[2], 100)
        self.assertLess(bb[1], 0)
        self.assertGreater(bb[3], 0)

    def test_hit_near_head(self):
        a = [{"type": "arrow", "x0": 0, "y0": 0, "x1": 100, "y1": 0}]
        self.assertEqual(annot_hit(a, 90, 6), 0)
        self.assertEqual(annot_hit(a, 90, 9), -1)


class MeasureLayoutTest(unittest.TestCase):
    """测距：像素长度、两端刻线、文字始终在线条上方（方向反转也不倒置）。"""

    def test_horizontal(self):
        lay = measure_layout(0, 0, 100, 0)
        self.assertAlmostEqual(lay["length"], 100)
        self.assertEqual(lay["normal"], (0.0, -1.0))
        self.assertAlmostEqual(lay["text"][0], 50)
        self.assertLess(lay["text"][1], 0)             # 文字在线上方
        (ax, ay), (bx, by) = lay["ticks"][0]
        self.assertAlmostEqual(ax, 0)
        self.assertAlmostEqual(ay, 7)                  # 端点两侧各 7px
        self.assertAlmostEqual(by, -7)

    def test_reverse_direction_keeps_label_above(self):
        a = measure_layout(100, 0, 0, 0)
        b = measure_layout(0, 0, 100, 0)
        self.assertEqual(a["normal"], b["normal"])
        self.assertLess(a["text"][1], 0)

    def test_zero_length_is_none(self):
        self.assertIsNone(measure_layout(10, 10, 10, 10))


class NewAnnotBboxHitTest(unittest.TestCase):
    def test_spotlight_bbox_and_border_hit(self):
        # 聚光灯不画进图里（只是压暗遮罩），亮区内部要留给其它标注，点边才选中
        a = {"type": "spotlight", "x0": 10, "y0": 20, "x1": 110, "y1": 70}
        self.assertEqual(annot_bbox(a), (10, 20, 110, 70))
        self.assertEqual(annot_hit([a], 10, 45), 0)    # 边框
        self.assertEqual(annot_hit([a], 60, 45), -1)   # 亮区内部
        self.assertEqual(annot_hit([a], 200, 45), -1)

    def test_number_bbox_and_hit(self):
        a = {"type": "number", "x": 50, "y": 60, "n": 3}
        bb = annot_bbox(a)
        self.assertEqual(bb, (50 - NUMBER_RADIUS, 60 - NUMBER_RADIUS,
                              50 + NUMBER_RADIUS, 60 + NUMBER_RADIUS))
        self.assertEqual(annot_hit([a], 50, 60), 0)
        self.assertEqual(annot_hit([a], 90, 60), -1)

    def test_measure_bbox_covers_ticks_and_label(self):
        a = {"type": "measure", "x0": 0, "y0": 100, "x1": 100, "y1": 100}
        bb = annot_bbox(a)
        self.assertLess(bb[1], 100)                    # 上方文字
        self.assertGreater(bb[2], 100)                 # 末端刻线
        self.assertEqual(annot_hit([a], 50, 100), 0)
        self.assertEqual(annot_hit([a], 50, 40), -1)

    def test_number_move_like_text(self):
        a = {"type": "number", "x": 10, "y": 20, "n": 1}
        shift_annot(a, 5, -5)
        self.assertEqual((a["x"], a["y"]), (15, 15))
        base = annot_snapshot(a)
        annot_move_to(a, base, 10, 10)
        self.assertEqual((a["x"], a["y"]), (25, 25))


class WidthGeometryTest(unittest.TestCase):
    """线宽可调：箭头三角随杆宽放大，包围盒也跟着变。"""

    def test_arrow_head_scales_with_stroke(self):
        thin = arrow_polygon(0, 0, 200, 0, stroke=2)
        thick = arrow_polygon(0, 0, 200, 0, stroke=6)
        self.assertGreater(abs(thick[2][1]), abs(thin[2][1]))

    def test_arrow_bbox_respects_width(self):
        thin = annot_bbox({"type": "arrow", "x0": 0, "y0": 0,
                           "x1": 100, "y1": 0, "width": 2})
        thick = annot_bbox({"type": "arrow", "x0": 0, "y0": 0,
                            "x1": 100, "y1": 0, "width": 6})
        self.assertGreater(thick[3] - thick[1], thin[3] - thin[1])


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
