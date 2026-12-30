"""思考参数按厂商的契约（小米 MiMo 与 DeepSeek 官方文档）：

**MiMo**
1. 开关 `thinking.type = enabled|disabled`，**开也要显式发**；
2. **带 `tool_calls` 的** assistant 必须回传 `reasoning_content`，否则 400；
3. 思考开启时 temperature / top_p 被强制（1.0 / 0.95）。

**DeepSeek**
1. 同一个 `thinking.type` 开关（另有 `reasoning_effort` = low|high|max，默认 high）；
2. **只要请求带了 `tools`**，后续所有 assistant 都必须回传 `reasoning_content`
   （哪怕那一轮没有工具调用），否则 400；
3. 思考开启时 temperature / presence / frequency 被忽略，top_p 只在思考下生效。

这些是厂商差异，不能一刀切（没命中能力表的厂商保持老行为）。
"""
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import reports

MIMO = {"provider": "mimo", "base_url": "https://api.xiaomimimo.com/v1",
        "model": "mimo-v2.6-pro", "api_key": "k"}
DEEPSEEK = {"provider": "deepseek", "base_url": "https://api.deepseek.com",
            "model": "deepseek-flash", "api_key": "k"}
OTHER = {"provider": "openai", "base_url": "https://api.openai.com/v1",
         "model": "gpt-4o-mini", "api_key": "k"}


class ThinkSpecTest(unittest.TestCase):
    def test_spec_matched_by_provider_or_host(self):
        self.assertEqual(reports.think_spec(MIMO).get("echo_scope"), "calls")
        self.assertEqual(reports.think_spec(DEEPSEEK).get("echo_scope"), "tools")
        # DeepSeek 的强度等级由功能页选择并传给请求。
        self.assertEqual(reports.think_spec(DEEPSEEK).get("effort_levels"),
                         ("low", "high", "max"))
        # 自定义连接但填了厂家地址：也要按那家的规矩来
        self.assertTrue(reports.think_spec(
            {"provider": "custom",
             "base_url": "https://api.xiaomimimo.com/v1"}).get("echo_scope"))
        self.assertTrue(reports.think_spec(
            {"provider": "custom",
             "base_url": "https://api.deepseek.com"}).get("echo_scope"))
        self.assertEqual(reports.think_spec(OTHER), {})
        self.assertEqual(reports.think_spec({}), {})

    def test_echo_scope_differs_per_vendor(self):
        # MiMo：看这条消息有没有 tool_calls
        self.assertTrue(reports.should_echo_reasoning(MIMO, True, True))
        self.assertFalse(reports.should_echo_reasoning(MIMO, True, False))
        # DeepSeek：只要请求带了 tools，就得回传（哪怕这轮没调用）
        self.assertTrue(reports.should_echo_reasoning(DEEPSEEK, True, False))
        self.assertFalse(reports.should_echo_reasoning(DEEPSEEK, False, False))
        # 没命中能力表：一律不回传（老行为）
        self.assertFalse(reports.should_echo_reasoning(OTHER, True, True))

    def test_thinking_block_explicit_enable(self):
        for cfg in (MIMO, DEEPSEEK):
            with self.subTest(provider=cfg["provider"]):
                expected = {"thinking": {"type": "enabled"}}
                if cfg["provider"] == "deepseek":
                    expected["reasoning_effort"] = "high"
                self.assertEqual(reports._thinking_block({**cfg, "thinking": True}), expected)
                self.assertEqual(
                    reports._thinking_block({**cfg, "thinking": False}),
                    {"thinking": {"type": "disabled"}})

    def test_thinking_block_keeps_old_behaviour_elsewhere(self):
        # 没覆盖的厂商：只在「关」的时候发 disabled，开的时候什么都不发
        self.assertEqual(reports._thinking_block({**OTHER, "thinking": True}), {})
        self.assertEqual(reports._thinking_block({**OTHER, "thinking": False}),
                         {"thinking": {"type": "disabled"}})

    def test_selected_reasoning_effort_is_sent(self):
        self.assertEqual(
            reports._thinking_block({**DEEPSEEK, "thinking": True,
                                     "reasoning_effort": "low"}),
            {"thinking": {"type": "enabled"}, "reasoning_effort": "low"})
        self.assertEqual(
            reports._thinking_block({**OTHER, "thinking": True,
                                     "model_reasoning_levels": ["low", "high"],
                                     "reasoning_effort": "low"}),
            {"reasoning_effort": "low"})


class ReasoningEchoTest(unittest.TestCase):
    """带工具的对话要按厂商要求回传 reasoning_content。"""

    def _stream(self, cfg, with_tools=True, with_calls=True):
        chunks = [{"choices": [{"delta": {"reasoning_content": "先想一下"},
                                "finish_reason": None}]}]
        if with_calls:
            chunks.append({"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "call_1",
                 "function": {"name": "get_book_state", "arguments": "{}"}}]},
                "finish_reason": None}]})
        else:
            chunks.append({"choices": [{"delta": {"content": "答案"},
                                        "finish_reason": None}]})
        chunks.append({"choices": [{"delta": {},
                                    "finish_reason": "tool_calls" if with_calls
                                    else "stop"}]})
        body = b"".join(
            ("data: " + json.dumps(c, ensure_ascii=False) + "\n").encode("utf-8")
            for c in chunks) + b"data: [DONE]\n"

        class _Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        tools = [{"type": "function",
                  "function": {"name": "get_book_state",
                               "parameters": {"type": "object"}}}] \
            if with_tools else None
        with mock.patch.object(reports.urllib.request, "urlopen",
                               return_value=_Resp(body)):
            msg, err = reports.llm_tool_turn(
                [{"role": "user", "content": "看看进度"}], cfg, tools=tools)
        self.assertIsNone(err)
        return msg

    def test_mimo_echoes_only_when_this_round_called_a_tool(self):
        msg = self._stream({**MIMO, "thinking": True})
        self.assertTrue(msg.get("tool_calls"))
        self.assertEqual(msg.get("reasoning_content"), "先想一下")
        # 没有工具调用的一轮：MiMo 不需要回传
        plain = self._stream({**MIMO, "thinking": True}, with_calls=False)
        self.assertNotIn("reasoning_content", plain)

    def test_deepseek_echoes_whenever_tools_present(self):
        msg = self._stream({**DEEPSEEK, "thinking": True}, with_calls=False)
        self.assertEqual(msg.get("reasoning_content"), "先想一下",
                         "DeepSeek：带 tools 的请求，即使这轮没调用也要回传")
        # 「没带 tools 就不回传」由 should_echo_reasoning 的单元用例覆盖
        # （llm_tool_turn 在 tools 为空时走的是非流式分支，不走这条）

    def test_uncovered_provider_keeps_own_field(self):
        msg = self._stream({**OTHER, "thinking": True})
        self.assertTrue(msg.get("tool_calls"))
        self.assertEqual(msg.get("reasoning"), "先想一下")
        self.assertNotIn("reasoning_content", msg, "没命中能力表就别动")


class ReasoningEchoRetryTest(unittest.TestCase):
    """接口就是要这个字段时：补齐后重试；拿不到思考就关思考重试（保命）。"""

    def _400(self, text):
        return urllib.error.HTTPError(
            "http://x/chat/completions", 400, "Bad Request", {},
            io.BytesIO(json.dumps({"error": {"message": text}}).encode("utf-8")))

    def test_retry_after_400_complaining_reasoning(self):
        body = {"model": "m", "messages": [
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c1"}],
             "reasoning": "想一想"}]}
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(json.loads(req.data.decode("utf-8")))
            if len(calls) == 1:
                raise self._400("reasoning_content is required for assistant "
                                "messages with tool_calls")
            return io.BytesIO(b"data: [DONE]\n")

        with mock.patch.object(reports.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            reports._open_chat("https://api.xiaomimimo.com/v1",
                               {"api_key": "k", "provider": "mimo"}, body, 30)
        self.assertEqual(len(calls), 2, "应补齐 reasoning_content 后重试")
        self.assertEqual(calls[1]["messages"][0].get("reasoning_content"),
                         "想一想")

    def test_no_reasoning_to_echo_retries_without_thinking(self):
        """历史重建过、手上没有思考可回传 → 本轮关思考重试，别整条链报 400。"""
        body = {"model": "m", "thinking": {"type": "enabled"}, "messages": [
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c1"}]}]}
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(json.loads(req.data.decode("utf-8")))
            if len(calls) == 1:
                raise self._400("reasoning_content is required")
            return io.BytesIO(b"data: [DONE]\n")

        with mock.patch.object(reports.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            reports._open_chat("https://api.deepseek.com",
                               {"api_key": "k", "provider": "deepseek"}, body, 30)
        self.assertEqual(len(calls), 2)
        self.assertNotIn("thinking", calls[1], "回传不了就关思考重试")

    def test_400_unrelated_to_thinking_still_raises_with_body(self):
        """与 thinking 无关的 400 原样抛出，错误体仍要能被上层读到
        （上层靠它做「Max Tokens 超限」这类友好文案）。"""
        body = {"model": "m", "messages": [], "thinking": {"type": "enabled"}}
        err = urllib.error.HTTPError(
            "http://x/chat/completions", 400, "Bad Request", {},
            io.BytesIO(b'{"error":{"message":"Param Incorrect"}}'))
        with mock.patch.object(reports.urllib.request, "urlopen",
                               side_effect=err):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                reports._open_chat("https://api.example.com/v1",
                                   {"api_key": "k"}, body, 30)
        self.assertIn("Param Incorrect",
                      reports._error_text(cm.exception))

    def test_format_http_error_translates_common_codes(self):
        rpm = reports.format_http_error(
            429,
            '{"error":{"message":"RPM rate limit, limit: 3","type":"rate_limit_error"}}',
        )
        self.assertIn("限流", rpm)
        self.assertIn("3 次", rpm)
        self.assertIn("余额不足", reports.format_http_error(429, '{"error":"insufficient_quota"}'))
        self.assertIn("API Key", reports.format_http_error(401, "Unauthorized"))
        self.assertIn("模型不存在", reports.format_http_error(404, "not found"))
        self.assertIn("暂时繁忙", reports.format_http_error(503, "busy"))


if __name__ == "__main__":
    unittest.main()
