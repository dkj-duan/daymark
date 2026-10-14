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
- `shell_run` 命令先过 `auto_graph.command_reject_reason`（落图 + 执行两道门）：
  递归删档 / 格式化 / 关机 / 改注册表这类危险指令一律拒绝，另有时限与输出截断；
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
import sys
import tempfile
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


def _llm_cfg(storage) -> tuple:
    """auto 场景的 (扁平连接配置, 场景设置)——设置 → 报告与 AI → 自动化 AI。

    temperature >= 0 时覆盖内置值（编排 0.2 / 生成 0.4），-1 = 跟随内置；
    max_tokens 只抬高调用点算出的额度、不压低（与全局「只抬高」口径一致）。
    """
    from .settings_contract import ai_scene_settings, llm_config
    return llm_config(storage, "auto"), ai_scene_settings(storage, "auto")


def _scene_temp(scene: dict, fallback: float) -> float:
    try:
        value = float((scene or {}).get("temperature", -1))
    except (TypeError, ValueError):
        return fallback
    return value if value >= 0 else fallback


def _scene_tokens(scene: dict, want: int) -> int:
    try:
        floor = int((scene or {}).get("max_tokens") or 0)
    except (TypeError, ValueError):
        floor = 0
    return max(int(want), floor)


def _append_persona(system: str, scene: dict) -> str:
    """把「人设追加」接在内置 system 之后；留空只用内置。"""
    extra = str((scene or {}).get("system_extra") or "").strip()
    return system + "\n" + extra if extra else system


_NO_KEY_HINT = ("未配置 AI 模型或密钥，请到「设置 → AI 设置」添加连接，"
                "再到「自动化 AI」选择")


def _schema_digest(db_path: str) -> str:
    """把可查的表与列压成一段文字喂给模型——它据此写 SELECT。

    FTS 影子表（*_fts* / search_index*）有 24 张，纯噪音还把 todos 这类
    常用表挤出上限——模型看不到真表就开始瞎编（真实报错：`FROM commits`）。
    所以先滤噪音再取，且上限放到 80（编译与「AI 帮你写」共用这一份）。
    """
    try:
        tables = auto_sql.list_tables(db_path)
    except Exception as exc:  # noqa: BLE001 - 读不到结构不该让编译直接失败
        log.warning("读取数据库结构失败：%s", exc)
        return "（无法读取数据库结构）"
    real = [name for name in tables
            if "_fts" not in name and not name.startswith("search_index")]
    lines = []
    for name in real[:80]:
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
        "7. 数据必须真实：提示词里要写明只能用上游数据里的事实，查不到就写「无数据」；\n"
        "8. 需要在本机执行命令（构建 / 查询 / 导出）时用 shell_run；多步取数、"
        "格式转换、组合调用这类逻辑写成 script_run 脚本（Python 随应用自带，"
        "JavaScript 需本机 Node）——但**只能写安全可逆的命令与脚本**：递归强制"
        "删档、格式化磁盘、关机重启、改注册表/引导、下载即执行这类危险内容会被"
        "安全策略直接拒绝，整个编译都会失败；\n"
        "9. 要把结果落成文件时**必须显式 UTF-8**：Python 脚本用 "
        "open(..., encoding='utf-8')，PowerShell 用 Set-Content -Encoding UTF8"
        "（不写就会按系统 GBK 落盘，中文全变乱码）。\n\n"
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


def _step(on_step, title: str, status: str) -> None:
    """进度回调：(标题, running|ok|failed)。回调失败不影响编译本身。"""
    log.info("编译步骤 %s → %s", title, status)
    if not on_step:
        return
    try:
        on_step(title, status)
    except Exception:  # noqa: BLE001 - 进度只是展示，绝不让它拖垮编译
        log.exception("自动化编译进度回调失败")


_STEP_CONTEXT = "整理数据源与 Git 项目"
_STEP_COMPILE = "模型正在编排节点图（通常 5~20 秒）"
_STEP_VERIFY = "校验并排布节点图"


def _strip_code_fence(text) -> str:
    """剥掉模型画蛇添足包的 ```json 围栏；没有围栏原样返回。"""
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
        raw = re.sub(r"\s*```\s*$", "", raw).strip()
    return raw


def _parse_json_object(text) -> dict:
    """模型输出 → dict：剥围栏 → 整段 loads → 「Extra data」时取第一个完整对象。"""
    raw_text = _strip_code_fence(text)
    if not raw_text:
        raise ValueError("AI 没有返回内容")
    try:
        value = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        try:
            value, _ = json.JSONDecoder().raw_decode(raw_text)
        except json.JSONDecodeError:
            raise ValueError(str(exc)) from exc
    if not isinstance(value, dict):
        raise ValueError("返回的不是 JSON 对象")
    return value


def _parse_emit_args(text):
    """解析 emit_graph 的 arguments，**容忍模型的画蛇添足**。

    真实失败（2026-10-15）：`json.loads` 报 `Extra data: line 1 column 2726`
    ——第 2725 字符处已经是一个完整合法的图，模型却在后面又追加了说明文字
    或把整段 JSON 重复了一遍。整单判死让用户重试才是浪费：这里用
    `JSONDecoder.raw_decode` 从头逐段取值，**第一个含 nodes 的对象即结果**，
    尾部内容记 warning 放弃；全都没带 nodes 时回落第一个值（保持旧口径，
    由上层报「没有给出有效的流程」）。
    """
    raw_text = _strip_code_fence(text)
    if not raw_text:
        return {}
    decoder = json.JSONDecoder()
    first = None
    pos = 0
    while pos < len(raw_text):
        while pos < len(raw_text) and raw_text[pos].isspace():
            pos += 1          # 拼接对象之间的空白：raw_decode 自己不跳
        if pos >= len(raw_text):
            break
        try:
            value, end = decoder.raw_decode(raw_text, pos)
        except json.JSONDecodeError as exc:
            if first is None and pos == 0:
                raise ValueError(str(exc)) from exc   # 整段都不是 JSON：原样交出去
            log.warning("emit_graph 参数第 %d 字符起无法继续解析（%s），"
                        "保留已解析的部分", pos, exc)
            break
        if first is None:
            first = value
        if isinstance(value, dict) and value.get("nodes"):
            if pos or end < len(raw_text):
                log.warning("emit_graph 参数在图 JSON 之后带了 %d 字符的"
                            "尾部内容，已忽略", len(raw_text) - end)
            return value
        pos = end
    if first is None:
        raise ValueError("参数为空或不是 JSON")
    return first


def compile_graph(storage, goal: str, *, name: str = "",
                  on_step=None) -> dict:
    """把一句自然语言需求编译成节点图。

    返回 {"graph": {...}, "notes": "...", "error": ""}；error 非空即失败，
    此时 graph 为空 dict。**不落库**——先给用户看，确认或改完再保存。
    on_step(title, status) 每个阶段开始/结束时回调，给界面画进度用。
    """
    from . import reports

    text = str(goal or "").strip()
    if not text:
        return {"graph": {}, "notes": "", "error": "请先描述你想要的任务"}

    cfg, scene = _llm_cfg(storage)
    if not str(cfg.get("api_key") or "").strip():
        return {"graph": {}, "notes": "", "error": _NO_KEY_HINT}

    _step(on_step, _STEP_CONTEXT, "running")
    system = _compile_system_prompt(_schema_digest(storage.path),
                                    _project_digest(storage))
    _step(on_step, _STEP_CONTEXT, "ok")
    messages = [
        {"role": "system", "content": _append_persona(system, scene)},
        {"role": "user",
         "content": f"任务名称：{name or '（未命名）'}\n我的需求：{text}"},
    ]

    _step(on_step, _STEP_COMPILE, "running")
    msg, err = reports.llm_tool_turn(
        messages, cfg, tools=[_emit_graph_tool()],
        temperature=_scene_temp(scene, COMPILE_TEMPERATURE),
        max_tokens=_scene_tokens(scene, COMPILE_MAX_TOKENS))

    def _compile_failed(error: str) -> dict:
        _step(on_step, _STEP_COMPILE, "failed")
        return {"graph": {}, "notes": "", "error": error}

    if err:
        return _compile_failed(f"AI 调用失败：{err}")

    raw = None
    for call in (msg or {}).get("tool_calls") or []:
        fn = call.get("function") or {}
        if str(fn.get("name") or "") != "emit_graph":
            continue
        try:
            raw = _parse_emit_args(fn.get("arguments") or "")
        except ValueError as exc:
            return _compile_failed(f"AI 返回的编排结果不是合法 JSON：{exc}")
        break
    if not isinstance(raw, dict) or not raw.get("nodes"):
        return _compile_failed("AI 没有给出有效的流程，把需求说得更具体一些再试")
    _step(on_step, _STEP_COMPILE, "ok")

    _step(on_step, _STEP_VERIFY, "running")
    try:
        graph = auto_graph.normalize({"nodes": raw.get("nodes"),
                                      "edges": raw.get("edges")})
    except auto_graph.GraphInvalid as exc:
        _step(on_step, _STEP_VERIFY, "failed")
        return {"graph": {}, "notes": "",
                "error": f"AI 编排的流程不合法：{exc}"}

    _step(on_step, _STEP_VERIFY, "ok")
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


# Windows 控制台默认 GBK（chcp 936），纯 utf-8 解中文输出会整段乱码
_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _decode_cmd_output(data) -> str:
    raw = data or b""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("gbk", "replace")


def _resolve_cwd(raw) -> str:
    """工作目录统一校验：相对路径按仓库根解析 + 凭据目录拒用 + 必须存在。"""
    cwd = _resolve_path(raw) or _ROOT
    if auto_graph.path_is_sensitive(cwd):
        raise RuntimeError(f"出于安全考虑，不用凭据类路径作工作目录：{cwd}")
    if not os.path.isdir(cwd):
        raise RuntimeError(f"工作目录不存在：{cwd}")
    return cwd


def _proc_text(proc, *, limit: int, label: str = "命令") -> str:
    """子进程出口统一收口：解码 → 退出码判错 → 输出兜底 → 截断。"""
    stdout = _decode_cmd_output(proc.stdout)
    stderr = _decode_cmd_output(proc.stderr)
    log.info("%s结束 退出码=%s stdout=%d字 stderr=%d字",
             label, proc.returncode, len(stdout), len(stderr))
    if proc.returncode != 0:
        detail = (stderr or stdout).strip()[-500:] or "（无输出）"
        raise RuntimeError(f"{label}退出码 {proc.returncode}：{detail}")
    text = stdout.strip() or stderr.strip()   # 有的工具把结果写 stderr
    if not text:
        return f"（{label}执行成功，无输出）"
    return text[:limit]


def _stdin_payload(inputs) -> str:
    """上游节点的产出 → 本节点的标准输入（用户写 `$in = [Console]::In.ReadToEnd()`
    这类命令就是要接上游数据）；没有上游返回空串，调用方给 stdin=DEVNULL 立即 EOF。"""
    return _join_inputs(inputs or [])


def _exec_shell(node: dict, inputs: list | None = None) -> str:
    """执行一条本地命令。上游产出经 **stdin** 喂入（没有上游 = DEVNULL 立即 EOF，
    绝不继承控制台 stdin 干等——真实卡死：`[Console]::In.ReadToEnd()` 等到天荒地老）。
    危险判定在落图（normalize）已过一道，这里是执行边界兜底。"""
    params = node.get("params") or {}
    command = str(params.get("command") or "").strip()
    if not command:
        raise RuntimeError("没有填写命令")
    reason = auto_graph.command_reject_reason(command)
    if reason:
        raise RuntimeError(f"出于安全考虑，拒绝执行：{reason}")
    cwd = _resolve_cwd(params.get("cwd"))
    timeout = max(1, min(int(params.get("timeout_sec") or 30), 300))
    limit = int(params.get("max_chars") or 8000)
    payload = _stdin_payload(inputs)
    # Windows：先 chcp 65001 再跑命令。上游产出是以 UTF-8 写进 stdin 的，
    # 而 PowerShell 5.1 的 [Console]::In 默认按 OEM 代码页（中文机 936/GBK）
    # 解码——不切代码页就会把「开发日志」读成「寮€鍙戞棩蹇?（真实报错）。
    effective = f"chcp 65001>nul & {command}" if os.name == "nt" else command
    log.info("命令开始 timeout=%ss stdin=%d字 cwd=%s cmd=%s",
             timeout, len(payload), cwd, command.replace("\n", " ")[:240])
    started = time.time()
    try:
        proc = subprocess.run(
            effective, shell=True, cwd=cwd, capture_output=True, timeout=timeout,
            input=payload.encode("utf-8") if payload else None,
            stdin=None if payload else subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW)   # 桌面端别闪黑窗
    except subprocess.TimeoutExpired:
        # shell=True 超时杀的是 cmd 外壳，孙进程可能残留——这是已知取舍：
        # 换 CreateJobObject 代价大，先靠超时 + 输出截断兜住主路径
        raise RuntimeError(f"命令超过 {timeout:g} 秒未完成，已终止") from None
    except OSError as exc:
        raise RuntimeError(f"命令无法执行：{exc}") from None
    log.info("命令返回 耗时=%dms 退出码=%s",
             int((time.time() - started) * 1000), proc.returncode)
    return _proc_text(proc, limit=limit)


def _exec_script(node: dict, inputs: list | None = None) -> str:
    """执行一段脚本（Python 随应用自带 / JavaScript 走 Node）。

    上游产出经 **stdin** 喂入（没有上游 = DEVNULL 立即 EOF，脚本里
    `sys.stdin.read()` 拿到空串而不是死等）。危险检查对**脚本全文**生效，
    与 shell_run 同一张规则表、同样两道门（落图 normalize + 执行边界）。
    """
    params = node.get("params") or {}
    language = str(params.get("language") or "python")
    script = str(params.get("script") or "").strip()
    if not script:
        raise RuntimeError("没有填写脚本")
    reason = auto_graph.command_reject_reason(script)
    if reason:
        raise RuntimeError(f"出于安全考虑，拒绝执行：{reason}")
    cwd = _resolve_cwd(params.get("cwd"))
    timeout = max(1, min(int(params.get("timeout_sec") or 30), 300))
    limit = int(params.get("max_chars") or 8000)

    if language == "javascript":
        argv0, suffix = "node", ".js"
    else:
        argv0, suffix = sys.executable, ".py"
    payload = _stdin_payload(inputs)
    log.info("脚本开始 lang=%s timeout=%ss stdin=%d字 cwd=%s 开头=%s",
             language, timeout, len(payload), cwd,
             script.replace("\n", " ")[:200])
    script_path = ""
    try:
        # 写临时文件再跑：绕开 Windows 命令行长度/引号问题，脚本里随便换行
        with tempfile.NamedTemporaryFile(
                "w", suffix=suffix, encoding="utf-8", delete=False) as handle:
            handle.write(script)
            script_path = handle.name
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        started = time.time()
        try:
            proc = subprocess.run(
                [argv0, script_path], cwd=cwd, capture_output=True,
                timeout=timeout, env=env,
                input=payload.encode("utf-8") if payload else None,
                stdin=None if payload else subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW)
        except FileNotFoundError:
            if language == "javascript":
                raise RuntimeError(
                    "找不到 node 命令，请安装 Node.js 并加入 PATH，"
                    "或改用 Python 脚本") from None
            raise RuntimeError(f"找不到脚本解释器：{argv0}") from None
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"脚本超过 {timeout:g} 秒未完成，已终止") from None
        except OSError as exc:
            raise RuntimeError(f"脚本无法执行：{exc}") from None
        log.info("脚本返回 耗时=%dms 退出码=%s",
                 int((time.time() - started) * 1000), proc.returncode)
        return _proc_text(proc, limit=limit, label="脚本")
    finally:
        if script_path:
            try:
                os.unlink(script_path)
            except OSError:
                log.debug("临时脚本清理失败：%s", script_path)


# ==================== 生成节点 ====================


def _tokens_for(chars: int) -> int:
    """按目标字符数反推 max_tokens（中文约 1.5 字/token），并夹住上下限。"""
    return max(512, min(16000, int(max(1, chars) / 1.5)))


def _exec_ai_generate(node: dict, inputs: list, cfg: dict, scene: dict | None = None) -> str:
    from . import reports

    params = node.get("params") or {}
    prompt = str(params.get("prompt") or "").strip()
    if not prompt:
        raise RuntimeError("没有填写生成要求")
    limit = int(params.get("max_chars") or 6000)

    data = "\n\n".join(t for t in (str(x or "") for x in inputs) if t.strip())
    now = datetime.now()
    system = _append_persona(
        "你是自动化任务里的内容生成节点。按「生成要求」处理「上游数据」，"
        "直接输出结果本身——不要寒暄、不要解释你在做什么、不要复述要求。\n"
        "数据必须真实：只能用上游数据里出现的事实与数字，查不到就如实写「无数据」，"
        "绝对不要编造。\n"
        f"当前时间：{now.strftime('%Y-%m-%d %H:%M')}（{now.strftime('%A')}）",
        scene or {})
    user = (f"生成要求：\n{prompt}\n\n"
            f"上游数据：\n{data if data.strip() else '（上游没有提供数据）'}")
    text, err = reports.llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        cfg, temperature=_scene_temp(scene or {}, NODE_TEMPERATURE),
        max_tokens=_scene_tokens(scene or {}, _tokens_for(limit)))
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
    log.info("投递开始 %s %s（%d字产物）", method, url, len(report_md or ""))
    try:
        with urllib.request.urlopen(req, timeout=DELIVER_TIMEOUT_S) as resp:
            code = getattr(resp, "status", 200)
            body = resp.read(500).decode("utf-8", "replace")
        log.info("投递成功 HTTP %s", code)
        return 200 <= int(code) < 300, f"HTTP {code} {body[:200]}".strip()
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            detail = exc.read(300).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001 - 读错误正文失败不影响报错
            pass
        log.warning("投递失败 HTTP %s", exc.code)
        return False, f"HTTP {exc.code} {detail}".strip()
    except Exception as exc:  # noqa: BLE001 - 网络类异常统一成一句可读说明
        log.warning("投递失败：%s", exc)
        return False, f"投递失败：{exc}"


# ==================== 执行：节点图 → 结果 ====================


def _brief(text, limit: int = 300) -> str:
    raw = str(text or "")
    if len(raw) <= limit:
        return raw
    return raw[:limit] + f"…（共 {len(raw)} 字符）"


def _join_inputs(inputs: list) -> str:
    return "\n\n".join(t for t in (str(x or "") for x in inputs) if t.strip())


def _node_brief(node: dict) -> str:
    """控制台日志里的参数摘要——命令/SQL/脚本开头，一眼看出卡在哪条。"""
    p = node.get("params") or {}
    kind = node.get("type")
    if kind == "shell_run":
        cmd = str(p.get("command") or "").replace("\n", " ")
        return (f" 命令={cmd[:180]!r} cwd={p.get('cwd') or '.'}"
                f" 超时={p.get('timeout_sec', 30)}s")
    if kind == "script_run":
        body = str(p.get("script") or "").replace("\n", " ")
        return (f" 语言={p.get('language', 'python')}"
                f" 超时={p.get('timeout_sec', 30)}s 脚本={body[:160]!r}")
    if kind == "local_fetch":
        source = p.get("source") or "git"
        if source == "sqlite":
            return f" 来源=sqlite SQL={str(p.get('sql') or '')[:160]!r}"
        if source == "file":
            return f" 来源=file 路径={p.get('path') or ''!r}"
        return (f" 来源=git 路径={p.get('path') or ''!r}"
                f" 范围={p.get('since') or ''}")
    if kind == "ai_generate":
        return f" 要求={str(p.get('prompt') or '')[:120]!r}"
    return ""


def _retry_limit(node: dict) -> int:
    """节点重试次数：显式 retry 优先（0-3）；缺字段时 AI 节点默认 1 次
    （网络抖动最常见），命令/脚本默认 0（非零退出码是确定性失败，重试白等）。"""
    raw = (node.get("params") or {}).get("retry")
    if raw is not None and str(raw).strip() != "":
        try:
            return max(0, min(int(float(raw)), 3))
        except (TypeError, ValueError):
            pass
    return 1 if node.get("type") == "ai_generate" else 0


def execute_graph(storage, graph, *, on_step=None, should_stop=None,
                  stop_at=None, cached_outputs=None) -> dict:
    """按拓扑序执行一张已规范化的图，**不落库**。

    正式留痕（run_task）与节点单步调试（/api/auto/run-node）共用这一份：
    stop_at=只跑到指定节点，且只执行它的上游闭包（调试「这一格到底行不行」）；
    cached_outputs=续跑：这些节点的产出上次已经算出来，直接复用不再执行。
    on_step(steps) 每次步骤变化后回调（live 列表，末条就是刚变化的那步）。
    返回 {status, error, steps, outputs, output}。
    """
    cached = dict(cached_outputs or {})
    order = auto_graph.topo_order(graph)
    upstream = auto_graph.upstream_map(graph)
    by_id = {node["id"]: node for node in graph["nodes"]}
    if stop_at:
        if stop_at not in by_id:
            return {"status": "failed", "error": f"节点不存在：{stop_at}",
                    "steps": [], "outputs": {}, "output": ""}
        needed, stack = set(), [stop_at]
        while stack:
            nid = stack.pop()
            if nid in needed:
                continue
            needed.add(nid)
            stack.extend(upstream.get(nid, []))
        order = [nid for nid in order if nid in needed]

    log.info("执行开始：共 %d 个节点%s 顺序=%s",
             len(order),
             f"（只跑到 {stop_at} 及其上游）" if stop_at else "",
             " → ".join(order) or "（空）")

    steps: list = []
    outputs: dict = {}
    error = ""
    cfg = None
    scene = None

    def touch(**fields) -> None:
        """带 node_id 时就地更新该节点那条——先落 running 让界面看到「正在跑谁」，
        跑完改写成 ok/failed，时间线上一个节点只占一行。"""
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
        if on_step:
            try:
                on_step(steps)
            except Exception:  # noqa: BLE001 - 回调失败不影响执行
                log.exception("自动化步骤回调失败")

    for node_id in order:
        if should_stop and should_stop():
            error = "任务已被停止"
            log.warning("执行被停止（should_stop）于节点 %s 之前", node_id)
            break
        node = by_id[node_id]
        if cached.get(node_id):
            # 续跑：这一格的产出上次已经算出来，直接复用（不重复烧钱/耗时）
            outputs[node_id] = cached[node_id]
            log.info("节点复用上次产出 id=%s title=%s 产出=%d字",
                     node_id, node["title"], len(str(cached[node_id])))
            touch(node_id=node_id, type=node["type"], title=node["title"],
                  status="ok", detail="续跑：复用上次运行的产出",
                  result=_brief(cached[node_id]), ms=0)
            continue
        inputs = [outputs[u] for u in upstream.get(node_id, []) if outputs.get(u)]
        retries = _retry_limit(node)
        started = time.time()
        log.info("节点开始 [%s] id=%s title=%s 上游=%d条/%d字 重试=%d%s",
                 node["type"], node_id, node["title"], len(inputs),
                 len(_join_inputs(inputs)), retries, _node_brief(node))
        touch(node_id=node_id, type=node["type"], title=node["title"],
              status="running", detail=_brief(_join_inputs(inputs)))
        try:
            # 配置类检查放重试之外：没配 Key 是确定性失败，重试没意义还会
            # 把「去哪配」（_NO_KEY_HINT）的提示换成模型的裸报错
            if node["type"] == "ai_generate" and cfg is None:
                cfg, scene = _llm_cfg(storage)
                if not str(cfg.get("api_key") or "").strip():
                    raise RuntimeError(_NO_KEY_HINT)
            produced = ""
            for attempt in range(retries + 1):
                try:
                    if node["type"] == "ai_generate":
                        if attempt == 0:
                            log.info("节点 %s 调用模型生成（temperature=%s）…",
                                     node_id, _scene_temp(scene, NODE_TEMPERATURE))
                        produced = _exec_ai_generate(node, inputs, cfg, scene)
                    elif node["type"] == "shell_run":
                        produced = _exec_shell(node, inputs)
                    elif node["type"] == "script_run":
                        produced = _exec_script(node, inputs)
                    else:
                        produced = _exec_local_fetch(node, storage, inputs)
                    break
                except Exception as exc:
                    if attempt >= retries:
                        raise
                    log.warning("节点 %s 第 %d/%d 次尝试失败，将重试：%s",
                                node_id, attempt + 1, retries + 1, exc)
                    time.sleep(min(1.0 + attempt, 3.0))
            produced = str(produced or "")[:NODE_OUTPUT_MAX]
            outputs[node_id] = produced
            ms = int((time.time() - started) * 1000)
            log.info("节点完成 [%s] id=%s title=%s 耗时=%dms 产出=%d字",
                     node["type"], node_id, node["title"], ms, len(produced))
            touch(node_id=node_id, type=node["type"], title=node["title"],
                  status="ok", detail=_brief(_join_inputs(inputs)),
                  result=_brief(produced), ms=ms)
        except Exception as exc:  # noqa: BLE001 - 单节点失败即中止，但要留痕
            log.exception("节点失败 [%s] id=%s title=%s", node["type"],
                          node_id, node["title"])
            touch(node_id=node_id, type=node["type"], title=node["title"],
                  status="failed", detail=_brief(_join_inputs(inputs)),
                  error=str(exc),
                  ms=int((time.time() - started) * 1000))
            error = f"节点「{node['title']}」执行失败：{exc}"
            break

    output_md = ""
    if not error:
        # 终点取拓扑序最后一个有产出的节点：多分支时它就是最后收敛的那个
        for node_id in reversed(order):
            if outputs.get(node_id):
                output_md = outputs[node_id]
                break
        output_md = output_md[:REPORT_MAX_CHARS]
    status = "ok" if (not error and output_md.strip()) else "failed"
    if not error and not output_md.strip():
        error = "流程跑完了，但没有产出任何内容"
        touch(title="检查产出", status="failed", error=error)
    log.info("执行结束：status=%s 产出=%d字%s",
             status, len(output_md), f" error={error}" if error else "")
    return {"status": status, "error": error, "steps": steps,
            "outputs": outputs, "output": output_md}


def generate_node_params(storage, type_key: str, hint: str, current=None,
                         upstream=None, goal: str = "") -> dict:
    """「AI 帮你写」：一句话 → 该类型节点的参数（节点弹窗里调用）。

    上级节点（upstream）的类型/名称/参数会进提示词——连上线之后模型才知道
    数据从哪来、上级卡片是干嘛的（用户明确要求）。
    返回 {"params": {...}} 或 {"error": "..."}；参数经 clean_params 归一，
    越界/未知键进不了库。
    """
    from . import reports

    spec = auto_graph.NODE_TYPES.get(str(type_key or ""))
    if not spec:
        return {"params": {}, "error": f"未知的节点类型：{type_key}"}
    text = str(hint or "").strip()
    if not text:
        return {"params": {}, "error": "请先用一句话描述这个节点要做什么"}
    cfg, scene = _llm_cfg(storage)
    if not str(cfg.get("api_key") or "").strip():
        return {"params": {}, "error": _NO_KEY_HINT}

    field_lines = []
    for f in spec["fields"]:
        bits = [f"- {f['key']}（{f['label']}，{f['type']}"]
        if f.get("options"):
            bits.append("，取值：" + "/".join(o["value"] for o in f["options"]))
        if f.get("required"):
            bits.append("，必填")
        if f.get("placeholder"):
            bits.append(f"，示例 {f['placeholder']}")
        if f.get("help"):
            bits.append(f"，{f['help']}")
        field_lines.append("".join(bits) + "）")

    up_lines = []
    for u in (upstream or [])[:8]:
        if not isinstance(u, dict):
            continue
        u_spec = auto_graph.NODE_TYPES.get(str(u.get("type") or "")) or {}
        label = u_spec.get("label") or u.get("type") or ""
        u_params = u.get("params") if isinstance(u.get("params"), dict) else {}
        up_lines.append(f"- {u.get('title') or label}（{label}）："
                        + _brief(json.dumps(u_params, ensure_ascii=False), 240))

    # 取数节点必须拿到**真实**的表结构与已配置 Git 项目——不给上下文模型就
    # 瞎编（真实报错：生成 `FROM commits`，库里根本没这张表；path 留空直接
    # 「没有填写路径」）。与 compile_graph 的编译提示词同一份摘要。
    context = ""
    if str(type_key) == "local_fetch":
        context = (
            "\n本项目数据库可用表（source=sqlite 时 SQL 只能查这些表，"
            "列名以这里为准，不许臆造表名）：\n"
            + _schema_digest(storage.path) + "\n"
            "已配置的 Git 项目（source=git 时 path 必须用下面的真实路径，"
            "没有就别硬填——留空执行会直接失败）：\n"
            + (_project_digest(storage) or "（一台都没有配置）") + "\n"
        )

    system = (
        "你是自动化任务的节点参数生成器。用户用一句话描述需求，你为指定类型的"
        "节点生成参数。只输出一个 JSON 对象（键=字段名），不要解释、不要代码围栏。\n"
        f"节点类型：{spec['label']}（{spec['desc']}）\n"
        "字段：\n" + "\n".join(field_lines) + "\n"
        + context +
        "要求：\n"
        "1. 必填字段都要给**具体值**，绝不留空字符串——空路径/空 SQL 执行会直接失败；\n"
        "2. 涉及路径/仓库/表名时只用上面上下文里出现的真实值，不许编造；\n"
        "3. 命令与脚本只能是安全可逆的（删除系统文件/格式化/关机等会被拒绝）；\n"
        "4. 要把结果写进文件时必须显式 UTF-8——Python 用 "
        "open(..., encoding='utf-8')，PowerShell 用 Set-Content -Encoding UTF8"
        "（否则按系统 GBK 落盘，中文变乱码）。\n"
        + (f"\n任务目标：{str(goal)[:400]}\n" if str(goal or "").strip() else "")
        + ("\n上级节点（数据从它们来，先理解它们是干嘛的）：\n" + "\n".join(up_lines)
           if up_lines else "")
    )
    user = (f"当前参数："
            f"{json.dumps(current if isinstance(current, dict) else {}, ensure_ascii=False)}\n"
            f"我的需求：{text}")
    out, err = reports.llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        cfg, temperature=0.3, max_tokens=_scene_tokens(scene, 2000),
        json_mode=True)
    if err:
        return {"params": {}, "error": f"AI 调用失败：{err}"}
    try:
        raw = _parse_json_object(out)
    except ValueError as exc:
        return {"params": {}, "error": f"AI 返回的参数不是合法 JSON：{exc}"}
    try:
        return {"params": auto_graph.clean_params(type_key, raw)}
    except auto_graph.GraphInvalid as exc:
        return {"params": {}, "error": f"参数不合法：{exc}"}


def run_task(storage, task: dict, *, trigger: str = "schedule", run_id=None,
             on_step=None, should_stop=None, resume_run_id=None) -> dict:
    """按任务的节点图执行一次，逐节点留痕（执行核心在 execute_graph）。

    返回 {run_id, status, output_md, error, deliver_ok, deliver_msg}。
    run_id 由调用方传入时复用它（界面「立即运行」要先把 id 给前端轮询进度）；
    不传则内部新建。on_step(step) 每完成一个节点回调一次；should_stop() 返回
    True 时在当前节点边界收尾。resume_run_id：从那次执行的产出缓存续跑
    （已算过的节点直接复用，不重新烧钱）。
    """
    if run_id is None:
        run_id = storage.start_auto_run(task["id"], trigger)
    log.info("任务执行开始 task=%s「%s」 run=%s trigger=%s%s",
             task.get("id"), task.get("name"), run_id, trigger,
             f" 续跑自 run#{resume_run_id}" if resume_run_id else "")
    steps: list = []
    status = "failed"
    error = ""
    output_md = ""
    deliver_ok, deliver_msg = False, ""

    def persist(live_steps) -> None:
        """execute_graph 每步变化：先增量落库（前端轮询看实时进度），
        再把刚变化的那条（live 末条）转发给调用方的 on_step(step)。"""
        steps[:] = live_steps
        storage.save_auto_run_steps(run_id, steps)
        if on_step and steps:
            try:
                on_step(steps[-1])
            except Exception:  # noqa: BLE001 - 回调失败不影响执行
                log.exception("自动化步骤回调失败")

    def wrap_up() -> dict:
        storage.finish_auto_run(run_id, status, steps, output_md,
                                deliver_ok, deliver_msg, error)
        storage.mark_auto_task_run(task["id"], status)
        log.info("自动化任务结束 task=%s run=%s status=%s 节点=%d 产物=%d字",
                 task.get("id"), run_id, status, len(steps), len(output_md))
        return {"run_id": run_id, "status": status, "output_md": output_md,
                "error": error, "deliver_ok": deliver_ok,
                "deliver_msg": deliver_msg}

    try:
        graph = auto_graph.normalize(task.get("graph") or {})
    except auto_graph.GraphInvalid as exc:
        error = f"任务流程不合法：{exc}"
        step = {"node_id": "", "type": "", "title": "检查流程", "status": "failed",
                "detail": "", "result": "", "error": error, "ms": 0}
        steps.append(step)
        storage.save_auto_run_steps(run_id, steps)
        if on_step:
            try:
                on_step(step)
            except Exception:  # noqa: BLE001 - 回调失败不影响执行
                log.exception("自动化步骤回调失败")
        return wrap_up()

    cached = {}
    if resume_run_id:
        try:
            cached = storage.get_auto_run_outputs(resume_run_id) or {}
        except Exception:  # noqa: BLE001 - 取不到缓存就退化成整跑
            log.exception("读取续跑缓存失败 run=%s", resume_run_id)
        log.info("续跑：复用 run#%s 的 %d 个节点产出", resume_run_id, len(cached))

    outcome = execute_graph(storage, graph, on_step=persist,
                            should_stop=should_stop, cached_outputs=cached)
    steps[:] = outcome["steps"]
    status = outcome["status"]
    error = outcome["error"]
    output_md = outcome["output"]

    # 落产出缓存：失败续跑复用上游产出全靠它（失败时也要落，下次才续得上）
    try:
        storage.save_auto_run_outputs(run_id, outcome["outputs"])
    except Exception:  # noqa: BLE001 - 缓存失败不该影响本次结果
        log.exception("落节点产出缓存失败 run=%s", run_id)

    if status == "ok":
        ok, msg_text = deliver(task, output_md)
        deliver_ok, deliver_msg = ok, msg_text

    return wrap_up()
