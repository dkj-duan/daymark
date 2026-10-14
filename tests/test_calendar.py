"""日历（cal 域）测试：节假日抓取缓存 / 黄历降级 / 月视图与日详情契约。

锁两条产品规矩：
① 公共 API 每年只调一次——成功即永久缓存，失败 30 分钟退避（不轰炸接口）；
② 缺 lunar_python 时主路径照常（只是没有农历/宜忌层）。
用临时文件库 + 假抓取器，全程不碰网络。
"""
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from vigil import cal_tools  # noqa: E402
from vigil.api import Api, ApiError  # noqa: E402
from vigil.notify import Notifier  # noqa: E402
from vigil.scheduler import Scheduler  # noqa: E402
from vigil.storage import Storage  # noqa: E402

# 假接口数据（形状对齐 timor.tech /api/holiday/year）：节日放假日 + 调休补班日
YEAR_2026 = {
    "code": 0,
    "holiday": {
        "01-01": {"holiday": True, "name": "元旦", "wage": 3, "date": "2026-01-01"},
        "01-04": {"holiday": False, "name": "元旦后补班", "wage": 1,
                  "after": True, "target": "元旦", "date": "2026-01-04"},
        "02-17": {"holiday": True, "name": "初一", "wage": 3, "date": "2026-02-17"},
        "10-01": {"holiday": True, "name": "国庆节", "wage": 3, "date": "2026-10-01"},
        "10-10": {"holiday": False, "name": "国庆节后补班", "wage": 1,
                  "after": True, "target": "国庆节", "date": "2026-10-10"},
    },
}


class FakeFetcher:
    """假抓取器：计数调用次数，可切换为失败。"""

    def __init__(self, data=None, boom=False):
        self.calls = 0
        self.data = data or YEAR_2026
        self.boom = boom

    def __call__(self, year):
        self.calls += 1
        if self.boom:
            raise OSError("网络不通")
        return self.data


class CalendarCacheTest(unittest.TestCase):
    """① 不重复调用公共 API：成功永久缓存、失败退避重试。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.storage = Storage(os.path.join(self.tmp.name, "test.db"))
        self.addCleanup(self.storage.close)

    def test_year_fetched_once_then_cached(self):
        fetcher = FakeFetcher()
        r1 = cal_tools.ensure_year(self.storage, 2026, fetcher=fetcher)
        self.assertTrue(r1["ok"])
        self.assertTrue(r1["fetched"])
        self.assertEqual(fetcher.calls, 1)
        # 第二次：纯本地，不碰网络
        r2 = cal_tools.ensure_year(self.storage, 2026, fetcher=fetcher)
        self.assertTrue(r2["ok"])
        self.assertFalse(r2["fetched"])
        self.assertEqual(fetcher.calls, 1)

    def test_holiday_and_makeup_mapping(self):
        cal_tools.ensure_year(self.storage, 2026, fetcher=FakeFetcher())
        hol = self.storage.cal_day("2026-10-01")
        self.assertEqual(hol["day_type"], "holiday")
        self.assertEqual(hol["holiday"], "国庆节")
        mk = self.storage.cal_day("2026-10-10")
        self.assertEqual(mk["day_type"], "makeup")   # 调休补班：要上班
        self.assertEqual(mk["target"], "国庆节")
        self.assertEqual(mk["holiday"], "")
        # 普通日不落行
        self.assertIsNone(self.storage.cal_day("2026-10-13"))

    def test_failure_backoff_then_retry(self):
        fetcher = FakeFetcher(boom=True)
        r1 = cal_tools.ensure_year(self.storage, 2026, fetcher=fetcher)
        self.assertFalse(r1["ok"])
        self.assertEqual(fetcher.calls, 1)
        # 退避期内：不重复调用
        r2 = cal_tools.ensure_year(self.storage, 2026, fetcher=fetcher)
        self.assertFalse(r2["ok"])
        self.assertEqual(fetcher.calls, 1)
        # 把失败时间戳拨回 31 分钟前 → 允许重试；这次成功后永久缓存
        self.storage.cal_meta_set(
            "year:2026:fail", str(int(time.time() * 1000) - 31 * 60_000))
        fetcher.boom = False
        r3 = cal_tools.ensure_year(self.storage, 2026, fetcher=fetcher)
        self.assertTrue(r3["ok"])
        self.assertEqual(fetcher.calls, 2)
        cal_tools.ensure_year(self.storage, 2026, fetcher=fetcher)
        self.assertEqual(fetcher.calls, 2)

    def test_future_year_not_fetched(self):
        """下一年不拉取（安排年底才发布）：静默跳过，一次接口都不打、不报错。"""
        import datetime as _dt
        y = _dt.date.today().year + 1
        fetcher = FakeFetcher(data={"code": 0, "holiday": {}})
        r = cal_tools.ensure_year(self.storage, y, fetcher=fetcher)
        self.assertTrue(r["ok"])
        self.assertFalse(r["fetched"])
        self.assertEqual(r["message"], "")          # 不给任何提示，不吓人
        self.assertEqual(fetcher.calls, 0)          # 不打接口
        self.assertIsNone(self.storage.cal_meta_get(f"year:{y}:fail"))
        self.assertIsNone(self.storage.cal_meta_get(f"year:{y}:pending"))

    def test_empty_payload_current_year_is_pending(self):
        """今年接口还没数据 = 安排尚未发布：不算失败、按天复查。"""
        import datetime as _dt
        y = _dt.date.today().year
        fetcher = FakeFetcher(data={"code": 0, "holiday": {}})
        r = cal_tools.ensure_year(self.storage, y, fetcher=fetcher)
        self.assertTrue(r["ok"])
        self.assertFalse(r["published"])
        self.assertIn("尚未发布", r["message"])
        self.assertIsNone(self.storage.cal_meta_get(f"year:{y}:fail"))  # 不留 fail 台账
        # 24 小时内不复查（不重复调 API）
        cal_tools.ensure_year(self.storage, y, fetcher=fetcher)
        self.assertEqual(fetcher.calls, 1)
        # 把 pending 时间戳拨回 25 小时前 → 允许复查
        self.storage.cal_meta_set(
            f"year:{y}:pending", str(int(time.time() * 1000) - 25 * 3600_000))
        cal_tools.ensure_year(self.storage, y, fetcher=fetcher)
        self.assertEqual(fetcher.calls, 2)

    def test_empty_payload_past_year_marks_failure(self):
        fetcher = FakeFetcher(data={"code": 0, "holiday": {}})
        r = cal_tools.ensure_year(self.storage, 2020, fetcher=fetcher)
        self.assertFalse(r["ok"])
        self.assertIsNone(self.storage.cal_meta_get("year:2020"))


class LunarTest(unittest.TestCase):
    """② 黄历本地计算 + 缺包降级。"""

    def test_lunar_shape(self):
        if not cal_tools.lunar_available():
            self.skipTest("lunar_python 未安装（可选依赖）")
        info = cal_tools.lunar_info("2026-02-17")
        self.assertEqual(info["festivals"], ["春节"])
        self.assertTrue(info["gz_year"] and info["shengxiao"])
        self.assertTrue(info["lunar_day"].startswith("初一"))
        info2 = cal_tools.lunar_info("2026-10-13")
        self.assertTrue(info2["lunar_day"])
        self.assertTrue(info2["yi"] and info2["ji"])
        self.assertIn(info2["chong"], ("鼠", "牛", "虎", "兔", "龙", "蛇",
                                       "马", "羊", "猴", "鸡", "狗", "猪"))

    def test_lunar_degrade_returns_empty(self):
        old = cal_tools._lunar_cache
        cal_tools._lunar_cache = False   # 模拟缺包
        try:
            self.assertEqual(cal_tools.lunar_info("2026-10-13"), {})
            self.assertFalse(cal_tools.lunar_available())
        finally:
            cal_tools._lunar_cache = old

    def test_cell_label_priority(self):
        info = {"festivals": ["中秋节"], "term": "寒露", "lunar_day": "十五",
                "lunar_month": "八月"}
        self.assertEqual(cal_tools.cell_label(info, "中秋节"), "中秋节")
        self.assertEqual(cal_tools.cell_label({"term": "寒露", "lunar_day": "十五"},
                                              ""), "寒露")
        self.assertEqual(cal_tools.cell_label({"lunar_day": "初一",
                                               "lunar_month": "九月"}, ""), "九月")


class CalendarApiTest(unittest.TestCase):
    """月视图 / 日详情：形状契约 + 跨入口不重复调 API。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "test.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.api = Api(self.storage, self.scheduler, self.notifier, self_port=8686)
        self.fetcher = FakeFetcher()
        self._old_fetch = cal_tools._fetch_year
        cal_tools._fetch_year = self.fetcher      # 全程不碰真网络

    def tearDown(self):
        cal_tools._fetch_year = self._old_fetch
        self.scheduler.stop()
        self.storage.close()
        shutil.rmtree(self.tmp.name, ignore_errors=True)

    def _call(self, method, path, body=None, query=None):
        return self.api.handle(method, path, query or {}, body or {})

    def test_month_shape(self):
        status, data = self._call("GET", "/api/calendar/month",
                                  query={"ym": ["2026-10"]})
        self.assertEqual(status, 200)
        self.assertEqual(len(data["days"]), 42)          # 6 周整月网格
        by_date = {d["date"]: d for d in data["days"]}
        self.assertEqual(by_date["2026-10-01"]["day_type"], "holiday")
        self.assertEqual(by_date["2026-10-10"]["day_type"], "makeup")
        self.assertEqual(by_date["2026-10-10"]["target"], "国庆节")
        for d in data["days"]:
            self.assertEqual(
                set(d["counts"]), {"manual", "git", "done", "due"})
        self.assertTrue(data["fetch"]["2026"]["ok"])

    def test_month_and_day_share_one_fetch(self):
        """月视图 + 日详情多个入口轮着开，一年也只调一次公共 API。"""
        self._call("GET", "/api/calendar/month", query={"ym": ["2026-10"]})
        self._call("GET", "/api/calendar/month", query={"ym": ["2026-09"]})
        self._call("GET", "/api/calendar/day", query={"date": ["2026-10-13"]})
        self._call("GET", "/api/calendar/day", query={"date": ["2026-01-04"]})
        self.assertEqual(self.fetcher.calls, 1)

    def test_day_overview(self):
        import datetime as _dt
        today = _dt.date.today().isoformat()
        self.storage.add_report_entry(today, "把日历接口写完", source="manual",
                                      title="写日历")
        self.storage.add_report_entry(today, "feat(cal): month api", source="git",
                                      title="vigil")
        tid_done = self.storage.add_todo("整理会议纪要", due_at=None)
        self.storage.toggle_todo(tid_done)               # 今天完成
        self.storage.add_todo("明天的活", due_at=None)
        status, data = self._call("GET", "/api/calendar/day",
                                  query={"date": [today]})
        self.assertEqual(status, 200)
        self.assertEqual(len(data["entries"]), 2)
        self.assertEqual(data["counts"]["manual"], 1)
        self.assertEqual(data["counts"]["git"], 1)
        self.assertEqual(data["counts"]["done"], 1)
        self.assertEqual([t["title"] for t in data["todos_done"]],
                         ["整理会议纪要"])
        self.assertIn("明天的活", [t["title"] for t in data["todos_next"]])
        self.assertIn("day_type", data)
        self.assertIn("lunar", data)

    def test_bad_params_400(self):
        with self.assertRaises(ApiError):
            self._call("GET", "/api/calendar/month", query={"ym": ["2026/10"]})
        with self.assertRaises(ApiError):
            self._call("GET", "/api/calendar/day", query={"date": ["10-13"]})

    def test_routes_registered(self):
        """路由契约：日历两条路由在 api.py 注册（防漂移）。"""
        api_py = os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), "vigil", "api", "__init__.py")
        with open(api_py, encoding="utf-8") as f:
            src = f.read()
        self.assertIn("/api/calendar/month", src)
        self.assertIn("/api/calendar/day", src)


class SchedulerWarmupTest(unittest.TestCase):
    """启动预热：库里没有的年份后台直接拉取，已缓存年份零网络。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.storage = Storage(os.path.join(self.tmp.name, "test.db"))
        self.notifier = Notifier(self.storage)
        self.scheduler = Scheduler(self.storage, self.notifier, threading.Event())
        self.fetcher = FakeFetcher()
        self._old = cal_tools._fetch_year
        cal_tools._fetch_year = self.fetcher      # 不碰真网络

    def tearDown(self):
        cal_tools._fetch_year = self._old
        self.scheduler.stop()
        self.storage.close()
        shutil.rmtree(self.tmp.name, ignore_errors=True)

    def test_warmup_fetches_missing_years_then_nothing(self):
        self.scheduler._calendar_warmup()
        self.assertEqual(self.fetcher.calls, 2)     # 去年/今年 首次拉取（下一年不拉）
        self.scheduler._calendar_warmup()
        self.assertEqual(self.fetcher.calls, 2)     # 第二轮全本地，零网络

    def test_warmup_skips_cached_year(self):
        import datetime as _dt
        y = _dt.date.today().year
        cal_tools.ensure_year(self.storage, y, fetcher=self.fetcher)
        self.scheduler._calendar_warmup()
        self.assertEqual(self.fetcher.calls, 2)     # 今年已缓存 → 只拉去年

    def test_concurrent_ensure_year_calls_once(self):
        """启动预热 × 打开日历并发进同一把锁：公共 API 仍只调一次。"""
        calls = {"n": 0}

        def slow_fetcher(year):
            calls["n"] += 1
            time.sleep(0.05)
            return YEAR_2026

        results = []

        def run():
            results.append(cal_tools.ensure_year(self.storage, 2026,
                                                 fetcher=slow_fetcher))
        threads = [threading.Thread(target=run) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(3)
        self.assertEqual(calls["n"], 1)
        self.assertEqual(len(results), 4)
        self.assertTrue(all(r["ok"] for r in results))


if __name__ == "__main__":
    unittest.main()
