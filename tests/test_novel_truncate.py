"""截断检测 + 自动续写：被输出上限截断的半章不能静默当完整稿落库。

覆盖：
1. `reports._note_llm_meta` 正确回填 finish_reason / truncated / usage；
2. `novels_flow.invoke` 把 truncated 透给调用方；
3. `run_chapter_flow` 收到截断 → 自动续写并按「末尾是否句末标点」判定补齐；
   补不齐 → 记一条 truncated issue（界面可见），而不是假装成功。
"""
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.novels import flow as novels_flow
from vigil import reports
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


def _seed_book(storage):
    novel = storage.add_novel(title="糖砂与灶台")
    ch = storage.add_chapter(novel["uid"], title="第1章 灶台")
    storage.update_chapter(
        ch["id"], body="",
        card={"outline": "开头", "conflict": "缺糖", "characters": ["Rookie"],
              "target_words": 3000})
    return novel["uid"], ch["id"]


class LlmMetaTest(unittest.TestCase):
    def test_note_llm_meta_marks_truncation(self):
        meta = {}
        reports._note_llm_meta(meta, {"finish_reason": "length"},
                               {"usage": {"total_tokens": 12}})
        self.assertTrue(meta["truncated"])
        self.assertEqual(meta["finish_reason"], "length")
        self.assertEqual(meta["usage"]["total_tokens"], 12)

    def test_note_llm_meta_normal_stop(self):
        meta = {}
        reports._note_llm_meta(meta, {"finish_reason": "stop"}, None)
        self.assertFalse(meta["truncated"])

    def test_note_llm_meta_without_meta_is_noop(self):
        reports._note_llm_meta(None, {"finish_reason": "length"}, None)  # 不炸


class InvokeMetaTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.uid, self.cid = _seed_book(self.storage)

    def tearDown(self):
        self.storage.close()

    def test_invoke_propagates_truncated(self):
        def fake_llm(_messages, _cfg, **kw):
            kw["meta"]["truncated"] = True
            kw["meta"]["finish_reason"] = "length"
            return "半章正文", "", None      # (正文, 思考, 错误)

        with mock.patch.object(reports, "llm_call_stream", fake_llm):
            text, err, meta = novels_flow.invoke(
                self.storage, self.uid, self.cid, "gen_chapter",
                {"api_key": "k"}, {"tools_enabled": False},
                use_tools=False, on_delta=lambda *a: None)
        self.assertEqual(text, "半章正文")
        self.assertIsNone(err)
        self.assertTrue(meta["truncated"])


class FlowTruncationTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   threading.Event())
        self.uid, self.cid = _seed_book(self.storage)
        self.issues = []
        outer = self

        class _Rep(novels_flow.FlowReporter):
            def issue(self, item):
                outer.issues.append(item)

        self.rep = _Rep()

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def _run(self, gen_text, cont_text, truncated=True):
        """gen_chapter 第一次返回 gen_text（可截断），continue 返回 cont_text。"""
        calls = []

        def fake_invoke(_storage, _uid, _cid, action, _cfg, _scene, **kw):
            calls.append(action)
            if action == "gen_chapter":
                meta = {"truncated": truncated, "finish_reason":
                        "length" if truncated else "stop"}
                return gen_text, None, meta
            if action == "continue":
                return cont_text, None, {}
            if action == "archive":
                # 存档要给出可解析的 JSON：空串会被认定为「存档降级」并记问题
                return ('{"summary":"摘要：糖浆熬好了。","timeline":"第1天"}',
                        None, {})
            return "", None, {}

        with mock.patch.object(novels_flow, "invoke", fake_invoke):
            out = novels_flow.run_chapter_flow(
                self.storage, self.uid, self.cid, {"api_key": "k"},
                {"tools_enabled": False, "auto_polish": False},
                reporter=self.rep, auto_review=False)
        return out, calls

    def test_truncated_body_is_completed_and_merged(self):
        head = "他掀开锅盖，蒸汽扑了满脸，糖已经化了一半。" * 6
        tail = ("他把火关小，盯着锅底那层琥珀色的糖浆慢慢鼓起来，"
                "等最后一点稠意挂上勺背，才把锅端下来，稳稳放回灶台。") * 3
        _out, calls = self._run(head, tail)
        body = (self.storage.get_chapter(self.cid) or {}).get("body") or ""
        self.assertIn("他掀开锅盖", body)
        self.assertIn("挂上勺背", body)          # 续稿拼上了
        self.assertIn("continue", calls)          # 自动续写确实发生
        self.assertEqual(self.issues, [])         # 补齐了就不报缺口

    def test_truncated_with_meta_tail_keeps_continuation(self):
        """半稿带【本章存档…】元尾巴：续稿要拼进正文、不报假 concurrent_edit。

        库写值是 strip 元尾巴之后的，旧代码 live["mine"] 记 strip 前的原文 →
        终稿闸 cur != live["mine"] 恒不相等 → 误判「被外部改动」，
        _continue_truncated 拼好的续稿整个被丢掉。"""
        head = ("他掀开锅盖，蒸汽扑了满脸，糖已经化了一半。" * 6
                + "\n【本章存档】糖浆熬好了，灶台擦过了。")
        tail = ("他把火关小，盯着锅底那层琥珀色的糖浆慢慢鼓起来，"
                "等最后一点稠意挂上勺背，才把锅端下来，稳稳放回灶台。") * 3
        _out, _calls = self._run(head, tail)
        body = (self.storage.get_chapter(self.cid) or {}).get("body") or ""
        self.assertIn("挂上勺背", body, "合格续稿不许被丢")
        self.assertNotIn("【本章存档", body, "元尾巴不许进正文")
        self.assertFalse(any(i.get("type") == "concurrent_edit"
                             for i in self.issues), self.issues)
        self.assertFalse(any(i.get("type") == "truncated" for i in self.issues))

    def test_unresolved_truncation_records_issue(self):
        head = "他掀开锅盖，蒸汽扑了满脸" * 8
        _out, _calls = self._run(head, "太短")     # 续稿太短：不拼、报缺口
        self.assertTrue(any(i.get("type") == "truncated" for i in self.issues))
        body = (self.storage.get_chapter(self.cid) or {}).get("body") or ""
        self.assertIn("他掀开锅盖", body)           # 已有部分仍然保留

    def test_rewrite_like_continuation_is_rejected(self):
        head = "他掀开锅盖，蒸汽扑了满脸" * 8
        _out, _calls = self._run(head, head + "后来他把锅端下来，安稳地放回灶上。")
        self.assertTrue(any(i.get("type") == "truncated" for i in self.issues))

    def test_completion_without_final_punctuation_still_flagged(self):
        head = "他掀开锅盖，蒸汽扑了满脸" * 8
        # 续稿够长、不是重写，但结尾没有句末标点 → 判定仍未补齐
        _out, _calls = self._run(head, "他把火关小，等着最后一点糖浆挂上勺背" * 6)
        self.assertTrue(any(i.get("type") == "truncated" for i in self.issues))

    def test_normal_stop_does_not_continue(self):
        text = "他掀开锅盖，蒸汽扑了满脸，糖已经化了一半。" * 6
        _out, calls = self._run(text, "", truncated=False)
        self.assertNotIn("continue", calls)
        self.assertEqual(self.issues, [])


if __name__ == "__main__":
    unittest.main()
