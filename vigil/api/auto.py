"""自动化任务：把需求编译成节点图、任务管理、执行留痕。

方法定义在 Mixin 上，由 vigil.api.Api 继承，对外仍是 Api 实例方法。

任务的**本体是节点图**（`auto_tasks.graph`）：用户在画布上改节点参数，
执行时严格按图跑。`goal` 只是最初那句自然语言需求，用来重新编排。

安全约定：deliver.headers 里通常放鉴权 token，接口输出一律掩码成 ***；
保存时值为 *** 或空串表示「保持原值」，null 表示删除该 header。
（与 settings 域 SECRET_FIELDS 同一套「掩码 + 留空不改」语义，用户不用重填。）
"""
from __future__ import annotations

import re

from .common import (
    ApiError,
    _clamp_int,
)

_MASK = "***"
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_DELIVER_FIELDS = ("type", "url", "method", "body_template")
GOAL_MAX = 2000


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
            base[key] = str(incoming[key])[:2000]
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


def _valid_schedule(raw) -> dict:
    src = raw if isinstance(raw, dict) else {}
    kind = str(src.get("kind") or "daily").strip()
    if kind not in ("daily", "weekly"):
        raise ApiError(400, "调度类型只支持 daily / weekly")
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


class AutoApiMixin:

    # ---------- 任务 ----------

    def auto_tasks(self, match, query, body):
        tasks = [dict(t, deliver=_mask_deliver(t["deliver"]))
                 for t in self.storage.list_auto_tasks()]
        return 200, {"tasks": tasks}

    def auto_task_get(self, match, query, body):
        task = self.storage.get_auto_task(int(match.group(1)))
        if not task:
            raise ApiError(404, "任务不存在")
        task["deliver"] = _mask_deliver(task["deliver"])
        return 200, {"task": task}

    def auto_task_save(self, match, query, body):
        """新建或更新任务。带 id 走更新，否则新建。

        `graph` 是任务本体，经 auto_graph.normalize 清洗校验（类型、参数区间、
        连线指向、成环）后才落库——执行器拿到的永远是可直接跑的图。
        允许先建空任务、再在画布上搭流程，所以 graph 可以为空。
        """
        from .. import auto_graph

        name = str(body.get("name") or "").strip()
        if not name:
            raise ApiError(400, "任务名称不能为空")
        goal = str(body.get("goal") or "").strip()
        if len(goal) > GOAL_MAX:
            raise ApiError(400, f"需求描述请控制在 {GOAL_MAX} 字以内")
        schedule = _valid_schedule(body.get("schedule"))

        graph_given = "graph" in body
        graph = {}
        if graph_given and body.get("graph"):
            try:
                graph = auto_graph.normalize(body.get("graph"))
            except auto_graph.GraphInvalid as exc:
                raise ApiError(400, f"流程不合法：{exc}") from None

        raw_id = body.get("id")
        if raw_id:
            task_id = _clamp_int(raw_id, 1, 10 ** 9, 0)
            old = self.storage.get_auto_task(task_id)
            if not old:
                raise ApiError(404, "任务不存在")
            fields = {"name": name, "goal": goal, "schedule": schedule,
                      "deliver": _merge_deliver(old["deliver"], body.get("deliver")),
                      "enabled": bool(body.get("enabled", old["enabled"]))}
            # 不传 graph 就保持原流程——只改名字/调度不该把画布清空
            if graph_given:
                fields["graph"] = graph
            self.storage.update_auto_task(task_id, **fields)
        else:
            deliver = _merge_deliver({}, body.get("deliver"))
            task_id = self.storage.add_auto_task(
                name, goal, sources=[], schedule=schedule, deliver=deliver,
                enabled=bool(body.get("enabled", True)), graph=graph)
        task = self.storage.get_auto_task(task_id)
        task["deliver"] = _mask_deliver(task["deliver"])
        return 200, {"ok": True, "task": task}

    def auto_compile(self, match, query, body):
        """把一句自然语言需求编译成节点图。

        **不落库**——先回给前端画在画布上，用户确认或改完再走 save。
        这样「AI 编排的结果」始终经过人眼，不会被直接执行。
        """
        from .. import auto_engine

        goal = str(body.get("goal") or "").strip()
        if not goal:
            raise ApiError(400, "请先描述你想要的任务")
        if len(goal) > GOAL_MAX:
            raise ApiError(400, f"需求描述请控制在 {GOAL_MAX} 字以内")
        result = auto_engine.compile_graph(
            self.storage, goal, name=str(body.get("name") or "")[:120])
        if result.get("error"):
            raise ApiError(400, result["error"])
        return 200, {"graph": result.get("graph") or {},
                     "notes": result.get("notes") or ""}

    def auto_node_types(self, match, query, body):
        """节点类型清单：前端据此泛型渲染参数表单，不在前端写死字段。"""
        from .. import auto_graph
        return 200, {"types": auto_graph.node_types()}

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
        """
        task_id = _clamp_int(body.get("id"), 1, 10 ** 9, 0)
        if not task_id:
            raise ApiError(400, "缺少任务 id")
        if not self.storage.get_auto_task(task_id):
            raise ApiError(404, "任务不存在")
        if any(r["status"] == "running"
               for r in self.storage.list_auto_runs(task_id, 5)):
            raise ApiError(409, "该任务正在执行中，请稍候")
        run_id = self.storage.start_auto_run(task_id, "manual")
        self.scheduler.submit_auto_run(task_id, run_id, "manual")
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

    # ---------- 数据源预览 ----------

    def auto_sources(self, match, query, body):
        """可查数据源概览：配置界面与 AI 上下文共用（敏感表已剔除）。"""
        from .. import auto_sql
        try:
            tables = auto_sql.list_tables(self.storage.path)
        except Exception as exc:  # noqa: BLE001 - 预览失败不该挡住任务管理页
            import logging
            logging.getLogger("vigil.api.auto").warning("数据源预览失败：%s", exc)
            tables = []
        return 200, {"sources": [{
            "type": "sqlite",
            "label": "本应用数据库（只读）",
            "path": self.storage.path,
            "tables": tables,
        }]}
