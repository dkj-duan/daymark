"""结构化输出（JSON 模式）契约：

MiMo / DeepSeek 官方都支持 `response_format={"type":"json_object"}`——它只保证
「语法合法的 JSON」，字段结构仍由提示词约束。我们只给**结果会被当 JSON 解析**的
动作带上它（细纲卡/存档/评审/总纲/卷纲/设定/复盘/修稿方案…），并遵守三条：
1. 只在支持该能力的厂商上发（能力表 + 域名兜底）；
2. 网关不认（400 → response_format/json_object）时去掉字段重试，并**记住这颗配置
   不再发**，避免每次 JSON 调用都白跑一趟重试；
3. 工具循环（llm_tool_turn）**绝不**带它——模型必须能正常发 tool_calls。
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
CUSTOM = {"provider": "custom", "base_url": "https://my-gateway.local/v1",
          "model": "whatever", "api_key": "k"}


def _ok_body(text='{"ok":true}'):
    payload = {"choices": [{"message": {"content": text},
                            "finish_reason": "stop"}],
               "usage": {"total_tokens": 3}}
    return io.BytesIO(json.dumps(payload).encode("utf-8"))


class JsonModeSupportTest(unittest.TestCase):
    def test_supported_providers(self):
        self.assertTrue(reports.json_mode_supported(MIMO))
        self.assertTrue(reports.json_mode_supported(DEEPSEEK))
        self.assertTrue(reports.json_mode_supported(
            {"provider": "openai", "base_url": "https://api.openai.com/v1"}))
        # 自建/未知网关默认不发（宁可不发，也不每次白跑一趟 400）
        self.assertFalse(reports.json_mode_supported(CUSTOM))

    def test_json_block_only_when_asked(self):
        self.assertEqual(reports._json_block(MIMO, MIMO["model"], False), {})
        self.assertEqual(reports._json_block(MIMO, MIMO["model"], True),
                         {"response_format": {"type": "json_object"}})
        self.assertEqual(reports._json_block(CUSTOM, "x", True), {})


class JsonModeRequestTest(unittest.TestCase):
    def setUp(self):
        reports._JSON_MODE_REJECTED.clear()

    def test_llm_call_sends_response_format_when_asked(self):
        seen = {}

        def fake_urlopen(req, timeout=None):
            seen.update(json.loads(req.data.decode("utf-8")))
            return _ok_body()

        with mock.patch.object(reports.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            text, err = reports.llm_call(
                [{"role": "user", "content": "给 JSON"}], MIMO, json_mode=True)
        self.assertIsNone(err)
        self.assertEqual(text, '{"ok":true}')
        self.assertEqual(seen.get("response_format"), {"type": "json_object"})

    def test_tool_loop_never_sends_response_format(self):
        """工具回合必须能正常发 tool_calls，别带 response_format。"""
        chunks = [{"choices": [{"delta": {"tool_calls": [
            {"index": 0, "id": "c1",
             "function": {"name": "get_book_state", "arguments": "{}"}}]},
            "finish_reason": None}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}]
        body = b"".join(
            ("data: " + json.dumps(c, ensure_ascii=False) + "\n").encode("utf-8")
            for c in chunks) + b"data: [DONE]\n"
        seen = {}

        class _Resp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def fake_urlopen(req, timeout=None):
            seen.update(json.loads(req.data.decode("utf-8")))
            return _Resp(body)

        with mock.patch.object(reports.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            reports.llm_tool_turn(
                [{"role": "user", "content": "看看"}], MIMO,
                tools=[{"type": "function",
                        "function": {"name": "get_book_state",
                                     "parameters": {"type": "object"}}}])
        self.assertNotIn("response_format", seen)

    def test_rejected_gateway_is_remembered(self):
        """网关不认 response_format：去掉重试一次，之后这颗配置不再发。"""
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(json.loads(req.data.decode("utf-8")))
            if len(calls) == 1:
                raise urllib.error.HTTPError(
                    "http://x/chat/completions", 400, "Bad Request", {},
                    io.BytesIO(json.dumps({"error": {
                        "message": "response_format json_object not supported"
                    }}).encode("utf-8")))
            return _ok_body()

        with mock.patch.object(reports.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            reports.llm_call([{"role": "user", "content": "x"}], MIMO,
                             json_mode=True)
            self.assertIn("response_format", calls[0])
            self.assertNotIn("response_format", calls[1], "应去掉后重试")
            # 第二次调用：已被记住，不再发（省掉一次白跑的 400）
            reports.llm_call([{"role": "user", "content": "x"}], MIMO,
                             json_mode=True)
        self.assertNotIn("response_format", calls[2])
        self.assertFalse(reports.json_mode_supported(MIMO))


if __name__ == "__main__":
    unittest.main()
