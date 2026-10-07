"""AI 润色有效性契约：有画像时 system 不同、结构校验、失败回落模板。

不真连大模型——只验证「润色链路真的在改写，并且安全」。
"""
import io
import json
import os
import sys
import unittest
import urllib.error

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


class StreamEmptyDiagnosticsTest(unittest.TestCase):
    """llm_call_stream 空返回诊断：只思考/截断/字段兼容。"""

    def _run_stream(self, lines):
        from unittest import mock
        cfg = {"api_key": "sk-test", "base_url": "https://x/v1",
               "model": "m", "max_tokens": 4096}

        class FakeResp:
            def __init__(self, lines):
                self._lines = [line.encode() for line in lines]

            def __enter__(self):
                return iter(self._lines)

            def __exit__(self, *a):
                return False

        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResp(lines)):
            return reports.llm_call_stream(
                [{"role": "user", "content": "hi"}], cfg)

    def test_reasoning_only_gives_actionable_error(self):
        """推理模型耗尽输出：应提示思考耗尽而非笼统"返回为空"。"""
        text, reasoning, err = self._run_stream([
            'data: {"choices":[{"delta":{"reasoning_content":"思考中"}}]}',
            'data: {"choices":[{"delta":{},"finish_reason":"length"}]}',
            'data: [DONE]',
        ])
        self.assertEqual(text, "")
        self.assertEqual(reasoning, "思考中")
        self.assertIn("思考内容", err)
        self.assertIn("Max Tokens", err)

    def test_delta_text_fallback(self):
        """非标准接口把正文放 delta.text 时应能取到。"""
        text, _, err = self._run_stream([
            'data: {"choices":[{"delta":{"text":"正文"}}]}',
            'data: [DONE]',
        ])
        self.assertIsNone(err)
        self.assertEqual(text, "正文")


class HttpErrorTextTest(unittest.TestCase):
    """HTTP 错误必须带出 provider 的错误体：只报 Bad Request 没法诊断。"""

    def _stream_with_error(self, exc):
        from unittest import mock
        cfg = {"api_key": "sk-test", "base_url": "https://x/v1", "model": "m"}
        with mock.patch("urllib.request.urlopen", side_effect=exc):
            return reports.llm_call_stream(
                [{"role": "user", "content": "hi"}], cfg)

    @staticmethod
    def _http_error(body: str, code=400, msg="Bad Request"):
        import io
        import urllib.error
        return urllib.error.HTTPError(
            "https://x/v1/chat/completions", code, msg, {},
            io.BytesIO(body.encode("utf-8")))

    def test_max_tokens_400_shows_model_limit(self):
        """输出上限超限：要报出模型允许的值和去哪改，而不是「Bad Request」。"""
        body = ('{"error":{"message":"Param Incorrect","param":"max_tokens is '
                'too large: 1000000. This model supports at most 131072 '
                'completion tokens, whereas you provided 1000000."}}')
        _, _, err = self._stream_with_error(self._http_error(body))
        self.assertIn("131072", err)
        self.assertIn("Max Tokens", err)
        self.assertIn("设置", err)

    def test_other_http_error_keeps_body(self):
        """其它 4xx：错误体照样带出来，方便定位 Key/模型名问题。"""
        body = '{"error":{"message":"invalid api key"}}'
        _, _, err = self._stream_with_error(
            self._http_error(body, code=401, msg="Unauthorized"))
        self.assertIn("401", err)
        self.assertIn("invalid api key", err)


class ThinkingSwitchTest(unittest.TestCase):
    """思考开关：thinking.type=disabled 进 payload；被 400 拒时降级去掉重试。

    实测该接口只有 thinking.type 生效（enable_thinking / reasoning_effort 被忽略）。"""

    CFG = {"api_key": "sk-test", "base_url": "https://x/v1", "model": "m"}

    @staticmethod
    def _ok_resp():
        class Resp:
            def __enter__(self):
                return iter([
                    ('data: {"choices":[{"delta":{"content":"好"}}]}')
                    .encode("utf-8"),
                    b"data: [DONE]",
                ])

            def __exit__(self, *a):
                return False
        return Resp()

    @staticmethod
    def _http400(body: bytes):
        return urllib.error.HTTPError(
            "https://x/v1/chat/completions", 400, "Bad Request", {},
            io.BytesIO(body))

    def _stream(self, fake_urlopen):
        from unittest import mock
        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            return reports.llm_call_stream(
                [{"role": "user", "content": "hi"}],
                dict(self.CFG, thinking=False))

    def test_thinking_disabled_reaches_payload(self):
        seen = {}

        def fake(req, timeout=None):
            seen["body"] = json.loads(req.data.decode("utf-8"))
            return self._ok_resp()

        text, _think, err = self._stream(fake)
        self.assertIsNone(err)
        self.assertEqual(text, "好")
        self.assertEqual(seen["body"]["thinking"], {"type": "disabled"})

    def test_thinking_rejected_falls_back_without_it(self):
        seen = []

        def fake(req, timeout=None):
            seen.append(json.loads(req.data.decode("utf-8")))
            if "thinking" in seen[-1]:
                raise self._http400(
                    b'{"error":{"message":"thinking is not supported"}}')
            return self._ok_resp()

        text, _think, err = self._stream(fake)
        self.assertIsNone(err)
        self.assertEqual(text, "好")
        self.assertEqual(len(seen), 2)
        self.assertIn("thinking", seen[0])
        self.assertNotIn("thinking", seen[1])

    def test_unrelated_400_still_surfaces_provider_body(self):
        """与 thinking 无关的 400：错误体不能被吞成一句 Bad Request。"""
        text, _think, err = self._stream(
            lambda req, timeout=None: (_ for _ in ()).throw(
                self._http400(b'{"error":{"message":"Param Incorrect"}}')))
        self.assertEqual(text, "")
        self.assertIn("Param Incorrect", err)
