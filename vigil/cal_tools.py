"""日历公共数据：节假日/调休补班抓取与缓存 + 黄历本地计算。

规矩（对应「不要重复调用公共 API」）：
- 节假日数据源是 timor.tech 的**年度**接口（一次拿全年：法定节日 + 调休补班）；
  **只拉今年及往年**——下一年的安排年底才发布，不预取（用户明确不要）；
- 抓取结果逐日落 `cal_days`，台账写 `cal_meta` 的 `year:YYYY`——**成功即永久缓存**，
  之后任何入口（月视图/日详情）都只读本地库，不再碰网络；
- 失败只记 `year:YYYY:fail` 时间戳，**退避 30 分钟**才允许重试（连续失败不轰炸接口）；
- 黄历（农历/干支/宜忌/冲煞/节气/传统节日）用 `lunar_python` **本地计算**，零网络；
  缺包时静默降级——日历照常工作，只是没有农历/宜忌层（主路径不挂）。
"""
from __future__ import annotations

import json
import logging
import threading
import urllib.request

log = logging.getLogger("vigil.cal")

HOLIDAY_YEAR_URL = "https://timor.tech/api/holiday/year/{year}"
FETCH_TIMEOUT_S = 8
# 失败退避：30 分钟内不重试（台账 year:YYYY:fail 存毫秒时间戳）
RETRY_BACKOFF_MS = 30 * 60_000
# 「尚未发布」复查节流：当年/未来年接口还没数据时按天复查（year:YYYY:pending）
PENDING_RETRY_MS = 24 * 3600_000

# 抓取全程持锁：启动预热与打开日历并发进来也只调一次公共 API
_ensure_lock = threading.Lock()

# 地支 → 生肖（lunar_python 的冲返回地支）
_BRANCH_ZODIAC = {
    "子": "鼠", "丑": "牛", "寅": "虎", "卯": "兔", "辰": "龙", "巳": "蛇",
    "午": "马", "未": "羊", "申": "猴", "酉": "鸡", "戌": "狗", "亥": "猪",
}


# ============================ 节假日：按年抓取 + 永久缓存 ============================

def _fetch_year(year: int) -> dict:
    """默认抓取器（测试可替换）：GET 年度节假日 JSON。"""
    url = HOLIDAY_YEAR_URL.format(year=int(year))
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Daymark/1.0; local-first calendar cache)",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT_S) as resp:
        return json.loads(resp.read().decode("utf-8"))


def ensure_year(storage, year: int, fetcher=None) -> dict:
    """确保某年节假日数据在本地库。返回 {ok, fetched, days, error}。

    已成功缓存 → 直接返回，**绝不重复调用公共 API**；
    失败退避期内 → 不调用，返回上次错误提示。
    全程持进程锁：启动预热与打开日历并发进来也只会调一次公共 API。
    """
    with _ensure_lock:
        return _ensure_year_locked(storage, int(year), fetcher)


def _ensure_year_locked(storage, year: int, fetcher=None) -> dict:
    import time
    this_year = time.localtime().tm_year
    # 只拉今年及往年：下一年的安排通常年底才发布，提前拉纯属白打接口还报错吓人
    if year > this_year:
        return {"ok": True, "fetched": False, "days": 0, "error": None,
                "published": False, "message": ""}
    now_ms = int(time.time() * 1000)
    ok_key, fail_key = f"year:{year}", f"year:{year}:fail"
    pend_key = f"year:{year}:pending"
    if storage.cal_meta_get(ok_key):
        return {"ok": True, "fetched": False, "days": 0, "error": None,
                "published": True, "message": ""}
    # 「尚未发布」：当年/未来年接口还没数据——不是失败，按天复查即可
    pend_ts = storage.cal_meta_get(pend_key)
    if pend_ts:
        try:
            last = int(pend_ts)
        except (TypeError, ValueError):
            last = 0
        if now_ms - last < PENDING_RETRY_MS:
            return {"ok": True, "fetched": False, "days": 0, "error": None,
                    "published": False,
                    "message": f"{year} 年节假日安排尚未发布，发布后自动获取"}
    fail_ts = storage.cal_meta_get(fail_key)
    if fail_ts:
        try:
            last = int(fail_ts)
        except (TypeError, ValueError):
            last = 0
        if now_ms - last < RETRY_BACKOFF_MS:
            mins = max(1, (RETRY_BACKOFF_MS - (now_ms - last)) // 60_000 + 1)
            return {"ok": False, "fetched": False, "days": 0,
                    "error": f"{year} 年节假日数据获取失败，约 {mins} 分钟后自动重试",
                    "published": True, "message": ""}
    fetcher = fetcher or _fetch_year
    try:
        data = fetcher(year) or {}
        holiday = data.get("holiday") or {}
        if not isinstance(holiday, dict) or not holiday:
            # 空响应：今年 = 安排还没发布 →「未发布」按天复查，不算失败；
            # 往年空响应才是真的异常。下一年根本不会走到这里（上面已跳过）
            if year >= this_year:
                storage.cal_meta_set(pend_key, str(now_ms))
                storage.cal_meta_del(fail_key)
                return {"ok": True, "fetched": False, "days": 0, "error": None,
                        "published": False,
                        "message": f"{year} 年节假日安排尚未发布，发布后自动获取"}
            raise ValueError("接口未返回节假日数据")
        src = "api:timor.tech"
        n = 0
        for mmdd, item in holiday.items():
            if not isinstance(item, dict):
                continue
            date = str(item.get("date") or f"{year:04d}-{mmdd}")
            is_holiday = bool(item.get("holiday"))
            name = str(item.get("name") or "")
            storage.cal_upsert_day(
                date,
                "holiday" if is_holiday else "makeup",
                holiday=name if is_holiday else "",
                target="" if is_holiday else str(item.get("target") or ""),
                wage=int(item.get("wage") or 1),
                source=src,
            )
            n += 1
        if n == 0:
            raise ValueError("接口数据为空")
        storage.cal_meta_set(ok_key, str(now_ms))
        storage.cal_meta_del(fail_key)
        storage.cal_meta_del(pend_key)
        log.info("节假日数据已缓存：%d 年 %d 条", year, n)
        return {"ok": True, "fetched": True, "days": n, "error": None,
                "published": True, "message": ""}
    except Exception as e:  # 网络/解析失败都不能拖垮日历主路径
        storage.cal_meta_set(fail_key, str(now_ms))
        log.warning("节假日抓取失败（%d）：%s", year, e)
        return {"ok": False, "fetched": False, "days": 0,
                "error": f"{year} 年节假日数据获取失败（{e}），稍后自动重试",
                "published": True, "message": ""}


# ============================ 黄历：本地计算（零网络） ============================

_lunar_cache = None


def _lunar_cls():
    """延迟加载 lunar_python；缺包返回 False（调用方降级）。"""
    global _lunar_cache
    if _lunar_cache is not None:
        return _lunar_cache
    try:
        from lunar_python import Solar
        _lunar_cache = Solar
    except Exception:
        _lunar_cache = False
    return _lunar_cache


def lunar_available() -> bool:
    return _lunar_cls() is not False


def lunar_info(date_str: str) -> dict:
    """公历日期 → 黄历信息；缺 lunar_python 或计算失败一律返回 {}（不抛）。

    返回键：lunar_month/lunar_day（中文）、gz_year/gz_month/gz_day（干支）、
    shengxiao、chong（生肖）、sha（方位）、yi/ji（宜忌，最多 8 项）、
    term（节气名，非节气日为空）、festivals（传统节日）、solar_festivals（公历节日）。
    """
    Solar = _lunar_cls()
    if not Solar:
        return {}
    try:
        y, m, d = (int(x) for x in date_str.split("-"))
        solar = Solar.fromYmd(y, m, d)
        lunar = solar.getLunar()
        chong = str(lunar.getChong() or "")
        return {
            "lunar_month": f"{lunar.getMonthInChinese()}月",
            "lunar_day": str(lunar.getDayInChinese() or ""),
            "gz_year": str(lunar.getYearInGanZhi() or ""),
            "gz_month": str(lunar.getMonthInGanZhi() or ""),
            "gz_day": str(lunar.getDayInGanZhi() or ""),
            "shengxiao": str(lunar.getYearShengXiao() or ""),
            "chong": _BRANCH_ZODIAC.get(chong, chong),
            "sha": str(lunar.getSha() or ""),
            "yi": [str(x) for x in (lunar.getDayYi() or [])][:8],
            "ji": [str(x) for x in (lunar.getDayJi() or [])][:8],
            "term": str(lunar.getJieQi() or ""),
            "festivals": [str(x) for x in (lunar.getFestivals() or [])],
            "solar_festivals": [str(x) for x in (solar.getFestivals() or [])],
        }
    except Exception as e:
        log.debug("黄历计算失败 %s：%s", date_str, e)
        return {}


def cell_label(info: dict, holiday_name: str = "") -> str:
    """月历格子的副标签：节日 > 节气 > 农历（初一显示月份）。"""
    for f in (info.get("festivals") or []) + (info.get("solar_festivals") or []):
        return f
    if holiday_name and not holiday_name.startswith("初"):
        return holiday_name
    if info.get("term"):
        return info["term"]
    if info.get("lunar_day"):
        return info["lunar_month"] if info["lunar_day"] == "初一" else info["lunar_day"]
    return ""
