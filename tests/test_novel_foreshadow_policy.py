"""伏笔口径：只有真伏笔进正式账本；点缀性一律候选池（不排期/不强制回收/不报悬空）。

用户口径：不要随便一句话就当伏笔写进来；无关紧要、不影响剧情发展的当普通正文，
不必刻意埋、也不必刻意收。
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import novels as nm
from vigil.storage import Storage


class ForeshadowPolicyTest(unittest.TestCase):
    def setUp(self):
        self.st = Storage(":memory:")
        self.uid = self.st.add_novel(title="书")["uid"]

    def _ingest(self, strength):
        return nm.ingest_bible_json(self.st, self.uid, {"foreshadows": [
            {"name": f"钩子{strength}", "content": "内容", "strength": strength,
             "plant_beat": "画面", "pay_beat": "揭示"}]})

    def _status(self, name):
        for c in self.st.list_bible(self.uid, "foreshadow"):
            if c["name"] == name:
                return (c.get("extras") or {}).get("status")
        return None

    def test_low_strength_goes_to_candidate_pool(self):
        """强度 <5（点缀性）不进正式账本，只进候选池。"""
        self._ingest(3)
        self.assertEqual(self._status("钩子3"), "candidate")
        self._ingest(8)
        self.assertEqual(self._status("钩子8"), "planned")

    def test_candidate_not_scheduled_or_reported(self):
        """候选不参与「未收伏笔」口径 → 不排期、不报悬空、不逼回收。"""
        self._ingest(3)
        self._ingest(8)
        open_fbs = nm.open_foreshadows(self.st, self.uid)
        names = [f["name"] for f in open_fbs]
        self.assertIn("钩子8", names)
        self.assertNotIn("钩子3", names, "候选不该出现在正式账本口径里")
        # 必收判定也只看正式伏笔
        self.assertFalse(any(f["name"] == "钩子3" for f in open_fbs
                             if nm.fb_must_pay(f.get("strength"))))

    def test_definition_referenced_in_prompts(self):
        """规划器/细纲提示词必须引用统一定义，别再各写一份（口径会漂）。"""
        plan = nm._ACTIONS["foreshadow_plan"]["instruction"]
        book = nm._ACTIONS["book_plan"]["instruction"]
        self.assertIn("3-6 条真伏笔", plan)
        self.assertIn(nm.FORESHADOW_RULE[:20], plan, "规划器要带判定标准")
        self.assertNotIn("点缀性伏笔，后文自然呼应即可", plan, "别再要求凑点缀档")
        self.assertIn("不许现造新伏笔", book)
        self.assertIn("强度 <5 的点缀性钩子不用排期", book)


if __name__ == "__main__":
    unittest.main()
