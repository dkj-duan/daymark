"""自动化任务的存取 Mixin：任务本体 + 每次执行留痕，由 storage_core.Storage 组合。

职责：auto_tasks / auto_runs 两张表的读写。任务的 `graph`（节点图）与
sources/schedule/deliver 三类配置都以 JSON 文本落库——形状随功能演进
（加节点类型、加调度方式）不需要动表结构；读取时统一解析回 dict/list。

依赖方向：只依赖 .util 与 core 提供的 _execute / _fetch_* / _patch_row，
不反向引用 api/ 或领域层。

为什么产物与步骤要限长：节点可能产出超长正文（整份文件、大查询结果），直接
入库会把单行撑到几十 MB，同步与备份都跟着遭殃。超限只截断不报错——留痕宁可
残缺，不能因为写不进去把整次执行判为失败。
"""
import json
import logging

from .util import bool_int, now_ms

log = logging.getLogger("vigil.storage.auto")

STEP_MAX = 200          # 单次执行的步骤条数上限
STEP_TEXT_MAX = 4000    # 单条步骤内文本字段上限（字符）
OUTPUT_MAX = 200_000    # 产物正文上限（字符）
RUNS_KEEP = 50          # 每个任务保留的执行记录条数（超出按 id 倒序淘汰）


def _loads(text, fallback):
    """JSON 文本 → 对象；解析失败或类型不符时回落默认值并留痕。"""
    if not text:
        return fallback
    try:
        value = json.loads(text)
    except (TypeError, ValueError):
        log.warning("自动化任务配置解析失败，回落默认值：%r", str(text)[:80])
        return fallback
    return value if isinstance(value, type(fallback)) else fallback


def _dump(value) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False)


def _clip(text, limit: int) -> str:
    text = str(text or "")
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n…（已截断，原长 {len(text)} 字符）"


class AutoStorageMixin:
    # ---------- 任务 ----------

    def _auto_task_row(self, row) -> dict:
        return {
            "id": row["id"],
            "name": row["name"] or "",
            "goal": row["goal"] or "",
            "graph": _loads(row["graph"], {}),
            "sources": _loads(row["sources"], []),
            "schedule": _loads(row["schedule"], {}),
            "deliver": _loads(row["deliver"], {}),
            "enabled": bool(row["enabled"]),
            "last_run": int(row["last_run"] or 0),
            "last_status": row["last_status"] or "",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def add_auto_task(self, name: str, goal: str = "", sources=None,
                      schedule=None, deliver=None, enabled: bool = True,
                      graph=None) -> int:
        t = now_ms()
        cur = self._execute(
            "INSERT INTO auto_tasks (name, goal, graph, sources, schedule, deliver,"
            " enabled, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (str(name or "")[:120], str(goal or ""),
             _dump(graph if graph is not None else {}),
             _dump(sources if sources is not None else []),
             _dump(schedule if schedule is not None else {}),
             _dump(deliver if deliver is not None else {}),
             1 if enabled else 0, t, t))
        self._emit_change("auto")
        return cur.lastrowid

    def get_auto_task(self, task_id):
        return self._fetch_one("SELECT * FROM auto_tasks WHERE id = ?",
                               (task_id,), self._auto_task_row)

    def list_auto_tasks(self):
        return self._fetch_all("SELECT * FROM auto_tasks ORDER BY id DESC",
                               mapper=self._auto_task_row)

    def list_enabled_auto_tasks(self):
        return self._fetch_all(
            "SELECT * FROM auto_tasks WHERE enabled = 1 ORDER BY id",
            mapper=self._auto_task_row)

    def update_auto_task(self, task_id: int, **fields) -> bool:
        """白名单部分更新；graph/sources/schedule/deliver 以 JSON 序列化入库。"""
        ok = self._patch_row(
            "auto_tasks", task_id, fields,
            {"name": lambda v: str(v or "")[:120], "goal": lambda v: str(v or ""),
             "graph": _dump, "sources": _dump, "schedule": _dump, "deliver": _dump,
             "enabled": bool_int},
            touch="updated_at")
        if ok:
            self._emit_change("auto")
        return ok

    def delete_auto_task(self, task_id: int, delete_runs: bool = True):
        """删除任务；delete_runs=True 时连同执行记录一并清掉（避免孤儿行）。"""
        with self._lock:
            if delete_runs:
                self._db.execute("DELETE FROM auto_runs WHERE task_id = ?", (task_id,))
            # AI 编排会话跟着任务走：不级联就是一堆永远打不开的孤儿会话
            self._db.execute(
                "DELETE FROM auto_chat_msgs WHERE session_id IN"
                " (SELECT id FROM auto_chat_sessions WHERE task_id = ?)", (task_id,))
            self._db.execute("DELETE FROM auto_chat_sessions WHERE task_id = ?",
                             (task_id,))
            self._db.execute("DELETE FROM auto_tasks WHERE id = ?", (task_id,))
            self._commit()
        self._emit_change("auto")

    def mark_auto_task_run(self, task_id: int, status: str):
        """回写最近一次执行的状态与时刻（任务列表据此显示「上次跑得怎么样」）。"""
        self._execute("UPDATE auto_tasks SET last_run = ?, last_status = ? WHERE id = ?",
                      (now_ms(), str(status or "")[:20], task_id))
        self._emit_change("auto")

    # ---------- AI 编排会话（flow-chat 落库：一个任务一份「最近会话」） ----------

    def auto_chat_latest(self, task_id: int | None) -> dict | None:
        """该任务最近的会话；没有返回 None。task_id 空时找「无主」那份
        （画布还没保存成任务就开始聊的那段，稍后会被挂到任务上）。

        默认落点**跳过 0 消息的空会话**：点「新对话」留下的空段 updated_at 更大，
        纯按时间取就会永远落在空会话上，把有内容的历史整个盖掉（2026-10 真实
        反馈「会话历史怎么看不到了」）。全是空会话时才回落到最近那条——
        「新对话后接着聊」的行为不变。"""
        cond, args = (("task_id = ?", (task_id,)) if task_id
                      else ("task_id IS NULL", ()))
        row = self._fetch_one(
            f"SELECT * FROM auto_chat_sessions WHERE {cond}"
            " AND EXISTS (SELECT 1 FROM auto_chat_msgs m"
            "  WHERE m.session_id = auto_chat_sessions.id)"
            " ORDER BY updated_at DESC, id DESC LIMIT 1", args,
            self._auto_chat_session_row)
        if row:
            return row
        return self._fetch_one(
            f"SELECT * FROM auto_chat_sessions WHERE {cond}"
            " ORDER BY updated_at DESC, id DESC LIMIT 1", args,
            self._auto_chat_session_row)

    def auto_chat_session(self, session_id: int) -> dict | None:
        """按 id 取指定会话（历史列表切换回看用）。"""
        return self._fetch_one(
            "SELECT * FROM auto_chat_sessions WHERE id = ?",
            (int(session_id),), self._auto_chat_session_row)

    def auto_chat_list(self, task_id: int | None, limit: int = 30) -> list[dict]:
        """任务的历史会话列表：条数 + 首句用户消息摘要，最新在前。
        「新对话」开新段后旧段靠它回看（没有这个入口时旧会话等于丢了）。"""
        cond, args = (("s.task_id = ?", (task_id,)) if task_id
                      else ("s.task_id IS NULL", ()))
        return self._fetch_all(
            f"SELECT s.id, s.task_id, s.created_at, s.updated_at,"
            f" COUNT(m.id) AS msg_count,"
            f" (SELECT substr(m2.content, 1, 60) FROM auto_chat_msgs m2"
            f"   WHERE m2.session_id = s.id AND m2.role = 'user'"
            f"   ORDER BY m2.id LIMIT 1) AS excerpt"
            " FROM auto_chat_sessions s"
            " LEFT JOIN auto_chat_msgs m ON m.session_id = s.id"
            f" WHERE {cond}"
            " GROUP BY s.id ORDER BY s.updated_at DESC, s.id DESC LIMIT ?",
            (*args, int(limit)))

    def auto_chat_create(self, task_id: int | None = None) -> int:
        cur = self._execute(
            "INSERT INTO auto_chat_sessions (task_id, created_at, updated_at)"
            " VALUES (?, ?, ?)", (task_id, now_ms(), now_ms()))
        return cur.lastrowid

    def auto_chat_touch(self, session_id: int, task_id: int | None = None) -> None:
        """刷新会话时刻；带 task_id 时把「无主」会话挂到任务上——第一句话常常
        发生在画布还没保存成任务之前。**只挂没主的**：已归属某任务的会话不搬家，
        前端跨任务发消息时不带旧 session_id（AutoPage 的 sameTask 判定），双保险。"""
        if task_id:
            self._execute(
                "UPDATE auto_chat_sessions SET task_id = ?, updated_at = ?"
                " WHERE id = ? AND task_id IS NULL", (task_id, now_ms(), session_id))
        else:
            self._execute("UPDATE auto_chat_sessions SET updated_at = ? WHERE id = ?",
                          (now_ms(), session_id))

    def auto_chat_msgs(self, session_id: int) -> list[dict]:
        cur = self._execute(
            "SELECT * FROM auto_chat_msgs WHERE session_id = ? ORDER BY id",
            (session_id,))
        return [self._auto_chat_msg_row(r) for r in cur.fetchall()]

    def auto_chat_add(self, session_id: int, role: str, content: str,
                      applied: bool = False, is_err: bool = False) -> int:
        """落一条消息并顺带把会话顶到「最近」；内容超长截断（编排回复可能很长）。"""
        cur = self._execute(
            "INSERT INTO auto_chat_msgs (session_id, role, content, applied,"
            " is_err, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, str(role)[:12], str(content or "")[:20000],
             1 if applied else 0, 1 if is_err else 0, now_ms()))
        self._execute("UPDATE auto_chat_sessions SET updated_at = ? WHERE id = ?",
                      (now_ms(), session_id))
        return cur.lastrowid

    @staticmethod
    def _auto_chat_session_row(row) -> dict:
        return {"id": row["id"], "task_id": row["task_id"],
                "created_at": row["created_at"], "updated_at": row["updated_at"]}

    @staticmethod
    def _auto_chat_msg_row(row) -> dict:
        return {"id": row["id"], "session_id": row["session_id"],
                "role": row["role"], "content": row["content"],
                "applied": bool(row["applied"]), "is_err": bool(row["is_err"]),
                "created_at": row["created_at"]}

    def mark_interrupted_runs(self, note: str = "应用被关闭，任务中断") -> int:
        """启动时收尾孤儿 running 行——job 只活在内存里，进程一死它们永远转圈，
        还会把「立即运行」顶成 409「正在执行中」。涉及的任务 last_status 同步标
        failed（列表红点能看出上次没跑成）。幂等，可重复调。返回收尾条数。"""
        with self._lock:
            task_ids = [row[0] for row in self._db.execute(
                "SELECT DISTINCT task_id FROM auto_runs WHERE status = 'running'")]
            cur = self._db.execute(
                "UPDATE auto_runs SET status = 'failed', error = ?, finished_at = ?"
                " WHERE status = 'running'",
                (str(note)[:500], now_ms()))
            runs = cur.rowcount or 0
            for task_id in task_ids:
                self._db.execute(
                    "UPDATE auto_tasks SET last_status = 'failed' WHERE id = ?",
                    (task_id,))
            self._commit()
        if runs:
            log.warning("收尾 %d 条中断的自动化执行记录：%s", runs, note)
        return runs

    # ---------- 执行记录 ----------

    def _auto_run_row(self, row, with_steps: bool = True) -> dict:
        data = {
            "id": row["id"],
            "task_id": row["task_id"],
            "trigger": row["trigger"] or "schedule",
            "status": row["status"] or "running",
            "output_md": row["output_md"] or "",
            "deliver_ok": bool(row["deliver_ok"]),
            "deliver_msg": row["deliver_msg"] or "",
            "error": row["error"] or "",
            "started_at": row["started_at"],
            "finished_at": int(row["finished_at"] or 0),
        }
        data["steps"] = _loads(row["steps"], []) if with_steps else []
        data["step_count"] = len(_loads(row["steps"], []))
        return data

    def start_auto_run(self, task_id: int, trigger: str = "schedule") -> int:
        cur = self._execute(
            "INSERT INTO auto_runs (task_id, trigger, status, started_at)"
            " VALUES (?, ?, 'running', ?)",
            (task_id, str(trigger or "schedule")[:20], now_ms()))
        return cur.lastrowid

    def save_auto_run_steps(self, run_id: int, steps):
        """增量写步骤：每跑完一个节点就落一次，前端轮询即可看到实时进度。

        步骤形状（按节点）：{node_id, type, title, status, detail, result,
        error, ms}。多留几个字段是为了让界面能画出「哪个节点、什么状态、
        输入输出各是什么」，而不仅是流水账。
        """
        items = list(steps or [])[:STEP_MAX]
        for item in items:
            if isinstance(item, dict):
                for key in ("node_id", "type", "title", "status",
                            "detail", "result", "error"):
                    if key in item:
                        item[key] = _clip(item.get(key), STEP_TEXT_MAX)
        self._execute("UPDATE auto_runs SET steps = ? WHERE id = ?",
                      (_dump(items), run_id))

    def finish_auto_run(self, run_id: int, status: str, steps=None,
                        output_md: str = "", deliver_ok: bool = False,
                        deliver_msg: str = "", error: str = ""):
        self._execute(
            "UPDATE auto_runs SET status = ?, steps = ?, output_md = ?,"
            " deliver_ok = ?, deliver_msg = ?, error = ?, finished_at = ?"
            " WHERE id = ?",
            (str(status or "failed")[:20], _dump(list(steps or [])[:STEP_MAX]),
             _clip(output_md, OUTPUT_MAX), 1 if deliver_ok else 0,
            _clip(deliver_msg, STEP_TEXT_MAX), _clip(error, STEP_TEXT_MAX),
            now_ms(), run_id))
        # 每个任务只留最近 RUNS_KEEP 次执行。prune_auto_runs 写好以来从没人调用过：
        # 每行带着 steps / output_md / node_outputs（最多上百万字），只增不删
        task_id = self._fetch_one("SELECT task_id FROM auto_runs WHERE id = ?",
                                  (run_id,), lambda r: r["task_id"])
        if task_id:
            self.prune_auto_runs(task_id, RUNS_KEEP)

    def prune_all_auto_runs(self, keep: int = RUNS_KEEP):
        """所有任务各自只留最近 keep 次。跑完会 prune 的任务不会积压，但已经停用、
        不再运行的任务留下的历史只能靠这种启动期维护收口。"""
        keep = max(1, int(keep or RUNS_KEEP))
        self._execute(
            "DELETE FROM auto_runs WHERE id IN ("
            "  SELECT id FROM (SELECT id, ROW_NUMBER() OVER "
            "                  (PARTITION BY task_id ORDER BY id DESC) AS rn"
            "                  FROM auto_runs) WHERE rn > ?)", (keep,))

    def get_auto_run(self, run_id: int):
        return self._fetch_one("SELECT * FROM auto_runs WHERE id = ?",
                               (run_id,), self._auto_run_row)

    def save_auto_run_outputs(self, run_id: int, outputs):
        """把本次各节点的**完整产出**落库（单节点截 6 万字）——失败续跑靠它复用
        上游产出，排查时也能看到全文（steps 里只有 300 字摘要）。总长超 80 万字
        就整份放弃并留日志：宁可续跑退化成整跑，也不让单行撑爆数据库。"""
        if not isinstance(outputs, dict):
            return
        clipped = {str(k): _clip(v, 60_000)
                   for k, v in outputs.items() if str(v or "").strip()}
        blob = _dump(clipped)
        if len(blob) > 800_000:
            log.warning("节点产出合计 %d 字，超出缓存上限，本次不落库 run=%s",
                        len(blob), run_id)
            return
        self._execute("UPDATE auto_runs SET node_outputs = ? WHERE id = ?",
                      (blob, run_id))

    def get_auto_run_outputs(self, run_id: int) -> dict:
        row = self._fetch_one("SELECT node_outputs FROM auto_runs WHERE id = ?",
                              (run_id,), lambda r: _loads(r["node_outputs"], {}))
        return row if isinstance(row, dict) else {}

    def list_auto_runs(self, task_id=None, limit: int = 50):
        limit = max(1, min(int(limit or 50), 200))
        if task_id is None:
            return self._fetch_all(
                "SELECT * FROM auto_runs ORDER BY id DESC LIMIT ?",
                (limit,), lambda r: self._auto_run_row(r, with_steps=False))
        return self._fetch_all(
            "SELECT * FROM auto_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?",
            (task_id, limit), lambda r: self._auto_run_row(r, with_steps=False))

    def count_auto_repairs(self, task_id: int, limit: int = 20) -> int:
        """统计最近 N 次运行里发生过 AI 自愈的次数（一次运行算一次）。

        steps JSON 里带 fixed_params 标记即发生过自愈；用 LIKE 扫描
        而不是解析全量 steps——健康度是列表页的轻量聚合。
        """
        limit = max(1, min(int(limit or 20), 100))
        rows = self._fetch_all(
            "SELECT steps FROM auto_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?",
            (task_id, limit))
        return sum(1 for r in rows if '"fixed_params"' in (r["steps"] or ""))

    def prune_auto_runs(self, task_id: int, keep: int = RUNS_KEEP):
        """每个任务只留最近 keep 次执行：留痕有价值但不必无限增长。"""
        keep = max(1, int(keep or 50))
        self._execute(
            "DELETE FROM auto_runs WHERE task_id = ? AND id NOT IN ("
            " SELECT id FROM auto_runs WHERE task_id = ? ORDER BY id DESC LIMIT ?)",
            (task_id, task_id, keep))
