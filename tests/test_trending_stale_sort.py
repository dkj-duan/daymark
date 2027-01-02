"""Batch 1 单测：收藏 pushed_at 持久化、全局过时项目隐藏阈值配置、AI 找项目 max_stale_months 过滤。"""
import datetime
import os
import shutil
import tempfile
import unittest
from unittest import mock

from vigil.storage import Storage
from vigil import trending_extra, trending_search


class TestTrendingStaleAndSort(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix=".tmp_stale_", dir=os.getcwd())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.storage = Storage(os.path.join(self.tmp, "vigil.db"))
        self.addCleanup(self.storage.close)

    def test_prefs_stale_months_default_and_clamp(self):
        p0 = trending_extra.get_prefs(self.storage)
        self.assertEqual(p0["stale_months"], 12)

        p1 = trending_extra.save_prefs(self.storage, {"stale_months": 6})
        self.assertEqual(p1["stale_months"], 6)

        p2 = trending_extra.save_prefs(self.storage, {"stale_months": 0})
        self.assertEqual(p2["stale_months"], 0)

        p3 = trending_extra.save_prefs(self.storage, {"stale_months": 999})
        self.assertEqual(p3["stale_months"], 60)

    def test_fav_persists_pushed_at(self):
        self.storage.gh_fav_add({
            "repo": "acme/fresh-tool",
            "name": "acme/fresh-tool",
            "desc": "fresh",
            "stars": 1200,
            "lang": "Rust",
            "pushed_at": "2027-01-01",
        })
        got = self.storage.gh_fav_get("acme/fresh-tool")
        self.assertIsNotNone(got)
        self.assertEqual(got["pushed_at"], "2027-01-01")

        updated = self.storage.gh_fav_update_meta("acme/fresh-tool", pushed_at="2027-01-02")
        self.assertEqual(updated["pushed_at"], "2027-01-02")

    def test_ai_search_filters_stale_repos(self):
        today = datetime.date.today()
        recent_day = (today - datetime.timedelta(days=20)).isoformat()
        old_day = (today - datetime.timedelta(days=600)).isoformat()

        fake_raw = {
            "total_count": 2,
            "items": [
                {
                    "full_name": "acme/fresh",
                    "description": "active repo",
                    "stargazers_count": 800,
                    "forks_count": 30,
                    "open_issues_count": 2,
                    "language": "Python",
                    "topics": ["cli"],
                    "html_url": "https://github.com/acme/fresh",
                    "owner": {"avatar_url": ""},
                    "created_at": recent_day,
                    "updated_at": recent_day,
                    "pushed_at": recent_day,
                    "archived": False,
                },
                {
                    "full_name": "legacy/ancient",
                    "description": "stale repo",
                    "stargazers_count": 50000,
                    "forks_count": 3000,
                    "open_issues_count": 500,
                    "language": "Python",
                    "topics": ["cli"],
                    "html_url": "https://github.com/legacy/ancient",
                    "owner": {"avatar_url": ""},
                    "created_at": "2018-01-01",
                    "updated_at": old_day,
                    "pushed_at": old_day,
                    "archived": False,
                },
            ],
        }
        with mock.patch("vigil.trending_search._run_search_call", return_value=(fake_raw, "rest")):
            res = trending_search.ai_search(
                self.storage,
                "python cli",
                mode="balanced",
                rerank=False,
                max_stale_months=12,
            )
        self.assertTrue(res["ok"])
        names = [it["full_name"] for it in res["items"]]
        self.assertEqual(names, ["acme/fresh"])
        self.assertEqual(res["stale_hidden_count"], 1)


if __name__ == "__main__":
    unittest.main()
