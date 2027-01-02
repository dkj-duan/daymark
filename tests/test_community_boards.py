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
ALGOLIA = "https://hn.algolia.com/api/v1/items"
HF = "https://huggingface.co"
ISSUES = "https://api.github.com/repos/alice/widget/issues"
ISSUE_LIST = f"{ISSUES}?state=all&sort=comments&direction=desc&per_page=10"
SUMMARY = "## 社区真实口碑\n运行流畅。\n## 常见槽点与避坑\n需要 Linux。\n## 适合谁 / 竞品对比\n适合开发者。"
ITEM_FIELDS = {
    "id", "source", "title", "url", "discuss_url", "author", "score",
    "comments_count", "tags", "summary", "created_at", "github_repo",
}
DISCUSSION_FIELDS = {
    "ok", "source", "item_id", "repo", "title", "author", "score", "created_at", "comments_count",
    "url", "discuss_url", "context", "comments", "cached", "warning",
}
COMMENT_FIELDS = {
    "id", "source", "parent_id", "depth", "author", "score", "replies", "created_at", "title", "text", "url",
}


def fixture(rows):
    return Mock(side_effect=rows.__getitem__)


def offline(*args, **kwargs):
    raise URLError("offline fixture")


def algolia_comment(item_id, text="Comment", *, children=(), **fields):
    return {
        "id": item_id, "author": "bob", "created_at": "2026-05-10T01:01:13Z",
        "text": text, "children": list(children), **fields,
    }


def algolia_story(*children, title="A <i>story</i>"):
    return {
        "id": 1, "title": title, "author": "alice", "points": 20, "created_at_i": 1778371200,
        "url": "https://github.com/alice/widget", "text": "<p>First line</p><p>Second line</p>",
        "children": list(children),
    }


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

    def test_discussion_algolia_tree_order_depth_metadata_and_safe_text(self):
        deep = algolia_comment(6, "Below the depth limit")
        chain = algolia_comment(3, "Level one", children=[
            algolia_comment(4, "Level two", children=[algolia_comment(5, "Level three", children=[deep])]),
        ])
        fetcher = fixture({f"{ALGOLIA}/1": algolia_story(
            algolia_comment(2, "<p>First &amp; second</p><script>hidden()</script><p>Third</p>",
                            points=12, author="alice", children=[chain]),
            algolia_comment(7, "Deleted content", deleted=True, children=[algolia_comment(8, "Kept reply")]),
            algolia_comment(9, "<p></p>"),
            algolia_comment(10, "Last"),
        )})
        with (
            patch.object(community, "llm_config", side_effect=AssertionError("no AI configuration needed")),
            patch.object(community.reports, "llm_call", side_effect=AssertionError("reader called the LLM")),
        ):
            result = community.get_community_discussion(self.storage, source="hn_top", item_id="1", fetcher=fetcher)
        fetcher.assert_called_once_with(f"{ALGOLIA}/1")
        self.assertEqual(set(result), DISCUSSION_FIELDS)
        self.assertTrue(result["ok"])
        self.assertFalse(result["cached"])
        self.assertEqual((result["title"], result["author"], result["score"]), ("A story", "alice", 20))
        self.assertEqual(result["repo"], "alice/widget")
        self.assertEqual(result["created_at"], "2026-05-10T00:00:00+00:00")
        self.assertEqual(result["context"], "First line\nSecond line")
        self.assertEqual(result["discuss_url"], "https://news.ycombinator.com/item?id=1")
        self.assertEqual(result["comments_count"], 7)
        self.assertEqual(
            [(row["id"], row["parent_id"], row["depth"]) for row in result["comments"]],
            [("2", "1", 0), ("3", "2", 1), ("4", "3", 2), ("5", "4", 3), ("8", "1", 0), ("10", "1", 0)],
        )
        first = result["comments"][0]
        self.assertEqual(set(first), COMMENT_FIELDS)
        self.assertEqual((first["text"], first["score"], first["replies"]), ("First & second\nThird", 12, 1))
        self.assertEqual(first["created_at"], "2026-05-10T01:01:13Z")

    def test_discussion_algolia_result_cap_preserves_total(self):
        data = algolia_story(*(algolia_comment(i) for i in range(2, 66)))
        result = community.get_community_discussion(
            self.storage, source="hn_show", item_id="1", fetcher=fixture({f"{ALGOLIA}/1": data}),
        )
        self.assertEqual(result["comments_count"], 64)
        self.assertEqual([row["id"] for row in result["comments"]], [str(i) for i in range(2, 52)])

    def test_discussion_falls_back_to_firebase(self):
        firebase = {
            f"{HN}/item/1.json": {**self.story, "kids": [2]},
            f"{HN}/item/2.json": {"by": "bob", "time": 1778371200, "text": "<i>Useful</i>", "kids": [3]},
            f"{HN}/item/3.json": {"by": "carol", "text": "Confirmed."},
        }
        for invalid in (KeyError("fixture"), URLError("offline"), {"id": 1, "title": "No children"}):
            def get(url):
                if url == f"{ALGOLIA}/1":
                    if isinstance(invalid, Exception):
                        raise invalid
                    return invalid
                return firebase[url]

            with self.subTest(invalid=invalid), self.assertLogs(community.log, level="WARNING") as logs:
                result = community.get_community_discussion(
                    self.storage, source="hn_show", item_id="1", fetcher=get, refresh=True,
                )
            self.assertIn("Firebase", logs.output[0])
            self.assertTrue(result["ok"])
            self.assertEqual(result["author"], "alice")
            self.assertEqual(result["comments_count"], 14)
            self.assertEqual([row["text"] for row in result["comments"]], ["Useful", "Confirmed."])
            self.assertEqual(result["comments"][1]["depth"], 1)
            self.assertIn("Firebase", result["warning"])

    def test_discussion_both_hn_providers_fail_with_retryable_payload(self):
        with self.assertLogs(community.log, level="WARNING"):
            result = community.get_community_discussion(
                self.storage, source="hn_top", item_id="1", title="Offline story", fetcher=offline,
            )
        self.assertFalse(result["ok"])
        self.assertEqual(result["title"], "Offline story")
        self.assertEqual(result["discuss_url"], "https://news.ycombinator.com/item?id=1")
        self.assertEqual(result["comments"], [])
        self.assertIsNone(self.storage.gh_trending_get("comm_disc|hn_top|1"))

    def test_discussion_cache_hit_expiry_and_forced_refresh(self):
        key = "comm_disc|hn_top|1"
        first = fixture({f"{ALGOLIA}/1": algolia_story()})
        result = community.get_community_discussion(self.storage, source="hn_top", item_id="1", fetcher=first)
        stamp = self.storage.gh_trending_get(key)["fetched_at"]
        with patch.object(community.time, "time_ns", return_value=(stamp + 599_999) * 1_000_000):
            hit = community.get_community_discussion(self.storage, source="hn_top", item_id="1", fetcher=offline)
        self.assertTrue(hit["cached"])
        self.assertEqual(set(hit), DISCUSSION_FIELDS)
        self.assertEqual(hit["title"], result["title"])
        second = fixture({f"{ALGOLIA}/1": algolia_story(title="Expired")})
        with patch.object(community.time, "time_ns", return_value=(stamp + 600_000) * 1_000_000):
            expired = community.get_community_discussion(self.storage, source="hn_top", item_id="1", fetcher=second)
        self.assertFalse(expired["cached"])
        self.assertEqual(expired["title"], "Expired")
        forced = community.get_community_discussion(
            self.storage, source="hn_top", item_id="1", refresh=True, fetcher=first,
        )
        self.assertFalse(forced["cached"])
        self.assertEqual(forced["title"], result["title"])
        self.assertEqual(self.storage.gh_trending_recent(), [])
        self.assertEqual(self.storage.gh_trending_history_rows(), [])

    def test_discussion_hf_context_and_github_replies(self):
        fetcher = fixture({
            f"{HF}/api/papers/2605.01234": {
                "id": "2605.01234", "title": "Research paper", "summary": "Paper abstract",
                "upvotes": 42, "githubRepo": "https://github.com/alice/widget",
            },
            f"{HF}/api/spaces/alice/demo": {
                "id": "alice/demo", "cardData": {"short_description": "App demo"},
            },
            ISSUE_LIST: [{"number": 4, "title": "Setup fails", "body": "On Linux.", "comments": 18,
                          "created_at": "2026-05-09T12:00:00Z", "user": {"login": "alice"}}],
            f"{ISSUES}/4/comments?per_page=30": [
                {"id": 5, "body": "Use Python 3.11.", "reactions": {"total_count": 12}, "user": {"login": "bob"},
                 "created_at": "2026-05-10T15:10:00Z"},
            ],
        })
        paper = community.get_community_discussion(
            self.storage, source="hf_papers", item_id="2605.01234", fetcher=fetcher,
        )
        self.assertTrue(paper["ok"])
        self.assertEqual((paper["context"], paper["score"], paper["repo"]), ("Paper abstract", 42, "alice/widget"))
        self.assertEqual(paper["discuss_url"], f"{HF}/papers/2605.01234#community")
        self.assertIn("Hugging Face", paper["warning"])
        issue, reply = paper["comments"]
        self.assertEqual(set(issue), COMMENT_FIELDS)
        self.assertEqual(set(reply), COMMENT_FIELDS)
        self.assertEqual((issue["title"], issue["replies"], issue["created_at"]), ("Setup fails", 18, "2026-05-09T12:00:00Z"))
        self.assertEqual((reply["parent_id"], reply["depth"], reply["score"]), (issue["id"], 1, 12))
        space = community.get_community_discussion(
            self.storage, source="hf_spaces", item_id="alice/demo", fetcher=fetcher,
        )
        self.assertTrue(space["ok"])
        self.assertEqual(space["context"], "App demo")
        self.assertEqual(space["comments"], [])
        self.assertIn("浏览器", space["warning"])
        github = community.get_community_discussion(
            self.storage, source="github", repo="alice/widget", fetcher=fetcher,
        )
        self.assertEqual(github["comments"], paper["comments"])
        self.assertEqual(github["discuss_url"], "https://github.com/alice/widget/issues")
        self.assertIsNotNone(self.storage.gh_trending_get("comm_disc|github|alice/widget"))

    def test_rest_discussion_validation_response_and_refresh(self):
        api = Api(self.storage, None, None)
        self.addCleanup(api._media_tasks.shutdown)
        path = "/api/community/discussion"
        query = {"source": ["hn_top"], "item_id": ["1"], "title": ["Fallback"], "refresh": ["0"]}
        with patch.object(community, "_fetch_json", return_value=algolia_story(algolia_comment(2))) as fetch:
            status, result = api.handle("GET", path, query, {})
            self.assertEqual(status, 200)
            self.assertEqual(set(result), DISCUSSION_FIELDS)
            self.assertEqual(set(result["comments"][0]), COMMENT_FIELDS)
            self.assertTrue(api.handle("GET", path, query, {})[1]["cached"])
            fetch.assert_called_once_with(f"{ALGOLIA}/1", None)
            status, refreshed = api.handle("GET", path, {**query, "refresh": ["1"]}, {})
            self.assertEqual(status, 200)
            self.assertFalse(refreshed["cached"])
            self.assertEqual(fetch.call_count, 2)
        for params in ({}, {"source": ["unknown"], "item_id": ["1"]}, {**query, "item_id": ["../1"]}):
            with self.subTest(params=params), self.assertRaises(ApiError) as error:
                api.handle("GET", path, params, {})
            self.assertEqual(error.exception.status, 400)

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
