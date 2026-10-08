"""一段简述生成整本书框架：流水线契约（总纲→设定/人物/伏笔→卷纲+细纲→章节落位）。"""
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

BIBLE_JSON = (
    '{"characters":[{"name":"林默","role":"主角","desc":"清瘦隐忍的大学生",'
    '"aliases":["小默"],"goals":{"surface":"查明真相","deep":"被认可","soul":"守住人性"},'
    '"secrets":"身世之谜","weaknesses":"心软","speech":"冷峻短句"},'
    '{"name":"顾长缨","role":"反派","desc":"冷面司长"}],'
    '"worlds":[{"name":"老城","content":"滨海老城","rules":"死者不可复活"}],'
    '"foreshadows":[{"name":"母亲的信","content":"未拆封","strength":7,'
    '"suggest_pos":"第二幕"}]}')
FORESHADOW_JSON = (
    '{"foreshadows":[{"name":"母亲的信","content":"未拆封的信","strength":7,'
    '"plant_beat":"抽屉深处一封未拆封的信","pay_beat":"灯下拆信",'
    '"suggest_pos":"第二幕"}]}')
PLAN_JSON = (
    '{"volumes":[{"idx":1,"title":"第一卷","summary":"觉醒"}],'
    '"chapters":[{"volume_idx":1,"title":"第1章 屿城","outline":"回城",'
    '"characters":["林默"],"scene":"老城巷口","conflict":"奔丧vs疑云","suspense":8,'
    '"turn":"大","target_words":3000,"foreshadow_ops":{"plant":["母亲的信"],"pay":[]},'
    '"time_place":"第1天"}]}')


class NovelGenTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)
        _, d = self.call("POST", "/api/novels", {"title": "吞噬"})
        self.uid = d["novel"]["uid"]
        self.storage.set_setting("report", {"llm": {
            "api_key": "sk-test", "base_url": "https://example.com/v1",
            "model": "test-model"}})

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_generate_all_pipeline(self):
        """简述→总纲→人物/世界观/伏笔→卷纲+细纲→章节落位，全链落库。"""
        def fake_llm(messages, cfg, temperature=None, max_tokens=None):
            user = messages[1]["content"]
            if "起草本书总纲" in user:
                return ("第一幕：觉醒。第二幕：对抗。第三幕：反吞。", "", None)
            if "核心设定集" in user:
                return (BIBLE_JSON, "", None)
            if "规划全书长线伏笔" in user:
                return (FORESHADOW_JSON, "", None)
            if "分卷大纲与第一卷细纲" in user:
                return (PLAN_JSON, "", None)
            return ("", "", "empty")

        captured = {}

        def spy_llm(messages, cfg, temperature=None, max_tokens=None,
                    on_delta=None):
            captured["system"] = messages[0]["content"]
            captured["user"] = messages[1]["content"]
            result = fake_llm(messages, cfg, temperature, max_tokens)
            if on_delta:
                on_delta(result[0], "")
            return result

        with mock.patch("vigil.reports.llm_call_stream", side_effect=spy_llm):
            _, d = self.call("POST", f"/api/novels/{self.uid}/generate-all",
                             {"premise": "灵气复苏，吞噬流",
                              "style": "fanqie", "length_type": "short"})
            self.assertTrue(d["ok"])
            st = {}
            for _ in range(200):
                _, st = self.call("GET", f"/api/novels/{self.uid}/gen-status")
                if st["done"]:
                    break
                time.sleep(0.05)
        self.assertTrue(st["done"])
        self.assertIsNone(st["error"])
        self.assertEqual(st["step_idx"], 4)
        self.assertEqual(self.storage.get_novel(self.uid)["style"], "fanqie")
        self.assertEqual(self.storage.get_novel(self.uid)["length_type"], "short")
        self.assertIn("顶级番茄网文作家", captured["system"])   # 风格 system 注入
        self.assertIn("篇幅要求", captured["user"])             # 篇幅注入细纲
        novel = self.storage.get_novel(self.uid)
        self.assertIn("第一幕", novel["synopsis"])
        cards = self.storage.list_bible(self.uid)
        chars = [c for c in cards if c["category"] == "character"]
        self.assertEqual(len(chars), 2)
        self.assertEqual(chars[0]["extras"]["role"], "主角")
        fo = [c for c in cards if c["category"] == "foreshadow"][0]
        self.assertEqual(fo["extras"]["status"], "planned")
        self.assertEqual(fo["extras"]["fb"], "FB01")
        self.assertEqual(fo["extras"]["strength"], 7)
        chs = self.storage.list_chapters(self.uid)
        self.assertEqual(len(chs), 1)
        self.assertEqual(chs[0]["card"].get("suspense"), 8)
        self.assertEqual(chs[0]["card"].get("characters"), ["林默"])
        # 生成中的书也允许再次校验守卫
        with self.assertRaises(ApiError):
            self.call("POST", f"/api/novels/{self.uid}/generate-all", {"premise": ""})

    def test_generate_requires_premise(self):
        with self.assertRaises(ApiError):
            self.call("POST", f"/api/novels/{self.uid}/generate-all", {"premise": " "})

    def test_generate_all_clamps_to_length_preset(self):
        """篇幅档位硬截断：短篇即便模型输出 3 卷 15 章，落库也只留 1 卷 10 章。"""
        chs_vol1 = ",".join(
            '{"volume_idx":1,"title":"第%d章","outline":"回城%d",'
            '"characters":["林默"],"scene":"s","conflict":"c","suspense":8,'
            '"turn":"大","target_words":2500,'
            '"foreshadow_ops":{"plant":[],"pay":[]},"time_place":"第1天"}'
            % (i, i) for i in range(1, 13))                     # 第一卷给了 12 章
        chs_vol23 = (
            '{"volume_idx":2,"title":"卷二章","outline":"x","characters":["林默"],'
            '"scene":"s","conflict":"c","foreshadow_ops":{"plant":[],"pay":[]}},'
            '{"volume_idx":3,"title":"卷三章","outline":"y","characters":["林默"],'
            '"scene":"s","conflict":"c","foreshadow_ops":{"plant":[],"pay":[]}}')
        plan_over = (
            '{"volumes":[{"idx":1,"title":"卷一","summary":"上"},'
            '{"idx":2,"title":"卷二","summary":"中"},'
            '{"idx":3,"title":"卷三","summary":"下"}],'
            f'"chapters":[{chs_vol1},{chs_vol23}]}}')

        def fake_llm(messages, cfg, temperature=None, max_tokens=None,
                     on_delta=None):
            user = messages[1]["content"]
            if "起草本书总纲" in user:
                out = "第一幕：觉醒。第二幕：对抗。第三幕：反吞。"
            elif "核心设定集" in user:
                out = BIBLE_JSON
            elif "规划全书长线伏笔" in user:
                out = FORESHADOW_JSON
            elif "分卷大纲与第一卷细纲" in user:
                # 模型带偏的输出：篇幅硬约束应当已经贴在任务里
                assert "篇幅硬约束" in user, "book_plan 任务必须带篇幅硬约束"
                assert "1 卷" in user and "6-10 章" in user
                out = plan_over
            else:
                out = ""
            if not out:
                return ("", "", "empty")
            if on_delta:
                on_delta(out, "")
            return (out, "", None)

        with mock.patch("vigil.reports.llm_call_stream", side_effect=fake_llm):
            _, d = self.call("POST", f"/api/novels/{self.uid}/generate-all",
                             {"premise": "废土快递员", "length_type": "short"})
            self.assertTrue(d["ok"])
            st = {}
            for _ in range(200):
                _, st = self.call("GET", f"/api/novels/{self.uid}/gen-status")
                if st["done"]:
                    break
                time.sleep(0.05)
        self.assertTrue(st["done"])
        self.assertIsNone(st["error"], f"生成失败：{st.get('error')}")
        novel = self.storage.get_novel(self.uid)
        self.assertEqual(novel["length_type"], "short")
        self.assertEqual(len(novel.get("volumes") or []), 1,
                         "短篇最多 1 卷，多出的卷应被截断")
        chs = self.storage.list_chapters(self.uid)
        self.assertEqual(len(chs), 10, "短篇第一卷最多 10 章")
        self.assertTrue(all(c["volume_idx"] == 1 for c in chs))


if __name__ == "__main__":
    unittest.main()


class NovelPlanVolumeTest(unittest.TestCase):
    """后续卷：按卷纲+前情生成本卷细纲并落位新章节。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)
        _, d = self.call("POST", "/api/novels", {"title": "吞噬"})
        self.uid = d["novel"]["uid"]
        self.call("PUT", f"/api/novels/{self.uid}", {
            "synopsis": "三幕总纲",
            "volumes": [{"idx": 2, "title": "第二卷", "summary": "对抗与失控"}]})
        _, d = self.call("POST", f"/api/novels/{self.uid}/chapters",
                         {"title": "第1章", "volume_idx": 1})
        self.call("PUT", f"/api/novels/chapters/{d['chapter']['id']}",
                  {"body": "第一章正文。", "summary": "林默觉醒。",
                   "timeline": "第1天", "status": "done"})
        self.call("POST", f"/api/novels/{self.uid}/bible",
                  {"category": "character", "name": "林默", "content": "主角",
                   "extras": {"aliases": ["小默"], "role": "主角"}})
        self.storage.set_setting("report", {"llm": {
            "api_key": "sk-test", "base_url": "https://example.com/v1",
            "model": "test-model"}})

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_plan_volume_creates_new_chapters(self):
        plan_json = (
            '{"chapters":['
            '{"volume_idx":2,"title":"第2章 地铁深处","outline":"下洞探查",'
            '"characters":["林默"],"scene":"地铁隧道","conflict":"首次对峙",'
            '"suspense":8,"turn":"大","target_words":3000,'
            '"foreshadow_ops":{"plant":[],"pay":[]},"time_place":"第2天"}'
            ']}')

        def fake_llm(messages, cfg, temperature=None, max_tokens=None):
            user = messages[1]["content"]
            assert "第2卷卷纲" in user, "应注入本卷卷纲"
            assert "前情摘要" in user and "林默觉醒" in user, "应注入前情链"
            assert "时间线近况" in user and "第1天" in user
            assert "本卷已有章节" not in user   # 第2卷尚无章节
            return (plan_json, None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            _, d = self.call("POST", f"/api/novels/{self.uid}/plan-volume",
                             {"volume_idx": 2})
            self.assertTrue(d["ok"])
            st = {}
            for _ in range(200):
                _, st = self.call("GET", f"/api/novels/{self.uid}/gen-status")
                if st["done"]:
                    break
                time.sleep(0.05)
        self.assertTrue(st["done"])
        self.assertIsNone(st["error"])
        self.assertEqual(st["created"], 1)
        chs = self.storage.list_chapters(self.uid)
        self.assertEqual(len(chs), 2)
        new = chs[-1]
        self.assertEqual(new["volume_idx"], 2)
        self.assertEqual(new["card"].get("suspense"), 8)
        self.assertEqual(new["status"], "empty")   # 只落细纲，正文待写/批量
