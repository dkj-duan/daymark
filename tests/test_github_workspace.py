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

    def read(self, view, **fields):
        query = {key: [str(value)] for key, value in {**IDENTITY, **fields}.items()}
        return self.api.handle("GET", ROOT + view, query, {})[1]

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

    def test_extended_workspace_apis_and_safety_guards(self):
        import base64
        from vigil import trending_extra

        def ext_github(token, method, endpoint, payload=None, **kwargs):
            self.calls.append((method, endpoint, payload, kwargs))
            if endpoint == "/user":
                return {"login": "tester"}, {"X-OAuth-Scopes": self.scope}
            if endpoint.startswith("/user/repos?"):
                return [
                    dict(REPO, default_branch="main"),
                    dict(REPO, id=99, name="team-repo", owner={"login": "org1"}, permissions={"push": True, "admin": True}),
                ], {}
            if method == "POST" and endpoint == "/user/repos":
                return {**REPO, "name": payload["name"], "private": payload["private"], "topics": []}, {}
            if endpoint == "/repos/tester/project":
                if method == "PATCH":
                    self.remote.update(payload or {})
                return {**self.remote, "default_branch": "main"}, {}
            if endpoint == "/repos/tester/project/topics":
                return {"names": payload["names"]}, {}
            if endpoint == "/repos/org1/team-repo":
                return {**REPO, "id": 99, "name": "team-repo", "owner": {"login": "org1"}, "default_branch": "main"}, {}
            if endpoint.startswith("/search/issues?"):
                return {
                    "total_count": 1,
                    "items": [{
                        "number": 11, "title": "Search hit", "state": "open",
                        "repository_url": "https://api.github.com/repos/tester/project",
                        "user": {"login": "alice"}, "updated_at": "2026-12-25T01:00:00Z",
                    }],
                }, {}
            suffix = endpoint.removeprefix("/repos/tester/project")
            if suffix.startswith("/contents"):
                if method == "GET":
                    if "README.md" in suffix:
                        return {
                            "type": "file", "name": "README.md", "path": "README.md",
                            "sha": "a" * 40, "size": 5, "encoding": "base64",
                            "content": base64.b64encode(b"hello").decode(),
                        }, {}
                    return [{"name": "README.md", "path": "README.md", "type": "file", "size": 5, "sha": "a" * 40}], {}
                if method == "PUT":
                    return {"content": {"path": suffix.removeprefix("/contents/"), "sha": "b" * 40},
                            "commit": {"sha": SHA}}, {}
                if method == "DELETE":
                    return {}, {}
            if suffix.startswith("/git/ref/heads/"):
                return {"object": {"sha": SHA}}, {}
            if suffix == "/git/refs":
                return {"object": {"sha": SHA}}, {}
            if suffix.startswith("/git/refs/heads/") and method == "DELETE":
                return {}, {}
            if suffix.startswith("/commits") and method == "GET":
                if suffix.endswith(SHA):
                    return {"sha": SHA, "commit": {"message": "Feat"}, "stats": {"total": 2, "additions": 2, "deletions": 0},
                            "files": [{"filename": "a.py", "status": "modified", "additions": 2, "deletions": 0, "patch": "+hi"}]}, {}
                return [{"sha": SHA, "commit": {"message": "Feat"}}], {}
            if suffix == "/pulls" and method == "POST":
                return {**PULL, "number": 12, "title": payload["title"], "head": {"ref": payload["head"], "sha": SHA}}, {}
            if suffix == "/pulls/6":
                if method == "PATCH":
                    return {**PULL, **payload}, {}
                return {**PULL, "head": {"ref": "feat/x", "sha": SHA, "repo": {"id": 7}}}, {}
            if suffix == "/pulls/6/update-branch":
                return {"message": "Updating pull request branch."}, {}
            if suffix == "/pulls/6/merge":
                return {"merged": True, "sha": "3" * 40}, {}
            if suffix == "/pulls/6/comments" and method == "POST":
                return {"id": 44, "body": payload["body"], "path": payload["path"], "line": payload["line"]}, {}
            if suffix.startswith("/issues/comments/"):
                if method == "DELETE":
                    return {}, {}
                if suffix.endswith("/reactions"):
                    return {"id": 55}, {}
                return {"id": 1, "body": payload["body"]}, {}
            if suffix == "/issues" and method == "POST":
                return {"number": 21, "title": payload["title"], "body": payload["body"], "state": "open",
                        "html_url": "https://github.com/tester/project/issues/21"}, {}
            if suffix.startswith("/labels"):
                if method == "DELETE":
                    return {}, {}
                return {"name": payload.get("name") or payload.get("new_name"), "color": payload.get("color", "0969da"),
                        "description": payload.get("description", "")}, {}
            if suffix.startswith("/milestones"):
                if method == "GET":
                    return [{"number": 1, "title": "v1", "state": "open", "open_issues": 1, "closed_issues": 2}], {}
                if method == "DELETE":
                    return {}, {}
                return {"number": 1, "title": payload.get("title", "v1"), "state": payload.get("state", "open")}, {}
            if suffix == "/releases/generate-notes":
                return {"name": "v2.0", "body": "## What's Changed"}, {}
            if suffix == "/releases/8":
                if method == "DELETE":
                    return {}, {}
                if method == "PATCH":
                    self.release.update(payload)
                return dict(self.release), {}
            if suffix.startswith("/releases/assets/"):
                return {}, {}
            if kwargs.get("url_override", "").startswith("https://uploads.github.com/"):
                return {"id": 900, "name": "app.txt", "size": len(kwargs["raw_body"]),
                        "download_count": 0, "content_type": "text/plain",
                        "browser_download_url": "https://example.invalid/app.txt"}, {}
            if suffix.startswith("/actions/workflows") and method == "GET":
                return {"workflows": [{"id": 1, "name": "CI", "path": ".github/workflows/ci.yml", "state": "active"}]}, {}
            if suffix.startswith("/actions/runs") and method == "GET":
                if "/jobs" in suffix:
                    return {"jobs": [{"id": 10, "name": "test", "status": "completed", "conclusion": "failure",
                                      "steps": [{"number": 1, "name": "pytest", "status": "completed", "conclusion": "failure"}]}]}, {}
                return {"workflow_runs": [{"id": 100, "name": "CI", "status": "completed", "conclusion": "failure"}]}, {}
            if suffix.endswith(("/rerun", "/rerun-failed-jobs", "/dispatches")):
                return {}, {}
            if endpoint.startswith("/user/starred/"):
                return {}, {}
            if endpoint == "/repos/octo/demo/forks":
                return {"full_name": "tester/demo", "html_url": "https://github.com/tester/demo", "id": 300}, {}
            if endpoint == "/repos/octo/demo/subscription":
                return {}, {}
            raise AssertionError(f"Unexpected ext request {method} {endpoint} {kwargs}")

        with patch.object(github_repos, "_request", side_effect=ext_github):
            # affiliation & collaborator repo open
            all_repos = self.api.handle("GET", "/api/trending/github/my-repos", {"affiliation": ["all"]}, {})[1]
            self.assertEqual(len(all_repos["items"]), 2)
            # create with templates & update topics
            created = self.api.handle("POST", "/api/trending/github/my-repos", {}, {
                "login": "tester", "name": "new-repo", "private": False,
                "auto_init": True, "gitignore_template": "Python", "license_template": "mit",
            })[1]
            self.assertEqual(created["name"], "new-repo")
            updated = self.api.handle("POST", "/api/trending/github/my-repos/update", {}, {
                "login": "tester", "name": "project", "id": 7, "topics": ["Python", "AI Tool"],
                "has_wiki": False, "has_discussions": True,
            })[1]
            self.assertEqual(updated["topics"], ["python", "ai-tool"])

            # dashboard
            dash = self.api.handle("GET", "/api/trending/github/my-repos/dashboard", {"scope": ["owned"]}, {})[1]
            self.assertEqual(dash["open_issues_total"], 1)
            self.assertEqual(dash["issues"][0]["full_name"], "tester/project")

            # contents + path traversal guard + file save/delete
            self.assertEqual(self.read("contents", path="")["kind"], "dir")
            self.assertEqual(self.read("contents", path="README.md")["content"], "hello")
            with self.assertRaises(ApiError):
                self.read("contents", path="../secret")
            self.assertTrue(self.act("file-save", path="docs/a.md", content="ok", message="add", branch="main")["ok"])
            self.assertTrue(self.act("file-delete", path="docs/a.md", sha="a" * 40, message="del", branch="main")["ok"])

            # note -> file
            note = self.storage.add_note(title="Guide", body="# Hello")
            self.assertTrue(self.act("note-to-file", note_uid=note["uid"], path="docs/guide.md", branch="main")["ok"])

            # commits & branches
            self.assertEqual(self.read("commits", ref="main")["items"][0]["sha"], SHA)
            self.assertEqual(self.read("commit", sha=SHA)["files"][0]["path"], "a.py")
            self.assertTrue(self.act("branch-create", branch="feat/new", base="main")["ok"])
            with self.assertRaises(ApiError):
                self.act("branch-delete", branch="main")
            self.assertTrue(self.act("branch-delete", branch="feat/new")["ok"])

            # PR lifecycle + inline comment + merge delete_branch
            pr = self.act("pull-create", title="New PR", head="feat/x", base="main", body="desc")
            self.assertEqual(pr["number"], 12)
            self.assertEqual(self.act("pull-update", number=6, title="Updated", state="open")["title"], "Updated")
            self.assertTrue(self.act("pull-update-branch", number=6)["ok"])
            self.assertEqual(self.act("pull-inline-comment", number=6, sha=SHA, path="a.py", line=3, body="nit")["line"], 3)
            self.assertTrue(self.act("merge", number=6, sha=SHA, method="squash", delete_branch=True)["branch_deleted"])

            # comments, reactions, labels, milestones
            self.assertEqual(self.act("comment-update", comment_id=1, body="edited")["body"], "edited")
            self.assertTrue(self.act("comment-delete", comment_id=1)["ok"])
            self.assertTrue(self.act("reaction", comment_id=1, content="+1")["ok"])
            self.assertEqual(self.act("label-create", label_name="bug", color="#ff0000")["color"], "ff0000")
            self.assertEqual(self.act("label-update", current_name="bug", label_name="defect", color="00ff00")["name"], "defect")
            self.assertTrue(self.act("label-delete", current_name="defect")["ok"])
            self.assertEqual(self.read("milestones")["items"][0]["title"], "v1")
            self.assertEqual(self.act("milestone-create", title="v2")["title"], "v2")
            self.assertTrue(self.act("milestone-delete", number=1)["ok"])

            # todo -> issue writes back link
            tid = self.storage.add_todo("Ship v2", notes="remember tests")
            issue = self.act("todo-to-issue", todo_id=tid)
            self.assertEqual(issue["number"], 21)
            self.assertIn("issues/21", self.storage.get_todo(tid)["notes"])

            # releases extended + asset upload/delete
            notes = self.act("release-notes-auto", tag="v2.0")
            self.assertIn("What's Changed", notes["body"])
            self.assertEqual(self.act("release-update", number=8, title="v1.0.1", body="fix")["name"], "v1.0.1")
            asset = self.act("release-asset-upload", number=8, filename="app.txt",
                             content_base64=base64.b64encode(b"binary").decode())
            self.assertEqual(asset["id"], 900)
            self.assertTrue(self.act("release-asset-delete", asset_id=900)["ok"])
            self.assertTrue(self.act("release-delete", number=8)["ok"])

            # Actions
            self.assertEqual(self.read("workflows")["workflows"][0]["name"], "CI")
            self.assertEqual(self.read("workflow-jobs", run_id=100)["jobs"][0]["conclusion"], "failure")
            self.assertTrue(self.act("workflow-rerun", run_id=100, failed_only=True)["ok"])
            self.assertTrue(self.act("workflow-dispatch", workflow_id=1, ref="main")["ok"])

            # Trending Star / Fork / Watch
            star_res = trending_extra.github_set_star(self.storage, "octo/demo", True)
            self.assertTrue(star_res["ok"])
            self.assertIn("octo/demo", self.storage.gh_starred_set())
            self.assertTrue(trending_extra.github_set_star(self.storage, "octo/demo", False)["ok"])
            self.assertNotIn("octo/demo", self.storage.gh_starred_set())
            self.assertEqual(trending_extra.github_fork_repo(self.storage, "octo/demo")["full_name"], "tester/demo")
            self.assertTrue(trending_extra.github_watch_repo(self.storage, "octo/demo", True)["subscribed"])

    def test_wave2_tree_image_search_logs_insights_fork_and_stream_upload(self):
        import base64

        png_bytes = b"\x89PNG\r\n\x1a\nfake"

        def wave2_github(token, method, endpoint, payload=None, **kwargs):
            if endpoint == "/user":
                return {"login": "tester"}, {"X-OAuth-Scopes": self.scope}
            if endpoint == "/rate_limit":
                return {"resources": {"core": {"limit": 5000, "remaining": 4888, "reset": 1900000000}}}, {}
            if endpoint == "/repos/tester/project":
                return {**self.remote, "default_branch": "main", "fork": True}, {}
            if endpoint.startswith("/search/issues?"):
                self.assertIn("repo%3Atester%2Fproject", endpoint)
                self.assertIn("panic", endpoint)
                return {"total_count": 1, "items": [ISSUE]}, {"Link": ""}
            suffix = endpoint.removeprefix("/repos/tester/project")
            if suffix.startswith("/git/trees/"):
                return {"tree": [{"type": "blob", "path": "README.md"}, {"type": "blob", "path": "src/app.py"}],
                        "truncated": False}, {}
            if suffix.startswith("/contents/logo.png"):
                return {"type": "file", "name": "logo.png", "path": "logo.png", "sha": "c" * 40,
                        "size": len(png_bytes), "encoding": "base64",
                        "content": base64.b64encode(png_bytes).decode()}, {}
            if suffix.startswith("/compare/"):
                return {"total_commits": 1, "status": "ahead",
                        "commits": [{"sha": SHA, "commit": {"message": "Feat"}}],
                        "files": [{"filename": "a.py", "status": "modified", "additions": 3, "deletions": 1, "patch": "+ok"}]}, {}
            if suffix == "/traffic/views":
                return {"count": 120, "uniques": 40, "views": [{"timestamp": "2026-12-24T00:00:00Z", "count": 10, "uniques": 5}]}, {}
            if suffix == "/traffic/clones":
                return {"count": 15, "uniques": 8, "clones": []}, {}
            if suffix == "/traffic/popular/referrers":
                return [{"referrer": "github.com", "count": 30, "uniques": 12}], {}
            if suffix == "/languages":
                return {"Python": 800, "JavaScript": 200}, {}
            if suffix.startswith("/contributors"):
                return [{"login": "tester", "contributions": 50, "avatar_url": "", "html_url": ""}], {}
            if suffix == "/merge-upstream":
                return {"merge_type": "fast-forward", "message": "Successfully fetched and fast-forwarded."}, {}
            raise AssertionError(f"Unexpected wave2 request {method} {endpoint}")

        def wave2_raw(token, method, path, **kwargs):
            if path.endswith("/actions/jobs/55/logs"):
                lines = "\n".join(f"\x1b[31mline {i}\x1b[0m" for i in range(250))
                return lines.encode("utf-8"), 200, {}
            if path.endswith("/stats/commit_activity"):
                return b"", 202, {}
            if "/stargazers?" in path:
                payload = json.dumps([
                    {"starred_at": "2026-12-28T09:00:00Z", "user": {"login": "fan", "avatar_url": "", "html_url": "https://github.com/fan"}},
                ]).encode("utf-8")
                return payload, 200, {}
            raise AssertionError(f"Unexpected raw request {method} {path}")

        with (
            patch.object(github_repos, "_request", side_effect=wave2_github),
            patch.object(github_repos, "_request_raw", side_effect=wave2_raw),
            patch.object(github_repos, "_stream_upload_asset", return_value={
                "id": 991, "name": "setup.exe", "size": 123, "download_count": 0,
                "content_type": "application/octet-stream", "browser_download_url": "https://example.invalid/setup.exe",
            }) as stream_mock,
        ):
            # Rate limit
            rl = self.api.handle("GET", "/api/trending/github/my-repos/rate-limit", {"refresh": ["1"]}, {})[1]
            self.assertEqual(rl["remaining"], 4888)

            # Full-repo search via Search API
            found = self.read("issues", q="panic")
            self.assertTrue(found["searched"])
            self.assertEqual(found["total"], 1)

            # Compare includes files summary
            cmp_res = self.read("compare", base="main", head="feat/x")
            self.assertEqual(cmp_res["files"][0]["path"], "a.py")

            # Tree & image preview
            self.assertEqual(self.read("tree", ref="main")["paths"], ["README.md", "src/app.py"])
            img = self.read("contents", path="logo.png")
            self.assertTrue(img["is_image"])
            self.assertTrue(img["image_url"].startswith("data:image/png;base64,"))

            # Actions job logs tail & ANSI strip
            logs = self.read("workflow-job-logs", job_id=55)
            self.assertTrue(logs["truncated"])
            self.assertEqual(len(logs["text"].splitlines()), 200)
            self.assertNotIn("\x1b[31m", logs["text"])

            # Insights with 202 computing activity & stargazers
            ins = self.read("insights")
            self.assertEqual(ins["views"]["count"], 120)
            self.assertEqual(ins["languages"][0]["pct"], 80.0)
            self.assertEqual(ins["stargazers"][0]["login"], "fan")
            self.assertTrue(ins["activity_computing"])

            # Fork upstream sync
            sync = self.act("fork-sync", branch="main")
            self.assertEqual(sync["merge_type"], "fast-forward")

            # Streaming local upload + blocked sensitive path guard
            with tempfile.NamedTemporaryFile(delete=False, suffix=".bin") as tmp:
                tmp.write(b"installer-bytes")
                tmp_path = tmp.name
            try:
                asset = self.act("release-asset-upload", number=8, file_path=tmp_path)
                self.assertEqual(asset["id"], 991)
                stream_mock.assert_called_once()
            finally:
                os.unlink(tmp_path)
            with self.assertRaises(ApiError) as blocked:
                self.act("release-asset-upload", number=8, file_path=r"C:\Users\demo\.ssh\id_rsa")
            self.assertEqual(blocked.exception.status, 403)


