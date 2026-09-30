"""AI 润色有效性契约：有画像时 system 不同、结构校验、失败回落模板。

不真连大模型——只验证「润色链路真的在改写，并且安全」。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import reports


TPL = """# 工作周报 · 2026-01-05 ~ 2026-01-11

**概览**：3 条工作记录 · 5 个提交 · 覆盖 2 个项目

## 本周工作
**日常**
- 修了登录跳转
- 写了周报生成接口
"""


class PolishSystemPromptTest(unittest.TestCase):
    def test_persona_changes_system(self):
        """画像字段必须进 system——否则「润色」和空配置毫无差别。"""
        empty = reports.build_system("weekly", {})
        with_persona = reports.build_system("weekly", {
            "persona_role": "后端工程师",
            "persona_audience": "技术负责人",
            "persona_style": "简报体，结论先行",
            "system_extra": "风险单独成节",
        })
        self.assertNotIn("后端工程师", empty)
        self.assertIn("后端工程师", with_persona)
        self.assertIn("技术负责人", with_persona)
        self.assertIn("结论先行", with_persona)
        self.assertIn("风险单独成节", with_persona)
        self.assertIn("硬约束", with_persona)

    def test_weekly_prompt_forbids_inventing_sections(self):
        s = reports.build_system("weekly", {})
        self.assertIn("不得新增事实", s)
        self.assertIn("下周计划", s)  # 明确禁止编造
        self.assertIn("周总结", s)  # 周维度，不是日记
        self.assertIn("不是按天", s)

    def test_default_few_shot_is_week_summary(self):
        """未自定义样例时，用内置周总结范例，而不是空。"""
        block = reports._few_shot_block({})
        self.assertIn("本周工作", block)
        self.assertIn("参考范例", block)
        # 内置范例应是按项目归纳，而不是按天小节
        self.assertNotIn("## 2026-01-06", reports.DEFAULT_WEEKLY_EXAMPLE)

    def test_daily_never_polished(self):
        """日报固定模板，不进 LLM（产品约定）。"""
        self.assertEqual(reports.llm_polish(TPL, {"enabled": True, "api_key": "x"}, kind="daily"),
                         (None, None))


class PolishEffectTest(unittest.TestCase):
    """有 LLM 输出时：改写被采纳；坏输出回落模板。"""

    def setUp(self):
        self._orig = reports.llm_call
        self.cfg = {"enabled": True, "api_key": "sk-test",
                    "persona_role": "后端工程师", "persona_audience": "技术负责人"}

    def tearDown(self):
        reports.llm_call = self._orig

    def test_good_rewrite_accepted(self):
        polished = TPL.replace("修了登录跳转", "修复登录成功后跳转错误，回归通过")
        reports.llm_call = lambda *a, **k: (polished, None)
        out, err = reports.llm_polish(TPL, self.cfg, kind="weekly")
        self.assertIsNone(err)
        self.assertIn("回归通过", out)
        self.assertNotEqual(out, TPL)

    def test_structure_break_falls_back(self):
        reports.llm_call = lambda *a, **k: ("这周干得不错。", None)
        out, err = reports.llm_polish(TPL, self.cfg, kind="weekly")
        self.assertIsNone(out)
        self.assertTrue(err)  # 调用方回落模板

    def test_generate_prefers_llm_when_structure_ok(self):
        polished = TPL.replace("写了周报生成接口", "完成周报生成接口并自测通过")
        reports.llm_call = lambda *a, **k: (polished, None)
        # 不 save，只看 source
        # 需要 storage 才能 generate —— 用 mock storage 的 generate 旁路更简单，
        # 这里直接测 llm_polish + keeps_report_structure 组合：
        self.assertTrue(reports.keeps_report_structure(TPL, polished))
        out, err = reports.llm_polish(TPL, self.cfg, kind="weekly")
        self.assertEqual(out, polished)
        self.assertIsNone(err)

    def test_disabled_returns_none(self):
        reports.llm_call = lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该调用"))
        self.assertEqual(reports.llm_polish(TPL, {"enabled": False}, kind="weekly"), (None, None))
        self.assertEqual(reports.llm_polish(TPL, {"enabled": True}, kind="weekly"), (None, None))


class StructureGuardTest(unittest.TestCase):
    def test_keeps_date_in_h1(self):
        self.assertFalse(reports.keeps_report_structure(TPL, "# 完全无关\n\n## 2026-01-06 周二\nxxxx\n"))
        self.assertTrue(reports.keeps_report_structure(TPL, TPL.replace("修了", "修复了")))

    def test_rejects_invented_status_sections(self):
        """自造「已完成/进行中」小节且丢掉原日期章节时，应判跑偏。"""
        bad = (
            "# 工作周报 · 2026-01-05 ~ 2026-01-11\n\n"
            "**概览**：……\n\n"
            "## 已完成\n- 修了登录\n\n"
            "## 进行中\n- 写接口\n\n"
            "## 下周计划\n- 无\n"
        )
        self.assertFalse(reports.keeps_report_structure(TPL, bad))

    def test_few_shot_block(self):
        self.assertEqual(reports._few_shot_block({"examples": "好周报样例"}),
                         "【参考范例（只学结构与语气，禁止照抄事实）】\n好周报样例\n\n")
        self.assertIn("本周工作", reports._few_shot_block({}))


class DisplayDetailTest(unittest.TestCase):
    def test_strips_commit_hash(self):
        self.assertEqual(reports.display_detail("15:35 · 1920f97b"), "15:35")
        self.assertEqual(reports.display_detail("11:38 · d13c31bd"), "11:38")
        self.assertEqual(reports.display_detail("15:35 · 13f22766"), "15:35")

    def test_keeps_plain_time_and_empty(self):
        self.assertEqual(reports.display_detail("15:35"), "15:35")
        self.assertEqual(reports.display_detail(""), "")
        self.assertEqual(reports.display_detail(None), "")

    def test_entry_line_has_no_hash(self):
        line = reports._entry_line({
            "project_name": "vigil",
            "content": "feat: 某功能",
            "detail": "15:35 · 1920f97b",
        })
        self.assertIn("15:35", line)
        self.assertNotIn("1920f97b", line)
        self.assertNotIn("13f22766", reports._entry_line({
            "content": "x", "detail": "16:00 · 13f22766",
        }))


class WeeklySummaryShapeTest(unittest.TestCase):
    """周报正文是「按项目的周总结」，不是按天日记。"""

    def test_weekly_work_groups_by_project_not_day(self):
        entries = [
            {"source": "git", "project_name": "vigil", "content": "feat: 文件库",
             "detail": "15:00", "day": "2026-01-05"},
            {"source": "git", "project_name": "vigil", "content": "fix: 滚动条",
             "detail": "16:00", "day": "2026-01-06"},
            {"source": "git", "project_name": "灵藤", "content": "feat: 审核",
             "detail": "19:00", "day": "2026-01-05"},
            {"source": "manual", "content": "写了方案", "detail": "10:00",
             "day": "2026-01-07"},
        ]
        md = reports._weekly_work_md(entries)
        self.assertIn("**vigil**", md)
        self.assertIn("**灵藤**", md)
        self.assertIn("**工作记录**", md)
        self.assertNotIn("## 2026-01-05", md)
        self.assertNotIn("## 2026-01-06", md)
        self.assertNotRegex(md, r"^## \d{4}-\d{2}-\d{2}", msg="不应出现日期二级标题")

    def test_weekly_rejects_diary_rewrite(self):
        """润色变回「按天日记」要判跑偏。"""
        diary = (
            "# 工作周报 · 2026-01-05 ~ 2026-01-11\n\n"
            "**概览**：…\n\n"
            "## 本周工作\n（空）\n\n"
            "## 2026-01-05 周一\n- a\n\n"
            "## 2026-01-06 周二\n- b\n\n"
            "## 2026-01-07 周三\n- c\n"
        )
        tpl = (
            "# 工作周报 · 2026-01-05 ~ 2026-01-11\n\n"
            "**概览**：…\n\n"
            "## 本周工作\n**x**\n- a\n- b\n- c\n\n"
            "## 完成待办\n- 无\n"
        )
        self.assertFalse(reports.keeps_report_structure(tpl, diary))


if __name__ == "__main__":
    unittest.main()
