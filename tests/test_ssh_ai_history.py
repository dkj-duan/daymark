"""SSH AI 聊天存档测试：会话/消息 CRUD、按主机分组、20 会话与 200 消息限流、手动级联删除。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.storage import Storage  # noqa: E402


class SshAiHistoryStorageTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.storage.close()
        self.tmp.cleanup()

    def test_create_append_read(self):
        sid = self.storage.add_ssh_ai_session("h1", "生产机", "磁盘满了怎么排查")
        self.storage.append_ssh_ai_message(sid, "user", "磁盘满了怎么排查")
        self.storage.append_ssh_ai_message(
            sid, "assistant", "先 df -h", reasoning="看根分区")
        row = self.storage.get_ssh_ai_session(sid)
        self.assertEqual(row["title"], "磁盘满了怎么排查")
        msgs = self.storage.get_ssh_ai_messages(sid)
        self.assertEqual([m["role"] for m in msgs], ["user", "assistant"])
        self.assertEqual(msgs[1]["reasoning"], "看根分区")
        self.assertIs(msgs[1]["error"], False)

    def test_host_grouping(self):
        self.storage.add_ssh_ai_session("h1", "A机", "会话A")
        self.storage.add_ssh_ai_session("h2", "B机", "会话B")
        self.assertEqual(
            [s["title"] for s in self.storage.list_ssh_ai_sessions("h1")],
            ["会话A"])
        self.assertEqual(
            [s["title"] for s in self.storage.list_ssh_ai_sessions("h2")],
            ["会话B"])
        self.assertEqual(self.storage.list_ssh_ai_sessions("nope"), [])

    def test_session_limit_20_deletes_oldest_with_messages(self):
        ids = [self.storage.add_ssh_ai_session("h1", "机", f"t{i}")
               for i in range(21)]
        self.storage.append_ssh_ai_message(ids[0], "user", "旧消息")
        left = self.storage.list_ssh_ai_sessions("h1")
        self.assertEqual(len(left), 20)
        # 同一毫秒创建：排序带 id DESC 兜底，最旧（id 最小）必被删
        self.assertNotIn(ids[0], [s["id"] for s in left])
        # 级联：被删会话的消息一并删除
        self.assertEqual(self.storage.get_ssh_ai_messages(ids[0]), [])

    def test_message_limit_200_drops_oldest(self):
        sid = self.storage.add_ssh_ai_session("h1", "机", "长会话")
        for i in range(205):
            self.storage.append_ssh_ai_message(sid, "assistant", f"m{i}")
        msgs = self.storage.get_ssh_ai_messages(sid)
        self.assertEqual(len(msgs), 200)
        self.assertEqual(msgs[0]["content"], "m5")
        self.assertEqual(msgs[-1]["content"], "m204")

    def test_append_touches_session_updated_at(self):
        sid = self.storage.add_ssh_ai_session("h1", "机", "顶上来")
        before = self.storage.get_ssh_ai_session(sid)["updated_at"]
        self.storage.append_ssh_ai_message(sid, "user", "新消息")
        after = self.storage.get_ssh_ai_session(sid)["updated_at"]
        self.assertGreaterEqual(after, before)
        # 顶上来的会话在列表里排第一（后续会话 updated_at 更新）
        self.storage.add_ssh_ai_session("h1", "机", "后来者")
        self.assertEqual(self.storage.list_ssh_ai_sessions("h1")[0]["title"],
                         "后来者")

    def test_delete_manual_cascade_and_miss(self):
        sid = self.storage.add_ssh_ai_session("h1", "机", "待删")
        self.storage.append_ssh_ai_message(sid, "user", "内容")
        self.assertTrue(self.storage.delete_ssh_ai_session(sid))
        self.assertIsNone(self.storage.get_ssh_ai_session(sid))
        self.assertEqual(self.storage.get_ssh_ai_messages(sid), [])
        self.assertFalse(self.storage.delete_ssh_ai_session(sid))


if __name__ == "__main__":
    unittest.main()
