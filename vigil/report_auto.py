"""自动周期报告的调度规划与执行。

从 scheduler.py 拆出，保持调度器只负责“到点调用”；本模块负责：
- 周报上一完整周、月/季/年上一完整周期的到点判定与启动补跑；
- 去重/邮件回调由 Scheduler 注入（fired 集合、mail_sent/mark/send）；
- 个人项目由 reports.generate 的默认 work 范围排除，这里不重复过滤。
"""
import datetime
import logging

from . import report_period
from . import reports

log = logging.getLogger("vigil.scheduler")


def auto_generate_reports(storage, fired: set, parse_hhmm,
                          mail_sent, mark_mail_sent, send_email):
    """到达配置时刻自动生成日报/周/月/季/年报告（可配置邮件发送）。"""
    try:
        cfg = reports.report_settings(storage)
        now = datetime.datetime.now()
        today_date = now.date()
        today = today_date.strftime("%Y-%m-%d")
        jobs = [("daily", today, parse_hhmm(cfg.get("daily_time"), 22, 0))]

        # 生成日是本周 weekly_day，上一完整周（周一～周日）此时已结束，
        # 周期取上周一；取本周一会变成"本周至今"，与设置页承诺不符
        week_start = (today_date - datetime.timedelta(days=today_date.weekday())
                      - datetime.timedelta(days=7))
        # 0=周一 ... 6=周日。不能写 `or 5`：0 是假值，会把"周一"错当成周五，
        # 于是周报生成日选周一的人永远收不到周报（test_weekly_period_is_last_complete_week 守这个）
        weekly_day = cfg.get("weekly_day")
        weekly_day = 5 if weekly_day is None else max(0, min(6, int(weekly_day)))
        if cfg.get("weekly_enabled", True) and today_date.weekday() == weekly_day:
            jobs.append(("weekly", week_start.strftime("%Y-%m-%d"),
                         parse_hhmm(cfg.get("weekly_time"), 18, 0)))

        # 月/季/年：当前周期首日的配置时刻之后即可生成上一完整周期；应用当时
        # 没开也能补跑。已有存档不覆盖，但仍按 email_enabled 发信。
        for kind, enabled_key, time_key, fallback in (
                ("monthly", "monthly_enabled", "monthly_time", (9, 0)),
                ("quarterly", "quarterly_enabled", "quarterly_time", (9, 0)),
                ("annual", "annual_enabled", "annual_time", (9, 0))):
            if not cfg.get(enabled_key, True):
                continue
            try:
                current = report_period.current_period(kind, today_date)
                start, _ = report_period.parse_period(kind, current)
            except ValueError:
                log.warning("周期解析失败，跳过自动%s：%s", kind, current)
                continue
            hh, mm = parse_hhmm(cfg.get(time_key), *fallback)
            due_at = datetime.datetime.combine(
                start, datetime.time(hour=hh, minute=mm))
            if now < due_at:
                continue
            jobs.append((kind, report_period.previous_period(kind, current),
                         (hh, mm)))

        for kind, period, (hh, mm) in jobs:
            due_at = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if now < due_at:
                continue
            key = (kind, period, today)
            if key in fired:
                continue
            # 先打标再干活：generate 可能跑 LLM 数十秒，两轮调度叠在一起会双生成/双发信
            fired.add(key)
            what = report_period.kind_label(kind)
            exists = bool(storage.get_report(kind, period))
            need_mail = bool(cfg.get("email_enabled")
                             and not mail_sent(kind, period))
            if exists and not need_mail:
                # 月/季/年在到期后每天都会走到这里：没信要发就别刷日志
                continue
            if exists:
                # 已存在（多半是白天手动生成过）就不再覆盖正文，但到点仍要按设置发信，
                # 否则"自动生成并发送"在手动生成过的日子里会静默不发这封信
                log.info("%s已存在，跳过生成只发信（%s）", what, period)
            else:
                if kind in ("monthly", "quarterly", "annual") and \
                        not reports.period_has_data(storage, kind, period):
                    # 启动补跑会检查上一完整周期；没有数据就不造空归档
                    log.info("自动%s跳过：%s 无工作数据", what, period)
                    continue
                res = reports.generate(storage, kind, period, generated_by="auto")
                log.info("已自动生成%s（%s，%s）", what, period,
                         "LLM" if res["source"] == "llm" else "模板")
            if need_mail:
                # 先记已发再发信：发信中途再来一轮只会跳过，不会双发
                mark_mail_sent(kind, period)
                send_email(kind, period)
    except Exception:
        log.exception("自动生成报告失败")
