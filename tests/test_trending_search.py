"""trending_search 单元测试：多路召回、GraphQL 优先/降级、自动放宽、AI 精排、过滤与 422 回退，全部打桩不联网。"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import trending_search


class _FakeStorage:
    """llm_config / ai_scene_settings 都会读 storage，这里返回空配置 =
    「场景未做任何覆盖」——降级链测的正是这条路径。"""

    def __init__(self, starred=None):
        self._starred = set(starred or ())

    def get_setting(self, key, default=None):
        return default

    def gh_starred_set(self):
        return set(self._starred)


def _gh_raw(n=2, prefix="owner/repo", *, archived=False, extra=None):
    items = []
    for i in range(n):
        row = {
            "full_name": f"{prefix}{i}",
            "description": f"项目{i}",
            "stargazers_count": 1000 + i * 10,
            "forks_count": 5,
            "open_issues_count": 2,
            "language": "Python",
            "topics": ["tool"],
            "html_url": f"https://github.com/{prefix}{i}",
            "owner": {"avatar_url": ""},
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-10-01T00:00:00Z",
            "pushed_at": "2026-12-20T00:00:00Z",
            "archived": archived,
        }
        if extra:
            row.update(extra)
        items.append(row)
    return {"total_count": n, "items": items}


class PlanTest(unittest.TestCase):
    def test_no_key_falls_back_to_plain_search(self):
        """没配 AI Key：原文当关键词直搜，功能不挂。"""
        with mock.patch.object(trending_search, "llm_config", return_value={}), \
             mock.patch.object(trending_search, "_gh_token", return_value=""), \
             mock.patch.object(trending_search, "_gh_search", return_value=_gh_raw()) as gh:
            out = trending_search.ai_search(_FakeStorage(), "自托管网盘")
        self.assertTrue(out["ok"])
        self.assertEqual(out["llm"], "no_key")
        self.assertEqual(out["engine"], "rest")
        self.assertFalse(out["reranked"])
        self.assertEqual(out["plan"]["q"], "自托管网盘")
        sent_q = gh.call_args.kwargs["parts"] if "parts" in gh.call_args.kwargs else gh.call_args.args[0]
        self.assertEqual(sent_q, ["自托管网盘"])
        self.assertEqual(len(out["items"]), 2)
        self.assertEqual(out["items"][0]["full_name"], "owner/repo0")

    def test_llm_plan_builds_qualified_query(self):
        """AI 计划：关键词 + language + min_stars 拼成限定检索。"""
        plan = {"q": "self hosted nas", "language": "Go", "sort": "stars",
                "min_stars": 500, "note": "想要 Go 写的自托管 NAS"}
        with mock.patch.object(trending_search, "llm_config", return_value={"api_key": "k", "base_url": "u"}), \
             mock.patch.object(trending_search, "_gh_token", return_value=""), \
             mock.patch("vigil.reports.llm_call",
                        return_value=(json.dumps(plan), None)), \
             mock.patch.object(trending_search, "_gh_search", return_value=_gh_raw()) as gh:
            out = trending_search.ai_search(
                _FakeStorage(), "找一个 go 写的自托管 nas，star 多一点", rerank=False)
        self.assertEqual(out["llm"], "ok")
        self.assertEqual(out["plan"]["note"], "想要 Go 写的自托管 NAS")
        sent = gh.call_args.args[0]
        self.assertIn("self hosted nas", sent)
        self.assertIn("language:Go", sent)
        self.assertIn("stars:>500", sent)
        self.assertIn("archived:false", sent)
        self.assertEqual(gh.call_args.args[1], "stars")

    def test_bad_llm_json_falls_back(self):
        """AI 输出坏 JSON：降级直搜而不是报错给用户。"""
        with mock.patch.object(trending_search, "llm_config", return_value={"api_key": "k", "base_url": "u"}), \
             mock.patch.object(trending_search, "_gh_token", return_value=""), \
             mock.patch("vigil.reports.llm_call",
                        return_value=("这不是JSON", None)), \
             mock.patch.object(trending_search, "_gh_search", return_value=_gh_raw(1)):
            out = trending_search.ai_search(_FakeStorage(), "terminal tool")
        self.assertTrue(out["ok"])
        self.assertEqual(out["llm"], "error")
        self.assertEqual(out["plan"]["q"], "terminal tool")

    def test_llm_error_falls_back(self):
        """LLM 调用报错（网络/额度）：同样降级直搜。"""
        with mock.patch.object(trending_search, "llm_config", return_value={"api_key": "k", "base_url": "u"}), \
             mock.patch.object(trending_search, "_gh_token", return_value=""), \
             mock.patch("vigil.reports.llm_call",
                        return_value=(None, "连接超时")), \
             mock.patch.object(trending_search, "_gh_search", return_value=_gh_raw(1)):
            out = trending_search.ai_search(_FakeStorage(), "rss reader")
        self.assertTrue(out["ok"])
        self.assertEqual(out["llm"], "error")


class EnhancedSearchTest(unittest.TestCase):
    def test_multi_route_merge_and_rerank_with_graphql(self):
        """带 Token 时走 GraphQL 多路召回 + 融合去重 + AI 精排与推荐理由。"""
        plan = {
            "q": "self hosted cloud drive",
            "queries": [
                {"q": "self hosted cloud drive", "label": "核心词"},
                {"q": "topic:self-hosted topic:file-sharing", "label": "主题标签"},
            ],
            "language": "Go",
            "sort": "stars",
            "min_stars": 50,
            "note": "拆成关键词与主题两路寻找 Go 自托管网盘",
        }
        rerank_resp = {
            "picks": [
                {"repo": "cloud/shared", "reason": "两路均命中，Go 单二进制且支持 WebDAV",
                 "fit": "high", "tag": "高度契合"},
                {"repo": "cloud/b0", "reason": "轻量化网盘方案", "fit": "medium", "tag": "轻量部署"},
                {"repo": "ghost/hallucinated", "reason": "不存在的库应被过滤", "fit": "high"},
            ]
        }

        route_a = {
            "total_count": 20,
            "_engine": "graphql",
            "items": [
                {
                    "full_name": "cloud/shared",
                    "description": "Self-hosted Go cloud drive",
                    "stargazers_count": 4200, "forks_count": 300,
                    "open_issues_count": 12, "watchers_count": 80,
                    "language": "Go", "topics": ["self-hosted", "cloud"],
                    "html_url": "https://github.com/cloud/shared",
                    "owner": {"avatar_url": ""},
                    "created_at": "2024-01-01T00:00:00Z",
                    "updated_at": "2026-12-20T00:00:00Z",
                    "pushed_at": "2026-12-26T00:00:00Z",
                    "archived": False,
                    "license": {"spdx_id": "MIT"},
                    "latest_release": "v3.1.0",
                    "latest_release_at": "2026-12-10",
                },
                *_gh_raw(3, prefix="cloud/a")["items"],
            ],
        }
        route_b = {
            "total_count": 15,
            "_engine": "graphql",
            "items": [
                route_a["items"][0],  # 重复命中，应去重并计 hit_count=2
                *_gh_raw(2, prefix="cloud/b")["items"],
            ],
        }

        def fake_gql(parts, sort, limit, token):
            return route_b if any("topic:" in p for p in parts) else route_a

        with mock.patch.object(trending_search, "llm_config", return_value={"api_key": "k", "base_url": "u"}), \
             mock.patch.object(trending_search, "_gh_token", return_value="gho_test_token"), \
             mock.patch("vigil.reports.llm_call",
                        side_effect=[(json.dumps(plan), None), (json.dumps(rerank_resp), None)]), \
             mock.patch.object(trending_search, "_gh_graphql_search", side_effect=fake_gql) as gql:
            out = trending_search.ai_search(_FakeStorage(), "自托管网盘", limit=10, rerank=True)

        self.assertTrue(out["ok"])
        self.assertEqual(out["engine"], "graphql")
        self.assertTrue(out["reranked"])
        self.assertEqual(gql.call_count, 2)
        self.assertEqual(out["items"][0]["full_name"], "cloud/shared")
        self.assertEqual(out["items"][0]["hit_count"], 2)
        self.assertEqual(out["items"][0]["license"], "MIT")
        self.assertEqual(out["items"][0]["latest_release"], "v3.1.0")
        self.assertEqual(out["items"][0]["ai_tag"], "高度契合")
        self.assertIn("WebDAV", out["items"][0]["ai_reason"])
        # 幻觉仓库不能混入结果
        names = [it["full_name"] for it in out["items"]]
        self.assertNotIn("ghost/hallucinated", names)
        # 原始候选去重后共 6 个，全部保留不丢项
        self.assertEqual(len(out["items"]), 6)

    def test_graphql_failure_falls_back_to_rest(self):
        """GraphQL 异常时自动无缝回落 REST Search。"""
        with mock.patch.object(trending_search, "llm_config", return_value={}), \
             mock.patch.object(trending_search, "_gh_token", return_value="gho_test_token"), \
             mock.patch.object(trending_search, "_gh_graphql_search", side_effect=ValueError("gql fail")), \
             mock.patch.object(trending_search, "_gh_search", return_value=_gh_raw(2)) as rest:
            out = trending_search.ai_search(_FakeStorage(), "markdown editor")
        self.assertTrue(out["ok"])
        self.assertEqual(out["engine"], "rest")
        self.assertEqual(rest.call_count, 1)
        self.assertEqual(len(out["items"]), 2)

    def test_zero_hits_triggers_auto_relax(self):
        """严格限定条件 0 命中时自动放宽门槛补召回。"""
        plan = {
            "q": "topic:obscure-tag niche cloud drive",
            "language": "Rust",
            "sort": "stars",
            "min_stars": 500,
            "note": "寻找 Rust 网盘",
        }
        empty = {"total_count": 0, "items": []}
        relaxed_hits = _gh_raw(6, prefix="rust/drive")
        with mock.patch.object(trending_search, "llm_config", return_value={"api_key": "k", "base_url": "u"}), \
             mock.patch.object(trending_search, "_gh_token", return_value=""), \
             mock.patch("vigil.reports.llm_call", return_value=(json.dumps(plan), None)), \
             mock.patch.object(trending_search, "_gh_search", side_effect=[empty, relaxed_hits]) as gh:
            out = trending_search.ai_search(_FakeStorage(), "rust 网盘", rerank=False)
        self.assertTrue(out["ok"])
        self.assertTrue(out["relaxed"])
        self.assertEqual(gh.call_count, 2)
        self.assertEqual(len(out["items"]), 6)
        self.assertIn("放宽", out["plan"]["note"])

    def test_filters_archived_awesome_and_starred(self):
        """过滤已归档、awesome 合集和已 Star 仓库；搜 awesome 本身时不误杀。"""
        raw = {
            "total_count": 4,
            "items": [
                *_gh_raw(1, prefix="a/active")["items"],
                *_gh_raw(1, prefix="a/old", archived=True)["items"],
                *_gh_raw(1, prefix="a/awesome-tools")["items"],
                *_gh_raw(1, prefix="a/starred")["items"],
            ],
        }
        st = _FakeStorage(starred={"a/starred0"})
        with mock.patch.object(trending_search, "llm_config", return_value={}), \
             mock.patch.object(trending_search, "_gh_token", return_value=""), \
             mock.patch.object(trending_search, "_gh_search", return_value=raw):
            out = trending_search.ai_search(
                st, "notes app", exclude_archived=True, exclude_awesome=True, exclude_starred=True)
        self.assertEqual([x["full_name"] for x in out["items"]], ["a/active0"])

        # 用户主动搜 awesome 合集时不排除 awesome-*
        with mock.patch.object(trending_search, "llm_config", return_value={}), \
             mock.patch.object(trending_search, "_gh_token", return_value=""), \
             mock.patch.object(trending_search, "_gh_search", return_value=raw):
            out2 = trending_search.ai_search(
                st, "awesome python 合集", exclude_archived=True, exclude_awesome=True, exclude_starred=False)
        names2 = [x["full_name"] for x in out2["items"]]
        self.assertIn("a/awesome-tools0", names2)

    def test_overrides_skip_planning_llm(self):
        """用户手动微调 overrides 时直接检索，不调第一步 LLM 规划。"""
        with mock.patch.object(trending_search, "llm_config", return_value={"api_key": "k", "base_url": "u"}), \
             mock.patch.object(trending_search, "_gh_token", return_value=""), \
             mock.patch("vigil.reports.llm_call") as llm, \
             mock.patch.object(trending_search, "_gh_search", return_value=_gh_raw(3)) as gh:
            out = trending_search.ai_search(
                _FakeStorage(), "原始词", rerank=False,
                overrides={"q": "tauri markdown", "language": "Rust", "min_stars": 200, "sort": "updated"})
        self.assertTrue(out["ok"])
        self.assertEqual(out["llm"], "override")
        llm.assert_not_called()
        sent = gh.call_args.args[0]
        self.assertIn("tauri markdown", sent)
        self.assertIn("language:Rust", sent)
        self.assertIn("stars:>200", sent)
        self.assertEqual(gh.call_args.args[1], "updated")


class GithubRetryTest(unittest.TestCase):
    def _http422(self):
        import urllib.error
        return urllib.error.HTTPError("api.github.com", 422, "Unprocessable", None, None)

    def test_422_falls_back_then_succeeds(self):
        """AI 拼的 language 值不存在 → GitHub 422 → 去掉限定词重试成功，note 如实说明。"""
        plan = {"q": "nas", "language": "Klingon", "sort": "stars",
                "min_stars": 100, "note": "测试"}
        responses = [self._http422(), _gh_raw(3)]
        with mock.patch.object(trending_search, "llm_config", return_value={"api_key": "k", "base_url": "u"}), \
             mock.patch.object(trending_search, "_gh_token", return_value=""), \
             mock.patch("vigil.reports.llm_call",
                        return_value=(json.dumps(plan), None)), \
             mock.patch.object(trending_search, "_gh_search", side_effect=responses) as gh:
            out = trending_search.ai_search(_FakeStorage(), "nas", rerank=False)
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["items"]), 3)
        self.assertIn("回退", out["plan"]["note"])
        # 第二次尝试不再带 language:/stars: 限定
        self.assertEqual(gh.call_args_list[1].args[0], ["nas"])

    def test_422_twice_reports_error(self):
        """回退两次都 422：如实报错，不假装成功。"""
        with mock.patch.object(trending_search, "llm_config", return_value={"api_key": "k", "base_url": "u"}), \
             mock.patch.object(trending_search, "_gh_token", return_value=""), \
             mock.patch("vigil.reports.llm_call",
                        return_value=(json.dumps({"q": "x", "note": ""}), None)), \
             mock.patch.object(trending_search, "_gh_search", side_effect=self._http422()):
            out = trending_search.ai_search(_FakeStorage(), "x", rerank=False)
        self.assertFalse(out["ok"])
        self.assertIn("回退", out["error"])

    def test_empty_query(self):
        out = trending_search.ai_search(_FakeStorage(), "  ")
        self.assertFalse(out["ok"])
        self.assertEqual(out["items"], [])


if __name__ == "__main__":
    unittest.main()
