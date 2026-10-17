"""静默写坏数据的两个入口：章节定位回落写错章、伏笔账本先删后建被清空。"""
import os
import sys
import unittest
from unittest import mock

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


class RunStartClaimRaceTest(unittest.TestCase):
    """novel_run_start 并发双发：败者的失败分支只许释放**自己**的占用。

    老实现的 busy 快筛与 run.start 内部 claim 不原子（ThreadingHTTPServer 下
    双击/双窗并发是常态）：两个请求同时过检查 → 一个占上、另一个 claim 抛
    RuntimeError → except 却把**胜者**的任务镜像 pop 掉、占位 release 掉 →
    互斥失效（两个线程写同一批章）+ 正在跑的任务 batch-status 404。
    """

    def setUp(self):
        import threading as _th
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        self.storage = Storage(":memory:")
        self.uid = self.storage.add_novel(title="糖砂与灶台")["uid"]
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   _th.Event())
        self.api = Api(self.storage, self.scheduler, Notifier(self.storage),
                       self_port=1)
        self.storage.set_setting("llm", {
            "default_id": "c1",
            "connections": [{"id": "c1", "name": "假", "provider": "openai",
                             "base_url": "https://api.openai.com",
                             "model": "m", "api_key": "k"}]})

    def tearDown(self):
        self.scheduler.stop()
        self.api._novel_batch_jobs().clear()
        novels_run.release(self.uid)      # 测试间不串占用
        self.storage.close()

    def test_loser_never_releases_winner_claim_or_mirror(self):
        """模拟 TOCTOU：败者任何失败分支都不许动胜者的占用与镜像。"""
        winner_job = {"kind": "run", "running": True, "done": False,
                      "error": None}
        # 模拟胜者 A：已完成「占位 + 登记镜像」、正要起跑（并发窗口）
        self.assertEqual(novels_run.claim(self.uid, novels_run.CLAIM_RUN), "")
        self.api._novel_batch_jobs()[self.uid] = winner_job
        # B 与 A 同时过了 busy 快筛（TOCTOU：快筛时 A 还没占上）
        with mock.patch.object(self.api, "_novel_busy", return_value=""):
            with self.assertRaises(Exception) as cm:
                self.api.handle("POST", f"/api/novels/{self.uid}/run/start",
                                {}, {"max_chapters": 1})
        self.assertIn("已有任务", str(cm.exception))
        self.assertEqual(novels_run.busy(self.uid), novels_run.CLAIM_RUN,
                         "败者不许释放胜者的占用")
        self.assertIs(self.api._novel_batch_jobs().get(self.uid), winner_job,
                      "败者不许覆盖/弹掉胜者的任务镜像")

    def test_failed_launch_releases_only_its_own_claim_and_mirror(self):
        """已占上但起跑失败：放掉自己的位、不留僵尸镜像。"""
        with mock.patch.object(novels_run, "start",
                               side_effect=RuntimeError("起跑炸了")):
            with self.assertRaises(Exception):
                self.api.handle("POST", f"/api/novels/{self.uid}/run/start",
                                {}, {"max_chapters": 1})
        self.assertEqual(novels_run.busy(self.uid), "",
                         "起跑失败要放掉自己占的位")
        self.assertNotIn(self.uid, self.api._novel_batch_jobs(),
                         "起跑失败不留僵尸镜像")

    def test_concurrent_double_send_keeps_single_winner(self):
        """真·并发双发（屏障卡在「快筛后、占位前」）：只有一个赢家，败者不拆台。"""
        import threading as _th
        import time as _time
        barrier = _th.Barrier(2)
        release_run = _th.Event()
        results = {}

        def fake_llm(action=""):
            barrier.wait(timeout=5)      # 两个请求同时停在「快筛之后、占位之前」
            return ({"api_key": "k", "model": "m"}, {})

        def hold_loop(*_a, **_kw):
            release_run.wait(timeout=5)  # 占位一直挂着，模拟任务进行中

        def send(i):
            try:
                results[i] = ("ok", self.api.handle(
                    "POST", f"/api/novels/{self.uid}/run/start", {},
                    {"max_chapters": 1}))
            except Exception as e:   # noqa: BLE001 - 测试收集败者回执
                results[i] = ("err", e)

        try:
            with mock.patch.object(self.api, "_novel_llm",
                                   side_effect=fake_llm), \
                 mock.patch.object(novels_run, "_loop_inner",
                                   side_effect=hold_loop):
                ts = [_th.Thread(target=send, args=(i,)) for i in (1, 2)]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join(timeout=5)
                self.assertEqual(sorted(r[0] for r in results.values()),
                                 ["err", "ok"], results)
                errs = [r for r in results.values() if r[0] == "err"]
                self.assertIn("已有任务", str(errs[0][1]))
                self.assertEqual(novels_run.busy(self.uid),
                                 novels_run.CLAIM_RUN,
                                 "赢家的占用必须还在")
                mirror = self.api._novel_batch_jobs().get(self.uid)
                self.assertTrue(mirror and mirror.get("running"),
                                "赢家的镜像必须还在（batch-status 可查）")
        finally:
            release_run.set()
        for _ in range(100):
            if not novels_run.is_running(self.uid):
                break
            _time.sleep(0.02)


class SessionJobHygieneTest(unittest.TestCase):
    """会话 job 登记顺序：配置解析在前、登记在后，没登记成功就不许有残留。

    老实现先 `self._ai_jobs()[job_id] = job` 再 `self._novel_llm()`——未配 Key
    抛错后 _ai_jobs 留下 done:False 的僵尸，/api/novels/ai/active 永远吐
    「进行中」，前端挂上一个根本不存在的任务一直轮询。"""

    def setUp(self):
        import threading as _th
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, _th.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=1)
        self.novel = self.storage.add_novel(title="糖砂与灶台")
        self.sess = self.storage.add_session(self.novel["uid"], "主会话")

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def test_no_key_leaves_no_zombie_job(self):
        with self.assertRaises(Exception) as cm:
            self.api.handle(
                "POST", f"/api/novels/sessions/{self.sess['id']}/messages",
                {}, {"text": "写第2章"})
        self.assertIn("未配置", str(cm.exception))
        self.assertEqual(self.api._ai_jobs(), {},
                         "配置解析失败就不许登记出僵尸 job")
        _, d = self.api.handle("GET", "/api/novels/ai/active",
                               {"uid": self.novel["uid"]}, {})
        self.assertEqual(d["jobs"], [], "ai/active 不该吐「进行中」")


if __name__ == "__main__":
    unittest.main()
