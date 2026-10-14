"""小说（AI 长篇写作）契约测试：三表 CRUD、上下文装配、存档写回、批量队列。"""
import os
import sys
import json
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class NovelApiTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)
        _, d = self.call("POST", "/api/novels", {"title": "潮痕", "genre": "现实主义"})
        self.uid = d["novel"]["uid"]
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第一章", "outline": "回城"})
        self.cid = d["chapter"]["id"]
        self.call("POST", f"/api/novels/{self.uid}/bible",
                  {"category": "character", "name": "林晚舟",
                   "content": "纪录片剪辑师，回乡奔丧",
                   "extras": {"aliases": ["晚舟"], "state": "完好"}})
        self.call("POST", f"/api/novels/{self.uid}/bible",
                  {"category": "world", "name": "老城",
                   "content": "滨海老城", "extras": {"rules": "死者不可复活"}})
        self.storage.set_setting("report", {"llm": {
            "api_key": "sk-test", "base_url": "https://example.com/v1",
            "model": "test-model"}})
        # 智能体默认行为对存量测试的契约：关工具（走原 llm_call/流式 mock 路径）、
        # 关自动润色、评审轮次 1（单轮放行，个别用例自己覆盖 loop_rounds）
        self.storage.set_setting("ai", {"novel": {
            "tools_enabled": False, "auto_polish": False, "loop_rounds": 1}})

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_novel_crud_and_chapters(self):
        _, d = self.call("GET", "/api/novels")
        self.assertEqual(d["items"][0]["title"], "潮痕")
        _, d = self.call("GET", f"/api/novels/{self.uid}")
        self.assertEqual(len(d["chapters"]), 1)
        self.call("PUT", f"/api/novels/{self.uid}",
                  {"synopsis": "三幕总纲",
                   "volumes": [{"idx": 1, "title": "第一卷", "summary": "卷纲"}]})
        _, d = self.call("GET", f"/api/novels/{self.uid}")
        self.assertEqual(d["novel"]["volumes"][0]["title"], "第一卷")
        # 移动边界：唯一一章上移应原样返回
        _, d = self.call("POST", f"/api/novels/chapters/{self.cid}/move",
                         {"direction": "up"})
        self.assertEqual(d["chapter"]["id"], self.cid)
        with self.assertRaises(ApiError):
            self.call("GET", "/api/novels/nope0000000")

    def test_build_context_recipe(self):
        """上下文配方：名册+别名/硬规则/总纲卷纲/铁律，缺一不可。"""
        from vigil import novels as nm
        system, user, temp = nm.build_messages(
            self.storage, self.uid, self.cid, "gen_chapter")
        self.assertIn("铁律", system)
        self.assertIn("人物名册", user)
        self.assertIn("林晚舟", user)
        self.assertIn("别名", user)
        self.assertIn("死者不可复活", user)
        # 场景装配类动作不带正文原文块
        _, user2, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                        "chapter_card")
        self.assertNotIn("结尾原文", user2)

    def test_archive_apply_state_machine(self):
        """存档写回：新钩子进候选池，后文再回来才升格（planted→reinforced→paid）。"""
        from vigil import novels as nm
        data = {"summary": "林晚舟回屿城奔丧", "timeline": "第1天",
                "character_updates": [{"name": "晚舟",
                                       "state": "悲恸，得知母亲遗物缺失"}],
                "new_characters": [{"name": "阿禾", "desc": "巷口小卖部姑娘"}],
                "foreshadow_planted": [{"name": "母亲的信",
                                        "content": "未拆封的信",
                                        "strength": 7,
                                        "suggest_pos": "第二幕"}],
                "foreshadow_paid": [], "world_updates": []}
        applied = nm.apply_archive(self.storage, self.uid, self.cid, data)
        self.assertEqual(applied["characters"], ["林晚舟"])   # 别名命中标准名
        cards = self.storage.list_bible(self.uid)
        self.assertTrue(any(c["name"] == "阿禾" for c in cards))
        fo = [c for c in cards if c["category"] == "foreshadow"][0]
        # 新钩子 = 候选（不排期、不强制回收），首次提及记 candidate_ch
        self.assertEqual(fo["extras"]["status"], "candidate")
        self.assertEqual(fo["extras"]["candidate_ch"], 1)
        self.assertEqual(fo["extras"]["fb"], "FB01")         # 自动编号
        self.assertEqual(fo["extras"]["strength"], 7)
        self.assertEqual(fo["extras"]["suggest_pos"], "第二幕")
        ch = self.storage.get_chapter(self.cid)
        self.assertIn("奔丧", ch["summary"])
        self.assertEqual(ch["timeline"], "第1天")
        # 候选不补记进细纲 plant（不许为它硬写埋设戏）
        self.assertNotIn("母亲的信",
                         (ch["card"].get("foreshadow_ops") or {}).get("plant", []))
        # 后文另一章再次提起 → 升格正式伏笔（埋设章号记首次提及处）
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章"})
        cid2 = d["chapter"]["id"]
        nm.apply_archive(self.storage, self.uid, cid2,
                         {"summary": "信被提起", "foreshadow_planted": [
                             {"name": "母亲的信", "content": "未拆封的信",
                              "strength": 7}]})
        fo = [c for c in self.storage.list_bible(self.uid, "foreshadow")][0]
        self.assertEqual(fo["extras"]["status"], "planted")
        self.assertEqual(fo["extras"]["planted_ch"], 1)      # 首次提及处
        # 升格后才补记进细纲 plant（它现在是真伏笔了）
        ch2 = self.storage.get_chapter(cid2)
        self.assertIn("母亲的信",
                      (ch2["card"].get("foreshadow_ops") or {}).get("plant", []))
        # 强化（planted→reinforced，强度+2 记章号）
        nm.apply_archive(self.storage, self.uid, cid2,
                         {"summary": "信又现", "foreshadow_reinforced":
                          [{"name": "母亲的信"}]})
        fo = [c for c in self.storage.list_bible(self.uid, "foreshadow")][0]
        self.assertEqual(fo["extras"]["status"], "reinforced")
        self.assertEqual(fo["extras"]["reinforced_ch"], 2)
        self.assertEqual(fo["extras"]["strength"], 9)        # 强化 +2
        # 再强化（reinforced→reinforced，强度到顶不重复涨）
        nm.apply_archive(self.storage, self.uid, cid2,
                         {"summary": "信再现", "foreshadow_reinforced":
                          [{"name": "母亲的信"}]})
        fo = [c for c in self.storage.list_bible(self.uid, "foreshadow")][0]
        self.assertEqual(fo["extras"]["status"], "reinforced")
        self.assertEqual(fo["extras"]["reinforced_ch"], 2)
        self.assertEqual(fo["extras"]["strength"], 9)
        # 回收
        nm.apply_archive(self.storage, self.uid, cid2,
                         {"summary": "拆信", "foreshadow_paid":
                          [{"name": "母亲的信"}]})
        fo = [c for c in self.storage.list_bible(self.uid, "foreshadow")][0]
        self.assertEqual(fo["extras"]["status"], "paid")
        self.assertEqual(fo["extras"]["paid_ch"], 2)

    def test_candidate_pool_discards_one_off_details(self):
        """候选池就是假伏笔的坟场：同章重复报不升格；候选不进排期/悬空预警。"""
        from vigil import novels as nm
        plant = {"summary": "s", "foreshadow_planted": [
            {"name": "随口的玩笑", "content": "一句对话", "strength": 6}]}
        nm.apply_archive(self.storage, self.uid, self.cid, dict(plant))
        # 同一章重复报：不升格、不长卡
        nm.apply_archive(self.storage, self.uid, self.cid, dict(plant))
        fo = next(c for c in self.storage.list_bible(self.uid, "foreshadow"))
        self.assertEqual(fo["extras"]["status"], "candidate")
        # 候选不排期（细纲里不该出现催收条目）
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章"})
        cid2 = d["chapter"]["id"]
        nm.schedule_foreshadow_pays(self.storage, self.uid)
        pay = nm._fb_names((self.storage.get_chapter(cid2)["card"]
                            .get("foreshadow_ops") or {}).get("pay", []))
        self.assertNotIn("随口的玩笑", pay, "候选不许排强制回收")
        # 候选不报悬空
        _, hd = self.call("GET", f"/api/novels/{self.uid}/health")
        self.assertFalse(any("随口的玩笑" in r.get("text", "")
                             for r in hd["risks"] if r["kind"] == "orphan_fb"))

    def test_review_checks_card_ops(self):
        """审查对照细纲：清单进上下文，指令要求逐条勾 plant/pay。"""
        from vigil import novels as nm
        self.storage.update_chapter(
            self.cid,
            card={"characters": ["林晚舟"], "conflict": "奔丧",
                  "turn": "大", "target_words": 3000,
                  "foreshadow_ops": {"plant": [{"name": "母亲的信",
                                                "beat": "抽屉深处一封未拆封的信"}],
                                     "pay": []}})
        _, user, _ = nm.build_messages(self.storage, self.uid, self.cid, "review")
        self.assertIn("本章细纲（对照基准", user)
        self.assertIn("必须埋设", user)
        self.assertIn("母亲的信", user)
        self.assertIn("未拆封的信", user)   # beat 不截断
        self.assertIn("missed_plant", nm._ACTIONS["review"]["instruction"])
        self.assertIn("missed_pay", nm._ACTIONS["review"]["instruction"])
        self.assertIn("card_mismatch", nm._ACTIONS["review"]["instruction"])
        # 写整章同样拿到清单 + 字数
        _, user2, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                        "gen_chapter")
        self.assertIn("本章细纲（必须逐条落实）", user2)
        self.assertIn("字数目标：3000", user2)
        self.assertIn("必须埋设", user2)

    def test_archive_auto_suggest_pos_for_invented_plant(self):
        """正文多出来的埋点：没给建议位置就按强度自动排期，后续才收得到。"""
        from vigil import novels as nm
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "多埋了一个坑", "timeline": "第1天",
            "foreshadow_planted": [
                {"name": "巷口的鞋印", "content": "门口多了一双不属于她的鞋",
                 "strength": 8},
                {"name": "生锈的钥匙", "content": "抽屉深处的钥匙",
                 "strength": 3}]})
        fo = {c["name"]: c for c in self.storage.list_bible(self.uid, "foreshadow")}
        self.assertIn("2-4章内", fo["巷口的鞋印"]["extras"]["suggest_pos"])
        self.assertIn("8-15章内", fo["生锈的钥匙"]["extras"]["suggest_pos"])
        # 新钩子进候选池：首次提及记 candidate_ch（升格后才转正为 planted_ch）
        self.assertEqual(fo["巷口的鞋印"]["extras"]["candidate_ch"], 1)
        self.assertEqual(fo["巷口的鞋印"]["extras"]["status"], "candidate")

    def test_schedule_foreshadow_pays_patches_future_cards(self):
        """预生成细纲也能填坑：未排期的伏笔补进后面空章的 foreshadow_ops.pay。"""
        from vigil import novels as nm
        # 三章：第1章有正文，第2/3章还是空的（大纲阶段预生成的细纲）
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章", "outline": "续"})
        cid2 = d["chapter"]["id"]
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第三章", "outline": "再续"})
        cid3 = d["chapter"]["id"]
        self.storage.update_chapter(self.cid, body="第一章正文。")
        self.storage.update_chapter(
            cid2, card={"characters": ["林晚舟"],
                        "foreshadow_ops": {"plant": [], "pay": []}})
        self.storage.update_chapter(
            cid3, card={"characters": ["林晚舟"],
                        "foreshadow_ops": {"plant": [], "pay": []}})
        # 第1章埋了个坑（规划中的正式伏笔，被正文认领），
        # 建议 4-8 章内回收 → 应落到第 5 章附近，
        # 但只有第 2/3 章空着 → 落进最后一章（最近可达的空章）
        self.storage.add_bible(
            self.uid, "foreshadow", "母亲的信", "未拆封的信",
            {"status": "planned", "fb": "FB01", "strength": 6,
             "suggest_pos": "建议4-8章内回收"})
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "埋坑", "foreshadow_planted": [
                {"name": "母亲的信", "content": "未拆封的信",
                 "strength": 6, "suggest_pos": "建议4-8章内回收"}]})
        # apply_archive 已自动排期；再来一次应当幂等
        again = nm.schedule_foreshadow_pays(self.storage, self.uid)
        self.assertEqual(again, [])
        ch3 = self.storage.get_chapter(cid3)
        pay3 = nm._fb_names((ch3["card"].get("foreshadow_ops") or {}).get("pay", []))
        self.assertIn("母亲的信", pay3)
        # 临写前指定本章：逾期的坑优先排进 prefer 章
        self.storage.add_bible(self.uid, "foreshadow", "巷口的鞋印",
                               "门口多了一双不属于她的鞋",
                               {"status": "planted", "fb": "FB99",
                                "strength": 9, "suggest_pos": "1章内",
                                "planted_ch": 1})
        nm.schedule_foreshadow_pays(self.storage, self.uid,
                                    prefer_chapter_id=cid2)
        ch2 = self.storage.get_chapter(cid2)
        pay2 = nm._fb_names((ch2["card"].get("foreshadow_ops") or {}).get("pay", []))
        self.assertIn("巷口的鞋印", pay2)

    def test_card_match_score(self):
        """细纲匹配度：按埋/收/冲突转折扣分，写进章节卡。"""
        from vigil import novels as nm
        card = {"conflict": "奔丧", "turn": "大",
                "foreshadow_ops": {"plant": ["母亲的信"], "pay": ["巷口的鞋印"]}}
        # 4 项检查全过
        self.assertEqual(nm.card_match_score(card, []), 100)
        # 漏 1 个埋点 → 75
        self.assertEqual(nm.card_match_score(
            card, [{"type": "missed_plant", "detail": "x"}]), 75)
        # 非细纲类问题不扣分
        self.assertEqual(nm.card_match_score(
            card, [{"type": "timeline", "detail": "x"}]), 100)
        # 没有可核对的细纲项
        self.assertEqual(nm.card_match_score({}, []), 100)

    def test_soft_issues_take_points_off(self):
        """语病/套话（text / ai_cliche）也扣分：每条 −5、最多 −20。"""
        from vigil import novels as nm
        card = {"conflict": "奔丧", "turn": "大",
                "foreshadow_ops": {"plant": ["母亲的信"], "pay": ["巷口的鞋印"]}}
        self.assertEqual(nm.card_match_score(
            card, [{"type": "text", "detail": "语病"}]), 95)
        self.assertEqual(nm.card_match_score(
            card, [{"type": "text"}, {"type": "text"}]), 90)
        self.assertEqual(nm.card_match_score(
            card, [{"type": "text"}] * 3 + [{"type": "ai_cliche"}]), 80)
        # 封顶 −20：8 条软问题也只扣 20
        self.assertEqual(nm.card_match_score(
            card, [{"type": "text"}] * 8), 80)
        # 硬缺口与软问题叠加
        self.assertEqual(nm.card_match_score(
            card, [{"type": "missed_pay"}, {"type": "text"}]), 70)

    def test_no_checklist_score_decays_by_issue(self):
        """细纲没排硬任务时：按问题条数递减，不再一律 80。"""
        from vigil import novels as nm
        self.assertEqual(nm.card_match_score({}, []), 100)
        self.assertEqual(nm.card_match_score(
            {}, [{"type": "missed_plant", "detail": "x"}]), 80)
        self.assertEqual(nm.card_match_score(
            {}, [{"type": "missed_plant"}, {"type": "card_mismatch"}]), 60)
        self.assertEqual(nm.card_match_score(
            {}, [{"type": "text"}]), 95)

    def test_revert_archive_undoes_side_effects(self):
        """重写前回滚：人物状态/新建人物/埋点/回收全部还原。"""
        from vigil import novels as nm
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "回城奔丧", "timeline": "第1天",
            "character_updates": [{"name": "林晚舟", "state": "悲恸"}],
            "new_characters": [{"name": "阿禾", "desc": "小卖部姑娘"}],
            "foreshadow_planted": [{"name": "母亲的信", "content": "未拆封",
                                   "strength": 7, "suggest_pos": "第二幕"}],
            "world_updates": [{"name": "老城码头", "content": "旧码头废弃"}]})
        self.storage.update_chapter(self.cid, body="旧正文")
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "拆信", "foreshadow_paid": [{"name": "母亲的信"}]})
        out = nm.revert_archive(self.storage, self.uid, self.cid)
        self.assertTrue(out["reverted"])
        # 人物状态还原（setuptools 里初始 state=完好）
        ch_card = [c for c in self.storage.list_bible(self.uid, "character")
                   if c["name"] == "林晚舟"][0]
        self.assertEqual((ch_card.get("extras") or {}).get("state"), "完好")
        # 新建人物消失
        self.assertFalse(any(c["name"] == "阿禾"
                             for c in self.storage.list_bible(self.uid)))
        # 伏笔卡消失（本章新建的）
        self.assertFalse(any(c["name"] == "母亲的信"
                             for c in self.storage.list_bible(self.uid, "foreshadow")))
        # 摘要/时间线/审查清空
        ch = self.storage.get_chapter(self.cid)
        self.assertEqual(ch["summary"], "")
        self.assertEqual(ch["timeline"], "")
        self.assertIn(ch["issues"], (None, []))
        self.assertEqual(ch.get("archive_log") or [], [])

    def test_batch_rewrite_reverts_then_regenerates(self):
        """批量重写：先回滚旧存档，再走生成链；结束后正文为新内容。"""
        from vigil import novels as nm
        # 先写一版并存档（留下侧效应）
        self.storage.update_chapter(self.cid, body="旧正文旧正文旧正文")
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "旧摘要", "timeline": "第1天",
            "foreshadow_planted": [{"name": "旧坑", "content": "x", "strength": 5}],
            "new_characters": [{"name": "路人甲", "desc": "y"}]})
        self.assertTrue(any(c["name"] == "旧坑"
                            for c in self.storage.list_bible(self.uid, "foreshadow")))
        calls = {"n": 0}

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            calls["n"] += 1
            tail = messages[1]["content"]
            if "存档" in tail:
                return ('{"summary":"新摘要","timeline":"第2天",'
                        '"character_updates":[],"new_characters":[],'
                        '"foreshadow_planted":[],"foreshadow_paid":[],'
                        '"world_updates":[]}', None)
            if "issues" in tail.split("【任务】")[-1]:
                return ('{"issues":[]}', None)
            return ('{"title":"新章","outline":"新","characters":["林晚舟"],'
                    '"scene":"s","conflict":"c","foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"第2天"}', None)

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            body = "新正文内容。林晚舟继续前行。"
            if on_delta:
                on_delta(body, "")
            return (body, "", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            _, d = self.call("POST", f"/api/novels/{self.uid}/generate-batch",
                             {"from": 1, "to": 1, "rewrite": True})
            self.assertTrue(d["ok"])
            import time as _t
            for _ in range(80):
                _, st = self.call("GET", f"/api/novels/{self.uid}/batch-status")
                if st.get("done"):
                    break
                _t.sleep(0.05)
        _, st = self.call("GET", f"/api/novels/{self.uid}/batch-status")
        self.assertTrue(st["done"], f"batch 未完成：{st}")
        self.assertFalse(st.get("error"), f"批量重写报错：{st.get('error')}")
        ch = self.storage.get_chapter(self.cid)
        self.assertIn("新正文", ch["body"])
        self.assertIn("新摘要", ch["summary"])
        # 旧坑已随回滚删掉
        self.assertFalse(any(c["name"] == "旧坑"
                             for c in self.storage.list_bible(self.uid, "foreshadow")))
        self.assertFalse(any(c["name"] == "路人甲"
                             for c in self.storage.list_bible(self.uid, "character")))

    def test_context_injects_character_triangle_and_fb(self):
        """上下文装配：驱动力三角/秘密/弱点/台词风格 + FB 编号账本。"""
        from vigil import novels as nm
        ch_card = self.storage.list_bible(self.uid, "character")[0]
        self.storage.update_bible(ch_card["id"], extras={
            "aliases": ["晚舟"], "state": "完好", "role": "主角",
            "goals": {"surface": "查明母亲死因", "deep": "被认可",
                      "soul": "守住人性"},
            "secrets": "身世之谜", "weaknesses": "心软",
            "speech": "冷峻短句"})
        self.storage.update_chapter(self.cid, card={"characters": ["林晚舟"]})
        system, user, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                            "gen_chapter")
        self.assertIn("[主角]", user)
        self.assertIn("人物卡·林晚舟", user)
        self.assertIn("驱动力三角", user)
        self.assertIn("表面追求：查明母亲死因", user)
        self.assertIn("台词风格", user)

    def test_archive_claims_planned_foreshadow(self):
        """规划中的伏笔被正文埋设后：认领转 planted，不重复建卡。"""
        from vigil import novels as nm
        self.call("POST", f"/api/novels/{self.uid}/bible",
                  {"category": "foreshadow", "name": "残印",
                   "content": "同源残印线索",
                   "extras": {"status": "planned", "fb": "FB01",
                              "strength": 6, "suggest_pos": "黄金三章"}})
        before = len(self.storage.list_bible(self.uid, "foreshadow"))
        nm.apply_archive(self.storage, self.uid, self.cid,
                         {"summary": "s", "foreshadow_planted": [
                             {"name": "残印", "content": "同源残印线索",
                              "strength": 8}]})
        fos = self.storage.list_bible(self.uid, "foreshadow")
        self.assertEqual(len(fos), before)             # 不重复建卡
        fo = fos[0]
        self.assertEqual(fo["extras"]["status"], "planted")
        self.assertEqual(fo["extras"]["planted_ch"], 1)
        self.assertEqual(fo["extras"]["strength"], 8)  # 埋设时更新强度
        self.assertEqual(fo["extras"]["fb"], "FB01")   # 保留原编号

    def test_chapter_card_context_includes_prev_chapter(self):
        """起草细纲必须看到前情摘要链、上一章结尾原文与未收伏笔账本。"""
        from vigil import novels as nm
        self.call("PUT", f"/api/novels/chapters/{self.cid}",
                  {"body": "林晚舟回到屿城，推开老宅的门。"})
        nm.apply_archive(self.storage, self.uid, self.cid,
                         {"summary": "林晚舟回屿城奔丧", "timeline": "第1天",
                          "foreshadow_planted": [{"name": "母亲的信",
                                                  "content": "未拆封"}]})
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章"})
        cid2 = d["chapter"]["id"]
        self.call("PUT", f"/api/novels/chapters/{cid2}", {"body": "第二章开头。"})
        system, user, _ = nm.build_messages(self.storage, self.uid, cid2,
                                            "chapter_card")
        self.assertIn("前情摘要", user)
        self.assertIn("奔丧", user)                      # 上一章摘要进了上下文
        self.assertIn("上一章", user)
        self.assertIn("推开老宅的门", user)               # 上一章结尾原文进了上下文
        self.assertIn("伏笔账本", user)
        self.assertIn("母亲的信", user)

    def test_ai_action_and_archive_endpoint(self):
        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            if on_delta:
                on_delta("正文", "")
            return ("正文", "", None)

        with mock.patch("vigil.reports.llm_call_stream",
                        side_effect=fake_stream):
            _, d = self.call("POST", "/api/novels/ai",
                             {"action": "gen_chapter", "novel_uid": self.uid,
                              "chapter_id": self.cid})
        _, r = self.call("GET", "/api/ai/chat/result", None,
                         {"job_id": [d["job_id"]]})
        self.assertTrue(r["done"])
        self.assertEqual(r["text"], "正文")
        with self.assertRaises(ApiError):
            self.call("POST", "/api/novels/ai",
                      {"action": "nope", "novel_uid": self.uid})
        _, d = self.call("POST", "/api/novels/ai/archive",
                         {"novel_uid": self.uid, "chapter_id": self.cid,
                          "data": {"summary": "x"}})
        self.assertTrue(d["ok"])

    def test_fix_issue_action(self):
        """审查问题修复：AI 出 register/rewrite 方案，登记走 archive 状态机。"""
        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            user = messages[1]["content"]
            # 问题本体必须真的进了 prompt——只出现指令里那句「针对【待修复问题】」
            # 是假阳性（曾经的 bug：issue JSON 被 prompt 白名单挡在外面）
            assert "人物名册" in user          # 名册上下文已注入
            assert '"type":"foreshadow"' in user
            assert "【待修复问题】" in user
            if on_delta:
                on_delta('{"kind":"register_foreshadow","name":"残印","content":"同源残印"}', "")
            return ('{"kind":"register_foreshadow","name":"残印","content":"同源残印"}',
                    "", None)

        with mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            _, d = self.call("POST", "/api/novels/ai",
                             {"action": "fix_issue", "novel_uid": self.uid,
                              "chapter_id": self.cid,
                              "prompt": '{"type":"foreshadow","detail":"新埋了账本没有的伏笔"}'})
        _, r = self.call("GET", "/api/ai/chat/result", None,
                         {"job_id": [d["job_id"]]})
        self.assertTrue(r["done"])
        # 前端拿到方案后走 archive 登记伏笔（复用状态机）
        _, d2 = self.call("POST", "/api/novels/ai/archive",
                          {"novel_uid": self.uid, "chapter_id": self.cid,
                           "data": {"foreshadow_planted": [
                               {"name": "残印", "content": "同源残印"}]}})
        self.assertTrue(d2["ok"])
        fo = [c for c in self.storage.list_bible(self.uid, "foreshadow")
              if c["name"] == "残印"][0]
        # 新登记的钩子进候选池：后文再出现才升格为正式伏笔
        self.assertEqual(fo["extras"]["status"], "candidate")

    def test_batch_generation_serial(self):
        """批量：逐章 细纲→正文→存档→审查；存档自动写回，摘要链不断。"""
        calls = {"n": 0}

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            calls["n"] += 1
            tail = messages[1]["content"]
            if "misses" in tail:        # 评审：出一条带证据的缺口（轮次 1 直接放行落库）
                return ('{"ok":false,"misses":[{"item":"【必须埋设】「母亲的信」",'
                        '"type":"missed_plant","detail":"批量测试问题",'
                        '"evidence":"正文原句"}]}', None)
            if "存档" in tail:
                return ('{"summary":"本章摘要：林晚舟回屿城。","timeline":"第1天",'
                        '"character_updates":[],"new_characters":[],'
                        '"foreshadow_planted":[],"foreshadow_paid":[],'
                        '"world_updates":[]}', None)
            return ('{"title":"第一章","outline":"回城","characters":["林晚舟"],'
                    '"scene":"屿城","conflict":"奔丧",'
                    '"foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"第1天"}', None)

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            calls["n"] += 1
            body = ("第一章正文内容。林晚舟回到屿城。\n\n"
                    "【本章存档·新人物登记】\\[新人物\\]张三（别名：老张）：路人。")
            if on_delta:
                on_delta(body, "")
            return (body, "", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream",
                        side_effect=fake_stream):
            self.call("POST", f"/api/novels/{self.uid}/generate-batch",
                      {"from": 1, "to": 1})
            st = {}
            for _ in range(200):
                _, st = self.call("GET", f"/api/novels/{self.uid}/batch-status")
                if st["done"]:
                    break
                time.sleep(0.05)
        self.assertTrue(st["done"])
        self.assertEqual(st["done_ch"], 1)
        ch = self.storage.get_chapter(self.cid)
        self.assertIn("正文内容", ch["body"])
        self.assertTrue(ch["summary"], "批量后摘要链应有值")
        self.assertEqual(ch["card"].get("characters"), ["林晚舟"])
        # 细纲+正文+评审+存档 = 4 次；本章是全书最后一章 → 卷末复盘再 +1（全书审读）
        self.assertEqual(calls["n"], 5)
        self.assertNotIn("本章存档", ch["body"], "正文末尾的存档元信息应被裁掉")
        # 生成过程要能被前端看到：实时 live + 各步骤轨迹（对话泡展示用）
        self.assertIn("live", st)
        self.assertIsInstance(st["messages"], list)
        self.assertTrue({"细纲", "正文", "存档", "评审"}
                        <= {m["label"] for m in st["messages"]},
                        f"缺步骤轨迹：{[m['label'] for m in st['messages']]}")
        self.assertEqual(ch["issues"][0]["detail"], "批量测试问题",
                         "评审结论要落章节列（持久化）")
        self.assertEqual(ch["issues"][0]["quote"], "正文原句",
                         "issue 要带 evidence 原句（映射为 quote）")

    def test_batch_skips_failed_chapter_and_continues(self):
        """单章失败不报废整批：记 issue 后继续下一章（单章自动重试 1 次）。"""
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章", "outline": "续"})
        cid2 = d["chapter"]["id"]
        self.storage.update_chapter(self.cid, card={"characters": ["林晚舟"],
                                                    "conflict": "奔丧"})
        self.storage.update_chapter(cid2, card={"characters": ["林晚舟"],
                                                "conflict": "推进"})
        state = {"body_calls": 0}

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            tail = messages[1]["content"]
            if "misses" in tail:
                return ('{"ok":true,"misses":[]}', None)
            if "存档" in tail:
                return ('{"summary":"摘要","timeline":"","character_updates":[],'
                        '"new_characters":[],"foreshadow_planted":[],'
                        '"foreshadow_paid":[],"world_updates":[]}', None)
            return ('{"title":"章","outline":"纲","characters":["林晚舟"],'
                    '"scene":"s","conflict":"c",'
                    '"foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"t"}', None)

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            state["body_calls"] += 1
            if state["body_calls"] <= 2:   # 第一章两次尝试都失败
                raise RuntimeError("LLM 挂了")
            body = "第二章正文内容。林晚舟继续前进。"
            if on_delta:
                on_delta(body, "")
            return (body, "", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream",
                        side_effect=fake_stream):
            self.call("POST", f"/api/novels/{self.uid}/generate-batch",
                      {"from": 1, "to": 2})
            st = {}
            for _ in range(200):
                _, st = self.call("GET", f"/api/novels/{self.uid}/batch-status")
                if st["done"]:
                    break
                time.sleep(0.05)
        self.assertTrue(st["done"])
        self.assertIsNone(st["error"], "单章失败不应中止整批")
        self.assertEqual(st["done_ch"], 1)
        self.assertTrue(any(i.get("type") == "chapter_failed"
                            for i in st["issues"]), st["issues"])
        self.assertIn("第二章正文内容", self.storage.get_chapter(cid2)["body"])

    def test_batch_aborts_after_two_consecutive_failures(self):
        """连续两章失败熔断：API 挂掉时别继续烧钱。"""
        self.call("POST", f"/api/novels/{self.uid}/chapters",
                  {"title": "第二章", "outline": "续"})

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            tail = messages[1]["content"]
            if "misses" in tail:
                return ('{"ok":true,"misses":[]}', None)
            return ('{"title":"章","outline":"纲","characters":["林晚舟"],'
                    '"scene":"s","conflict":"c",'
                    '"foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"t"}', None)

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            raise RuntimeError("API 挂了")

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream",
                        side_effect=fake_stream):
            self.call("POST", f"/api/novels/{self.uid}/generate-batch",
                      {"from": 1, "to": 2})
            st = {}
            for _ in range(200):
                _, st = self.call("GET", f"/api/novels/{self.uid}/batch-status")
                if st["done"]:
                    break
                time.sleep(0.05)
        self.assertTrue(st["done"])
        self.assertIn("连续", st["error"] or "")
        self.assertEqual(st["done_ch"], 0)

    def test_ai_chat_stop_endpoint(self):
        """AI 任务可停止：stop 标志置位并在 result 里回传；未知 job 404。"""
        job = {"text": "", "reasoning": "", "done": False, "error": None,
               "stop": False, "created": time.time(),
               "lock": threading.Lock()}
        self.api._ai_jobs()["testjob"] = job
        _, d = self.call("POST", "/api/ai/chat/stop", {"job_id": "testjob"})
        self.assertTrue(d["ok"])
        self.assertTrue(job["stop"])
        _, d2 = self.call("GET", "/api/ai/chat/result",
                          query={"job_id": ["testjob"]})
        self.assertTrue(d2["stop"])
        self.assertFalse(d2["done"])
        with self.assertRaises(ApiError):
            self.call("POST", "/api/ai/chat/stop", {"job_id": "nope"})

    def test_review_action_failure_keeps_issues(self):
        """review_chapter 失败时绝不动已有问题清单（不许误报「未发现问题」）。"""
        from vigil.novels import flow as novels_flow
        from vigil import reports
        self.storage.update_chapter(
            self.cid, issues=[{"type": "rule", "detail": "老问题"}])
        with mock.patch.object(reports, "llm_call",
                               return_value=(None, "LLM 挂了")):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "review_chapter",
                {"chapter_id": self.cid}, {"api_key": "k"})
        self.assertFalse(r["ok"])
        ch = self.storage.get_chapter(self.cid)
        self.assertEqual(ch["issues"][0]["detail"], "老问题")
        self.assertIn("未改动", r["summary"])

    def test_max_tokens_clamp_retry(self):
        """provider 拒绝 max_tokens 超限时自动钳位重试（不跟动作下限死磕）。"""
        import io
        import urllib.error
        from vigil import reports

        class FakeResp(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        bodies = []

        def fake_open(base, cfg, body, timeout, **kw):
            bodies.append(dict(body))
            if len(bodies) == 1:
                raise urllib.error.HTTPError(
                    "https://x/v1/chat/completions", 400, "Bad Request", {},
                    io.BytesIO(json.dumps({"error": {
                        "message": "max_tokens is too large: 16000 requested, "
                                   "at most 2048"}}).encode()))
            return FakeResp(json.dumps(
                {"choices": [{"message": {"content": "成功"}}]}).encode())

        with mock.patch.object(reports, "_open_chat", side_effect=fake_open):
            text, err = reports.llm_call(
                [{"role": "user", "content": "hi"}],
                {"api_key": "k", "model": "m", "max_tokens": 16000})
        self.assertIsNone(err)
        self.assertEqual(text, "成功")
        self.assertEqual(bodies[0]["max_tokens"], 16000)
        self.assertEqual(bodies[1]["max_tokens"], 2048)

    def test_issues_persist_and_invalidate_on_body_change(self):
        """审查结论三态持久化：None=没审过、[]=通过、[{...}]=有问题。"""
        # 新章：从未审查
        self.assertIsNone(self.storage.get_chapter(self.cid)["issues"])
        # 写入有问题的结论 → 持久化
        self.storage.update_chapter(
            self.cid, title="改了标题",
            issues=[{"type": "rule", "detail": "硬规则冲突"}])
        self.assertEqual(
            self.storage.get_chapter(self.cid)["issues"][0]["detail"],
            "硬规则冲突")
        # 审查通过（空列表）也要能区分「没审过」
        self.storage.update_chapter(self.cid, issues=[])
        self.assertEqual(self.storage.get_chapter(self.cid)["issues"], [])
        self.storage.update_chapter(
            self.cid, issues=[{"type": "rule", "detail": "硬规则冲突"}])
        # 改正文 → 结论失效（回到从未审查）
        self.storage.update_chapter(self.cid, body="正文被改写了")
        self.assertIsNone(self.storage.get_chapter(self.cid)["issues"])
        # 批量/审查路径是分两次写（先正文后 issues），后写的生效
        self.storage.update_chapter(self.cid, body="又改了一次")
        self.storage.update_chapter(
            self.cid, issues=[{"type": "timeline", "detail": "时间断裂"}])
        self.assertEqual(
            len(self.storage.get_chapter(self.cid)["issues"]), 1)
        # HTTP 层同样认 issues 字段（前端审查/忽略都走它）
        _, d = self.call("PUT", f"/api/novels/chapters/{self.cid}",
                         {"issues": [{"type": "foreshadow", "detail": "埋了没登记"}]})
        self.assertEqual(d["chapter"]["issues"][0]["detail"], "埋了没登记")
        # 刷新后前端能读回
        _, d2 = self.call("GET", f"/api/novels/{self.uid}")
        ch = next(c for c in d2["chapters"] if c["id"] == self.cid)
        self.assertEqual(ch["issues"][0]["detail"], "埋了没登记")

    def test_tool_writes_list_and_revert_api(self):
        """改动历史：列表带 hunk，单条 LIFO 回滚后正文还原。"""
        from vigil.novels import agent as na
        self.storage.update_chapter(self.cid, body="甲乙丙丁戊。" * 20 + "句末唯一处")
        ctx = na.ToolContext(storage=self.storage, novel_uid=self.uid,
                             chapter_id=self.cid, run_id="api-t",
                             cfg={"api_key": "k"}, current_call_id="api-t1")
        r = na.dispatch(ctx, {"id": "api-t1", "function": {
            "name": "edit_text",
            "arguments": '{"old": "句末唯一处", "new": "XY改过"}'}}, {}, {})
        self.assertTrue(r["ok"], r)
        _, d = self.call("GET", f"/api/novels/chapters/{self.cid}/tool-writes")
        self.assertTrue(d["ok"])
        self.assertEqual(len(d["writes"]), 1)
        w = d["writes"][0]
        self.assertEqual(w["tool_name"], "edit_text")
        self.assertEqual(w["hunk"]["del"], "句末唯一处")
        self.assertEqual(w["hunk"]["ins"], "XY改过")
        self.assertIn("body", d["chapter"])
        _, d2 = self.call("POST",
                          f"/api/novels/chapters/{self.cid}/tool-writes/revert",
                          {"tool_call_id": "api-t1"})
        self.assertTrue(d2["ok"])
        self.assertIn("句末唯一处", d2["chapter"]["body"])
        self.assertNotIn("XY改过", d2["chapter"]["body"])
        # 已回滚再撤 → 400
        with self.assertRaises(ApiError):
            self.call("POST",
                      f"/api/novels/chapters/{self.cid}/tool-writes/revert",
                      {"tool_call_id": "api-t1"})

    def test_strip_meta_tail(self):
        from vigil.novels import strip_meta_tail
        body = "　　她盯着那点红光看了三秒。\n\n【本章存档·新人物登记】" \
               "\\[新人物\\]老崔（别名：捡破烂的老头）：便利店拾荒者。"
        self.assertEqual(strip_meta_tail(body), "　　她盯着那点红光看了三秒。")
        # 无元信息的正文原样返回
        plain = "　　第一段。\n\n　　第二段。"
        self.assertEqual(strip_meta_tail(plain), plain)
        # 标记出现在正文当中（非尾部超长块）不动，避免误删
        long_tail = "【本章存档】" + "设定" * 3000
        self.assertEqual(strip_meta_tail(long_tail), long_tail)

    def test_context_includes_book_digest(self):
        """摘要链进上下文且去重：最近 30 章走前情摘要，窗口外的更早章走大事记。"""
        from vigil import novels as nm
        # 33 章全部有摘要：前情窗(30)只盖得住最近 30 章，
        # 最早 2 章必须由大事记兜住——既不漏章也不与前情重复注入
        for i in range(32):
            _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                             {"title": f"第{i}章"})
            self.storage.update_chapter(d["chapter"]["id"],
                                        summary=f"第{i}章的摘要事件")
        rows = self.storage.list_chapters(self.uid)
        self.storage.update_chapter(rows[0]["id"], summary="回城奔丧，母亲遗物失踪")
        self.storage.update_chapter(rows[1]["id"], summary="老宅翻找，发现旧信封")
        cur = rows[-1]
        _, user, _ = nm.build_messages(self.storage, self.uid, cur["id"],
                                       "gen_chapter")
        # 窗口外最早两章 → 大事记（去重后仍在，不漏章）
        self.assertIn("全书大事记", user)
        digest = user.split("全书大事记", 1)[1]
        self.assertIn("回城奔丧", digest)
        self.assertIn("老宅翻找", digest)
        # 窗口内的摘要只在前情出现一次，不重复进大事记
        self.assertIn("前情摘要", user)
        recent_sec = user.split("前情摘要", 1)[1].split("全书大事记", 1)[0]
        self.assertIn("第2章的摘要事件", recent_sec)
        self.assertNotIn("第2章的摘要事件", digest)
        self.assertIn("本章细纲", user)      # 不裁剪，细纲一定在

    def test_no_context_clipping(self):
        """上下文全量传入：长总纲/长摘要/beat 不被砍掉。"""
        from vigil import novels as nm
        long_syn = "总纲" + "长文" * 2000
        self.call("PUT", f"/api/novels/{self.uid}", {"synopsis": long_syn})
        # 前一章的长摘要（前情链）+ 本章细纲 beat
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章"})
        cid2 = d["chapter"]["id"]
        self.storage.update_chapter(
            self.cid, summary="摘要" + "细节" * 800)
        self.storage.update_chapter(
            cid2, card={"characters": ["林晚舟"],
                        "conflict": "冲突",
                        "target_words": 4000,
                        "foreshadow_ops": {
                            "plant": [{"name": "信",
                                       "beat": "抽屉里一封信"}],
                            "pay": []}})
        _, user, _ = nm.build_messages(self.storage, self.uid, cid2,
                                       "gen_chapter")
        self.assertIn(long_syn, user)                 # 总纲全量
        self.assertIn("细节" * 800, user)             # 前情摘要全量
        self.assertIn("抽屉里一封信", user)           # beat 全量
        self.assertIn("字数目标：4000", user)

    def test_novel_health_stats_and_risks(self):
        """工作台健康度：统计 + 悬空伏笔/低匹配等风险。"""
        self.storage.update_chapter(self.cid, body="有正文")
        self.storage.update_chapter(self.cid, card={
            "characters": ["林晚舟"], "conflict": "c", "match_score": 55,
            "foreshadow_ops": {"plant": [], "pay": []}})
        self.storage.add_bible(self.uid, "foreshadow", "孤坑", "没人收",
                               {"status": "planted", "fb": "FB01",
                                "strength": 9, "planted_ch": 1})
        _, d = self.call("GET", f"/api/novels/{self.uid}/health")
        self.assertTrue(d["ok"])
        self.assertEqual(d["stats"]["chapters"], 1)
        self.assertEqual(d["stats"]["open_fb"], 1)
        kinds = {r["kind"] for r in d["risks"]}
        self.assertIn("orphan_fb", kinds)       # 未排期回收
        self.assertIn("low_match", kinds)       # 匹配度 55
        self.assertIn("unarchived", kinds)      # 有正文没摘要

    def test_genre_style_length_enter_prompts(self):
        """创建时选的题材/风格/篇幅，生成时必须真的进 prompt。"""
        from vigil import novels as nm
        self.call("PUT", f"/api/novels/{self.uid}", {
            "genre": "末世", "style": "fanqie", "length_type": "short"})
        sys1, user1, _ = nm.build_messages(
            self.storage, self.uid, self.cid, "gen_chapter")
        self.assertIn("末世", sys1)                 # 题材进 system
        self.assertIn("短篇", sys1)                 # 篇幅进 system
        self.assertIn("番茄", sys1)                 # 风格进 system
        self.assertIn("篇幅与题材要求", user1)      # 篇幅块进 user
        self.assertIn("末世", user1)
        _, user2, _ = nm.build_messages(
            self.storage, self.uid, self.cid, "book_plan")
        self.assertIn("短篇", user2)                # book_plan 同样带上
        self.assertIn("篇幅要求", user2)
        # 篇幅硬约束贴着任务给，且任务指令不再写死卷章数（曾致短篇出 3 卷）
        self.assertIn("篇幅硬约束", user2)
        self.assertIn("1 卷", user2)
        self.assertIn("6-10 章", user2)
        book_ins = nm._ACTIONS["book_plan"]["instruction"]
        self.assertNotIn("2-4 卷", book_ins)
        self.assertNotIn("10-15 章", book_ins)

    def test_card_normalizes_chinese_keys(self):
        """模型用中文字段名直写细纲卡：读写两侧归一，伏笔操作不能丢。"""
        from vigil.novels import card_gaps, format_card_checklist
        self.storage.update_chapter(self.cid, card={
            "章名": "第二幕", "核心冲突": "目标：保住工号",
            "出场人物": ["林晚舟"], "场景": "屿城",
            "时间地点": "第1天", "悬念强度": 7, "转折量级": "小",
            "字数目标": 2500,
            "伏笔操作": {"埋设": [{"伏笔名": "旧疤", "画面": "烫得贴可乐"}]},
            "逐拍施工表": [{"拍点": "开局", "字数": 600}]})
        ch = self.storage.get_chapter(self.cid)
        c = ch["card"]
        self.assertEqual(c["title"], "第二幕")
        self.assertEqual(c["conflict"], "目标：保住工号")
        self.assertEqual(c["characters"], ["林晚舟"])
        self.assertEqual(c["target_words"], 2500)
        self.assertEqual(c["foreshadow_ops"]["plant"][0]["name"], "旧疤")
        self.assertEqual(c["beats"][0]["desc"], "开局")
        self.assertEqual(c["beats"][0]["words"], 600)
        self.assertEqual(card_gaps(c, "回城"), [], "归一后质检读得到字段")
        self.assertIn("旧疤", format_card_checklist(ch, c))
        # 规范键已存在时不被别名覆盖（防双份）
        self.storage.update_chapter(self.cid, card={
            "conflict": "正牌", "核心冲突": "冒牌"})
        self.assertEqual(self.storage.get_chapter(self.cid)["card"]["conflict"],
                         "正牌")

    def test_fb_tag_names_and_beat_filtering(self):
        """FB 前缀标签能对上账本；跨章 beat 过滤，但「本章回收」显式排期豁免。"""
        from vigil.novels import _fb_names, _is_this_chapter_beat
        self.assertEqual(
            _fb_names(["FB01 旧疤", {"name": "FB02 私聊", "beat": "x"}]),
            ["旧疤", "私聊"])
        self.assertFalse(_is_this_chapter_beat("第3章他出现", 2))
        self.assertTrue(_is_this_chapter_beat("他出现了", 2))
        # 排期器落位的条目：beat 里的第N章是剧透描述，不是跨章指派
        self.assertTrue(_is_this_chapter_beat("本章回收：第3章那段剧透描述", 2))

    def test_schedule_replaces_stray_pay_and_stays_stable(self):
        """回收排错章（beat 指向别章）→ 重新落位；再跑不重复堆条目。"""
        from vigil.novels import schedule_foreshadow_pays
        self.storage.add_bible(self.uid, "foreshadow", name="钥匙", content="c",
                               extras={"status": "planted", "strength": 8,
                                       "planted_ch": 1, "pay_beat": "开锁现场"})
        ch2 = self.storage.add_chapter(self.uid, title="第二章")
        self.storage.update_chapter(ch2["id"], card={
            "foreshadow_ops": {"pay": [{"name": "钥匙",
                                        "beat": "第4章开锁场景"}]}})
        fixed = schedule_foreshadow_pays(self.storage, self.uid)
        self.assertTrue(fixed, "排错章的回收要重新落位")
        pays = self.storage.get_chapter(ch2["id"])["card"]["foreshadow_ops"]["pay"]
        self.assertTrue(any(str(p.get("beat", "")).startswith("本章回收")
                            for p in pays if isinstance(p, dict)), pays)
        n_before = len(pays)
        schedule_foreshadow_pays(self.storage, self.uid)
        pays2 = self.storage.get_chapter(ch2["id"])["card"]["foreshadow_ops"]["pay"]
        self.assertEqual(len(pays2), n_before, "再跑一遍不该重复堆条目")

    def test_clamp_volumes_fills_missing_idx(self):
        """模型直写卷纲漏 idx：按位置补齐（不重排已有编号，保稀疏分卷）。"""
        from vigil.novels import clamp_volumes
        vols, note = clamp_volumes({"length_type": "short"},
                                   [{"title": "A", "summary": "a"},
                                    {"title": "B", "summary": "b"}])
        self.assertEqual(len(vols), 1)          # 短篇 1 卷硬闸
        self.assertEqual(vols[0]["idx"], 1)     # 缺失的 idx 补上
        self.assertIsNotNone(note)
        vols2, _ = clamp_volumes({"length_type": "long"},
                                 [{"title": "A"}, {"idx": 7, "title": "B"}])
        self.assertEqual([v["idx"] for v in vols2], [1, 7])

    def test_clamp_volumes_hard_gate(self):
        """篇幅硬闸：短篇超档截断、主线并入末卷；idx 不重排（保 volume_idx 对应）。"""
        from vigil import novels as nm
        vols = [{"idx": 1, "title": "卷一", "summary": "开端"},
                {"idx": 2, "title": "卷二", "summary": "对抗"},
                {"idx": 3, "title": "卷三", "summary": "结局"}]
        out, note = nm.clamp_volumes({"length_type": "short"}, vols)
        self.assertEqual(len(out), 1)
        self.assertIn("截断", note or "")
        self.assertIn("对抗", out[0]["summary"])     # 多余卷主线并入末卷
        self.assertIn("结局", out[0]["summary"])
        # 不超档原样返回；idx 不重排（手工分卷可能是稀疏编号）
        out2, note2 = nm.clamp_volumes({"length_type": "long"},
                                       [{"idx": 2, "title": "二", "summary": "s"}])
        self.assertIsNone(note2)
        self.assertEqual(out2[0]["idx"], 2)
        # 未设置档位回落 long（4 卷）
        out3, note3 = nm.clamp_volumes({}, vols)
        self.assertIsNone(note3)
        self.assertEqual(len(out3), 3)

    def test_novel_update_clamps_volumes_to_preset(self):
        """novel_update 写 volumes 也过硬闸，响应带 clamp_note。"""
        self.call("PUT", f"/api/novels/{self.uid}", {"length_type": "short"})
        vols = [{"idx": i, "title": f"卷{i}", "summary": f"主线{i}"}
                for i in (1, 2, 3)]
        _, d = self.call("PUT", f"/api/novels/{self.uid}", {"volumes": vols})
        self.assertEqual(len(d["novel"]["volumes"]), 1)
        self.assertIn("截断", d["clamp_note"] or "")
        self.assertEqual(len(self.storage.get_novel(self.uid)["volumes"]), 1)
        # 不超档：clamp_note 为 None
        _, d2 = self.call("PUT", f"/api/novels/{self.uid}",
                          {"volumes": vols[:1]})
        self.assertIsNone(d2["clamp_note"])

    def test_thinking_switch_per_action(self):
        """全部动作保留思考（出文质量优先）：llm_cfg 不注入 thinking 开关。"""
        from vigil import novels as nm
        cfg = {"api_key": "sk-test", "model": "m"}
        for action in ("gen_chapter", "continue", "polish", "book_plan",
                       "foreshadow_plan", "archive", "review", "chapter_card",
                       "verify_chapter"):
            self.assertIsNone(nm.llm_cfg(cfg, action).get("thinking"), action)
        # 注入机制保留：动作显式标 False 时仍能关（应急逃生门）
        nm._ACTIONS["gen_chapter"]["thinking"] = False
        try:
            self.assertIs(nm.llm_cfg(cfg, "gen_chapter").get("thinking"), False)
        finally:
            nm._ACTIONS["gen_chapter"].pop("thinking", None)
        # 返回新对象，不改原 cfg
        self.assertNotIn("thinking", cfg)

    def test_action_max_tokens_prefers_global_setting(self):
        """设置页的全局 Max Tokens 不能被场景默认值顶掉。"""
        from vigil.novels import action_max_tokens
        # 全局 131072 时，场景 16000 不能压回去
        self.assertGreaterEqual(
            action_max_tokens("gen_chapter", 16000, 131072), 131072)
        self.assertGreaterEqual(
            action_max_tokens("gen_chapter", 16000, 512), 16000)  # 动作仍有下限

    def test_foreshadow_plan_context_has_roster_and_synopsis(self):
        """伏笔规划必须带总纲/名册——否则会自创「江迟/九鼎」和人物卡打架。"""
        from vigil import novels as nm
        self.storage.update_novel(
            self.uid, title="称帝",
            synopsis="主角尘埃在江城玩《王座》。")
        self.storage.add_bible(
            self.uid, "character", name="尘埃", content="网管",
            extras={"role": "主角", "aliases": []})
        self.storage.add_bible(
            self.uid, "world", name="王座", content="游戏",
            extras={"rules": "反馈只认既成成就"})
        system, user, _ = nm.build_messages(
            self.storage, self.uid, None, "foreshadow_plan")
        self.assertIn("尘埃", user)
        self.assertIn("王座", user)
        self.assertIn("总纲", user)
        self.assertIn("禁止", user)   # 专名硬锁
        # bible_from_synopsis 同样要锁已有名
        _s2, u2, _ = nm.build_messages(
            self.storage, self.uid, None, "bible_from_synopsis")
        self.assertIn("尘埃", u2)

    def test_llm_timeout_scales_with_max_tokens(self):
        """大输出不能被 30s 读超时掐断；设置值不设上限。"""
        from vigil.reports import llm_params
        # 小输出：用设置值
        self.assertEqual(
            llm_params({"timeout_sec": 30, "max_tokens": 1024})["timeout"], 30)
        # 大输出：按 max_tokens 抬高（131072 → ≥180s）
        self.assertGreaterEqual(
            llm_params({"timeout_sec": 30, "max_tokens": 131072})["timeout"],
            180)
        # 设置值更大时保留设置（无上限）
        self.assertEqual(
            llm_params({"timeout_sec": 3600, "max_tokens": 4096})["timeout"],
            3600)
        # 防误填：低于 5s 抬到 5s
        self.assertEqual(
            llm_params({"timeout_sec": 1, "max_tokens": 512})["timeout"], 5)

    def test_action_max_tokens_ignores_small_scene(self):
        """动作下限/字数折算与全局设置取 max，场景值不能压低。"""
        from vigil import novels as nm
        from vigil.settings_contract import ai_scene_settings
        # 用户设了 131072 → book_plan/写正文都要拿到它
        self.assertEqual(
            nm.action_max_tokens("book_plan", 16000, 131072), 131072)
        self.assertEqual(
            nm.action_max_tokens("gen_chapter", 16000, 131072), 131072)
        # 全局很小 → 用动作下限兜底
        self.assertEqual(
            nm.action_max_tokens("book_plan", 16000, 1024), 48000)
        # 都没设 → 动作下限
        self.assertEqual(nm.action_max_tokens("book_plan"), 48000)
        # 写正文按细纲目标字数放大：1 万字 → ≥3 万 token（盖过 1.6 万下限）
        self.assertEqual(
            nm.action_max_tokens("gen_chapter", 16000, 16000, target_words=10000),
            30000)
        # 全局更大时不降
        self.assertEqual(
            nm.action_max_tokens("gen_chapter", 16000, 131072, target_words=3000),
            131072)
        # ai_scene_settings：全局 131072 时所有场景都拿到它（不被 4000/16000 压住）
        # 注意：全局 LLM 存在 report.llm 域（与周报共用连接）
        self.storage.set_setting("report", {"llm": {"max_tokens": 131072}})
        for sc in ("novel", "notes", "ssh"):
            self.assertEqual(
                ai_scene_settings(self.storage, sc)["max_tokens"], 131072,
                f"场景 {sc} 的 max_tokens 必须跟全局设置")

    def test_salvage_text_from_reasoning(self):
        """模型把答案写进 reasoning、content 为空时，要能捞出来。"""
        from vigil.reports import _salvage_from_reasoning
        # JSON 形态
        s = _salvage_from_reasoning(
            '先想想…{"foreshadows":[{"name":"信","content":"x"}]}…就这样')
        self.assertIn('"foreshadows"', s)
        # 普通文本取最长段
        s2 = _salvage_from_reasoning('短。\n\n这是一段比较长的正文答案内容。')
        self.assertIn('比较长的正文', s2)
        self.assertEqual(_salvage_from_reasoning(''), '')

    def test_checklist_skips_other_chapter_pays(self):
        """本章清单只列本章该做的：beat 写「第10章」的不算第5章的任务。"""
        from vigil import novels as nm
        card = {
            "conflict": "冲突", "turn": "大",
            "foreshadow_ops": {
                "plant": [{"name": "A", "beat": "埋一个铃铛"},
                          "A",   # 重复
                          {"name": "B", "beat": "第10章才出现的灯"}],
                "pay": [{"name": "C", "beat": "本章拆信"},
                        {"name": "D", "beat": "第九章，主角在遗迹中揭示"}],
            }}
        txt = nm.format_card_checklist({"title": "第五章"}, card, None, ch_no=5)
        self.assertIn("「A」", txt)          # 本章 plant
        self.assertNotIn("「B」", txt)       # 第10章的，不进本章清单
        self.assertIn("「C」", txt)          # 本章 pay
        self.assertNotIn("「D」", txt)       # 第九章的，不进
        # 匹配度同口径：本章 2 项伏笔 + 冲突 + 大转折 = 4，漏 1 个 → 75
        self.assertEqual(nm.card_match_score(card, [], 5), 100)
        self.assertEqual(nm.card_match_score(
            card, [{"type": "missed_pay", "detail": "x"}], 5), 75)

    def test_revert_handles_dict_plant_items(self):
        """plant 为 {name, beat} 对象时回滚不能崩（曾 TypeError: unhashable dict）。"""
        from vigil import novels as nm
        # 先在细纲里放对象形态的 plant，再存档补记（认领规划中的伏笔），最后回滚
        self.storage.update_chapter(self.cid, body="正文",
            card={"characters": ["林晚舟"],
                  "foreshadow_ops": {"plant": [{"name": "旧坑", "beat": "埋铃铛"}],
                                     "pay": []}})
        self.storage.add_bible(self.uid, "foreshadow", "新坑", "x",
                               {"status": "planned", "fb": "FB02", "strength": 5})
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "s",
            "foreshadow_planted": [{"name": "新坑", "content": "x", "strength": 5}]})
        card = self.storage.get_chapter(self.cid)["card"] or {}
        self.assertIn("新坑", nm._fb_names(
            (card.get("foreshadow_ops") or {}).get("plant")))
        out = nm.revert_archive(self.storage, self.uid, self.cid)
        self.assertTrue(out["reverted"])
        card = self.storage.get_chapter(self.cid)["card"] or {}
        names = nm._fb_names((card.get("foreshadow_ops") or {}).get("plant"))
        self.assertIn("旧坑", names)      # 未被本章存档的保留
        self.assertNotIn("新坑", names)   # 本章补记的已回滚


    def test_weak_foreshadow_not_forced_to_pay(self):
        """伏笔分级：强度<5 的点缀钩子不排期、不报悬空；≥5 照旧必须回收。
        排期分级作用在正式伏笔（规划→认领）上；新钩子走候选池不分级排期。"""
        from vigil import novels as nm
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章", "outline": "续"})
        cid2 = d["chapter"]["id"]
        self.storage.update_chapter(self.cid, body="第一章正文。")
        # 规划中的正式伏笔被正文埋设 → 认领转 planted，按强度分级排期
        for nm_, s in (("巷口的鞋印", 3), ("母亲的信", 6)):
            self.storage.add_bible(
                self.uid, "foreshadow", nm_, "内容",
                {"status": "planned", "fb": "FB01", "strength": s,
                 "suggest_pos": "建议4-8章内回收"})
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "埋坑", "foreshadow_planted": [
                {"name": "巷口的鞋印", "content": "门口的细节", "strength": 3},
                {"name": "母亲的信", "content": "未拆封", "strength": 6}]})
        pay = nm._fb_names((self.storage.get_chapter(cid2)["card"]
                            .get("foreshadow_ops") or {}).get("pay", []))
        self.assertIn("母亲的信", pay)        # 强度 6：必须排进回收计划
        self.assertNotIn("巷口的鞋印", pay)   # 强度 3：点缀，不强制
        # 模型没打分的新钩子 → 候选池（默认点缀 4 分），不排期
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "再埋", "foreshadow_planted": [
                {"name": "生锈的钥匙", "content": "抽屉深处"}]})
        fo = {c["name"]: c
              for c in self.storage.list_bible(self.uid, "foreshadow")}
        self.assertEqual(fo["生锈的钥匙"]["extras"]["strength"], 4)
        self.assertEqual(fo["生锈的钥匙"]["extras"]["status"], "candidate")
        pay = nm._fb_names((self.storage.get_chapter(cid2)["card"]
                            .get("foreshadow_ops") or {}).get("pay", []))
        self.assertNotIn("生锈的钥匙", pay)
        # 候选与点缀都不报悬空；正式必收伏笔悬空要报
        # （先登记再查健康度，中间不跑存档——否则跑道兜底会自动补章排期）
        self.storage.update_chapter(cid2, body="第二章正文。")
        self.storage.add_bible(self.uid, "foreshadow", "断掉的怀表", "停在四点",
                               {"status": "planted", "fb": "FB77",
                                "strength": 9, "planted_ch": 1})
        self.storage.add_bible(self.uid, "foreshadow", "窗台的灰", "一点细节",
                               {"status": "planted", "fb": "FB78",
                                "strength": 2, "planted_ch": 1})
        self.storage.add_bible(self.uid, "foreshadow", "针线盒", "一点细节",
                               {"status": "candidate", "fb": "FB79",
                                "strength": 2, "candidate_ch": 1})
        _, hd = self.call("GET", f"/api/novels/{self.uid}/health")
        orphans = [r["text"] for r in hd["risks"] if r["kind"] == "orphan_fb"]
        self.assertTrue(any("断掉的怀表" in t for t in orphans))
        self.assertFalse(any("窗台的灰" in t for t in orphans))
        self.assertFalse(any("巷口的鞋印" in t for t in orphans))
        self.assertFalse(any("针线盒" in t for t in orphans), "候选不报悬空")

    def test_archive_dedupes_repeated_plant_and_world(self):
        """存档重复报埋设/重复世界设定：不长重复卡、不重复追加内容。"""
        from vigil import novels as nm
        plant = {"summary": "s", "foreshadow_planted": [
            {"name": "母亲的信", "content": "未拆封", "strength": 7}]}
        nm.apply_archive(self.storage, self.uid, self.cid, plant)
        nm.apply_archive(self.storage, self.uid, self.cid, dict(plant))
        # 同一次调用里模型输出重名也不能长第二张卡
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "s3", "foreshadow_planted": [
                {"name": "母亲的信", "content": "未拆封"},
                {"name": "母亲的信", "content": "未拆封"}]})
        fos = [c for c in self.storage.list_bible(self.uid, "foreshadow")
               if c["name"] == "母亲的信"]
        self.assertEqual(len(fos), 1, "重复登记不应长出重复伏笔卡")

        def world():
            return [c for c in self.storage.list_bible(self.uid, "world")
                    if c["name"] == "老城"][0]
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "w", "world_updates": [
                {"name": "老城", "content": "每逢大潮封航三日"}]})
        first = world()["content"]
        self.assertIn("封航", first)
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "w2", "world_updates": [
                {"name": "老城", "content": "每逢大潮封航三日"}]})
        self.assertEqual(world()["content"], first, "重复内容不应再追加")
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "w3", "world_updates": [
                {"name": "老城", "content": "灯塔守夜人世袭"}]})
        second = world()["content"]
        self.assertIn("世袭", second)
        self.assertEqual(second.count("封航"), 1)

    def test_review_focus_and_ledger_tiers(self):
        """审查聚焦通顺/逻辑/剧情 + 只对排期坑从严；账本条目带必收/点缀分级。"""
        from vigil import novels as nm
        ins = nm._ACTIONS["review"]["instruction"]
        self.assertIn("原文通顺", ins)
        self.assertIn("点缀性", ins)
        self.assertIn("missed_pay", ins)          # 既有契约不破
        arc = nm._ACTIONS["archive"]["instruction"]
        self.assertIn("登记标准", arc)
        self.assertIn("foreshadow_reinforced", arc)
        # 正式伏笔（已埋设）按必收/点缀分级展示；候选单独标注不占必收
        for nm_, s in (("母亲的信", 7), ("窗台的灰", 3)):
            self.storage.add_bible(self.uid, "foreshadow", nm_, "内容",
                                   {"status": "planted", "fb": "FB01",
                                    "strength": s, "planted_ch": 1})
        self.storage.add_bible(self.uid, "foreshadow", "随口的玩笑", "一句对话",
                               {"status": "candidate", "fb": "FB03",
                                "strength": 6, "candidate_ch": 1})
        _, user, _ = nm.build_messages(self.storage, self.uid, self.cid, "review")
        self.assertIn("强度7/10·必收", user)
        self.assertIn("强度3/10·点缀", user)
        self.assertIn("候选（后文再出现才算真伏笔", user)


    def test_gen_double_anchor_and_verify_context(self):
        """A+B：细纲双锚点进正文 prompt；verify_chapter 带正文+对照基准；温度收紧。"""
        from vigil import novels as nm
        self.storage.update_chapter(self.cid, body="　　正文测试段落。")
        self.storage.update_chapter(self.cid, card={
            "characters": ["林晚舟"], "conflict": "奔丧与疑云",
            "target_words": 3000,
            "foreshadow_ops": {"plant": [{"name": "母亲的信",
                                          "beat": "抽屉里的信"}],
                               "pay": []}})
        _, user, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                       "gen_chapter")
        self.assertGreaterEqual(user.count("本章细纲"), 2)   # 双锚点
        self.assertIn("最终对照", user)
        self.assertEqual(nm._ACTIONS["gen_chapter"]["temperature"], 0.65)
        _, uv, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                     "verify_chapter")
        self.assertIn("正文测试段落", uv)
        self.assertIn("对照基准", uv)
        self.assertIn("必须埋设", uv)
        ins = nm._ACTIONS["verify_chapter"]["instruction"]
        self.assertIn("misses", ins)
        # 批量测试按任务串分发假响应：verify 指令不许混入这两个词
        self.assertNotIn("存档", ins)
        self.assertNotIn("issues", ins)
        self.assertIs(nm.llm_cfg({"api_key": "k"}, "verify_chapter")
                      .get("thinking"), None)

    def test_card_gaps_gate(self):
        """C：章节卡结构性缺项；outline 回落章节自身的章纲字段。"""
        from vigil import novels as nm
        self.assertEqual(nm.card_gaps({}, outline="回城"), ["冲突", "人物"])
        self.assertEqual(nm.card_gaps(None), ["章纲", "冲突", "人物"])
        self.assertEqual(nm.card_gaps(
            {"outline": "回城", "conflict": "奔丧",
             "characters": ["林晚舟"]}), [])

    def test_batch_rewrites_when_verify_fails(self):
        """B：批量自检不达标 → 带缺口重写，交付的是修正后的版本。"""
        verify = {"n": 0}

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            tail = messages[1]["content"]
            if "misses" in tail:
                verify["n"] += 1
                if verify["n"] == 1:
                    # 用**拦放行**的类型（timeline），才会触发定向重写；
                    # 小缺口（语病/套话/伏笔小缺）现在直接放行（宽松口径）
                    return ('{"ok":false,"misses":['
                            '{"item":"时间断裂",'
                            '"type":"timeline",'
                            '"detail":"正文时间与前文接不上",'
                            '"evidence":"林晚舟拉开了抽屉"}]}', None)
                return ('{"ok":true,"misses":[]}', None)
            if "存档" in tail:
                return ('{"summary":"摘要","timeline":"第1天",'
                        '"character_updates":[],"new_characters":[],'
                        '"foreshadow_planted":[],"foreshadow_paid":[],'
                        '"world_updates":[]}', None)
            if "issues" in tail.split("【任务】")[-1]:
                return ('{"issues":[]}', None)
            return ('{"title":"第一章","outline":"回城","characters":["林晚舟"],'
                    '"scene":"屿城","conflict":"奔丧",'
                    '"foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"第1天"}', None)

        bodies = []
        gen_msgs = []

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            bodies.append(True)
            gen_msgs.append(messages[1]["content"])
            text = f"第{len(bodies)}版正文。林晚舟回到屿城。"
            if on_delta:
                on_delta(text, "")
            return (text, "", None)

        # 本用例要两轮评审（不达标→修正→达标）：覆盖 fixture 的 loop_rounds=1
        self.storage.set_setting("ai", {"novel": {
            "tools_enabled": False, "auto_polish": False, "loop_rounds": 2}})
        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            self.call("POST", f"/api/novels/{self.uid}/generate-batch",
                      {"from": 1, "to": 1})
            st = {}
            for _ in range(200):
                _, st = self.call("GET", f"/api/novels/{self.uid}/batch-status")
                if st["done"]:
                    break
                time.sleep(0.05)
        self.assertTrue(st["done"])
        self.assertIsNone(st.get("error"), f"批量报错：{st.get('error')}")
        self.assertEqual(verify["n"], 2, "应先判不达标、修正后再判达标")
        self.assertEqual(len(bodies), 2, "应发生一次带缺口重写")
        self.assertIn("第2版", self.storage.get_chapter(self.cid)["body"])
        # 修稿轮是定向修正：prompt 带上一版正文 + 评审意见（含证据），不是盲重写
        self.assertIn("上一版正文", gen_msgs[1])
        self.assertIn("评审意见", gen_msgs[1])
        self.assertIn("证据：", gen_msgs[1])
        self.assertTrue(any(m["label"] == "评审"
                            for m in st["messages"]),
                        [m["label"] for m in st["messages"]])

    def test_delete_returns_ok_and_is_idempotent_404(self):
        """删除应返回 200（墓碑成功）；对已删的书再删才 404。
        曾经的 bug：delete_novel 墓碑后调 get_novel（带 deleted_at IS NULL）
        取回 None，handler 抛 404——书明明删了却报错。"""
        _, d = self.call("GET", "/api/novels")
        self.assertEqual(len(d["items"]), 1)
        status, d = self.call("DELETE", f"/api/novels/{self.uid}")
        self.assertEqual(status, 200)
        self.assertTrue(d["ok"])
        _, d = self.call("GET", "/api/novels")
        self.assertEqual(d["items"], [], "删除后书架应为空")
        # 再删一次才是真正的 404（幂等语义）
        with self.assertRaises(ApiError):
            self.call("DELETE", f"/api/novels/{self.uid}")

    # ---------- 智能体改造：修稿 / 评审上下文 / key_facts / beats / 设置契约 ----------

    def test_revise_attaches_prev_body(self):
        """修稿轮（revise=True）必须带上一版正文与评审意见，首写不带。"""
        from vigil import novels as nm
        self.storage.update_chapter(self.cid, body="旧版正文内容。" * 20)
        _, user, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                       "gen_chapter", prompt="缺口A",
                                       revise=True)
        self.assertIn("上一版正文", user)
        self.assertIn("旧版正文内容", user)
        self.assertIn("评审意见", user)
        self.assertNotIn("作者附加要求", user)
        _, user2, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                        "gen_chapter")
        self.assertNotIn("上一版正文", user2)   # 首写不污染

    def test_verify_context_has_consistency_material(self):
        """评审上下文必须含名册/硬规则（一致性四查的对照材料）+ 证据硬约束。"""
        from vigil import novels as nm
        _, uv, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                     "verify_chapter")
        self.assertIn("人物名册", uv)
        self.assertIn("世界观硬规则", uv)
        self.assertIn("林晚舟", uv)
        self.assertIn("死者不可复活", uv)
        ins = nm._ACTIONS["verify_chapter"]["instruction"]
        self.assertIn("evidence", ins)
        self.assertIn("新人物", ins)      # 名册外豁免（防死循环）

    def test_key_facts_flow_to_prev_context(self):
        """archive key_facts → facts 列 → 下一章前情「必记」；revert 清空。"""
        from vigil import novels as nm
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "第一章摘要", "timeline": "第1天",
            "key_facts": ["林晚舟已回到屿城", "母亲遗物失踪"]})
        ch = self.storage.get_chapter(self.cid)
        self.assertEqual(len(ch["facts"]), 2)
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章"})
        cid2 = d["chapter"]["id"]
        _, user, _ = nm.build_messages(self.storage, self.uid, cid2,
                                       "gen_chapter")
        self.assertIn("必记", user)
        self.assertIn("母亲遗物失踪", user)
        nm.revert_archive(self.storage, self.uid, self.cid)
        self.assertEqual(self.storage.get_chapter(self.cid)["facts"], [])

    def test_beats_render_in_checklist(self):
        """章节卡 beats → 逐拍施工表；老卡无 beats 不渲染不报错。"""
        from vigil import novels as nm
        self.storage.update_chapter(self.cid, card={
            "characters": ["林晚舟"], "conflict": "奔丧", "target_words": 3000,
            "beats": [{"desc": "林晚舟下车踏上老街", "words": 600},
                      {"desc": "撞见灵堂异常", "words": 2400}],
            "foreshadow_ops": {"plant": [], "pay": []}})
        ch = self.storage.get_chapter(self.cid)
        text = nm.format_card_checklist(ch, ch["card"], {}, 1)
        self.assertIn("逐拍施工表", text)
        self.assertIn("林晚舟下车踏上老街", text)
        self.assertIn("约 600 字", text)
        self.storage.update_chapter(self.cid, card={
            "conflict": "c", "characters": ["林晚舟"]})
        ch = self.storage.get_chapter(self.cid)
        self.assertNotIn("逐拍施工表", nm.format_card_checklist(ch, ch["card"], {}, 1))

    def test_settings_contract_novel_agent_fields(self):
        """ai.novel 智能体字段：默认形状 + 保存钳制（设置契约）。"""
        from vigil.settings_contract import ai_scene_settings, ai_view
        v = ai_view({})["novel"]
        self.assertEqual(v["loop_rounds"], 3)
        self.assertTrue(v["tools_enabled"])
        self.assertTrue(v["auto_polish"])
        self.assertEqual(v["model"], "")
        self.call("POST", "/api/settings", {"ai": {"novel": {
            "loop_rounds": 99, "model": "m1", "review_model": "r1",
            "auto_polish": False, "tools_enabled": False,
            "review_extra": "从严"}}})
        got = ai_scene_settings(self.storage, "novel")
        self.assertEqual(got["loop_rounds"], 10)
        self.assertEqual(got["model"], "m1")
        self.assertEqual(got["review_model"], "r1")
        self.assertFalse(got["auto_polish"])
        self.assertFalse(got["tools_enabled"])
        self.assertEqual(got["review_extra"], "从严")

    def test_review_model_resolution(self):
        """评审动作用 review_model（异源），写手动作用 model。"""
        self.call("POST", "/api/settings", {"ai": {"novel": {
            "model": "writer-y", "review_model": "critic-x"}}})
        cfg, _ = self.api._novel_llm("verify_chapter")
        self.assertEqual(cfg["model"], "critic-x")
        cfg2, _ = self.api._novel_llm("gen_chapter")
        self.assertEqual(cfg2["model"], "writer-y")

    def test_novel_fts_sync_and_search(self):
        """章节 FTS 触发器同步 + full_text_search 路径。"""
        self.storage.update_chapter(self.cid, body="林晚舟在屿城的老宅翻找信封")
        hits = self.storage.search_novel_text(self.uid, "信封")
        self.assertTrue(hits, "FTS 应命中新建正文")
        self.assertEqual(hits[0]["chapter_id"], self.cid)
        self.assertEqual(self.storage.search_novel_text(self.uid, "量子纠缠"), [])

    def test_scan_ai_cliches(self):
        """确定性黑名单：命中带 evidence 原句。"""
        from vigil import novels as nm
        hits = nm.scan_ai_cliches("然而，他没有回头。\n总而言之，故事开始了。")
        self.assertEqual(len(hits), 2)
        self.assertEqual(hits[0]["type"], "ai_cliche")
        self.assertIn("然而", hits[0]["evidence"])
        self.assertEqual(nm.scan_ai_cliches("他没有回头。"), [])

    def test_ai_action_tool_loop_job(self):
        """单次 AI 动作的工具循环 job 路径：tools 下发、结果落 job。"""
        self.call("POST", "/api/settings", {"ai": {"novel": {
            "tools_enabled": True, "auto_polish": False}}})
        seen = {"tools": False}

        def fake_turn(messages, cfg, *, tools, temperature=None,
                      max_tokens=None, on_content=None, on_reasoning=None, **kw):
            seen["tools"] = bool(tools)
            if on_reasoning:
                on_reasoning("先看细纲再动笔")   # 思考应实时流出
            return {"role": "assistant", "content": "工具循环正文",
                    "reasoning": "先看细纲再动笔", "tool_calls": []}, None

        with mock.patch("vigil.reports.llm_tool_turn", side_effect=fake_turn):
            _, d = self.call("POST", "/api/novels/ai", {
                "action": "gen_chapter", "novel_uid": self.uid,
                "chapter_id": self.cid})
            self.assertTrue(d["tools_enabled"])
            # fixture 里已把 loop_rounds 设为 1，保存合并后响应应透传它
            self.assertEqual(d["loop_rounds"], 1)
            r = {}
            for _ in range(150):
                _, r = self.call("GET", "/api/ai/chat/result", None,
                                 {"job_id": [d["job_id"]]})
                if r.get("done"):
                    break
                time.sleep(0.02)
        self.assertTrue(r.get("done"))
        self.assertTrue(seen["tools"], "应携带 tools schema 调用")
        self.assertEqual(r.get("text"), "工具循环正文")
        self.assertIsNone(r.get("error"))
        # 思考按轮结构化（多轮不是一个大坨）；完成后活动状态要清掉
        self.assertEqual(r.get("thinking"),
                         [{"turn": 1, "text": "先看细纲再动笔"}])
        self.assertIsNone(r.get("activity"))


    # ---------- 修复回归：continue 拼接 / 悬空排期 / 轻量契约 / 服务端算分 ----------

    def test_continue_chapter_appends_not_overwrites(self):
        """续写 = 现稿 + 新增拼接：整章覆盖会吞掉旧正文（真实会话踩过）。"""
        from vigil import novels as nm
        from vigil.novels import flow as novels_flow
        self.storage.update_chapter(self.cid, body="旧正文开头。" * 5)
        # 续写上下文必须带本章现稿，否则模型只能凭细纲瞎接
        _, user, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                       "continue")
        self.assertIn("本章现稿", user)
        self.assertIn("旧正文开头", user)

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            tail = messages[1]["content"]
            if "issues" in tail.split("【任务】")[-1]:
                return ('{"issues":[]}', None)
            return ("这是新增的续写段落。", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "continue_chapter",
                {"chapter_id": self.cid}, {"api_key": "k"})
        self.assertTrue(r["ok"], r)
        body = self.storage.get_chapter(self.cid)["body"]
        self.assertIn("旧正文开头", body, "旧正文不能被续写覆盖")
        self.assertIn("新增的续写段落", body)

    def test_scrub_dangling_pays_after_revert(self):
        """回滚删掉伏笔卡后，后续章节细纲里的悬空回收排期要一起清掉。"""
        from vigil import novels as nm
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章", "outline": "续"})
        cid2 = d["chapter"]["id"]
        self.storage.update_chapter(self.cid, body="第一章正文。")
        # 新钩子 → 候选；后文再提起升格为正式伏笔 → 才排进空章回收计划
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "埋坑", "foreshadow_planted": [
                {"name": "母亲的信", "content": "未拆封", "strength": 7}]})
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "信又被提起", "foreshadow_reinforced": [
                {"name": "母亲的信"}]})
        pay = nm._fb_names((self.storage.get_chapter(cid2)["card"]
                            .get("foreshadow_ops") or {}).get("pay", []))
        self.assertIn("母亲的信", pay, "升格后的坑应排进空章回收计划")
        out = nm.revert_archive(self.storage, self.uid, self.cid)
        self.assertTrue(out["reverted"])
        self.assertFalse(any(c["name"] == "母亲的信"
                             for c in self.storage.list_bible(self.uid, "foreshadow")))
        pay2 = nm._fb_names((self.storage.get_chapter(cid2)["card"]
                             .get("foreshadow_ops") or {}).get("pay", []))
        self.assertNotIn("母亲的信", pay2, "悬空回收排期应随回滚清掉")
        self.assertGreaterEqual(out.get("dangling_pays") or 0, 1)

    def test_delete_foreshadow_card_scrubs_schedule(self):
        """HTTP 删伏笔卡同样清悬空排期（不能只剩回滚一条路）。"""
        from vigil import novels as nm
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章", "outline": "续"})
        cid2 = d["chapter"]["id"]
        self.storage.update_chapter(self.cid, body="第一章正文。")
        self.storage.add_bible(
            self.uid, "foreshadow", "钥匙", "x",
            {"status": "planned", "fb": "FB01", "strength": 6,
             "suggest_pos": "建议4-8章内回收"})
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "埋坑", "foreshadow_planted": [
                {"name": "钥匙", "content": "x", "strength": 6}]})
        card = next(c for c in self.storage.list_bible(self.uid, "foreshadow")
                    if c["name"] == "钥匙")
        self.call("DELETE", f"/api/novels/bible/{card['id']}")
        pay = nm._fb_names((self.storage.get_chapter(cid2)["card"]
                            .get("foreshadow_ops") or {}).get("pay", []))
        self.assertNotIn("钥匙", pay)

    def test_update_refuses_to_blank_body(self):
        """空正文写入保护：这章还有正文时拒绝写空（丢稿事故的最后防线）。"""
        self.storage.update_chapter(self.cid, body="还有正文的章节")
        with self.assertRaises(ApiError) as cm:
            self.call("PUT", f"/api/novels/chapters/{self.cid}", {"body": ""})
        self.assertEqual(cm.exception.status, 409)
        self.assertIn("清空", str(cm.exception))
        self.assertIn("还有正文的章节", self.storage.get_chapter(self.cid)["body"])
        # 空章节写空不拦（本来就是空的）
        _, d2 = self.call("POST", f"/api/novels/{self.uid}/chapters", {"title": "空章"})
        _, d3 = self.call("PUT", f"/api/novels/chapters/{d2['chapter']['id']}",
                          {"body": ""})
        self.assertEqual(d3["chapter"]["body"], "")

    def test_novel_get_light_contract(self):
        """?chapter= 轻量契约：只带指定章正文；不带参数保持老契约全量。"""
        _, d2 = self.call("POST", f"/api/novels/{self.uid}/chapters",
                          {"title": "第二章"})
        cid2 = d2["chapter"]["id"]
        self.storage.update_chapter(self.cid, body="第一章正文内容")
        self.storage.update_chapter(cid2, body="第二章正文内容")
        _, d = self.call("GET", f"/api/novels/{self.uid}", None,
                         {"chapter": [str(self.cid)]})
        rows = {c["id"]: c for c in d["chapters"]}
        self.assertIn("第一章正文内容", rows[self.cid]["body"])
        # 非指定章不带回正文——必须是 None（这行没带）而不是 ""（正文是空的）：
        # 前端把「没带」当「空正文」会清空编辑器，下一次保存就把整章写没了。
        self.assertIsNone(rows[cid2]["body"], "非指定章 body=None 表示没带")
        self.assertEqual(rows[cid2]["word_count"], 7)   # 轻量行仍有字数
        # 老契约：不带 chapter 参数仍全量
        _, d_all = self.call("GET", f"/api/novels/{self.uid}")
        rows_all = {c["id"]: c for c in d_all["chapters"]}
        self.assertIn("第二章正文内容", rows_all[cid2]["body"])
        # 指定章即使正文真是空的，也得回 ""（能区分「空」与「没带」）
        self.storage.update_chapter(cid2, body="")
        _, d3 = self.call("GET", f"/api/novels/{self.uid}", None,
                          {"chapter": [str(cid2)]})
        rows3 = {c["id"]: c for c in d3["chapters"]}
        self.assertEqual(rows3[cid2]["body"], "")
        self.assertIsNone(rows3[self.cid]["body"])

    def test_issues_put_computes_match_score(self):
        """审查结论落库时服务端算细纲匹配度（前端只读，不再自己算）。"""
        self.storage.update_chapter(self.cid, body="正文正文正文", card={
            "conflict": "冲突", "turn": "大",
            "foreshadow_ops": {"plant": [{"name": "A", "beat": "埋铃铛"}],
                               "pay": []}})
        _, d = self.call("PUT", f"/api/novels/chapters/{self.cid}",
                         {"issues": [{"type": "missed_plant", "detail": "漏埋",
                                      "quote": "x"}]})
        score = d["chapter"]["card"].get("match_score")
        self.assertIsInstance(score, int, "匹配度应随结论落库")
        self.assertLess(score, 100)

    def test_put_merges_cliche_scan(self):
        """正文带 AI 腔套话 → 落库结论自动并入 ai_cliche，并扣分（两条链都过这里）。"""
        from vigil import novels as nm
        self.storage.update_chapter(self.cid, body="然而，天亮了。", card={
            "conflict": "冲突"})
        _, d = self.call("PUT", f"/api/novels/chapters/{self.cid}",
                         {"issues": [{"type": "timeline", "detail": "时间断",
                                      "quote": "x"}]})
        its = d["chapter"]["issues"]
        self.assertTrue(any(i.get("type") == "ai_cliche" for i in its),
                        f"套话应被确定性并入：{its}")
        self.assertEqual(d["chapter"]["card"]["match_score"], 95,
                         "conflict 1 项全过 100，套话 −5")
        # 再存一次不重复并入
        _, d2 = self.call("PUT", f"/api/novels/chapters/{self.cid}",
                          {"issues": its})
        self.assertEqual(
            len([i for i in d2["chapter"]["issues"] if i.get("type") == "ai_cliche"]),
            1)

    def test_blocking_issues_gate(self):
        """拦放行的只有四类硬伤；语病/套话/伏笔小缺口都放行。"""
        from vigil import novels as nm
        self.assertEqual(nm.blocking_issues([
            {"type": "text"}, {"type": "ai_cliche"}, {"type": "missed_plant"},
        ]), [])
        kinds = [i["type"] for i in nm.blocking_issues([
            {"type": "timeline"}, {"type": "text"},
            {"type": "unknown_character"}, {"type": "rule"},
            {"type": "card_mismatch"}])]
        self.assertEqual(kinds, ["timeline", "unknown_character", "rule",
                                 "card_mismatch"])

    def test_blocking_types_contract_with_frontend(self):
        """前端 BLOCKING_TYPES 必须与后端 _BLOCKING_ISSUE_TYPES 同口径。"""
        import os
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "vigil", "novels", "__init__.py"), encoding="utf-8") as f:
            back = re.search(r"_BLOCKING_ISSUE_TYPES = \(([^)]*)\)", f.read())
        with open(os.path.join(root, "frontend", "src", "pages",
                               "NovelWorkspace.jsx"), encoding="utf-8") as f:
            front = re.search(r"const BLOCKING_TYPES = \[([^\]]*)\]", f.read())
        self.assertIsNotNone(back, "后端 _BLOCKING_ISSUE_TYPES 没找到")
        self.assertIsNotNone(front, "前端 BLOCKING_TYPES 没找到")
        pick = lambda s: tuple(sorted(re.findall(r"[\"']([a-z_]+)[\"']", s)))  # noqa: E731
        self.assertEqual(pick(back.group(1)), pick(front.group(1)),
                         "前后端拦放行类型漂移了")


    def test_ingest_bible_json_plotlines_and_timelines(self):
        """设定集五类补齐：生成管线也要产出剧情线/时间线（历史上只有三类）。"""
        from vigil import novels as nm
        data = {"characters": [{"name": "新主角", "desc": "x"}],
                "worlds": [{"name": "新世界", "content": "y"}],
                "plotlines": [{"name": "主线·复仇", "content": "目标与节拍"}],
                "timelines": [{"name": "故事时间", "content": "从第1天起",
                               "anchors": [{"name": "三年之约",
                                            "deadline": "第30天前",
                                            "by_chapter": 5}]}]}
        counts = nm.ingest_bible_json(self.storage, self.uid, data)
        self.assertEqual(counts["plotline"], 1)
        self.assertEqual(counts["timeline"], 1)
        anchors = nm.timeline_anchors(self.storage, self.uid)
        self.assertEqual(len(anchors), 1, "死线锚点应随时间基准入账")
        self.assertEqual(anchors[0]["name"], "三年之约")
        self.assertEqual(anchors[0]["by_chapter"], 5)
        cats = {c["category"] for c in self.storage.list_bible(self.uid)}
        self.assertIn("plotline", cats)
        self.assertIn("timeline", cats)
        # 重跑不重复（同名跳过，防膨胀）
        counts2 = nm.ingest_bible_json(self.storage, self.uid, data)
        self.assertEqual(counts2["plotline"], 0)
        self.assertEqual(counts2["timeline"], 0)

    def test_chapter_checklist_shows_position_and_total(self):
        """细纲清单带「全书第 X 章 / 共 N 章」+ 结局纪律——不强行结尾的前提。"""
        from vigil import novels as nm
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章"})
        self.storage.update_chapter(self.cid, card={
            "characters": ["林晚舟"], "conflict": "冲突"})
        _, user, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                       "gen_chapter")
        self.assertIn("全书第 1 章 / 共 2 章", user)
        self.assertIn("结局纪律", user)

    def test_volume_plan_context_has_book_structure(self):
        """按卷细化细纲要看到全书分卷结构（本卷位置与结局归属）。"""
        from vigil import novels as nm
        self.call("PUT", f"/api/novels/{self.uid}", {"volumes": [
            {"idx": 1, "title": "第一卷", "summary": "开局"},
            {"idx": 2, "title": "第二卷", "summary": "结局卷"}]})
        _, user, _ = nm.build_messages(self.storage, self.uid, None,
                                       "volume_plan", prompt="2")
        self.assertIn("全书分卷结构", user)
        self.assertIn("本次细化的就是这卷", user)
        self.assertIn("结局纪律", user)


    def test_archive_writes_plotline_progress_and_resolves_anchors(self):
        """存档演进型写回：剧情线进度 + 死线兑现，且随回滚还原。"""
        from vigil import novels as nm
        self.call("POST", f"/api/novels/{self.uid}/bible", {
            "category": "plotline", "name": "主线·复仇",
            "content": "追查母亲死因", "extras": {"progress": "第一阶段：归乡"}})
        self.call("POST", f"/api/novels/{self.uid}/bible", {
            "category": "timeline", "name": "故事时间",
            "content": "从第1天起，全书三个月",
            "extras": {"anchors": [{"name": "三年之约", "deadline": "第30天前",
                                    "by_chapter": 5}]}})
        nm.apply_archive(self.storage, self.uid, self.cid, {
            "summary": "推进", "timeline": "第1天",
            "plotline_updates": [{"name": "主线·复仇",
                                  "progress": "第二阶段：发现疑点"}],
            "anchors_resolved": ["三年之约"]})
        pl = next(c for c in self.storage.list_bible(self.uid, "plotline"))
        self.assertEqual((pl.get("extras") or {}).get("progress"),
                         "第二阶段：发现疑点")
        a = nm.timeline_anchors(self.storage, self.uid)[0]
        self.assertTrue(a["done"], "存档应能标记死线兑现")
        # 回滚：进度与死线状态一并还原
        out = nm.revert_archive(self.storage, self.uid, self.cid)
        self.assertTrue(out["reverted"])
        pl2 = next(c for c in self.storage.list_bible(self.uid, "plotline"))
        self.assertEqual((pl2.get("extras") or {}).get("progress"), "第一阶段：归乡")
        self.assertFalse(nm.timeline_anchors(self.storage, self.uid)[0]["done"])

    def test_context_has_dashboard_and_deadlines(self):
        """写正文/评审的上下文都要带剧情线仪表盘与时间死线。"""
        from vigil import novels as nm
        self.call("POST", f"/api/novels/{self.uid}/bible", {
            "category": "plotline", "name": "感情线",
            "content": "与阿禾的关系", "extras": {"progress": "初识"}})
        self.call("POST", f"/api/novels/{self.uid}/bible", {
            "category": "timeline", "name": "故事时间",
            "content": "从第1天起",
            "extras": {"anchors": [{"name": "三年之约", "deadline": "第30天前",
                                    "by_chapter": 5}]}})
        _, user, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                       "gen_chapter")
        self.assertIn("剧情线仪表盘", user)
        self.assertIn("进度：初识", user)
        self.assertIn("时间死线", user)
        self.assertIn("三年之约", user)
        _, user2, _ = nm.build_messages(self.storage, self.uid, self.cid,
                                        "review")
        self.assertIn("时间死线", user2)
        self.assertIn("剧情线仪表盘", user2)

    def test_health_reports_deadline_risk(self):
        """死线逼近/到期未兑现进健康度风险清单。"""
        self.storage.update_chapter(self.cid, body="正文")
        self.call("POST", f"/api/novels/{self.uid}/bible", {
            "category": "timeline", "name": "故事时间",
            "content": "从第1天起",
            "extras": {"anchors": [{"name": "三年之约", "deadline": "第30天前",
                                    "by_chapter": 1}]}})
        _, d = self.call("GET", f"/api/novels/{self.uid}/health")
        self.assertTrue(any("时间死线" in r.get("text", "")
                            for r in d["risks"]), d["risks"])


    def test_ensure_outline_runway_blocks_deadlock_only(self):
        """细纲跑道：无章可写且坑没收完 → 自动补待写位；有空章/坑清了不补。"""
        from vigil import novels as nm
        # 还有可写章 → 不补
        self.assertEqual(nm.ensure_outline_runway(self.storage, self.uid), [])
        self.storage.update_chapter(self.cid, body="正文")
        # 无章可写但没有必收伏笔 → 不补（剧情自然收束，不许无限膨胀）
        self.assertEqual(nm.ensure_outline_runway(self.storage, self.uid), [])
        # 必收伏笔没归宿又无章可写 → 补 2 章待写位
        self.storage.add_bible(self.uid, "foreshadow", "残印", "x",
                               {"status": "planted", "fb": "FB01",
                                "strength": 8, "planted_ch": 1})
        made = nm.ensure_outline_runway(self.storage, self.uid)
        self.assertEqual(len(made), 2)
        rows = self.storage.list_chapters(self.uid)
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(not (r.get("word_count") or 0) for r in rows[1:]))
        # 已有待写章 → 不重复补（不会无限膨胀）
        self.assertEqual(nm.ensure_outline_runway(self.storage, self.uid), [])

    def test_replan_inserts_and_guards_deletes(self):
        """结构复盘：插章直接落；删章只动未写章且需 confirm；有正文的绝不删。"""
        from vigil import novels as nm
        from vigil.novels import flow as novels_flow
        self.assertIn("replan", novels_flow.generation_kinds())
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "拖沓章", "outline": "与下章重复"})
        slow_id = d["chapter"]["id"]
        self.storage.update_chapter(self.cid, body="有正文的章不许删")
        data = {"verdict": "expand", "reason": "剧情装不下",
                "inserts": [{"title": "加一章", "outline": "腾地方",
                             "volume_idx": 1,
                             "card": {"conflict": "c",
                                      "characters": ["林晚舟"]}}],
                "deletes": [{"chapter_id": slow_id, "reason": "与下章合并"},
                            {"chapter_id": self.cid, "reason": "误列"}],
                "volume_updates": [{"idx": 1, "summary": "修订后的卷纲"}]}
        r = novels_flow._apply_replan(self.storage, self.uid, data, confirm=False)
        self.assertTrue(r["ok"], r)
        rows = self.storage.list_chapters(self.uid)
        self.assertTrue(any(c["title"] == "加一章" for c in rows), "插章直接落")
        self.assertTrue(any(c["id"] == slow_id for c in rows), "未确认不删")
        self.assertTrue(r["data"]["pending_confirm"], "待删清单要列给用户")
        self.assertTrue(any("已有正文" in s for s in r["data"]["skipped"]),
                        "有正文的章绝不进删除")
        # 带 confirm → 只删未写章
        r2 = novels_flow._apply_replan(self.storage, self.uid, data, confirm=True)
        self.assertTrue(r2["ok"], r2)
        ids = {c["id"] for c in self.storage.list_chapters(self.uid)}
        self.assertNotIn(slow_id, ids)
        self.assertIn(self.cid, ids)
        self.assertEqual(
            self.storage.get_novel(self.uid)["volumes"][0]["summary"],
            "修订后的卷纲")

    def test_replan_action_parses_llm_json(self):
        """replan 动作：LLM 复盘 JSON → 落地层（会话/工具同一条路）。"""
        from vigil.novels import flow as novels_flow

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            return ('{"verdict":"shrink","reason":"拖了","inserts":[],'
                    '"deletes":[{"chapter_id":99999,"reason":"不存在"}],'
                    '"volume_updates":[]}', None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "replan", {}, {"api_key": "k"})
        self.assertTrue(r["ok"], r)
        self.assertIn("结构复盘", r["summary"])
        self.assertIn("结论：shrink", r["summary"])


    def test_synopsis_prompt_contract(self):
        """总纲指令的作家要素契约：悬念问句/错误信念/赌注/关系弧/节奏/回响/基调。"""
        from vigil import novels as nm
        ins = nm._ACTIONS["synopsis_draft"]["instruction"]
        for kw in ("起草本书总纲", "悬念问句", "错误信念", "赌注",
                   "关系", "情绪曲线", "回响", "叙事基调",
                   "第 X-Y 章", "3000-5000 字"):
            self.assertIn(kw, ins, kw)
        # 简述只进【作者想法】一遍，不再重复注入【作者附加要求】
        _, user, _ = nm.build_messages(self.storage, self.uid, None,
                                       "synopsis_draft", prompt="一段简述")
        self.assertIn("作者想法", user)
        self.assertIn("一段简述", user)
        self.assertNotIn("作者附加要求", user)


    def test_synopsis_gate_revises_then_passes(self):
        """第一读者：挑刺 → 定向修订 → 复审通过；终稿是修订版。"""
        from vigil.novels import flow as novels_flow
        state = {"verify": 0, "draft": 0}

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            user = messages[1]["content"]
            if "待校验总纲" in user:
                state["verify"] += 1
                if state["verify"] == 1:
                    return ('{"ok":false,"misses":[{"item":"悬念问句",'
                            '"detail":"不够钩人，改成具体问句"}]}', None)
                return ('{"ok":true,"misses":[]}', None)
            if "起草本书总纲" in user or "定向修订" in user:
                state["draft"] += 1
                return ("V1 初稿" if state["draft"] == 1 else "V2 修订稿", None)
            return ("", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "gen_synopsis", {"prompt": "一段简述"},
                {"api_key": "k"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.storage.get_novel(self.uid)["synopsis"],
                         "V2 修订稿", "终稿应是过审的修订版")
        self.assertEqual(state["verify"], 2, "修订后要复审")
        self.assertIn("定向修订", r["summary"])
        self.assertIn("通过", r["summary"])

    def test_synopsis_gate_fails_open(self):
        """校验器解析不了 → 放行初稿（绝不把总纲卡死在门里）。"""
        from vigil.novels import flow as novels_flow

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            user = messages[1]["content"]
            if "待校验总纲" in user:
                return ("（不是 JSON 的评审废话）", None)
            return ("V1 初稿", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "gen_synopsis", {}, {"api_key": "k"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.storage.get_novel(self.uid)["synopsis"], "V1 初稿")
        self.assertIn("不可用", r["summary"])

    def test_gen_volumes_places_chapters(self):
        """gen_volumes：卷纲 + 细纲落位一次完成（会话/工具/生成全书共用一条路）。"""
        from vigil.novels import flow as novels_flow
        plan = ('{"volumes":[{"idx":1,"title":"卷一","summary":"上"},'
                '{"idx":2,"title":"卷二","summary":"中"}],'
                '"chapters":[{"volume_idx":1,"title":"加一章","outline":"a",'
                '"characters":["林晚舟"],"conflict":"c","suspense":7,'
                '"foreshadow_ops":{"plant":[],"pay":[]}},'
                '{"volume_idx":1,"title":"加一章","outline":"重复标题"},'
                '{"volume_idx":2,"title":"加二章","outline":"b"}]}')
        with mock.patch("vigil.reports.llm_call", return_value=(plan, None)):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "gen_volumes", {}, {"api_key": "k"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(len(self.storage.get_novel(self.uid)["volumes"]), 2)
        self.assertEqual(r["data"]["chapters"], ["加一章", "加二章"])
        chs = self.storage.list_chapters(self.uid)
        self.assertEqual(len(chs), 3, "同名章不重复落（setUp 自带一章）")
        placed = next(c for c in chs if c["title"] == "加一章")
        self.assertEqual(placed["card"].get("suspense"), 7)
        self.assertIn("细纲落位 2 章", r["summary"])
        # 重跑不重复落（标题去重）
        with mock.patch("vigil.reports.llm_call", return_value=(plan, None)):
            novels_flow.run_generation_action(
                self.storage, self.uid, "gen_volumes", {}, {"api_key": "k"})
        self.assertEqual(len(self.storage.list_chapters(self.uid)), 3)

    def test_json_actions_retry_on_parse_fail(self):
        """JSON 动作解析失败带「只输出 json」提示重试一次（不再一发定生死）。

        提示里用小写 json 是有意的：DeepSeek 的 JSON Output 要求 prompt 里
        出现 json 字样，重试时顺带把这条硬要求补上。"""
        from vigil.novels import flow as novels_flow
        state = {"n": 0}

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            state["n"] += 1
            if state["n"] == 1:
                # 第一次带 JSON 模式（response_format），重试时去掉
                self.assertTrue(kw.get("json_mode"))
                return ("这堆不是 JSON", None)
            self.assertFalse(kw.get("json_mode"), "重试不该再带 JSON 模式")
            self.assertIn("严格只输出一个 json 对象", messages[1]["content"])
            return ('{"volumes":[{"idx":1,"title":"卷一","summary":"上"}]}',
                    None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "gen_volumes", {}, {"api_key": "k"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(state["n"], 2, "解析失败应带提示重试一次")


    def test_run_engine_target_driven_with_checkpoint(self):
        """目标驱动续写：逐章闭环推进、checkpoint 落库、额度用满暂停、断点可续。"""
        from vigil.novels import run as novels_run
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章"})
        state = {"n": 0}

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            state["n"] += 1
            tail = messages[1]["content"]
            if "misses" in tail:
                return ('{"ok":true,"misses":[]}', None)
            if "存档" in tail:
                return ('{"summary":"摘要","timeline":"第1天",'
                        '"character_updates":[],"new_characters":[],'
                        '"foreshadow_planted":[],"foreshadow_paid":[],'
                        '"world_updates":[]}', None)
            if "issues" in tail.split("【任务】")[-1]:
                return ('{"issues":[]}', None)
            return ('{"title":"第一章","outline":"回城","characters":["林晚舟"],'
                    '"scene":"s","conflict":"c",'
                    '"foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"第1天"}', None)

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            body = "林晚舟回到屿城，推开老宅的门。" * 6
            if on_delta:
                on_delta(body, "")
            return (body, "", None)

        job = {"kind": "run", "running": True, "done": False, "stop": False,
               "issues": [], "messages": [], "live": None}
        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            run = novels_run.start(self.storage, self.uid, {"api_key": "k"},
                                   None, max_chapters=1, job=job)
            for _ in range(200):
                if not novels_run.is_running(self.uid):
                    break
                time.sleep(0.05)
        run = self.storage.get_run(run["id"])
        self.assertEqual(run["status"], "paused", run)
        self.assertIn("额度用满", run["stop_reason"])
        self.assertEqual((run.get("stats") or {}).get("chapters_done"), 1)
        self.assertTrue(self.storage.get_chapter(self.cid).get("word_count"))
        # 断点续跑：从 cursor 接着写下一章，写完自然收束
        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream", side_effect=fake_stream):
            novels_run.resume(self.storage, self.uid, {"api_key": "k"}, None,
                              max_chapters=5)
            for _ in range(200):
                if not novels_run.is_running(self.uid):
                    break
                time.sleep(0.05)
        rows = self.storage.list_chapters(self.uid)
        self.assertTrue(all((r.get("word_count") or 0) for r in rows),
                        [r.get("word_count") for r in rows])
        last = self.storage.latest_run(self.uid)
        self.assertEqual(last["status"], "done", last)

    def test_run_engine_stop_and_prefs_tools(self):
        """空书立刻收束（不烧 LLM）；停止旗/偏好记忆可用。"""
        from vigil.novels import run as novels_run
        uid2 = self.storage.add_novel(title="空书")["uid"]
        run = novels_run.start(self.storage, uid2, {"api_key": "k"}, None,
                               max_chapters=3)
        for _ in range(100):
            if not novels_run.is_running(uid2):
                break
            time.sleep(0.02)
        self.assertEqual(self.storage.get_run(run["id"])["status"], "done")
        self.assertFalse(novels_run.stop(uid2), "没在跑时叫停返回 False")
        _, d = self.call("POST", "/api/novels/feedback",
                         {"novel_uid": uid2, "kind": "reject",
                          "scope": "fix_preview", "note": "别用排比句"})
        self.assertTrue(d["ok"])
        self.assertEqual(self.storage.get_novel(uid2)["agent_prefs"][0]["note"],
                         "别用排比句")

    def test_book_review_persists_report(self):
        """全书审读：跨章问题落库（book_review），健康度直接可见。"""
        from vigil.novels import flow as novels_flow
        self.storage.update_chapter(self.cid, body="正文")

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            return ('{"ok":false,"issues":[{"type":"timeline","chapters":[1,3],'
                    '"detail":"第3天与第1天打架","evidence":"摘要对不上"}],'
                    '"summary":"时间线有两处漂移"}', None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "book_review", {}, {"api_key": "k"})
        self.assertTrue(r["ok"], r)
        report = self.storage.get_novel(self.uid)["book_review"]
        self.assertEqual(report["issues"][0]["type"], "timeline")
        self.assertEqual(report["issues"][0]["chapters"], [1, 3])
        self.assertIn("全书审读", r["summary"])
        _, hd = self.call("GET", f"/api/novels/{self.uid}/health")
        self.assertTrue(any(x.get("kind") == "book_review"
                            for x in hd["risks"]), hd["risks"])

    def test_preference_context_for_session(self):
        """偏好进会话上下文（写作时被带上）；显式偏好动作可记。"""
        from vigil.novels import session as ns
        self.call("POST", "/api/novels/feedback",
                  {"novel_uid": self.uid, "kind": "reject",
                   "scope": "fix_preview", "note": "别用排比句"})
        ctx = ns.book_context(self.storage, self.uid)
        self.assertIn("用户偏好", ctx)
        self.assertIn("别用排比句", ctx)
        logs = []
        ok = ns._do_action(self.storage, self.uid,
                           {"kind": "note_preference",
                            "note": "对话不要用「说道」"},
                           {"api_key": "k"}, {}, logs)
        self.assertTrue(ok, logs)
        prefs = self.storage.get_novel(self.uid)["agent_prefs"]
        self.assertEqual(len(prefs), 2)
        self.assertIn("说道", prefs[-1]["note"])


    def test_book_plan_sees_plotline_and_deadlines(self):
        """卷纲生成不只盯伏笔：剧情线仪表盘/时间死线/时间线近况都要进上下文。"""
        from vigil import novels as nm
        self.call("POST", f"/api/novels/{self.uid}/bible", {
            "category": "plotline", "name": "主线·复仇",
            "content": "查母亲死因", "extras": {"progress": "第二阶段"}})
        self.call("POST", f"/api/novels/{self.uid}/bible", {
            "category": "timeline", "name": "故事时间",
            "content": "从第1天起",
            "extras": {"anchors": [{"name": "三年之约", "deadline": "第30天前",
                                    "by_chapter": 5}]}})
        self.storage.update_chapter(self.cid, body="正文", timeline="第1天")
        _, user, _ = nm.build_messages(self.storage, self.uid, None, "book_plan")
        self.assertIn("剧情线仪表盘", user, "卷纲必须看得到剧情线进度")
        self.assertIn("主线·复仇", user)
        self.assertIn("时间死线", user, "卷纲必须看得到死线（要排进兑现章节）")
        self.assertIn("三年之约", user)
        self.assertIn("时间线近况", user)
        ins = nm._ACTIONS["book_plan"]["instruction"]
        self.assertIn("剧情线仪表盘", ins)
        self.assertIn("时间死线", ins)


    def test_batch_surfaces_unparsed_review_and_archive(self):
        """评审/存档 JSON 解析失败时必须留下痕迹——不许静默。

        前端「写整章」那条链空清单也会落一次结论，服务端这条不落就会显示成
        「批量之后没有归档、没有匹配度」，用户只会以为功能坏了（真实反馈）；
        现在至少记成问题清单，看得见、可重跑。
        """
        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            tail = messages[1]["content"]
            if "misses" in tail:
                return ("我审了一遍，感觉还行。", None)        # 非 JSON → 解析失败
            if "摘要" in tail:
                return ("本章摘要：林晚舟回城。", None)
            if "存档" in tail:
                return ("已存档，没问题。", None)              # 非 JSON → 降级
            return ('{"title":"第一章","outline":"回城",'
                    '"characters":["林晚舟"],"scene":"屿城","conflict":"奔丧",'
                    '"foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"第1天"}', None)

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            body = "正文内容。林晚舟回到屿城。"
            if on_delta:
                on_delta(body, "")
            return (body, "", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream",
                        side_effect=fake_stream):
            self.call("POST", f"/api/novels/{self.uid}/generate-batch",
                      {"from": 1, "to": 1})
            st = {}
            for _ in range(200):
                _, st = self.call("GET", f"/api/novels/{self.uid}/batch-status")
                if st.get("done"):
                    break
                time.sleep(0.05)
        self.assertTrue(st["done"], st)
        ch = self.storage.get_chapter(self.cid)
        types = {i.get("type") for i in (ch.get("issues") or [])}
        self.assertIn("review_unparsed", types, "评审解析失败要留痕")
        self.assertIn("archive_unparsed", types, "存档降级要留痕")
        # 评审解析失败也要有分：用零 LLM 的确定性检查兜底（套话 + 细纲缺项），
        # 不能让「整章写完却没有匹配度」——但不能凭空给满分。
        score = (ch.get("card") or {}).get("match_score")
        self.assertIsInstance(score, int, "降级也要给一个确定性算出来的分")
        self.assertLessEqual(score, 100)
        self.assertTrue(ch.get("summary"), "摘要兜底照旧要写")

    def test_batch_volume_review_when_volume_finished(self):
        """批量写完本卷 → 顺手跑一次全书审读（与自动续写同一套卷末复盘）。"""
        from vigil import novels as nm
        vol = self.storage.get_chapter(self.cid)["volume_idx"]
        self.storage.update_chapter(self.cid, body="已完稿的正文。" * 40)
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第二章", "outline": "收尾"})
        cid2 = d["chapter"]["id"]
        self.storage.update_chapter(cid2, volume_idx=vol)
        actions: list = []

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            tail = messages[1]["content"]
            if "存档" in tail:
                return ('{"summary":"摘要","timeline":"第1天",'
                        '"character_updates":[],"new_characters":[],'
                        '"foreshadow_planted":[],"foreshadow_paid":[],'
                        '"world_updates":[]}', None)
            return ('{"title":"第二章","outline":"收尾",'
                    '"characters":["林晚舟"],"scene":"屿城","conflict":"了断",'
                    '"foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"第3天"}', None)

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            body = "第二章正文内容。林晚舟了断旧事。"
            if on_delta:
                on_delta(body, "")
            return (body, "", None)

        def fake_action(storage, uid, action, act, cfg, scene, **kw):
            actions.append(action)
            return {"ok": True, "summary": "卷末审读：无跨章问题"}

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream",
                        side_effect=fake_stream), \
             mock.patch("vigil.novels.flow.run_generation_action",
                        side_effect=fake_action):
            self.call("POST", f"/api/novels/{self.uid}/generate-batch",
                      {"from": 2, "to": 2})
            st = {}
            for _ in range(150):
                _, st = self.call("GET", f"/api/novels/{self.uid}/batch-status")
                if st.get("done"):
                    break
                time.sleep(0.05)
        self.assertTrue(st["done"], st)
        self.assertIn("book_review", actions, "卷末应顺手跑一次全书审读")
        self.assertEqual(st["volume_reviews"], [vol], "同一卷只复盘一次")
        labels = [m["label"] for m in st["messages"]]
        self.assertTrue(any("卷末复盘" in x for x in labels), labels)
        self.assertEqual(nm.has_must_pay(self.storage, self.uid), False)

    def test_batch_fills_foreshadow_gap(self):
        """批量跑完范围后仍有必收伏笔 → 接着写新补的待写章，直到缺口收上。

        存档链里的跑道兜底会建「细纲待补」空章；批量必须认下这些新章继续写，
        同时**绝不能**碰用户范围之外的老章（initial_ids 卡住）。
        """
        import json
        from vigil import novels as nm
        self.storage.add_bible(self.uid, "foreshadow", name="黑棺",
                               content="第十二格的黑棺必须回收",
                               extras={"status": "planned", "strength": 9})
        self.assertTrue(nm.has_must_pay(self.storage, self.uid))
        state = {"archives": 0}

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            tail = messages[1]["content"]
            if "存档" in tail:
                state["archives"] += 1
                # 写到第三章时把伏笔收掉（缺口闭合 → 不再补章）
                paid = ([{"name": "黑棺"}] if state["archives"] >= 3 else [])
                return (json.dumps({
                    "summary": "摘要", "timeline": "第1天",
                    "character_updates": [], "new_characters": [],
                    "foreshadow_planted": [], "foreshadow_paid": paid,
                    "world_updates": []}, ensure_ascii=False), None)
            return ('{"title":"回城","outline":"回城",'
                    '"characters":["林晚舟"],"scene":"屿城","conflict":"奔丧",'
                    '"foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"第1天"}', None)

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None, **kw):
            body = "正文内容。林晚舟回到屿城。"
            if on_delta:
                on_delta(body, "")
            return (body, "", None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm), \
             mock.patch("vigil.reports.llm_call_stream",
                        side_effect=fake_stream):
            self.call("POST", f"/api/novels/{self.uid}/generate-batch",
                      {"from": 1, "to": 1})
            st = {}
            for _ in range(400):
                _, st = self.call("GET", f"/api/novels/{self.uid}/batch-status")
                if st.get("done"):
                    break
                time.sleep(0.05)
        self.assertTrue(st["done"], st)
        rows = self.storage.list_chapters(self.uid, with_body=False)
        self.assertGreater(len(rows), 1, "必收伏笔没归宿，应补章接着写完")
        self.assertTrue(all((r.get("word_count") or 0) > 0 for r in rows),
                        [(r["title"], r.get("word_count")) for r in rows])
        self.assertEqual(st["done_ch"], len(rows))
        self.assertTrue(st["runway_fills"], "补位要有持久记录（消息只留最近 8 条）")
        self.assertFalse(nm.has_must_pay(self.storage, self.uid),
                         "必收伏笔要真的收上（planned 状态也能回收）")


if __name__ == "__main__":
    unittest.main()
