"""书名可以改：书名不是整书的定调，AI 随总纲/剧情演进随时能换名。

对应的产品约定（改不动就查这里）：
- 书名随时可改，唯一要求是**改名必须落库**（`set_novel {title}`），
  别只在正文/总纲里另起名字——那样书架、封面、导出会和正文对不上；
- 书名不能留空（清空被拒）；
- 自动拟名（`novels_flow.auto_title`）只在书名还是空的时候填，
  不会把已有书名冲掉——要换名走 `set_novel` 这条明路。
"""
import unittest
from unittest import mock

from vigil.novels import flow as novels_flow, session as novels_session
from vigil.storage import Storage


class NovelTitleTest(unittest.TestCase):

    def setUp(self):
        self.storage = Storage(":memory:")
        self.novel = self.storage.add_novel(
            title="", author="", genre="都市", style="fanqie",
            length_type="medium")
        self.uid = self.novel["uid"]

    def _apply(self, act):
        logs: list = []
        novels_session._do_action(self.storage, self.uid, act,
                                  {"api_key": "k"}, {}, logs)
        return logs

    def test_agent_can_rename_any_time(self):
        """已经定过名的书，AI 也能改名（总纲演进后更贴切就换）。"""
        self.storage.update_novel(self.uid, title="糖砂与灶台")
        logs = self._apply({"kind": "set_novel", "title": "九点的电话"})
        self.assertEqual(self.storage.get_novel(self.uid)["title"], "九点的电话")
        self.assertTrue(any("九点的电话" in x for x in logs))
        self.assertTrue(any("原《糖砂与灶台》" in x for x in logs))   # 回执带上原名

    def test_rename_together_with_other_fields(self):
        self.storage.update_novel(self.uid, title="糖砂与灶台")
        self._apply({"kind": "set_novel", "title": "九点的电话", "genre": "悬疑"})
        row = self.storage.get_novel(self.uid)
        self.assertEqual(row["title"], "九点的电话")
        self.assertEqual(row["genre"], "悬疑")

    def test_agent_can_name_untitled_book(self):
        logs = self._apply({"kind": "set_novel", "title": "糖砂与灶台"})
        self.assertEqual(self.storage.get_novel(self.uid)["title"], "糖砂与灶台")
        self.assertTrue(any("书名已改为" in x for x in logs))

    def test_empty_title_is_rejected(self):
        self.storage.update_novel(self.uid, title="糖砂与灶台")
        logs = self._apply({"kind": "set_novel", "title": "   "})
        self.assertEqual(self.storage.get_novel(self.uid)["title"], "糖砂与灶台")
        self.assertTrue(any("不能为空" in x for x in logs))

    def test_same_title_is_noop_with_receipt(self):
        self.storage.update_novel(self.uid, title="糖砂与灶台")
        logs = self._apply({"kind": "set_novel", "title": "糖砂与灶台"})
        self.assertEqual(self.storage.get_novel(self.uid)["title"], "糖砂与灶台")
        self.assertTrue(any("保持" in x for x in logs))

    def test_auto_title_skips_titled_book(self):
        """自动拟名不覆盖已有书名（要换名请走 set_novel，别让生成流程偷改）。"""
        self.storage.update_novel(self.uid, title="已定名")
        with mock.patch.object(novels_flow, "invoke") as inv:
            got = novels_flow.auto_title(self.storage, self.uid, "一句简述", {})
        self.assertEqual(got, "")
        inv.assert_not_called()
        self.assertEqual(self.storage.get_novel(self.uid)["title"], "已定名")

    def test_auto_title_fills_untitled_book(self):
        with mock.patch.object(novels_flow, "invoke",
                               return_value=("《糖砂与灶台》\n", None, None)):
            got = novels_flow.auto_title(self.storage, self.uid, "一句简述", {})
        self.assertEqual(got, "糖砂与灶台")
        self.assertEqual(self.storage.get_novel(self.uid)["title"], "糖砂与灶台")

    def test_auto_title_strips_prefix_and_rejects_explanation(self):
        with mock.patch.object(novels_flow, "invoke",
                               return_value=("书名：九点的电话", None, None)):
            self.assertEqual(
                novels_flow.auto_title(self.storage, self.uid, "简述", {}),
                "九点的电话")
        self.storage.update_novel(self.uid, title="")
        with mock.patch.object(
                novels_flow, "invoke",
                return_value=("这个书名我觉得应该结合题材与篇幅来定，你看呢。", None, None)):
            self.assertEqual(
                novels_flow.auto_title(self.storage, self.uid, "简述", {}), "")
        self.assertEqual(self.storage.get_novel(self.uid)["title"], "")

    def test_book_meta_says_title_is_changeable(self):
        """提示词里不能再说「不得改名」——那会让模型不敢改名。"""
        from vigil import novels as nm
        self.storage.update_novel(self.uid, title="糖砂与灶台")
        meta = nm._book_meta(self.storage.get_novel(self.uid))
        self.assertIn("糖砂与灶台", meta)
        self.assertNotIn("不得改名", meta)
        self.assertIn("可以改", meta)
        self.assertIn("set_novel", meta)
        self.storage.update_novel(self.uid, title="")
        meta2 = nm._book_meta(self.storage.get_novel(self.uid))
        self.assertIn("暂缺", meta2)


if __name__ == "__main__":
    unittest.main()
