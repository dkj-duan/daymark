"""讨论模式（只聊不落盘）：写入类工具硬拦 + 会话动作不执行。

用户只想聊剧情时，不该聊着聊着稿子/设定被改了——这要靠硬闸，
不靠提示词自律。
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import novels_agent as na
from vigil import novels_session as ns
from vigil.storage import Storage


class DiscussGateTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.uid = self.st.add_novel(title="书")["uid"]
        self.cid = self.st.add_chapter(self.uid, title="第一章")["id"]

    def _call(self, name, read_only, args=None):
        ctx = na.ToolContext(storage=self.st, novel_uid=self.uid,
                             chapter_id=self.cid, cfg={},
                             read_only=read_only)
        tc = {"id": "t1", "function": {"name": name,
                                       "arguments": json.dumps(args or {})}}
        return na.dispatch(ctx, tc, {}, {})

    def test_write_tool_blocked_in_discuss_mode(self):
        r = self._call("write_note", read_only=True, args={"note": "x"})
        self.assertFalse(r.get("ok"))
        self.assertIn("讨论模式", r.get("error") or "")
        # 非讨论模式照常放行
        r2 = self._call("write_note", read_only=False, args={"note": "x"})
        self.assertTrue(r2.get("ok") or not (r2.get("error") or "").startswith("讨论模式"))

    def test_read_tool_allowed_in_discuss_mode(self):
        r = self._call("get_book_state", read_only=True)
        self.assertNotIn("讨论模式", str(r.get("error") or ""))

    def test_session_turn_skips_actions(self):
        """讨论模式下模型给的 actions 只作建议、不执行（正文不许变）。"""
        before = self.st.get_chapter(self.cid)["body"] or ""
        fake = {"text": json.dumps({
            "reply": "这一段我建议把揭示挪到章末。",
            "actions": [{"kind": "set_body", "chapter_id": self.cid,
                         "content": "被改掉的正文"}]}, ensure_ascii=False),
            "events": [], "thinking": []}
        with mock.patch.object(na, "run_tool_loop", return_value=fake):
            out = ns.run_session_turn(self.st, self.uid, 1, "聊聊这段",
                                      {"api_key": "k"}, {},
                                      discuss_only=True)
        self.assertEqual(self.st.get_chapter(self.cid)["body"] or "", before,
                         "讨论模式不许改正文")
        self.assertIn("讨论模式", out["reply"] + "".join(out.get("logs") or [])
                      + str(out))

    def test_normal_turn_still_executes(self):
        fake = {"text": json.dumps({
            "reply": "好，我改。",
            "actions": [{"kind": "write_note", "note": "执行了"}]},
            ensure_ascii=False),
            "events": [], "thinking": []}
        with mock.patch.object(na, "run_tool_loop", return_value=fake), \
             mock.patch.object(ns, "_do_action", return_value=True) as spy:
            ns.run_session_turn(self.st, self.uid, 1, "改一下",
                                {"api_key": "k"}, {}, discuss_only=False)
        spy.assert_called()


if __name__ == "__main__":
    unittest.main()
