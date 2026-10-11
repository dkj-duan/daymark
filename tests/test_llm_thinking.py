"""MiMo 连接的思考参数契约（小米官方文档）：

1. 开关是 `thinking.type = enabled|disabled`，**开也要显式发**（别指望网关默认）；
2. **Agent 多轮工具调用**：带 `tool_calls` 的 assistant 消息必须回传
   `reasoning_content`，否则 API 400；缺了还会让上下文不完整（指令遵循下降/幻觉）。
3. 思考开启时 temperature / top_p 被强制（文档：1.0 / 0.95）——界面要提示。

这些是「厂商差异」，不能一刀切：DeepSeek-reasoner 反过来不建议回传，所以只在
能力表命中的厂商上生效。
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
            "model": "deepseek-reasoner", "api_key": "k"}


class ThinkSpecTest(unittest.TestCase):
    def test_spec_matched_by_provider_or_host(self):
        self.assertTrue(reports.think_spec(MIMO).get("echo_reasoning"))
        # 自定义连接但填了 MiMo 地址：也要按 MiMo 的规矩来
        custom = {"provider": "custom",
                  "base_url": "https://api.xiaomimimo.com/v1"}
        self.assertTrue(reports.think_spec(custom).get("echo_reasoning"))
        self.assertEqual(reports.think_spec(DEEPSEEK), {})
        self.assertEqual(reports.think_spec({}), {})

    def test_thinking_block_explicit_enable_for_mimo(self):
        on = reports._thinking_block({**MIMO, "thinking": True})
        self.assertEqual(on, {"thinking": {"type": "enabled"}})
        off = reports._thinking_block({**MIMO, "thinking": False})
        self.assertEqual(off, {"thinking": {"type": "disabled"}})

    def test_thinking_block_keeps_old_behaviour_elsewhere(self):
        # 别的厂商只在「关」的时候发 disabled，开的时候什么都不发（吃各自默认）
        self.assertEqual(reports._thinking_block({**DEEPSEEK, "thinking": True}), {})
        self.assertEqual(reports._thinking_block({**DEEPSEEK, "thinking": False}),
                         {"thinking": {"type": "disabled"}})


class ReasoningEchoTest(unittest.TestCase):
    """带 tool_calls 的 assistant 消息要按厂商要求回传 reasoning_content。"""

    def _stream(self, cfg):
        """跑一次 llm_tool_turn（mock 掉 HTTP 与流式解析），拿回 assistant 消息。"""
        chunks = [
            {"choices": [{"delta": {"reasoning_content": "先想一下"},
                          "finish_reason": None}]},
            {"choices": [{"delta": {"tool_calls": [
                {"index": 0, "id": "call_1",
                 "function": {"name": "get_book_state", "arguments": "{}"}}]},
                "finish_reason": None}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]},
        ]
        body = b"".join(
            ("data: " + json.dumps(c, ensure_ascii=False) + "\n").encode("utf-8")
            for c in chunks) + b"data: [DONE]\n"

        class _Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        with mock.patch.object(reports.urllib.request, "urlopen",
                               return_value=_Resp(body)):
            msg, err = reports.llm_tool_turn(
                [{"role": "user", "content": "看看进度"}], cfg,
                tools=[{"type": "function",
                        "function": {"name": "get_book_state",
                                     "parameters": {"type": "object"}}}])
        self.assertIsNone(err)
        return msg

    def test_mimo_echoes_reasoning_content_with_tool_calls(self):
        msg = self._stream({**MIMO, "thinking": True})
        self.assertTrue(msg.get("tool_calls"))
        self.assertEqual(msg.get("reasoning"), "先想一下")
        self.assertEqual(msg.get("reasoning_content"), "先想一下",
                         "MiMo 多轮工具调用必须回传 reasoning_content")

    def test_other_providers_keep_own_field(self):
        msg = self._stream({**DEEPSEEK, "thinking": True})
        self.assertTrue(msg.get("tool_calls"))
        self.assertEqual(msg.get("reasoning"), "先想一下")
        self.assertNotIn("reasoning_content", msg,
                         "DeepSeek 这类不需要（也不建议）回传")


class ReasoningEchoRetryTest(unittest.TestCase):
    """没命中能力表、但接口就是要这个字段时：补齐后重试一次（别直接报 400）。"""

    def test_retry_after_400_complaining_reasoning(self):
        body = {"model": "m", "messages": [
            {"role": "assistant", "content": "", "tool_calls": [{"id": "c1"}],
             "reasoning": "想一想"}]}
        err = urllib.error.HTTPError(
            "http://x/chat/completions", 400, "Bad Request", {},
            io.BytesIO(json.dumps({"error": {
                "message": "reasoning_content is required for assistant "
                           "messages with tool_calls"}}).encode("utf-8")))
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(json.loads(req.data.decode("utf-8")))
            if len(calls) == 1:
                raise err
            return io.BytesIO(b"data: [DONE]\n")

        with mock.patch.object(reports.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            reports._open_chat("https://api.xiaomimimo.com/v1",
                               {"api_key": "k", "provider": "mimo"}, body, 30)
        self.assertEqual(len(calls), 2, "应补齐 reasoning_content 后重试")
        sent = calls[1]["messages"][0]
        self.assertEqual(sent.get("reasoning_content"), "想一想")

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


if __name__ == "__main__":
    unittest.main()
