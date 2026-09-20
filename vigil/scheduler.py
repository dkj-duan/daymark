"""调度器：按每个监控自己的间隔触发检查，线程池并发执行，维护状态机并触发通知。

状态机（每个监控独立）：
  pending --首次检查--> up / degraded / down
  up/degraded --连续失败达到重试次数--> down（开启故障事件 + 发通知）
  down --任意一次成功--> up（关闭故障事件 + 发恢复通知）
  失败但未达重试次数：界面状态保持不变（防抖），但心跳仍如实记录这次失败。

服务重启后：如有未关闭的故障事件，监控直接以 down 状态恢复运行，
保证恢复通知仍然有效。
"""
import concurrent.futures
import datetime
import re
import threading
import time
import traceback

from . import checker
from .storage import STATUS_DEGRADED, STATUS_DOWN, STATUS_UP, now_ms


def _interval_of(mon: dict) -> float:
    cfg = mon.get("config") or {}
    try:
        return max(5.0, float(cfg.get("interval", 60)))
    except (TypeError, ValueError):
        return 60.0


def _parse_hhmm(value, default_h: int, default_m: int) -> tuple:
    """"HH:MM" -> (h, m)，非法回落默认值。"""
    m = re.match(r"^(\d{1,2}):(\d{2})$", str(value or "").strip())
    if not m:
        return default_h, default_m
    return min(23, int(m.group(1))), min(59, int(m.group(2)))


def _retries_of(mon: dict) -> int:
    cfg = mon.get("config") or {}
    try:
        return max(1, int(cfg.get("retries", 2)))
    except (TypeError, ValueError):
        return 2


class Runtime:
    """单个监控的运行时状态（与数据库记录分离，重启即重建）。"""

    __slots__ = ("state", "fails", "next_run", "last_check", "latency", "message")

    def __init__(self, next_run: float):
        self.state = "pending"      # pending / up / degraded / down / paused
        self.fails = 0
        self.next_run = next_run
        self.last_check = 0
        self.latency = None
        self.message = ""


class Scheduler:
    TICK = 0.5          # 主循环步长（秒）
    RELOAD_EVERY = 3.0  # 与数据库配置同步的周期（秒）
    PRUNE_EVERY = 3600  # 心跳保留策略清理周期（秒）
    REPORT_SYNC_EVERY = 300    # git 提交收集周期（秒）
    REPORT_CHECK_EVERY = 60    # 报告自动生成时刻检查周期（秒）
    TODO_CHECK_EVERY = 30      # 待办到期提醒检查周期（秒）

    def __init__(self, storage, notifier, stop_event: threading.Event, max_workers: int = 12):
        self.storage = storage
        self.notifier = notifier
        self.stop_event = stop_event
        self._pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="vigil-check")
        self.monitors = {}   # id -> monitor dict（数据库缓存）
        self.runtime = {}    # id -> Runtime
        self._inflight = set()
        self._lock = threading.RLock()
        self._last_reload = 0.0
        self._last_prune = time.time()
        self._last_report_sync = time.time()
        self._last_report_check = time.time()
        self._last_todo_check = time.time()
        self._report_fired = set()   # 本次运行已自动生成的 (kind, period, 触发日)
        self._thread = None

    # ---------- 生命周期 ----------

    def start(self):
        self.reload()
        self._thread = threading.Thread(target=self._loop, name="vigil-scheduler", daemon=True)
        self._thread.start()

    def stop(self):
        self._pool.shutdown(wait=False, cancel_futures=True)

    def refresh_soon(self):
        """监控配置刚被增删改时调用，让主循环立刻同步一次。"""
        self._last_reload = 0.0

    # ---------- 配置同步 ----------

    def reload(self):
        with self._lock:
            rows = self.storage.list_monitors()
            open_incidents = self.storage.open_incident_map()
            seen = set()
            now = time.time()
            for i, mon in enumerate(rows):
                mid = mon["id"]
                seen.add(mid)
                self.monitors[mid] = mon
                rt = self.runtime.get(mid)
                if rt is None:
                    # 首次加入时错开首检时间，避免所有检查同时打出去
                    rt = Runtime(next_run=now + 0.4 * (i % 20))
                    self.runtime[mid] = rt
                    if mid in open_incidents:
                        rt.state = "down"  # 重启前就在故障中，保持 down 以便发恢复通知
                if not mon["active"]:
                    rt.state = "paused"
                elif rt.state == "paused":
                    rt.state = "pending"
                    rt.next_run = now
            for mid in list(self.runtime):
                if mid not in seen:
                    self.runtime.pop(mid, None)
                    self.monitors.pop(mid, None)
            self._last_reload = time.time()

    # ---------- 主循环 ----------

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                now = time.time()
                if now - self._last_reload >= self.RELOAD_EVERY:
                    self.reload()
                due = []
                with self._lock:
                    for mid, rt in self.runtime.items():
                        mon = self.monitors.get(mid)
                        if mon is None or rt.state == "paused" or mid in self._inflight:
                            continue
                        if rt.next_run <= now:
                            rt.next_run = now + _interval_of(mon)  # 先推进，避免重复入队
                            self._inflight.add(mid)
                            due.append(mid)
                for mid in due:
                    self._pool.submit(self._run_check, mid)
                if now - self._last_prune >= self.PRUNE_EVERY:
                    self._prune()
                if now - self._last_report_sync >= self.REPORT_SYNC_EVERY:
                    self._last_report_sync = now
                    self._pool.submit(self._sync_report_projects)
                if now - self._last_report_check >= self.REPORT_CHECK_EVERY:
                    self._last_report_check = now
                    self._pool.submit(self._auto_generate_reports)
                if now - self._last_todo_check >= self.TODO_CHECK_EVERY:
                    self._last_todo_check = now
                    self._pool.submit(self._check_todo_reminders)
            except Exception:
                traceback.print_exc()
            self.stop_event.wait(self.TICK)

    def _check_todo_reminders(self):
        """待办到期提醒：到提醒时间的未完成项走全局通知渠道，并打上已提醒标记。"""
        try:
            now_ms = int(time.time() * 1000)
            for todo in self.storage.due_todo_reminders(now_ms):
                title = (todo.get("title") or "待办").strip()
                due = todo.get("due_at")
                if due and due < now_ms:
                    when = "已逾期，请尽快处理"
                elif due:
                    d = datetime.datetime.fromtimestamp(due / 1000)
                    when = f"截止时间 {d:%m-%d %H:%M}"
                else:
                    when = "到提醒时间了"
                notes = (todo.get("notes") or "").strip()
                if notes:
                    when = f"{when}；{notes[:80]}"
                # 通知标题带任务名（_compose 对 todo 事件会补「待办提醒」前缀）
                fake = {"name": title, "notify": {}}
                try:
                    results = self.notifier.send_state(fake, "todo", when)
                    ok = any(r == "ok" for _, r in (results or []))
                    if results and not ok:
                        print(f"[vigil] 待办提醒「{title}」渠道均未成功：{results}")
                    elif results:
                        print(f"[vigil] 待办提醒已发送：{title}")
                except Exception:
                    traceback.print_exc()
                self.storage.mark_todo_reminded(todo["id"])
        except Exception:
            traceback.print_exc()

    def _prune(self):
        self._last_prune = time.time()
        try:
            days = int(self.storage.get_setting("retention_days", 30) or 30)
            n = self.storage.prune_heartbeats(now_ms() - days * 86_400_000)
            if n:
                print(f"[vigil] 已清理 {n} 条过期心跳（保留 {days} 天）")
        except Exception:
            traceback.print_exc()

    # ---------- 日报定时任务 ----------

    def _sync_report_projects(self):
        """收集所有活跃项目的新 git 提交。"""
        try:
            from . import reports
            for name, added, err in reports.sync_all(self.storage):
                if err:
                    print(f"[vigil] 项目 {name} 提交收集失败：{err}")
                elif added:
                    print(f"[vigil] 项目 {name} 收集 {added} 条新提交")
        except Exception:
            traceback.print_exc()

    def _auto_generate_reports(self):
        """到达配置时刻自动生成日报/周报（可配置邮件发送）。"""
        try:
            from . import reports
            cfg = reports.report_settings(self.storage)
            now = datetime.datetime.now()
            today = now.strftime("%Y-%m-%d")
            jobs = [("daily", today, _parse_hhmm(cfg.get("daily_time"), 22, 0))]
            week_start = now.date() - datetime.timedelta(days=now.date().weekday())
            weekly_day = int(cfg.get("weekly_day", 5) or 5)   # 0=周一 ... 6=周日
            if now.date().weekday() == weekly_day:
                jobs.append(("weekly", week_start.strftime("%Y-%m-%d"),
                             _parse_hhmm(cfg.get("weekly_time"), 18, 0)))
            for kind, period, (hh, mm) in jobs:
                due_at = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if now < due_at:
                    continue
                key = (kind, period, today)
                if key in self._report_fired:
                    continue
                if self.storage.get_report(kind, period):
                    self._report_fired.add(key)  # 已存在（手动生成过）不再重复生成
                    continue
                self._report_fired.add(key)
                res = reports.generate(self.storage, kind, period)
                what = "日报" if kind == "daily" else "周报"
                print(f"[vigil] 已自动生成{what}（{period}，"
                      f"{'LLM' if res['source'] == 'llm' else '模板'}）")
                if cfg.get("email_enabled"):
                    self._send_report_email(kind, period)
        except Exception:
            traceback.print_exc()

    def _send_report_email(self, kind: str, period: str):
        try:
            from . import reports
            rep = self.storage.get_report(kind, period)
            if not rep:
                return
            title = "工作日报" if kind == "daily" else "工作周报"
            subject = f"【Vigil {title}】{period}"
            res = self.notifier.send_custom(subject, rep["content_md"],
                                            reports.report_email_html(kind, rep["content_md"]))
            print(f"[vigil] {title}邮件发送：{res}")
        except Exception:
            traceback.print_exc()

    # ---------- 执行检查 ----------

    def _run_check(self, monitor_id: int):
        try:
            with self._lock:
                mon = self.monitors.get(monitor_id)
            if mon is not None:
                try:
                    result = checker.check(mon)
                except Exception as e:  # 检查器自身异常也按故障处理
                    result = checker.CheckResult(False, "down", 0, f"检查器异常：{e}")
                self.apply_result(mon, result)
        finally:
            with self._lock:
                self._inflight.discard(monitor_id)

    def apply_result(self, mon: dict, result: checker.CheckResult):
        """把一次检查结果推进状态机。独立成方法便于单元测试。"""
        mid = mon["id"]
        t = now_ms()
        with self._lock:
            rt = self.runtime.get(mid)
            if rt is None:
                return
            prev = rt.state
            rt.last_check = t
            rt.latency = result.latency_ms
            rt.message = result.message
            if not mon.get("active"):
                return  # 已暂停：只记心跳，不动状态机
            if result.ok:
                rt.fails = 0
                rt.state = result.status  # up / degraded
                recovered = prev == "down"
            else:
                rt.fails += 1
                recovered = False
                if rt.fails >= _retries_of(mon) and prev != "down":
                    rt.state = "down"
                # 未达重试次数：保持原状态（防抖）

        # 心跳如实记录本次结果（失败就是失败，即便还没"判定"为故障）
        if result.status == "up":
            hb = STATUS_UP
        elif result.status == "degraded":
            hb = STATUS_DEGRADED
        else:
            hb = STATUS_DOWN
        self.storage.insert_heartbeat(mid, t, hb, result.latency_ms, result.message[:500])

        if rt.state == "down" and prev != "down":
            self.storage.open_incident(mid, t, result.message[:500])
            self._notify(mon, "down", result.message, None)
        elif result.ok and prev == "down":
            duration = self.storage.close_incidents(mid, t)
            self._notify(mon, "up", result.message, duration)

    def _notify(self, mon: dict, event: str, message: str, duration_ms):
        if not mon.get("notify"):
            return
        try:
            self.notifier.send_state(mon, event, message, duration_ms)
        except Exception:
            traceback.print_exc()

    # ---------- 对外查询 / 操作 ----------

    def get_state(self, monitor_id: int) -> dict:
        with self._lock:
            rt = self.runtime.get(monitor_id)
            if rt is None:
                return {"state": "pending", "latency": None, "last_check": 0, "message": "", "fails": 0}
            return {"state": rt.state, "latency": rt.latency, "last_check": rt.last_check,
                    "message": rt.message, "fails": rt.fails}

    def force_check(self, monitor_id: int) -> bool:
        """立即触发一次检查（手动）。返回是否成功入队。"""
        with self._lock:
            rt = self.runtime.get(monitor_id)
            mon = self.monitors.get(monitor_id)
            if rt is None or mon is None or monitor_id in self._inflight:
                return False
            self._inflight.add(monitor_id)
        self._pool.submit(self._run_check, monitor_id)
        with self._lock:
            rt.next_run = time.time() + _interval_of(mon)
        return True

    def dry_check(self, mtype: str, target: str, config: dict) -> checker.CheckResult:
        """只做一次探测，不落库、不通知（"测试"按钮用）。"""
        mon = {"id": 0, "name": "test", "type": mtype, "target": target,
               "config": config or {}, "notify": False, "active": True}
        return checker.check(mon)
