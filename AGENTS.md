# AGENTS.md — 日迹 Daymark / vigil 开发约定

给后续迭代者（人和 Agent）看的「新代码放哪、怎么加」速查。架构总览见 `README.md`。

## 项目定位（改代码前先对齐）

- **本地优先、单人 Windows 工具**：主路径尽量少依赖（好装、好排查），但**不再禁止第三方库**——引入前说清用途，并保证「缺这个包时主路径照样能跑」（可选能力一律 try-import + 降级，见后端约定）。
- 数据在本地 SQLite 单文件；云端只做多设备同步，不是多租户服务。
- 对外名「日迹 Daymark」，包名/数据目录仍是 `vigil`。

## 分层与新代码落点

```
入口 vigil.py / desktop.py
  → vigil/app.py        HTTP 分发（静态/流式/JSON + 跨站/密码）
  → vigil/api.py        路由表 + Api 组装（各域 Mixin）
  → vigil/api_*.py      某域的 HTTP handler
  → 领域模块            reports / notes / sync / checker / …
  → vigil/storage*.py   SQLite + 文件
  → vigil/scheduler.py  定时任务与监控状态机
```

| 要加什么 | 放哪 |
| --- | --- |
| 新 REST 接口 | 对应域 `api_*.py` 的 Mixin 方法 + 在 `api.py` 的 `routes` 加一行正则 |
| 新定时任务 | `scheduler.py` 的 `_loop` 周期表（写清间隔与防重） |
| 新业务表 | `storage_schema.py` 的 SCHEMA + 对应 `storage_*.py`；全文检索补 FTS 触发器 |
| 新设置项 | **先改 `settings_contract.py`**（见下节），再接到 `api_settings` 与前端面板 |
| 新前端页面 | `frontend/src/pages/` + `routes.js` 注册 + `App.jsx` lazy/渲染分支 |
| 新设置面板 | `frontend/src/pages/settings/panels/` + `settingsMeta.js` 分组 |
| 新热键小窗 | 参照 `quick.jsx` / `desktop_feature_windows.py` 的隐藏复用模式 |
| 图片/视频工具 | 业务在 `image_tools.py` / `video_tools.py`，HTTP 在 `api_images.py` / `api_video.py` |

**别放错：**

- `api_settings.py` 只管设置读写、头像、通知测试——图片处理在 `api_images.py`。
- `App.jsx` 只做壳（会话/路由/守卫/页面装配）；侧栏 `SideNav.jsx`、顶栏 `TopBar.jsx`、路由表 `routes.js` 已拆出，别再塞回去。
- 同步游标/设备信息在 `sync_state` 表，**不要**放进 `settings`（`set_setting` 是整值覆盖，会互相踩）。

## 设置契约（`vigil/settings_contract.py`）

一项设置的固定五步：

1. `DEFAULTS` 补默认值（有嵌套写进对应 domain）；
2. 需要进 UI 的，加进对应 `*_view` / `get_settings` 返回；
3. 可写的，在 `api_settings.save_settings` / `_save_*` 接字段并校验；
4. 前端面板 `pages/settings/panels/`，分类 `settingsMeta.js`；
5. 调用方用 `storage.get_setting(domain)`，缺字段回落 `DEFAULTS`，**不要**各自写死魔法默认值。

敏感字段（API Key、SMTP 密码）在 view 里抹成 `has_*` 标记，明文永不回前端。**落盘现状（2026-10 核实）**：LLM Key / SMTP 密码 / SSH `password`+`key_passphrase` 都是**明文进 SQLite**（`settings_contract.py` 注释亦写明），只有 UI 登录密码是 PBKDF2 哈希（`api_auth._set_password`）；访问密码的会话 token 在内存 `api.sessions`，重启即失效、要重新登录。要上 DPAPI/加密是待办，别在文档或宣传里说成「已加密」。

**思考参数按厂商区分（`reports._THINK_SPECS` / `think_spec(cfg)` / `should_echo_reasoning(...)`，唯一开关处）**：目前覆盖 **MiMo（小米）** 与 **DeepSeek**，官方文档两条硬要求（两家**回传触发条件不同**，别一刀切）：
① 开关都是 `thinking.type = enabled|disabled`（非 OpenAI 标准参数，得放 body）——**"开"也要显式发**，别指望网关默认值；`off` 时一律发 `disabled`；没命中能力表的厂商保持老行为（只在关时发）。
② **回传 `reasoning_content`**：MiMo 是「**带 `tool_calls` 的那条** assistant 必须回传」(`echo_scope="calls"`)，DeepSeek 是「**只要请求带了 `tools`**，后续所有 assistant 都要回传，哪怕这轮没调用」(`echo_scope="tools"`)——判定统一走 `should_echo_reasoning(cfg, tools_present, has_tool_calls)`；`llm_tool_turn` 命中时把自家 `reasoning` 补成 `reasoning_content`。`_open_chat` 的 400 兜底：能补就补了重试；**手上没有思考可回传**（历史重建过）就**本轮关掉思考重试**，别让整条链 400（这一轮会退化成非思考，日志有 warning）。**跨轮回传 `reasoning_content`（小说会话已做，2026-10）**：`novel_session_msgs.reasoning` 列存每轮思考（`add_session_msg(reasoning=…)`，老库由 `_migrate` 自动补列），`run_session_turn` 重建历史走 `_history_msgs(history, cfg)`——按 `should_echo_reasoning(cfg, tools_present=True, has_tool_calls=False)` 口径补 `reasoning_content`：DeepSeek（tools 口径）带上、MiMo（calls 口径）历史里没有 tool_calls 不带、老行没存过思考就照旧纯文本（交给 `_open_chat` 关思考重试兜底）。SSH AI 会话 `ssh_ai_messages.reasoning` 只做展示、回放不带——那条链无 tools，不需要回传。测试锁在 `tests/test_novel_session_reasoning.py`。
③ 思考开启时采样参数失效：MiMo 强制 temperature/top_p = 1.0/0.95；DeepSeek 忽略 temperature，top_p 只在思考下生效（<0.95 按 0.95）。连接面板按厂商给了提示（`thinkingHint()`），别让人以为低温还在起作用。
④ DeepSeek 还有强度 `reasoning_effort = low|high|max`（默认 high，映射 minimal/low→low、medium/high→high、xhigh/ultra/max→max）——能力表里已记 `effort_levels`，**UI 暂未开放**，当前吃默认 high。
`_open_chat` 读错误体有讲究——**只在可能与思考有关时读**，读完写进 `e._dsh_body` 缓存（`_error_text` 会复用它做友好文案，如「Max Tokens 超限」）；提前把 body 读空会让那些提示退化成「Bad Request」（踩过一次）。
**结构化输出（JSON 模式）**：MiMo / DeepSeek 官方支持 `response_format={"type":"json_object"}`——**只保证语法合法的 JSON**，字段结构仍靠提示词（我们的 JSON 动作提示词都写了「只输出 JSON」＋字段表）。约定：只给**结果会被 `parse_json_block` 解析**的动作带（`novels_flow.run_generation_action._llm_json` → `invoke(json_mode=True)` → `reports.llm_call`），能力表 `_JSON_MODE_PROVIDERS`（mimo/deepseek/openai/zhipu/qwen/moonshot/siliconflow）＋域名兜底；**工具回合（`llm_tool_turn`）绝不带**（模型必须能正常发 tool_calls）。网关不认时 `_open_chat` 去掉字段重试并**记住这颗配置**（`_JSON_MODE_REJECTED`，按 base_url+model），否则每次 JSON 调用都白跑一趟 400。
DeepSeek 还有三条硬要求，都在代码里兜住了：① **prompt 必须出现 json 字样**（`_ensure_json_word` 兜底补一句 system 说明；重试提示也用小写 json）；② **JSON Output 有概率返回空 content**（官方已知问题）→ `llm_call` 见空内容且带 JSON 模式时**去掉 response_format 重试一次**，`_llm_json` 也改成「第一次带、重试不带」——一直带着它会一直空；③ 输出上限要够（我们的按动作 `action_max_tokens` + 截断检测兜）。
**结构校验**：`reports.validate_json(data, schema)` + `_JSON_SCHEMAS`（按动作登记：review/archive…）——装了 `jsonschema` 用它，没装走内置子集（type/required/properties/items/enum）。**只做诊断不拒绝**（不通过也照样用，因为下游各有缺字段兜底；但会写日志），符合文档「重试强化提示词 / 业务降级」的建议。
**LLM 连接与密钥**：多厂商多 key 的连接注册表在 `llm` 域（每条连接＝厂商+接口+密钥+默认模型，各场景任选一条）；调用方一律 `settings_contract.llm_config(storage, scene)` 取扁平配置，别再读 `report.llm` 的旧连接字段（provider/base_url/model/api_key 只作迁移来源与回滚兼容）。`report.llm` 只剩报告提示词侧（persona / few-shot / 分段 / 启用）。api_key 保存走掩码约定：不传＝保持、null＝清除、非空＝覆盖。**思考开关**三级值 `auto/on/off`（连接默认 + 小说写手 `thinking` / 评审 `review_thinking` 覆盖，`off` 才发 `thinking.type=disabled`），用户显式配置优先于 `novels._ACTIONS` 的动作内置值。设置页布局：「报告与 AI」组＝`ReportAiPanel`（开发日志+周报合并，只管提示词）/ `LlmPanel`（连接与密钥）/ `AiScenePanel.jsx` 的 SSH AI、笔记 AI、小说 AI、GitHub 热榜 AI 四个独立场景面板（场景 = settings_contract `DEFAULTS["ai"]` 里的 key，新增场景按五步契约走全）。

## 前端约定

- 多页入口：主应用 + `quick` / `clipboard` / `todo-quick` / `notify` / `ssh-quick` / `ip-quick` 六个小窗（新增小窗 = 前端 html+入口 jsx 进 `vite.config` input + `web_pages._page_html` + `app.py` 路径 + `HotkeyFeature`）；小窗**优先** `window.pywebview.api.*`，浏览器降级 `fetch /api/*`。
- **小窗第一原则是「快」**（热键呼出就要能用）：① **不要再画一遍产品名/窗口名**——原生标题栏已经是「日迹 · 待办 / 日迹 · 剪贴板历史」，小窗头部只留**状态与快捷键提示**（`.tqw-head` / `.cb-header` 都是 7px 内边距的瘦条；2026-10 用户反馈"出现多余产品名字"）；② **不加多余动效**——入场/淡入/位移一律不加，剪贴板列表本来就连 `transition: none !important`；也别把主窗的入场动画抄进小窗样式表（真源是 base.css 的 `.app-shell`，小窗根本没有那个节点，抄过去是死代码）。③ 小窗样式表是**独立全量包**（`styles/todo-quick.css`、`src/clipboard-popup.css`、`src/quick.css`…），改这里就等于改小窗最终观感，注意别把主窗才有的选择器搬进来。④ **快捷捕获默认不预设任何"额外条件"**：待办小窗默认「不定时 + 中优先级」，输入框回车就是一条干净的待办（旧版默认今天 18:00 + 提醒，会静默给每条待办挂上截止）；常用的三枚截止时间放**常驻 chips 一行**（一次点击），自定义时间/提醒/优先级收进折叠面板，而折叠开关上要**显示当前已选的摘要**（收起也看得见，别让选择静默生效）；`vigil-reshow` 时把草稿与这些选项一起复位（每次呼出都是干净的一笔）。**例外——启动器的新建待办是另一口径，别再当 bug 改**：`launcher.execute` 的 `todo-add` 默认「今天 18:00 截止（到点顺延明天）+ 提前 2 小时提醒」（`_default_todo_due()`，副标题动态显示今天/明天、回执带截止时刻），2026-10 用户明确要求；提醒不用创建侧兜底——调度器 30s 扫 `due_todo_reminders`（`remind_at <= now` 即触发，提醒点已过也立即发）。⑤ **无边框小窗**（`HotkeyFeature(frameless=True)`，目前只有 SSH 快捷终端）：没有原生标题栏，窗口是「进来就用」的整块工作面。**拖动不要依赖 pywebview**：这个版本的 `js/customize.js` 会调 `_jsApiCallback('pywebviewMoveWindow', …)`，而 Python 侧**没有接收者**（整包搜不到），`easy_drag` / `.pywebview-drag-region` 按下去毫无反应（真实反馈："拖动不了"）。做法是自己接一条：`.sshq-grip` 的 `onMouseDown` 记 `screenX/Y` 位移（`requestAnimationFrame` 合并）→ 本地桥 `move_ssh_quick(dx, dy)`（`desktop_jsapi._JsApi`，内部累计 `drag_pos` 后调 `Window.move()`）→ 窗口跟着鼠标走；拖动区那个空 `span` **必须有非 0 高度**（`align-self: stretch`），否则鼠标命中的是父元素、手势根本收不到。`create_window(easy_drag=False)` 仍然要关——`easy_drag` 会把整窗变成拖动区，终端里选字就废了。无边框窗**没有原生 ✕ 与最小化**，也**不能再拖边缘缩放**（WinForms 无边框窗的限制，要缩放得自己接 WM_NCHITTEST）：隐藏靠热键切换或工具条里的关闭键。⑥ **小窗里的 AI 复用主窗接口与存档、但不复制主窗那套壳**：SSH 快捷终端的 AI 条走同一份 `POST /api/ssh/ai`（流式 job + `/api/ssh/ai/result` 250ms 轮询）与 `include_screen`（把当前会话最近 4000 字节终端输出当上下文），回答里的 ```bash 代码块渲染成可复制/可一键发到终端的命令卡（与主窗 `SshAiPanel` 同语言、同一套「发送到终端」语义）；形态是终端下方一条默认收起、可单独折叠回答的横条——小窗面积小，别把主窗的悬浮窗/拖拽/历史列表整套搬过来。**两边共用同一份 AI 会话存档**（`/api/ssh/ai/session/save` 与 `/api/ssh/ai/sessions?host=`，按 `host_key` 归属）：小窗与小窗/主窗之间能接着聊，**默认都载入该主机最新一条会话**（列表 `ORDER BY updated_at DESC`，第一条即最新）——主窗面板打开/切主机时自动 `openSession(list[0].id)`（只在当前没接上会话时做，别顶掉正在聊的），小窗在 AI 条打开或换主机时同样拉最新一条；小窗的「新对话」按钮只是把本地会话 id 清空（旧记录留在主窗历史里可回看）。
- 路由是自研 hash（`routes.js`）。旧链接要在 `parseHashRoute` 里做重定向，别直接删。
- **新功能入口注册清单（缺一即漏，2026-10 IP 工具连漏两次的教训）**：① **启动器必须注册**——`launcher.py` 的 `ACTIONS` 加一条 `kind: "page"` 动作（`test_launcher` 的页面直达集合有契约，记得同步 expected）；② **命令面板必须注册**——`CommandPalette.jsx` 的手写清单加 `go-*` 条目（icon/sub/href）；两者都是**手写清单**，只改 routes.js 不会出现里，搜不到（顶栏全局搜索本来就不含页面直达，别指望它兜底）；③ **全局搜索数据按需接**——只有功能产生**可搜的内容数据**（如热榜项目、截图库那种落库数据）才接 `/api/search` 分组（后端分组 + 顶栏 TopBar 渲染 + 空查询回齐键 + CommandPalette 同接口自动受益）；纯页面入口不用接；④ **关于页必须更新**——`AboutPage.jsx` 的 `FEATURE_GROUPS` 功能全景补一行，且与 README「功能总览」两边口径一致（AboutPage 注释里也写了这条）。
- 构建产物落到 `vigil/static/`；改界面后跑 `cd frontend && npm run build`，纯后端使用不依赖 Node。
- `.js` 文件里不要写 JSX（用 `createElement`，见 `routes.js` / `settingsMeta.js`）；`.jsx` 才可以用 JSX。
- 样式：`styles/base.css` 设计令牌（CSS 变量）+ antd 主题 token（`util.js`）。
- **主题是多窗口的事**：主题单源在设置（`app.theme`，见下），`localStorage.vigil_theme` 只是快取。四条规矩：① **原生标题栏是 Windows 画的，CSS 令牌管不到**——任何窗口启动或切换主题时都要 `reportTheme(theme)`（→ `POST /api/app/theme` → 落库 `app.theme` + `desktop_win32.apply_theme_to_windows` 给**所有**窗口设 DWM），否则深色模式下顶部那条永远是白的；② 光设 immersive dark 系统给的是**近黑色**，比项目深色底 `--bg`（#0f1115）更黑，看着不是一套（真实反馈："窗口更黑"）——所以 `reportTheme` 会把 `--bg/--text/--border` 的实际色值一起报上去，后端走 Win11 的 `DWMWA_CAPTION_COLOR/TEXT_COLOR/BORDER_COLOR` 对齐，Win10 不支持这些属性时自动退化成系统深色；③ **小窗是隐藏复用/常驻的**，只在启动时读一次会让它停在旧主题（真实反馈：深色切回浅色后小窗不变）→ 用 `components/ThemeRoot.jsx`（内部 `watchTheme`：storage 事件 + focus + visibilitychange + 2.5s 轮询兜底，跨 WebView2 实例也生效）；④ **强制深色的小窗（OCR 面板）不要 `reportTheme`**，否则会把主窗标题栏也拉黑。antd 的算法（default/dark）必须跟着主题重渲染 `ConfigProvider`——光改 `html[data-theme]` 只会让 CSS 变量变、组件还是旧配色，这就是小窗要套 `ThemeRoot` 的原因。**另：WebView 存储默认是 InPrivate**（`wv.start` 的 `private_mode` 默认 True）→ localStorage/cookie 跨启动不留，所以持久状态别只放 localStorage（`desktop.py` 已改成 `private_mode=False` + 数据目录下的 `webview/`）。
- **页头只有一份实现：`components/PageHead.jsx` + base.css 的 `.page-head*`**（别在自己页面里再写一套标题行）：结构＝`[图标 32×32] 标题 20px/750 · 副标题` + 右侧动作；第二行（可选）左统计右工具。约定：**页头图标块与页头底色一律实色**（`--primary-weak` 底 + `--primary` 图标，**别用渐变**；页面里别的地方照旧——骨架 shimmer、封面遮罩、进度条这类渐变是另一回事，不在禁令内）；**搜索/筛选/页签放第二行 `tools`**，不塞标题行；动作顺序固定＝**更新时间(FreshAt) → 刷新(default) → 其它 → 主操作(primary，最右)**，破坏性操作 `danger`；统计数字用 `<b>`（`.page-head-stats b`，红色加 `.hot`）。**动作归属要分清**：页头 `acts` 只放**页面级动作**（新建 / 添加导入 / 刷新 / 清空 / 导出）；**依赖工作区输入或属于工作区布局的按钮留在工作区**——图片/视频的工具切换条在右侧参数坞（分组各占一整行 + 坞内滚动）、PDF 工具集的「开始处理」在左轨底部、内容对比的「开始对比」在 A/B 输入下方、二维码的「生成二维码」在参数行末尾。把这些搬进页头会把标题挤成好几行、工作区也少一截高度（2026-10 真踩过：工具条被搬上页头，页签挤成 2 行 + 分组标签被迫改成行内小字）。首页是仪表盘（日期徽章 + 问候语），工具类是画布工作台（顶部就是工具条、名字在坞里），这两类不套 PageHead。
- **动效只认令牌**（base.css 一处定义，别硬编码 `.14s`/`.16s`/裸 `ease`）：时长 `--dur-fast .15s`（反馈）`--dur .22s`（标准）`--dur-slow .3s`（位移/整块切换，对齐 antd `motionDurationSlow`）；缓动 `--ease`（标准）`--ease-out`（进场）`--ease-slide`（滑块位移，= antd easeInOut）；进场位移只有 `--enter-y 8px`。**通用关键帧 `fadeIn/fadeUp/pageIn/heroIn/popIn` 全站唯一真源在 base.css**（历史上曾寄生在 monitor.css，小窗拿不到）。进场只有两个来源：路由级 `.page-enter`（整页）与内容级 `.switch-enter`（替换占位/切页签、`display:none→可见` 会自动重放）；**同一个元素别叠两层淡入**。**选中态两套语言**：选择类（视图切换/筛选）＝主色实底白字（分段控件用 `components/SegTabs.jsx`，与 antd Segmented 同一动作语言；滑块 `.3s var(--ease-slide)`）；导航类（侧栏/设置左栏）＝主色淡底 + 左侧 3px 主色条。`prefers-reduced-motion` 由 base.css 全局兜底，不用每页各写。
- **改动 CSS 的 `transition`/`animation` 前先想清楚**：批量替换时长/缓动时按逗号切分声明会把 `cubic-bezier(.22,.61,.36,1)` 从函数内部切开，导致整条声明失效——`opacity:0` + 动画揭示的元素（如首页 `.home-v4 .enter`）会**永久隐形**（2026-10 真踩过，整页空白）。改完必须机器校验：所有 `animation:` 引用的名字都能找到 `@keyframes`，且声明括号平衡。
- 按钮语义配色（全站统一，别自创）：页面主操作 `type="primary"`；卡片头/行内轻操作（刷新/编辑/展开）`type="text"` + `size="small"`；**破坏性操作（删除/清空/停止/移除）一律 `danger`**——实体按钮 `default+danger`、行内小操作 `text+danger`、确认弹窗用 `okButtonProps={{ danger: true }}`。「刷新」两档是约定不是漂移：工具栏用 default，卡片头用 text。
- **设置页控件语言（唯一一套，别自创；2026-10 收敛过一次，历史上混用了两套行语言）**：① **表单行只有一种**——`pages/settings/fields.jsx` 的 `SettingRows` / `SettingRow`（左标签 96px + 右控件，hint 在控件下）；`Field`（标签在上）**只**留给「控件本身占整行/很高」的块级编辑器：多行 textarea 模板、chips 网格、头像/封面、热键表。简单控件（开关 / 输入 / 数字 / 下拉 / 密码 / 路径）一律 `SettingRow`。② **控件尺寸一律 antd 默认**，`size="small"` 只给行内按钮。③ **宽度不写内联 `style={{ width: N }}`**，用 `.w-num`(96 短数字) / `.w-time`(104 HH:MM) / `.w-sm`(140) / `.w-md`(220) / `.w-lg`(320) / `.w-full`；不写就吃 `.sr-control` 自适应（输入 ≥200、下拉 ≥180、数字 ≥100）。单位与说明用 `<span className="sf-unit">`，**别用 antd `Space` 包宽度控件**。④ **按钮只有 antd 一种**：行内轻操作 `<Button size="small">`（图标-only 必须带 `title`）、行内确认 `<Button size="small" type="primary">`、卡片底部主操作默认尺寸 `primary`、破坏性 `danger`、选择型（模板/预设/时段）用 `PresetChips`；自绘的 `.set-mini-btn` 已删除，别再引入。⑤ **保存入口只有页头那一个**（页头常驻，只有 `.settings-main` 自己滚动）——底部再浮一条同名 primary 只是重复。⑥ 文案：标签 2-6 字不带冒号句号，hint 一句话句末不加句号，placeholder 统一「请输入…」「留空则…」「例如 …」。
- 小说工作台是「三栏写作台」布局（`NovelWorkspace` 的 `.nwx`）：左 280px=作品章节（书籍卡＋章节列＋「作品总览」入口与全局健康卡；「作品章节」「作品总览」两块**各自折叠**——章节列用头部 antd Button 收起、作品总览用 antd `Collapse`，都收起时整栏隐藏、正文占满，此时 grid 只剩「正文 + 右栏」**两条轨道**，别用 0 宽轨道占位，否则正文会被排进 0 宽列、页面塌陷），中=写作区（章头＝标题＋「改动历史」＋「更多」菜单，纸面正文＋AI 局部修改结果卡 `.nwx-air`；**没有格式工具栏**（早已删）底栏＝切章（上一章 / **当前章名**〔点开 `.nwx-chsw` 章节目录弹层：共 N 章、带字数与「待写」、可搜索、当前章高亮〕/ 下一章；按钮**固定 264px 宽**、标题过长走省略号——宽度随标题变会把两侧箭头推来推去，弹层里的章节名也要剥掉自带的「第N章」前缀）＋字数与保存状态），右 384px=AI 助手（窗头一行＝标题＋会话选择胶囊＋新会话＋状态＋设置齿轮；会话表/当前会话/忙态由 `NovelSessionChat` 经 `onSessionsChange` 报上来、选择与新建经 `apiRef` 回传，`showSessionBar={false}` 关掉组件自带会话行；模型/思考在输入条 `.nws-cbar` 工具行，写手角色落 `ai.novel` 设置；这两个选择器是共用节点 `thinkingPicker`/`modelPicker`——**工作台主视图与空书的「生成向导」页（`GenesisProgress` + 对话）必须用同一份**，都读写 `ai.novel`，等于「设置 → 小说 AI」）。**首屏与换书用 `.nwx-skel` 骨架屏**（按三栏真实结构铺：左书籍卡＋章节行、中章头＋纸面段落、右对话气泡＋输入条，微光动画 `nwsk-shimmer`；尊重 `hideCh/hideOv` 折叠状态，别退回白板「加载中…」）。AI 局部改写结果卡渲染在纸面内（原文 vs 修改后 + 接受/拒绝/重新生成，接受与拒绝都回传偏好反馈）。**章头现状（别照抄旧文档）**：只有「标题 + 改动历史 + `⋮` 更多（还原上一版正文 / 导出 TXT 两项）」加右栏窗头的会话选择/新会话/状态/设置齿轮；写整章、审查、存档这些**没有章头按钮**，全在右栏对话框的 `/` 快捷命令里；另有**选中文字/空行召唤的 AI 条** `NovelAiBar`（继续写作/起草细纲/生成本章存档/一致性审查/提炼设定 + 润色/精炼/扩写/翻译），它是选区工具、不是流程入口。保存是自动的（防抖 + 3 秒保底），状态显示在纸面上（`ChapterEditor` 的 `.nw-status`：保存中/有改动未保存/已保存 x 分钟前）。
- **切页回来能重新挂上进行中的 AI 任务**：job 带 `meta` 归属（`kind=novel_ai|session` + novel_uid/chapter_id/action），`GET /api/novels/ai/active?uid=` 吐进行中快照（`jobs`=单次动作/会话回合、`flow`=批量/续写/审读/细纲镜像 job）；`NovelWorkspace` / `NovelSessionChat` 挂载时接上 `/api/ai/chat/result` 继续轮询恢复气泡。**新增 AI 任务必须传 meta**，否则切页回来找不着。
- **书名可改（不是整书的定调）**：书名随总纲/剧情演进可以随时改，唯一硬要求是**改名必须落库**——`set_novel {title}`（`novels_session._do_action`）任何时刻都接受改名（空标题拒绝），回执带上原名；提示词（`_book_meta` / `_session_context` / 会话工具说明）说的是「当前书名，可以改，改完落库」，**不再出现「不得改名/作者已定」**——那会让模型不敢改。`novels_flow.auto_title` 只负责「补空」（书名还是空时才自动拟一个），要换名走 `set_novel`，别让生成流程偷改作者看着满意的名字。UI 侧书架/工作台书名输入/封面/导出都以库里 title 为准，改完自然同步。
- **书架 `NovelShelf`**：Hero（作品数/总字数/连载中）＋搜索＋排序（最近更新/字数/章节/书名）＋题材 chip 过滤；卡片＝题材色书脊封面（首两字）＋书名（未命名显示「待 AI 拟名」）＋状态/风格/篇幅标签＋目标字数进度条（`lengthPresets.target`）＋悬停操作（重命名/删除）。新建弹窗里书名可留空、题材多选、风格与篇幅预设、参考风格可选（可从弹窗直接进风格库）。**封面**：`novels.cover` 存文件名（`<数据目录>/novels/covers/cover-<token>.<ext>`），上传走 `POST /api/novels/<uid>/cover`（JSON base64，`_decode_cover_image` 认 PNG/JPEG/WebP/GIF，有 Pillow 就压到 720×960 转 JPEG、GIF 原样留动图），取图走 app.py 流分支 `GET /api/novels/<uid>/cover` → `web_streams._novel_cover`（文件名带 token，前端 URL 带 `?v=` 故可长缓存）。换封面写新文件再删旧文件；`novel_cover_file()` 只认文件名挡目录穿越。书架上悬停卡片封面即出现「换封面/移除」。
- **参考风格库（`novel_styles` 表 + `StyleLibrary.jsx`）**：作者上传/粘贴范文（最多 8 篇、单篇存 2 万字）→ `POST /api/novel-styles/digest`（`novels.digest_style` + 动作 `style_digest`）总结出「风格说明书」，也可手写；**总结提示词是刻意自由的，别改回模板**：system 只给身份「你是文体分析师。」，指令只说「自由提炼一份说明书——写哪些方面、怎么组织、篇幅多长都由你决定」（**不规定章节、不规定字数、不列禁忌清单**；用户明确要求自由度高，旧版那套 6 段模板 + 400-800 字已删）。唯一保留「直接输出说明书正文」这条**输出格式**（防"好的，以下是…"混进风格卡，而风格卡每次生成都拼进 system）。总结时可临时指定 `connection_id` / `thinking`（只覆盖这两个字段，其余仍走「设置 → 小说 AI」，界面记住上次选择）；**范文必须过"净字数"闸**：`novels.clean_sample_text` 剔零宽字符（`\u200b` 等，网页复制常带、`strip()` 删不掉）+ `MIN_SAMPLE_CHARS=30`；不合格的范文不进 prompt（`digest_style` 回填 `meta["skipped"]`，API 回 `skipped` 名单、UI 提醒），全不合格则报错点名是哪几篇——**绝不能让空范文以「有标题没正文」的形式发给模型**（模型只会回你「没内容可分析」）。入库同样剔零宽（`storage_novels._clean_samples`）。存下来的风格被书用 `novels.style_ref` 引用。**生成时实时解析**（`novels.style_ref_text` → `build_messages` 拼进 system，总纲/细纲/正文/评审/润色全动作生效；改说明书立刻影响已引用的书，删风格会解绑引用）。会话上下文（`novels_session._session_context`）也会带上风格卡与风格库 uid 列表，智能体可用 `set_novel {style_ref}` 切风格。入口：书架新建弹窗、工作台书籍卡的「参考风格」气泡。
- **设定字段必须齐全（页签空着的真凶）**：人物要 `extras.gender/age`、剧情线要 `extras.goal/progress/beats`、时间线要 `extras.span/anchors`，`bible_from_synopsis` 的 JSON schema 已强制要求；`novels.bible_missing_fields()` 做体检（生成向导「设定」步骤状态与面板提示都用它），`bible_fill` 动作 + `POST /api/novels/<uid>/bible-fill`（后台任务，进度走 `/gen-status`，前端 `fillJob`）只补**缺的**字段、已有值一律不覆盖（`apply_bible_fill`）；`gen_bible` 落库后若仍有缺口会自动补一轮。**生成向导「设定」弹窗必须渲染全部五类**（character/world/plotline/foreshadow/timeline，`GenesisProgress.BibleCards` 的 `groups`）——只画三类会让剧情线/时间线「明明有数据却看不见」。
- **小说工作台只有一套「看 + 改」界面：作品总览面板** `NovelBookPanel`（Modal，页签＝健康/总纲/人设/剧情/时间线/章纲/细纲/存档）。左栏入口、AI 变更条、AI 通知卡、右栏对话里的「去查看」**全部**用 `openBook(tab)` 落到这里（`DRAWER_TAB_TO_BOOK` 收口页签名）；每块的画法与写路径在 `NovelBookViews.jsx`（`BibleCard`/`BibleEditForm`/`CardForm`/`SynopsisView`/`VolumePlanView`/`LazyInput`），编辑一律 LazyInput 失焦保存或用嵌套小弹窗。**旧的右侧设定抽屉 `NovelSidePanel` 与其 `.nv-side`/`.nv-tabs`/`.nv-tabbody` 样式已删除，不要再引入第二套查看/编辑界面。**
- **停止不是丢弃（断点续写）**：`POST /api/ai/chat/stop {job_id}` 只置 `stop` 标志，生成线程在动作/轮次边界收尾（不硬砍 socket）；小说的会话轮次与章节生成都接这个接口。会话停止后**部分回复照样落库**（`novels_session.run_session_turn` 末尾 `add_session_msg`），并且 `run_tool_loop` 返回的 `stopped` 会追加一句「已按你的要求停下（上面这段已保留）；接着说「继续」我就从这儿往下做」；**被停止时模型输出可能是半截 JSON**，必须用 `_partial_reply()` 抠出正文再存（`parse_json_block` 失败时别把原始 JSON 写进历史）。前端：生成中输入条圆形键变停止键（`.nws-send.stop`），停下的气泡下挂「已停止 · 继续写 →」（等价于说「继续」）。
- **截断检测 + 自动续写**：`finish_reason=length` 表示正文被输出上限截断，**半章绝不静默当完整稿落库**。`reports.llm_call` / `llm_call_stream` / `llm_tool_turn` 都支持可选出参 `meta`（回填 `finish_reason`/`truncated`/`usage`，不改返回值形状）；`novels_flow.invoke` 把它并进返回的 meta。`run_chapter_flow` 与 `run_generation_action` 收到 `truncated` 时会：先落已有部分 → 自动要一次「只接着写」的续稿（`_continue_truncated`，护栏：续稿太短/开头与已有结尾重叠＝疑似重写则不拼）→ 末尾不是句末标点也算没补齐 → 记一条 `{type:"truncated"}` issue 让人看见。**测试替身要收 `**kw`**（新增可选参数时）——`tests/` 里的 `fake_*`/`spy_*` 已统一加。
- **停止要能进到工具内部**：`ToolContext.should_stop` 由 `run_tool_loop` 注入（`ctx.should_stop = should_stop`），heavy 工具用它——`_t_generate_chapter` 传 `_stopper_reporter(novels_flow, ctx.should_stop)` 给 `run_chapter_flow`（否则基类 reporter 的 `stopped()` 恒 False，点了停止仍跑完整章闭环），`_run_and_audit` 把 `should_stop` 透传给 `run_generation_action`。新增长任务工具必须接这条线。
- **章节定位不许回落**：`novels_flow._resolve_chapter` 显式给了 id 却查不到时返回 None（**绝不**回落到「第一个空章/末章」——那是静默改错章＝丢稿）；id 为空才用「第 N 章 → 空章 → 末章」兜底。调用方要给出「章节 X 不存在」的明确错误，写正文前先确认章号。
- **一本书同一时刻只跑一个任务**：占用登记在 `novels_run.claim/release/busy`（进程级带锁，`CLAIM_RUN` 是续写），批量/整书/细纲/补齐/审读/续写**全部认它**——以前批量查 `_novel_batch_jobs`、续写查 `is_running()`，两张表互相看不见（会话里开续写再点批量会两个线程写同一批章）。入口一律 `_claim_novel_job(uid, job, who)`（原子「查在忙 + 占位」），job 的 `finally` 必须 `_release_novel_job(uid)`；`POST /api/novels/ai` 单动作在忙时回 409。**登记 job 之前要把所有可能抛错的准备做完**（`_novel_llm()` 未配 Key 会抛），否则槽里留下僵尸 job 会永久锁死这本书的 AI 入口。
- **作者偏好与世界观硬规则必须进提示词**：`build_messages` 拼【作者偏好与长期要求】块（`novels.agent_prefs` 末 8 条 + `agent_note` 前 800 字，与铁律冲突时以铁律为准）；存档的 `world_updates` 条目支持可选 `rules` 字段，`apply_archive` 会并进 `extras.rules`（铁律块 `_rules_text` **只读这个字段**，只写 content 的规则后文等于没立），`revert_archive` 会随 content 一起还原 `prev_rules`。
- **正文可还原（body_prev）**：`novel_chapters.body_prev` 存「生成前的正文」（老库由 `storage_core._migrate` 补列）。生成中每 2.5s 写库前、以及终稿覆盖前都调 `stash_prev_once()` 留一份（一次生成只留一份）；崩退/误覆盖后走 `POST /api/novels/chapters/<id>/restore-prev`（body ↔ body_prev **互换**，再点一次换回来），入口在章头「更多 → 还原上一版正文」（无上一版自动置灰）。轻量章节行（`with_body=False`）只带 `has_prev` 布尔标记，不把上一版正文一起拖出来。
- **终稿不许盖掉别人的改动**：`run_chapter_flow` 收尾写入前比对「库里正文」与「本次生成最后一次写入的值」(`live["mine"]`)，不一致＝生成期间有第三方改动 → 不覆盖、返回库里版本并记 `{type:"concurrent_edit"}` issue。live 写入本来就有这道闸，定稿不能没有。
- **前端轮询失败不许静默**：批量 `batch-status` 轮询连续 3 次失败就收尾（`running:false, done:true, error:'任务已不存在（后端可能重启过）'`）+ 报错提示；静默吞掉会让后端重启后面板永久「进行中」、所有入口永久禁用。`startPlanPoll` / `startFillPoll` / 单动作轮询都同款写法。
- **僵尸 job 判定看线程存活**：`_ai_jobs()` 淘汰前先看 `job["thread"].is_alive()`（活着绝不踢），再按 `created` / `touch`（`/api/ai/chat/result` 每次轮询刷新）/ `activity.at` 里最新的时间判龄——只按 `created` 判会误杀跑了几小时的长任务。`api_novels._job_start`、`_session_job`、`api_ai.ai_chat` 都要把线程句柄存进 job。`batch-status` 返回白名单含 `stop_reason`（续写引擎写的「额度用满，说继续接着跑」引导靠它显示）。
- **作者偏好页签（看 + 改）**：偏好不只在后台攒——作品总览有「偏好」页签（`PrefsView`）：列表（来源标签＋可就地编辑的 LazyInput＋删除）、手动新增（`_pref_key` 归一化去重：同一句话换标点不会变两条）、工作备忘 `agent_note` 直接可改。接口：`GET/POST /api/novels/<uid>/prefs`、`PUT/DELETE /api/novels/<uid>/prefs/<idx>`、`PUT /api/novels/<uid>/note`——四个写接口都要回传 `novel`，前端 `onNovelReload(d.novel)` 必须收到 novel 对象（空参调用会把 `setNovel` 清成 undefined）。原有 `/api/novels/feedback`（采纳/撤销沉淀）保持不动。
- **向导页必须有出口**：`GenesisProgress` 底部固定一条 `.gp-cta`「进入写作台」（4/4 完成时是 `primary`，`onGoWorkspace` 由 `NovelWorkspace.goWorkspace` 统一提供：关向导 + `setSkipWizard(true)` + reload）；`NovelSessionChat` 的 `panel` 模式窗头也要有这个按钮。骨架搭完却没入口，用户会以为流程没结束（真实反馈：4/4 完成却找不到去哪写正文）。
- **工具轨迹不许撑爆气泡**：`AiTurns` 默认只渲染**最近 6 条**工具行（`cap`，多余走「展开前面 N 条工具调用」；流式时正在跑的那步永远在视野内），参数摘要 `argsBrief` 只留 48 字（悬停显示完整参数）。CSS 上要三件套：ChatUI 的 `.Bubble` 上限是 32rem，必须收成 `max-width: 100%`（右栏只有 384px，否则气泡比容器宽）；`.Message/.Message-main/.Message-content/.ai-tool` 都要 `min-width: 0`（flex 子项默认不肯收缩，nowrap 参数的省略号不会出现）；`.nws-main .Bubble { overflow: hidden }` 兜住溢出。少任何一条，长参数都会溢到栏外。
- **看正文有「返回顶部」**：写作区用全站统一组件 `ui.jsx` 的 `<BackToTop containerRef={editorScrollRef} threshold={160} />`（渲染在 `.nwx-main` 里、**不传 fixed**：滚动的是里面的 `.nwx-paper`，`.nwx-main` 已 `position: relative`，absolute 定位才不会随正文滚走；`fixed` 会 Portal 到 body 反而没法用页面级样式收位置）。位置由 `.nwx-main .back-to-top { right: 18px; bottom: 54px }` 压在底栏之上、右栏 AI 助手左侧。别自己写第二个回到顶部组件。
- **AI 头像 = 作品封面**：右栏对话（含生成向导页）里 AI 的气泡头像用**当前作品的封面**（`NovelSessionChat` 的 `aiAvatar` 属性，工作台传 `coverUrl(novel)`），一本书一个"搭子"的样子；没设封面回落字母头像（灰色「搭」，**不要 AI 专属紫**）。封面是 3:4 竖图，CSS 必须 `.nws-main .Avatar img { object-fit: cover }` 才不会被拉扁。换封面后 `novel.cover` 变 → URL 变 → 头像自动跟着换。
- **加载占位不许闪（`ui.jsx` 的 `useSkeleton(loading, {delay, minShow})`）**：本地 SQLite 几十毫秒就返回，占位会出现一帧就消失——比白屏更像故障（真实反馈：「加载太快、页面在闪」）。规矩：**整页骨架**（工作台 `.nwx-skel`）用 `minShow: 460`（立刻铺结构，但至少停 460ms，不再眨眼；换书时 `novel.uid !== uid` 也算加载，免得先闪一下旧书正文）；**列表转圈**（书架 `.ns-loading`）用 `delay: 200`（快就干脆不显示）+ `minShow: 260`；**路由级 Suspense fallback** 用 `PageLoadingDeferred`（先空窗 220ms，块加载快就不显示）——否则会「路由转圈 → 页面骨架 → 内容」连着占位。占位还要有淡入（`nwsk-fade`），硬切本身就像闪。新加加载态别直接写 `loading ? <Spin /> : …`。
- **AI 写正文时视野跟着往下走（跟写）**：正文有两条落地路径——① 服务端每 ~2.5s 写库，页面 `quiet` 拉回来后经 `initialBody` 灌进编辑器（`ChapterEditor` 那个 `val` 驱动的 effect）；② 前端 `runAi` 的流式（`gen_chapter` / `continue`）走编辑器 API 的 `stream()`，**直接插 Tiptap 文档、不经过 `val`**。两条都要跟，所以：`stream()` 里插成功就地 `toBottomRef`，`val` 变长的 effect 里再跟一次。规矩：**只在「正文变长」时跟随**（智能体只改设定/伏笔那几拍不许拽视野）；`stickRef` 记用户是否贴底（离底 >90px 即暂停，滚回底部自动恢复，挂载时先按真实位置同步一次）；暂停时由 `.nwx-main .nwx-follow` 药丸提供「回到最新」（`edApiRef.current.follow()`）。`aiFollowing = chatWriting || aiRunning`。别改成「定期无脑拉到底」。
- **AI 更新提醒必须实时（`quiet` 不许压掉变更检测）**：跟写那一拍（每 ~2.5s 的 `load(..., {quiet:true})`）以前直接 `return`，于是「改了什么」只能攒到收尾或切章才一次抖出来（真实反馈）。现在 `quiet` **只压冲突弹窗**，快照 diff / 原位闪烁 / 通知照跑。**提醒只有一处**：右上通知卡（`components/AiUpdateNotice.jsx`）——原来纸面上还有一条「AI 变更条」（`AiChangeBar.jsx` + `.ai-changebar*` 样式），与它信息完全重复且压住正在写的正文，已删除，**别再往回加**。通知用**固定 key `ai-chg` 就地更新**（忙时 `duration:0` 常驻 + 顶部流动进度线 + 脉冲点，收尾换成「AI 更新完成」+ `duration:6` 自动淡出），避免每拍弹一张刷爆右上角。卡片结构：类型标签（`.ai-upd-kind` 按 kind 上色）+ 文本 + 增减上色（`.ai-upd-delta.up/.down`）+ 「去查看 / 知道了」两个明确动作（只靠"点整张卡"没有可发现性）。改这块时别再把 diff 塞回 `if (quiet) return;` 后面。
- **放行口径：只拦「真硬伤」（宽松闸门，别改严）**：`novels._BLOCKING_ISSUE_TYPES = (timeline, rule, unknown_character, card_mismatch)` + `blocking_issues()`——**只有这四类**（时间断裂/违反硬规则/名册外人物/细纲「大·重大」转折缺失）才要求修掉再放行；语病（text）、套话（ai_cliche）、伏笔小缺口（missed_*）都**直接放行**，修正轮也只列「拦放行项 + 套话」。用户口径：「只要保证剧情连贯、没有大影响就直接放行，不需要很严格」。前端 `NovelWorkspace.BLOCKING_TYPES` 必须与后端同口径（`tests/test_novels.py::test_blocking_types_contract_with_frontend` 文本契约锁住）。服务端 `run_chapter_flow` 只剩小问题时置 `out["passed_lenient"]=True` 并记日志。
- **正文不许有 AI 味（产品级要求，两条链都要兜）**：`SYSTEM_RULES` 铁律 7（套话黑名单）＋**铁律 8（反 AI 味写法）**——禁止总结腔/金句收尾、排比与三连形容词、破折号省略号替代表达，情绪必须落到身体反应与动作，对话要口语（可打断/答非所问），保留毛边细节。评审提示词要求 `ai_cliche` **必须报**（其余可放过），`scan_ai_cliches()` 做零 LLM 确定性扫描；**`PUT /api/novels/chapters/<id>` 会把扫描结果并入 issues**（前端写整章闭环与服务端结论都过这里，命中即扣分，同条目去重）。过检后 `polish_chapter`（去 AI 味）再收一遍，服务端 `auto_polish` 默认开。
- **细纲匹配度（唯一实现 `novels.card_match_score`，前端只读 `card.match_score`）**：**不是模型打分**，是「本章必做清单完成率」——`checks` = 本章 plant + pay 条数（同名去重；beat 里写了别的章号的剔掉，`本章回收：` 开头豁免）+ `conflict` 有值 +1 + `turn ∈ {大,重大}` +1；**硬缺口**（`missed_plant` / `missed_pay` / `card_mismatch`）按 `(checks − 漏项) / checks` 均摊；**软问题**（`text` 语病 / `ai_cliche` 套话）**每条 −5、最多 −20**（成片语病不该还是满分）；`checks=0` 时按漏项递减 `100 − 20×漏`（漏 1 项 = 80）。非这三类的 issue（timeline/rule/unknown_character/foreshadow）**不扣分**，只进「审查」清单。评审提示词要求每条 miss 带正文原句，找不到原句不算。
- **正文改过：分数不删除，只标 `card.match_score_stale = True`**（UI 显示「匹配度 84% · 待重评」灰显虚线，title 说明「是改动前那一版」）。**别再 pop 掉它**——用户看到分数凭空消失会以为从没算过（真实反馈）。**只有内容真的不同才算改动**：`storage_novels.update_chapter` 比对旧正文，同一份文本回写（自动保存/无改动的润色）不标 stale；写 card 时新卡没带 `match_score` 会把旧分**搬过来 + 标 stale**（AI 重拟细纲也不会让分消失）。
- **正文改动后自动重评（防抖 15s，B 方案）**：`api_novels._schedule_auto_review()` 在 `PUT /api/novels/chapters/<id>` 写入**真变了**的正文后，排一次同章防抖定时（连续编辑只跑最后一次，`_AUTO_REVIEW_TIMERS`），到点由 `_auto_review_now()` 静默跑 `novels_flow._review_and_persist(label="自动重评")` → 分数自动回到最新、清掉 stale；**书在跑任务时跳过**（那边的收尾终审会刷新）、**没配 Key 直接不排队**、失败只写日志。前端在 `match_score_stale` 期间每 8s 静默 `load`（最多 6 次）把新分带回来——保证最终显示的是最新分。健康统计的平均分**只算新鲜分**，陈旧分单列 `stats.match_stale` + 一条「正文改过…」风险。
- **模型自评分只做交叉校验**：`review` / `verify_chapter` 提示词都要求输出 `score`（0-100 自评），落库到 `card.match_score_ai`；**分数一律以清单核算为准**，两者差 ≥20 写日志、差 ≥10 在徽标 title 里提示。前端写整章链条把 verify 的 `score` 随 `PUT /api/novels/chapters/<id>` 的 `match_score_ai` 回传（不传就清掉旧自评，避免挂着一版无关的自评分）。
- **伏笔口径（定义一处写、各提示词引用 `novels.FORESHADOW_RULE`）**：只有「先埋一个疑问/线索 → 后文必须给出交代 → 交代后影响剧情/人物」三条自检全过才算伏笔；**环境陈设、氛围与情绪描写、一次性道具、路人的一句话、只在本章了结的小悬念都不登记**——它们就当普通正文写，不刻意埋也不刻意收（用户口径）。**强度 < `FB_MUST_PAY_STRENGTH`(5) 一律落候选池**：两条创建路径都收口了（`ingest_bible_json` 里 `strength < 5 → status=candidate`、`register_foreshadow` 同样），规划器不再要求「6-10 条含点缀档」而是 **3-6 条真伏笔**。候选池（`status=candidate`）**不排期、不强制回收、不报悬空、不进「未收伏笔」口径**（`open_foreshadows()` 默认排除，只有展示/规划才 `include_candidates=True`）——「无关紧要的当普通正文」就是靠这条实现的。细纲排期只排账本里**已有**的真伏笔，**不许现造新伏笔**。
- **重复哨兵（零 LLM，`novels.scan_repetition` + `imagery_avoid_text`）**：AI 稿最露馅的不是词藻是**重复**——① 高频虚词密度（仿佛/似乎/不禁/…每 800 字 >3 次）② 章内同句重复（≥12 字句出现 ≥2 次）→ `type=text` 并入问题清单（`novels_agent.quality_checks` 与 `PUT /api/novels/chapters/<id>` **两条路都并**，与套话扫描同口径）；**近 3 章高频意象**（3-5 字词组 ≥4 次、剔纯虚词组合）进 `build_messages` 的「本章避让」块——连续生成别把同一个比喻用三遍。这类小问题评审不报（放行口径），只能靠确定性扫描。
- **人物说话方式（`character extras.speech`）+ 铁律 9**：名册行 `_char_display` 必须带「（说话方式：…）」——**不显示就等于对话千人一面**；铁律 9 还要求全章视角锁定（【叙事视角】块＝`novels.pov` 字段，未设默认「第三人称限制（跟随主角）」，作品总览「总纲」页签可改，`add/update_novel`+API 透传）与「设定只准通过冲突/动作/对话泄露，禁止说明书段落」。写整章清单加两条：**章末留口子**（不必是悬念、不必登记成伏笔）＋**人物要前进一寸**（状态/认知/关系至少一处变化）。
- **讨论模式（只聊不落盘）**：会话输入条「讨论」开关 → `POST /api/novels/sessions/<id>/messages {discuss_only}` → `run_session_turn` 加系统说明 + `ToolContext.read_only=True`；`dispatch` **硬拦** `_READ_ONLY_TOOLS`（查证类白名单）之外的写入类工具，模型给的 `actions` 也只建议、不执行（回执写明「未执行」）。**别靠提示词自律**——要的就是聊着聊着稿子不会被改。
- **创作说明与多方案**：`review`/`verify_chapter` 输出可选 `note`（一句话创作取舍）→ 并进 `_review_and_persist` 的 summary（只进消息/通知，**绝不进正文**）；选区改写「重新生成」把上一版收进 `selVariants`（最多 4 版）——结果卡可「‹ 上一版」切回比对，重生成不丢稿。会话侧：空会话显示 `suggestions`（health 风险前 3）；用户说「以后都…」给「存为偏好」chip。
- **渲染期 TDZ＝整页白屏（构建期门禁已拦）**：组件体**顶层**（缩进 2）引用后面才声明的 `const/let` → render 时立即求值 → `Cannot access 'x' before initialization`，整棵树卸载、用户只看到「页面出错了」。**Vite 构建不报**，所以 `frontend/scripts/check-jsx.mjs` 里加了第 3 条检查（只在同一函数块内比较缩进 2 的引用，跳过注释/字符串/对象键/形参——165 个文件零误报）。2026-10 真踩过：`const matchStale = !!chapter?.card?.match_score_stale;` 写在 `const chapter = …` 之前，整个小说页报错。**加规则：组件里派生值一律写在它依赖的 `const` 之后**；拿不准就用 `chapters.find(...)` 这类已声明数据源，别引用下面的变量。同一门禁还有第 4 条检查：**某行只有 `/>` 且上一行也以 `/>` 收尾＝多出来的自闭合收尾**——JSX 会把它当**纯文本**渲染（页面上凭空多出一行 `/>`），Vite 同样不报（2026-10 真踩过：给 `PageHead` 补 `acts` 时手滑多留一个）。无头改 JSX 后除了构建，也留意这门禁。
- **输入条工具行不许把发送/停止键挤出去**：右栏只有 384px，`.nws-cbar`（`/ 指令` + 讨论 + 思考 + 模型 + 圆形键）本来接近满宽——2026-10 连续踩两次：加「讨论」chip 后圆形键被挤出卡片（生成中**看不见暂停按钮**）；把标签写成「讨论/讨论中」切换又因为**变宽 12px** 顶溢出、键掉到第二行（都来自真实反馈）。规矩：圆形键放在 `.nws-cfoot`（左＝工具行 `flex:1 1 auto`，右＝键 `flex:none`）——**键永远钉在右下**；`.nws-cbar` 必须 `flex-wrap: nowrap`（换行会让「模型」掉到第二行，用户要一排）＋ 中间的下拉 `flex: 0 1 auto; min-width: 56px` ＋ `.ant-select-selection-item` 内部省略（**别写 `flex: none`，那会让它顶到换行**）；开关类 chip 的标签宽度必须恒定（激活只变色，用 `.nws-chip.on`），别在点击时改文字长度。加新 chip 前先算一遍宽度预算（选择器按 84/100 给）。圆形键的「运行中」判定是 `job || externalBusy`：**工作台自己跑闭环**（`aiRunning`，不经过会话 job）时也必须是停止键，`onStopExternal` 由工作台传（`stopAiRef.current = true`）。
- **设置表单的布局红线**：两列网格一律写 `minmax(0, 1fr)`（`1fr` 的隐式 `min-width` 是 min-content，长控件会把轨道顶宽 → 两列不等宽并溢出容器）；**别用 antd `Space` 包 `width: 100%` 的控件**（Space 子项是 `flex: none`，宽度会塌成 0，AI 设置的「模型名」输入框就这么消失过）——用 `.llm-inline`（控件 `flex: 1 1 auto; min-width: 150px`，按钮 `flex: none`）。
- **智能体上限可在设置里调（0 = 内置）**：`ai.novel` 的 `tool_calls`（一回合工具调用次数，覆盖各角色预算）/ `tool_turns`（模型↔工具往复轮次）/ `max_actions`（一回合生成类动作）/ `max_cheap_actions`（一回合手术刀动作）。**0 一律表示「用内置值」**（规划 6/写手 8/评审 12/会话 12 次工具、写章 6 轮/会话 10 轮、动作 6/20），这样默认行为与没有这些设置时完全一致。取值入口：`novels_agent.limit_of(scene, key, default)` 与 `scene_limits(scene, turns=…)`（写章走 `novels_flow.invoke`、聊天走 `novels_session.run_session_turn`、单动作走 `api_novels.novel_ai` 的 `agent["limits"]`）。超出动作上限时**必须回一句「还有 N 个没执行」**（曾经静默丢弃，用户以为全做完了）。**提示词里的数字必须由设置算出来**（`novels_session` 的 `__ACTION_LIMITS__` 占位符在 `run_session_turn` 里替换）——写死「一轮最多 6 个生成类动作」的后果是：用户调到 24 也没用，模型照着那句话自我限制、还反过来告诉用户上限是 6（真实反馈）。**框架阶段闸也在里面**：`stage_per_turn`（0 = 内置 1）决定一回合最多推进几个骨架阶段（总纲/设定/伏笔/卷纲细纲），判定统一走 `novels_agent.stage_allowed(ctx, stage)`（工具层 dispatch 与会话动作层共用，别再各写一份）；同一阶段重复调用永远放行，用户说「一口气做完」(`ctx.stages_open`) 仍然直接全放行。
- **设置保存是前端手写 payload（新增字段必踩的坑）**：`SettingsPage.doSave` 里 `payload.ai.<scene>` / `report` / `app` 等段都是**手写字段清单**——不在清单里的字段前端根本不发，后端全绿也照样「保存后还是旧值/0」（`ai.novel.tool_calls` 就这么丢过一次）。所以：**每个场景段都要先 `...(s.ai?.<scene> ?? {})` 再显式收敛需要默认值的字段**，新增字段同时补进清单；`tests/test_settings_payload.py` 用文本契约锁住（既没 spread 又漏字段就失败）。
- **收尾降级不许静默（评审/存档解析失败）**：`run_chapter_flow` 里评审 JSON 解析失败 → **按零 LLM 的确定性检查（套话黑名单 + 细纲缺项 `card_gaps`）兜底算一个分落库**（不再"整章写完却没有匹配度"，但也不凭空给满分）＋记一条 `review_unparsed`；存档 JSON 缺 `summary` → 退化成「只写摘要」**不写归档日志**。这两处以前完全静默，用户看到的就是「批量生成之后没有归档、没有匹配度」（真实反馈）——现在各记一条 `review_unparsed` / `archive_unparsed` 问题，**收尾统一落章节 issues**（写 body 会清 issues，只能收尾写）+ 进面板，返回体也带这两个键。另注意两条链不是同一个实现：**前端「写整章」是前端自己串的闭环**（`gen_chapter→verify_chapter→polish→archive`，评审结论再 `PUT /api/novels/chapters/<id>` 落库，空清单也算一次 → 所以它总有匹配度），服务端这条（批量/续写/智能体 `generate_chapter`）才是 `run_chapter_flow`。
- **UI 入口收敛到「对话框快捷命令」（批量那条线已下线）**：章头「更多」菜单**只留两项**——还原上一版正文 / 导出 TXT；**批量生成、批量重写、自动续写、全书审读、结构复盘这五个入口已删除**（`NovelBatchModal.jsx`、`NovelBatchRun.jsx`、`.nbr-*` CSS、`BATCH_STEPS`、`watchBatch`/`startBatch`/`stopBatch`/`startAutoRun`/`startBookReview`、编辑器 `readOnly` 锁定都一起清掉了）。这些能力**只从右栏对话框的快捷命令走**（`bookCommands`/`chapterCommands`：写整章/续写/润色/扩写/重写/审查/存档/起草细纲 + 生成总纲/分卷大纲/人物设定/规划伏笔/结构复盘/全书审读/自动续写）。**后端接口与引擎没删**（choice：只删前端入口），随时能恢复入口；`attachFlowsRef` 仍保留 `plan`（分卷细纲）与 `fill`（设定补齐）两种后台流程的重挂。别再往「更多」菜单塞流程按钮——用户明确要求这些只走对话。
- **批量与续写共用同一套逐章闭环＋走停策略**：两者都走 `novels_flow.run_chapter_flow`、都认 `novels_run.claim`（互斥），**同一份设置**（思考/输出上限/工具次数都会同时影响它们——排查"跑得慢"别只盯一端）。差异只在编排：批量＝区间 `from→to`（写完即止、无断点、`rewrite` 先回滚存档与工具写）、续写＝目标驱动（`cursor` 落库断点可续、`限额 max_chapters`、跑完卷自动复盘）。**卷末复盘与伏笔缺口补位两端都要有**：批量写在 `novel_batch_start._work`（`_batch_volume_review` / `_batch_runway_fill`），判定共用 `novels.has_must_pay` + `novels.ensure_outline_runway`（**别各写一份判断**）；`_batch_runway_fill` **只认本批开始后新建的空章**（`initial_ids`/`queued_ids` 卡死，否则会把用户范围之外的老章也写了），最多补两轮；两条策略都要留持久记录 `job.runway_fills` / `job.volume_reviews`——消息轨迹只留最近 8 条，早期那条会被后续步骤挤掉。
- **伏笔卡 status=planned 也要能回收**：`apply_archive` 的 `foreshadow_paid` 白名单原来只有 open/planted/reinforced/candidate，而伏笔规划器（`replace_foreshadows` 等）建的卡正是 `planned` → 那些伏笔**永远收不掉**、必收缺口一直挂着。新增状态时记得同步这个白名单与 `open_foreshadows` 的口径。
- **AI 输出正文必须走共用渲染**：`components/AiText.jsx` 的 `AiText`/`AiFoldText`（Markdown 用 `markdown.jsx`，含流式光标与超长折叠、样式 `.ai-text`）。小说对话气泡、生成过程浮窗 `AiChatBubble`、SSH AI 助手都用它——**别再直接 `<div>{text}</div>` 输出模型文本**，否则 `**加粗**` 会原样显示（报告页渲染 Markdown、对话里不渲染的历史不一致就是这么来的）。工具轨迹条 `AiTimeline.jsx`：新工具必须补进 `TOOL_META`（否则显示英文原名），参数摘要走 `argsBrief()`（空 `{}` 不显示、JSON 转 `key=value`），运行中显示转圈 `live` 态。
- **AI 助手只有一个入口：对话框。** 现成能力做成「斜杠指令表」——在输入框里打 `/` 弹出，↑↓ 选、Enter 执行（`NovelSessionChat` + `CommandBar` 的 `onKeyDown` 透传）。指令表由 `NovelWorkspace` 的 `commands` 传入，**每一条都必须对应 `novels_agent` 里真实的工具**，没有工具支撑的功能不许加（不做假入口、不铺一片按钮）。命令条的液体填充与面板同色会看不见，故 `.nws-inputbar .cmd-root` 照 SSH 助手同一招垫一块 `--surface-3` 凹槽。消息区用 `@chatui/core` 的 `<Chat>`（消息列表/气泡/打字指示/回到底部，ChatUI 令牌在 novel.css 映射到本项目变量，别用它的默认橙色与 CDN 字体）；**输入条是自定义的 DeepSeek Harness 风格卡**（`.nws-composer`：圆角卡 + 底部工具行「/ 指令 · 模型/思考选择 · 圆形发送键」，`Composer={() => null}` 藏掉 ChatUI 自带输入），斜杠指令表浮在输入条上方（`.nws-slash`），`onKeyDown` 直接透传（返回 true = 指令表已吃掉该键）。**ChatUI 的两个坑必须绕开**：① `isTyping` 每次变化都无条件 `scrollToEnd()`（流式期间会反复翻转 → 用户往上翻会被一直拽回底部），所以固定 `isTyping={false}`，指示器用自有气泡；② 自带 `BackBottom` 的 `newCount` 首帧 ref 未同步会粘住（一进会话就显示「1 条新消息」），所以 CSS 隐藏 `.BackBottom`，贴底跟随 + 「回到最新」由 `.nws-jump2` 自己控制（`stickRef` 由 `onScroll` 维护，只在真的离开底部且新增了消息时才计数）。
- 改这块先读这段；旧 `.nw-rail`/`.nw-body`/`.nw-ai-fab`/`.nw-ai-panel`（已随 `NovelAiDock` 删除）样式是遗留件，别再往回改。

## 后端约定

- **依赖策略（2026-10 起放宽）**：**不再要求"核心零第三方依赖"**，可以引入依赖（含纯 Python 库，如 `jsonschema`）。仍然遵守两条：① **可选能力必须降级**——用 `try: import x except ImportError:` 包住，缺包时用内置实现或跳过该能力，绝不让主路径挂掉（桌面/ONNX/oss2/FFmpeg/`jsonschema` 都是这个模式）；② 新增依赖要写进 `requirements.txt`（或 `requirements-desktop.txt`）并说明用途，别只在自己机器上跑得起来。
- HTTP 层是标准库 `BaseHTTPRequestHandler`；JSON 走 `Api.handle`，裸字节流（上传/Range）走 `web_streams.py`。
- 路由表是显式列表（`api.py` `self.routes`），handler 签名 `(match, query, body) -> (status, dict)`，参数错抛 `ApiError`。
- Storage 单连接 + `RLock`，新代码不要开多连接；写路径经 Mixin 方法，别绕过。
- 密钥不进日志（`vigil_logging` 的 `_RedactFilter`）；webhook 只允许 `http(s)://`。
- 可选能力缺失时给中文可执行提示（该装什么），不要抛英文栈给用户。

## 命令行（Windows 开发机）

**本机已升级到 PowerShell 7.6.6**（winget / MSIX 形式，`pwsh.exe` 别名在用户 PATH；harness 重启后 Agent 的 pwsh 工具就是 7.x）。7.x 的实测改善：输出默认 **UTF-8**（中文不再乱码）、支持 `&&` / `||`、here-string 与嵌套 `$()` 原样可用、报错定位准。所以规矩放宽成：

- **单行/简单命令**：直接 pwsh 跑，不必再套 `bash -c`。
- **多行脚本 / 大量引号 / heredoc / 需要 `grep|sed|awk|find|xargs`**：仍**优先 Git Bash**（零转义最稳），或写成临时 `.sh` / `.py` 文件再执行；**临时文件用完删掉，别留在仓库**。
- 中文输出：bash 里 `export PYTHONIOENCODING=utf-8`，pwsh 里 `$env:PYTHONIOENCODING='utf-8'`（7.x 默认 UTF-8，通常已不需要，兜底用）。
- 历史坑（换到只有 5.1 的机器会复发）：**Windows PowerShell 5.1 会改写引号、`$`、反斜杠（连嵌套双引号都会吃掉）**——那时把转义敏感的命令全交给 Git Bash。

Git Bash 用法（已随 Git 安装）：

```bash
# ① 复杂/多行命令：先用编辑器写 .sh 文件，再执行（零转义，最稳）
& 'D:\软件\git\Git\bin\bash.exe' --noprofile --norc /d/project/vigil/tools/xxx.sh

# ② 一行命令：--% 停止 PowerShell 解析，引号原样交给 bash
& 'D:\软件\git\Git\bin\bash.exe' --% -c "cd /d/project/vigil && PYTHONIOENCODING=utf-8 python -m unittest discover -s tests -p 'test_novel*.py' 2>&1 | tail -3"
```

- Windows 路径在 bash 里写 `/d/project/vigil`；`D:\...` 形式只用于 PowerShell 侧的可执行文件路径
- Unix 工具齐全：`grep / sed / awk / sort / head / tail / find / xargs`（Git 的 `usr\bin`）；`npm run build` 在 bash 里也正常

## 测试

**默认只跑「与本次改动相关的测试」，不要每次都跑全量**（全量 ~2 分钟、结果噪音大，用户明确要求）：

```bash
# 小说模块改动（novels*/novels_flow/api_novels/novel_quality…）
python -m unittest tests.test_novels tests.test_novel_agent tests.test_novel_limits \
                  tests.test_novel_gen tests.test_novel_quality tests.test_novel_truncate \
                  tests.test_novel_session_reasoning
# LLM 层（reports.py 的思考/JSON/校验）
python -m unittest tests.test_llm_thinking tests.test_llm_json_mode tests.test_llm_json_output tests.test_llm_polish
# 设置契约 / 路由层
python -m unittest tests.test_settings_payload tests.test_api
# 报告侧
python -m unittest tests.test_devlog tests.test_reports
```

- 先按「改到哪个模块」挑文件（`tests/test_*.py` 一个域一个文件，`test_novel_*` 是小说细分：agent/bible_fill/body_prev/cover/gen/limits/prefs_rules/quality/resume/safety/stop/style/title/truncate）。
- **`python -m unittest discover -s tests` 只在三种情况跑**：① 发布前 ② 改动横跨多个域（如同时动 storage + api + 前端）③ 用户明确要求。
- 前端改动没有单测：跑 `cd frontend && npm run build`（内含 `check-jsx` 门禁）。跨前后端的形状（如 `BLOCKING_TYPES`、设置 payload 字段）**补一条文本契约测试**，比全量跑更值。
- Win32/GUI 用 Fake 对象隔离（见 `test_clipboard_auto_paste`、`test_foreground`）；**不要**在测试里杀真进程、弹真窗。
- 新增设置/路由时补一条契约测试，防止前后端形状漂移。

## 打包与发布（很少动）

- PyInstaller **onedir**（onefile 有 `%TEMP%` DLL 竞态，别改成 onefile）。
- 版本与 `update.json` 走 `tools/release.py`；ONNX 模型不进 git，见 `models/NOTICE.md`。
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
