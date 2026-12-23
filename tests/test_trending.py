"""GitHub 热榜：抓取映射 / 按天缓存 / LLM 降级 / 设置场景 / API 路由契约。

网络与 LLM 全部打桩（fetch_items / reports.llm_call），存储跑真实 SQLite。
"""
import datetime
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import trending
from vigil.api import Api, ApiError
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.settings_contract import (DEFAULTS, ai_view, github_auto_fetch,
                                     github_token, github_view, llm_config)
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
        # 口径之间互不串缓存
        self.assertIsNone(self.storage.gh_trending_get("2026-10-13|week"))

    def test_fetch_failure_returns_error_shape(self):
        def boom(scope, date, **kw):                 # kw = token 等可选透传
            raise TimeoutError("timed out")
        with mock.patch.object(trending, "_today_str", return_value="2026-10-13"), \
                mock.patch.object(trending, "fetch_items", side_effect=boom):
            out = trending.get_day(self.storage, "ai", "2026-10-13")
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

    def test_headers_token_precedence(self):
        """凭证优先级：显式 token > 环境变量 GITHUB_TOKEN > 无。"""
        self.assertEqual(trending._headers("ghp_a")["Authorization"], "Bearer ghp_a")
        with mock.patch.dict(os.environ, {"GITHUB_TOKEN": "ghp_env"}):
            self.assertIn("Bearer ghp_env", trending._headers()["Authorization"])
            self.assertIn("Bearer ghp_a", trending._headers("ghp_a")["Authorization"])
        env = {k: v for k, v in os.environ.items() if k != "GITHUB_TOKEN"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertNotIn("Authorization", trending._headers())

    def test_github_token_flows_to_fetchers(self):
        """设置里的 Token 必须真的传给 fetch_items / fetch_readme（防接线断掉）。"""
        from vigil.settings_contract import github_token
        self.storage.set_setting("github", {"token": "ghp_setting"})
        self.assertEqual(github_token(self.storage), "ghp_setting")
        item = {"full_name": "a/b", "desc": "d", "stars": 1, "forks": 0,
                "lang": "Py", "topics": [], "url": "", "avatar": "",
                "created_at": "2026-10-13"}
        with mock.patch.object(trending, "_today_str",
                               return_value="2026-10-13"), \
                mock.patch.object(trending, "fetch_items",
                                  return_value=[item]) as fi:
            trending.get_day(self.storage, "new", "2026-10-13")
        self.assertEqual(fi.call_args.kwargs.get("token"), "ghp_setting")
        # 单项解读侧（LLM 场景照常配好，README 打桩）
        self.storage.set_setting("llm", {
            "connections": [{"id": "c1", "name": "t", "provider": "deepseek",
                             "base_url": "https://api.deepseek.com",
                             "model": "deepseek-chat", "api_key": "sk-test",
                             "enabled": True}],
            "default_id": "c1",
        })
        with mock.patch("vigil.trending.fetch_readme",
                        return_value="# r") as fr, \
                mock.patch("vigil.reports.llm_call",
                           return_value=("## 是什么\nok", None)):
            trending.summarize_item(self.storage, "new", "a/b", "2026-10-13")
        self.assertEqual(fr.call_args.kwargs.get("token"), "ghp_setting")


class FavoritesStorageTest(unittest.TestCase):
    """收藏的本地写纪律：upsert 保留 AI、删除写墓碑、重新收藏可复活。"""

    def setUp(self):
        self.storage = Storage(":memory:")

    def tearDown(self):
        self.storage.close()

    def test_favorite_upsert_tombstone_and_resurrect(self):
        self.storage.gh_fav_add({
            "repo": "acme/demo", "name": "acme/demo", "desc": "演示",
            "stars": 10, "lang": "Python", "topics": ["ai"], "ai": "解读",
        })
        row = self.storage.gh_fav_get("acme/demo")
        self.assertEqual(row["stars"], 10)
        self.assertIn("acme/demo", self.storage.gh_fav_repos())
        first = {r["repo"]: r for r in self.storage.snapshot_rows()["gh_favs"]}[
            "acme/demo"]
        self.assertTrue(first["device_id"])
        self.assertTrue(first["rev_at"])

        # 重复收藏：更新元数据但保留已花钱生成的解读，rev_at 前进
        self.storage.gh_fav_add({"repo": "acme/demo", "name": "acme/demo!",
                                 "stars": 12, "topics": ["ai"]})
        row = self.storage.gh_fav_get("acme/demo")
        self.assertEqual(row["name"], "acme/demo!")
        self.assertEqual(row["ai"], "解读")
        second = {r["repo"]: r for r in self.storage.snapshot_rows()["gh_favs"]}[
            "acme/demo"]
        self.assertGreater(second["rev_at"], first["rev_at"])

        # 删除是墓碑：列表/查找看不到，但快照里还在（供对端同步删除）
        self.assertTrue(self.storage.gh_fav_remove("acme/demo"))
        self.assertIsNone(self.storage.gh_fav_get("acme/demo"))
        self.assertEqual(self.storage.gh_fav_list(), [])
        self.assertNotIn("acme/demo", self.storage.gh_fav_repos())
        grave = self.storage.snapshot_rows()["gh_favs"][0]
        self.assertIsNotNone(grave["deleted_at"])

        # 重新收藏 = 清墓碑复活，旧 AI 仍保留
        self.storage.gh_fav_add({"repo": "acme/demo", "name": "回来了"})
        row = self.storage.gh_fav_get("acme/demo")
        self.assertEqual(row["name"], "回来了")
        self.assertEqual(row["ai"], "解读")
        self.assertFalse(self.storage.gh_fav_remove("missing/repo"))

    def test_remote_metadata_update_keeps_local_ai(self):
        """对端只改元数据、没带解读时，不能把本机花钱生成的 AI 清空。"""
        self.storage.gh_fav_add({"repo": "acme/demo", "ai": "本机解读"})
        self.storage.apply_remote_fav({
            "repo": "acme/demo", "name": "远端改名", "ai": "",
            "rev_at": 9_999_999_999_999, "updated_at": 9_999_999_999_999,
            "device_id": "devB",
        })
        row = self.storage.gh_fav_get("acme/demo")
        self.assertEqual(row["name"], "远端改名")
        self.assertEqual(row["ai"], "本机解读")

    def test_old_fav_table_migrates_into_sync(self):
        """老库没有同步列：启动迁移补列，并把存量收藏标成待推送一次。"""
        path = os.path.join(tempfile.mkdtemp(), "old.db")
        conn = sqlite3.connect(path)
        conn.execute(
            "CREATE TABLE gh_favs ("
            "id INTEGER PRIMARY KEY AUTOINCREMENT, repo TEXT NOT NULL UNIQUE, "
            "name TEXT NOT NULL DEFAULT '', desc TEXT NOT NULL DEFAULT '', "
            "url TEXT NOT NULL DEFAULT '', stars INTEGER NOT NULL DEFAULT 0, "
            "lang TEXT NOT NULL DEFAULT '', topics TEXT NOT NULL DEFAULT '[]', "
            "ai TEXT NOT NULL DEFAULT '', created_at INTEGER NOT NULL)")
        conn.execute(
            "INSERT INTO gh_favs (repo, name, created_at) VALUES (?, ?, ?)",
            ("old/repo", "old/repo", 1234567890))
        conn.commit()
        conn.close()

        st = Storage(path)
        try:
            row = st.snapshot_rows()["gh_favs"][0]
            self.assertEqual(row["repo"], "old/repo")
            self.assertIsNone(row["deleted_at"])
            self.assertEqual(row["device_id"], "")       # 出端由 build_snapshot 盖戳
            self.assertGreater(row["updated_at"], 0)     # 标记为待推送
            self.assertGreater(row["rev_at"], 0)
            self.assertTrue(st.get_sync_state("gh_favs_sync_v1"))
        finally:
            st.close()


class MultiScopeTest(unittest.TestCase):
    """多口径 + 语言维度 + 日环比 + 存疑标注：榜单多样化的地基。"""

    def setUp(self):
        self.storage = Storage(":memory:")

    def tearDown(self):
        self.storage.close()

    def _item(self, name, stars=100, forks=10, issues=3, created="2026-10-08"):
        return {"full_name": name, "stars": stars, "forks": forks,
                "open_issues": issues, "created_at": created, "desc": "",
                "lang": "", "topics": [], "url": f"https://github.com/{name}",
                "avatar": ""}

    def test_registry_is_the_single_source(self):
        """SCOPES / 标签 / 页签元数据全部由注册表派生（不许出现第二份清单）。"""
        specs = trending.scope_specs()
        self.assertEqual([s["value"] for s in specs], list(trending.SCOPES))
        for s in specs:
            self.assertTrue(s["label"] and s["sub"], s)
        # 官方三榜走 HTML 源，其余走 Search
        html = {s["value"] for s in specs if s["source"] == "html"}
        self.assertEqual(html, {"hot", "week", "month"})
        self.assertEqual(trending.norm_scope("nope"), trending.DEFAULT_SCOPE)
        self.assertEqual(trending.DEFAULT_SCOPE, "hot")     # 默认给「最近在变热」
        self.assertEqual(trending.norm_lang("Kotlin"), "")   # 表外语言→全部
        # 零信息量的「总榜」不该回来：天天都是同几个巨仓
        self.assertNotIn("top", trending.SCOPES)

    def test_query_table(self):
        """表驱动锁住 Search 口径（含语言）拼出的 q——写错就是空榜，必须钉住。"""
        cases = [
            ("new", "", "created:>=2026-10-06"),
            ("ai", "", "created:>=2026-09-13 topic:llm"),
            ("new", "Rust", "created:>=2026-10-06 language:Rust"),
            ("ai", "Go", "created:>=2026-09-13 topic:llm language:Go"),
        ]
        for scope, lang, want in cases:
            with self.subTest(scope=scope, lang=lang):
                self.assertEqual(trending._query(scope, "2026-10-13", lang), want)

    def test_window_days_per_scope(self):
        """对照基准的间隔：日环比比昨天，周榜比 7 天前，月榜比 30 天前。"""
        self.assertEqual(trending._window_days("hot"), 1)
        self.assertEqual(trending._window_days("week"), 7)
        self.assertEqual(trending._window_days("month"), 30)
        self.assertEqual(trending._window_days("new"), 1)

    def test_cache_key_lang_compat(self):
        """语言留空必须沿用老 key（历史缓存不失效）；选了语言才加第三段。"""
        self.assertEqual(trending.cache_key("2026-10-13", "new"), "2026-10-13|new")
        self.assertEqual(trending.cache_key("2026-10-13", "new", "Rust"),
                         "2026-10-13|new|Rust")
        self.assertEqual(trending.split_key("2026-10-13|top"),
                         ("2026-10-13", "top", ""))
        self.assertEqual(trending.split_key("2026-10-13|top|Go"),
                         ("2026-10-13", "top", "Go"))

    def test_lang_writes_a_separate_row(self):
        """抓 Python 榜不会盖掉「全部」那份。"""
        with mock.patch.object(trending, "_today_str", return_value="2026-10-13"), \
                mock.patch.object(trending, "fetch_items",
                                  return_value=[self._item("a/b")]) as m:
            trending.get_day(self.storage, "new", "2026-10-13", lang="Python")
        self.assertEqual(m.call_args.kwargs.get("lang"), "Python")
        self.assertIsNotNone(self.storage.gh_trending_get("2026-10-13|new|Python"))
        self.assertIsNone(self.storage.gh_trending_get("2026-10-13|new"))

    def test_attach_history_deltas_and_rank_moves(self):
        """与上一期相比对出：星标增量、排名升降、新进榜。"""
        self.storage.gh_trending_set("2026-10-12|new", {
            "items": [self._item("a/b", stars=100), self._item("c/d", stars=50)],
            "summary": "", "llm": "", "fetched_at": 1})
        items = [self._item("c/d", stars=90), self._item("e/f", stars=300)]
        self.assertTrue(
            trending.attach_history(self.storage, items, "2026-10-13", "new"))
        self.assertEqual(items[0]["delta_stars"], 40)
        self.assertEqual(items[0]["rank_change"], 1)        # 昨天第 2 → 今天第 1
        self.assertTrue(items[1]["new_entry"])
        self.assertNotIn("delta_stars", items[1])

    def test_attach_history_streak_and_window(self):
        """连续在榜按天往前数、断了即停；周榜的对照日是 7 天前而不是昨天。"""
        for day, names in (("2026-10-12", ["a/b"]), ("2026-10-11", ["a/b"]),
                           ("2026-10-10", ["x/y"])):
            self.storage.gh_trending_set(f"{day}|hot", {
                "items": [self._item(n) for n in names], "summary": "", "llm": "",
                "fetched_at": 1})
        items = [self._item("a/b")]
        trending.attach_history(self.storage, items, "2026-10-13", "hot")
        self.assertEqual(items[0]["streak_days"], 2)        # 10-10 不在榜就停
        self.storage.gh_trending_set("2026-10-08|week", {   # 只有 5 天前那份
            "items": [self._item("a/b")], "summary": "", "llm": "", "fetched_at": 1})
        week = [self._item("a/b", stars=10)]
        self.assertFalse(
            trending.attach_history(self.storage, week, "2026-10-13", "week"))

    def test_attach_history_without_prev_says_so(self):
        """没有上一期缓存：返回 False、一个视图字段都不写，并给一句能看的说明。"""
        items = [self._item("a/b", stars=180)]
        self.assertFalse(
            trending.attach_history(self.storage, items, "2026-10-13", "new"))
        self.assertFalse(any(k in items[0] for k in
                             ("delta_stars", "new_entry", "rank_change", "streak_days")))
        self.assertIn("库里还没有", trending._history_note("week"))

    def test_suspicion_cross_check_official_gain(self):
        """官方标称增量 ≫ 我们两次快照的差 → 存疑（rea 那类就靠这条逮）。"""
        farm = [{"full_name": "morluto/rea", "stars": 246733, "forks": 61807,
                 "open_issues": 0, "created_at": "", "desc": "", "lang": "TS",
                 "topics": [], "url": "", "avatar": "",
                 "gained": 214837, "gain_window": "this week",
                 "delta_stars": 300}]                          # 本地快照只差 300
        trending.flag_suspicion([farm[0]], "2026-10-15")
        self.assertIn("本地两次快照", farm[0]["suspect"])
        # 增量与标称对得上就不标（别误伤真爆款）
        farm[0]["delta_stars"] = 200000
        trending.flag_suspicion([farm[0]], "2026-10-15")
        self.assertNotIn("suspect", farm[0])

    def test_suspicion_signals(self):
        """页面/API 自带字段能看出来的信号：fork 反超 star、issue 爆量、爆星无 fork、同作者霸榜。"""
        cases = [
            ("forks>stars", self._item("a/b", stars=4111, forks=6391)),
            ("issues", self._item("a/b", stars=61312, forks=10537, issues=1806,
                                  created="2026-09-30")),
            ("no_fork_burst", self._item("a/b", stars=9000, forks=2,
                                         created="2026-10-10")),
        ]
        for label, item in cases:
            with self.subTest(label):
                trending.flag_suspicion([item], "2026-10-13")
                self.assertTrue(item.get("suspect"), item)
        farm = [self._item("storytold/p", stars=61312, forks=9000, created="2026-09-30"),
                self._item("storytold/q", stars=13781, forks=2000, created="2026-09-30")]
        trending.flag_suspicion(farm, "2026-10-13")
        self.assertTrue(all(x.get("suspect") for x in farm))     # 同作者多仓库

    def test_suspicion_does_not_flag_normal(self):
        clean = [self._item("a/b", stars=320, forks=24, issues=2, created="2026-10-01"),
                 self._item("c/d", stars=52000, forks=6100, issues=40,
                            created="2024-03-01")]
        trending.flag_suspicion(clean, "2026-10-13")
        self.assertFalse(any(x.get("suspect") for x in clean))

    def test_suspect_recomputed_on_read(self):
        """标注属于视图：每次读都重算，读出来就带最新判定。"""
        self.storage.gh_trending_set("2026-10-13|new", {
            "items": [self._item("a/b", stars=4111, forks=6391)],
            "summary": "", "llm": "", "fetched_at": 1})
        out = trending.get_day(self.storage, "new", "2026-10-13")
        self.assertTrue(out["items"][0].get("suspect"))
        self.assertFalse(out["has_history"])                  # 没有上一期的榜
        self.assertIn("库里还没有", out["note"])               # 缺历史要能说清，别默默少字段

    def test_persistable_strips_view_fields(self):
        """落库的是数据，不是视图：环比/排名/标注/请求态都不进 payload。"""
        row = {"items": [{"full_name": "a/b", "delta_stars": 5, "suspect": "x",
                          "new_entry": True, "rank_change": 2, "streak_days": 3,
                          "prev_stars": 1, "ai": "keep"}],
               "llm": "ok", "ok": True, "cached": True, "date": "2026-10-13",
               "scope": "new", "lang": "Rust", "has_history": True,
               "note": "n", "stale_error": "boom"}
        clean = trending._persistable(row)
        for k in ("ok", "cached", "date", "scope", "lang", "has_history", "note",
                  "stale_error"):
            self.assertNotIn(k, clean)
        it = clean["items"][0]
        for k in ("delta_stars", "new_entry", "suspect", "rank_change",
                  "streak_days", "prev_stars"):
            self.assertNotIn(k, it)
        self.assertEqual(it["ai"], "keep")          # 解读结果必须留住（不重复花钱）
        self.assertEqual(row["stale_error"], "boom")  # 返回体仍带，供页面提示


    def test_auto_fetch_default_five_step_contract(self):
        """每日落榜的两项设置：DEFAULTS → view → 保存 → 面板 → 调用方读取。"""
        self.assertIn("auto_fetch", DEFAULTS["github"])
        self.assertIn("fetch_time", DEFAULTS["github"])
        self.assertTrue(github_view({})["auto_fetch"])          # 缺字段按默认开
        self.assertFalse(github_view({"auto_fetch": False})["auto_fetch"])
        self.assertEqual(github_view({})["fetch_time"], DEFAULTS["github"]["fetch_time"])
        self.assertTrue(github_auto_fetch(self.storage))        # 没存过 = 默认开
        self.storage.set_setting("github", {"auto_fetch": False})
        self.assertFalse(github_auto_fetch(self.storage))


class TrendingDailyFetchTest(unittest.TestCase):
    """每日自动落榜：飙升榜与日环比都要连续历史，光靠打开页面会断档。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        # 时刻设成 00:00＝任何时间都算到期：不这么写，测试在每天 09:00 之前跑会
        # 「什么都没做也通过」，等于没测（真实假红/假绿源）
        self.storage.set_setting("github", {"auto_fetch": True, "fetch_time": "00:00"})
        self.scheduler = Scheduler(self.storage, Notifier(self.storage),
                                   threading.Event())

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def test_time_gate_blocks_before_the_hour(self):
        """没到设定时刻不抓；到了点（含当天很晚才回来）照样补抓。"""
        self.storage.set_setting("github", {"auto_fetch": True, "fetch_time": "09:30"})
        day = datetime.date(2026, 10, 15)
        self.assertFalse(self.scheduler._trending_due(
            datetime.datetime.combine(day, datetime.time(9, 29))))
        self.assertTrue(self.scheduler._trending_due(
            datetime.datetime.combine(day, datetime.time(9, 30))))
        self.assertTrue(self.scheduler._trending_due(
            datetime.datetime.combine(day, datetime.time(23, 59))))

    def test_time_gate_blocks_the_fetch_itself(self):
        """光有 _trending_due 不算数——抓取入口真被时刻挡住才算。"""
        self.storage.set_setting("github", {"auto_fetch": True, "fetch_time": "23:59"})
        with mock.patch.object(trending, "get_day") as g:
            self.scheduler._trending_daily_fetch()
        g.assert_not_called()

    def test_fetch_time_normalizes_and_rejects_garbage(self):
        from vigil.settings_contract import github_fetch_time
        self.storage.set_setting("github", {"fetch_time": "9:05"})
        self.assertEqual(github_fetch_time(self.storage), "09:05")   # 面板给的要补零
        self.storage.set_setting("github", {"fetch_time": "瞎填"})
        self.assertEqual(github_fetch_time(self.storage),
                         DEFAULTS["github"]["fetch_time"])            # 脏值回落默认
        self.assertTrue(self.scheduler._trending_due(
            datetime.datetime(2026, 10, 15, 10, 0)))

    def test_off_switch_skips_fetch(self):
        self.storage.set_setting("github", {"auto_fetch": False})
        with mock.patch.object(trending, "get_day") as g:
            self.scheduler._trending_daily_fetch()
        g.assert_not_called()

    def test_fetches_each_scope_once_per_day(self):
        with mock.patch.object(trending, "_today_str", return_value="2026-10-13"), \
                mock.patch.object(trending, "get_day",
                                  return_value={"ok": True, "items": []}) as g:
            self.scheduler._trending_daily_fetch()
            self.scheduler._trending_daily_fetch()      # 同一天不重复打 API
        self.assertEqual(g.call_count, len(trending.SCOPES))
        self.assertEqual({c.args[1] for c in g.call_args_list}, set(trending.SCOPES))

    def test_existing_day_rows_are_not_refetched(self):
        """用户自己打开过页面（已落库）就不必再抓——对齐「不重复调公共 API」。"""
        today = "2026-10-13"
        for scope in trending.SCOPES:
            self.storage.gh_trending_set(trending.cache_key(today, scope),
                                         {"items": [], "summary": "", "llm": "",
                                          "fetched_at": 1})
        with mock.patch.object(trending, "_today_str", return_value=today), \
                mock.patch.object(trending, "get_day") as g:
            self.scheduler._trending_daily_fetch()
        g.assert_not_called()

    def test_failure_logs_and_backs_off(self):
        """失败不许静默：写 warning，退避窗口内不重打，期满还能补。"""
        with mock.patch.object(trending, "_today_str", return_value="2026-10-13"), \
                mock.patch.object(trending, "get_day",
                                  return_value={"ok": False,
                                                "error": "网络不通"}) as g, \
                self.assertLogs("vigil.scheduler", level="WARNING") as logs:
            self.scheduler._trending_daily_fetch()
        self.assertEqual(g.call_count, len(trending.SCOPES))
        self.assertTrue(any("热榜自动落库" in m for m in logs.output))
        with mock.patch.object(trending, "_today_str", return_value="2026-10-13"), \
                mock.patch.object(trending, "get_day") as second:
            self.scheduler._trending_daily_fetch()      # 退避中：一次都不打
        second.assert_not_called()
        self.scheduler._trending_retry_at = 0           # 期满能补抓
        with mock.patch.object(trending, "_today_str", return_value="2026-10-13"), \
                mock.patch.object(trending, "get_day",
                                  return_value={"ok": True, "items": []}) as third:
            self.scheduler._trending_daily_fetch()
        self.assertEqual(third.call_count, len(trending.SCOPES))


class FetchReadmeTest(unittest.TestCase):
    """fetch_readme 三源链：raw（网络错误重试）→ 官方 API → jsdelivr 保底。

    真实故障：代理共享出口 IP 的匿名核心配额被打满 → API 恒 403；
    代理抖动打断 raw 单次尝试 → 必须重试；两者同时挂时靠 CDN 活。
    """

    @staticmethod
    def _resp(body: bytes):
        r = mock.MagicMock()
        r.read.return_value = body
        cm = mock.MagicMock()
        cm.__enter__.return_value = r
        cm.__exit__.return_value = False
        return cm

    @staticmethod
    def _not_found(url: str) -> urllib.error.HTTPError:
        return urllib.error.HTTPError(url, 404, "Not Found", {}, None)

    @staticmethod
    def _forbidden(url: str) -> urllib.error.HTTPError:
        return urllib.error.HTTPError(url, 403, "rate limit exceeded", {}, None)

    def test_raw_404_falls_through_to_next_name(self):
        calls = []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            calls.append(url)
            if "raw.githubusercontent" not in url:
                raise AssertionError(f"不该走出 raw 源：{url}")
            if url.endswith("README.md"):
                raise self._not_found(url)
            return self._resp(b"# hi from raw")

        with mock.patch.object(trending.urllib.request, "urlopen", fake_urlopen):
            self.assertEqual(trending.fetch_readme("a/b"), "# hi from raw")
        self.assertEqual(len(calls), 2)               # README.md 404 → README 命中

    def test_raw_all_404_uses_api(self):
        calls = []

        def fake_urlopen(req, timeout=None):
            url = req.full_url
            calls.append(url)
            if "raw.githubusercontent" in url:
                raise self._not_found(url)
            self.assertIn("/repos/a/b/readme", url)   # raw 全 404 → 官方全路径发现
            return self._resp(b"# via api")

        with mock.patch.object(trending.urllib.request, "urlopen", fake_urlopen):
            self.assertEqual(trending.fetch_readme("a/b"), "# via api")
        self.assertFalse(any("jsdelivr" in u for u in calls))  # API 成功就不惊动 CDN

    def test_raw_network_error_retries_then_api(self):
        """raw 单次瞬断要重试；仍不通先试 API。"""
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(req.full_url)
            if "raw.githubusercontent" in req.full_url:
                raise TimeoutError("raw flaky")
            return self._resp(b"# via api")

        with mock.patch.object(trending.urllib.request, "urlopen", fake_urlopen):
            self.assertEqual(trending.fetch_readme("a/b"), "# via api")
        self.assertEqual(len(calls), 3)               # raw 重试 2 次 + API 1 次

    def test_api_rate_limited_falls_back_to_cdn(self):
        """API 403（共享 IP 配额被打满）时靠 jsdelivr 保底。"""
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(req.full_url)
            if "raw.githubusercontent" in req.full_url:
                raise TimeoutError("raw down")
            if "api.github.com" in req.full_url:
                raise self._forbidden(req.full_url)
            self.assertIn("jsdelivr", req.full_url)
            return self._resp(b"# via cdn")

        with mock.patch.object(trending.urllib.request, "urlopen", fake_urlopen):
            self.assertEqual(trending.fetch_readme("a/b"), "# via cdn")

    def test_api_404_raises_without_cdn(self):
        """API 404 = 仓库真没有 README，不再浪费 CDN 请求。"""
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(req.full_url)
            if "raw.githubusercontent" in req.full_url:
                raise self._not_found(req.full_url)
            raise self._not_found(req.full_url)       # API 也 404

        with mock.patch.object(trending.urllib.request, "urlopen", fake_urlopen):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                trending.fetch_readme("a/b")
        self.assertEqual(ctx.exception.code, 404)
        self.assertFalse(any("jsdelivr" in u for u in calls))

    def test_cdn_failure_surfaces_api_error(self):
        """CDN 也挂时抛 API 的错（403 比 CDN 超时更有排查信息）。"""
        def fake_urlopen(req, timeout=None):
            url = req.full_url
            if "raw.githubusercontent" in url:
                raise TimeoutError("raw down")
            if "api.github.com" in url:
                raise self._forbidden(url)
            raise TimeoutError("cdn down")

        with mock.patch.object(trending.urllib.request, "urlopen", fake_urlopen):
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                trending.fetch_readme("a/b")
        self.assertEqual(ctx.exception.code, 403)


class DeviceAuthTest(unittest.TestCase):
    """设置页一键授权：device code / poll / token 落库。GitHub 侧全打桩。"""

    def setUp(self):
        self.storage = Storage(":memory:")
        trending._AUTH_SESSIONS.clear()

    def tearDown(self):
        self.storage.close()
        trending._AUTH_SESSIONS.clear()

    def _fake_post(self, routes):
        """routes: url后缀 → (status, body) 或 callable(data)。"""
        def fake(url, data, timeout=15):
            for suffix, val in routes.items():
                if url.endswith(suffix):
                    return val(data) if callable(val) else val
            raise AssertionError(f"未打桩的 URL：{url}")
        return fake

    def test_start_then_poll_pending_then_ok_saves_token(self):
        polls = []

        def token_route(data):
            polls.append(data.get("device_code"))
            if len(polls) == 1:
                return 200, {"error": "authorization_pending"}
            return 200, {"access_token": "ghu_test_token", "scope": "read:org,repo"}

        def code_route(data):
            self.assertEqual(data["scope"], "repo")
            return 200, {
                "device_code": "dc1", "user_code": "ABCD-EFGH",
                "verification_uri": "https://github.com/login/device",
                "interval": 5, "expires_in": 900,
            }

        fake = self._fake_post({
            "/login/device/code": code_route,
            "/login/oauth/access_token": token_route,
        })
        with mock.patch.object(trending, "_gh_oauth_post", fake), \
                mock.patch.object(trending, "_gh_validate_token",
                                  return_value={"limit": "15000"}):
            started = trending.device_auth_start()
            self.assertEqual(started["user_code"], "ABCD-EFGH")
            self.assertIn("dc1", trending._AUTH_SESSIONS)
            first = trending.device_auth_poll(self.storage, "dc1")
            self.assertEqual(first["status"], "pending")
            # 节流窗口内再轮询：不打 GitHub、直接 pending
            self.assertEqual(trending.device_auth_poll(self.storage, "dc1"),
                             {"status": "pending"})
            self.assertEqual(len(polls), 1)
            trending._AUTH_SESSIONS["dc1"]["last_poll"] = 0  # 跳过节流窗口
            ok = trending.device_auth_poll(self.storage, "dc1")
        self.assertEqual(ok["status"], "ok")
        self.assertTrue(ok["has_token"])
        self.assertEqual(ok["rate_limit"], "15000")
        self.assertEqual((self.storage.get_setting("github", {}) or {}).get("token"),
                         "ghu_test_token")
        self.assertNotIn("dc1", trending._AUTH_SESSIONS)     # 成功即收摊

    def test_missing_repo_scope_keeps_previous_token(self):
        self.storage.set_setting("github", {"token": "original"})
        trending._AUTH_SESSIONS["dc"] = {"interval": 5, "expires_at": time.time() + 60, "last_poll": 0}
        fake = self._fake_post({
            "/login/oauth/access_token": (200, {"access_token": "readonly", "scope": "public_repo"}),
        })
        with mock.patch.object(trending, "_gh_oauth_post", fake):
            result = trending.device_auth_poll(self.storage, "dc")
        self.assertEqual(result["code"], "insufficient_scope")
        self.assertEqual(github_token(self.storage), "original")
        self.assertNotIn("dc", trending._AUTH_SESSIONS)

    def test_poll_preserves_session_after_network_error(self):
        trending._AUTH_SESSIONS["dc"] = {"interval": 5, "expires_at": time.time() + 60, "last_poll": 0}
        with mock.patch.object(trending, "_gh_oauth_post", side_effect=[
            (-1, {"error": "URLError"}),
            (200, {"error": "slow_down"}),
            (200, {"access_token": "authorized", "scope": "repo"}),
        ]), mock.patch.object(trending, "_gh_validate_token", return_value={}):
            self.assertEqual(trending.device_auth_poll(self.storage, "dc")["status"], "pending")
            trending._AUTH_SESSIONS["dc"]["last_poll"] = 0
            self.assertEqual(trending.device_auth_poll(self.storage, "dc")["interval"], 10)
            trending._AUTH_SESSIONS["dc"]["last_poll"] = 0
            self.assertEqual(trending.device_auth_poll(self.storage, "dc")["status"], "ok")
        self.assertEqual(github_token(self.storage), "authorized")

    def test_poll_expired_and_denied(self):
        trending._AUTH_SESSIONS["dcX"] = {"interval": 5, "expires_at": 0, "last_poll": 0}
        out = trending.device_auth_poll(self.storage, "dcX")
        self.assertEqual(out["status"], "error")
        self.assertEqual(out["code"], "expired")
        # access_denied：GitHub 侧取消 → 带中文说明并踢掉会话
        trending._AUTH_SESSIONS["dcY"] = {"interval": 5,
                                          "expires_at": time.time() + 600,
                                          "last_poll": 0}
        fake = self._fake_post({
            "/login/oauth/access_token": (200, {"error": "access_denied"})})
        with mock.patch.object(trending, "_gh_oauth_post", fake):
            out = trending.device_auth_poll(self.storage, "dcY")
        self.assertEqual(out["status"], "error")
        self.assertIn("取消", out["detail"])
        self.assertNotIn("dcY", trending._AUTH_SESSIONS)

    def test_start_github_failure_raises(self):
        fake = self._fake_post({"/login/device/code": (502, {})})
        with mock.patch.object(trending, "_gh_oauth_post", fake):
            with self.assertRaises(RuntimeError):
                trending.device_auth_start()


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

    def test_api_returns_scope_and_lang_metadata(self):
        """接口必须吐 scopes / langs：页签真源在后端注册表，前端不许再手写一份。"""
        item = {"full_name": "a/b", "stars": 2, "desc": "", "forks": 0,
                "open_issues": 0, "lang": "", "topics": [], "url": "",
                "avatar": "", "created_at": "2026-10-13"}
        with mock.patch.object(trending, "fetch_items", return_value=[item]):
            _, data = self.call("GET", "/api/trending", query={"scope": ["new"]})
        self.assertIn("week", [s["value"] for s in data["scopes"]])
        self.assertIn({"value": "", "label": "全部语言"}, data["langs"])
        self.assertIn("has_history", data)

        rust = dict(item, full_name="c/d", lang="Rust")
        with mock.patch.object(trending, "fetch_items", return_value=[rust]):
            _, py = self.call("GET", "/api/trending",
                              query={"scope": ["new"], "lang": ["Rust"]})
        self.assertEqual(py["lang"], "Rust")
        self.assertEqual([i["full_name"] for i in py["items"]], ["c/d"])
        # 表外语言/口径都要挡住，别默默当成默认值抓错榜
        with self.assertRaises(ApiError):
            self.call("GET", "/api/trending", query={"lang": ["Kotlin"]})

    def test_save_github_auto_fetch_without_token(self):
        """只改开关、不带 token 也必须落库——旧实现整块靠 `"token" in g_in` 提前
        return，面板改 auto_fetch 会静默丢失（保存了也不生效）。"""
        self.api._save_github_settings({"auto_fetch": False})
        self.assertFalse(github_auto_fetch(self.storage))
        # Token 的三态约定不能因此变形：不传=保持、null=清除、非空=覆盖
        self.storage.set_setting("github", {"token": "ghp_keep", "auto_fetch": True})
        self.api._save_github_settings({"auto_fetch": False})
        self.assertEqual(
            (self.storage.get_setting("github", {}) or {})["token"], "ghp_keep")
        self.api._save_github_settings({"token": None})
        self.assertEqual(
            (self.storage.get_setting("github", {}) or {})["token"], "")

    def test_save_github_fetch_time(self):
        """落榜时刻：面板给 "9:05" / 带秒都收并归一成 HH:MM；填不通顺的直接 400。"""
        self.api._save_github_settings({"fetch_time": "9:05"})
        self.assertEqual(
            (self.storage.get_setting("github", {}) or {})["fetch_time"], "09:05")
        self.api._save_github_settings({"fetch_time": "09:05:00"})
        self.assertEqual(
            (self.storage.get_setting("github", {}) or {})["fetch_time"], "09:05")
        with self.assertRaises(ApiError):
            self.api._save_github_settings({"fetch_time": "明天早上"})

    def test_favorite_routes_and_tombstone(self):
        """收藏/取消收藏走墓碑：接口回 repo 集合，列表不再出现已删项。"""
        status, data = self.call("POST", "/api/trending/fav", {
            "repo": "acme/demo", "name": "acme/demo", "stars": 3,
            "topics": ["ai"], "ai": "解读",
        })
        self.assertEqual(status, 200)
        self.assertIn("acme/demo", data["favs"])
        status, data = self.call("GET", "/api/trending/favs")
        self.assertEqual(status, 200)
        self.assertEqual(data["items"][0]["repo"], "acme/demo")
        self.assertEqual(data["items"][0]["ai"], "解读")

        status, data = self.call("POST", "/api/trending/fav/remove",
                                 {"repo": "acme/demo"})
        self.assertEqual(status, 200)
        self.assertNotIn("acme/demo", data["favs"])
        _, data = self.call("GET", "/api/trending/favs")
        self.assertEqual(data["items"], [])
        self.assertIsNone(self.storage.gh_fav_get("acme/demo"))
        with self.assertRaises(ApiError):
            self.call("POST", "/api/trending/fav", {"repo": "bad"})

    def test_github_device_auth_routes(self):
        """一键授权两条路由：发码回码 / 轮询缺 device_code 要 400。"""
        with mock.patch.object(trending, "device_auth_start",
                               return_value={"user_code": "AB12-CD34",
                                             "verification_uri": "https://x",
                                             "device_code": "dc", "interval": 5,
                                             "expires_in": 900}):
            status, data = self.call("POST", "/api/trending/github/device-code")
        self.assertEqual(status, 200)
        self.assertEqual(data["user_code"], "AB12-CD34")
        with self.assertRaises(ApiError):
            self.call("POST", "/api/trending/github/device-token", {})
        with mock.patch.object(trending, "device_auth_poll",
                               return_value={"status": "pending"}):
            status, data = self.call("POST", "/api/trending/github/device-token",
                                     {"device_code": "dc"})
        self.assertEqual(status, 200)
        self.assertEqual(data["status"], "pending")


class TrendingFrontendContractTest(unittest.TestCase):
    """跨端文本契约：口径清单全仓只有一份（后端注册表），环比/存疑在前端有落点。"""

    def _read(self, *parts):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, *parts), encoding="utf-8") as f:
            return f.read()

    def test_page_takes_scopes_from_api(self):
        src = self._read("frontend", "src", "pages", "TrendingPage.jsx")
        self.assertNotIn("const SCOPES = [", src,
                         "前端又手写了一份口径清单（真源是 trending._SCOPE_SPECS）")
        self.assertIn("res.scopes", src)
        # meta.scopes 现在走可选链（meta?.scopes）：锁的仍是「scopes 来自接口给的
        # meta，不是前端硬编码」，写法变化时同步改这里而不是删断言
        self.assertIn("meta?.scopes", src)
        for kw in ("delta_stars", "new_entry", "suspect", "rank_change",
                   "streak_days", "gained", "data.note"):
            self.assertIn(kw, src, f"前端缺少 {kw} 的展示")

    def test_jump_links_carry_lang(self):
        """搜索/启动器跳转要带语言：否则落到「全部」那份，命中项根本看不见。"""
        routes = self._read("frontend", "src", "lib", "routes.js")
        self.assertIn("sp.get('lang')", routes)
        launcher = self._read("vigil", "launcher.py")
        self.assertIn("urllib.parse.quote(t['lang'])", launcher)


TRENDING_HTML = """
<html><body>
<article class="Box-row">
  <div class="float-right d-flex">
    <a href="/login?return_to=%2Facme%2Falpha" class="btn-sm">Star</a>
  </div>
  <h2 class="h3 lh-condensed">
    <a data-hydro-click="{&quot;k&quot;:1}" href="/acme/alpha" class="Link">
      <svg class="octicon-star"></svg> acme / alpha
    </a>
  </h2>
  <p class="col-9 color-fg-muted my-1 pr-4">Reverse engineer  anything   here.</p>
  <div class="f6 d-flex">
    <span itemprop="programmingLanguage">TypeScript</span>
    <a href="/acme/alpha/stargazers" class="Link"><svg viewBox="0 0 16 16" height="16" width="16"></svg> 246,733</a>
    <a href="/acme/alpha/forks" class="Link"><svg viewBox="0 0 16 16" height="16" width="16"></svg> 61,807</a>
  </div>
  <span class="d-inline-block float-sm-right">41,034 stars today</span>
</article>
<article class="Box-row">
  <h2 class="h3 lh-condensed"><a href="/beta/gamma"> beta / gamma </a></h2>
  <div><span itemprop="programmingLanguage">Rust</span>
    <a href="/beta/gamma/stargazers"><svg height="16"></svg>1,200</a
    ><a href="/beta/gamma/forks"><svg height="16"></svg>30</a></div>
  <span>1,200 stars this week</span>
</article>
<article class="Box-row">
  <h2 class="h3 lh-condensed"><a href="/solo/one">solo / one</a></h2>
</article>
</body></html>
"""

_LLM_SETTINGS = {"connections": [{"id": "c1", "name": "t", "provider": "deepseek",
                                  "base_url": "https://api.deepseek.com",
                                  "model": "deepseek-chat", "api_key": "sk-test",
                                  "enabled": True}], "default_id": "c1"}


class TrendingHtmlSourceTest(unittest.TestCase):
    """官方 Trending 页（无 API，只能抓 HTML）：解析、改版判定与 AI 兜底。"""

    def setUp(self):
        self.storage = Storage(":memory:")

    def tearDown(self):
        self.storage.close()

    def test_parse_extracts_fields(self):
        items = trending.parse_trending_html(TRENDING_HTML)
        self.assertEqual([x["full_name"] for x in items],
                         ["acme/alpha", "beta/gamma", "solo/one"])
        first = items[0]
        self.assertEqual(first["desc"], "Reverse engineer anything here.")  # 剥标签+压空白
        self.assertEqual((first["stars"], first["forks"]), (246733, 61807))
        self.assertEqual((first["gained"], first["gain_window"]), (41034, "today"))
        self.assertEqual(first["lang"], "TypeScript")
        self.assertEqual(first["url"], "https://github.com/acme/alpha")
        self.assertEqual(first["source"], "html")
        # 页面上没有的字段留空/0，绝不拿别处的数凑（时效类信号会自动跳过）
        self.assertEqual(first["created_at"], "")
        self.assertEqual(first["open_issues"], 0)
        self.assertEqual(items[2]["gained"], 0)      # 只有名字也收下一条

    def test_parse_survives_garbage(self):
        self.assertEqual(trending.parse_trending_html(""), [])
        self.assertEqual(trending.parse_trending_html("<article>x</article>"), [])

    def test_enough_items_skips_llm(self):
        """够条数就不许惊动 LLM（省钱、也让没配 Key 的机器照常看榜）。"""
        html = TRENDING_HTML * 3
        with mock.patch.object(trending, "_parse_html_with_llm",
                               side_effect=AssertionError("不该调 AI")) as ai:
            items = trending.fetch_html_items("daily", "", fetcher=lambda u: html)
        ai.assert_not_called()
        self.assertEqual(len(items), 9)

    def test_url_carries_since_and_language(self):
        seen = {}

        def grab(url):
            seen["url"] = url
            return TRENDING_HTML * 3
        trending.fetch_html_items("weekly", "Rust", fetcher=grab)
        self.assertIn("since=weekly", seen["url"])
        self.assertIn("language=Rust", seen["url"])

    def test改版_falls_back_to_llm_and_drops_hallucination(self):
        """正则只捞出 2 条（<阈值）→ 转 AI；AI 编出的项目必须被硬闸丢弃。"""
        self.storage.set_setting("llm", _LLM_SETTINGS)
        fake = ('{"items":[{"repo":"acme/alpha","desc":"照抄的","stars":246733,'
                '"forks":61807,"lang":"TypeScript","gained":41034,'
                '"gain_window":"today"},'
                '{"repo":"facebook/react","desc":"页面根本没有它","stars":230000,'
                '"forks":47000,"lang":"JavaScript","gained":9999,"gain_window":"today"}]}')
        with mock.patch("vigil.reports.llm_call", return_value=(fake, None)) as call:
            items = trending.fetch_html_items("daily", "", storage=self.storage,
                                              fetcher=lambda u: TRENDING_HTML)
        call.assert_called_once()
        self.assertEqual([x["full_name"] for x in items], ["acme/alpha"])
        self.assertEqual(items[0]["gained"], 41034)

    def test改版_without_key_keeps_partial_or_raises(self):
        """没配 AI：能解析几条算几条；一条都解析不出来才给中文报错（不许空榜沉默）。"""
        items = trending.fetch_html_items("daily", "", storage=self.storage,
                                          fetcher=lambda u: TRENDING_HTML)
        self.assertEqual(len(items), 3)
        with self.assertRaises(ValueError) as ctx:
            trending.fetch_html_items("daily", "", storage=self.storage,
                                      fetcher=lambda u: "<html>改版了</html>")
        self.assertIn("解析失败", str(ctx.exception))

    def test_llm_bad_json_degrades_quietly(self):
        self.storage.set_setting("llm", _LLM_SETTINGS)
        with mock.patch("vigil.reports.llm_call", return_value=("不是 JSON", None)):
            self.assertEqual(trending._parse_html_with_llm(TRENDING_HTML, "daily",
                                                            self.storage), [])
        with mock.patch("vigil.reports.llm_call", return_value=("", "模型超时")):
            self.assertEqual(trending._parse_html_with_llm(TRENDING_HTML, "daily",
                                                            self.storage), [])

    def test_get_day_routes_html_scope_to_html_fetcher(self):
        """source=html 的口径走页面抓取，且落库 key 与 Search 口径互不干扰。"""
        with mock.patch.object(trending, "_today_str", return_value="2026-10-13"), \
                mock.patch.object(trending, "fetch_html_items",
                                  return_value=trending.parse_trending_html(
                                      TRENDING_HTML * 3)) as h, \
                mock.patch.object(trending, "fetch_items",
                                  side_effect=AssertionError("不该打 Search API")):
            out = trending.get_day(self.storage, "hot", "2026-10-13")
        h.assert_called_once()
        self.assertEqual(h.call_args[0][0], "daily")
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["items"]), 9)
        self.assertEqual(out["source"] if "source" in out else "html", "html")
        self.assertIsNotNone(self.storage.gh_trending_get("2026-10-13|hot"))


if __name__ == "__main__":
    unittest.main()
