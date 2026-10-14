"""智能体调用上限可以在「设置 → 小说 AI」里调：工具次数 / 轮次 / 动作数。

约定：这四个值 **0 = 用内置值**（默认行为与没有这些设置时完全一致）；
设了才覆盖，并且要真的传到 run_tool_loop / 会话动作上限上——光存不用等于没做。
"""
import json
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.novels import agent as na
from vigil.novels import flow as novels_flow, session as novels_session
from vigil.api import Api
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.settings_contract import ai_view
from vigil.storage import Storage

LIMIT_KEYS = ("tool_calls", "tool_turns", "max_actions", "max_cheap_actions",
              "stage_per_turn")


class LimitHelperTest(unittest.TestCase):
    def test_zero_means_builtin(self):
        self.assertEqual(na.limit_of({}, "tool_calls", 8), 8)
        self.assertEqual(na.limit_of({"tool_calls": 0}, "tool_calls", 8), 8)
        self.assertEqual(na.limit_of({"tool_calls": ""}, "tool_calls", 8), 8)
        self.assertEqual(na.limit_of({"tool_calls": "abc"}, "tool_calls", 8), 8)

    def test_set_value_wins(self):
        self.assertEqual(na.limit_of({"tool_calls": 30}, "tool_calls", 8), 30)

    def test_scene_limits_shape(self):
        builtin = na.scene_limits({"tools_enabled": True}, turns=10)
        self.assertIsNone(builtin["max_calls"])      # None = 用角色内置预算
        self.assertEqual(builtin["max_turns"], 10)
        custom = na.scene_limits({"tool_calls": 24, "tool_turns": 3}, turns=10)
        self.assertEqual(custom, {"max_calls": 24, "max_turns": 3})


class LimitSettingsRoundTripTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   threading.Event())
        self.api = Api(self.storage, self.scheduler, Notifier(self.storage),
                       self_port=1)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def _novel_scene(self):
        return ai_view(self.storage.get_setting("ai", {}))["novel"]

    def test_defaults_are_builtin_zeros(self):
        scene = self._novel_scene()
        for k in LIMIT_KEYS:
            self.assertEqual(scene[k], 0, k)

    def test_save_and_read_back(self):
        self.api.handle("POST", "/api/settings", {}, {
            "ai": {"novel": {"tool_calls": 24, "tool_turns": 3,
                             "max_actions": 10, "max_cheap_actions": 60}}})
        scene = self._novel_scene()
        self.assertEqual(scene["tool_calls"], 24)
        self.assertEqual(scene["tool_turns"], 3)
        self.assertEqual(scene["max_actions"], 10)
        self.assertEqual(scene["max_cheap_actions"], 60)

    def test_save_clamps_out_of_range(self):
        self.api.handle("POST", "/api/settings", {}, {
            "ai": {"novel": {"tool_calls": 99999, "tool_turns": -5,
                             "max_actions": 0, "max_cheap_actions": 10 ** 6}}})
        scene = self._novel_scene()
        self.assertEqual(scene["tool_calls"], 60)      # 上限
        self.assertEqual(scene["tool_turns"], 0)       # 负数 → 内置
        self.assertEqual(scene["max_actions"], 0)
        self.assertEqual(scene["max_cheap_actions"], 200)

    def test_back_to_zero_still_allowed(self):
        self.api.handle("POST", "/api/settings", {}, {
            "ai": {"novel": {"tool_calls": 20}}})
        self.assertEqual(self._novel_scene()["tool_calls"], 20)
        self.api.handle("POST", "/api/settings", {}, {
            "ai": {"novel": {"tool_calls": 0}}})
        self.assertEqual(self._novel_scene()["tool_calls"], 0)


class LimitWiringTest(unittest.TestCase):
    """设置值必须真的传到工具循环 / 动作上限上。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.uid = self.storage.add_novel(title="糖砂与灶台")["uid"]
        self.cid = self.storage.add_chapter(self.uid, title="第1章")["id"]

    def tearDown(self):
        self.storage.close()

    def test_invoke_passes_limits_to_tool_loop(self):
        seen = {}

        def fake_loop(_ctx, _role, _msgs, _cfg, **kw):
            seen.update(kw)
            return {"text": "写完了", "events": [], "thinking": [],
                    "body_writes": 0, "degraded": False, "error": None}

        scene = {"tools_enabled": True, "tool_calls": 24, "tool_turns": 3}
        with mock.patch.object(na, "run_tool_loop",
                               side_effect=fake_loop):
            novels_flow.invoke(self.storage, self.uid, self.cid, "gen_chapter",
                               {"api_key": "k"}, scene)
        self.assertEqual(seen["max_calls"], 24)
        self.assertEqual(seen["max_turns"], 3)

    def test_invoke_keeps_builtin_when_unset(self):
        seen = {}

        def fake_loop(_ctx, _role, _msgs, _cfg, **kw):
            seen.update(kw)
            return {"text": "x", "events": [], "thinking": [],
                    "body_writes": 0, "degraded": False, "error": None}

        with mock.patch.object(na, "run_tool_loop",
                               side_effect=fake_loop):
            novels_flow.invoke(self.storage, self.uid, self.cid, "gen_chapter",
                               {"api_key": "k"}, {"tools_enabled": True})
        self.assertIsNone(seen["max_calls"])            # None = 角色内置预算
        self.assertEqual(seen["max_turns"], na.MAX_TURNS)

    def test_session_action_cap_and_notice(self):
        """会话一回合动作上限可设；超出的要明说，不再静默丢。"""
        sess = self.storage.add_session(self.uid, "主会话")
        out = {"role": "assistant", "content": json.dumps({
            "reply": "记下了。",
            "actions": [{"kind": "note_preference", "note": f"偏好{i}"}
                        for i in range(5)]}, ensure_ascii=False),
            "tool_calls": []}
        with mock.patch.object(na, "run_tool_loop",
                               return_value={"text": out["content"],
                                             "events": [], "thinking": [],
                                             "stopped": False}):
            r = novels_session.run_session_turn(
                self.storage, self.uid, sess["id"], "记住这些", {"api_key": "k"},
                {"max_cheap_actions": 2})
        prefs = self.storage.get_novel(self.uid)["agent_prefs"]
        self.assertEqual(len(prefs), 2)                 # 只执行 2 条
        self.assertIn("超过上限", r["reply"])            # 剩下的要说出来

    def test_session_session_turn_respects_tool_turns(self):
        sess = self.storage.add_session(self.uid, "主会话")
        seen = {}

        def fake_loop(_ctx, _role, _msgs, _cfg, **kw):
            seen.update(kw)
            return {"text": '{"reply":"好","actions":[]}', "events": [],
                    "thinking": [], "stopped": False}

        with mock.patch.object(na, "run_tool_loop",
                               side_effect=fake_loop):
            novels_session.run_session_turn(
                self.storage, self.uid, sess["id"], "随便聊聊", {"api_key": "k"},
                {"tool_turns": 4, "tool_calls": 9})
        self.assertEqual(seen["max_turns"], 4)
        self.assertEqual(seen["max_calls"], 9)

    def _system_prompt(self, scene):
        sess = self.storage.add_session(self.uid, "主会话")
        seen = {}

        def fake_loop(_ctx, _role, msgs, _cfg, **_kw):
            seen["system"] = msgs[0]["content"]
            return {"text": '{"reply":"好","actions":[]}', "events": [],
                    "thinking": [], "stopped": False}

        with mock.patch.object(na, "run_tool_loop", side_effect=fake_loop):
            novels_session.run_session_turn(
                self.storage, self.uid, sess["id"], "把骨架搭完",
                {"api_key": "k"}, scene)
        return seen["system"]

    def test_prompt_states_effective_action_limits(self):
        """提示词里的动作上限必须跟着设置走。

        曾经写死「一轮最多 6 个生成类动作」——用户把设置调到 24 也没用，
        模型照着那句话自我限制，还反过来告诉用户「一轮最多 6 个」。"""
        system = self._system_prompt({"max_actions": 24, "max_cheap_actions": 60})
        self.assertIn("一轮最多 24 个生成类动作、60 个局部修改动作", system)
        self.assertNotIn("一轮最多 6 个", system)

    def test_prompt_keeps_builtin_limits_by_default(self):
        system = self._system_prompt({})
        self.assertIn("一轮最多 6 个生成类动作、20 个局部修改动作", system)


class StageQuotaTest(unittest.TestCase):
    """框架阶段闸（总纲→设定→伏笔→卷纲细纲）：一回合推进几个阶段可设。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.uid = self.storage.add_novel(title="糖砂与灶台")["uid"]

    def tearDown(self):
        self.storage.close()

    def test_gate_allows_one_stage_by_default(self):
        ctx = na.ToolContext(storage=self.storage, novel_uid=self.uid,
                             run_id="t")
        self.assertTrue(na.stage_allowed(ctx, "总纲"))
        ctx.stages_used.add("总纲")
        self.assertTrue(na.stage_allowed(ctx, "总纲"))     # 同阶段重复放行
        self.assertFalse(na.stage_allowed(ctx, "设定"))    # 换阶段被闸住
        ctx.stages_open = True
        self.assertTrue(na.stage_allowed(ctx, "设定"))     # 「一口气做完」

    def test_gate_honors_quota(self):
        ctx = na.ToolContext(storage=self.storage, novel_uid=self.uid,
                             run_id="t", stage_quota=3)
        for stage in ("总纲", "设定", "伏笔"):
            self.assertTrue(na.stage_allowed(ctx, stage), stage)
            ctx.stages_used.add(stage)
        self.assertFalse(na.stage_allowed(ctx, "卷纲与细纲"))

    def _run(self, scene, kinds):
        sess = self.storage.add_session(self.uid, "主会话")
        ran: list = []

        def fake_do(_st, _uid, act, _cfg, _scene, logs, should_stop=None):
            ran.append(act["kind"])
            logs.append(f"{act['kind']} 完成")
            return True

        payload = {"reply": "开始搭骨架",
                   "actions": [{"kind": k} for k in kinds]}
        with mock.patch.object(na, "run_tool_loop",
                               return_value={"text": json.dumps(
                                   payload, ensure_ascii=False),
                                   "events": [], "thinking": [],
                                   "stopped": False}), \
                mock.patch.object(novels_session, "_do_action",
                                  side_effect=fake_do):
            r = novels_session.run_session_turn(
                self.storage, self.uid, sess["id"], "搭骨架",
                {"api_key": "k"}, scene)
        return ran, r["reply"]

    STAGES = ("gen_synopsis", "gen_bible", "plan_foreshadows", "gen_volumes")

    def test_default_advances_one_stage_per_turn(self):
        ran, reply = self._run({}, self.STAGES)
        self.assertEqual(ran, ["gen_synopsis"])
        self.assertIn("分阶段推进", reply)
        self.assertIn("继续", reply)

    def test_setting_advances_more_stages(self):
        ran, reply = self._run({"stage_per_turn": 2}, self.STAGES)
        self.assertEqual(ran, ["gen_synopsis", "gen_bible"])
        self.assertIn("分阶段推进", reply)

    def test_setting_can_do_all_stages(self):
        ran, reply = self._run({"stage_per_turn": 4}, self.STAGES)
        self.assertEqual(ran, list(self.STAGES))
        self.assertNotIn("分阶段推进", reply)

    def test_keyword_override_still_wins(self):
        """「一口气做完」照旧直接放行，不看设置。"""
        sess = self.storage.add_session(self.uid, "主会话")
        ran: list = []

        def fake_do(_st, _uid, act, _cfg, _scene, logs, should_stop=None):
            ran.append(act["kind"])
            return True

        payload = {"reply": "好", "actions": [{"kind": k}
                                              for k in self.STAGES]}
        with mock.patch.object(na, "run_tool_loop",
                               return_value={"text": json.dumps(
                                   payload, ensure_ascii=False),
                                   "events": [], "thinking": [],
                                   "stopped": False}), \
                mock.patch.object(novels_session, "_do_action",
                                  side_effect=fake_do):
            novels_session.run_session_turn(
                self.storage, self.uid, sess["id"], "一口气做完",
                {"api_key": "k"}, {})
        self.assertEqual(ran, list(self.STAGES))


if __name__ == "__main__":
    unittest.main()
