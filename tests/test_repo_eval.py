"""开源项目评测、沙箱边界与 REST 路由。"""
from __future__ import annotations

import io
import json
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

from vigil import repo_evaluator as evaluator
from vigil.api import Api, ApiError
from vigil.app import Handler
from vigil.storage import Storage
from vigil.tools import repo_eval_sandbox as sandbox


class RepoEvalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = Storage(str(Path(self.tmp.name) / "vigil.db"))
        self.addCleanup(self.storage.close)
        self.notifier = mock.Mock()
        with mock.patch.object(Api, "_mobile_bridge"):
            self.api = Api(self.storage, None, self.notifier)
        self.urlopen = self.patch(mock.patch.object(
            evaluator.urllib.request, "urlopen", side_effect=self.github_response))
        self.readme = self.patch(mock.patch.object(
            evaluator.trending, "fetch_readme", return_value="Install with Docker\nSQLite storage\nSupports Windows"))
        self.llm_config = self.patch(mock.patch.object(evaluator, "llm_config", return_value={}))
        self.llm_call = self.patch(mock.patch.object(evaluator.reports, "llm_call"))

    def patch(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def github_response(self, request, *, timeout):
        self.assertLessEqual(timeout, 8)
        url = urlsplit(request.full_url)
        self.assertEqual(url.netloc, "api.github.com")
        suffix = url.path.removeprefix("/repos/test-owner/repo")
        if suffix == "/contents/Dockerfile":
            self.assertEqual(request.get_header("Accept"), "application/vnd.github.raw+json")
            return io.BytesIO(b"FROM python:3.11-alpine\n")
        if suffix == "/contents/package.json":
            response = io.BytesIO(b'{"scripts":{"dev":"node index.js"},"dependencies":{"dayjs":"^1"}}')
            response.read = mock.Mock(wraps=response.read)
            self.manifest_read = response.read
            return response
        data = {
            "": {"description": "Project", "language": "Python", "pushed_at": "2026-12-01T00:00:00Z",
                 "license": {"spdx_id": "MIT"}},
            "/contents": [{"name": name, "type": "file", "size": 24_000}
                          for name in ("Dockerfile", "package.json", "README.md")],
            "/issues": [
                {"number": 100, "title": "not an issue", "pull_request": {}},
                *[{"number": number, "title": f"Test issue {number}", "comments": 1}
                  for number in range(1, 12)],
            ],
        }
        return io.BytesIO(json.dumps(data[suffix]).encode())

    def wait_run(self, run_id, expected="done"):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            run = evaluator.get_eval(self.storage, run_id)
            if run["status"] not in evaluator.ACTIVE_STATUSES:
                self.assertEqual(run["status"], expected, run["logs"])
                return run
            time.sleep(0.01)
        self.fail(f"评测未结束 {run_id}")

    def call(self, method, path, body=None, query=None):
        status, result = self.api.handle(method, "/api/trending/eval" + path, query or {}, body or {})
        self.assertEqual(status, 200)
        return result

    def start_eval(self, **kwargs):
        return evaluator.start_eval(self.storage, repo="test-owner/repo", **kwargs)

    def test_repo_validation(self):
        self.assertEqual(evaluator.validate_repo("test-owner/repo.py_2"), "test-owner/repo.py_2")
        for bad in ("team/repo;pwd", "team/repo|whoami", "team/`uname`", "../repo", "repo/..",
                    "repo/.", "./repo", "o/dir/repo", "a/repo\n", "a/%2e%2e", "a\\repo",
                    "https://github.com/owner/repo", None):
            with self.subTest(repo=bad), self.assertRaises(evaluator.EvalError):
                evaluator.start_eval(self.storage, repo=bad)
        self.assertEqual(self.storage.repo_eval_list(), [])

    def test_ai_report_uses_focus_and_real_evidence(self):
        notified = threading.Event()
        self.notifier.send_local.side_effect = lambda *args: notified.set()
        self.llm_config.return_value = {"api_key": "test-token"}
        markdown = "\n".join(f"{heading}\n已验证内容" for heading in evaluator.HEADINGS)
        self.llm_call.return_value = (json.dumps({
            "report_md": markdown, "score": 82, "verdict": "recommend",
        }), None)
        run = self.wait_run(self.start_eval(focus=["deploy", "compat", "deploy"],
                                           custom_concerns="是否支持 SQLite？", notifier=self.notifier)["id"])
        self.llm_config.assert_called_once_with(self.storage, "github")
        payload = json.loads(self.llm_call.call_args.args[0][1]["content"])
        self.assertEqual(list(payload["focus"]), ["deploy", "compat"])
        self.assertEqual(payload["custom_concerns"], "是否支持 SQLite？")
        self.assertEqual([issue["number"] for issue in payload["evidence"]["issues"]], list(range(1, 9)))
        self.assertIn("SQLite", payload["evidence"]["readme"])
        self.readme.assert_called_once_with("test-owner/repo", "")
        self.manifest_read.assert_called_once_with(12 * 1024)
        self.assertIn("python:3.11-alpine", run["report_md"])
        self.assertEqual((run["verdict"], run["score"], run["progress"]), ("recommend", 82, 100))
        self.assertTrue(run["finished_at"])
        self.assertEqual([run["logs"].index(stage) for stage in evaluator.STAGES],
                         sorted(run["logs"].index(stage) for stage in evaluator.STAGES))
        self.assertTrue(notified.wait(5))
        self.assertEqual(self.notifier.send_local.call_args.args[1], "remind")

    def test_keyless_report_and_offline_fallback(self):
        run = self.wait_run(self.start_eval(focus=list(evaluator.EVAL_FOCUS_PRESETS),
                                           custom_concerns="SQLite？")["id"])
        self.llm_call.assert_not_called()
        for section in evaluator.HEADINGS:
            self.assertIn(section, run["report_md"])
        for preset in evaluator.EVAL_FOCUS_PRESETS.values():
            self.assertIn(preset["label"], run["report_md"])
        for item in ("SQLite storage", "Dockerfile", "脚本入口：dev", "MIT", "Test issue 8"):
            self.assertIn(item, run["report_md"])
        self.assertNotIn("Test issue 9", run["report_md"])
        self.urlopen.side_effect = self.readme.side_effect = urllib.error.URLError("offline")
        offline = self.wait_run(self.start_eval()["id"])
        self.assertEqual(offline["verdict"], "cautious")
        self.assertIn("元数据读取失败", offline["logs"])
        self.assertIn("未取得构建清单", offline["report_md"])

    def test_invalid_ai_report_falls_back(self):
        self.llm_config.return_value = {"api_key": "test-token"}
        self.llm_call.return_value = ('{"report_md":"incomplete","verdict":"recommend","score":101}', None)
        run = self.wait_run(self.start_eval()["id"])
        self.assertEqual(run["verdict"], "cautious")
        self.assertIn("格式无效", run["logs"])

    def test_private_repo_stops_before_fetching_content_or_running_sandbox(self):
        self.urlopen.side_effect = lambda *args, **kwargs: io.BytesIO(b'{"private":true}')
        docker = mock.Mock()
        run = self.wait_run(self.start_eval(mode="docker", runner_hooks={"docker_available": docker})["id"],
                            "failed")
        self.urlopen.assert_called_once()
        self.readme.assert_not_called()
        docker.assert_not_called()
        self.llm_call.assert_not_called()
        self.assertIn("仅支持公开仓库", run["error"])

    def test_missing_docker_degrades_to_static(self):
        with mock.patch.object(sandbox.subprocess, "Popen", side_effect=FileNotFoundError) as spawn:
            run = self.wait_run(self.start_eval(mode="docker")["id"])
        spawn.assert_called_once()
        self.assertEqual(spawn.call_args.args[0], ["docker", "--version"])
        self.assertIn("Docker CLI 或引擎不可用", run["logs"])
        self.assertIn("回退到静态深查", run["report_md"])

    def test_docker_bounded_trial_and_cleanup_on_timeout(self):
        responses = [
            {"exit_code": 0, "timed_out": False, "output": "Docker version"},
            {"exit_code": 0, "timed_out": False, "output": "engine active"},
            {"exit_code": -1, "timed_out": True, "output": "a" * (sandbox.OUTPUT_LIMIT * 2)},
            {"exit_code": 0, "timed_out": False, "output": "removed"},
        ]
        with mock.patch.object(sandbox, "_capture", side_effect=responses) as capture:
            run = self.wait_run(self.start_eval(mode="docker", docker_timeout_sec=42)["id"])
        args, seconds, _ = capture.call_args_list[2].args
        self.assertIsInstance(args, list)
        self.assertEqual(args[:3], ["docker", "run", "--rm"])
        self.assertEqual(seconds, 42)
        for limit in ("--memory=1g", "--memory-swap=1g", "--cpus=1", "--pids-limit=128",
                      "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges"):
            self.assertIn(limit, args)
        self.assertNotIn("-v", args)
        self.assertIn("git clone --depth=1 --no-checkout", args[-2])
        self.assertEqual(args[-1], "https://github.com/test-owner/repo.git")
        self.assertEqual(capture.call_args.args[0], ["docker", "rm", "-f", f"daymark-eval-{run['id']}"])
        self.assertIn("沙箱超过时限", run["report_md"])
        self.assertIn("a" * sandbox.OUTPUT_LIMIT, run["report_md"])
        self.assertNotIn("a" * (sandbox.OUTPUT_LIMIT + 1), run["report_md"])

    def test_process_capture_applies_byte_limit(self):
        result = sandbox._capture([sys.executable, "-c", "print('x' * 99999)"], 5, threading.Event())
        self.assertEqual(result["exit_code"], 0)
        self.assertEqual(result["output"], "x" * sandbox.OUTPUT_LIMIT)
        with mock.patch.object(sandbox.subprocess, "Popen", wraps=subprocess.Popen) as spawn:
            sandbox._capture([sys.executable, "-c", "print('done')"], 5, threading.Event())
        self.assertFalse(spawn.call_args.kwargs.get("shell", False))
        self.assertEqual(spawn.call_args.kwargs["creationflags"], sandbox._WINDOW_FLAGS)

    def test_ssh_trial_uses_existing_connection_and_cleanup_script(self):
        host_id = self.storage.add_ssh_host("测试机", "127.0.0.1", 22, "tester", "password")
        self.storage.update_ssh_host(host_id, {"host_key": "SHA256:sample"})
        client = mock.Mock()
        with (mock.patch.object(sandbox.ssh_tools.SshSessionManager, "_dial_client", return_value=client) as dial,
              mock.patch.object(sandbox.ssh_ops, "_exec_client", return_value={
                  "exit_code": 0, "timed_out": False, "output": "git ls-tree HEAD",
              }) as capture):
            run = self.wait_run(self.start_eval(mode="ssh", ssh_host_id=host_id)["id"])
        self.assertEqual(dial.call_args.kwargs["stored_host_key"], "SHA256:sample")
        command = capture.call_args.args[1]
        self.assertIn(f"/tmp/daymark-eval-{run['id']}", command)
        self.assertIn('trap \'rm -rf -- "$work"\' EXIT', command)
        self.assertIn("timeout -k 3 45s", command)
        client.close.assert_called_once()
        self.assertIn("SSH 沙箱完成", run["report_md"])

    def test_all_routes_and_persistence(self):
        host_id = self.storage.add_ssh_host("测试机", "127.0.0.1", 22, "tester", "password")
        with mock.patch.object(sandbox, "docker_available", return_value=True):
            config = self.call("GET", "/config")
        self.assertEqual(config["ssh_hosts"], [{"id": host_id, "name": "测试机"}])
        self.assertTrue(config["docker_available"])
        self.assertEqual(config["defaults"]["default_mode"], "static")
        with self.assertRaises(ApiError) as invalid:
            self.call("POST", "/config", {"default_mode": "ssh", "default_ssh_host_id": "999"})
        self.assertEqual(invalid.exception.status, 400)
        saved = self.call("POST", "/config", {"default_focus": ["perf"], "custom_concerns": "SQLite"})
        self.assertEqual(saved["defaults"]["default_focus"], ["perf"])
        run = self.call("POST", "/start", {"repo": "test-owner/repo"})["run"]
        self.assertEqual(json.loads(run["focus_json"]), ["perf"])
        self.assertEqual(run["custom_concerns"], "SQLite")
        run = self.wait_run(run["id"])
        path = f"/runs/{run['id']}"
        listed = self.call("GET", "/runs", query={"repo": ["Test-Owner/Repo"], "limit": ["1"]})
        self.assertEqual([item["id"] for item in listed["runs"]], [run["id"]])
        self.assertEqual(self.call("GET", path)["run"]["report_md"], run["report_md"])
        note_uid = self.call("POST", path + "/save-note")["note_uid"]
        note = self.storage.get_note(note_uid)
        self.assertEqual((note["title"], note["folder"]), ("项目评测：test-owner/repo", "项目评测"))
        self.assertEqual(note["body"], run["report_md"])
        self.assertEqual(note["tags"], "评测,GitHub")
        self.assertEqual(self.call("POST", path + "/save-note")["note_uid"], note_uid)
        self.assertEqual(self.storage.repo_eval_get(run["id"])["note_uid"], note_uid)
        linked = self.call("POST", path + "/save-note", {"link_todo": True})
        self.assertEqual(linked, self.call("POST", path + "/save-note", {"link_todo": True}))
        self.assertEqual(self.storage.get_todo(linked["todo_id"])["source_note_uid"], note_uid)
        existing_todo = self.storage.add_todo("现有试用待办")
        self.call("POST", path + "/save-note", {"todo_id": existing_todo})
        self.assertEqual(self.storage.get_todo(existing_todo)["source_note_uid"], note_uid)
        self.assertTrue(self.call("DELETE", path)["ok"])
        self.assertIsNone(self.storage.repo_eval_get(run["id"]))
        self.assertIsNotNone(self.storage.get_note(note_uid))
        with self.assertRaises(ApiError) as deleted:
            self.call("GET", path)
        self.assertEqual(deleted.exception.status, 404)

    def test_cancel_route_and_running_delete_conflict(self):
        started = threading.Event()
        release = threading.Event()

        def hold(*args):
            started.set()
            release.wait(5)
            return "README"

        self.readme.side_effect = hold
        run = self.call("POST", "/start", {"repo": "test-owner/repo"})["run"]
        path = f"/runs/{run['id']}"
        try:
            self.assertTrue(started.wait(5))
            with self.assertRaises(ApiError) as still_running:
                self.call("DELETE", path)
            self.assertEqual(still_running.exception.status, 409)
            self.assertTrue(self.call("POST", path + "/cancel")["ok"])
        finally:
            release.set()
        final = self.wait_run(run["id"], "cancelled")
        self.assertFalse(final["report_md"])
        self.assertTrue(self.call("POST", path + "/cancel")["ok"])

    def test_interrupted_run_recovers_as_failed(self):
        run_id = "a" * 32
        self.storage.repo_eval_create({
            "id": run_id, "repo": "test-owner/repo", "status": "running", "created_at": 1,
        })
        recovered = self.call("GET", f"/runs/{run_id}")["run"]
        self.assertEqual(recovered["status"], "failed")
        self.assertIn("应用退出", recovered["error"])
        self.assertEqual(self.storage.repo_eval_get(run_id), recovered)

    def test_http_rejects_eval_requests_from_lan_and_cross_site_reads(self):
        handler = object.__new__(Handler)
        handler._send_json = mock.Mock()
        path = "/api/trending/eval/start"
        handler.client_address = ("192.0.2.5", 5678)
        handler.headers = {"Host": "localhost:8686"}
        handler._api("POST", path, {})
        self.assertEqual(handler._send_json.call_args.args[0], 403)
        handler.client_address = ("127.0.0.1", 5678)
        handler.headers["Sec-Fetch-Site"] = "cross-site"
        handler._api("GET", "/api/trending/eval/config", {})
        self.assertEqual(handler._send_json.call_args.args, (403, {"error": "跨站请求被拒绝"}))
