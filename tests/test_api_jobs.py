"""api/jobs 唯一任务注册表的特征测试：存取 / 部分更新 / TTL 淘汰。

这份注册表收编了 audio / pdfs / video 三份逐字复制粘贴的 job store，
语义必须与原实现一致，这里把口径钉死（淘汰只认 started 超 TTL）。
"""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import jobs  # noqa: E402


class JobStoreTest(unittest.TestCase):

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
        jobs.job_put("ttl-old", {"started": time.time() - jobs.JOB_TTL - 10})
        jobs.job_put("ttl-new", {"started": time.time()})
        self.assertIsNone(jobs.job_get("ttl-old"))
        self.assertIsNotNone(jobs.job_get("ttl-new"))

    def test_fresh_job_survives(self):
        key = "ttl-fresh2"
        jobs.job_put(key, {"started": time.time() - jobs.JOB_TTL + 60})
        jobs.job_put("ttl-other", {"started": time.time()})
        self.assertIsNotNone(jobs.job_get(key))


if __name__ == "__main__":
    unittest.main()
