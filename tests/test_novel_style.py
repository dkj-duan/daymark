"""参考风格库：范文 → 风格说明书 → 被书的每次生成引用。

产品约定（改了这里要同步 AGENTS.md）：
- 风格库是独立实体 `novel_styles`（范文 + 风格卡 + 作者补充），书用 `style_ref` 引用；
- 生成时**实时**解析风格卡（改了立刻生效；删风格会解绑引用）；
- 风格卡进的是 system 提示词，对总纲/细纲/正文/评审/润色所有动作统一生效。
"""
import threading
import unittest
from unittest import mock

from vigil import novels as nm
from vigil.novels import session as novels_session
from vigil.storage import schema as storage_schema
from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage

SAMPLE = {
    "title": "范文一",
    "text": "雨点砸在铁皮棚上。他没抬头，把最后一勺汤舀进碗里。" * 30,
}


class StyleStorageTest(unittest.TestCase):

    def setUp(self):
        self.storage = Storage(":memory:")

    def test_crud_and_word_count(self):
        row = self.storage.add_style(name="冷峻短句", card="短句为主，少形容词",
                                     note="别用感叹号", samples=[SAMPLE])
        self.assertTrue(row["uid"])
        self.assertEqual(row["source_words"],
                         len(SAMPLE["text"].replace("\n", "")))
        self.assertEqual(len(self.storage.list_styles()), 1)
        self.assertEqual(self.storage.get_style(row["uid"])["card"],
                         "短句为主，少形容词")
        up = self.storage.update_style(row["uid"], card="改过的说明书")
        self.assertEqual(up["card"], "改过的说明书")
        self.assertTrue(self.storage.delete_style(row["uid"]))
        self.assertIsNone(self.storage.get_style(row["uid"]))

    def test_samples_are_capped(self):
        many = [{"title": f"n{i}", "text": "字" * 200} for i in range(20)]
        row = self.storage.add_style(name="多篇", samples=many)
        self.assertEqual(len(row["samples"]), self.storage.MAX_SAMPLES)
        self.assertEqual(row["source_words"],
                         self.storage.MAX_SAMPLES * 200)

    def test_delete_style_unbinds_novels(self):
        style = self.storage.add_style(name="冷峻短句", card="短句")
        novel = self.storage.add_novel(title="书", style_ref=style["uid"])
        self.assertEqual(self.storage.get_novel(novel["uid"])["style_ref"],
                         style["uid"])
        self.storage.delete_style(style["uid"])
        self.assertEqual(self.storage.get_novel(novel["uid"])["style_ref"], "")


class StylePromptTest(unittest.TestCase):

    def setUp(self):
        self.storage = Storage(":memory:")
        self.style = self.storage.add_style(
            name="冷峻短句", card="句子不超过 20 字；不写心理独白",
            note="禁止比喻堆砌", samples=[SAMPLE])
        self.novel = self.storage.add_novel(title="糖砂与灶台", genre="都市",
                                            length_type="short")

    def test_no_style_ref_no_injection(self):
        system, _u, _t = nm.build_messages(self.storage, self.novel["uid"],
                                           None, "gen_chapter")
        self.assertNotIn("参考写作风格", system)

    def test_style_ref_injects_card_and_note(self):
        self.storage.update_novel(self.novel["uid"], style_ref=self.style["uid"])
        system, _u, _t = nm.build_messages(self.storage, self.novel["uid"],
                                           None, "gen_chapter")
        self.assertIn("参考写作风格《冷峻短句》", system)
        self.assertIn("句子不超过 20 字", system)
        self.assertIn("禁止比喻堆砌", system)

    def test_dangling_ref_is_silent(self):
        self.storage.update_novel(self.novel["uid"], style_ref="not-exist-uid")
        self.assertEqual(
            nm.style_ref_text(self.storage, self.storage.get_novel(self.novel["uid"])),
            "")

    def test_edit_takes_effect_live(self):
        self.storage.update_novel(self.novel["uid"], style_ref=self.style["uid"])
        self.storage.update_style(self.style["uid"], card="全新说明书：多用短句")
        system, _u, _t = nm.build_messages(self.storage, self.novel["uid"],
                                           None, "synopsis_draft")
        self.assertIn("全新说明书：多用短句", system)


class StyleDigestTest(unittest.TestCase):

    def setUp(self):
        self.storage = Storage(":memory:")

    def test_digest_calls_llm_with_samples(self):
        captured = {}

        def fake_call(messages, cfg, temperature=None, max_tokens=None, **kw):
            captured["messages"] = messages
            captured["max_tokens"] = max_tokens
            return ("风格说明书：短句为主。", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_call):
            card, err = nm.digest_style(self.storage, [SAMPLE], "别用感叹号")
        self.assertEqual(err, None)
        self.assertIn("短句", card)
        user = captured["messages"][-1]["content"]
        self.assertIn("范文一", user)
        self.assertIn("别用感叹号", user)
        self.assertGreaterEqual(captured["max_tokens"], 1000)

    def test_digest_without_samples_is_rejected(self):
        card, err = nm.digest_style(self.storage, [])
        self.assertEqual(card, "")
        self.assertIn("参考文章", err)


class StyleActionTest(unittest.TestCase):

    def setUp(self):
        self.storage = Storage(":memory:")
        self.novel = self.storage.add_novel(title="糖砂与灶台")
        self.uid = self.novel["uid"]

    def _apply(self, act):
        logs: list = []
        novels_session._do_action(self.storage, self.uid, act,
                                  {"api_key": "k"}, {}, logs)
        return logs

    def test_agent_can_switch_style(self):
        style = self.storage.add_style(name="冷峻短句", card="短句")
        self._apply({"kind": "set_novel", "style_ref": style["uid"]})
        self.assertEqual(self.storage.get_novel(self.uid)["style_ref"],
                         style["uid"])

    def test_agent_cannot_use_unknown_style(self):
        logs = self._apply({"kind": "set_novel", "style_ref": "nope"})
        self.assertEqual(self.storage.get_novel(self.uid)["style_ref"], "")
        self.assertTrue(any("不存在" in x for x in logs))


class StyleApiTest(unittest.TestCase):
    """路由契约：前端按这些路径调，改名/改形状要一起改。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.stop = threading.Event()
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   self.stop)
        self.api = Api(self.storage, self.scheduler, Notifier(self.storage))

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def test_create_list_update_delete(self):
        st, data = self.api.handle("POST", "/api/novel-styles", {}, {
            "name": "冷峻短句", "card": "短句", "samples": [SAMPLE]})
        self.assertEqual(st, 200)
        uid = data["style"]["uid"]

        st, data = self.api.handle("GET", "/api/novel-styles", {}, None)
        self.assertEqual(st, 200)
        self.assertEqual(len(data["items"]), 1)

        st, data = self.api.handle("PUT", f"/api/novel-styles/{uid}", {},
                                   {"card": "改过的"})
        self.assertEqual(st, 200)
        self.assertEqual(data["style"]["card"], "改过的")

        # 书引用它 → 生成用得上；删除后自动解绑
        st, data = self.api.handle("POST", "/api/novels", {}, {"title": "书"})
        nuid = data["novel"]["uid"]
        st, data = self.api.handle("PUT", f"/api/novels/{nuid}", {},
                                   {"style_ref": uid})
        self.assertEqual(st, 200)
        self.assertEqual(data["novel"]["style_ref"], uid)
        st, _ = self.api.handle("DELETE", f"/api/novel-styles/{uid}", {}, None)
        self.assertEqual(st, 200)
        st, data = self.api.handle("GET", f"/api/novels/{nuid}", {}, None)
        self.assertEqual(data["novel"]["style_ref"], "")

    def test_bad_ref_and_digest_guard(self):
        st, data = self.api.handle("POST", "/api/novels", {}, {"title": "书"})
        nuid = data["novel"]["uid"]
        with self.assertRaises(ApiError):
            self.api.handle("PUT", f"/api/novels/{nuid}", {},
                            {"style_ref": "nope-uid"})
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/novel-styles/digest", {},
                            {"samples": []})
        with self.assertRaises(ApiError):
            self.api.handle("POST", "/api/novel-styles", {}, {"name": ""})

    def test_digest_returns_card(self):
        with mock.patch("vigil.reports.llm_call",
                        return_value=("风格说明书：短句。", None)):
            st, data = self.api.handle("POST", "/api/novel-styles/digest", {},
                                       {"samples": [SAMPLE]})
        self.assertEqual(st, 200)
        self.assertIn("短句", data["card"])


class StyleDigestModelTest(unittest.TestCase):
    """总结风格时可临时指定连接与思考开关（其余字段仍跟随小说场景设置）。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.storage.set_setting("llm", {
            "default_id": "c1",
            "connections": [
                {"id": "c1", "name": "主", "provider": "deepseek",
                 "base_url": "https://a/v1", "model": "model-a",
                 "api_key": "key-a", "enabled": True},
                {"id": "c2", "name": "备", "provider": "zhipu",
                 "base_url": "https://b/v1", "model": "model-b",
                 "api_key": "key-b", "enabled": True},
            ]})

    def _cfg(self, **kw):
        seen = {}

        def fake(messages, cfg, temperature=None, max_tokens=None, **kw):
            seen["cfg"] = cfg
            return ("说明书", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake):
            nm.digest_style(self.storage, [SAMPLE], **kw)
        return seen["cfg"]

    def test_default_follows_novel_scene(self):
        self.storage.set_setting("ai", {"novel": {"connection_id": "c2"}})
        cfg = self._cfg()
        self.assertEqual(cfg["base_url"], "https://b/v1")
        self.assertIsNone(cfg["thinking"])

    def test_explicit_connection_and_thinking_off(self):
        cfg = self._cfg(connection_id="c1", thinking="off")
        self.assertEqual(cfg["base_url"], "https://a/v1")
        self.assertEqual(cfg["model"], "model-a")
        self.assertIs(cfg["thinking"], False)     # reports 侧转成 disabled

    def test_thinking_on_and_auto(self):
        self.assertIs(self._cfg(thinking="on")["thinking"], True)
        self.assertIsNone(self._cfg(thinking="auto")["thinking"])

    def test_connection_override_keeps_scene_model(self):
        self.storage.set_setting("ai", {"novel": {"model": "scene-model"}})
        cfg = self._cfg(connection_id="c2")
        self.assertEqual(cfg["model"], "scene-model")
        self.assertEqual(cfg["base_url"], "https://b/v1")


class StyleBlankSampleTest(unittest.TestCase):
    """粘贴失败 / 零宽空白不能被当范文发给模型——应用要明确提醒是哪一篇。"""

    ZW = "\u200b\u200c\u200d\ufeff"

    def setUp(self):
        self.storage = Storage(":memory:")

    def test_blank_only_never_calls_llm(self):
        with mock.patch("vigil.reports.llm_call") as llm:
            card, err = nm.digest_style(self.storage, [
                {"title": "粘贴片段 1", "text": self.ZW + "  \n "}])
            llm.assert_not_called()
        self.assertEqual(card, "")
        self.assertIn("粘贴片段 1", err)          # 点名是哪一篇
        self.assertIn("没有可分析的正文", err)

    def test_too_short_counts_as_blank(self):
        info = {}
        card, _err = nm.digest_style(
            self.storage, [{"title": "太短", "text": "下雨了。"}], meta=info)
        self.assertEqual(card, "")
        self.assertEqual(info["skipped"], ["太短"])

    def test_mixed_skips_blank_and_reports(self):
        info = {}
        with mock.patch("vigil.reports.llm_call",
                        return_value=("说明书", None)) as llm:
            card, _err = nm.digest_style(self.storage, [
                {"title": "空片段", "text": self.ZW},
                SAMPLE,
            ], meta=info)
        self.assertEqual(card, "说明书")
        self.assertEqual(info["skipped"], ["空片段"])
        user = llm.call_args[0][0][-1]["content"]
        self.assertNotIn("空片段", user)          # 空范文绝不进 prompt
        self.assertIn("范文一", user)

    def test_clean_sample_text_strips_zero_width(self):
        self.assertEqual(nm.clean_sample_text(self.ZW + " 正文 "), "正文")

    def test_storage_drops_zero_width_samples(self):
        row = self.storage.add_style(name="x", samples=[
            {"title": "空", "text": self.ZW}, SAMPLE])
        self.assertEqual(len(row["samples"]), 1)
        self.assertEqual(row["samples"][0]["title"], "范文一")

    def test_api_reports_skipped_and_guards_all_blank(self):
        stop = threading.Event()
        scheduler = Scheduler(self.storage, Notifier(self.storage), stop)
        api = Api(self.storage, scheduler, Notifier(self.storage))
        try:
            with mock.patch("vigil.reports.llm_call",
                            return_value=("说明书", None)):
                st, data = api.handle("POST", "/api/novel-styles/digest", {}, {
                    "samples": [{"title": "空", "text": self.ZW}, SAMPLE]})
            self.assertEqual(st, 200)
            self.assertEqual(data["skipped"], ["空"])
            with self.assertRaises(ApiError):
                api.handle("POST", "/api/novel-styles/digest", {},
                           {"samples": [{"title": "空", "text": self.ZW}]})
        finally:
            scheduler.stop()


class StyleInWizardTest(unittest.TestCase):
    """「生成向导」（一段简述生成全书）走 run_generation_action，
    每一步的 system 都必须带上参考风格卡——不能只照顾工作台的单章生成。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.style = self.storage.add_style(name="冷峻短句",
                                            card="句子不超过 20 字；不写心理独白")
        self.novel = self.storage.add_novel(
            title="糖砂与灶台", genre="都市", length_type="short",
            style_ref=self.style["uid"])
        self.uid = self.novel["uid"]

    def test_gen_synopsis_and_gate_carry_style(self):
        from vigil.novels import flow as novels_flow

        calls = []

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            calls.append(messages)
            return ('{"ok": true}', None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream", side_effect=fake_llm):
            res = novels_flow.run_generation_action(
                self.storage, self.uid, "gen_synopsis",
                {"prompt": "都市美食文，夜班厨师"}, {"api_key": "k", "model": "m"})

        self.assertTrue(res.get("ok"), res)
        self.assertTrue(calls)
        for messages in calls:                    # 初稿 + 第一读者校验都要带
            self.assertIn("参考写作风格《冷峻短句》", messages[0]["content"])
            self.assertIn("句子不超过 20 字", messages[0]["content"])

    def test_without_style_ref_no_injection(self):
        from vigil.novels import flow as novels_flow

        plain = self.storage.add_novel(title="另一本")
        calls = []

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            calls.append(messages)
            return ('{"ok": true}', None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream", side_effect=fake_llm):
            novels_flow.run_generation_action(
                self.storage, plain["uid"], "gen_synopsis",
                {"prompt": "简述"}, {"api_key": "k", "model": "m"})
        for messages in calls:
            self.assertNotIn("参考写作风格", messages[0]["content"])


class StyleSchemaTest(unittest.TestCase):

    def test_table_exists(self):
        # 小说相关 DDL 都在 FTS_SCHEMA 里（storage_core 两段都 executescript）
        ddl = storage_schema.SCHEMA + storage_schema.FTS_SCHEMA
        self.assertIn("novel_styles", ddl)
        self.assertIn("style_ref", ddl)


if __name__ == "__main__":
    unittest.main()
