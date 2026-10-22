"""人生进度（vigil/life.py + life 设置域 + #/life 接口）。

锁的都是「错了会静默给出一个像模像样的假数字」的地方：
- 周岁没过生日不许算长一岁、2/29 生日在平年要回落 2/28（否则那年没有生日）；
- 一周从周一起算（与首页「本周轨迹」同口径），周日不许被算进上一周；
- 工作日计数要精确到「从今天到退休日」的首尾两天，不能整周抹平；
- 闰年本年总天数 366，百分比不能按 365 硬算；
- 缺 lunar_python 时农历那一块缺席但**不许**按公历顶替；
- 未来日期 / 越界岁数一律被 life_view 挡回默认值（否则进度条会出现负数）。
"""
import json
import os
import shutil
import tempfile
import unittest
from datetime import date, datetime
from unittest import mock

from vigil import life as life_mod
from vigil.settings_contract import DEFAULTS, life_view
from vigil.storage import Storage

CFG = {"birth_day": "1995-03-12", "lifespan": 80, "retire_age": 60, "work_days": 5}
TODAY = date(2026, 10, 17)      # 周六
NOW = datetime(2026, 10, 17, 15, 42)


class DateMathTest(unittest.TestCase):
    def test_age_before_birthday_does_not_tick(self):
        self.assertEqual(life_mod.age_on(date(1995, 3, 12), date(2026, 3, 11)), 30)
        self.assertEqual(life_mod.age_on(date(1995, 3, 12), date(2026, 3, 12)), 31)

    def test_leap_day_anniversary_falls_back(self):
        # 2/29 生日在平年落 2/28：不回落会抛 ValueError，那一年直接「没有生日」
        self.assertEqual(life_mod._plus_years(date(2000, 2, 29), 1), date(2001, 2, 28))
        # 2026 年 2/29 不存在 → 当年生日按 2/28 过；过了 3/1 就排到下一个可过的日子
        self.assertEqual(life_mod._next_anniv(date(2000, 2, 29), date(2026, 2, 1)),
                         date(2026, 2, 28))
        self.assertEqual(life_mod._next_anniv(date(2000, 2, 29), date(2026, 3, 1)),
                         date(2027, 2, 28))

    def test_workdays_count_is_exact_on_edges(self):
        self.assertEqual(life_mod._workdays_between(date(2026, 10, 12), date(2026, 10, 19), 5), 5)
        self.assertEqual(life_mod._workdays_between(date(2026, 10, 14), date(2026, 10, 19), 5), 3)
        self.assertEqual(life_mod._workdays_between(date(2026, 10, 16), date(2026, 10, 19), 5), 1)
        self.assertEqual(life_mod._workdays_between(date(2026, 10, 16), date(2026, 10, 19), 6), 2)
        self.assertEqual(life_mod._workdays_between(date(2026, 10, 19), date(2026, 10, 12), 5), 0)
        self.assertEqual(life_mod._workdays_between(date(2026, 10, 12), date(2026, 10, 19), 0), 0)


class RhythmTest(unittest.TestCase):
    def _by_key(self, rows):
        return {r["key"]: r for r in rows}

    def test_week_starts_on_monday(self):
        rows = self._by_key(life_mod.rhythm(datetime(2026, 10, 18, 0, 30)))   # 周日
        self.assertEqual(rows["week"]["span"], "10-12 ~ 10-18")
        self.assertEqual(rows["week"]["elapsed"], "6 天")

    def test_sunday_is_not_counted_into_previous_week(self):
        rows = self._by_key(life_mod.rhythm(datetime(2026, 10, 19, 8, 0)))    # 下周一
        self.assertEqual(rows["week"]["span"], "10-19 ~ 10-25")
        self.assertEqual(rows["week"]["elapsed"], "8 小时")

    def test_leap_year_counts_all_366_days(self):
        leap = self._by_key(life_mod.rhythm(datetime(2028, 12, 31, 12, 0)))
        self.assertEqual(leap["year"]["elapsed"], "366 天")
        self.assertEqual(leap["year"]["pct"], 100.0)
        plain = self._by_key(life_mod.rhythm(datetime(2027, 12, 31, 12, 0)))
        self.assertEqual(plain["year"]["elapsed"], "365 天")

    def test_month_boundary_and_day(self):
        rows = self._by_key(life_mod.rhythm(datetime(2026, 2, 28, 23, 59)))
        self.assertEqual(rows["month"]["span"], "2 月")
        self.assertEqual(rows["month"]["elapsed"], "28 天")     # 2026 平年：2 月只有 28 天
        self.assertEqual(rows["month"]["left"], "就是最后一天")
        self.assertEqual(rows["day"]["span"], "周六")
        self.assertEqual(rows["day"]["pct"], 99.9)

    def test_month_uses_day_of_month(self):
        # 17 号就是「过了 17 格」，不是「过了 16 天几小时」——用户数的是月历上的日子
        rows = self._by_key(life_mod.rhythm(datetime(2026, 10, 17, 15, 42)))
        self.assertEqual(rows["month"]["elapsed"], "17 天")
        self.assertEqual(rows["month"]["left"], "14 天")
        self.assertEqual(rows["month"]["pct"], 54.8)

    def test_live_rows_expose_seconds(self):
        """前端拿 elapsed_sec/total_sec 自己往前推秒（只做加减）：这两个数必须与 pct 同源。"""
        rows = self._by_key(life_mod.rhythm(datetime(2026, 10, 17, 15, 42)))
        self.assertEqual(rows["day"]["tick"], "sec")
        self.assertEqual(rows["week"]["tick"], "sec")
        self.assertEqual(rows["month"]["tick"], "day")
        self.assertEqual(rows["day"]["elapsed_sec"], 15 * 3600 + 42 * 60)
        self.assertEqual(rows["day"]["total_sec"], 86400)
        self.assertEqual(rows["month"]["elapsed_sec"], 17 * 86400)
        self.assertEqual(rows["month"]["total_sec"], 31 * 86400)
        for key in ("day", "week", "month", "year"):
            row = rows[key]
            self.assertAlmostEqual(row["pct"],
                                   row["elapsed_sec"] / row["total_sec"] * 100, places=1)


class LifeBarTest(unittest.TestCase):
    def test_progress_and_ticks(self):
        bar = life_mod.life_bar(CFG, TODAY)
        self.assertTrue(bar["ok"])
        self.assertEqual(bar["age"], 31)
        self.assertEqual(bar["lived_days"], (TODAY - date(1995, 3, 12)).days)
        self.assertEqual(bar["end_day"], "2075-03-12")
        self.assertEqual([t["age"] for t in bar["ticks"]], list(range(0, 81, 10)))
        self.assertEqual(bar["ticks"][-1]["at"], 100.0)
        self.assertEqual(bar["marker"]["label"], "退休 60")
        self.assertEqual(bar["milestone"]["label"], "40 岁")
        # 当前这一岁的起点：悬停提示与页脚都靠它说明「8.5% 是从哪天算起的」
        self.assertEqual(bar["age_start"], "2026-03-12")

    def test_missing_or_future_birth_is_not_configured(self):
        self.assertFalse(life_mod.life_bar({}, TODAY)["ok"])
        self.assertFalse(life_mod.life_bar({**CFG, "birth_day": "2099-01-01"}, TODAY)["ok"])

    def test_past_lifespan_clamps_to_full(self):
        bar = life_mod.life_bar({**CFG, "birth_day": "1900-01-01"}, TODAY)
        self.assertEqual(bar["pct"], 100.0)
        self.assertEqual(bar["left_days"], 0)


class StatsTest(unittest.TestCase):
    def test_values_scale_with_days_lived(self):
        young = {s["key"]: s["value"] for s in life_mod.life_stats(CFG, TODAY)}
        older = {s["key"]: s["value"] for s in
                 life_mod.life_stats({**CFG, "birth_day": "1970-01-01"}, TODAY)}
        self.assertEqual(set(young), {"weekend", "meal", "sleep", "fullmoon", "heart", "breath"})
        for key in young:
            self.assertGreater(older[key], young[key])
        self.assertEqual(young["meal"], young["weekend"] * 0 + (TODAY - date(1995, 3, 12)).days * 3)

    def test_empty_without_birth(self):
        self.assertEqual(life_mod.life_stats({}, TODAY), [])


class RetireTest(unittest.TestCase):
    def test_counts_down_to_retirement(self):
        info = life_mod.retire_info(CFG, TODAY)
        self.assertTrue(info["ok"])
        self.assertEqual(info["retire_day"], "2055-03-12")
        self.assertFalse(info["passed"])
        self.assertEqual(info["days_left"], (date(2055, 3, 12) - TODAY).days)
        self.assertGreater(info["workdays_left"], 0)
        self.assertLess(info["pct"], 100.0)

    def test_already_retired_shows_no_negative(self):
        info = life_mod.retire_info({**CFG, "birth_day": "1950-01-01"}, TODAY)
        self.assertTrue(info["passed"])
        self.assertEqual(info["days_left"], 0)
        self.assertEqual(info["workdays_left"], 0)
        self.assertEqual(info["pct"], 100.0)
        self.assertEqual(info["left_text"], "就是现在")


class BirthdayTest(unittest.TestCase):
    def test_next_solar_birthday(self):
        info = life_mod.birthday_info(CFG, TODAY)
        self.assertEqual(info["solar_day"], "2027-03-12")
        self.assertEqual(info["solar_left"], (date(2027, 3, 12) - TODAY).days)
        self.assertEqual(info["turning"], 32)

    def test_on_birthday_day_counts_zero(self):
        info = life_mod.birthday_info(CFG, date(2026, 3, 12))
        self.assertEqual(info["solar_left"], 0)
        self.assertEqual(info["turning"], 31)

    def test_lunar_never_fakes_solar(self):
        info = life_mod.birthday_info(CFG, TODAY)
        lunar = info["lunar"]
        self.assertEqual(lunar["available"], life_mod.lunar_available())
        if not lunar["available"]:
            self.assertEqual(lunar["text"], "")
            return
        self.assertTrue(lunar["text"])
        self.assertGreaterEqual(lunar["days_left"], 0)
        # 农历生日与公历生日不是同一天（同一天说明根本没换算，是拿公历糊的）
        self.assertNotEqual(lunar["next_day"], info["solar_day"])

    def test_primary_follows_input_mode_not_display_mode(self):
        """按哪种历录入就按哪种倒数；紧迫感模式不许把口径翻过去。"""
        solar = life_mod.birthday_info({**CFG, "birth_mode": "solar"}, TODAY)
        self.assertEqual(solar["primary"], "solar")
        self.assertEqual(solar["next_day"], solar["solar_day"])
        if not life_mod.lunar_available():
            self.skipTest("缺 lunar_python")
        lunar = life_mod.birthday_info({**CFG, "birth_mode": "lunar"}, TODAY)
        self.assertEqual(lunar["primary"], "lunar")
        self.assertEqual(lunar["next_day"], lunar["lunar"]["next_day"])
        self.assertEqual(lunar["days_left"], lunar["lunar"]["days_left"])
        # 紧迫感只是显示开关：开着关着算出来的生日必须一模一样
        on = life_mod.birthday_info({**CFG, "birth_mode": "lunar", "urgency": True}, TODAY)
        self.assertEqual(on, lunar)
        # 兜底：农历换算不可用时退回公历，不许报错也不许空白
        broken = life_mod.birthday_info({**CFG, "birth_mode": "lunar", "birth_day": "1995-03-12"}, TODAY)
        self.assertIn(broken["primary"], ("solar", "lunar"))

    def test_lunar_countdown_matches_countdown_engine(self):
        """与倒数日同一套农历换算：同一个农历月日，两边算出的下一次必须是同一天。"""
        if not life_mod.lunar_available():
            self.skipTest("缺 lunar_python")
        from vigil import countdowns as cd
        info = life_mod.birthday_info({**CFG, "birth_mode": "lunar"}, TODAY)
        got = life_mod.solar_to_lunar("1995-03-12")
        self.assertTrue(got)
        lm, ld = got
        item = {"day": "1995-03-12", "repeat": "year", "lunar": True,
                "lunar_m": lm, "lunar_d": ld}
        self.assertEqual(cd.next_occurrence(item, TODAY).isoformat(), info["lunar"]["next_day"])

    def test_lunar_age_advances_on_lunar_birthday(self):
        """按农历录入就得在农历生日那天长一岁：前一天还是 31，当天就是 32。"""
        if not life_mod.lunar_available():
            self.skipTest("缺 lunar_python")
        cfg = {**CFG, "birth_mode": "lunar"}      # 1995-03-12 = 农历二月十二
        before = life_mod.birthday_info(cfg, date(2027, 3, 18))
        on = life_mod.birthday_info(cfg, date(2027, 3, 19))
        self.assertEqual(before["age"], 31)
        self.assertEqual(before["turning"], 32)
        self.assertEqual(on["age"], 32)
        self.assertEqual(on["days_left"], 0)
        # 公历口径下这两天都是 32（3/12 已过），农历口径晚一周——两套不能混着报
        solar = life_mod.birthday_info({**CFG, "birth_mode": "solar"}, date(2027, 3, 18))
        self.assertEqual(solar["age"], 32)


class QuoteTest(unittest.TestCase):
    def test_same_day_same_line(self):
        self.assertEqual(life_mod.quote_of(TODAY), life_mod.quote_of(TODAY))

    def test_every_line_has_source(self):
        self.assertGreaterEqual(len(life_mod.QUOTES), 12)
        for text, source in life_mod.QUOTES:
            self.assertTrue(text.strip() and source.strip())

    def test_rotates_across_days(self):
        seen = {life_mod.quote_of(date(2026, 10, d))["text"] for d in range(1, 29)}
        self.assertGreater(len(seen), 1)


class LunarBirthTest(unittest.TestCase):
    """农历录入：公历由农历反推并写回 birth_day，公历仍是唯一真源。"""

    def test_lunar_mode_derives_solar(self):
        got = life_view({"birth_mode": "lunar", "lunar_year": 1998,
                         "lunar_month": 6, "lunar_day": 12})
        if not life_mod.lunar_available():
            self.skipTest("缺 lunar_python")
        self.assertEqual(got["birth_day"], "1998-08-03")
        # 反推出来的公历日期要能喂回轴里（周岁按公历算，不是按农历年份猜）
        self.assertEqual(life_mod.life_bar(got, TODAY)["age"], 28)

    def test_incomplete_triple_stays_empty(self):
        got = life_view({"birth_mode": "lunar", "lunar_year": 1998,
                         "lunar_month": 0, "lunar_day": 0, "birth_day": ""})
        self.assertEqual(got["birth_day"], "")

    def test_switching_to_lunar_seeds_from_existing_solar(self):
        """一切农历就把生日清空 = 用户眼里的「我数据没了」：先用已有公历反推种上。"""
        got = life_view({"birth_mode": "lunar", "birth_day": "1998-08-03"})
        if not life_mod.lunar_available():
            self.skipTest("缺 lunar_python")
        self.assertEqual((got["lunar_year"], got["lunar_month"], got["lunar_day"]),
                         (1998, 6, 12))
        self.assertEqual(got["birth_day"], "1998-08-03")

    def test_leap_month_option_only_exists_that_year(self):
        if not life_mod.lunar_available():
            self.skipTest("缺 lunar_python")
        with_leap = life_mod.birth_form({"lunar_year": 1998}, TODAY)
        self.assertEqual(with_leap["leap_month"], 5)
        self.assertIn("闰五月", [m["label"] for m in with_leap["months"]])
        without = life_mod.birth_form({"lunar_year": 2026}, TODAY)
        self.assertEqual(without["leap_month"], 0)
        self.assertNotIn("闰五月", [m["label"] for m in without["months"]])
        self.assertEqual(len(without["months"]), 12)

    def test_birth_form_previews_and_keeps_defaults(self):
        form = life_mod.birth_form({}, TODAY)
        self.assertEqual(form["mode"], "solar")
        self.assertTrue(form["available"])
        self.assertEqual(form["years"][0], TODAY.year)
        self.assertEqual(form["years"][-1], 1900)
        self.assertEqual(len(form["days"]), 30)


class QuoteSwapTest(unittest.TestCase):
    """「换一句」：一言成功就用它，失败静默回落本地——永远给得出一句能显示的话。"""

    def test_online_quote_is_used(self):
        with mock.patch.object(life_mod, "_hitokoto",
                               return_value={"text": "人生如逆旅", "source": "苏轼"}):
            quote, online = life_mod.swap_quote(TODAY)
        self.assertTrue(online)
        self.assertEqual(quote, {"text": "人生如逆旅", "source": "苏轼"})

    def test_offline_falls_back_locally(self):
        with mock.patch.object(life_mod, "_hitokoto", side_effect=OSError("no net")):
            quote, online = life_mod.swap_quote(TODAY)
        self.assertFalse(online)
        self.assertIn((quote["text"], quote["source"]), life_mod.QUOTES)
        # 与当天「每日一句」错开一格，点了不该还是同一句
        self.assertNotEqual(quote["text"], life_mod.quote_of(TODAY)["text"])

    def test_hitokoto_payload_composes_source(self):
        payload = {"hitokoto": "人生如逆旅，我亦是行人", "from": "临江仙", "from_who": "苏轼"}
        fake = mock.MagicMock()
        fake.__enter__.return_value = fake
        fake.read.return_value = json.dumps(payload).encode("utf-8")
        with mock.patch("urllib.request.urlopen", return_value=fake):
            got = life_mod._hitokoto()
        self.assertEqual(got["text"], "人生如逆旅，我亦是行人")
        self.assertEqual(got["source"], "苏轼《临江仙》")

    def test_empty_payload_is_rejected(self):
        fake = mock.MagicMock()
        fake.__enter__.return_value = fake
        fake.read.return_value = json.dumps({"hitokoto": "   "}).encode("utf-8")
        with mock.patch("urllib.request.urlopen", return_value=fake):
            self.assertIsNone(life_mod._hitokoto())


class SettingsViewTest(unittest.TestCase):
    def test_clamps_out_of_range(self):
        got = life_view({"birth_day": "1995-03-12", "lifespan": 999,
                         "retire_age": 3, "work_days": 99})
        self.assertEqual(got["lifespan"], 120)
        self.assertEqual(got["retire_age"], 40)
        self.assertEqual(got["work_days"], 7)

    def test_rejects_future_and_junk_dates(self):
        self.assertEqual(life_view({"birth_day": "2099-01-01"})["birth_day"], "")
        self.assertEqual(life_view({"birth_day": "not-a-day"})["birth_day"], "")
        self.assertEqual(life_view(None), dict(DEFAULTS["life"]))

    def test_urgency_is_a_display_flag_only(self):
        """紧迫感模式只换显示：开着它，算出来的进度与关着它一模一样。"""
        on = life_view({**CFG, "urgency": True})
        off = life_view({**CFG, "urgency": False})
        self.assertTrue(on["urgency"])
        self.assertEqual({k: v for k, v in on.items() if k != "urgency"},
                         {k: v for k, v in off.items() if k != "urgency"})
        self.assertEqual(life_mod.overview(on, NOW)["life"], life_mod.overview(off, NOW)["life"])


class ApiWiringTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="vigil-life-")
        self.storage = Storage(os.path.join(self.dir, "t.db"))

    def tearDown(self):
        # 不先 close，Windows 上库文件被占着，rmtree(ignore_errors) 会静默留一堆残目录
        self.storage.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _api(self):
        from vigil.api import Api
        from vigil.notify import Notifier

        class _NoScheduler:
            def __getattr__(self, _name):
                return lambda *a, **kw: None

        return Api(self.storage, _NoScheduler(), Notifier(self.storage), self_port=8686)

    def test_overview_reflects_saved_birth_day(self):
        api = self._api()
        self.assertFalse(api.life_overview(None, {}, None)[1]["configured"])
        api.save_settings(None, None, {"life": {"birth_day": "1995-03-12"}})
        _status, data = api.life_overview(None, {"now": ["2026-10-17T15:42"]}, None)
        self.assertTrue(data["configured"])
        self.assertEqual(data["life"]["age"], 31)
        self.assertEqual(data["settings"]["birth_day"], "1995-03-12")

    def test_partial_save_keeps_other_fields(self):
        api = self._api()
        api.save_settings(None, None, {"life": {**CFG}})
        api.save_settings(None, None, {"life": {"lifespan": 90}})
        got = self.storage.get_setting("life")
        self.assertEqual(got["lifespan"], 90)
        self.assertEqual(got["birth_day"], "1995-03-12")


class FrontendContractTest(unittest.TestCase):
    """前后端形状与入口清单的文本契约（漏一处 = 页面打不开或搜不到）。"""

    def _read(self, *parts):
        with open(os.path.join(os.path.dirname(__file__), "..", *parts),
                  encoding="utf-8") as f:
            return f.read()

    def test_route_registered(self):
        api_init = self._read("vigil", "api", "__init__.py")
        self.assertIn("self.life_overview", api_init)
        self.assertIn("self.life_quote", api_init)
        self.assertIn("/api/life/quote", self._read("frontend", "src", "pages", "LifePage.jsx"))

    def test_page_registered_everywhere(self):
        routes = self._read("frontend", "src", "lib", "routes.js")
        self.assertIn("'#/life'", routes)
        self.assertIn("page: 'life'", routes)
        self.assertIn("'life'", routes)
        # 工具箱卡片已收口到 routes.js 的 TOOLBOX_GROUPS；ToolboxPage 只按 key 渲染，
        # 不再出现 #/life 字面量（旧的文本断言会误伤单源实现）
        self.assertIn("key: 'life'", routes)
        self.assertIn("go-life", self._read("frontend", "src", "components", "CommandPalette.jsx"))
        self.assertIn('"#/life"', self._read("vigil", "launcher.py"))
        self.assertIn("page === 'life'", self._read("frontend", "src", "App.jsx"))
        # 关于页与 README 是「功能名」清单（不带 hash），两边口径要一致
        self.assertIn("人生进度", self._read("frontend", "src", "pages", "AboutPage.jsx"))
        self.assertIn("人生进度", self._read("README.md"))


if __name__ == "__main__":
    unittest.main()
