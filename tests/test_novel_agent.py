"""工具调用智能体测试：注册表/循环/预算/幂等/写审计回滚/确定性体检。

LLM 全部 mock（reports.llm_tool_turn / llm_call），工具层跑真实存储。
"""
import json
import tempfile
import unittest
from unittest import mock
import os

from vigil.novels import agent as na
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
        """动作名被误当工具时，错误里要指回 apply_action / actions。"""
        r = na.dispatch(self.ctx, {"id": "z", "function": {
            "name": "edit_chapter", "arguments": '{"old":"x","new":"y"}'}}, {}, {})
        self.assertFalse(r["ok"])
        self.assertIn("未知工具", r["error"])
        self.assertIn("actions", r["error"])

    def test_session_toolbox_is_complete(self):
        """会话智能体的工具面：生成/闭环/结构/记忆齐全；管线角色看不到 heavy。"""
        session = {t["function"]["name"]
                   for t in na.visible_tools_schema("session")}
        for name in ("generate_chapter", "write_chapter", "review_chapter",
                     "archive_chapter", "gen_bible", "gen_volumes",
                     "plan_chapter", "fix_issue", "apply_action",
                     "plan_foreshadows", "write_note", "get_note",
                     "plan_add", "plan_update", "get_book_state",
                     "edit_text", "get_chapter_text", "full_text_search"):
            self.assertIn(name, session, name)
        writer = {t["function"]["name"] for t in na.visible_tools_schema("writer")}
        for name in ("generate_chapter", "gen_bible", "apply_action",
                     "write_note", "plan_add"):
            self.assertNotIn(name, writer, name)   # 防工具循环里再开生成循环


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
        from vigil.novels import session as novels_session
        from vigil import reports
        sess = self.storage.add_session(self.uid, "主会话")
        turn_out = {"role": "assistant", "content": json.dumps({
            "reply": "好，先把总纲写上。",
            "actions": [
                {"kind": "set_synopsis", "synopsis": "总纲：林昭追查真相。"},
                {"kind": "search", "query": "凌晨"},
            ]}, ensure_ascii=False), "tool_calls": []}

        def fake_turn(messages, cfg, *, tools, temperature=None,
                      max_tokens=None, on_content=None, **kw):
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
        from vigil.novels import session as novels_session
        from vigil import reports
        self.storage.update_novel(self.uid, length_type="short")
        sess = self.storage.add_session(self.uid, "卷纲会话")
        over_plan = json.dumps({"volumes": [
            {"idx": 1, "title": "卷一", "summary": "开端"},
            {"idx": 2, "title": "卷二", "summary": "对抗"},
            {"idx": 3, "title": "卷三", "summary": "结局"}]}, ensure_ascii=False)

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            return (over_plan, None)

        turn_out = {"role": "assistant", "content": json.dumps({
            "reply": "好，写卷纲。",
            "actions": [{"kind": "gen_volumes"}]}, ensure_ascii=False),
            "tool_calls": []}

        def fake_turn(messages, cfg, *, tools, temperature=None,
                      max_tokens=None, on_content=None, **kw):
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
                       max_tokens=None, on_content=None, **kw):
            return turn_out2, None

        with mock.patch.object(reports, "llm_tool_turn", side_effect=fake_turn2):
            out2 = novels_session.run_session_turn(
                self.storage, self.uid, sess["id"], "改卷纲",
                {"api_key": "k"}, {})
        self.assertEqual(len(self.storage.get_novel(self.uid)["volumes"]), 1)
        self.assertIn("截断", out2["reply"])

    def test_resolve_chapter_by_number_and_empty(self):
        from vigil.novels.session import _resolve_chapter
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

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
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
                      max_tokens=None, on_content=None, **kw):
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
        from vigil.novels import session as ns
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
        from vigil.novels import session as ns
        quote = "他看见了一个熟悉的身影。"
        logs: list = []

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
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
        from vigil.novels import session as ns
        from vigil import reports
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
                      max_tokens=None, on_content=None, **kw):
            return turn_out, None

        with mock.patch.object(reports, "llm_tool_turn", side_effect=fake_turn):
            out = ns.run_session_turn(self.storage, self.uid, sess["id"],
                                      "批量改", {"api_key": "k"}, {})
        self.assertTrue(out["reply"])

    def test_partial_reply_stream(self):
        """流式 JSON 抠 reply 预览（未闭合也能出字）。"""
        from vigil.novels.session import _partial_reply
        self.assertEqual(_partial_reply('{"reply": "你好'), "你好")
        self.assertEqual(_partial_reply('{"reply": "他说\\"好\\"了'), '他说"好"了')
        self.assertEqual(_partial_reply('{"actions": []}'), "")

    def test_bible_crud_actions(self):
        """设定卡增删改 action：模型说改设定时必须能真落库。"""
        from vigil.novels import session as ns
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
        from vigil.novels import session as ns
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
        # 换一段"干净"正文：AgentBase 的 fixture 是同一句 ×8，
        # 会被同句重复扫描正当地拦下（见 test_novel_repetition）
        clean = ("林昭在凌晨两点的写字楼下等单，手指被夜风吹得发僵。"
                 "楼道的感应灯灭了又亮，有人推门出来，是穿灰色外套的女孩。"
                 "他没认出对方，只把餐箱往肩上挪了挪，跨上电动车。"
                 "路口的红灯比白天更长，他盯着计时器，想起明天还要交房租。")
        self.storage.update_chapter(self.ch["id"], body=clean)
        r = na.quality_checks(self.storage, self.uid, self.ch["id"])
        self.assertTrue(r["ok"], r["issues"])


class MemoryPlanToolsTest(AgentBase):
    def test_note_and_plan_tools(self):
        """备忘/计划工具：跨会话记忆 + 任务拆解销项。"""
        r = self.call("write_note", note="用户偏好短句")
        self.assertTrue(r["ok"])
        self.call("write_note", note="下一步写第二章", append=True)
        r = self.call("get_note")
        self.assertIn("短句", r["note"])
        self.assertIn("第二章", r["note"])
        r = self.call("plan_add", title="写第二章", detail="3000字")
        tid = r["id"]
        self.call("plan_add", title="审第一章")
        r = self.call("plan_update", id=tid, status="done")
        self.assertTrue(r["ok"])
        statuses = {p["title"]: p["status"] for p in r["plan"]}
        self.assertEqual(statuses["写第二章"], "done")
        r = self.call("plan_list")
        self.assertEqual(len(r["plan"]), 2)
        self.assertFalse(self.call("plan_update", id=tid,
                                   status="finished")["ok"])
        st = self.call("get_book_state")
        self.assertTrue(st["ok"])
        self.assertEqual(st["chapters"], 1)
        self.assertIn("用户偏好短句", st["note"])
        self.assertEqual(len(st["plan"]), 2)

    def test_apply_action_tool_runs_structure_action(self):
        """apply_action 兜底工具：结构类动作从工具面也能执行。"""
        r = self.call("apply_action", kind="create_chapter", title="第二章")
        self.assertTrue(r["ok"], r)
        rows = self.storage.list_chapters(self.uid)
        self.assertEqual(len(rows), 2)
        self.assertFalse(self.call("apply_action", kind="nope_kind")["ok"])


class GenerateChapterToolTest(AgentBase):
    def test_generate_chapter_tool_full_loop(self):
        """generate_chapter：一章闭环（细纲→正文→评审→存档）+ 写审计。"""
        self.storage.set_setting("ai", {"novel": {
            "tools_enabled": False, "auto_polish": False, "loop_rounds": 1}})

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            tail = messages[1]["content"]
            if "misses" in tail:
                return ('{"ok":true,"misses":[]}', None)
            if "存档" in tail:
                return ('{"summary":"本章摘要","key_facts":["事实一"],'
                        '"timeline":"第1天","character_updates":[],'
                        '"new_characters":[],"foreshadow_planted":[],'
                        '"foreshadow_paid":[],"world_updates":[]}', None)
            return ('{"title":"第一章","outline":"开局","characters":["林昭"],'
                    '"scene":"写字楼","conflict":"遇见熟人",'
                    '"foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"第1天","target_words":3000}', None)

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            body = ("林昭在凌晨的写字楼外卖窗口前，看见了一个熟悉的身影。" * 6
                    + "\n\n他愣住了。")
            if on_delta:
                on_delta(body, "")
            return (body, "", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream",
                        side_effect=fake_stream):
            r = self.call("generate_chapter", chapter_id=self.ch["id"],
                          prompt="按细纲写")
        self.assertTrue(r["ok"], r)
        self.assertGreater(r["body_chars"], 0)
        ch = self.storage.get_chapter(self.ch["id"])
        self.assertIn("熟悉的身影", ch["body"])
        self.assertEqual(ch["summary"], "本章摘要", "闭环要完成存档写回")
        writes = [w for w in self.storage.list_tool_writes(self.uid)
                  if w.get("target_kind") == "body"]
        self.assertTrue(writes, "generate_chapter 应登记 body 写审计")
        self.assertEqual(writes[0]["tool_name"], "generate_chapter")
        self.assertIn("body", writes[0]["before"])


class FrameworkStageGateTest(AgentBase):
    def test_tool_stage_gate_one_per_turn(self):
        """框架大件一回合只做一个：第二个被推迟并指路「说继续」。"""
        self.storage.set_setting("ai", {"novel": {"tools_enabled": False}})
        with mock.patch("vigil.reports.llm_call",
                        return_value=("总纲内容。" * 30, None)):
            r1 = self.call("gen_synopsis", tc_id="s1", prompt="开写")
        self.assertTrue(r1["ok"], r1)
        # 同一回合再做设定 → 推迟（工具不执行）
        r2 = self.call("gen_bible", tc_id="s2")
        self.assertFalse(r2["ok"])
        self.assertTrue(r2.get("deferred"), r2)
        self.assertIn("继续", r2["error"])
        # apply_action 绕道也堵：kind 是框架大件同样被推迟
        r2b = self.call("apply_action", tc_id="s2b", kind="gen_volumes")
        self.assertFalse(r2b["ok"])
        self.assertTrue(r2b.get("deferred"), r2b)
        # 新回合（新 ctx）可以做设定
        ctx2 = na.ToolContext(storage=self.storage, novel_uid=self.uid,
                              run_id="run2", cfg={"api_key": "k"})
        tc = {"id": "s3", "function": {"name": "gen_bible",
                                       "arguments": "{}"}}
        with mock.patch("vigil.reports.llm_call", return_value=(
                '{"characters":[{"name":"甲","desc":"x"}]}', None)):
            r3 = na.dispatch(ctx2, tc, {}, {})
        self.assertTrue(r3["ok"], r3)
        # 「一口气做完」模式（stages_open）不设闸
        ctx3 = na.ToolContext(storage=self.storage, novel_uid=self.uid,
                              run_id="run3", cfg={"api_key": "k"},
                              stages_open=True)
        tc4 = {"id": "s4", "function": {"name": "gen_synopsis",
                                        "arguments": "{}"}}
        with mock.patch("vigil.reports.llm_call",
                        return_value=("再来一份总纲。" * 30, None)):
            r4 = na.dispatch(ctx3, tc4, {}, {})
        self.assertTrue(r4["ok"], r4)
        tc5 = {"id": "s5", "function": {"name": "plan_foreshadows",
                                        "arguments": "{}"}}
        with mock.patch("vigil.reports.llm_call", return_value=(
                '{"foreshadows":[{"name":"钩子","content":"x","strength":6}]}',
                None)):
            r5 = na.dispatch(ctx3, tc5, {}, {})
        self.assertTrue(r5["ok"], r5)

    def test_session_stage_gate_actions(self):
        """动作层同款闸：gen_synopsis 做了、gen_bible 被推迟并写进回复。"""
        from vigil.novels import session as novels_session
        from vigil import reports
        self.storage.set_setting("ai", {"novel": {"tools_enabled": False}})
        n_bible = len(self.storage.list_bible(self.uid))   # fixture 自带 1 张
        sess = self.storage.add_session(self.uid, "框架会话")
        turn_out = {"role": "assistant", "content": json.dumps({
            "reply": "好，先出总纲。", "actions": [
                {"kind": "gen_synopsis", "prompt": "开写"},
                {"kind": "gen_bible"}]}, ensure_ascii=False),
            "tool_calls": []}

        def fake_turn(messages, cfg, *, tools, temperature=None,
                      max_tokens=None, on_content=None, on_reasoning=None, **kw):
            return turn_out, None

        with mock.patch.object(reports, "llm_tool_turn",
                               side_effect=fake_turn), \
             mock.patch.object(reports, "llm_call",
                               return_value=("总纲内容。" * 30, None)):
            out = novels_session.run_session_turn(
                self.storage, self.uid, sess["id"], "帮我搭整书框架",
                {"api_key": "k"}, {})
        self.assertIn("分阶段推进", out["reply"])
        self.assertIn("总纲", out["reply"])
        self.assertTrue(self.storage.get_novel(self.uid)["synopsis"],
                        "总纲要落地")
        self.assertEqual(len(self.storage.list_bible(self.uid)), n_bible,
                         "设定应被推迟到下一回合，名册不该变多")

    def test_create_chapter_card_and_volume_clamp(self):
        """落章可带细纲卡；卷号按篇幅档位钳制（短篇=1 卷）。"""
        from vigil.novels import session as ns
        self.storage.update_novel(self.uid, length_type="short")
        logs: list = []
        ns._do_action(self.storage, self.uid,
                      {"kind": "create_chapter", "title": "第二章",
                       "outline": "纲", "volume_idx": 3,
                       "card": {"conflict": "冲突",
                                "characters": ["林昭"]}},
                      {"api_key": "k"}, {}, logs)
        rows = self.storage.list_chapters(self.uid)
        self.assertEqual(len(rows), 2)
        ch = rows[-1]
        self.assertEqual(ch["volume_idx"], 1)   # 短篇 1 卷硬闸
        self.assertEqual(ch["card"].get("conflict"), "冲突")
        self.assertIn("细纲卡", logs[-1])


    def test_flat_fb_tag_card_resolves(self):
        """扁平伏笔标签（{id,action,画面}）归一 + 按编号/序号还原成账本名。"""
        self.storage.add_bible(self.uid, "foreshadow", name="旧疤", content="c",
                               extras={"status": "planted", "strength": 8})
        self.storage.add_bible(self.uid, "foreshadow", name="私聊", content="c",
                               extras={"status": "planted", "strength": 6,
                                       "fb": "FB09"})
        self.storage.update_chapter(self.ch["id"], card={
            "伏笔操作": [
                {"id": "FB01", "action": "埋", "画面": "烫得贴可乐"},
                {"id": "FB09", "action": "回收", "画面": "弹窗又来了"},
            ]})
        ops = self.storage.get_chapter(self.ch["id"])["card"]["foreshadow_ops"]
        self.assertEqual(ops["plant"][0]["name"], "旧疤")   # FB01→账本第 1 条
        self.assertEqual(ops["plant"][0]["beat"], "烫得贴可乐")
        self.assertEqual(ops["pay"][0]["name"], "私聊")     # FB09→显式编号
        self.assertEqual(ops["pay"][0]["beat"], "弹窗又来了")

    def test_replace_foreshadows_assigns_fb(self):
        """replace_foreshadows 重做账本必须发 FB 编号（漏发过两回）。"""
        from vigil.novels import session as ns
        logs: list = []
        ns._do_action(self.storage, self.uid,
                      {"kind": "replace_foreshadows", "items": [
                          {"name": "钩子甲", "content": "x", "strength": 6},
                          {"name": "钩子乙", "content": "y"}]},
                      {"api_key": "k"}, {}, logs)
        cards = self.storage.list_bible(self.uid, "foreshadow")
        fbs = [(c.get("extras") or {}).get("fb") for c in cards]
        self.assertTrue(all(fbs), f"每条都要有 FB 编号：{fbs}")
        self.assertEqual(len(set(fbs)), len(fbs), "编号不能重复")


    def test_generate_chapter_tool_with_auto_polish(self):
        """auto_polish 开启时闭环不能崩（回归：润色步骤解包笔误砸过整章），
        且润色后要对终稿终审一遍（审查结论对应最终文本）。"""
        self.storage.set_setting("ai", {"novel": {
            "tools_enabled": False, "auto_polish": True, "loop_rounds": 1}})
        state = {"verify": 0}

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            tail = messages[1]["content"]
            if "misses" in tail:
                state["verify"] += 1
                return ('{"ok":true,"misses":[]}', None)
            if "存档" in tail:
                return ('{"summary":"摘要","key_facts":[],'
                        '"timeline":"","character_updates":[],'
                        '"new_characters":[],"foreshadow_planted":[],'
                        '"foreshadow_paid":[],"world_updates":[]}', None)
            if "润色" in tail:
                # 合规假稿：分段、字数落在目标 ±10% 内（终审的体检会核这些）
                return ("润色后的正文段落一。" * 12 + "\n\n"
                        + "润色后的正文段落二。" * 12, None)
            return ('{"title":"第一章","outline":"开局","characters":["林昭"],'
                    '"scene":"s","conflict":"c",'
                    '"foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"t","target_words":220}', None)

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            body = ("林昭在凌晨的写字楼下等单，看见了一个熟悉的身影。" * 6
                    + "\n\n他愣住了。")
            if on_delta:
                on_delta(body, "")
            return (body, "", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream",
                        side_effect=fake_stream):
            r = self.call("generate_chapter", tc_id="gp1",
                          chapter_id=self.ch["id"], prompt="写")
        self.assertTrue(r["ok"], r)
        ch = self.storage.get_chapter(self.ch["id"])
        self.assertIn("润色后的正文", ch["body"], "润色结果应落库")
        self.assertEqual(ch["summary"], "摘要", "润色之后存档也要跑完")
        self.assertEqual(state["verify"], 2,
                         "润色后要终审一遍终稿（评审 1 次 + 终审 1 次）")
        self.assertEqual(ch["issues"], [],
                         "终审通过：审查结论对应最终文本（通过态）")


class AutoReviewOnWriteTest(AgentBase):
    def test_write_chapter_auto_reviews_and_scores(self):
        """写正文落定即终审：匹配度/审查结论不点「审查」也有。"""
        self.storage.set_setting("ai", {"novel": {"tools_enabled": False}})
        self.storage.update_chapter(self.ch["id"], card={
            "characters": ["林昭"], "conflict": "遇见熟人",
            "target_words": 220,
            "foreshadow_ops": {"plant": [{"name": "旧疤", "beat": "烫"}],
                               "pay": []}})

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            tail = messages[1]["content"]
            if "misses" in tail or ("问题" in tail and "JSON" in tail):
                return ('{"issues":[{"type":"missed_plant",'
                        '"detail":"旧疤没埋","quote":"原句"}]}', None)
            return ("写完的正文段落一。" * 12 + "\n\n"
                    + "写完的正文段落二。" * 12, None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = self.call("write_chapter", tc_id="w1",
                          chapter_id=self.ch["id"], prompt="重写")
        self.assertTrue(r["ok"], r)
        self.assertIn("匹配度", r["summary"])
        ch = self.storage.get_chapter(self.ch["id"])
        self.assertIsInstance(ch["card"]["match_score"], int)
        self.assertEqual(ch["issues"][0]["type"], "missed_plant")

    def test_review_findings_persist_without_llm(self):
        """审查的人工发现经 findings 落库：问题清单 + 匹配度都有，不二次调 LLM。"""
        self.storage.update_chapter(self.ch["id"], card={
            "characters": ["林昭"], "conflict": "c",
            "foreshadow_ops": {"plant": [{"name": "旧疤", "beat": "烫"}],
                               "pay": []}})

        def _no_llm(*_a, **_k):
            raise AssertionError("有 findings 就不该再调评审 LLM")

        with mock.patch("vigil.reports.llm_call", side_effect=_no_llm):
            r = self.call("review_chapter", tc_id="rv1",
                          chapter_id=self.ch["id"],
                          findings=[{"type": "rule", "detail": "规则撞车",
                                     "quote": "原句"},
                                    {"type": "missed_plant",
                                     "detail": "旧疤没埋"}])
        self.assertTrue(r["ok"], r)
        ch = self.storage.get_chapter(self.ch["id"])
        self.assertEqual(len(ch["issues"]), 2, "人工发现要落进问题清单")
        self.assertIsInstance(ch["card"]["match_score"], int,
                              "匹配度也要算出来")
        self.assertIn("匹配度", r["summary"])

    def test_body_change_marks_match_score_stale(self):
        """正文一改：旧匹配度**保留但标 stale**（界面显示「待重评」）。

        以前是直接删掉——用户看到分数凭空消失，以为从来没算过。"""
        self.storage.update_chapter(self.ch["id"], card={
            "characters": ["林昭"], "conflict": "c", "match_score": 95,
            "match_score_ai": 90})
        self.storage.update_chapter(self.ch["id"], body="正文被改写了")
        card = self.storage.get_chapter(self.ch["id"])["card"]
        self.assertEqual(card.get("match_score"), 95, "旧分留着")
        self.assertTrue(card.get("match_score_stale"), "但要标成待重评")
        self.assertNotIn("match_score_ai", card, "自评分跟着作废")

    def test_review_clears_stale_and_keeps_ai_score(self):
        """重新评审后：stale 清掉，模型自评分一并落库（只作交叉校验）。"""
        from unittest import mock
        from vigil.novels import flow as novels_flow

        self.storage.update_chapter(self.ch["id"], card={
            "characters": ["林昭"], "conflict": "c", "match_score": 40,
            "match_score_stale": True})
        score = novels_flow._persist_review(
            self.storage, self.ch["novel_uid"], self.ch["id"],
            [{"type": "text", "detail": "语病"}], ai_score=88)
        card = self.storage.get_chapter(self.ch["id"])["card"]
        self.assertEqual(score, 95, "conflict 1 项全过 = 100，语病扣 5")
        self.assertEqual(card.get("match_score"), 95)
        self.assertNotIn("match_score_stale", card, "重评过就不是陈旧分了")
        self.assertEqual(card.get("match_score_ai"), 88)

        # 非法自评分：不要写进去
        with mock.patch("vigil.novels.card_match_score", return_value=70):
            novels_flow._persist_review(
                self.storage, self.ch["novel_uid"], self.ch["id"], [],
                ai_score="不是数字")
        card = self.storage.get_chapter(self.ch["id"])["card"]
        self.assertEqual(card.get("match_score"), 70)
        self.assertNotIn("match_score_ai", card)


class PolishChapterToolTest(AgentBase):
    def test_polish_chapter_tool_and_short_guard(self):
        """polish_chapter：整章只改措辞；过短输出保留原正文。"""
        self.storage.set_setting("ai", {"novel": {"tools_enabled": False}})
        orig = self.storage.get_chapter(self.ch["id"])["body"]

        with mock.patch("vigil.reports.llm_call",
                        return_value=("润色后的正文。" * 30, None)):
            r = self.call("polish_chapter", chapter_id=self.ch["id"])
        self.assertTrue(r["ok"], r)
        self.assertIn("润色后的正文",
                      self.storage.get_chapter(self.ch["id"])["body"])
        # 过短/异常输出 → 保留原正文（不许半截覆盖）
        # 注意 tc_id 要不同：同 id 会被幂等保护当重放跳过
        self.storage.update_chapter(self.ch["id"], body=orig)
        with mock.patch("vigil.reports.llm_call", return_value=("太短", None)):
            r2 = self.call("polish_chapter", tc_id="polish-2",
                           chapter_id=self.ch["id"])
        self.assertFalse(r2["ok"])
        self.assertEqual(self.storage.get_chapter(self.ch["id"])["body"], orig)


class StopFlagTest(AgentBase):
    def test_should_stop_stops_loop_before_llm(self):
        """should_stop 为真时工具循环立即收尾，不再发起 LLM 调用。"""
        out = na.run_tool_loop(
            self.ctx, "session", [{"role": "user", "content": "x"}],
            {"api_key": "k"}, should_stop=lambda: True)
        self.assertTrue(out.get("stopped"))
        self.assertEqual(out["calls"], 0)
        self.assertEqual(out["text"], "")


class ApplyActionResultTest(AgentBase):
    def test_apply_action_structured_ok(self):
        """apply_action 的成败是结构化返回值，不从摘要文案关键字猜。"""
        # 成功摘要里带「失败」字样也不能误判（旧实现按关键字猜，踩过）
        r = self.call("apply_action", kind="create_chapter", title="失败的伏笔")
        self.assertTrue(r["ok"], r)
        self.assertIn("失败的伏笔", r["summary"])
        # 真失败（没找到）→ ok False
        r2 = self.call("apply_action", tc_id="a2", kind="delete_bible",
                       category="foreshadow", name="不存在的坑")
        self.assertFalse(r2["ok"], r2)
        self.assertIn("没找到", r2["summary"])
        # 删章不带 confirm → 要求确认，不算成功
        r3 = self.call("apply_action", tc_id="a3", kind="delete_chapter",
                       chapter_id=self.ch["id"])
        self.assertFalse(r3["ok"], r3)
        self.assertIn("confirm", r3["summary"])
        self.assertEqual(len(self.storage.list_chapters(self.uid)), 2)

    def test_delete_foreshadow_action_scrubs_schedule(self):
        """会话删伏笔卡 → 后续章节细纲里的悬空回收排期一起清掉。"""
        from vigil import novels as nm
        from vigil.novels import session as ns
        ch2 = self.storage.add_chapter(self.uid, title="第二章")
        # 规划中的伏笔被正文认领 → 正式伏笔，才会排期
        self.storage.add_bible(self.uid, "foreshadow", "坑A", "x",
                               {"status": "planned", "fb": "FB01",
                                "strength": 7, "suggest_pos": "建议4-8章内回收"})
        nm.apply_archive(self.storage, self.uid, self.ch["id"], {
            "summary": "s", "foreshadow_planted": [{"name": "坑A"}]})
        pay = nm._fb_names((self.storage.get_chapter(ch2["id"])["card"]
                            .get("foreshadow_ops") or {}).get("pay", []))
        self.assertIn("坑A", pay)
        logs = []
        ok = ns._do_action(self.storage, self.uid,
                           {"kind": "delete_bible", "category": "foreshadow",
                            "name": "坑A"}, {"api_key": "k"}, {}, logs)
        self.assertTrue(ok, logs)
        pay2 = nm._fb_names((self.storage.get_chapter(ch2["id"])["card"]
                             .get("foreshadow_ops") or {}).get("pay", []))
        self.assertNotIn("坑A", pay2, "悬空回收排期应随删卡清掉")


class FateChangeFilterTest(AgentBase):
    def test_fate_change_ignores_benign_phrases(self):
        """命运级判定剥掉「死守/死磕」这类搭配；「消失/退出」不算命运级。"""
        self.assertTrue(na._is_fate_change("被车撞死了"))
        self.assertTrue(na._is_fate_change("伤重不治身亡"))
        self.assertFalse(na._is_fate_change("死守阵地，死磕到底"))
        self.assertFalse(na._is_fate_change("退出房间，消失在门口"))
        # 工具层同口径：误伤不拦，真命运级才要人工确认
        r = self.call("update_character_state", name="林昭",
                      state="死守阵地，死磕到底")
        self.assertTrue(r["ok"], r)
        r2 = self.call("update_character_state", tc_id="fate-2", name="林昭",
                       state="伤重不治身亡")
        self.assertFalse(r2["ok"])
        self.assertTrue(r2.get("needs_confirm"))


class ReplanToolTest(AgentBase):
    def test_replan_structure_tool(self):
        """replan_structure：复盘给插章直接落；删章先列待确认，有正文的绝不删。"""
        self.storage.set_setting("ai", {"novel": {"tools_enabled": False}})
        empty = self.storage.add_chapter(self.uid, title="拖沓章",
                                         outline="与下章重复")
        body = ('{"verdict":"expand","reason":"装不下",'
                '"inserts":[{"title":"加一章","outline":"腾地方","volume_idx":1}],'
                '"deletes":[{"chapter_id":%d,"reason":"拖"},'
                '{"chapter_id":%d,"reason":"误列"}]}'
                % (empty["id"], self.ch["id"]))
        with mock.patch("vigil.reports.llm_call", return_value=(body, None)):
            r = self.call("replan_structure")
        self.assertTrue(r["ok"], r)
        titles = [c["title"] for c in self.storage.list_chapters(self.uid)]
        self.assertIn("加一章", titles)
        self.assertIn("待确认删除", r["summary"])
        # 带 confirm → 删未写章；self.ch 已有正文，绝不删（安全底线）
        with mock.patch("vigil.reports.llm_call", return_value=(body, None)):
            r2 = self.call("replan_structure", tc_id="rp2", confirm=True)
        self.assertTrue(r2["ok"], r2)
        ids = [c["id"] for c in self.storage.list_chapters(self.uid)]
        self.assertNotIn(empty["id"], ids)
        self.assertIn(self.ch["id"], ids)
        self.assertIn("已有正文", r2["summary"])


class AgentRunToolsTest(AgentBase):
    def test_auto_write_and_preference_tools(self):
        """auto_write/stop_auto_run/note_preference 进工具箱并可用。"""
        import time as _t
        from vigil.novels import run as novels_run
        names = {t["function"]["name"] for t in na.visible_tools_schema("session")}
        for name in ("auto_write", "stop_auto_run", "book_review",
                     "note_preference"):
            self.assertIn(name, names, name)
        uid2 = self.storage.add_novel(title="空书")["uid"]
        ctx = na.ToolContext(storage=self.storage, novel_uid=uid2,
                             run_id="r1", cfg={"api_key": "k"})
        r = na.dispatch(ctx, {"id": "aw1", "function": {
            "name": "auto_write", "arguments": '{"max_chapters":2}'}}, {}, {})
        self.assertTrue(r["ok"], r)
        for _ in range(100):
            if not novels_run.is_running(uid2):
                break
            _t.sleep(0.02)
        self.assertEqual(self.storage.latest_run(uid2)["status"], "done")
        r2 = na.dispatch(ctx, {"id": "sr1", "function": {
            "name": "stop_auto_run", "arguments": "{}"}}, {}, {})
        self.assertTrue(r2["ok"])
        self.assertFalse(r2["stopped"], "没在跑时 stopped=False")
        r3 = na.dispatch(ctx, {"id": "np1", "function": {
            "name": "note_preference",
            "arguments": '{"note":"少用排比"}'}}, {}, {})
        self.assertTrue(r3["ok"], r3)
        self.assertEqual(
            self.storage.get_novel(uid2)["agent_prefs"][0]["note"], "少用排比")


if __name__ == "__main__":
    unittest.main()
