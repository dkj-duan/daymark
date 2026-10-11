"""JSON Output（结构化输出）按厂商文档落地的契约：

**DeepSeek 三条注意事项**
1. `response_format={"type":"json_object"}`；
2. **prompt 里必须出现 json 字样**，否则会被拒 → `_ensure_json_word` 兜底；
3. **JSON Output 有概率返回空 content**（官方已知问题）→ 空内容时去掉 JSON 模式
   再试一次；解析重试也改成「第一次带、之后不带」。

**结构校验**：JSON 模式只保证语法合法，字段结构靠提示词 + 校验兜底。
`validate_json` 装了 jsonschema 就用它，没装用内置子集；**只做诊断**（不通过
也照样用，但写日志），符合文档「重试强化提示词 / 业务降级」的建议。
"""
import io
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import reports

MIMO = {"provider": "mimo", "base_url": "https://api.xiaomimimo.com/v1",
        "model": "mimo-v2.6-pro", "api_key": "k"}
CUSTOM = {"provider": "custom", "base_url": "https://my-gateway.local/v1",
          "model": "whatever", "api_key": "k"}


def _reply(text):
    payload = {"choices": [{"message": {"content": text},
                            "finish_reason": "stop"}], "usage": {}}
    return io.BytesIO(json.dumps(payload).encode("utf-8"))


class EnsureJsonWordTest(unittest.TestCase):
    def test_appends_note_when_no_json_word(self):
        msgs = [{"role": "system", "content": "你是评审。"},
                {"role": "user", "content": "看看这一章。"}]
        out = reports._ensure_json_word(msgs)
        self.assertIn("json", out[0]["content"].lower())
        self.assertEqual(msgs[0]["content"], "你是评审。", "别改调用方的列表")

    def test_keeps_messages_when_word_present(self):
        msgs = [{"role": "system", "content": "只输出 JSON 对象"}]
        self.assertIs(reports._ensure_json_word(msgs), msgs)

    def test_adds_system_message_when_none(self):
        out = reports._ensure_json_word([{"role": "user", "content": "给数据"}])
        self.assertEqual(out[-1]["role"], "system")
        self.assertIn("json", out[-1]["content"].lower())

    def test_request_carries_the_word(self):
        seen = {}

        def fake_urlopen(req, timeout=None):
            seen.update(json.loads(req.data.decode("utf-8")))
            return _reply('{"ok":true}')

        with mock.patch.object(reports.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            reports.llm_call([{"role": "user", "content": "给我一个对象"}], MIMO,
                             json_mode=True)
        joined = " ".join(str(m.get("content")) for m in seen["messages"])
        self.assertIn("json", joined.lower(), "DeepSeek 要求 prompt 含 json 字样")


class EmptyContentTest(unittest.TestCase):
    def test_empty_json_output_retries_without_json_mode(self):
        """JSON Output 返回空 content（官方已知问题）→ 去掉 JSON 模式重试。"""
        calls = []

        def fake_urlopen(req, timeout=None):
            body = json.loads(req.data.decode("utf-8"))
            calls.append(body)
            if "response_format" in body:
                # 空 content：JSON 模式下确实会遇到
                return _reply("")
            return _reply('{"ok":true}')

        with mock.patch.object(reports.urllib.request, "urlopen",
                               side_effect=fake_urlopen):
            text, err = reports.llm_call(
                [{"role": "user", "content": "只输出 json"}], MIMO,
                json_mode=True)
        self.assertIsNone(err)
        self.assertEqual(text, '{"ok":true}')
        self.assertIn("response_format", calls[0])
        self.assertNotIn("response_format", calls[-1], "重试时不该再带")


class ValidateJsonTest(unittest.TestCase):
    SCHEMA = {"type": "object", "required": ["summary"],
              "properties": {"summary": {"type": "string"}}}

    def test_ok(self):
        self.assertEqual(reports.validate_json({"summary": "摘要"}, self.SCHEMA), "")

    def test_missing_field(self):
        self.assertIn("summary",
                      reports.validate_json({"timeline": "x"}, self.SCHEMA))

    def test_wrong_type(self):
        self.assertTrue(reports.validate_json({"summary": 3}, self.SCHEMA))

    def test_no_schema_means_no_opinion(self):
        self.assertEqual(reports.validate_json({"any": 1}, {}), "")

    def test_builtin_subset_enums_and_items(self):
        schema = {"type": "array", "items": {"type": "object", "required": ["t"],
                                             "properties": {"t": {"enum": ["a", "b"]}}}}
        self.assertEqual(reports.validate_json([{"t": "a"}], schema), "")
        self.assertTrue(reports.validate_json([{"t": "z"}], schema))

    def test_action_schema_lookup(self):
        self.assertTrue(reports.json_schema_for("review").get("required"))
        self.assertTrue(reports.json_schema_for("archive").get("required"))
        self.assertEqual(reports.json_schema_for("不存在的动作"), {})

    @unittest.skipUnless(reports._jsonschema is not None,
                         "本机没装 jsonschema（走内置子集，功能仍可用）")
    def test_jsonschema_path_is_used_when_installed(self):
        bad = reports.validate_json({"summary": 3}, self.SCHEMA)
        self.assertTrue(bad)


if __name__ == "__main__":
    unittest.main()
