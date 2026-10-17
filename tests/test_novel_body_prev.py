"""生成中的正文改动要可还原因：body_prev 暂存 + 终稿不许盖掉别人的改动。

背景：正文生成时每 2.5s 就把半截正文写进 `body`（打字机效果），
所以 ① 覆盖前必须留一份「生成前的正文」（崩溃/强退后只是半章）；
② 收尾定稿也不能无条件覆盖——生成期间用户保存过的版本要留住。
"""
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.novels import flow as novels_flow
from vigil.api import Api
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage

OLD_BODY = "他掀开锅盖，蒸汽扑了满脸，糖已经化了一半。" * 12
NEW_BODY = "林昭把火关到最小，等着最后一点糖浆挂上勺背。" * 12


class BodyPrevStorageTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.uid = self.storage.add_novel(title="糖砂与灶台")["uid"]
        self.cid = self.storage.add_chapter(self.uid, title="第1章")["id"]

    def tearDown(self):
        self.storage.close()

    def test_light_rows_expose_has_prev_without_body(self):
        self.storage.update_chapter(self.cid, body=OLD_BODY, body_prev="上一版")
        rows = self.storage.list_chapters(self.uid, with_body=False)
        self.assertIsNone(rows[0]["body"])       # 轻量行不带正文
        self.assertTrue(rows[0]["has_prev"])     # 但知道「有上一版」

    def test_has_prev_false_when_no_prev(self):
        self.storage.update_chapter(self.cid, body=OLD_BODY)
        rows = self.storage.list_chapters(self.uid, with_body=False)
        self.assertFalse(rows[0]["has_prev"])


class FlowBodyPrevTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   threading.Event())
        self.uid = self.storage.add_novel(title="糖砂与灶台")["uid"]
        self.cid = self.storage.add_chapter(self.uid, title="第1章")["id"]
        self.storage.update_chapter(self.cid, body=OLD_BODY, card={
            "outline": "开头", "conflict": "缺糖", "characters": ["林昭"],
            "target_words": 3000})
        self.issues = []
        outer = self

        class _Rep(novels_flow.FlowReporter):
            def issue(self, item):
                outer.issues.append(item)

        self.rep = _Rep()

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def _run(self, hook=None):
        """跑一次单章闭环：invoke 被替换成「流式推一遍 → 返回终稿」。"""
        def fake_invoke(_s, _u, cid, action, _cfg, _scene, **kw):
            if action != "gen_chapter":
                return "", None, {}
            cb = kw.get("on_delta")
            if cb:
                cb(NEW_BODY, "")            # 触发 live_write（2.5s 暂存路径）
            if hook:
                hook()                      # 模拟「生成期间别人改了正文」
            return NEW_BODY, None, {}

        with mock.patch.object(novels_flow, "invoke", fake_invoke):
            return novels_flow.run_chapter_flow(
                self.storage, self.uid, self.cid, {"api_key": "k"},
                {"tools_enabled": False, "auto_polish": False, "loop_rounds": 0},
                reporter=self.rep, auto_review=False)

    def test_generation_stashes_previous_body(self):
        self._run()
        ch = self.storage.get_chapter(self.cid)
        self.assertIn("林昭把火关到最小", ch["body"])      # 新正文落库
        self.assertIn("他掀开锅盖", ch["body_prev"])       # 上一版留下了

    def test_final_write_does_not_clobber_external_edit(self):
        """生成期间用户保存过：终稿不许覆盖，并报一条 issue。"""
        def other_writer():
            self.storage.update_chapter(self.cid, body="用户手改的这一版" * 20)

        self._run(hook=other_writer)
        ch = self.storage.get_chapter(self.cid)
        self.assertIn("用户手改的这一版", ch["body"])       # 用户版保住了
        self.assertNotIn("林昭把火关到最小", ch["body"])
        self.assertTrue(any(i.get("type") == "concurrent_edit"
                            for i in self.issues), self.issues)

    def test_no_external_edit_still_overwrites(self):
        self._run()
        ch = self.storage.get_chapter(self.cid)
        self.assertIn("林昭把火关到最小", ch["body"])
        self.assertFalse([i for i in self.issues
                          if i.get("type") == "concurrent_edit"])


class ActionBodyGuardTest(unittest.TestCase):
    """写整章/润色收尾同一道并发闸：用户保存过的正文不许被 AI 终稿盖掉。

    以前这道闸只有 run_chapter_flow 终稿一处：会话/智能体走
    run_generation_action 的整章覆盖写是无条件 update_chapter，用户在编辑器
    里的并发保存会被静默盖掉。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.uid = self.storage.add_novel(title="糖砂与灶台")["uid"]
        self.cid = self.storage.add_chapter(self.uid, title="第1章")["id"]
        self.storage.update_chapter(self.cid, body=OLD_BODY)

    def tearDown(self):
        self.storage.close()

    def _fake_llm(self, messages, cfg, temperature=None, max_tokens=None,
                  **kw):
        # 模拟「LLM 在生成的这几秒里，用户在编辑器里保存了一版」
        self.storage.update_chapter(self.cid, body="用户手改的这一版" * 20)
        return (NEW_BODY, None)

    def test_write_chapter_does_not_clobber_concurrent_save(self):
        with mock.patch("vigil.reports.llm_call", side_effect=self._fake_llm):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "write_chapter",
                {"chapter_id": self.cid, "prompt": "改写"},
                {"api_key": "k", "model": "m"})
        self.assertTrue(r["ok"], r)
        self.assertIn("未覆盖", r["summary"])     # 不许静默当成写成功
        ch = self.storage.get_chapter(self.cid)
        self.assertIn("用户手改的这一版", ch["body"], "并发保存的正文要保住")
        self.assertNotIn("林昭把火关到最小", ch["body"])

    def test_polish_chapter_does_not_clobber_concurrent_save(self):
        with mock.patch("vigil.reports.llm_call", side_effect=self._fake_llm):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "polish_chapter",
                {"chapter_id": self.cid, "prompt": "润色"},
                {"api_key": "k", "model": "m"})
        self.assertIn("未覆盖", r["summary"])
        ch = self.storage.get_chapter(self.cid)
        self.assertIn("用户手改的这一版", ch["body"])

    def test_no_external_edit_still_writes(self):
        with mock.patch("vigil.reports.llm_call",
                        return_value=(NEW_BODY, None)):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "write_chapter",
                {"chapter_id": self.cid, "prompt": "改写"},
                {"api_key": "k", "model": "m"})
        self.assertIn("已改写", r["summary"])
        self.assertIn("林昭把火关到最小",
                      self.storage.get_chapter(self.cid)["body"])


class RestorePrevApiTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   threading.Event())
        self.api = Api(self.storage, self.scheduler, Notifier(self.storage),
                       self_port=1)
        self.uid = self.storage.add_novel(title="糖砂与灶台")["uid"]
        self.cid = self.storage.add_chapter(self.uid, title="第1章")["id"]

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None):
        return self.api.handle(method, path, {}, body or {})

    def test_restore_swaps_body_and_prev(self):
        self.storage.update_chapter(self.cid, body="半章草稿", body_prev="完整旧版")
        _st, d = self.call("POST", f"/api/novels/chapters/{self.cid}/restore-prev")
        self.assertEqual(d["chapter"]["body"], "完整旧版")
        self.assertEqual(d["chapter"]["body_prev"], "半章草稿")
        # 再点一次换回来（还原错了不丢数据）
        _st, d2 = self.call("POST", f"/api/novels/chapters/{self.cid}/restore-prev")
        self.assertEqual(d2["chapter"]["body"], "半章草稿")
        self.assertEqual(d2["chapter"]["body_prev"], "完整旧版")

    def test_restore_without_prev_is_400(self):
        self.storage.update_chapter(self.cid, body="只有这一版")
        with self.assertRaises(Exception) as cm:
            self.call("POST", f"/api/novels/chapters/{self.cid}/restore-prev")
        self.assertIn("上一版", str(cm.exception))

    def test_restore_missing_chapter_is_404(self):
        with self.assertRaises(Exception) as cm:
            self.call("POST", "/api/novels/chapters/999999/restore-prev")
        self.assertIn("章节不存在", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
