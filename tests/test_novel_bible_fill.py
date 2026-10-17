"""设定完整性：人物性别/年龄、剧情线目标与节拍、时间线跨度与死线。

- 生成（bible_from_synopsis）要一次写全这些结构化字段；
- 已有书用 `bible_fill` 只补**缺的**字段（已有一律不覆盖）；
- 面板的「AI 补全」走 /bible-fill 后台任务，进度复用 /gen-status。
"""
import json
import threading
import time
import unittest
from unittest import mock

from vigil import novels as nm
from vigil.novels import flow as novels_flow
from vigil.api import Api
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class BibleFillTest(unittest.TestCase):

    def setUp(self):
        self.storage = Storage(":memory:")
        self.novel = self.storage.add_novel(title="糖砂与灶台", genre="都市",
                                            length_type="short")
        self.uid = self.novel["uid"]
        self.ch = self.storage.add_bible(self.uid, "character", "Rookie",
                                         "夜班厨师", {"role": "主角"})
        self.pl = self.storage.add_bible(self.uid, "plotline", "腕伤线",
                                         "手术与复健")
        self.tl = self.storage.add_bible(self.uid, "timeline", "三个月倒计时",
                                         "倒计时基准", {})

    def test_missing_fields_detected(self):
        m = nm.bible_missing_fields(self.storage, self.uid)
        self.assertEqual([c["name"] for c in m["characters"]], ["Rookie"])
        self.assertEqual(set(m["characters"][0]["missing"]), {"gender", "age"})
        self.assertEqual(set(m["plotlines"][0]["missing"]),
                         {"goal", "progress", "beats"})
        self.assertEqual(set(m["timelines"][0]["missing"]), {"span", "anchors"})
        self.assertEqual(m["total"], 3)
        todo = nm.bible_fill_todo(self.storage, self.uid)
        self.assertIn("Rookie", todo)
        self.assertIn("性别", todo)
        inv = nm.bible_fill_inventory(self.storage, self.uid)
        self.assertIn("剧情线", inv)
        self.assertIn("缺：", inv)

    def test_apply_merges_only_missing(self):
        self.storage.update_bible(self.ch["id"], extras={"role": "主角", "age": "29"})
        counts = nm.apply_bible_fill(self.storage, self.uid, {
            "characters": [{"name": "Rookie", "gender": "男", "age": "30"}],
            "plotlines": [{"name": "腕伤线", "goal": "手术成功",
                           "progress": "藏着手术单",
                           "beats": [{"at": "第3章", "event": "被彭彭发现"}]}],
            "timelines": [{"name": "三个月倒计时", "span": "全书跨度三个月",
                           "anchors": [{"name": "梅雨季", "deadline": "手术前",
                                        "by_chapter": 5}]}],
        })
        self.assertEqual(counts, {"character": 1, "plotline": 1, "timeline": 1})
        ex = self.storage.get_bible(self.ch["id"])["extras"]
        self.assertEqual(ex["gender"], "男")
        self.assertEqual(ex["age"], "29")          # 已有值不动
        pl = self.storage.get_bible(self.pl["id"])["extras"]
        self.assertEqual(pl["goal"], "手术成功")
        self.assertEqual(len(pl["beats"]), 1)
        tl = self.storage.get_bible(self.tl["id"])["extras"]
        self.assertEqual(tl["anchors"][0]["name"], "梅雨季")
        # 补完就没有缺口了
        self.assertEqual(nm.bible_missing_fields(self.storage, self.uid)["total"], 0)

    def test_unknown_names_are_ignored(self):
        counts = nm.apply_bible_fill(self.storage, self.uid, {
            "characters": [{"name": "查无此人", "gender": "男"}]})
        self.assertEqual(counts["character"], 0)

    def test_ingest_stores_new_schema_fields(self):
        data = {
            "characters": [{"name": "彭彭", "role": "主角", "gender": "女",
                            "age": "二十七", "desc": "糖砂店主"}],
            "plotlines": [{"name": "租约线", "goal": "拿到二楼", "progress": "刚签协议",
                           "beats": [{"at": "第2章", "event": "互换钥匙"}]}],
            "timelines": [{"name": "双线倒计时", "span": "四十天",
                           "content": "从雨夜起算",
                           "anchors": [{"name": "停水日", "deadline": "周一",
                                        "by_chapter": 4}]}],
        }
        counts = nm.ingest_bible_json(self.storage, self.uid, data)
        self.assertEqual(counts["character"], 1)
        self.assertEqual(counts["plotline"], 1)
        self.assertEqual(counts["timeline"], 1)
        cards = {(c["category"], c["name"]): c
                 for c in self.storage.list_bible(self.uid)}
        ex = cards[("character", "彭彭")]["extras"]
        self.assertEqual((ex["gender"], ex["age"]), ("女", "二十七"))
        pl = cards[("plotline", "租约线")]["extras"]
        self.assertEqual(pl["goal"], "拿到二楼")
        self.assertEqual(pl["beats"][0]["at"], "第2章")
        tl = cards[("timeline", "双线倒计时")]["extras"]
        self.assertEqual(tl["span"], "四十天")
        self.assertEqual(tl["anchors"][0]["name"], "停水日")

    def test_action_fills_then_reports_nothing_to_do(self):
        payload = json.dumps({
            "characters": [{"name": "Rookie", "gender": "男", "age": "29"}],
            "plotlines": [{"name": "腕伤线", "goal": "手术成功",
                           "progress": "藏着单子",
                           "beats": [{"at": "第3章", "event": "被发现"}]}],
            "timelines": [{"name": "三个月倒计时", "span": "三个月",
                           "anchors": [{"name": "梅雨季", "deadline": "术前",
                                        "by_chapter": 5}]}],
        }, ensure_ascii=False)
        with mock.patch("vigil.reports.llm_call", return_value=(payload, None)):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "bible_fill", {},
                {"api_key": "k", "model": "m"})
        self.assertTrue(r["ok"], r)
        self.assertIn("已补齐", r["summary"])
        self.assertEqual(self.storage.get_bible(self.ch["id"])["extras"]["gender"], "男")
        # 齐了之后不再调模型
        with mock.patch("vigil.reports.llm_call") as llm:
            r2 = novels_flow.run_generation_action(
                self.storage, self.uid, "bible_fill", {},
                {"api_key": "k", "model": "m"})
            llm.assert_not_called()
        self.assertTrue(r2["ok"])
        self.assertIn("无需补齐", r2["summary"])

    def test_action_rejects_unparseable_output(self):
        with mock.patch("vigil.reports.llm_call", return_value=("这不是 JSON", None)):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "bible_fill", {},
                {"api_key": "k", "model": "m"})
        self.assertFalse(r["ok"])
        self.assertIn("补齐失败", r["summary"])

    def test_gen_bible_auto_completes_fields(self):
        """生成设定那一步要顺手补全缺口（不然页签还是空的）。"""
        bible = json.dumps({
            "characters": [{"name": "老陈", "role": "配角", "desc": "师傅"}],
            "worlds": [{"name": "旧食街", "content": "老街"}],
        }, ensure_ascii=False)
        fill = json.dumps({
            "characters": [{"name": "Rookie", "gender": "男", "age": "29"},
                           {"name": "老陈", "gender": "男", "age": "五十出头"}],
            "plotlines": [{"name": "腕伤线", "goal": "手术成功", "progress": "藏单子",
                           "beats": [{"at": "第1章", "event": "手抖"}]}],
            "timelines": [{"name": "三个月倒计时", "span": "三个月",
                           "anchors": [{"name": "梅雨季", "by_chapter": 5}]}],
        }, ensure_ascii=False)
        calls = []

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            calls.append(messages[0]["content"] + messages[-1]["content"])
            return (fill if "待补清单" in messages[-1]["content"] else bible, None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "gen_bible", {"prompt": "都市美食文"},
                {"api_key": "k", "model": "m"})
        self.assertTrue(r["ok"], r)
        self.assertIn("字段补全", r["summary"])
        self.assertEqual(nm.bible_missing_fields(self.storage, self.uid)["total"], 0)
        self.assertTrue(len(calls) >= 2)

    def test_gen_bible_auto_fill_runs_with_stop_hook(self):
        """should_stop 是钩子不是旗子：传 callable 时补全兜底照样要跑。

        老实现 `if miss and not should_stop` 对 callable 恒 False——真实调用链
        全都传 callable → 「缺字段自动补一轮」从不执行，设定页签就这么空着。"""
        bible = json.dumps({
            "characters": [{"name": "老陈", "role": "配角"}],
            "worlds": [{"name": "旧食街", "content": "老街"}],
        }, ensure_ascii=False)
        fill = json.dumps({
            "characters": [{"name": "Rookie", "gender": "男", "age": "29"},
                           {"name": "老陈", "gender": "男", "age": "55"}],
            "plotlines": [{"name": "腕伤线", "goal": "手术成功",
                           "progress": "藏单子",
                           "beats": [{"at": "第1章", "event": "手抖"}]}],
            "timelines": [{"name": "三个月倒计时", "span": "三个月",
                           "anchors": [{"name": "梅雨季", "by_chapter": 5}]}],
        }, ensure_ascii=False)

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            return (fill if "待补清单" in messages[-1]["content"] else bible,
                    None)

        flag = {"stop": False}
        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "gen_bible", {"prompt": "都市美食文"},
                {"api_key": "k", "model": "m"},
                should_stop=lambda: flag["stop"])
        self.assertTrue(r["ok"], r)
        self.assertIn("字段补全", r["summary"])
        self.assertEqual(nm.bible_missing_fields(self.storage, self.uid)["total"],
                         0)

    def test_gen_bible_auto_fill_skipped_when_stopped(self):
        """动作中途点停止 → 主产物照落（停止不是丢弃），但不再发补全调用。"""
        bible = json.dumps({
            "characters": [{"name": "老陈", "role": "配角"}],
            "worlds": [{"name": "旧食街", "content": "老街"}],
        }, ensure_ascii=False)
        prompts = []
        flag = {"stop": False}

        def fake_llm(messages, cfg, temperature=None, max_tokens=None, **kw):
            prompts.append(messages[-1]["content"])
            flag["stop"] = True      # 首个调用返回后用户点了停止
            return (bible, None)

        with mock.patch("vigil.reports.llm_call", side_effect=fake_llm):
            r = novels_flow.run_generation_action(
                self.storage, self.uid, "gen_bible", {"prompt": "都市美食文"},
                {"api_key": "k", "model": "m"},
                should_stop=lambda: flag["stop"])
        self.assertTrue(r["ok"], r)          # 设定照常入库
        self.assertNotIn("字段补全", r["summary"])
        self.assertFalse(any("待补清单" in p for p in prompts),
                         "中途停止后不该再发补全调用")


class BibleFillApiTest(unittest.TestCase):

    def setUp(self):
        self.storage = Storage(":memory:")
        # `_novel_llm()` 要求有可用连接；真正调用被 mock，凭据随便给
        self.storage.set_setting("llm", {
            "default_id": "c1",
            "connections": [{"id": "c1", "name": "主", "provider": "deepseek",
                             "base_url": "https://a/v1", "model": "model-a",
                             "api_key": "key-a", "enabled": True}]})
        self.stop = threading.Event()
        self.scheduler = Scheduler(self.storage, Notifier(self.storage), self.stop)
        self.api = Api(self.storage, self.scheduler, Notifier(self.storage))
        _st, d = self.api.handle("POST", "/api/novels", {}, {"title": "书"})
        self.uid = d["novel"]["uid"]
        self.api.handle("POST", f"/api/novels/{self.uid}/bible", {},
                        {"category": "character", "name": "Rookie", "content": "厨师"})

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def _wait_done(self):
        for _ in range(200):
            _st, s = self.api.handle("GET", f"/api/novels/{self.uid}/gen-status",
                                     {}, None)
            if s.get("done"):
                return s
            time.sleep(0.02)
        raise AssertionError("补全任务没结束")

    def test_job_fills_and_reports(self):
        payload = json.dumps({"characters": [{"name": "Rookie", "gender": "男",
                                              "age": "29"}]},
                             ensure_ascii=False)
        with mock.patch("vigil.reports.llm_call", return_value=(payload, None)):
            st, d = self.api.handle("POST", f"/api/novels/{self.uid}/bible-fill",
                                    {}, None)
            self.assertEqual(st, 200)
            self.assertEqual(d["missing"]["characters"], 1)
            s = self._wait_done()
        self.assertFalse(s["error"])
        self.assertIn("已补齐", s["summary"])
        self.assertEqual(s["filled"], 1)

    def test_nothing_to_fill(self):
        # 一张设定卡都没有 → 没什么可补的（连模型都不该叫）
        _st, d2 = self.api.handle("POST", "/api/novels", {}, {"title": "空书"})
        empty_uid = d2["novel"]["uid"]
        st, d = self.api.handle("POST", f"/api/novels/{empty_uid}/bible-fill",
                                {}, None)
        self.assertEqual(st, 200)
        self.assertTrue(d.get("nothing"))
        self.assertIn("无需补齐", d["summary"])


if __name__ == "__main__":
    unittest.main()
