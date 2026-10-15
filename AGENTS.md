# AGENTS.md — 日迹 Daymark / vigil 开发约定

给后续迭代者（人和 Agent）看的「新代码放哪、怎么写、怎么加」速查。架构总览见 `README.md`。

**动手写代码前先读「开发规则」一节**——那是代码质量 / 设计模式 / 架构演进的硬要求；本节其余部分是各域的落点与形状细节。

## 项目定位（改代码前先对齐）

- **本地优先、单人 Windows 工具**：主路径尽量少依赖（好装、好排查），但**不再禁止第三方库**——引入前说清用途，并保证「缺这个包时主路径照样能跑」（可选能力一律 try-import + 降级，见后端约定）。
- 数据在本地 SQLite 单文件；云端只做多设备同步，不是多租户服务。
- 对外名「日迹 Daymark」，包名/数据目录仍是 `vigil`。

## 分层与新代码落点

```
入口 vigil.py / desktop.py
  → vigil/app.py          HTTP 分发（静态/流式/JSON + 跨站/密码）
  → vigil/api/            路由门面（__init__.py）+ 各域 handler（api/*.py Mixin）
  → 领域模块              reports / notes / sync / checker / scheduler / …
  → vigil/tools/          重依赖工具（图片/视频/音频/OCR/PDF/二维码/AI 引擎）
  → vigil/novels/         小说创作链（__init__.py 即原 novels.py）
  → vigil/desktop/        桌面壳（__init__.py 即原 desktop.py）
  → vigil/storage/        SQLite + 文件（__init__.py 即原 storage.py 门面）
  → vigil/paths.py        资源路径唯一真源（仓库根 / 打包根 / 模型目录）
```

**目录约定（2026-10 整理）**：域实现收进同名子包，**门面模块名保持不变**——`vigil.api` / `vigil.novels` / `vigil.desktop` / `vigil.storage` 都仍是合法导入路径（`from vigil.storage import Storage`、`mock.patch("vigil.novels.card_match_score")` 全部照旧）。跨域引用一律绝对导入或 `..`，同包内用 `.`。新增域模块时**别把可选依赖的 import 提到模块顶层**（缺包即降级是硬约束）。

| 要加什么      | 放哪                                                                                            |
| --------- | --------------------------------------------------------------------------------------------- |
| 新 REST 接口 | 对应域 `vigil/api/<域>.py` 的 Mixin 方法 + 在 `vigil/api/__init__.py` 的 `routes` 加一行正则                |
| 新定时任务     | `scheduler.py` 的 `_loop` 周期表（写清间隔与防重）                                                         |
| 新业务表      | `vigil/storage/schema.py` 的 SCHEMA + 对应 `vigil/storage/<域>.py`；全文检索补 FTS 触发器                  |
| 新设置项      | **先改 `settings_contract.py`**（见下节），再接到 `vigil/api/settings.py` 与前端面板                          |
| 新前端页面     | `frontend/src/pages/` + `frontend/src/lib/routes.js` 注册 + `App.jsx` lazy/渲染分支                 |
| 新设置面板     | `frontend/src/pages/settings/panels/` + `settingsMeta.js` 分组                                  |
| 新通用组件     | `frontend/src/components/`；域内逻辑放 `frontend/src/features/<域>/`；设计令牌在 `frontend/src/styles/`    |
| 新热键小窗     | 参照 `frontend/src/entries/quick.jsx` / `vigil/desktop/feature_windows.py` 的隐藏复用模式              |
| 图片/视频工具   | 业务在 `vigil/tools/image_tools.py` / `video_tools.py`，HTTP 在 `vigil/api/images.py` / `video.py` |

**别放错：**

- `vigil/api/settings.py` 只管设置读写、头像、通知测试——图片处理在 `vigil/api/images.py`。
- `App.jsx` 只做壳（会话/路由/守卫/页面装配）；侧栏 `components/SideNav.jsx`、顶栏 `components/TopBar.jsx`、路由表 `lib/routes.js` 已拆出，别再塞回去。
- 同步游标/设备信息在 `sync_state` 表，**不要**放进 `settings`（`set_setting` 是整值覆盖，会互相踩）。
- **别改门面模块名**：`vigil.api` / `vigil.novels` / `vigil.desktop` / `vigil.storage` 必须继续可导入——测试与 `mock.patch("…")` 的字符串目标大量依赖它；把域实现挪进子包时，门面要留在原位（或做成包的 `__init__.py`）。

## 开发规则（代码质量 / 设计模式 / 架构演进）

> 这一节管「**怎么写**」；新代码放哪见上节，各域的具体形状见下节。
>   
> 规则对**新代码与正在改动的代码**生效；存量不达标不是你的错，但**别在旁边继续堆**。

### 三条底线

1. **先读再写**：动手前读 `README.md` 架构章 + 本文件对应节 + 相邻实现。新概念先全仓 `grep` 一遍——**同一件事只允许一种实现**（`card_match_score` / `_resolve_chapter` / `_claim_novel_job` 都是这种"唯一实现"，别再写第二个）。
2. **改动必须可验证**：有相关测试就跑（见「测试」节）；**没有就先补特征测试**（固定输入 → 快照输出）再动逻辑。"我跑了一遍看着没问题"不算验证。
3. **一次一件事**：重构与功能改动分开提交；**文件搬家/改名与逻辑修改分开**。混在一起，出问题就无法回滚。

### 代码质量硬指标（可检查，不是口号）

| 项     | 目标   | 超了怎么办                                                             |
| ----- | ---- | ----------------------------------------------------------------- |
| 单函数行数 | ~60  | 按「取数 → 计算 → 落库」拆三段                                                |
| 单文件行数 | ~800 | 按域拆子包/兄弟模块，**保留门面转发层**（方法见 `docs/REFACTOR_LOG_2026-10-14.md` 第四节） |
| 缩进层级  | ≤4   | 用早返回（early return）压平，别用嵌套 `if` 堆塔                                 |
| 函数参数  | ~6   | 收成一个 dict / 上下文对象（`cfg`、`ctx` 这种）                                 |

- **禁止裸 `except`**：`except Exception` 必须跟具体处理（降级 / 重试 / 转换）**并写日志**，不许 `pass` 吞掉。存量 432 处是历史债，**新代码不许再加**。
- **禁止静默失败**：降级、跳过、解析失败都要留痕——写日志，或经回执/接口告诉用户（参照下文的「收尾降级不许静默」「前端轮询失败不许静默」）。**用户看不见的失败 = 迟早变成"玄学 bug"。**
- **默认值单源**：不许在调用点写死魔法默认值，一律 `settings_contract.DEFAULTS` + `storage.get_setting(domain)` 回落（见「设置契约」）。
- **命名**：模块名 = 域；函数名 = 动词短语；布尔用 `is_` / `has_` / `should_`；内部用 `_` 前缀。**别用 `data` / `info` / `tmp` 这类无信息词**。
- **注释写"为什么"**：代码说"是什么"，注释说"为什么这么写"。反直觉的取舍、踩过的坑、外部约束（厂商行为 / Win32 限制 / 浏览器怪癖）必须写清——本文件里那些「真实反馈」「踩过一次」就是范例。
- **新模块头写 docstring**：职责 + 依赖方向 + 可选依赖（缺包时的降级点）。

### 设计模式：沿用现有的，不要另起一套

**判据：引入新抽象之前，先问「现有的哪个模式装得下它」。** 本项目已成型的模式：

| 模式                                 | 项目里的落点                                                                                 | 新增时怎么做                                           |
| ---------------------------------- | -------------------------------------------------------------------------------------- | ------------------------------------------------ |
| **门面 Facade**                      | `vigil.api` / `vigil.novels` / `vigil.desktop` / `vigil.storage` 的 `__init__.py`       | 子包内部随便重组，**门面导出名不动**                             |
| **Mixin 组合**                       | `vigil/api/*.py`、`vigil/storage/*.py` 每域一个 Mixin                                       | 新域 = 加一个 Mixin + `api/__init__.py` 的 `routes` 一行 |
| **注册表 Registry**                   | `_THINK_SPECS`、`_JSON_MODE_PROVIDERS`、`TOOL_REGISTRY`、`_VIDEO_MIME`、`launcher.ACTIONS` | 新能力 = **加表项**，不改主流程（`if` 分支四处扩散就是没用好它）           |
| **适配器 + 降级 Adapter / Null Object** | 可选依赖 `try: import … except ImportError:` → 内置实现或跳过；`deps.py` 统一安装入口                    | 新可选能力**必须能降级**，主路径不许挂                            |
| **策略 Strategy**                    | `settings_contract.llm_config(storage, scene)` 按场景取配置；`novels._ACTIONS` 按动作取参数         | 差异收进配置表，别散成 `if provider == …`                   |
| **模板方法 Template Method**           | `run_chapter_flow` / `run_generation_action` 的编排骨架 + 注入 `reporter` / `should_stop`     | 新流程复用骨架，靠注入点定制                                   |
| **契约测试 Contract**                  | `BLOCKING_TYPES`、settings payload 的文本契约测试                                              | 跨前后端的形状**必须**补一条                                 |
| **单飞 / 幂等 Single-flight**          | `_AUTO_REVIEW_TIMERS` 防抖、`sync` 单飞线程、`_migrate()` 幂等迁移                                 | 定时 / 可重复触发的逻辑一律做防重                               |

**反模式（明确禁止）**：

- **为模式而模式**：只有一个实现、且看不到第二个出现迹象时，不要提前抽接口 / 工厂 / 基类。**抽象的成本必须由第二个具体需求来偿还。**
- **同一件事两套写法**：出现第二套就必须合并成一套（历史上 `.set-mini-btn`、`NovelSidePanel`、`.ai-changebar` 都是这么删掉的）。
- **循环依赖**：领域层不许 import `api/` 或 `desktop/`；同包内用 `.`，跨包用绝对导入或 `..`。
- **把可选依赖提到模块顶层**：`import numpy` 这类放函数内或 try-import，否则缺包即整链挂（见「已知可选依赖基线」）。

### 架构健壮性 / 可持续演进

- **依赖方向单向**：入口 → `app.py` → `api/` → 领域模块 → `storage/` / `tools/`。反向引用是架构腐烂的起点。
- **路径推算单源（`vigil/paths.py`）**：定位仓库根 / 打包根 / 资源与模型目录**一律走 `paths`**（`repo_root()` / `app_dir()` / `static_dir()` / `assets_dir()` / `models_dir()` / `model_dirs()`），**不许**在自己文件里写 `os.path.dirname(os.path.dirname(os.path.abspath(__file__)))` 数层数。2026-10 重构搬模块（`vigil/desktop.py` → `vigil/desktop/__init__.py`、`vigil/colorizer.py` → `vigil/tools/colorizer.py`、`vigil/desktop_runtime.py` → `vigil/desktop/runtime.py`）时，`__file__` 深了一层，**托盘图标、5 个 AI 模型、旧数据迁移**全部静默失效——因为都有「找不到就降级」的兜底，不报错只丢功能。守卫在 `tests/test_paths.py`（含「包内不许自己数层数」的架构守卫）。
- **数据库演进**：新表进 `vigil/storage/schema.py` 的 SCHEMA（全文检索补 FTS 触发器）；改列走 `_migrate()` **幂等**迁移，**绝不手改用户库**。
- **设置演进**：五步契约走全（见下节），漏一步 = 用户保存了也不生效。
- **接口演进**：REST 路由是显式表，新增就加一行；**破坏性变更保留旧路径或做重定向**（前端同理，见 `parseHashRoute` 的旧链接重定向）。
- **并发**：`Storage` 单连接 + `RLock`，不许开多连接；长任务一律走 job（带 `meta` 归属 + 停止标志），**不要新开裸线程**。
- **可观测**：长任务状态要可查询（`/gen-status`、`batch-status`）；轮询失败不许静默。
- **文档同步**：改目录结构 / 模块名 / 约定 → **同步改 `AGENTS.md` + `README.md`**。2026-10 目录重构的教训：代码搬完文档没跟上，读者照着旧路径找不到文件。
- **第三方依赖**：引入前说清用途 → 写进 `requirements.txt` / `requirements-desktop.txt` → 保证缺包可降级。
- **Tk 悬浮层坐标系**：录制区域 `rect` 是 **Win32 屏幕坐标**（原点=主屏左上角，副屏在主屏左/上时为负），而 Toplevel 的 `wm geometry()` **也是屏幕坐标**——直接用，**别减虚拟原点 vx/vy**；只有 `place()`（父窗口**相对**坐标）才需要折算。2026-10 就因为多减一次，双屏（副屏在主屏左侧，vx=-1920）下红框被推到 x=1920..3840、控制条到 x=3636，而虚拟桌面只到 x=1920——窗口 `IsWindowVisible` 仍是 True，屏幕上却什么都没有，用户看到的是「录屏时没有红框、没有计时和停止按钮」。几何计算走 `record_tools._border_geometry` / `_bar_screen_pos`（纯函数，`tests/test_record_tools.OverlayGeometryTest` 锁住）。

### 提交

- 一次提交 = 一个主题；提交信息写**为什么**（"修复 X 导致的 Y"），而不是"改了 A 文件"。
- 提交前跑相关测试；跨域改动或发布前跑全量（见「测试」节）。

## 设置契约（`vigil/settings_contract.py`）

一项设置的固定五步：

1. `DEFAULTS` 补默认值（有嵌套写进对应 domain）；
2. 需要进 UI 的，加进对应 `*_view` / `get_settings` 返回；
3. 可写的，在 `api.settings.save_settings` / `_save_*` 接字段并校验；
4. 前端面板 `pages/settings/panels/`，分类 `settingsMeta.js`；
5. 调用方用 `storage.get_setting(domain)`，缺字段回落 `DEFAULTS`，**不要**各自写死魔法默认值。

敏感字段（API Key、SMTP 密码）在 view 里抹成 `has_*` 标记，明文永不回前端。**落盘现状（2026-10 核实）**：LLM Key / SMTP 密码 / SSH `password`+`key_passphrase` 都是**明文进 SQLite**（`settings_contract.py` 注释亦写明），只有 UI 登录密码是 PBKDF2 哈希（`api.auth._set_password`）；访问密码的会话 token 在内存 `api.sessions`，重启即失效、要重新登录。要上 DPAPI/加密是待办，别在文档或宣传里说成「已加密」。

**思考参数按厂商区分（`reports._THINK_SPECS` / `think_spec(cfg)` / `should_echo_reasoning(...)`，唯一开关处）**：目前覆盖 **MiMo（小米）** 与 **DeepSeek**，官方文档两条硬要求（两家**回传触发条件不同**，别一刀切）：
  
① 开关都是 `thinking.type = enabled|disabled`（非 OpenAI 标准参数，得放 body）——**"开"也要显式发**，别指望网关默认值；`off` 时一律发 `disabled`；没命中能力表的厂商保持老行为（只在关时发）。
  
② **回传 `reasoning_content`**：MiMo 是「**带 `tool_calls` 的那条** assistant 必须回传」(`echo_scope="calls"`)，DeepSeek 是「**只要请求带了 `tools`**，后续所有 assistant 都要回传，哪怕这轮没调用」(`echo_scope="tools"`)——判定统一走 `should_echo_reasoning(cfg, tools_present, has_tool_calls)`；`llm_tool_turn` 命中时把自家 `reasoning` 补成 `reasoning_content`。`_open_chat` 的 400 兜底：能补就补了重试；**手上没有思考可回传**（历史重建过）就**本轮关掉思考重试**，别让整条链 400（这一轮会退化成非思考，日志有 warning）。**跨轮回传 `reasoning_content`（小说会话已做，2026-10）**：`novel_session_msgs.reasoning` 列存每轮思考（`add_session_msg(reasoning=…)`，老库由 `_migrate` 自动补列），`run_session_turn` 重建历史走 `_history_msgs(history, cfg)`——按 `should_echo_reasoning(cfg, tools_present=True, has_tool_calls=False)` 口径补 `reasoning_content`：DeepSeek（tools 口径）带上、MiMo（calls 口径）历史里没有 tool_calls 不带、老行没存过思考就照旧纯文本（交给 `_open_chat` 关思考重试兜底）。SSH AI 会话 `ssh_ai_messages.reasoning` 只做展示、回放不带——那条链无 tools，不需要回传。测试锁在 `tests/test_novel_session_reasoning.py`。
  
③ 思考开启时采样参数失效：MiMo 强制 temperature/top_p = 1.0/0.95；DeepSeek 忽略 temperature，top_p 只在思考下生效（<0.95 按 0.95）。连接面板按厂商给了提示（`thinkingHint()`），别让人以为低温还在起作用。
  
④ DeepSeek 还有强度 `reasoning_effort = low|high|max`（默认 high，映射 minimal/low→low、medium/high→high、xhigh/ultra/max→max）——能力表里已记 `effort_levels`，**UI 暂未开放**，当前吃默认 high。
  
`_open_chat` 读错误体有讲究——**只在可能与思考有关时读**，读完写进 `e._dsh_body` 缓存（`_error_text` 会复用它做友好文案，如「Max Tokens 超限」）；提前把 body 读空会让那些提示退化成「Bad Request」（踩过一次）。
  
**结构化输出（JSON 模式）**：MiMo / DeepSeek 官方支持 `response_format={"type":"json_object"}`——**只保证语法合法的 JSON**，字段结构仍靠提示词（我们的 JSON 动作提示词都写了「只输出 JSON」＋字段表）。约定：只给**结果会被 `parse_json_block` 解析**的动作带（`novels.flow.run_generation_action._llm_json` → `invoke(json_mode=True)` → `reports.llm_call`），能力表 `_JSON_MODE_PROVIDERS`（mimo/deepseek/openai/zhipu/qwen/moonshot/siliconflow）＋域名兜底；**工具回合（`llm_tool_turn`）绝不带**（模型必须能正常发 tool_calls）。网关不认时 `_open_chat` 去掉字段重试并**记住这颗配置**（`_JSON_MODE_REJECTED`，按 base_url+model），否则每次 JSON 调用都白跑一趟 400。
  
DeepSeek 还有三条硬要求，都在代码里兜住了：① **prompt 必须出现 json 字样**（`_ensure_json_word` 兜底补一句 system 说明；重试提示也用小写 json）；② **JSON Output 有概率返回空 content**（官方已知问题）→ `llm_call` 见空内容且带 JSON 模式时**去掉 response_format 重试一次**，`_llm_json` 也改成「第一次带、重试不带」——一直带着它会一直空；③ 输出上限要够（我们的按动作 `action_max_tokens` + 截断检测兜）。
  
**结构校验**：`reports.validate_json(data, schema)` + `_JSON_SCHEMAS`（按动作登记：review/archive…）——装了 `jsonschema` 用它，没装走内置子集（type/required/properties/items/enum）。**只做诊断不拒绝**（不通过也照样用，因为下游各有缺字段兜底；但会写日志），符合文档「重试强化提示词 / 业务降级」的建议。
  
**会话上下文预算与自动压缩（唯一实现 `vigil/context_budget.py`）**：带会话记忆的链有四条——小说会话（`novels/session.py`）、SSH AI（`api/ssh.py`）、自动化编排（`auto_engine.flow_chat_turn`）、报告精修（`reports.llm_refine`）——每轮都要把历史一起发出去，越聊越长迟早撞上限报 400。设置落在 `llm` 域两个字段：`max_context`（模型上下文窗口 token）与 `compress_at`（压缩临界；留 0 = 按窗口取八成 `AUTO_RATIO`），入口是「设置 → AI 设置 → 全局调用参数」两行输入，**只有 `context_settings` 一个读者**，各域不许自己读 `max_context`（`tests/test_context_budget.py::ChainsContractTest` 用文本契约钉住「四条链都走 fit_history」且「没有第二个读者」）。`fit_history(history, cfg=…, storage=…, overhead_tokens=…, cache_key=…)` 返回 `(保留的近期消息, 摘要)`：越过临界只折**最早**的几轮，摘要一律拼进 **system**（`summary_block()`，各家接口对「消息序列中间的 system」支持不一致，头部才是每轮必发的位置），近期原文保底留住 `MIN_KEEP_TAIL` 条；`overhead_tokens` 要把本轮固定开销算进去（system 头 + 终端屏/诊断快照/报告全文），否则「历史没到临界但整包已经超限」照样炸。滚动 memo 是**进程内派生缓存**（键带前缀指纹，会话被改写即失效重算；重启只是重压一次，不丢用户内容——所以这里不建表、不动 storage）。**降级不许静默**：摘要调用失败 → 退回直接截断 + WARNING；压完仍超 `max_context` → `_trim_to_window` 从最早端继续丢到装得下 + WARNING（发出去必然 400 的请求没有意义）。**默认两个值都 0 = 完全不压**，行为与没有这个设置时一模一样；新增带记忆的对话链时接 `fit_history`，别在域里各写一份截断（历史上限常量如 `SSH_HISTORY_MAX` / `FLOW_CHAT_MAX_HISTORY` 只是防超长的护栏，真闸门是预算，前端也不许再各掐一个更小的条数）。
**LLM 连接与密钥**：多厂商多 key 的连接注册表在 `llm` 域（每条连接＝厂商+接口+密钥+默认模型，各场景任选一条）；调用方一律 `settings_contract.llm_config(storage, scene)` 取扁平配置，别再读 `report.llm` 的旧连接字段（provider/base_url/model/api_key 只作迁移来源与回滚兼容）。`report.llm` 只剩报告提示词侧（persona / few-shot / 分段 / 启用）。api_key 保存走掩码约定：不传＝保持、null＝清除、非空＝覆盖。**思考开关**三级值 `auto/on/off`（连接默认 + 小说写手 `thinking` / 评审 `review_thinking` 覆盖，`off` 才发 `thinking.type=disabled`），用户显式配置优先于 `novels._ACTIONS` 的动作内置值。设置页布局：「报告与 AI」组＝`ReportAiPanel`（开发日志+周报合并，只管提示词）/ `LlmPanel`（连接与密钥）/ `AiScenePanel.jsx` 的 SSH AI、笔记 AI、小说 AI、GitHub 热榜 AI、文件命名 AI、自动化 AI 六个独立场景面板（场景 = settings_contract `DEFAULTS["ai"]` 里的 key，新增场景按五步契约走全）。


## 前端约定

- 多页入口：主应用 + `quick` / `clipboard` / `todo-quick` / `notify` / `ssh-quick` / `ip-quick` / `search-quick` 七个小窗（新增小窗 = 前端 html+入口 jsx 进 `vite.config` input + `web_pages._page_html` + `app.py` 路径 + `HotkeyFeature`）；小窗**优先** `window.pywebview.api.*`，浏览器降级 `fetch /api/*`。
- **小窗第一原则是「快」**（热键呼出就要能用）：① **不要再画一遍产品名/窗口名**——原生标题栏已经是「日迹 · 待办 / 日迹 · 剪贴板历史」，小窗头部只留**状态与快捷键提示**（`.tqw-head` / `.cb-header` 都是 7px 内边距的瘦条；2026-10 用户反馈"出现多余产品名字"）；② **不加多余动效**——入场/淡入/位移一律不加，剪贴板列表本来就连 `transition: none !important`；也别把主窗的入场动画抄进小窗样式表（真源是 base.css 的 `.app-shell`，小窗根本没有那个节点，抄过去是死代码）。③ 小窗样式表是**独立全量包**（`styles/todo-quick.css`、`src/clipboard-popup.css`、`src/quick.css`…），改这里就等于改小窗最终观感，注意别把主窗才有的选择器搬进来。④ **快捷捕获默认不预设任何"额外条件"**：待办小窗默认「不定时 + 中优先级」，输入框回车就是一条干净的待办（旧版默认今天 18:00 + 提醒，会静默给每条待办挂上截止）；常用的三枚截止时间放**常驻 chips 一行**（一次点击），自定义时间/提醒/优先级收进折叠面板，而折叠开关上要**显示当前已选的摘要**（收起也看得见，别让选择静默生效）；`vigil-reshow` 时把草稿与这些选项一起复位（每次呼出都是干净的一笔）。**例外——启动器的新建待办是另一口径，别再当 bug 改**：`launcher.execute` 的 `todo-add` 默认「今天 18:00 截止（到点顺延明天）+ 提前 2 小时提醒」（`_default_todo_due()`，副标题动态显示今天/明天、回执带截止时刻），2026-10 用户明确要求；提醒不用创建侧兜底——调度器 30s 扫 `due_todo_reminders`（`remind_at <= now` 即触发，提醒点已过也立即发）。⑤ **无边框小窗**（`HotkeyFeature(frameless=True)`，目前只有 SSH 快捷终端）：没有原生标题栏，窗口是「进来就用」的整块工作面。**拖动不要依赖 pywebview**：这个版本的 `js/customize.js` 会调 `_jsApiCallback('pywebviewMoveWindow', …)`，而 Python 侧**没有接收者**（整包搜不到），`easy_drag` / `.pywebview-drag-region` 按下去毫无反应（真实反馈："拖动不了"）。做法是自己接一条：`.sshq-grip` 的 `onMouseDown` 记 `screenX/Y` 位移（`requestAnimationFrame` 合并）→ 本地桥 `move_ssh_quick(dx, dy)`（`desktop.jsapi._JsApi`，内部累计 `drag_pos` 后调 `Window.move()`）→ 窗口跟着鼠标走；拖动区那个空 `span` **必须有非 0 高度**（`align-self: stretch`），否则鼠标命中的是父元素、手势根本收不到。`create_window(easy_drag=False)` 仍然要关——`easy_drag` 会把整窗变成拖动区，终端里选字就废了。无边框窗**没有原生 ✕ 与最小化**，也**不能再拖边缘缩放**（WinForms 无边框窗的限制，要缩放得自己接 WM_NCHITTEST）：隐藏靠热键切换或工具条里的关闭键。⑥ **小窗里的 AI 复用主窗接口与存档、但不复制主窗那套壳**：SSH 快捷终端的 AI 条走同一份 `POST /api/ssh/ai`（流式 job + `/api/ssh/ai/result` 250ms 轮询）与 `include_screen`（把当前会话最近 4000 字节终端输出当上下文），回答里的 \`\`\`bash 代码块渲染成可复制/可一键发到终端的命令卡（与主窗 `SshAiPanel` 同语言、同一套「发送到终端」语义）；形态是终端下方一条默认收起、可单独折叠回答的横条——小窗面积小，别把主窗的悬浮窗/拖拽/历史列表整套搬过来。**两边共用同一份 AI 会话存档**（`/api/ssh/ai/session/save` 与 `/api/ssh/ai/sessions?host=`，按 `host_key` 归属）：小窗与小窗/主窗之间能接着聊，**默认都载入该主机最新一条会话**（列表 `ORDER BY updated_at DESC`，第一条即最新）——主窗面板打开/切主机时自动 `openSession(list[0].id)`（只在当前没接上会话时做，别顶掉正在聊的），小窗在 AI 条打开或换主机时同样拉最新一条；小窗的「新对话」按钮只是把本地会话 id 清空（旧记录留在主窗历史里可回看）。
- 路由是自研 hash（`routes.js`）。旧链接要在 `parseHashRoute` 里做重定向，别直接删。
- **新功能入口注册清单（缺一即漏，2026-10 IP 工具连漏两次的教训）**：① **启动器必须注册**——`launcher.py` 的 `ACTIONS` 加一条 `kind: "page"` 动作（`test_launcher` 的页面直达集合有契约，记得同步 expected）；② **命令面板必须注册**——`CommandPalette.jsx` 的手写清单加 `go-*` 条目（icon/sub/href）；两者都是**手写清单**，只改 routes.js 不会出现里，搜不到（顶栏全局搜索本来就不含页面直达，别指望它兜底）；③ **全局搜索数据按需接**——只有功能产生**可搜的内容数据**（如热榜项目、截图库那种落库数据）才接 `/api/search` 分组（后端分组 + 顶栏 TopBar 渲染 + 空查询回齐键 + CommandPalette 同接口自动受益）；纯页面入口不用接；④ **关于页必须更新**——`AboutPage.jsx` 的 `FEATURE_GROUPS` 功能全景补一行，且与 README「功能总览」两边口径一致（AboutPage 注释里也写了这条）。
- 构建产物落到 `vigil/static/`；改界面后跑 `cd frontend && npm run build`，纯后端使用不依赖 Node。
- `.js` 文件里不要写 JSX（用 `createElement`，见 `routes.js` / `settingsMeta.js`）；`.jsx` 才可以用 JSX。
- 样式：`styles/base.css` 设计令牌（CSS 变量）+ antd 主题 token（`util.js`）。
- **主题是多窗口的事**：主题单源在设置（`app.theme`，见下），`localStorage.vigil_theme` 只是快取。四条规矩：① **原生标题栏是 Windows 画的，CSS 令牌管不到**——任何窗口启动或切换主题时都要 `reportTheme(theme)`（→ `POST /api/app/theme` → 落库 `app.theme` + `desktop.win32.apply_theme_to_windows` 给**所有**窗口设 DWM），否则深色模式下顶部那条永远是白的；② 光设 immersive dark 系统给的是**近黑色**，比项目深色底 `--bg`（#0f1115）更黑，看着不是一套（真实反馈："窗口更黑"）——所以 `reportTheme` 会把 `--bg/--text/--border` 的实际色值一起报上去，后端走 Win11 的 `DWMWA_CAPTION_COLOR/TEXT_COLOR/BORDER_COLOR` 对齐，Win10 不支持这些属性时自动退化成系统深色；③ **小窗是隐藏复用/常驻的**，只在启动时读一次会让它停在旧主题（真实反馈：深色切回浅色后小窗不变）→ 用 `components/ThemeRoot.jsx`（内部 `watchTheme`：storage 事件 + focus + visibilitychange + 2.5s 轮询兜底，跨 WebView2 实例也生效）；④ **强制深色的小窗（OCR 面板）不要 `reportTheme`，也不要把主题写进 localStorage**——只能 `applyTheme('dark', {persist:false})`：桌面所有窗口共用同一份 WebView2 存储（`private_mode=False` + 同一 `storage_path`），同源小窗写 `vigil_theme` 会被主窗的 `watchTheme` 当成「用户切了主题」，接着 `reportTheme` 把 `app.theme` 落库（2026-10 真实反馈："截图关闭之后自动变成深色模式"，而且重启也回不来）。antd 的算法（default/dark）必须跟着主题重渲染 `ConfigProvider`——光改 `html[data-theme]` 只会让 CSS 变量变、组件还是旧配色，这就是小窗要套 `ThemeRoot` 的原因。**另：WebView 存储默认是 InPrivate**（`wv.start` 的 `private_mode` 默认 True）→ localStorage/cookie 跨启动不留，所以持久状态别只放 localStorage（`desktop.py` 已改成 `private_mode=False` + 数据目录下的 `webview/`）。
- **页头只有一份实现：`components/PageHead.jsx` + base.css 的 `.page-head*`**（别在自己页面里再写一套标题行）：结构＝`[图标 32×32] 标题 20px/750 · 副标题` + 右侧动作；第二行（可选）左统计右工具。约定：**页头图标块与页头底色一律实色**（`--primary-weak` 底 + `--primary` 图标，**别用渐变**；页面里别的地方照旧——骨架 shimmer、封面遮罩、进度条这类渐变是另一回事，不在禁令内）；**搜索/筛选/页签放第二行 `tools`**，不塞标题行；动作顺序固定＝**更新时间(FreshAt) → 刷新(default) → 其它 → 主操作(primary，最右)**，破坏性操作 `danger`；统计数字用 `<b>`（`.page-head-stats b`，红色加 `.hot`）。**动作归属要分清**：页头 `acts` 只放**页面级动作**（新建 / 添加导入 / 刷新 / 清空 / 导出）；**依赖工作区输入或属于工作区布局的按钮留在工作区**——图片/视频的工具切换条在右侧参数坞（分组各占一整行 + 坞内滚动）、PDF 工具集的「开始处理」在左轨底部、内容对比的「开始对比」在 A/B 输入下方、二维码的「生成二维码」在参数行末尾。把这些搬进页头会把标题挤成好几行、工作区也少一截高度（2026-10 真踩过：工具条被搬上页头，页签挤成 2 行 + 分组标签被迫改成行内小字）。首页是仪表盘（日期徽章 + 问候语），工具类是画布工作台（顶部就是工具条、名字在坞里），这两类不套 PageHead。
- **动效只认令牌**（base.css 一处定义，别硬编码 `.14s`/`.16s`/裸 `ease`）：时长 `--dur-fast .15s`（反馈）`--dur .22s`（标准）`--dur-slow .3s`（位移/整块切换，对齐 antd `motionDurationSlow`）；缓动 `--ease`（标准）`--ease-out`（进场）`--ease-slide`（滑块位移，= antd easeInOut）；进场位移只有 `--enter-y 8px`。**通用关键帧 `fadeIn/fadeUp/pageIn/heroIn/popIn` 全站唯一真源在 base.css**（历史上曾寄生在 monitor.css，小窗拿不到）。进场只有两个来源：路由级 `.page-enter`（整页）与内容级 `.switch-enter`（替换占位/切页签、`display:none→可见` 会自动重放）；**同一个元素别叠两层淡入**。**选中态两套语言**：选择类（视图切换/筛选）＝主色实底白字（分段控件用 `components/SegTabs.jsx`，与 antd Segmented 同一动作语言；滑块 `.3s var(--ease-slide)`）；导航类（侧栏/设置左栏）＝主色淡底 + 左侧 3px 主色条。`prefers-reduced-motion` 由 base.css 全局兜底，不用每页各写。
- **浮层居中别用 `transform`（它会被按压反馈整条覆盖）**：`left:50% + transform:translateX(-50%)` 这种居中**会被任何写 `transform` 的状态规则覆盖**——最典型就是 base.css 的全局按钮按压反馈 `button:not(.ant-btn)…:active { transform: scale(.98) }`。踩过的坑（2026-10-15）：自动编排折叠胶囊 `:active` 一按就横跳半个身位、mouseup 落到画布、click 永不触发，用户看到的是「点好几次都打不开」；`.side-toggle` / `.tb-card` 当初被迫加进豁免清单也是同一个原因。**规矩**：浮层居中一律 `left/right:0 + margin-inline:auto`（配 `width:max-content`），别依赖 transform 定位；**别为了这一条把全局按压反馈改成独立 `scale` 属性**——首页 `.v4-btn`、小说 `.nwx-entry`、SSH `.ssh-ai-fab`、命令面板 `.cmd-go` 等 6 处自己写 `:active{transform}`，全局换成 scale 会变成「scale × transform」双重缩放，等于修一处亏一片。**诊断口径**：`DOWN` 落在按钮、`UP` 却落在别的元素、`click` 只在共同祖先上触发＝典型的「按下瞬间目标自己移走了」，先查 transform/动画，别去怀疑事件绑定。
- **改动 CSS 的 `transition`/`animation` 前先想清楚**：批量替换时长/缓动时按逗号切分声明会把 `cubic-bezier(.22,.61,.36,1)` 从函数内部切开，导致整条声明失效——`opacity:0` + 动画揭示的元素（如首页 `.home-v4 .enter`）会**永久隐形**（2026-10 真踩过，整页空白）。改完必须机器校验：所有 `animation:` 引用的名字都能找到 `@keyframes`，且声明括号平衡。
- 按钮语义配色（全站统一，别自创）：页面主操作 `type="primary"`；卡片头/行内轻操作（刷新/编辑/展开）`type="text"` + `size="small"`；**破坏性操作（删除/清空/停止/移除）一律 `danger`**——实体按钮 `default+danger`、行内小操作 `text+danger`、确认弹窗用 `okButtonProps={{ danger: true }}`。「刷新」两档是约定不是漂移：工具栏用 default，卡片头用 text。
- **设置页控件语言（唯一一套，别自创；2026-10 收敛过一次，历史上混用了两套行语言）**：① **表单行只有一种**——`pages/settings/fields.jsx` 的 `SettingRows` / `SettingRow`（左标签 96px + 右控件，hint 在控件下）；`Field`（标签在上）**只**留给「控件本身占整行/很高」的块级编辑器：多行 textarea 模板、chips 网格、头像/封面、热键表。简单控件（开关 / 输入 / 数字 / 下拉 / 密码 / 路径）一律 `SettingRow`。② **控件尺寸一律 antd 默认**，`size="small"` 只给行内按钮。③ **宽度不写内联 `style={{ width: N }}`**，用 `.w-num`(96 短数字) / `.w-time`(104 HH:MM) / `.w-sm`(140) / `.w-md`(220) / `.w-lg`(320) / `.w-full`；不写就吃 `.sr-control` 自适应（输入 ≥200、下拉 ≥180、数字 ≥100）。单位与说明用 `<span className="sf-unit">`，**别用 antd `Space` 包宽度控件**。④ **按钮只有 antd 一种**：行内轻操作 `<Button size="small">`（图标-only 必须带 `title`）、行内确认 `<Button size="small" type="primary">`、卡片底部主操作默认尺寸 `primary`、破坏性 `danger`、选择型（模板/预设/时段）用 `PresetChips`；自绘的 `.set-mini-btn` 已删除，别再引入。⑤ **保存入口只有页头那一个**（页头常驻，只有 `.settings-main` 自己滚动）——底部再浮一条同名 primary 只是重复。⑥ 文案：标签 2-6 字不带冒号句号，hint 一句话句末不加句号，placeholder 统一「请输入…」「留空则…」「例如 …」。
- 小说工作台是「三栏写作台」布局（`NovelWorkspace` 的 `.nwx`）：左 280px=作品章节（书籍卡＋章节列＋「作品总览」入口与全局健康卡；「作品章节」「作品总览」两块**各自折叠**——章节列用头部 antd Button 收起、作品总览用 antd `Collapse`，都收起时整栏隐藏、正文占满，此时 grid 只剩「正文 + 右栏」**两条轨道**，别用 0 宽轨道占位，否则正文会被排进 0 宽列、页面塌陷），中=写作区（章头＝标题＋「改动历史」＋「更多」菜单，纸面正文＋AI 局部修改结果卡 `.nwx-air`；**没有格式工具栏**（早已删）底栏＝切章（上一章 / **当前章名**〔点开 `.nwx-chsw` 章节目录弹层：共 N 章、带字数与「待写」、可搜索、当前章高亮〕/ 下一章；按钮**固定 264px 宽**、标题过长走省略号——宽度随标题变会把两侧箭头推来推去，弹层里的章节名也要剥掉自带的「第N章」前缀）＋字数与保存状态），右 384px=AI 助手（窗头一行＝标题＋会话选择胶囊＋新会话＋状态＋设置齿轮；会话表/当前会话/忙态由 `NovelSessionChat` 经 `onSessionsChange` 报上来、选择与新建经 `apiRef` 回传，`showSessionBar={false}` 关掉组件自带会话行；模型/思考在输入条 `.nws-cbar` 工具行，写手角色落 `ai.novel` 设置；这两个选择器是共用节点 `thinkingPicker`/`modelPicker`——**工作台主视图与空书的「生成向导」页（`GenesisProgress` + 对话）必须用同一份**，都读写 `ai.novel`，等于「设置 → 小说 AI」）。**首屏与换书用 `.nwx-skel` 骨架屏**（按三栏真实结构铺：左书籍卡＋章节行、中章头＋纸面段落、右对话气泡＋输入条，微光动画 `nwsk-shimmer`；尊重 `hideCh/hideOv` 折叠状态，别退回白板「加载中…」）。AI 局部改写结果卡渲染在纸面内（原文 vs 修改后 + 接受/拒绝/重新生成，接受与拒绝都回传偏好反馈）。**章头现状（别照抄旧文档）**：只有「标题 + 改动历史 + `⋮` 更多（还原上一版正文 / 导出 TXT 两项）」加右栏窗头的会话选择/新会话/状态/设置齿轮；写整章、审查、存档这些**没有章头按钮**，全在右栏对话框的 `/` 快捷命令里；另有**选中文字/空行召唤的 AI 条** `NovelAiBar`（继续写作/起草细纲/生成本章存档/一致性审查/提炼设定 + 润色/精炼/扩写/翻译），它是选区工具、不是流程入口。保存是自动的（防抖 + 3 秒保底），状态显示在纸面上（`ChapterEditor` 的 `.nw-status`：保存中/有改动未保存/已保存 x 分钟前）。
- **切页回来能重新挂上进行中的 AI 任务**：job 带 `meta` 归属（`kind=novel_ai|session` + novel_uid/chapter_id/action），`GET /api/novels/ai/active?uid=` 吐进行中快照（`jobs`=单次动作/会话回合、`flow`=批量/续写/审读/细纲镜像 job）；`NovelWorkspace` / `NovelSessionChat` 挂载时接上 `/api/ai/chat/result` 继续轮询恢复气泡。**新增 AI 任务必须传 meta**，否则切页回来找不着。
- **书名可改（不是整书的定调）**：书名随总纲/剧情演进可以随时改，唯一硬要求是**改名必须落库**——`set_novel {title}`（`novels.session._do_action`）任何时刻都接受改名（空标题拒绝），回执带上原名；提示词（`_book_meta` / `_session_context` / 会话工具说明）说的是「当前书名，可以改，改完落库」，**不再出现「不得改名/作者已定」**——那会让模型不敢改。`novels.flow.auto_title` 只负责「补空」（书名还是空时才自动拟一个），要换名走 `set_novel`，别让生成流程偷改作者看着满意的名字。UI 侧书架/工作台书名输入/封面/导出都以库里 title 为准，改完自然同步。
- **书架 `NovelShelf`**：Hero（作品数/总字数/连载中）＋搜索＋排序（最近更新/字数/章节/书名）＋题材 chip 过滤；卡片＝题材色书脊封面（首两字）＋书名（未命名显示「待 AI 拟名」）＋状态/风格/篇幅标签＋目标字数进度条（`lengthPresets.target`）＋悬停操作（重命名/删除）。新建弹窗里书名可留空、题材多选、风格与篇幅预设、参考风格可选（可从弹窗直接进风格库）。**封面**：`novels.cover` 存文件名（`<数据目录>/novels/covers/cover-<token>.<ext>`），上传走 `POST /api/novels/<uid>/cover`（JSON base64，`_decode_cover_image` 认 PNG/JPEG/WebP/GIF，有 Pillow 就压到 720×960 转 JPEG、GIF 原样留动图），取图走 app.py 流分支 `GET /api/novels/<uid>/cover` → `web_streams._novel_cover`（文件名带 token，前端 URL 带 `?v=` 故可长缓存）。换封面写新文件再删旧文件；`novel_cover_file()` 只认文件名挡目录穿越。书架上悬停卡片封面即出现「换封面/移除」。
- **参考风格库（`novel_styles` 表 + `StyleLibrary.jsx`）**：作者上传/粘贴范文（最多 8 篇、单篇存 2 万字）→ `POST /api/novel-styles/digest`（`novels.digest_style` + 动作 `style_digest`）总结出「风格说明书」，也可手写；**总结提示词是刻意自由的，别改回模板**：system 只给身份「你是文体分析师。」，指令只说「自由提炼一份说明书——写哪些方面、怎么组织、篇幅多长都由你决定」（**不规定章节、不规定字数、不列禁忌清单**；用户明确要求自由度高，旧版那套 6 段模板 + 400-800 字已删）。唯一保留「直接输出说明书正文」这条**输出格式**（防"好的，以下是…"混进风格卡，而风格卡每次生成都拼进 system）。总结时可临时指定 `connection_id` / `thinking`（只覆盖这两个字段，其余仍走「设置 → 小说 AI」，界面记住上次选择）；**范文必须过"净字数"闸**：`novels.clean_sample_text` 剔零宽字符（`\u200b` 等，网页复制常带、`strip()` 删不掉）+ `MIN_SAMPLE_CHARS=30`；不合格的范文不进 prompt（`digest_style` 回填 `meta["skipped"]`，API 回 `skipped` 名单、UI 提醒），全不合格则报错点名是哪几篇——**绝不能让空范文以「有标题没正文」的形式发给模型**（模型只会回你「没内容可分析」）。入库同样剔零宽（`storage.novels._clean_samples`）。存下来的风格被书用 `novels.style_ref` 引用。**生成时实时解析**（`novels.style_ref_text` → `build_messages` 拼进 system，总纲/细纲/正文/评审/润色全动作生效；改说明书立刻影响已引用的书，删风格会解绑引用）。会话上下文（`novels.session._session_context`）也会带上风格卡与风格库 uid 列表，智能体可用 `set_novel {style_ref}` 切风格。入口：书架新建弹窗、工作台书籍卡的「参考风格」气泡。
- **设定字段必须齐全（页签空着的真凶）**：人物要 `extras.gender/age`、剧情线要 `extras.goal/progress/beats`、时间线要 `extras.span/anchors`，`bible_from_synopsis` 的 JSON schema 已强制要求；`novels.bible_missing_fields()` 做体检（生成向导「设定」步骤状态与面板提示都用它），`bible_fill` 动作 + `POST /api/novels/<uid>/bible-fill`（后台任务，进度走 `/gen-status`，前端 `fillJob`）只补**缺的**字段、已有值一律不覆盖（`apply_bible_fill`）；`gen_bible` 落库后若仍有缺口会自动补一轮。**生成向导「设定」弹窗必须渲染全部五类**（character/world/plotline/foreshadow/timeline，`GenesisProgress.BibleCards` 的 `groups`）——只画三类会让剧情线/时间线「明明有数据却看不见」。
- **小说工作台只有一套「看 + 改」界面：作品总览面板** `NovelBookPanel`（Modal，页签＝健康/总纲/人设/剧情/时间线/章纲/细纲/存档）。左栏入口、AI 变更条、AI 通知卡、右栏对话里的「去查看」**全部**用 `openBook(tab)` 落到这里（`DRAWER_TAB_TO_BOOK` 收口页签名）；每块的画法与写路径在 `NovelBookViews.jsx`（`BibleCard`/`BibleEditForm`/`CardForm`/`SynopsisView`/`VolumePlanView`/`LazyInput`），编辑一律 LazyInput 失焦保存或用嵌套小弹窗。**旧的右侧设定抽屉 `NovelSidePanel` 与其 `.nv-side`/`.nv-tabs`/`.nv-tabbody` 样式已删除，不要再引入第二套查看/编辑界面。**
- **停止不是丢弃（断点续写）**：`POST /api/ai/chat/stop {job_id}` 只置 `stop` 标志，生成线程在动作/轮次边界收尾（不硬砍 socket）；小说的会话轮次与章节生成都接这个接口。会话停止后**部分回复照样落库**（`novels.session.run_session_turn` 末尾 `add_session_msg`），并且 `run_tool_loop` 返回的 `stopped` 会追加一句「已按你的要求停下（上面这段已保留）；接着说「继续」我就从这儿往下做」；**被停止时模型输出可能是半截 JSON**，必须用 `_partial_reply()` 抠出正文再存（`parse_json_block` 失败时别把原始 JSON 写进历史）。前端：生成中输入条圆形键变停止键（`.nws-send.stop`），停下的气泡下挂「已停止 · 继续写 →」（等价于说「继续」）。
- **截断检测 + 自动续写**：`finish_reason=length` 表示正文被输出上限截断，**半章绝不静默当完整稿落库**。`reports.llm_call` / `llm_call_stream` / `llm_tool_turn` 都支持可选出参 `meta`（回填 `finish_reason`/`truncated`/`usage`，不改返回值形状）；`novels.flow.invoke` 把它并进返回的 meta。`run_chapter_flow` 与 `run_generation_action` 收到 `truncated` 时会：先落已有部分 → 自动要一次「只接着写」的续稿（`_continue_truncated`，护栏：续稿太短/开头与已有结尾重叠＝疑似重写则不拼）→ 末尾不是句末标点也算没补齐 → 记一条 `{type:"truncated"}` issue 让人看见。**测试替身要收 `**kw`**（新增可选参数时）——`tests/` 里的 `fake_*`/`spy_*` 已统一加。
- **停止要能进到工具内部**：`ToolContext.should_stop` 由 `run_tool_loop` 注入（`ctx.should_stop = should_stop`），heavy 工具用它——`_t_generate_chapter` 传 `_stopper_reporter(novels.flow, ctx.should_stop)` 给 `run_chapter_flow`（否则基类 reporter 的 `stopped()` 恒 False，点了停止仍跑完整章闭环），`_run_and_audit` 把 `should_stop` 透传给 `run_generation_action`。新增长任务工具必须接这条线。
- **章节定位不许回落**：`novels.flow._resolve_chapter` 显式给了 id 却查不到时返回 None（**绝不**回落到「第一个空章/末章」——那是静默改错章＝丢稿）；id 为空才用「第 N 章 → 空章 → 末章」兜底。调用方要给出「章节 X 不存在」的明确错误，写正文前先确认章号。
- **一本书同一时刻只跑一个任务**：占用登记在 `novels.run.claim/release/busy`（进程级带锁，`CLAIM_RUN` 是续写），批量/整书/细纲/补齐/审读/续写**全部认它**——以前批量查 `_novel_batch_jobs`、续写查 `is_running()`，两张表互相看不见（会话里开续写再点批量会两个线程写同一批章）。入口一律 `_claim_novel_job(uid, job, who)`（原子「查在忙 + 占位」），job 的 `finally` 必须 `_release_novel_job(uid)`；`POST /api/novels/ai` 单动作在忙时回 409。**登记 job 之前要把所有可能抛错的准备做完**（`_novel_llm()` 未配 Key 会抛），否则槽里留下僵尸 job 会永久锁死这本书的 AI 入口。
- **作者偏好与世界观硬规则必须进提示词**：`build_messages` 拼【作者偏好与长期要求】块（`novels.agent_prefs` 末 8 条 + `agent_note` 前 800 字，与铁律冲突时以铁律为准）；存档的 `world_updates` 条目支持可选 `rules` 字段，`apply_archive` 会并进 `extras.rules`（铁律块 `_rules_text` **只读这个字段**，只写 content 的规则后文等于没立），`revert_archive` 会随 content 一起还原 `prev_rules`。
- **正文可还原（body_prev）**：`novel_chapters.body_prev` 存「生成前的正文」（老库由 `storage.core._migrate` 补列）。生成中每 2.5s 写库前、以及终稿覆盖前都调 `stash_prev_once()` 留一份（一次生成只留一份）；崩退/误覆盖后走 `POST /api/novels/chapters/<id>/restore-prev`（body ↔ body_prev **互换**，再点一次换回来），入口在章头「更多 → 还原上一版正文」（无上一版自动置灰）。轻量章节行（`with_body=False`）只带 `has_prev` 布尔标记，不把上一版正文一起拖出来。
- **终稿不许盖掉别人的改动**：`run_chapter_flow` 收尾写入前比对「库里正文」与「本次生成最后一次写入的值」(`live["mine"]`)，不一致＝生成期间有第三方改动 → 不覆盖、返回库里版本并记 `{type:"concurrent_edit"}` issue。live 写入本来就有这道闸，定稿不能没有。
- **前端轮询失败不许静默**：批量 `batch-status` 轮询连续 3 次失败就收尾（`running:false, done:true, error:'任务已不存在（后端可能重启过）'`）+ 报错提示；静默吞掉会让后端重启后面板永久「进行中」、所有入口永久禁用。`startPlanPoll` / `startFillPoll` / 单动作轮询都同款写法。
- **僵尸 job 判定看线程存活**：`_ai_jobs()` 淘汰前先看 `job["thread"].is_alive()`（活着绝不踢），再按 `created` / `touch`（`/api/ai/chat/result` 每次轮询刷新）/ `activity.at` 里最新的时间判龄——只按 `created` 判会误杀跑了几小时的长任务。`api.novels._job_start`、`_session_job`、`api.ai.ai_chat` 都要把线程句柄存进 job。`batch-status` 返回白名单含 `stop_reason`（续写引擎写的「额度用满，说继续接着跑」引导靠它显示）。
- **作者偏好页签（看 + 改）**：偏好不只在后台攒——作品总览有「偏好」页签（`PrefsView`）：列表（来源标签＋可就地编辑的 LazyInput＋删除）、手动新增（`_pref_key` 归一化去重：同一句话换标点不会变两条）、工作备忘 `agent_note` 直接可改。接口：`GET/POST /api/novels/<uid>/prefs`、`PUT/DELETE /api/novels/<uid>/prefs/<idx>`、`PUT /api/novels/<uid>/note`——四个写接口都要回传 `novel`，前端 `onNovelReload(d.novel)` 必须收到 novel 对象（空参调用会把 `setNovel` 清成 undefined）。原有 `/api/novels/feedback`（采纳/撤销沉淀）保持不动。
- **向导页必须有出口**：`GenesisProgress` 底部固定一条 `.gp-cta`「进入写作台」（4/4 完成时是 `primary`，`onGoWorkspace` 由 `NovelWorkspace.goWorkspace` 统一提供：关向导 + `setSkipWizard(true)` + reload）；`NovelSessionChat` 的 `panel` 模式窗头也要有这个按钮。骨架搭完却没入口，用户会以为流程没结束（真实反馈：4/4 完成却找不到去哪写正文）。
- **工具轨迹不许撑爆气泡**：`AiTurns` 默认只渲染**最近 6 条**工具行（`cap`，多余走「展开前面 N 条工具调用」；流式时正在跑的那步永远在视野内），参数摘要 `argsBrief` 只留 48 字（悬停显示完整参数）。CSS 上要三件套：ChatUI 的 `.Bubble` 上限是 32rem，必须收成 `max-width: 100%`（右栏只有 384px，否则气泡比容器宽）；`.Message/.Message-main/.Message-content/.ai-tool` 都要 `min-width: 0`（flex 子项默认不肯收缩，nowrap 参数的省略号不会出现）；`.nws-main .Bubble { overflow: hidden }` 兜住溢出。少任何一条，长参数都会溢到栏外。
- **看正文有「返回顶部」**：写作区用全站统一组件 `ui.jsx` 的 `<BackToTop containerRef={editorScrollRef} threshold={160} />`（渲染在 `.nwx-main` 里、**不传 fixed**：滚动的是里面的 `.nwx-paper`，`.nwx-main` 已 `position: relative`，absolute 定位才不会随正文滚走；`fixed` 会 Portal 到 body 反而没法用页面级样式收位置）。位置由 `.nwx-main .back-to-top { right: 18px; bottom: 54px }` 压在底栏之上、右栏 AI 助手左侧。别自己写第二个回到顶部组件。
- **AI 头像 = 作品封面**：右栏对话（含生成向导页）里 AI 的气泡头像用**当前作品的封面**（`NovelSessionChat` 的 `aiAvatar` 属性，工作台传 `coverUrl(novel)`），一本书一个"搭子"的样子；没设封面回落字母头像（灰色「搭」，**不要 AI 专属紫**）。封面是 3:4 竖图，CSS 必须 `.nws-main .Avatar img { object-fit: cover }` 才不会被拉扁。换封面后 `novel.cover` 变 → URL 变 → 头像自动跟着换。
- **加载占位不许闪（`ui.jsx` 的 `useSkeleton(loading, {delay, minShow})`）**：本地 SQLite 几十毫秒就返回，占位会出现一帧就消失——比白屏更像故障（真实反馈：「加载太快、页面在闪」）。规矩：**整页骨架**（工作台 `.nwx-skel`）用 `minShow: 460`（立刻铺结构，但至少停 460ms，不再眨眼；换书时 `novel.uid !== uid` 也算加载，免得先闪一下旧书正文）；**列表转圈**（书架 `.ns-loading`）用 `delay: 200`（快就干脆不显示）+ `minShow: 260`；**路由级 Suspense fallback** 用 `PageLoadingDeferred`（先空窗 220ms，块加载快就不显示）——否则会「路由转圈 → 页面骨架 → 内容」连着占位。占位还要有淡入（`nwsk-fade`），硬切本身就像闪。新加加载态别直接写 `loading ? <Spin /> : …`。
- **AI 写正文时视野跟着往下走（跟写）**：正文有两条落地路径——① 服务端每 ~2.5s 写库，页面 `quiet` 拉回来后经 `initialBody` 灌进编辑器（`ChapterEditor` 那个 `val` 驱动的 effect）；② 前端 `runAi` 的流式（`gen_chapter` / `continue`）走编辑器 API 的 `stream()`，**直接插 Tiptap 文档、不经过 `val`**。两条都要跟，所以：`stream()` 里插成功就地 `toBottomRef`，`val` 变长的 effect 里再跟一次。规矩：**只在「正文变长」时跟随**（智能体只改设定/伏笔那几拍不许拽视野）；`stickRef` 记用户是否贴底（离底 >90px 即暂停，滚回底部自动恢复，挂载时先按真实位置同步一次）；暂停时由 `.nwx-main .nwx-follow` 药丸提供「回到最新」（`edApiRef.current.follow()`）。`aiFollowing = chatWriting || aiRunning`。别改成「定期无脑拉到底」。
- **AI 更新提醒必须实时（`quiet` 不许压掉变更检测）**：跟写那一拍（每 ~2.5s 的 `load(..., {quiet:true})`）以前直接 `return`，于是「改了什么」只能攒到收尾或切章才一次抖出来（真实反馈）。现在 `quiet` **只压冲突弹窗**，快照 diff / 原位闪烁 / 通知照跑。**提醒只有一处**：右上通知卡（`components/AiUpdateNotice.jsx`）——原来纸面上还有一条「AI 变更条」（`AiChangeBar.jsx` + `.ai-changebar*` 样式），与它信息完全重复且压住正在写的正文，已删除，**别再往回加**。通知用**固定 key `ai-chg` 就地更新**（忙时 `duration:0` 常驻 + 顶部流动进度线 + 脉冲点，收尾换成「AI 更新完成」+ `duration:6` 自动淡出），避免每拍弹一张刷爆右上角。卡片结构：类型标签（`.ai-upd-kind` 按 kind 上色）+ 文本 + 增减上色（`.ai-upd-delta.up/.down`）+ 「去查看 / 知道了」两个明确动作（只靠"点整张卡"没有可发现性）。改这块时别再把 diff 塞回 `if (quiet) return;` 后面。
- **放行口径：只拦「真硬伤」（宽松闸门，别改严）**：`novels._BLOCKING_ISSUE_TYPES = (timeline, rule, unknown_character, card_mismatch)` + `blocking_issues()`——**只有这四类**（时间断裂/违反硬规则/名册外人物/细纲「大·重大」转折缺失）才要求修掉再放行；语病（text）、套话（ai_cliche）、伏笔小缺口（missed\_*）都**直接放行**，修正轮也只列「拦放行项 + 套话」。用户口径：「只要保证剧情连贯、没有大影响就直接放行，不需要很严格」。前端 `NovelWorkspace.BLOCKING_TYPES` 必须与后端同口径（`tests/test_novels.py::test_blocking_types_contract_with_frontend` 文本契约锁住）。服务端 `run_chapter_flow` 只剩小问题时置 `out["passed_lenient"]=True` 并记日志。
- **正文不许有 AI 味（产品级要求，两条链都要兜）**：`SYSTEM_RULES` 铁律 7（套话黑名单）＋**铁律 8（反 AI 味写法）**——禁止总结腔/金句收尾、排比与三连形容词、破折号省略号替代表达，情绪必须落到身体反应与动作，对话要口语（可打断/答非所问），保留毛边细节。评审提示词要求 `ai_cliche` **必须报**（其余可放过），`scan_ai_cliches()` 做零 LLM 确定性扫描；**`PUT /api/novels/chapters/<id>` 会把扫描结果并入 issues**（前端写整章闭环与服务端结论都过这里，命中即扣分，同条目去重）。过检后 `polish_chapter`（去 AI 味）再收一遍，服务端 `auto_polish` 默认开。
- **细纲匹配度（唯一实现 `novels.card_match_score`，前端只读 `card.match_score`）**：**不是模型打分**，是「本章必做清单完成率」——`checks` = 本章 plant + pay 条数（同名去重；beat 里写了别的章号的剔掉，`本章回收：` 开头豁免）+ `conflict` 有值 +1 + `turn ∈ {大,重大}` +1；**硬缺口**（`missed_plant` / `missed_pay` / `card_mismatch`）按 `(checks − 漏项) / checks` 均摊；**软问题**（`text` 语病 / `ai_cliche` 套话）**每条 −5、最多 −20**（成片语病不该还是满分）；`checks=0` 时按漏项递减 `100 − 20×漏`（漏 1 项 = 80）。非这三类的 issue（timeline/rule/unknown_character/foreshadow）**不扣分**，只进「审查」清单。评审提示词要求每条 miss 带正文原句，找不到原句不算。
- **正文改过：分数不删除，只标 `card.match_score_stale = True`**（UI 显示「匹配度 84% · 待重评」灰显虚线，title 说明「是改动前那一版」）。**别再 pop 掉它**——用户看到分数凭空消失会以为从没算过（真实反馈）。**只有内容真的不同才算改动**：`storage.novels.update_chapter` 比对旧正文，同一份文本回写（自动保存/无改动的润色）不标 stale；写 card 时新卡没带 `match_score` 会把旧分**搬过来 + 标 stale**（AI 重拟细纲也不会让分消失）。
- **正文改动后自动重评（防抖 15s，B 方案）**：`api.novels._schedule_auto_review()` 在 `PUT /api/novels/chapters/<id>` 写入**真变了**的正文后，排一次同章防抖定时（连续编辑只跑最后一次，`_AUTO_REVIEW_TIMERS`），到点由 `_auto_review_now()` 静默跑 `novels.flow._review_and_persist(label="自动重评")` → 分数自动回到最新、清掉 stale；**书在跑任务时跳过**（那边的收尾终审会刷新）、**没配 Key 直接不排队**、失败只写日志。前端在 `match_score_stale` 期间每 8s 静默 `load`（最多 6 次）把新分带回来——保证最终显示的是最新分。健康统计的平均分**只算新鲜分**，陈旧分单列 `stats.match_stale` + 一条「正文改过…」风险。
- **模型自评分只做交叉校验**：`review` / `verify_chapter` 提示词都要求输出 `score`（0-100 自评），落库到 `card.match_score_ai`；**分数一律以清单核算为准**，两者差 ≥20 写日志、差 ≥10 在徽标 title 里提示。前端写整章链条把 verify 的 `score` 随 `PUT /api/novels/chapters/<id>` 的 `match_score_ai` 回传（不传就清掉旧自评，避免挂着一版无关的自评分）。
- **伏笔口径（定义一处写、各提示词引用 `novels.FORESHADOW_RULE`）**：只有「先埋一个疑问/线索 → 后文必须给出交代 → 交代后影响剧情/人物」三条自检全过才算伏笔；**环境陈设、氛围与情绪描写、一次性道具、路人的一句话、只在本章了结的小悬念都不登记**——它们就当普通正文写，不刻意埋也不刻意收（用户口径）。**强度 < `FB_MUST_PAY_STRENGTH`(5) 一律落候选池**：两条创建路径都收口了（`ingest_bible_json` 里 `strength < 5 → status=candidate`、`register_foreshadow` 同样），规划器不再要求「6-10 条含点缀档」而是 **3-6 条真伏笔**。候选池（`status=candidate`）**不排期、不强制回收、不报悬空、不进「未收伏笔」口径**（`open_foreshadows()` 默认排除，只有展示/规划才 `include_candidates=True`）——「无关紧要的当普通正文」就是靠这条实现的。细纲排期只排账本里**已有**的真伏笔，**不许现造新伏笔**。
- **重复哨兵（零 LLM，`novels.scan_repetition` + `imagery_avoid_text`）**：AI 稿最露馅的不是词藻是**重复**——① 高频虚词密度（仿佛/似乎/不禁/…每 800 字 >3 次）② 章内同句重复（≥12 字句出现 ≥2 次）→ `type=text` 并入问题清单（`novels.agent.quality_checks` 与 `PUT /api/novels/chapters/<id>` **两条路都并**，与套话扫描同口径）；**近 3 章高频意象**（3-5 字词组 ≥4 次、剔纯虚词组合）进 `build_messages` 的「本章避让」块——连续生成别把同一个比喻用三遍。这类小问题评审不报（放行口径），只能靠确定性扫描。
- **人物说话方式（`character extras.speech`）+ 铁律 9**：名册行 `_char_display` 必须带「（说话方式：…）」——**不显示就等于对话千人一面**；铁律 9 还要求全章视角锁定（【叙事视角】块＝`novels.pov` 字段，未设默认「第三人称限制（跟随主角）」，作品总览「总纲」页签可改，`add/update_novel`+API 透传）与「设定只准通过冲突/动作/对话泄露，禁止说明书段落」。写整章清单加两条：**章末留口子**（不必是悬念、不必登记成伏笔）＋**人物要前进一寸**（状态/认知/关系至少一处变化）。
- **讨论模式（只聊不落盘）**：会话输入条「讨论」开关 → `POST /api/novels/sessions/<id>/messages {discuss_only}` → `run_session_turn` 加系统说明 + `ToolContext.read_only=True`；`dispatch` **硬拦** `_READ_ONLY_TOOLS`（查证类白名单）之外的写入类工具，模型给的 `actions` 也只建议、不执行（回执写明「未执行」）。**别靠提示词自律**——要的就是聊着聊着稿子不会被改。
- **创作说明与多方案**：`review`/`verify_chapter` 输出可选 `note`（一句话创作取舍）→ 并进 `_review_and_persist` 的 summary（只进消息/通知，**绝不进正文**）；选区改写「重新生成」把上一版收进 `selVariants`（最多 4 版）——结果卡可「‹ 上一版」切回比对，重生成不丢稿。会话侧：空会话显示 `suggestions`（health 风险前 3）；用户说「以后都…」给「存为偏好」chip。
- **渲染期 TDZ＝整页白屏（构建期门禁已拦）**：组件体**顶层**（缩进 2）引用后面才声明的 `const/let` → render 时立即求值 → `Cannot access 'x' before initialization`，整棵树卸载、用户只看到「页面出错了」。**Vite 构建不报**，所以 `frontend/scripts/check-jsx.mjs` 里加了第 3 条检查（只在同一函数块内比较缩进 2 的引用，跳过注释/字符串/对象键/形参——165 个文件零误报）。2026-10 真踩过：`const matchStale = !!chapter?.card?.match_score_stale;` 写在 `const chapter = …` 之前，整个小说页报错。**加规则：组件里派生值一律写在它依赖的 `const` 之后**；拿不准就用 `chapters.find(...)` 这类已声明数据源，别引用下面的变量。同一门禁还有第 4 条检查：**某行只有 `/>` 且上一行也以 `/>` 收尾＝多出来的自闭合收尾**——JSX 会把它当**纯文本**渲染（页面上凭空多出一行 `/>`），Vite 同样不报（2026-10 真踩过：给 `PageHead` 补 `acts` 时手滑多留一个）。无头改 JSX 后除了构建，也留意这门禁。
- **输入条工具行不许把发送/停止键挤出去**：右栏只有 384px，`.nws-cbar`（`/ 指令` + 讨论 + 思考 + 模型 + 圆形键）本来接近满宽——2026-10 连续踩两次：加「讨论」chip 后圆形键被挤出卡片（生成中**看不见暂停按钮**）；把标签写成「讨论/讨论中」切换又因为**变宽 12px** 顶溢出、键掉到第二行（都来自真实反馈）。规矩：圆形键放在 `.nws-cfoot`（左＝工具行 `flex:1 1 auto`，右＝键 `flex:none`）——**键永远钉在右下**；`.nws-cbar` 必须 `flex-wrap: nowrap`（换行会让「模型」掉到第二行，用户要一排）＋ 中间的下拉 `flex: 0 1 auto; min-width: 56px` ＋ `.ant-select-selection-item` 内部省略（**别写 `flex: none`，那会让它顶到换行**）；开关类 chip 的标签宽度必须恒定（激活只变色，用 `.nws-chip.on`），别在点击时改文字长度。加新 chip 前先算一遍宽度预算（选择器按 84/100 给）。圆形键的「运行中」判定是 `job || externalBusy`：**工作台自己跑闭环**（`aiRunning`，不经过会话 job）时也必须是停止键，`onStopExternal` 由工作台传（`stopAiRef.current = true`）。
- **设置表单的布局红线**：两列网格一律写 `minmax(0, 1fr)`（`1fr` 的隐式 `min-width` 是 min-content，长控件会把轨道顶宽 → 两列不等宽并溢出容器）；**别用 antd `Space` 包 `width: 100%` 的控件**（Space 子项是 `flex: none`，宽度会塌成 0，AI 设置的「模型名」输入框就这么消失过）——用 `.llm-inline`（控件 `flex: 1 1 auto; min-width: 150px`，按钮 `flex: none`）。
- **`aspect-ratio` 会被 `flex-shrink` 压掉（定高 flex 容器里的隐形坑）**：`flex-shrink` 默认是 1，纵向 flex 容器一旦是定高（如 `flex: 1` + `min-height: 0`），里面的子项就会被压缩——`aspect-ratio` 只决定**首选**高度，压不压得住看 `flex`。2026-10 真踩过：录制页 `.rec-mon-list` 定高 604px，`.rec-mon` 默认收缩，两张屏幕卡片各被压到 282px，`.rec-mon-shot` 的 `aspect-ratio: 16/9` 被压成 **3.66:1**（871×238），`object-fit: cover` 再裁掉上下 → 用户看到「预览被拉伸、显示不完整」。更隐蔽的是：被压扁后内容永远不溢出，容器的 `overflow-y: auto` **永远不会滚动**——「能滚」这个设计意图直接失效。规矩：**放在定高 flex 容器里的、靠 `aspect-ratio` 定高的子项，一律写 `flex: none`**；`<img>` 用 `object-fit: contain`（宁可留边也不裁画面），比例本身按**真实数据**内联写（`style={{ aspectRatio: \`${w} / ${h}\` }}`），别在 CSS 里写死 16/9——16:10、带鱼屏、竖屏都会被拉伸一次。同一条也适用于「网格里的固定比例块」（`.fl-tile`）：grid 轨道是 auto 才安全。`tests/test_record_preview_layout.py` 锁住这套契约（含构建产物是否跟上源码）。
- **智能体上限可在设置里调（0 = 内置）**：`ai.novel` 的 `tool_calls`（一回合工具调用次数，覆盖各角色预算）/ `tool_turns`（模型↔工具往复轮次）/ `max_actions`（一回合生成类动作）/ `max_cheap_actions`（一回合手术刀动作）。`ai.auto` 另开五项：`timeout_sec`（单次模型调用读超时，0 = 跟随全局——对话编排开深度思考一次实测 2~3 分钟，全局 60s 会在模型还在想的时候掐断连接）/ `flow_turns`（对话编排一次请求的往复轮次，内置 5）/ `tool_calls`·`tool_turns`（AI 查证节点，内置 8 / 6）/ `max_repairs`（一次运行的自愈预算，内置 3）。**0 一律表示「用内置值」**（规划 6/写手 8/评审 12/会话 12 次工具、写章 6 轮/会话 10 轮、动作 6/20），这样默认行为与没有这些设置时完全一致。取值口径全仓唯一：**`settings_contract.int_limit(scene, key, default)`**（`novels.agent.limit_of` 与 `auto_engine.limit_of` 都只是它的薄委托，别再在哪个域里各写一份 int 兜底）；入口：`novels.agent.limit_of(scene, key, default)` 与 `scene_limits(scene, turns=…)`（写章走 `novels.flow.invoke`、聊天走 `novels.session.run_session_turn`、单动作走 `api.novels.novel_ai` 的 `agent["limits"]`）；自动化侧在 `auto_engine._llm_cfg` 覆盖 `cfg["timeout_sec"]`、在调用点用 `limit_of(scene, …)` 取轮次/预算。超出动作上限时**必须回一句「还有 N 个没执行」**（曾经静默丢弃，用户以为全做完了）。**提示词里的数字必须由设置算出来**（`novels.session` 的 `__ACTION_LIMITS__` 占位符在 `run_session_turn` 里替换）——写死「一轮最多 6 个生成类动作」的后果是：用户调到 24 也没用，模型照着那句话自我限制、还反过来告诉用户上限是 6（真实反馈）。**框架阶段闸也在里面**：`stage_per_turn`（0 = 内置 1）决定一回合最多推进几个骨架阶段（总纲/设定/伏笔/卷纲细纲），判定统一走 `novels.agent.stage_allowed(ctx, stage)`（工具层 dispatch 与会话动作层共用，别再各写一份）；同一阶段重复调用永远放行，用户说「一口气做完」(`ctx.stages_open`) 仍然直接全放行。
- **设置保存是前端手写 payload（新增字段必踩的坑）**：`SettingsPage.doSave` 里 `payload.ai.<scene>` / `report` / `app` 等段都是**手写字段清单**——不在清单里的字段前端根本不发，后端全绿也照样「保存后还是旧值/0」（`ai.novel.tool_calls` 就这么丢过一次）。所以：**每个场景段都要先 `...(s.ai?.<scene> ?? {})` 再显式收敛需要默认值的字段**，新增字段同时补进清单；`tests/test_settings_payload.py` 用文本契约锁住（既没 spread 又漏字段就失败）。
- **收尾降级不许静默（评审/存档解析失败）**：`run_chapter_flow` 里评审 JSON 解析失败 → **按零 LLM 的确定性检查（套话黑名单 + 细纲缺项 `card_gaps`）兜底算一个分落库**（不再"整章写完却没有匹配度"，但也不凭空给满分）＋记一条 `review_unparsed`；存档 JSON 缺 `summary` → 退化成「只写摘要」**不写归档日志**。这两处以前完全静默，用户看到的就是「批量生成之后没有归档、没有匹配度」（真实反馈）——现在各记一条 `review_unparsed` / `archive_unparsed` 问题，**收尾统一落章节 issues**（写 body 会清 issues，只能收尾写）+ 进面板，返回体也带这两个键。另注意两条链不是同一个实现：**前端「写整章」是前端自己串的闭环**（`gen_chapter→verify_chapter→polish→archive`，评审结论再 `PUT /api/novels/chapters/<id>` 落库，空清单也算一次 → 所以它总有匹配度），服务端这条（批量/续写/智能体 `generate_chapter`）才是 `run_chapter_flow`。
- **UI 入口收敛到「对话框快捷命令」（批量那条线已下线）**：章头「更多」菜单**只留两项**——还原上一版正文 / 导出 TXT；**批量生成、批量重写、自动续写、全书审读、结构复盘这五个入口已删除**（`NovelBatchModal.jsx`、`NovelBatchRun.jsx`、`.nbr-*` CSS、`BATCH_STEPS`、`watchBatch`/`startBatch`/`stopBatch`/`startAutoRun`/`startBookReview`、编辑器 `readOnly` 锁定都一起清掉了）。这些能力**只从右栏对话框的快捷命令走**（`bookCommands`/`chapterCommands`：写整章/续写/润色/扩写/重写/审查/存档/起草细纲 + 生成总纲/分卷大纲/人物设定/规划伏笔/结构复盘/全书审读/自动续写）。**后端接口与引擎没删**（choice：只删前端入口），随时能恢复入口；`attachFlowsRef` 仍保留 `plan`（分卷细纲）与 `fill`（设定补齐）两种后台流程的重挂。别再往「更多」菜单塞流程按钮——用户明确要求这些只走对话。
- **批量与续写共用同一套逐章闭环＋走停策略**：两者都走 `novels.flow.run_chapter_flow`、都认 `novels.run.claim`（互斥），**同一份设置**（思考/输出上限/工具次数都会同时影响它们——排查"跑得慢"别只盯一端）。差异只在编排：批量＝区间 `from→to`（写完即止、无断点、`rewrite` 先回滚存档与工具写）、续写＝目标驱动（`cursor` 落库断点可续、`限额 max_chapters`、跑完卷自动复盘）。**卷末复盘与伏笔缺口补位两端都要有**：批量写在 `novel_batch_start._work`（`_batch_volume_review` / `_batch_runway_fill`），判定共用 `novels.has_must_pay` + `novels.ensure_outline_runway`（**别各写一份判断**）；`_batch_runway_fill` **只认本批开始后新建的空章**（`initial_ids`/`queued_ids` 卡死，否则会把用户范围之外的老章也写了），最多补两轮；两条策略都要留持久记录 `job.runway_fills` / `job.volume_reviews`——消息轨迹只留最近 8 条，早期那条会被后续步骤挤掉。
- **伏笔卡 status=planned 也要能回收**：`apply_archive` 的 `foreshadow_paid` 白名单原来只有 open/planted/reinforced/candidate，而伏笔规划器（`replace_foreshadows` 等）建的卡正是 `planned` → 那些伏笔**永远收不掉**、必收缺口一直挂着。新增状态时记得同步这个白名单与 `open_foreshadows` 的口径。
- **AI 输出正文必须走共用渲染**：`components/AiText.jsx` 的 `AiText`/`AiFoldText`（Markdown 用 `markdown.jsx`，含流式光标与超长折叠、样式 `.ai-text`）。小说对话气泡、生成过程浮窗 `AiChatBubble`、SSH AI 助手都用它——**别再直接 `<div>{text}</div>` 输出模型文本**，否则 `**加粗**` 会原样显示（报告页渲染 Markdown、对话里不渲染的历史不一致就是这么来的）。工具轨迹条 `AiTimeline.jsx`：新工具必须补进 `TOOL_META`（否则显示英文原名），参数摘要走 `argsBrief()`（空 `{}` 不显示、JSON 转 `key=value`），运行中显示转圈 `live` 态。
- **AI 助手只有一个入口：对话框。** 现成能力做成「斜杠指令表」——在输入框里打 `/` 弹出，↑↓ 选、Enter 执行（`NovelSessionChat` + `CommandBar` 的 `onKeyDown` 透传）。指令表由 `NovelWorkspace` 的 `commands` 传入，**每一条都必须对应 `novels.agent` 里真实的工具**，没有工具支撑的功能不许加（不做假入口、不铺一片按钮）。命令条的液体填充与面板同色会看不见，故 `.nws-inputbar .cmd-root` 照 SSH 助手同一招垫一块 `--surface-3` 凹槽。消息区用 `@chatui/core` 的 `<Chat>`（消息列表/气泡/打字指示/回到底部，ChatUI 令牌在 novel.css 映射到本项目变量，别用它的默认橙色与 CDN 字体）；**输入条是自定义的 DeepSeek Harness 风格卡**（`.nws-composer`：圆角卡 + 底部工具行「/ 指令 · 模型/思考选择 · 圆形发送键」，`Composer={() => null}` 藏掉 ChatUI 自带输入），斜杠指令表浮在输入条上方（`.nws-slash`），`onKeyDown` 直接透传（返回 true = 指令表已吃掉该键）。**ChatUI 的两个坑必须绕开**：① `isTyping` 每次变化都无条件 `scrollToEnd()`（流式期间会反复翻转 → 用户往上翻会被一直拽回底部），所以固定 `isTyping={false}`，指示器用自有气泡；② 自带 `BackBottom` 的 `newCount` 首帧 ref 未同步会粘住（一进会话就显示「1 条新消息」），所以 CSS 隐藏 `.BackBottom`，贴底跟随 + 「回到最新」由 `.nws-jump2` 自己控制（`stickRef` 由 `onScroll` 维护，只在真的离开底部且新增了消息时才计数）。
- 改这块先读这段；旧 `.nw-rail`/`.nw-body`/`.nw-ai-fab`/`.nw-ai-panel`（已随 `NovelAiDock` 删除）样式是遗留件，别再往回改。

## 文件管理（`#/files`）与本地搜索

工具箱工具页。业务在 `vigil/tools/file_manager.py`（浏览 / 操作 / 预览读取 / 批量改名计划 / 查重），HTTP 在 `vigil/api/files.py`，索引域在 `vigil/file_index.py` + `vigil/storage/files.py`，搜索小窗 `search-quick`（`hotkey.FEATURE_SEARCH`，默认 `Ctrl+Alt+F`）。改这块先读下列硬约束：

- **删除一律走回收站**（`SHFileOperationW` + `FOF_ALLOWUNDO`，可还原）；网络 / 光驱位置**整单拦下**、显式确认（`permanent=true`）才永久删，`delete_items` 全量预检、不做「删一半」。拒写闸两层：结构区（盘根 / Windows / Program Files / ProgramData / `$Recycle.Bin`）在 file_manager 的 `refuse_reason`；凭据区（`auto_graph.path_is_sensitive`）+ 日迹数据目录根在 **api 层组合**——写路径只有 `api/files.py` 一个入口，两层合起来才是完整闸门。
- **读放行 = 会话级目录白名单**（`web_streams.allow_fm_dir`；files API 的 `_reject_read` 与 `/api/files/raw` 流分支共用 `files_read_allowed`）：文件页浏览过的目录可直接预览/流式读；单个文件放行走既有 `/api/paths/allow`（「发去工具」交棒前先调 `allowUserPath` 再跳 `?in=<路径>`，目标页消费后 `stripInParam` 清参）。**索引根 = 用户授权的搜索范围**：`files_search` / `files_index_status` / 索引配置接口都会把根登记进放行名单（`_allow_index_roots`）——搜索出的文件按定义都在根下，不登记的话搜索小窗点结果/定位全 403（2026-10 真实反馈）。别把判定分叉成两套。
- **file_index 的唯一写者是索引器**（`file_index.scan`，含手动重建 / 定时增量 / 操作后热更新 `reindex_paths`/`drop_paths`）：主表 + `file_fts`（名称/拼音）+ `file_content_fts`（正文前 64KB）同事务双写、**不设触发器**；增量按 `(size, mtime, is_dir, 有内容?, 有拼音?)` 五元组快照比对，**目录 mtime 带 2 秒容差**（NTFS 懒写元数据，不然每次重扫都空转重写）；另有两处自愈回填——开了内容索引但库里没内容、装了 pypinyin 但中文名行没拼音，都会重写一次（否则旧索引永远补不上，增量平时跳过未变行）；陈旧行靠扫描会话 temp 表 seen 集合清除（`file_index_scan_begin/touch/finish`）。老库补列走 `core._migrate` 的 `_add_column`。
- **索引单飞**：`try_begin_scan/end_scan` 全局唯一锁；调度器 `_files_index_incremental` 按 `files.auto_interval_min`（0=关）到点才扫、失败 30 分钟退避；api 层 job（`_index_state`/`_dupes_state`，线程句柄 + 存活判定）负责进度与停止。
- **搜索语法注册表**在 `file_index._KEYWORDS`（`ext:` / `size:>` / `mtime:` / `path:` / `内容:`），查询全部参数化；拼音走 pypinyin（**可选依赖**，缺包自动降级为纯名称匹配）；FTS5 缺编时名称/内容条件回落主表 LIKE（`file_index_name_cond` / `file_index_content_cond`）。
- **「全盘」是一等入口**：横幅的「全盘建立索引」直接铺 `type=本地磁盘` 的盘符根（弹窗里另有「全盘（本地磁盘）」按钮可往 draft 里追加；U 盘 / 网络位置只手动加）。`DEFAULT_EXCLUDES` 里的 `appdata` / `temp` 就是为整盘兜底的——不收用户缓存区，否则首扫慢一大截、结果全是中间文件；`ROOT_LEVEL_EXCLUDES`（Windows / Program Files / ProgramData）只在盘根下一级生效。
- **批量重命名预览与应用同口径**：`plan_renames` 的顺序去重模拟必须与 `rename/_unique_dest` 一致（预览里出现「 (2)」= 实改也是「 (2)」）；`rename-ai` 只回建议、不改盘，用户确认后才走 plan/apply。「文件命名 AI」是 `ai` 域第六个场景（五步契约走全）。
- **工具栏与书签的界面口径（2026-10 用户点单）**：① 工具条（`.fm-bar`）只留不重复的入口——新建 / 重命名（多选进批量弹窗）/ 删除 / 更多 / 分析 + 过滤 / 隐藏项；**操作按钮统一靠右（新建在左）**，「预览（空格）/ 复制·移动到（Ctrl+C/V 与右键）」不占位（冗余按钮不展示）；结构上**按顺序排列、换行点自然落在操作区之后**，窄窗第二行是「过滤 + 隐藏项」，分组整齐。② `.fm-filter` 是可伸缩的（`flex: 0 1 180px; min-width: 110px`），中等宽度先压它、尽量保持一行。③ **书签（收藏）= 只加不删**：头部星标只做「收藏当前目录」——已收藏时点击**只提示、绝不原地反向移除**（原 toggle 静默删除是「操作逻辑不对」的真凶）；**移除的显式入口**＝列表项右侧 🗑 **和目录右键菜单的「取消收藏」**；**目录右键菜单有「收藏此目录 / 取消收藏」（`menuFor`/`searchMenuFor` 按 `is_dir` 条件包含，文件不显示此项）**，收藏/取消都给 toast 回执；存储 `vigil_fm_marks`（localStorage，WebView 已 `private_mode=False`、重启不丢）。
- **顶部搜索行 / 返回顶部 / 索引弹窗（2026-10-16 用户点单「顶部重构」）**：① 顶部工具行是 **Everything 式全宽搜索**——搜索框 `flex: 1 1 auto` 铺满整行（原 320px 定宽 + 按钮挤左、整行右侧全空），索引按钮钉在行尾（`.files-screen .page-head-tools-r` 与 `.fm-tools` 都 `flex: 1 1 auto; min-width: 0`，按钮 `flex: none`），索引数字走 `toLocaleString()`（337161 → 337,161）；窄窗搜索框自己缩，不要再写固定宽度。② 文件列表「返回顶部」= `ui.jsx` 的 `<BackToTop containerRef={listRef} threshold={240} />`（浏览与搜索结果共用同一个 `.fm-list` ref；`.fm-main` 已补 `position: relative`，按钮位置在 files.css 的 `.fm-main .back-to-top` 压底部状态行之上的右侧）；**必须按 `searchRes/loc.path` 设 key 重挂**——列表元素换目录会整块换新（scrollTop 归零），但按钮组件不重挂就收不到 scroll 事件、上一个目录的「可见态」会挂着不消失（切目录后按钮虚假常驻）。③ 索引弹窗分「索引目录 / 扫描参数」两组（`.fm-idx-sec`）：空态是虚线框 `.fm-idx-empty`；添加拆两行——`.fm-idx-addbar`（全盘（本地磁盘）/ 选择文件夹）+ `.fm-idx-pathrow`（粘贴路径输入 + 添加按钮，空输入时禁用）；参数行 `.fm-idx-line`（自动增量 = InputNumber `addonAfter="分钟"`），控件用 antd 默认尺寸（与 FmRenameModal 同语言，别再退回 size="small"）。
- 预览类型注册表在 file_manager（`kind_of` / `mime_for` / `content_exts`，`_TEXT_EXTS` 是正文摄取与文本预览的同一份来源——新增可预览类型改一处）；**预览只有一种形态：空格呼出的浮层弹窗**（`FmPreview` large，features/files/）——**没有常驻预览栏、没有自动预览**（2026-10-15 用户点名口径：预览=弹窗、空格触发；三栏改两栏就是把预览区让给列表）。**docx / pptx / xlsx 走专属渲染**：docx = `docx-preview`（对比页同一份依赖）、pptx = `pptx-preview`（npm 包，闭源可免费商用；1.2MB 分块动态 import，只预览 ppt 时才下载）、xlsx = 单格网格（`GET /api/files/xlsx` → `file_manager.read_xlsx_preview`，复用 **`compare.xlsx_sheets`——表格提取全项目只此一份**，它只加展示上限：300 行 / 40 列 / 8 表 + 20MB 大小闸）；docx / pptx 失败或超限（15/30MB）自动回退 `TextPane` 提取文本并给提示（`friendlyDocError` 把 JSZip 英文报错翻成人话）。**库的样式/结构坑（都踩过）**：① docx-preview 的类名跟着 `className` 选项走——包裹层是 `.{className}-wrapper`、页体是 `.{className}`，别照抄默认 `.docx-wrapper`；**0.4 起段落包在 `section > article` 里**，任何按 section 直接取块级子节点的逻辑（对比页块级描色 `DocxResult.apply`）都要认 article 这层，否则整页描色失效（表现为「文档结构特殊，改动描色不可用」）；包裹层是 column flex，页体 `width` 必须显式 100%（auto 会让短文档缩成窄条），文档自带的 72pt/90pt 打印边距与浓阴影要 `!important` 压掉换纸面观感；② pptx-preview 的 wrapper 内联 `background:#000`，要 `!important` 压过（`.fm-pptx .pptx-preview-wrapper`），幻灯片容器 `mode:'list'`（堆叠滚动，slide 模式自带的翻页按钮不跟主题），宽度按 `clientWidth - 16` 算——给纵向滚动条留位，否则多出横向滚动条。**③ pptx-preview 的手写 XML 解析器有两个脆点+一个静默吞错（2026-10-16 拿真实微信文件定位，`FmPreview.sanitizePptx` 预归一化）**：a) 空元素写成 `<tag attr>空白</tag>`（非自闭合）时节点退化成裸字符串、attrs 全丢，主题解析对 undefined 读 `.val` 崩；b) 有的生成器缺 `p:defaultTextStyle`，库对它 `Object.keys(undefined)` 崩；c) **以上异常都被库内部 catch 吞掉 → 主题/母版/版式/幻灯片全空 → 现象是「N 页 PPT 预览全空白、不报错」**。修复 = 喂给库前过 `sanitizePptx`：纯空白内容的元素收成自闭合（`a:t` 除外——空格可能是真实文本）+ 缺 defaultTextStyle 补最小段；没改到就原样返回原 buffer（好文件零开销，改动超限仍走原降级链）。**排查方法可复用**：把库的 `.es.js` 拷成 `.mjs` + 假 DOM 在 Node 里直接驱动 `load()`，再把库里被吞的 catch 逐个打上日志——比在浏览器里猜快得多。**排查时发现的关键实现事实：pptx-preview 是从 `[Content_Types].xml` 枚举幻灯片（不是 presentation.xml）**，所以任何一处解析崩都会让全文件「0 页」。ext 两种口径要归一（浏览条目带点 `.docx`、搜索结果不带点 `docx`）。**对比页 docx 预览与文件页同一套纸面 CSS**（compare.css `.cmp-docx-doc*` 与 files.css `.fm-docx-doc*` 同规则，改一处要两边看）；**对比页各类都能「保证显示」**：pptx 在对比里不走渲染库（路由只有 xlsx/docx/pdf 三条专属链，pptx 落纯文本通道 → `diff_text(extract_pptx_text)`——python-pptx 提取，对渲染库踩的那些写法都没问题）；docx 样式渲染失败**自动切「逐行对比」**（响应里随包带 `result.text`，`DocxResult` catch 里 `fellBack` 一次性切换 + 警告；手动切回「原文预览」时报「样式渲染不可用」状态条，不打架不白板）。**行内改名**替代单文件重命名弹窗（F2/重命名按钮/右键 → 列表行内 Input，Enter/失焦提交、Esc 取消，`renameGuard` 防 Enter+blur 双提交）；**行右键菜单与工具栏「更多」共用 `menuFor(entry)` 一份定义**（预览/打开/重命名/定位/复制路径/复制到/移动到/删除/发去工具）；**菜单统一收紧行距**——右键菜单与「更多」都带 `overlayClassName="fm-menu"`（26px 行 = 3px 内边距 + 20px 行高；用户点名「间距小一些」，antd 默认 32px 行撑得太长；files.css 里覆盖层选择器比 antd 多一级，因为它用 `:where(.css-hash)` 挂类、权重只有 3 类）；PDF 按页渲染走 PyMuPDF（可选依赖，缺包给安装提示）。
- **多选（浏览与搜索结果同一套手势）**：单击选中 / Ctrl 点选加选反选 / Shift 连选 / Ctrl+A 全选 / Delete 键删除；**右键作用于整个选择**——右键未选中的行先把它选成单行、右键已选中的行保留多选（Explorer 语义）。浏览列表按 name 键（`sel` / `anchorRef`），搜索结果按 path 键（`sSel` / `sAnchorRef`——跨目录重名不冲突）；搜索结果没有固定工具栏，选中后**状态行原地换成 复制到… / 移动到… / 删除 / 取消选择**，行右键菜单 = `searchMenuFor`（浏览菜单 + 「打开所在目录」；「重命名」跳回所在目录再触发行内改名，`pendingRenameRef` 与「定位」的 `pendingFocusRef` 走同一条跳转后处理 effect）。写操作后刷新一律走 `refreshAfterWrite`（搜索视图重跑搜索、浏览视图重载目录——搜索里删掉的项靠重跑自然消失）。**`doDelete` 的声明位置被 `onSearchKey` 与两个右键菜单依赖**（check-jsx 的 TDZ 门禁只认声明顺序），挪它要连引用一起看。
- **「发去工具」按目标语义分发（多选支持，2026-10）**：收口在 FilesPage 的 `sendByKind`——图片/音频/视频只发选中集里对应类型的文件（混选自动过滤 + 提示跳过几个），二维码一次一张（多图时发第一张 + 提示），**对比 1-2 个**（>2 警告拦下不发送，静默吞选择更糟），**PDF 工具收 PDF + 图片**（都进收集篮）。**「发去」区是动态生成的（`sendMenuItems`）——类型对不上就不显示、不是灰着占位**（用户口径）：图片选中才有「发去图片处理/二维码」，音频/视频同理，`to-compare` 对任何非目录文件都在（文本对比本来就吃任意文件）、`to-pdf` 在含 PDF/图片时在；菜单件数标签走 `countBy`+`withCount`（`发去图片处理（3 张）`），可用性按**选中集**推导（不是右键那一行）。菜单仍带 `style: { maxHeight: 'min(72vh, 560px)', overflowY: 'auto' }` 兜底（混选长菜单/矮窗口可滚；rc-trigger 自带贴底向上翻面，但菜单高过「翻上也放不下」的窗口就得靠它——不限高会顶出屏幕底被裁掉，2026-10 真实反馈）。接收侧：图片页 `?in=` **可重复**（`initialIns` 循环拉字节转 File 整批入队）、音频/视频页直接 `addPaths(ins)`（`useVideoSources` 的路径入列自带白名单登记与去重，零转换）、`routes.js` 的 `ins` 是全量数组（`in` 保留为第一条兼容旧链接）。搜索小窗的动作面板同步补了音频/视频/PDF 条目（按 hit.kind 出条目）。
- **「发去 PDF 工具」收集篮（2026-10 用户点单）**：**不自动跳转**（用户口径）——文件页发送只把路径加进 `fmShared` 的收集篮（localStorage `vigil_pdf_inbox`，跨目录累积去重），右下角常驻卡（`.fm-notices` 容器里第二张，显示「N 个 PDF · M 张图片」）点**「去处理」**才去 `#/pdftools`；PDF 工具页挂载时**并入文件列表即清空收集篮**（回文件页通知卡随之消失，与对比槽位「消费即清」同语义）。图片-only 发送进来自动落「图片转 PDF」页签。**图片转 PDF 的排序体验**：文件列表上下移按钮覆盖 `merge` 与 `images` 两类（此前只有 merge 有——图片合成同样按序却没法排序，2026-10 补齐），并且两类都支持**整行拖拽排序**（`can-order` 类 + `dragRowRef`，行内 drop 要 stopPropagation 防触发页面级文件拖放）。
- **对比页 A/B 槽位（跨目录收集）**：槽位算法是 `fmShared.placeCmpSlots`（纯函数，文件页与对比页共用一份口径）：「发去内容对比」按类型（图片→图对比槽、其余→文本槽，槽按页签分组）**填第一个空槽**（A 空填 A、否则 B），**两格已满不覆盖**。槽位存 **localStorage**（`vigil_cmp_slots`）。**跳转规则（2026-10 用户点名，三轮收敛）**：**单个文件发送不跳转**——留在文件页由文件页直接写盘（对比页根本不挂载，落位逻辑必须走 placeCmpSlots 而不是页内 intake）；反馈是文件页右下角的**常驻小卡 `.fm-cmp-notice`**（`slotNotice` 从槽位派生：本页发送后 `slotTick` 自增刷新；**挂载后也要再 tick 一次**——从对比页回来时那边的「退出即清空」发生在本次提交的清理阶段、晚于文件页首帧渲染，不重读会闪一帧旧卡）；1/2 显示「内容对比 1/2 · 文本/图片 · 从任意目录再发一个凑齐」，凑齐变「2/2 · A / B 已就位」并出 **「去对比」按钮（点击 `go('#/compare')` 直达）**；× 收起按**状态指纹**记（槽位再变会重新出现）；**单发不再发 toast**（反馈全走卡），只有「没放进去」（满槽未覆盖）才 info。**一次勾选两个仍自动跳转**（+ success toast）。**退出对比页 = 这次对比结束：unmount 时清空槽位**（不经此清，旧 A/B 会一直占位、新发送全被「两格已满」挡住；收集阶段在文件页完成，不被打断）——同一条规则也要求**页签模式记忆**：`vigil_cmp_mode` 存上次用的页签，重进若它没内容、另一个有则落有内容的（否则一次选两张图自动跳过来会停在空的文本页签上，2026-10 真实反馈）。对比页挂载时回填槽位、编辑/清空/交换实时回写（`clearSide` 清空 → 下次发送补那一侧）；`?in=` 入口（搜索小窗/旧链接）走页内 intake 用同一个 placeCmpSlots。**别再退回「永远填 A」或「单发也跳转」或「单发只弹 toast」或「退出不清槽位」**。
- **对比页「选中即预览」（2026-10-16 用户口径：选中文件后预览要立刻出现，而不是点完对比才看到）**：文本模式下任一 A/B 侧载入文件（含「发去」落位）后，卡片里直接铺**抽取出的内容**——`POST /api/compare/peek` → `compare.peek_text`，与 diff 走同一条 `read_text_file` 解析链（预览里看到的就是将要对比的文本）；截前 20 万字符（收尾到行边界），脚注报「共 N 行」/「仅预览前 N 行（共 M 行）」，行数口径 = 编辑器行号（结尾换行不算行）。前端：防抖 200ms + 每侧序号防串台（过期响应直接丢）；`peekFor(side, src)` 只认与当前 path 对得上的缓存（换文件时旧预览绝不能挂卡）；交换 A/B 预览跟着换侧不重拉；装完 PyMuPDF 用 `peekBump` 强制重拉此前报错的侧。**图片模式的图预览本来就是选中即显示、文件夹保持名称条**——此前只有文本文件是「名字条、对比后才见内容」。
- **文件剪贴板（Ctrl+C / Ctrl+X / Ctrl+V，与系统剪贴板互通）**：Ctrl+C/X 把选择写进**系统剪贴板**（`POST /api/files/clipboard` → `file_manager.set_file_clipboard`：CF_HDROP + Preferred DropEffect + CF_UNICODETEXT——资源管理器 / 其它应用里能直接粘贴，中文路径靠 fWide=1 的宽字符 payload）；粘贴**以系统剪贴板为唯一真源**（`GET /api/files/clipboard` → `get_file_clipboard`：读 CF_HDROP 与 drop effect——**在资源管理器复制的文件也能粘进日迹**），读不到（被占用 / 非 Windows）才退回应用内 `clip` 兜底；`op=clear` 清空（剪切粘完调用，Explorer 同款）。前端 `clip` 状态只用于剪切灰显（`.fm-row.fm-cut`）与兜底；**剪切到原目录在前端拦下**（后端会当重名改成「 (2)」）；`busy` 防 Ctrl+V 连按粘出双份；系统剪贴板写入失败**降级警告不挡流程**（应用内照常可粘）。**ctypes 硬坑**：x64 句柄必须走 `c_void_p` 原型（`GlobalAlloc/GlobalLock/GetClipboardData/SetClipboardData`），默认 c_int 会把 64 位句柄截成 32 位；`SetClipboardData` 成功后内存归系统、不能再 GlobalFree；OpenClipboard 要带重试（剪贴板常被输入法/浏览器占着）。DROPFILES 打包是纯函数 `_pack_dropfiles`，单测锁在 `test_file_manager.ClipboardPackTest`。执行与 ok/bad 结果处理收口 `runTransfer`（复制到…弹窗与粘贴共用，别再写第二份）；菜单 剪切/复制/粘贴 带 `extra` 快捷键角标，粘贴项**不因应用内 clip 为空而禁用**（系统剪贴板里有什么粘贴时才知道）。
- **键盘焦点两条铁律（2026-10-16 两连修，都是「键盘没反应」级）**：① **进入目录后把焦点交给列表**——`load()` 后由 effect（`loc && !listSkel && !renaming` 时 `listRef.focus()`）接管；不然双击导航后焦点落在 body 上，↑↓ / 空格 / Ctrl+A / Ctrl+V 全部哑火（资源管理器同款行为；行内改名激活中不抢焦点，否则会把刚弹出的改名输入框顶掉）。② **预览浮层只认 Esc 关闭（2026-10 用户口径：空格只负责开、不再负责关；浮层内按空格只 prevent 不透传）**——历史上曾因「空格既开又关」出过闪关竞态（打开那次按键的浮层关闭监听器在冒泡到 document 前就挂上了、同一按键把刚开的浮层立刻关掉，同步 `querySelector` 检查刚好撞见会误判为正常，MutationObserver 盯 `.fm-viewer` 的 ADDED→REMOVED 才定案）；改成 Esc-only 后该竞态类别消失，**`defaultPrevented` 守卫仍保留作防御**。搜索输入框焦点下同理：浮层开着时空格直接吞掉（不关也不打进搜索词）。**别把「空格关闭」改回来**。
- **索引状态必须有「空」与「错」两个可见态**：`files_index_meta` 记 `last_at` / `last_stats` / `last_error`（api `_index_work` 落库、status 随包返回；调度器增量刷新写同一份 meta，别只写 last_at）；前端横幅按「未建 / 运行中 / 已建但空 / 出错」四态渲染（橙色的 warn 态）。**别只认 `count > 0`**——扫了空目录/目录被排除时任务其实成功，只看 count 会把「建了但为空」显示成「从没建过」（2026-10 真实反馈：选到空目录后界面原样重复"还没建立索引"、像什么都没发生）；启动后若两次请求间已扫完，回执要按结果给（已就绪 N 项 / 没扫到文件），不能只说「已开始」。**「跳过部分目录」不算错**：整盘扫描必然遇到无权限 / 被占用的目录（如 `C:\Users\Public\Documents\My Videos` 这类 junction），完成但 `last_error_count > 0` 是常态——只进日志 + 索引按钮 tooltip + 弹窗「上次扫描」行，**不进橙色报警条**（报警条只留给 job 级崩溃 `idx.error`；2026-10 实测整盘 34 万项只跳过 1 个目录，当报警显示会吓到用户）。
- 文件操作后 `_index_touch` 热更新索引是**尽力而为**（失败只记日志，下一轮扫描收敛）；查重结果里的「保留 1 个」走删除接口 → 就地修剪结果列表，不重扫；**查重组数下发给前端的上限是 `MAX_DUPE_GROUPS=100`**（按可回收空间降序取头部、`group_total` 照报全量——整盘查重上万组，全量渲染会把滚动拖死，2026-10 实测 C:\ 18779 组；组内路径前端只显示前 20 条但删除仍处理全部）；空间分析 / 批量重命名弹窗 **body 固定高度**（内部滚动，打开与出结果不跳高度）。空间分析的动效口径：**目录占用行是「相对最大值」占比条**（右侧 % 数是对总量），条宽过渡 `--ease-slide` 且先 0 后放才播得出来；**查重中顶部是流动线而不是百分比进度条**（扫描前不知道总量，假装就是假数据）；结果容器挂 `.switch-enter` **一处**进场——**绝不逐组/逐行动画**（100 组会拖成幻灯片）；不做 treemap（要看树图装 WizTree，我们保留「定位」跳转）。
- **搜索小窗的交互面（2026-10 补齐，别往回退）**：单击选中 / 双击或 Enter 打开 / Ctrl+Enter 定位 / Ctrl+C 复制路径 / **Tab·→·右键 = 动作面板**（打开·定位·复制路径·复制文件名·发去工具——发去工具先 POST `/api/paths/allow` 再经 jsapi `nav_main` 桥唤起主窗带 `?in=`，浏览器模式降级提示）；空输入显示**最近打开**（`file_usage` 表，`files_open` 时记录、touch 裁剪到 500 条）+ 语法示例 chips（点击填入）；Esc 两段式（有输入先清空、空输入才关闭）；↑ 空输入召回上次搜索词（`vigil_fq_last`）；结果排序 = 命中质量 rank（前缀>子串>其余，见 `file_index.search`）→ 目录前 → `file_usage.hits` → mtime → 名称；结果带 `match`（name/pinyin/content）供「拼/文」徽章，路径显示保尾截断（`tailPath`），结果被 LIMIT 截断时底部说清「共 N 条」。
- **主页面搜索结果视图（`searchRes` 优先级最高，进目录/定位前必须先 `leaveSearch()`）**：双击目录、「定位」按钮若只 `load()` 不清搜索，界面会纹丝不动（`searchRes ? 结果 : 浏览` 的渲染分支决定的——2026-10 真实反馈「双击进入不了」）。键盘两套入口：**顶部搜索框内** ↑↓/Enter/Ctrl+Enter（`onSearchHeadKey`）、**结果列表获得焦点后** ↑↓/Enter（`onSearchKey`）；**空格预览有且只有一个实现（`previewSearchHit`）配三重入口**——输入框内「已选中（sActive≥0）」时、结果列表焦点时、以及 document 兜底（焦点飘到 body/按钮上也生效，靠 `defaultPrevented` 去重；目标元素是输入框则跳过）——**输入框内未选中时空格仍是打字**（多词查询不能废；2026-10 真实反馈「选好文件按空格不能预览」，根因就是焦点还在输入框、空格被打进了搜索词）；选中行跟滚动（`.fm-srow.act` scrollIntoView）；搜索框里 Esc 两段式（先清空，再按才轮到「工具页 Esc 返回工具箱」的全局兜底）。

## 后端约定

- **依赖策略（2026-10 起放宽）**：**不再要求"核心零第三方依赖"**，可以引入依赖（含纯 Python 库，如 `jsonschema`）。仍然遵守两条：① **可选能力必须降级**——用 `try: import x except ImportError:` 包住，缺包时用内置实现或跳过该能力，绝不让主路径挂掉（桌面/ONNX/oss2/FFmpeg/`jsonschema` 都是这个模式）；② 新增依赖要写进 `requirements.txt`（或 `requirements-desktop.txt`）并说明用途，别只在自己机器上跑得起来。
- HTTP 层是标准库 `BaseHTTPRequestHandler`；JSON 走 `Api.handle`，裸字节流（上传/Range）走 `web_streams.py`。
- 路由表是显式列表（`api.py` `self.routes`），handler 签名 `(match, query, body) -> (status, dict)`，参数错抛 `ApiError`。
- Storage 单连接 + `RLock`，新代码不要开多连接；写路径经 Mixin 方法，别绕过。
- 密钥不进日志（`vigil_logging` 的 `_RedactFilter`）；webhook 只允许 `http(s)://`。
- **自动化任务的可靠性三件套（通知 / 重试 / 续跑）**：① 跑完通知——`deliver.notify`（`never`/`failure`（默认）/`always`）由 `Scheduler._notify_auto_result` 判定后走 `Notifier` 的 `auto` 事件（桌面弹窗/Toast/Webhook/邮件，渠道在「设置 → 通知渠道」），**定时任务无人值守，成败必须推得到人**；成功通知附产物开头 120 字摘要（光看「执行成功」不知道跑出了啥），`skipped` 也按 failure 档推「已跳过 · 无数据」；② 节点重试——`retry` 字段（0-3；AI 类节点默认 1，命令/脚本默认 0），**配置类检查（没配 Key）在重试循环之外**，别把它卷进重试（会把「去哪配」的提示换成模型裸报错）；③ 失败续跑——`auto_runs.node_outputs` 存各节点完整产出（单节点截 6 万字、总 80 万字上限），`run_task(resume_run_id=…)` → `execute_graph(cached_outputs=…)` 直接复用已算出的节点，接口 `POST /api/auto/tasks/run {resume_run_id}`（trigger=`resume`）。前端执行详情只有一份实现：`components/AutoRunView.jsx`（结果弹窗与 `AutoHistoryModal` 共用），别再写第二套步骤渲染。测试锁在 `test_auto_scheduler.AutoNotifyTest` / `test_auto_engine.ExecuteGraphTest`。
- **自动化任务是「AI 编译一次、按图执行」的节点图**（2026-10 扩展执行语义）。`auto_graph.NODE_TYPES` 是唯一注册表——校验、编译提示词、前端泛型表单三处同时生效，加节点/字段只改这一处。执行器分发收口在 `auto_engine._run_node_once`（重试循环与自愈重跑共用，改执行语义只改这里）：
  - **条件分支 `condition`**：AI 按 `criteria` 判定（json_mode），连线带 `branch: yes|no`（普通连线空串，`_clean_edge` 会清洗非法值）；只有被选分支上的下游真的执行，另一分支节点步骤标 `skipped`（画布虚线灰显，不是失败）。提示词口径「数据为空或拿不准一律不满足」——无人值守下漏跑一个分支比误跑好补救。前端在 condition 卡上画**两个出口端口**（绿=满足 1/3 高度、红=不满足 2/3 高度），连线按分支着色。
  - **AI 自愈**：`local_fetch`/`shell_run`/`script_run`/`http_fetch` 节点重试耗尽后，把「错误+参数+上游摘要」喂给模型出修正参数（`repair_node_params`，json_mode），**必须**过 `clean_params` 归一 + 危险命令闸门才重跑一次；参数没变（模型认为不是参数问题）保持原失败；单次运行自愈预算 `MAX_REPAIRS_PER_RUN=3`；`ai_generate/condition` 不参与（失败是网络/配置，没参数可修）；单步调试（`/api/auto/run-node`，`allow_repair=False`）保持确定性。自愈成功时节点步骤的 detail 记「首次失败 + AI 自愈已修正参数」，一个节点仍只占时间线一行，且修正参数随 `step.fixed_params` 留痕（收尾条「固化」按钮回写任务图，见下）。
  - **跨次记忆**：`ai_generate` 的 `memory=last` 把本任务上一次**成功且非空**的产出（截 8000 字）注入提示词——「对比上周/只写新增」靠它；失败历史与空产物不算「上次产出」，注入块由 `run_task` 查 `list_auto_runs` 得出、经 `execute_graph(memories=…)` 传入（memories 字典口径见下）。
  - **空数据跳过**：`local_fetch` 的 `skip_empty=skip` 且取数命中空标记（`_EMPTY_FETCH_RESULTS`：空串/「（查询无结果）」/「（该时间范围内没有提交记录）」）→ 整次运行 `status=skipped`，不跑下游、不投递；`_format_rows` 0 行时返回标记串是 skip 判定的依据，别改丢。
  - **调度四种**：`daily` / `weekly`（HH:MM + 星期）/ `interval`（1~72 小时，`_valid_schedule` 校验）/ `chain`（任务链，见下）。interval 按「上次跑完 + N 小时」判定且**从未跑过则立即跑**；`_auto_fired` 的按天 key 不适用于 interval（一天多次），防重靠 `last_run`（只在跑完时回写）+ `_auto_inflight` 两层。
  - **增量改图**：编排/对话请求带 `base_graph`（画布当前图）即为修改模式——模型输出**完整**新图，未提到的节点 id/参数/坐标原样保留。
  - **对话式编排（flow-chat，2026-10）**：底部编排面板是**聊天式四段**（`.auto-aibar` → `.auto-aibar-head` / `.auto-chat` 消息流 / `.auto-aibar-input` / `.auto-aibar-foot`）：头部**常驻**（徽标 + 「AI 编排」+「N 条对话」+ 右对齐「新对话」与收起键——第一条消息落下来时面板不再跳一下高度）；消息流 `max-height:320px` 内滚动（`scrollbar-gutter:stable`，出滚动条不横跳），用户气泡右 / AI 气泡左带圆形头像位、正文一律 `AiText` Markdown（错误分支共用同一只气泡，只是红字，别写第二种气泡）；输入是**凹槽**（`--surface-3` 底 + `:focus-within` 描主色），起手 1 行最多 5 行自增高（Enter 发送 / Shift+Enter 换行）；动作行＝左「⚡ 开始执行」+ 中按键提示 + 右**圆形主发送键**（`flex:none` 钉死、空输入 disabled）。**折叠不卸载**：胶囊与面板同时挂在 `.auto-dock` 里，靠 `.is-folded` 切状态——所以开合播得出过渡动画（条件渲染的元素没有「上一个状态」可插值），输入到一半的草稿也不会因折叠丢。动效分工：面板（div）用 `transform`（`translateY(--enter-y) scale(.96)` ↔ 原位，开 `--dur-slow --ease-out` 延 40ms、收 `--dur-fast`）；**胶囊是 `<button>`，动效必须走独立 `translate`/`scale` 属性**——它的 `:active` 会被全局按压反馈写 `transform`，用 transform 做动效两者互相覆盖。气泡进场用 `autoChatIn`（animation）、面板开合用 transition，不在同一元素＝没有叠两层淡入。**点画布空白处自动收起**：`AutoCanvas` 在 `startPan` 里上抛 `onBlankPress()`（该函数已有「只认画布本体 / `data-pan=1`」的闸，节点卡与左上节点面板都 stopPropagation，所以**点节点不收起**、检查器照常开），页面接 `applyFold(true)`；折叠状态只有 `applyFold` 一个写入口（同步落 `localStorage.vigil_auto_chat_fold`），别再散着 `setChatFolded`。**跟滚要看贴底状态**（`chatStickRef` + `onScroll`）：流式草稿每 400ms 更新，用户往上翻看时不许把他拽回底部，只有发送/原本贴底才跟随。**胶囊/面板居中一律用 `left:0; right:0; margin-inline:auto`，绝不用 `left:50% + translateX(-50%)`**——按钮按压反馈（base.css）会写 transform，`:active` 一按就把居中覆盖、胶囊横跳半个身位、mouseup 落到画布、click 永不触发（2026-10-15 用户报「点击好几次打不开」的真凶；全局反馈**没有**换成独立 `scale`——首页 / 小说 / SSH 另有 6 处自己写 `:active{transform}` 的按压，换了会变成双重缩放）。思考过程流式进 `status.reasoning`（截 12000 字、只进内存 job 不落库），气泡里默认折叠成「深度思考 · N 字」可展开。**单行 Input 写长需求是灾难**（2026-10 用户截图反馈），别改回去。用户说需求 → 模型先检查当前图（缺节点/参数可执行性/歧义），讨论方案 → 用户说「开始执行」才 emit_graph 提交，提交即 dry-run，失败原因作为工具结果回喂（模型修正重提或如实说明）→ 总结回复。**会话落库**（2026-10 用户点名「保存一下会话历史」——以前只在前端内存里，切页/重启就丢）：`auto_chat_sessions` / `auto_chat_msgs` 两表，一个任务一份「最近会话」；第一句话常发生在画布还没保存成任务之前，所以 `task_id` 可空、`auto_chat_touch` **只挂没主的**会话（已归属的不搬家；前端跨任务发消息时不带旧 session_id，AutoPage 的 sameTask 判定，双保险）；user 消息随 `POST /api/auto/flow-chat` 进库、助手回复在 job 收尾进库（错误也落，带 `applied`/`is_err` 标记），随请求带的历史**不重存**；`GET /api/auto/chat?task_id=` 载入、`POST /api/auto/chat/new` 开新段、删任务级联清会话。`POST /api/auto/flow-chat` = 一个后台 job（复用编译 job 字典与状态接口，status 多带 `reply`、`draft` 与 `reasoning`）；base_graph 是画布当前图——**画布是图的真源**，出图不落库、由自动保存接管；预算 `FLOW_CHAT_TURNS_MAX=5` 轮（设置可调，编排会话历史条数上限 `FLOW_CHAT_MAX_HISTORY` 只是护栏，真闸门是「设置 → AI 设置 → 会话上下文」预算）。三条硬规矩（都来自 2026-10-15 的真实抱怨「AI 回复之后不会自己动手编排」，用真实模型复现确认过）：① **先谈方案，说「开始执行」才动图**——工作模式分讨论轮与执行轮：讨论轮（用户在聊方案/提问题）模型只回文本是**正确行为**，绝不催办；执行轮 = 用户最后一条消息命中 `_is_go_signal`（开始执行/动手吧/可以了/出图吧/go…，措辞表见 `_GO_RE`，讨论措辞不得误触发）而模型仍未发 tool_call 时，服务端在同一回合内追一次 `FLOW_CHAT_NUDGE` 催办重跑（**只追一次**，实测它连着三轮都只追问「路径用哪个」，画布永远不动）。两条历史教训都别忘：无差别催办会毁掉「和它讨论方案」的能力（用户 2026-10-15 点名要持续沟通），完全不催办会让执行指令石沉大海。② **提交失败要留下真因**——参数不是 JSON / 没有 nodes / 结构不合法 / 试跑失败，各自的 `problem` 文案既回喂给模型**也写日志**（以前只有一行「模型提交图（0 节点）」，三种失败分不开、排查全靠猜），`finish_reason=length` 时直接提示调大 Max Tokens；轮次用尽仍没图时 reply 要说清「我几次提交的图都没通过校验」，绝不回空串让界面显示「已处理」。③ **模型漏带节点要点名**——修改模式下把 `base` 里被丢掉的节点 id 写进 reply（「新图比原图少了 N 个节点…」），丢了东西不能无声。配套流式：一次深度思考实测 117~164 秒、整段对话可到 4 分钟以上，所以前端**不能按固定总时长判超时**——`draft`/`state`/`turn` 任一变化都算「有进展」，静止超 `CHAT_IDLE_MS`(2 分钟) 或总超 `CHAT_HARD_CAP_MS`(15 分钟) 才收，同时把草稿实时打字进气泡（`AiText streaming`）；只显示「正在编排…」就是用户眼里的「卡住」。一次性 `/api/auto/compile` 保留（内部复用与契约测试仍用），**前端编排只走 flow-chat**。
  - **编译自检（试跑 + 自修复）**：编译产出图后自动 dry-run 一轮——只真跑 local_fetch（SQL/路径是高频错误源），其余节点占位（shell/脚本/http 有真实副作用，必须等用户确认图之后）；失败把原因回喂修复器（`_compile_self_heal`，emit_graph 修一轮）再试跑；修不好图照常返回、警告写进 notes——用户不当第一个测试员，但试跑问题绝不静默。
  - **节点全景（2026-10 扩到 8 类）**：5 类基础节点之外新增 **http_fetch**（仅 http(s)，非 2xx 按失败处理，错误带状态码与响应开头，可自愈；URL 参数每行 key=value 自动拼查询串，请求体分 JSON（发送前校验 + 自动 Content-Type）/表单/纯文本，请求头里写了 Content-Type 则以用户为准）、**save_file**（上游产出/自定义内容落 UTF-8 文件，显式编码由节点保证，凭据路径拒写）、**notify**（流程中途发通知，走 Notifier 现有渠道；notifier 由调度器经 `run_task(notifier=…)` 线程进来，调试不传只留痕）。三者都过 `normalize` 参数归一；前端检查器对这三类走**通用 schema 渲染**（后端加字段前端零改动）。**路径字段带 `picker` 标记**：检查器渲染「选择」按钮调系统选择框（`pick_folder`/`pick_compare_file`/`pick_save_path`，另存为是 jsapi 的 SAVE_DIALOG 新方法），浏览器里降级为提示手动粘贴——覆盖取数的仓库/文件路径、写文件路径与命令/脚本的**工作目录 cwd**（取数的 path 由 source 动态决定 dir/file，不走标记）；注册表字段的 `picker` 属性只给前端看，别塞进提示词口径。**节点定位口径**：受控原语（取数/写文件/HTTP/通知）与万能逃生舱（命令/脚本）是有意分层、不是重复——各节点 desc 已写明「读文件用取数、落盘用写文件、调接口用 HTTP」，改 desc 时别把这层取舍删掉。**JSON 请求体是 CodeMirror 编辑器**（`JsonCodeEditor.jsx`，`@uiw/react-codemirror` + `@codemirror/lang-json` + `@codemirror/lint`，前端新增依赖的用途即此）：语法高亮 + jsonParseLinter 行内标错，输入时所见即所是，经 React.lazy 单独分包不进主包，配色跟随 html[data-theme]；HTTP body 的 JSON 模式走它，后端发送前校验仍是兜底——别退回纯 textarea。
  - **AI 查证（工具模式）**：ai_generate `with_tools=on` 时走只读工具循环（`query_db`/`read_file`/`git_log`，与取数节点同一套安全边界），预算 `AI_TOOL_CALLS_MAX=8` 次调用 / `AI_TOOL_TURNS_MAX=6` 轮往复，次数用尽强制要求直接产出；工具错误转文字回喂模型，不炸生成。**工具回合绝不带 json_mode**。
  - **结构化输出**：ai_generate `output_format=json` 走 json_mode（语法合法 JSON，下游脚本可直接解析）；与工具模式互斥。
  - **跨次记忆升级**：`memories` 字典 {"last":…, "external":…}——`memory=other` 按名称引用其他任务最近一次成功产出（`_resolve_memory_source`，精确匹配优先其次包含），找不到按「不参考」跑，绝不挡流程。
  - **任务链（kind=chain）**：schedule={"kind":"chain","task_id":N}——任务 N 成功后点燃下游；防环三层：只认 ok、`CHAIN_DEPTH_MAX=5` 深度封顶、inflight 防重；时间调度忽略 chain；保存时校验上游存在且不能是自己。
  - **自愈固化**：自愈修正的参数随步骤留痕（`step.fixed_params`），收尾条出「固化自愈参数(N)」按钮 → `POST /api/auto/tasks/apply-repair` 才回写任务图（改图必须经过人手确认）；失败且自愈也没救回来时收尾条提示人工调整。
  - **任务健康度**：列表卡显示最近 20 次运行的成功率/均耗时/自愈运行次数（`_task_health_stats` + `storage.count_auto_repairs`，LIKE 扫 steps 不解析全量 JSON）。
  - **画布布局约束**：左上是常驻节点面板（`.auto-palette`，150px 宽），自动排布（`_auto_layout`）与手动加节点的默认 x 从 240~250 起排，别改回去——否则首个节点被面板压住。
  - **详情页是满高工作台（2026-10 二次重构，别改回「页头+编排框」的老布局）**：44px 瘦顶栏（返回/状态点/任务名就地编辑/上次运行/保存状态字/调度 chip/历史/立即运行/更多）→ 画布吃满剩余高度；调度/提醒/启用收在调度 chip 的 Popover 里。**保存是自动的**（防抖 1.2s + 运行/返回前冲刷 + 单飞防乱序，「立即运行」没有"先保存再运行"的限制）——前端没有保存按钮，顶栏只显示状态字。**节点编辑只有右侧检查器一个入口**（`AutoNodePanel.jsx`，选中即开、点空白即关；旧的 `AutoNodeModal` 弹窗已删除，别再引入第二套编辑界面）。**检查器悬浮在画布右缘（不占列、画布不回流），拖动画布/拖节点期间必须隐藏**——AutoCanvas 在事件回调里同步上抛 `onDraggingChange`（别改回 effect 转发，慢一帧面板会闪现），面板用 `is-hidden` 淡出且保持挂载（表单/试跑结果不丢）。AI 编排是画布**底部悬浮的聊天面板**（`.auto-aibar` 四段：常驻头部 / 消息流 / 输入区 / 动作行，结构见上条 flow-chat）。**运行反馈只留画布一处**：顶部中央的「运行状态位」——运行中是 HUD 进度条，跑完同位换成收尾条（`.auto-runbar`，「查看结果」进弹窗）；**不发应用内通知卡**（运行中/完成都不发，人不在画布前由 deliver.notify 的系统级渠道负责），别再把两套完成提示叠回来。**卡片正文是摘要**（最多 3 行截断，meta 只放非默认参数；拖动时卡身淡出、连线删除钮隐藏），全文看检查器。**节点运行动画是「绕卡进度环」**（conic-gradient + mask 露 2px 边，`@property --run-p` 插值）：st-running 主色光循环绕行，st-ok 绿色光走满一圈（.48s）才弹完成徽章，随后 `.auto-edge-live` 流向下一节点；别再往卡片头加第二道光带。删组件/删样式前先确认 `.auto-*` 契约测试与 payload 契约（`test_auto_api.AutoPagePayloadContractTest`）还能过。
- **自动化任务的本地命令/脚本（`shell_run` / `script_run`）有硬安全闸门**：危险指令判定唯一实现在 `auto_graph.command_reject_reason`（规则清单**可加不可松**，宁可误杀；命令行规则之外另收脚本级递归删除 `shutil.rmtree` / `fs.rm … recursive` / `rimraf`），**落图（`normalize`）与执行（`auto_engine._exec_shell` / `_exec_script`）两道门都调它**——安全控制允许这种冗余，别删任何一道；编译提示词第 8 条把边界告知模型。带超时（`timeout_sec` 1~300）与输出截断，工作目录过 `path_is_sensitive`。**上游产出经 stdin 喂给命令/脚本**（`input=`），没有上游必须 `stdin=DEVNULL` 立即 EOF——绝不继承控制台 stdin（真实卡死：`[Console]::In.ReadToEnd()` 等到天荒地老）；**Windows 上命令统一前置 `chcp 65001`**（PowerShell 5.1 的 `[Console]::In` 默认按 OEM 936 解码 UTF-8 stdin，会把「开发日志」读成「寮€鍙戞棩蹇?），落盘编码由提示词侧要求显式 UTF-8（Python `open(..., encoding='utf-8')` / `Set-Content -Encoding UTF8`）。执行全程 INFO 级逐步日志（节点开始/完成/失败 + 命令与超时摘要），卡在哪看控制台最后一行。启动时 `Scheduler` 调 `storage.mark_interrupted_runs()` 收尾孤儿 running 行（否则界面永远转圈 + 再跑 409）。**但那条只覆盖「进程死了」**：线程池里没进引擎就退出（任务被删、已停用）同样要把那条 run 行收尾——一律走 `Scheduler._abandon_run(run_id, task_id, reason)`，漏了就是用户看到的「点立即运行卡在转圈，之后再点全被 409 顶死」。**口径：`enabled` 只管定时与链式自动触发，手动「立即运行」（`trigger` 属 `Scheduler.MANUAL_TRIGGERS` = manual/resume）对停用任务照常执行**，别拿调度开关去拦显式意图；前端 `AutoPage.jsx` 的 run 轮询也要有连续失败/超时收尾（见「前端轮询失败不许静默」）。脚本按语言落临时文件执行（Python 走 `_python_executable` 解析——开发机直接用 `sys.executable`，**打包版里它是 Vigil.exe，跑 .py 等于再开一个桌面端会被单例锁拒绝**（2026-10-15 安装版真实事故），按「安装目录捆绑的 python/ → 系统 PATH」找真实解释器（release 时捆绑 3.11 embeddable，见打包节），都找不到给「装 Python 3」的中文提示；JS 用 `node`，缺 node 给中文提示）。测试锁在 `tests/test_auto_graph.py::CommandSafetyTest`（**放行清单也受保护**，别把日常构建/查询命令误伤进去）。
- **GitHub 热榜：口径与语言的唯一真源是 `vigil/trending.py` 的 `_SCOPE_SPECS` / `LANGS`**（注册表模式）。加一个榜＝加一条表项（`label` / `sub` / `source` / `since` / `lookback` / `topic` / `window`），校验、查询串、页签元数据三处同时生效；`GET /api/trending` 把 `scopes`/`langs` 随包返回，**前端不许再手写第二份口径清单**（以前 `TrendingPage.jsx` 自己写了一份 `SCOPES`，加口径要改两处、必然漂移；`tests/test_trending.py::TrendingFrontendContractTest` 用文本契约钉住）。两条取数路径由 `source` 决定：① `source:"html"`（`hot`/`week`/`month`）读官方 Trending 页——**GitHub 明确不提供 /trending 的 API**，只能抓 `article.Box-row`，好处是不吃 API 配额、自带「N stars today/this week/this month」，且**按新增星标排、不限建库时间**，这是 Search 的 `created:>=` 口径永远看不到的「老仓库突然爆火」；② Search API（`new`/`ai`）用 `_query` 按表项拼 q。五条约定：(a) 缓存 key 是 `日期|scope`，**选了语言才追加 `|语言`**（留空沿用老 key，历史数据与既有测试不失效）；(b) `window` 决定「和哪一期比」——日环比比昨天、周榜比 7 天前、月榜比 30 天前，`attach_history` 据此对出 `delta_stars` / `rank_change` / `new_entry` / `streak_days`，**没有上一期就返回 False 且一个字段都不写**（把「不知道」报成「没涨」就是假数据），并回一句 `note` 让前端说明，别默默少列；所以历史必须连续：调度器 `_trending_daily_fetch` 每天落库一次（`github.auto_fetch` 开关 + `github.fetch_time` 时刻，五步契约走全），只靠用户打开页面则哪天没打开哪天断档。时刻判定走 `_trending_due(now)`（`now >= 今天那个点`，`00:00` = 一起来就抓），**判定只看「过没过去」而不是一次性窗口**——应用当时没开、或抓取失败在退避，当天之后任何一轮检查都会补上；**测试里必须把 fetch_time 设成 `00:00`**，否则 09:00 之前跑用例会「什么都没做也通过」，是假绿不是假红）；(c) HTML 不是契约：正则解析条数低于 `HTML_MIN_ITEMS` 就当改版，**降级让 AI 读页面**（`_parse_html_with_llm`，json_mode + `validate_json`），**防幻觉硬闸：抽出的 repo 必须出现在原始 HTML 里，否则整条丢弃并记日志**——把「编造项目」降级成「漏列」；没配 AI 就用已解析的部分，一条都没有才抛中文 `ValueError`，绝不出静默空榜；(d) star/fork 的取数正则是 `stargazers"[^>]*>(?:\s*<[^>]+>)*\s*([\d,]+)`——**必须只跳标签不跳数字**，写成 `>.*?([\d,]+)` 会抓到 svg 的 `height="16"` 当成星标数（真实页面踩过，测试 fixture 里因此要带带属性的 svg）；(e) `flag_suspicion` 给疑似刷星项写 `suspect` 理由，**只标注、不排除**——实测官方榜首就是农场（2026-10：`morluto/rea` 标称本周 +21 万★，但 24.6 万★ 只有 833 个 watcher；另一例：建库 15 天 6.1 万★、1813 个 issue、同账号两个万星孪生仓库），静默删项用户既不知道少了什么也无从纠正；五条信号（forks>stars / 新建仓库 issue≥200 / 爆星却几乎无 fork / 同作者多仓库霸榜 / **官方标称 gained 与我们两次快照差得对不上**）都只用榜单自带字段，宁可漏标也不误伤真爆款。**星标增量、排名变化、连续在榜、存疑标记都是视图字段**：`_persistable` 落库前剥掉（`_ITEM_VOLATILE` / `_ROW_VOLATILE`），每次读按最新历史重算。已删掉「总榜」（`stars>1000` 按星标排序实测天天是 build-your-own-x / awesome / public-apis 那几个，零变化零信息量），别再加回来。
- 可选能力缺失时给中文可执行提示（该装什么），不要抛英文栈给用户。

## 命令行（Windows 开发机）

**不要写死工具路径**——开发机不止一台，`bash.exe` / `pwsh.exe` 装在哪会变（系统 Git、PortableGit、MSIX 别名各不相同）。**每次先探一次，再决定用哪条命令**；探出来的绝对路径只用于当前会话，别抄进文档或脚本。

### 第一步：探测当前会话的工具链

```bash
# Git Bash 在哪 —— Agent 的 Bash 工具本身就是 Git Bash，这条最可靠
which bash && cygpath -w "$(which bash)"   # → 形如 F:\...\PortableGit\usr\bin\bash.exe
bash --version | head -1                   # → GNU bash 5.x (x86_64-pc-cygwin)
which git && git --version                 # git 通常在同一发行版里（.../mingw64/bin/git）
```

```powershell
# PowerShell 7（pwsh）在哪、几版；以及"当前这个 shell 自己是几版"
(Get-Command pwsh -ErrorAction SilentlyContinue).Source
$PSVersionTable.PSVersion.ToString()
$PSVersionTable.PSEdition                   # Desktop = 5.1；Core = 7.x
```

示例输出（本机实测，仅示意格式，**以实际探测为准**）：

```
bash  → F:\...\resources\vendor\PortableGit\usr\bin\bash.exe   (bash 5.3.15)
pwsh  → C:\Users\<用户>\AppData\Local\Microsoft\WindowsApps\pwsh.exe   (7.6.7)
当前 shell → 5.1.22621.7582 / PSEdition=Desktop
```

### 两个必踩的坑（实测踩过）

1. **从 PowerShell 敲 `bash`，命中的是 WSL，不是 Git Bash。**
   `Get-Command bash` 返回的是 `C:\Windows\system32\bash.exe`（WSL 存根）——那是**另一个 Linux 环境**：
   `/f/...` 这类路径不通、Windows 侧的 python 也不在 PATH 里。要 Git Bash **必须用上面探出来的完整 `bash.exe` 路径**，别直接写 `bash`。
2. **会话里的 PowerShell 可能是 5.1，不是 7.x。**
   即使机器装了 pwsh 7（`pwsh.exe` 在 `%LOCALAPPDATA%\Microsoft\WindowsApps\`），Agent 的 pwsh 工具仍可能起在
   **Windows PowerShell 5.1**（判据：`$PSVersionTable.PSEdition -eq 'Desktop'`）。
   5.1 会**改写引号、`$`、反斜杠**（连嵌套双引号都吃掉）——所以**转义敏感的命令一律交给 Git Bash**，
   不要赌当前 shell 是 7.x，先跑一次 `$PSVersionTable.PSVersion` 确认。

### 用法约定

- **单行 / 简单命令**：当前 shell 直接跑（先按上面确认它是 5.1 还是 7.x）。
- **多行脚本 / 大量引号 / heredoc / 需要 `grep|sed|awk|find|xargs`**：**优先 Git Bash**（零转义最稳），
  或写成临时 `.sh` / `.py` 文件再执行；**临时文件用完删掉，别留在仓库**。
- **Agent 侧**：Bash 工具本身就是 Git Bash，这类活直接用它，不必从 pwsh 绕。
- 中文输出：bash 里 `export PYTHONIOENCODING=utf-8`；pwsh 里 `$env:PYTHONIOENCODING='utf-8'`
  （pwsh 7 默认 UTF-8，通常不用设；5.1 建议显式设）。
- Git Bash 调用模板（把 `<BASH>` 换成上面探出的真实路径，工作区路径按实际改）：

```powershell
# ① 复杂/多行命令：先用编辑器写 .sh 文件，再执行（零转义，最稳）
& '<BASH>' --noprofile --norc /f/dkj/project/vigil/tools/xxx.sh

# ② 一行命令：--% 停止 PowerShell 解析，引号原样交给 bash
& '<BASH>' --% -c "cd /f/dkj/project/vigil && PYTHONIOENCODING=utf-8 python -m unittest discover -s tests -p 'test_novel*.py' 2>&1 | tail -3"
```

- **盘符映射规则**：Windows 的 `F:\a\b` → bash 的 `/f/a/b`（**盘符小写 + 正斜杠**）；
  `F:\...` 反斜杠形式只用于 PowerShell 侧的可执行文件路径。当前工作区是 `F:\dkj\project\vigil` → `/f/dkj/project/vigil`。
- Unix 工具齐全：`grep / sed / awk / sort / head / tail / find / xargs`（Git 的 `usr\bin`）；`npm run build` 在 bash 里也正常。

## 测试

**默认只跑「与本次改动相关的测试」，不要每次都跑全量**（全量 ~2 分钟、结果噪音大，用户明确要求）：

```bash
# 小说模块改动（vigil/novels/*、vigil/api/novels.py、vigil/tools/…）
python -m unittest tests.test_novels tests.test_novel_agent tests.test_novel_limits \
                  tests.test_novel_gen tests.test_novel_quality tests.test_novel_truncate \
                  tests.test_novel_session_reasoning
# LLM 层（reports.py 的思考/JSON/校验）
python -m unittest tests.test_llm_thinking tests.test_llm_json_mode tests.test_llm_json_output tests.test_llm_polish
# 设置契约 / 路由层
python -m unittest tests.test_settings_payload tests.test_api
# GitHub 热榜（trending.py 口径注册表/环比/存疑 + 调度器每日落库 + 前端文本契约）
python -m unittest tests.test_trending
# 报告侧
python -m unittest tests.test_devlog tests.test_reports
```

- 先按「改到哪个模块」挑文件（`tests/test_*.py` 一个域一个文件，`test_novel_*` 是小说细分：agent/bible_fill/body_prev/cover/gen/limits/prefs_rules/quality/resume/safety/stop/style/title/truncate）。
- **`python -m unittest discover -s tests` 只在三种情况跑**：① 发布前 ② 改动横跨多个域（如同时动 storage + api + 前端）③ 用户明确要求。
- **在 Python 3.10 上全量会有一条「假红」**：`test_record_tools.WindowCaptureThreadTest.test_feeds_at_wall_clock_pace` 断言 100fps 下 0.3s 出 ~30 帧。Windows 上 3.10 的 `time.sleep` 粒度约 15.6ms（3.11+ 才切到高精度 waitable timer），而抓帧线程间隔是 10ms——睡过头后被「落后超过一帧即重新对齐」丢帧，只能跑到 ~70fps。**这是环境限制不是回归**：同一条在 3.13 上通过，且只影响 fps ≥ ~65 的录制目标（默认 30fps 不受影响）。要根治得在 `_window_capture_thread` 里调 `timeBeginPeriod(1)` 或改 waitable timer——属录制侧改动，需真机录制验证，别顺手改。
- 前端改动没有单测：跑 `cd frontend && npm run build`（内含 `check-jsx` 门禁）。跨前后端的形状（如 `BLOCKING_TYPES`、设置 payload 字段）**补一条文本契约测试**，比全量跑更值。
- Win32/GUI 用 Fake 对象隔离（见 `test_clipboard_auto_paste`、`test_foreground`）；**不要**在测试里杀真进程、弹真窗。
- 新增设置/路由时补一条契约测试，防止前后端形状漂移。

## 打包与发布（很少动）

- PyInstaller **onedir**（onefile 有 `%TEMP%` DLL 竞态，别改成 onefile）。
- 版本与 `update.json` 走 `tools/release.py`；ONNX 模型不进 git，见 `models/NOTICE.md`。release.py 的构建预检**覆盖两份依赖清单**（`requirements-desktop.txt` + `requirements.txt`，缺哪个自动 pip 补装——漏装 = 打出来的包静默降级，2026-10-16 实测「桌面依赖就绪」掩盖了 `requirements.txt` 里的 pypinyin 缺失；注意 `pip show` 的退出码在「部分命中」时返回 0，缺失名单要从 WARNING 文本解析）；**release.py 会在 PyInstaller 之后自动捆绑内嵌 Python**（`dist/Vigil/python/`：官方 3.11 embeddable + `._pth` 启用 import site + 预装 pip/requests，zip 缓存到 `build/`）——脚本节点因此在没装 Python 的机器上开箱可用；下载/捆绑失败只警告跳过（脚本节点退回系统 Python 口径），Inno 的 `recursesubdirs` 会自动带上 python/ 目录。
- **双击安装报 `Setup was unable to create the directory ...\Temp\is-*.tmp  Error 5 拒绝访问` ＝ 项目目录被打了 Low 完整性标签**（2026-10-12 真踩过，重点看这条）：
  - **因果链**：带沙箱的智能体工具在项目里跑过命令/构建（沙箱给工作区打 `Mandatory Label\Low:(OI)(CI)` + 一套沙箱 DACL，让 Low 沙进程能写工作区、写不了系统其它地方）→ 打包产物继承 Low → **Windows 规则：新进程 IL = min(调用者, 镜像文件标签)**，双击时 Explorer 哪怕是 High，安装进程也跑在 Low → Low 写 Medium 的 `%TEMP%` 被 no-write-up 拒 → Error 5。向导之前的外层加载器就挂了，**与安装包内容无关**；`/LOG` 都不会生成。
  - **症状边界**：项目树内所有 exe 都中招（含 `dist\Vigil\Vigil.exe` 便携版：进程 Low 写不了 `%APPDATA%\vigil`）；已装到 `%LOCALAPPDATA%\Programs\Vigil` 的程序不回溯、不受影响；应用内升级（安装器下到数据目录再跑）也不受影响。
  - **诊断**：`icacls "F:\dkj\project\vigil"` 和 `icacls dist\VigilSetup-*.exe` 看 `Mandatory Label` 行。**注意 `Get-Acl`/`.Sddl` 默认不读 SACL，看不到标签**——只信 `icacls`。进程侧验证：双击出错时 Setup 进程活着，读其 token IntegrityLevel 会是 `S-1-16-4096`(Low)。
  - **解决**（两条，顺序不能反；PowerShell 下 `(OI)(CI)` 必须加引号，否则被当语法解析）：
    ```
    icacls "F:\dkj\project\vigil" /setintegritylevel M /T /C      # 先递归改现有 6 万+文件
    icacls "F:\dkj\project\vigil" /setintegritylevel "(OI)(CI)M"  # 后给根目录补继承标志（前一条会把根的标志剥掉）
    ```
  - **复发**：只要又让沙箱智能体碰这个目录就可能再打上。打包后双击安装前先 `icacls` 看一眼；见到 Low 重跑上面两条。沙箱那套 DACL（自定义 SID、`Everyone` deny DeleteChild）与标签是配套的，改标签不影响它。

## 已知可选依赖基线

开发机缺 `oss2` / ONNX 时，`test_cloud`、`test_remove_watermark`、部分桌面小窗用例会挂——这是环境缺包，不是回归。跑全量前先心里有数。
