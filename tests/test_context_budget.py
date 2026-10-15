"""会话上下文预算与自动压缩（`vigil/context_budget.py`）。

带会话记忆的 AI 链（小说会话 / SSH AI / 自动化编排 / 报告精修）每轮都要把之前的
对话一起发过去。这里锁住四件事：
1. **默认零行为变化**——两个设置都留 0 时一律不压缩，与没有这个设置时完全一致；
2. 越过临界只压**最早**的几轮，最近原文保底留住；
3. 摘要失败退回直接截断并写 WARNING（降级不许静默）；
4. 滚动 memo 认指纹——会话被改写就重算，绝不拿旧摘要糊新历史。
最后一组是文本契约：四条链必须都走这一个实现，别出现第二套截断口径。
"""
import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import context_budget as cb
from vigil import reports
from vigil.storage import Storage

CFG = {"provider": "custom", "base_url": "https://gw.local/v1",
       "model": "m", "api_key": "k"}
# 三条链共用的一个「必然越界」的预算：窗口 5 万 token、临界 2 万
TIGHT = (50_000, 20_000)


def _storage(max_context=0, compress_at=0):
    s = Storage(":memory:")
    s.set_setting("llm", {"max_context": max_context, "compress_at": compress_at})
    return s


def _msgs(n, chars=4000, start=0):
    """造 n 条对话（user/assistant 交替），每条约 chars 个汉字 ≈ chars token。"""
    body = "汉" * chars
    return [{"role": ("user" if i % 2 == 0 else "assistant"),
             "content": f"{start + i}｜{body}"} for i in range(n)]


def _summarizer(bucket, text="此前决定了 A 与 B。"):
    """替身摘要调用：把收到的 messages 记进 bucket，返回一段固定摘要。"""
    def fake(messages, cfg, **kw):
        bucket.append(messages)
        return text, None
    return fake


class EstimateTest(unittest.TestCase):
    def test_cjk_and_ascii(self):
        self.assertEqual(cb.estimate_tokens(""), 0)
        self.assertEqual(cb.estimate_tokens("汉" * 100), 100)     # 1 字 ≈ 1 token
        self.assertEqual(cb.estimate_tokens("a" * 400), 100)      # 4 字符 ≈ 1 token
        self.assertGreater(cb.estimate_tokens("混合 mixed 文本"),
                           cb.estimate_tokens("混合"))

    def test_msg_counts_reasoning(self):
        plain = cb.msg_tokens({"role": "user", "content": "汉" * 100})
        with_think = cb.msg_tokens({"role": "assistant", "content": "汉" * 100,
                                    "reasoning_content": "汉" * 100})
        self.assertEqual(with_think - plain, 100)


class BudgetTest(unittest.TestCase):
    def test_zero_means_off(self):
        self.assertEqual(cb.budget_for(_storage(0, 0)),
                         {"max_context": 0, "compress_at": 0, "enabled": False})

    def test_auto_ratio_when_only_window(self):
        b = cb.budget_for(_storage(10_000_000, 0))
        self.assertEqual(b["compress_at"], int(10_000_000 * cb.AUTO_RATIO))
        self.assertTrue(b["enabled"])

    def test_explicit_threshold_wins(self):
        self.assertEqual(cb.budget_for(_storage(10_000_000, 1_000_000))["compress_at"],
                         1_000_000)

    def test_no_storage_means_off(self):
        self.assertEqual(cb.budget_for(None),
                         {"max_context": 0, "compress_at": 0, "enabled": False})

    def test_dirty_values_clamped(self):
        s = Storage(":memory:")
        s.set_setting("llm", {"max_context": -5, "compress_at": 10 ** 12})
        b = cb.budget_for(s)
        self.assertEqual(b["max_context"], 0)
        self.assertEqual(b["compress_at"], 10 ** 9)


class FitHistoryTest(unittest.TestCase):
    def setUp(self):
        cb.memo_clear()
        self._calls = []

    def test_disabled_returns_untouched(self):
        msgs = _msgs(8)
        with mock.patch.object(reports, "llm_call", _summarizer(self._calls)):
            kept, summary = cb.fit_history(msgs, cfg=CFG, storage=_storage(0, 0))
        self.assertEqual(kept, msgs)
        self.assertEqual(summary, "")
        self.assertEqual(self._calls, [])

    def test_no_api_key_never_calls_llm(self):
        msgs = _msgs(8)
        with mock.patch.object(reports, "llm_call", _summarizer(self._calls)):
            kept, summary = cb.fit_history(msgs, cfg={"api_key": ""},
                                           storage=_storage(0, 1000))
        self.assertEqual(kept, msgs)
        self.assertEqual(summary, "")
        self.assertEqual(self._calls, [])

    def test_without_storage_returns_untouched(self):
        msgs = _msgs(8)
        kept, summary = cb.fit_history(msgs, cfg=CFG)
        self.assertEqual(kept, msgs)
        self.assertEqual(summary, "")

    def test_under_limit_untouched(self):
        msgs = _msgs(4, chars=1000)      # 约 4k token < 临界 8k
        with mock.patch.object(reports, "llm_call", _summarizer(self._calls)):
            kept, summary = cb.fit_history(msgs, cfg=CFG, storage=_storage(0, 8_000))
        self.assertEqual(kept, msgs)
        self.assertEqual(summary, "")

    def test_over_limit_folds_oldest_keeps_tail(self):
        msgs = _msgs(10)                 # 约 40k token > 临界 20k
        with mock.patch.object(reports, "llm_call", _summarizer(self._calls)):
            kept, summary = cb.fit_history(msgs, cfg=CFG, storage=_storage(*TIGHT),
                                           cache_key="novel:1")
        self.assertTrue(summary)
        self.assertLess(len(kept), len(msgs))
        self.assertEqual(kept, msgs[len(msgs) - len(kept):])   # 留住的是最近那几条
        self.assertEqual(len(self._calls), 1)
        fed = self._calls[0][1]["content"]
        self.assertIn("用户：0｜", fed)               # 最早那轮进摘要
        self.assertNotIn("助手：9｜", fed)            # 保留的尾部不喂

    def test_fixed_overhead_counts(self):
        """历史本身没到临界，但加上固定开销（报告全文/终端屏）超了也要压。"""
        msgs = _msgs(4, chars=1000)
        with mock.patch.object(reports, "llm_call", _summarizer(self._calls)):
            kept, summary = cb.fit_history(
                msgs, cfg=CFG, storage=_storage(0, 8_000), overhead_tokens=6_000)
        self.assertTrue(summary)
        self.assertLess(len(kept), len(msgs))

    def test_tail_beyond_limit_is_never_cut(self):
        """最近的两条就吃满预算：没有早期轮次可压 → 原样返回并留痕。"""
        msgs = _msgs(2, chars=30_000)
        with mock.patch.object(reports, "llm_call", _summarizer(self._calls)):
            with self.assertLogs("vigil.context", level="WARNING") as cap:
                kept, summary = cb.fit_history(msgs, cfg=CFG,
                                               storage=_storage(0, 20_000))
        self.assertEqual(kept, msgs)
        self.assertEqual(summary, "")
        self.assertEqual(self._calls, [])
        self.assertTrue(any("压缩跳过" in line for line in cap.output), cap.output)

    def test_min_keep_tail(self):
        """尾部塞进超大块（SSH 贴整屏）也只保底留住最近 MIN_KEEP_TAIL 条，不再多留。"""
        msgs = _msgs(3, chars=2000) + [{"role": "user", "content": "汉" * 60_000},
                                       {"role": "assistant", "content": "汉" * 60_000}]
        with mock.patch.object(reports, "llm_call", _summarizer(self._calls)):
            kept, summary = cb.fit_history(msgs, cfg=CFG, storage=_storage(0, 20_000))
        self.assertTrue(summary)
        self.assertEqual(kept, msgs[-cb.MIN_KEEP_TAIL:])

    def test_summary_failure_degrades_to_truncate_with_log(self):
        msgs = _msgs(10)
        with mock.patch.object(reports, "llm_call",
                               lambda m, c, **kw: (None, "429 限流")):
            with self.assertLogs("vigil.context", level="WARNING") as cap:
                kept, summary = cb.fit_history(msgs, cfg=CFG, storage=_storage(*TIGHT))
        self.assertEqual(summary, "")
        self.assertLess(len(kept), len(msgs))
        self.assertTrue(any("退回直接截断" in line for line in cap.output), cap.output)

    def test_rolling_memo_only_compresses_newly_dropped(self):
        key = "novel:7"
        msgs = _msgs(10)
        with mock.patch.object(reports, "llm_call", _summarizer(self._calls)):
            cb.fit_history(msgs, cfg=CFG, storage=_storage(*TIGHT), cache_key=key)
            self.assertEqual(len(self._calls), 1)
            more = msgs + _msgs(10, start=10)
            kept2, _ = cb.fit_history(more, cfg=CFG, storage=_storage(*TIGHT),
                                      cache_key=key)
        self.assertEqual(len(self._calls), 2)
        self.assertLess(len(kept2), len(more))
        self.assertIn("已有摘要", self._calls[1][1]["content"])
        self.assertIn("用户：10｜", self._calls[1][1]["content"])   # 新滑出去的
        self.assertNotIn("用户：0｜", self._calls[1][1]["content"])  # 第一轮已压过的不重压

    def test_memo_invalidated_when_history_rewritten(self):
        key = "auto:3"
        msgs = _msgs(10)
        with mock.patch.object(reports, "llm_call", _summarizer(self._calls)):
            cb.fit_history(msgs, cfg=CFG, storage=_storage(*TIGHT), cache_key=key)
            rewritten = [{"role": "user", "content": "改过的开头"}] + _msgs(9, start=5)
            cb.fit_history(rewritten, cfg=CFG, storage=_storage(*TIGHT),
                           cache_key=key)
        self.assertNotIn("已有摘要", self._calls[-1][1]["content"])

    def test_no_cache_key_recomputes_every_round(self):
        msgs = _msgs(10)
        with mock.patch.object(reports, "llm_call", _summarizer(self._calls)):
            for _ in range(2):
                cb.fit_history(msgs, cfg=CFG, storage=_storage(*TIGHT))
        self.assertEqual(len(self._calls), 2)

    def test_summary_failure_keeps_previous_summary(self):
        """这一轮摘要失败，但旧摘要还在（已压好的不能丢，也不许退回「无历史」）。"""
        key = "novel:9"
        with mock.patch.object(reports, "llm_call", _summarizer(self._calls)):
            cb.fit_history(_msgs(10), cfg=CFG, storage=_storage(*TIGHT),
                           cache_key=key)
        with mock.patch.object(reports, "llm_call",
                               lambda m, c, **kw: (None, "网络错误")):
            kept, summary = cb.fit_history(_msgs(20), cfg=CFG,
                                           storage=_storage(*TIGHT), cache_key=key)
        self.assertEqual(summary, "此前决定了 A 与 B。")
        self.assertEqual(kept, _msgs(20)[-2:])

    def test_summary_block_wording(self):
        self.assertEqual(cb.summary_block(""), "")
        self.assertEqual(cb.summary_block("  要点  "), "\n\n【此前对话摘要】\n要点")


class WindowBackstopTest(unittest.TestCase):
    """窗口硬闸：压完还装不下就继续从最早端丢——发出去必然 400 的请求没有意义。"""

    def setUp(self):
        cb.memo_clear()

    def test_drops_beyond_window_after_fold(self):
        msgs = _msgs(10)
        with mock.patch.object(reports, "llm_call", _summarizer([])):
            with self.assertLogs("vigil.context", level="WARNING") as cap:
                kept, summary = cb.fit_history(msgs, cfg=CFG,
                                               storage=_storage(6_000, 5_000))
        self.assertTrue(summary)                 # 摘要照旧给了
        self.assertEqual(kept, msgs[-1:])        # 尾块仍超窗口 → 只丢到装得下
        self.assertTrue(any("超窗口" in line for line in cap.output), cap.output)

    def test_backstop_works_without_api_key(self):
        """没配 Key 压不出摘要，但窗口硬闸不受影响（宁可不记事也别炸请求）。"""
        msgs = _msgs(10)
        with self.assertLogs("vigil.context", level="WARNING") as cap:
            kept, summary = cb.fit_history(msgs, cfg={"api_key": ""},
                                           storage=_storage(6_000, 0))
        self.assertEqual(summary, "")
        self.assertEqual(kept, msgs[-1:])
        self.assertTrue(any("超窗口" in line for line in cap.output), cap.output)

    def test_no_trim_when_fits(self):
        msgs = _msgs(2, chars=1000)
        kept, summary = cb.fit_history(msgs, cfg=CFG,
                                       storage=_storage(10_000_000, 1_000_000))
        self.assertEqual(kept, msgs)
        self.assertEqual(summary, "")


class ChainsContractTest(unittest.TestCase):
    """带会话记忆的链都只能走 context_budget 这一套（防第二套截断口径）。"""

    ROOT = pathlib.Path(__file__).resolve().parent.parent

    def test_every_memory_chain_uses_fit_history(self):
        for rel in ("vigil/novels/session.py", "vigil/api/ssh.py",
                    "vigil/auto_engine.py", "vigil/reports.py"):
            with self.subTest(chain=rel):
                src = (self.ROOT / rel).read_text(encoding="utf-8")
                self.assertIn("fit_history", src,
                              f"{rel} 没接上下文预算（长会话会直接撞模型上限）")
                self.assertIn("summary_block", src, f"{rel} 没把摘要拼进 system")

    def test_budget_read_only_from_context_budget(self):
        """临界值只有 `context_budget.budget_for` 一个读者，别在各域里各读一份设置。"""
        for rel in ("vigil/novels/session.py", "vigil/api/ssh.py",
                    "vigil/auto_engine.py", "vigil/reports.py"):
            with self.subTest(chain=rel):
                src = (self.ROOT / rel).read_text(encoding="utf-8")
                self.assertNotIn("max_context", src,
                                 f"{rel} 自己读了 max_context（应走 context_budget）")


class RefineChainTest(unittest.TestCase):
    """报告精修这条链：当前报告全文算固定开销，历史超预算就压成摘要。"""

    def setUp(self):
        cb.memo_clear()

    @staticmethod
    def _dispatch(main_text):
        """一个替身同时接住「正文调用」和「摘要调用」——按 system 身份分流。"""
        calls = {"main": [], "summary": []}

        def fake(messages, cfg, **kw):
            if "会话压缩器" in str(messages[0].get("content") or ""):
                calls["summary"].append(messages)
                return "此前只要求压缩。", None
            calls["main"].append(messages)
            return main_text, None
        return fake, calls

    def test_refine_folds_history_into_system(self):
        storage = _storage(*TIGHT)
        history = _msgs(10, chars=6000)
        fake, calls = self._dispatch("润色后的报告正文，四段结构齐全。" * 30)
        with mock.patch.object(reports, "llm_call", fake):
            text, err = reports.llm_refine(
                "# 周报\n" + "内容" * 800, "再压缩一半", {**CFG, "enabled": True},
                history, storage=storage, chat_key="report:weekly:2026-10-12")
        self.assertIsNone(err)
        self.assertTrue(text)
        self.assertEqual(len(calls["summary"]), 1)
        msgs = calls["main"][0]
        self.assertIn("【此前对话摘要】", msgs[0]["content"])
        self.assertIn("【当前报告】", msgs[-1]["content"])
        self.assertEqual(msgs[-1]["role"], "user")
        self.assertLess(len(msgs) - 2, len(history))

    def test_refine_without_storage_keeps_history_as_is(self):
        fake, calls = self._dispatch("OK 报告正文" * 30)
        history = [{"role": "user", "content": "上一轮"}]
        with mock.patch.object(reports, "llm_call", fake):
            _, err = reports.llm_refine("# 周报", "压缩",
                                        {**CFG, "enabled": True}, history)
        self.assertIsNone(err)
        self.assertEqual(calls["summary"], [])
        msgs = calls["main"][0]
        self.assertEqual(msgs[1], {"role": "user", "content": "上一轮"})
        self.assertNotIn("【此前对话摘要】", msgs[0]["content"])


class SshChainEndToEndTest(unittest.TestCase):
    """走真 API：长历史进 `/api/ssh/ai`，出网的 messages 里必须带摘要、条数变少。

    单测锁的是 context_budget 本身，这条锁的是「链真的接上了」——`self.storage`
    传错、cache_key 拼错、摘要没拼进 system 这类问题只有过一遍 HTTP 才看得见。
    """

    def setUp(self):
        cb.memo_clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = Storage(os.path.join(self.tmp.name, "t.db"))
        self.addCleanup(self.storage.close)
        self.storage.set_setting("llm", {
            "connections": [{"id": "c1", "name": "t", "provider": "custom",
                             "base_url": "https://gw.local/v1", "model": "m",
                             "api_key": "k", "enabled": True}],
            "default_id": "c1",
            "max_context": TIGHT[0], "compress_at": TIGHT[1]})
        from vigil.api import Api
        from vigil.notify import Notifier
        from vigil.scheduler import Scheduler
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.addCleanup(self.scheduler.stop)
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def _send(self, history):
        captured = {}

        def fake_stream(messages, cfg, **kw):
            captured["messages"] = messages
            if kw.get("on_delta"):
                kw["on_delta"]("先看 df -h。", "")
            return "先看 df -h。", "", None

        with mock.patch.object(reports, "llm_call_stream", fake_stream), \
                mock.patch.object(reports, "llm_call",
                                  lambda m, c, **kw: ("此前确认磁盘问题要看 df。", None)):
            _, d = self.api.handle("POST", "/api/ssh/ai", {}, {
                "prompt": "接着看", "history": history, "host_key": "h1",
                "chat_session": "9"})
            job_id = d["job_id"]
            for _ in range(200):
                _, r = self.api.handle("GET", "/api/ssh/ai/result",
                                       {"job_id": [job_id]}, {})
                if r.get("done"):
                    break
                time.sleep(0.01)
        return captured.get("messages")

    def test_long_history_reaches_model_folded(self):
        history = _msgs(10, chars=6000)
        msgs = self._send(history)
        self.assertIsNotNone(msgs, "SSH AI 没发出请求")
        self.assertIn("【此前对话摘要】", msgs[0]["content"])
        self.assertIn("此前确认磁盘问题要看 df", msgs[0]["content"])
        sent = [m for m in msgs if m["role"] in ("user", "assistant")]
        self.assertLess(len(sent), len(history) + 1)   # 早期的没了，只剩尾部 + 本轮
        self.assertEqual(sent[-1]["content"], "接着看")

    def test_short_history_untouched(self):
        history = _msgs(2, chars=500)
        msgs = self._send(history)
        self.assertNotIn("【此前对话摘要】", msgs[0]["content"])
        sent = [m for m in msgs if m["role"] in ("user", "assistant")]
        self.assertEqual(len(sent), 3)


class NovelChainEndToEndTest(unittest.TestCase):
    """小说会话这条链：整轮跑下来，打给模型的第一条 system 里要挂着摘要。

    这条历史最长（200 条 × 2 万字），也是最容易「聊着聊着把前面定的忘了」的一条。
    """

    def setUp(self):
        cb.memo_clear()
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))
        self.storage = Storage(os.path.join(self.tmp, "t.db"))
        self.addCleanup(self.storage.close)
        self.storage.set_setting("llm", {
            "connections": [{"id": "c1", "name": "t", "provider": "custom",
                             "base_url": "https://gw.local/v1", "model": "m",
                             "api_key": "k", "enabled": True}],
            "default_id": "c1",
            "max_context": TIGHT[0], "compress_at": TIGHT[1]})
        self.uid = self.storage.add_novel(title="测试书")["uid"]
        self.sess = self.storage.add_session(self.uid, "主会话")
        for i in range(10):
            self.storage.add_session_msg(
                self.sess["id"], "user" if i % 2 == 0 else "assistant",
                f"{i}｜" + "汉" * 6000)

    def _run(self, captured):
        from vigil.novels import session as novels_session

        def turn(messages, cfg, *, tools, temperature=None, max_tokens=None,
                 on_content=None, **kw):
            captured.append(list(messages))
            return ({"role": "assistant",
                     "content": json.dumps({"reply": "收到。", "actions": []},
                                           ensure_ascii=False),
                     "tool_calls": [], "reasoning": ""}, None)

        with mock.patch.object(reports, "llm_tool_turn", side_effect=turn), \
                mock.patch.object(reports, "llm_call",
                                  lambda m, c, **kw: ("此前定了主角叫林深。", None)):
            novels_session.run_session_turn(self.storage, self.uid,
                                            self.sess["id"], "接着写第三章",
                                            {"provider": "custom", "api_key": "k"},
                                            {})
        return captured[0]

    def test_history_folded_before_model(self):
        msgs = self._run([])
        self.assertIn("【此前对话摘要】", msgs[0]["content"])
        self.assertIn("此前定了主角叫林深", msgs[0]["content"])
        hist = [m for m in msgs[1:] if m["role"] in ("user", "assistant")]
        self.assertLess(len(hist), 11)          # 10 条历史 + 本轮，压过就一定变少
        self.assertEqual(hist[-1]["content"], "接着写第三章")
        self.assertNotIn("0｜", msgs[1]["content"])   # 最早那条已进摘要

    def test_budget_off_keeps_full_history(self):
        """两个值留 0 = 老行为：整段历史原样带上，一条不少。"""
        self.storage.set_setting("llm", {"connections": [
            {"id": "c1", "name": "t", "provider": "custom",
             "base_url": "https://gw.local/v1", "model": "m",
             "api_key": "k", "enabled": True}], "default_id": "c1"})
        msgs = self._run([])
        self.assertNotIn("【此前对话摘要】", msgs[0]["content"])
        hist = [m for m in msgs[1:] if m["role"] in ("user", "assistant")]
        self.assertEqual(len(hist), 11)


if __name__ == "__main__":
    unittest.main()
