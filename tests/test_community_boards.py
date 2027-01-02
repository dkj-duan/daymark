"""社区榜单、讨论与收件箱的离线契约。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import URLError

from vigil import community_boards as community
from vigil.api import Api, ApiError
from vigil.storage import Storage


HN = "https://hacker-news.firebaseio.com/v0"
HF = "https://huggingface.co"
ISSUES = "https://api.github.com/repos/alice/widget/issues"
ISSUE_LIST = f"{ISSUES}?state=all&sort=comments&direction=desc&per_page=10"
SUMMARY = "## 社区真实口碑\n运行流畅。\n## 常见槽点与避坑\n需要 Linux。\n## 适合谁 / 竞品对比\n适合开发者。"
ITEM_FIELDS = {
    "id", "source", "title", "url", "discuss_url", "author", "score",
    "comments_count", "tags", "summary", "created_at", "github_repo",
}


def fixture(rows):
    return Mock(side_effect=rows.__getitem__)


def offline(*args, **kwargs):
    raise URLError("offline fixture")


class CommunityBoardsTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.storage = Storage(str(Path(directory.name) / "vigil.db"))
        self.addCleanup(self.storage.close)
        network = patch.object(community.urllib.request, "urlopen", side_effect=AssertionError("unexpected network"))
        network.start()
        self.addCleanup(network.stop)
        self.day = "2026-05-10"
        self.story = {
            "id": 1, "title": "Show HN: Widget &amp; friends", "by": "alice",
            "url": "https://github.com/alice/widget.git?tab=readme",
            "text": "<p>Local first</p><p>and fast</p>", "score": 120, "descendants": 14,
            "time": 1778371200, "kids": [2, 3, 4],
        }

    def test_hn_top_and_show_cache_and_limit(self):
        fetcher = fixture({
            f"{HN}/topstories.json": list(range(1, 31)),
            f"{HN}/showstories.json": [30, 1],
            **{f"{HN}/item/{i}.json": {"title": f"Story {i}", "by": "dev"} for i in range(1, 31)},
            f"{HN}/item/1.json": self.story,
        })
        top = community.get_community_board(self.storage, "hn_top", self.day, fetcher=fetcher)
        self.assertEqual(fetcher.call_count, 26)
        self.assertEqual(len(top["items"]), 25)
        self.assertEqual(set(top["items"][0]), ITEM_FIELDS)
        self.assertEqual(top["items"][0], {
            "id": "1", "source": "hn_top", "title": "Show HN: Widget & friends", "url": self.story["url"],
            "discuss_url": "https://news.ycombinator.com/item?id=1", "author": "alice", "score": 120,
            "comments_count": 14, "tags": [], "summary": "Local first\nand fast",
            "created_at": "2026-05-10T00:00:00+00:00", "github_repo": "alice/widget",
        })
        show = community.get_community_board(self.storage, "hn_show", self.day, fetcher=fetcher)
        self.assertEqual([item["id"] for item in show["items"]], ["30", "1"])
        self.assertEqual(show["items"][0]["url"], show["items"][0]["discuss_url"])
        self.assertEqual(show["items"][0]["github_repo"], "")
        self.assertEqual(show["items"][1]["source"], "hn_show")
        self.assertEqual(community.get_community_board(self.storage, "hn_top", self.day, fetcher=offline), top)
        self.assertEqual(community.get_community_board(self.storage, "hn_show", self.day, fetcher=offline), show)
        refreshed = community.get_community_board(
            self.storage, "hn_top", self.day, refresh=True, fetcher=fixture({f"{HN}/topstories.json": []}),
        )
        self.assertEqual(refreshed["items"], [])

    def test_hugging_face_normalization_cache_and_repo_links(self):
        papers_url = f"{HF}/api/daily_papers"
        spaces_url = f"{HF}/api/spaces?sort=trendingScore&direction=-1&limit=25"
        fetcher = fixture({
            papers_url: [{
                "paper": {"id": "2605.01234", "upvotes": 18, "ai_keywords": ["audio", "audio", "local"],
                          "authors": [{"name": "Chen"}], "githubRepo": "https://github.com/alice/widget"},
                "title": "Research paper", "summary": "Abstract", "numComments": 3,
                "publishedAt": "2026-05-09T12:00:00Z",
            }],
            spaces_url: [{
                "id": "alice/demo", "likes": 8, "trendingScore": 15, "tags": ["gradio"], "private": False,
                "createdAt": "2026-05-07T12:00:00Z", "githubRepo": "https://github.com.example.net/false/repo",
            }],
        })
        papers = community.get_community_board(self.storage, "hf_papers", self.day, fetcher=fetcher)
        paper, = papers["items"]
        self.assertEqual(set(paper), ITEM_FIELDS)
        self.assertEqual((paper["author"], paper["summary"], paper["score"], paper["comments_count"]),
                         ("Chen", "Abstract", 18, 3))
        self.assertEqual(paper["tags"], ["audio", "local"])
        self.assertEqual(paper["github_repo"], "alice/widget")
        self.assertEqual(paper["discuss_url"], f"{HF}/papers/2605.01234#community")
        spaces = community.get_community_board(self.storage, "hf_spaces", self.day, fetcher=fetcher)
        space, = spaces["items"]
        self.assertEqual(set(space), ITEM_FIELDS)
        self.assertEqual((space["title"], space["author"], space["score"]), ("alice/demo", "alice", 8))
        self.assertEqual(space["discuss_url"], f"{HF}/spaces/alice/demo/discussions")
        self.assertEqual(space["github_repo"], "")
        for source, result in (("hf_papers", papers), ("hf_spaces", spaces)):
            self.assertEqual(community.get_community_board(self.storage, source, self.day, fetcher=offline), result)
            self.assertEqual(self.storage.gh_trending_get(f"comm|{self.day}|{source}")["items"], result["items"])

    def test_offline_prefers_same_day_then_latest_matching_community_snapshot(self):
        self.storage.gh_trending_set("2026-05-09|hn_top", {"items": [{"title": "Other namespace"}]})
        self.storage.gh_trending_set("comm|2026-05-09|hn_top", {"items": [{"title": "Yesterday"}]})
        self.storage.gh_trending_set("comm|2026-05-10|hn_show", {"items": [{"title": "Other board"}]})
        self.storage.gh_trending_set("comm|2026-05-11|hn_top", {"items": [{"title": "Future"}]})
        result = community.get_community_board(self.storage, "hn_top", self.day, fetcher=offline)
        self.assertTrue(result["ok"])
        self.assertTrue(result["stale"])
        self.assertIn("offline fixture", result["stale_error"])
        self.assertEqual(result["stale_date"], "2026-05-09")
        self.assertEqual(result["items"], [{"title": "Yesterday"}])
        self.assertIsNone(self.storage.gh_trending_get("comm|2026-05-10|hn_top"))
        same_day = community.get_community_board(
            self.storage, "hn_show", self.day, fetcher=offline, refresh=True,
        )
        self.assertEqual(same_day["stale_date"], self.day)
        self.assertEqual(same_day["items"], [{"title": "Other board"}])
        missing = community.get_community_board(self.storage, "hf_spaces", self.day, fetcher=offline)
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["items"], [])
        self.assertEqual([row["key"] for row in self.storage.gh_trending_recent()], ["2026-05-09|hn_top"])
        self.assertEqual([row["key"] for row in self.storage.gh_trending_history_rows()], ["2026-05-09|hn_top"])

    def test_hn_discussion_hierarchy_and_ttl_cache(self):
        fetcher = fixture({
            f"{HN}/item/1.json": {**self.story, "url": "https://example.org/widget"},
            f"{HN}/item/2.json": {"by": "bob", "text": "Fast &amp; <em>simple</em><p>Easy setup", "score": 19, "kids": [5]},
            f"{HN}/item/3.json": {"by": "removed", "text": "skip this", "deleted": True},
            f"{HN}/item/4.json": {"by": "carol", "text": "Linux only."},
            f"{HN}/item/5.json": {"by": "alice", "text": "<p>Thanks!</p><script>hidden()</script>"},
        })
        llm = Mock(return_value=(SUMMARY, None))

        def summarize(**kwargs):
            return community.summarize_community_discussion(
                self.storage, source="hn_top", item_id="1", **kwargs,
            )

        result = summarize(fetcher=fetcher, llm_fn=llm)
        self.assertEqual(result["summary"], SUMMARY)
        self.assertEqual(result["comments_used"], 3)
        self.assertFalse(result["cached"])
        first, reply, last = result["raw_comments"]
        self.assertEqual((first["text"], first["author"], first["score"]), ("Fast & simple\nEasy setup", "bob", 19))
        self.assertEqual((reply["text"], reply["depth"], reply["parent_id"]), ("Thanks!", 1, "2"))
        self.assertIsNone(last["score"])
        messages, _ = llm.call_args.args
        self.assertIn("## 常见槽点与避坑", messages[0]["content"])
        self.assertIn("Linux only.", messages[1]["content"])
        cached = summarize(fetcher=offline, llm_fn=llm)
        self.assertTrue(cached["cached"])
        llm.assert_called_once()
        stamp = self.storage.gh_trending_get("comm_ai|hn_top|1")["fetched_at"]
        with patch.object(community.time, "time_ns", return_value=(stamp + 86_400_000) * 1_000_000):
            self.assertFalse(summarize(fetcher=fetcher, llm_fn=llm)["cached"])
        self.assertEqual(llm.call_count, 2)

    def test_github_issues_replies_and_no_ai_key(self):
        fetcher = fixture({
            ISSUE_LIST: [
                {"number": 5, "title": "Fix", "pull_request": {}},
                {"number": 4, "title": "Slow setup", "body": "Installing takes ten minutes.",
                 "user": {"login": "bob"}, "comments": 20, "state": "open",
                 "html_url": "https://github.com/alice/widget/issues/4"},
            ],
            f"{ISSUES}/4/comments?per_page=30": [
                {"id": 11, "body": "Low reaction", "reactions": {"total_count": 1}},
                {"id": 12, "body": "Workaround", "reactions": {"total_count": 12}, "user": {"login": "dev"}},
            ],
        })
        with (
            patch.object(community, "llm_config", return_value={}) as config,
            patch.object(community.reports, "llm_call") as llm,
        ):
            preview = community.summarize_community_discussion(
                self.storage, source="github", url="https://github.com/alice/widget", fetcher=fetcher,
            )
        config.assert_called_once_with(self.storage, "github")
        llm.assert_not_called()
        self.assertTrue(preview["no_ai_key"])
        self.assertIn("设置", preview["warning"])
        self.assertEqual(preview["summary"], "")
        issue, most_reacted, other = preview["raw_comments"]
        self.assertEqual((issue["title"], issue["replies"], issue["author"]), ("Slow setup", 20, "bob"))
        self.assertEqual((most_reacted["text"], most_reacted["score"], most_reacted["parent_id"]),
                         ("Workaround", 12, "alice/widget#4"))
        self.assertEqual(other["text"], "Low reaction")
        self.assertIsNone(self.storage.gh_trending_get("comm_ai|github|alice/widget"))
        llm = Mock(return_value=(SUMMARY, None))
        result = community.summarize_community_discussion(
            self.storage, source="github", repo="alice/widget", fetcher=fetcher, llm_fn=llm,
        )
        self.assertEqual(result["summary"], SUMMARY)
        cached = community.summarize_community_discussion(
            self.storage, source="github", repo="alice/widget", fetcher=offline, llm_fn=llm,
        )
        self.assertTrue(cached["cached"])
        llm.assert_called_once()

    def test_hf_digest_uses_abstract_and_linked_issues(self):
        fetcher = fixture({
            f"{HF}/api/papers/2605.01234": {
                "id": "2605.01234", "title": "Research paper", "summary": "Paper abstract",
                "upvotes": 42, "ai_keywords": ["audio"], "githubRepo": "https://github.com/alice/widget",
            },
            ISSUE_LIST: [{"number": 4, "title": "Missing audio sample", "body": "Cannot reproduce"}],
            f"{HF}/api/spaces/alice/demo": {
                "id": "alice/demo", "likes": 21, "tags": ["gradio"], "cardData": {"short_description": "Demo"},
            },
        })
        llm = Mock(return_value=(SUMMARY, None))
        paper = community.summarize_community_discussion(
            self.storage, source="hf_papers", item_id="2605.01234", fetcher=fetcher, llm_fn=llm,
        )
        self.assertEqual(paper["comments_used"], 1)
        prompt = llm.call_args.args[0][1]["content"]
        for text in ("Paper abstract", "Missing audio sample", "audio", "42"):
            self.assertIn(text, prompt)
        space = community.summarize_community_discussion(
            self.storage, source="hf_spaces", item_id="alice/demo", fetcher=fetcher, llm_fn=llm,
        )
        self.assertEqual(space["comments_used"], 0)
        self.assertIn("条目资料", space["warning"])
        self.assertTrue(community.summarize_community_discussion(
            self.storage, source="hf_spaces", item_id="alice/demo", fetcher=offline, llm_fn=llm,
        )["cached"])

    def test_rest_boards_discuss_summary_and_to_inbox(self):
        api = Api(self.storage, None, None)
        self.addCleanup(api._media_tasks.shutdown)
        fetcher = fixture({
            f"{HN}/showstories.json": [1],
            f"{HN}/item/1.json": {**self.story, "kids": [2], "url": "https://example.org/widget"},
            f"{HN}/item/2.json": {"by": "bob", "text": "Runs well"},
        })
        with (
            patch.object(community, "_fetch_json", side_effect=lambda url, *args, **kwargs: fetcher(url)),
            patch.object(community, "llm_config", return_value={}),
        ):
            status, board = api.handle("GET", "/api/community/boards",
                                       {"source": ["hn_show"], "date": [self.day], "refresh": ["0"]}, {})
            self.assertEqual(status, 200)
            self.assertEqual(board["date"], self.day)
            self.assertEqual(len(board["sources"]), 4)
            item, = board["items"]
            status, digest = api.handle("POST", "/api/community/discuss-summary", {}, {
                "source": item["source"], "item_id": item["id"], "refresh": False,
            })
            self.assertEqual(status, 200)
            self.assertTrue(digest["no_ai_key"])
            self.assertEqual(digest["raw_comments"][0]["text"], "Runs well")
            status, capture = api.handle("POST", "/api/community/to-inbox", {}, item)
            self.assertEqual(status, 201)
        row = self.storage.get_inbox_item(capture["item"]["id"])
        self.assertEqual((row["source"], row["source_ref"], row["state"]), ("community", item["url"], "pending"))
        self.assertIn(item["discuss_url"], row["body"])
        self.assertIn(item["summary"], row["body"])
        for method, endpoint, query, body in (
            ("GET", "boards", {"source": ["bad"]}, {}),
            ("GET", "boards", {"date": ["2026-02-30"]}, {}),
            ("POST", "discuss-summary", {}, {"source": "hn_top", "item_id": "../api"}),
            ("POST", "to-inbox", {}, {"source": "hn_top"}),
        ):
            with self.subTest(endpoint=endpoint), self.assertRaises(ApiError) as error:
                api.handle(method, f"/api/community/{endpoint}", query, body)
            self.assertEqual(error.exception.status, 400)
