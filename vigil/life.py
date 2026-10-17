"""人生进度：把出生日期算成「走过多少 / 还剩多少」的一组视图数据。

职责：人生主轴（出生 → 预期寿命）、今日 / 本周 / 本月 / 本年四条节奏条、
趣味人生统计、退休倒计时、农历生日与下次生日、每日一句。
只做纯计算——不碰存储、不碰 HTTP：参数形状与默认值在 settings_contract，
出口在 vigil/api/life.py。日期数学留在后端（与倒数日同一口径：农历 JS 侧没有库）。

依赖方向：标准库 + vigil.countdowns（农历换算的唯一实现）。缺 lunar_python 时
农历生日那一块自动缺席（lunar_available=False），公历口径照常——绝不悄悄按公历顶替。
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from .countdowns import (
    LUNAR_DAYS, LUNAR_MONTHS, lunar_available, lunar_leap_month, lunar_next_solar,
    lunar_text, lunar_to_solar, lunar_year_of, parse_day, solar_to_lunar,
)
from .settings_contract import DEFAULTS

LIFE_DEFAULTS = DEFAULTS["life"]
log = logging.getLogger("vigil.life")

SECONDS_DAY = 86400
HEART_BPM = 72            # 人均静息心率
BREATH_PER_MIN = 16       # 人均呼吸频率
SLEEP_RATIO = 0.34        # 人均一生约三分之一在睡
SYNODIC_MONTH = 29.530588853   # 朔望月：两轮满月之间
WEEKDAYS = "一二三四五六日"    # weekday() 0=周一


def _cfg(cfg: dict | None) -> dict:
    """补齐缺字段：调用方给的应当已经是 life_view 的产物，这里只兜「直接传子集」。"""
    raw = dict(LIFE_DEFAULTS)
    raw.update(cfg or {})
    return raw


def _anniv(birth: date, year: int) -> date:
    """birth 那一年的生日；2/29 在平年落 2/28（与倒数日的锚点回落同一口径）。"""
    try:
        return birth.replace(year=year)
    except ValueError:
        return birth.replace(year=year, day=28)


def _plus_years(d: date, years: int) -> date:
    return _anniv(d, d.year + years)


def _next_anniv(birth: date, today: date) -> date:
    """今年的生日，已过则说明年（今天算「已到」，倒数 0 天）。"""
    cand = _anniv(birth, today.year)
    return cand if cand >= today else _anniv(birth, today.year + 1)


def age_on(birth: date, today: date) -> int:
    """周岁：没过生日不算长一岁。"""
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


def _hm(seconds: float) -> str:
    s = max(0, int(seconds))
    h, rem = divmod(s, 3600)
    m = rem // 60
    if h and m:
        return f"{h} 小时 {m} 分"
    if h:
        return f"{h} 小时"
    if m:
        return f"{m} 分钟"
    return f"{s} 秒"


def _dh(seconds: float) -> str:
    s = max(0, int(seconds))
    d, rem = divmod(s, SECONDS_DAY)
    if not d:
        return _hm(s)
    h = rem // 3600
    return f"{d} 天 {h} 小时" if h else f"{d} 天"


def _pct(elapsed: float, total: float) -> float:
    if total <= 0:
        return 0.0
    return round(min(100.0, max(0.0, elapsed / total * 100.0)), 1)


def rhythm(now: datetime | None = None) -> list:
    """今日 / 本周 / 本月 / 本年四条节奏条。周一为一周始（与首页「本周轨迹」同口径）。

    日、周按「精确到分钟」算——这两条一直在动，说「还剩 8 小时」才有意义；
    月、年按「日历上过了几格」算（日序数 / 该周期总天数）——用户数的是月历上的
    日子，精确到小时会出现「17 号却写着只过了 16 天」这种别扭话。
    """
    n = now or datetime.now()
    today = n.date()
    midnight = n.replace(hour=0, minute=0, second=0, microsecond=0)
    monday = midnight - timedelta(days=n.weekday())
    month_start = today.replace(day=1)
    month_days = ((month_start + timedelta(days=32)).replace(day=1) - month_start).days
    year_start = today.replace(month=1, day=1)
    year_days = (date(today.year + 1, 1, 1) - year_start).days
    rows = [
        ("day", "今天", "周" + WEEKDAYS[n.weekday()],
         (n - midnight).total_seconds(), SECONDS_DAY, "hm"),
        ("week", "本周",
         f"{monday.strftime('%m-%d')} ~ {(monday + timedelta(days=6)).strftime('%m-%d')}",
         (n - monday).total_seconds(), 7 * SECONDS_DAY, "dh"),
        ("month", "本月", f"{n.month} 月",
         (today - month_start).days + 1, month_days, "day"),
        ("year", "本年", f"{n.year} 年",
         (today - year_start).days + 1, year_days, "day"),
    ]
    out = []
    for key, label, span, gone, total, unit in rows:
        # 统一折算成秒：日/周本来就是秒精度，月/年是「过了几格」的整天数。
        # 前端拿这两个数就能自己往前推秒（只做加减，不碰任何日历逻辑），
        # 页面上的节奏条才会一秒一秒地走。
        day_grid = unit == "day"
        gone_sec = gone * SECONDS_DAY if day_grid else gone
        total_sec = total * SECONDS_DAY if day_grid else total
        left = max(0, total - gone)
        if day_grid:
            elapsed, remain = f"{int(gone)} 天", (f"{int(left)} 天" if left else "就是最后一天")
        else:
            elapsed = _dh(gone) if unit == "dh" else _hm(gone)
            remain = _dh(left) if unit == "dh" else _hm(left)
        out.append({
            "key": key, "label": label, "span": span,
            "tick": "day" if day_grid else "sec",
            "pct": _pct(gone, total), "elapsed": elapsed, "left": remain,
            "elapsed_sec": int(gone_sec), "total_sec": int(total_sec),
        })
    return out


def life_bar(cfg: dict | None, today: date) -> dict:
    """人生主轴：出生 → 预期寿命，含十年刻度与退休刻痕。"""
    c = _cfg(cfg)
    birth = parse_day(c.get("birth_day"))
    if birth is None or birth >= today:
        return {"ok": False}
    lifespan = int(c.get("lifespan") or LIFE_DEFAULTS["lifespan"])
    end = _plus_years(birth, lifespan)
    gone = (today - birth).days
    total = (end - birth).days
    ticks = [{"age": a, "at": _pct((_plus_years(birth, a) - birth).days, total)}
             for a in range(0, lifespan + 1, 10)]
    age = age_on(birth, today)
    next_age = (age // 10 + 1) * 10
    milestone = {"label": f"{next_age} 岁", "days": (_plus_years(birth, next_age) - today).days}
    if next_age >= lifespan:
        milestone = {"label": "预期寿命", "days": max(0, (end - today).days)}
    milestone["text"] = _y_m(milestone["days"])
    # 「这一岁」过了几成：点阵轴上当前那一格要按它画半格，不然只能整格涂色、
    # 39.5% 与 40% 看起来一模一样
    this_bday = _anniv(birth, today.year)
    if this_bday > today:
        this_bday = _anniv(birth, today.year - 1)
    span = (_anniv(birth, this_bday.year + 1) - this_bday).days
    retire_age = int(c.get("retire_age") or 0)
    marker = None
    if 0 < retire_age < lifespan:
        marker = {"label": f"退休 {retire_age}",
                  "at": _pct((_plus_years(birth, retire_age) - birth).days, total)}
    return {
        "ok": True,
        "birth_day": birth.isoformat(),
        "end_day": end.isoformat(),
        "lifespan": lifespan,
        "age": age,
        "lived_days": gone,
        "left_days": max(0, (end - today).days),
        "left_text": _y_m(max(0, (end - today).days)),
        "pct": _pct(gone, total),
        "year_pct": _pct((today - this_bday).days, span),
        # 当前这一岁的起点（上次生日）：悬停提示要写清「这一岁是从哪天起算的」，
        # 否则 8.5% 会和「本年已过 79.7%」打架，看着像算错了
        "age_start": this_bday.isoformat(),
        "ticks": ticks,
        "marker": marker,
        "milestone": milestone,
    }


def life_stats(cfg: dict | None, today: date) -> list:
    """趣味统计：全部由「活过的天数」按人均口径推出来，不是实测。"""
    c = _cfg(cfg)
    birth = parse_day(c.get("birth_day"))
    if birth is None or birth >= today:
        return []
    days = (today - birth).days
    return [
        {"key": "weekend", "label": "过完的周末", "value": days // 7, "unit": "个"},
        {"key": "meal", "label": "吃过的饭", "value": days * 3, "unit": "顿"},
        {"key": "sleep", "label": "睡着的日子", "value": int(days * SLEEP_RATIO), "unit": "天"},
        {"key": "fullmoon", "label": "看过的满月", "value": int(days / SYNODIC_MONTH), "unit": "轮"},
        {"key": "heart", "label": "心跳", "value": days * 24 * 60 * HEART_BPM, "unit": "次"},
        {"key": "breath", "label": "呼吸", "value": days * 24 * 60 * BREATH_PER_MIN, "unit": "次"},
    ]


def _y_m(days: int) -> str:
    """把天数说成「N 年 M 个月」——剩下 1 万天不如「27 年 5 个月」直观。"""
    if days <= 0:
        return "就是现在"
    years = days // 365
    months = (days % 365) // 30
    if years and months:
        return f"{years} 年 {months} 个月"
    if years:
        return f"约 {years} 年"
    if months:
        return f"{months} 个月"
    return f"{days} 天"


def retire_info(cfg: dict | None, today: date) -> dict:
    """退休倒计时：进度条画的是「出生 → 退休日」，不假设参加工作的年份。"""
    c = _cfg(cfg)
    birth = parse_day(c.get("birth_day"))
    if birth is None:
        return {"ok": False}
    retire_age = int(c.get("retire_age") or LIFE_DEFAULTS["retire_age"])
    work_days = int(c.get("work_days") or LIFE_DEFAULTS["work_days"])
    target = _plus_years(birth, retire_age)
    gone = (today - birth).days
    total = (target - birth).days
    left = (target - today).days
    return {
        "ok": True,
        "retire_day": target.isoformat(),
        "retire_age": retire_age,
        "passed": left <= 0,
        "days_left": max(0, left),
        "workdays_left": max(0, _workdays_between(today, target, work_days)),
        "pct": _pct(gone, total),
        "left_text": _y_m(max(0, left)),
        "work_days": work_days,
    }


def _workdays_between(d0: date, d1: date, work_days: int) -> int:
    """[d0, d1) 里的工作日数：周一为一周始，每周前 work_days 天算上班。"""
    total = (d1 - d0).days
    if total <= 0 or work_days <= 0:
        return 0
    weeks, rem = divmod(total, 7)
    n = weeks * work_days
    start = d0.weekday()
    for i in range(rem):
        if (start + i) % 7 < work_days:
            n += 1
    return n


def _lunar_order(month: int, day: int) -> tuple:
    """农历月日在一年里的先后：闰月排在同名普通月之后。"""
    m = int(month)
    return (abs(m), 1 if m < 0 else 0, int(day))


def lunar_age(birth_lunar_year: int, birth_month: int, birth_day: int, today: date) -> int:
    """农历周岁：按农历年数算，今年的农历生日还没到就减一。

    按农历录入的人过的是农历生日，周岁就该在农历生日那天长——否则会出现
    「生日卡写着还有 0 天，页头还说他 28 岁」这种自相矛盾。
    """
    pair = solar_to_lunar(today)
    if not pair or not birth_lunar_year:
        return 0
    passed = _lunar_order(*pair) >= _lunar_order(birth_month, birth_day)
    return lunar_year_of(today) - int(birth_lunar_year) - (0 if passed else 1)


def birthday_info(cfg: dict | None, today: date) -> dict:
    """生日：公历下一次 + 农历生日与它的下一次（缺 lunar_python 时农历缺席但不报错）。

    **主口径由录入方式决定，不由显示模式决定**：按农历录入的人过的是农历生日，
    倒数就该按农历算（与倒数日 lunar+repeat=year 同一套换算）；紧迫感模式只换配色，
    不许把卡片从农历翻成公历——那会让人以为生日换了日子。
    """
    c = _cfg(cfg)
    birth = parse_day(c.get("birth_day"))
    if birth is None:
        return {"ok": False}
    age = age_on(birth, today)
    nxt = _next_anniv(birth, today)
    lunar = {"available": lunar_available(), "text": "", "next_day": "", "days_left": None}
    lunar_md = None
    if lunar["available"]:
        got = solar_to_lunar(birth)
        if got:
            lunar_md = got
            lm, ld = got
            lunar["text"] = lunar_text(lm, ld)
            nxt_l = lunar_next_solar(lm, ld, today)
            if nxt_l:
                lunar["next_day"] = nxt_l.isoformat()
                lunar["days_left"] = (nxt_l - today).days
    primary = "lunar" if (str(c.get("birth_mode") or "") == "lunar"
                          and lunar["text"] and lunar["next_day"]) else "solar"
    turning = age_on(birth, nxt)
    label = "公历生日"
    next_day = nxt.isoformat()
    days_left = (nxt - today).days
    if primary == "lunar":
        next_day = lunar["next_day"]
        days_left = lunar["days_left"]
        label = f"农历{lunar['text']}"
        ly = lunar_year_of(birth)
        turning = lunar_age(ly, lunar_md[0], lunar_md[1], date.fromisoformat(next_day))
        age = lunar_age(ly, lunar_md[0], lunar_md[1], today)
    return {
        "ok": True,
        "age": age,
        "primary": primary,
        "label": label,
        "next_day": next_day,
        "days_left": days_left,
        "turning": turning,
        "solar_day": nxt.isoformat(),
        "solar_left": (nxt - today).days,
        "weekday": WEEKDAYS[nxt.weekday()],
        "lunar": lunar,
    }


QUOTES = [
    ("盛年不重来，一日难再晨。及时当勉励，岁月不待人。", "陶渊明《杂诗》"),
    ("逝者如斯夫，不舍昼夜。", "《论语·子罕》"),
    ("少壮不努力，老大徒伤悲。", "汉乐府《长歌行》"),
    ("人生天地之间，若白驹之过隙，忽然而已。", "《庄子·知北游》"),
    ("前不见古人，后不见来者。念天地之悠悠，独怆然而涕下。", "陈子昂《登幽州台歌》"),
    ("年年岁岁花相似，岁岁年年人不同。", "刘希夷《代悲白头翁》"),
    ("莫等闲、白了少年头，空悲切。", "岳飞《满江红》"),
    ("哀吾生之须臾，羡长江之无穷。", "苏轼《赤壁赋》"),
    ("君不见高堂明镜悲白发，朝如青丝暮成雪。", "李白《将进酒》"),
    ("生年不满百，常怀千岁忧。", "《古诗十九首》"),
    ("黑发不知勤学早，白首方悔读书迟。", "颜真卿《劝学》"),
    ("少年易老学难成，一寸光阴不可轻。", "朱熹《偶成》"),
    ("读书不觉已春深，一寸光阴一寸金。", "王贞白《白鹿洞二首》"),
    ("花开堪折直须折，莫待无花空折枝。", "杜秋娘《金缕衣》"),
    ("向之所欣，俯仰之间，已为陈迹。", "王羲之《兰亭集序》"),
    ("你热爱生命吗？那么别浪费时间，因为时间是组成生命的材料。", "富兰克林"),
    ("完成工作的方法是爱惜每一分钟。", "达尔文"),
    ("时间是我的财产，我的田亩是时间。", "歌德"),
]


def quote_of(today: date) -> dict:
    """每日一句：本地清单按「年内第几天」取，同一天永远同一句，离线可用、不调 AI。"""
    text, source = QUOTES[(today.timetuple().tm_yday - 1) % len(QUOTES)]
    return {"text": text, "source": source}


# 一言（Hitokoto）：公开、无需 Key 的中文句子接口。只给「换一句」用——
# 每日那句仍走本地清单，断网/接口挂了这一页照样能开。
HITOKOTO_URL = "https://v1.hitokoto.cn/?encode=json&c=d&c=i&c=k"


def _hitokoto(timeout: float = 4.0):
    """拉一句一言；失败/内容不对返回 None（调用方回落本地）。"""
    import json
    import urllib.request

    req = urllib.request.Request(HITOKOTO_URL, headers={
        # 默认的 Python-urllib UA 会被一些网关直接挡掉，带一个正常的
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Daymark/2.2",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8", "replace"))
    text = str(payload.get("hitokoto") or "").strip()
    if not text or len(text) > 140:
        return None
    who = str(payload.get("from_who") or "").strip()
    src = str(payload.get("from") or "").strip()
    if who and src:
        source = f"{who}《{src}》"
    elif src:
        source = f"《{src}》"
    else:
        source = who or "一言"
    return {"text": text, "source": source}


def swap_quote(today: date | None = None) -> tuple:
    """换一句：优先一言，拉不到就**静默**回落本地（与当天那句错开一条）。

    返回 (quote, online)。降级要留痕但不打扰用户：线上失败写一条 WARNING，
    页面拿到的是「另一句本地句子」，不弹错误。
    """
    try:
        got = _hitokoto()
    except Exception as exc:          # 断网 / 超时 / 网关挡 UA / 返回不是 JSON
        log.warning("一言接口不可用，回落到本地句子：%s", exc)
        got = None
    if got:
        return got, True
    day = (today or date.today()).timetuple().tm_yday
    text, source = QUOTES[day % len(QUOTES)]      # 与 quote_of 的当日那条错开一格
    return {"text": text, "source": source}, False


LUNAR_YEAR_MIN = 1900


def birth_form(cfg: dict | None, today: date) -> dict:
    """录入区要的一切：模式、公历回显、农历三段下拉的可选值与换算预览。

    月/日两张表复用倒数日那一份（LUNAR_MONTHS / LUNAR_DAYS），只在选中的农历年**有闰月**
    时插一条「闰X月」——闰不闰逐年不同，写死一份 12 个月会让「闰五月」在没闰月的年份里
    照样能选，存进去就得靠回落猜。
    """
    c = _cfg(cfg)
    year = int(c.get("lunar_year") or 0)
    leap = lunar_leap_month(year) if year and lunar_available() else 0
    months = []
    for i, name in enumerate(LUNAR_MONTHS, start=1):
        months.append({"value": i, "label": name})
        if leap == i:
            months.append({"value": -i, "label": f"闰{name}"})
    y, m, d = (year, int(c.get("lunar_month") or 0), int(c.get("lunar_day") or 0))
    preview = lunar_to_solar(y, m, d) if (m and d) else None
    return {
        "mode": str(c.get("birth_mode") or "solar"),
        "solar_day": str(c.get("birth_day") or ""),
        "lunar_year": y,
        "lunar_month": m,
        "lunar_day": d,
        "available": lunar_available(),
        "years": list(range(today.year, LUNAR_YEAR_MIN - 1, -1)),
        "months": months,
        "days": [{"value": i, "label": name} for i, name in enumerate(LUNAR_DAYS, start=1)],
        "leap_month": leap,
        "preview_solar": preview.isoformat() if preview else "",
        "lunar_text": lunar_text(m, d),
    }


def overview(cfg: dict | None, now: datetime | None = None) -> dict:
    """一次给全页面：设置回显 + 录入区 + 五块视图数据。没填生日时只有节奏条与每日一句。"""
    c = _cfg(cfg)
    n = now or datetime.now()
    today = n.date()
    bar = life_bar(c, today)
    return {
        "now": n.strftime("%Y-%m-%d %H:%M:%S"),
        "now_ms": int(n.timestamp() * 1000),
        "today": today.isoformat(),
        "configured": bool(bar["ok"]),
        "settings": c,
        "birth": birth_form(c, today),
        "quote": quote_of(today),
        "rhythm": rhythm(n),
        "life": bar,
        "stats": life_stats(c, today),
        "retire": retire_info(c, today),
        "birthday": birthday_info(c, today),
    }
