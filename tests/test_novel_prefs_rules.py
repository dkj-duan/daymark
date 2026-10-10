"""作者偏好要进写作提示词；新立的硬规则要进铁律清单（并随存档回滚一起还原）。"""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import novels as nm
from vigil.api import Api
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class PrefsInPromptTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.uid = self.storage.add_novel(title="糖砂与灶台",
                                          genre="都市")["uid"]
        self.storage.update_novel(
            self.uid,
            agent_prefs=[{"note": "多用短句，少用排比"},
                         {"note": "对话不写「他说道」"}],
            agent_note="下一步：写第二章的雨夜戏")
        self.cid = self.storage.add_chapter(self.uid, title="第1章")["id"]

    def tearDown(self):
        self.storage.close()

    def _prompt(self, action="gen_chapter"):
        """system + user 全量：设定/偏好块进的是 user 侧，别只查 system。"""
        system, user, _t = nm.build_messages(
            self.storage, self.uid, self.cid, action)
        return system + "\n\n" + user

    def test_prefs_reach_writing_prompt(self):
        """note_preference 承诺「每次写作都会带上」——正文生成必须看得到。"""
        prompt = self._prompt()
        self.assertIn("多用短句", prompt)
        self.assertIn("他说道", prompt)
        self.assertIn("作者偏好", prompt)

    def test_note_reaches_writing_prompt(self):
        self.assertIn("雨夜戏", self._prompt())

    def test_other_actions_also_get_prefs(self):
        self.assertIn("多用短句", self._prompt("verify_chapter"))

    def test_no_prefs_no_block(self):
        uid2 = self.storage.add_novel(title="干净的书")["uid"]
        cid2 = self.storage.add_chapter(uid2, title="第1章")["id"]
        system, user, _t = nm.build_messages(self.storage, uid2, cid2,
                                             "gen_chapter")
        self.assertNotIn("作者偏好", system + "\n\n" + user)


class WorldRulesTest(unittest.TestCase):
    """world_updates 只并进 content 的规则下一章就不在提示词里——必须写 extras.rules。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.uid = self.storage.add_novel(title="无名")["uid"]
        self.cid = self.storage.add_chapter(self.uid, title="第1章")["id"]

    def tearDown(self):
        self.storage.close()

    def _world(self):
        return self.storage.list_bible(self.uid, "world")

    def test_new_rule_goes_into_rules_and_prompt(self):
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "第1章存档",
            "world_updates": [{"name": "神龛禁忌", "content": "神龛前的灯不能吹灭",
                               "rules": "神龛前的灯不能吹灭"}]})
        cards = self._world()
        self.assertEqual(len(cards), 1)
        self.assertEqual(cards[0]["extras"]["rules"], "神龛前的灯不能吹灭")
        system, user, _t = nm.build_messages(self.storage, self.uid, self.cid,
                                             "gen_chapter")
        self.assertIn("神龛前的灯不能吹灭", system + "\n\n" + user)  # 进了硬规则块

    def test_several_rules_append_without_duplicates(self):
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "一",
            "world_updates": [{"name": "禁忌", "content": "灯不能灭",
                               "rules": "灯不能灭"}]})
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "二",
            "world_updates": [{"name": "禁忌", "content": "镜不能照",
                               "rules": "镜不能照"}]})
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "三",
            "world_updates": [{"name": "禁忌", "content": "镜不能照",
                               "rules": "镜不能照"}]})      # 重复：不重复追加
        rules = self._world()[0]["extras"]["rules"]
        self.assertIn("灯不能灭", rules)
        self.assertIn("镜不能照", rules)
        self.assertEqual(rules.count("镜不能照"), 1)

    def test_content_only_update_still_works(self):
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "一",
            "world_updates": [{"name": "码头", "content": "三号泊位常年有雾"}]})
        self.assertEqual(self._world()[0]["extras"].get("rules") or "", "")
        self.assertIn("雾", self._world()[0]["content"])

    def test_revert_restores_previous_rules(self):
        # 先有一张带规则的卡（不是在存档里新建的），回滚才谈得上「还原」
        self.storage.add_bible(self.uid, "world", "禁忌", "旧设定",
                               {"rules": "原有规则"})
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "一",
            "world_updates": [{"name": "禁忌", "content": "灯不能灭",
                               "rules": "灯不能灭"}]})
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "二",
            "world_updates": [{"name": "禁忌", "content": "镜不能照",
                               "rules": "镜不能照"}]})
        self.assertIn("镜不能照", self._world()[0]["extras"]["rules"])
        nm.revert_archive(self.storage, self.uid, self.cid)
        rules = self._world()[0]["extras"]["rules"]
        self.assertEqual(rules, "原有规则")     # content 与 rules 一起还原
        self.assertNotIn("镜不能照", self._world()[0]["content"])


class PrefsApiTest(unittest.TestCase):
    """偏好在页面上要能看、能改：GET/POST/PUT/DELETE + 备忘，且改完立即进提示词。"""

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

    def _prefs(self):
        return self.call("GET", f"/api/novels/{self.uid}/prefs")[1]["prefs"]

    def test_add_list_edit_delete(self):
        _s, d = self.call("POST", f"/api/novels/{self.uid}/prefs",
                          {"note": "多用短句，少用排比"})
        self.assertEqual(d["count"], 1)
        self.assertEqual(d["prefs"][0]["note"], "多用短句，少用排比")
        self.assertEqual(d["prefs"][0]["kind"], "manual")

        _s, d = self.call("PUT", f"/api/novels/{self.uid}/prefs/0",
                          {"note": "多用短句"})
        self.assertEqual(d["prefs"][0]["note"], "多用短句")

        _s, d = self.call("DELETE", f"/api/novels/{self.uid}/prefs/0")
        self.assertEqual(d["prefs"], [])
        self.assertIn("多用短句", d["removed"])

    def test_duplicate_note_is_not_added_twice(self):
        """同一句话换个标点写法不该变成两条（注入重复约束只会让模型混乱）。"""
        self.call("POST", f"/api/novels/{self.uid}/prefs",
                  {"note": "多用短句，少用排比"})
        self.call("POST", f"/api/novels/{self.uid}/prefs",
                  {"note": "多用短句 少用排比。"})
        prefs = self._prefs()
        self.assertEqual(len(prefs), 1)
        self.assertEqual(prefs[0]["note"], "多用短句 少用排比。")   # 取最新说法

    def test_empty_note_rejected(self):
        with self.assertRaises(Exception) as cm:
            self.call("POST", f"/api/novels/{self.uid}/prefs", {"note": "   "})
        self.assertIn("不能为空", str(cm.exception))

    def test_bad_index_is_404(self):
        with self.assertRaises(Exception) as cm:
            self.call("PUT", f"/api/novels/{self.uid}/prefs/9", {"note": "x"})
        self.assertIn("不存在", str(cm.exception))

    def test_missing_book_is_404(self):
        with self.assertRaises(Exception) as cm:
            self.call("GET", "/api/novels/aaaaaaaa-bbbb-cccc-dddd-eeeeeeee/prefs")
        self.assertIn("书不存在", str(cm.exception))

    def test_note_roundtrip(self):
        _s, d = self.call("PUT", f"/api/novels/{self.uid}/note",
                          {"note": "下一步写第二章的雨夜戏"})
        self.assertIn("雨夜戏", d["note"])
        _s, g = self.call("GET", f"/api/novels/{self.uid}/prefs")
        self.assertIn("雨夜戏", g["note"])

    def test_page_added_pref_reaches_prompt(self):
        """页面上加一条 → 下一次生成的提示词里就有它（这条链路是这次改动的意义）。"""
        self.call("POST", f"/api/novels/{self.uid}/prefs",
                  {"note": "每章至少一次雨声"})
        system, user, _t = nm.build_messages(self.storage, self.uid,
                                             self.cid, "gen_chapter")
        self.assertIn("每章至少一次雨声", system + "\n\n" + user)

    def test_feedback_sink_still_appends(self):
        """原有「采纳/撤销」沉淀入口不能被新接口挤掉。"""
        self.call("POST", "/api/novels/feedback",
                  {"novel_uid": self.uid, "kind": "accept",
                   "scope": "agent", "note": "这段改写风格对"})
        prefs = self._prefs()
        self.assertEqual(len(prefs), 1)
        self.assertEqual(prefs[0]["kind"], "accept")


if __name__ == "__main__":
    unittest.main()
