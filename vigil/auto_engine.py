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
- 文件/Git 路径统一过 `auto_graph.path_reject_reason`（唯一闸门）：私钥、`.env`、
  凭据目录一律拒读（编译期由模型填路径、执行期无人值守，只靠「用户会看一眼」
  不够）；**日迹数据目录（根及内部）拒读写**——库里存着 LLM Key / SMTP
  密码（DPAPI 加密，但同一 Windows 用户下的进程仍可解），read_file 读出
  vigil.db 再解开就是随 ai_generate 把密钥发给模型厂商，
  save_file 能覆盖库文件/笔记附件/备份。项目工作目录、其它用户目录不拦
  （取数、写产出是自动化的正当能力）。数据目录集合的解析见 `_guard_dirs`；
- 已知残余风险：`shell_run` / `script_run` 无法沙箱化，命令/脚本仍能读写
  数据目录——危险命令闸门挡得住破坏类操作，挡不住 `type vigil.db` 这类读取；
- `shell_run` 命令先过 `auto_graph.command_reject_reason`（落图 + 执行两道门）：
  递归删档 / 格式化 / 关机 / 改注册表这类危险指令一律拒绝，另有时限与输出截断；
- 节点产出、步骤文本都有长度上限，防单行撑爆数据库。

## 依赖方向

`reports`（LLM 调用）+ `auto_sql`（只读查询）+ `auto_graph`（图模型）+
`storage`（留痕）。不反向引用 `api/`。
"""
from __future__ import annotations

import concurrent.futures
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from shutil import which
from urllib.parse import urlencode
from datetime import datetime

from . import auto_graph, auto_sql, auto_tools
from .context_budget import estimate_tokens, fit_history, summary_block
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
MEMORY_MAX_CHARS = 8000       # 「参考上次产出」注入提示词的截断长度
CONDITION_DATA_MAX = 4000     # 条件判断拿到上游数据的截断长度

# 子进程一律「戴帽」：打包版是无控制台的 GUI 进程，spawn git / cmd / python / node
# 这类控制台程序时不带 CREATE_NO_WINDOW，Windows 就给每一个新分配控制台黑窗
# （定时任务无人值守时尤其明显——用户看到的是「到点就弹黑框」）。
_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0

# AI 自愈：只服务「确定性失败」的节点——SQL 写错表、路径拼错、命令退出码非零、
# 接口地址拼错。ai_generate / condition 的失败多是网络或配置，参数没修的价值。
REPAIRABLE_TYPES = ("local_fetch", "shell_run", "script_run", "http_fetch", "ssh_exec")
MAX_REPAIRS_PER_RUN = 3       # 单次运行的自愈总预算，防长链路烧钱

# 「AI 查证」工具模式（ai_generate with_tools=on）：只读三件套，次数/轮次有上限
AI_TOOL_CALLS_MAX = 24        # 单节点最多工具调用次数（可在「AI 设置」自定义）
AI_TOOL_TURNS_MAX = 12        # 模型↔工具最多往复轮次（可在「AI 设置」自定义）
TOOL_RESULT_MAX = 4000        # 单次工具结果截断，防撑爆上下文

# 取数的「空结果」标记：skip_empty=skip 时命中即整次运行标记 skipped
_EMPTY_FETCH_RESULTS = frozenset({
    "", "（查询无结果）", "（该时间范围内没有提交记录）",
})

# 「7d / 2w / 12h / 3m」→ git 认识的自然语言
_SINCE_UNITS = {"h": "hours", "d": "days", "w": "weeks", "m": "months"}
_RE_SINCE = re.compile(r"^(\d+)\s*([hdwm])$", re.IGNORECASE)


# ==================== 编译：自然语言 → 节点图 ====================


def _llm_cfg(storage) -> tuple:
    """auto 场景的 (扁平连接配置, 场景设置)——设置 → 报告与 AI → 自动化 AI。

    temperature >= 0 时覆盖内置值（编排 0.2 / 生成 0.4），-1 = 跟随内置；
    max_tokens 只抬高调用点算出的额度、不压低（与全局「只抬高」口径一致）；
    timeout_sec > 0 时按场景覆盖全局请求超时——对话编排一次深度思考实测要
    117~164 秒，全局默认 60s 会在模型还在想的时候把连接掐掉。
    """
    from .settings_contract import ai_scene_settings, llm_config
    cfg = llm_config(storage, "auto")
    scene = ai_scene_settings(storage, "auto")
    try:
        timeout = int(scene.get("timeout_sec") or 0)
    except (TypeError, ValueError):
        timeout = 0
    if timeout > 0:
        cfg["timeout_sec"] = timeout
    return cfg, scene


def limit_of(scene: dict | None, key: str, default: int) -> int:
    """自动化 AI 的一个可调上限；**0 = 用内置 default**（与自动化引擎默认值同一口径，
    真源在 `settings_contract.int_limit`）：默认行为要和没有这些设置时完全一致。
    """
    from .settings_contract import int_limit
    return int_limit(scene, key, default)


# 画布/落图数量闸的设置硬顶：上限放得宽（用户点单「别怕 token」），留硬顶
# 只为防误填天文数字把执行与提示词拖死
HARD_MAX_NODES = 200
HARD_MAX_EDGES = 400


def graph_limits(storage) -> tuple:
    """节点/连线数量闸（设置「自动化 AI → 超时与上限」，0 = 内置 30/60）。

    只给「新图落库」那一侧的 `auto_graph.normalize(..., limits)`——存量图在
    执行、载入、作为改图底稿时不查数量（事后把上限调小，不该让已保存的
    任务跑不动；见 auto_graph.NO_LIMIT）。"""
    scene = (storage.get_setting("ai", {}) or {}).get("auto") or {}
    return (min(limit_of(scene, "max_nodes", auto_graph.MAX_NODES), HARD_MAX_NODES),
            min(limit_of(scene, "max_edges", auto_graph.MAX_EDGES), HARD_MAX_EDGES))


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



def _step(on_step, title: str, status: str) -> None:
    """进度回调：(标题, running|ok|failed)。回调失败不影响编译本身。"""
    log.info("编译步骤 %s → %s", title, status)
    if not on_step:
        return
    try:
        on_step(title, status)
    except Exception:  # noqa: BLE001 - 进度只是展示，绝不让它拖垮编译
        log.exception("自动化编译进度回调失败")


from .auto_executors import (  # noqa: E402, F401
    _CREATE_NO_WINDOW,
    _RE_SINCE,
    _ROOT,
    _SINCE_UNITS,
    DELIVER_TIMEOUT_S,
    FILE_MAX_BYTES,
    GIT_MAX_COMMITS,
    GIT_TIMEOUT_S,
    NODE_OUTPUT_MAX,
    _decode_cmd_output,
    _exec_append_note,
    _exec_create_todo,
    _exec_http,
    _exec_local_fetch,
    _exec_notify,
    _exec_save_file,
    _exec_script,
    _exec_shell,
    _exec_ssh,
    _exec_write_inbox,
    _format_rows,
    _guard_dirs,
    _join_inputs,
    _proc_text,
    _python_executable,
    _read_git_log,
    _read_text_file,
    _resolve_cwd,
    _resolve_path,
    _since_to_git,
    _stdin_payload,
    deliver,
)
from .auto_compile import (  # noqa: E402, F401
    _STEP_COMPILE,
    _STEP_CONTEXT,
    _STEP_DRYRUN,
    _STEP_VERIFY,
    COMPILE_MAX_TOKENS,
    COMPILE_TEMPERATURE,
    FLOW_CHAT_CONTENT_MAX,
    FLOW_CHAT_MAX_HISTORY,
    FLOW_CHAT_NUDGE,
    FLOW_CHAT_TURNS_MAX,
    _GO_RE,
    _NO_KEY_HINT,
    _auto_layout,
    _compile_self_heal,
    _compile_system_prompt,
    _emit_graph_tool,
    _flow_chat_system_prompt,
    _is_go_signal,
    _model_graph,
    _model_params,
    _parse_emit_args,
    _parse_json_object,
    _project_digest,
    _retain_headers,
    _restore_graph_headers,
    _schema_digest,
    _strip_code_fence,
    compile_graph,
    flow_chat_turn,
    generate_node_params,
    repair_node_params,
)

# ==================== 生成节点 ====================


def _tokens_for(chars: int) -> int:
    """按目标字符数反推 max_tokens（中文约 1.5 字/token），并夹住上下限。"""
    return max(512, min(16000, int(max(1, chars) / 1.5)))


def _exec_ai_generate(node: dict, inputs: list, cfg: dict,
                      scene: dict | None = None, memories: dict | None = None,
                      storage=None, outputs: dict | None = None,
                      usage_out: dict | None = None) -> str:
    from . import reports

    params = node.get("params") or {}
    upstream_text = _join_inputs(inputs)
    prompt = auto_tools.render_templates(
        str(params.get("prompt") or "").strip(),
        outputs=outputs, upstream=upstream_text)
    if not prompt:
        raise RuntimeError("没有填写生成要求")
    limit = int(params.get("max_chars") or 6000)
    memories = memories if isinstance(memories, dict) else {}

    data = "\n\n".join(t for t in (str(x or "") for x in inputs) if t.strip())
    # 「参考上次产出」：本任务上一次（last）或指定任务（other）最近一次成功运行
    # 的产出附进提示词，让周报能做「对比上周 / 基于日报写周报」这类增量总结
    memory_text = ""
    memory_mode = str(params.get("memory") or "off")
    if memory_mode == "last":
        memory_text = str(memories.get("last") or "")
    elif memory_mode == "other":
        by_node = memories.get("external_by_node") or {}
        nid = str(node.get("id") or "")
        memory_text = str(by_node.get(nid) if nid in by_node else (memories.get("external") or ""))
    prev_block = ""
    if memory_text.strip():
        prev_block = ("\n\n参考产出（供对比或只写新增，"
                      "不要原样重复它）：\n" + memory_text.strip()[:MEMORY_MAX_CHARS])

    with_tools = str(params.get("with_tools") or "off") == "on"
    json_mode = (not with_tools
                 and str(params.get("output_format") or "text") == "json")

    if with_tools and storage is not None:
        text, _used, stats = _exec_ai_generate_with_tools(
            node, inputs, cfg, scene, storage, memory_text, prompt_override=prompt)
        if usage_out is not None:
            usage_out.update(stats)
        return str(text or "")[:limit]

    now = datetime.now()
    system = _append_persona(
        "你是自动化任务里的内容生成节点。按「生成要求」处理「上游数据」，"
        "直接输出结果本身——不要寒暄、不要解释你在做什么、不要复述要求。\n"
        "数据必须真实：只能用上游数据里出现的事实与数字，查不到就如实写「无数据」，"
        "绝对不要编造。\n"
        + ("只输出一个语法合法的 JSON 对象，不要包代码围栏、不要解释。\n"
           if json_mode else "")
        + f"当前时间：{now.strftime('%Y-%m-%d %H:%M')}（{now.strftime('%A')}）",
        scene or {})
    user = (f"生成要求：\n{prompt}\n\n"
            f"上游数据：\n{data if data.strip() else '（上游没有提供数据）'}"
            f"{prev_block}")
    meta: dict = {}
    text, err = reports.llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        cfg, temperature=_scene_temp(scene or {}, NODE_TEMPERATURE),
        max_tokens=_scene_tokens(scene or {}, _tokens_for(limit)),
        meta=meta, json_mode=json_mode)
    if err:
        raise RuntimeError(f"AI 调用失败：{err}")
    if usage_out is not None:
        usage_out.update(auto_tools.extract_usage(meta, system + user, text))
    return str(text or "")[:limit]


# ==================== 「AI 查证」工具模式（11 个只读业务工具） ====================


def _auto_readonly_tools() -> list:
    """ai_generate 工具模式的白名单：全部只读，与取数节点同一套安全边界。"""
    return auto_tools.runtime_readonly_tools()


def _dispatch_readonly_tool(storage, name: str, args: dict) -> str:
    """工具分发：全部只读，异常转成文字交给模型（它据此换姿势重试）。"""
    return auto_tools.dispatch_tool(
        storage, name, args,
        resolve_path=_resolve_path,
        guard_dirs=_guard_dirs(storage),
        read_text_file=_read_text_file,
        read_git_log=_read_git_log,
        format_rows=_format_rows,
        max_chars=TOOL_RESULT_MAX,
    )


def _exec_ai_generate_with_tools(node: dict, inputs: list, cfg: dict,
                                 scene: dict | None, storage,
                                 memory_text: str,
                                 prompt_override: str | None = None) -> tuple:
    """带查证的生成：模型可调只读工具自行取数，再产出最终结果。

    预算：`tool_calls` 次工具调用 / `tool_turns` 轮往复（设置 → 报告与 AI →
    自动化 AI，0 = 内置 8 / 6）；次数用尽时明确告知模型「直接输出结果」。
    返回 (产出文本, 工具调用次数, token统计)。
    """
    from . import reports

    params = node.get("params") or {}
    prompt = (prompt_override if prompt_override is not None
              else str(params.get("prompt") or "").strip())
    limit = int(params.get("max_chars") or 6000)
    data = "\n\n".join(t for t in (str(x or "") for x in inputs) if t.strip())
    now = datetime.now()
    system = _append_persona(
        "你是自动化任务里的内容生成节点。按「生成要求」处理「上游数据」，"
        "直接输出结果本身——不要寒暄、不要解释你在做什么。\n"
        "你可以调用只读工具查证事实（数据库 / 文件 / 提交记录 / Git 项目 / 待办 / 收件箱 / "
        "站点监控 / 屏幕记忆 / GitHub 热榜 / 笔记 / 脱敏抓包异常）；"
        "只能用真实查到的事实与数字，查不到就如实写「无数据」，绝对不要编造。\n"
        f"当前时间：{now.strftime('%Y-%m-%d %H:%M')}（{now.strftime('%A')}）",
        scene or {})
    user = (f"生成要求：\n{prompt}\n\n"
            f"上游数据：\n{data if data.strip() else '（上游没有提供数据）'}"
            + (f"\n\n参考产出（供对比或只写新增，不要原样重复它）：\n"
               f"{memory_text.strip()[:MEMORY_MAX_CHARS]}" if memory_text.strip() else ""))
    messages = [{"role": "system", "content": system},
                {"role": "user", "content": user}]
    tools = _auto_readonly_tools()
    calls_max = limit_of(scene, "tool_calls", AI_TOOL_CALLS_MAX)
    turns_max = limit_of(scene, "tool_turns", AI_TOOL_TURNS_MAX)
    used = 0
    t_in = t_out = t_tot = 0
    for _turn in range(turns_max):
        meta: dict = {}
        msg, err = reports.llm_tool_turn(
            messages, cfg, tools=tools,
            temperature=_scene_temp(scene or {}, NODE_TEMPERATURE),
            max_tokens=_scene_tokens(scene or {}, _tokens_for(limit)),
            meta=meta)
        if err:
            raise RuntimeError(f"AI 调用失败：{err}")
        calls = (msg or {}).get("tool_calls") or []
        content = str((msg or {}).get("content") or "")
        turn_usage = auto_tools.extract_usage(
            meta,
            "\n".join(str(m.get("content") or "") for m in messages),
            content + (json.dumps(calls, ensure_ascii=False) if calls else ""),
        )
        t_in += turn_usage["tokens_in"]
        t_out += turn_usage["tokens_out"]
        t_tot += turn_usage["tokens"]
        if not calls:
            if not content.strip():
                raise RuntimeError("AI 没有返回内容")
            return content, used, {"tokens_in": t_in, "tokens_out": t_out, "tokens": t_tot}
        messages.append(msg)
        for call in calls[:4]:
            if used >= calls_max:
                break
            fn = call.get("function") or {}
            name = str(fn.get("name") or "")
            try:
                args = _parse_json_object(fn.get("arguments") or "")
            except ValueError:
                args = {}
            result = _dispatch_readonly_tool(storage, name, args)
            used += 1
            log.info("AI 查证 [%s] %s → %d 字", node.get("id"), name, len(result))
            messages.append({"role": "tool", "tool_call_id": call.get("id"),
                             "content": result})
        # 预算中途用尽 / 模型一次回了超过 4 个并行调用：剩下的也要有 tool 消息兜着
        auto_tools.pad_unanswered_tool_calls(messages, msg)
        if used >= calls_max:
            messages.append({"role": "system",
                             "content": f"工具调用次数（{calls_max} 次）已用完，"
                                        "请立即基于已有信息直接输出最终结果，"
                                        "不要再调用工具。"})
    raise RuntimeError(f"AI 查证超过 {turns_max} 轮仍没有产出")


# ==================== 条件判断与 AI 自愈 ====================


def _exec_condition(node: dict, inputs: list, cfg: dict | None = None,
                    scene: dict | None = None,
                    usage_out: dict | None = None) -> tuple:
    """条件分支节点：支持 rule（零 Token 确定性判断）与 ai（语义判断）。"""
    params = node.get("params") or {}
    if str(params.get("judge_mode") or "ai") == "rule":
        return auto_tools.eval_rule_condition(params, _join_inputs(inputs))

    from . import reports

    criteria = str(params.get("criteria") or "").strip()
    if not criteria:
        raise RuntimeError("没有填写判断标准")
    data = _join_inputs(inputs)[:CONDITION_DATA_MAX]
    now = datetime.now()
    system = _append_persona(
        "你是自动化流程里的条件判断节点。按「判断标准」检查「上游数据」，"
        "判断标准是否满足。\n"
        "只输出一个 JSON 对象：{\"result\": true 或 false, "
        "\"reason\": \"一句话理由\"}，不要输出其他文字。\n"
        "只能依据上游数据里的事实判断；数据为空或拿不准一律 result=false。\n"
        f"当前时间：{now.strftime('%Y-%m-%d %H:%M')}",
        scene or {})
    user = (f"判断标准：\n{criteria}\n\n"
            f"上游数据：\n{data if data.strip() else '（上游没有提供数据）'}")
    meta: dict = {}
    out, err = reports.llm_call(
        [{"role": "system", "content": system},
         {"role": "user", "content": user}],
        cfg, temperature=_scene_temp(scene or {}, COMPILE_TEMPERATURE),
        max_tokens=_scene_tokens(scene or {}, 800), meta=meta, json_mode=True)
    if err:
        raise RuntimeError(f"AI 调用失败：{err}")
    if usage_out is not None:
        usage_out.update(auto_tools.extract_usage(meta, system + user, out))
    parsed = _parse_json_object(out)
    decided = bool(parsed.get("result"))
    reason = str(parsed.get("reason") or "").strip()[:200]
    return decided, reason


def _run_node_once(node: dict, storage, inputs: list, cfg: dict | None, scene,
                   branch_of: dict, memories: dict | None = None,
                   notifier=None, outputs: dict | None = None,
                   usage_out: dict | None = None,
                   should_stop=None, secret_bag: set | None = None) -> tuple:
    """执行单个节点一次，返回 (产出, 结果摘要)。condition 会就地写入 branch_of。

    execute_graph 的重试循环与自愈重跑共用这一份——改执行语义只改这里。
    """
    kind = node.get("type")
    if kind == "ai_generate":
        return _exec_ai_generate(node, inputs, cfg, scene,
                                 memories=memories, storage=storage,
                                 outputs=outputs, usage_out=usage_out), ""
    if kind == "condition":
        decided, reason = _exec_condition(node, inputs, cfg, scene,
                                          usage_out=usage_out)
        branch_of[node["id"]] = "yes" if decided else "no"
        mode_tag = "规则" if str((node.get("params") or {}).get("judge_mode") or "ai") == "rule" else "AI"
        text = (f"[{mode_tag}] " + ("满足" if decided else "不满足")
                + (f"：{reason}" if reason else ""))
        return _join_inputs(inputs), text
    if kind == "transform":
        return auto_tools.exec_transform(node.get("params") or {},
                                         _join_inputs(inputs), outputs=outputs)
    if kind == "foreach":
        from . import reports
        def _http_get_one(url: str) -> str:
            return _exec_http({"params": {"method": "GET", "url": url, "timeout_sec": 12, "max_chars": 2000}},
                              storage=storage, secret_bag=secret_bag)
        out, summary, stats = auto_tools.exec_foreach(
            node.get("params") or {}, _join_inputs(inputs),
            outputs=outputs, storage=storage, cfg=cfg, scene=scene,
            http_get_fn=_http_get_one, llm_call_fn=reports.llm_call,
        )
        if usage_out is not None and stats.get("tokens"):
            usage_out.update(stats)
        return out, summary
    if kind == "shell_run":
        return _exec_shell(node, inputs, storage, should_stop=should_stop), ""
    if kind == "script_run":
        return _exec_script(node, inputs, storage, should_stop=should_stop), ""
    if kind == "ssh_exec":
        return _exec_ssh(node, storage, inputs, outputs=outputs,
                         should_stop=should_stop, secret_bag=secret_bag), ""
    if kind == "http_fetch":
        return _exec_http(node, inputs, outputs=outputs, storage=storage,
                          secret_bag=secret_bag), ""
    if kind == "save_file":
        return _exec_save_file(node, inputs, storage, outputs=outputs), ""
    if kind == "notify":
        return _exec_notify(node, inputs, notifier, outputs=outputs), ""
    if kind == "create_todo":
        return _exec_create_todo(node, inputs, storage, outputs=outputs), ""
    if kind == "append_note":
        return _exec_append_note(node, inputs, storage, outputs=outputs), ""
    if kind == "write_inbox":
        return _exec_write_inbox(node, inputs, storage, outputs=outputs), ""
    return _exec_local_fetch(node, storage, inputs), ""



# ==================== 执行：节点图 → 结果 ====================


def _brief(text, limit: int = 300) -> str:
    raw = str(text or "")
    if len(raw) <= limit:
        return raw
    return raw[:limit] + f"…（共 {len(raw)} 字符）"


def _node_brief(node: dict) -> str:
    """控制台日志里的参数摘要——命令/SQL/脚本开头，一眼看出卡在哪条。"""
    p = node.get("params") or {}
    kind = node.get("type")
    if kind == "shell_run":
        cmd = str(p.get("command") or "").replace("\n", " ")
        return (f" 命令={cmd[:180]!r} cwd={p.get('cwd') or '.'}"
                f" 超时={p.get('timeout_sec', 30)}s")
    if kind == "ssh_exec":
        cmd = str(p.get("command") or "").replace("\n", " ")
        return (f" SSH主机={p.get('host_id') or ''} 命令={cmd[:160]!r}"
                f" 超时={p.get('timeout_sec', 20)}s")
    if kind == "script_run":
        body = str(p.get("script") or "").replace("\n", " ")
        return (f" 语言={p.get('language', 'python')}"
                f" 超时={p.get('timeout_sec', 30)}s 脚本={body[:160]!r}")
    if kind == "local_fetch":
        source = p.get("source") or "git"
        if source in ("todos", "inbox", "monitors", "memory", "trending"):
            return f" 来源={source}"
        if source == "sqlite":
            return f" 来源=sqlite SQL={str(p.get('sql') or '')[:160]!r}"
        if source == "file":
            return f" 来源=file 路径={p.get('path') or ''!r}"
        return (f" 来源=git 路径={p.get('path') or ''!r}"
                f" 范围={p.get('since') or ''}")
    if kind == "ai_generate":
        return f" 要求={str(p.get('prompt') or '')[:120]!r}"
    if kind == "condition":
        return f" 标准={str(p.get('criteria') or '')[:120]!r}"
    return ""


def _retry_limit(node: dict) -> int:
    """节点重试次数：显式 retry 优先（0-3）；缺字段时 AI 类节点默认 1 次
    （网络抖动最常见），命令/脚本默认 0（非零退出码是确定性失败，重试白等）。"""
    raw = (node.get("params") or {}).get("retry")
    if raw is not None and str(raw).strip() != "":
        try:
            return max(0, min(int(float(raw)), 3))
        except (TypeError, ValueError):
            pass
    return 1 if node.get("type") in ("ai_generate", "condition") else 0


def check_graph(storage, graph):
    """校验所有节点，试读本地数据。返回检查摘要，不返回取数内容。"""
    upstream = auto_graph.upstream_map(graph)
    issues = {}
    nodes = graph["nodes"]
    by_id = {node["id"]: node for node in nodes}
    for node in nodes:
        if node.get("disabled"):
            continue
        kind, params, nid = node["type"], node["params"], node["id"]
        errors = []
        for field in auto_graph.NODE_TYPES[kind]["fields"]:
            if field.get("required") and not str(params.get(field["key"], "")).strip():
                errors.append("请填写" + field["label"])
        if kind == "ssh_exec":
            hid = str(params.get("host_id") or "").strip()
            if hid:
                try:
                    if not storage.get_ssh_host(int(hid)):
                        errors.append("所选 SSH 主机不存在")
                except (TypeError, ValueError):
                    errors.append("所选 SSH 主机无效")
        if kind == "local_fetch":
            if params["source"] == "sqlite" and not params["sql"].strip():
                errors.append("请填写 SQL 查询")
            if params["source"] in ("git", "file") and not params["path"].strip():
                errors.append("请选择仓库或文件路径")
        if kind == "condition":
            if str(params.get("judge_mode") or "ai") == "rule":
                op = str(params.get("operator") or "not_empty")
                if op in ("contains", "not_contains", "regex", "json_equals", "json_gt", "json_lt") and not str(params.get("value") or ""):
                    errors.append("请填写规则比较值")
                if op in ("json_exists", "json_equals", "json_gt", "json_lt") and not str(params.get("field_path") or "").strip():
                    errors.append("请填写 JSON 字段路径")
            else:
                if not str(params.get("criteria") or "").strip():
                    errors.append("请填写判断标准")
                if not _llm_cfg(storage)[0].get("api_key"):
                    errors.append("请配置自动化使用的 AI 模型")
        if kind == "transform":
            if params.get("mode") in ("template", "regex_extract") and not str(params.get("expression") or "").strip():
                errors.append("请填写表达式或模板")
        if kind == "foreach" and params.get("action") == "ai_each" and not _llm_cfg(storage)[0].get("api_key"):
            errors.append("批量 AI 处理需要配置自动化 AI 模型")
        if kind == "http_fetch" and params["url"]:
            if not re.match(r"^https?://[^/\s?#]+", params["url"], re.I):
                errors.append("请填写完整的 HTTP 或 HTTPS 地址")
            if params["method"] != "GET" and params["body_type"] == "json" and params["body"]:
                try:
                    json.loads(params["body"])
                except ValueError:
                    errors.append("请求体不是有效的 JSON")
        if kind in ("save_file", "notify"):
            if params["content_mode"] == "fixed":
                if not params["content"]:
                    errors.append("请填写自定义内容")
            elif not upstream[nid]:
                errors.append("请连接上游节点，或改用自定义内容")
        if kind == "save_file" and params["path"]:
            reason = auto_graph.path_reject_reason(_resolve_path(params["path"]), _guard_dirs(storage))
            if reason:
                errors.append("不可写入" + reason)
        if kind == "condition" and any(e["from"] == nid and not e["branch"] for e in graph["edges"]):
            errors.append("条件连线需要指定满足或不满足")
        if kind == "ai_generate" and not _llm_cfg(storage)[0].get("api_key"):
            errors.append("请配置自动化使用的 AI 模型")
        if errors:
            issues[nid] = "，".join(errors)
    outcome = execute_graph(storage, graph, dry_run=True)
    steps = {s["node_id"]: s for s in outcome["steps"]}
    checks = []
    for nid in auto_graph.topo_order(graph):
        node = by_id[nid]
        step = steps.get(nid, {})
        error = issues.get(nid) or step.get("error")
        state = "checked"
        if error:
            state = "failed"
        elif node["type"] == "local_fetch":
            state = step.get("status") or "pending"
        checks.append({"id": nid, "title": node["title"], "status": state,
                       "error": error or "", "ms": step.get("ms", 0)})
    return {"checks": checks, "ok": not issues and outcome["status"] != "failed",
            "error": outcome.get("error") or ""}


def execute_graph(storage, graph, *, on_step=None, should_stop=None,
                  stop_at=None, cached_outputs=None, memories=None,
                  allow_repair=False, dry_run=False, notifier=None,
                  event_payload=None, timeout_sec: int = 0) -> dict:
    """按拓扑波次执行一张已规范化的图，**不落库**。

    正式留痕（run_task）与节点单步调试（/api/auto/run-node）共用这一份：
    stop_at=只跑到指定节点，且只执行它的上游闭包（调试「这一格到底行不行」）；
    cached_outputs=续跑：这些节点的产出上次已经算出来，直接复用不再执行；
    memories={"last":…, "external":…}=跨次记忆，供 ai_generate 按节点设置取用；
    allow_repair=节点失败后允许 AI 自愈改参重跑一次（单步调试保持确定性，不开）；
    dry_run=编译自检：只真跑 local_fetch（SQL/路径高频错误源），其余节点占位——
    shell/脚本/http/ssh 有真实副作用，必须等用户确认图之后才会执行；
    notifier=通知节点的发送渠道（调试不传，只留痕）；
    timeout_sec=整次运行最大时限（0=不限）；同波次互不依赖节点自动并行执行（≤4 并发）；
    节点 disabled=True 时标记 skipped 并透传上游文本，便于调试跳过。
    on_step(steps) 每次步骤变化后回调（live 列表，末条就是刚变化的那步）。
    返回 {status, error, steps, outputs, output, tokens_total}。
    """
    cached = dict(cached_outputs or {})
    memories = memories if isinstance(memories, dict) else {}
    order = auto_graph.topo_order(graph)
    upstream = auto_graph.upstream_map(graph)
    by_id = {node["id"]: node for node in graph["nodes"]}
    if stop_at:
        if stop_at not in by_id:
            return {"status": "failed", "error": f"节点不存在：{stop_at}",
                    "steps": [], "outputs": {}, "output": "", "tokens_total": 0}
        needed, stack = set(), [stop_at]
        while stack:
            nid = stack.pop()
            if nid in needed:
                continue
            needed.add(nid)
            stack.extend(upstream.get(nid, []))
        order = [nid for nid in order if nid in needed]

    # 计算拓扑波次：同一波次内节点互无依赖，可安全并发执行
    order_set = set(order)
    depth_of: dict[str, int] = {}
    for nid in order:
        ups = [u for u in upstream.get(nid, []) if u in order_set]
        depth_of[nid] = (max(depth_of[u] for u in ups) + 1) if ups else 0
    waves_map: dict[int, list[str]] = {}
    for nid in order:
        waves_map.setdefault(depth_of[nid], []).append(nid)
    waves = [waves_map[d] for d in sorted(waves_map)]

    # ---- 分支感知：condition 决定后，只挂在被选出口上的下游保持活跃 ----
    branch_of: dict = {}      # condition 节点 id → "yes" / "no"
    active: dict = {}         # 节点 id → 是否在本分支路径上
    ins: dict = {}
    for edge in graph.get("edges") or []:
        ins.setdefault(edge["to"], []).append(edge)

    def edge_is_active(edge) -> bool:
        if not active.get(edge["from"]):
            return False
        decided = branch_of.get(edge["from"])
        return decided is None or decided == edge.get("branch", "")

    log.info("执行开始：共 %d 个节点（%d 波次）%s 顺序=%s",
             len(order), len(waves),
             f"（只跑到 {stop_at} 及其上游）" if stop_at else "",
             " → ".join(order) or "（空）")

    run_started = time.monotonic()
    timeout_limit = max(0, int(timeout_sec or 0))
    state_lock = threading.RLock()
    secret_bag: set[str] = set()
    steps: list = []
    outputs: dict = {}
    if event_payload is not None:
        try:
            outputs["event"] = (
                json.dumps(event_payload, ensure_ascii=False)
                if not isinstance(event_payload, str)
                else event_payload
            )[:8000]
        except (TypeError, ValueError):
            outputs["event"] = str(event_payload)[:8000]
    error = ""
    cancelled = False
    skipped_run = False
    cfg_box = [None, None]  # [cfg, scene]

    from .settings_contract import ai_scene_settings
    repair_left = [limit_of(ai_scene_settings(storage, "auto"), "max_repairs",
                             MAX_REPAIRS_PER_RUN)]

    def _mask(text: str) -> str:
        return auto_tools.mask_secrets_with_bag(text, secret_bag)

    def _check_stop() -> tuple[bool, bool, str]:
        """返回 (是否应停止, 是否属于手动取消, 停止原因)。"""
        if should_stop and should_stop():
            return True, True, "任务已被手动停止"
        if timeout_limit > 0 and (time.monotonic() - run_started) >= timeout_limit:
            return True, False, f"任务执行超过最大时限（{timeout_limit} 秒），已终止"
        return False, False, ""

    def _effective_stop() -> bool:
        return _check_stop()[0]

    def _ensure_llm():
        with state_lock:
            if cfg_box[0] is None:
                cfg_box[0], cfg_box[1] = _llm_cfg(storage)
            return cfg_box[0], cfg_box[1]

    def touch(**fields) -> None:
        with state_lock:
            step = {"node_id": "", "type": "", "title": "", "status": "",
                    "detail": "", "result": "", "error": "", "ms": 0}
            step.update(fields)
            for k in ("detail", "result", "error"):
                if step.get(k):
                    step[k] = _mask(str(step[k]))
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
            snapshot = list(steps)
        if on_step:
            try:
                on_step(snapshot)
            except Exception:  # noqa: BLE001 - 回调失败不影响执行
                log.exception("自动化步骤回调失败")

    def _execute_single(node_id: str) -> tuple[str, str]:
        """执行单个活跃且未缓存的节点。返回 ('ok'|'skipped_run'|'cancelled'|'failed', err_msg)。"""
        node = by_id[node_id]
        stopped, is_cancel, stop_msg = _check_stop()
        if stopped:
            return ("cancelled" if is_cancel else "failed"), stop_msg
        with state_lock:
            inputs = [outputs[u] for u in upstream.get(node_id, []) if outputs.get(u)]
            outputs_snap = dict(outputs)
        retries = _retry_limit(node)
        started = time.time()
        log.info("节点开始 [%s] id=%s title=%s 上游=%d条/%d字 重试=%d%s",
                 node["type"], node_id, node["title"], len(inputs),
                 len(_join_inputs(inputs)), retries, _node_brief(node))
        touch(node_id=node_id, type=node["type"], title=node["title"],
              status="running", detail=_brief(_join_inputs(inputs)))
        repair_note = ""
        healed_fixed = None
        usage_stats: dict = {}
        needs_ai = (
            node["type"] == "ai_generate"
            or (node["type"] == "condition"
                and str((node.get("params") or {}).get("judge_mode") or "ai") != "rule")
            or (node["type"] == "foreach"
                and str((node.get("params") or {}).get("action") or "") == "ai_each")
        )
        local_cfg, local_scene = None, None
        local_branch: dict = {}
        local_secrets: set[str] = set()
        try:
            if needs_ai:
                local_cfg, local_scene = _ensure_llm()
                if not str(local_cfg.get("api_key") or "").strip():
                    raise RuntimeError(_NO_KEY_HINT)
            produced = ""
            result_text = ""
            for attempt in range(retries + 1):
                stopped, is_cancel, stop_msg = _check_stop()
                if stopped:
                    raise RuntimeError(stop_msg)
                try:
                    if node["type"] == "ai_generate" and attempt == 0:
                        log.info("节点 %s 调用模型生成（temperature=%s）…",
                                 node_id, _scene_temp(local_scene, NODE_TEMPERATURE))
                    usage_stats.clear()
                    local_branch.clear()
                    produced, result_text = _run_node_once(
                        node, storage, inputs, local_cfg, local_scene, local_branch,
                        memories=memories, notifier=notifier,
                        outputs=outputs_snap, usage_out=usage_stats,
                        should_stop=_effective_stop, secret_bag=local_secrets)
                    break
                except Exception as exc:
                    stopped, is_cancel, stop_msg = _check_stop()
                    if stopped or attempt >= retries:
                        raise
                    log.warning("节点 %s 第 %d/%d 次尝试失败，将重试：%s",
                                node_id, attempt + 1, retries + 1, exc)
                    time.sleep(min(1.0 + attempt, 3.0))
        except Exception as exc:  # noqa: BLE001 - 重试耗尽，给自愈一次机会
            with state_lock:
                secret_bag.update(local_secrets)
            stopped, is_cancel, stop_msg = _check_stop()
            if stopped:
                touch(node_id=node_id, type=node["type"], title=node["title"],
                      status="cancelled" if is_cancel else "failed",
                      detail=_brief(_join_inputs(inputs)),
                      error=stop_msg,
                      ms=int((time.time() - started) * 1000))
                return ("cancelled" if is_cancel else "failed"), stop_msg
            healed = False
            can_repair = False
            if not dry_run and allow_repair and node["type"] in REPAIRABLE_TYPES:
                with state_lock:
                    if repair_left[0] > 0:
                        repair_left[0] -= 1
                        can_repair = True
            if can_repair:
                try:
                    local_cfg, local_scene = _ensure_llm()
                    if not str(local_cfg.get("api_key") or "").strip():
                        log.info("节点 %s 自愈跳过：未配置 AI", node_id)
                    else:
                        fixed = repair_node_params(
                            storage, node, str(exc),
                            _brief(_join_inputs(inputs), 600))
                        if fixed and fixed != (node.get("params") or {}):
                            log.info("节点 %s AI 自愈生效，按修正参数重跑一次", node_id)
                            usage_stats.clear()
                            local_branch.clear()
                            produced, result_text = _run_node_once(
                                {**node, "params": fixed}, storage, inputs,
                                local_cfg, local_scene, local_branch,
                                memories=memories, notifier=notifier,
                                outputs=outputs_snap, usage_out=usage_stats,
                                should_stop=_effective_stop, secret_bag=local_secrets)
                            healed = True
                            healed_fixed = fixed
                        else:
                            log.info("节点 %s 自愈：参数无需修改，保持原失败", node_id)
                except Exception:
                    log.warning("节点 %s AI 自愈失败：%s", node_id, sys.exc_info()[1])
            if not healed:
                log.exception("节点失败 [%s] id=%s title=%s", node["type"],
                              node_id, node["title"])
                touch(node_id=node_id, type=node["type"], title=node["title"],
                      status="failed", detail=_brief(_join_inputs(inputs)),
                      error=str(exc),
                      ms=int((time.time() - started) * 1000))
                return "failed", f"节点「{node['title']}」执行失败：{exc}"
            repair_note = (f"首次失败：{_brief(str(exc), 200)}\n"
                           "AI 自愈：已修正参数并重跑成功")

        with state_lock:
            secret_bag.update(local_secrets)
            branch_of.update(local_branch)

        if (node["type"] == "local_fetch"
                and str((node.get("params") or {}).get("skip_empty") or "off") == "skip"
                and str(produced or "").strip() in _EMPTY_FETCH_RESULTS):
            touch(node_id=node_id, type=node["type"], title=node["title"],
                  status="skipped",
                  detail="取不到数据，已按节点设置跳过本次执行",
                  ms=int((time.time() - started) * 1000))
            log.info("取数为空，整次运行标记 skipped id=%s", node_id)
            return "skipped_run", ""

        produced = _mask(str(produced or "")[:NODE_OUTPUT_MAX])
        with state_lock:
            outputs[node_id] = produced
        ms = int((time.time() - started) * 1000)
        log.info("节点完成 [%s] id=%s title=%s 耗时=%dms 产出=%d字",
                 node["type"], node_id, node["title"], ms, len(produced))
        tools_note = ("　· AI 已查证"
                      if (node["type"] == "ai_generate" and str(
                          (node.get("params") or {}).get("with_tools")
                          or "off") == "on") else "")
        success_extra = {"fixed_params": healed_fixed} if healed_fixed else {}
        if usage_stats.get("tokens"):
            success_extra["tokens_in"] = int(usage_stats.get("tokens_in") or 0)
            success_extra["tokens_out"] = int(usage_stats.get("tokens_out") or 0)
            success_extra["tokens"] = int(usage_stats.get("tokens") or 0)
        touch(node_id=node_id, type=node["type"], title=node["title"],
              status="ok",
              detail=(repair_note or _brief(_join_inputs(inputs))) + tools_note,
              result=_brief(result_text or produced), ms=ms, **success_extra)
        return "ok", ""

    for wave in waves:
        stopped, is_cancel, stop_msg = _check_stop()
        if stopped:
            error = stop_msg
            cancelled = is_cancel
            log.warning("执行被终止（%s）于波次 %s 之前", stop_msg, wave)
            break

        runnable: list[str] = []
        for node_id in wave:
            node = by_id[node_id]
            incoming = ins.get(node_id) or []
            active[node_id] = (not incoming) or any(edge_is_active(e) for e in incoming)
            if not active[node_id]:
                touch(node_id=node_id, type=node["type"], title=node["title"],
                      status="skipped", detail="上游条件未满足，本分支已跳过", ms=0)
                log.info("节点未执行（分支未选中）id=%s title=%s", node_id, node["title"])
                continue
            if node.get("disabled"):
                pass_through = _join_inputs([outputs[u] for u in upstream.get(node_id, []) if outputs.get(u)])
                outputs[node_id] = pass_through
                touch(node_id=node_id, type=node["type"], title=node["title"],
                      status="skipped", detail="节点已设为跳过，已透传上游数据",
                      result=_brief(pass_through), ms=0)
                log.info("节点已禁用跳过 id=%s title=%s", node_id, node["title"])
                continue
            if dry_run and node["type"] != "local_fetch":
                placeholder = f"（试跑占位：{node['title']}）"
                outputs[node_id] = placeholder
                touch(node_id=node_id, type=node["type"], title=node["title"],
                      status="ok", detail="编译自检：该节点不在此阶段执行",
                      result="试跑占位", ms=0)
                log.info("试跑占位 id=%s type=%s", node_id, node["type"])
                continue
            if cached.get(node_id):
                outputs[node_id] = cached[node_id]
                log.info("节点复用上次产出 id=%s title=%s 产出=%d字",
                         node_id, node["title"], len(str(cached[node_id])))
                touch(node_id=node_id, type=node["type"], title=node["title"],
                      status="ok", detail="续跑：复用上次运行的产出",
                      result=_brief(cached[node_id]), ms=0)
                continue
            runnable.append(node_id)

        if not runnable:
            continue

        if len(runnable) == 1 or dry_run:
            for nid in runnable:
                kind_res, err_msg = _execute_single(nid)
                if kind_res == "skipped_run":
                    skipped_run = True
                    break
                if kind_res == "cancelled":
                    cancelled = True
                    error = err_msg
                    break
                if kind_res == "failed":
                    error = err_msg
                    break
        else:
            log.info("并发执行波次（%d 个节点）：%s", len(runnable), ", ".join(runnable))
            with concurrent.futures.ThreadPoolExecutor(
                    max_workers=min(4, len(runnable)),
                    thread_name_prefix="vigil-auto-wave") as pool:
                futs = {pool.submit(_execute_single, nid): nid for nid in runnable}
                for fut in concurrent.futures.as_completed(futs):
                    kind_res, err_msg = fut.result()
                    if kind_res == "skipped_run" and not error:
                        skipped_run = True
                    elif kind_res == "cancelled" and not error:
                        cancelled = True
                        error = err_msg
                    elif kind_res == "failed" and not error:
                        error = err_msg

        if skipped_run or error or cancelled:
            break

    if skipped_run:
        return {"status": "skipped", "error": "", "steps": steps,
                "outputs": outputs, "output": "",
                "tokens_total": sum(int(s.get("tokens") or 0) for s in steps)}

    output_md = ""
    if not error and not cancelled:
        for node_id in reversed(order):
            if outputs.get(node_id):
                output_md = outputs[node_id]
                break
        output_md = _mask(output_md[:REPORT_MAX_CHARS])

    if cancelled:
        status = "cancelled"
        error = error or "任务已被手动停止"
    elif not error and output_md.strip():
        status = "ok"
    else:
        status = "failed"
        if not error and not output_md.strip():
            error = "流程跑完了，但没有产出任何内容"
            touch(title="检查产出", status="failed", error=error)

    tokens_total = sum(int(s.get("tokens") or 0) for s in steps)
    log.info("执行结束：status=%s 产出=%d字 tokens=%d%s",
             status, len(output_md), tokens_total, f" error={error}" if error else "")
    return {"status": status, "error": _mask(error), "steps": steps,
            "outputs": outputs, "output": output_md, "tokens_total": tokens_total}



def _resolve_memory_source(storage, name: str) -> str:
    """跨任务记忆：按名称找到来源任务的最近一次成功产出。

    精确匹配优先，其次包含匹配；找不到或它还没成功产出过就返回空串
    （节点按「不参考」跑，绝不报错挡流程）。
    """
    text = str(name or "").strip()
    if not text:
        return ""
    match = None
    for task in storage.list_auto_tasks():
        if str(task.get("name") or "").strip() == text:
            match = task
            break
    if match is None:
        for task in storage.list_auto_tasks():
            if text in str(task.get("name") or ""):
                match = task
                break
    if match is None:
        log.warning("跨任务记忆：没找到名为 %r 的来源任务", text)
        return ""
    for row in storage.list_auto_runs(match["id"], 5):
        if row["status"] == "ok" and str(row.get("output_md") or "").strip():
            return str(row["output_md"])[:MEMORY_MAX_CHARS]
    log.info("跨任务记忆：任务「%s」还没有成功产出", text)
    return ""


def run_task(storage, task: dict, *, trigger: str = "schedule", run_id=None,
             on_step=None, should_stop=None, resume_run_id=None,
             allow_repair: bool = True, notifier=None,
             event_payload=None) -> dict:
    """按任务的节点图执行一次，逐节点留痕（执行核心在 execute_graph）。

    返回 {run_id, status, output_md, error, deliver_ok, deliver_msg}。
    run_id 由调用方传入时复用它（界面「立即运行」要先把 id 给前端轮询进度）；
    不传则内部新建。on_step(step) 每完成一个节点回调一次；should_stop() 返回
    True 时在当前节点边界收尾。resume_run_id：从那次执行的产出缓存续跑
    （已算过的节点直接复用，不重新烧钱）。allow_repair：节点失败后允许
    AI 自愈改参重跑一次（默认开）。notifier：通知节点的发送渠道（调度器传入）。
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
        # 存量图不再查数量闸（闸在保存/提交那一侧，见 graph_limits）：
        # 事后把上限调小，不该让已经保存好的任务跑不动
        graph = auto_graph.normalize(task.get("graph") or {},
                                     auto_graph.NO_LIMIT)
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

    # 跨次记忆：last=本任务最近一次成功产物（不含本次）；
    # external_by_node=每个节点独立解析引用的其他任务产出（修复多节点只生效首个）。
    memories = {"last": "", "external": "", "external_by_node": {}}
    try:
        for row in storage.list_auto_runs(task["id"], 5):
            if (row["id"] != run_id and row["status"] == "ok"
                    and str(row.get("output_md") or "").strip()):
                memories["last"] = str(row["output_md"])[:MEMORY_MAX_CHARS]
                break
    except Exception:  # noqa: BLE001 - 记忆拿不到不该挡住执行
        log.exception("读取上次产出失败 task=%s", task.get("id"))
    try:
        for node in (graph.get("nodes") or []):
            params = node.get("params") or {}
            if (node.get("type") == "ai_generate"
                    and str(params.get("memory") or "") == "other"):
                resolved = _resolve_memory_source(
                    storage, str(params.get("memory_source") or ""))
                nid = str(node.get("id") or "")
                memories["external_by_node"][nid] = resolved
                if not memories["external"] and resolved:
                    memories["external"] = resolved
    except Exception:  # noqa: BLE001 - 记忆拿不到不该挡住执行
        log.exception("解析跨任务记忆失败 task=%s", task.get("id"))

    deliver_cfg = task.get("deliver") if isinstance(task.get("deliver"), dict) else {}
    try:
        timeout_sec = max(0, min(int(deliver_cfg.get("timeout_sec") or 0), 3600))
    except (TypeError, ValueError):
        timeout_sec = 0

    outcome = execute_graph(storage, graph, on_step=persist,
                            should_stop=should_stop, cached_outputs=cached,
                            memories=memories, allow_repair=allow_repair,
                            notifier=notifier, event_payload=event_payload,
                            timeout_sec=timeout_sec)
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
