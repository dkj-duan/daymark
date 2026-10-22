"""倒数日：日期口径、存取、提醒去重、OSS 同步合并、封面引用计数。

这里锁的都是「错了会静默出丑」的地方：
- 纪念日按年循环、闰日在平年回落（否则提醒整年消失）；
- 提醒只推一次（reminded_on 记的是**触发日**，不是条目）；
- 同步格式升到 2 之后，老快照仍能读（反之老版本读到 2 会显式报错，已有闸）；
- 封面引用数不能算歪：算漏 → 图被当孤儿回收；算多 → 永远删不掉。
"""
import os
import shutil
import tempfile
import unittest
from datetime import date, datetime
from unittest.mock import patch

from vigil import countdowns as cd
from vigil import notes as notes_mod
from vigil import sync
from vigil.storage import Storage


class DateMathTest(unittest.TestCase):
    def test_days_left(self):
        self.assertEqual(cd.days_left("2026-11-01", "countdown", date(2026, 10, 22)), 10)
        self.assertEqual(cd.days_left("2026-10-12", "anniversary", date(2026, 10, 22)), 10)
        self.assertIsNone(cd.days_left("nope"))

    def test_next_occurrence(self):
        one = {"day": "2026-12-01", "repeat": "none"}
        self.assertEqual(cd.next_occurrence(one, date(2026, 11, 20)), date(2026, 12, 1))
        self.assertIsNone(cd.next_occurrence(one, date(2026, 12, 2)))   # 一次性且已过
        # 纪念日默认按年：跨年不用改日期
        ann = {"day": "2020-12-25", "kind": "anniversary"}
        self.assertEqual(cd.next_occurrence(ann, date(2026, 10, 22)), date(2026, 12, 25))
        self.assertEqual(cd.next_occurrence(ann, date(2026, 12, 26)), date(2027, 12, 25))

    def test_weekly_monthly_yearly(self):
        # 每周：2026-10-01 是周四 → 从周六 10-17 看，下次是 10-22
        week = {"day": "2026-10-01", "repeat": "week"}
        self.assertEqual(cd.next_occurrence(week, date(2026, 10, 17)), date(2026, 10, 22))
        # 每月：锚点 31 号，2 月夹到 28，3 月回到 31（按锚点算，不按上次结果递推）
        month = {"day": "2026-01-31", "repeat": "month"}
        self.assertEqual(cd.next_occurrence(month, date(2026, 2, 1)), date(2026, 2, 28))
        self.assertEqual(cd.next_occurrence(month, date(2026, 3, 1)), date(2026, 3, 31))
        # 每年：今天就是那天 → 返回今天
        year = {"day": "2026-10-17", "repeat": "year"}
        self.assertEqual(cd.next_occurrence(year, date(2026, 10, 17)), date(2026, 10, 17))

    def test_leap_day_falls_back(self):
        """2/29 按年循环在平年落到 2/28（宁可早一天，别整年不提醒）。"""
        item = {"day": "2020-02-29", "repeat": "year"}
        self.assertEqual(cd.next_occurrence(item, date(2026, 3, 1)), date(2027, 2, 28))

    def test_lunar_text(self):
        self.assertEqual(cd.lunar_text(12, 8), "腊月初八")
        self.assertEqual(cd.lunar_text(-6, 8), "闰六月初八")
        self.assertEqual(cd.lunar_text(0, 8), "")

    def test_lunar_month_day_entry(self):
        """选的是农历月日：换算出来的公历就是下次发生日。"""
        if not cd.lunar_available():
            self.skipTest("未安装 lunar_python（可选依赖）")
        solar = cd.lunar_next_solar(1, 1)
        self.assertIsNotNone(solar)
        self.assertEqual(cd.lunar_to_solar(solar.year, 1, 1), solar)
        m, d = cd.solar_to_lunar(solar)
        self.assertEqual((m, d), (1, 1))

    def test_lunar_repeat(self):
        if not cd.lunar_available():
            self.skipTest("未安装 lunar_python（可选依赖）")
        # 2027 年正月初一 = 2027-02-06（钉一条真实换算）
        md = cd.solar_to_lunar("2027-02-06")
        self.assertIsNotNone(md)
        item = {"day": "2027-02-06", "repeat": "year", "lunar": 1,
                "lunar_m": md[0], "lunar_d": md[1]}
        self.assertEqual(cd.next_occurrence(item, date(2026, 3, 1)), date(2027, 2, 6))

    def test_normalizers(self):
        self.assertEqual(cd.normalize_day("2026-1-2"), "")   # 必须 ISO 完整
        self.assertEqual(cd.normalize_day("2026-01-02"), "2026-01-02")
        self.assertEqual(cd.normalize_remind_at("8:5"), "08:05")
        self.assertEqual(cd.normalize_remind_at("25:00"), cd.DEFAULT_REMIND_AT)


class ProgressTest(unittest.TestCase):
    def test_one_off_uses_created_day_across_years(self):
        item = {"day": "2027-01-10", "created_at": int(datetime(2026, 12, 21).timestamp() * 1000)}
        self.assertEqual(cd.progress(item, date(2026, 12, 31)), {
            "mode": "countdown", "start_day": "2026-12-21", "end_day": "2027-01-10",
            "elapsed_days": 10, "total_days": 20, "remaining_days": 10, "pct": 50.0,
        })
        self.assertEqual(cd.progress(item, date(2026, 12, 21))["pct"], 0)
        self.assertEqual(cd.progress(item, date(2027, 1, 10))["pct"], 100)

    def test_same_day_and_passed(self):
        item = {"day": "2026-10-22", "created_at": int(datetime(2026, 10, 22, 12).timestamp() * 1000)}
        self.assertEqual(cd.progress(item, date(2026, 10, 22))["pct"], 100)
        got = cd.progress(item, date(2026, 10, 25))
        self.assertEqual((got["mode"], got["pct"], got["elapsed_days"]), ("passed", 100, 3))

    def test_missing_dates_or_baseline_do_not_invent_progress(self):
        self.assertIsNone(cd.progress({}, date(2026, 10, 22)))
        self.assertIsNone(cd.progress({"day": "2026-12-01"}, date(2026, 10, 22)))

    def test_weekly_boundary_and_reset(self):
        item = {"day": "2026-10-01", "repeat": "week"}
        got = cd.progress(item, date(2026, 10, 22))
        self.assertEqual((got["start_day"], got["end_day"], got["pct"]),
                         ("2026-10-15", "2026-10-22", 100))
        got = cd.progress(item, date(2026, 10, 23))
        self.assertEqual((got["start_day"], got["end_day"], got["elapsed_days"]),
                         ("2026-10-22", "2026-10-29", 1))

    def test_monthly_uses_anchor_not_clamped_next_day(self):
        item = {"day": "2026-01-31", "repeat": "month"}
        got = cd.progress(item, date(2026, 2, 14))
        self.assertEqual((got["start_day"], got["end_day"], got["pct"]),
                         ("2026-01-31", "2026-02-28", 50))
        got = cd.progress(item, date(2026, 3, 1))
        self.assertEqual((got["start_day"], got["end_day"]), ("2026-02-28", "2026-03-31"))

    def test_anniversary_uses_real_leap_year_boundary(self):
        item = {"day": "2020-02-29", "kind": "anniversary"}
        got = cd.progress(item, date(2024, 3, 1))
        self.assertEqual((got["start_day"], got["end_day"], got["elapsed_days"]),
                         ("2024-02-29", "2025-02-28", 1))

    def test_future_anniversary_does_not_claim_previous_occurrence(self):
        item = {"day": "2026-12-01", "kind": "anniversary",
                "created_at": int(datetime(2026, 10, 1).timestamp() * 1000)}
        got = cd.progress(item, date(2026, 10, 22))
        self.assertEqual((got["mode"], got["start_day"]), ("countdown", "2026-10-01"))

    def test_lunar_cycle_uses_lunar_years(self):
        item = {"day": "2026-02-17", "repeat": "year", "lunar": 1, "lunar_m": 1, "lunar_d": 1}
        dates = {2025: date(2025, 1, 29), 2026: date(2026, 2, 17)}
        with patch.object(cd, "lunar_available", return_value=True), \
                patch.object(cd, "lunar_year_of", side_effect=lambda day: 2026 if str(day) == "2026-02-17" else 2025), \
                patch.object(cd, "lunar_to_solar", side_effect=lambda y, m, d: dates.get(y)):
            got = cd.progress(item, date(2026, 2, 1))
        self.assertEqual((got["start_day"], got["end_day"], got["total_days"]),
                         ("2025-01-29", "2026-02-17", 384))

    def test_lunar_end_of_year_does_not_skip_upcoming_day(self):
        item = {"day": "2026-01-26", "repeat": "year", "lunar": 1, "lunar_m": 12, "lunar_d": 8}
        dates = {2024: date(2025, 1, 7), 2025: date(2026, 1, 26), 2026: date(2027, 1, 15)}
        with patch.object(cd, "lunar_available", return_value=True), \
                patch.object(cd, "lunar_year_of", return_value=2025), \
                patch.object(cd, "lunar_to_solar", side_effect=lambda y, m, d: dates.get(y)):
            got = cd.progress(item, date(2026, 1, 10))
            self.assertEqual(cd.next_occurrence(item, date(2026, 1, 10)), date(2026, 1, 26))
        self.assertEqual((got["start_day"], got["end_day"]), ("2025-01-07", "2026-01-26"))

    def test_lunar_unavailable_has_no_fake_solar_progress(self):
        item = {"day": "2026-02-17", "repeat": "year", "lunar": 1, "lunar_m": 1, "lunar_d": 1}
        with patch.object(cd, "lunar_available", return_value=False):
            self.assertIsNone(cd.progress(item, date(2026, 10, 22)))

    def test_api_exposes_progress_without_persisting_it(self):
        from vigil.api.countdowns import CountdownApiMixin
        item = {"uid": "test", "day": "2026-10-22", "repeat": "week"}
        with patch("vigil.api.countdowns.date") as clock:
            clock.today.return_value = date(2026, 10, 22)
            got = CountdownApiMixin._countdown_view(item)
        self.assertEqual(got["progress"]["pct"], 100)
        self.assertEqual(got["days_left"], 0)
        self.assertNotIn("progress", item)


class StorageTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.storage = Storage(os.path.join(self.dir, "t.db"))

    def tearDown(self):
        self.storage.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_crud_and_tombstone(self):
        row = self.storage.add_countdown("生日", "2026-12-25", "anniversary", remind=7)
        self.assertTrue(row["uid"])
        self.assertEqual(row["kind"], "anniversary")
        self.assertEqual(len(self.storage.list_countdowns()), 1)
        upd = self.storage.update_countdown(row["uid"], title="妈妈生日")
        self.assertEqual(upd["title"], "妈妈生日")
        self.assertGreater(upd["rev"], row["rev"])
        self.assertTrue(self.storage.delete_countdown(row["uid"]))
        self.assertEqual(self.storage.list_countdowns(), [])
        self.assertEqual(len(self.storage.list_countdowns(include_deleted=True)), 1)

    def test_weekly_reminder_fires_each_week(self):
        row = self.storage.add_countdown("周会", "2026-10-01", "countdown",
                                        remind=1, remind_at="09:00", repeat="week")
        # 2026-10-22 是周四：下次发生 10-29？不，10-22 本身就是下一次（今天）
        due = self.storage.due_countdown_reminders("2026-10-21", "09:00")  # 提前一天
        self.assertEqual([d["uid"] for d in due], [row["uid"]])
        self.storage.mark_countdown_reminded(row["uid"], "2026-10-21")
        # 下一周同一天会再提醒（reminded_on 记的是触发日）
        self.assertEqual([d["uid"] for d in
                          self.storage.due_countdown_reminders("2026-10-28", "09:00")],
                         [row["uid"]])

    def test_reminder_fires_once(self):
        row = self.storage.add_countdown("上线", "2026-12-01", "countdown",
                                        remind=3, remind_at="09:00")
        self.assertEqual(self.storage.due_countdown_reminders("2026-11-28", "08:59"), [])
        due = self.storage.due_countdown_reminders("2026-11-28", "09:00")
        self.assertEqual([d["uid"] for d in due], [row["uid"]])
        self.storage.mark_countdown_reminded(row["uid"], "2026-11-28")
        self.assertEqual(self.storage.due_countdown_reminders("2026-11-28", "23:00"), [])

    def test_lunar_storage_keeps_month_day(self):
        """农历条目存的是月日本身；day 是换算出的公历锚点。"""
        if not cd.lunar_available():
            self.skipTest("未安装 lunar_python")
        solar = cd.lunar_next_solar(12, 8)
        row = self.storage.add_countdown("腊八", solar.isoformat(), "countdown",
                                        repeat="year", lunar=1, lunar_m=12, lunar_d=8)
        self.assertTrue(row["lunar"])
        self.assertEqual((row["lunar_m"], row["lunar_d"]), (12, 8))
        self.assertEqual(cd.lunar_text(row["lunar_m"], row["lunar_d"]), "腊月初八")

    def test_cover_refs(self):
        """封面引用数 = 活着指向它的条目数：设上算 1、换掉旧图归零、删条目归零。"""
        row = self.storage.add_countdown("旅行", "2026-10-01")
        tmp = os.path.join(notes_mod.tmp_dir(self.storage), "cover-test.png")
        with open(tmp, "wb") as f:
            f.write(b"cover-bytes" * 20)
        blob, _ = notes_mod.ingest_tmp(self.storage, tmp, "cover.png")
        sha = blob["sha256"]
        self.assertEqual(self.storage.get_blob(sha)["refs"], 0)
        self.storage.set_countdown_cover(row["uid"], blob)
        self.assertEqual(self.storage.get_blob(sha)["refs"], 1)
        self.storage.clear_countdown_cover(row["uid"])
        self.assertEqual(self.storage.get_blob(sha)["refs"], 0)
        # 再挂一次，然后删条目：引用也要释放
        self.storage.set_countdown_cover(row["uid"], blob)
        self.storage.delete_countdown(row["uid"])
        self.assertEqual(self.storage.get_blob(sha)["refs"], 0)

    def test_cover_auto_pull_policy(self):
        """封面和笔记图片走同一条补拉策略：引用成立后小图自动 pending，超预算才 missing。"""
        row = self.storage.add_countdown("封面", "2026-12-01")
        tmp = os.path.join(notes_mod.tmp_dir(self.storage), "c.png")
        with open(tmp, "wb") as f:
            f.write(b"cover-bytes" * 20)
        blob, _ = notes_mod.ingest_tmp(self.storage, tmp, "cover.png")
        sha = blob["sha256"]
        self.assertEqual(notes_mod.queue_policy_for(self.storage, sha, blob["size"]), "missing")
        self.storage.set_countdown_cover(row["uid"], blob)
        self.assertEqual(notes_mod.queue_policy_for(self.storage, sha, blob["size"]), "pending")
        # 超过自动拉取预算仍是 missing（省下行费）
        self.assertEqual(
            notes_mod.queue_policy_for(self.storage, sha, blob["size"], limit_bytes=1), "missing")

    def test_snapshot_roundtrip_and_format(self):
        # 本机写（device_id 空）出端要盖上设备戳，LWW 平局才有 tie-break
        self.storage.add_countdown("考试", "2026-11-20", "countdown", device_id="")
        snap = sync.build_snapshot(self.storage, "devA", "default")
        self.assertEqual(snap["format"], sync.SNAPSHOT_FORMAT)
        self.assertEqual(snap["countdowns"][0]["device_id"], "devA")
        back = sync.parse_snapshot(sync.snapshot_bytes(snap))
        self.assertEqual(back["countdowns"][0]["title"], "考试")

    def test_old_snapshot_still_readable(self):
        """format 1（没有 countdowns 域）的老快照必须还能解析——不然一升级就拉不动。"""
        old = {"format": 1, "notes": [], "attachments": [], "blobs": [], "uploads": []}
        got = sync.parse_snapshot(sync.snapshot_bytes(old))
        self.assertNotIn("countdowns", got)

    def test_merge_newer_wins_and_tombstone(self):
        row = self.storage.add_countdown("纪念", "2020-05-01", "anniversary")
        local = {r["uid"]: r for r in self.storage.snapshot_rows()["countdowns"]}
        remote = dict(row)
        remote["title"] = "改过的名字"
        remote["rev_at"] = int(row["rev_at"]) + 1_000_000
        remote["device_id"] = "devB"
        plan = sync.merge_rows(local, [remote], my_device="devA",
                               content=sync.countdown_content)
        for r in plan["apply"]:
            self.storage.apply_remote_countdown(r)
        self.assertEqual(self.storage.get_countdown(row["uid"])["title"], "改过的名字")
        # 墓碑同样是普通写：远端删了、时间更新，本地就该消失
        grave = dict(remote)
        grave["deleted_at"] = int(remote["rev_at"]) + 1
        grave["rev_at"] = int(remote["rev_at"]) + 1
        local = {r["uid"]: r for r in self.storage.snapshot_rows()["countdowns"]}
        plan = sync.merge_rows(local, [grave], my_device="devA",
                               content=sync.countdown_content)
        for r in plan["apply"]:
            self.storage.apply_remote_countdown(r)
        self.assertEqual(self.storage.list_countdowns(), [])


class RouteAndPageContractTest(unittest.TestCase):
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def _read(self, *parts):
        with open(os.path.join(self.ROOT, *parts), encoding="utf-8") as f:
            return f.read()

    def test_api_routes(self):
        src = self._read("vigil", "api", "__init__.py")
        for path in ("/api/countdowns", "/cover"):
            self.assertIn(path, src)
        self.assertIn("CountdownApiMixin", src)

    def test_page_registered(self):
        routes = self._read("frontend", "src", "lib", "routes.js")
        self.assertIn("countdown:", routes)
        self.assertIn("'countdown'", routes)
        # 只登记 PAGES 不加解析分支 = 打开链接落回首页（真踩过，别只查关键词）
        self.assertIn("h.startsWith('#/countdown')", routes)
        self.assertIn("CountdownPage", self._read("frontend", "src", "App.jsx"))
        self.assertIn("#/countdown", self._read("vigil", "launcher.py"))
        self.assertIn("#/countdown", self._read("frontend", "src", "components", "CommandPalette.jsx"))

    def test_one_implementation_of_the_math(self):
        """日期数学只在后端：前端两处都读接口给的 days_left / days_since，不自己算。"""
        shared = self._read("frontend", "src", "features", "countdown", "dates.js")
        self.assertIn("item.days_left", shared)
        self.assertIn("item.days_since", shared)
        # 前端不许再拿 dayjs 做「相差几天」的日期数学（循环/农历会算出两套结果）
        self.assertNotIn("diff(", shared)
        for page in ("pages/CountdownPage.jsx", "pages/HomePage.jsx"):
            src = self._read("frontend", "src", *page.split("/"))
            self.assertIn("features/countdown/dates.js", src,
                          f"{page} 没有复用统一的显示口径")
            self.assertNotIn("daysOf(", src, f"{page} 还在自己算天数")

    def test_detail_progress_contract(self):
        """无 DOM 运行器，用源码守卫锁后端进度入口、完整封面与单一关闭入口。"""
        page = self._read("frontend", "src", "pages", "CountdownPage.jsx")
        shared = self._read("frontend", "src", "features", "countdown", "dates.js")
        style = self._read("frontend", "src", "styles", "countdown.css")
        self.assertIn('role="progressbar"', page)
        self.assertIn("cd-prog-track", page)
        self.assertNotIn("cd-card-prog", page)   # 贴底边的薄条会被圆角裁断，已改成信息区内一行
        self.assertIn("item?.progress", shared)
        self.assertNotIn("subtract(", shared)
        self.assertNotIn("cd-detail-close", page)
        cover = style.split(".cd-detail-cover-img {", 1)[1].split("}", 1)[0]
        self.assertIn("object-fit: contain", cover)
        # 滚动条伸进页面右侧留白，不再挤占卡片宽度（否则左右留白不齐、有无滚动条还左右跳）
        self.assertIn("scrollbar-gutter: stable", style)
        self.assertIn("margin-right: -12px", style)
        self.assertIn('value: 1, label: \'提前 1 天\'', page)

    def test_repeat_and_lunar_wired(self):
        page = self._read("frontend", "src", "pages", "CountdownPage.jsx")
        self.assertIn("repeat", page)
        self.assertIn("lunarInfo", page)
        self.assertIn("lunar_m", page)          # 农历是「选月日」，不是选公历再反推
        api = self._read("vigil", "api", "countdowns.py")
        self.assertIn("next_day", api)
        self.assertIn("days_left", api)


if __name__ == "__main__":
    unittest.main()
