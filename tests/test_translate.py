"""AI 翻译：提示词拼装 / 目标语种解析 / 场景契约 / API。

LLM 调用一律打桩（mock vigil.reports.llm_call）——单测不发真网络请求。
"""
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.settings_contract import ai_scene_settings
from vigil.storage import Storage
from vigil import translate as tr
from vigil.translate import (
    MAX_INPUT_CHARS, build_messages, target_instruction, translate_text, translate_segments)


class PromptBuildTest(unittest.TestCase):
    def test_target_instruction(self):
        self.assertIn("中文", target_instruction("zh"))
        self.assertIn("英文", target_instruction("en"))
        self.assertIn("中文就翻成英文", target_instruction("auto"))
        self.assertIn("中文就翻成英文", target_instruction(""))    # 空 = auto

    def test_system_rules_and_extra(self):
        msgs = build_messages("hello", "zh", system_extra="保留产品名")
        self.assertEqual([m["role"] for m in msgs], ["system", "user"])
        self.assertIn("只输出译文本身", msgs[0]["content"])
        self.assertIn("保留产品名", msgs[0]["content"])
        self.assertIn("译成中文", msgs[1]["content"])
        self.assertIn("hello", msgs[1]["content"])

    def test_system_extra_absent_when_empty(self):
        msgs = build_messages("hello", "auto", system_extra="  ")
        self.assertEqual(msgs[0]["content"].count("\n"), 0)


class TranslateTextTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")

    def tearDown(self):
        self.storage.close()

    def _cfg(self, **kw):
        self.storage.set_setting("llm", {"connections": [dict(
            {"id": "c1", "name": "x", "provider": "openai",
             "base_url": "https://x/v1", "api_key": "sk-t", "model": "m"}, **kw)],
            "default_id": "c1"})

    def test_no_connection_is_explicit_error(self):
        out, err = translate_text(self.storage, "hello")
        self.assertIsNone(out)
        self.assertIn("连接", err)

    def test_segments_use_scene_and_preserve_ids(self):
        self._cfg()
        self.storage.set_setting("ai", {"translate": {"target_lang": "zh"}})
        with mock.patch("vigil.reports.llm_call", return_value=('[{"id":0,"text":"你好"}]', None)) as call:
            result, error = translate_segments(self.storage, ["hello"])
        self.assertIsNone(error)
        self.assertIn('"id": 0', call.call_args.args[0][1]["content"])
        self.assertIn("译成中文", call.call_args.args[0][1]["content"])
        self.assertIn("你好", result)

    def test_thinking_default_off_and_scene_override_for_both_paths(self):
        self._cfg(thinking="on")
        for mode, expected in ((None, False), ("on", True), ("off", False)):
            if mode is not None:
                self.storage.set_setting("ai", {"translate": {"thinking": mode}})
            with mock.patch("vigil.reports.llm_call", return_value=("译文", None)) as call:
                translate_text(self.storage, "hello")
                self.assertIs(call.call_args.args[1]["thinking"], expected)
                translate_segments(self.storage, ["hello"])
                self.assertIs(call.call_args.args[1]["thinking"], expected)

    def test_empty_and_too_long_rejected(self):
        self._cfg()
        self.assertIn("没有可翻译", translate_text(self.storage, "  ")[1])
        self.assertIn("文字太长",
                      translate_text(self.storage, "x" * (MAX_INPUT_CHARS + 1))[1])

    def test_llm_called_with_scene_and_defaults(self):
        self._cfg()
        with mock.patch("vigil.reports.llm_call",
                        return_value=("你好", None)) as m:
            out, err = translate_text(self.storage, "hello")
        self.assertEqual(out, "你好")
        self.assertIsNone(err)
        messages, cfg = m.call_args.args
        self.assertIn("中文就翻成英文", messages[1]["content"])   # auto：非中文→中文
        self.assertEqual(cfg["model"], "m")
        self.assertEqual(m.call_args.kwargs.get("temperature"), 0.2)
        self.assertEqual(m.call_args.kwargs.get("max_tokens"), 4000)

    def test_scene_target_lang_and_override(self):
        self._cfg()
        self.storage.set_setting(
            "ai", {"translate": {"target_lang": "en", "temperature": 0.5}})
        with mock.patch("vigil.reports.llm_call",
                        return_value=("hi", None)) as m:
            translate_text(self.storage, "你好")
        self.assertIn("译成英文", m.call_args.args[0][1]["content"])
        self.assertEqual(m.call_args.kwargs.get("temperature"), 0.5)
        # 显式 target 覆盖场景设置
        with mock.patch("vigil.reports.llm_call",
                        return_value=("你好", None)) as m2:
            translate_text(self.storage, "hi", target="zh")
        self.assertIn("译成中文", m2.call_args.args[0][1]["content"])

    def test_llm_error_surfaces(self):
        self._cfg()
        with mock.patch("vigil.reports.llm_call",
                        return_value=(None, "boom")):
            out, err = translate_text(self.storage, "hello")
        self.assertIsNone(out)
        self.assertIn("翻译失败", err)

    def test_scene_roundtrip_target_lang(self):
        """保存落库 → ai_scene_settings 读回；非法值回落 auto（不静默成别的语种）。"""
        self.storage.set_setting("ai", {"translate": {"target_lang": "zzz"}})
        self.assertEqual(ai_scene_settings(self.storage, "translate")["target_lang"],
                         "auto")


class TranslateApiTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8687)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def test_thinking_setting_roundtrip(self):
        for requested, expected in (("on", "on"), ("off", "off"), ("invalid", "off")):
            self.api._save_ai_settings({"translate": {"thinking": requested}})
            self.assertEqual(ai_scene_settings(self.storage, "translate")["thinking"], expected)

    def test_ocr_format_setting_roundtrip(self):
        self.api._save_ai_settings({"translate": {"ocr_format": True}})
        self.assertTrue(ai_scene_settings(self.storage, "translate")["ocr_format"])
        self.api._save_ai_settings({"translate": {"ocr_format": False}})
        self.assertFalse(ai_scene_settings(self.storage, "translate")["ocr_format"])

    def test_route_registered(self):
        import inspect
        from vigil import api
        self.assertIn("^/api/ocr/translate$",
                      inspect.getsource(api.Api.__init__))

    def test_translate_endpoint(self):
        self.storage.set_setting("llm", {"connections": [{
            "id": "c1", "name": "x", "provider": "openai",
            "base_url": "https://x/v1", "api_key": "sk-t", "model": "m"}],
            "default_id": "c1"})
        with mock.patch("vigil.reports.llm_call",
                        return_value=("你好世界", None)):
            code, body = self.api.handle(
                "POST", "/api/ocr/translate", {}, {"text": "hello world"})
        self.assertEqual(code, 200)
        self.assertEqual(body["translation"], "你好世界")

    def test_translate_endpoint_reports_error(self):
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/ocr/translate", {}, {"text": "hi"})

    def test_engine_and_providers_roundtrip(self):
        self.api._save_ai_settings({
            "translate": {
                "engine": "baidu",
                "providers": {
                    "baidu": {"app_id": "123", "secret_key": "sec"},
                    "google": {"api_key": "gk"},
                },
            }
        })
        sc = ai_scene_settings(self.storage, "translate")
        self.assertEqual(sc["engine"], "baidu")
        self.assertEqual(sc["providers"]["baidu"]["app_id"], "123")
        self.assertEqual(sc["providers"]["google"]["api_key"], "gk")
        self.assertEqual(tr.active_engine_label(self.storage), "百度翻译")

    def test_needs_translation_filters_numbers_and_units(self):
        self.assertFalse(tr.needs_translation("12345"))
        self.assertFalse(tr.needs_translation("46s"))
        self.assertFalse(tr.needs_translation("232px"))
        self.assertFalse(tr.needs_translation("100%"))
        self.assertTrue(tr.needs_translation("工作了 46s"))
        self.assertTrue(tr.needs_translation("Save PNG"))

    def test_baidu_handles_merged_lines_and_fallback(self):
        creds = {"app_id": "123", "secret_key": "sec"}
        # 情况 1：合并为 1 条但 dst 内含 \n
        with mock.patch.object(tr, "_http_post_form", return_value={
            "trans_result": [{"dst": "第一行\n第二行\n第三行"}],
        }) as m_post:
            out = tr._translate_baidu(["line 1", "line 2", "line 3"], "zh", creds)
            self.assertEqual(out, ["第一行", "第二行", "第三行"])
            self.assertEqual(m_post.call_count, 1)

        # 情况 2：批量返回 1/3 且无 \n，自动降级逐条翻译
        replies = [
            {"trans_result": [{"dst": "被合并的一整段"}]},
            {"trans_result": [{"dst": "甲"}]},
            {"trans_result": [{"dst": "乙"}]},
            {"trans_result": [{"dst": "丙"}]},
        ]
        with mock.patch.object(tr, "_http_post_form", side_effect=replies) as m_post:
            out = tr._translate_baidu(["a", "b", "c"], "zh", creds)
            self.assertEqual(out, ["甲", "乙", "丙"])
            self.assertEqual(m_post.call_count, 4)

    def test_translate_segments_provider_and_cache(self):
        import json
        tr._CACHE.clear()
        self.api._save_ai_settings({
            "translate": {
                "engine": "tencent",
                "target_lang": "zh",
                "providers": {"tencent": {"secret_id": "id", "secret_key": "key"}},
            }
        })
        calls = []

        def fake_tencent(texts, target, creds):
            calls.append((list(texts), target))
            return [f"译:{t}" for t in texts]

        with mock.patch.dict(tr._PROVIDER_DISPATCH, {"tencent": fake_tencent}):
            raw1, err1 = tr.translate_segments(self.storage, ["Hello", "42", "World"])
            raw2, err2 = tr.translate_segments(self.storage, ["Hello", "42", "World"])
        self.assertIsNone(err1)
        self.assertIsNone(err2)
        self.assertEqual(len(calls), 1)  # 第二次命中缓存
        parsed = json.loads(raw1)
        self.assertEqual([x["text"] for x in parsed], ["译:Hello", "42", "译:World"])


if __name__ == "__main__":
    unittest.main()
