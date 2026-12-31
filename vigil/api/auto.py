"""自动化任务：把需求编译成节点图、任务管理、执行留痕。

方法定义在 Mixin 上，由 vigil.api.Api 继承，对外仍是 Api 实例方法。

任务的**本体是节点图**（`auto_tasks.graph`）：用户在画布上改节点参数，
执行时严格按图跑。`goal` 只是最初那句自然语言需求，用来重新编排。

安全约定：deliver.headers 里通常放鉴权 token，接口输出一律掩码成 ***；
保存时值为 *** 或空串表示「保持原值」，null 表示删除该 header。
（与 settings 域 SECRET_FIELDS 同一套「掩码 + 留空不改」语义，用户不用重填。）
"""
from __future__ import annotations

import copy
import hmac
import logging
import re
import secrets as py_secrets
import threading
import time
import uuid

from .. import secrets as vigil_secrets
from .common import (
    ApiError,
    _clamp_int,
)

log = logging.getLogger("vigil.api.auto")

_MASK = "***"
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
# deliver.notify：跑完要不要发通知（never / failure / on_change 仅状态变化 / always）
_NOTIFY_MODES = ("never", "failure", "on_change", "always")
_DELIVER_FIELDS = ("type", "url", "method", "body_template", "notify")
GOAL_MAX = 2000

# 编译 job：一次模型调用要 5~20 秒，同步 HTTP 只能干等——改成后台线程 +
# 前端轮询状态，把「整理上下文 → 模型编排 → 校验排布」的分步进度亮出来。
# 进程级字典（单进程桌面端够用），30 分钟过期、最多留 20 条防膨胀。
_COMPILE_JOBS: dict = {}
_COMPILE_LOCK = threading.Lock()
_JOB_TTL_SEC = 1800
_JOB_MAX = 20
_PAUSE_SECONDS = 300


def _publish(job):
    """持有 _COMPILE_LOCK 时调用。唤醒当前任务的状态订阅者和暂停中的工作线程。"""
    job["revision"] += 1
    job["changed"].notify_all()


def _cancel(job, reason="已停止编排"):
    job.update(status="cancelled", paused=False, error=reason)
    _publish(job)


def _expire_pause(job):
    if job.get("paused") and time.monotonic() >= job["pause_until"]:
        _cancel(job, "暂停超过 5 分钟，已停止编排")


def _can_advance(job):
    """在同一把锁内等待和检查，避免停止之后仍提交回复或候选图。"""
    while job["paused"]:
        job["changed"].wait(max(0, job["pause_until"] - time.monotonic()))
        _expire_pause(job)
    return job["status"] == "running"


def _file_context(items):
    """只接收用户已预览的文本片段，不在服务端解析或打开客户端路径。"""
    from .. import auto_graph
    if not isinstance(items, list) or len(items) > 3:
        raise ApiError(400, "每次最多添加 3 个文件")
    files = []
    for item in items:
        if not isinstance(item, dict):
            raise ApiError(400, "无效的附件")
        name, text = item.get("name"), item.get("text")
        if (not isinstance(name, str) or not name.strip() or len(name) > 180
                or re.search(r"[\\/:\x00-\x1f]", name)
                or re.search(r"(?i)(^\.env\b|^id_(rsa|ed25519)|\.(pem|key|pfx|p12|db|sqlite3?)$)", name)
                or auto_graph.path_is_sensitive(name)):
            raise ApiError(400, "请移除敏感文件或无效文件名")
        if (not isinstance(text, str) or not text.strip() or len(text) > 6000
                or "\x00" in text or re.search(r"-----BEGIN [A-Z ]*PRIVATE KEY-----", text)):
            raise ApiError(400, "仅支持非空文本摘录，每份最多 6000 字，不能包含私钥")
        files.append({"name": name, "text": text})
    return files


def _prune_compile_jobs():
    """调用方须已持锁：清过期、封顶条数，防字典无限膨胀。"""
    now = time.time()
    for key, job in sorted(_COMPILE_JOBS.items(), key=lambda pair: pair[1]["created"]):
        if now - job["created"] <= _JOB_TTL_SEC:
            if len(_COMPILE_JOBS) < _JOB_MAX:
                break
            if job["status"] == "running":
                continue
        if "changed" in job and job["status"] == "running":
            _cancel(job, "编排已过期")
        del _COMPILE_JOBS[key]
    if len(_COMPILE_JOBS) >= _JOB_MAX:
        raise ApiError(429, "正在处理的编排过多，请稍后再试")


def _fail_running_steps(job):
    """异常收尾时把仍在 running 的步骤标失败——界面不许永远转圈。"""
    for item in job.get("steps") or []:
        if item.get("status") == "running":
            item["status"] = "failed"


def _mask_schedule(schedule) -> dict:
    """脱敏调度配置：webhook token 经 DPAPI 加密落库，视图层只返回 has_token。"""
    out = dict(schedule or {})
    if out.get("kind") == "webhook":
        tok = str(out.pop("token", "") or "").strip()
        out["has_token"] = bool(tok)
    else:
        out.pop("token", None)
    return out


def _mask_deliver(deliver) -> dict:
    """输出形状：header 值只回 ***，前端据此显示「已配置」。"""
    out = dict(deliver or {})
    headers = out.get("headers")
    if isinstance(headers, dict):
        out["headers"] = {k: (_MASK if str(v or "").strip() else "")
                          for k, v in headers.items()}
    return out


def _merge_deliver(old, incoming) -> dict:
    """合并投递配置：headers 值留空或为 *** 时保持原值，null 表示删除该项。"""
    base = dict(old or {})
    if not isinstance(incoming, dict):
        return base
    for key in _DELIVER_FIELDS:
        if key in incoming and incoming[key] is not None:
            value = str(incoming[key])[:2000]
            if key == "notify" and value not in _NOTIFY_MODES:
                value = "failure"          # 非法值回落默认：失败才提醒
            base[key] = value
    if "ai_diagnose" in incoming and incoming["ai_diagnose"] is not None:
        base["ai_diagnose"] = bool(incoming["ai_diagnose"])
    if "timeout_sec" in incoming and incoming["timeout_sec"] is not None:
        base["timeout_sec"] = _clamp_int(incoming.get("timeout_sec"), 0, 3600, 0)
    if "headers" in incoming:
        old_headers = base.get("headers")
        old_headers = old_headers if isinstance(old_headers, dict) else {}
        merged = {}
        for name, value in (incoming.get("headers") or {}).items():
            key = str(name or "").strip()[:120]
            if not key or value is None:
                continue                       # 空名忽略、显式 null 删除
            text = str(value)
            if text in ("", _MASK):
                if key in old_headers:         # 留空不改，避免用户重填 token
                    merged[key] = old_headers[key]
                continue
            merged[key] = text[:2000]
        base["headers"] = merged
    return base


EVENT_TRIGGERS = (
    "monitor.down",
    "monitor.up",
    "monitor.expiry",
    "inbox.created",
    "git.commit",
    "github.watch",
    "github.star",
    "ssh.inspect.alert",
)


def _valid_schedule(raw, old_schedule: dict | None = None) -> dict:
    from .. import auto_cron
    src = raw if isinstance(raw, dict) else {}
    kind = str(src.get("kind") or "daily").strip()
    if kind not in ("daily", "weekdays", "weekly", "interval", "cron", "webhook", "chain", "event"):
        raise ApiError(400, "请选择每天、周一至周五、每周、间隔、Cron、Webhook、链式或事件触发")
    if kind == "cron":
        expr = str(src.get("expr") or "").strip()
        try:
            norm = auto_cron.validate_cron(expr)
        except ValueError as exc:
            raise ApiError(400, str(exc) or "无效的 5 字段 Cron 表达式") from None
        return {"kind": "cron", "expr": norm}
    if kind == "webhook":
        old_tok = ""
        if isinstance(old_schedule, dict) and old_schedule.get("kind") == "webhook":
            old_tok = str(old_schedule.get("token") or "").strip()
        return {"kind": "webhook", "token": old_tok}
    if kind == "event":
        ev = str(src.get("event") or "").strip().lower()
        if ev not in EVENT_TRIGGERS:
            raise ApiError(400, f"事件类型不支持（可选：{' / '.join(EVENT_TRIGGERS)}）")
        match_kw = str(src.get("match") or "").strip()[:120]
        cooldown = _clamp_int(src.get("cooldown_sec"), 0, 86400, 60)
        return {"kind": "event", "event": ev, "match": match_kw, "cooldown_sec": cooldown}
    if kind == "chain":
        ref = _clamp_int(src.get("task_id"), 1, 10 ** 9, 0)
        if not ref:
            raise ApiError(400, "链式调度需要指定上游任务")
        return {"kind": "chain", "task_id": ref}
    if kind == "interval":
        try:
            hours = int(float(src.get("hours", 24)))
        except (TypeError, ValueError):
            raise ApiError(400, "间隔执行需要指定小时数") from None
        if not 1 <= hours <= 72:
            raise ApiError(400, "执行间隔请在 1~72 小时之间")
        return {"kind": "interval", "hours": hours}
    time_text = str(src.get("time") or "").strip() or "09:00"
    if not _HHMM.match(time_text):
        raise ApiError(400, "执行时间格式应为 HH:MM（如 09:30）")
    out = {"kind": kind, "time": time_text}
    if kind == "weekly":
        try:
            day = int(src.get("day", 0))
        except (TypeError, ValueError):
            raise ApiError(400, "每周执行需要指定星期几") from None
        if not 0 <= day <= 6:
            raise ApiError(400, "星期取值范围是 0（周一）到 6（周日）")
        out["day"] = day
    return out


def _task_health_stats(storage, task_id: int) -> dict:
    """任务健康度：最近 20 次运行的成功率 / 平均耗时 / 自愈次数 / 最近 10 次迷你状态条。"""
    runs = storage.list_auto_runs(task_id, 20)
    if not runs:
        return {"runs": 0, "ok_rate": None, "avg_ms": None, "repairs": 0, "recent": []}
    ok = sum(1 for r in runs if r["status"] == "ok")
    durs = [r["finished_at"] - r["started_at"] for r in runs
            if r.get("finished_at") and r["finished_at"] > r["started_at"]]
    recent = [
        {
            "id": r["id"],
            "status": r["status"],
            "ms": (r["finished_at"] - r["started_at"]) if (r.get("finished_at") and r["finished_at"] > r["started_at"]) else 0,
            "started_at": r.get("started_at") or 0,
        }
        for r in reversed(runs[:10])
    ]
    return {"runs": len(runs),
            "ok_rate": round(ok * 100 / len(runs)),
            "avg_ms": round(sum(durs) / len(durs)) if durs else None,
            "repairs": storage.count_auto_repairs(task_id, 20),
            "recent": recent}


def _present_task(task: dict) -> dict:
    out = dict(task)
    out["deliver"] = _mask_deliver(out.get("deliver"))
    out["schedule"] = _mask_schedule(out.get("schedule"))
    return out


class AutoApiMixin:

    # ---------- 任务 ----------

    def auto_tasks(self, match, query, body):
        tasks = [dict(_present_task(t),
                      stats=_task_health_stats(self.storage, t["id"]))
                 for t in self.storage.list_auto_tasks()]
        return 200, {"tasks": tasks}

    def auto_task_get(self, match, query, body):
        task = self.storage.get_auto_task(int(match.group(1)))
        if not task:
            raise ApiError(404, "任务不存在")
        return 200, {"task": _present_task(task)}

    def auto_task_save(self, match, query, body):
        """新建或更新任务。带 id 走更新，否则新建。

        `graph` 是任务本体，经 auto_graph.normalize 清洗校验（类型、参数区间、
        连线指向、成环）后才落库——执行器拿到的永远是可直接跑的图。
        允许先建空任务、再在画布上搭流程，所以 graph 可以为空。
        """
        from .. import auto_engine, auto_graph

        name = str(body.get("name") or "").strip()
        if not name:
            raise ApiError(400, "任务名称不能为空")
        goal = str(body.get("goal") or "").strip()
        if len(goal) > GOAL_MAX:
            raise ApiError(400, f"需求描述请控制在 {GOAL_MAX} 字以内")
        raw_id = body.get("id")
        old_task = None
        if raw_id:
            task_id = _clamp_int(raw_id, 1, 10 ** 9, 0)
            old_task = self.storage.get_auto_task(task_id)
            if not old_task:
                raise ApiError(404, "任务不存在")
        schedule = _valid_schedule(body.get("schedule"),
                                   old_schedule=old_task["schedule"] if old_task else None)
        if schedule.get("kind") == "chain":
            ref = int(schedule["task_id"])
            own_id = _clamp_int(body.get("id"), 1, 10 ** 9, 0)
            if own_id and ref == own_id:
                raise ApiError(400, "不能把链式调度的上游任务设成自己")
            seen = {own_id} if own_id else set()
            while ref:
                if ref in seen:
                    raise ApiError(400, "链式调度形成循环，请更换上游任务")
                seen.add(ref)
                parent = self.storage.get_auto_task(ref)
                if not parent:
                    raise ApiError(400, "链式调度的上游任务不存在")
                upstream = parent.get("schedule") or {}
                if upstream.get("kind") != "chain":
                    break
                ref = upstream.get("task_id")

        graph_given = "graph" in body
        graph = {}
        if graph_given and body.get("graph"):
            try:
                graph = auto_graph.normalize(body.get("graph"),
                                             auto_engine.graph_limits(self.storage))
            except auto_graph.GraphInvalid as exc:
                raise ApiError(400, f"流程不合法：{exc}") from None

        if old_task is not None:
            task_id = old_task["id"]
            fields = {"name": name, "goal": goal, "schedule": schedule,
                      "deliver": _merge_deliver(old_task["deliver"], body.get("deliver")),
                      "enabled": bool(body.get("enabled", old_task["enabled"]))}
            # 不传 graph 就保持原流程——只改名字/调度不该把画布清空
            if graph_given:
                fields["graph"] = graph
            self.storage.update_auto_task(task_id, **fields)
        else:
            deliver = _merge_deliver({}, body.get("deliver"))
            task_id = self.storage.add_auto_task(
                name, goal, sources=[], schedule=schedule, deliver=deliver,
                enabled=bool(body.get("enabled", True)), graph=graph)
            if body.get("chat_session_id"):
                self.storage.auto_chat_touch(_clamp_int(body["chat_session_id"], 1, 10 ** 9, 0), task_id)
        task = self.storage.get_auto_task(task_id)
        return 200, {"ok": True, "task": _present_task(task)}

    def auto_compile(self, match, query, body):
        """把需求编译成节点图：**启动后台 job，立即返回 job_id**。

        带 base_graph 时是**增量改图**：goal 是调整要求，模型在现有图基础上
        输出修改后的完整图。前端拿 job_id 轮询 /api/auto/compile/status 看
        分步进度；完成后的图**不落库**——先回给前端画在画布上，用户确认或
        改完再走 save。这样「AI 编排的结果」始终经过人眼，不会被直接执行。
        """
        from .. import auto_engine

        goal = str(body.get("goal") or "").strip()
        if not goal:
            raise ApiError(400, "请先描述你想要的任务")
        if len(goal) > GOAL_MAX:
            raise ApiError(400, f"需求描述请控制在 {GOAL_MAX} 字以内")
        name = str(body.get("name") or "")[:120]
        base_graph = body.get("base_graph")
        if not (isinstance(base_graph, dict) and base_graph.get("nodes")):
            base_graph = None

        job_id = uuid.uuid4().hex
        job = {"status": "running", "steps": [], "created": time.time(),
               "graph": {}, "notes": "", "error": ""}
        with _COMPILE_LOCK:
            _prune_compile_jobs()
            _COMPILE_JOBS[job_id] = job

        storage = self.storage

        def _work():
            def on_step(title, status):
                with _COMPILE_LOCK:
                    for item in reversed(job["steps"]):
                        if item["title"] == title:
                            item["status"] = status
                            break
                    else:
                        job["steps"].append({"title": title, "status": status})
            try:
                result = auto_engine.compile_graph(
                    storage, goal, name=name, on_step=on_step,
                    base_graph=base_graph)
            except Exception as exc:  # noqa: BLE001 - job 线程兜底，状态不许卡 running
                log.exception("自动化编译 job 异常")
                with _COMPILE_LOCK:
                    _fail_running_steps(job)
                    job.update(status="error", error=f"编译失败：{exc}")
                return
            with _COMPILE_LOCK:
                if result.get("error"):
                    _fail_running_steps(job)
                    job.update(status="error", error=result["error"])
                else:
                    job.update(status="done",
                               graph=result.get("graph") or {},
                               notes=str(result.get("notes") or ""))

        threading.Thread(target=_work, name=f"auto-compile-{job_id[:6]}",
                         daemon=True).start()
        return 200, {"job_id": job_id}

    def auto_flow_chat(self, match, query, body):
        """对话式编排一轮：检查 → 澄清/提问 → 出图（试跑校验）→ 总结。

        会话由前端持有（messages 随请求带上，不含 system）；base_graph 是
        当前画布的图。出图不落库——回给前端画在画布上（自动保存接管落库）。
        job 机制与编译共用（同字典、同状态接口），status 里多带 reply。
        """
        from .. import auto_engine

        mode = body.get("mode", "auto")
        if mode not in ("auto", "discuss", "generate"):
            raise ApiError(400, "无效的编排模式")
        files = _file_context(body.get("files", []))
        history = body.get("messages")
        if not isinstance(history, list) or not history:
            raise ApiError(400, "缺少对话内容")
        cleaned = []
        for item in history:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "")
            content = str(item.get("content") or "").strip()[:4000]
            if role in ("user", "assistant") and content:
                cleaned.append({"role": role, "content": content})
        if not any(m["role"] == "user" for m in cleaned):
            raise ApiError(400, "请先说一句你想要什么")
        name = str(body.get("name") or "")[:120]
        base_graph = body.get("base_graph")
        if not (isinstance(base_graph, dict) and base_graph.get("nodes")):
            base_graph = None

        # 会话落库（用户点名要的：以前只在前端内存里，切页/重启就丢）。
        # 本条 user 消息先进库；助手回复在 job 收尾时落——历史里的旧消息早已
        # 落过，别把整段 history 重存一遍。
        task_id = _clamp_int(body.get("task_id"), 1, 10 ** 9, 0) or None
        session_id = _clamp_int(body.get("session_id"), 1, 10 ** 9, 0)
        if session_id:
            sess = self.storage.auto_chat_session(session_id)
            if not sess or sess["task_id"] not in (None, task_id):
                raise ApiError(400, "编排会话与当前任务不匹配")
        else:
            sess = self.storage.auto_chat_latest(task_id) if task_id else None
            session_id = (sess["id"] if sess
                          else self.storage.auto_chat_create(task_id))
        self.storage.auto_chat_touch(session_id, task_id)
        self.storage.auto_chat_add(session_id, "user", cleaned[-1]["content"])

        job_id = uuid.uuid4().hex
        job = {"status": "running", "steps": [], "created": time.time(),
               "graph": {}, "notes": "", "error": "", "reply": "",
               "changed": threading.Condition(_COMPILE_LOCK), "revision": 0,
               "paused": False, "pause_until": 0,
               "draft": "", "reasoning_chars": 0, "argument_chars": 0,
               "state": "", "turn": 0, "tool": ""}
        with _COMPILE_LOCK:
            _prune_compile_jobs()
            _COMPILE_JOBS[job_id] = job

        storage = self.storage

        def _work():
            def checkpoint():
                with _COMPILE_LOCK:
                    return _can_advance(job)

            def on_progress(**kw):
                state = str(kw.get("state") or "")
                with _COMPILE_LOCK:
                    if not _can_advance(job):
                        return
                    if state == "thinking":       # 新一轮开始，上一轮草稿作废
                        job["draft"] = ""
                        job["argument_chars"] = 0
                        job["reasoning_chars"] = 0
                    elif state == "nudge":        # 催办重跑，同理
                        job["draft"] = ""
                    if kw.get("text") is not None:
                        job["draft"] = kw["text"]
                    if kw.get("argument_chars") is not None:
                        job["argument_chars"] = kw["argument_chars"]
                    if kw.get("reasoning_chars") is not None:
                        job["reasoning_chars"] = kw["reasoning_chars"]
                    if kw.get("tool") is not None:
                        job["tool"] = str(kw["tool"])
                    elif state in ("thinking", "drafting", "building", "checking"):
                        job["tool"] = ""
                    job["state"] = state
                    job["turn"] = int(kw.get("turn") or job.get("turn") or 0)
                    _publish(job)
            try:
                result = auto_engine.flow_chat_turn(
                    storage, cleaned, name=name, base_graph=base_graph,
                    on_progress=on_progress, chat_key=f"auto:{session_id}", mode=mode,
                    files=files, checkpoint=checkpoint)
            except Exception as exc:  # noqa: BLE001 - job 线程兜底
                log.exception("对话编排 job 异常")
                with _COMPILE_LOCK:
                    if not _can_advance(job):
                        return
                    _fail_running_steps(job)
                    job.update(status="error", error=f"对话编排失败：{exc}")
                    _publish(job)
                return
            with _COMPILE_LOCK:
                if not _can_advance(job):
                    return
                job["draft"] = ""
                err = str(result.get("error") or "")
                reply = str(result.get("reply") or "")
                graph = result.get("graph") or {}
                try:
                    self.storage.auto_chat_add(
                        session_id, "assistant", err or reply or "已处理。",
                        applied=bool(graph.get("nodes")), is_err=bool(err))
                except Exception:  # noqa: BLE001 - 会话落库失败不影响本次回复
                    log.exception("编排会话回复落库失败")
                if err:
                    job.update(status="error", error=err, reply=reply)
                else:
                    job.update(status="done", graph=graph, reply=reply,
                               notes=reply)
                _publish(job)

        threading.Thread(target=_work, name=f"auto-flowchat-{job_id[:6]}",
                         daemon=True).start()
        return 200, {"job_id": job_id, "session_id": session_id}

    def auto_flow_control(self, match, query, body):
        """暂停消费增量、继续原请求或停止本轮，不影响已保存的任务。"""
        action = body.get("action")
        if action not in ("pause", "resume", "stop"):
            raise ApiError(400, "无效的编排操作")
        with _COMPILE_LOCK:
            job = _COMPILE_JOBS.get(str(body.get("job_id") or ""))
            if not job or "changed" not in job:
                raise ApiError(404, "找不到本轮编排")
            _expire_pause(job)
            if job["status"] == "running":
                if action == "stop":
                    _cancel(job)
                elif job["paused"] != (action == "pause"):
                    job["paused"] = action == "pause"
                    job["pause_until"] = time.monotonic() + _PAUSE_SECONDS
                    _publish(job)
            return 200, {"status": job["status"], "paused": job["paused"],
                         "revision": job["revision"]}

    def auto_chat_get(self, match, query, body):
        """GET /api/auto/chat?task_id=N：取该任务最近的编排会话与消息。

        任务还没保存成任务（task_id 空）时回落到「无主」的那份——第一句话常常
        发生在那之前。没有会话返回 session=None，前端等首次发言时再建。
        带 session_id 时载入指定历史会话（「历史会话」列表切换回看），归属
        不符直接拒绝——别把 A 任务的对话装进 B 任务的面板。
        """
        raw = str((query.get("task_id") or [""])[0] or "").strip()
        task_id = _clamp_int(raw, 1, 10 ** 9, 0) if raw else None
        sid_raw = str((query.get("session_id") or [""])[0] or "").strip()
        if sid_raw:
            sid = _clamp_int(sid_raw, 1, 10 ** 9, 0)
            sess = self.storage.auto_chat_session(sid) if sid else None
            if not sess:
                raise ApiError(404, "会话不存在（可能已随任务删除）")
            if task_id and sess["task_id"] != task_id:
                raise ApiError(403, "该会话不属于这个任务")
            return 200, {"session": sess,
                         "messages": self.storage.auto_chat_msgs(sess["id"])}
        sess = self.storage.auto_chat_latest(task_id)
        if not sess:
            return 200, {"session": None, "messages": []}
        return 200, {"session": sess,
                     "messages": self.storage.auto_chat_msgs(sess["id"])}

    def auto_chats(self, match, query, body):
        """GET /api/auto/chats?task_id=N：历史会话列表（条数 + 首句摘要，最新
        在前）。「新对话」开新段后旧段靠它回看；空会话也列出（标注 0 条）。"""
        raw = str((query.get("task_id") or [""])[0] or "").strip()
        task_id = _clamp_int(raw, 1, 10 ** 9, 0) if raw else None
        return 200, {"ok": True,
                     "sessions": self.storage.auto_chat_list(task_id or None)}

    def auto_chat_new(self, match, query, body):
        """POST /api/auto/chat/new {task_id?}：开一段新会话（旧对话留在历史里）。"""
        body = body or {}
        raw = body.get("task_id")
        task_id = _clamp_int(raw, 1, 10 ** 9, 0) if raw else None
        return 200, {"session_id": self.storage.auto_chat_create(task_id)}

    def auto_compile_status(self, match, query, body):
        """编译/对话编排进度快照：分步状态 + 已用时；完成/失败时带图或错误。

        对话编排还带 draft（本轮模型正在说的正文）与 state/turn——一次 MiMo 深思
        实测要 117~164 秒，只回「running」的话界面像卡死，前端靠 draft 做流式打字。
        """
        job_id = str((query.get("job_id") or [""])[0] or "")
        with _COMPILE_LOCK:
            job = _COMPILE_JOBS.get(job_id)
            if not job:
                raise ApiError(404, "编译任务不存在或已过期，请重新生成")
            _expire_pause(job)
            if "changed" in job and "since" in query:
                since = _clamp_int(query["since"][0], -1, 10**9, -1)
                job["changed"].wait_for(
                    lambda: job["revision"] != since or job["status"] != "running",
                    timeout=1.5)
            return 200, {
                "status": job["status"],
                "revision": job.get("revision", 0),
                "paused": job.get("paused", False),
                "argument_chars": job.get("argument_chars", 0),
                "steps": [dict(s) for s in job["steps"]],
                "graph": job["graph"],
                "notes": job["notes"],
                "reply": job.get("reply", ""),
                "draft": job.get("draft", ""),
                "reasoning_chars": job.get("reasoning_chars", 0),
                "state": job.get("state", ""),
                "turn": job.get("turn", 0),
                "tool": job.get("tool", ""),
                "error": job["error"],
                "elapsed_ms": int((time.time() - job["created"]) * 1000),
            }

    def auto_node_types(self, match, query, body):
        """节点类型清单：前端据此泛型渲染参数表单，不在前端写死字段。"""
        from .. import auto_graph
        return 200, {"types": auto_graph.node_types()}

    def auto_node_generate(self, match, query, body):
        """节点弹窗「AI 帮你写」：一句话 → 该节点的参数（同步，按钮 loading）。

        upstream 传画布上该节点的上级卡片（type/title/params），让模型知道
        数据从哪来；返回的参数已过 clean_params 归一。
        """
        from .. import auto_engine

        hint = str(body.get("hint") or "").strip()
        if not hint:
            raise ApiError(400, "请先用一句话描述这个节点要做什么")
        if len(hint) > 600:
            raise ApiError(400, "描述请控制在 600 字以内")
        upstream = body.get("upstream")
        result = auto_engine.generate_node_params(
            self.storage, str(body.get("type") or ""), hint,
            body.get("params") if isinstance(body.get("params"), dict) else {},
            upstream=upstream if isinstance(upstream, list) else [],
            goal=str(body.get("goal") or "")[:600])
        if result.get("error"):
            raise ApiError(400, result["error"])
        return 200, {"params": result.get("params") or {}}

    def auto_check(self, match, query, body):
        from .. import auto_engine, auto_graph
        try:
            graph = auto_graph.normalize(body.get("graph"), auto_engine.graph_limits(self.storage))
        except auto_graph.GraphInvalid as exc:
            raise ApiError(400, f"流程不合法：{exc}") from None
        return 200, auto_engine.check_graph(self.storage, graph)

    def auto_run_node(self, match, query, body):
        """单步执行：按当前画布的图只跑到 target_id（含其上游），**不落库**。

        调试用——改完参数先试跑这一格，通了再往下接卡片。
        """
        from .. import auto_engine, auto_graph

        target = str(body.get("target_id") or "").strip()
        if not target:
            raise ApiError(400, "缺少节点 id")
        if not body.get("graph"):
            raise ApiError(400, "缺少流程图")
        try:
            graph = auto_graph.normalize(body.get("graph"), auto_graph.NO_LIMIT)
        except auto_graph.GraphInvalid as exc:
            raise ApiError(400, f"流程不合法：{exc}") from None
        outcome = auto_engine.execute_graph(self.storage, graph, stop_at=target)
        return 200, {"status": outcome["status"], "error": outcome["error"],
                     "output": outcome["output"], "steps": outcome["steps"]}

    def auto_task_apply_repair(self, match, query, body):
        """把一次执行里 AI 自愈修正过的参数固化进任务图。

        自愈改的参数只活在那次运行里（改图必须经过人眼）——用户在收尾条上
        点「固化」才回写。只更新带 fixed_params 标记的节点，其余原样。
        """
        from .. import auto_engine, auto_graph

        run_id = _clamp_int(body.get("run_id"), 1, 10 ** 9, 0)
        if not run_id:
            raise ApiError(400, "缺少执行记录 id")
        run = self.storage.get_auto_run(run_id)
        if not run:
            raise ApiError(404, "执行记录不存在")
        task = self.storage.get_auto_task(run["task_id"])
        if not task:
            raise ApiError(404, "任务不存在")
        fixes = {s["node_id"]: s["fixed_params"]
                 for s in (run.get("steps") or [])
                 if s.get("fixed_params") and s.get("node_id")}
        if not fixes:
            raise ApiError(400, "这次执行没有可固化的自愈参数")
        graph = task.get("graph") or {}
        applied = 0
        for node in graph.get("nodes") or []:
            fixed = fixes.get(node.get("id"))
            if not fixed:
                continue
            try:
                node["params"] = auto_graph.clean_params(node.get("type"), fixed)
                applied += 1
            except auto_graph.GraphInvalid:
                continue
        if not applied:
            raise ApiError(400, "自愈修正的节点已不在当前流程里，无法固化")
        try:
            auto_graph.normalize(graph, auto_engine.graph_limits(self.storage))
        except auto_graph.GraphInvalid as exc:
            raise ApiError(400, f"固化后的流程不合法：{exc}") from None
        self.storage.update_auto_task(task["id"], graph=graph)
        updated = self.storage.get_auto_task(task["id"])
        log.info("自愈参数已固化 task=%s run=%s（%d 处）",
                 task["id"], run_id, applied)
        return 200, {"ok": True, "applied": applied, "task": _present_task(updated)}

    def auto_task_delete(self, match, query, body):
        task_id = _clamp_int(body.get("id"), 1, 10 ** 9, 0)
        if not task_id:
            raise ApiError(400, "缺少任务 id")
        self.storage.delete_auto_task(task_id)
        return 200, {"ok": True}

    def auto_task_toggle(self, match, query, body):
        task_id = _clamp_int(body.get("id"), 1, 10 ** 9, 0)
        if not task_id:
            raise ApiError(400, "缺少任务 id")
        enabled = bool(body.get("enabled"))
        if not self.storage.update_auto_task(task_id, enabled=enabled):
            raise ApiError(404, "任务不存在")
        return 200, {"ok": True, "enabled": enabled}

    def auto_task_run(self, match, query, body):
        """立即运行一次（界面按钮）。

        先落 run 行再把 run_id 还给前端，界面立刻就能轮询 /api/auto/runs/<id>
        看 AI 每一步在做什么；执行本身交给调度线程池，不阻塞 HTTP。
        **任务停用了也照样手动跑**：enabled 只管定时与链式自动触发，用户点
        「立即运行」是这一次的执行意图，不该被调度开关挡掉（见
        Scheduler.MANUAL_TRIGGERS——那边同时负责把没跑起来的 run 行收尾，
        否则前端会永远轮询 running、再点就是 409）。
        带 resume_run_id 时=**失败续跑**：复用那次执行已算出的节点产出，
        只把没跑成的部分接着跑（缓存来自 auto_runs.node_outputs）。
        """
        task_id = _clamp_int(body.get("id"), 1, 10 ** 9, 0)
        if not task_id:
            raise ApiError(400, "缺少任务 id")
        if not self.storage.get_auto_task(task_id):
            raise ApiError(404, "任务不存在")
        if any(r["status"] == "running"
               for r in self.storage.list_auto_runs(task_id, 5)):
            raise ApiError(409, "该任务正在执行中，请稍候")
        resume_run_id = _clamp_int(body.get("resume_run_id"), 1, 10 ** 9, 0)
        if resume_run_id:
            prev = self.storage.get_auto_run(resume_run_id)
            if not prev or prev["task_id"] != task_id:
                raise ApiError(404, "要续跑的执行记录不存在")
        trigger = "resume" if resume_run_id else "manual"
        run_id = self.storage.start_auto_run(task_id, trigger)
        self.scheduler.submit_auto_run(task_id, run_id, trigger,
                                       resume_run_id=resume_run_id or None)
        return 200, {"ok": True, "run_id": run_id}

    # ---------- 执行记录 ----------

    def auto_runs(self, match, query, body):
        raw = (query.get("task_id") or [""])[0]
        limit = _clamp_int((query.get("limit") or [50])[0], 1, 200, 50)
        task_id = _clamp_int(raw, 1, 10 ** 9, 0) if raw else None
        return 200, {"runs": self.storage.list_auto_runs(task_id, limit)}

    def auto_run_get(self, match, query, body):
        run = self.storage.get_auto_run(int(match.group(1)))
        if not run:
            raise ApiError(404, "执行记录不存在")
        return 200, {"run": run}

    def auto_run_diagnose(self, match, query, body):
        """对一次失败的自动化执行做 AI 根因诊断，返回结论与修复建议。"""
        from .. import scheduler_auto
        run_id = int(match.group(1))
        run = self.storage.get_auto_run(run_id)
        if not run:
            raise ApiError(404, "执行记录不存在")
        task = self.storage.get_auto_task(run["task_id"])
        if not task:
            raise ApiError(404, "所属自动化任务不存在")
        res = scheduler_auto.diagnose_auto_failure(self.storage, task, run)
        if not res.get("ok") or not res.get("diagnosis"):
            raise ApiError(400, res.get("error") or "AI 诊断不可用，请先在「设置 → AI」配置模型 Key")
        return 200, {"ok": True, "run_id": run_id, "diagnosis": res["diagnosis"]}

    def auto_run_stop(self, match, query, body):
        """POST /api/auto/runs/<id>/stop：中止正在运行中的自动化任务。"""
        run_id = int(match.group(1))
        run = self.storage.get_auto_run(run_id)
        if not run:
            raise ApiError(404, "执行记录不存在")
        if run["status"] != "running":
            return 200, {"ok": True, "status": run["status"], "signaled": False}
        signaled = bool(self.scheduler.stop_auto_run(run_id))
        if not signaled:
            # 进程重启遗留的僵尸 running 记录：直接收尾为 cancelled
            self.storage.finish_auto_run(
                run_id, "cancelled", steps=run.get("steps") or [],
                error="任务已被手动停止",
            )
            self.storage.mark_auto_task_run(run["task_id"], "cancelled")
        return 200, {"ok": True, "run_id": run_id, "signaled": signaled}

    def auto_cron_preview(self, match, query, body):
        """POST /api/auto/cron/preview：校验 5 字段 Cron 并返回中文解读与未来 5 次触发时刻。"""
        from .. import auto_cron
        expr = str((body or {}).get("expr") or "").strip()
        try:
            norm = auto_cron.validate_cron(expr)
        except ValueError as exc:
            return 200, {"ok": False, "expr": expr, "error": str(exc), "desc": "", "next_runs": []}
        runs = auto_cron.next_runs(norm, count=5)
        return 200, {
            "ok": True,
            "expr": norm,
            "error": "",
            "desc": auto_cron.describe_cron_zh(norm),
            "next_runs": runs,
        }

    def auto_task_clone(self, match, query, body):
        """POST /api/auto/tasks/<id>/clone：克隆任务（默认停用并脱敏敏感 header / webhook token）。"""
        src = self.storage.get_auto_task(int(match.group(1)))
        if not src:
            raise ApiError(404, "任务不存在")
        deliver = copy.deepcopy(src.get("deliver") or {})
        deliver.pop("headers", None)
        schedule = copy.deepcopy(src.get("schedule") or {"kind": "daily", "time": "09:00"})
        if schedule.get("kind") == "webhook":
            schedule = {"kind": "webhook", "token": ""}
        graph = copy.deepcopy(src.get("graph") or {})
        new_name = f"{src['name']} (副本)"[:120]
        new_id = self.storage.add_auto_task(
            new_name, src.get("goal") or "", sources=[], schedule=schedule,
            deliver=deliver, enabled=False, graph=graph,
        )
        cloned = self.storage.get_auto_task(new_id)
        return 200, {"ok": True, "task": _present_task(cloned)}

    def auto_task_webhook_token(self, match, query, body):
        """POST /api/auto/tasks/<id>/webhook-token：生成或重置本机 Webhook 令牌（DPAPI 加密落库，仅本次返回完整 URL）。"""
        task_id = int(match.group(1))
        task = self.storage.get_auto_task(task_id)
        if not task:
            raise ApiError(404, "任务不存在")
        raw_tok = py_secrets.token_urlsafe(24)
        enc_tok = vigil_secrets.protect(raw_tok)
        schedule = {"kind": "webhook", "token": enc_tok}
        self.storage.update_auto_task(task_id, schedule=schedule)
        port = int(getattr(self, "self_port", 0) or 0)
        url = (f"http://127.0.0.1:{port}/api/auto/webhook/{raw_tok}"
               if port else f"/api/auto/webhook/{raw_tok}")
        updated = self.storage.get_auto_task(task_id)
        return 200, {"ok": True, "url": url, "has_token": True, "task": _present_task(updated)}

    def auto_webhook_trigger(self, match, query, body):
        """POST /api/auto/webhook/<token>：外部/本机脚本通过随机令牌触发对应 Webhook 自动化任务。"""
        raw_tok = str(match.group(1) or "").strip()
        if len(raw_tok) < 12:
            raise ApiError(404, "无效的 Webhook 令牌")
        matched = None
        for task in self.storage.list_auto_tasks():
            sched = task.get("schedule") or {}
            if sched.get("kind") != "webhook":
                continue
            stored = str(sched.get("token") or "").strip()
            if not stored:
                continue
            try:
                plain = vigil_secrets.unprotect(stored)
            except Exception as exc:  # noqa: BLE001
                log.warning("解密 Webhook 令牌失败 task=%s：%s", task.get("id"), exc)
                continue
            if plain and hmac.compare_digest(plain, raw_tok):
                matched = task
                break
        if not matched:
            raise ApiError(404, "无效的 Webhook 令牌")
        if not matched.get("enabled"):
            raise ApiError(403, "该自动化任务已停用")
        tid = int(matched["id"])
        if any(r["status"] == "running" for r in self.storage.list_auto_runs(tid, 5)):
            raise ApiError(409, "该任务正在执行中，请稍候")
        payload = body if isinstance(body, dict) else {"body": body}
        run_id = self.storage.start_auto_run(tid, "webhook")
        self.scheduler.submit_auto_run(tid, run_id, "webhook", event_payload=payload)
        log.info("Webhook 触发自动化任务 task=%s run=%s", tid, run_id)
        return 200, {"ok": True, "task_id": tid, "run_id": run_id}

    # ---------- 数据源预览 ----------

    def auto_sources(self, match, query, body):
        """可查数据源概览：SQLite 表 + SSH 主机列表 + 已解锁密码库标题（仅名称，不含密码）。"""
        from .. import auto_sql, passwords as pw_mod
        try:
            tables = auto_sql.list_tables(self.storage.path)
        except Exception as exc:  # noqa: BLE001 - 预览失败不该挡住任务管理页
            log.warning("数据源预览失败：%s", exc)
            tables = []
        ssh_hosts = []
        try:
            for h in self.storage.list_ssh_hosts():
                ssh_hosts.append({
                    "id": h["id"],
                    "name": h["name"],
                    "host": h["host"],
                    "port": h.get("port") or 22,
                    "username": h["username"],
                    "env_tag": h.get("env_tag") or "",
                })
        except Exception as exc:  # noqa: BLE001
            log.warning("读取 SSH 主机列表失败：%s", exc)
        vault_items = []
        vault_unlocked = False
        try:
            res = pw_mod.list_entries(self.storage)
            vault_unlocked = True
            for it in (res.get("items") or []):
                vault_items.append({"id": it["id"], "title": it.get("title") or ""})
        except pw_mod.PasswordError:
            vault_unlocked = False
        except Exception as exc:  # noqa: BLE001
            log.debug("读取密码库标题跳过：%s", exc)
        return 200, {
            "sources": [{
                "type": "sqlite",
                "label": "本应用数据库（只读）",
                "path": self.storage.path,
                "tables": tables,
            }],
            "ssh_hosts": ssh_hosts,
            "vault_items": vault_items,
            "vault_unlocked": vault_unlocked,
        }
