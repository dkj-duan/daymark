"""自动化任务的**节点图**：节点类型注册表、图校验、拓扑排序。

## 为什么是「图」而不是「AI 每次现场编排」

早期实现让 AI 每次执行时用工具现场查库、现场组织报告——结果不可复现，用户
也没有任何可以「看得见、改得动」的东西。改成图之后：

    用户说需求  →  AI 把它**编译**成一张节点图（一次性）
                →  用户在画布上看得见每个节点、改得动每个参数
                →  之后每次执行都严格按这张图跑，结果可复现、可排查

AI 只在两处出现：编译期（把需求翻译成图）、`ai_generate` 节点的执行期
（按节点里写死的提示词产出内容）。**执行顺序与取数逻辑不再由 AI 临场决定**。

## 注册表的三个消费方（改这里三处同时生效）

1. `validate()` / `clean_params()` —— 后端校验与参数清洗；
2. `describe_for_prompt()` —— 编译提示词，把类型清单喂给模型；
3. `GET /api/auto/node_types` —— 前端按 schema 泛型渲染参数表单。

所以字段定义必须**同时**是「校验规则」和「UI 描述」，不要在某一边写死。

## 依赖方向

纯标准库，不引用 storage / api / reports。上层把数据喂进来，本模块只做形状。
"""
from __future__ import annotations

import os
import posixpath
import re

# ---------- 限额 ----------

MAX_NODES = 30
MAX_EDGES = 60
# 传给 normalize 表示「这一侧不查数量」：存量图执行/载入/改图底稿用
# （闸只在新图落库处生效，见 normalize 的 docstring）
NO_LIMIT = (10 ** 9, 10 ** 9)
MAX_TITLE = 60
MAX_ID = 40
MAX_SQL = 4000
MAX_CMD = 4000
MAX_SCRIPT = 16000
MAX_PROMPT = 8000
MAX_PATH = 500
MAX_URL = 1000

# ---------- 节点类型注册表 ----------

_SOURCE_OPTIONS = [
    {"value": "git", "label": "Git 提交记录（读仓库的提交历史）"},
    {"value": "file", "label": "本地文件（读文本文件内容）"},
    {"value": "sqlite", "label": "本项目数据库（只读 SQL 查询）"},
    {"value": "todos", "label": "今日与未完成待办（免 SQL）"},
    {"value": "inbox", "label": "待处理收件箱（免 SQL）"},
    {"value": "monitors", "label": "站点监控状态与异常（免 SQL）"},
    {"value": "memory", "label": "屏幕使用时长与热门应用（免 SQL）"},
    {"value": "trending", "label": "GitHub 热榜今日榜单（免 SQL）"},
]

NODE_TYPES: dict = {
    "local_fetch": {
        "label": "本地取数",
        "desc": "从本地 Git 项目 / 文件 / 本项目数据库取数据，作为下游节点的输入",
        "tone": "cyan",
        "icon": "database",
        "fields": [
            {"key": "source", "label": "数据来源", "type": "select", "required": True,
             "default": "git", "options": _SOURCE_OPTIONS,
             "help": "选好来源后，下面只显示该来源需要的参数"},
            {"key": "path", "label": "仓库 / 文件路径", "type": "text", "default": "",
             "placeholder": "如 F:/code/my-project 或 F:/logs/today.log",
             "max_len": MAX_PATH, "show_if": {"source": ["git", "file"]},
             "help": "点右侧「选择」按钮直接选文件夹/文件；相对路径会按本项目目录解析。"},
            {"key": "since", "label": "时间范围", "type": "text", "default": "7d",
             "placeholder": "如 7d / 30d / 2026-10-01", "max_len": 40,
             "show_if": {"source": ["git"]},
             "help": "7d = 最近 7 天，也支持 12h / 2w / 3m 或具体日期；留空不限时间。"},
            {"key": "day_offset", "label": "日期偏移（天）", "type": "number",
             "default": 0, "min": -30, "max": 0,
             "show_if": {"source": ["memory"]},
             "help": "0 = 今天，-1 = 昨天。"},
            {"key": "author", "label": "只看作者", "type": "text", "default": "",
             "placeholder": "留空表示不限", "max_len": 120,
             "show_if": {"source": ["git"]}},
            {"key": "sql", "label": "只读 SQL 查询", "type": "textarea", "default": "",
             "placeholder": "SELECT day, COUNT(*) FROM report_entries GROUP BY day",
             "max_len": MAX_SQL, "show_if": {"source": ["sqlite"]},
             "help": "单条 SELECT。含凭据的表（设置 / SSH / 分享链接）不可查。"},
            {"key": "max_chars", "label": "最多取多少字符", "type": "number",
             "default": 8000, "min": 200, "max": 200_000,
             "help": "超出会截断，避免下游提示词过长。"},
            {"key": "skip_empty", "label": "取不到数据时", "type": "select",
             "default": "off", "options": [
                 {"value": "off", "label": "照常继续（下游按「无数据」生成）"},
                 {"value": "skip", "label": "跳过本次执行（不跑下游）"},
             ],
             "help": "定时任务取不到新数据时的省流选项：整次运行标记为「已跳过」，"
                     "不调下游模型、也不发失败通知。"},
        ],
    },
    "http_fetch": {
        "label": "HTTP 请求",
        "desc": "请求一个 HTTP(S) 接口，把响应正文（带状态码前缀）交给下游",
        "tone": "green",
        "icon": "api",
        "fields": [
            {"key": "method", "label": "方法", "type": "select", "required": True,
             "default": "GET", "options": [
                 {"value": "GET", "label": "GET"},
                 {"value": "POST", "label": "POST"},
                 {"value": "PUT", "label": "PUT"},
                 {"value": "DELETE", "label": "DELETE"},
             ]},
            {"key": "url", "label": "地址", "type": "text", "required": True,
             "default": "", "max_len": MAX_URL,
             "placeholder": "https://api.example.com/v1/status",
             "help": "仅支持 http(s)；响应非 2xx 按节点失败处理（错误里带状态码与响应开头）。"},
            {"key": "headers", "label": "请求头", "type": "textarea",
             "default": "", "max_len": 2000,
             "placeholder": "每行一个，如 Authorization: Bearer xxx",
             "help": "每行「名称: 值」；鉴权 token 存在本机任务里，不外发。"},
            {"key": "params", "label": "URL 参数", "type": "textarea",
             "default": "", "max_len": 2000,
             "placeholder": "每行一个，如 page=2",
             "help": "每行「名称=值」，自动拼到地址后面的查询串（?a=1&b=2），值无需自己转义。"},
            {"key": "body_type", "label": "请求体类型", "type": "select",
             "default": "json", "options": [
                 {"value": "json", "label": "JSON（自动带 Content-Type，发送前校验格式）"},
                 {"value": "form", "label": "表单（每行 key=value）"},
                 {"value": "text", "label": "纯文本（原样发送）"},
             ],
             "show_if": {"method": ["POST", "PUT", "DELETE"]},
             "help": "决定请求体怎么编码；请求头里已写 Content-Type 时以你写的为准。"},
            {"key": "body", "label": "请求体", "type": "textarea",
             "default": "", "max_len": 8000,
             "show_if": {"method": ["POST", "PUT", "DELETE"]},
             "help": "随请求发送的内容：类型选 JSON 时必须是合法 JSON（发送前会校验），"
                     "选表单时每行 key=value，选纯文本时原样发送。"},
            {"key": "timeout_sec", "label": "超时秒数", "type": "number",
             "default": 15, "min": 1, "max": 60,
             "help": "到点自动终止。"},
            {"key": "max_chars", "label": "最多取多少字符", "type": "number",
             "default": 8000, "min": 200, "max": 200_000,
             "help": "响应正文超出会截断。"},
            {"key": "retry", "label": "失败重试", "type": "number",
             "default": 1, "min": 0, "max": 3,
             "help": "网络抖动最常见，默认重试 1 次。"},
        ],
    },
    "save_file": {
        "label": "写入文件",
        "desc": "把上游产出（或自定义内容）写成 UTF-8 文本文件，目录不存在会自动创建",
        "tone": "pink",
        "icon": "save",
        "fields": [
            {"key": "path", "label": "文件路径", "type": "text", "required": True,
             "default": "", "max_len": MAX_PATH,
             "placeholder": "如 D:/notes/report.md",
             "picker": "save",
             "help": "点右侧「选择」按钮挑保存位置（可另存新文件）；"
                     "相对路径按本项目目录解析；凭据类路径不可写入。"},
            {"key": "content_mode", "label": "写入内容", "type": "select",
             "required": True, "default": "upstream", "options": [
                 {"value": "upstream", "label": "上游节点的产出"},
                 {"value": "fixed", "label": "自定义内容"},
             ]},
            {"key": "content", "label": "自定义内容", "type": "textarea",
             "default": "", "max_len": MAX_PROMPT,
             "show_if": {"content_mode": ["fixed"]},
             "help": "固定写入的文本；上游模式则写上游产出。"},
            {"key": "write_mode", "label": "写入方式", "type": "select",
             "default": "overwrite", "options": [
                 {"value": "overwrite", "label": "覆盖"},
                 {"value": "append", "label": "追加"},
             ]},
        ],
    },
    "notify": {
        "label": "发送通知",
        "desc": "流程跑到这里时发一条通知（桌面弹窗/Toast/Webhook/邮件，"
                "走「设置 → 通知渠道」），不用等整个任务跑完",
        "tone": "orange",
        "icon": "bell",
        "fields": [
            {"key": "title", "label": "通知标题", "type": "text",
             "default": "", "max_len": 120,
             "placeholder": "留空则显示节点名"},
            {"key": "content_mode", "label": "通知内容", "type": "select",
             "required": True, "default": "upstream_digest", "options": [
                 {"value": "upstream_digest", "label": "上游产出摘要"},
                 {"value": "fixed", "label": "自定义内容"},
             ]},
            {"key": "content", "label": "自定义内容", "type": "textarea",
             "default": "", "max_len": 2000,
             "show_if": {"content_mode": ["fixed"]}},
            {"key": "digest_len", "label": "摘要长度", "type": "number",
             "default": 120, "min": 50, "max": 500,
             "show_if": {"content_mode": ["upstream_digest"]},
             "help": "取上游产出的开头一段作为通知正文。"},
        ],
    },
    "condition": {
        "label": "条件分支",
        "desc": "支持「AI 语义判断」和「零 Token 规则判断」两种模式：满足走「满足」出口，"
                "不满足走「不满足」出口，两个分支各自接后续节点",
        "tone": "gold",
        "icon": "branch",
        "outputs": 2,
        "fields": [
            {"key": "judge_mode", "label": "判断方式", "type": "select",
             "default": "ai", "options": [
                 {"value": "ai", "label": "AI 语义判断（按文字标准理解上游内容）"},
                 {"value": "rule", "label": "规则判断（零 Token · 毫秒级 · 完全确定）"},
             ],
             "help": "简单关键字、正则、HTTP 状态码、JSON 字段比较优先用「规则判断」。"},
            {"key": "criteria", "label": "判断标准", "type": "textarea",
             "default": "", "max_len": MAX_PROMPT,
             "show_if": {"judge_mode": ["ai"]},
             "placeholder": "例如：上游数据里出现了未解决的风险或阻塞项",
             "help": "每次执行都按这段标准判断上游数据；满足走绿色出口，"
                     "不满足走红色出口。数据是唯一依据，拿不准按不满足处理。"},
            {"key": "operator", "label": "规则条件", "type": "select",
             "default": "not_empty", "show_if": {"judge_mode": ["rule"]},
             "options": [
                 {"value": "not_empty", "label": "非空"},
                 {"value": "is_empty", "label": "为空"},
                 {"value": "contains", "label": "包含文本"},
                 {"value": "not_contains", "label": "不包含文本"},
                 {"value": "regex", "label": "正则匹配"},
                 {"value": "http_ok", "label": "HTTP 状态码 2xx"},
                 {"value": "http_not_2xx", "label": "HTTP 非 2xx / 异常"},
                 {"value": "json_exists", "label": "JSON 字段存在"},
                 {"value": "json_equals", "label": "JSON 字段等于"},
                 {"value": "json_gt", "label": "JSON 数值大于"},
                 {"value": "json_lt", "label": "JSON 数值小于"},
             ]},
            {"key": "field_path", "label": "JSON 字段路径", "type": "text",
             "default": "", "max_len": 200,
             "show_if": {"judge_mode": ["rule"]},
             "placeholder": "仅 JSON 条件必填，如 data.count 或 items.0.status"},
            {"key": "value", "label": "比较值 / 关键字 / 正则", "type": "text",
             "default": "", "max_len": 1000,
             "show_if": {"judge_mode": ["rule"]},
             "placeholder": "如 error / 200 / \\d{4}-\\d{2}-\\d{2}"},
            {"key": "retry", "label": "失败重试", "type": "number",
             "default": 1, "min": 0, "max": 3,
             "show_if": {"judge_mode": ["ai"]},
             "help": "AI 调用失败（网络抖动/超时）自动重试几次；默认 1 次。"},
        ],
    },
    "ai_generate": {
        "label": "AI 生成",
        "desc": "把上游节点的数据交给模型，按你写的「生成要求」产出内容",
        "tone": "purple",
        "icon": "sparkles",
        "fields": [
            {"key": "prompt", "label": "生成要求", "type": "textarea", "required": True,
             "default": "", "max_len": MAX_PROMPT,
             "placeholder": "例如：根据上游提交记录，写一份简洁的周报，"
                            "分「本周完成 / 进行中 / 风险」三节",
             "help": "每次执行都用这段要求。想改风格直接改这里，不用重新编排。"},
            {"key": "max_chars", "label": "最多输出多少字符", "type": "number",
             "default": 6000, "min": 200, "max": 100_000},
            {"key": "memory", "label": "参考上次产出", "type": "select",
             "default": "off", "options": [
                 {"value": "off", "label": "不参考"},
                 {"value": "last", "label": "带上本任务上一次的产出"},
                 {"value": "other", "label": "引用其他任务的产出"},
             ],
             "help": "开启后每次执行都会把（本任务或指定任务的）最近一次成功运行"
                     "的产出附进提示词，适合「对比上周 / 基于日报写周报」这类增量总结。"},
            {"key": "memory_source", "label": "来源任务名", "type": "text",
             "default": "", "max_len": 120,
             "show_if": {"memory": ["other"]},
             "help": "按名称匹配另一个任务：精确匹配优先，其次包含匹配；"
                     "取它最近一次成功产出。"},
            {"key": "with_tools", "label": "AI 查证", "type": "select",
             "default": "off", "options": [
                 {"value": "off", "label": "只用上游数据"},
                 {"value": "on", "label": "允许 AI 自主查证"},
             ],
             "help": "上游已经接了取数节点时优先用上游（结果稳定可复现）；"
                     "查证适合补充核对——生成过程中 AI 可调用 11 个只读工具"
                     "（查数据库 / 读文件 / 提交记录 / Git 项目 / 待办 / 收件箱 / 监控 / "
                     "屏幕记忆 / GitHub 热榜 / 笔记 / 脱敏抓包异常）自行取数，"
                     "更准但更慢、更耗额度；次数有上限。"},
            {"key": "output_format", "label": "输出格式", "type": "select",
             "default": "text", "options": [
                 {"value": "text", "label": "文本"},
                 {"value": "json", "label": "JSON"},
             ],
             "help": "JSON：产出单个合法 JSON 对象（语法由接口保证），"
                     "下游脚本可直接解析；开启 AI 查证时不生效（工具回合不适用）。"},
            {"key": "retry", "label": "失败重试", "type": "number",
             "default": 1, "min": 0, "max": 3,
             "help": "AI 调用失败（网络抖动/超时）自动重试几次；默认 1 次。"},
        ],
    },
    "shell_run": {
        "label": "执行命令",
        "desc": "在本机跑一条命令（构建 / 查询 / 导出类），输出接给下游；"
                "破坏性命令被安全策略直接拒绝。读文件用「本地取数」、"
                "写文件用「写入文件」、调接口用「HTTP 请求」——"
                "这三个专用节点有安全与编码保障，命令留给它们覆盖不了的场景",
        "tone": "orange",
        "icon": "terminal",
        "fields": [
            {"key": "command", "label": "命令", "type": "textarea", "required": True,
             "default": "", "max_len": MAX_CMD,
             "placeholder": "如 npm run build 或 git -C F:/code/x log --oneline -n 20",
             "help": "每次执行都跑这条。**上游节点的产出会通过标准输入（stdin）"
                     "喂给命令**（如 PowerShell 的 [Console]::In.ReadToEnd() 能读到）；"
                     "没有上游则 stdin 立即到 EOF。写文件要显式 UTF-8"
                     "（PowerShell 用 Set-Content -Encoding UTF8，否则中文变乱码）。"
                     "删除系统文件、格式化、关机、改注册表这类危险命令在落图与"
                     "执行两道门都会被拒绝。"},
            {"key": "cwd", "label": "工作目录", "type": "text", "default": "",
             "placeholder": "留空 = 本项目目录", "max_len": MAX_PATH,
             "picker": "dir",
             "help": "命令在哪个目录里跑（相对路径按本项目目录解析；"
                     "点「选择」按钮选文件夹；凭据目录不可用作工作目录）。"},
            {"key": "timeout_sec", "label": "超时秒数", "type": "number",
             "default": 30, "min": 1, "max": 300,
             "help": "到点自动终止，防命令挂住把整次任务拖死。"},
            {"key": "max_chars", "label": "最多取多少字符", "type": "number",
             "default": 8000, "min": 200, "max": 200_000,
             "help": "超出会截断，避免输出撑爆下游提示词。"},
            {"key": "retry", "label": "失败重试", "type": "number",
             "default": 0, "min": 0, "max": 3,
             "help": "非零退出码通常是确定性问题，重试意义不大；超时类可设 1 次。"},
        ],
    },
    "ssh_exec": {
        "label": "SSH 远端命令",
        "desc": "连接已保存的 SSH 主机（自动支持跳板机与密码库凭据）执行只读/受控命令，把远端输出交给下游分析",
        "tone": "purple",
        "icon": "terminal",
        "fields": [
            {"key": "host_id", "label": "目标 SSH 主机", "type": "text", "required": True,
             "default": "", "max_len": 40,
             "picker": "ssh_host",
             "placeholder": "选择或填写已保存的 SSH 主机 ID",
             "help": "复用「SSH 终端」里的主机配置、跳板机与密码库凭据。"},
            {"key": "command", "label": "远端命令", "type": "textarea", "required": True,
             "default": "", "max_len": MAX_CMD,
             "placeholder": "如 tail -n 80 /var/log/nginx/error.log 或 docker ps --format '{{.Names}} {{.Status}}'",
             "help": "支持 {{today}} / {{event.json.*}} / {{n1.text}} 变量模板；破坏性高危命令在落图与执行两道门均会拦截。"},
            {"key": "timeout_sec", "label": "超时秒数", "type": "number",
             "default": 20, "min": 2, "max": 180,
             "help": "到点自动断开远端执行通道。"},
            {"key": "max_chars", "label": "最多取多少字符", "type": "number",
             "default": 8000, "min": 200, "max": 200_000,
             "help": "远端输出自动脱敏并截断，防撑爆下游提示词。"},
            {"key": "retry", "label": "失败重试", "type": "number",
             "default": 1, "min": 0, "max": 3,
             "help": "网络抖动可设 1 次重试。"},
        ],
    },
    "script_run": {
        "label": "执行脚本",
        "desc": "写一小段脚本在本机跑（多步取数 / 格式转换 / 组合调用），"
                "标准输出即节点产出；脚本全文过危险检查，破坏性内容直接拒绝。"
                "单次读文件用「本地取数」、落盘用「写入文件」——"
                "专用节点有安全与编码保障，脚本留给组合逻辑",
        "tone": "blue",
        "icon": "function",
        "fields": [
            {"key": "language", "label": "脚本语言", "type": "select", "required": True,
             "default": "python", "options": [
                 {"value": "python", "label": "Python（用系统解释器）"},
                 {"value": "javascript", "label": "JavaScript（需本机装了 Node.js 并加入 PATH）"},
             ],
             "help": "Python 优先用安装版捆绑的解释器（release 已内置），"
                     "未捆绑时走本机系统 Python；"
                     "JavaScript 需要本机装了 Node.js 并加入 PATH。"},
            {"key": "script", "label": "脚本", "type": "textarea", "required": True,
             "default": "", "max_len": MAX_SCRIPT,
             "placeholder": "例如：打印当前目录下最大的 5 个文件 / 汇总多个日志文件…",
             "help": "每次执行都跑这段，print / console.log 的输出就是节点产出；"
                     "**上游节点的产出从标准输入（stdin）读**（sys.stdin.read()），"
                     "没有上游则立即读到空串。删系统文件、格式化、关机这类破坏性"
                     "内容在落图与执行两道门都会被拒绝。"},
            {"key": "cwd", "label": "工作目录", "type": "text", "default": "",
             "placeholder": "留空 = 本项目目录", "max_len": MAX_PATH,
             "picker": "dir",
             "help": "脚本在哪个目录里跑（相对路径按本项目目录解析；"
                     "点「选择」按钮选文件夹；凭据目录不可用作工作目录）。"},
            {"key": "timeout_sec", "label": "超时秒数", "type": "number",
             "default": 30, "min": 1, "max": 300,
             "help": "到点自动终止，防脚本挂住把整次任务拖死。"},
            {"key": "max_chars", "label": "最多取多少字符", "type": "number",
             "default": 8000, "min": 200, "max": 200_000,
             "help": "超出会截断，避免输出撑爆下游提示词。"},
            {"key": "retry", "label": "失败重试", "type": "number",
             "default": 0, "min": 0, "max": 3,
             "help": "失败后自动重试几次（0 = 不重试）；超时类命令可设 1 次。"},
        ],
    },
    "create_todo": {
        "label": "创建待办",
        "desc": "把上游产出（或指定标题）直接写入「待办」列表，形成闭环",
        "tone": "green",
        "icon": "check",
        "fields": [
            {"key": "title", "label": "待办标题", "type": "text",
             "default": "", "max_len": 120,
             "placeholder": "留空则取上游产出首行",
             "help": "若上游有多行，正文自动放入待办备注中。"},
            {"key": "due_days", "label": "截止偏移（天）", "type": "number",
             "default": 0, "min": 0, "max": 365,
             "help": "0 = 今天，1 = 明天；留空或 0 默认今日。"},
        ],
    },
    "append_note": {
        "label": "写入笔记",
        "desc": "把上游产出新建为 Markdown 笔记，或追加到同名笔记末尾",
        "tone": "blue",
        "icon": "note",
        "fields": [
            {"key": "title", "label": "笔记标题", "type": "text",
             "default": "", "max_len": 120,
             "placeholder": "留空则按「自动化 · YYYY-MM-DD」命名"},
            {"key": "mode", "label": "写入方式", "type": "select",
             "default": "create", "options": [
                 {"value": "create", "label": "新建笔记"},
                 {"value": "append", "label": "追加到最近同名笔记"},
             ]},
        ],
    },
    "write_inbox": {
        "label": "存入收件箱",
        "desc": "把上游产出写入「统一收件箱」，方便后续人工整理转存",
        "tone": "cyan",
        "icon": "inbox",
        "fields": [
            {"key": "title", "label": "收件标题", "type": "text",
             "default": "", "max_len": 100,
             "placeholder": "留空则取上游产出首行（支持 {{today}}）"},
        ],
    },
    "transform": {
        "label": "数据处理",
        "desc": "零 Token 确定性数据加工：JSON 提取、正则提取、行过滤、HTML 去标签、"
                "行数统计或变量模板拼装",
        "tone": "cyan",
        "icon": "filter",
        "fields": [
            {"key": "mode", "label": "处理方式", "type": "select", "required": True,
             "default": "template", "options": [
                 {"value": "template", "label": "变量模板拼装（{{today}} / {{upstream}} / {{n1.json.a}}）"},
                 {"value": "json_extract", "label": "JSON 路径提取（如 data.items.0.title）"},
                 {"value": "regex_extract", "label": "正则提取匹配项"},
                 {"value": "filter_lines", "label": "按关键字/正则过滤行"},
                 {"value": "count_lines", "label": "统计行数与字符数（输出 JSON）"},
                 {"value": "strip_html", "label": "HTML 去标签转纯文本"},
                 {"value": "pretty_json", "label": "JSON 格式化美化"},
             ]},
            {"key": "expression", "label": "表达式 / 模板", "type": "textarea",
             "default": "", "max_len": MAX_PROMPT,
             "placeholder": "如 data.list 或 ERROR|WARN 或 今日({{today}})共 {{n1.json.count}} 条",
             "help": "template 模式下支持 {{today}} / {{yesterday}} / {{now}} / {{weekday}} / "
                     "{{upstream}} / {{节点id}} / {{节点id.json.字段路径}}。"},
            {"key": "max_chars", "label": "最多输出字符", "type": "number",
             "default": 8000, "min": 200, "max": 200_000},
        ],
    },
    "foreach": {
        "label": "批量处理",
        "desc": "把上游列表（按行或 JSON 数组）拆开，逐条执行模板渲染、建待办、"
                "存收件箱、HTTP GET 或单条 AI 处理（最多 30 条）",
        "tone": "blue",
        "icon": "batch",
        "fields": [
            {"key": "split_mode", "label": "拆分方式", "type": "select", "required": True,
             "default": "lines", "options": [
                 {"value": "lines", "label": "按换行拆分（忽略空行）"},
                 {"value": "json_array", "label": "按 JSON 数组拆分"},
             ]},
            {"key": "json_path", "label": "JSON 数组路径", "type": "text",
             "default": "", "max_len": 200,
             "show_if": {"split_mode": ["json_array"]},
             "placeholder": "如 data.items（留空表示根节点本身是数组）"},
            {"key": "action", "label": "每条执行", "type": "select", "required": True,
             "default": "template", "options": [
                 {"value": "template", "label": "模板拼装（零 Token）"},
                 {"value": "create_todo", "label": "逐条创建待办"},
                 {"value": "write_inbox", "label": "逐条存入收件箱"},
                 {"value": "http_get", "label": "逐条发起 HTTP GET"},
                 {"value": "ai_each", "label": "逐条交给 AI 处理"},
             ]},
            {"key": "template", "label": "条目模板 / URL / 提示词", "type": "textarea",
             "required": True, "default": "{{item}}", "max_len": MAX_PROMPT,
             "placeholder": "支持 {{index}}、{{item}}、{{item.title}}、{{today}}",
             "help": "动作是 HTTP GET 时填 URL 模板；是 AI 处理时填单条处理要求。"},
            {"key": "max_items", "label": "最多处理条数", "type": "number",
             "default": 10, "min": 1, "max": 30,
             "help": "硬上限 30 条，避免误操作刷爆待办或 Token。"},
        ],
    },
}

# 单入（所有类型）：不支持多上游合并语义之外的东西，节点按拓扑序串行执行。
# 出口数默认 1；condition 有两个出口（满足/不满足），由类型自带声明。
# 保留字段是为了前端能画出「输入口 / 输出口」圆点。
for _spec in NODE_TYPES.values():
    _spec.setdefault("inputs", 1)
    _spec.setdefault("outputs", 1)

DEFAULT_NODE_TYPE = "local_fetch"

# ---------- 敏感路径拒读 ----------

# 编译期由 AI 生成 path、执行期无人值守跑——所以不能只靠「用户会看一眼」。
# 这些模式一律拒绝：模型再合理也不该把私钥/凭据读出来发给它自己。
_SENSITIVE_DIRS = (".ssh", ".aws", ".gnupg", ".kube", ".docker", ".config/gcloud")
_SENSITIVE_NAMES = (
    "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", ".env", ".netrc",
    ".npmrc", ".pgpass", ".git-credentials", "credentials", "shadow", "passwd",
)
_SENSITIVE_SUFFIX = (".pem", ".key", ".pfx", ".p12", ".keystore", ".jks")

_RE_SENSITIVE = re.compile(
    r"(^|[/\\])(" + "|".join(re.escape(d) for d in _SENSITIVE_DIRS) + r")([/\\]|$)",
    re.IGNORECASE,
)


class GraphInvalid(ValueError):
    """图不合法（结构错、有环、参数越界）。消息直接给用户看。"""


# ---------- 危险命令拒跑 ----------

# shell_run 能操作本机，但执行期是无人值守的（定时触发），命令还可能由 AI 在
# 编译期生成——所以用确定性规则在「落图」（normalize）与「执行」（auto_engine）
# 两道门上直接拒绝，不靠模型自觉、也不靠用户会看一眼。
#
# 取舍：**宁可误杀，不可放行**（echo 里带 rm -rf 字样也会被拒）；规则只收
# 破坏性 / 不可逆操作，日常构建、查询、导出一律放行。规则是底线不是全部——
# 图本身仍要经用户在画布上确认才保存。

_DANGER_RULES = (
    # 递归 / 强制删除
    (re.compile(r"\brm\s+-[a-z]*[rf][a-z]*\b", re.I), "递归或强制删除文件（rm -r/-f）"),
    (re.compile(r"\b(?:rd|rmdir)\s+/s\b", re.I), "递归删除目录（rd /s）"),
    (re.compile(r"\b(?:del|erase)\b[^\r\n]*\s/[a-z]*s(?=\s|$)", re.I),
     "递归删除文件（del /s）"),
    (re.compile(r"\bremove-item\b[^\r\n]*-recurse\b", re.I),
     "递归删除（Remove-Item -Recurse）"),
    (re.compile(r"\bshred\b", re.I), "抹除文件内容（shred）"),
    # 磁盘级破坏
    (re.compile(r"(?:^|\s)format\s+[a-z]:", re.I), "格式化磁盘（format 盘符）"),
    (re.compile(r"(?:^|\s)format\b[^\r\n]*/fs:", re.I), "格式化磁盘（format /fs:）"),
    (re.compile(r"\bdiskpart\b", re.I), "磁盘分区操作（diskpart）"),
    (re.compile(r"\bmkfs\w*", re.I), "格式化文件系统（mkfs）"),
    (re.compile(r"\bdd\b[^\r\n]*\bof=/dev/", re.I), "低级写块设备（dd of=/dev/…）"),
    (re.compile(r"\bcipher\b\s+/w", re.I), "擦除磁盘剩余空间（cipher /w）"),
    # 关机 / 重启
    (re.compile(r"\bshutdown\b", re.I), "关机或重启（shutdown）"),
    (re.compile(r"\b(?:restart|stop)-computer\b", re.I), "关机或重启（PowerShell）"),
    # 注册表 / 引导 / 日志 / 卷影 / 服务
    (re.compile(r"\breg\s+(?:delete|import|restore)\b", re.I), "修改注册表（reg）"),
    (re.compile(r"\bregedit\b", re.I), "注册表编辑（regedit）"),
    (re.compile(r"\bbcdedit\b", re.I), "修改引导配置（bcdedit）"),
    (re.compile(r"\bvssadmin\s+delete\b", re.I), "删除卷影副本（vssadmin delete）"),
    (re.compile(r"\bwevtutil\s+cl\b", re.I), "清空事件日志（wevtutil cl）"),
    (re.compile(r"\bsc\s+delete\b", re.I), "删除系统服务（sc delete）"),
    # 账号提权
    (re.compile(r"(?:^|\s)net\s+localgroup\s+administrators\b", re.I),
     "修改管理员组（net localgroup administrators）"),
    (re.compile(r"\bnet\s+user\b[^\r\n]*/add\b", re.I), "新建系统用户（net user /add）"),
    (re.compile(r"\bstart-process\b[^\r\n]*-verb\s+runas\b", re.I),
     "以管理员身份提权（runas）"),
    # 下载即执行 / 混淆执行
    (re.compile(r"\|\s*(?:sh|bash|zsh)\b", re.I), "下载脚本直接执行（… | sh）"),
    (re.compile(r"\b(?:iex|invoke-expression)\b", re.I), "执行字符串代码（Invoke-Expression）"),
    (re.compile(r"\bcertutil\b[^\r\n]*-urlcache\b", re.I), "用 certutil 下载文件"),
    (re.compile(r"\bbitsadmin\b[^\r\n]*/transfer\b", re.I), "用 bitsadmin 下载文件"),
    (re.compile(r"\bpowershell\b[^\r\n]*\s-e(?:nc|ncodedcommand)?\s+[A-Za-z0-9+/=]{16,}",
                re.I), "编码混淆的 PowerShell 命令（-EncodedCommand）"),
    # 破坏工作区的 git 操作（丢掉未提交的改动不可逆）
    (re.compile(r"\bgit\s+reset\s+--hard\b", re.I), "丢弃本地改动（git reset --hard）"),
    (re.compile(r"\bgit\s+clean\b[^\r\n]*-[a-z]*[fdx][a-z]*", re.I),
     "删除未跟踪文件（git clean）"),
    # 系统目录 + 删除动词（兜底：目标敏感就算动词变体没单列也拦）
    (re.compile(
        r"(?:^|\s)(?:rm|del|erase|rd|rmdir|remove-item)\b[^\r\n]*"
        r"(?:/etc/|/usr/|/bin/|/boot/|/var/|"
        r"c:[\\/]windows|c:[\\/]program files|%windir%|system32)",
        re.I), "删除系统目录下的文件"),
    # 脚本级删除：script_run 的**源码全文**也过这张表（命令行扫描拦不住的
    # 库级递归删除在这里补上；再刁钻的拼接绕过依然依赖「用户在画布上过眼」）
    (re.compile(r"\bshutil\.rmtree\b", re.I), "递归删除目录（shutil.rmtree）"),
    (re.compile(r"\bfs\.rm(?:Sync)?\b[^\r\n]*recursive", re.I),
     "递归删除（fs.rm recursive）"),
    (re.compile(r"\brimraf\b", re.I), "递归删除（rimraf）"),
    # fork 炸弹
    (re.compile(r":\(\)\s*\{"), "fork 炸弹"),
)


def command_reject_reason(command: str) -> str:
    """危险命令判定：返回拒绝理由，空串 = 放行。

    落图（normalize）与执行（auto_engine._exec_shell）两处都调它——
    安全闸门允许冗余，别因为「normalize 已经查过」就把执行端那道删掉。
    """
    text = str(command or "")
    if not text.strip():
        return ""
    for pattern, reason in _DANGER_RULES:
        if pattern.search(text):
            return reason
    return ""


def node_types() -> list:
    """给前端与提示词用的节点类型清单（序列化安全，不带函数）。"""
    out = []
    for key, spec in NODE_TYPES.items():
        out.append({
            "type": key,
            "label": spec["label"],
            "desc": spec["desc"],
            "tone": spec["tone"],
            "icon": spec["icon"],
            "inputs": spec["inputs"],
            "outputs": spec["outputs"],
            "fields": [dict(f) for f in spec["fields"]],
        })
    return out


def describe_for_prompt() -> str:
    """把类型清单压成给模型看的文字——只讲「有哪些类型、每个字段是什么」。"""
    lines = []
    for key, spec in NODE_TYPES.items():
        lines.append(f"- {key}（{spec['label']}）：{spec['desc']}")
        for f in spec["fields"]:
            bits = [f"字段 {f['key']}（{f['label']}，{f['type']}"]
            if f.get("options"):
                bits.append("，取值：" + "/".join(o["value"] for o in f["options"]))
            if f.get("required"):
                bits.append("，必填")
            if f.get("show_if"):
                cond = "、".join(f"{k}={v}" for k, v in f["show_if"].items())
                bits.append(f"，仅当 {cond} 时有效")
            if f.get("help"):
                bits.append(f"，{f['help']}")
            lines.append("".join(bits) + "）")
    return "\n".join(lines)


def default_params(type_key: str) -> dict:
    spec = NODE_TYPES.get(type_key)
    if not spec:
        return {}
    out = {}
    for f in spec["fields"]:
        if f["type"] == "number":
            out[f["key"]] = int(f.get("default") or 0)
        else:
            out[f["key"]] = str(f.get("default") or "")
    return out


def clean_params(type_key: str, raw) -> dict:
    """按注册表清洗参数：只留声明过的键，类型归一，数值夹到区间内。"""
    spec = NODE_TYPES.get(type_key)
    if not spec:
        raise GraphInvalid(f"未知的节点类型：{type_key}")
    src = raw if isinstance(raw, dict) else {}
    out = {}
    for f in spec["fields"]:
        key = f["key"]
        value = src.get(key, f.get("default"))
        if f["type"] == "number":
            try:
                num = int(float(value))
            except (TypeError, ValueError):
                num = int(f.get("default") or 0)
            lo = int(f.get("min", 0))
            hi = int(f.get("max", 10 ** 9))
            out[key] = max(lo, min(hi, num))
        elif f["type"] == "select":
            allowed = [o["value"] for o in (f.get("options") or [])]
            text = str(value or "")
            out[key] = text if text in allowed else str(f.get("default") or
                                                       (allowed[0] if allowed else ""))
        else:
            text = str(value or "").strip()
            limit = int(f.get("max_len") or 2000)
            out[key] = text[:limit]
    return out


def new_node(type_key: str, node_id: str, x: int = 0, y: int = 0, **overrides) -> dict:
    spec = NODE_TYPES.get(type_key)
    if not spec:
        raise GraphInvalid(f"未知的节点类型：{type_key}")
    params = default_params(type_key)
    params.update({k: v for k, v in overrides.items() if k in params})
    return {
        "id": str(node_id)[:MAX_ID],
        "type": type_key,
        "title": str(overrides.get("title") or spec["label"])[:MAX_TITLE],
        "x": int(x),
        "y": int(y),
        "params": params,
    }


def _clean_node(raw, index: int) -> dict:
    if not isinstance(raw, dict):
        raise GraphInvalid(f"第 {index + 1} 个节点不是对象")
    type_key = str(raw.get("type") or "")
    if type_key not in NODE_TYPES:
        raise GraphInvalid(f"第 {index + 1} 个节点类型未知：{type_key or '（空）'}")
    node_id = str(raw.get("id") or "").strip()
    if not node_id:
        raise GraphInvalid(f"第 {index + 1} 个节点缺少 id")
    if len(node_id) > MAX_ID:
        raise GraphInvalid(f"节点 id 过长：{node_id[:20]}…")
    try:
        x = int(float(raw.get("x") or 0))
        y = int(float(raw.get("y") or 0))
    except (TypeError, ValueError):
        x = y = 0
    title = str(raw.get("title") or "").strip()[:MAX_TITLE] or NODE_TYPES[type_key]["label"]
    out = {"id": node_id, "type": type_key, "title": title,
           "x": x, "y": y, "params": clean_params(type_key, raw.get("params"))}
    if raw.get("disabled"):
        out["disabled"] = True
    return out


def _clean_edge(raw, index: int, ids: set) -> dict:
    if not isinstance(raw, dict):
        raise GraphInvalid(f"第 {index + 1} 条连线不是对象")
    src = str(raw.get("from") or "").strip()
    dst = str(raw.get("to") or "").strip()
    if not src or not dst:
        raise GraphInvalid(f"第 {index + 1} 条连线缺少起点或终点")
    if src not in ids or dst not in ids:
        raise GraphInvalid(f"连线指向了不存在的节点：{src} → {dst}")
    if src == dst:
        raise GraphInvalid(f"节点不能连到自己：{src}")
    # branch 只对 condition 节点的出口有意义（yes=满足 / no=不满足）；
    # 普通连线该字段为空串，执行器不会按分支裁剪它们。
    branch = str(raw.get("branch") or "").strip()
    return {"id": str(raw.get("id") or f"e{index + 1}")[:MAX_ID], "from": src,
            "to": dst, "branch": branch if branch in ("yes", "no") else ""}


def normalize(graph, limits=None) -> dict:
    """清洗成规范图并做结构校验；不合法抛 GraphInvalid。

    「规范」的含义：节点 id 唯一、参数已按注册表归一、连线去重且成环即报错。
    调用方（API / 执行器）拿到的永远是可直接执行的图。

    limits = (max_nodes, max_edges)：数量闸由上层从设置算好传进来（本模块
    不引用 settings_contract——「纯标准库、不碰 storage」的依赖方向），不传
    用内置 MAX_NODES/MAX_EDGES。传 NO_LIMIT 表示**这一侧不查数量**：存量图
    在执行 / 载入 / 作为改图底稿时不该被拦（用户事后把上限调小，不该让已经
    保存的任务跑不动），闸只在「新图落库」处生效。
    """
    max_nodes, max_edges = (limits if isinstance(limits, (tuple, list))
                            and len(limits) == 2 else (MAX_NODES, MAX_EDGES))
    raw = graph if isinstance(graph, dict) else {}
    raw_nodes = raw.get("nodes")
    raw_edges = raw.get("edges")
    nodes_in = raw_nodes if isinstance(raw_nodes, list) else []
    edges_in = raw_edges if isinstance(raw_edges, list) else []
    if not nodes_in:
        raise GraphInvalid("任务里至少要有 1 个节点")
    if len(nodes_in) > max_nodes:
        raise GraphInvalid(f"节点数不能超过 {max_nodes} 个")
    if len(edges_in) > max_edges:
        raise GraphInvalid(f"连线数不能超过 {max_edges} 条")

    nodes, seen = [], set()
    for i, item in enumerate(nodes_in):
        node = _clean_node(item, i)
        if node["id"] in seen:
            raise GraphInvalid(f"节点 id 重复：{node['id']}")
        seen.add(node["id"])
        if node["type"] in ("shell_run", "script_run", "ssh_exec"):
            key = "script" if node["type"] == "script_run" else "command"
            reason = command_reject_reason(node["params"].get(key))
            if reason:
                raise GraphInvalid(
                    f"第 {i + 1} 个节点的{'命令' if key == 'command' else '脚本'}"
                    f"被安全策略拒绝：{reason}")
        nodes.append(node)

    edges, pairs = [], set()
    for i, item in enumerate(edges_in):
        edge = _clean_edge(item, i, seen)
        pair = (edge["from"], edge["to"])
        if pair in pairs:
            continue                      # 重复连线静默去掉，不算错误
        pairs.add(pair)
        edges.append(edge)

    graph_out = {"nodes": nodes, "edges": edges}
    topo_order(graph_out)                 # 有环在这里抛
    return graph_out


def upstream_map(graph) -> dict:
    """node_id → [上游 id]（按边出现顺序，保持稳定）。"""
    ups = {n["id"]: [] for n in graph.get("nodes") or []}
    for edge in graph.get("edges") or []:
        ups.setdefault(edge["to"], []).append(edge["from"])
    return ups


def topo_order(graph) -> list:
    """Kahn 拓扑排序，返回节点 id 的执行顺序；有环抛 GraphInvalid。

    同一层内按节点在数组里的原始下标排序——保证同一张图每次执行顺序一致
    （否则「可复现」就是空话）。
    """
    nodes = graph.get("nodes") or []
    index = {n["id"]: i for i, n in enumerate(nodes)}
    indeg = {n["id"]: 0 for n in nodes}
    outs = {n["id"]: [] for n in nodes}
    for edge in graph.get("edges") or []:
        if edge["from"] not in indeg or edge["to"] not in indeg:
            continue
        outs[edge["from"]].append(edge["to"])
        indeg[edge["to"]] += 1
    ready = sorted([nid for nid, d in indeg.items() if d == 0], key=lambda i: index[i])
    order = []
    while ready:
        nid = ready.pop(0)
        order.append(nid)
        for nxt in sorted(outs[nid], key=lambda i: index[i]):
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
        ready.sort(key=lambda i: index[i])
    if len(order) != len(nodes):
        stuck = [nid for nid in indeg if nid not in order]
        raise GraphInvalid("节点之间存在循环依赖，无法确定执行顺序：" + "、".join(stuck[:5]))
    return order


def path_is_sensitive(path: str) -> bool:
    """判断路径是否落在凭据区。执行前拦一道，避免把私钥喂给模型。"""
    text = str(path or "").strip().replace("\\", "/")
    if not text:
        return False
    if _RE_SENSITIVE.search(text):
        return True
    name = posixpath.basename(text).lower()
    if name in _SENSITIVE_NAMES:
        return True
    return name.endswith(_SENSITIVE_SUFFIX)


def path_reject_reason(path: str, guard_dirs=()) -> str:
    """自动化文件边界的单一闸门：凭据区 → 日迹数据目录（根及内部）。

    返回拒绝原因短语（空串 = 放行），调用方拼进自己的报错文案。
    `guard_dirs` 由调用方按运行环境算好传进来——本模块保持纯标准库，
    不自己去读标记文件/环境变量（见模块 docstring 的依赖方向）。

    为什么数据目录连**读**一起拒：库里存着 LLM Key / SMTP 密码
    （DPAPI 加密，同用户进程仍可解，见 secrets.py），read_file 把 vigil.db
    读出来再解开就等于把密钥拼进 ai_generate 的提示词、发给模型厂商；save_file 能覆盖
    库文件/笔记附件/备份。文件管理 API 的写闸只拦数据目录**根**（人在
    界面上逐项看着操作），自动化是无人值守 + 产出直接进提示词，口径更严：
    根及内部全拒。项目工作目录、其它用户目录不在拒绝范围——取数、写产出
    是自动化的正当能力，只拦数据目录与凭据区。已知残余风险：shell_run /
    script_run 无法沙箱化，命令/脚本仍能读写数据目录（危险命令闸门挡得住
    破坏、挡不住 `type vigil.db` 这类读取），见 auto_engine 的边界注记。
    """
    if not str(path or "").strip():
        return ""            # 空路径由调用方自己报「没有填写」，别当 cwd 处理
    if path_is_sensitive(path):
        return "凭据类路径"
    text = _norm_for_compare(path)
    for root in guard_dirs:
        base = _norm_for_compare(root)
        if not base:
            continue
        # 前缀比较必须带分隔符：`…/vigil` 管不到 `…/vigilx` 这类同前缀兄弟目录
        if text == base or text.startswith(base.rstrip("\\/") + os.sep):
            return "日迹数据目录内的路径"
    return ""


def _norm_for_compare(path) -> str:
    """路径比较口径：展开 ~ → 绝对化 → 大小写/斜杠归一（Windows 不分大小写）。"""
    text = str(path or "").strip()
    return os.path.normcase(os.path.abspath(os.path.expanduser(text))) if text else ""


def summarize(graph) -> str:
    """一行摘要，给任务列表用。"""
    nodes = (graph or {}).get("nodes") or []
    if not nodes:
        return "（空流程）"
    labels = []
    for node in nodes[:4]:
        spec = NODE_TYPES.get(node.get("type") or "")
        labels.append(node.get("title") or (spec["label"] if spec else node.get("type")))
    text = " → ".join(str(x) for x in labels)
    return text + (f" 等 {len(nodes)} 步" if len(nodes) > 4 else "")
