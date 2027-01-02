"""Radar behavior using SQLite and deterministic GitHub responses."""
import datetime as dt
import threading
import unittest
from unittest import mock

from vigil.api import Api, ApiError
from vigil.scheduler import Scheduler
from vigil.storage import Storage
from vigil.trending_radar import RADAR_LINK, is_radar_due, run_radar_task


def project(repo, **patch):
    return {
        "full_name": repo, "stars": 70, "lang": "Python", "desc": "Self-hosted project",
        "topics": ["self-hosted"], "pushed_at": dt.date.today().isoformat(),
        "ai_reason": "易部署", "ai_tag": "好上手", **patch,
    }


class RadarTestApi(Api):
    def _lan_svc(self):
        return None

    def _mobile_bridge(self, *, auto_boot=False):
        return None


class RadarDueTest(unittest.TestCase):
    def test_schedule_and_local_run_date(self):
        monday = dt.datetime(2027, 1, 4, 9, 30, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        task = {"enabled": 1, "schedule": "daily", "run_time": "09:30", "last_run_at": 0}
        self.assertFalse(is_radar_due(task, monday - dt.timedelta(minutes=1)))
        self.assertTrue(is_radar_due(task, monday))
        self.assertTrue(is_radar_due(task, monday.replace(hour=18)))
        self.assertTrue(is_radar_due(dict(task, schedule="weekly", run_weekday=1), monday))
        for override in ({"schedule": "manual"}, {"enabled": 0}, {"run_time": "25:05"},
                         {"schedule": "weekly", "run_weekday": 7},
                         {"last_run_at": int(monday.replace(hour=0).timestamp() * 1000)}):
            with self.subTest(override=override):
                self.assertFalse(is_radar_due(dict(task, **override), monday))
        yesterday = (monday - dt.timedelta(days=1)).timestamp()
        self.assertTrue(is_radar_due(dict(task, last_run_at=int(yesterday * 1000)), monday))


class RadarTest(unittest.TestCase):
    def setUp(self):
        self.storage = Storage(":memory:")
        self.addCleanup(self.storage.close)
        self.task = self.storage.radar_task_create({"name": "本地工具", "goal": "自托管项目"})
        self.task_id = self.task["id"]

    def test_storage_crud_hit_states_and_dedupe(self):
        self.assertEqual(self.task["run_time"], "09:30")
        self.assertEqual(self.task["exclude_keywords"], [])
        updated = self.storage.radar_task_update(self.task_id, {
            "goal": "开源书签", "exclude_keywords": ["云服务", "插件"], "last_run_at": 12,
        })
        self.assertEqual(updated["goal"], "开源书签")
        self.assertEqual(updated["exclude_keywords"], ["云服务", "插件"])
        self.assertEqual(updated["last_run_at"], 0)
        self.assertEqual(self.storage.radar_task_get(self.task_id), updated)

        other = self.storage.radar_task_create({"name": "另一个雷达", "goal": "开发工具"})["id"]
        hits = self.storage.radar_hits_add(self.task_id, [project("Org/Test"), project("org/test")])
        self.assertEqual([hit["repo"] for hit in hits], ["Org/Test"])
        self.assertEqual(self.storage.radar_hits_add(self.task_id, [project("Org/Test")]), [])
        self.assertEqual(len(self.storage.radar_hits_add(other, [project("Org/Test")])), 1)
        self.assertEqual(self.storage.radar_task_list()[1]["unread_count"], 1)
        hit = self.storage.radar_hit_mark(hits[0]["id"], dismissed=True)
        self.assertEqual(hit["dismissed"], 1)
        self.assertEqual(self.storage.radar_hits_list(self.task_id), [])
        self.assertEqual(self.storage.radar_hits_list(self.task_id, True), [hit])
        self.assertEqual(self.storage.radar_hits_seen_repos(self.task_id), {"Org/Test"})
        self.assertEqual(self.storage.radar_hits_mark_all_seen(other), 1)
        self.assertEqual(self.storage.radar_task_list()[0]["unread_count"], 0)

        self.assertTrue(self.storage.radar_task_delete(self.task_id))
        self.assertIsNone(self.storage.radar_task_get(self.task_id))
        self.assertEqual(self.storage.radar_hits_list(self.task_id, True), [])
        self.assertEqual(self.storage.radar_hits_add(self.task_id, [project("Org/Other")]), [])
        self.assertFalse(self.storage.radar_task_delete(self.task_id))
        self.assertEqual(len(self.storage.radar_hits_list(other)), 1)

    def test_search_filters_notifications_and_second_run(self):
        self.storage.radar_task_update(self.task_id, {
            "mode": "active", "language": "python", "min_stars": 70,
            "max_stale_months": 2, "exclude_keywords": ["EXCLUDED"],
        })
        self.storage.gh_fav_add({"repo": "org/fav"})
        prior = self.storage.radar_hits_add(self.task_id, [project("org/dismissed")])[0]
        self.storage.radar_hit_mark(prior["id"], dismissed=True)
        boundary = (dt.date.today() - dt.timedelta(days=60)).isoformat()
        stale = (dt.date.today() - dt.timedelta(days=61)).isoformat()
        items = [
            project("org/first"), project("org/second", pushed_at="", updated_at=boundary),
            project("org/stale", pushed_at=stale, updated_at=boundary),
            project("org/undated", pushed_at=""), project("org/small", stars=69),
            project("org/other-lang", lang="Go"), project("org/EXCLUDED"),
            project("org/bad-topic", topics=["excluded-tool"]), project("org/bad-desc", desc="Excluded"),
            project("Org/FAV"), project("org/dismissed"), project("ORG/FIRST"),
        ]
        notifier = mock.Mock()
        searcher = mock.Mock(return_value={"ok": True, "items": items})
        result = run_radar_task(self.storage, self.task_id, searcher=searcher, notifier=notifier)
        searcher.assert_called_once_with(
            self.storage, self.task["goal"], mode="active", limit=20, rerank=True,
            exclude_archived=True, exclude_awesome=True,
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["total_candidates"], len(items))
        self.assertEqual([hit["repo"] for hit in result["new_hits"]], ["org/first", "org/second"])
        self.assertEqual(result["new_hits"], self.storage.radar_hits_list(self.task_id))
        self.assertEqual(result["new_hits"][0]["reason"], "易部署")
        self.assertEqual(result["new_hits"][0]["tag"], "好上手")
        self.assertEqual(result["task"]["last_new_count"], 2)
        self.assertEqual(result["task"]["last_status"], "ok")
        self.assertGreater(result["task"]["last_run_at"], 0)
        inbox = self.storage.list_inbox_items("pending", "", 30, 0)["items"]
        self.assertEqual(len(inbox), 1)
        self.assertEqual(inbox[0]["source"], "github_radar")
        item = self.storage.get_inbox_item(inbox[0]["id"])
        self.assertEqual(item["source_ref"], RADAR_LINK)
        self.assertIn("org/second", item["body"])
        notifier.send_state.assert_called_once_with(
            {"name": "寻宝雷达 · 本地工具", "url": RADAR_LINK}, "remind",
            "发现 2 个新项目：org/first、org/second", local_only=True,
        )

        again = run_radar_task(self.storage, self.task_id, searcher=searcher, notifier=notifier)
        self.assertEqual(again["new_hits"], [])
        notifier.send_state.assert_called_once()
        self.assertEqual(len(self.storage.list_inbox_items("pending", "", 30, 0)["items"]), 1)

    def test_notification_flags_and_failures(self):
        self.storage.radar_task_update(self.task_id, {"notify_inbox": False, "notify_desktop": False,
                                                      "max_stale_months": 0})
        notifier = mock.Mock()
        search = mock.Mock(return_value={"ok": True, "items": [project("org/undated", pushed_at="")]})
        first = run_radar_task(self.storage, self.task_id, notifier=notifier, searcher=search)
        self.assertEqual(len(first["new_hits"]), 1)
        notifier.send_state.assert_not_called()
        self.assertEqual(self.storage.list_inbox_items("pending", "", 30, 0)["items"], [])
        self.storage.radar_task_update(self.task_id, {"notify_desktop": True})
        search.return_value = {"ok": True, "items": [project("org/desktop")]}
        notifier.send_state.side_effect = RuntimeError("通知不可用")
        with self.assertLogs("vigil.trending_radar", level="WARNING"):
            second = run_radar_task(self.storage, self.task_id, notifier=notifier, searcher=search)
        self.assertTrue(second["ok"])
        search.return_value = {"ok": False, "error": "GitHub 不可用"}
        failed = run_radar_task(self.storage, self.task_id, notifier=notifier, searcher=search)
        self.assertFalse(failed["ok"])
        self.assertEqual(failed["task"]["last_status"], "error")
        self.assertEqual(failed["task"]["last_error"], "GitHub 不可用")

    def test_inbox_write_failure_rolls_back_hits(self):
        search = mock.Mock(return_value={"ok": True, "items": [project("org/transaction")]})
        with mock.patch.object(self.storage, "add_inbox_item", side_effect=RuntimeError("磁盘异常")):
            with self.assertLogs("vigil.trending_radar", level="WARNING"):
                self.assertFalse(run_radar_task(self.storage, self.task_id, searcher=search)["ok"])
        self.assertEqual(self.storage.radar_hits_list(self.task_id), [])
        self.assertEqual(len(run_radar_task(self.storage, self.task_id, searcher=search)["new_hits"]), 1)

    def test_scheduler_and_manual_run_share_inflight_guard(self):
        self.storage.radar_task_update(self.task_id, {"run_time": "00:00"})
        scheduler = Scheduler(self.storage, None, threading.Event())
        self.addCleanup(scheduler.stop)
        interface = RadarTestApi(self.storage, scheduler, None)
        entered = threading.Event()
        release = threading.Event()

        def search(*args, **kwargs):
            entered.set()
            release.wait(5)
            return {"ok": True, "items": [project("org/scheduled")]}

        with mock.patch("vigil.trending_search.search_repos", side_effect=search) as patched:
            worker = threading.Thread(target=scheduler._radar_due_check)
            worker.start()
            try:
                self.assertTrue(entered.wait(5))
                with self.assertRaises(ApiError) as busy:
                    interface.handle("POST", f"/api/trending/radars/{self.task_id}/run", {}, {})
                self.assertEqual(busy.exception.status, 409)
            finally:
                release.set()
                worker.join(5)
            self.assertFalse(worker.is_alive())
            scheduler._radar_due_check()
            patched.assert_called_once()
        self.assertEqual(self.storage.radar_task_get(self.task_id)["last_new_count"], 1)

    def test_api_crud_run_feed_and_state(self):
        interface = RadarTestApi(self.storage, None, None)

        def call(method, path, body=None, **query):
            return interface.handle(method, f"/api/trending/{path}", query, body)

        status, result = call("POST", "radars", {"name": " 测试 ", "goal": "开源工具"})
        self.assertEqual(status, 201)
        task = result["task"]
        task_path = f"radars/{task['id']}"
        self.assertEqual(task["name"], "测试")
        _, result = call("PUT", task_path, {"schedule": "weekly", "run_time": "12:15", "run_weekday": 3})
        self.assertEqual(result["task"]["run_weekday"], 3)
        with mock.patch("vigil.trending_search.search_repos", return_value={
            "ok": True, "items": [project("org/one"), project("org/two"), project("org/three")],
        }):
            status, result = call("POST", f"{task_path}/run")
        self.assertEqual(status, 200)
        self.assertEqual(len(result["new_hits"]), 3)
        self.assertEqual(call("GET", "radars")[1]["tasks"][0]["unread_count"], 3)

        query = {"task_id": [str(task["id"])], "limit": ["1"]}
        _, feed = call("GET", "radar-hits", **query)
        hit = feed["hits"][0]
        self.assertEqual(hit["repo"], "org/one")
        _, page2 = call("GET", "radar-hits", before_id=[str(feed["next_before_id"])], **query)
        self.assertEqual(page2["hits"][0]["repo"], "org/two")
        _, state = call("POST", f"radar-hits/{hit['id']}/state", {"seen": True, "dismissed": True})
        self.assertTrue(state["hit"]["dismissed"])
        self.assertEqual(len(call("GET", "radar-hits")[1]["hits"]), 2)
        self.assertEqual(len(call("GET", "radar-hits", include_dismissed=["1"])[1]["hits"]), 3)
        self.assertEqual(call("POST", "radar-hits/mark-read", {"task_id": task["id"]})[1]["updated"], 2)
        self.assertEqual(call("GET", "radars")[1]["tasks"][0]["unread_count"], 0)
        self.assertEqual(call("DELETE", task_path)[0], 200)
        self.assertEqual(call("GET", "radar-hits", include_dismissed=["1"])[1]["hits"], [])
        with self.assertRaises(ApiError) as missing:
            call("POST", f"{task_path}/run")
        self.assertEqual(missing.exception.status, 404)

    def test_api_validation_rejects_invalid_config(self):
        interface = RadarTestApi(self.storage, None, None)
        for patch in ({"run_time": "24:00"}, {"mode": "other"}, {"min_stars": -2},
                      {"exclude_keywords": "keyword"}, {"notify_desktop": "false"}, {"goal": " "}):
            with self.subTest(patch=patch), self.assertRaises(ApiError) as error:
                interface.handle("PUT", f"/api/trending/radars/{self.task_id}", {}, patch)
            self.assertEqual(error.exception.status, 400)
        self.assertEqual(self.storage.radar_task_get(self.task_id), self.task)
