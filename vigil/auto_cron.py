"""自动化任务 5 段 Cron 表达式解析器（纯标准库，零第三方依赖）。

格式：`分 时 日 月 周`（5 字段），支持 `*`、`*/n`、`a-b`、`a-b/n`、逗号列表，
周字段同时兼容 `0` 与 `7` 表示周日（0/7=周日, 1=周一 … 6=周六）。
"""
from __future__ import annotations

import datetime
import re

_FIELD_SPECS = (
    ("分钟", 0, 59),
    ("小时", 0, 23),
    ("日期", 1, 31),
    ("月份", 1, 12),
    ("星期", 0, 7),
)
_DOW_ZH = {0: "周日", 1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六"}


def _parse_field(raw: str, lo: int, hi: int, name: str, *, is_dow: bool = False) -> tuple[set[int], bool]:
    s = str(raw or "").strip()
    if not s:
        raise ValueError(f"Cron {name}字段不能为空")
    is_star = (s == "*")
    out: set[int] = set()
    for part in s.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"Cron {name}字段包含空项")
        step = 1
        if "/" in part:
            base, _, step_s = part.partition("/")
            if not step_s.isdigit() or int(step_s) <= 0:
                raise ValueError(f"Cron {name}字段步长无效：{part}")
            step = int(step_s)
        else:
            base = part
        if base == "*":
            start, end = lo, hi
        elif "-" in base:
            a_s, _, b_s = base.partition("-")
            if not (a_s.isdigit() and b_s.isdigit()):
                raise ValueError(f"Cron {name}字段区间无效：{part}")
            start, end = int(a_s), int(b_s)
            if start < lo or end > hi or start > end:
                raise ValueError(f"Cron {name}字段超出范围（{lo}-{hi}）：{part}")
        else:
            if not base.isdigit():
                raise ValueError(f"Cron {name}字段无效：{part}")
            v = int(base)
            if v < lo or v > hi:
                raise ValueError(f"Cron {name}字段超出范围（{lo}-{hi}）：{part}")
            start = end = v
        for v in range(start, end + 1, step):
            out.add(0 if (is_dow and v == 7) else v)
    if not out:
        raise ValueError(f"Cron {name}字段解析为空")
    return out, is_star


def parse_cron(expr: str) -> dict:
    parts = re.split(r"\s+", str(expr or "").strip())
    if len(parts) != 5:
        raise ValueError("Cron 表达式必须为 5 段（分 时 日 月 周），例如 0 9 * * 1-5")
    parsed = []
    for idx, (name, lo, hi) in enumerate(_FIELD_SPECS):
        vals, star = _parse_field(parts[idx], lo, hi, name, is_dow=(idx == 4))
        parsed.append((vals, star))
    return {
        "expr": " ".join(parts),
        "minute": parsed[0][0], "minute_star": parsed[0][1],
        "hour": parsed[1][0], "hour_star": parsed[1][1],
        "dom": parsed[2][0], "dom_star": parsed[2][1],
        "month": parsed[3][0], "month_star": parsed[3][1],
        "dow": parsed[4][0], "dow_star": parsed[4][1],
    }


def validate_cron(expr: str) -> str:
    return parse_cron(expr)["expr"]


def _cron_dow(dt: datetime.datetime) -> int:
    # Python weekday(): Mon=0..Sun=6 → Cron dow: Sun=0, Mon=1..Sat=6
    return (dt.weekday() + 1) % 7


def matches_cron(expr: str, dt: datetime.datetime) -> bool:
    c = parse_cron(expr)
    if dt.minute not in c["minute"] or dt.hour not in c["hour"] or dt.month not in c["month"]:
        return False
    dom_ok = dt.day in c["dom"]
    dow_ok = _cron_dow(dt) in c["dow"]
    # 标准 Vixie Cron 语义：日与周均非 * 时取并集，否则取交集
    if not c["dom_star"] and not c["dow_star"]:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def next_runs(expr: str, count: int = 5, start: datetime.datetime | None = None) -> list[str]:
    """计算未来 count 次触发时间（YYYY-MM-DD HH:MM），最多向后扫描 400 天。"""
    c = parse_cron(expr)
    want = max(1, min(int(count or 5), 20))
    cur = (start or datetime.datetime.now()).replace(second=0, microsecond=0) + datetime.timedelta(minutes=1)
    deadline = cur + datetime.timedelta(days=400)
    out: list[str] = []
    while cur <= deadline and len(out) < want:
        if cur.month not in c["month"]:
            # 跳到下个月 1 日 00:00
            y, m = (cur.year + 1, 1) if cur.month == 12 else (cur.year, cur.month + 1)
            cur = cur.replace(year=y, month=m, day=1, hour=0, minute=0)
            continue
        dom_ok = cur.day in c["dom"]
        dow_ok = _cron_dow(cur) in c["dow"]
        day_ok = (dom_ok or dow_ok) if (not c["dom_star"] and not c["dow_star"]) else (dom_ok and dow_ok)
        if not day_ok:
            cur = (cur + datetime.timedelta(days=1)).replace(hour=0, minute=0)
            continue
        if cur.hour not in c["hour"]:
            cur = (cur + datetime.timedelta(hours=1)).replace(minute=0)
            continue
        if cur.minute in c["minute"]:
            out.append(cur.strftime("%Y-%m-%d %H:%M"))
        cur += datetime.timedelta(minutes=1)
    return out


def describe_cron_zh(expr: str) -> str:
    """生成易懂的中文语义摘要。"""
    c = parse_cron(expr)
    parts = c["expr"].split()
    m_s, h_s, dom_s, mon_s, dow_s = parts
    bits: list[str] = []
    if mon_s != "*":
        bits.append(f"{mon_s} 月")
    if dow_s != "*":
        if dow_s == "1-5":
            bits.append("工作日")
        elif dow_s in ("0,6", "6,0", "6,7"):
            bits.append("周末")
        else:
            labels = [_DOW_ZH.get(d, str(d)) for d in sorted(c["dow"])]
            bits.append("、".join(labels))
    if dom_s != "*":
        bits.append(f"每月 {dom_s} 日")
    if not bits:
        bits.append("每天")
    if h_s.startswith("*/") and m_s.isdigit():
        bits.append(f"每 {h_s[2:]} 小时的第 {int(m_s):02d} 分")
    elif h_s == "*" and m_s.startswith("*/"):
        bits.append(f"每 {m_s[2:]} 分钟")
    elif h_s.isdigit() and m_s.isdigit():
        bits.append(f"{int(h_s):02d}:{int(m_s):02d}")
    else:
        bits.append(f"{h_s} 时 {m_s} 分")
    return " ".join(bits)
