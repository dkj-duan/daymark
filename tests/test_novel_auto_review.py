"""正文改动后的「防抖自动重评」：

用户要求 B 方案——选段润色/改写这类**真的改了正文**的操作用不着手动点「审查」，
服务端隔一会儿悄悄重评一次，最后显示的分就是最新的；**没变就不许标待重评**。
"""
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage
from vigil.api import novels as api_novels
from vigil.novels import flow as novels_flow


class AutoReviewTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)
        _, d = self.call("POST", "/api/novels", {"title": "潮痕"})
        self.uid = d["novel"]["uid"]
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第一章", "outline": "回城"})
        self.cid = d["chapter"]["id"]
        # 配一条假连接（只为「配没配」检查通过；真正的 LLM 调用会被 mock 掉）
        self.storage.set_setting("llm", {
            "connections": [{"id": "c1", "name": "假", "provider": "deepseek",
                             "base_url": "https://api.deepseek.com",
                             "model": "deepseek-flash", "api_key": "k"}],
            "default_id": "c1", "api_key": "k", "provider": "deepseek",
            "base_url": "https://api.deepseek.com", "model": "deepseek-flash"})
        self.storage.update_chapter(
            self.cid, body="第一版正文。", card={"conflict": "奔丧",
                                                "match_score": 88})

    def tearDown(self):
        with api_novels._AUTO_REVIEW_LOCK:
            for t in list(api_novels._AUTO_REVIEW_TIMERS.values()):
                t.cancel()
            api_novels._AUTO_REVIEW_TIMERS.clear()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def _put(self, body):
        return self.call("PUT", f"/api/novels/chapters/{self.cid}", body)

    def test_changed_body_schedules_debounced_review(self):
        self._put({"body": "改过的正文，多了几个字。"})
        with api_novels._AUTO_REVIEW_LOCK:
            self.assertIn(self.cid, api_novels._AUTO_REVIEW_TIMERS,
                          "正文真变了应排一次自动重评")
            first = api_novels._AUTO_REVIEW_TIMERS[self.cid]
        # 再改一次：同一章只保留最后一个定时（防抖）
        self._put({"body": "又改了一次的正文。"})
        with api_novels._AUTO_REVIEW_LOCK:
            self.assertIsNot(api_novels._AUTO_REVIEW_TIMERS.get(self.cid), first)
        card = self.storage.get_chapter(self.cid)["card"]
        self.assertEqual(card.get("match_score"), 88, "旧分保留")
        self.assertTrue(card.get("match_score_stale"))

    def test_same_body_does_not_schedule_or_stale(self):
        """送同一份正文（自动保存/无改动的回写）→ 不标 stale、也不排重评。"""
        cur = self.storage.get_chapter(self.cid)["body"]
        self._put({"body": cur})
        card = self.storage.get_chapter(self.cid)["card"]
        self.assertNotIn("match_score_stale", card)
        with api_novels._AUTO_REVIEW_LOCK:
            self.assertNotIn(self.cid, api_novels._AUTO_REVIEW_TIMERS)

    def test_auto_review_refreshes_score(self):
        """静默重评跑一次：分数按新结论重算并清掉 stale。"""
        self._put({"body": "改过的正文。"})
        verdict = ('{"issues":[{"type":"text","detail":"一句语病",'
                   '"quote":"改过的正文。"}],"score":90}')
        with mock.patch("vigil.reports.llm_call",
                        return_value=(verdict, None)):
            self.api._auto_review_now(self.uid, self.cid)
        card = self.storage.get_chapter(self.cid)["card"]
        self.assertEqual(card.get("match_score"), 95,
                         "conflict 1 项全过 100，语病 −5")
        self.assertNotIn("match_score_stale", card)
        self.assertEqual(card.get("match_score_ai"), 90)
        with api_novels._AUTO_REVIEW_LOCK:
            self.assertNotIn(self.cid, api_novels._AUTO_REVIEW_TIMERS)

    def test_auto_review_skips_when_book_busy(self):
        """书在跑任务时不抢（那边的收尾终审会刷新分）。"""
        self._put({"body": "改过的正文。"})
        with mock.patch.object(novels_flow, "_review_and_persist") as spy, \
             mock.patch("vigil.novels.run.busy", return_value=True):
            self.api._auto_review_now(self.uid, self.cid)
        spy.assert_not_called()

    def test_no_llm_key_no_timer(self):
        """没配 AI 时不排定时器（省得每次保存都起个必然失败的线程）。"""
        self.storage.set_setting("llm", {})
        self._put({"body": "又改了的正文。"})
        with api_novels._AUTO_REVIEW_LOCK:
            self.assertNotIn(self.cid, api_novels._AUTO_REVIEW_TIMERS)

    def test_re_save_during_review_keeps_stale(self):
        """评审期间用户又保存了一次：旧评审不许清 stale、不许写这轮分数。

        评审是 10~60s 的 LLM 调用——期间新正文被标 stale + 排新定时，而旧评审
        落库时若清掉 stale、写上旧分：15 秒后新定时看到 stale 已清直接 return，
        新正文就永远挂着上一版的分（2026-10 真实竞态）。"""
        self._put({"body": "改过的正文。"})       # V2：标 stale + 排防抖定时

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            # 评审 LLM 跑的这几秒里，用户又保存了第三版正文
            self._put({"body": "评审期间又保存的第三版正文。"})
            return ('{"issues":[{"type":"text","detail":"一句语病",'
                    '"quote":"改过的正文。"}],"score":90}', None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            self.api._auto_review_now(self.uid, self.cid)
        card = self.storage.get_chapter(self.cid)["card"]
        self.assertTrue(card.get("match_score_stale"),
                        "正文被改过：stale 保留，等对新正文重评")
        self.assertEqual(card.get("match_score"), 88,
                         "这轮分数对应上一版正文，不许落库冒充新分")
        # 新定时（防抖重评）随后跑一次：新正文拿到自己的新分、stale 清掉
        with mock.patch("vigil.reports.llm_call",
                        return_value=('{"issues":[],"score":95}', None)):
            self.api._auto_review_now(self.uid, self.cid)
        card = self.storage.get_chapter(self.cid)["card"]
        self.assertNotIn("match_score_stale", card)
        self.assertEqual(card.get("match_score"), 100)
        self.assertEqual(card.get("match_score_ai"), 95)


if __name__ == "__main__":
    unittest.main()
