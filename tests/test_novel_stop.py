"""手动停止：停下不等于丢弃——已写出的正文进历史，下一句「继续」能接着写。

覆盖两个易错点：
1. 被停止时模型输出可能是**半截 JSON**，绝不能原样当回复存进历史
   （用户会看到一堆括号，下次「继续」时模型也读不懂上文）；
2. 停止要在回复里明确写清「接着说继续」，否则用户不知道还能接着来。
"""
import unittest
from unittest import mock

from vigil.novels import agent as na
from vigil.novels import flow as novels_flow
from vigil.novels import session as ns
from vigil import reports
from vigil.storage import Storage


class SessionStopTest(unittest.TestCase):

    def setUp(self):
        self.storage = Storage(":memory:")
        self.novel = self.storage.add_novel(title="糖砂与灶台")
        self.sess = self.storage.add_session(self.novel["uid"], title="主会话")

    def _run(self, out):
        with mock.patch("vigil.novels.agent.run_tool_loop", return_value=out):
            return ns.run_session_turn(
                self.storage, self.novel["uid"], self.sess["id"],
                "继续写第 4 章", {"api_key": "k", "model": "m"}, {})

    def test_stopped_partial_json_is_salvaged(self):
        r = self._run({"text": '{"reply":"写到一半，雨还没停',
                       "stopped": True, "events": [], "thinking": []})
        self.assertIn("写到一半", r["reply"])
        self.assertNotIn('{"reply"', r["reply"])      # 原始 JSON 不进历史
        self.assertIn("继续", r["reply"])             # 明确告诉用户能接着写
        rows = self.storage.list_session_msgs(self.sess["id"])
        self.assertEqual(rows[-1]["role"], "assistant")
        self.assertIn("写到一半", rows[-1]["content"])
        self.assertNotIn('{"reply"', rows[-1]["content"])

    def test_stop_note_without_model_reply(self):
        r = self._run({"text": "", "stopped": True, "events": [], "thinking": []})
        self.assertIn("继续", r["reply"])

    def test_normal_reply_untouched(self):
        r = self._run({"text": '{"reply":"写好了","actions":[]}',
                       "stopped": False, "events": [], "thinking": []})
        self.assertEqual(r["reply"], "写好了")
        self.assertNotIn("继续", r["reply"])

    def test_plain_text_reply_kept(self):
        r = self._run({"text": "他关掉火，先把汤端到窗边。",
                       "stopped": False, "events": [], "thinking": []})
        self.assertEqual(r["reply"], "他关掉火，先把汤端到窗边。")


class StopPropagationTest(unittest.TestCase):
    """停止必须能进到 heavy 工具内部：否则点「停止」= 等整章闭环（6-10 次调用）跑完。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.novel = self.storage.add_novel(title="糖砂与灶台")
        self.ch = self.storage.add_chapter(self.novel["uid"], title="第1章 灶台")

    def tearDown(self):
        self.storage.close()

    def _ctx(self, should_stop=None):
        return na.ToolContext(storage=self.storage, novel_uid=self.novel["uid"],
                              chapter_id=self.ch["id"], cfg={"api_key": "k"},
                              should_stop=should_stop)

    def test_reporter_follows_stop_flag(self):
        flag = {"stop": False}
        rep = na._stopper_reporter(novels_flow, lambda: flag["stop"])
        self.assertFalse(rep.stopped())
        flag["stop"] = True
        self.assertTrue(rep.stopped())      # 每次问一次，不是快照

    def test_reporter_survives_broken_hook(self):
        def boom():
            raise RuntimeError("旗子坏了")
        rep = na._stopper_reporter(novels_flow, boom)
        self.assertFalse(rep.stopped())     # 停止判定不能反过来炸掉生成

    def test_generate_chapter_tool_hands_over_stop_reporter(self):
        seen = {}

        def fake_flow(_s, _u, _c, _cfg, _scene, **kw):
            seen.update(kw)
            return {"ok": True, "body": "", "issues": []}

        ctx = self._ctx(lambda: True)
        with mock.patch.object(novels_flow, "run_chapter_flow", fake_flow):
            na._t_generate_chapter(ctx, chapter_id=self.ch["id"])
        self.assertTrue(seen["reporter"].stopped())

    def test_run_and_audit_forwards_should_stop(self):
        seen = {}

        def fake_action(_s, _u, _kind, _args, _cfg, **kw):
            seen.update(kw)
            return {"ok": True, "summary": "ok"}

        flag = {"stop": True}
        ctx = self._ctx(lambda: flag["stop"])
        with mock.patch.object(novels_flow, "run_generation_action",
                               fake_action):
            na._run_and_audit(ctx, "review_chapter", "review_chapter", {})
        self.assertIs(seen["should_stop"], ctx.should_stop)

    def test_apply_action_hands_over_stop_hook(self):
        """apply_action 也要把 ctx.should_stop 交给 _do_action（对照 _run_and_audit）。"""
        seen = {}

        def fake_do(_st, _uid, _act, _cfg, _scene, logs, should_stop=None):
            seen["hook"] = should_stop
            return True

        ctx = self._ctx(lambda: True)
        with mock.patch.object(ns, "_do_action", fake_do):
            na._t_apply_action(ctx, kind="write_chapter",
                               chapter_id=self.ch["id"], prompt="写一章")
        self.assertIs(seen["hook"], ctx.should_stop)

    def test_apply_action_aborts_when_hook_set(self):
        """钩子置位后动作中止：不再发起任何 LLM 调用（动作边界收尾）。"""
        ctx = self._ctx(lambda: True)
        with mock.patch("vigil.reports.llm_call") as llm, \
             mock.patch("vigil.reports.llm_call_stream") as stream:
            r = na._t_apply_action(ctx, kind="write_chapter",
                                   chapter_id=self.ch["id"], prompt="写一章")
        self.assertFalse(r["ok"])
        self.assertIn("停止", r["summary"])
        llm.assert_not_called()
        stream.assert_not_called()

    def test_stopped_mid_action_skips_trailing_review(self):
        """动作中途点停止：正文照落（停止不是丢弃），但不再补终审。"""
        flag = {"stop": False}
        calls = []

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            calls.append(messages[-1]["content"][:10])
            flag["stop"] = True      # 写正文那次返回后用户点了停止
            return ("他关掉火，先把汤端到窗边。" * 20, None)

        ctx = self._ctx(lambda: flag["stop"])
        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = na._t_apply_action(ctx, kind="write_chapter",
                                   chapter_id=self.ch["id"], prompt="写一章")
        self.assertTrue(r["ok"], r)
        self.assertIn("终审未执行", r["summary"])
        self.assertEqual(len(calls), 1, "终审那次不该再发出去")
        body = (self.storage.get_chapter(self.ch["id"]) or {}).get("body") or ""
        self.assertIn("他关掉火", body, "已写入的正文必须保留")

    def test_tool_loop_injects_hook_into_ctx(self):
        """工具循环要把 should_stop 塞进 ctx，工具才查得到。"""
        captured = {}

        def probe(ctx, **_):
            captured["hook"] = ctx.should_stop
            return {"ok": True, "note": "probe"}

        na.TOOL_REGISTRY["_probe_stop"] = na.Tool(
            name="_probe_stop", description="探针",
            parameters={"type": "object", "properties": {}},
            roles=frozenset({"session"}), handler=probe)
        calls = {"n": 0}

        def fake_turn(*_a, **_kw):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"role": "assistant", "content": "", "tool_calls": [
                    {"id": "c1", "type": "function",
                     "function": {"name": "_probe_stop", "arguments": "{}"}}]}, None
            return {"role": "assistant",
                    "content": '{"reply":"done","actions":[]}',
                    "tool_calls": []}, None

        flag = {"stop": False}
        ctx = self._ctx()
        try:
            with mock.patch.object(reports, "llm_tool_turn",
                                   side_effect=fake_turn):
                na.run_tool_loop(
                    ctx, "session", [{"role": "user", "content": "写吧"}],
                    {"api_key": "k"}, should_stop=lambda: flag["stop"])
        finally:
            na.TOOL_REGISTRY.pop("_probe_stop", None)
        self.assertTrue(callable(captured["hook"]))
        self.assertFalse(captured["hook"]())
        flag["stop"] = True
        self.assertTrue(captured["hook"]())


if __name__ == "__main__":
    unittest.main()
