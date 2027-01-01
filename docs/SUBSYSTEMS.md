# 日迹 Daymark · 子系统技术详解

> 配套：[ARCHITECTURE.md](ARCHITECTURE.md)（架构分层、目录、数据流、落点表）· [WORKFLOWS.md](WORKFLOWS.md)（跨模块联动与工作流）· [README](../README.md)（用户视角）· [AGENTS.md](../AGENTS.md)（开发硬规矩）。
> 本卷逐个讲清「这个子系统是干什么的、入口在哪、数据落哪张表、依赖什么、有什么坑」。
> **读法**：架构卷讲「骨架长什么样」，本卷讲「每块肉怎么长的」；改某个子系统前先在 §0 速查表定位，再读对应小节。
> 路径相对仓库根；行号会漂移，一律以**符号名**为准。

---

## 0. 速查：子系统 → 入口 → 后端 → 数据

| 子系统 | 入口 | 后端 | 主要数据 | 必需 / 可选依赖 |
| --- | --- | --- | --- | --- | 
| 日报与记录 | `#/records` | `api/report.py`、`reports_build.py` | `report_entries` | 纯标准库 / git |
| 开发日志 | `#/records?tab=devlog` | `api/devlog.py`、`devlog.py` | `devlogs` | 标准库 |
| 周期报告 | `#/reports` | `api/report.py`、`reports*.py` | `reports`、`report_projects` | 标准库 / LLM 可选 |
| 笔记 | `#/notes` | `api/notes.py`、`notes.py` | `notes`、`note_groups`、`note_revisions`、`note_visits`、`blobs`、`attachments` | 标准库 |
| 统一收件箱 | `#/inbox` | `api/inbox.py`、`inbox.py` | `inbox_items`、`inbox_assets` | 标准库 |
| 后台任务中心 | `#/media-tasks` | `api/media_tasks.py`、`media_tasks.py` | `media_tasks` | 标准库 |
| 待办 | `#/todo` | `api/todo.py` | `todos` | 标准库 |
| 自动化 | `#/auto` | `api/auto.py`、`auto_engine.py`（+`auto_executors.py` / `auto_compile.py`）、`auto_graph.py`、`auto_tools.py`、`auto_sql.py` | `auto_tasks`、`auto_runs`、`auto_chat_*` | 标准库 / LLM 可选 |
| Git 仓库 | `#/git` | `api/report.py` | `report_projects` | git 命令 |
| 热榜 | `#/trending` | `api/trending.py`、`trending.py` | `gh_trending`、`gh_favs`、`gh_desc_i18n`、`gh_read_repos`、`gh_starred_cache` | 标准库 / LLM 可选 |
| 站点监听 | `#/sites` | `api/monitor.py`、`checker.py`、`monitor_rules.py`、`ssl_renew.py` | `monitors`、`monitor_expiry`、`heartbeats`、`incidents` | 标准库 / paramiko 可选 |
| 网络抓包 | `#/proxy` | `api/proxy.py`、`tools/proxy_*.py` | `proxy_rules`、`proxy_sessions` | `mitmproxy` 可选 |
| SSH | `#/ssh` | `api/ssh.py`、`api/ssh_ext.py`、`ssh_tools.py`、`ssh_config.py`、`ssh_uri.py`、`ssh_handoff.py`、`ssh_transcript.py`、`ssh_edit_watch.py`、`ssh_transfer.py`、`ssh_ai_agent.py` | `ssh_*` | paramiko 可选 |
| 截图 OCR | `#/screenshot` | `api/ocr.py`、`tools/ocr_tools.py`（+`ocr_draw.py`）、`desktop/pin_window.py` | — | Pillow / RapidOCR 可选 |
| 屏幕录制 | `#/record` | `api/record.py`、`record_tools/` | `captures` | ffmpeg 可选 |
| 屏幕记忆 | `#/memory` | `api/memory.py`、`memory_tools.py` | `screen_frames`、`activity_events` | Pillow / OCR 可选 |
| 剪贴板 | 小窗 / `#/clipboard` | `api/clipboard.py`、`clipboard.py`、`clipboard_merge.py` | `clipboard_items` | Pillow 可选 |
| 启动器 | 小窗 `quick` | `api/launcher.py`、`launcher.py`、`launcher_content.py` | `launcher_usage` | 标准库 |
| 文件管理 | `#/files` | `api/files.py`、`tools/file_manager.py`（+`fm_*.py`）、`tools/preview_extra.py`（+`preview_*.py`）、`file_index.py`、`peek.py` | `file_usage`、独立索引库 | pypinyin / PyMuPDF / comtypes 可选 |
| 图片 / 视频 / 音频 | `#/images` `#/videos` `#/audio` | `api/images.py` `api/video.py` `api/audio.py` `tools/separate_tools.py` | `uploads` 等 | Pillow / ffmpeg / onnxruntime 可选 |
| PDF / PDF→CAD | `#/pdftools` `#/pdf2cad` | `api/pdfs.py` `api/pdf2cad.py` | — | PyMuPDF / ezdxf 可选 |
| 对比 | `#/compare` | `api/compare.py`、`tools/compare.py` | — | Pillow / PyMuPDF 可选 |
| JSON 工作台 | `#/json` | `api/json_tools.py`、`tools/json_tools.py` | — | 标准库 |
| 局域网传输 | `#/lan` | `api/lan.py`、`lan_transfer.py`、`lan_share.py` | `lan_peers`、`lan_transfers` | 标准库 |
| 密码库 | `#/passwords` | `api/passwords.py`、`passwords.py` | `password_vault`、`password_entries` | cryptography 必需（缺则整功能不可用） |
| 云同步 | 顶栏 | `api/sync.py`、`sync.py`、`cloud.py`、`cloud_webdav.py`、`workspace_bundle.py` | `sync_state`、`uploads` | oss2 可选 / 标准库 WebDAV |
| 通知 | 设置 | `api/settings.py`、`notify.py` | `settings.notify` | 标准库 |
| 前端壳与组件库 | 全站 | `App.jsx`、`lib/routes.js`、`components/`、`styles/` | — | React 18 / antd 5 |

---

# A. 基础平台

## A1. 应用骨架与运行形态

- **CLI 模式**：`vigil.py` 组装 `Storage` → `Scheduler` → `Notifier` → `VigilApp` → `ThreadingHTTPServer`（默认 8686）。`--host/--port/--data-dir/--no-browser`。
- **桌面模式**：`desktop.py` → `vigil/desktop/__init__.py:run_desktop`；数据目录默认 `%APPDATA%/vigil`（首次启动迁移旧 `data/vigil.db`），端口自动挑空闲端口，关窗=隐藏到托盘。
- **小窗 / 启动器**：`frontend/src/entries/*.jsx` 各自独立 HTML 入口；后端 `vigil/web_pages.py` 提供页面与状态徽章（构建产物缺失时用内联 HTML 兜底）。
- 桌面依赖（pywebview / pystray / keyboard）缺任一个 → 自动降级成 CLI 行为（开浏览器）。

## A2. HTTP 服务与 API 框架

- `vigil/app.py`：`VigilApp` 持有 storage/scheduler/notifier/api；Handler 负责路由、静态托管、访问密码会话、跨站校验。
- `vigil/api/__init__.py`：**显式路由表** `self.routes`，每域一个 Mixin 方法，签名 `(match, query, body) -> (status, dict)`；参数非法抛 `ApiError`，HTTP 层转错误响应。
- 裸字节流（上传 / Range / 预览 / 附件 / 头像）在 `vigil/web_streams.py`；用户内容统一带 `nosniff` + CSP sandbox，可执行内容（svg/xml/html）强制 `Content-Disposition: attachment`。
- 静态缓存三档在 `web_streams._static_cache_policy`：`index.html` no-store；带 hash 的 `assets/*` immutable 长缓存；其余 no-cache + ETag。

## A3. 存储层

- 数据迁移与周备份共用 `vigil/data_snapshots.py`。先在目标磁盘写临时快照，校验 SQLite 和本地引用，再发布完整目录。备份清单记录文件大小和 SHA-256，恢复时把文件校验和复制放在同一轮读取中，并重写数据目录内的录像、工具保存目录及媒体任务路径。

- `vigil/storage/core.py`：`Storage` 组合类 —— **单连接 + `RLock`**、WAL、`SCHEMA` 建表、`_migrate()` 幂等补列、`_migrate_secrets()` 迁移旧明文密钥、`_migrate_report_llm_split()` 拆分旧报告 AI 配置。
- `vigil/storage/schema.py`：**主库全部表与 FTS 触发器的唯一真源**。
- 独立索引库：`file_index.db`（`storage/index_store.py`）—— 百万行文件索引不占主库锁；索引可重建，不进备份。
- 加密边界：`Storage.get_setting/set_setting` 调 `vigil/secrets.py`（Windows DPAPI，密文带 `dpapi:v1:` 前缀），调用方拿到的仍是明文。

## A4. 设置系统（五步契约）

1. `settings_contract.DEFAULTS` 补默认值；2. `*_view` 决定前端可见形状；3. `api/settings.py` 的 `_save_*` 校验；4. 前端面板 + `settingsMeta.js` 分组；5. 调用方 `storage.get_setting(domain)` 回落 `DEFAULTS`。
- 域视图：`report_view` / `llm_registry_view` / `ai_view` / `devlog.settings` / `memory_view` / `todo_view` / `clipboard_view` …
- 脱敏：敏感字段只回 `has_*`，明文永不回前端。
- 前端硬约束：`SettingsPage.doSave` 是**手写字段清单**（`tests/test_settings_payload.py` 盯住）。

## A5. 运行时基础设施

| 模块 | 职责 | 关键点 |
| --- | --- | --- |
| `vigil/paths.py` | 路径唯一真源 | `repo_root/app_dir/static_dir/models_dir/model_dirs`；禁止自己数 `__file__` |
| `vigil/net.py` | 出网代理 | 每次请求前刷新代理快照，解决「先开程序后开代理不生效」 |
| `vigil/secrets.py` | 凭据加密 | `protect/unprotect`、`encrypt_tree/decrypt_tree`、跨机备份包（scrypt+AES-GCM） |
| `vigil/vigil_logging.py` | 日志装配 | stderr + `<data>/logs/vigil.log` 轮转；密钥过滤 |
| `vigil/deps.py` | 可选依赖安装 | pip 镜像链（清华/阿里优先），FFmpeg、PDF 支持共用 |
| `vigil/autostart.py` | 开机自启 | 读写 `HKCU\...\Run` 键 `Daymark`（兼容迁移旧 `Vigil` 键），与安装器同一键 |
| `vigil/updater.py` | 应用内自更新 | 按 `pack_mode.txt` 自动感知精简/轻量/完整通道、Gitee/GitHub 双源拉取清单与断点续传下载、SHA-256 校验与缓存复用、支持 `/SILENT` 静默升级与向导兜底 |
| `vigil/context_budget.py` | 长会话上下文预算 | 三条带记忆的 AI 链共用（SSH AI、自动化编排、报告精修）；按 UTF-8 字节粗估 token，超限折最早几轮成摘要拼 system |

## A6. 调度与任务模型

- `vigil/scheduler.py`：`TICK 0.5s` 主循环；`reload` 3s、待办提醒 30s、报告检查 60s、git 收集 300s、心跳清理 3600s。
- 长任务一律走 job：状态可查、归属靠 `meta`、停止只置标志（任务在轮次/节点边界收尾）。
- 报告自动生成编排抽到 `vigil/report_auto.py`：周/月/季/年各按自己的周期口径取「上一完整周期」，支持补跑；**没有数据的周期不造空归档**。
- 桌面退出纪律：托盘退出 / 应用内更新 / 无托盘关窗，都**先关功能小窗**再关主窗，否则 pywebview 不返回、进程残留。

---

# B. 记录与报告

## B1. 日报与 Git 提交收集

- `vigil/reports_build.py:sync_project/sync_all`：`git log --all` 增量拉取（按 `--since` 水位 + 1 天容差），作者过滤用 `git --author` + Python 子串双保险；提交按 `committed_at` 落 `report_entries(source='git')`。
- 收集节奏：调度器每 300s 全量扫活跃项目；`report_projects.active` 只控**采集**，不控报告范围。
- 日报构建：`build_daily` 把当天 manual/git/todo 条目拼成「今日工作 / 代码提交 / 完成待办 / 服务运行情况」；**日报固定模板，不进 LLM**。
- Git 项目分类：`report_projects.category` ∈ `work|personal`，默认 `work`（老库迁移不变）。
- 前端记录页（`RecordsPage.jsx`）：日报页提供 7 天快跳带、内联快速记一笔、来源筛选与便签/列表双视图；开发日志页右侧集成「当日素材」栏支持一键插入正文，底部提供字数统计与快捷键提示。

## B2. 开发日志

- `vigil/devlog.py`：按天一篇长 Markdown（`devlogs` 表，day 唯一）。
- 草稿骨架 `draft_template`（占位符 `{{title}}` + 四个事实块）；AI 成文指令 `prompt`；参考样例 `examples`。
- AI 配置独立在 `devlog.llm`（连接 / 模型 / 文风 / 附加要求 / 启用），**不再复用** `report.llm`；few-shot 由日志自己的样例提供（`llm_refine(..., few_shot=False)`）。
- 提醒与自动草稿：调度器到点检查；草稿拼装用当天条目 + 完成待办 + 故障事件。

## B3. 周期报告（周 / 月 / 季 / 年）

| 模块 | 职责 |
| --- | --- |
| `report_period.py` | 周期唯一口径：格式、区间、归一化、上一期、下级周期 |
| `reports_build.py` | git 采集、范围过滤、日报/周报构建、HTML 渲染 |
| `reports_periodic.py` | 月/季/年分层汇总：季报引用 3 份范围一致的月报、年报引用 4 份季报，缺失回退原始摘要 |
| `reports_prompts.py` | 每类 system prompt + 内置 few-shot 样例（纯数据） |
| `report_llm.py` | 每类 / 每日志的 AI 配置合并与归一化（`llm_by_kind[kind]`、`devlog.llm`） |
| `reports.py` | LLM 调用与编排：`llm_call` / `llm_polish` / `llm_refine` / `generate()` |
| `report_auto.py` | 自动生成的到点判定、补跑、去重 |

- 模板占位符：`{{range}} {{overview}} {{work}} {{todos}} {{monitor}} {{trend}}`。
- 范围（scope）：`work`（自动默认）/ `all` / `custom` + `project_ids`；**未归属条目始终计入**。
- 存档元数据 `reports.meta`：scope / coverage / source / build_source / generated_by。
- 手动生成与自动生成走**同一条链**；自动固定 `work`。

## B4. 报告的前端工作台

- `frontend/src/pages/ReportsPage.jsx`（页壳、URL 同步、范围状态）+ `features/reports/ReportLibrary.jsx`（左：归档快筛与类型状态点）/ `ReportWorkbench.jsx`（中：当期进度条、正文原位 TipTap 编辑 `Ctrl+S` 与统一导出菜单：纯文本 / `.md` / 存笔记 / 发邮件）/ `RefinePanel.jsx`（右：一键开启、双击直跑预设、多轮历史与 `@` 上下文/Prompt 片段接入）/ `ProjectScopePicker.jsx`（范围弹层）。
- 周期展示口径在前端 `frontend/src/lib/reportPeriod.js`（与后端 `report_period.py` 对齐）。
- AI 精修用**类型对应的 few-shot**；生成的润色稿先 Diff 确认再落库；首次启动与切换归档均配结构化骨架屏。

---

# C. 知识与创作

## C1. 笔记

- 前端：三段式工作台（`features/notes/`）——左栏支持「笔记 / 分组目录」双视图切换、智能折叠记忆、分组重命名（`PUT /api/notes/groups`）、分组内直建笔记与分页加载（可拖宽/收起），切出页面再返回自动恢复最后一次打开的笔记；中编辑器；右大纲（宽屏常驻，窄屏按需浮层，随正文滚动高亮当前章节）。快速打开复用最近访问及笔记搜索，选中后走现有导航守卫。
- 编辑器：TipTap + `NoteCodeBlock`（lowlight 高亮 + Mermaid 渲染）；粘贴纯文本先过 `lib/markdownPaste.js` 判断是否像 Markdown。
- 附件：`vigil/notes.py` 内容寻址（sha256 即身份），落 `blobs` + `attachments`（附件按笔记计数）。
- 版本历史：`note_revisions`，恢复前将当前版本写入历史，并在事务中校验预览的 rev/rev_at/device_id；搜索：FTS `search_index`。
- 未保存草稿：`features/notes/drafts.js` 按笔记保存在当前 WebView 的本地存储；草稿恢复与当前版本快照在事务中执行，需校验版本标记。旧历史无分组时恢复保留现有分组。
- 笔记链接：正文使用 `#/notes/<uid>` Markdown 链接，`note_links.py` 跳过代码区提取目标；反向引用按已保存正文查询，导出时转成归档内相对路径。
- 最近访问存在本机 `note_visits`，不参与同步；笔记创建待办时在 `todos.source_note_uid` 保留来源。截图 OCR 页与识字结果窗复用 `ocr_notes.py`，把截图原图和识别文字一同保存，笔记与附件关联在同一事务中写入。
- 回收站：笔记墓碑保留正文；与笔记同次删除的附件墓碑受孤儿清理保护，恢复时推进笔记与附件时钟并重计引用。删除前单独移除的附件不恢复；旧版本已清理的字节仍需云端补拉。
- 导出：`note_export.py` 生成 Markdown、去重附件和元数据/缺失清单，`api/note_exports.py` 负责可取消的后台任务；临时压缩包在下次导出时清理 24 小时前的文件。
- 同步：随云同步走（见 G1）。
- 冲突提醒：与远端笔记及历史快照同事务写入 `sync_state`，普通拉取不会清除；用户可按版本 ID 确认处理，历史仍受每篇 20 条上限约束。
- 收件箱：`vigil/inbox.py` 接收速记、截图 OCR 与剪贴板内容，使用笔记附件存储保留原图。转换到笔记、待办或日报和收件标记在同一事务内提交，收件箱条目留在本机。

## C3. 待办与提醒

- `api/todo.py` + `todos` 表：优先级 / 标签 / 子任务 / 截止 / 重复。
- 前端双栏工作台（`TodoPage.jsx` + `features/todo/{TodoRow,TodoSidePanel,TodoModal,todoHelpers}`）：支持 `#标签` / `!高` 智能速记语法、右侧面板原位实时编辑与子任务勾选、多选批量操作、多维排序、撤销完成与一键转笔记/日报。
- 快捷小窗 `TodoQuick.jsx`（`Ctrl+Alt+T`）：引入 `localStorage` SWR 缓存实现秒开首屏、后台静默刷新无闪烁与 0ms 乐观打卡。
- 重复任务：滚动写入 `report_entries(source='todo')`，月末 31 号有防漂移处理。
- 到点提醒：调度器 30s 扫一次 → `notify.py` 分发（桌面卡片 / Webhook / 邮件）。
- 完成项自动进日报/周报的「完成待办」段。

---

# D. 自动化与外部数据

## D1. 自动化任务（AI 编译节点图）

- `vigil/auto_graph.py`：**节点类型注册表**（13 类 `NODE_TYPES`，含零 Token 规则分支 `rule_branch`、数据处理 `transform`、批量循环 `batch_loop` 以及免 SQL 预设 `local_fetch` 与写入闭环 `create_todo` / `append_note` / `write_inbox`）——校验、编译提示词、前端表单与变量模板（`{{today}}` / `{{n1.json.x}}`）统一生效。
- `vigil/auto_engine.py`（门面与执行期）+ `vigil/auto_executors.py`（确定性 I/O 与本地/Shell/脚本/HTTP/通知/落库执行器）+ `vigil/auto_compile.py`（AI 图编译、自愈与对话编排）：`compile_graph()`（支持先探后编对话 → 节点图与 Token 统计）、`run_task()`（按图执行与变量插值）。
- `vigil/auto_tools.py` + `vigil/auto_sql.py`：提供 11 个只读查证工具（含表结构 / 业务表只读查询 / 文件与 Git 状态 / 环境变量 / 本地模块只读预览），**AI 只能读业务数据，看不到凭据**；`auto_sql` 另开只读连接，不复用 `Storage`。
- 节点类型：取数 / 本地命令 / 脚本 / AI 生成 / 条件分支 / HTTP / 写文件 / 通知等。
- 安全：`auto_graph.command_reject_reason` 是危险命令判定的**唯一实现**，落图与执行两道门都调它；工作目录拒写凭据区与日迹数据目录。
- 自愈：失败重试耗尽后把「错误 + 参数 + 上游摘要」喂模型出修正参数，过 `clean_params` + 危险命令闸才重跑一次。
- 编排会话使用 `auto_chat_sessions` / `auto_chat_msgs`。前端显式传 `discuss` 只讨论，或传 `generate` 生成候选图，经用户审核应用后自动保存。旧调用方可省略模式，沿用 `auto`。传给模型的结构化节点参数剔除 HTTP 请求头。
- `POST /api/auto/check` 先规范化流程并逐节点检查参数。检查和编排试跑均只执行 `local_fetch`，禁用自动修复。带摘录的编排只校验结构，附件由前端读取，作为当轮输入附加在历史压缩之后。单步调试会实际执行选中节点及其上游。
- 模型输出由 `llm_tool_turn` 读取 SSE。前端通过 `GET /api/auto/compile/status?job_id=…&since=…` 长轮询新版本，`POST /api/auto/flow-chat/control` 接收 `job_id` 和 `action`（`pause`、`resume`、`stop`）。暂停在模型分片与步骤边界生效，超过 300 秒自动取消。
- 前端新建、复制任务默认关闭调度。`weekdays` 按本地周一至周五运行，`chain` 保存时沿上游检查直接和间接循环。

## D2. GitHub 热榜与 AI 找项目

- `vigil/trending.py`：口径注册表 `_SCOPE_SPECS`（今日 / 本周 / 本月 / 新贵 / AI 主题）+ `LANGS`；缓存按「日期 | scope | 语言」落 `gh_trending`。
- 官方 Trending 页无 API，只能解析 `article.Box-row`；解析条数不足则**降级让 AI 读页面**，且 AI 抽出的仓库必须在原始 HTML 里出现过，否则丢弃（防编造）。
- 「数据存疑」标注：只标注不排除（疑似刷星、官方增量与本地快照对不上等）。
- `vigil/trending_search.py`：自然语言 → 多路互补检索规划（综合 / 新锐潜力 / 近期活跃 / 找替代品四模式，支持用户微调 `overrides` 直通）→ 已授权 Token 时优先并发走 GraphQL `search(type: REPOSITORY)` 拿全 `pushedAt / latestRelease / licenseInfo / isArchived / watchers`（失败或无 Token 自动降级 REST Search）→ 422 逐级回退 & 命中过少自动放宽 → 排除归档 / Awesome / 已 Star + 融合粗排 + 防刷星标注 → 可选 AI 语义精排与一句中文推荐理由；无 AI Key 自动降级为原文直搜。
- 收藏：`gh_favs`（repo 跨设备身份、墓碑删除、LWW 合并），随云同步。
- 「我的仓库」：`vigil/github_repos.py`、`vigil/github_workspace.py` 与 `vigil/github_workspace_ext.py` 使用日迹保存的 GitHub `repo` 权限 Token 访问个人及协作/组织仓库，提供跨仓库待办总览（`/dashboard`）、API 配额状态（`/rate-limit`）、Fork 同步上游（`fork-sync`）、创建/设置增强、文件浏览器（递归 `tree` 模糊快搜/图片内联预览/提交前 Diff/笔记导入）、提交历史/Diff/分支管理、Issues & PR 全生命周期（全库 Search API、里程碑/指派人/标签筛选、真实 Compare 驱动 AI 起草 PR、待办互推、评论编辑删除、表情回应、行内评论/合并删分支）、Release 桌面流式大附件上传（≤2GB）与自动说明、Actions 查看/失败日志读取（`workflow-job-logs`）/重跑/触发、仓库洞察与流量（`insights`），以及全场景流式 AI 助手；热榜侧补齐真实 Star/Unstar、Fork 与 Watch 联动；`scheduler.py` 提供可选 30 分钟动态巡检（游标存 `sync_state` 表 `gh_watch_seen_at`，写入收件箱并弹提醒）。

## D3. 站点与端口监听

- `vigil/checker.py`：HTTP / TCP / Ping / WHOIS 纯标准库探测；`CheckResult` 给出 ok/degraded/down 与延迟；WHOIS 失败不判 down。
- `vigil/api/monitor.py` + `monitors/heartbeats/incidents`：去抖状态机、故障事件、恢复通知、分组与批量操作（检查/暂停/恢复/静默/设分组）、克隆（剥离回调凭证）、维护静默窗口（保留探测记录、Scheduler 抑制告警推送）、`P50 / P95 / P99` 延迟分位及 120 天到期时间轴/共用证书标注。
- `vigil/ssl_renew.py`：SSH 联动多生态证书探测（Certbot / acme.sh / Caddy / 1Panel / 宝塔及 `nginx -T` 源站路径反查）、只读站点发现批量导入、`acme.sh` `--info` 安全试运行（`rc=2` 视为未到期安全跳过）、一键续期与源站/线上双端到期对比、站内流式 AI 诊断、Hook/Cron 安全下发、DPAPI 加密 Webhook 回传及只读故障快照采集。
- `vigil/ports.py`：本机 TCP LISTEN 扫描（netstat + tasklist/taskkill）；杀进程前 API 复查 PID 仍在 LISTEN，UI 二次确认。

## D4. 轻量工具组

| 模块 | 能力 | 依赖 |
| --- | --- | --- |
| `vigil/countdowns.py` | 倒数日 / 纪念日日期算术（农历转换唯一实现） | 标准库 / `lunar_python` 可选 |
| `vigil/life.py` | 人生主轴、四条节奏、退休倒计时、农历生日、每日一句 | 同上 |
| `vigil/ip_tools.py` | 内网/公网归属、站点延迟、DNS 出口分流探测 | 标准库 |
| `vigil/lan_share.py` | 手机传文件：临时端口起独立服务，只服务手机页/上传/下载 | 标准库 |
| `vigil/process_mgr.py` | 进程列表（CPU/内存差分）、TCP 连接聚合、结束进程 | PowerShell |
| `vigil/translate.py` | 一次性 AI 翻译（识字结果窗等共用） | LLM 可选 |
| `vigil/cal_tools.py` | 节假日/调休抓取缓存 + 本地黄历 | `lunar_python` 可选 |
| `vigil/history_qa.py` + `vigil/history_attachments.py` | 全局 AI 对话 12 源本地检索增强（核心 6 源 + 扩展 6 源 + 按项目过滤 + 富文档/图片 OCR 抽取 + 多模态组装 + 当前页感知 + 长期记忆） | 标准库 / LLM 可选 |
| `vigil/global_copilot.py` | 全局 AI Copilot 引擎：6 项只读实时查证工具 + 5 项带审批确认卡片写操作提案与安全白名单执行（不支持 tools 自动回落流式） | 标准库 / LLM 可选 |
| `frontend/src/pages/DevToolsPage.jsx` | 开发者离线工具台（`#/devtools`）：编解码 / JWT / 正则 / Cron / 哈希与 HMAC / UUID·ULID·密钥 / 色值转换 | 零新依赖（纯前端 + Web Crypto） |

---

# E. 远程与桌面

## E1. SSH 运维

- `vigil/ssh_tools.py`：paramiko 会话（`invoke_shell` PTY）、跳板机 `direct-tcpip` 链式隧道、终端输出长轮询、SFTP（含跨机流式直传）、端口转发（本地/远程）、主机密钥 TOFU。
- `vigil/ssh_config.py`：环境标签归一化、`~/.ssh/config` 只读扫描解析与跳板机链环路检测。
- `vigil/ssh_transcript.py`：OSC 7 / 提示符 `cwd` 跟踪、ANSI 清理与敏感信息脱敏、单会话自动日志落盘。
- `vigil/ssh_edit_watch.py`：SFTP 远端文件下载到本机编辑时的回传监听线程与状态。
- `vigil/ssh_uri.py`：外部 SSH 启动参数解析器（PuTTY / Xshell / OpenSSH / MobaXterm / `ssh://`，含脱敏）。
- `vigil/ssh_handoff.py`：外部 SSH 临时凭据内存交棒队列、`ssh-ipc.json` 鉴权转发与 Windows `ssh://` 协议注册。
- `vigil/api/ssh_ext.py`：`~/.ssh/config` 扫描导入、排障日志导出/记录/保存、多机命令派发、跨机 SFTP 对比/直传、外部 SSH 交棒与协议管理 API。
- 终端字节流：`bytearray + Condition`，API 用 `since` 增量拉；全屏/Ctrl+R 走原始字节，Tab 补全走 shell。
- 会话只在内存；关闭即断；保活 `set_keepalive(30)`。
- 前端 `features/ssh/` 包含主机库、多标签双窗格终端、SFTP 面板、转发表单和 AI 助手（`ssh_ai_*` 三张表记会话与记忆）。
- `workspace.js` 按会话 ID 管理选中、分屏、换位和关闭。`TerminalPanes.jsx` 调整网格布局时保留各自的 xterm 实例，`SshTermView.jsx` 串行发送 PTY 尺寸变化，等待期间只保留最新尺寸。
- 收藏的主机 ID、字号和分屏比例写入 localStorage。sessionStorage 存放窗格方向及会话 ID，恢复时与后端存活会话核对。命令草稿仅保存在 SSH 页面内存，关闭会话或离开页面即清除。
- `useSftpListing` 按会话保存最近 50 次目录导航，成功读取后才更新历史。目录收藏按主机标识写入 localStorage。放大面板时隐藏终端，后台会话继续运行。
- SFTP 文件解读通过 `POST /api/ssh/ai/file-preview` 读取文件头。用户确认后，`POST /api/ssh/ai` 的 `file_excerpt` 字段只接收编辑过的片段，禁止同时提交文件路径、终端输出、快照或对话历史。问题和回复沿用现有存档逻辑，模型回复可能引用片段内容。
- 远端文件编辑：双击 = 内置编辑器（CodeMirror，Ctrl+S 写回）；右键 = 系统编辑器打开 + 保存自动回传。只接 UTF-8 文本 / 2MB 内，写回带 mtime 冲突检测、临时文件 + posix-rename 原子替换并保留权限；系统编辑器由 `sftp-edit-watch` 线程监听本地副本（稳定一拍再传），前端轮询 `edit/watches` 提示。
- `vigil/ssh_ai_agent.py`：SSH AI 运维助手实现「顾问 / 安全协作操控」双模式——只读命令自动执行，变更与高危操作走审批卡片、SFTP 写前 Diff 与 `.daymark-bak-*` 自动备份，命令输出经 `redact_secrets` 脱敏并回显到绑定终端窗格，随时可停止接管。
- 快捷终端小窗 `SshQuick.jsx`（`Ctrl+Alt+S`）：支持多会话标签栏（`Ctrl+1..9` 切换）与 `+` 快速连接、`Ctrl+Shift+F` 终端输出搜索（`TerminalSearchBar`）、侧滑 SFTP 抽屉（`features/ssh/SshQuickSftp.jsx`，浏览/上传/下载/插路径/`cd`）、文件拖放进终端直接 SFTP 上传、带 `AiModelControl`/`AiContextPicker`/`PromptSnippetPicker` 的 AI 诊断条与底部实时遥测条（延迟/CPU/内存/磁盘/OS）。
- `vigil/reports.py` 的 `format_http_error` 与前端 `lib/aiErrors.js` + `components/AiErrorBox.jsx` 统一将 AI `429`（RPM/TPM 限流、余额不足）、`401`/`403`/`404`/`500~504` 与超时翻译为简洁中文提示（保留可折叠原始详情）。
- 数据：`ssh_hosts` `ssh_snips` `ssh_ai_sessions` `ssh_ai_messages` `ssh_ai_memory` `ssh_forwards`。

## E2. 截图 OCR 与桌面钉图

- `vigil/tools/ocr_tools.py` + `vigil/tools/ocr_draw.py`：截屏（Pillow ImageGrab）、微信式自由截图（压暗 + 亮区框选 + 8 手柄 + 悬浮工具条）、标注 RGBA 渲染、取色、钉图（tkinter 置顶）、识字结果窗。
- 桌面启动后预载截图依赖，呼出时先显示遮罩，再绘制鼠标下的窗口亮块。`tools/snip_preview.py` 提供逐像素等价的暗化及大选区位图复用，位图随该次截图在 Tk 线程释放。
- 敏感信息遮挡：截图工具栏支持实心矩形遮挡；本地 RapidOCR 加规则检测手机号、邮箱、IPv4 和 18 位身份证候选，展示候选框并经用户确认后遮挡整行，导出时最后绘制遮挡层。检测可能漏检，用户需自行复查。
- 滚动长截图：`tools/snip_scroll.py` 维护采集状态、重叠定位和内存上限；`tools/snip_scroll_match.py` 使用 Pillow 检测滚动位移，OpenCV 可用时同时检测固定区域。`tools/snip_scroll_compose.py` 从重叠画面修补固定区域，`tools/snip_scroll_window.py` 跟随滚动并在后台合成，`tools/snip_scroll_preview.py` 维护选区遮罩和有尺寸上限的增量缩略预览。只处理向下滚动，无法确认重叠时可回滚重试或确认导出已拼接部分。控制条和预览优先放在选区外，放不下时从采集中排除或暂时隐藏。固定区域最终修补以导出结果为准，可能残留的遮挡通过工具栏随导出状态提示。已加标注或正在显示译文时不能进入，避免遮挡被漏掉。
- 长截图工具栏由 `tools/snip_scroll_toolbar.py` 接线，复用普通截图的圆角、图标和命中盒。最新画面未拼接时在工具栏要求确认部分导出，回滚续拼会清除提示。
- Windows 自动滚动由 `tools/snip_scroll_auto.py` 负责。先采样当前画面，每滚一步等待页面定格，接缝确认后再继续；连续数次没有位移、拼接失败或目标窗口变化时停下来，用户可手动接管。
- 拼接优先让不同纵向位置的独特正文纹理共同确认位移，避免重复卡片边框把大步滚动误认成小步。固定页脚在两帧都露出正文的位置换帧，末帧保留完整浮层。预警依据压缩后的遮挡像素证据。
- 单帧限 1600 万像素，输出限 4800 万像素，压缩帧缓存限 64 MiB，先触及任一采集上限即可导出已确认部分。首屏压缩延后到第一对重叠确认后。长图合成、PNG 编码、写盘和剪贴板写入在后台执行，保存文件和页面回传复用同一份 PNG。
- OCR 引擎链：`rapidocr → winocr → pytesseract → Windows.Media.Ocr`，逐级降级。
- 「翻译 AI」面板可选开启 OCR AI 断句（默认关闭），主动截图识字使用该场景连接；以原文字符为准对齐 AI 结果，只采纳可可靠对应的空格和换行，差异过大或调用失败时保留本地结果并提示。屏幕记忆后台 OCR 不走此功能。
- 截图工具栏「原位翻译」使用 RapidOCR 坐标及翻译 AI，按编号校验译文后覆盖纯色背景，并按原图估算文字颜色、大小和字重；再次点击切换原文，区域放不下的译文保留原文并在截图界面提示。复杂背景和混色文字只能近似，缺依赖或翻译失败时显示错误。
- 工具条视觉在 `tools/snip_toolbar.py`（PIL 纯函数，双行浮动面板，布局/命中盒都收在这里）。
- 识字结果小窗：`desktop/ocr_panel.py`（antd 小窗），pywebview 不可用时回退 Tk 面板。
- 桌面钉图：`desktop/pin_window.py`（WebView2 硬件加速置顶钉图窗，支持鼠标锚点滚轮缩放与右键菜单），不可用时回退 Tk 置顶窗。

## E3. 屏幕录制

- 录屏默认 H.264 和智能码率。支持相应 NVENC 编码的设备可选 AV1 或 H.265。若探测失败会回退到 H.264，在录制信息中显示实际编码器。选用新格式前请确认接收端能播放。
- `record.max_mbps` 为 0 时按画质、编码格式、尺寸和帧率计算峰值，1 到 200 表示自定义 Mbps，-1 保留原编码参数。`POST /api/record/estimate` 按持续使用该码率估算容量，音频按混合后的单轨计算。峰值受缓冲平滑影响，短片和瞬时码率会浮动。录制和跟随放大导出共用该预算。

- 目标帧率由 `settings_contract.RECORD_FRAME_RATES` 统一管理，经 `/api/record/config` 返回。默认 30 fps，最高 320 fps。录前检查对超过 60 fps 的选项额外测量动态合成画面的编码速度。它不包含桌面采集或写盘开销。
- 超过 60 fps 时，DXGI 与 NVENC 显存直达组合会提高采样频率，窗口抓取管道按帧到达时间校正时长。采集输出用 VFR 和目标帧率时基限帧，负载过高时保留时间差，避免强制补帧挤占采集资源。NVENC 保留 CQ 和码率预算，180 fps 以内用 p4，更高用 p3。录前编码测速预留 20% 余量，不能保证源画面有同样的更新频率。
- `vigil/record_tools/`（进程/UI/收尾）+ `vigil/tools/record_capture.py`（采集源与 ffmpeg 参数组装的唯一实现）。
- 采集优先 DXGI 桌面复制（`ddagrab`），老 ffmpeg 回落 `gdigrab`；编码器按本机实测探测（`-encoders` 列表里有 ≠ 能用）。
- 长录制三件套：分段 `-f segment` + 碎片化 MP4（`frag_keyframe+empty_moov`）、采集进程意外退出自动续录、磁盘守卫。
- 页面、悬浮条与 F9 共用暂停状态。暂停时关闭当前视频段，音频只排空缓冲，继续时按最大段号续写。F10 在暂停状态下也会保存。定时停止使用单调时钟，仅累计实际录制时长。
- `record_tools/services.py` 的录前检查通过临时文件和合成画面验证目录与编码器。仅用户点试音后才用正式录制的 WASAPI 路径采集 3 秒内存 WAV。试音与开录互斥。录制过程中单路静音用等长零值 PCM 替代。
- `record_tools/preview.py` 读取同一采集进程的第二路 JPEG 输出，每秒 2 帧，仅保留最新帧。采集中断后自动续录时关闭预览。页面取景框标示保存时的运镜范围。
- `record_tools/ink.py` 维护画笔快照。全屏与区域模式录入注解层，PrintWindow 模式直接合成到 BGRA 帧。暂停清空笔迹。
- 录制库通过 `GET /api/record/file?id=...` 提供 Range 播放。裁剪只接受已入库的 ID 与毫秒区间，经 FFmpeg 导出、校验后在同目录另存并登记。
- `record_tools/toolbar.py` 绘制录制悬浮条。`POST /api/record/zoom` 接受本次录制的 `zoom_percent`（0、150、200、250），不改变下次默认设置。
- `record_tools/zoom.py` 按每次连续采集记录归一化取景框，点击后平滑放大、移动跟随、空闲两秒复位。仅实际触发时用 OpenCV 和 FFmpeg 渲染，失败时自动尝试保留原画。
- 普通收尾执行 concat 和视频流拷贝，音频转 AAC。校验短片时完整解码，超过 30 秒时抽检首尾。合并或校验失败保留原始素材及日志，页面显示素材目录。
- 数据：`captures`（录制文件库，删除走回收站）。

## E4. 屏幕记忆与时间追踪

- `vigil/memory_tools.py`：后台截存（dhash 去重、JPEG 压缩落 `memory/frames/` + `screen_frames`）与前台应用时间采样（`activity_events`）。
- OCR 异步补字，失败只记前台应用名与标题。
- 「时间分布」段会自动写进日报与周报。

## E5. 剪贴板与全局启动器

- `vigil/inbox.py` 统一处理速记、剪贴板与截图识字的主动收件。`inbox_items` 保存来源和转存状态，`inbox_assets` 复用现有内容寻址文件。仅收件箱引用的原件保存在本机，仍受孤儿清理保护。转存业务记录与标记「已转存」放在同一事务中。

- `vigil/clipboard.py`：daemon 轮询 `GetClipboardSequenceNumber`；按「文件 > 图片 > 文本」识别；系统剪贴板为主源，应用内 `clip` 为兜底。密码库复制敏感字段走原生 Win32 `write_secret_text`（带 `ExcludeClipboardContentFromMonitorProcessing` / `CanIncludeInClipboardHistory` 标记防入历史）并由守护线程按 TTL 调 `clear_clipboard` 自动清空。
- 剪贴板小窗 `ClipboardPopup.jsx`（`Ctrl+Alt+V`）：`localStorage` SWR 瞬时首屏与静默刷新；紧凑横向图片卡片（点缩略图弹大图缩放预览）、悬停一键置顶/入收件箱、`Alt+1~9` 极速回贴、搜索 110ms 防抖。`vigil/clipboard_merge.py` 按多选顺序处理 `POST /api/clipboard/merge`、`POST /api/clipboard/merge-note` 与桌面桥请求（文本分段、多图纵向拼接、文件成组写回；笔记复用附件存储）。多选 **2 条文本或 2 张图片** 时可直接「一键对比」通过 `?clip_a=&clip_b=` 跳转内容对比页。
- `vigil/launcher.py` + `Launcher.jsx`（`Ctrl+Alt+D`，`700×600` 可调尺寸）：uTools 式聚合搜索（本机应用 + 日迹内容 + 自动化任务匹配），配合 `lib/launcherInstant.js` 提供 0ms 本地即时工具（算术计算、Unix 时间戳互转、`#HEX`/`rgb()` 色值预览与 `>`/`t `/`i ` 速记前缀）、动态分类筛选胶囊（`Tab` 循环）与内嵌多目标 `QuickNote`（日报/收件箱/待办）。
- `vigil/launcher_content.py`：剪贴板/拖入内容识别（JSON/JSONL/CSV/图片/代码/URL/文件），暂存到系统 temp 目录并**自动清理**。
- 启动器内容识别只做工具分流，不猜自动化任务输入（自动化只按任务名/需求/节点标题匹配）。

## E6. 桌面壳

- `vigil/desktop/__init__.py`：pywebview 主窗口 + 托盘 + 热键小窗（启动器 / 剪贴板 / 待办 / SSH / IP / 文件搜索等，共 10 个独立小窗入口，含提醒、识字结果、快速预览与钉图）。
- `desktop/runtime.py`：数据目录、单实例锁、端口挑选（无 GUI 依赖）。
- `desktop/win32.py`：句柄读取、前台抢焦点、置顶居中、关窗自动粘贴（函数都带注入参数，便于单测打假件）。
- `desktop/feature_windows.py`：**隐藏复用**小窗（destroy 会拆掉 WebView2 控制器，下次呼出要全额重建）；隐藏超过 `HIDE_TTL`（3 分钟）由 Timer 真销毁，回收该窗口的 WebView2 渲染器（每个 60~130MB），回收/销毁前先摘掉 `_win` 引用，避免与热键呼出并发。
- `desktop/peek_window.py`：资源管理器 Quick Look 快速预览小窗（依赖可选 `comtypes` 读取选中项）。
- `desktop/pin_window.py`：WebView2 硬件加速钉图窗（Tk 兜底）。
- `desktop/popup.py`：右上角桌面提醒卡片，不抢焦点、多条堆叠、10 秒自毁。
- `desktop/jsapi.py`：`window.pywebview.api` 桥（速记 / 剪贴板 / 待办 / 附件 / 对话框）。
- 原生标题栏显示「日迹 Daymark」+ 窗口图标（`win32.set_caption_title`），侧栏品牌照旧。

## E7. 通知渠道

- `vigil/notify.py`：Windows Toast（PowerShell）/ Webhook（钉钉、飞书、企微、Discord、Slack、通用）/ SMTP 邮件（multipart + HTML）。
- 配置落 `settings.notify`；桌面卡片走 `desktop/popup.py`。
- 发送失败只记录，不抛给调用方。

---

# F. 工具箱（重依赖区）

## F1. 图片处理与 ONNX AI 引擎

- `vigil/tools/image_tools.py`：缩放 / 转格式 / 压缩 / 去 EXIF / 水印 / 裁剪旋转（Pillow 可选）。
- AI 引擎族（`tools/colorizer.py` `restorer.py` `face_restorer.py` `cutout.py` `lama.py` `pixelate.py` `perler.py`）：onnxruntime + 模型文件，缺包或缺模型都只影响对应功能。
- 模型放 `models/`；精简包（`VIGIL_PACK_MODE=slim`）仅随包 `yunet_face.onnx`，轻量包（`lite`）随包人脸检测 + LaMa/抠图/清晰化，LaMa / 抠图 / 清晰化 / 上色均可经 `tools/vision_models.py` 在应用内按需下载（统一走 `model_download.py`：Gitee 清单 → hf-mirror → huggingface.co，sha256 校验，落 `<数据目录>/bin/` 并即时生效）。

## F2. 视频与音频

- `vigil/tools/video_tools.py`：FFmpeg 探测与参数构建（不经 shell，argv 列表交给 subprocess）；缺 ffmpeg 给安装提示。
- `vigil/tools/audio_tools.py`：转码 / 裁剪 / 合并 / 渐变音量 / 均衡器 / 降噪 / 人声伴奏分离（优先走 `vigil/tools/separate_tools.py` 的本地 HT-Demucs ONNX 源分离模型；无模型或未装依赖时回落中置声道相位抵消兜底）。

## F3. PDF 工具与 PDF→CAD

- `vigil/tools/pdf_tools.py`：合并 / 拆分 / 压缩 / 转图片 / 提取文字 / 加密解密 / 页级编辑 / 图片转 PDF（PyMuPDF 可选）。产物落调用方指定目录，**不塞 base64 进 JSON**。
- `vigil/tools/pdf2cad.py`：只处理矢量 PDF（路径/文字对象）；扫描件在 detect 阶段直接拒绝。四阶段：extract → fit（贝塞尔→图元）→ 变换 → 输出 DXF（ezdxf 可选）。

## F4. 内容对比引擎

- `vigil/tools/compare.py` + `api/compare.py`：任意内容先解析成规范结构，再进唯一 diff 引擎。
  - 文本：行级 LCS（difflib，关 autojunk）+ 成对变更行的字符级行内高亮（CJK 无空格，词级即字符级），支持 `ignore_ws`（忽略空白）与 `ignore_case`（忽略大小写）参数。
  - 富文档 / 图片 / 目录：自动抽取 `.docx` / `.xlsx` / `.pptx` / `.pdf` 结构化对比；图片由 Pillow 做像素差分与热区图；目录按相对路径树对比。
- 前端重构拆分为 `ComparePage.jsx` + `features/compare/{compareUtils,CompareSourceCard,CompareTextResult,CompareRichResults,CompareImageResult,CompareDirResult}`：文本源卡片支持直接编辑/粘贴/JSON 格式化、并排/统一双视图、Diff 内查找、互换/导出/存为笔记；Excel 仅看差异行、PDF 仅看差异页、图片缩放与透明棋盘格、目录路径搜索与一键复制清单；支持 `?clip_a=&clip_b=` 从剪贴板小窗双选直达。
- 加新格式 = 只写一个解析函数，不动比对逻辑。

## F5. JSON 工作台与大文件流式

- 前端 `features/json/`：自研解析器（重复键、>2^53 整数、精确行列号），路径语法 `core/path.js`、查询 `core/jsonpath.js`、转换 `core/convert.js`、结构对比 `core/diff.js`；文档超过约 150 万字符切 Web Worker，超过 3200 万字符只回统计与错误。
- 超大文件走 `vigil/tools/json_tools.py`：逐块读逐字符写，内存与文件大小无关；同目录临时文件 + `os.replace` 原子替换；自动产物不覆盖已有文件（追加 `(1)`）。

## F6. 文件管理与本地搜索索引

- 文件页、空格 Quick Look 小窗与全盘搜索小窗（`search-quick`，`Ctrl+Alt+F`，`1180×760` 可调尺寸双栏布局）共用 `features/files/PreviewFrame.jsx`、`FmPreview.jsx`、`PreviewRichPanes.jsx`、`PreviewMediaExtra.jsx` 与 `SheetGrid.jsx`。搜索小窗点击即实时预览全格式（自动调 `/api/paths/allow` 签发单文件只读授权），支持全宽预览切换，`/api/files/recent` 补全 `size`/`mtime`/`is_dir`。切换时立即更新标题，连续操作停下 80 毫秒后加载目标内容，关闭或换页取消未完成请求。
- `vigil/tools/preview_data.py` 与 `vigil/tools/preview_extra.py`（门面，按格式族拆分为 `preview_common.py` / `preview_docs.py` / `preview_archive.py` / `preview_media.py`）提供全格式有界只读预览：文本首尾 512 KiB（含 HTML 沙箱渲染、Diff 彩色视图）、CSV/TSV/JSONL/Parquet 网格、图片 EXIF / HEIC / 单反 RAW 内嵌图 / TIFF / PSD / TGA / SVG 图码双切、PDF / EPUB / XPS / CBZ 分页、Office 新旧全家桶（`.docx`/`.xlsx`/`.pptx`/`.xls`/`.ods`/`.odt`/`.odp`/`.rtf`/`.doc`）、SQLite 只读数据库浏览、字体 `FontFace` 实时样张、SSL 证书（PEM/DER）检查、EML/MSG 邮件、Jupyter Notebook、DXF 分图层矢量 SVG、Three.js 3D 模型（`.stl`/`.obj`/`.glb`/`.gltf`）、非浏览器音视频 FFmpeg 流探测与 3×2 关键帧拼图、压缩包（ZIP/JAR/APK/WHL/TAR/7Z/RAR）及包内文件点击在线预览、文件夹速览与二进制分页 Hex/PE 解析。
- `vigil/peek.py` 优先使用多选列表，单选时按目录修改时间缓存排序结果。目录超过 2 万项时跳过同目录翻阅，仍可多选预览。读取授权只授予实际预览的文件。

- `vigil/tools/file_manager.py`（门面，辅以 `fm_rename.py` 批量重命名纯规则、`fm_clipboard.py` Windows `CF_HDROP` 剪贴板、`fm_dupes.py` 内容摘录与重复扫描）：目录浏览 / 预览读取 / 新建 / 改名 / 复制 / 移动 / 回收站删除（业务层，不含 HTTP 与放行名单）。
- `vigil/file_index.py`：目录扫描 / 增量同步 / 中文拼音 / 语法查询（`ext:` `size:` `mtime:` `path:` `内容:`）；扫描单飞（`try_begin_scan/end_scan`）避免并发全盘扫。
- 索引库独立（见 A3）；正文索引按根开关 + 字节预算（`content_roots` / `content_budget_mb`），到顶显式报告，不静默。
- 敏感路径（凭据区、日迹数据目录）拒写；删除默认进回收站。

## F7. 二维码 / 密码库

- `vigil/tools/qr_tools.py`：生成（segno，可选）与识别（OpenCV QRCodeDetector，可选）**各自独立降级**。
- `vigil/passwords.py` + `features/passwords/`：scrypt 派生 256-bit 密钥（只在进程内存，`IDLE_SEC` 空闲清除）；条目 JSON 整体 AES-256-GCM 加密，AAD 绑定条目 id；支持常用收藏、TOTP 两步验证（2FA 实时动态码与倒计时）、自定义加密字段、独立强密码/短语生成器（`PasswordGeneratorModal.jsx`）、本地安全体检（弱密码 / 复用 / 超 180 天未更新）、Chrome/Edge/Bitwarden CSV 导入与加密备份导出/恢复，以及通过 `vigil/clipboard.py` 实现原生剪贴板写入与 30 秒自动清空；**缺 cryptography 则整功能不可用，绝不退化为明文**；`/api/passwords` 只允许回环访问。

## F8. 网络抓包（mitmproxy）

- `vigil/api/proxy.py` + `vigil/tools/proxy_engine.py` / `proxy_rules.py` / `proxy_har.py` / `proxy_sys.py`：基于 `mitmproxy` 的可选 HTTPS/WebSocket/SSE 抓包代理工作台（缺包支持页内安装，不拖垮主路径）。
- 系统代理接管优先自动识别 Clash / V2Ray 等上游代理，停止或异常退出时还原原有设置；通过 Win32 `GetExtendedTcpTable` 定位来源进程；支持 Mock/Map Remote/改写/实时断点、多语言代码复制、标准 HAR 导入导出与 `proxy_rules` / `proxy_sessions` 持久化。

---

# G. 跨域机制

## G1. 云同步（OSS / WebDAV）

- `vigil/sync.py`：快照 v4 push/pull + LWW 合并 + 附件队列；除笔记/附件/上传文件/倒数日/热榜收藏外，支持按域可选同步待办、抓包规则、自动化任务编排（仅同步编排定义，不跨机同步执行历史）与 SSH 命令片段。
  - 目录布局：`<prefix>/<space_id>/v1/meta.json`（格式版本）、`devices/<device_id>.json`（设备全量快照，gzip）、`files/<aa>/<bb>/<sha>`（内容寻址附件）。
  - 合并口径：按 `(rev_at, device_id)` 取新。笔记修改的逻辑时钟也参考父版本，并携带最近 32 层版本关系。覆盖独立编辑时保留本机历史，缺少版本关系的旧客户端仍可互通。
- `vigil/cloud.py` / `vigil/cloud_webdav.py`：分别封装 oss2 与纯标准库 WebDAV（坚果云 / Nextcloud / Alist）；SDK 异常统一翻成 `CloudError`；**绝不 log 签名内容**。
- `vigil/workspace_bundle.py`：完整工作区迁移配置包导出/校验导入（含规则、自动化、热键、外观等，不含明文密钥）。

## G2. LLM 连接注册表与场景配置

- `llm` 域是多厂商多 key 的连接注册表（内置 26 家主流模型厂商预设，每条连接 = 厂商 + 接口 + 密钥 + 默认模型 + 本地持久化缓存的已拉取模型列表），并在 AI 设置页汇总全站调用次数、成功率、耗时与估算 Token。
- 场景配置：`ai` 域（ssh / notes / inbox / github / files / translate / auto）+ 报告与日志各自域。
- 跨模块上下文与片段复用：`vigil/ai_context.py` + `AiContextPicker.jsx` 为笔记、自动化、SSH、报告精修与 GitHub AI 统一提供 10 类只读 `@` 上下文（自动脱敏与字数裁剪）；`PromptSnippetPicker.jsx` 提供跨场景自定义 Prompt 片段库。
- 取配置的**唯一入口**：`settings_contract.llm_config(storage, scene, scene_cfg=None)`；连接选择、思考开关、全局参数（温度 / 输出上限 / 超时 / 上下文预算）都在这里合并。
- 思考开关三级：`auto/on/off`（连接默认 → 场景覆盖 → `off` 才显式发 `thinking.type=disabled`）。

## G3. 上下文预算与自动压缩

- `vigil/context_budget.py` 是全仓唯一实现，服务三条带记忆的链：SSH AI、自动化编排、报告精修。
- `estimate_tokens()` 按 UTF-8 字节粗估（汉字 1 字 ≈ 1 token），宁可估保守。
- 摘要一律拼进 **system**（各家对「消息序列中间的 system」支持不一致）；近期原文保底留住若干条；压完仍超限再从最早端丢弃并记 WARNING。

## G4. 打包、发布与更新

- 前端：`cd frontend && npm run build` = `check-jsx` 门禁 → vite build（路由级代码分割）→ 复制 vditor → 产物写 `vigil/static/`（**进 git**）。
- 桌面：`build_desktop.bat` / `python tools/release.py` → PyInstaller **onedir**（`vigil_desktop.spec`）+ 内嵌 Python 3.11 + Inno Setup（`installer/vigil.iss`）。
- 门禁校验前端构建和包内实际入口引用的更新日志，并读取桌面程序与安装包资源中的产品版本。清单缺省说明取本版日志标题。
- 三个发布通道：离线完整包（`update.json`）、轻量包（`--lite`，`update-lite.json`）与精简包（`--slim`，`update-slim.json`），各安装包通过内置 `pack_mode.txt` 自动匹配同通道清单（并附带 GitHub Release `fallback_urls`），亦可在「设置 → 外观与启动 → 应用更新」切换通道与静默/向导模式。

## G5. 测试体系与质量门禁

| 层 | 手段 |
| --- | --- |
| 后端 | `tests/` 模块化 `unittest` 套件，`python -m unittest tests.test_xxx` 按域跑 |
| 前端 | 无运行器 → **文本契约**（`test_frontend_registry.py` / `test_settings_payload.py`）锁注册与 payload |
| 构建门禁 | `frontend/scripts/check-jsx.mjs`（TDZ 引用、多余自闭合收尾等） |
| 手工 | GUI 改动必须真机走查；门禁过了不代表渲染对了 |

## G6. 安全模型

- 默认只监听 `127.0.0.1`；开放局域网需访问密码（PBKDF2 + Cookie 会话）。
- `/api/passwords` 仅回环；换主密码整批重加密，任一条解不开即中止。
- 自动化命令：危险判定唯一实现在 `auto_graph.command_reject_reason`，落图与执行两道门；工作目录拒写凭据区与日迹数据目录。
- 用户内容响应统一 `nosniff` + CSP sandbox；可执行内容强制下载。
- 密钥：DPAPI 落库、日志脱敏、导出包口令加密。

## G7. 性能与资源画像

- 主库单连接：长查询会排队；大体量数据（文件索引）已拆独立库。
- 前端路由级代码分割：主包 gzip 约 50–60KB；大依赖（mermaid / codemirror / xterm / pdf 预览）各自动态加载。
- 录屏 / OCR / 图像 AI 是 CPU 与内存大户，均在后台线程或子进程里跑，不阻塞 UI。
- 模型体积是安装包体积主要来源（轻量包剔除）。

## G8. 故障排查手册（症状 → 定位）

| 症状 | 先看哪里 |
| --- | --- |
| 页面报「Failed to fetch dynamically imported module」 | 静态产物与 `index.html` 不同步 → 重跑 `npm run build` |
| 保存设置没生效 | `SettingsPage.doSave` 的手写 payload 清单；后端 `_save_*` 白名单 |
| 报告里少了某个项目的提交 | `report_projects.category`（个人项目默认被排除）与 `reports.meta.scope` |
| 季报内容偏空 | `meta.coverage`：下级月报缺失或范围不一致 → 重新生成月报 |
| 自动报告没生成 | `report_auto` 的到点时刻与 `*_enabled`；无数据周期会跳过 |
| 桌面退出后进程还在 | 小窗未关闭（`force_close_popups`）→ 桌面壳退出纪律 |
| 出网不走代理 | `vigil/net.py` 的 opener 刷新逻辑；`net.install()` 是否在入口调用 |
| 剪贴板/OCR/录屏没反应 | 对应可选依赖是否装（状态接口会回报） |

---

## H. 前端基础设施

## H1. 应用壳与路由

- `frontend/src/App.jsx`：应用壳 —— 会话（未登录进 `Login`）、路由（按 `routes.js` 解析的 hash）、页面级守卫（未保存改动拦截）、页面装配（每页 `React.lazy` 分包）。
- `frontend/src/lib/routes.js`：**路由唯一真源** —— `PAGES`（hash/标签/图标）、`NAV_GROUPS`（侧栏分组）、`TOOLBOX_GROUPS`（工具箱卡片来源）、`parseHashRoute`（含旧链接重定向）。
- `components/SideNav.jsx`（分组导航 + 折叠 + 实时状态数字角标 + 「新建」下拉）、`components/TopBar.jsx`（统一搜索触发条 / 后台任务进度胶囊 / 通知中心与免打扰 / 日历 / 主题 / 云同步 / 设置）、`components/CommandPalette.jsx`（`Ctrl+K` 增强命令面板，支持 `> ` 速记与无跳转快捷指令）、`components/ShortcutsModal.jsx`（`Shift+?` 动态快捷键速查）与 `components/GlobalDropOverlay.jsx`（全局外部文件拖放流式交棒）。
- 页面状态不进全局 store：**需要跨页或可分享的状态写进 hash**。

## H2. 设计令牌与主题

- `styles/base.css`：设计令牌（颜色 / 圆角 / 阴影 / 时长 / 缓动）与全局元素样式；`styles/dark.css`：暗色覆盖（中性灰阶，不偏蓝）。
- 选色语言：主操作 `type="primary"`；破坏性操作一律 `danger`；选中态分「选择类（主色实底白字）」与「导航类（主色淡底 + 左 3px 主色条）」两套。
- 动效只认令牌（`--dur-fast/--dur/--ease/--ease-out/--enter-y`），`prefers-reduced-motion` 全局兜底。
- 通用 `PageHead`（页面级头：图标 / 标题 / 副标题 / 动作 / 统计 / 第二行工具）是全站唯一页头实现。

## H3. 通用组件库（`frontend/src/components/`）

| 组件 | 用途 |
| --- | --- |
| `PageHead` | 页头（唯一实现） |
| `SegTabs` | 槽式分段控件（视图切换，带计数徽标） |
| `SearchInput` / `TabSearch` | 搜索输入 / 带结果下拉的页内搜索 |
| `TiptapEditor` + `NoteCodeBlock` | Markdown 编辑器；代码块 lowlight 高亮 + Mermaid 渲染 |
| `AiText` / `AiProgress` / `AiTimeline` / `AiChatBubble` | AI 正文渲染（Markdown）、进度、工具轨迹、对话气泡 |
| `AiContextPicker` / `PromptSnippetPicker` / `AiModelControl` / `GlobalAiChat` | 全站 `@` 上下文选择、跨场景 Prompt 片段库、模型切换条、全局常驻右侧栏 / 宽屏多会话 AI 对话（支持本机知识库 `[1]` 溯源与纯对话） |
| `GlobalDropOverlay` / `ShortcutsModal` / `TimelineDrawer` | 全局文件拖放分流、`Shift+?` 快捷键速查、当日跨模块时间线 |
| `ReportDiffConfirm` | LLM 润色稿的左右对照确认（确认后才落库） |
| `BackToTop` / `useSkeleton` / `PageEmpty` | 返回顶部、延迟骨架屏、空态 |
| `GlobalSync` / `DesktopNotify` / `CommandBar` | 云同步入口、桌面通知卡片、斜杠命令条 |

## H4. 前端性能与体积约定

- 路由级代码分割：主包 gzip 约 50–60KB；mermaid / codemirror / xterm / pdf 预览 / docx 预览各自动态 `import()`。
- 大文档走 Web Worker（JSON 工作台）：超过约 150 万字符切 Worker，超过 3200 万字符只回统计与错误。
- 列表虚拟化与分页在长列表页（提交、文件、笔记）各自实现，滚动容器统一走 `styles/scrollbar.css`（6px 细条）。
- 骨架屏用 `useSkeleton(loading, {delay, minShow})`：**先出现结构、至少停 460ms**，避免「加载太快一闪而过」比白屏更像故障。

## H5. 小窗与桌面复用

- 每个小窗是独立 HTML + `src/entries/*.jsx` 入口，构建产物在 `vigil/static/*.html`。
- 后端 `vigil/web_pages.py` 提供兜底内联 HTML（构建产物缺失时页面不至于白屏）与状态徽章 SVG。
- 桌面模式复用同一批页面：隐藏的小窗不销毁（`desktop/feature_windows.py`），唤出只切可见性。

---

## 附录 A · 子系统索引（按字母）

automation 自动化任务（D1）· ai 引擎族（F1）· clipboard 剪贴板（E5）· cloud 云存储（G1）· compare 对比（F4）· context budget 上下文预算（G3）· countdown 倒数日（D4）· devlog 开发日志（B2）· files 文件管理与索引（F6）· Git 提交收集（B1）· hotkey 全局热键（A5/E1）· ip 工具（D4）· JSON 工作台（F5）· launcher 启动器（E5）· life 人生进度（D4）· memory 屏幕记忆（E4）· notes 笔记（C1）· notify 通知（E7）· OCR 截图识字（E2）· passwords 密码库（F7）· ports 端口监听（D3）· proxy 网络抓包（F8）· record 屏幕录制（E3）· reports 周期报告（B3/B4）· secrets 凭据加密（A5）· sites 站点监听（D3）· ssh SSH（E1）· sync 云同步（G1）· todo 待办（C3）· trending 热榜（D2）· updater 自更新（A5）· video/audio 视频音频（F2）· PDF 与 CAD（F3）

## 附录 B · 术语

见 [ARCHITECTURE.md §14](ARCHITECTURE.md#14-术语)。


### 媒体工作台接口

图片工作台通过 `/api/images/draft/*` 提交文件引用、编辑配方和导出任务。图片、音频和视频的任务状态、取消和重试共用 `/api/media-tasks`，逐文件失败通过稳定的图片版本引用或源路径定位。只重试失败项可向任务的 `retry` 端点提交 `{"failed_only": true}`。

旧的图片 Base64 端点仍由 `vigil/api/images.py` 提供。项目内前端已迁移到草稿端点，旧端点只在兼容测试中有直接调用。后续集成应使用草稿上传、预览文件 URL 与媒体任务接口。现有兼容调用可按导入、处理、保存三个环节逐步迁移。
