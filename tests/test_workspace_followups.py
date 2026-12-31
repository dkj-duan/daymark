"""GitHub 工作台网络失败回归。"""
import http.client
import unittest
from unittest import mock
import urllib.error

from vigil import github_repos, github_workspace_ext, trending
from vigil.api import Api, ApiError
from vigil.storage import Storage


class GithubTimeoutTest(unittest.TestCase):
    def test_workspace_read_timeout_reaches_api_with_retry_hint(self):
        storage = Storage(":memory:")
        self.addCleanup(storage.close)
        storage.set_setting("github", {"token": "fixture"})
        api = Api(storage, None, None)
        for suffix in ("", "/dashboard", "/notifications", "/rate-limit"):
            with self.subTest(suffix=suffix):
                with mock.patch("urllib.request.urlopen", side_effect=urllib.error.URLError(
                        TimeoutError("fixture"))) as opened, self.assertRaises(ApiError) as cm:
                    api.handle("GET", "/api/trending/github/my-repos" + suffix, {"refresh": ["1"]}, {})
                self.assertEqual(cm.exception.status, 502)
                self.assertIn("超时", str(cm.exception))
                self.assertIn("重试", str(cm.exception))
                opened.assert_called_once()
                self.assertEqual(opened.call_args.kwargs["timeout"], 8)

    def test_raw_and_oauth_use_short_timeout(self):
        with mock.patch("urllib.request.urlopen", side_effect=TimeoutError) as opened:
            with self.assertRaisesRegex(github_repos.GithubRepoError, "8 秒.*重试"):
                github_workspace_ext.fetch_recent_stargazers("fixture", "a/b")
            with self.assertRaisesRegex(RuntimeError, "重试"):
                trending.device_auth_start()
        self.assertEqual([c.kwargs["timeout"] for c in opened.call_args_list], [8, 8])

    def test_write_timeout_and_interrupted_read_do_not_replay(self):
        for exc in (TimeoutError(), http.client.IncompleteRead(b"partial")):
            with mock.patch("urllib.request.urlopen", side_effect=exc) as opened, \
                    self.assertRaisesRegex(github_repos.GithubRepoError, "先刷新确认.*重试"):
                github_repos._request("fixture", "POST", "/user/repos", {"name": "x"})
            opened.assert_called_once()
