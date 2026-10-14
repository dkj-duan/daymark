"""静默写坏数据的两个入口：章节定位回落写错章、伏笔账本先删后建被清空。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.novels import agent as na
from vigil.novels import flow as novels_flow
from vigil.novels import run as novels_run
from vigil.novels import session as ns
from vigil.storage import Storage


class ChapterResolveTest(unittest.TestCase):
    """显式章号查不到时必须失败，不能回落到「第一个空章/末章」。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.uid = self.storage.add_novel(title="糖砂与灶台")["uid"]
        self.ch1 = self.storage.add_chapter(self.uid, title="第1章")
        self.ch2 = self.storage.add_chapter(self.uid, title="第2章")
        self.storage.update_chapter(self.ch1["id"], body="已有正文")

    def tearDown(self):
        self.storage.close()

    def test_explicit_missing_id_returns_none(self):
        got = novels_flow._resolve_chapter(self.storage, self.uid, 99999)
        self.assertIsNone(got)          # 关键：不回落到空章/末章

    def test_explicit_valid_id_still_wins(self):
        got = novels_flow._resolve_chapter(self.storage, self.uid,
                                           self.ch2["id"])
        self.assertEqual(got["id"], self.ch2["id"])

    def test_no_id_keeps_fallback_chain(self):
        # 没给 id：仍按「第 N 章 → 空章 → 末章」兜底（便利路径不受影响）
        got = novels_flow._resolve_chapter(self.storage, self.uid, None,
                                           "写第2章")
        self.assertEqual(got["id"], self.ch2["id"])
        got = novels_flow._resolve_chapter(self.storage, self.uid, None)
        self.assertEqual(got["id"], self.ch2["id"])   # 空章优先

    def test_write_action_refuses_bad_chapter(self):
        r = novels_flow.run_generation_action(
            self.storage, self.uid, "write_chapter",
            {"chapter_id": 99999}, {"api_key": "k"}, {})
        self.assertFalse(r["ok"])
        self.assertIn("不存在", r["summary"])
        # 两章正文都没被动过
        self.assertEqual((self.storage.get_chapter(self.ch1["id"]) or {})["body"],
                         "已有正文")
        self.assertEqual((self.storage.get_chapter(self.ch2["id"]) or {})["body"],
                         "")

    def test_run_and_audit_refuses_bad_chapter(self):
        ctx = na.ToolContext(storage=self.storage, novel_uid=self.uid,
                             cfg={"api_key": "k"})
        r = na._run_and_audit(ctx, "review_chapter", "review_chapter",
                              {"chapter_id": 99999})
        self.assertFalse(r["ok"])
        self.assertIn("不存在", r["error"])

    def test_session_set_summary_refuses_bad_chapter(self):
        logs = []
        # `_do_action` 返回 bool，失败原因进 logs
        ok = ns._do_action(self.storage, self.uid,
                           {"kind": "set_summary", "chapter_id": 99999,
                            "summary": "写错章了"}, {}, {}, logs)
        self.assertFalse(ok)
        self.assertTrue(any("99999" in x and "不存在" in x for x in logs), logs)
        self.assertEqual((self.storage.get_chapter(self.ch1["id"]) or {})
                         .get("summary") or "", "")
        # 合法 id 照常写入
        ok2 = ns._do_action(self.storage, self.uid,
                            {"kind": "set_summary",
                             "chapter_id": self.ch1["id"],
                             "summary": "第一章摘要"}, {}, {}, [])
        self.assertTrue(ok2)
        self.assertEqual((self.storage.get_chapter(self.ch1["id"]) or {})
                         .get("summary"), "第一章摘要")


class ReplaceForeshadowsTest(unittest.TestCase):
    """账本重做必须先构建校验新卡，再删旧卡——中途出错不能清空账本。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.uid = self.storage.add_novel(title="糖砂与灶台")["uid"]
        for name in ("断线的红绳", "灶台上的半张纸"):
            self.storage.add_bible(self.uid, "foreshadow", name=name,
                                   content="细节", extras={"status": "planned",
                                                          "fb": 1})

    def tearDown(self):
        self.storage.close()

    def _fbs(self):
        return self.storage.list_bible(self.uid, "foreshadow")

    def test_bad_strength_does_not_wipe_ledger(self):
        logs = []
        # strength 写成中文：老实现在删光旧卡后抛 ValueError → 账本被清空
        ok = ns._do_action(self.storage, self.uid,
                           {"kind": "replace_foreshadows", "items": [
                               {"name": "新坑", "strength": "高"}]},
                           {}, {}, logs)
        self.assertTrue(ok, logs)
        names = [c["name"] for c in self._fbs()]
        self.assertEqual(names, ["新坑"])       # 正常重做
        self.assertEqual(self._fbs()[0]["extras"]["strength"], 5)  # 收敛成默认值

    def test_all_items_invalid_keeps_old_ledger(self):
        logs = []
        ok = ns._do_action(self.storage, self.uid,
                           {"kind": "replace_foreshadows", "items": [
                               {"content": "没有名字"}, "不是对象"]},
                           {}, {}, logs)
        self.assertFalse(ok)
        names = sorted(c["name"] for c in self._fbs())
        self.assertEqual(names, ["断线的红绳", "灶台上的半张纸"])   # 旧账本完好

    def test_not_a_list_keeps_old_ledger(self):
        logs = []
        ok = ns._do_action(self.storage, self.uid,
                           {"kind": "replace_foreshadows", "items": "瞎写"},
                           {}, {}, logs)
        self.assertFalse(ok)
        self.assertEqual(len(self._fbs()), 2)


class NovelBusyClaimTest(unittest.TestCase):
    """这本书「在忙什么」只有一个真相（novels_run.claim），且占用必须原子。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.uid = self.storage.add_novel(title="糖砂与灶台")["uid"]

    def tearDown(self):
        self.storage.close()
        novels_run.release("u-x")          # 测试间不串占用

    def test_claim_is_atomic_and_released(self):
        from vigil.novels import run as run
        self.assertEqual(run.claim(self.uid, "批量生成"), "")
        self.assertEqual(run.busy(self.uid), "批量生成")
        # 第二次占用被拒，返回占用者（前端据此提示）
        self.assertEqual(run.claim(self.uid, "自动续写"), "批量生成")
        run.release(self.uid)
        self.assertEqual(run.busy(self.uid), "")
        self.assertEqual(run.claim(self.uid, "自动续写"), "")

    def test_agent_started_run_blocks_batch(self):
        """会话里让智能体开的续写，也要挡住批量入口（以前两张表互相看不见）。"""
        from vigil.novels import run as run
        self.assertEqual(run.claim(self.uid, run.CLAIM_RUN), "")
        self.assertEqual(run.busy(self.uid), run.CLAIM_RUN)
        with self.assertRaises(RuntimeError):
            run.start(self.storage, self.uid, {"api_key": "k"}, None,
                      goal="推进", max_chapters=1)

    def test_batch_endpoint_refuses_while_run_active(self):
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        import threading as _th
        from vigil.novels import run as run
        self.storage.add_chapter(self.uid, title="第1章")
        scheduler = Scheduler(self.storage, Notifier(self.storage),
                              _th.Event())
        api = Api(self.storage, scheduler, Notifier(self.storage), self_port=1)
        self.storage.set_setting("llm", {"default_id": "c1", "connections": [
            {"id": "c1", "provider": "openai", "api_key": "k",
             "model": "m"}]})
        try:
            self.assertEqual(run.claim(self.uid, run.CLAIM_RUN), "")
            with self.assertRaises(Exception) as cm:
                api.handle("POST", f"/api/novels/{self.uid}/generate-batch",
                           {}, {"from": 1, "to": 1})
            self.assertIn("进行", str(cm.exception))
        finally:
            run.release(self.uid)
            scheduler.stop()


if __name__ == "__main__":
    unittest.main()
