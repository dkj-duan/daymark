"""周期报告的唯一定义：周 / 月 / 季 / 年的格式化、归一化与区间计算。

存储里的 period 一律用规范形式（周报=周一日期，月报=YYYY-MM，季报=YYYY-Qn，
年报=YYYY）。旧链接可能带完整日期，解析时允许并归一到所属周期；所有报告构建、
API 校验、自动调度都从这里取区间，别在域内再算一遍月份天数或季度边界。
"""
from __future__ import annotations

import calendar
import datetime
import re

REPORT_KINDS = ("weekly", "monthly", "quarterly", "annual")

KIND_LABELS = {
    "daily": "日报",
    "weekly": "周报",
    "monthly": "月报",
    "quarterly": "季报",
    "annual": "年报",
}

_DATE_RE = re.compile(r"^(\d{4})-(\d{1,2})-(\d{1,2})$")
_MONTH_RE = re.compile(r"^(\d{4})-(\d{1,2})$")
_QUARTER_RE = re.compile(r"^(\d{4})-?[Qq]([1-4])$")
_YEAR_RE = re.compile(r"^(\d{4})$")


def is_report_kind(kind) -> bool:
    return kind in REPORT_KINDS


def kind_label(kind: str) -> str:
    return KIND_LABELS.get(str(kind or ""), "报告")


def _date_parts(period: str):
    m = _DATE_RE.fullmatch(period)
    if not m:
        return None
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _year_parts(period: str):
    m = _MONTH_RE.fullmatch(period)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = _YEAR_RE.fullmatch(period)
    if m:
        return int(m.group(1)), 1
    d = _date_parts(period)
    if d:
        return d.year, d.month
    return None


def _quarter_num(period: str):
    m = _QUARTER_RE.fullmatch(period)
    if m:
        return int(m.group(1)), int(m.group(2))
    d = _date_parts(period)
    if d:
        return d.year, (d.month - 1) // 3 + 1
    return None


def quarter_of_month(month: int) -> int:
    return (int(month) - 1) // 3 + 1


def parse_period(kind: str, period: str):
    """解析 period，返回 (start_date, end_date)。非法输入抛 ValueError。"""
    text = str(period or "").strip()
    if not is_report_kind(kind):
        raise ValueError("不支持的报告类型")
    if not text:
        raise ValueError("报告周期不能为空")
    if kind == "weekly":
        d = _date_parts(text)
        if not d:
            raise ValueError("周报周期格式应为 YYYY-MM-DD（周一日期）")
        start = d - datetime.timedelta(days=d.weekday())
        return start, start + datetime.timedelta(days=6)
    if kind == "monthly":
        m = _MONTH_RE.fullmatch(text)
        d = _date_parts(text)
        ym = (int(m.group(1)), int(m.group(2))) if m else (
            (d.year, d.month) if d else None)
        if not ym or not 1 <= ym[1] <= 12:
            raise ValueError("月报周期格式应为 YYYY-MM")
        year, month = ym
        last = calendar.monthrange(year, month)[1]
        return datetime.date(year, month, 1), datetime.date(year, month, last)
    if kind == "quarterly":
        yq = _quarter_num(text)
        if not yq:
            raise ValueError("季报周期格式应为 YYYY-Q1 ~ YYYY-Q4")
        year, q = yq
        month = (q - 1) * 3 + 1
        start = datetime.date(year, month, 1)
        end_month = month + 2
        last = calendar.monthrange(year, end_month)[1]
        return start, datetime.date(year, end_month, last)
    ym = _year_parts(text)
    if not ym:
        raise ValueError("年报周期格式应为 YYYY")
    year = ym[0]
    return datetime.date(year, 1, 1), datetime.date(year, 12, 31)


def normalize_period(kind: str, period: str) -> str:
    start, _ = parse_period(kind, period)
    if kind == "weekly":
        return start.strftime("%Y-%m-%d")
    if kind == "monthly":
        return start.strftime("%Y-%m")
    if kind == "quarterly":
        return f"{start.year}-Q{quarter_of_month(start.month)}"
    return str(start.year)


def period_of_day(kind: str, day: datetime.date) -> str:
    return normalize_period(kind, day.strftime("%Y-%m-%d"))


def current_period(kind: str, today: datetime.date | None = None) -> str:
    return period_of_day(kind, today or datetime.date.today())


def shift_period(kind: str, period: str, delta: int) -> str:
    start, _ = parse_period(kind, period)
    if kind == "weekly":
        d = start + datetime.timedelta(days=7 * delta)
        return d.strftime("%Y-%m-%d")
    if kind == "monthly":
        total = start.year * 12 + (start.month - 1) + delta
        return f"{total // 12:04d}-{total % 12 + 1:02d}"
    if kind == "quarterly":
        total = start.year * 4 + (quarter_of_month(start.month) - 1) + delta
        return f"{total // 4:04d}-Q{total % 4 + 1}"
    return f"{start.year + delta:04d}"


def previous_period(kind: str, period: str) -> str:
    return shift_period(kind, period, -1)


def next_period(kind: str, period: str) -> str:
    return shift_period(kind, period, 1)


def lower_kind(kind: str):
    """长周期报告引用哪一级已存档报告：季报←月报，年报←季报。"""
    return {"quarterly": "monthly", "annual": "quarterly"}.get(kind)


def sub_periods(kind: str, period: str) -> list:
    """把季度拆成 3 个月、年度拆成 4 个季度；月/周没有更低一层。"""
    start, end = parse_period(kind, period)
    if kind == "quarterly":
        out = []
        month = start.month
        for _ in range(3):
            out.append(f"{start.year:04d}-{month:02d}")
            month += 1
        return out
    if kind == "annual":
        return [f"{start.year:04d}-Q{q}" for q in range(1, 5)]
    return []


def period_label(kind: str, period: str) -> str:
    """列表/元数据里的短标签。"""
    start, end = parse_period(kind, period)
    if kind == "weekly":
        return f"{start.strftime('%m-%d')} ~ {end.strftime('%m-%d')}"
    if kind == "monthly":
        return f"{start.year} 年 {start.month} 月"
    if kind == "quarterly":
        return f"{start.year} Q{quarter_of_month(start.month)}"
    return f"{start.year} 年"


def period_title(kind: str, period: str) -> str:
    """邮件/通知里的标题：周报带年份与周序，其余用短标签。"""
    start, _ = parse_period(kind, period)
    if kind == "weekly":
        return f"{start.isocalendar().year} 第 {start.isocalendar().week} 周"
    return period_label(kind, period)


def period_bounds(kind: str, period: str) -> tuple:
    start, end = parse_period(kind, period)
    return start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")
