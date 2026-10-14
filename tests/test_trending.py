"""GitHub 热榜：抓取映射 / 按天缓存 / LLM 降级 / 设置场景 / API 路由契约。

网络与 LLM 全部打桩（fetch_items / reports.llm_call），存储跑真实 SQLite。
"""
import json
import os
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import trending
from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.settings_contract import DEFAULTS, ai_view, llm_config
from vigil.storage import Storage

FAKE_RAW = {"items": [
    {"full_name": "acme/demo", "description": "演示项目", "stargazers_count": 1234,
     "forks_count": 56, "language": "Python", "topics": ["ai", "tool"],
     "html_url": "https://github.com/acme/demo",
     "owner": {"avatar_url": "https://x/a.png"},
     "created_at": "2026-10-10T00:00:00Z"},
]}


class FetchAndCacheTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")

    def tearDown(self):
        self.storage.close()

    def test_fetch_items_maps_fields(self):
        items = trending.fetch_items("new", "2026-10-13",
                                     fetcher=lambda s, d: FAKE_RAW)
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual(it["full_name"], "acme/demo")
        self.assertEqual(it["stars"], 1234)
        self.assertEqual(it["lang"], "Python")
        self.assertEqual(it["created_at"], "2026-10-10")
        self.assertTrue(it["url"].startswith("https://github.com/"))

    def test_get_day_caches_per_day(self):
        # 钉住「今天」：get_day 有历史日期只读缓存的闸，写死日期的用例
        # 不 mock _today_str 会在第二天全挂（2026-10-14 真踩过）
        with mock.patch.object(trending, "_today_str", return_value="2026-10-13"), \
                mock.patch.object(trending, "fetch_items",
                                  return_value=[{"full_name": "a/b", "stars": 1,
                                                 "desc": "", "forks": 0, "lang": "",
                                                 "topics": [], "url": "", "avatar": "",
                                                 "created_at": "2026-10-12"}]) as m:
            first = trending.get_day(self.storage, "new", "2026-10-13")
            second = trending.get_day(self.storage, "new", "2026-10-13")
            again = trending.get_day(self.storage, "new", "2026-10-13",
                                     refresh=True)
        self.assertTrue(first["ok"] and not first["cached"])
        self.assertTrue(second["cached"])              # 当天只抓一次
        self.assertEqual(m.call_count, 2)              # refresh 才重抓
        self.assertTrue(again["ok"])
        # 两个口径互不串缓存
        self.assertIsNone(self.storage.gh_trending_get("2026-10-13|top"))

    def test_fetch_failure_returns_error_shape(self):
        def boom(scope, date):
            raise TimeoutError("timed out")
        with mock.patch.object(trending, "_today_str", return_value="2026-10-13"), \
                mock.patch.object(trending, "fetch_items", side_effect=boom):
            out = trending.get_day(self.storage, "top", "2026-10-13")
        self.assertFalse(out["ok"])
        self.assertIn("失败", out["error"])
        self.assertEqual(out["items"], [])

    def test_fetch_failure_falls_back_to_stale_cache(self):
        key = "2026-10-13|new"
        self.storage.gh_trending_set(key, {"items": [{"full_name": "a/b"}],
                                           "summary": "旧总结", "llm": "ok",
                                           "fetched_at": 1})
        with mock.patch.object(trending, "_today_str", return_value="2026-10-13"), \
                mock.patch.object(trending, "fetch_items",
                                  side_effect=TimeoutError("x")):
            out = trending.get_day(self.storage, "new", "2026-10-13",
                                   refresh=True)
        self.assertTrue(out["ok"])
        self.assertTrue(out["cached"])
        self.assertEqual(out["summary"], "旧总结")     # 刷新失败不刷没好数据
        self.assertTrue(out.get("stale_error"))

    def test_item_summarize_no_key_degrades(self):
        self.storage.gh_trending_set("2026-10-13|new", {
            "items": [{"full_name": "a/b", "desc": "d", "stars": 9,
                       "lang": "Py", "created_at": "2026-10-12", "topics": []}],
            "summary": "", "llm": "no_key", "fetched_at": 1})
        out = trending.summarize_item(self.storage, "new", "a/b", "2026-10-13")
        self.assertTrue(out["ok"])
        self.assertEqual(out["llm"], "no_key")
        # 没 Key 不写 ai、不报错，页面引导去设置
        self.assertFalse(out["items"][0].get("ai"))

    def test_item_prompt_contract(self):
        """解读提示词契约：四节结构（含怎么使用/部署方式）+ 命令不许编造。"""
        s = trending._ITEM_SYSTEM
        for sec in ("## 是什么", "## 值得看吗", "## 怎么使用", "## 部署方式"):
            self.assertIn(sec, s)
        self.assertIn("绝不编造命令", s)          # 命令/参数必须照抄 README

    def test_item_summarize_writes_back(self):
        self.storage.set_setting("llm", {
            "connections": [{"id": "c1", "name": "t", "provider": "deepseek",
                             "base_url": "https://api.deepseek.com",
                             "model": "deepseek-chat", "api_key": "sk-test",
                             "enabled": True}],
            "default_id": "c1",
        })
        self.storage.gh_trending_set("2026-10-13|new", {
            "items": [{"full_name": "a/b", "desc": "d", "stars": 9,
                       "lang": "Py", "created_at": "2026-10-12", "topics": []}],
            "summary": "", "llm": "", "fetched_at": 1})
        with mock.patch("vigil.trending.fetch_readme",
                        return_value="# demo\n一个演示项目"), \
                mock.patch("vigil.reports.llm_call",
                           return_value=("## 是什么\n演示解读", None)) as m:
            out = trending.summarize_item(self.storage, "new", "a/b", "2026-10-13")
            # 第二次同项：已解读直接回读，不再打 LLM
            again = trending.summarize_item(self.storage, "new", "a/b", "2026-10-13")
        self.assertEqual(out["llm"], "ok")
        self.assertIn("演示解读", out["items"][0]["ai"])
        self.assertEqual(m.call_count, 1)
        # README 全文进了提示词（解读「是做什么的」的主要依据）
        user_msg = m.call_args[0][0][1]["content"]
        self.assertIn("README（解读", user_msg)
        self.assertIn("一个演示项目", user_msg)
        self.assertEqual(again["items"][0]["ai"], out["items"][0]["ai"])
        # 落库可回读（跨请求）
        row = self.storage.gh_trending_get("2026-10-13|new")
        self.assertEqual(row["items"][0]["ai"], out["items"][0]["ai"])
        # 杂键不落 payload
        self.assertNotIn("ok", row)
        self.assertNotIn("scope", row)

    def test_item_summarize_regen_overwrites(self):
        """重新解读：regen=True 跳过「已解读直接回读」，覆盖旧结果并落库。"""
        self.storage.set_setting("llm", {
            "connections": [{"id": "c1", "name": "t", "provider": "deepseek",
                             "base_url": "https://api.deepseek.com",
                             "model": "deepseek-chat", "api_key": "sk-test",
                             "enabled": True}],
            "default_id": "c1",
        })
        self.storage.gh_trending_set("2026-10-13|new", {
            "items": [{"full_name": "a/b", "desc": "d", "stars": 9, "lang": "Py",
                       "created_at": "2026-10-12", "topics": [],
                       "ai": "旧解读"}],
            "summary": "", "llm": "ok", "fetched_at": 1})
        with mock.patch("vigil.trending.fetch_readme",
                        return_value="# demo"), \
                mock.patch("vigil.reports.llm_call",
                           return_value=("## 是什么\n新解读", None)) as m:
            out = trending.summarize_item(self.storage, "new", "a/b",
                                          "2026-10-13", regen=True)
        self.assertEqual(m.call_count, 1)            # 不是回读，真打了 LLM
        self.assertIn("新解读", out["items"][0]["ai"])
        row = self.storage.gh_trending_get("2026-10-13|new")
        self.assertIn("新解读", row["items"][0]["ai"])  # 覆盖已落库

    def test_item_summarize_unknown_repo(self):
        self.storage.gh_trending_set("2026-10-13|new", {
            "items": [{"full_name": "a/b"}], "summary": "", "llm": "",
            "fetched_at": 1})
        out = trending.summarize_item(self.storage, "new", "x/y", "2026-10-13")
        self.assertFalse(out["ok"])
        self.assertIn("x/y", out["error"])

    def test_readme_failure_still_summarizes(self):
        """README 抓失败（网络/私有库）必须降级解读，不报错。"""
        self.storage.set_setting("llm", {
            "connections": [{"id": "c1", "name": "t", "provider": "deepseek",
                             "base_url": "https://api.deepseek.com",
                             "model": "deepseek-chat", "api_key": "sk-test",
                             "enabled": True}],
            "default_id": "c1",
        })
        self.storage.gh_trending_set("2026-10-13|new", {
            "items": [{"full_name": "a/b", "desc": "d", "stars": 9,
                       "lang": "Py", "created_at": "2026-10-12", "topics": []}],
            "summary": "", "llm": "", "fetched_at": 1})
        with mock.patch("vigil.trending.fetch_readme",
                        side_effect=TimeoutError("readme timeout")), \
                mock.patch("vigil.reports.llm_call",
                           return_value=("## 是什么\n降级解读", None)) as m:
            out = trending.summarize_item(self.storage, "new", "a/b", "2026-10-13")
        self.assertEqual(out["llm"], "ok")
        self.assertIn("降级解读", out["items"][0]["ai"])
        self.assertNotIn("README（解读", m.call_args[0][0][1]["content"])
        self.assertIn("README 不可用", m.call_args[0][0][1]["content"])

    def test_search_items_substring_and_dedupe(self):
        """全局搜索/启动器共用：子串命中、同 repo 留最近、limit 生效。"""
        self.storage.gh_trending_set("2026-10-13|new", {
            "items": [{"full_name": "acme/alpha", "desc": "rust parser",
                       "stars": 100, "lang": "Rust", "topics": [], "url": ""}],
            "summary": "", "llm": "", "fetched_at": 10})
        self.storage.gh_trending_set("2026-10-12|top", {
            "items": [{"full_name": "acme/alpha", "desc": "yesterday copy",
                       "stars": 90, "lang": "Rust", "topics": [], "url": ""},
                      {"full_name": "acme/beta", "desc": "another parser",
                       "stars": 50, "lang": "Go", "topics": [], "url": ""}],
            "summary": "", "llm": "", "fetched_at": 5})
        hits = trending.search_items(self.storage, "parser")
        self.assertEqual([h["full_name"] for h in hits],
                         ["acme/alpha", "acme/beta"])   # alpha 去重留最近(10-13)
        self.assertEqual(hits[0]["date"], "2026-10-13")
        self.assertEqual(trending.search_items(self.storage, "alpha")[0]["stars"], 100)
        # 语言字段参与匹配（Rust → acme/alpha）
        self.assertEqual(trending.search_items(self.storage, "rust")[0]["full_name"],
                         "acme/alpha")
        self.assertEqual(trending.search_items(self.storage, ""), [])
        self.assertEqual(len(trending.search_items(self.storage, "parser", limit=1)), 1)

    def test_github_scene_contract(self):
        """github 场景五件套：DEFAULTS / ai_view / llm_config / 保存。"""
        self.assertIn("github", DEFAULTS["ai"])
        v = ai_view(DEFAULTS["ai"])
        self.assertEqual(v["github"]["max_tokens"], 4000)
        cfg = llm_config(self.storage, "github")
        self.assertIn("api_key", cfg)
        self.assertTrue(cfg["enabled"])               # 非 report 口径：有 key 即可用


class TrendingApiTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   threading.Event())
        self.api = Api(self.storage, self.scheduler, Notifier(self.storage),
                       self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_routes_contract(self):
        with mock.patch.object(trending, "fetch_items",
                               return_value=[{"full_name": "a/b", "stars": 2,
                                              "desc": "", "forks": 0, "lang": "",
                                              "topics": [], "url": "", "avatar": "",
                                              "created_at": "2026-10-13"}]):
            status, data = self.call("GET", "/api/trending",
                                     query={"scope": ["new"]})
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(len(data["items"]), 1)
        # 第二次走缓存（fetch 已被 mock，仍能返回）
        status, data2 = self.call("GET", "/api/trending",
                                  query={"scope": ["new"]})
        self.assertTrue(data2["cached"])
        # 非法 scope 400
        with self.assertRaises(ApiError):
            self.call("GET", "/api/trending", query={"scope": ["bad"]})
        # 单项解读路由：无缓存该 repo → 报错；有缓存无 key → no_key 引导
        with self.assertRaises(ApiError):
            self.call("POST", "/api/trending/item-summarize",
                      body={"scope": "new", "repo": "bad"})
        status, out = self.call("POST", "/api/trending/item-summarize",
                                body={"scope": "new", "repo": "a/b"})
        self.assertEqual(status, 200)
        self.assertEqual(out["llm"], "no_key")


if __name__ == "__main__":
    unittest.main()
