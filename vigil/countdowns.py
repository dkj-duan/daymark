"""倒数日 / 纪念日的日期口径（唯一实现，纯函数）。

- **倒数日**（kind=countdown）：`day` 是目标日，界面显示「还有 N 天」；
  提醒在「目标日 − 提前天数」当天到点。
- **纪念日**（kind=anniversary）：`day` 是起始日，界面显示「已经 N 天」；
  提醒在**每年的纪念日** − 提前天数那天（一年一次，不是每天）。
  2 月 29 日开始的纪念日在平年落到 2 月 28——宁可提前一天，也不让提醒整年消失。

只做日期算术、不碰 storage：调度器与接口都从这里取，
否则迟早出现「界面说还有 3 天、提醒按 4 天算」这种对不上的口径。
"""
import calendar
import logging
from datetime import date, timedelta

log = logging.getLogger("vigil.countdowns")

KINDS = ("countdown", "anniversary")
REPEATS = ("none", "week", "month", "year")
REMIND_CHOICES = (0, 1, 2, 3, 7)          # 0 = 不提醒；1/2/3/7 = 提前 N 天
DEFAULT_REMIND_AT = "09:00"


def parse_day(value):
    """'YYYY-MM-DD'（允许带时间尾巴）→ date；不合法返回 None。"""
    try:
        return date.fromisoformat(str(value or "").strip()[:10])
    except ValueError:
        return None


def days_left(day, kind="countdown", today=None):
    """倒数日 = 目标日 - 今天（可为负）；纪念日 = 今天 - 起始日。无效日期返回 None。"""
    d = parse_day(day)
    if d is None:
        return None
    t = today or date.today()
    return (d - t).days if kind != "anniversary" else (t - d).days


def normalize_day(value):
    d = parse_day(value)
    return d.isoformat() if d else ""


def normalize_remind_at(value):
    """'HH:MM' → 'HH:MM'；不合法回落默认 09:00。"""
    s = str(value or "").strip()
    try:
        hh, mm = s.split(":")
        h, m = int(hh), int(mm)
        if 0 <= h < 24 and 0 <= m < 60:
            return f"{h:02d}:{m:02d}"
    except (ValueError, TypeError):
        pass
    return DEFAULT_REMIND_AT


# ---------------- 循环与「下次发生」 ----------------
#
# 模型：`day` 是锚点日期；repeat 决定它怎么重复。
#   none  ：只有那一天（倒数日一次性）
#   week  ：每周同星期几
#   month ：每月同一天（锚点 31 号在 2 月落到 28/29，3 月仍是 31——按锚点算，不按上次结果递推）
#   year  ：每年同月同日（2/29 在平年落 2/28）
# 纪念日（已经 N 天）默认按年重复：它的提醒与「下次生日」都靠这条。

def effective_repeat(item) -> str:
    rep = str((item or {}).get("repeat") or "none")
    if rep in REPEATS and rep != "none":
        return rep
    return "year" if (item or {}).get("kind") == "anniversary" else "none"


def _clamp_day(year: int, month: int, day: int) -> int:
    return max(1, min(int(day), calendar.monthrange(year, month)[1]))


def _solar_next(base: date, repeat: str, today: date):
    if repeat == "week":
        delta = (base.weekday() - today.weekday()) % 7
        return today + timedelta(days=delta)
    if repeat == "month":
        for k in range(0, 25):                       # 最多看两年，够跨过任何缺日
            y = today.year + (today.month - 1 + k) // 12
            m = (today.month - 1 + k) % 12 + 1
            cand = date(y, m, _clamp_day(y, m, base.day))
            if cand >= today:
                return cand
        return None
    if repeat == "year":
        for y in (today.year, today.year + 1):
            cand = date(y, base.month, _clamp_day(y, base.month, base.day))
            if cand >= today:
                return cand
        return None
    return base if base >= today else None


# ---------------- 农历 ----------------

def lunar_available() -> bool:
    """农历换算用项目已有的 lunar_python（cal_tools 里同一份可选依赖）。"""
    from . import cal_tools
    return cal_tools.lunar_available()


def solar_to_lunar(day) -> tuple:
    """公历 → (月, 日)；闰月月号为负（lunar_python 的约定）。缺包/失败返回 None。"""
    from . import cal_tools
    Solar = cal_tools._lunar_cls()
    d = parse_day(day)
    if not Solar or d is None:
        return None
    try:
        lunar = Solar.fromYmd(d.year, d.month, d.day).getLunar()
        return int(lunar.getMonth()), int(lunar.getDay())
    except Exception as exc:
        log.debug("倒数日公历转农历失败（%s）", type(exc).__name__)
        return None


# 农历月/日的中文名（前端下拉与卡片文案共用这一份；不依赖 lunar_python，缺包也能显示）
LUNAR_MONTHS = ("正月", "二月", "三月", "四月", "五月", "六月",
                "七月", "八月", "九月", "十月", "冬月", "腊月")
LUNAR_DAYS = ("初一", "初二", "初三", "初四", "初五", "初六", "初七", "初八", "初九", "初十",
              "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
              "廿一", "廿二", "廿三", "廿四", "廿五", "廿六", "廿七", "廿八", "廿九", "三十")


def lunar_text(month: int, day: int) -> str:
    """(月, 日) → '腊月初八'；闰月（月为负）显示成 '闰六月初八'。"""
    try:
        m, d = int(month), int(day)
    except (TypeError, ValueError):
        return ""
    if not 1 <= abs(m) <= 12 or not 1 <= d <= 30:
        return ""
    name = LUNAR_MONTHS[abs(m) - 1]
    return f"{'闰' if m < 0 else ''}{name}{LUNAR_DAYS[d - 1]}"


def lunar_to_solar(year: int, month: int, day: int):
    """农历 → 公历。

    两条回落都在这里（宁可差一天，不整年消失）：
    - 闰月在该年不存在 → 走同月的非闰月；
    - 该年那个月只有 29 天却要「三十」→ 退到廿九（月末）。
    """
    try:
        from lunar_python import Lunar
    except Exception as exc:
        log.debug("倒数日农历组件不可用（%s）", type(exc).__name__)
        return None
    months = [month, -month] if month < 0 else [month]
    for m in months:
        for d in (day, day - 1, day - 2):
            if d < 1:
                break
            try:
                s = Lunar.fromYmd(year, m, d).getSolar()
                return date(int(s.getYear()), int(s.getMonth()), int(s.getDay()))
            except Exception as exc:
                log.debug("农历换算尝试失败，继续查找可用日期 %s/%s/%s（%s）",
                          year, m, d, type(exc).__name__)
                continue
    log.warning("倒数日农历换算失败，所有候选日期均不可用 %s/%s/%s", year, month, day)
    return None


def lunar_leap_month(year: int) -> int:
    """某个农历年的闰月月号（没有闰月返回 0）。给前端下拉补「闰X月」用。"""
    try:
        from lunar_python import LunarYear
        ly = LunarYear.fromYear(int(year))
        m = ly.getLeapMonth()
        return int(m or 0)
    except Exception as exc:
        log.debug("倒数日闰月查询失败，按无闰月处理（%s）", type(exc).__name__)
        return 0


def lunar_year_of(day=None) -> int:
    """公历日期对应的农历年（年初那几天还属于上一年，闰月列表要按它取）。"""
    from . import cal_tools
    Solar = cal_tools._lunar_cls()
    d = parse_day(day) if day else date.today()
    if not Solar or d is None:
        return (d or date.today()).year
    try:
        return int(Solar.fromYmd(d.year, d.month, d.day).getLunar().getYear())
    except Exception as exc:
        log.debug("倒数日农历年份查询失败，回落公历年份（%s）", type(exc).__name__)
        return (d or date.today()).year


def lunar_next_solar(month: int, day: int, today=None):
    """明年/今年的农历月日 → 下一次对应的公历日期（今天算下一次）。"""
    t = today or date.today()
    year = lunar_year_of(t)
    for y in (year, year + 1, year + 2):
        cand = lunar_to_solar(y, month, day)
        if cand and cand >= t:
            return cand
    return None


def _lunar_next(item, today: date):
    m = int((item or {}).get("lunar_m") or 0)
    d = int((item or {}).get("lunar_d") or 0)
    if not m or not d:
        return None
    return lunar_next_solar(m, d, today)


def next_occurrence(item, today=None):
    """下一次发生日（今天算 0 天后）；一次性且已过 / 日期无效返回 None。

    农历条目只在 repeat=year 时有意义（农历生日、农历纪念日）。
    """
    t = today or date.today()
    base = parse_day((item or {}).get("day"))
    if base is None:
        return None
    repeat = effective_repeat(item)
    if (item or {}).get("lunar") and repeat == "year":
        got = _lunar_next(item, t)
        if got:
            return got
        # 农历换算不可用（缺包）时退回公历口径，至少不丢条目
    return _solar_next(base, repeat, t)


def days_since(item, today=None) -> int:
    """纪念日「已经 N 天」；日期无效返回 None。"""
    base = parse_day((item or {}).get("day"))
    if base is None:
        return None
    t = today or date.today()
    return (t - base).days


def days_until(item, today=None):
    got = next_occurrence(item, today)
    if got is None:
        return None
    return (got - (today or date.today())).days


def _previous_occurrence(item, occurrence):
    repeat = effective_repeat(item)
    base = parse_day(item.get("day"))
    if item.get("lunar") and repeat == "year":
        return lunar_to_solar(lunar_year_of(occurrence) - 1,
                              item.get("lunar_m"), item.get("lunar_d"))
    if repeat == "week":
        return occurrence - timedelta(days=7)
    if repeat == "month":
        month_end = occurrence.replace(day=1) - timedelta(days=1)
        return _solar_next(base, repeat, month_end.replace(day=1))
    return _solar_next(base, repeat, date(occurrence.year - 1, 1, 1))


def progress(item, today=None):
    """循环按两次发生日，一次性按创建日到目标日；只返回视图数据。"""
    t = today or date.today()
    base = parse_day(item.get("day"))
    if base is None or (item.get("lunar") and not lunar_available()):
        return None
    repeat = effective_repeat(item)
    if repeat == "none" and base < t:
        start, end, mode = base, t, "passed"
    elif repeat != "none" and not (item.get("kind") == "anniversary" and base > t):
        end = next_occurrence(item, t)
        start = _previous_occurrence(item, end) if end else None
        if start is None:
            return None
        if item.get("kind") == "anniversary":
            start = max(start, base)
        mode = "cycle"
    else:
        created = item.get("created_at")
        if not created:
            return None
        start = date.fromtimestamp(created / 1000)
        end, mode = base, "countdown"
        if start > end:
            return None
    total = (end - start).days
    elapsed = max(0, min(total, (t - start).days))
    return {
        "mode": mode, "start_day": start.isoformat(), "end_day": end.isoformat(),
        "elapsed_days": elapsed, "total_days": total,
        "remaining_days": max(0, (end - t).days),
        "pct": round(100 * elapsed / total, 1) if total else 100,
    }
