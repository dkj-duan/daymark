"""自动化任务引擎：把需求**编译**成节点图，再**按图执行**。

## 两个动作，职责分明

    compile_graph(storage, goal)  自然语言 → 节点图（一次性，结果存进 auto_tasks.graph）
    run_task(storage, task)       节点图 → 结果（每次执行都严格按图跑）

这是本模块与早期实现的根本区别。早期是「AI 每次执行时现场编排」：结果不可复现、
用户看不到也改不了任何东西。现在 AI 只在**编译期**出现一次，产出的图用户可以
在画布上逐节点查看和修改；执行期只有 `ai_generate` 节点会调模型，而它用哪段
提示词是**写在节点参数里**的，不是模型临场决定的。

## 数据必须真实

`local_fetch` 节点负责取数（Git 提交 / 本地文件 / 只读 SQL），`ai_generate` 节点
只被允许基于上游数据生成——提示词里明确禁止编造。查不到就如实写「无数据」。

## 安全边界

- SQL 走 `auto_sql`：单条 SELECT、凭据表拒查、只读连接；
- 文件/Git 路径先过 `auto_graph.path_is_sensitive`：私钥、`.env`、凭据目录一律拒读
  （编译期由模型填路径、执行期无人值守，只靠「用户会看一眼」不够）；
- 节点产出、步骤文本都有长度上限，防单行撑爆数据库。

## 依赖方向

`reports`（LLM 调用）+ `auto_sql`（只读查询）+ `auto_graph`（图模型）+
`storage`（留痕）。不反向引用 `api/`。
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
import urllib.error
import urllib.request
from datetime import datetime

from . import auto_graph, auto_sql
from .paths import repo_root

log = logging.getLogger("vigil.auto_engine")

# 相对路径的解析基准（仓库根）。别在这里自己数 __file__ 层数——
# 目录一动就静默失效，见 vigil/paths.py 的教训。
_ROOT = repo_root()

COMPILE_MAX_TOKENS = 4000     # 编译产出的图不大，别给太多
COMPILE_TEMPERATURE = 0.2     # 编排要稳，不要发挥
NODE_TEMPERATURE = 0.4        # 生成节点可以有点文风
NODE_OUTPUT_MAX = 60_000      # 单个节点产出字符上限
REPORT_MAX_CHARS = 100_000    # 最终产物上限
GIT_TIMEOUT_S = 15
GIT_MAX_COMMITS = 300
FILE_MAX_BYTES = 2_000_000
DELIVER_TIMEOUT_S = 30

# 「7d / 2w / 12h / 3m」→ git 认识的自然语言
_SINCE_UNITS = {"h": "hours", "d": "days", "w": "weeks", "m": "months"}
_RE_SINCE = re.compile(r"^(\d+)\s*([hdwm])$", re.IGNORECASE)


# ==================== 编译：自然语言 → 节点图 ====================


def _schema_digest(db_path: str) -> str:
    """把可查的表与列压成一段文字喂给模型——它据此写 SELECT。"""
    try:
        tables = auto_sql.list_tables(db_path)
    except Exception as exc:  # noqa: BLE001 - 读不到结构不该让编译直接失败
        log.warning("读取数据库结构失败：%s", exc)
        return "（无法读取数据库结构）"
    lines = []
    for name in tables[:40]:
        try:
            info = auto_sql.describe_table(db_path, name)
        except Exception:  # noqa: BLE001 - 单表读不到就跳过
            continue
        cols = ",".join(str(c.get("name")) for c in info.get("columns") or [])
        lines.append(f"- {name}({cols[:220]})")
    return "\n".join(lines) or "（无可用表）"


def _project_digest(storage) -> str:
    """已配置的 Git 项目：给模型真实路径，避免它编造。"""
    try:
        rows = storage.list_report_projects()
    except Exception as exc:  # noqa: BLE001
        log.warning("读取 Git 项目列表失败：%s", exc)
        return ""
    lines = []
    for row in rows or []:
        path = str(row.get("path") or "").strip()
        if not path:
            continue
        tail = f"（默认作者：{row['author_filter']}）" if row.get("author_filter") else ""
        lines.append(f"- {row.get('name') or '（未命名）'}：{path}{tail}")
    return "\n".join(lines)


def _compile_system_prompt(schema_digest: str, project_digest: str) -> str:
    return (
        "你是自动化任务的编排器。用户用一句自然语言描述他想要什么，"
        "你要把它翻译成一张**可复用的节点图**，然后调用 emit_graph 提交。\n\n"
        "规则：\n"
        "1. 节点必须具体、可直接执行——每个参数都要填好，不要留空让用户去猜；\n"
        "2. 典型形状是「本地取数 → AI 生成」。数据从哪来用 local_fetch；"
        "需要模型加工、总结、成文就再接 ai_generate；\n"
        "3. 要读数据库时：local_fetch 的 source 选 sqlite，sql 里写**一条完整的"
        "只读 SELECT**（只能查下面列出的表；设置 / SSH / 分享链接等凭据表不可查）；\n"
        "4. 要读代码提交记录时：source 选 git，path 用下面「已配置的 Git 项目」里的"
        "**真实路径**，绝对不要编造路径；since 用 7d / 30d 这类相对写法；\n"
        "5. ai_generate 的 prompt 要写清楚「产出什么、什么结构、什么口吻」——"
        "这段文字每次执行都会用到，用户之后也只会改这里，所以要写得自足；\n"
        "6. 节点控制在 2~5 个，别为了凑数拆分；edges 把数据流串起来；\n"
        "7. 数据必须真实：提示词里要写明只能用上游数据里的事实，查不到就写「无数据」。\n\n"
        "可用节点类型：\n" + auto_graph.describe_for_prompt() + "\n\n"
        "本项目数据库可用表（只读）：\n" + schema_digest + "\n\n"
        "已配置的 Git 项目：\n" + (project_digest or "（无）") + "\n\n"
        "不要输出解释文字，直接调用 emit_graph。"
    )


def _emit_graph_tool() -> dict:
    return {"type": "function", "function": {
        "name": "emit_graph",
        "description": "提交编排好的节点图。",
        "parameters": {"type": "object", "properties": {
            "nodes": {"type": "array", "description": "节点列表，按执行顺序排列",
                      "items": {"type": "object", "properties": {
                          "id": {"type": "string", "description": "唯一 id，如 n1"},
                          "type": {"type": "string", "enum": list(auto_graph.NODE_TYPES)},
                          "title": {"type": "string", "description": "中文短名，如「取本周提交」"},
                          "params": {"type": "object", "description": "该类型的参数，字段见系统提示"}},
                          "required": ["id", "type", "params"]}},
            "edges": {"type": "array", "description": "连线，from 的输出喂给 to",
                      "items": {"type": "object", "properties": {
                          "from": {"type": "string"}, "to": {"type": "string"}},
                          "required": ["from", "to"]}},
            "notes": {"type": "string", "description": "给用户的一句话说明"}},
            "required": ["nodes"]}}}


def _auto_layout(graph: dict) -> dict:
    """按拓扑序左→右自动排布。

    坐标由结构算出来，比信任模型给的 x/y 可靠得多——模型经常把所有节点
    堆在同一处，画布上就是一团。用户拖过之后保存的是自己的坐标。
    """
    order = auto_graph.topo_order(graph)
    ups = auto_graph.upstream_map(graph)
    depth = {}
    for nid in order:
        parents = [u for u in ups.get(nid, []) if u in depth]
        depth[nid] = 0 if not parents else 1 + max(depth[u] for u in parents)
    columns = {}
    for nid in order:
        columns.setdefault(depth[nid], []).append(nid)
    for node in graph.get("nodes") or []:
        d = depth.get(node["id"], 0)
        row = columns[d].index(node["id"])
        node["x"] = 60 + d * 320
        node["y"] = 70 + row * 180
    return graph


def compile_graph(storage, goal: str, *, name: str = "") -> dict:
    """把一句自然语言需求编译成节点图。

    返回 {"graph": {...}, "notes": "...", "error": ""}；error 非空即失败，
    此时 graph 为空 dict。**不落库**——先给用户看，确认或改完再保存。
    """
    from . import reports
    from .settings_contract import llm_config

    text = str(goal or "").strip()
    if not text:
        return {"graph": {}, "notes": "", "error": "请先描述你想要的任务"}

    cfg = llm_config(storage, "report")
    if not str(cfg.get("api_key") or "").strip():
        return {"graph": {}, "notes": "",
                "error": "未配置 AI 模型或密钥，请到设置 → AI 设置填写"}

    messages = [
        {"role": "system",
         "content": _compile_system_prompt(_schema_digest(storage.path),
                                           _project_digest(storage))},
        {"role": "user",
         "content": f"任务名称：{name or '（未命名）'}\n我的需求：{text}"},
    ]
    msg, err = reports.llm_tool_turn(
        messages, cfg, tools=[_emit_graph_tool()],
        temperature=COMPILE_TEMPERATURE, max_tokens=COMPILE_MAX_TOKENS)
    if err:
        return {"graph": {}, "notes": "", "error": f"AI 调用失败：{err}"}

    raw = None
    for call in (msg or {}).get("tool_calls") or []:
        fn = call.get("function") or {}
        if str(fn.get("name") or "") != "emit_graph":
            continue
        try:
            raw = json.loads(fn.get("arguments") or "{}")
        except ValueError as exc:
            return {"graph": {}, "notes": "", "error": f"AI 返回的编排结果不是合法 JSON：{exc}"}
        break
    if not isinstance(raw, dict) or not raw.get("nodes"):
        return {"graph": {}, "notes": "",
                "error": "AI 没有给出有效的流程，把需求说得更具体一些再试"}

    try:
        graph = auto_graph.normalize({"nodes": raw.get("nodes"),
                                      "edges": raw.get("edges")})
    except auto_graph.GraphInvalid as exc:
        return {"graph": {}, "notes": "", "error": f"AI 编排的流程不合法：{exc}"}

    return {"graph": _auto_layout(graph),
            "notes": str(raw.get("notes") or "").strip()[:500],
            "error": ""}


# ==================== 取数节点 ====================


def _resolve_path(raw) -> str:
    """把用户/模型给的路径规范成绝对路径；相对路径按仓库根解析。"""
    text = str(raw or "").strip().strip('"').strip("'")
    if not text:
        return ""
    text = os.path.expanduser(text)
    if not os.path.isabs(text):
        text = os.path.join(_ROOT, text)
    return os.path.abspath(text)


def _since_to_git(raw) -> str:
    """7d / 2w / 12h / 3m → git 认识的「N days ago」；其它原样交给 git。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    match = _RE_SINCE.match(text)
    if match:
        return f"{int(match.group(1))} {_SINCE_UNITS[match.group(2).lower()]} ago"
    return text


def _format_rows(result: dict) -> str:
    """只读查询结果 → 紧凑表格文本（喂给下游提示词）。"""
    columns = [str(c) for c in (result.get("columns") or [])]
    rows = result.get("rows") or []
    if not columns:
        return "（查询无结果）"
    lines = [" | ".join(columns), " | ".join("-" * 6 for _ in columns)]
    for row in rows:
        lines.append(" | ".join(str(row.get(c, "")) for c in columns))
    text = "\n".join(lines)
    if result.get("truncated"):
        text += f"\n…（结果超过 {len(rows)} 行，已截断）"
    return text


def _read_text_file(path: str, limit: int) -> str:
    if not os.path.isfile(path):
        raise RuntimeError(f"文件不存在：{path}")
    size = os.path.getsize(path)
    if size > FILE_MAX_BYTES:
        raise RuntimeError(
            f"文件太大（{size // 1024} KB），请换一个更小的文件或先用别的方式裁剪")
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read(limit + 1)[:limit]


def _read_git_log(path: str, since, author, limit: int) -> str:
    if not os.path.isdir(path):
        raise RuntimeError(f"目录不存在：{path}")
    args = ["git", "-C", path, "log", f"--max-count={GIT_MAX_COMMITS}",
            "--date=short", "--pretty=format:%h\x1f%ad\x1f%an\x1f%s"]
    since_arg = _since_to_git(since)
    if since_arg:
        args.append(f"--since={since_arg}")
    if str(author or "").strip():
        args.append(f"--author={author}")
    try:
        proc = subprocess.run(args, capture_output=True, timeout=GIT_TIMEOUT_S,
                              check=False)
    except FileNotFoundError:
        raise RuntimeError("找不到 git 命令，请确认已安装并加入 PATH") from None
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"读取提交记录超时（超过 {GIT_TIMEOUT_S} 秒）") from None
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()[:200]
        raise RuntimeError(f"git 读取失败：{detail or f'退出码 {proc.returncode}'}")
    text = proc.stdout.decode("utf-8", "replace").strip()
    if not text:
        return "（该时间范围内没有提交记录）"
    lines = []
    for line in text.splitlines():
        parts = line.split("\x1f")
        if len(parts) == 4:
            sha, day, who, subject = parts
            lines.append(f"{day} {sha} {who}: {subject}")
        else:
            lines.append(line)
    return "\n".join(lines)[:limit]


def _exec_local_fetch(node: dict, storage, inputs: list) -> str:
    params = node.get("params") or {}
    source = str(params.get("source") or "git")
    limit = int(params.get("max_chars") or 8000)

    if source == "sqlite":
        sql = str(params.get("sql") or "").strip()
        if not sql:
            raise RuntimeError("没有填写 SQL 查询")
        try:
            result = auto_sql.query(storage.path, sql)
        except auto_sql.SqlRejected as exc:
            raise RuntimeError(f"查询被拒绝：{exc}") from None
        return _format_rows(result)[:limit]

    path = _resolve_path(params.get("path"))
    if not path:
        raise RuntimeError("没有填写路径")
    if auto_graph.path_is_sensitive(path):
        raise RuntimeError(f"出于安全考虑，不读取凭据类路径：{path}")

    if source == "file":
        return _read_text_file(path, limit)
    if source == "git":
        return _read_git_log(path, params.get("since"), params.get("author"), limit)
    raise RuntimeError(f"未知的数据来源：{source}")


# ==================== 生成节点 ====================


def _tokens_for(chars: int) -> int:
    """按目标字符数反推 max_tokens（中文约 1.5 字/token），并夹住上下限。"""
    return max(512, min(16000, int(max(1, chars) / 1.5)))


def _exec_ai_generate(node: dict, inputs: list, cfg: dict) -> str:
    from . import reports

    params = node.get("params") or {}
    prompt = str(params.get("prompt") or "").strip()
    if not prompt:
        raise RuntimeError("没有填写生成要求")
    limit = int(params.get("max_chars") or 6000)

    data = "\n\n".join(t for t in (str(x or "") for x in inputs) if t.strip())
    now = datetime.now()
    system = (
        "你是自动化任务里的内容生成节点。按「生成要求」处理「上游数据」，"
        "直接输出结果本身——不要寒暄、不要解释你在做什么、不要复述要求。\n"
        "数据必须真实：只能用上游数据里出现的事实与数字，查不到就如实写「无数据」，"
        "绝对不要编造。\n"
        f"当前时间：{now.strftime('%Y-%m-%d %H:%M')}（{now.strftime('%A')}）"
    )
    user = (f"生成要求：\n{prompt}\n\n"
            f"上游数据：\n{data if data.strip() else '（上游没有提供数据）'}")
    text, err = reports.llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        cfg, temperature=NODE_TEMPERATURE, max_tokens=_tokens_for(limit))
    if err:
        raise RuntimeError(f"AI 调用失败：{err}")
    return str(text or "")[:limit]


# ==================== 投递（保留能力，界面默认不暴露） ====================


def deliver(task: dict, report_md: str) -> tuple:
    """按任务的投递配置回传产物。返回 (是否成功, 说明)。

    未配置投递接口不算失败——产物始终本地留档，用户在执行记录里能看到。
    """
    conf = task.get("deliver") or {}
    if str(conf.get("type") or "") != "http":
        return False, "未配置投递接口，结果已本地留档"
    url = str(conf.get("url") or "").strip()
    if not url:
        return False, "投递地址为空，结果已本地留档"
    method = str(conf.get("method") or "POST").upper()
    payload = json.dumps({
        "task": task.get("name") or "",
        "goal": task.get("goal") or "",
        "report_md": report_md,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8"}
    for key, value in (conf.get("headers") or {}).items():
        if str(value or "").strip():
            headers[str(key)] = str(value)
    req = urllib.request.Request(url, data=payload, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=DELIVER_TIMEOUT_S) as resp:
            code = getattr(resp, "status", 200)
            body = resp.read(500).decode("utf-8", "replace")
        return 200 <= int(code) < 300, f"HTTP {code} {body[:200]}".strip()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(300).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - 读错误正文失败不影响报错
            pass
        return False, f"HTTP {exc.code} {detail}".strip()
    except Exception as exc:  # noqa: BLE001 - 网络类异常统一成一句可读说明
        return False, f"投递失败：{exc}"


# ==================== 执行：节点图 → 结果 ====================


def _brief(text, limit: int = 300) -> str:
    raw = str(text or "")
    if len(raw) <= limit:
        return raw
    return raw[:limit] + f"…（共 {len(raw)} 字符）"


def _join_inputs(inputs: list) -> str:
    return "\n\n".join(t for t in (str(x or "") for x in inputs) if t.strip())


def run_task(storage, task: dict, *, trigger: str = "schedule", run_id=None,
             on_step=None, should_stop=None) -> dict:
    """按任务的节点图执行一次，逐节点留痕。

    返回 {run_id, status, output_md, error, deliver_ok, deliver_msg}。
    run_id 由调用方传入时复用它（界面「立即运行」要先把 id 给前端轮询进度）；
    不传则内部新建。on_step(step) 每完成一个节点回调一次；should_stop() 返回
    True 时在当前节点边界收尾。
    """
    from .settings_contract import llm_config

    if run_id is None:
        run_id = storage.start_auto_run(task["id"], trigger)
    steps: list = []
    outputs: dict = {}
    status = "failed"
    error = ""
    output_md = ""
    deliver_ok, deliver_msg = False, ""

    def add_step(**fields) -> None:
        """落一步。带 node_id 时**就地更新**该节点的那条——先落 running 让界面
        看到「正在跑谁」，跑完改写成 ok/failed，时间线上一个节点只占一行。"""
        step = {"node_id": "", "type": "", "title": "", "status": "",
                "detail": "", "result": "", "error": "", "ms": 0}
        step.update(fields)
        node_id = step.get("node_id")
        if node_id:
            for i in range(len(steps) - 1, -1, -1):
                if steps[i].get("node_id") == node_id:
                    steps[i] = step
                    break
            else:
                steps.append(step)
        else:
            steps.append(step)
        storage.save_auto_run_steps(run_id, steps)   # 增量落库，前端可轮询
        if on_step:
            try:
                on_step(step)
            except Exception:  # noqa: BLE001 - 回调失败不影响执行
                log.exception("自动化步骤回调失败")

    def wrap_up() -> dict:
        storage.finish_auto_run(run_id, status, steps, output_md,
                                deliver_ok, deliver_msg, error)
        storage.mark_auto_task_run(task["id"], status)
        log.info("自动化任务结束 task=%s run=%s status=%s 节点=%d 产物=%d字",
                 task.get("id"), run_id, status, len(steps), len(output_md))
        return {"run_id": run_id, "status": status, "output_md": output_md,
                "error": error, "deliver_ok": deliver_ok, "deliver_msg": deliver_msg}

    try:
        graph = auto_graph.normalize(task.get("graph") or {})
    except auto_graph.GraphInvalid as exc:
        error = f"任务流程不合法：{exc}"
        add_step(title="检查流程", status="failed", error=error)
        return wrap_up()

    order = auto_graph.topo_order(graph)
    upstream = auto_graph.upstream_map(graph)
    by_id = {node["id"]: node for node in graph["nodes"]}
    cfg = None

    for node_id in order:
        if should_stop and should_stop():
            error = "任务已被停止"
            break
        node = by_id[node_id]
        inputs = [outputs[u] for u in upstream.get(node_id, []) if outputs.get(u)]
        started = time.time()
        add_step(node_id=node_id, type=node["type"], title=node["title"],
                 status="running", detail=_brief(_join_inputs(inputs)))
        try:
            if node["type"] == "ai_generate":
                if cfg is None:
                    cfg = llm_config(storage, "report")
                    if not str(cfg.get("api_key") or "").strip():
                        raise RuntimeError("未配置 AI 模型或密钥，请到设置 → AI 设置填写")
                produced = _exec_ai_generate(node, inputs, cfg)
            else:
                produced = _exec_local_fetch(node, storage, inputs)
            produced = str(produced or "")[:NODE_OUTPUT_MAX]
            outputs[node_id] = produced
            add_step(node_id=node_id, type=node["type"], title=node["title"],
                     status="ok", detail=_brief(_join_inputs(inputs)),
                     result=_brief(produced), ms=int((time.time() - started) * 1000))
        except Exception as exc:  # noqa: BLE001 - 单节点失败即中止，但要留痕
            log.exception("自动化节点执行失败 task=%s node=%s", task.get("id"), node_id)
            add_step(node_id=node_id, type=node["type"], title=node["title"],
                     status="failed", detail=_brief(_join_inputs(inputs)),
                     error=str(exc), ms=int((time.time() - started) * 1000))
            error = f"节点「{node['title']}」执行失败：{exc}"
            break

    if not error:
        # 终点取拓扑序最后一个有产出的节点：多分支时它就是最后收敛的那个
        for node_id in reversed(order):
            if outputs.get(node_id):
                output_md = outputs[node_id]
                break
        output_md = output_md[:REPORT_MAX_CHARS]
        if output_md.strip():
            status = "ok"
        else:
            error = "流程跑完了，但没有产出任何内容"
            add_step(title="检查产出", status="failed", error=error)

    if status == "ok":
        ok, msg_text = deliver(task, output_md)
        deliver_ok, deliver_msg = ok, msg_text

    return wrap_up()
