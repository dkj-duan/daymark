"""成书质量度量的契约测试（基准脚本 tools/novel_bench.py 的分析器）。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.novels import quality as nq
from vigil.storage import Storage


class SynopsisMetricsTest(unittest.TestCase):
    def test_counts_ranges_questions_and_stakes(self):
        t = ("主题：成长与代价。悬念：那封信里到底写了什么？\n"
             "建立段：第 1-3 章；对抗段：第 4-8 章。\n"
             "赌注：输了会失去一切，他不能退。\n"
             "主角以为母亲不爱他（错误信念），终点被击碎。")
        m = nq.synopsis_metrics(t)
        self.assertGreaterEqual(m["questions"], 1)
        self.assertGreaterEqual(m["chapter_ranges"], 2)
        self.assertTrue(m["has_stakes"])
        self.assertTrue(m["has_lie"])
        self.assertEqual(m["cliches"], 0)

    def test_empty_is_all_zero(self):
        m = nq.synopsis_metrics("")
        self.assertEqual(m["chars"], 0)
        self.assertFalse(m["has_stakes"])


class BodyMetricsTest(unittest.TestCase):
    def test_paragraph_dialogue_and_target(self):
        body = "　　他推开门。\n\n　　「谁？」她说。\n\n　　灯没开。"
        m0 = nq.body_metrics(body)
        m = nq.body_metrics(body, target_words=m0["words"])   # 目标=实际字数
        self.assertTrue(m["target_hit"])
        self.assertEqual(m["paragraphs"], 3)
        self.assertGreaterEqual(m["dialogue_ratio"], 0.3)
        self.assertEqual(m["long_paras"], 0)
        # 字数远超目标 → 不达标
        self.assertFalse(nq.body_metrics(body, target_words=1000).get("target_hit"))

    def test_cliche_and_long_para_counted(self):
        body = "然而他没有回头。" + "长段" * 150
        m = nq.body_metrics(body)
        self.assertGreaterEqual(m["cliches"], 1)
        self.assertGreaterEqual(m["long_paras"], 1)


class BookMetricsTest(unittest.TestCase):
    def test_aggregate_rates(self):
        tmp = tempfile.mkdtemp()
        st = Storage(os.path.join(tmp, "t.db"))
        try:
            uid = st.add_novel(title="书")["uid"]
            c1 = st.add_chapter(uid, title="一")
            st.update_chapter(c1["id"], body="　　开场。",
                              card={"target_words": 100})
            st.add_chapter(uid, title="二")   # 空章不计入
            m = nq.book_metrics(st, uid)
            self.assertEqual(m["chapters"], 1)
            self.assertIn("target_hit_rate", m)
            self.assertIn("hook_ending_rate", m)
        finally:
            st.close()


if __name__ == "__main__":
    unittest.main()
