"""小说（AI 长篇写作）契约测试：三表 CRUD、上下文装配、存档写回、批量队列。"""
import os
import sys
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
        """存档写回：人物状态/新人物/伏笔三段式（planted→reinforced→paid 记章号）。"""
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
        self.assertEqual(fo["extras"]["status"], "planted")
        self.assertEqual(fo["extras"]["planted_ch"], 1)
        self.assertEqual(fo["extras"]["fb"], "FB01")         # 自动编号
        self.assertEqual(fo["extras"]["strength"], 7)
        self.assertEqual(fo["extras"]["suggest_pos"], "第二幕")
        ch = self.storage.get_chapter(self.cid)
        self.assertIn("奔丧", ch["summary"])
        self.assertEqual(ch["timeline"], "第1天")
        # 埋设补记进细纲：card.foreshadow_ops.plant 应包含伏笔名
        self.assertIn("母亲的信",
                      (ch["card"].get("foreshadow_ops") or {}).get("plant", []))
        # 强化
        nm.apply_archive(self.storage, self.uid, self.cid,
                         {"summary": "信被提起", "foreshadow_reinforced":
                          [{"name": "母亲的信"}]})
        fo = [c for c in self.storage.list_bible(self.uid, "foreshadow")][0]
        self.assertEqual(fo["extras"]["status"], "reinforced")
        self.assertEqual(fo["extras"]["reinforced_ch"], 1)
        self.assertEqual(fo["extras"]["strength"], 9)        # 强化 +2
        # 强化（planted→reinforced，强度+2 记章号）
        nm.apply_archive(self.storage, self.uid, self.cid,
                         {"summary": "信再现", "foreshadow_reinforced":
                          [{"name": "母亲的信"}]})
        fo = [c for c in self.storage.list_bible(self.uid, "foreshadow")][0]
        self.assertEqual(fo["extras"]["status"], "reinforced")
        self.assertEqual(fo["extras"]["reinforced_ch"], 1)
        self.assertEqual(fo["extras"]["strength"], 9)
        # 回收
        nm.apply_archive(self.storage, self.uid, self.cid,
                         {"summary": "拆信", "foreshadow_paid":
                          [{"name": "母亲的信"}]})
        fo = [c for c in self.storage.list_bible(self.uid, "foreshadow")][0]
        self.assertEqual(fo["extras"]["status"], "paid")
        self.assertEqual(fo["extras"]["paid_ch"], 1)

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
                        on_delta=None):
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
                        on_delta=None):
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
        self.assertEqual(fo["extras"]["status"], "planted")

    def test_batch_generation_serial(self):
        """批量：逐章 细纲→正文→存档→审查；存档自动写回，摘要链不断。"""
        calls = {"n": 0}

        def fake_llm(messages, cfg, temperature=None, max_tokens=None):
            calls["n"] += 1
            tail = messages[1]["content"]
            if "存档" in tail:
                return ('{"summary":"本章摘要：林晚舟回屿城。","timeline":"第1天",'
                        '"character_updates":[],"new_characters":[],'
                        '"foreshadow_planted":[],"foreshadow_paid":[],'
                        '"world_updates":[]}', None)
            if "issues" in tail.split("【任务】")[-1]:
                return ('{"issues":[{"type":"rule","detail":"批量测试问题",'
                        '"quote":"正文原句"}]}', None)
            return ('{"title":"第一章","outline":"回城","characters":["林晚舟"],'
                    '"scene":"屿城","conflict":"奔丧",'
                    '"foreshadow_ops":{"plant":[],"pay":[]},'
                    '"time_place":"第1天"}', None)

        def fake_stream(messages, cfg, temperature=None, max_tokens=None,
                        on_delta=None):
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
        self.assertEqual(calls["n"], 4)   # 细纲+正文+存档+审查
        self.assertNotIn("本章存档", ch["body"], "正文末尾的存档元信息应被裁掉")
        # 生成过程要能被前端看到：实时 live + 各步骤轨迹（对话泡展示用）
        self.assertIn("live", st)
        self.assertIsInstance(st["messages"], list)
        self.assertTrue({"细纲", "正文", "存档", "审查"}
                        <= {m["label"] for m in st["messages"]},
                        f"缺步骤轨迹：{[m['label'] for m in st['messages']]}")
        self.assertEqual(ch["issues"][0]["detail"], "批量测试问题",
                         "批量审查结论要落章节列（持久化）")

    def test_issues_persist_and_invalidate_on_body_change(self):
        """审查结论持久化；正文一变就地失效——别对着改过的正文修旧问题。"""
        # 初始为空列表（不是 None，前端能区分"没审过"与"审过且通过"）
        self.assertEqual(self.storage.get_chapter(self.cid)["issues"], [])
        # 只改标题 → 结论保留
        self.storage.update_chapter(
            self.cid, title="改了标题",
            issues=[{"type": "rule", "detail": "硬规则冲突"}])
        self.assertEqual(
            self.storage.get_chapter(self.cid)["issues"][0]["detail"],
            "硬规则冲突")
        # 改正文 → 结论失效
        self.storage.update_chapter(self.cid, body="正文被改写了")
        self.assertEqual(self.storage.get_chapter(self.cid)["issues"], [])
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
        """全书大事记：已写章节的一行摘要链要进上下文（长书不靠模型记性）。"""
        from vigil import novels as nm
        self.call("POST", f"/api/novels/{self.uid}/chapters", {"title": "第二章"})
        rows = self.storage.list_chapters(self.uid)
        self.storage.update_chapter(rows[0]["id"], summary="回城奔丧，母亲遗物失踪")
        self.storage.update_chapter(rows[1]["id"], summary="老宅翻找，发现旧信封")
        _, user, _ = nm.build_messages(self.storage, self.uid, rows[1]["id"],
                                       "gen_chapter")
        self.assertIn("全书大事记", user)
        self.assertIn("回城奔丧", user)
        self.assertNotIn("老宅翻找", user)   # 本章自己不进大事记
        self.assertIn("本章章节卡", user)     # 总闸没把细纲裁掉

    def test_total_budget_covers_all_blocks(self):
        """总闸必须盖得住各块预算之和，否则尾部的「章节卡」会被静默裁掉。"""
        from vigil import novels as nm
        need = sum(nm._BUDGET[k] for k in
                   ("rules", "outline", "roster", "char_card", "foreshadow",
                    "timeline", "prev_summary", "prev_tail", "card", "digest"))
        self.assertGreater(nm._TOTAL_BUDGET, need,
                           "上下文总闸小于各块预算之和，尾部块会被裁")

    def test_thinking_switch_per_action(self):
        """正文类动作关思考（思考与正文共享 max_tokens），结构化动作保持默认。"""
        from vigil import novels as nm
        cfg = {"api_key": "sk-test", "model": "m"}
        self.assertIs(nm.llm_cfg(cfg, "gen_chapter").get("thinking"), False)
        self.assertIs(nm.llm_cfg(cfg, "continue").get("thinking"), False)
        self.assertIs(nm.llm_cfg(cfg, "polish").get("thinking"), False)
        # 结构化动作不注入该字段 → provider 用默认（思考开）
        self.assertNotIn("thinking", nm.llm_cfg(cfg, "archive"))
        self.assertNotIn("thinking", nm.llm_cfg(cfg, "review"))
        self.assertNotIn("thinking", nm.llm_cfg(cfg, "chapter_card"))
        self.assertIs(nm.llm_cfg(cfg, "archive"), cfg)   # 不改原对象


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


if __name__ == "__main__":
    unittest.main()
