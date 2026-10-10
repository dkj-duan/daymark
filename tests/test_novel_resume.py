"""切页回来「重新挂上」契约：job 归属 meta + /api/novels/ai/active 快照。

AI 任务在服务端继续跑，前端切页丢掉的只是轮询句柄——本测试锁住
「回来能重新找到任务」依赖的形状：job.meta 归属、active 端点过滤、
chat/result 携带 meta 与 body_writes。
"""
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil.api import Api
from vigil.notify import Notifier
from vigil.scheduler import Scheduler
from vigil.storage import Storage


class NovelResumeTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)

    def tearDown(self):
        self.scheduler.stop()
        self.storage.close()

    def call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def _seed_job(self, job_id, meta, done=False, text=""):
        self.api._ai_jobs()[job_id] = {
            "text": text, "reasoning": "", "done": done, "error": None,
            "stop": False, "created": time.time(), "thinking": [],
            "activity": None, "lock": threading.Lock(),
            "meta": dict(meta), "events": [], "body_writes": 0,
        }

    def test_job_start_records_meta(self):
        """起 job 时记归属（哪本书/哪章/什么动作）——回来找任务的唯一线索。"""
        from vigil import reports
        with mock.patch.object(reports, "llm_call_stream",
                               return_value=("好", "", None)):
            jid = self.api._job_start(
                [{"role": "user", "content": "hi"}],
                {"api_key": "k", "model": "m"}, 0.3, 100,
                meta={"kind": "novel_ai", "novel_uid": "u1",
                      "chapter_id": 3, "action": "review"})
        job = self.api._ai_jobs()[jid]
        self.assertEqual(job["meta"]["novel_uid"], "u1")
        self.assertEqual(job["meta"]["action"], "review")

    def test_active_jobs_filtered_by_novel(self):
        self._seed_job("j1", {"kind": "novel_ai", "novel_uid": "u1",
                              "chapter_id": 3, "action": "gen_chapter"})
        self._seed_job("j2", {"kind": "session", "novel_uid": "u1",
                              "session_id": 9})
        self._seed_job("j3", {"kind": "novel_ai", "novel_uid": "other",
                              "action": "review"})
        self._seed_job("j4", {"kind": "novel_ai", "novel_uid": "u1",
                              "action": "polish"}, done=True)
        _, d = self.call("GET", "/api/novels/ai/active", query={"uid": ["u1"]})
        ids = sorted(j["job_id"] for j in d["jobs"])
        self.assertEqual(ids, ["j1", "j2"])          # 别的书的、已完成的都不掺和
        by = {j["job_id"]: j for j in d["jobs"]}
        self.assertEqual(by["j1"]["meta"]["action"], "gen_chapter")
        self.assertEqual(by["j2"]["meta"]["kind"], "session")
        self.assertIsNone(d["flow"])

    def test_missing_llm_config_does_not_leave_zombie_job(self):
        """没配 AI 就点批量/细纲：报错可以，但**不能**留下 running=True 的僵尸 job。

        曾因「先占槽位、后解析配置」——`_novel_llm()` 抛错后 job 永不复位，
        这本书的批量/续写/细读/审读/补齐入口会被永久 400 锁死，只能重启进程。"""
        _st, d = self.call("POST", "/api/novels", {"title": "书"})
        uid = d["novel"]["uid"]
        self.call("POST", f"/api/novels/{uid}/bible", {
            "category": "character", "name": "Rookie", "content": "厨师"})
        self.storage.set_setting("llm", {"default_id": "", "connections": []})
        with self.assertRaises(Exception):
            self.call("POST", f"/api/novels/{uid}/bible-fill")
        with self.assertRaises(Exception):
            self.call("POST", f"/api/novels/{uid}/plan-volume", {"volume_idx": 1})
        job = self.api._novel_batch_jobs().get(uid)
        self.assertFalse(job and job.get("running"),
                         "配置解析失败后槽位里不能留 running 的 job")

    def test_active_flow_summary(self):
        """批量/自动续写/审读镜像 job 的摘要随 active 下发；跑完不再算进行中。"""
        self.api._novel_batch_jobs()["u1"] = {
            "kind": "run", "running": True, "done": False,
            "total": 5, "done_ch": 2, "phase": "正文", "current_title": "第3章",
        }
        _, d = self.call("GET", "/api/novels/ai/active", query={"uid": ["u1"]})
        # running 必须下发：前端 `if (!f?.running) return` 靠它决定要不要重挂
        # （缺这个键时批量/续写/审读的重挂整条链路不可达）
        self.assertTrue(d["flow"]["running"])
        self.assertEqual(d["flow"]["kind"], "run")
        self.assertEqual(d["flow"]["done_ch"], 2)
        self.api._novel_batch_jobs()["u1"]["running"] = False
        self.api._novel_batch_jobs()["u1"]["done"] = True
        _, d = self.call("GET", "/api/novels/ai/active", query={"uid": ["u1"]})
        self.assertIsNone(d["flow"])

    def test_chat_result_carries_meta_and_body_writes(self):
        """重新挂上靠 result 里的 meta 认动作、靠 body_writes 决定怎么落地结果。"""
        self._seed_job("j1", {"kind": "novel_ai", "novel_uid": "u1",
                              "chapter_id": 3, "action": "gen_chapter"},
                       text="草稿")
        self.api._ai_jobs()["j1"]["body_writes"] = 2
        _, d = self.call("GET", "/api/ai/chat/result", query={"job_id": ["j1"]})
        self.assertEqual(d["meta"]["action"], "gen_chapter")
        self.assertEqual(d["text"], "草稿")
        self.assertEqual(d["body_writes"], 2)


if __name__ == "__main__":
    unittest.main()
