"""书名主权：作者定的名字 AI 改不动；没定名时由生成流程拟一个落库。

对应的产品约定（设置不了就查这里）：
- 用户填了书名 → 生成/智能体全程沿用，`set_novel` 改不动（服务端硬校验）；
- 用户留空书名 → 生成总纲时自动拟名（`novels_flow.auto_title`）自动填回书架。
"""
import unittest
from unittest import mock

from vigil import novels_flow, novels_session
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

    def test_agent_cannot_rename_authored_title(self):
        self.storage.update_novel(self.uid, title="糖砂与灶台")
        logs = self._apply({"kind": "set_novel", "title": "AI 自己起的名字"})
        self.assertEqual(self.storage.get_novel(self.uid)["title"], "糖砂与灶台")
        self.assertTrue(any("作者" in x for x in logs))

    def test_agent_can_still_change_other_fields(self):
        self.storage.update_novel(self.uid, title="糖砂与灶台")
        self._apply({"kind": "set_novel", "title": "改名试试", "genre": "悬疑"})
        row = self.storage.get_novel(self.uid)
        self.assertEqual(row["title"], "糖砂与灶台")
        self.assertEqual(row["genre"], "悬疑")

    def test_agent_can_name_untitled_book(self):
        self._apply({"kind": "set_novel", "title": "糖砂与灶台"})
        self.assertEqual(self.storage.get_novel(self.uid)["title"], "糖砂与灶台")

    def test_auto_title_skips_titled_book(self):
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

    def test_book_meta_states_title_ownership(self):
        from vigil import novels as nm
        self.storage.update_novel(self.uid, title="糖砂与灶台")
        meta = nm._book_meta(self.storage.get_novel(self.uid))
        self.assertIn("糖砂与灶台", meta)
        self.assertIn("不得改名", meta)
        self.storage.update_novel(self.uid, title="")
        meta2 = nm._book_meta(self.storage.get_novel(self.uid))
        self.assertIn("暂缺", meta2)


if __name__ == "__main__":
    unittest.main()
