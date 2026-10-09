"""工具调用智能体测试：注册表/循环/预算/幂等/写审计回滚/确定性体检。

LLM 全部 mock（reports.llm_tool_turn / llm_call），工具层跑真实存储。
"""
import json
import tempfile
import unittest
from unittest import mock
import os

from vigil import novels_agent as na
from vigil.storage import Storage


class AgentBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.tmp, "t.db"))
        self.uid = self.storage.add_novel(title="测试书")["uid"]
        self.ch = self.storage.add_chapter(self.uid, title="第一章", outline="开局")
        self.storage.add_bible(
            self.uid, "character", name="林昭", content="主角，外卖员",
            extras={"state": "刚接单", "role": "主角", "aliases": ["小昭"]})
        body = "林昭在凌晨两点的写字楼下等单。" * 8 + "\n他看见了一个熟悉的身影。"
        self.storage.update_chapter(self.ch["id"], body=body)
        self.ctx = na.ToolContext(storage=self.storage, novel_uid=self.uid,
                                  chapter_id=self.ch["id"], run_id="run1",
                                  cfg={"api_key": "k", "model": "m"})

    def tearDown(self):
        self.storage.close()

    def call(self, tool_name, tc_id=None, **args):
        tc = {"id": tc_id or f"tc-{tool_name}",
              "function": {"name": tool_name,
                           "arguments": json.dumps(args, ensure_ascii=False)}}
        return na.dispatch(self.ctx, tc, {}, {})


class RegistryTest(AgentBase):
    def test_role_visibility(self):
        writer = {t["function"]["name"] for t in na.visible_tools_schema("writer")}
        critic = {t["function"]["name"] for t in na.visible_tools_schema("critic")}
        researcher = {t["function"]["name"]
                      for t in na.visible_tools_schema("researcher")}
        self.assertIn("get_character", writer)
        self.assertNotIn("web_search", writer)          # 写手无联网
        self.assertIn("full_text_search", critic)
        self.assertIn("run_quality_checks", critic)
        self.assertNotIn("update_character_state", critic)   # 评审无写权限
        self.assertIn("web_search", researcher)
        self.assertIn("edit_text", writer)
        self.assertIn("revise_passage", writer)
        self.assertNotIn("edit_text", critic)               # 手术刀仅写手

    def test_unknown_tool_and_bad_args(self):
        r = na.dispatch(self.ctx, {"id": "x", "function": {"name": "nope",
                                                            "arguments": "{}"}},
                        {}, {})
        self.assertFalse(r["ok"])
        r = na.dispatch(self.ctx,
                        {"id": "y", "function": {"name": "get_chapter_text",
                                                  "arguments": "{bad"}},
                        {}, {})
        self.assertFalse(r["ok"])

    def test_action_kind_is_not_a_tool(self):
        """会话动作名（gen_bible 等）被误当工具时，错误里要指回 actions。"""
        r = na.dispatch(self.ctx, {"id": "z", "function": {
            "name": "gen_bible", "arguments": '{"prompt":"x"}'}}, {}, {})
        self.assertFalse(r["ok"])
        self.assertIn("未知工具", r["error"])
        self.assertIn("actions", r["error"])


class ReadToolsTest(AgentBase):
    def test_character_alias_and_missing(self):
        r = self.call("get_character", name="小昭")
        self.assertTrue(r["ok"])
        self.assertEqual(r["character"]["state"], "刚接单")
        self.assertFalse(self.call("get_character", name="路人甲")["ok"])

    def test_chapter_text_slice_and_search(self):
        r = self.call("get_chapter_text", chapter_id=self.ch["id"],
                      offset=0, length=50)
        self.assertTrue(r["ok"])
        self.assertTrue(r["has_more"])
        self.assertEqual(r["returned"], 50)
        hits = self.call("full_text_search", query="凌晨")["results"]
        self.assertTrue(hits)
        self.assertEqual(hits[0]["chapter_id"], self.ch["id"])

    def test_quality_checks_short_body(self):
        r = self.call("run_quality_checks", chapter_id=self.ch["id"])
        # 正文 150+ 字、无目标字数：长短/黑名单都干净
        types = [i["type"] for i in r["issues"]]
        self.assertNotIn("ai_cliche", types)
        # 字数目标存在时 ±10% 校验
        self.storage.update_chapter(self.ch["id"],
                                    card={"target_words": 10000})
        r2 = self.call("run_quality_checks", chapter_id=self.ch["id"])
        self.assertFalse(r2["ok"])
        self.assertTrue(any("字数" in i["detail"] for i in r2["issues"]))


class WriteToolsTest(AgentBase):
    def test_register_foreshadow_and_audit(self):
        r = self.call("register_foreshadow", name="神秘身影",
                      content="尾随者", strength=6)
        self.assertTrue(r["ok"])
        self.assertEqual(r["foreshadow"]["fb"], "FB01")
        writes = self.storage.list_tool_writes(self.uid)
        self.assertTrue(any(w["tool_name"] == "register_foreshadow"
                            for w in writes))

    def test_idempotent_by_tool_call_id(self):
        tc = {"id": "tc-fixed", "function": {
            "name": "write_key_fact",
            "arguments": json.dumps({"fact": "林昭在写字楼下等单"})}}
        r1 = na.dispatch(self.ctx, tc, {}, {})
        r2 = na.dispatch(self.ctx, tc, {}, {})
        self.assertTrue(r1["ok"])
        self.assertTrue(r2.get("duplicate"))
        ch = self.storage.get_chapter(self.ch["id"])
        self.assertEqual(len(ch["facts"]), 1)

    def test_fate_level_change_refused(self):
        r = self.call("update_character_state", name="林昭", state="被车撞死了")
        self.assertFalse(r["ok"])
        self.assertTrue(r.get("needs_confirm"))
        self.assertIn("proposed", r)

    def test_revert_tool_writes(self):
        self.call("register_foreshadow", tc_id="tc-f1",
                  name="坑A", content="内容A")
        self.call("update_character_state", tc_id="tc-s1",
                  name="林昭", state="已上楼")
        self.call("upsert_lore", tc_id="tc-l1",
                  category="world", name="时间规则", content="线性推进")
        n = na.revert_tool_writes(self.storage, self.uid, self.ch["id"])
        self.assertGreaterEqual(n, 3)
        # 伏笔（新增）被删、人物态还原、设定还原/删除
        self.assertFalse(any(c["name"] == "坑A"
                             for c in self.storage.list_bible(self.uid, "foreshadow")))
        char = next(c for c in self.storage.list_bible(self.uid, "character")
                    if c["name"] == "林昭")
        self.assertEqual(char["extras"].get("state"), "刚接单")
        rows = self.storage.list_tool_writes(self.uid, status="applied")
        self.assertEqual([r for r in rows
                          if int(r.get("chapter_id") or 0) == self.ch["id"]], [])


class ToolLoopTest(AgentBase):
    def _loop(self, turn_fn, llm_fn, **kw):
        from vigil import reports
        with mock.patch.object(reports, "llm_tool_turn", side_effect=turn_fn), \
             mock.patch.object(reports, "llm_call", side_effect=llm_fn):
            return na.run_tool_loop(
                self.ctx, kw.pop("role", "writer"),
                [{"role": "user", "content": "u"}], {"api_key": "k"}, **kw)

    def test_no_tool_needed(self):
        out = self._loop(
            lambda m, c, **k: ({"role": "assistant", "content": "直接产出"},
                               None),
            lambda m, c, **k: ("不该调", None))
        self.assertEqual(out["text"], "直接产出")
        self.assertEqual(out["calls"], 0)
        self.assertFalse(out["degraded"])

    def test_must_tool_then_answer_with_cache(self):
        seq = iter([
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "t1", "type": "function",
                 "function": {"name": "get_character",
                              "arguments": json.dumps({"name": "林昭"})}},
                {"id": "t2", "type": "function",
                 "function": {"name": "get_character",
                              "arguments": json.dumps({"name": "林昭"})}}]},
            {"role": "assistant", "content": "带证据的产出", "tool_calls": []},
        ])
        out = self._loop(lambda m, c, **k: (next(seq), None),
                         lambda m, c, **k: ("不该调", None))
        self.assertEqual(out["text"], "带证据的产出")
        self.assertEqual(out["calls"], 1)   # 第二次命中缓存不计费
        self.assertTrue(out["events"][1]["cached"])

    def test_budget_cutoff_and_degrade(self):
        n = {"i": 0}

        def turn(m, c, **k):
            i = n["i"]; n["i"] += 1
            if i < 3:
                return {"role": "assistant", "content": "", "tool_calls": [
                    {"id": f"b{i}", "type": "function",
                     "function": {"name": "full_text_search",
                                  "arguments": json.dumps({"query": f"词{i}"})}}]}, None
            return {"role": "assistant", "content": "不该到这", "tool_calls": []}, None
        out = self._loop(turn, lambda m, c, **k: ("强制收尾", None),
                         max_calls=1, max_turns=4)
        self.assertEqual(out["calls"], 1)
        self.assertTrue(out["degraded"])
        self.assertFalse(out["events"][1]["ok"])
        self.assertIn("预算", json.dumps(out["events"][1], ensure_ascii=False))

    def test_tool_degrade_still_produces(self):
        def turn(m, c, **k):
            return {"role": "assistant", "content": "", "tool_calls": [
                {"id": "d1", "type": "function",
                 "function": {"name": "get_chapter_text",
                              "arguments": json.dumps({"chapter_id": 99999})}}]}, None
        # 永远要工具 → 轮次尽强制收尾
        out = self._loop(turn, lambda m, c, **k: ("降级产出", None),
                         max_calls=5, max_turns=2)
        self.assertEqual(out["text"], "降级产出")
        self.assertTrue(out["degraded"])
        self.assertFalse(out["events"][0]["ok"])   # 章节不存在 → 错误回填

    def test_fail_circuit_breaks_tool(self):
        cache, fails = {}, {}
        tc = {"id": "f1", "function": {"name": "get_chapter_text",
                                       "arguments": json.dumps({"chapter_id": 99999})}}
        for _ in range(na.FAIL_CIRCUIT):
            na.dispatch(self.ctx, tc, cache, fails)
            tc = {"id": f"f{_}", "function": dict(tc["function"])}
        r = na.dispatch(self.ctx, {"id": "f9", "function": dict(tc["function"])},
                        cache, fails)
        self.assertFalse(r["ok"])
        self.assertIn("禁用", r["error"])


class ToolTurnStreamTest(unittest.TestCase):
    """llm_tool_turn 流式解析：tool_calls 按 index 聚合片段、内容逐块回调。"""

    class _FakeResp:
        def __init__(self, lines):
            self.lines = lines

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def __iter__(self):
            return iter(self.lines)

    @staticmethod
    def _sse(obj):
        return ("data: " + json.dumps(obj, ensure_ascii=False)).encode("utf-8")

    def test_tool_call_fragments_merged(self):
        from vigil import reports
        lines = [
            self._sse({"choices": [{"delta": {"tool_calls": [{
                "index": 0, "id": "tc1",
                "function": {"name": "get_character",
                             "arguments": '{"na'}}]}}]}),
            self._sse({"choices": [{"delta": {"tool_calls": [{
                "index": 0,
                "function": {"arguments": 'me":"林昭"}'}}]}}]}),
            self._sse({"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}),
            b"data: [DONE]",
        ]
        with mock.patch.object(reports, "_open_chat",
                               return_value=self._FakeResp(lines)):
            msg, err = reports.llm_tool_turn(
                [{"role": "user", "content": "u"}],
                {"api_key": "k", "base_url": "https://x/v1", "model": "m"},
                tools=[{"type": "function", "function": {
                    "name": "get_character", "parameters": {}}}])
        self.assertIsNone(err)
        self.assertEqual(len(msg["tool_calls"]), 1)
        tc = msg["tool_calls"][0]
        self.assertEqual(tc["id"], "tc1")
        self.assertEqual(tc["function"]["name"], "get_character")
        self.assertEqual(json.loads(tc["function"]["arguments"]),
                         {"name": "林昭"})

    def test_content_stream_and_on_content(self):
        from vigil import reports
        got = []

        def cb(t):
            got.append(t)

        lines = [
            self._sse({"choices": [{"delta": {"content": "第一段。"}}]}),
            self._sse({"choices": [{"delta": {"content": "第二段。"}}]}),
            self._sse({"choices": [{"delta": {}, "finish_reason": "stop"}]}),
            b"data: [DONE]",
        ]
        with mock.patch.object(reports, "_open_chat",
                               return_value=self._FakeResp(lines)):
            msg, err = reports.llm_tool_turn(
                [{"role": "user", "content": "u"}],
                {"api_key": "k", "base_url": "https://x/v1", "model": "m"},
                tools=[{"type": "function", "function": {
                    "name": "t", "parameters": {}}}],
                on_content=cb)
        self.assertIsNone(err)
        self.assertEqual(msg["content"], "第一段。第二段。")
        self.assertEqual(got, ["第一段。", "第一段。第二段。"])


class SessionAgentTest(AgentBase):
    """会话智能体：reply+actions 解析、动作执行、消息持久化。"""

    def test_session_turn_executes_actions(self):
        from vigil import novels_session, reports
        sess = self.storage.add_session(self.uid, "主会话")
        turn_out = {"role": "assistant", "content": json.dumps({
            "reply": "好，先把总纲写上。",
            "actions": [
                {"kind": "set_synopsis", "synopsis": "总纲：林昭追查真相。"},
                {"kind": "search", "query": "凌晨"},
            ]}, ensure_ascii=False), "tool_calls": []}

        def fake_turn(messages, cfg, *, tools, temperature=None,
                      max_tokens=None, on_content=None):
            self.assertTrue(tools)      # session 角色应带只读工具
            return turn_out, None

        with mock.patch.object(reports, "llm_tool_turn", side_effect=fake_turn):
            out = novels_session.run_session_turn(
                self.storage, self.uid, sess["id"], "写总纲",
                {"api_key": "k"}, {})
        self.assertIn("总纲", out["reply"])
        self.assertIn("已更新", out["reply"])   # 动作摘要并入回复
        novel = self.storage.get_novel(self.uid)
        self.assertIn("林昭追查真相", novel["synopsis"])
        msgs = self.storage.list_session_msgs(sess["id"])
        self.assertEqual(msgs[-1]["role"], "assistant")
        self.assertTrue(any(e.get("name") == "set_synopsis"
                            for e in msgs[-1]["events"]))

    def test_session_volumes_actions_clamp_to_preset(self):
        """gen_volumes / set_volumes 落库前都按篇幅档位硬截断（短篇=1 卷）。"""
        from vigil import novels_session, reports
        self.storage.update_novel(self.uid, length_type="short")
        sess = self.storage.add_session(self.uid, "卷纲会话")
        over_plan = json.dumps({"volumes": [
            {"idx": 1, "title": "卷一", "summary": "开端"},
            {"idx": 2, "title": "卷二", "summary": "对抗"},
            {"idx": 3, "title": "卷三", "summary": "结局"}]}, ensure_ascii=False)

        def fake_llm(messages, cfg, temperature=None, max_tokens=None):
            return (over_plan, None)

        turn_out = {"role": "assistant", "content": json.dumps({
            "reply": "好，写卷纲。",
            "actions": [{"kind": "gen_volumes"}]}, ensure_ascii=False),
            "tool_calls": []}

        def fake_turn(messages, cfg, *, tools, temperature=None,
                      max_tokens=None, on_content=None):
            return turn_out, None

        with mock.patch.object(reports, "llm_tool_turn", side_effect=fake_turn), \
                mock.patch.object(reports, "llm_call", side_effect=fake_llm):
            out = novels_session.run_session_turn(
                self.storage, self.uid, sess["id"], "写卷纲",
                {"api_key": "k"}, {})
        novel = self.storage.get_novel(self.uid)
        self.assertEqual(len(novel["volumes"]), 1)   # 短篇硬闸：3 卷截成 1 卷
        self.assertIn("截断", out["reply"])           # 截断说明并进回复
        self.assertIn("结局", novel["volumes"][0]["summary"])  # 主线并入末卷

        # set_volumes（agent 直写）同口径
        turn_out2 = {"role": "assistant", "content": json.dumps({
            "reply": "好", "actions": [{"kind": "set_volumes", "volumes": [
                {"idx": 1, "title": "A", "summary": "a"},
                {"idx": 2, "title": "B", "summary": "b"}]}]},
            ensure_ascii=False), "tool_calls": []}

        def fake_turn2(messages, cfg, *, tools, temperature=None,
                       max_tokens=None, on_content=None):
            return turn_out2, None

        with mock.patch.object(reports, "llm_tool_turn", side_effect=fake_turn2):
            out2 = novels_session.run_session_turn(
                self.storage, self.uid, sess["id"], "改卷纲",
                {"api_key": "k"}, {})
        self.assertEqual(len(self.storage.get_novel(self.uid)["volumes"]), 1)
        self.assertIn("截断", out2["reply"])

    def test_resolve_chapter_by_number_and_empty(self):
        from vigil.novels_session import _resolve_chapter
        ch2 = self.storage.add_chapter(self.uid, title="第二章")
        r = _resolve_chapter(self.storage, self.uid, hint="改一下第二章")
        self.assertEqual(r["id"], ch2["id"])
        # 没指明 → 优先空章
        self.storage.update_chapter(self.ch["id"], body="正文" * 50)
        r2 = _resolve_chapter(self.storage, self.uid)
        self.assertEqual(r2["id"], ch2["id"])   # ch2 仍空


class BodySurgeryTest(AgentBase):
    """正文手术刀：唯一命中语义 / 审计回滚 / cheap 预算 / 润色只换引文。"""

    def test_edit_text_unique_hit(self):
        r = self.call("edit_text", old="熟悉的身影", new="熟悉的人影")
        self.assertTrue(r["ok"], r)
        body = self.storage.get_chapter(self.ch["id"])["body"]
        self.assertIn("熟悉的人影", body)
        self.assertNotIn("熟悉的身影", body)
        self.assertGreater(r["word_count"], 0)
        writes = self.storage.list_tool_writes(self.uid)
        self.assertTrue(any(w["tool_name"] == "edit_text"
                            and w["target_kind"] == "body" for w in writes))

    def test_edit_text_zero_and_multi_hit(self):
        r0 = self.call("edit_text", old="不存在的句子", new="x")
        self.assertFalse(r0["ok"])
        self.assertIn("未命中", r0["error"])
        multi = "等单。"
        n = (self.storage.get_chapter(self.ch["id"])["body"] or "").count(multi)
        self.assertGreater(n, 1)
        r1 = self.call("edit_text", old=multi, new="等活。")
        self.assertFalse(r1["ok"])
        self.assertIn("命中", r1["error"])

    def test_edit_text_replace_all(self):
        r = self.call("edit_text", old="等单", new="等活", replace_all=True)
        self.assertTrue(r["ok"], r)
        body = self.storage.get_chapter(self.ch["id"])["body"]
        self.assertNotIn("等单", body)
        self.assertIn("等活", body)

    def test_insert_and_delete(self):
        r = self.call("insert_text", anchor="熟悉的身影。",
                      text="（风很大）", where="before")
        self.assertTrue(r["ok"], r)
        body = self.storage.get_chapter(self.ch["id"])["body"]
        self.assertIn("（风很大）熟悉的身影。", body)
        r2 = self.call("delete_text", old="（风很大）")
        self.assertTrue(r2["ok"], r2)
        body = self.storage.get_chapter(self.ch["id"])["body"]
        self.assertNotIn("（风很大）", body)

    def test_set_body_needs_confirm(self):
        r = self.call("set_body", chapter_id=self.ch["id"], body="全新正文" * 20)
        self.assertFalse(r["ok"])
        self.assertTrue(r.get("needs_confirm"))
        self.assertIn("proposed", r)
        self.assertIn("等单", self.storage.get_chapter(self.ch["id"])["body"])
        r2 = self.call("set_body", chapter_id=self.ch["id"],
                       body="全新正文" * 20, confirm=True)
        self.assertTrue(r2["ok"], r2)
        self.assertIn("全新正文", self.storage.get_chapter(self.ch["id"])["body"])

    def test_revise_passage_only_replaces_quote(self):
        quote = "他看见了一个熟悉的身影。"
        before = self.storage.get_chapter(self.ch["id"])["body"]
        prefix, _sep, _suf = before.partition(quote)

        def fake_llm(messages, cfg, temperature=None, max_tokens=None):
            self.assertIn("更紧张", messages[-1]["content"])
            self.assertIn(quote, messages[-1]["content"])
            return ("他猛地撞见一道熟悉的人影。", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = self.call("revise_passage", quote=quote,
                          instruction="更紧张一点")
        self.assertTrue(r["ok"], r)
        after = self.storage.get_chapter(self.ch["id"])["body"]
        self.assertTrue(after.startswith(prefix))
        self.assertIn("他猛地撞见一道熟悉的人影。", after)
        self.assertNotIn(quote, after)
        # 引文之外逐字不动
        self.assertEqual(after[:len(prefix)], prefix)

    def test_revise_passage_requires_cfg(self):
        self.ctx.cfg = {}
        r = self.call("revise_passage", quote="熟悉的身影。", instruction="改")
        self.assertFalse(r["ok"])
        self.assertIn("API", r["error"])

    def test_revert_body_writes(self):
        self.call("edit_text", tc_id="tc-b1",
                  old="熟悉的身影", new="熟悉的人影")
        self.call("insert_text", tc_id="tc-b2",
                  anchor="熟悉的人影。", text="补一句。", where="after")
        n = na.revert_tool_writes(self.storage, self.uid, self.ch["id"])
        self.assertGreaterEqual(n, 2)
        body = self.storage.get_chapter(self.ch["id"])["body"]
        self.assertIn("熟悉的身影", body)
        self.assertNotIn("补一句。", body)

    def test_cheap_tools_do_not_burn_budget(self):
        # 正文里唯一命中的三段；max_calls=1 时 cheap 仍应全部执行
        olds = ["熟悉的身影。", "他看见了", "写字楼下等单。\n"]
        body = self.storage.get_chapter(self.ch["id"])["body"]
        for o in olds:
            if body.count(o) != 1:
                self.fail(f"测试片段须唯一命中: {o!r} count={body.count(o)}")

        turns = [{"role": "assistant", "content": "", "tool_calls": [
            {"id": f"e{i}", "type": "function",
             "function": {"name": "edit_text",
                          "arguments": json.dumps(
                              {"old": o, "new": f"N{i}"}, ensure_ascii=False)}}
            for i, o in enumerate(olds)]},
            {"role": "assistant", "content": "done", "tool_calls": []}]

        def fake_turn(messages, cfg, *, tools, temperature=None,
                      max_tokens=None, on_content=None):
            return turns.pop(0), None

        with mock.patch("vigil.reports.llm_tool_turn", side_effect=fake_turn), \
             mock.patch("vigil.reports.llm_call",
                        side_effect=lambda *a, **k: ("x", None)):
            out = na.run_tool_loop(self.ctx, "writer",
                                   [{"role": "user", "content": "u"}],
                                   {"api_key": "k"}, max_calls=1, max_turns=3)
        self.assertEqual(out["calls"], 0)   # cheap 不计费
        self.assertEqual(out["body_writes"], 3)
        self.assertFalse(out["degraded"])

    def test_idempotent_edit_by_tool_call_id(self):
        tc = {"id": "tc-edit-fixed", "function": {
            "name": "edit_text",
            "arguments": json.dumps({"old": "熟悉的身影", "new": "人影"})}}
        r1 = na.dispatch(self.ctx, tc, {}, {})
        r2 = na.dispatch(self.ctx, tc, {}, {})
        self.assertTrue(r1["ok"])
        self.assertTrue(r2.get("duplicate"))
        body = self.storage.get_chapter(self.ch["id"])["body"]
        self.assertEqual(body.count("人影"), 1)

    def test_audit_chapter_id_override(self):
        """改非 ctx.chapter_id 的章时，审计 chapter_id 必须跟真实章走。"""
        ch2 = self.storage.add_chapter(self.uid, title="第二章")
        self.storage.update_chapter(ch2["id"], body="第二章独特句子甲乙丙。")
        r = self.call("edit_text", chapter_id=ch2["id"],
                      old="独特句子甲乙丙", new="另一句")
        self.assertTrue(r["ok"], r)
        rows = [w for w in self.storage.list_tool_writes(self.uid)
                if w["tool_name"] == "edit_text"]
        self.assertTrue(rows)
        self.assertEqual(int(rows[0]["chapter_id"]), ch2["id"])
        n = na.revert_tool_writes(self.storage, self.uid, ch2["id"])
        self.assertGreaterEqual(n, 1)
        self.assertIn("独特句子甲乙丙",
                      self.storage.get_chapter(ch2["id"])["body"])

    def test_diff_hunk_minimal_change(self):
        before = "前面很多字" + "。" * 100 + "甲乙丙丁" + "。" * 100 + "尾巴"
        after = "前面很多字" + "。" * 100 + "甲乙丙" + "。" * 100 + "尾巴"
        h = na.diff_hunk(before, after)
        self.assertEqual(h["del"], "丁")
        self.assertEqual(h["ins"], "")
        self.assertTrue(h["prefix"].endswith("甲乙丙"))
        self.assertEqual(h["suffix"], "。" * 60)
        self.assertLessEqual(len(h["prefix"]), 60)
        self.assertLessEqual(len(h["suffix"]), 60)
        self.assertTrue(h["prefix_clipped"])
        self.assertTrue(h["suffix_clipped"])

    def test_revert_one_tool_write_lifo(self):
        """单条回滚：回到该条 before，其后所有 body 写一并作废。"""
        self.call("edit_text", tc_id="tc-L1", old="熟悉的身影", new="人影A")
        self.call("edit_text", tc_id="tc-L2", old="人影A", new="人影B")
        self.call("edit_text", tc_id="tc-L3", old="人影B", new="人影C")
        body3 = self.storage.get_chapter(self.ch["id"])["body"]
        self.assertIn("人影C", body3)
        # 撤中间一条：回到 L2 之前（= L1 之后），L2/L3 作废
        r = na.revert_one_tool_write(self.storage, self.uid, "tc-L2")
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["reverted"], 2)
        body = self.storage.get_chapter(self.ch["id"])["body"]
        self.assertIn("人影A", body)
        self.assertNotIn("人影C", body)
        # L1 仍 applied，L2/L3 已回滚
        st = {w["tool_call_id"]: w["status"]
              for w in self.storage.list_tool_writes(self.uid)}
        self.assertEqual(st["tc-L1"], "applied")
        self.assertEqual(st["tc-L2"], "reverted")
        self.assertEqual(st["tc-L3"], "reverted")

    def test_revert_one_missing_or_replayed(self):
        r = na.revert_one_tool_write(self.storage, self.uid, "nope")
        self.assertFalse(r["ok"])
        self.call("edit_text", tc_id="tc-R1", old="熟悉的身影", new="X")
        self.assertTrue(na.revert_one_tool_write(self.storage, self.uid,
                                                 "tc-R1")["ok"])
        r2 = na.revert_one_tool_write(self.storage, self.uid, "tc-R1")
        self.assertFalse(r2["ok"])
        self.assertIn("已回滚", r2["error"])


class SessionBodyActionTest(AgentBase):
    """会话动作：手术刀 kind 经 _do_action 落库并摘要。"""

    def test_edit_chapter_action(self):
        from vigil import novels_session as ns
        logs: list = []
        ns._do_action(self.storage, self.uid,
                      {"kind": "edit_chapter", "old": "熟悉的身影",
                       "new": "熟悉人影"},
                      {"api_key": "k"}, {}, logs)
        self.assertTrue(logs)
        self.assertIn("已改", logs[-1])
        self.assertIn("熟悉人影",
                      self.storage.get_chapter(self.ch["id"])["body"])

    def test_revise_passage_action(self):
        from vigil import novels_session as ns
        quote = "他看见了一个熟悉的身影。"
        logs: list = []

        def fake_llm(messages, cfg, temperature=None, max_tokens=None):
            return ("他瞥见一道人影。", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            ns._do_action(self.storage, self.uid,
                          {"kind": "revise_passage", "quote": quote,
                           "instruction": "更简短"},
                          {"api_key": "k"}, {}, logs)
        self.assertIn("已改", logs[-1])
        self.assertIn("他瞥见一道人影。",
                      self.storage.get_chapter(self.ch["id"])["body"])

    def test_session_turn_action_limits(self):
        """重活封顶 6、手术刀封顶 20，且互不挤占。"""
        from vigil import novels_session as ns, reports
        self.assertEqual(ns.MAX_ACTIONS, 6)
        self.assertEqual(ns.MAX_CHEAP_ACTIONS, 20)
        self.assertIn("edit_chapter", ns.CHEAP_ACTION_KINDS)
        self.assertNotIn("revise_passage", ns.CHEAP_ACTION_KINDS)

        sess = self.storage.add_session(self.uid, "限")
        acts = [{"kind": "search", "query": "林昭"}] * 8
        acts += [{"kind": "edit_chapter", "old": "熟悉的身影",
                  "new": f"x{i}"} for i in range(25)]
        # 手术刀 old 相同只会成功一次，这里只验证计数封顶不炸
        turn_out = {"role": "assistant", "content": json.dumps(
            {"reply": "好", "actions": acts}, ensure_ascii=False),
            "tool_calls": []}

        def fake_turn(messages, cfg, *, tools, temperature=None,
                      max_tokens=None, on_content=None):
            return turn_out, None

        with mock.patch.object(reports, "llm_tool_turn", side_effect=fake_turn):
            out = ns.run_session_turn(self.storage, self.uid, sess["id"],
                                      "批量改", {"api_key": "k"}, {})
        self.assertTrue(out["reply"])

    def test_partial_reply_stream(self):
        """流式 JSON 抠 reply 预览（未闭合也能出字）。"""
        from vigil.novels_session import _partial_reply
        self.assertEqual(_partial_reply('{"reply": "你好'), "你好")
        self.assertEqual(_partial_reply('{"reply": "他说\\"好\\"了'), '他说"好"了')
        self.assertEqual(_partial_reply('{"actions": []}'), "")

    def test_bible_crud_actions(self):
        """设定卡增删改 action：模型说改设定时必须能真落库。"""
        from vigil import novels_session as ns
        logs: list = []
        ns._do_action(self.storage, self.uid,
                      {"kind": "upsert_bible", "category": "character",
                       "name": "苏晚", "content": "网吧老板娘",
                       "extras": {"role": "配角"}},
                      {"api_key": "k"}, {}, logs)
        self.assertIn("新增", logs[-1])
        ns._do_action(self.storage, self.uid,
                      {"kind": "upsert_bible", "category": "character",
                       "name": "苏晚", "content": "网吧老板娘·改"},
                      {"api_key": "k"}, {}, logs)
        self.assertIn("更新", logs[-1])
        names = [c["name"] for c in self.storage.list_bible(self.uid, "character")]
        self.assertIn("苏晚", names)
        ns._do_action(self.storage, self.uid,
                      {"kind": "delete_bible", "category": "character",
                       "name": "林昭"},
                      {"api_key": "k"}, {}, logs)
        self.assertIn("删除", logs[-1])
        names2 = [c["name"] for c in self.storage.list_bible(self.uid, "character")]
        self.assertNotIn("林昭", names2)
        ns._do_action(self.storage, self.uid,
                      {"kind": "replace_foreshadows", "items": [
                          {"name": "空椅子", "content": "王座旁有一把椅子",
                           "strength": 8}]},
                      {"api_key": "k"}, {}, logs)
        self.assertIn("重做", logs[-1])
        fos = self.storage.list_bible(self.uid, "foreshadow")
        self.assertEqual(len(fos), 1)
        self.assertEqual(fos[0]["name"], "空椅子")

    def test_chapter_full_perm_actions(self):
        """完全权限：建章/改元数据/删章（需 confirm）。"""
        from vigil import novels_session as ns
        logs: list = []
        ns._do_action(self.storage, self.uid,
                      {"kind": "create_chapter", "title": "第二章",
                       "outline": "接上回"},
                      {"api_key": "k"}, {}, logs)
        self.assertIn("新建", logs[-1])
        rows = self.storage.list_chapters(self.uid)
        self.assertEqual(len(rows), 2)
        cid = rows[-1]["id"]
        ns._do_action(self.storage, self.uid,
                      {"kind": "set_chapter", "chapter_id": cid,
                       "title": "第二章·改", "outline": "新章纲"},
                      {"api_key": "k"}, {}, logs)
        ch = self.storage.get_chapter(cid)
        self.assertEqual(ch["title"], "第二章·改")
        ns._do_action(self.storage, self.uid,
                      {"kind": "delete_chapter", "chapter_id": cid},
                      {"api_key": "k"}, {}, logs)
        self.assertIn("确认", logs[-1])
        self.assertEqual(len(self.storage.list_chapters(self.uid)), 2)
        ns._do_action(self.storage, self.uid,
                      {"kind": "delete_chapter", "chapter_id": cid,
                       "confirm": True},
                      {"api_key": "k"}, {}, logs)
        self.assertIn("删除", logs[-1])
        self.assertEqual(len(self.storage.list_chapters(self.uid)), 1)


class QualityChecksTest(AgentBase):
    def test_cliche_scan(self):
        self.storage.update_chapter(
            self.ch["id"],
            body="然而，他还是走了。总而言之，这一天很难忘。" + "好" * 60)
        r = na.quality_checks(self.storage, self.uid, self.ch["id"])
        self.assertFalse(r["ok"])
        types = [i["type"] for i in r["issues"]]
        self.assertIn("ai_cliche", types)
        for i in r["issues"]:
            self.assertTrue(i.get("evidence") is not None)

    def test_clean_body_ok(self):
        r = na.quality_checks(self.storage, self.uid, self.ch["id"])
        self.assertTrue(r["ok"], r["issues"])


if __name__ == "__main__":
    unittest.main()
