"""自动化任务的 AI 现场编排引擎。

## 职责
给一条任务（目标 + 数据源 + 投递配置），让 AI 用只读 SQL 工具现场取数、写出
报告 Markdown，并把**每一步**落成可查看的执行步骤，最后按投递配置回传。

## 依赖方向
`reports`（LLM 调用层）+ `auto_sql`（只读查询）+ `storage`（留痕）+ `settings_contract`
（取连接配置）。不反向引用 `api/`。

## 为什么不复用 novels/agent.py 的 run_tool_loop
那个循环绑死在小说域的 `ToolContext` 上（bible / 章节 / 正文手术刀 / 写作审计），
借过来会连整条小说依赖一起拖进本模块。但**底层的 `reports.llm_tool_turn` 是
通用的**，这里直接复用——LLM 层不重复实现，循环骨架按本域需要另写。

## 关于「现场编排」的取舍（用户明确选择的路线）
结果天然不可复现：同一条任务今天和明天可能查到不同的数、组织成不同结构。
所以 `auto_runs.steps` 是刚需——它记录 AI 每一步查了什么、拿到什么，
出问题时这是唯一的排查凭据。

AI 失败时**不做模板兜底**：任务目标是自然语言（「帮我提交周报」），模板无从拼起。
失败即失败，但状态、错误、步骤全部留痕并可在界面上看到——留痕比硬凑一份产物有用。
"""
import json
import logging
import urllib.error
import urllib.request
from datetime import datetime

from . import auto_sql

log = logging.getLogger("vigil.auto_agent")

MAX_TURNS = 8           # 工具循环最大轮次（防 AI 无休止查询）
MAX_CALLS = 12          # 工具调用总预算
DELIVER_TIMEOUT_S = 30
REPORT_MAX_CHARS = 100_000


def _tool_schemas() -> list:
    return [
        {"type": "function", "function": {
            "name": "list_tables",
            "description": "列出可查询的数据表。先看有哪些表，再决定查什么。",
            "parameters": {"type": "object", "properties": {}}}},
        {"type": "function", "function": {
            "name": "describe_table",
            "description": "查看某张表的列名与类型，确认字段含义后再写查询。",
            "parameters": {"type": "object", "properties": {
                "table": {"type": "string", "description": "表名"}},
                "required": ["table"]}}},
        {"type": "function", "function": {
            "name": "query_sql",
            "description": "执行一条只读 SELECT 查询（单条语句）。含凭据的表不可查。",
            "parameters": {"type": "object", "properties": {
                "sql": {"type": "string", "description": "SELECT 查询语句"}},
                "required": ["sql"]}}},
        {"type": "function", "function": {
            "name": "finish",
            "description": "提交最终报告并结束任务。报告用 Markdown。",
            "parameters": {"type": "object", "properties": {
                "report_md": {"type": "string", "description": "报告正文（Markdown）"}},
                "required": ["report_md"]}}},
    ]


def _system_prompt(task: dict, tables: list) -> str:
    return (
        "你是自动化任务执行助手。用户配置了一条定时任务，你需要查数据并产出报告。\n\n"
        "可用工具：list_tables（看有哪些表）、describe_table（看表结构）、"
        "query_sql（只读 SELECT）、finish（提交最终报告）。\n\n"
        "规则：\n"
        "1. 先了解数据再动手：不确定字段含义时先 describe_table；\n"
        "2. 只读：只能 SELECT，写操作会被拒绝；\n"
        "3. **数据必须真实**：报告里的每个数字都要来自你实际查到的结果，绝不编造；"
        "查不到就如实说明「该项无数据」；\n"
        "4. 控制查询次数，拿到足够信息就调用 finish 提交，不要无休止查询；\n"
        "5. 报告用 Markdown，结构清晰，突出结论而不是罗列原始数据。\n\n"
        f"当前可查的数据表：{'、'.join(tables[:30]) or '（无）'}"
    )


def _user_prompt(task: dict) -> str:
    now = datetime.now()
    return (
        f"任务名称：{task.get('name') or ''}\n"
        f"任务目标：{task.get('goal') or ''}\n\n"
        f"当前时间：{now.strftime('%Y-%m-%d %H:%M')}（{now.strftime('%A')}）\n"
        "请按目标执行，产出报告后调用 finish。"
    )


def _tool_title(name: str, args: dict) -> str:
    if name == "list_tables":
        return "查看有哪些数据表"
    if name == "describe_table":
        return f"查看表结构：{args.get('table') or ''}"
    if name == "query_sql":
        return "查询数据"
    return f"调用工具：{name}"


def _tool_detail(name: str, args: dict) -> str:
    if name == "query_sql":
        return str(args.get("sql") or "")[:500]
    if name == "describe_table":
        return str(args.get("table") or "")
    return ""


def _result_brief(result: str) -> str:
    """步骤里只留结果摘要——完整结果在对话上下文里，界面不需要全文。"""
    text = str(result or "")
    if len(text) <= 300:
        return text
    return text[:300] + f"…（共 {len(text)} 字符）"


def _dispatch(name: str, args: dict, db_path: str) -> str:
    """执行一次工具调用，返回给 AI 看的文本结果。

    被拒绝（SqlRejected）时把可读原因回给 AI——它能据此改一条合规的查询重试。
    """
    try:
        if name == "list_tables":
            return json.dumps(auto_sql.list_tables(db_path), ensure_ascii=False)
        if name == "describe_table":
            info = auto_sql.describe_table(db_path, args.get("table") or "")
            return json.dumps(info, ensure_ascii=False)
        if name == "query_sql":
            result = auto_sql.query(db_path, args.get("sql") or "")
            return json.dumps(result, ensure_ascii=False)
        return f"未知工具：{name}"
    except auto_sql.SqlRejected as exc:
        return f"查询被拒绝：{exc}"
    except Exception as exc:  # noqa: BLE001 - 工具失败回给 AI，不让整次执行崩掉
        log.exception("自动化工具执行失败：%s", name)
        return f"工具执行失败：{exc}"


def deliver(task: dict, report_md: str) -> tuple:
    """按任务的投递配置回传报告。返回 (是否成功, 说明)。

    未配置投递接口不算失败——任务仍会本地留档，用户能在执行记录里看到产物。
    """
    conf = task.get("deliver") or {}
    if str(conf.get("type") or "") != "http":
        return False, "未配置投递接口，报告已本地留档"
    url = str(conf.get("url") or "").strip()
    if not url:
        return False, "投递地址为空，报告已本地留档"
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
        ok = 200 <= int(code) < 300
        return ok, f"HTTP {code} {body[:200]}".strip()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(300).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - 读错误正文失败不影响报错
            pass
        return False, f"HTTP {exc.code} {detail}".strip()
    except Exception as exc:  # noqa: BLE001 - 网络类异常统一成一句可读说明
        return False, f"投递失败：{exc}"


def run_task(storage, task: dict, *, trigger: str = "schedule", run_id=None,
             on_step=None, should_stop=None) -> dict:
    """执行一条任务：AI 现场取数 → 产出报告 → 投递 → 全流程留痕。

    返回 {run_id, status, output_md, error, deliver_ok, deliver_msg}。
    run_id 由调用方传入时复用它（界面「立即运行」要先把 id 给前端轮询进度）；
    不传则内部新建。
    on_step(step) 每落一步回调一次；should_stop() 返回 True 时在轮次边界收尾。
    """
    from . import reports
    from .settings_contract import llm_config

    if run_id is None:
        run_id = storage.start_auto_run(task["id"], trigger)
    steps: list = []
    output_md = ""
    error = ""
    status = "failed"
    deliver_ok, deliver_msg = False, ""

    def add_step(title: str, detail: str = "", result: str = "") -> None:
        steps.append({"title": title, "detail": detail, "result": result})
        storage.save_auto_run_steps(run_id, steps)   # 增量落库，前端可轮询进度
        if on_step:
            try:
                on_step(steps[-1])
            except Exception:  # noqa: BLE001 - 回调失败不影响执行
                log.exception("自动化步骤回调失败")

    try:
        # 复用 report 场景的连接与调用参数：自动化任务本质就是生成报告，
        # 用户在「AI 设置」里配好的连接这里直接可用，不必再配一份。
        cfg = llm_config(storage, "report")
        if not str(cfg.get("api_key") or "").strip():
            error = "未配置 AI 模型或密钥，请到设置 → AI 设置填写"
            add_step("准备执行", "", error)
            storage.finish_auto_run(run_id, "failed", steps, "", False, "", error)
            storage.mark_auto_task_run(task["id"], "failed")
            return {"run_id": run_id, "status": "failed", "output_md": "",
                    "error": error, "deliver_ok": False, "deliver_msg": ""}

        db_path = storage.path
        tables = auto_sql.list_tables(db_path)
        add_step("读取数据源", f"本应用数据库 · 共 {len(tables)} 张可查表",
                 "、".join(tables[:15]))

        messages = [
            {"role": "system", "content": _system_prompt(task, tables)},
            {"role": "user", "content": _user_prompt(task)},
        ]
        schemas = _tool_schemas()
        calls = 0
        finished = False
        stopped = False

        for turn in range(MAX_TURNS):
            if should_stop and should_stop():
                stopped = True
                error = "任务已被停止"
                break
            add_step(f"AI 编排（第 {turn + 1} 轮）", "正在分析数据并规划查询", "")
            msg, err = reports.llm_tool_turn(
                messages, cfg, tools=schemas, temperature=0.3, max_tokens=4000)
            if err:
                error = f"AI 调用失败：{err}"
                break
            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                output_md = str(msg.get("content") or "")
                break
            messages.append(msg)
            for tc in tool_calls:
                fn = tc.get("function") or {}
                name = str(fn.get("name") or "")
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                if not isinstance(args, dict):
                    args = {}
                calls += 1
                if name == "finish":
                    output_md = str(args.get("report_md") or "")
                    add_step("生成报告", "AI 提交最终稿", f"{len(output_md)} 字")
                    finished = True
                    break
                result = _dispatch(name, args, db_path)
                add_step(_tool_title(name, args), _tool_detail(name, args),
                         _result_brief(result))
                messages.append({"role": "tool",
                                 "tool_call_id": tc.get("id") or "",
                                 "content": result})
                if calls >= MAX_CALLS:
                    break
            if finished or calls >= MAX_CALLS:
                break

        output_md = output_md[:REPORT_MAX_CHARS]
        if stopped:
            status = "failed"
        elif output_md.strip():
            status = "ok"
        elif not error:
            error = "AI 未产出报告正文"
            add_step("生成报告", "", error)
        if status == "ok":
            ok, msg_text = deliver(task, output_md)
            deliver_ok, deliver_msg = ok, msg_text
            add_step("投递报告", task.get("deliver", {}).get("url") or "（未配置接口）",
                     msg_text)
    except Exception as exc:  # noqa: BLE001 - 任何意外都要留痕，不能静默
        log.exception("自动化任务执行异常 task=%s", task.get("id"))
        error = f"执行异常：{exc}"

    storage.finish_auto_run(run_id, status, steps, output_md,
                            deliver_ok, deliver_msg, error)
    storage.mark_auto_task_run(task["id"], status)
    log.info("自动化任务结束 task=%s run=%s status=%s 步骤=%d 产物=%d字",
             task.get("id"), run_id, status, len(steps), len(output_md))
    return {"run_id": run_id, "status": status, "output_md": output_md,
            "error": error, "deliver_ok": deliver_ok, "deliver_msg": deliver_msg}
