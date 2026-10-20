"""trending_search 单元测试：意图降级链与 GitHub 422 回退，全部打桩不联网。"""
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

    def get_setting(self, key, default=None):
        return default


def _gh_raw(n=2):
    return {"total_count": n, "items": [
        {"full_name": f"owner/repo{i}", "description": f"项目{i}",
         "stargazers_count": 1000 + i, "forks_count": 5,
         "language": "Python", "topics": ["tool"],
         "html_url": f"https://github.com/owner/repo{i}",
         "owner": {"avatar_url": ""}, "created_at": "2026-01-01T00:00:00Z",
         "updated_at": "2026-10-01T00:00:00Z"}
        for i in range(n)]}


class PlanTest(unittest.TestCase):
    def test_no_key_falls_back_to_plain_search(self):
        """没配 AI Key：原文当关键词直搜，功能不挂。"""
        with mock.patch.object(trending_search, "llm_config", return_value={}), \
             mock.patch.object(trending_search, "_gh_search", return_value=_gh_raw()) as gh:
            out = trending_search.ai_search(_FakeStorage(), "自托管网盘")
        self.assertTrue(out["ok"])
        self.assertEqual(out["llm"], "no_key")
        self.assertEqual(out["plan"]["q"], "自托管网盘")
        # 降级计划：无 language / min_stars，按星数排序
        sent_q = gh.call_args.kwargs["parts"] if "parts" in gh.call_args.kwargs else gh.call_args.args[0]
        self.assertEqual(sent_q, ["自托管网盘"])
        self.assertEqual(len(out["items"]), 2)
        self.assertEqual(out["items"][0]["full_name"], "owner/repo0")

    def test_llm_plan_builds_qualified_query(self):
        """AI 计划：关键词 + language + min_stars 拼成限定检索。"""
        plan = {"q": "self hosted nas", "language": "Go", "sort": "stars",
                "min_stars": 500, "note": "想要 Go 写的自托管 NAS"}
        with mock.patch.object(trending_search, "llm_config", return_value={"api_key": "k", "base_url": "u"}), \
             mock.patch("vigil.reports.llm_call",
                               return_value=(json.dumps(plan), None)), \
             mock.patch.object(trending_search, "_gh_search", return_value=_gh_raw()) as gh:
            out = trending_search.ai_search(_FakeStorage(), "找一个 go 写的自托管 nas，star 多一点")
        self.assertEqual(out["llm"], "ok")
        self.assertEqual(out["plan"]["note"], "想要 Go 写的自托管 NAS")
        sent = gh.call_args.args[0]
        self.assertIn("self hosted nas", sent)
        self.assertIn("language:Go", sent)
        self.assertIn("stars:>500", sent)
        self.assertEqual(gh.call_args.args[1], "stars")

    def test_bad_llm_json_falls_back(self):
        """AI 输出坏 JSON：降级直搜而不是报错给用户。"""
        with mock.patch.object(trending_search, "llm_config", return_value={"api_key": "k", "base_url": "u"}), \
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
             mock.patch("vigil.reports.llm_call",
                               return_value=(None, "连接超时")), \
             mock.patch.object(trending_search, "_gh_search", return_value=_gh_raw(1)):
            out = trending_search.ai_search(_FakeStorage(), "rss reader")
        self.assertTrue(out["ok"])
        self.assertEqual(out["llm"], "error")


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
             mock.patch("vigil.reports.llm_call",
                               return_value=(json.dumps(plan), None)), \
             mock.patch.object(trending_search, "_gh_search", side_effect=responses) as gh:
            out = trending_search.ai_search(_FakeStorage(), "nas")
        self.assertTrue(out["ok"])
        self.assertEqual(len(out["items"]), 3)
        self.assertIn("回退", out["plan"]["note"])
        # 第二次尝试不再带 language:/stars: 限定
        self.assertEqual(gh.call_args_list[1].args[0], ["nas"])

    def test_422_twice_reports_error(self):
        """回退两次都 422：如实报错，不假装成功。"""
        with mock.patch.object(trending_search, "llm_config", return_value={"api_key": "k", "base_url": "u"}), \
             mock.patch("vigil.reports.llm_call",
                               return_value=(json.dumps({"q": "x", "note": ""}), None)), \
             mock.patch.object(trending_search, "_gh_search", side_effect=self._http422()):
            out = trending_search.ai_search(_FakeStorage(), "x")
        self.assertFalse(out["ok"])
        self.assertIn("回退", out["error"])

    def test_empty_query(self):
        out = trending_search.ai_search(_FakeStorage(), "  ")
        self.assertFalse(out["ok"])
        self.assertEqual(out["items"], [])


if __name__ == "__main__":
    unittest.main()
