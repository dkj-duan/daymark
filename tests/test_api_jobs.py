"""临时任务开始后保持可查，从结束起才计算保留期。"""
import os
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import jobs  # noqa: E402


class JobStoreTest(unittest.TestCase):
    def setUp(self):
        table = patch.object(jobs, "_JOBS", {})
        table.start()
        self.addCleanup(table.stop)

    def test_put_get_update_roundtrip(self):
        jobs.job_put("rt", {"status": "running", "started": time.time()})
        self.assertEqual(jobs.job_get("rt")["status"], "running")
        jobs.job_update("rt", percent=50, status="done")
        self.assertEqual(jobs.job_get("rt")["percent"], 50)
        self.assertEqual(jobs.job_get("rt")["status"], "done")

    def test_update_missing_is_silent(self):
        jobs.job_update("missing-key", percent=1)   # 已被淘汰的任务：静默跳过
        self.assertIsNone(jobs.job_get("missing-key"))

    def test_ttl_eviction_on_put(self):
        jobs.job_put("ttl-old", {"status": "done", "finished_at": time.time() - jobs.JOB_TTL - 10})
        jobs.job_put("ttl-new", {"started": time.time()})
        self.assertIsNone(jobs.job_get("ttl-old"))
        self.assertIsNotNone(jobs.job_get("ttl-new"))

    def test_fresh_job_survives(self):
        key = "ttl-fresh2"
        jobs.job_put(key, {"status": "done", "finished_at": time.time() - jobs.JOB_TTL + 60})
        jobs.job_put("ttl-other", {"started": time.time()})
        self.assertIsNotNone(jobs.job_get(key))

    def test_long_running_job_expires_only_after_terminal_state(self):
        finish = 100_000
        with patch("vigil.api.jobs.time.time", return_value=finish):
            jobs.job_put("running", {"status": "running", "started": finish - jobs.JOB_TTL - 1})
            jobs.job_put("new", {"status": "running", "started": finish})
            self.assertEqual(jobs.job_get("running")["status"], "running")
            jobs.job_update("running", status="failed")
        with patch("vigil.api.jobs.time.time", return_value=finish + jobs.JOB_TTL - 1):
            self.assertEqual(jobs.job_get("running")["status"], "failed")
        with patch("vigil.api.jobs.time.time", return_value=finish + jobs.JOB_TTL + 1):
            self.assertIsNone(jobs.job_get("running"))


if __name__ == "__main__":
    unittest.main()
