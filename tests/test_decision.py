"""决策器（前端）契约测试。

前端没有 JS 单测框架，跨文件的形状一律用文本契约钉住（与 test_novels 的
BLOCKING_TYPES、test_settings_payload 同一套路）。这里钉四件「改一边忘另一边
不会报错、只会静默出丑」的事：

① 骰子六个面的摆放（DiceStage 的 FACE_ROT）与「掷出几点该转多少度」（roll.js 的
   DICE_REST）必须同源——脱钩的结果是「顶面显示 3 点、结果卡上报 5」；
② 硬币绕 X 轴翻，反面就必须用 rotateX(180deg) 摆（用 rotateY 落定后字是倒的）；
③ 骰子尺寸随颗数变，面的 translateZ 深度必须跟着同一个 half 走，CSS 也不许再写死一份；
④ 结果只在页面那一行答案里渲染——舞台里再放一份会被物件压住（6 颗骰子就压过），
   弹窗也不要（2026-10-17 用户明确要求「不要弹窗，显示在下面」）。
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "frontend" / "src"


def read(*parts):
    return (SRC.joinpath(*parts)).read_text(encoding="utf-8")


# 面 → 摆放的旋转部分（1 前 / 6 后 / 2 右 / 5 左 / 3 上 / 4 下：对面之和恒为 7）
FACE_ROT = {
    1: "",
    2: "rotateY(90deg) ",
    3: "rotateX(90deg) ",
    4: "rotateX(-90deg) ",
    5: "rotateY(-90deg) ",
    6: "rotateY(180deg) ",
}
# 面 → 立方体转角 (rotateX, rotateY) = rotateX(90) · 摆放逆运算，结果是该面**朝上**。
# 人读骰子读顶面：这张表一旦与 FACE_ROT 脱钩，就会出现「顶面 1 点、结果卡报 4」
REST = {1: (90, 0), 2: (90, -90), 3: (0, 0), 4: (180, 0), 5: (90, 90), 6: (90, -180)}


class DiceGeometryTest(unittest.TestCase):
    def test_face_placement(self):
        src = read("features", "decision", "DiceStage.jsx")
        block = src[src.index("const FACE_ROT"):src.index("const faceTf")]
        for value, rot in FACE_ROT.items():
            self.assertIn(f"{value}: '{rot}'", block,
                          f"骰子第 {value} 面的摆放被改动，必须同步 roll.js 的 DICE_REST")

    def test_rest_angles_are_inverse(self):
        src = read("features", "decision", "roll.js")
        block = src[src.index("DICE_REST = {"):src.index("};", src.index("DICE_REST = {"))]
        got = {int(v): (int(x), int(y))
               for v, x, y in re.findall(r"(\d):\s*\[\s*(-?\d+),\s*(-?\d+)\s*\]", block)}
        self.assertEqual(got, REST, "DICE_REST 与面摆放不再一致：骰子会显示一个点数、上报另一个")

    def test_depth_tracks_size(self):
        jsx = read("features", "decision", "DiceStage.jsx")
        self.assertIn("HALF_BY_COUNT", jsx, "骰子尺寸应当随颗数变化")
        self.assertIn("'--dice-half'", jsx, "尺寸要落成 CSS 变量给排版用")
        self.assertIn("translateZ(${half}px)", jsx,
                      "面的深度必须等于当前半边长——写死常量的话小骰子的六面会错开")
        css = read("styles", "decision.css")
        self.assertIn("var(--dice-half)", css, "CSS 要从 JS 给的变量取尺寸")
        self.assertNotRegex(css, r"--dice-half:\s*\d", "CSS 不许再写死一份骰子尺寸")


class CoinGeometryTest(unittest.TestCase):
    def test_back_face_flips_on_x(self):
        css = read("styles", "decision.css")
        self.assertRegex(css, r"\.dc-coin-back\s*\{[^}]*rotateX\(180deg\) translateZ\(6px\)",
                         "硬币绕 X 轴翻，反面必须 rotateX(180deg) 摆位——改成 rotateY 落定后文字是倒的")
        self.assertIn("rotateX(", read("features", "decision", "CoinStage.jsx"))

    def test_radius_matches_css(self):
        jsx = read("features", "decision", "CoinStage.jsx")
        css = read("styles", "decision.css")
        self.assertEqual(re.search(r"const R = (\d+)", jsx).group(1),
                         re.search(r"--coin-r: (\d+)px", css).group(1),
                         "齿边段的宽度按半径算，两边不同值会画到币外")


class DurationContractTest(unittest.TestCase):
    STAGES = {"CoinStage.jsx": "coin", "DiceStage.jsx": "dice", "WheelStage.jsx": "wheel"}

    def test_durations_live_in_roll_only(self):
        roll = read("features", "decision", "roll.js")
        css = read("styles", "decision.css")
        for name, key in self.STAGES.items():
            src = read("features", "decision", name)
            self.assertIn(f"DUR.{key}", src, f"{name} 没从 roll.js 取 DUR.{key}")
            self.assertIn("motion.start(", src, f"{name} 没走统一 rAF 时钟")
            self.assertRegex(roll, rf"{key}:\s*\d+")
        for var in ("--toss", "--throw", "--spin"):
            self.assertNotIn(var, css, f"{var} 是第二套时间轴，会和 JS 时钟错帧")


class InlineAnswerTest(unittest.TestCase):
    def test_stages_do_not_render_result(self):
        for name in ("CoinStage.jsx", "DiceStage.jsx", "WheelStage.jsx"):
            src = read("features", "decision", name)
            for cls in ("dc-result", "dc-answer"):
                self.assertNotIn(cls, src,
                                 f"{name} 又把结果画回舞台了——答案只由页面那一行渲染")

    def test_page_renders_answer_inline(self):
        page = read("pages", "DecisionPage.jsx")
        self.assertIn("dc-answer", page)
        self.assertNotIn("dc-modal", page, "结果已经改成台面底部那一行，不要弹窗")
        self.assertFalse((SRC / "features" / "decision" / "DecisionResult.jsx").exists(),
                         "弹窗组件应当已删除")

    def test_stage_uses_theme_tokens(self):
        css = read("styles", "decision.css")
        self.assertNotIn("dc-modal", css)
        # 台面/答案的颜色必须走全局令牌，否则深浅主题下会有一档是错的
        self.assertIn("var(--surface-2)", css)
        self.assertIn("var(--border)", css)
        self.assertNotRegex(css, r"\.dc-stage\s*\{[^}]*#151a24",
                            "台面不许再写死深色底（要根据全局深色浅色适配）")


class InteractionTest(unittest.TestCase):
    def test_no_focus_ring_on_objects(self):
        css = read("styles", "decision.css")
        self.assertNotIn(":focus-visible", css,
                         "物件是「直接点 / 空格就抛」的，用户明确不要键盘焦点环（2026-10-17 截图反馈）")


if __name__ == "__main__":
    unittest.main()
