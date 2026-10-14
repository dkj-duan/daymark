"""会话历史跨轮回传 reasoning_content：存 / 迁移 / 重建口径。

背景：DeepSeek tools 口径要求请求带 tools 时所有 assistant 都回传
reasoning_content（缺了 400，靠关思考重试兜底）；修复＝会话落库带思考、
重建历史时按 should_echo_reasoning 口径补回。LLM 全部 mock。
"""
import json
import os
import sqlite3
import tempfile
import unittest
from unittest import mock

from vigil.novels import session as novels_session
from vigil import reports
from vigil.novels.session import _history_msgs
from vigil.storage import Storage


class HistoryRebuildTest(unittest.TestCase):
    """_history_msgs 纯函数：厂商口径决定带不带 reasoning_content。"""

    def _hist(self):
        return [
            {"role": "user", "content": "帮我写总纲", "reasoning": ""},
            {"role": "assistant", "content": "好，这就写。",
             "reasoning": "先梳理主线"},
            {"role": "user", "content": "继续", "reasoning": ""},
        ]

    def test_deepseek_tools_scope_echoes(self):
        msgs = _history_msgs(self._hist(), {"provider": "deepseek"})
        self.assertEqual(len(msgs), 3)
        self.assertNotIn("reasoning_content", msgs[0])
        self.assertEqual(msgs[1].get("reasoning_content"), "先梳理主线")
        self.assertNotIn("reasoning_content", msgs[2])

    def test_mimo_calls_scope_skips_history(self):
        """MiMo 只要求带 tool_calls 的回传；历史里没有 tool_calls → 不带。"""
        msgs = _history_msgs(self._hist(), {"provider": "mimo"})
        self.assertNotIn("reasoning_content", msgs[1])

    def test_unknown_provider_no_echo(self):
        msgs = _history_msgs(self._hist(), {"provider": "other"})
        self.assertNotIn("reasoning_content", msgs[1])
        # 内容本身照常回放，只丢思考
        self.assertEqual(msgs[1]["content"], "好，这就写。")

    def test_legacy_row_without_reasoning(self):
        """老行没存过思考：照旧纯文本，不造空 reasoning_content。"""
        hist = [{"role": "assistant", "content": "老回复", "reasoning": ""}]
        msgs = _history_msgs(hist, {"provider": "deepseek"})
        self.assertNotIn("reasoning_content", msgs[0])

    def test_content_truncated_but_shape_kept(self):
        hist = [{"role": "assistant", "content": "x" * 30000,
                 "reasoning": "y" * 30000}]
        msgs = _history_msgs(hist, {"provider": "deepseek"})
        self.assertEqual(len(msgs[0]["content"]), 20000)
        self.assertEqual(len(msgs[0]["reasoning_content"]), 20000)


class StoreAndMigrateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.tmp, "t.db"))
        self.uid = self.storage.add_novel(title="测试书")["uid"]
        self.sess = self.storage.add_session(self.uid, "主会话")

    def tearDown(self):
        self.storage.close()

    def test_store_and_list_reasoning(self):
        self.storage.add_session_msg(
            self.sess["id"], "assistant", "回复内容",
            [{"name": "set_synopsis"}], reasoning="思考过程")
        rows = self.storage.list_session_msgs(self.sess["id"])
        self.assertEqual(rows[-1]["reasoning"], "思考过程")

    def test_reasoning_default_empty_for_user(self):
        self.storage.add_session_msg(self.sess["id"], "user", "你好")
        rows = self.storage.list_session_msgs(self.sess["id"])
        self.assertEqual(rows[-1]["reasoning"], "")

    def test_reasoning_capped_at_20000(self):
        self.storage.add_session_msg(
            self.sess["id"], "assistant", "回", reasoning="想" * 50000)
        rows = self.storage.list_session_msgs(self.sess["id"])
        self.assertEqual(len(rows[-1]["reasoning"]), 20000)

    def test_migrate_old_db_gains_reasoning_column(self):
        """老库（无 reasoning 列）打开时 _migrate 补列，插入不炸。"""
        self.storage.close()
        path = os.path.join(self.tmp, "old.db")
        db = sqlite3.connect(path)
        db.execute(
            "CREATE TABLE novel_session_msgs ("
            " id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " session_id INTEGER NOT NULL,"
            " role TEXT NOT NULL,"
            " content TEXT NOT NULL DEFAULT '',"
            " events TEXT NOT NULL DEFAULT '[]',"
            " created_at INTEGER NOT NULL DEFAULT 0)")
        db.commit()
        db.close()
        st = Storage(path)
        try:
            st.add_session_msg(1, "assistant", "回", reasoning="想")
            rows = st.list_session_msgs(1)
            self.assertEqual(rows[-1]["reasoning"], "想")
        finally:
            st.close()


class SessionTurnEchoTest(unittest.TestCase):
    """整轮集成：llm_tool_turn mock 出 reasoning → 落库 → 下轮回放。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.tmp, "t.db"))
        self.uid = self.storage.add_novel(title="测试书")["uid"]
        self.sess = self.storage.add_session(self.uid, "主会话")

    def tearDown(self):
        self.storage.close()

    def _fake_turn(self, captured, reply="好。", reasoning="先想清楚再答"):
        def turn(messages, cfg, *, tools, temperature=None,
                 max_tokens=None, on_content=None, **kw):
            captured.append(list(messages))
            return ({"role": "assistant",
                     "content": json.dumps({"reply": reply, "actions": []},
                                           ensure_ascii=False),
                     "tool_calls": [], "reasoning": reasoning}, None)
        return turn

    def test_turn_persists_and_next_turn_replays(self):
        cfg = {"provider": "deepseek", "api_key": "k"}
        seen1, seen2 = [], []
        # 第一轮：库里还没有历史
        with mock.patch.object(reports, "llm_tool_turn",
                               side_effect=self._fake_turn(seen1)):
            novels_session.run_session_turn(
                self.storage, self.uid, self.sess["id"], "写总纲", cfg, {})
        rows = self.storage.list_session_msgs(self.sess["id"])
        self.assertEqual(rows[-1]["role"], "assistant")
        self.assertEqual(rows[-1]["reasoning"], "先想清楚再答")

        # 模拟调用方落 user（api_novels.novel_session_say 的路径）
        self.storage.add_session_msg(self.sess["id"], "user", "继续")
        # 第二轮：历史应带 reasoning_content（deepseek tools 口径）
        with mock.patch.object(reports, "llm_tool_turn",
                               side_effect=self._fake_turn(seen2)):
            novels_session.run_session_turn(
                self.storage, self.uid, self.sess["id"], "接着写", cfg, {})
        hist_assist = [m for m in seen2[-1]
                       if m.get("role") == "assistant"]
        self.assertTrue(hist_assist)
        self.assertEqual(hist_assist[0].get("reasoning_content"),
                         "先想清楚再答")

    def test_mimo_history_replay_omits_reasoning(self):
        cfg = {"provider": "mimo", "api_key": "k"}
        seen1, seen2 = [], []
        with mock.patch.object(reports, "llm_tool_turn",
                               side_effect=self._fake_turn(seen1)):
            novels_session.run_session_turn(
                self.storage, self.uid, self.sess["id"], "写总纲", cfg, {})
        self.storage.add_session_msg(self.sess["id"], "user", "继续")
        with mock.patch.object(reports, "llm_tool_turn",
                               side_effect=self._fake_turn(seen2)):
            novels_session.run_session_turn(
                self.storage, self.uid, self.sess["id"], "接着写", cfg, {})
        hist_assist = [m for m in seen2[-1]
                       if m.get("role") == "assistant"]
        self.assertTrue(hist_assist)
        self.assertNotIn("reasoning_content", hist_assist[0])


if __name__ == "__main__":
    unittest.main()
