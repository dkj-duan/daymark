"""测试：任何前端写入都不许把匹配度写没（只能标 stale）。"""
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import storage as st_mod  # noqa: E402


class MatchScoreKeepTest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp(prefix="vigil-score-")
        self.st = st_mod.Storage(os.path.join(self.dir, "t.db"))
        n = self.st.add_novel(title="书")
        self.uid = n["uid"]
        ch = self.st.add_chapter(self.uid, title="第一章")
        self.cid = ch["id"]
        self.st.update_chapter(self.cid, body="正文正文。",
                               card={"conflict": "冲突", "match_score": 82,
                                     "match_score_ai": 90})

    def test_new_card_without_score_keeps_old_as_stale(self):
        """前端只送部分字段的新卡 → 旧分保留 + 标 stale（不许消失）。"""
        self.st.update_chapter(self.cid, card={"conflict": "冲突",
                                              "foreshadow_ops": {"plant": []}})
        card = self.st.get_chapter(self.cid)["card"]
        self.assertEqual(card.get("match_score"), 82, "分数不该被写没")
        self.assertTrue(card.get("match_score_stale"))
        self.assertNotIn("match_score_ai", card, "自评分跟着作废")

    def test_full_card_with_score_wins(self):
        """新卡自带分数（重新评审落库）→ 以新分为准，且不再是陈旧分。"""
        self.st.update_chapter(self.cid, card={"conflict": "冲突",
                                              "match_score": 95})
        card = self.st.get_chapter(self.cid)["card"]
        self.assertEqual(card.get("match_score"), 95)
        self.assertNotIn("match_score_stale", card)

    def test_body_change_marks_stale_keeps_score(self):
        self.st.update_chapter(self.cid, body="改过的正文。")
        card = self.st.get_chapter(self.cid)["card"]
        self.assertEqual(card.get("match_score"), 82)
        self.assertTrue(card.get("match_score_stale"))

    def test_same_body_does_not_mark_stale(self):
        """送同一份正文（自动保存/润色回写没变）→ 不许打成「待重评」。"""
        before = self.st.get_chapter(self.cid)["body"]
        self.st.update_chapter(self.cid, body=before)
        card = self.st.get_chapter(self.cid)["card"]
        self.assertNotIn("match_score_stale", card)
        self.assertEqual(card.get("match_score"), 82)


if __name__ == "__main__":
    unittest.main()
