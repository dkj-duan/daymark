"""Repository workspace integration with simulated GitHub and model responses."""
import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch

from vigil import git_ops, github_repos, github_workspace, reports
from vigil.api import Api, ApiError
from vigil.storage import Storage


ROOT = "/api/trending/github/my-repos/workspace/"
IDENTITY = {"login": "tester", "name": "project", "id": 7}
SHA = "1" * 40
REPO = {"id": 7, "name": "project", "owner": {"login": "tester"}, "private": True,
        "stargazers_count": 12, "forks_count": 3, "open_issues_count": 2,
        "pushed_at": "2026-12-23T10:00:00Z",
        "permissions": {"push": True}, "has_issues": True}
ISSUE = {"number": 5, "title": "Issue example", "body": "Repro", "state": "open"}
PULL = {"number": 6, "title": "PR example", "state": "open", "head": {"sha": SHA}}
RELEASE = {"id": 8, "tag_name": "v1.0", "target_commitish": "main", "draft": True, "body": "Notes"}


class GithubWorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.addCleanup(self.storage.close)
        self.storage.set_setting("github", {"token": "fixture"})
        self.api = Api(self.storage, None, None)
        self.calls = []
        self.scope = "repo"
        self.remote = dict(REPO)
        self.release = dict(RELEASE)
        self.mock = patch.object(github_repos, "_request", side_effect=self.github)
        self.mock.start()
        self.addCleanup(self.mock.stop)

    def github(self, token, method, endpoint, payload=None):
        self.assertEqual(token, "fixture")
        self.calls.append((method, endpoint, payload))
        if endpoint == "/user":
            return {"login": "tester"}, {"X-OAuth-Scopes": self.scope}
        if endpoint.startswith("/user/repos?"):
            return [self.remote], {}
        repo_path = "/repos/tester/project"
        if endpoint == repo_path:
            return self.remote, {}
        suffix = endpoint.removeprefix(repo_path)
        if suffix == "/readme":
            return {}, {}
        if suffix == "/releases/latest":
            return dict(self.release), {}
        if suffix.startswith("/commits?"):
            return [{"sha": SHA, "commit": {"message": "Add feature"}}], {}
        if suffix.startswith("/pulls?"):
            return [PULL], {}
        if suffix == "/issues/5":
            return {**ISSUE, **(payload or {})}, {}
        if suffix == "/issues/6":
            return {**PULL, "pull_request": {}}, {}
        if suffix == "/pulls/6":
            return PULL, {}
        if method == "GET" and suffix.startswith("/issues?"):
            return [ISSUE, {**PULL, "pull_request": {}}], {"Link": '<page2>; rel="next"'}
        if suffix in ("/releases", "/releases/8"):
            if method != "GET":
                self.release.update(payload)
            return dict(self.release), {}
        if suffix == "/pulls/6/merge":
            return {"merged": True, "sha": "2" * 40}, {}
        if suffix == "/pulls/6/reviews":
            return {"id": 10, "body": payload["body"], "state": payload["event"]}, {}
        if suffix.startswith("/compare/"):
            return {"total_commits": 1, "status": "ahead",
                    "commits": [{"sha": SHA, "commit": {"message": "Add feature"}}]}, {}
        raise AssertionError(f"Unexpected mock GitHub request {method} {endpoint}")

    def read(self, path, **fields):
        query = {key: [str(value)] for key, value in {**IDENTITY, **fields}.items()}
        return self.api.handle("GET", ROOT + path, query, {})[1]

    def act(self, action, **fields):
        return self.api.handle("POST", ROOT + action, {}, {**IDENTITY, **fields})[1]

    def test_issues_filter_pull_requests_and_can_create_linked_todo(self):
        data = self.read("issues")
        self.assertTrue(data["has_next"])
        self.assertEqual([item["number"] for item in data["items"]], [5])
        todo = self.storage.get_todo(self.act("todo", number=5)["id"])
        self.assertIn("https://github.com/tester/project/issues/5", todo["notes"])
        with self.assertRaises(ApiError):
            self.act("issue-update", number=6, state="closed")

    def test_repo_replacement_and_read_only_token_refuse_writes(self):
        self.remote["id"] = 9
        with self.assertRaises(ApiError) as error:
            self.act("issue-update", number=5, state="closed")
        self.assertEqual(error.exception.status, 409)
        self.remote["id"] = 7
        self.scope = ""
        with self.assertRaises(ApiError) as error:
            self.act("issue-update", number=5, state="closed")
        self.assertEqual(error.exception.status, 403)
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))

    def test_compare_quotes_branches_and_release_requires_current_draft(self):
        data = self.read("compare", base="release/old", head="main")
        self.assertEqual(data["commits"][0]["sha"], SHA)
        self.assertIn("/compare/release%2Fold...main?", self.calls[-1][1])
        draft = self.act("release-save", tag="v1.0", target="main", title="Release", body="Draft body")
        self.assertTrue(draft["draft"])
        self.release["body"] = "Changed while preview was open"
        with self.assertRaises(ApiError) as error:
            self.act("release-publish", number=8, revision=draft["revision"])
        self.assertEqual(error.exception.status, 409)
        fresh = self.read("release", number=8)
        self.assertFalse(self.act("release-publish", number=8, revision=fresh["revision"])["draft"])

    def test_merge_passes_head_sha_and_review_rejects_stale_sha(self):
        self.assertTrue(self.act("merge", number=6, sha=SHA, method="squash")["merged"])
        self.assertEqual(self.calls[-1][2], {"sha": SHA, "merge_method": "squash"})
        with self.assertRaises(ApiError) as error:
            self.act("review", number=6, sha="2" * 40, event="COMMENT", body="Check this")
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(self.act("review", number=6, sha=SHA, event="COMMENT", body="Check this")["body"],
                         "Check this")

    def test_private_ai_requires_consent_and_uses_only_selected_context(self):
        with (
            patch.object(reports, "llm_call", return_value=("AI draft", None)) as llm,
            patch("vigil.settings_contract.llm_config", return_value={
                "base_url": "https://model.invalid", "api_key": "model-fixture", "model": "sample",
            }),
        ):
            with self.assertRaises(ApiError) as error:
                self.act("ai", mode="pull", context="selected diff")
            self.assertEqual(error.exception.status, 400)
            llm.assert_not_called()
            response = self.act("ai", mode="pull", context="selected diff", confirm_private=True)
        self.assertEqual(response["markdown"], "AI draft")
        messages = llm.call_args.args[0]
        self.assertEqual(json.loads(messages[1]["content"]),
                         {"repository": "tester/project", "material": "selected diff"})
        self.assertTrue(all(method == "GET" for method, _, _ in self.calls))

    def test_remotes_match_github_push_and_fetch_and_ignore_other_hosts(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(git_ops, "_run_git", return_value=(
            0, "remote.origin.url https://gitee.com/tester/project.git\n"
               "remote.origin.pushurl https://github.com/Tester/Project.git\n"
               "remote.other.url git@github.com:Tester/Other.git\n",
            "",
        )):
            self.assertTrue(os.path.isdir(directory))
            self.assertEqual(git_ops.github_remotes(directory), {"tester/project", "tester/other"})

    def test_overview_counts_and_repo_stats(self):
        listed = self.api.handle("GET", "/api/trending/github/my-repos", {"page": ["1"]}, {})[1]
        self.assertEqual(listed["items"][0]["stars"], 12)
        self.assertEqual(listed["items"][0]["forks"], 3)
        self.assertEqual(listed["items"][0]["pushed_at"], "2026-12-23T10:00:00Z")
        ov = self.read("overview")
        self.assertEqual(ov["issues_count"], 1)
        self.assertTrue(ov["issues_has_next"])
        self.assertEqual(ov["pulls_count"], 1)
        self.assertFalse(ov["pulls_has_next"])
        self.assertEqual(len(ov["commits"]), 1)

    def test_workspace_ai_stream_and_new_modes(self):
        def fake_stream(messages, cfg, *, temperature=None, max_tokens=None, on_delta=None):
            if on_delta:
                on_delta("流式项目洞察", "思考中")
            return "流式项目洞察", "思考中", None

        with (
            patch.object(reports, "llm_call_stream", side_effect=fake_stream),
            patch("vigil.settings_contract.llm_config", return_value={
                "base_url": "https://model.invalid", "api_key": "model-fixture", "model": "sample",
            }),
        ):
            with self.assertRaises(ApiError) as err:
                self.act("ai-stream", mode="overview", context="ctx")
            self.assertEqual(err.exception.status, 400)
            with self.assertRaises(ApiError) as err_q:
                self.act("ai-stream", mode="ask", context="ctx", confirm_private=True)
            self.assertEqual(err_q.exception.status, 400)

            started = self.act("ai-stream", mode="ask", context="ctx",
                               question="最近改动了什么？", confirm_private=True)
            job_id = started["job_id"]
            res = {}
            for _ in range(40):
                res = self.api.handle("GET", "/api/ai/chat/result", {"job_id": [job_id]}, {})[1]
                if res["done"]:
                    break
                time.sleep(0.02)
            self.assertTrue(res.get("done"))
            self.assertEqual(res.get("text"), "流式项目洞察")
            self.assertEqual(res.get("reasoning"), "思考中")
