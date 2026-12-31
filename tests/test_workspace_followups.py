"""GitHub 工作台网络失败、日志降级与静默异常回归。"""
import ast
import http.client
import logging
from pathlib import Path
import sys
import types
import unittest
from unittest import mock
import urllib.error

from vigil import auto_compile, countdowns, github_repos, github_workspace_ext, trending, vigil_logging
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


class FallbackLoggingTest(unittest.TestCase):
    def test_readme_source_changes_logged_without_exposing_token(self):
        with mock.patch.object(trending, "_get_readme_url", side_effect=TimeoutError("private")), \
                mock.patch("urllib.request.urlopen", side_effect=OSError("api unavailable")), \
                self.assertLogs("vigil.trending", level="DEBUG") as captured, \
                self.assertRaisesRegex(OSError, "api unavailable"):
            trending.fetch_readme("a/b", token="private")
        messages = "\n".join(captured.output)
        self.assertIn("原始文件源", messages)
        self.assertIn("CDN", messages)
        self.assertNotIn("private", messages)

    def test_lunar_short_month_fallback_still_converts(self):
        lunar = mock.Mock()
        solar = mock.Mock()
        solar.getYear.return_value, solar.getMonth.return_value, solar.getDay.return_value = 2027, 1, 6
        lunar.fromYmd.side_effect = [ValueError("short month"), mock.Mock(getSolar=lambda: solar)]
        with mock.patch.dict(sys.modules, {"lunar_python": types.SimpleNamespace(Lunar=lunar)}), \
                self.assertLogs("vigil.countdowns", level="DEBUG") as logs:
            self.assertEqual(countdowns.lunar_to_solar(2026, 11, 30).isoformat(), "2027-01-06")
        self.assertIn("2026/11/30", logs.output[0])
        lunar.fromYmd.assert_called_with(2026, 11, 29)

    def test_unreadable_table_logged_without_losing_other_tables(self):
        with mock.patch.object(auto_compile.auto_sql, "list_tables", return_value=["bad", "good"]), \
                mock.patch.object(auto_compile.auto_sql, "describe_table",
                                  side_effect=[OSError(), {"columns": [{"name": "title"}]}]), \
                self.assertLogs(auto_compile.log, level="WARNING") as logs:
            self.assertEqual(auto_compile._schema_digest("fixture"), "- good(title)")
        self.assertIn("bad", logs.output[0])

    def test_log_filter_reports_format_failure_without_original_content(self):
        record = logging.LogRecord("fixture", logging.INFO, "", 0, "private %d", ("oops",), None)
        self.assertTrue(vigil_logging._RedactFilter().filter(record))
        self.assertIn("格式化失败", record.getMessage())
        self.assertNotIn("private", record.getMessage())

    def test_no_silent_broad_exception_control_flow(self):
        root = Path(__file__).resolve().parents[1]
        paths = [root / "desktop.py", root / "vigil.py", *(root / "vigil").rglob("*.py")]
        violations = []
        for path in paths:
            source = path.read_text(encoding="utf-8-sig")
            if "except Exception" not in source:
                continue
            for node in ast.walk(ast.parse(source, filename=str(path))):
                if (isinstance(node, ast.ExceptHandler) and isinstance(node.type, ast.Name)
                        and node.type.id == "Exception"
                        and isinstance(node.body[0], (ast.Pass, ast.Continue, ast.Break))):
                    violations.append(f"{path.relative_to(root)}:{node.lineno}")
        self.assertEqual(violations, [])
