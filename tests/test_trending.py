"""GitHub 热榜：抓取映射 / 按天缓存 / LLM 降级 / 设置场景 / API 路由契约。

网络与 LLM 全部打桩（fetch_items / reports.llm_call），存储跑真实 SQLite。
"""
import json
import os
import sys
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
        def boom(scope, date, **kw):                 # kw = token 等可选透传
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
            return 200, {"access_token": "ghu_test_token", "scope": ""}

        fake = self._fake_post({
            "/login/device/code": (200, {
                "device_code": "dc1", "user_code": "ABCD-EFGH",
                "verification_uri": "https://github.com/login/device",
                "interval": 5, "expires_in": 900}),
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


if __name__ == "__main__":
    unittest.main()
