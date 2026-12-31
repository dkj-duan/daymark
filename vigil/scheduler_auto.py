"""调度器自动化任务 Mixin + 自动化失败 AI 根因诊断。"""
from __future__ import annotations

import datetime
import json
import logging
import threading
import time

from . import auto_cron
from .storage import now_ms

log = logging.getLogger("vigil.scheduler")


def diagnose_auto_failure(storage, task: dict, run_or_result: dict) -> dict:
    """调用当前配置的 AI（auto 场景）对失败的自动化任务生成简短根因诊断与修复建议。

    无有效 LLM Key 或调用失败时安全降级返回 `{"ok": False, "diagnosis": "", "error": ...}`，
    绝不抛出阻塞主调度链路。
    """
    from . import reports
    from .history_qa import redact_secrets
    from .settings_contract import llm_config

    # 统一入口就叫 llm_config（scene="auto" 走 AI 场景里给自动化配的连接）。
    # 以前这里写的是不存在的 resolve_llm_config：ImportError 发生在 try 之外，
    # 诊断和外面那条失败通知一起死。
    cfg = llm_config(storage, scene="auto")
    if not cfg.get("api_key"):
        return {"ok": False, "diagnosis": "", "error": "未配置可用的 AI 模型 Key"}

    name = str(task.get("name") or f"任务 #{task.get('id')}")
    err_text = redact_secrets(str(run_or_result.get("error") or "未知错误"))[:1500]
    steps = run_or_result.get("steps") or []
    step_lines = []
    for idx, st in enumerate(steps[-8:], 1):
        if not isinstance(st, dict):
            continue
        sn = st.get("title") or st.get("id") or f"步骤{idx}"
        ss = st.get("status") or ""
        se = redact_secrets(str(st.get("error") or st.get("summary") or ""))[:220]
        step_lines.append(f"{idx}. [{ss}] {sn}: {se}")
    steps_block = "\n".join(step_lines) if step_lines else "（无步骤明细）"

    prompt = (
        f"自动化任务「{name}」执行失败，请用简洁中文在 120 字以内给出：\n"
        "1. 最可能的根因\n"
        "2. 1~2 条具体可执行的修复建议\n\n"
        f"错误信息：\n{err_text}\n\n"
        f"最近步骤：\n{steps_block}"
    )
    try:
        text = reports.llm_chat_once(
            cfg,
            system="你是严谨的桌面自动化与运维排障助手。回答简短直接，不寒暄，不编造不存在的配置。",
            user=prompt,
            max_tokens=400,
            temperature=0.2,
            scene="auto",
        )
        return {"ok": True, "diagnosis": str(text or "").strip(), "error": ""}
    except Exception as exc:  # noqa: BLE001
        log.warning("自动化失败 AI 诊断调用失败 task=%s：%s", task.get("id"), exc)
        return {"ok": False, "diagnosis": "", "error": str(exc)}


class SchedulerAutoMixin:
    """定时/间隔/链式/事件驱动自动化任务调度与结果通知 Mixin。"""

    CHAIN_DEPTH_MAX = 5
    MANUAL_TRIGGERS = ("manual", "resume", "launcher", "webhook")

    def _stop_registry(self):
        if not hasattr(self, "_auto_stop_lock"):
            self._auto_stop_lock = threading.Lock()
        if not hasattr(self, "_auto_run_stops"):
            self._auto_run_stops = {}
        return self._auto_stop_lock, self._auto_run_stops

    def stop_auto_run(self, run_id: int) -> bool:
        """向正在执行的自动化任务发送停止信号。返回是否命中活跃执行。"""
        lock, reg = self._stop_registry()
        with lock:
            ev = reg.get(int(run_id))
        if ev is not None:
            ev.set()
            log.info("已向自动化执行 run=%s 发送停止信号", run_id)
            return True
        return False

    def _check_auto_tasks(self):
        from .scheduler import _SCHED_CLOCK_SKEW_MS, _missed_today, _parse_hhmm
        try:
            now = datetime.datetime.now()
            today = now.strftime("%Y-%m-%d")
            minute_stamp = now.strftime("%Y-%m-%d %H:%M")
            if len(self._auto_fired) > 200:
                self._auto_fired = {k for k in self._auto_fired if str(k[1]).startswith(today)}
            for task in self.storage.list_enabled_auto_tasks():
                task_id = task["id"]
                if task_id in self._auto_inflight:
                    continue
                schedule = task.get("schedule") or {}
                kind = str(schedule.get("kind") or "daily")
                if kind in ("chain", "event", "webhook"):
                    continue
                if kind == "cron":
                    expr = str(schedule.get("expr") or "").strip()
                    if not expr or not auto_cron.matches_cron(expr, now):
                        continue
                    key = (task_id, minute_stamp)
                    if key in self._auto_fired:
                        continue
                    minute_floor_ms = int(now.replace(second=0, microsecond=0).timestamp() * 1000)
                    if int(task.get("last_run") or 0) >= minute_floor_ms:
                        continue
                    self._auto_fired.add(key)
                    log.info("自动化任务 Cron 到点执行 id=%s name=%s expr=%s",
                             task_id, task.get("name"), expr)
                    self._submit_auto(task_id, fired_key=key)
                    continue
                if kind == "interval":
                    try:
                        hours = max(1, min(int(float(schedule.get("hours", 24))), 72))
                    except (TypeError, ValueError):
                        hours = 24
                    period_ms = hours * 3_600_000
                    last = int(task.get("last_run") or 0)
                    now_ms_val = int(now.timestamp() * 1000)
                    if last:
                        if now_ms_val - last < period_ms:
                            continue
                    else:
                        if now_ms_val - int(task.get("created_at") or 0) < period_ms - _SCHED_CLOCK_SKEW_MS:
                            continue
                    log.info("自动化任务间隔到点执行 id=%s name=%s（每 %d 小时）",
                             task_id, task.get("name"), hours)
                    self._submit_auto(task_id)
                    continue
                if kind == "weekdays" and now.weekday() >= 5:
                    continue
                if kind == "weekly":
                    try:
                        want_day = int(schedule.get("day", 0))
                    except (TypeError, ValueError):
                        want_day = 0
                    if now.weekday() != want_day:
                        continue
                hh, mm = _parse_hhmm(schedule.get("time"), 9, 0)
                due_at = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if now < due_at:
                    continue
                due_ms = int(due_at.timestamp() * 1000)
                if _missed_today(due_ms, int(task.get("created_at") or 0)):
                    continue
                if int(task.get("last_run") or 0) >= due_ms:
                    continue
                key = (task_id, today)
                if key in self._auto_fired:
                    continue
                self._auto_fired.add(key)
                log.info("自动化任务到点执行 id=%s name=%s", task_id, task.get("name"))
                self._submit_auto(task_id, fired_key=key)
        except Exception:
            log.exception("自动化任务调度失败")

    def _submit_auto(self, task_id: int, run_id=None, trigger: str = "schedule",
                     resume_run_id=None, depth: int = 0, fired_key=None,
                     event_payload=None) -> bool:
        self._auto_inflight.add(task_id)
        try:
            self._pool.submit(self._run_auto_task, task_id, run_id, trigger,
                              resume_run_id, depth, event_payload)
        except Exception as exc:  # noqa: BLE001
            self._auto_inflight.discard(task_id)
            if fired_key is not None:
                self._auto_fired.discard(fired_key)
            log.exception("自动化任务入队失败 id=%s run=%s", task_id, run_id)
            self._abandon_run(run_id, task_id, f"入队执行失败：{exc}")
            return False
        return True

    def submit_auto_run(self, task_id: int, run_id: int, trigger: str = "manual",
                        resume_run_id=None, event_payload=None):
        self._submit_auto(task_id, run_id, trigger, resume_run_id,
                          event_payload=event_payload)

    def _abandon_run(self, run_id, task_id: int, reason: str) -> None:
        log.warning("自动化任务未正常完成 id=%s run=%s：%s", task_id, run_id, reason)
        target = run_id or self._latest_running_run(task_id)
        if not target:
            return
        try:
            row = self.storage.get_auto_run(target)
            if not row or row["status"] != "running":
                return
            self.storage.finish_auto_run(target, "failed", steps=row.get("steps"),
                                         error=reason)
            self.storage.mark_auto_task_run(task_id, "failed")
        except Exception:  # noqa: BLE001
            log.exception("收尾未完成的自动化记录失败 run=%s", target)

    def _latest_running_run(self, task_id):
        try:
            for row in self.storage.list_auto_runs(task_id, 5):
                if row["status"] == "running":
                    return row["id"]
        except Exception:  # noqa: BLE001
            log.exception("查找进行中的执行记录失败 task=%s", task_id)
        return None

    def _run_auto_task(self, task_id: int, run_id=None, trigger: str = "schedule",
                       resume_run_id=None, depth: int = 0, event_payload=None):
        started = time.time()
        stop_ev = threading.Event()
        registered_run_id = None
        try:
            task = self.storage.get_auto_task(task_id)
            if not task:
                self._abandon_run(run_id, task_id, "任务已删除，未执行")
                return
            if not task["enabled"] and trigger not in self.MANUAL_TRIGGERS:
                self._abandon_run(run_id, task_id, "任务已停用，未执行")
                return
            if run_id is None:
                run_id = self._latest_running_run(task_id) or self.storage.start_auto_run(task_id, trigger)
            registered_run_id = int(run_id)
            lock, reg = self._stop_registry()
            with lock:
                reg[registered_run_id] = stop_ev
            from . import auto_engine
            result = auto_engine.run_task(self.storage, task, trigger=trigger,
                                          run_id=run_id,
                                          should_stop=stop_ev.is_set,
                                          resume_run_id=resume_run_id,
                                          notifier=self.notifier,
                                          event_payload=event_payload)
            self._notify_auto_result(
                task, result, int((time.time() - started) * 1000))
            if result.get("status") == "ok":
                self._fire_chain_tasks(task_id, depth)
        except Exception as exc:
            log.exception("自动化任务执行异常 id=%s", task_id)
            self._abandon_run(run_id, task_id, f"执行异常：{exc}")
        finally:
            if registered_run_id is not None:
                lock, reg = self._stop_registry()
                with lock:
                    reg.pop(registered_run_id, None)
            self._auto_inflight.discard(task_id)

    def fire_event(self, event_name: str, payload: dict | None = None) -> int:
        ev = str(event_name or "").strip().lower()
        if not ev:
            return 0
        data = dict(payload or {})
        data.setdefault("event", ev)
        data.setdefault("ts", now_ms())
        try:
            haystack = json.dumps(data, ensure_ascii=False).lower()
        except (TypeError, ValueError):
            haystack = str(data).lower()

        fired = 0
        now_mono = time.monotonic()
        try:
            tasks = self.storage.list_enabled_auto_tasks()
        except Exception as exc:
            log.debug("事件触发读取自动化任务失败（%s）：%s", ev, exc)
            return 0
        for task in tasks:
            schedule = task.get("schedule") or {}
            if str(schedule.get("kind") or "") != "event":
                continue
            if str(schedule.get("event") or "").strip().lower() != ev:
                continue
            match_kw = str(schedule.get("match") or "").strip().lower()
            if match_kw and match_kw not in haystack:
                continue
            tid = int(task["id"])
            if tid in self._auto_inflight:
                log.debug("事件触发跳过：任务 %s 正在执行", tid)
                continue
            cooldown = max(0, int(schedule.get("cooldown_sec") or 60))
            ckey = (tid, ev)
            last_at = self._event_cooldowns.get(ckey)
            if cooldown and last_at is not None and (now_mono - last_at) < cooldown:
                log.debug("事件触发冷却中跳过：task=%s event=%s", tid, ev)
                continue
            self._event_cooldowns[ckey] = now_mono
            run_id = self.storage.start_auto_run(tid, f"event:{ev}")
            log.info("事件触发自动化 id=%s name=%s event=%s", tid, task.get("name"), ev)
            if self._submit_auto(tid, run_id, f"event:{ev}", None, 0, event_payload=data):
                fired += 1
        return fired

    def _fire_chain_tasks(self, finished_task_id: int, depth: int = 0):
        if depth >= self.CHAIN_DEPTH_MAX:
            log.warning("链式触发达到深度上限（%d），停止继续点燃", depth)
            return
        for task in self.storage.list_enabled_auto_tasks():
            schedule = task.get("schedule") or {}
            if (str(schedule.get("kind") or "") != "chain"
                    or int(schedule.get("task_id") or 0) != finished_task_id):
                continue
            if task["id"] in self._auto_inflight:
                log.info("链式触发跳过：任务 %s 正在执行", task["id"])
                continue
            run_id = self.storage.start_auto_run(task["id"], "chain")
            log.info("链式触发 id=%s name=%s（上游任务 %s 成功）",
                     task["id"], task.get("name"), finished_task_id)
            self._submit_auto(task["id"], run_id, "chain", None, depth + 1)

    def _notify_auto_result(self, task: dict, result: dict, duration_ms: int):
        conf = task.get("deliver") if isinstance(task.get("deliver"), dict) else {}
        mode = str((conf or {}).get("notify") or "failure")
        if mode not in ("failure", "on_change", "always"):
            return
        status = str(result.get("status") or "")
        if status == "cancelled" and mode != "always":
            return
        recovered = False
        if mode == "on_change":
            prev_status = ""
            cur_id = result.get("run_id")
            try:
                for row in self.storage.list_auto_runs(task["id"], 6):
                    if cur_id and row.get("id") == cur_id:
                        continue
                    if row.get("status") in ("ok", "failed"):
                        prev_status = str(row["status"])
                        break
            except Exception as exc:  # noqa: BLE001
                log.debug("读取上次运行状态失败（降级按普通告警处理）：%s", exc)
            if status == "ok":
                if prev_status != "failed":
                    return
                recovered = True
            elif status == "failed":
                if prev_status == "failed":
                    log.info("自动化任务连续失败，on_change 模式已静默重复告警 task=%s", task.get("id"))
                    return
            else:
                return
        elif mode == "failure" and status == "ok":
            return
        ok = status == "ok"
        skipped = status == "skipped"
        cancelled = status == "cancelled"
        if recovered:
            head = "已恢复正常"
        elif ok:
            head = "执行成功"
        elif skipped:
            head = "已跳过"
        elif cancelled:
            head = "已手动停止"
        else:
            head = "执行失败"
        bits = [f"{head} · 耗时 {max(1, int(duration_ms / 1000))}s"]
        if ok:
            bits.append(f"产出 {len(result.get('output_md') or '')} 字")
            digest = str(result.get("output_md") or "").strip()
            digest = " ".join(digest.split())[:120]
            if digest:
                bits.append(digest)
        elif skipped:
            bits.append("上游无数据，已按节点设置跳过本次执行")
        elif cancelled:
            bits.append("执行过程已按请求终止")
        else:
            bits.append(str(result.get("error") or "未知原因")[:300])
            if conf.get("ai_diagnose"):
                diag = diagnose_auto_failure(self.storage, task, result)
                if diag.get("ok") and diag.get("diagnosis"):
                    bits.append(f"AI 诊断：{diag['diagnosis'][:220]}")
        name = task.get("name") or f"#{task.get('id')}"
        try:
            self.notifier.send_state({"name": name, "id": None}, "auto",
                                     " · ".join(bits))
        except Exception:  # noqa: BLE001
            log.exception("自动化结果通知失败 task=%s", task.get("id"))
