"""SSH AI 聊天存档测试：会话/消息 CRUD、按主机分组、20 会话与 200 消息限流、手动级联删除。"""
import os
import sys
import tempfile
import threading  # noqa: E402
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api  # noqa: E402
from vigil.api.common import ApiError  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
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
        # 最旧会话先建、消息在它仍存活时写入；其后创建的会话 updated_at
        # 必不早于写入时刻，故第 21 个触发修剪时它必是最旧、必被删。
        # 同一毫秒时靠 id DESC 兜底，id 最小也必先删——级联断言非空跑。
        ids = [self.storage.add_ssh_ai_session("h1", "机", "t0")]
        self.storage.append_ssh_ai_message(ids[0], "user", "旧消息")
        for i in range(1, 21):
            ids.append(self.storage.add_ssh_ai_session("h1", "机", f"t{i}"))
        left = self.storage.list_ssh_ai_sessions("h1")
        self.assertEqual(len(left), 20)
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
        time.sleep(0.002)
        self.storage.append_ssh_ai_message(sid, "user", "新消息")
        after = self.storage.get_ssh_ai_session(sid)["updated_at"]
        self.assertGreater(after, before)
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


class SshAiHistoryApiTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()
        self.tmp.cleanup()

    def _call(self, method, path, body=None):
        return self.api.handle(method, path, {}, body or {})

    def test_save_list_messages_delete_roundtrip(self):
        # 首条消息建会话（无 session_id），标题取内容前 30 字
        status, d = self._call("POST", "/api/ssh/ai/session/save", {
            "host_key": "h1", "host_label": "生产机",
            "role": "user", "content": "磁盘满了怎么快速定位？进程占用很高那种情况",
        })
        self.assertEqual(status, 200)
        sid = d["session_id"]
        self.assertTrue(sid)

        # 追加 assistant 消息复用 session_id
        _, d2 = self._call("POST", "/api/ssh/ai/session/save", {
            "session_id": sid, "host_key": "h1", "host_label": "生产机",
            "role": "assistant", "content": "先 df -h", "reasoning": "看根分区",
            "error": False,
        })
        self.assertEqual(d2["session_id"], sid)

        # 按主机列表：只回 h1 分组，标题为截断后的首条消息
        _, d3 = self.api.handle("GET", "/api/ssh/ai/sessions",
                                {"host": ["h1"]}, {})
        self.assertEqual(len(d3["sessions"]), 1)
        self.assertEqual(d3["sessions"][0]["title"],
                         "磁盘满了怎么快速定位？进程占用很高那种情况"[:30])

        # 拉消息
        _, d4 = self.api.handle("GET", "/api/ssh/ai/session/messages",
                                {"session_id": [str(sid)]}, {})
        self.assertEqual(len(d4["messages"]), 2)
        self.assertEqual(d4["messages"][1]["reasoning"], "看根分区")
        self.assertIs(d4["messages"][1]["error"], False)

        # 删除
        _, d5 = self._call("POST", "/api/ssh/ai/session/delete",
                           {"session_id": sid})
        self.assertTrue(d5["ok"])
        self.assertEqual(self.storage.list_ssh_ai_sessions("h1"), [])

    def test_api_validation(self):
        with self.assertRaises(Exception):
            self._call("POST", "/api/ssh/ai/session/save",
                       {"host_key": "h1", "role": "user", "content": ""})
        with self.assertRaises(Exception):
            self._call("POST", "/api/ssh/ai/session/save",
                       {"host_key": "h1", "role": "system", "content": "x"})
        with self.assertRaises(Exception):
            self._call("POST", "/api/ssh/ai/session/delete",
                       {"session_id": 999999})
        with self.assertRaises(Exception):
            self.api.handle("GET", "/api/ssh/ai/session/messages",
                            {"session_id": ["999999"]}, {})

    def test_preview_reads_only_selected_file(self):
        manager = self.api._ssh_manager()
        with patch.object(manager, "sftp_read_head", return_value="sample") as read:
            body = {"session_id": "s1", "path": "/srv/app.log"}
            _, result = self._call("POST", "/api/ssh/ai/file-preview", body)
            self.assertEqual(result, {"ok": True, "text": "sample"})
            read.assert_called_once_with("s1", "/srv/app.log")
            read.return_value = "data\x00"
            with self.assertRaises(ApiError):
                self._call("POST", "/api/ssh/ai/file-preview", body)
            self.assertFalse(self.api._ssh_ai_jobs())

    def test_review_sends_edited_excerpt_without_reading_file_again(self):
        self._call("POST", "/api/ssh/ai/memory/save", {"scope": "*", "content": "private note"})
        with patch.object(self.api._ssh_manager(), "sftp_read_head") as read, \
             patch("vigil.settings_contract.llm_config", return_value={"api_key": "stub"}), \
             patch("vigil.reports.llm_call_stream", return_value=("", "", None)) as stream:
            _, result = self._call("POST", "/api/ssh/ai", {
                "session_id": "s1", "prompt": "解释", "file_excerpt": "edited only"})
            self.api._ssh_ai_jobs()[result["job_id"]]["thread"].join(3)
            read.assert_not_called()
            messages = stream.call_args.args[0]
            self.assertNotIn("private note", str(messages))
            self.assertEqual(messages[-2]["role"], "user")
            self.assertIn("edited only", messages[-2]["content"])
            self.assertEqual(messages[-1]["content"], "解释")

    def test_review_rejects_invalid_or_mixed_context(self):
        for extra in [{"file_excerpt": ""}, {"file_excerpt": "x" * 8193},
                      {"include_file": "/srv/full"}, {"include_screen": True},
                      {"include_snapshot": True}, {"history": [{"role": "user", "content": "prior"}]}]:
            with self.subTest(keys=list(extra)), self.assertRaises(ApiError):
                self._call("POST", "/api/ssh/ai", {
                    "session_id": "s1", "prompt": "解释", "file_excerpt": "excerpt", **extra})

    def test_generation_route_still_requires_prompt(self):
        # 生成链路不改：空 prompt 仍报错（防本任务误伤 S5 的解耦约束）
        with self.assertRaises(Exception):
            self._call("POST", "/api/ssh/ai", {"prompt": ""})

    def test_sessions_host_id_parsing(self):
        class S:  # noqa: D401 - 最小桩
            host_key = "h42"
        self.assertEqual(self.api._ssh_sessions_host_id(S()), 42)
        S.host_key = "root@1.2.3.4:22"
        self.assertIsNone(self.api._ssh_sessions_host_id(S()))
        S.host_key = ""
        self.assertIsNone(self.api._ssh_sessions_host_id(S()))


class SshHostAndForwardStorageTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.storage.close()
        self.tmp.cleanup()

    def test_host_group_os_roundtrip(self):
        hid = self.storage.add_ssh_host(
            "生产机", "10.0.0.8", 22, "root", "password",
            password="pw", group_name="生产环境")
        self.storage.set_ssh_host_os(hid, "Linux")
        row = self.storage.get_ssh_host(hid)
        self.assertEqual(row["group_name"], "生产环境")
        self.assertEqual(row["os"], "Linux")
        listed = self.storage.list_ssh_hosts()
        self.assertEqual(listed[0]["group_name"], "生产环境")
        self.assertEqual(listed[0]["os"], "Linux")
        self.storage.update_ssh_host(hid, {"group_name": "开发环境"})
        self.assertEqual(self.storage.get_ssh_host(hid)["group_name"], "开发环境")

    def test_host_group_defaults_empty(self):
        hid = self.storage.add_ssh_host(
            "x", "1.2.3.4", 22, "root", "password", password="pw")
        row = self.storage.get_ssh_host(hid)
        self.assertEqual(row["group_name"], "")
        self.assertEqual(row["os"], "")

    def test_forward_crud(self):
        fid = self.storage.add_ssh_forward(
            "h1", "本地库", 15432, "127.0.0.1", 5432)
        row = self.storage.get_ssh_forward(fid)
        self.assertEqual(row["name"], "本地库")
        self.assertEqual(row["listen_port"], 15432)
        self.assertTrue(self.storage.update_ssh_forward(
            fid, {"listen_port": 15433, "name": "库2"}))
        row = self.storage.get_ssh_forward(fid)
        self.assertEqual((row["listen_port"], row["name"]), (15433, "库2"))
        self.storage.add_ssh_forward("h2", "b", 8080, "10.0.0.9", 80)
        self.assertEqual(
            [f["id"] for f in self.storage.list_ssh_forwards("h1")], [fid])
        self.assertTrue(self.storage.delete_ssh_forward(fid))
        self.assertIsNone(self.storage.get_ssh_forward(fid))
        self.assertFalse(self.storage.delete_ssh_forward(fid))


if __name__ == "__main__":
    unittest.main()
